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
