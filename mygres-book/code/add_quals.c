static int
add_quals(struct plan *p, struct expr *e, int split, int rel)
{
  uint n = 0;
  struct expr *part;
  for(part = e; split && part && part->kind == E_BINARY && part->op == OPERATOR_AND;
      part = part->left)
    n += rel < 0 || (int)last_table(part->right) == rel;
  n += part && (rel < 0 || (int)last_table(part) == rel);
  struct expr **quals = palloc((p->nquals + n + 1) * sizeof(*quals));
  if(quals == 0)
    return -1;
  memmove(quals, p->quals, p->nquals * sizeof(*quals));
  p->quals = quals;
  for(part = e; split && part && part->kind == E_BINARY && part->op == OPERATOR_AND;
      part = part->left)
    if(rel < 0 || (int)last_table(part->right) == rel)
      quals[p->nquals++] = part->right;
  if(part && (rel < 0 || (int)last_table(part) == rel))
    quals[p->nquals++] = part;
  return 0;
}
