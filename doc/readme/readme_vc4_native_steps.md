# vc4_native 在 vpu-boot 下的步骤：逐行对照板上日志

这份文档用 2026-12-03 板上的一段日志，配合两张图，逐步讲 vc4_native 做了什么、画面是怎么切换的。

- **图 A**：`~/Downloads/imx219_camera-arch-imx219-display.svg` 右侧的“显示输出”面板，仓库里是 `doc/images/imx219-camera-arch-native.png`。下文的“①生产者、②DDR、③vc4_native/DMA、④HVS、⑤输出链、⑥三张卡片”指的就是这个面板从上到下的各块。
- **图 B**：时序图 `doc/images/vc4-native-flow.png`。
- **动画**：`doc/readme/videos/vc4-native-steps.mp4`，按本文 0–8 步播放（左：串口日志；中：dlist SRAM 字 0–63、DISPLIST1 和“HVS 正在扫”的黄框；右：DDR、屏幕、win32k / vc4_native / DMA 通道 5）。源码 `tools/manim/vc4_native_steps_anim.py`。

运行条件：bootcode 是 `bootcode-nosecure-fw.bin`，cmdline 带 `vpunative=1 vpuectrl=0 vc4regs=1`，内核在 9aa46a3 之后（HVS 的写全部走 DMA 通道 5）。

> **读日志的约定**：`vc4-step:` 后面的数字是十六进制。例如 `dlist write word 20` 指字 0x20，也就是字 32；`DISPLIST1 = 30` 指字 0x30，也就是字 48。

---

## 0. 谁触发了接管

```
$ explorer &
vc4-native: vpunative=1, ARM writes the HVS list under vpu-boot
vc4-native: vpuectrl=0 (from cmdline)
```

explorer 启动后，win32k 作为第一个 KMS 客户端打开 card0，这时才调用 `vc4_native_kms_init()`。在这之前，屏幕一直由 vpu-boot 的 VPU 维护：DISPLIST1=0，单平面 list 在字 0–7。

对应图 A ①：win32k 是唯一的“生产者”入口，camview 和鼠标后面都经过它。

## 1. 接管前的快照（只读，不写）

```
vc4-regs: … PV2_CTL=177005 … HVS_CTRL=9a0c0fff HVS_ECTRL=71bf0000 HVS_LIST1=0
vc4-regs: HVS_CTRL1=805002d0 HVS_BKGND1=80000000 HVS_STAT1=a0022044 …
vc4-dlist before:
vc4-dlist 0: 47007817 ff000000 42d00500 1960000 fc000000 fc24f400 1400 80000000
vc4-dlist 32: ff7f7fff cd5597c3 …    ← 还没人用，是上电随机值
vc4-dlist 48: 757ebeff 6ffff9f2 …
```

`vc4regs=1` 先把 PLL、HDMI、PV2、HVS 的寄存器都读一遍，确认几件事：

- PV2 在跑 1280×720：`PV2_CTL` 的使能位置 1，`HORZB=6e0500` 即宽 0x500=1280，`VERTB=502d0` 即高 0x2d0=720。
- HVS 通道 1 已使能：`HVS_CTRL1=805002d0`，bit31 是 EN，尺寸也是 1280×720。
- `HVS_LIST1=0`：当前 HVS 读的是字 0 起的 VPU 表。
- `HVS_ECTRL=71bf0000`：bit31 已经清掉，这是 fw bootcode 的作用。

dlist 字 0–7 就是 VPU 的单平面表：控制字 47007817、尺寸 42d00500、指针 fc000000（字 4，即 VPU 自己的帧缓冲，物理地址 0x3c000000）、END。其中字 3、5 是上下文字（1960000、fc24f400），HVS 正在扫这张表，所以它们一直在变。字 32 和 48 往后是随机值。

对应图 A ④ 的 SRAM 放大条：0–7 是“旧”，8–31 是随机值，32 和 48 还没有我们的表。

## 2. 准备工作（③ vc4_native 框）

```
vc4-native: taking over under vpu-boot (experimental)
vc4-native: HVS stores by DMA channel 5 (hvsdma=1)
vc4-step: save_registers (reads HVS/PV2) 0
vc4-step: registers saved, DISPLIST1 was 0
vc4-step: alloc scanout, order b
vc4-step: clear scanout pa 6000000
vc4-step: clean scanout from dcache 0
```

| 日志 | 做了什么 | 图 A 哪一块 |
|---|---|---|
| `HVS stores by DMA channel 5` | 打开 `hvs_dma`：之后所有 HVS 写都走 `bcm2835_dma_store()` | ③ 右边的 DMA 通道 5 框 |
| `save_registers` | 保存原来的 DISPLIST1(=0)、DISPCTRL、背景色等，失败时用来恢复 | ④ 寄存器框 |
| `alloc scanout, order b` | 从 buddy 分配 2^11 页，也就是 8 MiB 物理连续内存，正好放两帧 1280×720×4 | ② slot 0 / slot 1 |
| `clear scanout pa 6000000` | 两帧清零：slot 0 = 0x06000000，slot 1 = 0x06384000 | ② |
| `clean scanout from dcache` | 把 CPU 缓存刷到内存，保证 HVS 读到的是清零后的内容 | ② |

## 3. 安全检查（不通过就退回 VPU 画面）

```
vc4-step: DISPECTRL was 71bf0000
vc4-native: vpu-boot DISPECTRL=71bf0000 (bit31 SECURE_MODE clear), vpuectrl=0
vc4-step: DMA store test DISPBKGND1, reads 80000000
```

- `vpu_ectrl_fix()`：如果 DISPECTRL 的 bit31 置位（默认 bootcode 就是这样），就拒绝接管。这次是清的，继续。
- **DMA 试写**：读出 DISPBKGND1=80000000，再经 DMA 通道 5 写回同一个值，然后回读。回读还是 80000000，并且没有 `ch5 store failed`，说明 DMA 能写 HVS。如果失败，就打印 `DMA store to the HVS failed; not taking over`，退回 VPU 画面。

对应图 A ③ → ④ 的青色箭头“写字 / 写 DISPLIST1”第一次被使用。

## 4. 写两张 list（④ 两张表）

```
vc4-step: dlist write word 20 … 27      ← 字 32..39 = list 0
vc4-step: dlist write word 30 … 37      ← 字 48..55 = list 1
vc4-step: dlist written; reading back 0
vc4-dlist after write:
vc4-dlist 0:  47007817 ff000000 42d00500 2850000 fc000000 fc37a000 1400 80000000
vc4-dlist 32: 47007817 ff000000 42d00500 c0c0c0c0 c6000000 c0c0c0c0 1400 80000000
vc4-dlist 48: 47007817 ff000000 42d00500 c0c0c0c0 c6384000 c0c0c0c0 1400 80000000
```

`write_dlist()` 一个字一个字地经 DMA 写入（每写一个字打印一行 vstep，所以慢；以后会去掉）。

- **list 0（字 32–39）**：桌面平面 7 个字加 END，指针 c6000000 指向 slot 0。
- **list 1（字 48–55）**：结构完全一样，指针 c6384000 指向 slot 1。

这时还没有光标，所以每张只有 8 个字。光标加进来以后会变成 15 个字，也就是图 A ④ 里画的完整样子。

再看字 0 那一行：字 3 从 1960000 变成 2850000，字 5 从 fc24f400 变成 fc37a000。说明在写这两张新表的时候，HVS 还在扫 VPU 的旧表，画面依旧由 VPU 的表决定。新表写在别处，不影响正在显示的那张。

字 40–47、56–63 没写，还是随机值。它们在 END 之后，HVS 读到 END 就停，所以不会读到。

```
vc4-step: alive 1s … 5s after dlist write, DISPSTAT1=a00020ae … a0033252
```

`vwatch` 停 5 秒，确认写完 dlist 后系统没有延迟死机（这是早期调试留下的，以后会去掉）。DISPSTAT1 的 bit17:12 是帧计数，一直在变，说明 HVS 一直在出帧。

## 5. 切换：DISPLIST1 0 → 32（画面第一次换成 ARM 的表）

```
vc4-step: clear DISPSTAT, was 110004
vc4-step: frame count 34
vc4-native: 1280x720 kept from the firmware; switching the HVS list only
vc4-step: write DISPLIST1 = 20          ← 0x20 = 字 32
vc4-step: DISPLIST1 now 20
vc4-step: frame changed (0 = yes), DISPSTAT 110004
vc4-step: frame ok 35
```

1. 记下当前帧号 0x34。
2. `1280x720 kept from the firmware`：PV2、HDMI、像素时钟都保持 VPU 设好的 720p，只换 HVS 的 list，不重新配模式。
3. **经 DMA 写 DISPLIST1 = 0x20**，回读也是 20。
4. 等到帧号变成 0x35，说明 HVS 至少开始了新的一帧。新的一帧开始时，HVS 锁存了 DISPLIST1=32，从这一帧起每一行都从字 32 走到 END。

**这就是画面切换的那一刻**：上一帧来自 VPU 表（字 0，指向 VPU 的帧缓冲 fc000000），这一帧来自我们的 list 0（字 32，指向 slot 0 = c6000000）。slot 0 刚被清零，所以屏幕在这一刻变黑，直到 win32k 画出第一帧桌面。

对应图 A ④：DISPLIST1 的箭头从“0–7 旧”移到“32–46 list 0”（实线框）。

```
vc4-step: alive 1s … 5s after DISPLIST1 switch …
vc4-step: enable PV2 vblank IRQ 2a          ← IRQ 42
vc4-step: alive 1s … 3s after vblank IRQ on …
vc4-native: HVS1/PV2 owns scanout 1280x720 pa=0x0000000006000000 (8192 KiB), IRQ 42
vc4-drm: card0 native HVS/PV2 KMS, 1280x720, 2 scanout buffers, vblank page-flip
```

5. 打开 PV2 的 VFP（垂直前廊）中断，IRQ 42 = 0x2a。PV2 是 CPU 能直接写的，不需要 DMA。从此每帧都有一次中断，翻页靠它唤醒。
6. `vc4-drm: card0 native HVS/PV2 KMS`：DRM 层改用 native 后端，告诉 win32k 有 2 块扫描缓冲，并且支持 vblank 翻页。

对应图 A ⑤：PV2 下方的绿色虚线“VFP 中断 → vblank：唤醒翻页 · 检查 DISPLACT1”从这里开始生效。

## 6. win32k 开始工作：第一次翻页 + 光标图

```
vc4-step: page flip, DISPLIST1 = 30     ← 第 1 次翻页：切到字 48（list 1）
vc4-step: cursor image set c            ← 光标图 12 像素宽
win32k: 1280x720 on native HVS/PV2 KMS, vblank page flip, hardware cursor, DMA copies
vc4-step: page flip, DISPLIST1 = 20     ← 第 2 次翻页：切回字 32（list 0）
explorer: desktop up; Start > Shut Down returns here
```

**第 1 次翻页**（图 A ⑥ 左卡“翻页”，图 B ②）：

1. win32k 把桌面合成在影子缓冲里，用 DMA 通道 4 拷进后缓冲。这时前缓冲是 slot 0，所以后缓冲是 slot 1（c6384000）。
2. `drm_client_flip(1)` → `commit_locked(1)`：当前在显示的是 list 0（act=0），于是重建 **list 1**（字 48 起）。桌面指针填 c6384000，先写非控制字，再从后往前写控制字，全部经 DMA。
3. 经 DMA 写 `DISPLIST1 = 0x30`，然后睡眠，等 PV2 的 VFP 中断。
4. 中断到来 → sequence 加 1 → 唤醒。读 DISPLACT1，确认 HVS 已经在 48–62 范围内。如果还不在，就再等一帧，最多 3 帧（2353a46）。
5. act=1，front=1。**屏幕从这一帧起显示 slot 1 里刚画好的桌面**，slot 0 变成后缓冲。

**光标图**（图 A ②“光标页”，⑥ 中卡）：

- `cursor image set c`：win32k 调 `drm_client_cursor_set`，把 12×19 的箭头转成预乘 ARGB，拷进 16 KiB 的光标页并刷缓存。平面表记下光标宽 12、高 19、跨度 48。
- 这时只是准备好了图，**还没有加进 list**。光标要等第一次 `cursor_move` 报告“可见”时才走 commit 加进去，届时会打印 `cursor plane on: new list, DISPLIST1 switch`。这段日志里还没出现这一行，说明鼠标还没动过。
- 所以 win32k 那一行写着 `hardware cursor`：它确认了 HVS 光标平面可用，以后不再自己画光标。

**第 2 次翻页**：win32k 画好下一帧，放进 slot 0。在 list 0（字 32）上重建，指针是 c6000000，切 DISPLIST1=0x20。从这以后两张表轮流使用，vstep 只打印前两次翻页，之后不再打印。

## 7. 鼠标动了以后（这段日志之后，图 A ⑥ 中、右两张卡）

- **第一次动**：`cursor_move` → 光标可见，但当前 list 里没有光标平面，属于结构变化 → `commit_locked(front)`：在另一张 list 里写 15 个字（桌面 7 + 光标 7 + END）→ 切 DISPLIST1。串口打印 `vc4-native: cursor plane on: new list, DISPLIST1 switch`。之后每次翻页重建 list 时，光标平面都会一起带上。
- **之后每次动**：`cursor_apply_locked` 只改正在显示的那张 list 里光标的 4 个字。以 list 0 为例是字 40、41（位置和尺寸，一次 `dl_wn` 写 2 个字）、字 43（指针，出屏幕边被裁剪时会变）、字 45（跨度）。不写控制字和上下文字，不切 DISPLIST1。HVS 在下一帧开头重新读这些字，光标就出现在新位置。桌面缓冲一个像素都不动。

## 8. camview（这次已经没有粗条）

```
$ camview &
camview: zero-copy V4L2 capture, 1048576-byte DMA mapping
camview: frame 1 seq 6 … up 571
camview: frame 60 seq 208 … up 640
camview: frame 120 seq 414 … up 709
```

- camview 在**桌面平面里**，是一个窗口，见图 A ① 的“camview 采集线程 → win32k 合成”。每帧画进 win32k 的影子缓冲，再随整帧翻页显示出来。它不是独立的 HVS 平面，独立平面是图 A ④ 里标的“将来 camera”。
- 和上一次不同，这次日志里**没有** `page flip to list …, HVS still in list` 和 `win32k: page flip failed`。说明 2353a46 的“多等最多 3 帧”起作用了，win32k 一直在双缓冲，所以不会出现粗条撕裂。（前提是卡上跑的就是 2353a46 的内核，可以用 `kernel image built: … 01:39:19` 那行确认。）
- 慢的原因不在显示：第 60 帧到第 120 帧之间，传感器序号从 208 走到 414，也就是显示 60 帧的时间里传感器出了 206 帧，camview 每处理 1 帧，传感器已经出了约 3.4 帧。瓶颈在 camview 自己的去马赛克和 AE 处理，不是 HVS 或翻页。

---

## 一页总结：画面是怎么切换的

| 时刻 | DISPLIST1 | HVS 读哪张表 | 屏幕显示什么 |
|---|---|---|---|
| 接管前 | 0 | 字 0–7（VPU 写的）→ fc000000 | VPU 帧缓冲 0x3c000000 里的启动画面 |
| 写完两张新表 | 0 | 仍是字 0–7 | 不变（新表写在别处） |
| `write DISPLIST1 = 20` 之后的下一帧 | 32 | list 0 → c6000000 | slot 0（刚清零，变黑） |
| `page flip, DISPLIST1 = 30` | 48 | list 1 → c6384000 | slot 1：win32k 画的第一帧桌面 |
| `page flip, DISPLIST1 = 20` | 32 | list 0（重建）→ c6000000 | slot 0：第二帧 |
| 之后每帧 | 32 ⇄ 48 | 轮流 | 前后缓冲轮流 |
| 第一次动鼠标 | 切到另一张 | 15 字：桌面 + 光标 + END | 桌面上叠加 HVS 光标 |
| 之后每次动鼠标 | 不变 | 当前表的字 40/41/43/45 被改 | 光标在新位置，桌面不重画 |

**规则**：

- ARM 不在 HVS 正在读的那张表上做结构性修改。只有光标的 4 个“位置类”字例外，它们在帧开头才被读取，改了下一帧生效。
- 所有对 HVS 的写都经 DMA 通道 5。
- HVS 换表只发生在帧开始锁存 DISPLIST1 的那一刻。
