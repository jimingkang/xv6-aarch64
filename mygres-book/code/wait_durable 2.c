int
wait_durable(struct database *db, uint64 txid)
{
  struct shm_state *s = db->shm;
  struct waiter *w = &s->waiters[db->self];
  int ok = s->ready;

  if(ok && txid > s->durable_txid){
    w->kind = WAIT_FLUSH;
    w->txid = txid;
    w->state = WAIT_PENDING;
    while(w->state == WAIT_PENDING){
      // In a cluster the record may be on the card and wait for the others.
      if(!s->flushing && !s->ckpt_waiting &&
         (!s->cluster.enabled || s->buf_used[s->active_buf])){
        s->flushing = 1;
        flush_group(db, 0);
        release_flush(db);
        continue;
      }
      shared_unlock(&s->lock);
      int r = sync_wait(w->sem);
      shared_lock(&s->lock);
      if(r < 0)
        w->state = WAIT_FAILED;
    }
    ok = w->state == WAIT_DONE;
    w->state = WAIT_IDLE;
  }
  shared_unlock(&s->lock);
  return ok ? 0 : -1;
}
