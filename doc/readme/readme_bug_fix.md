# xv6-rpi3 运行时故障与修复记录

本文件只记录系统实际运行时遇到的问题，并按“现象 → 复现/日志 → 根因 → 修复 →
验证”的顺序整理。设备架构、协议原理和移植过程不放在这里，而归入相应专题
文档。尚未经过真机验证的判断必须明确标记，不能写成已经解决。

## SSH 远程终端逐字符回显缓慢

### 现象

SSH 已经能够完成密钥交换、密码认证并建立 PTY shell，但是远程输入时，字符经常延迟约 100～300 ms 才显示。连续输入时表现为字符断续出现，命令输出通常比本地串口慢得多。

这不是 SSH 客户端本地回显问题。SSH 终端默认由服务端 PTY 回显，因此每个按键都必须完成下面的路径：

```text
客户端按键
  -> 无线帧到达网络设备
  -> xv6 CPU 处理网卡接收
  -> TCP 接收并唤醒 sshd
  -> SSH 解密 CHANNEL_DATA
  -> 写入 PTY master
  -> PTY 行规程产生字符回显
  -> sshd 读取 PTY master
  -> SSH 加密 CHANNEL_DATA
  -> TCP 发送
  -> 客户端显示
```

### 根因一：早期网络设备只有每 100 ms 才被轮询

早期 ARM Generic Timer 周期为 100 ms，CPU0 在每次 timer IRQ 中调用：

```c
netdev_poll_all();
net_tcp_tick();
```

当时的 Wi-Fi 接收路径依赖该轮询。一个刚到达的按键平均需要等待约50 ms，最坏
等待接近100 ms，返回的回显还可能再等待一个轮询周期。

### 根因二：TCP `write()` 同步等待 ACK

原来的 `net_tcp_write()` 只有一个未确认发送槽。调用者发送一个 TCP 段后，会执行：

```c
while(c->tx_unacked && !c->tx_failed)
  sleep(c, &c->lock);
```

因此 `write()` 不是“数据复制到 socket 发送缓冲后返回”，而是“对端确认后才返回”。PTY 的单字符回显会形成很小的 SSH 包，每个小包都可能支付一次完整网络往返时间。

加密 SSH 包还包含密文和 32 字节 HMAC。即使连续调用两次 `write()`，第二次也会被前一个未确认段阻塞。

### 修复

#### 1. Timer 保留 100 ms xv6 tick，网络维护改用 delayed work

硬件 Timer 以 10 ms 为 workqueue 时基，但每累计 10 次才形成一个 xv6 `ticks`：

```text
10 ms hardware timer IRQ
  +-> workqueue_timer_tick()   推进 delayed-work 时钟
  +-> divider == 10 ?
        +-> ticks++            每 100 ms
        +-> scheduler preempt  每 100 ms
```

所以 `sleep(n)`、`uptime()` 和进程抢占仍采用原来的 100 ms 语义。TCP 重传使用
`net_wq` 的 ordered delayed work，Timer hard IRQ 不再直接运行 TCP 或设备驱动。

#### 2. 添加 TCP 异步发送队列

修改 `kernel/net/net.c`，每条 TCP 连接增加 8 KiB `txq`：

```text
user write()
  -> copyin 到 txq
  -> 如果当前没有未确认段，立即启动一个 MSS 段
  -> write() 在数据成功入队后返回

TCP ACK
  -> 释放当前重传槽
  -> 从 txq 启动下一个 MSS 段
  -> 唤醒等待发送队列空间的 writer
```

仍然只允许一个 TCP 段处于未确认状态。这保留了当前简化 TCP 的 stop-and-wait
重传模型，但用户进程不再为每个小包同步等待 ACK。

队列相关行为：

- 阻塞 socket：仅在 8 KiB 队列装满时睡眠；
- 非阻塞 socket：写入当前可用空间后立即返回，队列满时返回 `-1`；
- `EPOLLOUT`：发送队列存在空间时就绪，不再要求网络上完全没有未确认段；
- `close()`：等待队列与当前未确认段全部排空，再发送 FIN；
- 重传最终失败：清空发送队列、设置 `tx_failed` 并唤醒等待者；
- 对端已经发送 FIN 的 `TCP_CLOSE_WAIT` 状态仍允许排空此前入队的数据。

#### 修复后的交互延迟

BCM43455 的接收现在由 SDIO DAT1 IRQ 立即触发，TCP 小包写入发送队列后立即
返回，不再把固定轮询周期和一次 TCP ACK 往返串行加入每个字符的处理路径。

目前 TCP 仍有以下限制：

- 同一连接最多只有一个在途 TCP 段；
- 没有拥塞窗口、滑动发送窗口和 RTT 自适应 RTO；
- 大量输出填满 8 KiB 队列后仍会产生背压，这是预期行为。

### 验证

代码必须先通过：

```sh
make kernel/kernel8-xv6_wifi.img
```

安装到 BOOTFS 并启动后：

```sh
ssh root@192.168.0.201
```

检查项目：

1. 单个字符应基本立即回显，不再呈现固定约 100 ms 的阶梯延迟；
2. 快速输入一整行不应丢字、乱序或重复；
3. `ls -l /bin` 等多行输出不应导致连接挂死；
4. 上下箭头历史、退格和回车的 PTY 行规程仍正常；
5. 空闲超过 TCP 重传周期后连接仍可继续交互；
6. 退出 shell 后 SSH channel、TCP FIN 和进程回收正常。

---

## SSH 中执行 `ps`，结果却输出到串口

### 现象

通过 SSH 登录后执行：

```sh
ps
```

SSH 客户端看不到进程列表，而连接在 Mini UART 上的 minicom 能看到输出。普通
`ls`、`cat` 等命令仍能在 SSH 客户端显示。

### fd、PTY 与 console 的关系

进程的输出位置由文件描述符指向的文件对象决定，而不是由“这个进程是否由
sshd 创建”决定。

SSH shell 创建时，`sshd`把子进程的三个标准fd复制到PTY slave：

```text
shell fd 0/1/2
  -> PTY slave
  -> PTY master
  -> sshd
  -> SSH_MSG_CHANNEL_DATA
  -> SSH客户端
```

因此普通用户态`printf()`最终调用`write(1, ...)`，输出会经过PTY送到SSH客户端。

串口登录进程的标准fd则绑定到`/dev/ttyS0`或`/dev/console`：

```text
login/sh fd 0/1/2
  -> /dev/ttyS0 或 /dev/console
  -> console字符设备
  -> Mini UART
  -> minicom
```

`/dev/tty`表示调用进程的控制终端：串口会话通常指向`ttyS0`，SSH会话指向该
会话的PTY slave。`/dev/console`则是系统console；当前平台最终连接Mini UART。

### 根因

旧`/bin/ps`没有通过标准输出打印，而是调用专用系统调用：

```text
/bin/ps
  -> ps() syscall
  -> sys_ps()
  -> procdump()
  -> kernel printf()
  -> console/Mini UART
```

内核`printf()`直接写系统console，不查看调用进程的fd 1。因此它绕过PTY和SSH
channel。即使`ps`是从SSH shell启动，输出也必然出现在串口。

### 修复

`sys_ps()`不再调用`procdump()`；它把进程快照格式化到内核临时缓冲区，再复制到
用户缓冲区。`/bin/ps`随后使用`write(1, ...)`输出：

```text
/bin/ps
  -> ps(buffer, size) syscall
  -> proclist()格式化快照
  -> copyout到用户缓冲区
  -> write(fd 1)
  -> fd 1
  -> PTY slave/master
  -> sshd channel
  -> SSH客户端
```

`procdump()`仍独立保留为内核诊断接口；串口输入`Ctrl-P`仍可直接打印进程表，
即使文件系统、PTY或用户进程已经异常也能使用。

### 验证

重新生成并安装包含新版`/bin/ps`的xv6文件系统后：

```sh
ssh root@192.168.0.201
ps
```

SSH客户端应看到类似：

```text
PID STATE NAME
1 sleeping init
2 sleeping kworker
```

同时串口不应出现这次`ps`的列表。串口按`Ctrl-P`时，内核诊断列表仍应只在
console上显示。

---

## 启动时 `panic: balloc: out of blocks`

### 现象与根因

系统完成设备和VFS初始化后，在`init`创建`/dev`、`/etc`配置或SSH主机密钥时
panic。旧配置的`FSSIZE=1000`，即原生xv6文件系统只有约1 MiB；新增用户程序
打包后已经占用约986个块，剩余空间不足以完成首次启动写入。

SD卡分区即使有400 MiB也不能解决该问题，因为可分配块数来自xv6 superblock的
`size`字段，而不是MBR分区长度。只更新内核也不会修改旧superblock。

### 修复

- `FSSIZE`从1000扩大到32768个1024字节块，即32 MiB；
- `fs.img`构建目标改为32 MiB；
- FAT32兼容容器的cluster映射上限同步提高；
- 重新运行`mkfs`生成包含新superblock和位图的完整镜像。

必须把新`fs.img`整体烧录到xv6原始分区：

```sh
make fs.img
make install-rpi3-rawfs RPI3_XV6_DEV=/dev/rdisk4s2
```

这会覆盖原xv6分区内容。若仍需旧系统中的用户文件，应先备份；不能只复制
`kernel8-xv6_wifi.img`，否则磁盘仍使用旧的1000块superblock。

---

## TFTP 偶发跳转到 `0x0505050505050505`

### 现象

第一次运行旧命令 `/bin/tftp`（现已改名为 `/bin/tftpclient`）时，下载刚开始便出现用户异常：

```text
elr=0x0505050505050505 far=0x0505050505050505
sz=0x4000 sp=0x4010
```

进程退出后再次运行可能又能完成下载，因此这不是稳定的服务器无响应或普通
TFTP 丢包。

### 分析

`0x05` 是本内核 `kalloc()` 为新分配物理页填写的调试模式。ELR、FAR、字符串
以及用户SP同时异常，说明用户控制流/栈内容遭到破坏，而不是收到了一条TFTP
ERROR报文。

原始`exec()`只分配两页：一页guard和一页4 KiB用户栈。`tftp`的`download()`
单个编译后栈帧已为`0x480`（1152）字节，其中包含516字节数据包、256字节RRQ
和128字节路径；它还会嵌套调用`printf()`、FAT32 `write()`及UDP系统调用。
这对已经扩展为网络/加密环境的用户程序缺少足够安全余量。

### 修复

- `param.h`增加`USTACKPAGES=4`；
- `exec()`现在分配一页不可访问guard加四页用户栈；
- `stackbase`覆盖完整四页栈，参数压栈仍执行下界检查；
- TFTP的packet、RRQ和目标路径缓冲移到进程私有BSS，`download()`不再把大块
  网络缓冲放在调用栈中。

新的进程映像布局为：

```text
ELF/heap | guard 4 KiB | user stack 16 KiB
```

### 验证

连续多次运行：

```sh
/bin/tftpclient
```

每次都应从`192.168.0.195`下载`kernel8-xv6_wifi.img`到`/boot`，不应再出现
`ELR/FAR=0x0505...`。如果扩大栈后仍复现，说明还存在独立的物理页生命周期或
并发破坏，需要进一步记录异常时用户栈L3 PTE对应物理页是否仍在`kmem.freelist`；
不能把第二次偶然成功当作问题已经消失。

---

## 相机转换期间偶发 `SDIO CMD52 failed status=df0001`

### 现象

OV5647 已经通过 Unicam DMA 得到完整帧，`camshot` 也完成 RAW10 解包，随后在用户态
统计白平衡和亮度时，串口偶发：

```text
camshot: calculating white balance and level...
arasan-sdio: request CMD52 failed status=df0001 irq=100 c1=e0807
```

### 容易产生的误判

不能仅根据两行日志相邻，就判断普通用户程序 `camshot` 抢占了内核 Wi-Fi worker。
当前调度器中：

- `camshot` 默认是 `SCHED_OTHER/nice 0`；
- `brcmf0_wq` kworker 通过 `kthread_create()` 创建后同样默认是
  `SCHED_OTHER/nice 0`；
- 用户态和内核线程使用同一套调度实体，“运行在用户态”不自动代表最低优先级；
- SDIO IRQ 上半部仍可立即打断 `camshot`；
- 当前 `nice` 只改变 `SCHED_OTHER` 时间片长度，不改变其有效优先级。

因此，CPU 调度可能改变并发时序，但不足以解释控制器寄存器为什么处于
`CMD_INHIBIT`。此前为 `camshot` 加 `sched_yield()` 的处理已经撤回；它不能修复 SDIO
host 的事务并发。

### 根因

`sdio_cmd52()` 与 `sdio_cmd53()` 原来直接调用 Arasan host 的 `request()`，没有
host 级互斥。BCM43455 的状态 delayed work、NAPI RX/TX 和 BCDC 控制请求可能在多个
CPU 上同时运行，而 Arasan 只有一套共享寄存器：

```text
ARG1 / CMDTM / INTERRUPT / DATA / BLKSIZECNT
```

一个请求还未结束时，另一个请求可能清中断状态或覆盖参数/命令寄存器。
`status=df0001` 的 bit 0 是 `CMD_INHIBIT`，`irq=100` 只有 SDIO card interrupt、没有
本次 CMD_DONE，符合事务重叠或前一事务尚未结束的表现。

### 修复

- `struct mmc_host` 增加 `request_lock` sleeplock；
- MMC core 新增 `mmc_request_sync()`；
- CMD52 和 CMD53 的完整命令/数据事务都通过该入口串行执行；
- 锁粒度是物理 MMC host，而不是单个 SDIO function 或单个 brcmf 设备；
- 使用 sleeplock 而不是 spinlock，因为 host request 可能等待命令、数据和超时，期间
  不能长期禁止中断或调度；
- 启动枚举发生在 `userinit()` 之前，此时 `myproc()` 为空且只有启动 CPU 提交 MMC
  请求，所以启动阶段直接执行 request；进入进程、NAPI 和 workqueue 上下文后才持有
  sleeplock。

该设计对应 Linux MMC core 的 host claim 思路：

```text
brcmf control/state work ─┐
brcmf NAPI RX/TX         ├─ mmc_request_sync()
SDIO function control   ─┘       │
                                 └─ mmc_host.request_lock
                                      └─ Arasan request
```

### 验证

更新内核后，同时保持 Wi-Fi 联网并反复运行：

```sh
/bin/camshot -t 1 -s
ping 192.168.0.1
```

相机用户态处理不应再诱发可复现的 CMD52/CMD53 重叠错误。如果仍偶发 CMD52 超时，
应继续检查 Arasan 的 ERROR 位、命令恢复和 BCM43455 状态，而不能再次仅凭日志时间关系
归因于 `camshot` 的优先级。SDIO 总线、NAPI 和 workqueue 的完整结构见
`readme_sdio_wifi.md`。

---

## 多核下用户程序执行到非访存指令却发生随机地址 Data Abort

### 现象

更新 `/bin/camshot` 后，程序可能在打印第一行之前异常：

```text
usertrap(): unexpected esr=0x92000004 ec=0x24
elr=0x0000000000000b40 far=0xf3910003fda9a57b
```

用当前 ELF 反汇编，`ELR=0xb40` 对应 `strncpy()` 中的纯寄存器 `sub`，该指令不访问
内存，不可能产生 Data Abort。`FAR` 又是明显的随机指针。这说明 CPU 实际执行的指令流
与磁盘上当前 ELF 的反汇编不一致。

### 根因

ELF 由内核高地址 direct map 写入物理页，用户程序通过低 VA 执行。旧的
`uvmsync_icache()` 已经执行 D-cache clean，但最后使用：

```asm
ic iallu
```

`IALLU` 只失效执行该指令的本地 PE 的 instruction cache。启用四核和进程迁移后，exec
通常在一个 CPU 上装入新映像，进程随后可能在另一个 Cortex-A53 上运行。另一个 CPU 仍可
命中相同低用户 VA 对应的旧 I-cache 指令，于是实际执行旧程序字节，却使用新程序的数据、
栈和页表，最终访问随机地址。

### 修复

保持逐页、逐 cache line 的 `dc cvau` 和前置 `dsb ish`，把本地 I-cache 失效改为
inner-shareable 广播：

```asm
dc cvau, kernel_alias       // 对所有装载页逐 cache line
dsb ish
ic ialluis                  // 广播到 inner-shareable 域内所有 CPU
dsb ish
isb
```

`exec()`、`uvminit()` 和 `uvmcopy()` 都调用 `uvmsync_icache()`，因此新用户映像及 fork
得到的可执行页在迁移到任意 CPU 前都不会命中旧指令。这里不能用高地址执行
`ic ivau` 来代替：用户取指使用的是低 VA alias；也不能继续使用 local-only `ic iallu`。

### 验证

反复启动不同的、代码尺寸相近且都链接到 VA 0 的用户程序，并允许其在所有核之间迁移：

```sh
/bin/camshot -t 1 -s
/bin/ls
/bin/camshot
```

### `camshot` 在 fixed WB/level 后看似停止

若日志停在：

```text
camshot: sensor test pattern; fixed WB/level
```

此时像素转换尚未开始。程序下一步先以 `O_TRUNC` 打开 `/boot/camera.bmp`。旧的 FAT32
链释放代码对每个 cluster 分别执行 FAT 读取以及两份 FAT 的读改写；覆盖一个已有的
320x240 BMP 时可能产生五百多次 SD 扇区事务，因此表现为长时间没有串口输出。

修复后 `fat_free_chain()` 缓存当前 FAT 扇区，在其中批量清除属于旧文件的链项，再把整个
扇区同步写入各 FAT 副本。`camshot` 同时在打开输出文件、写 BMP 头和开始转换前增加阶段
日志。新用户程序的版本标志是：

```text
camshot: converter fixed-pattern-v2 fat-progress batch16
```

### OV5647 软件 SCCB 偶发错误 ID 与 BUS-STUCK

GPIO SCCB 曾出现 address ACK 后读出 `chip-id=3631`，随后诊断扫描显示 BUS-STUCK。`0x3631`
不是有效 OV5647 ID，说明事务收到 ACK 但数据位采样不稳定。旧实现还会在每个软件事务前无条件
发送 9 个恢复时钟，并在错误 ID 后立即扫描整个 7-bit 地址空间，给边缘状态的模块增加额外扰动。

`gpio-sccb-v7` 将软件时钟降至约 25 kHz；总线空闲时不再发送恢复时钟，只有 SDA 被保持为低
才产生最多 9 个 SCL 脉冲，之后统一发送 STOP。非 `0x5647` 的完整读数会被拒绝并重新读取；
已经完成过 0x36 寄存器事务但 ID 不稳定时直接进入下一次断电/上电重试，不再全地址扫描。
电源低电平和上电稳定等待分别延长到 20 ms 与 100 ms。新版启动标志为：

```text
camera: driver gpio-sccb-v8 unicam-poll-v2
```

v7 实机仍可能出现 `0x36` address probe 为 ACK、但三次芯片 ID 读取均失败。这是因为每次重启仍
先执行多次已知会失败的 BSC0 事务，再切换 GPIO SCCB；BSC 状态机的半截事务可能让传感器进入
不稳定状态。v8 从第一次 `0x300a/0x300b` 读取开始就使用已验证的 25 kHz GPIO SCCB，不再先用
BSC0 扰动模块。如果 `0x36` 已 ACK 但寄存器读仍失败，本轮立即断电并交给 `camera_bind()` 做
下一次完整电源周期，不再探测其它地址或扫描整个 7-bit 总线。正常的新日志开头为：

```text
ov5647: probing with 25 kHz GPIO SCCB; BSC0 bypassed
ov5647: software SCCB power-on chip-id=5647
```

### 创建 `/boot/camNN.bmp` 停在 directory-entry begin

#### 现象

相机已经完成采集和 RAW10 转换准备，但在 FAT32 bootfs 中创建输出文件时停止：

```text
camshot: frame received 640x480, 384040 bytes
camshot: unpacking RAW10...
camshot: sensor test pattern; fixed WB/level
camshot: preparing output /boot/cavfs: boot create begin path=/boot/cam02.bmp sub=/cam02.bmp mode=601
m02.bmp (230454 bytes)...
vfs: boot create stat complete exists=0
vfs: boot create directory-entry begin
```

其中 `/boot/cavfs: ... m02.bmp` 是 `camshot` 用户进程与 VFS 内核日志同时写串口造成的字符交错；
实际传给 VFS 的路径仍是 `/boot/cam02.bmp`，不是文件名或用户缓冲区被破坏。

`exists=0` 证明 `fat32stat()` 已经返回且目标文件尚不存在；日志停在
`directory-entry begin` 与 `directory-entry complete` 之间，因此阻塞点位于
`fat32createfile()`，而不是 CSI/Unicam 采集、RAW10 转换、mount 选择或文件数据写入。

#### 根因

第一轮只优化 cluster allocator 后，实机仍然停在同一行，并且连新增的
`fat32: extending root directory...` 都没有打印。这否定了“已经进入 cluster 扫描，只是扫描很慢”
这一单一判断；实际首先发生的是 FAT32 create 调用链的内核栈耗尽。

每个进程的 xv6 内核栈只有一个 4 KiB page。旧 `fat32createfile()` 在栈上同时声明了
`fat_path_match`、22 个 `fat_dir_slot` 和 256-byte 文件名；它再嵌套调用 `fat_find_path()`，后者又
在栈上声明 256-byte 文件名、520-byte LFN 字符数组和 20 个 `fat_dir_slot`。仅这些显式数组就
接近 3.5 KiB，加上 VFS、syscall、函数保存寄存器和其它局部变量后会越过 4 KiB。由于越界首先
破坏相邻内核内存，不一定马上产生 Data Abort，表现可以只是停在调用 `ops->create()` 之后。

外层 `ops->stat()` 能成功不与此矛盾：stat 与 `fat_find_path()` 的大栈帧不是嵌套在
`fat32createfile()` 的大栈帧中；create 才会同时保留两层大型临时数组。

修复栈问题后，新建 FAT32 文件仍可能需要在目录中保留短文件名/LFN 所需的目录项，并保留后续的
目录结束标记。若根目录当前 cluster 尾部没有足够的连续空槽，`fat_reserve_root_slots()` 会调用
`fat_alloc_cluster()` 扩展目录 cluster 链，这才会进入第二个性能问题。

旧 allocator 的 `next_alloc_cluster` 固定从 cluster 2 开始，而且逐个候选调用 `fat_next()`。
FAT32 的一个 512-byte FAT 扇区包含 128 个 32-bit 表项，这种写法会把同一个 FAT 扇区重复读取
最多 128 次。bootfs 前部已有 Raspberry Pi 固件、内核与 Wi-Fi firmware 时，找到尾部空 cluster
可能产生数千次 polled SD 事务，在串口上表现为长时间没有新日志。

这与“覆盖一个已经存在的 BMP 时停在 truncate”不是同一个问题：

- `exists=1` 且停在 `truncate begin`：走 `fat_free_chain()`，需要释放原文件的 cluster 链；
- `exists=0` 且停在 `directory-entry begin`：走 `fat_reserve_root_slots()`，可能需要扩展目录并分配
  新 cluster。

#### 修复

首先将路径解析、LFN 字符、LFN 槽位、create match 和 create 槽位数组移入 FAT32 私有
`fat_work` 工作区。所有 FAT32 操作已经由 `fat32_lock` 串行化，因此工作区不会被两个调用者同时
修改，也不需要扩大每个进程的内核栈。修改后反汇编显示两个关键函数的栈帧分别下降为：

```text
fat32createfile: 464 bytes
fat_find_path:   176 bytes
```

create 路径增加了更靠前的诊断点：

```text
fat32: create lookup begin path=/cam03.bmp
fat32: create lookup complete exists=0
fat32: create reserve begin slots=2
fat32: create reserve complete
```

这样即使后续仍有故障，也可以直接区分栈损坏、路径查找、目录槽位保留和 cluster 分配。

`setup_fat32()` 现在读取 FSInfo 扇区并校验 lead signature `0x41615252` 和 structure signature
`0x61417272`，然后采用 offset 492 的 next-free cluster hint。hint 只是建议值：越界、签名错误或
指向已占用 cluster 时，allocator 仍会环绕执行完整扫描。

`fat_alloc_cluster()` 改为按 FAT 扇区缓存扫描：一次读取 128 个候选表项，只在跨越 FAT 扇区时
重新读盘。找到空 cluster 后仍会更新两个 FAT 副本、清零新 cluster，并推进内存中的
`next_alloc_cluster`。`fat_reserve_root_slots()` 同时增加目录扩展前后的诊断日志：

```text
fat32: allocator next-free hint=...
fat32: extending root directory after cluster ...
fat32: root directory extended with cluster ...
```

VFS 的分阶段日志保留用于区分 create、truncate、verify-stat 和 openwrite，正常创建应继续出现：

```text
fat32: create lookup begin path=/cam03.bmp
fat32: create lookup complete exists=0
fat32: create reserve begin slots=2
fat32: create reserve complete
vfs: boot create directory-entry complete
vfs: boot create verify-stat begin
vfs: boot create verify-stat complete
vfs: boot create openwrite begin
vfs: boot create openwrite complete
camshot: output opened
```

#### 验证

先用小文件验证 FAT32 目录项创建，再运行相机输出：

```sh
/bin/touch /boot/fatprobe
/bin/camshot -t 1 -s -o /boot/cam02.bmp
```

若仍停在 `directory-entry begin`，记录紧随其后的 `fat32: extending...` 日志；若连该日志都没有，
问题位于现有目录槽位扫描；若有 `extending` 但没有 `extended`，问题仍在 FAT cluster 分配或 SD
写入路径。完成后还应通过 `ls /boot` 确认 `cam02.bmp` 存在且大小为 230454 bytes。

真机使用 `gpio-sccb-v8` 和移出内核栈的 FAT 工作区验证通过。关键日志为：

```text
ov5647: software SCCB power-on chip-id=5647
unicam: frame captured by polling; CSI1 IRQ 39 intentionally masked
fat32: create lookup complete exists=0
fat32: create reserve begin slots=2
fat32: create reserve complete
vfs: boot create directory-entry complete
vfs: boot create truncate complete
vfs: boot create openwrite complete
camshot: output opened; writing BMP header...
camshot: 320x240 frame 31, WB R x1.0 B x1.0, level x1.0 -> /boot/cam02.bmp
```

这证明先前停顿并非 CSI 帧未到达，也不是 `/boot/...` 串口交错造成路径损坏；修复大型 FAT 临时
数组导致的 4 KiB 内核栈溢出后，目录项创建和后续写盘均能完成。捕获输入为 640x480 RAW10，
`camshot` 输出阶段按当前转换器设置生成 320x240、230454-byte 的 24-bit BMP，因此最后一行显示
320x240 是预期的输出尺寸，不是 Unicam 丢失了一半分辨率。

异常时 `ELR` 对应非访存指令、`FAR` 为随机地址的情况应消失。若仍出现 Data Abort，再用
实际安装进 SD 卡的用户 ELF 对 `ELR` 执行 `addr2line/objdump`，不要用不同构建版本的符号
文件判断。

---

## Ctrl+C 结束 camserver 后 TFTP 请求连续超时

### 现象

前台运行 `camserver`，按 `Ctrl+C` 结束后立即执行：

```sh
/bin/tftpclient
```

客户端连续五次收不到服务器对 RRQ 的响应：

```text
tftpclient: timeout waiting for server response (1/5)
...
tftpclient: timeout waiting for server response (5/5)
tftpclient: no response from server
tftpclient: incomplete download remains at /boot/kernel8-xv6_wifi.img
```

随后串口出现：

```text
brcmfmac: received EAPOL frame len=113 key-info=08a
brcmfmac: sent WPA2 EAPOL M2 replay=0001 rsn=22 firmware
brcmfmac: received EAPOL frame len=169 key-info=13ca
brcmfmac: received WPA2 EAPOL M3 key-info=13ca data=56
brcmfmac: sent WPA2 EAPOL M4
```

`Ctrl+C` 的直接作用是向前台进程组发送 `SIGINT`，结束 `camserver` 并通过最后一个
`/dev/video0` 引用执行相机停流。它不会按设计关闭 `wlan0`，也不会关闭后来由另一个进程创建的
UDP socket。上面的 EAPOL M1/M3 日志说明故障窗口内无线链路正在进行 WPA2 四次握手；因此不能
把这次现象简单归结为 TFTP 服务器没有启动。`Ctrl+C` 与重键是否存在稳定因果关系仍需真机重复
测试，目前能够确认的是 TFTP 的五次 RRQ 恰好落在无线数据端口不可用的窗口内。

### 根因

原来的 host-EAPOL 实现只在首次 `/bin/wifi` 的同步连接循环中调用
`brcmf_finish_wpa_handshake()`。首次连接完成以后，AP 再次发起 pairwise rekey 时：

```text
AP M1
  -> brcmf_wpa_rx_locked() 生成新 PTK 并发送 M2
AP M3
  -> 驱动校验 MIC
  -> 因 handshake_done 已经为 1，旧代码直接发送 M4
  -> 没有安装本轮 PTK/GTK
```

因此驱动表面仍保持 `associated`，但 AP 已经切换或正在切换密钥。TFTP RRQ 使用旧的数据密钥
发出后会被 AP 丢弃，而客户端只有约五秒重试窗口，所以最终显示 `no response from server`。

另一个独立的数据安全问题是：旧 `tftpclient` 在发送 RRQ 以前就用 `O_TRUNC` 打开最终目标。
即使服务器一个包都没有返回，原来可启动的 `/boot/kernel8-xv6_wifi.img` 也已经被截断为零长度，
失败信息中的“incomplete download remains”实际可能表示原内核已被破坏。

### 修复

#### 1. 补齐在线 WPA2 pairwise rekey

`kernel/drivers/net/wireless/brcmfmac.c` 在已完成握手后收到不同 ANonce 的 M1 时，将它识别为新一轮重键：

```text
new M1 / new ANonce
  -> handshake_done = 0
  -> 暂停普通 netdev TX
  -> 生成 SNonce/PTK并发送 M2
M3
  -> 在 SDIO RX 锁内校验 MIC、解包 GTK、设置 keys_pending
  -> 退出 RX 锁
NAPI worker
  -> 安装新 PTK
  -> 安装新 GTK
  -> 发送 M4
  -> handshake_done = 1，重新开放数据发送
```

密钥安装必须在 `brcmf_bus.lock` 外执行，因为 `bsscfg:wsec_key` 是同步 BCDC iovar；若在 RX
dispatch 持锁区内调用，会再次申请同一把锁而死锁。首次连接时仍由 `/bin/wifi` 的连接循环负责
密钥安装和 DHCP；只有 `connect_active == 0` 的在线重键才由 NAPI 完成。

新增诊断日志：

```text
brcmfmac: WPA2 pairwise rekey started; data port paused
...
brcmfmac: WPA2 four-way handshake complete
```

#### 2. TFTP 收到首包后才截断最终文件

`user/tftpclient.c` 现在采用下面的顺序：

```text
udp_bind()
  -> 发送 RRQ并等待首个 DATA/ERROR
  -> 收到服务器响应后才 open(O_CREATE | O_TRUNC)
  -> 写入文件
```

如果首个 DATA 到达前超时，程序输出：

```text
tftpclient: existing /boot/kernel8-xv6_wifi.img was left unchanged
```

这项修改保护“服务器完全无响应”的情况。若传输已经收到首包并截断目标、随后在中途失败，当前
实现仍会留下部分文件；要完全保护旧镜像，后续还应扩展为写入 `.part` 文件、`fsync()` 成功后再
原子 `rename()`。

### 验证状态与步骤

代码已经通过以下目标的编译检查：

```sh
make kernel/kernel8-xv6_wifi.img user/_tftpclient
```

本修复尚待 Raspberry Pi 3 真机验证。安装同时包含新内核和新 `/bin/tftpclient` 的文件系统后，
执行：

```sh
/bin/camserver
# Ctrl+C
/bin/tftpclient
```

验证要求：

1. 若发生重键，应先后看到 `pairwise rekey started` 和 `four-way handshake complete`；
2. 重键完成后 TFTP 能收到首个 DATA 并继续下载；
3. 重键期间普通数据发送不会继续使用旧 PTK；
4. 关闭 TFTP 服务或断开服务器网络再次运行客户端，原 `/boot/kernel8-xv6_wifi.img` 的长度和内容
   应保持不变；
5. 若每次 `Ctrl+C` 都稳定触发重键，还需继续记录相机停流、SDIO DAT1 IRQ和 AP rekey 的时间戳，
   判断相机退出路径是否造成 SDIO 服务延迟，而不能仅凭当前一次日志认定二者有直接因果关系。

---

## FAT32 bootfs 挂载后 `panic: mutex_lock: no process`

### 现象

```text
rootdev: bootfs p1 lba=16384 mounted as FAT32
panic: mutex_lock: no process
```

### 原因

`rpi3-lock` 将 FAT32 的全局 spinlock 改成了可睡眠 FIFO mutex。`rootdev_init()` 属于 late initcall，运行
在 `userinit()` 和 `scheduler()` 之前；挂载 bootfs 后，`cmdline_init()` 立即通过 FAT32 读取配置，
此时 CPU 尚无当前进程，`myproc() == 0`。第一版 `mutex_lock()` 强制要求进程 owner，因此在锁实际
没有竞争时也直接 panic。

### 修复

`struct mutex` 增加 `boot_owner`，`struct rw_semaphore` 增加对应的 `boot_writer`。无当前进程且锁
空闲时，以 `&cpus[cpuid()]` 记录启动期 owner；解锁、trylock、递归检测和 held 检查识别该 owner。
如果无进程上下文遇到真正竞争，仍报 `contention without process`，绝不调用要求进程上下文的
`sleep()`。

相关文件：

```text
include/kernel/mutex.h        kernel/core/mutex.c
include/kernel/rwsem.h        kernel/core/rwsem.c
```

详细设计见 `readme_kernel_lock.md`。

---

## 块缓存自检后 `panic: init exiting`

### 现象

```text
blkdev: cache self-test ok (mmcblk0 sector 0: 1 device read, MBR signature, second read hit)
panic: init exiting
```

日志中没有正常情况下应出现的：

```text
exec: /init -> interpreter /lib/ld-xv6.so
```

### 原因

执行了：

```sh
make install-rpi3-ext2 RPI3_EXT2_DEV=/dev/rdisk4s3
```

当 `fs_ext2.img` 不存在时，该目标只运行 `truncate + mke2fs`，然后把只有 `lost+found` 的空 ext2
镜像写入 p3。挂载和块缓存测试都不需要 `/init`，所以它们仍然成功；随后 `user/initcode.S` 执行
`SYS_exec("/init")`，`kernel/fs/sysfile.c:sys_exec()` 进入 `kernel/fs/exec.c:exec()`，路径查找失败。
initcode 接着执行 `SYS_exit`，而 `kernel/core/proc.c:exit()` 禁止 pid 1 退出，于是 panic。

该命令之所以“有时可以”，是因为两个目标使用同一个 `fs_ext2.img`：若它此前由
`ext2root-image` 填充，make 会直接复用；镜像被 clean 后就会重新生成空卷。

### 解决

ext2 作为根文件系统时必须使用：

```sh
make install-rpi3-ext2root RPI3_EXT2_DEV=/dev/rdisk4s3
```

它会通过 `debugfs` 安装 `/init`、`/bin/*`、`/lib/libc.so`、`/lib/ld-xv6.so` 和模块，再执行 dd
并同步 bootfs 中的内核、config 和 ext2 cmdline。烧录前可用 `debugfs -R 'stat /init'` 和
`debugfs -R 'stat /lib/ld-xv6.so'` 验证镜像。
## QEMU 登录名已经回显，但按 Enter 后停在同一行

现象：

```text
xv6-rpi3 login: root
```

如果光标仍停在 `root` 后而没有出现 `Password:`，此时不是 ext2、动态链接器或认证
文件卡住。`/bin/login` 仍在 `gets(name)`/`consoleread()` 中等待一条以 `\n` 结束的完整
输入行。

原 QEMU 参数是：

```text
-serial null -serial mon:stdio
```

`mon:stdio` 把 QEMU monitor 与第二路串口（xv6 使用的 Mini UART）复用在同一个 PTY。
如果终端进入 monitor 模式或处理了复用转义，后续按键和 Enter 就不会到达 Mini UART，
于是登录读取一直睡眠，外观与内核死机相同。

现在改为：

```text
-chardev stdio,id=xv6uart,signal=off
-serial null -serial chardev:xv6uart -monitor none
```

stdio 只属于 Mini UART，QEMU monitor 被禁用，不再存在输入焦点切换。串口驱动的
`consoleintr()` 已经把 `CR ('\r')` 和 `LF ('\n')` 都归一化为换行。`signal=off` 让
`Ctrl-C` 作为字节交给 xv6，而不是让宿主终端用 SIGINT 终止 QEMU。

当前三分区 QEMU 镜像已经验证完整登录链：

```text
xv6-rpi3 login: root
Password: xv6
Welcome root
exec: /bin/sh -> interpreter /lib/ld-xv6.so
$
```

如果仍无法提交输入，可在串口终端按 `Ctrl-J` 直接发送 LF；还应检查 VS Code 调试器
是否显示 Paused。GDB 为 all-stop 模式，命中任意断点都会暂停全部虚拟 CPU，此时串口
当然也不会继续处理输入，按 Continue 后才能恢复。

`make qemu` 正常而 `make qemu-gdb` 停在登录输入之后，进一步说明 vCPU 是被调试器
暂停，不是内核锁死。旧 `.vscode/launch.json` 每次连接都执行 `break main`，并把
MI engine/trace 全部打开；“正常运行”和“从 main 单步”使用了同一份配置。

现在拆成两个配置：

- `Run xv6-arm64 under GDB`：不自动添加断点，连接后立即 continue，适合运行到登录界面；
- `Debug xv6-arm64 (stop at kernel main)`：显式在内核 `main` 停下，供启动流程单步。

两者都执行 `set scheduler-locking off`，保证 Continue 恢复所有虚拟 CPU。VS Code 中
手工设置的红色断点仍然有效；如果登录提交后再次停住，应先看 Debug 工具栏是否变为
Paused，并在 Debug Console 执行：

```gdb
info program
info breakpoints
thread apply all bt
```

若 `info program` 显示 stopped at breakpoint/watchpoint，删除对应断点或按 Continue 即可。

### VS Code 后台任务只显示输入却不把输入交给 xv6

另一个与内核停机外观完全相同的问题来自旧版
`.vscode/start-qemu-gdb.zsh`：为了轮询 25501 端口，它使用
`make qemu-gdb &` 把 QEMU 放进后台。QEMU 的串口输出仍能显示，但后台进程不能可靠地
从 VS Code 集成终端读取 stdin。终端行规程可能在本地回显 `root` 和换行，因此看起来像
xv6 已收到用户名，实际上 `consoleread()` 没有收到这些字节，自然不会打印 `Password:`。

修复后的进程关系是：

```text
VS Code terminal task (foreground)
  └─ exec make qemu-gdb (foreground)
       └─ qemu-system-aarch64 (foreground, owns stdin/UART)

readiness watcher (background)
  └─ only polls TCP 25501 and prints QEMU_GDB_READY
```

也就是仅把端口探测器放到后台，`make/QEMU` 始终留在终端前台进程组。该修复与 GDB
断点检查是两个层次：前者保证按键能进入虚拟 UART；后者保证收到按键后 vCPU 仍在运行。

## hdmi 分支干净 clone 无法编译内核

### 现象

`make kernel/kernel8-xv6_wifi.img` 停在：

```text
make: *** No rule to make target `kernel/drivers/media/i2c/i2c.o', needed by `kernel/kernel'.  Stop.
```

### 根因

`.gitignore` 里的 `media/` 匹配任意层级目录，把 `kernel/drivers/media/` 下的
`i2c.c`、`ov5647.c`、`unicam.c` 也排除在版本库之外。开发机工作区里有这些文件，
所以一直能编译；换到 hdmi 分支（或干净 clone）后源文件不存在。

### 修复

cherry-pick mpi 分支上的提交 7d0d732：规则改为只忽略仓库根目录的 `/media/`，并把
三份摄像头驱动源码纳入版本库。

### 验证

hdmi 分支上 `make -j8 kernel/kernel8-xv6_wifi.img fs.img qemu-sd-image` 通过。

## Hub 上分开插的 USB 键盘和鼠标只有一个可用

### 现象

QEMU 加 `-device usb-kbd -device usb-mouse`（两者都挂在模拟 hub 上）时只出现
`event0`；鼠标从未被枚举。真机上两个独立的 USB 设备同理，只有组合接收器（一个设备
两个 HID 接口）能同时得到键盘和鼠标。

### 根因

`dwc2` 的 hub 端口扫描在找到**第一个** boot HID 设备后就 `break`，随后只为这一个
地址发布 `usb_hid_child[]`。后面端口上的 HID 设备虽然完成了 `SET_ADDRESS`，却从未被
配置和注册到 usb 总线。

### 修复

抽出 `dwc2_publish_hid(addr, mps, vid, pid)`：读配置描述符、为每个 boot HID 接口
填一个 `usb_device`、`SET_CONFIGURATION`、`usb_device_register()`，结果**追加**到
`usb_hid_child[]`。hub 扫描循环对每个端口上的 HID 设备都调用它并继续扫描；全部端口
扫完后再启动 hub 监视。MT7601U 只在尚未发布 HID 时沿用原来的“找到即停”。

### 验证

QEMU：

```text
dwc2: HID boot keyboard intf 0 (627:1 addr 2) handed to usb bus
dwc2: HID boot mouse intf 0 (627:1 addr 3) handed to usb bus
input: USB HID Boot Keyboard registered as event0
input: USB HID Boot Mouse registered as event1
```

## 开机时已插着鼠标：`panic: getsb: device has no xv6 filesystem`

### 现象

只要开机前鼠标已经插着（QEMU `-device usb-mouse`），内核在挂载根之前就 panic：

```text
hart 3 starting
panic: getsb: device has no xv6 filesystem
```

### 根因

DWC2 在 initcall 阶段就枚举到鼠标，`request_module("usb:c03s01p02")` 把装载任务排进
kmod workqueue。kmod worker 是内核线程，**调度器一启动就会运行**，而根文件系统要到
第一个用户进程的 `forkret()` → `prepare_namespace()` 才挂载。worker 此时执行
`namei("/lib/modules/usbmouse.ko")`，查的是尚未就绪的根，最终走到 xv6fs 的
`getsb()` 而 panic。`usbmouse.md` 原先认为“worker 运行时根已挂载”并不成立。

### 修复

`kernel/init/do_mounts.c` 新增 `wait_for_rootfs()`：`prepare_namespace()` 完成
chroot 后置 `rootfs_ready` 并 `wakeup()`；`kmod_load()` 在读文件前调用
`wait_for_rootfs()`，在此之前睡眠等待。

### 验证

QEMU 开机即带 usb-mouse：先打印 `VFS: root moved over rootfs ...`，随后
`request_module: loading /lib/modules/usbmouse.ko`，不再 panic。

## usbmouse.ko 加载成功但从不 probe 成功（模块重定位错误）

### 现象

```text
request_module: loading /lib/modules/usbmouse.ko
module: loaded usbhid-mouse (1912 bytes)
```

之后既没有 `usbmouse: IRQ-driven boot mouse ready`，也没有 `input: ... registered as
event1`。在 `input_register_device()` 入口打印发现传进来的 `dev->name` 为 NULL；给模块
里加 `printf` 调试时甚至触发 `kerneltrap`（ESR EC=0，PC 在模块区）。

### 根因

`kernel/drivers/base/module.c` 的 `apply_rela()` 有三处位掩码错误：

1. `R_AARCH64_ADR_PREL_PG_HI21` 计算页差时用 `S & ~0xff`、`P & ~0xff`，正确的 4 KiB
   页掩码是 `~0xfff`。S 和 P 在页内偏移不同时会算错页，字符串常量（`.rodata.str1.1`）
   的地址就错了。
2. 同一重定位写 immhi 字段时用掩码 `0x001ffffe`，而 immhi 位于 bit[23:5]，应为
   `0x00ffffe0`。旧掩码会清掉 Rd 的低位：反汇编看到 `adrp x2, ...` 被改成了
   `adrp x0, ...`，紧接着的 `stp x1, x2, [x0, #368]` 就写到了错误地址，
   `input->name` 留为 NULL；`ADR_PREL_LO21` 同样有这个问题。
3. `R_AARCH64_ADD_ABS_LO12_NC` 的 imm12 位于 bit[21:10]，掩码应为 `0x003ffc00`，
   原来是 `0x00fff000`。

这类错误只在特定的模块区布局下暴露，所以之前的 `insmod` 测试没有发现。

### 修复

三处掩码改为 `~0xfff`、`0x00ffffe0`、`0x003ffc00`。

### 验证

```text
request_module: loading /lib/modules/usbmouse.ko
input: USB HID Boot Mouse registered as event1
usbmouse: IRQ-driven boot mouse ready ep=1 mps=4 interval=10
module: loaded usbhid-mouse (1912 bytes)
```

真机（Pi 3B）上同样出现 `usbmouse: first report ...`，鼠标可用。

## input 设备注册失败：slab 对象复用时未清零

### 现象

修复重定位之前，鼠标的 `input_register_device()` 还会因为
`dev->registered || dev->disconnected` 为真而返回 -1。

### 根因

`input_allocate_device()` 直接返回 `kmem_cache_alloc()` 的对象，只初始化了锁、
`refs` 和 `event_number`。slab 对象被复用时，前一个 `input_dev`（例如热拔掉的键盘）
留下的 `registered`、`disconnected`、`dev.driver` 等字段仍在。`evdev_open()` 对
`evdev_client` 也没有清零，`head/tail` 是旧值。

### 修复

`input_allocate_device()` 与 `evdev_open()` 分配后先 `memset(…, 0, sizeof(…))`。

## win32k：拖动窗口一段时间后鼠标完全不动（真机）

### 现象

Pi 3B 上运行 `explorer` 桌面，鼠标能拖动窗口，但拖一会儿光标就不再移动；键盘
仍有反应。QEMU 中无法复现。

### 根因

win32k 的全部窗口状态最初由一个**自旋锁** `lk` 保护，合成（`compose()` 把各窗口
surface 写到 framebuffer）也在这个锁内完成。xv6 的 `acquire()` 会关中断，而写非缓存
framebuffer 的大面积合成要数毫秒。这位用户的鼠标是 500 Hz（`interval=2`）全速设备，
经 Pi 板载 hub 的 TT 走 split interrupt 传输；dwc2 在中断上下文里调度
SSPLIT/CSPLIT，有严格的微帧时限。拖动时每个鼠标报告都触发一次大面积合成，中断被
长时间关闭，CSPLIT 窗口错过后 channel 6 的中断传输停住，鼠标就再也没有报告。

### 修复

- 窗口状态改由可睡眠的 `struct mutex wm` 保护，合成在开中断下进行；
- 消息环形队列单独用自旋锁 `qlk`，只在入队/出队/`sleep()` 时短暂持有；
  `GetMessage` 在 `qlk` 上睡眠，用 `kick` 计数检测“放锁后、睡眠前”到达的消息或
  重绘请求，避免丢失唤醒；
- 输入 worker 先处理完整批原始事件再执行一次鼠标移动；拖动时新旧位置重叠则合并为
  一次合成（见下一节）。

### 验证

QEMU：连续 80 次快速拖动后光标和窗口仍然响应；mmaptest、clonetest、ptytest 通过。
**真机效果待用户在 Pi 3B 上确认。**

## win32k：camview 盖住其他窗口时刷新慢、拖动有残影（真机）

### 现象

`camview` 视频窗口与其他窗口重叠时整体刷新变慢；拖动窗口时留下残影，光标拖尾。

### 根因

1. `/dev/fb0` 在内核中按 Normal non-cacheable 映射，每次写都是非缓存访问。最初的
   `compose()` 直接在 framebuffer 上做画家算法：桌面、下层窗口、上层窗口依次覆盖，
   同一像素被写多次；camview 每一帧都对自己的矩形做一次这样的合成，即使它被别的
   窗口完全挡住；
2. 500 Hz 鼠标的每个报告都触发一次“旧位置 + 新位置”的两次合成，处理积压导致残影；
3. 光标用保存的底图擦除，底图在合成后可能已过期，留下光标印子。

### 修复

- 内核增加缓存的**影子屏** `shadow`：画家算法在影子屏里进行，framebuffer 的每个像素
  只写一次（`shadow_to_fb()`）；光标擦除直接从影子屏复制，不再保存底图；
- `EndPaint` 改为 `window_to_screen()`：只把窗口**未被上层窗口遮挡**的片段从其 surface
  拷到影子屏和 framebuffer；被完全遮住的视频窗口每帧不写屏；
- 输入事件合并（见上一节）。

### 验证

QEMU 截图正确；用户反馈 camview 刷新“看起来好点”，但随后发现下一节的闪烁。

## win32k：camview 与终端重叠部分闪烁（真机，多核）

### 现象

camview 与 Command Prompt 窗口重叠的区域一闪一闪；QEMU 中连续截屏对比没有复现。

### 根因

GDI 命令（`W32_GDI`/`W32_BLIT`）直接光栅化到合成器读取的那块 surface，而且不持锁。
camview 每帧的绘制顺序是“先按窗口类背景色填客户区，再 `SetDIBitsToDevice` 贴图”。
Pi 3B 是四核：另一核上的合成（拖动、别的窗口 `EndPaint`）恰好在这两步之间读取该
surface 时，就会把“只有背景色、还没贴图”的半成品显示出来。

### 修复

每个顶层窗口有前后两块 surface：`back` 接收 GDI 与位图命令，`EndPaint` 在 `wm` 锁内
把本次绘制区域从 `back` 拷到 `surf`（前缓冲）再合成；合成器只读前缓冲。窗口改变尺寸
时两块一起重新分配。

### 验证

QEMU：camview 在终端之上/之下两种 Z 序下连续截屏，重叠区无变化帧；回归测试通过。
**真机效果待用户确认。**

## Pi 3 显示链：camview/Explorer 闪烁、条纹与 VC4 接管失败

### 问题范围

这一轮排查同时跨越了四条路径，不能用一个“翻页 bug”概括：

```text
IMX219 -> Unicam -> RAW10/camproc -> camview 窗口 surface
                                      |
                                      v
                                 win32k 合成
                                      |
                                      v
                  buddy 双缓冲 -> HVS dlist -> PV2 -> HDMI
                                      ^
                                      |
                         start.elf 或 vpu-boot
```

实测出现过的现象包括：

- `explorer` 与 `camview` 整屏闪烁；
- 静态桌面正常，启动 `camview` 后闪烁；
- 静态桌面出现竖纹；
- 快速移动镜头前物体时出现粗横条；
- `vpunative=1` 后运行 `explorer` 卡住，`Ctrl-C` 无法结束；
- start.elf 日志声称接管成功，但显示器仍黑屏。

这些现象最后对应到不同根因。下面按最终证据整理，不采用排查过程中已被后续日志
推翻的猜测。

### 1. 两套 GUI 同时写显示缓冲

早期测试同时运行了旧 `gui` 和 win32k 的 `explorer/camview`。`gui` 直接写 fb 映射，
win32k 则维护自己的桌面、窗口 surface 和扫描缓冲；两者写同一显示内存时，屏幕会在
两套内容间跳变。

验证规则：测试 win32k 时只运行：

```sh
explorer &
camview &
```

不要同时启动旧 `gui`。这只解释最初的“两幅桌面交替”，不能解释后来的 HVS dlist
闪烁。

### 2. start.elf 全接管导致黑屏

`vc4native=4` 会先发 `NOTIFY_DISPLAY_DONE`。原厂固件收到通知后不只是停止改
`DISPLIST1`，还会拆掉部分显示链：HVS channel/PV2 乃至上游时钟状态发生变化。
当时内核只恢复了 HVS/PV2 的一部分，日志可以打印“owns scanout”，但像素并没有真正
送到 HDMI。因此“驱动状态成功”不等于“物理显示链仍然工作”。

最终策略：

- start.elf 下默认采用 `vc4native=3` 轻接管；
- `vc4native=0` 保留为固件 fb 回退；
- `vc4native=2` 仅探测；
- `vc4native=4` 仅保留作实验，不作为正常模式。

轻接管不关闭固件已经点亮的 PLLH、HDMI PHY、PV2 和 HVS channel，只替换扫描用的
dlist/缓冲，因而能够稳定输出 1280x720。

### 3. start.elf 周期性抢回 `DISPLIST1`

真机统计显示，即使 ARM 不再发显示 mailbox，start.elf 仍约每秒 10 次把
`DISPLIST1` 切回固件自己的 list（板上观察到的起点为 `0x664`/`0x994`）。ARM 的
自有 list 则指向 8 MiB buddy 区中的两张 1280x720 XRGB8888 帧：

```text
buddy buf0 PA 0x06000000 -> bus 0xc6000000
buddy buf1 PA 0x06384000 -> bus 0xc6384000

DISPLIST1 -> ARM list A/B ----> buddy buf0/buf1
          -> firmware list A/B -> 原固件 fb（未镜像时）
```

只在下一个 vblank 把 `DISPLIST1` 抢回来，会让中间一帧重新显示固件 fb，表现为整屏
闪烁。修复是把当前平面描述同步到固件两张 list，使固件即使切回自己的 list，也仍然
扫描同一个 buddy 前缓冲。

### 4. 翻页时整张重写 dlist 引入回归

第一次修复在翻页时整张重写固件 list。翻页可能发生在 HVS 正在解析该 list 时，整表
更新会让 HVS 看到一半旧值、一半新值；同时还会覆盖 HVS 自己维护的 context word。
结果是静态 Explorer 也开始闪烁，甚至出现错误宽度/pitch 造成的竖纹。

后续修复把两类更新分开：

1. 翻页关键路径只原子地更新固件 list 的像素指针字；
2. 整表镜像只在 vblank 窗口执行，并把控制字最后写；
3. 不再写 HVS context word；
4. 自有 list 仅比较和修复软件拥有的字段。

这里的原则是：dlist 是 HVS 正在消费的硬件描述符，不能像普通内存结构一样随时整块
覆盖。

### 5. 自有 list 地址与固件使用区冲突

最初把 ARM 自有 list 放在 word 32/48。真机日志表明 start.elf 会写 dlist SRAM 的
低地址区域，因此该位置会被覆盖，产生竖纹和闪烁。驱动后来采样整块 dlist RAM，自动
选择固件没有改动的高地址区（实际使用过 `0xfd0`/`0xfe0`），并保留
`vc4dlbase=N` 作为诊断覆盖项。

但“读回值变化”不一定表示固件破坏了 list：HVS 扫描期间会更新 context word。早期
修复把这种硬件写回误判为破坏，又主动把 context 改回 `0xc0c0c0c0`，反而造成周期性
整块闪烁。最终版本忽略这些硬件拥有的字，并在判定覆盖前重读确认，只改真正不一致的
软件字段。

### 6. vpu-boot 翻页只等一次 vsync 仍会撕裂

vpu-boot 默认模式已经使用 buddy 双缓冲和 vblank 翻页，但旧实现只在改 dlist 指针前
等待一次 vsync。HVS 的取数进度比 PV2 的可见输出超前数行：指针写入后，当前扫描周期
仍可能使用旧前缓冲；函数却立即返回，win32k 随即开始在该缓冲上绘制下一帧。快速运动
时就会出现粗横条，静态画面则不明显。

修复后的顺序：

```text
等待 vsync
  -> 写新扫描指针
  -> 再等待一次 vsync，确认旧前缓冲已完全离屏
  -> 返回给 win32k，允许重用旧缓冲
```

`vpuflip=1` 只用于恢复旧单次等待行为做对照，不应作为正常配置。

### 7. 自动曝光抖动与显示撕裂是两件事

IMX219 室内画面最初严重欠曝，camproc 又把很窄的黑白范围强行拉满，列噪声被放大成
条纹。加入自动曝光后，快速遮挡镜头会使 AE 大步增减曝光/增益，亮度来回跳，看起来像
“闪一阵后稳定”。这与上一节的粗横向撕裂同时存在，但根因不同。

最终处理：

- 限制黑白电平拉伸倍数，避免把低动态范围噪声放大；
- 亮度按 4 帧平均；
- 进入目标区间后，连续两次评估越界才调整；
- 锁定后限制单次增益/曝光步长；
- 保留启动阶段较快的初次收敛。

因此，粗横条由双缓冲归还时序修复，亮度呼吸由 AE 阻尼修复，不能只做其中一项。

### 8. vpu-boot 下 ARM 直接写 HVS 会卡住一个 CPU

`vpunative=1` 让 ARM 绕过 VPU mailbox，直接写 HVS dlist。逐步日志证明：

- 8 MiB buddy 分配、清零、dcache clean 均成功；
- 同一 buddy 缓冲在 VPU 代写 dlist 的默认模式下能够正常扫描；
- 最小测试在第一次 ARM dlist store 处停止；
- 后续更精确的日志显示，尝试写 `HVS_DISPECTRL` 本身也可能不返回；
- 运行该路径的 CPU 被卡在 MMIO store，其他 CPU 仍可处理中断/串口，所以表面上像
  “部分系统仍活着”，但 `explorer` 不能收到信号，`Ctrl-C` 无效。

start.elf 下 `DISPECTRL=0x71bf0000`，vpu-boot 下观察到
`DISPECTRL=0x813f0000`；bit 31 是 `SECURE_MODE`。当前证据支持“vpu-boot 把 HVS
留在 ARM 非安全访问不能写的状态”。由于清 bit31 本身也需要一次被阻塞的 ARM store，
不能靠内核超时或回滚解决，必须由 VPU/bootcode 在交出控制前清除。

当前安全行为（HEAD `8f4352b`）：当 `vpunative=1`、`vpuectrl=0` 且 bit31 仍为 1
时，驱动在任何 HVS store 之前拒绝接管，继续使用“ARM 管 buddy、VPU 代写 dlist”
的稳定模式。`vpuectrl=1/2` 仍是危险实验选项；`bootcode-ectrl.bin` 的最终真机验证
尚未完成。因此不能在文档中把“ARM 原生接管 vpu-boot”标成已解决。

### 排查过程中被推翻的判断

这次线程中多次出现“日志不足时先给出单一根因，后续又更正”的情况，保留记录可避免
以后重复走弯路：

| 早期判断 | 后续证据与正确结论 |
|---|---|
| 所有闪烁都是固件 framebuffer 翻页 | 先有旧 `gui` 与 win32k 竞争，后来又有 start.elf 抢 `DISPLIST1`、dlist 并发修改和 vpu-boot 归还缓冲过早，必须分场景判断 |
| 粗横条主要是 AE 在半帧更新增益 | 双缓冲日志已证明 vblank 翻页存在；最终确认主要是写指针后少等一次 vsync 的 tearing，AE 只解释亮度呼吸 |
| 自有 list 被固件反复覆盖 | 部分变化是 HVS 自己写 context；错误“修复”这些字才会制造闪烁 |
| 给接管等待增加超时即可恢复 | CPU 卡在 MMIO store 指令本身，代码无法执行到超时检查 |
| vpu-boot 下 `vc4native=3/4` 都等价 | `4` 会发送 vpu-boot 不支持的 `NOTIFY_DISPLAY_DONE`；稳定配置是不加 `vpunative=1`，`vc4native=3` 仅用于兼容共用 cmdline |
| 固件一定会重建两张 list 内容 | 当时没有证据；只能通过逐字采样和重装计数验证，不能把推测写成事实 |

### 当前推荐配置与验证

#### vpu-boot（日常稳定模式）

不要加 `vpunative=1`。正常日志应包含：

```text
fb0: vpu-boot scans ARM buddy frames 1280x720 ... (8192 KiB)
vc4-drm: card0 vpu-boot KMS on ARM buddy frames, 1280x720,
         2 scanout buffers, vblank page-flip
win32k: 1280x720 on vpu-boot buddy KMS, vblank page flip,
        software cursor, DMA copies
```

此模式下 ARM 分配并绘制 buddy 双缓冲，VPU 只按 mailbox 请求更新 dlist 指针。

#### start.elf（兼容模式）

使用默认轻接管或显式 `vc4native=3`。正常日志应表示：

- 1280x720 buddy 双缓冲；
- native HVS/PV2 KMS；
- vblank page flip；
- 固件 list 已镜像；
- 自有 list 的实际修复次数在稳定状态下不持续增长。

#### 真机回归项目

1. 静态 Explorer 桌面至少运行 5 分钟，无整屏闪烁、竖纹；
2. `camview` 连续运行并快速移动镜头前物体，无粗横向 tearing；
3. AE 收敛后亮度不来回跳，`raw-mean`/曝光/增益趋于稳定；
4. 鼠标光标和窗口拖动持续可用；
5. `vc4native=0` 能安全回退到固件 framebuffer；
6. 未使用专门实验 bootcode 时，禁止把 `vpunative=1` 作为默认启动参数。
