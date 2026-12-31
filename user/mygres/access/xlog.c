#include "user/mygres/mygres.h"

// The write-ahead log: buffer, group commit, REDO and checkpoints.

static struct db_header disk_header;
static struct wal_record wal_buffer;
static union page disk_page;
static struct bt_page disk_index_page;

// The checkpointer copies pages here under the lock and writes them without it.
static union page *copy_heap;
static struct bt_page *copy_index;

static int
allocate_copies(void)
{
  if(copy_heap == 0)
    copy_heap = malloc(HEAP_PAGES * PAGE_SIZE);
  if(copy_index == 0)
    copy_index = malloc(BT_PAGES * sizeof(*copy_index));
  return copy_heap && copy_index ? 0 : -1;
}

static void
seal_wal(struct wal_record *w)
{
  w->magic = WAL_MAGIC;
  w->checksum = 0;
  w->checksum = hash_bytes(w, w->length);
}

static int
valid_wal_header(struct wal_record *w)
{
  if(w->magic != WAL_MAGIC || w->length > sizeof(*w) || w->length % 16)
    return 0;
  // A new leader of a cluster starts with a record that changes nothing.
  if(w->nops == 0)
    return w->term != 0 && w->length == WAL_HEADER_SIZE;
  return w->nops <= MAX_TX_OPS && w->length > WAL_HEADER_SIZE;
}

static int
valid_tid(uint tid)
{
  return TID_PAGE(tid) < HEAP_PAGES && TID_SLOT(tid) < MAX_SLOTS;
}

static int
valid_op(struct wal_op *op)
{
  if(op->old != NO_TID && !valid_tid(op->old))
    return 0;
  if(op->type == OP_DELETE)
    return op->old != NO_TID;
  return op->type == OP_PUT && valid_tid(op->tid) && op->offset % 8 == 0 &&
         op->offset >= sizeof(struct page_header) &&
         op->offset + ROW_SIZE(&op->row) <= PAGE_SIZE;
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
  uint used = 0, size = w->length - WAL_HEADER_SIZE;
  for(uint i = 0; i < w->nops; i++){
    struct wal_op *op = (struct wal_op *)&w->ops[used];
    if(size - used < sizeof(*op))
      return 0;
    if(op->type == OP_PAGE){
      if(size - used < WAL_PAGE_OP || !valid_tid(op->tid) ||
         !page_usable((union page *)&op->row))
        return 0;
      used += WAL_PAGE_OP;
      continue;
    }
    if(!valid_row(&op->row, size - used - 16) || !valid_op(op))
      return 0;
    used += WAL_OP_SIZE(op);
  }
  return used == size;
}

int
valid_wal_record(struct wal_record *w)
{
  return valid_wal_header(w) && valid_wal(w);
}

char *
wal_path(uint seg)
{
  return seg == 0 ? WAL_PATH : WAL_PATH1;
}

static char *
wal_name(uint seg)
{
  return seg == 0 ? "main.wal" : "main.wal.1";
}

// Cut a segment back to `size` bytes, durably.
int
truncate_wal(uint seg, uint64 size)
{
  int fd = open(wal_path(seg), O_RDWR);
  if(fd < 0)
    return -1;
  int ok = ftruncate(fd, size) == 0 && fsync(fd) == 0;
  close(fd);
  TRACE(2, "ftruncate(%s, %l) and fsync: %s", wal_name(seg), size,
        ok ? "done" : "FAILED");
  return ok ? 0 : -1;
}

// Append a group of sealed records and make it durable: the commit point of
// every transaction in it.  -1 means the segment is back to its old length, so
// commits reported as failed cannot reappear at the next REDO.  -2 means that
// nobody knows what it holds.
int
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
  TRACE(4, "pwrite(%s, %d bytes, offset %l), then fsync", wal_name(seg), length, off);
  trace_flush();
  uint64 trace_from = clock_us();
  int ok = pwrite(fd, data, length, off) == (int)length && fsync(fd) == 0;
  close(fd);
  TRACE(4, "%s after %l us", ok ? "on the card" : "FAILED", clock_us() - trace_from);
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

// Read the record that starts at an LSN, or only its header.  1: read, 0: no
// record starts there, -1: I/O error.  For a process that owns the log, or
// reads a part of it that does not change any more.
int
read_wal_at(struct shm_state *s, uint64 lsn, struct wal_record *w, int whole)
{
  uint64 start[2], size[2];
  shared_lock(&s->lock);
  for(uint i = 0; i < 2; i++){
    start[i] = s->seg_start[i];
    size[i] = s->seg_size[i];
  }
  shared_unlock(&s->lock);
  for(uint seg = 0; seg < 2; seg++){
    if(lsn < start[seg] || lsn - start[seg] >= size[seg])
      continue;
    uint64 off = lsn - start[seg];
    int r, fd = open(wal_path(seg), O_RDONLY);
    if(fd < 0)
      return -1;
    if(whole)
      r = read_wal_record(fd, off, size[seg], w);
    else if(size[seg] - off < WAL_HEADER_SIZE)
      r = 0;
    else
      r = pread(fd, w, WAL_HEADER_SIZE, off) != WAL_HEADER_SIZE ? -1 :
          valid_wal_header(w);
    close(fd);
    return r > 0 && w->lsn != lsn ? 0 : r;
  }
  return 0;
}

// Read the log from an LSN on, as far as its segment goes and at most max
// bytes.  Returns the number of bytes, 0 if the log does not have that LSN.
int
read_wal_bytes(struct shm_state *s, uint64 lsn, void *data, uint max)
{
  uint64 start[2], size[2];
  shared_lock(&s->lock);
  for(uint i = 0; i < 2; i++){
    start[i] = s->seg_start[i];
    size[i] = s->seg_size[i];
  }
  shared_unlock(&s->lock);
  for(uint seg = 0; seg < 2; seg++){
    if(lsn < start[seg] || lsn - start[seg] >= size[seg])
      continue;
    uint64 off = lsn - start[seg];
    if(size[seg] - off < max)
      max = size[seg] - off;
    int fd = open(wal_path(seg), O_RDONLY);
    if(fd < 0)
      return -1;
    int n = pread(fd, data, max, off);
    close(fd);
    return n;
  }
  return 0;
}

static void
change_page(struct shm_state *s, uint tid, uint offset, struct db_row *row,
            uint64 lsn)
{
  union page *p = &s->pages[TID_PAGE(tid)];
  TRACE(4, row ? "page %d slot %d: row at offset %d, %d bytes; page LSN %l -> %l" :
                 "page %d slot %d: row removed", TID_PAGE(tid), TID_SLOT(tid),
        offset, row ? ROW_SIZE(row) : 0, p->header.lsn, lsn);
  page_set_slot(s, tid, offset, row ? ROW_SIZE(row) : 0);
  if(row)
    memmove(&p->bytes[offset], row, ROW_SIZE(row));
  p->header.lsn = lsn;
}

// Install the rows of a record, at COMMIT and during REDO.  REDO goes by the tids
// in the record and in the index, not by what is in a page.
void
apply_record(struct shm_state *s, struct wal_record *w)
{
  int catalog = 0;
  uint used = 0;
  for(uint i = 0; i < w->nops; i++){
    struct wal_op *op = (struct wal_op *)&w->ops[used];
    struct db_row *new = &op->row;
    struct bt_key key = { new->table, 0, new->key, 0 };
    if(op->type == OP_PAGE){
      TRACE(4, "page %d: all of it from the log; page LSN -> %l",
            TID_PAGE(op->tid), w->lsn);
      page_restore(s, TID_PAGE(op->tid), &op->row, w->lsn);
      used += WAL_PAGE_OP;
      continue;
    }
    used += WAL_OP_SIZE(op);
    if(s->ready){
      struct table_def *t = catalog_by_id(s, new->table);
      struct db_row *old = op->old == NO_TID ? 0 : row_at(s, op->old);
      TRACE(3, "%s %s", op->type == OP_PUT ? "put" : "delete",
            op->type == OP_PUT || old == 0 ? trace_row(s, new) : trace_row(s, old));
      if(old){
        TRACE(3, "undo[] keeps %s for snapshots before tx %l", trace_row(s, old),
              w->txid);
        undo_push(s, old, w->txid);
      }
      if(t){
        index_change(s, t, old, op->old, op->type == OP_PUT ? new : 0, op->tid);
        t->last_txid = w->txid;
      }
    }
    if(op->old != NO_TID && (op->type == OP_DELETE || op->old != op->tid))
      change_page(s, op->old, 0, 0, w->lsn);
    if(op->type == OP_PUT){
      change_page(s, op->tid, op->offset, new, w->lsn);
      btree_put(s, &key, op->tid);
    } else {
      btree_remove(s, &key);
      s->last_delete_txid = w->txid;
      if(new->table == PG_CLASS)
        catalog_drop_rows(s, new->key, w);
      if(new->table == PG_INDEX)
        index_drop(s, new->key >> 5, (new->key & 31) - 1);
    }
    catalog |= new->table == PG_CLASS || new->table == PG_ATTRIBUTE ||
               new->table == PG_INDEX;
  }
  TRACE(3, "db_txid %l -> %l, rows %l -> %l", s->db_txid, w->txid, s->nrows,
        w->target_count);
  s->db_txid = w->txid;
  s->nrows = w->target_count;
  s->cluster.applied_term = w->term;
  if(catalog && s->ready)
    catalog_load(s);
}

// Give a record its place in the log and apply it.  Lock held.
void
wal_queue(struct shm_state *s, struct wal_record *w)
{
  uint buf = s->active_buf;
  w->lsn = s->next_lsn;
  if(s->cluster.enabled)
    cluster_queued(s, w);
  seal_wal(w);
  TRACE(2, "LSN %l..%l: copied to wal_buf[%d] at %d", w->lsn, w->lsn + w->length,
        buf, s->buf_used[buf]);
  memmove(s->wal_buf[buf] + s->buf_used[buf], w, w->length);
  s->buf_used[buf] += w->length;
  s->next_lsn += w->length;
  apply_record(s, w);
}

// Push the rows of a heap page together, and log the page as it is then.  REDO
// may find a page that a checkpoint wrote only half; it makes such a page whole
// from the rows in the log, which were all the rows that had changed.  These rows
// move without having changed, so they must be in the log too.  Returns -1 if
// the log buffer has no room left for that.  Lock held.
int
wal_compact(struct shm_state *s, uint page)
{
  struct wal_record *w = &wal_buffer;     // otherwise for reading the log
  struct wal_op *op = (struct wal_op *)w->ops;
  if(s->buf_used[s->active_buf] + WAL_PAGE_SIZE +
     MAX_BACKENDS * sizeof(struct wal_record) > WAL_BUFFER_SIZE)
    return -1;
  page_compact(s, page);
  memset(w, 0, WAL_PAGE_SIZE - PAGE_SIZE);
  w->length = WAL_PAGE_SIZE;
  w->txid = s->db_txid;
  w->target_count = s->nrows;
  w->nops = 1;
  op->type = OP_PAGE;
  op->old = NO_TID;
  op->tid = TID(page, 0);
  memmove(&op->row, &s->pages[page], PAGE_SIZE);
  wal_queue(s, w);
  s->compactions++;
  return 0;
}

// Wake every backend waiting for the log.  Those covered by durable_txid are
// done; the others look for a new leader.  After a failure all of them lose.
void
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
      TRACE(4, "wake backend %d, which waits for tx %l", i, w->txid);
    if(i != db->self)
      sync_signal(w->sem, 1);
  }
}

// Write all queued records with one fsync.  Called and returns with the lock
// held and flushing owned by the caller, but drops the lock around the I/O so
// that the next group can queue up in the other buffer.  With switch_seg,
// records queued from now on go to the other (empty) segment.
int
flush_group(struct database *db, int switch_seg)
{
  struct shm_state *s = db->shm;
  uint buf = s->active_buf, seg = s->cur_seg, length = s->buf_used[buf];
  uint64 off = s->seg_size[seg], txid = s->db_txid, end = s->next_lsn;
  uint32 term = s->cluster.queued_term;

  s->active_buf = !buf;
  if(switch_seg){
    s->cur_seg = !seg;
    // A standby of a cluster has more log than is in its pages.
    s->seg_start[!seg] = s->cluster.enabled && s->cluster.flushed_lsn > end ?
                         s->cluster.flushed_lsn : end;
  }
  if(length == 0)
    return 0;
  TRACE(3, "write wal_buf[%d], %d bytes, up to tx %l; new commits use wal_buf[%d]",
        buf, length, txid, !buf);
  shared_unlock(&s->lock);
  int r = append_wal(seg, off, s->wal_buf[buf], length);
  shared_lock(&s->lock);
  s->buf_used[buf] = 0;
  if(r == 0){
    TRACE(3, "durable_txid %l -> %l, %s has %l bytes", s->durable_txid, txid,
          wal_name(seg), off + length);
    s->seg_size[seg] = off + length;
    s->wal_flushes++;
    if(s->cluster.enabled){
      // On this machine's card only: a majority must have it.
      cluster_flushed(db, end, term);
      return 0;
    }
    s->durable_txid = txid;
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
  if(s->cluster.enabled)
    cluster_failed(s);
  wake_flush_waiters(db, 1);
  sync_signal(s->ckpt_sem, 1);
  return -1;
}

// Give up WAL file I/O.  The checkpointer goes first if it is waiting.
void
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
    TRACE(2, "tx %l > durable_txid %l: not on the card yet", txid, s->durable_txid);
    w->kind = WAIT_FLUSH;
    w->txid = txid;
    w->state = WAIT_PENDING;
    while(w->state == WAIT_PENDING){
      // In a cluster the record may be on the card and wait for the others.
      if(!s->flushing && !s->ckpt_waiting &&
         (!s->cluster.enabled || s->buf_used[s->active_buf])){
        s->flushing = 1;
        flush_group(db, 0);
        release_flush(db);
        continue;
      }
      TRACE(2, "another process writes the log: sleep on waiters[%d].sem", db->self);
      shared_unlock(&s->lock);
      trace_flush();
      int r = sync_wait(w->sem);
      shared_lock(&s->lock);
      TRACE(2, "woken, durable_txid=%l", s->durable_txid);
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
  return h->version == DB_VERSION && h->page_size == PAGE_SIZE &&
         h->heap_pages == HEAP_PAGES;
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
write_checkpoint(union page *heap, uchar *selected, struct bt_meta *index,
                 struct bt_page *index_pages, uchar *index_selected,
                 uint index_file, uint64 lsn, uint64 txid, uint64 nrows,
                 uint32 term)
{
  int wrote = 0;
  int fd = open(DB_PATH, O_RDWR);
  if(fd < 0)
    return -1;
  for(uint i = 0; i < HEAP_PAGES; i++){
    if(!selected[i])
      continue;
    TRACE(2, "pwrite(main.db, page %d, offset %l)", i, heap_page_offset(i));
    if(pwrite(fd, &heap[i], PAGE_SIZE,
              heap_page_offset(i)) != PAGE_SIZE)
      goto fail;
    wrote = 1;
  }
  if(wrote && fsync(fd) < 0)
    goto fail;
  TRACE(2, "fsync; next the changed pages of main.idx.%d", index_file);
  if(btree_write(index_file, index, index_pages, index_selected, lsn) < 0)
    goto fail;

  memset(&disk_header, 0, sizeof(disk_header));
  disk_header.magic = DB_MAGIC;
  disk_header.version = DB_VERSION;
  disk_header.page_size = PAGE_SIZE;
  disk_header.heap_pages = HEAP_PAGES;
  disk_header.txid = txid;
  disk_header.nrows = nrows;
  disk_header.checkpoint_lsn = lsn;
  disk_header.term = term;
  seal_header(&disk_header);
  if(pwrite(fd, &disk_header, sizeof(disk_header), 0) !=
       sizeof(disk_header) || fsync(fd) < 0)
    goto fail;
  close(fd);
  TRACE(2, "header of main.db on the card: checkpoint_lsn=%l, tx %l", lsn, txid);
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
  int cluster;                    // replay only what is committed for sure:
  uint64 limit;                   // the records that end at or below this
  uint64 applied;                 // where the last replayed record ended
  uint32 last_term;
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
    r->last_term = wal_buffer.term;
    off += wal_buffer.length;
    if(wal_buffer.lsn >= s->checkpoint_lsn && (!r->cluster || r->lsn <= r->limit)){
      apply_record(s, &wal_buffer);
      r->applied = r->lsn;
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
  // A cluster node keeps its log, so the next record must find a clean end.
  if(r->cluster){
    if(truncate_wal(seg, off) < 0)
      return -1;
    r->size[seg] = off;
  }
  return 0;
}

// Replay every record at or above checkpoint_lsn into shared memory.
static int
redo_wal(struct shm_state *s, uint64 *replayed, int verbose)
{
  struct redo_state r;
  struct stat st;
  int result = -1;

  memset(&r, 0, sizeof(r));
  r.cluster = s->cluster.enabled;
  r.limit = cluster_limit(s);
  r.last_term = disk_header.term;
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

  if(r.cluster){
    // The log stays as it is.  Only a part of it may be in the pages.
    uint64 end = r.lsn > s->checkpoint_lsn ? r.lsn : s->checkpoint_lsn;
    shared_lock(&s->lock);
    if(r.applied > s->next_lsn)
      s->next_lsn = r.applied;
    s->cluster.flushed_lsn = end;
    s->cluster.last_term = r.last_term;
    for(uint i = 0; i < 2; i++)
      s->seg_start[i] = r.first[i] ? r.first_lsn[i] : end;
    s->seg_size[0] = r.size[0];
    s->seg_size[1] = r.size[1];
    s->cur_seg = newer;
    shared_unlock(&s->lock);
  } else if(r.lsn > s->next_lsn)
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
  *replayed = r.replayed;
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
        pread(fd, &s->pages[page], PAGE_SIZE,
              heap_page_offset(page)) == PAGE_SIZE)
    page++;
  close(fd);
  for(uint i = 0; i < page; i++)
    if(!page_usable(&s->pages[i])){
      printf("mygres: heap page %d is corrupt\n", i);
      return -1;
    }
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
  s->cluster.applied_term = disk_header.term;
  int loaded = btree_load(s, s->checkpoint_lsn) == 0;
  if(!loaded){
    if(verbose && s->nrows)
      printf("mygres: rebuilding the index\n");
    s->index_file = 1;            // the next copy goes to file 0
    btree_rebuild(s);
  }
  uint64 replayed, count;
  if(redo_wal(s, &replayed, verbose) < 0)
    return -1;

  // Checked after REDO: rows torn by a checkpoint have been replaced by now.
  if(heap_verify(s, &count) < 0)
    return -1;
  if(count != s->nrows || count != s->index.nitems){
    printf("mygres: expected rows=%l but found=%l, in the index=%l\n",
           s->nrows, count, s->index.nitems);
    return -1;
  }
  catalog_load(s);
  if(replayed || !loaded)
    index_rebuild(s);

  // A cluster node keeps its log: the others may need it, and what is not
  // committed yet is not in the pages.
  if(!s->cluster.enabled && (s->seg_size[0] > 0 || s->seg_size[1] > 0)){
    // Older segment first: the newer one alone is still a valid log.
    if(write_checkpoint(s->pages, s->dirty, &s->index, s->index_pages,
                        s->index_dirty[!s->index_file], !s->index_file,
                        s->next_lsn, s->db_txid, s->nrows, 0) < 0 ||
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
  if(!s->cluster.enabled){
    s->cur_seg = 0;
    s->seg_size[0] = s->seg_size[1] = 0;
    s->seg_start[0] = s->next_lsn;
  }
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
  s->wal_failed = WAL_OK;
  if(s->cluster.enabled)
    cluster_recovered(s);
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
     write_checkpoint(0, no_pages, &index, root, selected, 0, 0, 0, 0, 0) < 0)
    return -1;
  printf("mygres: initialized %s, %d KiB for rows\n", DB_PATH,
         HEAP_PAGES * PAGE_SIZE / 1024);
  return 0;
}

// Build the shared area from the files.
int
start_database(struct database *db, int verbose)
{
  int have = read_db_header(DB_PATH, &disk_header) == 0;
  if(create_shared_memory(db) < 0)
    return -1;
  if(cluster_load(db->shm) < 0){
    destroy_shared_memory(db);
    return -1;
  }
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
  uint64 nsecondary = s->index.nsecondary, secondary = 0;
  uint npages = s->index.npages, file = s->index_file;
  int header_unsure = s->header_unsure;
  memmove(copy_heap, s->pages, sizeof(s->pages));
  memmove(copy_index, s->index_pages, npages * sizeof(*copy_index));
  memmove(dirty, s->dirty, sizeof(dirty));
  memmove(index_dirty, s->index_dirty[file], sizeof(index_dirty));
  if(ready && heap_verify(s, &count) < 0)
    bad++;
  for(uint i = 0; ready && !bad && i < HEAP_PAGES; i++)
    for(uint j = 0; !bad && j < s->pages[i].header.slot_count; j++){
      if(s->pages[i].slots[j].offset == 0)
        continue;
      int n = index_check(s, row_at(s, TID(i, j)), TID(i, j));
      if(n < 0){
        printf("mygres: heap page %d: a row is missing in an index\n", i);
        bad++;
      } else
        secondary += n;
    }
  shared_unlock(&s->lock);

  if(!bad && (count != nrows || count != nitems || secondary != nsecondary)){
    printf("mygres: expected rows=%l found=%l in the index=%l; "
           "other index entries=%l found=%l\n",
           nrows, count, nitems, nsecondary, secondary);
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
    if(pread(fd, &disk_page, PAGE_SIZE, heap_page_offset(i)) != PAGE_SIZE ||
       memcmp(&disk_page, &copy_heap[i], PAGE_SIZE) != 0){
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
  if(s->seg_size[other] && s->checkpoint_lsn >= s->seg_start[s->cur_seg] &&
     s->seg_start[s->cur_seg] <= cluster_keep(s)){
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
  uint32 term = s->cluster.applied_term;
  struct bt_meta index = s->index;
  uint file = !s->index_file;
  TRACE(1, "start: checkpoint_lsn=%l, next_lsn=%l, up to tx %l", s->checkpoint_lsn,
        lsn, txid);
  memmove(pages, s->dirty, sizeof(pages));
  memset(s->dirty, 0, sizeof(s->dirty));
  for(uint i = 0; i < HEAP_PAGES; i++)
    if(pages[i]){
      copy_heap[i] = s->pages[i];
      TRACE(1, "dirty page %d copied, page LSN %l", i, s->pages[i].header.lsn);
    }
  memmove(index_pages, s->index_dirty[file], sizeof(index_pages));
  memset(s->index_dirty[file], 0, BT_PAGES);
  for(uint i = 1; i < index.npages; i++)
    if(index_pages[i])
      memmove(&copy_index[i], &s->index_pages[i], PAGE_SIZE);
  // If an earlier checkpoint failed, the other segment is still needed; stay
  // in this one until main.db has caught up.
  r = flush_group(db, s->seg_size[other] == 0);
  TRACE(1, "new commits go to %s; now write without the lock", wal_name(s->cur_seg));
  release_flush(db);
  shared_unlock(&s->lock);
  if(r < 0)
    return -1;                    // recovery rebuilds the dirty maps

  // In a cluster the pages of a leader may have what a majority does not have
  // yet, and what may never be committed.  That must not get into main.db.
  if((s->cluster.enabled && cluster_before_checkpoint(db, lsn) < 0) ||
     write_checkpoint(copy_heap, pages, &index, copy_index, index_pages, file,
                      lsn, txid, nrows, term) < 0){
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
  TRACE(1, "checkpoint_lsn %l -> %l: older log is not needed", s->checkpoint_lsn,
        lsn);
  s->checkpoint_lsn = lsn;
  s->index_file = file;
  s->header_unsure = 0;
  s->checkpoints++;
  // A cluster node keeps the older segment while its own pages or another
  // node still need it, and a standby may be writing the log right now.
  int owned = s->cluster.enabled && acquire_flush(s) == 0;
  other = !s->cur_seg;
  int cut = !s->cluster.enabled ||
            (owned && lsn >= s->seg_start[s->cur_seg] &&
             s->seg_start[s->cur_seg] <= cluster_keep(s));
  shared_unlock(&s->lock);

  // If this fails, REDO skips the segment and the next checkpoint retries.
  cut = cut && truncate_wal(other, 0) == 0;
  shared_lock(&s->lock);
  if(cut)
    s->seg_size[other] = 0;
  if(owned)
    release_flush(db);
  shared_unlock(&s->lock);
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
