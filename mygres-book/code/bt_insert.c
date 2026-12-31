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
