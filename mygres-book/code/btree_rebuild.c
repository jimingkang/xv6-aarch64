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
