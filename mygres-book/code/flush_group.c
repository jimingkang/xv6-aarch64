int
flush_group(struct database *db, int switch_seg)
{
  struct shm_state *s = db->shm;
  uint buf = s->active_buf, seg = s->cur_seg, length = s->buf_used[buf];
  uint64 off = s->seg_size[seg], txid = s->db_txid, end = s->next_lsn;
  uint32 term = s->cluster.queued_term;

  s->active_buf = !buf;
  if(switch_seg){
    s->cur_seg = !seg;
    // A standby of a cluster has more log than is in its pages.
    s->seg_start[!seg] = s->cluster.enabled && s->cluster.flushed_lsn > end ?
                         s->cluster.flushed_lsn : end;
  }
  if(length == 0)
    return 0;
  shared_unlock(&s->lock);
  int r = append_wal(seg, off, s->wal_buf[buf], length);
  shared_lock(&s->lock);
  s->buf_used[buf] = 0;
  if(r == 0){
    s->seg_size[seg] = off + length;
    s->wal_flushes++;
    if(s->cluster.enabled){
      // On this machine's card only: a majority must have it.
      cluster_flushed(db, end, term);
      return 0;
    }
    s->durable_txid = txid;
    wake_flush_waiters(db, 0);
    return 0;
  }

  // Shared rows already contain the failed transactions, and later ones may
  // build on them.  Nobody may see them: reload memory from disk.
  printf("mygres: WAL write failed; %s\n", r == -1 ?
         "reloading shared memory" :
         "database stopped until 'mygres recover' succeeds");
  s->ready = 0;
  s->wal_failed = r == -1 ? WAL_RETRY : WAL_UNKNOWN;
  s->buf_used[0] = s->buf_used[1] = 0;
  if(s->cluster.enabled)
    cluster_failed(s);
  wake_flush_waiters(db, 1);
  sync_signal(s->ckpt_sem, 1);
  return -1;
}
