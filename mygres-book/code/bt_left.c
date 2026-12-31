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
