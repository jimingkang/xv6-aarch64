# 树莓派 3 SDIO Wi-Fi：6 个 SDIO 问题和实板上发现的 3 个问题

本文记录板载 Wi-Fi（3B+，BCM43455，SDIO 接在 BCM2837 的 Arasan SDHCI 控制器上）这一轮修改：

- 原来列出的 6 个 SDIO 问题，每个问题的原因、修改和实板结果；
- 在 3B+ 实板上调试时又发现的 3 个问题：固件末尾校验误报、卡中断风暴、DHCP 期间的忙轮询；
- 为什么最后改用 `rpi3-java` 分支的 brcmfmac。

协议本身（CMD52/53、F0/F1/F2、SDPCM、BCDC）见 [sdio-wifi-protocol.md](sdio-wifi-protocol.md)。
图由 `python3 tools/rpi3_sdio_fixes_svg.py` 生成，数字取自实板 `make WIFI_TRACE=1` 的日志。

![总览](images/sdio-fix-overview.svg)

从开机到收发数据的完整流程（九个阶段，有动画）见 [sdio-wifi-protocol.md 第 17 节](sdio-wifi-protocol.md#17-实板通信流程从配置到数据收发)。

| 提交 | 内容 |
|---|---|
| `60e306d` | 单个伪中断不再屏蔽 10 ms，连续伪中断才延后 |
| `8ef23b4` | 块模式、窗口缓存、50 MHz、分频修正、系统 DMA（第一版 credit/glom 后来被替换） |
| `89f340d` | brcmfmac、net、wifi_trace 改用 rpi3-java 的实现，保留 SDIO 层改动 |
| `789eaf7` | 移植 rpi3-java 的 MT7601U USB 网卡驱动，`wifi` 命令优先连 USB 网卡 |
| `d732a44` | 固件末尾校验改为对齐比较，不一致只警告 |
| `7e999b7` | Arasan 卡中断：检测和信号一起开关 |
| `587db88` | poll 钩子只在有挂起中断时调度 NAPI |

---

## 1. 64 B CRC 上限（问题 1）

![CMD53 与块模式](images/sdio-fix-cmd53.svg)

**现象**：以前 F1 上 512、256、128 B 的字节模式 CMD53 都报 data CRC 错误，只有 64 B 稳定。驱动
出错后把上限一路减半，最后停在 64 B。

**原因**：BCM4345 F1 的块大小是 64 B，芯片的字节模式只在不超过块大小时可靠。SDIO 规范允许卡这样
限制（Linux 里对应 `MMC_QUIRK_BLKSZ_FOR_BYTE_MODE`）。Linux 的 `sdio_io_rw_ext_helper()` 整块
都走块模式，只有不满一块的零头才用字节模式，所以 Linux 在 F1 上从来不会发超过 64 B 的字节模式。
以前的驱动从不写 FBR 块大小，所有传输都用字节模式。

时钟不是原因：那时总线实际只有 12.5 MHz（见第 3 节），比标称还低。

**修改**：

- `brcmf_probe` 设 F1 块大小 64、F2 块大小 512（`brcmfmac.c:2528`、`:2531`）。
  `sdio_set_block_size()`（`sdio.c:382`）写 FBR 0x10/0x11 后读回确认；CCCR 有 SMB 位，并且主机
  支持多块时才打开块模式。
- `sdio_rw()`（`sdio.c:337`）把一次传输拆成两部分：整块用块模式 CMD53（`sdio_cmd53_blocks`，
  `sdio.c:303`，每条最多 511 块），零头用字节模式。

## 2. 块模式、多块和窗口缓存（问题 2）

- **多块**：Arasan 侧 `arasan_pio_transfer()`（`arasan_sdio.c:307`）支持多块传输：设 `BLKSIZECNT`
  和 `TM_MULTI_BLOCK`，逐块等 `READ_RDY`/`WRITE_RDY`，缓冲区不需要对齐。
- **出错退路**：`brcmf_backplane_transfer()`（`brcmfmac.c:532`）中，块模式出错时本次开机改用字节
  模式；字节模式出错时上限减半，和原来的行为一样。
- **窗口缓存**：backplane 地址的高 17 位要用 3 条 CMD52 写进 SBADDR（0x1000a/b/c）。
  `brcmf_set_backplane_window()`（`brcmfmac.c:444`）记住当前窗口，相同就跳过；任何传输出错都作废
  缓存。
- **固件写入**：固件按 8 KB 一块读出、写入（`BRCMF_IO_CHUNK`）。

**实板结果**：

```
brcmfmac: F1 block 64, F2 block 512, block mode on, bus 50000000 Hz (high speed)
brcmfmac: firmware reset-vector=b83ef198 verified (550 ms, F1 block mode)
```

600 KB 固件 550 ms 写完，全程没有 `block-mode CMD53 failed`。用 `make SDIO_BLOCK_MODE=0` 可以
关掉块模式做对比。

## 3. 50 MHz 高速（问题 4）

![时钟](images/sdio-fix-clock.svg)

有两处问题：

1. **分频错误**：以前按 2 的幂分频。200 MHz 基频下，要 25 MHz 时取到了 200/16 = 12.5 MHz。现在按
   SDHCI 3.0 的 10 位分频 `SDCLK = base / (2N)` 计算（`clock_divider`，`arasan_sdio.c:233`），
   25 MHz 时 N=4，50 MHz 时 N=2，并打印实际频率。
2. **高速模式**：`sdio_set_speed()`（`sdio.c:553`）按图中 5 步切换：先在 25 MHz 下读 32 B 公共 CIS
   作为参照；CCCR 0x13 有 SHS 位时写 EHS；主机升到 50 MHz；再读一次 CIS 和参照比较，不一致就退回
   25 MHz。

Pi 3 的 Wi-Fi 总线只有 3.3 V，不能切到 1.8 V，所以 UHS-I（SDR50/SDR104）用不了，50 MHz 就是上限。
主机侧不设 `CONTROL0` 的 HS 位，和 Linux 的 `SDHCI_QUIRK_NO_HISPD_BIT` 一致。

**实板结果**：`sdio: high speed, bus clock 50000000 Hz`。`make SDIO_HS=0` 可以停在 25 MHz。

## 4. 主机 DMA（问题 3）：ADMA2 硬件上做不了

实板打印 `arasan-sdio: CAP0=0`：这块控制器的能力寄存器是空的，没有 ADMA2，也没有 SDMA。Linux 在
这块控制器上带 `SDHCI_QUIRK_MISSING_CAPS`，同样只用 PIO。

替代方案用的是**系统 DMA 控制器**，下游 `bcm2835-mmc` 驱动就是这样做的：

- 通道 4，DREQ 11，外设一侧地址 `0x7E300020`（EMMC_DATA），内存一侧 `0xC0000000 | 物理地址`；
- 经过 64 KB 对齐的中转缓冲区，传输前清缓存，读完后作废缓存；
- 出错或超时 100 ms 后，本次开机改回 PIO。

代码在 `arasan_dma_transfer()`（`arasan_sdio.c:371`），默认关闭，用 `make ARASAN_DMA=1` 打开。
**还没在实板上跑过。**

## 5. credit 流控和超帧（问题 5、6）

![credit 与超帧](images/sdio-fix-credit.svg)

**credit**：固件在每个收到的 SDPCM 帧头里给出 `tx_max = hdr[9]`，主机只能发
`seq ∈ [tx_seq, tx_max)`（模 256）范围内的帧，超出窗口的帧会被固件丢掉。以前驱动完全不看
`hdr[9]`。现在的 `brcmf_send_ether_locked()`（`brcmfmac.c:1118`）：

- 有 credit 就直接写 F2，可以连续发多帧；
- 没有 credit 时继续从 F2 读帧，帧头会带回新的 `tx_max`，读到的帧进 RX 队列交给 NAPI；约 20 ms
  后仍没有 credit，才丢掉这一帧并打印；
- 窗口超过 0x40 视为异常，按 `tx_seq + 2` 处理（与 Linux 相同）。

实板上固件给的窗口很宽：`tx ... seq=22 tx_max=62 window=40 credit-wait=0`，发送从不需要等。

**超帧**：一个 F2 帧里可以装多个子帧。头里的长度超过 `BRCMF_FRAME_MAX` 时，驱动把整个超帧读进
16 KB 的 `super[]`，再由 `brcmf_super_next_locked()`（`:1369`）逐个拆出子帧分发。帧头校验失败时，
`brcmf_rx_terminate_locked()`（`:1348`）写 FRAMECTRL=`RF_TERM`，丢掉这一帧，后面的帧就不会错位。

**和原来目标的差别**：第一版（`8ef23b4`）里我自己写的 glom 读法和 16 帧发送队列，在实板上关联
失败，已经删掉。现在用的是 rpi3-java 在实板上验证过的实现：

- `bus:rxglom` 设为 0（`:2343`），不主动请求超帧；固件自己发来的超帧照常拆开；
- 所以"一次 CMD53 读出多帧"这项提速没有做，第 5 项只算部分完成。

## 6. 为什么改用 rpi3-java 的 brcmfmac

第一版提速改动烧到 3B+ 上以后，固件能加载，但关联失败：`wifi: association failed`。而用户确认
`rpi3-java` 分支的 Wi-Fi 在实板上是好的。所以合并方式定为（`89f340d`）：

- `brcmfmac.c`、`net.c`、`wifi_trace.h` 直接用 rpi3-java 的版本：它的 credit 等待、超帧拆分、
  RF_TERM、`bus:rxglom=0`、DHCP 后关闭省电，以及 Wi-Fi 上 TCP 2 KB 窗口和乱序段保留，都在实板上
  验证过；
- 在它上面重新加回 SDIO 层的改动：块大小、块模式、窗口缓存、8 KB 固件写入、连续伪中断才延后；
- 去掉自己写的发送队列、glom 和 `BRCMF_RXGLOM` 开关，新增 `SDIO_BLOCK_MODE` 开关。

后来发现，rpi3-java 能联网的另一个原因是它带了 MT7601U USB 网卡驱动：`wifi` 命令先用 wlan1
（USB），失败才用板载 wlan0。这部分也移植了过来（`789eaf7`，cherry-pick 自 rpi3-java `14d382f`）。
本文后面的测试都是板载 wlan0。

---

## 7. 问题 A：固件末尾校验误报

![末尾校验](images/sdio-fix-tail.svg)

**现象**：合并后第一次上板，日志在固件下载完以后停在

```
brcmfmac: firmware tail verify failed at 94bdd
brcmfmac: firmware RAM download failed
```

wlan0 没有建起来，`wifi` 直接失败，`brcmfmac_connect()` 一开头就返回了。

**原因**：末尾校验是 `8ef23b4` 里新加的：写完固件后读回最后 64 B 比较，用来发现块模式写错的情况。

- BCM43455 固件长 609309 = 0x94c1d 字节，不是 4 的倍数，所以最后 64 B 从奇数地址 0x94bdd 开始。
- backplane 访问带 `SBSDIO_SB_ACCESS_2_4B_FLAG`，芯片按 32 位字读写，地址的低 2 位不起作用。从
  0x94bdd 读回来的，其实是从 0x94bdc 开始的字，和缓冲区里的字节错开 1 个字节。
- 于是 `memcmp` 必然不一致，固件被判定为加载失败。

rpi3-java 没有这项校验，它只读回地址 0 的复位向量，而地址 0 是对齐的。QEMU 不模拟 Wi-Fi 芯片，这段
代码在 QEMU 里根本跑不到，所以只有在实板上才会暴露。

**修改**（`d732a44`，`brcmfmac.c:882`）：只比较对齐的整字（0x94bdc..0x94c1c，16 个字）；不一致时
只打印 `warning`。复位向量检查照旧，失败才判定加载失败。

**实板结果**：`firmware reset-vector=b83ef198 verified`，没有 warning。这说明块模式写入本身是
正确的，错的是校验。

## 8. 问题 B：卡中断风暴

![卡中断](images/sdio-fix-irq.svg)

**现象**：`WIFI_TRACE=1` 的日志里，从 `sup_wpa` 到 GET_BSSID 那 2.4 s 中，几乎每次 NAPI 读到的
CCCR 0x05（INT_PENDING）都是 0：

```
wifi8: t=5884 irq DAT1 -> CARD_INT -> IRQ 62 x1 (total 20) ...
wifi8: t=5891 irq DAT1 -> CARD_INT -> IRQ 62 x1 (total 21) ...
...
wifi11: t=8113 napi spurious=269 deferred=32: CARD_INT masked 1 tick
```

日志上看是约 8 ms 一次，其实每行 trace 在 115200 波特率下要 7.5 ms 才打完，真实情况是**一重开
中断就立刻再来**。连续伪中断后屏蔽一个 tick 的兜底机制（`BRCMF_SPURIOUS_BURST`，
`brcmfmac.c:377`）限制了 CPU 占用，但每个 tick 里 CARD_INT 大半时间都被屏蔽，真帧最多要多等
10 ms。另一次启动的日志数字几乎一样（271/32 对 269/32），可以稳定复现。

**原因**：SDHCI 的卡中断有两个开关：

| 寄存器 | bit 8 | 作用 |
|---|---|---|
| `IRPT_MASK`（0x34） | Card Interrupt Status Enable | 主机是否检测 DAT1 上的卡中断 |
| `IRPT_EN`（0x38） | Card Interrupt Signal Enable | 检测到后是否发出 IRQ |

SDHCI 规范要求：处理卡中断之前清掉 Card Interrupt Status Enable，等卡里所有中断都清掉以后再
置上；检测会随之停止和重新开始，"以防误触发"。Linux 的 `sdhci_enable_sdio_irq_nolock()` 也是两个
一起开关。

我们的驱动在探测时把 `IRPT_MASK` 设成全 1，之后再也不动，只开关 `IRPT_EN`。于是处理期间锁存的
CARD_INT（包括我们自己的 CMD53 占用 DAT1 时误锁存的）一直挂着，NAPI 处理完一重开 `IRPT_EN` 就
立刻再触发一次。卡里其实没有挂起的中断，读 CCCR 得到 0，就成了伪中断。

另外，`arasan_request()` 每条命令发出前都执行 `wr(EMMC_INTERRUPT, 0xffffffff)`，会把 CARD_INT 也
清掉。如果卡中断刚好在这之前锁存、IRQ 处理程序还没来得及读，这个真中断就丢了。

**时序**：下表是旧代码处理一帧的完整过程。

- 「关 EN，写 1 清」是两次写：`IRPT_EN` 写 0 关掉 IRQ；`INTERRUPT` 是写 1 清零（W1C）的状态位，
  往 bit 8 写 1 是把它清掉。
- 「陈旧状态」指 Arasan 卡中断检测电路内部记下的「DAT1 曾经低过」，它不是 `INTERRUPT[8]`
  这一位本身：那一位在⑤重开 EN 之前已经写 1 清过了。

| 时刻 | DAT1 | 芯片 CCCR 0x05 | 检测电路 | IRPT_MASK[8] | IRPT_EN[8] | INTERRUPT[8] |
|---|---|---|---|---|---|---|
| ① 帧到，芯片拉低 DAT1 | 低 | 1 | 检测到，锁存 | 1 | 1 | 1 → IRQ |
| ② 顶半部：关 EN，写 1 清 | **还是低**（芯片还没被应答） | 1 | 仍在检测，**又记下一次** | 1 | **0** | 写 1 清成 0，随即又被置 1（EN=0，不报） |
| ③ NAPI 发 CMD53：读 INTSTATUS、读 F2 | 作为数据线来回翻转 | 1 → 0 | 仍在检测，**翻转里的低电平也被记下** | 1 | **0** | 1 |
| ④ 应答完成，芯片松开 DAT1 | 高 | 0 | 内部仍留着②③记下的状态 | 1 | **0** | 1 |
| ⑤ `irq_complete`：先写 1 清，再开 EN | 高 | 0 | 残留状态把 INTERRUPT[8] 置回 1 | 1 | 1 | **1 → IRQ（伪）** |
| ⑥ NAPI 读 CCCR 0x05 | 高 | **0** | — | 1 | 0 | 伪中断计数 +1 |

②到④期间 EN=0，INTERRUPT[8] 置 1 也只是记在寄存器里，不会打断 CPU；⑤一重开 EN，积下的状态就
变成一次 IRQ。陈旧状态有两个来源：

- ②：真中断还没应答时 DAT1 仍是低电平，被**重复**记了一次。这次中断是真的，但本轮已经处理了。
- ③：我们自己的 CMD53 传数据时，DAT1 作为数据线翻转，被**误当成**卡中断。

到⑤时这两件事都已经过去：DAT1 是高电平，芯片里也没有挂起的中断。但 `IRPT_MASK` 一直是 1，检测
电路从来没有重启过，所以残留的状态还在。

Arasan 检测电路的内部实现，BCM2837 的文档没有公开，②③是根据现象推出来的，依据有三条：

- 伪 IRQ 时 CCCR 0x05 都是 0；
- 旧代码重开 EN 之前已经清过 INTERRUPT[8]，它还是马上又置位，说明寄存器之外还有内部状态；
- 只改成连 `IRPT_MASK` 一起开关，伪中断就从 269 降到 0。

至于②和③哪个是主要来源，没有单独测过。

修改后的顺序：顶半部 EN=0、MASK=0、写 1 清；结束时先写 1 清，再 MASK=1、EN=1。这样②到④期间
检测电路是停着的，什么也不会记下。

**修改**（`7e999b7`，`arasan_sdio.c`）：

- 探测时 `IRPT_MASK = ~CARD_INT`，卡中断检测先关着（`:558`）；
- `arasan_card_irq_off()`（`:631`）：进中断时关 IRQ、关检测、清状态；
- `arasan_card_irq_on()`（`:621`）：NAPI 结束时先清状态（这时检测还关着，旧状态不会留下），再开
  检测、开 IRQ。卡如果仍然拉低 DAT1，检测重启后会重新置位；
- 每条命令前清状态改成 `~INT_CARD_INT`（`:506`、`:531`），不再清掉 CARD_INT；
- 连续伪中断延后一个 tick 的机制保留，作为兜底。

**实板对比**（都是 `WIFI_TRACE=1`，同一个 AP）：

| | 修改前 | 修改后 |
|---|---|---|
| `sup_wpa` 之后 2.4 s 内的伪中断 | 269（延后 32 次） | 0 |
| 到 `wifi: associated` 为止的 IRQ 数 | 300 多 | 35 |
| 每个 IRQ 是否读到帧 | 大多数读不到 | 几乎每次都有（`spurious-before=0`） |
| 关联时间（SET_SSID 到握手完成） | 约 10 s | 约 10 s |

关联时间没有变，因为时间主要花在 WPA 握手上：路由器的 M1 在 GET_BSSID 确认关联之前就来了 3 次，
驱动先用后备 RSN IE 回 M2，都没被接受。这是 rpi3-java 握手流程原来的行为，和 SDIO 无关。

## 9. 问题 C：DHCP 期间的忙轮询

**现象**：修好卡中断之后，DHCP 那几行出现了

```
wifi11: t=16723 napi frames=1 ... spurious-before=28209
wifi11: t=16821 napi frames=2 ... spurious-before=3222
```

16.08–16.72 s 之间只来了 1 个 IRQ，NAPI 却空跑了 28209 次，大约每秒 4.4 万次，每次都发一条 CMD52
读 CCCR。

**原因**：DHCP、ARP、TCP 等回复时，`net.c` 在循环里不停调用 `netdev_poll_one/all`
（`net.c:249`、`:871`）。驱动的 `brcmfmac_poll_device()` 每次都无条件调度 NAPI，等于在 SDIO
总线上忙轮询。以前的日志看不到这个，因为 trace 在 DHCP 之前就到了 300 行上限。

**修改**（`587db88`，`brcmfmac.c:1690`）：只在 `arasan_sdio_irq_pending()` 为真时才调度 NAPI，和
连接看门狗 `brcmf_state_worker()` 的做法一致。现在中断可靠了，帧都靠 DAT1 中断送达。

**还没在实板上验证**：修改后 DHCP 那一行的 `spurious-before` 应该接近 0，DHCP 照常完成。

---

## 10. 编译开关和排查

| 开关 | 默认 | 作用 |
|---|---|---|
| `SDIO_HS` | 1 | 0：停在 25 MHz |
| `SDIO_BLOCK_MODE` | 1 | 0：CMD53 只用字节模式（F1 每条 ≤ 64 B） |
| `ARASAN_DMA` | 0 | 1：CMD53 数据走系统 DMA（未上板） |
| `SDIO_TRACE` | 0 | 1/2：每条 SDIO 命令 |
| `WIFI_TRACE` | 0 | 1/2：wifi1–wifi11 步骤；`WIFI_TRACE_LIMIT`（默认 300）限制 wifi8–11 的行数 |

Wi-Fi 连不上时，按下面的顺序排查：

1. 先看开机日志有没有 `firmware reset-vector=... verified` 和 `control plane ready`；没有就是固件
   加载阶段出了问题，`wifi` 命令会不打印原因直接失败；
2. 依次试 `make SDIO_HS=0`、`make SDIO_BLOCK_MODE=0`；
3. 用 `make WIFI_TRACE=1` 看最后停在哪一步（wifi3 识别芯片、wifi4 下载固件、wifi5 F2 就绪、
   wifi6 BCDC、wifi7 关联/握手/DHCP）。

## 11. 还没做的

- 吞吐量还没测过；
- `ARASAN_DMA=1` 和主动请求 glom（`bus:rxglom=1`）都还没在实板上验证；
- 关联要约 10 s：可以在收到 M1 时先去取 `assoc_req_ies`，不要等到 GET_BSSID；
- 第 9 节的修改要在实板上确认。
