static void
simple_query(char *sql)
{
  struct scanner sc;
  int first = 1;
  start_scanner(&sc, sql);
  do {
    // Restart at the current token, so that every statement gets fresh memory.
    if(!first)
      start_scanner(&sc, sc.start + sc.token.position - 1);
    first = 0;
    no_params.count = no_params.bound = 0;
    memset(no_params.types, 0, sizeof(no_params.types));
    if(parse_statement(&sc, &statement) < 0 ||
       run_statement(&statement, &no_params, 0, 1,
                     sc.token.kind == T_END) < 0){
      report_error();             // the rest of the string is not run
      break;
    }
  } while(sc.token.kind != T_END);
  if(session.tx.active && !session.tx.block && commit() < 0)
    report_error();
}
