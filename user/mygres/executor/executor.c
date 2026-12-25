#include "user/mygres/mygres.h"
#include "user/mygres/nodes.h"

// Run SELECT, INSERT, UPDATE and DELETE on an analyzed statement.

// ---- which keys to look at ----

static int
is_key(struct table_def *t, struct expr *e)
{
  while(e->kind == E_CAST && (e->type == TYPE_INT8 || e->type == TYPE_INT4) &&
        (e->left->type == TYPE_INT4 || e->left->type == TYPE_INT8))
    e = e->left;
  return e->kind == E_COLUMN && e->index == t->pkey;
}

static int
has_column(struct expr *e)
{
  return e && (e->kind == E_COLUMN || e->kind == E_AGGREGATE ||
               has_column(e->left) || has_column(e->right) ||
               has_column(e->third));
}

// Keys for which the condition can be true: conditions on the primary key become
// a range in the B-tree.  The condition is still checked for every row, so the
// range may be too large, but never too small.
static int
plan_range(struct context *c, struct table_def *t, struct expr *e,
           struct key_range *range)
{
  range->table = t->id;
  range->lo = 0;
  range->hi = ~0UL;
  if(e == 0 || t->pkey < 0 || e->kind != E_BINARY)
    return 0;
  if(e->op == OPERATOR_AND || e->op == OPERATOR_OR){
    struct key_range a, b;
    if(plan_range(c, t, e->left, &a) < 0 || plan_range(c, t, e->right, &b) < 0)
      return -1;
    int and = e->op == OPERATOR_AND;
    if(!and && (a.lo > a.hi || b.lo > b.hi))
      *range = a.lo > a.hi ? b : a;             // one side is never true
    else {
      range->lo = (a.lo > b.lo) == and ? a.lo : b.lo;
      range->hi = (a.hi < b.hi) == and ? a.hi : b.hi;
    }
    return 0;
  }
  struct expr *other = e->right;
  int op = e->op;
  if(!is_key(t, e->left)){
    if(!is_key(t, e->right))
      return 0;
    other = e->left;
    op = op == '<' ? '>' : op == '>' ? '<' : op == T_LE ? T_GE :
         op == T_GE ? T_LE : op;
  }
  if((op != '=' && op != '<' && op != '>' && op != T_LE && op != T_GE) ||
     has_column(other))
    return 0;
  struct value v;
  if(evaluate(c, other, &v) < 0)
    return -1;
  uint64 key = order_key(v.number);
  if(v.null || (op == '<' && key == 0) || (op == '>' && key == ~0UL)){
    range->lo = 1;                // no key at all
    range->hi = 0;
    return 0;
  }
  if(op == '=' || op == T_GE || op == '>')
    range->lo = key + (op == '>');
  if(op == '=' || op == T_LE || op == '<')
    range->hi = key - (op == '<');
  return 0;
}

// 1 if the row satisfies WHERE.  Leaves its columns in c->columns.
static int
matches(struct context *c, struct statement *st, struct db_row *row)
{
  struct value v;
  row_decode(&st->table, row, c->columns);
  if(st->where == 0)
    return 1;
  if(evaluate(c, st->where, &v) < 0)
    return -1;
  return !v.null && v.number;
}

static int
scan(struct database *db, struct transaction *tx, struct statement *st,
     struct context *c, struct rowset *rows)
{
  struct key_range range;
  if(plan_range(c, &st->table, st->where, &range) < 0 ||
     heap_scan(db, tx, &range, rows) < 0)
    return -1;
  uint kept = 0;
  for(uint i = 0; i < rows->count; i++){
    int r = matches(c, st, &rows->rows[i]);
    if(r < 0)
      return -1;
    if(r)
      rows->rows[kept++] = rows->rows[i];
  }
  rows->count = kept;
  return 0;
}

// Lock a row that the scan found.  It may have changed since; 1 if it is still
// there and still matches.  *row becomes the newest version.
static int
lock_match(struct database *db, struct transaction *tx, struct statement *st,
           struct context *c, struct db_row *row)
{
  int r = heap_lock(db, tx, row->table, row->key, row);
  return r <= 0 ? r : matches(c, st, row);
}

// ---- SELECT ----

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
aggregate(struct context *c, struct statement *st, struct value *results)
{
  for(uint i = 0; i < st->naggregates; i++){
    struct expr *e = st->aggregates[i];
    struct value v = { 0, 0, 0, 1, 0 }, *r = &results[i];
    if(e->left && evaluate(c, e->left, &v) < 0)
      return -1;
    if(v.null)
      continue;
    switch(e->op){
    case 'c':
      r->number++;
      break;
    case 's':
      if(__builtin_add_overflow(r->number, v.number, &r->number))
        return fail("22003", "bigint out of range");
      r->null = 0;
      break;
    default: {
      int order = r->null ? 0 : value_compare(&v, r);
      if(r->null || (e->op == 'i' ? order < 0 : order > 0))
        *r = v;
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

static int
execute_select(struct database *db, struct transaction *tx, struct statement *st,
               struct context *c, row_sink sink, void *arg)
{
  struct rowset rows = { 0, 0, 0 };
  uint64 limit = ~0UL, offset = 0;
  int sent = 0;
  if(count_argument(c, st->limit, "LIMIT", &limit) < 0 ||
     count_argument(c, st->offset, "OFFSET", &offset) < 0)
    return -1;
  if(st->table_name == 0){
    struct value v = { TYPE_BOOL, 0, 0, 1, 0 };
    if(st->where && evaluate(c, st->where, &v) < 0)
      return -1;
    rows.count = !v.null && v.number;
  } else if(scan(db, tx, st, c, &rows) < 0)
    return -1;

  if(st->naggregates){
    struct value results[MAX_AGGREGATES];
    memset(results, 0, sizeof(results));
    for(uint i = 0; i < st->naggregates; i++){
      results[i].type = st->aggregates[i]->type;
      results[i].null = st->aggregates[i]->op != 'c';
    }
    for(uint i = 0; i < rows.count; i++){
      if(st->table_name)
        row_decode(&st->table, &rows.rows[i], c->columns);
      if(aggregate(c, st, results) < 0)
        return -1;
    }
    c->aggregates = results;
    int r = offset == 0 && limit > 0 ? emit(c, st, sink, arg) : 0;
    c->aggregates = 0;
    return r < 0 ? -1 : offset == 0 && limit > 0;
  }

  uint *order = 0;
  if(st->norder && rows.count > 1){
    struct sort_state s = { st, palloc(rows.count * st->norder *
                                       sizeof(struct value)) };
    if(s.keys == 0)
      return -1;
    for(uint i = 0; i < rows.count; i++){
      row_decode(&st->table, &rows.rows[i], c->columns);
      for(uint j = 0; j < st->norder; j++)
        if(evaluate(c, st->order[j].expr, &s.keys[i * st->norder + j]) < 0)
          return -1;
    }
    if((order = sort_rows(&s, rows.count)) == 0)
      return -1;
  }
  for(uint64 i = offset; i < rows.count && (uint64)sent < limit; i++){
    if(st->table_name){
      struct db_row *row = &rows.rows[order ? order[i] : i];
      if(st->for_update){
        int r = lock_match(db, tx, st, c, row);
        if(r < 0)
          return -1;
        if(r == 0)
          continue;
      } else
        row_decode(&st->table, row, c->columns);
    }
    if(emit(c, st, sink, arg) < 0)
      return -1;
    sent++;
  }
  return sent;
}

// ---- changes ----

static int
insert_values(struct database *db, struct transaction *tx, struct table_def *t,
              struct value *values)
{
  struct db_row row, old;
  memset(&row, 0, sizeof(row));
  row.table = t->id;
  if(row_encode(t, values, &row) < 0)
    return -1;
  row.key = t->pkey >= 0 ? order_key(values[t->pkey].number) :
                           heap_new_rowid(db, t->id);
  int r = heap_lock(db, tx, t->id, row.key, &old);
  if(r < 0)
    return -1;
  if(r == 1)
    return fail("23505", "duplicate key value violates unique constraint "
                         "\"%s_pkey\"", t->name);
  return heap_change(db, OP_PUT, &row);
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

static int
execute_change(struct database *db, struct transaction *tx, struct statement *st,
               struct context *c)
{
  struct table_def *t = &st->table;
  struct value values[MAX_COLUMNS];
  struct rowset rows;
  int count = 0;
  if(tx->read_only)
    return fail("25006", "cannot change rows in a read-only transaction");
  if(scan(db, tx, st, c, &rows) < 0)
    return -1;
  for(uint i = 0; i < rows.count; i++){
    struct db_row *row = &rows.rows[i], new;
    int r = lock_match(db, tx, st, c, row);
    if(r < 0)
      return -1;
    if(r == 0)
      continue;
    count++;
    if(st->kind == S_DELETE){
      if(heap_change(db, OP_DELETE, row) < 0)
        return -1;
      continue;
    }
    // All expressions see the old values.
    memmove(values, c->columns, sizeof(values));
    for(uint j = 0; j < st->ntargets; j++)
      if(evaluate(c, st->targets[j].expr, &values[st->columns[j]]) < 0)
        return -1;
    memset(&new, 0, sizeof(new));
    new.table = row->table;
    new.key = row->key;
    if(row_encode(t, values, &new) < 0)
      return -1;
    if(t->pkey >= 0 && order_key(values[t->pkey].number) != row->key){
      if(heap_change(db, OP_DELETE, row) < 0 ||
         insert_values(db, tx, t, values) < 0)
        return -1;
    } else if(heap_change(db, OP_PUT, &new) < 0)
      return -1;
  }
  return count;
}

int
execute(struct database *db, struct transaction *tx, struct statement *st,
        struct params *params, row_sink sink, void *arg)
{
  struct value columns[MAX_COLUMNS];
  struct context c = { params, columns, 0 };
  tx->changing = st->kind != S_SELECT || st->for_update;
  switch(st->kind){
  case S_SELECT:
    return execute_select(db, tx, st, &c, sink, arg);
  case S_INSERT:
    return execute_insert(db, tx, st, &c);
  case S_UPDATE:
  case S_DELETE:
    return execute_change(db, tx, st, &c);
  default:
    return fail("XX000", "not a query");
  }
}
