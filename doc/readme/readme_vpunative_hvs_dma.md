# vpu-boot 下 ARM 写 HVS 卡死：排查过程与 DMA 解决方案

分支 rpi3-VideoCore，2026-12-02 ～ 2026-12-03。所有提交只在本地，没有 push。

## 1. 背景与目标

vpu-boot 是我们自己写的 bootcode.bin，用来取代 start.elf。它由 VPU 初始化 HDMI、PV2 和 HVS 通道 1，在 dlist SRAM 第 0 字写一张单平面 list，然后放 ARM 运行。翻页时由 ARM 发 mailbox tag 0x48020，再由 VPU 去改 list 里的指针字（9ba741b）。

方案 B（cmdline `vpunative=1`，a52c833）的目标是：在 vpu-boot 下也让 ARM 自己写 HVS dlist。这样才能做多平面（桌面、摄像头叠加、硬件光标，见 5e066d4），也不用每次都经过 VPU 代写。

## 2. 现象

在 cmdline 加上 `vpunative=1`，启动 explorer 后板子死机：串口没有任何输出，只能断电。去掉 `vpunative=1` 就一切正常。

## 3. 排查工具

| 提交 | 工具 | 用途 |
|---|---|---|
| 9b22f52 | `vstep()` / `vwatch()`：接管的每一步打印一行，并等 UART 发完（`uart_drain`） | 死机前的最后一行就是卡住的那一步 |
| d7f8ec2 | `make VC4NATIVE=hvsreg` 和 `VC4NATIVE=dlrw` 最小写入实验内核：只写一个字，而且写回刚读出的值 | 区分“写寄存器卡”还是“写 dlist 才卡”，并且不改变屏幕内容 |
| dacccef | `vc4regs=1`：接管前转储约 100 个 PLL/HDMI/PV/HVS 寄存器，外加 HD/HDMI/PV2/HVS 窗口 | 对比 vpu-boot 和 start.elf 下的寄存器差异 |
| bd85068 | vpu-boot 串口打印 `vpu-boot ECTRL=… BRESP=… build <rev>: DISPECTRL before/after/at ARM release` | 确认卡上用的是哪个 bootcode |
| 21855f8 | `bcm2835_dma_poke()`：用 DMA 写一个字，100 ms 超时 | DMA 写不完只会卡住 DMA 通道，CPU 不会卡，所以可以安全地探测危险地址 |

内核启动时会打印 `kernel image built: <时间>`，用它确认卡上跑的是哪个内核。vpu-boot 按卡上 config.txt 里的 `kernel=` 加载内核（这张卡是 `kernel8-xv6_wifi.img`），没写这一行才加载 `kernel8.img`。

## 4. 时间线

### 4.1 定位到“ARM 的第一次 store”（12-02 上午）

加了 vstep 的内核显示，卡在 `vc4-step: dlist write word 32`，也就是 ARM 往 dlist SRAM 写第一个字时。store 指令一直不返回，这个核就停在那里。其他核还活着，但系统很快整体停住。

d7f8ec2 准备了 hvsreg 和 dlrw 两个实验内核。8f8499b 加了第一个嫌疑点：DISPECTRL（HVS 0x0c）bit31。start.elf 下这个寄存器是 0x71bf0000，vpu-boot 下是 0x813f0000，bit31 的含义是 SECURE_MODE。

### 4.2 第一个嫌疑：DISPECTRL bit31 SECURE_MODE（12-02 下午～晚上）

- **用户板测**：bit31 置位时，ARM 写 HVS 卡死，而 ARM 自己清不掉 bit31，因为清它这一下本身也是写 HVS。
- **8f4352b**：vpu-boot 下如果 bit31 置位并且 `vpuectrl=0`，就拒绝接管，回退到 VPU 写的 list，不会死机。板上确认生效：不卡，光标改用软件画。
- **68dc9d3**：`make -C vpu-boot nosecure` 生成 `out/bootcode-nosecure.bin`，在 VPU 一侧清掉 bit31，再放 ARM。

**板测**（`bootcode-nosecure.bin` 加完整内核）：串口显示 `HVS_ECTRL=13f0000`，bit31 已清，内核也开始接管了，但仍然卡在 `dlist write word 32`。

**结论：bit31 不是原因，至少不是唯一原因。**

### 4.3 区分寄存器和 dlist（12-03 凌晨）

**第 1 次**：`bootcode-nosecure.bin` 加 hvsreg 内核，只写回 DISPBKGND1。

```
vc4-step: hvsreg: DISPBKGND1 read 80000000
（卡死）
```

读正常，把同一个值写回寄存器就卡死。

**结论：ARM 往 HVS 写任何东西都卡，不只是写 dlist。**

### 4.4 第二个嫌疑：HVS 全局控制寄存器和 start.elf 不同

两边差得最大的是 DISPCTRL：vpu-boot 下是 800c0000，start.elf 下是 9a0c0fff。58cbff1 新增 `bootcode-nosecure-fw.bin`，放 ARM 之前把 DISPECTRL 写成 71bf0000、DISPCTRL 写成 9a0c0fff，和 start.elf 一模一样。

**第 2 次**：fw bootcode 加 dlrw 内核。

```
HVS_CTRL=9a0c0fff HVS_ECTRL=71bf0000   ← 已经和 start.elf 一致
vc4-step: dlrw: dlist word 32 read 355337fe
（卡死）
```

**结论：HVS 自己的控制寄存器排除，问题在 HVS 外面。**

中间有两次跑错了组合，从日志就能看出来：

- 一次 bootcode 不对。fw 版下 HVS_CTRL 应该是 9a0c0fff，那次读到的是 800c0000。
- 一次内核不对。最后一行是 `dlrw:` 而不是 `vc4-probe:`，`kernel image built` 显示 01:07:30，而探针内核是 01:15:06。

这两行就是用来核对卡上文件的。

### 4.5 探针：DMA 和 CPU，HVS 和其他显示外设（21855f8）

把 hvsreg 内核改成按从安全到危险的顺序写五次，每次都写回原值：

1. DMA 写 HVS 的 DISPBKGND1
2. DMA 写 dlist 第 32 字
3. CPU 写 PV2 的 INTEN（0x7e807024）
4. CPU 写 HD 的 VID_CTL（0x7e808038）
5. CPU 写 HVS 的 DISPBKGND1

**A**（fw bootcode 加探针内核）：

```
vc4-probe: DMA write HVS DISPBKGND1=80000000: done cs=10f8000a debug=4018400, reads 80000000
vc4-probe: DMA write dlist word 32=755335ff: done cs=10f8000a debug=4018400, reads 755335ff
vc4-step: probe: PV2 INTEN written, reads 0
vc4-step: probe: HD VID_CTL written, reads 80000000
vc4-step: hvsreg: DISPBKGND1 read 80000000
（卡死）
```

**结论**：

- HVS 本身可以写：VC 一侧的 DMA 写寄存器和 dlist 都成功，回读也正确。
- ARM 到 VC 的总线整体没问题：CPU 写 PV2 和 HDMI 都正常。
- **只有“ARM CPU 写 HVS”这一条路不通。**

### 4.6 第三个嫌疑：总线桥 BRESP（af1db11）

vpu-boot 放 ARM 之前，照 rpi-open-firmware 的 bridgeStart，按一张表循环改 ARM_CONTROL0 的 BRESP 位。表里的值是 0x10、0x14、0x18、0x1C，最后回到 0。但掩码只清 0xc 两位，0x10 这一位写上后就一直留着，所以放 ARM 时 C0=0xA253。BRESP 管的是写响应，这和“能读不能写”对得上。

`make -C vpu-boot bresp` 生成 `bootcode-bresp(-fw).bin`，把掩码改成 0x1c。

**B**（bresp-fw bootcode 加探针内核）：串口显示 `vpu-boot ECTRL=fw BRESP=1c`，C0=0xA243，bit4 确实清掉了。但第 5 步 CPU 写 HVS 依然卡死。

**结论：BRESP 也排除。**

## 5. 原因（目前的认识）

vpu-boot 下，ARM CPU 发往 HVS（0x7E400000 段）的写事务得不到完成响应，store 一直挂着，发出它的那个核就停住了。下面这些都已经排除：

- HVS 的 DISPCTRL/DISPECTRL 状态
- ARM 到 VC 总线桥的 BRESP 设置
- 整条 ARM 到 VC 外设的写通路（PV2/HDMI 能写）

同一个 HVS，VC 内部的 DMA 能写，start.elf 下 ARM 也能写。所以差别应该在 start.elf 做了、vpu-boot 没做的某项 HVS 访问权限或总线路由设置，具体是哪个寄存器还不知道。这个问题留着以后再查，不影响现在的方案。

## 6. 解决方案：HVS 的写全部走 DMA（9aa46a3）

- **`bcm2835_dma_store(bus_dst, src, n)`**（kernel/drivers/dma/bcm2835-dma.c）
  - 专用 DMA 通道 5，不占桌面拷屏用的通道 4。
  - 一个控制块写 1 到 256 个连续字（`BCM2835_STORE_MAX`）。
  - 自旋锁加关中断，轮询完成，最多 2 毫秒，所以可以在 vblank 中断里调用，也可以在持有 `native.lock` 时调用。
  - 超时或出错时复位通道，返回 -1，打印 `bcm2835-dma: ch5 store … failed`。CPU 不会卡。
- **vc4_native**（kernel/drivers/gpu/drm/vc4/vc4_native.c）
  - `hvs_dma` 打开时，`hvs_write()` 写寄存器、`dl_w()` 写单个 dlist 字、`dl_wn()` 写连续多个字，都走 DMA。
  - 每次写都是同步的，原来“控制字最后写、扫描中不写上下文字”的顺序规则保持不变。
  - 光标移动时，位置和大小两个字用一次 `dl_wn`，指针和 pitch 各用一次 `dl_w`。
  - 接管前先用 DMA 把 DISPBKGND1 写回原值试一次，失败就不接管，回退到 VPU 的 list。
  - cmdline 开关：`hvsdma=1`（vpu-boot 下默认）走 DMA；`hvsdma=0` 回到 CPU 直接写，留给将来 CPU 能写 HVS 的情况。
  - start.elf 下不受影响，始终用 CPU 写。

**板测结果**（`bootcode-nosecure-fw.bin` 加 9aa46a3 内核，cmdline `vpunative=1 vpuectrl=0 vc4regs=1`）：

```
vc4-native: HVS stores by DMA channel 5 (hvsdma=1)
vc4-step: DMA store test DISPBKGND1, reads 80000000
vc4-step: dlist write word 20 … 37
vc4-dlist 32: 47007817 ff000000 42d00500 c0c0c0c0 c6000000 c0c0c0c0 1400 80000000
vc4-dlist 48: 47007817 ff000000 42d00500 c0c0c0c0 c6384000 c0c0c0c0 1400 80000000
vc4-step: DISPLIST1 now 20 … frame ok
vc4-drm: card0 native HVS/PV2 KMS, 1280x720, 2 scanout buffers, vblank page-flip
win32k: 1280x720 on native HVS/PV2 KMS, vblank page flip, hardware cursor, DMA copies
vc4-step: page flip, DISPLIST1 = 30 / 20
explorer: desktop up
```

vpu-boot 下第一次由 ARM 完整接管显示：720p，list 双缓冲翻页，HVS 硬件光标平面。

### 6.1 display list 双缓冲与硬件光标

下图逐字展开当前 HVS 通道 1 使用的一份列表。`DISPLIST1` 是“通道 1 的列表起点
寄存器”，而图中的 list 0/list 1 是驱动维护的两份软件列表，不能把这两组编号混为一谈。

![HVS 通道1的桌面平面、硬件光标和平面列表双缓冲](../svg/hvs-cursor-list.svg)

16 KiB dlist SRAM 由 HVS 的三个输出通道共享，共 4096 个 32 位 word。vpu-boot 启动时
在 word 0～7 留下一份单桌面列表，并令 `DISPLIST1=0`；内核接管后这八个 word 仍然存在，
但寄存器不再指向它，所以不会继续参与扫描。word 8～31 是给启动代码留下的安全间隔。
当前驱动使用两个按 16-word 对齐的区域：

```text
word  0.. 6  vpu-boot 的旧桌面 plane
word       7  END；内核接管后不再激活
word  8..31  保留
word 32..38  list 0：桌面 plane
word 39..45  list 0：cursor plane
word      46  END；word 47 为对齐空位
word 48..54  list 1：桌面 plane
word 55..61  list 1：cursor plane
word      62  END；word 63 为对齐空位
```

显示 list 0 时 `DISPLIST1=32`（日志以十六进制打印为 `0x20`）；显示 list 1 时为 48
（`0x30`）。翻页或增删平面先在未扫描的区域构造完整列表，再只切换这个起点寄存器；
普通光标移动不改变列表结构，只原地更新当前光标 plane 的位置、尺寸、指针和 pitch，
HVS 从下一帧开始使用新值。

## 7. 每次实验的组合和结论

| # | bootcode | 内核 | 结果 | 结论 |
|---|---|---|---|---|
| 0 | 默认（bit31=1） | 完整 | 卡在 dlist word 32 | ARM 写 HVS 卡死 |
| 0' | 默认 | 8f4352b | 拒绝接管，不卡 | 安全回退有效 |
| 1 | nosecure（ECTRL 13f0000） | 完整 | 卡在 dlist word 32 | bit31 不是原因 |
| 2 | nosecure | hvsreg | 卡在写 DISPBKGND1 | 写寄存器也卡 |
| 3 | nosecure-fw（CTRL 9a0c0fff/ECTRL 71bf0000） | dlrw | 卡在写 dlist | HVS 寄存器状态排除 |
| A | nosecure-fw | 探针 | DMA 写 HVS 成功，CPU 写 PV2/HD 成功，CPU 写 HVS 卡 | 只有 CPU 到 HVS 不通 |
| B | bresp-fw（C0 0xA243） | 探针 | 和 A 相同 | BRESP 排除 |
| ✓ | nosecure-fw | 9aa46a3（DMA） | 完整接管，硬件光标，翻页正常 | 方案可行 |

## 8. 经验

- **死机类问题先让日志“落地”**：每一步打印后等 UART 发完，最后一行就是卡点。
- **用不会卡 CPU 的方式探危险地址**：DMA 加超时。一次启动就能同时回答好几个问题，比一次只测一个假设快得多。
- **实验只写回读出的值**：屏幕内容不变，结果只取决于“写这个动作”本身。
- **每个产物都带可核对的标识**：bootcode 在串口打印 `ECTRL=… BRESP=… build <rev>`，内核打印 `kernel image built`。这次有两次组合跑错，都是靠这两行当场发现的。
- **先排除和 start.elf 的寄存器差异，再怀疑总线**：fw 变体把 HVS 控制寄存器设成和 start.elf 完全一样，一次就排除了一整类原因。

## 9. 后续

- 确认桌面没有闪烁，光标跟着鼠标走，第一次移动时出现 `cursor plane on: new list, DISPLIST1 switch`，camview 正常，长时间运行没有 `ch5 store failed`。
- 去掉接管时约 15 秒的 vstep/vwatch 等待，或者改成用 cmdline 打开。
- 摄像头叠加平面：list 间距改成 32 字，加 camview 缓冲 API 和翻页 ioctl。
- 可选：继续找 start.elf 放开 ARM 写 HVS 的那项设置，找到后就可以用 `hvsdma=0`。
- 相关文件：
  - vpu-boot/out/bootcode-{nosecure,nosecure-se,nosecure-pre,nosecure-fw,bresp,bresp-fw}.bin，用 `make -C vpu-boot nosecure` 和 `make -C vpu-boot bresp` 生成。
  - doc/svg/gen_hvs_vpuboot.py（vpu-boot 下的显示通路图，需要补上 DMA 写 HVS 这一条）。
