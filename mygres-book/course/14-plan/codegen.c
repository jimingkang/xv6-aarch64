// 把表达式的树变成指令。
//
// 办法和 mjavac 的 gen_expr() 一样，后序遍历：先生成左子树的指令，再生成
// 右子树的，最后写自己的那一条。左子树的指令执行完，栈顶多一个值；右子树
// 的执行完，又多一个；自己这一条把两个弹出来，压回一个结果。所以不管树
// 有多深，一个子表达式执行完，栈上正好多一个值。
//
//   age + 1 > 30        COLUMN 2    栈：age
//                       CONST 0     栈：age 1
//        >              ADD         栈：age+1
//       / \             CONST 1     栈：age+1 30
//      +   30           GT          栈：真假
//     / \               RETURN
//   age  1
//
// 树走这一遍就够了。之后每算一行，执行的是这串指令，不再碰树。
//
// 这一步新加的是 AND 和 OR。第 12 步把它们当成普通的运算：两边都算出来，
// 再合起来。可是 a AND b 里 a 是 false 的时候，b 不用算，有时也不能算：
//
//   id <> 1 AND 10 / (id - 1) > 2
//
// 所以要在 a 的指令后面放一条跳转，a 是 false 就跳过 b：
//
//        a 的指令          栈：a
//        JFALSE L          a 是 false：跳到 L，栈上留着这个 false 当结果
//        b 的指令          栈：a b
//        AND               栈：a AND b
//   L:   ...
//
// 写 JFALSE 的时候 b 的指令还没有生成，不知道 L 是第几条。办法是先空着，
// 记住这条跳转的位置，等 b 和 AND 都写完了再回来填上，这叫回填。mjavac
// 的 branch() 和 gen_method() 末尾的循环做的是同一件事。
//
// Java 的 && 只有真假两种情况，SQL 多一种 NULL。a 是 NULL 的时候不能跳：
// NULL AND false 是 false，NULL AND true 是 NULL，得算了 b 才知道。所以
// JFALSE 只在栈顶确实是 false 时才跳，NULL 接着往下，由 AND 指令按三值
// 逻辑把两个值合起来。
#include <stdio.h>
#include <string.h>
#include "lexer.h"
#include "tree.h"
#include "catalog.h"
#include "analyze.h"
#include "value.h"
#include "code.h"

// 正在生成分组以后的表达式时，这是那条语句；否则是 0。
static struct statement *grouped;
struct expr *aggregates[MAX_AGGREGATES];
int naggregates;

// 常量池：指令里只写常量的编号。同一个常量只存一份，和 class 文件的
// 常量池一样。
#define MAX_CONSTANTS 256
struct value constants[MAX_CONSTANTS];
static int nconstants;

static int
add_constant(struct expr *e)
{
  struct value v;
  constant_value(e, &v);
  for(int i = 0; i < nconstants; i++)
    if(memcmp(&constants[i], &v, sizeof(v)) == 0)
      return i;
  constants[nconstants] = v;
  return nconstants++;
}

// 写一条指令。effect 是它执行以后栈里多了几个值（少了就是负数）。一路
// 加下来，最大的那个数就是执行时栈要留多大：不用真的执行就能算出来。
static void
emit(struct code *code, int op, int arg, int effect)
{
  code->insns[code->n].op = op;
  code->insns[code->n].arg = arg;
  code->n++;
  code->depth += effect;
  if(code->depth > code->max_stack)
    code->max_stack = code->depth;
}

static int
gen_expr(struct code *code, struct expr *e)
{
  int f, op, jump = -1;
  if(code->n >= CODE_MAX - 2){
    printf("表达式太长\n");
    return -1;
  }
  if(grouped){
    // 分组以后，行已经没有了，只剩下每一组的分组项和聚合函数的结果。
    // 和某个分组项相同的子树，不再算它，直接取那个分组项；聚合函数也是
    // 取结果。语义分析保证了除此之外不会再碰到列（第 11 步）。
    int i = 0;
    for(struct item *g = grouped->group; g; g = g->next, i++)
      if(same_expr(e, g->expr)){
        emit(code, OP_GROUP, i, +1);
        return 0;
      }
    if(is_aggregate(e)){
      // 同一个聚合函数写了两次，只算一次。
      for(i = 0; i < naggregates && !same_expr(e, aggregates[i]); i++)
        ;
      if(i == MAX_AGGREGATES){
        printf("聚合函数太多\n");
        return -1;
      }
      if(i == naggregates)
        aggregates[naggregates++] = e;
      emit(code, OP_AGGREGATE, i, +1);
      return 0;
    }
  }
  switch(e->kind){
  case E_COLUMN:
    emit(code, OP_COLUMN, e->column, +1);
    return 0;
  case E_NUMBER: case E_STRING: case E_BOOL: case E_NULL:
    emit(code, OP_CONST, add_constant(e), +1);
    return 0;
  case E_IS_NULL:
    if(gen_expr(code, e->left) < 0)
      return -1;
    emit(code, OP_ISNULL, 0, 0);
    return 0;
  case E_UNARY:
    if(gen_expr(code, e->left) < 0)
      return -1;
    emit(code, strcmp(e->text, "not") == 0 ? OP_NOT : OP_NEG, 0, 0);
    return 0;
  case E_CALL:
    f = function_index(e->text);
    if(gen_expr(code, e->left) < 0)
      return -1;
    emit(code, OP_CALL, f, 0);
    return 0;
  default:
    op = binary_op(e->text);
    if(gen_expr(code, e->left) < 0)
      return -1;
    if(op == OP_AND || op == OP_OR){
      jump = code->n;             // 这条跳转在哪里，回头要来填目标
      emit(code, op == OP_AND ? OP_JFALSE : OP_JTRUE, -1, 0);
    }
    if(gen_expr(code, e->right) < 0)
      return -1;
    emit(code, op, 0, -1);
    // 回填：现在知道要跳到哪里了，就是下一条要写的指令。跳过来的时候
    // 栈上有一个值，顺着走下来的时候也是一个，两条路在这里对得上。
    if(jump >= 0)
      code->insns[jump].arg = code->n;
    return 0;
  }
}

int
gen_code(struct code *code, struct expr *e)
{
  memset(code, 0, sizeof(*code));
  if(gen_expr(code, e) < 0)
    return -1;
  emit(code, OP_RETURN, 0, -1);
  return 0;
}

int
gen_grouped_code(struct code *code, struct expr *e, struct statement *st)
{
  grouped = st;
  int r = gen_code(code, e);
  grouped = 0;
  return r;
}

// 把指令打印出来，像 javap -c 那样。分号后面是给人看的。
void
print_code(struct code *code, struct table_def *t)
{
  for(int i = 0; i < code->n; i++){
    struct insn *in = &code->insns[i];
    printf("  %3d: %s", i, op_name(in->op));
    if(in->op != OP_RETURN && in->op < OP_ADD)
      printf("%*s%-3d ; ", (int)(10 - strlen(op_name(in->op))), "", in->arg);
    else if(in->op == OP_CALL || in->op == OP_JFALSE || in->op == OP_JTRUE)
      printf("%*s%-3d ; ", (int)(10 - strlen(op_name(in->op))), "", in->arg);
    switch(in->op){
    case OP_CONST:
      if(constants[in->arg].null)
        printf("null");
      else if(constants[in->arg].type == TYPE_TEXT)
        printf("'%s'", constants[in->arg].text);
      else
        print_value(&constants[in->arg]);
      break;
    case OP_COLUMN:
      printf("%s", t->columns[in->arg].name);
      break;
    case OP_CALL:
      printf("%s", function_name(in->arg));
      break;
    case OP_GROUP:
      printf("第 %d 个分组项", in->arg);
      break;
    case OP_AGGREGATE:
      printf("第 %d 个聚合函数：", in->arg);
      print_expr(aggregates[in->arg]);
      break;
    case OP_JFALSE:
    case OP_JTRUE:
      printf("栈顶是 %s 就跳到 %d", in->op == OP_JFALSE ? "false" : "true",
             in->arg);
      break;
    }
    printf("\n");
  }
  printf("       栈最深 %d\n", code->max_stack);
}
