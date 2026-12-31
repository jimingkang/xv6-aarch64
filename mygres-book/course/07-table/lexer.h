// 词法分析：把 SQL 文本切成记号。
//
// 这是 user/mygres/parser/scan.c 的简化版：去掉了参数 $1、小数和指数、
// 块注释、:: 等，留下的规则和它一样。

enum { T_END, T_NAME, T_NUMBER, T_STRING, T_SYMBOL };

// 两个字符的符号。一个字符的符号就用它自己的字符编码。
enum { T_NE = 256, T_LE, T_GE, T_CONCAT };

#define TEXT_MAX 64

struct token {
  int kind;
  int symbol;                     // T_SYMBOL：哪个符号
  int quoted;                     // T_NAME：写在双引号里，不会是关键字
  int position;                   // 在文本中是第几个字符，从 1 数起
  char text[TEXT_MAX];            // 名字（已变成小写）、数字、字符串的内容
};

struct lexer {
  const char *start;              // 整段文本
  const char *next;               // 还没读的部分
  struct token token;             // 当前记号：语法分析只看这一个
  int failed;                     // 出过错，后面不再报第二次
};

void lex_start(struct lexer *lx, const char *sql);
int lex_next(struct lexer *lx);   // 读下一个记号到 lx->token；出错返回 -1
const char *token_kind(int kind);
