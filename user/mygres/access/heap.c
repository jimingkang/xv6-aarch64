#include "user/mygres/mygres.h"

// Rows: where they are in the heap, reading them through a snapshot, locking and
// changing them.

struct db_row *
row_at(struct shm_state *s, uint tid)
{
  union page *p = &s->pages[TID_PAGE(tid)];
  return (struct db_row *)&p->bytes[p->slots[TID_SLOT(tid)].offset];
}

void
seal_row(struct db_row *r)
{
  r->checksum = 0;
  r->checksum = hash_bytes(r, ROW_SIZE(r));
}

// Is this a complete row that ends within space bytes?
int
valid_row(struct db_row *r, uint space)
{
  if(space < ROW_HEADER || ROW_SIZE(r) > space)
    return 0;
  uint32 saved = r->checksum;
  r->checksum = 0;
  uint32 got = hash_bytes(r, ROW_SIZE(r));
  r->checksum = saved;
  return saved == got;
}

// ---- pages ----

#define UNIT  8U                  /* rows start at multiples of this */
#define UNITS (PAGE_SIZE / UNIT)

// Mark what is in use: the front of the page up to `front`, and the rows.
static void
page_map(union page *p, uint front, uchar *map)
{
  memset(map, 0, UNITS);
  memset(map, 1, ROUND8(front) / UNIT);
  for(uint i = 0; i < p->header.slot_count; i++)
    if(p->slots[i].offset)
      memset(&map[p->slots[i].offset / UNIT], 1,
             ROUND8(p->slots[i].length) / UNIT);
}

// The slot that the next row gets.
static uint
page_free_slot(union page *p)
{
  uint i = 0;
  while(i < p->header.slot_count && p->slots[i].offset)
    i++;
  return i;
}

// End of the slots once slot i is in use too.
static uint
page_front(union page *p, uint i)
{
  uint n = p->header.slot_count > i ? p->header.slot_count : i + 1;
  return sizeof(struct page_header) + n * sizeof(struct slot);
}

// Work out the header and the free space again after a change.
static void
page_update(struct shm_state *s, uint page)
{
  uchar map[UNITS];
  union page *p = &s->pages[page];
  struct page_header *h = &p->header;
  while(h->slot_count && p->slots[h->slot_count - 1].offset == 0)
    h->slot_count--;
  h->tuple_count = 0;
  h->free_end = PAGE_SIZE;
  for(uint i = 0; i < h->slot_count; i++)
    if(p->slots[i].offset){
      h->tuple_count++;
      if(p->slots[i].offset < h->free_end)
        h->free_end = p->slots[i].offset;
    }
  h->free_start = sizeof(*h) + h->slot_count * sizeof(struct slot);

  // A longer slot array may run into a row; then the page is full.
  uint slot = page_free_slot(p), run = 0, longest = 0;
  if(slot < MAX_SLOTS && page_front(p, slot) <= h->free_end){
    page_map(p, page_front(p, slot), map);
    for(uint i = 0; i < UNITS; i++){
      run = map[i] ? 0 : run + 1;
      if(run > longest)
        longest = run;
    }
  }
  s->free_space[page] = longest * UNIT;
}

// Say where the row with this tid is.  offset 0: there is none any more.
void
page_set_slot(struct shm_state *s, uint tid, uint offset, uint length)
{
  union page *p = &s->pages[TID_PAGE(tid)];
  uint slot = TID_SLOT(tid);
  // In REDO the header can be older than the slot.
  while(p->header.slot_count <= slot && p->header.slot_count < MAX_SLOTS){
    p->slots[p->header.slot_count].offset = 0;
    p->slots[p->header.slot_count++].length = 0;
  }
  p->slots[slot].offset = offset;
  p->slots[slot].length = offset ? length : 0;
  page_update(s, TID_PAGE(tid));
  s->dirty[TID_PAGE(tid)] = 1;
}

// Find room for a row and reserve it.  Returns the tid, or -1.  The room nearest
// to the end of the page is taken, so that the middle stays free.
int
page_allocate(struct shm_state *s, uint length, uint *offset)
{
  uchar map[UNITS];
  uint page = 0, need = ROUND8(length) / UNIT, run = 0;
  while(page < HEAP_PAGES && s->free_space[page] < length)
    page++;
  if(page == HEAP_PAGES)
    return -1;
  union page *p = &s->pages[page];
  uint slot = page_free_slot(p), i = UNITS;
  page_map(p, page_front(p, slot), map);
  while(i > 0 && run < need)
    run = map[--i] ? 0 : run + 1;
  *offset = i * UNIT;
  page_set_slot(s, TID(page, slot), *offset, length);
  return TID(page, slot);
}

// What a page has for a new row once its rows are pushed together.
static uint
page_room(union page *p)
{
  uint slot = page_free_slot(p), used = ROUND8(page_front(p, slot));
  if(slot >= MAX_SLOTS)
    return 0;
  for(uint i = 0; i < p->header.slot_count; i++)
    if(p->slots[i].offset)
      used += ROUND8(p->slots[i].length);
  return used < PAGE_SIZE ? PAGE_SIZE - used : 0;
}

// A page that has room for a row, but in several pieces.  Returns -1 if there is
// none.  Only looked for when page_allocate() has failed.
int
page_fragmented(struct shm_state *s, uint length)
{
  for(uint page = 0; page < HEAP_PAGES; page++){
    uint room = page_room(&s->pages[page]);
    if(room >= length && room > s->free_space[page])
      return page;
  }
  return -1;
}

// Push the rows of a page together at its end, so that the free space is one
// piece.  The slots stay where they are, so every row keeps its tid, and the
// index need not know.
//
//   | header | slots |  free  | row 2 |  free  | row 0 | free |
//   | header | slots |         free            | row 2 | row 0 |
//
// The row with the highest offset goes first: no row is then moved onto one that
// still has to move.
void
page_compact(struct shm_state *s, uint page)
{
  union page *p = &s->pages[page];
  uint end = PAGE_SIZE, below = PAGE_SIZE;
  for(;;){
    struct slot *next = 0;
    for(uint i = 0; i < p->header.slot_count; i++)
      if(p->slots[i].offset && p->slots[i].offset < below &&
         (next == 0 || p->slots[i].offset > next->offset))
        next = &p->slots[i];
    if(next == 0)
      break;
    below = next->offset;
    end -= ROUND8(next->length);
    memmove(&p->bytes[end], &p->bytes[next->offset], next->length);
    next->offset = end;
  }
  memset(&p->bytes[p->header.free_start], 0, end - p->header.free_start);
  page_update(s, page);
  s->dirty[page] = 1;
  TRACE(2, "page %d: rows pushed together, %d bytes free in one piece", page,
        end - p->header.free_start);
}

// REDO of a page that was pushed together: take all of it from the log.
void
page_restore(struct shm_state *s, uint page, void *image, uint64 lsn)
{
  union page *p = &s->pages[page];
  memmove(p, image, PAGE_SIZE);
  p->header.lsn = lsn;
  page_update(s, page);
  s->dirty[page] = 1;
}

// The first row of a table whose key is not below *key, or 0.
struct db_row *
heap_next(struct shm_state *s, uint32 table, uint64 *key, uint *tid)
{
  struct bt_key k = { table, 0, *key, 0 };
  if(!btree_next(s, &k, tid) || k.table != table || k.column != 0)
    return 0;
  *key = k.key;
  return row_at(s, *tid);
}

// Can the slots be followed at all?  The front of a page is a single sector, so
// not even a power cut leaves other ones.
int
page_usable(union page *p)
{
  if(p->header.slot_count > MAX_SLOTS)
    return 0;
  for(uint i = 0; i < p->header.slot_count; i++)
    if(p->slots[i].offset % UNIT ||
       p->slots[i].offset + p->slots[i].length > PAGE_SIZE)
      return 0;
  return 1;
}

static int
page_verify(struct shm_state *s, uint page)
{
  uchar map[UNITS];
  union page *p = &s->pages[page];
  struct page_header old = p->header;
  memset(map, 0, sizeof(map));
  if(!page_usable(p))
    return -1;
  for(uint i = 0; i < p->header.slot_count; i++){
    struct slot *slot = &p->slots[i];
    if(slot->offset == 0)
      continue;
    if(slot->offset < page_front(p, i))
      return -1;
    struct db_row *r = (struct db_row *)&p->bytes[slot->offset];
    if(!valid_row(r, slot->length) || ROW_SIZE(r) != slot->length ||
       btree_lookup(s, r->table, r->key) != (int)TID(page, i))
      return -1;
    for(uint j = 0; j < ROUND8(slot->length) / UNIT; j++)
      if(map[slot->offset / UNIT + j]++)
        return -1;                // two rows overlap
  }
  page_update(s, page);
  int same = memcmp(&old, &p->header, sizeof(old)) == 0 || old.free_start == 0;
  p->header = old;                // a page that was never used stays all zero
  return same ? 0 : -1;
}

// Every row must be complete, inside its page, and in the index with its tid.
// Counts the rows and fills in free_space[].
int
heap_verify(struct shm_state *s, uint64 *rows)
{
  *rows = 0;
  for(uint i = 0; i < HEAP_PAGES; i++){
    if(page_verify(s, i) < 0){
      printf("mygres: heap page %d is corrupt\n", i);
      return -1;
    }
    *rows += s->pages[i].header.tuple_count;
  }
  return 0;
}

// ---- reading ----

// Make room for more rows, and for one of any size.
static int
rowset_reserve(struct rowset *set, uint extra, uint bytes)
{
  if(set->left < PAGE_SIZE){
    if((set->free = palloc(bytes)) == 0)
      return -1;
    set->left = bytes;
    set->base = set->free;
    set->base_size = bytes;
  }
  if(set->size - set->count >= extra)
    return 0;
  uint size = set->count * 2 + extra;
  struct db_row **rows = palloc(size * sizeof(*rows));
  if(rows == 0)
    return -1;
  memmove(rows, set->rows, set->count * sizeof(*rows));
  set->rows = rows;
  set->size = size;
  return 0;
}

// Forget the rows, but use their memory for the next scan.  For a scan that is
// repeated many times in a statement, like the inner side of a join.
void
rowset_reuse(struct rowset *set)
{
  set->count = 0;
  set->free = set->base;
  set->left = set->base_size;
}

// A copy that stays after the lock is gone.
static struct db_row *
rowset_copy(struct rowset *set, struct db_row *row)
{
  struct db_row *copy = (struct db_row *)set->free;
  uint size = ROUND16(ROW_SIZE(row));
  memmove(copy, row, ROW_SIZE(row));
  set->free += size;
  set->left -= size;
  return copy;
}

// Rows found through an index are looked at again by the executor, so a range of
// values counts as the whole table here.
static int
in_range(struct key_range *range, uint32 table, uint64 key)
{
  return table == range->table &&
         (range->column || (key >= range->lo && key <= range->hi));
}

// Lay an uncommitted change over the rows.
static int
overlay(struct rowset *set, struct staged_tx *staged, struct staged_op *op)
{
  uint lo = 0, hi = set->count;
  if(op->type == OP_LOCK)
    return 0;
  while(lo < hi){
    uint mid = (lo + hi) / 2;
    if(set->rows[mid]->key < op->key)
      lo = mid + 1;
    else
      hi = mid;
  }
  int found = lo < set->count && set->rows[lo]->key == op->key;
  if(op->type == OP_DELETE){
    if(found){
      set->count--;
      memmove(&set->rows[lo], &set->rows[lo + 1],
              (set->count - lo) * sizeof(set->rows[0]));
    }
    return 0;
  }
  if(rowset_reserve(set, 1, 2 * PAGE_SIZE) < 0)
    return -1;
  if(!found){
    memmove(&set->rows[lo + 1], &set->rows[lo],
            (set->count - lo) * sizeof(set->rows[0]));
    set->count++;
  }
  set->rows[lo] = rowset_copy(set, staged_row(staged, op));
  return 0;
}

// Sort rows [from, count) and merge them into the sorted rows before.  A row that
// was replaced while the scan ran is there twice, with the same content.
static int
merge_rows(struct rowset *set, uint from)
{
  struct db_row **old = &set->rows[from], **merged;
  uint n = set->count - from, count = 0;
  if(n == 0)
    return 0;
  for(uint gap = n / 2; gap; gap /= 2)
    for(uint i = gap; i < n; i++){
      struct db_row *row = old[i];
      uint j = i;
      for(; j >= gap && old[j - gap]->key > row->key; j -= gap)
        old[j] = old[j - gap];
      old[j] = row;
    }
  if(from == 0){                  // nothing to merge with: needs no memory
    for(uint i = 0; i < n; i++)
      if(count == 0 || old[count - 1]->key != old[i]->key)
        old[count++] = old[i];
    set->count = count;
    return 0;
  }
  if((merged = palloc(set->count * sizeof(*merged))) == 0)
    return -1;
  for(uint a = 0, b = 0; a < from || b < n; ){
    struct db_row *row = b == n || (a < from && set->rows[a]->key <= old[b]->key) ?
                         set->rows[a++] : old[b++];
    if(count == 0 || merged[count - 1]->key != row->key)
      merged[count++] = row;
  }
  set->rows = merged;
  set->size = set->count;
  set->count = count;
  return 0;
}

static void
remember_read(struct transaction *tx, struct key_range *range)
{
  struct key_range r = *range;
  if(r.column){                   // somebody may give any row such a value
    r.column = 0;
    r.lo = 0;
    r.hi = ~0UL;
  }
  for(uint i = 0; i < tx->nreads; i++)
    if(tx->reads[i].table == r.table && tx->reads[i].lo <= r.lo &&
       tx->reads[i].hi >= r.hi)
      return;
  if(tx->nreads == MAX_TX_READS)
    tx->read_all = 1;
  else
    tx->reads[tx->nreads++] = r;
}

// Collect the rows of a range that the current statement may see.  A range of
// values in an index may give rows that do not belong there.
//
//   read uncommitted   the newest rows and the uncommitted changes of everybody;
//                      UPDATE and DELETE need the committed rows, for which they
//                      then wait
//   other levels       the snapshot in tx: of this statement, or of the
//                      transaction
//
// A transaction always sees its own changes on top.  The lock is dropped now and
// then; the snapshot keeps the result consistent.
//
// A range of row keys can be read in pieces, for a statement that may not want
// all of it: after about max rows the scan stops, and returns 1 with the key to go
// on from in *resume.  What it returns then is complete for the keys before that.
//
// The rows are added to those that out has already.  Scans of several ranges
// into the same set must go from low to high keys.  Ranges of an index may give
// the same row more than once; it is kept once.
int
heap_scan_some(struct database *db, struct transaction *tx,
               struct key_range *range, uint64 max, struct rowset *out,
               uint64 *resume)
{
  static struct staged_tx staged;
  enum { BATCH = 128 };
  struct shm_state *s = db->shm;
  uint64 snapshot = tx->snapshot ? tx->snapshot - 1 : ~0UL;
  struct bt_key key = { range->table, range->column, range->lo, 0 };
  int single = range->lo == range->hi && range->column == 0;
  uint bytes = single ? PAGE_SIZE : 3 * PAGE_SIZE;
  int more = range->lo <= range->hi, changed = 0, stopped = 0;
  struct key_range part = *range; // what has been looked at
  uint before = out->count;

  if(tx->isolation == ISO_SERIALIZABLE && more)
    remember_read(tx, range);
  while(more){
    if(rowset_reserve(out, single ? 1 : BATCH, bytes) < 0)
      return -1;
    shared_lock(&s->lock);
    if(tx_check(s, tx) < 0){
      shared_unlock(&s->lock);
      return -1;
    }
    struct table_def *t = catalog_by_id(s, range->table);
    if(t == 0 || (range->column &&
                  t->columns[BT_TABLE_COLUMN(range->column)].index == INDEX_NONE)){
      shared_unlock(&s->lock);
      return fail(t ? "40001" : "42P01", t ? "the index was dropped; try again" :
                                             "the table was dropped");
    }
    // Down the tree once; then the entries follow each other in the leaves, and
    // every one has the tid of its row.
    struct bt_cursor cursor;
    btree_seek(s, &key, &cursor);
    for(uint i = 0; more && i < BATCH && out->left >= PAGE_SIZE; i++){
      uint tid;
      more = btree_step(s, &cursor, &key, &tid) && key.table == range->table &&
             key.column == range->column && key.key <= range->hi;
      if(!more)
        break;
      struct db_row *row = row_at(s, tid);
      if(row->xmin <= snapshot)
        out->rows[out->count++] = rowset_copy(out, row);
      if(++key.sub == 0 || range->column == 0){
        key.sub = 0;
        more = ++key.key != 0;
      }
      if(more && range->column == 0 && out->count - before >= max){
        part.hi = key.key - 1;
        *resume = key.key;
        stopped = 1;
        more = 0;
      }
    }
    changed = t->last_txid > snapshot;
    if(single){
      if(out->count > before)
        s->index_hits++;
      else
        s->index_misses++;
    }
    shared_unlock(&s->lock);
  }

  uint sorted = range->column ? 0 : out->count;
  if(changed){
    uint64 n = 0;
    for(more = 1; more; ){
      if(rowset_reserve(out, BATCH, 2 * PAGE_SIZE) < 0)
        return -1;
      shared_lock(&s->lock);
      if(snapshot < s->undo_lost){
        shared_unlock(&s->lock);
        return fail("72000", "snapshot too old: its row versions are gone");
      }
      if(n < s->undo_tail)
        n = s->undo_tail;
      for(uint i = 0; i < BATCH && n < s->undo_head && out->left >= PAGE_SIZE;
          i++, n = undo_next(s, n)){
        struct db_row *row = undo_visible(s, n, snapshot);
        if(row && in_range(&part, row->table, row->key))
          out->rows[out->count++] = rowset_copy(out, row);
      }
      more = n < s->undo_head;
      shared_unlock(&s->lock);
    }
  }
  if(merge_rows(out, sorted) < 0)
    return -1;
  if(trace_enabled()){
    shared_lock(&s->lock);
    struct table_def *t = catalog_by_id(s, range->table);
    TRACE(1, tx->snapshot ? "%s: %d rows from pages[]%s, visible up to tx %l" :
                            "%s: %d rows from pages[]%s", t ? t->name : "?",
          out->count - before, changed ? " and undo[]" : "", snapshot);
    shared_unlock(&s->lock);
  }

  for(uint b = 0; b < MAX_BACKENDS; b++){
    if(b != db->self &&
       (tx->isolation != ISO_READ_UNCOMMITTED || tx->changing))
      continue;
    shared_lock(&s->lock);
    staged.nops = s->staged[b].nops;
    staged.used = s->staged[b].used;
    memmove(staged.ops, s->staged[b].ops, staged.nops * sizeof(staged.ops[0]));
    memmove(staged.data, s->staged[b].data, staged.used);
    shared_unlock(&s->lock);
    for(uint i = 0; i < staged.nops; i++)
      if(staged.ops[i].column == 0 &&
         in_range(&part, staged.ops[i].table, staged.ops[i].key) &&
         overlay(out, &staged, &staged.ops[i]) < 0)
        return -1;
  }
  return stopped;
}

int
heap_scan(struct database *db, struct transaction *tx, struct key_range *range,
          struct rowset *out)
{
  uint64 resume;
  memset(out, 0, sizeof(*out));
  return heap_scan_some(db, tx, range, ~0UL, out, &resume);
}

// ---- changing ----

// Lock a key and fetch the newest version of its row, waiting for other
// transactions that changed it.  Returns 1 if there is a row, 0 if not.  With a
// transaction snapshot, a row changed since then is a conflict: the first
// transaction to commit wins.
int
heap_lock(struct database *db, struct transaction *tx, uint32 table, uint64 key,
          struct db_row **row)
{
  static uint64 newest[PAGE_SIZE / 8];
  struct shm_state *s = db->shm;
  struct key_range range = { table, 0, key, key };
  struct db_row *found = 0;

  if(tx->read_only)
    return fail("25006", "cannot change rows in a read-only transaction");
  shared_lock(&s->lock);
  struct staged_op *op = staged_find(s, db->self, table, 0, key);
  if(op == 0){
    if(tx_check(s, tx) < 0 || lock_acquire(db, table, 0, key) < 0 ||
       tx_check(s, tx) < 0)
      goto failed;
    if(tx_uses_snapshot(tx) && tx->snapshot &&
       range_changed(s, &range, tx->snapshot - 1)){
      fail("40001", "could not serialize access due to concurrent update; "
                    "retry the transaction");
      goto failed;
    }
    if((op = staged_add(db, table, 0, key)) == 0)
      goto failed;
    TRACE(1, "lock %s: new entry staged[%d].ops[%d]", trace_key(s, table, 0, key),
          db->self, (int)(op - s->staged[db->self].ops));
  }
  if(op->type == OP_LOCK){
    int tid = btree_lookup(s, table, key);
    // Our result depends on this commit, even if it is not durable yet.
    uint64 needs = s->last_delete_txid;
    if(tid >= 0){
      found = row_at(s, tid);
      needs = found->xmin;
    }
    if(needs > tx->needs)
      tx->needs = needs;
  } else if(op->type == OP_PUT)
    found = staged_row(&s->staged[db->self], op);
  if(found){
    memmove(newest, found, ROW_SIZE(found));
    TRACE(1, "row now: %s, xmin=%l", trace_row(s, found), found->xmin);
  }
  shared_unlock(&s->lock);
  if(found == 0)
    return 0;
  uint size = ROW_SIZE((struct db_row *)newest);
  if((*row = palloc(size)) == 0)
    return -1;
  memmove(*row, newest, size);
  return 1;
failed:
  shared_unlock(&s->lock);
  return -1;
}

// Replace or delete a row that heap_lock() has locked.
int
heap_change(struct database *db, uint32 type, struct db_row *row)
{
  struct shm_state *s = db->shm;
  struct staged_tx *mine = &s->staged[db->self];
  int r = 0;
  shared_lock(&s->lock);
  struct staged_op *op = staged_find(s, db->self, row->table, 0, row->key);
  if(op == 0)
    r = fail("XX000", "row is not locked");
  else if(type == OP_PUT)
    r = staged_store(mine, op, row);
  if(r == 0){
    op->type = type;
    TRACE(1, "staged[%d].ops[%d] = %s %s; pages[] unchanged", db->self,
          (int)(op - mine->ops), type == OP_PUT ? "PUT" : "DELETE",
          trace_row(s, row));
  }
  shared_unlock(&s->lock);
  return r;
}

uint64
heap_new_rowid(struct database *db, uint32 table)
{
  struct shm_state *s = db->shm;
  shared_lock(&s->lock);
  struct table_def *t = catalog_by_id(s, table);
  uint64 id = t ? t->next_rowid++ : 0;
  shared_unlock(&s->lock);
  return id;
}
