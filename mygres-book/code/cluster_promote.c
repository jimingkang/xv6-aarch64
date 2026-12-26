static void
cluster_promote(struct database *db)
{
  struct shm_state *s = db->shm;
  struct cluster_state *c = &s->cluster;
  shared_lock(&s->lock);
  if(!raft_won(&c->raft) || !stored(c) || own_flush(s) < 0){
    shared_unlock(&s->lock);
    return;
  }
  // Another process may have done it while we waited for the log.
  if(!raft_won(&c->raft)){
    release_flush(db);
    shared_unlock(&s->lock);
    return;
  }
  uint64 term = c->raft.term;
  shared_unlock(&s->lock);
  int ok = cluster_apply(db, 1) == 0;
  shared_lock(&s->lock);
  ok = ok && raft_won(&c->raft) && c->raft.term == term && s->ready &&
       s->next_lsn == c->flushed_lsn;
  if(ok){
    raft_lead(&c->raft, c->flushed_lsn, c->last_term, clock_us());
    c->queued_term = c->last_term;
    c->ring_head = c->ring_tail = 0;
    memset(&link_record, 0, WAL_HEADER_SIZE);
    link_record.length = WAL_HEADER_SIZE;
    link_record.txid = s->db_txid;
    link_record.target_count = s->nrows;
    wal_queue(s, &link_record);
    c->writable = 1;
    flush_group(db, 0);
  } else if(c->raft.role != RAFT_LEADER)
    cluster_demote(db);           // the pages may be ahead of commit now
  release_flush(db);
  shared_unlock(&s->lock);
  if(ok)
    printf("mygres: node %d is the primary of term %l\n", c->file.self, term);
}
