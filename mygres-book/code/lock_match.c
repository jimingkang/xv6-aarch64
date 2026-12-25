static int
lock_match(struct database *db, struct transaction *tx, struct statement *st,
           struct context *c, struct db_row **row)
{
  int r = heap_lock(db, tx, (*row)->table, (*row)->key, row);
  return r <= 0 ? r : matches(c, st, *row);
}
