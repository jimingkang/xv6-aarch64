#include "user/mygres/mygres.h"

// Row locks.  A transaction that changes a row, or reads it FOR UPDATE, holds
// the lock on its key until it ends.  The entry in staged[] is the lock.  Readers
// never wait for it.

// A backend's entry for a key, or 0.  Lock held.
struct staged_op *
staged_find(struct shm_state *s, uint backend, uint32 table, uint32 column,
            uint64 key)
{
  struct staged_tx *t = &s->staged[backend];
  for(uint i = 0; i < t->nops; i++)
    if(t->ops[i].key == key && t->ops[i].table == table &&
       t->ops[i].column == column)
      return &t->ops[i];
  return 0;
}

// Add an entry, which takes the lock.  0 after fail().  Lock held.
struct staged_op *
staged_add(struct database *db, uint32 table, uint32 column, uint64 key)
{
  struct staged_tx *t = &db->shm->staged[db->self];
  uint rows = 0;
  for(uint i = 0; i < t->nops; i++)
    rows += t->ops[i].column == 0;
  if((column == 0 && rows == MAX_TX_OPS) || t->nops == MAX_STAGED){
    fail("54000", "a transaction can change or lock at most %d rows", MAX_TX_OPS);
    return 0;
  }
  struct staged_op *op = &t->ops[t->nops++];
  memset(op, 0, sizeof(*op));
  op->table = table;
  op->column = column;
  op->key = key;
  return op;
}

struct db_row *
staged_row(struct staged_tx *t, struct staged_op *op)
{
  return (struct db_row *)&t->data[op->offset];
}

// Keep the new row of an entry.  Lock held.
int
staged_store(struct staged_tx *t, struct staged_op *op, struct db_row *row)
{
  static uchar live[STAGED_BYTES] __attribute__((aligned(16)));
  uint size = ROUND16(ROW_SIZE(row));
  if(size > op->room){
    op->room = 0;                 // its old version is not needed any more
    if(t->used + size > STAGED_BYTES){
      uint used = 0;
      for(uint i = 0; i < t->nops; i++){
        struct staged_op *o = &t->ops[i];
        memmove(live + used, t->data + o->offset, o->room);
        o->offset = used;
        used += o->room;
      }
      memmove(t->data, live, used);
      t->used = used;
      if(used + size > STAGED_BYTES)
        return fail("54000", "the new rows of a transaction can have at most "
                             "%d bytes together", STAGED_BYTES);
    }
    op->offset = t->used;
    op->room = size;
    t->used += size;
  }
  memmove(staged_row(t, op), row, ROW_SIZE(row));
  staged_row(t, op)->xmin = 0;    // it gets its number when it is committed
  return 0;
}

// Sleep until the owner's transaction ends.  Lock held, but not while asleep.
// If the owner waits for us, directly or through others, fail instead.
static int
lock_wait(struct database *db, uint owner)
{
  struct shm_state *s = db->shm;
  struct waiter *w = &s->waiters[db->self];
  for(uint i = owner; s->waiters[i].lock_owner; ){
    i = s->waiters[i].lock_owner - 1;
    if(i == db->self)
      return fail("40P01", "deadlock detected");
  }
  w->kind = WAIT_LOCK;
  w->state = WAIT_PENDING;
  w->lock_owner = owner + 1;
  TRACE(2, "row is locked by staged[%d]: sleep on waiters[%d].sem", owner, db->self);
  while(w->state == WAIT_PENDING){
    shared_unlock(&s->lock);
    trace_flush();
    int r = sync_wait(w->sem);
    shared_lock(&s->lock);
    if(r < 0)
      w->state = WAIT_FAILED;
  }
  int ok = w->state == WAIT_DONE;
  w->state = WAIT_IDLE;
  w->lock_owner = 0;
  TRACE(2, "woken: %s", ok ? "the other transaction has ended" : "interrupted");
  return ok ? 0 : fail("57P01", "waiting for a row lock was interrupted");
}

// Wait until no other backend has the lock.  Called and returns with the shared
// lock held, so the caller can take the row lock at once.
int
lock_acquire(struct database *db, uint32 table, uint32 column, uint64 key)
{
  struct shm_state *s = db->shm;
  for(uint i = 0; i < MAX_BACKENDS; )
    if(i != db->self && staged_find(s, i, table, column, key)){
      if(lock_wait(db, i) < 0)
        return -1;
      i = 0;                      // look at everybody again
    } else
      i++;
  return 0;
}

// Wake everybody who waits for a row lock of this backend.  They look again, and
// go back to sleep if it still has the one they want.  Lock held.
static void
wake_lock_waiters(struct database *db)
{
  struct shm_state *s = db->shm;
  for(uint i = 0; i < MAX_BACKENDS; i++){
    struct waiter *w = &s->waiters[i];
    if(w->state == WAIT_PENDING && w->kind == WAIT_LOCK &&
       w->lock_owner == db->self + 1){
      w->state = WAIT_DONE;
      // No longer waiting for us, even before it runs again.
      w->lock_owner = 0;
      TRACE(2, "wake backend %d, which waited for one of them", i);
      sync_signal(w->sem, 1);
    }
  }
}

// Drop this backend's locks and uncommitted changes.  Lock held.
void
lock_release_all(struct database *db)
{
  struct shm_state *s = db->shm;
  if(s->staged[db->self].nops == 0)
    return;
  TRACE(2, "staged[%d] emptied: %d entries, which were the row locks", db->self,
        s->staged[db->self].nops);
  s->staged[db->self].nops = 0;
  s->staged[db->self].used = 0;
  wake_lock_waiters(db);
}

// Put back what this backend's entry in staged[] was at a savepoint.  The
// changes made since then go, and the locks taken since then with them.  Lock
// held.
void
staged_restore(struct database *db, struct staged_op *ops, uint nops,
               uchar *data, uint used)
{
  struct staged_tx *t = &db->shm->staged[db->self];
  int had = t->nops != 0;
  TRACE(2, "staged[%d] back from %d to %d entries", db->self, t->nops, nops);
  memmove(t->ops, ops, nops * sizeof(ops[0]));
  memmove(t->data, data, used);
  t->nops = nops;
  t->used = used;
  if(had)
    wake_lock_waiters(db);
}
