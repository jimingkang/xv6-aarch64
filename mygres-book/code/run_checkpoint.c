int
run_checkpoint(struct database *db)
{
  struct shm_state *s = db->shm;
  static uchar pages[HEAP_PAGES], index_pages[BT_PAGES];
  int r = -1;

  if(allocate_copies() < 0)
    return -1;
  shared_lock(&s->lock);
  if(!s->ready || acquire_flush(s) < 0){
    shared_unlock(&s->lock);
    return -1;
  }
  uint other = !s->cur_seg;
  if(!s->ready || s->next_lsn == s->checkpoint_lsn){
    r = s->ready ? 0 : -1;
    release_flush(db);
    shared_unlock(&s->lock);
    return r;
  }
  // The last checkpoint finished but could not empty its segment.
  if(s->seg_size[other] && s->checkpoint_lsn >= s->seg_start[s->cur_seg] &&
     s->seg_start[s->cur_seg] <= cluster_keep(s)){
    shared_unlock(&s->lock);
    r = truncate_wal(other, 0);
    shared_lock(&s->lock);
    if(r < 0){
      release_flush(db);
      shared_unlock(&s->lock);
      return -1;
    }
    s->seg_size[other] = 0;
  }

  uint64 lsn = s->next_lsn, txid = s->db_txid, nrows = s->nrows;
  uint32 term = s->cluster.applied_term;
  struct bt_meta index = s->index;
  uint file = !s->index_file;
  memmove(pages, s->dirty, sizeof(pages));
  memset(s->dirty, 0, sizeof(s->dirty));
  for(uint i = 0; i < HEAP_PAGES; i++)
    if(pages[i]){
      copy_heap[i] = s->pages[i];
    }
  memmove(index_pages, s->index_dirty[file], sizeof(index_pages));
  memset(s->index_dirty[file], 0, BT_PAGES);
  for(uint i = 1; i < index.npages; i++)
    if(index_pages[i])
      memmove(&copy_index[i], &s->index_pages[i], PAGE_SIZE);
  // If an earlier checkpoint failed, the other segment is still needed; stay
  // in this one until main.db has caught up.
  r = flush_group(db, s->seg_size[other] == 0);
  release_flush(db);
  shared_unlock(&s->lock);
  if(r < 0)
    return -1;                    // recovery rebuilds the dirty maps

  // In a cluster the pages of a leader may have what a majority does not have
  // yet, and what may never be committed.  That must not get into main.db.
  if((s->cluster.enabled && cluster_before_checkpoint(db, lsn) < 0) ||
     write_checkpoint(copy_heap, pages, &index, copy_index, index_pages, file,
                      lsn, txid, nrows, term) < 0){
    shared_lock(&s->lock);
    for(uint i = 0; i < HEAP_PAGES; i++)
      s->dirty[i] |= pages[i];
    for(uint i = 0; i < BT_PAGES; i++)
      s->index_dirty[file][i] |= index_pages[i];
    s->header_unsure = 1;         // REDO works from either header
    shared_unlock(&s->lock);
    return -1;
  }
  shared_lock(&s->lock);
  s->checkpoint_lsn = lsn;
  s->index_file = file;
  s->header_unsure = 0;
  s->checkpoints++;
  // A cluster node keeps the older segment while its own pages or another
  // node still need it, and a standby may be writing the log right now.
  int owned = s->cluster.enabled && acquire_flush(s) == 0;
  other = !s->cur_seg;
  int cut = !s->cluster.enabled ||
            (owned && lsn >= s->seg_start[s->cur_seg] &&
             s->seg_start[s->cur_seg] <= cluster_keep(s));
  shared_unlock(&s->lock);

  // If this fails, REDO skips the segment and the next checkpoint retries.
  cut = cut && truncate_wal(other, 0) == 0;
  shared_lock(&s->lock);
  if(cut)
    s->seg_size[other] = 0;
  if(owned)
    release_flush(db);
  shared_unlock(&s->lock);
  return 0;
}
