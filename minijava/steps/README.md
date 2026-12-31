# mjavac 一步一步做出来：从词法分析到 class 文件

`javac/mjavac.c` 是一个两千多行的单文件，词法分析、语法分析、类型检查、生成字节码都在里面，直接读不容易看出它是怎么长成这样的。这个目录把它拆成十一步，每一步只加一件事。前六步做的是前半部分（词法分析和语法分析，`mjavac.c` 第 94–687 行），后五步做的是后半部分（查名字和类型、生成字节码、写 class 文件，第 689 行以后）。

拆法照的是 [my_java_compiler](https://github.com/jimingkang/my_java_compiler) 的教学顺序。前半部分对应课程第 3 章：先做词法分析，再用六条规则做递归下降，再扩展到全部运算符，最后加上语句和声明。后半部分对应课程第七部分“把 C 编译成 Java 字节码”（第 99–110 章）的顺序：先讲 JVM 的指令，然后是 return 和局部变量、参数传递、输出，再是数组和对象，最后是分支和循环。那边的规矩这里也照用：

- **每一步是一个能单独编译运行的文件。** 后一步是把前一步复制过来再加上新内容，所以任何一步都可以单独打开读。
- **相邻两步对比着看。** `diff 2-six-rules.c 3-precedence.c` 看到的就是这一步加了什么。
- **文中的输出都是实际运行的结果。**

和那边不同的地方有两点。第一，这里用 C，因为 mjavac 是 C 写的。第二，这里的终点不是一个新写的教学编译器，而是 mjavac 自己的代码：从第 4 步起，每个词法和语法分析的函数都和 `mjavac.c` 一字不差；从第 7 步起，文件里除了标着“临时”的几小块以外，每一行都是 `mjavac.c` 的原文，顺序也相同；第 11 步再加上 `switch`、`try` 和 `synchronized` 块，就是 `mjavac.c` 本身。这些都不是靠人眼保证的，`check.py` 会去比。

## 十一步一览

前半部分把源文件变成树：

| 步 | 文件 | 行数 | 这一步加了什么 | 对应课程第 3 章 | 来自 `mjavac.c` |
|---|---|---|---|---|---|
| 1 | `1-lexer.c` | 118 | 词法分析：名字、数字、单个字符的符号 | `a-lexer` | `lex()` 的删减版 |
| 2 | `2-six-rules.c` | 230 | 六条规则，每条规则一个函数；建树并打印 | `b-recursive`、`c-loops` | 读词的小函数、`mk()` |
| 3 | `3-precedence.c` | 256 | 一张优先级表加一个函数，代替“每级一个函数”；一元运算 | `f-operators` 的优先级爬升 | `prec`、`parse_binary`、`parse_unary` |
| 4 | `4-expressions.c` | 414 | 完整的表达式：调用、取字段、下标、`new`、字符串、`?:` | `f-operators` 的其余部分 | 第 94–224、305–416 行 |
| 5 | `5-statements.c` | 708 | 语句：`if`、`while`、`for`、声明、赋值等 | `e-functions`、`g-c-subset` | 加上第 274–303、418–590 行 |
| 6 | `6-classes.c` | 901 | 类、字段、方法 | `e-functions` 的函数定义 | 加上第 226–260、592–687 行 |

后半部分把树变成 class 文件。“`mjavac.c` 的行数”一栏说的是这一步里有 `mjavac.c` 那 2298 行（不算空行和开头的说明）中的多少行：

| 步 | 文件 | 行数 | 这一步加了什么 | 对应课程的章 | `mjavac.c` 的行数 | 这一步的测试程序 |
|---|---|---|---|---|---|---|
| 7 | `7-classfile.c` | 1258 | 写出 class 文件：常量池、字段表、方法表；方法体是空的 | 99、100 | 1126 | `tests/Point.java` |
| 8 | `8-arithmetic.c` | 1459 | 第一批字节码：常数、`+ - * / %`、`println`、`return` | 101、104 | 1308 | `tests/Seven.java` |
| 9 | `9-variables.c` | 1720 | 局部变量、参数、字段、赋值、方法调用 | 102、103 | 1565 | `tests/Vars.java` |
| 10 | `10-branches.c` | 1990 | 比较、`&& \|\| !`、`?:`、`if`、三种循环、`break`、`continue` | 108、109 | 1832 | `tests/Loops.java` |
| 11 | `11-objects.c` | 2167 | `new`、`this`、`对象.字段`、数组、字符串的 `+`、`super(...)`、`throw` | 105–107 | 2018 | `tests/Shapes.java` |
| | `../javac/mjavac.c` | 2478 | `switch`、`try/catch/finally`、`synchronized` 块 | | 2298 | `../examples/` |

每个文件开头的注释说明了这一步加了什么。前六步的文件里用 `// ------ 和 mjavac.c 一字不差` 和 `// ------ 这一步新写的` 这样的横线把两种代码分开，新写的只有三类：打印树的函数、`main`，以及第 2 步的三个分析函数。后五步的文件里没有新写的函数，只有夹在 `// >>> 临时` 和 `// <<< 临时` 之间的几小块（第 7 步 4 块，到第 11 步是 0 块），每一块都写明了哪一步会把它换成 `mjavac.c` 的原文。

## 运行

```bash
make            # 编译十一个程序到 build/，连同对照用的 mjavac 和 mjvm-host
make check      # 再跑一遍下面“怎样知道它是对的”里的全部对照
```

前五步的程序从标准输入读，也可以给文件名；第 6 步只接受文件名。第 7–11 步的用法和 mjavac 相同：`build/7-classfile -d 输出目录 文件.java`，输出目录要先建好。下面的例子都写到 `build/out`：

```bash
mkdir -p build/out
```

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

## 第 7 步：写出 class 文件

第 6 步结束时，内存里有一批 `Class`、`Field`、`Method` 结构，方法体是一棵棵树。从这一步开始把它们变成 Java 虚拟机能装载的 class 文件。这一步先不管方法体，只把文件的骨架写对：

```bash
build/7-classfile -d build/out tests/Point.java && javap -p -cp build/out Point
```

```
Compiled from "Point.java"
public class Point extends Base implements Drawable {
  public int x;
  public int y;
  public volatile boolean seen;
  public java.lang.String name;
  public int[] history;
  public Point next;
  public Point();
  public void draw();
  public void reset();
  public synchronized void moveTo(int, int, long);
  public static void main(java.lang.String[]);
}
```

`javap` 是 JDK 自带的工具，它能读懂这个文件，说明格式是对的。`tests/Point.java` 里有三个类，所以写出了三个文件。最小的那个只有 122 个字节，可以整个看一遍：

```bash
xxd build/out/Drawable.class
```

```
00000000: cafe babe 0000 0031 000a 0100 0844 7261  .......1.....Dra
00000010: 7761 626c 6507 0001 0100 106a 6176 612f  wable......java/
00000020: 6c61 6e67 2f4f 626a 6563 7407 0003 0100  lang/Object.....
00000030: 0443 6f64 6501 000a 536f 7572 6365 4669  .Code...SourceFi
00000040: 6c65 0100 0a50 6f69 6e74 2e6a 6176 6101  le...Point.java.
00000050: 0004 6472 6177 0100 0328 2956 0601 0002  ..draw...()V....
00000060: 0004 0000 0000 0001 0401 0008 0009 0000  ................
00000070: 0001 0006 0000 0002 0007                 ..........
```

这些字节就是 `write_class()` 从上到下依次写出来的，对照着源码读：

| 字节 | 含义 | `write_class()` 里的那一行 |
|---|---|---|
| `cafe babe` | 魔数 | `bput4(&out, 0xCAFEBABEL)` |
| `0000 0031` | 版本 49，也就是 Java 5，这个版本不要求 StackMapTable | `bput2(&out, 49)` |
| `000a` | 常量池有 9 项（写的是项数加 1） | `bput2(&out, ncp)` |
| `01 0008 "Drawable"` 到 `01 0003 "()V"` | 常量池的 9 项：7 个字符串（标记 `01`），2 个“类”（标记 `07`，内容是类名那个字符串的编号） | 那个 `for` 循环 |
| `0601` | 访问标志：public、interface、abstract | `c->isiface ? 0x0601 : …` |
| `0002` `0004` | 本类是常量池第 2 项，父类是第 4 项 | `this_idx`、`super_idx` |
| `0000` `0000` | 实现了 0 个接口，有 0 个字段 | |
| `0001` | 有 1 个方法 | `bput2(&out, mouts.n)` |
| `0401 0008 0009 0000` | 这个方法：public abstract，名字是第 8 项 `draw`，描述符是第 9 项 `()V`，没有 Code 属性 | `if(o->isabstract){ … }` |
| `0001 0006 00000002 0007` | 类的 1 个属性：`SourceFile`，长度 2，值是第 7 项 `Point.java` | 最后四行 |

class 文件里所有的名字都不直接写在用到的地方，而是放进常量池，用到的地方只写编号。所以这一步的大部分代码是常量池：`cp_utf8`、`cp_class`、`cp_field`、`cp_method` 各管一种条目，它们都经过 `cp_find_or_add`，保证同样的内容只放一次。

这一步还带进来三样东西，后面每一步都要用。第一样是内置类的模型（`add_builtins`）：`Object`、`String`、`Thread` 和各种异常没有源文件，编译器要自己知道它们有哪些方法。第二样是 `resolve` 和 `layout`：语法分析时类型只是一个名字，这里把名字换成指向 `Class` 结构的指针，顺便查出 `unknown class`。第三样是描述符（`desc_of`、`mdesc`）：class 文件用 `(IIJ)V` 这样的写法表示“三个参数 int、int、long，返回 void”。

方法体里有语句的程序，这一步还不能编译：

```bash
build/7-classfile -d build/out tests/Seven.java
```

```
tests/Seven.java:3: error: step 7 cannot compile statements yet
```

## 第 8 步：第一批字节码

第 2 步分析过 `1 + 2 * 3`，造出了一棵树。这一步把树变成指令，这个表达式终于可以运行了：

```bash
build/8-arithmetic -d build/out tests/Seven.java && java -cp build/out Seven | head -2
```

```
7
9
```

`tests/Seven.java` 的头两句是 `System.out.println(1 + 2 * 3)` 和 `System.out.println((1 + 2) * 3)`。看第一句编译成了什么：

```bash
javap -c -cp build/out Seven | sed -n '16,24p'
```

```
  public static void main(java.lang.String[]);
    Code:
         0: getstatic     #17                 // Field java/lang/System.out:Ljava/io/PrintStream;
         3: iconst_1
         4: iconst_2
         5: iconst_3
         6: imul
         7: iadd
         8: invokevirtual #23                 // Method java/io/PrintStream.println:(I)V
```

JVM 是一台栈式机器：`iconst_1` 把 1 压到操作数栈上，`imul` 从栈上取走两个数、把乘积压回去。所以生成表达式的代码只有一个规矩：先生成左边，再生成右边，最后写自己的运算指令。`gen_expr1()` 里二元运算的那几行就是这个规矩：

```c
    t = gen_expr(e->a);
    u = gen_expr(e->b);
    if(t.k != TY_INT || u.k != TY_INT) die(e->line, "operator %s needs ints (got %s, %s)", e->name, tyname(t), tyname(u));
    switch(e->name[0]){
    case '+': op(0x60, -1); break;
    case '-': op(0x64, -1); break;
    case '*': op(0x68, -1); break;
```

乘法先算，是因为它在树上更靠里，而树的形状是第 3 步的 `parse_binary` 定下的。生成代码时完全不用再管优先级，照着树走就行。

这几行里还能看到另外两件事。第一，`gen_expr` 的返回值是这个表达式的类型，用到的地方当场检查。mjavac 没有单独的“类型检查”那一遍，检查类型和生成代码是在同一次遍历里做的。第二，`op(0x60, -1)` 的第二个参数是“这条指令让操作数栈变深了多少”，`adj()` 一路累加并记下最大值，这个最大值要写进 class 文件（`max_stack`），虚拟机按它给每次调用分配空间。

这一步的语句只有三种：块、`return` 和 `System.out.print/println`。还没有变量，所以方法虽然能写出来，却没有办法调用：`tests/Seven.java` 里的 `answer()` 被编译成了 `bipush 6; bipush 7; imul; ireturn`，但要到下一步才有人能调用它。

## 第 9 步：变量和方法调用

```bash
build/9-variables -d build/out tests/Vars.java && java -cp build/out Vars | head -2
```

```
25
20
```

这一步加上名字。`tests/Vars.java` 里的 `sumOfSquares` 用到了参数、局部变量和调用：

```java
  static int sumOfSquares(int a, int b) {
    int s = square(a);
    s = s + square(b);
    return s;
  }
```

```bash
javap -p -c -cp build/out Vars | sed -n '25,36p'
```

```
  public static int sumOfSquares(int, int);
    Code:
         0: iload_0
         1: invokestatic  #19                 // Method square:(I)I
         4: istore_2
         5: iload_2
         6: iload_1
         7: invokestatic  #19                 // Method square:(I)I
        10: iadd
        11: istore_2
        12: iload_2
        13: ireturn
```

JVM 的每次方法调用有一组编了号的槽位，参数和局部变量都放在里面。`a` 是 0 号，`b` 是 1 号，`s` 是 2 号（实例方法的 0 号是 `this`，参数从 1 号开始）。名字和槽位的对应记在 `locals` 这张表里，它就是这个编译器的符号表：

- `addlocal()` 在声明的地方加一项，并分配下一个槽位；同一层里重名就报 `variable x is already defined`。
- `findlocal()` 从后往前找，所以里层的声明先被找到。
- `popscope()` 在一个块结束时，把这个块里声明的变量去掉。

一个名字不一定是局部变量。`gen_lvalue_prefix()` 的顺序是先查 `locals`，查不到再沿着父类链查字段（`findfield`），都没有才报 `unknown variable`。查到的结果分三种，读和写各用不同的指令：

| 名字是 | 读（`lv_load`） | 写（`lv_store`） |
|---|---|---|
| 局部变量或参数 | `iload` / `aload` | `istore` / `astore` |
| 静态字段 | `getstatic` | `putstatic` |
| 实例字段 | `aload_0`、`getfield` | `aload_0`、值、`putfield` |

调用的规矩和运算一样：先把实参依次压栈，再写一条调用指令，被调用的方法返回以后，返回值留在栈上。`gen_args()` 在压实参的同时检查个数和类型。`gen_call()` 在这一步就是完整的：静态方法用 `invokestatic`，实例方法用 `invokevirtual`，接口里的方法用 `invokeinterface`。

字段的初值也是这一步加的。静态字段的初值不属于任何方法，mjavac 为它们造一个名叫 `<clinit>` 的方法，虚拟机在第一次用到这个类时运行它：

```bash
javap -p -c -cp build/out Vars | sed -n '120,127p'
```

```
  public static {};
    Code:
         0: bipush        10
         2: putstatic     #22                 // Field total:I
         5: ldc           #66                 // String total
         7: putstatic     #48                 // Field label:Ljava/lang/String;
        10: return
}
```

实例字段的初值则放进构造方法，排在调用父类的构造方法之后。

## 第 10 步：跳转

```bash
build/10-branches -d build/out tests/Loops.java && java -cp build/out Loops | head -2
```

```
6765
21
```

这两行是 `fib(20)` 和 `gcd(1071, 462)`。字节码里没有 `if` 和 `while`，只有“条件成立就跳到某个地址”。看 `gcd`：

```java
  static int gcd(int a, int b) {
    while (b != 0) { int t = a % b; a = b; b = t; }
    return a;
  }
```

```bash
javap -c -cp build/out Loops | sed -n '27,42p'
```

```
  public static int gcd(int, int);
    Code:
         0: iload_1
         1: iconst_0
         2: if_icmpeq     16
         5: iload_0
         6: iload_1
         7: irem
         8: istore_2
         9: iload_1
        10: istore_0
        11: iload_2
        12: istore_1
        13: goto          0
        16: iload_0
        17: ireturn
```

这里有两处值得看。第一处，源码写的是 `b != 0`，指令却是 `if_icmpeq`（相等就跳）。这是因为 `gen_cond(e, f)` 的意思是“`e` 为假就跳到 `f`，为真就接着往下走”，所以生成的总是反过来的条件。循环体紧跟在条件后面，条件成立时不用跳。

第二处，编译器写下地址 2 的那条指令时，循环体还没有生成，它并不知道要跳到 16。办法是标号加回填，三个函数配合：

```c
int end = newlabel();          // 要一个标号，现在还不知道它在哪
gen_cond(cond, end);           // 里面调用 branch()：写下跳转指令，偏移先填 0，在 fixes[] 里记一笔
…生成循环体…
place(end);                    // 现在的地址就是 end
```

整个方法生成完以后，`gen_method()` 末尾的循环把 `fixes[]` 里记的每一笔补上真正的偏移。向后跳（地址 13 的 `goto 0`）用的是同一套办法，只是标号在写指令之前就已经放好了。

有了 `gen_cond`，其余的都是把它拼起来：

```
if (c) A else B   →   gen_cond(c, els); A; goto end; els: B; end:
while (c) A       →   top: gen_cond(c, end); A; goto top; end:
a && b            →   gen_cond(a, f); gen_cond(b, f)
```

`a && b` 的写法说明了为什么 `a` 为假时 `b` 不会被求值：第一个 `gen_cond` 已经跳走了。

`break` 和 `continue` 需要知道自己在哪个循环里。进入循环时，`gen_stmt` 往 `ctxs` 这个栈里压一项，里面记着两个标号（`break` 跳到哪、`continue` 跳到哪），出循环时弹掉。`break` 就是从栈顶往下找到最近的一个循环，跳到它记的标号。

## 第 11 步：对象、数组和字符串

```bash
build/11-objects -d build/out tests/Shapes.java && java -cp build/out Shapes
```

```
rect#1 area=12
square#2 area=25
rect#3 area=10
total area 47, made 3
25 16 9 4 101 
6
```

这一步加上所有和对象有关的东西，`tests/Shapes.java` 里有接口、抽象类、继承、数组和字符串拼接。到这一步，`gen_expr1` 和 `gen_method` 已经和 `mjavac.c` 一字不差。看其中一个类的构造方法和 `push`：

```java
class Stack {
  int[] items = new int[8];
  int n;
  void push(int v) {
    if (n == items.length) throw new RuntimeException("stack is full");
    items[n] = v;
    n++;
  }
```

```bash
javap -c -cp build/out Stack | sed -n '7,31p'
```

```
  public Stack();
    Code:
         0: aload_0
         1: invokespecial #11                 // Method java/lang/Object."<init>":()V
         4: aload_0
         5: bipush        8
         7: newarray       int
         9: putfield      #15                 // Field items:[I
        12: return

  public void push(int);
    Code:
         0: aload_0
         1: getfield      #19                 // Field n:I
         4: aload_0
         5: getfield      #15                 // Field items:[I
         8: arraylength
         9: if_icmpne     22
        12: new           #21                 // class java/lang/RuntimeException
        15: dup
        16: ldc           #23                 // String stack is full
        18: invokespecial #26                 // Method java/lang/RuntimeException."<init>":(Ljava/lang/String;)V
        21: athrow
        22: aload_0
        23: getfield      #15                 // Field items:[I
```

这段指令里有这一步加的四样东西：

- **构造方法。** 源码里没有写构造方法，`write_class` 补了一个空的。它先调用父类的构造方法（地址 0–1），然后是实例字段的初值（地址 4–9，上一步的 `gen_field_inits`）。如果构造方法的第一句是 `super(...)`，就照它写的实参去调用。
- **`new`。** 创建对象是固定的四步（地址 12–18）：`new` 分配一块还没有初始化的内存，`dup` 把它的引用复制一份，压实参，`invokespecial <init>` 用掉一份引用去运行构造方法，剩下的那一份就是表达式的值。
- **数组。** `new int[8]` 是 `newarray`，`items.length` 是 `arraylength`，`items[n] = v` 是先压数组、再压下标、再压值，最后一条 `iastore`。
- **`对象.字段`。** `gen_lvalue_prefix()` 到这一步是完整的，除了名字，还认 `e.f` 和 `e[i]`。它只负责把“前缀”（对象，或者数组和下标）压到栈上，读还是写由后面的 `lv_load` 或 `lv_store` 决定，所以 `a[i]` 出现在赋值号左边还是右边，用的是同一段代码。

字符串的 `+` 要多做一件事。`+` 两边都是 int 时是加法，有一边是字符串时是拼接，可是不先看两边的类型就不知道该生成哪一种。mjavac 的办法是“空跑”：`typeof_expr()` 把 `dry` 加 1 再调用 `gen_expr`，这时所有写指令的函数都不动笔，只有类型照常算出来返回。知道是拼接以后，`gen_concat()` 把一串 `+` 摊平，生成 `new StringBuilder`、对每一段调用一次 `append`、最后调用 `toString`。

## 从第 11 步到 mjavac.c

`mjavac.c` 比 `11-objects.c` 多 280 行（不算空行），是 12 个函数加上 `gen_stmt` 里的几处。它们做的是同一类事情，所以留在一起：

| 多出来的 | 做什么 | 函数 |
|---|---|---|
| `switch` | 把 case 的值排序，按 javac 的办法估算以后在 `tableswitch` 和 `lookupswitch` 里选一个 | `gen_switch`、`cmp_case`、`switch_target` |
| `try / catch / finally` | 往方法的异常表里加条目：“从地址 A 到 B 之间抛出某类异常，就跳到 H” | `gen_try`、`add_xentry`、`close_range`、`add_ranges`、`gen_finally` |
| `synchronized` 块 | `monitorenter`、`monitorexit`，再加一条接住所有异常的条目，保证出错时也能解锁 | `gen_sync` |
| 穿过上面两种块的 `return`、`break`、`continue` | 跳走之前先解锁、先运行 `finally` 块 | `gen_unwind`、`reopen`、`needs_cleanup` |

第 10 步为循环准备的 `ctxs` 栈在这里派上了更大的用场：`try` 和 `synchronized` 也往里面压一项，`return` 时从栈顶一路往下，遇到哪一种就做哪一种的清理。`11-objects.c` 遇到这几种语句会报 `bad statement`，所以 `../examples/` 里的 7 个程序它只能编译 1 个（`Figures.java`），其余 6 个要用 `mjavac.c`。

## 怎样知道它是对的

`make check` 做六种对照，前三种针对前半部分，后三种针对后半部分。下面是它的输出：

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
四、第 7–11 步的源码和 mjavac.c 对照
  7-classfile   mjavac.c 的 2298 行里有 1126 行，顺序相同；临时的块 4 个；完整的函数 43 个，删减版：gen_method
  8-arithmetic  mjavac.c 的 2298 行里有 1308 行，顺序相同；临时的块 5 个；完整的函数 52 个，删减版：ends_with_return、gen_expr1、gen_method、gen_stmt
  9-variables   mjavac.c 的 2298 行里有 1565 行，顺序相同；临时的块 3 个；完整的函数 67 个，删减版：ends_with_return、gen_expr1、gen_lvalue_prefix、gen_method、gen_stmt
  10-branches   mjavac.c 的 2298 行里有 1832 行，顺序相同；临时的块 1 个；完整的函数 75 个，删减版：gen_expr1、gen_lvalue_prefix、gen_method、gen_stmt
  11-objects    mjavac.c 的 2298 行里有 2018 行，顺序相同；临时的块 0 个；完整的函数 83 个，删减版：gen_stmt
  mjavac.c 有而 11-objects.c 没有的函数 12 个：switch_target、add_xentry、close_range、add_ranges、gen_finally、gen_unwind、reopen、needs_cleanup、gen_sync、gen_try、cmp_case、gen_switch
五、每一步写出的 class 文件和 mjavac 的逐字节对照
  tests/Point.java   3 个 class：第 7 步起字节相同
  tests/Seven.java   1 个 class：第 8 步起字节相同，前面的 1 步拒绝它
  tests/Vars.java    1 个 class：第 9 步起字节相同，前面的 2 步拒绝它
  tests/Loops.java   1 个 class：第 10 步起字节相同，前面的 3 步拒绝它
  tests/Shapes.java  6 个 class：第 11 步起字节相同，前面的 4 步拒绝它
  examples/ 和 tests/Calc.java 一共 8 个文件：11-objects 接受 2 个（Figures.java、Calc.java），字节相同；其余的用到 switch、try 或 synchronized 块，被拒绝
  tests/type-errors.txt 的 24 行：五步全都拒绝；11-objects 的出错信息和 mjavac 的相同
  一共逐字节比较了 38 个 class 文件
六、运行每一步自己写出的 class 文件
  7-classfile   Point   java 和 mjvm 的输出都和 tests/Point.expected 相同（0 行）
  8-arithmetic  Seven   java 和 mjvm 的输出都和 tests/Seven.expected 相同（9 行）
  9-variables   Vars    java 和 mjvm 的输出都和 tests/Vars.expected 相同（9 行）
  10-branches   Loops   java 和 mjvm 的输出都和 tests/Loops.expected 相同（9 行）
  11-objects    Shapes  java 和 mjvm 的输出都和 tests/Shapes.expected 相同（6 行）

全部一致（303 项）
```

第一种对照比的是前六步的源码。“一字不差”的函数要求全文相同；“删减版”的函数要求每一行都能在 `mjavac.c` 的同名函数里按顺序找到，只有为了把删掉的地方接上而改写的三行除外（它们列在 `check.py` 的 `SUBSET` 里）。

第二种对照比的是相邻两步：后一步对前一步能接受的输入，必须造出完全相同的树。这保证了每一步都只是“加”，没有悄悄改掉前面的行为。

第三种对照比的是前半部分的终点。`check.py` 把 `mjavac.c` 原样 `#include` 进来，接上第 6 步的打印函数，编译成一个参照程序，再和 `6-classes` 比输出。`tests/errors.txt` 里通过了语法分析的那 2 行，就是上面说的 `else` 被当成类型名的情形。

第四种对照比的是后五步的源码，办法比第一种更严：把每个文件里“临时”块以外的行全部取出来，要求它们按顺序都能在 `mjavac.c` 里找到，并且后一步包含前一步的每一行。输出里的“删减版”指的是这个函数在这一步还缺几个分支，例如 `gen_stmt` 直到第 11 步都没有 `switch`、`try` 和 `synchronized` 那几个 `case`。

第五种对照比的是结果。每一步对一个 `.java` 文件只有两种正确的反应：拒绝它，或者写出和 mjavac 逐字节相同的 class 文件。所以 `check.py` 把每个测试程序交给全部五步，核对每个程序恰好从它该在的那一步起被接受，并且接受它的每一步写出的文件都和 mjavac 的相同。`tests/type-errors.txt` 是 24 个有类型错误的程序，没有哪一步会让它们通过。

第六种对照是把写出来的 class 文件真的运行一遍，用 JDK 的 `java`（没装就跳过）和这个仓库自己的虚拟机 `mjvm` 各运行一次，输出要和 `tests/*.expected` 相同。那些 `.expected` 文件是用 JDK 的 javac 编译同一份源文件、再用 `java` 运行得到的，所以这一项同时说明 mjavac 的子集和 Java 的行为一致。

`mjavac.c` 改了以后再跑一遍 `make check`，就知道这里的哪一步需要跟着改。

## 和课程的对应

前半部分的顺序和课程第 3 章相同。课程第 3 章在语法分析之后还有两段：`d-ir` 一边分析一边生成三地址码，`e-functions` 的后三步做符号表、类型检查和解释执行。mjavac 没有三地址码这一层，它从树直接生成栈式机器的指令，所以这里没有对应 `d-ir` 的步骤；符号表和类型检查则分散在第 8、9 步里（`locals` 表、`gen_expr` 返回的类型）。

后半部分和课程第 99–110 章的顺序有一处不同：课程把数组和结构体放在分支和循环之前，这里把分支和循环（第 10 步）放在对象和数组（第 11 步）之前。原因是没有循环就写不出像样的数组程序，而且 mjavac 里和对象有关的代码最多，放在最后，前面几步可以短一些。

另外两种分析方法（LL(1) 和 LR）对应课程的第 24–56 章，在 `../parselab/` 里用 mjavac 的语句文法做过试验。
