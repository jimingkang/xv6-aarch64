static int
lock_catalog(struct database *db, struct transaction *tx)
{
  struct db_row *row;
  return heap_lock(db, tx, PG_CLASS, 0, &row) < 0 ? -1 : 0;
}
