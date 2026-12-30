int
tx_savepoint(struct database *db, struct transaction *tx, char *name)
{
  struct staged_tx *mine = &db->shm->staged[db->self];
  if(nsavepoints == MAX_SAVEPOINTS)
    return fail("54000", "a transaction can have at most %d savepoints at the "
                         "same time", MAX_SAVEPOINTS);
  // Nobody else changes this entry, so its size can be read without the lock.
  struct savepoint *p = &savepoints[nsavepoints];
  uint length = ROUND8(strlen(name) + 1), bytes = mine->nops * sizeof(mine->ops[0]);
  p->nops = mine->nops;
  p->used = mine->used;
  if((p->name = malloc(length + bytes + p->used)) == 0)
    return fail("53200", "out of memory");
  strcpy(p->name, name);
  p->ops = (struct staged_op *)(p->name + length);
  p->data = (uchar *)p->ops + bytes;
  shared_lock(&db->shm->lock);
  memmove(p->ops, mine->ops, bytes);
  memmove(p->data, mine->data, p->used);
  shared_unlock(&db->shm->lock);
  nsavepoints++;
  return 0;
}
