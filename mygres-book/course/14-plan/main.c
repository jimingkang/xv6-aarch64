// 第 14 步：计划树。第 12、13 步只会一种执行办法：对每一行算 WHERE，
// 再算各项。GROUP BY、聚合函数、ORDER BY、LIMIT 都不是“对每一行算一个
// 表达式”能做到的，它们要把很多行放在一起处理。
//
// 这一步把一条 SELECT 变成一棵计划树（plan.c 的 make_plan()），每个节点
// 做一件事；表达式仍然编译成指令，挂在用它的节点上。执行就是向最上面的
// 节点一行一行地要（next_row()）。
//
// Java 程序写明了每一步怎样做，所以 mjavac 把语句直接翻译成指令和跳转。
// SQL 只说要什么，中间多出来的这一层就是计划树。
//
//   cc -o plan main.c plan.c codegen.c vm.c ops.c data.c analyze.c catalog.c \
//      parser.c tokens.c tree.c lexer.c
//   ./plan "SELECT age, count(*), max(name) FROM users WHERE age IS NOT NULL GROUP BY age ORDER BY count(*) DESC, age LIMIT 2"
//   ./plan -plan "SELECT name FROM users ORDER BY age LIMIT 3"      只打印计划
//   ./plan -run  "SELECT count(*), sum(amount) FROM orders"         只打印结果
//   ./plan -dump                                    把数据打印成 SQL 语句
#include <stdio.h>
#include <string.h>
#include "lexer.h"
#include "tokens.h"
#include "tree.h"
#include "parser.h"
#include "catalog.h"
#include "analyze.h"
#include "value.h"
#include "code.h"
#include "plan.h"

enum { SHOW, RUN, PLAN };

static int
execute(struct statement *st, int mode)
{
  struct query q;
  struct context c;
  struct value v;
  int r;
  if(st->kind != S_SELECT){
    printf("这一步只会执行 SELECT\n");
    return -1;
  }
  // 编译：建计划树，表达式变成指令。
  if(make_plan(st, &q) < 0)
    return -1;
  if(mode != RUN){
    printf("计划\n");
    print_plan(q.plan, 0);
  }
  if(mode == PLAN)
    return 0;
  if(mode == SHOW){
    print_query_code(st, &q);
    printf("结果\n");
  }
  // 执行：向最上面的节点一行一行地要，每一行算出各项。
  executed = 0;
  while((r = next_row(q.plan, &c)) > 0){
    for(int i = 0; i < q.nitems; i++){
      if(run(&q.items[i], &c, &v) < 0)
        return -1;
      printf("%s", i ? "|" : mode == SHOW ? "  " : "");
      print_value(&v);
    }
    printf("\n");
  }
  if(r < 0)
    return -1;
  if(mode == SHOW)
    printf("执行了 %ld 条指令\n", executed);
  return 0;
}

int
main(int argc, char **argv)
{
  static char text[65536];
  static struct statement st;
  int r, mode = SHOW;
  if(argc > 1 && strcmp(argv[1], "-dump") == 0){
    dump_data();
    return 0;
  }
  if(argc > 1 && argv[1][0] == '-'){
    mode = strcmp(argv[1], "-plan") == 0 ? PLAN : RUN;
    argc--;
    argv++;
  }
  if(argc == 2)
    strncpy(text, argv[1], sizeof(text) - 1);
  else
    text[fread(text, 1, sizeof(text) - 1, stdin)] = 0;
  lex_start(&lx, text);
  lex_next(&lx);
  while((r = parse_statement(&st)) > 0)
    if(analyze(&st) < 0 || execute(&st, mode) < 0)
      return 1;
  return r < 0;
}
