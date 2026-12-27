int
cluster_wait_applied(struct database *db, uint64 lsn)
{
  struct shm_state *s = db->shm;
  struct waiter *w = &s->waiters[db->self];
  uint64 start = clock_us();
  int ok;
  shared_lock(&s->lock);
  while(!(ok = s->ready && s->cluster.caught_up && s->next_lsn >= lsn) &&
        clock_us() - start < RAFT_ELECTION_US){
    w->kind = WAIT_APPLY;
    w->txid = lsn;
    w->state = WAIT_PENDING;
    shared_unlock(&s->lock);
    int r = sync_wait(w->sem);
    shared_lock(&s->lock);
    if(r < 0)
      break;
  }
  w->state = WAIT_IDLE;
  shared_unlock(&s->lock);
  return ok ? 0 : -1;
}
