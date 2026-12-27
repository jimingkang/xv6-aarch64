// mutexdemo: one shared counter, one producer that adds, one consumer that
// subtracts, and a single mutex -- no semaphore.  Compare with prodcons,
// which waits on two semaphores.
//
//   mutexdemo        run the three rounds below
//
// Round 1 (nolock):  count++ / count-- without the mutex.  The two
//                    read-modify-writes interleave and updates are lost, so
//                    the final count is usually not 0.
// Round 2 (lock):    the same with mutex_lock around each update.  The final
//                    count is 0, but the consumer never waits for the
//                    producer: count goes negative (it "took" items that
//                    were never made).
// Round 3 (poll):    a mutex can only exclude, not wait for a condition.  To
//                    keep 0 <= count <= CAP each side locks, looks, and if
//                    it cannot go on, unlocks and tries again: busy waiting,
//                    counted in "spins".  prodcons sleeps in sem_wait instead.
//
// The counter lives in a MAP_SHARED|MAP_ANONYMOUS page so that both
// processes see the same int after fork(); a plain global would be copied.

#include <uapi/types.h>
#include <uapi/mman.h>
#include "user/user.h"
#include "user/sync.h"

#define N    2000
#define CAP  4

struct shared {
  volatile int count;
  volatile int min, max;     // extremes seen while running
  volatile int spins[2];     // round 3: failed looks by producer / consumer
};

static struct shared *sh;
static mutex_t lock;

static void
note(void)
{
  if(sh->count < sh->min)
    sh->min = sh->count;
  if(sh->count > sh->max)
    sh->max = sh->count;
}

// Read, pause, write: widen the window between load and store so that the
// unlocked round shows lost updates reliably.
static void
add(int d)
{
  int v = sh->count;
  for(volatile int i = 0; i < 200; i++)
    ;
  sh->count = v + d;
}

static void
side(int round, int producer)
{
  int d = producer ? 1 : -1;

  for(int i = 0; i < N; i++){
    if(round == 1){
      add(d);
      note();
      continue;
    }
    if(round == 2){
      mutex_lock(&lock);
      add(d);
      note();
      mutex_unlock(&lock);
      continue;
    }
    // round 3: lock, check the condition, retry until it holds
    for(;;){
      mutex_lock(&lock);
      if(producer ? sh->count < CAP : sh->count > 0)
        break;                       // keep the lock and go on
      mutex_unlock(&lock);
      sh->spins[producer]++;
      sched_yield();
    }
    add(d);
    note();
    mutex_unlock(&lock);
  }
}

static void
run(int round, const char *name)
{
  int pid;

  sh->count = sh->min = sh->max = 0;
  sh->spins[0] = sh->spins[1] = 0;
  pid = fork();
  if(pid < 0){
    printf("mutexdemo: fork failed\n");
    exit(1);
  }
  if(pid == 0){
    side(round, 1);                  // child: producer
    exit(0);
  }
  side(round, 0);                    // parent: consumer
  wait(0);

  printf("round %d %s: count=%d (expected 0)  min=%d max=%d",
         round, name, sh->count, sh->min, sh->max);
  if(round == 3)
    printf("  spins: producer=%d consumer=%d", sh->spins[1], sh->spins[0]);
  printf("\n");
}

int
main(void)
{
  sh = mmap(0, 4096, PROT_READ | PROT_WRITE, MAP_SHARED | MAP_ANONYMOUS, -1, 0);
  if(sh == MAP_FAILED || mutex_init(&lock) < 0){
    printf("mutexdemo: setup failed\n");
    exit(1);
  }
  printf("mutexdemo: producer +1 and consumer -1, %d times each\n", N);
  run(1, "nolock");
  run(2, "lock  ");
  run(3, "poll  ");
  mutex_destroy(&lock);
  exit(0);
}
