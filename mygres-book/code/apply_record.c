static void
apply_record(struct shm_state *s, struct wal_record *w)
{
  int catalog = 0;
  for(uint i = 0; i < w->nops; i++){
    uint slot = w->ops[i].slot;
    struct db_row *new = &w->ops[i].row;
    if(s->ready){
      struct table_def *t = catalog_by_id(s, new->table);
      if(s->rows[slot].state == ROW_USED)
        undo_push(s, &s->rows[slot], w->txid);
      if(t)
        t->last_txid = w->txid;
    }
    if(w->ops[i].type == OP_PUT)
      btree_put(s, new->table, new->key, slot);
    else {
      btree_remove(s, new->table, new->key);
      s->last_delete_txid = w->txid;
      if(slot < s->free_hint)
        s->free_hint = slot;
      if(new->table == PG_CLASS)
        catalog_drop_rows(s, new->key, 0);
    }
    s->rows[slot] = *new;
    s->dirty[slot / ROWS_PER_PAGE] = 1;
    catalog |= new->table == PG_CLASS || new->table == PG_ATTRIBUTE;
  }
  s->db_txid = w->txid;
  s->nrows = w->target_count;
  if(catalog && s->ready)
    catalog_load(s);
}
