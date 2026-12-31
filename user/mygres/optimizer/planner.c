#include "user/mygres/mygres.h"
#include "user/mygres/nodes.h"

// The planner: from an analyzed statement to a tree of plan nodes, see nodes.h.
// It decides where the rows come from (the whole table, or some ranges of an
// index) and which steps they need afterwards.  PostgreSQL builds several
// candidate paths here and estimates what each would cost; without statistics
// this one goes by the shape of the condition.
//
// A statement is planned every time it runs, because the ranges depend on the
// values of its parameters.
//
// Tables are joined in the order in which FROM names them, each to what is there
// already, by a nested loop: for every row so far, the new table is read again.
// That is quick if the join condition leads to an index of the new table, like
// orders.user_id = users.id for users, and slow otherwise.  PostgreSQL would
// also try the other orders, and hash and merge joins.

struct table_def *
statement_table(struct statement *st, uint rel)
{
  return rel ? &st->joins[rel - 1].table : &st->table;
}

// ---- which keys to look at ----

// Values of a column for which a condition can be true, as ranges of
// value_key(): ascending, and neither touching nor overlapping.  n == 0: none.
// NULL is no value and has no place in the ranges, so it goes separately.
struct range_set {
  uint n;
  struct span s[MAX_RANGES];
  int nulls;                      // can be true where the column is NULL
};

// Is this just the column?  A cast between integer types keeps the order.
static int
is_column(struct expr *e, int column)
{
  while(e->kind == E_CAST && type_category(e->type) == 'N' &&
        type_is_key(e->type) && type_category(e->left->type) == 'N' &&
        type_is_key(e->left->type))
    e = e->left;
  return e->kind == E_COLUMN && e->index == column;
}

static int
has_column(struct expr *e)
{
  return e && (e->kind == E_COLUMN || e->kind == E_OUTER ||
               e->kind == E_SUBQUERY || has_column(e->left) ||
               has_column(e->right) || has_column(e->third));
}

// Does the value depend on a row that is not there yet when table rel is read:
// one of rel itself or of a later table, or a group?
static int
unbound(struct expr *e, uint rel)
{
  return e && ((e->kind == E_COLUMN && COLUMN_TABLE(e->index) >= rel) ||
               e->kind == E_AGGREGATE || e->kind == E_GROUP ||
               (e->kind == E_SUBQUERY && e->sub->correlated) ||
               unbound(e->left, rel) || unbound(e->right, rel) ||
               unbound(e->third, rel));
}

// a AND b: what both allow.  a OR b: what either allows.  The result goes to a.
// More ranges than fit become the one range around all of them, which is still
// right: every row is checked against the condition anyway.
static void
combine_ranges(struct range_set *a, struct range_set *b, int and)
{
  static struct span all[2 * MAX_RANGES];
  uint n = 0, i = 0, j = 0;
  a->nulls = and ? a->nulls && b->nulls : a->nulls || b->nulls;
  if(and){
    while(i < a->n && j < b->n){
      struct span *x = &a->s[i], *y = &b->s[j];
      uint64 lo = x->lo > y->lo ? x->lo : y->lo;
      uint64 hi = x->hi < y->hi ? x->hi : y->hi;
      if(lo <= hi){
        all[n].lo = lo;
        all[n++].hi = hi;
      }
      if(x->hi < y->hi)
        i++;
      else
        j++;
    }
  } else {
    while(i < a->n || j < b->n){
      struct span *x = j == b->n || (i < a->n && a->s[i].lo <= b->s[j].lo) ?
                       &a->s[i++] : &b->s[j++];
      struct span *last = n ? &all[n - 1] : 0;
      if(last && (last->hi == ~0UL || x->lo <= last->hi + 1)){
        if(x->hi > last->hi)
          last->hi = x->hi;
      } else
        all[n++] = *x;
    }
  }
  if(n > MAX_RANGES){
    all[0].hi = all[n - 1].hi;
    n = 1;
  }
  a->n = n;
  memmove(a->s, all, n * sizeof(all[0]));
}

// Scratch space for column_ranges(): one set for each level of the expression.
// A join works out ranges for every row, so this must not use up memory.
#define RANGE_LEVELS 48U
static struct range_set range_levels[RANGE_LEVELS];

// The ranges of a column that the condition e leaves.  They may be too large,
// but never too small.  The other side of a comparison may use the tables that
// come before the column's table: their current rows are in c->columns.
static int
column_ranges(struct context *c, struct expr *e, int column,
              struct range_set *out, uint level)
{
  out->n = 1;
  out->s[0].lo = 0;
  out->s[0].hi = ~0UL;
  out->nulls = 1;                 // as long as nothing is known
  if(e && e->kind == E_IS_NULL && is_column(e->left, column)){
    out->n = 0;                   // no value at all
    return 0;
  }
  if(e == 0 || e->kind != E_BINARY)
    return 0;
  if(e->op == OPERATOR_AND || e->op == OPERATOR_OR){
    struct range_set *right = &range_levels[level];
    if(level + 1 == RANGE_LEVELS)
      return 0;
    if(column_ranges(c, e->left, column, out, level) < 0 ||
       column_ranges(c, e->right, column, right, level + 1) < 0)
      return -1;
    combine_ranges(out, right, e->op == OPERATOR_AND);
    return 0;
  }
  struct expr *other = e->right;
  int op = e->op;
  if(!is_column(e->left, column)){
    if(!is_column(e->right, column))
      return 0;
    other = e->left;
    op = op == '<' ? '>' : op == '>' ? '<' : op == T_LE ? T_GE :
         op == T_GE ? T_LE : op;
  }
  if((op != '=' && op != '<' && op != '>' && op != T_LE && op != T_GE) ||
     unbound(other, COLUMN_TABLE(column)))
    return 0;
  struct value v;
  uint64 key = 1;
  out->nulls = 0;                 // a comparison with NULL is never true
  memset(&v, 0, sizeof(v));
  if(c->dry && has_column(other))
    ;                             // some value: there is no row to take it from
  else if(evaluate(c, other, &v) < 0)
    return -1;
  else
    key = v.null ? 0 : value_key(&v);
  int exact = type_is_key(other->type);         // no other value has this key
  if(v.null || (exact && ((op == '<' && key == 0) || (op == '>' && key == ~0UL)))){
    out->n = 0;                   // no key at all
    return 0;
  }
  if(op == '=' || op == T_GE || op == '>')
    out->s[0].lo = key + (exact && op == '>');
  if(op == '=' || op == T_LE || op == '<')
    out->s[0].hi = key - (exact && op == '<');
  return 0;
}

// How much does it help to read only these ranges?  Without statistics the rule
// is simple: one value is better than a few, those better than a range, a range
// better than half of everything.
static int
ranges_score(struct range_set *r)
{
  int score = 8, points = 1;
  if(r->n == 0)
    return r->nulls ? 5 : 10;
  for(uint i = 0; i < r->n; i++){
    struct span *s = &r->s[i];
    int one = s->lo > 0 && s->hi < ~0UL ? 6 : s->lo > 0 || s->hi < ~0UL ? 4 : 0;
    points &= s->lo == s->hi;
    if(one < score)
      score = one;
  }
  score = points ? (r->n == 1 ? 8 : 7) : score;
  return r->nulls && score > 5 ? 5 : score;
}

static struct plan *
new_plan(enum plan_kind kind, struct plan *child)
{
  struct plan *p = palloc(sizeof(*p));
  if(p){
    p->kind = kind;
    p->child = child;
  }
  return p;
}

// The ranges that all of a scan's conditions leave together.
static int
quals_ranges(struct context *c, struct plan *p, int column, struct range_set *out)
{
  out->n = 1;
  out->s[0].lo = 0;
  out->s[0].hi = ~0UL;
  out->nulls = 1;
  for(uint i = 0; i < p->nquals; i++){
    if(column_ranges(c, p->quals[i], column, &range_levels[0], 1) < 0)
      return -1;
    combine_ranges(out, &range_levels[0], 1);
  }
  return 0;
}

// Choose between the keys of the rows, the indexes and the whole table.  In
// doubt the row keys are best: they lead to the rows directly.
static int
choose_index(struct statement *st, struct context *c, struct plan *p)
{
  static struct range_set r;
  struct table_def *t = statement_table(st, p->rel);
  int best = 0, dry = c->dry;
  p->table = t->id;
  p->nspans = 1;
  p->spans[0].lo = 0;
  p->spans[0].hi = ~0UL;
  p->nulls = 0;
  // For a later table there are no rows of the earlier ones to go by yet.
  c->dry = dry || p->rel > 0;
  for(int i = -1; i < (int)t->ncolumns; i++){
    int column = i < 0 ? t->rowkey : i;
    if(column < 0 || (i >= 0 && t->columns[i].index == INDEX_NONE))
      continue;
    if(quals_ranges(c, p, p->rel * ROW_VALUES + column, &r) < 0){
      c->dry = dry;
      return -1;
    }
    if(i < 0)
      r.nulls = 0;                // the key of a row is never NULL
    int score = ranges_score(&r);
    if(score > best){
      best = score;
      p->column = i + 1;
      p->nulls = r.nulls;
      p->nspans = r.n;
      memmove(p->spans, r.s, r.n * sizeof(r.s[0]));
    }
  }
  c->dry = dry;
  p->depends = best > 0 && p->rel > 0;
  return 0;
}

// Work out the ranges of a scan again, for the rows that the tables before it
// have now.
int
plan_ranges(struct statement *st, struct context *c, struct plan *p)
{
  static struct range_set r;
  struct table_def *t = statement_table(st, p->rel);
  int column = p->column ? (int)p->column - 1 : t->rowkey;
  if(quals_ranges(c, p, p->rel * ROW_VALUES + column, &r) < 0)
    return -1;
  p->nspans = r.n;
  p->nulls = p->column && r.nulls;
  memmove(p->spans, r.s, r.n * sizeof(r.s[0]));
  return 0;
}

// ---- which condition is checked where ----

static uint
last_table(struct expr *e)
{
  uint n = e->kind == E_COLUMN ? COLUMN_TABLE(e->index) :
           e->kind == E_SUBQUERY ? e->sub->last_table : 0, m;
  if(e->left && (m = last_table(e->left)) > n)
    n = m;
  if(e->right && (m = last_table(e->right)) > n)
    n = m;
  if(e->third && (m = last_table(e->third)) > n)
    n = m;
  return n;
}

// a AND b AND c is three conditions, and each can be checked as soon as the rows
// of its tables are there.  The earlier a row is dropped, the less work.
// rel: take only the conditions whose last table is this one; -1: all.
static int
add_quals(struct plan *p, struct expr *e, int split, int rel)
{
  uint n = 0;
  struct expr *part;
  for(part = e; split && part && part->kind == E_BINARY && part->op == OPERATOR_AND;
      part = part->left)
    n += rel < 0 || (int)last_table(part->right) == rel;
  n += part && (rel < 0 || (int)last_table(part) == rel);
  struct expr **quals = palloc((p->nquals + n + 1) * sizeof(*quals));
  if(quals == 0)
    return -1;
  memmove(quals, p->quals, p->nquals * sizeof(*quals));
  p->quals = quals;
  for(part = e; split && part && part->kind == E_BINARY && part->op == OPERATOR_AND;
      part = part->left)
    if(rel < 0 || (int)last_table(part->right) == rel)
      quals[p->nquals++] = part->right;
  if(part && (rel < 0 || (int)last_table(part) == rel))
    quals[p->nquals++] = part;
  return 0;
}

// The scans and joins of FROM.  *first: the scan of the first table.
static struct plan *
plan_from(struct statement *st, struct context *c, struct plan **first)
{
  struct plan *p = new_plan(P_SCAN, 0);
  // One table: WHERE stays in one piece, as the statement has it.
  if(p == 0 || add_quals(p, st->where, st->njoins > 0, st->njoins ? 0 : -1) < 0 ||
     choose_index(st, c, p) < 0)
    return 0;
  *first = p;
  for(uint i = 0; i < st->njoins; i++){
    struct join *j = &st->joins[i];
    struct plan *scan = new_plan(P_SCAN, 0), *join = new_plan(P_NEST_LOOP, p);
    if(scan == 0 || join == 0)
      return 0;
    scan->rel = join->rel = i + 1;
    join->inner = scan;
    join->left_join = j->left;
    // A partner is a row that meets ON.  WHERE is about the joined rows; only if
    // every row needs a partner does it come to the same thing.
    if(add_quals(scan, j->on, 0, -1) < 0 ||
       add_quals(j->left ? join : scan, st->where, 1, i + 1) < 0 ||
       choose_index(st, c, scan) < 0)
      return 0;
    p = join;
  }
  return p;
}

// Every scan gives its rows in the order of their keys.  Is that the order asked
// for?  The key is unique, so what follows it in ORDER BY decides nothing.
// A join keeps the order of its first table, but there the key can repeat.
static int
sorted_already(struct statement *st)
{
  return st->table.rowkey >= 0 && !st->order[0].descending &&
         is_column(st->order[0].expr, st->table.rowkey) &&
         (st->njoins == 0 || st->norder == 1);
}

int
plan_statement(struct statement *st, struct context *c, struct plan **plan)
{
  struct plan *p, *scan = 0;
  int all = 0;                    // some node needs every row of the scan
  if(st->kind == S_INSERT || st->table_name == 0)
    p = new_plan(P_RESULT, 0);
  else
    p = plan_from(st, c, &scan);
  if(p == 0)
    return -1;
  if(st->kind != S_SELECT){
    // The rows must all be found before the first one changes: a row that the
    // statement has moved must not be met a second time.
    all = 1;
    p = new_plan(P_MODIFY, p);
  } else if(st->grouped){
    all = 1;
    p = new_plan(P_AGGREGATE, p);
    if(p && st->norder){          // of the groups: they are not rows of a table
      p = new_plan(P_SORT, p);
      if(p)
        p->project = 1;
    }
  } else {
    if(scan && st->norder && !sorted_already(st)){
      all = 1;
      p = new_plan(P_SORT, p);
      if(p)
        p->project = st->njoins > 0;   // joined rows are not rows of a table
    }
    if(p && scan && st->for_update)
      p = new_plan(P_LOCK_ROWS, p);
  }
  if(p && st->kind == S_SELECT && (st->limit || st->offset)){
    p = new_plan(P_LIMIT, p);
    if(scan && !all)
      scan->first_rows = 1;
  }
  *plan = p;
  return p ? 0 : -1;
}

// ---- EXPLAIN ----

static char *
plan_name(struct statement *st, struct plan *p)
{
  static char *change[] = { [S_INSERT] = "Insert", [S_UPDATE] = "Update",
                            [S_DELETE] = "Delete" };
  struct table_def *t = statement_table(st, p->rel);
  char *line = palloc(160);
  if(line == 0)
    return 0;
  switch(p->kind){
  case P_RESULT:
    return "Result";
  case P_NEST_LOOP:
    return p->left_join ? "Nested Loop Left Join" : "Nested Loop";
  case P_LOCK_ROWS:
    return "LockRows";
  case P_AGGREGATE:
    return st->ngroup ? "HashAggregate" : "Aggregate";
  case P_SORT:
    return "Sort";
  case P_LIMIT:
    return "Limit";
  case P_MODIFY:
    format_text(line, 160, "%s on %s", change[st->kind], t->name);
    return line;
  case P_SCAN:
    break;
  }
  if(p->column)
    format_text(line, 160, "Index Scan using %s on %s",
                t->columns[p->column - 1].index_name, t->name);
  else if(p->nspans != 1 || p->spans[0].lo > 0 || p->spans[0].hi < ~0UL)
    format_text(line, 160, "Index Scan using %s_pkey on %s", t->name, t->name);
  else
    format_text(line, 160, "Seq Scan on %s", t->name);
  return line;
}

// One line per node, the top one first, laid out as PostgreSQL does: the nodes
// that a node takes its rows from are below it, further to the right.  Returns
// the number of lines, or -1.
static int
explain_node(struct statement *st, struct plan *p, uint base, uint depth,
             char **lines, uint n, uint max)
{
  char *name = plan_name(st, p), *line = palloc(200);
  uint indent = base + (depth ? 6 * (depth - 1) + 2 : 0);
  if(name == 0 || line == 0)
    return -1;
  if(n == max || indent > 100)
    return fail("54000", "the plan has more than %d nodes", max);
  memset(line, ' ', indent);
  format_text(line + indent, 200 - indent, depth ? "->  %s" : "%s", name);
  lines[n++] = line;
  int r = p->child ? explain_node(st, p->child, base, depth + 1, lines, n, max) :
                     (int)n;
  return r < 0 || p->inner == 0 ? r :
         explain_node(st, p->inner, base, depth + 1, lines, r, max);
}

// The plans of the subqueries, below the plan of their query: InitPlan for those
// that run once, SubPlan for those that run again and again.
static int
explain_subplans(struct statement *st, struct context *c, char **lines, int n,
                 uint max, uint *number)
{
  for(uint i = 0; n >= 0 && i < st->nsubs; i++){
    struct subquery *q = st->subs[i];
    struct context inner = { c->params, 0, 0, 0, 1, c, 0, 0 };
    struct plan *plan;
    char *line = palloc(40);
    if(line == 0 || plan_statement(&q->st, &inner, &plan) < 0)
      return -1;
    if((uint)n == max)
      return fail("54000", "the plan has more than %d nodes", max);
    format_text(line, 40, "  %s %d", q->correlated ? "SubPlan" : "InitPlan",
                ++*number);
    lines[n++] = line;
    if((n = explain_node(&q->st, plan, 2, 1, lines, n, max)) >= 0)
      n = explain_subplans(&q->st, &inner, lines, n, max, number);
  }
  return n;
}

int
explain_plan(struct statement *st, struct context *c, struct plan *plan,
             char **lines, uint max)
{
  uint number = 0;
  int n = explain_node(st, plan, 0, 0, lines, 0, max);
  return n < 0 ? n : explain_subplans(st, c, lines, n, max, &number);
}
