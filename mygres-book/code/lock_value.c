static int
lock_value(struct database *db, struct transaction *tx, struct table_def *t,
           uint column, struct value *v, int add, uint64 row)
{
  struct shm_state *s = db->shm;
  uint64 hash = value_hash(v), needs = 0;
  int r = 0;
  shared_lock(&s->lock);
  if(staged_find(s, db->self, t->id, column + 1, hash) == 0 &&
     (tx_check(s, tx) < 0 || lock_acquire(db, t->id, column + 1, hash) < 0 ||
      tx_check(s, tx) < 0 || staged_add(db, t->id, column + 1, hash) == 0))
    r = -1;
  if(r == 0 && add && value_exists(s, db->self, t, column, v, row, &needs))
    r = duplicate(t, column);
  if(needs > tx->needs)
    tx->needs = needs;            // that row must be durable before we complain
  shared_unlock(&s->lock);
  return r;
}
