// 指令。一个表达式编译成一串指令，由一个用栈的小机器来执行（vm.c）。
//
// 每条指令是一个操作码加一个参数。JVM 的指令是一个字节后面跟着长短不一的
// 参数，这里为了好读，每条都是同样大小的一对整数。

enum {
  OP_CONST,                       // 压入第 arg 个常量
  OP_COLUMN,                      // 压入当前行的第 arg 列
  OP_GROUP,                       // 压入当前组的第 arg 个分组项
  OP_AGGREGATE,                   // 压入当前组的第 arg 个聚合函数的结果
  // 弹出两个值，压入一个
  OP_ADD, OP_SUB, OP_MUL, OP_DIV, OP_MOD, OP_CONCAT,
  OP_EQ, OP_NE, OP_LT, OP_LE, OP_GT, OP_GE, OP_LIKE, OP_AND, OP_OR,
  // 弹出一个值，压入一个
  OP_NEG, OP_NOT, OP_ISNULL,
  OP_CALL,                        // 调用第 arg 个函数，参数一个，在栈顶
  // 跳转：只看栈顶，不弹出。栈顶是 false（JFALSE）或 true（JTRUE）就跳到
  // 第 arg 条指令；是别的值，包括 NULL，就接着往下。
  OP_JFALSE, OP_JTRUE,
  OP_RETURN,                      // 栈顶就是结果
};

#define CODE_MAX 256

struct code {
  struct insn {
    int op, arg;
  } insns[CODE_MAX];
  int n;
  int depth;                      // 生成到这里时栈里有几个值
  int max_stack;                  // 栈最深的时候有几个值
};

// ops.c：每个运算对值做什么。按树求值（eval.c）和执行指令（vm.c）用的是
// 同一份，两边的差别只剩下“按什么顺序走”。
int binary_op(const char *text);            // "+" 是 OP_ADD ...
int function_index(const char *name);       // 没有这个函数：-1
const char *function_name(int f);
const char *op_name(int op);
void constant_value(struct expr *e, struct value *out);
int apply_binary(int op, const struct value *a, const struct value *b,
                 struct value *out);        // 执行时出错：-1
int apply_unary(int op, int arg, const struct value *a, struct value *out);
void print_value(const struct value *v);

// codegen.c：把树变成指令。
extern struct value constants[];
int gen_code(struct code *code, struct expr *e);   // 不会生成的：-1
// 分组以后的表达式：和分组项相同的子树、聚合函数，不再生成算它们的指令，
// 而是生成“取第几个”的指令。聚合函数记在 aggregates[] 里。
#define MAX_AGGREGATES 16
extern struct expr *aggregates[];
extern int naggregates;
int gen_grouped_code(struct code *code, struct expr *e, struct statement *st);
int compare_values(const struct value *a, const struct value *b);
void print_code(struct code *code, struct table_def *t);

// vm.c：执行指令。
extern long executed;             // 一共执行了多少条指令
int run(struct code *code, struct context *c, struct value *out);
