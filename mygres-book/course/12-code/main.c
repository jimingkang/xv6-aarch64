// 第 12 步：从树到指令。前十一步把一条语句变成了一棵查过名字、定过类型的
// 树；从这一步起要把结果算出来。
//
// 算一个表达式有两种办法，这里两种都有，结果必须相同：
//
//   eval.c     直接在树上求值，每算一行把树走一遍（mygres 现在的做法）
//   codegen.c  把树走一遍，变成一串指令；vm.c 执行指令（mjavac 的做法，
//              只是 mjavac 生成的指令交给 JVM 执行）
//
// 这一步只会执行最简单的 SELECT：对表里的每一行算 WHERE，是真的就算出
// 各项打印出来。GROUP BY、聚合函数、ORDER BY、LIMIT 要到第 14 步。
// 数据写死在 data.c 里。
//
//   cc -o code main.c codegen.c vm.c eval.c ops.c data.c analyze.c catalog.c \
//      parser.c tokens.c tree.c lexer.c
//   ./code "SELECT name, age + 1 FROM users WHERE age + 1 > 30"
//   ./code -run  "SELECT name FROM users WHERE age > 26"    只打印结果，执行指令
//   ./code -tree "SELECT name FROM users WHERE age > 26"    只打印结果，在树上求值
//   ./code "SELECT id FROM users WHERE id <> 1 AND 10 / (id - 1) > 2"
//   ./code -tree "SELECT id FROM users WHERE id <> 1 AND 10 / (id - 1) > 2"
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

#define MAX_ITEMS 16

enum { SHOW, RUN, TREE };

static int
execute(struct statement *st, int mode)
{
  static struct code where, items[MAX_ITEMS];
  struct item *it;
  int n = 0, nrows = 1;
  struct value *rows = 0, v;
  if(st->kind != S_SELECT || st->group || st->order || st->limit){
    printf("这一步只会执行没有 GROUP BY、ORDER BY、LIMIT 的 SELECT\n");
    return -1;
  }
  // 编译：每个表达式各走一遍树，以后不再走。
  if(mode != TREE){
    if(st->where && gen_code(&where, st->where) < 0)
      return -1;
    for(it = st->items; it; it = it->next)
      if(n == MAX_ITEMS || gen_code(&items[n++], it->expr) < 0)
        return -1;
  }
  if(mode == SHOW){
    if(st->where){
      printf("WHERE ");
      print_expr(st->where);
      printf("\n");
      print_code(&where, st->def);
    }
    for(it = st->items, n = 0; it; it = it->next, n++){
      printf("ITEM ");
      print_expr(it->expr);
      printf("\n");
      print_code(&items[n], st->def);
    }
    printf("结果\n");
  }
  // 执行：没有 FROM 就当作有一行、没有列。
  if(st->def)
    rows = table_rows(st->def, &nrows);
  executed = 0;
  for(int r = 0; r < nrows; r++){
    struct context c = { rows ? rows + r * st->def->ncolumns : 0 };
    if(st->where){
      if((mode == TREE ? evaluate(&c, st->where, &v) : run(&where, &c, &v)) < 0)
        return -1;
      // 是 true 才留下；false 和“不知道”都不要。
      if(v.null || !v.number)
        continue;
    }
    for(it = st->items, n = 0; it; it = it->next, n++){
      if((mode == TREE ? evaluate(&c, it->expr, &v) : run(&items[n], &c, &v)) < 0)
        return -1;
      printf("%s", n ? "|" : mode == SHOW ? "  " : "");
      print_value(&v);
    }
    printf("\n");
  }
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
    mode = strcmp(argv[1], "-tree") == 0 ? TREE : RUN;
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
