uint sorted = range->column ? 0 : out->count;
if(changed){
  uint64 n = 0;
  for(more = 1; more; ){
    if(rowset_reserve(out, BATCH, 2 * PAGE_SIZE) < 0)
      return -1;
    shared_lock(&s->lock);
    if(snapshot < s->undo_lost){
      shared_unlock(&s->lock);
      return fail("72000", "snapshot too old: its row versions are gone");
    }
    if(n < s->undo_tail)
      n = s->undo_tail;
    for(uint i = 0; i < BATCH && n < s->undo_head && out->left >= PAGE_SIZE;
        i++, n = undo_next(s, n)){
      struct db_row *row = undo_visible(s, n, snapshot);
      if(row && in_range(range, row->table, row->key))
        out->rows[out->count++] = rowset_copy(out, row);
    }
    more = n < s->undo_head;
    shared_unlock(&s->lock);
  }
}
if(merge_rows(out, sorted) < 0)
  return -1;
