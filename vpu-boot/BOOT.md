# xv6 自写 bootcode.bin 启动过程代码解释（Raspberry Pi 3B+）

> 对应仓库 `xv6-aarch64` 分支 `VideoCore`，目录 `vpu-boot/`（截至提交 `ef33e5f`）。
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
             ├─ 8  IMAGE/USB、GRAFX/V3D 电源域上电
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
| `vc4dis.py` | 反汇编器，生成 `bootcode.dis` 用来核对编码 |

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

### 6.1 按键后的初始化顺序（`stage1.py: key_got`）

$$
\texttt{pllc\_250} \rightarrow \texttt{set\_baud} \rightarrow \texttt{power\_image\_usb} \rightarrow \texttt{power\_grafx}
\rightarrow \texttt{emmc\_clock} \rightarrow \texttt{wifi\_power} \rightarrow \texttt{start} \rightarrow \texttt{serve}
$$

顺序有依赖关系：
- `emmc_clock` 用的是 PLLC_PER，所以必须排在 `pllc_250` 之后。
- `wifi_power` 必须在 `start` 之前完成，ARM 起来时 WiFi 芯片才已经上电。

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
`S 86 05 02 P  S 86 03 02 P  S 86 07 FD P`。回放循环不检查 ACK：这三次写在开机后的默认状态下是确定的。xv6 的 `fwexp_wifi_power()` 会读回寄存器，WL_ON 已为高时打印 `WL_ON already high`，以此验证。

用表回放，而不是把每一步都展开成指令，是为了控制代码大小：每步展开要 50 多字节，表里每步只占 4 字节。也没有用 `bl` 调子程序，因为 key_got 这一段代码不保存 `lr`。

### 6.5 ACT 指示灯

GPIO29 设为输出并置高，绿色 ACT 灯常亮，表示 VPU 已走到启动 ARM 之前。官方固件同样把 GPIO29 设成输出。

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
| `0x00030041/38041/30043/38043` | GPIO 扩展器 | 只回"成功"，**还没有真正驱动** |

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
| 大块 CMD53 数据 CRC 错（`irq=0x208000`） | 待查，怀疑 GPIO34–39 的上拉或驱动强度 | 暂时靠驱动降到 64 字节分块 |

---

## 10. 构建与安装

```sh
make -C vpu-boot            # 生成 bootcode.bin 和 bootcode.dis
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
