// 每个运算对值做什么。
//
// SQL 的值多一种情况：NULL，意思是“不知道”。几乎所有的运算碰到 NULL，
// 结果都是 NULL。例外是 AND 和 OR：false AND 不知道，不管那个不知道的
// 是什么，结果都是 false。
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <ctype.h>
#include "lexer.h"
#include "tree.h"
#include "catalog.h"
#include "value.h"
#include "code.h"

static struct {
  const char *text;
  int op;
  const char *name;
} operators[] = {
  { "+", OP_ADD, "ADD" }, { "-", OP_SUB, "SUB" }, { "*", OP_MUL, "MUL" },
  { "/", OP_DIV, "DIV" }, { "%", OP_MOD, "MOD" }, { "||", OP_CONCAT, "CONCAT" },
  { "=", OP_EQ, "EQ" }, { "<>", OP_NE, "NE" }, { "!=", OP_NE, "NE" },
  { "<", OP_LT, "LT" }, { "<=", OP_LE, "LE" }, { ">", OP_GT, "GT" },
  { ">=", OP_GE, "GE" }, { "like", OP_LIKE, "LIKE" }, { "and", OP_AND, "AND" },
  { "or", OP_OR, "OR" },
  { "", OP_CONST, "CONST" }, { "", OP_COLUMN, "COLUMN" }, { "", OP_NEG, "NEG" },
  { "", OP_NOT, "NOT" }, { "", OP_ISNULL, "ISNULL" }, { "", OP_CALL, "CALL" },
  { "", OP_RETURN, "RETURN" }, { "", OP_JFALSE, "JFALSE" },
  { "", OP_JTRUE, "JTRUE" }, { "", OP_GROUP, "GROUP" },
  { "", OP_AGGREGATE, "AGGREGATE" },
};
#define NOPERATORS (sizeof(operators) / sizeof(operators[0]))

static const char *functions[] = { "lower", "upper", "length", "abs" };

int
binary_op(const char *text)
{
  for(unsigned i = 0; i < NOPERATORS; i++)
    if(strcmp(operators[i].text, text) == 0)
      return operators[i].op;
  return -1;
}

const char *
op_name(int op)
{
  for(unsigned i = 0; i < NOPERATORS; i++)
    if(operators[i].op == op)
      return operators[i].name;
  return "?";
}

int
function_index(const char *name)
{
  for(unsigned i = 0; i < sizeof(functions) / sizeof(functions[0]); i++)
    if(strcmp(functions[i], name) == 0)
      return i;
  return -1;
}

const char *
function_name(int f)
{
  return functions[f];
}

// 树上的一个常量是什么值。语义分析已经定好了它的类型。
void
constant_value(struct expr *e, struct value *out)
{
  memset(out, 0, sizeof(*out));
  out->type = e->type;
  if(e->kind == E_NULL)
    out->null = 1;
  else if(e->kind == E_NUMBER)
    out->number = atol(e->text);
  else if(e->kind == E_BOOL)
    out->number = strcmp(e->text, "true") == 0;
  else
    strcpy(out->text, e->text);
}

static int
runtime_error(const char *message)
{
  printf("执行错误：%s\n", message);
  return -1;
}

// LIKE：% 代表任意多个字符，_ 代表一个字符。
static int
like(const char *s, const char *pattern)
{
  if(*pattern == 0)
    return *s == 0;
  if(*pattern == '%')
    return like(s, pattern + 1) || (*s && like(s + 1, pattern));
  return *s && (*pattern == '_' || *pattern == *s) && like(s + 1, pattern + 1);
}

static void
set_boolean(struct value *out, int truth)
{
  memset(out, 0, sizeof(*out));
  out->type = TYPE_BOOLEAN;
  out->number = truth;
}

// 两个不是 NULL 的同类型的值谁大：负数、0、正数。
int
compare_values(const struct value *a, const struct value *b)
{
  return a->type == TYPE_TEXT ? strcmp(a->text, b->text) :
         a->number < b->number ? -1 : a->number > b->number;
}

int
apply_binary(int op, const struct value *a, const struct value *b,
             struct value *out)
{
  struct value r;
  memset(&r, 0, sizeof(r));
  if(op == OP_AND || op == OP_OR){
    // 三值逻辑。AND：有一边是 false 就是 false；否则有一边不知道就是
    // 不知道；两边都是 true 才是 true。OR 反过来。
    int decides = op == OP_OR;    // 能单独决定结果的那个值
    r.type = TYPE_BOOLEAN;
    if((!a->null && a->number == decides) || (!b->null && b->number == decides))
      r.number = decides;
    else if(a->null || b->null)
      r.null = 1;
    else
      r.number = !decides;
    *out = r;
    return 0;
  }
  r.type = op == OP_CONCAT ? TYPE_TEXT : op >= OP_EQ ? TYPE_BOOLEAN : TYPE_INTEGER;
  if(a->null || b->null){
    r.null = 1;
    *out = r;
    return 0;
  }
  int order = compare_values(a, b);
  switch(op){
  case OP_ADD: r.number = a->number + b->number; break;
  case OP_SUB: r.number = a->number - b->number; break;
  case OP_MUL: r.number = a->number * b->number; break;
  case OP_DIV:
  case OP_MOD:
    // 这是要读了数据才知道的错误，语义分析发现不了。
    if(b->number == 0)
      return runtime_error("除以零");
    r.number = op == OP_DIV ? a->number / b->number : a->number % b->number;
    break;
  case OP_CONCAT:
    snprintf(r.text, sizeof(r.text), "%s%s", a->text, b->text);
    break;
  case OP_EQ: r.number = order == 0; break;
  case OP_NE: r.number = order != 0; break;
  case OP_LT: r.number = order < 0; break;
  case OP_LE: r.number = order <= 0; break;
  case OP_GT: r.number = order > 0; break;
  case OP_GE: r.number = order >= 0; break;
  case OP_LIKE: r.number = like(a->text, b->text); break;
  }
  *out = r;
  return 0;
}

// arg 只有 OP_CALL 用：第几个函数。
int
apply_unary(int op, int arg, const struct value *a, struct value *out)
{
  struct value r;
  if(op == OP_ISNULL){            // 唯一一个碰到 NULL 不得 NULL 的
    set_boolean(out, a->null);
    return 0;
  }
  r = *a;
  if(op == OP_CALL && arg == 2)
    r.type = TYPE_INTEGER;        // length(text) 是 integer
  if(!a->null)
    switch(op){
    case OP_NEG: r.number = -a->number; break;
    case OP_NOT: r.number = !a->number; break;
    case OP_CALL:
      if(arg == 0 || arg == 1)
        for(char *p = r.text; *p; p++)
          *p = arg == 0 ? tolower(*p) : toupper(*p);
      else if(arg == 2){
        r.number = strlen(a->text);
        r.text[0] = 0;
      } else
        r.number = labs(a->number);
      break;
    }
  *out = r;
  return 0;
}

// NULL 打印成空的，和 sqlite3 一样，方便对照。
void
print_value(const struct value *v)
{
  if(v->null)
    return;
  if(v->type == TYPE_INTEGER)
    printf("%ld", v->number);
  else if(v->type == TYPE_BOOLEAN)
    printf("%s", v->number ? "true" : "false");
  else
    printf("%s", v->text);
}
