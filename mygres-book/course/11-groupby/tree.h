// 语法树：四种语句，和它们用到的表达式。
//
// 标着“语义分析填”的地方，语法分析留着空，查过系统表才知道。

enum { E_NAME, E_NUMBER, E_STRING, E_BINARY, E_UNARY,
       E_NULL, E_BOOL, E_IS_NULL, E_CALL, E_STAR,
       E_COLUMN };                // 语义分析把 E_NAME 换成它

struct expr {
  int kind;
  char text[TEXT_MAX];            // 名字、数字、字符串、运算符或函数名
  struct expr *left, *right;      // E_CALL：left 是第一个参数
  struct expr *next;              // 列表里的下一个：函数的参数、VALUES 的一行
  int position;                   // 在文本中的位置，报错时用；0：不知道
  int column;                     // E_COLUMN：表的第几列，从 0 数起。语义分析填
  int type;                       // TYPE_...，见 catalog.h。语义分析填
};

// 列表里的一项，各种语句都用它。
struct item {
  char name[TEXT_MAX];            // SELECT：别名；UPDATE、INSERT：列名
  struct expr *expr;              // INSERT 的一行：第一个值，其余顺着 next
  int desc;                       // ORDER BY ... DESC
  int position;                   // 名字在文本中的位置
  int column;                     // UPDATE、INSERT：第几列。语义分析填
  struct item *next;
};

enum { S_SELECT, S_INSERT, S_UPDATE, S_DELETE };

struct statement {
  int kind;
  char table[TEXT_MAX];           // 没有 FROM 的 SELECT 是空的
  int table_position;
  struct table_def *def;          // 这张表在系统表里的定义。语义分析填
  int star;                       // SELECT *
  struct item *items;             // SELECT 的各项、SET 的各项、INSERT 的列名
  struct item *rows;              // INSERT：VALUES 的每一行
  struct expr *where;
  struct item *group;             // GROUP BY 的各项
  struct item *order;
  struct expr *limit;
};

struct expr *new_expr(int kind, const char *text);
struct expr *binary(const char *op, struct expr *left, struct expr *right);
struct expr *unary(const char *op, struct expr *left);
struct item *add_item(struct item **list, const char *name, struct expr *e);
void print_expr(struct expr *e);
void print_statement(struct statement *st);
