void
lock_release_all(struct database *db)
{
  struct shm_state *s = db->shm;
  if(s->staged[db->self].nops == 0)
    return;
  s->staged[db->self].nops = 0;
  s->staged[db->self].used = 0;
  wake_lock_waiters(db);
}
