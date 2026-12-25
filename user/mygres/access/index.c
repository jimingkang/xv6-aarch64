#include "user/mygres/mygres.h"
#include "user/mygres/nodes.h"

// Indexes on columns that are not the key of the rows: PRIMARY KEY on other than
// integers, UNIQUE, and CREATE INDEX.
//
// An entry has 8 bytes that stand for the value, value_key(), and the key of the
// row.  Values that sort differently may have the same 8 bytes, never the other
// way round.  So the index gives all rows that qualify and perhaps some more, and
// whoever uses it looks at the rows themselves.  NULL is not in the index.
//
// The log knows nothing about these indexes.  REDO cannot keep them up to date,
// because the old rows are gone, so they are built again afterwards.
//
// Every function here needs the shared lock.

static struct value one[MAX_COLUMNS], two[MAX_COLUMNS];

static struct bt_key
entry(uint32 table, uint column, struct value *v, uint64 row)
{
  struct bt_key k = { table, column + 1, value_key(v), row };
  return k;
}

// A commit replaces old by new; either may be missing.
void
index_change(struct shm_state *s, struct table_def *t, struct db_row *old,
             struct db_row *new)
{
  int decoded = 0;
  for(uint i = 0; i < t->ncolumns; i++){
    if(t->columns[i].index == INDEX_NONE)
      continue;
    if(!decoded && old)
      row_decode(t, old, one);
    if(!decoded && new)
      row_decode(t, new, two);
    decoded = 1;
    int had = old && !one[i].null, has = new && !two[i].null;
    if(had && has && value_key(&one[i]) == value_key(&two[i]))
      continue;
    if(had){
      struct bt_key k = entry(t->id, i, &one[i], old->key);
      btree_remove(s, &k);
    }
    if(has){
      struct bt_key k = entry(t->id, i, &two[i], new->key);
      btree_put(s, &k, 0);
    }
  }
}

// Is there a committed row, other than those that the backend's transaction has
// changed, or a new row of that transaction, with this value in the column?
// *needs: the transaction that wrote it.
static int
value_exists(struct shm_state *s, uint backend, struct table_def *t, uint column,
             struct value *v, uint64 row, uint64 *needs)
{
  struct staged_tx *mine = &s->staged[backend];
  struct bt_key k = entry(t->id, column, v, 0);
  uint64 key = k.key;
  uint tid;
  for(; btree_next(s, &k, &tid) && k.table == t->id && k.column == column + 1 &&
        k.key == key; k.sub++){
    struct staged_op *op = staged_find(s, backend, t->id, 0, k.sub);
    int at = btree_lookup(s, t->id, k.sub);
    if(k.sub == row || at < 0 || (op && op->type != OP_LOCK))
      continue;
    struct db_row *other = row_at(s, at);
    row_decode(t, other, two);
    if(!two[column].null && value_compare(&two[column], v) == 0){
      *needs = other->xmin;
      return 1;
    }
  }
  for(uint i = 0; i < mine->nops; i++){
    struct staged_op *op = &mine->ops[i];
    if(op->type != OP_PUT || op->column || op->table != t->id || op->key == row)
      continue;
    row_decode(t, staged_row(mine, op), two);
    if(!two[column].null && value_compare(&two[column], v) == 0)
      return 1;
  }
  return 0;
}

static int
duplicate(struct table_def *t, uint column)
{
  return fail("23505", "duplicate key value violates unique constraint \"%s\"",
              t->columns[column].index_name);
}

// Would this new row break a unique index?
int
index_conflict(struct shm_state *s, uint backend, struct table_def *t,
               struct db_row *row, uint64 *needs)
{
  int decoded = 0;
  for(uint i = 0; i < t->ncolumns; i++){
    if(t->columns[i].index != INDEX_UNIQUE)
      continue;
    if(!decoded)
      row_decode(t, row, one);
    decoded = 1;
    if(!one[i].null && value_exists(s, backend, t, i, &one[i], row->key, needs))
      return duplicate(t, i);
  }
  return 0;
}

// Take the lock on a value of a unique index.  With add, also check that it is new.
static int
lock_value(struct database *db, struct transaction *tx, struct table_def *t,
           uint column, struct value *v, int add, uint64 row)
{
  struct shm_state *s = db->shm;
  uint64 hash = value_hash(v), needs = 0;
  int r = 0;
  shared_lock(&s->lock);
  if(staged_find(s, db->self, t->id, column + 1, hash) == 0 &&
     (tx_check(s, tx) < 0 || lock_acquire(db, t->id, column + 1, hash) < 0 ||
      tx_check(s, tx) < 0 || staged_add(db, t->id, column + 1, hash) == 0))
    r = -1;
  if(r == 0 && add && value_exists(s, db->self, t, column, v, row, &needs))
    r = duplicate(t, column);
  if(needs > tx->needs)
    tx->needs = needs;            // that row must be durable before we complain
  shared_unlock(&s->lock);
  return r;
}

// Lock the values that a change brings into unique indexes, so that no other
// transaction can add them too, and those that it takes out: whoever wants one of
// them must wait until it is clear whether it is free.  old or new may be 0.
// Takes the shared lock itself.
int
index_lock(struct database *db, struct transaction *tx, struct table_def *t,
           struct db_row *old, struct db_row *new)
{
  static struct value before[MAX_COLUMNS], after[MAX_COLUMNS];
  int decoded = 0;
  for(uint i = 0; i < t->ncolumns; i++){
    if(t->columns[i].index != INDEX_UNIQUE)
      continue;
    if(!decoded && old)
      row_decode(t, old, before);
    if(!decoded && new)
      row_decode(t, new, after);
    decoded = 1;
    int had = old && !before[i].null, has = new && !after[i].null;
    if(had && has && value_compare(&before[i], &after[i]) == 0)
      continue;
    if((had && lock_value(db, tx, t, i, &before[i], 0, 0) < 0) ||
       (has && lock_value(db, tx, t, i, &after[i], 1, new->key) < 0))
      return -1;
  }
  return 0;
}

void
index_drop(struct shm_state *s, uint32 table, uint column)
{
  struct bt_key k = { table, column + 1, 0, 0 };
  uint tid;
  while(btree_next(s, &k, &tid) && k.table == table && k.column == column + 1)
    btree_remove(s, &k);
}

// Fill a new index.  On an error nothing is left of it.
int
index_build(struct shm_state *s, struct table_def *t, uint column, int unique)
{
  uint64 key = 0;
  uint tid;
  struct db_row *row;
  for(; (row = heap_next(s, t->id, &key, &tid)); key++){
    row_decode(t, row, one);
    if(one[column].null)
      continue;
    struct bt_key k = entry(t->id, column, &one[column], row->key), other = k;
    int r = 0;
    if(s->index.nitems + s->index.nsecondary >= BT_LIMIT)
      r = fail("53100", "there is no space left for indexes");
    for(other.sub = 0; unique && r == 0 && btree_next(s, &other, &tid) &&
        other.table == k.table && other.column == k.column && other.key == k.key;
        other.sub++){
      row_decode(t, row_at(s, btree_lookup(s, t->id, other.sub)), two);
      if(value_compare(&one[column], &two[column]) == 0)
        r = fail("23505", "could not create unique index \"%s\": there are "
                          "duplicate values", t->columns[column].index_name);
    }
    if(r < 0){
      index_drop(s, t->id, column);
      return -1;
    }
    btree_put(s, &k, 0);
    if(key == ~0UL)
      break;
  }
  return 0;
}

// Make all indexes again, from the rows and the catalog in tables[].
void
index_rebuild(struct shm_state *s)
{
  struct bt_key k = { 0, 1, 0, 0 };
  uint tid;
  while(s->index.nsecondary && btree_next(s, &k, &tid))
    if(k.column)
      btree_remove(s, &k);
    else {                        // skip the rows of this table
      k.column = 1;
      k.key = k.sub = 0;
    }
  for(uint i = 0; i < MAX_TABLES; i++)
    for(uint j = 0; s->tables[i].used && j < s->tables[i].ncolumns; j++)
      if(s->tables[i].columns[j].index != INDEX_NONE)
        index_build(s, &s->tables[i], j, 0);
}

// The number of entries that a row has in these indexes, or -1 if one is missing.
int
index_check(struct shm_state *s, struct db_row *row)
{
  struct table_def *t = catalog_by_id(s, row->table);
  int n = 0;
  if(t == 0)
    return -1;
  row_decode(t, row, one);
  for(uint i = 0; i < t->ncolumns; i++){
    if(t->columns[i].index == INDEX_NONE || one[i].null)
      continue;
    struct bt_key k = entry(t->id, i, &one[i], row->key), got = k;
    uint tid;
    if(!btree_next(s, &got, &tid) || memcmp(&got, &k, sizeof(k)) != 0)
      return -1;
    n++;
  }
  return n;
}
