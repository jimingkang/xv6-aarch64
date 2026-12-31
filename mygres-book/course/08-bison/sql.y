/* 第 8 步：同一种语言，不写分析器，只写规则，分析器由 Bison 生成。
 *
 * 第 6 步手写了四百行函数。这里把文法原样写下来，每条规则后面的 { } 是
 * 认出这条规则时要做的事，$1、$2 是右边各部分的值，$$ 是这条规则的值。
 * 词法分析仍然是第 1 步的 lexer.c；语法树和打印是第 6 步的 tree.c。
 * 两个程序读同一个 tests.sql，输出一字不差。
 *
 * 和手写的相比，有四处写法正好相反：
 *
 *   1. 左递归不但可以写，而且应该写：list: list ',' item。生成的分析器
 *      自底向上，先认出最小的部分再拼大的，左递归用的栈反而最少。
 *   2. 表达式不分层。所有运算符写在同一个 expr 里，优先级和结合方向由
 *      开头的 %left、%right 声明，越靠后的越紧。
 *   3. 文法有没有歧义，生成时就知道。%expect 0 表示一个冲突也不许有。
 *   4. 往前看一个记号不够的地方，手写时多看一眼就行；这里要在词法和语法
 *      之间做（下面的 yylex() 把 NOT 分成 NOT 和 NOT_LA 两种记号）。
 *
 * 还有一处要小心：{ } 里的动作在“归约”时执行，而生成的分析器在只有一种
 * 归约可做时不看下一个记号就做。所以 SELECT 1 SELECT 2 里，第一条语句的
 * 动作会在发现第二个 SELECT 是错误之前执行。有外部效果的动作（这里是打印）
 * 因此放在读到分号或文本结尾之后：那一步是“移进”，一定会看记号。
 *
 * 两个分析器有一处真的不同：1 + NOT a。手写的不接受，因为 NOT 只在级别
 * 不高于 P_NOT 时才认；这份文法接受，读成 1 + (NOT a)，PostgreSQL 也是
 * 这样。要让文法拒绝它，就得把 expr 拆成几层，反而失去了声明优先级的好处。
 *
 *   bison -o /tmp/sql.tab.c sql.y
 *   cc -I. -o sql /tmp/sql.tab.c tree.c lexer.c
 *   ./sql "SELECT name, age + 1 next FROM users WHERE id IN (1, 2)"
 *   ./sql < ../tests.sql
 */
%{
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "lexer.h"
#include "tree.h"

static struct lexer lx;
static struct statement st;       /* 正在读的那条语句 */

static int yylex(void);
static void yyerror(const char *message);
static struct expr *append(struct expr *list, struct expr *e);
static struct expr *call(char *name, struct expr *args);
static struct expr *is_null(struct expr *e);
static struct expr *in_list(struct expr *left, struct expr *list);
static struct expr *between(struct expr *x, struct expr *low, struct expr *high);
static int unsupported(const char *what);
static void finish(void);
%}

%expect 0

/* 一个符号的值可以是这几种之一。 */
%union {
  char *text;
  struct expr *expr;
  struct item *item;
}

%token <text> NAME NUMBER STRING CMP
%token SELECT FROM WHERE ORDER BY ASC DESC LIMIT
%token INSERT INTO VALUES UPDATE SET DELETE RETURNING
%token AS NULL_P TRUE_P FALSE_P
%token END                        /* 文本结束；见上面关于动作的说明 */

/* 优先级，从低到高。同一行的级别相同。 */
%left OR
%left AND
%right NOT
%nonassoc IS
%left '=' CMP
%left LIKE IN BETWEEN NOT_LA
%left CONCAT
%left '+' '-'
%left '*' '/' '%'
%right UMINUS

%type <expr> expr b_expr primary expr_list
%type <item> select_item order_item

%%

input:      stmts END
          | stmts command END       { finish(); }
          ;

/* 左递归的列表：零条或多条语句，每条后面有分号；分号可以多写。 */
stmts:      /* 空 */
          | stmts ';'
          | stmts command ';'       { finish(); }
          ;

command:    select | insert | update | delete ;

select:     SELECT '*' FROM NAME opt_where opt_order opt_limit
                                    { st.kind = S_SELECT; st.star = 1;
                                      strcpy(st.table, $4); }
          | SELECT select_list opt_from opt_where opt_order opt_limit
                                    { st.kind = S_SELECT; }
          ;

select_list: select_item
          | select_list ',' select_item
          ;

/* AS 可以省略。expr 后面跟着一个 NAME 没有别的读法，所以这里没有冲突；
   前提是 FROM、WHERE 这些词不是 NAME，这就是保留字的用处。 */
select_item: expr                   { $$ = add_item(&st.items, "", $1); }
          | expr AS NAME            { $$ = add_item(&st.items, $3, $1); }
          | expr NAME               { $$ = add_item(&st.items, $2, $1); }
          ;

opt_from:   /* 空 */
          | FROM NAME               { strcpy(st.table, $2); }
          ;

opt_where:  /* 空 */
          | WHERE expr              { st.where = $2; }
          ;

opt_order:  /* 空 */
          | ORDER BY order_list
          ;

order_list: order_item
          | order_list ',' order_item
          ;

order_item: expr                    { $$ = add_item(&st.order, "", $1); }
          | expr ASC                { $$ = add_item(&st.order, "", $1); }
          | expr DESC               { $$ = add_item(&st.order, "", $1);
                                      $$->desc = 1; }
          ;

opt_limit:  /* 空 */
          | LIMIT expr              { st.limit = $2; }
          ;

insert:     INSERT INTO NAME opt_columns VALUES rows
                                    { st.kind = S_INSERT; strcpy(st.table, $3); }
          ;

opt_columns: /* 空 */
          | '(' columns ')'
          ;

columns:    NAME                    { add_item(&st.items, $1, 0); }
          | columns ',' NAME        { add_item(&st.items, $3, 0); }
          ;

rows:       row
          | rows ',' row
          ;

row:        '(' expr_list ')'       { add_item(&st.rows, "", $2); }
          ;

update:     UPDATE NAME SET sets opt_where opt_returning
                                    { st.kind = S_UPDATE; strcpy(st.table, $2); }
          ;

sets:       set
          | sets ',' set
          ;

set:        NAME '=' expr           { add_item(&st.items, $1, $3); }
          ;

/* 认得但不支持的写法，也是一条规则。 */
opt_returning: /* 空 */
          | RETURNING               { unsupported("RETURNING"); YYABORT; }
          ;

delete:     DELETE FROM NAME opt_where
                                    { st.kind = S_DELETE; strcpy(st.table, $3); }
          ;

expr_list:  expr
          | expr_list ',' expr      { $$ = append($1, $3); }
          ;

/* 所有运算符在同一个 expr 里。1 + 2 * 3 既可以先加也可以先乘，单看规则是
   有歧义的；上面的声明告诉 Bison 每次该选哪一种。 */
expr:       primary
          | expr OR expr            { $$ = binary("or", $1, $3); }
          | expr AND expr           { $$ = binary("and", $1, $3); }
          | NOT expr                { $$ = unary("not", $2); }
          | expr IS NULL_P          { $$ = is_null($1); }
          | expr IS NOT NULL_P      { $$ = unary("not", is_null($1)); }
          | expr '=' expr           { $$ = binary("=", $1, $3); }
          | expr CMP expr           { $$ = binary($2, $1, $3); }
          | expr LIKE expr          { $$ = binary("like", $1, $3); }
          | expr NOT_LA LIKE expr   %prec NOT_LA
                                    { $$ = unary("not", binary("like", $1, $4)); }
          | expr IN '(' expr_list ')'
                                    { $$ = in_list($1, $4); }
          | expr NOT_LA IN '(' expr_list ')'
                                    { $$ = unary("not", in_list($1, $5)); }
          | expr BETWEEN b_expr AND b_expr          %prec BETWEEN
                                    { $$ = between($1, $3, $5); }
          | expr NOT_LA BETWEEN b_expr AND b_expr   %prec BETWEEN
                                    { $$ = unary("not", between($1, $4, $6)); }
          | expr CONCAT expr        { $$ = binary("||", $1, $3); }
          | expr '+' expr           { $$ = binary("+", $1, $3); }
          | expr '-' expr           { $$ = binary("-", $1, $3); }
          | expr '*' expr           { $$ = binary("*", $1, $3); }
          | expr '/' expr           { $$ = binary("/", $1, $3); }
          | expr '%' expr           { $$ = binary("%", $1, $3); }
          | '-' expr  %prec UMINUS  { $$ = unary("-", $2); }
          ;

/* BETWEEN 的两个界：里面不能直接出现 AND，否则 x BETWEEN a AND b 的 AND
   和逻辑运算的 AND 分不开。PostgreSQL 的 gram.y 用的是同一个办法，名字也
   叫 b_expr。手写的分析器里对应的是 parse_expr(P_LIKE)。 */
b_expr:     primary
          | b_expr CONCAT b_expr    { $$ = binary("||", $1, $3); }
          | b_expr '+' b_expr       { $$ = binary("+", $1, $3); }
          | b_expr '-' b_expr       { $$ = binary("-", $1, $3); }
          | b_expr '*' b_expr       { $$ = binary("*", $1, $3); }
          | b_expr '/' b_expr       { $$ = binary("/", $1, $3); }
          | b_expr '%' b_expr       { $$ = binary("%", $1, $3); }
          | '-' b_expr %prec UMINUS { $$ = unary("-", $2); }
          ;

primary:    NUMBER                  { $$ = new_expr(E_NUMBER, $1); }
          | STRING                  { $$ = new_expr(E_STRING, $1); }
          | NAME                    { $$ = new_expr(E_NAME, $1); }
          | NULL_P                  { $$ = new_expr(E_NULL, "null"); }
          | TRUE_P                  { $$ = new_expr(E_BOOL, "true"); }
          | FALSE_P                 { $$ = new_expr(E_BOOL, "false"); }
          | '(' expr ')'            { $$ = $2; }
          | '(' SELECT              { unsupported("子查询"); YYABORT; }
          | NAME '(' ')'            { $$ = call($1, 0); }
          | NAME '(' '*' ')'        { $$ = call($1, new_expr(E_STAR, "*")); }
          | NAME '(' expr_list ')'  { $$ = call($1, $3); }
          ;

%%

static struct expr *
append(struct expr *list, struct expr *e)
{
  struct expr *last = list;
  while(last->next)
    last = last->next;
  last->next = e;
  return list;
}

static struct expr *
call(char *name, struct expr *args)
{
  struct expr *e = new_expr(E_CALL, name);
  e->left = args;
  return e;
}

static struct expr *
is_null(struct expr *x)
{
  struct expr *e = new_expr(E_IS_NULL, "");
  e->left = x;
  return e;
}

/* x IN (a, b) 改写成 x = a OR x = b。 */
static struct expr *
in_list(struct expr *left, struct expr *list)
{
  struct expr *e = 0;
  while(list){
    struct expr *item = list;
    list = list->next;
    item->next = 0;
    item = binary("=", left, item);
    e = e ? binary("or", e, item) : item;
  }
  return e;
}

static struct expr *
between(struct expr *x, struct expr *low, struct expr *high)
{
  return binary("and", binary(">=", x, low), binary("<=", x, high));
}

/* 一条语句读完了：打印，再把 st 清空，留给下一条。 */
static void
finish(void)
{
  print_statement(&st);
  memset(&st, 0, sizeof(st));
}

static int
unsupported(const char *what)
{
  printf("错误：不支持 %s\n", what);
  lx.failed = 1;
  return -1;
}

static void
yyerror(const char *message)
{
  (void)message;
  if(lx.failed)
    return;
  if(lx.token.kind == T_END)
    printf("语法错误：语句没有写完\n");
  else
    printf("语法错误：在 \"%s\" 附近（第 %d 个字符）\n", lx.token.text,
           lx.token.position);
}

/* Bison 要的词法分析函数：返回记号的种类，值放在 yylval 里。第 1 步的
   lexer.c 不认识关键字，这里用一张表把它们从名字里分出来。这张表就是
   第 6 步的保留字表。 */
static int
yylex(void)
{
  static struct { const char *word; int token; } keywords[] = {
    { "and", AND }, { "as", AS }, { "asc", ASC }, { "between", BETWEEN },
    { "by", BY }, { "delete", DELETE }, { "desc", DESC }, { "false", FALSE_P },
    { "from", FROM }, { "in", IN }, { "insert", INSERT }, { "into", INTO },
    { "is", IS }, { "like", LIKE }, { "limit", LIMIT }, { "not", NOT },
    { "null", NULL_P }, { "or", OR }, { "order", ORDER },
    { "returning", RETURNING }, { "select", SELECT }, { "set", SET },
    { "true", TRUE_P }, { "update", UPDATE }, { "values", VALUES },
    { "where", WHERE },
  };
  static int ended;
  struct token *t = &lx.token;
  if(lex_next(&lx) < 0)
    return 0;
  switch(t->kind){
  case T_END:
    return ended++ ? 0 : END;
  case T_NUMBER:
    yylval.text = strdup(t->text);
    return NUMBER;
  case T_STRING:
    yylval.text = strdup(t->text);
    return STRING;
  case T_NAME:
    for(unsigned i = 0; !t->quoted && i < sizeof(keywords) / sizeof(keywords[0]); i++){
      if(strcmp(t->text, keywords[i].word) != 0)
        continue;
      if(keywords[i].token == NOT){
        /* x NOT IN (...) 的 NOT 和 NOT x 的 NOT 优先级不同，可是分析器只看
           得到 NOT 这一个记号。替它多看一个：后面是 IN、BETWEEN 或 LIKE，
           就换成另一种记号。PostgreSQL 的 base_yylex() 做的是同一件事。 */
        struct lexer ahead = lx;
        lex_next(&ahead);
        if(ahead.token.kind == T_NAME && !ahead.token.quoted &&
           (strcmp(ahead.token.text, "in") == 0 ||
            strcmp(ahead.token.text, "between") == 0 ||
            strcmp(ahead.token.text, "like") == 0))
          return NOT_LA;
      }
      return keywords[i].token;
    }
    yylval.text = strdup(t->text);
    return NAME;
  }
  switch(t->symbol){
  case T_NE: case T_LE: case T_GE: case '<': case '>':
    yylval.text = strdup(t->text);
    return CMP;
  case T_CONCAT:
    return CONCAT;
  }
  return t->symbol;               /* 一个字符的符号就是它自己 */
}

int
main(int argc, char **argv)
{
  static char text[65536];
  if(argc == 2)
    strncpy(text, argv[1], sizeof(text) - 1);
  else
    text[fread(text, 1, sizeof(text) - 1, stdin)] = 0;
  lex_start(&lx, text);
  return yyparse() != 0 || lx.failed;
}
