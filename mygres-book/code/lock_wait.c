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
