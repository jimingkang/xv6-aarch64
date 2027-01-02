// 计划树：一条 SELECT 怎样执行。
//
// 表达式说的是“怎样算”，直接翻译成指令就行。SELECT 说的是“要什么”，
// 怎样做要先定下来：先扫描，再分组，再排序，再取前几行。计划树就是定下来
// 的做法，每个节点做一件事，从它下面的节点要行，处理以后交给上面。
//
// 对应 user/mygres/nodes.h 的 struct plan 和 optimizer/planner.c。那里还有
// 连接（Nested Loop）和索引扫描，并且要在几种做法里挑一种；这里只有一张
// 表、没有索引，所以每条语句只有一种做法，没有“优化”可言。

enum { P_RESULT, P_SCAN, P_AGGREGATE, P_SORT, P_LIMIT };

struct group;

struct plan {
  int kind;
  struct plan *child;             // 从它要行；最下面的节点没有
  // 建计划时定下来的
  struct table_def *table;        // P_SCAN：哪张表
  struct code *filter;            // P_SCAN、P_RESULT：WHERE 的指令；没有：0
  int nkeys;                      // P_AGGREGATE：分组项；P_SORT：排序的键
  struct code *keys;
  int *desc;                      // P_SORT：每个键是不是 DESC
  int naggregates;                // P_AGGREGATE：聚合函数
  struct expr **aggregates;       //   树上的那个调用，看名字用
  struct code *arguments;         //   算它的参数的指令；count(*) 没有
  long limit;                     // P_LIMIT
  // 执行时的状态
  int started;                    // 第一次被要行时做准备，之后是 1
  struct value *rows;             // P_SCAN：表的所有行
  int nrows, next;                // P_SCAN、P_SORT：一共几行，下一行是第几行
  struct group *groups;           // P_AGGREGATE：分好的组，和下一个要交出去的
  struct sorted *sorted;          // P_SORT：排好的行
  long returned;                  // P_LIMIT：已经交出去几行
};

// 一条 SELECT 编译出来的全部东西：计划树，加上最后算各项用的指令。
struct query {
  struct plan *plan;
  int nitems;
  struct code *items;
};

int make_plan(struct statement *st, struct query *q);      // 出错：-1
void print_plan(struct plan *p, int depth);
void print_query_code(struct statement *st, struct query *q);
// 向一个节点要下一行。1：c 里是这一行；0：没有了；-1：出错。
int next_row(struct plan *p, struct context *c);
