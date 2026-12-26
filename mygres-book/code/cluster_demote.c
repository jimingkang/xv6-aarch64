static void
cluster_demote(struct database *db)
{
  struct shm_state *s = db->shm;
  struct cluster_state *c = &s->cluster;
  c->writable = 0;
  c->ring_head = c->ring_tail = 0;
  wake_flush_waiters(db, 1);      // nobody knows what becomes of their records
  if(s->ready && s->next_lsn > c->raft.commit){
    // The pages have records that the new primary may not have.
    s->ready = 0;
    s->wal_failed = WAL_RETRY;
    s->buf_used[0] = s->buf_used[1] = 0;
    sync_signal(s->ckpt_sem, 1);
  }
}
