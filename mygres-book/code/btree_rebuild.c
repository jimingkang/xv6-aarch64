void
btree_rebuild(struct shm_state *s)
{
  memset(&s->index, 0, sizeof(s->index));
  memset(s->index_dirty, 1, sizeof(s->index_dirty));
  s->index.npages = 1;
  s->index.root = bt_allocate(s, 1);
  // Even half-full pages have room for every row.
  for(uint i = 0; i < MAX_ROWS; i++)
    if(s->rows[i].state == ROW_USED)
      bt_insert(s, s->rows[i].table, s->rows[i].key, i);
}
