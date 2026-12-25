if(tx_check(s, tx) < 0 || lock_acquire(db, table, key) < 0 ||
   tx_check(s, tx) < 0)
  goto failed;
if(tx_uses_snapshot(tx) && tx->snapshot &&
   range_changed(s, &range, tx->snapshot - 1)){
  fail("40001", "could not serialize access due to concurrent update; "
                "retry the transaction");
  goto failed;
}
if(mine->nops == MAX_TX_OPS){
  fail("54000", "a transaction can change or lock at most %d rows",
       MAX_TX_OPS);
  goto failed;
}
op = &mine->ops[mine->nops++];
memset(op, 0, sizeof(*op));
op->row.table = table;
op->row.key = key;
