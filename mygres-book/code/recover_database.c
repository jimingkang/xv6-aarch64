int
recover_database(struct database *db, int verbose)
{
  struct shm_state *s = db->shm;
  s->ready = 0;
  s->wal_failed = WAL_UNKNOWN;
  if(read_db_header(DB_PATH, &disk_header) < 0 || !usable_header(&disk_header) ||
     load_heap(s) < 0){
    printf("mygres: cannot read %s\n", DB_PATH);
    return -1;
  }
  memset(s->dirty, 0, sizeof(s->dirty));
  s->db_txid = disk_header.txid;
  s->nrows = disk_header.nrows;
  s->checkpoint_lsn = s->next_lsn = disk_header.checkpoint_lsn;
  s->cluster.applied_term = disk_header.term;
  int loaded = btree_load(s, s->checkpoint_lsn) == 0;
  if(!loaded){
    if(verbose && s->nrows)
      printf("mygres: rebuilding the index\n");
    s->index_file = 1;            // the next copy goes to file 0
    btree_rebuild(s);
  }
  uint64 replayed, count;
  if(redo_wal(s, &replayed, verbose) < 0)
    return -1;

  // Checked after REDO: rows torn by a checkpoint have been replaced by now.
  if(heap_verify(s, &count) < 0)
    return -1;
  if(count != s->nrows || count != s->index.nitems){
    printf("mygres: expected rows=%l but found=%l, in the index=%l\n",
           s->nrows, count, s->index.nitems);
    return -1;
  }
  catalog_load(s);
  if(replayed || !loaded)
    index_rebuild(s);

  // A cluster node keeps its log: the others may need it, and what is not
  // committed yet is not in the pages.
  if(!s->cluster.enabled && (s->seg_size[0] > 0 || s->seg_size[1] > 0)){
    // Older segment first: the newer one alone is still a valid log.
    if(write_checkpoint(s->pages, s->dirty, &s->index, s->index_pages,
                        s->index_dirty[!s->index_file], !s->index_file,
                        s->next_lsn, s->db_txid, s->nrows, 0) < 0 ||
       truncate_wal(!s->cur_seg, 0) < 0 || truncate_wal(s->cur_seg, 0) < 0){
      printf("mygres: cannot write the recovered database\n");
      return -1;
    }
    s->index_file = !s->index_file;
    memset(s->index_dirty[s->index_file], 0, BT_PAGES);
    memset(s->dirty, 0, sizeof(s->dirty));
    s->checkpoint_lsn = s->next_lsn;
    s->checkpoints++;
  }
  if(!s->cluster.enabled){
    s->cur_seg = 0;
    s->seg_size[0] = s->seg_size[1] = 0;
    s->seg_start[0] = s->next_lsn;
  }
  s->active_buf = 0;
  s->buf_used[0] = s->buf_used[1] = 0;
  s->durable_txid = s->db_txid;
  s->last_delete_txid = 0;
  // Old versions may come from commits that are lost now.
  s->undo_tail = s->undo_head;
  s->undo_lost = s->db_txid;
  s->ckpt_requested = 0;
  s->header_unsure = 0;
  s->epoch++;
  s->wal_failed = WAL_OK;
  if(s->cluster.enabled)
    cluster_recovered(s);
  __sync_synchronize();
  s->ready = 1;
  return 0;
}
