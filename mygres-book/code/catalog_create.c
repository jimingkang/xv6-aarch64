int
catalog_create(struct database *db, struct transaction *tx,
               struct table_def *def)
{
  static struct table_def other;
  struct shm_state *s = db->shm;
  uint used = 0;
  if(lock_catalog(db, tx) < 0)
    return -1;
  if(catalog_get(db, def->name, &other) == 0)
    return fail("42P07", "relation \"%s\" already exists", def->name);
  shared_lock(&s->lock);
  for(uint i = 0; i < MAX_TABLES; i++)
    used += s->tables[i].used;
  uint64 id = FIRST_TABLE + s->db_txid + 1;
  shared_unlock(&s->lock);
  if(used == MAX_TABLES)
    return fail("54000", "too many tables (at most %d)", MAX_TABLES - NBUILTIN);

  struct value v[MAX_COLUMNS];
  v[0] = number_value(TYPE_INT8, id);
  v[1] = name_value(def->name);
  if(put_row(db, tx, PG_CLASS, id, v) < 0)
    return -1;
  for(uint i = 0; i < def->ncolumns; i++){
    struct column *c = &def->columns[i];
    v[0] = number_value(TYPE_INT8, id);
    v[1] = name_value(c->name);
    v[2] = number_value(TYPE_INT8, c->type);
    v[3] = number_value(TYPE_INT4, i + 1);
    v[4] = number_value(TYPE_BOOL, c->not_null);
    v[5] = number_value(TYPE_BOOL, def->pkey == (int)i);
    v[6] = number_value(TYPE_INT4, c->typmod);
    if(put_row(db, tx, PG_ATTRIBUTE, ATTRIBUTE_KEY(id, i + 1), v) < 0)
      return -1;
    if(c->index != INDEX_NONE &&
       put_index(db, tx, id, i, c->index_name, 1, def->pkey == (int)i) < 0)
      return -1;
  }
  return 0;
}
