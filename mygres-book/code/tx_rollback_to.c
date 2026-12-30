int
tx_rollback_to(struct database *db, struct transaction *tx, char *name)
{
  int n = savepoint_find(name);
  if(n < 0)
    return -1;
  savepoint_restore(db, &savepoints[n]);
  savepoints_drop(n + 1);
  tx->failed = 0;
  return 0;
}
