// 写法一：每一级优先级一个函数，低的调用高的。
//
// 这是第 4 步的 expr 和 term 的直接推广。文法是：
//
//   or       -> and { OR and }
//   and      -> not { AND not }
//   not      -> NOT not | compare
//   compare  -> concat { (=|<>|<|>|<=|>=) concat }
//   concat   -> add { || add }
//   add      -> multiply { (+|-) multiply }
//   multiply -> unary { (*|/|%) unary }
//   unary    -> - unary | primary
//
// 越靠下的规则结合得越紧，因为它先被读完，成为上面一级的一个操作数。
// 六个二元的级别长得一模一样，只是运算符和“下一级是谁”不同。
#include <string.h>
#include "lexer.h"
#include "tokens.h"
#include "tree.h"
#include "parser.h"

static struct expr *
parse_unary(void)
{
  if(accept_symbol('-'))
    return unary("-", parse_unary());
  return parse_primary();
}

static struct expr *
parse_multiply(void)
{
  struct expr *left = parse_unary();
  while(left && operator_level() == P_MULTIPLY){
    char op[TEXT_MAX];
    strcpy(op, lx.token.text);
    lex_next(&lx);
    left = binary(op, left, parse_unary());
  }
  return left;
}

static struct expr *
parse_add(void)
{
  struct expr *left = parse_multiply();
  while(left && operator_level() == P_ADD){
    char op[TEXT_MAX];
    strcpy(op, lx.token.text);
    lex_next(&lx);
    left = binary(op, left, parse_multiply());
  }
  return left;
}

static struct expr *
parse_concat(void)
{
  struct expr *left = parse_add();
  while(left && operator_level() == P_CONCAT){
    lex_next(&lx);
    left = binary("||", left, parse_add());
  }
  return left;
}

static struct expr *
parse_compare(void)
{
  struct expr *left = parse_concat();
  while(left && operator_level() == P_COMPARE){
    char op[TEXT_MAX];
    strcpy(op, lx.token.text);
    lex_next(&lx);
    left = binary(op, left, parse_concat());
  }
  return left;
}

static struct expr *
parse_not(void)
{
  if(accept_word("not"))
    return unary("not", parse_not());
  return parse_compare();
}

static struct expr *
parse_and(void)
{
  struct expr *left = parse_not();
  while(left && accept_word("and"))
    left = binary("and", left, parse_not());
  return left;
}

static struct expr *
parse_or(void)
{
  struct expr *left = parse_and();
  while(left && accept_word("or"))
    left = binary("or", left, parse_and());
  return left;
}

struct expr *
parse_expression(void)
{
  return parse_or();
}
