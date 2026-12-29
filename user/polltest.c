// polltest: poll() and epoll on wait queues, checked with pipes.
//
//   1  a timed poll() with nothing to see times out, and not early
//   2  poll(-1) and a timed poll() wake when the data arrives
//   3  revents of several descriptors; POLLNVAL; a negative fd is skipped
//   4  POLLOUT on a full pipe waits for a reader; a closed peer is reported
//   5  two processes play ping-pong through poll(): a lost wake-up would
//      stop it, a wake-up that waits for the clock tick would make it slow
//   6  kill() ends a child blocked in poll(-1)
//   7  epoll: level- and edge-triggered, a waiter woken by a write, close()
//      of the last descriptor takes the watch away
//   8  poll() on an epoll descriptor
//   9  a list too long for the kernel stack: twenty pipes in one poll()
//  10  select(): the three sets come back with only the ready bits; bits
//      from nfds up are not looked at; a bit for a closed number fails the
//      call; it wakes at a write and at its timeout
//
// polltest listen PORT   does the same for a TCP socket and needs a client:
//   a socket that is watched by an epoll before it listens is woken by the
//   first connection; poll() on the connection wakes at data and at close.
//   From another machine:  echo hello | nc ADDRESS PORT
#include <uapi/types.h>
#include <uapi/epoll.h>
#include <uapi/poll.h>
#include <uapi/select.h>
#include <uapi/socket.h>
#include "user/user.h"

#define ROUNDS 2000
#define NMANY 20

static int failures;

static void
check(int ok, const char *what)
{
  printf("  %s %s\n", ok ? "ok  " : "FAIL", what);
  if(!ok)
    failures++;
}

// A child that writes one byte to fd after some ticks.
static int
write_later(int fd, int ticks)
{
  int pid = fork();
  if(pid == 0){
    sleep_ticks(ticks);
    write(fd, "x", 1);
    exit(0);
  }
  return pid;
}

static int
poll1(int fd, int events, int timeout, int *revents)
{
  struct pollfd p;
  int n;
  p.fd = fd;
  p.events = events;
  p.revents = 0;
  n = poll(&p, 1, timeout);
  *revents = p.revents;
  return n;
}

static void
drain(int fd)
{
  char c;
  read(fd, &c, 1);
}

static void
timeouts(void)
{
  int a[2], re, t, n;
  pipe(a);
  t = uptime();
  n = poll1(a[0], POLLIN, 300, &re);
  t = uptime() - t;
  check(n == 0 && re == 0, "timed poll with nothing to read returns 0");
  check(t >= 3 && t <= 6, "after its timeout: 300 ms is 3 to 6 ticks");
  n = poll1(a[0], POLLIN, 0, &re);
  check(n == 0, "poll with timeout 0 does not wait");
  close(a[0]);
  close(a[1]);
}

static void
wakes(void)
{
  int a[2], re, t, n;
  pipe(a);
  write_later(a[1], 2);
  n = poll1(a[0], POLLIN, -1, &re);
  check(n == 1 && (re & POLLIN), "poll(-1) wakes when a child writes");
  drain(a[0]);
  wait(0);

  write_later(a[1], 2);
  t = uptime();
  n = poll1(a[0], POLLIN, 5000, &re);
  t = uptime() - t;
  check(n == 1 && (re & POLLIN) && t < 20,
        "a timed poll wakes at the write, long before its timeout");
  drain(a[0]);
  wait(0);
  close(a[0]);
  close(a[1]);
}

static void
several(void)
{
  int a[2], b[2], n;
  struct pollfd p[4];
  pipe(a);
  pipe(b);
  write(b[1], "y", 1);
  p[0].fd = a[0]; p[0].events = POLLIN;
  p[1].fd = b[0]; p[1].events = POLLIN;
  p[2].fd = -1;   p[2].events = POLLIN;
  p[3].fd = 60;   p[3].events = POLLIN;       // not open
  n = poll(p, 4, 1000);
  check(n == 2 && p[0].revents == 0 && (p[1].revents & POLLIN) &&
        p[2].revents == 0 && p[3].revents == POLLNVAL,
        "four descriptors: one readable, one closed, one negative");
  drain(b[0]);

  write_later(a[1], 2);                       // only the first of two wakes us
  n = poll(p, 2, -1);
  check(n == 1 && (p[0].revents & POLLIN) && p[1].revents == 0,
        "two pipes: the one that is written is the one reported");
  wait(0);
  close(a[0]); close(a[1]); close(b[0]); close(b[1]);
}

static void
writable(void)
{
  int a[2], re, n, pid;
  char block[512];
  pipe(a);
  n = poll1(a[1], POLLOUT, 0, &re);
  check(n == 1 && (re & POLLOUT), "an empty pipe is writable");
  memset(block, 'z', sizeof(block));
  write(a[1], block, sizeof(block));
  n = poll1(a[1], POLLOUT, 0, &re);
  check(n == 0, "a full pipe is not");
  pid = fork();
  if(pid == 0){
    sleep_ticks(2);
    read(a[0], block, 100);
    exit(0);
  }
  n = poll1(a[1], POLLOUT, -1, &re);
  check(n == 1 && (re & POLLOUT), "poll(POLLOUT) wakes when a reader makes room");
  wait(0);

  write(a[1], block, 100);                    // full again
  pid = fork();
  if(pid == 0){
    close(a[1]);                              // the child keeps only the read end
    sleep_ticks(2);
    exit(0);                                  // and closes it
  }
  close(a[0]);
  n = poll1(a[1], POLLOUT, -1, &re);
  check(n == 1 && (re & POLLERR), "the writer is told when the last reader closes");
  wait(0);
  close(a[1]);
}

// The child answers every byte.  Both sides poll() before they read.
static void
pingpong(int timeout, const char *what)
{
  int up[2], down[2], re, t, i, pid;
  char c = 'p';
  pipe(up);
  pipe(down);
  pid = fork();
  if(pid == 0){
    close(up[1]);
    close(down[0]);
    for(;;){
      if(poll1(up[0], POLLIN, timeout, &re) != 1)
        exit(1);
      if(read(up[0], &c, 1) != 1)
        exit(0);
      write(down[1], &c, 1);
    }
  }
  close(up[0]);
  close(down[1]);
  t = uptime();
  for(i = 0; i < ROUNDS; i++){
    write(up[1], &c, 1);
    if(poll1(down[0], POLLIN, timeout, &re) != 1 || read(down[0], &c, 1) != 1)
      break;
  }
  t = uptime() - t;
  close(up[1]);
  close(down[0]);
  wait(0);
  printf("       %d rounds in %d ticks\n", i, t);
  check(i == ROUNDS && t < ROUNDS / 4, what);
}

static void
killed(void)
{
  int a[2], re, pid, t;
  pipe(a);
  pid = fork();
  if(pid == 0){
    poll1(a[0], POLLIN, -1, &re);
    exit(0);
  }
  sleep_ticks(2);
  t = uptime();
  kill(pid);
  wait(0);
  check(uptime() - t < 10, "kill ends a child that sleeps in poll(-1)");
  close(a[0]);
  close(a[1]);
}

static void
many(void)
{
  int pipes[NMANY][2], n, t, hits = 0, others = 0;
  struct pollfd p[NMANY];
  for(int i = 0; i < NMANY; i++){
    if(pipe(pipes[i]) < 0){
      check(0, "twenty pipes can be open at once");
      return;
    }
    p[i].fd = pipes[i][0];
    p[i].events = POLLIN;
  }
  check(poll(p, NMANY, 0) == 0, "twenty pipes, nothing to read: 0");
  t = uptime();
  n = poll(p, NMANY, 200);
  t = uptime() - t;
  check(n == 0 && t >= 2 && t <= 5, "twenty pipes: the timeout still works");
  write_later(pipes[17][1], 2);
  n = poll(p, NMANY, -1);
  for(int i = 0; i < NMANY; i++){
    if(i == 17)
      hits = (p[i].revents & POLLIN) != 0;
    else if(p[i].revents)
      others++;
  }
  check(n == 1 && hits && others == 0, "twenty pipes: the one that is written wakes poll(-1)");
  wait(0);
  for(int i = 0; i < NMANY; i++){
    close(pipes[i][0]);
    close(pipes[i][1]);
  }
}

static int
ep_add(int ep, int fd, uint32 events, uint64 data)
{
  struct epoll_event ev;
  memset(&ev, 0, sizeof(ev));
  ev.events = events;
  ev.data.u64 = data;
  return epoll_ctl(ep, EPOLL_CTL_ADD, fd, &ev);
}

static void
epolls(void)
{
  int a[2], b[2], ep, n, re, t;
  struct epoll_event out[4];
  pipe(a);
  pipe(b);
  ep = epoll_create();
  check(ep >= 0 && ep_add(ep, a[0], EPOLLIN, 111) == 0 &&
        ep_add(ep, b[0], EPOLLIN | EPOLLET, 222) == 0, "epoll: two pipes added");
  check(epoll_wait(ep, out, 4, 0) == 0, "epoll: nothing ready yet");

  write(a[1], "1", 1);
  n = epoll_wait(ep, out, 4, 1000);
  check(n == 1 && out[0].data.u64 == 111 && (out[0].events & EPOLLIN),
        "epoll: a write is reported with the data of its watch");
  n = epoll_wait(ep, out, 4, 0);
  check(n == 1 && out[0].data.u64 == 111, "epoll: level-triggered is reported again");
  drain(a[0]);
  check(epoll_wait(ep, out, 4, 0) == 0, "epoll: and not after it was read");

  write(b[1], "2", 1);
  n = epoll_wait(ep, out, 4, 1000);
  check(n == 1 && out[0].data.u64 == 222, "epoll: edge-triggered is reported");
  check(epoll_wait(ep, out, 4, 0) == 0, "epoll: once");
  write(b[1], "3", 1);
  n = epoll_wait(ep, out, 4, 1000);
  check(n == 1 && out[0].data.u64 == 222, "epoll: and again at the next write");
  drain(b[0]);
  drain(b[0]);

  write_later(a[1], 2);
  n = epoll_wait(ep, out, 4, -1);
  check(n == 1 && out[0].data.u64 == 111, "epoll_wait(-1) wakes when a child writes");
  drain(a[0]);
  wait(0);

  write_later(a[1], 2);
  t = uptime();
  n = epoll_wait(ep, out, 4, 5000);
  t = uptime() - t;
  check(n == 1 && t < 20, "a timed epoll_wait wakes at the write");
  drain(a[0]);
  wait(0);

  // poll() on the epoll descriptor: its queue is woken when a watch is.
  // (The watch that was just reported is still on the ready list; the next
  // epoll_wait finds it empty and takes it off.)
  epoll_wait(ep, out, 4, 0);
  check(poll1(ep, POLLIN, 0, &re) == 0, "poll on an epoll with nothing ready: 0");
  write_later(a[1], 2);
  n = poll1(ep, POLLIN, -1, &re);
  check(n == 1 && (re & POLLIN), "poll(-1) on an epoll wakes when a watched pipe is written");
  n = epoll_wait(ep, out, 4, 0);
  check(n == 1 && out[0].data.u64 == 111, "epoll: and epoll_wait then has it");
  drain(a[0]);
  wait(0);

  close(a[0]);                                // the last descriptor of a watched file
  close(a[1]);                                // and the pipe itself goes away
  check(epoll_wait(ep, out, 4, 0) == 0, "epoll: a closed descriptor is watched no more");

  close(b[1]);                                // the peer of a watched file
  n = epoll_wait(ep, out, 4, 1000);
  check(n == 1 && out[0].data.u64 == 222, "epoll: the reader is told when the writer closes");
  close(b[0]);
  close(ep);
}

static void
late_listen(int port)
{
  struct sockaddr_in addr;
  struct epoll_event out[2];
  int s, ep, c, n, re;
  char buf[64];

  s = socket(AF_INET, SOCK_STREAM, 0);
  ep = epoll_create();
  check(s >= 0 && ep >= 0 && ep_add(ep, s, EPOLLIN, 7) == 0,
        "a socket is watched before it listens");
  check(epoll_wait(ep, out, 2, 0) == 0, "and is not ready");
  memset(&addr, 0, sizeof(addr));
  addr.sin_family = AF_INET;
  addr.sin_port = (port >> 8) | ((port & 0xff) << 8);
  check(bind(s, &addr, sizeof(addr)) == 0 && listen(s, 4) == 0, "bind and listen");
  printf("polltest: listening on %d\n", port);
  n = epoll_wait(ep, out, 2, 60000);
  check(n == 1 && out[0].data.u64 == 7, "epoll_wait wakes when a client connects");
  c = socket_accept(s);
  check(c >= 0, "accept");
  n = poll1(c, POLLIN, 60000, &re);
  check(n == 1 && (re & POLLIN), "poll wakes when the client sends");
  n = read(c, buf, sizeof(buf));
  if(n > 0)
    write(c, buf, n);
  n = poll1(c, POLLIN, 60000, &re);
  check(n == 1 && re != 0 && read(c, buf, sizeof(buf)) <= 0,
        "poll wakes when the client closes");
  close(c);
  close(s);
  close(ep);
}

static void
selects(void)
{
  int a[2], b[2], n, t;
  fd_set r, w, e;
  struct timeval tv;

  pipe(a);
  pipe(b);
  write(b[1], "x", 1);
  FD_ZERO(&r); FD_ZERO(&w); FD_ZERO(&e);
  FD_SET(a[0], &r); FD_SET(b[0], &r); FD_SET(a[1], &w); FD_SET(a[0], &e);
  n = select(b[1] + 1, &r, &w, &e, 0);
  check(n == 2 && !FD_ISSET(a[0], &r) && FD_ISSET(b[0], &r) &&
        FD_ISSET(a[1], &w) && e.fds_bits[0] == 0,
        "select: one readable and one writable; the sets hold only those");

  FD_ZERO(&r);
  FD_SET(a[0], &r); FD_SET(b[0], &r);
  tv.tv_sec = 0; tv.tv_usec = 0;
  n = select(a[0] + 1, &r, 0, 0, &tv);
  check(n == 0 && r.fds_bits[0] == 0,
        "select: a bit from nfds up is not looked at; timeout 0 does not wait");

  FD_ZERO(&r);
  FD_SET(a[0], &r);
  tv.tv_sec = 0; tv.tv_usec = 300000;
  t = uptime();
  n = select(a[0] + 1, &r, 0, 0, &tv);
  t = uptime() - t;
  check(n == 0 && r.fds_bits[0] == 0 && t >= 3 && t <= 6,
        "select: 300 ms with nothing to read returns 0 with empty sets");

  write_later(a[1], 2);
  FD_ZERO(&r);
  FD_SET(a[0], &r);
  tv.tv_sec = 5; tv.tv_usec = 0;
  t = uptime();
  n = select(a[0] + 1, &r, 0, 0, &tv);
  t = uptime() - t;
  check(n == 1 && FD_ISSET(a[0], &r) && t < 20,
        "select: wakes at the write, long before its timeout");
  drain(a[0]);
  wait(0);

  FD_ZERO(&r);
  FD_SET(a[0], &r); FD_SET(60, &r);
  n = select(61, &r, 0, 0, 0);
  check(n == -1 && FD_ISSET(60, &r),
        "select: a bit for a number that is not open fails the call");
  check(select(65, 0, 0, 0, 0) == -1, "select: nfds above FD_SETSIZE fails");

  close(a[0]); close(a[1]); close(b[0]); close(b[1]);

  // More descriptors than fit on the kernel stack.
  int p[NMANY][2];
  int max = 0;
  FD_ZERO(&r);
  for(int i = 0; i < NMANY; i++){
    pipe(p[i]);
    FD_SET(p[i][0], &r);
    if(p[i][0] > max)
      max = p[i][0];
  }
  write_later(p[NMANY - 1][1], 2);
  n = select(max + 1, &r, 0, 0, 0);
  check(n == 1 && FD_ISSET(p[NMANY - 1][0], &r) && !FD_ISSET(p[0][0], &r),
        "select: twenty pipes, the last one is written");
  wait(0);
  for(int i = 0; i < NMANY; i++){
    close(p[i][0]);
    close(p[i][1]);
  }
}

int
main(int argc, char **argv)
{
  if(argc == 3 && strcmp(argv[1], "listen") == 0){
    printf("polltest listen\n");
    late_listen(atoi(argv[2]));
    printf(failures ? "polltest: %d FAILED\n" : "polltest: OK\n", failures);
    exit(failures != 0);
  }
  printf("polltest\n");
  timeouts();
  wakes();
  several();
  writable();
  pingpong(-1, "ping-pong through poll(-1)");
  pingpong(2000, "ping-pong through a timed poll: no waiting for the clock");
  killed();
  epolls();
  many();
  selects();
  if(failures)
    printf("polltest: %d FAILED\n", failures);
  else
    printf("polltest: OK\n");
  exit(failures != 0);
}
