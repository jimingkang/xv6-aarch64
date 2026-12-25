%token UPDATE SET WHERE
%token <str> IDENT ICONST
%type <node> a_expr where_clause

%left     OR
%left     AND
%nonassoc '=' '<' '>'
%left     '+' '-'
%left     '*' '/'
