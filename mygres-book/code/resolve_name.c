static int
resolve_name(struct scope *sc, struct expr *e)
{
  struct scope *s = sc;
  int n = from_column(s->st, e), first = n;
  uint up = 0;
  while(n < -1 && s->parent){
    s = s->parent;
    up++;
    n = s->st->kind == S_INSERT ? -3 : from_column(s->st, e);
  }
  if(n == -1)
    return -1;
  if(n < 0)
    return first == -2 ?
           fail("42P01", "missing FROM-clause entry for table \"%s\"",
                e->value.text) :
           fail("42703", "column \"%s\" does not exist", e->name);
  struct column *column = &statement_table(s->st, COLUMN_TABLE(n))
                             ->columns[n % MAX_COLUMNS];
  e->index = n;
  e->type = column->type;
  e->typmod = column->typmod;
  if(s->limit < COLUMN_TABLE(n))
    return fail("42P01", "invalid reference to FROM-clause entry for table "
                         "\"%s\": its rows are not there yet at this JOIN",
                table_label(s->st, COLUMN_TABLE(n)));
  if(!s->in_aggregate)
    s->bare_column = 1;
  if(up == 0)
    return 0;
  e->kind = E_OUTER;
  e->op = up;
  for(s = sc; up; s = s->parent, up--){
    s->sub->correlated = 1;
    if(up == 1 && s->sub->last_table < COLUMN_TABLE(n))
      s->sub->last_table = COLUMN_TABLE(n);
  }
  return 0;
}
