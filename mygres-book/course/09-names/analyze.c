// 语义分析，第一部分：名字。
//
// 语法分析只看记号的排列，SELECT nme FROM usrs 在它看来毫无问题。有没有
// usrs 这张表、表里有没有 nme 这一列，要查系统表才知道。这个文件做三件事：
//
//   1. 找到表，记在 st->def 里；
//   2. 把表达式里的每个名字换成列的编号（E_NAME 变成 E_COLUMN）；
//   3. 检查和个数有关的事：函数的参数个数，INSERT 的值和列一样多，
//      同一列不能写两次。
//
// 名字换成编号，是为了执行的时候不用再比较字符串：执行器对每一行都要取列，
// 用编号只是数组下标，用名字就得每次去查。
//
// 对应 user/mygres/parser/analyze.c 的 resolve_column()、resolve_name()、
// resolve()、analyze_insert()、analyze_update()。
#include <stdarg.h>
#include <stdio.h>
#include <string.h>
#include "lexer.h"
#include "tree.h"
#include "catalog.h"
#include "analyze.h"

static int
semantic_error(int position, const char *format, ...)
{
  va_list ap;
  va_start(ap, format);
  printf("语义错误：");
  vprintf(format, ap);
  va_end(ap);
  if(position)
    printf("（第 %d 个字符）", position);
  printf("\n");
  return -1;
}

// 认识的函数，和它们要几个参数。
static struct { const char *name; int nargs; } functions[] = {
  { "lower", 1 }, { "upper", 1 }, { "length", 1 }, { "abs", 1 },
  { "count", 1 }, { "sum", 1 }, { "min", 1 }, { "max", 1 },
};

static int
find_function(const char *name)
{
  for(unsigned i = 0; i < sizeof(functions) / sizeof(functions[0]); i++)
    if(strcmp(functions[i].name, name) == 0)
      return i;
  return -1;
}

// 走遍一棵表达式树，先处理子树，再处理自己。
//
// x IN (1, 2) 在语法分析时被改写成 x = 1 OR x = 2，两个比较用的是同一个 x
// 节点，所以有的节点会走到两次。第二次来时它已经是 E_COLUMN，什么也不用做。
//
// t 是表达式里的名字可以指的那张表；0 表示这里没有“当前行”，不能用列名：
// 没有 FROM 的 SELECT，和 INSERT 的 VALUES。
static int
resolve(struct table_def *t, struct expr *e)
{
  struct expr *arg;
  int n = 0, f;
  if(e == 0)
    return 0;
  switch(e->kind){
  case E_NAME:
    if(t == 0 || (e->column = find_column(t, e->text)) < 0)
      return semantic_error(e->position, "列 \"%s\" 不存在", e->text);
    e->kind = E_COLUMN;
    return 0;
  case E_CALL:
    if((f = find_function(e->text)) < 0)
      return semantic_error(e->position, "函数 %s 不存在", e->text);
    for(arg = e->left; arg; arg = arg->next){
      // count(*) 里的星号不是表达式，只有 count 可以用。
      if(arg->kind == E_STAR && strcmp(e->text, "count") != 0)
        return semantic_error(e->position, "%s(*) 没有意义", e->text);
      if(arg->kind != E_STAR && resolve(t, arg) < 0)
        return -1;
      n++;
    }
    if(n != functions[f].nargs)
      return semantic_error(e->position, "函数 %s 要 %d 个参数，这里有 %d 个",
                            e->text, functions[f].nargs, n);
    return 0;
  default:
    return resolve(t, e->left) < 0 || resolve(t, e->right) < 0 ? -1 : 0;
  }
}

static int
analyze_select(struct statement *st)
{
  struct item *it;
  // SELECT * 就是把每一列都写一遍。在这里展开，后面就不用再认识星号。
  if(st->star){
    for(int i = 0; i < st->def->ncolumns; i++){
      struct expr *e = new_expr(E_COLUMN, st->def->columns[i].name);
      e->column = i;
      add_item(&st->items, "", e);
    }
    st->star = 0;
  }
  for(it = st->items; it; it = it->next)
    if(resolve(st->def, it->expr) < 0)
      return -1;
  if(resolve(st->def, st->where) < 0)
    return -1;
  for(it = st->order; it; it = it->next)
    if(resolve(st->def, it->expr) < 0)
      return -1;
  return resolve(st->def, st->limit);
}

// 列表里的名字都得是这张表的列，而且不能重复。
static int
resolve_targets(struct statement *st)
{
  for(struct item *it = st->items; it; it = it->next){
    if((it->column = find_column(st->def, it->name)) < 0)
      return semantic_error(it->position, "表 \"%s\" 没有列 \"%s\"", st->table,
                            it->name);
    for(struct item *before = st->items; before != it; before = before->next)
      if(before->column == it->column)
        return semantic_error(it->position, "列 \"%s\" 写了两次", it->name);
  }
  return 0;
}

static int
analyze_insert(struct statement *st)
{
  int ncolumns = 0;
  // 没有写列名，就是按顺序写了所有的列。
  if(st->items == 0)
    for(int i = 0; i < st->def->ncolumns; i++)
      add_item(&st->items, st->def->columns[i].name, 0);
  if(resolve_targets(st) < 0)
    return -1;
  for(struct item *it = st->items; it; it = it->next)
    ncolumns++;
  for(struct item *row = st->rows; row; row = row->next){
    int n = 0;
    for(struct expr *e = row->expr; e; e = e->next){
      if(resolve(0, e) < 0)
        return -1;
      n++;
    }
    if(n != ncolumns)
      return semantic_error(row->expr->position, "有 %d 列，却给了 %d 个值",
                            ncolumns, n);
  }
  return 0;
}

static int
analyze_update(struct statement *st)
{
  if(resolve_targets(st) < 0)
    return -1;
  for(struct item *it = st->items; it; it = it->next)
    if(resolve(st->def, it->expr) < 0)
      return -1;
  return resolve(st->def, st->where);
}

int
analyze(struct statement *st)
{
  // 先找表：列的编号是相对于这张表的。
  if(st->table[0] && (st->def = find_table(st->table)) == 0)
    return semantic_error(st->table_position, "表 \"%s\" 不存在", st->table);
  switch(st->kind){
  case S_SELECT:
    return analyze_select(st);
  case S_INSERT:
    return analyze_insert(st);
  case S_UPDATE:
    return analyze_update(st);
  default:
    return resolve(st->def, st->where);
  }
}
