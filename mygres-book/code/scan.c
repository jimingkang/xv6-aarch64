static int
scan_row(struct exec *x, struct plan *p)
{
  struct table_def *t = statement_table(x->st, p->rel);
  for(;;){
    while(p->next < p->nrows){
      struct db_row *row = p->rows[p->next++];
      row_decode(t, row, x->c->columns + p->rel * MAX_COLUMNS);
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
