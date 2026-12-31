void
apply_record(struct shm_state *s, struct wal_record *w)
{
  int catalog = 0;
  uint used = 0;
  for(uint i = 0; i < w->nops; i++){
    struct wal_op *op = (struct wal_op *)&w->ops[used];
    struct db_row *new = &op->row;
    struct bt_key key = { new->table, 0, new->key, 0 };
    if(op->type == OP_PAGE){
      page_restore(s, TID_PAGE(op->tid), &op->row, w->lsn);
      used += WAL_PAGE_OP;
      continue;
    }
    used += WAL_OP_SIZE(op);
    if(s->ready){
      struct table_def *t = catalog_by_id(s, new->table);
      struct db_row *old = op->old == NO_TID ? 0 : row_at(s, op->old);
      if(old){
        undo_push(s, old, w->txid);
      }
      if(t){
        index_change(s, t, old, op->old, op->type == OP_PUT ? new : 0, op->tid);
        t->last_txid = w->txid;
      }
    }
    if(op->old != NO_TID && (op->type == OP_DELETE || op->old != op->tid))
      change_page(s, op->old, 0, 0, w->lsn);
    if(op->type == OP_PUT){
      change_page(s, op->tid, op->offset, new, w->lsn);
      btree_put(s, &key, op->tid);
    } else {
      btree_remove(s, &key);
      s->last_delete_txid = w->txid;
      if(new->table == PG_CLASS)
        catalog_drop_rows(s, new->key, w);
      if(new->table == PG_INDEX)
        index_drop(s, new->key >> 5, (new->key & 31) - 1);
    }
    catalog |= new->table == PG_CLASS || new->table == PG_ATTRIBUTE ||
               new->table == PG_INDEX;
  }
  s->db_txid = w->txid;
  s->nrows = w->target_count;
  s->cluster.applied_term = w->term;
  if(catalog && s->ready)
    catalog_load(s);
}
