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
