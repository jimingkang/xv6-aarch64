void
index_change(struct shm_state *s, struct table_def *t, struct db_row *old,
             struct db_row *new)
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
    int had = old && !one[i].null, has = new && !two[i].null;
    if(had && has && value_key(&one[i]) == value_key(&two[i]))
      continue;
    if(had){
      struct bt_key k = entry(t->id, i, &one[i], old->key);
      btree_remove(s, &k);
    }
    if(has){
      struct bt_key k = entry(t->id, i, &two[i], new->key);
      btree_put(s, &k, 0);
    }
  }
}
