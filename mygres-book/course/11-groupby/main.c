// 第 11 步：加一个子句，GROUP BY。前十步里每一步只动一层；加一个子句
// 则要从头到尾每一层都动一点：
//
//   tokens.c   group 成为保留字，不然 SELECT 1 group BY 1 里它会被当成别名
//   tree.h     语句多一个 group 列表
//   parser.c   在 WHERE 和 ORDER BY 之间读它
//   tree.c     把它打印出来
//   analyze.c  分组以后，SELECT 和 ORDER BY 里能写什么（主要的改动）
//
// 系统表还是那两张：
//
//   users  (id integer, name text, age integer, ok boolean)
//   orders (id integer, user_id integer, amount integer, note text)
//
//   cc -o groupby main.c analyze.c catalog.c parser.c tokens.c tree.c lexer.c
//   ./groupby "SELECT age, count(*) FROM users GROUP BY age"
//   ./groupby "SELECT name, count(*) FROM users GROUP BY age"
//   ./groupby "SELECT age + 1, max(name) FROM users GROUP BY age + 1 ORDER BY age + 1"
//   ./groupby "SELECT age FROM users GROUP BY age + 1"
//   ./groupby < ../analyze.sql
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
