int
snapshot_take(struct database *db, struct transaction *tx)
{
  struct shm_state *s = db->shm;
  shared_lock(&s->lock);
  int r = tx_check(s, tx);
  if(r == 0){
    tx->snapshot = s->durable_txid + 1;
    s->snapshots[db->self] = tx->snapshot;
  }
  shared_unlock(&s->lock);
  return r;
}
