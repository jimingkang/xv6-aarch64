#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "lexer.h"
#include "tree.h"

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
  default:
    printf("%s", e->text);
  }
}

void
print_statement(struct statement *st)
{
  printf("UPDATE %s\n", st->table);
  for(int i = 0; i < st->ntargets; i++){
    printf("  SET %s = ", st->targets[i].name);
    print_expr(st->targets[i].expr);
    printf("\n");
  }
  if(st->where){
    printf("  WHERE ");
    print_expr(st->where);
    printf("\n");
  }
}
