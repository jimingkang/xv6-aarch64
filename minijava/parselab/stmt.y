/* The grammar G1 of grammar.py for bison.  bison turns it into the tables
 * yypact, yydefact, yytable, yycheck, yypgoto and yydefgoto; the parser
 * itself (yyparse) is a fixed loop that only looks things up in them.
 *
 * A value is the text of a tree, in the format grammar.py describes.
 */
%{
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <stdarg.h>

int yylex(void);
extern FILE *yyin;
extern int yylineno;

static void
yyerror(const char *s)
{
  fprintf(stderr, "line %d: %s\n", yylineno, s);
  exit(1);
}

static char *
f(const char *fmt, ...)
{
  char *s;
  va_list ap;
  va_start(ap, fmt);
  if(vasprintf(&s, fmt, ap) < 0) exit(1);
  va_end(ap);
  return s;
}

/* the name mjavac's parse_type() gives a type */
static const char *
ctype(const char *t)
{
  if(!strcmp(t, "char") || !strcmp(t, "short") || !strcmp(t, "byte")) return "int";
  return t;
}

static char *
exprstmt(char *e)
{
  if(strncmp(e, "(call ", 6) && strncmp(e, "(new ", 5)) yyerror("not a statement");
  return f("(expr %s)", e);
}

#define BIN(op, a, b) f("(bin %s %s %s)", op, a, b)
%}

%union { char *s; }
%token <s> ID NUM AOP INC
%token IF ELSE WHILE RETURN NEW TRUE FALSE NULLT THIS
%token OROR ANDAND EQ NE LE GE
%type <s> stmts stmt block simple dims expr or and eq rel add mul unary postfix pnn args arglist

%debug
%expect 1   /* if ( e ) s else s: shift the else, as every C and Java compiler does */

%%

prog    : /* empty */
        | prog stmt                      { puts($2); }
        ;
stmts   : /* empty */                    { $$ = ""; }
        | stmts stmt                     { $$ = f("%s %s", $1, $2); }
        ;
stmt    : block
        | IF '(' expr ')' stmt           { $$ = f("(if %s %s -)", $3, $5); }
        | IF '(' expr ')' stmt ELSE stmt { $$ = f("(if %s %s %s)", $3, $5, $7); }
        | WHILE '(' expr ')' stmt        { $$ = f("(while %s %s)", $3, $5); }
        | RETURN ';'                     { $$ = "(return -)"; }
        | RETURN expr ';'                { $$ = f("(return %s)", $2); }
        | ';'                            { $$ = "(block)"; }
        | simple ';'
        ;
block   : '{' stmts '}'                  { $$ = f("(block%s)", $2); }
        ;
simple  : ID ID                          { $$ = f("(var %s %s -)", ctype($1), $2); }
        | ID ID '=' expr                 { $$ = f("(var %s %s %s)", ctype($1), $2, $4); }
        | ID dims ID                     { $$ = f("(var %s%s %s -)", ctype($1), $2, $3); }
        | ID dims ID '=' expr            { $$ = f("(var %s%s %s %s)", ctype($1), $2, $3, $5); }
        | expr '=' expr                  { $$ = f("(assign %s %s)", $1, $3); }
        | expr AOP expr                  { $$ = f("(assign %s (bin %c %s %s))", $1, $2[0], $1, $3); }
        | expr INC                       { $$ = f("(assign1 %s (bin %c %s (num 1)))", $1, $2[0], $1); }
        | expr                           { $$ = exprstmt($1); }
        ;
dims    : '[' ']'                        { $$ = "[]"; }
        | dims '[' ']'                   { $$ = f("%s[]", $1); }
        ;
expr    : or
        | or '?' expr ':' expr           { $$ = f("(cond %s %s %s)", $1, $3, $5); }
        ;
or      : and    | or OROR and           { $$ = BIN("||", $1, $3); } ;
and     : eq     | and ANDAND eq         { $$ = BIN("&&", $1, $3); } ;
eq      : rel    | eq EQ rel             { $$ = BIN("==", $1, $3); }
                 | eq NE rel             { $$ = BIN("!=", $1, $3); } ;
rel     : add    | rel '<' add           { $$ = BIN("<", $1, $3); }
                 | rel LE add            { $$ = BIN("<=", $1, $3); }
                 | rel '>' add           { $$ = BIN(">", $1, $3); }
                 | rel GE add            { $$ = BIN(">=", $1, $3); } ;
add     : mul    | add '+' mul           { $$ = BIN("+", $1, $3); }
                 | add '-' mul           { $$ = BIN("-", $1, $3); } ;
mul     : unary  | mul '*' unary         { $$ = BIN("*", $1, $3); }
                 | mul '/' unary         { $$ = BIN("/", $1, $3); }
                 | mul '%' unary         { $$ = BIN("%", $1, $3); } ;
unary   : '!' unary                      { $$ = f("(not %s)", $2); }
        | '-' unary                      { $$ = f("(neg %s)", $2); }
        | postfix
        ;
postfix : ID                             { $$ = f("(name %s)", $1); }
        | pnn
        ;
pnn     : NUM                            { $$ = f("(num %ld)", strtol($1, 0, 10)); }
        | TRUE                           { $$ = "(bool 1)"; }
        | FALSE                          { $$ = "(bool 0)"; }
        | NULLT                          { $$ = "null"; }
        | THIS                           { $$ = "this"; }
        | ID '(' args ')'                { $$ = f("(call %s -%s)", $1, $3); }
        | '(' expr ')'                   { $$ = $2; }
        | NEW ID '(' args ')'            { $$ = f("(new %s%s)", $2, $4); }
        | NEW ID '[' expr ']'            { $$ = f("(newarr %s %s)", $2, $4); }
        | postfix '.' ID                 { $$ = f("(field %s %s)", $1, $3); }
        | postfix '.' ID '(' args ')'    { $$ = f("(call %s %s%s)", $3, $1, $5); }
        | ID '[' expr ']'                { $$ = f("(index (name %s) %s)", $1, $3); }
        | pnn '[' expr ']'               { $$ = f("(index %s %s)", $1, $3); }
        ;
args    : /* empty */                    { $$ = ""; }
        | arglist
        ;
arglist : expr                           { $$ = f(" %s", $1); }
        | arglist ',' expr               { $$ = f("%s %s", $1, $3); }
        ;

%%

int
main(int argc, char **argv)
{
  int i = 1;
  if(argc > 2 && !strcmp(argv[1], "-d")){ yydebug = 1; i = 2; }   /* print every shift and reduce */
  if(i >= argc || !(yyin = fopen(argv[i], "r"))){
    fprintf(stderr, "usage: lalr [-d] FILE\n");
    return 2;
  }
  return yyparse();
}
