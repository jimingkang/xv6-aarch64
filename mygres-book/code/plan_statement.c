int
plan_statement(struct statement *st, struct context *c, struct plan **plan)
{
  struct plan *p, *scan = 0;
  int all = 0;                    // some node needs every row of the scan
  if(st->kind == S_INSERT || st->table_name == 0)
    p = new_plan(P_RESULT, 0);
  else
    p = plan_from(st, c, &scan);
  if(p == 0)
    return -1;
  if(st->kind != S_SELECT){
    // The rows must all be found before the first one changes: a row that the
    // statement has moved must not be met a second time.
    all = 1;
    p = new_plan(P_MODIFY, p);
  } else if(st->grouped){
    all = 1;
    p = new_plan(P_AGGREGATE, p);
    if(p && st->norder){          // of the groups: they are not rows of a table
      p = new_plan(P_SORT, p);
      if(p)
        p->project = 1;
    }
  } else {
    if(scan && st->norder && !sorted_already(st)){
      all = 1;
      p = new_plan(P_SORT, p);
      if(p)
        p->project = st->njoins > 0;   // joined rows are not rows of a table
    }
    if(p && scan && st->for_update)
      p = new_plan(P_LOCK_ROWS, p);
  }
  if(p && st->kind == S_SELECT && (st->limit || st->offset)){
    p = new_plan(P_LIMIT, p);
    if(scan && !all)
      scan->first_rows = 1;
  }
  *plan = p;
  return p ? 0 : -1;
}
