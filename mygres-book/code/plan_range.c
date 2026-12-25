static int
plan_range(struct context *c, struct table_def *t, struct expr *e,
           struct key_range *range)
{
  range->table = t->id;
  range->lo = 0;
  range->hi = ~0UL;
  if(e == 0 || t->pkey < 0 || e->kind != E_BINARY)
    return 0;
  if(e->op == OPERATOR_AND || e->op == OPERATOR_OR){
    struct key_range a, b;
    if(plan_range(c, t, e->left, &a) < 0 || plan_range(c, t, e->right, &b) < 0)
      return -1;
    int and = e->op == OPERATOR_AND;
    if(!and && (a.lo > a.hi || b.lo > b.hi))
      *range = a.lo > a.hi ? b : a;             // one side is never true
    else {
      range->lo = (a.lo > b.lo) == and ? a.lo : b.lo;
      range->hi = (a.hi < b.hi) == and ? a.hi : b.hi;
    }
    return 0;
  }
  struct expr *other = e->right;
  int op = e->op;
  if(!is_key(t, e->left)){
    if(!is_key(t, e->right))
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
  uint64 key = order_key(v.number);
  if(v.null || (op == '<' && key == 0) || (op == '>' && key == ~0UL)){
    range->lo = 1;                // no key at all
    range->hi = 0;
    return 0;
  }
  if(op == '=' || op == T_GE || op == '>')
    range->lo = key + (op == '>');
  if(op == '=' || op == T_LE || op == '<')
    range->hi = key - (op == '<');
  return 0;
}
