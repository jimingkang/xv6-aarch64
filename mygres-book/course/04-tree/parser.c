// 第 4 步：不只回答“对不对”，还把读到的东西记下来，成为一棵语法树。
//
// 第 3 步的每个函数返回“成功或失败”。现在读表达式的函数返回它读到的那棵
// 子树，失败时返回 0；读语句的函数把各部分填进 struct statement。
// 文法没有变：
//
//   stmt   -> UPDATE name SET set { , set } [ WHERE expr = expr ]
//   set    -> name = expr
//   expr   -> term { (+|-) term }
//   term   -> factor { (*|/) factor }
//   factor -> 数字 | 名字 | 字符串 | ( expr )
//
// 循环里的 left = binary(op, left, right) 值得多看一眼：每读到一个运算符，
// 就把已经读到的整棵树作为新节点的“左”边。所以 1 - 2 - 3 是 ((1 - 2) - 3)，
// 从左往右结合。消除左递归时丢掉的结合方向，在这里补了回来。
//
//   cc -o tree parser.c tokens.c tree.c lexer.c
//   ./tree "UPDATE users SET age = age + 1 * 2 - 3 WHERE id = 1"
#include <stdio.h>
#include <string.h>
#include "lexer.h"
#include "tokens.h"
#include "tree.h"

static struct expr *parse_expr(void);

// factor -> 数字 | 名字 | 字符串 | ( expr )
static struct expr *
parse_factor(void)
{
  static int kinds[] = { [T_NUMBER] = E_NUMBER, [T_NAME] = E_NAME,
                         [T_STRING] = E_STRING };
  struct token t = lx.token;
  if(t.kind == T_NUMBER || t.kind == T_NAME || t.kind == T_STRING){
    lex_next(&lx);
    return new_expr(kinds[t.kind], t.text);
  }
  if(accept_symbol('(')){
    struct expr *e = parse_expr();
    return e && expect_symbol(')') == 0 ? e : 0;
  }
  syntax_error();
  return 0;
}

// term -> factor { (*|/) factor }
static struct expr *
parse_term(void)
{
  struct expr *left = parse_factor();
  while(left && (is_symbol('*') || is_symbol('/'))){
    char op[TEXT_MAX];
    strcpy(op, lx.token.text);
    lex_next(&lx);
    left = binary(op, left, parse_factor());
  }
  return left;
}

// expr -> term { (+|-) term }
static struct expr *
parse_expr(void)
{
  struct expr *left = parse_term();
  while(left && (is_symbol('+') || is_symbol('-'))){
    char op[TEXT_MAX];
    strcpy(op, lx.token.text);
    lex_next(&lx);
    left = binary(op, left, parse_term());
  }
  return left;
}

// stmt -> UPDATE name SET set { , set } [ WHERE expr = expr ]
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
       (t->expr = parse_expr()) == 0)
      return -1;
  } while(accept_symbol(','));
  if(accept_word("where")){
    struct expr *left = parse_expr();
    if(left == 0 || expect_symbol('=') < 0 ||
       (st->where = binary("=", left, parse_expr())) == 0)
      return -1;
  }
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
