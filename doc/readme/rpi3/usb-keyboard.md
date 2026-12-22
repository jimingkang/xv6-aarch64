# USB 键盘通信流程（Raspberry Pi 3 / DWC2）

本文按步骤 0–9 走一遍 rpi3-lock 分支上 USB 键盘从“驱动加载”到“一个字符进入 shell”的全过程，
所有寄存器值和报文都取自 QEMU raspi3b 的实际日志（`make USBKBD_TRACE=2`）。
更早的排查记录、真机日志和设计演变见 [../readme_usb_keyboard.md](../readme_usb_keyboard.md)。
从板级连线、DWC2 寄存器和键盘内部状态的角度重看同一过程，见 [usb-hw-registers.md](usb-hw-registers.md)。

| 材料 | 内容 |
| --- | --- |
| [images/usbkbd-overview.svg](images/usbkbd-overview.svg) | 拓扑与通道分工、通道 6 状态机、一次按键跨越的 5 个执行上下文 |
| [images/usbkbd-comm.svg](images/usbkbd-comm.svg) | **通信图**（与 MT7601U 通信图同一画法）：启动 / sh / kworker / 中断上下文、DWC2 通道表、键盘与人，0–8 号消息与锁（`tools/rpi3_usbkbd_comm_svg.py`） |
| [usbkbd-comm-steps-anim.html](usbkbd-comm-steps-anim.html)（同内容 [images/usbkbd-comm-steps-anim.svg](images/usbkbd-comm-steps-anim.svg)） | **通信总图 + 步骤 0–9 + 每步逐拍动画**（照 SDIO 的 comm-steps 版式）：每步有函数调用链、3B+ 日志，以及一块可点的面板：DWC2 寄存器值、Hub（地址 0→1）和键盘（地址 0→4）内部状态、线上每个包的字段（SYNC / PID / ADDR / ENDP / CRC5、SPLIT 的 Hub / SC / Port / S / E / ET、DATA0/1 + CRC16、ACK/NAK、SOF），CRC 是算出来的（`tools/rpi3_usbkbd_comm_steps_anim.py`） |
| [usbkbd-reg-steps.html](usbkbd-reg-steps.html)（同内容 [images/usbkbd-reg-steps.svg](images/usbkbd-reg-steps.svg)，用浏览器打开） | **逐步演示（可点）**：左边上下文，中间 DWC2 寄存器每拍的值，右边 Hub 口 3 状态和键盘内部状态；dwc2_init、Hub 口复位、GET_DESCRIPTOR 8/18、SET_ADDRESS 4、配置描述符 9/59、SET_CONFIGURATION、SET_PROTOCOL、SET_IDLE、ch6 轮询，每条请求逐字节解释（`tools/rpi3_usbkbd_reg_steps.py`） |
| [videos/usbkbd-comm.mp4](videos/usbkbd-comm.mp4) | 通信图的 manim 动画：消息 0–8 依次走一遍（空闲 NAK、按下 l、松开），`tools/manim/rpi3_usbkbd_comm_anim.py` |
| [images/usbkbd-comm-steps.svg](images/usbkbd-comm-steps.svg) | 步骤 0–9 卡片：上下文、调用树、锁、寄存器/报文按位展开、对应日志 |
| [images/usbkbd-packets-3bplus.svg](images/usbkbd-packets-3bplus.svg) | **3B+ 真机逐包图**：Hub 口复位、一次 split 控制传输的 9 个包、键盘返回的全部描述符字节逐字段解码、通道 6 中断 IN（l/s/Enter） |
| [images/dwc2-channel-queues.svg](images/dwc2-channel-queues.svg) | DWC2 通道“队列”收发图（对照 tiny210 的 ehci-qh-queues）：ch0 控制、ch6 + interrupt_rx[4]、完成路径、ch7、EHCI/DWC2 对照 |
| [videos/usbkbd-packets-3bplus.mp4](videos/usbkbd-packets-3bplus.mp4)（新版带泳道+队列定位：`-540p.mp4`，压缩版 `-small.mp4`；不带定位的旧 1080p 版为本文件） | 3B+ 真机逐包动画：每个令牌/数据/握手包和通道寄存器逐位解释 + 函数调用链，`tools/manim/rpi3_usbkbd_packets_anim.py` |
| [videos/dwc2-channel-queues.mp4](videos/dwc2-channel-queues.mp4) | DWC2 通道队列动画，`tools/manim/rpi3_dwc2_queues_anim.py` |
| [videos/dwc2-cpu-channel.mp4](videos/dwc2-cpu-channel.mp4)（视频不入库，按下面命令生成） | **CPU 操作队列、寄存器控制通道**：hcd-urb-token.svg 的 dwc2 结构图（工作队列 / IRQ 9 / 4 个 CPU / 通道 7、6、0 寄存器 / 总线）和泳道时间线合在一起联动：上半屏看工单进队、kworker 出队写寄存器、通道停下打 IRQ 9，下半屏同步画出时间轴；四段：空闲 NAK、通道 7 问 Hub、按下 l、控制传输轮询通道 0，`tools/manim/rpi3_dwc2_cpu_channel_anim.py` |
| [videos/usbkbd-flow.mp4](videos/usbkbd-flow.mp4) | manim 动画（约 2 分钟），源码 `tools/manim/rpi3_usbkbd_anim.py` |
| [logs/qemu-usbkbd-trace2.log](logs/qemu-usbkbd-trace2.log) | QEMU 全量日志（USBKBD_TRACE=2，键入 `echo Hi`） |
| [logs/qemu-usbkbd-trace3-idle.log](logs/qemu-usbkbd-trace3-idle.log) | USBKBD_TRACE=3 下的空闲轮询（NAK）片段 |

![总览](images/usbkbd-overview.png)

## 和 tiny210（EHCI）的区别

| | tiny210：S5PV210 EHCI | rpi3：BCM2837 DWC2 OTG |
| --- | --- | --- |
| 周期调度 | 硬件走 frame list → 中断 QH，每 1 ms 自动轮询 | **没有**调度表：驱动每次手动 arm 一个通道事务，NAK 后用 delayed work 等 bInterval 再 arm |
| 控制传输 | async 环上的 EP0 QH + qTD 链 | 通道 0，SETUP/DATA/STATUS 三个事务，CPU 轮询 HCINT0 |
| 全/低速设备 | QH 里的 S-mask/C-mask，TT 由 EHCI 硬件按微帧发 split | 驱动写 HCSPLT；真机 SSPLIT 的 ACK、CSPLIT 的 NYET 都会回到 CPU（`dwc2_irq` 快路径里当场续发） |
| 中断 | IRQ 55/39，USBSTS.USBINT | IRQ 9（BCM2837 legacy），GINTSTS.HCHINT → HAINT → HCINTn |
| DMA 地址 | 物理地址 | `0xc0000000 | phys`（VideoCore 总线别名），收数据后要 `dc ivac` |
| 输入到控制台 | input handler "kbd"（keyboard.c） | usbkbd 直接 `consoleintr()`，evdev 是另一路独立消费者 |

## 拓扑与通道

```
DWC2 OTG (host, MMIO 0x3f980000, IRQ 9)
  └─ 根口 HPRT0（高速）
       └─ Hub addr 1   真机 3B：LAN9514；3B+：LAN7515 = Hub 424:2514（口 1 再挂一个 2514 Hub + LAN7800 网卡）
                       QEMU raspi3b：自动插入的 usb-hub 409:55aa
            └─ 口 1：键盘 addr 2（全/低速 → split）   QEMU usb-kbd 627:1；真机例：2a7a:8a47
                 接口 0 = class 3/1/1（HID boot keyboard），EP 0x81 中断 IN，mps 8，bInterval 10
```

| 通道 | 用途 | 完成方式 |
| --- | --- | --- |
| ch0 | 所有控制传输（枚举、Hub 请求、HID SET_PROTOCOL/SET_IDLE） | `channel_xfer()` 忙等 HCINT0 |
| ch6 | HID 中断 IN；`interrupt_rx[4]` 最多 4 个端点轮流（无线键鼠接收器的键盘+鼠标接口） | IRQ |
| ch7 | Hub 状态变化端点（热插拔） | IRQ |
| ch1–5 | 批量：ch1/2 QEMU usb-net（CDC），ch3 IN / ch5 OUT MT7601U 同步，ch4 MT7601U 异步接收 | 轮询；ch4 IRQ |

> QEMU raspi3b 的 DWC2 只有一个根口，`-device usb-kbd` 会被 QEMU 自动挂到一个 usb-hub 后面
> （`info usb` 显示 Port 1 = QEMU USB Hub，Port 1.1 = Keyboard），所以 QEMU 的拓扑和真机一样是“Hub 后的全速键盘”，
> split 路径都会走到。区别只是 QEMU 不模拟 TT 的 ACK/NYET（见步骤 6）。

## 步骤 0：模块加载顺序

`module_init_ord("usbhid-kbd", usbkbd_driver_init, 2)` 早于 `module_init_ord("dwc2", dwc2_driver_init, 4)`。

* `usbkbd_driver_init()`（`kernel/drivers/input/usbkbd.c:387`）：建单 worker 的 `usbkbd_wq`，`usb_register_driver()` 把
  id_table（只匹配 CLASS|SUBCLASS|PROTOCOL = 3/1/1）挂到 usb 总线。
* `dwc2_driver_init()`（`dwc2.c:2629`）：注册 platform 设备（MMIO + IRQ 9 资源）和驱动 → `dwc2_probe()`：建
  `dwc2_periodic_wq`（bInterval 重试）、`dwc2_hub_wq`（热插拔），给 `interrupt_rx[i]` 初始化 work/delayed_work，然后 `dwc2_init()`。

顺序的意义：开机前就插着的键盘在 `dwc2_init()` 第一次扫描、`usb_device_register()` 时就能立刻匹配到驱动。

## 步骤 1：主控初始化（`dwc2_init`，`dwc2.c:1991`）

1. `usb_firmware_power_on()`：邮箱属性通道 8，tag `0x28001 SET_POWER_STATE`，设备 id 3（USB HCD），等待上电完成。
2. 读 `GSNPSID`，高 16 位须为 `0x4f54`（"OT"），QEMU 为 `0x4f54294a`。
3. `GAHBCFG=0` → 等 `GRSTCTL.AHBIDLE` → `GRSTCTL.CSFTRST` 软复位 → 再等 AHBIDLE。**先复位再置 `GUSBCFG.FORCEHOST`**（反过来在真机上会被复位冲掉），等 `GINTSTS.CURMOD=1`。
4. 关掉所有通道中断，`GINTMSK = HCHINT`（全局只关心 host channel 中断），`GAHBCFG = DMA_EN | GLBL_INTR_EN`。
5. 根口：`HPRT0 |= PWR` → 等 `CONNSTS` → `PWR|RST` 50 ms → 清 RST → 看到 `PrtEna`。注意 HPRT0 的 b1/b3/b5 是写 1 清除，改写前要屏蔽（`HPRT_W1C`）。

```
kbd1: dwc2_init: mailbox SET_POWER_STATE(USB HCD) done, GSNPSID=4f54294a (OT2 core) @0xffffff803f980000
kbd1: core soft reset (GRSTCTL.CSFTRST), GUSBCFG.FORCEHOST -> GINTSTS.CURMOD=host; GINTMSK=HCHINT, GAHBCFG=DMA_EN|GLBL_INTR_EN (IRQ 9)
kbd1: root port HPRT0: PWR -> CONNSTS -> RST 50ms -> ENA, speed=full
dwc2: host hprt=2100d hcfg=0 hfnum=34a
```

`HPRT0=0x2100d`：Conn(b0)、Ena(b2)、EnChng(b3)、Pwr(b12)、PrtSpd(b18:17)=01。

## 步骤 2：枚举 Hub（地址 1）

3B+ 真机上这一步看到的是 `root device 424:2514 class=9 … mps=64`，Hub 有 4 个口、状态端点 bInterval 12（高速，2^(12-1) 微帧）；
口 1 是嵌套的第二个 2514 Hub（地址 2，`find_boot_input_below_hub()` 递归扫描），其口 1 是 LAN7800 网卡 424:7800。

控制传输都由 `control()`（`dwc2.c:557`）拆成三次 `channel_xfer(0, …)`：

| 阶段 | PID | 方向 | 内容 |
| --- | --- | --- | --- |
| SETUP | SETUP | OUT | 8 字节 setup 包（`setup_buf`，64 字节对齐） |
| DATA（可选） | DATA1 起 | 由 bmRequestType b7 决定 | `wLength` 字节 |
| STATUS | DATA1 | 与数据相反 | 0 字节 |

`channel_xfer()` 写 `HCSPLT/HCDMA/HCTSIZ/HCCHAR(ChEna)` 后轮询 HCINT：NAK 就重新 arm（NAK 会让通道停下），
split 的 ACK/NYET 在这里循环处理，XferCompl 后从 `HCTSIZ.XferSize` 剩余量算出实收长度。

枚举顺序（`get_device_descriptor()` 先读 8 字节拿 bMaxPacketSize0，再读 18 字节）：

```
kbd-: ctrl ch0 addr=0 IN SETUP{80 GET_DESCRIPTOR v=100 i=0 len=8} DATA1-IN -> ok
kbd-: ctrl ch0 addr=0 IN SETUP{80 GET_DESCRIPTOR v=100 i=0 len=18} DATA1-IN -> ok
kbd-: ctrl ch0 addr=0 OUT SETUP{0 SET_ADDRESS v=1 i=0 len=0} -> ok
kbd2: root device 409:55aa class=9: GET_DESCRIPTOR(8) -> bMaxPacketSize0=8, GET_DESCRIPTOR(18), SET_ADDRESS 0 -> 1
kbd-: ctrl ch0 addr=1 IN SETUP{80 GET_DESCRIPTOR v=200 i=0 len=9} DATA1-IN -> ok
kbd-: ctrl ch0 addr=1 IN SETUP{80 GET_DESCRIPTOR v=200 i=0 len=25} DATA1-IN -> ok
kbd-: ctrl ch0 addr=1 OUT SETUP{0 SET_CONFIGURATION v=1 i=0 len=0} -> ok
kbd-: ctrl ch0 addr=1 IN SETUP{a0 HUB_GET_DESCRIPTOR v=2900 i=0 len=9} DATA1-IN -> ok
kbd-: ctrl ch0 addr=1 OUT SETUP{23 HUB_SET_FEATURE v=8 i=1 len=0} -> ok      （PORT_POWER，口 1..8）
kbd2: hub addr 1: SET_CONFIGURATION 1, hub descriptor 8 ports, status-change ep1 in (bInterval 255), PORT_POWER on all ports
```

从 Hub 的配置描述符里记下状态变化中断端点（ep1，mps 2），枚举结束时 `dwc2_start_hub_monitor()` 用通道 7 监视它（热插拔）。

## 步骤 3：Hub 口复位、split 路由、键盘地址与配置

> 每条请求的 SETUP 字节、HCCHAR0/HCSPLT0/HCTSIZ0 的值和键盘状态变化，可以在 [usbkbd-reg-steps.html](usbkbd-reg-steps.html) 里一拍一拍看。

对每个口：`HUB_GET_STATUS` 等连接（最多 500 ms）→ `SET_FEATURE(PORT_RESET)` → 轮询到 `Enable` 且 `Reset` 清零 →
清 C_PORT_CONNECTION / C_PORT_RESET。口状态 `0x0103` = Connection | Enable | Power，且 b10（高速）为 0 → 全速。

全/低速设备在高速 Hub 后面必须用 split 事务，于是 `usb_route[0] = {hub=1, port=1}`（地址 0 的临时路由），
地址分配后复制到 `usb_route[2]`；此后 `channel_xfer` 和通道 6 都按它写 `HCSPLT = SpltEna | XactPos=ALL | HubAddr=1 | PrtAddr=1 = 0x8000c081`。

```
kbd3: hub port 1: PORT_RESET -> enabled full speed; route SPLIT via hub TT (HCSPLT); child 627:1 addr 0 -> 2
kbd-: ctrl ch0 addr=2 split IN SETUP{80 GET_DESCRIPTOR v=200 i=0 len=34} DATA1-IN -> ok
kbd3: config 1 (34 bytes): interface 0 class 3/1/1 (boot keyboard), interrupt-IN ep1 mps=8 bInterval=10
kbd-: ctrl ch0 addr=2 split OUT SETUP{0 SET_CONFIGURATION v=1 i=0 len=0} -> ok
kbd3: SET_CONFIGURATION 1 on addr 2 -> configured
```

HID 设备的设备描述符 class 通常是 0，class/subclass/protocol 在**接口描述符**里，所以 dwc2 遍历整个配置描述符：
遇到 dtype 4（接口）且为 3/1/1 或 3/1/2 就开一个 `usb_hid_child[]`，后面属于该接口的 dtype 5（端点）里第一个中断 IN
端点填进 `interrupt_in_ep / max_packet / interval`。

## 步骤 4：注册设备 → 总线匹配 → probe

每个 boot-HID 接口发布一个 `usb_device`（`usbH0..3`，共用地址和 EP0）——这样键鼠一体接收器的鼠标接口不会被键盘驱动吞掉，
没有内建驱动时总线用 modalias `usb:c03s01p02` 去 `request_module` 加载 usbmouse.ko。

```
kbd4: usb_device_register(usbH0) addr=2 intf=0 -> bus_type usb: match/probe
kbd4: usb_match: usbH0 (627:1 c3s1p1) ~ id_table of driver usbhid-keyboard -> match
kbd4: usb_probe: dev->driver=usbhid-keyboard -> usbhid-keyboard->probe()
```

`usb_match()`（`usb.c:13`）只比较 `match_flags` 选中的字段；`usb_probe()`（`usb.c:49`）调 `usbkbd_probe()`。

## 步骤 5：usbkbd_probe 与第一次提交 URB

`usbkbd_probe()`（`usbkbd.c:267`）：

1. 分配 `usbkbd_state`、`input_dev`、URB，`init_work(rx_work)`。
2. `SET_PROTOCOL(0)`（`21 0b 00 00 …`）：强制 8 字节 boot 报告格式。`SET_IDLE(0)`（`21 0a …`）：只在状态变化时上报。
3. `input_register_device()` → `/dev/input/event0`，能力位按 `hid_to_key[]` 设置。
4. `usb_fill_int_urb(urb, udev, 1, report, 8, usbkbd_irq_complete, kbd, 10)`，`usb_submit_urb()`：URB 状态 `IDLE → SUBMITTED`，所有权交给 HCD。
5. `dwc2_submit_urb()`（`dwc2.c:1220`）：在 `interrupt_rx[4]` 里找已绑定此 URB 的槽或空槽，清零缓冲并 `dc civac`，`pending=1`，
   `dwc2_interrupt_schedule_locked()`（`dwc2.c:914`）按 round-robin 选一个 pending 槽占用通道 6 → `dwc2_interrupt_rx_start()`（`dwc2.c:850`）。

```
kbd5: usbkbd_probe 627:1 intf 0: state, input_dev, urb allocated; SET_PROTOCOL(boot) + SET_IDLE(0)
kbd-: ctrl ch0 addr=2 split OUT SETUP{21 HID_SET_PROTOCOL v=0 i=0 len=0} -> ok
kbd-: ctrl ch0 addr=2 split OUT SETUP{21 HID_SET_IDLE v=0 i=0 len=0} -> ok
input: USB HID Boot Keyboard registered as event0
kbd5: usb_fill_int_urb(ep1, buf=report[8], complete=usbkbd_irq_complete, interval=10) -> usb_submit_urb
kbd5: dwc2_submit_urb: urb ep1 len=8 -> interrupt_rx[0] pending, channel 6 free
kbd6: ch6 arm SSPLIT addr=2 ep1 IN DATA0 mps=8 HCDMA=c803b080 HCTSIZ=80008 HCCHAR=8c8808 frame=1296
```

通道 6 寄存器：

| 寄存器 | 值 | 含义 |
| --- | --- | --- |
| HCSPLT6 (0x5c4) | `8000c081` | SpltEna、XactPos=ALL、HubAddr 1、PrtAddr 1；CSPLIT 时再置 b16 |
| HCDMA6 (0x5d4) | `c803b080` | `0xc0000000 \| V2P(report)` |
| HCTSIZ6 (0x5d0) | `00080008` / `40080008` | XferSize 8、PktCnt 1、PID DATA0 / DATA1（`interrupt_in_toggle`） |
| HCINTMSK6 / HAINTMSK | `7ff` / `\|= 1<<6` | 打开该通道全部结束原因 |
| HCCHAR6 (0x5c0) | 写 `808c8808` | ChEna、DevAddr 2、EPType 3（中断）、EPDir IN、EPNum 1、MPS 8（回读时 ChEna 已被硬件清掉） |

## 步骤 6：通道 6 轮询（没按键 = NAK）

![一次轮询画在硬件上](images/usbkbd-poll-hw.svg)

（硬件连接图：`python3 tools/rpi3_usbkbd_poll_hw_svg.py`。真机上 NAK 由 CSPLIT 带回；QEMU 不模拟 TT，SSPLIT 直接得到 NAK 或数据。）

DWC2 在这份驱动里没有周期调度表，一次只发一个事务，**轮询节奏由软件决定**：

* NAK（`HCINT6 = 0x12` = NAK | ChHltd）：键盘状态没变。`dwc2_interrupt_rx_complete()` 释放通道 6，
  `mod_delayed_work(&dwc2_periodic_wq, &req->retry_work, dwc2_interrupt_interval_jiffies())`——bInterval 10 ms 向上取整到 1 个 jiffy（10 ms）。
  到点 `dwc2_interrupt_retry_work()`（`dwc2.c:1286`）把槽重新置 pending 并调度 → 再 arm 一次 SSPLIT。NAK 不翻转 DATA toggle。
* 真机的 split：SSPLIT 被 Hub 的 TT 接受时回 **ACK**，必须在 SSPLIT 之后第 2 个微帧（250 µs 内）发 CSPLIT；CSPLIT 回 **NYET** 表示 TT 还没拿到结果，
  同一帧内最多再试 3 次。这两步都在 `dwc2_irq()` → `dwc2_interrupt_rx_irq_fast()`（`dwc2.c:973`）里当场完成，
  因为 kworker 被调度到时早已错过微帧窗口（这也是 `dwc2_irq` 在快路径之前不许 `printf` 的原因）。
* QEMU 不模拟 TT 的时序：SSPLIT 直接得到最终结果（数据 `0x03` 或 NAK `0x12`），所以 QEMU 日志里看不到 ACK/NYET。

```
kbd6: dwc2_periodic_wq: bInterval elapsed, interrupt_rx[0] pending again
kbd6: ch6 arm SSPLIT addr=2 ep1 IN DATA0 mps=8 HCDMA=c803c080 HCTSIZ=80008 HCCHAR=8c8808 frame=38c
kbd7: IRQ 9 cpu0 dwc2_irq: GINTSTS.HCHINT HAINT=40 HCINT6=12 -> mask HAINTMSK, schedule_work(system_wq)
kbd6: ch6 NAK (no key change) -> release ch6, retry in 1 jiffies
```

（USBKBD_TRACE=3 才打印这一轮，空闲时每 10 ms 一次。）

## 步骤 7：按键 → IRQ 9 → `dwc2_irq`（上半部）

键盘状态变化后，下一次轮询得到 8 字节数据：DMA 写进 `report[]`，`HCINT6 = XferCompl | ChHltd = 0x03`，`HAINT` b6 置位 →
`GINTSTS.HCHINT` → BCM2837 legacy 中断控制器 `IRQ_PENDING_1` b9 → CPU 进 EL1 IRQ 向量 → `devintr()`（`trap.c:196`）→ `gic_iar()` 返回 9 → `dwc2_irq()`（`dwc2.c:1926`）：

1. `GINTSTS & GINTMSK & HCHINT` 确认是通道中断，`channels = HAINT & HAINTMSK`（=0x40）。
2. 先给 `dwc2_interrupt_rx_irq_fast()` 处理 split 中间态（ACK/同帧 NYET）；这里是最终结果，返回 0。
3. **屏蔽** `HAINTMSK` 里的 b6（HCINT6 还没清，不屏蔽就会反复进中断），`dwc2_irq_pending |= 0x40`。
4. `schedule_work(&interrupt_rx[0].work)` 交给 `system_wq`。上半部不碰数据、不拿睡眠锁。

```
kbd7: IRQ 9 cpu0 dwc2_irq: GINTSTS.HCHINT HAINT=40 HCINT6=3 -> mask HAINTMSK, schedule_work(system_wq)
```

## 步骤 8：dwc2 下半部，归还 URB

`dwc2_interrupt_urb_work()`（`dwc2.c:1436`）→ `dwc2_interrupt_rx_complete()`（`dwc2.c:1311`），持 `usb_lock`：

1. 确认通道 6 的主人就是这个请求、`dwc2_irq_pending` b6 置位；读 HCINT6 并写回清除。
2. `left = HCTSIZ6.XferSize = 0` → 实收 8 字节；`cache_invalidate_range(report, 8)`（`dc ivac`），之后 CPU 才读得到 DMA 写入的数据。
3. 包数为奇数 → `interrupt_in_toggle ^= 1`（下次 DATA1）。
4. 释放通道 6 并调度下一个 pending 端点（键鼠接收器时轮到鼠标）。
5. 出锁后 `usb_hcd_giveback_urb(urb, 0, 8)`（`usb.c:236`）：`SUBMITTED → IDLE`，URB 归还类驱动，调用 `urb->complete`。
6. `usbkbd_irq_complete()`（`usbkbd.c:250`）只做 `queue_work(&usbkbd_wq, &kbd->rx_work)`。

```
kbd8: dwc2 work: HCINT=3 XFERCOMPL, HCTSIZ left=0 -> 8 bytes DMA'd, dc ivac, next PID DATA1 -> giveback
kbd8: usb_hcd_giveback_urb: ep1 status=0 actual=8, URB_SUBMITTED -> IDLE, call complete()
kbd8: usbkbd_irq_complete: status=0 len=8 -> queue_work(usbkbd_wq)
```

## 步骤 9：报告差分 → 控制台 / evdev → 重新提交

Boot 键盘报告 8 字节：`[modifier, reserved, key1..key6]`，modifier b0 LCtrl、b1 LShift、b2 LAlt、b3 LGUI、b4–7 右侧同序；
key 为 HID usage（0x04='a' … 0x1d='z'，0x28 Enter，0x2c 空格；0x01–0x03 是 ErrorRollOver，整份报告忽略）。

`usbkbd_rx_work()`（`usbkbd.c:153`，在 `usbkbd_wq` 的单 worker 上，所以报告严格按序）：

1. modifier 逐位和上一份比较，变化的报 `EV_KEY KEY_LEFTSHIFT…`。
2. 本次有、上次没有的 usage = 按下 → `usbkbd_key()`（`usbkbd.c:109`）：Shift/CapsLock 选 `shiftmap`/`keymap`，Ctrl 把字母变成控制字符，方向键变 `ESC [ A..D`，
   然后 **直接 `consoleintr(c)`**（`console.c:208`，和 Mini UART 收字符是同一个入口：回显、退格/^U/^C、行满或回车时 `wakeup(&cons.r)`），再 `input_report_key(…, 1)`。
3. 上次有、本次没有的 usage = 松开 → `input_report_key(…, 0)`。
4. `input_sync()` 发 `EV_SYN`，evdev 读者（`/dev/input/event0`，比如 `evtest` 或 GUI）一次拿到完整一帧。
5. `memmove(previous, report, 8)`，`usb_submit_urb()` 重新提交 → 回到步骤 5/6。

控制台路径刻意不经过 input 核心：evdev 读者卡住或 input 锁出问题都不会让系统控制台失去键盘。

```
kbd9: usbkbd_rx_work(usbkbd_wq): report 8 bytes [2 0 b 0 0 0 0 0] prev keys=0,0
kbd9: usage 0xb down -> 'H' -> consoleintr()
kbd9: input_sync -> event0 evdev clients (EV_SYN)
kbd9: resubmit interrupt URB (back to step 5/6)
...
kbd9: usage 0x28 down -> 0xa -> consoleintr()
Hi
```

## 3B+ 真机验证（2026-11-18）

板子：Raspberry Pi 3B+（LAN7515：Hub 424:2514 → 口 1 嵌套 Hub 424:2514 → LAN7800），键盘 2a7a:8a47 插在 Hub 1 口 3，
**低速**。内核用 `tftpclient 192.168.0.104` 拉到 `/boot` 后 reboot。启动日志：
[logs/pi3bplus-usbkbd-boot-trace1.log](logs/pi3bplus-usbkbd-boot-trace1.log)（USBKBD_TRACE=1）、
[logs/pi3bplus-usbkbd-boot-trace2.log](logs/pi3bplus-usbkbd-boot-trace2.log)（=2，已删 WiFi 行）。

和 QEMU 对比：

| | QEMU | 3B+ 真机 |
| --- | --- | --- |
| 键盘速度 | 全速，HCCHAR `008c8808` | 低速，HCCHAR `010e8808`（b17 LSpdDev），HCSPLT `8000c083`（Hub 1 口 3） |
| 控制传输 | SSPLIT 直接完成 | 每个阶段都是 `SSPLIT ACK (HCINT=22)` → `CSPLIT complete (HCINT=21/23)` |
| 按键数据中断 | `HCINT6=03` | `HCINT6=23`（XferCompl \| ChHltd \| ACK）：SSPLIT 的 ACK 已在 IRQ 快路径里处理，CSPLIT 拿到数据时 ACK 位仍留在 HCINT6 |

输入 `ls⏎`（minicom 截取，行尾被截断）：

```
$ kbd7: IRQ 9 cpu0 dwc2_irq: GINTSTS.HCHINT HAINT=40 HCINT6=23 -> mask HAINTMSK, ...
kbd8: dwc2 work: HCINT=23 XFERCOMPL, HCTSIZ left=0 -> 8 bytes DMA'd, dc ivac, ...
dwc2: ch6 transfer complete addr=4 ep=1 bytes=8 data=0,0,f,0,0,0,0,0
kbd8: usb_hcd_giveback_urb: ep1 status=0 actual=8, URB_SUBMITTED -> IDLE, ...
kbd8: usbkbd_irq_complete: status=0 len=8 -> queue_work(usbkbd_wq)
kbd9: usbkbd_rx_work(usbkbd_wq): report 8 bytes [0 0 f 0 0 0 0 0] prev keys=0,0
kbd9: usage 0xf down -> 'l' -> consoleintr()
kbd9: resubmit interrupt URB (back to step 5/6)
kbd6: ch6 arm SSPLIT addr=4 ep1 IN DATA1 mps=8 HCDMA=c03dd080 HCTSIZ=40080008 ...
...
kbd9: usage 0x28 down -> 0xa -> consoleintr()
exec: /bin/ls -> interpreter /lib/ld-xv6.so
```

启动日志末尾的 `dwc2 ch6 final p=… int=0 …`（最多 12 行）是 dwc2_irq 里旧的诊断打印：只要通道 6 有主人就打印，
即使这次中断来自别的通道（ch7 Hub 等），所以 `int=0`。它不是通道 6 的事件，可以忽略。

### 逐包图

`make USBKBD_TRACE=2` 现在还会把每个控制传输的 SETUP 8 字节和返回数据原样打印（`kbd-:   SETUP DATA0 …` / `kbd-:   IN DATA +0: …`），
真机字节日志见 [logs/pi3bplus-usbkbd-bytes-trace2.log](logs/pi3bplus-usbkbd-bytes-trace2.log)，图由 `tools/rpi3_usbkbd_packets_svg.py` 生成：

![3B+ 逐包图](images/usbkbd-packets-3bplus.png)

## 日志开关 USBKBD_TRACE

`include/kernel/usbkbd_trace.h`，`make USBKBD_TRACE=N`（Makefile 里有配置戳，改值后 dwc2.o/usb.o/usbkbd.o 自动重编）。

| 值 | 打印 |
| --- | --- |
| 0（默认） | 原有消息不变（`dwc2: …`、`usbkbd: IRQ-driven … ready`、第一份报告、错误） |
| 1 | + 步骤 0–5 每一步一行（`kbd0:`…`kbd5:`），每份报告、每个按下/松开、送进控制台的字符（`kbd9:`） |
| 2 | + 每个控制传输的解码（`kbd-: ctrl ch0 … SETUP{…}`），每次 URB 提交/归还、提交后的通道 6 arm、每个**数据** IRQ（`kbd5/6/7/8:`） |
| 3 | + 空闲轮询：每个 NAK/NYET 中断、每次 bInterval 重试（空闲时约 400 行/秒）。真机上串口输出会拖慢 IRQ 路径，影响 split 时序，只在 QEMU 用 |

行首 `kbdN:` 就是本文和图里的步骤 N，`grep '^kbd'` 即可得到一条完整的通信记录。

## QEMU 验证

```bash
make -j8 USBKBD_TRACE=2 kernel/kernel8-xv6_wifi.img fs.img qemu-sd-image
python3 tools/qemu_usbkbd_run.py --log /tmp/kbd.log --text 'echo Hi\n'
grep -a '^kbd' /tmp/kbd.log
```

`tools/qemu_usbkbd_run.py` 用 `make -n qemu` 的命令行启动 raspi3b，加 `-device usb-hub` + `-device usb-kbd`（以及一个 HMP unix 监视器），
从串口登录 root/xv6，再用 HMP `sendkey` 通过 **USB 键盘** 打字，把整段串口输出存成日志。

2026-11-18 结果（QEMU 11.0.0）：

| 构建 | 输入（USB 键盘） | 结果 |
| --- | --- | --- |
| `USBKBD_TRACE=0` | `echo zero⏎` | shell 输出 `zero`，没有 `kbd` 行，原有消息不变 |
| `USBKBD_TRACE=2` | `echo Hi⏎`（含 Shift） | 输出 `Hi`，步骤 0–9 全部出现，见 [logs/qemu-usbkbd-trace2.log](logs/qemu-usbkbd-trace2.log) |
| `USBKBD_TRACE=3` | `ls⏎` | `ls` 正常执行；空闲时每 10 ms 一轮 SSPLIT → NAK → retry |

### 热插拔（QEMU 运行中插拔键盘）

```bash
make -j8 USBKBD_TRACE=2 kernel/kernel8-xv6_wifi.img fs.img qemu-sd-image
python3 tools/qemu_usbkbd_run.py --hotplug --log /tmp/hp.log --text 'echo hotplug-ok\n'
grep -an '^===\|hub IRQ\|disconnected\|keyboard ready' /tmp/hp.log
```

`--hotplug` 启动时只挂 `usb-hub`（id=hub0），登录后用 HMP 依次执行：
`device_add usb-kbd,bus=usb-bus.0,port=1.1,id=kbd0` 插入 → 打字 → `device_del kbd0` 拔出 →
`device_add … id=kbd1` 再插入 → 再打字。

手动调试直接用 `make qemu` 或 `make qemu-gdb`：它们已经在根口挂好空的 `usb-hub`（id=hub0），
QEMU 监视器在 `tcp:127.0.0.1:4444`（串口仍独占 stdio）。另开一个终端：

```
nc 127.0.0.1 4444
(qemu) device_add usb-kbd,bus=usb-bus.0,port=1.1,id=kbd0   # 插入
(qemu) sendkey a                                          # 在这个 USB 键盘上按键
(qemu) device_del kbd0                                    # 拔出
(qemu) info usb
```

VS Code 里选调试配置 **Debug USB hotplug (break on hub events)**：启动 `make qemu-gdb` 和下面的主机插拔转发，
预设断点按热插拔顺序停：`dwc2_hub_urb_complete`（ch7 拿到位图）→ `dwc2_hub_event_worker`（读口状态、决定 reprobe）
→ `dwc2_publish_hid`（重建时发布 HID 接口）→ `usbkbd_probe` / `kmod_run`（读入 usbmouse.ko）→ `input_register_device`，
拔出时还有 `usbkbd_remove`。开机阶段不会停（`request_module` 开机时每个无驱动设备都会调，所以停在 `kmod_run`）；
usbmouse_probe 在 .ko 里，加载地址运行时才定，GDB 事先解析不了，从 `input_register_device` 的回溯里看。

断点停下时调用栈是 `kthread_entry → kworker → dwc2_hub_urb_work → usb_hcd_giveback_urb → dwc2_hub_urb_complete`：
顶半部 `dwc2_irq()` 只 `queue_work`，真正的处理在 `dwc2_probe()` 预先建好的 `dwc2_hub_wq`（1 个 kworker 线程）里串行执行；
URB 也只在 `dwc2_probe()` 分配一次，每一代 Hub 由 `dwc2_start_hub_monitor()` 重新填。下图画了这些对象从哪来、
workqueue 怎么跑、URB 在驱动和 HCD 之间怎么交接，以及一次插入在各个上下文里的时间线
（`python3 tools/rpi3_dwc2_hub_urb_svg.py` 生成）：

![dwc2_hub_wq 与 dwc2_hub_urb 的生命周期](images/dwc2-hub-workqueue-urb.svg)

“队列 / 任务 / 内核线程”分别是哪个结构体，可以对照 Linux 等待队列图（wait_queue_head → wait_queue → task_struct）的画法来看：
队列是 `struct workqueue`（一把锁加 head/tail 单链表）；任务是 `struct work_struct`（func + next + pending/running/rerun），
常嵌在别的结构里（`hub_interrupt_rx`、`interrupt_rx[i]`、`struct delayed_work`）；内核线程是 `kthread_create()` 建出来的
`struct proc`，永远跑 `kworker(wq)`。线程不挂在任何链表上：`sleep(wq)` 只是把 `p->chan` 设成 `wq`，`queue_work()` 里的
`wakeup(wq)` 扫一遍全部进程，chan 对得上的变成 RUNNABLE。`system_wq` 有 NCPU（rpi3 = 4）个这样的线程，
`dwc2_hub_wq`、`dwc2_periodic_wq`、`usbkbd_wq` 各 1 个（`python3 tools/rpi3_workqueue_struct_svg.py` 生成）：

![workqueue 的队列、任务、内核线程](images/workqueue-struct.svg)

把两张图合起来、按 URB 的生命周期走一遍热插拔：URB 是令牌，同一时刻只有一个持有者。IDLE 归类驱动（只有这时能 fill、
submit）；SUBMITTED 归 HCD（在 `hub_interrupt_rx` / `interrupt_rx[0]` 里等，或在通道 7 / 6 上传输）；只有
`usb_hcd_giveback_urb()` 能把它交还驱动，交还时先改 IDLE、再在当前线程里调 `complete()`；NAK 不算完成，令牌留在 HCD。
URB 本身从不进工作队列：中断排的是 HCD 记录里嵌着的 work，kworker 执行时用 container_of 找回记录，再取 `req->urb`
（图里的紫色虚线）。步骤 0–6：空闲轮询 → 插入（Hub URB 完成、交还）→ hub_event → 重新枚举并在 `dwc2_hub_wq` 线程里
`usbkbd_probe`、`usb_alloc_urb` 出键盘的令牌 → NAK 轮询（system_wq ⇄ 定时链表 ⇄ dwc2_periodic_wq）→ 按键
（system_wq → giveback → usbkbd_wq → 再提交）→ 拔出（`usb_kill_urb` → KILLED → free）。
在浏览器里直接打开 SVG 可以逐拍演示，每一拍的箭头按发生顺序编号 ①②③，标签写明这一步做了什么。棋盘下方依次是：① `dwc2_hub_wq` 里三种工单逐字段展开（`next` 横着串队伍，`wq` 向上指回队列）；② URB / HCD 登记 / 通道 / 包 / 设备端点的分层，以及 URB 为什么存在（ch0 控制传输就不走 URB）；再往下一张对照表：USB Wi-Fi（mt7601u）一个 URB 都不用，直接调 dwc2 的 `ops->bulk` / `bulk_rx_arm` / `bulk_rx_complete`；③ 异步提交 + 回调与同步等待的对比——回调不是“状态一变就调”，而是每次 `usb_hcd_giveback_urb` 调一次，NAK 既不改状态也不调回调；④ 每一步的函数调用链（带文件:行号），播放时当前步骤和当前拍的行会高亮（`python3 tools/usbkbd_hotplug_urb_token_svg.py` 生成）：

![URB 令牌在热插拔中的流转](images/usbkbd-hotplug-urb-token.svg)

图里的“HCD 登记”不是 dwc2 特有的：OHCI / EHCI / xHCI 的 `submit_urb` 同样先把 URB 记进一本账，区别在账本放哪、谁去读。
dwc2 的账本是 CPU 自己的软件数组（`interrupt_rx[4]`、`async_rx[4]`、`hub_interrupt_rx`），硬件看不见它，CPU 挑出一项后写通道寄存器
（`HCCHAR/HCSPLT/HCTSIZ/HCDMA` + `CHENA`），一个通道一次只做一个事务，周期轮询靠 `dwc2_periodic_wq` 软件定时；
OHCI 的 ED/TD + HCCA 32 项中断表、EHCI 的 QH/qTD 异步环 + 1024 项帧表、xHCI 的每端点 TRB 环 + Device Context，
都是规范定义格式的内存描述符，由主控按帧/微帧（xHCI 按门铃）自己用 DMA 扫描，寄存器只放基地址和开关，完成后写回描述符或 Event Ring
再中断 CPU（`python3 tools/rpi3_hcd_register_svg.py` 生成）：

![HCD 登记在 dwc2 / OHCI / EHCI / xHCI 里的对应](images/hcd-register-compare.svg)

下一张图讲队列怎么被“处理”：dwc2 的队列在内存里，8 个通道是硬件，但通道从不读 `interrupt_rx[]`。每处理一项要走八步：

1. CPU 读出一项；
2. CPU 写 `HCSPLT6/HCDMA6/HCTSIZ6`；
3. CPU 写 `HCCHAR6`，置 `CHENA=1`；
4. 通道在总线上执行一次事务；
5. 有数据时，通道 DMA 只写 `HCDMA6` 指向的 `transfer_buffer`；
6. 通道置 `HCINT6`，经 `HAINT`、`GINTSTS` 送出 IRQ 9；
7. CPU 读 `HCINT6/HCTSIZ6`；
8. CPU 改写队列项，归还 URB。

所以寄存器只是一次事务的参数窗口和结果窗口，不是队列本身。图里接着把四种主控并排比较“谁去读队列”：dwc2 是 CPU，另外三种是主控的 DMA。
最后逐项对比入队、取下一项、NAK、找完成结果、DATA0/1 翻转和取消（`python3 tools/rpi3_hcd_queue_compare_svg.py` 生成）：

![dwc2 / OHCI / EHCI / xHCI 怎么处理 HCD 队列](images/hcd-queue-compare.svg)

下一张图把上面的 URB 令牌图扩成四种主控：本项目的 dwc2，以及 OHCI、EHCI、xHCI。画法相同：一个全速键盘的中断 URB 当作令牌，每一拍用编号箭头画出谁碰了什么。
参与者有类驱动、USB 核心、HCD（CPU）、内存里的队列、寄存器、主控和键盘。

内存列按 hcd-register-compare 的画法把队列内部画出来。紫色是只有 CPU 读写的软件队列，蓝色是主控按规范格式 DMA 读写的结构：

* **dwc2**：
  * `interrupt_rx[4]` 的四个槽（urb、pending、inflight、work、retry_work）；
  * `usb_route[]`；
  * 三个工作队列：`system_wq`、`dwc2_periodic_wq`、`usbkbd_wq`；
  * `kbd->report`。
* **OHCI**：
  * HCCA 的 `int_table[32]`；
  * ED 的各字段，HeadP / TailP 指向 TD 和哑 TD；
  * Done 队列（倒序）。
* **EHCI**：
  * 周期帧表；
  * QH 的各字段（S/C-mask、Hub / 口、overlay）；
  * qTD 加哑 qTD。

  EHCI 没有完成队列，HCD 要自己扫 `intr_qh_list`。
* **xHCI**：
  * DCBAA → Device Context，其中 EP1 IN 的 TR Dequeue 指向环；
  * Transfer Ring（Enqueue / Dequeue、Link TRB 绕回）；
  * Event Ring 和 Command Ring。

每种主控都是 11 步：分配、提交、登记、启动、轮询、数据、写回、收结果、归还、重提交、取消。差别最大的是：

* **登记**：dwc2 没有 `urb->hcpriv`，按 urb 指针在 `interrupt_rx[]` 里找槽，主控看不见这个数组；另外三种把 URB 记进主控能 DMA 读的 ED/TD、QH/qTD 或 TRB。
* **启动**：
  * dwc2 每次轮询都由 CPU 写满 `HCSPLT6` / `HCDMA6` / `HCTSIZ6` / `HCCHAR6.CHENA`；
  * OHCI 不写寄存器；
  * EHCI 只在第一次写 `USBCMD.PSE`；
  * xHCI 每次入队都敲 Doorbell。
* **NAK 轮询**：dwc2 每一步都回到 CPU。SSPLIT 的 ACK 中断里发 CSPLIT；NAK 经中断、`system_wq`、`retry_work` 定时器，等 bInterval 后重来。另外三种都由主控自己完成，CPU 不参与。
* **完成怎么回来**：
  * dwc2 的结果只在 `HCINT6` / `HCTSIZ6` 里；
  * OHCI 是 Done 队列加 `DoneHead`；
  * EHCI 只清 qTD 的 Active 位，要 HCD 自己扫；
  * xHCI 写一条 Event TRB。
* **取消**：
  * dwc2 是 halt 通道 6、取消定时器、清空槽，不调回调；
  * OHCI 是 sKip 加 SF；
  * EHCI 是摘 QH 后等一帧；
  * xHCI 是 Stop Endpoint 命令。

在浏览器里打开 SVG 可以切换主控、逐拍播放。下方的四列并排表格不需要 JavaScript 也能看（`python3 tools/hcd_urb_flow_svg.py` 生成）：

![dwc2 / OHCI / EHCI / xHCI 上键盘中断 URB 的流转](images/hcd-urb-flow.svg)

再把 URB 令牌图的整套热插拔（步骤 0–6）放到 dwc2 和 Linux 的 OHCI / EHCI / xHCI 上，看 URB 自己的字段怎么变。Linux 的 `struct urb` 没有 IDLE / SUBMITTED 字段，持有者要从几个字段看出来：

* **驱动持有**：不在任何 `ep->urb_list` 上，`use_count = 0`。
* **HCD 持有**：`usb_submit_urb` 置 `status = -EINPROGRESS`、`use_count = 1`，`usb_hcd_link_urb_to_ep` 把它挂上端点，`hcpriv` 指向 HCD 自己的结构（OHCI / xHCI 是 `urb_priv`，EHCI 是 QH）。
* **主控**：只认识描述符（TD / qTD / TRB），不认识 URB。NAK 时主控自己重试，URB 一个字段都不变，CPU 也不参与。

棋盘的三行分别是：驱动持有；HCD 持有（包括交还后排队等 BH）；第三行是 HCD 线程用到的内存结构、主控和总线。第三行按主控画成不同的样子：

* **dwc2（本项目，软件方式）**：分三层。上层是 `system_wq`、`dwc2_hub_wq`、`dwc2_periodic_wq`、`usbkbd_wq` 四条工作队列和 `delayed_head` 定时链表；中间一条红色横条是 IRQ 9 顶半部 `dwc2_irq()`（cpu0）；下层是 4 个 CPU 各自在做什么、通道 6 / 7 的寄存器（HCCHAR / HCSPLT / HCTSIZ / HCDMA / HCINT）、主控和总线。中断是队列和通道之间的桥梁：kworker 执行工单时直接写通道寄存器（蓝色，往下）；通道停下后经 IRQ 9 排工单回到上层（红色，往上）；split 的 CSPLIT 则由 IRQ 9 在中断里直接写通道。
  * 工单（work）也画成令牌，在队列之间移动。名字后的 `→H` / `→K` 是 `container_of` 找到的 URB；`dwc2_hub_event_work`、`dwc2_hub_retry_work` 是全局工单，不属于任何 URB。只有通道事务用紫色虚线连到 URB，因为通道正在搬这个 URB 的数据（`HCDMA = urb->transfer_buffer`）。
  * 每条队列下面是 kworker 的状态：`queue_work` 把工单挂到 `wq->tail` 再 `wakeup(wq)`，线程从 SLEEPING 变 RUNNABLE；某个 CPU 的 `scheduler()` 挑中它才 RUNNING，从 `wq->head` 摘下工单、调 `func`；队列空了就 `sleep(wq)`。IRQ 9 和时钟中断（`workqueue_timer_tick` 只在 cpu0 上）只排工单，不是线程。`system_wq` 有 4 个线程，`wakeup` 把 4 个都叫醒，抢到锁的那个取走工单。
* **OHCI**：HCCA 的 `IntTable[32]` 和 `FrameNo · DoneHead`；Hub 和键盘的 ED（HeadP → TD，TailP → dummy TD）；Done 队列，以及控制链和批量链。
* **EHCI**：1024 项周期帧表；Hub 和键盘的 QH（S-mask / C-mask、overlay → qTD → dummy qTD）；没有 Done 队列，只有软件的 `intr_qh_list` 和 async 环。
* **xHCI**：DCBAA 和 Command Ring；Device Context（Slot Context、EP Context 的 DCI / Interval / TR Dequeue）和 Transfer Ring（TRB、Link TRB）；Event Ring。

对比起来，dwc2 的队列和处理线程多得多：重试、交还、回调都要 CPU 线程来做。OHCI / EHCI / xHCI 用的是硬件方式，内存里只放规范格式的队列结构，主控自己去扫。还没建的结构（第一次提交前的键盘 ED / QH、没启用的 Slot 3）盖一层灰。描述符也画成令牌，紫色虚线是 `td->urb`。Linux 版本和 dwc2 相比，差别最大的是：

* **Hub 的 URB**：`hub_irq` 在回调里就 `kick_hub_wq`，并马上重提交，不等 `hub_event`。
* **按键**：`usb_kbd_irq` 在回调里直接重提交，不排工作队列。
* **回调的上下文**：OHCI 没有 `HCD_BH`，回调在 `ohci_irq` 里直接调；EHCI / xHCI 经 BH（softirq）调。
* **probe 和提交**：`usb_kbd_probe` 只分配 URB，`usb_kbd_open` 才提交。
* **拔出**：键盘端点先报错（OHCI `-ETIME`，EHCI / xHCI `-EPROTO`），`usb_kbd_irq` 照样重提交，直到 `hub_event` 发现断开。
* **kill**：`usb_kill_urb` 先置 `urb->unlinked = -ENOENT`，等主控放手：OHCI 等 SF 中断，EHCI 等 hrtimer，xHCI 发 Stop Endpoint 命令。之后照样调回调，`status = -ENOENT`，回调看到就不再提交。本项目的 `dwc2_kill_urb` 不调回调。

逐拍演示下面先是一张 dwc2 的内存快照，画队列、工单、记录和 URB 谁指向谁（键盘刚收到一个按键、IRQ 9 已排好工单的那一刻）：

* 队列（`struct workqueue`）只是一串工单的链表：`head` / `next` 指向的就是嵌在记录里的 `work_struct` 本身，不拷贝，也不装 URB。
* 工单嵌在“记录”里：HCD 的 `interrupt_rx[i]`（`struct dwc2_interrupt_request`，含 `urb`、`work`、`retry_work`）、`hub_interrupt_rx`，驱动的 `kbd`（`struct usbkbd_state`，含 `irq_urb`、`rx_work`）。kworker 调 `func(work)`，`func` 用 `offsetof` 从工单地址倒推出记录，再读 `record->urb`。
* 一个记录对应一个 URB 和固定的一两个工单；已在排队时再排只置 `pending` / `rerun`，所以一个 URB 在一条队列里最多一个工单。
* 定时工单先用自己的 `next` 串在全局 `delayed_head` 上，到期才被 cpu0 的时钟搬进 `target` 队列。
* `dwc2_hub_event_work`、`dwc2_hub_retry_work` 是全局工单，不在任何记录里，也不指向 URB。
* 同一个 URB（键盘的 K）被两处指着：驱动的 `kbd->irq_urb` 和提交后 HCD 记录的 `urb`。URB 再经 `context` 和 `transfer_buffer` 指回 `kbd` 和 `kbd->report`，giveback 时 `usbkbd_irq_complete` 就是靠 `urb->context` 找到 `kbd`，把 `kbd->rx_work` 排进 `usbkbd_wq`。

紧接着是 OHCI / EHCI / xHCI 的同一张图，四栏是软件队列、URB、HCD 私有结构（`urb->hcpriv`）、主控用 DMA 读写的队列：

* OHCI：`urb_priv` 指向端点的 ED 和 K 的 TD；主控从 HCCA 的 `int_table` 走到 ED、TD，完成后把 TD 串进 `done_head`。`ohci_irq` 收 `done_head`，用 `td->urb` 找回 K。OHCI 不设 `HCD_BH`，所以没有传输用的软件队列，`usb_kbd_irq` 就在硬中断里跑。
* EHCI：`hcpriv` 是端点的 `ehci_qh`，它的 `qtd_list` 串着 K 的 qTD；主控从 `periodic[]` 帧表走到 QH、qTD，把 `Active` 清 0。`scan_intr` 扫 `intr_qh_list`，用 `qtd->urb` 找回 K。
* xHCI：`urb_priv` 的 `td[0]` 记着 K 和它在传输环上的首尾 TRB，并挂在 `ring->td_list` 上；主控完成后在事件环写一条带 TRB 地址的 Transfer Event，`handle_tx_event` 按地址在 `td_list` 里找到 td，再 `td->urb` 找回 K。
* 和 dwc2 的区别：dwc2 的进度在软件里（工单 → `offsetof` → 记录 → `urb`），这三种主控的进度在描述符里，由主控自己沿链表或环往下走。软件队列只剩 giveback 的 BH 链表（EHCI / xHCI，URB 用 `urb_list` 挂在 `hcd->high_prio_bh`）和 Hub 事件的 `usb_hub_wq`（`hub->events` 嵌在 `struct usb_hub` 里，和 dwc2 的记录一个思路）。

逐拍演示一拍只是一个快照，也看不出 CPU 和通道各自的节奏。所以接着是一张 dwc2 的“放大镜”，三层都按真实比例：

1. 两个键盘轮询周期（20 ms）：每 10 ms 里只有约 0.3 ms 有事务，CPU 花在 USB 上约 0.19 ms（单核约 2%，大头是 cpu0 中断里的忙等），其余时间四个核都在跑别的。
2. 放大其中一次事务（400 µs，按 125 µs 微帧画格）：kworker 写完寄存器就睡；SSPLIT 的 ACK 触发 IRQ 9，cpu0 在中断里等到微帧 n+2 发 CSPLIT；TT 同时在全速总线上问键盘；CSPLIT 的 NAK 再触发 IRQ 9 排工单，system_wq 的 kworker 来取结果、放开通道。
3. 放大交接的几微秒：`dwc2_interrupt_rx_start` 依次写 HCINT、HCINTMSK、HCSPLT、HCDMA、HCTSIZ、HAINTMSK，最后写 HCCHAR 的 CHENA，然后放锁返回。

每层都有一行“接力棒”，画通道 6 此刻归谁：空闲、CPU 拿着、硬件拿着、已停等 CPU 来取、CPU 拿着不放（中断里忙等）。拿着棒的一方才能动通道：CPU 写完 CHENA 就不再碰通道 6 的寄存器，直到 CHHLTD 引发 IRQ 9。图中时长按代码和 USB 规范估算，没有实测。

放大镜下面是泳道时间线。泳道时间线的纵轴是 cpu0–cpu3、通道 0 / 6 / 7、高速总线（主机 ↔ Hub）和全速总线（Hub TT ↔ 键盘），横轴取五个窗口：空闲轮询、通道 7 问 Hub、下一圈、按键、控制传输。从图上能看出：

* 通道和 TT 在总线上跑的时候，CPU 在做别的事。两边只在两点交汇：写寄存器（CPU 启动通道，写完就走）和中断（通道停下，IRQ 9 落在 cpu0）。
* split 的 ACK → CSPLIT 在中断里忙等两个微帧（`dwc2_wait_frame_delta`），不经调度器。NAK 和完成则要排工单，由 scheduler 稍后放到空闲 CPU 的 kworker 上处理。
* `dwc2_irq` 先屏蔽通道的 HAINTMSK 位，下一次写通道时才打开，所以一次事务只产生一个工单。
* 例外是同步传输。控制传输（通道 0：枚举、Hub 端口 `GET_STATUS` 等）从不打开 HAINTMSK，`channel_xfer()` 写完 CHENA 后原地读 HCINT，NAK 时 `udelay(100)` 重发，SETUP、数据、状态三个阶段由调用它的线程（比如 Hub kworker）一路空转到底；第五个窗口画的就是这种情况，同一时间通道 6 的键盘轮询照样走中断。同步批量传输（`dwc2_usb_bulk`）和 usbnet 发包（`dwc2_cdc_xmit`，持着 `usb_lock`）也是这样等的。

xHCI 还画了 Command Ring 上的命令：Enable Slot、Address Device、Configure Endpoint、Stop Endpoint、Set TR Dequeue、Disable Slot。图下面有两张表：URB 各字段一生的变化，以及四种主控 HCD 那一侧的对照（`python3 tools/hcd_urb_token_svg.py` 生成）：

![URB 令牌在 dwc2 / OHCI / EHCI / xHCI 上怎么变](images/hcd-urb-token.svg)

`QEMU_MON_PORT=n` 换端口，`QEMU_USB_HOTPLUG=0` 恢复原来的 `-monitor none`、无 Hub 命令行
（`tools/qemu_usbkbd_run.py` 用的就是这个，它自己挂 Hub）。

**把 Mac 上的真实插拔转给 QEMU**：`tools/qemu_usb_host_watch.py` 每秒读一次 `ioreg -p IOUSB`，
Mac 上新插的设备就 `device_add usb-host,vendorid=…,productid=…,bus=usb-bus.0,port=1.N,id=h<locationID>`
挂到 hub0 的空口上，拔掉就 `device_del`，xv6 的 ch7 看到的是真的连接 / 断开。默认只转发启动后才插上的设备
（Mac 自己的键盘、接 Pi 的 CP2102 串口不会被抢走），`--match VID:PID` 连已经插着的也转；Hub 本身不转，
它后面的设备照转；QEMU 重启后会重新挂上。VS Code 的两个调试配置用组合任务
“xv6: QEMU GDB server + host USB hotplug”，在 `make qemu-gdb` 旁边带 `--exit-with-qemu` 跑它。

```bash
python3 tools/qemu_usb_host_watch.py --list               # Mac 上的 USB 设备
python3 tools/qemu_usb_host_watch.py --match 046d:c534    # 连已插着的罗技接收器一起转
```

限制在 macOS：usb-host 靠 libusb 从系统手里拿设备。2026-12-16 用罗技接收器试（普通用户跑 QEMU）：xv6 收到
`hub IRQ change=2 connected=0->2; reprobe`，经 hub0 口 1 全速枚举出 `vid=46d pid=c534`，拔出是 `2->0`、
`no supported USB child`；但 QEMU 报 `libusb_detach_kernel_driver: -3 [ACCESS]`，macOS 的 HID 驱动不放手，
`SET_CONFIGURATION` 被 STALL（`HID SET_CONFIG 1 failed`）。键盘、鼠标、接收器这类 HID 设备要用 root 跑 QEMU
（libusb 才能卸掉 HID 驱动，这期间 Mac 自己用不了它）；串口、U 盘这类非 HID 设备一般普通用户就行。
最好用一个备用键盘 / 鼠标：转发脚本只转启动后才插上的设备，Mac 原来的不受影响。只让 QEMU 走 sudo（构建仍是普通用户）：

```bash
make qemu-gdb QEMU="sudo qemu-system-aarch64"
```

然后在 VS Code 里启动调试：`start-qemu-gdb.zsh` 发现 25501 已在监听就复用这个 QEMU（用 bind 探测；
普通用户的 lsof 看不到 root 进程的端口），插拔转发照常连 4444。

![QEMU 热插拔时序](images/usbkbd-hotplug.svg)

（图由 `python3 tools/rpi3_usbkbd_hotplug_svg.py` 生成，再 `rsvg-convert` 出 PNG。）

2026-12-15 结果（QEMU 11.0.0，日志 [logs/qemu-usbkbd-hotplug.log](logs/qemu-usbkbd-hotplug.log)）：

| 事件 | 日志里看到的 |
| --- | --- |
| 插入 | ch7 中断端点完成 `hcint=3`，状态位图 `change=2`（bit1 = 口 1）→ `GET_STATUS` 口 1 = `01 01 01 00`（连接 + C_CONNECTION）→ `connected=0->2; reprobe` |
| 重新枚举 | `dwc2_init` 整棵树重来：根口复位 → Hub 地址 1 → 口 1 `SET_FEATURE(PORT_RESET)` → `03 01 13 00` → 清 C_CONNECTION/C_RESET → 键盘 split 枚举、地址 2 → `usbkbd_probe` |
| 打字 | `echo hotplug-ok` 正常输出 |
| 拔出 | 同样由 ch7 报 `change=2` → `connected=2->0` → `input: … event0 disconnected` → 再次 reprobe（这时口 1 空） |
| 再插入 | 与第一次相同，键盘再次可用 |

注意两点：

- **检测是事件驱动的**（ch7 上的 Hub 状态变化中断 URB，空闲时不轮询 `GET_STATUS`），但**处理是整棵树重建**：
  `dwc2_hub_event_worker` 先关 `HAINTMSK`、注销子设备、停全部通道，再调用 `dwc2_init()` 从根口重新枚举。
  Linux 只会对变化的那个口做 `hub_port_connect()`。
- QEMU 不模拟 TT 的握手，split 事务直接得到数据（`HCINT=3`）或 NAK；真机上的 SSPLIT/CSPLIT 时序要看 3B+ 日志。

### 热插拔（3B+ 真机插入罗技接收器）

2026-12-16，系统运行中把罗技 Unifying 接收器（46d:c534，全速，一个键盘接口 + 一个鼠标接口）
插进第一级 Hub（424:2514）的口 3。串口日志 [logs/pi3bplus-hotplug-logitech.log](logs/pi3bplus-hotplug-logitech.log)：

> 同一次插拔按 DWC2 的 8 个通道逐个拆开来看，包括每一步的寄存器值、每个通道在内存里对应的队列，以及逐步动画，见 [usb-hotplug-channels.md](usb-hotplug-channels.md)。

| 行 | 日志 | 含义 |
| --- | --- | --- |
| 1 | `hub IRQ change=8 connected=2->a; reprobe` | ch7 收到 Hub 状态变化端点的报告：位图 `0x08` = bit 3 = 口 3 有变化；连接位图从 `0b0010`（只有口 1 的嵌套 Hub）变成 `0b1010`（口 1 + 口 3） |
| 2–15 | `firmware USB HCD power on` … `nested hub=2 port=1 child … 424:7800 addr=8` | 整棵树重建：根口上电复位 → 第一级 Hub → 口 1 的嵌套 Hub（高速，`status=503`）→ 其口 1 的 LAN7800。**插一次 USB 设备，以太网也被重新初始化** |
| 17–19 | `hub port 3 status=101 change=1` → `after-reset status=103 speed=full` | 口 3：连接 + C_CONNECTION → `PORT_RESET` 后使能，全速（bit 9 低速、bit 10 高速都为 0） |
| 20–33 | `ch0 SSPLIT ACK … CSPLIT complete addr=0` | 地址 0 上的设备描述符读取。全速设备挂在高速 Hub 下，控制传输全部走 split：`hcsplt=8000c083` = SpltEna、XactPos=ALL、HubAddr 1、PrtAddr 3；TT 对 SSPLIT 回 ACK（`hcint=0x22` = ACK + CHHLTD），CSPLIT 带回数据（`0x21`/`0x23`，含 XFERCOMPL） |
| 34 | `hub port=3 child class=0 vid=46d pid=c534 mps=8` | 读到设备描述符，类在接口里定义 |
| 35–88 | `addr=4` 的一串 split 事务 | 地址分配为 4 之后的控制传输：读设备/配置描述符、SET_CONFIGURATION、键盘接口的初始化请求 |
| 89–93 | `registered as event0` … `IRQ-driven boot keyboard ready ep=1 mps=8 interval=8` | 接口 0 由内置的 usbkbd 绑定，ch6 开始轮询（这个接收器的 bInterval 是 8，之前的键盘是 10） |
| 94, 96–97, 104 | `HID boot mouse intf 1 handed to usb bus` → `request_module: loading /lib/modules/usbmouse.ko` → `module: loaded usbhid-mouse` | 接口 1 没有内置驱动，`device_register()` 按 MODALIAS `usb:c03s01p02` 调 `request_module()`，kmod 工作队列从根文件系统读 `.ko` 并重定位，`usb_register_driver()` 的绑定扫描再把这个接口交给它。这就是 Linux 里“uevent → udev/mdev → modprobe”那条链，在 xv6 里折叠进内核完成 |
| 102–103 | `channel 0 error intr=a` / `control status failed req=10 addr=4` | usbmouse 发的 `SET_IDLE`（bRequest 0x0A = 10）在状态阶段（`hcchar` EPDIR=IN，`hctsiz` DATA1、0 字节）被设备 **STALL**（`intr=0xa` = CHHLTD + STALL）。SET_IDLE 对鼠标是可选请求，设备用 STALL 表示不支持；`usbmouse_probe()` 不检查它的返回值，probe 照常完成。无害 |
| 105–106 | `hub ch7 scheduler alive` / `first IRQ hcint=12` | 新一代的 ch7 重新挂上 Hub 状态端点，`0x12` = NAK + CHHLTD，即“目前没有变化” |
| 107–118 | `dwc2 ch6 final … int=0` | 诊断打印，最多 12 行（`interrupt_rx_irq_logs`）。`int=0` 是因为快速路径已清掉 HCINT，不是错误 |

结论与限制：

- **真机插拔都已验证**：ch7 的事件驱动检测、整树重建、键盘接口绑定、鼠标 `.ko` 自动加载都正常。
  拔出日志 [logs/pi3bplus-hotplug-logitech-unplug.log](logs/pi3bplus-hotplug-logitech-unplug.log)：
  `change=8 connected=a->2; reprobe` → `input: USB HID Boot Keyboard event0 disconnected` → 整树重建 →
  口 3、口 4 都是 `status=100` → `no supported USB child` → ch7 重新布防。
- **鼠标接口的 probe 没有走完**：SET_IDLE 被 STALL 之后，日志里没有 `input: USB HID Boot Mouse registered as event1`，
  也没有 `usbmouse: … ready`，拔出时也没有鼠标的 disconnected。SET_IDLE 的 STALL 不是原因（probe 不看它的返回值）：
  当时 rpi3-lock 的 `module.c` 还没有 rpi3-VideoCore 上 5bcc6fd 的 `.ko` 重定位修复（ADR_PREL_PG_HI21 页掩码、immhi 掩码、
  ADD_ABS_LO12_NC 掩码），usbmouse.ko 里的字符串指针被重定位成 NULL，`input_register_device()` 拒绝注册；
  QEMU 里 `device_add usb-mouse` 复现了同样的现象，拔掉再插还会在模块代码里 panic（ESR EC=0）。
  **5bcc6fd 现已移植到 rpi3-lock**：QEMU 里鼠标插入 → `registered as event0` → 收到移动，拔出 / 再插不再 panic，
  键盘和鼠标插在 hub0 的不同口上同时可用（`dwc2_publish_hid()` 每个口都发布，不再只取第一个 HID 设备）。
  真机要换上新内核再插一次确认。
- ch7 只监视**第一级** Hub 的状态端点。嵌套 Hub（第二级 424:2514）只在枚举时扫描一次，没有监视它的状态端点，所以插拔它下面的口**不会被检测到**，要等下一次别的拓扑变化或重启。
- 每次插拔都会 `usbnet_detach()` 并重建 LAN7800，正在进行的网络连接会断。

传输总图和逐步演示（同一次插拔，按代码和上面两份日志画；默认构建没打接收器返回的字节，图里画成 `??`）：

![鼠标接收器热插拔：每次传输、阶段、事务](images/usbmouse-hotplug-flow.svg)

[images/usbmouse-hotplug-anim.svg](images/usbmouse-hotplug-anim.svg)：在浏览器里直接打开这个 SVG，
步骤 0–7 每步一块可点的面板（重来 / 上一步 / 下一步 / 自动）：DWC2 寄存器值、Hub 口 3 与接收器内部状态、
线上的每个包（SSPLIT / 全速线 / CSPLIT 三段，字段 + D+/D− J/K 波形）。

```bash
python3 tools/usbmouse_hotplug_flow_svg.py   # images/usbmouse-hotplug-flow.svg
python3 tools/usbmouse_hotplug_anim.py       # images/usbmouse-hotplug-anim.svg（顶部嵌入上面的总图）
```

### 插 USB Wi-Fi：寄存器读错、整板重启（6276a4d 修复）

3B+ 上插 MT7601U 网卡有两种现象：

* 开机后再插：probe 报 `ASIC mismatch asic=1b mac=1b`；
* 开机前插着：probe 正常，但连接时一直 `channel switch to N failed`，板子还会反复复位。

两者是同一个原因：`mt7601u_read32()` 把栈上的 `uint8 data[4]` 交给 dwc2，`control()` 直接对它 DMA，地址是
`0xC0000000 | V2P(data)`。

* 开机栈 `stack0` 在线性映射里，`V2P` 正确，所以 probe 能读对。
* kworker 和进程的内核栈在 `KSTACK` 区（MAXVA 附近），`V2P` 算出来是 `0x3f_ffff_xxxx`，截成 32 位后变成
  SDRAM `0x3FFF_xxxx`，也就是 1 GiB 顶端 VideoCore 的内存。
* 结果是 `data[]` 留着栈上的旧值，设备回的 4 字节却写进了 VideoCore 的内存。

6276a4d 让 `control()` 遇到这种缓冲区时改走静态对齐的 `ctrl_bounce`。tiny210 的 EHCI 一直是这样中转的，所以那边从没出过问题。
重启这一点是推断，修复后的真机效果还没验证（`python3 tools/rpi3_dwc2_stack_dma_svg.py` 生成）：

![栈上缓冲区被 DMA 到 VideoCore 的内存](images/dwc2-stack-dma.svg)

## 图和动画的重新生成

```bash
python3 tools/rpi3_usbkbd_svg.py
for f in usbkbd-comm-steps usbkbd-overview; do
  rsvg-convert -z 1.5 doc/readme/rpi3/images/$f.svg -o doc/readme/rpi3/images/$f.png; done
manim -qh --media_dir build/manim tools/manim/rpi3_usbkbd_anim.py UsbKbdRpi3
cp build/manim/videos/rpi3_usbkbd_anim/1080p60/UsbKbdRpi3.mp4 doc/readme/rpi3/videos/usbkbd-flow.mp4
python3 tools/rpi3_usbkbd_reg_steps.py      # images/usbkbd-reg-steps.svg + usbkbd-reg-steps.html
python3 tools/rpi3_usbkbd_comm_steps_anim.py  # images/usbkbd-comm-steps-anim.svg + usbkbd-comm-steps-anim.html（顶部嵌 usbkbd-comm.svg）
manim -qh --media_dir build/manim tools/manim/rpi3_usbkbd_comm_anim.py UsbKbdComm
cp build/manim/videos/rpi3_usbkbd_comm_anim/1080p60/UsbKbdComm.mp4 doc/readme/rpi3/videos/usbkbd-comm.mp4
manim -qh --media_dir build/manim tools/manim/rpi3_dwc2_cpu_channel_anim.py Dwc2CpuChannel
cp build/manim/videos/rpi3_dwc2_cpu_channel_anim/1080p60/Dwc2CpuChannel.mp4 doc/readme/rpi3/videos/dwc2-cpu-channel.mp4
```

SVG 里的日志行是从 `logs/qemu-usbkbd-trace2.log` 按正则抽取的，重新跑 QEMU 后再生成即可同步。

## 当前边界

* 通道 6 一次只服务一个中断端点，多个 HID 接口轮流用；轮询周期最小 10 ms（workqueue jiffy），不按 1 ms 精度。
* 热插拔由通道 7 的 Hub 状态端点触发，但拓扑变化时整棵 DWC2 树拆掉重新枚举（`dwc2_hub_event_worker`），不是逐口增删；只监视第一级 Hub，嵌套 Hub 下的口插拔检测不到。
* 只用 boot 协议（8 字节固定格式），不解析 HID report descriptor；没有 LED（Caps Lock 灯）输出报告。
* QEMU 不模拟 split 的 ACK/NYET，`dwc2_interrupt_rx_irq_fast` 的路径只能在真机上验证（3B+ 上已验证，见上节）。

![步骤 0–9](images/usbkbd-comm-steps.png)
