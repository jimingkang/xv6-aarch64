int
tx_statement_start(struct database *db, struct transaction *tx)
{
  int r = 0;
  tx->queried = 1;
  if(tx->isolation == ISO_READ_UNCOMMITTED || (tx_uses_snapshot(tx) && tx->snapshot)){
    shared_lock(&db->shm->lock);
    r = tx_check(db->shm, tx);
    shared_unlock(&db->shm->lock);
    return r;
  }
  snapshot_release(db, tx);
  return snapshot_take(db, tx);
}
