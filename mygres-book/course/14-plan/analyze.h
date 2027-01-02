// 语义分析：检查一条语句有没有意义，并把名字换成编号。
// 返回 0；出错时打印“语义错误”并返回 -1。
int analyze(struct statement *st);
// 生成指令时也要用这两个，所以从 analyze.c 里公开出来。
int same_expr(struct expr *a, struct expr *b);
int is_aggregate(struct expr *e);
