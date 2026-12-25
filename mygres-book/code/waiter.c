struct waiter {
  uint32 state;
  uint32 kind;
  uint64 txid;
  int sem;
  uint32 lock_owner;              // WAIT_LOCK: backend waited for, plus one
};
