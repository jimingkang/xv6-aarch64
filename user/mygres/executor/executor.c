#include "user/mygres/mygres.h"
#include "user/mygres/nodes.h"

// Run a plan: SELECT, INSERT, UPDATE and DELETE.
//
// next_row() asks a plan node for its next row.  The node asks the node below it
// as often as it needs to, so one call at the top pulls a row through the whole
// tree, and nothing is read that nobody asks for.  PostgreSQL calls this
// ExecProcNode().

struct exec {
  struct database *db;
  struct transaction *tx;
  struct statement *st;
  struct context *c;
  struct db_row *row;             // the row a node has just given, if it comes
                                  // from the table; its values are in c->columns
  struct value *projected;        // or the values of the SELECT list, if the
                                  // node has computed them already
};

// Text in a value points into the row it was read from.  Give it memory of its
// own, for a value that is kept while more rows are read.
static int
keep_value(struct value *v)
{
  if(v->null || v->text == 0 || v->length == 0)
    return 0;
  char *copy = palloc(v->length);
  if(copy == 0)
    return -1;
  memmove(copy, v->text, v->length);
  v->text = copy;
  return 0;
}

static int next_row(struct exec *x, struct plan *p);

// Make a row the current one of table rel: its columns, and the system columns
// that the statement uses.
static int
row_values(struct context *c, struct statement *st, uint rel, struct db_row *row)
{
  struct value *v = c->columns + rel * ROW_VALUES;
  row_decode(statement_table(st, rel), row, v);
  if(st->system == 0)
    return 0;
  v += MAX_COLUMNS;
  memset(v, 0, SYSTEM_COLUMNS * sizeof(*v));
  v[SYSTEM_XMIN].type = TYPE_INT8;
  v[SYSTEM_XMIN].number = row->xmin;
  v[SYSTEM_CTID].type = TYPE_TEXT;
  v[SYSTEM_CTID].null = 1;
  if(!(st->system & 1U << SYSTEM_CTID) || row->xmin == 0)
    return 0;
  // The heap has the newest version only.
  struct shm_state *s = c->db->shm;
  shared_lock(&s->lock);
  int tid = btree_lookup(s, row->table, row->key);
  if(tid >= 0 && row_at(s, tid)->xmin != row->xmin)
    tid = -1;
  shared_unlock(&s->lock);
  if(tid < 0)
    return 0;
  if((v[SYSTEM_CTID].text = palloc(24)) == 0)
    return -1;
  v[SYSTEM_CTID].length = format_text(v[SYSTEM_CTID].text, 24, "(%d,%d)",
                                      (int)TID_PAGE(tid), (int)TID_SLOT(tid));
  v[SYSTEM_CTID].null = 0;
  return 0;
}

// 1 if the row satisfies WHERE.  Leaves its columns in c->columns.
static int
matches(struct context *c, struct statement *st, struct db_row *row)
{
  struct value v;
  if(row_values(c, st, 0, row) < 0)
    return -1;
  if(st->where == 0)
    return 1;
  if(evaluate(c, st->where, &v) < 0)
    return -1;
  return !v.null && v.number;
}

static int init_plans(struct context *c, struct statement *st);

// ---- Seq Scan and Index Scan ----

// 1 if all conditions of a node are true for the current rows.
static int
quals_true(struct context *c, struct plan *p)
{
  for(uint i = 0; i < p->nquals; i++){
    struct value v;
    if(evaluate(c, p->quals[i], &v) < 0)
      return -1;
    if(v.null || !v.number)
      return 0;
  }
  return 1;
}

// Read more rows from the table.  0: there are no more.
//
// Normally that is everything at once.  If the node above may stop early (LIMIT),
// the keys of the rows are read in pieces, each four times as long as the one
// before: a few rows cost little, and all rows cost only a few calls more.
static int
scan_fetch(struct exec *x, struct plan *p)
{
  struct key_range range = { p->table, p->column, 0, 0 };
  p->next = p->nrows = 0;
  if(!p->first_rows || p->column){
    if(p->started)
      return 0;
    p->started = 1;
    rowset_reuse(&p->set);
    for(uint i = 0; i < p->nspans; i++){
      range.lo = p->spans[i].lo;
      range.hi = p->spans[i].hi;
      if(heap_scan_some(x->db, x->tx, &range, ~0UL, &p->set, &p->resume) < 0)
        return -1;
    }
    if(p->nulls){                 // they have entries of their own
      range.column = p->column + BT_NULLS;
      range.lo = 0;
      range.hi = ~0UL;
      if(heap_scan_some(x->db, x->tx, &range, ~0UL, &p->set, &p->resume) < 0)
        return -1;
    }
  } else {
    if(p->span == p->nspans)
      return 0;
    range.lo = p->started ? p->resume : p->spans[p->span].lo;
    range.hi = p->spans[p->span].hi;
    p->piece = p->piece ? p->piece * 4 : 64;
    memset(&p->set, 0, sizeof(p->set));
    int r = heap_scan_some(x->db, x->tx, &range, p->piece, &p->set, &p->resume);
    if(r < 0)
      return -1;
    p->started = r;               // 1: this range goes on at resume
    if(r == 0)
      p->span++;
  }
  p->rows = p->set.rows;
  p->nrows = p->set.count;
  return 1;
}

// Start a scan again from its first row: the inner side of a join, for the next
// row of the outer side.  The rows of the last time are of no use any more, so
// the new ones go to the same memory.
static int
scan_restart(struct exec *x, struct plan *p)
{
  p->started = 0;
  p->span = 0;
  p->piece = 0;
  p->next = p->nrows = 0;
  return p->depends ? plan_ranges(x->st, x->c, p) : 0;
}

static int
scan_row(struct exec *x, struct plan *p)
{
  for(;;){
    while(p->next < p->nrows){
      struct db_row *row = p->rows[p->next++];
      if(row_values(x->c, x->st, p->rel, row) < 0)
        return -1;
      int r = quals_true(x->c, p);
      if(r < 0)
        return -1;
      if(r){
        x->row = row;
        return 1;
      }
    }
    int r = scan_fetch(x, p);
    if(r <= 0)
      return r;
  }
}

// ---- Nested Loop ----

// For each row of the outer side, every row of the inner side that goes with it.
// LEFT JOIN: an outer row without a partner goes on once, with NULL in all
// columns of the inner table.
static int
join_next(struct exec *x, struct plan *p)
{
  struct table_def *t = statement_table(x->st, p->rel);
  for(;;){
    int r;
    if(!p->started){
      if((r = next_row(x, p->child)) <= 0)
        return r;
      if(scan_restart(x, p->inner) < 0)
        return -1;
      p->started = 1;
      p->matched = 0;
    }
    if((r = next_row(x, p->inner)) < 0)
      return -1;
    if(r == 0){
      p->started = 0;
      if(!p->left_join || p->matched)
        continue;
      struct value *v = x->c->columns + p->rel * ROW_VALUES;
      memset(v, 0, ROW_VALUES * sizeof(*v));
      for(uint i = 0; i < ROW_VALUES; i++){
        v[i].type = i < t->ncolumns ? t->columns[i].type : TYPE_TEXT;
        v[i].null = 1;
      }
      v[MAX_COLUMNS + SYSTEM_XMIN].type = TYPE_INT8;
    }
    p->matched = 1;
    if((r = quals_true(x->c, p)) < 0)
      return -1;
    if(r){
      x->row = 0;
      return 1;
    }
  }
}

// Lock a row that the scan found.  It may have changed since; 1 if it is still
// there and still matches.  *row becomes the newest version.
static int
lock_match(struct database *db, struct transaction *tx, struct statement *st,
           struct context *c, struct db_row **row)
{
  int r = heap_lock(db, tx, (*row)->table, (*row)->key, row);
  return r <= 0 ? r : matches(c, st, *row);
}

// ---- Sort ----

struct sort_state {
  struct statement *st;
  struct value *keys;             // norder values for each row
};

static int
sort_compare(struct sort_state *s, uint a, uint b)
{
  uint n = s->st->norder;
  for(uint i = 0; i < n; i++){
    struct value *x = &s->keys[a * n + i], *y = &s->keys[b * n + i];
    // NULL sorts as if larger than everything.
    int r = x->null || y->null ? x->null - y->null : value_compare(x, y);
    if(r)
      return s->st->order[i].descending ? -r : r;
  }
  return 0;
}

// Merge sort of row numbers; stable, so ties stay in key order.
static uint *
sort_rows(struct sort_state *s, uint count)
{
  uint *from = palloc((count + 1) * sizeof(uint));
  uint *to = palloc((count + 1) * sizeof(uint));
  if(from == 0 || to == 0)
    return 0;
  for(uint i = 0; i < count; i++)
    from[i] = i;
  for(uint width = 1; width < count; width *= 2){
    for(uint lo = 0; lo < count; lo += 2 * width){
      uint mid = lo + width < count ? lo + width : count;
      uint hi = mid + width < count ? mid + width : count;
      for(uint a = lo, b = mid, out = lo; out < hi; out++)
        to[out] = b == hi || (a < mid && sort_compare(s, from[a], from[b]) <= 0) ?
                  from[a++] : from[b++];
    }
    uint *swap = from;
    from = to;
    to = swap;
  }
  return from;
}

static int
aggregate(struct context *c, struct statement *st, struct value *results,
          uint64 *counts)
{
  for(uint i = 0; i < st->naggregates; i++){
    struct expr *e = st->aggregates[i];
    struct value v = { TYPE_BOOL, 0, 0, { 1 }, 0 }, *r = &results[i];
    if(e->left && evaluate(c, e->left, &v) < 0)
      return -1;
    if(v.null)
      continue;
    switch(e->op){
    case 'c':
      r->number++;
      break;
    case 's':
    case 'v':
      if(r->null){                // the first one
        if(e->type != TYPE_INT8 && value_cast(&v, e->type, &v) < 0)
          return -1;
        v.type = e->type;
        *r = v;
        if(keep_value(r) < 0)
          return -1;
      } else if(arithmetic('+', r, &v, r) < 0)
        return -1;
      counts[i]++;
      break;
    default: {
      int order = r->null ? 0 : value_compare(&v, r);
      if(r->null || (e->op == 'i' ? order < 0 : order > 0)){
        *r = v;
        if(keep_value(r) < 0)
          return -1;
      }
    }
    }
  }
  return 0;
}

static int
emit(struct context *c, struct statement *st, row_sink sink, void *arg)
{
  struct value values[MAX_TARGETS];
  for(uint i = 0; i < st->ntargets; i++)
    if(evaluate(c, st->targets[i].expr, &values[i]) < 0)
      return -1;
  return sink(arg, values, st->ntargets);
}

static int
count_argument(struct context *c, struct expr *e, char *name, uint64 *out)
{
  struct value v;
  if(e == 0)
    return 0;
  if(evaluate(c, e, &v) < 0)
    return -1;
  if(!v.null && v.number < 0)
    return fail("2201W", "%s must not be negative", name);
  if(!v.null)
    *out = v.number;
  return 0;
}

// ---- the nodes ----

// Sort: fetch every row, then give them out in order.
//
// Rows of a table are kept as they are and sorted by row number.  Where the rows
// below are not rows of a table (groups), the values of the SELECT list are
// computed at once and kept together with the sort keys.
static int
sort_next(struct exec *x, struct plan *p)
{
  struct statement *st = x->st;
  uint width = st->ntargets + st->norder;
  if(!p->started){
    uint size = 0;
    int r;
    p->started = 1;
    while((r = next_row(x, p->child)) > 0){
      if(p->nrows == size){
        size = size * 2 + 64;
        void **rows = palloc(size * sizeof(*rows));
        if(rows == 0)
          return -1;
        memmove(rows, p->project ? (void **)p->tuples : (void **)p->rows,
                p->nrows * sizeof(*rows));
        p->rows = (struct db_row **)rows;
        p->tuples = (struct value **)rows;
      }
      if(!p->project){
        p->rows[p->nrows++] = x->row;
        continue;
      }
      struct value *v = palloc(width * sizeof(*v));
      if(v == 0)
        return -1;
      for(uint i = 0; i < width; i++){
        struct expr *e = i < st->ntargets ? st->targets[i].expr :
                                            st->order[i - st->ntargets].expr;
        if(evaluate(x->c, e, &v[i]) < 0 || keep_value(&v[i]) < 0)
          return -1;
      }
      p->tuples[p->nrows++] = v;
    }
    if(r < 0)
      return -1;
    if(p->nrows > 1){
      struct sort_state s = { st, palloc(p->nrows * st->norder *
                                         sizeof(struct value)) };
      if(s.keys == 0)
        return -1;
      for(uint i = 0; i < p->nrows; i++){
        if(p->project){
          memmove(&s.keys[i * st->norder], p->tuples[i] + st->ntargets,
                  st->norder * sizeof(struct value));
          continue;
        }
        if(row_values(x->c, st, 0, p->rows[i]) < 0)
          return -1;
        for(uint j = 0; j < st->norder; j++)
          if(evaluate(x->c, st->order[j].expr, &s.keys[i * st->norder + j]) < 0)
            return -1;
      }
      if((p->order = sort_rows(&s, p->nrows)) == 0)
        return -1;
    }
  }
  if(p->next == p->nrows)
    return 0;
  uint n = p->order ? p->order[p->next] : p->next;
  p->next++;
  if(p->project){
    x->projected = p->tuples[n];
    return 1;
  }
  x->row = p->rows[n];
  return row_values(x->c, st, 0, x->row) < 0 ? -1 : 1;
}

// ---- Aggregate ----

// The rows that agree in all GROUP BY items.  Without GROUP BY there is one group
// for everything.
struct group {
  struct group *next;
  uint64 hash;
  struct value *keys;             // the values of the items
  struct value *results;          // of the aggregates, so far
  uint64 *counts;                 // rows that went into each avg()
};

static int
same_keys(struct value *a, struct value *b, uint n)
{
  for(uint i = 0; i < n; i++)
    if(a[i].null != b[i].null || (!a[i].null && value_compare(&a[i], &b[i]) != 0))
      return 0;                   // here NULL is a value like any other
  return 1;
}

// Where a group with this hash is, or should go.  The table is never full.
static struct group **
group_slot(struct plan *p, uint64 hash, struct value *keys, uint n)
{
  uint i = hash & (p->nslots - 1);
  while(p->slots[i] && (p->slots[i]->hash != hash ||
                        !same_keys(p->slots[i]->keys, keys, n)))
    i = (i + 1) & (p->nslots - 1);
  return &p->slots[i];
}

// The group of the current row; a new one if it is the first of its kind.
static struct group *
find_group(struct exec *x, struct plan *p)
{
  struct statement *st = x->st;
  struct value keys[MAX_GROUP];
  uint64 hash = 0;
  for(uint i = 0; i < st->ngroup; i++){
    if(evaluate(x->c, st->group[i], &keys[i]) < 0)
      return 0;
    hash = hash * 31 + (keys[i].null ? 1 : value_hash(&keys[i]));
  }
  hash ^= hash >> 29;
  if(p->ngroups * 2 >= p->nslots){              // keep it half empty
    struct group **old = p->slots;
    uint size = p->nslots;
    p->nslots = size ? size * 2 : 64;
    if((p->slots = palloc(p->nslots * sizeof(*p->slots))) == 0)
      return 0;
    for(uint i = 0; i < size; i++)
      if(old[i])
        *group_slot(p, old[i]->hash, old[i]->keys, st->ngroup) = old[i];
  }
  struct group **slot = group_slot(p, hash, keys, st->ngroup), *g = *slot;
  if(g)
    return g;
  g = palloc(sizeof(*g));
  if(g == 0 || (g->keys = palloc(st->ngroup * sizeof(struct value))) == 0 ||
     (g->results = palloc(st->naggregates * sizeof(struct value))) == 0 ||
     (g->counts = palloc(st->naggregates * sizeof(uint64))) == 0)
    return 0;
  g->hash = hash;
  for(uint i = 0; i < st->ngroup; i++){
    g->keys[i] = keys[i];
    if(keep_value(&g->keys[i]) < 0)
      return 0;
  }
  for(uint i = 0; i < st->naggregates; i++){
    g->results[i].type = st->aggregates[i]->type;
    g->results[i].null = st->aggregates[i]->op != 'c';
  }
  *slot = g;
  p->ngroups++;
  if(p->last)
    p->last->next = g;
  else
    p->first = g;
  p->last = g;
  return g;
}

// Aggregate: read all rows and sort them into their groups, then give one row
// for each group that HAVING lets through.
static int
aggregate_next(struct exec *x, struct plan *p)
{
  struct statement *st = x->st;
  struct group *g;
  int r;
  if(!p->started){
    p->started = 1;
    if(st->ngroup == 0 && find_group(x, p) == 0)
      return -1;                  // count(*) of no rows is a row too
    while((r = next_row(x, p->child)) > 0)
      if((g = find_group(x, p)) == 0 ||
         aggregate(x->c, st, g->results, g->counts) < 0)
        return -1;
    if(r < 0)
      return -1;
    p->current = p->first;
  }
  while((g = p->current) != 0){
    p->current = g->next;
    for(uint i = 0; i < st->naggregates; i++)
      if(st->aggregates[i]->op == 'v' && g->counts[i]){
        struct value n = { TYPE_INT8, 0, 0, { g->counts[i] }, 0 };
        if(value_cast(&n, g->results[i].type, &n) < 0 ||
           arithmetic('/', &g->results[i], &n, &g->results[i]) < 0)
          return -1;
      }
    x->c->aggregates = g->results;
    x->c->group = g->keys;
    x->row = 0;
    if(st->having){
      struct value v;
      if(evaluate(x->c, st->having, &v) < 0)
        return -1;
      if(v.null || !v.number)
        continue;
    }
    return 1;
  }
  return 0;
}

// Limit: drop the first rows, and stop asking once enough have gone out.
static int
limit_next(struct exec *x, struct plan *p)
{
  int r;
  if(!p->started){
    p->started = 1;
    p->left = ~0UL;
    if(count_argument(x->c, x->st->limit, "LIMIT", &p->left) < 0 ||
       count_argument(x->c, x->st->offset, "OFFSET", &p->skip) < 0)
      return -1;
  }
  if(p->left == 0)
    return 0;
  for(; p->skip; p->skip--)
    if((r = next_row(x, p->child)) <= 0){
      p->left = 0;
      return r;
    }
  if((r = next_row(x, p->child)) > 0)
    p->left--;
  else
    p->left = 0;
  return r;
}

// 1: the node's next row is there.  0: it has no more.
static int
next_row(struct exec *x, struct plan *p)
{
  struct value v = { TYPE_BOOL, 0, 0, { 1 }, 0 };
  int r;
  switch(p->kind){
  case P_RESULT:                  // one row, unless WHERE says no
    if(p->done)
      return 0;
    p->done = 1;
    x->row = 0;
    if(x->st->where && evaluate(x->c, x->st->where, &v) < 0)
      return -1;
    return !v.null && v.number;
  case P_SCAN:
    return scan_row(x, p);
  case P_NEST_LOOP:
    return join_next(x, p);
  case P_LOCK_ROWS:               // a row may be gone by the time it is locked
    while((r = next_row(x, p->child)) > 0)
      if((r = lock_match(x->db, x->tx, x->st, x->c, &x->row)) != 0)
        break;
    return r;
  case P_SORT:
    return sort_next(x, p);
  case P_AGGREGATE:
    return aggregate_next(x, p);
  case P_LIMIT:
    return limit_next(x, p);
  default:
    return fail("XX000", "this plan node gives no rows");
  }
}

static int
execute_select(struct exec *x, struct plan *plan, row_sink sink, void *arg)
{
  int sent = 0, r;
  while((r = next_row(x, plan)) > 0){
    if((x->projected ? sink(arg, x->projected, x->st->ntargets) :
                       emit(x->c, x->st, sink, arg)) < 0)
      return -1;
    sent++;
  }
  x->c->aggregates = 0;
  return r < 0 ? -1 : sent;
}

// ---- subqueries ----

// Run the query of a subquery, for the rows that the queries around it are at.
// *out: its value; for EXISTS and IN, whether there is a row, or one that the
// test is true for.  IN in a query that runs only once: nothing yet, but all
// its values are kept in q->values.
static int
subquery_run(struct context *c, struct expr *e, struct value *out)
{
  struct subquery *q = e->sub;
  struct statement *st = &q->st;
  struct context inner = { c->params, 0, 0, 0, 0, c, c->db, c->tx };
  struct exec x = { c->db, c->tx, st, &inner, 0, 0 };
  struct palloc_mark mark;
  struct plan *plan;
  int r = -1, found = 0, unknown = 0;
  uint rows = 0;
  memset(out, 0, sizeof(*out));
  out->type = e->type;
  // The query is planned every time: the rows around it decide which part of
  // an index it needs.  What it takes in memory is of no use afterwards.
  if(q->correlated)
    pmark(&mark);
  inner.columns = palloc((st->njoins + 1) * ROW_VALUES * sizeof(struct value));
  if(inner.columns && plan_statement(st, &inner, &plan) == 0)
    while((r = next_row(&x, plan)) > 0){
      struct value v, test;
      if(e->op == 'e'){
        found = 1;
        break;                    // one row is enough
      }
      if(x.projected)
        v = x.projected[0];
      else if((r = evaluate(&inner, st->targets[0].expr, &v)) < 0)
        break;
      // The row that the value is from may be gone when the next one is read.
      if((r = keep_value(&v)) < 0)
        break;
      if(e->op == 's'){
        if(rows++){
          r = fail("21000", "more than one row returned by a subquery used as "
                            "an expression");
          break;
        }
        *out = v;
        continue;
      }
      if(!q->correlated){
        if(q->nvalues == q->size){
          uint size = q->size * 2 + 16;
          struct value *values = palloc(size * sizeof(*values));
          if(values == 0){
            r = -1;
            break;
          }
          memmove(values, q->values, q->nvalues * sizeof(*values));
          q->values = values;
          q->size = size;
        }
        q->values[q->nvalues++] = v;
        continue;
      }
      q->hold->value = v;
      if((r = evaluate(c, e->left, &test)) < 0)
        break;
      if(test.null)
        unknown = 1;
      else if(test.number){
        found = 1;
        break;
      }
    }
  if(r >= 0 && e->op == 's'){
    char *copy = 0;
    if(rows == 0)
      out->null = 1;
    if(q->correlated && !out->null && out->text && out->length){
      // The text is in memory that is given back now.
      uint n = out->length;
      if((copy = malloc(n)) == 0)
        return fail("53200", "out of memory");
      memmove(copy, out->text, n);
      prelease(&mark);
      if((out->text = palloc(n)) != 0)
        memmove(out->text, copy, n);
      free(copy);
      return out->text ? 0 : -1;
    }
  } else if(r >= 0){
    out->number = found;
    out->null = !found && unknown;
  }
  if(q->correlated)
    prelease(&mark);
  return r < 0 ? -1 : 0;
}

// Before a statement starts: compute the subqueries that have one result for
// the whole statement.  Later they could see what the statement has changed,
// and their results would be in memory that a subquery around them gives back.
static int
init_plans(struct context *c, struct statement *st)
{
  for(uint i = 0; i < st->nsubs; i++){
    struct subquery *q = st->subs[i];
    if(init_plans(c, &q->st) < 0)
      return -1;
    if(!q->correlated && !q->done){
      if(subquery_run(c, q->expr, &q->result) < 0)
        return -1;
      q->done = 1;
    }
  }
  return 0;
}

// The value of a subquery in an expression.
int
subquery_value(struct context *c, struct expr *e, struct value *out)
{
  struct subquery *q = e->sub;
  int unknown = 0;
  if(q->correlated)
    return subquery_run(c, e, out);
  if(!q->done)
    return fail("XX000", "a subquery has not been computed");
  *out = q->result;
  if(e->op != 'i')
    return 0;
  for(uint i = 0; i < q->nvalues; i++){
    struct value test;
    q->hold->value = q->values[i];
    if(evaluate(c, e->left, &test) < 0)
      return -1;
    if(test.null)
      unknown = 1;
    else if(test.number){
      out->number = 1;
      return 0;
    }
  }
  out->null = unknown;
  return 0;
}

// ---- changes ----

// A new row with these values and memory of its own.
static struct db_row *
make_row(struct table_def *t, struct value *values, uint64 key)
{
  static uint64 buffer[PAGE_SIZE / 8];
  struct db_row *row = (struct db_row *)buffer, *copy;
  memset(row, 0, sizeof(*row));
  row->table = t->id;
  row->key = key;
  if(row_encode(t, values, row) < 0 || (copy = palloc(ROW_SIZE(row))) == 0)
    return 0;
  memmove(copy, row, ROW_SIZE(row));
  return copy;
}

static int
insert_values(struct database *db, struct transaction *tx, struct table_def *t,
              struct value *values)
{
  struct db_row *old, *row = make_row(t, values, 0);
  if(row == 0)
    return -1;
  row->key = t->rowkey >= 0 ? order_key(values[t->rowkey].number) :
                              heap_new_rowid(db, t->id);
  int r = heap_lock(db, tx, t->id, row->key, &old);
  if(r < 0)
    return -1;
  if(r == 1)
    return fail("23505", "duplicate key value violates unique constraint "
                         "\"%s_pkey\"", t->name);
  return index_lock(db, tx, t, 0, row) < 0 ? -1 : heap_change(db, OP_PUT, row);
}

static int
execute_insert(struct database *db, struct transaction *tx, struct statement *st,
               struct context *c)
{
  struct value values[MAX_COLUMNS];
  int count = 0;
  for(struct insert_row *r = st->rows; r; r = r->next, count++){
    for(uint i = 0; i < st->table.ncolumns; i++){
      memset(&values[i], 0, sizeof(values[i]));
      values[i].null = 1;
    }
    for(uint i = 0; i < r->count; i++)
      if(evaluate(c, r->values[i], &values[st->columns[i]]) < 0)
        return -1;
    if(insert_values(db, tx, &st->table, values) < 0)
      return -1;
  }
  return count;
}

// Update, Delete: the node below finds the rows.
static int
execute_change(struct exec *x, struct plan *plan)
{
  struct database *db = x->db;
  struct transaction *tx = x->tx;
  struct statement *st = x->st;
  struct context *c = x->c;
  struct table_def *t = &st->table;
  struct value values[MAX_COLUMNS];
  int count = 0, more;
  if(tx->read_only)
    return fail("25006", "cannot change rows in a read-only transaction");
  while((more = next_row(x, plan->child)) > 0){
    struct db_row *row = x->row, *new;
    int r = lock_match(db, tx, st, c, &row);
    if(r < 0)
      return -1;
    if(r == 0)
      continue;
    count++;
    if(st->kind == S_DELETE){
      if(index_lock(db, tx, t, row, 0) < 0 ||
         heap_change(db, OP_DELETE, row) < 0)
        return -1;
      continue;
    }
    // All expressions see the old values.
    memmove(values, c->columns, sizeof(values));
    for(uint j = 0; j < st->ntargets; j++)
      if(evaluate(c, st->targets[j].expr, &values[st->columns[j]]) < 0)
        return -1;
    if((new = make_row(t, values, row->key)) == 0)
      return -1;
    if(t->rowkey >= 0 && !values[t->rowkey].null &&
       order_key(values[t->rowkey].number) != row->key){
      if(index_lock(db, tx, t, row, 0) < 0 ||
         heap_change(db, OP_DELETE, row) < 0 ||
         insert_values(db, tx, t, values) < 0)
        return -1;
    } else if(index_lock(db, tx, t, row, new) < 0 ||
              heap_change(db, OP_PUT, new) < 0)
      return -1;
  }
  return more < 0 ? -1 : count;
}

int
execute(struct database *db, struct transaction *tx, struct statement *st,
        struct params *params, row_sink sink, void *arg)
{
  struct context c = { params, 0, 0, 0, 0, 0, db, tx };
  struct exec x = { db, tx, st, &c, 0, 0 };
  struct plan *plan;
  tx->changing = st->kind != S_SELECT || st->for_update;
  if(st->kind != S_SELECT && st->kind != S_INSERT && st->kind != S_UPDATE &&
     st->kind != S_DELETE)
    return fail("XX000", "not a query");
  // The current row of each table.
  c.columns = palloc((st->njoins + 1) * ROW_VALUES * sizeof(struct value));
  if(c.columns == 0 || init_plans(&c, st) < 0 ||
     plan_statement(st, &c, &plan) < 0)
    return -1;
  switch(st->kind){
  case S_SELECT:
    return execute_select(&x, plan, sink, arg);
  case S_INSERT:
    return execute_insert(db, tx, st, &c);
  default:
    return execute_change(&x, plan);
  }
}
