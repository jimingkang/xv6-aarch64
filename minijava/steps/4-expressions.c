// 第 4 步：完整的表达式——调用、取字段、下标、new、字符串、?:
//
// 用法：  echo 'c.add(2) + a[i] * 2; x > 0 ? x : -x;' | build/4-expressions
//
// 从这一步起，词法分析和表达式分析的每个函数都和 mjavac.c 一字不差。和第 3 步相比：
//
//   lex()            完整版：加回了注释、字符串、字符常量、数字后面的 L
//   Node、Ty         完整版：节点多了 c、d、list 等字段，表达式一共 15 种节点
//   parse_primary()  完整版：数、字符串、括号、true/false/null/this、new、名字或调用，
//                    然后是一个循环处理后缀：.名字  .名字(实参)  [下标]
//   parse_args()     新：调用时的实参表，每个实参又是一个表达式
//   parse_expr()     完整版：加了 ?: 。它的两个分支再调用 parse_expr，所以是从右往左结合
//   parse_unary、prec、parse_binary  没有变
//
// 表达式的四层现在齐了，从外到里是：
//   parse_expr（?:）-> parse_binary（六级二元运算）-> parse_unary（! 和负号）-> parse_primary
// 括号、下标、实参里面又是完整的表达式，所以 parse_primary 和 parse_args 回过头去调用 parse_expr，
// 递归就是从这里来的。
//
// 对第 3 步能接受的输入，这一步造出的树和第 3 步完全相同（check.py 会核对）。

#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <stdarg.h>
#include <ctype.h>

// ---------------------------------------------------------------- 出错、分配内存、可变长数组：和 mjavac.c 一字不差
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

typedef struct { void **v; int n, cap; } Vec;
static void
vpush(Vec *a, void *p)
{
  if(a->n == a->cap){
    a->cap = a->cap ? a->cap * 2 : 8;
    a->v = realloc(a->v, a->cap * sizeof(void *));
  }
  a->v[a->n++] = p;
}

// ---------------------------------------------------------------- 词法分析：和 mjavac.c 一字不差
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
      else if(s[0] == '/' && s[1] == '/'){ while(*s && *s != '\n') s++; }
      else if(s[0] == '/' && s[1] == '*'){
        s += 2;
        while(*s && !(s[0] == '*' && s[1] == '/')){ if(*s == '\n') line++; s++; }
        if(*s) s += 2;
      } else break;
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
      if(*s == 'L' || *s == 'l') s++;
      t->kind = T_NUM; t->text = strndup(b, s - b);
    } else if(*s == '"'){
      // decode escapes into raw bytes; the class writer re-encodes as modified UTF-8
      s++;
      char *buf = xcalloc(strlen(s) + 1);
      int n = 0;
      while(*s && *s != '"'){
        if(*s == '\\' && s[1]){
          s++;
          switch(*s){
          case 'n': buf[n++] = '\n'; break;
          case 't': buf[n++] = '\t'; break;
          case '0': buf[n++] = 0; break;
          default: buf[n++] = *s; break;
          }
          s++;
        } else buf[n++] = *s++;
      }
      if(!*s) die(line, "unterminated string");
      s++;
      t->kind = T_STR; t->text = buf; t->num = n;
    } else if(*s == '\''){
      s++;
      long v = *s;
      if(*s == '\\'){ s++; v = *s == 'n' ? '\n' : *s == 't' ? '\t' : *s == '0' ? 0 : *s; }
      s++;
      if(*s != '\'') die(line, "bad char literal");
      s++;
      t->kind = T_NUM; t->num = v; t->text = "<char>";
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

static Token *peek(void) { return &toks[tpos]; }
static Token *peekn(int n) { return &toks[tpos + n < ntoks ? tpos + n : ntoks - 1]; }
static Token *next(void) { Token *t = &toks[tpos]; if(t->kind != T_EOF) tpos++; return t; }
static int isn(int n, const char *s) { return peekn(n)->kind != T_STR && strcmp(peekn(n)->text, s) == 0; }
static int is(const char *s) { return isn(0, s); }
static int accept(const char *s) { if(is(s)){ next(); return 1; } return 0; }
static void expect(const char *s) { if(!accept(s)) die(peek()->line, "expected '%s' but found '%s'", s, peek()->text); }
static char *
ident(void)
{
  Token *t = next();
  if(t->kind != T_ID) die(t->line, "expected identifier but found '%s'", t->text);
  return t->text;
}

// ---------------------------------------------------------------- 类型和树的节点：和 mjavac.c 一字不差
// ================================================================ types & AST

enum { TY_VOID, TY_INT, TY_BOOL, TY_LONG, TY_NULL, TY_REF, TY_ARRAY };
struct Class;
typedef struct Ty { int k; struct Class *c; char *cname; struct Ty *elem; } Ty;

enum {
  E_NUM, E_BOOL, E_STR, E_NULL, E_THIS, E_NAME, E_FIELD, E_INDEX, E_CALL, E_NEW,
  E_NEWARR, E_BIN, E_NOT, E_NEG, E_COND,
  S_BLOCK, S_VAR, S_ASSIGN, S_EXPR, S_IF, S_WHILE, S_FOR, S_RETURN, S_SYNC, S_TRY,
  S_THROW, S_PRINT, S_SUPER, S_BREAK, S_CONTINUE, S_DOWHILE, S_SWITCH, S_CASE,
};

typedef struct Node {
  int kind, line;
  char *name;
  long num;
  int slen;                      // E_STR byte length
  Ty ty;                         // S_VAR / catch type / E_NEWARR element
  struct Node *a, *b, *c, *d;
  Vec list;
  int newline;
  Ty mty;                        // type found by gen_expr(), valid while
  int mepoch;                    // mepoch == exprepoch
} Node;

static Node *
mk(int kind, int line)
{
  Node *n = xcalloc(sizeof(Node));
  n->kind = kind;
  n->line = line;
  return n;
}

// ---------------------------------------------------------------- 表达式的语法分析：和 mjavac.c 一字不差
static Node *parse_expr(void);

static void
parse_args(Node *call)
{
  expect("(");
  if(!is(")")) do vpush(&call->list, parse_expr()); while(accept(","));
  expect(")");
}

static Node *
parse_primary(void)
{
  Token *t = peek();
  Node *n;
  if(t->kind == T_NUM){ next(); n = mk(E_NUM, t->line); n->num = t->num; }
  else if(t->kind == T_STR){ next(); n = mk(E_STR, t->line); n->name = t->text; n->slen = (int)t->num; }
  else if(accept("(")){ n = parse_expr(); expect(")"); }
  else if(accept("true")){ n = mk(E_BOOL, t->line); n->num = 1; }
  else if(accept("false")){ n = mk(E_BOOL, t->line); n->num = 0; }
  else if(accept("null")) n = mk(E_NULL, t->line);
  else if(accept("this")) n = mk(E_THIS, t->line);
  else if(accept("new")){
    char *cn = ident();
    if(is("[")){
      next();
      n = mk(E_NEWARR, t->line);
      Ty et = {0};
      if(!strcmp(cn, "int")) et.k = TY_INT;
      else if(!strcmp(cn, "boolean")) et.k = TY_BOOL;
      else { et.k = TY_REF; et.cname = cn; }
      n->ty = et;
      n->a = parse_expr();
      expect("]");
    } else {
      n = mk(E_NEW, t->line);
      n->name = cn;
      parse_args(n);
    }
  } else if(t->kind == T_ID){
    next();
    if(is("(")){ n = mk(E_CALL, t->line); n->name = t->text; parse_args(n); }
    else { n = mk(E_NAME, t->line); n->name = t->text; }
  } else die(t->line, "unexpected '%s' in expression", t->text);

  for(;;){
    Token *p = peek();
    if(accept(".")){
      char *m = ident();
      if(is("(")){ Node *c = mk(E_CALL, p->line); c->name = m; c->a = n; parse_args(c); n = c; }
      else { Node *f = mk(E_FIELD, p->line); f->name = m; f->a = n; n = f; }
    } else if(accept("[")){
      Node *x = mk(E_INDEX, p->line);
      x->a = n; x->b = parse_expr();
      expect("]");
      n = x;
    } else break;
  }
  return n;
}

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

static Node *
parse_expr(void)
{
  Node *c = parse_binary(1);
  if(is("?")){
    Token *t = next();
    Node *n = mk(E_COND, t->line);
    n->a = c;
    n->b = parse_expr();
    expect(":");
    n->c = parse_expr();
    return n;
  }
  return c;
}

// ---------------------------------------------------------------- 这一步新写的：打印和 main
static void
dump_ty(Ty *t)
{
  switch(t->k){
  case TY_INT: printf("int"); break;
  case TY_BOOL: printf("boolean"); break;
  case TY_VOID: printf("void"); break;
  case TY_LONG: printf("long"); break;
  case TY_ARRAY: dump_ty(t->elem); printf("[]"); break;
  default: printf("%s", t->cname); break;
  }
}

static void dump(Node *n);

static void
dump_opt(Node *n)
{
  if(n) dump(n); else printf("-");
}

static void
dump_list(Vec *v)
{
  for(int i = 0; i < v->n; i++){ printf(" "); dump(v->v[i]); }
}

static void
dump_str(Node *n)
{
  printf("(str \"");
  for(int i = 0; i < n->slen; i++){
    char c = n->name[i];
    if(c == '\n') printf("\\n");
    else if(c == '\t') printf("\\t");
    else if(c == 0) printf("\\0");
    else if(c == '"' || c == '\\') printf("\\%c", c);
    else putchar(c);
  }
  printf("\")");
}

// 表达式打印成一行。
static void
dump(Node *n)
{
  switch(n->kind){
  case E_NUM: printf("(num %ld)", n->num); break;
  case E_BOOL: printf("(bool %ld)", n->num); break;
  case E_STR: dump_str(n); break;
  case E_NULL: printf("null"); break;
  case E_THIS: printf("this"); break;
  case E_NAME: printf("(name %s)", n->name); break;
  case E_FIELD: printf("(field "); dump(n->a); printf(" %s)", n->name); break;
  case E_INDEX: printf("(index "); dump(n->a); printf(" "); dump(n->b); printf(")"); break;
  case E_CALL: printf("(call %s ", n->name); dump_opt(n->a); dump_list(&n->list); printf(")"); break;
  case E_NEW: printf("(new %s", n->name); dump_list(&n->list); printf(")"); break;
  case E_NEWARR: printf("(newarr "); dump_ty(&n->ty); printf(" "); dump(n->a); printf(")"); break;
  case E_BIN: printf("(bin %s ", n->name); dump(n->a); printf(" "); dump(n->b); printf(")"); break;
  case E_NOT: printf("(not "); dump(n->a); printf(")"); break;
  case E_NEG: printf("(neg "); dump(n->a); printf(")"); break;
  case E_COND:
    printf("(cond "); dump(n->a); printf(" "); dump(n->b); printf(" "); dump(n->c); printf(")");
    break;
  default: printf("(?%d)", n->kind); break;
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
  }
  return 0;
}
