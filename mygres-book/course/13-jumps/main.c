// 第 13 步：跳转和回填。第 12 步的指令一条接一条往下执行，AND 和 OR
// 因此两边都要算。这一步给它们加上跳转，左边已经能决定结果时跳过右边。
// 改动在 codegen.c 和 vm.c 里，说明写在 codegen.c 的开头。
//
// 第 12 步执行出错的语句，现在和在树上求值的结果相同：
//
//   cc -o jumps main.c codegen.c vm.c eval.c ops.c data.c analyze.c catalog.c \
//      parser.c tokens.c tree.c lexer.c
//   ./jumps "SELECT id FROM users WHERE id <> 1 AND 10 / (id - 1) > 2"
//   ./jumps "SELECT name FROM users WHERE age IS NULL OR age > 26 AND ok"
//   ./jumps -run  "SELECT name FROM users WHERE id IN (2, 4, 6)"
//   ./jumps -tree "SELECT name FROM users WHERE id IN (2, 4, 6)"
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
