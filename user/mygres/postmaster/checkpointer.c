#include "user/mygres/mygres.h"

// The only process that writes main.db and the index files while the server
// runs.  It also reloads the shared area after a failed log write.
void
checkpointer_loop(struct database *db)
{
  struct shm_state *s = db->shm;
  db->self = MAX_BACKENDS;        // no entry in waiters[]
  trace_start(db, "checkpointer", -1);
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
    trace_flush();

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

// Have the checkpointer do something, and wait for the result.
int
ask_checkpointer(struct database *db, uint32 kind)
{
  struct shm_state *s = db->shm;
  struct waiter *w = &s->waiters[db->self];
  shared_lock(&s->lock);
  w->kind = kind;
  w->state = WAIT_PENDING;
  sync_signal(s->ckpt_sem, 1);
  while(w->state == WAIT_PENDING){
    shared_unlock(&s->lock);
    int r = sync_wait(w->sem);
    shared_lock(&s->lock);
    if(r < 0)
      w->state = WAIT_FAILED;
  }
  int ok = w->state == WAIT_DONE;
  w->state = WAIT_IDLE;
  shared_unlock(&s->lock);
  return ok ? 0 : -1;
}

// Ask for a checkpoint now and then even if there is little to write, so that a
// restart never has much log to replay.
void
timer_loop(struct database *db)
{
  struct shm_state *s = db->shm;
  for(;;){
    sleep(CHECKPOINT_TIMEOUT);
    shared_lock(&s->lock);
    int work = s->ready && s->next_lsn != s->checkpoint_lsn;
    if(work)
      s->ckpt_requested = 1;
    shared_unlock(&s->lock);
    if(work)
      sync_signal(s->ckpt_sem, 1);
  }
}
