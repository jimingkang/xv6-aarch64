static void
combine_ranges(struct range_set *a, struct range_set *b, int and)
{
  static struct span all[2 * MAX_RANGES];
  uint n = 0, i = 0, j = 0;
  a->nulls = and ? a->nulls && b->nulls : a->nulls || b->nulls;
  if(and){
    while(i < a->n && j < b->n){
      struct span *x = &a->s[i], *y = &b->s[j];
      uint64 lo = x->lo > y->lo ? x->lo : y->lo;
      uint64 hi = x->hi < y->hi ? x->hi : y->hi;
      if(lo <= hi){
        all[n].lo = lo;
        all[n++].hi = hi;
      }
      if(x->hi < y->hi)
        i++;
      else
        j++;
    }
  } else {
    while(i < a->n || j < b->n){
      struct span *x = j == b->n || (i < a->n && a->s[i].lo <= b->s[j].lo) ?
                       &a->s[i++] : &b->s[j++];
      struct span *last = n ? &all[n - 1] : 0;
      if(last && (last->hi == ~0UL || x->lo <= last->hi + 1)){
        if(x->hi > last->hi)
          last->hi = x->hi;
      } else
        all[n++] = *x;
    }
  }
  if(n > MAX_RANGES){
    all[0].hi = all[n - 1].hi;
    n = 1;
  }
  a->n = n;
  memmove(a->s, all, n * sizeof(all[0]));
}
