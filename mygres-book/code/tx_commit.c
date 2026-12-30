int
tx_commit(struct database *db, struct transaction *tx, int wal_only)
{
  struct shm_state *s = db->shm;
  shared_lock(&s->lock);
  if(tx_check(s, tx) < 0 || standby_check(db) < 0 || prepare_record(db, tx) < 0){
    shared_unlock(&s->lock);
    return -1;
  }
  if(commit_record.nops == 0){
    shared_unlock(&s->lock);
    return 0;
  }
  // Later transactions may build on these rows right away.  They follow in the
  // log, so they cannot become durable without this one.  Readers do not see
  // them before that.
  wal_queue(s, &commit_record);
  lock_release_all(db);
  if(wait_durable(db, commit_record.txid) < 0)
    return s->cluster.enabled && !s->cluster.writable ?
           fail("08007", "this node stopped being the primary before a majority "
                         "confirmed the commit; it may or may not have happened") :
           fail("58030", "could not write the log");

  shared_lock(&s->lock);
  s->commits++;
  // A cluster node may have to keep its log beyond the checkpoint.
  int request = !wal_only && !s->ckpt_requested &&
                (s->cluster.enabled ? s->next_lsn - s->checkpoint_lsn :
                                      s->seg_size[s->cur_seg]) >= WAL_CHECKPOINT_BYTES;
  if(request)
    s->ckpt_requested = 1;
  shared_unlock(&s->lock);
  if(request)
    sync_signal(s->ckpt_sem, 1);
  if(wal_only)
    printf("mygres: WAL durable tx=%l lsn=%l operations=%d; "
           "DB pages not written\n", commit_record.txid, commit_record.lsn, commit_record.nops);
  return 0;
}
