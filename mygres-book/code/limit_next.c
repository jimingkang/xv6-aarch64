static int
limit_next(struct exec *x, struct plan *p)
{
  int r;
  if(!p->started){
    p->started = 1;
    p->left = ~0UL;
    if(count_argument(x->c, x->st->limit, "LIMIT", &p->left) < 0 ||
       count_argument(x->c, x->st->offset, "OFFSET", &p->skip) < 0)
      return -1;
  }
  if(p->left == 0)
    return 0;
  for(; p->skip; p->skip--)
    if((r = next_row(x, p->child)) <= 0){
      p->left = 0;
      return r;
    }
  if((r = next_row(x, p->child)) > 0)
    p->left--;
  else
    p->left = 0;
  return r;
}
