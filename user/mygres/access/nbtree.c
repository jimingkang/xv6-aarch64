#include "user/mygres/mygres.h"

// B-tree index in shared memory, and its two copies on disk.
//
// The copies are written in turn.  A copy is valid only together with the
// database header that has the same checkpoint LSN.  A checkpoint overwrites the
// older copy before it writes the header, so a crash in between still finds the
// other one, and REDO brings that up to date like the rows.  If no copy fits, the
// index is rebuilt from the rows: it never holds anything that they do not.
//
// Every function here needs the shared lock, except those doing file I/O.

static int
bt_compare(struct bt_item *item, uint32 table, uint64 key)
{
  if(item->table != table)
    return item->table < table ? -1 : 1;
  return item->key < key ? -1 : item->key > key;
}

static void
bt_touch(struct shm_state *s, uint page)
{
  s->index_dirty[0][page] = s->index_dirty[1][page] = 1;
}

struct bt_path {
  uint depth;                     // page[depth - 1] is the leaf
  uint page[BT_DEPTH];
  uint pos[BT_DEPTH];             // child taken; in the leaf the first item
                                  // that is not below the key
  int found;
  struct bt_item *upper;          // separator right of the leaf, or 0
};

static void
bt_descend(struct shm_state *s, uint32 table, uint64 key, struct bt_path *path)
{
  uint page = s->index.root;
  path->depth = 0;
  path->upper = 0;
  for(;;){
    struct bt_page *p = &s->index_pages[page];
    uint lo = 0, hi = p->nitems, d = path->depth++;
    while(lo < hi){
      uint mid = (lo + hi) / 2;
      if(bt_compare(&p->items[mid], table, key) < 0)
        lo = mid + 1;
      else
        hi = mid;
    }
    path->page[d] = page;
    path->pos[d] = lo;
    path->found = lo < p->nitems && bt_compare(&p->items[lo], table, key) == 0;
    if(p->leaf)
      return;
    // The first child also takes everything below its key.
    if(!path->found && lo > 0)
      lo--;
    path->pos[d] = lo;
    if(lo + 1 < p->nitems)
      path->upper = &p->items[lo + 1];
    page = p->items[lo].ptr;
  }
}

// The first entry at or after (*table, *key).  Returns 0 if there is none.
int
btree_next(struct shm_state *s, uint32 *table, uint64 *key, uint *slot)
{
  struct bt_path path;
  for(;;){
    bt_descend(s, *table, *key, &path);
    struct bt_page *p = &s->index_pages[path.page[path.depth - 1]];
    uint pos = path.pos[path.depth - 1];
    struct bt_item *item = pos < p->nitems ? &p->items[pos] : path.upper;
    if(item == 0)
      return 0;
    *table = item->table;
    *key = item->key;
    if(item != path.upper){
      *slot = item->ptr;
      return 1;
    }
  }
}

// The heap slot of a row, or -1.
int
btree_lookup(struct shm_state *s, uint32 table, uint64 key)
{
  struct bt_path path;
  bt_descend(s, table, key, &path);
  uint d = path.depth - 1;
  return path.found ?
         (int)s->index_pages[path.page[d]].items[path.pos[d]].ptr : -1;
}

static uint
bt_allocate(struct shm_state *s, int leaf)
{
  uint page = s->index.free;
  if(page){
    s->index.free = s->index_pages[page].next_free;
    s->index.nfree--;
  } else
    page = s->index.npages++;
  memset(&s->index_pages[page], 0, 16);
  s->index_pages[page].leaf = leaf;
  bt_touch(s, page);
  return page;
}

static void
bt_free(struct shm_state *s, uint page)
{
  s->index_pages[page].nitems = 0;
  s->index_pages[page].next_free = s->index.free;
  s->index.free = page;
  s->index.nfree++;
  bt_touch(s, page);
}

static void
bt_add(struct bt_page *p, uint pos, struct bt_item item)
{
  memmove(&p->items[pos + 1], &p->items[pos],
          (p->nitems - pos) * sizeof(item));
  p->items[pos] = item;
  p->nitems++;
}

// Returns -1 if the pages could run out.
static int
bt_insert(struct shm_state *s, uint32 table, uint64 key, uint slot)
{
  struct bt_path path;
  struct bt_item item = { key, table, slot };
  bt_descend(s, table, key, &path);
  uint d = path.depth - 1, pos = path.pos[d];
  struct bt_page *p = &s->index_pages[path.page[d]];
  if(path.found){
    if(p->items[pos].ptr != slot){
      p->items[pos].ptr = slot;
      bt_touch(s, path.page[d]);
    }
    return 0;
  }
  if(BT_PAGES - s->index.npages + s->index.nfree < path.depth + 1 ||
     path.depth == BT_DEPTH)
    return -1;
  s->index.nitems++;
  // Keep the first key of an inner page a true lower bound.
  for(uint i = 0; i < d; i++){
    struct bt_item *first = &s->index_pages[path.page[i]].items[0];
    if(path.pos[i] == 0 && bt_compare(first, table, key) > 0){
      first->table = table;
      first->key = key;
      bt_touch(s, path.page[i]);
    }
  }
  for(;;){
    p = &s->index_pages[path.page[d]];
    bt_touch(s, path.page[d]);
    if(p->nitems < BT_FANOUT){
      bt_add(p, pos, item);
      return 0;
    }
    // Split.  When appending, leave the left page full: ascending keys, the
    // usual case, then fill the pages completely.
    uint right = bt_allocate(s, p->leaf);
    struct bt_page *r = &s->index_pages[right];
    uint keep = pos == BT_FANOUT ? BT_FANOUT : BT_FANOUT / 2;
    r->nitems = BT_FANOUT - keep;
    memmove(r->items, &p->items[keep], r->nitems * sizeof(item));
    p->nitems = keep;
    if(pos <= keep && keep < BT_FANOUT)
      bt_add(p, pos, item);
    else
      bt_add(r, pos - keep, item);
    item = r->items[0];
    item.ptr = right;
    if(d == 0){
      uint root = bt_allocate(s, 0);
      struct bt_page *top = &s->index_pages[root];
      top->items[0] = p->items[0];
      top->items[0].ptr = path.page[0];
      top->items[1] = item;
      top->nitems = 2;
      s->index.root = root;
      return 0;
    }
    pos = path.pos[--d] + 1;
  }
}

void
btree_remove(struct shm_state *s, uint32 table, uint64 key)
{
  struct bt_path path;
  bt_descend(s, table, key, &path);
  if(!path.found)
    return;
  uint d = path.depth - 1;
  s->index.nitems--;
  for(;; d--){
    struct bt_page *p = &s->index_pages[path.page[d]];
    uint pos = path.pos[d];
    p->nitems--;
    memmove(&p->items[pos], &p->items[pos + 1],
            (p->nitems - pos) * sizeof(p->items[0]));
    bt_touch(s, path.page[d]);
    // Pages are not merged, only freed once empty.
    if(p->nitems || d == 0)
      break;
    bt_free(s, path.page[d]);
  }
  for(;;){
    uint old = s->index.root;
    struct bt_page *p = &s->index_pages[old];
    if(p->leaf || p->nitems != 1)
      break;
    s->index.root = p->items[0].ptr;
    bt_free(s, old);
  }
}

void
btree_rebuild(struct shm_state *s)
{
  memset(&s->index, 0, sizeof(s->index));
  memset(s->index_dirty, 1, sizeof(s->index_dirty));
  s->index.npages = 1;
  s->index.root = bt_allocate(s, 1);
  // Even half-full pages have room for every row.
  for(uint i = 0; i < MAX_ROWS; i++)
    if(s->rows[i].state == ROW_USED)
      bt_insert(s, s->rows[i].table, s->rows[i].key, i);
}

// Add a row or change its slot.  rows[slot] need not be filled in yet.
void
btree_put(struct shm_state *s, uint32 table, uint64 key, uint slot)
{
  if(bt_insert(s, table, key, slot) == 0)
    return;
  // Many deletions have left the pages nearly empty.
  btree_rebuild(s);
  bt_insert(s, table, key, slot);
}

static char *
index_path(uint file)
{
  return file == 0 ? IDX_PATH0 : IDX_PATH1;
}

static uint32
meta_checksum(struct bt_meta *m)
{
  struct bt_meta copy = *m;
  copy.checksum = 0;
  return hash_bytes(&copy, sizeof(copy));
}

// Write the selected pages of a copy, then its header.  The old header goes first:
// it may name the same checkpoint as the database header, after a crash between
// the two last steps of a recovery, and must not vouch for a mix of old and new
// pages.
int
btree_write(uint file, struct bt_meta *index, struct bt_page *pages,
            uchar *selected, uint64 lsn)
{
  static uchar sector[512];
  struct bt_meta meta = *index;
  int fd = open(index_path(file), O_CREATE | O_RDWR);
  if(fd < 0)
    return -1;
  memset(sector, 0, sizeof(sector));
  int ok = pwrite(fd, sector, sizeof(sector), 0) == sizeof(sector) &&
           fsync(fd) == 0;
  for(uint i = 1; ok && i < meta.npages; i++){
    if(!selected[i])
      continue;
    pages[i].checksum = 0;
    pages[i].checksum = hash_bytes(&pages[i], PAGE_SIZE);
    ok = pwrite(fd, &pages[i], PAGE_SIZE, (uint64)i * PAGE_SIZE) == PAGE_SIZE;
  }
  meta.magic = IDX_MAGIC;
  meta.lsn = lsn;
  meta.checksum = meta_checksum(&meta);
  memmove(sector, &meta, sizeof(meta));
  ok = ok && fsync(fd) == 0 &&
       pwrite(fd, sector, sizeof(sector), 0) == sizeof(sector) &&
       fsync(fd) == 0;
  close(fd);
  return ok ? 0 : -1;
}

static int
btree_load_file(struct shm_state *s, uint file, uint64 lsn)
{
  struct bt_meta meta;
  int fd = open(index_path(file), O_RDONLY);
  if(fd < 0)
    return -1;
  int ok = pread(fd, &meta, sizeof(meta), 0) == sizeof(meta) &&
           meta.magic == IDX_MAGIC && meta.checksum == meta_checksum(&meta) &&
           meta.lsn == lsn && meta.npages <= BT_PAGES &&
           meta.root < meta.npages;
  for(uint i = 1; ok && i < meta.npages; i++){
    struct bt_page *p = &s->index_pages[i];
    ok = pread(fd, p, PAGE_SIZE, (uint64)i * PAGE_SIZE) == PAGE_SIZE;
    uint32 sum = p->checksum;
    p->checksum = 0;
    ok = ok && sum == hash_bytes(p, PAGE_SIZE);
    p->checksum = sum;
  }
  close(fd);
  if(!ok)
    return -1;
  s->index = meta;
  s->index_file = file;
  memset(s->index_dirty[file], 0, BT_PAGES);
  memset(s->index_dirty[!file], 1, BT_PAGES);
  return 0;
}

// Load the copy that belongs to the checkpoint.  -1: it has to be rebuilt.
int
btree_load(struct shm_state *s, uint64 lsn)
{
  return btree_load_file(s, 0, lsn) == 0 ? 0 : btree_load_file(s, 1, lsn);
}
