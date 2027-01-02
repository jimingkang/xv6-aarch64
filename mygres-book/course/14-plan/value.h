// 执行时的一个值，和一行数据。
//
// 前十一步只看语句本身，从这一步起要算出结果，所以要有数据。表里的行
// 写死在 data.c 里，和系统表一样没有 CREATE TABLE、INSERT 可用。

struct value {
  int type;                       // TYPE_...；null 时没有意义
  int null;
  long number;                    // integer；boolean 是 0 或 1
  char text[TEXT_MAX];            // text
};

// 算一个表达式时能看到的东西。分组之前是表的一行；分组之后是一组：
// 各个分组项的值，和各个聚合函数的结果。
struct context {
  struct value *columns;          // 当前行的各列；没有 FROM 或者已经分组：0
  struct value *group;            // 当前组的各个分组项
  struct value *aggregates;       // 当前组的各个聚合函数的结果
};

// 一张表的所有行。每行是 ncolumns 个值，一行接一行。
struct value *table_rows(struct table_def *t, int *nrows);
// 把数据打印成 CREATE TABLE 和 INSERT 语句，check.sh 用它喂给 sqlite3 对照。
void dump_data(void);
