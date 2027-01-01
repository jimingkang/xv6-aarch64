// 第 9 步：语义分析的前一半。查系统表，把表名和列名换成编号。
//
// 系统表里写死了两张表（catalog.c）：
//
//   users  (id integer, name text, age integer, ok boolean)
//   orders (id integer, user_id integer, amount integer, note text)
//
// 打印出来的树里，列名后面多了 #编号：
//
//   cc -o names main.c analyze.c catalog.c parser.c tokens.c tree.c lexer.c
//   ./names "UPDATE users SET age = age + 1 WHERE id = 1"
//   ./names "SELECT nme FROM users"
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
