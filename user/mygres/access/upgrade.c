#include "user/mygres/mygres.h"
#include "user/mygres/nodes.h"

// Convert a database of versions 1 to 3: a single table of 1024 fixed rows, an
// unsigned 32-bit key and a 64-bit value.  The old files are only read and stay
// where they are.  The new header is written last, so an interrupted conversion
// starts again from the beginning.

#define OLD_ROWS 1024U
#define OLD_OPS  32U

struct old_row {
  uint32 state;
  uint32 key;
  uint64 value;
  uint64 txid;
  uint32 checksum;
  uint32 reserved[9];
};

struct old_op {
  uint32 type;
  uint32 slot;
  struct old_row row;
  uint32 pad[2];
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
  struct old_op ops[OLD_OPS];
};

typedef char old_row_is_64[(sizeof(struct old_row) == 64) ? 1 : -1];
typedef char old_op_is_80[(sizeof(struct old_op) == 80) ? 1 : -1];

static struct old_row old_rows[OLD_ROWS];
static struct old_record old_wal;

// 1: complete record, 0: not one, -1: I/O error.
static int
read_old_record(int fd, uint64 off)
{
  uint header = sizeof(old_wal) - sizeof(old_wal.ops);
  int n = pread(fd, &old_wal, header, off);
  if(n < 0)
    return -1;
  if(n != (int)header || old_wal.magic != WAL_MAGIC || old_wal.nops == 0 ||
     old_wal.nops > OLD_OPS ||
     old_wal.length != header + old_wal.nops * sizeof(struct old_op))
    return 0;
  int body = old_wal.length - header;
  if(pread(fd, old_wal.ops, body, off + header) != body)
    return 0;
  uint32 saved = old_wal.checksum;
  old_wal.checksum = 0;
  return hash_bytes(&old_wal, old_wal.length) == saved;
}

static int
replay_old_log(struct db_header *h, uint64 *txid)
{
  char *path[2] = { OLD_WAL_PATH, OLD_WAL_PATH1 };
  int fd[2], first[2], result = -1;
  uint64 lsn[2] = { 0, 0 }, next = 0;
  for(uint i = 0; i < 2; i++){
    fd[i] = open(path[i], O_RDONLY);
    first[i] = fd[i] < 0 ? 0 : read_old_record(fd[i], 0);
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
    while(fd[seg] >= 0 && (r = read_old_record(fd[seg], off)) == 1){
      if(next ? old_wal.lsn != next : old_wal.lsn > h->checkpoint_lsn)
        goto out;                 // a gap
      next = old_wal.lsn + old_wal.length;
      off += old_wal.length;
      if(old_wal.lsn < h->checkpoint_lsn)
        continue;
      for(uint i = 0; i < old_wal.nops; i++)
        if(old_wal.ops[i].slot < OLD_ROWS)
          old_rows[old_wal.ops[i].slot] = old_wal.ops[i].row;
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

// Returns -1 if there is no old database or it cannot be converted.
int
upgrade_database(struct shm_state *s)
{
  static struct db_header h;
  if(read_db_header(OLD_DB_PATH, &h) < 0 || h.version > 3 ||
     h.row_size != sizeof(struct old_row) || h.max_rows != OLD_ROWS)
    return -1;
  printf("mygres: converting %s (version %d)\n", OLD_DB_PATH, h.version);
  int fd = open(OLD_DB_PATH, O_RDONLY);
  int ok = fd >= 0;
  for(uint i = 0; ok && i < sizeof(old_rows) / PAGE_SIZE; i++)
    ok = pread(fd, (char *)old_rows + i * PAGE_SIZE, PAGE_SIZE,
               (uint64)(i + 1) * PAGE_SIZE) == PAGE_SIZE;
  if(fd >= 0)
    close(fd);
  uint64 txid = h.txid, count = 0;
  if(!ok || replay_old_log(&h, &txid) < 0){
    printf("mygres: cannot read the old database\n");
    return -1;
  }

  struct table_def kv;
  catalog_builtin(KV_TABLE, &kv);
  for(uint i = 0; i < OLD_ROWS; i++){
    struct old_row *old = &old_rows[i];
    uint32 saved = old->checksum;
    old->checksum = 0;
    if(old->state != ROW_USED)
      continue;
    if(hash_bytes(old, sizeof(*old)) != saved){
      printf("mygres: old database: slot %d is damaged\n", i);
      return -1;
    }
    if(old->key > 0x7fffffffU || old->value > 0x7fffffffffffffffUL){
      printf("mygres: cannot convert key=%l value=%l: numbers have a sign now\n",
             (uint64)old->key, old->value);
      return -1;
    }
    struct value v[2] = { { TYPE_INT4, 0, 0, old->key, 0 },
                          { TYPE_INT8, 0, 0, old->value, 0 } };
    struct db_row *row = &s->rows[count++];
    row_encode(&kv, v, row);
    row->state = ROW_USED;
    row->key = order_key(old->key);
    row->txid = old->txid;
    seal_row(row);
    s->dirty[(count - 1) / ROWS_PER_PAGE] = 1;
  }
  if(count != h.nrows){
    printf("mygres: old database: expected rows=%l found=%l\n", h.nrows, count);
    return -1;
  }
  btree_rebuild(s);
  if(create_files() < 0 ||
     write_checkpoint(s->rows, s->dirty, &s->index, s->index_pages,
                      s->index_dirty[0], 0, 0, txid, count) < 0){
    printf("mygres: cannot write the new database\n");
    return -1;
  }
  printf("mygres: converted %l rows into %s; the old files are unchanged\n",
         count, DB_DIR);
  return 0;
}
