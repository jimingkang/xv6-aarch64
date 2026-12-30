static int
aggregate(struct context *c, struct statement *st, struct value *results,
          uint64 *counts)
{
  for(uint i = 0; i < st->naggregates; i++){
    struct expr *e = st->aggregates[i];
    struct value v = { TYPE_BOOL, 0, 0, { 1 }, 0 }, *r = &results[i];
    if(e->left && evaluate(c, e->left, &v) < 0)
      return -1;
    if(v.null)
      continue;
    switch(e->op){
    case 'c':
      r->number++;
      break;
    case 's':
    case 'v':
      if(r->null){                // the first one
        if(e->type != TYPE_INT8 && value_cast(&v, e->type, &v) < 0)
          return -1;
        v.type = e->type;
        *r = v;
        if(keep_value(r) < 0)
          return -1;
      } else if(arithmetic('+', r, &v, r) < 0)
        return -1;
      counts[i]++;
      break;
    default: {
      int order = r->null ? 0 : value_compare(&v, r);
      if(r->null || (e->op == 'i' ? order < 0 : order > 0)){
        *r = v;
        if(keep_value(r) < 0)
          return -1;
      }
    }
    }
  }
  return 0;
}
