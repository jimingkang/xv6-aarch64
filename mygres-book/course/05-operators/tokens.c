#include <stdio.h>
#include <string.h>
#include "lexer.h"
#include "tokens.h"

struct lexer lx;

int
syntax_error(void)
{
  if(lx.failed)
    return -1;                    // 已经报过了
  if(lx.token.kind == T_END)
    printf("语法错误：语句没有写完\n");
  else
    printf("语法错误：在 \"%s\" 附近（第 %d 个字符）\n", lx.token.text,
           lx.token.position);
  lx.failed = 1;
  return -1;
}

int
is_word(const char *word)
{
  return lx.token.kind == T_NAME && !lx.token.quoted &&
         strcmp(lx.token.text, word) == 0;
}

int
accept_word(const char *word)
{
  if(!is_word(word))
    return 0;
  lex_next(&lx);
  return 1;
}

int
expect_word(const char *word)
{
  return accept_word(word) ? 0 : syntax_error();
}

int
is_symbol(int symbol)
{
  return lx.token.kind == T_SYMBOL && lx.token.symbol == symbol;
}

int
accept_symbol(int symbol)
{
  if(!is_symbol(symbol))
    return 0;
  lex_next(&lx);
  return 1;
}

int
expect_symbol(int symbol)
{
  return accept_symbol(symbol) ? 0 : syntax_error();
}

// 保留字：不加引号就不能当名字的词。
//
// 到第 4 步为止，UPDATE users SET age = WHERE id = 1 被读成“把 age 设成名叫
// where 的列”，错误要到后面才发现，位置也不对。现在 AND、OR、NOT 成了
// 运算符，a AND b 里的 and 更不能再是名字。写在双引号里的 "where" 是另一种
// 记号，仍然可以当名字。
static int
is_reserved(const char *word)
{
  static const char *words[] = { "and", "not", "or", "set", "update", "where" };
  for(unsigned i = 0; i < sizeof(words) / sizeof(words[0]); i++)
    if(strcmp(word, words[i]) == 0)
      return 1;
  return 0;
}

int
is_name(void)
{
  return lx.token.kind == T_NAME &&
         (lx.token.quoted || !is_reserved(lx.token.text));
}

int
parse_name(char *name)
{
  if(!is_name())
    return syntax_error();
  strcpy(name, lx.token.text);
  return lex_next(&lx);
}
