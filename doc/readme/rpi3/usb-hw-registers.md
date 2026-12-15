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
| [images/usbkbd-ahb-path.svg](images/usbkbd-ahb-path.svg) | 以 DWC2 的 AHB 从口 / 主口为骨架：寄存器、DMA、中断线、UTMI+/PHY、D+/D−、TT 到键盘，一次按键的 11 步各走哪条路 |
| [images/dwc2-ahb-reg-control.svg](images/dwc2-ahb-reg-control.svg) | 按 AHB 主/从口框图展开：寄存器组 → 通道协议引擎 → 线上 SPLIT/IN/DATA 每个字段来自哪个寄存器 → HCINT 回到中断线 |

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

## 8. 用 usbzh 的包、帧、传输类型文章分析键盘通信

本节结合 usbzh 的
[459 包的组成](https://www.usbzh.com/article/detail-459.html)、
[685 包/事务/传输](https://www.usbzh.com/article/detail-685.html)、
[129 帧与微帧](https://www.usbzh.com/article/detail-129.html)、
[644 高速微帧](https://www.usbzh.com/article/detail-644.html)、
[109 中断传输](https://www.usbzh.com/article/detail-109.html)、
[118 同步传输](https://www.usbzh.com/article/detail-118.html)、
[40 批量传输](https://www.usbzh.com/article/detail-40.html)，
把键盘的通信逐层算一遍。

* 时长是按包长算出的理论值，忽略位填充（最坏会多出约 1/6）。
* 原文有几处错误，这里按 USB 2.0 规范修正：
  * 644 篇的微帧分项相加，列出的数字实际只有约 28 µs，不是原文写的 124.2 µs。
  * 129 篇有一处说 IN 没有数据时回 ACK，实际应回 NAK。
  * 118 篇说只有高速能做同步传输，实际全速也可以。

### 8.1 包的长度（459、685 篇）

键盘是低速设备（1.5 Mbps，每位约 667 ns），挂在高速 Hub 下，通信分在两段链路上：
低速段是 Hub 口 3 到键盘，高速段是 DWC2 到 Hub。

**低速段**：SYNC 8 位；EOP 是 2 位 SE0 加 1 位 J。

| 包 | 组成 | 位数 | 时长 |
| --- | --- | --- | --- |
| IN 令牌（地址 4，EP1） | SYNC 8 + PID `0x69` 8 + ADDR 7 + ENDP 4 + CRC5 5 + EOP 3 | 35 | ≈23 µs |
| DATA0 报告 `00 00 08 00 00 00 00 00`（按下 e） | SYNC 8 + PID `0xC3` 8 + 数据 64 + CRC16 16 + EOP 3 | 99 | ≈66 µs |
| ACK（TT 替主机回） | SYNC 8 + PID `0xD2` 8 + EOP 3 | 19 | ≈13 µs |
| NAK（没按键时键盘回） | PID `0x5A`，其余同 ACK | 19 | ≈13 µs |

加上每次换向约 2～7.5 位的间隙：有按键的一次轮询在低速线上约占 105～115 µs，没按键的一次（IN 加 NAK）约 40 µs。

**高速段**：每位约 2.08 ns，SYNC 32 位，EOP 8 位。

| 包 | 位数 | 时长 |
| --- | --- | --- |
| SPLIT 令牌（Hub 1，端口 3，ET=11 中断，SC=0/1） | 72 | ≈0.15 µs |
| 紧跟的 IN 令牌 | 72 | ≈0.15 µs |
| CSPLIT 带回的 8 字节 DATA | 128 | ≈0.27 µs |

每次 SSPLIT 或 CSPLIT 在高速总线上不到 1 µs。慢的低速传输由 TT 在自己的口上完成，不占高速总线，这就是 split 的意义。

### 8.2 事务的三个阶段（685、644 篇）

| 阶段 | 低速段（TT ↔ 键盘） | 高速段（DWC2 ↔ TT） | DWC2 寄存器 |
| --- | --- | --- | --- |
| 令牌 | TT 发 IN | SSPLIT + IN | 写 `HCSPLT=8000c083`、`HCCHAR=810e8808` |
| 数据 | 键盘回 DATA0/1 或 NAK | CSPLIT + IN，TT 交回数据、NAK 或 NYET | `HCTSIZ` 剩余数；`HCDMA` 写进 `kbd->report` |
| 握手 | TT 替主机回 ACK | CSPLIT 这一侧没有主机握手 | `HCINT`：XFERCOMPL、NAK 或 NYET |

规范规定，周期传输（中断、同步）的 SSPLIT 在线上没有握手包，只有控制和批量传输的 SSPLIT 会收到 ACK。
DWC2 仍在 `HCINT` 里置 ACK，表示 SSPLIT 已经发完。所以 ch0 日志里的 `hcint=22` 对应线上真实的 ACK，
而 ch6 的 ACK 只是控制器内部的完成标志。

### 8.3 帧和微帧（129、644 篇）

129 篇的规则：每 1 ms 一帧，高速再分 8 个 125 µs 的微帧；一个事务不能跨帧，一次传输可以跨帧。

```
高速总线 (每格一个 125 µs 微帧, Y0..Y7 = 1 ms)
 Y0: SOF(0.2µs) + SSPLIT·IN(~0.3µs)           ← dwc2_interrupt_rx_start 写 CHENA，记下 HFNUM
 Y1: SOF                                       (TT 在低速口上执行 IN：40~115 µs)
 Y2: SOF + CSPLIT·IN → NYET / NAK / DATA      ← irq_fast 等 HFNUM 前进 2 个微帧
 Y3: SOF + CSPLIT（若 Y2 得到 NYET）
 Y4: SOF + CSPLIT（第 3 次，最后机会）          ← csplit_retries < 3
 Y5..Y7: 空闲
低速口 (Hub 口3)：每 1 ms 一个 keep-alive EOP，其中一帧里有一次 ~40/110 µs 的 IN 事务
```

* 规范要求中断 IN 的 CSPLIT 发在 Y+2 到 Y+4。代码的做法与之对应：`dwc2_wait_frame_delta(last_issue_frame, 2)` 等 2 个微帧，收到 NYET 就在下一个微帧重试，最多 3 次。
* 129 篇描述的调度模型——每个微帧中断 CPU、由驱动给通道配置下一个传输——正是 DWC2 这种没有硬件调度器的控制器的做法。EHCI 和 xHCI 会自己遍历调度表。
* 键盘每 10 ms 被轮询一次。摊到每毫秒，高速总线只用不到 0.2 µs，低速口约 4～11 µs。

### 8.4 中断传输（109 篇）

| 109 篇的规则 | 在键盘上的体现 |
| --- | --- |
| 中断传输是主机定时轮询，不是设备主动发起 | ch6 每个 bInterval 提交一次 SSPLIT；没按键时回 NAK（`kbd6: ch6 NAK (no key change)`） |
| 端点描述符的三个关键参数：类型、最大包长、轮询间隔 | `07 05 81 03 08 00 0a`：EP1 IN、中断、MPS 8、bInterval 10 |
| 低速中断传输每包最多 8 字节 | boot 报告正好 8 字节，一个事务传完 |
| 包比 MPS 短表示传输结束 | 报告等于 MPS，也等于请求长度 8，靠“长度传满”结束，不需要零长度包 |
| 低速和全速的 bInterval 以 ms 为单位；Windows 取整为 ≤32 的 2 的幂 | 10 ms 在 Windows 上实际按 8 ms 轮询；xv6 的 `dwc2_interrupt_interval_jiffies` 按 jiffy 向上取整，空闲时每 10 ms 一轮 |
| 中断传输没有 PING 和 NYET | 指的是设备的应答。日志里的 NYET 来自 Hub 的 TT（分割事务还没完成），不是键盘发的 |

109 篇没讲高速端点：高速的 bInterval 是指数，单位是微帧。Hub 状态端点的 `interval=12` 是 2^(12−1) = 2048 个微帧，即 256 ms，对应 ch7 的轮询。

### 8.5 键盘为什么不用同步传输（118 篇）和批量传输（40 篇）

* 低速设备只能用控制传输和中断传输，不支持批量和同步。所以键盘只有 EP0 控制加 EP1 中断。
* 批量传输只用剩余带宽，高速时 MPS 固定 512，有 NYET 和 PING。本项目里用到它的是 MT7601 和 LAN78xx 网卡（`dwc2_usb_bulk`、`EPTYPE_BULK`），U 盘也是两个 512 字节的批量端点。
* 同步传输预留带宽，没有握手、不重传，全速每包最多 1023 字节、高速 1024 字节，用于摄像头和音频。本项目的 DWC2 驱动没有实现它。
* 键盘需要的是：周期有保证（按帧预留带宽）、数据可靠（ACK 加 DATA0/1 去重）、包很小（8 字节）。这正是中断传输的特点。

### 8.6 一次按键在各层的样子

| 层 | 内容 |
| --- | --- |
| 电气（459 篇） | 低速差分，NRZI 加位填充；包以 SYNC `00000001` 开头，以 SE0 SE0 J 结尾 |
| 包（459、685 篇） | IN 令牌 35 位 → DATA0 99 位 → ACK 19 位，约 110 µs，只在低速口上 |
| 分割事务（644、129 篇） | 高速 SSPLIT 在 Y0，CSPLIT 在 Y2～Y4，每次不到 1 µs；TT 在中间替主机跑低速事务 |
| 传输（109 篇） | 中断 IN，MPS 8，每 10 ms 轮询一次；没按键回 NAK，有按键回 8 字节报告，DATA0/1 交替 |
| 软件与寄存器 | `HCSPLT`/`HCCHAR`/`HCTSIZ` 布置 → `HCINT` → `irq_fast` 按 `HFNUM` 对准窗口 → `rx_complete` → `rx_work` |

## 9. 按 usbzh “USB通讯原理”侧栏逐篇对照键盘

本节按 [detail-459](https://www.usbzh.com/article/detail-459.html) 页左侧栏的 57 篇文章顺序，
外加栏中提到的 [detail-666](https://www.usbzh.com/article/detail-666.html)，把每组规则落到 usbkbd 上。

* 710、715、447 三篇是 VIP 文章，正文不可见；各篇抓包截图都是图片，只引用了文字部分。
* CRC 是按规范算法算出来的，算法已校验：与 1620 篇的示例一致，CRC16 对 `"123456789"` 得 0xB4C8，与标准值一致。

### 9.1 包的格式（843、689、460、1620、446/450/449/451/454/702）

线上每个字节都是低位先发。键盘的包逐字节如下：

| 包 | 线上内容 |
| --- | --- |
| IN 令牌（地址 4，EP1） | PID `69`，ADDR `0010000`，ENDP `1000`，CRC5 `11001`（位串，按发送顺序） |
| 按下 e 的报告（DATA0） | `C3` `00 00 08 00 00 00 00 00` CRC16 `BE BC` |
| 松开后的全零报告（DATA1） | `4B` `00×8` CRC16 `BF F4` |
| ACK / NAK | `D2` / `5A` |
| SPLIT（高速段） | PID `78`，HubAddr 1，SC 0/1，Port 3，S=1（低速），E=0，ET=11（中断），CRC5 |

按规范更正：

* 843、451 篇说低速设备每 1 ms 收到 SOF。实际低速口上只有 Hub 发的 keep-alive（一个 EOP），键盘看不到 SOF，但靠它判断总线没有挂起。
* 702 篇写 SPLIT 的 PID 是 `0x1E`（那是 STALL），应为 `0x78`，与该页自己的 PID 表矛盾。
* 446 篇有一处说 ADDR 占 8 位，应为 7 位。
* 450 篇把端点地址 `0x81` 当成令牌的 ENDP 字段；令牌里只放端点号 1，方向由 PID 表示。

### 9.2 握手包（452/453/1334/698/699/700）

| 握手 | 键盘场景 | DWC2 上的表现 |
| --- | --- | --- |
| NAK `5A` | 没有按键变化（SET_IDLE 设成 0，只在报告变化时给数据） | `HCINT.NAK`，日志 `kbd6: ch6 NAK` |
| ACK `D2` | 低速段由 TT 替主机发给键盘 | 周期 SSPLIT 时 DWC2 也报 ACK，只表示 SSPLIT 已发出 |
| NYET `96` | 不是键盘发的，是 TT：低速事务还没做完 | `HCINT.NYET`，下一个微帧重发 CSPLIT，最多 3 次 |
| STALL `1E` | 协议性 STALL，例如问低速设备要 device_qualifier 描述符 | `HCINT.STALL` |
| ERR | TT 报告低速侧出错（比如键盘没响应） | 记为传输错误位（未在手册里核对） |

* 699 篇有一个和我们一样的抓包：低速设备挂在高速 Hub 后，反复 CSPLIT → NYET。但它把顺序写成“SPLIT(C) → SETUP → NYET”是错的：SETUP 只在 SSPLIT 阶段发出，CSPLIT 只查询结果。
* 700 篇没提到 `1100` 同时是 PRE。PRE 只在全速 Hub 后挂低速设备时用；我们的键盘接在高速 Hub 的 TT 上，用不到。

### 9.3 数据翻转（455、704/705/706/707、709、1081）

| 规则 | 在键盘和 xv6 上 |
| --- | --- |
| SET_CONFIGURATION 或 CLEAR_FEATURE(HALT) 后端点从 DATA0 开始（709 篇漏了前者） | 第一个报告是 DATA0，日志 `HCTSIZ=80008`，PID 字段 0 |
| 事务被 ACK 后才翻转，NAK 不翻转（706 篇） | 一串 NAK 期间 `HCTSIZ` 的 PID 不变；拿到数据后变成 `40080008`（DATA1） |
| 设备收到 ACK 后翻转，把端点置 NAK 并中断固件准备下一包（1081 篇，STM32 类外设） | 键盘固件在下次按键时才重新装填报告，之前 EP1 一直回 NAK |
| ACK 丢失时设备用同一 PID 重发，主机认出重复包，回 ACK 但丢弃数据（707 篇） | 翻转对不上时 DWC2 报 DTERR：`dwc2.c` 的 `channel_xfer` 返回 -3，调用方只翻转该 IN 端点的 toggle 并重试一次 |

* 455 篇的 PID 值有误：DATA1 写成 `0xD2`（ACK），应为 `0x4B`；DATA2 写成 `0xE1`（OUT），应为 `0x87`。
* 707 篇前后矛盾：同一个 IN 例子前文说设备重发 DATA1，后文说主机收到 DATA0。

### 9.4 事务（691、693/694/696/697、703、840）

* 一个事务必须在同一帧内完成，不能跨 SOF（840 篇）。键盘这里分两段：低速段由 TT 保证约 110 µs 的 IN 事务在一个全速帧内跑完；高速段由驱动保证 CSPLIT 落在同一帧的 Y+2～Y+4 微帧内，这就是 `csplit_retries < 3` 的来源。
* 693 篇把 SETUP 的 PID 写成 `0xB4`（PING），446 篇给的 `0x2D` 才对。
* PING 只用于高速 OUT（697 篇）。键盘没有 OUT 端点，不涉及。

### 9.5 控制传输和枚举（708、448、680、681–684、1414–1418、1789、624）

低速设备 EP0 最大包长只能是 8（1415 篇），所以每个请求拆成多个事务：

| 请求 | 事务序列 |
| --- | --- |
| GET_DESCRIPTOR 设备，18 字节 | SETUP（DATA0）→ IN 8（DATA1）→ IN 8（DATA0）→ IN 2（DATA1）→ OUT 零长度（DATA1，状态）；2 字节短包结束数据阶段 |
| GET_DESCRIPTOR 配置，59 字节 | SETUP → 8 个 IN（7×8 + 3）→ OUT 零长度；59 不是 8 的倍数，按 1789 篇不需要额外的零长度包 |
| SET_ADDRESS(4) | SETUP → IN 零长度（DATA1）；状态阶段完成后设备才切到新地址（1414 篇） |
| SET_CONFIGURATION(1) | SETUP → IN 零长度；同时把 EP1 翻转复位到 DATA0 |
| SET_PROTOCOL / SET_IDLE（`21 0b` / `21 0a`） | 无数据类请求，形式同 1417 篇：SETUP → IN 零长度 |

文章错误：

* 624 篇：控制写的数据阶段说用 DATA0，应为 DATA1；说主机会回 NAK/STALL，实际只有设备发；GetStatus 状态阶段写成 IN，应为 OUT；把批量零长度 IN 说成“数据没准备好”，那种情况设备应回 NAK。
* 1418 篇只写了 IN 状态阶段，没说明数据阶段为 IN 时状态阶段要用 OUT。
* 448 篇把零长度包的方向写反了，应由设备发给主机。

### 9.6 detail-666：Linux 下键盘“一直回 NAK”

这篇描述的现象正是我们日志里的正常状态：没按键时中断 IN 端点一直回 NAK，不是故障。
文章把 NAK 当作故障、把一个零长度包称为“结束包”（规范没有这个概念），输出端点前说 0x04、后说 0x02，结论缺少依据。

我们的键盘两个端点 0x81、0x82 都是 IN，没有中断 OUT 端点。要点亮 Caps Lock 等指示灯只能走控制传输
SET_REPORT（`21 09 00 02 …`，带 1 字节数据），对应 1418 篇的“有数据控制传输”。

### 9.7 汇总

| 层 | 内容 |
| --- | --- |
| 包 | IN `69` [ADDR 4, EP 1, CRC5] → `C3 00 00 08 00 00 00 00 00 BE BC` → `D2`，低速线上约 110 µs |
| 握手 | 空闲时键盘回 NAK；TT 未完成回 NYET；TT 侧出错回 ERR |
| 数据翻转 | SET_CONFIGURATION 后从 DATA0 开始，每次 ACK 后翻转；DTERR 时 xv6 翻转一次 toggle 再试 |
| 事务 | SSPLIT 在 Y0，CSPLIT 在 Y2～Y4，不跨帧 |
| 控制传输 | EP0 每包 8 字节；18 字节拆成 3 个 IN，59 字节拆成 8 个 IN，按短包或传满长度结束 |

## 10. 以 AHB 从口 / 主口为骨架重看一次轮询

![usbkbd 一次轮询走过的总线和连线](images/usbkbd-ahb-path.svg)

DWC2 在 BCM2837 上有两个 AHB 口，另外还有一根中断线。CPU 和 DWC2 之间的所有交互都走这三条路：

| 路径 | 谁发起 | 地址 | 走什么 |
| --- | --- | --- | --- |
| ① AHB 从口 | A53 的 `rd()`/`wr()` | VA `DWC2_BASE` → PA 0x3F98_0000 → VC 总线 0x7E98_0000 | 通道寄存器、`GINTSTS`、`HFNUM`… |
| ② AHB 主口 | DWC2 自己（DMA） | `HCDMA = 0xC000_0000 \| PA`（`DWC2_DMA_BUS`） | SETUP 8 字节、各数据包、8 字节报告 |
| ③ 中断线 | DWC2 | 不经过互连 | 只表示“有事了”，CPU 再经 ① 读状态 |

### 10.1 寄存器和内存在同一张地址表里，但不是同一种内存

DWC2 的寄存器和 DDR 在同一张 ARM 物理地址表里，也在内核的同一个线性映射里（`P2V` = 加 `KERNBASE`），
CPU 用同样的 `ldr`/`str` 访问它们。区别在于：

* **去向不同**：0x003D_E080（`report[8]`）由互连送到内存控制器；0x3F98_05C0（`HCCHAR6`）经地址桥和 AXI→AHB 桥送到 DWC2 从口。寄存器是 DWC2 里的触发器，不占 DDR。
* **页表属性不同**：外设窗口是 Device-nGnRnE，不进缓存、不合并、不重排，所以循环读 `HCINT0` 能看到最新值，连续写 `HCSPLT6`/`HCDMA6`/`HCTSIZ6`/`HCCHAR6` 会按顺序到达（`HCCHAR.CHENA` 一置位就开始传输）。DDR 是 Normal 写回缓存。
* **DMA 看到的是另一张表**：DWC2 用 VC 总线地址，所以 `HCDMA6` 写 0xC03D_E080，而不是 0x003D_E080 或内核虚拟地址。CPU 和 DWC2 共享的是带缓存的 Normal 内存，交接靠 `dc cvac`（DMA 读之前）和 `dc ivac`（DMA 写之后）。

### 10.2 USB 包走哪里

USB 包不经过任何 AHB 口，它们在一条点对点的串行链路上流动：

1. **DWC2 内部**：协议引擎按通道寄存器组包（PID、地址、SPLIT 字段、CRC、DATA0/1），数据经片上 FIFO 和 ② 主口交换。只有握手（NAK/NYET/ACK）时 FIFO 和主口都不动，只改 `HCINT`。
2. **UTMI+**：控制器和 PHY 之间的片内并行接口（数据字节 + `TxValid`/`RxValid`/`LineState`），一个时钟交一个字节，不可寻址。位宽 8 或 16 位未在实板上读 `GHWCFG2` 核实。
3. **PHY**：并串转换、SYNC/EOP、位填充、NRZI、高速 400 mV 差分。
4. **D+/D−**：PCB 差分对到 LAN7515（高速 480 Mb/s），TT 再在口 3 上以 1.5 Mb/s 和键盘通信。

USB 逻辑上是一条共享、由主机集中调度的外部总线，物理上由点对点线段组成。它没有地址线，地址放在包里
（令牌的 ADDR/ENDP、SPLIT 的 HubAddr/Port），下行包被转发后由各设备自己过滤。

### 10.3 CPU 只看得到主机控制器

虚线以上是 CPU 地址空间能看到的：DWC2 寄存器和 DDR；虚线以下的 UTMI+、PHY、Hub 和键盘都没有 CPU 地址。
这和 PCIe 不同：PCIe 设备的 BAR 映射进 CPU 地址空间，桥是透明的；USB 主机控制器是不透明的桥，
CPU 只能把请求写成寄存器值和 DDR 缓冲区，由控制器去跑事务，设备也只能靠枚举发现。

软件分层上：`usbkbd.c` 只看到 URB 和 EP1，不知道 Hub 和 DWC2；USB 核心和 `dwc2.c` 必须知道拓扑，
因为 `HCSPLT=8000c083` 里的 Hub 地址 1、端口 3 要由软件告诉控制器。

### 10.4 一次按键的 11 步

图下方的表把一次按下 'l' 的轮询拆成 11 步，每步标出走的是 ①～⑥ 哪条路。要点：

* 每次轮询至少 2 次中断（SSPLIT 后、CSPLIT 后），约 20 次 ① 从口访问。
* ② 主口只在键盘有报告时搬 8 字节；没按键时 TT 交回 NAK（`HCINT6=0x12`），主口一个字节都不传。
* 报告 `00 00 0f 00 00 00 00 00` 的 CRC16 是 `BF 0B`；中断 SSPLIT 的 CRC5 是 `11000`，CSPLIT 是 `00011`（S=1 低速，ET=11 中断）。

## 11. 寄存器怎样控制 USB 设备

![寄存器怎样控制 USB 设备](images/dwc2-ahb-reg-control.svg)

上半部沿用“DWC2 的两个 AHB 口”框图：A53 经地址桥、互连、AXI→AHB 桥进 DWC2 的 **从口**（①），DWC2 的 **主口** 经 AHB→AXI 桥、互连进 DDR（②），中断线（③）是不走 AHB 的边带信号，经 ARMCTRL 到 core0。

下半部回答“寄存器怎么变成对设备的控制”：

* **CPU 不发包。** 它只把一次事务“描述”进通道寄存器：`HCCHAR` 说是谁（地址、端点、方向、类型、速度、mps），`HCSPLT` 说经哪个 TT，`HCTSIZ` 说多少字节、几个包、什么 PID，`HCDMA` 说数据在哪。最后写 `HCCHAR.CHENA` 就是“开始”。
* **协议引擎把字段拼成包。** SSPLIT 令牌的 Hub/Port/SC/S/ET 来自 `HCSPLT` 和 `HCCHAR`；IN 令牌的 ADDR/ENDP 来自 `HCCHAR`；CRC5/CRC16 由引擎计算；DATA 经 FIFO 和主口写到 `HCDMA` 指的地址。
* **结果写回寄存器。** ACK/NAK/NYET/STALL 变成 `HCINT` 的位，再经 `HAINT` → `GINTSTS` → IRQ 9 通知 CPU。中断端点 NAK 后硬件不自动重试，由软件决定何时再布防。
* **端口级的控制** 是另一组位：`HPRT0.PWR` 开 VBUS，`HPRT0.RST` 让 PHY 在线上打 SE0 复位，`HPRT0.ENA` 之后才发 SOF。Hub 下游口不归 `HPRT0` 管，而是通过控制传输（ch0）发 `SET_FEATURE(PORT_RESET)`，同一套通道寄存器只是 `EPTYPE=控制`、`PID=SETUP`。
* **通道队列**（图最下方）：8 个硬件通道按用途固定分配，ch0 控制（调用者同步轮询 `HCINT0`）、ch1/2 usb-net、ch3–5 MT7601U、ch6 HID 中断 IN、ch7 Hub 状态。DWC2 这里没有周期调度表，ch6 由请求表 `interrupt_rx[4]` 轮转给键盘/鼠标；结果从 IRQ 9 经 `system_wq` 交给 `usbkbd_wq` → `consoleintr`，NAK 则由 `dwc2_periodic_wq` 10 ms 后再布防，ch7 走 `dwc2_hub_wq`。

## 重新生成

```bash
python3 tools/rpi3_usbkbd_regtimeline_svg.py      # usbkbd-register-timeline.svg
python3 tools/rpi3_usbkbd_loganalysis_svg.py      # usbkbd-log-analysis.svg
python3 tools/rpi3_usb_chirp_svg.py                # usb-chirp-timing.svg
python3 tools/rpi3_usbkbd_ahb_path_svg.py          # usbkbd-ahb-path.svg
python3 tools/rpi3_dwc2_reg_control_svg.py         # dwc2-ahb-reg-control.svg
for f in usb-lan7515-board dwc2-register-control usbkbd-register-timeline usbkbd-log-analysis usb-chirp-timing usbkbd-ahb-path dwc2-ahb-reg-control; do
  rsvg-convert doc/readme/rpi3/images/$f.svg -o doc/readme/rpi3/images/$f.png; done
```

`usb-lan7515-board.svg` 和 `dwc2-register-control.svg` 是手写的 SVG，直接编辑即可。
