void
lock_release_all(struct database *db)
{
  struct shm_state *s = db->shm;
  if(s->staged[db->self].nops == 0)
    return;
  s->staged[db->self].nops = 0;
  s->staged[db->self].used = 0;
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
