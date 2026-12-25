UpdateStmt:
    UPDATE IDENT SET IDENT '=' a_expr where_clause
        { result.table = $2; result.column = $4;
          result.value = $6; result.where = $7; }
  ;

where_clause:
    WHERE a_expr        { $$ = $2; }
  | /* empty */         { $$ = NULL; }
  ;

a_expr:
    IDENT               { $$ = node($1, 0, 0); }
  | ICONST              { $$ = node($1, 0, 0); }
  | a_expr '+' a_expr   { $$ = node("+", $1, $3); }
  | a_expr '-' a_expr   { $$ = node("-", $1, $3); }
  | a_expr '*' a_expr   { $$ = node("*", $1, $3); }
  | a_expr '/' a_expr   { $$ = node("/", $1, $3); }
  | a_expr '=' a_expr   { $$ = node("=", $1, $3); }
  | a_expr '<' a_expr   { $$ = node("<", $1, $3); }
  | a_expr '>' a_expr   { $$ = node(">", $1, $3); }
  | a_expr AND a_expr   { $$ = node("AND", $1, $3); }
  | a_expr OR a_expr    { $$ = node("OR", $1, $3); }
  | '(' a_expr ')'      { $$ = $2; }
  ;
