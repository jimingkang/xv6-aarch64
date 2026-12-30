void
staged_restore(struct database *db, struct staged_op *ops, uint nops,
               uchar *data, uint used)
{
  struct staged_tx *t = &db->shm->staged[db->self];
  int had = t->nops != 0;
  memmove(t->ops, ops, nops * sizeof(ops[0]));
  memmove(t->data, data, used);
  t->nops = nops;
  t->used = used;
  if(had)
    wake_lock_waiters(db);
}
