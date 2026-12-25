static int
insert_values(struct database *db, struct transaction *tx, struct table_def *t,
              struct value *values)
{
  struct db_row row, old;
  memset(&row, 0, sizeof(row));
  row.table = t->id;
  if(row_encode(t, values, &row) < 0)
    return -1;
  row.key = t->pkey >= 0 ? order_key(values[t->pkey].number) :
                           heap_new_rowid(db, t->id);
  int r = heap_lock(db, tx, t->id, row.key, &old);
  if(r < 0)
    return -1;
  if(r == 1)
    return fail("23505", "duplicate key value violates unique constraint "
                         "\"%s_pkey\"", t->name);
  return heap_change(db, OP_PUT, &row);
}
