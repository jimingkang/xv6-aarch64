# epoll：红黑树、就绪队列与事件源哈希

本文说明 `rpi3-lock` 分支上的 epoll 实现（`ed277f7`、`44c640f`、`fe12cff`、`2205aef`）：数据结构、四条路径、哪里会阻塞、用了哪些锁以及为什么不会死锁，以及用 `epolltest` 和 HTTP 服务器 `epollweb` 做的测试。图由 `python3 tools/epoll_figures.py` 生成，加 `--book` 同时生成书里用的 PDF。

| 文件 | 内容 |
|---|---|
| `include/kernel/rbtree.h`、`kernel/lib/rbtree.c` | 侵入式红黑树，接口仿 Linux |
| `kernel/fs/epoll.c` | epoll 实例、epitem、通知、`epoll_ctl`、`epoll_wait` |
| `kernel/fs/file.c` | `fileclose` 在最后一个引用消失时调 `eventpoll_release` |
| `kernel/fs/sysfile.c` | `listen` / `connect` 之后调 `eventpoll_rekey` |
| `kernel/core/trap.c` | 时钟中断里调 `epoll_timer_tick` |
| `user/epolltest.c` | 内核行为测试 |
| `user/epollweb.c` | 单线程 HTTP/1.1 服务器 |

## 1. 先回答：用到 select 了吗

没有。xv6 没有 `select()`。它有一个 `poll()`（`sys_poll`，`kernel/fs/sysfile.c`），实现方式是把所有 fd 挨个 `filepoll` 一遍，没有就绪就睡在 `&ticks` 上，每 100 ms 醒来再查一次，是轮询。

`epollweb` 只有一个进程，所有 socket 都设成 `O_NONBLOCK`。它唯一会阻塞的地方是（内核里的阻塞点和锁见第 5 节）

```c
int n = epoll_wait(epfd, events, MAXEVENTS, -1);   // the only block
```

`accept`、`read`、`write` 都不会阻塞：没有新连接、没有数据或发送队列满时立即返回 -1，服务器把相应的连接改成监视 `EPOLLIN` 或 `EPOLLOUT`，回到 `epoll_wait`。

## 2. 旧实现的问题

旧 epoll 每个实例是一个定长数组：

- 每个 epoll 最多 16 个监视项，按 fd 线性查找；
- 驱动发通知时，扫描全部 16 个 epoll × 16 个槽，每个 epoll 拿一次锁；
- 就绪队列是 16 项数组，出队时整体前移；
- 带超时的 `epoll_wait` 睡在 `&ticks` 上，事件到了也要等下一个 100 ms 时钟才发现；
- `epoll_wait(-1)` 被 kill 叫醒后又睡回去，进程杀不掉；
- `EPOLL_CTL_ADD` 用 `filedup` 持有文件引用：`close(fd)` 之后管道和 socket 并没有真正关闭，对端读不到 EOF；
- ET 只在 poll 掩码变化时才报告，与 Linux 不同。

## 3. 数据结构

![epoll 数据结构](images/epoll-structures.svg)

每个 `struct epitem` 同时挂在三个地方：

| 字段 | 挂在哪里 | 谁用 |
|---|---|---|
| `rbn` | 实例的红黑树 `ep->rbr`，键 `(file, fd)` | `epoll_ctl` 查找、插入、删除，O(log n) |
| `rdllink`、`on_ready` | 实例的就绪队列 `ep->rdllist` | 通知入队，`epoll_wait` 出队 |
| `hnext`、`hpprev`、`srctype`、`srcval` | 全局事件源哈希 `ep_src_hash[64]` | 驱动通知时只找相关的 epitem |

键用 `(file, fd)` 而不只是 fd，和 Linux 一样：同一个 `struct file` 通过 `dup` 得到两个 fd 时，可以分别注册。

### 事件源

驱动在状态变化时调用通知函数，参数是"事件源"，不是文件：

| 源 | `srctype` | `srcval` | 通知点 |
|---|---|---|---|
| TCP socket | `EPS_SOCKET` | TCP 句柄 | `net.c` 的 `tcp_epollnotify`（收到段、连接建立、对端关闭、发送队列腾出空间） |
| pty 一端 | `EPS_PTY` | `pty 指针 \| master` | `pty.c` 读写、关闭 |
| 管道、evdev 等 | `EPS_FILE` | `struct file *` | `pipewrite`、`piperead`、`pipeclose`，`input.c` 每帧报告结束 |

socket 的源是 TCP 句柄，因为 TCP 层只知道句柄，不知道是哪个 `struct file`。socket 文件刚创建时句柄是 -1，`listen` / `connect` 之后才有，所以这两个系统调用最后调 `eventpoll_rekey(f)`，把已经注册的 epitem 挪到新的桶里，并入队一次，防止"句柄生效之前已经来了的事件"被漏掉。

通知函数 `epollnotify_file(file)` 只拿指针算桶，不解引用这个 file，所以文件正在关闭时调用也安全。

### 不持有文件引用

epitem 里的 `file` 不加引用计数。这和 Linux 相同，但需要在文件真正消失时把 epitem 摘掉，见第 4.4 节。

## 4. 四条路径

![epoll 的四条路径](images/epoll-flows.svg)

### 4.1 `epoll_ctl`

```text
mutex_lock(ep->mtx)
ep_find(file, fd)                         红黑树查找
ADD: kmalloc → rb_link_node + rb_insert_color
     ep_src_lock: src_key → 挂进桶
     ep->lock: 入就绪队列（让下一次 wait 看一次当前状态）
MOD: 改 events / data，入就绪队列
DEL: ep_remove（出哈希、出就绪队列、rb_erase、kfree）
mutex_unlock
```

ADD 和 MOD 之后无条件入队，不在 ctl 里调 `f_op->poll`：如果当前已经就绪，下一次 `epoll_wait` 会报告；如果没有，它出队一次就丢掉，等下一次通知。

### 4.2 事件到达

```c
static void
ep_notify(int type, uint64 val)
{
  acquire(&ep_src_lock);
  for(it = ep_src_hash[src_bucket(val)]; it; it = it->hnext)
    if(it->srctype == type && it->srcval == val){
      acquire(&it->ep->lock);
      ep_queue_locked(it->ep, it);     // 不在队列上才挂到队尾，wakeup(ep)
      release(&it->ep->lock);
    }
  release(&ep_src_lock);
}
```

通知路径只搬指针：不调 `f_op->poll`，不分配内存，不睡眠，所以在中断、kworker 里，或者持着源自己的锁（TCP 的 `c->lock`）时都可以调用。`on_ready` 保证同一个 epitem 在队列上只出现一次。

### 4.3 `epoll_wait`

```text
mutex_lock(ep->mtx)
loop:
  budget = nready                     每个已就绪项最多看一次
  while budget-- && total < maxevents:
      ep->lock: 摘队头，on_ready = 0
      current = f_op->poll(file)      只持 ep->mtx
      if current:
          放进 out[]，满 16 个 copyout 一次
          LT: 放回队尾；ET: 不放回
  有结果 → mutex_unlock，返回个数
  timeout == 0 → 返回 0
  mutex_unlock
  ep->lock: 睡在 ep 上，直到 nready > 0、被 kill、超时、实例被关闭
  mutex_lock，回到 loop
```

几点设计：

- **预算。** 一次只看开始时已经在队列上的项。LT 的项报告后立刻放回队尾，如果不设预算，一个一直可读的 socket 会让 `epoll_wait` 原地打转。
- **poll 只持 `ep->mtx`。** `f_op->poll` 会去拿源自己的锁（`c->lock`、`pi->lock`）。而通知路径是"持源锁 → 拿 `ep->lock`"，如果 poll 时还持着 `ep->lock`，就是 AB-BA 死锁。`ep->mtx` 是睡眠锁，通知路径从来不拿它。
- **`ep->mtx` 保证 epitem 和 file 还活着。** 关闭路径要拿同一个 mutex 才能删除 epitem，所以 wait 持有 mutex 期间，正在 poll 的 file 不会被拆掉。
- **睡前放 mutex。** 另一个线程可以在这期间 `epoll_ctl`，关闭路径也能进来摘 epitem。
- **ET。** 和 Linux 一样：每次通知入队一次，报告当前状态，不放回。新数据到达会再次通知，所以会再报一次；旧实现要求 poll 掩码变化才报。

**超时与 kill。** 所有等待都睡在 `ep` 上，事件入队时 `wakeup(ep)` 立即叫醒。带超时的等待把 `ep->timed_waiters` 加一；时钟中断每 100 ms（`ticks` 的粒度）调一次 `epoll_timer_tick()`，只叫醒有 `timed_waiters` 的实例，让它们检查期限。每次睡前检查 `killed`，被杀时返回 -1。

### 4.4 关闭

`fileclose` 把引用减到 0 之后、真正拆 file 之前，放掉 `ftable.lock`，调

```c
void
eventpoll_release(struct file *f)
{
  for(;;){
    acquire(&ep_src_lock);
    // 在 f 的桶里找 file == f 的 epitem，记下它的 ep
    release(&ep_src_lock);
    if(ep == 0)
      return;
    mutex_lock(&ep->mtx);          // 等正在 poll 这个 file 的 wait 用完
    it = ep_find_file(ep, f);      // 放锁期间可能已被 DEL，重新找
    if(it)
      ep_remove(ep, it);
    mutex_unlock(&ep->mtx);
  }
}
```

然后才调 `f_op->release` 关闭管道端或 socket。`epolls[]` 是静态数组，所以放掉 `ep_src_lock` 之后 `ep` 指针仍然有效；拿到 mutex 后重新查找，处理期间被别人删掉的情况。没有任何 epitem 时（`ep_total_items == 0`）直接返回，不影响普通文件的关闭。

关闭 epoll 实例本身时，`epollclose` 拿 mutex 删除全部 epitem，把 `used` 清零并叫醒所有等待者；醒来的 `epoll_wait` 发现 `used == 0`，或者槽位已经被 `epollalloc` 重新分配（`gen` 变了），返回 -1。

## 5. 阻塞与锁

![epoll 的阻塞点与锁](images/epoll-blocking-locks.svg)

### 5.1 有没有阻塞

分三层看。

**用户态。** `epoll_wait` 的 `timeout` 决定它阻不阻塞：

| `timeout` | 行为 |
|---|---|
| `0` | 不阻塞：扫一遍就绪队列就返回，没有就返回 0 |
| `-1` | 一直等，直到有事件、被 kill 或 epoll 被关闭 |
| `> 0` | 最多等这么久，按 100 ms 向上取整；有事件立即返回 |

epoll 不会把被监视的 fd 变成非阻塞。如果拿到 `EPOLLIN` 后用阻塞 `read` 读 socket，读空了照样会睡在 socket 自己的 `sleep(c)` 上。`epollweb` 把所有 socket 设成 `O_NONBLOCK`，所以整个服务器唯一的阻塞点是 `epoll_wait(-1)`。

**内核里的睡眠点。** 整个 epoll 只有三处可能让进程睡：

| 位置 | 睡在哪里 | 睡时持有 | 谁叫醒 |
|---|---|---|---|
| `epoll_wait` 没有事件 | `sleep(ep, &ep->lock)` | 什么都不持：`ep->mtx` 已放，`ep->lock` 由 `sleep` 原子地放掉 | 通知入队的 `wakeup(ep)`；`kill`；时钟的 `epoll_timer_tick`；`epollclose` |
| `mutex_lock(&ep->mtx)` 时有人持有 | `sleep(&waiter, &m->wait_lock)`，按 FIFO 排队 | 什么都不持 | `mutex_unlock` 把所有权直接交给队头 |
| `copyin` / `copyout` 缺页 | 缺页处理（分配页、读文件） | `epoll_ctl` 时不持锁；`epoll_wait` 时持 `ep->mtx` | 缺页处理完 |

第一处是正常的“等事件”，可以很久；后两处都很短。`ep->mtx` 的持有者只做红黑树操作、出入队和 `f_op->poll`（只拿自旋锁），唯一可能睡的是 `copyout` 缺页。

**从不睡的部分。** 通知（`epollnotify_*` → `ep_notify`）、时钟中断里的 `epoll_timer_tick`、`epoll_create`、红黑树和就绪队列操作、`kmalloc`（slab 只用自旋锁）都不睡。这是通知能在 kworker 里、持着 TCP 的 `c->lock` 时调用的前提。

**不丢唤醒。** `epoll_wait` 检查 `nready` 和调 `sleep` 都在 `ep->lock` 下；`sleep` 先拿 `p->lock` 再放 `ep->lock`。通知方要入队就得先拿 `ep->lock`，入队后才 `wakeup(ep)`，而 `wakeup` 要拿到等待者的 `p->lock`。所以“检查条件”和“变成 SLEEPING”对通知方是原子的。放掉 `ep->mtx` 到拿起 `ep->lock` 之间来的事件也不会丢：它已经入队，`nready > 0`，循环不会去睡。

`epoll_timer_tick` 不拿锁先看一眼 `timed_waiters`，看漏了只是晚一个时钟（100 ms）发现超时，不会漏掉事件，因为事件走的是 `wakeup(ep)`，不靠时钟。

### 5.2 用到哪些锁

epoll 自己有四把锁：

| 锁 | 类型 | 保护 | 谁拿 |
|---|---|---|---|
| `ep->mtx` | mutex（睡眠锁，每实例一把） | 红黑树；epitem 的字段；epitem 和它指向的 file 的寿命 | `epoll_ctl`、`epoll_wait` 扫描、`eventpoll_release`、`epollclose` |
| `ep_src_lock` | 自旋锁（全局一把） | 事件源哈希 `ep_src_hash`、`ep_total_items`、epitem 的 `hnext/srctype/srcval` | 通知、ADD、`ep_remove`、rekey、`eventpoll_release` 查找 |
| `ep->lock` | 自旋锁（每实例一把） | `rdllist`、`on_ready`、`nready`、`timed_waiters`、`used`；也是 `sleep` 的条件锁 | 通知、`epoll_wait`、ctl 入队、时钟、`epollalloc`、`epollclose` |
| `epoll_table_lock` | 自旋锁 | `epolls[]` 的槽位分配 | `epollalloc` |

还会碰到这些别处的锁：

| 锁 | 在哪里碰到 |
|---|---|
| `m->wait_lock` | `mutex_lock` / `mutex_unlock` 内部 |
| `p->lock` | `sleep` / `wakeup` |
| `files->lock` | `fdget`：多线程共享 fd 表时，先钉住目标 file（`filedup`），系统调用结束时再放 |
| `ftable.lock` | `fileclose` 减引用；调 `eventpoll_release` 之前放掉 |
| 源锁 `c->lock`、`pi->lock`、`pt->lock`、`dev->lock` | `f_op->poll` 里拿；TCP、evdev、`ptyclose` 持着它们发通知 |
| slab 锁 | `kmalloc` / `kfree` epitem |

`fdget` 的钉住保证了一种竞争是安全的：线程 A 在 `epoll_ctl(ADD)`，线程 B 同时 `close` 同一个 fd。被钉住的 file 引用不会降到 0，`eventpoll_release` 要等 A 的系统调用结束、放掉钉住的引用时才运行，那时 epitem 已经在哈希里，会被找到并摘掉。

### 5.3 锁的顺序，为什么不会死锁

```text
ep->mtx  →  ep_src_lock  →  ep->lock  →  p->lock
   │                           ↑
   └→ 源锁 ───────→ ep_src_lock ┘          epoll_table_lock → ep->lock
```

这是一张有向无环图。几条规则保证它没有环：

1. **睡眠锁在最外层。** 持任何自旋锁时都不拿 `ep->mtx`（持自旋锁时中断是关的，不能睡）。所以没有边指向 `ep->mtx`。
2. **`f_op->poll` 只持 `ep->mtx`。** 通知路径是“源锁 → `ep_src_lock` → `ep->lock`”。如果 poll（要拿源锁）时还持着 `ep->lock`，就会出现 `ep->lock → 源锁` 的反向边，形成 AB-BA。`epoll_wait` 因此每次先在 `ep->lock` 下摘一个 epitem，放锁，再 poll。
3. **通知不调 poll。** 所以不存在 `ep_src_lock → 源锁` 或 `ep->lock → 源锁`。
4. **`eventpoll_release` 先找后锁。** 顺序要求先 `ep->mtx` 后 `ep_src_lock`，所以它在 `ep_src_lock` 下只记下 `ep`，放掉，再拿 `ep->mtx`，拿到后重新查找。`epolls[]` 是静态数组，放锁期间 `ep` 指针不会失效。
5. **`fileclose` 不持 `ftable.lock` 进 epoll**，epoll 也从不在持 `ep->mtx` 时关闭文件。
6. **中断。** `acquire` 里 `push_off` 关中断。唯一在硬中断里进 epoll 的是 `epoll_timer_tick`（拿 `ep->lock`）；同一个核上持 `ep->lock` 的代码不会被时钟打断，所以不会自己等自己。
7. **嵌套 epoll。** 外层 `epoll_wait` poll 内层 epoll 时是“外层 `ep->mtx` → 内层 `ep->lock`”。`epoll_file_poll` 只拿内层的自旋锁、不拿内层 mutex，所以即使 A 监视 B、B 又监视 A 也没有环。

### 5.4 与 Linux 对比

| | xv6 | Linux（`fs/eventpoll.c`） |
|---|---|---|
| 实例锁 | `ep->mtx` mutex + `ep->lock` 自旋锁 | 同样是 `ep->mtx` mutex + `ep->lock`（自旋类锁） |
| 事件到达 | 驱动调 `epollnotify_*`，在源哈希里找 epitem | 每个 epitem 在源的 wait queue 上挂一个 `ep_poll_callback`，`wake_up` 时持 wait queue 锁调用 |
| 等待 | `sleep(ep)`，`sleep/wakeup` 以地址为通道 | 等待者挂在 `ep->wq` 等待队列上 |
| 嵌套 | 不唤醒外层，不检查环和深度 | 加入嵌套 epoll 时检查环和嵌套深度，内层事件经 `ep->poll_wait` 唤醒外层 |

结构上一样：通知只入队、不 poll，poll 在可睡的 mutex 下做。差别在“通知怎么找到 epitem”：Linux 由每个源自己的 wait queue 回调，xv6 没有 wait queue（见 `locking-review.md`），所以用全局源哈希代替。

## 6. 红黑树

`kernel/lib/rbtree.c` 是侵入式红黑树：节点嵌在宿主结构里，用 `rb_entry` 取回宿主，比较函数由调用者在查找、插入时自己写，库只负责再平衡。

```c
struct rb_node { struct rb_node *parent, *left, *right; int color; };

// 插入：调用者先找到位置
rb_link_node(&it->rbn, parent, link);
rb_insert_color(&it->rbn, &ep->rbr);
// 删除、遍历
rb_erase(&it->rbn, &ep->rbr);
for(n = rb_first(&ep->rbr); n; n = rb_next(n)) ...
```

实现用 CLRS 的算法，叶子是空指针。删除后修复时，被移动的节点 x 可能为空，所以 `erase_color(root, x, parent)` 单独带着 x 的父节点。在宿主机上做了 40 万次随机插入、删除，每一步都检查父指针、中序有序、没有红红相连、各路径黑高相同、遍历计数正确。

## 7. 相关的上限

epoll 不限数量之后，瓶颈变成了别处的定长表：

| 参数 | 旧 | 新 | 位置 |
|---|---|---|---|
| `NOFILE`（每进程 fd） | 16 | 64 | `include/kernel/param.h`，fd 数组在 `files_struct` 里 |
| `NTCP`（TCP 连接） | 16 | 48 | `kernel/net/net.c`，每个连接约 31 KB，BSS 现在约 2.3 MB |
| `NEPOLL`（epoll 实例） | 16 | 16 | 没有改 |

`EPOLL_MAX_WATCH 16` 留在 `include/uapi/epoll.h` 里只是为了旧程序 `epollserver` 能编译，内核已经不用它。

## 8. 测试

### 8.1 `epolltest`

在 QEMU（`raspi3b`）里运行 `epolltest`，6 组全部通过：

| 组 | 做法 | 结果 |
|---|---|---|
| 多项 | 一个 epoll 加 25 个管道，写其中 13 个 | 25 个 ADD 都成功，正好报告那 13 个；全部关闭后实例为空 |
| ctl 错误 | 重复 ADD，MOD / DEL 未注册的 fd | 都返回 -1 |
| LT / ET | 同一个管道分别注册 LT、ET | LT 每次都报；ET 报一次，写入新数据后再报一次 |
| 超时唤醒 | 另一个进程 20 ms 后写管道；空等 250 ms | 平均 21 ms、最慢 24 ms 返回；空等 283 ms 后返回 0 |
| 关闭 | 写端在 epoll 里，关闭写端 | epitem 自动摘除，读端读到 EOF，`read()` 返回 0 |
| kill | 子进程阻塞在 `epoll_wait(-1)`，父进程 kill | 子进程 0–2 ms 内退出 |

### 8.2 `epollweb`

![Linux 与 xv6 的 epoll web 服务器](images/epoll-webserver.svg)

上图把 Linux 常见的 epoll 服务器写法（非阻塞 + ET，`accept4` 循环到 `EAGAIN`）和 `epollweb` 并排对照，并按时间顺序画出很多客户同时连进来时的通信过程：

1. N 个连接握手完成，排进监听 socket 的 accept 队列；TCP 调 `tcp_epollnotify(监听)`，lfd 的 epitem 进就绪队列，叫醒睡在 `epoll_wait(-1)` 的进程。
2. `accept_all()` 循环 `socket_accept` 直到返回 -1，每个新连接 `epoll_ctl(ADD)`：**红黑树插入**一次，同时挂进源哈希。
3. 客户发请求，TCP 对每个连接发通知，就绪队列攒了 k 项；一次 `epoll_wait` 全部带回（实测最多 39 个），这一步**不碰红黑树**。
4. `service()` 读到 -1、解析、写到 -1；发送队列（8 KiB）满了就 `watch(c, EPOLLOUT)`，即 `epoll_ctl(MOD)`：**红黑树查找**；对端 ACK 后收到 `EPOLLOUT`，写完再 MOD 回 `EPOLLIN`。
5. 客户关闭，`read` 返回 0，`drop()` 做 `epoll_ctl(DEL)`（**rb_erase**）再 `close`。

时序图右边一列是每个阶段在内核里实际走的函数，和左边的箭头对齐，用同一条底色带连起来。

- **收包一侧：** 按实板的 SDIO Wi-Fi（brcmfmac）画。
  - 中断里只做一件事：`devintr → arasan_sdio_irq` 关掉 CARD_INT，`brcmfmac_sdio_irq → napi_schedule` 把收包排进 `brcmf0_wq`。
  - 收包在 `brcmf0_wq` 里：`napi_workfn → brcmf_napi_poll → brcmf_rx_dispatch_locked`（持 `brcmf_bus.lock` 从 SDIO 读 SDPCM 帧），放锁后 `net_rx_dev → tcp_rx → tcp_epollnotify → ep_notify → ep_queue_locked → wakeup(ep)`。
  - QEMU 测试用的是 usb-net，收包从 `dwc2_irq` 经 `dwc2_cdc_rx_work → usbnet_rx` 进来，`net_rx_dev` 之后完全相同。
- **进程一侧：** 从 `usertrap → syscall` 进来。
  - `epoll_wait` 只在 `sleep(ep, &ep->lock)` 处阻塞。
  - `epoll_ctl` 的 ADD/MOD/DEL 经过 `ep_find`、`ep_rb_insert`、`rb_erase`。
  - `read`/`write`/`accept` 走到 `net_tcp_*` 时都是非阻塞返回。

调用链里标出了查树、阻塞的位置，以及 `ep_src_lock`、`ep->lock` 在哪一步拿。

红黑树只在 `epoll_ctl` 的 ADD / MOD / DEL（以及 close 时自动摘除）里用到，用来按 `(file, fd)` 查重、查找和删除；事件到达走源哈希，`epoll_wait` 只看就绪队列。Linux 也一样：`ep_find()` 只在 `epoll_ctl` 里查树，事件由 `ep_poll_callback` 挂进 `rdllist`。整个服务器只阻塞在 `epoll_wait(-1)`，`accept`、`read`、`write` 都是非阻塞的。

`make qemu` 的网络（`QEMUNETOPTS`）没有端口转发。测试时在同样的 QEMU 命令行里把 `-netdev` 改成

```text
-netdev user,id=net0,ipv4=on,ipv6=off,net=10.0.2.0/24,hostfwd=tcp:127.0.0.1:18080-:8080
```

然后在 xv6 里运行 `dhcp usb0`（得到 10.0.2.15）和 `epollweb &`，在宿主机上访问 `http://127.0.0.1:18080/`。QEMU 的 USB 网卡要 `cb9f75b`（dwc2 接收不再卡住）之后才能用。

路由：`/`（HTML 页面）、`/stats`（当前和峰值连接数、请求数、`epoll_wait` 次数、一次返回的最多事件数）、`/big`（64 KiB，测试发送队列满时的 `EPOLLOUT`）、`/quit`。连接默认 keep-alive，所以空闲的连接也一直注册在 epoll 里。

从宿主机经端口转发测试：

| 测试 | 结果 |
|---|---|
| 40 个长连接同时打开，每个请求 3 轮 | 120 个请求全部 200 OK，用时 1.3 s；`/stats` 显示 open 40、peak 40 |
| 5 个连接同时下载 `/big` | 每个 65536 字节，内容正确，0.2 s |
| 客户端全部关闭 | 一次 `epoll_wait` 返回 39 个事件（max batch 39） |
| `/quit` | 返回 "bye"，服务器打印 peak 40 connections、169 requests、259 waits 后退出 |

下图用 `mutex-two-procs.svg` 的画法，一步一步画三个客户（C1、C2、C3）连进来、发请求、断开时，`epollweb`（W，CPU0）和 Wi-Fi 收包线程 `brcmf0_wq`（K，CPU1）怎样共用一个 epoll 实例：

![epollweb 和三个客户连接的通信流程](images/epoll-webserver-flow.svg)

- **左边一列：** 摘出 `epollweb.c`、`epollctl`、`ep_remove`、`epollwait`、`socket_poll`、`net_tcp_poll`、`tcp_rx`、`ep_notify` 的相关行，每行标出 W 或 K 在第几步执行它。
- **中间每一行：** 是这一步之后的 `proc W`、`struct epoll`（`ep->mtx`、`nready`、`rdllist`）、红黑树和 TCP 连接。

图里的 9 步依次是：
1. W 用 `epoll_ctl(ADD)` 注册监听 socket；
2. W 第一次 `epoll_wait` 查一遍没事，放掉 `ep->mtx`，睡在 `ep->lock` 上；
3. K 收到 C1 握手的最后一个 ACK，通过 `tcp_epollnotify` → `ep_notify` 按事件源 hash 找到 lfd 的 epitem，放进就绪链表，`wakeup(ep)`；
4. W 醒来，对 lfd 调 `.poll` 再确认一次，返回 1 个事件；
5. W `accept` C1，`epoll_ctl(ADD)` 把它插进红黑树；
6. W 再次 `epoll_wait`，链表里的两项都白查，W 又睡下；
7. K 一批处理三帧：C1 的请求、C2 和 C3 的握手。C2、C3 两次通知 lfd，但 `on_ready` 去重，lfd 只进链表一次；
8. W 一次拿到 c1、lfd 两个事件：答复 C1，`accept_all` 从 lfd 的一个事件里 accept 出 C2、C3 两个连接，树里变成 4 个节点（插入 c2 时旋转一次，插入 c3 时只变色）；
9. C1 的 FIN 和 C3 的请求在同一批到达：W 一次 `epoll_wait` 拿到两个事件。c1 读到 0，`epoll_ctl(DEL)` 把它从树、hash 和链表里删掉；c3 读到请求后写回答复。

图下方说明了几件事：
- 红黑树由内核 mutex `ep->mtx` 保护，和用户态 ksync 无关；
- 三把锁各管什么；
- 文件的 `.poll` 只负责查询当前状态，通知靠驱动显式调用 `epollnotify_*`；
- 和 Linux 的区别：Linux 用 `poll_table` 和 `ep_poll_callback` 把回调挂到文件的等待队列上。

生成脚本是 `tools/epoll_flow_figure.py`。

### 8.3 回归

用改动前的 `rpi3-lock`（`cb9f75b`）做对照，`forktest`、`clonetest`、`posixtest`、`cowtest`、`ptytest`、`mmaptest`、`pcachetest` 以及一条 shell 管道，在新旧两个内核上的输出完全相同。

`usertests` 在旧内核上同样会卡住（完整跑停在 `execout`，单独跑 `usertests pipe1` 也停在开头），所以没有用它做对照。

## 9. 没有做的

- **嵌套 epoll**：一个 epoll 监视另一个 epoll 时，内层有事件不会叫醒外层。`epoll_file_poll` 能返回正确的掩码，但没有通知。
- **超时精度**：纯超时仍按 100 ms 向上取整（`ticks` 的粒度）；事件到来能立即唤醒。
- **`NEPOLL` 仍是 16**：实例放在静态数组里，`eventpoll_release` 依赖这一点（放锁之后 `ep` 指针仍然有效）。改成动态分配需要给实例加引用计数。
- `EPOLLONESHOT`、`EPOLLEXCLUSIVE` 没有实现。
- `epollserver`、`sshd`、`tcpd`、`camserver` 这些已有的 epoll 用户没有单独重测。
