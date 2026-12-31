// 第 1 步：词法分析——把字符切成词
//
// 用法：  echo "1+2*(3+abc);" | build/1-lexer
//         build/1-lexer File.java
//
// 这一步只有 mjavac.c 里的 lex() 函数，而且是它的删减版：只认名字、数字和单个字符的符号。
// 下面 lex() 里的每一行都是从 mjavac.c 的 lex() 原样拿来的，只是暂时去掉了四样东西：
// 注释、字符串、字符常量、两个字符的符号（== <= && ++ 等）。它们在第 3、第 4 步用到时再加回来。
//
// 切词只需要看当前这一个字符，再决定往哪个分支走：
//   字母开头      -> 一直读到不是字母数字为止，得到一个名字
//   数字开头      -> 一直读到不是数字为止，得到一个数
//   其他          -> 这一个字符本身就是一个符号
// 没有任何“记住前面读过什么”的地方，所以不需要栈。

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

// ---------------------------------------------------------------- 词：和 mjavac.c 一字不差
// ================================================================ lexer

enum { T_EOF, T_ID, T_NUM, T_STR, T_OP };
typedef struct { int kind; char *text; long num; int line; } Token;
static Token *toks;
static int ntoks, tpos;

// ---------------------------------------------------------------- lex()：mjavac.c 的删减版，见文件开头的说明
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

// ---------------------------------------------------------------- 这一步新写的：读输入，把词打印出来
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
  static const char *kind[] = { "EOF", "ID", "NUM", "STR", "OP" };
  srcname = argc > 1 ? argv[1] : "<stdin>";
  lex(readall(argc > 1 ? argv[1] : 0));
  for(int i = 0; i < ntoks; i++)
    printf("%3d  第 %d 行  %-3s  %s\n", i, toks[i].line, kind[toks[i].kind], toks[i].text);
  return 0;
}
