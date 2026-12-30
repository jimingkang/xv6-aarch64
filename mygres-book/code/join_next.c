static int
join_next(struct exec *x, struct plan *p)
{
  struct table_def *t = statement_table(x->st, p->rel);
  for(;;){
    int r;
    if(!p->started){
      if((r = next_row(x, p->child)) <= 0)
        return r;
      if(scan_restart(x, p->inner) < 0)
        return -1;
      p->started = 1;
      p->matched = 0;
    }
    if((r = next_row(x, p->inner)) < 0)
      return -1;
    if(r == 0){
      p->started = 0;
      if(!p->left_join || p->matched)
        continue;
      struct value *v = x->c->columns + p->rel * MAX_COLUMNS;
      memset(v, 0, t->ncolumns * sizeof(*v));
      for(uint i = 0; i < t->ncolumns; i++){
        v[i].type = t->columns[i].type;
        v[i].null = 1;
      }
    }
    p->matched = 1;
    if((r = quals_true(x->c, p)) < 0)
      return -1;
    if(r){
      x->row = 0;
      return 1;
    }
  }
}
