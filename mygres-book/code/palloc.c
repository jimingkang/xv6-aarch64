void *
palloc(uint size)
{
  size = (size + 15) & ~15U;
  if(chunks == 0 || chunks->size - chunks->used < size){
    uint want = size > CHUNK ? size : CHUNK;
    struct chunk *c = malloc(sizeof(*c) + 16 + want);
    if(c == 0){
      fail("53200", "out of memory");
      return 0;
    }
    c->next = chunks;
    c->size = want;
    c->used = 0;
    chunks = c;
  }
  char *base = (char *)(((uint64)(chunks + 1) + 15) & ~15UL);
  void *p = base + chunks->used;
  chunks->used += size;
  memset(p, 0, size);
  return p;
}
