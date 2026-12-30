static int
execute_change(struct exec *x, struct plan *plan)
{
  struct database *db = x->db;
  struct transaction *tx = x->tx;
  struct statement *st = x->st;
  struct context *c = x->c;
  struct table_def *t = &st->table;
  struct value values[MAX_COLUMNS];
  int count = 0, more;
  if(tx->read_only)
    return fail("25006", "cannot change rows in a read-only transaction");
  while((more = next_row(x, plan->child)) > 0){
    struct db_row *row = x->row, *new;
    int r = lock_match(db, tx, st, c, &row);
    if(r < 0)
      return -1;
    if(r == 0)
      continue;
    count++;
    if(st->kind == S_DELETE){
      if(index_lock(db, tx, t, row, 0) < 0 ||
         heap_change(db, OP_DELETE, row) < 0)
        return -1;
      continue;
    }
    // All expressions see the old values.
    memmove(values, c->columns, sizeof(values));
    for(uint j = 0; j < st->ntargets; j++)
      if(evaluate(c, st->targets[j].expr, &values[st->columns[j]]) < 0)
        return -1;
    if((new = make_row(t, values, row->key)) == 0)
      return -1;
    if(t->rowkey >= 0 && !values[t->rowkey].null &&
       order_key(values[t->rowkey].number) != row->key){
      if(index_lock(db, tx, t, row, 0) < 0 ||
         heap_change(db, OP_DELETE, row) < 0 ||
         insert_values(db, tx, t, values) < 0)
        return -1;
    } else if(index_lock(db, tx, t, row, new) < 0 ||
              heap_change(db, OP_PUT, new) < 0)
      return -1;
  }
  return more < 0 ? -1 : count;
}
