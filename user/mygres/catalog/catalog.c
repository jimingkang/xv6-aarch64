#include "user/mygres/mygres.h"
#include "user/mygres/nodes.h"

// Table definitions.  As in PostgreSQL a table is a row in pg_class plus one row
// per column in pg_attribute, and an index a row in pg_index, so CREATE and DROP
// go through the log like any other change.  tables[] in shared memory caches
// them.
//
// A database of version 4 has rows in pg_attribute without atttypmod.  A column
// that is missing at the end of a row is NULL.

static struct table_def builtin[] = {
  { 1, KV_TABLE, "kv", 2, 0, 0, 0, 0, {
    { "key", TYPE_INT4, 1, -1 }, { "value", TYPE_INT8, 0, -1 } } },
  { 1, PG_CLASS, "pg_class", 2, -1, -1, 0, 0, {
    { "oid", TYPE_INT8, 1, -1 }, { "relname", TYPE_TEXT, 1, -1 } } },
  { 1, PG_ATTRIBUTE, "pg_attribute", 7, -1, -1, 0, 0, {
    { "attrelid", TYPE_INT8, 1, -1 }, { "attname", TYPE_TEXT, 1, -1 },
    { "atttypid", TYPE_INT8, 1, -1 }, { "attnum", TYPE_INT4, 1, -1 },
    { "attnotnull", TYPE_BOOL, 1, -1 }, { "indisprimary", TYPE_BOOL, 1, -1 },
    { "atttypmod", TYPE_INT4, 0, -1 } } },
  { 1, PG_INDEX, "pg_index", 5, -1, -1, 0, 0, {
    { "indrelid", TYPE_INT8, 1, -1 }, { "indkey", TYPE_INT4, 1, -1 },
    { "indexname", TYPE_TEXT, 1, -1 }, { "indisunique", TYPE_BOOL, 1, -1 },
    { "indisprimary", TYPE_BOOL, 1, -1 } } },
};
#define NBUILTIN (sizeof(builtin) / sizeof(builtin[0]))

void
catalog_builtin(uint32 id, struct table_def *out)
{
  *out = builtin[id];
}

struct table_def *
catalog_by_id(struct shm_state *s, uint32 id)
{
  for(uint i = 0; i < MAX_TABLES; i++)
    if(s->tables[i].used && s->tables[i].id == id)
      return &s->tables[i];
  return 0;
}

static void
copy_name(char *out, struct value *v)
{
  uint n = v->length < NAME_LEN ? v->length : NAME_LEN - 1;
  memmove(out, v->text, n);
  out[n] = 0;
}

// What a row of pg_index says about its column.
void
catalog_read_index(struct db_row *row, struct column *column)
{
  struct value v[MAX_COLUMNS];
  row_decode(&builtin[PG_INDEX], row, v);
  copy_name(column->index_name, &v[2]);
  column->index = v[3].number ? INDEX_UNIQUE : INDEX_PLAIN;
}

// Read all definitions from the catalog rows.  Lock held.
void
catalog_load(struct shm_state *s)
{
  static struct table_def old[MAX_TABLES];
  struct value v[MAX_COLUMNS];
  struct db_row *row;
  uint n = 0, tid;
  memmove(old, s->tables, sizeof(old));
  memset(s->tables, 0, sizeof(s->tables));
  for(; n < NBUILTIN; n++)
    s->tables[n] = builtin[n];

  uint64 key = 0;
  for(; n < MAX_TABLES && (row = heap_next(s, PG_CLASS, &key, &tid)); key++){
    row_decode(&builtin[PG_CLASS], row, v);
    struct table_def *t = &s->tables[n++];
    t->used = 1;
    t->id = v[0].number;
    t->pkey = t->rowkey = -1;
    copy_name(t->name, &v[1]);
  }
  for(key = 0; (row = heap_next(s, PG_ATTRIBUTE, &key, &tid)); key++){
    row_decode(&builtin[PG_ATTRIBUTE], row, v);
    struct table_def *t = catalog_by_id(s, v[0].number);
    if(t == 0 || t->ncolumns == MAX_COLUMNS)
      continue;
    struct column *c = &t->columns[t->ncolumns];
    copy_name(c->name, &v[1]);
    c->type = v[2].number;
    c->not_null = v[4].number;
    c->typmod = v[6].null ? -1 : v[6].number;
    if(v[5].number){
      t->pkey = t->ncolumns;
      if(type_is_key(c->type))
        t->rowkey = t->ncolumns;
    }
    t->ncolumns++;
  }
  for(key = 0; (row = heap_next(s, PG_INDEX, &key, &tid)); key++){
    struct table_def *t = catalog_by_id(s, key >> 5);
    if(t && (key & 31) - 1 < t->ncolumns)
      catalog_read_index(row, &t->columns[(key & 31) - 1]);
  }
  for(uint i = 0; i < n; i++){
    struct table_def *t = &s->tables[i];
    t->last_txid = s->db_txid;
    for(uint j = 0; j < MAX_TABLES; j++)
      if(old[j].used && old[j].id == t->id){
        t->next_rowid = old[j].next_rowid;
        t->last_txid = old[j].last_txid;
      }
    // Continue after the highest row number in use.
    key = t->next_rowid;
    while(t->rowkey < 0 && heap_next(s, t->id, &key, &tid))
      t->next_rowid = ++key;
  }
}

// A private copy of a table's definition.
int
catalog_get(struct database *db, char *name, struct table_def *out)
{
  struct shm_state *s = db->shm;
  int found = 0;
  shared_lock(&s->lock);
  for(uint i = 0; i < MAX_TABLES && !found; i++)
    if(s->tables[i].used && strcmp(s->tables[i].name, name) == 0){
      *out = s->tables[i];
      found = 1;
    }
  shared_unlock(&s->lock);
  return found ? 0 : fail("42P01", "relation \"%s\" does not exist", name);
}

static int
put_row(struct database *db, struct transaction *tx, uint32 table, uint64 key,
        struct value *values)
{
  static uint64 buffer[PAGE_SIZE / 8];
  struct db_row *row = (struct db_row *)buffer, *old;
  if(heap_lock(db, tx, table, key, &old) < 0)
    return -1;
  row->table = table;
  row->key = key;
  return row_encode(&builtin[table], values, row) < 0 ? -1 :
         heap_change(db, OP_PUT, row);
}

static struct value
number_value(uint32 type, int64 n)
{
  struct value v = { type, 0, 0, { n }, 0 };
  return v;
}

static struct value
name_value(char *s)
{
  struct value v = { TYPE_TEXT, 0, strlen(s), { 0 }, s };
  return v;
}

// Only one CREATE or DROP at a time: they all lock this key.
static int
lock_catalog(struct database *db, struct transaction *tx)
{
  struct db_row *row;
  return heap_lock(db, tx, PG_CLASS, 0, &row) < 0 ? -1 : 0;
}

// The column of the index with this name, or -1.  *out gets the table.
int
catalog_find_index(struct database *db, char *name, struct table_def *out)
{
  struct shm_state *s = db->shm;
  int found = -1;
  shared_lock(&s->lock);
  for(uint i = 0; i < MAX_TABLES && found < 0; i++)
    for(uint j = 0; s->tables[i].used && j < s->tables[i].ncolumns; j++)
      if(s->tables[i].columns[j].index != INDEX_NONE &&
         strcmp(s->tables[i].columns[j].index_name, name) == 0){
        *out = s->tables[i];
        found = j;
      }
  shared_unlock(&s->lock);
  return found < 0 ? fail("42704", "index \"%s\" does not exist", name) : found;
}

static int
put_index(struct database *db, struct transaction *tx, uint64 table, uint column,
          char *name, int unique, int primary)
{
  static struct table_def other;
  struct value v[MAX_COLUMNS];
  if(catalog_find_index(db, name, &other) >= 0)
    return fail("42P07", "relation \"%s\" already exists", name);
  v[0] = number_value(TYPE_INT8, table);
  v[1] = number_value(TYPE_INT4, column + 1);
  v[2] = name_value(name);
  v[3] = number_value(TYPE_BOOL, unique);
  v[4] = number_value(TYPE_BOOL, primary);
  return put_row(db, tx, PG_INDEX, ATTRIBUTE_KEY(table, column + 1), v);
}

// Stage the catalog rows of a new table.  Its id comes from the transaction
// counter, so the caller must commit at once; the lock on the catalog keeps other
// CREATE TABLEs away until then.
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

// Stage the removal of the pg_class row.  Applying it removes everything else;
// see catalog_drop_rows().
int
catalog_drop(struct database *db, struct transaction *tx, struct table_def *def)
{
  struct db_row *row;
  if(def->id < FIRST_TABLE)
    return fail("42501", "table \"%s\" is built in", def->name);
  if(lock_catalog(db, tx) < 0)
    return -1;
  int r = heap_lock(db, tx, PG_CLASS, def->id, &row);
  if(r < 0)
    return -1;
  if(r == 0)
    return fail("42P01", "relation \"%s\" does not exist", def->name);
  return heap_change(db, OP_DELETE, row);
}

// Stage a pg_index row.  The commit fills the index; see build_new_index().
int
catalog_create_index(struct database *db, struct transaction *tx,
                     struct table_def *def, int column, char *name, int unique,
                     int primary)
{
  static struct table_def now;
  if(def->id < FIRST_TABLE)
    return fail("42501", "table \"%s\" is built in", def->name);
  if(lock_catalog(db, tx) < 0)
    return -1;
  if(catalog_find_index(db, name, &now) >= 0)
    return fail("42P07", "relation \"%s\" already exists", name);
  if(catalog_get(db, def->name, &now) < 0)
    return -1;
  if(now.id != def->id)
    return fail("40001", "the table was changed; try again");
  if(column == now.rowkey || now.columns[column].index != INDEX_NONE)
    return fail("0A000", "column \"%s\" already has an index; a second one is not "
                         "supported", now.columns[column].name);
  return put_index(db, tx, now.id, column, name, unique, primary);
}

int
catalog_drop_index(struct database *db, struct transaction *tx,
                   struct table_def *def, int column)
{
  struct db_row *row;
  if(column == def->pkey)
    return fail("2BP01", "cannot drop index \"%s\" because the primary key of "
                         "table \"%s\" requires it",
                def->columns[column].index_name, def->name);
  if(lock_catalog(db, tx) < 0)
    return -1;
  int r = heap_lock(db, tx, PG_INDEX, ATTRIBUTE_KEY(def->id, column + 1), &row);
  if(r <= 0)
    return r < 0 ? -1 : fail("42704", "index \"%s\" does not exist",
                             def->columns[column].index_name);
  return heap_change(db, OP_DELETE, row);
}

// Remove the rows, column definitions and indexes of a dropped table for a log
// record; if w is 0, only count them.  A commit and REDO do the same here: the
// log only has the pg_class row.
uint
catalog_drop_rows(struct shm_state *s, uint32 id, struct wal_record *w)
{
  struct { uint32 table; uint64 lo, hi; } part[] = {
    { id, 0, ~0UL },
    { PG_ATTRIBUTE, ATTRIBUTE_KEY(id, 0), ATTRIBUTE_KEY(id, 31) },
    { PG_INDEX, ATTRIBUTE_KEY(id, 0), ATTRIBUTE_KEY(id, 31) },
  };
  uint n = 0, tid;
  for(uint i = 0; i < 3; i++){
    uint64 key = part[i].lo;
    while(heap_next(s, part[i].table, &key, &tid) && key <= part[i].hi){
      struct bt_key k = { part[i].table, 0, key, 0 };
      n++;
      if(w){
        btree_remove(s, &k);
        page_set_slot(s, tid, 0, 0);
        s->pages[TID_PAGE(tid)].header.lsn = w->lsn;
      }
      if(key++ == ~0UL)
        break;
    }
  }
  for(uint i = 0; w && i < MAX_COLUMNS; i++)
    index_drop(s, id, i);
  return n;
}
