// Host replacement for xv6's <uapi/types.h>, used to build user/mygres/main.c.
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>
#include <fcntl.h>
#include <errno.h>
#include <sched.h>
#include <signal.h>
#include <sys/mman.h>
#include <sys/wait.h>
typedef unsigned int uint;
typedef uint8_t uint8;
typedef uint32_t uint32;
typedef uint16_t uint16;
typedef unsigned long uint64;
typedef unsigned char uchar;
