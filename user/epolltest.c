// epolltest: checks the red-black-tree epoll with pipes.
//
//   1  more than 16 watches in one instance (the old array limit)
//   2  EPOLL_CTL_ADD/MOD/DEL errors and MOD replacing data
//   3  level- vs edge-triggered reporting
//   4  a timed epoll_wait() wakes when the event arrives, not on the next
//      100 ms tick; and an empty timed wait does time out
//   5  closing the last descriptor of a watched file unregisters it, so a
//      watched pipe write end that is closed gives the reader EOF
//   6  kill() ends a child blocked in epoll_wait(-1)
//   7  several processes asleep on one instance (its wait queue): a timed one
//      times out by itself, and one event wakes all that are left
#include <uapi/types.h>
#include <uapi/epoll.h>
#include "user/user.h"

#define NPIPE 25

static int failures;

static void
check(int ok, const char *what)
{
  printf("  %s %s\n", ok ? "ok  " : "FAIL", what);
  if(!ok)
    failures++;
}

static int
add(int ep, int fd, uint32 events, uint64 data)
{
  struct epoll_event ev;
  ev.events = events;
  ev.pad = 0;
  ev.data.u64 = data;
  return epoll_ctl(ep, EPOLL_CTL_ADD, fd, &ev);
}

static int
mod(int ep, int fd, uint32 events, uint64 data)
{
  struct epoll_event ev;
  ev.events = events;
  ev.pad = 0;
  ev.data.u64 = data;
  return epoll_ctl(ep, EPOLL_CTL_MOD, fd, &ev);
}

static void
spin_ms(int ms)
{
  uint64 end = clock_us() + (uint64)ms * 1000;
  while(clock_us() < end)
    ;
}

static void
test_many(void)
{
  int p[NPIPE][2], ep, n, seen = 0, bad = 0;
  struct epoll_event out[64];

  printf("1: %d pipes in one epoll\n", NPIPE);
  ep = epoll_create();
  for(int i = 0; i < NPIPE; i++){
    if(pipe(p[i]) < 0){
      check(0, "pipe()");
      return;
    }
    if(add(ep, p[i][0], EPOLLIN, 1000 + i) < 0){
      printf("  ADD #%d failed\n", i);
      check(0, "ADD past 16 watches");
      return;
    }
  }
  check(1, "25 ADDs accepted");
  for(int i = 0; i < NPIPE; i += 2)
    write(p[i][1], "x", 1);
  n = epoll_wait(ep, out, 64, 0);
  for(int k = 0; k < n; k++){
    int i = (int)out[k].data.u64 - 1000;
    if(i < 0 || i >= NPIPE || (i & 1) || !(out[k].events & EPOLLIN))
      bad++;
    else
      seen |= 1 << i;
  }
  check(n == (NPIPE + 1) / 2 && !bad, "exactly the 13 written pipes reported");
  for(int i = 0; i < NPIPE; i++){
    close(p[i][0]);
    close(p[i][1]);
  }
  n = epoll_wait(ep, out, 64, 0);
  check(n == 0, "closing every pipe empties the instance");
  close(ep);
  (void)seen;
}

static void
test_ctl(void)
{
  int p[2], ep, n;
  struct epoll_event out[4];

  printf("2: EPOLL_CTL errors\n");
  pipe(p);
  ep = epoll_create();
  check(add(ep, p[0], EPOLLIN, 1) == 0, "ADD");
  check(add(ep, p[0], EPOLLIN, 1) < 0, "duplicate ADD fails");
  check(mod(ep, p[1], EPOLLOUT, 2) < 0, "MOD of an unwatched fd fails");
  check(epoll_ctl(ep, EPOLL_CTL_DEL, p[1], 0) < 0,
        "DEL of an unwatched fd fails");
  write(p[1], "x", 1);
  check(mod(ep, p[0], EPOLLIN, 77) == 0, "MOD");
  n = epoll_wait(ep, out, 4, 0);
  check(n == 1 && out[0].data.u64 == 77, "MOD replaced the user data");
  check(epoll_ctl(ep, EPOLL_CTL_DEL, p[0], 0) == 0, "DEL");
  check(epoll_wait(ep, out, 4, 0) == 0, "nothing reported after DEL");
  close(ep);
  close(p[0]);
  close(p[1]);
}

static void
test_lt_et(void)
{
  int p[2], ep, n1, n2, n3;
  struct epoll_event out[4];

  printf("3: level vs edge triggered\n");
  pipe(p);
  ep = epoll_create();
  add(ep, p[0], EPOLLIN, 1);
  write(p[1], "x", 1);
  n1 = epoll_wait(ep, out, 4, 0);
  n2 = epoll_wait(ep, out, 4, 0);
  check(n1 == 1 && n2 == 1, "LT reports an unread byte every time");
  mod(ep, p[0], EPOLLIN | EPOLLET, 1);
  n1 = epoll_wait(ep, out, 4, 0);
  n2 = epoll_wait(ep, out, 4, 0);
  write(p[1], "y", 1);
  n3 = epoll_wait(ep, out, 4, 0);
  check(n1 == 1 && n2 == 0 && n3 == 1,
        "ET reports once, then again only after new data");
  close(ep);
  close(p[0]);
  close(p[1]);
}

static void
test_timed(void)
{
  int p[2], ep, pid, worst = 0, total = 0;
  struct epoll_event out[4];
  char c;

  printf("4: timed epoll_wait wakes on the event\n");
  pipe(p);
  ep = epoll_create();
  add(ep, p[0], EPOLLIN, 1);
  for(int round = 0; round < 5; round++){
    uint64 t0 = clock_us();
    if((pid = fork()) == 0){
      spin_ms(20);
      write(p[1], "x", 1);
      exit(0);
    }
    int n = epoll_wait(ep, out, 4, 3000);
    int ms = (int)((clock_us() - t0) / 1000);
    read(p[0], &c, 1);
    wait(0);
    if(n != 1)
      ms = 9999;
    if(ms > worst)
      worst = ms;
    total += ms;
  }
  printf("  event 20 ms after the call: woke after %d ms on average, "
         "%d ms worst\n", total / 5, worst);
  check(worst < 80, "woken by the event, not by the 100 ms tick");

  uint64 t0 = clock_us();
  int n = epoll_wait(ep, out, 4, 250);
  int ms = (int)((clock_us() - t0) / 1000);
  printf("  empty wait with timeout 250 ms returned %d after %d ms\n", n, ms);
  check(n == 0 && ms >= 200 && ms <= 450, "timeout still expires");
  close(ep);
  close(p[0]);
  close(p[1]);
}

static void
test_close(void)
{
  int p[2], epw, epr;
  struct epoll_event out[4];
  char c;

  printf("5: closing a watched file unregisters it\n");
  pipe(p);
  epw = epoll_create();
  epr = epoll_create();
  add(epw, p[1], EPOLLOUT, 1);
  add(epr, p[0], EPOLLIN, 2);
  check(epoll_wait(epw, out, 4, 0) == 1, "write end reported writable");
  close(p[1]);                         // its only descriptor
  check(epoll_wait(epw, out, 4, 0) == 0, "closed write end no longer watched");
  int n = epoll_wait(epr, out, 4, 0);
  check(n == 1 && (out[0].events & EPOLLIN), "reader sees EOF as readable");
  if(n == 1)
    check(read(p[0], &c, 1) == 0, "read() returns 0 (EOF)");
  close(epw);
  close(epr);
  close(p[0]);
}

static void
test_kill(void)
{
  int pid, ep;
  struct epoll_event out[4];

  printf("6: kill() a child blocked in epoll_wait(-1)\n");
  if((pid = fork()) == 0){
    ep = epoll_create();
    epoll_wait(ep, out, 4, -1);
    exit(0);
  }
  sleep_ticks(2);
  uint64 t0 = clock_us();
  kill(pid);
  wait(0);                             // hangs here if kill is ignored
  int ms = (int)((clock_us() - t0) / 1000);
  printf("  child gone %d ms after kill\n", ms);
  check(ms < 500, "kill ends epoll_wait(-1)");
}

// Three children sleep in epoll_wait() on the same instance.  B has a
// timeout and nothing happens: only B may come back.  Then one byte arrives:
// A and C, still asleep, both report it (level-triggered, nobody reads).
static void
test_sleepers(void)
{
  int p[2], ep, a, b, c, st = -1, first;
  struct epoll_event out[4];

  printf("7: several sleepers on one instance\n");
  pipe(p);
  ep = epoll_create();
  add(ep, p[0], EPOLLIN, 1);
  if((a = fork()) == 0)
    exit(epoll_wait(ep, out, 4, -1) == 1 ? 7 : 1);
  if((b = fork()) == 0)
    exit(epoll_wait(ep, out, 4, 200) == 0 ? 8 : 1);
  if((c = fork()) == 0)
    exit(epoll_wait(ep, out, 4, -1) == 1 ? 9 : 1);
  first = wait(&st);
  check(first == b && st == 8, "only the timed sleeper times out");

  write(p[1], "x", 1);
  int seen_a = 0, seen_c = 0;
  for(int i = 0; i < 2; i++){
    int pid = wait(&st);
    if(pid == a && st == 7)
      seen_a = 1;
    if(pid == c && st == 9)
      seen_c = 1;
  }
  check(seen_a && seen_c, "one event wakes every sleeper left");
  check(epoll_wait(ep, out, 4, 0) == 1, "instance still works afterwards");
  close(ep);
  close(p[0]);
  close(p[1]);
}

int
main(void)
{
  test_many();
  test_ctl();
  test_lt_et();
  test_timed();
  test_close();
  test_kill();
  test_sleepers();
  if(failures){
    printf("epolltest: %d FAILED\n", failures);
    exit(1);
  }
  printf("epolltest: OK\n");
  exit(0);
}
