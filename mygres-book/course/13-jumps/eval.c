// 直接在树上求值：先算子树，再算自己。
//
// mygres 就是这样执行表达式的（user/mygres/executor/expr.c 的 evaluate()）。
// 它不需要任何准备，树就是程序。代价是每算一行都要把树重新走一遍：每个
// 节点一次函数调用，一次 switch。
#include <stdio.h>
#include <string.h>
#include "lexer.h"
#include "tree.h"
#include "catalog.h"
#include "value.h"
#include "code.h"

int
evaluate(struct context *c, struct expr *e, struct value *out)
{
  struct value a, b;
  int op, f;
  switch(e->kind){
  case E_COLUMN:
    *out = c->columns[e->column];
    return 0;
  case E_NUMBER: case E_STRING: case E_BOOL: case E_NULL:
    constant_value(e, out);
    return 0;
  case E_IS_NULL:
    return evaluate(c, e->left, &a) < 0 ? -1 : apply_unary(OP_ISNULL, 0, &a, out);
  case E_UNARY:
    op = strcmp(e->text, "not") == 0 ? OP_NOT : OP_NEG;
    return evaluate(c, e->left, &a) < 0 ? -1 : apply_unary(op, 0, &a, out);
  case E_CALL:
    if((f = function_index(e->text)) < 0){
      printf("这一步还不会算聚合函数 %s\n", e->text);
      return -1;
    }
    return evaluate(c, e->left, &a) < 0 ? -1 : apply_unary(OP_CALL, f, &a, out);
  default:
    op = binary_op(e->text);
    if(evaluate(c, e->left, &a) < 0)
      return -1;
    // 左边已经能决定结果，右边就不算了。
    if(!a.null && ((op == OP_AND && !a.number) || (op == OP_OR && a.number))){
      *out = a;
      return 0;
    }
    if(evaluate(c, e->right, &b) < 0)
      return -1;
    return apply_binary(op, &a, &b, out);
  }
}
