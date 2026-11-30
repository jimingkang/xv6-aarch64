# 读懂 bootcode.dis：从反汇编看启动过程与 VideoCore IV 指令

> 对应 `vpu-boot/bootcode.dis`，由 `make -C vpu-boot` 用 `vc4dis.py` 生成，基于提交 `ef33e5f`，共 27 395 字节。
> 本文的地址都来自实际生成的反汇编，重新编译后地址可能会变。现在更推荐直接读 `bootcode.lst`（第 6 节）：每条指令都带寄存器名、伪代码和产生它的 Python 源码行。配合 [BOOT.md](BOOT.md) 阅读：那篇讲"做了什么"，本篇讲"机器码长什么样"。

## 目录
1. 内存布局（彩图）
2. VideoCore IV VPU 指令速成
3. 逐段读反汇编：入口 → UART → SD → SDRAM → PLLC → 电源域 → ARM → mailbox
4. 子程序 puts / puthex 与调用约定
5. 地址速查表
6. 逐行清单 `bootcode.lst`：FXL6408 的 I2C 回放与显示初始化

---

## 1. 内存布局（彩图）

### 1.1 三种视角的地址空间

参照 BCM2835 ARM Peripherals 手册图 1-1 的画法：左边是 VideoCore 总线地址，中间是 ARM 物理地址，右边是 xv6 的内核虚拟地址。

![BCM2837 地址空间](img/memory-map.svg)

- **左栏（VPU 看到的）**：4 GB 总线地址被最高 2 位分成 4 个"别名"，指向同一块 1 GB SDRAM，只是经过的缓存不同。bootcode 在 `0x8…` 别名的 L2 里执行，写给 ARM 的数据一律走 `0xC…`。
- **中栏（ARM 物理）**：ARM_TRANSLATE 把 ARM 物理 X 映射到总线 `0xC0000000 + X`，外设 `0x3F000000` 映射到 `0x7E000000`。
- **右栏（xv6）**：线性映射 VA = `0xFFFFFF8000000000` + PA。低端只映射了第 0 页。

### 1.2 L2（bootcode 运行区）与 ARM 低端内存

![L2 与低端内存](img/vpu-l2-layout.svg)

### 1.3 mailbox 通信

![mailbox 架构](img/mailbox.svg)

---

## 2. VideoCore IV VPU 指令速成

### 2.1 寄存器

| 寄存器 | 用途 |
|---|---|
| `r0`–`r23` | 通用寄存器。16 位指令只能用 `r0`–`r15` |
| `r24` (gp)、`r25` (sp) | 全局指针、栈指针 |
| `r26` (lr) | 链接寄存器，`bl` 把返回地址存在这里 |
| `r30` (sr)、`r31` (pc) | 状态寄存器（含中断使能位）、程序计数器 |

我们的代码不用栈，也不嵌套调用，所以 `lr` 只用一层。

### 2.2 指令长度由第一个半字决定

$$
\text{长度}=
\begin{cases}
16\ \text{位} & \text{首半字} < \texttt{0x8000} \\
32\ \text{位} & \texttt{0x8000} \le \text{首半字} < \texttt{0xE000} \\
48\ \text{位} & \texttt{0xE000} \le \text{首半字} < \texttt{0xF800} \\
80\ \text{位} & \text{向量指令（本项目不用）}
\end{cases}
$$

反汇编里每行的字节按内存顺序列出，每个半字是小端。例如 `01 e8` 是半字 `0xE801`。

### 2.3 逐位解码几条真实指令

**`80000200: e0 00   version r0`**：半字 `0x00E0`
```
0000 0000 111d dddd    d = 0  → version r0   (读 VPU 版本/核号)
```

**`80000202: 00 6d   btest r0, 16`**：半字 `0x6D00`，格式"op rd, #u5"
```
011q qqqu uuuu dddd
0110 1101 0000 0000    q = 0110 (btest), u = 10000 (16), d = 0
```
测试 r0 的第 16 位，也就是核号，结果写进标志位。

**`80000204: 00 91 2f 32   bne 0x80006662`**：32 位条件跳转
```
半字1 0x9100: 1001 cccc 0ooo oooo   c = 0001 (ne), o 高 7 位 = 0
半字2 0x322F:                       o 低 16 位 = 0x322F
```
$$
\text{目标} = \text{pc} + 2\cdot o = \texttt{0x80000204} + 2\cdot\texttt{0x322F} = \texttt{0x80006662}\ (\text{park})
$$

**`8000020a: 01 e8 08 10 10 7e   mov r1, 0x7e101008`**：48 位立即数
```
半字 0xE801: 1110 1000 000d dddd  d = 1；后跟 32 位小端立即数 0x7E101008 (CM_VPUCTL)
```

**`80000210: 18 08   ld r8, (r1)`**：半字 `0x0818`
```
0000 1ww L ssss dddd   ww = 00 (32 位), L = 0 (load), s = 1, d = 8
```
同一格式中 L=1 是 store：`10 09` 是 `0x0910`，即 `st r0, (r1)`。`ww` = 01、10、11 分别是半字、字节、有符号半字（`ldh/ldb/ldsh`）。

**`80005ea2: 32 47   and r2, r3`**：半字 `0x4732`，格式"op rd, rs"
```
010p pppp ssss dddd
0100 0111 0011 0010    p = 00111 (and), s = 3, d = 2
```

**`8000024e: fb 18   bne 0x80000244`**：16 位短跳转
```
0001 1ccc cooo oooo
0001 1000 1111 1011    c = 0001 (ne), o = 1111011 = −5
```
$$
\texttt{0x8000024E} + 2\cdot(-5) = \texttt{0x80000244}
$$

**`8000116e: 80 90 e3 01   bl 0x80001534`**：调用 `fat_find`
```
半字1 0x9080: 1001 oooo 1ooo oooo   第 7 位为 1 表示 bl
半字2 0x01E3: o = 0x1E3
```
$$
\texttt{0x8000116E} + 2\cdot\texttt{0x1E3} = \texttt{0x80001534}
$$

**`8000668a: 5a 00   b r26`**：`0x005A` = `0000 0000 010d dddd`，d = 26（lr），即函数返回。

### 2.4 最容易踩的坑：标志位

只有 `cmp`、`btest` 这类比较指令改标志位，`add/sub/and/or` 都不改。所以 puthex 的循环必须是：
```
800066be: 14 66   sub r4, 1
800066c0: 04 6a   cmp r4, 0          ← 不能省
800066c2: 7f 91 e8 ff  bne 0x80006692
```
最早的版本漏了这条 `cmp`，`bne` 看到的是更早一次比较的结果，于是无限打印 `0`。

### 2.5 本项目用到的条件码

| `c` | 助记 | 含义 | | `c` | 助记 | 含义 |
|---|---|---|---|---|---|---|
| 0 | eq | 相等 | | 10 | ge | 有符号 ≥ |
| 1 | ne | 不等 | | 11 | lt | 有符号 < |
| 12 | gt | 有符号 > | | 14 | al | 无条件 |

---

## 3. 逐段读反汇编

### 3.1 入口：只留核 0，保存 Boot ROM 的时钟

```
80000200: e0 00              version r0
80000202: 00 6d              btest r0, 16
80000204: 00 91 2f 32        bne 0x80006662        ; 核 1 → park
80000208: 07 40              mov r7, r0            ; r7 = 版本，后面报告用
8000020a: 01 e8 08 10 10 7e  mov r1, 0x7e101008    ; CM_VPUCTL
80000210: 18 08              ld r8, (r1)           ; r8 = 0x241
80000212: 01 e8 0c 10 10 7e  mov r1, 0x7e10100c    ; CM_VPUDIV
80000218: 19 08              ld r9, (r1)           ; r9 = 0x1000
...
80006662: 01 00              nop                   ; park: 核 1 永远在这里
80006664: 7f 1f              b 0x80006662
```

几乎所有外设访问都是同一个三步：
$$
\texttt{mov r1, addr}\ \ (6\ \text{字节})\ \rightarrow\ \texttt{mov r0, value}\ (6)\ \rightarrow\ \texttt{st r0, (r1)}\ (2)
$$
这就是 Python 里的 `store(addr, value)`，每次 14 字节。代码有 27 KB，主要就是因为这种写法很多。

### 3.2 GPIO14/15 → mini UART

```
8000021a: 01 e8 04 00 20 7e  mov r1, 0x7e200004    ; GPFSEL1
80000220: 10 08              ld r0, (r1)
80000222: e0 e8 ff 0f fc ff  and r0, 0xfffc0fff    ; 清 GPIO14/15 的 3 位功能
80000228: a0 e9 00 20 01 00  or r0, 0x00012000     ; 两个都设 010 = ALT5
8000022e: 10 09              st r0, (r1)
...
80000244: 01 00              nop                   ; 延时 150 圈（GPPUD 时序）
80000246: 10 62              add r0, 1
80000248: 40 e9 96 00 00 00  cmp r0, 0x00000096
8000024e: fb 18              bne 0x80000244
...
800002d2: 01 e8 68 50 21 7e  mov r1, 0x7e215068    ; MU_BAUD
800002d8: 00 e8 14 00 00 00  mov r0, 0x00000014    ; 20 → 19.2M/(8·21) ≈ 114286
800002de: 10 09              st r0, (r1)
```
注意：`and/or rd, #imm32` 是 48 位指令，编码是 `1110 10pp pppd dddd`。`e0 e8` 里 p = 7（and），`a0 e9` 里 p = 13（or）。

### 3.3 SDHOST：复位与读扇区

```
800004b0: 01 e8 00 20 20 7e  mov r1, 0x7e202000    ; SDCMD = 0
800004cc: 01 e8 08 20 20 7e  mov r1, 0x7e202008    ; SDTOUT
800004d2: 00 e8 00 00 f0 00  mov r0, 0x00f00000
800004da: 01 e8 0c 20 20 7e  mov r1, 0x7e20200c    ; SDCDIV = 0x7FF（最慢）
800004e8: 01 e8 20 20 20 7e  mov r1, 0x7e202020    ; SDHSTS = 0x7F8 清所有状态
...
80000520: 01 e8 34 20 20 7e  mov r1, 0x7e202034    ; SDEDM：FIFO 阈值 4/4
80000528: e0 e8 ff 01 f8 ff  and r0, 0xfff801ff
8000052e: a0 e9 00 08 01 00  or r0, 0x00010800
```

读扇区的内层循环：每次从 FIFO 取一个字，存到缓冲区，共 128 次。
```
80000e0a: 01 e8 40 20 20 7e  mov r1, 0x7e202040    ; SDDATA
80000e10: 12 08              ld r2, (r1)
80000e12: 52 09              st r2, (r5)           ; *buf = data
80000e14: 45 62              add r5, 4
80000e16: 14 66              sub r4, 1
80000e18: 04 6a              cmp r4, 0
80000e1a: 7f 91 d2 ff        bne 0x80000dbe        ; 回去等下一个字
```

超时检查的固定写法（1 s）：
```
80000df0: 01 e8 04 30 00 7e  mov r1, 0x7e003004    ; ST_CLO
80000df6: 11 08              ld r1, (r1)
80000df8: f1 46              sub r1, r15           ; r15 = 起始时间
80000dfa: 02 e8 40 42 0f 00  mov r2, 0x000f4240    ; 1 000 000 µs
80000e00: 21 4a              cmp r1, r2
80000e02: 00 9a a5 09        bge 0x8000214c        ; → sd_fail
```

### 3.4 FAT32：`bl fat_find`

```
8000116e: 80 90 e3 01        bl 0x80001534         ; 找 config.txt
...
80001534: 01 e8 54 f0 01 80  mov r1, 0x8001f054    ; V_ROOTCL
8000153a: 10 08              ld r0, (r1)
8000153c: 01 e8 30 f0 01 80  mov r1, 0x8001f030    ; V_CLUS = 根目录簇
80001544: 01 e8 00 18 01 80  mov r1, 0x80011800    ; LFNBUF
80001550: 10 0d              stb r0, (r1)          ; LFNBUF[0] = 0
```
变量都放在 `0x8001F000 + 4·i`（`VAR[i]`），所以反汇编里大量出现 `0x8001f0xx` 的地址。

### 3.5 SDRAM

`0x7EE00000` 是 SDRAM 控制器，`0x7EE06xxx` 和 `0x7EE07xxx` 是地址 PHY 和数据 PHY：
```
800023d0: 01 e8 00 00 e0 7e  mov r1, 0x7ee00000    ; SD_CS
```
写模式寄存器时，先写 `SD_MR`，再轮询它的 `DONE` 位，带超时。代码结构与 SD 部分相同。

### 3.6 PLLC → 250 MHz

```
80003a04: a0 e9 01 00 00 5a  or r0, 0x5a000001     ; 密码 | PLLCEN
80003a0a: 01 e8 90 21 10 7e  mov r1, 0x7e102190    ; A2W_XOSC_CTRL
80003a12: 01 e8 20 22 10 7e  mov r1, 0x7e102220    ; A2W_PLLC_FRAC
80003a18: 00 e8 54 55 01 5a  mov r0, 0x5a015554    ; 密码 | 87380
80003a20: 01 e8 20 21 10 7e  mov r1, 0x7e102120    ; A2W_PLLC_CTRL
80003a26: 00 e8 34 10 00 5a  mov r0, 0x5a001034    ; 密码 | 0x1000 | NDIV 52
```
所有 CM/A2W/PM 写入的最高字节都是 `0x5A`，是硬件密码。漏写它，寄存器就不会变。
$$
\texttt{0x15554} = 87380,\qquad 52 + \frac{87380}{2^{20}} = 52.0833
$$

### 3.7 GRAFX 电源域：等 POWOK

```
80004098: 01 e8 0c 01 10 7e  mov r1, 0x7e10010c    ; PM_GRAFX
8000409e: 1c 08              ld r12, (r1)
800040a0: ec e8 ff ff fc ff  and r12, 0xfffcffff   ; 清 CFG
800040a6: ac e9 00 00 01 5a  or r12, 0x5a010000    ; 密码 | CFG=1
800040b2: 1c 09              st r12, (r1)
800040b4: ac e9 01 00 00 00  or r12, 0x00000001    ; POWUP
800040c0: 1c 09              st r12, (r1)
800040c2: 01 e8 04 30 00 7e  mov r1, 0x7e003004
800040c8: 1f 08              ld r15, (r1)          ; t0
800040ca: 01 e8 0c 01 10 7e  mov r1, 0x7e10010c
800040d0: 12 08              ld r2, (r1)
800040d2: e2 e8 02 00 00 00  and r2, 0x00000002    ; POWOK?
800040d8: 02 6a              cmp r2, 0
800040da: 00 91 7b 00        bne 0x800041d0        ; 成功
800040e8: 02 e8 e8 03 00 00  mov r2, 0x000003e8    ; 1000 µs 内没好
800040f0: 7f 9b ed ff        blt 0x800040ca
800040f4: ec e8 ff ff fc ff  and r12, 0xfffcffff   ; → 换 CFG=1、2、3 再试
```
r12 一直保存着这个寄存器"应该是什么值"，每步在 r12 上加一位再写回去，所以不需要每次读-改-写。

### 3.8 启动 ARM：写 armstub、ARM_TRANSLATE

```
800043f2: 00 e8 a6 00 38 d5  mov r0, 0xd53800a6    ; armstub 第 0 字: mrs x6, mpidr_el1
800043f8: 01 e8 00 00 00 c0  mov r1, 0xc0000000    ; ARM 物理 0（0xC 别名）
800043fe: 10 09              st r0, (r1)
80004400: 00 e8 c6 04 40 92  mov r0, 0x924004c6    ; and x6, x6, #3
80004406: 01 e8 04 00 00 c0  mov r1, 0xc0000004
...
8000455e: 01 e8 00 b1 00 7e  mov r1, 0x7e00b100    ; ARM_TRANSLATE[0]
80004564: 00 e8 00 06 00 00  mov r0, 0x00000600    ; 0xC0000000 >> 21
8000456c: 01 e8 04 b1 00 7e  mov r1, 0x7e00b104    ; ARM_TRANSLATE[1]
80004572: 00 e8 08 06 00 00  mov r0, 0x00000608    ; 0xC1000000 >> 21
```
VPU 在这里写的是 **AArch64 机器码**：`0xD53800A6` 就是 `mrs x6, mpidr_el1`。对 VPU 来说它只是一串数据。
$$
\text{entry}_i = \frac{\texttt{0xC0000000} + i\cdot\texttt{0x1000000}}{2^{21}} = \texttt{0x600} + 8i
$$

### 3.9 mailbox 服务：主循环

```
80005e34: 05 00              di                    ; 关中断
80005e36: 0a e8 00 0f 00 c0  mov r10, 0xc0000f00   ; r10 = 调试块
...
80005e66: 00 e8 53 56 42 4d  mov r0, 0x4d425653    ; 'MBVS'
80005e6e: 10 09              st r0, (r1)
80005e70: 00 e8 01 00 00 00  mov r0, 0x00000001    ; mb_wait: stage = 1
80005e7c: a1 40              mov r1, r10           ; mb_poll:
80005e7e: 41 62              add r1, 4
80005e80: 10 08              ld r0, (r1)
80005e82: 10 62              add r0, 1             ;   beat++
80005e84: 10 09              st r0, (r1)
80005e86: 01 e8 04 30 00 7e  mov r1, 0x7e003004
80005e8c: 10 08              ld r0, (r1)           ;   ST_CLO → 调试块[7]
80005e94: 01 e8 b8 b9 00 7e  mov r1, 0x7e00b9b8    ;   MAIL1 状态
80005e9a: 12 08              ld r2, (r1)
80005e9c: 03 e8 00 00 00 40  mov r3, 0x40000000    ;   EMPTY 位
80005ea2: 32 47              and r2, r3
80005ea4: 02 6a              cmp r2, 0
80005ea6: 7f 91 eb ff        bne 0x80005e7c        ;   空 → 继续轮询
80005eaa: 01 e8 a0 b9 00 7e  mov r1, 0x7e00b9a0    ; 读 MAIL1
80005eb0: 1b 08              ld r11, (r1)          ; r11 = w = pa | 8
80005ed6: b0 40              mov r0, r11
80005ed8: e0 e8 0f 00 00 00  and r0, 0x0000000f
80005ede: 80 6a              cmp r0, 8             ; 通道 8？
80005ee0: 00 91 8b 03        bne 0x800065f6        ; 否 → 直接回原字
80005ee4: b6 40              mov r6, r11
80005ee6: e6 e8 f0 ff ff 3f  and r6, 0x3ffffff0
80005eec: a6 e9 00 00 00 c0  or r6, 0xc0000000     ; r6 = 缓冲区（0xC 别名）
80005ef2: 6c 08              ld r12, (r6)          ; 总长
80005ef4: cc 6a              cmp r12, 12
80005ef6: 00 9b 80 03        blt 0x800065f6        ; 太短 → 不处理
```
应答部分：
```
80006602: 01 e8 98 b9 00 7e  mov r1, 0x7e00b998    ; MAIL0 状态
80006608: 12 08              ld r2, (r1)
80006610: 03 e8 00 00 00 80  mov r3, 0x80000000    ; FULL 位
80006618: 02 6a              cmp r2, 0
8000661a: 7f 91 f4 ff        bne 0x80006602        ; 满 → 等
8000661e: 01 e8 80 b9 00 7e  mov r1, 0x7e00b980
80006624: 1b 09              st r11, (r1)          ; MAIL0 = w
80006626: 7f 9e 25 fc        b 0x80005e70          ; 回到 mb_wait
```
最后这条 `b` 是 32 位无条件跳转（c = 14），偏移 `0x7FC25` 是负数：
$$
o = \texttt{0x7FC25} - 2^{23} \cdot 0 \;\Rightarrow\; \text{按 23 位有符号数} = -\texttt{0x3DB},\quad
\texttt{0x80006626} - 2\cdot\texttt{0x3DB} = \texttt{0x80005E70}
$$

---

## 4. 子程序与调用约定

只有两个通用子程序。调用方把参数放在寄存器里，用 `bl` 调用，用 `b r26` 返回：

```
puts(r6 = 字符串):                     puthex(r0 = 数值):
80006666: 63 0c  ldb r3, (r6)          8000668c: mov r4, 8           ; 8 位十六进制
80006668: 03 6a  cmp r3, 0             80006692: mov r3, r0
8000666a: 10 18  beq 0x8000668a        80006694: lsr r3, 28          ; 取最高 4 位
8000666c: ...    等 MU_LSR.TXEMPTY     80006696: shl r0, 4
8000667e: ...    st r3, MU_IO          80006698: cmp r3, 10
80006686: 16 62  add r6, 1             8000669a: blt 0x8000669e
80006688: 6f 1f  b 0x80006666          8000669c: add r3, 7           ; 'A'-'0'-10
8000668a: 5a 00  b r26                 8000669e: add r3, 0x30        ; '0'
                                       ...      发送；sub r4,1；cmp；bne
                                       800066c6: b r26
```
- `ldb` 是 `ld` 的字节版（`ww = 10`）。
- 字符串放在代码后面（约 `0x800066C8` 起）。反汇编器把它们也当成指令解码了，所以那里会出现 `ldh r13,(r0)` 之类无意义的行，`0d 0a` 其实是 `\r\n`。
- 调用前用 `lea r6, label`（`e5 06` 开头的 48 位指令）取字符串地址，它是 pc 相对的。

---

## 5. 地址速查表

| 地址（VPU 总线） | 名称 | 在哪段代码出现 |
|---|---|---|
| `0x7E003004` | ST_CLO（1 MHz 计数器） | 所有超时、心跳 |
| `0x7E00A008/0C` | ASB_V3D_S/M_CTRL | GRAFX 上电 |
| `0x7E00B100` | ARM_TRANSLATE | 启动 ARM |
| `0x7E00B980/998` | MAIL0 写 / 状态（VPU→ARM） | mailbox 应答 |
| `0x7E00B9A0/9B8` | MAIL1 读 / 状态（ARM→VPU） | mailbox 轮询 |
| `0x7E100108/10C/110` | PM_IMAGE / PM_GRAFX / PM_PROC | 电源域 |
| `0x7E101008/0C` | CM_VPUCTL / CM_VPUDIV | 入口、PLLC |
| `0x7E101038/3C` | CM_V3DCTL / CM_V3DDIV | GRAFX 上电 |
| `0x7E102120/220` | A2W_PLLC_CTRL / FRAC | PLLC |
| `0x7E200004` | GPFSEL1 | UART 引脚 |
| `0x7E202000–50` | SDHOST | SD 卡 |
| `0x7E215040–68` | mini UART | 打印 |
| `0x7EE00000` | SDRAM 控制器 | SDRAM |
| `0x8001F000–F3FF` | VAR/DVAR/AVAR/MVAR | 全程 |
| `0xC0000000` | ARM 物理 0（armstub） | 启动 ARM |
| `0xC0000F00` | mailbox 调试块 | mailbox |
| `0xC0080000` | xv6 内核装载地址 | 装载 |


---

## 6. 逐行清单 `bootcode.lst`：FXL6408 的 I2C 回放与显示初始化

`bootcode.dis` 只有机器码和助记符，地址全是数字。`bootcode.lst`（`make -C vpu-boot` 一起生成，生成方法见 BOOT.md 1.1）在每条指令后面加上：寄存器名、`|` 后的伪代码，以及上方的 Python 出处和注释。下面用它读两段第 3 节没有覆盖的新代码。

### 6.1 FXL6408：I2C 波形表回放（`ARM.exp_write`）

表本身是数据，清单直接解码出每一步的线状态（"low" 表示 FSEL=输出、锁存为 0，也就是把线拉低）：

```
arm_i2ctab_33:
80004504:  00 00 00 00   .word 0x00000000   | SDA high  SCL high      ← 空闲
80004508:  00 00 04 00   .word 0x00040000   | SDA low   SCL high      ← START：SCL 高时 SDA 下降
8000450c:  00 00 24 00   .word 0x00240000   | SDA low   SCL low
...                                         | ...  sample SDA (ACK)  ← 第 9 个时钟，bit0=1
```

回放循环逐行解释：

```
8000491c:  add r5, pc, …        | r5 = &arm_i2ctab_33     表指针（lea：pc 相对）
80004922:  mov r7, 0            | r7 = 0x0                NACK 计数
arm_i2cl_34:
80004928:  ld r3, (r5)          | r3 = *(32 *)r5          取一步
8000492a:  add r5, 4            | r5 += 4
8000492c:  mov r4, 0xffffffff
80004932:  cmp r3, r4           | flags = r3 - r4         表尾？
80004934:  beq arm_i2cd_35      | if (Z) goto arm_i2cd_35
80004938:  mov r4, r3
8000493a:  and r4, 0xfffffffe   | r4 &= 0xfffffffe        去掉"采样"标记位
80004940:  mov r1, GPFSEL4 ; ld r0, (r1)
80004948:  and r0, 0xff03ffff   | r0 &= 0xff03ffff        清 GPIO46/47 两个 FSEL 字段（位 23:18）
8000494e:  or r0, r4            | r0 |= r4                填入这一步的状态
80004950:  mov r1, GPFSEL4 ; st r0, (r1)                  线上电平在这里改变
80004958:  … sd.udelay(5)       用 ST_CLO 等 5 µs（r15 = 起点）
80004974:  and r3, 1 ; cmp r3, 0 ; beq arm_i2cl_34        不需采样就取下一步
80004980:  mov r1, GPLEV1 ; ld r0, (r1)
80004988:  and r0, 0x4000       | r0 &= 0x4000            GPLEV1 bit14 = GPIO46 = SDA
8000498e:  cmp r0, 0 ; beq arm_i2cl_34                    SDA 低 = ACK
           add r7, 1 ; b arm_i2cl_34                      SDA 高 = NACK，计数
arm_i2cd_35:
           save r7 → AVAR.A_EXP                           报告 "FXL6408 WL_ON NACKs"
```

注意 `and`/`or` 不改标志位，所以每个判断前都有一条 `cmp`（见 2.4）。

### 6.2 显示：一个超时等待（`Display.wait`）

所有显示步骤都由"写寄存器"和这个等待组成。以 PLLH 锁定为例（`wait(CM_LOCK, 1<<12, 1, 100000, 0x501)`）：

```
dw:   mov r1, CM_LOCK ; ld r2, (r1)       | r2 = *CM_LOCK
      mov r3, 0x1000 ; and r2, r3         | r2 &= FLOCKH
      cmp r2, 0 ; bne dwok                | 锁上了 → 继续
      mov r1, ST_CLO ; ld r1, (r1)
      sub r1, r15                         | 已过时间 = now - t0
      mov r2, 100000 ; cmp r1, r2
      blt dw                              | 不到 100 ms 再查
      ld r0 ← AVAR.A_DSTEP ; cmp r0, 0
      bne dwkeep                          | 已有更早的失败码，保留它
      mov r0, 0x501 ; st → AVAR.A_DSTEP   | 记下第一个失败的步骤
dwkeep:
dwok:
```

`Display.init` 在 PLLH 之后检查 `AVAR.A_DSTEP`，再读 `HDMI_CORE_REV`，与 `0x64627573`（"dbus"）比较，相等就写 `0x505` 并跳到 `dskip`。在清单里搜 `Display.init` 可以看到这几条指令。每个寄存器写入的具体值见 BOOT.md 6.6 的表格。
