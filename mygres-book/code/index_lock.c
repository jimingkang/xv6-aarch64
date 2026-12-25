int
index_lock(struct database *db, struct transaction *tx, struct table_def *t,
           struct db_row *old, struct db_row *new)
{
  static struct value before[MAX_COLUMNS], after[MAX_COLUMNS];
  int decoded = 0;
  for(uint i = 0; i < t->ncolumns; i++){
    if(t->columns[i].index != INDEX_UNIQUE)
      continue;
    if(!decoded && old)
      row_decode(t, old, before);
    if(!decoded && new)
      row_decode(t, new, after);
    decoded = 1;
    int had = old && !before[i].null, has = new && !after[i].null;
    if(had && has && value_compare(&before[i], &after[i]) == 0)
      continue;
    if((had && lock_value(db, tx, t, i, &before[i], 0, 0) < 0) ||
       (has && lock_value(db, tx, t, i, &after[i], 1, new->key) < 0))
      return -1;
  }
  return 0;
}
