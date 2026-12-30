static int
next_row(struct exec *x, struct plan *p)
{
  struct value v = { TYPE_BOOL, 0, 0, { 1 }, 0 };
  int r;
  switch(p->kind){
  case P_RESULT:                  // one row, unless WHERE says no
    if(p->done)
      return 0;
    p->done = 1;
    x->row = 0;
    if(x->st->where && evaluate(x->c, x->st->where, &v) < 0)
      return -1;
    return !v.null && v.number;
  case P_SCAN:
    return scan_row(x, p);
  case P_NEST_LOOP:
    return join_next(x, p);
  case P_LOCK_ROWS:               // a row may be gone by the time it is locked
    while((r = next_row(x, p->child)) > 0)
      if((r = lock_match(x->db, x->tx, x->st, x->c, &x->row)) != 0)
        break;
    return r;
  case P_SORT:
    return sort_next(x, p);
  case P_AGGREGATE:
    return aggregate_next(x, p);
  case P_LIMIT:
    return limit_next(x, p);
  default:
    return fail("XX000", "this plan node gives no rows");
  }
}
