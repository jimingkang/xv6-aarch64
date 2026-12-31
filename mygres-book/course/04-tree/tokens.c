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

int
parse_name(char *name)
{
  if(lx.token.kind != T_NAME)
    return syntax_error();
  strcpy(name, lx.token.text);
  return lex_next(&lx);
}
