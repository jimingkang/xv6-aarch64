// epoll, organised like Linux fs/eventpoll.c.
//
// Each epoll instance keeps its watched (file, fd) pairs in a red-black tree
// (ep->rbr), so EPOLL_CTL_* lookups are O(log n) and there is no per-instance
// watch limit.  A watch is a heap-allocated struct epitem.
//
// Readiness is pushed, not scanned.  EPOLL_CTL_ADD asks the file's
// f_op->poll() with a poll_table, which puts the epitem's wait entry on the
// file's wait queue (<kernel/wait.h>), where it stays for as long as the
// watch exists.  When the file's state changes, whoever owns that queue calls
// wake_up_poll() and knows nothing about epoll; the entry's function,
// ep_poll_callback(), moves the epitem onto its instance's ready list
// (ep->rdllist).  epoll_wait() takes items off the ready list, asks the
// file's f_op->poll() for the current state and reports it; a level-triggered
// item that is still ready goes back on the list, an edge-triggered one waits
// for the next wake-up.
//
// A process with nothing to report sleeps on the instance's own wait queue
// (ep->wq, Linux's eventpoll.wq): it links a struct ep_waiter from its kernel
// stack and sleeps on that waiter.  Queueing a ready item wakes exactly the
// processes on ep->wq with wake_up_process(); nobody walks the process table,
// and with no sleeper the wake-up is one list_empty() test.
//
// An epitem holds no reference to its file.  When a file's last reference
// goes away, fileclose() calls eventpoll_release(), which unlinks the file
// from every instance before the file is torn down -- Linux semantics: close()
// of the last descriptor removes the watch, and a registered pipe end that is
// closed really closes.
//
// Every epitem is also hashed by its file, which is how fileclose() finds
// the watches of a file.
//
// Locks, outermost first:
//   ep->mtx       mutex.  The tree, the items' fields, whether an item's wait
//                 entry is queued, and the lifetime of items: held by
//                 epoll_ctl, by epoll_wait while it polls files and copies
//                 events out, by eventpoll_release and eventpoll_attach.
//   (the file's own lock, then its wait queue's lock)
//   ep_file_lock  spinlock.  The file hash.
//   ep->lock      spinlock.  The ready list, nready, the sleepers on wq,
//                 timed_waiters, used.  epoll_wait sleeps with it.
//                 ep_poll_callback() takes it with a wait queue's lock held.
// f_op->poll() is always called with only ep->mtx held, and a wait entry is
// queued and taken off with only ep->mtx held, so a file that wakes its
// queue with its own lock held never inverts against these paths.

#include <kernel/types.h>
#include <kernel/param.h>
#include "aarch64.h"
#include <kernel/spinlock.h>
#include <kernel/mutex.h>
#include <kernel/proc.h>
#include <kernel/defs.h>
#include <kernel/fs.h>
#include <kernel/sleeplock.h>
#include <kernel/file.h>
#include <kernel/epoll.h>
#include <kernel/device.h>
#include <kernel/page.h>
#include <kernel/rbtree.h>
#include <kernel/wait.h>

#define EP_HASH  64     // file hash buckets
#define EP_BATCH 16     // events copied out per copyout()

struct epitem {
  struct rb_node rbn;           // ep->rbr, ordered by (file, fd)
  struct list_head rdllink;     // ep->rdllist while on_ready
  int on_ready;
  struct epitem *hnext;         // file hash chain
  struct epitem **hpprev;
  struct wait_queue_entry wait; // on the file's wait queue while wait.head
  struct epoll *ep;
  struct file *file;            // not a reference; see eventpoll_release()
  int fd;
  uint32 events;
  uint64 data;
};

// A process asleep in epoll_wait().  Lives on that process's kernel stack and
// is on ep->wq from before it sleeps until it has woken up for good, all
// under ep->lock; the sleeper removes it itself.  The sleep channel is the
// waiter's own address.
struct ep_waiter {
  struct list_head link;        // ep->wq
  struct proc *p;
  int timed;                    // has a timeout: start and timeout_ticks
  uint start;
  uint timeout_ticks;
};

struct epoll {
  struct spinlock lock;
  struct mutex mtx;
  int used;
  uint gen;                     // bumped per allocation of this slot
  struct rb_root rbr;
  int nitems;
  struct list_head rdllist;
  int nready;
  struct list_head wq;          // struct ep_waiter: asleep in epoll_wait()
  int timed_waiters;            // how many of them have a timeout
  struct wait_queue_head pollwq; // poll() on the epoll descriptor itself
};

static struct epoll epolls[NEPOLL];
static struct spinlock epoll_table_lock;
static struct spinlock ep_file_lock;
static struct epitem *ep_file_hash[EP_HASH];
static int ep_total_items;      // under ep_file_lock; fast path for fileclose

extern uint ticks;

// ---------------------------------------------------------------------------
// The file hash (ep_file_lock held)

static int
file_bucket(struct file *f)
{
  uint64 val = (uint64)f;

  val ^= val >> 17;
  val ^= val >> 7;
  return val % EP_HASH;
}

static void
file_link(struct epitem *it)
{
  struct epitem **head = &ep_file_hash[file_bucket(it->file)];

  it->hnext = *head;
  if(*head)
    (*head)->hpprev = &it->hnext;
  it->hpprev = head;
  *head = it;
}

static void
file_unlink(struct epitem *it)
{
  *it->hpprev = it->hnext;
  if(it->hnext)
    it->hnext->hpprev = it->hpprev;
  it->hnext = 0;
  it->hpprev = 0;
}

// ---------------------------------------------------------------------------
// Sleepers (ep->lock held)

// Wake every process asleep in epoll_wait() on ep.  Each one looks at the
// instance again and takes itself off ep->wq.
static void
ep_wake_locked(struct epoll *ep)
{
  struct list_head *n;

  for(n = ep->wq.next; n != &ep->wq; n = n->next){
    struct ep_waiter *w = (struct ep_waiter*)
      ((char*)n - (uint64)&((struct ep_waiter*)0)->link);
    wake_up_process(w->p, w);
  }
}

// ---------------------------------------------------------------------------
// Ready list (ep->lock held)

static void
ep_queue_locked(struct epoll *ep, struct epitem *it)
{
  if(!it->on_ready){
    list_add(&it->rdllink, ep->rdllist.prev);     // FIFO: append at tail
    it->on_ready = 1;
    ep->nready++;
  }
  ep_wake_locked(ep);
  wake_up_poll(&ep->pollwq);
}

static void
ep_unqueue_locked(struct epoll *ep, struct epitem *it)
{
  if(it->on_ready){
    list_del(&it->rdllink);
    it->on_ready = 0;
    ep->nready--;
  }
}

// ---------------------------------------------------------------------------
// The wait queue of the watched file

// The file's wait queue was woken.  Called with that queue's lock held, and
// maybe the file's own lock, from any context.
static void
ep_poll_callback(struct wait_queue_entry *e)
{
  struct epitem *it = e->private;
  struct epoll *ep = it->ep;

  acquire(&ep->lock);
  ep_queue_locked(ep, it);
  release(&ep->lock);
}

struct ep_pqueue {
  struct poll_table pt;         // must be first
  struct epitem *it;
};

static void
ep_ptable_queue_proc(struct file *f, struct wait_queue_head *wq,
                     struct poll_table *pt)
{
  struct epitem *it = ((struct ep_pqueue*)pt)->it;

  if(it->wait.head == 0)          // one queue for each file
    add_wait_queue(wq, &it->wait);
}

// Put it on its file's wait queue (ep->mtx held).  Does nothing for a file
// that has no queue: a socket before listen() or connect(), which
// eventpoll_attach() comes back for, or a driver without one, whose watch
// is then only looked at when epoll_ctl() queues it.  An epoll descriptor
// watched by another is left alone too, so that two instances that watch
// each other cannot wake each other for ever.
static void
ep_attach(struct epitem *it)
{
  struct ep_pqueue pq;

  if(it->wait.head || it->file->type == FD_EPOLL)
    return;
  pq.pt.qproc = ep_ptable_queue_proc;
  pq.it = it;
  it->wait.func = ep_poll_callback;
  it->wait.private = it;
  filepoll(it->file, it->events, &pq.pt);
}

// ---------------------------------------------------------------------------
// The red-black tree (ep->mtx held)

static int
ep_cmp(struct file *f1, int fd1, struct epitem *it)
{
  if((uint64)f1 != (uint64)it->file)
    return (uint64)f1 < (uint64)it->file ? -1 : 1;
  return fd1 < it->fd ? -1 : fd1 > it->fd;
}

static struct epitem*
ep_find(struct epoll *ep, struct file *f, int fd)
{
  struct rb_node *n = ep->rbr.node;

  while(n){
    struct epitem *it = rb_entry(n, struct epitem, rbn);
    int c = ep_cmp(f, fd, it);
    if(c == 0)
      return it;
    n = c < 0 ? n->left : n->right;
  }
  return 0;
}

// Any item watching f, whatever its fd: the tree orders by file first.
static struct epitem*
ep_find_file(struct epoll *ep, struct file *f)
{
  struct rb_node *n = ep->rbr.node;

  while(n){
    struct epitem *it = rb_entry(n, struct epitem, rbn);
    if((uint64)f == (uint64)it->file)
      return it;
    n = (uint64)f < (uint64)it->file ? n->left : n->right;
  }
  return 0;
}

static void
ep_rb_insert(struct epoll *ep, struct epitem *it)
{
  struct rb_node **link = &ep->rbr.node, *parent = 0;

  while(*link){
    parent = *link;
    if(ep_cmp(it->file, it->fd, rb_entry(parent, struct epitem, rbn)) < 0)
      link = &parent->left;
    else
      link = &parent->right;
  }
  rb_link_node(&it->rbn, parent, link);
  rb_insert_color(&it->rbn, &ep->rbr);
  ep->nitems++;
}

// Take it off its file's wait queue, the file hash, the ready list and the
// tree, and free it.
static void
ep_remove(struct epoll *ep, struct epitem *it)
{
  remove_wait_queue(&it->wait);   // after this nothing queues it again

  acquire(&ep_file_lock);
  file_unlink(it);
  ep_total_items--;
  release(&ep_file_lock);

  acquire(&ep->lock);
  ep_unqueue_locked(ep, it);
  release(&ep->lock);

  rb_erase(&it->rbn, &ep->rbr);
  ep->nitems--;
  kfree(it);
}

// ---------------------------------------------------------------------------
// The epoll file

static int
epoll_file_poll(struct file *f, int events, struct poll_table *pt)
{
  int ready = 0;
  struct epoll *ep = f->epoll;

  acquire(&ep->lock);
  poll_wait(f, &ep->pollwq, pt);
  if((events & EPOLLIN) && ep->nready)
    ready |= EPOLLIN;
  release(&ep->lock);
  return ready;
}

static void
epoll_file_release(struct file *f)
{
  epollclose(f->epoll);
}

static const struct file_operations epoll_file_ops = {
  .release = epoll_file_release,
  .poll = epoll_file_poll,
};

void
epollfile_setup(struct file *f, struct epoll *ep)
{
  f->epoll = ep;
  f->f_op = &epoll_file_ops;
}

void
epollinit(void)
{
  initlock(&epoll_table_lock, "epoll table");
  initlock(&ep_file_lock, "epoll files");
  for(int i = 0; i < NEPOLL; i++){
    initlock(&epolls[i].lock, "epoll");
    init_waitqueue_head(&epolls[i].pollwq);
    // Once, not in epollalloc(): a sleeper from the slot's previous use may
    // still be on its way off the list.
    list_init(&epolls[i].wq);
    mutex_init(&epolls[i].mtx, "epoll mtx");
  }
}

struct epoll*
epollalloc(void)
{
  acquire(&epoll_table_lock);
  for(int i = 0; i < NEPOLL; i++){
    struct epoll *ep = &epolls[i];
    acquire(&ep->lock);
    if(!ep->used){
      ep->used = 1;
      ep->gen++;
      ep->rbr = RB_ROOT;
      ep->nitems = 0;
      list_init(&ep->rdllist);
      ep->nready = 0;
      ep->timed_waiters = 0;
      release(&ep->lock);
      release(&epoll_table_lock);
      return ep;
    }
    release(&ep->lock);
  }
  release(&epoll_table_lock);
  return 0;
}

// The epoll file's last reference is gone: drop every watch and wake any
// epoll_wait() still asleep on this instance (it returns -1).
void
epollclose(struct epoll *ep)
{
  mutex_lock(&ep->mtx);
  while(ep->rbr.node)
    ep_remove(ep, rb_entry(ep->rbr.node, struct epitem, rbn));
  acquire(&ep->lock);
  ep->used = 0;
  ep_wake_locked(ep);
  release(&ep->lock);
  mutex_unlock(&ep->mtx);
}

// ---------------------------------------------------------------------------
// File lifetime hooks

// fileclose() calls this when f's last reference is gone and before f is
// torn down.  Removes f from every epoll instance that watches it.
void
eventpoll_release(struct file *f)
{
  for(;;){
    struct epitem *it;
    struct epoll *ep = 0;

    acquire(&ep_file_lock);
    if(ep_total_items == 0){
      release(&ep_file_lock);
      return;
    }
    for(it = ep_file_hash[file_bucket(f)]; it; it = it->hnext)
      if(it->file == f){
        ep = it->ep;                  // epolls[] is static: stays valid
        break;
      }
    release(&ep_file_lock);
    if(ep == 0)
      return;

    mutex_lock(&ep->mtx);
    it = ep_find_file(ep, f);
    if(it)
      ep_remove(ep, it);
    mutex_unlock(&ep->mtx);
  }
}

// A socket file got its connection (listen/connect).  A watch that was added
// before had no wait queue to go on: put it on the connection's now, and
// queue it once in case the connection became ready in between.
void
eventpoll_attach(struct file *f)
{
  for(int i = 0; i < NEPOLL; i++){
    struct epoll *ep = &epolls[i];
    struct rb_node *n;

    mutex_lock(&ep->mtx);
    for(n = rb_first(&ep->rbr); n; n = rb_next(n)){
      struct epitem *it = rb_entry(n, struct epitem, rbn);
      if(it->file != f)
        continue;
      ep_attach(it);
      acquire(&ep->lock);
      ep_queue_locked(ep, it);
      release(&ep->lock);
    }
    mutex_unlock(&ep->mtx);
  }
}

// ---------------------------------------------------------------------------
// System calls

int
epollctl(struct epoll *ep, int op, int fd, struct file *file,
         struct epoll_event *event)
{
  struct epitem *it;
  int r = 0;

  if(file == 0 || (op != EPOLL_CTL_DEL && event == 0))
    return -1;
  mutex_lock(&ep->mtx);
  if(!ep->used){
    mutex_unlock(&ep->mtx);
    return -1;
  }
  it = ep_find(ep, file, fd);
  if(op == EPOLL_CTL_ADD){
    if(it || (it = kmalloc(sizeof(*it))) == 0){
      r = -1;
    } else {
      memset(it, 0, sizeof(*it));
      it->ep = ep;
      it->file = file;
      it->fd = fd;
      it->events = event->events;
      it->data = event->data.u64;
      ep_rb_insert(ep, it);
      acquire(&ep_file_lock);
      file_link(it);
      ep_total_items++;
      release(&ep_file_lock);
      ep_attach(it);
      // Let the next epoll_wait() look at its current state once.
      acquire(&ep->lock);
      ep_queue_locked(ep, it);
      release(&ep->lock);
    }
  } else if(op == EPOLL_CTL_MOD){
    if(it == 0){
      r = -1;
    } else {
      it->events = event->events;
      it->data = event->data.u64;
      acquire(&ep->lock);
      ep_queue_locked(ep, it);
      release(&ep->lock);
    }
  } else if(op == EPOLL_CTL_DEL){
    if(it == 0)
      r = -1;
    else
      ep_remove(ep, it);
  } else {
    r = -1;
  }
  mutex_unlock(&ep->mtx);
  return r;
}

void
epoll_timer_tick(void)
{
  for(int i = 0; i < NEPOLL; i++){
    struct epoll *ep = &epolls[i];
    if(ep->timed_waiters == 0)       // racy peek; a miss costs one tick
      continue;
    acquire(&ep->lock);
    for(struct list_head *n = ep->wq.next; n != &ep->wq; n = n->next){
      struct ep_waiter *w = (struct ep_waiter*)
        ((char*)n - (uint64)&((struct ep_waiter*)0)->link);
      // Only the sleepers whose own time is up.
      if(w->timed && ticks - w->start >= w->timeout_ticks)
        wake_up_process(w->p, w);
    }
    release(&ep->lock);
  }
}

// Report ready items.  Sleeps on ep->wq until an item is queued, the timeout
// (rounded up to 100 ms ticks) expires, the process is killed, or the
// instance is closed.
int
epollwait(struct epoll *ep, uint64 address, int maxevents, int timeout_ms)
{
  struct epoll_event out[EP_BATCH];
  struct ep_waiter w;
  uint start, timeout_ticks, gen;
  int total = 0, nout = 0;

  if(maxevents <= 0 || timeout_ms < -1)
    return -1;
  start = ticks;
  timeout_ticks = timeout_ms < 0 ? 0 : (timeout_ms + 99) / 100;

  mutex_lock(&ep->mtx);
  if(!ep->used){
    mutex_unlock(&ep->mtx);
    return -1;
  }
  gen = ep->gen;

  for(;;){
    int budget;

    // Visit each item that was ready when we started at most once, so a
    // level-triggered item that goes straight back on the list cannot keep
    // us here.
    acquire(&ep->lock);
    budget = ep->nready;
    release(&ep->lock);
    while(budget-- > 0 && total < maxevents){
      struct epitem *it;
      int current;

      acquire(&ep->lock);
      if(list_empty(&ep->rdllist)){
        release(&ep->lock);
        break;
      }
      it = (struct epitem*)((char*)ep->rdllist.next -
                            (uint64)&((struct epitem*)0)->rdllink);
      ep_unqueue_locked(ep, it);
      release(&ep->lock);

      // ep->mtx keeps it, and therefore it->file, alive here.
      current = filepoll(it->file, it->events, 0);
      if(current){
        out[nout].events = current;
        out[nout].pad = 0;
        out[nout].data.u64 = it->data;
        nout++;
        total++;
        if(nout == EP_BATCH){
          if(copyout(myproc()->vm->pagetable,
                     address + (uint64)(total - nout) * sizeof(out[0]),
                     (char*)out, nout * sizeof(out[0])) < 0){
            mutex_unlock(&ep->mtx);
            return -1;
          }
          nout = 0;
        }
        if(!(it->events & EPOLLET)){
          acquire(&ep->lock);
          ep_queue_locked(ep, it);
          release(&ep->lock);
        }
      }
    }
    if(total > 0){
      if(nout && copyout(myproc()->vm->pagetable,
                         address + (uint64)(total - nout) * sizeof(out[0]),
                         (char*)out, nout * sizeof(out[0])) < 0)
        total = -1;
      mutex_unlock(&ep->mtx);
      return total;
    }
    if(timeout_ms == 0){
      mutex_unlock(&ep->mtx);
      return 0;
    }

    // Nothing ready: sleep without the mutex, so epoll_ctl() from another
    // thread and eventpoll_release() can proceed.
    mutex_unlock(&ep->mtx);
    acquire(&ep->lock);
    w.p = myproc();
    w.timed = timeout_ms > 0;
    w.start = start;
    w.timeout_ticks = timeout_ticks;
    list_add(&w.link, ep->wq.prev);    // before the tests below: no lost wake-up
    if(timeout_ms > 0)
      ep->timed_waiters++;
    int r = 1;                         // 1: look again
    for(;;){
      if(!ep->used || ep->gen != gen){
        r = -1;
        break;
      }
      if(ep->nready)
        break;
      if(myproc()->killed){
        r = -1;
        break;
      }
      if(timeout_ms > 0 && ticks - start >= timeout_ticks){
        r = 0;
        break;
      }
      sleep(&w, &ep->lock);
    }
    list_del(&w.link);
    if(timeout_ms > 0)
      ep->timed_waiters--;
    release(&ep->lock);
    if(r <= 0)
      return r;
    mutex_lock(&ep->mtx);
    if(!ep->used || ep->gen != gen){
      mutex_unlock(&ep->mtx);
      return -1;
    }
  }
}
