#include <uapi/types.h>
#include <uapi/stat.h>
#include "user/user.h"
#include <fcntl.h>
#include <sys/mman.h>

// Page cache shared by read()/write() and mmap() (kernel/mm/mmap.c):
// write() is seen through an existing mapping, stores through a shared
// mapping are seen by read() before any msync, truncate and unlink drop
// stale pages, and a private mapping follows the file until it stores.
//   pcachetest          run everything; prints "pcachetest: OK"

#define PG 4096
#define F "pcache.dat"
#define NPG 3

static int failures;
static char buf[NPG * PG];

static void
check(int ok, char *what)
{
  if(!ok){
    printf("pcachetest: FAIL %s\n", what);
    failures++;
  }
}

static char
pat(int i, int gen)
{
  return 'a' + (i / 7 + gen) % 26;
}

static int
make_file(int gen)
{
  int fd = open(F, O_CREATE | O_RDWR | O_TRUNC);
  if(fd < 0)
    return -1;
  for(int i = 0; i < NPG * PG; i++)
    buf[i] = pat(i, gen);
  if(write(fd, buf, NPG * PG) != NPG * PG){
    close(fd);
    return -1;
  }
  return fd;
}

static int
file_matches(int fd, int gen, int len)
{
  memset(buf, 0, sizeof(buf));
  if(pread(fd, buf, len, 0) != len)
    return 0;
  for(int i = 0; i < len; i++)
    if(buf[i] != pat(i, gen))
      return 0;
  return 1;
}

int
main(int argc, char *argv[])
{
  int fd = make_file(0);
  check(fd >= 0, "create");
  if(fd < 0)
    exit(1);

  // read() twice: the first fills the cache, the second hits it.
  check(file_matches(fd, 0, NPG * PG), "read after write (fill)");
  check(file_matches(fd, 0, NPG * PG), "read again (hit)");

  // write() is visible through a mapping made before it.
  char *m = mmap(0, NPG * PG, PROT_READ | PROT_WRITE, MAP_SHARED, fd, 0);
  check(m != (char *)-1, "mmap shared");
  check(m[0] == pat(0, 0) && m[PG + 5] == pat(PG + 5, 0), "mapping content");
  check(pwrite(fd, "XYZ", 3, PG + 5) == 3, "pwrite");
  check(m[PG + 5] == 'X' && m[PG + 7] == 'Z', "write() seen by mapping");

  // A store through the shared mapping is seen by read() at once.
  m[2 * PG + 10] = '!';
  char c = 0;
  check(pread(fd, &c, 1, 2 * PG + 10) == 1 && c == '!', "store seen by read()");
  check(munmap(m, NPG * PG) == 0, "munmap");
  memset(buf, 0, sizeof(buf));
  check(pread(fd, buf, NPG * PG, 0) == NPG * PG && buf[PG + 6] == 'Y' &&
        buf[2 * PG + 10] == '!' && buf[0] == pat(0, 0), "file after munmap");

  // A private mapping follows write() until it stores, then keeps its copy.
  char *pm = mmap(0, PG, PROT_READ | PROT_WRITE, MAP_PRIVATE, fd, 0);
  check(pm != (char *)-1, "mmap private");
  check(pm[3] == pat(3, 0), "private read");
  check(pwrite(fd, "Q", 1, 3) == 1 && pm[3] == 'Q', "private sees write() before store");
  pm[4] = 'P';
  check(pwrite(fd, "R", 1, 3) == 1 && pm[3] == 'Q', "private keeps copy after store");
  check(pread(fd, &c, 1, 4) == 1 && c == pat(4, 0), "private store not in file");
  munmap(pm, PG);

  // Truncate: bytes past the new end are gone, a regrown tail reads zeros.
  check(ftruncate(fd, PG + 100) == 0, "ftruncate");
  check(pread(fd, buf, NPG * PG, 0) == PG + 100, "short read after truncate");
  check(ftruncate(fd, 2 * PG) == 0, "ftruncate grow");
  memset(buf, 'x', sizeof(buf));
  check(pread(fd, buf, 2 * PG, 0) == 2 * PG && buf[PG + 99] == pat(PG + 99, 0) &&
        buf[PG + 100] == 0 && buf[2 * PG - 1] == 0, "regrown tail is zeros");
  close(fd);

  // Unlink and recreate: the new file (maybe the same inode number) must not
  // see the old file's cached pages.
  check(unlink(F) == 0, "unlink");
  fd = make_file(5);
  // A store that faults in a page nothing has read yet: the kernel reads it
  // into the page cache and copies it (Linux do_cow_fault).  The copy holds
  // the file's bytes, and neither the store nor a later write() crosses over.
  pm = mmap(0, PG, PROT_READ | PROT_WRITE, MAP_PRIVATE, fd, 2 * PG);
  check(pm != (char *)-1, "mmap private (store first)");
  pm[0] = '#';
  check(pm[0] == '#' && pm[1] == pat(2 * PG + 1, 5) && pm[PG - 1] == pat(3 * PG - 1, 5),
        "store-first private copy");
  check(pwrite(fd, "W", 1, 2 * PG + 1) == 1 && pm[1] == pat(2 * PG + 1, 5),
        "store-first copy ignores write()");
  c = pat(2 * PG + 1, 5);
  check(pwrite(fd, &c, 1, 2 * PG + 1) == 1, "restore byte");
  munmap(pm, PG);
  check(fd >= 0 && file_matches(fd, 5, NPG * PG), "recreated file content");
  close(fd);

  // O_TRUNC then a short write: no stale bytes past the new end.
  fd = open(F, O_RDWR | O_TRUNC);
  check(fd >= 0 && write(fd, "hi", 2) == 2, "O_TRUNC write");
  check(pread(fd, buf, PG, 0) == 2 && buf[0] == 'h', "O_TRUNC read");
  close(fd);
  unlink(F);

  if(failures == 0)
    printf("pcachetest: OK\n");
  exit(failures != 0);
}
