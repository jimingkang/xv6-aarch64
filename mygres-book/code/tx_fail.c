void
tx_fail(struct database *db, struct transaction *tx)
{
  tx_end(db, tx);
  tx->active = tx->block = tx->failed = 1;
}
