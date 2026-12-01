# xv6 自写 bootcode.bin 启动过程代码解释（Raspberry Pi 3B+）

> 对应仓库 `xv6-aarch64` 分支 `VideoCore`，目录 `vpu-boot/`（2026-11-30 更新：加入显示通路、FXL6408、逐行反汇编清单 `bootcode.lst`）。
> 文中公式用 LaTeX 书写（`$…$` 行内，`$$…$$` 独立成行），GitHub、Typora、VS Code 预览均可渲染。

---

## 0. 总览

上电后，BCM2837 里先跑起来的不是 ARM，而是 VideoCore IV 的 **VPU**。官方流程是：

$$
\text{Boot ROM} \rightarrow \texttt{bootcode.bin} \rightarrow \texttt{start.elf} \rightarrow \text{armstub} \rightarrow \text{内核}
$$

我们的 `bootcode.bin` 一个文件就替代了 `bootcode.bin + start.elf` 两个阶段：

```
 Boot ROM ─► stage1 (VPU, L2 里执行)
             ├─ 1  只留 VPU 核 0，读 Boot ROM 留下的时钟
             ├─ 2  GPIO14/15 → mini UART，打印报告
             ├─ 3  SDHOST 初始化 SD 卡，读 MBR / FAT32 / config.txt
             ├─ 4  LPDDR2 SDRAM 初始化 + 自检
             ├─ 5  把 kernel8-xv6_wifi.img 读到 ARM 物理 0x80000
             ├─ 6  每秒重复报告，等按键
             ├─ 7  核心时钟切到 PLLC 250 MHz，重算 UART 波特率
             ├─ 8  IMAGE/USB、GRAFX/V3D 电源域上电；EMMC 时钟；WiFi 供电（FXL6408）；
             │     显示通路（HDMI 电源、HSM、PLLH、HDMI、PV2、HVS）
             ├─ 9  写 armstub，配置 ARM 地址映射、PLLB、ARM 电源，放开 ARM
             └─ 10 VPU 变成 "迷你 start.elf"：应答 property mailbox
 ARM ─► armstub_vpu.S ─► xv6 entry.S (EL3→EL1) ─► main()
```

文件分工：

| 文件 | 作用 |
|---|---|
| `vpuasm.py` | 自写的 VideoCore IV VPU 两遍汇编器（只覆盖用到的指令） |
| `stage1.py` | 主程序：入口、UART、报告循环，按顺序调用下面的模块 |
| `sdvpu.py` | SDHOST PIO 驱动、FAT32（长文件名）、config.txt 解析、内核装载 |
| `sdram_vpu.py` | LPDDR2 初始化（rpi-open-firmware `sdram.c` 的手工移植，GPL-2.0+） |
| `arm_vpu.py` | PLLC/PLLB、波特率、电源域、启动 ARM（GPL-2.0+） |
| `armstub_vpu.S` | ARM 侧最先执行的 26 个字 |
| `mbox_vpu.py` | VPU 上的 property mailbox 服务 |
| `display_vpu.py` | 显示通路：HDMI 电源域、HSM 时钟、PLLH、HDMI、PixelValve2、HVS（640×480） |
| `vc4dis.py` | 反汇编器，生成 `bootcode.dis` 用来核对编码 |
| `vpulist.py` | 生成 `bootcode.lst`：每条指令的反汇编 + 伪代码 + 产生它的那行 Python（见 1.1） |

---

## 1. 汇编器 `vpuasm.py`

VPU 不是 ARM，它有自己的 ISA（16/32/48 位变长指令）。我们用 Python 写程序，`Asm` 对象把每条指令记成"长度 + 编码函数"。

**第一遍**确定每条指令的长度，从而算出标签地址：
$$
\text{addr}(\ell) = \text{base} + \sum_{i<\ell} \text{size}_i, \qquad \text{base}=\texttt{0x80000000}
$$

**第二遍**用标签地址生成机器码。条件跳转的偏移以半字为单位：
$$
o = \frac{\text{addr}(\text{label}) - \text{pc}}{2},\qquad
\begin{cases}
-64 \le o < 64 & \text{16 位 } \texttt{bcc} \\
-2^{22} \le o < 2^{22} & \text{32 位 } \texttt{bcc}
\end{cases}
$$

常用编码：

| 形式 | 编码 |
|---|---|
| `op rd, rs` | `010p pppp ssss dddd` |
| `op rd, #u5` | `011q qqqu uuuu dddd` |
| `ld/st rd, (rs)` | `0000 1ww L ssss dddd` |
| `mov rd, #imm32` | `1110 1000 000d dddd` + imm32（48 位） |
| `lea rd, label` | `1110 0101 000d dddd` + (label − pc) |
| `b lr`（返回） | `0x005a` |
| `di` | `0x0005` |

> **关键坑**：VPU 的 ALU 指令（`add/sub/and…`）**不改标志位**，只有 `cmp/btest` 才改。所以循环必须写成 `sub r4,1; cmp r4,0; bne`，不能像 ARM 那样只写 `subs`。最早版本 puthex 无限打印 `0`，就是因为漏了这条 `cmp`。

`bootcode.bin` 前 `0x200` 字节是填充（Boot ROM 不执行），入口在 `0x80000200`。

### 1.1 逐行解释的反汇编：`bootcode.lst`

`make -C vpu-boot` 现在除了 `bootcode.dis`，还生成 `bootcode.lst`（约 1.8 万行），一条指令一行，每一行都能回答三个问题：**这是什么指令、它做了什么、为什么要做**。

做法：
1. `vpuasm.Asm._i()` 在记录每条指令时，顺着 Python 调用栈找到产生它的源码位置（文件、行号、函数，向外 4 层），同时记下一句 C 风格的语义，比如 `r0 |= 0x12000`、`*(32 *)r1 = r0`、`if (!Z) goto d1`。
2. `stage1.py` 汇编完后写出 `bootcode.map.json`：每条指令的地址、长度、语义和出处，所有标签，以及从各模块常量收集来的寄存器名（`CM_PLLH`、`GPFSEL4`、`A2W_PLLH_ANA[1]`、`HVS_DLIST[4]`、`ARM_TRANSLATE[63]`、调试变量 `AVAR.A_EXP` 等）。
3. `vpulist.py` 用 `vc4dis.py` 逐条反汇编 `bootcode.bin`（长度必须和汇编器记录的一致，否则断言失败，所以清单本身也是编码检查），把地址换成名字，再把每组指令上方印出对应的 Python 源码行和它上面的注释。

`store`、`ARM.w`、`DRAM.rmw`、`save` 这类只负责"往某地址写一个值"的小帮手不会被当成出处，清单里显示的是调用它们的那一行，例如下面是 PLLH 上电的一段（取自实际清单）：

```
    ; ---- display_vpu.py:138  Display.pllh
    ;      self.w(CM_PLLH, PASS | CM_PLL_ANARST)
    ;      (via store)
80004b50:  01 e8 10 11 10 7e     mov r1, CM_PLLH                  | r1 = CM_PLLH
80004b56:  00 e8 00 01 00 5a     mov r0, 0x5a000100               | r0 = PASSWD | 0x100
80004b5c:  10 09                 st r0, (r1)                      | *(32 *)r1 = r0

    ; ---- display_vpu.py:144  Display.pllh
    ;      self.w(r, PASS | v)
80004b6c:  01 e8 7c 20 10 7e     mov r1, A2W_PLLH_ANA[3]          | r1 = A2W_PLLH_ANA[3]
...
80004b96:  01 e8 70 20 10 7e     mov r1, A2W_PLLH_ANA[0]          | r1 = A2W_PLLH_ANA[0]
80004b9c:  00 e8 00 00 90 5a     mov r0, 0x5a900000               | r0 = PASSWD | 0x900000
```

读法：
- 左边三列是地址、原始字节、反汇编；`|` 右边是这条指令的效果。
- `PASSWD | x` 表示写入值带了时钟/电源寄存器必须的密码 `0x5A000000`，真正的配置值是 `x`。
- `; ----` 行给出出处 `文件:行号 函数`，`<-` 后面是上一层调用者，例如 `<- display_vpu.py:239 Display.init`。
- 数据也有解释：字符串显示为 `.asciz`；FXL6408 的 I2C 波形表每个字都标出 SDA/SCL 是高是低、哪一步采样 ACK。

想看某个硬件是怎么开的，直接在清单里搜函数名或寄存器名就行，例如 `grep -n "Display.pllh\|CM_LOCK" bootcode.lst`。第 6 节的表格列出了每个硬件对应的函数。

---

## 2. 入口与 UART（`stage1.py`）

### 2.1 只留核 0

```python
a.version(0)                 # r0 = VPU 版本寄存器
a.opi('btest', 0, 16)        # bit16 = 核号，与官方 bootcode 相同的测试
a.b('ne', 'park')            # 核 1 去 park 死循环
```

### 2.2 Boot ROM 留下的时钟

实测 `CM_VPUCTL=0x241`、`CM_VPUDIV=0x1000`：时钟源 1 是晶振，整数分频 1，所以
$$
f_{\text{VPU}} = \frac{19.2\ \text{MHz}}{\texttt{DIV}[23{:}12]} = \frac{19.2}{1} = 19.2\ \text{MHz}
$$

### 2.3 mini UART

mini UART 由 VPU 时钟驱动：
$$
\text{baud} = \frac{f_{\text{VPU}}}{8\,(\texttt{MU\_BAUD}+1)}
\quad\Rightarrow\quad
\texttt{MU\_BAUD} = \operatorname{round}\!\left(\frac{19.2\times10^6}{8\times115200}\right)-1 = 20
$$
实际波特率为 $19.2\text{M}/(8\cdot21)=114286$，误差 $-0.8\%$，在 UART 的容差之内。

GPIO14/15 设为 ALT5（`GPFSEL1` 位 12–17），并关掉上下拉（`GPPUD`/`GPPUDCLK0` 的标准时序）。

### 2.4 报告循环

```
report:  打印 banner / 版本 / PM_RSTS / SD / SDRAM / load 结果
         t0 = ST_CLO
wait:    if UART 有字符 → key_got
         if ST_CLO − t0 < 1 000 000 µs → wait
         goto report
```
这样无论终端何时打开，都能看到完整报告。`ST_CLO`（`0x7E003004`）是 1 MHz 的系统定时器，Boot ROM 已经让它在跑。

---

## 3. SD 卡与 FAT32（`sdvpu.py`）

### 3.1 SDHOST 初始化

- GPIO48–53 设为 ALT0，CMD/DAT 线上拉。
- 复位 SDHOST，`SDVDD=1` 上电。
- 时钟：
$$
f_{\text{SD}} = \frac{f_{\text{core}}}{\texttt{SDCDIV}+2}:\qquad
\frac{19.2\ \text{MHz}}{46+2} = 400\ \text{kHz}\ (\text{识别阶段}),\qquad
\frac{19.2\ \text{MHz}}{2+2} = 4.8\ \text{MHz}\ (\text{数据阶段})
$$
- 命令序列：`CMD0 → CMD8(0x1AA) → (CMD55+ACMD41)×N → CMD2 → CMD3 → CMD7`。
  OCR 第 30 位表示 SDHC；SDHC 卡用扇区地址，SDSC 卡用字节地址，所以 SDSC 要先 `CMD16(512)`，地址再乘以 512。
- 读扇区 `CMD17`：PIO 方式，每次读 `SDDATA` 一个字，共 128 个字。`SDEDM[8:4]` 是 FIFO 里的字数。

### 3.2 MBR 与 FAT32 参数

MBR 第一个分区表项在 `0x1BE`：类型在 `+4`（`0x0C` = FAT32-LBA），起始 LBA 在 `+8`。由 BPB 算出：
$$
\text{fat\_lba} = \text{p1\_lba} + N_{\text{reserved}}, \qquad
\text{data\_lba} = \text{fat\_lba} + N_{\text{FATs}}\cdot S_{\text{FAT}}
$$
实测 $16384 + 32 = 16416$，$16416 + 2\cdot2040 = 20496$，与 xv6 打印的值一致。

### 3.3 簇与 FAT 链

簇 $c$ 的第 $i$ 个扇区：
$$
\text{LBA}(c,i) = \text{data\_lba} + (c-2)\cdot\text{spc} + i
$$

查下一个簇时，一个 512 字节扇区装 128 个 32 位表项：
$$
\text{sector} = \text{fat\_lba} + \left\lfloor \frac{c}{128} \right\rfloor,\qquad
\text{offset} = 4\,(c \bmod 128),\qquad
c' = \text{FAT}[c]\ \&\ \texttt{0x0FFFFFFF}
$$
$c' \ge \texttt{0x0FFFFFF8}$ 表示链结束。`V_FATCACHE` 缓存最近读过的 FAT 扇区，连续簇不重复读卡。

### 3.4 找文件（`fat_find`）

遍历根目录的每个 32 字节目录项：
- 首字节 `0x00`：目录结束；`0xE5`：已删除。
- 属性 `0x0F`：长文件名（LFN）项。按序号把 13 个 UCS-2 字符取低字节，拼进 `LFNBUF`。
- 普通项：如果没有收集到长名，就用 8.3 名拼成 `base.ext`。转小写后与 `TGT` 比较。

先找 `config.txt`，解析其中的 `kernel=` 一行，得到 `kernel8-xv6_wifi.img`；没有这一行就用默认名 `kernel8.img`。

### 3.5 装载内核

沿簇链逐扇区读，直接写到 SDRAM `0xC0080000`，即 ARM 物理 `0x80000` 的不缓存别名：
$$
\text{dst}_{k+1} = \text{dst}_k + 512,\qquad
\text{bytes} = \text{dst}_{\text{end}} - \texttt{0xC0080000}
$$
最后核对第一个字：`0xAA0003F5` 是 `mov x21, x0`，正是 xv6 `entry.S` 的第一条指令。报告里还打印了偏移 `0x38` 处的字，用来区分 Linux arm64 Image（那里是魔数 `"ARM\x64"`）；xv6 镜像没有这个头，那里是普通指令 `0xD51E4000`。

逐条（`31cc`–`36a0`）：`V_DST=0xC0080000`，每扇区 `r12=V_DST`、`mov r5, r12`（`331a`）让 128 个字直接写进 SDRAM，然后 `V_DST+=0x200`；簇读完后用 `V_FATCACHE` 取下一簇（`0x174`），簇号 <2 报 `0x177`，读失败 `0x176`。`V_LBYTES` 是簇大小的整数倍（最后一簇整簇读），略大于文件长度。`V_LW0` 从 SDRAM 读回，应等于卡上读到的 `V_KW0`。

### 3.6 逐条对照反汇编（详见 PDF 第 7 节）

**SDCMD 的写入值**（清单里 `SDCMD` 显示为 `SD_BASE`）：bit15 NEW，bit14 FAIL，bit11 BUSY（R1b），bit10 NO_RESPONSE，bit9 LONG_RESPONSE，bit7/6 WRITE/READ，bit5..0 命令号。每条命令都由同一模板展开：等 NEW=0（1 s）→ 读写 `SDHSTS` 清状态 → 写 `SDARG` → 写 `SDCMD` → 等 NEW=0 → 查 FAIL 与 `SDHSTS & 0xF8`（FIFO/CRC7/CRC16/命令超时/数据超时）。

| 地址 | 命令 | SDARG | SDCMD | 步骤码 | 检查 |
|---|---|---|---|---|---|
| `05c6` | CMD0 | 0 | `0x8400` | `0x100` | 无响应 |
| `068c` | CMD8 | `0x1AA` | `0x8008` | `0x108` | `RSP0 & 0xFFF == 0x1AA` |
| `0772` | CMD55 | RCA(0) | `0x8037` | `0x137` | |
| `0832` | ACMD41 | `0x40FF8000`（HCS + 2.7–3.6 V） | `0x8029` | `0x129` | `RSP0` bit31；最多 1000 次，间隔 1 ms（`0x141`） |
| `0946` | CMD2 | 0 | `0x8202` | `0x102` | 长响应 |
| `0a0c` | CMD3 | 0 | `0x8003` | `0x103` | RCA = `RSP0 & 0xFFFF0000`，为 0 则 `0x133` |
| `0af6` | CMD7 | RCA | `0x8807` | `0x107` | 等 DAT0 忙 |
| `0bbc` | CMD16 | `0x200` | `0x8010` | `0x116` | 仅标准容量卡 |

之后 `SDHCFG=0xB`（REL_CMD_LINE、WIDE_INT_BUS、SLOW_CARD，外部 1 位数据线），`SDCDIV=2`，`SDTOUT=0x249F00`。读扇区（`0x8051`）后等 `SDEDM` 低 4 位的状态机：0/1 结束，4（READWAIT）或 10 时置 `SDEDM` bit19 FORCE_DATA_MODE。

**MBR**：起始 LBA 在 `0x1C6`，不是 4 字节对齐，所以用两次 `ldh`（`0eb4`/`0ebe`）拼成 32 位；VPU 的 `ld` 不对齐时读到错误数据。BPB 的每扇区字节数在 `0x0B`，逐字节读（`10c8`）。

**`fat_find`（`1534`）** 是 `bl` 调用的子程序，入参 TGT（小写，0 结尾），返回 `r0`=0 找到（`V_FCLUS`、`V_FSIZE`），1 没找到（`b r26` 返回）：
- `ff_ent 177c`：首字节 0 → 结束；`0xE5` → 跳过；属性 `0x0F` → `ff_lfn`；属性 bit3（卷标）→ 跳过；LFNBUF 非空 → 直接比较，否则 `ff_base` 用 8.3 名拼 `base.ext`（转小写）。
- `ff_lfn 18a6`：序号 bit6 置位（最后一段，最先出现）时把 LFNBUF 的 66 个字清零；第 `(seq&0x1F)-1` 段放到 `LFNBUF + 13·k`，取偏移 1,3,5,7,9,14,…,24,28,30 处 UCS-2 的低字节，`0xFF` 变 0。校验和不检查。
- `ff_cmp 1860`：LFNBUF 转小写后与 TGT 逐字节比较，两边同时到 0 即找到；不同则 `ff_clear` 清 LFNBUF。
- `ff_found 1c9a`：簇号 = `(u16@+20 << 16) | u16@+26`，长度 = `u32@+28`。

**`parse_config`（`1178`）**：只读 config.txt 第一个簇、最多 4 个扇区（CFGBUF 2 KB）到 `0x80011000`，在 `min(长度, 已读-1)` 处写 0。`r12`=1 表示行首；只在行首与 `"kernel="` 比较（区分大小写、必须顶格）；匹配后把值复制进 TGT，遇 0/CR/LF/空格/`#`/Tab 停止，并转小写。`V_CFG`：0 无 config.txt，1 有但没有 `kernel=`，2 用了 `kernel=`。本项目的 config.txt 第 7 行 `kernel=kernel8-xv6_wifi.img` 被采用，其余各行 bootcode 不理会。

**顺序**：`sd.run()`（含 FAT、config、找内核、数簇）全部在 L2 缓冲区里完成，然后才 `dram.run()`；两者的步骤码都为 0 才 `load_kernel`。

---

## 4. LPDDR2 SDRAM（`sdram_vpu.py`）

这是 rpi-open-firmware `sdram.c` 的逐行手工移植，每个等待都加了 1 s 超时，失败时记录步骤码 `0x3nn`。

1. **供电与时钟**：`PM_SMPS`、`A2W_SMPS_LDO`，`A2W_XOSC_CTRL.DDREN`；`CM_SDC` 先用晶振。
2. **PHY 复位**：复位 PHY 和 DLL，写入低频参数，等 `SD_CS.SDUP`。
3. **模式寄存器**：
   - MR2=4（RL 6 / WL 3）。
   - PVT 校准（地址、数据两组）。
   - MR10 ZQ 校准，MR3=3。
4. **识别芯片**：MR5 是厂商（3 = Elpida），MR8 是容量（`0x58` = 1 GB）。
5. **正式频率**：主 DDR PLL 设为 400 MHz，按容量写 SA/SB/SC/SD/SE/PT1/PT2 时序。刷新间隔
$$
t_{\text{REFI}} = \frac{3113}{400\ \text{MHz}} \approx 7.78\ \mu\text{s} \ (\le 7.8\ \mu\text{s},\ \text{LPDDR2 规范})
$$
6. **自检**：在下面 5 个位置各写读 16 KB 测试图样（512 MB 芯片只测前 2 个）：
$$
\texttt{0xC0000000} + \{\,0,\ \texttt{0xFF00000},\ \texttt{0x1FF00000},\ \texttt{0x2FF00000},\ \texttt{0x3FF00000}\,\}
$$

7. **逐步对照**（步骤码 → 地址）：

| 步骤码 | 地址 | 操作 |
|---|---|---|
| `0x301` | `2230` | `CM_SDCCTL` SRC=晶振、ENAB，等 BUSY |
| `0x302/303` | `2288` | UPDATE 握手，CTRL=0 |
| `0x304` | `240c` | 两个 DLL 复位后等 `DPHY_GLBL_MSTR_DLL_LOCK_STAT=0xFFFF` |
| `0x305` | `24da` | 低速时序 SA=`0x006E3395` … CS=`0x200042`，等 SDUP |
| `0x306–30B` | `251c` | MR2=4（`0x10000402`）、MR63 复位（`0x100000FF`）、再 MR2=4 |
| `0x30C/30D` | `26e4` | 地址/数据 PVT 校准 |
| `0x30E` | `27b0` | MRT=20，`SD_MR=0x3000FF0A`（MR10 ZQ 校准，HI_Z） |
| `0x310` | `2802` | MR3=3 |
| `0x312–317` | `2852` | 读 MR5、MR8（`SD_MR` bit23..16） |
| `0x318` | `29e2` | MR8 只认 `0x58`（SB=`0xFF`）与 `0x18`（SB=`0xDA`），SB 暂存在 `r12` |
| `0x320–322` | `2a08` | SD_CS 置 STBY 等 SDUP=0；停控制器时钟 |
| `0x323` | `2b7e` | DDR PLL：VCO_FREQ_CNTRL0=`0x10053`（×83），等 LOCK bit16 |
| `0x324/325` | `2be4` | CTRL=4（用 DDR PLL） |
| — | `2ca0` | SA=`0x0C293395` SB=`r12` SC=`0x32200743` SD=`0x71810F66` SE=`0x10412136` PT1=`0x0137B828` PT2=`0xF96` |
| `0x326/327` | `2d70` | DLL 复位，等数据 DLL 与地址 DLL（=3）锁定 |
| — | `2e02` | `SD_CS=0x200043`（RESTRT） |
| `0x330+k` | `2e20` | 自检第 k 个位置出错（`D_BADADDR`/`D_BADVAL`） |

---

## 5. 时钟：切到 PLLC，重算波特率（`arm_vpu.py`）

### 5.1 PLLC

$$
f_{\text{VCO}} = 2 \times 19.2\ \text{MHz} \times \left(52 + \frac{87380}{2^{20}}\right)
= 2 \times 19.2 \times 52.0833 \approx 2000\ \text{MHz}
$$
其中的因子 2 来自 `A2W_PLLC_ANA1` 第 14 位（反馈预分频，Linux `clk-bcm2835` 里的 `fb_prediv_mask`）。之前漏算这个因子，以为 `CM_VPUDIV=2` 是 250 MHz，实际是 500 MHz，VPU 一按键就崩。

$$
f_{\text{CORE0}} = \frac{2000}{2} = 1000\ \text{MHz},\qquad
f_{\text{VPU}} = \frac{1000}{\texttt{CM\_VPUDIV}=4} = 250\ \text{MHz}
$$

切换顺序：先用晶振 + FRAC，再写 DIV，再换源到 PLLC_CORE0，最后置 `ENAB`。所有 CM/A2W/PM 寄存器的写入都要带密码 `0x5A000000`。

系统定时器重新从晶振分频，保持 1 MHz：
$$
\texttt{CM\_TIMERDIV} = (19\ll12)\,|\,819 \;\Rightarrow\; 19 + \tfrac{819}{4096} = 19.2,\qquad \frac{19.2\ \text{MHz}}{19.2} = 1\ \text{MHz}
$$

### 5.2 用定时器测出波特率

时钟切换后不直接假设 250 MHz，而是实测：设 `MU_BAUD=100`，连发 16 字节（160 位），用 `ST_CLO` 计时 $T$（µs）：
$$
T = \frac{160 \cdot 8 \cdot 101}{f}\ \Rightarrow\ f = \frac{129280}{T}\ \text{MHz}
$$
$$
\texttt{MU\_BAUD} = \frac{f}{8\cdot115200} - 1 = \frac{140278}{T} - 1
$$
实测 $T=\texttt{0x20B}=523\ \mu\text{s}$，得到 $\texttt{MU\_BAUD}=267$（`0x10B`），对应 $f\approx247\ \text{MHz}$。除法由 32 步移位相减的 `udiv` 子程序完成。

---

## 6. 电源域、外设时钟与 WiFi 供电

BCM283x 的每个大模块都有自己的电源域。**访问没上电的模块会卡死总线**，本项目吃过两次亏：dwc2 的同步外部中止，以及 V3D 把 VPU 卡死。

通用上电流程（`wait_powok` + `complete_powerup`）：
$$
\texttt{POWUP} \rightarrow \text{等 } \texttt{POWOK}\ (\text{CFG}=1..3 \text{ 逐级加大电流})
\rightarrow \texttt{ISPOW} \rightarrow \texttt{MEMREP} \rightarrow \text{等 } \texttt{MRDONE} \rightarrow \texttt{ISFUNC}
$$

| 域 | 寄存器 | 额外步骤 | 报告值 |
|---|---|---|---|
| IMAGE（PERII、USB、H264、ISP） | `PM_IMAGE 0x7E100108` | 两遍上电；`PERIRSTN` 复位外设；`PM_USB.CTRLEN`；USB PHY 时钟 `A2W_XOSC.USBEN` | `0x3107F` |
| GRAFX（V3D） | `PM_GRAFX 0x7E10010C` | V3D 时钟 $1000/4=250$ MHz；复位期间先给一个时钟脉冲；释放 `V3DRSTN`；打开 ASB 主桥 `0x7E00A00C`、从桥 `0x7E00A008` | `0x1107F` |
| PROC（ARM） | `PM_PROC 0x7E100110` | 见第 7 节 | `0x107F` |

`0x107F` 的低 7 位依次是 POWUP、POWOK、ISPOW、MEMREP、MRDONE、ISFUNC、复位释放，全部为 1；`[17:16]` 是 CFG。

### 6.0 总表：每个硬件怎么上电、寄存器怎么配

所有 `CM_*`、`A2W_*`、`PM_*` 寄存器的写入值都要带密码 $\texttt{PASSWD}=\texttt{0x5A000000}$（`bootcode.lst` 里显示为 `PASSWD | x`），表里只写 $x$。最后一列是 `bootcode.lst` 里可以搜的函数名，那里有逐条指令。

| 硬件 | 电源 / 复位 | 时钟 | 关键寄存器与写入值 | 代码（`bootcode.lst` 搜） |
|---|---|---|---|---|
| VPU 核 | Boot ROM 已上电；`version` 的 bit16 区分核 0/1，核 1 停住 | 先 `CM_VPUCTL=OSC`、`CM_VPUDIV=1<<12`，即 19.2 MHz；按键后 PLLC_CORE0/4 = 250 MHz | 见 2.2、5.1 | `stage1.py:<module>`、`ARM.pllc_250` |
| mini UART | `AUX_ENABLES=1` | VPU 时钟 | `GPFSEL1` GPIO14/15=ALT5，`GPPUD=0`；`MU_LCR=3`（8 位），`MU_BAUD=20`（19.2 MHz），切 PLLC 后实测为 267 | `stage1.py:<module>`、`ARM.set_baud` |
| SDHOST（SD 卡） | 无单独电源域；`SDVDD=0` 复位主机，20 ms 后 `SDVDD=1` 给卡供电 | 核心时钟 19.2 MHz：识别期 `SDCDIV=46`，$19.2/(46+2)=400$ kHz；之后 `SDCDIV=2`，$19.2/4=4.8$ MHz | `GPFSEL4/5` GPIO48–53 = ALT0，`GPPUD=2`+`GPPUDCLK1` 给 49–53 上拉；`SDEDM` FIFO 阈值 4；`SDHCFG=0xB`；CMD0/8/55+41/2/3/7(/16) | `SD.init`、`SD.cmd`、`SD.read_sector` |
| LPDDR2 SDRAM | `PM_SMPS`、`A2W_SMPS_LDO`；`A2W_XOSC.DDREN` | 先晶振，后 DDR PLL 400 MHz | `SD_CS`、`SD_SA..SE`、`PT1/PT2`；MR2=4、MR10、MR3=3 | `DRAM.run`、`DRAM.selftest` |
| PLLC | — | $2\cdot19.2\cdot(52+\tfrac{87380}{2^{20}})=2000$ MHz | `A2W_PLLC_ANA*`、`CTRL`、`FRAC`；`CORE0=2`；`PER=4` 加 `CM_PLLC.LOADPER` | `ARM.pllc_250` |
| IMAGE 域（USB 等） | `PM_IMAGE` 两遍上电，`PERIRSTN`；`PM_USB.CTRLEN` | `A2W_XOSC.USBEN` | 报告 `PM_IMAGE=0x3107F` | `ARM.power_image_usb` |
| GRAFX 域（V3D） | `PM_GRAFX` 上电，释放 `V3DRSTN`，开 ASB 桥 | `CM_V3D`：PLLC_CORE0/4 = 250 MHz | 报告 `PM_GRAFX=0x1107F` | `ARM.power_grafx`、`ARM.asb_enable` |
| Arasan EMMC（WiFi SDIO） | 无单独电源域 | `CM_EMMCCTL`=源 5（PLLC_PER），`CM_EMMCDIV=2<<12`，即 250 MHz | 见 6.2 | `ARM.emmc_clock` |
| WiFi 32 kHz 时钟 | — | `CM_GP2CTL=0x291`，`CM_GP2DIV=0x249F00` | `GPFSEL4` GPIO43 = ALT0 | `ARM.wifi_power` |
| WiFi 芯片电源 WL_ON | FXL6408 第 1 线 | — | I2C 写 `OUT=02`、`DIR=02`、`HIZ=FD`，见 6.4 | `ARM.exp_write` |
| ACT 灯 | — | — | `GPFSEL2` GPIO29 输出，`GPSET0` | `ARM.wifi_power` |
| HDMI 电源域 | `PM_HDMI`：置 `RSTDR`、置 `CTRLEN`、清 `LDOPD`，等 200 µs 后清 `RSTDR` | — | `A2W_HDMI_CTL3..0 = 40, 18008e, 11c00, 470238` | `Display.hdmi_power` |
| HSM（HDMI 状态机） | — | PLLD 锁定时与官方相同：PLLD_PER/(3+224/4096) ≈ 163.7 MHz，MASH 1；否则 PLLC_PER/4 = 125 MHz | `CM_HSMCTL=0x216`、`CM_HSMDIV=0x30E0`（或 `0x15`、`4<<12`） | `Display.hsm_clock` |
| PLLH（像素时钟） | `CM_PLLH.ANARST` → 写参数 → 上电 → 等 `CM_LOCK.FLOCKH` | 756 MHz，PIX/3/10 = 25.2 MHz | 见 6.6 | `Display.pllh` |
| HDMI 核心 + PHY | `HD_M_CTL` 软复位，`HDMI_SW_RESET`，`TX_PHY_RESET` | HSM、PLLH | 时序见 6.6 | `Display.hdmi_configure`、`Display.hdmi_enable` |
| PixelValve 2 | — | 像素时钟 | 时序见 6.6 | `Display.pixel_valve` |
| HVS | 没有单独的上电步骤 | 核心时钟 | display list 写在 `0x7E402000`，见 6.6 | `Display.hvs` |
| PROC 域（ARM） | `PM_PROC` 上电；`ARM_CONTROL0/1`；ASB 桥 | PLLB 939 MHz / 2 | 见第 7 节 | `ARM.start` |

### 6.1 按键后的初始化顺序（`stage1.py: key_got`）

$$
\texttt{pllc\_250} \rightarrow \texttt{set\_baud} \rightarrow \texttt{power\_image\_usb} \rightarrow \texttt{power\_grafx}
\rightarrow \texttt{emmc\_clock} \rightarrow \texttt{plld} \rightarrow \texttt{wifi\_power} \rightarrow \texttt{Display.init} \rightarrow \texttt{start} \rightarrow \texttt{serve}
$$

顺序有依赖关系：
- `emmc_clock` 用的是 PLLC_PER，所以必须排在 `pllc_250` 之后。
- `plld` 启动 PLLD（VCO 2000 MHz，NDIV 52 + FRAC 87380，带反馈预分频），锁定（`CM_LOCK` bit11，100 ms 超时，失败码 `0x421`）后打开 PLLD_PER = 500 MHz。参考时钟由 `A2W_XOSC_CTRL.DDREN` 门控，SDRAM 初始化时已打开。报告里多一行 `PLLD step / CM_LOCK`。
- `wifi_power` 必须在 `start` 之前完成，ARM 起来时 WiFi 芯片才已经上电。
- `Display.init` 用到 PLLC_PER（HSM 时钟），也要在 `pllc_250` 之后；它不依赖 ARM，所以放在 `start` 之前，让内核一起来就能读到显示状态。`make DISPLAY=0` 可以把这一步整个去掉。

### 6.1.1 `power_image_usb` 逐条（`3c96`–`40c2`）

| 地址 | 写入 | 含义 |
|---|---|---|
| `3ca4` | `PM_USB = 0x5A000000`，等 200 ms | 密码 + 全 0：USB 域断电 |
| `3cce` | `r12 = PM_IMAGE \| 0x5A010000`；写；`r12 \|= 1`；写 | CFG=1，POWUP。密码从此留在 `r12` 里 |
| `3cf2` | 等 POWOK（bit1）1 ms，不到就依次换 CFG=1/2/3 | 失败 `0x411` |
| `3e00` | 清 POWUP；`\|= 0x30000`；`\|= 1` | 第二遍上电（CFG=3），失败 `0x412` |
| `3f38` | `\|= ISPOW(4)`；`\|= MEMREP(8)`；等 MRDONE（bit4）10 ms；`\|= ISFUNC(0x20)` | 失败 `0x413` |
| `3f9e` | `CM_PERIICTL = PASSWD\|0x40` → `PASSWD` → 2 µs → `PM_IMAGE \|= PERIRSTN(0x40)` → `CM_PERIICTL = PASSWD\|0x40` | 有时钟时放开域内外设复位 |
| `3ffa` | `PM_USB \|= CTRLEN(1)`，等 600 µs | 打开 USB 域 |
| `402c` | `A2W_XOSC_CTRL \|= USBEN(4)`；等 USBOK（bit14）10 ms | 失败 `0x414` |
| `407e` | `CM_TDCLKEN \|= USBDFT(0x800)` | USB 时钟使能 |
| `409a` | `A_PWR=r10`，`A_IMAGE=PM_IMAGE`，`A_USB=PM_USB` | 成功时 `0`、`0x3107F`、`1` |

### 6.2 PLLC_PER 与 EMMC（Arasan SDIO）时钟

`pllc_250` 最后还装载了 PLLC 的外设通道：
$$
f_{\text{PLLC\_PER}} = \frac{f_{\text{VCO}}}{\texttt{A2W\_PLLC\_PER}=4} = \frac{2000}{4} = 500\ \text{MHz}
$$
装载步骤：写 `A2W_PLLC_PER 0x7E102520`，再在 `CM_PLLC` 里脉冲一次 `LOADPER`（`0x40`），最后清掉 `HOLDPER`。

Arasan 主机控制器（WiFi 的 SDIO，GPIO34–39）的时钟：
$$
\texttt{CM\_EMMCCTL}=\text{源 }5\ (\text{PLLC\_PER}),\quad \texttt{CM\_EMMCDIV}=2\ll12
\;\Rightarrow\; f_{\text{EMMC}} = \frac{500}{2} = 250\ \text{MHz}
$$
这个值等于 mailbox 对时钟 1 报告的值，xv6 的 `arasan-sdio` 用它来算 SD 时钟分频。没有这个时钟时，主机的软复位位永远不会清零，日志里表现为 `arasan-sdio: host reset failed`。

### 6.3 GPCLK2：WiFi/BT 的 32.768 kHz 睡眠时钟

CYW43455 需要一个 32 kHz 的低功耗时钟，由 GPCLK2 经 GPIO43（ALT0）送出：
$$
\text{DIV} = \frac{19.2\ \text{MHz}}{32768\ \text{Hz}} = 585.9375 = 585 + \frac{3840}{4096}
$$
$$
\texttt{CM\_GP2DIV} = (585\ll12)\,|\,3840 = \texttt{0x249F00},\qquad
\texttt{CM\_GP2CTL} = \text{MASH}1\,|\,\text{ENAB}\,|\,\text{OSC} = \texttt{0x291}
$$
MASH 1 让分数分频按平均值输出。xv6 的 `i2c-scan` 读回 `GP2 291,249f00`，说明设置已经生效。

### 6.4 WL_ON：经 FXL6408 扩展器给 WiFi 芯片上电

Pi 3B+ 的 SoC GPIO 不够，WL_ON、BT_ON、电源红灯、LAN_RUN、摄像头电源等线都挂在一颗 **FXL6408**（8 位 I2C GPIO 扩展器）上。这颗芯片接在 VideoCore 专用的位操作 I2C 总线上：

| 项 | 值 |
|---|---|
| 总线 | SDA = GPIO46，SCL = GPIO47，外部上拉 |
| 地址 | FXL6408 在 `0x43`；另有一个器件在 `0x1b`，尚未识别 |
| ID 寄存器 `0x01` | `0xA2`：高 3 位 `101` 是 Fairchild 的厂商号；bit1 是复位标志，读一次就清零 |
| 线号（Linux `raspberrypi,firmware-gpio`） | 0 BT_ON，**1 WL_ON**，2 PWR_LED_R，3 LAN_RUN，5 CAM_GPIO0，6 CAM_GPIO1 |

FXL6408 上电后，8 根线全部是高阻输入（`DIR=0x00`，`HIZ=0xFF`），所以 WL_ON 被拉在低电平，WiFi 芯片不上电。这时 SDIO 的 CMD5 必然超时，`irq=0x18000` 就是命令超时。

`wifi_power()` 依次做三次寄存器写，先给电平、再打开驱动，这样线上不会出现毛刺：

| 顺序 | 寄存器 | 写入值 | 含义 |
|---|---|---|---|
| 1 | `0x05` OUT | `0x02` | 第 1 线输出电平为高 |
| 2 | `0x03` DIR | `0x02` | 第 1 线改为输出 |
| 3 | `0x07` HIZ | `0xFD` | 第 1 线退出高阻，其余线保持高阻 |

写完以后等 150 ms，让芯片完成上电。

**位操作 I2C 的实现方式。** 开漏总线的做法是：把引脚的输出锁存先用 `GPCLR1` 清成 0，之后
- 拉低一根线 = 把它的 FSEL 设成输出；
- 释放一根线 = 把它的 FSEL 设成输入，由外部上拉拉高。

因此每半个时钟周期，总线状态只取决于 `GPFSEL4` 里 GPIO46（位 20:18）和 GPIO47（位 23:21）两个字段。`ARM.i2c_steps()` 在 Python 里把三次写入预先展开成一张字段表：每次写是 START、3 个字节（每字节 8 位加 1 个 ACK 时钟，每位 3 步）、STOP，三次写共 261 步，表尾是 `0xFFFFFFFF`。VPU 端的 `exp_write()` 只是一个回放循环：
$$
\texttt{GPFSEL4} \leftarrow (\texttt{GPFSEL4} \;\&\; \lnot\,\texttt{0xFC0000}) \;|\; \text{tab}[i],\qquad \text{每步 } 5\ \mu\text{s}
$$
每 bit 3 步，即 15 µs，SCL 约 67 kHz，低于 FXL6408 的 400 kHz 上限。在 Python 里按电平解码这张表，得到的正是
`S 86 05 02 P  S 86 03 02 P  S 86 07 FD P`。表项的 bit 0 对应 GPIO40 的 FSEL 字段，这个字段从来不写，所以拿它当标记：bit 0 为 1 的步骤（每字节的第 9 个时钟）回放后读 `GPLEV1` bit14（SDA），为高说明 NACK，计数加一。开始前先在 `A_EXP` 存 `0xDEAD`，结束时写入 NACK 数，报告里显示 `FXL6408 WL_ON NACKs=0x0` 就说明 9 个字节全部被应答。

**内核侧还要再做一次上电时序。** VPU 把 WL_ON 拉高之后，WiFi 芯片在 Arasan 的引脚和 400 kHz 时钟准备好之前就已经开始上电，CMD5 依然超时。所以 xv6 在 `arasan_probe` 设好时钟之后调用 `fwexp_wifi_power()`，模仿 Linux `mmc-pwrseq-simple`：WL_ON 拉低 20 ms，再拉高，等 200 ms。这之后 SDIO 枚举、固件下载、WPA2、DHCP 都正常了。

**ARM 侧驱动扩展器。** 官方固件通过 mailbox tag `0x30041/0x38041`（读/写扩展 GPIO 128–135）替内核操作扩展器。我们的 VPU 进入 mailbox 服务后不再碰 GPIO46/47，所以在自写 bootcode 下（固件版本 `0x5F1E7C00`，`mbox_is_vpu_boot()`），`mbox_set_expgpio`/`mbox_get_expgpio` 改为调用 ARM 自己的位操作 I2C `fwexp_set`/`fwexp_get`。摄像头 IMX219 的电源 CAM_GPIO0（第 5 线）就是这样打开的，之前 IMX219 NACK 的原因正是这个 tag 只回"成功"、什么也没做。

用表回放，而不是把每一步都展开成指令，是为了控制代码大小：每步展开要 50 多字节，表里每步只占 4 字节。也没有用 `bl` 调子程序，因为 key_got 这一段代码不保存 `lr`。

### 6.5 ACT 指示灯

GPIO29 设为输出并置高，绿色 ACT 灯常亮，表示 VPU 已走到启动 ARM 之前。官方固件同样把 GPIO29 设成输出。

### 6.6 显示通路：HDMI 电源、HSM、PLLH、HDMI、PV2、HVS（`display_vpu.py`）

目标是在 VPU 里完成官方 start.elf 做的显示初始化：固定 640×480@60（CEA VIC 1），32 bpp，两块缓冲上下叠放在 `0x3C000000`（VC 内存开头），这正是 `bcm2708_fb` 向固件要的布局。顺序照抄 Linux vc4 驱动的 `vc4_crtc_atomic_enable`：

$$
\text{fill} \rightarrow \text{HDMI 电源} \rightarrow \text{HSM} \rightarrow \text{PLLH} \rightarrow
\text{HD\_M\_CTL 复位/使能} \rightarrow \underbrace{\text{检查}}_{\text{0x505}} \rightarrow \text{HDMI/PHY 复位与时序} \rightarrow \text{PV2} \rightarrow \text{HVS} \rightarrow \text{使能}
$$

每个等待都有超时；第一个超时把步骤码写进 `A_DSTEP`，报告里显示为 `display step`：

| 步骤码 | 含义 |
|---|---|
| `0x000` | 全部完成 |
| `0x501` | PLLH 100 ms 内没有锁定（`CM_LOCK.FLOCKH` = bit 12） |
| `0x502` | 写了 DVI 模式后 `HDMI_SCHED.HDMI_ACTIVE` 没有清零 |
| `0x503` | FIFO 重新对中 `RECENTER_DONE` 超时 |
| `0x504` | HVS 帧计数器 100 ms 不动 |
| `0x505` | HDMI 核心读回 `"dbus"`（`0x64627573`），不响应，后面的步骤全部跳过。检查放在 `HD_M_CTL` 软复位并置 `ENABLE` 之后（同 Linux 和 lk-overlay 的 `vc4_hdmi_reset`）；报告里另有一行 `HDMI_CORE_REV before HD_M_CTL / HD_M_CTL / after`，可以看出 ENABLE 前后核心是否开始响应 |

**1. 帧缓冲预填。** 用 `0xFF203060`（深蓝）填满两块缓冲：
$$
\text{FB\_SIZE} = \underbrace{640\cdot4}_{\text{PITCH}=2560} \times 480 \times 2 = 2\,457\,600\ \text{字节}
$$
写的是总线地址 $\texttt{0xC0000000}\,|\,\texttt{0x3C000000}=\texttt{0xFC000000}$（不经 L2 缓存）。链路一旦通了，屏幕先显示蓝色。

**2. HDMI 电源域**（`hdmi_power`，同 Linux `bcm2835-power.c`）：

| 步 | `PM_HDMI 0x7E100058` | 说明 |
|---|---|---|
| 1 | `|= RSTDR (bit19)` | 保持复位 |
| 2 | `|= CTRLEN (bit0)` | 打开控制 |
| 3 | `&= ~LDOPD (bit1)` | 打开 LDO |
| 4 | 等 200 µs，`&= ~RSTDR` | 放开复位，读回 `PM_HDMI=1`，与官方一致 |

接着写 HDMI 模拟部分（数值来自 librerpi/lk-overlay `hdmi.c`，按 3..0 的顺序写，同 PLL 的 ANA 寄存器）：

| 寄存器 | 地址 | 值 |
|---|---|---|
| `A2W_HDMI_CTL3` | `0x7E10208C` | `0x40` |
| `A2W_HDMI_CTL2` | `0x7E102088` | `0x18008E` |
| `A2W_HDMI_CTL1` | `0x7E102084` | `0x11C00` |
| `A2W_HDMI_CTL0` | `0x7E102080` | `0x470238` |

**3. HSM 时钟**（`hsm_clock`）。HDMI 状态机时钟，Linux 要求至少 120 MHz：
$$
\texttt{CM\_HSMCTL}=\text{源 }5\ (\text{PLLC\_PER}),\quad \texttt{CM\_HSMDIV}=4\ll12 \;\Rightarrow\; \frac{500}{4}=125\ \text{MHz}
$$
官方 start.elf 读回 `CM_HSMCTL=0x2D6`（源 6 = PLLD_PER，MASH 1）、`CM_HSMDIV=0x30E0`：
$$
\text{DIV} = 3 + \frac{\texttt{0x0E0}}{4096} = 3.0547,\qquad \frac{500}{3.0547}\approx 164\ \text{MHz}
$$

**4. PLLH**（`pllh`，同 Linux `bcm2835_pll_off / set_rate / on`）：

| 步 | 寄存器 | 写入值 $x$ | 说明 |
|---|---|---|---|
| 1 | `A2W_XOSC_CTRL` | `|= 0x3` | 晶振送给 PLL 和 HDMI（`PLLCEN`、`HDMIEN`） |
| 2 | `CM_PLLH 0x7E101110` | `0x100` | `ANARST`，模拟部分复位 |
| 3 | `A2W_PLLH_CTRL 0x7E102160` | `0x11027` | NDIV=39，PDIV=1，`PWRDN` |
| 4 | `A2W_PLLH_ANA3..0 0x7E10207C..70` | `0, 0, 0xC, 0x900000` | 按 3→0 写，写 ANA0 时整组生效；数值与官方读回一致 |
| 5 | `A2W_PLLH_FRAC 0x7E102260` | `0x60000` | 393216 |
| 6 | `A2W_PLLH_CTRL` | `0x11027` → `0x1027` | 清 `PWRDN`，上电 |
| 7 | `CM_PLLH` | `0` | 放开 `ANARST` |
| 8 | 等 `CM_LOCK 0x7E101114` bit12 | — | 超时 100 ms → `0x501` |
| 9 | `A2W_PLLH_CTRL` | `0x21027` | `PRST_DISABLE` |
| 10 | `A2W_PLLH_PIX 0x7E102560` | `3` | PIX 通道 ÷3 |
| 11 | `CM_PLLH` | `1` → `0` | `LOADPIX` 脉冲，装载分频 |

$$
f_{\text{VCO}} = 19.2\ \text{MHz}\times\Big(39+\frac{393216}{2^{20}}\Big) = 19.2\times39.375 = 756\ \text{MHz}
$$
$$
f_{\text{pixel}} = \frac{756}{\texttt{PIX}=3} \cdot \frac{1}{10} = 25.2\ \text{MHz},\qquad
\frac{25.2\ \text{MHz}}{(640+16+96+48)(480+10+2+33)} = \frac{25.2\times10^6}{800\times525} = 60\ \text{Hz}
$$
PIX 后面还有一个固定的 ÷10（HDMI 的 10 位 TMDS 字符）。最早按 Linux 的做法把 VCO 设成 $25.2\times10\times6=1510.5$ MHz，用官方的模拟参数永远锁不上；降到 756 MHz 后锁定，读回 `CM_LOCK=0x1616`（bit12 = PLLH）。

**5. HDMI 核心与 PHY**（`hdmi_configure`，同 `vc4_hdmi_reset`、`vc4_hdmi_phy_init`）：

| 寄存器 | 地址 | 值 | 说明 |
|---|---|---|---|
| `HD_M_CTL` | `0x7E80800C` | `4` → `0` → `1` | 软复位，然后 `ENABLE` |
| `HDMI_SW_RESET` | `0x7E902004` | `3` → `0` | HDMI 与格式检测复位 |
| `HDMI_TX_PHY_RESET` | `0x7E9022C0` | `0xF0000` → `0` | PHY 复位 |
| `HDMI_SCHED` | `0x7E9020C0` | `|= (1<<15)|(1<<5)` | `MANUAL_FORMAT`、`IGNORE_VSYNC_PREDICTS` |
| `HDMI_HORZA` | `+0xC4` | `640` | 有效宽度；负极性同步，不设 POS 位 |
| `HDMI_HORZB` | `+0xC8` | `(48<<20)|(96<<10)|16 = 0x03018010` | HBP、HSYNC、HFP |
| `HDMI_VERTA0/1` | `+0xCC/+0xD4` | `(2<<20)|(10<<13)|480 = 0x002141E0` | VSYNC、VFP、有效高度 |
| `HDMI_VERTB0/1` | `+0xD0/+0xD8` | `33` | VBP |

**6. PixelValve 2**（`pixel_valve`，同 `vc4_crtc_config_pv`），基址 `0x7E807000`：

| 寄存器 | 偏移 | 值 |
|---|---|---|
| `PV_V_CONTROL` | `+0x04` | `0`，最后设 `CONTINUOUS (bit1)` |
| `PV_CONTROL` | `+0x00` | `0` → `FIFO_CLR` → `FIFO_CLR | 0x16F004` |
| `PV_HORZA` | `+0x0C` | `(48<<16)|96 = 0x00300060` |
| `PV_HORZB` | `+0x10` | `(16<<16)|640 = 0x00100280` |
| `PV_VERTA` | `+0x14` | `(33<<16)|2 = 0x00210002` |
| `PV_VERTB` | `+0x18` | `(10<<16)|480 = 0x000A01E0` |
| `PV_INTEN` | `+0x24` | `0` |

$\texttt{0x16F004} = (45\ll15)\,|\,\text{CLR\_AT\_START}\,|\,\text{TRIGGER\_UNDERFLOW}\,|\,\text{WAIT\_HSTART}\,|\,(\text{CLK\_SELECT}=1\ll2)$，其中 FIFO 阈值 $64-3\cdot6-1=45$，时钟选 HDMI。

**7. HVS**（`hvs`）。在 dlist 内存 `0x7E402000` 写 8 个字，通道 1（接 PV2）：

| 字 | 值 | 含义 |
|---|---|---|
| 0 | `0x47007817` | VALID，7 个字，ABGR 顺序，unity 缩放，RGBA8888 |
| 1 | `0xFF000000` | 位置 (0,0)，固定 alpha 255 |
| 2 | `0x41E00280` | 固定 alpha，高 480、宽 640 |
| 3 | `0xC0C0C0C0` | 上下文，HVS 自用 |
| 4 | `0xFC000000` | 帧缓冲指针（翻页时改这一个字） |
| 5 | `0xC0C0C0C0` | 指针上下文 |
| 6 | `2560` | PITCH |
| 7 | `0x80000000` | END |

然后：`DISPCTRL1` 复位通道，`DISPBASE1=0x2FFF1800`（输出 FIFO 划分同 Linux），`DISPBKGND1=AUTOHS`，`DISPLIST1=0`，`DISPCTRL` 置 `ENABLE`，最后 `DISPCTRL1=(1<<31)|(640<<12)|480=0x802801E0`。

**8. 使能**（`hdmi_enable`）：`HD_CSC_CTL=ORDER_BGR`（不做色彩转换）；`HDMI_FIFO_CTL.MASTER_SLAVE_N`；PV2 `EN` 和 `VIDEN`；`HD_VID_CTL=0xF8800000`（ENABLE、UNDERFLOW、帧计数复位、同步低有效、CLRRGB），清 `BLANKPIX`；关 RAM 包、`HDMI_SCHED.MODE_HDMI`（DVI 模式）；等 `HDMI_ACTIVE` 清零（`0x502`）；FIFO 重新对中两次（`0x503`）；最后等 HVS 帧计数器走动（`0x504`）。

**9. mailbox 帧缓冲。** VPU 应答 `bcm2708_fb`/vc4 firmware-KMS 的 tag（见 8.3）：分配固定返回 `0xFC000000` 和 2457600 字节；平移 `0x48009` 把 dlist 第 4 字改成 $\texttt{FB\_BUS} + y\cdot\text{PITCH}$；`0x4800E` 等 PV2 的 `VFP_START`（最长 50 ms）。

#### 6.6.1 目前的状态与官方对比（无显示器，2026-11-30 日志）

| 寄存器 | 官方 start.elf | 自写 bootcode | 结论 |
|---|---|---|---|
| `PM_HDMI` | `1` | `1` | 一致 |
| `A2W_XOSC_CTRL` | `ff0ff` | `ff0ff` | 一致 |
| `CM_HSMCTL / DIV` | `2d6 / 30e0`（PLLD_PER，约 164 MHz） | `295 / 4000`（PLLC_PER，125 MHz） | **不同，下一步要改的地方** |
| `A2W_PLLH_CTRL` | `2102d`（NDIV 45，864 MHz） | `21027`（NDIV 39 + FRAC，756 MHz） | 都锁定 |
| `PLLH_ANA0..3` | `900000, c, 0, 0` | `900000, c, 0, 0` | 一致 |
| `PLLH_PIX` | `100`（通道关闭，输出走复合视频） | `3` | 预期不同 |
| `CM_LOCK` | `1f1f` | `1616` | PLLH 已锁定 |
| `HD_M_CTL` | `f0` | `f0` | 一致 |
| `HDMI_REV` | `600` | **`64627573`（"dbus"）** | HDMI 核心不响应 |

结论：HDMI 核心所在的总线段对访问回 "dbus"，所以 `display step=0x505`，PV2/HVS 不打开。内核的 vc4 看到 PV2/HVS 不可用，退回 firmware KMS：帧缓冲能分配，xv6 能往里画，系统能进 shell，但**屏幕上没有图像**。在这之前，PV2/HVS 在 HDMI 核心不响应时也被打开过，那时内核在 `in` 处死机；加上 `0x505` 判断后不再死机，这和"死机是开显示造成的"这一判断吻合。

KMS 只是内核的接口，真正出图像仍然要 HVS → PV2 → HDMI 这条硬件链路工作。下一步：HSM 改用 PLLD_PER（必要时先起 PLLD），看 `HDMI_REV` 能否读到 `0x600`。

---

## 7. 启动 ARM（`arm_vpu.py: start`）

### 7.1 armstub

VPU 经 `0xC0000000` 把 `ARMSTUB` 的 26 个字写到 ARM 物理 0。

### 7.2 ARM 地址映射

`ARM_TRANSLATE` 有 64 项，每项映射 16 MB，项值是总线地址右移 21 位：
$$
\text{entry}_i = \frac{\texttt{0xC0000000} + i\cdot 2^{24}}{2^{21}},\quad i=0..61;\qquad
\text{entry}_{63} = \frac{\texttt{0x7E000000}}{2^{21}}
$$
所以
$$
\text{bus}(X) = \texttt{0xC0000000} + X\ \ (X<\texttt{0x3E000000}),\qquad
\texttt{0x3F00xxxx} \mapsto \texttt{0x7E00xxxx}
$$

`ARM_CONTROL0` 置位 `APROTPASS | SIZ1G | FULLPERI | AARCH64 | 0x8`：ARM 复位后进入 AArch64。

### 7.3 ARM 时钟 PLLB

$$
f_{\text{PLLB}} = 19.2 \times \left(48 + \frac{\texttt{0xEAAA8}}{2^{20}}\right) = 19.2 \times 48.9167 \approx 939.2\ \text{MHz},\qquad
f_{\text{ARM}} = \frac{939.2}{2} \approx 470\ \text{MHz}
$$
这个值也是 mailbox 对 ARM 时钟（id 3）返回的值。

### 7.4 上电与放开

1. `PM_PROC` 上电（同第 6 节的流程）。
2. `bridgeStart`：按 `BRESP_TAB` 循环写 `ARM_CONTROL0.BRESP`，两次 `ARMRSTN` 复位。
3. 清 `ARM_CONTROL1.REQSTOP`，ARM 开始从物理 0 取指。

### 7.5 `armstub_vpu.S`

```asm
mrs  x6, mpidr_el1 ; and x6, x6, #3       // 核号
ldr  x0, =19200000 ; msr cntfrq_el0, x0  // 通用定时器频率
mrs  x0, S3_1_C15_C2_1 ; orr x0, x0, #(1<<6) ; msr ...  // CPUECTLR.SMPEN
cbnz x6, 1f
  // 仅核 0：本地定时器用晶振，预分频 1:1 (0x40000000/0x40000008)
1: x0..x3 = 0                               // 不传 DTB
   br 0x80000                               // 四个核都跳进 xv6
```

### 7.6 xv6 `entry.S`

- 判断 `CurrentEL`：EL3 时设 `SCR_EL3=0x431`（RW、NS）、`HCR_EL2.RW`、`CNTHCTL_EL2`，然后 `eret` 到 EL1h。
- 设 `SCTLR_EL1`，核 0 继续执行，其余核等待 `secondary_release`。
- 没有 DTB 时 memblock 使用内置的内存布局：`0..PHYSTOP`，保留 `0..end`。

---

## 8. VPU 的 property mailbox 服务（`mbox_vpu.py`）

### 8.1 地址约定

ARM 写入的字：
$$
w = (\text{pa}\ \&\ \sim\texttt{0xF})\ |\ 8 \qquad (\text{通道 } 8 = \text{property})
$$
VPU 换算缓冲区地址：
$$
\text{buf} = (w\ \&\ \texttt{0x3FFFFFF0})\ |\ \texttt{0xC0000000}
$$

| 方向 | ARM 地址 | VPU 地址 |
|---|---|---|
| ARM→VPU（写） | `0x3F00B8A0` | `0x7E00B9A0` 读，状态 `0x7E00B9B8` |
| VPU→ARM（读） | `0x3F00B880` | `0x7E00B980` 写，状态 `0x7E00B998` |

### 8.2 主循环

```
serve:   di; 清零调试块(ARM 物理 0xF00), 写魔数 'MBVS'
wait:    stage=1
poll:    beat++ ; time = ST_CLO          ← 心跳
         if MAIL1 空 → poll
         w = MAIL1 ; count++
         if (w & 0xF) ≠ 8 → reply        ← 其它通道原样回
         buf 换算；检查 12 ≤ size ≤ 1024
tag:     while tag ≠ 0 且未越界:
             按 tag id 分派到 handler，写回值，置 tag 响应位 0x80000000|len
             下一个 tag = 当前 + 12 + 值长度，按 4 字节对齐
done:    buf[1] = 0x80000000              ← 整个消息成功
         回读整个缓冲区（确保写已到达 SDRAM）
reply:   stage=4；等 MAIL0 不满；MAIL0 = w；goto wait
```

下一个 tag 的地址：
$$
p_{\text{next}} = \big(p + 12 + \text{valsize} + 3\big)\ \&\ \sim 3
$$

### 8.3 已支持的 tag

| tag | 含义 | 回答 |
|---|---|---|
| `0x00000001` | 固件版本 | `0x5F1E7C00` |
| `0x00010002` | 板子版本 | `0xA020D3`（3B+） |
| `0x00010005/6` | ARM / VC 内存 | `0..0x3C000000` / `0x3C000000 + 48 MB` |
| `0x00020001 / 0x00028001` | 电源读 / 写 | 返回"已上电" |
| `0x00030002/4/7/47` | 时钟频率 | CORE/EMMC/V3D 250 MHz，UART 48 MHz，ARM 470 MHz |
| `0x00030030 / 0x00038030` | 电源域 | 返回"已上电"（真正的上电已在第 6 节完成） |
| `0x00030012` | 打开 QPU | 0 |
| `0x00030041/38041/30043/38043` | GPIO 扩展器 | VPU 只回"成功"；xv6 在自写 bootcode 下不发这些 tag，改由 ARM 位操作 I2C 直接驱动 FXL6408（见 6.4） |
| `0x00040001` | 分配帧缓冲 | 总线地址 `0xFC000000`，长度 2457600 |
| `0x00040008` | pitch | 2560 |
| `0x00040003/48003`、`0x00040004/48004` | 物理 / 虚拟尺寸 | 640×480 / 640×960（两块缓冲） |
| `0x00040005/48005`、`0x00040006/48006` | 色深 / 像素顺序 | 32 / 1（RGB） |
| `0x00040009 / 0x00048009` | 读 / 设虚拟偏移（翻页） | 设：$y$ 限制在 0..480，把 dlist 第 4 字改成 $\texttt{0xFC000000}+y\cdot2560$；读：由该字反算 $y$ |
| `0x0004800E` | 等 vsync | 轮询 PV2 `INTSTAT.VFP_START`，最多 50 ms |

未知 tag 保持不动（不置响应位），驱动按失败处理。

### 8.4 调试块（ARM 物理 `0xF00`）

| 字 | 内容 |
|---|---|
| 0 | 魔数 `0x4D425653`（'MBVS'） |
| 1 | 心跳 beat |
| 2 | 请求计数 |
| 3 | 阶段：1 等待，2 解析，3 回读，4 等 MAIL0 |
| 4/5 | 最后的 mailbox 字 / 最后的 tag |
| 6 | MAIL0 状态 |
| 7 | 最后一次轮询时的 `ST_CLO` |

xv6 的 `mbox.c` 在超时时打印这块内容；`mbox_vpu_watch()` 在每个 initcall 之后检查一次：
$$
\Delta t = \text{ST\_CLO}_{\text{now}} - d[7] > 50\,000\ \mu\text{s}\ \Rightarrow\ \text{报告 "VPU 在 \textit{xxx} 之后停止"}
$$
靠它定位到了 v3d 驱动读未上电的 V3D 寄存器这个根因（见第 9 节）。

---

## 9. 调试历程中的关键结论

| 现象 | 根因 | 修复 |
|---|---|---|
| puthex 无限输出 `0` | VPU ALU 指令不置标志位 | 循环里加 `cmp` |
| 终端看不到输出 | 打印发生在打开终端之前 | 每秒重复报告，直到按键 |
| 按键后 VPU 崩溃 | 漏了 PLLC 的 ×2 预分频，实际跑到 500 MHz | `CM_VPUDIV=4` |
| dwc2 同步外部中止 | USB 所在的 IMAGE 域没上电 | `power_image_usb()` |
| 所有 mailbox 超时 | ARM 读未上电的 V3D 寄存器，卡住总线，VPU 停住 | `power_grafx()`，ASB 地址改为 `0x08/0x0C` |
| `/init` 段错误 | mmcblk0p2 上的用户程序太旧（官方固件下同样出现） | 重写 fs.img |
| arasan `host reset failed` | EMMC 外设时钟没开 | 装载 PLLC_PER，`emmc_clock()` 给 250 MHz |
| SDIO CMD5 超时（`irq=0x18000`） | WL_ON 在 FXL6408 扩展器上，上电后是高阻，WiFi 芯片没电 | `wifi_power()` 经 GPIO46/47 位操作 I2C 写 OUT/DIR/HIZ |
| VPU 拉高 WL_ON 后 CMD5 仍超时 | WiFi 芯片在 SDIO 引脚和时钟就绪前上电 | 内核 `arasan_probe` 里做 pwrseq：WL_ON 低 20 ms 再高 |
| IMX219 摄像头 I2C NACK | 扩展器 tag 只回"成功"，CAM_GPIO0 没有真正拉高 | `mbox_set_expgpio` 在自写 bootcode 下调用 ARM 的 `fwexp_set` |
| 新 bootcode 串口毫无输出 | 用二分镜像（`bisect/`）排查，最后证实是 SD 卡烧录问题，与镜像大小、布局无关 | 重新烧录 |
| PLLH 不锁（`display step=0x501`），ANA1 读改写不生效 | VCO 1510.5 MHz 太高；ANA 要整组按 3..0 直接写 | VCO 756 MHz，PIX ÷3；ANA 直接写官方值 |
| 开显示后内核在 `in` 处死机 | HDMI 核心读回 "dbus"，此时打开 PV2/HVS | 先读 `HDMI_REV`，是 "dbus" 就跳过（`0x505`），现在能进 shell；HDMI 本身待修（6.6.1） |
| 大块 CMD53 数据 CRC 错（`irq=0x208000`） | 待查，怀疑 GPIO34–39 的上拉或驱动强度 | 暂时靠驱动降到 64 字节分块 |

---

## 10. 构建与安装

```sh
make -C vpu-boot            # 生成 bootcode.bin、bootcode.dis 和逐行解释的 bootcode.lst
make -C vpu-boot DISPLAY=0  # 不含显示初始化的版本
make -C vpu-boot install    # 拷到 /Volumes/bootfs，第一次会备份官方文件为 bootcode.bin.orig
make -C vpu-boot restore    # 恢复官方 bootcode.bin
make -C vpu-boot UART=probe # 测时钟用的版本（另有 sweep、pl011）
```

### 10.1 经 WiFi 用 tftpclient 更新 bootcode.bin

WiFi 在自写 bootcode 下能用之后，就不必每次拔 SD 卡了。在 Mac 上把 bootcode.bin 放进 TFTP 目录：
```sh
make -C vpu-boot install-tftp   # bootcode.bin -> /private/tftpboot/
                                # SD 卡已挂载时，顺带拷 bootcode.bin.orig（官方固件）
```
在 Pi 上的 xv6 shell 里执行：
```sh
tftpclient                                    # 默认：下载内核 kernel8-xv6_wifi.img
tftpclient 192.168.0.195 bootcode.bin         # 下载指定文件：我们的 VPU stage-1
tftpclient 192.168.0.195 bootcode.bin.orig bootcode.bin   # 第三个参数是本地文件名：换回官方固件
```
文件都写到 `/boot/<本地文件名>`，本地文件名默认和远端相同。服务器应答之后才会截断旧文件，所以服务器连不上时，原来的 bootcode.bin 保持不变。

**注意**：下载中途断掉，`/boot/bootcode.bin` 会是残缺的，下次上电 Boot ROM 起不来。这时只能拔卡，在 Mac 上执行 `make -C vpu-boot restore`。下载完成后，可以先 `ls /boot` 核对文件大小，再重启。

**许可**：`sdram_vpu.py` 和 `arm_vpu.py` 移植自 rpi-open-firmware，许可为 GPL-2.0-or-later；寄存器定义来自 Broadcom 以 BSD-3-Clause 发布的头文件。
