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
