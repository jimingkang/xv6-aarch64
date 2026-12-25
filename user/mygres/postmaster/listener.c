#include "user/mygres/mygres.h"

// Accept SQL connections and fork a backend for each.

// One monitor per connection.  The postmaster cannot wait for a process that
// is not its child, so the monitor reports a backend that did not exit cleanly
// by taking the checkpointer down, which restarts the whole server.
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

void
listener_loop(struct database *db)
{
  struct shm_state *s = db->shm;
  int listener = socket_listen(5432, 8);
  if(listener < 0){
    printf("mygres: cannot listen on PostgreSQL port 5432\n");
    exit(1);
  }
  printf("mygres: listener pid=%d port=5432\n", getpid());
  for(;;){
    int connection = socket_accept(listener);
    if(connection < 0)
      break;
    while(waitpid(-1, 0, 1) > 0)
      ;
    uint conn = 0;
    while(conn < MAX_CONNS && s->conn_pid[conn])
      conn++;
    if(conn == MAX_CONNS)
      printf("mygres: too many connections\n");
    else {
      s->conn_pid[conn] = 1;
      int pid = fork();
      if(pid == 0)
        monitor(db, listener, connection, conn);
      if(pid < 0){
        s->conn_pid[conn] = 0;
        printf("mygres: cannot fork connection monitor\n");
      }
    }
    close(connection);
  }
  close(listener);
  exit(1);
}
