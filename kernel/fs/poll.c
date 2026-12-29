// Wait queues, and poll() on top of them.  See <kernel/wait.h>.
//
// poll() asks every file once with a poll_table, which leaves one entry on
// each file's wait queue, and sleeps until one of those queues is woken, the
// timeout runs out or the process is killed.  The files stay referenced and
// the entries queued until it returns.
//
// Nothing wakes a poll() for a file whose f_op->poll() queues no entry (a
// driver that has no wait queue yet, a socket before listen() or connect()),
// so such a call looks again at every clock tick, as every poll() used to.

#include <kernel/types.h>
#include <kernel/param.h>
#include "aarch64.h"
#include <kernel/spinlock.h>
#include <kernel/proc.h>
#include <kernel/defs.h>
#include <kernel/fs.h>
#include <kernel/sleeplock.h>
#include <kernel/file.h>
#include <kernel/wait.h>
#include <uapi/poll.h>

extern uint ticks;

// ---------------------------------------------------------------------------
// Wait queues

void
init_waitqueue_head(struct wait_queue_head *wq)
{
  initlock(&wq->lock, "wait queue");
  list_init(&wq->list);
}

void
add_wait_queue(struct wait_queue_head *wq, struct wait_queue_entry *e)
{
  acquire(&wq->lock);
  list_add(&e->link, wq->list.prev);
  e->head = wq;
  release(&wq->lock);
}

// When this returns, e's function is not running and will not be called.
void
remove_wait_queue(struct wait_queue_entry *e)
{
  struct wait_queue_head *wq = e->head;

  if(wq == 0)
    return;
  acquire(&wq->lock);
  list_del(&e->link);
  e->head = 0;
  release(&wq->lock);
}

// Call every entry's function.  The caller may hold the lock of the object
// the queue belongs to, and may be an interrupt handler.
void
wake_up_poll(struct wait_queue_head *wq)
{
  struct list_head *n;

  acquire(&wq->lock);
  for(n = wq->list.next; n != &wq->list; n = n->next){
    struct wait_queue_entry *e = (struct wait_queue_entry*)
      ((char*)n - (uint64)&((struct wait_queue_entry*)0)->link);
    e->func(e);
  }
  release(&wq->lock);
}

// ---------------------------------------------------------------------------
// poll()

// How many descriptors of one call fit on the kernel stack, which is one
// page.  A longer list gets its room from kmalloc().
#define POLL_ON_STACK 8

// One poll() call; lives on its kernel stack.
struct poll_wqueues {
  struct poll_table pt;         // must be first: __pollwait() casts it back
  struct spinlock lock;         // triggered; the call sleeps on this struct
  int triggered;
  int nentries;
  int every_tick;               // a file gave us no queue to wait on
  int timed;                    // on poll_timers
  uint start, timeout_ticks;
  struct poll_wqueues *next, **pprev;
  int max;                      // room in entries[]
  struct wait_queue_entry *entries;
};

// The calls the clock has to wake: those with a timeout, at their deadline,
// and those with every_tick.
static struct spinlock poll_timer_lock;
static struct poll_wqueues *poll_timers;

void
pollinit(void)
{
  initlock(&poll_timer_lock, "poll timers");
}

static void
poll_trigger(struct poll_wqueues *pwq)
{
  acquire(&pwq->lock);
  pwq->triggered = 1;
  wakeup(pwq);
  release(&pwq->lock);
}

static void
pollwake(struct wait_queue_entry *e)
{
  poll_trigger(e->private);
}

static void
__pollwait(struct file *f, struct wait_queue_head *wq, struct poll_table *pt)
{
  struct poll_wqueues *pwq = (struct poll_wqueues*)pt;
  struct wait_queue_entry *e;

  if(pwq->nentries >= pwq->max){
    pwq->every_tick = 1;
    return;
  }
  e = &pwq->entries[pwq->nentries++];
  e->func = pollwake;
  e->private = pwq;
  add_wait_queue(wq, e);
}

// From the clock interrupt.
void
poll_timer_tick(void)
{
  struct poll_wqueues *pwq;

  if(poll_timers == 0)            // racy peek; a miss costs one tick
    return;
  acquire(&poll_timer_lock);
  for(pwq = poll_timers; pwq; pwq = pwq->next)
    if(pwq->every_tick || ticks - pwq->start >= pwq->timeout_ticks)
      poll_trigger(pwq);
  release(&poll_timer_lock);
}

static void
poll_timer_add(struct poll_wqueues *pwq)
{
  acquire(&poll_timer_lock);
  pwq->next = poll_timers;
  if(poll_timers)
    poll_timers->pprev = &pwq->next;
  pwq->pprev = &poll_timers;
  poll_timers = pwq;
  pwq->timed = 1;
  release(&poll_timer_lock);
}

static void
poll_timer_del(struct poll_wqueues *pwq)
{
  if(!pwq->timed)
    return;
  acquire(&poll_timer_lock);
  *pwq->pprev = pwq->next;
  if(pwq->next)
    pwq->next->pprev = pwq->pprev;
  pwq->timed = 0;
  release(&poll_timer_lock);
}

uint64
sys_poll(void)
{
  struct pollfd stack_pfds[POLL_ON_STACK], *pfds = stack_pfds;
  struct file *stack_files[POLL_ON_STACK], **files = stack_files;
  struct wait_queue_entry stack_entries[POLL_ON_STACK], *entries = stack_entries;
  void *heap = 0;
  struct poll_wqueues pwq;
  struct poll_table *pt = &pwq.pt;
  uint64 address;
  int nfds, timeout_ms, result;

  if(argaddr(0, &address) < 0 || argint(1, &nfds) < 0 ||
     argint(2, &timeout_ms) < 0 || nfds < 0 || nfds > NOFILE ||
     timeout_ms < -1)
    return -1;
  if(nfds > POLL_ON_STACK){
    heap = kmalloc(nfds * (sizeof(*entries) + sizeof(*files) + sizeof(*pfds)));
    if(heap == 0)
      return -1;
    entries = heap;
    files = (struct file**)(entries + nfds);
    pfds = (struct pollfd*)(files + nfds);
  }
  if(nfds && copyin(myproc()->vm->pagetable, (char *)pfds, address,
                    nfds * sizeof(pfds[0])) < 0){
    if(heap)
      kfree(heap);
    return -1;
  }

  memset(&pwq, 0, sizeof(pwq));
  pwq.entries = entries;
  pwq.max = nfds;
  initlock(&pwq.lock, "poll");
  pwq.pt.qproc = __pollwait;
  pwq.start = ticks;
  pwq.timeout_ticks = timeout_ms < 0 ? 0 : (timeout_ms + 99) / 100;

  // The files stay open, and so their wait queues stay there, until the
  // entries are off them again.
  for(int i = 0; i < nfds; i++)
    files[i] = pfds[i].fd < 0 ? 0 : fget(pfds[i].fd);

  for(;;){
    int ready = 0;
    for(int i = 0; i < nfds; i++){
      int queued = pwq.nentries;
      pfds[i].revents = 0;
      if(pfds[i].fd < 0)
        continue;
      if(files[i] == 0){
        pfds[i].revents = POLLNVAL;
        ready++;
        continue;
      }
      pfds[i].revents = filepoll(files[i], pfds[i].events, pt);
      if(pfds[i].revents)
        ready++;
      else if(pt && pwq.nentries == queued)
        pwq.every_tick = 1;
    }
    pt = 0;                       // the entries are queued; from now on only ask
    if(ready || timeout_ms == 0){
      result = ready;
      break;
    }
    if(!pwq.timed && (timeout_ms > 0 || pwq.every_tick))
      poll_timer_add(&pwq);
    if(myproc()->killed){
      result = -1;
      break;
    }
    if(timeout_ms > 0 && ticks - pwq.start >= pwq.timeout_ticks){
      result = 0;
      break;
    }
    // Whatever changed after the files were asked has set triggered.
    acquire(&pwq.lock);
    if(!pwq.triggered && !myproc()->killed)
      sleep(&pwq, &pwq.lock);
    pwq.triggered = 0;
    release(&pwq.lock);
  }

  poll_timer_del(&pwq);
  for(int i = 0; i < pwq.nentries; i++)
    remove_wait_queue(&pwq.entries[i]);
  for(int i = 0; i < nfds; i++)
    if(files[i])
      fileclose(files[i]);

  if(result >= 0 && nfds &&
     copyout(myproc()->vm->pagetable, address, (char *)pfds,
             nfds * sizeof(pfds[0])) < 0)
    result = -1;
  if(heap)
    kfree(heap);
  return result;
}

// ---------------------------------------------------------------------------
// select()
//
// The same wait as poll(), with another way to say which descriptors: three
// sets, one bit per descriptor number, instead of a list.  The kernel walks
// the numbers 0..nfds-1 and asks the file behind every bit that is set.  It
// writes the three sets back with only the ready bits left in them, so the
// caller fills them in again before the next call.
//
// A set bit for a number that is not open fails the call.  Nothing in xv6
// reports an exceptional condition, so exceptfds always comes back empty.

#include <uapi/select.h>

#define SEL_IN  (POLLIN | POLLERR)
#define SEL_OUT (POLLOUT | POLLERR)

uint64
sys_select(void)
{
  struct file *stack_files[POLL_ON_STACK], **files = stack_files;
  struct wait_queue_entry stack_entries[POLL_ON_STACK], *entries = stack_entries;
  pagetable_t pagetable = myproc()->vm->pagetable;
  void *heap = 0;
  struct poll_wqueues pwq;
  struct poll_table *pt = &pwq.pt;
  uint64 address[3], timeout_address;
  uint64 want[3] = { 0, 0, 0 }, got[3] = { 0, 0, 0 }, all;
  struct timeval tv;
  int nfds, nfiles = 0, timeout_ms = -1, result;

  if(argint(0, &nfds) < 0 || nfds < 0 || nfds > FD_SETSIZE ||
     argaddr(4, &timeout_address) < 0)
    return -1;
  for(int k = 0; k < 3; k++){
    if(argaddr(1 + k, &address[k]) < 0)
      return -1;
    if(address[k] && copyin(pagetable, (char *)&want[k], address[k],
                            sizeof(want[k])) < 0)
      return -1;
    if(nfds < FD_SETSIZE)
      want[k] &= (1UL << nfds) - 1;       // bits from nfds up do not count
  }
  if(timeout_address){
    if(copyin(pagetable, (char *)&tv, timeout_address, sizeof(tv)) < 0 ||
       tv.tv_sec < 0 || tv.tv_sec > 1000000 || tv.tv_usec < 0)
      return -1;
    timeout_ms = tv.tv_sec * 1000 + (tv.tv_usec + 999) / 1000;
  }
  all = want[0] | want[1] | want[2];
  for(int fd = 0; fd < nfds; fd++)
    nfiles += (all >> fd) & 1;
  if(nfiles > POLL_ON_STACK){
    heap = kmalloc(nfiles * (sizeof(*entries) + sizeof(*files)));
    if(heap == 0)
      return -1;
    entries = heap;
    files = (struct file**)(entries + nfiles);
  }

  memset(&pwq, 0, sizeof(pwq));
  pwq.entries = entries;
  pwq.max = nfiles;
  initlock(&pwq.lock, "select");
  pwq.pt.qproc = __pollwait;
  pwq.start = ticks;
  pwq.timeout_ticks = timeout_ms < 0 ? 0 : (timeout_ms + 99) / 100;

  // files[] has one place for every bit that is set, in order of number.
  result = 0;
  for(int fd = 0, i = 0; fd < nfds; fd++){
    if(((all >> fd) & 1) == 0)
      continue;
    if((files[i++] = fget(fd)) == 0)
      result = -1;                        // not open
  }

  while(result == 0){
    int ready = 0;
    got[0] = got[1] = got[2] = 0;
    for(int fd = 0, i = 0; fd < nfds; fd++){
      uint64 bit = 1UL << fd;
      int events = 0, revents, queued = pwq.nentries;
      if((all & bit) == 0)
        continue;
      if(want[0] & bit)
        events |= POLLIN;
      if(want[1] & bit)
        events |= POLLOUT;
      revents = filepoll(files[i++], events, pt);
      if((want[0] & bit) && (revents & SEL_IN)){
        got[0] |= bit;
        ready++;
      }
      if((want[1] & bit) && (revents & SEL_OUT)){
        got[1] |= bit;
        ready++;
      }
      if(revents == 0 && pt && pwq.nentries == queued)
        pwq.every_tick = 1;
    }
    pt = 0;                       // the entries are queued; from now on only ask
    if(ready || timeout_ms == 0){
      result = ready;
      break;
    }
    if(!pwq.timed && (timeout_ms > 0 || pwq.every_tick))
      poll_timer_add(&pwq);
    if(myproc()->killed){
      result = -1;
      break;
    }
    if(timeout_ms > 0 && ticks - pwq.start >= pwq.timeout_ticks)
      break;                      // nothing became ready: three empty sets
    acquire(&pwq.lock);
    if(!pwq.triggered && !myproc()->killed)
      sleep(&pwq, &pwq.lock);
    pwq.triggered = 0;
    release(&pwq.lock);
  }

  poll_timer_del(&pwq);
  for(int i = 0; i < pwq.nentries; i++)
    remove_wait_queue(&pwq.entries[i]);
  for(int i = 0; i < nfiles; i++)
    if(files[i])
      fileclose(files[i]);

  for(int k = 0; k < 3 && result >= 0; k++)
    if(address[k] && copyout(pagetable, address[k], (char *)&got[k],
                             sizeof(got[k])) < 0)
      result = -1;
  if(heap)
    kfree(heap);
  return result;
}
