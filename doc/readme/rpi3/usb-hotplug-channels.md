# DWC2 热插拔与键盘中断传输：逐个通道看寄存器、内存队列和内核线程（Raspberry Pi 3B+ / rpi3-lock）

[usb-keyboard.md](usb-keyboard.md) 的两节“热插拔”讲了 URB、工作队列和日志。本文换一个角度，从 DWC2 的 8 个主机通道出发，回答下面四个问题：

1. 每个通道的寄存器在插拔的每一步里是什么值；
2. 每个通道在内存里对应哪个软件队列或记录，又由哪个内核线程来处理；
3. 一次插入和一次拔出，是怎样一步步经过这些通道的；
4. 插入之后，键盘按一次键的数据怎样经 ch6、URB 回调送到控制台和 evdev，以及键盘和鼠标怎样轮流使用 ch6（第 5 节）；从上电到按键再松开的 0–9 步，各由谁从哪个队列取了哪一项、碰了哪些寄存器、线上走了哪些包（5.4 节）。

寄存器值优先取自 3B+ 实板日志：
* 插入：[logs/pi3bplus-hotplug-logitech.log](logs/pi3bplus-hotplug-logitech.log)，下文写作 `P<行号>`；
* 拔出：[logs/pi3bplus-hotplug-logitech-unplug.log](logs/pi3bplus-hotplug-logitech-unplug.log)，下文写作 `U<行号>`；
* 按键：[logs/qemu-usbkbd-trace2.log](logs/qemu-usbkbd-trace2.log)（trace2）和 [logs/qemu-usbkbd-trace3-idle.log](logs/qemu-usbkbd-trace3-idle.log)（trace3-idle）。真机按键时的 split 值（0x22、0x23）用 P20–P22 里 ch0 同样的握手来对照。

日志里没有打印的值，按 `kernel/drivers/usb/host/dwc2.c` 的寄存器写法计算，在图和表里用 `*` 标出。场景是：罗技 Unifying 接收器（46d:c534，全速，接口 0 是键盘、接口 1 是鼠标）插到板载 LAN7515 Hub 的口 3。

![DWC2 热插拔通道图](images/dwc2-hotplug-channels.svg)

图从左往右看，是 CPU 和硬件交接的三层：

* **DWC2**：上面一条是全局寄存器，下面 8 行是 8 个通道的寄存器。
* **内存 DDR**：和通道逐行对齐，画每个通道在内存里对应的软件队列或记录。
* **内存：工作队列**（右数第二列）：工作队列本身也是内存里的数据结构。`struct workqueue{lock, head, tail}` 下挂着一串 `work_struct`，定时链表 `delayed_head` 也在这里。每个工单都写明两件事：它因为哪个寄存器的状态被排进来（例如 `HCINT6` 触发 IRQ 后才排进 `interrupt_rx[0].work`），以及执行时要读写哪些寄存器（例如 `retry_work` 会写 `HCSPLT6` / `HCTSIZ6` / `HCCHAR6`）。从通道的内存行出来的彩色箭头，指向服务这一行的队列。
* **内核线程**（最右列）：每个队列右边对齐画着同名的 kworker（`kworker` 函数在 `workqueue.c:17`）。它从 `head` 取下一项，置 `running = 1`，再调用 `func`；队列空了就 `sleep(wq)`。时钟 tick 是中断，不是线程，它负责摘下 `delayed_head` 里到期的项，再 `queue_work` 到目标队列。下方的 a–h 是键盘按一次键时，哪个线程从哪个队列取了哪一项、碰了哪些寄存器，详见第 5 节。

上方是三类上下文的说明，左边是中断上下文，下方是 Hub 和设备。①–⑨ 是一次插入的顺序。

## 1. 八个通道一览

DWC2 的通道是片内硬件，数量由 `GHWCFG2` 固定为 8 个。每个通道有一组寄存器，地址是 `0x500 + 0x20·n`。本内核**给每个通道分配了固定用途**。Linux 的 dwc2 不这样做，它从 `free_hc_list` 里按需借用通道。

| 通道 | 用途 | 谁启动、怎么等完成 | 内存里对应的队列或记录 | 插拔时 |
| --- | --- | --- | --- | --- |
| ch0 | 所有设备的 EP0 控制传输 | `control()` → `channel_xfer(0, …)`（`dwc2.c:582`、`:378`）。调用者原地读 `HCINT0`，NAK 时 `udelay(100)` 后重发（`:491`）；`HCINTMSK0 = 0`，**不产生中断** | **没有队列**：`setup_buf`、`ctrl_buf`、`ctrl_bounce` 是静态缓冲，调用者自己排队 | 枚举、Hub 口请求全靠它，在 hub kworker 里同步执行 |
| ch1 | CDC 网卡发包（bulk OUT） | `dwc2_cdc_xmit` 持 `usb_lock` 忙等（`:1899`） | 没有队列：`tx_buf[2048]` 单缓冲 | 本次没用到；`usbnet_detach()` |
| ch2 | CDC 网卡收包（bulk IN） | `arm_rx()` 布防（`:1919`）；IRQ 只置 pending 位，由 usbnet 轮询来取（`:1941`） | `rx_buf` + `rx_deliver_buf`，`rx_armed` 标志，只有一个在途请求 | 本次没用到 |
| ch3 | 通用 bulk IN（mt7601u 的 MCU 响应） | `dwc2_usb_bulk(in=1)` 同步忙等（`:895-898`） | 没有队列：调用者给的缓冲 | 本次没用到 |
| ch4 | 异步 bulk IN 收包（mt7601u） | `dwc2_async_rx_start`（`:1592`）；IRQ → `mt7601u_rx_irq` → NAPI（`mt7601u_wq`） | `async_rx[4]`：FREE → QUEUED → ACTIVE → DONE，`async_rx_active` 指向占用通道的那个槽 | 本次没用到；`dwc2_init` 清空 |
| ch5 | 通用 bulk OUT（发包、MCU 命令） | `dwc2_usb_bulk(in=0)` 同步忙等 | 没有队列：调用者给的缓冲 | 本次没用到 |
| ch6 | HID 中断 IN（键盘、鼠标） | `dwc2_interrupt_rx_start`（`:932`）；split 的 ACK/NYET 在中断快速路径里处理（`:1055`），其余结果交给 `system_wq` | `interrupt_rx[4]`：每项含 `urb`、`pending`、`inflight`、`work`、`retry_work`；`interrupt_rx_rotate` 游标轮转（`:1011`） | 插入后键盘、鼠标两个接口轮流使用；拔出后为空 |
| ch7 | Hub 状态变化端点（插拔检测） | `dwc2_hub_interrupt_start`（`:1147`）；IRQ → `dwc2_hub_wq` | `hub_interrupt_rx{urb, work, active}`（`:244`），`dwc2_hub_urb`，`dwc2_hub_status[]`；全局工单 `dwc2_hub_event_work`、`dwc2_hub_retry_work` | 插拔从这里开始，结束时它被重新布防 |

**怎么区分"有队列"和"没队列"**：通道从来不读内存里的这些结构。CPU 从中挑出一项，把参数写进通道寄存器，再写 `HCCHAR.CHENA`。通道停下后置 `HCINT.CHHLTD`，经 `HAINT` 和 `GINTSTS.HCHINT` 触发 IRQ 9，CPU 再读结果、改写这一项。只有异步通道（ch4、ch6、ch7，以及 ch2）在内存里有记录，记录的是"谁在等这个通道"。同步通道（ch0、ch1、ch3、ch5）的调用者就站在通道前面原地等，所以不需要队列。这也是锁审查 P0-3 的来源：`control()` 没有串行化，两个线程同时调用时会抢同一个 ch0。

## 2. 寄存器

### 2.1 全局寄存器

| 寄存器 | 偏移 | 值 | 含义 | 谁写 |
| --- | --- | --- | --- | --- |
| `GAHBCFG` | 0x008 | `0x00000021` | `DMA_EN`（bit 5）、`GLBL_INTR_EN`（bit 0） | `dwc2_init`（`:2268`） |
| `GUSBCFG` | 0x00c | `FORCEHOST`（bit 29） | 强制主机模式 | `dwc2_init`，软复位之后才写 |
| `GRSTCTL` | 0x010 | `CSFTRST`（bit 0）、`AHBIDLE`（bit 31） | 核心软复位，等 AHB 空闲 | `dwc2_init` |
| `GINTSTS` / `GINTMSK` | 0x014 / 0x018 | `GINTMSK = 0x02000000` | **只打开 `HCHINT`（bit 25）**：没有 SOF 中断，也没有端口中断，根口状态靠读 `HPRT0` | `:2265` |
| `HCFG` | 0x400 | 0 | | `dwc2_init` |
| `HFNUM` | 0x408 | 帧号 + 微帧号 | split 计时用 | 只读 |
| `HAINT` / `HAINTMSK` | 0x414 / 0x418 | bit n = 通道 n | `dwc2_irq` 把已完成的位从 `HAINTMSK` 里清掉，下次布防时再置上 | `dwc2_irq`（`:2056`）、各个 `*_start` |
| `HPRT0` | 0x440 | `0x0000100f`（P4） | `CONNSTS`、`CONNDET`、`ENA`、`ENCHNG`、`PWR`；速度位 [18:17] = 00 表示高速 | `dwc2_init`：PWR → 等 CONNSTS → RST 50 ms → 放开 → ENA |

### 2.2 每个通道的 6 个寄存器

| 寄存器 | 偏移 | 字段（本内核用到的） |
| --- | --- | --- |
| `HCCHARn` | 0x500 + 0x20·n | `CHENA`[31]、`CHDIS`[30]、`ODDFRM`[29]、`DEVADDR`[28:22]、`EPTYPE`[19:18]（0 控制，2 批量，3 中断）、`LSPDDEV`[17]、`EPDIR`[15]（1 = IN）、`EPNUM`[14:11]、`MPS`[10:0] |
| `HCSPLTn` | 0x504 | `SPLTENA`[31]、`COMPSPLT`[16]、`XACTPOS`[15:14]（3 = ALL）、`HUBADDR`[13:7]、`PRTADDR`[6:0] |
| `HCINTn` | 0x508 | `XFERCOMPL`[0]、`CHHLTD`[1]、`AHBERR`[2]、`STALL`[3]、`NAK`[4]、`ACK`[5]、`NYET`[6]、`XACTERR`[7]、`BBLERR`[8]、`FRMOVRUN`[9]、`DTERR`[10]；写 1 清零 |
| `HCINTMSKn` | 0x50c | 与 `HCINT` 位相同 |
| `HCTSIZn` | 0x510 | `PID`[30:29]（0 DATA0，2 DATA1，3 SETUP）、`PKTCNT`[28:19]、`XFERSIZE`[18:0] |
| `HCDMAn` | 0x514 | DMA 地址，使用总线别名 `0xC000_0000 \| 物理地址`（`DWC2_DMA_BUS`） |

插拔中出现的值逐个解码如下：

| 通道 | 寄存器 | 值 | 解码 | 来源 |
| --- | --- | --- | --- | --- |
| ch0 | `HCCHAR0` | `0x00000040` | addr 0、EP0、OUT、控制、mps 64（读设备描述符前 8 字节，SETUP 阶段） | P20 |
| ch0 | `HCCHAR0` | `0x01008008` | addr 4、EP0、IN、控制、mps 8 | P36 |
| ch0 | `HCSPLT0` | `0x8000c083` | SPLTENA，XACTPOS = ALL，Hub 1，口 3 | P20 |
| ch0 | `HCTSIZ0` | `0x60080008` | SETUP，1 包，8 字节 | P20 |
| ch0 | `HCINT0` | `0x22` / `0x23` / `0x21` | ACK + CHHLTD（SSPLIT 被 TT 接受）/ 再加 XFERCOMPL（CSPLIT 拿回数据）/ XFERCOMPL + CHHLTD | P20–P22 |
| ch0 | `HCINT0` | `0xa` | CHHLTD + STALL：usbmouse 的 `SET_IDLE` 被设备拒绝，无害 | P102 |
| ch6 | `HCCHAR6` | `0x810c8808` | CHENA，addr 4，EP1，IN，中断，mps 8（全速，所以没有 LSPDDEV） | P91 |
| ch6 | `HCSPLT6` / `HCTSIZ6` | `0x8000c083` / `0x00080008` | 经 Hub 1 口 3 做 SSPLIT / DATA0，1 包，8 字节 | P91 |
| ch6 | `HCINTMSK6` | `0x7ff` | 比 ch7 多打开 ACK、NYET：split 状态机要靠它们 | P91 |
| ch7 | `HCCHAR7` | `0x804c8801`* | CHENA，addr 1，EP1，IN，中断，mps 1；偶数帧再加 `ODDFRM`（`0xa04c8801`） | `:1167-1172` |
| ch7 | `HCTSIZ7` | `0x00080001`*；读回 `0x80080001` | 1 包 1 字节（4 个口 + Hub 自己，共 5 位）；读回值的 bit 31（DoPng）是控制器置的，代码没有写它 | `:1162`、U23 |
| ch7 | `HCINTMSK7` | `0x79f` | XFERCOMPL、CHHLTD、NAK，加上全部错误位 | `:1157` |
| ch7 | `HCINT7` | `0x12` / `0x03` | NAK + CHHLTD（Hub 没变化）/ XFERCOMPL + CHHLTD（位图到了；数值取自 QEMU 日志） | U23、QEMU |

### 2.3 一次布防的写入顺序

ch6 和 ch7 的布防函数都按下面的顺序写寄存器（`:950-970`、`:1155-1172`）。`HCCHAR.CHENA` 必须最后写，写完通道就交给了硬件。

```
halt_channel(n)              HCCHAR |= CHDIS，等 CHENA 清零
HCINT     = 0x3fff           清旧状态
HCINTMSK  = 0x79f / 0x7ff    要哪些中断
dwc2_irq_pending &= ~bit n
HCSPLT    = split 参数或 0
HCDMA     = 总线地址(urb->transfer_buffer)
HCTSIZ    = PID | PKTCNT | XFERSIZE
HAINTMSK |= bit n            打开这个通道的中断
HCCHAR    = 地址/端点/类型/方向/mps | CHENA
```

中断返回的路径是：`HCINT.CHHLTD` → `HAINT` bit n → `GINTSTS.HCHINT` → IRQ 9 → `dwc2_irq`。`dwc2_irq` 先 `HAINTMSK &= ~bit n`、`dwc2_irq_pending |= bit n`（`:2056-2057`），再排工单。所以**每次事务只会产生一个工单**，直到下一次布防时才重新打开这一位。锁审查 P0-1 指出，这一次读改写没有持锁。

## 3. 插入：逐步、逐通道

下表对应动画的步骤 0–10。"上下文"一列说明这一步由谁执行。

| 步 | 上下文 | 寄存器 | 内存里的队列或记录 | 依据 |
| --- | --- | --- | --- | --- |
| 0 空闲 | IRQ、hub kworker、cpu0 tick | 只有 ch7 布防。Hub 每次回 NAK（`HCINT7 = 0x12`）。`HAINTMSK = 0x80` | `hub_interrupt_rx.active = 1`；`interrupt_rx[]` 全空 | U22–U23 |
| 1 插入 | 硬件 | 下一次轮询时 Hub 回 1 字节 `0x08`（口 3）；`HCINT7 = XFERCOMPL \| CHHLTD`；`HAINT = 0x80` | 通道把位图 DMA 进 `dwc2_hub_status[0]` | P1、QEMU |
| 2 IRQ 9 | cpu0 硬中断 | `HAINTMSK &= ~0x80` → `0x00` | `dwc2_irq_pending \|= 0x80`；`hub_interrupt_rx.work` 挂进 `dwc2_hub_wq`，`wakeup(wq)` | `:2056-2068` |
| 3 取结果 | hub kworker：`dwc2_hub_urb_work` | 读 `HCINT7`、`HCTSIZ7`，得到 1 字节 | `active = 0`，翻转 DATA0/1，取消看门狗；`usb_hcd_giveback_urb` → `dwc2_hub_urb_complete` 发现 `changes = 0x08` → 排 `dwc2_hub_event_work` | `:1238-1297`、`:1730-1753` |
| 4 问口 3 | hub kworker：`dwc2_hub_event_worker` | ch0 对 Hub（addr 1，高速，不用 split）做 `GET_STATUS(口 3)`：`HCCHAR0 = 0x00408040`*，原地等 `HCINT0` | `ctrl_buf ← 01 01 01 00`（连接 + C_CONNECTION）；`CLEAR_FEATURE(C_PORT_CONNECTION)`；连接位图 0x2 → 0xa | P1；`:1812-1858` |
| 5 拆旧拓扑 | hub kworker | `HAINTMSK = 0`；8 个通道 `halt_channel`、`HCINTMSK = 0`、`HCINT = 0x3fff` | `dwc2_hub_monitoring = 0`，`cancel_delayed_work_sync(retry)`；持 `usb_lock` 清空 `interrupt_rx[]` 和 `hub_interrupt_rx`；注销 HID 子设备，`usbnet_detach()` | `:1860-1897` |
| 6 `dwc2_init` | hub kworker（同步） | mailbox 上电 → `GRSTCTL.CSFTRST` → `GUSBCFG.FORCEHOST` → `GINTMSK = 0x02000000` → `GAHBCFG = 0x21` → `HPRT0` 复位，读回 `0x100f` | Hub 端口数、位图清零 | P2–P4；`:2177-2290` |
| 7 枚举 Hub | hub kworker | ch0 不用 split：Hub 设为 addr 1；口 1 的嵌套 Hub（addr 2）和 LAN7800（addr 8）照旧重建；口 3 `PORT_RESET` 后状态为 `0x0103`（使能、全速） | `usb_route[0] = {hub 1, 口 3, 全速}` | P5–P19 |
| 8 split 枚举 | hub kworker | ch0：`HCSPLT0 = 0x8000c083`，`HCCHAR0 = 0x40` → `0x01008008`；`HCINT0 = 0x22`（SSPLIT ACK）→ `0x23` / `0x21`（CSPLIT 完成） | `ctrl_buf ←` 46d:c534 的描述符；`usb_route[4] = usb_route[0]` | P20–P88 |
| 9 probe | hub kworker → system_wq | `usbkbd_probe` 提交 URB → ch6 布防：`HCCHAR6 = 0x810c8808`，`HCSPLT6 = 0x8000c083`，`HCTSIZ6 = 0x00080008`，`HCINTMSK6 = 0x7ff`，`HAINTMSK = 0x40` | `interrupt_rx[0]` = 键盘 URB（inflight）；鼠标接口 `request_module(usbmouse.ko)` 后占 `interrupt_rx[1]`（pending），两者轮流使用 ch6 | P89–P104 |
| 10 重新布防 ch7 | hub kworker → 定时链表 → hub kworker | `dwc2_start_hub_monitor` 重填 URB，`mod_delayed_work(retry, 26 tick)`；到期后 `retry_work` → `usb_submit_urb` → `dwc2_submit_hub_urb` → ch7 布防，`HAINTMSK = 0xc0`；第一次中断 `hcint=12`（NAK） | `hub_interrupt_rx.active = 1`，`dwc2_hub_monitoring = 1` | P95、P105–P106 |

几个容易忽略的点：

* **检测是事件驱动的，处理却是整棵树重建。** 空闲时不会发 `GET_STATUS`，只有 ch7 收到非零位图才会进入步骤 4。但从步骤 5 开始会拆掉所有设备，连口 1 后面的 LAN7800 也重新枚举，网络会断。Linux 的 `hub_event` 只对变化的那个口调用 `hub_port_connect()`。
* **步骤 4–10 全部在同一个 hub kworker 里同步执行。** ch0 的每一次控制传输都是原地忙等，`usbkbd_probe` 也在这个线程里运行。这段时间里 `dwc2_hub_wq` 不处理任何新事件，好在步骤 5 已经把 ch7 停掉，不会有新事件进来。
* **空闲时的每一次 NAK 都要走一圈软件。** ch7 的 NAK 也会触发 IRQ 9，经 `hub_urb_work` 看到 NAK 后清掉 `HAINTMSK` bit 7，再用 `retry_work` 定时 26 tick（Hub 的 bInterval 12 = 2048 微帧 ≈ 256 ms，按 10 ms tick 向上取整）后重新布防。Linux 的 EHCI/xHCI 由主控按帧自己轮询，NAK 不会打扰 CPU。
* **ch7 只监视第一级 Hub。** 嵌套 Hub（addr 2）只在枚举时扫描一次，它下面的口插拔不会被发现。

## 4. 拔出

拔出走的是同一条路径，日志 U1–U23：

1. ch7 再次收到 `0x08`，hub kworker 判断 `connected=a->2; reprobe`（U1）；
2. 步骤 5 注销键盘：`usbkbd_remove` → `usb_kill_urb`，于是打印 "event0 disconnected"（U2）；`interrupt_rx[]` 被清空，ch6 halt；
3. 步骤 6–7 整树重建（U3–U19），这次口 3 是 `status=100`（空）；
4. "no supported USB child"（U20）。这次没有发布 HID，**ch6 不会再布防**，`interrupt_rx[]` 保持为空；
5. `dwc2_start_hub_monitor` 重新布防 ch7（U21–U23），`HAINTMSK` 只剩 `0x80`。

## 5. 键盘的数据中断传输（ch6）

插拔是 ch7 的事。插入之后，键盘每一次按键的数据都走 ch6。这条路径上有三层：**通道寄存器**、**内存里的 `interrupt_rx[]` 和 URB**、**四个上下文**（硬中断、`dwc2_periodic_wq`、`system_wq`、`usbkbd_wq`）。它们轮流交接。

罗技接收器是全速设备，挂在高速 Hub LAN7515 下面，所以每一次轮询都是一对 split 事务：

1. 主机在高速线上发 **SSPLIT**，交给 Hub 里的事务翻译器（TT）；
2. TT 在全速线上替主机去问键盘；
3. 主机再发 **CSPLIT**，把结果取回来。

QEMU 没有 TT，通道一次就回 `HCINT6 = 0x03`，下面的第 3–4 步不会出现（[logs/qemu-usbkbd-trace2.log](logs/qemu-usbkbd-trace2.log) L202–212）。

| 步 | 谁在跑 | 寄存器 | 内存 | 依据 |
| --- | --- | --- | --- | --- |
| 0 等 bInterval | 没有线程在跑 | ch6 停着；`HAINTMSK = 0x80`（只有 ch7） | `interrupt_rx[0].retry_work` 挂在 `delayed_head`，到期时间是 +1 tick（bInterval 8 ms 向上取整到 10 ms） | `dwc2.c:1453-1468` |
| 1 tick 到期 | cpu0 时钟中断：`workqueue_timer_tick` | — | 把 `retry_work` 从 `delayed_head` 摘下 → `queue_work(dwc2_periodic_wq)` → `wakeup(wq)` | `workqueue.c:244-266` |
| 2 布防 SSPLIT | `dwc2_periodic_wq` 的 kworker：`dwc2_interrupt_retry_work` | `HCSPLT6 = 0x8000c083`，`HCTSIZ6 = 0x00080008`，`HCINTMSK6 = 0x7ff`，`HAINTMSK = 0xc0`，`HCCHAR6 = 0x810c8808` | 持 `usb_lock`：`[0].pending = 1` → `schedule_locked` 从 `rotate` 开始找到 [0]，`inflight = 1`，`interrupt_rx_inflight = 0`，`last_issue_frame = HFNUM` | `:1368`、`:996`、`:932-970`；P91 |
| 3 SSPLIT 发完 | 硬件 | 周期 SSPLIT 只有 SPLIT + IN 两个令牌、Hub 不回握手；DWC2 发完自置 `HCINT6 = 0x22`（ACK、CHHLTD），`HAINT = 0x40` → IRQ 9 | — | P20（ch0 控制 split 也是 0x22，那里 Hub 真回 ACK） |
| 4 改发 CSPLIT | 硬中断快速路径 `dwc2_interrupt_rx_irq_fast` | `HCSPLT6 = 0x8001c083`（加 COMPSPLT），重新 CHENA | 持 `usb_lock`：`complete_split = 1`，`ssplit_ack_frame = HFNUM`；`dwc2_wait_frame_delta` 忙等到 issue + 2 个微帧。返回 1：不屏蔽 HAINTMSK，不排工单 | `:1055-1092`、`:2023` |
| 5 数据到 | 硬件 | `HCINT6 = 0x23`（XFERCOMPL、CHHLTD、ACK），`HCTSIZ6` 剩 0 字节 | 通道把 `00 00 08 00 00 00 00 00`（E 键）DMA 进 `kbd->report`；此时 cache 里还是旧值 | P22（ch0 的值也是 0x23） |
| 6 IRQ 排工单 | 硬中断 `dwc2_irq` | `HAINTMSK &= ~0x40` → `0x80` | `dwc2_irq_pending \|= 0x40`；`schedule_work(&interrupt_rx[0].work)` 挂进 `system_wq` | `:2052-2061`；QEMU trace2 L202 |
| 7 取结果 | `system_wq` 的某个 kworker：`dwc2_interrupt_urb_work` → `dwc2_interrupt_rx_complete` | 读清 `HCINT6`；`HCSPLT6 = 0` | 持 `usb_lock`：先核对 ch6 归 [0]、pending 位置着；`left = 0` → 8 字节；`dc ivac`；toggle 翻到 DATA1；放开 ch6（`inflight = -1`）。如果鼠标 [1] 正在 pending，就在这里接手 ch6 | `:1518`、`:1393-1515`；trace2 L203 |
| 8 **URB 回调** | 同一个 `system_wq` kworker：`usb_hcd_giveback_urb` | — | 见 5.1 节 | `usb.c:236-275`、`usbkbd.c:260-274`；trace2 L205–206 |
| 9 报告差分 | `usbkbd_wq` 的 kworker：`usbkbd_rx_work` | — | 拿 `report` 和 `previous` 比：0x08 是新按下的键 → `consoleintr('e')`（控制台回显，唤醒 `read()`）、`input_report_key(KEY_E=18, 1)` + `input_sync`（唤醒 evdev 读者）；然后 `previous = report` | `usbkbd.c:163-247`；trace2 L208–211 |
| 10 重提交 | 同一个 `usbkbd_wq` kworker | 立刻再发 SSPLIT，这次 `HCTSIZ6 = 0x40080008`（DATA1），`HAINTMSK = 0xc0` | `usb_submit_urb` → `dwc2_submit_urb`：清零 report，`pending = 1` → 马上被选中。**拿到数据后不等 bInterval** | `:1302-1350`；trace2 L212–214 |
| 11 没有新按键 | 硬中断 → `system_wq` | CSPLIT 拿回 `HCINT6 = 0x12`（NAK、CHHLTD） | 快速路径不处理 NAK → `rx_complete` 的 NAK 分支：**不交还 URB**，放开 ch6，`mod_delayed_work(dwc2_periodic_wq, retry_work, 1)` → 回到第 0 步 | `:1453-1468`；trace3-idle L3–4 |

松开 E 键时，键盘下一份报告是全 0，同样走 3–10，`usbkbd` 发出 `EV_KEY 18 0`（trace2 L220–221）。如果 TT 还没拿到结果，CSPLIT 会回 NYET（`0x42`），快速路径在同一帧内最多重发 3 次（`:1094`）；超过就和 NAK 一样，等下一个 bInterval。

**一个空闲的键盘有多少开销**：每 10 ms 一轮，每轮有两次 IRQ 9（SSPLIT 的 ACK、CSPLIT 的 NAK）、一次中断里的忙等（最多 500 µs）、一次 `dwc2_periodic_wq` 和一次 `system_wq` 的调度。Linux 的 dwc2 在 SOF 中断里按帧推进 split 状态机，NAK 不会唤醒任何线程。

### 5.1 URB 回调：`usb_hcd_giveback_urb` → `urb->complete`

URB 是 HCD 和类驱动之间交接用的"令牌"。字段见 `include/kernel/usb.h:24`：`lock`、`state`、`status`、`actual_length`、`context`、`complete`、`killed`、`completing`。键盘驱动在 probe 时调用一次 `usb_fill_int_urb(kbd->irq_urb, udev, ep, kbd->report, 8, usbkbd_irq_complete, kbd, interval)`（`usbkbd.c:326`），把三样东西绑到这个 URB 上：DMA 缓冲 `kbd->report`、回调函数 `usbkbd_irq_complete`、上下文 `kbd`。之后反复提交的始终是这一个 URB。

URB 的状态只在 `urb->lock` 下改变：

```
           usb_submit_urb()                         usb_hcd_giveback_urb()
URB_IDLE ─────────────────────► URB_SUBMITTED ─────────────────────────► URB_IDLE
 (归驱动)   status=0, actual=0     (归 HCD：在 interrupt_rx[i] 里，     status, actual_length
   ▲                               HCDMA6 可能正指着 report)            completing=1 → complete(urb) → 0
   └───────────────────────────── 回调里的驱动再提交（本内核在 usbkbd_rx_work 里做）◄──┘
                         usb_kill_urb()：killed=1，等 completing 归零后置 URB_KILLED
```

第 8 步里 `usb_hcd_giveback_urb`（`usb.c:236`）做的事，按顺序是：

1. 持 `urb->lock`，确认 `state == URB_SUBMITTED`。如果已经 `killed`，就置 `URB_KILLED`、`wakeup(urb)`，**不调用回调**。
2. 写 `status = 0`、`actual_length = 8`，`state = URB_IDLE`，`completing = 1`，取出 `complete` 指针，然后**放锁**。回调里允许再次提交同一个 URB，而 `usb_submit_urb` 要拿同一把锁，所以必须先放锁。
3. 调用 `complete(urb)`，也就是 `usbkbd_irq_complete`（`usbkbd.c:260`）：`kbd = urb->context`，持 `kbd->lock`，如果设备还活着，就 `irq_count++`，然后 `queue_work(&usbkbd_wq, &kbd->rx_work)`。回调只做这一件事，**不解析报告**。
4. 回调返回后，重新持 `urb->lock`，`completing = 0`，`wakeup(urb)`。拔出时 `usb_kill_urb` 睡在 `sleep(urb)` 上，等的就是这一下（`usb.c:278`）。这样保证 `usbkbd_remove` 释放 `kbd` 时，没有回调还在用它。

**回调跑在哪个上下文**：本内核的回调跑在 `system_wq` 的 kworker 里，是进程上下文。Linux 的 dwc2 在硬中断里（或经 `HCD_BH` 的 tasklet）调 `usb_hcd_giveback_urb`，所以 Linux 的 URB 回调不能睡眠，通常在回调里直接 `usb_submit_urb(urb, GFP_ATOMIC)` 重新提交。本内核的 `usbkbd_irq_complete` 也遵守"回调要短"的约定，只排工单，解析和重提交都放到 `usbkbd_wq` 里做。代价是多一次线程切换：报告要经过 `system_wq` → `usbkbd_wq` 两次调度，才到达 `consoleintr`。

**为什么回调和重提交之间 ch6 可以给别人用**：第 7 步已经放开了 ch6（`interrupt_rx_inflight = -1`），URB 在第 8–10 步之间处于 `URB_IDLE`，不在 `interrupt_rx[0]` 的 pending 里。如果鼠标的请求 [1] 此时 pending，`schedule_locked` 会让它先用 ch6。这就是两个接口轮流使用一个通道的方式，5.3 节的时序图把它画了出来。

### 5.2 键盘动画

> 这张动画的内容已经合并进 5.4 节的全过程图（`usbkbd-comm-steps-queues.svg`），那里每支箭头都标了调用的函数或传输的数据。本节的图保留作参考。

动画共 12 步，对应上表的 0–11，**不会自动播放**。在浏览器里直接打开 SVG 文件，用左上角的"下一步 ▶""◀ 上一步""⟲ 重来"按钮翻页，也可以点顶部的圆点直接跳到某一步，或者用键盘的 → / 空格 / ← 翻页。放在 Markdown 的 `<img>` 里时，脚本不会运行，只显示第 0 步。

布局和静态图一致，从左往右分四块：

* **ch6 寄存器**：`HAINTMSK`、`HAINT`、`HFNUM` 以及 ch6 的 6 个寄存器（带解码），下方标出总线上这一步在哪一段（高速、全速）。某个线程这一步读写了哪个寄存器，就用该线程的颜色把它框出来，并在右侧写上线程名。
* **内存：ch6 的记录与 URB**：`interrupt_rx[0]`、`interrupt_rx[1]`、ch6 的归属、URB、`kbd->report`、`kbd->previous`。这一步改动过的行是白底。
* **内存：工作队列**：`delayed_head`、`dwc2_periodic_wq`、`system_wq`、`usbkbd_wq` 这几个 `struct workqueue`，以及挂在上面的 `work_struct`。每一项都写着它受哪个寄存器影响。kworker 取走的那一项不再挂在链表里，队列框底部会写“已出队、running = 1”。
* **内核线程**：硬中断、时钟 tick、三个同名的 kworker，以及读者进程。正在跑的 kworker 涂实色，箭头从它出发，先指向它取项的那个队列，再指向这一项改动的内存行。

每一步里的箭头在靠近终点处标了 ①②③，表示先后顺序。在浏览器里翻到某一步时，箭头按这个顺序逐个淡入，再点一次当前的圆点可以重播。5.4 节的图也是这样。

![USB 键盘中断传输逐步动画](images/dwc2-kbd-intr-anim.svg)

### 5.3 键盘和鼠标轮流使用 ch6 的时序

罗技接收器的键盘接口和鼠标接口，在本内核里分别是 `interrupt_rx[0]` 和 `interrupt_rx[1]`，两者共用 ch6。下图画了连续三个 tick：

1. **tick k**：两个设备都没有新数据，各做一对 split，都拿回 NAK；
2. **tick k+1**：按下 E，键盘带回数据；
3. **tick k+2**：移动鼠标，这一次鼠标先跑。

图里从上到下每一行是一个参与者：时钟和定时链表、`dwc2_periodic_wq`、ch6 当前归谁、总线上的 split 事务、IRQ 9、`system_wq`、两个驱动的工作队列，以及两个请求各自的状态（等 tick / pending / inflight / 回调 / URB 归驱动）。

时序图也按 ①–⑮ 逐步播放，操作和动画一样。每一步会累积画出到这个事件为止的所有条块。黄色虚线是当前时刻，黄圈标出当前编号，下方说明里对应的那一行会被高亮。

![ch6 上键盘和鼠标轮流](images/dwc2-ch6-kbd-mouse-timeline.svg)

从图里能读出几条规则，都能在代码里找到出处：

* **ch6 同一时刻只给一个请求。** 交接只发生在两个地方，两处都调用 `dwc2_interrupt_schedule_locked`（`dwc2.c:996`），从 `interrupt_rx_rotate` 开始找下一个 pending 的请求：
  * ch6 被放开时：`rx_complete` 拿到数据或 NAK；
  * 某个请求变成 pending 时：`retry_work` 到期，或者驱动调用 `usb_submit_urb`。
* **两个请求同时 pending 时由 `rotate` 决定谁先。** 每次布防之后 `rotate = i + 1`，所以两个请求轮流使用。
* **每个 tick 谁先跑，取决于上一轮谁先挂回 `retry_work`。** `delayed_insert_locked`（`workqueue.c:189`）把到期时间相同的工单排在已有工单的后面，到期后按这个顺序排进只有一个 kworker 的 `dwc2_periodic_wq`。图里 tick k+1 键盘先跑，tick k+2 换成鼠标先跑，原因都是这个。
* **拿到数据后，`rx_complete` 先放开 ch6，再交还 URB。** 所以对方可以在本方的回调和报告处理期间使用 ch6（⑦、⑬）。本方重新提交时如果 ch6 被占着，就留在 pending，等对方那一对 split 结束后立刻接手，不必等下一个 tick（⑨⑩、⑭⑮）。
* **代价**：一个设备的报告，最多要多等对方的一对 split，大约 3 个微帧加上一次 `system_wq` 调度。Linux 的 dwc2 给每个端点一个 QH，从通道池里按帧借通道，键盘和鼠标可以在同一帧里各占一个通道，不用互相等。

横轴表示事件的先后顺序，不是按比例画的时间。微帧级事件（125 µs）和线程调度延迟（未测）画在同一个刻度上，段与段之间相隔约一个 tick（10 ms）。

### 5.4 全过程合成一张图：步骤 0–9 + 拔出 10 + 插回 11

[usbkbd-comm-steps-anim.svg](images/usbkbd-comm-steps-anim.svg) 按函数调用链和线上的包讲了键盘从上电到按键的 0–9 步。下图把这 0–9 步换成本文的视角：寄存器 → 内存里的记录和工作队列 → 从队列取项的执行上下文 → D+/D− 线。各块的内容：

* **寄存器按通道分组**：全局 + 根口、ch0（控制传输，CPU 忙等）、ch6（键盘中断 IN，经 TT split）、ch7（Hub 状态端点）。每组的第二行写出这一帧通道在干什么：蓝 = CPU 忙等，绿 = 在线上，红 = 已停、等 CPU 取结果，灰 = 空闲 / CHDIS 停用。这一帧状态变了的通道整组加框。
* **工作队列列出每个队列可能出现的所有项**，行的位置固定不动，比如 `dwc2_hub_wq` 里总有 `hub_interrupt_rx.work`、`dwc2_hub_event_work`、`dwc2_hub_retry_work.work` 三行。每一项写着它因哪个寄存器状态排进来、执行时会碰哪些寄存器。实框 + `head` 表示在队；实底 + `RUN` 表示已被同名 kworker 取出、正在执行；虚框表示这一帧不在队里。箭头指到具体的那一项。`interrupt_rx[1]` 的几项属于鼠标接口，这只键盘用不到，一直是虚框。
* **USB 线 D+ / D−**：Hub 的高速部分画在高速行的左端，TT（事务翻译器）画在低速行的左端，键盘挂在低速线的另一端（右下）。每个包写出 PID 和字段（CRC5 / CRC16 是算出来的）、发送方，以及发出它或接收结果的寄存器（橙字）。

**三种编号分开计：**

* 圆圈 ①②③ 是软件这一步的先后，也就是箭头的顺序；
* 蓝方块“线”是寄存器和线之间的连线：虚线从寄存器左侧向下进入线带，指到它发出的第一个包，或者从带结果的包指回寄存器；
* P1、P2 … 是线上包的收发次序。

播放顺序是 ① … → 线 → P …，也就是软件先写寄存器、寄存器再把事务交给线。线上先有结果的帧（6b-1、6c-1、7-1、9c、10a、11a）反过来：P … → 线 → ① …，也就是线上先来了包、结果落进寄存器，再由 IRQ / kworker 接手。每支箭头和每条“线”都写出它调用的函数或传输的数据，列在标题下面的图例里，编号一一对应。在浏览器里翻到某一步时，按这个次序依次淡入，再点一次当前的圆点可以重播。

键盘动画（5.2 节）和插拔动画（第 6 节）的内容也都合并进了这张图：

* 记录栏有 `interrupt_rx[1]`（鼠标接口；这只键盘只有一个 boot 接口，所以是空的，组合接收器会和 `[0]` 轮流占 ch6，见 5.3 节）和“ch6 归属”（`interrupt_rx_inflight` / `interrupt_rx_rotate` / `dwc2_irq_pending`）两行；
* 9c 之后接上拔出（10a–10f）和插回（11a–11b）。键盘还是 trace2 里的这只低速键盘，挂在 Hub 口 3。带 `*` 的寄存器值是按代码推算的，不是日志里抄的。

步骤 6、8、9、10、11 动作多，拆成 6a–6e（其中 6b、6c、7 各再拆成 3 帧，8a 拆成 2 帧，画出中断里的快速路径、慢路径和 kworker 的收尾；6f 把一轮空闲轮询的节拍和完成串在一帧里）、8a–8b、9a–9c、10a–10f、11a–11b，一共 33 帧。旧的键盘动画和插拔动画文件保留不动。

![USB 键盘全过程的队列视角](images/usbkbd-comm-steps-queues.svg)

| 帧 | 谁在跑（执行上下文） | 从哪个队列取了哪一项 / 往哪个队列挂了哪一项 | 读写的寄存器 | 线上的包（按顺序） |
| --- | --- | --- | --- | --- |
| 0 模块加载 | 启动上下文：`main()` → `do_initcalls()` | `init_workqueue` 建好 `usbkbd_wq`、`dwc2_periodic_wq`（pid 8）、`dwc2_hub_wq`（pid 9），`head = tail = 0`；`init_work` 只填 `func`，不入队 | 无 | 无 |
| 1 主控初始化 | 启动上下文：`dwc2_init` | 无 | 写 `GRSTCTL` / `GUSBCFG` / `GAHBCFG` / `GINTMSK = 0x02000000` / `HPRT0`，读到 `HPRT0 = 0x100f` | SE0 复位 → Hub 回 Chirp K → 主机 K J K J → 每 125 µs 一个 SOF |
| 2 枚举 Hub | 启动上下文：`control()` → `channel_xfer(0)` 忙等 | 无：ch0 不开中断，`ctrl_buf` 就是它唯一的“槽” | `HCTSIZ0` / `HCDMA0` / `HCCHAR0.CHENA`，轮询 `HCINT0`；`HCSPLT0 = 0` | SETUP → DATA0 `80 06 00 01 00 00 08 00` → ACK；IN → DATA1 `12 01 00 02 09 00 02 40` → ACK；OUT → DATA1 0 B → ACK |
| 3 枚举键盘 | 启动上下文 | 无 | `HCSPLT0 = 8000c083`，CSPLIT 时置 b16；`HCINT0 = 0x22`（L730） | 高速 SSPLIT + SETUP + DATA0 → Hub ACK；低速 TT 发 SETUP + DATA0 → 键盘 ACK；高速 CSPLIT + SETUP → ACK |
| 4 match / probe | 启动上下文 | 无，只是普通函数调用 | 无 | 无 |
| 5 提交 URB | 启动上下文：`usbkbd_probe` | `dwc2_init` 末尾把 `dwc2_hub_retry_work` 挂进 `delayed_head`（L745） | 写 `HCSPLT6` / `HCDMA6 = c03de080` / `HCTSIZ6` / `HAINTMSK = 0x40` / `HCCHAR6 = 810e8808` | SSPLIT（ET 11）+ IN addr 4 ep 1，**没有握手** |
| 6a 调度器起来 | tick → kworker `dwc2_hub_wq`（pid 9） | tick 把 `dwc2_hub_retry_work` 移进 `dwc2_hub_wq`；pid 9 取出它 | 写 `HCCHAR7`，`HAINTMSK = 0xc0` | IN addr 1 ep 1 → Hub NAK（`HCINT7 = 0x12`，L811） |
| 6b-1 ch6 硬件发 SSPLIT | 没有 CPU：发令的上下文写完 `HCCHAR6.CHENA` 已返回睡觉；末尾 IRQ 9 进来 | 无 | DWC2 发完自置 `HCINT6 = 0x22`（ACK · CHHLTD）→ `HAINT` bit 6 → `GINTSTS.HCHINT` → IRQ 9 | SSPLIT + IN（无握手） |
| 6b-2 快速路径 | IRQ 9：`dwc2_irq` → `dwc2_interrupt_rx_irq_fast`，持 `usb_lock` | 不排任何队列 | 读 `HCINT6 = 0x22` 后写 1 清除；`complete_split = 1`；自旋读 `HFNUM` 等 2 个微帧 | 同时 TT 在低速线上问键盘：IN → 键盘 NAK |
| 6b-3 改发 CSPLIT | 还在 IRQ 9 里：`dwc2_interrupt_rx_start` | 不排队；返回 1，`dwc2_irq` 不屏蔽 ch6 | `HCSPLT6 = 8001c083`（COMPSPLT），`HAINTMSK |= 0x40`，`HCCHAR6.CHENA` | CSPLIT + IN；结果再触发一次 IRQ 9（→ 6c 或 7） |
| 6c-1 NAK，通道自停 | 没有 CPU：DWC2 收到 NAK 自己停通道；末尾 IRQ 9 进来 | 无 | `HCCHAR6.CHENA` 被硬件清 0，`HCINT6 = 0x12`（NAK · CHHLTD）→ `HAINT` bit 6 → IRQ 9 | Hub 交回 NAK |
| 6c-2 快速路径不接 | IRQ 9：`dwc2_interrupt_rx_irq_fast` | 无 | 读 `HCINT6 = 0x12`：不是 SSPLIT 的 ACK，也不是 CSPLIT 的 NYET → 不清、返回 0 | 无 |
| 6c-3 慢路径排工单 | IRQ 9：`dwc2_irq` 余下部分 | `interrupt_rx[0].work` → `system_wq`，wakeup kworker | `HAINTMSK &= ~0x40` 让中断线落下；`HCINT6` 原样留给 kworker；`dwc2_irq_pending |= 0x40` | 无 |
| 6d NAK 分支 | kworker `system_wq` | 取出 `[0].work`；把 `[0].retry_work` 挂进 `delayed_head`（+1 tick） | 读清 `HCINT6`，读 `HCTSIZ6`，`HCSPLT6 = 0` | 无（ch6 空着） |
| 6e 10 ms 后重布防 | tick → kworker `dwc2_periodic_wq`（pid 8） | tick 把 `[0].retry_work` 移进 `dwc2_periodic_wq`；pid 8 取出它 | 写 `HCSPLT6` / `HCTSIZ6` / `HCCHAR6`，`HAINTMSK = 0xc0` | SSPLIT + IN，回到 6b |
| 6f 一轮的全貌 | 节拍：tick → `delayed_head` → pid 8；完成：IRQ 9 → 快速路径 / `system_wq` | `retry_work` 从定时链表到 `dwc2_periodic_wq`，NAK 后再挂回定时链表；`[0].work` 进出 `system_wq` | pid 8 写 `HCCHAR6.CHENA`（节拍）；`HCINT6` 0x22、0x12 两次完成；IRQ 写 COMPSPLT + CHENA | P1–P3 由节拍发起，P6–P8 由完成发起 |
| 7-1 数据到，通道自停 | 没有 CPU：ch6 按 `HCDMA6` 把 8 B DMA 进 `kbd->report`（不经 cache），自停；末尾 IRQ 9 进来 | 无 | `HCTSIZ6` 剩 0、PID 翻 DATA1，`HCCHAR6.CHENA` 清 0，`HCINT6 = 0x23` → `HAINT` bit 6 → IRQ 9 | 低速 IN → 键盘 DATA0 `00 00 0f 00 …` → TT 回 ACK；高速 CSPLIT + IN → Hub 交回 DATA0（主机不回握手） |
| 7-2 快速路径不接 | IRQ 9：`dwc2_interrupt_rx_irq_fast` | 无 | 读 `HCINT6 = 0x23`：`complete_split = 1`，ACK 位不算 SSPLIT 的 ACK，也没有 NYET → 不清、返回 0 | 无 |
| 7-3 慢路径排工单 | IRQ 9：`dwc2_irq` 余下部分（和 6c-3 相同） | `interrupt_rx[0].work` → `system_wq`，wakeup kworker | `HAINTMSK &= ~0x40`；`HCINT6` 原样留下；`dwc2_irq_pending |= 0x40` | 无 |
| 8a-1 认领结果 | kworker `system_wq`：`dwc2_interrupt_urb_work` → `dwc2_interrupt_rx_complete`，持 `usb_lock` | 取出 `[0].work` | 认领交接位（`pending &= ~0x40`），读 `HCINT6 = 0x23` 后写 1 清除；读 `HCTSIZ6` 剩 0 → 实收 8 B | 无 |
| 8a-2 收尾、放开 ch6 | 同一个 kworker | 数据分支：不挂 `retry_work` | `dc ivac` 失效 `kbd->report` 的 cache 行；toggle ^= 1；`HCSPLT6 = 0`、`inflight = -1`；`schedule_locked` 看 `[1]` 要不要接手；放锁 | 无 |
| 8b URB 回调 | 同一个 `system_wq` kworker（这一项还没返回） | `usbkbd_irq_complete` 把 `kbd->rx_work` 挂进 `usbkbd_wq` | 无 | 无 |
| 9a 报告差分 | kworker `usbkbd_wq` | 取出 `kbd->rx_work` | 无：只读内存里的 `kbd->report`。0x0f 是新键 → `KEY_L`，`consoleintr('l')`，`input_report_key` + `input_sync` | 无 |
| 9b 重提交 | 同一个 `usbkbd_wq` kworker（`rx_work` 末尾，`usbkbd.c:249`） | 不挂 `retry_work`，马上再轮询 | 写 `HCSPLT6` / `HCTSIZ6 = 0x40080008`（DATA1）/ `HCCHAR6`，`HAINTMSK = 0xc0` | SSPLIT + IN（无握手）；l 还按着 → 低速 IN → 键盘 NAK；CSPLIT + IN → Hub NAK，接着走 6c–6e |
| 9c 松开 l | IRQ 9 → 又走 8a → 8b → 9a | `[0].work` → `system_wq` | `HCINT6 = 0x23`，通道 DMA 写到 `HCDMA6` 指向的地址 | 低速 IN → 键盘 DATA1 全 0 → TT 回 ACK；CSPLIT + IN → Hub 交回 DATA1 全 0；这次报告 `KEY_L` 抬起 |
| 10a 拔出 | IRQ 9 | `hub_interrupt_rx.work` → `dwc2_hub_wq` | `HCINT7 = 0x03`，`HCTSIZ7` 剩 0，`HAINTMSK &= ~0x80` | IN addr 1 ep 1 → Hub DATA0 `08` → 主机 ACK |
| 10b 交还 URB | kworker `dwc2_hub_wq`（pid 9） | 取出 `hub_interrupt_rx.work`；回调 `dwc2_hub_urb_complete` 把 `dwc2_hub_event_work` 挂进同一队列 | 读清 `HCINT7`，读 `HCTSIZ7` | 无 |
| 10c 问口状态 | pid 9 | 取出 `dwc2_hub_event_work` | ch0：`HCCHAR0` / `HCINT0`，CPU 忙等 | SETUP + DATA0 `a3 00 00 00 03 00 04 00` → ACK；IN → DATA1 `00 01 01 00` → ACK；OUT 状态阶段 |
| 10d 拆旧拓扑 | pid 9（同一项） | `cancel_delayed_work_sync(&dwc2_hub_retry_work)` | `HAINTMSK = 0`，各通道 `CHDIS`、`HCINT` 写 0x3fff | 无，只剩 SOF |
| 10e 重建 | pid 9（同一项）：`dwc2_init` | `dwc2_hub_retry_work` → `delayed_head`（26 tick） | `GRSTCTL` / `HPRT0` …，ch0 重新枚举 Hub | SE0 复位 → Chirp → SOF → 枚举 Hub 的 SETUP |
| 10f 只剩 ch7 | tick → pid 9 | 同 6a：取出 `dwc2_hub_retry_work` | `HCCHAR7`，`HAINTMSK = 0x80`；`HCINT7 = 0x12` | IN → Hub NAK |
| 11a 插回 | IRQ 9 → pid 9 | `hub_interrupt_rx.work` → `dwc2_hub_event_work`，同 10a–10c | `HCINT7`、`HCTSIZ7`，ch0 `HCCHAR0` / `HCINT0` | IN → DATA1 `08` → ACK；GET_STATUS(口 3) → `01 03 01 00` |
| 11b 重建 + 枚举键盘 | pid 9（同一项） | 末尾 `dwc2_hub_retry_work` → `delayed_head`，回到 6a | 同步骤 1、3、5：`HCSPLT0 = 8000c083`，`HCCHAR6` / `HCSPLT6`，`HAINTMSK = 0x40` | SE0 复位；SSPLIT + SETUP，TT 代发 → 键盘 ACK；SSPLIT + IN 布防 ch6 |

几点从图上能直接看出来：

* **0–5 全部在启动上下文里同步完成。** `do_initcalls()` 运行时调度器还没启动（`kernel/init/main.c:106`）。kworker 只是被 `kthread_create` 出来，还没被调度过；ch0 的控制传输靠 CPU 忙等。唯一挂进队列的是 `dwc2_hub_retry_work`，它要等调度器起来以后才会被执行。
* **从 6a 起，形式统一为“中断排工单，同名 kworker 取一项”**，一直到 9 都是这样。 寄存器状态决定排进哪一项：`HCINT6` 是 NAK 还是数据、`HCINT7` 的结果，决定了下一项排进 `system_wq`、`delayed_head` 还是 `usbkbd_wq`。被取出的那一项在执行时又去读写寄存器，为下一次中断做好布防。
* **插拔全在 pid 9 里同步做完。** 拔出和插回时，GET_STATUS、拆旧拓扑、`dwc2_init` 重建、枚举键盘都在 `dwc2_hub_event_work` 这一项里执行，开机时这些是在启动上下文的 `do_initcalls()` 里做的。所以重新枚举期间 pid 9 一直是 RUNNING，`dwc2_hub_wq` 里的下一项要等它返回。
* **6b 的 CSPLIT 是在硬中断里发的。** `HCINT6 = 0x22` 是通道的事件状态（ACK = SSPLIT 这一相做完，CHHLTD = 通道已停），不是“允许中断”的开关；它能不能变成 IRQ 9，取决于 `HCINTMSK6`、`HAINTMSK`、`GINTMSK`、`GAHBCFG` 这几道屏蔽。DWC2 在 buffer DMA 模式下不会自己把 SSPLIT 接成 CSPLIT，每相做完都停下等软件；CSPLIT 又必须在几个微帧内发，所以 `dwc2_irq` 的快速路径在中断里清掉 `HCINT6`、自旋等 2 个微帧、置 COMPSPLT 再 CHENA，整个过程不碰任何工作队列。
* **6c 的 NAK 交给 kworker，不在中断里处理。** NAK 时通道是 DWC2 自己停的（CHENA 自动清 0），中断只有 `HCINT6 = 0x12` 这一次。`dwc2_irq` 先试快速路径，快速路径只接有微帧时限的 SSPLIT ACK 和 CSPLIT NYET，所以不接；接着关掉 `HAINTMSK` 的 bit 6，让电平中断线落下，`HCINT6` 不清，置 `dwc2_irq_pending` 的 bit 6 作交接位，再 `schedule_work`。NAK 没有时限，下一次轮询本来就要等 bInterval；读结果、放开 ch6、排 `retry_work`，和数据路径的 cache 失效、交还 URB、调类驱动回调，都放在 6d / 8a 的 kworker 里，中断就保持很短。
* **`system_wq` 和 `usbkbd_wq` 的 kworker 分属两层。** `system_wq` 跑的 `interrupt_rx[0].work` 是 HCD（主机控制器驱动）的下半部：认领交接位，读清 `HCINT6`，读 `HCTSIZ6` 算出实收字节数，`dc ivac`，翻 toggle，放开 ch6 并调度下一个端点，再 `usb_hcd_giveback_urb` 交还 URB（8b）。它只认通道和 URB，不知道这 8 字节是什么意思。`usbkbd_wq` 跑的 `kbd->rx_work` 是 HID 键盘类驱动：把 `kbd->report` 和 `previous` 做差分，翻成 `KEY_L`，送 `consoleintr` 和 evdev，最后 `usb_submit_urb` 重新提交（9a–9b）。它只认报告格式，不碰 DWC2 寄存器。两层之间的接口就是 URB 的 `complete` 回调 `usbkbd_irq_complete`，它只做一件事：`queue_work(&usbkbd_wq, &kbd->rx_work)`。
* **定时器管节拍，中断管完成（6f）。** USB 的“中断传输”其实是主机定时去问：设备不能主动发，只有收到 IN 令牌才回 NAK 或数据。中断只告诉 CPU“这一问做完了、结果是什么”；NAK 以后要是没人再发 IN，键盘就再也说不上话了。下一问什么时候发，由节拍决定：定时链表 → `dwc2_periodic_wq` 的 pid 8 → `rx_start` 写 CHENA。如果没有节拍、NAK 后立刻再问，ch6 会每 0.5 ms 左右转一圈，每圈 2 次 IRQ 9，空闲键盘每秒就有几千次中断，也违反端点描述符里的 bInterval（10 ms），还会挤占 TT 的周期带宽和组合设备另一个接口用 ch6 的机会。有数据时不等节拍：9b 由 usbkbd 在 `rx_work` 末尾立刻重新提交。
* **周期 SSPLIT 没有握手。** ch6 的 SSPLIT 在线上只有 SPLIT + IN 两个令牌，`HCINT6 = 0x22` 是 DWC2 发完以后自己置的。ch0 控制传输的 SSPLIT 不一样，Hub 会真回 ACK。

### 5.5 和 OHCI / EHCI / xHCI 对比：轮询由谁来做

![USB 主机控制器对比：队列视角](images/usb-hc-compare-queues.svg)

这张图沿用 5.4 的布局（寄存器 → 内存 → 执行者 → D+/D− 线），把同一只低速键盘、同一种按键分别放到 OHCI、EHCI、xHCI 和 DWC2 上走一遍，共 16 帧：每种控制器 4 帧（登记一次 → 空闲 NAK → 按下 l → CPU 收尾），EHCI 和 xHCI 后面各多一帧“通道寄存器对照”，DWC2 1 帧（详见 6f），最后 1 帧是对比表和 0–40 ms 时间线。OHCI / EHCI / xHCI 部分按规范和 Linux 驱动（ohci-hcd、ehci-hcd、xhci-hcd、usbhid）的做法画，本内核没有这些控制器。

内存栏照 `hcd-urb-flow.svg` 的画法，把队列画成真实的数据结构，每一帧显示它们当时的状态，粗框表示这一步改了它：

* **紫色：只有 CPU 读写的软件队列。** 包括 `struct urb`；HCD 的 BH 队列；EHCI 驱动的 `intr_qh_list`；DWC2 的 `interrupt_rx[4]` 槽位、`usb_route[128]`、定时链表和三条工作队列。
* **蓝色：主控按规范格式 DMA 读写的结构。**
  * OHCI：HCCA 的 `int_table[32]`（实心格指向键盘 ED）、ED 的四个字段、HeadP 到 TailP 之间的 TD 和哑 TD、Done 队列。
  * EHCI：周期帧表、QH 的字段（S-mask / C-mask、Hub / 口）、qTD 和哑 qTD。EHCI 没有完成队列，主控只在原地把 Active 清 0。
  * xHCI：DCBAA → Device Context（Slot、EP1 IN）、带 Enqueue / Dequeue 和 Link TRB 的传输环、事件环、命令环。
* **绿色：8 字节的 report 缓冲。** 按下 l 以后这里出现 `0f`。

DWC2 那一帧的“硬件调度表”是虚线空框：这些事全由 CPU 写通道寄存器完成。

* **线上都一样。** 主机按 bInterval 发 IN，键盘没变化就回 NAK。USB 的“中断传输”在总线上永远是主机轮询。
* **OHCI / EHCI / xHCI：轮询交给硬件。** 驱动只在内存里登记一次：OHCI 把 ED + TD 挂进 HCCA 中断表；EHCI 把 QH + qTD 挂进周期帧表，S-mask / C-mask 指明在哪个微帧发 SSPLIT、CSPLIT；xHCI 在传输环上放 TRB 再敲门铃，Interval 和 TT 信息写在 EP / Slot Context 里。之后硬件每帧自己读表、发令牌、做 split。NAK 时描述符不算完成，不产生中断，CPU 完全不知道。只有数据到了，硬件才 DMA 写缓冲、写回完成记录（DoneHead / qTD token / Transfer Event），发一次中断。
* **DWC2：轮询的每一相都要 CPU。** DWC2 只有通道寄存器，没有周期调度表。本内核里“什么时候问”由定时链表 → `dwc2_periodic_wq`（pid 8）→ `rx_start` 写 CHENA 决定。SSPLIT 发完来一次 IRQ 9，快速路径里再写 CSPLIT；NAK 又来一次 IRQ 9，`system_wq` 读结果，把 `retry_work` 挂回定时链表。toggle 也由软件维护。空闲键盘每秒约 200 次 IRQ 9、200 次 kworker 唤醒；OHCI / EHCI / xHCI 是 0。
* **EHCI 的周期帧表是日历，不是队列。** 帧表有 1024 项，主控每 1 ms 只读其中一项：第 `(FRINDEX >> 3) % 1024` 项，顺着它的链表走完就结束，不会依次执行 1024 项。键盘 QH 挂在哪些项的链上，决定了多久问它一次。图里按 Linux 的做法每 8 项挂一次（实心格），所以 8 ms 问一次；EHCI-1 和 EHCI-4 读到的第 5、25 项上没有键盘 QH，这 1 ms 就不问。tiny210 把 1024 项全指向同一个 `anchor_qh`，所以每 1 ms 都问（5.7 节）。
* **split 的两半就是键盘 QH 的包。** “这 1 ms 的 8 个微帧”一行里，键盘是低速设备，接在高速 Hub 后面：执行键盘 QH 就是在 µf0（S-mask）发 SSPLIT + IN，再在 µf2–4（C-mask）发 CSPLIT + IN 取回 TT 的结果，得到 NYET、NAK 或 DATA0。每个微帧先做周期项，剩下的时间给异步环。
* **没有 8 个通道，EHCI / xHCI 怎么办？（两帧对照）** DWC2 的“通道”就是一组寄存器，存着一次事务要的全部状态。EHCI 把它搬进内存：
  * QH 对应一个端点，长期挂在帧表上，里面有地址、MPS、Hub / 口、S/C-mask，以及主控正在做的那次传输的 overlay 副本。
  * qTD 对应一次传输，里面有字节数、PID、Active、状态位、缓冲区指针。
  * 对照关系：`HCCHAR6` ↔ QH 端点特征，`HCSPLT6` ↔ 端点能力，`HCTSIZ6` / `HCDMA6` ↔ qTD 的 token / buffer，CHENA ↔ token.Active，`HCINT6` ↔ token 状态位，`HAINT` ↔ `USBSTS.USBINT`。
  * 本内核用软件变量记的 `complete_split`、`toggle`，在 EHCI 里是 overlay 的 split 进度和 DT 位，由主控自己改。

  xHCI 把同样的状态分到 Context、三种环和门铃：
  * 端点是谁、经哪个 TT、多久问一次：写在 Slot / EP Context 里。Context 由命令环的 Address Device / Configure Endpoint 命令建好。
  * 传多少、缓冲区在哪：写在 Transfer Ring 上的 Normal TRB 里。
  * 开始：敲 `Doorbell[slot]`。
  * 结果：Event Ring 上的 Transfer Event。
  * DT 和 split 进度：藏在主控内部，软件看不到。

  所以同一时刻总线上仍只有一个事务，主控按帧表或 Interval 一个端点接一个端点地做；“通道”的个数变成了“内存里能放多少个 QH / 多少条环”。
* **`system_wq` 处理数据时，ch6 还能不能上报？** 键盘这一路不能。`dwc2_irq` 已经清掉 `HAINTMSK` bit 6，通道自己也停了（CHENA = 0）。`rx_complete` 里 `release_locked` 把 `interrupt_rx_inflight` 置为 −1；键盘的 URB 交给 usbkbd 以后，要等 `usbkbd_rx_work` 末尾（9b）重新提交，才会再次 pending。这段时间里 `schedule_locked` 只可能把 ch6 交给鼠标接口 `interrupt_rx[1]`，直到 `rx_start`（`dwc2.c:966`）重新布防时才打开 `HAINTMSK` bit 6。这期间的按键不会丢：键盘自己留着当前状态，下一次 IN 一到就回 DATA。OHCI / EHCI / xHCI 也一样：URB 回调没重新提交之前，ED / QH 上没有 TD / qTD，硬件也不会去问。

### 5.6 另一种传输：tiny210 上 MT7601U 无线网卡的收发

![tiny210 MT7601U 收发：队列视角](images/tiny210-mt7601u-queues.svg)

这张图用和 5.5 一样的画法（寄存器 → 内存里的真实结构 → 执行者 → 线），画 tiny210 底板 USB-A 口上 MT7601U 的收发，共 8 帧。代码在 `tiny210` 分支（`ehci-hcd.c`、`mt7601u.c`、`net.c`），本分支没有；那边更全的说明见 `doc/readme/tiny210/wifi.md` 和 `wifi-architecture.md`。线带分两条：上面是 USB 高速线（EHCI → USB2514 Hub → 网卡，Hub 只转发，不用 split），下面是 2.4 GHz 空口（网卡 ↔ 路由器）。

| 帧 | 发生了什么 | 谁在跑 |
| --- | --- | --- |
| MT-1 准备好 | 异步环上挂好 EP0 / EP8 / EP4 / EP5 四个 QH；EP4 预先排 4 个 16 KiB 接收 qTD；排上 `state_work` | `ehci-enum` 线程（`mt7601u_probe` 末尾） |
| MT-2 空闲 | 主控绕环对 EP4 发 IN，网卡回 NAK；NAK reload 8 用完换下一个 QH | 只有 EHCI 硬件，CPU 不知道 |
| MT-3 发（CPU） | DHCP Discover 342 B → 802.11 头 + LLC → 加 TXINFO / TXWI = 388 B；挂一个 EP8 OUT qTD | `dhcp` 进程在系统调用里 |
| MT-4 发（线上） | OUT + DATA 388 B + ACK，网卡把 802.11 帧发上空口；qTD 写回 Active 0，`wait_qtd` 返回 | EHCI；`dhcp` 在 `wait_qtd` 里忙等 |
| MT-5 收（线上） | 路由器发 DHCP Offer，网卡硬件回 ACK；下一次 EP4 IN 拿到数据，DMA 进 `mt_rx_buf[0]`，USBINT | EHCI 硬件 |
| MT-6 上半部 | `ehci_irq` 写 1 清 `USBSTS`，`mt7601u_rx_irq` → `napi_schedule` | IRQ 55 |
| MT-7 下半部 | `napi_poll` → `bulk_rx_complete` 摘 rx0 → `rx_parse` → 同一缓冲挂回 EP4 队尾 → `net_rx_dev` → 唤醒 `dhcp` | kworker `mt7601u_wq` |
| MT-8 状态机 | tick 让 `state_work` 到期，推进扫描 / 认证 / 关联 / 四次握手；管理帧走同样的 EP8 / EP4 路径 | timer4 + `mt7601u_wq`；`wifi_connect` 睡着等 |

内存栏里的指针怎么连起来（`ehci-hcd.c` 的 `qh_create`、`qtd_fill`）：

* **异步环里的格子就是 QH 本身。** 每个 QH 是静态数组 `qhs[]` 里的一项。`ASYNCLISTADDR` 存 `head_qh` 的物理地址，每个 QH 的 `horiz` 存下一个 QH 的物理地址（低位 `| 2` 表示类型是 QH）。`qh_create` 把新 QH 插在 `head_qh` 后面，所以越晚建的越靠前：环是 `head_qh → EP4 → EP5 → EP8 → EP0（地址 2）→ …`。图上环里的 “QH EP8” 和下面那个 QH EP8 面板是同一块内存，蓝色虚线连着（QH EP4 的虚线绕左边走）。
* **qTD 不在 QH 里。** qTD 是 `qtds[96]` 池里 `qtd_alloc` 单独分配的内存块，图上每个 QH 下面单独一个 “qTD 链” 面板；QH 只通过 overlay 的 `next` 指过去，qTD 之间再用各自的 `next` 串起来。
* **QH 怎么找到它的 qTD。** QH 的 overlay 里 `next` 指向队列里第一个还没执行的 qTD；软件另外记 `head`（最老的、等着摘的那个）和 `dummy`（队尾的哑 qTD）。
* **QH 的 overlay：拷入和写回。** QH 里 `next`、`alt`、`token`、`buf[0..4]` 这一段叫 overlay，格式和 qTD 一样，是主控干活时的工作副本。图上用橙色框画出来：
  * MT-1：`qh_create` 时 overlay 的 `next` 指向哑 qTD；`qh_append` 把内容填进这个旧哑 qTD、置 Active，再在后面挂一个新哑 qTD，所以 QH 不用改。
  * MT-2 ①：主控走到 EP4，看到 `next` 指的 rx0 是 Active，把 rx0 整个拷进 overlay，`cur = rx0`。之后 NAK 只改 overlay 里的计数，rx0 本身不动。
  * MT-5 ②：数据按 overlay 的 `buf[0]`（从 rx0 拷来的 `mt_rx_buf[0]` 地址）DMA 进缓冲，overlay 的剩余字节跟着减；短包结束后，overlay 的 `token`（Active 0、剩余字节）写回 rx0。CPU 看的是 rx0，不是 overlay。
  * MT-6 ③：主控顺着 `next` 把 rx1 拷进 overlay，`cur = rx1`，和 CPU 处理 IRQ 同时进行。
  * MT-4：EP8 也一样，① 拷入那个 388 B 的 OUT qTD，② ACK 后写回，`wait_qtd` 读的是 qTD 的 token。
* **qTD 怎么找到数据。** `qtd_fill` 让 `buf[0] = phys(mt_rx_buf[i])`（带页内偏移），`buf[1..4]` 是后面 4 个 4 KiB 页的地址，token 里写 16384 字节。所以 EP4 的 4 个接收 qTD 各指向 `mt_rx_buf[0..3]` 里的一块；MT-7 把 rx0 摘下、再用同一块 `mt_rx_buf[0]` 做一个新 qTD 挂回队尾。发送时 EP8 的 qTD 的 `buf[0]` 指向 `mt_tx_buf`。

和键盘对比：

* **都是 EHCI，用的调度表不同。** 键盘的中断端点挂在周期帧表上，网卡的 bulk 端点在异步环上。两种调度表里，NAK 都由主控自己重试，CPU 看不到。
* **接收缓冲一直排着。** EP4 上始终有 4 个 qTD，主控收完一个立刻能用下一个。CPU 在 NAPI 里一次摘一个，再把同一块缓冲挂回队尾。键盘只有一个 `report`，交给类驱动处理完才重新提交。
* **发送是同步的。** `ehci_usb_bulk` 挂上 qTD 后，`wait_qtd` 原地循环读 `token.Active`，不让出 CPU。OUT qTD 也带 IOC，所以每发一帧还会来一次 IRQ 55，NAPI 看一眼没有完成的接收就结束。

### 5.7 同一个 EHCI 同时带键盘和网卡（tiny210）

![tiny210 键盘 + MT7601U：队列视角](images/tiny210-mt7601u-usbkbd-queues.svg)

这张图把 tiny210 上的 USB 键盘也放进来，和 MT7601U 共用一个 EHCI，共 8 帧（K-1 … K-8）。代码同样来自 `tiny210` 分支（`ehci-hcd.c`、`usbkbd.c`、`mt7601u.c`）。两个设备都接在 USB2514 Hub 后面，图上假设网卡接口 3（地址 2）、键盘接口 2（地址 3），实际地址按枚举顺序分配。线带有三条：高速线（EHCI → Hub）、Hub 的 TT → 键盘的低速线、空口。

| 帧 | 发生了什么 |
| --- | --- |
| K-1 | 两张调度表都开着：键盘的中断 QH 由 `qh_create_intr` 插在 `anchor_qh` 后面，挂在周期帧表上；网卡的 bulk QH 在异步环上。键盘 URB 的 qTD 记进 `intrs[0]` |
| K-2 | 空闲的 1 ms：微帧 0 发 SSPLIT，TT 在低速线上问键盘（NAK），微帧 2 起发 CSPLIT 取结果；周期部分做完，剩下的时间绕异步环，EP4 也是 NAK。split 进度和 NAK 只改 QH 的 overlay |
| K-3 | 按 l 键：TT 收到 8 B 报告，CSPLIT 取回；按 overlay 的 `buf[0]` DMA 进 report，写回键盘 qTD，置 USBINT |
| K-4 | 同一帧里网卡也收到 DHCP Offer，写回 rx0，置的还是同一个 USBINT 位 |
| K-5 | `ehci_irq` 分不清是谁完成的，两边都看：`ehci_intr_reap` 扫 `intrs[4]`，交还键盘 URB（`usbkbd_irq` → `queue_work(usbkbd_wq)`）；`mt7601u_rx_irq` → `napi_schedule`。键盘 QH 停在哑 qTD 上，URB 重新提交前主控不会再问键盘 |
| K-6 | `usbkbd_wq`：报 `KEY_L`，`usb_submit_urb` → `qtd_fill` + `qh_append` 让键盘 QH 重新有活 |
| K-7 | `mt7601u_wq`：NAPI 收包；两个 kworker 各跑各的 |
| K-8 | 发包时松开键：`mt7601u_net_xmit` 持 `dev->lock`。这是自旋锁，xv6 的 `acquire` 会关本 CPU 的中断，S5PV210 又只有一个核。在锁里 `wait_qtd` 忙等 EP8 期间，主控照样问键盘、写回、置 USBINT，但 IRQ 55 要等放锁开中断后才进来 |

“两张调度表” 下面的时间条，把一个 1 ms 帧按 8 个微帧画开。两张表互不相连：周期帧表的入口是 `PERIODICLISTBASE`，按 `FRINDEX` 取项；异步环的入口是 `ASYNCLISTADDR`，主控在里面记着停在哪个 QH。它们只按时间分：每个微帧先做周期表里属于这个微帧的项（键盘：S-mask 微帧 0 发 SSPLIT，C-mask 微帧 2–4 发 CSPLIT），高速总线上周期部分最多占微帧的 80%；剩下的时间从上次停下的 QH 接着绕异步环。K-3 / K-4 / K-8 里，标红的是这一帧里拿到数据或发出数据的那个微帧。

和 rpi3 的 DWC2 对比：EHCI 上键盘的 split 由主控按 S-mask / C-mask 自己发，CPU 只在报告到手后处理一次中断；DWC2 上每一相都要 CPU 参与（5.5 节）。两者相同的是，URB 交还到重新提交之间，这个端点都没人去问。

### 5.8 URB 交给主控驱动之后：EHCI 和 DWC2 的处理

![URB 处理：EHCI vs DWC2](images/usb-urb-ehci-vs-dwc2.svg)

类驱动一侧两边完全一样：`usbkbd` 调 `usb_submit_urb`，等 `urb->complete`（`usbkbd_irq`），处理完再提交同一个 URB。图的上半部分画一个 URB 进到 HCD 后在内存里变成什么；下半部分用泳道画一次按键里 CPU 进来几次。

* **EHCI（tiny210 `ehci-hcd.c`）：一次翻译，交给硬件。**
  * `ehci_submit_urb` 第一次先 `qh_create_intr` 建这个端点的 QH。
  * 然后 `qtd_fill` 做一个 qTD（`buf[0]` 指向 `transfer_buffer`），`qh_append` 挂上，在 `intrs[i]` 里记下 urb / qh / qtd（只用来完成时找回 urb）。
  * 之后 split、NAK、toggle 都在 QH 的 overlay 里，由硬件处理。只有 qTD 写回 Active 0 时来一次 IRQ。`ehci_intr_reap` 直接在硬中断里 giveback。
  * 空闲轮询时 CPU 开销为 0。
* **DWC2（本分支 `dwc2.c`）：只登记，每一相 CPU 推进。**
  * `dwc2_submit_urb` 只在 `interrupt_rx[i]` 里置 `pending = 1`，不碰硬件。
  * `dwc2_periodic_wq` 的 `retry_work` 到期后，`rx_start` 把请求抄进通道 6 的寄存器，发 SSPLIT。
  * Hub 回 ACK、窗口内回 NYET 时，在硬中断快路径 `dwc2_interrupt_rx_irq_fast` 里直接发下一次 CSPLIT。
  * NAK 或数据到了，先屏蔽 `HAINTMSK`，交给 `system_wq` 的 `dwc2_interrupt_rx_complete`：NAK 就放掉通道、等下一个 bInterval；有数据就算长度、翻 toggle、invalidate cache，然后 giveback。
  * 中断传输只有通道 6，几个 URB 轮流用。

两边相同的是：从 giveback 到类驱动重新提交这段时间里，这个端点没人去问。

### 5.9 EHCI 和 xHCI 的设计区别：调度从软件交给控制器

![EHCI vs xHCI 的设计区别](images/usb-ehci-vs-xhci-design.svg)

* **最上面一行：CPU 管的事越来越少。** DWC2 里 CPU 每一相都写通道寄存器；EHCI 里软件在内存里排好帧表和异步环，硬件照着执行；xHCI 里软件只交代端点类型和 Interval，在环上放 TRB、敲门铃，什么时候问、split 和带宽都由控制器决定。
* **左边 EHCI，红圈 1–5 是它的难点：** 调度表、S-mask / C-mask、带宽都要软件算；软件和控制器同时读写同一条 QH / qTD 链表，所以要用哑 qTD，摘 QH 还要等 IAA；完成时只有一个 USBINT 位，要扫 qTD；异步环开着就一直读内存；只管高速，全速 / 低速设备要交给伴随控制器。
* **右边 xHCI，绿圈 1–5 是对应的做法：** 没有调度表，Interval 写在 Endpoint Context 里，Slot Context 写 TT 信息；每个端点一条单向传输环，软件只动 Enqueue，控制器只动 Dequeue，用 Cycle bit 区分新旧 TRB；完成写进事件环，软件从 ERDP 往后读；不敲门铃就不读那条环；建槽、分配地址、配端点（检查带宽）走命令环。
* **底下的表**把 8 个方面并排列出，最后一列写为什么要这样改：USB 3 速度高、端点多，软件排表跟不上；去掉软硬件同时改链表的竞争；省电、不用扫描、适合多核和虚拟化。

本内核没有 xHCI 驱动，右半边按 xHCI 1.2 规范和 Linux `xhci-hcd` 的做法画。

## 6. 插拔动画

> 拔出和插回也已经合并进 5.4 节的全过程图（帧 10a–11b），那里用的是 trace2 里的低速键盘。本节的图用的是罗技接收器的日志，保留作参考。

插拔动画的翻页方式和键盘动画相同：在浏览器里打开 SVG，用按钮、圆点或方向键逐步翻页，不会自动播放。共 12 步（插入 0–10，拔出 11）。每一帧包含：

* 顶部：这一步的标题和两行说明，右上角是日志行号或代码行号；
* 左栏：全局寄存器 `GINTMSK`、`HAINTMSK`、`HAINT`、`HPRT0`，以及 8 个通道的 `HCCHAR`、`HCSPLT`、`HCTSIZ`、`HCINT`、`HCINTMSK`（带解码）；
* 中栏：和通道逐行对齐的内存队列，这一步改动的行是白底；
* 右栏：内核线程（cpu0 硬中断、`dwc2_hub_wq`、`system_wq` / `dwc2_periodic_wq`、定时链表），正在干活的加粗显示，箭头指向它这一步操作的内存行；
* 底部：Hub 4 个口的状态。

通道行的颜色：绿色表示通道在总线上轮询，红色表示通道已停、等 CPU 取结果，蓝色表示 CPU 原地忙等（同步控制传输），橙色表示复位，灰色表示空闲。

![DWC2 热插拔逐步动画](images/dwc2-hotplug-channels-anim.svg)

## 7. 和 Linux dwc2 对照

| | 本内核 | Linux `drivers/usb/dwc2` |
| --- | --- | --- |
| 通道分配 | 固定用途，ch0–ch7 各管一类传输 | `free_hc_list` 通道池，按 QH 借用、用完归还 |
| 控制传输 | ch0 同步忙等，不开中断 | 和其他传输一样排进非周期调度，中断完成 |
| 周期调度 | 没有 SOF 中断；split 在中断里忙等 `HFNUM`；间隔用 10 ms tick 定时 | SOF 中断 + `next_active_frame`，预留带宽 |
| URB 回调 | `system_wq` kworker 里调用（进程上下文）；键盘再转一次 `usbkbd_wq` | 硬中断或 `HCD_BH` tasklet 里调用，不能睡眠；回调里直接重提交 |
| Hub 状态端点 | NAK 也会经 IRQ、kworker、定时器才重新布防 | `hub_irq` 回调，HCD 按 bInterval 自己调度 |
| 插拔处理 | 整树重建，枚举在一个 kworker 里同步执行 | `hub_event` 只处理变化的口，`hub_port_connect` |
| 嵌套 Hub | 不监视 | 每个 Hub 都有自己的 `usb_hub` 和状态 URB |

## 8. 重新生成

```bash
python3 tools/rpi3_dwc2_hotplug_channels_svg.py
rsvg-convert doc/readme/rpi3/images/dwc2-hotplug-channels.svg -o doc/readme/rpi3/images/dwc2-hotplug-channels.png
```

脚本里的数据表和上面各节的对应关系：

* `CHANNELS`、`WQS`：静态图，第 1 节；
* `STEPS`：插拔动画，第 3 节；
* `KSTEPS`：键盘动画，第 5 节；
* `tl_events()`、`TL_NOTES`：键盘和鼠标轮流的时序图，5.3 节；
* `CQ_STEPS`、`CQ_PK`、`CQ_DEV`：全过程的队列视角，5.4 节；
* `HC`、`HC_FR`、`CMP_ROWS`、`MAP_*`：OHCI / EHCI / xHCI 和 DWC2 的对比图，5.5 节；
* `HC['mt']`、`MT_FR`、`mem_mt()`：tiny210 MT7601U 收发图，5.6 节。
* `HC['mk']`、`MK_FR`、`mem_mk()`：tiny210 键盘 + MT7601U 合并图，5.7 节。
* `urb_compare_figure()`：EHCI 和 DWC2 的 URB 处理对比图，5.8 节。
* `ehci_xhci_figure()`：EHCI 和 xHCI 的设计区别图（静态），5.9 节。
* `python3 tools/rpi3_dwc2_hotplug_channels_svg.py --book`：把 `BOOK_PDFS` 里列的图转成 PDF 写进 `xv6-book/figure/`（动画图取其中一帧，去掉按钮和脚本），供书第 9 章 §9.3、§9.4 和第 5 章锁审查小节使用；然后 `cd xv6-book && tectonic -X compile main.tex`。

所有逐步播放的图，翻页都由 `stepper_controls()` 里的一小段脚本完成。改动时，表和文档要一起改。
