# mjavac 实现讲解：前端和后端

源码只有一个文件 [`javac/mjavac.c`](../javac/mjavac.c)（约 2400 行 C）。它把 Java 子集编译成 49.0 版（Java 5）的 class 文件，HotSpot 和 [`jvm/mjvm.c`](../jvm/mjvm.c) 都能运行。选 49.0 是因为不需要生成 `StackMapTable`。

```
 源码 *.java
   │  lex                          ┐
   ▼                               │
 Token 数组                        │ 前端：只关心“写了什么”
   │  parse_class / parse_stmt / parse_expr
   ▼                               │
 AST（Node）+ Class/Field/Method 表 │
   │  layout / check_implements    ┘
   ▼
 gen_method → gen_stmt / gen_expr / gen_cond   ┐ 后端：类型检查和字节码生成在同一遍里
   │  常量池、跳转回填、异常表                  │
   ▼                                           │
 write_class → *.class                         ┘
```

整个编译分三轮（见 `main`）：先解析**所有**源文件，再对所有类做 `layout`（解析继承和类型名），最后逐类生成 class。所以类之间可以任意前向引用。

---

## 一、前端

### 1.1 词法分析 `lex`

一次把整个文件切成 `Token` 数组。种类只有 5 个：`T_ID`、`T_NUM`、`T_STR`、`T_OP`、`T_EOF`。

- 关键字不单独分类，语法分析时按字符串比较（`accept("while")`）。
- 字符字面量直接变成 `T_NUM`，所以 `char` 在编译器里就是 `int`。
- 双字符运算符先匹配（`ops2` 表），再匹配单字符。
- 每个 Token 记行号，报错用 `die(line, ...)`，遇到第一个错误就退出。

因为是数组，向前看任意个 Token 很便宜：`peekn(n)`。

### 1.2 语法分析：递归下降

| 函数 | 处理 |
|---|---|
| `parse_class` | `class` / `interface`、`extends`、`implements`、字段、方法、构造函数 |
| `parse_stmt` | 各种语句 |
| `parse_simple` | 声明、赋值、`+=`、`++`、调用语句（`for` 头里也用它） |
| `parse_expr` | `?:` |
| `parse_binary` | 二元运算，按 `prec` 表做优先级爬升 |
| `parse_unary` / `parse_primary` | `!`、`-`、字面量、名字、`new`，以及后缀 `.m()`、`.f`、`[i]` |

两处需要多看几个 Token：

- **声明还是表达式**（`looks_like_decl`）：`Foo x` 或 `Foo[] x` 是声明。以 `new` 开头的一定是表达式；原来的代码漏了这一条，`new A();` 会被当成声明而报错。
- **`super(...)`** 和 **`System.out.println`** 直接按 Token 序列识别。

语法糖在这里就拆掉：`x += e` 变成 `S_ASSIGN(x, E_BIN(+, x, e))`，两处 `x` 是**同一个节点指针**，后端靠这一点识别“读改写”，让数组下标只求值一次。

### 1.3 AST 和符号表

`Node` 是一个通用结构：`kind`、四个子节点 `a b c d`、一个子节点列表 `list`。例如：

| 节点 | a | b | c | list |
|---|---|---|---|---|
| `S_IF` | 条件 | then | else | |
| `S_FOR` | 初始化 | 条件 | 步进（d 为循环体） | |
| `S_DOWHILE` | 条件 | 循环体 | | |
| `S_TRY` | try 块 | | finally 块 | catch 子句 |
| `S_SWITCH` | 选择值 | | | `S_CASE` 标号和语句混排 |

`S_CASE` 只是标号（`num` 是值，`newline = 1` 表示 `default`）。把标号和语句放在同一个列表里，贯穿（fall-through）就是自然行为。

类层面的信息在 `Class` / `Field` / `Method` 三个结构里。库类（`Object`、`String`、`Thread`、`Runnable`、异常类等）没有源码，由 `add_builtins` 用签名串直接构造，例如 `bmethod(cls_thread, "<init>(R)V", 0)`。

### 1.4 语义准备：`layout` 和 `check_implements`

`layout` 递归处理父类和接口，把类型名解析成 `Class *`，并检查循环继承、`extends` 了接口、`implements` 了类、方法重载（不支持）。

查找规则：

- `findmethod` / `findfield`：先沿**类链**找，再找各层实现的**接口**（递归超接口）。
- `subclass_of`：类链和接口图都算，所以赋值检查 `assignable` 对接口类型同样有效。
- `check_implements`：每个非抽象类，其继承到的所有抽象方法都要在类链里有同描述符的实例方法实现。

---

## 二、后端

### 2.1 总体做法

后端没有单独的类型检查遍，也没有中间表示。`gen_expr` 一边发字节码，一边**返回表达式的类型**。

有时需要先知道类型才能决定发什么指令，比如 `a + b` 是整数加还是字符串拼接。这时用 `typeof_expr`：它把全局变量 `dry` 加一，让同一个 `gen_expr` 只推类型、不输出。

空跑的结果记在节点上（`Node.mty`、`Node.mepoch`）：`gen_expr` 是一层薄包装，真正的生成在 `gen_expr1` 里。最外层的 `gen_expr` 每进入一次，`exprepoch` 加一；空跑时遇到本轮已经算过的节点，直接返回记下的类型。表达式内部不会声明变量，所以一轮之内节点的类型不会变。

没有这层记忆时，`a + b + c + …` 的每一层都要把左边推两遍类型（`typeof_expr` 一遍，空跑的 `gen_expr` 又一遍），工作量每多一项翻一倍：26 项的整数连加要编译 2 秒，40 项就要几个小时。嵌套的 `new A(new A(…))`（`pick_ctor` 先推实参类型）和 `x.length` 也是同样的写法。现在都是每个节点每轮只推一次。

每个方法的生成状态是几个全局量：

| 变量 | 含义 |
|---|---|
| `code` | 字节码缓冲 |
| `depth` / `maxdepth` | 当前和最大操作数栈深度，每条指令用 `adj(d)` 记账，得到 `max_stack` |
| `nextlocal` / `maxlocals` | 局部变量槽分配，`long` 占两个。编译器自己的临时槽（finally 副本里的变量、返回值暂存、锁和异常对象）用完回收，普通作用域里的变量不回收。只发单字节槽号，超过 255 报错 |
| `locals` + `scope` | 可见变量表，离开作用域时 `popscope` 弹出 |
| `ctxs` | 上下文栈：循环、switch、synchronized、try |
| `xtab` | 异常表 |
| `labelpos` / `fixes` | 标号位置和待回填的跳转 |

### 2.2 常量池

`cp_find_or_add` 做去重（线性查找）。`cp_class`、`cp_method`、`cp_imethod`、`cp_field`、`cp_string`、`cp_int` 都建立在它上面。`InterfaceMethodref`（tag 11）和 `Methodref`（tag 10）是两种不同的项。

### 2.3 跳转和回填

向前跳时目标还不知道，所以先 `newlabel()`，发指令时在 `fixes` 里记一笔，目标处 `place(label)`，方法结束时统一回填。偏移相对**指令起始**地址。普通跳转是 2 字节；switch 里的偏移是 4 字节（`wide = 1`）。

条件有专门的生成函数 `gen_cond(e, f)`：**e 为假时跳到 f，为真时顺序往下走**。`&&`、`||`、`!` 因此天然短路，不用先算出布尔值。`do { } while (c)` 需要“为真时往回跳”，直接对 `!c` 调 `gen_cond`。

字面量 `true` / `false` 不生成测试指令。否则 `while (true)` 会留下一条跳到代码末尾之后的 `ifeq`，HotSpot 会以 `VerifyError` 拒绝。同理，`do` 的循环体走不到条件处时（以 `return` / `throw` 结束且没有 `continue`），条件只做类型检查。

`labelpos` / `fixes` 各有 100000 项，方法代码上限 65535 字节，超出时报 `method too large`。

### 2.4 方法调用

| 情况 | 指令 |
|---|---|
| 静态方法 | `invokestatic` |
| 构造函数、`super(...)` | `invokespecial` |
| 类里声明的实例方法 | `invokevirtual` |
| 接口里声明的方法 | `invokeinterface`，后跟“参数槽数（含接收者）”和一个 0 |

选择在 `emit_invoke` 里按方法的声明者决定：

```
invokeinterface #30,  1           // InterfaceMethod Figure.area:()I
```

和 javac 有一处不同：抽象类里调用一个只在接口中声明的方法时，javac 发 `invokevirtual 抽象类.方法`，mjavac 发 `invokeinterface 接口.方法`。两者都合法。

### 2.5 `switch`：`tableswitch` 还是 `lookupswitch`

`gen_switch` 先收集并排序所有 case 值，再用和 javac 相同的代价估计二选一：

```
table  = 4 + (hi - lo + 1) + 3 * 3      // 空间 + 3 × 时间
lookup = 3 + 2n + 3n
用 tableswitch 当且仅当 n > 0 且 table <= lookup
```

稠密值（`case 0,1,2,3,5`）得到跳转表，缺的 4 指向 `default`：

```
 1: tableswitch   { // 0 to 5
               0: 40
               1: 43
               2: 46
               3: 46
               4: 52
               5: 49
         default: 52 }
```

稀疏值得到按键排序的查找表：

```
 3: lookupswitch  { // 4
              -7: 47
              97: 53
            1000: 44
          100000: 59
         default: 64 }
```

两种指令的操作数都要按方法起始地址 4 字节对齐，所以操作码后有 0–3 个填充字节。

`switch` 在 `ctxs` 里压 `CTX_SWITCH`：`break` 认它，`continue` 跳过它去找外层循环。

### 2.6 `try / finally`

JVM 没有“finally 指令”。做法和现代 javac 一样：**把 finally 块复制到每一条离开路径上**。

对下面的方法：

```java
static int ret() {
    int v = 1;
    try { return v; }
    finally { v = 2; log += v; }
}
```

mjavac 生成（指令和异常表与 `javac --release 8` 一致，只有常量池编号不同）：

```
 0: iconst_1
 1: istore_0
 2: iload_0
 3: istore_1          // 返回值先暂存
 4: iconst_2          // ┐ finally 的第 1 份副本（return 路径）
 5: istore_0          // │
 6: getstatic log     // │
 9: iload_0           // │
10: iadd              // │
11: putstatic log     // ┘
14: iload_1
15: ireturn           // 返回的是旧值 1
16: astore_2          // 异常路径
17: iconst_2          // ┐ finally 的第 2 份副本
    ...               // ┘
27: aload_2
28: athrow            // 原样重抛
Exception table:
   from    to  target type
       2     4    16   any
```

注意异常表只覆盖 `[2, 4)`，**finally 副本不在保护范围内**。否则 finally 自己抛异常时会再进一次 finally。

实现分四步：

1. **区间管理**。每个 try / synchronized 上下文保存一个“当前打开的区间起点” `seg` 和已关闭区间列表。`close_range` 关闭区间，`reopen` 在 `return`/`break`/`continue` 指令之后重新打开。所以一个 try 可能对应多条异常表记录。
2. **离开时清理**。`gen_unwind(upto)` 从内到外走 `ctxs`：synchronized 发 `monitorexit`，try 先关区间再内联 finally。
3. **在正确的环境里编译副本**。`gen_finally(i)` 暂时把 `ctxs` 和 `locals` 截断到 try 语句外面的状态。这样 finally 里的名字不会错误地绑定到 try 块内的局部变量，finally 里的 `return` 也只清理更外层。
4. **异常表顺序**。JVM 按表顺序匹配，所以先写各 `catch`（只覆盖 try 块），再写 `any`（覆盖 try 块和所有 catch 块）。内层语句的记录先生成，自然排在前面。

finally 里如果有 `return` 或 `throw`，它会覆盖原来的返回值或异常，后面发出的指令成为不可达代码。49.0 版的校验接受这种情况。

代价是代码膨胀：finally 有几个出口就复制几份。各份副本里声明的变量复用同一批槽位。

### 2.7 `synchronized`

`gen_sync` 照 javac 的固定形状生成，细节见 [README 第 2 节](../README.md)。它和 finally 共用同一套区间管理，所以 `synchronized` 里嵌 `try/finally` 再 `return` 时顺序是：finally（仍持有锁）→ `monitorexit` → 返回。

### 2.8 “语句会不会正常结束” `ends_with_return`

用来决定要不要补 `goto`、要不要在方法末尾补 `return`、非 void 方法是否缺返回。认得的情况：`return`、`throw`、两个分支都结束的 `if`、`try`、带 `default` 且无 `break` 的 `switch`、无 `break` 的 `for(;;)` / `while(true)`、无 `break` 的 `do-while`（条件是 `true`，或循环体必定结束且没有 `continue`）。它是保守近似，不是 JLS 的完整可达性分析。

### 2.9 写 class 文件

`write_class` 先生成所有方法（这会往常量池里加项），最后按规范顺序写出：魔数、版本、常量池、访问标志、this/super、接口表、字段、方法（带 `Code` 属性和异常表）、`SourceFile`。

| 种类 | access_flags | 说明 |
|---|---|---|
| 普通类 | `0x0021` | `PUBLIC SUPER` |
| 抽象类 | `0x0421` | 加 `ABSTRACT` |
| 接口 | `0x0601` | `PUBLIC INTERFACE ABSTRACT`，没有构造函数 |
| 抽象方法 | `0x0401` | 没有 `Code` 属性 |
| 接口常量 | `0x0019` | `PUBLIC STATIC FINAL`，在 `<clinit>` 里赋值；声明 `volatile` 是编译错误 |

---

## 三、JVM 侧配套修改

为了让接口继承在 mjvm 上正确工作（包括运行真 javac 编出的 class），[`jvm/mjvm.c`](../jvm/mjvm.c) 改了四处：

- `resolve_method`：类链里找不到时到超接口里找（`find_iface_method`）。
- `invokevirtual` 指向接口方法时，按名字和描述符在接收者类里查找，不用 vtable 下标。
- `instance_of`：递归检查超接口（`iface_extends`）。
- 内置的 `java/lang/Runnable` 声明抽象方法 `run()V`，`r.run()` 这样经接口的直接调用才能解析。

---

## 四、多线程：超时等待和中断

线程创建、对象头锁字和 ObjectMonitor 的基础实现见 [README 第 3 节](../README.md)。这里讲新增部分。

### 4.1 编译器侧

这些都是库方法，编译器只需要认得它们。`wait` 和 `join` 各有两个版本，而 mjavac 对用户类不支持重载，所以用 `by_arity` 只在库方法里按参数个数挑选。`join(30)` 里的 `int` 实参会自动加 `i2l`。

### 4.2 每个线程新增的状态

| 字段 | 含义 |
|---|---|
| `interrupted` | 中断标志 |
| `waiting_on` | 正在哪个 monitor 的 wait set 里 |
| `wake_intr` | 本次被移出 wait set 是因为中断 |

### 4.3 离开 wait set 的三条路

```
              ┌─ notify ──────▶ 移到 entry 队列
wait set ─────┼─ interrupt ───▶ wake_waiter：锁空闲就直接给它，否则进 entry 队列
              └─ 超时 ────────▶ wake_waiter（线程自己调用）
                         最终都要重新拿到锁，wait 才返回或抛异常
```

所以被中断的线程在 `catch` 里仍然持有锁。`Interrupts.java` 第 4、5 步检查的就是：持锁方没退出 `synchronized` 之前，被中断的线程不会继续运行。

### 4.4 不丢中断

两边按相反顺序访问两个变量，都用顺序一致的原子操作：

```
wait 方：      写 waiting_on  →  读并清除 interrupted
interrupt 方： 写 interrupted →  读 waiting_on
```

至少有一方能看到对方，中断不会落在两步之间丢掉。因中断被移出时抛 `InterruptedException` 并清除标志；如果线程已经被 `notify` 移出，则正常返回，标志保留。

### 4.5 超时和 sleep

平台层的信号量没有带超时的等待，所以：

- `wait(ms)`：每 1 ms 检查一次自己是否还在 wait set 里，到期就把自己移出来。阶段结束后照常 `park`。
- `sleep(ms)`：切成最长 5 ms 的片段，每片检查中断标志。
- `join(ms)`：循环调用带剩余时间的 `wait`。中断时先释放 Thread 对象的锁再带着异常返回。

实际精度取决于内核定时器。轮询会让等待中的线程周期性醒来。

类初始化时等待另一个线程的 `<clinit>` 是**不可中断**的（JVMS 5.5）：`init_class` 用 `monitor_wait_mode(..., 0)`，不发布 `waiting_on`，中断只置标志，留给之后的代码处理。

### 4.6 和 HotSpot 的差别

对尚未启动的线程调用 `interrupt()` 在 mjvm 里没有效果。阻塞在 `synchronized` 入口上的线程不响应中断（Java 也是如此）。不支持 `wait(ms, nanos)`、`LockSupport`、`java.util.concurrent`。

---

## 五、怎么验证

```sh
make -C minijava                 # 编译 mjavac、示例 class、两种 mjvm
make -C minijava javac-classes   # 用真 javac 再编一份做对照
make -C minijava host-test       # HotSpot（-Xverify:all）和宿主机 mjvm
make -C minijava javap C=Flow    # 看生成的字节码
```

对照方法是三种组合的输出都应和“javac + HotSpot”一致：mjavac + HotSpot、mjavac + mjvm、javac + mjvm。

新增三个示例：

- [`examples/Figures.java`](../examples/Figures.java)：接口、接口继承、抽象类、接口常量、`Runnable`（包括直接调用 `run()`）。
- [`examples/Interrupts.java`](../examples/Interrupts.java)：超时的 `wait`/`join`，以及对 `sleep`、`wait`、`join` 和忙循环的中断，以及类初始化期间保留中断标志。
- [`examples/Flow.java`](../examples/Flow.java)：两种 switch、`do-while`、finally 的各种出口（覆盖返回值、finally 抛异常、与 `continue`/`break`/`synchronized` 嵌套、变量遮蔽）、以无限循环结尾的方法、90 个出口的 finally。

---

## 六、仍不支持

方法重载、多个构造函数、接口的 `default` / `static` 方法、强制类型转换和 `instanceof`、一条语句声明多个局部变量、位运算和移位、`float`/`double`/真正的 `char`、`String` switch、箭头式 `case`、`import`/`package`、泛型、lambda、内部类。不检查受检异常和局部变量的明确赋值。
