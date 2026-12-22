# DWC2 热插拔：逐个通道看寄存器和内存队列（Raspberry Pi 3B+ / rpi3-lock）

[usb-keyboard.md](usb-keyboard.md) 的两节“热插拔”讲了 URB、工作队列和日志。本文换一个角度，从 DWC2 的 8 个主机通道出发，回答下面三个问题：

1. 每个通道的寄存器在插拔的每一步里是什么值；
2. 每个通道在内存里对应哪个软件队列或记录；
3. 一次插入和一次拔出，是怎样一步步经过这些通道的。

寄存器值优先取自 3B+ 实板日志：
* 插入：[logs/pi3bplus-hotplug-logitech.log](logs/pi3bplus-hotplug-logitech.log)，下文写作 `P<行号>`；
* 拔出：[logs/pi3bplus-hotplug-logitech-unplug.log](logs/pi3bplus-hotplug-logitech-unplug.log)，下文写作 `U<行号>`。

日志里没有打印的值，按 `kernel/drivers/usb/host/dwc2.c` 的寄存器写法计算，在图和表里用 `*` 标出。场景是：罗技 Unifying 接收器（46d:c534，全速，接口 0 是键盘、接口 1 是鼠标）插到板载 LAN7515 Hub 的口 3。

![DWC2 热插拔通道图](images/dwc2-hotplug-channels.svg)

图的中间是 DWC2：上面一条是全局寄存器，下面 8 行是 8 个通道的寄存器。右边一列和通道逐行对齐，画的是每个通道在内存里对应的软件队列。上方是三类 kworker，左边是中断上下文，下方是 Hub 和设备。①–⑨ 是一次插入的顺序。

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
| `HCDMAn` | 0x514 | DMA 地址，使用总线别名 `0xC000_0000 | 物理地址`（`DWC2_DMA_BUS`） |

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
| 1 插入 | 硬件 | 下一次轮询时 Hub 回 1 字节 `0x08`（口 3）；`HCINT7 = XFERCOMPL | CHHLTD`；`HAINT = 0x80` | 通道把位图 DMA 进 `dwc2_hub_status[0]` | P1、QEMU |
| 2 IRQ 9 | cpu0 硬中断 | `HAINTMSK &= ~0x80` → `0x00` | `dwc2_irq_pending |= 0x80`；`hub_interrupt_rx.work` 挂进 `dwc2_hub_wq`，`wakeup(wq)` | `:2056-2068` |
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

## 5. 动画

下面的 SVG 用 SMIL 自动播放，直接放在 Markdown 的图片里也能动，每步 5 秒，共 12 步（插入 0–10，拔出 11）。每一帧包含：

* 顶部：这一步的标题和两行说明，右上角是日志行号或代码行号；
* 左列：四个上下文（cpu0 硬中断、`dwc2_hub_wq`、`system_wq` / `dwc2_periodic_wq`、定时链表），正在干活的加粗显示，箭头指向它操作的通道；
* 中间：全局寄存器 `GINTMSK`、`HAINTMSK`、`HAINT`、`HPRT0`，以及 8 个通道的 `HCCHAR`、`HCSPLT`、`HCTSIZ`、`HCINT`、`HCINTMSK`（带解码）；
* 右列：和通道逐行对齐的内存队列，这一步改动的行是白底；
* 底部：Hub 4 个口的状态。

颜色：绿色表示通道在总线上轮询，红色表示通道已停、等 CPU 取结果，蓝色表示 CPU 原地忙等（同步控制传输），橙色表示复位，灰色表示空闲。

![DWC2 热插拔逐步动画](images/dwc2-hotplug-channels-anim.svg)

## 6. 和 Linux dwc2 对照

| | 本内核 | Linux `drivers/usb/dwc2` |
| --- | --- | --- |
| 通道分配 | 固定用途，ch0–ch7 各管一类传输 | `free_hc_list` 通道池，按 QH 借用、用完归还 |
| 控制传输 | ch0 同步忙等，不开中断 | 和其他传输一样排进非周期调度，中断完成 |
| 周期调度 | 没有 SOF 中断；split 在中断里忙等 `HFNUM`；间隔用 10 ms tick 定时 | SOF 中断 + `next_active_frame`，预留带宽 |
| Hub 状态端点 | NAK 也会经 IRQ、kworker、定时器才重新布防 | `hub_irq` 回调，HCD 按 bInterval 自己调度 |
| 插拔处理 | 整树重建，枚举在一个 kworker 里同步执行 | `hub_event` 只处理变化的口，`hub_port_connect` |
| 嵌套 Hub | 不监视 | 每个 Hub 都有自己的 `usb_hub` 和状态 URB |

## 7. 重新生成

```bash
python3 tools/rpi3_dwc2_hotplug_channels_svg.py
rsvg-convert doc/readme/rpi3/images/dwc2-hotplug-channels.svg -o doc/readme/rpi3/images/dwc2-hotplug-channels.png
```

脚本里的 `CHANNELS`（静态图）和 `STEPS`（动画）两张表就是上面各表的数据，改动时两边要一起改。
