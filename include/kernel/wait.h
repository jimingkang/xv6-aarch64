#ifndef XV6_KERNEL_WAIT_H
#define XV6_KERNEL_WAIT_H

// Wait queues for poll() and epoll, after Linux include/linux/wait.h and
// poll.h.
//
// Whatever a file's f_op->poll() reports on -- a TCP connection, a pipe, a
// pty, an input device, an epoll instance -- owns a wait_queue_head.  When
// its state changes it calls wake_up_poll() on that head and knows nothing
// about who waits there.
//
// A waiter is a wait_queue_entry with a function.  poll() queues entries that
// wake the sleeping process and takes them off before it returns; epoll
// queues one per watch, for as long as the watch exists, that moves the watch
// onto its instance's ready list.
//
// f_op->poll(f, events, pt) puts the caller on the file's queue with
// poll_wait() and returns the events that are ready now.  It does both with
// the object's own lock held, so a change is either seen in the answer or
// comes after the entry is queued.  pt is 0 when the caller only asks.
//
// Locks: the object's lock, then head->lock, then what the entry's function
// takes (a poll() caller's own lock, or an epoll instance's ep->lock).
// add_wait_queue() and remove_wait_queue() take only head->lock.

#include <kernel/spinlock.h>
#include <kernel/page.h>          // struct list_head

struct file;
struct wait_queue_entry;

struct wait_queue_head {
  struct spinlock lock;
  struct list_head list;
};

struct wait_queue_entry {
  void (*func)(struct wait_queue_entry *);  // called with head->lock held
  void *private;
  struct wait_queue_head *head;             // 0 while not queued
  struct list_head link;
};

struct poll_table {
  void (*qproc)(struct file *, struct wait_queue_head *, struct poll_table *);
};

void init_waitqueue_head(struct wait_queue_head *);
void add_wait_queue(struct wait_queue_head *, struct wait_queue_entry *);
void remove_wait_queue(struct wait_queue_entry *);
void wake_up_poll(struct wait_queue_head *);

static inline void
poll_wait(struct file *f, struct wait_queue_head *wq, struct poll_table *pt)
{
  if(pt && pt->qproc && wq)
    pt->qproc(f, wq, pt);
}

#endif
