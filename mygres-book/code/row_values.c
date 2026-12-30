static int
row_values(struct context *c, struct statement *st, uint rel, struct db_row *row)
{
  struct value *v = c->columns + rel * ROW_VALUES;
  row_decode(statement_table(st, rel), row, v);
  if(st->system == 0)
    return 0;
  v += MAX_COLUMNS;
  memset(v, 0, SYSTEM_COLUMNS * sizeof(*v));
  v[SYSTEM_XMIN].type = TYPE_INT8;
  v[SYSTEM_XMIN].number = row->xmin;
  v[SYSTEM_CTID].type = TYPE_TEXT;
  v[SYSTEM_CTID].null = 1;
  if(!(st->system & 1U << SYSTEM_CTID) || row->xmin == 0)
    return 0;
  // The heap has the newest version only.
  struct shm_state *s = c->db->shm;
  shared_lock(&s->lock);
  int tid = btree_lookup(s, row->table, row->key);
  if(tid >= 0 && row_at(s, tid)->xmin != row->xmin)
    tid = -1;
  shared_unlock(&s->lock);
  if(tid < 0)
    return 0;
  if((v[SYSTEM_CTID].text = palloc(24)) == 0)
    return -1;
  v[SYSTEM_CTID].length = format_text(v[SYSTEM_CTID].text, 24, "(%d,%d)",
                                      (int)TID_PAGE(tid), (int)TID_SLOT(tid));
  v[SYSTEM_CTID].null = 0;
  return 0;
}
