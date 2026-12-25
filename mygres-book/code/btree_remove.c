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
