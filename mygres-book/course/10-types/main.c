// 第 10 步：语义分析的后一半。给每个表达式定类型，检查它能不能出现在
// 它所在的位置。改动都在 analyze.c 里，其余文件和第 9 步几乎一样。
//
// 系统表里写死了两张表（catalog.c）：
//
//   users  (id integer, name text, age integer, ok boolean)
//   orders (id integer, user_id integer, amount integer, note text)
//
// SELECT 的每一项后面多了它的类型；'5' 这样的字面量按旁边的东西定了类型：
//
//   cc -o types main.c analyze.c catalog.c parser.c tokens.c tree.c lexer.c
//   ./types "SELECT name, age + 1 next FROM users WHERE id = '5'"
//   ./types "SELECT name FROM users WHERE age = 'abc'"
//   ./types "SELECT name, count(*) FROM users"
//   ./types < ../analyze.sql
#include <stdio.h>
#include <string.h>
#include "lexer.h"
#include "tokens.h"
#include "tree.h"
#include "parser.h"
#include "analyze.h"

int
main(int argc, char **argv)
{
  static char text[65536];
  static struct statement st;
  int r;
  if(argc == 2)
    strncpy(text, argv[1], sizeof(text) - 1);
  else
    text[fread(text, 1, sizeof(text) - 1, stdin)] = 0;
  lex_start(&lx, text);
  lex_next(&lx);
  while((r = parse_statement(&st)) > 0){
    // 一条语句的语法全对了，才开始看它的意思。
    if(analyze(&st) < 0)
      return 1;
    print_statement(&st);
  }
  return r < 0;
}
