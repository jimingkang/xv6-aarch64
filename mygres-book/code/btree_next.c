int
btree_next(struct shm_state *s, struct bt_key *key, uint *tid)
{
  struct bt_path path;
  for(;;){
    bt_descend(s, key, &path);
    struct bt_page *p = &s->index_pages[path.page[path.depth - 1]];
    uint pos = path.pos[path.depth - 1];
    struct bt_item *item = pos < p->nitems ? &p->items[pos] : path.upper;
    if(item == 0)
      return 0;
    key->table = item->table;
    key->column = item->ptr >> TID_BITS;
    key->key = item->key;
    key->sub = item->sub;
    if(item != path.upper){
      *tid = bt_ptr(item);
      return 1;
    }
  }
}
