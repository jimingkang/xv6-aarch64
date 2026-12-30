static int
scan_restart(struct exec *x, struct plan *p)
{
  p->started = 0;
  p->span = 0;
  p->piece = 0;
  p->next = p->nrows = 0;
  return p->depends ? plan_ranges(x->st, x->c, p) : 0;
}
