# SQL 编译器，一步一步写出来

mygres 的 SQL 编译器前端在 `user/mygres/parser/` 里，`scan.c`、`gram.c` 和 `analyze.c` 加起来两千一百多行。直接读它，看到的是最后的样子，看不到它为什么长成这样。这个目录把它重新写了一遍，分成十四步，每一步只加一样东西。前十一步是前端：从切记号开始，到手写的递归下降，到用 Bison 写规则，再到语义分析，第 11 步给做好的分析器加一个子句。后三步是后端，mygres 里对应的是 `optimizer/` 和 `executor/`：把表达式的树变成指令，给指令加上跳转，把整条 SELECT 变成计划树并执行出结果。

写法照的是 [my_java_compiler](https://github.com/jimingkang/my_java_compiler/) 的 `compiler-course`：每一步是一个单独的目录，自己就能编译和运行；后一步把前一步的文件原样复制过来，再加上新的内容。所以比较相邻两个目录，看到的正好是这一步加了什么。每一步为什么要加、加了以后输出有什么变化，写在 [代码演进.md](代码演进.md) 里。

| 目录 | 加了什么 | 运行以后看到什么 |
|---|---|---|
| `01-lexer` | 把文本切成记号 | 每个记号的位置、种类和内容 |
| `02-rules` | 递归下降，一条规则一个函数 | “合法”，或者错误的位置 |
| `03-loops` | 结尾的递归改成循环，核对记号的小函数 | 同上，代码短了三分之一 |
| `04-tree` | 把读到的东西记成语法树 | 加了括号的语句，看得出运算的先后 |
| `05-operators` | 十几个运算符：一级一个函数，和优先级爬升 | 两种写法，同样的树 |
| `06-statements` | 四种语句，IN、BETWEEN、IS NULL、函数，保留字 | 完整的手写分析器 |
| `07-table` | 同一个文法，用分析表和栈代替递归函数 | FIRST、FOLLOW、分析表，每一步的栈 |
| `08-bison` | 不写分析器，只写规则 | 和第 6 步一字不差的输出 |
| `09-names` | 系统表；表名和列名换成编号 | 列名后面多了 `#编号`；“列不存在” |
| `10-types` | 表达式的类型，未知类型的字面量，聚合函数的位置 | 每一项的类型；`'5'` 变成 5；类型错误 |
| `11-groupby` | 一个新的子句 GROUP BY，从保留字一直改到语义 | `GROUP BY` 一行；“既不在 GROUP BY 里，也不在聚合函数里” |
| `12-code` | 表达式的树后序遍历成栈指令；执行指令的小机器；表里有了数据 | 每个表达式的指令、栈最深多少；查询的结果 |
| `13-jumps` | AND、OR 的跳转和回填，NULL 时不能跳 | `JFALSE`、`JTRUE`；第 12 步除以零的语句能执行了 |
| `14-plan` | 计划树：Scan、Aggregate、Sort、Limit，一行一行地要 | 像 EXPLAIN 的计划；分组、排序、LIMIT 的结果 |

前六步是一条线，一步比一步接近真正的 `gram.c`。第 7 步回过头来说明前面那些函数在理论上是什么，第 8 步说明 PostgreSQL 为什么不这样写。第 9、10 步接在第 6 步的后面：它们复制的是第 6 步的手写分析器，在语法树上接着做语义分析，对应 `analyze.c`。第 11 步和前面不一样：前十步每一步只动一层，它加的是一个子句，于是保留字、语法、树、打印和语义每一层都要动一点，用来看清一个新功能要经过哪些地方。

第 12 到 14 步接在第 11 步的后面，前端的文件原样带着。这三步的思路照的是 `rpi3-java` 分支上 mjavac 的代码生成（`minijava/steps/` 的第 8 到 10 步）：后序遍历生成栈指令，跳转的目标先空着、回头再填，一边生成一边算出栈要多深。和 Java 不同的有两处，一处是 NULL 让跳转多了一种情况，另一处是 SQL 的语句不能直接翻译成指令，中间要先定下一棵计划树。需要说明的是，真正的 mygres 不生成指令，它每算一行都在树上重新求值（`executor/expr.c` 的 `evaluate()`）；第 12 步把这两种办法都写了出来，并核对它们的结果相同。

## 运行

只需要 C 编译器；第 8 步另外需要 `bison`，macOS 自带的 2.3 版就可以。每个源文件的开头都写着它自己怎样编译和运行，例如：

```bash
cd 03-loops && cc -o /tmp/loops parser.c lexer.c && /tmp/loops "UPDATE users SET age = age + 1 WHERE id = 1"
```

下面这条命令把十四步全部编译并运行一遍，同时核对各步之间应该相同的结果，最后一行是“全部通过”或者“有失败”。编译出来的程序放在 `/tmp/mygres-course`，不放在源码目录里。

```bash
sh check.sh
```

它核对十件事。第一，后面各步的 `lexer.c` 和第 1 步的完全相同，也就是说词法分析写好以后再没有改过。第二，第 2、3、7 步对同一批语句给出同样的“合法”或“非法”，这三步用的是同一个文法的三种写法。第三，第 5 步的两种表达式写法打印出同样的树。第四，第 6 步和第 8 步读同一个 `tests.sql`，输出一字不差，并且都拒绝 `errors.txt` 里的每一句。第五，语义分析只往树上添东西，不改它的形状：对 `analyze.sql` 里的语句，第 9 步的输出去掉列的编号就是第 6 步的输出，第 10 步的输出去掉类型就是第 9 步的输出。第六，`stages.txt` 里的每条错误语句都在它应该被发现的那一步被发现：词法和语法错误三个程序都报，名字的错误第 6 步发现不了而第 9、10 步报，类型的错误只有第 10 步报，要看数据才知道的错误三个程序都不报。第七，第 11 步只多认识一个子句：对没有 GROUP BY 的语句，它的输出和第 10 步一字不差，对 `stages.txt` 的结论也相同；`groupby.txt` 里的二十一条带 GROUP BY 的语句，第 10 步全部当作语法错误，第 11 步则接受该接受的，并在词法、语法、名字、类型、分组各自该报错的地方报错。第八，对 `run.sql` 里的语句，第 12、13 步执行指令得到的结果和在树上求值得到的相同。第九，`id <> 1 AND 10 / (id - 1) > 2` 这一句，第 12 步因为两边都算而除以零，第 13 步和在树上求值都得到 2、3、4。第十，第 14 步对 `run.sql` 的结果和第 13 步相同；机器上有 `sqlite3` 的话，再把同样的数据和语句交给它，`run.sql` 和 `plan.sql` 的结果必须和它的一字不差。分组、排序这些没有前一步可以对照，所以拿一个真正的数据库来对照。

## 和真正的分析器的关系

这里的代码是 `user/mygres/parser/` 的缩小版，函数的名字和结构都照着它，读完这里再读它，认得出每一个函数。下表是对应关系。

| 这里 | mygres | 差别 |
|---|---|---|
| `lexer.c` 的 `lex_next()` | `scan.c` 的 `scan_next()` | 没有 `$1`、小数、块注释、`::` |
| `tokens.c` 的 `accept_word()` 等 | `gram.c` 开头的同名函数 | 相同 |
| `tokens.c` 的 `is_reserved()` | `gram.c` 的 `is_reserved()` | 保留字少 |
| `06-statements/parser.c` 的 `parse_expr()` | `gram.c` 的 `parse_expr()` | 级别相同；没有 `CASE`、`CAST`、子查询 |
| `parse_membership()`、`parse_primary()` | 同名 | 同上 |
| `parse_select()` 等 | 同名 | 没有 JOIN、集合运算；GROUP BY 到第 11 步才有，没有 HAVING |
| `tree.h` 的 `struct expr` | `nodes.h` 的 `struct expr` | 用 `calloc`，不用 `palloc()` |
| `catalog.c` 的 `find_table()`、`find_column()` | `catalog/` 里读 `pg_class`、`pg_attribute` 的函数 | 表是写死的，没有 `CREATE TABLE` |
| `analyze.c` 的 `resolve()`、`decide()`、`assign()`、`expect_type()` | `analyze.c` 的同名函数 | 三种类型，互相不转换；一张表，没有子查询 |
| `resolve_binary()`、`resolve_function()`、`analyze_select()` 等 | 同名 | 第 10 步没有 GROUP BY，聚合函数的规则因此简单 |
| `11-groupby/analyze.c` 的 `same_expr()`、`check_grouped()` | `analyze.c` 的 `same_expr()`、`regroup()` | 只检查，不把匹配上的表达式换成“第几个分组项”的节点 |
| `12-code/eval.c` 的 `evaluate()` | `executor/expr.c` 的 `evaluate()` | 类型少；没有子查询、参数 |
| `codegen.c`、`vm.c` | 没有：mygres 不生成指令 | PostgreSQL 的 `execExpr.c`、`execExprInterp.c` 做的是这件事 |
| `14-plan/plan.c` 的 `make_plan()` | `optimizer/planner.c` 的 `plan_statement()` | 一张表，没有索引和连接，所以没有可选的 |
| `plan.c` 的 `next_row()` 等 | `executor/executor.c` 的 `next_row()`、`scan_row()`、`aggregate_next()`、`sort_next()`、`limit_next()` | 分组用一个一个地找，不用哈希表；排序用 `qsort` |
| `codegen.c` 里的 `OP_GROUP`、`OP_AGGREGATE` | `analyze.c` 的 `regroup()` 换上的 `E_GROUP`、`E_AGGREGATE` 节点 | 这里在生成指令时换，那里在语义分析时换 |

有两处是故意不同的。真正的分析器不调用 `malloc`，语法树的节点用 `palloc()` 从这条语句的内存上下文里分配，语句结束时一起释放，并且在 `new_expr()` 里限制树的深度；这里为了让代码短，直接用了 `calloc`，也不释放。真正的语义分析有十几种类型，`integer` 和 `numeric` 这样的类型之间会自动转换，要往树里插入转换节点；这里只有 `integer`、`text`、`boolean` 三种，互相不转换，所以树的形状不变。

书的第 20 章讲的是同一件事的另一面：那里解释原理，这里给出能运行的代码。§20.4 的 LL(1) 理论对应第 7 步，§20.5 的 Bison 对应第 8 步，那一节用的小例子在 `mygres-book/example/`；§20.7 的语义对应第 9、10、11 步。第 21 章的计划树和第 22 章的执行器对应第 14 步，第 22 章讲表达式求值的那一节对应第 12、13 步。
