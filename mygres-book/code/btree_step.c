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
