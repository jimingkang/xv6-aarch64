#include "user/mygres/mygres.h"

// Snapshots and old row versions (MVCC).
//
// Commits are applied one after the other under the shared lock, so a snapshot
// is just a transaction number: it contains that transaction and all before it.
// The heap holds only the newest version of a row.  A commit that replaces or
// deletes a row copies the old version into undo[], a ring in shared memory.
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

static struct undo_row *
undo_at(struct shm_state *s, uint64 n)
{
  return (struct undo_row *)&s->undo[n % UNDO_BYTES];
}

// The position after entry n.  Lock held.
uint64
undo_next(struct shm_state *s, uint64 n)
{
  return n + undo_at(s, n)->size;
}

// Take the oldest entry out.
static void
undo_drop(struct shm_state *s)
{
  struct undo_row *u = undo_at(s, s->undo_tail);
  if(u->xmax > s->undo_lost)
    s->undo_lost = u->xmax;
  s->undo_tail += u->size;
}

// Make an entry of size bytes at the head.
static struct undo_row *
undo_add(struct shm_state *s, uint size)
{
  while(s->undo_head + size - s->undo_tail > UNDO_BYTES)
    undo_drop(s);
  struct undo_row *u = undo_at(s, s->undo_head);
  u->xmax = 0;                    // not a version
  u->size = size;
  s->undo_head += size;
  return u;
}

// Keep a row that transaction xmax is about to replace.  Lock held.
void
undo_push(struct shm_state *s, struct db_row *row, uint64 xmax)
{
  uint64 oldest = s->durable_txid, lost = s->undo_lost;
  for(uint i = 0; i < MAX_BACKENDS; i++)
    if(s->snapshots[i] && s->snapshots[i] - 1 < oldest)
      oldest = s->snapshots[i] - 1;
  // Versions that ended before the oldest snapshot are of no use to anybody.
  while(s->undo_tail < s->undo_head && undo_at(s, s->undo_tail)->xmax <= oldest)
    undo_drop(s);
  s->undo_lost = lost;
  // An entry does not go around the end; the rest of the ring stays unused.
  uint size = ROUND16(16 + ROW_SIZE(row));
  uint rest = UNDO_BYTES - s->undo_head % UNDO_BYTES;
  if(rest < size)
    undo_add(s, rest);
  struct undo_row *u = undo_add(s, size);
  memmove(&u->row, row, ROW_SIZE(row));
  u->xmax = xmax;
}

// The version in undo entry n if a snapshot sees it, or 0.  Lock held.
struct db_row *
undo_visible(struct shm_state *s, uint64 n, uint64 snapshot)
{
  struct undo_row *u = undo_at(s, n);
  return snapshot < u->xmax && u->row.xmin <= snapshot ? &u->row : 0;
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
  uint64 key = range->lo;
  uint tid;
  struct db_row *row;
  while((row = heap_next(s, range->table, &key, &tid)) && key <= range->hi){
    if(row->xmin > snapshot)
      return 1;
    if(key++ == ~0UL)
      break;
  }
  for(uint64 n = s->undo_tail; n < s->undo_head; n = undo_next(s, n)){
    row = undo_visible(s, n, snapshot);
    if(row && row->table == range->table && row->key >= range->lo &&
       row->key <= range->hi)
      return 1;
  }
  return 0;
}
