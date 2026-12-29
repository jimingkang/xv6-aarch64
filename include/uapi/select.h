#ifndef _UAPI_SELECT_H
#define _UAPI_SELECT_H

// select(): one bit per descriptor number.  A process has NOFILE (64)
// descriptors, so one word holds a whole set.
#define FD_SETSIZE 64

typedef struct fd_set {
  unsigned long fds_bits[1];
} fd_set;

#define FD_ZERO(s)      ((s)->fds_bits[0] = 0)
#define FD_SET(fd, s)   ((s)->fds_bits[0] |= 1UL << (fd))
#define FD_CLR(fd, s)   ((s)->fds_bits[0] &= ~(1UL << (fd)))
#define FD_ISSET(fd, s) (((s)->fds_bits[0] >> (fd)) & 1)

struct timeval {
  long tv_sec;
  long tv_usec;
};

#endif
