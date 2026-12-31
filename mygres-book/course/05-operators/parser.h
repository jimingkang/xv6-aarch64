// 这一步有两种读表达式的办法，layered.c 和 climbing.c，各自实现这个函数。
// 其余部分（main.c）两者共用。
struct expr *parse_expression(void);

// 两种办法都要用：数字、名字、字符串，或者括号里的表达式。
struct expr *parse_primary(void);

// 当前记号是哪一级的二元运算符？不是运算符返回 0。级别从低到高。
enum { P_OR = 1, P_AND, P_NOT, P_COMPARE, P_CONCAT, P_ADD, P_MULTIPLY, P_NEGATE };
int operator_level(void);
