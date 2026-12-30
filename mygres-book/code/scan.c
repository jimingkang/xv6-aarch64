static int
scan_row(struct exec *x, struct plan *p)
{
  for(;;){
    while(p->next < p->nrows){
      struct db_row *row = p->rows[p->next++];
      if(row_values(x->c, x->st, p->rel, row) < 0)
        return -1;
      int r = quals_true(x->c, p);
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
