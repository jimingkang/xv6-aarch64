# mjavac 的词法分析和语法分析，一步一步做出来

`javac/mjavac.c` 是一个两千多行的单文件，词法分析、语法分析、类型检查、生成字节码都在里面，直接读不容易看出它是怎么长成这样的。这个目录把它的前半部分（第 94–687 行，词法分析和语法分析）拆成六步，每一步只加一件事。

拆法照的是 [my_java_compiler](https://github.com/jimingkang/my_java_compiler) 第 3 章的教学顺序：先做词法分析，再用六条规则做递归下降，再扩展到全部运算符，最后加上语句和声明。那边的规矩这里也照用：

- **每一步是一个能单独编译运行的文件。** 后一步是把前一步复制过来再加上新内容，所以任何一步都可以单独打开读。
- **相邻两步对比着看。** `diff 2-six-rules.c 3-precedence.c` 看到的就是这一步加了什么。
- **文中的输出都是实际运行的结果。**

和那边不同的地方有两点。第一，这里用 C，因为 mjavac 是 C 写的。第二，这里的终点不是一个新写的教学编译器，而是 mjavac 自己的代码：从第 4 步起，每个词法和语法分析的函数都和 `mjavac.c` 一字不差，第 6 步包含了 `mjavac.c` 的整个语法分析部分。这一点不是靠人眼保证的，`check.py` 会逐个函数去比。

## 六步一览

| 步 | 文件 | 行数 | 这一步加了什么 | 对应课程第 3 章 | 来自 `mjavac.c` |
|---|---|---|---|---|---|
| 1 | `1-lexer.c` | 118 | 词法分析：名字、数字、单个字符的符号 | `a-lexer` | `lex()` 的删减版 |
| 2 | `2-six-rules.c` | 230 | 六条规则，每条规则一个函数；建树并打印 | `b-recursive`、`c-loops` | 读词的小函数、`mk()` |
| 3 | `3-precedence.c` | 256 | 一张优先级表加一个函数，代替“每级一个函数”；一元运算 | `f-operators` 的优先级爬升 | `prec`、`parse_binary`、`parse_unary` |
| 4 | `4-expressions.c` | 414 | 完整的表达式：调用、取字段、下标、`new`、字符串、`?:` | `f-operators` 的其余部分 | 第 94–224、305–416 行 |
| 5 | `5-statements.c` | 708 | 语句：`if`、`while`、`for`、声明、赋值等 | `e-functions`、`g-c-subset` | 加上第 274–303、418–590 行 |
| 6 | `6-classes.c` | 901 | 类、字段、方法 | `e-functions` 的函数定义 | 加上第 226–260、592–687 行 |

每个文件开头的注释说明了这一步加了什么、哪些函数是原样拿来的、哪些是删减版。文件里用 `// ------ 和 mjavac.c 一字不差` 和 `// ------ 这一步新写的` 这样的横线把两种代码分开。新写的只有三类：打印树的函数、`main`，以及第 2 步的三个分析函数。

## 运行

```bash
make            # 编译六个程序到 build/
make check      # 再跑一遍下面“怎样知道它是对的”里的全部对照
```

每个程序都从标准输入读，也可以给文件名（第 6 步只接受文件名）。

## 第 1 步：词法分析

```bash
echo "1+2*(3+abc);" | build/1-lexer
```

```
  0  第 1 行  NUM  1
  1  第 1 行  OP   +
  2  第 1 行  NUM  2
  3  第 1 行  OP   *
  4  第 1 行  OP   (
  5  第 1 行  NUM  3
  6  第 1 行  OP   +
  7  第 1 行  ID   abc
  8  第 1 行  OP   )
  9  第 1 行  OP   ;
 10  第 2 行  EOF  <eof>
```

词法分析把一串字符切成一个个词，放进数组 `toks`。这一步的 `lex()` 是 `mjavac.c` 里那个函数的删减版：里面的每一行都是原样拿来的，只是暂时去掉了注释、字符串、字符常量和两个字符的符号，等后面用到时再加回来。

切词的办法是看当前这一个字符：字母开头就一直读到不是字母数字为止，数字开头就一直读到不是数字为止，其余的字符本身就是一个符号。整个过程没有任何地方需要记住前面读过什么，这是它和语法分析最大的区别。

mjavac 的词只有五种（`T_EOF`、`T_ID`、`T_NUM`、`T_STR`、`T_OP`），没有“关键字”这一种，`class`、`if`、`return` 都算名字。这个决定让词法分析很短，代价要到第 5 步才看得到。

## 第 2 步：六条规则

```bash
echo "1+2*3; (1+2)*3;" | build/2-six-rules
```

```
(bin + (num 1) (bin * (num 2) (num 3)))
  +
    1
    *
      2
      3
(bin * (bin + (num 1) (num 2)) (num 3))
  *
    +
      1
      2
    3
```

有了词以后，要把它们组成一棵树。每个表达式打印两遍：先是一行的写法，再是竖着画的树，越靠里的越先算。

教科书上的六条规则，把其中两条尾递归写成循环以后，只剩三个函数：

```
expr   -> term { + term }           parse_expr
term   -> factor { * factor }       parse_term
factor -> NUM | ID | ( expr )       parse_factor
```

规则右边出现谁，函数里就调用谁，这就是递归下降。`1+2*3` 里乘法先算，并不是因为哪里写着“乘法优先”，而是因为 `parse_expr` 调用 `parse_term`：乘法在更深的一层被组合起来，所以在树上更靠里。括号能改变先后，是因为 `parse_factor` 读到 `(` 以后回头去调用 `parse_expr`，括号里面是一个从头开始的完整表达式。

这一步为了读词，加了 `peek`、`next`、`is`、`accept`、`expect` 这几个小函数，它们和 `mjavac.c` 一字不差，后面所有的分析函数都靠它们：

```c
is("+")        // 当前这个词是不是 +（不读走）
accept("(")    // 是 ( 就读走并返回 1，否则返回 0
expect(")")    // 必须是 )，否则报错退出
```

这三个分析函数在 `mjavac.c` 里找不到，因为 mjavac 用的是下一步的办法。不过 `parse_factor` 的每一行都能在 mjavac 的 `parse_primary` 里找到。

这一步的文法只有 `+` 和 `*`，所以写减法会报错：

```bash
echo "1-2;" | build/2-six-rules
```

```
<stdin>:1: error: expected ';' but found '-'
```

## 第 3 步：优先级表

```bash
echo "a + b * c - d; a < b && c != d || !e;" | build/3-precedence
```

```
(bin - (bin + (name a) (bin * (name b) (name c))) (name d))
  -
    +
      a
      *
        b
        c
    d
(bin || (bin && (bin < (name a) (name b)) (bin != (name c) (name d))) (not (name e)))
  ||
    &&
      <
        a
        b
      !=
        c
        d
    !
      e
```

如果照第 2 步的写法继续加运算符，每一级优先级就要多一个函数。Java 的二元运算在 mjavac 里分六级，这六个函数会长得一模一样，只是认的运算符不同。所以这一步把它们合成一个函数加一张表，这正是 `mjavac.c` 的做法，下面三个函数从这一步起就是原样的了。

`prec()` 是那张表，给每个运算符一个级别：

| 级别 | 运算符 |
|---|---|
| 1 | `\|\|` |
| 2 | `&&` |
| 3 | `==` `!=` |
| 4 | `<` `<=` `>` `>=` |
| 5 | `+` `-` |
| 6 | `*` `/` `%` |

`parse_binary(minp)` 的意思是“这一层只管级别不低于 `minp` 的运算符”：

```c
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
```

读到一个运算符时，如果它的级别够，就读走它，再用 `parse_binary(p + 1)` 去读它的右边；如果不够，就把手里已经造好的树交还给外层。把它和第 2 步对起来看：第 2 步的 `parse_term` 相当于 `parse_binary(6)`，`parse_expr` 相当于 `parse_binary(5)`，原来写死在函数名里的层次现在变成了一个参数。

右边传的是 `p + 1` 而不是 `p`，所以同级的运算符不会被右边收走，而是留给这一层的循环。同级运算因此从左往右结合：

```bash
echo "a - b - c;" | build/3-precedence
```

```
(bin - (bin - (name a) (name b)) (name c))
  -
    -
      a
      b
    c
```

这一步还加了一层 `parse_unary`（`!` 和负号），它夹在 `parse_binary` 和 `parse_primary` 之间，所以一元运算比所有二元运算都先算。词法分析也跟着长了一点，要认 `==`、`<=`、`&&` 这些两个字符的符号。

第 2 步能接受的输入，这一步造出的树完全相同，`check.py` 会核对。

## 第 4 步：完整的表达式

```bash
echo 'c.add(2) + a[i] * 2; x > 0 ? x : -x; "sum = " + sum; new int[n + 1];' | build/4-expressions
```

```
(bin + (call add (name c) (num 2)) (bin * (index (name a) (name i)) (num 2)))
(cond (bin > (name x) (num 0)) (name x) (neg (name x)))
(bin + (str "sum = ") (name sum))
(newarr int (bin + (name n) (num 1)))
```

从这一步起，词法分析和表达式分析的每个函数都和 `mjavac.c` 一字不差。和第 3 步相比变了四处：

- `lex()` 换成完整版，加回了注释、字符串、字符常量和数字后面的 `L`。
- `Node` 换成完整版，表达式一共 15 种节点。
- `parse_primary()` 换成完整版。它先读一个最小的单位（数、字符串、括号、`true`/`false`/`null`/`this`、`new`、名字或调用），然后进入一个循环处理后面跟着的 `.名字`、`.名字(实参)` 和 `[下标]`。后缀是在循环里一个个接上去的，所以 `obj.field.next.val` 是从左往右结合的。
- `parse_expr()` 换成完整版，加了 `?:`。它的两个分支再调用 `parse_expr` 自己，所以 `a ? b : c ? d : e` 是从右往左结合的。

表达式的四层到这里就齐了，从外到里是：

```
parse_expr（?:） -> parse_binary（六级二元运算） -> parse_unary（! 和负号） -> parse_primary
```

括号、下标、实参里面又是完整的表达式，所以 `parse_primary` 和新加的 `parse_args` 会回过头去调用 `parse_expr`。表达式的递归就是从这里来的。

## 第 5 步：语句

```bash
echo 'int x = a + b * 2; if (x < a) x = f(b, x); else x = 0; return x;' | build/5-statements
```

```
var int x = (bin + (name a) (bin * (name b) (num 2)))
if (bin < (name x) (name a))
  assign (name x) = (call f - (name b) (name x))
else
  assign (name x) = (num 0)
return (name x)
```

表达式要解决的是“谁先算”，语句没有这个问题，它只需要判断“现在是哪一种语句”。所以这一步新加的函数都是同一个写法：先看开头的一两个词，定下是哪一种，然后按固定的顺序往下读。五个函数都和 `mjavac.c` 一字不差。

`parse_stmt()` 是一串 `if(accept("关键字"))`。一个词就能定下来的有 `if`、`while`、`for`、`return`、`do`、`switch`、`break`、`continue`、`synchronized`、`try`、`throw`，再加上 `{` 和 `;`。另外有两处要多看几个词：`super` 后面跟着 `(`，以及 `System . out .` 连着四个词。

都不是的话就交给 `parse_simple()`，它处理不以关键字开头的三种语句：局部变量声明、赋值和方法调用。这里有整个语法分析里最麻烦的一个判断，因为声明和表达式都以一个名字开头：

```bash
echo 'int[] a; a[i] = 1; Foo x; foo = 1;' | build/5-statements
```

```
var int[] a
assign (index (name a) (name i)) = (num 1)
var Foo x
assign (name foo) = (num 1)
```

`looks_like_decl()` 专门做这个判断，它往后多看几个词而不读走：连着两个名字是声明，一个名字后面跟着若干对 `[]` 再跟一个名字也是声明，其余都当作表达式。

第 1 步说过关键字也算名字，代价在这里出现了：

```bash
echo 'else x = 1;' | build/5-statements
```

```
var else x = (num 1)
```

这一句通过了语法分析，被当成“声明一个类型为 `else` 的变量 `x`”。真正的 mjavac 要到后面查类型时才报 `unknown class else`。

语句和表达式的接口只有 `parse_expr` 一个：凡是需要表达式的地方（条件、返回值、初值、赋值的两边）都调用它，反过来表达式从不调用语句。第 4 步的词法分析和六个表达式函数在这一步一行都没有动。

## 第 6 步：类、字段和方法

```bash
build/6-classes tests/Calc.java
```

```
class Calc extends Object
  field int base
  method int add(int x)
    block
      return (bin + (name base) (name x))
  method static void main(String[] args)
    block
      var Calc c = (new Calc)
      assign (field (name c) base) = (num 40)
      println (call add (name c) (num 2))
```

最后加上最外面的一层。`parse_class()` 先读类头，然后在一个循环里读一个个成员。每个成员先读走修饰词，再判断是哪一种：名字和类名相同而且后面是 `(`，就是构造方法；读完“类型 名字”之后是 `(`，就是方法；否则是字段。这又是“看开头的词选分支”，和语句那一层是同一个办法。

到这一步，`mjavac.c` 第 272–687 行的整个语法分析部分就原样在 `6-classes.c` 里了。`parse_file()` 是 `mjavac.c` 的 `main()` 里读一个文件的那个循环，原样拿出来放进了一个函数。

## 怎样知道它是对的

`make check` 做三种对照，下面是它的输出：

```
一、源码和 mjavac.c 对照
  1-lexer        一字不差的函数  2 个，删减版 1 个
  2-six-rules    一字不差的函数  3 个，删减版 2 个
  3-precedence   一字不差的函数  7 个，删减版 3 个
  4-expressions  一字不差的函数 13 个
  5-statements   一字不差的函数 18 个
  6-classes      一字不差的函数 22 个
  mjavac.c 第 272–687 行（整个语法分析部分）原样出现在 6-classes.c 里
二、相邻两步对照
  tests/exprs-2.txt：8 个表达式，2-six-rules、3-precedence、4-expressions 的树相同
  tests/exprs-3.txt：11 个表达式，3-precedence、4-expressions 的树相同
  37 个表达式写成 x = E; 以后，5-statements 里的表达式树和 4-expressions 的相同
  tests/stmts-5.txt：24 条语句放进一个方法以后，6-classes 的树和 5-statements 的相同
三、6-classes 和真正的 mjavac.c 对照
  8 个 .java 文件（examples/ 加 tests/Calc.java）：树完全相同，一共 1048 行
  tests/errors.txt 的 11 行：两边的退出码和出错信息相同（9 行被拒绝，2 行通过了语法分析）

全部一致（150 项）
```

第一种对照比的是源码。“一字不差”的函数要求全文相同；“删减版”的函数要求每一行都能在 `mjavac.c` 的同名函数里按顺序找到，只有为了把删掉的地方接上而改写的三行除外（它们列在 `check.py` 的 `SUBSET` 里）。

第二种对照比的是相邻两步：后一步对前一步能接受的输入，必须造出完全相同的树。这保证了每一步都只是“加”，没有悄悄改掉前面的行为。

第三种对照比的是终点。`check.py` 把 `mjavac.c` 原样 `#include` 进来，接上第 6 步的打印函数，编译成一个参照程序，再和 `6-classes` 比输出。`tests/errors.txt` 里通过了语法分析的那 2 行，就是上面说的 `else` 被当成类型名的情形。

`mjavac.c` 改了以后再跑一遍 `make check`，就知道这里的哪一步需要跟着改。

## 和课程的对应，以及还没有拆的部分

课程第 3 章在语法分析之后还有两段：`d-ir` 一边分析一边生成三地址码，`e-functions` 的后三步做符号表、类型检查和解释执行。它们对应的是 `mjavac.c` 第 689 行以后的部分：内置类的模型、查名字和类型、生成字节码、写 class 文件，一共一千七百多行。这一部分还没有拆成步骤。

另外两种分析方法（LL(1) 和 LR）对应课程的第 24–56 章，在 `../parselab/` 里用 mjavac 的语句文法做过试验。
