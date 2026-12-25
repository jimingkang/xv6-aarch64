static int
aggregate(struct context *c, struct statement *st, struct value *results)
{
  for(uint i = 0; i < st->naggregates; i++){
    struct expr *e = st->aggregates[i];
    struct value v = { 0, 0, 0, 1, 0 }, *r = &results[i];
    if(e->left && evaluate(c, e->left, &v) < 0)
      return -1;
    if(v.null)
      continue;
    switch(e->op){
    case 'c':
      r->number++;
      break;
    case 's':
      if(__builtin_add_overflow(r->number, v.number, &r->number))
        return fail("22003", "bigint out of range");
      r->null = 0;
      break;
    default: {
      int order = r->null ? 0 : value_compare(&v, r);
      if(r->null || (e->op == 'i' ? order < 0 : order > 0))
        *r = v;
    }
    }
  }
  return 0;
}
