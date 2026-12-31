#ifndef MYGRES_H
#define MYGRES_H

#include <uapi/types.h>
#include <uapi/stat.h>
#include <uapi/mman.h>
#include <fcntl.h>
#include "user/user.h"
#include "user/mygres/raft.h"

// mygres: a small PostgreSQL-style database.  The directories follow
// PostgreSQL's src/backend:
//
//   postmaster/  starts, supervises and restarts the server processes
//   libpq/       wire protocol and SCRAM-SHA-256 login
//   tcop/        receives queries and drives parser and executor
//   parser/      scan.c -> gram.c -> analyze.c
//   executor/    runs a statement
//   catalog/     pg_class, pg_attribute and pg_index
//   access/      heap, B-tree, indexes, transactions, write-ahead log
//   storage/     shared memory, snapshots, row locks, local IPC
//   replication/ the same log on several machines: Raft
//   utils/       error reporting, statement memory, values
//   bin/         command line
//
// This header has what lives on disk or in shared memory; parser and executor
// types are in nodes.h.
//
// The postmaster creates one MAP_SHARED|MAP_ANONYMOUS area with the whole
// database and forks the backends.  One spin lock protects it and is never held
// during file I/O.  COMMIT puts one record into the log; the first process that
// needs the log on disk writes what everybody has queued (group commit).  Only
// the checkpointer writes main.db and the index files.

typedef long int64;

#ifndef DB_ROOT
#define DB_ROOT      "/var/lib/mygres"
#endif
#ifndef IPC_PATH
#define IPC_PATH     "/var/run/mygres.ipc"
#endif
#define DB_DIR       DB_ROOT "/data"
#define DB_PATH      DB_DIR "/main.db"        /* header page and heap pages */
#define WAL_PATH     DB_DIR "/main.wal"       /* log segments, used in turn */
#define WAL_PATH1    DB_DIR "/main.wal.1"
#define IDX_PATH0    DB_DIR "/main.idx.0"     /* B-tree copies, written in turn */
#define IDX_PATH1    DB_DIR "/main.idx.1"
#define AUTH_PATH    DB_DIR "/pg_auth"        /* login users; empty: no login */
#define CLUSTER_PATH DB_DIR "/cluster"        /* the nodes; absent: one machine */
#define RAFT_PATH    DB_DIR "/raft"           /* term and vote of this node */

#define PAGE_SIZE    4096U
#ifndef HEAP_PAGES
#define HEAP_PAGES   1024U        /* all tables together */
#endif
#define MAX_TABLES   40U          /* with kv and the three catalogs */
#define MAX_COLUMNS  16U
#define NAME_LEN     32U
#define MAX_TX_OPS   64U          /* rows changed or locked by a transaction */
#define MAX_STAGED   256U         /* those, and locks on unique values */
#define STAGED_BYTES 65536U       /* new rows of a transaction */
#define MAX_TX_READS 32U          /* key ranges a serializable one remembers */
#define MAX_SAVEPOINTS 8U         /* of a transaction, at the same time */
#define MAX_WORKERS  4U
#define MAX_CONNS    12U          /* concurrent SQL connections */
#define MAX_BACKENDS (MAX_WORKERS + MAX_CONNS)
#define UNDO_BYTES   (512U * 1024U)  /* old row versions kept for snapshots */

#define DB_MAGIC     0x4d594442U  /* MYDB */
#define WAL_MAGIC    0x4d59574cU  /* MYWL */
#define IDX_MAGIC    0x4d594932U  /* MYI2: leaves are linked */
#define SHM_MAGIC    0x4d595348U  /* MYSH */
#define IPC_MAGIC    0x4d594950U  /* MYIP */
#define NET_MAGIC    0x4d594e54U  /* MYNT */
#define DB_VERSION   5U

// A checkpoint starts once the current log segment holds this much, or this
// long after the last one if anything has changed.
#define WAL_CHECKPOINT_BYTES (64U * 1024U)
#ifndef CHECKPOINT_TIMEOUT
#define CHECKPOINT_TIMEOUT 300U   /* seconds */
#endif

// Table ids.  Others are FIRST_TABLE plus the transaction that created them, so
// no id is ever used twice.
#define KV_TABLE     0U           /* key integer primary key, value bigint */
#define PG_CLASS     1U
#define PG_ATTRIBUTE 2U
#define PG_INDEX     3U           /* the indexes other than an integer key */
#define FIRST_TABLE  16U
#define ATTRIBUTE_KEY(id, n) ((uint64)(id) << 5 | (n))  /* and PG_INDEX */

// Isolation levels.  Zero is the default of a cleared struct transaction.
#define ISO_READ_COMMITTED   0U
#define ISO_READ_UNCOMMITTED 1U
#define ISO_REPEATABLE_READ  2U
#define ISO_SERIALIZABLE     3U

#define OP_LOCK      0U           /* row locked, not changed; never logged */
#define OP_PUT       1U
#define OP_DELETE    2U
#define OP_PAGE      3U           /* a heap page whose rows were pushed together */

// ---- on disk ----

struct db_header {
  uint32 magic;
  uint32 version;
  uint32 page_size;
  uint32 heap_pages;
  uint64 txid;
  uint64 nrows;
  uint64 checkpoint_lsn;          // pages contain every record below this LSN
  uint32 checksum;
  uint32 term;                    // cluster: of the last record below that LSN
  uchar pad[PAGE_SIZE - 48];
};

// A heap page: header and slots at the front, rows from the back, free space in
// between and where rows have been deleted.
//
//   | header | slot 0 | slot 1 | ...  free  ... | row 1 | free | row 0 |
//                              ^ free_start     ^ free_end
//
// A row is found by its tid, page and slot number, as in PostgreSQL.  All of the
// header but lsn follows from the slots.
struct slot {
  uint16 offset;                  // of the row in the page; 0: not in use
  uint16 length;                  // of the row, with its header
};

struct page_header {
  uint64 lsn;                     // the last record that changed the page
  uint16 free_start;
  uint16 free_end;
  uint16 slot_count;              // the last one is in use
  uint16 tuple_count;             // slots in use
};

union page {
  struct {
    struct page_header header;
    struct slot slots[];
  };
  uchar bytes[PAGE_SIZE];
};

#define TID(page, slot) ((page) << 7 | (slot))
#define TID_PAGE(tid)   ((tid) >> 7)
#define TID_SLOT(tid)   ((tid) & 127U)
#define TID_BITS        26U
#define NO_TID          (~0U)

// The key orders the rows of a table and never changes.  It is the primary key
// with the sign bit flipped if that is a kind of integer, else a running number.
struct db_row {
  uint64 xmin;                    // transaction that wrote it
  uint64 key;
  uint32 table;
  uint32 checksum;                // of header and data
  uint16 length;                  // of data; see utils/value.c
  uint16 reserved;
  uchar data[];
};

#define ROW_HEADER    28U         /* where data starts; sizeof is 32 */
#define ROW_SIZE(r)   (ROW_HEADER + (r)->length)
#define ROUND8(n)     (((n) + 7) & ~7U)
#define ROUND16(n)    (((n) + 15) & ~15U)
#define MAX_ROW_SIZE  ((PAGE_SIZE - sizeof(struct page_header) - \
                        sizeof(struct slot)) & ~7U)
#define ROW_DATA      (MAX_ROW_SIZE - ROW_HEADER)    /* bytes for the columns */
#define MAX_SLOTS     ((PAGE_SIZE - sizeof(struct page_header)) / \
                       (sizeof(struct slot) + 32U))  /* 113; a tid has 7 bits */

// The row that was at old, if any, goes; a new one comes to tid at offset, which
// may be the same.  This says everything about the bytes that change, so REDO
// need not trust a heap page: it may already be newer than the record, or half
// written.
struct wal_op {
  uint32 type;
  uint32 old;                     // or NO_TID
  uint32 tid;                     // OP_PUT
  uint32 offset;                  // OP_PUT: in the page
  struct db_row row;              // OP_DELETE: without data
};

// One committed transaction.  Only the first `length` bytes are stored.  An LSN
// is a byte position in the endless logical log: it keeps growing when a
// checkpoint empties the file, and each record starts exactly where the
// previous one ended.  Operations follow each other at multiples of 16 bytes.
#define WAL_OP_SIZE(op) ROUND16(16 + ROW_SIZE(&(op)->row))
#define WAL_BODY        (STAGED_BYTES + MAX_TX_OPS * 64U)

struct wal_record {
  uint32 magic;
  uint32 length;
  uint64 lsn;
  uint64 txid;
  uint64 target_count;            // live rows after this transaction
  uint32 nops;
  uint32 checksum;                // covers length bytes; proves completeness
  uint32 term;                    // cluster: of the leader that wrote it; else 0
  uint32 prev_term;               // cluster: term of the record before this one
  uchar ops[WAL_BODY];
};

#define WAL_HEADER_SIZE (sizeof(struct wal_record) - WAL_BODY)
// A record with a single OP_PAGE: 16 bytes like the front of a wal_op, then the
// page.  It belongs to no transaction and has the number of the last one.
#define WAL_PAGE_OP     (16U + PAGE_SIZE)
#define WAL_PAGE_SIZE   (WAL_HEADER_SIZE + WAL_PAGE_OP)
#define WAL_IS_PAGE(w)  ((w)->nops == 1 && \
                         ((struct wal_op *)(w)->ops)->type == OP_PAGE)
// Every backend has at most one record of a transaction in flight, and page
// records only use the rest, so a buffer can never fill up.
#define WAL_BUFFER_SIZE (MAX_BACKENDS * sizeof(struct wal_record) + \
                         MAX_TX_OPS * WAL_PAGE_SIZE)

// One B-tree holds all indexes, ordered by (table, column, key, sub).
//
//   column 0    the rows of a table: key is the row's, ptr its tid
//   column n+1  the index on column n: key stands for the value (value_key()),
//               sub is the row's key, ptr its tid
//   column n+1+BT_NULLS  the rows where column n is NULL: key is 0
//
// Inner pages have the number of a child page in ptr instead.  The column is
// kept in the high bits of ptr.  The leaves are linked from left to right, so
// that a scan goes down the tree once and then from leaf to leaf.
#define BT_FANOUT 170U
#define BT_DEPTH  8U
#define BT_NULLS  32U
// The table column that a column of the tree belongs to.
#define BT_TABLE_COLUMN(c) (((c) & (BT_NULLS - 1U)) - 1U)
#define BT_PAGES  (HEAP_PAGES * 3U / 2U)
// Pages are at least half full after btree_compact(), so this many always fit.
#define BT_LIMIT  ((BT_PAGES - BT_PAGES / 32U - 8U) * (BT_FANOUT / 2U))

struct bt_key {
  uint32 table;
  uint32 column;
  uint64 key;
  uint64 sub;
};

struct bt_item {
  uint64 key;
  uint64 sub;
  uint32 table;
  uint32 ptr;
};

struct bt_page {
  uint32 nitems;
  uint32 leaf;
  uint32 checksum;
  uint32 next;                    // leaf: the one to its right; free page: the
                                  // next free one; 0: none
  struct bt_item items[BT_FANOUT];
};

// A place in the leaves.  Good as long as the shared lock is held and the tree
// is not changed.
struct bt_cursor {
  uint32 page;
  uint32 pos;
};

struct bt_meta {                  // page 0 of an index file
  uint32 magic;
  uint32 checksum;
  uint64 lsn;                     // the checkpoint this copy belongs to
  uint32 root;
  uint32 npages;                  // pages ever used, page 0 included
  uint32 free;                    // chain through next
  uint32 nfree;
  uint64 nitems;                  // rows
  uint64 nsecondary;              // entries of the other indexes
};

// ---- shared memory ----

struct column {
  char name[NAME_LEN];
  uint32 type;                    // PostgreSQL's OID of the type
  uint32 not_null;
  int typmod;                     // length limit as in PostgreSQL, or -1
  uint32 index;                   // INDEX_...
  char index_name[NAME_LEN];
};

#define INDEX_NONE   0U
#define INDEX_PLAIN  1U
#define INDEX_UNIQUE 2U

struct table_def {
  uint32 used;
  uint32 id;
  char name[NAME_LEN];
  uint32 ncolumns;
  int pkey;                       // column that is the primary key, or -1
  int rowkey;                     // the same if it is the key of the rows, or -1
  uint64 next_rowid;              // for tables without such a column
  uint64 last_txid;               // newest transaction that changed it
  struct column columns[MAX_COLUMNS];
};

#define WAIT_IDLE       0U
#define WAIT_PENDING    1U
#define WAIT_DONE       2U
#define WAIT_FAILED     3U

#define WAIT_FLUSH      1U        /* until txid is durable */
#define WAIT_LOCK       2U        /* until some transaction ends */
#define WAIT_APPLY      3U        /* standby: until the pages have the log below txid */
#define WAIT_CHECKPOINT 3U        /* the rest are served by the checkpointer */
#define WAIT_CHECK      4U
#define WAIT_RECOVER    5U

#define WAL_OK          0U
#define WAL_RETRY       1U        /* log is clean; checkpointer reloads memory */
#define WAL_UNKNOWN     2U        /* log content unknown; needs 'recover' */

// One per backend process, indexed by database.self.
struct waiter {
  uint32 state;
  uint32 kind;
  uint64 txid;
  int sem;
  uint32 lock_owner;              // WAIT_LOCK: backend waited for, plus one
};

// The changes of a backend's open transaction.  An entry is also the row lock on
// its key; with a column it is a lock on a value of a unique index.  Nothing here
// reaches the log before COMMIT, so a crash or a rollback simply drops it.
struct staged_op {
  uint32 type;
  uint32 table;
  uint32 column;                  // 0: the row; else as in struct bt_key
  uint32 offset;                  // OP_PUT: of the new row in data
  uint64 key;
  uint32 room;                    // bytes there
  uint32 reserved;
};

struct staged_tx {
  uint32 nops;
  uint32 used;                    // bytes of data
  struct staged_op ops[MAX_STAGED];
  uchar data[STAGED_BYTES];
};

struct undo_row {
  uint64 xmax;                    // visible up to, not including, this one ...
  uint32 size;                    // of this entry; the next one follows
  uint32 reserved;
  struct db_row row;              // ... and from row.xmin on
};

// ---- cluster: replication/cluster.c ----

#define MAX_NODES     RAFT_MAX_NODES
#define CLUSTER_PROCS 32U
#define COMMIT_RING   64U
#ifndef RAFT_ELECTION_US
#define RAFT_ELECTION_US 1000000U /* without a leader for 1 to 2 times this */
#endif

struct cluster_file {             // CLUSTER_PATH, written by 'mygres cluster'
  uint32 magic;
  uint32 self;
  uint32 nnodes;
  uint32 checksum;
  uint32 port[MAX_NODES];         // of the own node: where it listens
  char host[MAX_NODES][16];
};

struct cluster_proc {             // a process of replication/
  uint32 used;
  int pid;
  volatile uint32 blocked;        // IO_...: when it may be killed
  volatile uint32 done;
  int peer;                       // the link it serves, or -1
  uint32 generation;
};

struct cluster_link {             // the connection to another node
  int sem;                        // wakes the process that sends
  uint32 generation;              // counts the connections
  uint32 alive;                   // a process waits on sem
  uint64 heard;                   // when something arrived last
  uint32 vote_reply, vote_prevote, vote_granted, append_reply;
  uint64 vote_term;
  uint32 append_ok, append_last_term;
  uint64 append_term, append_end;
};

struct cluster_state {
  uint32 enabled, started;
  struct cluster_file file;
  struct raft raft;
  uint64 stored_term;             // what RAFT_PATH has
  int stored_vote;
  uint32 storing;
  uint32 writable;                // leader, and its own log is in pages[]
  uint32 caught_up;               // pages[] have seen a record of a current leader
  uint64 flushed_lsn;             // end of the log on disk; next_lsn: in pages[]
  uint32 last_term;               // of the record that ends at flushed_lsn
  uint32 queued_term;             // leader: of the record that ends at next_lsn
  uint32 applied_term;            // of the record that ends at next_lsn
  uint32 reserved;
  uint64 floor;                   // RAFT_PATH: the log below this is committed
  uint64 everywhere;              // all nodes have the log below this
  uint64 ring_end[COMMIT_RING];   // leader: records that wait for a majority
  uint64 ring_txid[COMMIT_RING];
  uint32 ring_head, ring_tail;
  struct cluster_link links[MAX_NODES];
  struct cluster_proc procs[CLUSTER_PROCS];
};

// Shared memory is a cache, not authoritative storage: main.db plus the log
// above checkpoint_lsn can always rebuild it.
struct shm_state {
  volatile uint32 lock;
  uint32 magic;
  uint32 version;
  uint32 ready;
  uint32 epoch;                   // changes whenever memory is reloaded
  volatile uint32 trace;          // see utils/trace.c
  uint64 db_txid;                 // newest transaction in pages[]
  uint64 durable_txid;            // newest transaction in the log on disk
  uint64 last_delete_txid;        // newest transaction that removed a row
  uint64 nrows;
  uint64 commits;
  uint64 recoveries;
  uint64 index_hits;
  uint64 index_misses;
  uint64 checkpoints;
  uint64 wal_flushes;             // commits / wal_flushes = mean group size
  uint64 compactions;             // heap pages whose rows were pushed together
  uint64 index_descents;          // walks from the root of the B-tree to a leaf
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
  volatile uint32 trace_lock;     // one process prints its lines
  int cluster_pid;
  struct cluster_state cluster;
  int worker_pid[MAX_WORKERS];
  int checkpointer_pid;
  int timer_pid;
  int listener_pid;
  int reaper_pid;
  volatile int conn_pid[MAX_CONNS]; // 0 free, 1 being forked
  uchar login_secret[32];         // see libpq/auth.c
  struct waiter waiters[MAX_BACKENDS];
  struct staged_tx staged[MAX_BACKENDS];
  uint64 snapshots[MAX_BACKENDS]; // transaction number plus one; 0: none
  uint64 undo_head, undo_tail;    // byte positions, modulo UNDO_BYTES
  uint64 undo_lost;               // snapshots below this miss old versions
  uchar undo[UNDO_BYTES] __attribute__((aligned(16)));
  struct table_def tables[MAX_TABLES];
  uchar dirty[HEAP_PAGES];        // heap pages newer than main.db
  struct bt_meta index;
  uint32 index_file;              // the copy that belongs to checkpoint_lsn
  uchar index_dirty[2][BT_PAGES]; // index pages newer than each copy
  struct bt_page index_pages[BT_PAGES];
  uint16 free_space[HEAP_PAGES];  // longest row that a page can take; not on disk
  union page pages[HEAP_PAGES];
  uchar wal_buf[2][WAL_BUFFER_SIZE] __attribute__((aligned(16)));
};

struct database {
  struct shm_state *shm;
  uint64 shm_bytes;
  uint self;                      // this process's entry in waiters[]
};

// ---- transactions ----

struct key_range {
  uint32 table;
  uint32 column;                  // 0: keys of rows; else values in an index
  uint64 lo, hi;                  // both included
};

struct transaction {
  int active;
  int block;                      // opened by BEGIN
  int failed;                     // a statement failed: only ROLLBACK is left
  int queried;                    // too late for SET TRANSACTION
  int read_only;
  int changing;                   // the statement changes the rows it reads
  uint32 isolation;
  uint32 epoch;
  uint64 snapshot;                // transaction number plus one; 0: none yet
  uint64 needs;                   // results depend on this transaction
  int read_all;                   // serializable: reads[] was too small
  uint nreads;
  struct key_range reads[MAX_TX_READS];
};

struct rowset {                   // result of a scan, ordered by key
  struct db_row **rows;           // private copies
  uint count;
  uint size;
  uchar *free;                    // memory for more copies
  uint left;
  uchar *base;                    // the piece of memory that free is in
  uint base_size;
};

// ---- local clients ----

#define SYNC_SEM       2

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
#define IPC_TRACE      10U

#define IPC_MAX_OPS    32U

struct ipc_op {
  uint32 type;                    // OP_PUT or OP_DELETE, always on kv
  int key;
  int64 value;
};

struct ipc_request {
  uint32 command;
  uint32 nops;
  int key;
  uint32 reserved;
  struct ipc_op ops[IPC_MAX_OPS];
};

struct ipc_response {
  int status;
  int key;
  int64 value;
  uint64 txid;
  uint64 row_txid;
  uint64 rows;
  uint64 commits;
  uint64 recoveries;
  uint64 index_hits;
  uint64 index_misses;
  uint64 checkpoints;
  uint64 wal_flushes;
  uint64 compactions;
  uint64 index_descents;
  uint64 next_lsn;
  uint64 checkpoint_lsn;
  uint32 nodes;                   // cluster: 0 if there is none
  uint32 node;
  uint32 role;
  int leader;
  uint64 term;
  uint64 commit_lsn;
  uint64 flushed_lsn;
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
typedef char page_is_page[(sizeof(union page) == PAGE_SIZE) ? 1 : -1];
typedef char tid_fits[(HEAP_PAGES <= 1U << (TID_BITS - 7) && MAX_SLOTS < 128) ? 1 : -1];
typedef char db_row_is_32[(sizeof(struct db_row) == 32) ? 1 : -1];
typedef char wal_op_is_48[(sizeof(struct wal_op) == 48) ? 1 : -1];
typedef char undo_row_is_48[(sizeof(struct undo_row) == 48) ? 1 : -1];
typedef char wal_header_is_48[(WAL_HEADER_SIZE == 48) ? 1 : -1];
typedef char bt_page_is_page[(sizeof(struct bt_page) == PAGE_SIZE) ? 1 : -1];
typedef char ipc_fits_page[(sizeof(struct ipc_state) <= PAGE_SIZE) ? 1 : -1];

// ---- utils/ ----

// Every failure is described here, with PostgreSQL's SQLSTATE, by fail().
struct error {
  char code[6];
  char message[160];
};
extern struct error last_error;
int fail(char *code, char *format, ...);
uint format_text(char *out, uint size, char *format, ...);
uint format_list(char *out, uint size, char *format, __builtin_va_list ap);

// One line of the log that 'mygres trace on' starts.
#define TRACE(depth, ...) \
  do { if(trace_enabled()) trace_line(__func__, depth, __VA_ARGS__); } while(0)
int trace_enabled(void);
void trace_start(struct database *db, char *name, int number);
void trace_line(const char *function, uint depth, char *format, ...);
void trace_flush(void);
char *trace_row(struct shm_state *s, struct db_row *row);
char *trace_key(struct shm_state *s, uint32 table, uint32 column, uint64 key);

void *palloc(uint size);
void preset(void);
struct palloc_mark {
  void *chunk;
  uint used;
};
void pmark(struct palloc_mark *mark);
void prelease(struct palloc_mark *mark);
uint32 hash_bytes(void *data, uint n);
uint64 roundup_page(uint64 n);
int parse_int(char *text, uint length, int64 *out);

// ---- storage/ ----

void shared_lock(volatile uint32 *lock);
void shared_unlock(volatile uint32 *lock);
int atomic_claim(volatile uint32 *word, uint32 expected, uint32 desired);
void atomic_publish(volatile uint32 *word, uint32 value);
int create_semaphores(struct shm_state *s);
void destroy_semaphore(int sem);
int create_shared_memory(struct database *db);
void destroy_shared_memory(struct database *db);

int snapshot_take(struct database *db, struct transaction *tx);
void snapshot_release(struct database *db, struct transaction *tx);
void undo_push(struct shm_state *s, struct db_row *row, uint64 xmax);
uint64 undo_next(struct shm_state *s, uint64 n);
struct db_row *undo_visible(struct shm_state *s, uint64 n, uint64 snapshot);
int range_changed(struct shm_state *s, struct key_range *range, uint64 snapshot);

struct staged_op *staged_find(struct shm_state *s, uint backend, uint32 table,
                              uint32 column, uint64 key);
struct staged_op *staged_add(struct database *db, uint32 table, uint32 column,
                             uint64 key);
struct db_row *staged_row(struct staged_tx *t, struct staged_op *op);
int staged_store(struct staged_tx *t, struct staged_op *op, struct db_row *row);
int lock_acquire(struct database *db, uint32 table, uint32 column, uint64 key);
void lock_release_all(struct database *db);
void staged_restore(struct database *db, struct staged_op *ops, uint nops,
                    uchar *data, uint used);

struct ipc_state *ipc_create(uint workers);
void ipc_destroy(struct ipc_state *ipc);
void ipc_worker_loop(struct database *db, struct ipc_state *ipc, uint worker);
int ipc_attach(struct ipc_client *client);
void ipc_detach(struct ipc_client *client);
int ipc_submit(struct ipc_client *client, struct ipc_request *request,
               struct ipc_response *response);

// ---- access/ ----

int btree_lookup(struct shm_state *s, uint32 table, uint64 key);
int btree_next(struct shm_state *s, struct bt_key *key, uint *tid);
void btree_seek(struct shm_state *s, struct bt_key *key, struct bt_cursor *c);
int btree_step(struct shm_state *s, struct bt_cursor *c, struct bt_key *key,
               uint *tid);
void btree_put(struct shm_state *s, struct bt_key *key, uint tid);
void btree_remove(struct shm_state *s, struct bt_key *key);
void btree_rebuild(struct shm_state *s);
int btree_write(uint file, struct bt_meta *index, struct bt_page *pages,
                uchar *selected, uint64 lsn);
int btree_load(struct shm_state *s, uint64 lsn);

void index_change(struct shm_state *s, struct table_def *t, struct db_row *old,
                  uint old_tid, struct db_row *new, uint tid);
int index_build(struct shm_state *s, struct table_def *t, uint column, int unique);
void index_drop(struct shm_state *s, uint32 table, uint column);
void index_rebuild(struct shm_state *s);
int index_check(struct shm_state *s, struct db_row *row, uint tid);
int index_conflict(struct shm_state *s, uint backend, struct table_def *t,
                   struct db_row *row, uint64 *needs);
int index_lock(struct database *db, struct transaction *tx, struct table_def *t,
               struct db_row *old, struct db_row *new);

struct db_row *row_at(struct shm_state *s, uint tid);
void seal_row(struct db_row *r);
int valid_row(struct db_row *r, uint space);
int page_usable(union page *p);
int page_allocate(struct shm_state *s, uint length, uint *offset);
void page_set_slot(struct shm_state *s, uint tid, uint offset, uint length);
int page_fragmented(struct shm_state *s, uint length);
void page_compact(struct shm_state *s, uint page);
void page_restore(struct shm_state *s, uint page, void *image, uint64 lsn);
struct db_row *heap_next(struct shm_state *s, uint32 table, uint64 *key,
                         uint *tid);
int heap_verify(struct shm_state *s, uint64 *rows);
int heap_scan(struct database *db, struct transaction *tx,
              struct key_range *range, struct rowset *out);
void rowset_reuse(struct rowset *set);
int heap_scan_some(struct database *db, struct transaction *tx,
                   struct key_range *range, uint64 max, struct rowset *out,
                   uint64 *resume);
int heap_lock(struct database *db, struct transaction *tx, uint32 table,
              uint64 key, struct db_row **row);
int heap_change(struct database *db, uint32 type, struct db_row *row);
uint64 heap_new_rowid(struct database *db, uint32 table);

void tx_begin(struct database *db, struct transaction *tx, uint32 isolation);
void tx_end(struct database *db, struct transaction *tx);
void tx_fail(struct database *db, struct transaction *tx);
int tx_uses_snapshot(struct transaction *tx);
int tx_statement_start(struct database *db, struct transaction *tx);
int tx_statement_end(struct database *db, struct transaction *tx, uint changed);
int tx_check(struct shm_state *s, struct transaction *tx);
int tx_commit(struct database *db, struct transaction *tx, int wal_only);
int tx_savepoint(struct database *db, struct transaction *tx, char *name);
int tx_rollback_to(struct database *db, struct transaction *tx, char *name);
int tx_release(struct database *db, struct transaction *tx, char *name);

char *wal_path(uint seg);
int wait_durable(struct database *db, uint64 txid);
void wal_queue(struct shm_state *s, struct wal_record *w);
int wal_compact(struct shm_state *s, uint page);
int valid_wal_record(struct wal_record *w);
int truncate_wal(uint seg, uint64 size);
int append_wal(uint seg, uint64 off, void *data, uint length);
int read_wal_at(struct shm_state *s, uint64 lsn, struct wal_record *w, int whole);
int read_wal_bytes(struct shm_state *s, uint64 lsn, void *data, uint max);
void apply_record(struct shm_state *s, struct wal_record *w);
int flush_group(struct database *db, int switch_seg);
void wake_flush_waiters(struct database *db, int failed);
void release_flush(struct database *db);
int create_files(void);
int write_checkpoint(union page *heap, uchar *selected, struct bt_meta *index,
                     struct bt_page *index_pages, uchar *index_selected,
                     uint index_file, uint64 lsn, uint64 txid,
                     uint64 nrows, uint32 term);
int read_db_header(char *path, struct db_header *h);
int recover_database(struct database *db, int verbose);
int run_checkpoint(struct database *db);
int run_recovery(struct database *db);
int check_database(struct database *db);
int initialize_database(void);
int start_database(struct database *db, int verbose);
int upgrade_database(struct shm_state *s);

// ---- replication/ ----

int cluster_configure(uint self, uint nnodes, char **addresses);
int cluster_load(struct shm_state *s);
int cluster_semaphores(struct shm_state *s);
uint64 cluster_limit(struct shm_state *s);
uint64 cluster_keep(struct shm_state *s);
int cluster_before_checkpoint(struct database *db, uint64 lsn);
void cluster_recovered(struct shm_state *s);
void cluster_queued(struct shm_state *s, struct wal_record *w);
void cluster_flushed(struct database *db, uint64 end, uint32 term);
void cluster_failed(struct shm_state *s);
void cluster_main(struct database *db);
void cluster_stop(struct shm_state *s);
int cluster_dial(char *host, int port);
int cluster_primary(struct shm_state *s);
int cluster_link_ok(struct shm_state *s, uint peer);
int cluster_sql_dial(struct database *db, uint peer);
uint64 cluster_position(struct shm_state *s);
int cluster_wait_applied(struct database *db, uint64 lsn);

// ---- catalog/ ----

void catalog_builtin(uint32 id, struct table_def *out);
void catalog_read_index(struct db_row *row, struct column *column);
void catalog_load(struct shm_state *s);
struct table_def *catalog_by_id(struct shm_state *s, uint32 id);
int catalog_get(struct database *db, char *name, struct table_def *out);
int catalog_create(struct database *db, struct transaction *tx,
                   struct table_def *def);
int catalog_drop(struct database *db, struct transaction *tx,
                 struct table_def *def);
int catalog_create_index(struct database *db, struct transaction *tx,
                         struct table_def *def, int column, char *name, int unique,
                         int primary);
int catalog_find_index(struct database *db, char *name, struct table_def *out);
int catalog_drop_index(struct database *db, struct transaction *tx,
                       struct table_def *def, int column);
uint catalog_drop_rows(struct shm_state *s, uint32 id, struct wal_record *w);

// ---- postmaster/, libpq/, tcop/ ----

int run_postmaster(uint workers);
void kill_process(int pid);
void checkpointer_loop(struct database *db);
void timer_loop(struct database *db);
int ask_checkpointer(struct database *db, uint32 kind);
void listener_loop(struct database *db);
int connection_claim(struct shm_state *s);
void connection_monitor(struct database *db, int connection, uint conn, int peer);
int authenticate(struct database *db, char *user);
int auth_set_password(char *user, char *password);
int auth_drop_user(char *user);
void postgres_main(struct database *db, int fd);
void postgres_forwarded(struct database *db, int fd, uint peer);

int kv_get(struct database *db, int key, int64 *value, uint64 *txid);
int kv_commit(struct database *db, struct ipc_op *ops, uint nops, int wal_only);
int kv_scan(struct database *db);

#endif
