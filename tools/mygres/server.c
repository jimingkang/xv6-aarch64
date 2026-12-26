// mygres as a server on the development machine, for tests:
// ordinary files in the current directory instead of ext2, host sockets and
// pipes instead of xv6's semaphores.
//   server init | server PORT | server passwd USER < password
//   server check      after a crash: recover and check everything
//   server cluster NODE HOST:PORT ...   as 'mygres cluster'
#include <sys/stat.h>
#include "engine.c"
#undef open
#undef close
#undef fstat
#undef pread
#undef pwrite
#undef fsync
#undef ftruncate
#undef unlink
#undef rename
#undef mkdir
#undef stat
#undef main
#include <sys/socket.h>
#include <time.h>
#include <netinet/in.h>
#include <arpa/inet.h>

static int port;

void host_print(const char *m) { fputs(m, stdout); fflush(stdout); }
int x_rename(const char *a, const char *b) { return rename(a, b); }
int getrandom(void *p, int n) { arc4random_buf(p, n); return n; }
int x_open(const char *p, int flags, ...) { return open(p, flags, 0600); }
int x_close(int fd) { return close(fd); }
int x_fstat(int fd, struct xv6_stat *s) { off_t n = lseek(fd, 0, SEEK_END); s->size = n; return n < 0 ? -1 : 0; }
long x_pread(int fd, void *b, long n, uint64 off) { return pread(fd, b, n, off); }
long x_pwrite(int fd, const void *b, long n, uint64 off) { return pwrite(fd, b, n, off); }
int x_fsync(int fd) { return fsync(fd); }
int x_ftruncate(int fd, uint64 n) { return ftruncate(fd, n); }
int x_unlink(const char *p) { return unlink(p); }
int x_mkdir(const char *p) { return p[0] == '.' ? mkdir(p, 0700) : 0; }
uint64 clock_us(void) { struct timespec t; clock_gettime(CLOCK_MONOTONIC, &t); return t.tv_sec * 1000000UL + t.tv_nsec / 1000; }

static int pipes[256][2];
int
sync_create(int a, int b)
{
  (void)a; (void)b;
  for(int i = 1; i < 256; i++)
    if(!pipes[i][0]){
      if(pipe(pipes[i]) < 0)
        return -1;
      // A semaphore that nobody waits on must not block those who signal it.
      fcntl(pipes[i][1], F_SETFL, O_NONBLOCK);
      return i;
    }
  return -1;
}
int sync_wait(int h) { char c; return read(pipes[h][0], &c, 1) == 1 ? 0 : -1; }
int sync_signal(int h, int n) { (void)n; write(pipes[h][1], "x", 1); return 0; }
int sync_destroy(int h) { close(pipes[h][0]); close(pipes[h][1]); pipes[h][0] = 0; return 0; }

int
socket_listen(int wanted, int backlog)
{
  // The SQL port of the test is not 5432; the cluster port is what is asked for.
  struct sockaddr_in a = { .sin_family = AF_INET,
                           .sin_port = htons(wanted == 5432 ? port : wanted),
                           .sin_addr = { htonl(INADDR_LOOPBACK) } };
  int fd = socket(AF_INET, SOCK_STREAM, 0), on = 1;
  setsockopt(fd, SOL_SOCKET, SO_REUSEADDR, &on, sizeof(on));
  return bind(fd, (struct sockaddr *)&a, sizeof(a)) < 0 || listen(fd, backlog) < 0 ? -1 : fd;
}
int socket_accept(int fd) { return accept(fd, 0, 0); }

int
cluster_dial(char *host, int to)
{
  struct sockaddr_in a = { .sin_family = AF_INET, .sin_port = htons(to),
                           .sin_addr = { inet_addr(host) } };
  int fd = socket(AF_INET, SOCK_STREAM, 0);
  if(connect(fd, (struct sockaddr *)&a, sizeof(a)) < 0){
    close(fd);
    return -1;
  }
  return fd;
}

int
main(int argc, char **argv)
{
  signal(SIGPIPE, SIG_IGN);
  if(argc < 2)
    return 2;
  if(strcmp(argv[1], "init") == 0)
    return initialize_database() < 0;
  if(strcmp(argv[1], "passwd") == 0 && argc == 3)
    return change_password(argv[2]) < 0;
  if(strcmp(argv[1], "dropuser") == 0 && argc == 3)
    return auth_drop_user(argv[2]) < 0;
  if(strcmp(argv[1], "cluster") == 0 && argc > 3)
    return cluster_configure(atoi(argv[2]), argc - 3, argv + 3) < 0;
  if(strcmp(argv[1], "check") == 0){
    static struct database db;
    return start_database(&db, 1) < 0 || check_database(&db) < 0;
  }
  port = atoi(argv[1]);
  return run_postmaster(MAX_WORKERS) < 0;
}
