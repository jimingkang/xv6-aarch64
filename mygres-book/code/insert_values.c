static int
insert_values(struct database *db, struct transaction *tx, struct table_def *t,
              struct value *values)
{
  struct db_row *old, *row = make_row(t, values, 0);
  if(row == 0)
    return -1;
  row->key = t->rowkey >= 0 ? order_key(values[t->rowkey].number) :
                              heap_new_rowid(db, t->id);
  int r = heap_lock(db, tx, t->id, row->key, &old);
  if(r < 0)
    return -1;
  if(r == 1)
    return fail("23505", "duplicate key value violates unique constraint "
                         "\"%s_pkey\"", t->name);
  return index_lock(db, tx, t, 0, row) < 0 ? -1 : heap_change(db, OP_PUT, row);
}
