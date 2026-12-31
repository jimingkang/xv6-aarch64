#include <stdio.h>
#include <string.h>
#include "lexer.h"

static int
is_digit(int c)
{
  return c >= '0' && c <= '9';
}

// 大于 127 的字节是 UTF-8 编码的非英文字符，都算字母，所以中文可以当名字。
static int
is_name_start(int c)
{
  return (c >= 'a' && c <= 'z') || (c >= 'A' && c <= 'Z') || c == '_' || c > 127;
}

static int
lex_error(struct lexer *lx, const char *message)
{
  if(!lx->failed)
    printf("词法错误：%s（第 %d 个字符）\n", message, lx->token.position);
  lx->failed = 1;
  return -1;
}

// 空白和 -- 开头的注释不产生记号。
static void
skip_space(struct lexer *lx)
{
  for(;;){
    const char *p = lx->next;
    if(*p == ' ' || *p == '\t' || *p == '\n' || *p == '\r')
      lx->next++;
    else if(p[0] == '-' && p[1] == '-')
      while(*lx->next && *lx->next != '\n')
        lx->next++;
    else
      return;
  }
}

// 单引号里是字符串，双引号里是名字。引号本身写两遍：'it''s'。
static int
lex_quoted(struct lexer *lx)
{
  struct token *t = &lx->token;
  char quote = *lx->next;
  const char *p = lx->next + 1;
  int n = 0;
  for(;;){
    if(*p == 0)
      return lex_error(lx, "引号没有结束");
    if(*p == quote && *++p != quote)
      break;
    if(n == TEXT_MAX - 1)
      return lex_error(lx, "太长了");
    t->text[n++] = *p++;
  }
  t->text[n] = 0;
  t->kind = quote == '\'' ? T_STRING : T_NAME;
  t->quoted = 1;
  lx->next = p;
  return 0;
}

void
lex_start(struct lexer *lx, const char *sql)
{
  memset(lx, 0, sizeof(*lx));
  lx->start = lx->next = sql;
}

int
lex_next(struct lexer *lx)
{
  static struct { const char *text; int symbol; } pairs[] = {
    { "<>", T_NE }, { "!=", T_NE }, { "<=", T_LE }, { ">=", T_GE },
    { "||", T_CONCAT },
  };
  struct token *t = &lx->token;
  if(lx->failed)
    return -1;
  memset(t, 0, sizeof(*t));
  skip_space(lx);
  const unsigned char *p = (const unsigned char *)lx->next;
  int n = 0;
  t->position = (int)(lx->next - lx->start) + 1;
  if(*p == 0)
    return 0;                     // T_END
  if(*p == '\'' || *p == '"')
    return lex_quoted(lx);
  if(is_name_start(*p)){
    // 名字：字母开头，后面是字母和数字。不带引号的一律变成小写，
    // 所以 Users、USERS 和 users 是同一张表。
    t->kind = T_NAME;
    while(is_name_start(*p) || is_digit(*p)){
      if(n == TEXT_MAX - 1)
        return lex_error(lx, "太长了");
      t->text[n++] = *p >= 'A' && *p <= 'Z' ? *p + 32 : *p;
      p++;
    }
  } else if(is_digit(*p)){
    t->kind = T_NUMBER;
    while(is_digit(*p)){
      if(n == TEXT_MAX - 1)
        return lex_error(lx, "太长了");
      t->text[n++] = *p++;
    }
    if(is_name_start(*p))         // 1a 是错误，不是数字 1 加名字 a
      return lex_error(lx, "数字后面紧跟着字母");
  } else {
    // 其余的都是符号。先看是不是两个字符的。
    t->kind = T_SYMBOL;
    t->symbol = *p;
    n = 1;
    for(unsigned i = 0; i < sizeof(pairs) / sizeof(pairs[0]); i++)
      if(p[0] == (unsigned char)pairs[i].text[0] &&
         p[1] == (unsigned char)pairs[i].text[1]){
        t->symbol = pairs[i].symbol;
        n = 2;
      }
    memcpy(t->text, p, n);
    p += n;
  }
  t->text[n] = 0;
  lx->next = (const char *)p;
  return 0;
}

const char *
token_kind(int kind)
{
  static const char *names[] = { "结束", "名字", "数字", "字符串", "符号" };
  return names[kind];
}
