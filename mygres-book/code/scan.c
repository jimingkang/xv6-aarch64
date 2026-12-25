static int
scan(struct database *db, struct transaction *tx, struct statement *st,
     struct context *c, struct rowset *rows)
{
  struct key_range range;
  if(plan_range(c, &st->table, st->where, &range) < 0 ||
     heap_scan(db, tx, &range, rows) < 0)
    return -1;
  uint kept = 0;
  for(uint i = 0; i < rows->count; i++){
    int r = matches(c, st, &rows->rows[i]);
    if(r < 0)
      return -1;
    if(r)
      rows->rows[kept++] = rows->rows[i];
  }
  rows->count = kept;
  return 0;
}
