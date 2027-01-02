// 系统表：数据库里有哪些表，每张表有哪些列，列是什么类型。
//
// 真正的数据库把这些存在磁盘上（mygres 是 pg_class 和 pg_attribute 两个
// 文件），CREATE TABLE 往里面写。这里没有 CREATE TABLE，表是写死的。

enum { TYPE_UNKNOWN, TYPE_INTEGER, TYPE_TEXT, TYPE_BOOLEAN };

#define MAX_COLUMNS 8

struct column_def {
  const char *name;
  int type;
};

struct table_def {
  const char *name;
  int ncolumns;
  struct column_def columns[MAX_COLUMNS];
};

struct table_def *find_table(const char *name);        // 没有：0
int find_column(struct table_def *t, const char *name); // 第几列；没有：-1
const char *type_name(int type);
