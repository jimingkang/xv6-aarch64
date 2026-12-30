static struct group *
find_group(struct exec *x, struct plan *p)
{
  struct statement *st = x->st;
  struct value keys[MAX_GROUP];
  uint64 hash = 0;
  for(uint i = 0; i < st->ngroup; i++){
    if(evaluate(x->c, st->group[i], &keys[i]) < 0)
      return 0;
    hash = hash * 31 + (keys[i].null ? 1 : value_hash(&keys[i]));
  }
  hash ^= hash >> 29;
  if(p->ngroups * 2 >= p->nslots){              // keep it half empty
    struct group **old = p->slots;
    uint size = p->nslots;
    p->nslots = size ? size * 2 : 64;
    if((p->slots = palloc(p->nslots * sizeof(*p->slots))) == 0)
      return 0;
    for(uint i = 0; i < size; i++)
      if(old[i])
        *group_slot(p, old[i]->hash, old[i]->keys, st->ngroup) = old[i];
  }
  struct group **slot = group_slot(p, hash, keys, st->ngroup), *g = *slot;
  if(g)
    return g;
  g = palloc(sizeof(*g));
  if(g == 0 || (g->keys = palloc(st->ngroup * sizeof(struct value))) == 0 ||
     (g->results = palloc(st->naggregates * sizeof(struct value))) == 0 ||
     (g->counts = palloc(st->naggregates * sizeof(uint64))) == 0)
    return 0;
  g->hash = hash;
  for(uint i = 0; i < st->ngroup; i++){
    g->keys[i] = keys[i];
    if(keep_value(&g->keys[i]) < 0)
      return 0;
  }
  for(uint i = 0; i < st->naggregates; i++){
    g->results[i].type = st->aggregates[i]->type;
    g->results[i].null = st->aggregates[i]->op != 'c';
  }
  *slot = g;
  p->ngroups++;
  if(p->last)
    p->last->next = g;
  else
    p->first = g;
  p->last = g;
  return g;
}
