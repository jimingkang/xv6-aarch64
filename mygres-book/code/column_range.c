static int
column_range(struct context *c, struct expr *e, int column,
             struct key_range *range)
{
  range->lo = 0;
  range->hi = ~0UL;
  if(e == 0 || e->kind != E_BINARY)
    return 0;
  if(e->op == OPERATOR_AND || e->op == OPERATOR_OR){
    struct key_range a, b;
    if(column_range(c, e->left, column, &a) < 0 ||
       column_range(c, e->right, column, &b) < 0)
      return -1;
    int and = e->op == OPERATOR_AND;
    if(!and && (a.lo > a.hi || b.lo > b.hi))
      b = a = a.lo > a.hi ? b : a;              // one side is never true
    range->lo = (a.lo > b.lo) == and ? a.lo : b.lo;
    range->hi = (a.hi < b.hi) == and ? a.hi : b.hi;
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
    range->lo = 1;                // no key at all
    range->hi = 0;
    return 0;
  }
  if(op == '=' || op == T_GE || op == '>')
    range->lo = key + (exact && op == '>');
  if(op == '=' || op == T_LE || op == '<')
    range->hi = key - (exact && op == '<');
  return 0;
}
