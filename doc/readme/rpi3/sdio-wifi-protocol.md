# 树莓派 3 板载 Wi-Fi 的 SDIO 协议分层与代码对照

本文分析树莓派 3 板载 Wi-Fi 芯片（3B 是 **BCM43438 / CYW43438**，驱动里叫 BCM43430；3B+ 是
**BCM43455**）与 BCM2837 之间的 SDIO 通信协议。协议从物理线讲到 Broadcom 的 SDPCM/BCDC，每一项
都对应到本分支（`rpi3-lock` 派生的 `claude/rpi3-sdio-wifi-doc`）的 `文件:行号`，并标出
**已实现 / 部分实现 / 未实现**。

- 实现历史、WPA2、NAPI 和锁的演进见 [`../readme_sdio_wifi.md`](../readme_sdio_wifi.md)。本文不重复
  那些内容，只做“协议规范 ↔ 代码”的逐项对照和缺口清单。
- 图：`tools/rpi3_sdio_wifi_svg.py` 生成 `images/sdio-wifi-{layers,sequence,formats}.svg`。NAPI 图由 `tools/rpi3_sdio_napi_svg.py` 生成（第 18 节），总线驱动模型图由 `tools/rpi3_sdio_busmodel_svg.py` 生成（第 19 节）。
- 命令 trace：新增编译开关 `make SDIO_TRACE=1`（`include/kernel/sdio_trace.h`），QEMU 日志在
  `logs/qemu-sdio-trace1.log`。

> **QEMU 的限制**：QEMU `raspi3b` 模拟了 Arasan SDHCI 控制器（`0x3F300000`），但**没有模拟任何
> Wi-Fi 芯片**。SD 卡被 `sdhost`（GPIO48–53）占用后，SDHCI 总线上没有设备，所以在 QEMU 里只能
> 看到 CMD0 和超时的 CMD5（第 8 节）。F1/F2 及之后的各层必须在真机上验证。

![分层与实现状态](images/sdio-wifi-layers.svg)

---

## 0. 结论先行

| 层 | 状态 | 一句话 |
|---|---|---|
| 物理层 GPIO34–39 | 已实现 | ALT3，CMD/DAT 上拉，与 DTB 的 `sdio_pins` 一致 |
| Arasan SDHCI | 已实现（PIO 多块，可选系统 DMA） | 分频已修正；BCM2837 没有可用的 ADMA2（第 16 节） |
| CMD0/5/3/7 枚举 | 已实现 | 与 SDIO 规范顺序一致 |
| CMD52 | 已实现 | RAW（读后写）未用 |
| CMD53 | 已实现块模式 | F1 块 64、F2 块 512；字节模式只用于尾巴（第 16 节） |
| CCCR/FBR/CIS | 大部分已实现 | 设置 FBR 块大小，检查 SMB/SHS，可切换 50 MHz 高速；没有 abort |
| F1 backplane 窗口 | 已实现 | 缓存当前窗口，窗口不变就不发 3 条 CMD52 |
| 固件加载（CR4，BCM43455） | 已实现 | 3B+ 实机能连上 WPA2 网络 |
| 固件加载（CM3+SOCRAM，**BCM43438**） | **未实现** | 3B 上在 `brcmf_scan_cores` 失败（第 5.3 节） |
| SDPCM 帧 | 大部分已实现 | credit 流控（发送前最多等约 20 ms）、超帧拆分、坏头时 RF_TERM；`bus:rxglom` 置 0；没有 RX 序号检查 |
| BCDC ioctl/iovar | 已实现 | 一次只能有一个请求在等回复 |
| 事件 | 部分实现 | 只解析出 type/status/reason 并打印，不驱动状态机 |
| 数据通道 | 已实现 | 只有一个接口（ifidx 0），不看优先级 |

---

## 1. 硬件拓扑

```text
BCM2837 ─┬─ sdhost (0x3F202000, GPIO48-53) ── 外置 microSD（启动盘、根文件系统）
         └─ Arasan SDHCI "EMMC" (0x3F300000, GPIO34-39, IRQ 62)
                 │  CLK  CMD  DAT0  DAT1(中断)  DAT2  DAT3
                 ▼
            BCM43438 / BCM43455   ← WL_REG_ON 由 GPU 固件拉高
            ├─ SDIO device core：F0(CCCR) F1(backplane 桥) F2(帧 FIFO)
            ├─ ChipCommon 0x18000000（chipid、EROM 指针）
            ├─ CPU：CR4 + TCM（43455）或 CM3 + SOCRAM（43438）
            └─ D11 802.11 MAC/PHY
```

| 项目 | 代码 | 依据 |
|---|---|---|
| GPIO34–39 设为 ALT3 | `kernel/drivers/mmc/host/arasan_sdio.c:213-216` | DTB `sdio_pins`：pins 0x22..0x27，function 7(ALT3) |
| 上拉：CLK 不拉，CMD/DAT0-3 上拉（用 GPPUDCLK1） | `arasan_sdio.c:217-226` | DTB `brcm,pull = <0 2 2 2 2 2>` |
| 中断号 62（bank2 bit30） | `kernel/memlayout.h:66`，`kernel/arch/arm64/bcm2837.c:58,101`，`kernel/core/trap.c:209` | DTB `interrupts = <2 0x1e>` |
| WL_REG_ON 上电 | **未实现（依赖 GPU 固件）** | `firmware/bcm2710-rpi-3-b.dtb` 中没有 `wifi-pwrseq` 节点，上电由 VC 固件完成 |

上拉注释里记录过一个真机 bug：之前误用 GPPUDCLK0，导致 DAT1 浮空，每秒出现约 5 万次假卡中断。

---

## 2. SD/SDIO 物理与命令层

### 2.1 主机控制器怎样发一条命令

`arasan_request()`（`arasan_sdio.c:471`）：

1. 等 `STATUS.CMD_INHIBIT`（有数据时还要等 `DAT_INHIBIT`）清零（`:479-481`）。
2. 拼 `CMDTM`：bit29:24 是命令号，bit17:16 是响应类型（48 位），bit19/20 打开 CRC 和索引检查，
   bit21 表示有数据，bit4 表示读方向（`:483-505`）。
3. **R4 不检查 CRC 和索引**（`:488-490`）。R4 的 CRC 和索引字段都是全 1，打开检查会误报错误。
4. 写 `BLKSIZECNT`（块长和块数，最多 511 块；多块时置 `TM_MULTI_BLOCK`，SDIO 不用 auto CMD12），
   再写 `ARG1`、`CMDTM`（`:496-509`）。
5. 等 `CMD_DONE`，从 `RESP0` 取 32 位响应（`:510-512`）。
6. 有数据时，每块等一次 `READ_RDY` 或 `WRITE_RDY`，CPU 逐字搬 `EMMC_DATA`（`arasan_pio_transfer`，
   `:327`），最后等 `DATA_DONE`。`ARASAN_DMA=1` 时改用系统 DMA（`arasan_dma_transfer`，`:377`）。
7. 失败时打印 `status/irq/c1`，然后复位 CMD 线和 DAT 线（`:528-535`）。

时钟：通过邮箱取 EMMC 基频（`mailbox_clock`，`:163`；实机是 200 MHz），按 SDHCI 3.0 的
10 位分频 `SDCLK = base / (2N)` 计算（`clock_divider`，`:255`）。枚举用 400 kHz，之后由
`sdio_set_speed()`（`sdio.c:553`）选 25 MHz 或 50 MHz。

> 以前的 `clock_divider` 把 N 取成 2 的幂，又按 `base / N` 估算频率，所以实机上标称的
> “25 MHz”其实只有 200 / (2×8) = **12.5 MHz**，标称的 400 kHz 其实是 195 kHz。

**未实现**：Read-Wait、CMD52 abort（CCCR 0x06）以及出错后的卡侧恢复。

### 2.2 初始化序列：CMD0 → CMD5 → CMD3 → CMD7

`sdio_scan_host()`（`kernel/drivers/mmc/core/sdio.c:595`）：

| 步骤 | 命令 / 参数 | 响应 | 代码 | 说明 |
|---|---|---|---|---|
| 1 | CMD0 GO_IDLE_STATE, arg 0 | 无 | `sdio.c:607` | 软件复位 |
| 2 | CMD5 IO_SEND_OP_COND, arg 0 | R4 | `sdio.c:608-613` | 询问：功能数 = R4[30:28]，为 0 则不是 SDIO 卡 |
| 3 | CMD5, arg = OCR[23:0]，最多 1000 次 | R4 | `sdio.c:616-627` | 一直重发到 R4[31] C/IORDY = 1 |
| 4 | CMD3 SEND_RELATIVE_ADDR | R6 | `sdio.c:629-631` | R6[31:16] = RCA |
| 5 | CMD7 SELECT_CARD, arg = RCA<<16 | R1b | `sdio.c:633` | 选中后进入 CMD 状态，之后才能发 CMD52/53 |
| 6 | CMD52 读写 CCCR 0x07 低 2 位 = 2 | R5 | `sdio.c:637-643` | 切到 4 位总线，主机同步设置 `CONTROL0.4BIT`（`arasan_sdio.c:272`） |
| 7 | CMD52 读 FBR(fn)+0x00 和 +0x09..0x0b | R5 | `sdio.c:677-684` | 功能类别、CIS 指针 |
| 8 | CMD52 逐字节读 CIS 元组 | R5 | `sdio.c:466`（`read_cis_id`） | 找 `CISTPL_MANFID(0x20)`，得到厂商 02d0 和设备 a9a6/a9bf |

规范里的几项本驱动没有做：

- **没有区分 combo 卡（R4 MP 位）**。板载芯片 MP=0，不受影响。
- **没有读 CCCR 0x00/0x08**（SDIO 版本、能力位 SMB/S4MI/LSC），也没有据此决定能否用块模式。
- CMD3 的 R6 状态位（`[15:0]`）没有检查。

### 2.3 R4 / R5 / R6 响应

图见 `images/sdio-wifi-formats.svg`。`RESP0` 是 48 位响应帧中间的 32 位。

- **R4**（CMD5）：`[31]` C（IORDY），`[30:28]` I/O 功能数，`[27]` MP（是否还有存储部分），
  `[23:0]` I/O OCR（电压窗口）。没有 CRC。
- **R5**（CMD52/CMD53）：`[15:8]` 状态标志，`[7:0]` 数据。状态标志的位：
  bit15 `COM_CRC_ERROR`、bit14 `ILLEGAL_COMMAND`、bit13:12 `IO_CURRENT_STATE`（0 DIS，
  1 CMD，2 TRN）、bit11 `ERROR`、bit9 `FUNCTION_NUMBER`、bit8 `OUT_OF_RANGE`。
  代码用 `response & 0xcb00` 判断错误（`sdio.c:256`、`sdio.c:294`），正好覆盖除状态以外的全部
  错误位。
- **R6**（CMD3）：`[31:16]` RCA，`[15:0]` 卡状态的部分位。

### 2.4 CMD52 IO_RW_DIRECT

```text
bit 31     R/W        1 = 写
bit 30:28  功能号      0..7
bit 27     RAW        读后写回（本仓库为 0）
bit 25:9   寄存器地址  17 位
bit 7:0    写入的数据（读时为 0）；读出的数据在 R5[7:0]
```

代码：`cmd52_host()`（`sdio.c:247-259`），参数拼装在 `sdio.c:253-254`。CMD52 完全不用 DAT 线，
数据随命令和响应在 CMD 线上传输，所以它可以在 F2 正在传数据之外的任何时候用来读中断状态。

示例（用代码公式计算）：

| 操作 | arg |
|---|---|
| 读 F0 0x05 INT_PENDING | `0x00000a00` |
| 写 F0 0x07 ← 0x02（4 位总线） | `0x80000e02` |
| 写 F1 0x1000a ← 0x80（SBADDRLOW） | `0x92001480` |
| 写 F1 0x1000e ← 0x28（ALP_AVAIL_REQ \| HW_CLKREQ_OFF） | `0x92001c28` |

### 2.5 CMD53 IO_RW_EXTENDED

```text
bit 31     R/W
bit 30:28  功能号
bit 27     块模式     0 = 字节模式，1 = 块模式
bit 26     OP         1 = 地址自增（内存窗口），0 = 地址固定（FIFO）
bit 25:9   起始地址
bit 8:0    字节模式：字节数（0 表示 512）；块模式：块数（0 表示不限，直到 abort）
```

代码：`sdio_cmd53()`（`sdio.c:271-297`）。

- 字节模式：`sdio_cmd53()`，`len` 为 1..512。块模式：`sdio_cmd53_blocks()`（`sdio.c:303`），
  每块长度取 FBR 里设置的块大小，一次最多 511 块。
- `sdio_rw()`（`sdio.c:337`）照 Linux 的 `sdio_io_rw_ext_helper()`：整块走块模式，剩下的尾巴走
  字节模式，每次不超过 `func->max_byte`。
- 字节模式下，一次传输的长度由 `BLKSIZECNT` 的块长给出（`arasan_sdio.c:496`）。
- 块大小：`sdio_set_block_size()`（`sdio.c:382`）用 CMD52 写 FBR(fn)+0x10/0x11 并读回。
  brcmfmac 设 F1 = 64、F2 = 512（与 Linux 相同）。只有卡在 CCCR 0x08 报告 SMB、主机支持多块时
  才打开块模式。
- **64 B 上限的原因**（详见第 16.1 节）：以前从没写过 F1 块大小，却发 128–512 B 的 F1 字节模式
  CMD53，实机报数据 CRC 错误，减到 64 B 才正常；64 正好是 F1 的块大小。现在 F1 字节模式最多
  64 B，更长的部分全部走块模式。

示例：

| 操作 | arg |
|---|---|
| 写 F1 0x9A00，512 B，地址自增（固件一块） | `0x95340000` |
| 读 F1 0x8000，4 B（窗口内偏移 0 = chipid） | `0x15000004` |
| 写 F2 0x8000，288 B，地址固定（"ver" 请求） | `0xa1000120` |
| 读 F2 0x8000，64 B，地址固定（收帧头） | `0x21000040` |

---

## 3. CCCR / FBR / 功能 0、1、2

### 3.1 CCCR（功能 0，地址 0x00–0xFF）

| 地址 | 名称 | 本仓库用法 | 代码 |
|---|---|---|---|
| 0x00 | CCCR/SDIO 版本 | 未读 | — |
| 0x02 | I/O Enable（IOEx） | 置 bit1（F1），F2 在固件起来后置 bit2 | `sdio.c:405-428`（`sdio_enable_func`） |
| 0x03 | I/O Ready（IORx） | 轮询，最多 3 秒 | `sdio.c:416-426` |
| 0x04 | Int Enable（IENx） | bit0 主开关 IENM + bit1（F1） | `sdio.c:431-440`（`sdio_claim_irq`） |
| 0x05 | Int Pending | 每次中断先读它，bit1=0 判为伪中断 | `sdio.c:445-450`；`brcmfmac.c:1442-1446` |
| 0x06 | I/O Abort | **未实现** | — |
| 0x07 | Bus Interface Control | bit1:0 = 2（4 位） | `sdio.c:637-643` |
| 0x08 | Card Capability（SMB/S4MI/LSC…） | **未读** | — |
| 0x09–0x0B | Common CIS 指针 | 未读（直接读各功能的 CIS） | — |
| 0x10–0x11 | F0 块大小 | **未设置** | — |
| 0x12 | Power Control | **未实现** | — |
| 0x13 | Bus Speed Select（高速） | **未实现** | — |
| 0xF0–0xFF | Broadcom 厂商区（如 SEPINT 带外中断） | 未用，中断走 DAT1 带内 | — |

### 3.2 FBR（功能 n 的基本寄存器，地址 n×0x100）

| 偏移 | 内容 | 本仓库 |
|---|---|---|
| +0x00 | 标准功能类别（低 4 位） | 已读（`sdio.c:677`），Broadcom 为 0 |
| +0x09–0x0B | 本功能 CIS 指针（24 位） | 已读（`sdio.c:679-683`） |
| +0x10–0x11 | 块大小 | **未写**（只保存在 `f->block_size`，`sdio.c:674`） |

### 3.3 三个功能各管什么

| 功能 | 由谁实现 | 作用 | 本仓库何时打开 |
|---|---|---|---|
| F0 | SDIO core 硬件 | 规范寄存器 CCCR/FBR/CIS | 总是可用 |
| F1 | SDIO core 硬件 | 地址 0x0000–0x7FFF 是 32 KB **backplane 窗口**；0x10000 以上是 Broadcom 的 F1 控制寄存器（SBADDR、CHIPCLKCSR、WATERMARK…） | `brcmf_probe` 一开始（`brcmfmac.c:2516`） |
| F2 | SDIO core + 固件 DMA | **帧 FIFO**，SDPCM 帧的收发通道；地址只是入口，没有可寻址的存储 | 固件跑起来之后（`brcmfmac.c:1023`），因为 IOR2 由固件置位 |

### 3.4 中断使能

中断链路一共有四道开关，任何一道关着，CPU 都收不到中断：

```text
芯片 SDIO core INTSTATUS(+0x20) & HOSTINTMASK(+0x24)   brcmfmac.c:1028 写 0xf0|bit29
  → F1 中断 → CCCR 0x05 bit1
  & CCCR 0x04 (IENM | IEN1)                            sdio.c:431，在 brcmfmac.c:2157 调用
  → 在中断周期内拉低 DAT1
  → Arasan INTERRUPT.CARD_INT & IRPT_EN                arasan_sdio.c:639 / :404
  → GIC IRQ 62 → arasan_sdio_irq()                     arasan_sdio.c:647 → NAPI
```

清零的顺序（先 W1C 清 INTSTATUS，再把 F2 读空）见 `../readme_sdio_wifi.md` 22.6 节。
代码在 `brcmfmac.c:1426-1577`（收帧）和 `brcmfmac.c:1753-1792`（NAPI 结束时重开或延后重开中断）。

**伪中断的处理。** Arasan 偶尔会报一次卡中断，但 CCCR INT_PENDING 里 F1 并没有中断，这就是伪中断。
以前只要遇到一次伪中断，就把 SDIO 中断屏蔽一个 tick（10 ms）。这样能防住中断风暴，但如果下一帧
恰好在这 10 ms 内到达，就要等到 tick 结束才会被读出。TFTP 这类收一块、回一个 ACK 的协议，每块
都可能被拖慢 10 ms，速度会被压到约 50 KB/s。现在的规则是：

| 情况 | 处理 |
|---|---|
| 零星一次伪中断 | 立刻重新打开中断，不等待 |
| 连续 `BRCMF_SPURIOUS_BURST`（8）次伪中断 | 判定为中断风暴，屏蔽一个 tick；每个 tick 最多花 8 条 CMD52 |
| 收到真实中断（INT_PENDING 有 F1） | 连续计数清零 |

用 `make SDIO_TRACE=1` 编译后，每次进入风暴屏蔽（按 1、2、4、8… 次抽样打印）会输出
`sdio-irq: spurious=<总数> deferred=<屏蔽次数>`，可以在实板上看伪中断有多频繁。

---

## 4. Broadcom 层：backplane 窗口（SBADDR）

芯片内部所有核都挂在一条 32 位 AXI backplane 上，主机只能通过 F1 的 32 KB 窗口去看它：

```text
backplane 地址 A
  窗口基址 = A & 0xffff8000
  SBADDRLOW  (F1 0x1000a) = 基址 bit15:8
  SBADDRMID  (F1 0x1000b) = 基址 bit23:16
  SBADDRHIGH (F1 0x1000c) = 基址 bit31:24
  CMD53 F1 地址 = (A & 0x7fff) | 0x8000      ← 0x8000 表示按 32 位访问
```

| 操作 | 代码 |
|---|---|
| 设窗口：3 条 CMD52 | `brcmf_set_backplane_window`，`brcmfmac.c:444-467` |
| 读 32 位：设窗口 + 4 B CMD53 | `brcmf_backplane_read32`，`brcmfmac.c:470-486` |
| 读写一段：按窗口边界和传输上限切块 | `brcmf_backplane_transfer`，`brcmfmac.c:532-567` |
| ALP 时钟：CHIPCLKCSR(F1 0x1000e) 写 0x28，等 bit6 ALP_AVAIL，再写 0x21 强制 ALP | `brcmf_clock_prepare`，`brcmfmac.c:581-602` |
| chipid：读 0x18000000，`[15:0]` 是芯片号，`[19:16]` 是版本 | `brcmfmac.c:2543-2550` |
| EROM：读 0x180000fc 得到 EROM 地址，再逐条解析 DMP 描述符 | `brcmf_scan_cores`，`brcmfmac.c:682-731`；`brcmf_erom_regaddr`，`:615` |
| 核复位：wrapper 的 IOCTL(+0x408) 和 RESET_CTL(+0x800) | `brcmf_core_disable/reset`，`brcmfmac.c:762,791` |

注意：**窗口没有缓存**。每次 32 位读写都要额外发 3 条 CMD52，F2 每次收发也要先把窗口设回
ChipCommon（`brcmfmac.c:1083`）。Linux 会记住当前窗口，只在改变时才重写。

---

## 5. 加载固件和 NVRAM

### 5.1 BCM43455（3B+，CR4 内核）的流程——已实现

| 步 | 动作 | 代码 |
|---|---|---|
| 1 | 从 FAT32 启动分区打开 `BCM43455.BIN/.TXT/.CLM` | `brcmf_load_firmware`，`brcmfmac.c:433`；选择逻辑 `:2556-2570` |
| 2 | 扫描 EROM，找到 ChipCommon(0x800)、SDIO dev(0x829)、ARM CR4(0x83e)、D11(0x812) | `brcmfmac.c:682` |
| 3 | 读 CR4 的 CAP、BANKIDX/BANKINFO，计算 TCM 大小；RAM 基址写死为 `0x198000` | `brcmf_get_raminfo`，`brcmfmac.c:734-759` |
| 4 | 停 CPU：CR4 wrapper IOCTL 置 CPUHALT，D11 保持复位 | `brcmf_set_passive`，`brcmfmac.c:817-840` |
| 5 | 把 BIN 按 512 B 一块写到 `rambase`；记下第一个字（复位向量）并回读校验 | `brcmf_write_firmware`，`brcmfmac.c:843-909` |
| 6 | NVRAM：去掉注释和空行 → `key=value\0…\0`，按 4 字节对齐，末尾加 token `(~n<<16)|n`（n 为字数） | `brcmf_prepare_nvram`，`brcmfmac.c:912-968` |
| 7 | NVRAM 写到 `rambase + ramsize - len`，回读 token 校验 | `brcmf_write_nvram`，`brcmfmac.c:971-991` |
| 8 | 清 INTSTATUS，把复位向量写到 backplane 地址 0，解除 CPUHALT | `brcmf_set_active`，`brcmfmac.c:994-1005` |
| 9 | 打开 F2（见第 6 节） | `brcmf_start_f2`，`brcmfmac.c:1008` |
| 10 | 固件运行后，用 iovar `clmload` 分 1 KB 下发 CLM（地区和功率表） | `brcmf_download_clm`，`brcmfmac.c:2077` |

### 5.2 时钟

- ALP 时钟（低功耗时钟）：会等待 ALP_AVAIL（`brcmfmac.c:581`）。
- HT 时钟（高速时钟）：`brcmf_start_f2` 只是置上 `FORCE_HT`（`brcmfmac.c:1015-1018`），**没有轮询
  HT_AVAIL（bit7）**。Linux 会等它就绪。真机上目前能工作，但这一步并不严谨，标为“部分实现”。
- **KSO（Keep SDIO On，F1 0x1001f）、睡眠和唤醒都未实现**。芯片一直保持唤醒，功耗较高，但逻辑简单。

### 5.3 BCM43438（3B，CM3 内核）——未实现，这是本仓库对树莓派 3B 的主要缺口

CYW43438 在 SDIO 上报告为 02d0:a9a6，chipid 是 43430（0xa9a6），驱动在 `brcmfmac.c:2556` 也会为它
选择 `BCM43430.BIN`。但是：

- BCM43430 的 CPU 是 **ARM Cortex-M3（核 id 0x82a）**，RAM 在独立的 **SOCRAM 核（0x80e）**里，
  **RAM 基址是 0**；它没有 CR4。
- `brcmf_scan_cores()` 最后要求 `chip->cr4 != 0`（`brcmfmac.c:726-730`），否则返回 -1。所以在 3B 上，
  `brcmf_probe` 会停在 `brcmfmac.c:2589`，打印 `brcmfmac: AI core enumeration failed`。
- 即使放过这一步，`brcmf_get_raminfo` 读的也是 CR4 的 bank 寄存器，RAM 基址写死为 0x198000，
  `set_passive/set_active` 也只会操作 CR4。

要支持 3B，需要按 Linux `chip.c` 的 CM3 路径补齐以下内容（**未实现**）：

1. EROM 中找 ARM_CM3(0x82a) 和 INTERNAL_MEM/SOCRAM(0x80e)；
2. RAM 大小从 SOCRAM 的 `coreinfo` 和 bank 寄存器计算（43430 为 512 KB），`rambase = 0`；
3. set_passive：停 CM3，复位 D11，复位 SOCRAM；BCM43430 还要写 SOCRAM `bankidx=3, bankpda=0`，
   关掉 bank 3 的重映射；
4. set_active：确认 SOCRAM 已起来，清 INTSTATUS，再复位并释放 CM3。复位向量就在固件开头，即地址 0，
   不需要另外写到地址 0；
5. NVRAM 同样写在 RAM 末尾，只是基址变成 0。

文件名方面：仓库 `firmware/` 下已有 `BCM43430.BIN/.CLM/.TXT`，Makefile 会把它们装到启动分区。

> 说明：本节是阅读代码并对照 Linux brcmfmac 的结论，**没有在 3B 实机上验证**。用户实机是 3B+
> （BCM43455），WPA2 和 DHCP 都已跑通（见 `../readme_sdio_wifi.md` 第 15、17 节）。

---

## 6. 打开 F2 与固件握手

`brcmf_start_f2()`（`brcmfmac.c:1008-1069`）：

| 步 | 动作 | 行 |
|---|---|---|
| 1 | CHIPCLKCSR \|= FORCE_HT | `:1013-1018` |
| 2 | 写 SDIO core `TOSBMAILBOXDATA = 4 << 16`，告诉固件主机用 SDPCM 版本 4 | `:1019-1022` |
| 3 | `sdio_enable_func(F2)`：CCCR 0x02 置 bit2，等 0x03 的 IOR2（由固件置位） | `:1023-1026` |
| 4 | `HOSTINTMASK = 0xf0 | (1<<29)`：放行邮箱和帧到达中断 | `:1027-1029` |
| 5 | F1 `WATERMARK = 0x60`，`DEVICE_CTL |= 0x10`，`MESBUSYCTRL = 0xd0` | `:1031-1042` |
| 6 | 轮询 `TOHOSTMAILBOXDATA` 等 FWREADY/DEVREADY；FWHALT 则失败；回 `SMB_INT_ACK` | `:1044-1068` |

---

## 7. F2 数据帧：SDPCM

### 7.1 帧格式（小端）

```text
+0  u16 len        整帧长度（含本头）
+2  u16 ~len       校验：len ^ ~len == 0xffff
+4  u8  seq        发送序号（每个方向各自递增）
+5  u8  chan|flags 低 4 位通道：0 控制，1 事件，2 数据，3 glom（超帧）
+6  u8  nextlen    下一帧长度提示（glom 和预读用）
+7  u8  doff       载荷起点（通常 12）
+8  u8  fc         流控位图（按优先级暂停发送）
+9  u8  tx_max     固件允许主机发送的最大序号 → credit
+10 u16 保留
```

前 4 字节叫硬件头（frame tag），后 8 字节叫软件头。

### 7.2 发送——已实现

- 拼头：`brcmf_sdpcm_header()`（`brcmfmac.c:1102-1116`），`seq = tx_seq++`，`doff = 12`。
- 长度按 4 字节补齐后，用 `brcmf_f2_transfer(write=1)` 发出（`brcmfmac.c:1076-1101`）：设窗口到
  ChipCommon，CMD53 F2 地址固定，用 `sdio_rw()` 把整块走块模式、尾巴走字节模式。F2 是 FIFO，拆开发不影响帧边界。
- 数据帧发送前先检查 credit（第 7.4 节，`brcmf_send_ether_locked`，`brcmfmac.c:1118`）。

### 7.3 接收——已实现基本路径

`brcmf_rx_frame_locked()`（`brcmfmac.c:1426-1577`）：

1. 不是“继续读”时，先用 CMD52 读 CCCR 0x05，确认 F1 确实有中断（`:1437-1447`）；
2. CMD53 读 INTSTATUS，与 HOSTINTMASK 相与后写 1 清零；若有邮箱中断就读邮箱并回 ACK（`:1448-1472`）；
3. CMD53 读 F2 前 64 字节，检查 `len ^ ~len == 0xffff`（`:1480-1543`）；
4. 超过 64 字节的部分再按 4 字节对齐读出（`:1544-1550`）；
5. 按 `chan` 和 `doff` 交给上层，置 `rx_more=1`（`:1568`），直到读到 len=0 为止。
6. 头里的长度大于 `BRCMF_FRAME_MAX` 时是超帧：整个读进 16 KB 的 `super` 缓冲区，再由
   `brcmf_super_next_locked()`（`:1369`）逐个拆出子帧（`:1486-1532`）。
7. 头校验失败时，用 `brcmf_rx_terminate_locked()`（`:1348`）写 FRAMECTRL=`SFC_RF_TERM`，
   丢掉 F2 中剩下的这一帧，等 RFRAMEBC 归零，避免后面的帧全部错位。

### 7.4 序号与流控 credit——已实现

Broadcom 的流控是：固件在**每个收到的 SDPCM 头**里给出 `tx_max`，主机只能发
`seq` 落在 `[tx_seq, tx_max)` 区间（模 256）里的帧。按 Linux `data_ok()` 的写法：

```text
可以发送  ⇔  (u8)(tx_max - tx_seq) != 0  且  ((u8)(tx_max - tx_seq) & 0x80) == 0
```

`fc` 位图则按优先级（AC）暂停发送。

本驱动在每个收到的帧头（包括超帧里的子帧）里取 `tx_max = hdr[9]`（`brcmfmac.c:1553-1559`），
窗口大于 0x40 时按 Linux 的做法改成 `tx_seq + 2`。`brcmf_send_ether_locked()`（`:1130-1148`）发数据帧前
检查上面的条件；没有 credit 就继续从 F2 读帧（读到的帧进 RX 队列，交给 NAPI），约 20 ms 后仍没有
credit 才丢掉这一帧并打印 `brcmfmac: no TX credit`。控制帧（BCDC）一次只有一个，不等 credit。
`fc` 位图没有使用。

仍未实现：

- RX 序号连续性检查（Linux 用它发现丢帧）；
- `nextlen` 预读；
- 主动请求 glom：启动时 `bus:rxglom` 设为 0（`:2343`），固件自己发来的超帧照常拆开；
- 发送端合并多帧。

---

## 8. 控制通道：BCDC ioctl / iovar

### 8.1 格式

SDPCM 通道 0 的载荷：

```text
struct brcmf_bcdc_dcmd {      // brcmfmac.c:207，小端
  u32 cmd;      // ioctl 号：UP=2、DOWN=3、SET_SSID=26、GET_VAR=262、SET_VAR=263 …
  u32 len;      // 后面参数缓冲的长度（GET 时是回复容量）
  u32 flags;    // [31:16] 请求 id，[15:12] ifidx，bit1 SET，bit0 ERROR（回复中）
  s32 status;   // 回复：0 成功，负数为固件错误码（如 -17 NOTASSOCIATED）
};
// 后面紧跟参数。iovar 的参数是  "name\0" + 值
```

### 8.2 一次请求的过程

`brcmf_dcmd()`（`brcmfmac.c:1886-1976`）：

1. `dcmd_lock` 保证同一时间只有一个请求在等回复（`:1896`）；
2. 拼 SDPCM(ch0) + BCDC 头 + 参数，`flags = (++reqid << 16) | SET`（`:1899-1908`）；
3. 用 F2 发出（`:1910`）；
4. 循环调用 `brcmf_rx_dispatch_locked()`。收到 ch0 帧就拷到 `ctl[]`（`:1587-1595`，id 取自 `:1591`），直到
   `ctl_id == id` 为止（`:1937`）。前 2 ms 每 100 µs 查一次，之后每个 tick 查一次，3 秒超时；
5. 检查 `flags & ERROR` 和 `status`（`:1959`），把载荷拷回调用者。

iovar 封装在 `brcmf_iovar()`（`brcmfmac.c:1979`）：GET 时把名字放在缓冲开头，固件用回复覆盖同一缓冲。

**例子**：启动时的第一条控制请求是 `"ver"`（`brcmfmac.c:2126`）：

```text
SDPCM: len=287 ~len seq=0 ch=0 doff=12         → 补齐到 288 B
BCDC : cmd=262(GET_VAR) len=259(4+255) flags=0x00010000 status=0
载荷 : "ver\0" + 255 B 回复空间
CMD53 W F2 0x8000 fixed count=288   arg=0xa1000120
```

**未实现**：多个请求同时在途（Linux 也是串行的）；接收方向的 ifidx 区分。

---

## 9. 事件

固件把事件封装成一个**以太帧**，走 SDPCM 通道 1，前面同样有 4 字节 BCDC 数据头：

```text
以太头 14 B（dst, src, type = 0x886c）
bcmeth 10 B：subtype 0x8001、length、version、OUI 00:10:18、usr_subtype 1
brcmf_event_msg（大端）：version, flags, event_type, status, reason,
                         auth_type, datalen, addr[6], ifname[16], ifidx, bsscfgidx
事件数据（datalen 字节）
```

| 项目 | 代码 | 状态 |
|---|---|---|
| 订阅：iovar `event_msgs` 16 字节位图，打开 0,1,2,3,5,6,7,8,9,11,12,16,19,46 | `brcmfmac.c:2321-2332` | 已实现 |
| 解析 type/status/reason（大端转换）并打印 | `brcmfmac.c:1596-1623` | 部分实现 |
| 用事件驱动连接状态机（LINK/DEAUTH/DISASSOC 等） | — | **未实现**。连接靠轮询 `GET_BSSID`（`brcmfmac.c:2431` 起） |
| 扫描结果事件 ESCAN_RESULT | — | **未实现**（扫描用旧的 `SCAN_RESULTS` ioctl，并且默认不调用） |

---

## 10. 数据通道

SDPCM 通道 2，载荷是 4 字节 BCDC 数据头加以太帧：

```text
struct brcmf_bcdc_header {   // brcmfmac.c:214
  u8 flags;        // [7:4] 协议版本 = 2；接收时还可能带校验和标志
  u8 priority;     // [2:0] 802.1d 优先级
  u8 flags2;       // [3:0] 接口号 ifidx
  u8 data_offset;  // 头后再跳过 data_offset × 4 字节（固件附加信息，如 fws TLV）
};
```

| 方向 | 代码 | 说明 |
|---|---|---|
| TX | `brcmf_send_ether_locked`，`brcmfmac.c:1118-1155`；`brcmfmac_xmit`，`:1670` | `flags = 0x20`，优先级和接口号都是 0；四次握手完成前拒绝发送 |
| RX | `brcmfmac.c:1624-1663` | 跳过 `4 + doff*4` 字节；EAPOL(0x888e) 交给主机侧 WPA2 状态机，其余帧经 NAPI 交给 `net_rx_dev` |

**未实现**：按优先级发送、多接口（ifidx ≠ 0）、fws/proptxstatus 流控、接收校验和卸载。

---

## 11. 时序总览

![启动与收发时序](images/sdio-wifi-sequence.svg)

图中红色横条标出两处会实际停下的地方：QEMU 停在 CMD5；BCM43438 停在核心枚举。

## 12. 格式速查

![CMD52/53、R4/R5、SDPCM、BCDC、事件格式](images/sdio-wifi-formats.svg)

---

## 13. 命令 trace

### 13.1 开关

```sh
make SDIO_TRACE=1 SDIO_TRACE_LIMIT=0 kernel/kernel8-xv6_wifi.img   # 0 表示不限条数
make SDIO_TRACE=2 ...                                               # 另外打印每条 CMD53 的前 16 字节数据
```

| 前缀 | 打点位置 | 内容 |
|---|---|---|
| `sdio-cmd:` | `sdio.c:136`（`sdio_trace_cmd`），在 `mmc_request_sync` 中调用 | 每条 CMD0/5/3/7/52/53 的解码：R/W、功能号、地址、数据、R4/R5 字段 |
| `sdio-irq:` | `brcmfmac.c:1774` 附近（实际用 `wifi11:` 打印） | 连续伪中断时延后 1 个 tick 重开中断 |

SDPCM 帧和 BCDC 请求不再用 `SDIO_TRACE` 打印，改由 `WIFI_TRACE`（`include/kernel/wifi_trace.h`，从
`rpi3-java` 移植）按步骤打印：

| 前缀 | 打点位置 | 内容 |
|---|---|---|
| `wifi1:`–`wifi5:` | arasan 探测、SDIO 枚举、`brcmf_probe`、固件加载、F2 就绪 | 每一步的关键寄存器和结果 |
| `wifi6:` | `brcmfmac.c:1912`（请求）、`:1957`（回复） | BCDC cmd、id、iovar 名、长度、status、等待时间 |
| `wifi7:` | 连接流程 | SET_SSID、事件、BSSID、EAPOL M1–M4、DHCP、关闭省电 |
| `wifi9:` | `brcmfmac.c:1570` | RX：ch、len、seq、tx_max、intstatus |
| `wifi10:` | `brcmfmac.c:1150` | TX：seq、tx_max、窗口、等 credit 的次数 |
| `wifi11:` | `brcmfmac.c:1744`、`:1774` | NAPI 每一轮；伪中断延后 |

`make WIFI_TRACE=1` 打印第 1–7 步，第 8–11 步只打印前 `WIFI_TRACE_LIMIT`（默认 300）行；
`WIFI_TRACE=2` 再加固件每 32 KB 窗口一行。

固件下载会产生几千条命令，所以默认 `SDIO_TRACE_LIMIT=600`，超过后停止打印命令行。

### 13.2 QEMU raspi3b 实测

`logs/qemu-sdio-trace1.log`（本分支，`make SDIO_TRACE=1 SDIO_TRACE_LIMIT=0`）：

```text
  arasan-sdio
arasan-sdio: host base-clock=50000000 Hz, probing GPIO34-39
sdio-cmd: CMD0 GO_IDLE arg=0 (no response)
arasan-sdio: request CMD5 failed status=1fa0000 irq=18001 c1=e8007
sdio-cmd: CMD5 arg=0 -> host error (no/bad response)
arasan-sdio: no SDIO device found
```

解读：

- `irq=0x18001`：bit0 CMD_DONE，bit15 ERR，**bit16 CTO（命令超时）**，说明 CMD 线上没有设备应答。
- `status=0x1fa0000`：DAT[3:0] 和 CMD 线都是高电平（空闲，由上拉保持），CMD_INHIBIT 和 DAT_INHIBIT
  都已清零，说明主机本身工作正常。
- 原因是 QEMU 的 SDHCI 总线上没有设备：QEMU 根据 GPIO48–53 的功能选择把 SD 卡接到 sdhost 还是
  SDHCI，`sdhost` 先于 `arasan-sdio` 探测（`logs` 中 `sdhost: card initialized` 在前），卡已经被接到
  sdhost 上。而且 QEMU 本来就不模拟 BCM43438/43455。
- 之后 `brcmfmac` 照常注册驱动，但没有可匹配的 `sdio0:1` 设备，所以没有任何 F1/F2 流量。

### 13.3 真机上的预期 trace（按代码推算，未实测）

下面的参数由第 2 节的公式按代码中的常量算出，可以和真机 `SDIO_TRACE=1` 的输出逐条对照。
响应值取决于芯片，这里用 `…` 表示。

```text
sdio-cmd: CMD0 GO_IDLE arg=0 (no response)
sdio-cmd: CMD5 IO_SEND_OP_COND arg=0       R4=… IORDY=0 nfn=2 mem=0 ocr=…
sdio-cmd: CMD5 IO_SEND_OP_COND arg=<ocr>   R4=… IORDY=1 nfn=2 …      (可能重复数次)
sdio-cmd: CMD3 SEND_RELATIVE_ADDR R6=… rca=…
sdio-cmd: CMD7 SELECT_CARD arg=<rca<<16>
sdio-cmd: CMD52 R F0 7 -> …          arg=00000e00      总线接口
sdio-cmd: CMD52 W F0 7 <- 2          arg=80000e02      4 位
sdio-cmd: CMD52 R F0 100 …           FBR1 类别；之后 109..10b 读 CIS 指针、逐字节读 CIS
sdio-cmd: CMD52 R F0 2 / W F0 2 <- 2 arg=00000400 / 80000402   IOE1
sdio-cmd: CMD52 R F0 3 -> 2          arg=00000600      IOR1
sdio-cmd: CMD52 W F1 1000e <- 28     arg=92001c28      ALP_AVAIL_REQ
sdio-cmd: CMD52 R F1 1000e -> 4x     arg=12001c00      等 ALP_AVAIL
sdio-cmd: CMD52 W F1 1000e <- 21     arg=92001c21      FORCE_ALP
sdio-cmd: CMD52 W F1 1000a <- 0      arg=92001400  ┐
sdio-cmd: CMD52 W F1 1000b <- 0      arg=92001600  ├ 窗口 0x18000000
sdio-cmd: CMD52 W F1 1000c <- 18     arg=92001818  ┘
sdio-cmd: CMD53 R F1 8000 byte inc count=4  arg=15000004   chipid（43430 → a9a6，4345 → 4345）
sdio-cmd: CMD53 R F1 80fc byte inc count=4  arg=1501f804   EROM 指针
…（EROM、核复位、固件下载：每块 3×CMD52 + 1×CMD53 F1 inc）…
sdio-cmd: CMD52 W F0 2 <- 6          arg=80000406      IOE1|IOE2
sdio-cmd: CMD52 W F0 4 <- 3          arg=80000803      IENM|IEN1（control plane 末尾）
wifi6: t=… dcmd tx ch=0 id=1 cmd=262 … ver len=…   （需要 WIFI_TRACE=1）
sdio-cmd: CMD53 W F2 8000 byte fixed count=288  arg=a1000120
sdio-cmd: CMD52 R F0 5 -> 2          arg=00000a00      F1 有中断
sdio-cmd: CMD53 R F2 8000 byte fixed count=64   arg=21000040
wifi9: t=… rx ch=0 len=… seq=… tx_max=… tx_seq=… intstatus=…
wifi6: t=… dcmd rx ch=0 id=1 status=0 len=… after … ms, … frames read
```

在 3B（BCM43438）上，日志会在读到 chipid=a9a6、打印若干 `core[n]` 之后，以
`brcmfmac: AI core enumeration failed` 结束（第 5.3 节）。

---

## 14. 待办（按对 3B 的价值排序）

1. **CM3 + SOCRAM 加载路径**，让 3B（BCM43438）能启动固件（第 5.3 节）。
2. 实板验证第 16 节的提速改动，并测吞吐（`ARASAN_DMA=1` 还没在实板上跑过）。
3. RX 序号检查；用 `nextlen`（hdr[6]）一次读完下一帧，省掉 64 B 的首读。
4. 等待 HT_AVAIL；实现 KSO 睡眠和唤醒。
5. 用事件驱动连接状态，替代轮询 `GET_BSSID`；实现 escan。
6. DMA 完成改用中断加睡眠，CPU 不再忙等 `DATA_DONE`。

## 15. 代码导航

| 文件 | 内容 |
|---|---|
| `kernel/drivers/mmc/host/arasan_sdio.c` | Arasan SDHCI：GPIO、时钟、`arasan_request`、卡中断 |
| `kernel/drivers/mmc/core/sdio.c` | 枚举、CMD52/53、CCCR/FBR/CIS、`SDIO_TRACE` 解码 |
| `include/kernel/sdio.h` | `mmc_host/sdio_func/sdio_driver` 结构、厂商和设备 ID |
| `include/kernel/sdio_trace.h` | trace 开关说明 |
| `kernel/drivers/net/wireless/brcmfmac.c` | backplane、固件、SDPCM、BCDC、事件、数据、WPA2、NAPI |
| `kernel/core/trap.c:209`，`kernel/arch/arm64/bcm2837.c:58` | IRQ 62 分发与使能 |
| `firmware/BCM43430.*`，`firmware/BCM43455.*` | 固件、NVRAM、CLM |
| `tools/rpi3_sdio_wifi_svg.py` | 本文三张图 |
| `tools/sdio_cmd_anim/sdio_cmd_anim.py` | 逐步动画（另一会话制作） |

---

## 16. 提速改动（未在实板验证）

> 实板结果、合并 rpi3-java 的经过，以及之后发现的末尾校验、卡中断风暴、忙轮询三个问题，见
> [sdio-fixes.md](sdio-fixes.md)。本节保留最初的改动记录。

这一节记录针对“64 B 上限、单块 PIO、无流控”所做的改动。QEMU raspi3b 不模拟 Wi-Fi 芯片，
所以下面的改动只验证了编译和 QEMU 启动（CMD5 照常超时），**都需要在 3B+ 实板上确认**。

### 16.1 64 B 上限：查到的原因

| 线索 | 说明 |
|---|---|
| 失败的长度 | 512、256、128 B 的 F1 字节模式 CMD53 报 data CRC 错误，64 B 稳定 |
| 64 是什么 | BCM4345 F1 的块大小；Linux brcmfmac 也给 F1 设 64 |
| 以前的驱动 | 从不写 FBR 0x110/0x111，F1 字节模式最长发到 512 B |
| Linux 的做法 | `sdio_io_rw_ext_helper()` 整块用块模式，字节模式只处理不足一块的尾巴，所以 F1 上从不发超过 64 B 的字节模式传输 |
| 时钟 | 不是原因：总线实际只有 12.5 MHz（分频错误），比标称还低 |

结论：芯片的 F1 只在不超过块大小的字节模式下可靠（SDIO 规范允许卡这样限制，Linux 也有
`MMC_QUIRK_BLKSZ_FOR_BYTE_MODE`）。修正方法是设置块大小、把 F1 字节模式限制在 64 B、
其余走块模式。如果块模式在实板上出错，驱动会打印
`brcmfmac: F1 block-mode CMD53 failed; byte mode only`，并退回原来的 64 B 字节模式。

### 16.2 改动一览

| # | 项目 | 默认 | 代码 | 退路 |
|---|---|---|---|---|
| 1 | FBR 块大小 F1=64、F2=512；F1 字节模式 ≤ 64 B | 开 | `brcmfmac.c:2528`，`sdio.c:382` | 设置失败只打印，块模式不开 |
| 2 | 块模式 + 多块（最多 511 块/条 CMD53） | 开 | `sdio.c:303`、`:349`；`arasan_sdio.c:307` | 出错后关块模式，回到字节模式 |
| 2 | backplane 窗口缓存 | 开 | `brcmfmac.c:444` | 任何传输出错都作废缓存 |
| 2 | 固件按 8 KB 一次写入，并按 4 字节对齐读回末尾 64 B 比较 | 开 | `brcmfmac.c:895` 附近 | 不一致只打印警告（第一版从奇数地址读回，实板上误报后放弃加载） |
| 3 | 系统 DMA（DREQ 11）代替 CPU 逐字搬数据 | **关**（`ARASAN_DMA=1`） | `arasan_sdio.c:371`、`:457` | DMA 出错或超时 100 ms 后本次开机改回 PIO |
| 4 | 50 MHz 高速（CCCR 0x13 EHS） | 开（`SDIO_HS=0` 关） | `sdio.c:553` | 50 MHz 下读回的 CIS 与 25 MHz 不一致就退回 25 MHz |
| 4 | 时钟分频修正（12.5 → 25 MHz） | 开 | `arasan_sdio.c:233` | 无 |
| 5 | 超帧接收（rpi3-java 的实现） | 开；`bus:rxglom` 设为 0 | `brcmfmac.c:1369`、`:1486`、`:2343` | 头校验失败时 RF_TERM 丢弃，不会错位 |
| 6 | SDPCM credit 流控（rpi3-java 的实现） | 开 | `brcmfmac.c:1130`、`:1553` | 约 20 ms 没有 credit 就丢这一帧并打印 |

### 16.3 ADMA2 为什么没有用

BCM2837 的 Arasan 控制器在 Linux 里（`sdhci-iproc` 的 bcm2835 配置）带
`SDHCI_QUIRK_MISSING_CAPS`，驱动自己填的能力位里没有 SDMA，也没有 ADMA2，所以 Linux 在这块
控制器上一直用 PIO。下游 `bcm2835-mmc` 驱动用的是**系统 DMA 控制器**，以 DREQ 11 搬 `EMMC_DATA`。
本仓库照后一种做法：

- 通道 4（启动时用邮箱查询 `GET_DMA_CHANNELS`，确认这个通道留给 ARM 使用）；
- 内存一侧用 `0xC0000000 | 物理地址`（VC 看到的不经缓存的别名），外设一侧用 `0x7E300020`；
- 经过 64 KB 的对齐中转缓冲区，调用者的缓冲区不需要对齐；传输前清理缓存，读完后作废缓存；
- CPU 仍然要忙等 DMA 结束和 `DATA_DONE`，省下的是逐字读写 MMIO 的开销。

启动时会打印 `arasan-sdio: CAP0=...`，实板上可以看 ADMA2（bit 19）和 SDMA（bit 22）位的实际值。

### 16.4 50 MHz 高速

Pi 3 的 Wi-Fi 总线只有 3.3 V，不能切换到 1.8 V，所以 UHS-I（SDR50/SDR104）用不了，SD 高速
50 MHz 就是上限。`sdio_set_speed()` 的步骤：

1. 25 MHz 下用一条 CMD53 读 32 B 公共 CIS，作为参照；
2. CCCR 0x13 有 SHS 位时写 EHS，再把时钟升到 50 MHz（200 MHz / (2×2)）；
3. 再读一次 CIS 并和参照比较，不一致就清 EHS，退回 25 MHz。

主机侧不设 HS 位，与 Linux 的 `SDHCI_QUIRK_NO_HISPD_BIT` 一致。

### 16.5 与 rpi3-java 的合并

第一版提速改动自己写了 credit 发送队列和 glom 接收，在 3B+ 实板上关联失败
（`wifi: association failed`），而 `rpi3-java` 分支的 Wi-Fi 在实板上是好的。所以合并时：

- `brcmfmac.c`、`wifi_trace.h`、`net.c` 直接用 `rpi3-java` 的版本：它的 credit 等待、超帧拆分、
  `brcmf_rx_terminate_locked`、`bus:rxglom=0`、DHCP 之后关闭省电（`SET_PM 0`，`brcmfmac.c:2469`）、
  Wi-Fi 上 TCP 2 KB 窗口和乱序段保留，都已经在实板上验证过；
- 在它上面重新加回本节的 SDIO 层改动：F1/F2 块大小、块模式（`sdio_rw`）、窗口缓存、
  8 KB 固件写入和末尾校验、连续伪中断才延后；
- 去掉自己写的发送队列和 glom 代码，以及 `BRCMF_RXGLOM` 开关；
- 新增 `SDIO_BLOCK_MODE` 开关，可以在实板上单独关掉块模式做对比。

### 16.6 编译开关

| 开关 | 默认 | 作用 |
|---|---|---|
| `SDIO_HS` | 1 | 0：不切 50 MHz，停在 25 MHz |
| `SDIO_BLOCK_MODE` | 1 | 0：CMD53 只用字节模式（F1 每条 ≤ 64 B） |
| `ARASAN_DMA` | 0 | 1：CMD53 数据走系统 DMA |
| `SDIO_TRACE` | 0 | 1/2：每条 SDIO 命令（第 13 节） |
| `WIFI_TRACE` | 0 | 1/2：wifi1–wifi11 步骤（第 13 节） |

### 16.6a 伪中断（CARD_INT）

3B+ 实板 `WIFI_TRACE=1` 日志：关联期间几乎每次 NAPI 都是伪中断（CCCR 0x05 的 F1 位为 0），
2.4 s 里 271 次，而且一重开中断就再来（日志上约 8 ms 一次，只是因为每行 trace 占串口约 7.5 ms）。
原因是主机侧：SDHCI 规范要求处理卡中断前清掉 **Card Interrupt Status Enable**（`IRPT_MASK` bit 8），
处理完再置上，检测会随之停止和重启；Linux `sdhci_enable_sdio_irq_nolock()` 也是同时改 status enable
和 signal enable。本驱动以前 `IRPT_MASK` 一直全开，只开关 `IRPT_EN`，于是处理期间（以及我们自己
CMD53 占用 DAT1 时）锁存的 CARD_INT 在重开时立刻再次触发。

现在 `arasan_card_irq_off()`/`arasan_card_irq_on()` 同时开关两个寄存器，并且发命令前清中断状态时
不再顺带清掉 CARD_INT（以免丢掉刚锁存、IRQ 处理程序还没读到的真中断）。连续伪中断延后一个 tick
的机制保留作为兜底。实板验证：关联期间 IRQ 从 300 多次降到 35 次，几乎每次都读到帧，关联时间不变。

同一份日志还暴露了另一处空转：DHCP 等回复时 `net.c` 循环调用 `netdev_poll_one/all`，
`brcmfmac_poll_device` 每次都无条件调度 NAPI，0.6 s 里空跑 28209 次（每次一条 CMD52）。
现在它只在 `arasan_sdio_irq_pending()` 时才调度，和连接看门狗一致。

### 16.7 实板上怎么看

| 日志 | 含义 |
|---|---|
| `arasan-sdio: bus clock 25000000 Hz` / `sdio: high speed, bus clock 50000000 Hz` | 实际时钟 |
| `brcmfmac: F1 block 64, F2 block 512, block mode on, bus ... Hz (high speed)` | 块大小和模式 |
| `brcmfmac: firmware download .../...` 的间隔 | 下载速度，应明显快于以前 |
| `brcmfmac: F1 block-mode CMD53 failed; byte mode only` | 块模式出错，已退回 |
| `sdio: 50 MHz read-back mismatch; staying at 25 MHz` | 高速没通过检查 |
| `brcmfmac: no TX credit (seq . max .); frame dropped` | 固件约 20 ms 没给 credit |

关联失败时，依次试 `make SDIO_HS=0`、`make SDIO_BLOCK_MODE=0`，再用 `make WIFI_TRACE=1` 看停在哪一步。

---

## 17. 实板通信流程：从配置到数据收发

按 3B+ 实板 `make WIFI_TRACE=1` 的启动日志（7e999b7）画出的九个阶段。泳道分别是主机 CPU、Arasan
控制器、F0（CCCR/FBR）、F1（backplane）、F2 和 CR4 固件、AP；最右一栏是对应的日志行。
图由 `python3 tools/rpi3_sdio_flow_svg.py` 生成。

- 动画（在浏览器里打开会自动循环播放，约 100 s 一轮）：[sdio-wifi-flow-anim.svg](images/sdio-wifi-flow-anim.svg)
- 静态全图：

![SDIO Wi-Fi 通信流程](images/sdio-wifi-flow.svg)

| 阶段 | 时间 | 做了什么 |
|---|---|---|
| ① 主机控制器上电 | 187 ms | GPIO34–39 切到 ALT3；400 kHz（200 MHz/(2×250)）；CAP0=0，只能 PIO |
| ② SDIO 枚举 | 213–288 ms | CMD0；CMD5 得到 3 个功能、IORDY；CMD3/7；4 位总线；EHS 后切 50 MHz；读 CIS 得到 02d0:a9a6 |
| ③ 识别芯片 | 4299–4355 ms | 打开 F1，块大小 64/512；SBADDR 窗口 0x18000000，读 CHIPID=4345 |
| ④ 下载固件 | 4395–5004 ms | 读 EROM；停住 CR4；609 KB 固件分 19 个窗口用块模式写入（557 ms）；写 NVRAM 和 token；释放 CR4 |
| ⑤ 控制面就绪 | 5098–5244 ms | 打开 F2（87 ms 后就绪）；邮箱 FWREADY，协议 4；BCDC：ver、clmload、MAC 地址、UP；打开中断 |
| ⑥ 配置连接参数 | 5534–6129 ms | DOWN/UP、事件掩码、INFRA/AUTH/WSEC/wpa_auth；固件不支持内置握手和 PMK，改由主机做 EAPOL；SET_SSID |
| ⑦ 关联与四次握手 | 8777–16081 ms | 第一轮 M2 用后备 RSN IE，被路由器忽略；拿到 assoc_req_ies 后，第二轮 M1–M4 成功；wsec_key 装入 PTK 和 GTK |
| ⑧ DHCP 与 ARP | 16588–16900 ms | DISCOVER/OFFER/REQUEST/ACK 得到 192.168.0.201；ARP 查到网关；SET_PM 0 关闭省电 |
| ⑨ 稳定收发 | ≥17731 ms | DAT1 中断 → IRQ 62 → NAPI → CCCR 0x05 → INTSTATUS → 读 F2；发帧先看 credit（seq < tx_max） |

## 18. NAPI 收包与卡中断机制

图由 `tools/rpi3_sdio_napi_svg.py` 生成。

![NAPI 收包](images/sdio-wifi-napi.svg)

**为什么不能在中断里收包**：SDIO 卡中断是 DAT1 上的电平中断，主机必须用 CMD53 把 F1 INTSTATUS
写 1 清掉，芯片才会松开 DAT1；而一条 CMD53 要等命令和数据完成，不能放在中断上下文里做。所以工作分成两半：

- 顶半部 `arasan_sdio_irq()` 只关卡中断（EN=0、MASK=0、写 1 清），然后调用 `napi_schedule()`；
- `brcmf_napi_poll()` 在 `brcmf0_wq` 工作线程里做所有 CMD52/CMD53。

**两种模式**：

| | 中断模式 | 轮询模式 |
|---|---|---|
| `IRPT_MASK[8]` / `IRPT_EN[8]` | 1 / 1 | 0 / 0 |
| `napi->scheduled` | 0 | 1 |
| 谁驱动 | 芯片拉低 DAT1 | 主机主动发 CMD52/CMD53 |

- 中断模式 → 轮询模式：DAT1 拉低 → IRQ 62 → 顶半部关卡中断，调度 NAPI。
- 轮询模式 → 中断模式：一轮 poll 收不满 16 帧（`budget`）就算收空，若 `missed=0`，
  `napi_complete_done()` 后由 `arasan_sdio_irq_complete()` 先清状态、再开 MASK、最后开 EN。
- 留在轮询模式：16 帧用完，或者 poll 期间又来了中断（`missed=1`），都直接重新排队，不开中断。

**流量大小的影响**：包多时一次 IRQ 能连续收很多帧，最后才重开一次中断；包少时（关联、DHCP）
每帧都要走一遍关中断、轮询、开中断，重开次数约等于帧数。旧代码在「重开」这一步只开 EN、
不开关 MASK，所以这个漏洞在包少时被放大成伪中断风暴，详见
[sdio-fixes.md 第 8 节](sdio-fixes.md#8-问题-b卡中断风暴)。

net.c 忙轮询时调用的 poll 钩子 `brcmfmac_poll_device()` 只在 `arasan_sdio_irq_pending()`
为真时才调度 NAPI（587db88），帧照样由 DAT1 中断送进来。

**逐步演示**：[sdio-wifi-comm-steps.svg](images/sdio-wifi-comm-steps.svg) 是消息 0–11 的步骤卡片，每张卡片开头有一个交互面板：重来、上一步、下一步、自动。

- 面板内容：
  - 左边：软件栈（/bin/wifi、net.c、brcmf0_wq、IRQ 62 顶半部、sdio.c、启动上下文、microSD bootfs）；
  - 中间：Arasan 的 11 个寄存器，每一拍显示这条命令写入或读回的值（BLKSIZECNT/ARG1/CMDTM/RESP0/DATA/INTERRUPT/IRPT_MASK/IRPT_EN …），下面是代码框和 CLK/CMD/DAT0–3；
  - 右边：CYW43455 内部，有 F0 CCCR、F1 窗口寄存器、F2 FIFO，以及 backplane 上的 ChipCommon、SDIO core（INTSTATUS/HOSTINTMASK/mailbox）、CR4、TCM（进度条）、D11，最后是 AP。
- 面板靠 SVG 里的 JavaScript 运行，要在浏览器里**直接打开 SVG 文件**。在 Markdown 里以图片嵌入时只显示静态布局。
- 生成命令：`python3 tools/sdio_wifi_diagrams/gen_sdio_wifi_steps.py doc/readme/rpi3/images/sdio-wifi-comm-steps.svg`
  - 卡片生成器来自 rpi3-java；
  - 面板和每一拍的内容在 `tools/sdio_wifi_diagrams/step_anim.py`。
- 正文和面板都按 rpi3-lock 的现状写：50 MHz、块模式、MASK 和 EN 一起开关、末尾按对齐整字校验。寄存器值按驱动的编码算出，时间和长度是示例。

## 19. 从总线驱动模型看数据流

图由 `tools/rpi3_sdio_busmodel_svg.py` 生成。

![总线驱动模型](images/sdio-wifi-bus-model.svg)

- **三层「设备 + 驱动」：** platform_bus 上 `bcm2837-arasan-sdio` 匹配 `arasan_probe`，对上提供 `mmc_host_ops`；sdio_bus（`sdio.c` 的 `sdio_match`/`sdio_probe`）上 `sdio0:1/2`（02d0:a9a6）匹配 brcmfmac；net 子系统里 `wlan0` 带 `brcmf_netdev_ops`。
- **下一层的设备由上一层的 probe 创建：** `arasan_probe` → `mmc_add_host` → `sdio_scan_host` 枚举出 `sdio0:N` 并 `device_register`；`brcmf_probe` 再造出 `wlan0`。

### 19.1 三步绑定：两次总线匹配 + 一次注册

总线不是控制器建立的：`kernel/init/main.c:68` 在 `do_initcalls()` 之前调用 `sdio_bus_init()`，`bus_register(&mmc_bus)`、`bus_register(&sdio_bus)`（`sdio.c:110`）。全系统只有这一条 sdio_bus，控制器只是往上面挂设备。

| 绑定 | 总线 | 设备 ↔ 驱动 | 怎么关联 | 发生在 |
|---|---|---|---|---|
| ① | platform_bus | `bcm2837-arasan-sdio` ↔ `arasan_probe` | 按名字匹配 | initcall order 1，`platform_driver_register` |
| ② | sdio_bus | `sdio0:1`（F1，02d0:a9a6）↔ brcmfmac 的 `sdio_driver` | `sdio_match` 查 `brcmf_ids`（43430/43455，F1） | late initcall 2，`sdio_register_driver(&brcmf_driver)` |
| ③ | net_bus（只有名字，无 `.match`/`.probe`，`net.c:121`） | `wlan0` ↔ `brcmf_netdev_ops` | 驱动自己填 `ops`/`priv`，`register_netdev` 即绑定 | `brcmf_probe` 末尾，`brcmf_control_plane_start`（brcmfmac.c:2147–2153） |

- **① 之后：** `arasan_probe` → `mmc_add_host` 把 host 设备挂到 mmc_bus（`sdio.c:729`），`sdio_scan_host` 发 CMD5/3/7、读 CIS，card 挂 mmc_bus（`sdio.c:654`），每个 function 设 `f->dev.bus = &sdio_bus` 后 `device_register`（`sdio.c:693`）。设备先于驱动出现；反过来驱动先注册，`device_register` 时也会触发同样的匹配。
- **② 绑定的是 function，不是网卡：** `brcmf_probe(F1)` 先 `sdio_enable_func`、枚举 AI core、下载固件和 NVRAM、放开 CR4、等 F2 ready，`func->dev.driver_data = bus`。
- **③ 只有固件跑起来才会有 wlan0：** BCDC 读到 `cur_etheraddr`、`BRCMF_C_UP` 成功后，填 `netdev.ops = &brcmf_netdev_ops`、`netdev.priv = bus`、`dev.parent = &func->dev`，再 `register_netdev`（它把 `priv` 拷到 `dev.driver_data`，挂到 net_bus，放进 `netdevices[]`，之后按 `netdev_find("wlan0")` 查找）。随后 `sdio_claim_irq`、`napi_enable`、打开卡中断。

所以 brcmfmac 一个模块两种身份：对下是 F1 的 `sdio_driver`，对上是 wlan0 的驱动（就是那张 ops 表）。两边的私有数据指向同一个 `brcmf_bus_state`：

```
sdio0:1 (F1) ──driver_data──▶ brcmf_bus_state ◀──priv── wlan0
     ▲                       (bus->lock、NAPI、tx_seq，内嵌 netdev)  │
     └──────────────────────────── parent ────────────────────────────┘
```

生命周期也跟着 F1 走：F1 解绑时 `brcmf_remove` 先 `sdio_release_irq` 再 `unregister_netdev`。

### 19.2 数据流

- **收包：** IRQ 62 自下往上只是通知（`arasan_sdio_irq` 关卡中断 → `napi_schedule`），真正搬数据是 `brcmf_napi_poll` 往下调 `sdio_cmd52`/`sdio_rw` → `host->ops->request`，再 `net_rx_dev` 往上交。
- **发包：** `ops->start_xmit`（`brcmfmac_xmit`）→ `sdio_rw(F2, W)` → `request`，一路往下调用。
- microSD 走另一个 platform 设备 SDHOST（`sdhost.c`/`sd.c`），不经过 sdio_bus。
