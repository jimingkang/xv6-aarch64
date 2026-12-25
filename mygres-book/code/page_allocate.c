int
page_allocate(struct shm_state *s, uint length, uint *offset)
{
  uchar map[UNITS];
  uint page = 0, need = ROUND8(length) / UNIT, run = 0;
  while(page < HEAP_PAGES && s->free_space[page] < length)
    page++;
  if(page == HEAP_PAGES)
    return -1;
  union page *p = &s->pages[page];
  uint slot = page_free_slot(p), i = UNITS;
  page_map(p, page_front(p, slot), map);
  while(i > 0 && run < need)
    run = map[--i] ? 0 : run + 1;
  *offset = i * UNIT;
  page_set_slot(s, TID(page, slot), *offset, length);
  return TID(page, slot);
}
