#include "user/mygres/mygres.h"
#include "user/mygres/nodes.h"

// Semantic analysis: resolve tables, columns and functions, and give every
// expression a type.  Quoted literals, NULL and parameters start out as unknown
// and take the type that their surroundings ask for, as in PostgreSQL.

struct scope {
  struct statement *st;
  struct params *params;
  int aggregates_allowed;
  int in_aggregate;
  int bare_column;                // a column outside any aggregate
  uint limit;                     // the last table whose columns can be used
  struct database *db;
  struct scope *parent;           // in a subquery: the query around it
  struct subquery *sub;           //   and what it is there
};

static int
is_integer(uint32 type)
{
  return type == TYPE_INT2 || type == TYPE_INT4 || type == TYPE_INT8;
}

// The type in which two operands are compared or computed, or 0.
static uint32
common_type(uint32 a, uint32 b)
{
  static uint32 order[] = { TYPE_INT2, TYPE_INT4, TYPE_INT8, TYPE_NUMERIC,
                            TYPE_DATE, TYPE_TIMESTAMP, TYPE_TIMESTAMPTZ };
  if(a == b)
    return a;
  if(type_category(a) != type_category(b))
    return 0;
  if(type_category(a) == 'S')
    return TYPE_TEXT;
  if(type_category(a) == 'N' && (is_real(a) || is_real(b)))
    return TYPE_FLOAT8;
  uint32 found = 0;
  uint n = 0;
  for(uint i = 0; i < sizeof(order) / sizeof(order[0]); i++)
    if(order[i] == a || order[i] == b){
      found = order[i];
      n++;
    }
  return n == 2 ? found : 0;
}

// Can one type be converted to another: explicitly, or also just to store it in a
// column?
static int
can_cast(uint32 from, uint32 to, int explicit)
{
  int a = type_category(from), b = type_category(to);
  if(from == to || b == 'S' || (a == 'N' && b == 'N'))
    return 1;
  if(a == 'D' && b == 'D')
    return from == TYPE_TIME ? 0 : from == TYPE_DATE ? to != TYPE_TIME : 1;
  if(!explicit)
    return 0;
  return a == 'S' || (from == TYPE_BOOL && to == TYPE_INT4) ||
         (from == TYPE_INT4 && to == TYPE_BOOL);
}

// Give an expression of unknown type a type.
static int
decide(struct scope *sc, struct expr *e, uint32 type)
{
  if(e->type != TYPE_UNKNOWN)
    return 0;
  if(e->kind == E_PARAM && sc->params->types[e->index] == 0)
    sc->params->types[e->index] = type;
  else if(e->kind == E_CONST && value_cast(&e->value, type, &e->value) < 0)
    return -1;
  e->type = type;
  return 0;
}

static struct expr *
add_cast(struct expr *e, uint32 type)
{
  struct expr *cast = palloc(sizeof(*cast));
  if(cast){
    cast->kind = E_CAST;
    cast->type = type;
    cast->typmod = -1;
    cast->op = 1;                 // not written by the user
    cast->left = e;
  }
  return cast;
}

// Convert *e unless its values look the same in the other type.
static int
convert(struct expr **e, uint32 type)
{
  uint32 from = (*e)->type;
  if(from == type || (is_integer(from) && is_integer(type) &&
                      type_width(from) < type_width(type)) ||
     (from == TYPE_VARCHAR && type == TYPE_TEXT))
    return 0;
  return (*e = add_cast(*e, type)) ? 0 : -1;
}

// Convert *e to the type of a column.
static int
assign(struct scope *sc, struct expr **e, struct column *c)
{
  if(decide(sc, *e, c->type) < 0)
    return -1;
  uint32 type = (*e)->type;
  if(type == c->type && (c->typmod < 0 || (*e)->typmod == c->typmod))
    return 0;
  if(!can_cast(type, c->type, 0))
    return fail("42804", "column \"%s\" is of type %s but expression is of type "
                "%s", c->name, type_name(c->type), type_name(type));
  if((*e = add_cast(*e, c->type)) == 0)
    return -1;
  (*e)->typmod = c->typmod;
  return 0;
}

static int
expect_type(struct scope *sc, struct expr *e, uint32 type, char *where)
{
  if(decide(sc, e, type) < 0)
    return -1;
  if(e->type == type || (type == TYPE_INT8 && is_integer(e->type)))
    return 0;
  return fail("42804", "argument of %s must be type %s, not type %s", where,
              type_name(type), type_name(e->type));
}

static int
no_operator(struct expr *e, char *name)
{
  return fail("42883", "operator does not exist: %s %s %s",
              type_name(e->left->type), name, type_name(e->right->type));
}

static char *
operator_name(int op)
{
  static char one[2];
  switch(op){
  case T_NE: return "<>";
  case T_LE: return "<=";
  case T_GE: return ">=";
  case T_CONCAT: return "||";
  case OPERATOR_AND: return "AND";
  case OPERATOR_OR: return "OR";
  case OPERATOR_LIKE: return "LIKE";
  }
  one[0] = op;
  return one;
}

static int
resolve_binary(struct scope *sc, struct expr *e)
{
  struct expr *l = e->left, *r = e->right;
  char *name = operator_name(e->op);
  switch(e->op){
  case OPERATOR_AND:
  case OPERATOR_OR:
    e->type = TYPE_BOOL;
    return expect_type(sc, l, TYPE_BOOL, name) < 0 ? -1 :
           expect_type(sc, r, TYPE_BOOL, name);
  case OPERATOR_LIKE:
    e->type = TYPE_BOOL;
    if(decide(sc, l, TYPE_TEXT) < 0 || decide(sc, r, TYPE_TEXT) < 0)
      return -1;
    if(type_category(l->type) != 'S' || type_category(r->type) != 'S')
      return no_operator(e, name);
    return convert(&e->left, TYPE_TEXT) < 0 ? -1 : convert(&e->right, TYPE_TEXT);
  case T_CONCAT:
    e->type = TYPE_TEXT;
    if(l->type == TYPE_BYTEA || r->type == TYPE_BYTEA){
      e->type = TYPE_BYTEA;
      if(decide(sc, l, TYPE_BYTEA) < 0 || decide(sc, r, TYPE_BYTEA) < 0)
        return -1;
      return l->type == r->type ? 0 : no_operator(e, name);
    }
    if(decide(sc, l, TYPE_TEXT) < 0 || decide(sc, r, TYPE_TEXT) < 0)
      return -1;
    if(type_category(l->type) != 'S' && type_category(r->type) != 'S')
      return no_operator(e, name);
    return convert(&e->left, TYPE_TEXT) < 0 ? -1 : convert(&e->right, TYPE_TEXT);
  }
  int compare = e->op == '=' || e->op == '<' || e->op == '>' || e->op == T_NE ||
                e->op == T_LE || e->op == T_GE;
  uint32 left = l->type, right = r->type;
  if(!compare && (left == TYPE_DATE || right == TYPE_DATE)){
    // date + n, n + date, date - n, date - date
    if(decide(sc, l, e->op == '+' ? TYPE_INT4 : TYPE_DATE) < 0 ||
       decide(sc, r, e->op == '+' ? TYPE_INT4 : TYPE_DATE) < 0)
      return -1;
    int days = l->type == TYPE_DATE && r->type == TYPE_DATE;
    e->type = days ? TYPE_INT4 : TYPE_DATE;
    if((e->op == '-' && l->type == TYPE_DATE && (days || is_integer(r->type))) ||
       (e->op == '+' && (is_integer(l->type) || is_integer(r->type))))
      return 0;
    return no_operator(e, name);
  }
  uint32 fallback = compare ? TYPE_TEXT : TYPE_INT4;
  if(decide(sc, l, right == TYPE_UNKNOWN ? fallback :
                   right == TYPE_VARCHAR ? TYPE_TEXT : right) < 0 ||
     decide(sc, r, l->type == TYPE_VARCHAR ? TYPE_TEXT : l->type) < 0)
    return -1;
  uint32 type = common_type(l->type, r->type);
  if(type == 0 || (!compare && type_category(type) != 'N') ||
     (e->op == '%' && is_real(type)))
    return no_operator(e, name);
  e->type = compare ? TYPE_BOOL : type;
  return convert(&e->left, type) < 0 ? -1 : convert(&e->right, type);
}

static int
resolve_function(struct scope *sc, struct expr *e)
{
  static struct { char *name; int arguments; uint32 argument, result; } list[] = {
    { "version", 0, 0, TYPE_TEXT }, { "current_database", 0, 0, TYPE_TEXT },
    { "current_schema", 0, 0, TYPE_TEXT }, { "set_config", 3, TYPE_TEXT, TYPE_TEXT },
    { "pg_backend_pid", 0, 0, TYPE_INT4 }, { "length", 1, TYPE_TEXT, TYPE_INT4 },
    { "lower", 1, TYPE_TEXT, TYPE_TEXT }, { "upper", 1, TYPE_TEXT, TYPE_TEXT },
    { "round", 1, TYPE_NUMERIC, TYPE_NUMERIC },
    { "round", 2, TYPE_NUMERIC, TYPE_NUMERIC }, { "pg_typeof", 1, 0, TYPE_TEXT },
    { "gen_random_uuid", 0, 0, TYPE_UUID }, { "octet_length", 1, TYPE_BYTEA, TYPE_INT4 },
    { "txid_snapshot", 0, 0, TYPE_INT8 },
  };
  for(uint i = 0; i < sizeof(list) / sizeof(list[0]); i++){
    if(strcmp(list[i].name, e->name) != 0 || list[i].arguments != e->index)
      continue;
    e->type = list[i].result;
    e->op = i;
    uint32 want = list[i].argument;
    if(want == 0)                 // pg_typeof takes everything
      return 0;
    if(want == TYPE_NUMERIC){
      if(decide(sc, e->left, want) < 0 ||
         (e->right && expect_type(sc, e->right, TYPE_INT4, e->name) < 0))
        return -1;
      return type_category(e->left->type) == 'N' ? convert(&e->left, want) :
             expect_type(sc, e->left, want, e->name);
    }
    if(e->left && type_category(e->left->type) == 'S' && want == TYPE_TEXT &&
       convert(&e->left, want) < 0)
      return -1;
    if(e->left && e->left->type != TYPE_VARCHAR &&
       expect_type(sc, e->left, want, e->name) < 0)
      return -1;
    if(e->right && expect_type(sc, e->right, want, e->name) < 0)
      return -1;
    return e->third ? expect_type(sc, e->third, TYPE_BOOL, e->name) : 0;
  }
  return fail("42883", "function %s does not exist with these arguments", e->name);
}

static int resolve(struct scope *sc, struct expr *e);

static int
resolve_aggregate(struct scope *sc, struct expr *e)
{
  if(!sc->aggregates_allowed || sc->in_aggregate)
    return fail("42803", "aggregate function %s is not allowed here", e->name);
  if(sc->st->naggregates == MAX_AGGREGATES)
    return fail("54000", "at most %d aggregates", MAX_AGGREGATES);
  sc->in_aggregate = 1;
  if(e->left && (resolve(sc, e->left) < 0 || decide(sc, e->left, TYPE_TEXT) < 0))
    return -1;
  sc->in_aggregate = 0;
  uint32 type = e->left ? e->left->type : 0;
  if(e->name[0] == 'c')
    e->type = TYPE_INT8;
  else if(e->name[0] == 's' || e->name[0] == 'a'){
    if(type_category(type) != 'N')
      return fail("42883", "function %s(%s) does not exist", e->name,
                  type_name(type));
    if(e->name[0] == 's')
      e->type = type == TYPE_INT2 || type == TYPE_INT4 ? TYPE_INT8 :
                type == TYPE_INT8 ? TYPE_NUMERIC : type;
    else
      e->type = is_real(type) ? TYPE_FLOAT8 : TYPE_NUMERIC;
    if(e->type != TYPE_INT8 && convert(&e->left, e->type) < 0)
      return -1;
  } else {
    if(type == TYPE_BOOL || type == TYPE_BYTEA || type == TYPE_UUID)
      return fail("42883", "function %s(%s) does not exist", e->name,
                  type_name(type));
    e->type = type == TYPE_VARCHAR ? TYPE_TEXT : type;
  }
  e->op = e->name[0] == 'm' ? e->name[1] :
          e->name[0] == 'a' ? 'v' : e->name[0];      // c, s, v, i(n), a(x)
  e->index = sc->st->naggregates;
  sc->st->aggregates[sc->st->naggregates++] = e;
  return 0;
}

// What the statement calls a table.
static char *
table_label(struct statement *st, uint rel)
{
  char *alias = rel ? st->joins[rel - 1].alias : st->alias;
  return alias ? alias : statement_table(st, rel)->name;
}

static char *system_names[SYSTEM_COLUMNS] = { "xmin", "ctid" };

// Find a column of the tables in FROM, by name or table.name.  A name that no
// column has may be a system column.  Returns its
// number among all their columns; -2: FROM has no such table, -3: no such column.
static int
from_column(struct statement *st, struct expr *e)
{
  char *table = e->value.text;
  int found = -1, known = 0;
  for(uint rel = 0; st->table_name && rel <= st->njoins; rel++){
    struct table_def *t = statement_table(st, rel);
    if(table && strcmp(table, table_label(st, rel)) != 0)
      continue;
    known = 1;
    int column = -1;
    for(uint i = 0; i < t->ncolumns; i++)
      if(strcmp(t->columns[i].name, e->name) == 0)
        column = i;
    for(uint i = 0; column < 0 && i < SYSTEM_COLUMNS; i++)
      if(strcmp(system_names[i], e->name) == 0)
        column = MAX_COLUMNS + i;
    if(column < 0)
      continue;
    if(found >= 0)
      return fail("42702", "column reference \"%s\" is ambiguous", e->name);
    found = rel * ROW_VALUES + column;
  }
  return table && !known ? -2 : found >= 0 ? found : -3;
}

// A name is looked up in the query that it is in, then in the query around that,
// and so on.  A column from further out makes the subquery correlated.
static int
resolve_name(struct scope *sc, struct expr *e)
{
  struct scope *s = sc;
  int n = from_column(s->st, e), first = n;
  uint up = 0;
  while(n < -1 && s->parent){
    s = s->parent;
    up++;
    n = s->st->kind == S_INSERT ? -3 : from_column(s->st, e);
  }
  if(n == -1)
    return -1;
  if(n < 0)
    return first == -2 ?
           fail("42P01", "missing FROM-clause entry for table \"%s\"",
                e->value.text) :
           fail("42703", "column \"%s\" does not exist", e->name);
  e->index = n;
  if(COLUMN_OF(n) >= MAX_COLUMNS){
    uint which = COLUMN_OF(n) - MAX_COLUMNS;
    e->type = which == SYSTEM_XMIN ? TYPE_INT8 : TYPE_TEXT;
    e->typmod = -1;
    s->st->system |= 1U << which;
  } else {
    struct column *column = &statement_table(s->st, COLUMN_TABLE(n))
                               ->columns[COLUMN_OF(n)];
    e->type = column->type;
    e->typmod = column->typmod;
  }
  if(s->limit < COLUMN_TABLE(n))
    return fail("42P01", "invalid reference to FROM-clause entry for table "
                         "\"%s\": its rows are not there yet at this JOIN",
                table_label(s->st, COLUMN_TABLE(n)));
  if(!s->in_aggregate)
    s->bare_column = 1;
  if(up == 0)
    return 0;
  e->kind = E_OUTER;
  e->op = up;
  for(s = sc; up; s = s->parent, up--){
    s->sub->correlated = 1;
    if(up == 1 && s->sub->last_table < COLUMN_TABLE(n))
      s->sub->last_table = COLUMN_TABLE(n);
  }
  return 0;
}

static int analyze_query(struct scope *sc);
static int resolve(struct scope *sc, struct expr *e);

static int
resolve_subquery(struct scope *sc, struct expr *e)
{
  struct subquery *q = e->sub;
  struct statement *st = sc->st, *top;
  struct scope inner, *s;
  uint depth = 0;
  memset(&inner, 0, sizeof(inner));
  inner.st = &q->st;
  inner.params = sc->params;
  inner.db = sc->db;
  inner.parent = sc;
  inner.sub = q;
  if(st->nsubs == MAX_SUBQUERIES)
    return fail("54000", "at most %d subqueries in a query", MAX_SUBQUERIES);
  st->subs[st->nsubs++] = q;
  if(analyze_query(&inner) < 0)
    return -1;
  if(q->st.for_update)
    return fail("0A000", "FOR UPDATE is not supported in a subquery");
  if(e->op != 'e' && q->st.ntargets != 1)
    return fail("42601", "subquery must return only one column");
  // A statement must not see what it has changed itself.  A subquery that is
  // computed before the statement starts cannot; any other could.
  for(s = sc; s->parent; s = s->parent)
    depth++;
  top = s->st;
  for(uint rel = 0; top->kind != S_SELECT && q->st.table_name &&
                    rel <= q->st.njoins; rel++)
    if(statement_table(&q->st, rel)->id == top->table.id &&
       (depth > 0 || q->correlated))
      return fail("0A000", "a subquery that reads the table that the statement "
                           "changes must not depend on the rows around it");
  e->type = TYPE_BOOL;
  if(e->op == 's'){
    e->type = q->st.targets[0].expr->type;
    e->typmod = q->st.targets[0].expr->typmod;
  }
  if(e->op != 'i')
    return 0;
  q->hold->type = q->st.targets[0].expr->type;
  q->hold->typmod = q->st.targets[0].expr->typmod;
  return resolve(sc, e->left);
}

static int
resolve_column(struct table_def *t, char *name)
{
  for(uint i = 0; i < t->ncolumns; i++)
    if(strcmp(t->columns[i].name, name) == 0)
      return i;
  return fail("42703", "column \"%s\" does not exist", name);
}

// Resolve an expression.  IN and BETWEEN use one operand several times; a node
// that already has a type is done.
static int
resolve(struct scope *sc, struct expr *e)
{
  uint32 type;
  switch(e->kind){
  case E_CONST:
    return 0;
  case E_PARAM:
    if(sc->params->count <= (uint)e->index)
      sc->params->count = e->index + 1;
    type = sc->params->types[e->index];
    e->type = type ? type : TYPE_UNKNOWN;
    return 0;
  case E_COLUMN:
    return resolve_name(sc, e);
  case E_OUTER:
  case E_HOLD:
    return 0;
  case E_SUBQUERY:
    return resolve_subquery(sc, e);
  case E_AGGREGATE:
    return e->type ? 0 : resolve_aggregate(sc, e);
  }
  if((e->left && resolve(sc, e->left) < 0) ||
     (e->right && resolve(sc, e->right) < 0) ||
     (e->third && resolve(sc, e->third) < 0))
    return -1;
  switch(e->kind){
  case E_NOT:
    e->type = TYPE_BOOL;
    return expect_type(sc, e->left, TYPE_BOOL, "NOT");
  case E_IS_NULL:
    e->type = TYPE_BOOL;
    return decide(sc, e->left, TYPE_TEXT);
  case E_NEGATE:
    if(decide(sc, e->left, TYPE_INT4) < 0)
      return -1;
    e->type = e->left->type;
    return type_category(e->type) == 'N' ? 0 :
           fail("42883", "operator does not exist: - %s", type_name(e->type));
  case E_CAST:
    if(decide(sc, e->left, e->type) < 0)
      return -1;
    if(!can_cast(e->left->type, e->type, 1))
      return fail("42846", "cannot cast type %s to %s", type_name(e->left->type),
                  type_name(e->type));
    return 0;
  case E_FUNCTION:
    return e->type ? 0 : resolve_function(sc, e);
  }
  return resolve_binary(sc, e);
}

// Do two expressions say the same thing?  Both are resolved.
static int
same_expr(struct expr *a, struct expr *b)
{
  if(a == b)
    return 1;
  if(a == 0 || b == 0 || a->kind != b->kind || a->type != b->type)
    return 0;
  switch(a->kind){
  case E_CONST:
    if(a->value.null != b->value.null ||
       (!a->value.null && value_compare(&a->value, &b->value) != 0))
      return 0;
    break;
  case E_PARAM:
  case E_COLUMN:
  case E_GROUP:
    return a->index == b->index;
  case E_AGGREGATE:
  case E_SUBQUERY:
    return 0;
  case E_CAST:
    if(a->typmod != b->typmod)
      return 0;
    break;
  default:
    if(a->op != b->op || a->index != b->index)
      return 0;
  }
  return same_expr(a->left, b->left) && same_expr(a->right, b->right) &&
         same_expr(a->third, b->third);
}

// With GROUP BY, what is selected is computed once for each group, so it can
// only use the GROUP BY items, which are the same for all rows of the group, and
// aggregates.  Replace each use of an item by a reference to its value.
static int
regroup(struct statement *st, struct expr **e)
{
  if(*e == 0 || (*e)->kind == E_AGGREGATE || (*e)->kind == E_GROUP)
    return 0;
  for(uint i = 0; i < st->ngroup; i++)
    if(same_expr(*e, st->group[i])){
      struct expr *g = palloc(sizeof(*g));
      if(g == 0)
        return -1;
      *g = **e;
      g->kind = E_GROUP;
      g->index = i;
      g->left = g->right = g->third = 0;
      *e = g;
      return 0;
    }
  if((*e)->kind == E_SUBQUERY && (*e)->sub->correlated)
    return fail("0A000", "a subquery that uses the columns of a query with "
                         "GROUP BY or aggregates is not supported there");
  if((*e)->kind == E_COLUMN)
    return fail("42803", "column \"%s\" must appear in the GROUP BY clause or be "
                         "used in an aggregate function", (*e)->name);
  return regroup(st, &(*e)->left) < 0 || regroup(st, &(*e)->right) < 0 ?
         -1 : regroup(st, &(*e)->third);
}

// A number is a position in the SELECT list, and a name may be the name of one
// of its items: ORDER BY and GROUP BY.
static int
select_item(struct statement *st, struct expr **e, char *where)
{
  if((*e)->kind == E_CONST){
    if((*e)->type != TYPE_INT4 || (*e)->value.number < 1 ||
       (*e)->value.number > st->ntargets)
      return fail("42P10", "%s position is not in select list", where);
    *e = st->targets[(*e)->value.number - 1].expr;
    return 1;
  }
  for(uint j = 0; j < st->ntargets; j++)
    if((*e)->kind == E_COLUMN && (*e)->value.text == 0 &&
       strcmp((*e)->name, st->targets[j].name) == 0){
      *e = st->targets[j].expr;
      return 1;
    }
  return 0;
}

static int
analyze_select(struct scope *sc)
{
  struct statement *st = sc->st;
  for(uint rel = 0; st->star && rel <= st->njoins; rel++){
    struct table_def *t = statement_table(st, rel);
    for(uint i = 0; i < t->ncolumns; i++){
      struct expr *e = palloc(sizeof(*e));
      if(e == 0)
        return -1;
      if(st->ntargets == MAX_TARGETS)
        return fail("54011", "at most %d columns can be selected", MAX_TARGETS);
      e->kind = E_COLUMN;
      e->typmod = -1;
      e->name = t->columns[i].name;
      e->value.text = table_label(st, rel);
      st->targets[st->ntargets].name = e->name;
      st->targets[st->ntargets++].expr = e;
    }
  }
  sc->aggregates_allowed = 1;
  for(uint i = 0; i < st->ntargets; i++)
    if(resolve(sc, st->targets[i].expr) < 0 ||
       decide(sc, st->targets[i].expr, TYPE_TEXT) < 0)
      return -1;
  for(uint i = 0; i < st->norder; i++){
    struct expr **e = &st->order[i].expr;
    int r = select_item(st, e, "ORDER BY");
    if(r < 0 || (r == 0 && (resolve(sc, *e) < 0 || decide(sc, *e, TYPE_TEXT) < 0)))
      return -1;
  }
  if(st->having && (resolve(sc, st->having) < 0 ||
                    expect_type(sc, st->having, TYPE_BOOL, "HAVING") < 0))
    return -1;
  sc->aggregates_allowed = 0;
  for(uint i = 0; i < st->ngroup; i++){
    struct expr **e = &st->group[i];
    int r = select_item(st, e, "GROUP BY");
    if(r < 0 || (r == 0 && (resolve(sc, *e) < 0 || decide(sc, *e, TYPE_TEXT) < 0)))
      return -1;
    if(r == 1 && (*e)->kind == E_AGGREGATE)
      return fail("42803", "aggregate functions are not allowed in GROUP BY");
  }
  if(st->distinct){
    // The same as grouping by everything that is selected.
    if(st->ngroup || st->naggregates || st->having)
      return fail("0A000", "DISTINCT with GROUP BY or aggregate functions is "
                           "not supported");
    if(st->ntargets > MAX_GROUP)
      return fail("54000", "DISTINCT on at most %d columns", MAX_GROUP);
    for(uint i = 0; i < st->ntargets; i++)
      st->group[st->ngroup++] = st->targets[i].expr;
  }
  st->grouped = st->ngroup || st->naggregates || st->having;
  if(st->grouped){
    if(st->for_update)
      return fail("0A000", "FOR UPDATE is not allowed with GROUP BY, DISTINCT "
                           "or aggregate functions");
    for(uint i = 0; i < st->ntargets; i++)
      if(regroup(st, &st->targets[i].expr) < 0)
        return -1;
    for(uint i = 0; i < st->norder; i++)
      if(regroup(st, &st->order[i].expr) < 0)
        return -1;
    if(regroup(st, &st->having) < 0)
      return -1;
  }
  struct expr *counts[2] = { st->limit, st->offset };
  for(uint i = 0; i < 2; i++){
    sc->bare_column = 0;
    if(counts[i] &&
       (resolve(sc, counts[i]) < 0 ||
        expect_type(sc, counts[i], TYPE_INT8, i ? "OFFSET" : "LIMIT") < 0))
      return -1;
    if(sc->bare_column)
      return fail("42P10", "argument of LIMIT and OFFSET must not contain columns");
  }
  return 0;
}

static int
analyze_insert(struct scope *sc)
{
  struct statement *st = sc->st;
  struct table_def *t = &st->table;
  int listed = st->ncolumns;
  if(!listed)
    st->ncolumns = t->ncolumns;
  for(uint i = 0; i < st->ncolumns; i++){
    st->columns[i] = listed ? resolve_column(t, st->column_names[i]) : (int)i;
    if(st->columns[i] < 0)
      return -1;
    for(uint j = 0; j < i; j++)
      if(st->columns[j] == st->columns[i])
        return fail("42701", "column \"%s\" specified more than once",
                    st->column_names[i]);
  }
  for(struct insert_row *row = st->rows; row; row = row->next){
    if(row->count > st->ncolumns || (listed && row->count < st->ncolumns))
      return fail("42601", "INSERT has %s expressions than target columns",
                  row->count > st->ncolumns ? "more" : "fewer");
    for(uint i = 0; i < row->count; i++){
      if(resolve(sc, row->values[i]) < 0)
        return -1;
      if(sc->bare_column)
        return fail("42703", "a column cannot be used in VALUES");
      if(assign(sc, &row->values[i], &t->columns[st->columns[i]]) < 0)
        return -1;
    }
  }
  return 0;
}

static int
analyze_update(struct scope *sc)
{
  struct statement *st = sc->st;
  for(uint i = 0; i < st->ntargets; i++){
    struct target *t = &st->targets[i];
    if((st->columns[i] = resolve_column(&st->table, t->name)) < 0)
      return -1;
    for(uint j = 0; j < i; j++)
      if(st->columns[j] == st->columns[i])
        return fail("42601", "multiple assignments to same column \"%s\"", t->name);
    if(resolve(sc, t->expr) < 0 ||
       assign(sc, &t->expr, &st->table.columns[st->columns[i]]) < 0)
      return -1;
  }
  return 0;
}

// One query: the statement, or a subquery.
static int
analyze_query(struct scope *sc)
{
  struct database *db = sc->db;
  struct statement *st = sc->st;
  int r = 0;
  if(st->table_name){
    if(catalog_get(db, st->table_name, &st->table) < 0)
      return -1;
    if((st->kind != S_SELECT || st->for_update) && st->table.id != KV_TABLE &&
       st->table.id < FIRST_TABLE)
      return fail("42501", "permission denied: \"%s\" is a system catalog",
                  st->table_name);
  }
  for(uint i = 0; i < st->njoins; i++)
    if(catalog_get(db, st->joins[i].table_name, &st->joins[i].table) < 0)
      return -1;
  for(uint i = 0; i < st->njoins; i++){
    struct join *j = &st->joins[i];
    for(uint rel = 0; rel <= i; rel++)
      if(strcmp(table_label(st, rel), table_label(st, i + 1)) == 0)
        return fail("42712", "table name \"%s\" specified more than once",
                    table_label(st, i + 1));
    // ON sees the tables up to its own.
    sc->limit = i + 1;
    if(j->on && (resolve(sc, j->on) < 0 ||
                 expect_type(sc, j->on, TYPE_BOOL, "JOIN/ON") < 0))
      return -1;
  }
  sc->limit = st->njoins;
  if(st->njoins && st->for_update)
    return fail("0A000", "FOR UPDATE is not supported with a join");
  // WHERE first: it must not see aggregates.
  if(st->where && (resolve(sc, st->where) < 0 ||
                   expect_type(sc, st->where, TYPE_BOOL, "WHERE") < 0))
    return -1;
  sc->bare_column = 0;
  if(st->kind == S_SELECT)
    r = analyze_select(sc);
  if(st->kind == S_INSERT)
    r = analyze_insert(sc);
  if(st->kind == S_UPDATE)
    r = analyze_update(sc);
  return r;
}

int
analyze(struct database *db, struct statement *st, struct params *params)
{
  struct scope sc;
  if(st->kind != S_SELECT && st->kind != S_INSERT && st->kind != S_UPDATE &&
     st->kind != S_DELETE)
    return 0;
  memset(&sc, 0, sizeof(sc));
  sc.st = st;
  sc.params = params;
  sc.db = db;
  if(analyze_query(&sc) < 0)
    return -1;
  for(uint i = 0; i < params->count; i++)
    if(params->types[i] == 0)
      params->types[i] = TYPE_TEXT;
  return 0;
}
