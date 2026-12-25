uint
catalog_drop_rows(struct shm_state *s, uint32 id, struct wal_record *w)
{
  struct { uint32 table; uint64 lo, hi; } part[] = {
    { id, 0, ~0UL },
    { PG_ATTRIBUTE, ATTRIBUTE_KEY(id, 0), ATTRIBUTE_KEY(id, 31) },
    { PG_INDEX, ATTRIBUTE_KEY(id, 0), ATTRIBUTE_KEY(id, 31) },
  };
  uint n = 0, tid;
  for(uint i = 0; i < 3; i++){
    uint64 key = part[i].lo;
    while(heap_next(s, part[i].table, &key, &tid) && key <= part[i].hi){
      struct bt_key k = { part[i].table, 0, key, 0 };
      n++;
      if(w){
        btree_remove(s, &k);
        page_set_slot(s, tid, 0, 0);
        s->pages[TID_PAGE(tid)].header.lsn = w->lsn;
      }
      if(key++ == ~0UL)
        break;
    }
  }
  for(uint i = 0; w && i < MAX_COLUMNS; i++)
    index_drop(s, id, i);
  return n;
}
