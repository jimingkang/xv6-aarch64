static int
choose_index(struct statement *st, struct context *c, struct plan *p)
{
  static struct range_set r;
  struct table_def *t = statement_table(st, p->rel);
  int best = 0, dry = c->dry;
  p->table = t->id;
  p->nspans = 1;
  p->spans[0].lo = 0;
  p->spans[0].hi = ~0UL;
  p->nulls = 0;
  // For a later table there are no rows of the earlier ones to go by yet.
  c->dry = dry || p->rel > 0;
  for(int i = -1; i < (int)t->ncolumns; i++){
    int column = i < 0 ? t->rowkey : i;
    if(column < 0 || (i >= 0 && t->columns[i].index == INDEX_NONE))
      continue;
    if(quals_ranges(c, p, p->rel * ROW_VALUES + column, &r) < 0){
      c->dry = dry;
      return -1;
    }
    if(i < 0)
      r.nulls = 0;                // the key of a row is never NULL
    int score = ranges_score(&r);
    if(score > best){
      best = score;
      p->column = i + 1;
      p->nulls = r.nulls;
      p->nspans = r.n;
      memmove(p->spans, r.s, r.n * sizeof(r.s[0]));
    }
  }
  c->dry = dry;
  p->depends = best > 0 && p->rel > 0;
  return 0;
}
