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
