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

// ---- which keys to look at ----

// Values of a column for which a condition can be true, as ranges of
// value_key(): ascending, and neither touching nor overlapping.  n == 0: none.
struct range_set {
  uint n;
  struct span s[MAX_RANGES];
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
  return e && (e->kind == E_COLUMN || e->kind == E_AGGREGATE ||
               has_column(e->left) || has_column(e->right) ||
               has_column(e->third));
}

// a AND b: what both allow.  a OR b: what either allows.  The result goes to a.
// More ranges than fit become the one range around all of them, which is still
// right: every row is checked against the condition anyway.
static void
combine_ranges(struct range_set *a, struct range_set *b, int and)
{
  static struct span all[2 * MAX_RANGES];
  uint n = 0, i = 0, j = 0;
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

// The ranges of a column that the condition e leaves.  They may be too large,
// but never too small.
static int
column_ranges(struct context *c, struct expr *e, int column,
              struct range_set *out)
{
  out->n = 1;
  out->s[0].lo = 0;
  out->s[0].hi = ~0UL;
  if(e == 0 || e->kind != E_BINARY)
    return 0;
  if(e->op == OPERATOR_AND || e->op == OPERATOR_OR){
    struct range_set *right = palloc(sizeof(*right));
    if(right == 0 || column_ranges(c, e->left, column, out) < 0 ||
       column_ranges(c, e->right, column, right) < 0)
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
     has_column(other))
    return 0;
  struct value v;
  if(evaluate(c, other, &v) < 0)
    return -1;
  uint64 key = v.null ? 0 : value_key(&v);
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
    return 10;
  for(uint i = 0; i < r->n; i++){
    struct span *s = &r->s[i];
    int one = s->lo > 0 && s->hi < ~0UL ? 6 : s->lo > 0 || s->hi < ~0UL ? 4 : 0;
    points &= s->lo == s->hi;
    if(one < score)
      score = one;
  }
  return points ? (r->n == 1 ? 8 : 7) : score;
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

// Choose between the keys of the rows, the indexes and the whole table.  In
// doubt the row keys are best: they lead to the rows directly.
static struct plan *
plan_scan(struct context *c, struct statement *st)
{
  struct table_def *t = &st->table;
  struct plan *p = new_plan(P_SCAN, 0);
  struct range_set *r = palloc(sizeof(*r));
  int best = 0;
  if(p == 0 || r == 0)
    return 0;
  p->table = t->id;
  p->nspans = 1;
  p->spans[0].hi = ~0UL;
  for(int i = -1; i < (int)t->ncolumns; i++){
    int column = i < 0 ? t->rowkey : i;
    if(column < 0 || (i >= 0 && t->columns[i].index == INDEX_NONE))
      continue;
    if(column_ranges(c, st->where, column, r) < 0)
      return 0;
    int score = ranges_score(r);
    if(score > best){
      best = score;
      p->column = i + 1;
      p->nspans = r->n;
      memmove(p->spans, r->s, r->n * sizeof(r->s[0]));
    }
  }
  return p;
}

// Every scan gives its rows in the order of their keys.  Is that the order asked
// for?  The key is unique, so what follows it in ORDER BY decides nothing.
static int
sorted_already(struct statement *st)
{
  return st->table.rowkey >= 0 && !st->order[0].descending &&
         is_column(st->order[0].expr, st->table.rowkey);
}

int
plan_statement(struct statement *st, struct params *params, struct plan **plan)
{
  struct context c = { params, 0, 0 };
  struct plan *p, *scan = 0;
  int all = 0;                    // some node needs every row of the scan
  if(st->kind == S_INSERT || st->table_name == 0)
    p = new_plan(P_RESULT, 0);
  else
    p = scan = plan_scan(&c, st);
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
  struct table_def *t = &st->table;
  char *line = palloc(160);
  if(line == 0)
    return 0;
  switch(p->kind){
  case P_RESULT:
    return "Result";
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

// One line per node, the top one first, laid out as PostgreSQL does.  Returns
// the number of lines, or 0 after fail().
uint
explain_plan(struct statement *st, struct plan *plan, char **lines, uint max)
{
  uint n = 0;
  for(struct plan *p = plan; p && n < max; p = p->child, n++){
    char *name = plan_name(st, p), *line = palloc(200);
    if(name == 0 || line == 0)
      return 0;
    uint indent = n ? 6 * (n - 1) + 2 : 0;
    memset(line, ' ', indent);
    format_text(line + indent, 200 - indent, n ? "->  %s" : "%s", name);
    lines[n] = line;
  }
  return n;
}
