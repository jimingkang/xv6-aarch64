uint
catalog_drop_rows(struct shm_state *s, uint32 id, int count_only)
{
  struct { uint32 table; uint64 lo, hi; } part[2] = {
    { id, 0, ~0UL },
    { PG_ATTRIBUTE, ATTRIBUTE_KEY(id, 0), ATTRIBUTE_KEY(id, 31) },
  };
  uint n = 0, slot;
  for(uint i = 0; i < 2; i++){
    uint32 table = part[i].table;
    uint64 key = part[i].lo;
    while(btree_next(s, &table, &key, &slot) && table == part[i].table &&
          key <= part[i].hi){
      n++;
      if(!count_only){
        btree_remove(s, table, key);
        memset(&s->rows[slot], 0, sizeof(s->rows[slot]));
        s->dirty[slot / ROWS_PER_PAGE] = 1;
        if(slot < s->free_hint)
          s->free_hint = slot;
      }
      if(key++ == ~0UL)
        break;
    }
  }
  return n;
}
