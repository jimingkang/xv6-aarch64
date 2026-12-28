# xv6-aarch64 内核锁设计审查：对照 Linux 的 IO 与驱动加锁

审查对象：`rpi3-lock` 分支，提交 `ad5de9e`（本文所在分支从它派生，内核代码未改动）。
范围：内核里的锁原语，以及 IO 路径上怎么用这些锁（USB dwc2、workqueue、中断与线程之间的
共享数据、网络栈、块设备/SD/buf cache、console、mt7601u/brcmfmac/unicam 等驱动），逐项和
Linux 的做法比较，最后按优先级列出值得改的地方。

下文所有 `文件:行号` 都对着源码核对过。锁原语本身的用法说明见
[`readme_kernel_lock.md`](readme_kernel_lock.md)（mutex、rwsem、inode 锁、`boot_owner`），
dwc2 的队列和 URB 生命周期见 [`rpi3/usb-keyboard.md`](rpi3/usb-keyboard.md)。本文不重复这些
内容，重点看锁之间怎么配合，以及它们放在 IO 路径上合不合适。
书里的精简版在 `xv6-book` 第 5 章“锁设计审查：对照 Linux 的 IO 加锁”小节。

![执行上下文与锁、关中断忙等上限](images/locking-review.svg)

---

## 0. 结论摘要

xv6 的锁模型很简单：**每个 spinlock 都关本 CPU 的中断**，相当于 Linux 处处用
`spin_lock_irqsave`。另外有可睡眠的 mutex/rwsem，以及全局 `sleep/wakeup`。
好处是不会出现“中断处理函数和被它打断的代码抢同一把锁”的自死锁，内核抢占的条件也很简单
（开着中断就说明没持 spinlock）。代价有两个：

1. **中断延迟取决于全系统最长的一段 spinlock 临界区。** 驱动经常在 spinlock 里轮询硬件
   （USB 通道、SD 卡、UART），超时上限从几百 µs 到几秒不等。BCM2837 的 GPU 中断又全部
   路由到 cpu0，所以 cpu0 上任何一段长临界区，都会拖慢所有设备中断，以及 10 ms 定时器
   驱动的 delayed work。
2. **缺少断言和调试工具。** 没有 `in_interrupt()`/`might_sleep()`，没有 lockdep，没有原子
   位操作。下面几类错误编译和运行都不报错，只在竞争或缺页时才出事：在 spinlock 里睡眠、
   中断上下文和线程上下文对同一个变量做无锁的读改写、锁顺序反转。

按优先级排的前 5 条改进（详见 §6；§7 续审了锁原语自身和调度、进程、内存管理，新增 P1-5、P1-6、P2-7、P2-8、P3-5）：

| # | 问题 | 位置 | 风险 |
|---|---|---|---|
| 1 | `dwc2_irq` 不持锁，就对 `dwc2_irq_pending` 和 `HAINTMSK` 做读改写；其他 CPU 的 kworker 在 `usb_lock` 下也在改这两个值 | `kernel/drivers/usb/host/dwc2.c:2056-2057` | 更新丢失 → 某个通道的完成事件丢掉、通道永远被屏蔽 → 键盘或 Wi-Fi 收包卡死 |
| 2 | `workqueue_timer_tick` 先放掉 `delayed_lock`，再沿 `dwork->next` 遍历到期链表；此时 `mod_delayed_work` 可能正在用同一个 `next` 字段把它插回 `delayed_head` | `kernel/core/workqueue.c:258-264` vs `:218-231` | 定时链表被截断或损坏 → 重试、重传定时器丢失；`cancel_delayed_work_sync` 不再保证同步 |
| 3 | `control()` 完全不加锁，却共享硬件通道 0 和静态缓冲区 `setup_buf/ctrl_buf/ctrl_bounce/cfg_cache`；hub kworker 和 mt7601u kworker 会同时调它 | `dwc2.c:582-664`, `:194-205` | 控制传输互相覆盖 → 枚举失败或寄存器读到错值 |
| 4 | 在 spinlock 里调用可能睡眠或缺页的代码：`brcmfmac_xmit` 持 `brcmf_bus.lock` 时走到 `mmc_request_sync` 里的 `acquiresleep`；`net_tcp_write/read` 持 `c->lock` 时做 `copyin/copyout` | `brcmfmac.c:1678` → `sdio.c:221`；`net.c:1597`, `:1543` | 前者一旦争用就 `panic("sched locks")`；后者在用户页还没映射时直接返回 EFAULT |
| 5 | 在关中断的 spinlock 里长时间忙等：`dwc2_cdc_xmit`（≤100 ms）、mt7601u bulk（≤1 s）、`sdsector`（每扇区，≤3 s）、`printf`（≈7 ms/行）、dwc2 硬中断快速路径（≤500 µs） | 见 §4 | cpu0 上所有中断的最坏延迟到秒级；另一个 CPU 抢同一把锁时也关着中断空转 |

---

## 1. 执行上下文模型

| 上下文 | 入口 | 有无 `myproc()` | 能否睡眠 | 说明 |
|---|---|---|---|---|
| 硬中断 | `kernelirq()` `kernel/core/trap.c:168`，`userirq()` `:64` → `devintr()` `:196` | 有（被打断的那个进程） | **按设计不能，但代码里没有任何检查** | 跑在被打断进程的内核栈上；DAIF.I 由硬件置位 |
| 调度器/空闲 | `scheduler()` `proc.c:1802` | `c->proc == 0` | 否 | `mutex_lock` 在这里遇到争用会 panic（`mutex.c:46-49`） |
| kworker | `kworker()` `workqueue.c:17` | 有 | 可以 | `kthread_create`，SCHED_OTHER |
| 系统调用/缺页 | `usertrap()` `trap.c:111` | 有 | 可以 | 处理系统调用前 `intr_on()`，`trap.c:124` |
| 启动早期 | `main()`、initcall | 无 | 否 | mutex 用 `boot_owner` 支持无争用加锁（`mutex.c:32`） |

**中断路由。** `gicv3init()`（`kernel/arch/arm64/bcm2837.c:50-59`）只打开了 UART/DWC2/SDIO 的
使能位，没有配置 GPU 中断路由，所以按默认值全部送到 core 0。`gic_iar()`（`:88-108`）每次只取
一个中断源。core-local 的定时器和 mailbox IPI 每个核都有，`timerintr()` 只在 cpu0 上调用
`workqueue_timer_tick()`（`kernel/arch/arm64/timer.c:80-82`）。

**内核抢占。** `kernelirq()` 在 `devintr()` 返回后，如果
`myproc() != 0 && state == RUNNING && resched_pending()` 就 `yield()`（`trap.c:174-175`）。
注释写的是“只有没持 spinlock 时中断才是开的”。这个条件成立，因为 `acquire()` 先
`push_off()`（`spinlock.c:26`），`pop_off()` 只在 `noff` 回到 0 且原来开着中断时才重新开
（`spinlock.c:107-109`）。所以中断能进来，就说明 `noff == 0`，相当于 Linux 的
`preempt_count() == 0`。持着 mutex/rwsem 的代码可以被抢占，这和 Linux 一样。

和 Linux 相比少了两样东西：

- 没有独立的 `preempt_disable()`。想让 `cpuid()` 保持不变，只能关中断：`myproc()` 在
  `proc.c:775-778` 用 `push_off`，`kalloc` 的 per-CPU 页表在 `kernel/mm/kalloc.c:207-208`
  也用 `push_off`。
- 没有“当前是否在硬中断里”的计数，所以写不出 `in_interrupt()`。硬中断里如果调用
  `mutex_lock` 并且遇到争用，会让被打断的进程直接睡过去，代码里没有任何拦截，见 §6 P2-1。

---

## 2. 锁原语盘点

### 2.1 已有的原语

| 原语 | 实现 | 语义要点 | 对应 Linux |
|---|---|---|---|
| `struct spinlock` | `include/kernel/spinlock.h:5-11`，`kernel/core/spinlock.c` | `acquire` `:21-47`：`push_off` → `holding` 自检，递归就 panic → `sevl; wfe; ldaxrb; stxrb` 的 test-and-set → 记录 `lk->cpu`。`release` `:50-72`：`dmb ish` 后 `__sync_lock_release`（编译成 `stlr wzr`）写 0，再 `pop_off` | 相当于处处 `spin_lock_irqsave`。Linux 的 `spin_lock` 只关抢占，`_bh` 关软中断，`_irqsave` 才关硬中断 |
| `push_off/pop_off` | `spinlock.c:88-110` | 可嵌套地关中断，`intena` 记录最外层进入前的中断状态。`sched()` 要求 `noff == 1`（`proc.c:1873`） | `local_irq_save` 加 `preempt_count` 的混合 |
| `holding()` | `spinlock.c:76-82` | `locked && cpu == mycpu()`：只能回答“**本 CPU** 是否持有” | `lockdep_assert_held` / `spin_is_locked` |
| `struct mutex` | `include/kernel/mutex.h`，`kernel/core/mutex.c` | FIFO；waiter 放在睡眠进程自己的栈上；unlock 时**直接把所有权交给**队头 waiter（`:93-100`）；不可中断；禁止递归；没有乐观自旋 | `struct mutex`（Linux 有 owner 乐观自旋和 handoff 标志） |
| `struct rw_semaphore` | `kernel/core/rwsem.c` | FIFO；队头连续的读者一起放行，排着队的写者会挡住后来的读者（`:30-56`） | `rw_semaphore` |
| `sleeplock` | `kernel/core/sleeplock.c` | mutex 的兼容包装（`:12-34`） | — |
| `sleep/wakeup` | `proc.c:1938-1964` / `:1969-1982` | 拿 `p->lock` 后再放条件锁，不会丢唤醒；`wakeup` **遍历全部进程槽**，逐个拿 `p->lock`，把 `chan` 匹配的全部唤醒 | 大致等于 `wait_event` 加一个全局的 `wake_up_all`，但没有 per-event 的等待队列 |
| workqueue | `kernel/core/workqueue.c` | `pending/running/rerun` 三个标志合并重复提交（`:102-117`），同一个 work 不会并发执行；delayed work 是按到期时间排序的单链表，由 cpu0 每 10 ms 推进（`:244-265`） | 和 CMWQ 相比，缺 worker pool 并发管理、per-dwork timer 和 PENDING 位抢占协议 |
| NAPI | `kernel/net/net.c:144-240` | 每个 napi 一把 spinlock，`scheduled/missed` 两个标志合并中断，poll 放在 workqueue 里跑 | NAPI + `NET_RX_SOFTIRQ` |
| URB 状态机 | `kernel/drivers/usb/core/usb.c:203-301` | 每个 URB 一把 spinlock；`state/killed/completing` 三个字段；`usb_kill_urb` 用 `sleep(urb)` 等回调结束 | `urb->use_count` + `usb_kill_urb_queue` |
| 用户同步对象 | `kernel/core/sync.c` | mutex/sem/event/atomic，句柄带 generation 防止复用 | futex（只是相近） |
| 进程表 | `proc.c:870-872` | 只增不减的链表，先写 barrier 再发布，节点永不释放，所以无锁遍历是安全的 | “类型稳定内存”，类似 `SLAB_TYPESAFE_BY_RCU` |
| per-CPU | `kalloc.c:49-61`（pcp 页表，每个 CPU 一把锁） | 唯一真正按 CPU 分开的数据结构 | `DEFINE_PER_CPU` / `local_lock` |

下图画两个 CPU 竞争同一个 spinlock 的 6 步，一条指令一条指令地展开：
1. CPU0 无竞争拿锁；
2. CPU1 读到 1，关着中断停在 `wfe`；
3. CPU0 嵌套拿、放第二把锁，看 `noff` 怎么计数；
4. CPU0 `release` 用 `stlr` 写 0，清掉 CPU1 的独占标记，CPU1 因此收到 WFE 唤醒事件；
5. CPU1 醒来再 `ldaxrb`/`stxrb`，拿到锁；
6. CPU1 放锁，`pop_off` 恢复中断。

左边是 `struct spinlock`、`acquire`、`release`（附编译后的汇编）、`holding`、`push_off`、`pop_off` 的源码，每行标出哪个 CPU 在第几步执行。中间是每一步之后两个 CPU 的中断状态、`noff`、`intena`、event 寄存器、独占监视器，以及内存里的锁。生成脚本是 `tools/spinlock_figure.py`。

![两个 CPU 竞争同一个 spinlock](images/spinlock-two-cpus.svg)

下图以两个进程在两个 CPU 上竞争同一个 mutex 为例，按时间一行一步画出 `mutex_lock` 和 `mutex_unlock` 的交互。左边一列是 `mutex_lock`、`mutex_unlock`、`sleep`、`wakeup` 的完整源码（去掉注释，保留真实行号），每行前面的标签表示哪个进程在第几步执行这一行。中间一列是每一步之后的数据结构快照：`struct mutex m`、P2 内核栈上的 `waiter`、`proc P2`，以及它们之间的指针。`wait_lock`、mutex 本身（`owner`）和 `P2->lock` 三样东西用颜色标出当前由谁持有。图下方另有一张表，按 ①–⑦ 列出它们在 P1 和 P2 之间怎么交替。

![两个进程竞争同一个 mutex](images/mutex-two-procs.svg)

图里有两层等待：
- **在 `m->wait_lock` 上自旋（③）：** 关着中断、停在 `wfe`，只等对方几条指令。
- **在 mutex 上睡眠（④–⑥）：** 不持 `wait_lock`，让出 CPU。调用 `sleep()` 不等于马上睡着：`sleep()` 里先拿 `P2->lock`、放 `wait_lock`、设 `chan` 和 `SLEEPING`，这几句都还在 CPU1 上运行，到 `sched()` 切走才让出 CPU。

几个关键点：
- **不丢唤醒（④）：** `sleep` 先拿 `P2->lock` 再放 `wait_lock`，而 `wakeup` 要拿同一把锁。
- **直接交接（⑤）：** `mutex_unlock` 替队头设好 `owner`、置 `granted`，再叫醒它。
- **交接空窗（⑤→⑥）：** 这段时间里锁已经归 P2，却没有人在临界区里运行，要等调度器挑中 P2。

生成脚本是 `tools/mutex_figure.py`。

上图里的 `struct mutex m` 不在任何进程的栈上，它是某个内核对象的一个字段。下图按三种情况画出锁住在哪里、谁触发创建、什么时候加锁、什么时候消失。每种情况左边是带源码位置的时间线，右边是内存示意：用户空间里只有 fd 或句柄，锁本身都在内核里。

![三种情况下 mutex 的创建与生命周期](images/mutex-lifetime.svg)

- **`f->pos_lock`：** `struct file` 里的 `struct mutex`，`filealloc`（`file.c:88`）时创建，最后一次 `fileclose` 时随 `struct file` 一起 `kmem_cache_free`。`prodcons` 写控制台不锁它，`prodcons > out.txt` 时两个进程才会在 `generic_file_fwrite` 里抢它。
- **`ep->mtx`：** 静态数组 `epolls[16]` 里的 `struct mutex`，开机时 `epollinit`（`epoll.c:321`）一次建好。`epoll_create` 只借一个空槽，关闭后槽和 mutex 留下来复用，靠 `gen` 区分新旧实例。epollweb 是单线程，从不争抢。
- **用户的 `mutex_t`：** 不是 `struct mutex`，而是 `synctable.object[64]` 里的一个 ksync 对象（spinlock 加 `sleep`/`wakeup`）。父进程在 fork 之前 `sync_create`，fork 复制的只是整数句柄；`sync_destroy` 时归还槽。

生成脚本是 `tools/mutex_lifetime.py`。

内核的另一种会睡的锁是 `rw_semaphore`（`kernel/core/rwsem.c`），用在“读多写少、持锁时可能睡眠”的地方：
- **`ip->i_rwsem`：** `read`、`stat`、目录查找走 `ireadlock` → `down_read`；`write` 和修改元数据走 `ilock` → `down_write`。
- **`vm->mmap_lock`：** 缺页时 `down_read`；`mmap`、`munmap`、`exit` 时 `down_write`。

下图沿用上面 mutex 图的画法，画两个进程读写同一个文件时 `i_rwsem` 的 8 步：
1. P1 读，进入；
2. P2 也读，两个读者共享；
3. P2 读完离开；
4. P2 要写，因为 P1 还在读，排队睡下；
5. P1 读完，`rwsem_grant` 直接把锁交给写者 P2；
6. P2 去写；P1 又来读，因为有写者，排队睡下；
7. P2 写完，`up_write` 把队头的读者成串放行；
8. P1 读完，锁回到全空。

![两个进程共用一个 rw_semaphore](images/rwsem-two-procs.svg)

和 mutex 相同的部分有：`wait_lock` 只保护字段、`waiter` 放在栈上、`sleep(&waiter, &wait_lock)` 不丢唤醒、直接交接。不同的部分有：
- **读者共享：** `readers` 是一个计数，可以有多个读者同时持有。
- **写者独占：** `readers` 和 `writer` 不会同时非零。
- **按 FIFO 排队：** 只要有人在排队，新来的读者也要排队，这样写者不会饿死。代价是读者不能递归 `down_read`。

生成脚本是 `tools/rwsem_figure.py`。

### 2.2 没有的原语

| Linux 原语 | xv6 现状 | 影响 |
|---|---|---|
| `atomic_t` / `set_bit` / `test_and_clear_bit` | 没有。只有调试用的一个 LL/SC 帮助函数 `proc_sched_atomic_inc`（`proc.c:109-124`）和 `kalloc.c:82` 一处 `__atomic_fetch_add`。`rq_counter` 为了自增一次要拿一把锁（`proc.c:577`，`:589-591`） | 中断和线程共享的位图只能裸写（见 #1）；统计计数器靠“丢了也无所谓”（`blkdev.c:419`） |
| `completion` | 没有。都用“`sleep(&x, lock)` 循环检查条件”代替（unicam `:727-732`，`usb_kill_urb`，`flush_work`） | 能用，但每次 `wakeup` 都要扫全部进程 |
| `wait_queue_head` / `wait_event` | 只有 poll/epoll 用的 `wait_queue_head`（`include/kernel/wait.h`：`poll_wait`、`wake_up_poll`，项带回调）；没有 `wait_event`，其余等待仍是 `sleep/wakeup` 以通道地址为键 | 唤醒开销是 O(进程槽数)，在硬中断里也一样（`clockintr` `trap.c:184`、`net_udp_timeout_tick` `net.c:2299-2308`） |
| `rwlock_t` / `seqlock_t` | 没有（rwsem 会睡眠，不能在中断里用） | ARP/路由表这类“读多写少、中断里也要读”的数据没有合适的锁可用，目前干脆不加锁（`net.c:331-356`） |
| RCU | 没有；只有进程表那种“永不释放”的近似 | 设备注销（`unregister_netdev` `net.c:911-928`）和查找之间只能靠一把大锁或者靠运气 |
| `local_bh_disable` / softirq | 没有软中断层；下半部一律是 workqueue | 没有“线程上下文和下半部共享、但不必关硬中断”的中间档 |
| threaded IRQ | 没有通用框架；dwc2 手工实现了同样的效果：在中断里屏蔽通道（`HAINTMSK`），再 `schedule_work` | 每个驱动各写一遍，规则不统一 |
| `might_sleep()` / `in_atomic()` | 没有。`sched()` 里的 `noff != 1` 检查（`proc.c:1873`）只在**真的要睡下去**时才触发 | “持 spinlock 调 mutex”在无争用时不出错，争用时才 panic |
| lockdep | 没有。只有 `acquire` 里的同锁递归检查（`spinlock.c:27-28`）和几处“锁顺序”注释 | 锁顺序靠人记，死锁表现为关着中断的整机挂死，没有任何输出 |
| hardlockup/softlockup 检测 | 没有 | 同上 |

### 2.3 锁顺序：代码里写下来的规则

| 规则 | 位置 |
|---|---|
| `wait_lock` 在任何 `p->lock` 之前拿 | `proc.c:438-442` |
| `pcp.lock` → `zone.lock` | `kalloc.c:51` |
| `input_devices_lock` → `input_dev.lock` | `kernel/drivers/input/input.c:32` |
| inode 锁 → ext2 `fs->lock` | `kernel/fs/ext2/ext2.c:2048` |
| `uart_hw_lock` 是最内层锁 | `kernel/drivers/tty/uart.c:49-54` |
| 缺页路径对 `mmap_lock` 只用 trylock，因为调用方可能已经持有 inode 锁 | `kernel/mm/mmap.c:1018-1031` |

从代码里推出来、但没写成文字的顺序：

- `tcp c->lock` → `usb_lock` / `mt7601u.lock` / `brcmf_bus.lock` → `host->request_lock`(mutex!) 。
  TCP 发送在持有 `c->lock` 时一路调到驱动的 `start_xmit`：`net.c:494` → `netdev_xmit_on`。
- `delayed_lock` 和 `wq->lock` 从不嵌套，因为 `workqueue_timer_tick` 先放掉一把再拿另一把。
  这样做避开了锁嵌套，却带来了 #2 的竞争。
- `napi->lock` → `wq->lock`（`net.c:161-164`，`:236-237`）。
- `usb_lock` → `wq->lock` / `delayed_lock`。`dwc2_interrupt_schedule_locked` 持着 `usb_lock`
  调 `mod_delayed_work`（`dwc2.c:1019`）。

RX 方向，dwc2 和 mt7601u 都会**先放掉驱动锁，再把包交给协议栈**（`dwc2.c:1995-1999`、
`mt7601u.c:1817-1835`），这样没有形成 `驱动锁 → c->lock → 驱动锁` 的环。这一点做对了，
和 Linux 驱动放锁后再调 `netif_receive_skb`/`usb_hcd_giveback_urb` 是同一个思路。

---

## 3. 死锁检测与调试能力

- **同一把锁在同一个 CPU 上递归**：`acquire` 会 panic（`spinlock.c:27-28`），`mutex_lock`
  会 panic（`mutex.c:36-37`）。这是现有唯一的自动检查。
- **ABBA 跨 CPU 死锁**：两边都关着中断原地空转，没有超时，也不打印。Linux 有三层兜底：
  lockdep（提前报告）、`CONFIG_DEBUG_SPINLOCK` 的 lockup 检测、NMI hardlockup watchdog。
- **`holding()` 的局限**：它只能回答本 CPU 是否持有，回答不了“有没有人持有”。
  `dwc2_cdc_poll` 想用 `if(!holding(&usb_lock))` 来“避免在定时器中断里等发送方”
  （`dwc2.c:1948-1950`），但 `usb_lock` 只要被持有，持有它的那个 CPU 就关着中断，
  所以在任何能执行到这一行的 CPU 上，`holding()` 都返回 0。这个判断其实是死代码：如果锁在
  另一个 CPU 上，照样会在 `acquire` 里空转，最长可达那边 `channel_xfer` 的 100 ms。
  真正想要的语义是 `spin_trylock`。
- **抢占**：§1 已说明。抢占条件本身是对的。风险在于缺少 `in_irq` 断言之后，“硬中断里睡眠”
  会被当成普通的进程睡眠处理，悄悄地发生。

---

## 4. IO 路径逐项分析

### 4.1 USB dwc2（`kernel/drivers/usb/host/dwc2.c`）

**锁的分布。** 一把全局 `usb_lock`（`:135`，初始化时名字叫 `"usbnet"`，`:2647`）保护通道 6
（HID 中断 IN）、通道 7（hub）、通道 2（CDC RX）和 `interrupt_rx[]` 的调度状态。每个 URB 另有
一把 `urb->lock`，负责 URB 的状态机（`usb.c`）。下面这些地方**不持锁**：

| 代码 | 共享了什么 | 结论 |
|---|---|---|
| `control()` `:582-664` | 通道 0；静态 `setup_buf` `:194`、`ctrl_buf` `:195`、`ctrl_bounce` `:198`、`cfg_cache` `:205` | 调用方有 hub 事件 kworker（`dwc2_hub_wq`，`:1822-1847`）、mt7601u 寄存器读写（`mt7601u.c:370-397`，跑在 `mt7601u_wq`/NAPI）、usbkbd/usbmouse probe（`usbkbd.c:309-313`）。它们**分属不同的 workqueue**，可以同时运行。**这是竞争（#3）** |
| `dwc2_usb_bulk` `:880-929` | 通道 3/5 和每个端点的 toggle | 目前只有 mt7601u 在用，并且它在自己的 `dev->lock` 里调用，所以碰巧是串行的 |
| `dwc2_irq` `:2008-2070` | `HAINTMSK` 读改写（`:2056`）、`dwc2_irq_pending \|=`（`:2057`）、读 `interrupt_rx_inflight`（`:2033`） | kworker 在其他 CPU 上持 `usb_lock` 做同样的读改写：`:954`、`:966`、`:1408`、`:1928`、`:1545`、`:1570`。**这是更新丢失（#1）** |
| `channel_xfer` `:378-540` | `usb_route[]` | 拓扑只在 hub kworker 里改，风险较低 |

**持锁时间。** 见文首图 (b)：

- `dwc2_interrupt_rx_complete` 在 kworker 里持 `usb_lock` 时调 `udelay(250)`（`:1421`）和
  `udelay(125)`（`:1438`），等 CSPLIT 窗口。
- `dwc2_interrupt_rx_irq_fast`（`:1055-1122`）在**硬中断里**持 `usb_lock`，用
  `dwc2_wait_frame_delta` 忙等，最多 500 µs（`:1043-1050`）。
- `dwc2_cdc_xmit`（`:1899-1916`）持 `usb_lock` 调 `channel_xfer(…, 100000)`，遇到 NAK 会在
  100 ms 截止时间内一直重发（`:464-492`）。
- `dwc2_cdc_poll` 在把包交给协议栈之前放掉了锁（`:1995-1999`），这里做得对。

**URB 生命周期。** `usb_submit_urb`、`usb_hcd_giveback_urb`、`usb_kill_urb`（`usb.c:203-301`）
的写法和 Linux 一致：
- giveback 时先放掉 `urb->lock` 再调回调（`:258-267`），回调里可以重新 submit。
- kill 设置 `killed`，调用 HCD 的 `kill_urb`，再睡眠等 `completing` 清零。
- `dwc2_kill_urb`（`:1536-1589`）按“屏蔽通道 → 放锁 → `cancel_*_sync` → 拿锁清 `urb`”的顺序拆除，
  先保证中断和 work 都不再引用，再释放。

**和 Linux dwc2/HCD 对比：**

| 方面 | xv6 | Linux |
|---|---|---|
| HCD 锁 | 全局 `usb_lock`，硬中断里只有 ch6 快速路径会拿 | `hsotg->lock`，`dwc2_handle_hcd_intr` 里用 `spin_lock`，入队时用 `spin_lock_irqsave` |
| URB 链表 | HCD 自己的 `interrupt_rx[]` 轮转数组；控制和 bulk 传输是同步调用 | `usb_hcd_link_urb_to_ep()` 把 URB 挂到 `ep->urb_list`，受全局 `hcd_urb_list_lock` 保护；dwc2 再按 QH/QTD 排进 periodic/non-periodic 调度表 |
| 控制传输 | `control()` 在调用者线程里轮询 HCINT，不持锁、也不开中断 | `usb_control_msg` → 提交 URB → `wait_for_completion_timeout`；ep0 也是一条队列，天然串行 |
| 等待 | 在关中断的锁里 `udelay` 或忙等 | 全部由中断驱动；split 时序靠 SOF 中断和 hrtimer（dwc2 的 `qh->wait_timer`）；锁内从不忙等 |
| giveback | 完成 work 在 `usb_lock` 外调用 `usb_hcd_giveback_urb`（`:1528-1532`） | HCD 放锁后 giveback；`HCD_BH` 时回调统一放到 BH（tasklet，较新版本是 BH workqueue）执行 |

### 4.2 workqueue（`kernel/core/workqueue.c`）

做得好的地方：
- `queue_work` 用 `pending/running/rerun` 合并重复提交（`:101-118`）。work 正在运行时再收到
  提交，只记一个 `rerun`，跑完后再排一次（`:39-49`），保证同一个 work 不会并发执行。这和 Linux
  “PENDING 位加同一个 work 不会在两个 worker 上同时跑”的保证一致。
- 硬中断里调用安全：`wq->lock` 是 spinlock，本来就关中断。
- 每个驱动有自己的单 worker 队列：`net_wq`、`dwc2_periodic_wq`、`dwc2_hub_wq`、`mt7601u_wq`、
  `usbkbd_wq` 等，相当于 Linux 的 `alloc_ordered_workqueue`。

问题：

1. **到期链表的竞争（#2）。** `workqueue_timer_tick` 在 `delayed_lock` 里把到期项挪到局部链表
   `due`，链接复用的是 `dwork->next`。放锁（`:258`）之后才逐个 `queue_work`（`:259-264`）。
   放锁之后，到期项已经是 `delayed == 0`。如果另一个 CPU 恰好对它调用 `mod_delayed_work`
   （`:218-231`），会把它插回 `delayed_head` 并改写 `next`。cpu0 读到的 `next` 就变成了
   `delayed_head` 里的后续节点，接着用 `due->next = 0` 把那条链截断，再把不该到期的项提前
   `queue_work`。dwc2 的 ch6 完成 work 跑在 system_wq 上（任意 CPU），每个 bInterval 都对
   `dwc2_periodic_wq` 上的 `retry_work` 做 `mod_delayed_work`（`dwc2.c:1452`、`:1466`）；
   TCP 重传也是（`net.c:1705`，跑在 `net_wq`）。所以这个窗口确实会被碰到。窗口里还包括每次 `queue_work` → `wakeup` 扫进程表的时间。
   同一个窗口也让 `cancel_delayed_work_sync`（`:234-241`）失去同步保证：项已经在 `due` 里，
   cancel 看到 `delayed == 0`，`pending == 0`，于是直接返回，随后 cpu0 才把它 queue 出去。
2. **回调返回后还在访问 work。** `kworker` 在 `work->func(work)` 之后写 `work->running` 并
   `wakeup(work)`（`:35-50`）。如果回调里释放了包含该 work 的对象（Linux 允许这样做，worker
   在回调之后不再碰 work 本身），这里就是 use-after-free。目前没有驱动这样用，但这是 API 陷阱。
3. **惊群。** `queue_work` 里的 `wakeup(wq)`（`:116`）会唤醒这个队列的**所有** worker，
   system_wq 有 NCPU = 4 个；每次 `wakeup` 又要扫全部进程槽。
4. **没有并发管理，也没有优先级。** system_wq 固定 4 个 worker，单 worker 的有序队列更是
   一个 work 阻塞就整条队列停住。比如 hub 拆除/重新枚举在 `dwc2_hub_wq` 上调 `dwc2_init()`，
   里面有多次 `udelay(100000)`（`dwc2.c:1895`、`:2246` 等），这期间 hub 的下一个事件只能排队。
   worker 都是 SCHED_OTHER，键盘 ch6 的完成 work（`schedule_work`，`dwc2.c:2061`，在 system_wq
   上）要和普通进程抢 CPU。Linux 的 CMWQ 发现
   worker 睡眠会补新的 worker，另有 `WQ_HIGHPRI` 和 BH workqueue。
5. **delayed 链表按到期时间排序**，插入是 O(n)，并且只由 cpu0 推进。数据量小，问题不大。

### 4.3 中断上下文与线程上下文共享的数据

| 数据 | 写方（中断） | 写方（线程） | 保护 | 评价 |
|---|---|---|---|---|
| `dwc2_irq_pending` `dwc2.c:143` | `\|=` `:2057`，无锁 | `&= ~` 在 `usb_lock` 下，多处 | `volatile` | **有竞争。** `volatile` 不保证读改写是原子的 |
| `HAINTMSK` 寄存器 | `rd & ~channels` 再写回 `:2056`，无锁 | `rd \| bit` 再写回 `:966`、`:1928`，持 `usb_lock` | 无 | **有竞争。** 硬件寄存器的读改写同样会丢更新 |
| `interrupt_rx_inflight` | 读 `:2033` | 写，持 `usb_lock` | 无 | 只读一次，注释里承认了；可以接受，但应写成 `READ_ONCE` |
| `ticks` | `clockintr` 持 `tickslock` | 读，持 `tickslock` | spinlock | 正确 |
| console 输入缓冲 | `consoleintr` 持 `cons.lock`（`console.c:208-260`） | `consoleread` 持 `cons.lock` | spinlock | 正确，xv6 原有写法 |
| unicam 帧槽 | `unicam_irq` 持 `cam.lock` | 读帧时 `sleep(&cam.done_count, &cam.lock)` `:727-732` | spinlock + sleep | 正确，相当于 completion |
| NAPI 状态 | `napi_schedule`（`mt7601u_rx_irq` `mt7601u.c:1909`） | `napi_complete_done` | `napi->lock` | 正确；`missed` 标志处理了竞争 |
| `need_resched`/`cur_prio` | 各 CPU 自己写 | 其他 CPU 无锁读，作为提示 | `volatile` + `dsb` | 有意设计成无锁提示（`proc.h:32-39`），可以接受 |

### 4.4 网络栈（`kernel/net/net.c`）

- **每连接一把 spinlock**（`tcp_conn.lock`，`:53-54`）。用户的 `write/read` 持锁时做
  `copyin/copyout`（`:1597`、`:1543`）。`copyin` 遇到还没映射的页会调 `uva2ka_fault`，
  而它发现 `noff > 1` 就**拒绝处理缺页**，直接返回 0（`kernel/mm/vm.c:885-890`）。结果是：
  如果用户缓冲区是刚 `malloc`、还没碰过的 brk 页，或者是 mmap 的文件页，`write` 会返回 -1。
  这就是 Linux 里 `copy_from_user` 在原子上下文中的经典问题。Linux 用 `lock_sock()` 解决：
  socket 的 owner 位是可睡眠的，再配一个 `spin_lock_bh`；用户持有 socket 时，软中断收到的包
  先挂到 backlog 队列，等 `release_sock` 时再处理。
- **持 `c->lock` 一路发到驱动**（`tcp_send_at_locked` `:444-498` → `netdev_xmit_on`），驱动又在
  关中断的锁里同步完成 USB/SDIO 传输。于是一个 TCP 发送可以让本 CPU 关中断长达 1 s（mt7601u）。
  Linux 的发送路径是 `dev_queue_xmit` → qdisc，再到驱动的 `ndo_start_xmit`。驱动只把 skb 挂进
  硬件队列就返回，完成由中断或 NAPI 回收，期间不睡眠，也不忙等。
- **全局表不加锁**：`arp_cache`（`:126`，`arp_update` `:341-356` 会改写 MAC）、`routes`（`:125`）、
  `ip_id`（`:130`，`++ip_id` 出现在 `:469` 等 5 处）、`netdevices/active_netdev`。
  `net_output_path`（`:1875-1899`）返回的是 `entry->mac` **指针**，指向随时可能被覆盖的 ARP
  表项，并且最多忙等 1 s 等 ARP 回应。Linux 的邻居子系统用 RCU 查找 `neighbour`，MAC 地址由
  `neigh->ha_lock`（seqlock）保护，读的时候拷贝出来；未解析的包挂在 `arp_queue` 上，不忙等。
- **NAPI** 用 workqueue 代替 `NET_RX_SOFTIRQ`，`weight` 预算和 `missed` 重排的逻辑都对
  （`:144-240`）。差别在于 Linux 的 `net_rx_action` 每轮有总预算（`netdev_budget`，按时间也
  有上限），超出后才交给 ksoftirqd；这里各个 NAPI 只受各自 workqueue 的调度约束。
- **UDP 超时唤醒**在硬中断里遍历所有端口（`net_udp_timeout_tick` `:2299-2308`，由 `clockintr`
  每 100 ms 调用，`trap.c:190`）。每个有等待者的端口都要做一次全进程表扫描的 `wakeup`。

### 4.5 块设备 / SD / VFS / buf cache

- **buf cache**（`kernel/fs/bio.c`）：全局 `bcache.lock` 管 LRU 和查找（`:30-38`，`:65-91`），
  每个 buf 一把 sleeplock（mutex，`:53`）。这是 xv6 的原始设计：读写盘时持 buf 的 mutex，
  过程中可以睡眠，做法正确。NBUF = 64，每块 4 KiB（`include/kernel/param.h:15`）。
- **inode** 用 `i_rwsem`（`kernel/fs/fs.c:305`、`:513`、`:564`）；`mmap_lock` 是 rwsem
  （`mmap.c:5`），缺页时只 trylock（`:1028`）。这一层的锁和 Linux 的分层一致。
- **块层**：`blk_rw`（`kernel/drivers/block/blkdev.c:390-429`）只在 `blk.lock` 下维护
  `inflight` 计数，真正的 IO 在锁外调用 `bd->rw`，这里正确。
- **SD 主机**：`sdsector`（`kernel/drivers/mmc/host/sd.c:471-501`）**每个 512 B 扇区**都拿一次
  `sdlock`（spinlock，关中断），在锁里用 PIO 轮询 `wait_interrupt`（单次上限 1 s，`:311-329`），
  失败最多重试 3 次，每次重试还要复位。`sdflush` 在锁里最多轮询 5 s（`:508-525`）。`sdhost.c`
  的 `:414-462` 结构相同。一个 ext2 的 4 KiB 块要拿放锁 8 次，每次锁内是整段扇区传输时间。
  Linux 的做法：`mmc_claim_host` 是可睡眠的占用；请求发给控制器后由中断加 completion 等待
  （`mmc_wait_for_req_done`），通常用 DMA；块层用 blk-mq，每个 CPU 一个软件队列，再分发到
  硬件队列，完成时走 `blk_mq_complete_request` → 软中断或 IPI 回到提交请求的 CPU。
- **SDIO**：`mmc_request_sync` 用 `host->request_lock`（sleeplock）串行化（`sdio.c:201-228`），
  这和 Linux 的 `mmc_claim_host` 一致。问题在调用方：brcmfmac 在 spinlock 里调用它（#4）。

### 4.6 console / tty / printf

- `printf`（`kernel/lib/printf.c:63-118`）整行持 `pr.lock`，逐字符 `uartputc_sync` 同步发送
  （`console.c:35-47` → `uart.c:153-167`）。按 115200 波特率算，每字节约 87 µs，Mini UART 的
  FIFO 只有 8 字节，所以一行 80 字符大约 7 ms，**全程关中断**。另一个 CPU 同时 `printf` 也会
  关着中断等这把锁。dwc2 代码里多处强调“快速路径前别 printf”（`dwc2.c:2020-2022`），
  原因就在这里。
- `uartputc`（`uart.c:124-147`）是 xv6 的原版写法：持 `uart_tx_lock` 时，缓冲区满了就
  `sleep`，在 `sleep` 里放锁，所以正确。`uart_hw_lock` 是最内层锁（`:49-68`），设计清楚。
- Linux 自 5.10 起用无锁的 printk 环形缓冲区，打印和输出到 console 分开。较新的 nbcon 让每个
  console 由自己的线程输出；在调度器或中断这类敏感路径里用 `printk_deferred`。

### 4.7 其他驱动

| 驱动 | 锁 | 问题 |
|---|---|---|
| mt7601u | `dev->lock`（spinlock） | `mt7601u_service` 持锁跑 bulk RX 和认证/关联发送（`mt7601u.c:1680-1821`，bulk 在 `:1706`），还在锁里通过 `control()` 读写芯片寄存器（`mt7601u_set_channel` `:1291-1299`、`mt7601u_tx_stat_drain` `:901-902`）。`mt7601u_net_xmit` 持锁跑 bulk OUT（`:1935-1938` → `:999`），`channel_xfer` 的 OUT 超时是 1 s（`dwc2.c:903`）。`net_rx` 在锁外调用（`:1833-1835`），这里做得对。NAPI（`:2063`）和 state work 都挂在只有一个 worker 的 `mt7601u_wq` 上，所以 `mt7601u_service` 本身是串行执行的 |
| brcmfmac | `brcmf_bus.lock`（spinlock）+ `dcmd_lock`/`iovar_lock`（mutex） | `brcmfmac_xmit` 持 spinlock（`brcmfmac.c:1678`）→ `brcmf_send_ether_locked` → `brcmf_f2_transfer` → `sdio_rw`（`:1087`）→ `mmc_request_sync` → `acquiresleep(&host->request_lock)`（`sdio.c:221`）。**这是在 spinlock 里拿 mutex**。无争用时 mutex 走快速路径不睡，看不出问题；一旦另一个 CPU 正在发 SDIO 请求而没持 `brcmf_bus.lock`，`sleep` → `sched()` 就会 `panic("sched locks")`。同一个锁里还有 `brcmf_delay_us(100)` 的 TX 信用等待循环（`:1135-1147`） |
| unicam | `cam.lock`（spinlock）+ `cam.busy`（sleeplock） | 中断 → 锁 → `wakeup(&cam.done_count)`（`:591`、`:610`），读者 `sleep(&cam.done_count, &cam.lock)`（`:727-732`）。这是标准的 completion 写法，没有问题 |
| mbox | `mbox_lock`（spinlock） | 持锁轮询 VideoCore mailbox（`kernel/drivers/firmware/mbox.c:116-135`，`:74-83` 的 while 循环）。固件响应慢的时候同样会关很久的中断 |
| input | `input_devices_lock` → `dev->lock` | 有文档化的锁顺序，在 kworker 里上报事件，没有问题 |

---

## 5. 和 Linux 规则逐条对照

### 5.1 spin_lock / spin_lock_bh / spin_lock_irqsave / mutex 怎么选

Linux 的经验规则：
1. 数据只在进程上下文里访问，临界区里可能睡眠或耗时 → `mutex`（或 rwsem）。
2. 数据和软中断/tasklet/NAPI/定时器共享 → 进程上下文一侧用 `spin_lock_bh`，软中断一侧用 `spin_lock`。
3. 数据和硬中断共享 → 进程上下文一侧用 `spin_lock_irqsave`，硬中断一侧用 `spin_lock`。
4. 任何 spinlock 临界区都不能睡眠，也不应忙等超过几十 µs；需要等硬件时，放锁后用
   `wait_for_completion`/`wait_event`，或者用 `readx_poll_timeout` 在**不持锁**时轮询。

xv6 只有第 3 档（所有锁都关中断）和第 1 档。因为没有软中断层，第 2 档不需要。本文发现的
问题，大多是**本该用第 1 档的地方用了第 3 档**：硬件传输的整个过程放在 spinlock 里。
dwc2 的 `control()` 是另一种情况：干脆没有锁。

### 5.2 原子上下文里不能睡眠（`might_sleep`）

Linux 在 `mutex_lock`、`down_*`、`wait_event`、`kmalloc(GFP_KERNEL)`、`copy_from_user`
（`might_fault`）的入口都会调 `might_sleep()`。只要 `preempt_count != 0` 或者中断是关的，
就打印 `BUG: sleeping function called from invalid context`，**不管这次实际有没有睡**。
xv6 只在 `sched()` 真要切换时检查 `noff`，所以 #4 这类问题要等到争用才暴露。
`uva2ka_fault` 里检查 `noff > 1` 然后拒绝缺页（`vm.c:885-888`），是同一个思路的局部版本，
只是失败时悄悄返回错误，没有报告。

### 5.3 中断线程化（threaded IRQ）

`request_threaded_irq(irq, handler, thread_fn, IRQF_ONESHOT, …)`：硬中断部分只确认中断源并返回
`IRQ_WAKE_THREAD`；`IRQF_ONESHOT` 让这条中断线保持屏蔽，直到线程函数跑完；线程默认是
SCHED_FIFO 50。PREEMPT_RT 下所有中断都强制线程化，spinlock 变成可睡眠的 rt_mutex。

dwc2 已经手工实现了 ONESHOT 的效果：中断里清 `HAINTMSK` 对应位，再 `schedule_work`
（`dwc2.c:2056-2061`），work 处理完再重新打开。差别是：
- 执行者是普通优先级的共享 worker，不是专属的实时线程。
- 为了赶 split 的 125 µs 时间窗，又不得不在硬中断里放一个持锁忙等的快速路径
  （`:2017-2027`）。

如果有专属的 SCHED_FIFO 中断线程，再配一个能精确到 µs 的一次性定时器（见 §6 P1-2），
这个快速路径就可以移出硬中断。

### 5.4 completion / wait_event

Linux 每个事件一个 `wait_queue_head`，`wake_up` 只看挂在这个队列上的等待者，独占等待者只
唤醒一个。xv6 的 `wakeup(chan)` 要扫**全部进程槽**（`proc.c:1973-1981`），每个都拿一次
`p->lock`，而且会在硬中断、`queue_work`、`mutex_unlock` 这些热路径里被调用。`flush_work`、
`usb_kill_urb`、unicam 帧等待、`blkdev` 的 inflight 归零，本质上都是 completion。

### 5.5 lockdep

lockdep 把锁按“类”（初始化位置）建依赖图。每次拿锁时检查：
- 有没有形成环。
- irq-safe/irq-unsafe 有没有混用：某把锁在硬中断里拿过，就不能在开中断的地方拿。
- 持 spinlock 时有没有去拿 mutex。

它能在一次运行里找出**还没真正发生**的死锁。xv6 所有锁都关中断，irq 安全性这一项天然满足，
但锁顺序和“spinlock 里拿 mutex”这两项都没有检查。

### 5.6 per-CPU 数据

Linux 用 `DEFINE_PER_CPU`/`this_cpu_*`，靠关抢占（而不是关中断）来保证访问的是本 CPU 的数据；
`local_lock` 在 RT 下会变成真正的锁。xv6 只有 kalloc 的 pcp 一处（`kalloc.c:49-61`）。
`rq_counter` 这种全局递增计数器（`proc.c:576-593`）、各种统计值，以及调度器的全局进程链表扫描，
都可以改成 per-CPU 的。

### 5.7 RCU

Linux 在“读多写少，而且读者可能在软中断或硬中断里”的地方用 RCU：网络设备列表、路由 FIB、
邻居表、socket 哈希、模块列表、文件描述符表等。读者完全不拿锁，写者复制、更新、发布，
再等一个宽限期后释放旧数据。xv6 的进程表用“永不释放”换来了无锁遍历（`proc.c:794-797`），
这是 RCU 的一个特例：宽限期是无穷大。网络表这类结构既不能永不释放，又需要在发送路径上无锁读，
是引入 RCU（哪怕先做一个最简单的、基于每个 CPU 经过一次调度点的 quiescent state 实现）
最自然的切入点。

### 5.8 USB HCD：`urb_list` 加锁与 giveback BH

- 提交：`usb_hcd_submit_urb` → `usb_hcd_link_urb_to_ep()`，在全局 `hcd_urb_list_lock` 下把 URB
  挂进 `ep->urb_list`，同时检查 `urb->reject`。HCD 驱动在自己的锁（dwc2 是 `hsotg->lock`，
  `spin_lock_irqsave`）里把 URB 排进调度。
- 完成：HCD 在中断里 `usb_hcd_unlink_urb_from_ep()`，**放掉自己的锁**后调
  `usb_hcd_giveback_urb()`。如果设置了 `HCD_BH`，就把 URB 放进 giveback 链表，在 BH 里调回调；
  回调里重新 submit 只需要拿锁入队，不会在硬中断里做多余的事。
- 取消：`usb_kill_urb` 先 `atomic_inc(&urb->reject)`，调 `unlink`，再
  `wait_event(usb_kill_urb_queue, atomic_read(&urb->use_count) == 0)`。

xv6 的 `usb.c` 状态机在语义上和这套一一对应（`killed` 对应 `reject`，`completing` 对应
`use_count`），缺的是 ep0 和 bulk 的排队：同步传输绕开了 URB，所以失去了“同一端点天然串行”
的保护，这正是 #3 的根源。

### 5.9 块层与网络层的 softirq 加锁

- 块层：请求完成在硬中断里只做最少的事，然后通过 `BLOCK_SOFTIRQ` 或 IPI 回到提交请求的 CPU
  结束请求；驱动锁不会跨越整个 IO 过程。
- 网络：硬中断里 `napi_schedule` → `NET_RX_SOFTIRQ` → `net_rx_action` 有预算地 poll。协议栈
  的接收路径都在软中断里，socket 用 `bh_lock_sock` 和 `lock_sock` 两层锁；发送路径的
  `HARD_TX_LOCK`（`netif_tx_lock`）只保护“往环形队列里放一个描述符”这一步。

xv6 把软中断换成了 workqueue，这本身没有问题（PREEMPT_RT 下软中断实际上也是在线程里跑）。
关键的差别在于驱动的发送和接收是不是异步的。

---

## 6. 改进清单（按优先级）

工作量估计：**S** ≈ 半天到 1 天，**M** ≈ 2 到 5 天，**L** ≈ 1 到 3 周（以本项目的节奏估算）。

### P0：正确性（现在就可能出错）

#### P0-1　dwc2 中断和线程上下文对 `dwc2_irq_pending` / `HAINTMSK` 的读改写竞争　【S】
- **问题**：`dwc2_irq` 在 cpu0 上不持锁地执行 `wr(HAINTMSK, rd(HAINTMSK) & ~channels)` 和
  `dwc2_irq_pending |= channels`（`dwc2.c:2056-2057`）。kworker 在其他 CPU 上持 `usb_lock` 对
  这两个值做反方向的读改写（`:954`、`:966`、`:1408`、`:1928`、`:1545`、`:1570`、`:1616`、
  `:1673`）。`volatile` 只能保证不被编译器优化掉，不能让读改写变成原子操作。
- **风险**：更新丢失。例如 cpu1 刚读出 pending（bit4 还没置位），cpu0 置上 bit4 并屏蔽了 ch4，
  cpu1 再把清掉 bit6 的旧值写回去，bit4 就丢了：ch4 再也不会被处理，也不会被重新打开，
  mt7601u 收包卡死。`HAINTMSK` 也会出现同样的“一个通道被永久屏蔽”或“该屏蔽的通道又被打开”。
- **Linux**：`dwc2_handle_hcd_intr` 在硬中断里也拿 `hsotg->lock`（`spin_lock`），进程上下文一侧
  用 `spin_lock_irqsave`，寄存器的读改写都在锁内。
- **建议**：
  1. `dwc2_irq_pending` 改用原子位操作：写一个 `atomic_or32/atomic_andnot32`，用 LL/SC 或 LSE 的
     `ldset/ldclr` 实现，`proc_sched_atomic_inc` 的写法可以直接照搬。
  2. `HAINTMSK` 维护一份软件影子 `haintmsk_shadow`，放在一把新的最内层锁 `dwc2_hw_lock` 下
     （和 `uart_hw_lock` 是同一个模式）。所有 `HAINTMSK` 写入都经过它。中断里只拿这把短锁，
     不去拿 `usb_lock`，避免被 P1-1 中那些长临界区拖住。
  3. 等 P1-1 把 `usb_lock` 的临界区缩短以后，再考虑像 Linux 那样让中断直接拿 `usb_lock`。

#### P0-2　delayed work 到期链表和 `mod_delayed_work`/`cancel` 竞争　【S】
- **问题**：`workqueue.c:248-264`，见 §4.2 第 1 条。
- **风险**：`delayed_head` 被截断，后面的定时器永远不触发（dwc2 HID 重试、TCP 重传、mt7601u
  状态机），或者被提前触发；`cancel_delayed_work_sync` 返回后 work 仍可能被排队，驱动卸载时
  可能出现 use-after-free。
- **Linux**：每个 `delayed_work` 有自己的 `timer_list`。PENDING 位从“定时器已挂上”一直保持到
  “work 已入队”。`mod_delayed_work`/`cancel_delayed_work` 用 `try_to_grab_pending()` 处理
  “定时器回调正在执行”的中间状态。
- **建议（最小改动）**：在 `delayed_lock` 内直接调用 `queue_work`（锁顺序固定为
  `delayed_lock → wq->lock`，现在没有任何路径反过来拿）。或者给 dwork 加一个 `firing` 状态，
  并且让 `due` 链表使用一个独立的 `due_next` 字段；`mod/cancel` 遇到 `firing` 时等待或改为重排。
  前一种最简单，代价是 `wakeup` 扫表的时间也算进 `delayed_lock` 的持锁时间，做完 P2-3 后可以忽略。

#### P0-3　`control()` 没有串行化　【S】
- **问题**：`dwc2.c:582-664` 不持任何锁，却使用通道 0 和静态缓冲区（`:194-205`）。hub 事件 kworker
  （`dwc2_hub_wq`）、mt7601u（`mt7601u_wq`/NAPI，每次寄存器读写都是一个控制传输）、
  usbkbd/usbmouse probe 可以在不同 CPU 上同时进入。
- **风险**：SETUP 包或数据阶段互相覆盖，产生错误的寄存器值、枚举失败或通道超时。
  插拔 hub 下游设备时，mt7601u 正好也在工作，就是一个现实场景。
- **Linux**：控制传输也是 ep0 上的 URB，HCD 的 ep0 队列天然串行；调用者在
  `wait_for_completion_timeout` 里睡眠等待。
- **建议**：分两步。
  1. 先加一把 **spinlock** `dwc2_ep0_lock` 包住 `control()` 整个函数，`cfg_cache`/`cfg_cache_addr`
     也放进去。这一步不能直接用 mutex：mt7601u 目前在自己的 spinlock `dev->lock` 里调用 `control()`
     读写寄存器（`mt7601u.c:1291-1299`、`:901-902`），在那里拿 mutex 就成了 P0-4 那一类问题。
     spinlock 方案会把这段关中断时间算到 ep0 锁上，但不比现在更差，而且先把正确性补上了。
  2. P1-1 把 `mt7601u.lock` 换成 mutex 之后，再把 `dwc2_ep0_lock` 换成 `struct mutex`
     （调用方都在进程上下文，启动阶段 `boot_owner` 能支持），轮询期间就可以开中断了。
  `dwc2_usb_bulk` 同理，按通道 3/5 各加一把锁，不再依赖 mt7601u 碰巧在自己的锁里调用。

#### P0-4　在原子上下文里睡眠或缺页　【M】
- **问题 A**：`brcmfmac_xmit`（`brcmfmac.c:1678`）和 NAPI poll（`:1713`）持 `brcmf_bus.lock`，一路调到
  `mmc_request_sync` 里的 `acquiresleep`（`sdio.c:221`）。
- **问题 B**：`net_tcp_write/read` 持 `c->lock` 时做 `copyin/copyout`（`net.c:1597`、`:1543`），
  `uva2ka_fault` 因为 `noff > 1` 拒绝处理缺页（`vm.c:885-890`）。
- **风险**：A 只要发生争用就 `panic("sched locks")`；B 对没碰过的 brk 页或 mmap 页返回 EFAULT，
  程序看到的是间歇性的 `write` 失败。
- **Linux**：A 会被 `might_sleep` 立即报告。Linux brcmfmac 的 `ndo_start_xmit` 只把 skb 放进
  发送队列（队列由一把短 spinlock 保护）就返回，真正的 SDIO 传输由 workqueue 在
  `sdio_claim_host()`（可睡眠）里完成。B 用 `lock_sock` 把 socket 的“所有权”做成可睡眠的，
  拷贝发生在 owner 区段里，此时没有持 spinlock。
- **建议**：
  - A：既然 xmit 和 NAPI 都在进程上下文（kworker 或系统调用），把 `brcmf_bus.lock` 换成 mutex；
    只在需要和 `arasan_sdio_irq` 共享的少数字段上保留一把短 spinlock。
  - B：拆成两步：先在锁外把用户数据拷到内核暂存缓冲（或者在 `c->lock` 外先 fault-in 用户页），
    再拿 `c->lock` 合并进 `txq`。更彻底的办法是引入 `lock_sock` 风格的 owner 位。
  - 两者都应先由 P2-1 的 `might_sleep()` 断言暴露出来，再逐个修。

### P1：延迟（关中断时间与 cpu0 拥塞）

#### P1-1　把“占用硬件”和“保护状态”分成两把锁　【M～L】
- **问题**：在关中断的 spinlock 里同步等硬件：`dwc2_cdc_xmit` ≤100 ms（`dwc2.c:1904-1914`）、
  mt7601u bulk ≤1 s（`mt7601u.c:1935-1938`，`:1680-1821`）、`sdsector` 每扇区 ≤3 s（`sd.c:477-499`）、
  `sdflush` ≤5 s（`:508-525`）、mbox（`mbox.c:116-135`）。
- **风险**：所有设备中断都在 cpu0 上，cpu0 碰上这样一段，键盘 CSPLIT、UART、SDIO 卡中断、
  `workqueue_timer_tick` 都会被推迟；其他 CPU 抢同一把锁时也关着中断空转。最坏情况还会触发
  上面 TCP 那条 `c->lock → 驱动锁` 链，把关中断的时间叠在一起。
- **Linux**：用 mutex 或 `claim_host` 表示“谁在用这个控制器”（可睡眠），用很短的 spinlock 保护
  中断和线程共享的字段；等待硬件用 completion，由中断唤醒，或者在不持锁时用 `readx_poll_timeout`。
- **建议**：
  1. 每个控制器拆成 `xxx_mutex`（可睡眠，包住整个传输）加 `xxx_lock`（spinlock，只保护和中断
     共享的几个字段）。适用于 dwc2（通道级别）、`sd.c/sdhost.c`、mt7601u、brcmfmac、mbox。
  2. 第一步可以不改轮询方式，只把轮询移到 mutex 里、spinlock 外：中断立刻就能进来。
  3. 第二步把轮询换成“打开通道中断 → `wait_for_completion_timeout`”。dwc2 已经有逐通道的
     `HCINTMSK`/`HAINTMSK` 机制，`arm_rx` 就是现成的例子。
  4. SD 改成按块（4 KiB）而不是按扇区加锁，然后再考虑 DMA。

#### P1-2　dwc2 split 时序：从“硬中断里忙等”改为“一次性高精度定时器”　【M】
- **问题**：ch6 快速路径在硬中断里持 `usb_lock` 忙等最多 500 µs（`dwc2.c:1043-1050`，
  `:1090`，`:1108`）；kworker 里 `udelay(250)`/`udelay(125)` 也是持锁的（`:1421`、`:1438`）。
- **Linux**：dwc2 的 split 调度靠 SOF/帧号和 `qh->wait_timer`（hrtimer），从不在锁里等微帧。
- **建议**：BCM2835 的系统定时器有 C1/C3 两个可供 ARM 使用的比较通道（或者用每个核的物理定时器
  CNTP），实现一个最简单的单次 `hrtimer_start(ns, fn)`，在定时器中断里发出 CSPLIT。
  能用 SOF 中断（`GINTSTS.SOF`）的话更接近 Linux 的做法。

#### P1-3　printk 化 `printf`　【S～M】
- **问题**：`printf.c:70-117` 整行持 `pr.lock`，同步写 UART，每行约 7 ms。
- **建议**：先做一个单生产者-多消费者的环形缓冲：`printf` 只在 `pr.lock` 里格式化并写进缓冲，
  然后由 `uartintr`（TX 空中断）或一个 console kthread 把缓冲送出去；`panicked` 时退回同步输出。
  这和 Linux 5.10 之后“记录和输出分离”的思路一致。短期内至少在硬中断路径里禁止 `printf`，
  或者只在 `KBDTRACE` 打开时使用（`dwc2.c:2041-2055`）。

#### P1-4　`dwc2_cdc_poll` 改用 trylock　【S】
- **问题**：`holding()` 判断是死代码（§3）。
- **建议**：加 `int tryacquire(struct spinlock*)`（和 Linux 的 `spin_trylock` 一样），拿不到就直接
  返回，等下一轮 poll。

### P2：基础设施与可调试性

#### P1-5　`wait`/`waitpid`/`threadjoin` 的 copyout 不再依赖页已在内存　【S】
- **问题**：见 §7.4。状态地址落在没碰过的页上时返回 -1，并且漏掉回收僵尸。
- **建议**：系统调用入口先 `fault_in_user_range(addr, sizeof(int), 1)`；或者像 Linux 那样，
  在锁里取出退出码、摘下子进程，放锁后再 copyout。

#### P1-6　空闲核用 `wfi` 代替空转扫表　【S】
- **问题**：见 §7.3。3 个空闲核一直对所有 `p->lock` 拿放，和 `wakeup`/`sleep` 抢不公平的锁。
- **建议**：`pick_next` 返回空、且 `need_resched == 0` 时执行 `wfi`；`resched_hint` 遇到空闲核也发
  resched IPI。改完后用 `PROC_SCHED_TRACE` 看唤醒延迟有没有变长。

#### P2-1　`in_irq` 计数与 `might_sleep()`　【S】
- 在 `struct cpu` 里加 `int irq_depth`，`kernelirq/userirq` 进出时加减；`in_interrupt()` 就是
  `mycpu()->irq_depth > 0`。
- `might_sleep()`：`if(mycpu()->noff > 0 || irq_depth > 0) panic/printf("sleeping in atomic: %s", 最后一把锁名)`。
  放进 `sleep()`、`mutex_lock()`、`down_read/down_write()`、`acquiresleep()`、`uva2ka_fault()`
  的入口，**包括快速路径**。注意 `sleep()` 本身调用时就持有条件锁，所以这里的检查条件应是
  `noff > 1`（只允许持有那一把条件锁），而 mutex 的入口检查 `noff > 0`。
- 预期立刻能暴露 P0-4 的 A 和 B。

#### P2-2　轻量 lockdep　【M】
- 每个 CPU 维护一个已持有锁的栈（在 `acquire/release` 里压栈和弹栈，深度 16 足够），每把锁记录
  `lk->pc`（`__builtin_return_address(0)`）。
- 按锁名或初始化位置分类，维护一张 N×N 的“A 在 B 之前”矩阵；第一次见到反向依赖时打印两边的
  调用点。mutex/rwsem 也纳入同一张图。
- 加一个自旋超时：`acquire` 里循环超过约 1 s 就打印锁名、持有者 CPU 和持有者 pc，
  相当于 Linux 的 “spinlock lockup suspected”。
- 只在 `LOCKDEP=1` 时编译进去，默认零开销。

#### P2-3　等待队列与 completion　【M】
- 已有一部分：`894bce6` 给 poll/epoll 加了 `wait_queue_head`（`include/kernel/wait.h`、`kernel/fs/poll.c`），
  项带回调函数，TCP 连接、管道、pty、evdev、epoll 实例各有一个，见 `epoll.md`。下面说的
  `wait_event`、独占唤醒和 completion 还没有。
- 实现 `struct wait_queue_head { struct spinlock lock; struct waiter *head; }`，waiter 放在栈上
  （和 `mutex_waiter` 一样），支持独占唤醒；`wait_event(wq, cond)` 和 `wait_event_timeout` 用宏实现。
  `struct completion { int done; struct wait_queue_head wq; }`。
- 逐个替换热路径：`kworker` 和 `queue_work`（只唤醒一个 worker，顺便解决惊群）、`flush_work`、
  `cancel_work_sync`、`usb_kill_urb`、unicam 帧等待、`blkdev` inflight、TCP/UDP 收发等待、`ticks`。
- 保留全局 `sleep/wakeup` 给老代码用，新代码不再用它。

#### P2-4　原子与位操作 API　【S】
- `atomic_t`（`atomic_read/set/inc/dec_and_test/fetch_add/cmpxchg`），`set_bit/clear_bit/test_and_clear_bit`，
  以及 `READ_ONCE/WRITE_ONCE`。用 LL/SC 实现；如果目标 CPU 支持 ARMv8.1 LSE，也可以用 LSE。
  Cortex-A53 是 ARMv8.0，只能用 LL/SC。
- 用它们替换 `rq_counter_lock`（`proc.c:577`）、各种统计计数器、`dwc2_irq_pending`（P0-1），
  以及驱动里的 ready/used 标志。

#### P2-5　workqueue 加固　【S～M】
- 回调返回后不再访问 work：记录 `wq->current_work`，`flush/cancel` 按“work 地址是否是当前正在
  执行的那个”判断，而不是读 `work->running`。
- `queue_work` 只唤醒一个空闲 worker（配合 P2-3）。
- 给对延迟敏感的队列（`dwc2_periodic_wq`、`usbkbd_wq`）一个 RT 优先级参数，相当于
  `WQ_HIGHPRI`，或者先手工 `sched_setscheduler` 它们的 kthread。
- 长期再考虑 CMWQ 的“worker 睡眠时补一个 worker”。

#### P2-6　通用的 threaded IRQ 接口　【M】
- `request_threaded_irq(irq, top, thread_fn, ONESHOT)`：`top` 在硬中断里只做确认和屏蔽，然后唤醒
  该中断专属的 SCHED_FIFO kthread；thread 跑完再解除屏蔽。
- dwc2、arasan_sdio、unicam、UART RX 统一迁过去，dwc2 手写的“屏蔽 `HAINTMSK` + `schedule_work`”
  就可以删掉。

### P3：可扩展性

#### P2-7　内核拷贝缺页：从“trylock 失败就 EFAULT”改为“放锁、预取、重试”　【M】
- **问题**：见 §7.5。多线程进程里，另一个线程正好在拿 `mmap_lock` 写锁时，未预取的 copyin/copyout
  会偶发 EFAULT。
- **建议**：`FAULT_FLAG_KERNEL` 失败时返回“需要重试”，由不持 inode 锁的上层预取后重试（Linux
  `fault_in_iov_iter_*` 的做法）；短期内先给 `stat`、`getdents`、socket 等路径补上 `fault_in_user_range`。

#### P2-8　锁和实时调度：优先级继承与 kworker 优先级　【M～L】
- **问题**：见 §7.2 第 2 点和 §7.3 最后一点。mutex/rwsem 没有优先级继承，kworker 都是 SCHED_OTHER。
- **建议**：先做便宜的部分：给设备相关的有序 workqueue 一个创建参数，让它的 worker 跑在
  SCHED_FIFO（类似 `WQ_HIGHPRI`/threaded IRQ 的 50）。优先级继承只在真的需要硬实时时再考虑，
  范围限于一两把锁（类似 `rt_mutex`）。

#### P3-1　网络全局表加锁或 RCU　【M】
- 先给 `arp_cache/routes/netdevices` 各加一把 spinlock，`net_output_path` 改成**拷出** MAC
  （而不是返回指针）；`ip_id` 改成原子自增。
- 之后用 seqlock 保护每个 ARP 项的 MAC（读多写少，读者在 NAPI 和系统调用里都有）。
- 等 RCU 有了再把查找改成无锁。ARP 未解析时挂队列，不忙等 1 s（`net.c:1886-1893`）。

#### P3-2　调度器从全局链表扫描改为 per-CPU 运行队列　【L】
- `pick_next`（`proc.c:1779-1799`）、`wakeup`（`:1969-1982`）、`kill`（`:1988-2007`）都要遍历
  所有进程槽，并且每个槽拿一次 `p->lock`。4 核、几十个进程时问题不大，但它们都在中断或调度的
  热路径上。
- 改成 per-CPU 的 `rq` 加 `rq->lock`，按优先级分桶的链表，配合 P2-3 的等待队列，`wakeup` 就不用再扫表。

#### P3-3　spinlock 公平性与调试字段　【S】
- 现在的 test-and-set 锁不公平，4 核下影响不大。可以先换成 ticket lock（`ldaxr`/`stxr` 取号，
  `wfe` 等待叫号），也为以后换 qspinlock 留出位置。
- 同时加上 P2-2 提到的 `lk->pc` 字段。
- 顺手去掉多余的屏障：`ldaxrb` 之后的 `__sync_synchronize()` 和 `stlr` 之前的那一次（§7.1）；
  `locked` 字段和加锁指令的宽度统一。
- mutex/rwsem 允许新来者抢锁，加上“等太久才交接”的标志，缓解 §7.2 的锁护航。

#### P3-4　buf cache 的全局锁　【S～M】
- `bcache.lock` 是全局的，并且是 LRU 加线性查找（`bio.c:65-91`）。可以按 (dev, blockno) 哈希分桶，
  每个桶一把锁（MIT 6.S081 lock lab 的做法）。长期方向是像 Linux 那样，让 page cache 加 RCU
  承担这部分工作。

#### P3-5　用户态同步对象　【S】
- `ksync_signal` 只唤醒一个等待者；进程退出时释放它持有的 ksync mutex（§7.6）。

---

## 7. 续审：锁原语本身和非 IO 子系统

§2–§5 看的是锁放在 IO 路径上合不合适。本节回头看两件事：锁原语自己的实现，以及调度、进程生命周期、内存管理、文件这几块非 IO 的代码。行号仍对着 `ad5de9e`。

### 7.1 spinlock 的实现

`acquire`（`kernel/core/spinlock.c:21-47`）的核心是一段 LL/SC 循环：

```
sevl                 // 先给自己置一个事件，第一次 wfe 不睡
1: wfe               // 等事件
2: ldaxrb w0, [lk]   // 读锁字（acquire 语义），同时打上独占监视
   cbnz   w0, 1b     // 锁被占：回去 wfe
   stxrb  w0, 1, [lk]
   cbnz   w0, 2b     // 独占写失败：重读
```

| 方面 | 现状 | 评价 |
|---|---|---|
| 等待方式 | 锁被占时 `wfe` 睡在本核，持有者 `release` 的那次写清掉等待者的独占监视，硬件因此产生事件把它叫醒 | **正确**，这是 ARMv8 推荐的写法，和 Linux arm64 以前的 ticket lock 一样。`release` 里不需要显式 `sev` |
| 内存序 | `ldaxrb` 已有 acquire 语义，后面又加了一次 `__sync_synchronize()`（`dmb ish`，`:43`）；`release` 先 `dmb ish`（`:63`），`__sync_lock_release` 再生成一条 `stlr`（`:69`） | 正确但多余：每次加锁、放锁各多一条全屏障。Linux 只用 `ldaxr`/`stlr`（或 LSE 的 `casa`/`swpl`）。A53 上一次 `dmb ish` 通常要几十个周期，`acquire/release` 又极其频繁 |
| 锁字宽度 | `struct spinlock` 里 `locked` 是 `uint`（`include/kernel/spinlock.h:6`），加锁用字节指令 `ldaxrb/stxrb`，放锁用 32 位的 `stlr` | 小端下低字节就是 0/1，所以能用；但混用宽度的独占访问容易让人误改，建议把字段改成 `uint8` 或统一用 32 位指令 |
| 公平性 | test-and-set：放锁后谁先 `stxr` 成功谁拿到 | **不公平**。下面 7.3 的空闲调度循环会让 3 个空闲核不停地抢每个 `p->lock`，正在 `wakeup` 的核可能连续抢输。Linux 用 qspinlock（MCS 队列），4 核以内用 ticket lock 就够 |
| 自旋时的中断 | `push_off` 在自旋之前，等锁期间也关着中断 | 和 Linux `spin_lock_irqsave` 一样。只是 xv6 每把锁都是这种锁，所以“等锁时间”也算进了中断延迟（§0 的代价 1） |
| 调试字段 | 只有 `name` 和 `cpu`，`holding()` 只能回答本核是否持有 | 见 §3、P2-2 |

### 7.2 mutex 和 rwsem

两者结构相同：一把内部 spinlock `wait_lock`，FIFO 链表，waiter 放在等待者自己的内核栈上，放锁时**直接把所有权交给队头**（mutex `kernel/core/mutex.c:93-100`，rwsem `kernel/core/rwsem.c:29-56`）。

1. **直接交接带来锁护航（lock convoy）。** 只要有人在排队，放锁者就把 `owner` 改成队头 waiter 再 `wakeup`。被唤醒的进程还要等调度器把它调上来，这段时间锁“归它”但没人在用；放锁者如果紧接着又想加锁，只能排到队尾。临界区很短、争用又多时（比如 inode 锁、`pos_lock`），吞吐量受限于一次唤醒加一次上下文切换的时间。Linux 的 mutex 默认允许“抢锁”：放锁只是把锁置空，醒来的 waiter 和新来的加锁者公平竞争；另有乐观自旋（持有者正在别的核上运行，就先自旋一会儿，不睡）。被唤醒的队头 waiter 如果又抢输了，才置 `MUTEX_FLAG_HANDOFF`，让下一次放锁直接交给它，防止饿死（rwsem 的对应机制按等待超过约 4 ms 触发）。
2. **没有优先级继承，而调度器有实时优先级。** 本内核有 SCHED_FIFO/SCHED_RR（`proc.c:560-575`），却没有带优先级继承的锁。典型的反转：SCHED_FIFO 任务在 `write()` 里等某个 SCHED_OTHER 进程持有的 inode `i_rwsem`；持有者在同一个核上被别的实时任务压住，实时任务就被间接卡住，最长到 RT 限流放行为止（每秒 950 ms 之后，`RT_RUNTIME` `:572`）。Linux 的普通 mutex 同样没有优先级继承，但提供 `rt_mutex`，用于 PI futex，PREEMPT_RT 下所有 spinlock 和 mutex 也都换成它。
3. **rwsem 读锁递归会死锁，而且没有检测。** `down_read`（`rwsem.c:70-92`）不记录读者是谁。同一个进程先 `down_read`，中间另一个进程 `down_write` 排了队，再 `down_read` 同一把锁：这次因为 `head != 0` 必须排队，而写者又在等第一次读锁释放，于是死锁。Linux 有同样的语义，靠 lockdep 报“recursive read”。本内核缺页路径对 `mmap_lock` 用 trylock（`mmap.c:1049-1050`），正好避开了这个坑，但别的地方若在持读锁时又可能缺页，就会撞上。
4. **在硬中断里调用 mutex。** 硬中断里 `myproc()` 是被打断的那个进程，所以锁会被记成它的；它自己持有这把锁时会报 “recursive”，别人持有时会让被打断的进程直接睡下去。这一条已在 P2-1 记录。

### 7.3 调度器和 sleep/wakeup

- **空闲核不睡，一直扫进程表。** `scheduler()` 的循环是 `intr_on()` → `pick_next()` → 没找到就 `continue`（`proc.c:1813-1816`），整个内核除了关机路径（`reboot.c:59`）没有一条 `wfi`。`pick_next`（`:1779-1799`）每一轮都对**每个进程**拿一次 `p->lock`。结果是 3 个空闲核持续地拿放所有 `p->lock`：
  - `wakeup`、`kill`、`sleep`、`sched_tick` 要拿 `p->lock` 时，经常要和空闲核抢，而 7.1 说过这个锁不公平；
  - 这些锁所在的缓存行在核之间来回传，忙的那个核也跟着变慢；
  - 空闲核的功耗一直是满载的。

  Linux 的空闲路径是 per-CPU 运行队列为空就进 `cpuidle`（`wfi`），有任务时由唤醒方发 IPI 叫醒。本内核已经有 `kick_cpu`/`send_resched_ipi`（`:625-633`），所以最小的改动是：`pick_next` 返回空时，先确认 `need_resched == 0`，再执行一次 `wfi`。中断（时钟、设备、resched IPI）都能把它叫醒。注意 `resched_hint` 发现有空闲核就直接返回、不发 IPI（`:645-646`），因为它假定空闲核在空转、马上会扫到新任务。改成 `wfi` 后，这里要给那个空闲核发 resched IPI，否则新任务要等下一个 10 ms 时钟才被发现。
- **`wakeup` 是 O(进程数)，并且每个进程都拿一次锁**（`:1969-1982`）。mutex/rwsem 放锁、`queue_work`、各种驱动完成都要调它。这条已在 P3-2 记录；有了上一条的空闲抢锁，它的实际开销比看上去大。
- **`kill` 会唤醒任何睡着的进程**（`:1988-2007`），不分“可中断”与“不可中断”。所以每个 `sleep` 的调用方都必须在循环里重新检查条件。mutex、rwsem、`wait`、ksync 都是这样写的；新代码若写成只 `sleep` 一次，就会被 `kill` 提前叫醒。Linux 用 `TASK_INTERRUPTIBLE`/`TASK_UNINTERRUPTIBLE`/`TASK_KILLABLE` 区分。
- **kworker 都是 SCHED_OTHER**（`workqueue.c:64` 用 `kthread_create`）。实时任务等设备数据时，比如等 USB 键盘输入，真正干活的 kworker 却可能被别的实时任务压住，直到 RT 限流放行。Linux 的 threaded IRQ 默认是 SCHED_FIFO 50，高优先级 workqueue 有 `WQ_HIGHPRI`。

### 7.4 进程生命周期：`wait` 在自旋锁里 copyout

`wait`（`proc.c:1683`）、`waitpid`（`:1739`）、`threadjoin`（`:1535`）都在持有 `wait_lock` 和子进程的 `np->lock` 时，把退出码 `copyout` 到用户地址。`copyout` 遇到不在内存的页会走 `uva2ka_fault`，而它看到 `noff > 1` 就直接放弃（`kernel/mm/vm.c:885-890`）。代码注释说“syscall 路径会预先 fault-in 缓冲区”，`sys_read/sys_write` 确实这样做了（`sysfile.c:754`、`:818` 调 `fault_in_user_range`），但 `sys_wait/sys_waitpid`（`sysproc.c:100-116`）没有。

后果：状态地址落在一个还没碰过的 brk 页或 mmap 页上时，`wait` 返回 -1，**而且没有回收这个子进程**。调用方通常把 -1 当成“没有子进程了”，于是留下一个永远没人回收的僵尸。写时复制页不受影响：`copyout` 在 `vm->lock` 下直接做 `cow_break`（`vm.c:993-995`），那条路径不睡。

修法很小：`sys_wait`/`sys_waitpid`/`sys_threadjoin` 进入前，对 `addr` 调一次 `fault_in_user_range(addr, sizeof(int), 1)`。更稳的做法是 Linux 的 `wait_task_zombie`：先在锁里把子进程摘下来、取出退出码，放锁以后再 `put_user`。

### 7.5 内存管理：缺页时 `mmap_lock` 只能 trylock

`copyin`/`copyout` 在没持 spinlock 时缺页，走 `handle_user_mm_fault(..., FAULT_FLAG_KERNEL)`，对 `mmap_lock` 只 `down_read_trylock`（`mmap.c:1049-1050`）。注释写明了原因（`:1016-1020`）：调用方可能已经持有 inode 锁，而 `munmap` 是先拿 `mmap_lock` 写锁、再回写脏页去拿 inode 锁，两边一起等就是 ABBA 死锁。

问题在于 trylock 的失败条件：rwsem 有写者**正在持有或排队**（`head != 0`）就失败。所以在多线程进程里：线程 A 在一个没有预取缓冲区的系统调用里 copyout 到新页，与此同时线程 B 正好在 `mmap`/`munmap`/`sbrk`（这些都要写锁，`proc.c:1087`、`mmap.c:1262`、`:1316`），A 就会拿到 EFAULT。这是偶发的、和时序有关的失败。`read/write` 先 `fault_in_user_range` 再进文件系统，预取时用的是可睡眠的 `down_read`，所以不受影响；`stat`、`ioctl`、`getdents`、exec 参数、socket 调用等没预取的路径会受影响。

Linux 的做法是：拷贝时禁止缺页（`pagefault_disable` + `copy_from_user_inatomic`），拷不进去就先放掉 inode 锁和页锁，在锁外 `fault_in_iov_iter_readable`，再重试。本内核可以照这个思路，把 `FAULT_FLAG_KERNEL` 的失败改成“返回一个需要重试的错误码”，由不持 inode 锁的那一层负责预取后重试；或者至少在 `copyin/copyout` 的入口判断调用方是否持有 inode 锁，没持有时就用可睡眠的 `down_read`。

### 7.6 用户态同步对象（`kernel/core/sync.c`）

| 方面 | 现状 | 和 Linux futex 比 |
|---|---|---|
| 唤醒 | `ksync_signal` 一律 `wakeup(o)`（`:163`），所有等待者都醒，再抢一次 `o->lock`，只有一个能拿到 | 惊群。futex 的 `FUTEX_WAKE` 可以只唤醒 1 个 |
| 公平性 | 醒来的等待者和新来的调用者谁先拿到 `o->lock` 谁赢（`:116-128`） | 不 FIFO，也没有交接，和内核 mutex 正好相反 |
| 优先级 | 没有优先级继承 | PI futex（`FUTEX_LOCK_PI`）基于 `rt_mutex` |
| 持有者退出 | mutex 的 `owner` 只记 pid（`:128`），进程退出时不会释放 | 等待者会一直睡到被 kill。Linux 的 robust futex 链表会在退出时把锁标成 `FUTEX_OWNER_DIED` 并唤醒一个等待者 |

这些对象是给示例程序用的，问题不急，但如果要拿它做 pthread mutex，至少要补上“只唤醒一个”和“持有者退出时释放”。

下图把 ksync 和 Linux futex 并排画出来：

![ksync 与 Linux futex 对比](images/ksync-vs-futex.svg)

下图把用户态 mutex（`type = SYNC_MUTEX` 的 ksync 对象）和内核 mutex 放在一起比较，分五部分：
1. **调用路径：** 用户态每次都要 `svc` 陷入内核，再由 `getobject` 校验句柄；内核代码直接传指针调用。
2. **内存布局：** 一边是 `synctable.object[64]` 里只有计数的 `struct ksync`，另一边是 `struct mutex` 加上挂在各进程内核栈上的 `waiter` 队列。
3. **同一个场景：** P1 放锁时 P2、P3 在等。ksync 用 `wakeup(o)` 把两个都叫醒，后到的 P3 可能插队，P2 白醒一次；内核 mutex 直接交给队头 P2，P3 不受打扰。
4. **逐项对比：** 列出每一处差别和原因。
5. **相同的部分：** 两者都是 spinlock + `while` + `sleep`/`wakeup`。

![用户态 mutex 和内核 mutex](images/mutex-user-vs-kernel.svg)

生成脚本是 `tools/mutex_user_kernel.py`。

ksync 的 mutex、semaphore 和 atomic 是同一个 `struct ksync`、同一组函数，只是 `type` 不同。下图从 PV 原语讲起，最后落到 `user/prodcons.c`。

![PV 原语到生产者消费者](images/pv-prodcons.svg)

- **A，PV 原理：** S 在这里叫“变量 S”，以免和后面的 semaphore 混淆。把 Dijkstra 的定义、RTOS 单核实现和本内核的 ksync 并排画出来。RTOS 部分参考 Valvano 的《Real-Time Operating Systems for ARM Cortex-M》。RTOS 单核上靠关中断做到不可分割；本内核多核上靠 spinlock `o->lock`，它既关本核中断，又在核之间自旋。等待都靠“没有就睡，对方 V 时叫醒”。
- **B，三种工具：** atomic 保证一次 get/set 不被打断；mutex 就是初值为 1、带主人的 P/V，把一组读写变成一个整体；semaphore 是初值为 N 的 P/V，没有资源时睡眠。“只用它会怎样”一行对应 `user/mutexdemo.c` 三轮的结果。
- **C，互斥和同步：** 都拿生产者和消费者举例，每个例子只用一种工具。
  - **互斥，只用 mutex：** 即 `mutexdemo` 第 2 轮，生产者 +1、消费者 −1。两个临界区从不重叠，但谁先谁后不确定。P 和 V 在同一个进程里。
  - **同步，只用 semaphore：** 一格信箱，`empty = 1`，`full = 0`。次序被规定成“放、取、放、取”。生产者 `V(full)` 通知消费者，消费者 `V(empty)` 通知生产者，P 和 V 在不同进程里。只有一个格子时不需要 mutex。
- **D，完整示例：** 仿照上面 `mutex-two-procs.svg` 的画法。上方是 `produce()` 和 `consume()` 的源码，每行标出它是 sem P、mutex P、atomic、mutex V 还是 sem V，旁边的圈号是步骤号；实心圈表示在这一行睡下，浅色圈表示在这一行醒来或叫醒对方。下方按 ⓪–⑩ 一步一行：左边是生产者执行的语句，右边是消费者执行的语句，两侧的色条表示进程状态（运行、临界区、睡眠、就绪）。中间是这一步之后的对象快照：`empty`、`full` 的值（画成令牌）、`lock` 的值和持有者、谁睡在哪个对象上，以及 `slot[4]` 和 `put`、`get`。进程先后睡在三个地方：① `full`、④ `lock`、⑧ `empty`，三处都是 `ksync_wait` 里同一个 `while(value == 0) sleep(o, &o->lock)`。RTOS 书里 FIFO 的 `RoomLeft`、`CurrentSize`、`FIFOmutex` 正好对应这里的 `empty`、`full`、`lock`。先 P(empty) 再 P(lock) 的顺序不能反，反过来在 ⑧ 就会死锁。

生成脚本是 `tools/pv_figure.py`。

### 7.7 这一轮里做得对的地方

- **`fdget` 和 Linux 一样处理共享的 fd 表**（`kernel/fs/fdtable.c:165-185`）：fd 表只属于自己时直接返回指针，共享时（`CLONE_FILES`）给文件加一个引用，系统调用返回后统一释放。所以一个线程 `read(fd)` 时，另一个线程 `close(fd)` 不会造成 use-after-free。
- **TLB 失效会广播到所有核。** `flush_tlb`（`kernel/aarch64.h:193-199`）用的是 `tlbi vmalle1is`，前后有 `dsb ish`。多个线程共享页表、跑在不同核上时，改 PTE（COW、munmap）后其他核不会留着旧映射。代价是每次都清整个 TLB；Linux 按 ASID 和地址精确失效。
- **页缓存的锁顺序写在文件头**（`mmap.c:3-12`：`mmap_lock` → `vm->lock` → `pcache.lock`），而且守住了。`kalloc` 分配失败时会回收页缓存（`kalloc.c:304-310`），回收要拿 `pcache.lock`；本轮检查了所有持 `pcache.lock` 的区段，其中没有分配内存的调用，所以不会递归拿锁。
- **`copyout` 在 `vm->lock` 下做“检查、写时复制、拷贝”**（`vm.c:972-1003`），另一个线程的 `fork` 没法在检查和拷贝之间把页重新变成共享页。

---

## 8. 建议的落地顺序

1. **先加检测**：P2-1（`might_sleep`/`in_irq`）、P2-4（原子位操作）、P2-2 的自旋超时部分。
   这些改动都很小，加上后在 QEMU 和实板上跑一遍 USB 键盘、Wi-Fi 和 SD 读写，让问题自己暴露。
2. **修正确性**：P0-1 → P0-2 → P0-3 → P0-4，按顺序做。每条都是局部改动，分别提交。
3. **降延迟**：P1-4（trylock）、P1-5（wait 预取）、P1-6（空闲 `wfi`）和 P1-3（printf）最便宜；然后对 dwc2 做 P1-1 的 mutex 拆分（先只
   移出轮询，不改等待方式）；再做 P1-2 的单次定时器。
4. **补原语**：P2-3（等待队列/completion）完成后，再做 P2-5 和 P2-6。
5. **最后考虑扩展性**：P3 各项。

---

## 附：核对方法

- 每个 `文件:行号` 都在 `ad5de9e` 上用 `awk 'NR>=a&&NR<=b'` 打印出来核对过；锁的初始化用
  `grep -rn 'initlock(\|initsleeplock(\|init_rwsem(\|mutex_init('` 列全。
- 中断路由的结论来自 `bcm2837.c:50-59`：没有写 GPU 中断路由寄存器，用的是默认值。dwc2 代码注释里
  有一句“fast path runs on any CPU”（`dwc2.c:1063`），这是防御性的写法，实际上只在 cpu0 上执行。
- 关中断时长取自代码中的超时常量（`poll_us`、`wait_interrupt` 的 `timeout_us`、`udelay` 参数）
  和 UART 波特率，是**上限**而不是实测值。实测可以在 `acquire/release` 里加
  `r_cntvct_el0()` 打点（P2-2 的一部分）。
- 本次只做分析，没有改动内核代码。
