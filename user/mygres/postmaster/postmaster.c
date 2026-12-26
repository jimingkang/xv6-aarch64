#include "user/mygres/mygres.h"

// Start the server processes and look after them.
//
// A process that dies may have left the shared area half modified.  So, like
// PostgreSQL, the postmaster then stops all others, builds a new area from the
// files and starts again.  Committed transactions are in the log; clients lose
// their connection.

void
kill_process(int pid)
{
  if(pid > 1 && pid != getpid())
    kill(pid);
}

// Stop every server process and release the kernel objects.  Runs in the
// postmaster, or in the reaper once the postmaster is dead.  It must not take
// the shared lock: a process may have died holding it.  Dirty pages are simply
// dropped, because the log has everything that was committed.
static void
stop_server(struct database *db, struct ipc_state *ipc)
{
  struct shm_state *s = db->shm;
  s->shutdown = 1;
  s->ready = 0;
  atomic_publish(&ipc->ready, 0);
  for(uint i = 0; i < MAX_WORKERS; i++)
    kill_process(s->worker_pid[i]);
  kill_process(s->checkpointer_pid);
  kill_process(s->timer_pid);
  kill_process(s->listener_pid);
  kill_process(s->reaper_pid);
  kill_process(s->cluster_pid);
  cluster_stop(s);
  // Connection backends are children of their monitors, which clear the entry
  // once the process is really gone and can no longer touch the files.
  for(int tries = 0, left = 1; left && tries < 200; tries++){
    left = 0;
    for(uint i = 0; i < MAX_CONNS; i++)
      if(s->conn_pid[i]){
        left = 1;
        kill_process(s->conn_pid[i]);
      }
    if(left)
      usleep(5000);
  }
  while(wait(0) >= 0)
    ;
  for(uint i = 0; i < MAX_BACKENDS; i++)
    destroy_semaphore(s->waiters[i].sem);
  destroy_semaphore(s->ckpt_sem);
  ipc_destroy(ipc);
}

// Nothing tells a child that its parent died, but the kernel closes the
// parent's end of this pipe.  Without the reaper, orphans would keep port 5432
// and could write the files behind the next server's back.
static void
reaper_loop(struct database *db, struct ipc_state *ipc, int death_fd)
{
  char byte;
  while(read(death_fd, &byte, 1) > 0)
    ;
  printf("mygres: postmaster died; stopping server processes\n");
  stop_server(db, ipc);
  exit(0);
}

static void
start_child(struct database *db, struct ipc_state *ipc, uint i, int death[2])
{
  close(death[1]);
  if(i == ipc->nworkers)
    reaper_loop(db, ipc, death[0]);
  close(death[0]);
  if(i < ipc->nworkers){
    db->self = i;
    ipc_worker_loop(db, ipc, i);
  }
  if(i == ipc->nworkers + 1)
    checkpointer_loop(db);
  if(i == ipc->nworkers + 2)
    timer_loop(db);
  if(i == ipc->nworkers + 4)
    cluster_main(db);
  listener_loop(db);
  exit(1);
}

// Run until a process dies.  -1: the server could not even start.
static int
run_server(uint workers)
{
  struct database db;
  struct ipc_state *ipc;
  int death[2];

  if(start_database(&db, 1) < 0)
    return -1;
  if(pipe(death) < 0){
    destroy_shared_memory(&db);
    return -1;
  }
  if((ipc = ipc_create(workers)) == 0){
    close(death[0]);
    close(death[1]);
    destroy_shared_memory(&db);
    return -1;
  }
  struct shm_state *s = db.shm;
  int *pids[] = { &s->reaper_pid, &s->checkpointer_pid, &s->timer_pid,
                  &s->listener_pid, &s->cluster_pid };
  int ok = create_semaphores(s) == 0 && cluster_semaphores(s) == 0 &&
           getrandom(s->login_secret, sizeof(s->login_secret)) ==
             sizeof(s->login_secret);
  for(uint i = 0; ok && i < workers + 4 + s->cluster.enabled; i++){
    int pid = fork();
    if(pid == 0)
      start_child(&db, ipc, i, death);
    if(pid < 0)
      ok = 0;
    else
      *(i < workers ? &s->worker_pid[i] : pids[i - workers]) = pid;
  }
  if(ok){
    ipc->checkpointer_pid = s->checkpointer_pid;
    atomic_publish(&ipc->ready, 1);
    printf("mygres: postmaster pid=%d anonymous-shared=%l bytes workers=%d\n",
           getpid(), db.shm_bytes, workers);
    printf("mygres: local clients use %s, SQL clients TCP port 5432\n", IPC_PATH);
    int pid = wait(0);
    printf("mygres: server process %d died; restarting\n", pid);
  } else
    printf("mygres: cannot start server processes\n");
  stop_server(&db, ipc);
  close(death[0]);
  close(death[1]);
  destroy_shared_memory(&db);
  return ok ? 0 : -1;
}

int
run_postmaster(uint workers)
{
  if(workers == 0 || workers > MAX_WORKERS){
    printf("mygres: workers must be between 1 and %d\n", MAX_WORKERS);
    return -1;
  }
  // Give up if restarting does not help, for example without a free port.
  for(uint quick = 0; quick < 5; ){
    uint64 start = clock_us();
    if(run_server(workers) < 0)
      return -1;
    quick = clock_us() - start < 5000000 ? quick + 1 : 0;
    usleep(200000);
  }
  printf("mygres: giving up after 5 quick failures\n");
  return -1;
}
