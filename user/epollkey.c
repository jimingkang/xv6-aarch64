// epollkey: wait for the keyboard and the mouse with one epoll_wait().
//
//   epollkey [device ...]      default: /dev/input/event0 /dev/input/event1
//
// The input counterpart of epollweb: the same three calls (epoll_create,
// epoll_ctl, epoll_wait), but what arrives is a key instead of a TCP segment.
// Each line printed is one input_event; a whole frame (the events of one USB
// report, ended by EV_SYN) arrives in a single read().  Esc quits.
#include <uapi/types.h>
#include <uapi/epoll.h>
#include "user/user.h"
#include <fcntl.h>

#define EV_SYN  0
#define EV_KEY  1
#define KEY_ESC 1

struct input_event {
  uint16 type;
  uint16 code;
  int value;
};

static void
watch(int epfd, int fd)
{
  struct epoll_event ev;

  ev.events = EPOLLIN;
  ev.pad = 0;
  ev.data.u64 = 0;
  ev.data.fd = fd;
  if(epoll_ctl(epfd, EPOLL_CTL_ADD, fd, &ev) < 0){
    printf("epollkey: epoll_ctl(ADD, %d) failed\n", fd);
    exit(1);
  }
}

int
main(int argc, char **argv)
{
  static char *defaults[] = { "/dev/input/event0", "/dev/input/event1" };
  char **path = argc > 1 ? argv + 1 : defaults;
  int npath = argc > 1 ? argc - 1 : 2;
  struct epoll_event events[8];
  struct input_event in[16];
  int watched = 0;

  int epfd = epoll_create();
  if(epfd < 0){
    printf("epollkey: epoll_create failed\n");
    exit(1);
  }
  for(int i = 0; i < npath; i++){
    int fd = open(path[i], O_RDONLY | O_NONBLOCK);
    if(fd < 0){
      printf("epollkey: no %s\n", path[i]);
      continue;
    }
    watch(epfd, fd);
    printf("epollkey: fd %d = %s\n", fd, path[i]);
    watched++;
  }
  if(watched == 0)
    exit(1);

  for(;;){
    int n = epoll_wait(epfd, events, 8, -1);
    if(n < 0)
      break;
    for(int i = 0; i < n; i++){
      int fd = events[i].data.fd;
      int len = read(fd, in, sizeof(in));
      if(len <= 0){
        // Unplugged: the device reports EPOLLERR and read() fails.
        printf("epollkey: fd %d gone\n", fd);
        epoll_ctl(epfd, EPOLL_CTL_DEL, fd, 0);
        close(fd);
        if(--watched == 0)
          exit(0);
        continue;
      }
      for(int j = 0; j < len / (int)sizeof(in[0]); j++){
        printf("fd %d: type %d code %d value %d\n",
               fd, in[j].type, in[j].code, in[j].value);
        if(in[j].type == EV_KEY && in[j].code == KEY_ESC && in[j].value == 0)
          exit(0);
      }
    }
  }
  exit(0);
}
