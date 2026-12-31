// 第 2 步：递归下降，一条规则一个函数。只判断语句对不对，什么也不生成。
//
// 文法（表达式那几条已经消除了左递归）：
//
//    1. stmt   -> UPDATE name SET sets where
//    2. sets   -> set more
//    3. more   -> , set more | 空
//    4. set    -> name = expr
//    5. where  -> WHERE cond | 空
//    6. cond   -> expr = expr
//    7. expr   -> term expr'
//    8. expr'  -> + term expr' | - term expr' | 空
//    9. term   -> factor term'
//   10. term'  -> * factor term' | / factor term' | 空
//   11. factor -> 数字 | 名字 | 字符串 | ( expr )
//
// 函数体就是规则的右边：遇到记号就核对并读下一个，遇到别的规则就调用它的
// 函数。有两种写法的规则（3、5、8、10、11）看当前的记号决定用哪一种。
//
//   cc -o rules parser.c lexer.c
//   ./rules "UPDATE users SET age = age + 1 WHERE id = 1"
#include <stdio.h>
#include <string.h>
#include "lexer.h"

static struct lexer lx;
static int legal = 1;

static void
error(const char *expected)
{
  if(legal && !lx.failed){
    if(lx.token.kind == T_END)
      printf("语法错误：语句没有写完，这里应该是%s\n", expected);
    else
      printf("语法错误：在 \"%s\" 附近（第 %d 个字符），这里应该是%s\n",
             lx.token.text, lx.token.position, expected);
  }
  legal = 0;
}

// 当前记号是不是这个关键字？词法分析不认识关键字，UPDATE 在它眼里只是
// 一个名字，要到这里才分得出来。
static int
is_word(const char *word)
{
  return lx.token.kind == T_NAME && !lx.token.quoted &&
         strcmp(lx.token.text, word) == 0;
}

static int
is_symbol(int symbol)
{
  return lx.token.kind == T_SYMBOL && lx.token.symbol == symbol;
}

static void
advance(void)
{
  if(lex_next(&lx) < 0)
    legal = 0;
}

static void expr(void);

// 规则 11: factor -> 数字 | 名字 | 字符串 | ( expr )
static void
factor(void)
{
  if(lx.token.kind == T_NUMBER || lx.token.kind == T_NAME ||
     lx.token.kind == T_STRING)
    advance();
  else if(is_symbol('(')){
    advance();
    expr();
    if(!legal)
      return;
    if(is_symbol(')'))
      advance();
    else
      error("右括号");
  } else
    error("数字、名字或左括号");
}

// 规则 10: term' -> * factor term' | / factor term' | 空
static void
term_rest(void)
{
  if(!legal)
    return;
  if(is_symbol('*') || is_symbol('/')){
    advance();
    factor();
    term_rest();
  }
  // 否则是“空”：什么也不读，直接返回。
}

// 规则 9: term -> factor term'
static void
term(void)
{
  factor();
  term_rest();
}

// 规则 8: expr' -> + term expr' | - term expr' | 空
static void
expr_rest(void)
{
  if(!legal)
    return;
  if(is_symbol('+') || is_symbol('-')){
    advance();
    term();
    expr_rest();
  }
}

// 规则 7: expr -> term expr'
static void
expr(void)
{
  term();
  expr_rest();
}

// 规则 6: cond -> expr = expr
static void
cond(void)
{
  expr();
  if(!legal)
    return;
  if(!is_symbol('=')){
    error("等号");
    return;
  }
  advance();
  expr();
}

// 规则 5: where -> WHERE cond | 空
static void
where(void)
{
  if(!legal)
    return;
  if(is_word("where")){
    advance();
    cond();
  }
}

// 规则 4: set -> name = expr
static void
set(void)
{
  if(lx.token.kind != T_NAME){
    error("列名");
    return;
  }
  advance();
  if(!is_symbol('=')){
    error("等号");
    return;
  }
  advance();
  expr();
}

// 规则 3: more -> , set more | 空
static void
more(void)
{
  if(!legal)
    return;
  if(is_symbol(',')){
    advance();
    set();
    more();
  }
}

// 规则 2: sets -> set more
static void
sets(void)
{
  set();
  more();
}

// 规则 1: stmt -> UPDATE name SET sets where
static void
stmt(void)
{
  if(!is_word("update")){
    error(" UPDATE");
    return;
  }
  advance();
  if(lx.token.kind != T_NAME){
    error("表名");
    return;
  }
  advance();
  if(!is_word("set")){
    error(" SET");
    return;
  }
  advance();
  sets();
  where();
}

int
main(int argc, char **argv)
{
  if(argc != 2){
    printf("用法：%s \"SQL\"\n", argv[0]);
    return 2;
  }
  lex_start(&lx, argv[1]);
  advance();
  stmt();
  // 规则都用完了，后面不能再有东西。
  if(legal && lx.token.kind != T_END)
    error("语句的结尾");
  if(legal)
    printf("合法\n");
  return !legal;
}
