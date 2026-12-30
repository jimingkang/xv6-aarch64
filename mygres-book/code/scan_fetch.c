static int
scan_fetch(struct exec *x, struct plan *p)
{
  struct key_range range = { p->table, p->column, 0, 0 };
  struct rowset set;
  p->next = p->nrows = 0;
  if(!p->first_rows || p->column){
    if(p->started)
      return 0;
    p->started = 1;
    for(uint i = 0; i < p->nspans; i++){
      range.lo = p->spans[i].lo;
      range.hi = p->spans[i].hi;
      if(heap_scan(x->db, x->tx, &range, &set) < 0 || scan_add(p, &set) < 0)
        return -1;
    }
    if(p->column && p->nspans > 1)
      scan_merge(p);
    return 1;
  }
  if(p->span == p->nspans)
    return 0;
  range.lo = p->started ? p->resume : p->spans[p->span].lo;
  range.hi = p->spans[p->span].hi;
  p->piece = p->piece ? p->piece * 4 : 64;
  int r = heap_scan_some(x->db, x->tx, &range, p->piece, &set, &p->resume);
  if(r < 0)
    return -1;
  p->started = r;                 // 1: this range goes on at resume
  if(r == 0)
    p->span++;
  p->rows = set.rows;
  p->nrows = set.count;
  return 1;
}
