#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "lexer.h"
#include "tree.h"
#include "catalog.h"

struct expr *
new_expr(int kind, const char *text)
{
  struct expr *e = calloc(1, sizeof(*e));
  e->kind = kind;
  strcpy(e->text, text);
  return e;
}

// 两边有一边没有读成（是 0），结果也是 0：错误就这样一路传上去。
struct expr *
binary(const char *op, struct expr *left, struct expr *right)
{
  if(left == 0 || right == 0)
    return 0;
  struct expr *e = new_expr(E_BINARY, op);
  e->left = left;
  e->right = right;
  return e;
}

struct expr *
unary(const char *op, struct expr *left)
{
  if(left == 0)
    return 0;
  struct expr *e = new_expr(E_UNARY, op);
  e->left = left;
  return e;
}

// 加在列表的末尾。
struct item *
add_item(struct item **list, const char *name, struct expr *e)
{
  struct item *it = calloc(1, sizeof(*it));
  strcpy(it->name, name);
  it->expr = e;
  while(*list)
    list = &(*list)->next;
  *list = it;
  return it;
}

static void
print_list(struct expr *e)
{
  for(; e; e = e->next){
    print_expr(e);
    if(e->next)
      printf(", ");
  }
}

// 每个运算都加上括号，树的形状一眼就能看出来。
void
print_expr(struct expr *e)
{
  switch(e->kind){
  case E_STRING:
    printf("'%s'", e->text);
    break;
  case E_BINARY:
    printf("(");
    print_expr(e->left);
    printf(" %s ", e->text);
    print_expr(e->right);
    printf(")");
    break;
  case E_UNARY:
    printf("(%s ", e->text);
    print_expr(e->left);
    printf(")");
    break;
  case E_IS_NULL:
    printf("(");
    print_expr(e->left);
    printf(" is null)");
    break;
  case E_COLUMN:
    // 名字后面是列的编号：看得出这个名字已经查过系统表。
    printf("%s#%d", e->text, e->column);
    break;
  case E_CALL:
    printf("%s(", e->text);
    print_list(e->left);
    printf(")");
    break;
  default:
    printf("%s", e->text);
  }
}

void
print_statement(struct statement *st)
{
  struct item *it;
  switch(st->kind){
  case S_SELECT:
    printf("SELECT%s\n", st->star ? " *" : "");
    for(it = st->items; it; it = it->next){
      printf("  ITEM ");
      print_expr(it->expr);
      if(it->name[0])
        printf(" AS %s", it->name);
      // 结果的这一列是什么类型：客户端在收到第一行之前就要知道。
      printf(" : %s\n", type_name(it->expr->type));
    }
    if(st->table[0])
      printf("  FROM %s\n", st->table);
    break;
  case S_INSERT:
    printf("INSERT INTO %s\n", st->table);
    for(it = st->items; it; it = it->next)
      printf("  COLUMN %s#%d\n", it->name, it->column);
    for(it = st->rows; it; it = it->next){
      printf("  VALUES (");
      print_list(it->expr);
      printf(")\n");
    }
    break;
  case S_UPDATE:
    printf("UPDATE %s\n", st->table);
    for(it = st->items; it; it = it->next){
      printf("  SET %s#%d = ", it->name, it->column);
      print_expr(it->expr);
      printf("\n");
    }
    break;
  case S_DELETE:
    printf("DELETE FROM %s\n", st->table);
    break;
  }
  if(st->where){
    printf("  WHERE ");
    print_expr(st->where);
    printf("\n");
  }
  for(it = st->group; it; it = it->next){
    printf("  GROUP BY ");
    print_expr(it->expr);
    printf("\n");
  }
  for(it = st->order; it; it = it->next){
    printf("  ORDER BY ");
    print_expr(it->expr);
    printf("%s\n", it->desc ? " DESC" : "");
  }
  if(st->limit){
    printf("  LIMIT ");
    print_expr(st->limit);
    printf("\n");
  }
}
