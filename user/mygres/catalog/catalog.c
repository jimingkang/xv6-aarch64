#include "user/mygres/mygres.h"
#include "user/mygres/nodes.h"

// Table definitions.  As in PostgreSQL a table is a row in pg_class plus one row
// per column in pg_attribute, so CREATE and DROP TABLE go through the log like
// any other change.  tables[] in shared memory caches them.

static struct table_def builtin[] = {
  { 1, KV_TABLE, "kv", 2, 0, 0, 0, {
    { "key", TYPE_INT4, 1 }, { "value", TYPE_INT8, 0 } } },
  { 1, PG_CLASS, "pg_class", 2, -1, 0, 0, {
    { "oid", TYPE_INT8, 1 }, { "relname", TYPE_TEXT, 1 } } },
  { 1, PG_ATTRIBUTE, "pg_attribute", 6, -1, 0, 0, {
    { "attrelid", TYPE_INT8, 1 }, { "attname", TYPE_TEXT, 1 },
    { "atttypid", TYPE_INT8, 1 }, { "attnum", TYPE_INT4, 1 },
    { "attnotnull", TYPE_BOOL, 1 }, { "indisprimary", TYPE_BOOL, 1 } } },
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

// Read all definitions from the catalog rows.  Lock held.
void
catalog_load(struct shm_state *s)
{
  static struct table_def old[MAX_TABLES];
  struct value v[MAX_COLUMNS];
  uint n = 0, slot;
  memmove(old, s->tables, sizeof(old));
  memset(s->tables, 0, sizeof(s->tables));
  for(; n < NBUILTIN; n++)
    s->tables[n] = builtin[n];

  uint32 table = PG_CLASS;
  uint64 key = 0;
  for(; btree_next(s, &table, &key, &slot) && table == PG_CLASS &&
        n < MAX_TABLES; key++){
    row_decode(&builtin[PG_CLASS], &s->rows[slot], v);
    struct table_def *t = &s->tables[n++];
    t->used = 1;
    t->id = v[0].number;
    t->pkey = -1;
    copy_name(t->name, &v[1]);
  }
  table = PG_ATTRIBUTE;
  key = 0;
  for(; btree_next(s, &table, &key, &slot) && table == PG_ATTRIBUTE; key++){
    row_decode(&builtin[PG_ATTRIBUTE], &s->rows[slot], v);
    struct table_def *t = catalog_by_id(s, v[0].number);
    if(t == 0 || t->ncolumns == MAX_COLUMNS)
      continue;
    struct column *c = &t->columns[t->ncolumns];
    copy_name(c->name, &v[1]);
    c->type = v[2].number;
    c->not_null = v[4].number;
    if(v[5].number)
      t->pkey = t->ncolumns;
    t->ncolumns++;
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
    table = t->id;
    key = t->next_rowid;
    while(t->pkey < 0 && btree_next(s, &table, &key, &slot) && table == t->id)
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
  struct db_row row;
  int r = heap_lock(db, tx, table, key, &row);
  if(r < 0)
    return -1;
  memset(&row, 0, sizeof(row));
  row.table = table;
  row.key = key;
  return row_encode(&builtin[table], values, &row) < 0 ? -1 :
         heap_change(db, OP_PUT, &row);
}

static struct value
number_value(uint32 type, int64 n)
{
  struct value v = { type, 0, 0, n, 0 };
  return v;
}

static struct value
name_value(char *s)
{
  struct value v = { TYPE_TEXT, 0, strlen(s), 0, s };
  return v;
}

// Stage the catalog rows of a new table.  Its id comes from the transaction
// counter, so the caller must commit at once; the lock on catalog key 0 keeps
// other CREATE TABLEs away until then.
int
catalog_create(struct database *db, struct transaction *tx,
               struct table_def *def)
{
  struct shm_state *s = db->shm;
  struct table_def other;
  struct db_row row;
  uint used = 0;
  if(heap_lock(db, tx, PG_CLASS, 0, &row) < 0)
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
    v[0] = number_value(TYPE_INT8, id);
    v[1] = name_value(def->columns[i].name);
    v[2] = number_value(TYPE_INT8, def->columns[i].type);
    v[3] = number_value(TYPE_INT4, i + 1);
    v[4] = number_value(TYPE_BOOL, def->columns[i].not_null);
    v[5] = number_value(TYPE_BOOL, def->pkey == (int)i);
    if(put_row(db, tx, PG_ATTRIBUTE, ATTRIBUTE_KEY(id, i + 1), v) < 0)
      return -1;
  }
  return 0;
}

// Stage the removal of the pg_class row.  Applying it removes everything else;
// see catalog_drop_rows().
int
catalog_drop(struct database *db, struct transaction *tx, struct table_def *def)
{
  struct db_row row;
  if(def->id < FIRST_TABLE)
    return fail("42501", "table \"%s\" is built in", def->name);
  int r = heap_lock(db, tx, PG_CLASS, def->id, &row);
  if(r < 0)
    return -1;
  if(r == 0)
    return fail("42P01", "relation \"%s\" does not exist", def->name);
  return heap_change(db, OP_DELETE, &row);
}

// Remove, or only count, the rows and column definitions of a dropped table.
// A commit and REDO do the same here: the log only has the pg_class row.
uint
catalog_drop_rows(struct shm_state *s, uint32 id, int count_only)
{
  struct { uint32 table; uint64 lo, hi; } part[2] = {
    { id, 0, ~0UL },
    { PG_ATTRIBUTE, ATTRIBUTE_KEY(id, 0), ATTRIBUTE_KEY(id, 31) },
  };
  uint n = 0, slot;
  for(uint i = 0; i < 2; i++){
    uint32 table = part[i].table;
    uint64 key = part[i].lo;
    while(btree_next(s, &table, &key, &slot) && table == part[i].table &&
          key <= part[i].hi){
      n++;
      if(!count_only){
        btree_remove(s, table, key);
        memset(&s->rows[slot], 0, sizeof(s->rows[slot]));
        s->dirty[slot / ROWS_PER_PAGE] = 1;
        if(slot < s->free_hint)
          s->free_hint = slot;
      }
      if(key++ == ~0UL)
        break;
    }
  }
  return n;
}
