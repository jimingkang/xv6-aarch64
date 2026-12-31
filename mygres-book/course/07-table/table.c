// 第 7 步：同一个文法，不写递归函数，改用一张表和一个栈。
//
// 递归下降把“看到这个记号该用哪条规则”写成了 if，把“还有哪些东西没读”放在
// C 的调用栈里。这里把两样都拿出来：规则是数据，选择是查表，栈是一个数组。
// 这就是 LL(1) 分析，一台只有一个状态的下推自动机。
//
// 文法是第 2 步的那一个，每种写法单独编号。表不是手填的：程序从规则算出
// FIRST 和 FOLLOW，再填表；哪个格子里有两条规则，文法就不是 LL(1) 的。
//
//   cc -o table table.c lexer.c
//   ./table                                               打印集合和分析表
//   ./table "UPDATE users SET age = age + 1 WHERE id = 1" 打印每一步的栈
#include <stdio.h>
#include <string.h>
#include "lexer.h"

// 终结符在前，非终结符在后。
enum {
  UPDATE, SET, WHERE, NAME, NUMBER, STRING, COMMA, EQUAL, PLUS, MINUS, STAR,
  SLASH, LEFT, RIGHT, END, NTERMINALS,
  stmt = NTERMINALS, sets, more, set, where, cond, expr, expr1, term, term1,
  factor, NSYMBOLS
};

static const char *names[NSYMBOLS] = {
  "UPDATE", "SET", "WHERE", "name", "number", "string", ",", "=", "+", "-",
  "*", "/", "(", ")", "$",
  "stmt", "sets", "more", "set", "where", "cond", "expr", "expr'", "term",
  "term'", "factor",
};

#define MAX_RIGHT 5

struct rule {
  int left;
  int n;                          // 右边有几个符号；0 就是“空”
  int right[MAX_RIGHT];
};

static struct rule rules[] = {
  { stmt,   5, { UPDATE, NAME, SET, sets, where } },   //  1
  { sets,   2, { set, more } },                        //  2
  { more,   3, { COMMA, set, more } },                 //  3
  { more,   0, { 0 } },                                   //  4
  { set,    3, { NAME, EQUAL, expr } },                //  5
  { where,  2, { WHERE, cond } },                      //  6
  { where,  0, { 0 } },                                   //  7
  { cond,   3, { expr, EQUAL, expr } },                //  8
  { expr,   2, { term, expr1 } },                      //  9
  { expr1,  3, { PLUS, term, expr1 } },                // 10
  { expr1,  3, { MINUS, term, expr1 } },               // 11
  { expr1,  0, { 0 } },                                   // 12
  { term,   2, { factor, term1 } },                    // 13
  { term1,  3, { STAR, factor, term1 } },              // 14
  { term1,  3, { SLASH, factor, term1 } },             // 15
  { term1,  0, { 0 } },                                   // 16
  { factor, 1, { NUMBER } },                           // 17
  { factor, 1, { NAME } },                             // 18
  { factor, 1, { STRING } },                           // 19
  { factor, 3, { LEFT, expr, RIGHT } },                // 20
};
#define NRULES ((int)(sizeof(rules) / sizeof(rules[0])))

// 集合是一个数，第 t 位表示终结符 t 在里面；EMPTY 这一位表示“能变成空”。
#define EMPTY (1U << NTERMINALS)

static unsigned first[NSYMBOLS], follow[NSYMBOLS];
static int table[NSYMBOLS][NTERMINALS];   // 规则的编号，从 1 数起；0：语法错误

// 一串符号的 FIRST：第一个符号的；它能变成空，再加上第二个的，依此类推。
static unsigned
first_of(int *symbols, int n)
{
  unsigned set = 0;
  for(int i = 0; i < n; i++){
    set |= first[symbols[i]] & ~EMPTY;
    if(!(first[symbols[i]] & EMPTY))
      return set;
  }
  return set | EMPTY;             // 全都能变成空，或者本来就是空的
}

static int
build(void)
{
  int changed, conflicts = 0;
  for(int t = 0; t < NTERMINALS; t++)
    first[t] = 1U << t;           // 终结符的 FIRST 只有它自己
  // 反复套用规则，直到没有集合再变大。
  do {
    changed = 0;
    for(int i = 0; i < NRULES; i++){
      struct rule *r = &rules[i];
      unsigned set = first[r->left] | first_of(r->right, r->n);
      changed |= set != first[r->left];
      first[r->left] = set;
    }
  } while(changed);
  follow[stmt] = 1U << END;
  do {
    changed = 0;
    for(int i = 0; i < NRULES; i++){
      struct rule *r = &rules[i];
      for(int j = 0; j < r->n; j++){
        int a = r->right[j];
        if(a < NTERMINALS)
          continue;
        // A 后面的那一串的 FIRST；那一串能变成空，再加上左边的 FOLLOW。
        unsigned rest = first_of(r->right + j + 1, r->n - j - 1);
        unsigned set = follow[a] | (rest & ~EMPTY);
        if(rest & EMPTY)
          set |= follow[r->left];
        changed |= set != follow[a];
        follow[a] = set;
      }
    }
  } while(changed);
  // 填表：右边的 FIRST 里的每个记号；右边能变成空，再加上左边的 FOLLOW 的。
  for(int i = 0; i < NRULES; i++){
    struct rule *r = &rules[i];
    unsigned set = first_of(r->right, r->n);
    if(set & EMPTY)
      set |= follow[r->left];
    for(int t = 0; t < NTERMINALS; t++){
      if(!(set & 1U << t))
        continue;
      if(table[r->left][t]){
        printf("冲突：%s 遇到 %s 时，规则 %d 和 %d 都可以\n", names[r->left],
               names[t], table[r->left][t], i + 1);
        conflicts++;
      }
      table[r->left][t] = i + 1;
    }
  }
  return conflicts;
}

static void
print_set(unsigned set)
{
  for(int t = 0; t <= NTERMINALS; t++)
    if(set & 1U << t)
      printf(" %s", t == NTERMINALS ? "空" : names[t]);
}

static void
print_tables(void)
{
  for(int i = 0; i < NRULES; i++){
    printf("%2d. %-6s ->", i + 1, names[rules[i].left]);
    for(int j = 0; j < rules[i].n; j++)
      printf(" %s", names[rules[i].right[j]]);
    printf("%s\n", rules[i].n ? "" : " 空");
  }
  printf("\n");
  for(int a = NTERMINALS; a < NSYMBOLS; a++){
    printf("FIRST(%s) =", names[a]);
    print_set(first[a]);
    printf("\n");
  }
  printf("\n");
  for(int a = NTERMINALS; a < NSYMBOLS; a++){
    printf("FOLLOW(%s) =", names[a]);
    print_set(follow[a]);
    printf("\n");
  }
  printf("\n%-7s", "");
  for(int t = 0; t < NTERMINALS; t++)
    printf("%7s", names[t]);
  printf("\n");
  for(int a = NTERMINALS; a < NSYMBOLS; a++){
    printf("%-7s", names[a]);
    for(int t = 0; t < NTERMINALS; t++)
      if(table[a][t])
        printf("%7d", table[a][t]);
      else
        printf("%7s", ".");
    printf("\n");
  }
}

// 记号变成终结符。词法分析不认识关键字，这里按名字的内容来分。
static int
terminal(struct token *t)
{
  static struct { int symbol, terminal; } symbols[] = {
    { ',', COMMA }, { '=', EQUAL }, { '+', PLUS }, { '-', MINUS },
    { '*', STAR }, { '/', SLASH }, { '(', LEFT }, { ')', RIGHT },
  };
  switch(t->kind){
  case T_END:
    return END;
  case T_NUMBER:
    return NUMBER;
  case T_STRING:
    return STRING;
  case T_NAME:
    if(!t->quoted && strcmp(t->text, "update") == 0)
      return UPDATE;
    if(!t->quoted && strcmp(t->text, "set") == 0)
      return SET;
    if(!t->quoted && strcmp(t->text, "where") == 0)
      return WHERE;
    return NAME;
  }
  for(unsigned i = 0; i < sizeof(symbols) / sizeof(symbols[0]); i++)
    if(t->symbol == symbols[i].symbol)
      return symbols[i].terminal;
  return -1;
}

// 分析器本身只有这一个循环。栈里是还要在输入里见到的符号，栈顶在数组末尾。
static int
parse(const char *sql)
{
  static int stack[256];
  struct lexer lx;
  int depth = 0, step = 1;
  lex_start(&lx, sql);
  if(lex_next(&lx) < 0)
    return -1;
  stack[depth++] = END;
  stack[depth++] = stmt;
  for(;;){
    int top = stack[depth - 1], a = terminal(&lx.token);
    printf("%3d  ", step++);
    for(int i = depth - 1; i >= 0; i--)
      printf("%s ", names[stack[i]]);
    printf("    | %s", a < 0 ? "?" : names[a]);
    if(a < 0 || depth + MAX_RIGHT > 256){
      printf("\n语法错误：在 \"%s\" 附近（第 %d 个字符）\n", lx.token.text,
             lx.token.position);
      return -1;
    }
    if(top == END && a == END){
      printf("    接受\n");
      return 0;
    }
    if(top < NTERMINALS){
      // 栈顶是终结符：必须和当前记号相同，然后两边各前进一步。
      if(top != a){
        printf("\n语法错误：在 \"%s\" 附近（第 %d 个字符），这里应该是 %s\n",
               lx.token.text, lx.token.position, names[top]);
        return -1;
      }
      printf("    匹配\n");
      depth--;
      if(lex_next(&lx) < 0)
        return -1;
      continue;
    }
    // 栈顶是非终结符：查表，弹出它，把规则的右边倒着压进去。
    int r = table[top][a];
    if(r == 0){
      printf("\n语法错误：在 \"%s\" 附近（第 %d 个字符），%s 不能这样开头\n",
             lx.token.text, lx.token.position, names[top]);
      return -1;
    }
    printf("    展开，规则 %d\n", r);
    depth--;
    for(int i = rules[r - 1].n - 1; i >= 0; i--)
      stack[depth++] = rules[r - 1].right[i];
  }
}

int
main(int argc, char **argv)
{
  if(build() > 0)
    return 1;
  if(argc == 2)
    return parse(argv[1]) < 0;
  print_tables();
  return 0;
}
