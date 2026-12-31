#include "user/mygres/mygres.h"

// The B-tree in shared memory, and its two copies on disk.  See struct bt_key for
// what is in it.
//
// The copies are written in turn.  A copy is valid only together with the
// database header that has the same checkpoint LSN.  A checkpoint overwrites the
// older copy before it writes the header, so a crash in between still finds the
// other one, and REDO brings that up to date like the rows.  If no copy fits, the
// index is rebuilt from the rows: it never holds anything that they do not.
//
// Every function here needs the shared lock, except those doing file I/O.

#define PTR_MASK ((1U << TID_BITS) - 1)

static struct bt_item
bt_item(struct bt_key *k, uint ptr)
{
  struct bt_item item = { k->key, k->sub, k->table, k->column << TID_BITS | ptr };
  return item;
}

static uint
bt_ptr(struct bt_item *item)
{
  return item->ptr & PTR_MASK;
}

static void
bt_set_ptr(struct bt_item *item, uint ptr)
{
  item->ptr = (item->ptr & ~PTR_MASK) | ptr;
}

static int
bt_compare(struct bt_item *item, struct bt_key *k)
{
  uint column = item->ptr >> TID_BITS;
  if(item->table != k->table)
    return item->table < k->table ? -1 : 1;
  if(column != k->column)
    return column < k->column ? -1 : 1;
  if(item->key != k->key)
    return item->key < k->key ? -1 : 1;
  return item->sub < k->sub ? -1 : item->sub > k->sub;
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
bt_descend(struct shm_state *s, struct bt_key *key, struct bt_path *path)
{
  uint page = s->index.root;
  path->depth = 0;
  path->upper = 0;
  s->index_descents++;
  for(;;){
    struct bt_page *p = &s->index_pages[page];
    uint lo = 0, hi = p->nitems, d = path->depth++;
    while(lo < hi){
      uint mid = (lo + hi) / 2;
      if(bt_compare(&p->items[mid], key) < 0)
        lo = mid + 1;
      else
        hi = mid;
    }
    path->page[d] = page;
    path->pos[d] = lo;
    path->found = lo < p->nitems && bt_compare(&p->items[lo], key) == 0;
    if(p->leaf)
      return;
    // The first child also takes everything below its key.
    if(!path->found && lo > 0)
      lo--;
    path->pos[d] = lo;
    if(lo + 1 < p->nitems)
      path->upper = &p->items[lo + 1];
    page = bt_ptr(&p->items[lo]);
  }
}

// Put the cursor on the first entry at or after the key: the only walk down the
// tree that a scan needs.
void
btree_seek(struct shm_state *s, struct bt_key *key, struct bt_cursor *c)
{
  struct bt_path path;
  bt_descend(s, key, &path);
  c->page = path.page[path.depth - 1];
  c->pos = path.pos[path.depth - 1];
}

// Give the entry under the cursor and move on, to the next leaf when this one is
// used up.  Returns 0 at the end of the tree.
int
btree_step(struct shm_state *s, struct bt_cursor *c, struct bt_key *key,
           uint *tid)
{
  struct bt_page *p = &s->index_pages[c->page];
  while(c->pos >= p->nitems){
    if(p->next == 0)
      return 0;
    c->page = p->next;
    c->pos = 0;
    p = &s->index_pages[c->page];
  }
  struct bt_item *item = &p->items[c->pos++];
  key->table = item->table;
  key->column = item->ptr >> TID_BITS;
  key->key = item->key;
  key->sub = item->sub;
  *tid = bt_ptr(item);
  return 1;
}

// Move *key to the first entry at or after it.  Returns 0 if there is none.
int
btree_next(struct shm_state *s, struct bt_key *key, uint *tid)
{
  struct bt_cursor c;
  btree_seek(s, key, &c);
  return btree_step(s, &c, key, tid);
}

// The tid of a row, or -1.
int
btree_lookup(struct shm_state *s, uint32 table, uint64 key)
{
  struct bt_key k = { table, 0, key, 0 };
  struct bt_path path;
  bt_descend(s, &k, &path);
  uint d = path.depth - 1;
  return path.found ?
         (int)bt_ptr(&s->index_pages[path.page[d]].items[path.pos[d]]) : -1;
}

static uint
bt_allocate(struct shm_state *s, int leaf)
{
  uint page = s->index.free;
  if(page){
    s->index.free = s->index_pages[page].next;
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
  s->index_pages[page].next = s->index.free;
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
bt_insert(struct shm_state *s, struct bt_key *key, uint tid)
{
  struct bt_path path;
  struct bt_item item = bt_item(key, tid);
  bt_descend(s, key, &path);
  uint d = path.depth - 1, pos = path.pos[d];
  struct bt_page *p = &s->index_pages[path.page[d]];
  if(path.found){
    if(bt_ptr(&p->items[pos]) != tid){
      bt_set_ptr(&p->items[pos], tid);
      bt_touch(s, path.page[d]);
    }
    return 0;
  }
  if(BT_PAGES - s->index.npages + s->index.nfree < path.depth + 1 ||
     path.depth == BT_DEPTH)
    return -1;
  if(key->column)
    s->index.nsecondary++;
  else
    s->index.nitems++;
  // Keep the first key of an inner page a true lower bound.
  for(uint i = 0; i < d; i++){
    struct bt_item *first = &s->index_pages[path.page[i]].items[0];
    if(path.pos[i] == 0 && bt_compare(first, key) > 0){
      *first = bt_item(key, bt_ptr(first));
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
    // Split.  At the right edge of the tree leave the left page full: ascending
    // keys of the newest table then fill the pages completely.
    uint right = bt_allocate(s, p->leaf);
    struct bt_page *r = &s->index_pages[right];
    uint keep = pos == BT_FANOUT && path.upper == 0 ? BT_FANOUT : BT_FANOUT / 2;
    r->nitems = BT_FANOUT - keep;
    if(p->leaf){
      r->next = p->next;
      p->next = right;
    }
    memmove(r->items, &p->items[keep], r->nitems * sizeof(item));
    p->nitems = keep;
    if(pos <= keep && keep < BT_FANOUT)
      bt_add(p, pos, item);
    else
      bt_add(r, pos - keep, item);
    item = r->items[0];
    bt_set_ptr(&item, right);
    if(d == 0){
      uint root = bt_allocate(s, 0);
      struct bt_page *top = &s->index_pages[root];
      top->items[0] = p->items[0];
      bt_set_ptr(&top->items[0], path.page[0]);
      top->items[1] = item;
      top->nitems = 2;
      s->index.root = root;
      return 0;
    }
    pos = path.pos[--d] + 1;
  }
}

// The leaf to the left of the path's, or 0: the last leaf below the child before
// ours, in the lowest page where we are not the first child.
static uint
bt_left(struct shm_state *s, struct bt_path *path)
{
  int d = (int)path->depth - 2;
  while(d >= 0 && path->pos[d] == 0)
    d--;
  if(d < 0)
    return 0;
  struct bt_page *p = &s->index_pages[path->page[d]];
  uint page = bt_ptr(&p->items[path->pos[d] - 1]);
  while(!(p = &s->index_pages[page])->leaf)
    page = bt_ptr(&p->items[p->nitems - 1]);
  return page;
}

void
btree_remove(struct shm_state *s, struct bt_key *key)
{
  struct bt_path path;
  bt_descend(s, key, &path);
  if(!path.found)
    return;
  uint d = path.depth - 1;
  if(key->column)
    s->index.nsecondary--;
  else
    s->index.nitems--;
  // A leaf that becomes empty is freed: take it out of the chain first.
  if(d > 0 && s->index_pages[path.page[d]].nitems == 1){
    uint left = bt_left(s, &path);
    if(left){
      s->index_pages[left].next = s->index_pages[path.page[d]].next;
      bt_touch(s, left);
    }
  }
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
    s->index.root = bt_ptr(&p->items[0]);
    bt_free(s, old);
  }
}

static uint
bt_leaves(struct shm_state *s, uint page, uint16 *leaves, uint n)
{
  struct bt_page *p = &s->index_pages[page];
  if(p->leaf){
    leaves[n++] = page;
    return n;
  }
  for(uint i = 0; i < p->nitems; i++)
    n = bt_leaves(s, bt_ptr(&p->items[i]), leaves, n);
  return n;
}

// Fill the leaves up from left to right and make new inner pages.  Needs no
// memory: the entries only move towards the left.
static void
btree_compact(struct shm_state *s)
{
  static uint16 level[BT_PAGES];
  static uchar keep[BT_PAGES];
  uint n = bt_leaves(s, s->index.root, level, 0), count = 1;
  struct bt_page *to = &s->index_pages[level[0]];
  for(uint i = 1; i < n; i++){
    struct bt_page *from = &s->index_pages[level[i]];
    uint done = 0, left = from->nitems;
    from->nitems = 0;
    while(left){
      if(to->nitems == BT_FANOUT)
        to = &s->index_pages[level[count++]];
      uint some = BT_FANOUT - to->nitems < left ? BT_FANOUT - to->nitems : left;
      memmove(&to->items[to->nitems], &from->items[done],
              some * sizeof(to->items[0]));
      to->nitems += some;
      done += some;
      left -= some;
    }
  }
  memset(keep, 0, sizeof(keep));
  for(uint i = 0; i < count; i++)
    keep[level[i]] = 1;
  s->index.free = s->index.nfree = 0;
  for(uint i = s->index.npages - 1; i > 0; i--)
    if(keep[i])
      bt_touch(s, i);
    else
      bt_free(s, i);
  for(uint i = 0; i < count; i++)
    s->index_pages[level[i]].next = i + 1 < count ? level[i + 1] : 0;
  while(count > 1){
    uint parents = 0;
    for(uint i = 0; i < count; ){
      uint page = bt_allocate(s, 0);
      struct bt_page *p = &s->index_pages[page];
      for(; i < count && p->nitems < BT_FANOUT; i++){
        struct bt_item item = s->index_pages[level[i]].items[0];
        bt_set_ptr(&item, level[i]);
        p->items[p->nitems++] = item;
      }
      level[parents++] = page;
    }
    count = parents;
  }
  s->index.root = level[0];
}

// Add an entry or change its tid.
void
btree_put(struct shm_state *s, struct bt_key *key, uint tid)
{
  if(bt_insert(s, key, tid) == 0)
    return;
  // Many deletions have left the pages nearly empty.  Afterwards there is room:
  // nobody goes above BT_LIMIT entries.
  btree_compact(s);
  bt_insert(s, key, tid);
}

// Start again with column 0 from the rows.
void
btree_rebuild(struct shm_state *s)
{
  memset(&s->index, 0, sizeof(s->index));
  memset(s->index_dirty, 1, sizeof(s->index_dirty));
  s->index.npages = 1;
  s->index.root = bt_allocate(s, 1);
  for(uint i = 0; i < HEAP_PAGES; i++)
    for(uint j = 0; j < s->pages[i].header.slot_count && j < MAX_SLOTS; j++){
      struct slot *slot = &s->pages[i].slots[j];
      struct db_row *r = row_at(s, TID(i, j));
      if(slot->offset == 0 || slot->offset + slot->length > PAGE_SIZE ||
         !valid_row(r, slot->length))
        continue;
      struct bt_key k = { r->table, 0, r->key, 0 };
      btree_put(s, &k, TID(i, j));
    }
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
