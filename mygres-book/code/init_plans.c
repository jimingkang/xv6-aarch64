static int
init_plans(struct context *c, struct statement *st)
{
  for(uint i = 0; i < st->nsubs; i++){
    struct subquery *q = st->subs[i];
    if(init_plans(c, &q->st) < 0)
      return -1;
    if(!q->correlated && !q->done){
      if(subquery_run(c, q->expr, &q->result) < 0)
        return -1;
      q->done = 1;
    }
  }
  return 0;
}
