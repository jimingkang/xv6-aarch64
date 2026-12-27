#ifndef XV6_KERNEL_EPOLL_H
#define XV6_KERNEL_EPOLL_H

#include <uapi/epoll.h>

#define NEPOLL 16

struct epoll;

// poll() and epoll_wait() with a timeout sleep on this.  The clock wakes them
// every tick, and a socket or pty as soon as something happens on it, so that
// they need not wait for the tick (100 ms) to see it.
extern char poll_wait;
extern volatile uint poll_events;   // counts them: one between looking and sleeping

#endif
