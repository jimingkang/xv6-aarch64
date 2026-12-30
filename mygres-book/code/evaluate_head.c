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
