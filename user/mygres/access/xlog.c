#include "user/mygres/mygres.h"

// The write-ahead log: buffer, group commit, REDO and checkpoints.

static struct db_header disk_header;
static struct wal_record wal_buffer;
static struct db_row disk_rows[ROWS_PER_PAGE];
static struct bt_page disk_index_page;

// The checkpointer copies pages here under the lock and writes them without it.
static struct db_row *copy_rows;
static struct bt_page *copy_index;

static int
allocate_copies(void)
{
  if(copy_rows == 0)
    copy_rows = malloc(MAX_ROWS * sizeof(*copy_rows));
  if(copy_index == 0)
    copy_index = malloc(BT_PAGES * sizeof(*copy_index));
  return copy_rows && copy_index ? 0 : -1;
}

static void
seal_wal(struct wal_record *w)
{
  w->magic = WAL_MAGIC;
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

char *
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

// Install the rows of a record, at COMMIT and during REDO.  The index follows the
// operations, not the old rows: during REDO a heap page may already be newer than
// the record.
static void
apply_record(struct shm_state *s, struct wal_record *w)
{
  int catalog = 0;
  for(uint i = 0; i < w->nops; i++){
    uint slot = w->ops[i].slot;
    struct db_row *new = &w->ops[i].row;
    if(s->ready){
      struct table_def *t = catalog_by_id(s, new->table);
      if(s->rows[slot].state == ROW_USED)
        undo_push(s, &s->rows[slot], w->txid);
      if(t)
        t->last_txid = w->txid;
    }
    if(w->ops[i].type == OP_PUT)
      btree_put(s, new->table, new->key, slot);
    else {
      btree_remove(s, new->table, new->key);
      s->last_delete_txid = w->txid;
      if(slot < s->free_hint)
        s->free_hint = slot;
      if(new->table == PG_CLASS)
        catalog_drop_rows(s, new->key, 0);
    }
    s->rows[slot] = *new;
    s->dirty[slot / ROWS_PER_PAGE] = 1;
    catalog |= new->table == PG_CLASS || new->table == PG_ATTRIBUTE;
  }
  s->db_txid = w->txid;
  s->nrows = w->target_count;
  if(catalog && s->ready)
    catalog_load(s);
}

// Give a record its place in the log and apply it.  Lock held.
void
wal_queue(struct shm_state *s, struct wal_record *w)
{
  uint buf = s->active_buf;
  w->lsn = s->next_lsn;
  seal_wal(w);
  memmove(s->wal_buf[buf] + s->buf_used[buf], w, w->length);
  s->buf_used[buf] += w->length;
  s->next_lsn += w->length;
  apply_record(s, w);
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
int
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

static void
seal_header(struct db_header *h)
{
  h->checksum = 0;
  h->checksum = hash_bytes(h, sizeof(*h));
}

int
read_db_header(char *path, struct db_header *h)
{
  int fd = open(path, O_RDONLY);
  if(fd < 0)
    return -1;
  int ok = pread(fd, h, sizeof(*h), 0) == sizeof(*h) && h->magic == DB_MAGIC;
  close(fd);
  if(!ok)
    return -1;
  uint32 saved = h->checksum;
  seal_header(h);
  return h->checksum == saved ? 0 : -1;
}

static int
usable_header(struct db_header *h)
{
  return h->version == DB_VERSION && h->row_size == sizeof(struct db_row) &&
         h->max_rows == MAX_ROWS;
}

static uint64
heap_page_offset(uint page)
{
  return PAGE_SIZE + (uint64)page * PAGE_SIZE;
}

// Write the selected heap and index pages, then a header saying that main.db
// contains everything below lsn.  The caller guarantees that the log up to lsn is
// durable.  The header is one sector and therefore atomic; until it is on disk
// the old checkpoint_lsn still replays the whole log.
int
write_checkpoint(struct db_row *rows, uchar *pages, struct bt_meta *index,
                 struct bt_page *index_pages, uchar *index_selected,
                 uint index_file, uint64 lsn, uint64 txid, uint64 nrows)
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
  if(btree_write(index_file, index, index_pages, index_selected, lsn) < 0)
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
      apply_record(s, &wal_buffer);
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

static int
load_heap(struct shm_state *s)
{
  int fd = open(DB_PATH, O_RDONLY);
  if(fd < 0)
    return -1;
  uint page = 0;
  while(page < HEAP_PAGES &&
        pread(fd, &s->rows[page * ROWS_PER_PAGE], PAGE_SIZE,
              heap_page_offset(page)) == PAGE_SIZE)
    page++;
  close(fd);
  return page == HEAP_PAGES ? 0 : -1;
}

// Load main.db and its index, replay the log on top, write the result back and
// start with an empty log.  Nothing on disk changes before the result has been
// validated, and a crash in here just repeats the work.  The caller has exclusive
// use of the files; ready == 0 keeps every other process away from shared rows.
int
recover_database(struct database *db, int verbose)
{
  struct shm_state *s = db->shm;
  s->ready = 0;
  s->wal_failed = WAL_UNKNOWN;
  if(read_db_header(DB_PATH, &disk_header) < 0 || !usable_header(&disk_header) ||
     load_heap(s) < 0){
    printf("mygres: cannot read %s\n", DB_PATH);
    return -1;
  }
  memset(s->dirty, 0, sizeof(s->dirty));
  s->db_txid = disk_header.txid;
  s->nrows = disk_header.nrows;
  s->checkpoint_lsn = s->next_lsn = disk_header.checkpoint_lsn;
  s->free_hint = 0;
  if(btree_load(s, s->checkpoint_lsn) < 0){
    if(verbose && s->nrows)
      printf("mygres: rebuilding the index\n");
    s->index_file = 1;            // the next copy goes to file 0
    btree_rebuild(s);
  }
  if(redo_wal(s, verbose) < 0)
    return -1;

  // Checked after REDO: a row torn by a checkpoint has been replaced by now.
  uint64 count = 0;
  for(uint i = 0; i < MAX_ROWS; i++){
    struct db_row *r = &s->rows[i];
    if(!valid_row(r)){
      printf("mygres: corrupt row slot=%d\n", i);
      return -1;
    }
    if(r->state != ROW_USED)
      continue;
    count++;
    if(btree_lookup(s, r->table, r->key) != (int)i){
      printf("mygres: index does not match row slot=%d\n", i);
      return -1;
    }
  }
  if(count != s->nrows || count != s->index.nitems){
    printf("mygres: expected rows=%l but found=%l, in the index=%l\n",
           s->nrows, count, s->index.nitems);
    return -1;
  }

  if(s->seg_size[0] > 0 || s->seg_size[1] > 0){
    // Older segment first: the newer one alone is still a valid log.
    if(write_checkpoint(s->rows, s->dirty, &s->index, s->index_pages,
                        s->index_dirty[!s->index_file], !s->index_file,
                        s->next_lsn, s->db_txid, s->nrows) < 0 ||
       truncate_wal(!s->cur_seg, 0) < 0 || truncate_wal(s->cur_seg, 0) < 0){
      printf("mygres: cannot write the recovered database\n");
      return -1;
    }
    s->index_file = !s->index_file;
    memset(s->index_dirty[s->index_file], 0, BT_PAGES);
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
  // Old versions may come from commits that are lost now.
  s->undo_tail = s->undo_head;
  s->undo_lost = s->db_txid;
  s->ckpt_requested = 0;
  s->header_unsure = 0;
  s->epoch++;
  catalog_load(s);
  s->wal_failed = WAL_OK;
  __sync_synchronize();
  s->ready = 1;
  return 0;
}

static void
make_directories(void)
{
  // mkdir returns -1 for an existing directory; both cases are fine.
  mkdir("/var");
  mkdir("/var/lib");
  mkdir("/var/run");
  mkdir(DB_ROOT);
  mkdir(DB_DIR);
}

// Without users there is no login.  An empty pg_auth says so; that it cannot be
// opened never does.
static int
create_auth_file(void)
{
  int fd = open(AUTH_PATH, O_CREATE | O_RDWR, 0600);
  if(fd < 0)
    return -1;
  close(fd);
  return 0;
}

// Empty files without a valid header.  Order matters: main.db goes first and its
// header is written last, by write_checkpoint().  A crash leaves the old database
// or none, never a new one that would replay the old log.
int
create_files(void)
{
  char *others[] = { WAL_PATH, WAL_PATH1, IDX_PATH0, IDX_PATH1 };
  make_directories();
  int fd = open(DB_PATH, O_CREATE | O_RDWR | O_TRUNC);
  if(fd < 0)
    return -1;
  int ok = ftruncate(fd, heap_page_offset(HEAP_PAGES)) == 0 && fsync(fd) == 0;
  close(fd);
  for(uint i = 0; i < 4; i++){
    fd = open(others[i], O_CREATE | O_RDWR | O_TRUNC);
    ok = ok && fd >= 0 && fsync(fd) == 0;
    if(fd >= 0)
      close(fd);
  }
  return ok ? create_auth_file() : -1;
}

int
initialize_database(void)
{
  static uchar no_pages[HEAP_PAGES];
  static struct bt_page root[2];
  uchar selected[2] = { 0, 1 };
  struct bt_meta index;
  memset(&index, 0, sizeof(index));
  index.root = 1;
  index.npages = 2;
  root[1].leaf = 1;
  if(create_files() < 0 ||
     write_checkpoint(0, no_pages, &index, root, selected, 0, 0, 0, 0) < 0)
    return -1;
  printf("mygres: initialized %s rows=%d\n", DB_PATH, MAX_ROWS);
  return 0;
}

// Build the shared area from the files.
int
start_database(struct database *db, int verbose)
{
  int have = read_db_header(DB_PATH, &disk_header) == 0;
  if(create_shared_memory(db) < 0)
    return -1;
  if(!have && (have = upgrade_database(db->shm) == 0) == 0)
    printf("mygres: database is not initialized; run 'mygres init'\n");
  if(have && recover_database(db, verbose) == 0){
    if(create_auth_file() == 0)
      return 0;
    printf("mygres: cannot open %s\n", AUTH_PATH);
  } else if(have)
    printf("mygres: recovery failed; database files left for inspection\n");
  destroy_shared_memory(db);
  return -1;
}

// Validate the shared rows and index, and the files against them.  Dirty pages
// may lag behind on disk; every clean page must match exactly.  Runs in the
// checkpointer, so the files cannot change underneath.
int
check_database(struct database *db)
{
  struct shm_state *s = db->shm;
  static uchar dirty[HEAP_PAGES], index_dirty[BT_PAGES];
  struct bt_meta meta;
  uint64 count = 0;
  uint ndirty = 0;
  int bad = 0;

  if(allocate_copies() < 0)
    return -1;
  shared_lock(&s->lock);
  int ready = s->ready;
  uint64 nrows = s->nrows, txid = s->db_txid, lsn = s->next_lsn;
  uint64 checkpoint_lsn = s->checkpoint_lsn, nitems = s->index.nitems;
  uint npages = s->index.npages, file = s->index_file;
  int header_unsure = s->header_unsure;
  memmove(copy_rows, s->rows, sizeof(s->rows));
  memmove(copy_index, s->index_pages, npages * sizeof(*copy_index));
  memmove(dirty, s->dirty, sizeof(dirty));
  memmove(index_dirty, s->index_dirty[file], sizeof(index_dirty));
  for(uint i = 0; ready && i < MAX_ROWS; i++)
    if(s->rows[i].state == ROW_USED){
      count++;
      if(btree_lookup(s, s->rows[i].table, s->rows[i].key) != (int)i)
        bad++;
    }
  shared_unlock(&s->lock);

  if(bad || count != nrows || count != nitems)
    printf("mygres: expected rows=%l found=%l in the index=%l wrong entries=%d\n",
           nrows, count, nitems, bad++);
  for(uint i = 0; ready && i < MAX_ROWS; i++)
    if(!valid_row(&copy_rows[i])){
      printf("mygres: corrupt row slot=%d\n", i);
      bad++;
    }
  if(read_db_header(DB_PATH, &disk_header) < 0 ||
     (disk_header.checkpoint_lsn != checkpoint_lsn && !header_unsure)){
    printf("mygres: database header does not match shared memory\n");
    bad++;
  }
  int fd = open(DB_PATH, O_RDONLY);
  for(uint i = 0; ready && i < HEAP_PAGES; i++){
    if(dirty[i]){
      ndirty++;
      continue;
    }
    if(pread(fd, disk_rows, PAGE_SIZE, heap_page_offset(i)) != PAGE_SIZE ||
       memcmp(disk_rows, &copy_rows[i * ROWS_PER_PAGE], PAGE_SIZE) != 0){
      printf("mygres: heap page %d differs from shared memory\n", i);
      bad++;
    }
  }
  if(fd >= 0)
    close(fd);
  // The index file is optional; it only has to be right if it claims to be.
  fd = open(file == 0 ? IDX_PATH0 : IDX_PATH1, O_RDONLY);
  int have = fd >= 0 && pread(fd, &meta, sizeof(meta), 0) == sizeof(meta) &&
             meta.magic == IDX_MAGIC && meta.lsn == checkpoint_lsn;
  for(uint i = 1; ready && have && i < npages; i++){
    if(index_dirty[i])
      continue;
    int got = pread(fd, &disk_index_page, PAGE_SIZE, (uint64)i * PAGE_SIZE);
    disk_index_page.checksum = copy_index[i].checksum = 0;
    if(got != PAGE_SIZE ||
       memcmp(&disk_index_page, &copy_index[i], PAGE_SIZE) != 0){
      printf("mygres: index page %d differs from shared memory\n", i);
      bad++;
    }
  }
  if(fd >= 0)
    close(fd);
  int ok = ready && !bad;
  printf("mygres: CHECK %s txid=%l rows=%l dirty-pages=%d index-pages=%d "
         "wal-lsn=%l checkpoint-lsn=%l\n", ok ? "PASS" : "FAIL",
         txid, count, ndirty, npages, lsn, checkpoint_lsn);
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
// write main.db and the older index copy while commits continue in the other
// log segment.
int
run_checkpoint(struct database *db)
{
  struct shm_state *s = db->shm;
  static uchar pages[HEAP_PAGES], index_pages[BT_PAGES];
  int r = -1;

  if(allocate_copies() < 0)
    return -1;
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
  struct bt_meta index = s->index;
  uint file = !s->index_file;
  memmove(pages, s->dirty, sizeof(pages));
  memset(s->dirty, 0, sizeof(s->dirty));
  for(uint i = 0; i < HEAP_PAGES; i++)
    if(pages[i])
      memmove(&copy_rows[i * ROWS_PER_PAGE], &s->rows[i * ROWS_PER_PAGE],
              PAGE_SIZE);
  memmove(index_pages, s->index_dirty[file], sizeof(index_pages));
  memset(s->index_dirty[file], 0, BT_PAGES);
  for(uint i = 1; i < index.npages; i++)
    if(index_pages[i])
      memmove(&copy_index[i], &s->index_pages[i], PAGE_SIZE);
  // If an earlier checkpoint failed, the other segment is still needed; stay
  // in this one until main.db has caught up.
  r = flush_group(db, s->seg_size[other] == 0);
  release_flush(db);
  shared_unlock(&s->lock);
  if(r < 0)
    return -1;                    // recovery rebuilds the dirty maps

  if(write_checkpoint(copy_rows, pages, &index, copy_index, index_pages, file,
                      lsn, txid, nrows) < 0){
    shared_lock(&s->lock);
    for(uint i = 0; i < HEAP_PAGES; i++)
      s->dirty[i] |= pages[i];
    for(uint i = 0; i < BT_PAGES; i++)
      s->index_dirty[file][i] |= index_pages[i];
    s->header_unsure = 1;         // REDO works from either header
    shared_unlock(&s->lock);
    return -1;
  }
  shared_lock(&s->lock);
  s->checkpoint_lsn = lsn;
  s->index_file = file;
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
int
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
