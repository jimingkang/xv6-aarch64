# vpu-boot：自写 VPU 启动代码（替换 bootcode.bin / start.elf）

BCM2837 的 Boot ROM 固化在芯片里，上电后一定会从 SD 卡第一个 FAT 分区读取
`bootcode.bin`，载入 128 KiB L2 缓存，让 VPU core 0 从偏移 0x200
（地址 0x80000200）开始执行。此时 VPU 跑在 19.2 MHz 晶振上，SDRAM 尚未初始化。
这里的目标是用自己的 `bootcode.bin` 接管这一级，最终不再需要 `start.elf`。

## 路线

| 步骤 | 内容 | 状态 |
| --- | --- | --- |
| 1 | 串口：区分 VPU 核，GPIO14/15 切 mini UART，打印启动信息并回显 | 本次完成（未上板） |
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

1. 在 SD 卡启动分区里把官方 `bootcode.bin` 改名备份，例如改成 `bootcode.bin.orig`。
2. `make -C vpu-boot`，把生成的 `vpu-boot/bootcode.bin` 拷到 SD 卡根目录。
3. USB 串口接 GPIO14（TXD）、GPIO15（RXD）、GND，终端设置为 115200 8N1。
4. 上电，预期看到：

```
xv6 VPU stage-1: hello from VideoCore IV (19.2 MHz, no SDRAM yet)
  VPU version = 0x........
  PM_RSTS     = 0x........
  echo mode: type on the console
```

之后在终端里敲的字符会被原样回显。

- 看到乱码：说明 Boot ROM 交过来时 VPU 主频不是 19.2 MHz。可以试 9600 等其他波特率，
  或者把串口打印的寄存器值发出来再调 `CLOCK`。
- 恢复：把 `bootcode.bin.orig` 改回 `bootcode.bin` 即可。rpi3 没有启用签名校验，不会变砖。
- 这一步不会加载 start.elf，也不会启动 ARM，所以 xv6 不会运行。
