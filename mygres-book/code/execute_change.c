static int
execute_change(struct database *db, struct transaction *tx, struct statement *st,
               struct context *c)
{
  struct table_def *t = &st->table;
  struct value values[MAX_COLUMNS];
  struct rowset rows;
  int count = 0;
  if(tx->read_only)
    return fail("25006", "cannot change rows in a read-only transaction");
  if(scan(db, tx, st, c, &rows) < 0)
    return -1;
  for(uint i = 0; i < rows.count; i++){
    struct db_row *row = &rows.rows[i], new;
    int r = lock_match(db, tx, st, c, row);
    if(r < 0)
      return -1;
    if(r == 0)
      continue;
    count++;
    if(st->kind == S_DELETE){
      if(heap_change(db, OP_DELETE, row) < 0)
        return -1;
      continue;
    }
    // All expressions see the old values.
    memmove(values, c->columns, sizeof(values));
    for(uint j = 0; j < st->ntargets; j++)
      if(evaluate(c, st->targets[j].expr, &values[st->columns[j]]) < 0)
        return -1;
    memset(&new, 0, sizeof(new));
    new.table = row->table;
    new.key = row->key;
    if(row_encode(t, values, &new) < 0)
      return -1;
    if(t->pkey >= 0 && order_key(values[t->pkey].number) != row->key){
      if(heap_change(db, OP_DELETE, row) < 0 ||
         insert_values(db, tx, t, values) < 0)
        return -1;
    } else if(heap_change(db, OP_PUT, &new) < 0)
      return -1;
  }
  return count;
}
