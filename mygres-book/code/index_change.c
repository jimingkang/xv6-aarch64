void
index_change(struct shm_state *s, struct table_def *t, struct db_row *old,
             uint old_tid, struct db_row *new, uint tid)
{
  int decoded = 0;
  for(uint i = 0; i < t->ncolumns; i++){
    if(t->columns[i].index == INDEX_NONE)
      continue;
    if(!decoded && old)
      row_decode(t, old, one);
    if(!decoded && new)
      row_decode(t, new, two);
    decoded = 1;
    struct bt_key was = { 0, 0, 0, 0 }, is = was;
    if(old)
      was = entry(t->id, i, &one[i], old->key);
    if(new)
      is = entry(t->id, i, &two[i], new->key);
    int same = old && new && was.column == is.column && was.key == is.key &&
               was.sub == is.sub;
    if(same && old_tid == tid)
      continue;
    if(old && !same)
      btree_remove(s, &was);
    if(new)
      btree_put(s, &is, tid);
  }
}
