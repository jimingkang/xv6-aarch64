// Down the tree once; then the entries follow each other in the leaves, and
// every one has the tid of its row.
struct bt_cursor cursor;
btree_seek(s, &key, &cursor);
for(uint i = 0; more && i < BATCH && out->left >= PAGE_SIZE; i++){
  uint tid;
  more = btree_step(s, &cursor, &key, &tid) && key.table == range->table &&
         key.column == range->column && key.key <= range->hi;
  if(!more)
    break;
  struct db_row *row = row_at(s, tid);
  if(row->xmin <= snapshot)
    out->rows[out->count++] = rowset_copy(out, row);
  if(++key.sub == 0 || range->column == 0){
    key.sub = 0;
    more = ++key.key != 0;
  }
  if(more && range->column == 0 && out->count - before >= max){
    part.hi = key.key - 1;
    *resume = key.key;
    stopped = 1;
    more = 0;
  }
}
