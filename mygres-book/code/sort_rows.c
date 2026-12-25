static uint *
sort_rows(struct sort_state *s, uint count)
{
  uint *from = palloc((count + 1) * sizeof(uint));
  uint *to = palloc((count + 1) * sizeof(uint));
  if(from == 0 || to == 0)
    return 0;
  for(uint i = 0; i < count; i++)
    from[i] = i;
  for(uint width = 1; width < count; width *= 2){
    for(uint lo = 0; lo < count; lo += 2 * width){
      uint mid = lo + width < count ? lo + width : count;
      uint hi = mid + width < count ? mid + width : count;
      for(uint a = lo, b = mid, out = lo; out < hi; out++)
        to[out] = b == hi || (a < mid && sort_compare(s, from[a], from[b]) <= 0) ?
                  from[a++] : from[b++];
    }
    uint *swap = from;
    from = to;
    to = swap;
  }
  return from;
}
