#include "user/mygres/mygres.h"
#include "user/mygres/nodes.h"

// Grammar: tokens to a struct statement, by recursive descent.  Nothing here
// looks at the catalog; names are resolved in analyze.c.
//
// Functions return 0, or -1 after fail().  accept_...() returns 1 and moves on if
// the token is the expected one, else 0.

#define MAX_DEPTH 40              /* the user stack has 16 KiB */

int
syntax_error(struct scanner *sc)
{
  char shown[40];
  if(sc->failed)
    return -1;                    // already described
  struct token *t = &sc->token;
  if(t->kind == T_END)
    return fail("42601", "syntax error at end of input");
  uint n = t->length < sizeof(shown) ? t->length : sizeof(shown) - 1;
  memmove(shown, t->text, n);
  shown[n] = 0;
  return fail("42601", "syntax error at or near \"%s\" (character %d)", shown,
              t->position);
}

static int
unsupported(char *what)
{
  return fail("0A000", "%s is not supported", what);
}

static int
is_word(struct scanner *sc, char *word)
{
  return sc->token.kind == T_NAME && !sc->token.quoted &&
         strcmp(sc->token.text, word) == 0;
}

static int
accept_word(struct scanner *sc, char *word)
{
  if(!is_word(sc, word))
    return 0;
  scan_next(sc);
  return 1;
}

static int
expect_word(struct scanner *sc, char *word)
{
  return accept_word(sc, word) ? 0 : syntax_error(sc);
}

static int
is_symbol(struct scanner *sc, int symbol)
{
  return sc->token.kind == T_SYMBOL && sc->token.symbol == symbol;
}

static int
accept_symbol(struct scanner *sc, int symbol)
{
  if(!is_symbol(sc, symbol))
    return 0;
  scan_next(sc);
  return 1;
}

static int
expect_symbol(struct scanner *sc, int symbol)
{
  return accept_symbol(sc, symbol) ? 0 : syntax_error(sc);
}

// Words that cannot be names unless quoted.
static int
is_reserved(char *word)
{
  static char *words[] = {
    "all", "and", "as", "asc", "between", "case", "check", "constraint",
    "create", "cross", "default", "desc", "distinct", "else", "end", "except",
    "false", "for", "foreign", "from", "full", "group", "having", "in", "inner",
    "intersect", "into", "is", "join", "left", "like", "limit", "natural", "not",
    "null", "offset", "on", "or", "order", "primary", "references", "returning",
    "right", "select", "set", "table", "then", "true", "union", "unique", "using",
    "values", "when", "where", "with",
  };
  for(uint i = 0; i < sizeof(words) / sizeof(words[0]); i++)
    if(strcmp(word, words[i]) == 0)
      return 1;
  return 0;
}

static int
is_name(struct scanner *sc)
{
  return sc->token.kind == T_NAME &&
         (sc->token.quoted || !is_reserved(sc->token.text));
}

static int
parse_name(struct scanner *sc, char **name)
{
  if(!is_name(sc))
    return syntax_error(sc);
  if(sc->token.length == 0 || sc->token.length >= NAME_LEN)
    return fail("42622", "a name must have 1 to %d characters", NAME_LEN - 1);
  *name = sc->token.text;
  return scan_next(sc);
}

// [public. | pg_catalog.] name
static int
parse_table_name(struct scanner *sc, char **name)
{
  if(parse_name(sc, name) < 0)
    return -1;
  if(!accept_symbol(sc, '.'))
    return 0;
  if(strcmp(*name, "public") != 0 && strcmp(*name, "pg_catalog") != 0)
    return fail("3F000", "schema \"%s\" does not exist", *name);
  return parse_name(sc, name);
}

static struct expr *
new_expr(int kind, struct expr *left, struct expr *right)
{
  uint depth = 1;
  if(left && left->depth >= depth)
    depth = left->depth + 1;
  if(right && right->depth >= depth)
    depth = right->depth + 1;
  if(depth > MAX_DEPTH){
    fail("54001", "expression is too complex");
    return 0;
  }
  struct expr *e = palloc(sizeof(*e));
  if(e){
    e->kind = kind;
    e->typmod = -1;
    e->left = left;
    e->right = right;
    e->depth = depth;
  }
  return e;
}

static struct expr *
binary(int op, struct expr *left, struct expr *right)
{
  struct expr *e = new_expr(E_BINARY, left, right);
  if(e)
    e->op = op;
  return e;
}

static struct expr *
constant(uint32 type, int64 number)
{
  struct expr *e = new_expr(E_CONST, 0, 0);
  if(e){
    e->type = e->value.type = type;
    e->value.number = number;
  }
  return e;
}

// The numbers in a type name: (n) or (n, m).  Returns how many there are.
static int
parse_limits(struct scanner *sc, int64 *limit)
{
  int n = 0;
  if(!accept_symbol(sc, '('))
    return 0;
  do {
    if(n == 2 || sc->token.kind != T_NUMBER)
      return syntax_error(sc);
    if(parse_int(sc->token.text, sc->token.length, &limit[n++]) < 0)
      return fail("22003", "number is out of range");
    scan_next(sc);
  } while(accept_symbol(sc, ','));
  return expect_symbol(sc, ')') < 0 ? -1 : n;
}

// A type, and as *typmod its limits in PostgreSQL's form: n + 4 for char(n) and
// varchar(n), (p << 16 | s) + 4 for numeric(p, s), else -1.
static int
parse_type(struct scanner *sc, uint32 *type, int *typmod)
{
  static struct { char *name; uint32 type; } names[] = {
    { "smallint", TYPE_INT2 }, { "int2", TYPE_INT2 },
    { "integer", TYPE_INT4 }, { "int", TYPE_INT4 }, { "int4", TYPE_INT4 },
    { "bigint", TYPE_INT8 }, { "int8", TYPE_INT8 },
    { "numeric", TYPE_NUMERIC }, { "decimal", TYPE_NUMERIC },
    { "dec", TYPE_NUMERIC }, { "real", TYPE_FLOAT4 }, { "float4", TYPE_FLOAT4 },
    { "float", TYPE_FLOAT8 }, { "float8", TYPE_FLOAT8 },
    { "double", TYPE_FLOAT8 }, { "boolean", TYPE_BOOL }, { "bool", TYPE_BOOL },
    { "text", TYPE_TEXT }, { "varchar", TYPE_VARCHAR }, { "char", TYPE_BPCHAR },
    { "character", TYPE_BPCHAR }, { "bpchar", TYPE_BPCHAR },
    { "bytea", TYPE_BYTEA }, { "date", TYPE_DATE }, { "time", TYPE_TIME },
    { "timestamp", TYPE_TIMESTAMP }, { "timestamptz", TYPE_TIMESTAMPTZ },
    { "uuid", TYPE_UUID },
  };
  int64 limit[2] = { 0, 0 };
  uint i = 0;
  *typmod = -1;
  if(sc->token.kind != T_NAME)
    return syntax_error(sc);
  while(i < sizeof(names) / sizeof(names[0]) &&
        strcmp(sc->token.text, names[i].name) != 0)
    i++;
  if(i == sizeof(names) / sizeof(names[0]))
    return is_reserved(sc->token.text) ? syntax_error(sc) :
           fail("42704", "type \"%s\" does not exist", sc->token.text);
  char *name = sc->token.text;
  *type = names[i].type;
  scan_next(sc);
  if(strcmp(name, "double") == 0 && expect_word(sc, "precision") < 0)
    return -1;
  if(strcmp(name, "character") == 0 && accept_word(sc, "varying"))
    *type = TYPE_VARCHAR;
  int n = parse_limits(sc, limit);
  if(n < 0)
    return -1;
  if((*type == TYPE_TIME || *type == TYPE_TIMESTAMP) && n == 0){
    int with = accept_word(sc, "with");
    if(with || accept_word(sc, "without")){
      if(expect_word(sc, "time") < 0 || expect_word(sc, "zone") < 0)
        return -1;
      if(with && *type == TYPE_TIME)
        return unsupported("time with time zone");
      if(with)
        *type = TYPE_TIMESTAMPTZ;
    }
    return 0;
  }
  if(*type == TYPE_BPCHAR && n == 0 && strcmp(name, "bpchar") != 0){
    limit[0] = 1;                             // char is char(1)
    n = 1;
  }
  if(n == 0)
    return 0;
  if(*type == TYPE_NUMERIC){
    if(limit[0] < 1 || limit[0] > 4 * NUM_WHOLE)
      return fail("22023", "NUMERIC precision must be between 1 and %d",
                  4 * NUM_WHOLE);
    if(limit[1] < 0 || limit[1] > NUM_SCALE || limit[1] > limit[0])
      return fail("22023", "NUMERIC scale must be between 0 and the precision, and "
                           "at most %d", NUM_SCALE);
    *typmod = (limit[0] << 16 | limit[1]) + 4;
  } else if((*type == TYPE_VARCHAR || *type == TYPE_BPCHAR) && n == 1){
    if(limit[0] < 1 || limit[0] > ROW_DATA)
      return fail("22023", "the length for type %s must be between 1 and %d",
                  type_name(*type), (int)ROW_DATA);
    *typmod = limit[0] + 4;
  } else if(strcmp(name, "float") == 0 && n == 1){
    if(limit[0] < 1 || limit[0] > 53)
      return fail("22023", "the precision for type float must be between 1 and 53");
    *type = limit[0] <= 24 ? TYPE_FLOAT4 : TYPE_FLOAT8;
  } else
    return fail("42601", "type modifier is not allowed for type %s",
                type_name(*type));
  return 0;
}

static struct expr *
cast(struct expr *e, uint32 type, int typmod)
{
  if((e = new_expr(E_CAST, e, 0)) != 0){
    e->type = type;
    e->typmod = typmod;
  }
  return e;
}

// A number that is not a bigint is numeric.
static struct expr *
number(char *text, uint length)
{
  int64 n;
  if(parse_int(text, length, &n) == 0)
    return constant(n == (int)n ? TYPE_INT4 : TYPE_INT8, n);
  struct value v = { TYPE_UNKNOWN, 0, length, { 0 }, text };
  struct expr *e = constant(TYPE_NUMERIC, 0);
  return e == 0 || value_cast(&v, TYPE_NUMERIC, &e->value) < 0 ? 0 : e;
}

static struct expr *parse_expr(struct scanner *sc, uint level, uint nesting);
static struct expr *parse_subquery(struct scanner *sc, int kind,
                                   struct expr *left);
static int parse_select(struct scanner *sc, struct statement *st);
static uint subquery_nesting;

// The parentheses after a function name.
static struct expr *
parse_call(struct scanner *sc, char *name, uint position, uint nesting)
{
  static char *aggregates[] = { "count", "sum", "min", "max", "avg" };
  struct expr *argument[3] = { 0, 0, 0 };
  int n = 0, star = 0;
  scan_next(sc);
  if(accept_symbol(sc, '*'))
    star = 1;
  else if(!is_symbol(sc, ')'))
    do {
      if(n == 3){
        fail("54023", "too many arguments for function %s", name);
        return 0;
      }
      if((argument[n++] = parse_expr(sc, 0, nesting + 1)) == 0)
        return 0;
    } while(accept_symbol(sc, ','));
  if(expect_symbol(sc, ')') < 0)
    return 0;
  struct expr *e = new_expr(E_FUNCTION, argument[0], argument[1]);
  if(e == 0)
    return 0;
  for(uint i = 0; i < 5; i++)
    if(strcmp(name, aggregates[i]) == 0){
      e->kind = E_AGGREGATE;
      if(n != !star || (star && i != 0)){
        fail("42883", "function %s does not exist with these arguments", name);
        return 0;
      }
    }
  if(star && e->kind != E_AGGREGATE){
    syntax_error(sc);
    return 0;
  }
  e->third = argument[2];
  e->name = name;
  e->index = n;
  e->position = position;
  return e;
}

static char *
skip_blanks(char *p)
{
  while(*p == ' ' || (*p >= '\t' && *p <= '\r'))
    p++;
  return p;
}

// expression::type::type
static struct expr *
parse_casts(struct scanner *sc, struct expr *e)
{
  while(e && accept_symbol(sc, T_CAST)){
    uint32 type;
    int typmod;
    if(parse_type(sc, &type, &typmod) < 0)
      return 0;
    e = cast(e, type, typmod);
  }
  return e;
}

static struct expr *
literal(struct token *t)
{
  struct expr *e = constant(TYPE_UNKNOWN, 0);
  if(e){
    e->value.text = t->text;
    e->value.length = t->length;
  }
  return e;
}

static struct expr *
parse_primary(struct scanner *sc, uint nesting)
{
  struct token t = sc->token;
  struct expr *e = 0;
  if(nesting > MAX_DEPTH / 2){
    fail("54001", "expression is nested too deeply");
    return 0;
  }
  if(t.kind == T_NUMBER || t.kind == T_DECIMAL){
    if((e = number(t.text, t.length)) == 0)
      return 0;
    scan_next(sc);
  } else if(t.kind == T_STRING){
    e = literal(&t);
    scan_next(sc);
  } else if(t.kind == T_PARAM){
    int64 n;
    if(parse_int(t.text + 1, t.length - 1, &n) < 0 || n < 1 || n > MAX_PARAMS){
      fail("42P02", "there is no parameter %s", "with this number");
      return 0;
    }
    if((e = new_expr(E_PARAM, 0, 0)) != 0){
      e->index = n - 1;
      e->type = TYPE_UNKNOWN;
    }
    scan_next(sc);
  } else if(accept_symbol(sc, '(')){
    if(is_word(sc, "select"))
      return parse_casts(sc, parse_subquery(sc, 's', 0));
    e = parse_expr(sc, 0, nesting + 1);
    if(e && expect_symbol(sc, ')') < 0)
      return 0;
  } else if(is_word(sc, "exists") && *skip_blanks(sc->next) == '('){
    scan_next(sc);
    scan_next(sc);
    if(!is_word(sc, "select")){
      syntax_error(sc);
      return 0;
    }
    e = parse_subquery(sc, 'e', 0);
  } else if(accept_word(sc, "null")){
    if((e = constant(TYPE_UNKNOWN, 0)) != 0)
      e->value.null = 1;
  } else if(accept_word(sc, "true"))
    e = constant(TYPE_BOOL, 1);
  else if(accept_word(sc, "false"))
    e = constant(TYPE_BOOL, 0);
  else if(is_word(sc, "cast") && *skip_blanks(sc->next) == '('){
    uint32 type;
    int typmod;
    scan_next(sc);
    scan_next(sc);
    e = parse_expr(sc, 0, nesting + 1);
    if(e == 0 || expect_word(sc, "as") < 0 ||
       parse_type(sc, &type, &typmod) < 0 || expect_symbol(sc, ')') < 0)
      return 0;
    e = cast(e, type, typmod);
  } else if(t.kind == T_NAME && !t.quoted && *skip_blanks(sc->next) == '\''){
    uint32 type;                  // date '2026-12-24'
    int typmod;
    if(parse_type(sc, &type, &typmod) < 0)
      return 0;
    if(sc->token.kind != T_STRING){
      syntax_error(sc);
      return 0;
    }
    e = cast(literal(&sc->token), type, typmod);
    scan_next(sc);
  } else if(accept_word(sc, "case")){
    unsupported("CASE");
    return 0;
  } else if(is_name(sc)){
    char *name;
    if(parse_name(sc, &name) < 0)
      return 0;
    if(is_symbol(sc, '('))
      e = parse_call(sc, name, t.position, nesting);
    else {
      char *table = 0;
      if(accept_symbol(sc, '.')){
        table = name;
        if(parse_name(sc, &name) < 0)
          return 0;
      }
      if((e = new_expr(E_COLUMN, 0, 0)) != 0){
        e->name = name;
        e->value.text = table;    // checked in analyze.c
        e->position = t.position;
      }
    }
  } else {
    syntax_error(sc);
    return 0;
  }
  return parse_casts(sc, e);
}

// Precedence, lowest first.
enum { P_OR = 1, P_AND, P_NOT, P_IS, P_COMPARE, P_LIKE, P_CONCAT, P_ADD, P_MULTIPLY,
       P_NEGATE };

// The binary operator at the current token, or 0.
static uint
operator_level(struct scanner *sc, int *op)
{
  if(is_word(sc, "or")){
    *op = OPERATOR_OR;
    return P_OR;
  }
  if(is_word(sc, "and")){
    *op = OPERATOR_AND;
    return P_AND;
  }
  if(is_word(sc, "like")){
    *op = OPERATOR_LIKE;
    return P_LIKE;
  }
  if(sc->token.kind != T_SYMBOL)
    return 0;
  *op = sc->token.symbol;
  switch(sc->token.symbol){
  case '=': case '<': case '>': case T_NE: case T_LE: case T_GE:
    return P_COMPARE;
  case T_CONCAT:
    return P_CONCAT;
  case '+': case '-':
    return P_ADD;
  case '*': case '/': case '%':
    return P_MULTIPLY;
  }
  return 0;
}

// x [NOT] IN (a, b), x [NOT] BETWEEN a AND b, x NOT LIKE a.  Written out as
// comparisons, so nothing else has to know them.
static struct expr *
parse_membership(struct scanner *sc, struct expr *left, uint nesting)
{
  int negate = accept_word(sc, "not");
  struct expr *e = 0;
  if(accept_word(sc, "in")){
    if(expect_symbol(sc, '(') < 0)
      return 0;
    if(is_word(sc, "select")){
      if((e = parse_subquery(sc, 'i', left)) == 0)
        return 0;
      return negate ? new_expr(E_NOT, e, 0) : e;
    }
    do {
      struct expr *item = parse_expr(sc, 0, nesting + 1);
      if(item == 0 || (item = binary('=', left, item)) == 0 ||
         (e = e ? binary(OPERATOR_OR, e, item) : item) == 0)
        return 0;
    } while(accept_symbol(sc, ','));
    if(expect_symbol(sc, ')') < 0)
      return 0;
  } else if(accept_word(sc, "between")){
    struct expr *low = parse_expr(sc, P_LIKE, nesting + 1);
    if(low == 0 || expect_word(sc, "and") < 0)
      return 0;
    struct expr *high = parse_expr(sc, P_LIKE, nesting + 1);
    if(high == 0 || (low = binary(T_GE, left, low)) == 0 ||
       (high = binary(T_LE, left, high)) == 0)
      return 0;
    e = binary(OPERATOR_AND, low, high);
  } else if(accept_word(sc, "like")){
    struct expr *pattern = parse_expr(sc, P_CONCAT, nesting + 1);
    e = pattern ? binary(OPERATOR_LIKE, left, pattern) : 0;
  } else
    syntax_error(sc);
  return e && negate ? new_expr(E_NOT, e, 0) : e;
}

// An expression of operators that bind at least as tightly as level.
static struct expr *
parse_expr(struct scanner *sc, uint level, uint nesting)
{
  struct expr *left;
  int op = 0;
  if(nesting > MAX_DEPTH / 2){
    fail("54001", "expression is nested too deeply");
    return 0;
  }
  if(level <= P_NOT && accept_word(sc, "not")){
    left = parse_expr(sc, P_NOT, nesting + 1);
    left = left ? new_expr(E_NOT, left, 0) : 0;
  } else if(is_symbol(sc, '-')){
    scan_next(sc);
    if(sc->token.kind == T_NUMBER){
      // So that the smallest bigint can be written.
      struct token *t = &sc->token;
      char *text = palloc(t->length + 1);
      if(text == 0)
        return 0;
      text[0] = '-';
      memmove(text + 1, t->text, t->length);
      if((left = number(text, t->length + 1)) == 0)
        return 0;
      scan_next(sc);
      left = parse_casts(sc, left);
    } else {
      left = parse_expr(sc, P_NEGATE, nesting + 1);
      left = left ? new_expr(E_NEGATE, left, 0) : 0;
    }
  } else {
    accept_symbol(sc, '+');
    left = parse_primary(sc, nesting);
  }
  while(left){
    if(level <= P_IS && accept_word(sc, "is")){
      int negate = accept_word(sc, "not");
      if(expect_word(sc, "null") < 0)
        return 0;
      left = new_expr(E_IS_NULL, left, 0);
      left = left && negate ? new_expr(E_NOT, left, 0) : left;
      continue;
    }
    if(level <= P_LIKE &&
       (is_word(sc, "in") || is_word(sc, "between") || is_word(sc, "not"))){
      left = parse_membership(sc, left, nesting);
      continue;
    }
    uint found = operator_level(sc, &op);
    if(found == 0 || found < level)
      break;
    scan_next(sc);
    struct expr *right = parse_expr(sc, found + 1, nesting + 1);
    left = right ? binary(op, left, right) : 0;
  }
  return left;
}

static int
parse_where(struct scanner *sc, struct statement *st)
{
  if(!accept_word(sc, "where"))
    return 0;
  st->where = parse_expr(sc, 0, 0);
  return st->where ? 0 : -1;
}

static char *
default_name(struct expr *e)
{
  while(e->kind == E_CAST)
    e = e->left;
  return e->name ? e->name : "?column?";
}

// A query in parentheses inside an expression; the opening one has been read.
// kind: 's' its value, 'e' EXISTS (...), 'i' left IN (...).
static struct expr *
parse_subquery(struct scanner *sc, int kind, struct expr *left)
{
  struct subquery *q = palloc(sizeof(*q));
  struct expr *e;
  if(q == 0)
    return 0;
  // x IN (query) is "x = value" for some value of the query.
  if(kind == 'i' && ((q->hold = new_expr(E_HOLD, 0, 0)) == 0 ||
                     (left = binary('=', left, q->hold)) == 0))
    return 0;
  if((e = new_expr(E_SUBQUERY, left, 0)) == 0)
    return 0;
  e->op = kind;
  e->sub = q;
  q->expr = e;
  if(subquery_nesting == MAX_NESTING){
    fail("54001", "subqueries are nested too deeply");
    return 0;
  }
  subquery_nesting++;
  accept_word(sc, "select");
  if(parse_select(sc, &q->st) < 0)
    return 0;
  subquery_nesting--;
  return expect_symbol(sc, ')') < 0 ? 0 : e;
}

// table [[AS] alias]
static int
parse_from_item(struct scanner *sc, char **table, char **alias)
{
  if(is_symbol(sc, '('))
    return unsupported("a subquery in FROM");
  if(parse_table_name(sc, table) < 0)
    return -1;
  if(accept_word(sc, "as") || is_name(sc))
    return parse_name(sc, alias);
  return 0;
}

// What follows the first table of FROM: , table | [INNER | LEFT [OUTER] | CROSS]
// JOIN table [ON condition]
static int
parse_joins(struct scanner *sc, struct statement *st)
{
  for(;;){
    int comma = accept_symbol(sc, ','), cross = !comma && accept_word(sc, "cross");
    int left = !comma && !cross && accept_word(sc, "left");
    if(is_word(sc, "right") || is_word(sc, "full") || is_word(sc, "natural"))
      return unsupported("this kind of join");
    if(left)
      accept_word(sc, "outer");
    else if(!comma && !cross)
      accept_word(sc, "inner");
    if(!comma && !accept_word(sc, "join"))
      return left || cross ? syntax_error(sc) : 0;
    if(st->njoins == MAX_FROM - 1)
      return fail("54000", "at most %d tables in FROM", MAX_FROM);
    struct join *j = &st->joins[st->njoins++];
    j->left = left;
    if(parse_from_item(sc, &j->table_name, &j->alias) < 0)
      return -1;
    if(comma || cross)
      continue;
    if(is_word(sc, "using"))
      return unsupported("JOIN ... USING");
    if(expect_word(sc, "on") < 0 || (j->on = parse_expr(sc, 0, 0)) == 0)
      return -1;
  }
}

static int
parse_select(struct scanner *sc, struct statement *st)
{
  st->kind = S_SELECT;
  if(accept_word(sc, "distinct")){
    if(is_word(sc, "on"))
      return unsupported("DISTINCT ON");
    st->distinct = 1;
  } else
    accept_word(sc, "all");
  if(accept_symbol(sc, '*'))
    st->star = 1;
  else
    do {
      if(st->ntargets == MAX_TARGETS)
        return fail("54011", "at most %d columns can be selected", MAX_TARGETS);
      struct target *t = &st->targets[st->ntargets++];
      if((t->expr = parse_expr(sc, 0, 0)) == 0)
        return -1;
      t->name = default_name(t->expr);
      if((accept_word(sc, "as") || is_name(sc)) && parse_name(sc, &t->name) < 0)
        return -1;
    } while(accept_symbol(sc, ','));
  if(accept_word(sc, "from")){
    if(parse_from_item(sc, &st->table_name, &st->alias) < 0 ||
       parse_joins(sc, st) < 0)
      return -1;
  } else if(st->star && sc->token.kind == T_END)
    return fail("42601", "SELECT * with no tables specified is not valid");
  else if(st->star)
    return syntax_error(sc);
  if(parse_where(sc, st) < 0)
    return -1;
  if(accept_word(sc, "group")){
    if(expect_word(sc, "by") < 0)
      return -1;
    do {
      if(st->ngroup == MAX_GROUP)
        return fail("54000", "at most %d GROUP BY items", MAX_GROUP);
      if((st->group[st->ngroup++] = parse_expr(sc, 0, 0)) == 0)
        return -1;
    } while(accept_symbol(sc, ','));
  }
  if(accept_word(sc, "having") && (st->having = parse_expr(sc, 0, 0)) == 0)
    return -1;
  if(is_word(sc, "union") || is_word(sc, "except") || is_word(sc, "intersect"))
    return unsupported("combining queries");
  if(accept_word(sc, "order")){
    if(expect_word(sc, "by") < 0)
      return -1;
    do {
      if(st->norder == MAX_ORDER)
        return fail("54000", "at most %d ORDER BY items", MAX_ORDER);
      struct order_by *o = &st->order[st->norder++];
      if((o->expr = parse_expr(sc, 0, 0)) == 0)
        return -1;
      o->descending = accept_word(sc, "desc");
      if(!o->descending)
        accept_word(sc, "asc");
    } while(accept_symbol(sc, ','));
  }
  for(;;){
    struct expr **e = is_word(sc, "limit") ? &st->limit :
                      is_word(sc, "offset") ? &st->offset : 0;
    if(e == 0 || *e)
      break;
    scan_next(sc);
    if(e == &st->limit && accept_word(sc, "all"))
      continue;
    if((*e = parse_expr(sc, 0, 0)) == 0)
      return -1;
  }
  if(accept_word(sc, "for")){
    if(expect_word(sc, "update") < 0)
      return -1;
    st->for_update = 1;
  }
  return 0;
}

static int
parse_insert(struct scanner *sc, struct statement *st)
{
  struct insert_row **tail = &st->rows;
  st->kind = S_INSERT;
  if(expect_word(sc, "into") < 0 || parse_table_name(sc, &st->table_name) < 0)
    return -1;
  if(accept_symbol(sc, '(')){
    do {
      if(st->ncolumns == MAX_COLUMNS)
        return fail("54011", "at most %d columns", MAX_COLUMNS);
      if(parse_name(sc, &st->column_names[st->ncolumns++]) < 0)
        return -1;
    } while(accept_symbol(sc, ','));
    if(expect_symbol(sc, ')') < 0)
      return -1;
  }
  if(is_word(sc, "select"))
    return unsupported("INSERT ... SELECT");
  if(expect_word(sc, "values") < 0)
    return -1;
  do {
    struct insert_row *row = palloc(sizeof(*row));
    if(row == 0)
      return -1;
    *tail = row;
    tail = &row->next;
    if(expect_symbol(sc, '(') < 0)
      return -1;
    do {
      if(row->count == MAX_COLUMNS)
        return fail("54011", "at most %d columns", MAX_COLUMNS);
      if(is_word(sc, "default"))
        return unsupported("DEFAULT");
      if((row->values[row->count++] = parse_expr(sc, 0, 0)) == 0)
        return -1;
    } while(accept_symbol(sc, ','));
    if(expect_symbol(sc, ')') < 0)
      return -1;
  } while(accept_symbol(sc, ','));
  if(is_word(sc, "on"))
    return unsupported("ON CONFLICT");
  return is_word(sc, "returning") ? unsupported("RETURNING") : 0;
}

static int
parse_update(struct scanner *sc, struct statement *st)
{
  st->kind = S_UPDATE;
  if(parse_table_name(sc, &st->table_name) < 0 || expect_word(sc, "set") < 0)
    return -1;
  do {
    if(st->ntargets == MAX_COLUMNS)
      return fail("54011", "at most %d columns", MAX_COLUMNS);
    struct target *t = &st->targets[st->ntargets++];
    if(parse_name(sc, &t->name) < 0 || expect_symbol(sc, '=') < 0 ||
       (t->expr = parse_expr(sc, 0, 0)) == 0)
      return -1;
  } while(accept_symbol(sc, ','));
  if(parse_where(sc, st) < 0)
    return -1;
  return is_word(sc, "returning") ? unsupported("RETURNING") : 0;
}

static int
parse_delete(struct scanner *sc, struct statement *st)
{
  st->kind = S_DELETE;
  if(expect_word(sc, "from") < 0 || parse_table_name(sc, &st->table_name) < 0 ||
     parse_where(sc, st) < 0)
    return -1;
  return is_word(sc, "returning") ? unsupported("RETURNING") : 0;
}

static int
find_column(struct table_def *t, char *name)
{
  for(uint i = 0; i < t->ncolumns; i++)
    if(strcmp(t->columns[i].name, name) == 0)
      return i;
  return -1;
}

static int
set_primary_key(struct table_def *t, int column)
{
  if(t->pkey >= 0)
    return fail("42P16", "multiple primary keys for table \"%s\"", t->name);
  t->columns[column].not_null = 1;
  t->pkey = column;
  // The rows are in the order of an integer key; others need an index.
  if(!type_is_key(t->columns[column].type))
    t->columns[column].index = INDEX_UNIQUE;
  return 0;
}

static void
set_unique(struct table_def *t, int column)
{
  t->columns[column].index = INDEX_UNIQUE;
}

// [IF NOT EXISTS] or [IF EXISTS]
static int
parse_if_exists(struct scanner *sc, struct statement *st, int not)
{
  if(!accept_word(sc, "if"))
    return 0;
  st->if_exists = 1;
  return (not && expect_word(sc, "not") < 0) ? -1 : expect_word(sc, "exists");
}

// CREATE [UNIQUE] INDEX [name] ON table [USING btree] (column)
static int
parse_create_index(struct scanner *sc, struct statement *st)
{
  st->kind = S_CREATE_INDEX;
  if(parse_if_exists(sc, st, 1) < 0 ||
     (!is_word(sc, "on") && parse_name(sc, &st->index_name) < 0) ||
     expect_word(sc, "on") < 0 || parse_table_name(sc, &st->table_name) < 0)
    return -1;
  if(accept_word(sc, "using") && !accept_word(sc, "btree"))
    return unsupported("an index other than btree");
  if(expect_symbol(sc, '(') < 0 || parse_name(sc, &st->column_names[0]) < 0)
    return -1;
  if(is_symbol(sc, ','))
    return unsupported("an index on several columns");
  if(is_symbol(sc, '('))
    return unsupported("an index on an expression");
  if(!accept_word(sc, "asc"))
    accept_word(sc, "desc");      // can be read in both directions anyway
  if(expect_symbol(sc, ')') < 0)
    return -1;
  return is_word(sc, "where") ? unsupported("a partial index") : 0;
}

static int
parse_create(struct scanner *sc, struct statement *st)
{
  struct table_def *def = &st->table;
  st->unique = accept_word(sc, "unique");
  if(accept_word(sc, "index"))
    return parse_create_index(sc, st);
  if(st->unique)
    return syntax_error(sc);
  if(!accept_word(sc, "table"))
    return sc->token.kind == T_END ? syntax_error(sc) :
           unsupported("CREATE of anything but a table or an index");
  st->kind = S_CREATE_TABLE;
  if(parse_if_exists(sc, st, 1) < 0)
    return -1;
  if(parse_table_name(sc, &st->table_name) < 0 || expect_symbol(sc, '(') < 0)
    return -1;
  strcpy(def->name, st->table_name);
  def->pkey = def->rowkey = -1;
  do {
    char *name;
    int primary = accept_word(sc, "primary");
    if(primary || accept_word(sc, "unique")){ // PRIMARY KEY (column)
      if((primary && expect_word(sc, "key") < 0) || expect_symbol(sc, '(') < 0 ||
         parse_name(sc, &name) < 0)
        return -1;
      if(is_symbol(sc, ','))
        return unsupported("a key of several columns");
      int column = find_column(def, name);
      if(column < 0)
        return fail("42703", "column \"%s\" named in key does not exist", name);
      if(expect_symbol(sc, ')') < 0 ||
         (primary && set_primary_key(def, column) < 0))
        return -1;
      if(!primary)
        set_unique(def, column);
      continue;
    }
    if(is_word(sc, "constraint") ||
       is_word(sc, "foreign") || is_word(sc, "check"))
      return unsupported("this kind of constraint");
    if(parse_name(sc, &name) < 0)
      return -1;
    if(find_column(def, name) >= 0)
      return fail("42701", "column \"%s\" specified more than once", name);
    if(def->ncolumns == MAX_COLUMNS)
      return fail("54011", "a table can have at most %d columns", MAX_COLUMNS);
    struct column *c = &def->columns[def->ncolumns++];
    strcpy(c->name, name);
    if(parse_type(sc, &c->type, &c->typmod) < 0)
      return -1;
    for(;;){
      if(accept_word(sc, "not")){
        if(expect_word(sc, "null") < 0)
          return -1;
        c->not_null = 1;
      } else if(accept_word(sc, "primary")){
        if(expect_word(sc, "key") < 0 ||
           set_primary_key(def, def->ncolumns - 1) < 0)
          return -1;
      } else if(accept_word(sc, "unique"))
        set_unique(def, def->ncolumns - 1);
      else if(!accept_word(sc, "null"))
        break;
    }
    if(!is_symbol(sc, ',') && !is_symbol(sc, ')') && sc->token.kind == T_NAME)
      return unsupported("this column option");
  } while(accept_symbol(sc, ','));
  return expect_symbol(sc, ')');
}

static int
parse_drop(struct scanner *sc, struct statement *st)
{
  int index = accept_word(sc, "index");
  if(!index && !accept_word(sc, "table"))
    return sc->token.kind == T_END ? syntax_error(sc) :
           unsupported("DROP of anything but a table or an index");
  st->kind = index ? S_DROP_INDEX : S_DROP_TABLE;
  if(parse_if_exists(sc, st, 0) < 0)
    return -1;
  return index ? parse_table_name(sc, &st->index_name) : parse_table_name(sc, &st->table_name);
}

// READ COMMITTED and so on.
static int
parse_isolation(struct scanner *sc, int *level)
{
  if(accept_word(sc, "serializable"))
    *level = ISO_SERIALIZABLE;
  else if(accept_word(sc, "repeatable")){
    *level = ISO_REPEATABLE_READ;
    return expect_word(sc, "read");
  } else {
    if(expect_word(sc, "read") < 0)
      return -1;
    if(accept_word(sc, "uncommitted"))
      *level = ISO_READ_UNCOMMITTED;
    else {
      *level = ISO_READ_COMMITTED;
      return expect_word(sc, "committed");
    }
  }
  return 0;
}

// ISOLATION LEVEL ..., READ ONLY, READ WRITE
static int
parse_transaction_modes(struct scanner *sc, struct statement *st)
{
  for(;;){
    if(accept_word(sc, "isolation")){
      if(expect_word(sc, "level") < 0 || parse_isolation(sc, &st->isolation) < 0)
        return -1;
    } else if(accept_word(sc, "read")){
      st->read_only = accept_word(sc, "only");
      if(!st->read_only && expect_word(sc, "write") < 0)
        return -1;
    } else
      return 0;
    accept_symbol(sc, ',');
  }
}

static int
parse_set(struct scanner *sc, struct statement *st)
{
  st->kind = S_SET;
  if(accept_word(sc, "session")){
    st->session = 1;
    if(accept_word(sc, "characteristics")){
      st->kind = S_SET_TRANSACTION;
      if(expect_word(sc, "as") < 0 || expect_word(sc, "transaction") < 0)
        return -1;
      return parse_transaction_modes(sc, st);
    }
  } else
    accept_word(sc, "local");
  if(accept_word(sc, "transaction")){
    st->kind = S_SET_TRANSACTION;
    return parse_transaction_modes(sc, st);
  }
  if(accept_word(sc, "time")){                // SET TIME ZONE x
    if(expect_word(sc, "zone") < 0)
      return -1;
    st->setting = "timezone";
  } else {
    if(parse_name(sc, &st->setting) < 0)
      return -1;
    if(!accept_symbol(sc, '=') && expect_word(sc, "to") < 0)
      return -1;
  }
  st->setting_value.text = sc->token.text;
  st->setting_value.length = sc->token.length;
  do {                                        // most settings are ignored
    accept_symbol(sc, '-');
    if(sc->token.kind != T_NAME && sc->token.kind != T_STRING &&
       sc->token.kind != T_NUMBER)
      return syntax_error(sc);
    scan_next(sc);
  } while(accept_symbol(sc, ','));
  return 0;
}

static int
parse_show(struct scanner *sc, struct statement *st)
{
  st->kind = S_SHOW;
  if(accept_word(sc, "transaction")){
    st->setting = "transaction_isolation";
    return expect_word(sc, "isolation") < 0 ? -1 : expect_word(sc, "level");
  }
  return parse_name(sc, &st->setting);
}

static int
parse_command(struct scanner *sc, struct statement *st)
{
  if(accept_word(sc, "explain")){
    st->explain = 1;
    if(!is_word(sc, "select") && !is_word(sc, "update") && !is_word(sc, "delete"))
      return unsupported("EXPLAIN of this");
  }
  if(accept_word(sc, "select"))
    return parse_select(sc, st);
  if(accept_word(sc, "insert"))
    return parse_insert(sc, st);
  if(accept_word(sc, "update"))
    return parse_update(sc, st);
  if(accept_word(sc, "delete"))
    return parse_delete(sc, st);
  if(accept_word(sc, "create"))
    return parse_create(sc, st);
  if(accept_word(sc, "drop"))
    return parse_drop(sc, st);
  if(accept_word(sc, "set"))
    return parse_set(sc, st);
  if(accept_word(sc, "show"))
    return parse_show(sc, st);
  int start = accept_word(sc, "start");
  if(start || accept_word(sc, "begin")){
    st->kind = S_BEGIN;
    if(!accept_word(sc, "transaction")){
      if(start)
        return syntax_error(sc);
      accept_word(sc, "work");
    }
    return parse_transaction_modes(sc, st);
  }
  int commit = accept_word(sc, "commit") || accept_word(sc, "end");
  if(commit || accept_word(sc, "rollback") || accept_word(sc, "abort")){
    st->kind = commit ? S_COMMIT : S_ROLLBACK;
    if(!accept_word(sc, "transaction"))
      accept_word(sc, "work");
    if(commit || !accept_word(sc, "to"))
      return 0;
    st->kind = S_ROLLBACK_TO;
    accept_word(sc, "savepoint");
    return parse_name(sc, &st->savepoint);
  }
  if(accept_word(sc, "savepoint")){
    st->kind = S_SAVEPOINT;
    return parse_name(sc, &st->savepoint);
  }
  if(accept_word(sc, "release")){
    st->kind = S_RELEASE;
    accept_word(sc, "savepoint");
    return parse_name(sc, &st->savepoint);
  }
  static char *known[] = { "alter", "analyze", "copy", "deallocate", "declare",
    "discard", "do", "fetch", "grant", "listen", "lock", "notify",
    "prepare", "reset", "revoke", "table", "truncate", "vacuum", "values", "with" };
  for(uint i = 0; i < sizeof(known) / sizeof(known[0]); i++)
    if(is_word(sc, known[i]))
      return unsupported(known[i]);
  return syntax_error(sc);
}

// Parse one statement and the semicolon after it.  S_EMPTY at the end of the
// text.  The scanner must have been started with scan_next().
int
parse_statement(struct scanner *sc, struct statement *st)
{
  memset(st, 0, sizeof(*st));
  st->isolation = st->read_only = -1;
  subquery_nesting = 0;
  while(accept_symbol(sc, ';'))
    ;
  if(sc->failed)
    return -1;
  if(sc->token.kind == T_END)
    return 0;
  if(parse_command(sc, st) < 0 || sc->failed)
    return -1;
  if(sc->token.kind != T_END && !accept_symbol(sc, ';'))
    return syntax_error(sc);
  while(accept_symbol(sc, ';'))
    ;
  return sc->failed ? -1 : 0;
}
