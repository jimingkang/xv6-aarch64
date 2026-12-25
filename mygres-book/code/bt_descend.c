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
