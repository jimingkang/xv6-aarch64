// Host replacement for xv6's user.h: file calls go to the kernel's ext2 code.
#include <uapi/ext2.h>
struct xv6_stat { uint64 size; };
int  x_open(const char *path, int flags, ...);
int  x_close(int fd);
int  x_fstat(int fd, struct xv6_stat *st);
long x_pread(int fd, void *b, long n, uint64 off);
long x_pwrite(int fd, const void *b, long n, uint64 off);
int  x_fsync(int fd);
int  x_ftruncate(int fd, uint64 size);
int  x_unlink(const char *path);
int  x_rename(const char *from, const char *to);
int  getrandom(void *, int);
int  x_mkdir(const char *path);
#undef O_CREATE
#define O_CREATE O_CREAT
#define stat xv6_stat
#define open x_open
#define close x_close
#define fstat x_fstat
#define pread x_pread
#define pwrite x_pwrite
#define fsync x_fsync
#define ftruncate x_ftruncate
#define unlink x_unlink
#define rename x_rename
#define mkdir x_mkdir
#define wait(p) wait((int*)(p))
#define kill(p) kill(p, 9)
#define gets(b, n) fgets(b, n, stdin)
// format_text() of the engine knows xv6's %l.
#define printf(...) do { char line_[256]; \
    format_text(line_, sizeof(line_), __VA_ARGS__); host_print(line_); } while(0)
#define main mygres_main
void host_print(const char *);
uint64 clock_us(void);
int sync_create(int, int);
int sync_wait(int);
int sync_signal(int, int);
int sync_destroy(int);
int socket_listen(int, int);
int socket_accept(int);
