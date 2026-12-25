#include "user/mygres/mygres.h"

// Rows: reading them through a snapshot, locking and changing them.

void
seal_row(struct db_row *r)
{
  r->checksum = 0;
  r->checksum = hash_bytes(r, sizeof(*r));
}

int
valid_row(struct db_row *r)
{
  uchar *p = (uchar *)r;
  uint i = 0;
  while(i < sizeof(*r) && p[i] == 0)
    i++;
  if(i == sizeof(*r))
    return 1;                     // never used
  uint32 saved = r->checksum;
  r->checksum = 0;
  uint32 got = hash_bytes(r, sizeof(*r));
  r->checksum = saved;
  return (r->state == ROW_USED || r->state == ROW_TOMB) &&
         r->length <= ROW_DATA && saved == got;
}

// The first free slot at or after one, or -1.
int
heap_allocate(struct shm_state *s, uint from)
{
  for(uint i = from; i < MAX_ROWS; i++)
    if(s->rows[i].state != ROW_USED)
      return i;
  return -1;
}

static int
rowset_reserve(struct rowset *set, uint extra)
{
  if(set->size - set->count >= extra)
    return 0;
  uint size = set->count * 2 + extra;
  struct db_row *rows = palloc(size * sizeof(*rows));
  if(rows == 0)
    return -1;
  memmove(rows, set->rows, set->count * sizeof(*rows));
  set->rows = rows;
  set->size = size;
  return 0;
}

static int
in_range(struct key_range *range, struct db_row *row)
{
  return row->table == range->table && row->key >= range->lo &&
         row->key <= range->hi;
}

// Lay an uncommitted change over the rows.
static int
overlay(struct rowset *set, struct staged_op *op)
{
  uint lo = 0, hi = set->count;
  if(op->type == OP_LOCK)
    return 0;
  while(lo < hi){
    uint mid = (lo + hi) / 2;
    if(set->rows[mid].key < op->row.key)
      lo = mid + 1;
    else
      hi = mid;
  }
  int found = lo < set->count && set->rows[lo].key == op->row.key;
  if(op->type == OP_DELETE){
    if(found){
      set->count--;
      memmove(&set->rows[lo], &set->rows[lo + 1],
              (set->count - lo) * sizeof(set->rows[0]));
    }
    return 0;
  }
  if(!found){
    if(rowset_reserve(set, 1) < 0)
      return -1;
    memmove(&set->rows[lo + 1], &set->rows[lo],
            (set->count - lo) * sizeof(set->rows[0]));
    set->count++;
  }
  set->rows[lo] = op->row;
  return 0;
}

// Sort rows [from, count) and merge them into the sorted rows before.  A row that
// was replaced while the scan ran is in both parts, with the same content.
static int
merge_old_versions(struct rowset *set, uint from)
{
  struct db_row *old = &set->rows[from];
  uint n = set->count - from;
  if(n == 0)
    return 0;
  for(uint gap = n / 2; gap; gap /= 2)
    for(uint i = gap; i < n; i++){
      struct db_row row = old[i];
      uint j = i;
      for(; j >= gap && old[j - gap].key > row.key; j -= gap)
        old[j] = old[j - gap];
      old[j] = row;
    }
  struct rowset merged = { 0, 0, 0 };
  if(rowset_reserve(&merged, set->count) < 0)
    return -1;
  for(uint a = 0, b = 0; a < from || b < n; ){
    if(b == n || (a < from && set->rows[a].key <= old[b].key)){
      if(b < n && set->rows[a].key == old[b].key)
        b++;
      merged.rows[merged.count++] = set->rows[a++];
    } else
      merged.rows[merged.count++] = old[b++];
  }
  *set = merged;
  return 0;
}

static void
remember_read(struct transaction *tx, struct key_range *range)
{
  for(uint i = 0; i < tx->nreads; i++)
    if(tx->reads[i].table == range->table && tx->reads[i].lo <= range->lo &&
       tx->reads[i].hi >= range->hi)
      return;
  if(tx->nreads == MAX_TX_READS)
    tx->read_all = 1;
  else
    tx->reads[tx->nreads++] = *range;
}

// Collect the rows of a key range that the current statement may see.
//
//   read uncommitted   the newest rows and the uncommitted changes of everybody;
//                      UPDATE and DELETE need the committed rows, for which they
//                      then wait
//   other levels       the snapshot in tx: of this statement, or of the
//                      transaction
//
// A transaction always sees its own changes on top.  The lock is dropped now and
// then; the snapshot keeps the result consistent.
int
heap_scan(struct database *db, struct transaction *tx, struct key_range *range,
          struct rowset *out)
{
  static struct staged_tx staged;
  enum { BATCH = 128 };
  struct shm_state *s = db->shm;
  uint64 snapshot = tx->snapshot ? tx->snapshot - 1 : ~0UL;
  uint64 key = range->lo;
  int more = range->lo <= range->hi, changed = 0;

  memset(out, 0, sizeof(*out));
  if(tx->isolation == ISO_SERIALIZABLE && more)
    remember_read(tx, range);
  while(more){
    if(rowset_reserve(out, BATCH) < 0)
      return -1;
    shared_lock(&s->lock);
    if(tx_check(s, tx) < 0){
      shared_unlock(&s->lock);
      return -1;
    }
    struct table_def *t = catalog_by_id(s, range->table);
    if(t == 0){
      shared_unlock(&s->lock);
      return fail("42P01", "the table was dropped");
    }
    for(uint i = 0; more && i < BATCH; i++){
      uint32 table = range->table;
      uint slot;
      more = btree_next(s, &table, &key, &slot) && table == range->table &&
             key <= range->hi;
      if(more && s->rows[slot].txid <= snapshot)
        out->rows[out->count++] = s->rows[slot];
      if(key++ == ~0UL)
        more = 0;
    }
    changed = t->last_txid > snapshot;
    if(range->lo == range->hi){
      if(out->count)
        s->index_hits++;
      else
        s->index_misses++;
    }
    shared_unlock(&s->lock);
  }

  if(changed){
    uint current = out->count;
    uint64 n = 0;
    for(more = 1; more; ){
      if(rowset_reserve(out, BATCH) < 0)
        return -1;
      shared_lock(&s->lock);
      if(snapshot < s->undo_lost){
        shared_unlock(&s->lock);
        return fail("72000", "snapshot too old: its row versions are gone");
      }
      if(n < s->undo_tail)
        n = s->undo_tail;
      for(uint i = 0; i < BATCH && n < s->undo_head; i++, n++){
        struct db_row *row = undo_visible(s, n, snapshot);
        if(row && in_range(range, row))
          out->rows[out->count++] = *row;
      }
      more = n < s->undo_head;
      shared_unlock(&s->lock);
    }
    if(merge_old_versions(out, current) < 0)
      return -1;
  }

  for(uint b = 0; b < MAX_BACKENDS; b++){
    if(b != db->self &&
       (tx->isolation != ISO_READ_UNCOMMITTED || tx->changing))
      continue;
    shared_lock(&s->lock);
    staged.nops = s->staged[b].nops;
    memmove(staged.ops, s->staged[b].ops, staged.nops * sizeof(staged.ops[0]));
    shared_unlock(&s->lock);
    for(uint i = 0; i < staged.nops; i++)
      if(in_range(range, &staged.ops[i].row) &&
         overlay(out, &staged.ops[i]) < 0)
        return -1;
  }
  return 0;
}

// Lock a key and fetch the newest version of its row, waiting for other
// transactions that changed it.  Returns 1 if there is a row, 0 if not.  With a
// transaction snapshot, a row changed since then is a conflict: the first
// transaction to commit wins.
int
heap_lock(struct database *db, struct transaction *tx, uint32 table, uint64 key,
          struct db_row *row)
{
  struct shm_state *s = db->shm;
  struct staged_tx *mine = &s->staged[db->self];
  struct key_range range = { table, key, key };
  int exists = 0;

  if(tx->read_only)
    return fail("25006", "cannot change rows in a read-only transaction");
  shared_lock(&s->lock);
  struct staged_op *op = staged_find(s, db->self, table, key);
  if(op == 0){
    if(tx_check(s, tx) < 0 || lock_acquire(db, table, key) < 0 ||
       tx_check(s, tx) < 0)
      goto failed;
    if(tx_uses_snapshot(tx) && tx->snapshot &&
       range_changed(s, &range, tx->snapshot - 1)){
      fail("40001", "could not serialize access due to concurrent update; "
                    "retry the transaction");
      goto failed;
    }
    if(mine->nops == MAX_TX_OPS){
      fail("54000", "a transaction can change or lock at most %d rows",
           MAX_TX_OPS);
      goto failed;
    }
    op = &mine->ops[mine->nops++];
    memset(op, 0, sizeof(*op));
    op->row.table = table;
    op->row.key = key;
  }
  if(op->type == OP_LOCK){
    int slot = btree_lookup(s, table, key);
    // Our result depends on this commit, even if it is not durable yet.
    uint64 needs = s->last_delete_txid;
    if(slot >= 0){
      *row = s->rows[slot];
      needs = row->txid;
      exists = 1;
    }
    if(needs > tx->needs)
      tx->needs = needs;
  } else if(op->type == OP_PUT){
    *row = op->row;
    exists = 1;
  }
  shared_unlock(&s->lock);
  return exists;
failed:
  shared_unlock(&s->lock);
  return -1;
}

// Replace or delete a row that heap_lock() has locked.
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

uint64
heap_new_rowid(struct database *db, uint32 table)
{
  struct shm_state *s = db->shm;
  shared_lock(&s->lock);
  struct table_def *t = catalog_by_id(s, table);
  uint64 id = t ? t->next_rowid++ : 0;
  shared_unlock(&s->lock);
  return id;
}
