void
page_compact(struct shm_state *s, uint page)
{
  union page *p = &s->pages[page];
  uint end = PAGE_SIZE, below = PAGE_SIZE;
  for(;;){
    struct slot *next = 0;
    for(uint i = 0; i < p->header.slot_count; i++)
      if(p->slots[i].offset && p->slots[i].offset < below &&
         (next == 0 || p->slots[i].offset > next->offset))
        next = &p->slots[i];
    if(next == 0)
      break;
    below = next->offset;
    end -= ROUND8(next->length);
    memmove(&p->bytes[end], &p->bytes[next->offset], next->length);
    next->offset = end;
  }
  memset(&p->bytes[p->header.free_start], 0, end - p->header.free_start);
  page_update(s, page);
  s->dirty[page] = 1;
}
