void
checkpointer_loop(struct database *db)
{
  struct shm_state *s = db->shm;
  db->self = MAX_BACKENDS;        // no entry in waiters[]
  for(;;){
    uint kind[MAX_BACKENDS], any[WAIT_RECOVER + 1];
    int result[WAIT_RECOVER + 1];
    memset(any, 0, sizeof(any));
    shared_lock(&s->lock);
    for(uint i = 0; i < MAX_BACKENDS; i++){
      struct waiter *w = &s->waiters[i];
      kind[i] = w->state == WAIT_PENDING && w->kind >= WAIT_CHECKPOINT ? w->kind : 0;
      any[kind[i]] = 1;
    }
    int work = any[WAIT_CHECKPOINT] || any[WAIT_CHECK] || any[WAIT_RECOVER];
    if(s->wal_failed == WAL_RETRY)
      any[WAIT_RECOVER] = work = 1;
    if(s->ckpt_requested)
      any[WAIT_CHECKPOINT] = work = 1;
    shared_unlock(&s->lock);
    if(!work){
      if(sync_wait(s->ckpt_sem) < 0)
        exit(1);
      continue;
    }

    if(any[WAIT_RECOVER])
      result[WAIT_RECOVER] = run_recovery(db);
    if(any[WAIT_CHECKPOINT]){
      result[WAIT_CHECKPOINT] = run_checkpoint(db);
      if(result[WAIT_CHECKPOINT] < 0)
        printf("mygres: checkpoint failed; keeping WAL\n");
    }
    if(any[WAIT_CHECK])
      result[WAIT_CHECK] = check_database(db);

    shared_lock(&s->lock);
    // Cleared even on failure: the next commit asks again.
    if(any[WAIT_CHECKPOINT])
      s->ckpt_requested = 0;
    for(uint i = 0; i < MAX_BACKENDS; i++)
      if(kind[i]){
        s->waiters[i].state = result[kind[i]] == 0 ? WAIT_DONE : WAIT_FAILED;
        sync_signal(s->waiters[i].sem, 1);
      }
    shared_unlock(&s->lock);
  }
}
