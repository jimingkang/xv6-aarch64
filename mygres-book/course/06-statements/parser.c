// 第 6 步：四种语句，和 SQL 特有的几种表达式。手写的分析器到这里就完整了。
//
//   stmts  -> { ; } [ stmt { ; { ; } stmt } ] { ; }
//   stmt   -> select | insert | update | delete
//   select -> SELECT ( * | item { , item } ) [ FROM name ] [ WHERE expr ]
//             [ ORDER BY expr [ ASC | DESC ] { , ... } ] [ LIMIT expr ]
//   item   -> expr [ [ AS ] name ]
//   insert -> INSERT INTO name [ ( name { , name } ) ]
//             VALUES ( expr { , expr } ) { , ( expr { , expr } ) }
//   update -> UPDATE name SET name = expr { , name = expr } [ WHERE expr ]
//   delete -> DELETE FROM name [ WHERE expr ]
//
// 表达式在第 5 步的优先级爬升上加了四样东西：
//
//   x IS [NOT] NULL                  后缀，比比较弱一级
//   x [NOT] IN (a, b)                改写成 x = a OR x = b
//   x [NOT] BETWEEN a AND b          改写成 x >= a AND x <= b
//   x [NOT] LIKE p，f(a, b)，count(*)，NULL，TRUE，FALSE
//
// 这个文件是 user/mygres/parser/gram.c 的缩小版，函数名和它一一对应。
//
//   cc -o sql parser.c tokens.c tree.c lexer.c
//   ./sql "SELECT name, age + 1 next FROM users WHERE id IN (1, 2) ORDER BY age DESC"
//   ./sql < ../tests.sql
#include <stdio.h>
#include <string.h>
#include "lexer.h"
#include "tokens.h"
#include "tree.h"

// 一万个左括号会递归一万层。由输入决定深度的递归必须有上限。
#define MAX_DEPTH 40

// 认得但不支持的写法要明说，否则用户只会得到一句含糊的语法错误。
static int
unsupported(const char *what)
{
  if(!lx.failed)
    printf("错误：不支持 %s\n", what);
  lx.failed = 1;
  return -1;
}

// 优先级，从低到高。
enum { P_OR = 1, P_AND, P_NOT, P_IS, P_COMPARE, P_LIKE, P_CONCAT, P_ADD,
       P_MULTIPLY, P_NEGATE };

static int
operator_level(void)
{
  if(is_word("or"))
    return P_OR;
  if(is_word("and"))
    return P_AND;
  if(is_word("like"))
    return P_LIKE;
  if(lx.token.kind != T_SYMBOL)
    return 0;
  switch(lx.token.symbol){
  case '=': case '<': case '>': case T_NE: case T_LE: case T_GE:
    return P_COMPARE;
  case T_CONCAT:
    return P_CONCAT;
  case '+': case '-':
    return P_ADD;
  case '*': case '/': case '%':
    return P_MULTIPLY;
  }
  return 0;
}

static struct expr *parse_expr(int level, int nesting);

// name ( [ expr { , expr } ] )，或者 count(*)
static struct expr *
parse_call(const char *name, int nesting)
{
  struct expr *call = new_expr(E_CALL, name), **last = &call->left;
  lex_next(&lx);                  // 左括号
  if(accept_symbol('*')){
    call->left = new_expr(E_STAR, "*");
    return expect_symbol(')') == 0 ? call : 0;
  }
  if(accept_symbol(')'))
    return call;
  do {
    if((*last = parse_expr(0, nesting + 1)) == 0)
      return 0;
    last = &(*last)->next;
  } while(accept_symbol(','));
  return expect_symbol(')') == 0 ? call : 0;
}

static struct expr *
parse_primary(int nesting)
{
  struct token t = lx.token;
  if(t.kind == T_NUMBER || t.kind == T_STRING){
    lex_next(&lx);
    return new_expr(t.kind == T_NUMBER ? E_NUMBER : E_STRING, t.text);
  }
  if(accept_symbol('(')){
    // 两种写法都以左括号开头，先把它读掉，再看下一个记号：提取左因子。
    if(is_word("select")){
      unsupported("子查询");
      return 0;
    }
    struct expr *e = parse_expr(0, nesting + 1);
    return e && expect_symbol(')') == 0 ? e : 0;
  }
  if(accept_word("null"))
    return new_expr(E_NULL, "null");
  if(accept_word("true") || accept_word("false"))
    return new_expr(E_BOOL, t.text);
  if(is_name()){
    lex_next(&lx);
    if(is_symbol('('))
      return parse_call(t.text, nesting);
    return new_expr(E_NAME, t.text);
  }
  syntax_error();
  return 0;
}

// x [NOT] IN (a, b)、x [NOT] BETWEEN a AND b、x NOT LIKE p。在这里就改写成
// 普通的比较，后面的各个阶段都不需要认识它们。
static struct expr *
parse_membership(struct expr *left, int nesting)
{
  int negate = accept_word("not");
  struct expr *e = 0;
  if(accept_word("in")){
    if(expect_symbol('(') < 0)
      return 0;
    do {
      struct expr *item = binary("=", left, parse_expr(0, nesting + 1));
      if(item == 0)
        return 0;
      e = e ? binary("or", e, item) : item;
    } while(accept_symbol(','));
    if(expect_symbol(')') < 0)
      return 0;
  } else if(accept_word("between")){
    // 下界不能读到 AND：它用更高的级别去读，逻辑运算的 AND 进不来。
    struct expr *low = parse_expr(P_LIKE, nesting + 1);
    if(low == 0 || expect_word("and") < 0)
      return 0;
    struct expr *high = parse_expr(P_LIKE, nesting + 1);
    e = binary("and", binary(">=", left, low), binary("<=", left, high));
  } else if(accept_word("like"))
    e = binary("like", left, parse_expr(P_CONCAT, nesting + 1));
  else
    syntax_error();
  return negate ? unary("not", e) : e;
}

// 读一个表达式，里面只包含不低于 level 级的运算符。
static struct expr *
parse_expr(int level, int nesting)
{
  struct expr *left;
  if(nesting > MAX_DEPTH / 2){
    if(!lx.failed)
      printf("错误：表达式嵌套太深\n");
    lx.failed = 1;
    return 0;
  }
  if(level <= P_NOT && accept_word("not"))
    left = unary("not", parse_expr(P_NOT, nesting + 1));
  else if(accept_symbol('-'))
    left = unary("-", parse_expr(P_NEGATE, nesting + 1));
  else
    left = parse_primary(nesting);
  while(left){
    char op[TEXT_MAX];
    if(level <= P_IS && accept_word("is")){
      int negate = accept_word("not");
      if(expect_word("null") < 0)
        return 0;
      struct expr *e = new_expr(E_IS_NULL, "");
      e->left = left;
      left = negate ? unary("not", e) : e;
      continue;
    }
    if(level <= P_LIKE &&
       (is_word("in") || is_word("between") || is_word("not"))){
      left = parse_membership(left, nesting);
      continue;
    }
    int found = operator_level();
    if(found == 0 || found < level)
      break;
    strcpy(op, lx.token.text);
    lex_next(&lx);
    left = binary(op, left, parse_expr(found + 1, nesting + 1));
  }
  return left;
}

static int
parse_where(struct statement *st)
{
  if(!accept_word("where"))
    return 0;
  st->where = parse_expr(0, 0);
  return st->where ? 0 : -1;
}

static int
parse_select(struct statement *st)
{
  st->kind = S_SELECT;
  if(accept_symbol('*'))
    st->star = 1;
  else
    do {
      struct expr *e = parse_expr(0, 0);
      if(e == 0)
        return -1;
      struct item *it = add_item(&st->items, "", e);
      // AS 可以省略，所以下一个记号能当名字，就是别名。
      if((accept_word("as") || is_name()) && parse_name(it->name) < 0)
        return -1;
    } while(accept_symbol(','));
  if(accept_word("from")){
    if(parse_name(st->table) < 0)
      return -1;
  } else if(st->star)
    return syntax_error();
  if(parse_where(st) < 0)
    return -1;
  if(accept_word("order")){
    if(expect_word("by") < 0)
      return -1;
    do {
      struct expr *e = parse_expr(0, 0);
      if(e == 0)
        return -1;
      struct item *it = add_item(&st->order, "", e);
      if(accept_word("desc"))
        it->desc = 1;
      else
        accept_word("asc");
    } while(accept_symbol(','));
  }
  if(accept_word("limit") && (st->limit = parse_expr(0, 0)) == 0)
    return -1;
  return 0;
}

static int
parse_insert(struct statement *st)
{
  char name[TEXT_MAX];
  st->kind = S_INSERT;
  if(expect_word("into") < 0 || parse_name(st->table) < 0)
    return -1;
  if(accept_symbol('(')){
    do {
      if(parse_name(name) < 0)
        return -1;
      add_item(&st->items, name, 0);
    } while(accept_symbol(','));
    if(expect_symbol(')') < 0)
      return -1;
  }
  if(expect_word("values") < 0)
    return -1;
  do {
    struct item *row = add_item(&st->rows, "", 0);
    struct expr **last = &row->expr;
    if(expect_symbol('(') < 0)
      return -1;
    do {
      if((*last = parse_expr(0, 0)) == 0)
        return -1;
      last = &(*last)->next;
    } while(accept_symbol(','));
    if(expect_symbol(')') < 0)
      return -1;
  } while(accept_symbol(','));
  return 0;
}

static int
parse_update(struct statement *st)
{
  char name[TEXT_MAX];
  st->kind = S_UPDATE;
  if(parse_name(st->table) < 0 || expect_word("set") < 0)
    return -1;
  do {
    struct expr *e;
    if(parse_name(name) < 0 || expect_symbol('=') < 0 ||
       (e = parse_expr(0, 0)) == 0)
      return -1;
    add_item(&st->items, name, e);
  } while(accept_symbol(','));
  if(parse_where(st) < 0)
    return -1;
  return is_word("returning") ? unsupported("RETURNING") : 0;
}

static int
parse_delete(struct statement *st)
{
  st->kind = S_DELETE;
  if(expect_word("from") < 0 || parse_name(st->table) < 0)
    return -1;
  return parse_where(st);
}

// 第一个单词决定是哪一种语句。
static int
parse_command(struct statement *st)
{
  if(accept_word("select"))
    return parse_select(st);
  if(accept_word("insert"))
    return parse_insert(st);
  if(accept_word("update"))
    return parse_update(st);
  if(accept_word("delete"))
    return parse_delete(st);
  return syntax_error();
}

// 读一条语句和它后面的分号。返回 1：读到了；0：文本结束；-1：出错。
static int
parse_statement(struct statement *st)
{
  memset(st, 0, sizeof(*st));
  while(accept_symbol(';'))
    ;
  if(lx.failed)
    return -1;
  if(lx.token.kind == T_END)
    return 0;
  if(parse_command(st) < 0 || lx.failed)
    return -1;
  if(lx.token.kind != T_END && !accept_symbol(';'))
    return syntax_error();
  return lx.failed ? -1 : 1;
}

int
main(int argc, char **argv)
{
  static char text[65536];
  static struct statement st;
  int r;
  if(argc == 2)
    strncpy(text, argv[1], sizeof(text) - 1);
  else
    text[fread(text, 1, sizeof(text) - 1, stdin)] = 0;
  lex_start(&lx, text);
  lex_next(&lx);
  while((r = parse_statement(&st)) > 0)
    print_statement(&st);
  return r < 0;
}
