// pollweb: the same small HTTP/1.1 server as epollweb, built on poll().
//
//   pollweb [PORT]         default 8080
//
// One process, non-blocking sockets.  The only place it blocks is
// poll(pfds, n, -1).  Where epollweb registers a descriptor once, this
// server hands the kernel its whole list on every call: it rebuilds pfds[]
// from conns[], and after poll() returns it walks all of pfds[] to find the
// ones that have something.  Compare with user/epollweb.c.
//
//   GET /        small HTML page
//   GET /stats   counters (current/peak connections, requests, poll calls,
//                largest number of ready descriptors one poll returned)
//   GET /big     64 KiB body, exercises POLLOUT on a full send queue
//   GET /quit    reply, then exit
#include <uapi/types.h>
#include <uapi/poll.h>
#include <fcntl.h>
#include "user/user.h"

#define MAXCONN   56          // as in epollweb; NOFILE is 64
#define INBUF     1024
#define HDRBUF    256
#define BODYBUF   768
#define BIGSIZE   (64 * 1024)

struct conn {
  int fd;                     // 0: free slot
  int inlen;
  char in[INBUF];
  char hdr[HDRBUF];
  int hlen, hoff;
  const char *body;
  int blen, boff;
  char small[BODYBUF];
  int close_after;            // Connection: close, or /quit
  int quit_after;
};

static struct conn conns[MAXCONN];
static char big[BIGSIZE];
static int nconn, peak_conn, total_conn;
static int requests, waits, max_batch;
static int lfd, verbose;

// ---- tiny string builder (no snprintf in this libc) ----

struct sb { char *p; int n, cap; };

static void
sb_str(struct sb *b, const char *s)
{
  while(*s && b->n < b->cap - 1)
    b->p[b->n++] = *s++;
  b->p[b->n] = 0;
}

static void
sb_int(struct sb *b, int v)
{
  char tmp[12];
  int i = 0;
  if(v < 0){
    sb_str(b, "-");
    v = -v;
  }
  do {
    tmp[i++] = '0' + v % 10;
    v /= 10;
  } while(v);
  while(i > 0 && b->n < b->cap - 1)
    b->p[b->n++] = tmp[--i];
  b->p[b->n] = 0;
}

// ---- connections ----

static int
set_nonblocking(int fd)
{
  int flags = fcntl(fd, F_GETFL, 0);
  return flags < 0 ? -1 : fcntl(fd, F_SETFL, flags | O_NONBLOCK);
}

static struct conn*
conn_of(int fd)
{
  for(int i = 0; i < MAXCONN; i++)
    if(conns[i].fd == fd)
      return &conns[i];
  return 0;
}

static void
drop(struct conn *c)
{
  // Nothing to unregister: the next poll() simply does not list it.
  close(c->fd);
  if(verbose)
    printf("pollweb: fd %d closed\n", c->fd);
  c->fd = 0;
  nconn--;
}

static void
accept_all(void)
{
  for(;;){
    int fd = socket_accept(lfd);
    if(fd < 0)
      return;
    struct conn *c = conn_of(0);
    if(c == 0 || set_nonblocking(fd) < 0){
      close(fd);
      continue;
    }
    memset(c, 0, sizeof(*c));
    c->fd = fd;                         // that is all: no registration
    nconn++;
    total_conn++;
    if(nconn > peak_conn)
      peak_conn = nconn;
    if(verbose)
      printf("pollweb: fd %d accepted (%d open)\n", fd, nconn);
  }
}

static char*
find_crlfcrlf(char *s, int n)
{
  for(int i = 0; i + 3 < n; i++)
    if(s[i] == '\r' && s[i+1] == '\n' && s[i+2] == '\r' && s[i+3] == '\n')
      return s + i;
  return 0;
}

static char*
find_char(char *s, int c, int n)
{
  for(int i = 0; i < n; i++)
    if(s[i] == c)
      return s + i;
  return 0;
}

static int
has_close(char *head, int n)
{
  const char *key = "Connection: close";
  int k = strlen(key);
  for(int i = 0; i + k <= n; i++)
    if(memcmp(head + i, key, k) == 0)
      return 1;
  return 0;
}

// Build the response for the request at the head of c->in.
static void
respond(struct conn *c, char *path, int pathlen)
{
  struct sb b = { c->small, 0, BODYBUF };
  const char *type = "text/plain";
  const char *status = "200 OK";

  requests++;
  c->body = c->small;
  if(pathlen == 1 && path[0] == '/'){
    type = "text/html";
    sb_str(&b, "<html><body><h1>xv6 pollweb</h1><p>poll() over the whole "
               "list; open connections: ");
    sb_int(&b, nconn);
    sb_str(&b, "</p></body></html>\n");
  } else if(pathlen == 6 && memcmp(path, "/stats", 6) == 0){
    sb_str(&b, "open ");       sb_int(&b, nconn);
    sb_str(&b, "\npeak ");     sb_int(&b, peak_conn);
    sb_str(&b, "\naccepted "); sb_int(&b, total_conn);
    sb_str(&b, "\nrequests "); sb_int(&b, requests);
    sb_str(&b, "\nwaits ");    sb_int(&b, waits);
    sb_str(&b, "\nmaxbatch "); sb_int(&b, max_batch);
    sb_str(&b, "\n");
  } else if(pathlen == 4 && memcmp(path, "/big", 4) == 0){
    c->body = big;
    b.n = BIGSIZE;
  } else if(pathlen == 5 && memcmp(path, "/quit", 5) == 0){
    sb_str(&b, "bye\n");
    c->quit_after = 1;
    c->close_after = 1;
  } else {
    status = "404 Not Found";
    sb_str(&b, "not found\n");
  }
  c->blen = b.n;
  c->boff = 0;

  struct sb h = { c->hdr, 0, HDRBUF };
  sb_str(&h, "HTTP/1.1 "); sb_str(&h, status); sb_str(&h, "\r\n");
  sb_str(&h, "Content-Type: "); sb_str(&h, type);
  sb_str(&h, "\r\nContent-Length: "); sb_int(&h, c->blen);
  sb_str(&h, c->close_after ? "\r\nConnection: close\r\n\r\n" :
                              "\r\nConnection: keep-alive\r\n\r\n");
  c->hlen = h.n;
  c->hoff = 0;
}

// Parse one complete request out of c->in, if there is one.
static void
parse(struct conn *c)
{
  char *end, *sp1, *sp2;
  int used;

  if(c->hlen)                           // still sending the last response
    return;
  if((end = find_crlfcrlf(c->in, c->inlen)) == 0){
    if(c->inlen == INBUF)               // header too long
      c->close_after = 1;
    return;
  }
  used = end + 4 - c->in;
  c->close_after = has_close(c->in, used);
  sp1 = find_char(c->in, ' ', used);
  sp2 = sp1 ? find_char(sp1 + 1, ' ', end - sp1 - 1) : 0;
  if(sp1 == 0 || sp2 == 0 || memcmp(c->in, "GET ", 4) != 0){
    c->close_after = 1;
    respond(c, "/?", 2);
  } else {
    respond(c, sp1 + 1, sp2 - sp1 - 1);
  }
  memmove(c->in, c->in + used, c->inlen - used);
  c->inlen -= used;
}

// Returns 0 when the connection should be dropped.
static int
service(struct conn *c, int ev)
{
  if(ev & POLLIN){
    while(c->inlen < INBUF){
      int n = read(c->fd, c->in + c->inlen, INBUF - c->inlen);
      if(n == 0)
        return 0;                       // peer closed
      if(n < 0)
        break;                          // drained (non-blocking)
      c->inlen += n;
    }
  }
  parse(c);
  while(c->hlen){
    int n;
    if(c->hoff < c->hlen)
      n = write(c->fd, c->hdr + c->hoff, c->hlen - c->hoff);
    else
      n = write(c->fd, c->body + c->boff, c->blen - c->boff);
    if(n <= 0)
      break;                            // send queue full: wait for POLLOUT
    if(c->hoff < c->hlen)
      c->hoff += n;
    else
      c->boff += n;
    if(c->hoff == c->hlen && c->boff == c->blen){
      c->hlen = c->blen = 0;
      if(c->quit_after){
        printf("pollweb: /quit\n");
        return -1;
      }
      if(c->close_after)
        return 0;
      parse(c);                         // pipelined request already buffered
    }
  }
  if(ev & POLLERR && c->hlen == 0)
    return 0;
  return 1;                             // main() asks for POLLOUT while hlen
}

int
main(int argc, char *argv[])
{
  static struct pollfd pfds[1 + MAXCONN];
  static struct conn *who[1 + MAXCONN];
  int port = 8080;

  for(int i = 1; i < argc; i++){
    if(strcmp(argv[i], "-v") == 0)
      verbose = 1;
    else
      port = atoi(argv[i]);
  }
  for(int i = 0; i < BIGSIZE; i++)
    big[i] = (i % 64 == 63) ? '\n' : 'a' + i % 26;

  if((lfd = socket_listen(port, 16)) < 0 || set_nonblocking(lfd) < 0){
    printf("pollweb: cannot listen on %d\n", port);
    exit(1);
  }
  printf("pollweb: pid %d listening on port %d, up to %d connections\n",
         getpid(), port, MAXCONN);

  for(;;){
    // Write the whole list again: the listener, then every open connection.
    int nfds = 0;
    pfds[nfds].fd = lfd;
    pfds[nfds].events = POLLIN;
    who[nfds++] = 0;
    for(int i = 0; i < MAXCONN; i++){
      if(conns[i].fd == 0)
        continue;
      pfds[nfds].fd = conns[i].fd;
      pfds[nfds].events = conns[i].hlen ? POLLOUT : POLLIN;
      who[nfds++] = &conns[i];
    }

    int n = poll(pfds, nfds, -1);                      // the only block
    if(n < 0){
      printf("pollweb: poll failed (killed?)\n");
      break;
    }
    waits++;
    if(n > max_batch)
      max_batch = n;
    // poll() says how many, not which: look at every entry.
    for(int i = 0; i < nfds; i++){
      if(pfds[i].revents == 0)
        continue;
      if(who[i] == 0){
        accept_all();
        continue;
      }
      int r = service(who[i], pfds[i].revents);
      if(r < 0){
        drop(who[i]);
        goto out;
      }
      if(r == 0)
        drop(who[i]);
    }
  }
out:
  printf("pollweb: exit: peak %d connections, %d requests, %d waits, "
         "max batch %d\n", peak_conn, requests, waits, max_batch);
  for(int i = 0; i < MAXCONN; i++)
    if(conns[i].fd)
      drop(&conns[i]);
  close(lfd);
  exit(0);
}
