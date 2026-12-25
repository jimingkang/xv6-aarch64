uint64
value_key(struct value *v)
{
  union { double real; uint64 bits; } u;
  uint64 key = 0;
  if(v->type == TYPE_NUMERIC || is_real(v->type)){
    u.real = v->real;
    if(v->type == TYPE_NUMERIC){
      struct numeric n;
      char text[NUM_WIDTH];
      numeric_unpack(v, &n);
      real_parse(text, numeric_format(&n, text), TYPE_FLOAT8, &u.real);
    }
    if(u.real != u.real)
      return ~0UL;
    if(u.real == 0)               // there are two zeros
      return 1UL << 63;
    return u.bits >> 63 ? ~u.bits : u.bits | 1UL << 63;
  }
  if(!in_text(v->type))
    return order_key(v->number);
  uint n = v->type == TYPE_BPCHAR ? trimmed(v) : v->length;
  for(uint i = 0; i < 8; i++)     // the first 8 bytes, as a number
    key = key << 8 | (i < n ? (uchar)v->text[i] : 0);
  return key;
}
