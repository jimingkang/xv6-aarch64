static int
aggregate_next(struct exec *x, struct plan *p)
{
  struct statement *st = x->st;
  struct group *g;
  int r;
  if(!p->started){
    p->started = 1;
    if(st->ngroup == 0 && find_group(x, p) == 0)
      return -1;                  // count(*) of no rows is a row too
    while((r = next_row(x, p->child)) > 0)
      if((g = find_group(x, p)) == 0 ||
         aggregate(x->c, st, g->results, g->counts) < 0)
        return -1;
    if(r < 0)
      return -1;
    p->current = p->first;
  }
  while((g = p->current) != 0){
    p->current = g->next;
    for(uint i = 0; i < st->naggregates; i++)
      if(st->aggregates[i]->op == 'v' && g->counts[i]){
        struct value n = { TYPE_INT8, 0, 0, { g->counts[i] }, 0 };
        if(value_cast(&n, g->results[i].type, &n) < 0 ||
           arithmetic('/', &g->results[i], &n, &g->results[i]) < 0)
          return -1;
      }
    x->c->aggregates = g->results;
    x->c->group = g->keys;
    x->row = 0;
    if(st->having){
      struct value v;
      if(evaluate(x->c, st->having, &v) < 0)
        return -1;
      if(v.null || !v.number)
        continue;
    }
    return 1;
  }
  return 0;
}
