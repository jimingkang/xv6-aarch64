struct staged_op *
staged_find(struct shm_state *s, uint backend, uint32 table, uint32 column,
            uint64 key)
{
  struct staged_tx *t = &s->staged[backend];
  for(uint i = 0; i < t->nops; i++)
    if(t->ops[i].key == key && t->ops[i].table == table &&
       t->ops[i].column == column)
      return &t->ops[i];
  return 0;
}
