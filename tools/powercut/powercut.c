// Sector-level power-cut test for ext2 + xjournal + mygres.
//
// The kernel's own ext2.c, xjournal.c and bio.c and mygres' own engine run on
// a simulated card that records every sector write and flush.  For each point
// in that record the card is rebuilt as a power cut would have left it, then
// mounted again (journal replay), checked with e2fsck, and compared with what
// had been acknowledged by then.
//
//   powercut WORKLOAD FAULT IMAGE     WORKLOAD: db | dbbig | dbrow | dbfull | fs
//                                     FAULT: none | err | rooterr
// none     cut at every write.  Two cards per point: all writes so far landed,
//          and a random part of those since the last flush landed.  Recovery is
//          itself cut at a random write, and must then succeed.
// err      additionally, writes fail for a while from some sector on.  They
//          may or may not have reached the card.  Cuts are sampled.
// rooterr  the same with ext2 as root, where a failed home write panics.
#include "engine.c"
#undef printf
#undef open
#undef close
#undef unlink
#undef rename
#undef mkdir
#undef fsync
#undef ftruncate
#undef pwrite
#undef wait
#undef kill
#undef main
#undef stat
#include <time.h>
#ifdef __APPLE__
#define HOST_MKDIR "_mkdir"
#else
#define HOST_MKDIR "mkdir"
#endif
#include <stdarg.h>
#include "card.h"

int ext2open(char *, uint64 *);
void ext2release(int, uint64);
int ext2createfile(char *);
int ext2truncino(int, uint64, uint64);
int ext2readino(int, uint64, uint64, void *, int);
int ext2writeino(int, uint64, uint64, int, uint64, int);
int ext2statino(int, uint64, uint *, unsigned short *, uint64 *);
int ext2fsync(int);
int ext2unlink(char *);
int ext2mkdir(char *);
int ext2rename(char *, char *);
int ext2readdir(char *, int, struct ext2_user_dirent *);
int ext2truncatefile(char *, uint64);
int ext2writefile(char *, void *, uint64, int, uint64, int);
#define DEV 5

int host_mkdir(const char *, unsigned short) __asm(HOST_MKDIR);

// ---- the card ----

enum { E_WRITE, E_FLUSH, E_START, E_ACK, E_FAIL, E_UNKNOWN };
struct event { int type; uint lba; uint64 value; };
#define MAXEV 120000
struct trace { int n, writes, full; struct event ev[MAXEV]; uchar data[MAXEV][512]; };

static uchar card[CARD_SECTORS][512];
static struct trace *trace;          // records when set
int card_is_root;
static int verbose;
static int err_at, err_len, err_lands, io_ops;   // injected write errors
static char lastlog[600];

static void
event(int type, uint lba, uint64 v, const void *data)
{
  if(!trace) return;
  if(trace->n >= MAXEV){ trace->full = 1; return; }
  if(data) memcpy(trace->data[trace->n], data, 512), trace->writes++;
  trace->ev[trace->n] = (struct event){ type, lba, v };
  __sync_synchronize();
  trace->n++;
}

int
card_rw(unsigned lba, void *buf, int write)
{
  if(lba >= CARD_SECTORS) card_panic("lba out of range");
  if(!write){ memcpy(buf, card[lba], 512); return 0; }
  int bad = 0;
  if(err_at){
    io_ops++;
    bad = io_ops >= err_at && io_ops < err_at + err_len;
  }
  if(!bad || err_lands){
    memcpy(card[lba], buf, 512);
    event(E_WRITE, lba, 0, buf);
  }
  return bad ? -1 : 0;
}

int card_flush(void) { event(E_FLUSH, 0, 0, 0); return 0; }
void card_log(const char *m)
{
  if(strstr(m, "journal")) snprintf(lastlog, sizeof(lastlog), "%s", m);
  if(verbose) fputs(m, stderr);
}
void card_panic(const char *m) { if(verbose) fprintf(stderr, "panic: %s\n", m); _exit(88); }

// ---- file calls of the engine ----

static char lastprint[200];         // why the database does not start
void host_print(const char *m) { size_t n = strlen(lastprint); snprintf(lastprint + n, sizeof(lastprint) - n, "%s", m); if(verbose) fputs(m, stderr); }

static struct { int used; uint64 h; } fds[64];
int x_open(const char *p, int flags, ...)
{
  uint64 h;
  if(ext2open((char*)p, &h) < 0)
    if(!(flags & O_CREAT) || ext2createfile((char*)p) < 0 || ext2open((char*)p, &h) < 0)
      return -1;
  if((flags & O_TRUNC) && ext2truncino(DEV, h, 0) < 0){ ext2release(DEV, h); return -1; }
  for(int i = 0; i < 64; i++)
    if(!fds[i].used){ fds[i].used = 1; fds[i].h = h; return i; }
  return -1;
}
int x_close(int fd) { ext2release(DEV, fds[fd].h); fds[fd].used = 0; return 0; }
int x_fstat(int fd, struct xv6_stat *s) { uint i; unsigned short m; return ext2statino(DEV, fds[fd].h, &i, &m, &s->size); }
long x_pread(int fd, void *b, long n, uint64 off)
{
  long done = 0;                     // e2_read() reads page by page
  while(done < n){
    int want = n - done > 4096 ? 4096 : n - done;
    int r = ext2readino(DEV, fds[fd].h, off + done, (char*)b + done, want);
    if(r <= 0) break;
    done += r;
    if(r < want) break;
  }
  return done;
}
long x_pwrite(int fd, const void *b, long n, uint64 off)
{
  long i = 0;                        // file_write_at()
  if(n > 0){ int r = ext2writeino(DEV, fds[fd].h, off, 0, (uint64)b, n); if(r > 0) i = r; }
  return i == n ? n : -1;
}
int x_fsync(int fd) { (void)fd; return ext2fsync(DEV); }
int x_ftruncate(int fd, uint64 n) { return ext2truncino(DEV, fds[fd].h, n); }
int x_unlink(const char *p) { return ext2unlink((char*)p); }
int x_rename(const char *a, const char *b) { return ext2rename((char*)a, (char*)b); }
int getrandom(void *p, int n) { arc4random_buf(p, n); return n; }
int x_mkdir(const char *p) { return ext2mkdir((char*)p); }

static int pipes[256][2];
uint64 clock_us(void) { return 1; }
int socket_listen(int a, int b) { (void)a; (void)b; return -1; }
int socket_accept(int a) { (void)a; return -1; }
int cluster_dial(char *h, int p) { (void)h; (void)p; return -1; }
int sync_create(int a, int b) { (void)a; (void)b; for(int i = 1; i < 256; i++) if(!pipes[i][0]){ if(pipe(pipes[i]) < 0) return -1; return i; } return -1; }
int sync_wait(int h) { char c; return read(pipes[h][0], &c, 1) == 1 ? 0 : -1; }
int sync_signal(int h, int n) { (void)n; return write(pipes[h][1], "x", 1) == 1 ? 0 : -1; }
int sync_destroy(int h) { (close)(pipes[h][0]); (close)(pipes[h][1]); pipes[h][0] = 0; return 0; }

// ---- database workload ----

static struct database D;
static int big, rows, full;
enum { NKEYS = 3 };

static int db_boot(void) { return start_database(&D, 0) < 0 ? -1 : create_semaphores(D.shm); }

static int
db_put(int key, uint64 v, int n)
{
  static struct ipc_op ops[64];
  for(int i = 0; i < n; i++) ops[i] = (struct ipc_op){ OP_PUT, key + i, v };
  return kv_commit(&D, ops, n, 0);
}

static int
db_get_key(int key, uint64 *v)
{
  int64 n = 0;
  int r = kv_get(&D, key, &n, 0);
  *v = n;
  return r ? -1 : 0;
}

// dbrow: a table with a unique index and rows of up to 3000 bytes.  Transaction v
// replaces row 1, adds row v + 10 and removes row v + 7.
//
// dbfull: fills the heap with rows of which four go into a page, removes every
// other one, and then adds rows that fit into no hole, so that the rows of a
// page have to be pushed together for each of them.
enum { FULL_FILL = 14, FULL_HOLES = 7, FULL_BIG = 9, MAX_ID = 400 };

static uint
row_length(int id, uint64 v)
{
  static uint n[] = { 3000, 10, 700, 1500, 0, 2500 };
  if(full) return id == 1 ? 10 : id < 200 ? 870 : 1400;
  return n[v % 6];
}

// The rows that transaction v writes and removes.
static void
row_plan(uint64 v, int *put, int *nput, int *del, int *ndel)
{
  *nput = *ndel = 0;
  put[(*nput)++] = 1;
  if(!full){
    put[(*nput)++] = v + 10;
    del[(*ndel)++] = v + 7;
  } else if(v <= FULL_FILL)
    for(int i = 0; i < 8; i++) put[(*nput)++] = 10 + (v - 1) * 8 + i;
  else if(v <= FULL_FILL + FULL_HOLES)
    for(int i = 0; i < 8; i++) del[(*ndel)++] = 10 + (v - FULL_FILL - 1) * 16 + 2 * i + 1;
  else
    for(int i = 0; i < 2; i++) put[(*nput)++] = 200 + (v - FULL_FILL - FULL_HOLES - 1) * 2 + i;
}

static struct db_row *
make_test_row(struct table_def *t, int id, uint64 v)
{
  static uint64 buffer[2][PAGE_SIZE / 8];
  static char text[3000];
  struct db_row *row = (struct db_row *)buffer[id == 1];
  struct value name = { TYPE_INT8, 0, 0, { v * 1000 + id }, 0 }, c[3];
  memset(text, 'a' + v % 26, sizeof(text));
  c[0] = (struct value){ TYPE_INT4, 0, 0, { id }, 0 };
  value_cast(&name, TYPE_TEXT, &c[1]);
  c[2] = (struct value){ TYPE_TEXT, 0, row_length(id, v), { 0 }, text };
  memset(row, 0, 64);
  row->table = t->id;
  row->key = order_key(id);
  return row_encode(t, c, row) < 0 ? 0 : row;
}

static int
row_create(void)
{
  static struct table_def t = { .name = "t", .ncolumns = 3, .columns = {
    { "id", TYPE_INT4, 1, -1 }, { "name", TYPE_TEXT, 1, -1, INDEX_UNIQUE, "t_name_key" },
    { "data", TYPE_TEXT, 0, -1 } } };
  struct transaction tx;
  tx_begin(&D, &tx, ISO_READ_COMMITTED);
  int r = catalog_create(&D, &tx, &t);
  if(r == 0) r = tx_commit(&D, &tx, 0);
  tx_end(&D, &tx);
  preset();
  return r;
}

static int
row_put(uint64 v)
{
  static struct table_def t, kv;
  struct transaction tx;
  struct db_row *old, *new;
  int r = -1;
  if(catalog_get(&D, "t", &t) < 0) return -1;
  tx_begin(&D, &tx, ISO_READ_COMMITTED);
  int put[16], del[16], nput, ndel;
  row_plan(v, put, &nput, del, &ndel);
  for(int i = 0; i < nput; i++){
    int have = heap_lock(&D, &tx, t.id, order_key(put[i]), &old);
    if(have < 0 || (new = make_test_row(&t, put[i], v)) == 0 ||
       index_lock(&D, &tx, &t, have ? old : 0, new) < 0 || heap_change(&D, OP_PUT, new) < 0) goto out;
  }
  for(int i = 0; i < ndel; i++){
    int have = heap_lock(&D, &tx, t.id, order_key(del[i]), &old);
    if(have < 0 || (have && (index_lock(&D, &tx, &t, old, 0) < 0 || heap_change(&D, OP_DELETE, old) < 0))) goto out;
  }
  catalog_builtin(KV_TABLE, &kv);
  for(int i = 0; i < NKEYS; i++)
    if(heap_lock(&D, &tx, KV_TABLE, order_key(i), &old) < 0 || heap_change(&D, OP_PUT, kv_encode(i, v)) < 0) goto out;
  r = tx_commit(&D, &tx, 0);
out:
  tx_end(&D, &tx);
  preset();
  return r;
}

static const char *
row_check(uint64 v)
{
  static struct table_def t;
  static uint64 version[MAX_ID];       // the transaction that wrote the row, or 0
  int put[16], del[16], nput, ndel;
  if(v == 0) return 0;
  if(catalog_get(&D, "t", &t) < 0) return "table is gone";
  memset(version, 0, sizeof(version));
  for(uint64 u = 1; u <= v; u++){
    row_plan(u, put, &nput, del, &ndel);
    for(int i = 0; i < nput; i++) version[put[i]] = u;
    for(int i = 0; i < ndel; i++) version[del[i]] = 0;
  }
  for(int id = 1; id < MAX_ID; id++){
    int at = btree_lookup(D.shm, t.id, order_key(id));
    if((at < 0) != (version[id] == 0)) return "a row is missing or too many";
    if(at < 0) continue;
    struct db_row *want = make_test_row(&t, id, version[id]), *got = row_at(D.shm, at);
    if(got->length != want->length || memcmp(got->data, want->data, got->length)) return "a row is wrong";
  }
  preset();
  return 0;
}

static void
run_db(void)
{
  int n = full ? FULL_FILL + FULL_HOLES + FULL_BIG : big ? 60 : 16, ops = big ? 30 : NKEYS, every = big ? 26 : 4;
  if(db_boot() < 0) _exit(2);
  if(rows)
    for(int k = 0; row_create() < 0; k++){
      struct table_def t;
      if(k == 40) _exit(0);
      run_recovery(&D);
      if(catalog_get(&D, "t", &t) == 0) break;
    }
  for(int i = 1, tries = 0; i <= n; i++){
    int failed = 0;
    event(E_START, 0, i, 0);
    if((rows ? row_put(i) : db_put(0, i, ops)) == 0) event(E_ACK, 0, i, 0);
    else {
      for(int k = 0; k < 40 && !D.shm->ready && D.shm->wal_failed != WAL_UNKNOWN; k++) run_recovery(&D);
      if(D.shm->wal_failed == WAL_UNKNOWN){
        event(E_UNKNOWN, 0, i, 0);
        for(int k = 0; k < 40 && !D.shm->ready; k++) run_recovery(&D);
        if(!D.shm->ready) _exit(0);
        uint64 v;                    // recovery decides the unknown commit
        failed = db_get_key(0, &v) != 0 || v != (uint64)i;
      } else
        failed = 1;
      event(failed ? E_FAIL : E_ACK, 0, i, 0);
    }
    if(rows && failed){              // row_check() counts on every transaction
      if(++tries == 40) _exit(0);
      i--;
      continue;
    }
    tries = 0;
    if(i % every == 0){ sync_signal(D.shm->ckpt_sem, 1); run_checkpoint(&D); }
  }
  if(full && D.shm->compactions == 0) _exit(4);   // the workload is not what it should be
  _exit(0);
}

// 0, or a description of what is wrong.  lo: newest acknowledged transaction,
// hi: one that may or may not have made it.
static const char *
check_db(uint64 lo, uint64 hi)
{
  static char msg[200];
  uint64 v[NKEYS];
  int nkeys = NKEYS;
  lastprint[0] = 0;
  if(db_boot() < 0){ snprintf(msg, sizeof(msg), "database does not start: %.150s", lastprint); return msg; }
  for(int i = 0; i < nkeys; i++)
    if(db_get_key(i, &v[i]) < 0) v[i] = 0;
  if(v[0] != v[1] || v[0] != v[2]) return "half a transaction";
  if(big){ uint64 last; if(db_get_key(29, &last) < 0) last = 0; if(last != v[0]) return "half a transaction"; }
  if(v[0] != lo && v[0] != hi){
    snprintf(msg, sizeof(msg), "value %d, expected %d or %d", (int)v[0], (int)lo, (int)hi);
    return msg;
  }
  if(check_database(&D) != 0) return "mygres CHECK failed";
  const char *wrong = rows ? row_check(v[0]) : 0;
  if(wrong) return wrong;
  if(db_put(900, 77, 1) < 0) return "commit after recovery failed";
  sync_signal(D.shm->ckpt_sem, 1);
  if(run_checkpoint(&D) < 0 || check_database(&D) != 0) return "checkpoint after recovery failed";
  return 0;
}

// ---- file system workload: each step is one atomic operation ----

static char block[4096];
static int
fs_step(int i)
{
  char name[32];
  if(i == 0) return ext2mkdir("/d");
  if(i == 1) return ext2createfile("/d/big");
  if(i < 18){                        // grows into the indirect block
    memset(block, 'a' + i, sizeof(block));
    return ext2writefile("/d/big", 0, (i - 2) * 4096ULL, 0, (uint64)block, 4096) == 4096 ? 0 : -1;
  }
  switch(i){
  case 18: return ext2truncatefile("/d/big", 13 * 4096);
  case 19: return ext2truncatefile("/d/big", 4096);
  case 20: return ext2createfile("/d/new");
  case 21: memset(block, 'N', 4096); return ext2writefile("/d/new", 0, 0, 0, (uint64)block, 3000) == 3000 ? 0 : -1;
  case 22: return ext2rename("/d/new", "/d/big");     // replaces it
  case 23: return ext2mkdir("/d/sub");
  case 24: return ext2rename("/d/sub", "/moved");
  case 25: return ext2unlink("/d/big");
  case 26: return ext2unlink("/moved");
  }
  if(i < 36){ snprintf(name, sizeof(name), "/d/f%d", i); return ext2createfile(name); }
  if(i < 45){ snprintf(name, sizeof(name), "/d/f%d", i - 9); return ext2unlink(name); }
  if(i == 45) return ext2unlink("/d");
  return 1;
}

static uint64
tree(char *path, uint64 h)
{
  struct ext2_user_dirent e;
  for(int i = 0; ext2readdir(path, i, &e) > 0; i++){
    char p[600];
    if(!strcmp(e.name, ".") || !strcmp(e.name, "..") || !strcmp(e.name, "db") || !strcmp(e.name, "lost+found") ||
       !strcmp(e.name, "after")) continue;           // made by mount_and_check()
    snprintf(p, sizeof(p), "%s/%s", strcmp(path, "/") ? path : "", e.name);
    for(char *c = p; *c; c++) h = (h ^ (uchar)*c) * 1099511628211ULL;
    h = (h ^ e.mode) * 1099511628211ULL;
    if(e.type == 2){ h = tree(p, h); continue; }
    h = (h ^ e.size) * 1099511628211ULL;
    int fd = x_open(p, 0);
    static uchar b[4096];
    long n;
    for(uint64 off = 0; (n = x_pread(fd, b, 4096, off)) > 0; off += n)
      for(int k = 0; k < n; k++) h = (h ^ b[k]) * 1099511628211ULL;
    x_close(fd);
  }
  return h;
}

static void
run_fs(void)
{
  event(E_ACK, 0, tree("/", 1), 0);
  for(int i = 0; ; i++){
    int r = -1, tries = 0;
    event(E_START, 0, i, 0);
    while(tries++ < 60 && (r = fs_step(i)) < 0) ;
    if(r > 0) _exit(0);
    if(r < 0) _exit(tries > 60 ? 0 : 3);
    event(E_ACK, 0, tree("/", 1), 0);
  }
}

// ---- checking one power cut ----

static int workload_fs;
static int nevents;
static struct trace *script;

struct result { char why[400]; int recovery_writes, replayed; };

// What a client could know at event n: lo is certain, hi is possible.
static void
expected(int n, uint64 *lo, uint64 *hi, uint64 *final)
{
  *lo = *hi = workload_fs ? script->ev[0].value : 0;
  int open = 0;
  for(int i = 0; i < n; i++){
    struct event *e = &script->ev[i];
    if(e->type == E_ACK){ *lo = *hi = e->value; open = 0; }
    if(e->type == E_FAIL){ *hi = *lo; open = 0; }
    if(e->type == E_START){ if(!workload_fs) *hi = e->value; open = 1; }
  }
  if(workload_fs && open)            // the state after the running operation
    for(int i = n; i < nevents; i++)
      if(script->ev[i].type == E_ACK){ *hi = script->ev[i].value; return; }
  // A run that ended inside an operation has no later state: use the clean one.
  if(workload_fs && open && final) *hi = *final;
}

// The image file stays mapped and only changed sectors are written: closing a
// freshly written file thousands of times is far slower than e2fsck itself.
static uchar *image;
static void
map_image(const char *tmp)
{
  int fd = (open)(tmp, O_CREAT | O_RDWR | O_TRUNC, 0600);
  if(fd < 0 || (ftruncate)(fd, FS_SECTORS * 512) < 0) exit(2);
  image = mmap(0, FS_SECTORS * 512, PROT_READ | PROT_WRITE, MAP_SHARED, fd, 0);
  if(image == MAP_FAILED) exit(2);
}

static int
fsck(const char *tmp)
{
  for(int i = 0; i < FS_SECTORS; i++)
    if(memcmp(image + i * 512, card[FS_LBA + i], 512))
      memcpy(image + i * 512, card[FS_LBA + i], 512);
  pid_t p = fork();
  if(p == 0){
    int nul = (open)("/dev/null", O_WRONLY);
    if(!verbose){ dup2(nul, 1); dup2(nul, 2); }
    execl(E2FSCK, "e2fsck", "-fn", tmp, (char*)0);
    _exit(127);
  }
  int st;
  waitpid(p, &st, 0);
  return WIFEXITED(st) ? WEXITSTATUS(st) : -1;
}

// Runs in a forked child, on its private copy of card[].
static void
mount_and_check(struct result *r, uint64 lo, uint64 hi, const char *tmp)
{
#define FAIL_IF(c, ...) do { if(c){ snprintf(r->why, sizeof(r->why), __VA_ARGS__); _exit(1); } } while(0)
  alarm(20);
  snprintf(r->why, sizeof(r->why), "crashed, hung or panicked");
  FAIL_IF(kfs_mount() < 0, "MOUNT REFUSED: %s", lastlog);
  r->replayed = strstr(lastlog, "ready") != 0 && trace && trace->writes > 0;
  int c = fsck(tmp);
  FAIL_IF(c != 0, "e2fsck exit %d after replay", c);
  if(workload_fs){
    uint64 t = tree("/", 1);
    FAIL_IF(t != lo && t != hi, "tree is neither the old nor the new state");
    uint64 h;
    FAIL_IF(ext2createfile("/after") < 0 && ext2open("/after", &h) < 0, "no new file after recovery");
  } else {
    const char *w = check_db(lo, hi);
    FAIL_IF(w, "%s", w);
  }
  FAIL_IF(kfs_unmount() < 0, "unmount failed");
  c = fsck(tmp);
  FAIL_IF(c != 0, "e2fsck exit %d after more work", c);
  r->why[0] = 0;
  _exit(0);
}

struct stats { int points, cards, replays, nested, failures; char first[8][460]; int runs, blocked; };
static struct stats *S;
static struct { struct result r; } *shared;
static struct trace *rectrace;

static int
examine(uint64 lo, uint64 hi, const char *what, int n, const char *tmp, int nested)
{
  struct result *r = &shared->r;
  static uchar before[CARD_SECTORS][512];
  memset(r, 0, sizeof(*r));
  rectrace->n = rectrace->writes = rectrace->full = 0;
  __sync_fetch_and_add(&S->cards, 1);
  pid_t p = fork();
  if(p == 0){ trace = rectrace; mount_and_check(r, lo, hi, tmp); }
  waitpid(p, 0, 0);
  if(r->replayed) __sync_fetch_and_add(&S->replays, 1);
  if(r->why[0]){
    int k = __sync_fetch_and_add(&S->failures, 1);
    if(k < 8) snprintf(S->first[k], sizeof(S->first[k]), "%s, event %d: %s", what, n, r->why);
    return -1;
  }
  if(nested && rectrace->writes > 1){  // cut the recovery itself
    int stop = random() % rectrace->n;
    memcpy(before, card, sizeof(card));
    for(int i = 0; i < stop; i++)
      if(rectrace->ev[i].type == E_WRITE) memcpy(card[rectrace->ev[i].lba], rectrace->data[i], 512);
    __sync_fetch_and_add(&S->nested, 1);
    int bad = examine(lo, hi, "second cut during recovery", n, tmp, 0);
    memcpy(card, before, sizeof(card));
    return bad;
  }
  return 0;
}

// Walk the script; at the chosen events rebuild the card and examine it.
static void
walk(int worker, int workers, int (*chosen)(int), uint64 *final, const char *label)
{
  static uchar stable[CARD_SECTORS][512], now[CARD_SECTORS][512];
  char tmp[64], what[200];
  snprintf(tmp, sizeof(tmp), "fsck.%d.img", worker);
  if(!image) map_image(tmp);
  memcpy(stable, card, sizeof(card));
  memcpy(now, card, sizeof(card));
  int flushed = 0;
  for(int n = 0; n <= nevents; n++){
    if(n){
      struct event *e = &script->ev[n - 1];
      if(e->type == E_WRITE) memcpy(now[e->lba], script->data[n - 1], 512);
      if(e->type == E_FLUSH){ memcpy(stable, now, sizeof(now)); flushed = n; }
      if(e->type == E_FLUSH || e->type == E_START) { if(n != nevents) continue; }
    }
    if(!chosen(n) || n % workers != worker) continue;
    uint64 lo, hi;
    expected(n, &lo, &hi, final);
    __sync_fetch_and_add(&S->points, 1);
    srandom(n * 7919 + 13);
    memcpy(card, now, sizeof(card));
    snprintf(what, sizeof(what), "%s, all writes landed", label);
    examine(lo, hi, what, n, tmp, 1);
    if(n - flushed > 1){
      memcpy(card, stable, sizeof(card));
      for(int i = flushed; i < n; i++)
        if(script->ev[i].type == E_WRITE && random() % 2)
          memcpy(card[script->ev[i].lba], script->data[i], 512);
      snprintf(what, sizeof(what), "%s, unflushed writes partly lost", label);
      examine(lo, hi, what, n, tmp, 0);
    }
  }
}

static int every(int n) { (void)n; return 1; }
static int pick[12], npick;
static int picked(int n) { for(int i = 0; i < npick; i++) if(pick[i] == n) return 1; return 0; }

static void
record(int at, int len, int lands)
{
  script->n = script->writes = script->full = 0;
  pid_t p = fork();
  if(p == 0){
    alarm(20);
    if(kfs_mount() < 0) _exit(4);
    trace = script;
    err_at = at; err_len = len; err_lands = lands;
    workload_fs ? run_fs() : run_db();
  }
  int st;
  waitpid(p, &st, 0);
  if(!(WIFEXITED(st) && (WEXITSTATUS(st) == 0 || (at && WEXITSTATUS(st) == 88))) || script->full){
    fprintf(stderr, "workload run failed, status %x\n", st);
    __sync_fetch_and_add(&S->failures, 1);
  }
  nevents = script->n;
}

static void *
share(size_t n)
{
  void *p = mmap(0, n, PROT_READ | PROT_WRITE, MAP_SHARED | MAP_ANON, -1, 0);
  if(p == MAP_FAILED){ perror("mmap"); exit(2); }
  return p;
}

int
main(int argc, char **argv)
{
  if(argc < 4) return 2;
  setvbuf(stdout, 0, _IONBF, 0);
  workload_fs = !strcmp(argv[1], "fs");
  big = !strcmp(argv[1], "dbbig");
  full = !strcmp(argv[1], "dbfull");
  rows = full || !strcmp(argv[1], "dbrow");
  int errors = strcmp(argv[2], "none") != 0;
  int workers = getenv("JOBS") ? atoi(getenv("JOBS")) : 4;
  int seconds = getenv("SECS") ? atoi(getenv("SECS")) : 40;
  verbose = getenv("VERBOSE") != 0;
  static uchar base[CARD_SECTORS][512];
  int fd = (open)(argv[3], O_RDONLY);
  if(read(fd, card[FS_LBA], FS_SECTORS * 512) != FS_SECTORS * 512) return 2;
  S = share(sizeof(*S));

  // "mygres init" on a clean card is where every run starts.
  int pp[2];
  pipe(pp);
  pid_t p = fork();
  if(p == 0){
    if(kfs_mount() < 0 || ext2mkdir("/db") < 0 || initialize_database() < 0 || kfs_unmount() < 0) _exit(1);
    for(size_t o = 0; o < sizeof(card); ) o += write(pp[1], (char*)card + o, sizeof(card) - o);
    _exit(0);
  }
  (close)(pp[1]);
  for(size_t o = 0; o < sizeof(card); ){ long r = read(pp[0], (char*)base + o, sizeof(card) - o); if(r <= 0) return 2; o += r; }
  memcpy(card, base, sizeof(card));
  waitpid(p, 0, 0);

  script = share(sizeof(*script));
  record(0, 0, 0);                   // without errors
  int total = script->writes;
  uint64 final = 0;
  printf("%-5s %-7s %d events, %d sector writes\n", argv[1], argv[2], nevents, total);
  if(!errors){
    for(int w = 0; w < workers; w++)
      if(fork() == 0){ rectrace = share(sizeof(*rectrace)); shared = share(sizeof(*shared)); walk(w, workers, every, 0, "cut"); _exit(0); }
    while((wait)(0) > 0) ;
  } else {
    card_is_root = !strcmp(argv[2], "rooterr");
    // State after each file-system step, for operations that never finished.
    static uint64 steps[128]; int nsteps = 0;
    for(int i = 0; i < nevents; i++) if(script->ev[i].type == E_ACK && nsteps < 128) steps[nsteps++] = script->ev[i].value;
    time_t end = time(0) + seconds;
    for(int w = 0; w < workers; w++)
      if(fork() == 0){
        script = share(sizeof(*script)); rectrace = share(sizeof(*rectrace)); shared = share(sizeof(*shared));
        static const int lens[] = { 1, 2, 3, 6, 40, 400 };
        const char *one = getenv("ERR");       // ERR=at,len,lands: only this case
        for(int k = 0; one ? k < 1 : time(0) < end; k++){
          srandom(k * 1000 + w);
          int at = 1 + random() % total, len = lens[random() % 6], lands = random() % 2;
          if(one && sscanf(one, "%d,%d,%d", &at, &len, &lands) != 3) exit(2);
          memcpy(card, base, sizeof(card));
          record(at, len, lands);
          __sync_fetch_and_add(&S->runs, 1);
          int from = 0, seen = 0, acks = 0;    // event of the first failed write
          for(; from < nevents && seen < at - 1; from++) seen += script->ev[from].type == E_WRITE;
          for(int i = 0; i < nevents; i++) acks += script->ev[i].type == E_ACK;
          final = acks && acks < nsteps ? steps[acks] : 0;
          npick = 0;
          for(int i = 0; i < 5; i++){ int e = from + random() % 160; if(e < nevents) pick[npick++] = e; }
          pick[npick++] = nevents;
          char label[120];
          snprintf(label, sizeof(label), "errors at write %d x%d (%s)", at, len, lands ? "landed" : "lost");
          for(int i = 0; i < npick; i++) ;
          memcpy(card, base, sizeof(card));
          // walk() splits events between workers; here one worker takes all.
          char tmpdir[32]; snprintf(tmpdir, sizeof(tmpdir), "w%d", w); host_mkdir(tmpdir, 0700); if(k == 0) chdir(tmpdir);
          one ? walk(w, workers, every, &final, label) : walk(0, 1, picked, &final, label);
        }
        _exit(0);
      }
    while((wait)(0) > 0) ;
  }
  printf("%-5s %-7s runs=%d cut-points=%d cards=%d journal-or-db-recovery=%d cuts-in-recovery=%d FAILURES=%d\n",
         argv[1], argv[2], S->runs, S->points, S->cards, S->replays, S->nested, S->failures);
  for(int i = 0; i < 8 && i < S->failures; i++) printf("   %s\n", S->first[i]);
  return S->failures != 0;
}
