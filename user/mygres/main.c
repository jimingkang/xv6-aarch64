#include <uapi/types.h>
#include <uapi/stat.h>
#include <uapi/mman.h>
#include <fcntl.h>
#include "user/user.h"

// mygres: a deliberately small PostgreSQL-style storage-engine exercise.
//
// It has four layers that can be inspected independently:
//   main.db   fixed-size heap rows and a durable database header
//   main.wal, main.wal.1  append-only transaction records for crash REDO
//   postmaster anonymous MAP_SHARED buffer pool, lock and hash index
//   mygres.ipc named rendezvous page for clients and forked workers
//   mygres    CLI / interactive transaction shell
//
// Like PostgreSQL, the resident postmaster creates the main Unix shared area
// with MAP_SHARED|MAP_ANONYMOUS before it forks backend workers.  Short-lived
// clients never map that main area.  Since xv6 has no AF_UNIX socket yet, one
// small named mapping is used only as an IPC rendezvous page; semaphores put
// idle workers and clients to sleep, so request dispatch does not poll.
//
// Concurrency is intentionally simple: one process-shared spin lock protects
// the shared area, and it is never held during file I/O.  Transactions stage
// changes privately, which gives atomic durable commits.  There is no MVCC:
// SQL sessions choose what they see with an isolation level (see tx_read()),
// and the two snapshot levels copy the table instead of keeping row versions.
//
// COMMIT puts its record into a shared WAL buffer and waits until the record is
// durable.  The first waiter becomes the leader and writes everything queued so
// far with one fsync (group commit).  Heap pages stay dirty in shared memory;
// the checkpointer process alone writes them to main.db.

#define DB_DIR       "/var/lib/mygres"
#define DB_PATH      "/var/lib/mygres/main.db"
#define WAL_PATH     "/var/lib/mygres/main.wal"
#define WAL_PATH1    "/var/lib/mygres/main.wal.1"
#define OLD_SHM_PATH "/var/lib/mygres/main.shm"
#define IPC_PATH     "/var/run/mygres.ipc"

#define PAGE_SIZE    4096U
#define MAX_ROWS     1024U
#define INDEX_SIZE   2048U
#define MAX_TX_OPS   32U
#define MAX_WORKERS  4U
#define MAX_CONNS    12U          /* concurrent pgwire backends */
#define MAX_BACKENDS (MAX_WORKERS + MAX_CONNS)

#define DB_MAGIC     0x4d594442U  /* MYDB */
#define WAL_MAGIC    0x4d59574cU  /* MYWL */
#define SHM_MAGIC    0x4d595348U  /* MYSH */
#define IPC_MAGIC    0x4d594950U  /* MYIP */
#define DB_VERSION   3U           /* 3: WAL in two alternating segments */
#define DB_VERSION_PAGE_WAL 1U    /* 1: WAL was one overwritten page */

// Request a checkpoint once the current segment holds this much.  Larger means fewer heap writes but
// a longer REDO after a crash.
#define WAL_CHECKPOINT_BYTES (64U * 1024U)

#define SYNC_SEM     2

#define SLOT_IDLE      0U
#define SLOT_CLAIMED   1U
#define SLOT_REQUEST   2U
#define SLOT_RESPONSE  3U

#define IPC_PING       1U
#define IPC_GET        2U
#define IPC_COMMIT     3U
#define IPC_SCAN       4U
#define IPC_CHECK      5U
#define IPC_STATS      6U
#define IPC_RECOVER    7U
#define IPC_PREPARE    8U
#define IPC_CHECKPOINT 9U

// Isolation levels.  Zero is the default of a cleared struct transaction.
#define ISO_READ_COMMITTED   0U
#define ISO_READ_UNCOMMITTED 1U
#define ISO_REPEATABLE_READ  2U
#define ISO_SERIALIZABLE     3U

#define TX_CONFLICT  (-2)         /* tx_commit(): another commit got in first */
#define MAX_TX_READS 32U          /* keys tracked by a serializable transaction */

#define ROW_FREE     0U
#define ROW_USED     1U
#define ROW_TOMB     2U

#define OP_PUT       1U
#define OP_DELETE    2U

#define ROWS_PER_PAGE (PAGE_SIZE / sizeof(struct db_row))
#define HEAP_PAGES    (MAX_ROWS / ROWS_PER_PAGE)

struct db_header {
  uint32 magic;
  uint32 version;
  uint32 row_size;
  uint32 max_rows;
  uint64 txid;
  uint64 nrows;
  uint64 checkpoint_lsn;          // rows contain every record below this LSN
  uint32 checksum;
  uint32 reserved;
  uchar pad[PAGE_SIZE - 48];
};

struct db_row {
  uint32 state;
  uint32 key;
  uint64 value;
  uint64 txid;
  uint32 checksum;
  uint32 reserved;
  uchar pad[32];
};

struct wal_op {
  uint32 type;
  uint32 slot;
  struct db_row row;
  uchar pad[8];
};

// One committed transaction.  Only the first `length` bytes are stored, so a
// one-row commit costs 128 bytes.  An LSN is a byte position in the endless
// logical log: it keeps growing when a checkpoint empties the file, and each
// record starts exactly where the previous one ended.
struct wal_record {
  uint32 magic;
  uint32 length;
  uint64 lsn;
  uint64 txid;
  uint64 target_count;            // live rows after this transaction
  uint32 nops;
  uint32 checksum;                // covers length bytes; proves completeness
  uint32 reserved[2];
  struct wal_op ops[MAX_TX_OPS];
};

#define WAL_HEADER_SIZE (sizeof(struct wal_record) - \
                         MAX_TX_OPS * sizeof(struct wal_op))

// Every backend has at most one record in flight, so a buffer can never fill up.
#define WAL_BUFFER_SIZE (MAX_BACKENDS * sizeof(struct wal_record))

#define WAIT_IDLE       0U
#define WAIT_PENDING    1U
#define WAIT_DONE       2U
#define WAIT_FAILED     3U

#define WAIT_FLUSH      1U        /* until txid is durable */
#define WAIT_CHECKPOINT 2U        /* the rest are served by the checkpointer */
#define WAIT_CHECK      3U
#define WAIT_RECOVER    4U

#define WAL_OK          0U
#define WAL_RETRY       1U        /* log is clean; checkpointer reloads memory */
#define WAL_UNKNOWN     2U        /* log content unknown; needs 'recover' */

// One per backend process, indexed by database.self.
struct waiter {
  uint32 state;
  uint32 kind;
  uint64 txid;
  int sem;
  uint32 reserved;
};

// Uncommitted changes of one SQL session, for read-uncommitted readers only.
// They never reach the log, so a crash or a rollback simply drops them.
struct staged_op {
  uint32 type;
  uint32 key;
  uint64 value;
  uint32 seq;                     // the newest change of a key wins
  uint32 reserved;
};

struct staged_tx {
  uint32 nops;
  uint32 reserved;
  struct staged_op ops[MAX_TX_OPS];
};

// Shared memory is a cache, not authoritative storage: main.db plus the log
// above checkpoint_lsn can always rebuild it.
struct shm_state {
  volatile uint32 lock;
  uint32 magic;
  uint32 version;
  uint32 ready;
  uint64 db_txid;                 // newest transaction in rows[]
  uint64 durable_txid;            // newest transaction in the log on disk
  uint64 last_delete_txid;        // newest transaction that removed a key
  uint64 nrows;
  uint64 commits;
  uint64 recoveries;
  uint64 index_hits;
  uint64 index_misses;
  uint64 checkpoints;
  uint64 wal_flushes;             // commits / wal_flushes = mean group size
  uint64 next_lsn;                // LSN of the next record
  uint64 checkpoint_lsn;          // value stored in the database header
  uint64 seg_start[2];            // LSN at which the segment was started
  uint64 seg_size[2];             // durable bytes in the segment file
  uint32 cur_seg;                 // changed by the checkpointer only
  uint32 flushing;                // one process owns WAL file I/O
  uint32 ckpt_waiting;            // checkpointer is next in line for flushing
  uint32 ckpt_requested;
  uint32 wal_failed;
  uint32 header_unsure;           // a header write failed; old or new on disk
  volatile uint32 shutdown;
  int ckpt_sem;
  uint32 active_buf;
  uint32 buf_used[2];
  int worker_pid[MAX_WORKERS];
  int checkpointer_pid;
  int listener_pid;
  int reaper_pid;
  volatile int conn_pid[MAX_CONNS]; // 0 free, 1 being forked
  struct waiter waiters[MAX_BACKENDS];
  uint32 staged_seq;
  uint32 reserved;
  struct staged_tx staged[MAX_CONNS]; // indexed by database.self - MAX_WORKERS
  uchar dirty[HEAP_PAGES];        // heap pages newer than main.db
  uint32 index[INDEX_SIZE];       // row slot + 1; zero means empty
  struct db_row rows[MAX_ROWS];
  uchar wal_buf[2][WAL_BUFFER_SIZE];
};

struct database {
  struct shm_state *shm;
  uint64 shm_bytes;
  uint self;                      // this process's entry in waiters[]
};

struct tx_op {
  uint32 type;
  uint32 key;
  uint64 value;
};

struct transaction {
  int active;
  uint nops;
  int queried;                    // too late for SET TRANSACTION
  uint32 isolation;
  uint32 nreads;                  // serializable: keys read from the snapshot
  int read_all;                   // serializable: the whole table was read
  uint64 snapshot_txid;           // newest transaction in the snapshot
  struct db_row *snapshot;        // rows[] as of the first statement, or 0
  uint32 reads[MAX_TX_READS];
  struct tx_op ops[MAX_TX_OPS];
};

struct ipc_request {
  uint32 command;
  uint32 nops;
  uint32 key;
  uint32 reserved;
  uint64 value;
  struct tx_op ops[MAX_TX_OPS];
};

struct ipc_response {
  int status;
  uint32 key;
  uint64 value;
  uint64 txid;
  uint64 row_txid;
  uint64 rows;
  uint64 commits;
  uint64 recoveries;
  uint64 index_hits;
  uint64 index_misses;
  uint64 checkpoints;
  uint64 wal_flushes;
  uint64 next_lsn;
  uint64 checkpoint_lsn;
};

struct ipc_slot {
  volatile uint32 state;
  uint32 client_pid;
  uint32 worker_pid;
  uint32 reserved;
  uint64 request_id;
  int request_sem;
  int response_sem;
  struct ipc_request request;
  struct ipc_response response;
};

struct ipc_state {
  uint32 magic;
  uint32 version;
  volatile uint32 ready;
  uint32 generation;
  uint32 postmaster_pid;
  uint32 nworkers;
  uint32 checkpointer_pid;
  uint32 reserved;
  struct ipc_slot slots[MAX_WORKERS];
};

struct ipc_client {
  struct ipc_state *state;
  uint64 bytes;
  uint64 next_request;
};

typedef char db_header_is_page[(sizeof(struct db_header) == PAGE_SIZE) ? 1 : -1];
typedef char db_row_is_64[(sizeof(struct db_row) == 64) ? 1 : -1];
typedef char wal_op_is_80[(sizeof(struct wal_op) == 80) ? 1 : -1];
typedef char wal_header_is_48[(WAL_HEADER_SIZE == 48) ? 1 : -1];
typedef char ipc_fits_page[(sizeof(struct ipc_state) <= PAGE_SIZE) ? 1 : -1];

static struct db_header disk_header;
static struct wal_record wal_buffer;
static struct db_row disk_page[ROWS_PER_PAGE];
static struct db_row snapshot_rows[MAX_ROWS];   // used by the checkpointer

static void pgwire_listener_loop(struct database *db);

static uint64
roundup_page(uint64 n)
{
  return (n + PAGE_SIZE - 1) & ~(uint64)(PAGE_SIZE - 1);
}

static uint32
hash_bytes(void *vp, uint n)
{
  uchar *p = vp;
  uint32 h = 2166136261U;
  for(uint i = 0; i < n; i++){
    h ^= p[i];
    h *= 16777619U;
  }
  return h;
}

static uint32
hash_key(uint32 key)
{
  key ^= key >> 16;
  key *= 0x7feb352dU;
  key ^= key >> 15;
  key *= 0x846ca68bU;
  key ^= key >> 16;
  return key;
}

static void
seal_header(struct db_header *h)
{
  h->checksum = 0;
  h->checksum = hash_bytes(h, sizeof(*h));
}

static int
valid_header(struct db_header *h)
{
  uint32 saved = h->checksum;
  h->checksum = 0;
  uint32 got = hash_bytes(h, sizeof(*h));
  h->checksum = saved;
  return h->magic == DB_MAGIC &&
         h->version >= DB_VERSION_PAGE_WAL && h->version <= DB_VERSION &&
         h->row_size == sizeof(struct db_row) && h->max_rows == MAX_ROWS &&
         saved == got;
}

static void
seal_row(struct db_row *r)
{
  r->checksum = 0;
  r->checksum = hash_bytes(r, sizeof(*r));
}

static int
valid_row(struct db_row *r)
{
  uchar *p = (uchar *)r;
  int zero = 1;
  for(uint i = 0; i < sizeof(*r); i++)
    if(p[i] != 0){
      zero = 0;
      break;
    }
  if(zero)
    return 1;

  uint32 saved = r->checksum;
  r->checksum = 0;
  uint32 got = hash_bytes(r, sizeof(*r));
  r->checksum = saved;
  return (r->state == ROW_FREE || r->state == ROW_USED ||
          r->state == ROW_TOMB) && saved == got;
}

static void
seal_wal(struct wal_record *w)
{
  w->length = WAL_HEADER_SIZE + w->nops * sizeof(struct wal_op);
  w->checksum = 0;
  w->checksum = hash_bytes(w, w->length);
}

static int
valid_wal_header(struct wal_record *w)
{
  return w->magic == WAL_MAGIC && w->nops > 0 && w->nops <= MAX_TX_OPS &&
         w->length == WAL_HEADER_SIZE + w->nops * sizeof(struct wal_op);
}

static int
valid_wal(struct wal_record *w)
{
  uint32 saved = w->checksum;
  w->checksum = 0;
  uint32 got = hash_bytes(w, w->length);
  w->checksum = saved;
  if(saved != got)
    return 0;
  for(uint i = 0; i < w->nops; i++)
    if(w->ops[i].slot >= MAX_ROWS ||
       (w->ops[i].type != OP_PUT && w->ops[i].type != OP_DELETE) ||
       !valid_row(&w->ops[i].row))
      return 0;
  return 1;
}

static uint64
heap_page_offset(uint page)
{
  return PAGE_SIZE + (uint64)page * PAGE_SIZE;
}

static void
shared_lock(volatile uint32 *lock)
{
  for(;;){
    uint old, failed, one = 1;
    asm volatile("ldaxr %w0, [%1]"
                 : "=&r"(old) : "r"(lock) : "memory");
    if(old == 0){
      asm volatile("stxr %w0, %w1, [%2]"
                   : "=&r"(failed) : "r"(one), "r"(lock) : "memory");
      if(failed == 0)
        return;
    } else {
      asm volatile("clrex" ::: "memory");
    }
    sched_yield();
  }
}

static void
shared_unlock(volatile uint32 *lock)
{
  uint zero = 0;
  asm volatile("stlr %w0, [%1]" :: "r"(zero), "r"(lock) : "memory");
}

static int
atomic_claim(volatile uint32 *word, uint32 expected, uint32 desired)
{
  uint32 old, failed;
  for(;;){
    asm volatile("ldaxr %w0, [%1]"
                 : "=&r"(old) : "r"(word) : "memory");
    if(old != expected){
      asm volatile("clrex" ::: "memory");
      return 0;
    }
    asm volatile("stxr %w0, %w1, [%2]"
                 : "=&r"(failed) : "r"(desired), "r"(word) : "memory");
    if(failed == 0)
      return 1;
  }
}

static void
atomic_publish(volatile uint32 *word, uint32 value)
{
  asm volatile("stlr %w0, [%1]" :: "r"(value), "r"(word) : "memory");
}

static int
ensure_directories(void)
{
  // mkdir returns -1 for an existing directory on xv6; both cases are fine.
  mkdir("/var");
  mkdir("/var/lib");
  mkdir("/var/run");
  mkdir(DB_DIR);
  return 0;
}

static int
read_db_header(int fd, struct db_header *h)
{
  return pread(fd, h, sizeof(*h), 0) == sizeof(*h) && valid_header(h) ? 0 : -1;
}

static int
read_heap_page(int fd, uint page, struct db_row *rows)
{
  return pread(fd, rows, PAGE_SIZE, heap_page_offset(page)) == PAGE_SIZE ?
         0 : -1;
}

static char *
wal_path(uint seg)
{
  return seg == 0 ? WAL_PATH : WAL_PATH1;
}

// Cut a segment back to `size` bytes, durably.
static int
truncate_wal(uint seg, uint64 size)
{
  int fd = open(wal_path(seg), O_RDWR);
  if(fd < 0)
    return -1;
  int ok = ftruncate(fd, size) == 0 && fsync(fd) == 0;
  close(fd);
  return ok ? 0 : -1;
}

// Append a group of sealed records and make it durable: the commit point of
// every transaction in it.  -1 means the segment is back to its old length, so
// commits reported as failed cannot reappear at the next REDO.  -2 means that
// nobody knows what it holds.
static int
append_wal(uint seg, uint64 off, void *data, uint length)
{
  struct stat st;
  int fd = open(wal_path(seg), O_RDWR);
  if(fd < 0)
    return -1;
  // Appending at a stale offset would leave a hole that ends REDO early.
  if(fstat(fd, &st) < 0 || st.size != off){
    close(fd);
    printf("mygres: WAL changed behind the server\n");
    return -2;
  }
  int ok = pwrite(fd, data, length, off) == (int)length && fsync(fd) == 0;
  close(fd);
  if(ok)
    return 0;
  return truncate_wal(seg, off) < 0 ? -2 : -1;
}

// Read the record at a file offset.  1: complete record, 0: the bytes there
// are not one, -1: I/O error.  An I/O error must never look like the end of
// the log, or recovery would throw committed transactions away.
static int
read_wal_record(int fd, uint64 off, uint64 size, struct wal_record *w)
{
  if(size - off < WAL_HEADER_SIZE)
    return 0;
  if(pread(fd, w, WAL_HEADER_SIZE, off) != WAL_HEADER_SIZE)
    return -1;
  if(!valid_wal_header(w) || size - off < w->length)
    return 0;
  int body = w->length - WAL_HEADER_SIZE;
  if(pread(fd, w->ops, body, off + WAL_HEADER_SIZE) != body)
    return -1;
  return valid_wal(w);
}

static int
index_insert(struct shm_state *s, uint slot)
{
  uint32 key = s->rows[slot].key;
  uint start = hash_key(key) % INDEX_SIZE;
  for(uint probe = 0; probe < INDEX_SIZE; probe++){
    uint pos = (start + probe) % INDEX_SIZE;
    if(s->index[pos] == 0){
      s->index[pos] = slot + 1;
      return 0;
    }
  }
  return -1;
}

static int
rebuild_index(struct shm_state *s)
{
  memset(s->index, 0, sizeof(s->index));
  for(uint i = 0; i < MAX_ROWS; i++)
    if(s->rows[i].state == ROW_USED && index_insert(s, i) < 0)
      return -1;
  return 0;
}

static int
index_lookup(struct shm_state *s, uint32 key, int account)
{
  uint start = hash_key(key) % INDEX_SIZE;
  for(uint probe = 0; probe < INDEX_SIZE; probe++){
    uint pos = (start + probe) % INDEX_SIZE;
    uint entry = s->index[pos];
    if(entry == 0){
      if(account)
        s->index_misses++;
      return -1;
    }
    uint slot = entry - 1;
    if(slot < MAX_ROWS && s->rows[slot].state == ROW_USED &&
       s->rows[slot].key == key){
      if(account)
        s->index_hits++;
      return slot;
    }
  }
  if(account)
    s->index_misses++;
  return -1;
}

// Install the rows of a record.  Callers rebuild the index.
static void
apply_wal_to_shared(struct shm_state *s, struct wal_record *w)
{
  for(uint i = 0; i < w->nops; i++){
    s->rows[w->ops[i].slot] = w->ops[i].row;
    s->dirty[w->ops[i].slot / ROWS_PER_PAGE] = 1;
    if(w->ops[i].type == OP_DELETE)
      s->last_delete_txid = w->txid;
  }
  s->db_txid = w->txid;
  s->nrows = w->target_count;
}

// Wake every backend waiting for the log.  Those covered by durable_txid are
// done; the others look for a new leader.  After a failure all of them lose.
static void
wake_flush_waiters(struct database *db, int failed)
{
  struct shm_state *s = db->shm;
  for(uint i = 0; i < MAX_BACKENDS; i++){
    struct waiter *w = &s->waiters[i];
    if(w->state != WAIT_PENDING || w->kind != WAIT_FLUSH)
      continue;
    if(failed)
      w->state = WAIT_FAILED;
    else if(w->txid <= s->durable_txid)
      w->state = WAIT_DONE;
    if(i != db->self)
      sync_signal(w->sem, 1);
  }
}

// Write all queued records with one fsync.  Called and returns with the lock
// held and flushing owned by the caller, but drops the lock around the I/O so
// that the next group can queue up in the other buffer.  With switch_seg,
// records queued from now on go to the other (empty) segment.
static int
flush_group(struct database *db, int switch_seg)
{
  struct shm_state *s = db->shm;
  uint buf = s->active_buf, seg = s->cur_seg, length = s->buf_used[buf];
  uint64 off = s->seg_size[seg], txid = s->db_txid;

  s->active_buf = !buf;
  if(switch_seg){
    s->cur_seg = !seg;
    s->seg_start[!seg] = s->next_lsn;
  }
  if(length == 0)
    return 0;
  shared_unlock(&s->lock);
  int r = append_wal(seg, off, s->wal_buf[buf], length);
  shared_lock(&s->lock);
  s->buf_used[buf] = 0;
  if(r == 0){
    s->seg_size[seg] = off + length;
    s->durable_txid = txid;
    s->wal_flushes++;
    wake_flush_waiters(db, 0);
    return 0;
  }

  // Shared rows already contain the failed transactions, and later ones may
  // build on them.  Nobody may see them: reload memory from disk.
  printf("mygres: WAL write failed; %s\n", r == -1 ?
         "reloading shared memory" :
         "database stopped until 'mygres recover' succeeds");
  s->ready = 0;
  s->wal_failed = r == -1 ? WAL_RETRY : WAL_UNKNOWN;
  s->buf_used[0] = s->buf_used[1] = 0;
  wake_flush_waiters(db, 1);
  sync_signal(s->ckpt_sem, 1);
  return -1;
}

// Give up WAL file I/O.  The checkpointer goes first if it is waiting.
static void
release_flush(struct database *db)
{
  db->shm->flushing = 0;
  if(db->shm->ckpt_waiting)
    sync_signal(db->shm->ckpt_sem, 1);
  else
    wake_flush_waiters(db, 0);
}

// Wait until txid is durable, flushing the log ourselves if nobody else is.
// Called with the lock held, returns with it released.
static int
wait_durable(struct database *db, uint64 txid)
{
  struct shm_state *s = db->shm;
  struct waiter *w = &s->waiters[db->self];
  int ok = s->ready;

  if(ok && txid > s->durable_txid){
    w->kind = WAIT_FLUSH;
    w->txid = txid;
    w->state = WAIT_PENDING;
    while(w->state == WAIT_PENDING){
      if(!s->flushing && !s->ckpt_waiting){
        s->flushing = 1;
        flush_group(db, 0);
        release_flush(db);
        continue;
      }
      shared_unlock(&s->lock);
      int r = sync_wait(w->sem);
      shared_lock(&s->lock);
      if(r < 0)
        w->state = WAIT_FAILED;
    }
    ok = w->state == WAIT_DONE;
    w->state = WAIT_IDLE;
  }
  shared_unlock(&s->lock);
  return ok ? 0 : -1;
}

// Write the selected heap pages, then a header saying that main.db contains
// everything below lsn.  The caller guarantees that the log up to lsn is
// durable.  The header is one sector and therefore atomic; until it is on disk
// the old checkpoint_lsn still replays the whole log.
static int
write_heap(struct db_row *rows, uchar *pages, uint64 lsn, uint64 txid,
           uint64 nrows)
{
  int wrote = 0;
  int fd = open(DB_PATH, O_RDWR);
  if(fd < 0)
    return -1;
  for(uint i = 0; i < HEAP_PAGES; i++){
    if(!pages[i])
      continue;
    if(pwrite(fd, &rows[i * ROWS_PER_PAGE], PAGE_SIZE,
              heap_page_offset(i)) != PAGE_SIZE)
      goto fail;
    wrote = 1;
  }
  if(wrote && fsync(fd) < 0)
    goto fail;

  memset(&disk_header, 0, sizeof(disk_header));
  disk_header.magic = DB_MAGIC;
  disk_header.version = DB_VERSION;
  disk_header.row_size = sizeof(struct db_row);
  disk_header.max_rows = MAX_ROWS;
  disk_header.txid = txid;
  disk_header.nrows = nrows;
  disk_header.checkpoint_lsn = lsn;
  seal_header(&disk_header);
  if(pwrite(fd, &disk_header, sizeof(disk_header), 0) !=
       sizeof(disk_header) || fsync(fd) < 0)
    goto fail;
  close(fd);
  return 0;

fail:
  close(fd);
  return -1;
}

struct redo_state {
  int fd[2];
  uint64 size[2];
  int first[2];                   // read_wal_record() of the first record
  uint64 first_lsn[2];
  int started;
  uint64 lsn;                     // expected LSN once started
  uint64 replayed;
};

// Replay one segment.  Only the last one may end in an unfinished append, and
// nothing valid may follow such a tail: that would be committed data behind a
// damaged record.
static int
redo_segment(struct shm_state *s, struct redo_state *r, uint seg, int last,
             int verbose)
{
  uint64 off = 0;
  while(off < r->size[seg]){
    int status = read_wal_record(r->fd[seg], off, r->size[seg], &wal_buffer);
    if(status < 0){
      printf("mygres: WAL read error in segment %d offset=%l\n", seg, off);
      return -1;
    }
    if(status == 0)
      break;
    // The first record may predate the checkpoint, but must not follow a gap;
    // later ones must continue exactly where the previous one ended.
    if(r->started ? wal_buffer.lsn != r->lsn :
                    wal_buffer.lsn > s->checkpoint_lsn){
      printf("mygres: WAL gap at lsn=%l\n", wal_buffer.lsn);
      return -1;
    }
    r->started = 1;
    r->lsn = wal_buffer.lsn + wal_buffer.length;
    off += wal_buffer.length;
    if(wal_buffer.lsn >= s->checkpoint_lsn){
      apply_wal_to_shared(s, &wal_buffer);
      r->replayed++;
    }
  }
  if(off == r->size[seg])
    return 0;
  int damaged = !last;
  for(uint64 p = off + 16; !damaged && p < r->size[seg]; p += 16){
    int status = read_wal_record(r->fd[seg], p, r->size[seg], &wal_buffer);
    if(status < 0)
      return -1;
    damaged = status;
  }
  if(damaged){
    printf("mygres: WAL segment %d is corrupt at offset=%l\n", seg, off);
    return -1;
  }
  if(verbose)
    printf("mygres: discard incomplete WAL tail, %l bytes\n",
           r->size[seg] - off);
  return 0;
}

// Replay every record at or above checkpoint_lsn into shared memory.
static int
redo_wal(struct shm_state *s, int verbose)
{
  struct redo_state r;
  struct stat st;
  int result = -1;

  memset(&r, 0, sizeof(r));
  r.fd[0] = open(WAL_PATH, O_RDONLY);
  r.fd[1] = open(WAL_PATH1, O_RDONLY);
  for(uint i = 0; i < 2; i++){
    if(r.fd[i] < 0 || fstat(r.fd[i], &st) < 0){
      printf("mygres: cannot open %s\n", wal_path(i));
      goto out;
    }
    r.size[i] = st.size;
    r.first[i] = read_wal_record(r.fd[i], 0, st.size, &wal_buffer);
    if(r.first[i] < 0){
      printf("mygres: WAL read error in segment %d\n", i);
      goto out;
    }
    r.first_lsn[i] = wal_buffer.lsn;
  }

  // Records go to one segment until a checkpoint switches to the other, so
  // the lower LSN is older.  A segment without any complete record can only
  // hold the append that was interrupted, which makes it the newer one.
  uint older = 0;
  if(r.first[1] && (!r.first[0] || r.first_lsn[1] < r.first_lsn[0]))
    older = 1;
  uint newer = !older;
  // A finished checkpoint that did not get to empty the older segment.
  int skip = r.first[newer] && r.first_lsn[newer] <= s->checkpoint_lsn;
  if(!skip && redo_segment(s, &r, older, r.size[newer] == 0, verbose) < 0)
    goto out;
  if(redo_segment(s, &r, newer, 1, verbose) < 0)
    goto out;

  if(r.lsn > s->next_lsn)
    s->next_lsn = r.lsn;
  s->seg_size[0] = r.size[0];
  s->seg_size[1] = r.size[1];
  s->cur_seg = newer;
  if(r.replayed){
    s->recoveries++;
    if(verbose)
      printf("mygres: WAL REDO records=%l lsn=%l..%l tx=%l\n", r.replayed,
             s->checkpoint_lsn, s->next_lsn, s->db_txid);
  }
  result = 0;
out:
  for(uint i = 0; i < 2; i++)
    if(r.fd[i] >= 0)
      close(r.fd[i]);
  return result;
}

// Load main.db, replay the log on top, write the result back and start with an
// empty log.  Nothing on disk changes before the result has been validated,
// and a crash in here just repeats the work.  The caller has exclusive use of
// the files; ready == 0 keeps every other process away from the shared rows.
static int
recover_database(struct database *db, int verbose)
{
  struct shm_state *s = db->shm;
  s->ready = 0;
  s->wal_failed = WAL_UNKNOWN;
  int fd = open(DB_PATH, O_RDONLY);
  if(fd < 0 || read_db_header(fd, &disk_header) < 0){
    if(fd >= 0)
      close(fd);
    return -1;
  }
  for(uint i = 0; i < HEAP_PAGES; i++)
    if(read_heap_page(fd, i, &s->rows[i * ROWS_PER_PAGE]) < 0){
      close(fd);
      return -1;
    }
  close(fd);
  memset(s->dirty, 0, sizeof(s->dirty));
  s->db_txid = disk_header.txid;
  s->nrows = disk_header.nrows;

  int upgrade = disk_header.version != DB_VERSION;
  if(upgrade){
    // Version 2 used the same records but only the first segment.
    fd = open(WAL_PATH1, O_CREATE | O_RDWR);
    if(fd < 0)
      return -1;
    close(fd);
  }
  if(disk_header.version == DB_VERSION_PAGE_WAL){
    // Version 1 kept no LSN, and its log is empty after any completed commit.
    // A pending page can only be replayed by the old program.
    struct stat st;
    fd = open(WAL_PATH, O_RDONLY);
    int bad = fd < 0 || fstat(fd, &st) < 0 || st.size != 0;
    if(fd >= 0)
      close(fd);
    if(bad){
      printf("mygres: version 1 database has a pending WAL; "
             "start the old mygresd once before upgrading\n");
      return -1;
    }
    disk_header.checkpoint_lsn = 0;
  }
  s->checkpoint_lsn = s->next_lsn = disk_header.checkpoint_lsn;
  if(redo_wal(s, verbose) < 0)
    return -1;

  // Checked after REDO: a row torn by a checkpoint has been replaced by now.
  uint64 count = 0;
  for(uint i = 0; i < MAX_ROWS; i++){
    if(!valid_row(&s->rows[i])){
      printf("mygres: corrupt row slot=%d\n", i);
      return -1;
    }
    if(s->rows[i].state == ROW_USED)
      count++;
  }
  if(count != s->nrows){
    printf("mygres: expected rows=%l but found=%l\n", s->nrows, count);
    return -1;
  }
  if(rebuild_index(s) < 0)
    return -1;

  if(upgrade || s->seg_size[0] > 0 || s->seg_size[1] > 0){
    // Older segment first: the newer one alone is still a valid log.
    if(write_heap(s->rows, s->dirty, s->next_lsn, s->db_txid, s->nrows) < 0 ||
       truncate_wal(!s->cur_seg, 0) < 0 || truncate_wal(s->cur_seg, 0) < 0)
      return -1;
    memset(s->dirty, 0, sizeof(s->dirty));
    s->checkpoint_lsn = s->next_lsn;
    s->checkpoints++;
  }
  s->cur_seg = 0;
  s->seg_size[0] = s->seg_size[1] = 0;
  s->seg_start[0] = s->next_lsn;
  s->active_buf = 0;
  s->buf_used[0] = s->buf_used[1] = 0;
  s->durable_txid = s->db_txid;
  s->last_delete_txid = 0;
  s->ckpt_requested = 0;
  s->header_unsure = 0;
  s->wal_failed = WAL_OK;
  __sync_synchronize();
  s->ready = 1;
  return 0;
}

// Build the authoritative shared buffer pool before fork().  Every backend
// inherits these mappings and therefore sees the same physical pages.  No
// independently exec'd client can attach to this anonymous main area.
static int
create_postmaster_database(struct database *db, int verbose)
{
  memset(db, 0, sizeof(*db));
  db->shm_bytes = roundup_page(sizeof(struct shm_state));

  int fd = open(DB_PATH, O_RDONLY);
  if(fd < 0 || read_db_header(fd, &disk_header) < 0){
    if(fd >= 0)
      close(fd);
    printf("mygres: database is not initialized; run 'mygres init'\n");
    return -1;
  }
  close(fd);

  db->shm = mmap(0, db->shm_bytes, PROT_READ | PROT_WRITE,
                 MAP_SHARED | MAP_ANONYMOUS, -1, 0);
  if(db->shm == MAP_FAILED){
    db->shm = 0;
    return -1;
  }

  memset((void *)db->shm, 0, sizeof(*db->shm));
  db->shm->magic = SHM_MAGIC;
  db->shm->version = DB_VERSION;
  if(recover_database(db, verbose) < 0){
    printf("mygres: recovery failed; database files left for inspection\n");
    munmap(db->shm, db->shm_bytes);
    db->shm = 0;
    return -1;
  }
  return 0;
}

static void
destroy_postmaster_database(struct database *db)
{
  if(db->shm){
    munmap(db->shm, db->shm_bytes);
    db->shm = 0;
  }
}

static int
initialize_database(void)
{
  ensure_directories();
  // Order matters.  Emptying main.db first invalidates it, the log goes next,
  // and the header comes last: a crash leaves the old database or none, never
  // a new one that would replay the old log.
  int fd = open(DB_PATH, O_CREATE | O_RDWR | O_TRUNC);
  if(fd < 0)
    return -1;
  int ok = 1;
  for(uint i = 0; i < 2; i++){
    int wal = open(wal_path(i), O_CREATE | O_RDWR | O_TRUNC);
    ok = ok && wal >= 0 && fsync(wal) == 0;
    if(wal >= 0)
      close(wal);
  }

  memset(&disk_header, 0, sizeof(disk_header));
  disk_header.magic = DB_MAGIC;
  disk_header.version = DB_VERSION;
  disk_header.row_size = sizeof(struct db_row);
  disk_header.max_rows = MAX_ROWS;
  seal_header(&disk_header);
  uint64 bytes = PAGE_SIZE + (uint64)MAX_ROWS * sizeof(struct db_row);
  ok = ok && ftruncate(fd, bytes) == 0 &&
       pwrite(fd, &disk_header, sizeof(disk_header), 0) ==
         sizeof(disk_header) && fsync(fd) == 0;
  close(fd);
  if(!ok)
    return -1;

  // Remove the old file-backed main shared area from pre-postmaster builds.
  // The new server creates its main area anonymously on every start.
  unlink(OLD_SHM_PATH);
  printf("mygres: initialized %s rows=%d\n", DB_PATH, MAX_ROWS);
  return 0;
}

static int
allocate_row_slot(struct shm_state *s, struct wal_record *pending)
{
  int tomb = -1;
  for(uint i = 0; i < MAX_ROWS; i++){
    int reserved = 0;
    for(uint j = 0; j < pending->nops; j++)
      if(pending->ops[j].slot == i){
        reserved = 1;
        break;
      }
    if(reserved)
      continue;
    if(s->rows[i].state == ROW_FREE)
      return tomb >= 0 ? tomb : (int)i;
    if(s->rows[i].state == ROW_TOMB && tomb < 0)
      tomb = i;
  }
  return tomb;
}

// Returns the index of the operation in tx->ops, or -1.
static int
tx_stage(struct transaction *tx, uint32 type, uint32 key, uint64 value)
{
  if(!tx->active)
    return -1;
  // Last operation for one key wins within the transaction.
  for(uint i = 0; i < tx->nops; i++)
    if(tx->ops[i].key == key){
      tx->ops[i].type = type;
      tx->ops[i].value = value;
      return i;
    }
  if(tx->nops >= MAX_TX_OPS)
    return -1;
  tx->ops[tx->nops].type = type;
  tx->ops[tx->nops].key = key;
  tx->ops[tx->nops].value = value;
  return tx->nops++;
}

// This SQL session's entry in staged[], or 0 for the other processes.
static struct staged_tx *
my_staged(struct database *db)
{
  return db->self >= MAX_WORKERS && db->self < MAX_BACKENDS ?
         &db->shm->staged[db->self - MAX_WORKERS] : 0;
}

// Show operation i of the transaction to read-uncommitted sessions.
static void
tx_publish(struct database *db, struct transaction *tx, int i)
{
  struct shm_state *s = db->shm;
  struct staged_tx *staged = my_staged(db);
  if(staged == 0)
    return;
  shared_lock(&s->lock);
  staged->ops[i].type = tx->ops[i].type;
  staged->ops[i].key = tx->ops[i].key;
  staged->ops[i].value = tx->ops[i].value;
  staged->ops[i].seq = ++s->staged_seq;
  staged->nops = tx->nops;
  shared_unlock(&s->lock);
}

// Forget a transaction, committed or not.
static void
tx_end(struct database *db, struct transaction *tx)
{
  struct staged_tx *staged = my_staged(db);
  if(staged){
    shared_lock(&db->shm->lock);
    staged->nops = 0;
    shared_unlock(&db->shm->lock);
  }
  if(tx->snapshot)
    free(tx->snapshot);
  memset(tx, 0, sizeof(*tx));
}

static int
tx_uses_snapshot(struct transaction *tx)
{
  return tx->active && (tx->isolation == ISO_REPEATABLE_READ ||
                        tx->isolation == ISO_SERIALIZABLE);
}

// Copy the table at the first statement of a snapshot transaction.  Everything
// in the copy is durable before it is used, so no crash can take it back.
static int
tx_take_snapshot(struct database *db, struct transaction *tx)
{
  struct shm_state *s = db->shm;
  if(!tx_uses_snapshot(tx) || tx->snapshot)
    return 0;
  struct db_row *rows = malloc(sizeof(s->rows));
  if(rows == 0)
    return -1;
  shared_lock(&s->lock);
  memmove(rows, s->rows, sizeof(s->rows));
  uint64 txid = s->db_txid;
  if(wait_durable(db, txid) < 0){
    free(rows);
    return -1;
  }
  tx->snapshot = rows;
  tx->snapshot_txid = txid;
  return 0;
}

static struct db_row *
snapshot_lookup(struct transaction *tx, uint32 key)
{
  for(uint i = 0; i < MAX_ROWS; i++)
    if(tx->snapshot[i].state == ROW_USED && tx->snapshot[i].key == key)
      return &tx->snapshot[i];
  return 0;
}

// Has another commit changed this key since the snapshot?  Lock held.
static int
key_changed(struct shm_state *s, struct transaction *tx, uint32 key)
{
  struct db_row *old = snapshot_lookup(tx, key);
  int slot = index_lookup(s, key, 0);
  if(old == 0 || slot < 0)
    return old != 0 || slot >= 0;
  return old->txid != s->rows[slot].txid;
}

// First committer wins.  Repeatable read checks the keys it writes, which
// prevents lost updates but allows write skew.  Serializable also checks what
// it read: if nothing changed, the transaction could just as well have run
// entirely at its commit.  One that only reads belongs at its snapshot.
static int
tx_conflicts(struct shm_state *s, struct transaction *tx)
{
  if(tx->snapshot == 0 || tx->nops == 0)
    return 0;
  if(tx->read_all && s->db_txid != tx->snapshot_txid)
    return 1;
  for(uint i = 0; i < tx->nops; i++)
    if(key_changed(s, tx, tx->ops[i].key))
      return 1;
  for(uint i = 0; i < tx->nreads; i++)
    if(key_changed(s, tx, tx->reads[i]))
      return 1;
  return 0;
}

// Returns 0 once the transaction is durable in the log, TX_CONFLICT if its
// snapshot is out of date, -1 on any other failure.  wal_only does not ask
// for a checkpoint, to keep the change out of main.db for a crash test.
static int
tx_commit(struct database *db, struct transaction *tx, int wal_only)
{
  struct shm_state *s = db->shm;
  if(!tx->active)
    return -1;
  shared_lock(&s->lock);
  if(!s->ready){
    shared_unlock(&s->lock);
    printf("mygres: database is not accepting commits\n");
    return -1;
  }
  if(tx_conflicts(s, tx)){
    shared_unlock(&s->lock);
    return TX_CONFLICT;
  }

  memset(&wal_buffer, 0, sizeof(wal_buffer));
  wal_buffer.magic = WAL_MAGIC;
  wal_buffer.lsn = db->shm->next_lsn;
  wal_buffer.txid = db->shm->db_txid + 1;
  wal_buffer.target_count = db->shm->nrows;

  for(uint i = 0; i < tx->nops; i++){
    struct tx_op *op = &tx->ops[i];
    int slot = index_lookup(db->shm, op->key, 0);
    if(op->type == OP_DELETE && slot < 0)
      continue;
    if(op->type == OP_PUT && slot < 0){
      // Earlier operations in the same transaction have not yet been
      // published into shared rows.  Treat their WAL slots as reservations,
      // otherwise two new keys in one COMMIT both choose the same free row.
      slot = allocate_row_slot(db->shm, &wal_buffer);
      if(slot < 0){
        shared_unlock(&db->shm->lock);
        printf("mygres: table is full\n");
        return -1;
      }
      wal_buffer.target_count++;
    } else if(op->type == OP_DELETE){
      wal_buffer.target_count--;
    }

    struct wal_op *wo = &wal_buffer.ops[wal_buffer.nops++];
    wo->type = op->type;
    wo->slot = slot;
    memset(&wo->row, 0, sizeof(wo->row));
    wo->row.state = op->type == OP_PUT ? ROW_USED : ROW_TOMB;
    wo->row.key = op->key;
    wo->row.value = op->value;
    wo->row.txid = wal_buffer.txid;
    seal_row(&wo->row);
  }

  if(wal_buffer.nops == 0){
    tx->active = 0;
    shared_unlock(&db->shm->lock);
    return 0;
  }

  // Later transactions may build on these rows right away.  They follow in the
  // log, so they cannot become durable without this one.  Readers wait.
  seal_wal(&wal_buffer);
  uint buf = s->active_buf;
  memmove(s->wal_buf[buf] + s->buf_used[buf], &wal_buffer, wal_buffer.length);
  s->buf_used[buf] += wal_buffer.length;
  s->next_lsn += wal_buffer.length;
  apply_wal_to_shared(s, &wal_buffer);
  rebuild_index(s);
  if(my_staged(db))
    my_staged(db)->nops = 0;      // now in rows[]
  if(wait_durable(db, wal_buffer.txid) < 0)
    return -1;
  tx->active = 0;

  shared_lock(&s->lock);
  s->commits++;
  int request = !wal_only && !s->ckpt_requested &&
                s->seg_size[s->cur_seg] >= WAL_CHECKPOINT_BYTES;
  if(request)
    s->ckpt_requested = 1;
  shared_unlock(&s->lock);
  if(request)
    sync_signal(s->ckpt_sem, 1);
  if(wal_only)
    printf("mygres: WAL durable tx=%l lsn=%l operations=%d; "
           "DB pages not written\n",
           wal_buffer.txid, wal_buffer.lsn, wal_buffer.nops);
  return 0;
}

// 0 found, 1 absent, -1 error.
static int
db_get(struct database *db, uint32 key, uint64 *value, uint64 *txid)
{
  shared_lock(&db->shm->lock);
  if(!db->shm->ready){
    shared_unlock(&db->shm->lock);
    return -1;
  }
  int slot = index_lookup(db->shm, key, 1);
  // Never report a state that a crash could still take back: wait for the
  // transaction that wrote the row, or that may have removed it.
  uint64 needed = db->shm->last_delete_txid;
  if(slot >= 0){
    needed = db->shm->rows[slot].txid;
    *value = db->shm->rows[slot].value;
    if(txid)
      *txid = needed;
  }
  if(wait_durable(db, needed) < 0)
    return -1;
  return slot >= 0 ? 0 : 1;
}

#define TX_READ_ROWS (MAX_ROWS + (MAX_CONNS + 1) * MAX_TX_OPS)

// Lay one uncommitted change over the rows collected so far.  seq is kept in
// row->reserved, so an older change of the same key does not replace a newer.
static uint
overlay_op(struct db_row *out, uint count, uint32 type, uint32 key,
           uint64 value, uint32 seq)
{
  uint i = 0;
  while(i < count && out[i].key != key)
    i++;
  if(i == count){
    memset(&out[i], 0, sizeof(out[i]));
    out[i].key = key;
    count++;
  } else if(seq < out[i].reserved)
    return count;
  out[i].state = type == OP_PUT ? ROW_USED : ROW_TOMB;
  out[i].value = value;
  out[i].reserved = seq;
  return count;
}

// Collect the rows that a statement may see: one key, or the whole table when
// key is 0.  out has room for TX_READ_ROWS.  Returns their number or -1.
//
//   read uncommitted   shared rows plus the staged changes of every session
//   read committed     shared rows, once the log has them on disk
//   repeatable read    the copy made by the first statement
//   serializable       the same, and remember what was read
//
// A transaction always sees its own changes on top.
static int
tx_read(struct database *db, struct transaction *tx, uint32 *key,
        struct db_row *out)
{
  struct shm_state *s = db->shm;
  uint count = 0;

  if(tx_uses_snapshot(tx)){
    if(tx_take_snapshot(db, tx) < 0)
      return -1;
    for(uint i = 0; i < MAX_ROWS; i++)
      if(tx->snapshot[i].state == ROW_USED &&
         (key == 0 || tx->snapshot[i].key == *key))
        out[count++] = tx->snapshot[i];
    if(tx->isolation == ISO_SERIALIZABLE){
      if(key && tx->nreads < MAX_TX_READS)
        tx->reads[tx->nreads++] = *key;
      else
        tx->read_all = 1;
    }
  } else {
    uint64 needed;
    shared_lock(&s->lock);
    if(key){
      int slot = index_lookup(s, *key, 1);
      needed = s->last_delete_txid;
      if(slot >= 0){
        out[count++] = s->rows[slot];
        needed = s->rows[slot].txid;
      }
    } else {
      needed = s->db_txid;
      for(uint i = 0; i < MAX_ROWS; i++)
        if(s->rows[i].state == ROW_USED)
          out[count++] = s->rows[i];
    }
    if(tx->isolation == ISO_READ_UNCOMMITTED){
      for(uint c = 0; c < MAX_CONNS; c++)
        for(uint i = 0; i < s->staged[c].nops; i++){
          struct staged_op *op = &s->staged[c].ops[i];
          if(key == 0 || op->key == *key)
            count = overlay_op(out, count, op->type, op->key, op->value,
                               op->seq);
        }
      needed = 0;                 // not even durable: a crash may undo it
    }
    if(wait_durable(db, needed) < 0)
      return -1;
  }

  for(uint i = 0; tx->active && i < tx->nops; i++)
    if(key == 0 || tx->ops[i].key == *key)
      count = overlay_op(out, count, tx->ops[i].type, tx->ops[i].key,
                         tx->ops[i].value, 0xffffffffU);
  uint live = 0;
  for(uint i = 0; i < count; i++)
    if(out[i].state == ROW_USED)
      out[live++] = out[i];
  return live;
}

static int
scan_database(struct database *db, int verbose)
{
  uint64 count = 0;
  shared_lock(&db->shm->lock);
  for(uint i = 0; i < MAX_ROWS; i++)
    if(db->shm->rows[i].state == ROW_USED){
      count++;
      if(verbose)
        printf("key=%d value=%l xmin=%l slot=%d\n",
               db->shm->rows[i].key, db->shm->rows[i].value,
               db->shm->rows[i].txid, i);
    }
  uint64 expected = db->shm->nrows;
  uint64 txid = db->shm->db_txid;
  int ready = wait_durable(db, txid) == 0;
  printf("mygres: txid=%l rows=%l scanned=%l\n", txid, expected, count);
  return ready && count == expected ? 0 : -1;
}

// Validate the shared rows, and main.db against them.  Dirty pages may lag
// behind on disk; every clean page must match exactly.  Runs in the
// checkpointer, so main.db cannot change underneath.
static int
check_database(struct database *db)
{
  struct shm_state *s = db->shm;
  uchar dirty[HEAP_PAGES];
  uint64 count = 0;
  uint ndirty = 0;
  int bad = 0;

  shared_lock(&s->lock);
  int ready = s->ready;
  uint64 nrows = s->nrows, txid = s->db_txid, lsn = s->next_lsn;
  uint64 checkpoint_lsn = s->checkpoint_lsn;
  int header_unsure = s->header_unsure;
  memmove(snapshot_rows, s->rows, sizeof(s->rows));
  memmove(dirty, s->dirty, sizeof(dirty));
  for(uint i = 0; ready && i < MAX_ROWS; i++)
    if(s->rows[i].state == ROW_USED){
      count++;
      if(index_lookup(s, s->rows[i].key, 0) != (int)i)
        bad++;
    }
  shared_unlock(&s->lock);

  if(bad || count != nrows)
    printf("mygres: expected rows=%l found=%l bad index entries=%d\n",
           nrows, count, bad);
  for(uint i = 0; ready && i < MAX_ROWS; i++)
    if(!valid_row(&snapshot_rows[i])){
      printf("mygres: corrupt row slot=%d\n", i);
      bad++;
    }
  int fd = open(DB_PATH, O_RDONLY);
  if(fd < 0 || read_db_header(fd, &disk_header) < 0 ||
     (disk_header.checkpoint_lsn != checkpoint_lsn && !header_unsure)){
    printf("mygres: database header does not match shared memory\n");
    bad++;
  }
  for(uint i = 0; ready && fd >= 0 && i < HEAP_PAGES; i++){
    if(dirty[i]){
      ndirty++;
      continue;
    }
    if(read_heap_page(fd, i, disk_page) < 0 ||
       memcmp(disk_page, &snapshot_rows[i * ROWS_PER_PAGE], PAGE_SIZE) != 0){
      printf("mygres: heap page %d differs from shared memory\n", i);
      bad++;
    }
  }
  if(fd >= 0)
    close(fd);
  int ok = ready && !bad && count == nrows;
  printf("mygres: CHECK %s txid=%l rows=%l dirty-pages=%d "
         "wal-lsn=%l checkpoint-lsn=%l\n", ok ? "PASS" : "FAIL",
         txid, count, ndirty, lsn, checkpoint_lsn);
  return ok ? 0 : -1;
}

// Checkpointer only: become the owner of WAL file I/O.  Lock held.  While
// ckpt_waiting is set no backend starts another flush, so this cannot starve.
static int
acquire_flush(struct shm_state *s)
{
  s->ckpt_waiting = 1;
  while(s->flushing){
    shared_unlock(&s->lock);
    int r = sync_wait(s->ckpt_sem);
    shared_lock(&s->lock);
    if(r < 0)
      return -1;
  }
  s->ckpt_waiting = 0;
  s->flushing = 1;
  return 0;
}

// Copy the dirty pages at one instant, make the log durable up to it, and then
// write main.db while commits continue in the other segment.
static int
run_checkpoint(struct database *db)
{
  struct shm_state *s = db->shm;
  uchar pages[HEAP_PAGES];
  int r = -1;

  shared_lock(&s->lock);
  if(!s->ready || acquire_flush(s) < 0){
    shared_unlock(&s->lock);
    return -1;
  }
  uint other = !s->cur_seg;
  if(!s->ready || s->next_lsn == s->checkpoint_lsn){
    r = s->ready ? 0 : -1;
    release_flush(db);
    shared_unlock(&s->lock);
    return r;
  }
  // The last checkpoint finished but could not empty its segment.
  if(s->seg_size[other] && s->checkpoint_lsn >= s->seg_start[s->cur_seg]){
    shared_unlock(&s->lock);
    r = truncate_wal(other, 0);
    shared_lock(&s->lock);
    if(r < 0){
      release_flush(db);
      shared_unlock(&s->lock);
      return -1;
    }
    s->seg_size[other] = 0;
  }

  uint64 lsn = s->next_lsn, txid = s->db_txid, nrows = s->nrows;
  memmove(pages, s->dirty, sizeof(pages));
  memset(s->dirty, 0, sizeof(s->dirty));
  for(uint i = 0; i < HEAP_PAGES; i++)
    if(pages[i])
      memmove(&snapshot_rows[i * ROWS_PER_PAGE], &s->rows[i * ROWS_PER_PAGE],
              PAGE_SIZE);
  // If an earlier checkpoint failed, the other segment is still needed; stay
  // in this one until main.db has caught up.
  r = flush_group(db, s->seg_size[other] == 0);
  release_flush(db);
  shared_unlock(&s->lock);
  if(r < 0)
    return -1;                    // recovery rebuilds the dirty map

  if(write_heap(snapshot_rows, pages, lsn, txid, nrows) < 0){
    shared_lock(&s->lock);
    for(uint i = 0; i < HEAP_PAGES; i++)
      s->dirty[i] |= pages[i];
    s->header_unsure = 1;         // REDO works from either header
    shared_unlock(&s->lock);
    return -1;
  }
  shared_lock(&s->lock);
  s->checkpoint_lsn = lsn;
  s->header_unsure = 0;
  s->checkpoints++;
  other = !s->cur_seg;
  shared_unlock(&s->lock);

  // If this fails, REDO skips the segment and the next checkpoint retries.
  if(truncate_wal(other, 0) == 0){
    shared_lock(&s->lock);
    s->seg_size[other] = 0;
    shared_unlock(&s->lock);
  }
  return 0;
}

// Throw shared memory away and rebuild it from disk.
static int
run_recovery(struct database *db)
{
  struct shm_state *s = db->shm;
  shared_lock(&s->lock);
  if(acquire_flush(s) < 0){
    shared_unlock(&s->lock);
    return -1;
  }
  // Commits may queue up while the lock is dropped for a flush.
  while(s->ready && s->buf_used[s->active_buf])
    flush_group(db, 0);
  s->ready = 0;
  shared_unlock(&s->lock);
  int r = recover_database(db, 1);
  shared_lock(&s->lock);
  release_flush(db);
  shared_unlock(&s->lock);
  if(r < 0)
    printf("mygres: recovery failed; database files left for inspection\n");
  return r;
}

// The only process that writes main.db while the server runs.
static void
checkpointer_loop(struct database *db)
{
  struct shm_state *s = db->shm;
  db->self = MAX_BACKENDS;        // no entry in waiters[]
  for(;;){
    uint kind[MAX_BACKENDS], any[WAIT_RECOVER + 1];
    int result[WAIT_RECOVER + 1];
    memset(any, 0, sizeof(any));
    shared_lock(&s->lock);
    for(uint i = 0; i < MAX_BACKENDS; i++){
      struct waiter *w = &s->waiters[i];
      kind[i] = w->state == WAIT_PENDING && w->kind != WAIT_FLUSH ? w->kind : 0;
      any[kind[i]] = 1;
    }
    int work = any[WAIT_CHECKPOINT] || any[WAIT_CHECK] || any[WAIT_RECOVER];
    if(s->wal_failed == WAL_RETRY)
      any[WAIT_RECOVER] = work = 1;
    if(s->ckpt_requested)
      any[WAIT_CHECKPOINT] = work = 1;
    shared_unlock(&s->lock);
    if(!work){
      if(sync_wait(s->ckpt_sem) < 0)
        exit(1);
      continue;
    }

    if(any[WAIT_RECOVER])
      result[WAIT_RECOVER] = run_recovery(db);
    if(any[WAIT_CHECKPOINT]){
      result[WAIT_CHECKPOINT] = run_checkpoint(db);
      if(result[WAIT_CHECKPOINT] < 0)
        printf("mygres: checkpoint failed; keeping WAL\n");
    }
    if(any[WAIT_CHECK])
      result[WAIT_CHECK] = check_database(db);

    shared_lock(&s->lock);
    // Cleared even on failure: the next commit asks again.
    if(any[WAIT_CHECKPOINT])
      s->ckpt_requested = 0;
    for(uint i = 0; i < MAX_BACKENDS; i++)
      if(kind[i]){
        s->waiters[i].state = result[kind[i]] == 0 ? WAIT_DONE : WAIT_FAILED;
        sync_signal(s->waiters[i].sem, 1);
      }
    shared_unlock(&s->lock);
  }
}

// Have the checkpointer do something, and wait for the result.
static int
ask_checkpointer(struct database *db, uint32 kind)
{
  struct shm_state *s = db->shm;
  struct waiter *w = &s->waiters[db->self];
  shared_lock(&s->lock);
  w->kind = kind;
  w->state = WAIT_PENDING;
  sync_signal(s->ckpt_sem, 1);
  while(w->state == WAIT_PENDING){
    shared_unlock(&s->lock);
    int r = sync_wait(w->sem);
    shared_lock(&s->lock);
    if(r < 0)
      w->state = WAIT_FAILED;
  }
  int ok = w->state == WAIT_DONE;
  w->state = WAIT_IDLE;
  shared_unlock(&s->lock);
  return ok ? 0 : -1;
}

static void
fill_stats(struct database *db, struct ipc_response *response)
{
  shared_lock(&db->shm->lock);
  response->txid = db->shm->db_txid;
  response->rows = db->shm->nrows;
  response->commits = db->shm->commits;
  response->recoveries = db->shm->recoveries;
  response->index_hits = db->shm->index_hits;
  response->index_misses = db->shm->index_misses;
  response->checkpoints = db->shm->checkpoints;
  response->wal_flushes = db->shm->wal_flushes;
  response->next_lsn = db->shm->next_lsn;
  response->checkpoint_lsn = db->shm->checkpoint_lsn;
  shared_unlock(&db->shm->lock);
}

static void
process_ipc_request(struct database *db, struct ipc_request *request,
                    struct ipc_response *response)
{
  struct transaction tx;
  uint64 value = 0, txid = 0;

  memset(response, 0, sizeof(*response));
  response->status = -1;
  switch(request->command){
  case IPC_PING:
    response->status = 0;
    break;
  case IPC_GET:
    response->key = request->key;
    response->status = db_get(db, request->key, &value, &txid);
    response->value = value;
    response->row_txid = txid;
    break;
  case IPC_COMMIT:
  case IPC_PREPARE:
    if(request->nops > MAX_TX_OPS)
      break;
    memset(&tx, 0, sizeof(tx));
    tx.active = 1;
    tx.nops = request->nops;
    for(uint i = 0; i < tx.nops; i++){
      if(request->ops[i].type != OP_PUT &&
         request->ops[i].type != OP_DELETE)
        return;
      tx.ops[i] = request->ops[i];
    }
    response->status = tx_commit(db, &tx,
        request->command == IPC_PREPARE);
    break;
  case IPC_SCAN:
    response->status = scan_database(db, 1);
    break;
  case IPC_CHECK:
    response->status = ask_checkpointer(db, WAIT_CHECK);
    break;
  case IPC_STATS:
    response->status = 0;
    break;
  case IPC_CHECKPOINT:
    response->status = ask_checkpointer(db, WAIT_CHECKPOINT);
    break;
  case IPC_RECOVER:
    response->status = ask_checkpointer(db, WAIT_RECOVER);
    if(response->status == 0)
      response->status = ask_checkpointer(db, WAIT_CHECK);
    break;
  default:
    break;
  }
  fill_stats(db, response);
}

static struct ipc_state *
create_ipc_state(uint workers)
{
  int fd;
  struct ipc_state *ipc;

  ensure_directories();
  fd = open(IPC_PATH, O_CREATE | O_RDWR | O_TRUNC);
  if(fd < 0 || ftruncate(fd, PAGE_SIZE) < 0){
    if(fd >= 0)
      close(fd);
    return 0;
  }
  ipc = mmap(0, PAGE_SIZE, PROT_READ | PROT_WRITE, MAP_SHARED, fd, 0);
  close(fd);
  if(ipc == MAP_FAILED)
    return 0;
  memset(ipc, 0, PAGE_SIZE);
  ipc->magic = IPC_MAGIC;
  ipc->version = DB_VERSION;
  ipc->generation = (uint32)clock_us();
  ipc->postmaster_pid = getpid();
  ipc->nworkers = workers;
  for(uint i = 0; i < workers; i++){
    ipc->slots[i].request_sem = sync_create(SYNC_SEM, 0);
    ipc->slots[i].response_sem = sync_create(SYNC_SEM, 0);
    if(ipc->slots[i].request_sem < 0 || ipc->slots[i].response_sem < 0){
      for(uint j = 0; j <= i; j++){
        if(ipc->slots[j].request_sem >= 0)
          sync_destroy(ipc->slots[j].request_sem);
        if(ipc->slots[j].response_sem >= 0)
          sync_destroy(ipc->slots[j].response_sem);
      }
      munmap(ipc, PAGE_SIZE);
      unlink(IPC_PATH);
      return 0;
    }
  }
  return ipc;
}

static void
backend_loop(struct database *db, struct ipc_state *ipc, uint worker)
{
  struct ipc_slot *slot = &ipc->slots[worker];
  struct ipc_request request;
  struct ipc_response response;

  slot->worker_pid = getpid();
  __sync_synchronize();
  for(;;){
    if(sync_wait(slot->request_sem) < 0)
      break;
    if(slot->state != SLOT_REQUEST)
      continue;
    request = slot->request;
    process_ipc_request(db, &request, &response);
    slot->response = response;
    atomic_publish(&slot->state, SLOT_RESPONSE);
    if(sync_signal(slot->response_sem, 1) < 0)
      break;
  }
  exit(0);
}

static int
create_semaphores(struct shm_state *s)
{
  int ok = (s->ckpt_sem = sync_create(SYNC_SEM, 0)) >= 0;
  for(uint i = 0; i < MAX_BACKENDS; i++)
    ok = (s->waiters[i].sem = ok ? sync_create(SYNC_SEM, 0) : -1) >= 0 && ok;
  return ok ? 0 : -1;
}

static void
destroy_semaphore(int sem)
{
  // Refused while a dying process is still inside sync_wait().
  for(int i = 0; sem >= 0 && sync_destroy(sem) < 0 && i < 50; i++)
    usleep(2000);
}

static void
kill_process(int pid)
{
  if(pid > 1 && pid != getpid())
    kill(pid);
}

// Stop every server process and release the kernel objects.  Runs in the
// postmaster, or in the reaper once the postmaster is dead.  It must not take
// the shared lock: a process may have died holding it.  Dirty pages are simply
// dropped, because the log has everything that was committed.
static void
stop_server(struct database *db, struct ipc_state *ipc)
{
  struct shm_state *s = db->shm;
  s->shutdown = 1;
  s->ready = 0;
  atomic_publish(&ipc->ready, 0);
  for(uint i = 0; i < MAX_WORKERS; i++)
    kill_process(s->worker_pid[i]);
  kill_process(s->checkpointer_pid);
  kill_process(s->listener_pid);
  kill_process(s->reaper_pid);
  // Connection backends are children of their monitors, which clear the entry
  // once the process is really gone and can no longer touch the files.
  for(int tries = 0, left = 1; left && tries < 200; tries++){
    left = 0;
    for(uint i = 0; i < MAX_CONNS; i++)
      if(s->conn_pid[i]){
        left = 1;
        kill_process(s->conn_pid[i]);
      }
    if(left)
      usleep(5000);
  }
  while(wait(0) >= 0)
    ;
  // Clients whose backend is gone must not sleep forever.
  for(uint i = 0; i < ipc->nworkers; i++){
    if(ipc->slots[i].state != SLOT_IDLE)
      sync_signal(ipc->slots[i].response_sem, 1);
    destroy_semaphore(ipc->slots[i].request_sem);
    destroy_semaphore(ipc->slots[i].response_sem);
  }
  for(uint i = 0; i < MAX_BACKENDS; i++)
    destroy_semaphore(s->waiters[i].sem);
  destroy_semaphore(s->ckpt_sem);
  munmap(ipc, PAGE_SIZE);
  unlink(IPC_PATH);
}

// Nothing tells a child that its parent died, but the kernel closes the
// parent's end of this pipe.  Without the reaper, orphans would keep port 5432
// and could write the files behind the next server's back.
static void
reaper_loop(struct database *db, struct ipc_state *ipc, int death_fd)
{
  char byte;
  while(read(death_fd, &byte, 1) > 0)
    ;
  printf("mygres: postmaster died; stopping server processes\n");
  stop_server(db, ipc);
  exit(0);
}

static int
run_postmaster(uint workers)
{
  struct database db;
  struct ipc_state *ipc;
  int death[2], ok = 1;

  if(workers == 0 || workers > MAX_WORKERS){
    printf("mygres: workers must be between 1 and %d\n", MAX_WORKERS);
    return -1;
  }
  if(create_postmaster_database(&db, 1) < 0)
    return -1;
  if(pipe(death) < 0 || (ipc = create_ipc_state(workers)) == 0){
    destroy_postmaster_database(&db);
    return -1;
  }
  struct shm_state *s = db.shm;
  ok = create_semaphores(s) == 0;

  // Children: the workers, then checkpointer, pgwire listener and reaper.
  for(uint i = 0; ok && i < workers + 3; i++){
    int pid = fork();
    if(pid == 0){
      close(death[1]);
      if(i == workers + 2)
        reaper_loop(&db, ipc, death[0]);
      close(death[0]);
      if(i < workers){
        db.self = i;
        backend_loop(&db, ipc, i);
      }
      if(i == workers)
        checkpointer_loop(&db);
      pgwire_listener_loop(&db);
    }
    if(pid < 0)
      ok = 0;
    else if(i < workers)
      s->worker_pid[i] = pid;
    else if(i == workers)
      s->checkpointer_pid = pid;
    else if(i == workers + 1)
      s->listener_pid = pid;
    else
      s->reaper_pid = pid;
  }
  if(ok){
    ipc->checkpointer_pid = s->checkpointer_pid;
    atomic_publish(&ipc->ready, 1);
    printf("mygres: postmaster pid=%d anonymous-shared=%l bytes workers=%d\n",
           getpid(), db.shm_bytes, workers);
    printf("mygres: clients rendezvous through %s\n", IPC_PATH);
    printf("mygres: PostgreSQL wire protocol listening on TCP 5432\n");

    // Any child that exits may have left the shared area half modified, so the
    // whole server goes down.  The next start recovers from the log.
    int pid = wait(0);
    printf("mygres: server process %d died; shutting down\n", pid);
  } else
    printf("mygres: cannot start server processes\n");
  stop_server(&db, ipc);
  destroy_postmaster_database(&db);
  return -1;
}

static int
ipc_client_attach(struct ipc_client *client)
{
  int fd;
  memset(client, 0, sizeof(*client));
  client->bytes = PAGE_SIZE;
  fd = open(IPC_PATH, O_RDWR);
  if(fd < 0){
    printf("mygres: server is not running; start /bin/mygresd\n");
    return -1;
  }
  client->state = mmap(0, PAGE_SIZE, PROT_READ | PROT_WRITE,
                       MAP_SHARED, fd, 0);
  close(fd);
  if(client->state == MAP_FAILED){
    client->state = 0;
    return -1;
  }
  if(client->state->magic != IPC_MAGIC ||
     client->state->version != DB_VERSION || !client->state->ready ||
     client->state->nworkers == 0 ||
     client->state->nworkers > MAX_WORKERS){
    munmap(client->state, PAGE_SIZE);
    client->state = 0;
    printf("mygres: stale IPC page; restart /bin/mygresd\n");
    return -1;
  }
  client->next_request = ((uint64)(uint32)getpid()) << 32;
  return 0;
}

static void
ipc_client_detach(struct ipc_client *client)
{
  if(client->state){
    munmap(client->state, client->bytes);
    client->state = 0;
  }
}

static int
ipc_submit(struct ipc_client *client, struct ipc_request *request,
           struct ipc_response *response)
{
  struct ipc_slot *slot = 0;

  for(;;){
    if(!client->state->ready)
      return -1;
    for(uint i = 0; i < client->state->nworkers; i++)
      if(atomic_claim(&client->state->slots[i].state,
                      SLOT_IDLE, SLOT_CLAIMED)){
        slot = &client->state->slots[i];
        break;
      }
    if(slot)
      break;
    sched_yield();
  }

  slot->client_pid = getpid();
  slot->request_id = ++client->next_request;
  slot->request = *request;
  memset(&slot->response, 0, sizeof(slot->response));
  atomic_publish(&slot->state, SLOT_REQUEST);
  if(sync_signal(slot->request_sem, 1) < 0 ||
     sync_wait(slot->response_sem) < 0 || slot->state != SLOT_RESPONSE){
    atomic_publish(&slot->state, SLOT_IDLE);
    return -1;
  }
  *response = slot->response;
  atomic_publish(&slot->state, SLOT_IDLE);
  return 0;
}

static int
parse_u64(char *s, uint64 *out)
{
  if(!s || !*s)
    return -1;
  uint64 n = 0;
  for(; *s; s++){
    if(*s < '0' || *s > '9')
      return -1;
    n = n * 10 + (*s - '0');
  }
  *out = n;
  return 0;
}

// --------------------------------------------------------------------------
// PostgreSQL v3 frontend/backend protocol (trust authentication and the
// simple/extended query flows used by libpq, JDBC and pgx).
// --------------------------------------------------------------------------

#define PG_MAX_MESSAGE 2048
#define PG_SSL_REQUEST 80877103U
#define PG_GSS_REQUEST 80877104U
#define PG_PROTOCOL_3  196608U

static uint16
pg_be16(uint16 value)
{
  return (value << 8) | (value >> 8);
}

static uint32
pg_be32(uint32 value)
{
  return ((value & 0xffU) << 24) | ((value & 0xff00U) << 8) |
         ((value >> 8) & 0xff00U) | ((value >> 24) & 0xffU);
}

static uint16
pg_get16(uchar *buffer)
{
  uint16 value;
  memmove(&value, buffer, 2);
  return pg_be16(value);
}

static uint32
pg_get32(uchar *buffer)
{
  uint32 value;
  memmove(&value, buffer, 4);
  return pg_be32(value);
}

static int
pg_read_all(int fd, void *buffer, int length)
{
  int done = 0;
  while(done < length){
    int n = read(fd, (char *)buffer + done, length - done);
    if(n <= 0)
      return -1;
    done += n;
  }
  return 0;
}

static int
pg_write_all(int fd, void *buffer, int length)
{
  int done = 0;
  while(done < length){
    int n = write(fd, (char *)buffer + done, length - done);
    if(n <= 0)
      return -1;
    done += n;
  }
  return 0;
}

static int
pg_send(int fd, char type, void *payload, uint32 payload_length)
{
  uchar header[5];
  uint32 length = pg_be32(payload_length + 4);
  header[0] = type;
  memmove(header + 1, &length, sizeof(length));
  if(pg_write_all(fd, header, sizeof(header)) < 0)
    return -1;
  return payload_length ? pg_write_all(fd, payload, payload_length) : 0;
}

static int
pg_send_i32(int fd, char type, uint32 value)
{
  value = pg_be32(value);
  return pg_send(fd, type, &value, sizeof(value));
}

static int
pg_send_parameter(int fd, char *name, char *value)
{
  char payload[160];
  uint n = strlen(name) + 1, v = strlen(value) + 1;
  if(n + v > sizeof(payload))
    return -1;
  memmove(payload, name, n);
  memmove(payload + n, value, v);
  return pg_send(fd, 'S', payload, n + v);
}

static int
pg_send_ready(int fd, int transaction)
{
  char status = transaction ? 'T' : 'I';
  return pg_send(fd, 'Z', &status, 1);
}

static int
pg_send_command(int fd, char *tag)
{
  return pg_send(fd, 'C', tag, strlen(tag) + 1);
}

static int
pg_send_error(int fd, char *code, char *message)
{
  char payload[320];
  uint pos = 0;
  payload[pos++] = 'S';
  memmove(payload + pos, "ERROR", 6); pos += 6;
  payload[pos++] = 'V';
  memmove(payload + pos, "ERROR", 6); pos += 6;
  payload[pos++] = 'C';
  memmove(payload + pos, code, strlen(code) + 1); pos += strlen(code) + 1;
  payload[pos++] = 'M';
  uint n = strlen(message) + 1;
  if(pos + n + 1 > sizeof(payload))
    n = sizeof(payload) - pos - 1;
  memmove(payload + pos, message, n); pos += n;
  payload[pos++] = 0;
  // Positive means an ErrorResponse was delivered.  Extended-query callers
  // use it to enter the protocol's discard-until-Sync state; negative still
  // means the TCP connection itself failed.
  return pg_send(fd, 'E', payload, pos) < 0 ? -1 : 1;
}

static void
pg_put16(uchar *buffer, uint *position, uint16 value)
{
  value = pg_be16(value);
  memmove(buffer + *position, &value, 2);
  *position += 2;
}

static void
pg_put32(uchar *buffer, uint *position, uint32 value)
{
  value = pg_be32(value);
  memmove(buffer + *position, &value, 4);
  *position += 4;
}

static int
pg_add_field(uchar *buffer, uint *position, char *name, uint32 oid,
             uint16 width)
{
  uint n = strlen(name) + 1;
  if(*position + n + 18 > 512)
    return -1;
  memmove(buffer + *position, name, n); *position += n;
  pg_put32(buffer, position, 0);          // table OID
  pg_put16(buffer, position, 0);          // attribute number
  pg_put32(buffer, position, oid);        // type OID
  pg_put16(buffer, position, width);      // type width (-1 becomes 0xffff)
  pg_put32(buffer, position, 0xffffffffU);// type modifier
  pg_put16(buffer, position, 0);          // text format
  return 0;
}

static int
pg_send_row_description(int fd, int fields, char **names, uint32 *oids,
                        uint16 *widths)
{
  uchar payload[512];
  uint position = 0;
  pg_put16(payload, &position, fields);
  for(int i = 0; i < fields; i++)
    if(pg_add_field(payload, &position, names[i], oids[i], widths[i]) < 0)
      return -1;
  return pg_send(fd, 'T', payload, position);
}

static int
pg_send_data_row(int fd, int fields, char **values)
{
  uchar payload[512];
  uint position = 0;
  pg_put16(payload, &position, fields);
  for(int i = 0; i < fields; i++){
    if(values[i] == 0){
      pg_put32(payload, &position, 0xffffffffU);
      continue;
    }
    uint n = strlen(values[i]);
    if(position + 4 + n > sizeof(payload))
      return -1;
    pg_put32(payload, &position, n);
    memmove(payload + position, values[i], n);
    position += n;
  }
  return pg_send(fd, 'D', payload, position);
}

static void
pg_u64toa(uint64 value, char *buffer)
{
  char reverse[32];
  int n = 0;
  do {
    reverse[n++] = '0' + value % 10;
    value /= 10;
  } while(value);
  for(int i = 0; i < n; i++)
    buffer[i] = reverse[n - i - 1];
  buffer[n] = 0;
}

static int
pg_lower(int c)
{
  return c >= 'A' && c <= 'Z' ? c + ('a' - 'A') : c;
}

static char *
pg_skip_space(char *text)
{
  while(*text == ' ' || *text == '\t' || *text == '\r' || *text == '\n')
    text++;
  return text;
}

static int
pg_starts_with(char *text, char *prefix)
{
  text = pg_skip_space(text);
  while(*prefix)
    if(pg_lower(*text++) != pg_lower(*prefix++))
      return 0;
  return 1;
}

static int
pg_contains(char *text, char *needle)
{
  for(; *text; text++){
    char *a = text, *b = needle;
    while(*b && pg_lower(*a) == pg_lower(*b)){
      a++;
      b++;
    }
    if(*b == 0)
      return 1;
  }
  return 0;
}

static int
pg_numbers(char *text, uint64 *numbers, int maximum)
{
  int count = 0;
  while(*text && count < maximum){
    while(*text && (*text < '0' || *text > '9'))
      text++;
    if(!*text)
      break;
    uint64 value = 0;
    while(*text >= '0' && *text <= '9')
      value = value * 10 + (*text++ - '0');
    numbers[count++] = value;
  }
  return count;
}

static int
pg_send_text_result(int fd, char *name, char *value, char *tag, int describe)
{
  char *names[1] = { name };
  char *values[1] = { value };
  uint32 oids[1] = { 25 };                // TEXTOID
  uint16 widths[1] = { 0xffff };
  return (describe && pg_send_row_description(fd, 1, names, oids, widths) < 0) ||
         pg_send_data_row(fd, 1, values) < 0 ||
         pg_send_command(fd, tag) < 0 ? -1 : 0;
}

static int
pg_send_kv_result(int fd, struct db_row *rows, uint count, int describe)
{
  char *names[2] = { "key", "value" };
  uint32 oids[2] = { 23, 20 };             // INT4OID, INT8OID
  uint16 widths[2] = { 4, 8 };
  if(describe && pg_send_row_description(fd, 2, names, oids, widths) < 0)
    return -1;
  for(uint i = 0; i < count; i++){
    char key[24], value[32];
    char *values[2] = { key, value };
    pg_u64toa(rows[i].key, key);
    pg_u64toa(rows[i].value, value);
    if(pg_send_data_row(fd, 2, values) < 0)
      return -1;
  }
  char tag[32] = "SELECT ";
  pg_u64toa(count, tag + 7);
  return pg_send_command(fd, tag);
}

static int
pg_execute_select(int fd, struct database *db, struct transaction *tx,
                  char *sql, int describe)
{
  uint64 number[4];
  int n = pg_numbers(sql, number, 4);
  if(pg_contains(sql, "version()"))
    return pg_send_text_result(fd, "version",
      "mygres 0.1 (PostgreSQL 16.0 wire protocol)", "SELECT 1", describe);
  if(pg_contains(sql, "set_config"))
    return pg_send_text_result(fd, "set_config", "", "SELECT 1", describe);
  if(!pg_contains(sql, "from kv")){
    char value_buffer[32];
    pg_u64toa(n ? number[0] : 1, value_buffer);
    return pg_send_text_result(fd, "?column?", value_buffer, "SELECT 1", describe);
  }
  tx->queried = 1;
  int one = pg_contains(sql, "where");
  if(one && (n == 0 || number[n - 1] > 0xffffffffU))
    return pg_send_error(fd, "22P02", "invalid key");
  uint32 key = one ? number[n - 1] : 0;
  struct db_row *rows = malloc(TX_READ_ROWS * sizeof(struct db_row));
  if(rows == 0)
    return pg_send_error(fd, "53200", "out of memory");
  int count = tx_read(db, tx, one ? &key : 0, rows);
  int result = count < 0 ?
    pg_send_error(fd, "57P03", "database is not ready") :
    pg_send_kv_result(fd, rows, count, describe);
  free(rows);
  return result;
}

// Stage a change in the open transaction, or commit it at once.
static int
pg_change(struct database *db, struct transaction *tx, uint type, uint32 key,
          uint64 value)
{
  struct transaction one;
  if(tx->active){
    tx->queried = 1;
    if(tx_take_snapshot(db, tx) < 0)
      return -1;
    int i = tx_stage(tx, type, key, value);
    if(i < 0)
      return -1;
    tx_publish(db, tx, i);
    return 0;
  }
  memset(&one, 0, sizeof(one));
  one.active = 1;
  return tx_stage(&one, type, key, value) < 0 ? -1 : tx_commit(db, &one, 0);
}

struct pg_session {
  struct transaction tx;
  uint32 isolation;               // of transactions that do not name one
};

static char *isolation_name[] = {
  "read committed", "read uncommitted", "repeatable read", "serializable"
};

// The isolation level named in a statement, or -1.
static int
pg_isolation(char *sql)
{
  for(uint i = 0; i < 4; i++)
    if(pg_contains(sql, isolation_name[i]))
      return i;
  return -1;
}

static int
pg_execute_query(int fd, struct database *db, struct pg_session *session,
                 char *sql, int describe)
{
  struct transaction *tx = &session->tx;
  uint64 number[4];
  int n;
  sql = pg_skip_space(sql);
  if(*sql == 0)
    return pg_send(fd, 'I', 0, 0);
  if(pg_starts_with(sql, "begin") || pg_starts_with(sql, "start transaction")){
    if(tx->active)
      return pg_send_error(fd, "25001", "transaction already active");
    int isolation = session->isolation;
    if(pg_contains(sql, "isolation") && (isolation = pg_isolation(sql)) < 0)
      return pg_send_error(fd, "42601", "unknown isolation level");
    tx_end(db, tx);
    tx->active = 1;
    tx->isolation = isolation;
    return pg_send_command(fd, "BEGIN");
  }
  if(pg_starts_with(sql, "commit")){
    int status = tx->active ? tx_commit(db, tx, 0) : 0;
    tx_end(db, tx);               // a failed COMMIT ends the transaction too
    if(status == TX_CONFLICT)
      return pg_send_error(fd, "40001", "could not serialize access due to "
                                        "concurrent update; retry the transaction");
    return status < 0 ? pg_send_error(fd, "XX000", "commit failed") :
                        pg_send_command(fd, "COMMIT");
  }
  if(pg_starts_with(sql, "rollback")){
    tx_end(db, tx);
    return pg_send_command(fd, "ROLLBACK");
  }
  if(pg_starts_with(sql, "select")){
    // Outside a transaction every statement is one of its own.
    if(!tx->active)
      tx->isolation = session->isolation;
    return pg_execute_select(fd, db, tx, sql, describe);
  }
  if(pg_starts_with(sql, "show") && pg_contains(sql, "isolation"))
    return pg_send_text_result(fd, "transaction_isolation",
      isolation_name[tx->active && !pg_contains(sql, "default") ?
                     tx->isolation : session->isolation], "SHOW", describe);
  if(pg_starts_with(sql, "show"))
    return pg_send_text_result(fd, "setting", "on", "SHOW", describe);
  if(pg_starts_with(sql, "set ") && pg_contains(sql, "isolation")){
    int isolation = pg_isolation(sql);
    if(isolation < 0)
      return pg_send_error(fd, "42601", "unknown isolation level");
    // SET SESSION CHARACTERISTICS ... and SET default_transaction_isolation
    // apply to later transactions, SET TRANSACTION to the current one.
    if(pg_contains(sql, "characteristics") || pg_contains(sql, "default_"))
      session->isolation = isolation;
    else if(!tx->active)
      return pg_send_error(fd, "25P01", "SET TRANSACTION needs a transaction");
    else if(tx->queried)
      return pg_send_error(fd, "25001",
        "SET TRANSACTION ISOLATION LEVEL must be called before any query");
    else
      tx->isolation = isolation;
    return pg_send_command(fd, "SET");
  }
  if(pg_starts_with(sql, "set ") || pg_starts_with(sql, "reset "))
    return pg_send_command(fd, pg_starts_with(sql, "set ") ? "SET" : "RESET");

  n = pg_numbers(sql, number, 4);
  if(pg_starts_with(sql, "insert") && n >= 2 && number[0] <= 0xffffffffU){
    int status = pg_change(db, tx, OP_PUT, number[0], number[1]);
    return status < 0 ? pg_send_error(fd, "XX000", "insert failed") :
                        pg_send_command(fd, "INSERT 0 1");
  }
  if(pg_starts_with(sql, "update") && n >= 2 && number[1] <= 0xffffffffU){
    int status = pg_change(db, tx, OP_PUT, number[1], number[0]);
    return status < 0 ? pg_send_error(fd, "XX000", "update failed") :
                        pg_send_command(fd, "UPDATE 1");
  }
  if(pg_starts_with(sql, "delete") && n >= 1 && number[n - 1] <= 0xffffffffU){
    int status = pg_change(db, tx, OP_DELETE, number[n - 1], 0);
    return status < 0 ? pg_send_error(fd, "XX000", "delete failed") :
                        pg_send_command(fd, "DELETE 1");
  }
  if(pg_starts_with(sql, "create table"))
    return pg_send_command(fd, "CREATE TABLE");
  return pg_send_error(fd, "0A000", "SQL feature not supported by mygres");
}

static int
pg_startup(int fd)
{
  uchar message[PG_MAX_MESSAGE];
  for(;;){
    uint32 length, code;
    if(pg_read_all(fd, &length, 4) < 0)
      return -1;
    length = pg_be32(length);
    if(length < 8 || length > sizeof(message))
      return -1;
    if(pg_read_all(fd, message, length - 4) < 0)
      return -1;
    memmove(&code, message, 4);
    code = pg_be32(code);
    if(code == PG_SSL_REQUEST || code == PG_GSS_REQUEST){
      char no = 'N';
      if(pg_write_all(fd, &no, 1) < 0)
        return -1;
      continue;
    }
    if(code != PG_PROTOCOL_3){
      pg_send_error(fd, "08P01", "only PostgreSQL protocol 3.0 is supported");
      return -1;
    }
    break;
  }

  if(pg_send_i32(fd, 'R', 0) < 0 ||
     pg_send_parameter(fd, "server_version", "16.0-mygres") < 0 ||
     pg_send_parameter(fd, "server_encoding", "UTF8") < 0 ||
     pg_send_parameter(fd, "client_encoding", "UTF8") < 0 ||
     pg_send_parameter(fd, "DateStyle", "ISO, MDY") < 0 ||
     pg_send_parameter(fd, "integer_datetimes", "on") < 0 ||
     pg_send_parameter(fd, "standard_conforming_strings", "on") < 0)
    return -1;
  uint32 backend_key[2] = { pg_be32(getpid()), pg_be32((uint32)clock_us()) };
  return pg_send(fd, 'K', backend_key, sizeof(backend_key)) < 0 ? -1 :
         pg_send_ready(fd, 0);
}

#define PG_MAX_PARAMS 16

struct pg_extended_state {
  char statement[PG_MAX_MESSAGE];
  char portal[PG_MAX_MESSAGE];
  uint32 parameter_oid[PG_MAX_PARAMS];
  int parameter_count;
  int statement_valid;
  int portal_valid;
  int failed;
};

static char *
pg_cstring(uchar **cursor, uchar *end)
{
  char *value = (char *)*cursor;
  while(*cursor < end && **cursor)
    (*cursor)++;
  if(*cursor >= end)
    return 0;
  (*cursor)++;
  return value;
}

static int
pg_describe_query(int fd, char *sql)
{
  if(pg_starts_with(sql, "select") && pg_contains(sql, "from kv")){
    char *names[2] = { "key", "value" };
    uint32 oids[2] = { 23, 20 };
    uint16 widths[2] = { 4, 8 };
    return pg_send_row_description(fd, 2, names, oids, widths);
  }
  if(pg_starts_with(sql, "select") || pg_starts_with(sql, "show")){
    char *names[1] = { pg_contains(sql, "version()") ? "version" : "?column?" };
    uint32 oids[1] = { 25 };
    uint16 widths[1] = { 0xffff };
    return pg_send_row_description(fd, 1, names, oids, widths);
  }
  return pg_send(fd, 'n', 0, 0);          // NoData
}

static int
pg_parse_message(int fd, uchar *message, uint length,
                 struct pg_extended_state *extended)
{
  uchar *cursor = message, *end = message + length;
  char *name = pg_cstring(&cursor, end);
  char *sql = pg_cstring(&cursor, end);
  (void)name;                              // one active prepared statement
  if(name == 0 || sql == 0 || cursor + 2 > end)
    return pg_send_error(fd, "08P01", "malformed Parse message");
  int count = pg_get16(cursor);
  cursor += 2;
  if(count > PG_MAX_PARAMS || cursor + count * 4 > end)
    return pg_send_error(fd, "54000", "too many query parameters");
  if(strlen(sql) >= sizeof(extended->statement))
    return pg_send_error(fd, "54000", "prepared statement is too long");
  strcpy(extended->statement, sql);
  extended->parameter_count = count;
  for(int i = 0; i < count; i++, cursor += 4)
    extended->parameter_oid[i] = pg_get32(cursor);
  extended->statement_valid = 1;
  extended->portal_valid = 0;
  return pg_send(fd, '1', 0, 0);           // ParseComplete
}

static int
pg_parameter_text(char *output, uint output_size, uchar *data, uint length,
                  int format, uint32 oid)
{
  if(format == 0){
    if(length + 1 > output_size)
      return -1;
    memmove(output, data, length);
    output[length] = 0;
    return 0;
  }
  uint64 value;
  if((oid == 21 && length == 2))
    value = pg_get16(data);
  else if((oid == 23 && length == 4))
    value = pg_get32(data);
  else if(oid == 20 && length == 8)
    value = ((uint64)pg_get32(data) << 32) | pg_get32(data + 4);
  else
    return -1;
  pg_u64toa(value, output);
  return 0;
}

static int
pg_expand_parameters(char *output, uint output_size, char *sql,
                     char parameter[PG_MAX_PARAMS][64], int count)
{
  uint used = 0;
  for(uint i = 0; sql[i];){
    if(sql[i] == '$' && sql[i + 1] >= '1' && sql[i + 1] <= '9'){
      uint number = 0;
      i++;
      while(sql[i] >= '0' && sql[i] <= '9')
        number = number * 10 + (sql[i++] - '0');
      if(number == 0 || number > (uint)count)
        return -1;
      char *value = parameter[number - 1];
      uint n = strlen(value);
      if(used + n + 1 > output_size)
        return -1;
      memmove(output + used, value, n);
      used += n;
    } else {
      if(used + 2 > output_size)
        return -1;
      output[used++] = sql[i++];
    }
  }
  output[used] = 0;
  return 0;
}

static int
pg_bind_message(int fd, uchar *message, uint length,
                struct pg_extended_state *extended)
{
  uchar *cursor = message, *end = message + length;
  char parameter[PG_MAX_PARAMS][64];
  uint16 formats[PG_MAX_PARAMS];
  if(pg_cstring(&cursor, end) == 0 || pg_cstring(&cursor, end) == 0 ||
     cursor + 2 > end || !extended->statement_valid)
    return pg_send_error(fd, "26000", "prepared statement does not exist");
  int format_count = pg_get16(cursor);
  cursor += 2;
  if(format_count > PG_MAX_PARAMS || cursor + format_count * 2 + 2 > end)
    return pg_send_error(fd, "08P01", "malformed Bind formats");
  for(int i = 0; i < format_count; i++, cursor += 2)
    formats[i] = pg_get16(cursor);
  int count = pg_get16(cursor);
  cursor += 2;
  if(count != extended->parameter_count || count > PG_MAX_PARAMS)
    return pg_send_error(fd, "08P01", "Bind parameter count mismatch");
  for(int i = 0; i < count; i++){
    if(cursor + 4 > end)
      return pg_send_error(fd, "08P01", "truncated Bind parameter");
    uint32 n = pg_get32(cursor);
    cursor += 4;
    if(n == 0xffffffffU)
      return pg_send_error(fd, "22004", "NULL parameters are not supported");
    if(cursor + n > end)
      return pg_send_error(fd, "08P01", "truncated Bind parameter");
    int format = format_count == 0 ? 0 : formats[format_count == 1 ? 0 : i];
    if(pg_parameter_text(parameter[i], sizeof(parameter[i]), cursor, n,
                         format, extended->parameter_oid[i]) < 0)
      return pg_send_error(fd, "0A000", "unsupported parameter format or type");
    cursor += n;
  }
  if(cursor + 2 > end)
    return pg_send_error(fd, "08P01", "missing Bind result formats");
  int result_formats = pg_get16(cursor);
  cursor += 2;
  if(result_formats > PG_MAX_PARAMS || cursor + result_formats * 2 > end)
    return pg_send_error(fd, "08P01", "malformed Bind result formats");
  for(int i = 0; i < result_formats; i++, cursor += 2)
    if(pg_get16(cursor) != 0)
      return pg_send_error(fd, "0A000", "binary query results are not supported");
  if(pg_expand_parameters(extended->portal, sizeof(extended->portal),
                          extended->statement, parameter, count) < 0)
    return pg_send_error(fd, "54000", "bound query is too long");
  extended->portal_valid = 1;
  return pg_send(fd, '2', 0, 0);           // BindComplete
}

static int
pg_describe_message(int fd, uchar *message, uint length,
                    struct pg_extended_state *extended)
{
  if(length < 2)
    return pg_send_error(fd, "08P01", "malformed Describe message");
  if(message[0] == 'S'){
    uchar payload[2 + PG_MAX_PARAMS * 4];
    uint position = 0;
    pg_put16(payload, &position, extended->parameter_count);
    for(int i = 0; i < extended->parameter_count; i++)
      pg_put32(payload, &position, extended->parameter_oid[i]);
    if(!extended->statement_valid || pg_send(fd, 't', payload, position) < 0)
      return -1;
    return pg_describe_query(fd, extended->statement);
  }
  if(message[0] == 'P' && extended->portal_valid)
    return pg_describe_query(fd, extended->portal);
  return pg_send_error(fd, "26000", "portal does not exist");
}

static void
pgwire_messages(int fd, struct database *db, struct pg_session *session)
{
  uchar message[PG_MAX_MESSAGE];
  struct pg_extended_state extended;
  memset(&extended, 0, sizeof(extended));
  if(pg_startup(fd) < 0)
    return;
  for(;;){
    char type;
    uint32 length;
    if(pg_read_all(fd, &type, 1) < 0 || pg_read_all(fd, &length, 4) < 0)
      return;
    length = pg_be32(length);
    if(length < 4 || length - 4 >= sizeof(message))
      return;
    if(pg_read_all(fd, message, length - 4) < 0)
      return;
    message[length - 4] = 0;
    if(type == 'X')
      return;
    if(type == 'S'){
      extended.failed = 0;
      if(pg_send_ready(fd, session->tx.active) < 0)
        return;
      continue;
    }
    if(extended.failed)
      continue;                              // discard until Sync
    int status = 0;
    if(type == 'Q'){
      status = pg_execute_query(fd, db, session, (char *)message, 1);
      if(status >= 0)
        status = pg_send_ready(fd, session->tx.active);
    } else if(type == 'P')
      status = pg_parse_message(fd, message, length - 4, &extended);
    else if(type == 'B')
      status = pg_bind_message(fd, message, length - 4, &extended);
    else if(type == 'D')
      status = pg_describe_message(fd, message, length - 4, &extended);
    else if(type == 'E'){
      if(!extended.portal_valid)
        status = pg_send_error(fd, "26000", "portal does not exist");
      else
        status = pg_execute_query(fd, db, session, extended.portal, 0);
    } else if(type == 'C'){
      extended.statement_valid = extended.portal_valid = 0;
      status = pg_send(fd, '3', 0, 0);       // CloseComplete
    } else if(type == 'H')
      status = 0;                            // Flush: writes are synchronous
    else
      status = pg_send_error(fd, "0A000", "frontend message is not supported");
    if(status < 0)
      return;
    if(type != 'Q' && status > 0)
      extended.failed = 1;
  }
}

static void
pgwire_connection(int fd, struct database *db)
{
  struct pg_session session;
  memset(&session, 0, sizeof(session));
  pgwire_messages(fd, db, &session);
  tx_end(db, &session.tx);        // a lost connection rolls back
}

// One monitor per connection.  The postmaster cannot wait for a process that
// is not its child, so the monitor reports a backend that did not exit cleanly
// by taking the checkpointer down, which stops the whole server.
static void
pgwire_monitor(struct database *db, int listener, int connection, uint conn)
{
  struct shm_state *s = db->shm;
  int status = 0;
  close(listener);
  int pid = s->shutdown ? -1 : fork();
  if(pid == 0){
    db->self = MAX_WORKERS + conn;
    pgwire_connection(connection, db);
    close(connection);
    exit(0);
  }
  close(connection);
  if(pid > 0){
    s->conn_pid[conn] = pid;
    waitpid(pid, &status, 0);
  } else
    printf("mygres: cannot fork remote backend\n");
  if(status != 0 && !s->shutdown){
    printf("mygres: remote backend %d died\n", pid);
    kill_process(s->checkpointer_pid);
  }
  s->conn_pid[conn] = 0;
  exit(0);
}

static void
pgwire_listener_loop(struct database *db)
{
  struct shm_state *s = db->shm;
  int listener = socket_listen(5432, 8);
  if(listener < 0){
    printf("mygres: cannot listen on PostgreSQL port 5432\n");
    exit(1);
  }
  printf("mygres: pgwire listener pid=%d port=5432 auth=trust\n", getpid());
  for(;;){
    int connection = socket_accept(listener);
    if(connection < 0)
      break;
    while(waitpid(-1, 0, 1) > 0)
      ;
    uint conn = 0;
    while(conn < MAX_CONNS && s->conn_pid[conn])
      conn++;
    if(conn == MAX_CONNS)
      printf("mygres: too many connections\n");
    else {
      s->conn_pid[conn] = 1;
      int pid = fork();
      if(pid == 0)
        pgwire_monitor(db, listener, connection, conn);
      if(pid < 0){
        s->conn_pid[conn] = 0;
        printf("mygres: cannot fork connection monitor\n");
      }
    }
    close(connection);
  }
  close(listener);
  exit(1);
}

static int
split_words(char *line, char **words, int max)
{
  int n = 0;
  char *p = line;
  while(*p && n < max){
    while(*p == ' ' || *p == '\t' || *p == '\r' || *p == '\n')
      *p++ = 0;
    if(!*p)
      break;
    words[n++] = p;
    while(*p && *p != ' ' && *p != '\t' && *p != '\r' && *p != '\n')
      p++;
  }
  if(*p)
    *p = 0;
  return n;
}

static void
shell_help(void)
{
  printf("BEGIN                         start transaction\n");
  printf("PUT key value                 stage/commit an indexed row\n");
  printf("GET key                       index lookup\n");
  printf("DELETE key                    stage/commit a tombstone\n");
  printf("COMMIT | ROLLBACK             finish transaction\n");
  printf("SCAN | CHECK | STATS          inspect database\n");
  printf("CHECKPOINT                    write dirty pages, empty the WAL\n");
  printf("QUIT                          leave shell\n");
}

static int
submit_transaction(struct ipc_client *client, struct transaction *tx,
                   int wal_only, struct ipc_response *response)
{
  struct ipc_request request;
  memset(&request, 0, sizeof(request));
  request.command = wal_only ? IPC_PREPARE : IPC_COMMIT;
  request.nops = tx->nops;
  for(uint i = 0; i < tx->nops; i++)
    request.ops[i] = tx->ops[i];
  if(ipc_submit(client, &request, response) < 0)
    return -1;
  tx->active = 0;
  return response->status;
}

static int
submit_one(struct ipc_client *client, uint32 type, uint32 key, uint64 value,
           int wal_only, struct ipc_response *response)
{
  struct transaction tx;
  memset(&tx, 0, sizeof(tx));
  tx.active = 1;
  if(tx_stage(&tx, type, key, value) < 0)
    return -1;
  return submit_transaction(client, &tx, wal_only, response);
}

static int
submit_simple(struct ipc_client *client, uint32 command,
              struct ipc_response *response)
{
  struct ipc_request request;
  memset(&request, 0, sizeof(request));
  request.command = command;
  return ipc_submit(client, &request, response) < 0 ? -1 : response->status;
}

static int
submit_get(struct ipc_client *client, uint32 key,
           struct ipc_response *response)
{
  struct ipc_request request;
  memset(&request, 0, sizeof(request));
  request.command = IPC_GET;
  request.key = key;
  return ipc_submit(client, &request, response) < 0 ? -1 : response->status;
}

static int
run_shell(struct ipc_client *client)
{
  char line[160];
  char *word[4];
  struct transaction tx;
  memset(&tx, 0, sizeof(tx));
  printf("mygres shell: read-committed transactions "
         "(SQL clients on port 5432 can choose the level)\n");
  shell_help();

  for(;;){
    printf(tx.active ? "mygres=*# " : "mygres=# ");
    if(gets(line, sizeof(line)) == 0)
      break;
    int n = split_words(line, word, 4);
    if(n == 0)
      continue;
    if(strcmp(word[0], "BEGIN") == 0 || strcmp(word[0], "begin") == 0){
      if(tx.active)
        printf("ERROR: transaction already active\n");
      else if(n > 1)
        printf("ERROR: this shell only has read committed; use a SQL client\n");
      else {
        memset(&tx, 0, sizeof(tx));
        tx.active = 1;
        printf("BEGIN\n");
      }
    } else if(strcmp(word[0], "COMMIT") == 0 || strcmp(word[0], "commit") == 0){
      if(!tx.active)
        printf("ERROR: no active transaction\n");
      else {
        struct ipc_response response;
        if(submit_transaction(client, &tx, 0, &response) == 0)
        printf("COMMIT\n");
        else
          printf("ERROR: commit failed\n");
      }
    } else if(strcmp(word[0], "ROLLBACK") == 0 || strcmp(word[0], "rollback") == 0){
      if(!tx.active)
        printf("ERROR: no active transaction\n");
      else {
        memset(&tx, 0, sizeof(tx));
        printf("ROLLBACK\n");
      }
    } else if((strcmp(word[0], "PUT") == 0 || strcmp(word[0], "put") == 0) && n == 3){
      uint64 key, value;
      if(parse_u64(word[1], &key) < 0 || key > 0xffffffffU ||
         parse_u64(word[2], &value) < 0)
        printf("ERROR: PUT expects an unsigned 32-bit key and integer value\n");
      else if(tx.active){
        if(tx_stage(&tx, OP_PUT, key, value) < 0)
          printf("ERROR: transaction has too many operations\n");
        else
          printf("PUT 1\n");
      } else {
        struct ipc_response response;
        if(submit_one(client, OP_PUT, key, value, 0, &response) == 0)
          printf("PUT 1\n");
        else
          printf("ERROR: PUT failed\n");
      }
    } else if((strcmp(word[0], "DELETE") == 0 || strcmp(word[0], "delete") == 0) && n == 2){
      uint64 key;
      if(parse_u64(word[1], &key) < 0 || key > 0xffffffffU)
        printf("ERROR: DELETE expects an unsigned 32-bit key\n");
      else if(tx.active){
        if(tx_stage(&tx, OP_DELETE, key, 0) < 0)
          printf("ERROR: transaction has too many operations\n");
        else
          printf("DELETE staged\n");
      } else {
        struct ipc_response response;
        if(submit_one(client, OP_DELETE, key, 0, 0, &response) == 0)
          printf("DELETE\n");
        else
          printf("ERROR: DELETE failed\n");
      }
    } else if((strcmp(word[0], "GET") == 0 || strcmp(word[0], "get") == 0) && n == 2){
      uint64 key, value, xmin;
      if(parse_u64(word[1], &key) < 0 || key > 0xffffffffU)
        printf("ERROR: GET expects an unsigned 32-bit key\n");
      else {
        int r = 1, staged = 0;
        if(tx.active)
          for(int i = (int)tx.nops - 1; i >= 0; i--)
            if(tx.ops[i].key == key){
              staged = 1;
              r = tx.ops[i].type == OP_DELETE ? 1 : 0;
              value = tx.ops[i].value;
              xmin = 0;       // uncommitted row has no server txid yet
              break;
            }
        if(!staged){
          struct ipc_response response;
          r = submit_get(client, key, &response);
          value = response.value;
          xmin = response.row_txid;
        }
        if(r == 0)
          printf(" key | value | xmin\n %d | %l | %l\n(1 row)\n",
                 (uint32)key, value, xmin);
        else
          printf("(0 rows)\n");
      }
    } else if(strcmp(word[0], "SCAN") == 0 || strcmp(word[0], "scan") == 0){
      struct ipc_response response;
      submit_simple(client, IPC_SCAN, &response);
    } else if(strcmp(word[0], "CHECK") == 0 || strcmp(word[0], "check") == 0){
      struct ipc_response response;
      submit_simple(client, IPC_CHECK, &response);
    } else if(strcmp(word[0], "STATS") == 0 || strcmp(word[0], "stats") == 0){
      struct ipc_response response;
      if(submit_simple(client, IPC_STATS, &response) < 0){
        printf("ERROR: STATS failed\n");
        continue;
      }
      printf("txid=%l rows=%l commits=%l recoveries=%l index-hit=%l miss=%l "
             "checkpoints=%l wal-flushes=%l wal-lsn=%l checkpoint-lsn=%l\n",
             response.txid, response.rows, response.commits,
             response.recoveries, response.index_hits,
             response.index_misses, response.checkpoints,
             response.wal_flushes, response.next_lsn, response.checkpoint_lsn);
    } else if(strcmp(word[0], "CHECKPOINT") == 0 ||
              strcmp(word[0], "checkpoint") == 0){
      struct ipc_response response;
      if(submit_simple(client, IPC_CHECKPOINT, &response) == 0)
        printf("CHECKPOINT\n");
      else
        printf("ERROR: CHECKPOINT failed\n");
    } else if(strcmp(word[0], "HELP") == 0 || strcmp(word[0], "help") == 0){
      shell_help();
    } else if(strcmp(word[0], "QUIT") == 0 || strcmp(word[0], "quit") == 0 ||
              strcmp(word[0], "\\q") == 0){
      if(tx.active)
        printf("ROLLBACK (shell closed with active transaction)\n");
      return 0;
    } else {
      printf("ERROR: unknown command; type HELP\n");
    }
  }
  return 0;
}

static int
stress_database(struct ipc_client *client, uint workers, uint operations)
{
  if(workers == 0 || workers > 8 || operations == 0)
    return -1;
  uint64 start = clock_us();
  for(uint w = 0; w < workers; w++){
    int pid = fork();
    if(pid < 0)
      return -1;
    if(pid == 0){
      client->next_request = ((uint64)(uint32)getpid()) << 32;
      for(uint i = 0; i < operations; i++){
        uint32 key = (w * operations + i) % (MAX_ROWS / 2);
        uint64 value = (uint64)w * 1000000UL + i;
        struct ipc_response response;
        if(submit_one(client, OP_PUT, key, value, 0, &response) < 0)
          exit(1);
        if((i & 31U) == 0){
          if(submit_get(client, key, &response) != 0 ||
             response.value != value)
            exit(1);
        }
      }
      exit(0);
    }
  }
  int failed = 0;
  for(uint w = 0; w < workers; w++){
    int status = 0;
    wait(&status);
    if(status != 0)
      failed = 1;
  }
  uint64 elapsed = clock_us() - start;
  printf("mygres: stress workers=%d commits=%d elapsed=%l us %s\n",
         workers, workers * operations, elapsed, failed ? "FAIL" : "PASS");
  if(failed)
    return -1;
  struct ipc_response response;
  return submit_simple(client, IPC_CHECK, &response);
}

static void
usage(void)
{
  printf("usage: mygres init|server [WORKERS]|status|shell\n");
  printf("              put KEY VALUE|get KEY|delete KEY|scan\n");
  printf("              check|stats|checkpoint|recover|prepare KEY VALUE\n");
  printf("              stress [WORKERS [TRANSACTIONS_PER_WORKER]]\n");
}

int
main(int argc, char **argv)
{
  if(argc < 2){
    usage();
    exit(1);
  }
  if(strcmp(argv[1], "init") == 0)
    exit(initialize_database() < 0);
  if(strcmp(argv[1], "server") == 0){
    uint workers = argc >= 3 ? atoi(argv[2]) : MAX_WORKERS;
    exit(run_postmaster(workers) < 0);
  }

  struct ipc_client client;
  if(ipc_client_attach(&client) < 0)
    exit(1);

  int r = -1;
  struct ipc_response response;
  if(strcmp(argv[1], "status") == 0){
    r = submit_simple(&client, IPC_PING, &response);
    if(r == 0)
      printf("mygres: postmaster pid=%d checkpointer pid=%d workers=%d ready\n",
             client.state->postmaster_pid, client.state->checkpointer_pid,
             client.state->nworkers);
  } else if(strcmp(argv[1], "shell") == 0)
    r = run_shell(&client);
  else if(strcmp(argv[1], "put") == 0 && argc == 4){
    uint64 key, value;
    if(parse_u64(argv[2], &key) == 0 && key <= 0xffffffffU &&
       parse_u64(argv[3], &value) == 0)
      r = submit_one(&client, OP_PUT, key, value, 0, &response);
  } else if(strcmp(argv[1], "get") == 0 && argc == 3){
    uint64 key;
    if(parse_u64(argv[2], &key) == 0 && key <= 0xffffffffU){
      r = submit_get(&client, key, &response);
      if(r == 0)
        printf("mygres: key=%d value=%l xmin=%l\n", (uint32)key,
               response.value, response.row_txid);
      else if(r == 1)
        printf("mygres: key=%d not found\n", (uint32)key);
    }
  } else if(strcmp(argv[1], "delete") == 0 && argc == 3){
    uint64 key;
    if(parse_u64(argv[2], &key) == 0 && key <= 0xffffffffU)
      r = submit_one(&client, OP_DELETE, key, 0, 0, &response);
  } else if(strcmp(argv[1], "scan") == 0)
    r = submit_simple(&client, IPC_SCAN, &response);
  else if(strcmp(argv[1], "check") == 0)
    r = submit_simple(&client, IPC_CHECK, &response);
  else if(strcmp(argv[1], "stats") == 0){
    r = submit_simple(&client, IPC_STATS, &response);
    if(r == 0)
      printf("mygres: txid=%l rows=%l commits=%l recoveries=%l index-hit=%l miss=%l "
             "checkpoints=%l wal-flushes=%l wal-lsn=%l checkpoint-lsn=%l\n",
             response.txid, response.rows, response.commits,
             response.recoveries, response.index_hits,
             response.index_misses, response.checkpoints,
             response.wal_flushes, response.next_lsn, response.checkpoint_lsn);
  } else if(strcmp(argv[1], "checkpoint") == 0){
    r = submit_simple(&client, IPC_CHECKPOINT, &response);
  } else if(strcmp(argv[1], "recover") == 0){
    r = submit_simple(&client, IPC_RECOVER, &response);
  } else if(strcmp(argv[1], "prepare") == 0 && argc == 4){
    uint64 key, value;
    if(parse_u64(argv[2], &key) == 0 && key <= 0xffffffffU &&
       parse_u64(argv[3], &value) == 0)
      r = submit_one(&client, OP_PUT, key, value, 1, &response);
  } else if(strcmp(argv[1], "stress") == 0){
    uint workers = argc >= 3 ? atoi(argv[2]) : 4;
    uint operations = argc >= 4 ? atoi(argv[3]) : 50;
    r = stress_database(&client, workers, operations);
  } else {
    usage();
  }

  ipc_client_detach(&client);
  exit(r < 0);
}
