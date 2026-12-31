// 第 2 步：六条规则的递归下降——每条规则一个函数
//
// 用法：  echo "1+2*3; (1+2)*3;" | build/2-six-rules
//
// 在第 1 步的基础上加了三样东西：
//   1. 读词用的几个小函数 peek / next / is / accept / expect（和 mjavac.c 一字不差）；
//   2. 树的节点 Node 和造节点的 mk()（Node 是 mjavac.c 里那个结构的删减版，mk 一字不差）；
//   3. 三个分析函数 parse_expr / parse_term / parse_factor。
//
// 教科书上的六条规则是：
//   1. stmts -> expr ;  |  expr ; stmts
//   2. expr  -> term expr'
//   3. expr' -> + term expr'  |  空
//   4. term  -> factor term'
//   5. term' -> * factor term'  |  空
//   6. factor -> NUM | ID | ( expr )
// 规则 3 和规则 5 是“做完一件事以后再调用自己”，可以直接写成循环，所以下面只有三个函数：
//   expr   -> term { + term }           parse_expr
//   term   -> factor { * factor }       parse_term
//   factor -> NUM | ID | ( expr )       parse_factor
// 规则 1 是 main 里的那个 while。
//
// 规则右边出现谁，函数里就调用谁，这就是“递归下降”。乘法比加法先算，不是因为哪里写了优先级，
// 而是因为 parse_expr 调用 parse_term：乘法在更深的一层被组合起来。
// 这三个函数 mjavac.c 里没有（它用第 3 步的办法），但 parse_factor 的每一行都能在 mjavac.c 的
// parse_primary 里找到。

#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <stdarg.h>
#include <ctype.h>

// ---------------------------------------------------------------- 出错和分配内存：和 mjavac.c 一字不差
static const char *srcname;

static void
die(int line, const char *fmt, ...)
{
  va_list ap;
  fprintf(stderr, "%s:%d: error: ", srcname, line);
  va_start(ap, fmt);
  vfprintf(stderr, fmt, ap);
  va_end(ap);
  fprintf(stderr, "\n");
  exit(1);
}

static void *
xcalloc(size_t n)
{
  void *p = calloc(1, n);
  if(!p){ fprintf(stderr, "out of memory\n"); exit(1); }
  return p;
}

// ---------------------------------------------------------------- 词法分析：和第 1 步相同
// ================================================================ lexer

enum { T_EOF, T_ID, T_NUM, T_STR, T_OP };
typedef struct { int kind; char *text; long num; int line; } Token;
static Token *toks;
static int ntoks, tpos;

static void
lex(const char *s)
{
  int cap = 1024, line = 1;
  toks = xcalloc(cap * sizeof(Token));
  ntoks = 0;
  tpos = 0;
  for(;;){
    if(ntoks + 1 >= cap){ cap *= 2; toks = realloc(toks, cap * sizeof(Token)); }
    Token *t = &toks[ntoks];
    while(*s){
      if(*s == '\n'){ line++; s++; }
      else if(isspace((unsigned char)*s)) s++;
      else break;
    }
    t->line = line;
    if(!*s){ t->kind = T_EOF; t->text = "<eof>"; ntoks++; return; }
    if(isalpha((unsigned char)*s) || *s == '_' || *s == '$'){
      const char *b = s;
      while(isalnum((unsigned char)*s) || *s == '_' || *s == '$') s++;
      t->kind = T_ID; t->text = strndup(b, s - b);
    } else if(isdigit((unsigned char)*s)){
      const char *b = s;
      t->num = strtol(s, (char **)&s, 10);
      t->kind = T_NUM; t->text = strndup(b, s - b);
    } else {
      t->kind = T_OP;
      if(!strchr("{}()[];,.=<>+-*/%!?:", *s)) die(line, "unexpected character '%c'", *s);
      t->text = strndup(s, 1);
      s++;
    }
    ntoks++;
  }
}

// ---------------------------------------------------------------- 读词的小函数：和 mjavac.c 一字不差
static Token *peek(void) { return &toks[tpos]; }
static Token *peekn(int n) { return &toks[tpos + n < ntoks ? tpos + n : ntoks - 1]; }
static Token *next(void) { Token *t = &toks[tpos]; if(t->kind != T_EOF) tpos++; return t; }
static int isn(int n, const char *s) { return peekn(n)->kind != T_STR && strcmp(peekn(n)->text, s) == 0; }
static int is(const char *s) { return isn(0, s); }
static int accept(const char *s) { if(is(s)){ next(); return 1; } return 0; }
static void expect(const char *s) { if(!accept(s)) die(peek()->line, "expected '%s' but found '%s'", s, peek()->text); }

// ---------------------------------------------------------------- 树的节点：mjavac.c 的 Node 的删减版；mk() 一字不差
enum { E_NUM, E_NAME, E_BIN };

typedef struct Node {
  int kind, line;
  char *name;                    // E_NAME 的名字，E_BIN 的运算符
  long num;                      // E_NUM 的值
  struct Node *a, *b;            // E_BIN 的左边和右边
} Node;

static Node *
mk(int kind, int line)
{
  Node *n = xcalloc(sizeof(Node));
  n->kind = kind;
  n->line = line;
  return n;
}

// ---------------------------------------------------------------- 这一步新写的：三条规则，三个函数
static Node *parse_expr(void);

// factor -> NUM | ID | ( expr )
static Node *
parse_factor(void)
{
  Token *t = peek();
  Node *n;
  if(t->kind == T_NUM){ next(); n = mk(E_NUM, t->line); n->num = t->num; }
  else if(accept("(")){ n = parse_expr(); expect(")"); }
  else if(t->kind == T_ID){
    next();
    n = mk(E_NAME, t->line); n->name = t->text;
  } else die(t->line, "unexpected '%s' in expression", t->text);
  return n;
}

// term -> factor { * factor }
static Node *
parse_term(void)
{
  Node *l = parse_factor();
  while(is("*")){
    Token *t = next();
    Node *n = mk(E_BIN, t->line);
    n->name = t->text; n->a = l; n->b = parse_factor();
    l = n;                       // 造好的节点当作下一轮的左边：同级从左往右结合
  }
  return l;
}

// expr -> term { + term }
static Node *
parse_expr(void)
{
  Node *l = parse_term();
  while(is("+")){
    Token *t = next();
    Node *n = mk(E_BIN, t->line);
    n->name = t->text; n->a = l; n->b = parse_term();
    l = n;
  }
  return l;
}

// ---------------------------------------------------------------- 这一步新写的：打印
// 把树打印成一行：(bin 运算符 左 右)。后面每一步都用这个格式，方便互相对照。
static void
dump(Node *n)
{
  switch(n->kind){
  case E_NUM: printf("(num %ld)", n->num); break;
  case E_NAME: printf("(name %s)", n->name); break;
  case E_BIN: printf("(bin %s ", n->name); dump(n->a); printf(" "); dump(n->b); printf(")"); break;
  }
}

// 把树竖着画出来：孩子缩进在父亲下面。越靠里的越先算。
static void
tree(Node *n, int depth)
{
  for(int i = 0; i < depth; i++) printf("  ");
  switch(n->kind){
  case E_NUM: printf("%ld\n", n->num); break;
  case E_NAME: printf("%s\n", n->name); break;
  case E_BIN: printf("%s\n", n->name); tree(n->a, depth + 1); tree(n->b, depth + 1); break;
  }
}

// 把整个输入读进内存：给了文件名就读文件，没给就读标准输入。
static char *
readall(const char *path)
{
  FILE *f = path ? fopen(path, "rb") : stdin;
  if(!f){ perror(path); exit(1); }
  size_t n = 0, cap = 4096;
  char *s = xcalloc(cap);
  for(;;){
    n += fread(s + n, 1, cap - n - 1, f);
    if(n < cap - 1) break;
    cap *= 2;
    s = realloc(s, cap);
  }
  s[n] = 0;
  if(path) fclose(f);
  return s;
}

int
main(int argc, char **argv)
{
  srcname = argc > 1 ? argv[1] : "<stdin>";
  lex(readall(argc > 1 ? argv[1] : 0));
  while(peek()->kind != T_EOF){
    Node *e = parse_expr();
    expect(";");
    dump(e);
    printf("\n");
    tree(e, 1);
  }
  return 0;
}
