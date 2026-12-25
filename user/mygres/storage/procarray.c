#include "user/mygres/mygres.h"

// Snapshots and old row versions (MVCC).
//
// Commits are applied one after the other under the shared lock, so a snapshot
// is just a transaction number: it contains that transaction and all before it.
// The heap holds only the newest version of a row.  A commit that replaces or
// deletes a row moves the old version into undo[], a ring in shared memory.
// PostgreSQL keeps old versions in the table until VACUUM, Oracle in undo
// segments; this is the latter.  It need not survive a crash, because no
// snapshot does.
//
// Snapshots end at durable_txid, not db_txid.  So nobody sees a commit that a
// crash could still take back, and readers never wait for the log.

int
snapshot_take(struct database *db, struct transaction *tx)
{
  struct shm_state *s = db->shm;
  shared_lock(&s->lock);
  int r = tx_check(s, tx);
  if(r == 0){
    tx->snapshot = s->durable_txid + 1;
    s->snapshots[db->self] = tx->snapshot;
  }
  shared_unlock(&s->lock);
  return r;
}

void
snapshot_release(struct database *db, struct transaction *tx)
{
  if(tx->snapshot == 0)
    return;
  shared_lock(&db->shm->lock);
  db->shm->snapshots[db->self] = 0;
  shared_unlock(&db->shm->lock);
  tx->snapshot = 0;
}

// Keep a row that transaction xmax is about to replace.  Lock held.
void
undo_push(struct shm_state *s, struct db_row *row, uint64 xmax)
{
  uint64 oldest = s->durable_txid;
  for(uint i = 0; i < MAX_BACKENDS; i++)
    if(s->snapshots[i] && s->snapshots[i] - 1 < oldest)
      oldest = s->snapshots[i] - 1;
  // Versions that ended before the oldest snapshot are of no use to anybody.
  while(s->undo_tail < s->undo_head &&
        s->undo[s->undo_tail % UNDO_ROWS].xmax <= oldest)
    s->undo_tail++;
  if(s->undo_head - s->undo_tail == UNDO_ROWS){
    s->undo_lost = s->undo[s->undo_tail % UNDO_ROWS].xmax;
    s->undo_tail++;
  }
  struct undo_row *u = &s->undo[s->undo_head++ % UNDO_ROWS];
  u->row = *row;
  u->xmax = xmax;
}

// The version in undo entry n if a snapshot sees it, or 0.  Lock held.
struct db_row *
undo_visible(struct shm_state *s, uint64 n, uint64 snapshot)
{
  struct undo_row *u = &s->undo[n % UNDO_ROWS];
  return u->row.txid <= snapshot && snapshot < u->xmax ? &u->row : 0;
}

// Has any row of the range been added, changed or removed since the snapshot?
// Lock held.
int
range_changed(struct shm_state *s, struct key_range *range, uint64 snapshot)
{
  struct table_def *t = catalog_by_id(s, range->table);
  if(t == 0)
    return 1;
  if(t->last_txid <= snapshot)
    return 0;
  if(snapshot < s->undo_lost)
    return 1;
  uint32 table = range->table;
  uint64 key = range->lo;
  uint slot;
  while(btree_next(s, &table, &key, &slot) && table == range->table &&
        key <= range->hi){
    if(s->rows[slot].txid > snapshot)
      return 1;
    if(key++ == ~0UL)
      break;
  }
  for(uint64 n = s->undo_tail; n < s->undo_head; n++){
    struct db_row *row = undo_visible(s, n, snapshot);
    if(row && row->table == range->table && row->key >= range->lo &&
       row->key <= range->hi)
      return 1;
  }
  return 0;
}
