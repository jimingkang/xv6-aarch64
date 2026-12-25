static int
parse_update(struct scanner *sc, struct statement *st)
{
  st->kind = S_UPDATE;
  if(parse_table_name(sc, &st->table_name) < 0 || expect_word(sc, "set") < 0)
    return -1;
  do {
    if(st->ntargets == MAX_COLUMNS)
      return fail("54011", "at most %d columns", MAX_COLUMNS);
    struct target *t = &st->targets[st->ntargets++];
    if(parse_name(sc, &t->name) < 0 || expect_symbol(sc, '=') < 0 ||
       (t->expr = parse_expr(sc, 0, 0)) == 0)
      return -1;
  } while(accept_symbol(sc, ','));
  if(parse_where(sc, st) < 0)
    return -1;
  return is_word(sc, "returning") ? unsupported("RETURNING") : 0;
}
