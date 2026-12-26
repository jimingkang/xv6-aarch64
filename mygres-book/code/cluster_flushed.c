void
cluster_flushed(struct database *db, uint64 end, uint32 term)
{
  struct cluster_state *c = &db->shm->cluster;
  c->flushed_lsn = end;
  c->last_term = term;
  cluster_react(db, raft_advance(&c->raft, end));
  cluster_wake(db->shm);
}
