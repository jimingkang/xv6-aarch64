%{
#include <string.h>
#include "update.h"
#include "update.tab.h"
%}
%option noyywrap case-insensitive nounput noinput
%%
update              { return UPDATE; }
set                 { return SET; }
where               { return WHERE; }
and                 { return AND; }
or                  { return OR; }
[a-z_][a-z0-9_]*    { yylval.str = strdup(yytext); return IDENT; }
[0-9]+              { yylval.str = strdup(yytext); return ICONST; }
[ \t\n]+            ;
.                   { return yytext[0]; }
%%
extern int yydebug;
extern struct update result;
int yyparse(void);

static void
show(struct node *n)
{
  if(n->left){
    printf("(");
    show(n->left);
    printf(" %s ", n->text);
    show(n->right);
    printf(")");
  } else
    printf("%s", n->text);
}

int
main(int argc, char **argv)
{
  yydebug = argc > 2;
  yy_scan_string(argv[1]);
  if(yyparse() != 0)
    return 1;
  printf("table %s, column %s = ", result.table, result.column);
  show(result.value);
  if(result.where){
    printf(", where ");
    show(result.where);
  }
  printf("\n");
  return 0;
}
