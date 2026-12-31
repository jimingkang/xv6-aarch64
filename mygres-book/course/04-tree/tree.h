// 语法树：语法分析的结果。

enum { E_NAME, E_NUMBER, E_STRING, E_BINARY };

struct expr {
  int kind;
  char text[TEXT_MAX];            // 名字、数字或字符串；E_BINARY：运算符
  struct expr *left, *right;      // E_BINARY 的两边
};

#define MAX_TARGETS 16

struct target {                   // SET 里的一项：列 = 表达式
  char name[TEXT_MAX];
  struct expr *expr;
};

struct statement {
  char table[TEXT_MAX];
  struct target targets[MAX_TARGETS];
  int ntargets;
  struct expr *where;             // 没有 WHERE 时是 0
};

struct expr *new_expr(int kind, const char *text);
struct expr *binary(const char *op, struct expr *left, struct expr *right);
void print_expr(struct expr *e);
void print_statement(struct statement *st);
