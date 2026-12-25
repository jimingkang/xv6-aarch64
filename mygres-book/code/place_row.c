static int
place_row(struct shm_state *s, struct table_def *t, uint length, int old,
          uint *offset)
{
  if(s->index.nitems + s->index.nsecondary +
     (commit_record.nops + 1) * (1 + t->ncolumns) > BT_LIMIT)
    return fail("53100", "there is no space left for indexes");
  if(old >= 0){
    struct slot *slot = &s->pages[TID_PAGE(old)].slots[TID_SLOT(old)];
    *offset = slot->offset;
    if(ROUND8(slot->length) >= length)
      return old;
  }
  int tid = page_allocate(s, length, offset);
  return tid < 0 ? fail("53100", "the database is full") : tid;
}
