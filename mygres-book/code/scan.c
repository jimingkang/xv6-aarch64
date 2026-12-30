static int
scan_row(struct exec *x, struct plan *p)
{
  for(;;){
    while(p->next < p->nrows){
      struct db_row *row = p->rows[p->next++];
      int r = matches(x->c, x->st, row);
      if(r < 0)
        return -1;
      if(r){
        x->row = row;
        return 1;
      }
    }
    int r = scan_fetch(x, p);
    if(r <= 0)
      return r;
  }
}
