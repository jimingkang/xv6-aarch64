int
heap_change(struct database *db, uint32 type, struct db_row *row)
{
  struct shm_state *s = db->shm;
  shared_lock(&s->lock);
  struct staged_op *op = staged_find(s, db->self, row->table, row->key);
  if(op){
    op->type = type;
    op->row = *row;
    op->row.state = ROW_USED;
  }
  shared_unlock(&s->lock);
  return op ? 0 : fail("XX000", "row is not locked");
}
