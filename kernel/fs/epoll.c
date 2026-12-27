// epoll, organised like Linux fs/eventpoll.c.
//
// Each epoll instance keeps its watched (file, fd) pairs in a red-black tree
// (ep->rbr), so EPOLL_CTL_* lookups are O(log n) and there is no per-instance
// watch limit.  A watch is a heap-allocated struct epitem.
//
// Readiness is pushed, not scanned.  Every epitem is also hashed by its event
// source -- the struct file for pipes and devices, the TCP handle for sockets,
// the (pty, end) pair for ptys -- and a driver that changes a source's state
// calls epollnotify_*(), which visits only the epitems of that source and
// moves them onto their instance's ready list (ep->rdllist).  epoll_wait()
// takes items off the ready list, asks the file's f_op->poll() for the
// current state and reports it; a level-triggered item that is still ready
// goes back on the list, an edge-triggered one waits for the next notify.
//
// An epitem holds no reference to its file.  When a file's last reference
// goes away, fileclose() calls eventpoll_release(), which unlinks the file
// from every instance before the file is torn down -- Linux semantics: close()
// of the last descriptor removes the watch, and a registered pipe end that is
// closed really closes.
//
// Locks, outermost first:
//   ep->mtx       mutex.  The tree, the items' fields, and the lifetime of
//                 items: held by epoll_ctl, by epoll_wait while it polls
//                 files and copies events out, by eventpoll_release.
//   ep_src_lock   spinlock.  The source hash.  Notifiers take it in any
//                 context, possibly with their own source lock held.
//   ep->lock      spinlock.  The ready list, nready, timed_waiters, used.
//                 epoll_wait sleeps on ep with it.
// f_op->poll() is always called with only ep->mtx held, so a notifier that
// holds its source lock (e.g. a TCP connection's lock) never inverts against
// the poll path, which takes that source lock.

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

#define EP_HASH  64     // source hash buckets
#define EP_BATCH 16     // events copied out per copyout()

enum { EPS_FILE = 1, EPS_SOCKET, EPS_PTY };

struct epitem {
  struct rb_node rbn;           // ep->rbr, ordered by (file, fd)
  struct list_head rdllink;     // ep->rdllist while on_ready
  int on_ready;
  struct epitem *hnext;         // source hash chain
  struct epitem **hpprev;
  int srctype;                  // EPS_*: what epollnotify_*() names it by
  uint64 srcval;
  struct epoll *ep;
  struct file *file;            // not a reference; see eventpoll_release()
  int fd;
  uint32 events;
  uint64 data;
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
  int timed_waiters;            // epoll_wait()s with a timeout asleep here
};

static struct epoll epolls[NEPOLL];
static struct spinlock epoll_table_lock;
static struct spinlock ep_src_lock;
static struct epitem *ep_src_hash[EP_HASH];
static int ep_total_items;      // under ep_src_lock; fast path for fileclose

extern uint ticks;

// ---------------------------------------------------------------------------
// Event sources

static void
src_key(struct file *f, int *type, uint64 *val)
{
  if(f->type == FD_SOCKET){
    *type = EPS_SOCKET;
    *val = (uint)f->socket;
  } else if(f->type == FD_PTY){
    *type = EPS_PTY;
    *val = (uint64)f->pty | (f->pty_master ? 1 : 0);
  } else {
    *type = EPS_FILE;
    *val = (uint64)f;
  }
}

static int
src_bucket(uint64 val)
{
  val ^= val >> 17;
  val ^= val >> 7;
  return val % EP_HASH;
}

static void
src_link(struct epitem *it)
{
  struct epitem **head = &ep_src_hash[src_bucket(it->srcval)];

  it->hnext = *head;
  if(*head)
    (*head)->hpprev = &it->hnext;
  it->hpprev = head;
  *head = it;
}

static void
src_unlink(struct epitem *it)
{
  *it->hpprev = it->hnext;
  if(it->hnext)
    it->hnext->hpprev = it->hpprev;
  it->hnext = 0;
  it->hpprev = 0;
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
  wakeup(ep);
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

// poll() with a timeout sleeps on poll_wait (sys_poll); poll_events counts
// the changes, so that one between its look and its sleep is not lost.
char poll_wait;
volatile uint poll_events;

static void
ep_notify(int type, uint64 val)
{
  struct epitem *it;

  poll_events++;
  wakeup(&poll_wait);
  acquire(&ep_src_lock);
  for(it = ep_src_hash[src_bucket(val)]; it; it = it->hnext){
    if(it->srctype != type || it->srcval != val)
      continue;
    acquire(&it->ep->lock);
    ep_queue_locked(it->ep, it);
    release(&it->ep->lock);
  }
  release(&ep_src_lock);
}

void
epollnotify_socket(int handle)
{
  ep_notify(EPS_SOCKET, (uint)handle);
}

void
epollnotify_pty(struct pty *pty, int master)
{
  ep_notify(EPS_PTY, (uint64)pty | (master ? 1 : 0));
}

// file is only a key here: it is never dereferenced, so a caller may pass a
// pointer it no longer holds a reference to.
void
epollnotify_file(struct file *file)
{
  if(file)
    ep_notify(EPS_FILE, (uint64)file);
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

// Unlink it from the source hash, the ready list and the tree, and free it.
static void
ep_remove(struct epoll *ep, struct epitem *it)
{
  acquire(&ep_src_lock);
  src_unlink(it);
  ep_total_items--;
  release(&ep_src_lock);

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
epoll_file_poll(struct file *f, int events)
{
  int ready = 0;
  struct epoll *ep = f->epoll;

  acquire(&ep->lock);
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
  initlock(&ep_src_lock, "epoll sources");
  for(int i = 0; i < NEPOLL; i++){
    initlock(&epolls[i].lock, "epoll");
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
  wakeup(ep);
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
    int type;
    uint64 val;

    acquire(&ep_src_lock);
    if(ep_total_items == 0){
      release(&ep_src_lock);
      return;
    }
    src_key(f, &type, &val);
    for(it = ep_src_hash[src_bucket(val)]; it; it = it->hnext)
      if(it->file == f){
        ep = it->ep;                  // epolls[] is static: stays valid
        break;
      }
    release(&ep_src_lock);
    if(ep == 0)
      return;

    mutex_lock(&ep->mtx);
    it = ep_find_file(ep, f);
    if(it)
      ep_remove(ep, it);
    mutex_unlock(&ep->mtx);
  }
}

// A socket file got its TCP handle (listen/connect): its epitems are hashed
// under the old handle, so move them, and queue them in case the event that
// made the socket ready came before the new key was in place.
void
eventpoll_rekey(struct file *f)
{
  int type;
  uint64 val;

  acquire(&ep_src_lock);
  if(ep_total_items){
    src_key(f, &type, &val);
    for(int b = 0; b < EP_HASH; b++){
      struct epitem *it = ep_src_hash[b], *next;
      for(; it; it = next){
        next = it->hnext;
        if(it->file != f)
          continue;
        if(it->srctype != type || it->srcval != val){
          src_unlink(it);
          it->srctype = type;
          it->srcval = val;
          src_link(it);
        }
        acquire(&it->ep->lock);
        ep_queue_locked(it->ep, it);
        release(&it->ep->lock);
      }
    }
  }
  release(&ep_src_lock);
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
      acquire(&ep_src_lock);
      src_key(file, &it->srctype, &it->srcval);
      src_link(it);
      ep_total_items++;
      release(&ep_src_lock);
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
    if(ep->timed_waiters)
      wakeup(ep);
    release(&ep->lock);
  }
}

// Report ready items.  Sleeps on ep until an item is queued, the timeout
// (rounded up to 100 ms ticks) expires, the process is killed, or the
// instance is closed.
int
epollwait(struct epoll *ep, uint64 address, int maxevents, int timeout_ms)
{
  struct epoll_event out[EP_BATCH];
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
      current = filepoll(it->file, it->events);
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
      sleep(ep, &ep->lock);
    }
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
