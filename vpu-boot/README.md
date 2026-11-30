# vpu-boot：自写 VPU 启动代码（替换 bootcode.bin / start.elf）

BCM2837 的 Boot ROM 固化在芯片里，上电后一定会从 SD 卡第一个 FAT 分区读取
`bootcode.bin`，载入 128 KiB L2 缓存，让 VPU core 0 从偏移 0x200
（地址 0x80000200）开始执行。此时 VPU 跑在 19.2 MHz 晶振上，SDRAM 尚未初始化。
这里的目标是用自己的 `bootcode.bin` 接管这一级，最终不再需要 `start.elf`。

## 路线

| 步骤 | 内容 | 状态 |
| --- | --- | --- |
| 1 | 串口：区分 VPU 核，VPU 时钟切到 19.2 MHz 晶振，GPIO14/15 走 mini UART，打印启动信息并回显 | 第 3 版，待上板 |
| 2 | VPU 读 SD 卡（SDHOST）与 FAT32，读出一个文件 | 待做 |
| 3 | PLLC 升频，VPU 切到高主频，UART 波特率随之调整 | 待做 |
| 4 | LPDDR2 SDRAM 初始化（参考 rpi-open-firmware sdram.c） | 待做 |
| 5 | 把 kernel8.img 读入 SDRAM，配置 ARM 以 AArch64 启动并释放复位 | 待做 |
| 6 | xv6 接管原 start.elf 的工作：时钟、电源域（PM/CM 直写）、HDMI | 待做 |

## 工具

- `vpuasm.py`：两遍扫描的小型 VPU 汇编器，只实现 stage-1 用到的指令形式。
  每种编码都与官方 bootcode.bin 的反汇编结果核对过。
- `vc4dis.py`：表驱动反汇编器，读取 hermanhermitage 的 `videocoreiv.arch`。
  `make` 会生成 `bootcode.dis`，用来逐条检查编码。
- `stage1.py`：第 1 步的程序本身（Python 描述的汇编）。

## 上板测试（第 1 步）

1. 插上 SD 卡（macOS 挂载为 `/Volumes/bootfs`），在仓库根目录执行 `make vpuboot`。
   它会生成 `vpu-boot/bootcode.bin` 并拷到 SD 卡；第一次执行时会把官方文件备份成
   `bootcode.bin.orig`，之后不再覆盖这个备份。挂载点不同就加 `RPI3_BOOTFS=...`。
2. 弹出 SD 卡，插回树莓派。
3. USB 串口接 GPIO14（TXD）、GPIO15（RXD）、GND，终端设置为 115200 8N1。
4. 上电，预期看到：

```
xv6 VPU stage-1 (mini UART, VPU on 19.2 MHz crystal)
  VPU version        = 0x........
  PM_RSTS            = 0x........
  ROM CM_VPUCTL      = 0x........
  ROM CM_VPUDIV      = 0x........
  echo mode: type on the console
```

之后在终端里敲的字符会被原样回显。

- 第 1 版用 mini UART，它的时钟就是 VPU 主频，实测只打印出一串 `?`，说明 Boot ROM
  交出控制权时 VPU 不在 19.2 MHz。第 2 版改用 PL011，并像 rpi-open-firmware 那样给它
  单独配置 CM_UART 时钟（晶振 19.2 MHz / 6.4 = 3 MHz），波特率不再依赖 VPU 主频。
  打印出来的 CM_VPUCTL/CM_VPUDIV 能告诉我们 Boot ROM 实际把 VPU 配成了什么时钟。
- 第 2 版在真机上完全没有输出。第 3 版（当前）先把 VPU 自己的时钟切到 19.2 MHz 晶振
  （CM_VPUCTL/CM_VPUDIV，寄存器顺序与 rpi-open-firmware 切 PLLC 时相同），再用第 1 版已经
  证明接线正确的 mini UART，波特率因此是确定的 114286。切换前会先保存 Boot ROM 的
  CM_VPUCTL/DIV 并打印出来。`make vpuboot UART=pl011` 仍可构建 PL011 版本，
  其时钟管理器配置已改为先关闭、等 BUSY 清零再设置。
- 恢复：`make vpuboot-restore`，或者手动把 `bootcode.bin.orig` 改回 `bootcode.bin`。rpi3 没有启用签名校验，不会变砖。
- 这一步不会加载 start.elf，也不会启动 ARM，所以 xv6 不会运行。

## 测 VPU 真实时钟：`make vpuboot UART=sweep`

第 3 版在真机上仍然输出 `?`，说明把 VPU 切到晶振没有生效（或者 mini UART 的时钟不是我们
以为的那个）。扫描版不切时钟，而是让 mini UART 依次用 MU_BAUD = 10…699 各发一行：

```
xv6-vpu MU_BAUD=0x000000NN ROM CM_VPUCTL=0x........ CM_VPUDIV=0x........
```

终端保持 115200。大部分行是乱码，只有 MU_BAUD 与真实时钟相符的那几行能读出来，于是

    VPU 时钟 ≈ 115200 × 8 × (MU_BAUD + 1)

MU_BAUD ≥ 33 以后相邻两档相差不到 3%，在串口容差以内，所以 19 MHz 到约 650 MHz 之间的
任何时钟都至少有一行可读。扫完一轮会从头再扫。

### 第 4 版：修 puthex 死循环

扫描版在真机上输出同一个字符 `)` 无穷无尽。原因不在时钟：puthex 用 `sub r4,1; bne` 收尾，
而 VPU 的 ALU 指令不改标志位，bne 看到的还是前面某次 cmp 的结果，于是 puthex 永远在打印 `0`，
扫描也停在 MU_BAUD=10 没动过。前几版的 `???` 很可能也是这个原因（banner 之后打印版本号时就卡住了）。
第 4 版在分支前加了 `cmp r4,0`。以后写循环一律用 cmp/btest 设置标志位。

## 直接测时钟：`make vpuboot UART=probe`

修好 puthex 后，扫描版在 MU_BAUD 10…699 范围里仍然没有一行能读，乱码里的低电平越拖越长，
说明从一开始 mini UART 就比 115200 慢，VPU 时钟可能低于 10 MHz（或者 mini UART 并不由它驱动）。
probe 版完全不依赖 VPU 时钟：GPIO14 设为普通输出，用 1 MHz 系统定时器（ST_CLO）按绝对时刻
翻转电平，软件模拟 115200 8N1。每秒打印一行：

```
xv6-vpu probe LOOP100K_US=0x........ MU16_US=0x........ ROM CM_VPUCTL=0x........ CM_VPUDIV=0x........ VER=0x........
```

- LOOP100K_US：10 万次延时循环（nop/add/cmp/bne）用掉的微秒数。
- MU16_US：mini UART 在 MU_BAUD=100 下发 16 个字节（160 位）用掉的微秒数，
  所以 mini UART 的时钟 = 8 × 101 × 160 / MU16_US MHz = 129280 / MU16_US MHz，
  需要的 MU_BAUD = 时钟 / (8 × 115200) − 1。
- 如果连这一版都没有输出，说明系统定时器在 Boot ROM 交接时没有走（或 GPIO 写不进去）。

### probe 结果（Pi 3 真机）与第 5 版

```
xv6-vpu probe LOOP100K_US=0x000065BA MU16_US=0x00001AA2 ROM CM_VPUCTL=0x00000241 CM_VPUDIV=0x00001000 VER=0x04000140
```

- MU16_US = 6818 µs → mini UART 时钟 = 129280 / 6818 ≈ 18.96 MHz，即 19.2 MHz 晶振（差 1% 是测量开销）。
- Boot ROM 交接时 CM_VPUCTL = 0x241（SRC=1 晶振），CM_VPUDIV = 0x1000（整数分频 1）：VPU 本来就跑在 19.2 MHz。
- 10 万次延时循环 26042 µs，即每次约 5 个周期。

所以 MU_BAUD=20 一直是对的。之前看不到字的原因是：banner 只在上电瞬间打印一次，那时串口终端还没打开
（扫描版前几档同理，几毫秒就过去了）；再加上 puthex 的死循环 bug。
第 5 版的报告每秒重复一次，直到收到按键才进入回显。

## 第 2 步：VPU 直接读 SD 卡（第 6 版，`make vpuboot`）

`sdvpu.py` 按 ARM 侧 `kernel/drivers/mmc/host/sdhost.c` 的流程，生成 VPU 版的 SDHOST 驱动（轮询 PIO，
系统定时器计超时）：

1. GPIO48–53 → ALT0，CMD/DAT0–3 上拉；reset_host；400 kHz（19.2 MHz / 48）。
2. CMD0 → CMD8(0x1AA) → ACMD41 循环 → CMD2 → CMD3（RCA）→ CMD7；SDSC 卡再发 CMD16。
3. 数据时钟 19.2 MHz / 4 = 4.8 MHz，1 位总线，SLOW_CARD。
4. CMD17 读 LBA 0（MBR）到 L2 0x80010000，取分区 1 的类型和起始 LBA；再读分区 1 的引导扇区到 0x80010200。

报告每秒重复，多了这几行：

```
  SD step=0x00000000 HSTS=0x... CMD=0x... OCR=0x........ RCA=0x....0000
  MBR sig=0x0000AA55 p1 type=0x0000000C lba=0x00002000
  p1 boot sig=0x0000AA55 fs='FAT32   '
```

step=0 表示全部成功；否则 step 是失败的那一步：0x1nn 为命令 nn 失败（0x108 = CMD8，0x129 = ACMD41，
0x141 = ACMD41 超时，0x133 = RCA 为 0，0x170/0x171 = 读 MBR/引导扇区），HSTS/CMD 是失败时的寄存器值。
VPU 时钟不再切换（Boot ROM 已经是晶振 / 1）；需要时用 `VPU_TO_OSC=1 make vpuboot`。

## 第 3 步：FAT32 找 kernel8.img（第 7 版）

第 6 版真机结果：`RCA=0x59B40000`，`MBR sig=0xAA55 p1 type=0x0C lba=0x4000`，
`p1 boot sig=0xAA55 fs='FAT32   '`，SDHOST 驱动工作正常。

第 7 版接着解析 BPB（只支持 512 字节扇区）：fat_lba = p1_lba + 保留扇区，data_lba = fat_lba + FAT 数 × FAT 大小；
扫描根目录簇链里的短文件名项，找到 `KERNEL8 IMG`；读它的第一个扇区（arm64 Image 在 0x38 处的
magic 应为 0x644D5241，即 "ARM\x64"）；再沿 FAT 走完簇链，统计簇数（FAT 扇区有一项缓存）。
新增报告行：

```
  KERNEL8.IMG cluster=0x... size=0x... clusters=0x... spc=0x... magic@0x38=0x644D5241
```

失败码：0x201 扇区不是 512 字节，0x202 根目录没有 kernel8.img，0x203 根目录簇链结束，0x204 簇号非法；
0x172/0x173/0x174 是读根目录 / 内核首扇区 / FAT 扇区失败。clusters × spc × 512 应 ≥ size。

## 第 4 步：按 config.txt 的 kernel= 找内核（第 8 版）

第 7 版真机结果：kernel8.img size=0x98C627，簇链 0x1319 = ⌈size/2048⌉，FAT 读取正确；
但 0x38 处不是 "ARM\x64"，因为卡上的 kernel8.img 不是 xv6——xv6 装在 `kernel8-xv6_wifi.img`，由
config.txt 的 `kernel=` 指定。

第 8 版和官方固件一样先找 config.txt（读第一簇，最多 4 个扇区），取第一行以 `kernel=` 开头的值
（没有就用 kernel8.img），再在根目录按长文件名（LFN，取 UCS-2 低字节）或 8.3 名字查找，比较不区分大小写。
报告行：

```
  kernel cluster=0x... size=0x... clusters=0x... spc=0x...
  word0=0x... word@0x38=0x... config=0x00000002 ... kernel='kernel8-xv6_wifi.img'
```

config=0 没找到 config.txt，1 找到但没有 kernel= 行，2 用了 kernel= 的值。
注意：只取第一条 kernel= 行，不处理 `[pi4]` 这类分段条件。

## 第 5 步：SDRAM 初始化 + 把内核读进内存（第 9 版）

第 8 版真机结果：config=2，kernel='kernel8-xv6_wifi.img'，size=0x483D0，145 簇，
word0=0xAA0003F5（`mov x21, x0`），长文件名和 config.txt 解析都正确。

`sdram_vpu.py` 是 rpi-open-firmware `sdram.c` 的手工移植（**GPL-2.0-or-later**，见文件头；
寄存器地址取自 Broadcom 以 BSD-3 发布的头文件）。流程：

1. PM_SMPS / A2W_SMPS_LDO 供电，A2W_XOSC_CTRL 打开 DDR 时钟。
2. CM_SDC 用晶振，复位 PHY 和 DLL，写入低频参数，等 SDUP。
3. LPDDR2 模式寄存器：MR2=4（RL 6 / WL 3），地址/数据 PVT 校准，ZQ 校准（MR10），MR3=3。
   BCM2837（VPU id 0x14）用 dq_slew=2。
4. 读 MR5（厂商）和 MR8（容量：0x58 = 1 GB，0x18 = 512 MB）。
5. APHY 主 DDR PLL 设为 400 MHz，按容量写 SA/SB/SC/SD/SE/PT1/PT2 正式时序，重新锁 DLL，启动控制器。
6. 自检：在 0xC0000000 + {0, 0xFF00000, 0x1FF00000, 0x2FF00000, 0x3FF00000} 各写读 16 KB。

与原版不同：所有等待都有 1 秒超时；失败记录步骤码 0x3nn（报告里的 SDRAM step）；VPU 不切 PLLC，
仍跑 19.2 MHz（SDRAM 时钟与 VPU 时钟无关）。

SDRAM 和 SD 都成功后，沿 FAT 簇链把整个内核读到 0xC0080000（ARM 物理地址 0x80000，非缓存别名）。
报告新增：

```
  SDRAM step=0x00000000 MR5=0x... MR8=0x00000058 SD_CS=0x... bad@0x... =0x...
  load step=0x00000000 bytes=0x... word0@0xC0080000=0xAA0003F5
```

MR5 厂商：1 Samsung，2 Qimonda，3 Elpida，4 Etron，5 Nanya，6 Hynix。bad@/= 只在自检失败（0x330–0x334）时有意义。
load step：0 成功，0x176 读扇区失败，0x177 簇号非法。

## 第 6 步：启动 ARM 运行 xv6（第 10 版）

第 9 版真机结果：SDRAM step=0，MR5=3（Elpida），MR8=0x58（1 GB），自检通过；
内核 0x48800 字节读到 0xC0080000，word0 读回 0xAA0003F5。

第 10 版：报告每秒刷新时按任意键，若内核已在 SDRAM 中就启动 ARM（否则仍进入回显）：

1. 核心时钟切到 PLLC：VCO 2 × 19.2 × 52.083 = 2000 MHz（ANA1 bit 14 是反馈预分频，频率翻倍），CORE0 /2 = 1000 MHz，CM_VPUDIV 4 → **250 MHz**
   （xv6 的 UART 与 SDHOST 驱动都按 config.txt 的 core_freq=250 写死）；系统定时器改由晶振 /19.2 驱动。
2. 用系统定时器测 mini UART 发 160 位的时间，算出新的 MU_BAUD（250 MHz 时应为 517 µs、MU_BAUD 270），
   之后的输出仍是 115200。
3. `armstub_vpu.S`（自写）放到 ARM 物理 0：设 CNTFRQ=19.2 MHz、CPUECTLR.SMPEN、本地定时器用晶振，
   四个核都跳到 0x80000，x0=0（无设备树，xv6 用内置内存布局；xv6 的 entry.S 自己从 EL3 降到 EL1，
   副核等 secondary_release）。
4. ARM_TRANSLATE 把 ARM 0–0x3E000000 映射到 SDRAM、0x3F000000 映射到外设；ARM_CONTROL0 设 AArch64、
   1 GB、外设访问；PLLB 设 ARM 时钟；PM_PROC 给 ARM 电源域上电；循环 BRESP 后释放 REQSTOP，ARM 开始取指。
   这部分来自 rpi-open-firmware 的 ArmControl/PowerManagement（`arm_vpu.py`，GPL-2.0-or-later）。
5. VPU 打印 `ARM step`（0 成功，0x401 POWOK 超时，0x402 MRDONE 超时）后进入空循环，把 UART 交给 xv6。

已知限制：没有 VPU 侧的 mailbox 服务（xv6 的 mbox 调用会超时返回失败，帧缓冲、V3D 等功能不可用），
也没有给 IMAGE/USB 电源域上电，所以 USB 暂时不可用。

第 10 版初版把 CM_VPUDIV 写成 2（漏算了 ANA1 bit 14 的 ×2），VPU 被设到 500 MHz，按键后立即失控重启；已改回原版的 4。

## 第 7 步：IMAGE / USB 电源域（第 11 版）

第 10 版真机结果：**xv6 在没有官方固件的情况下启动**——mini-uart、memblock（内置布局）、buddy、slab、
sdhost（SDHC 4 位，分区 p1–p3）都正常；随后 dwc2 访问 0x3F980040 时同步外部中止（ESR 0x96000010）
panic，因为 USB 控制器所在的 IMAGE/USB 电源域没有上电（原来由 start.elf 响应 mailbox 完成）。

第 11 版在启动 ARM 前照 rpi-open-firmware 的 PEStartPlatform 处理电源：USB 域关 → IMAGE 域两轮
POWUP/POWOK（CFG 1→3）、ISPOW/MEMREP/MRDONE/ISFUNC → PERII 复位 → USB 域开 → USB PHY 时钟
（A2W_XOSC_CTRL.USBEN、CM_TDCLKEN.USBDFT）。报告新增 `power IMAGE/USB step`（0 成功，0x411–0x414 失败）。
尚未做：USB PHY 的 MDIO 设置和 LAN_RUN（板型相关），VPU 侧 mailbox 服务，EMMC（WiFi）时钟。

## 第 8 步：VPU 上的 property mailbox 服务（第 12 版）

第 11 版真机结果（Pi 3B+）：dwc2 不再中止，FAT32 boot 分区和 xv6 根文件系统（mmcblk0p2）挂载成功；
在摄像头探测时停住，前面的 mailbox 请求全部超时（每次 1 秒）。

第 12 版启动 ARM 后，VPU 不再空转，而是作为"迷你 start.elf"轮询 ARM→VPU 信箱（ARM_1_MAIL1，
0x7E00B9A0），在原缓冲区里应答第 8 通道的标签，再把同一个字写回 VPU→ARM 信箱（ARM_1_MAIL0）。
`mbox_vpu.py` 支持：固件版本、板型/版本号（0xA020D3，3B+）、序列号、ARM/VC 内存、电源状态读/写、
时钟（CORE/EMMC/V3D 250 MHz，UART 48 MHz，ARM 470 MHz）、温度、QPU/电源域、GPIO 扩展器读写/配置
（只应答成功，尚未真正驱动扩展器）。其余标签不置响应位，驱动按失败处理。

## 第 9 步：GRAFX / V3D 电源域（第 13 版）

第 12 版真机结果：VPU 只应答了 dwc2 的 USB 上电请求，之后所有请求都超时。调试块（ARM 物理
0xF00：心跳、请求计数、阶段、最后的标签、最后一次轮询的 ST 值）显示，VPU 在 v3d 驱动启动时停止轮询，
大约是 v3d 发出第一个 mailbox 请求前 4 ms。那时 ARM 正在 `ident_ok()` 里读 V3D 寄存器，而 V3D 还没有上电。
读一个没上电的模块会卡住总线，VPU 随之停住（关 VPU 中断不起作用）。

第 13 版在启动 ARM 之前，按 Linux `bcm2835-power.c` 的流程给 GRAFX 域上电：
1. POWUP，等 POWOK，再做 ISPOW / MEMREP / ISFUNC。
2. V3D 时钟设为 PLLC_CORE0 / 4 = 250 MHz，在复位状态下先给一个时钟脉冲。
3. 释放 V3DRSTN。
4. 打开 ASB 主、从桥。

报告里多一行 `power GRAFX/V3D step=0x…`：0 表示成功，0x421/0x422 表示上电超时，0x423/0x424 表示 ASB 没有应答。
