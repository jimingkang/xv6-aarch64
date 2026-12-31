// 第 3 步：把结尾调用自己的规则改成循环，再把“核对一个记号”收成两种小函数。
//
// 第 2 步的规则 3、8、10 都是 “X -> 某些东西 X | 空” 的形状：最后一件事是
// 调用自己。这种递归只是在说“重复零次或多次”，写成循环意思不变：
//
//   more  -> , set more | 空          do { set } while(读到逗号)
//   expr' -> + term expr' | 空        while(读到 + 或 -) term
//
// more、expr_rest、term_rest 三个函数因此消失，文法也可以写得更短（{ } 表示
// 重复零次或多次，[ ] 表示可有可无）：
//
//   stmt   -> UPDATE name SET set { , set } [ WHERE expr = expr ]
//   set    -> name = expr
//   expr   -> term { (+|-) term }
//   term   -> factor { (*|/) factor }
//   factor -> 数字 | 名字 | 字符串 | ( expr )
//
// accept_...() 的意思是“有就读掉，没有也行”，expect_...() 是“必须有”。
// mygres 的 gram.c 从头到尾就是用这几个小函数写成的。
//
//   cc -o loops parser.c lexer.c
//   ./loops "UPDATE users SET age = age + 1, ok = 1 WHERE id = 1"
#include <stdio.h>
#include <string.h>
#include "lexer.h"

static struct lexer lx;

// 函数返回 0 表示成功，-1 表示已经报过错。
static int
syntax_error(void)
{
  if(lx.failed)
    return -1;                    // 词法分析已经说过了
  if(lx.token.kind == T_END)
    printf("语法错误：语句没有写完\n");
  else
    printf("语法错误：在 \"%s\" 附近（第 %d 个字符）\n", lx.token.text,
           lx.token.position);
  lx.failed = 1;
  return -1;
}

static int
is_word(const char *word)
{
  return lx.token.kind == T_NAME && !lx.token.quoted &&
         strcmp(lx.token.text, word) == 0;
}

static int
accept_word(const char *word)
{
  if(!is_word(word))
    return 0;
  lex_next(&lx);
  return 1;
}

static int
expect_word(const char *word)
{
  return accept_word(word) ? 0 : syntax_error();
}

static int
is_symbol(int symbol)
{
  return lx.token.kind == T_SYMBOL && lx.token.symbol == symbol;
}

static int
accept_symbol(int symbol)
{
  if(!is_symbol(symbol))
    return 0;
  lex_next(&lx);
  return 1;
}

static int
expect_symbol(int symbol)
{
  return accept_symbol(symbol) ? 0 : syntax_error();
}

static int
parse_name(void)
{
  if(lx.token.kind != T_NAME)
    return syntax_error();
  return lex_next(&lx);
}

static int parse_expr(void);

// factor -> 数字 | 名字 | 字符串 | ( expr )
static int
parse_factor(void)
{
  if(lx.token.kind == T_NUMBER || lx.token.kind == T_NAME ||
     lx.token.kind == T_STRING)
    return lex_next(&lx);
  if(accept_symbol('('))
    return parse_expr() < 0 ? -1 : expect_symbol(')');
  return syntax_error();
}

// term -> factor { (*|/) factor }
static int
parse_term(void)
{
  if(parse_factor() < 0)
    return -1;
  while(accept_symbol('*') || accept_symbol('/'))
    if(parse_factor() < 0)
      return -1;
  return 0;
}

// expr -> term { (+|-) term }
static int
parse_expr(void)
{
  if(parse_term() < 0)
    return -1;
  while(accept_symbol('+') || accept_symbol('-'))
    if(parse_term() < 0)
      return -1;
  return 0;
}

// stmt -> UPDATE name SET set { , set } [ WHERE expr = expr ]
static int
parse_update(void)
{
  if(expect_word("update") < 0 || parse_name() < 0 || expect_word("set") < 0)
    return -1;
  do {
    if(parse_name() < 0 || expect_symbol('=') < 0 || parse_expr() < 0)
      return -1;
  } while(accept_symbol(','));
  if(accept_word("where"))
    if(parse_expr() < 0 || expect_symbol('=') < 0 || parse_expr() < 0)
      return -1;
  return 0;
}

int
main(int argc, char **argv)
{
  if(argc != 2){
    printf("用法：%s \"SQL\"\n", argv[0]);
    return 2;
  }
  lex_start(&lx, argv[1]);
  lex_next(&lx);
  if(parse_update() < 0 || lx.failed)
    return 1;
  if(lx.token.kind != T_END)
    return -syntax_error();
  printf("合法\n");
  return 0;
}
