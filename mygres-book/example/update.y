/* The grammar of a small UPDATE, for chapter 20.  In this directory:
     make SQL="UPDATE t SET a = 1 + 2 * 3"
   or, with every step of the parser,
     make trace SQL="..." */
%{
#include <stdio.h>
#include <stdlib.h>
#include "update.h"
int yylex(void);
void yyerror(char const *message);
struct update result;

static struct node *
node(char *text, struct node *left, struct node *right)
{
  struct node *n = malloc(sizeof(*n));
  n->text = text;
  n->left = left;
  n->right = right;
  return n;
}
%}

%union {
  char *str;
  struct node *node;
}
%token UPDATE SET WHERE
%token <str> IDENT ICONST
%type <node> a_expr where_clause

%left     OR
%left     AND
%nonassoc '=' '<' '>'
%left     '+' '-'
%left     '*' '/'

%%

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

%%

void
yyerror(char const *message)
{
  printf("ERROR:  %s\n", message);
}
