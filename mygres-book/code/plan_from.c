static struct plan *
plan_from(struct statement *st, struct context *c, struct plan **first)
{
  struct plan *p = new_plan(P_SCAN, 0);
  // One table: WHERE stays in one piece, as the statement has it.
  if(p == 0 || add_quals(p, st->where, st->njoins > 0, st->njoins ? 0 : -1) < 0 ||
     choose_index(st, c, p) < 0)
    return 0;
  *first = p;
  for(uint i = 0; i < st->njoins; i++){
    struct join *j = &st->joins[i];
    struct plan *scan = new_plan(P_SCAN, 0), *join = new_plan(P_NEST_LOOP, p);
    if(scan == 0 || join == 0)
      return 0;
    scan->rel = join->rel = i + 1;
    join->inner = scan;
    join->left_join = j->left;
    // A partner is a row that meets ON.  WHERE is about the joined rows; only if
    // every row needs a partner does it come to the same thing.
    if(add_quals(scan, j->on, 0, -1) < 0 ||
       add_quals(j->left ? join : scan, st->where, 1, i + 1) < 0 ||
       choose_index(st, c, scan) < 0)
      return 0;
    p = join;
  }
  return p;
}
