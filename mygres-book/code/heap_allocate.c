int
heap_allocate(struct shm_state *s, uint from)
{
  for(uint i = from; i < MAX_ROWS; i++)
    if(s->rows[i].state != ROW_USED)
      return i;
  return -1;
}
