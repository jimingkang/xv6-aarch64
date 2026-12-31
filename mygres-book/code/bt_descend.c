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
