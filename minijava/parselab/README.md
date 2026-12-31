# parselab：同一套语句文法，四种分析方法

`javac/mjavac.c` 的语法分析是手写的递归下降。这个目录用别的方法把同一部分语言再分析一遍，看结果是否相同、各自要付出什么代价。`mjavac.c` 没有改动。

范围：`parse_stmt` 及以下的语句和表达式（块、`if/else`、`while`、`return`、声明、赋值、`+=`、`++`、调用；全部二元和一元运算、`?:`、`.`、`[]`、`new`）。不含 `for/do/switch/try/synchronized/throw`、字符串和字符常量。

```sh
sh run.sh
```

| 名字 | 方法 | 文件 |
|---|---|---|
| rd | 递归下降，mjavac 自己的 `lex()` 和 `parse_stmt()` | `rd_dump.c`（直接 `#include` mjavac.c） |
| ll1 | LL(1)：由 FIRST/FOLLOW 算出预测表，用一个符号栈代替函数调用 | `ll1.py` |
| lalr | SLR(1)、LR(1)、LALR(1) 三种表的构造，用 LALR 表分析 | `lr.py` |
| bison | bison 生成 LALR(1) 表（`yytable` 等），flex 生成词法的 DFA 表 | `stmt.y` `stmt.l` |

文法和语法树的文本格式在 `grammar.py`；`gen_tests.py` 生成随机语句；`tests.txt` 是手写的例子，`bad.txt` 是应当被拒绝的输入。

看一条语句的每一步：

```sh
python3 ll1.py -t 'x = a + b * 2;'
python3 lr.py  -t 'x = a + b * 2;'
../build/parselab/bison -d FILE
```

## 结果

`run.sh` 的输出（bison 2.3，flex 2.6.4）：

- 四种分析器对 `tests.txt` 的 61 条语句和 3000 条随机语句给出**完全相同**的语法树；`bad.txt` 的 14 行四者都拒绝。
- **照教科书写的文法 G0 两头都不行。**
  - LL(1)：10 个非终结符左递归，预测表有 118 格冲突。
  - SLR / LALR / LR(1)：除了 `else`，还有一个归约冲突——语句开头读到一个名字、下一个词是 `[` 时，不知道这个名字是类型（`int[] a;`）还是表达式（`a[i] = 1;`）。连 LR(1) 也解决不了，因为要再多看一个词（`]` 还是别的）。
- **改写以后都能用，只剩 `else` 归谁这一个冲突**（都按“归最近的 `if`”处理）。
  - 给 LR 用的 G1：加 3 条规则，名字后面跟 `[` 时先不归约。115 → 123 个状态。
  - 给 LL(1) 用的 GLL：62 条规则变成 99 条，18 个非终结符变成 47 个。

| 文法 | 方法 | 状态数 | 表格数 | 冲突 |
|---|---|---|---|---|
| G1 | SLR(1) | 123 | 1816 | 1（else） |
| G1 | LR(1) | 563 | 7448 | 2（else，出现在两个状态） |
| G1 | LALR(1) | 123 | 1810 | 1（else） |
| G1 | bison | 124 | `yytable` 224 项 | 1（else） |
| GLL | LL(1) | — | 551 | 1（else） |

bison 比 `lr.py` 多的 1 个状态是读完文件结束符以后的接受状态。bison 的表小得多，是因为它把每个状态最常见的动作抽成默认值（`yydefact`），其余的压进一维数组 `yytable`，用 `yycheck` 核对。

同一条语句 `if (i < n) sum = sum + a[i] * 2;`：递归下降 29 次函数调用，LL(1) 117 步，LALR(1) 74 步。

## 顺带发现

mjavac 的词法不区分关键字和名字，所以 `else x = 1;` 能通过它的语法分析：被当成“声明一个类型为 `else` 的变量 `x`”，到后面查类型时才报 `unknown class else`。表驱动的三种在语法分析阶段就拒绝了。

## 没有做的

- 只覆盖语句和表达式，没有接到 mjavac 里去生成 class 文件。
- 没有比较速度。
