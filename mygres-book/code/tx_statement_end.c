int
tx_statement_end(struct database *db, struct transaction *tx, uint changed)
{
  if(!tx_uses_snapshot(tx))
    snapshot_release(db, tx);
  uint64 needs = tx->needs;
  tx->needs = 0;
  if(needs == 0 || (changed && !tx->block))
    return 0;
  shared_lock(&db->shm->lock);
  return wait_durable(db, needs) == 0 ? 0 :
         fail("58030", "could not write the log");
}
