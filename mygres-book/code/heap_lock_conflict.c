if(tx_check(s, tx) < 0 || lock_acquire(db, table, 0, key) < 0 ||
   tx_check(s, tx) < 0)
  goto failed;
if(tx_uses_snapshot(tx) && tx->snapshot &&
   range_changed(s, &range, tx->snapshot - 1)){
  fail("40001", "could not serialize access due to concurrent update; "
                "retry the transaction");
  goto failed;
}
if((op = staged_add(db, table, 0, key)) == 0)
  goto failed;
