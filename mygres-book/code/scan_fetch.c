static int
scan_fetch(struct exec *x, struct plan *p)
{
  struct key_range range = { p->table, p->column, 0, 0 };
  p->next = p->nrows = 0;
  if(!p->first_rows || p->column){
    if(p->started)
      return 0;
    p->started = 1;
    rowset_reuse(&p->set);
    for(uint i = 0; i < p->nspans; i++){
      range.lo = p->spans[i].lo;
      range.hi = p->spans[i].hi;
      if(heap_scan_some(x->db, x->tx, &range, ~0UL, &p->set, &p->resume) < 0)
        return -1;
    }
    if(p->nulls){                 // they have entries of their own
      range.column = p->column + BT_NULLS;
      range.lo = 0;
      range.hi = ~0UL;
      if(heap_scan_some(x->db, x->tx, &range, ~0UL, &p->set, &p->resume) < 0)
        return -1;
    }
  } else {
    if(p->span == p->nspans)
      return 0;
    range.lo = p->started ? p->resume : p->spans[p->span].lo;
    range.hi = p->spans[p->span].hi;
    p->piece = p->piece ? p->piece * 4 : 64;
    memset(&p->set, 0, sizeof(p->set));
    int r = heap_scan_some(x->db, x->tx, &range, p->piece, &p->set, &p->resume);
    if(r < 0)
      return -1;
    p->started = r;               // 1: this range goes on at resume
    if(r == 0)
      p->span++;
  }
  p->rows = p->set.rows;
  p->nrows = p->set.count;
  return 1;
}
