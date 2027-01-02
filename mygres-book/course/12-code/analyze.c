// 语义分析：名字（第 9 步）、类型（第 10 步）和分组（这一步）。
//
// 名字和类型的部分和第 10 步相同。变的是“聚合函数不能和它外面的列混在
// 一起”这条规则。第 10 步没有 GROUP BY，用了聚合函数，整张表就只剩一行，
// 所以只要记住“见过聚合函数”和“见过聚合函数外面的列”，两样都有就报错。
//
// 有了 GROUP BY，表被分成很多组，每组出一行。一组里的行在分组项上的值
// 相同，在别的列上不一定相同，所以 SELECT 和 ORDER BY 里的表达式只能由
// 三样东西拼成：
//
//   1. 聚合函数：它把一组里的所有行变成一个值；
//   2. 和某个分组项一模一样的表达式：它在一组里只有一个值；
//   3. 常量。
//
// 剩下的列就是错的。“一模一样”比的是两棵树（same_expr），所以
// GROUP BY age + 1 之后可以写 age + 1，不能单写 age。没有 GROUP BY 而用了
// 聚合函数，就是整张表算一组、一个分组项也没有，第 10 步的规则成了它的特例。
//
// 对应 user/mygres/parser/analyze.c 的 same_expr() 和 regroup()。那里在
// 检查的同时把匹配上的表达式换成一个“第几个分组项”的节点，执行时直接从
// 分组的结果里取值；这里只检查，不改树。
#include <stdarg.h>
#include <stdio.h>
#include <string.h>
#include "lexer.h"
#include "tree.h"
#include "catalog.h"
#include "analyze.h"

// 分析一个表达式时要知道的周围的情况。
struct scope {
  struct table_def *table;        // 名字可以指的那张表；0：这里不能用列名
  const char *where;              // 这是语句的哪一部分，报错时用
  int allow_aggregates;           // 这一部分可以用聚合函数吗
  int in_aggregate;               // 现在在聚合函数的参数里
  int aggregates;                 // 见过聚合函数
};

static int
semantic_error(int position, const char *format, ...)
{
  va_list ap;
  va_start(ap, format);
  printf("语义错误：");
  vprintf(format, ap);
  va_end(ap);
  if(position)
    printf("（第 %d 个字符）", position);
  printf("\n");
  return -1;
}

// 认识的函数。参数类型是 TYPE_UNKNOWN 表示什么类型都行；结果类型是
// TYPE_UNKNOWN 表示和参数相同。
static struct {
  const char *name;
  int nargs;
  int argument, result;
  int aggregate;                  // 聚合函数：把很多行变成一个值
} functions[] = {
  { "lower",  1, TYPE_TEXT,    TYPE_TEXT,    0 },
  { "upper",  1, TYPE_TEXT,    TYPE_TEXT,    0 },
  { "length", 1, TYPE_TEXT,    TYPE_INTEGER, 0 },
  { "abs",    1, TYPE_INTEGER, TYPE_INTEGER, 0 },
  { "count",  1, TYPE_UNKNOWN, TYPE_INTEGER, 1 },
  { "sum",    1, TYPE_INTEGER, TYPE_INTEGER, 1 },
  { "min",    1, TYPE_UNKNOWN, TYPE_UNKNOWN, 1 },
  { "max",    1, TYPE_UNKNOWN, TYPE_UNKNOWN, 1 },
};

static int
find_function(const char *name)
{
  for(unsigned i = 0; i < sizeof(functions) / sizeof(functions[0]); i++)
    if(strcmp(functions[i].name, name) == 0)
      return i;
  return -1;
}

// 给类型未知的表达式定一个类型。已经有类型的不动。
//
// 字符串字面量在这里按新的类型重新读一遍：'5' 当整数读是 5，'abc' 当整数
// 读不出来。NULL 什么类型都可以，记下类型就行。
static int
decide(struct expr *e, int type)
{
  if(e->type != TYPE_UNKNOWN)
    return 0;
  if(e->kind == E_STRING && type == TYPE_INTEGER){
    const char *p = e->text;
    if(*p == '-')
      p++;
    if(*p == 0 || strspn(p, "0123456789") != strlen(p))
      return semantic_error(e->position, "整数不能写成 '%s'", e->text);
    e->kind = E_NUMBER;
  } else if(e->kind == E_STRING && type == TYPE_BOOLEAN){
    if(strcmp(e->text, "true") != 0 && strcmp(e->text, "false") != 0)
      return semantic_error(e->position, "boolean 不能写成 '%s'", e->text);
    e->kind = E_BOOL;
  }
  e->type = type;
  return 0;
}

// e 必须是这个类型。
static int
expect_type(struct expr *e, int type, const char *where)
{
  if(decide(e, type) < 0)
    return -1;
  if(e->type != type)
    return semantic_error(e->position, "%s要的是 %s，这里是 %s", where,
                          type_name(type), type_name(e->type));
  return 0;
}

static int
no_operator(struct expr *e)
{
  return semantic_error(e->position, "没有这个运算：%s %s %s",
                        type_name(e->left->type), e->text,
                        type_name(e->right->type));
}

// 两边都分析过了，看运算符对这两个类型有没有定义，结果是什么类型。
static int
resolve_binary(struct expr *e)
{
  struct expr *l = e->left, *r = e->right;
  const char *op = e->text;
  int operand, result;
  if(strcmp(op, "and") == 0 || strcmp(op, "or") == 0)
    operand = result = TYPE_BOOLEAN;
  else if(strchr("+-*/%", op[0]))
    operand = result = TYPE_INTEGER;
  else if(strcmp(op, "||") == 0)
    operand = result = TYPE_TEXT;
  else if(strcmp(op, "like") == 0){
    operand = TYPE_TEXT;
    result = TYPE_BOOLEAN;
  } else {
    // 比较：两边类型相同就行。一边未知，就跟另一边；两边都未知，当作 text。
    if(decide(l, r->type) < 0 || decide(r, l->type) < 0 ||
       decide(l, TYPE_TEXT) < 0 || decide(r, TYPE_TEXT) < 0)
      return -1;
    operand = l->type;
    result = TYPE_BOOLEAN;
  }
  if(decide(l, operand) < 0 || decide(r, operand) < 0)
    return -1;
  if(l->type != operand || r->type != operand)
    return no_operator(e);
  e->type = result;
  return 0;
}

static int resolve(struct scope *sc, struct expr *e);

static int
resolve_function(struct scope *sc, struct expr *e)
{
  struct expr *arg;
  int n = 0, f = find_function(e->text);
  if(f < 0)
    return semantic_error(e->position, "函数 %s 不存在", e->text);
  if(functions[f].aggregate){
    // 聚合函数要等所有行都看完才有结果，所以它能出现的地方有限。
    if(!sc->allow_aggregates)
      return semantic_error(e->position, "%s里不能用聚合函数 %s", sc->where,
                            e->text);
    if(sc->in_aggregate)
      return semantic_error(e->position, "聚合函数里不能再用聚合函数");
    sc->aggregates = 1;
    sc->in_aggregate = 1;
  }
  for(arg = e->left; arg; arg = arg->next){
    // count(*) 里的星号不是表达式，只有 count 可以用。
    if(arg->kind == E_STAR && strcmp(e->text, "count") != 0)
      return semantic_error(e->position, "%s(*) 没有意义", e->text);
    if(arg->kind != E_STAR && resolve(sc, arg) < 0)
      return -1;
    n++;
  }
  if(functions[f].aggregate)
    sc->in_aggregate = 0;
  if(n != functions[f].nargs)
    return semantic_error(e->position, "函数 %s 要 %d 个参数，这里有 %d 个",
                          e->text, functions[f].nargs, n);
  arg = e->left;
  if(arg->kind != E_STAR){
    int want = functions[f].argument;
    if(decide(arg, want ? want : TYPE_TEXT) < 0)
      return -1;
    if(want && arg->type != want)
      return semantic_error(arg->position, "没有这个函数：%s(%s)", e->text,
                            type_name(arg->type));
  }
  e->type = functions[f].result ? functions[f].result : arg->type;
  return 0;
}

// 走遍一棵表达式树，先处理子树，再处理自己：节点的类型由子节点的类型决定。
//
// x IN (1, 2) 在语法分析时被改写成 x = 1 OR x = 2，两个比较用的是同一个 x
// 节点，所以有的节点会走到两次。第二次来时它已经分析过了，再做一遍结果相同。
static int
resolve(struct scope *sc, struct expr *e)
{
  if(e == 0)
    return 0;
  switch(e->kind){
  case E_NAME:
    if(sc->table == 0 || (e->column = find_column(sc->table, e->text)) < 0)
      return semantic_error(e->position, "列 \"%s\" 不存在", e->text);
    e->kind = E_COLUMN;
    // 列的类型写在系统表里。
    e->type = sc->table->columns[e->column].type;
    // 接着往下：和已经是 E_COLUMN 的节点一样处理
  case E_COLUMN:
    return 0;
  case E_NUMBER:
    e->type = TYPE_INTEGER;
    return 0;
  case E_BOOL:
    e->type = TYPE_BOOLEAN;
    return 0;
  case E_STRING:
  case E_NULL:
    return 0;                     // 未知，等旁边的东西来决定
  case E_CALL:
    return resolve_function(sc, e);
  case E_IS_NULL:
    // 什么类型都可以问是不是 NULL。
    if(resolve(sc, e->left) < 0 || decide(e->left, TYPE_TEXT) < 0)
      return -1;
    e->type = TYPE_BOOLEAN;
    return 0;
  case E_UNARY:
    if(resolve(sc, e->left) < 0)
      return -1;
    if(strcmp(e->text, "not") == 0){
      e->type = TYPE_BOOLEAN;
      return expect_type(e->left, TYPE_BOOLEAN, "NOT ");
    }
    e->type = TYPE_INTEGER;
    return expect_type(e->left, TYPE_INTEGER, "负号");
  default:
    if(resolve(sc, e->left) < 0 || resolve(sc, e->right) < 0)
      return -1;
    return resolve_binary(e);
  }
}

// 分析语句的一部分。
static int
resolve_part(struct scope *sc, struct expr *e, const char *where,
             int allow_aggregates)
{
  sc->where = where;
  sc->allow_aggregates = allow_aggregates;
  return resolve(sc, e);
}

// WHERE 是对每一行做的判断：结果得是 boolean，里面不能有聚合函数。
static int
analyze_where(struct scope *sc, struct expr *e)
{
  if(e == 0)
    return 0;
  if(resolve_part(sc, e, "WHERE ", 0) < 0)
    return -1;
  return expect_type(e, TYPE_BOOLEAN, "WHERE ");
}

// 两棵表达式树是不是一模一样。分析之后再比：这时名字已经换成了列的编号，
// '5' 也已经变成了 5。
static int
same_expr(struct expr *a, struct expr *b)
{
  if(a == 0 || b == 0)
    return a == b;
  if(a->kind != b->kind || strcmp(a->text, b->text) != 0)
    return 0;
  if(a->kind == E_COLUMN)
    return a->column == b->column;
  if(a->kind == E_CALL){
    // 参数一个一个地比，个数也要相同。
    for(a = a->left, b = b->left; a && b; a = a->next, b = b->next)
      if(!same_expr(a, b))
        return 0;
    return a == b;
  }
  return same_expr(a->left, b->left) && same_expr(a->right, b->right);
}

static int
is_aggregate(struct expr *e)
{
  return e->kind == E_CALL && functions[find_function(e->text)].aggregate;
}

// 分组以后，e 在每一组里是不是只有一个值。从树根往下找：碰到聚合函数
// 或者和分组项相同的子树就不用再往下；一直走到一个列，就是错的。
static int
check_grouped(struct statement *st, struct expr *e)
{
  if(e == 0 || is_aggregate(e))
    return 0;
  for(struct item *g = st->group; g; g = g->next)
    if(same_expr(e, g->expr))
      return 0;
  if(e->kind == E_COLUMN){
    if(st->group == 0)
      // count(*) 对整张表只有一个值，name 却每行一个，凑不成一行。
      return semantic_error(e->position,
                            "列 \"%s\" 不在聚合函数里，不能和聚合函数一起用",
                            e->text);
    return semantic_error(e->position,
                          "列 \"%s\" 既不在 GROUP BY 里，也不在聚合函数里",
                          e->text);
  }
  if(e->kind == E_CALL){
    for(struct expr *arg = e->left; arg; arg = arg->next)
      if(check_grouped(st, arg) < 0)
        return -1;
    return 0;
  }
  return check_grouped(st, e->left) < 0 ? -1 : check_grouped(st, e->right);
}

static int
analyze_select(struct statement *st, struct scope *sc)
{
  struct item *it;
  // SELECT * 就是把每一列都写一遍。在这里展开，后面就不用再认识星号。
  if(st->star){
    for(int i = 0; i < st->def->ncolumns; i++)
      add_item(&st->items, "", new_expr(E_NAME, st->def->columns[i].name));
    st->star = 0;
  }
  // WHERE 在分组之前就做完了，它挑的是哪些行参加分组，所以里面的列不受
  // 分组的限制，也不能用聚合函数。
  if(analyze_where(sc, st->where) < 0)
    return -1;
  // 分组项是对每一行算的，用它的值决定这一行归哪一组，所以也不能用聚合函数。
  for(it = st->group; it; it = it->next)
    if(resolve_part(sc, it->expr, "GROUP BY ", 0) < 0 ||
       decide(it->expr, TYPE_TEXT) < 0)
      return -1;
  for(it = st->items; it; it = it->next)
    // 到最后还没有人决定类型的字面量，当作 text：SELECT 'abc'。
    if(resolve_part(sc, it->expr, "SELECT ", 1) < 0 ||
       decide(it->expr, TYPE_TEXT) < 0)
      return -1;
  for(it = st->order; it; it = it->next)
    if(resolve_part(sc, it->expr, "ORDER BY ", 1) < 0 ||
       decide(it->expr, TYPE_TEXT) < 0)
      return -1;
  // 写了 GROUP BY 或者用了聚合函数，结果就是每组一行，不再是每行一行。
  if(st->group || sc->aggregates){
    for(it = st->items; it; it = it->next)
      if(check_grouped(st, it->expr) < 0)
        return -1;
    for(it = st->order; it; it = it->next)
      if(check_grouped(st, it->expr) < 0)
        return -1;
  }
  // LIMIT 是一个数，和哪一行都没有关系。
  if(st->limit){
    sc->table = 0;
    if(resolve_part(sc, st->limit, "LIMIT ", 0) < 0)
      return -1;
    return expect_type(st->limit, TYPE_INTEGER, "LIMIT ");
  }
  return 0;
}

// 列表里的名字都得是这张表的列，而且不能重复。
static int
resolve_targets(struct statement *st)
{
  for(struct item *it = st->items; it; it = it->next){
    if((it->column = find_column(st->def, it->name)) < 0)
      return semantic_error(it->position, "表 \"%s\" 没有列 \"%s\"", st->table,
                            it->name);
    for(struct item *before = st->items; before != it; before = before->next)
      if(before->column == it->column)
        return semantic_error(it->position, "列 \"%s\" 写了两次", it->name);
  }
  return 0;
}

// 要存进列里的值，类型得和列相同。
static int
assign(struct statement *st, struct expr *e, int column)
{
  struct column_def *c = &st->def->columns[column];
  if(decide(e, c->type) < 0)
    return -1;
  if(e->type != c->type)
    return semantic_error(e->position, "列 \"%s\" 是 %s，给它的值是 %s", c->name,
                          type_name(c->type), type_name(e->type));
  return 0;
}

static int
analyze_insert(struct statement *st, struct scope *sc)
{
  // 没有写列名，就是按顺序写了所有的列。
  if(st->items == 0)
    for(int i = 0; i < st->def->ncolumns; i++)
      add_item(&st->items, st->def->columns[i].name, 0);
  if(resolve_targets(st) < 0)
    return -1;
  sc->table = 0;                  // VALUES 里没有“当前行”，不能用列名
  for(struct item *row = st->rows; row; row = row->next){
    struct item *target = st->items;
    struct expr *e;
    for(e = row->expr; e && target; e = e->next, target = target->next)
      if(resolve_part(sc, e, "VALUES ", 0) < 0 ||
         assign(st, e, target->column) < 0)
        return -1;
    if(e || target)
      return semantic_error(row->expr->position, "值的个数和列的个数不一样");
  }
  return 0;
}

static int
analyze_update(struct statement *st, struct scope *sc)
{
  if(resolve_targets(st) < 0)
    return -1;
  for(struct item *it = st->items; it; it = it->next)
    if(resolve_part(sc, it->expr, "SET ", 0) < 0 ||
       assign(st, it->expr, it->column) < 0)
      return -1;
  return analyze_where(sc, st->where);
}

int
analyze(struct statement *st)
{
  struct scope sc;
  memset(&sc, 0, sizeof(sc));
  // 先找表：列的编号和类型都是这张表的。
  if(st->table[0] && (st->def = find_table(st->table)) == 0)
    return semantic_error(st->table_position, "表 \"%s\" 不存在", st->table);
  sc.table = st->def;
  switch(st->kind){
  case S_SELECT:
    return analyze_select(st, &sc);
  case S_INSERT:
    return analyze_insert(st, &sc);
  case S_UPDATE:
    return analyze_update(st, &sc);
  default:
    return analyze_where(&sc, st->where);
  }
}
