// 第 5 步：SQL 的运算符有很多级，不只是加减和乘除。
//
//   OR  <  AND  <  NOT  <  = <> < > <= >=  <  ||  <  + -  <  * / %  <  负号
//
// 语句的文法只改了一处，WHERE 后面现在是任意的表达式：
//
//   stmt -> UPDATE name SET name = expr { , name = expr } [ WHERE expr ]
//
// 表达式有两种写法，结果完全一样：
//
//   cc -o layered  main.c layered.c  tokens.c tree.c lexer.c
//   cc -o climbing main.c climbing.c tokens.c tree.c lexer.c
//   ./layered  "UPDATE t SET a = 1 + 2 * 3 WHERE NOT a = 1 OR b < 2 AND c > -3"
//   ./climbing "UPDATE t SET a = 1 + 2 * 3 WHERE NOT a = 1 OR b < 2 AND c > -3"
#include <stdio.h>
#include <string.h>
#include "lexer.h"
#include "tokens.h"
#include "tree.h"
#include "parser.h"

int
operator_level(void)
{
  if(is_word("or"))
    return P_OR;
  if(is_word("and"))
    return P_AND;
  if(lx.token.kind != T_SYMBOL)
    return 0;
  switch(lx.token.symbol){
  case '=': case '<': case '>': case T_NE: case T_LE: case T_GE:
    return P_COMPARE;
  case T_CONCAT:
    return P_CONCAT;
  case '+': case '-':
    return P_ADD;
  case '*': case '/': case '%':
    return P_MULTIPLY;
  }
  return 0;
}

struct expr *
parse_primary(void)
{
  struct token t = lx.token;
  if(t.kind == T_NUMBER || t.kind == T_STRING || is_name()){
    lex_next(&lx);
    return new_expr(t.kind == T_NUMBER ? E_NUMBER :
                    t.kind == T_STRING ? E_STRING : E_NAME, t.text);
  }
  if(accept_symbol('(')){
    struct expr *e = parse_expression();
    return e && expect_symbol(')') == 0 ? e : 0;
  }
  syntax_error();
  return 0;
}

static int
parse_update(struct statement *st)
{
  if(expect_word("update") < 0 || parse_name(st->table) < 0 ||
     expect_word("set") < 0)
    return -1;
  do {
    if(st->ntargets == MAX_TARGETS){
      printf("错误：最多 %d 列\n", MAX_TARGETS);
      return -1;
    }
    struct target *t = &st->targets[st->ntargets++];
    if(parse_name(t->name) < 0 || expect_symbol('=') < 0 ||
       (t->expr = parse_expression()) == 0)
      return -1;
  } while(accept_symbol(','));
  if(accept_word("where") && (st->where = parse_expression()) == 0)
    return -1;
  return 0;
}

int
main(int argc, char **argv)
{
  static struct statement st;
  if(argc != 2){
    printf("用法：%s \"SQL\"\n", argv[0]);
    return 2;
  }
  lex_start(&lx, argv[1]);
  lex_next(&lx);
  if(parse_update(&st) < 0 || lx.failed)
    return 1;
  if(lx.token.kind != T_END)
    return -syntax_error();
  print_statement(&st);
  return 0;
}
