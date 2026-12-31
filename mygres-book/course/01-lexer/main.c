// 第 1 步：只做词法分析，把每个记号打印出来。
//
//   cc -o lexer main.c lexer.c
//   ./lexer "UPDATE users SET age = age + 1 WHERE id = 1"
#include <stdio.h>
#include "lexer.h"

int
main(int argc, char **argv)
{
  struct lexer lx;
  if(argc != 2){
    printf("用法：%s \"SQL\"\n", argv[0]);
    return 2;
  }
  lex_start(&lx, argv[1]);
  do {
    if(lex_next(&lx) < 0)
      return 1;
    printf("%3d %s %s\n", lx.token.position, token_kind(lx.token.kind),
           lx.token.text);
  } while(lx.token.kind != T_END);
  return 0;
}
