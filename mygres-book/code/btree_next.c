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
