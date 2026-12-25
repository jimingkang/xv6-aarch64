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
};

static int
is_integer(uint32 type)
{
  return type == TYPE_INT4 || type == TYPE_INT8;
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
    cast->left = e;
  }
  return cast;
}

// Convert *e to the type of a column.
static int
assign(struct scope *sc, struct expr **e, struct column *c)
{
  if(decide(sc, *e, c->type) < 0)
    return -1;
  uint32 type = (*e)->type;
  if(type == c->type)
    return 0;
  if((is_integer(type) && is_integer(c->type)) || c->type == TYPE_TEXT)
    return (*e = add_cast(*e, c->type)) ? 0 : -1;
  return fail("42804", "column \"%s\" is of type %s but expression is of type %s",
              c->name, type_name(c->type), type_name(type));
}

static int
expect_type(struct scope *sc, struct expr *e, uint32 type, char *where)
{
  if(decide(sc, e, type) < 0)
    return -1;
  if(e->type == type || (type == TYPE_INT8 && e->type == TYPE_INT4))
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
    return l->type == TYPE_TEXT && r->type == TYPE_TEXT ? 0 :
           no_operator(e, name);
  case T_CONCAT:
    e->type = TYPE_TEXT;
    if(decide(sc, l, TYPE_TEXT) < 0 || decide(sc, r, TYPE_TEXT) < 0)
      return -1;
    if(l->type != TYPE_TEXT && r->type != TYPE_TEXT)
      return no_operator(e, name);
    if(l->type != TYPE_TEXT && (e->left = add_cast(l, TYPE_TEXT)) == 0)
      return -1;
    if(r->type != TYPE_TEXT && (e->right = add_cast(r, TYPE_TEXT)) == 0)
      return -1;
    return 0;
  }
  int compare = e->op == '=' || e->op == '<' || e->op == '>' || e->op == T_NE ||
                e->op == T_LE || e->op == T_GE;
  uint32 fallback = compare ? TYPE_TEXT : TYPE_INT4;
  if(decide(sc, l, r->type == TYPE_UNKNOWN ? fallback : r->type) < 0 ||
     decide(sc, r, l->type) < 0)
    return -1;
  int integers = is_integer(l->type) && is_integer(r->type);
  if(compare){
    e->type = TYPE_BOOL;
    return integers || l->type == r->type ? 0 : no_operator(e, name);
  }
  e->type = l->type == TYPE_INT8 || r->type == TYPE_INT8 ? TYPE_INT8 : TYPE_INT4;
  return integers ? 0 : no_operator(e, name);
}

static int
resolve_function(struct scope *sc, struct expr *e)
{
  static struct { char *name; int arguments; uint32 argument, result; } list[] = {
    { "version", 0, 0, TYPE_TEXT }, { "current_database", 0, 0, TYPE_TEXT },
    { "current_schema", 0, 0, TYPE_TEXT }, { "set_config", 3, TYPE_TEXT, TYPE_TEXT },
    { "pg_backend_pid", 0, 0, TYPE_INT4 }, { "length", 1, TYPE_TEXT, TYPE_INT4 },
    { "lower", 1, TYPE_TEXT, TYPE_TEXT }, { "upper", 1, TYPE_TEXT, TYPE_TEXT },
  };
  for(uint i = 0; i < sizeof(list) / sizeof(list[0]); i++){
    if(strcmp(list[i].name, e->name) != 0 || list[i].arguments != e->index)
      continue;
    e->type = list[i].result;
    e->op = i;
    if(e->left && expect_type(sc, e->left, list[i].argument, e->name) < 0)
      return -1;
    if(e->right && expect_type(sc, e->right, list[i].argument, e->name) < 0)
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
  if(strcmp(e->name, "avg") == 0)
    return fail("0A000", "avg is not supported; use sum and count");
  if(sc->st->naggregates == MAX_AGGREGATES)
    return fail("54000", "at most %d aggregates", MAX_AGGREGATES);
  sc->in_aggregate = 1;
  if(e->left && (resolve(sc, e->left) < 0 || decide(sc, e->left, TYPE_TEXT) < 0))
    return -1;
  sc->in_aggregate = 0;
  if(e->name[0] == 'c')
    e->type = TYPE_INT8;
  else if(e->name[0] == 's'){
    e->type = TYPE_INT8;
    if(!is_integer(e->left->type))
      return fail("42883", "function sum(%s) does not exist",
                  type_name(e->left->type));
  } else
    e->type = e->left->type;
  e->op = e->name[0] == 'm' ? e->name[1] : e->name[0];    // c, s, i(n), a(x)
  e->index = sc->st->naggregates;
  sc->st->aggregates[sc->st->naggregates++] = e;
  return 0;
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
    if(type == TYPE_INT2)
      type = TYPE_INT4;
    if(type == TYPE_VARCHAR)
      type = TYPE_TEXT;
    e->type = type ? type : TYPE_UNKNOWN;
    return 0;
  case E_COLUMN:
    if(e->value.text && (sc->st->table_name == 0 ||
                         strcmp(e->value.text, sc->st->table.name) != 0))
      return fail("42P01", "missing FROM-clause entry for table \"%s\"",
                  e->value.text);
    if((e->index = resolve_column(&sc->st->table, e->name)) < 0)
      return -1;
    e->type = sc->st->table.columns[e->index].type;
    if(!sc->in_aggregate)
      sc->bare_column = 1;
    return 0;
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
    return is_integer(e->type) ? 0 :
           fail("42883", "operator does not exist: - %s", type_name(e->type));
  case E_CAST:
    if(decide(sc, e->left, e->type) < 0)
      return -1;
    if((e->left->type == TYPE_BOOL && e->type == TYPE_INT8) ||
       (e->left->type == TYPE_INT8 && e->type == TYPE_BOOL))
      return fail("42846", "cannot cast type %s to %s", type_name(e->left->type),
                  type_name(e->type));
    return 0;
  case E_FUNCTION:
    return e->type ? 0 : resolve_function(sc, e);
  }
  return resolve_binary(sc, e);
}

static int
analyze_select(struct scope *sc)
{
  struct statement *st = sc->st;
  if(st->star)
    for(uint i = 0; i < st->table.ncolumns; i++){
      struct expr *e = palloc(sizeof(*e));
      if(e == 0)
        return -1;
      e->kind = E_COLUMN;
      e->name = st->table.columns[i].name;
      st->targets[st->ntargets].name = e->name;
      st->targets[st->ntargets++].expr = e;
    }
  sc->aggregates_allowed = 1;
  for(uint i = 0; i < st->ntargets; i++)
    if(resolve(sc, st->targets[i].expr) < 0 ||
       decide(sc, st->targets[i].expr, TYPE_TEXT) < 0)
      return -1;
  for(uint i = 0; i < st->norder; i++){
    // A number is a position in the SELECT list, and an alias comes first.
    struct expr **e = &st->order[i].expr;
    if((*e)->kind == E_CONST){
      if((*e)->type != TYPE_INT4 || (*e)->value.number < 1 ||
         (*e)->value.number > st->ntargets)
        return fail("42P10", "ORDER BY position is not in select list");
      *e = st->targets[(*e)->value.number - 1].expr;
      continue;
    }
    for(uint j = 0; j < st->ntargets; j++)
      if((*e)->kind == E_COLUMN && (*e)->value.text == 0 &&
         strcmp((*e)->name, st->targets[j].name) == 0){
        *e = st->targets[j].expr;
        break;
      }
    if(resolve(sc, *e) < 0 || decide(sc, *e, TYPE_TEXT) < 0)
      return -1;
  }
  if(st->naggregates && sc->bare_column)
    return fail("42803", "a column must appear in an aggregate function; "
                         "GROUP BY is not supported");
  if(st->naggregates && st->for_update)
    return fail("0A000", "FOR UPDATE is not allowed with aggregate functions");
  sc->aggregates_allowed = 0;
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

int
analyze(struct database *db, struct statement *st, struct params *params)
{
  struct scope sc = { st, params, 0, 0, 0 };
  int r = 0;
  if(st->kind != S_SELECT && st->kind != S_INSERT && st->kind != S_UPDATE &&
     st->kind != S_DELETE)
    return 0;
  if(st->table_name){
    if(catalog_get(db, st->table_name, &st->table) < 0)
      return -1;
    if((st->kind != S_SELECT || st->for_update) && st->table.id != KV_TABLE &&
       st->table.id < FIRST_TABLE)
      return fail("42501", "permission denied: \"%s\" is a system catalog",
                  st->table_name);
  }
  // WHERE first: it must not see aggregates.
  if(st->where && (resolve(&sc, st->where) < 0 ||
                   expect_type(&sc, st->where, TYPE_BOOL, "WHERE") < 0))
    return -1;
  sc.bare_column = 0;
  if(st->kind == S_SELECT)
    r = analyze_select(&sc);
  if(st->kind == S_INSERT)
    r = analyze_insert(&sc);
  if(st->kind == S_UPDATE)
    r = analyze_update(&sc);
  for(uint i = 0; r == 0 && i < params->count; i++)
    if(params->types[i] == 0)
      params->types[i] = TYPE_TEXT;
  return r;
}
