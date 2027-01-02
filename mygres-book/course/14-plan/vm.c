// 执行指令的小机器：一个栈，一个指向当前指令的 pc。
//
// 和 evaluate() 比，这里没有递归。一个循环，每条指令一次 switch；栈的
// 大小在生成指令时就算好了（max_stack），所以用一个定长的数组。
//
// 有了跳转，pc 不再只是加一：JFALSE、JTRUE 可以把它改成别的数。
#include <stdio.h>
#include <string.h>
#include "lexer.h"
#include "tree.h"
#include "catalog.h"
#include "value.h"
#include "code.h"

long executed;

int
run(struct code *code, struct context *c, struct value *out)
{
  struct value stack[code->max_stack + 1];
  int sp = 0;                     // 栈里有几个值；栈顶是 stack[sp - 1]
  for(int pc = 0; ; pc++){
    struct insn *in = &code->insns[pc];
    executed++;
    switch(in->op){
    case OP_CONST:
      stack[sp++] = constants[in->arg];
      break;
    case OP_COLUMN:
      stack[sp++] = c->columns[in->arg];
      break;
    case OP_GROUP:
      stack[sp++] = c->group[in->arg];
      break;
    case OP_AGGREGATE:
      stack[sp++] = c->aggregates[in->arg];
      break;
    case OP_NEG: case OP_NOT: case OP_ISNULL: case OP_CALL:
      if(apply_unary(in->op, in->arg, &stack[sp - 1], &stack[sp - 1]) < 0)
        return -1;
      break;
    case OP_JFALSE:
    case OP_JTRUE:
      // 只看不弹：跳过去以后，这个值就是整个 AND 或 OR 的结果。
      if(!stack[sp - 1].null && stack[sp - 1].number == (in->op == OP_JTRUE))
        pc = in->arg - 1;         // 循环末尾还要加一
      break;
    case OP_RETURN:
      *out = stack[sp - 1];
      return 0;
    default:
      // 两个操作数：先压进去的是左边的，在下面。
      if(apply_binary(in->op, &stack[sp - 2], &stack[sp - 1], &stack[sp - 2]) < 0)
        return -1;
      sp--;
      break;
    }
  }
}
