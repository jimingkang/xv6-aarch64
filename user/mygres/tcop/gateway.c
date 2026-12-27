#include "user/mygres/libpq/libpq.h"

// Every node of a cluster takes every statement.
//
// Only the primary can change something.  So that a client need not know which
// node that is, a backend on a standby is a gateway: what only reads runs on
// this node, and everything else goes to the primary over a connection of its
// own, where a backend runs it as if the client had connected there (see
// sql_session() in replication/cluster.c and postgres_forwarded()).  The answers
// come back in PostgreSQL's protocol and are passed on to the client as they
// are.  postgres.c decides what goes where; this file is the connection.
//
// The primary may be gone without closing anything, so nothing here waits for
// it longer than the link between the two nodes is alive.

#define GW_WAIT_US (3UL * RAFT_ELECTION_US)   /* for a primary to show up */

static struct {
  struct database *db;
  int fd;                         // -1: none
  uint peer;
  uint count;                     // connections made so far
  uchar *out, *in;
  uint out_size, out_used, in_size;
} remote = { .fd = -1 };

static int
remote_room(uchar **buffer, uint *size, uint used, uint need)
{
  if(need <= *size)
    return 0;
  uint bigger = *size ? *size : 4096;
  while(bigger < need)
    bigger *= 2;
  uchar *new = malloc(bigger);
  if(new == 0)
    return -1;
  if(*buffer){
    memmove(new, *buffer, used);
    free(*buffer);
  }
  *buffer = new;
  *size = bigger;
  return 0;
}

void
gw_close(void)
{
  if(remote.fd >= 0)
    close(remote.fd);
  remote.fd = -1;
  remote.out_used = 0;
}

// A different number for every connection: what the primary's session knew is
// gone with the connection.
uint
gw_connection(void)
{
  return remote.fd < 0 ? 0 : remote.count;
}

// Queue a message for the primary.
void
gw_put(char type, void *body, uint n)
{
  uint length = n + 4;
  if(remote.fd < 0 ||
     remote_room(&remote.out, &remote.out_size, remote.out_used,
                 remote.out_used + 5 + n) < 0){
    gw_close();
    return;
  }
  uchar *p = remote.out + remote.out_used;
  p[0] = type;
  for(uint i = 0; i < 4; i++)
    p[1 + i] = length >> (24 - 8 * i);
  memmove(p + 5, body, n);
  remote.out_used += 5 + n;
}

// Send what is queued.  -1: the connection is gone, and the primary has not
// seen the end of it.
int
gw_send(void)
{
  if(remote.fd < 0)
    return -1;
  for(uint done = 0; done < remote.out_used; ){
    int n = write(remote.fd, remote.out + done, remote.out_used - done);
    if(n <= 0){
      gw_close();
      return -1;
    }
    done += n;
  }
  remote.out_used = 0;
  return 0;
}

static int
remote_read(void *buffer, uint n)
{
  for(uint done = 0; done < n; ){
    while(socket_wait(remote.fd, 500) == 0)
      if(!cluster_link_ok(remote.db->shm, remote.peer))
        return -1;
    int r = read(remote.fd, (uchar *)buffer + done, n - done);
    if(r <= 0)
      return -1;
    done += r;
  }
  return 0;
}

// The next message of the primary.  -1: the connection is gone.
int
gw_get(char *type, uchar **body, uint *length)
{
  uchar header[5];
  if(remote.fd < 0 || remote_read(header, 5) < 0){
    gw_close();
    return -1;
  }
  uint n = pq_get32(header + 1);
  if(n < 4 || n > PQ_MAX_MESSAGE ||
     remote_room(&remote.in, &remote.in_size, 0, n) < 0 ||
     remote_read(remote.in, n - 4) < 0){
    gw_close();
    return -1;
  }
  remote.in[n - 4] = 0;
  *type = header[0];
  *body = remote.in;
  *length = n - 4;
  return 0;
}

// What an ErrorResponse says.
void
gw_error(uchar *body, uint n, struct error *e)
{
  uchar *p = body, *end = body + n;
  memset(e, 0, sizeof(*e));
  strcpy(e->code, "XX000");
  while(p < end && *p){
    char field = *p++;
    char *text = pq_get_string(&p, end);
    if(text == 0)
      break;
    if(field == 'C' && strlen(text) < sizeof(e->code))
      strcpy(e->code, text);
    if(field == 'M'){
      uint length = strlen(text);
      if(length >= sizeof(e->message))
        length = sizeof(e->message) - 1;
      memmove(e->message, text, length);
      e->message[length] = 0;
    }
  }
}

// Make sure that there is a connection to the primary, and wait a while for a
// primary if the cluster is choosing one.  Only between transactions.
//   0   connected
//   1   this node is the primary now: the statement runs here
//  -1   there is none; fail() has said so
int
gw_open(struct database *db)
{
  struct shm_state *s = db->shm;
  uint64 start = clock_us();
  struct error e;
  remote.db = db;
  for(;;){
    int primary = cluster_primary(s);
    if(primary == (int)s->cluster.file.self){
      gw_close();
      return 1;
    }
    // Nothing is due from the primary, so something to read is its goodbye.
    if(remote.fd >= 0 && (int)remote.peer == primary &&
       socket_wait(remote.fd, 0) == 0)
      return 0;
    gw_close();
    if(primary >= 0 && cluster_link_ok(s, primary) &&
       (remote.fd = cluster_sql_dial(db, primary)) >= 0){
      char type = 0;
      uchar *body;
      uint n;
      remote.peer = primary;
      remote.count++;
      while(gw_get(&type, &body, &n) == 0 && type == 'l')
        ;                         // see send_ready()
      if(remote.fd >= 0 && type == 'Z')
        return 0;
      if(remote.fd >= 0 && type == 'E'){      // it has no room
        gw_error(body, n, &e);
        gw_close();
        return fail(e.code, "%s", e.message);
      }
      gw_close();
    }
    if(clock_us() - start >= GW_WAIT_US)
      break;
    usleep(RAFT_ELECTION_US / 20);
  }
  return fail("25006", "the cluster has no primary at the moment");
}
