// 语法分析用来看记号、读记号的小函数。第 3 步里它们在 parser.c 的开头，
// 从这一步起单独放一个文件。

extern struct lexer lx;

int syntax_error(void);           // 报告当前记号处的错误，返回 -1
int is_word(const char *word);
int accept_word(const char *word);   // 是这个关键字就读掉，返回 1；否则返回 0
int expect_word(const char *word);   // 必须是这个关键字；否则报错，返回 -1
int is_symbol(int symbol);
int accept_symbol(int symbol);
int expect_symbol(int symbol);
int parse_name(char *name);       // 读一个名字
