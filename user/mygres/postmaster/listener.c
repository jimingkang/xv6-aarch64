#include "user/mygres/mygres.h"

// Accept SQL connections and fork a backend for each.

// An entry of conn_pid[] for a new backend, or -1.  The listener is not the only
// one who asks: see acceptor() in replication/cluster.c.
int
connection_claim(struct shm_state *s)
{
  for(uint i = 0; i < MAX_CONNS; i++)
    if(atomic_claim((volatile uint32 *)&s->conn_pid[i], 0, 1))
      return i;
  return -1;
}

// One monitor per connection.  The postmaster cannot wait for a process that
// is not its child, so the monitor reports a backend that did not exit cleanly
// by taking the checkpointer down, which restarts the whole server.  peer: the
// node whose backend is at the other end, or -1 for a client.
void
connection_monitor(struct database *db, int connection, uint conn, int peer)
{
  struct shm_state *s = db->shm;
  int status = 0;
  int pid = s->shutdown ? -1 : fork();
  if(pid == 0){
    db->self = MAX_WORKERS + conn;
    if(peer < 0)
      postgres_main(db, connection);
    else
      postgres_forwarded(db, connection, peer);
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
    int conn = connection_claim(s);
    if(conn < 0)
      printf("mygres: too many connections\n");
    else {
      int pid = fork();
      if(pid == 0){
        close(listener);
        connection_monitor(db, connection, conn, -1);
      }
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
