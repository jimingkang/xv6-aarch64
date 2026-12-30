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
      struct value *v = x->c->columns + p->rel * ROW_VALUES;
      memset(v, 0, ROW_VALUES * sizeof(*v));
      for(uint i = 0; i < ROW_VALUES; i++){
        v[i].type = i < t->ncolumns ? t->columns[i].type : TYPE_TEXT;
        v[i].null = 1;
      }
      v[MAX_COLUMNS + SYSTEM_XMIN].type = TYPE_INT8;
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
