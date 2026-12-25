static int
resolve_column(struct table_def *t, char *name)
{
  for(uint i = 0; i < t->ncolumns; i++)
    if(strcmp(t->columns[i].name, name) == 0)
      return i;
  return fail("42703", "column \"%s\" does not exist", name);
}
