// 第 6 步：类、字段和方法——到这里语法分析就完整了
//
// 用法：  build/6-classes ../examples/Counter.java
//
// 最后加上最外面的一层，三个函数都和 mjavac.c 一字不差：
//
//   parse_class()    类头（class / interface、extends、implements），然后是一个个成员。
//                    每个成员先读修饰词，再看：
//                      名字和类名相同、后面是 (     -> 构造方法
//                      读完“类型 名字”之后是 (      -> 方法
//                      否则                         -> 字段，可以带初值，可以用逗号连着声明几个
//   parse_params()   方法的参数表
//   skip_throws()    跳过 throws 子句
// 另外加了保存结果用的三个结构 Field、Method、Class，也一字不差。
//
// parse_file() 是 mjavac.c 的 main() 里读一个文件的那个循环，原样拿出来放进了一个函数。
//
// 到这一步，mjavac.c 从第 94 行到第 687 行（词法分析和语法分析）就全部在这里了。
// mjavac.c 剩下的部分做的是另外两件事：查名字和类型（符号表），以及生成字节码、写 class 文件。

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

// ---------------------------------------------------------------- 类型、树的节点、字段、方法、类：和 mjavac.c 一字不差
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

typedef struct Field {
  char *name; Ty ty; int isstatic, isvolatile;
  Node *init;
  struct Class *owner;
} Field;

typedef struct Method {
  char *name; Ty ret; int isstatic, issync, isctor, builtin, isabstract;
  Vec params;                    // Field*
  Node *body;
  struct Class *owner;
  int line;
} Method;

typedef struct Class {
  char *name;                    // source name ("Thread")
  char *jname;                   // internal name ("java/lang/Thread")
  char *supername;
  struct Class *super;
  Vec fields, methods, ctors;
  Vec ifnames, ifaces;           // implements / interface extends
  int builtin, laid_out, line, isiface, isabstract;
} Class;

static Vec classes;

static Class *
findclass(const char *name)
{
  for(int i = 0; i < classes.n; i++){
    Class *c = classes.v[i];
    if(strcmp(c->name, name) == 0) return c;
  }
  return 0;
}

// ---------------------------------------------------------------- 语法分析：和 mjavac.c 一字不差（mjavac.c 第 272–687 行）
// ================================================================ parser

static Ty
parse_type(void)
{
  Ty t = {0};
  char *n = ident();
  if(!strcmp(n, "int") || !strcmp(n, "char") || !strcmp(n, "short") || !strcmp(n, "byte")) t.k = TY_INT;
  else if(!strcmp(n, "boolean")) t.k = TY_BOOL;
  else if(!strcmp(n, "void")) t.k = TY_VOID;
  else if(!strcmp(n, "long")) t.k = TY_LONG;
  else { t.k = TY_REF; t.cname = n; }
  while(is("[") && isn(1, "]")){
    next(); next();
    Ty *e = xcalloc(sizeof(Ty));
    *e = t;
    memset(&t, 0, sizeof t);
    t.k = TY_ARRAY;
    t.elem = e;
  }
  return t;
}

static int
looks_like_decl(void)
{
  if(peekn(0)->kind != T_ID || is("new")) return 0;
  if(peekn(1)->kind == T_ID) return 1;
  int i = 1;
  while(isn(i, "[") && isn(i + 1, "]")) i += 2;
  return i > 1 && peekn(i)->kind == T_ID;
}

static Node *parse_expr(void);
static Node *parse_stmt(void);
static Node *parse_block(void);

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

static Node *
parse_block(void)
{
  Node *b = mk(S_BLOCK, peek()->line);
  expect("{");
  while(!accept("}")){
    if(peek()->kind == T_EOF) die(peek()->line, "unexpected end of file");
    vpush(&b->list, parse_stmt());
  }
  return b;
}

static Node *
parse_simple(void)
{
  Token *t = peek();
  if(looks_like_decl()){
    Node *n = mk(S_VAR, t->line);
    n->ty = parse_type();
    n->name = ident();
    if(accept("=")) n->a = parse_expr();
    return n;
  }
  Node *e = parse_expr();
  if(accept("=")){
    Node *n = mk(S_ASSIGN, t->line);
    n->a = e; n->b = parse_expr();
    return n;
  }
  if(is("+=") || is("-=") || is("*=") || is("/=") || is("++") || is("--")){
    char *op = next()->text;
    Node *rhs;
    if(op[1] == '=') rhs = parse_expr();
    else { rhs = mk(E_NUM, t->line); rhs->num = 1; }
    Node *bin = mk(E_BIN, t->line);
    bin->name = op[0] == '+' ? "+" : op[0] == '-' ? "-" : op[0] == '*' ? "*" : "/";
    bin->a = e; bin->b = rhs;
    Node *n = mk(S_ASSIGN, t->line);
    n->a = e; n->b = bin;
    n->num = op[1] != '=';     // ++/--: candidate for iinc
    return n;
  }
  if(e->kind != E_CALL && e->kind != E_NEW) die(t->line, "not a statement");
  Node *n = mk(S_EXPR, t->line);
  n->a = e;
  return n;
}

static Node *
parse_stmt(void)
{
  Token *t = peek();
  Node *n;
  if(is("{")) return parse_block();
  if(accept("if")){
    n = mk(S_IF, t->line);
    expect("("); n->a = parse_expr(); expect(")");
    n->b = parse_stmt();
    if(accept("else")) n->c = parse_stmt();
    return n;
  }
  if(accept("while")){
    n = mk(S_WHILE, t->line);
    expect("("); n->a = parse_expr(); expect(")");
    n->b = parse_stmt();
    return n;
  }
  if(accept("for")){
    n = mk(S_FOR, t->line);
    expect("(");
    if(!is(";")) n->a = parse_simple();
    expect(";");
    if(!is(";")) n->b = parse_expr();
    expect(";");
    if(!is(")")) n->c = parse_simple();
    expect(")");
    n->d = parse_stmt();
    return n;
  }
  if(accept("return")){
    n = mk(S_RETURN, t->line);
    if(!is(";")) n->a = parse_expr();
    expect(";");
    return n;
  }
  if(accept("do")){
    n = mk(S_DOWHILE, t->line);
    n->b = parse_stmt();
    expect("while"); expect("("); n->a = parse_expr(); expect(")"); expect(";");
    return n;
  }
  if(accept("switch")){
    n = mk(S_SWITCH, t->line);
    expect("("); n->a = parse_expr(); expect(")");
    expect("{");
    while(!accept("}")){
      Token *ct = peek();
      if(ct->kind == T_EOF) die(ct->line, "unexpected end of file");
      if(accept("case")){
        Node *c = mk(S_CASE, ct->line);
        int neg = accept("-");
        Token *v = next();
        if(v->kind != T_NUM) die(v->line, "case label must be an int or char literal");
        c->num = neg ? -v->num : v->num;
        if(c->num < -2147483648L || c->num > 2147483647L) die(v->line, "case label out of int range");
        expect(":");
        vpush(&n->list, c);
      } else if(accept("default")){
        Node *c = mk(S_CASE, ct->line);
        c->newline = 1;                       // marks "default"
        expect(":");
        vpush(&n->list, c);
      } else {
        if(!n->list.n) die(ct->line, "statement before the first case label");
        vpush(&n->list, parse_stmt());
      }
    }
    return n;
  }
  if(accept("break")){ expect(";"); return mk(S_BREAK, t->line); }
  if(accept("continue")){ expect(";"); return mk(S_CONTINUE, t->line); }
  if(accept("synchronized")){
    n = mk(S_SYNC, t->line);
    expect("("); n->a = parse_expr(); expect(")");
    n->b = parse_block();
    return n;
  }
  if(accept("try")){
    n = mk(S_TRY, t->line);
    n->a = parse_block();
    while(is("catch")){
      Token *ct = next();
      Node *c = mk(S_VAR, ct->line);
      expect("(");
      c->ty = parse_type();
      c->name = ident();
      expect(")");
      c->a = parse_block();
      vpush(&n->list, c);
    }
    if(accept("finally")) n->c = parse_block();
    if(!n->list.n && !n->c) die(t->line, "try without catch or finally");
    return n;
  }
  if(accept("throw")){
    n = mk(S_THROW, t->line);
    n->a = parse_expr();
    expect(";");
    return n;
  }
  if(is("super") && isn(1, "(")){
    next();
    n = mk(S_SUPER, t->line);
    parse_args(n);
    expect(";");
    return n;
  }
  if(is("System") && isn(1, ".") && isn(2, "out") && isn(3, ".")){
    tpos += 4;
    char *m = ident();
    n = mk(S_PRINT, t->line);
    if(!strcmp(m, "println")) n->newline = 1;
    else if(strcmp(m, "print")) die(t->line, "unknown System.out.%s", m);
    expect("(");
    if(!is(")")) n->a = parse_expr();
    expect(")"); expect(";");
    return n;
  }
  if(accept(";")) return mk(S_BLOCK, t->line);
  n = parse_simple();
  expect(";");
  return n;
}

static void
skip_throws(void)
{
  if(accept("throws")) do ident(); while(accept(","));
}

static void
parse_params(Method *m)
{
  expect("(");
  if(!is(")")) do {
    accept("final");
    Field *p = xcalloc(sizeof(Field));
    p->ty = parse_type();
    p->name = ident();
    vpush(&m->params, p);
  } while(accept(","));
  expect(")");
}

static void
parse_class(int isabstract)
{
  Class *c = xcalloc(sizeof(Class));
  c->line = peek()->line;
  c->isiface = accept("interface");
  if(!c->isiface) expect("class");
  c->isabstract = isabstract || c->isiface;
  c->name = ident();
  c->jname = c->name;
  if(findclass(c->name)) die(c->line, "duplicate class %s", c->name);
  c->supername = "Object";
  if(c->isiface){
    if(accept("extends")) do vpush(&c->ifnames, ident()); while(accept(","));
  } else {
    if(accept("extends")) c->supername = ident();
    if(accept("implements")) do vpush(&c->ifnames, ident()); while(accept(","));
  }
  vpush(&classes, c);
  expect("{");
  while(!accept("}")){
    int isstatic = 0, issync = 0, isvol = 0, isabs = 0;
    for(;;){
      if(accept("public") || accept("private") || accept("protected") || accept("final")) continue;
      if(accept("static")){ isstatic = 1; continue; }
      if(accept("synchronized")){ issync = 1; continue; }
      if(accept("volatile")){ isvol = 1; continue; }
      if(accept("abstract")){ isabs = 1; continue; }
      if(c->isiface && is("default")) die(peek()->line, "default methods are not supported");
      break;
    }
    Token *t = peek();
    if(t->kind == T_ID && !strcmp(t->text, c->name) && isn(1, "(")){
      if(c->isiface) die(t->line, "an interface has no constructors");
      next();
      Method *m = xcalloc(sizeof(Method));
      m->name = "<init>"; m->isctor = 1; m->owner = c; m->line = t->line;
      m->ret.k = TY_VOID;
      parse_params(m);
      skip_throws();
      m->body = parse_block();
      if(c->ctors.n) die(t->line, "only one constructor per class is supported");
      vpush(&c->ctors, m);
      continue;
    }
    Ty ty = parse_type();
    char *name = ident();
    if(is("(")){
      Method *m = xcalloc(sizeof(Method));
      m->name = name; m->ret = ty; m->isstatic = isstatic; m->issync = issync;
      m->owner = c; m->line = t->line;
      m->isabstract = isabs || c->isiface;
      parse_params(m);
      skip_throws();
      if(c->isiface && isstatic) die(t->line, "static interface methods are not supported");
      if(m->isabstract){
        if(!c->isabstract) die(t->line, "abstract method %s in non-abstract class %s", name, c->name);
        if(isstatic || issync) die(t->line, "abstract method %s cannot be static or synchronized", name);
        expect(";");
      } else m->body = parse_block();
      vpush(&c->methods, m);
    } else {
      if(c->isiface && isvol) die(t->line, "interface field %s cannot be volatile", name);
      for(;;){
        Field *f = xcalloc(sizeof(Field));
        f->name = name; f->ty = ty; f->isstatic = isstatic || c->isiface; f->isvolatile = isvol; f->owner = c;
        if(accept("=")) f->init = parse_expr();
        if(c->isiface && !f->init) die(t->line, "interface constant %s needs a value", name);
        vpush(&c->fields, f);
        if(!accept(",")) break;
        name = ident();
      }
      expect(";");
    }
  }
}

// ---------------------------------------------------------------- 打印和 main（check.py 把这一行以下的部分接到真正的 mjavac.c 后面，对照两边的输出）
// mjavac.c 的 main() 里读一个文件的循环。
static void
parse_file(void)
{
  while(peek()->kind != T_EOF){
    int isabs = 0;
    for(;;){
      if(accept("public") || accept("final")) continue;
      if(accept("abstract")){ isabs = 1; continue; }
      break;
    }
    if(is("import") || is("package")) die(peek()->line, "import/package are not supported");
    parse_class(isabs);
  }
}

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

static void
pad(int ind)
{
  for(int i = 0; i < ind; i++) printf("  ");
}

static void dump_stmt(Node *n, int ind);

// 可有可无的子语句（for 的初值和步进）：没有就打印一个 -
static void
dump_sub(const char *label, Node *n, int ind)
{
  pad(ind);
  printf("%s\n", label);
  if(n) dump_stmt(n, ind + 1);
  else { pad(ind + 1); printf("-\n"); }
}

// 语句一行一条，里面套着的语句缩进在下面。
static void
dump_stmt(Node *n, int ind)
{
  pad(ind);
  switch(n->kind){
  case S_BLOCK:
    printf("block\n");
    for(int i = 0; i < n->list.n; i++) dump_stmt(n->list.v[i], ind + 1);
    break;
  case S_VAR:
    printf("var "); dump_ty(&n->ty); printf(" %s", n->name);
    if(n->a){ printf(" = "); dump(n->a); }
    printf("\n");
    break;
  case S_ASSIGN:
    printf(n->num ? "assign(++/--) " : "assign "); dump(n->a); printf(" = "); dump(n->b); printf("\n");
    break;
  case S_EXPR: printf("expr "); dump(n->a); printf("\n"); break;
  case S_IF:
    printf("if "); dump(n->a); printf("\n");
    dump_stmt(n->b, ind + 1);
    if(n->c){ pad(ind); printf("else\n"); dump_stmt(n->c, ind + 1); }
    break;
  case S_WHILE: printf("while "); dump(n->a); printf("\n"); dump_stmt(n->b, ind + 1); break;
  case S_DOWHILE: printf("do-while "); dump(n->a); printf("\n"); dump_stmt(n->b, ind + 1); break;
  case S_FOR:
    printf("for\n");
    dump_sub("init", n->a, ind + 1);
    pad(ind + 1); printf("cond "); dump_opt(n->b); printf("\n");
    dump_sub("step", n->c, ind + 1);
    dump_sub("body", n->d, ind + 1);
    break;
  case S_RETURN:
    printf("return");
    if(n->a){ printf(" "); dump(n->a); }
    printf("\n");
    break;
  case S_SYNC: printf("synchronized "); dump(n->a); printf("\n"); dump_stmt(n->b, ind + 1); break;
  case S_TRY:
    printf("try\n");
    dump_stmt(n->a, ind + 1);
    for(int i = 0; i < n->list.n; i++){
      Node *c = n->list.v[i];
      pad(ind); printf("catch "); dump_ty(&c->ty); printf(" %s\n", c->name);
      dump_stmt(c->a, ind + 1);
    }
    if(n->c){ pad(ind); printf("finally\n"); dump_stmt(n->c, ind + 1); }
    break;
  case S_THROW: printf("throw "); dump(n->a); printf("\n"); break;
  case S_PRINT:
    printf(n->newline ? "println" : "print");
    if(n->a){ printf(" "); dump(n->a); }
    printf("\n");
    break;
  case S_SUPER: printf("super"); dump_list(&n->list); printf("\n"); break;
  case S_BREAK: printf("break\n"); break;
  case S_CONTINUE: printf("continue\n"); break;
  case S_SWITCH:
    printf("switch "); dump(n->a); printf("\n");
    for(int i = 0; i < n->list.n; i++){
      Node *c = n->list.v[i];
      if(c->kind != S_CASE){ dump_stmt(c, ind + 2); continue; }
      pad(ind + 1);
      if(c->newline) printf("default\n"); else printf("case %ld\n", c->num);
    }
    break;
  default: printf("(?%d)\n", n->kind); break;
  }
}

static void
dump_method(Method *m)
{
  printf("  %s", m->isctor ? "constructor" : "method");
  if(m->isstatic) printf(" static");
  if(m->issync) printf(" synchronized");
  if(m->isabstract) printf(" abstract");
  if(!m->isctor){ printf(" "); dump_ty(&m->ret); printf(" %s", m->name); }
  printf("(");
  for(int i = 0; i < m->params.n; i++){
    Field *p = m->params.v[i];
    if(i) printf(", ");
    dump_ty(&p->ty); printf(" %s", p->name);
  }
  printf(")\n");
  if(m->body) dump_stmt(m->body, 2);
}

static void
dump_class(Class *c)
{
  printf("%s %s", c->isiface ? "interface" : c->isabstract ? "abstract class" : "class", c->name);
  if(!c->isiface) printf(" extends %s", c->supername);
  for(int i = 0; i < c->ifnames.n; i++)
    printf("%s %s", i ? "," : c->isiface ? " extends" : " implements", (char *)c->ifnames.v[i]);
  printf("\n");
  for(int i = 0; i < c->fields.n; i++){
    Field *f = c->fields.v[i];
    printf("  field");
    if(f->isstatic) printf(" static");
    if(f->isvolatile) printf(" volatile");
    printf(" "); dump_ty(&f->ty); printf(" %s", f->name);
    if(f->init){ printf(" = "); dump(f->init); }
    printf("\n");
  }
  for(int i = 0; i < c->ctors.n; i++) dump_method(c->ctors.v[i]);
  for(int i = 0; i < c->methods.n; i++) dump_method(c->methods.v[i]);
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
  if(argc < 2){
    fprintf(stderr, "usage: 6-classes File.java ...\n");
    return 2;
  }
  for(int i = 1; i < argc; i++){
    srcname = argv[i];
    lex(readall(argv[i]));
    parse_file();
  }
  for(int i = 0; i < classes.n; i++) dump_class(classes.v[i]);
  return 0;
}
