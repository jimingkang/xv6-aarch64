void
cluster_queued(struct shm_state *s, struct wal_record *w)
{
  struct cluster_state *c = &s->cluster;
  w->term = c->raft.term;
  w->prev_term = c->queued_term;
  c->queued_term = w->term;
  if(WAL_IS_PAGE(w))
    return;                       // no transaction waits for it
  c->ring_end[c->ring_head % COMMIT_RING] = w->lsn + w->length;
  c->ring_txid[c->ring_head % COMMIT_RING] = w->txid;
  c->ring_head++;
}
