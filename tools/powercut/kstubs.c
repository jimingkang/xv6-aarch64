// The few kernel services that ext2.c, xjournal.c and bio.c need, on a host.
// Everything runs in one thread, so locks only have to exist.
#include <kernel/types.h>
#include <kernel/param.h>
#include <kernel/spinlock.h>
#include <kernel/sleeplock.h>
#include <kernel/fs.h>
#include <kernel/buf.h>
#include <kernel/file.h>
#include <kernel/vfs.h>
#include <kernel/blkdev.h>
#include <stdarg.h>
#include "card.h"

#define HOME_DEV 5
#define LOG_DEV  4

void *malloc(unsigned long);
void free(void *);
int vsnprintf(char *, unsigned long, const char *, va_list);

static struct fs_type *fstype;
static struct super_block super;
static int (*put_super)(struct super_block *);
static int mounted;
static struct blkdev card, home, logpart;

void *k_memset(void *d, int c, uint n) { uchar *p = d; while(n--) *p++ = c; return d; }
void *k_memmove(void *d, const void *s, uint n) { return __builtin_memmove(d, s, (unsigned long)n); }
int k_strlen(const char *s) { int n = 0; while(s[n]) n++; return n; }
int k_strncmp(const char *a, const char *b, uint n)
{
  for(; n && *a && *a == *b; n--) a++, b++;
  return n ? (uchar)*a - (uchar)*b : 0;
}
char *safestrcpy(char *s, const char *t, int n)
{
  char *o = s;
  if(n <= 0) return o;
  while(--n > 0 && (*s++ = *t++) != 0) ;
  *s = 0;
  return o;
}
void k_printf(const char *f, ...)
{
  char b[512];
  va_list ap;
  va_start(ap, f); vsnprintf(b, sizeof(b), f, ap); va_end(ap);
  card_log(b);
}
void panic(char *s) { card_panic(s); }

void initlock(struct spinlock *l, char *n) { (void)l; (void)n; }
void acquire(struct spinlock *l) { (void)l; }
void release(struct spinlock *l) { (void)l; }
void initsleeplock(struct sleeplock *l, char *n) { (void)l; (void)n; }
void acquiresleep(struct sleeplock *l) { (void)l; }
void releasesleep(struct sleeplock *l) { (void)l; }
int holdingsleep(struct sleeplock *l) { (void)l; return 1; }

void *kalloc(void) { return malloc(4096); }
void kfree(void *p) { free(p); }
int either_copyin(void *d, int u, uint64 s, uint64 n) { (void)u; __builtin_memmove(d, (void*)s, n); return 0; }
int either_copyout(int u, uint64 d, void *s, uint64 n) { (void)u; __builtin_memmove((void*)d, s, n); return 0; }

// Block devices.  Like blk_rw() with the SD host driver: sector by sector, and
// the first error ends the request.
static int
part_rw(struct blkdev *bd, uint32 sector, uchar *data, uint32 count, int write)
{
  for(uint32 i = 0; i < count; i++)
    if(card_rw(bd->start + sector + i, data + i * 512, write) < 0)
      return -1;
  return 0;
}
int blk_rw(struct buf *b, int write)
{
  uint32 n = home.bsize / 512;
  return part_rw(&home, b->blockno * n, b->data, n, write);
}
int sdflush(void) { return card_flush(); }
struct blkdev *blkdev_get(int dev) { return dev == HOME_DEV ? &home : 0; }
struct blkdev *blkdev_at(int i) { (void)i; return 0; }
uint32 blkdev_bsize(uint dev) { (void)dev; return home.bsize; }
int blkdev_set_bsize(uint dev, uint32 n) { (void)dev; home.bsize = n; return 0; }
int rootdev_dev(void) { return card_is_root ? HOME_DEV : 1; }
struct blkdev *rootdev_xv6_part(void) { return &logpart; }
int lookup_bdev(char *s) { (void)s; return HOME_DEV; }

// VFS
int register_filesystem(struct fs_type *t) { fstype = t; return 0; }
struct super_block *getsuper(uint dev) { return mounted && dev == HOME_DEV ? &super : 0; }
int  fs_super_register(int dev, char *type, struct inode_ops *iop,
                       uint rootino, int readonly, int logged,
                       int pathbased, void *priv)
{
  super.dev = dev; super.priv = priv; mounted = 1;
  return 0;
}
int fs_super_set_put_super(int dev, int (*f)(struct super_block *)) { (void)dev; put_super = f; return 0; }
int generic_file_fread(struct file *f, int u, uint64 a, int n) { (void)f; (void)u; (void)a; (void)n; return -1; }
int generic_file_fwrite(struct file *f, int u, uint64 a, int n) { (void)f; (void)u; (void)a; (void)n; return -1; }
int generic_file_poll(struct file *f, int e) { (void)f; (void)e; return 0; }
int  vfs_dir_read(struct inode *dp, int user_dst, uint64 dst, uint64 off,
                  uint n, int (*readdir)(struct inode*, int, char*, uint*))
{
  return -1;
}
struct inode *iget(uint d, uint i) { (void)d; (void)i; return 0; }
void ilock(struct inode *i) { (void)i; }
void iunlock(struct inode *i) { (void)i; }
void iput(struct inode *i) { (void)i; }
void iunlockput(struct inode *i) { (void)i; }

void binit(void);
void ext2init(void);

int
kfs_mount(void)
{
  uint32 jstart = FSSIZE * (BSIZE / 512);
  card.used = 1;
  home = (struct blkdev){ .used = 1, .dev = HOME_DEV, .start = FS_LBA,
    .nsect = FS_SECTORS, .bsize = 512, .rw = part_rw, .disk = &card, .partno = 3 };
  // The journal is at sector jstart of its partition; wrap that to LOG_LBA.
  logpart = (struct blkdev){ .used = 1, .dev = LOG_DEV, .start = LOG_LBA - jstart,
    .nsect = jstart + LOG_SECTORS, .bsize = 512, .rw = part_rw, .disk = &card, .partno = 2 };
  binit();
  ext2init();
  return fstype->fill_super(HOME_DEV, 0);
}

int kfs_unmount(void) { return put_super(&super); }
