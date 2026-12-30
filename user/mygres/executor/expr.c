#include "user/mygres/mygres.h"
#include "user/mygres/nodes.h"

// Evaluate expressions, with SQL's three-valued logic: a comparison with NULL is
// NULL, neither true nor false.

static int
like(char *s, uint n, char *pattern, uint m)
{
  // On a mismatch go back to the last % and let it take one more character.
  uint i = 0, j = 0, star = ~0U, resume = 0;
  while(i < n){
    if(j < m && pattern[j] == '%'){
      star = j++;
      resume = i;
      continue;
    }
    uint k = j;
    if(k < m && pattern[k] == '\\' && k + 1 < m)
      k++;
    if(k < m && (pattern[k] == s[i] || (pattern[j] == '_'))){
      i++;
      j = k + 1;
      // _ stands for a character, not a byte.
      while(pattern[k] == '_' && k == j - 1 && i < n && (s[i] & 0xc0) == 0x80)
        i++;
    } else if(star != ~0U){
      j = star + 1;
      i = ++resume;
    } else
      return 0;
  }
  while(j < m && pattern[j] == '%')
    j++;
  return j == m;
}

static int
real_arithmetic(int op, struct value *a, struct value *b, struct value *out)
{
  double x = a->real, y = b->real, r;
  if(op == '/' && y == 0)
    return fail("22012", "division by zero");
  r = op == '+' ? x + y : op == '-' ? x - y : op == '*' ? x * y : x / y;
  if(out->type == TYPE_FLOAT4)
    r = (float)r;
  // A result without end from numbers with one: it does not fit.
  if(r - r != 0 && x - x == 0 && y - y == 0)
    return fail("22003", "value out of range: overflow");
  out->real = r;
  return 0;
}

// Both operands have the type of the result, except that integers may be
// narrower.  out may be one of them.
int
arithmetic(int op, struct value *a, struct value *b, struct value *out)
{
  if(out->type == TYPE_FLOAT4 || out->type == TYPE_FLOAT8)
    return real_arithmetic(op, a, b, out);
  if(out->type == TYPE_NUMERIC){
    struct numeric x, y, z;
    numeric_unpack(a, &x);
    numeric_unpack(b, &y);
    return numeric_arithmetic(op, &x, &y, &z) < 0 ? -1 : numeric_pack(&z, out);
  }
  int64 x = a->number, y = b->number, r = 0;
  int overflow = 0;
  switch(op){
  case '+': overflow = __builtin_add_overflow(x, y, &r); break;
  case '-': overflow = __builtin_sub_overflow(x, y, &r); break;
  case '*': overflow = __builtin_mul_overflow(x, y, &r); break;
  default:
    if(y == 0)
      return fail("22012", "division by zero");
    if(y == -1)                   // the smallest number has no negative
      overflow = op == '/' && __builtin_sub_overflow(0L, x, &r);
    else
      r = op == '/' ? x / y : x % y;
  }
  int width = type_width(out->type);
  if(overflow || (width == 4 && r != (int)r) || (width == 2 && r != (short)r))
    return fail("22003", "%s out of range", type_name(out->type));
  out->number = r;
  return 0;
}

static int
random_uuid(struct value *out)
{
  if((out->text = palloc(16)) == 0)
    return -1;
  if(getrandom(out->text, 16) != 16)
    return fail("58030", "no random numbers");
  out->text[6] = (out->text[6] & 0x0f) | 0x40;    // version 4
  out->text[8] = (out->text[8] & 0x3f) | 0x80;
  out->length = 16;
  return 0;
}

static int
round_to(struct value *a, int64 scale, struct value *out)
{
  struct numeric n;
  numeric_unpack(a, &n);
  scale = scale < -1000 ? -1000 : scale > 1000 ? 1000 : scale;
  return numeric_round(&n, scale) < 0 ? -1 : numeric_pack(&n, out);
}

static void
set_text(struct value *v, char *text)
{
  v->text = text;
  v->length = strlen(text);
}

// The newest transaction that the statement sees the rows of.  Transactions are
// numbered when they commit, so the one that asks has no number of its own.
static int64
snapshot_txid(struct context *c)
{
  if(c->tx == 0)
    return 0;
  if(c->tx->snapshot)
    return c->tx->snapshot - 1;
  shared_lock(&c->db->shm->lock);     // read uncommitted
  int64 txid = c->db->shm->db_txid;
  shared_unlock(&c->db->shm->lock);
  return txid;
}

static int
call(struct expr *e, struct value *a, struct value *b, struct value *out)
{
  if(e->op == 10){                // pg_typeof
    set_text(out, type_name(e->left->type));
    return 0;
  }
  if((e->left && a->null) || (e->right && b->null)){
    out->null = 1;
    return 0;
  }
  switch(e->op){                  // the order of the list in analyze.c
  case 0: set_text(out, "mygres 0.2 (PostgreSQL 16.0 wire protocol)"); break;
  case 1: set_text(out, "mygres"); break;
  case 2: set_text(out, "public"); break;
  case 3:                         // set_config(name, value, local)
    *out = *b;
    break;
  case 4: out->number = getpid(); break;
  case 5:
    for(uint i = 0; i < a->length; i++)
      out->number += (a->text[i] & 0xc0) != 0x80;
    break;
  case 8: return round_to(a, 0, out);
  case 9: return round_to(a, b->number, out);
  case 11: return random_uuid(out);
  case 12: out->number = a->length; break;
  default: {
    char low = e->op == 6 ? 'A' : 'a';
    if((out->text = palloc(a->length)) == 0)
      return -1;
    out->length = a->length;
    for(uint i = 0; i < a->length; i++){
      char c = a->text[i];
      out->text[i] = c >= low && c < low + 26 ? c ^ 0x20 : c;
    }
  }
  }
  return 0;
}

int
evaluate(struct context *c, struct expr *e, struct value *out)
{
  struct value a, b;
  memset(out, 0, sizeof(*out));
  switch(e->kind){
  case E_CONST:
    *out = e->value;
    out->type = e->type;
    return 0;
  case E_PARAM:
    if(!c->params->bound)
      return fail("42P02", "there is no parameter $%d", e->index + 1);
    return value_cast(&c->params->values[e->index], e->type, out);
  case E_COLUMN:
    *out = c->columns[e->index];
    return 0;
  case E_AGGREGATE:
    *out = c->aggregates[e->index];
    return 0;
  case E_GROUP:
    *out = c->group[e->index];
    return 0;
  case E_OUTER:
    for(int i = 0; i < e->op; i++)
      c = c->outer;
    *out = c->columns[e->index];
    return 0;
  case E_HOLD:
    *out = e->value;
    return 0;
  case E_SUBQUERY:
    return subquery_value(c, e, out);
  }
  if(e->left && evaluate(c, e->left, &a) < 0)
    return -1;

  if(e->kind == E_CAST)
    return value_cast(&a, e->type, out) < 0 ? -1 : e->typmod < 0 ? 0 :
           value_fit(out, e->typmod, !e->op, out);
  if(e->kind == E_BINARY && (e->op == OPERATOR_AND || e->op == OPERATOR_OR)){
    // One side can decide alone, even if the other is NULL.
    int decides = e->op == OPERATOR_OR;
    if(a.null || (a.number != 0) != decides){
      if(evaluate(c, e->right, &b) < 0)
        return -1;
      out->null = a.null || b.null;
      if(!b.null && (b.number != 0) == decides)
        out->null = 0;
      out->number = !b.null && b.number;
    } else
      out->number = decides;
    out->type = TYPE_BOOL;
    if(out->null)
      out->number = 0;
    return 0;
  }
  if(e->right && evaluate(c, e->right, &b) < 0)
    return -1;
  out->type = e->type;
  switch(e->kind){
  case E_IS_NULL:
    out->number = a.null;
    return 0;
  case E_FUNCTION:
    if(e->op == 13){              // txid_snapshot
      out->number = snapshot_txid(c);
      return 0;
    }
    return call(e, &a, &b, out);
  case E_NOT:
    out->null = a.null;
    out->number = !a.number;
    return 0;
  case E_NEGATE:
    out->null = a.null;
    if(a.null)
      return 0;
    memset(&b, 0, sizeof(b));
    b.type = TYPE_INT4;
    if(out->type == TYPE_FLOAT4 || out->type == TYPE_FLOAT8){
      out->real = -a.real;
      return 0;
    }
    return value_cast(&b, e->type, &b) < 0 ? -1 : arithmetic('-', &b, &a, out);
  }
  if(a.null || b.null){
    out->null = 1;
    return 0;
  }
  int order;
  switch(e->op){
  case OPERATOR_LIKE:
    out->number = like(a.text, a.length, b.text, b.length);
    return 0;
  case T_CONCAT:
    if((out->text = palloc(a.length + b.length)) == 0)
      return -1;
    memmove(out->text, a.text, a.length);
    memmove(out->text + a.length, b.text, b.length);
    out->length = a.length + b.length;
    return 0;
  case '+': case '-': case '*': case '/': case '%':
    if(e->type == TYPE_DATE || a.type == TYPE_DATE){
      struct value days = { TYPE_INT8 };
      int64 last = 2921939;       // 9999-12-31
      if(arithmetic(e->op, &a, &b, &days) < 0)
        return -1;
      out->number = days.number;
      if(e->type == TYPE_DATE && (days.number < -730119 || days.number > last))
        return fail("22008", "date out of range");
      return 0;
    }
    return arithmetic(e->op, &a, &b, out);
  }
  order = value_compare(&a, &b);
  out->number = e->op == '=' ? order == 0 : e->op == T_NE ? order != 0 :
                e->op == '<' ? order < 0 : e->op == T_LE ? order <= 0 :
                e->op == '>' ? order > 0 : order >= 0;
  return 0;
}
