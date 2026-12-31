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
