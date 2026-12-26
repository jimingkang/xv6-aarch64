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
