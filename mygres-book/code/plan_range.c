static struct plan *
plan_scan(struct context *c, struct statement *st)
{
  struct table_def *t = &st->table;
  struct plan *p = new_plan(P_SCAN, 0);
  struct range_set *r = palloc(sizeof(*r));
  int best = 0;
  if(p == 0 || r == 0)
    return 0;
  p->table = t->id;
  p->nspans = 1;
  p->spans[0].hi = ~0UL;
  for(int i = -1; i < (int)t->ncolumns; i++){
    int column = i < 0 ? t->rowkey : i;
    if(column < 0 || (i >= 0 && t->columns[i].index == INDEX_NONE))
      continue;
    if(column_ranges(c, st->where, column, r) < 0)
      return 0;
    int score = ranges_score(r);
    if(score > best){
      best = score;
      p->column = i + 1;
      p->nspans = r->n;
      memmove(p->spans, r->s, r->n * sizeof(r->s[0]));
    }
  }
  return p;
}
