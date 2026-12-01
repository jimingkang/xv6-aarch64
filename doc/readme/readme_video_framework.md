# 视频子系统框架：V4L2 采集、DRM/KMS 显示与 V3D

本文整理 `rpi3-VideoCore` 分支上所有和“视频”有关的驱动，讲它们怎么分层、怎么初始化、
缓冲归谁、状态在什么时候变。细节分别在：

- 摄像头的硬件、寄存器、调试记录：[readme_camera.md](readme_camera.md)
- DRM/KMS 原生扫描输出：[readme_drm_kms.md](readme_drm_kms.md)
- 书中对应章节：`xv6-book/chapters/07-video-framework.tex`（第 7 章“视频子系统框架”一节，带 TikZ 图）

## 1. 总图

三类驱动：**采集**（CSI-2 摄像头 → `/dev/video0`）、**显示**（HVS/Pixel Valve → `/dev/dri/card0`，
外加兼容的 `/dev/fb0`）、**GPU 计算**（V3D/QPU，挂在 `card0` 的私有 ioctl 上）。整理后都按 Linux 的方式
分两层：很薄的**核心层**负责设备节点、sysfs、对象生命周期；**硬件驱动**只填回调、只管寄存器。

```text
              采集                                      显示                         兼容 / GPU
用户     camshot      camserver                        drmtest
           │  read      │ mmap + header-only read        │ DRM_IOCTL_* + mmap
           ▼            ▼                                ▼
节点     /dev/video0 (read·mmap·VIDIOC_*)          /dev/dri/card0                  /dev/fb0
           │                                             │                              │
核心层   video_device ──┐   vb2_queue                  drm_device                       │
         (v4l2-dev.c)   │  (videobuf2-core.c)          (drm_drv.c)                      │
           │ fops       │      ▲ 槽所有权                │ drm_driver                   │
           ▼            │      │                         ▼                              ▼
驱动     unicam.c ──────┴──────┘               vc4_firmware_kms.c ─── 回退 ──► bcm2708_fb.c
         CSI-2 桥接驱动                         GEM · FB · CRTC            固件 framebuffer
           │ sensor_ops          │ MMIO          │ 首选          │ 私有 ioctl       │ mailbox
           ▼                     │               ▼               ▼                  │
子设备   imx219.c / ov5647.c      │         vc4_native.c      vc4_v3d.c              │
           │ i2c_client          │          │ dlist ▲ IRQ42   │ MMIO               │
           ▼                     │          ▼       │         ▼                    │
总线     i2c.c: i2c-0 (BSC0)      │                                                 │
           │ SCCB                ▼                                                  │
硬件     传感器 ══ CSI-2 ══► Unicam CSI1 ─IRQ39─►   HVS → PV2 → HDMI   V3D (12 QPU)   │
                               CM_CAM1 / PM_CAM1                                    │
固件     ··· mailbox：电源域 UNICAM1/V3D、扩展 GPIO、fb 分配/平移/等 vsync、HDMI 链路 ◄┘
         （官方 start.elf，或自写 bootcode.bin 的 vpu-boot/mbox_vpu.py + display_vpu.py）
```

| 文件 | 作用 | Linux 对应 |
|---|---|---|
| `media/v4l2-core/v4l2-dev.c` | `video_register_device()`：一次完成字符设备、`/dev/videoN`、`/sys/class/video4linux` | `v4l2-dev.c` |
| `media/common/videobuf2-core.c` | 缓冲状态机 `vb2_queue`，无锁，调用者持驱动锁 | `videobuf2-core.c` |
| `media/platform/unicam.c` | CSI-2 接收器、CAM1 时钟、帧状态机、IRQ 39、V4L2 ioctl、mmap | `bcm2835-unicam.c` |
| `include/kernel/camsensor.h` | 桥接驱动与传感器之间的 `sensor_ops` | `v4l2_subdev_ops` |
| `media/i2c/imx219.c`、`ov5647.c` | 传感器寄存器表、上电和出流序列 | 同名驱动 |
| `media/i2c/i2c.c` | I2C 总线类型、适配器 `i2c-0`、软件 SCCB、固件 GPIO 扩展器 | `i2c-core`、`i2c-bcm2835.c` |
| `gpu/drm/drm_drv.c` | `drm_dev_register()`：`/dev/dri/card0` 与 `/sys/class/drm` | `drm_drv.c`、`drm_file.c` |
| `gpu/drm/vc4/vc4_firmware_kms.c` | KMS 对象与 ioctl 分发；选择原生或固件后端 | `vc4_drv.c`、`vc4_kms.c` |
| `gpu/drm/vc4/vc4_native.c` | HVS display list、FIFO 1、PV2 时序，IRQ 42 完成翻页 | `vc4_hvs.c`、`vc4_plane.c`、`vc4_crtc.c` |
| `gpu/drm/vc4/vc4_v3d.c` | V3D 上电、QPU 用户程序队列、自检 | `vc4_v3d.c` |
| `video/fbdev/bcm2708_fb.c` | `/dev/fb0`；也为 KMS 提供固件双缓冲（640×960） | `bcm2708_fb.c` |
| `firmware/mbox.c` | 带锁的 property mailbox | `raspberrypi.c` |

## 2. 初始化顺序与绑定

驱动之间不互相调用 init，而是靠 initcall 的级别和同级序号排先后（`module_init_ord` / `late_initcall_ord`）：

```text
时间 ─────────────────────────────────────────────────────────────────────────────►
subsys      device·4     device·5     device·10     device·15   device·20      late·4
i2c-core    imx219       ov5647       bcm2708_fb    v3d         vc4-kms        unicam
   │           │            │             │            │           │              │
总线类型 +   client 0x10   client 0x36   登记 fb0      V3D 电源域   取固件双缓冲    vb2 初始化
适配器 i2c-0  + i2c_driver  + i2c_driver  显存延迟申请   校验 IDENT   (分配 640×960)  登记 video0
             probe→候选1   probe→候选2                            试接管 HVS/PV2  camera_bind():
                                                                  登记 card0      依次 power_on 读 ID
```

- 传感器是 I2C 驱动：登记板级 `i2c_client` + `i2c_driver`，总线按名字匹配后 `probe()`，`probe()` 只调
  `camsensor_register()` 进候选表；`remove()` 调 `camsensor_unregister()`（先拿 `cam.busy`、停流）。
- 候选顺序 = 序号顺序：IMX219（4）先于 OV5647（5）被试。“试”就是 `power_on` 读芯片 ID，成功即绑定，
  随后 `power_off`，启动时不出流。
- 绑定失败不是终点：`/dev/video0` 总会登记；第一次 `read`/ioctl/`pattern=` 时再 `camera_bind()`，
  每个候选重试 3 次完整上下电（照顾首次上电 SCCB 不应答的兼容模块）。
- KMS 依赖 fbdev：`vc4-kms` 调 `bcm2708_fb_get_info()`，第一次调用时一条 mailbox 消息请固件配好
  640×480、虚拟高 960 的 32 位 framebuffer；固件因此建立 HDMI 链路、启动 PV2，原生后端才有东西可接管。

## 3. 采集路径

三个对象都属于桥接驱动 `unicam.c`：

- `struct video_device`：设备节点身份，交给 `video_register_device()` 一次登记三处。
- `struct vb2_queue`：两块固定 512 KiB DMA 槽（`CAMDMA`，物理连续、非缓存）的所有权账本，外加完成队列
  `doneq`。`vb2_*` 不加锁，调用者持 `cam.lock`。
- `struct camsensor`：绑定的传感器，桥接驱动只经 `sensor_ops` 和 `cam_mode` / `camsensor_bus` 认识它。

### 3.1 槽位状态机

```text
                 queue_slot_locked()            FS 中断
                 写 IBSA0/IBEA0                 vb2_buffer_active()
   ┌──────────┐ ───────────────► ┌──────────┐ ───────────────► ┌──────────┐
   │ DEQUEUED │                  │  QUEUED  │                  │  ACTIVE  │
   └──────────┘                  └──────────┘                  └──────────┘
        ▲            ╰──────── 硬件（Unicam DMA）持有 ────────╯     │ FE 中断
        │                                                           │ vb2_buffer_done()
        │ vb2_buffer_release()                                      │ 填 bytesused/序号/时间戳
        │ QBUF、下一次 read、close                                   ▼ 入 doneq，wakeup()
        │                        ┌──────────┐    vb2_dqbuf()   ┌──────────┐
        └─────────────────────── │   USER   │ ◄─────────────── │   DONE   │
                                 └──────────┘  read / DQBUF    └──────────┘
                                  用户进程持有                    内核完成队列

   STREAMOFF / 最后一次 close：vb2_queue_cancel() 全部回到 DEQUEUED
```

硬件只有一组影子寄存器，FS 时才锁存。所以“排队”就是把下一块槽的地址写进影子寄存器；FS 时它变
`ACTIVE`，驱动立刻把另一块空闲槽写进去；两块都在用户手里时写一个长度为 0 的 dummy（Linux 也这样“停车”）。
用户归还时 `release_slot_locked()` 顺手把它排上。

### 3.2 一次 `VIDIOC_DQBUF`

```text
用户进程            camioctl (持 cam.busy)      cam_grab/vb2 (持 cam.lock)     Unicam + 传感器
   │ ioctl(DQBUF) ──────►│
   │                     │ 仅第一次 cam_stream_start():
   │                     │   mailbox UNICAM1 域、写 PM_CAM1、CM_CAM1=100MHz、power_on
   │                     │── unicam_start(dummy)；stream_on ─────────────────────────►│
   │                     │◄─ ─ ─ ─ FS × warmup_frames：WARMUP → STREAMING ─ ─ ─ ─ ─ ─ ─│
   │                     │── cam_grab() ──────────►│
   │                     │                         │── 槽 k 写入 IBSA0/IBEA0，ARMED ──►│
   │                     │                         │ sleep(&done_count)
   │                     │                         │◄─ ─ FS：槽 k → ACTIVE，排下一槽 ─ ─│
   │                     │                         │◄─ ─ FE：vb2_buffer_done(k)，wakeup ─│
   │                     │                         │ vb2_dqbuf()：槽 k → USER
   │                     │◄── 槽号 k、序号、时间戳 ──│
   │◄── struct v4l2_buffer│
   │ 读 mmap 区里的槽 k（零拷贝）
   │ ioctl(QBUF, k) ─────►│  USER → DEQUEUED
```

“事件”既可能来自 CSI1 中断（GPU IRQ 39），也可能来自 10 ms watchdog 轮询，两者走同一个 `unicam_service()`。

**两把锁**：`cam.busy`（sleeplock）保证同一时刻只有一个进程配置或取帧——上电、写传感器可能睡几十毫秒；
`cam.lock`（spinlock）保护槽位与帧状态机，中断也要拿；取帧进程在它下面 `sleep()`。

### 3.3 三种用户接口，同一个账本

| 方式 | 谁在用 | 说明 |
|---|---|---|
| `read()` 整帧拷贝 | `camshot` | 读 `cam_frame_hdr` + 帧长，槽当场归还 |
| 只读 `mmap` + header-only `read()` | `camserver` | 帧头 `reserved` = 槽号；槽留在 `USER` 直到下一次 `read()`/`close()`，省掉每帧 375 KB 拷贝 |
| V4L2 ioctl | （测试程序） | `QUERYCAP`、`ENUM/G/S_FMT`、`REQBUFS`、`QUERYBUF`、`QBUF/DQBUF`、`STREAMON/OFF`、`G/S_CTRL`（只有测试图）；名字和结构照搬 Linux，命令号是 xv6 的 `0x56xx`，二进制不兼容 |

`S_FMT` 是协商：请求的尺寸没有就返回当前模式，开流中不改。`REQBUFS` 只支持 MMAP，数量固定 2。

### 3.4 电源与时钟

| 依赖 | 做法 | 出过的问题 |
|---|---|---|
| 电源域 UNICAM1 | mailbox `SET_DOMAIN_STATE`，编号 14（DT 13 + 1） | — |
| CSI1 PHY LDO | `PM_CAM1`（`0x7e100048`）置 CTRLEN、LDOLPEN、LDOHPEN 三位，日志 `PM_CAM1 0 -> 7` | 自写 bootcode 只回答“成功”不写寄存器：LP 状态可见，HS 接收器没电，FS/FE 全 0。现在内核和 `vpu-boot/mbox_vpu.py` 都会写 |
| lp 时钟 `CM_CAM1` | PLLD_PER÷5 → PLLC_PER÷5 → 19.2 MHz 晶振，依次尝试，打印用了哪个 | 早期自写 bootcode 不启动 PLLD |

## 4. 显示路径

核心层 `drm_drv.c` 只登记 `/dev/dri/card0`，把 `open/ioctl/mmap/poll/release` 转给 `drm_driver`。
`vc4_firmware_kms.c` 维护 KMS 对象，并在两个后端之间二选一。

```text
drm_device card0 (driver = vc4)          固定对象：CRTC 1 ─ encoder 3 ─ connector 2 (HDMI-A, 640x480)
      │ open()
      ▼
drm_file（每次 open 一个，只允许一个 master）
      │ CREATE_DUMB                       原生后端的扫描内存（buddy，4 MiB，order 10）
      ├──► GEM handle 1 = slot 0 ──ADDFB──► fb 0x100      ┌───────────┐ ◄── dlist @ HVS word 32
      └──► GEM handle 2 = slot 1 ──ADDFB──► fb 0x101      │  slot 0   │
                                              │           ├───────────┤ ◄── dlist @ HVS word 48
                                              │           │  slot 1   │
                                              │           ├───────────┤        ▲
                                              │           │   余量    │        │ DISPLIST1 选一份
                                              │           └───────────┘        │
                                              └──── PAGE_FLIP：选 slot ─────────┘──► FIFO1 → PV2 → HDMI
```

- **原生后端**（Pi 3 真机）：保存 HVS/PV2 寄存器 → buddy 分配 4 MiB 连续内存、清零、clean cache →
  HVS SRAM 第 32、48 字各写一份 7 字 plane（XRGB8888、尺寸、pitch、`0xC0000000|PA`）→ FIFO 1 分到
  COB 6144..12287 → 直接写 PV2 VGA 时序 → 开 VFP-start 中断（IRQ 42）。200 ms 内 HVS 帧计数不动或报 DMA
  错误就恢复寄存器、退回固件后端。
- **固件后端**（QEMU，或接管失败）：两块缓冲是固件 framebuffer 上下两半，翻页 = mailbox
  `WAIT_FOR_VSYNC` + `SET_VIRT_OFFSET`。QEMU 的 PV2 控制寄存器读 0，驱动据此不接管。

### 4.1 翻页时序（原生后端）

```text
屏幕   │ slot 0（帧 n）     │ slot 0（帧 n+1）     │ slot 1（帧 n+2）    │
       ▲VFP                 ▲VFP                   ▲VFP
用户   │ 画 slot 1 (mmap 写) ──┐                    ┌─► 画 slot 0
内核                           └► PAGE_FLIP(0x101)  │
                                  commit_lock 下写 DISPLIST1=48，sleep()
                                                    IRQ 42：sequence++，唤醒；核对 DISPLACT1 → 返回序号
```

HVS 只在帧边界读 `DISPLIST1`，调用者睡到下一个 VFP 才返回，之后才去画另一块，所以不撕裂。

### 4.2 KMS 与 HVS 的完整通信过程

（书中图“KMS 与 HVS 的通信过程”的字符版。`→` 是调用/写寄存器，`⇠` 是读回/返回，`══►` 是像素数据，`~~►` 是 PV2 中断。）

```text
drmtest          KMS                 vc4_native.c          HVS（寄存器+dlist SRAM）   PV2→HDMI        DRAM(4 MiB)
   │              │                       │                         │                    │                │
阶段 1  开机：内核接管 HVS/PV2（一次）
   │              │ vc4_native_kms_init() →│                         │                    │                │
   │              │                       │⇠ save_registers()：读原值 │                    │                │
   │              │                       │ __get_free_pages(10)、清零、dc cvac ─────────────────────────────►│
   │              │                       │ dlist@32→slot0、dlist@48→slot1 →│                │                │
   │              │                       │ DISPBASE1、DISPBKGND1 ──►│                    │                │
   │              │                       │ DISPLIST1=32、DISPCTRL1=EN ──►│                  │                │
   │              │                       │ HORZA/B、VERTA/B、CONTROL、VIDEN ───────────────►│                │
   │              │                       │⇠ DISPSTAT1 帧计数前进（≤200 ms，否则恢复并回退） │                │
   │              │                       │ INTEN=VFP_START、开 IRQ 42 ─────────────────────►│                │
   │              │⇠ 两块 640x480 ─────────│                         │                    │                │
阶段 2  用户准备两块缓冲
   │ open（成为 master）→│                 │                         │                    │                │
   │ CREATE_DUMB×2 →│ handle 1/2 = slot 0/1 │                         │                    │                │
   │ MAP_DUMB+mmap →│ remap_pfn_range（非缓存）─────────────────────────────────────────────────────────────►│
   │ ADDFB×2 ──────→│ fb 0x100 / 0x101      │                         │                    │                │
阶段 3  每一帧：HVS 自己取像素，CPU 不参与
   │              │                       │                         │◄══ 按 dlist 第 4 字的地址取像素 ════════│
   │              │                       │                         │══ FIFO 1 ════════► │                │
   │              │                       │◄~~ VFP 中断（IRQ 42）：sequence++、wakeup() ~~~│                │
阶段 4  一次翻页
   │══ 在后台的 slot 1 画下一帧（mmap 直接写）══════════════════════════════════════════════════════════════►│
   │ PAGE_FLIP(0x101) →│                    │                         │                    │                │
   │              │ commit_lock；page_flip(1) →│                     │                    │                │
   │              │                       │ DISPLIST1=48 ──────────►│ 帧边界才换用 dlist@48 │                │
   │              │                       │ sleep(&sequence)        │                    │                │
   │              │                       │◄~~ VFP 中断：sequence++、唤醒 ~~~~~~~~~~~~~~~~~~~│                │
   │              │                       │⇠ 读 DISPLACT1 == 48      │                    │                │
   │              │⇠ 返回序号 ──────────────│                         │                    │                │
   │⇠ current_fb=0x101                     │                         │                    │                │
```

每条“写寄存器”都对应 `vc4_native.c` 里的一行 `hvs_write()` / `pv_write()`。HDMI 编码器、PHY 和 PLLH
（像素时钟）不在这张图里：它们由 bootcode（`vpu-boot/display_vpu.py`）或官方固件建立，内核接管后不再改动。

### 4.3 fbdev、V3D 与自写 bootcode

- `/dev/fb0`：给启动控制台和老程序，`mmap` 整块固件 framebuffer（`PTE_NORMAL_NC`），
  `FBIOGET_FSCREENINFO/VSCREENINFO`。原生后端接管后屏幕显示的是 buddy 那 4 MiB，两边别同时画。
- V3D：`vc4_v3d.c` 经 mailbox 开 V3D 电源域，直接用 `SRQUA/SRQPC/SRQCS` 提交 QPU 程序；对外是 `card0`
  的私有 ioctl `DRM_IOCTL_VC4_V3D_INFO`、`DRM_IOCTL_VC4_QPU_SELFTEST`。没有 IOMMU，所以不接受任意用户 QPU 代码。
- 自写 `bootcode.bin`：上面的“固件”变成 `vpu-boot/display_vpu.py`（起 PLLH/HDMI/PV2/HVS，640×480@60，
  HSM 时钟来自 PLLD）和 `mbox_vpu.py`（回答 fb 标签 `0x00040001`/`0x00048009`/`0x0004800e` 和电源域标签）。
  内核代码不变。

## 5. 与 Linux 对照

| 概念 | Linux | 本项目 |
|---|---|---|
| 视频设备节点 | `video_device`、`v4l2_fh` | `video_device`；每个打开文件一个 `cam_file`（持有的槽号） |
| 缓冲队列 | `vb2_queue`；MMAP、USERPTR、DMABUF | `vb2_queue`，只有 MMAP，两块固定槽 |
| 传感器 | `v4l2_subdev`、`v4l2_ctrl_handler` | `camsensor` + `sensor_ops`；控制值缓存，`stream_on` 时写入 |
| 桥接与传感器配对 | 设备树端点 + `v4l2_async` | `camsensor_register()` 候选表，`camera_bind()` 按序试 |
| ioctl 编码 | `_IOWR('V', n, type)` | 固定编号 `0x56xx` / `0x64xx` |
| DRM | `drm_device`、`drm_file`，主/次节点 | 同名结构，只有 `card0`，一个 master |
| 显示对象 | plane/CRTC/encoder/connector，可热插拔 | 固定 CRTC 1、encoder 3、connector 2，模式固定 |
| 提交 | 原子提交、异步翻页事件 | 同步 `PAGE_FLIP`，睡到 vblank；`poll` 只报 `POLLOUT` |
| fbdev | `drm_fbdev_generic` 模拟 | 独立 `bcm2708_fb.c`，兼做固件后端 |

## 6. 扩展点

- **加传感器**：一个新文件——`cam_mode` 表 + `sensor_ops` + `i2c_client`/`i2c_driver`，`probe` 里
  `camsensor_register()`，`module_init_ord` 序号小于 `unicam`。`imx219.c` 就是这样加的，`unicam.c` 没改。
  限制见 `mode_supported()`：≤2 lane，行字节数 16 的倍数，一帧 ≤512 KiB。
- **加显示模式**：目前要同时改三处（`bcm2708_fb.c` 申请的 640×480、`vc4_native.c` 的 PV2 时序与 dlist
  尺寸、KMS 的固定 `modeinfo`）。真正支持需要把 HDMI 像素时钟、PHY、EDID 收归内核（Linux `vc4_hdmi.c`），
  再让 CRTC 接受 `SETCRTC`。
