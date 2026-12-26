#ifndef XV6_KERNEL_EPOLL_H
#define XV6_KERNEL_EPOLL_H

#include <uapi/epoll.h>

#define NEPOLL 16

struct epoll;

// poll() with a timeout sleeps on this.  The clock wakes it every tick, and
// every epollnotify_*() as soon as something happens on a socket, a pty or a
// pipe, so that it need not wait for the tick (100 ms) to see it.
// (epoll_wait() sleeps on its own instance.)
extern char poll_wait;
extern volatile uint poll_events;   // counts them: one between looking and sleeping

#endif
