// 写法二：优先级爬升。一个函数处理所有级别。
//
// layered.c 里六个二元的函数只有两处不同：认哪些运算符，下一级是谁。把
// “现在是哪一级”变成参数，它们就合成了一个函数。
//
// parse_expr(level) 的意思是：读一个表达式，里面只包含不低于 level 级的
// 运算符。先读一个操作数，然后看运算符：比 level 低，就不归我管，留给调用
// 我的人；否则读掉它，右边用 parse_expr(found + 1) 去读，那里只收更紧的
// 运算符，同级的留给这里的循环，所以同级从左往右结合。
//
// mygres 的 gram.c 用的就是这种写法，函数名和结构都相同。
#include <string.h>
#include "lexer.h"
#include "tokens.h"
#include "tree.h"
#include "parser.h"

static struct expr *
parse_expr(int level)
{
  struct expr *left;
  if(level <= P_NOT && accept_word("not"))
    left = unary("not", parse_expr(P_NOT));
  else if(accept_symbol('-'))
    left = unary("-", parse_expr(P_NEGATE));
  else
    left = parse_primary();
  while(left){
    char op[TEXT_MAX];
    int found = operator_level();
    if(found == 0 || found < level)
      break;                      // 不是运算符，或者太弱：留给外层
    strcpy(op, lx.token.text);
    lex_next(&lx);
    left = binary(op, left, parse_expr(found + 1));
  }
  return left;
}

struct expr *
parse_expression(void)
{
  return parse_expr(0);
}
