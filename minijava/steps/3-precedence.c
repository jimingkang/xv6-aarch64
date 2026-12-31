// 第 3 步：优先级表——六级二元运算合成一个函数
//
// 用法：  echo "a + b * c - d; a < b && c != d || !e;" | build/3-precedence
//
// 第 2 步每一级优先级写一个函数。Java 的二元运算有很多级，每级的函数长得一模一样，
// 只是运算符不同。所以这一步把它们合成一个函数加一张表，这正是 mjavac.c 的做法：
//
//   prec()          一张表：运算符 -> 级别（1 最低，6 最高）            一字不差
//   parse_binary()  代替第 2 步的 parse_expr 和 parse_term               一字不差
//   parse_unary()   新加的一层：! 和负号                                  一字不差
//   parse_primary() 就是第 2 步的 parse_factor，改成了 mjavac.c 里的名字   删减版
//   parse_expr()    现在只是调用 parse_binary(1)                          删减版
//
// parse_binary(minp) 的意思是“这一层只管级别不低于 minp 的运算符”：
//   读到的运算符级别够   -> 读走它，用 parse_binary(p + 1) 去读它的右边
//   级别不够             -> 把手里已经造好的树交还给外层
// 右边传 p + 1 而不是 p，所以同级的运算符不会被右边收走，同级从左往右结合。
//
// 词法分析也跟着长了一点：要认 == != <= >= && || 这些两个字符的符号（lex() 末尾的 ops2）。
//
// 对第 2 步能接受的输入，这一步造出的树和第 2 步完全相同（check.py 会核对）。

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

static char *
xstrdup(const char *s)
{
  return strcpy(xcalloc(strlen(s) + 1), s);
}

// ---------------------------------------------------------------- 词法分析：比第 1 步多了两个字符的符号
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
      static const char *ops2[] = { "==", "!=", "<=", ">=", "&&", "||", "++", "--", "+=", "-=", "*=", "/=", 0 };
      t->kind = T_OP;
      t->text = 0;
      for(int i = 0; ops2[i]; i++)
        if(strncmp(s, ops2[i], 2) == 0){ t->text = xstrdup(ops2[i]); s += 2; break; }
      if(!t->text){
        if(!strchr("{}()[];,.=<>+-*/%!?:", *s)) die(line, "unexpected character '%c'", *s);
        t->text = strndup(s, 1);
        s++;
      }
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

// ---------------------------------------------------------------- 树的节点：比第 2 步多了 E_NOT 和 E_NEG
enum { E_NUM, E_NAME, E_BIN, E_NOT, E_NEG };

typedef struct Node {
  int kind, line;
  char *name;                    // E_NAME 的名字，E_BIN 的运算符
  long num;                      // E_NUM 的值
  struct Node *a, *b;            // E_BIN 的左边和右边；E_NOT、E_NEG 只用 a
} Node;

static Node *
mk(int kind, int line)
{
  Node *n = xcalloc(sizeof(Node));
  n->kind = kind;
  n->line = line;
  return n;
}

// ---------------------------------------------------------------- 语法分析
static Node *parse_expr(void);

// mjavac.c 的 parse_primary 的删减版：只有数、括号和名字。第 4 步换成完整的。
static Node *
parse_primary(void)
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

// ---------------------------------------------------------------- 和 mjavac.c 一字不差：parse_unary、prec、parse_binary
static Node *
parse_unary(void)
{
  Token *t = peek();
  if(accept("!")){ Node *n = mk(E_NOT, t->line); n->a = parse_unary(); return n; }
  if(accept("-")){ Node *n = mk(E_NEG, t->line); n->a = parse_unary(); return n; }
  return parse_primary();
}

static int
prec(const char *op)
{
  static const struct { const char *op; int p; } tab[] = {
    {"||", 1}, {"&&", 2}, {"==", 3}, {"!=", 3}, {"<", 4}, {"<=", 4}, {">", 4}, {">=", 4},
    {"+", 5}, {"-", 5}, {"*", 6}, {"/", 6}, {"%", 6}, {0, 0}};
  for(int i = 0; tab[i].op; i++) if(!strcmp(op, tab[i].op)) return tab[i].p;
  return 0;
}

static Node *
parse_binary(int minp)
{
  Node *l = parse_unary();
  for(;;){
    Token *t = peek();
    int p = t->kind == T_OP ? prec(t->text) : 0;
    if(!p || p < minp) return l;
    next();
    Node *n = mk(E_BIN, t->line);
    n->name = t->text; n->a = l; n->b = parse_binary(p + 1);
    l = n;
  }
}

// mjavac.c 的 parse_expr 的删减版：还没有 ?: 。第 4 步换成完整的。
static Node *
parse_expr(void)
{
  Node *c = parse_binary(1);
  return c;
}

// ---------------------------------------------------------------- 打印：比第 2 步多了两种节点
// 把树打印成一行：(bin 运算符 左 右)。后面每一步都用这个格式，方便互相对照。
static void
dump(Node *n)
{
  switch(n->kind){
  case E_NUM: printf("(num %ld)", n->num); break;
  case E_NAME: printf("(name %s)", n->name); break;
  case E_BIN: printf("(bin %s ", n->name); dump(n->a); printf(" "); dump(n->b); printf(")"); break;
  case E_NOT: printf("(not "); dump(n->a); printf(")"); break;
  case E_NEG: printf("(neg "); dump(n->a); printf(")"); break;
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
  case E_NOT: printf("!\n"); tree(n->a, depth + 1); break;
  case E_NEG: printf("负号\n"); tree(n->a, depth + 1); break;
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
