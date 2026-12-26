static void
cluster_committed(struct database *db)
{
  struct shm_state *s = db->shm;
  struct cluster_state *c = &s->cluster;
  while(c->ring_tail != c->ring_head &&
        c->ring_end[c->ring_tail % COMMIT_RING] <= c->raft.commit){
    s->durable_txid = c->ring_txid[c->ring_tail % COMMIT_RING];
    c->ring_tail++;
  }
  if(c->raft.role == RAFT_LEADER && c->raft.commit > c->raft.term_start)
    c->caught_up = 1;
  wake_flush_waiters(db, 0);
}
