# xv6-aarch64 用户线程实现

当前版本在原有“一个 `struct proc` 对应一个独立地址空间”的基础上加入了真正可调度的用户线程。线程仍各有一个独立的 `struct proc`，因此每个线程都有独立内核栈、异常现场、调度状态、TID 和 CPU 亲和性；同一线程组通过引用计数 `struct vmspace` 共用 TTBR0 页表、进程地址空间大小和 mmap 区域，并且像 pthread 一样共享描述符表 `files_struct` 和当前目录 `fs_struct`（见 `readme_clone_vfork.md`）。

进程表已经不再是静态的 `proc[64]`，内核也不再在启动时为 64 个槽位预分配内核栈。用户进程、用户线程和内核线程均按需扩展动态进程表，并在创建、回收时分配和释放内核栈物理页。因此这里的“无数量限制”是指没有 `NPROC` 这种编译期固定上限；实际可创建数量仍受可用物理内存和内核虚拟地址空间限制。

## 对象关系

```mermaid
flowchart LR
    P[进程 leader\nTID = TGID] --> V[vmspace\nTTBR0 page table + sz + VMA\nrefcount + users]
    T1[线程 1\n独立 proc / trapframe / kernel stack] --> V
    T2[线程 2\n独立 proc / trapframe / kernel stack] --> V
    P --> F[files_struct\n共享 fd 表 + count]
    T1 --> F
    T2 --> F
    P --> S[fs_struct\n共享 cwd + users]
    T1 --> S
    T2 --> S
```

`switchuvm()` 从当前线程的 `p->vm->pagetable` 写入 `TTBR0_EL1`。因为同组线程指向同一个 `vmspace`，它们能直接看到相同的代码、全局变量、堆和各线程栈；但各自的内核栈和 `trapframe` 不共享，所以能在多个 Cortex-A53 核上并行运行。

## 动态进程表与内核栈

旧实现的资源关系为：

```text
proc[64]
  ├─ 固定 64 个 struct proc
  └─ procinit() 启动时一次分配并映射 64 个内核栈页
```

新实现改为：

```mermaid
flowchart TD
    A[allocproc / kthread_create / clone / fork] --> B{proc_head 中有 UNUSED 节点?}
    B -- 有 --> C[为该节点按需 kalloc 内核栈页]
    B -- 无 --> D[从 proc_cache 分配新 struct proc 节点]
    D --> E[分配稳定的 KSTACK slot]
    E --> C
    C --> F[映射到全局 TTBR1 内核页表\nPTE_NORMAL + PTE_XN]
    F --> G[留下一个未映射 guard page]
    G --> H[作为用户进程、用户线程或内核线程运行]
    H --> I[wait / tjoin 回收]
    I --> J[清除内核栈 PTE]
    J --> K[广播 TLB 失效]
    K --> L[kfree 内核栈物理页]
```

关键实现细节：

- `proc_head` 是只增长的动态链表，替代 `proc[NPROC]`；调度器、`wait()`、`wakeup()`、`kill()`、`/proc` 和 TTY 查找都遍历该链表。
- 新节点按高水位创建，并分配一个永不变化的 `kstack_slot`。节点成为 `UNUSED` 后可以再次复用。
- 每个内核栈仍是一页，虚拟地址由 `KSTACK(slot)` 得到；相邻栈之间保留一页未映射 guard page，用来捕获栈越界。
- 栈映射位于所有任务共享的 TTBR1 内核页表，标记为不可执行 `PTE_XN`。
- `freeproc()` 清除栈 PTE 后先执行跨核 TLB 广播失效，再归还物理页，防止其他 CPU 使用陈旧 TLB 访问已经复用的页面。
- `struct proc` 描述节点本身在达到新的并发高水位时分配，并故意保留在链表中。这样无需在所有无锁遍历者之间引入 RCU，就不会产生悬空 `next` 指针；占内存最多的是历史并发高水位，而不是无限持续增长。

动态内核线程和用户线程使用同一套 `allocproc()`/`freeproc()` 生命周期。两者的区别只在地址空间和入口：用户线程共享 `vmspace` 并从 EL0 入口运行，内核线程只设置内核入口函数；它们都拥有独立、按需分配的内核栈。

## 系统调用

| 调用 | 作用 |
|---|---|
| `clone(entry, arg, stack_top)` | 线程库专用（libc 里叫 `thread_clone()`）：建立同一线程组的新调度实体，共享地址空间、fd 表和 cwd，令 `x0=arg`、`SP=stack_top`、`ELR=entry` |
| `clone(fn, stack, flags, arg, ...)` | glibc 形式，走 `SYS_clone_flags`，标志取 Linux 的值，见 `readme_clone_vfork.md` |
| `vfork()` | `CLONE_VM\|CLONE_VFORK\|SIGCHLD`，父进程睡到子进程 exec 或退出 |
| `texit(status)` | 只退出调用线程；leader 调用时仍执行进程整体退出 |
| `tjoin(tid, &status)` | 等待并回收同一线程组中的指定线程；`tid=0` 表示任意线程 |
| `gettid()` | 返回当前调度实体的 TID |
| `getpid()` | 返回线程组 ID，即进程 PID/TGID |

用户库提供更安全的包装：

```c
thread_t t;

void worker(void *arg)
{
  // 访问共享全局变量或堆时应使用 mutex/semaphore/atomic。
}

thread_create(&t, worker, arg);
thread_join(&t, &status);
```

`thread_create()` 自动分配并按 AArch64 ABI 的 16 字节要求对齐 16 KiB 用户栈；启动包装函数在用户函数返回后自动调用 `texit(0)`。`thread_join()` 在内核回收线程后才释放该栈，避免 use-after-free。

## 内存与多核一致性

`sbrk()` 修改共享 `vmspace` 时持有 `vmspace.lock`。页表扩展或收缩后调用的 `flush_tlb()` 使用：

```asm
dsb ishst
tlbi vmalle1is
dsb ish
isb
```

`VMALLE1IS` 是 inner-shareable 广播失效，因此会覆盖同时运行这些线程的全部 Cortex-A53 核，不需要再发送软件 IPI。收缩地址空间时实现顺序为“清 PTE → 广播 TLB 失效 → `kfree` 物理页”，不会让另一个 CPU 用陈旧 TLB 访问已经归还给分配器的页面。

用户态 K&R 分配器也增加了基于 AArch64 `LDAXR/STXR` 的互斥保护；`morecore()` 使用锁内辅助释放函数，避免递归获取堆锁。

## 生命周期

![用户态线程的创建、运行和回收](images/thread-create-flow.svg)

（`python3 tools/thread_flow_svg.py` 生成。）

上图按时间顺序画了 `thread_create` 的全过程：

- **栈**：从 malloc 堆里分配 16 KB。这个大小低于 malloc 的 mmap 阈值，所以来自 `sbrk`，不经过 `mmap`。
- **进内核**：`SYS_clone` 调 `do_clone`，先用 `fault_in_user_range` 把栈顶页填上，然后 `allocproc`，再换成共享的 `vmspace`。
- **起点**：把 trapframe 的 `elr`、`x0`、`sp` 改成 `thread_boot`、`start`、栈顶。
- **退出和回收**：新线程 `texit` 时 `wakeup(p->vm)`，睡在 `tjoin` 里的创建者醒来，`freeproc` 回收 proc 槽，再 `free` 掉线程栈。

图下方对比了 glibc 的做法：栈用 mmap 分配并带保护页，有 TLS，join 用 `CLONE_CHILD_CLEARTID` 加 futex。

**动画：`videos/thread-create.mp4`**（视频不入库，用 `tools/manim/render_thread.sh h` 生成，脚本是 `tools/manim/thread_create_anim.py`）。

画法沿用 7.3 节的调度时序图（`svg/fig-ao-sched-log8-stack-ctx.svg`）：上半部分是 CPU 0、CPU 1 两条泳道，色条表示正在运行的任务，`[n]` 标事件，● 首次换入、○ 再次换入、z 睡眠、↻ 被抢占；下半部分是 CPU 0、主线程、b、a、CPU 1 五栏，放寄存器、`c->context`、各线程的 context 和 trapframe，随播放头一起变化。事件顺序：

1. `[1]` 主线程 `svc`，`usavereg` 存下自己的 trapframe。
2. `[2]` `do_clone` 给 a 伪造 context 和 trapframe，`make_runnable`。
3. `[3]` 主线程 `eret` 返回，拿到 tid 18。
4. `[4]` CPU 1 首次换入 a：`swtch` → `forkret` → `usertrapret` → `eret` 到 `thread_boot`。
5. `[5]` 主线程同样创建 b。
6. `[6]` 主线程在 `tjoin` 里睡眠，它的 context 第一次被真正写入。
7. `[7]` CPU 0 首次换入 b。
8. `[8]` a 被时钟中断抢占，trapframe 和 context 都换成真实值。
9. `[9]` CPU 1 再次换入 a，`ret` 回到 `sched()`，逐层返回后 `eret` 到被打断处。

哪个 CPU 跑哪个线程是示意，实测时由调度器决定。


| | 第一次运行 | 以后每次运行 |
|---|---|---|
| `context`（struct proc 里，14 个寄存器） | `allocproc` 伪造：`x30 = forkret`，`sp = trapframe` | 上次 `swtch` 存下的 |
| `swtch` 的 `ret` 去哪 | `forkret` | `sched()` 里 `swtch` 的下一条 |
| 怎么走到 `trapret` | `forkret` → `usertrapret`，把 `sp` 拨回 trapframe | `sched` → `yield` → `userirq` 逐层返回 |
| `trapframe`（内核栈顶，34 个寄存器） | `do_clone` 复制创建者的，再改 `elr`、`x0`、`x30`、`sp` | 上次 `usavereg` 存下的 |
| `eret` 去哪 | `thread_boot` | 用户态被打断的那一条 |

`context` 决定在内核里从哪里继续，`trapframe` 决定在用户态从哪里继续。

![线程刚创建完的内存快照](images/thread-create.svg)

（`python3 tools/thread_create_svg.py` 生成。数据来自 `make MMU_TRACE=2` 内核：`do_clone` 创建线程时调用 `mmu_trace_thread`，在 `make_runnable` 之前打印。）

这张是实测快照：threadtest（pid 17）刚 clone 出 tid 18、19。

**上半部分：三个任务各自的内核侧对象。**
- 每个任务有自己的 struct proc、内核栈（槽 15/16/17）和 trapframe。
- 每栏有一张“虚拟地址 / 物理地址”对照表：struct proc、内核栈、trapframe 这些内核对象，以及用户态的 sp、elr、start 记录。
  - struct proc 和 vmspace 在直接映射区，PA = VA − `0xffffff8000000000`。
  - 内核栈和用户页要查页表。
- 两个新线程的 trapframe：`elr` 都是 libc 的 `thread_boot`（`0x3fefffa898`），`sp` 分别是各自的栈顶 `0x28ff0`、`0x24fb0`。
- 两个新线程的 context：`sp` 指向 trapframe，`x30` 是 `forkret`。

**下半部分：左边是 tid 18 的虚拟地址，中间是物理地址，右边是 tid 19 的虚拟地址，每条连线是一次翻译。**
- 左右两列的用户部分完全一样，因为两个线程用同一张页表（TTBR0），同一个 VA 翻译成同一个 PA。
- 粗线是线程自己在用的页：各自的 `sp` 和 `start` 所在的堆页、`elr` 所在的 libc 页，还有自己的 struct proc 和内核栈。
- 每列最下面两行是内核地址（TTBR1）。内核映射也是共用的，这里只列该线程自己的对象。
- 中间的物理页按地址排序，还列出了主线程的内核栈、TTBR0 根页表和 vmspace 所在的 slab 页。
- **页缓存的页（只读共用）**：threadtest 的代码页、ld-xv6.so 的两页（同一个物理页 `0x3ae000`）、libc 已经用到的 6 个代码页。
- **私有页**：threadtest 含 .bss 的页、主栈、堆里碰过的页，还有 libc 的数据页。libc 数据页是“先进页缓存再复制”得到的。
- **线程栈**：两个线程栈挨着放在堆里，中间没有保护页。堆里没碰过的页没有物理页。
- **a 的 start 和 b 的栈顶**：两者地址重叠（`0x24fa0`–`0x24faf`），但不同时存在。图中 a、b 的寄存器值分别取自各自被创建的时刻；a 先跑起来，`thread_boot` 拷出 start 后就把它 `free` 了，主线程随后为 b `malloc` 栈时复用了这块内存。

- `fork()` 仍复制完整地址空间，子进程获得新 TGID 和新 `vmspace`。
- `exec()` 只允许在线程组仅剩调用者时执行，防止其他线程继续运行已经替换的页表。
- 普通线程退出成为 zombie，由 `tjoin()` 回收；其 fork 出的子进程会重新交给 `init`。
- leader 的 `exit()` 会先终止并回收同组线程，再按原 xv6 进程退出路径通知父进程。
- `kill(pid)` 以 TGID 为目标，标记并唤醒线程组全部成员。
- `ps` 现在同时显示 `TID` 和 `TGID`。

## 文件描述符语义

线程创建现在等价于 Linux 的 `CLONE_VM | CLONE_FS | CLONE_FILES | CLONE_SIGHAND | CLONE_THREAD`：描述符表和当前目录已经抽成带引用计数的 `files_struct`、`fs_struct`，同组线程共享同一张表。一个线程打开的 fd 其他线程可以直接使用，一个线程 `close(fd)` 后其他线程也看不到这个 fd；一个线程 `chdir()` 会改变整个线程组的当前目录。这与 pthread 的语义一致，但和旧版本“每个线程一张 fd 表”不同。

共享表带来的一个细节：系统调用正在使用的 `struct file` 可能被另一个线程 `close()`。`fdget()` 在表被共享时额外持有一个引用，钉在 `p->fpin[]` 里，系统调用返回时由 `fdput_all()` 释放。

## 验证

构建：

```sh
make -j4 fs.img kernel/kernel8-xv6_wifi.img
```

启动后执行：

```sh
/bin/forktest
/bin/threadtest
```

`forktest` 同时建立并回收 128 个子进程，明确越过旧的 64 槽位上限；`threadtest` 创建两个线程，用内核同步对象保护共享计数器，并允许调度到不同 CPU。成功结果为：

```text
dynamic fork test OK
threadtest: PASS counter=2000 tgid=...
```

两个线程同时 `printf` 时字符可能交错，这是当前 console 输出粒度造成的显示现象，不表示共享内存或调度错误。
