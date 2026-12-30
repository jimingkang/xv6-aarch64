void
tx_fail(struct database *db, struct transaction *tx)
{
  if(nsavepoints){
    savepoint_restore(db, &savepoints[nsavepoints - 1]);
    tx->failed = 1;
    return;
  }
  tx_end(db, tx);
  tx->active = tx->block = tx->failed = 1;
}
