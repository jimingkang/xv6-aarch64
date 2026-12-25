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
