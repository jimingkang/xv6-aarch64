// 第 7 步：class 文件——把分析出来的类写成虚拟机能装载的文件
//
// 用法：  mkdir -p build/out
//         build/7-classfile -d build/out tests/Point.java  &&  javap -p -c -cp build/out Point
//
// 第 6 步得到的是内存里的一批 Class、Field、Method 结构。这一步把它们写成 class 文件。
// 方法体里还不能有语句：每个方法只生成一条 return，构造方法只生成“调用父类的构造方法”再 return。
//
// 从这一步起，文件里的代码除了标着“临时”的几处，每一行都是 mjavac.c 的原文，顺序也和 mjavac.c 相同。
// 这一步用到的是这几段（行号是 mjavac.c 的）：
//
//   689–811    内置类：Object、String、Thread、各种异常。它们没有源文件，
//              编译器要自己知道它们有哪些方法，才能在后面检查调用对不对
//   813–964    resolve / layout：把源文件里写的类名换成指向 Class 结构的指针，找到父类和接口；
//              desc_of / mdesc：把类型写成 class 文件里的描述符，例如 int add(int) 是 (I)I
//   1011–1063  常量池：class 文件里所有的名字和常数都放在这张表里，别处只写表里的下标。
//              cp_find_or_add 保证同一项只放一次
//   1065–1222  生成字节码用的最少几样：存放字节码的 code、记录操作数栈深度的 adj、
//              写一条指令的 op / op2、给 this 和参数分配局部变量槽位的 addlocal
//   2223–2478  gen_method（删减版）、write_class、readfile、main。
//              write_class 和 main 是完整的，后面的步骤不会再改它们
//
// write_class 写文件的顺序就是 class 文件的结构：魔数和版本、常量池、类信息、字段表、方法表、属性。
// 每一部分的字节在书稿“class 文件的二进制结构”一节里逐个讲过。

#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <stdarg.h>
#include <ctype.h>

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

static char *
fmt(const char *f, ...)
{
  char buf[1024];
  va_list ap;
  va_start(ap, f);
  vsnprintf(buf, sizeof buf, f, ap);
  va_end(ap);
  return xstrdup(buf);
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

// ================================================================ built-in library model

static Class *cls_object, *cls_string, *cls_thread, *cls_throwable;

static Ty mkty(int k) { Ty t = {0}; t.k = k; return t; }
static Ty refty(Class *c) { Ty t = {0}; t.k = TY_REF; t.c = c; t.cname = c->name; return t; }

static Class *
builtin(const char *name, const char *jname, const char *super)
{
  Class *c = xcalloc(sizeof(Class));
  c->name = xstrdup(name);
  c->jname = xstrdup(jname);
  c->supername = super ? xstrdup(super) : 0;
  c->builtin = 1;
  vpush(&classes, c);
  return c;
}

// sig: "name(params)ret" using I Z J S(String) O(Object) T(Thread) V
static Ty
sigty(char ch)
{
  switch(ch){
  case 'I': return mkty(TY_INT);
  case 'Z': return mkty(TY_BOOL);
  case 'J': return mkty(TY_LONG);
  case 'V': return mkty(TY_VOID);
  case 'S': return refty(cls_string);
  case 'O': return refty(cls_object);
  case 'T': return refty(cls_thread);
  case 'R': return refty(findclass("Runnable"));
  }
  fprintf(stderr, "bad builtin sig\n");
  exit(1);
}

static void
bmethod(Class *c, const char *sig, int isstatic)
{
  Method *m = xcalloc(sizeof(Method));
  const char *p = strchr(sig, '(');
  m->name = strndup(sig, p - sig);
  m->owner = c;
  m->builtin = 1;
  m->isstatic = isstatic;
  for(p++; *p != ')'; p++){
    Field *f = xcalloc(sizeof(Field));
    f->ty = sigty(*p);
    vpush(&m->params, f);
  }
  m->ret = sigty(p[1]);
  if(!strcmp(m->name, "<init>")){ m->isctor = 1; vpush(&c->ctors, m); }
  else vpush(&c->methods, m);
}

static void
add_builtins(void)
{
  cls_object = builtin("Object", "java/lang/Object", 0);
  cls_string = builtin("String", "java/lang/String", "Object");
  cls_thread = builtin("Thread", "java/lang/Thread", "Object");
  Class *run = builtin("Runnable", "java/lang/Runnable", "Object");
  run->isiface = run->isabstract = 1;
  bmethod(run, "run()V", 0);
  ((Method *)run->methods.v[0])->isabstract = 1;
  vpush(&cls_thread->ifnames, "Runnable");
  bmethod(cls_object, "<init>()V", 0);
  bmethod(cls_object, "wait()V", 0);
  bmethod(cls_object, "wait(J)V", 0);
  bmethod(cls_object, "notify()V", 0);
  bmethod(cls_object, "notifyAll()V", 0);
  bmethod(cls_object, "toString()S", 0);
  bmethod(cls_object, "hashCode()I", 0);
  bmethod(cls_object, "equals(O)Z", 0);
  bmethod(cls_string, "length()I", 0);
  bmethod(cls_string, "charAt(I)I", 0);    // char, treated as int (see desc_of)
  bmethod(cls_thread, "<init>()V", 0);
  bmethod(cls_thread, "<init>(S)V", 0);
  bmethod(cls_thread, "<init>(R)V", 0);
  bmethod(cls_thread, "start()V", 0);
  bmethod(cls_thread, "run()V", 0);
  bmethod(cls_thread, "join()V", 0);
  bmethod(cls_thread, "join(J)V", 0);
  bmethod(cls_thread, "interrupt()V", 0);
  bmethod(cls_thread, "isInterrupted()Z", 0);
  bmethod(cls_thread, "interrupted()Z", 1);
  bmethod(cls_thread, "isAlive()Z", 0);
  bmethod(cls_thread, "getName()S", 0);
  bmethod(cls_thread, "setName(S)V", 0);
  bmethod(cls_thread, "currentThread()T", 1);
  bmethod(cls_thread, "yield()V", 1);
  bmethod(cls_thread, "sleep(J)V", 1);
  Class *math = builtin("Math", "java/lang/Math", "Object");
  bmethod(math, "abs(I)I", 1);
  bmethod(math, "max(II)I", 1);
  bmethod(math, "min(II)I", 1);
  Class *sys = builtin("System", "java/lang/System", "Object");
  bmethod(sys, "currentTimeMillis()J", 1);
  cls_throwable = builtin("Throwable", "java/lang/Throwable", "Object");
  bmethod(cls_throwable, "getMessage()S", 0);
  bmethod(cls_throwable, "printStackTrace()V", 0);
  static const char *exc[][2] = {
    {"Throwable", 0},
    {"Exception", "Throwable"}, {"Error", "Throwable"},
    {"RuntimeException", "Exception"}, {"InterruptedException", "Exception"},
    {"IllegalMonitorStateException", "RuntimeException"},
    {"IllegalStateException", "RuntimeException"},
    {"IllegalArgumentException", "RuntimeException"},
    {"IllegalThreadStateException", "IllegalArgumentException"},
    {"ArithmeticException", "RuntimeException"},
    {"NullPointerException", "RuntimeException"},
    {"ClassCastException", "RuntimeException"},
    {"UnsupportedOperationException", "RuntimeException"},
    {"IndexOutOfBoundsException", "RuntimeException"},
    {"ArrayIndexOutOfBoundsException", "IndexOutOfBoundsException"},
    {0, 0}};
  for(int i = 0; exc[i][0]; i++){
    Class *c = i == 0 ? cls_throwable : builtin(exc[i][0], fmt("java/lang/%s", exc[i][0]), exc[i][1]);
    bmethod(c, "<init>()V", 0);
    bmethod(c, "<init>(S)V", 0);
  }
}

// ================================================================ resolution

static Ty
resolve(Ty t, int line)
{
  if(t.k == TY_REF && !t.c){
    t.c = findclass(t.cname);
    if(!t.c) die(line, "unknown class %s", t.cname);
  }
  if(t.k == TY_ARRAY){
    Ty *e = xcalloc(sizeof(Ty));
    *e = resolve(*t.elem, line);
    t.elem = e;
  }
  return t;
}

static void
layout(Class *c)
{
  if(c->laid_out == 2) return;
  if(c->laid_out == 1) die(c->line, "cyclic inheritance involving %s", c->name);
  c->laid_out = 1;
  if(c->supername){
    c->super = findclass(c->supername);
    if(!c->super) die(c->line, "unknown superclass %s", c->supername);
    layout(c->super);
    if(c->super->isiface) die(c->line, "%s cannot extend interface %s (use implements)", c->name, c->supername);
  }
  for(int i = 0; i < c->ifnames.n; i++){
    Class *f = findclass(c->ifnames.v[i]);
    if(!f) die(c->line, "unknown interface %s", (char *)c->ifnames.v[i]);
    if(!f->isiface) die(c->line, "%s is not an interface", f->name);
    layout(f);
    vpush(&c->ifaces, f);
  }
  for(int i = 0; i < c->fields.n; i++){
    Field *f = c->fields.v[i];
    f->ty = resolve(f->ty, c->line);
  }
  Vec *lists[2] = { &c->methods, &c->ctors };
  for(int l = 0; l < 2; l++)
    for(int i = 0; i < lists[l]->n; i++){
      Method *m = lists[l]->v[i];
      m->ret = resolve(m->ret, m->line);
      for(int j = 0; j < m->params.n; j++){
        Field *p = m->params.v[j];
        p->ty = resolve(p->ty, m->line);
      }
      if(!c->builtin && l == 0)
        for(int j = 0; j < i; j++)
          if(!strcmp(((Method *)c->methods.v[j])->name, m->name))
            die(m->line, "overloading is not supported (%s.%s)", c->name, m->name);
    }
  c->laid_out = 2;
}

static char *mdesc(Method *m);

// every abstract method that `from` declares or inherits must have a
// concrete implementation, with the same descriptor, in c's class chain
static void
check_implements(Class *c, Class *from)
{
  for(int i = 0; i < from->methods.n; i++){
    Method *a = from->methods.v[i];
    if(!a->isabstract) continue;
    Method *impl = 0;
    for(Class *k = c; k && !impl; k = k->super)
      for(int j = 0; j < k->methods.n; j++){
        Method *m = k->methods.v[j];
        if(!strcmp(m->name, a->name)){ impl = m; break; }
      }
    if(!impl || impl->isabstract || impl->isstatic || strcmp(mdesc(impl), mdesc(a)))
      die(c->line, "%s does not implement %s.%s%s", c->name, from->name, a->name, mdesc(a));
  }
  for(int i = 0; i < from->ifaces.n; i++) check_implements(c, from->ifaces.v[i]);
  if(from->super) check_implements(c, from->super);
}

// descriptors
static char *
desc_of(Ty t)
{
  switch(t.k){
  case TY_VOID: return "V";
  case TY_INT: return "I";
  case TY_BOOL: return "Z";
  case TY_LONG: return "J";
  case TY_REF: return fmt("L%s;", t.c->jname);
  case TY_ARRAY: return fmt("[%s", desc_of(*t.elem));
  }
  return "?";
}

static char *
mdesc(Method *m)
{
  char buf[1024] = "(";
  for(int i = 0; i < m->params.n; i++) strcat(buf, desc_of(((Field *)m->params.v[i])->ty));
  strcat(buf, ")");
  if(m->builtin && !strcmp(m->name, "charAt")) strcat(buf, "C");
  else strcat(buf, desc_of(m->ret));
  return xstrdup(buf);
}

// ================================================================ constant pool & class writer

typedef struct { unsigned char *b; int n, cap; } Buf;
static void
bput(Buf *b, int v)
{
  if(b->n == b->cap){ b->cap = b->cap ? b->cap * 2 : 256; b->b = realloc(b->b, b->cap); }
  b->b[b->n++] = (unsigned char)v;
}
static void bput2(Buf *b, int v) { bput(b, v >> 8); bput(b, v); }
static void bput4(Buf *b, long v) { bput2(b, (int)(v >> 16)); bput2(b, (int)v); }
static void bputn(Buf *b, const void *p, int n) { for(int i = 0; i < n; i++) bput(b, ((unsigned char *)p)[i]); }

typedef struct { int tag; char *s; int slen; int a, b; long v; } CPE;
static CPE cpool[65536];
static int ncp;

static int
cp_find_or_add(CPE e)
{
  for(int i = 1; i < ncp; i++){
    CPE *x = &cpool[i];
    if(x->tag != e.tag) continue;
    if(e.tag == 1){ if(x->slen == e.slen && !memcmp(x->s, e.s, e.slen)) return i; }
    else if(x->a == e.a && x->b == e.b && x->v == e.v) return i;
  }
  if(ncp >= 65535){ fprintf(stderr, "constant pool overflow\n"); exit(1); }
  cpool[ncp] = e;
  return ncp++;
}
static int cp_utf8n(const char *s, int n) { CPE e = {1}; e.s = (char *)s; e.slen = n; return cp_find_or_add(e); }
static int cp_utf8(const char *s) { return cp_utf8n(s, strlen(s)); }
static int cp_class(const char *jn) { CPE e = {7}; e.a = cp_utf8(jn); return cp_find_or_add(e); }

static int cp_nat(const char *n, const char *d) { CPE e = {12}; e.a = cp_utf8(n); e.b = cp_utf8(d); return cp_find_or_add(e); }

static int cp_method(const char *c, const char *n, const char *d) { CPE e = {10}; e.a = cp_class(c); e.b = cp_nat(n, d); return cp_find_or_add(e); }

static void
put_utf8(Buf *o, const char *s, int n)
{
  // modified UTF-8: NUL is 0xC0 0x80; bytes >= 0x80 are passed through
  Buf t = {0};
  for(int i = 0; i < n; i++){
    if(s[i] == 0){ bput(&t, 0xC0); bput(&t, 0x80); }
    else bput(&t, s[i]);
  }
  bput2(o, t.n);
  bputn(o, t.b, t.n);
  free(t.b);
}

// ================================================================ bytecode generation

static Buf code;
static int depth, maxdepth, maxlocals, nextlocal;
static int dry;                    // >0: type inference only, emit nothing

typedef struct { int start, end, handler, type; } XE;
static XE xtab[1024];
static int nxtab;

static void
adj(int d)
{
  if(dry) return;
  depth += d;
  if(depth < 0){ fprintf(stderr, "internal: stack underflow\n"); exit(1); }
  if(depth > maxdepth) maxdepth = depth;
}

static void op(int o, int d) { if(dry) return; bput(&code, o); adj(d); }

static void op2(int o, int a, int d) { if(dry) return; bput(&code, o); bput2(&code, a); adj(d); }

static int
slots(Ty t)
{
  return t.k == TY_LONG ? 2 : t.k == TY_VOID ? 0 : 1;
}

static int
alloc_local(Ty t)
{
  int s = nextlocal;
  // loads and stores are emitted with a one-byte slot number (no `wide`)
  if(s > 255){ fprintf(stderr, "%s: error: too many local variables in one method\n", srcname); exit(1); }
  nextlocal += slots(t) ? slots(t) : 1;
  if(nextlocal > maxlocals) maxlocals = nextlocal;
  return s;
}

typedef struct Local { char *name; Ty ty; int slot; int depth; } Local;

static Class *curclass;
static Method *curmeth;

// >>> 临时（第 10 步换成 mjavac.c 的这一行，多一个 ctxs）
static Vec locals;
// <<< 临时

static int scope;

static Local *
findlocal(const char *name)
{
  for(int i = locals.n - 1; i >= 0; i--){
    Local *l = locals.v[i];
    if(!strcmp(l->name, name)) return l;
  }
  return 0;
}

static Local *
addlocal(const char *name, Ty t, int line)
{
  Local *l = findlocal(name);
  if(l && l->depth == scope) die(line, "variable %s is already defined", name);
  l = xcalloc(sizeof(Local));
  l->name = (char *)name; l->ty = t; l->slot = alloc_local(t); l->depth = scope;
  vpush(&locals, l);
  return l;
}

// ================================================================ methods & class files

typedef struct MOut { int flags; char *name, *desc; Buf code; int maxstack, maxlocals; XE *xt; int nxt; int isabstract; } MOut;

// >>> 临时（这一步只写 class 文件的骨架，方法体里还不能有语句；第 8 步去掉这个函数）
static void
no_code_yet(Class *c, Method *m)
{
  if(m->body && m->body->list.n) die(((Node *)m->body->list.v[0])->line, "step 7 cannot compile statements yet");
  for(int i = 0; i < c->fields.n; i++){
    Field *f = c->fields.v[i];
    if(f->init) die(f->init->line, "step 7 cannot compile field initializers yet");
  }
}
// <<< 临时

static MOut *
gen_method(Class *c, Method *m, int clinit)
{
  curclass = c;
  curmeth = m;
  if(m->isabstract){                             // no Code attribute
    MOut *o = xcalloc(sizeof(MOut));
    o->flags = 0x0001 | 0x0400;
    o->name = m->name; o->desc = mdesc(m); o->isabstract = 1;
    return o;
  }
  memset(&code, 0, sizeof code);
  depth = maxdepth = 0;
  nextlocal = maxlocals = 0;
  nxtab = 0;
  locals.n = 0;
  scope = 0;

  if(!m->isstatic) addlocal("this", refty(c), m->line);
  scope = 1;
  for(int i = 0; i < m->params.n; i++){
    Field *p = m->params.v[i];
    addlocal(p->name, p->ty, m->line);
  }

  if(m->isctor){
    Class *sc = c->super;
    op(0x2a, 1);
    // >>> 临时（第 11 步换成 mjavac.c 的写法：按实参挑选父类的构造方法）
    int found = !sc->ctors.n;                    // no constructor written: the implicit one
    for(int i = 0; i < sc->ctors.n; i++) if(!((Method *)sc->ctors.v[i])->params.n) found = 1;
    if(!found) die(m->line, "no constructor %s(...) with 0 argument(s)", sc->name);
    op2(0xb7, cp_method(sc->jname, "<init>", "()V"), -1);
    // <<< 临时
  }
  // >>> 临时（第 8 步换成 gen_stmt(body)）
  no_code_yet(c, m);
  // <<< 临时
  if(m->ret.k != TY_VOID && !m->isctor && !clinit) die(m->line, "missing return statement in %s", m->name);
  op(0xb1, 0);
  MOut *o = xcalloc(sizeof(MOut));
  o->flags = 0x0001 | (m->isstatic ? 0x0008 : 0) | (m->issync ? 0x0020 : 0);
  o->name = m->name;
  o->desc = mdesc(m);
  o->code = code;
  o->maxstack = maxdepth;
  o->maxlocals = maxlocals;
  o->nxt = nxtab;
  o->xt = xcalloc(sizeof(XE) * (nxtab + 1));
  memcpy(o->xt, xtab, sizeof(XE) * nxtab);
  return o;
}

static void
write_class(Class *c, const char *outdir)
{
  ncp = 1;
  Vec mouts = {0};
  int this_idx = cp_class(c->jname);
  int super_idx = cp_class(c->super->jname);
  int *iface_idx = xcalloc(sizeof(int) * (c->ifaces.n + 1));
  for(int i = 0; i < c->ifaces.n; i++) iface_idx[i] = cp_class(((Class *)c->ifaces.v[i])->jname);
  int code_idx = cp_utf8("Code");
  int src_idx = cp_utf8("SourceFile");
  const char *base = strrchr(srcname, '/') ? strrchr(srcname, '/') + 1 : srcname;
  int srcval_idx = cp_utf8(base);

  if(!c->ctors.n && !c->isiface){
    Method *m = xcalloc(sizeof(Method));
    m->name = "<init>"; m->isctor = 1; m->owner = c; m->line = c->line; m->ret.k = TY_VOID;
    m->body = mk(S_BLOCK, c->line);
    vpush(&c->ctors, m);
  }
  for(int i = 0; i < c->ctors.n; i++) vpush(&mouts, gen_method(c, c->ctors.v[i], 0));
  for(int i = 0; i < c->methods.n; i++) vpush(&mouts, gen_method(c, c->methods.v[i], 0));
  int has_static_init = 0;
  for(int i = 0; i < c->fields.n; i++){
    Field *f = c->fields.v[i];
    if(f->isstatic && f->init) has_static_init = 1;
  }
  if(has_static_init){
    Method *m = xcalloc(sizeof(Method));
    m->name = "<clinit>"; m->isstatic = 1; m->owner = c; m->line = c->line; m->ret.k = TY_VOID;
    vpush(&mouts, gen_method(c, m, 1));
  }
  // field name/descriptor entries
  int *fname = xcalloc(sizeof(int) * (c->fields.n + 1)), *fdesc = xcalloc(sizeof(int) * (c->fields.n + 1));
  for(int i = 0; i < c->fields.n; i++){
    Field *f = c->fields.v[i];
    fname[i] = cp_utf8(f->name);
    fdesc[i] = cp_utf8(desc_of(f->ty));
  }
  int *mname = xcalloc(sizeof(int) * (mouts.n + 1)), *mdsc = xcalloc(sizeof(int) * (mouts.n + 1));
  for(int i = 0; i < mouts.n; i++){
    MOut *o = mouts.v[i];
    mname[i] = cp_utf8(o->name);
    mdsc[i] = cp_utf8(o->desc);
  }

  Buf out = {0};
  bput4(&out, 0xCAFEBABEL);
  bput2(&out, 0);           // minor
  bput2(&out, 49);          // major: Java 5 (no StackMapTable required)
  bput2(&out, ncp);
  for(int i = 1; i < ncp; i++){
    CPE *e = &cpool[i];
    bput(&out, e->tag);
    switch(e->tag){
    case 1: put_utf8(&out, e->s, e->slen); break;
    case 3: bput4(&out, e->v); break;
    case 5: bput4(&out, e->v >> 32); bput4(&out, e->v); i++; break;
    case 7: case 8: bput2(&out, e->a); break;
    case 9: case 10: case 11: case 12: bput2(&out, e->a); bput2(&out, e->b); break;
    }
  }
  // PUBLIC | INTERFACE | ABSTRACT, or PUBLIC | SUPER [| ABSTRACT]
  bput2(&out, c->isiface ? 0x0601 : 0x0021 | (c->isabstract ? 0x0400 : 0));
  bput2(&out, this_idx);
  bput2(&out, super_idx);
  bput2(&out, c->ifaces.n);
  for(int i = 0; i < c->ifaces.n; i++) bput2(&out, iface_idx[i]);
  bput2(&out, c->fields.n);
  for(int i = 0; i < c->fields.n; i++){
    Field *f = c->fields.v[i];
    bput2(&out, 0x0001 | (f->isstatic ? 0x0008 : 0) | (f->isvolatile ? 0x0040 : 0) |
                (c->isiface ? 0x0010 : 0));
    bput2(&out, fname[i]);
    bput2(&out, fdesc[i]);
    bput2(&out, 0);
  }
  bput2(&out, mouts.n);
  for(int i = 0; i < mouts.n; i++){
    MOut *o = mouts.v[i];
    bput2(&out, o->flags);
    bput2(&out, mname[i]);
    bput2(&out, mdsc[i]);
    if(o->isabstract){ bput2(&out, 0); continue; }
    bput2(&out, 1);
    bput2(&out, code_idx);
    bput4(&out, 12 + o->code.n + 8 * o->nxt);
    bput2(&out, o->maxstack);
    bput2(&out, o->maxlocals);
    bput4(&out, o->code.n);
    bputn(&out, o->code.b, o->code.n);
    bput2(&out, o->nxt);
    for(int k = 0; k < o->nxt; k++){
      bput2(&out, o->xt[k].start); bput2(&out, o->xt[k].end);
      bput2(&out, o->xt[k].handler); bput2(&out, o->xt[k].type);
    }
    bput2(&out, 0);         // Code attributes
  }
  bput2(&out, 1);
  bput2(&out, src_idx);
  bput4(&out, 2);
  bput2(&out, srcval_idx);

  char *path = fmt("%s/%s.class", outdir, c->jname);
  FILE *f = fopen(path, "wb");
  if(!f){ perror(path); exit(1); }
  fwrite(out.b, 1, out.n, f);
  fclose(f);
}

static char *
readfile(const char *path)
{
  FILE *f = fopen(path, "rb");
  if(!f){ perror(path); exit(1); }
  fseek(f, 0, SEEK_END);
  long n = ftell(f);
  fseek(f, 0, SEEK_SET);
  char *s = xcalloc(n + 1);
  if(fread(s, 1, n, f) != (size_t)n){ perror(path); exit(1); }
  fclose(f);
  return s;
}

int
main(int argc, char **argv)
{
  const char *outdir = ".";
  int first = 1;
  if(argc > 2 && !strcmp(argv[1], "-d")){ outdir = argv[2]; first = 3; }
  if(first >= argc){
    fprintf(stderr, "usage: mjavac [-d outdir] File.java ...\n");
    return 2;
  }
  add_builtins();
  int nbuiltin = classes.n;
  // parse every file; remember which file each class came from
  const char **srcof = xcalloc(sizeof(char *) * 4096);
  for(int i = first; i < argc; i++){
    srcname = argv[i];
    lex(readfile(argv[i]));
    while(peek()->kind != T_EOF){
      int isabs = 0;
      for(;;){
        if(accept("public") || accept("final")) continue;
        if(accept("abstract")){ isabs = 1; continue; }
        break;
      }
      if(is("import") || is("package")) die(peek()->line, "import/package are not supported");
      int before = classes.n;
      parse_class(isabs);
      for(int k = before; k < classes.n; k++) srcof[k] = argv[i];
    }
  }
  for(int i = 0; i < classes.n; i++){
    srcname = srcof[i] ? srcof[i] : "<builtin>";
    layout(classes.v[i]);
  }
  for(int i = nbuiltin; i < classes.n; i++){
    Class *c = classes.v[i];
    srcname = srcof[i];
    if(!c->isabstract) check_implements(c, c);
  }
  for(int i = nbuiltin; i < classes.n; i++){
    srcname = srcof[i];
    write_class(classes.v[i], outdir);
  }
  return 0;
}
