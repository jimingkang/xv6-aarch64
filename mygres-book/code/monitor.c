static void
monitor(struct database *db, int listener, int connection, uint conn)
{
  struct shm_state *s = db->shm;
  int status = 0;
  close(listener);
  int pid = s->shutdown ? -1 : fork();
  if(pid == 0){
    db->self = MAX_WORKERS + conn;
    postgres_main(db, connection);
    close(connection);
    exit(0);
  }
  close(connection);
  if(pid > 0){
    s->conn_pid[conn] = pid;
    waitpid(pid, &status, 0);
  } else
    printf("mygres: cannot fork remote backend\n");
  if(status != 0 && !s->shutdown){
    printf("mygres: remote backend %d died\n", pid);
    kill_process(s->checkpointer_pid);
  }
  s->conn_pid[conn] = 0;
  exit(0);
}
