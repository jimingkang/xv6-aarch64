# Tiny210 DRM/KMS：硬件连接、软件架构与调用链

本文说明 Tiny210（Samsung S5PV210）上的 DRM/KMS 实现。它从 rpi3-VideoCore
分支（da8860e）移植过来，后端换成 S5PV210 的 FIMD 显示控制器。用户态 ABI
（`/dev/dri/card0`、ioctl 编号和结构体）与 Pi 上一致，同一个 `drmtest` 两边都能跑。

FIMD 寄存器、面板时序和 `/dev/fb0` 的细节见 [lcd.md](lcd.md)。本文只讲 DRM 这一层，
以及它和 fbdev、win32k 的关系。

目录：

1. [硬件连接](#1-硬件连接)
2. [软件架构](#2-软件架构)
3. [数据结构与对象](#3-数据结构与对象)
4. [函数调用链](#4-函数调用链)
5. [与 rpi3-VideoCore 的差异](#5-与-rpi3-videocore-的差异)
6. [文件清单](#6-文件清单)
7. [验证情况](#7-验证情况)
8. [故障定位](#8-故障定位)
9. [桌面：win32 栈与 explorer](#9-桌面win32-栈与-explorer)

---

## 1. 硬件连接

### 1.1 显示通路

```mermaid
flowchart LR
  subgraph SoC["S5PV210"]
    CPU["Cortex-A8<br/>drmtest / win32k / fbcon"]
    FIMD["FIMD 0xF8000000<br/>Window 0, XRGB8888"]
    VIC2["VIC2 0xF2200000<br/>bit 1 = LCD[1] VSYNC"]
    CLK["CMU<br/>HCLK_DSYS 166.75 MHz"]
    GPIO["GPF0..GPF3<br/>function 2 = LCD"]
    DC["DISPLAY_CONTROL<br/>0xE0107008 = 2 (RGB)"]
  end
  DDR["DDR2<br/>slot 0: 0x28000000<br/>slot 1: 0x28200000"]
  PANEL["RGB 并口 LCD<br/>S70 800x480（默认）"]

  CPU -->|"CPU 写像素"| DDR
  DDR -->|"FIMD 总线主控读取"| FIMD
  CLK -->|"CLKVAL 分频 → VCLK"| FIMD
  FIMD -->|"帧中断"| VIC2
  VIC2 -->|"IRQ 65"| CPU
  FIMD --> DC --> GPIO -->|"VD[23:0] HSYNC VSYNC VDEN VCLK"| PANEL
```

FIMD 自己作为总线主控周期性读取 DDR，不使用通用 DMA 控制器。CPU 只需要把
像素写进扫描槽，再把槽的物理地址写进 window 0 的地址寄存器。

整块板子的显示相关硬件，以及它们和 Cortex-A8 的连接（总线、IRQ、DMA、GPIO、I²C）：

![显示驱动硬件连接：Cortex-A8、AXI/AHB 总线、DMC0 与 DDR2、FIMD、S70 面板、I²C 触摸、GPIO、VIC 中断、EHCI](images/display-hw.svg)

- **CPU 只写寄存器和内存**：win32k/drmtest 用 CPU 往 DDR 里不在屏上的 slot 写像素，
  再通过 APB 写 FIMD 寄存器（VIDW00ADD0B0 等）。CPU 不参与扫描输出。
- **FIMD 自己做 DMA**：它是总线主设备，按 VCLK 节奏经 DMC0 从 DDR 读一帧，
  再经 VD[23:0]/HSYNC/VSYNC/VDEN/VCLK（GPF0..3，功能 2）送到面板。
- **IRQ**：FIMD 的帧中断是 VIC 的 IRQ 65（vblank 事件和翻页完成就是靠它），
  EHCI 是 IRQ 55（鼠标报告）。
- **GPIO**：GPF0..3 切到功能 2，FIMD 的 RGB 信号才能出到引脚（s3c-fb 探测时设置）。
- **没有用到的（图中虚线）**：I²C（触摸屏可能接在这上面，本移植没有 I²C 驱动）、
  背光（由底板或模组控制，内核没有驱动）、通用 DMA PL330、FIMD window 1–3。
  KMS 只负责扫描输出，这些都不归它管。

### 1.2 引脚

`fb_setup_gpio()`（`mach-s5pv210/devices.c`）把下面这些引脚设成 function 2（LCD），
关闭内部上下拉，驱动强度设为最大：

| GPIO | 信号（S5PV210 手册） | 说明 |
|---|---|---|
| GPF0[0] | LCD_HSYNC | 行同步 |
| GPF0[1] | LCD_VSYNC | 场同步；帧中断就以它为参考 |
| GPF0[2] | LCD_VDEN | 数据有效（DE） |
| GPF0[3] | LCD_VCLK | 像素时钟（BSP 默认反相，`LCD_VCLK_INVERT=1`） |
| GPF0[7:4] | LCD_VD[3:0] | 蓝色低位 |
| GPF1[7:0] | LCD_VD[11:4] | 蓝色高位 + 绿色低位 |
| GPF2[7:0] | LCD_VD[19:12] | 绿色高位 + 红色低位 |
| GPF3[3:0] | LCD_VD[23:20] | 红色高位 |

24 位输出时 VD[23:16] 是 R、VD[15:8] 是 G、VD[7:0] 是 B，正好对应内存里的
XRGB8888（`0x00RRGGBB`）。`DISPLAY_CONTROL[1:0] = 2` 把 FIMD 输出路由到 RGB
引脚；`CLK_GATE_IP1` bit 0 打开 FIMD 的时钟门控。

底板 LCD 座子的引脚定义、面板的供电和背光由 FriendlyARM 的底板和面板决定，
内核没有管理背光（没有 PWM 或一线背光驱动）。这部分没有对照实物核实过。

### 1.3 时钟与时序

s3c-fb 按面板表和 HCLK_DSYS 计算分频：

```text
htotal = xres + hfp + hbp + hsw        S70: 800 + 80 + 36 + 10 = 926
vtotal = yres + vfp + vbp + vsw        S70: 480 + 22 + 15 + 8  = 525
want   = htotal * vtotal * 60          S70: 29.17 MHz
CLKVAL = ceil(166.75 MHz / want) - 1   S70: 5
VCLK   = 166.75 MHz / (CLKVAL + 1)     S70: 27.79 MHz → 约 57 Hz 刷新
```

DRM 报告的模式就是这组数值：`clock` 是实际的 VCLK（kHz），`vrefresh` 由
VCLK / (htotal × vtotal) 算出，所以会是 57 而不是 60。`hsync_start = xres + hfp`、
`hsync_end = hsync_start + hsw`、`htotal = hsync_end + hbp`，垂直方向同理。

### 1.4 内存布局

| 区域 | 实板地址 | QEMU 地址 | 用途 |
|---|---|---|---|
| win32k surface arena | 0x27000000，16 MiB | 0x47000000 | 窗口表面和影子缓冲。段属性是 Normal（TEX=1，C=B=0，不可缓存），而且板上 D-cache 本来就是关的（只开 I-cache），所以这块内存同样不经过 cache |
| 帧缓冲保留区 | 0x28000000，4 MiB | 0x48000000 | 不可缓存，s3c-fb 的 MEM 资源 1 |
| └ slot 0 | 0x28000000 | 0x48000000 | fbcon 画字的缓冲，`/dev/fb0` 的起点 |
| └ slot 1 | 0x28200000 | 0x48200000 | KMS 第二个扫描槽 |
| FIMD 寄存器 | 0xF8000000 | 0x48400000（普通内存冒充） | s3c-fb 的 MEM 资源 0 |

每个槽从 1 MiB 边界开始、占整数个 MiB，原因是 ARM32 端口的用户 `mmap` 只能
映射 1 MiB section（`remap_pfn_range()` 要求物理地址和长度都按 1 MiB 对齐）。
800×480×4 = 1.5 MiB，所以两个槽分别在 +0 和 +2 MiB，第二个槽的结尾在
+3.5 MiB，没有超出 4 MiB。

`/dev/fb0` 的平移（`FBIOPAN_DISPLAY`，yoffset = yres）用的是 +1.5 MiB 处的第二帧，
和 slot 1 有重叠。两者不应同时使用（见 2.4 节）。

### 1.5 FIMD 寄存器（KMS 用到的部分）

| 寄存器 | 偏移 | 由谁写 | 作用 |
|---|---|---|---|
| VIDCON0/1、VIDTCON0..2、WINCON0、VIDOSD0A..C、VIDW00ADD2 | 0x000–0x100 | s3c-fb 的 probe | 时序、极性、像素格式、窗口大小、行宽（只写一次） |
| VIDW00ADD0B0 | 0x0A0 | `s3c_fb_set_scanout()` | window 0 起始物理地址（有影子寄存器，VSYNC 时生效） |
| VIDW00ADD1B0 | 0x0D0 | `s3c_fb_set_scanout()` | 结束地址 = 起始 + xres×yres×4 |
| SHADOWCON | 0x034 | `s3c_fb_set_scanout()` | bit 0：通道 0 使能 |
| VIDINTCON0 | 0x130 | `fimd_kms_init()` | INTEN(bit 0)、INTFRMEN(bit 12)、FRAMESEL0 = VSYNC(bits 16:15 = 01) |
| VIDINTCON1 | 0x134 | `fimd_irq()` | INTFRMPND(bit 1)，写 1 清除 |
| WINCON4、VIDOSD4C、W4KEYCON0/1、WIN4MAP、BLENDCON | 0x030、0x088、0x158、0x190、0x260 | `fimd_cursor_init()` | 光标平面 = window 4：BPPMODE 0xD（A-R8-G8-B8）、BLD_PIX + ALPHA_SEL（逐像素 alpha）、4-word burst；ALPHA0 = 0、ALPHA1 = 0xFFF；关色键和色表；8 位 alpha |
| VIDOSD4A/B、VIDW04ADD0B0/ADD1B0/ADD2 | 0x080、0x084、0x0C0、0x0F0、0x110 | `fimd_cursor_move()` | 光标窗口位置（含右下角）、缓冲起止地址、OFFSIZE/PAGEWIDTH；写之前置 SHADOWCON bit 14（window 4 保护），写完清除，VSYNC 时一起生效 |
| SHADOWCON bit 4 + WINCON4 bit 0 | 0x034、0x030 | `fimd_cursor_move()` / `fimd_cursor_off()` | window 4 通道和窗口的开关 |

中断线和 VIDINTCON 的取值参照 Linux s3c-fb 和 mach-s5pv210 的定义（`IRQ_LCD1`
= VIC2(1) 是 VSYNC 线，`s3c_fb_irq()` 清 `VIDINTCON1_INT_FRAME`）。实板上已确认帧中断工作（见第 7 节）。

window 4 的偏移和位按 Linux `regs-fb-v4.h`（s5pv210 变体）写的，**还没在实板上验证**。
光标缓冲放在最后一个扫描槽之后（实板 0x28200000 + 1.5 MiB 向上取整到 4 KiB = 0x28377000），
大小 (64+8)×64×4 字节；图像从第 4 列开始，左右各留 4 列透明边。这样窗口宽度总能
凑成 4 的倍数（4-word burst 的要求），在屏幕右边缘被裁剪时多出来的列取自透明边。
QEMU 替身的“寄存器”只是内存，只显示 window 0，所以 `s3c_fb_hw.emulated` 为 1 时不启用
光标平面，win32k 改画软件光标。

---

先按 DRM 的五个对象看：每列一个对象，上面是 Linux DRM 里的定义，下面是它在 Tiny210 上落到的硬件和内存、
实板 drmtest 日志里的 id，以及 rpi3 上的对应物：

![DRM 五个对象在 Tiny210 上：Framebuffer = slot 0/1（fb 256/257），Plane = FIMD window 0（主）/ window 4（光标）/ window 1–3 未用，CRTC = 混合器 + 时序发生器（crtc 1，IRQ 65 vblank），Encoder = FIMD RGB 并口输出级（encoder 3），Connector = S70 DPI 面板（connector 2，type 17）](images/drm-objects.svg)

再反过来，按 FIMD 的各个硬件功能看它们分别服务 KMS 里的哪个对象：

![FIMD 硬件功能与 KMS 对象的对应：时序发生器=CRTC，Window 0=主平面，Window 4=光标平面，影子寄存器+VSYNC=原子翻页，帧中断=vblank 事件，RGB 输出=encoder/connector](images/fimd-kms.svg)

- **CRTC = 时序发生器**：VIDTCON0..2 和 VCLK 分频决定 800×480 的扫描时序，
  这几个寄存器由 s3c-fb 在 probe 时写一次；SETCRTC 只检查请求的模式是不是面板这一个，
  再把 fb 放上屏（`kms_set_crtc()`），不改时序。
- **主平面 = Window 0**：framebuffer 只是 DDR 里的一个 slot，
  把它“挂到平面上”就是把它的物理地址写进 VIDW00ADD0B0/ADD1B0。
- **翻页 = 影子寄存器**：新地址先写进影子寄存器，到 VSYNC 才锁存，
  所以 PAGE_FLIP 不会撕裂，也不用 CPU 拷贝。
- **vblank 事件 = 帧中断**：IRQ 65 到来时，drm_simple_kms 发 vblank 计数和翻页完成事件。
- **光标平面 = Window 4**：它有自己的地址和位置寄存器，靠每像素 alpha 混合叠在 window 0 上面。
  移动光标只需改 VIDOSD4A/B，不用重绘画面。
- **encoder/connector = RGB 并口输出 + S70 面板**：它们是固定的，只上报一个模式。

## 2. 软件架构

下图把显示和输入的通信逻辑画在一起，风格和 rpi3 的 imx219 / drm-kms 架构图一样：

- 横向泳道从上到下是用户空间、系统调用与字符设备、win32k、DRM 核心、驱动、硬件；
- 边上的圆圈是步骤号，边上方写传什么，边下方（紫色等宽）写函数调用；
- 右侧是 DDR 里的 GUI arena 和帧缓冲保留区；
- 底部是每一步的函数调用链。

![Tiny210 显示通信逻辑：drmtest / win32 应用 → win32k → drm_simple_kms → exynos FIMD → S70，USB 鼠标 → window 4 光标](images/display-comm.svg)

几条主线：

- ⓪ 启动时 s3c-fb 先点亮 FIMD（`fbcon` 画在 slot 0），exynos-drm 再把它包成 card0。
- ①② drmtest 是用户态 master，把 slot mmap 进来自己画，然后 PAGE_FLIP。
- ③–⑧ win32 应用走另一条路，自己从不碰显存：
  - ③–⑤ 它们只发 GDI 批处理，由 win32k 在 GUI arena 里画好并合成到 shadow；
  - ⑥ present_fn 把改动区拷进后台 slot；
  - ⑦ commit 写影子寄存器；
  - ⑧ VSYNC 锁存，同时帧中断唤醒等待的 flip。
- ⑨⑩ 鼠标报告从 EHCI 经 input core 到 win32k，光标只改 window 4 的位置寄存器，不重画画面。
- 同一时间只有一个 master：win32k 和 drmtest 不能同时占用 card0。
- 板上 D-cache 是关的（只开了 I-cache），所以 arena 和 slot 都不经过 cache。

显示输出部分单独放大成下图，风格和 rpi3 imx219 显示细节图的右栏一样。它画了三样东西：

- 一帧 win32 画面经过的 5 块内存加光标缓冲，以及每一块谁写、谁读；
- FIMD window 0 和 window 4 的寄存器实际值，以及影子寄存器与活动寄存器的区别；
- 从扫描到 S70 面板的流水线。

![Tiny210 显示输出细节：像素缓冲链 batch → back → surf → shadow → KMS slot、FIMD window 0 / 4 寄存器、扫描流水线](images/display-out.svg)

### 2.1 分层

```mermaid
flowchart TB
  subgraph USER["用户态"]
    DRMTEST["drmtest<br/>open / ioctl / mmap"]
    WINDEMO["explorer / notepad / calc / cmd / taskmgr / windemo<br/>user32（win32.c）→ SYS_win32k"]
    FBTEST["fbtest<br/>/dev/fb0"]
  end

  subgraph CORE["DRM 核心（与平台无关）"]
    DRV["drm_drv.c<br/>/dev/dri/card0 字符设备，转发 open/ioctl/mmap/release"]
    SKMS["drm_simple_kms.c<br/>GEM dumb、FB、CRTC/encoder/connector<br/>唯一 master、vblank、drm_client_*"]
  end

  subgraph CLIENTS["内核客户端"]
    W32K["win32k.c<br/>ensure_display / compose / present_fn"]
    FBCON["fbcon.c<br/>文本控制台（master 存在时暂停）"]
  end

  subgraph BACKEND["S5PV210 后端"]
    FIMDKMS["exynos_drm_fimd.c<br/>扫描槽、set_scanout、帧中断<br/>cursor_set / cursor_move（window 4）"]
    S3CFB["s3c-fb.c<br/>时序、window 0、/dev/fb0<br/>s3c_fb_get_hw / s3c_fb_set_scanout"]
  end

  subgraph ARCH["ARM32 公共代码"]
    IRQ["irq.c + irq-vic.c<br/>request_irq / generic_handle_irq"]
    TIME["time.c<br/>arm32_timer_tick（100 Hz）"]
    VM["vm.c<br/>remap_pfn_range（1 MiB section）"]
  end

  DRMTEST --> DRV --> SKMS
  WINDEMO --> W32K -->|"drm_client_*"| SKMS
  FBTEST --> S3CFB
  SKMS -->|"funcs->set_scanout()"| FIMDKMS
  FIMDKMS -->|"drm_simple_handle_vblank()"| SKMS
  FIMDKMS --> S3CFB
  FIMDKMS --> IRQ
  TIME -->|"drm_vblank_timer_tick()"| SKMS
  SKMS --> VM
  SKMS -->|"fbcon_pause()"| FBCON
```

各层职责：

| 层 | 文件 | 负责 | 不负责 |
|---|---|---|---|
| 字符设备 | `drm_drv.c` | 注册 major 6，把 open/ioctl/mmap/release 转给唯一的 `drm_device` | 任何策略 |
| KMS 核心 | `drm_simple_kms.c` | 对象模型、ioctl 参数检查、master 规则、提交串行化、vblank 计数和等待、内核客户端 | 寄存器 |
| FIMD 后端 | `exynos_drm_fimd.c` | 描述扫描槽和模式、切换扫描地址、帧中断 | 时序编程（由 s3c-fb 负责） |
| fbdev | `s3c-fb.c` | 上电时编程 FIMD 和面板，提供 `/dev/fb0` 和 fbcon 的缓冲，导出硬件信息 | 翻页策略 |

### 2.2 后端接口

后端只需要填一个 `struct drm_simple_display`，再实现一个回调：

```c
struct drm_simple_display_funcs {
  int (*set_scanout)(struct drm_simple_display *d, int slot);  // 不能睡眠
};
```

核心层在 `commit_locked()` 里先调用 `set_scanout(slot)`，再调用 `vblank_wait()`。
后端只需写地址寄存器，不需要关心等待和超时。换一块板子时，只要写一个新的后端文件。

### 2.3 vblank

```mermaid
stateDiagram-v2
  [*] --> IRQ: has_vblank_irq = 1（实板，request_irq(65) 成功）
  [*] --> Timer: has_vblank_irq = 0（QEMU，或 request_irq 失败）
  IRQ --> Timer: 连续 3 次等待超时（每次 100 ms）<br/>打印 "drm: no vblank interrupt"
  IRQ --> Timer: IRQ 65 触发了 16 次但 INTFRMPND 没置位<br/>free_irq，打印 "fires without INTFRMPND"
  Timer --> Timer: 每个 100 Hz tick 按 vrefresh 推进 vbl_count
```

- **IRQ 模式**：`fimd_irq()` 清挂起位，调用 `drm_simple_handle_vblank()`，计数加一并唤醒等待者。
- **定时器模式**：`drm_vblank_timer_tick()` 在 100 Hz 的定时器中断里运行，用自由运行计数器
  （PWM timer3 或 sun4i timer）按刷新率推进计数。每个 tick 最多推进一次，所以
  60 Hz 面板实际约 50 Hz 一帧（QEMU 里测得 20 ms）。
- 不管哪种模式，定时器钩子都会唤醒等待者，让它们检查是否超时，所以中断丢失时
  翻页也不会永久挂起。

### 2.4 显示所有权

```mermaid
flowchart LR
  FREE(["无 master<br/>屏上 slot 0<br/>fbcon 正常输出"])
  USERM(["用户 master<br/>drmtest 持有 card0"])
  KM(["内核 master<br/>win32k 有窗口"])

  FREE -->|"open(/dev/dri/card0)<br/>kms_open"| USERM
  USERM -->|"close → kms_postclose<br/>切回 slot 0"| FREE
  FREE -->|"第一个窗口<br/>drm_client_acquire"| KM
  KM -->|"最后一个窗口销毁<br/>drm_client_release，切回 slot 0"| FREE
```

规则：

- 同一时刻只有一个 master。win32k 有窗口时，`open(/dev/dri/card0)` 会失败；
  用户进程持有 card0 时，win32k 拿不到 KMS，`CreateWindow` 失败（和 rpi3 一样，不再退回
  直接写 `/dev/fb0`）。
- master 存在期间 fbcon 暂停。`fbcon_pause()` 是嵌套计数：`/dev/fb0` 的用户、
  DRM master（用户进程或 win32k）各暂停一次、各恢复一次，最后一个离开时 fbcon 清屏重画。
- 内核客户端释放时 `drm_client_release()` 还会关掉光标平面。
- master 释放时总是切回 slot 0，这是 fbcon 画字的缓冲。
- `/dev/fb0` 和 KMS 共用 `VIDW00ADD0B0`，同时使用时后写者生效。rpi3 上也是这样。

---

## 3. 数据结构与对象

### 3.1 KMS 对象

| 对象 | ID | 说明 |
|---|---|---|
| CRTC | 1 | FIMD window 0 的扫描输出，只有一个固定模式 |
| Connector | 2 | `DRM_MODE_CONNECTOR_DPI`（17），永远是 connected |
| Encoder | 3 | 只是占位，FIMD 直接输出 RGB |
| GEM dumb buffer | handle 1、2 | 分别对应 slot 0、slot 1，尺寸和位深必须等于面板模式 |
| Framebuffer | 0x100、0x101 | `ADDFB` 把 handle 包成 FB，ID = 0x100 + slot |

dumb buffer 不是动态分配的：`CREATE_DUMB` 只是按顺序把保留区里的槽交给调用者，
`MAP_DUMB` 返回的偏移是 `slot × buf_span`（实板上是 0 和 0x200000）。

### 3.2 结构体关系

```mermaid
classDiagram
  class simple_kms {
    spinlock lock
    sleeplock commit_lock
    drm_device drm
    drm_simple_display* disp
    drm_file* master
    drm_file user_file
    uint32 current_fb
    int kclient
    uint64 vbl_count
    uint64 vbl_ticks
    int vbl_timer
  }
  class drm_simple_display {
    width height pitch bpp
    nbuf
    buf_pa[2] buf_kva[2] buf_span
    drm_mode_modeinfo mode
    connector_type
    has_vblank_irq
    funcs
  }
  class fimd_kms {
    s3c_fb_hw* hw
    drm_simple_display disp
    frame_bytes
    spurious
  }
  class s3c_fb_hw {
    regs irq panel
    fb_pa fb_size pclk
  }
  class drm_file {
    drm_gem_object objects[2]
    drm_framebuffer framebuffers[2]
    object_count
  }
  simple_kms --> drm_simple_display : disp
  simple_kms --> drm_file : master
  fimd_kms *-- drm_simple_display
  fimd_kms --> s3c_fb_hw : hw
```

锁：

| 锁 | 类型 | 保护 |
|---|---|---|
| `kms.lock` | spinlock | `master`、`current_fb`、`kclient` |
| `kms.commit_lock` | sleeplock | 一次提交（写地址 + 等 vblank）；会睡眠，所以不能用 spinlock |
| `kms.vbl_lock` | spinlock | vblank 计数、tick 计数、等待者计数；中断上下文也会拿 |
| `wm`（win32k） | sleeplock | win32k 的窗口和显示状态；持有它时会调用 `drm_client_flip()` |

---

## 4. 函数调用链

### 4.1 启动与注册

```text
tiny210_main()                                         mach-s5pv210/setup.c
├─ s5pv210_register_devices()                          devices.c
│    └─ platform_device_register("s3c-fb")             资源：FIMD 寄存器、帧缓冲、IRQ 65
└─ do_initcalls()                                      arch/arm/initcall.c，按 (level, order) 排序
     ├─ [level 4] win32k_init()                        只初始化锁和工作队列，还不碰显示
     ├─ [level 6, order 1] s3c_fb_init()               fbdev/s3c-fb.c
     │    └─ platform_driver_register()
     │         └─ driver_register() → bind() → bus_probe()
     │              └─ s3c_fb_probe()
     │                   ├─ fb_setup_gpio()            GPF0..3 = LCD，DISPLAY_CONTROL = 2
     │                   ├─ clk_get_rate("hclk_dsys")  算 CLKVAL
     │                   ├─ 写 VIDCON/VIDTCON/WINCON0/VIDOSD/VIDW00ADD*，ENVID
     │                   ├─ color_bars()、fbcon_register()
     │                   ├─ hw = {regs, irq=65, panel, fb_pa, fb_size, pclk}; probed = 1
     │                   └─ register_framebuffer() → register_chrdev(FB=5)
     └─ [level 6, order 20] fimd_kms_init()            gpu/drm/exynos/exynos_drm_fimd.c
          ├─ s3c_fb_get_hw()                           s3c-fb 没 probe 就不注册 card0
          ├─ 填 drm_simple_display：两个槽、pitch、模式（fimd_fill_mode）
          ├─ request_irq(65, fimd_irq)                 → VIC2 bit 1 解除屏蔽
          ├─ VIDINTCON0 |= INTEN | INTFRMEN | FRAMESEL0_VSYNC
          └─ drm_simple_display_register()             gpu/drm/drm_simple_kms.c
               ├─ 检查槽按 1 MiB 对齐、span ≥ pitch × height
               ├─ vbl_timer = !has_vblank_irq
               └─ drm_dev_register() → register_chrdev(DRM=6, "dri/card0")

/init（用户态，arch/arm/init.c）
└─ mkdir("/dev/dri"); mknod("/dev/dri/card0", 6, 0)
```

串口上对应的日志：

```text
s3c-fb: S70 800x480, pixel clock 27791666 Hz (57 Hz refresh), fb 28000000
fb0: s3c-fb 800x480 32 bpp, 1536000 bytes at 28000000
drm: card0 exynos, 800x480@57 800x480, 2 scanout buffers, IRQ vblank
exynos-drm: FIMD S70, slots at 28000000 and 28200000, mode 800x480 clock 27791 kHz (...)
```

（实板数值按 1.3 节推算，尚未在实板上看到。）

### 4.2 打开 card0（成为 master）

```text
open("/dev/dri/card0", O_RDWR)
└─ sys_open()                                          kernel/sysfile.c
     └─ chrdev_open(f)                                 kernel/device.c，按 major 6 找 fops
          └─ drm_open_file(f)                          drm_drv.c
               └─ kms_open(dev, f)                     drm_simple_kms.c
                    ├─ kms.master 已存在 → return -1   （sys_open 会把 f 当普通文件丢弃，不调 release）
                    ├─ master = &kms.user_file
                    ├─ f->private_data = &kms.user_file
                    └─ fbcon_pause(1)
```

### 4.3 查询与创建对象（ioctl）

```text
ioctl(fd, DRM_IOCTL_*, arg)
└─ sys_ioctl() → chrdev_ioctl(f) → drm_ioctl_file(f) → kms_ioctl(dev, f, cmd, arg)
     ├─ VERSION        → kms_version()          name "exynos"，desc "S5PV210 FIMD window 0 KMS"
     ├─ GETRESOURCES   → kms_get_resources()    CRTC 1 / connector 2 / encoder 3，min=max=面板尺寸
     ├─ GETCONNECTOR   → kms_get_connector()    DPI，connected，1 个模式（disp->mode）
     ├─ GETCRTC        → kms_get_crtc()         current_fb + 模式
     ├─ CREATE_DUMB    → kms_create_dumb()      尺寸/bpp 必须等于面板；handle = slot + 1
     ├─ MAP_DUMB       → kms_map_dumb()         offset = slot × buf_span
     ├─ ADDFB          → kms_addfb()            pitch/bpp/depth 24 校验；fb_id = 0x100 + slot
     ├─ RMFB           → kms_rmfb()             屏上的 FB 不能删
     ├─ SETCRTC        → kms_set_crtc()         见 4.5
     ├─ PAGE_FLIP      → kms_page_flip()        见 4.5
     └─ WAIT_VBLANK    → kms_wait_vblank()      vblank_wait() + now_us()
```

所有参数都用 `either_copyin/either_copyout` 在用户空间和内核之间拷贝。

### 4.4 mmap 扫描槽

```text
mmap(0, size, PROT_READ|PROT_WRITE, MAP_SHARED, fd, map.offset)
└─ sys_mmap()                                          kernel/sysfile.c
     ├─ mmap_find_area()                               在 0x10000000–0x18000000 找空闲的 1 MiB 对齐窗口
     ├─ vma.vm_pgoff = offset / PGSIZE
     └─ chrdev_mmap(f, &vma) → drm_mmap_file() → kms_mmap()
          ├─ object_by_offset(file, vm_pgoff × PGSIZE) 找到对应的槽
          ├─ 长度 ≤ obj->size（buf_span）
          └─ remap_pfn_range(vma, vm_start, obj->paddr, size, prot)   arch/arm/vm.c
               └─ L1[va >> 20] = SECTION_USER(pa)      用户可访问的 1 MiB section
```

用户映射使用 section 属性（TEX=1，不可缓存），和内核对帧缓冲的映射一致，
FIMD 读到的就是 CPU 刚写的内容，不需要缓存维护。fork 时 `uvmcopy()` 会复制这些
L1 项，所以子进程共享同一块扫描内存。

### 4.5 modeset 与翻页

`SETCRTC` 和 `PAGE_FLIP` 最终都走 `kms_show_fb()`：

```text
kms_set_crtc()                          kms_page_flip()
├─ crtc_id 必须是 1，x = y = 0          ├─ crtc_id、flags（只允许 PAGE_FLIP_EVENT）检查
├─ mode 必须等于面板模式                └─ fb_by_id()
├─ fb_id == 0 → commit_locked(0)，current_fb = 0
└─ fb_by_id()                ┐
                             ▼
              kms_show_fb(fb, &seq)
              ├─ acquiresleep(&commit_lock)
              ├─ commit_locked(fb->obj->slot, &seq)
              │    ├─ disp->funcs->set_scanout(disp, slot)
              │    │    └─ fimd_set_scanout()                    exynos_drm_fimd.c
              │    │         └─ s3c_fb_set_scanout(buf_pa[slot])   s3c-fb.c
              │    │              ├─ VIDW00ADD0B0 = pa
              │    │              ├─ VIDW00ADD1B0 = pa + xres × yres × 4
              │    │              └─ SHADOWCON |= 1
              │    └─ vblank_wait(&seq)
              │         └─ while (vbl_count 没变 && 未超时) sleep(&vbl_count, &vbl_lock)
              ├─ current_fb = fb->id
              └─ releasesleep(&commit_lock)
              → PAGE_FLIP 把 seq 写回 flip.sequence
```

一次翻页的时序：

```mermaid
sequenceDiagram
  participant U as drmtest
  participant K as drm_simple_kms
  participant F as exynos_drm_fimd / s3c-fb
  participant H as FIMD 硬件
  participant I as VIC → fimd_irq

  U->>K: ioctl(PAGE_FLIP, fb 0x101)
  K->>K: acquiresleep(commit_lock)
  K->>F: set_scanout(slot 1)
  F->>H: VIDW00ADD0B0/ADD1B0 = slot 1（写进影子寄存器）
  K->>K: vblank_wait：sleep(&vbl_count)
  Note over H: 当前帧继续扫描 slot 0
  H->>H: VSYNC：影子寄存器生效，开始扫描 slot 1
  H->>I: 帧中断（IRQ 65）
  I->>H: VIDINTCON1 = INTFRMPND（清除）
  I->>K: drm_simple_handle_vblank：vbl_count++，wakeup
  K->>K: current_fb = 0x101，releasesleep
  K-->>U: 返回，flip.sequence = vbl_count
  Note over U: 现在可以安全地往 slot 0 画下一帧
```

已知的竞争：如果地址正好在 VSYNC 锁存之后、帧中断送达之前写入，新画面要再晚
一帧才生效，而本次等待已经在这个帧中断上返回了。这时调用者会以为已经切换。
要彻底解决，需要用 `SHADOWCON` 的 protect 位，或者在中断里读当前扫描地址确认，
目前都没做。

### 4.6 vblank 来源

```text
IRQ 模式（实板）：
irq_entry（vectors.S）
└─ t113_irq(tf)                                        mach-s5pv210/setup.c
     └─ arch_handle_irq() → vic_handle_irq()           drivers/irqchip/irq-vic.c
          └─ generic_handle_irq(65)                    arch/arm/irq.c
               └─ fimd_irq(65, &fimd)                  exynos_drm_fimd.c
                    ├─ VIDINTCON1 & INTFRMPND？
                    │    ├─ 是：VIDINTCON1 = INTFRMPND；spurious = 0
                    │    │      drm_simple_handle_vblank() → vbl_count++，wakeup(&vbl_count)
                    │    └─ 否：spurious 累计到 16 → 关 VIDINTCON0 中断，free_irq(65)，
                    │           drm_simple_vblank_use_timer()

定时器（100 Hz，两种模式都运行）：
pwm_irq()（实板 PWM timer4）/ sun4i 定时器中断（QEMU）
└─ arm32_timer_tick()                                  arch/arm/time.c
     └─ drm_vblank_timer_tick()                        弱符号，链接了 DRM 核心才有
          ├─ vbl_ticks++                               用于等待超时
          ├─ vbl_timer 时：counter ≥ vbl_next → vbl_count++，vbl_next += hz / vrefresh
          └─ 有等待者 → wakeup(&vbl_count)

等待方：
vblank_wait()
├─ 超过 10 个 tick（100 ms）没等到 → 返回 -1
└─ IRQ 模式下连续 3 次超时 → vbl_timer = 1，打印 "drm: no vblank interrupt ..."
```

### 4.7 关闭（交还 master）

```text
close(fd)（或进程退出）
└─ fileclose(f)                                        kernel/file.c，最后一个引用时
     └─ chrdev_release(f) → drm_release_file(f) → kms_postclose(dev, f)
          ├─ acquiresleep(&commit_lock)
          ├─ commit_locked(0, 0)                       切回 slot 0（fbcon 的缓冲）
          ├─ master = 0，current_fb = 0
          ├─ releasesleep(&commit_lock)
          └─ fbcon_pause(0)                            计数归零时 fbcon 清屏、从左上角重新输出
```

用户映射不会在关闭时撤销；`munmap()` 或进程退出（释放 L1 根表）才会清掉这些 section。

### 4.8 win32k（内核 DRM 客户端）

win32k 现在是 rpi3-VideoCore 版本的移植（见第 9 节）：窗口表面 → 影子屏 → 屏外扫描槽 →
vblank 翻页，翻页在单独的 `win32k-present` 工作队列里做，系统调用和输入处理不用等 vblank。

```text
CreateWindow()（user/win32.c）
└─ SYS_win32k(W32_CREATE) → sys_create()               drivers/video/win32k.c
     ├─ ensure_display()（第一次）
     │    ├─ drm_client_acquire(&fbk)                  drm_simple_kms.c
     │    │    ├─ 已有 master → -1，CreateWindow 失败
     │    │    ├─ master = &kclient_file，kclient = 1
     │    │    ├─ out: width/height/stride/nbuf=2/buf[]，rgb=0，cached=0，
     │    │    │       hw_cursor = 后端有 cursor_set/cursor_move
     │    │    ├─ commit_locked(0)                     从 slot 0 开始，front = 0
     │    │    └─ fbcon_pause(1)
     │    ├─ shadow = win_alloc(w×h×4)                 GUI arena（不可缓存）
     │    ├─ drm_client_cursor_set(箭头 12×19 ARGB)     → fimd_cursor_set()：拷进光标缓冲
     │    │    成功 hwcur = 1；QEMU 上返回 -1，hwcur = 0（软件光标）
     │    └─ 打印 "win32k: 800x480 on S5PV210 FIMD KMS, vblank page flip, hardware cursor"
     ├─ win_alloc 窗口的 surf（前）和 back（后）表面
     └─ raise_win / activate → compose(rc) → 影子屏 → damage → queue_present()

present_fn()（win32k-present 工作队列）
├─ acquiresleep(&wm)
├─ b = 1 - front；要拷的区域 = damage ∪ 上一帧的 damage（另一个缓冲还缺它）
│                              ∪ 软件光标旧/新位置（只在 hwcur = 0 时）
├─ copy_to_buffer(b, 区域)                           影子 → 不可缓存扫描槽，CPU memmove
├─ hwcur = 0 → draw_sw_cursor(b)
├─ releasesleep(&wm)
└─ drm_client_flip(b) → commit_locked() → set_scanout + vblank_wait → front = b

鼠标移动（input_work_fn → mouse_move → cursor_update，持有 wm）
├─ hwcur = 1 → drm_client_cursor_move(mx, my, visible) → fimd_cursor_move()
│                 只写 VIDOSD4A/B、VIDW04ADD0B0/ADD1B0/ADD2，不动像素，不等 vblank
└─ hwcur = 0 → cursor_dirty = 1，queue_present()     下一帧重画光标

最后一个窗口销毁（destroy_locked，nwin = 0）
└─ 下一次 present 把清空后的画面送上屏后：
     fb_ok = 0 → drm_client_release()
       ├─ commit_locked(0)，cursor_hide() → fimd_cursor_move(.., visible 0)
       ├─ master = 0，kclient = 0
       └─ fbcon_pause(0)                               计数归零，fbcon 重画
```

### 4.9 `/dev/fb0` 的平移（对照）

```text
ioctl(fb0, FBIOPAN_DISPLAY, var)
└─ sys_ioctl → chrdev_ioctl → fb_ioctl()               fbdev/fbmem.c
     └─ s3c_fb_pan(info, yoffset)                       s3c-fb.c
          └─ s3c_fb_set_scanout(fb_pa + yoffset × line_length)   与 KMS 同一个函数
```

fbdev 平移不等 vblank，也不检查 DRM master，这是原有行为。

---

## 5. 与 rpi3-VideoCore 的差异

| 方面 | rpi3-VideoCore | Tiny210 |
|---|---|---|
| 中间层 | 对象模型和后端选择都在 `vc4_firmware_kms.c` 里 | 拆出通用的 `drm_simple_kms.c`，后端只实现 `set_scanout` |
| 后端 | 原生 HVS / vpu-boot buddy / 固件 mailbox 三选一，带 cmdline 开关和回退链 | 只有 FIMD，开机即由内核独占，没有“接管” |
| 翻页 | 生成 HVS display list，写 `DISPLIST1`，读 `DISPLACT1` 确认 | 写 `VIDW00ADD0B0/B1`，VSYNC 锁存 |
| vblank | PV2 IRQ 42；固件后端走 mailbox | FIMD 帧中断 IRQ 65，加定时器模拟和“中断失效”自动回退 |
| 模式 | 固件设置 HDMI，内核不做 modeset；connector 是 HDMIA | 面板固定时序，由 s3c-fb 编程；connector 是 DPI；新增 `SETCRTC` |
| 缓冲 | buddy 分配，可缓存，需要 clean dcache；AArch64 4K 页 mmap | 固定保留区，不可缓存；ARM32 1 MiB section mmap，槽按 1 MiB 对齐 |
| 平面 | 硬件光标（HVS 平面 / 固件光标）、视频 overlay | 硬件光标 = FIMD window 4（QEMU 上没有）；没有 overlay（`W32_OVERLAY` 总返回 0） |
| 其他 | V3D 私有 ioctl、`poll`、sysfs class device、`kmalloc` 的 `drm_file` | 都没有；init 用 mknod 建节点；静态单个 `drm_file` |
| QEMU | 走固件 mailbox 后端 | FIMD 寄存器用内存冒充，用 `pmemsave` 导出画面检查 |

两边相同的是 ABI、对象 ID、单 master 语义、“关闭时切回 slot 0”和 `drm_client`
接口。

---

## 6. 文件清单

### 从 rpi3-VideoCore 移植

| Tiny210 | 原文件 | 改动 |
|---|---|---|
| `kernel/drm.h` | `include/uapi/drm.h` | ABI 不变；新增 `DRM_IOCTL_MODE_SETCRTC`（0x6410）、`DRM_MODE_CONNECTOR_DPI` / `LVDS` |
| `kernel/drm_drv.h` | `include/kernel/drm.h` | 去掉 `poll` 回调和 `struct device` |
| `kernel/drm_client.h` | `include/kernel/drm_client.h` | 接口不变 |
| `kernel/drivers/gpu/drm/drm_drv.c` | 同名 | 只注册字符设备 |
| `kernel/drivers/gpu/drm/drm_simple_kms.c` | `vc4/vc4_firmware_kms.c` 中与平台无关的部分 | 删掉 VC4 后端；增加 SETCRTC 和 vblank 子系统；光标转给后端的 `cursor_set/cursor_move` |
| `kernel/drivers/video/win32k.c` | 同名 | 换成 rpi3 版本：sleeplock 代替 mutex、GUI arena 代替 kmalloc、CPU 拷贝代替 DMA、去掉 overlay；`W32_SCREEN` 不占用显示 |
| `include/win32k.h` | `include/uapi/win32k.h` | ABI 相同（MOVE、GETTEXT、ENUM、SETSHELL、带超时的 GETMSG、BLIT、OVERLAY、TOPMOST/BOTTOM/MENU 风格、双击、WM_SHELLHOOK） |
| `user/win32.c`、`user/win32.h`、`user/winapp.h` | 同名 | 只改 include 和指针转整数；`spawn()` 改成两次 fork（见第 9 节） |
| `user/explorer.c`、`notepad.c`、`calc.c`、`cmd.c`、`taskmgr.c` | 同名 | 去掉 camview/lvgldemo 入口和 waitpid、clock_gettime；calc 限 9 位（ARM32 的 long 是 32 位） |
| `user/drmtest.c` | 同名 | 增加 modeset、错误路径、像素回读、vblank 检查和 `-k N` |

### 新写

| 文件 | 内容 |
|---|---|
| `kernel/drm_simple_kms.h` | 后端接口 |
| `kernel/drivers/gpu/drm/exynos/exynos_drm_fimd.c` | FIMD KMS 驱动（文件名沿用 Linux，Linux 里它也驱动 `samsung,s5pv210-fimd`） |
| `doc/readme/tiny210/drm-kms.md` | 本文 |

### 修改的现有文件

| 文件 | 改动 |
|---|---|
| `kernel/drivers/video/fbdev/s3c-fb.c` / `.h` | 导出 `s3c_fb_get_hw()`、`s3c_fb_set_scanout()`；pan 改用后者；记下 IRQ、像素时钟和 `emulated`（QEMU 的 "fimd-ram"）；`clk_get_rate` 弱引用 |
| `kernel/drivers/video/fbdev/fbcon.c` | `fbcon_pause()` 改成嵌套计数 |
| `user/windemo.c` | 桌面用 `WS_POPUP\|WS_BOTTOM`，任务栏用 `WS_POPUP\|WS_TOPMOST`（新 user32） |
| `kernel/arch/arm/syscall.c` | 补上 `SYS_clock_us`（以前 ARM32 上没接，返回 -1），并把 64 位返回值的高半放进 r1 |
| `kernel/arch/arm/time.c` | 100 Hz tick 里调用弱符号 `drm_vblank_timer_tick()` |
| `kernel/arch/arm/mach-s5pv210/devices.c` | 实板 s3c-fb 增加 `IRQ(65, "lcd-vsync")`；QEMU 用 s3c-fb + 内存冒充的 FIMD 寄存器代替 simplefb |
| `kernel/arch/arm/init.c`、`kernel/file.h` | `/dev/dri/card0`，`DRM` = 6 |
| `ports/tiny210/Makefile`、`test_shell.py` | 编入 DRM、`drmtest` 和窗口程序（explorer notepad calc cmd taskmgr，链接 win32.o，cmd/windemo 另加 thread.o）；QEMU 测试运行 `drmtest`，之后再跑一次 `fbtest` |

---

## 7. 验证情况

### QEMU（cubieboard 替身）

```sh
make tiny210-check        # 或 make -f ports/tiny210/Makefile check
```

已确认：

- 启动日志：`drm: card0 exynos, 640x480@56 640x480, 2 scanout buffers, timer vblank`，
  `exynos-drm: FIMD QEMU, slots at 48000000 and 48200000 ...`；
- `drmtest`：查询资源（connector type 17）、两个 dumb buffer 的 mmap 和像素回读、
  SETCRTC + GETCRTC、外来模式和错误 pitch 被拒绝、屏上的 FB 不能 RMFB、8 次翻页
  sequence 递增、WAIT_VBLANK、第二个 master 被拒绝、关闭后 card0 可以再次打开；
- 之后 `fbtest` 仍然通过；
- 用 QEMU monitor 读 `VIDW00ADD0B0`：`drmtest -k` 停在彩条时是 0x48200000（slot 1），
  关闭后回到 0x48000000；用 `pmemsave` 导出该地址的内容，转成 PNG 后确认是彩条，
  slot 0 是渐变；
- `windemo`：导出的扫描缓冲是完整的桌面、窗口和光标；这时 `drmtest` 打不开 card0，符合预期。
- `explorer notepad calc taskmgr cmd &`：打印
  `win32k: 640x480 on S5PV210 FIMD KMS, vblank page flip, software cursor`，导出的画面是
  经典桌面（图标、任务栏 Start 按钮、每个窗口一个任务栏按钮、托盘时钟）、Task Manager 的
  进程表和内存/运行时间、Command Prompt 里 pty 上的 `sh` 提示符、Notepad、Calculator。
  QEMU 没有 USB 鼠标/键盘，所以菜单、拖动、双击这些交互没有测到。

### 实板（2026-12-06，Tiny210 + S70）

`drmtest` 通过：

```text
drmtest: exynos "S5PV210 FIMD window 0 KMS", crtc 1 connector 2 type 17, mode 800x480 27791 kHz 57 Hz (h 800 880 890 926, v 480 502 510 525)
drmtest: 2 dumb buffers 800x480 pitch 3200, 2097152 bytes each, fb 256 and 257
drmtest: modeset 800x480, crtc 1 shows fb 256
drmtest: displayed fb=257 sequence=47957
...（每次翻页 sequence 加 1）
drmtest: vblank 47965 -> 47966 in 16865 us
drmtest: OK
```

- 模式和 1.3 节的推算一致；屏上能看到渐变（slot 0）。
- **IRQ 65 帧中断工作**：两次 vblank 间隔 16865 us，不是定时器模拟的 10 ms 整数倍；每次
  翻页正好等一帧。
- 实测 59.3 Hz，比按 27.79 MHz 推算的 57.2 Hz 快约 3.7%：实际 HCLK_DSYS 或时间戳
  所用的 PWM timer3 时钟与推算值有出入，未细查。

### 没有验证（需要实板）

- `drmtest -k 10`（slot 1 = 0x28200000 的彩条能否稳定显示）。
- `windemo` 经 KMS 的显示和翻页（实板上窗口能显示，鼠标见第 8 节）。
- **硬件光标（window 4）**：寄存器偏移、BPPMODE 0xD 下 alpha 的解释、4-word burst 对宽度
  的要求，都只按手册/Linux 写的，没有在实板上看过。看不到光标或光标花屏时，把
  `exynos_drm_fimd.c` 里 `fimd_cursor_init()` 开头直接 `return`，win32k 会退回软件光标。
- explorer 的交互：Start 菜单、拖动窗口、双击图标、Shut Down。


- FIMD 能否正确扫描 slot 1（0x28200000）。
- 4.5 节提到的锁存竞争在实际面板上是否看得出来。
- win32k 双缓冲的性能：每次合成都要整屏写入不可缓存内存，再等一次 vblank。
- 面板本身（`S5PV210_LCD=s70` 等）原来就没在实板上确认过，这次没有变化。

### 实板测试步骤

内核要烧到 SD 卡第 49 扇区（BL1 不读 FAT32，见 [README](../../../ports/tiny210/README.md)
的“写卡”一节）；`init` 和 `drmtest` 可以用 `tftpclient` 更新到根文件系统。之后运行：

```sh
drmtest            # 最后一行 drmtest: OK
drmtest -k 10      # 彩条停 10 秒，然后回到控制台
explorer &         # 串口打印 win32k: 800x480 on S5PV210 FIMD KMS, ..., hardware cursor
explorer notepad calc   # 同时打开记事本和计算器
```

IRQ 正常时 `drmtest` 打印的 `vblank N -> N+1 in` 约 17 ms（实板测得 16865 us）。

---

## 8. 故障定位

| 现象 | 可能原因 / 检查 |
|---|---|
| 没有 `/dev/dri/card0` | 启动日志里有没有 `drm: card0`；根文件系统里的 `/init` 是否是新版（它负责 mknod） |
| `exynos-drm: no FIMD (s3c-fb not probed)` | s3c-fb probe 失败，先按 [lcd.md](lcd.md) 排查 |
| `drm: no vblank interrupt for 3 frames` | IRQ 65 没来：中断线不对，或 VIDINTCON0 没生效；功能已退到定时器 |
| `exynos-drm: IRQ 65 fires without INTFRMPND` | 中断线在响但挂起位不对：检查 VIDINTCON1 的偏移和位 |
| 移动或打开窗口时 `ARM fault ... lr=memmove far=28400000` | 已修（2026-12-06）：win32k `compose()` 没跳过只在 y 方向和重绘区重叠的窗口。交集 right < left，字节数为负，转成 uint 约 4 GiB，memmove 一路读穿 arena 和帧缓冲保留区，读到 0x28400000 才出错。rpi3 版的 win32k.c 有同样的写法 |
| `drmtest: FAIL cannot open /dev/dri/card0`，但节点存在 | 已有 master：win32k 有窗口，或另一个进程开着 card0 |
| `drmtest` 通过，但屏幕不切换 | slot 1 的扫描地址或 VIDW00ADD1B0（结束地址）不对；对照 `/dev/fb0` 的平移能否工作 |
| 翻页时偶尔闪一下旧画面 | 4.5 节的锁存竞争 |
| win32k 退出后控制台没有恢复 | fbcon 暂停计数不平衡：检查每个 `fbcon_pause(1)` 都有对应的 `(0)` |
| 窗口出来了，USB 鼠标不动 | 1) EHCI 只在启动时扫描一次端口，**没有热插拔**：鼠标要在上电前插好。2) 低速/全速设备直接插在根端口上时打印 `ehci: port N: low-speed device, left to OHCI`，而本移植没有 OHCI 驱动：要经过高速 hub。3) 键鼠一体的接收器（如罗技 Unifying 46d:c534，键盘在接口 0、鼠标在接口 1）以前只绑定接口 0，现在 EHCI 为其余 HID 接口各注册一个 usb_device，日志里有 `ehci:   interface 1: HID 1/2 ...`。4) 启动日志里应有 `usbmouse: ... mouse on ep...`；`evtest` 能看到 REL_X/REL_Y 说明输入核心收到了，问题在 win32k |
| 光标不显示或花屏，但鼠标能点 | 硬件光标（window 4）设置不对，见第 7 节“没有验证” |

---

## 9. 桌面：win32 栈与 explorer

整套窗口系统从 rpi3-VideoCore 搬过来，分工和 Windows NT 一样：

| 层 | 文件 | 负责 |
|---|---|---|
| 内核 win32k | `kernel/drivers/video/win32k.c` | 顶层窗口（HWND）、Z 序（TOPMOST / 普通 / BOTTOM 三层）、激活、每进程消息队列、`GetMessage` 超时、输入命中测试和双击、标题栏拖动/最小化/关闭、弹出菜单外点击取消、GDI 批处理光栅化、合成、KMS 翻页、光标 |
| user32/gdi32 | `user/win32.c`（每个进程一份） | 子控件（BUTTON、EDIT、LISTBOX、STATIC）、窗口过程、`DefWindowProc`、3D 边框和标题栏绘制、`SetTimer`、`TrackPopupMenu`、`MessageBox`、把 GDI 调用攒成 `W32_GDI` 批 |
| 程序 | `user/explorer.c` 等 | explorer（桌面、任务栏、Start 菜单、文件夹窗口、Shut Down）、notepad、calc、cmd（pty 上的 `/bin/sh`）、taskmgr（`ps` 和 `/proc/meminfo`） |

explorer 是普通进程：任务栏通过 `W32_ENUM` 列出所有进程的窗口，`W32_SETSHELL` 让内核在
窗口增减、激活、改标题时发 `WM_SHELLHOOK` 给它，点按钮用 `W32_ACTIVATE` / `W32_SHOW`。
Shut Down 先给别人的窗口发 `WM_CLOSE`，1.5 秒后 `kill` 还没走的进程，最后自己退出；
最后一个窗口消失后 win32k 交还 card0，控制台恢复。

和 rpi3 的差别：

- 没有 `waitpid(WNOHANG)`，带消息循环的进程没法随时回收子进程，所以 `spawn()`（winapp.h）
  fork 两次：中间进程马上退出并被回收，真正的程序由 init 收养回收。
- 没有 RTC 驱动，托盘时钟显示开机以来的时间。
- 没有 camview / lvgldemo，桌面和 Start 菜单里去掉了这两项；windemo 自带桌面和任务栏，
  也没放进 explorer 的菜单，单独运行。
- win32k 的表面在 16 MiB GUI arena 里按页分配（800×480 的桌面前后两个表面约 3 MiB，
  影子屏 1.5 MiB），窗口上限 32 个。
- `W32_SCREEN` 只返回尺寸，不占用显示：一个查完尺寸就退出的程序不会把控制台冻住。

windemo 进程自己的地址空间里只有程序映像、栈和堆，看不到显存。
用 ELF 和 QEMU 的 `/proc/8/status` 核对过：VmSize = 0x1C000。
窗口像素全在内核的 GUI arena 里，进程是通过系统调用间接去画的：

![windemo 进程的虚拟地址空间：L1[0..0x1FF] 用户窗口（image、保护页、4 页栈、32 KiB 堆、mmap 窗口），L1[0x200..] 从内核拷来的特权段（DRAM、GUI arena、帧缓冲、外设），页表对象，以及一次重画的数据路径](images/windemo-vm.svg)

- 用户窗口是 `[0, 0x20000000)`：
  - L1[0] 指向一张 L2 表，管 28 个用户页，依次是 15 页 image、1 页保护页、4 页栈、8 页堆；
  - `0x10000000..0x17FFFFFF` 是 mmap 窗口，按 1 MiB 段映射。windemo 没用它，drmtest 的两个 slot 就映射在这里。
- 内核部分是 `uvmcreate` 时从内核 L1 整张拷来的特权段（AP=01），所以用户访问 arena 或帧缓冲会直接触发权限 fault。
- term_thread 是 `clone` 出来的线程，和主线程共用同一个 vmspace 和同一张 L1。它的栈是从堆里 malloc 的 16 KiB。
- 5 个窗口的 surf + back 加上 shadow，在 arena 里约占 6.9 MiB（总共 16 MiB）。
- 生成这些图的脚本在 `images/gen/`，例如 `python3 images/gen/gen_tiny210_windemo_vm.py out.svg`。

用法（串口）：

```sh
explorer &                      # 桌面
explorer notepad calc cmd &     # 桌面 + 启动这些程序（/bin/<名字>）
```

