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
arithmetic(int op, struct value *a, struct value *b, struct value *out)
{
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
  if(overflow || (out->type == TYPE_INT4 && r != (int)r))
    return fail("22003", "%s out of range", type_name(out->type));
  out->number = r;
  return 0;
}

static void
set_text(struct value *v, char *text)
{
  v->text = text;
  v->length = strlen(text);
}

static int
call(struct expr *e, struct value *a, struct value *b, struct value *out)
{
  if(e->left && a->null){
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
  }
  if(e->left && evaluate(c, e->left, &a) < 0)
    return -1;

  if(e->kind == E_CAST)
    return value_cast(&a, e->type, out);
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
    return call(e, &a, &b, out);
  case E_NOT:
    out->null = a.null;
    out->number = !a.number;
    return 0;
  case E_NEGATE:
    out->null = a.null;
    b.number = 0;
    return a.null ? 0 : arithmetic('-', &b, &a, out);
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
    return arithmetic(e->op, &a, &b, out);
  }
  order = value_compare(&a, &b);
  out->number = e->op == '=' ? order == 0 : e->op == T_NE ? order != 0 :
                e->op == '<' ? order < 0 : e->op == T_LE ? order <= 0 :
                e->op == '>' ? order > 0 : order >= 0;
  return 0;
}
