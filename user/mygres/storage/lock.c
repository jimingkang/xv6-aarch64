#include "user/mygres/mygres.h"

// Row locks.  A transaction that changes a row, or reads it FOR UPDATE, holds
// the lock on its key until it ends.  The entry in staged[] is the lock.  Readers
// never wait for it.

// A backend's entry for a key, or 0.  Lock held.
struct staged_op *
staged_find(struct shm_state *s, uint backend, uint32 table, uint64 key)
{
  struct staged_tx *t = &s->staged[backend];
  for(uint i = 0; i < t->nops; i++)
    if(t->ops[i].row.key == key && t->ops[i].row.table == table)
      return &t->ops[i];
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
  while(w->state == WAIT_PENDING){
    shared_unlock(&s->lock);
    int r = sync_wait(w->sem);
    shared_lock(&s->lock);
    if(r < 0)
      w->state = WAIT_FAILED;
  }
  int ok = w->state == WAIT_DONE;
  w->state = WAIT_IDLE;
  w->lock_owner = 0;
  return ok ? 0 : fail("57P01", "waiting for a row lock was interrupted");
}

// Wait until no other backend has the lock.  Called and returns with the shared
// lock held, so the caller can take the row lock at once.
int
lock_acquire(struct database *db, uint32 table, uint64 key)
{
  struct shm_state *s = db->shm;
  for(uint i = 0; i < MAX_BACKENDS; )
    if(i != db->self && staged_find(s, i, table, key)){
      if(lock_wait(db, i) < 0)
        return -1;
      i = 0;                      // look at everybody again
    } else
      i++;
  return 0;
}

// Drop this backend's locks and uncommitted changes.  Lock held.
void
lock_release_all(struct database *db)
{
  struct shm_state *s = db->shm;
  if(s->staged[db->self].nops == 0)
    return;
  s->staged[db->self].nops = 0;
  for(uint i = 0; i < MAX_BACKENDS; i++){
    struct waiter *w = &s->waiters[i];
    if(w->state == WAIT_PENDING && w->kind == WAIT_LOCK &&
       w->lock_owner == db->self + 1){
      w->state = WAIT_DONE;
      // No longer waiting for us, even before it runs again.
      w->lock_owner = 0;
      sync_signal(w->sem, 1);
    }
  }
}
