static int
run_query(struct statement *st, struct params *params, struct prepared *portal,
          int describe, int last, char *tag, uint tag_size)
{
  static char *names[] = { [S_SELECT] = "SELECT", [S_INSERT] = "INSERT 0",
                           [S_UPDATE] = "UPDATE", [S_DELETE] = "DELETE" };
  struct output out = { portal };
  struct transaction *tx = &session.tx;
  begin();
  if(analyze(session.db, st, params) < 0)
    return -1;
  if(st->explain){
    if(make_explain(st, params) < 0)
      return -1;
    if(describe)
      send_row_description(st, 0);
    for(uint i = 0; i < plan_nlines; i++){
      struct value *line = &st->targets[0].expr->value;
      line->text = plan_lines[i];
      line->length = strlen(plan_lines[i]);
      if(send_row(&out, line, 1) < 0)
        return -1;
    }
    strcpy(tag, "EXPLAIN");
    return tx->block || !last ? 0 : commit();
  }
  if(portal && portal->nformats > 1 && portal->nformats != st->ntargets)
    return fail("08P01", "wrong number of result formats");
  if(st->kind == S_SELECT && describe)
    send_row_description(st, 0);
  if(tx_statement_start(session.db, tx) < 0)
    return -1;
  int n = execute(session.db, tx, st, params, send_row, &out);
  if(n < 0 || tx_statement_end(session.db, tx,
                               st->kind == S_SELECT ? 0 : n) < 0)
    return -1;
  if(!tx->block && last && commit() < 0)
    return -1;
  format_text(tag, tag_size, "%s %d", names[st->kind], n);
  return 0;
}
