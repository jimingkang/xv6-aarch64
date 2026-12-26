#include "user/mygres/mygres.h"
#include "user/mygres/nodes.h"

// Convert a database of an older version:
//
//   1 to 3  one table of 1024 rows of 64 bytes, an unsigned 32-bit key and a
//           64-bit value, in DB_ROOT itself
//   4       32768 rows of 128 bytes with a catalog, in DB_ROOT/base
//
// Both have a header page, an array of rows, and a log of records that put rows
// into slots of this array.  The old files are only read and stay where they are.
// The new header is written last, so an interrupted conversion starts again from
// the beginning.

#define OLD_USED     1U           /* row states: 0 is free, 2 was deleted */
#define OLD_TOMB     2U
#define OLD_DELETE   2U           /* type of an operation */
#define OLD_MAX_OPS  64U
#define OLD_HEADER   48U          /* bytes of a log record before the operations */

struct old_row {                  // versions 1 to 3
  uint32 state;
  uint32 key;
  uint64 value;
  uint64 txid;
  uint32 checksum;
  uint32 reserved[9];
};

struct old_row4 {
  uint32 state;
  uint32 table;
  uint64 key;
  uint64 txid;
  uint32 checksum;
  uint32 length;
  uchar data[96];
};

struct old_record {
  uint32 magic;
  uint32 length;
  uint64 lsn;
  uint64 txid;
  uint64 target_count;
  uint32 nops;
  uint32 checksum;
  uint32 reserved[2];
  uchar ops[OLD_MAX_OPS * 144];
};

typedef char old_row_is_64[(sizeof(struct old_row) == 64) ? 1 : -1];
typedef char old_row4_is_128[(sizeof(struct old_row4) == 128) ? 1 : -1];
typedef char old_header_is_48[(__builtin_offsetof(struct old_record, ops) ==
                               OLD_HEADER) ? 1 : -1];

// What differs between the versions.
static struct old_format {
  char *db, *wal[2];
  uint row_size, max_rows;
  uint op_size, op_row, max_ops;  // an operation starts with its type and slot
} formats[] = {
  { DB_ROOT "/base/main.db",
    { DB_ROOT "/base/main.wal", DB_ROOT "/base/main.wal.1" }, 128, 32768, 144, 16, 64 },
  { DB_ROOT "/main.db",
    { DB_ROOT "/main.wal", DB_ROOT "/main.wal.1" }, 64, 1024, 80, 8, 32 },
};

static struct old_record old_wal;
static uchar *old_rows;

// 1: complete record, 0: not one, -1: I/O error.
static int
read_old_record(struct old_format *f, int fd, uint64 off)
{
  int n = pread(fd, &old_wal, OLD_HEADER, off);
  if(n < 0)
    return -1;
  if(n != (int)OLD_HEADER || old_wal.magic != WAL_MAGIC || old_wal.nops == 0 ||
     old_wal.nops > f->max_ops ||
     old_wal.length != OLD_HEADER + old_wal.nops * f->op_size)
    return 0;
  int body = old_wal.length - OLD_HEADER;
  if(pread(fd, old_wal.ops, body, off + OLD_HEADER) != body)
    return 0;
  uint32 saved = old_wal.checksum;
  old_wal.checksum = 0;
  return hash_bytes(&old_wal, old_wal.length) == saved;
}

// Version 4 only logs that the pg_class row of a dropped table goes.
static void
drop_old_table(uint64 id)
{
  struct old_row4 *r = (struct old_row4 *)old_rows;
  for(uint i = 0; i < formats[0].max_rows; i++)
    if(r[i].table == id || (r[i].table == PG_ATTRIBUTE && r[i].key >> 5 == id))
      r[i].state = OLD_TOMB;
}

static void
apply_old_record(struct old_format *f)
{
  for(uint i = 0; i < old_wal.nops; i++){
    uchar *op = &old_wal.ops[i * f->op_size];
    uint32 type = ((uint32 *)op)[0], slot = ((uint32 *)op)[1];
    if(slot >= f->max_rows)
      continue;
    memmove(old_rows + slot * f->row_size, op + f->op_row, f->row_size);
    struct old_row4 *row = (struct old_row4 *)(op + f->op_row);
    if(f == &formats[0] && type == OLD_DELETE && row->table == PG_CLASS)
      drop_old_table(row->key);
  }
}

static int
replay_old_log(struct old_format *f, struct db_header *h, uint64 *txid)
{
  int fd[2], first[2], result = -1;
  uint64 lsn[2] = { 0, 0 }, next = 0;
  for(uint i = 0; i < 2; i++){
    fd[i] = open(f->wal[i], O_RDONLY);
    first[i] = fd[i] < 0 ? 0 : read_old_record(f, fd[i], 0);
    lsn[i] = old_wal.lsn;
  }
  if(first[0] < 0 || first[1] < 0)
    goto out;
  if(h->version == 1){
    // Its log has another format, and is empty after a complete commit.
    struct stat st;
    result = fd[0] >= 0 && fstat(fd[0], &st) == 0 && st.size == 0 ? 0 : -1;
    goto out;
  }
  uint older = first[1] && (!first[0] || lsn[1] < lsn[0]);
  // The older segment is leftover if a checkpoint covers its end.
  int skip = first[!older] && lsn[!older] <= h->checkpoint_lsn;
  for(uint pass = skip; pass < 2; pass++){
    uint seg = pass ? !older : older;
    uint64 off = 0;
    int r = 0;
    while(fd[seg] >= 0 && (r = read_old_record(f, fd[seg], off)) == 1){
      if(next ? old_wal.lsn != next : old_wal.lsn > h->checkpoint_lsn)
        goto out;                 // a gap
      next = old_wal.lsn + old_wal.length;
      off += old_wal.length;
      if(old_wal.lsn < h->checkpoint_lsn)
        continue;
      apply_old_record(f);
      *txid = old_wal.txid;
      h->nrows = old_wal.target_count;
    }
    if(r < 0)
      goto out;
  }
  result = 0;
out:
  for(uint i = 0; i < 2; i++)
    if(fd[i] >= 0)
      close(fd[i]);
  return result;
}

static int
read_old_rows(struct old_format *f)
{
  uint size = f->max_rows * f->row_size;
  int fd = open(f->db, O_RDONLY);
  if(fd < 0)
    return -1;
  int ok = (old_rows = malloc(size)) != 0;
  for(uint i = 0; ok && i < size; i += PAGE_SIZE)
    ok = pread(fd, old_rows + i, PAGE_SIZE, (uint64)i + PAGE_SIZE) == PAGE_SIZE;
  close(fd);
  return ok ? 0 : -1;
}

// Put a row into a heap page.
static int
add_row(struct shm_state *s, struct db_row *row)
{
  uint offset;
  int tid = page_allocate(s, ROW_SIZE(row), &offset);
  if(tid < 0){
    printf("mygres: the old rows do not fit into the new database\n");
    return -1;
  }
  seal_row(row);
  memmove(row_at(s, tid), row, ROW_SIZE(row));
  return 0;
}

// Convert one row.  1: done, 0: there is none, -1: error.
static int
convert_row(struct shm_state *s, struct old_format *f, uint i)
{
  static uint64 buffer[PAGE_SIZE / 8];
  struct db_row *row = (struct db_row *)buffer;
  uchar *from = old_rows + i * f->row_size;
  struct old_row *old = (struct old_row *)from;
  struct old_row4 *old4 = (struct old_row4 *)from;
  if(*(uint32 *)from != OLD_USED)
    return 0;
  uint32 *checksum = f == &formats[0] ? &old4->checksum : &old->checksum;
  uint32 saved = *checksum;
  *checksum = 0;
  if(hash_bytes(from, f->row_size) != saved ||
     (f == &formats[0] && old4->length > sizeof(old4->data))){
    printf("mygres: old database: slot %d is damaged\n", i);
    return -1;
  }
  memset(row, 0, sizeof(*row));
  if(f == &formats[0]){           // the columns look the same as today
    row->table = old4->table;
    row->key = old4->key;
    row->xmin = old4->txid;
    row->length = old4->length;
    memmove(row->data, old4->data, old4->length);
    return add_row(s, row) < 0 ? -1 : 1;
  }
  if(old->key > 0x7fffffffU || old->value > 0x7fffffffffffffffUL){
    printf("mygres: cannot convert key=%l value=%l: numbers have a sign now\n",
           (uint64)old->key, old->value);
    return -1;
  }
  static struct table_def kv;
  struct value v[2] = { { TYPE_INT4, 0, 0, { old->key }, 0 },
                        { TYPE_INT8, 0, 0, { old->value }, 0 } };
  catalog_builtin(KV_TABLE, &kv);
  if(row_encode(&kv, v, row) < 0)
    return -1;
  row->table = KV_TABLE;
  row->key = order_key(old->key);
  row->xmin = old->txid;
  return add_row(s, row) < 0 ? -1 : 1;
}

// The users of version 4.  A missing file would mean that nobody needs a
// password, so an error here ends the conversion.
static int
copy_users(void)
{
  static char data[PAGE_SIZE];
  struct stat st;
  int from = open(DB_ROOT "/base/pg_auth", O_RDONLY);
  int to = open(AUTH_PATH, O_CREATE | O_RDWR | O_TRUNC, 0600);
  int ok = from >= 0 && to >= 0 && fstat(from, &st) == 0;
  for(uint64 i = 0; ok && i < st.size; i += PAGE_SIZE){
    int n = st.size - i < PAGE_SIZE ? st.size - i : PAGE_SIZE;
    ok = pread(from, data, n, i) == n && pwrite(to, data, n, i) == n;
  }
  ok = ok && fsync(to) == 0;
  if(from >= 0)
    close(from);
  if(to >= 0)
    close(to);
  return ok ? 0 : -1;
}

static int
convert_database(struct shm_state *s, struct old_format *f, struct db_header *h)
{
  uint64 txid = h->txid, count = 0;
  if(read_old_rows(f) < 0 || replay_old_log(f, h, &txid) < 0){
    printf("mygres: cannot read the old database\n");
    return -1;
  }
  for(uint i = 0; i < HEAP_PAGES; i++)
    s->free_space[i] = MAX_ROW_SIZE;
  for(uint i = 0; i < f->max_rows; i++){
    int r = convert_row(s, f, i);
    if(r < 0)
      return -1;
    count += r;
  }
  if(count != h->nrows){
    printf("mygres: old database: expected rows=%l found=%l\n", h->nrows, count);
    return -1;
  }
  btree_rebuild(s);
  if(create_files() < 0 || (f == &formats[0] && copy_users() < 0) ||
     write_checkpoint(s->pages, s->dirty, &s->index, s->index_pages,
                      s->index_dirty[0], 0, 0, txid, count, 0) < 0){
    printf("mygres: cannot write the new database\n");
    return -1;
  }
  printf("mygres: converted %l rows into %s; the old files are unchanged\n",
         count, DB_DIR);
  return 0;
}

// Returns -1 if there is no old database or it cannot be converted.
int
upgrade_database(struct shm_state *s)
{
  static struct db_header h;
  for(uint i = 0; i < 2; i++){
    struct old_format *f = &formats[i];
    // The two sizes are where the size and number of pages are today.
    if(read_db_header(f->db, &h) < 0 || (i == 0 ? h.version != 4 : h.version > 3) ||
       h.page_size != f->row_size || h.heap_pages != f->max_rows)
      continue;
    printf("mygres: converting %s (version %d)\n", f->db, h.version);
    int r = convert_database(s, f, &h);
    free(old_rows);
    old_rows = 0;
    return r;
  }
  return -1;
}
