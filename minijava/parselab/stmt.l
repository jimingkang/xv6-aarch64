/* The lexer for stmt.y.  flex turns these patterns into one DFA, stored in
 * the tables yy_ec, yy_accept, yy_base, yy_def, yy_nxt and yy_chk; yylex()
 * is a fixed loop that walks the DFA one character at a time.
 */
%option noyywrap nounput noinput yylineno
%{
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "stmt.tab.h"
#define TEXT yylval.s = strdup(yytext)
%}

%%

[ \t\r\n]+              ;
"//".*                  ;
"if"                    return IF;
"else"                  return ELSE;
"while"                 return WHILE;
"return"                return RETURN;
"new"                   return NEW;
"true"                  return TRUE;
"false"                 return FALSE;
"null"                  return NULLT;
"this"                  return THIS;
[A-Za-z_$][A-Za-z0-9_$]* { TEXT; return ID; }
[0-9]+                  { TEXT; return NUM; }
"=="                    return EQ;
"!="                    return NE;
"<="                    return LE;
">="                    return GE;
"&&"                    return ANDAND;
"||"                    return OROR;
"++"|"--"               { TEXT; return INC; }
"+="|"-="|"*="|"/="     { TEXT; return AOP; }
[{}()\[\];,.=<>+\-*/%!?:] return yytext[0];
.                       { fprintf(stderr, "line %d: unexpected character '%s'\n", yylineno, yytext); exit(1); }
