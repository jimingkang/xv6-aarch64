static int
plan_range(struct context *c, struct table_def *t, struct expr *e,
           struct key_range *range)
{
  int best = 0;
  memset(range, 0, sizeof(*range));
  range->table = t->id;
  range->hi = ~0UL;
  for(int i = -1; i < (int)t->ncolumns; i++){
    struct key_range r = *range;
    int column = i < 0 ? t->rowkey : i;
    if(column < 0 || (i >= 0 && t->columns[i].index == INDEX_NONE))
      continue;
    if(column_range(c, e, column, &r) < 0)
      return -1;
    int score = r.lo > r.hi ? 5 : r.lo == r.hi ? 4 : r.lo > 0 && r.hi < ~0UL ? 3 :
                r.lo > 0 || r.hi < ~0UL ? 2 : 0;
    r.column = i + 1;
    if(score > best){
      best = score;
      *range = r;
    }
  }
  return 0;
}
