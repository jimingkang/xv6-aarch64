static void
report_error(void)
{
  struct error e = last_error;
  struct transaction *tx = &session.tx;
  if(tx->active && !tx->failed){
    // What we complain about must not be undone by a crash.
    tx_statement_end(session.db, tx, 0);
    if(tx->block)
      tx_fail(session.db, tx);
    else
      tx_end(session.db, tx);
  }
  pq_error("ERROR", &e);
}
