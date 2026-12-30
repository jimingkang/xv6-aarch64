static int
subquery_run(struct context *c, struct expr *e, struct value *out)
{
  struct subquery *q = e->sub;
  struct statement *st = &q->st;
  struct context inner = { c->params, 0, 0, 0, 0, c, c->db, c->tx };
  struct exec x = { c->db, c->tx, st, &inner, 0, 0 };
  struct palloc_mark mark;
  struct plan *plan;
  int r = -1, found = 0, unknown = 0;
  uint rows = 0;
  memset(out, 0, sizeof(*out));
  out->type = e->type;
  // The query is planned every time: the rows around it decide which part of
  // an index it needs.  What it takes in memory is of no use afterwards.
  if(q->correlated)
    pmark(&mark);
  inner.columns = palloc((st->njoins + 1) * MAX_COLUMNS * sizeof(struct value));
  if(inner.columns && plan_statement(st, &inner, &plan) == 0)
    while((r = next_row(&x, plan)) > 0){
      struct value v, test;
      if(e->op == 'e'){
        found = 1;
        break;                    // one row is enough
      }
      if(x.projected)
        v = x.projected[0];
      else if((r = evaluate(&inner, st->targets[0].expr, &v)) < 0)
        break;
      // The row that the value is from may be gone when the next one is read.
      if((r = keep_value(&v)) < 0)
        break;
      if(e->op == 's'){
        if(rows++){
          r = fail("21000", "more than one row returned by a subquery used as "
                            "an expression");
          break;
        }
        *out = v;
        continue;
      }
      if(!q->correlated){
        if(q->nvalues == q->size){
          uint size = q->size * 2 + 16;
          struct value *values = palloc(size * sizeof(*values));
          if(values == 0){
            r = -1;
            break;
          }
          memmove(values, q->values, q->nvalues * sizeof(*values));
          q->values = values;
          q->size = size;
        }
        q->values[q->nvalues++] = v;
        continue;
      }
      q->hold->value = v;
      if((r = evaluate(c, e->left, &test)) < 0)
        break;
      if(test.null)
        unknown = 1;
      else if(test.number){
        found = 1;
        break;
      }
    }
  if(r >= 0 && e->op == 's'){
    char *copy = 0;
    if(rows == 0)
      out->null = 1;
    if(q->correlated && !out->null && out->text && out->length){
      // The text is in memory that is given back now.
      uint n = out->length;
      if((copy = malloc(n)) == 0)
        return fail("53200", "out of memory");
      memmove(copy, out->text, n);
      prelease(&mark);
      if((out->text = palloc(n)) != 0)
        memmove(out->text, copy, n);
      free(copy);
      return out->text ? 0 : -1;
    }
  } else if(r >= 0){
    out->number = found;
    out->null = !found && unknown;
  }
  if(q->correlated)
    prelease(&mark);
  return r < 0 ? -1 : 0;
}
