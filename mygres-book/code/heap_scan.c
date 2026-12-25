int
heap_scan(struct database *db, struct transaction *tx, struct key_range *range,
          struct rowset *out)
{
  static struct staged_tx staged;
  enum { BATCH = 128 };
  struct shm_state *s = db->shm;
  uint64 snapshot = tx->snapshot ? tx->snapshot - 1 : ~0UL;
  uint64 key = range->lo;
  int more = range->lo <= range->hi, changed = 0;

  memset(out, 0, sizeof(*out));
  if(tx->isolation == ISO_SERIALIZABLE && more)
    remember_read(tx, range);
  while(more){
    if(rowset_reserve(out, BATCH) < 0)
      return -1;
    shared_lock(&s->lock);
    if(tx_check(s, tx) < 0){
      shared_unlock(&s->lock);
      return -1;
    }
    struct table_def *t = catalog_by_id(s, range->table);
    if(t == 0){
      shared_unlock(&s->lock);
      return fail("42P01", "the table was dropped");
    }
    for(uint i = 0; more && i < BATCH; i++){
      uint32 table = range->table;
      uint slot;
      more = btree_next(s, &table, &key, &slot) && table == range->table &&
             key <= range->hi;
      if(more && s->rows[slot].txid <= snapshot)
        out->rows[out->count++] = s->rows[slot];
      if(key++ == ~0UL)
        more = 0;
    }
    changed = t->last_txid > snapshot;
    if(range->lo == range->hi){
      if(out->count)
        s->index_hits++;
      else
        s->index_misses++;
    }
    shared_unlock(&s->lock);
  }

  if(changed){
    uint current = out->count;
    uint64 n = 0;
    for(more = 1; more; ){
      if(rowset_reserve(out, BATCH) < 0)
        return -1;
      shared_lock(&s->lock);
      if(snapshot < s->undo_lost){
        shared_unlock(&s->lock);
        return fail("72000", "snapshot too old: its row versions are gone");
      }
      if(n < s->undo_tail)
        n = s->undo_tail;
      for(uint i = 0; i < BATCH && n < s->undo_head; i++, n++){
        struct db_row *row = undo_visible(s, n, snapshot);
        if(row && in_range(range, row))
          out->rows[out->count++] = *row;
      }
      more = n < s->undo_head;
      shared_unlock(&s->lock);
    }
    if(merge_old_versions(out, current) < 0)
      return -1;
  }

  for(uint b = 0; b < MAX_BACKENDS; b++){
    if(b != db->self &&
       (tx->isolation != ISO_READ_UNCOMMITTED || tx->changing))
      continue;
    shared_lock(&s->lock);
    staged.nops = s->staged[b].nops;
    memmove(staged.ops, s->staged[b].ops, staged.nops * sizeof(staged.ops[0]));
    shared_unlock(&s->lock);
    for(uint i = 0; i < staged.nops; i++)
      if(in_range(range, &staged.ops[i].row) &&
         overlay(out, &staged.ops[i]) < 0)
        return -1;
  }
  return 0;
}
