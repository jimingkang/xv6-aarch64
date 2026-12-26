int
heap_change(struct database *db, uint32 type, struct db_row *row)
{
  struct shm_state *s = db->shm;
  struct staged_tx *mine = &s->staged[db->self];
  int r = 0;
  shared_lock(&s->lock);
  struct staged_op *op = staged_find(s, db->self, row->table, 0, row->key);
  if(op == 0)
    r = fail("XX000", "row is not locked");
  else if(type == OP_PUT)
    r = staged_store(mine, op, row);
  if(r == 0){
    op->type = type;
  }
  shared_unlock(&s->lock);
  return r;
}
