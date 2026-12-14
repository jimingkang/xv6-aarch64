# USB 键盘的硬件与寄存器视角（Raspberry Pi 3B+ / DWC2）

[usb-keyboard.md](usb-keyboard.md) 按软件步骤 0–9 讲键盘驱动。本文换一个角度：从 PCB 连线、DWC2 寄存器、
线上数据包和键盘内部状态四个层次，把同一个过程再走一遍，最后用真机日志逐段对账。

| 图 | 内容 |
| --- | --- |
| [images/usb-lan7515-board.svg](images/usb-lan7515-board.svg) | 板级连线：SoC 唯一一对 USB 差分线 → LAN7515（Hub + 千兆网卡）→ 4 个 USB-A 口和 RJ45 |
| [images/dwc2-register-control.svg](images/dwc2-register-control.svg) | 寄存器如何控制 DWC2：寄存器文件、复位/模式、帧计时器、中断汇聚、根端口、8 个主机通道、协议引擎、DMA |
| [images/usbkbd-register-timeline.svg](images/usbkbd-register-timeline.svg) | 泳道时序：从上电、核初始化、枚举、probe 到一次 SSPLIT/CSPLIT 轮询收包，每一步写了哪些寄存器 |
| [images/usbkbd-log-analysis.svg](images/usbkbd-log-analysis.svg) | 真机 + QEMU 日志逐段解码：SETUP 字节 → 线上包 → 主机寄存器值 → Hub/键盘内部变化 |
| [images/usb-chirp-timing.svg](images/usb-chirp-timing.svg) | 连接与复位期间的 D+/D− 波形：高速 Chirp 握手、全速、低速三种情况，对照日志里的 Hub 口状态值 |

## 1. 板级：DWC2 为什么只能当主机

![板级连线](images/usb-lan7515-board.png)

* BCM2837B0 里只有一个 USB 控制器：Synopsys DWC2 HS **OTG** 核，PHY 在片内（UTMI）。SoC 只引出 **一对** D+/D−。
* 这对线在板上直连 LAN7515 的上游口：90 Ω 差分、等长、板内短线，没有 ESD，没有 VBUS 开关，上游 VBUS 检测直接拉高。
  所以驱动直接写 `GUSBCFG.FORCEHOST`，从不做 OTG 的 ID 脚或 HNP 角色切换。
  这和 Android 手机不同：手机平时是 device（MTP/ADB），插 OTG 线或按 Type-C CC 才切成 host，并自己输出 5 V。
* LAN7515 内部是两级 Hub（`0424:2514` ×2），以太网 MAC（`0424:7800`）是挂在内部口上的一个 USB 设备。
  4 个 USB-A 口和千兆网口共享这一对 480 Mbps 的线，所以网口实际只有约 300 Mbps。
* 下游口的 VBUS 由 Hub 的 `PRTPWR` 引脚驱动外部限流开关，过流通过 `OCS_N` 报回 Hub。
  软件发 `SET_FEATURE(PORT_POWER)` 就是在翻这根引脚，端口状态里的过流位来自 `OCS_N`。
* 3B 的 LAN9514（Hub + 百兆网卡）连接方式相同。图里的引脚名按 Microchip 手册的习惯书写，具体网络名以官方简化原理图为准。

## 2. 寄存器如何控制 DWC2

![DWC2 寄存器控制](images/dwc2-register-control.png)

寄存器不是内存，而是 MMIO 映射出来的触发器和状态线，基址 `PERIPHERAL_BASE + 0x980000`。
`rd()` 和 `wr()`（`kernel/drivers/usb/host/dwc2.c`）就是 volatile 的 32 位读写。
每个位属于下面五种硬件语义之一：

| 语义 | 例子 | 软件要注意的地方 |
| --- | --- | --- |
| 配置位：写什么就保持什么 | `GUSBCFG.FORCEHOST`、`HCCHAR` 的地址/端点/MPS | 写入后直接驱动内部选择线 |
| 触发位：写 1 启动，完成后硬件自清 | `GRSTCTL.CSFTRST`、`HCCHAR.CHENA` | 要轮询到它清 0；`CHENA` 必须最后写 |
| 只读状态 / 硬件计数 | `HPRT0.CONNSTS`、`HFNUM`、`HCTSIZ` 剩余数 | 硬件边执行边改写 |
| W1C 事件位：写 1 清除 | `HCINT`、`HPRT0` 的 bit1/3/5 | 对 `HPRT0` 读改写时，要先屏蔽掉 W1C 位 |
| DMA 地址 | `HCDMA` | 必须填总线地址；OUT 前要 clean cache，IN 前后要 invalidate |

**一个主机通道就是一个“事务执行器”**，布置顺序固定，见 `channel_xfer()` 和 `dwc2_interrupt_rx_start()`：

1. `halt_channel`：写 `CHDIS`，等 `CHENA` 被硬件清 0。
2. `HCINT` 写 1 清除旧事件。
3. 对缓冲区做 cache clean 或 invalidate。
4. 依次写 `HCSPLT`、`HCDMA`、`HCTSIZ`。
5. 最后写 `HCCHAR | CHENA`，通道开始执行。
6. 协议引擎在线上发 token、收发数据和握手包，自动处理 DATA0/1 翻转和 CRC，并更新 `HCTSIZ` 和 `HCDMA`。
7. 结果落在 `HCINT`，再经 `HCINTMSK` → `HAINT` → `GINTSTS.HCHINT` → `GAHBCFG.GLBL_INTR_EN` 三级汇聚到 GIC。

通道分工：ch0 做控制传输，ch6 轮询键盘的中断 IN 端点，ch7 轮询 Hub 的状态端点。

## 3. 键盘从初始化到收包的寄存器时序

![寄存器时序](images/usbkbd-register-timeline.png)

| 阶段 | 寄存器 / 报文 |
| --- | --- |
| 0 上电 | VC 邮箱 `SET_POWER_STATE(USB_HCD)`。DWC2 的电源域归 GPU 管 |
| 1 核初始化 | `GAHBCFG=0` → 等 `AHBIDLE` → `CSFTRST` → `FORCEHOST` → `GINTMSK=HCHINT` → `GAHBCFG=DMA_EN\|GLBL_INTR_EN` |
| 2 枚举 | `HPRT0`：PWR → CONNSTS → RST 50 ms → ENA，然后在 ch0 上枚举 Hub 和键盘，键盘全程走 split |
| 3 probe | `SET_PROTOCOL(boot)`：`21 0B 00 00 …`；`SET_IDLE(0)`：`21 0A 00 00 …`；中断 URB 交给 ch6 |
| 4 轮询 | ① SSPLIT → TT 回 ACK → `irq_fast` 等 2 个微帧 → ③ CSPLIT，结果是 NYET（再取）、NAK（bInterval 后重来）或 DATA（DMA 写进 `kbd->report`，然后 XFERCOMPL）→ `rx_complete` → `rx_work` → 重新提交 |

split 的中间状态（SSPLIT ACK、窗口内的 NYET）在 `dwc2_irq` 的快速路径里直接处理，
因为 CSPLIT 必须在 SSPLIT 之后几个 125 µs 微帧内发出。走调度器或打一行串口日志都会错过这个窗口。

## 4. 日志逐段对账

![日志分析](images/usbkbd-log-analysis.png)

①–⑨ 行取自 3B+ 真机日志 [logs/pi3bplus-usbkbd-bytes-trace2.log](logs/pi3bplus-usbkbd-bytes-trace2.log)，
⑩⑪ 行取自 QEMU 日志 [logs/qemu-usbkbd-trace2.log](logs/qemu-usbkbd-trace2.log)。几个关键值：

| 日志里的值 | 解码 |
| --- | --- |
| `hprt=100f` | PWR、CONNSTS、CONNDET、ENA、ENACHNG 都置位；bit18:17=0，高速 |
| Hub 设备描述符 `12 01 00 02 09 00 02 40 24 04 14 25` | USB 2.0 Hub，protocol 2 即 multi-TT，EP0 MPS 64，`0424:2514` |
| Hub 描述符 `09 29 04 0d 00 32 01 02 ff` | 4 口；单口供电、复合设备、单口过流；100 ms 上电稳定；口 1 不可拔（接的是内置 Hub 和网卡） |
| 口 3 状态 `01 03 01 00` → 复位后 `03 03 11 00` | 已连接、已上电、**低速**（键盘的 1.5 kΩ 上拉接在 D− 上）；复位后多了 ENABLE 和 C_RESET |
| `hcsplt=8000c083` | SPLTENA、XACTPOS=全部、HUBADDR=1、PRTADDR=3 |
| `hcchar=20040` → `20008` → `1020008` | LSPDDEV、EP0 控制；MPS 从 64 改成 8；SET_ADDRESS 之后 DEVADDR=4 |
| `hcint=22` / `21` | ACK\|CHHLTD：TT 收下了 SSPLIT；ACK\|XFERCOMPL：CSPLIT 取回了数据 |
| 键盘设备描述符 `12 01 10 01 00 00 00 08 7a 2a 47 8a …` | USB 1.1，EP0 MPS 8，`2a7a:8a47` |
| 配置描述符 59 字节，`bytes=8/8 ×7 + 3/3` | 低速 EP0 一包最多 8 字节；`hctsiz` 在 `0` 和 `40000000` 之间交替，就是 DATA0/DATA1 翻转 |
| `07 05 81 03 08 00 0a` | EP1 IN，中断，MPS 8，间隔 10 ms（接口 0 = 3/1/1 boot 键盘） |
| `HCCHAR=810e8808 HCTSIZ=80008` | ch6：CHENA \| 地址 4 \| 中断 \| 低速 \| IN \| EP1 \| MPS 8；1 包 8 字节 DATA0 |
| QEMU `HAINT=40 HCINT6=3`，报告 `0 0 8 0 …` | 通道 6 完成（XFERCOMPL\|CHHLTD），usage 0x08 就是 `e`；下一次布置的 `HCTSIZ=40080008` 换成 DATA1 |

**键盘那一侧发生的事**（来自 USB 规范和常见键盘 MCU 的结构，不是日志直接观测到的）：
* 描述符是 ROM 里的常量表，固件每次拷 8 字节进 EP0 缓冲区。
* 设备地址存在 SIE 的地址寄存器里。固件在 SET_ADDRESS 的状态阶段完成之后才写入，总线复位时硬件把它清 0。
* 配置号、boot/report 协议、idle 周期都只是固件里的 RAM 变量。SET_CONFIGURATION 之后，固件才打开 EP1 的使能位。
* EP1 平时状态是 NAK。扫描矩阵发现按键变化时，固件把 8 字节报告写进 EP1 缓冲区并标记就绪；发出后 SIE 翻转 DATA0/1，状态回到 NAK。
  主机的 `interrupt_in_toggle` 是这个翻转位的镜像，两边不一致时主机报 DTERR。

QEMU 不模拟 TT 的 ACK 和 NYET，所以 QEMU 日志里 `HCINT6` 直接是 3。完整的 split 握手只能在真机上看到。

## 5. 速度识别与高速 Chirp 握手

![Chirp 时序](images/usb-chirp-timing.png)

* 设备用上拉电阻声明速度：接在 D+ 上是全速，接在 D− 上是低速。高速设备也先挂 D+ 上拉，装成全速设备连接。
* 主机复位时把总线拉成 SE0，至少 10 ms（DWC2 根端口用 50 ms）。高速设备在复位期间往 D− 注入 17.78 mA，发 1–7 ms 的 Chirp K。
  这时只有对端接着 45 Ω，所以幅度约 800 mV。
* 高速主机回应 K-J-K-J… 交替序列。设备认出 3 对 KJ 后，500 µs 内断开 1.5 kΩ 上拉、接上自己的 45 Ω 端接。
  两端各一个 45 Ω 并联，幅度降到约 400 mV，也就是高速信号的正常摆幅。
* 软件看不到 Chirp 本身，只能看到前后两个状态值：Hub1 口1（内置 Hub2，高速）从 `status=101` 变成 `status=503`，多出 bit10 HIGH_SPEED。
  键盘所在的口 3 从 `301` 变成 `303`，bit9 LOW_SPEED 一开始就置位，低速设备不做 Chirp。

## 6. USB 总线方式小结

* **分层星形，点对点链路**：每根线缆都是一对 D+/D−，靠 Hub 层层转发组成逻辑总线。地址 7 位，最多 127 个设备，Hub 最多 5 层。
* **主机轮询、半双工**：只有主机发起事务，设备只应答发给自己地址的 token。键盘的“中断”其实是主机每 bInterval 问一次，没数据就回 NAK。
* **下行广播、上行点对点**：高速包转发到所有已使能的高速口，设备按地址过滤。低速和全速口只看到 TT 重新生成的包，所以主机要用 split。
* **帧**：每 1 ms 一个 SOF，高速再细分为 8 个 125 µs 微帧（就是 `HFNUM`）。周期传输预留带宽，控制和批量传输使用剩余时间。
* **电气层**：差分信号；J/K/SE0 三种线路状态；NRZI 编码加位填充；每个包是 SYNC + PID + 数据 + CRC + EOP。
  速度由设备端上拉电阻声明（D− 为低速，D+ 为全速；高速通过 chirp 升级），复位就是持续 SE0。
* **三层协议**：包（由 DWC2 协议引擎处理）→ 事务（写一次 `CHENA`，结果在 `HCINT`）→ 传输（`control()` 或反复提交的中断 URB）。

## 7. 协议分层总结（按 usbzh “USB2.0 令牌、事务及传输抓包分析”的顺序）

[usbzh.com 的这个专栏](https://www.usbzh.com/article/forum-44.html)共 57 篇，用总线分析仪的抓包从下往上讲：
包 → 包字段 → 三类包 → 事务 → 数据翻转与 PID 序列 → 传输实例。下面按它的顺序归纳，
原文个别数字按 USB 2.0 规范做了修正，每层末尾注明它在本项目 DWC2 上的对应。

### 7.1 三层结构与帧

* 包是最小单位；事务 = 令牌包 + 可选数据包 + 握手包；传输由若干事务组成，完成一个请求。传输类型有控制、中断、批量、同步四种。
* 每个包的外框是 SYNC + 内容 + EOP。低速和全速的 SYNC 是 8 位，高速是 32 位。
* 全速每 1 ms 一帧（以 SOF 开头），高速再分为 8 个 125 µs 的微帧。
* DWC2：`HFNUM` 是帧号和微帧号；写一次 `CHENA` 就是发起一个事务。

### 7.2 包字段

| 字段 | 宽度 | 要点 |
| --- | --- | --- |
| PID | 8 位 | 低 4 位是类型，高 4 位是它的按位取反，用于自检 |
| ADDR | 7 位 | 0 是枚举前的默认地址，1–127 由 SET_ADDRESS 分配；令牌包是广播的，设备按地址过滤 |
| ENDP | 4 位 | 最多 16 个端点号，方向由 PID 决定，EP0 必须有 |
| 帧号 | 11 位 | 0–2047 循环 |
| CRC5 / CRC16 | 5 / 16 位 | 令牌包用 CRC5，数据包用 CRC16 |

PID 低 4 位：令牌 OUT 0001、IN 1001、SOF 0101、SETUP 1101；握手 ACK 0010、NAK 1010、STALL 1110、NYET 0110；
数据 DATA0 0011、DATA1 1011、DATA2 0111、MDATA 1111；特殊 PRE/ERR 1100（按场景区分）、SPLIT 1000、PING 0100。

### 7.3 令牌包

* IN、OUT、SETUP、PING：PID(8) + ADDR(7) + ENDP(4) + CRC5(5)，共 24 位，只有 PID 不同。
* SOF：PID + 11 位帧号 + CRC5，共 24 位。
* SPLIT：PID + Hub 地址(7) + SC(1) + 端口号(7) + S(1) + E/U(1) + ET(2) + CRC5，共 32 位。SC=0 是 SSPLIT，SC=1 是 CSPLIT；ET 为 00 控制、01 同步、10 批量、11 中断。
* PRE：只在全速总线上提示 Hub“下一个包发往低速设备”。高速 Hub 用 SPLIT 代替它。
* DWC2：`HCCHAR` 的 DEVADDR/EPNUM 就是 ADDR/ENDP；`HCSPLT` 的 HUBADDR/PRTADDR/COMPSPLT 就是 SPLIT 令牌的 Hub 地址、端口号和 SC（日志里的 `hcsplt=8000c083`）。

### 7.4 握手包

| 握手 | 含义 | DWC2 `HCINT` |
| --- | --- | --- |
| ACK | 正确收到 | bit5 |
| NAK | 暂时不能收或发（IN 没数据，OUT 没空间） | bit4 |
| STALL | 端点 HALT，或不支持这个请求 | bit3 |
| NYET | 高速 OUT：这次收下了，下次可能没空间；分割事务：TT 还没完成 | bit6 |
| ERR | Hub 报告它下面的低速或全速设备出错，只出现在分割事务里 | 归入 XACTERR 一类错误位 |

STALL 分两种。协议 STALL 只针对控制端点上这一次不支持的请求，下一个 SETUP 到来时自动清除。
功能 STALL 是端点被置为 HALT，要用 `CLEAR_FEATURE(ENDPOINT_HALT)` 才能解除。

### 7.5 数据包

* 结构是 PID + 数据 + CRC16，不带地址，必须紧跟在一个令牌包后面。DATA0/DATA1 交替使用；DATA2 和 MDATA 只用于高速同步传输和分割事务。
* 单包最大载荷取决于传输类型（原文写的“低速 8、全速 1023、高速 1024”过于笼统）：

| 传输类型 | 低速 | 全速 | 高速 |
| --- | --- | --- | --- |
| 控制 | 8 | 8/16/32/64 | 64 |
| 中断 | 8 | 64 | 1024 |
| 批量 | 不支持 | 64 | 512 |
| 同步 | 不支持 | 1023 | 1024 |

* 一个包比 MPS 短就表示传输结束。数据正好是 MPS 的整数倍时，要再补一个长度为 0 的包（ZLP）。DWC2 上表现为 `HCTSIZ` 的剩余字节数不为 0。

### 7.6 事务

| 事务 | 包序列 | 要点 |
| --- | --- | --- |
| SETUP | SETUP → DATA0(8) → ACK | 设备必须 ACK，不能回 NAK |
| OUT | OUT → DATAx → ACK/NAK/STALL/NYET（仅高速） | |
| IN | IN → DATAx/NAK/STALL → ACK（主机回） | |
| PING | PING → ACK/NAK | 高速批量和控制 OUT 专用：先问有没有空间，避免白发一大包数据 |
| SPLIT | SSPLIT … CSPLIT | 高速主机经 Hub 的 TT 访问低速和全速设备 |
| 同步 | 令牌 + 数据 | 没有握手，也不重发 |

* 批量和控制的分割事务：SSPLIT 被 TT 收下后回 ACK，再用 CSPLIT 取结果（NYET 表示还没完成，否则是数据或 ACK/NAK/STALL）。
* 中断和同步的分割事务：SSPLIT 要在特定微帧发出，CSPLIT 要在随后的微帧窗口内去取；跨多个微帧的数据用 MDATA 标记“后面还有”。
* DWC2：键盘日志里的 `hcint=22`（ACK|CHHLTD）就是 TT 收下了 SSPLIT；`irq_fast` 等 2 个微帧再发 CSPLIT，就是在对准这个窗口。高速 PING 对应 `HCTSIZ` 的 DoPing 位（bit31），本驱动没有用到。

### 7.7 数据翻转与 PID 序列

* 收到 ACK，双方都翻转。收到 NAK 或 ACK 丢失，发送方原样重发；接收方看到 PID 没变，就丢掉这个重复包但仍回 ACK。
* 控制传输：SETUP 固定 DATA0；数据阶段从 DATA1 开始逐包交替；状态阶段固定是零长度的 DATA1，方向与数据阶段相反（没有数据阶段时是 IN）。
* 中断和批量：DATA0/DATA1 一直交替。SET_CONFIGURATION、SET_INTERFACE、CLEAR_FEATURE(HALT) 把翻转位复位成 DATA0。
* 同步：全速只用 DATA0；高速每个微帧发多个包时用 DATA2/DATA1/MDATA 的组合表示序号。
* DWC2：`HCTSIZ.PID` 0/2 就是 DATA0/DATA1；`interrupt_in_toggle` 是设备翻转位在主机这边的镜像，两边不一致时报 DTERR。

### 7.8 传输实例：枚举与标准请求

* GET_DESCRIPTOR 是控制读：SETUP → 一个或多个 IN → 零长度 OUT（状态阶段）。
* SET_ADDRESS 是无数据控制：SETUP → 零长度 IN。设备在状态阶段完成之后才切换到新地址。
* SET_CONFIGURATION、SET_FEATURE、CLEAR_FEATURE 也是无数据控制；GET_STATUS 是控制读，返回 2 字节；厂商请求分有数据和无数据两种，结构相同。
* 补充专题：事务不能跨越 SOF（帧尾剩余时间不够就不发）；设备端怎样响应 IN 和 OUT 令牌（SIE 自动回 NAK）；远程唤醒。
* 第 4 节的 xv6 日志就是这一层的实例。

这套文章是“先拆包、再组事务、最后看传输”，和本文从 DWC2 寄存器往上推的顺序正好相反：
包这一层由协议引擎自动处理，事务对应一次 `CHENA` 加上 `HCINT` 里的结果，传输对应软件里的 `control()` 和 URB。

## 重新生成

```bash
python3 tools/rpi3_usbkbd_regtimeline_svg.py      # usbkbd-register-timeline.svg
python3 tools/rpi3_usbkbd_loganalysis_svg.py      # usbkbd-log-analysis.svg
python3 tools/rpi3_usb_chirp_svg.py                # usb-chirp-timing.svg
for f in usb-lan7515-board dwc2-register-control usbkbd-register-timeline usbkbd-log-analysis usb-chirp-timing; do
  rsvg-convert doc/readme/rpi3/images/$f.svg -o doc/readme/rpi3/images/$f.png; done
```

`usb-lan7515-board.svg` 和 `dwc2-register-control.svg` 是手写的 SVG，直接编辑即可。
