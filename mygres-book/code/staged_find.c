struct staged_op *
staged_find(struct shm_state *s, uint backend, uint32 table, uint64 key)
{
  struct staged_tx *t = &s->staged[backend];
  for(uint i = 0; i < t->nops; i++)
    if(t->ops[i].row.key == key && t->ops[i].row.table == table)
      return &t->ops[i];
  return 0;
}
