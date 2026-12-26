static int
redo_segment(struct shm_state *s, struct redo_state *r, uint seg, int last,
             int verbose)
{
  uint64 off = 0;
  while(off < r->size[seg]){
    int status = read_wal_record(r->fd[seg], off, r->size[seg], &wal_buffer);
    if(status < 0){
      printf("mygres: WAL read error in segment %d offset=%l\n", seg, off);
      return -1;
    }
    if(status == 0)
      break;
    // The first record may predate the checkpoint, but must not follow a gap;
    // later ones must continue exactly where the previous one ended.
    if(r->started ? wal_buffer.lsn != r->lsn :
                    wal_buffer.lsn > s->checkpoint_lsn){
      printf("mygres: WAL gap at lsn=%l\n", wal_buffer.lsn);
      return -1;
    }
    r->started = 1;
    r->lsn = wal_buffer.lsn + wal_buffer.length;
    r->last_term = wal_buffer.term;
    off += wal_buffer.length;
    if(wal_buffer.lsn >= s->checkpoint_lsn && (!r->cluster || r->lsn <= r->limit)){
      apply_record(s, &wal_buffer);
      r->applied = r->lsn;
      r->replayed++;
    }
  }
  if(off == r->size[seg])
    return 0;
  int damaged = !last;
  for(uint64 p = off + 16; !damaged && p < r->size[seg]; p += 16){
    int status = read_wal_record(r->fd[seg], p, r->size[seg], &wal_buffer);
    if(status < 0)
      return -1;
    damaged = status;
  }
  if(damaged){
    printf("mygres: WAL segment %d is corrupt at offset=%l\n", seg, off);
    return -1;
  }
  if(verbose)
    printf("mygres: discard incomplete WAL tail, %l bytes\n",
           r->size[seg] - off);
  // A cluster node keeps its log, so the next record must find a clean end.
  if(r->cluster){
    if(truncate_wal(seg, off) < 0)
      return -1;
    r->size[seg] = off;
  }
  return 0;
}
