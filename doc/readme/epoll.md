# epoll：红黑树、就绪队列与等待队列

本文说明 `rpi3-lock` 分支上的 epoll 实现（红黑树 `ed277f7`、`44c640f`、`fe12cff`、`2205aef`；等待队列 `a88b9bb`、`894bce6`，从 `rpi3-mygres` 的 `746af21`、`fc94507` 拣过来）：数据结构、四条路径、哪里会阻塞、用了哪些锁以及为什么不会死锁，以及用 `epolltest` 和 HTTP 服务器 `epollweb` 做的测试。图由 `python3 tools/epoll_figures.py` 生成，加 `--book` 同时生成书里用的 PDF。

| 文件 | 内容 |
|---|---|
| `include/kernel/rbtree.h`、`kernel/lib/rbtree.c` | 侵入式红黑树，接口仿 Linux |
| `include/kernel/wait.h` | 等待队列 `wait_queue_head` / `wait_queue_entry`、`poll_table`、`poll_wait()`，仿 Linux |
| `kernel/fs/poll.c` | `add_wait_queue`、`remove_wait_queue`、`wake_up_poll`；`poll()` 系统调用 |
| `kernel/fs/epoll.c` | epoll 实例、epitem、`ep_poll_callback`、`epoll_ctl`、`epoll_wait` |
| `kernel/fs/file.c` | `fileclose` 在最后一个引用消失时调 `eventpoll_release` |
| `kernel/fs/sysfile.c` | `socket_poll`；`listen` / `connect` 之后调 `eventpoll_attach` |
| `kernel/net/net.c`、`kernel/fs/pipe.c`、`kernel/drivers/tty/pty.c`、`kernel/drivers/input/input.c` | 各自的等待队列和 `f_op->poll(f, events, pt)` |
| `kernel/core/trap.c` | 时钟中断里调 `epoll_timer_tick`、`poll_timer_tick` |
| `user/epolltest.c`、`user/polltest.c` | 内核行为测试 |
| `user/epollweb.c` | 单线程 HTTP/1.1 服务器 |

## 1. 先回答：用到 select 了吗

没有。xv6 没有 `select()`。它有一个 `poll()`（`sys_poll`，`kernel/fs/poll.c`）：对每个 fd 调一次 `f_op->poll(f, events, pt)`，顺便在文件的等待队列上挂一项，然后睡在这次调用自己身上，只被它问到的文件叫醒（以前是睡在 `&ticks` 上每 100 ms 轮询一遍）。但每次调用都要把全部 fd 挂上、再摘下，是 O(n)；epoll 只在 `epoll_ctl(ADD)` 时挂一次。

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

每个 `struct epitem` 同时挂在四个地方：

| 字段 | 挂在哪里 | 谁用 |
|---|---|---|
| `rbn` | 实例的红黑树 `ep->rbr`，键 `(file, fd)` | `epoll_ctl` 查找、插入、删除，O(log n) |
| `rdllink`、`on_ready` | 实例的就绪队列 `ep->rdllist` | `ep_poll_callback` 入队，`epoll_wait` 出队 |
| `wait`（`struct wait_queue_entry`） | 被监视文件自己的等待队列，比如 TCP 连接的 `tcp_pollwq[i]` | 文件状态变化时 `wake_up_poll` 调它的函数 `ep_poll_callback` |
| `hnext`、`hpprev` | 全局文件哈希 `ep_file_hash[64]`，按 `struct file *` 分桶 | `fileclose` 时找出这个 file 的所有 epitem |

键用 `(file, fd)` 而不只是 fd，和 Linux 一样：同一个 `struct file` 通过 `dup` 得到两个 fd 时，可以分别注册。

### 等待队列

网络的 `tcp_pollwq[i]` 和键盘的 `dev->pollwq` 都不在硬件驱动里，挂在 fd 所代表的对象上：

- `tcp_pollwq[i]` 在 TCP 协议层，每条连接一条。一块网卡承载所有连接，只有 `tcp_rx` 查出包属于哪条连接，才知道该叫醒谁。
- `dev->pollwq` 在输入核心的 `input_dev` 里，每个设备一条，所有打开这个设备的文件共用。

下图把两条队列逐层画在一起，并附一张逐项对比表。"队列所在对象"一行还画出了事件到达时怎样逐项遍历队列：

- **左边**：包到达 c2，只遍历 `tcp_pollwq[2]`。
  - ① pollwake 项：`pollwake` → `poll_trigger` 置 `triggered` → `wakeup(pwq)`，叫醒 `poll(c2)` 的进程 2。
  - ② epitem：`ep_poll_callback` 把它挂进 rdllist → `wakeup(ep)`，叫醒 epoll_wait 的进程 1。
- **右边**：按一次键，遍历同一条 `dev->pollwq`，回调链与左边相同；而且每个打开者各遍历一次。

两边的进程都是被 `wakeup` 改成 RUNNABLE，等调度器选中后才运行，醒来再调 `.poll` 确认。阻塞在 `read` 里的进程不在 pollwq 上，它睡在连接或 client 的通道上，由另一个 `wakeup` 叫醒。生成脚本是 `tools/pollwq_compare_figure.py`。

![tcp_pollwq 和 dev->pollwq 的对比](images/pollwq-tcp-vs-evdev.svg)

能被等待的对象各有一个 `struct wait_queue_head`（`include/kernel/wait.h`）。状态变化时，对象的主人调 `wake_up_poll(&wq)`，它不知道谁在等：

| 对象 | 等待队列 | 谁调 `wake_up_poll` |
|---|---|---|
| TCP 连接 | `net.c` 的 `tcp_pollwq[NTCP]`，下标和 `tcp_connections[]` 相同 | `tcp_wake_poll`：收到数据、连接建立、对端关闭、发送队列腾出空间、`accept` 取走一个 |
| 管道 | `pi->pollwq` | `pipewrite`、`piperead`、`pipeclose` |
| pty | `pt->pollwq`（两端共用） | `pty_wake_poll`：读写、关闭 |
| evdev | `dev->pollwq` | `input.c` 每帧报告结束、设备拔掉 |
| epoll 实例 | `ep->pollwq` | `ep_queue_locked`：有人对 epfd 本身 `poll()` 时用 |

`f_op->poll(f, events, pt)` 做两件事，都在对象自己的锁下：先 `poll_wait(f, &wq, pt)` 把调用者挂上，再回答现在就绪了什么。所以一个变化要么体现在回答里，要么发生在挂上之后、会叫醒它。`pt == 0` 时只回答，不挂。

```c
int
net_tcp_poll(int handle, int events, struct file *f, struct poll_table *pt)
{
  ...
  acquire(&c->lock);
  poll_wait(f, &tcp_pollwq[c - tcp_connections], pt);   // pt 为 0 时什么也不做
  if(c->state == TCP_LISTEN){
    if((events & 1) && c->aq_count)
      ready |= 1;
  ...
  release(&c->lock);
  return ready;
}
```

socket 文件刚创建时还没有 TCP 连接，`socket_poll` 返回 0，也没有队列可挂。`listen` / `connect` 之后调 `eventpoll_attach(f)`，把之前 ADD 的 epitem 补挂到连接的队列上，并入队一次，以免漏掉连接建立之前已经来了的事件。

### 不持有文件引用

epitem 里的 `file` 不加引用计数。这和 Linux 相同，但需要在文件真正消失时把 epitem 摘掉，见第 4.4 节。

## 4. 四条路径

![epoll 的四条路径](images/epoll-flows.svg)

下图按通信图的画法，把同样的函数层级展开成 0–11 号消息。

- **上半部分：** 每个执行 epoll.c 代码的上下文各画一个框：用户进程、网络 kworker、定时器中断、另一个 poll(epfd) 的进程。它们共享的数据也各画一框：epoll 实例，以及一个 TCP 连接和它的 `tcp_pollwq[i]`。框之间的编号箭头是消息，下面一块汇总这些路径用到的锁和锁的顺序。
- **下半部分：** 每条消息一张卡片，包括：
  - 调用链，按深度缩进，右侧标源码行号；
  - 用到的锁；
  - 涉及的结构体字段。
- **中间一块：驱动的 `.poll` 什么时候被调用。** 只有 `filepoll()` 会调 `f_op->poll`，一共 4 种情况，区别在于传进去的 `pt`：

  | 情况 | 调用者 | `pt` | `poll_wait` 的效果 |
  |---|---|---|---|
  | A | `poll()` 第一轮 | `__pollwait` | 挂上 `pollwake` 项 |
  | B | `poll()` 被叫醒后的各轮 | 0 | 只问状态，不挂 |
  | C | `ep_attach`，即 `epoll_ctl(ADD)`，以及 listen/connect 时补挂 | `ep_ptable_queue_proc` | 挂上 `epitem.wait`，只挂一次 |
  | D | `epoll_wait` 收集事件 | 0 | 只问状态，不挂 |

  另一个方向是驱动这一侧：`tcp_wake_poll` → `wake_up_poll`，它不调 `.poll`。Linux 按键驱动的调用时机和这里相同。

epoll 没有自己的线程，每个函数都跑在调用者的上下文里，这张图主要就是为了把这一点画清楚。生成脚本是 `tools/epoll_comm_figure.py`。

![epoll 通信图：上下文、0–11 号消息、每条路径上的锁](images/epoll-comm-steps.svg)

### 4.1 `epoll_ctl`

```text
mutex_lock(ep->mtx)
ep_find(file, fd)                         红黑树查找
ADD: kmalloc → rb_link_node + rb_insert_color
     ep_file_lock: 挂进文件哈希
     ep_attach: f_op->poll(file, events, &pq.pt)
                → poll_wait → ep_ptable_queue_proc → add_wait_queue(文件的队列, &it->wait)
     ep->lock: 入就绪队列（让下一次 wait 看一次当前状态）
MOD: 改 events / data，入就绪队列
DEL: ep_remove（remove_wait_queue、出文件哈希、出就绪队列、rb_erase、kfree）
mutex_unlock
```

ADD 调 `f_op->poll` 只是为了挂队列，不看返回值；之后无条件入队：如果当前已经就绪，下一次 `epoll_wait` 会报告；如果没有，它出队一次就丢掉，等下一次唤醒。`ep_attach` 不挂被监视的 epoll 实例（见第 9 节）。

### 4.2 事件到达

下图按时间顺序，从头到尾画出一次通知：

1. **等待**：`epoll_wait` 没有就绪项，进程 `sleep(ep, &ep->lock)`。
2. **通知**：包到达后，kworker 依次走过 `tcp_rx`、`tcp_wake_poll`、`wake_up_poll(&tcp_pollwq[i])`、`ep_poll_callback`、`ep_queue_locked`，最后 `wakeup(ep)`，遍历进程链表，把进程改成 RUNNABLE。
3. **醒来**：进程重新检查条件，再用 `filepoll(…, 0)` 问一次 `net_tcp_poll`，然后报出 EPOLLIN。

箭头颜色表示这一步在谁的上下文里执行。下方三块分别说明：为什么不会丢通知，通知里带了什么，以及和 Linux `ep->wq` 的对比。生成脚本是 `tools/epoll_net_notify_figure.py`。

![网络 epoll 怎样通知等待的进程](images/epoll-net-notify.svg)

下图把其中"epitem 的回调叫醒进程"拆成四步，每步左边是代码，右边是它动到的结构：

1. `epoll_wait` 用 `sleep(ep, &ep->lock)` 在自己的 `struct proc` 上记下 `chan = ep`。
2. `ep_poll_callback` 从等待项 `e` 经 `e->private` 找到 `it`，再经 `it->ep` 找到 `ep`，把 `it` 挂上 rdllist。
3. `wakeup(ep)` 扫描整条进程链表，按 `SLEEPING && chan == ep` 把进程改成 RUNNABLE。
4. 进程被调度，从 `sleep` 返回，重查条件，再用 `filepoll(…, 0)` 问 `net_tcp_poll`。

下方两块分别说明两种先后为什么都不会丢通知，以及和 Linux `ep->wq` 的对比。生成脚本是 `tools/epitem_wake_figure.py`。

![epitem 的回调怎样叫醒 epoll_wait 的进程](images/epitem-wake-steps.svg)

```c
// net.c，持着 c->lock
static void
tcp_wake_poll(struct tcp_conn *c)
{
  wake_up_poll(&tcp_pollwq[c - tcp_connections]);
}

// poll.c
void
wake_up_poll(struct wait_queue_head *wq)
{
  acquire(&wq->lock);
  for(n = wq->list.next; n != &wq->list; n = n->next)
    e->func(e);                        // epoll 的项是 ep_poll_callback
  release(&wq->lock);
}

// epoll.c
static void
ep_poll_callback(struct wait_queue_entry *e)
{
  struct epitem *it = e->private;
  struct epoll *ep = it->ep;

  acquire(&ep->lock);
  ep_queue_locked(ep, it);             // 不在队列上才挂到队尾，wakeup(ep)
  release(&ep->lock);
}
```

通知路径只搬指针：不调 `f_op->poll`，不分配内存，不睡眠，所以在中断、kworker 里，或者持着对象自己的锁（TCP 的 `c->lock`）时都可以调用。它不扫描红黑树，也不查任何表：队列上挂的就是要通知的 epitem。`on_ready` 保证同一个 epitem 在队列上只出现一次。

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
- **poll 只持 `ep->mtx`。** `f_op->poll` 会去拿对象自己的锁（`c->lock`、`pi->lock`）。而通知路径是“持对象锁 → 队列锁 → `ep->lock`”，如果 poll 时还持着 `ep->lock`，就是 AB-BA 死锁。`ep->mtx` 是睡眠锁，通知路径从来不拿它。`epoll_wait` 调 `f_op->poll` 时传 `pt = 0`，只问不挂。
- **`ep->mtx` 保证 epitem 和 file 还活着。** 关闭路径要拿同一个 mutex 才能删除 epitem，所以 wait 持有 mutex 期间，正在 poll 的 file 不会被拆掉。
- **睡前放 mutex。** 另一个线程可以在这期间 `epoll_ctl`，关闭路径也能进来摘 epitem。
- **ET。** 和 Linux 一样：每次唤醒入队一次，报告当前状态，不放回。新数据到达会再次唤醒，所以会再报一次；旧实现要求 poll 掩码变化才报。

**超时与 kill。** 所有等待都睡在 `ep` 上，事件入队时 `wakeup(ep)` 立即叫醒。带超时的等待把 `ep->timed_waiters` 加一；时钟中断每 100 ms（`ticks` 的粒度）调一次 `epoll_timer_tick()`，只叫醒有 `timed_waiters` 的实例，让它们检查期限。每次睡前检查 `killed`，被杀时返回 -1。

### 4.4 关闭

`fileclose` 把引用减到 0 之后、真正拆 file 之前，放掉 `ftable.lock`，调

```c
void
eventpoll_release(struct file *f)
{
  for(;;){
    acquire(&ep_file_lock);
    // 在 f 的桶里找 file == f 的 epitem，记下它的 ep
    release(&ep_file_lock);
    if(ep == 0)
      return;
    mutex_lock(&ep->mtx);          // 等正在 poll 这个 file 的 wait 用完
    it = ep_find_file(ep, f);      // 放锁期间可能已被 DEL，重新找
    if(it)
      ep_remove(ep, it);           // 先从文件的等待队列上摘下
    mutex_unlock(&ep->mtx);
  }
}
```

然后才调 `f_op->release` 关闭管道端或 socket，等待队列随对象一起消失之前，epoll 的项已经摘下。`remove_wait_queue` 要拿队列锁，所以它返回时 `ep_poll_callback` 不在运行，以后也不会再被调用。`epolls[]` 是静态数组，所以放掉 `ep_file_lock` 之后 `ep` 指针仍然有效；拿到 mutex 后重新查找，处理期间被别人删掉的情况。没有任何 epitem 时（`ep_total_items == 0`）直接返回，不影响普通文件的关闭。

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

**从不睡的部分。** 通知（`wake_up_poll` → `ep_poll_callback`）、时钟中断里的 `epoll_timer_tick`、`epoll_create`、红黑树和就绪队列操作、`kmalloc`（slab 只用自旋锁）都不睡。这是通知能在 kworker 里、持着 TCP 的 `c->lock` 时调用的前提。

**不丢唤醒。** `epoll_wait` 检查 `nready` 和调 `sleep` 都在 `ep->lock` 下；`sleep` 先拿 `p->lock` 再放 `ep->lock`。`ep_poll_callback` 要入队就得先拿 `ep->lock`，入队后才 `wakeup(ep)`，而 `wakeup` 要拿到等待者的 `p->lock`。所以“检查条件”和“变成 SLEEPING”对通知方是原子的。放掉 `ep->mtx` 到拿起 `ep->lock` 之间来的事件也不会丢：它已经入队，`nready > 0`，循环不会去睡。

`epoll_timer_tick` 不拿锁先看一眼 `timed_waiters`，看漏了只是晚一个时钟（100 ms）发现超时，不会漏掉事件，因为事件走的是 `wakeup(ep)`，不靠时钟。

### 5.2 用到哪些锁

epoll 自己有四把锁，每个等待队列还有一把：

| 锁 | 类型 | 保护 | 谁拿 |
|---|---|---|---|
| `ep->mtx` | mutex（睡眠锁，每实例一把） | 红黑树；epitem 的字段；epitem 和它指向的 file 的寿命 | `epoll_ctl`、`epoll_wait` 扫描、`eventpoll_release`、`epollclose` |
| `ep->lock` | 自旋锁（每实例一把） | `rdllist`、`on_ready`、`nready`、`timed_waiters`、`used`；也是 `sleep` 的条件锁 | `ep_poll_callback`、`epoll_wait`、ctl 入队、时钟、`epollalloc`、`epollclose` |
| `ep_file_lock` | 自旋锁（全局一把） | 文件哈希 `ep_file_hash`、`ep_total_items`、epitem 的 `hnext/hpprev` | ADD、`ep_remove`、`eventpoll_release` 查找 |
| `epoll_table_lock` | 自旋锁 | `epolls[]` 的槽位分配 | `epollalloc` |
| `wq->lock` | 自旋锁（每个等待队列一把） | 队列上的项 | `add_wait_queue`、`remove_wait_queue`、`wake_up_poll`（持着它调项的函数） |

还会碰到这些别处的锁：

| 锁 | 在哪里碰到 |
|---|---|
| `m->wait_lock` | `mutex_lock` / `mutex_unlock` 内部 |
| `p->lock` | `sleep` / `wakeup` |
| `files->lock` | `fdget`：多线程共享 fd 表时，先钉住目标 file（`filedup`），系统调用结束时再放 |
| `ftable.lock` | `fileclose` 减引用；调 `eventpoll_release` 之前放掉 |
| 对象锁 `c->lock`、`pi->lock`、`pt->lock`、`dev->lock` | `f_op->poll` 里拿（`poll_wait` 也在它下面）；TCP、管道、evdev 持着它们 `wake_up_poll` |
| slab 锁 | `kmalloc` / `kfree` epitem |

`fdget` 的钉住保证了一种竞争是安全的：线程 A 在 `epoll_ctl(ADD)`，线程 B 同时 `close` 同一个 fd。被钉住的 file 引用不会降到 0，`eventpoll_release` 要等 A 的系统调用结束、放掉钉住的引用时才运行，那时 epitem 已经在文件哈希里，会被找到并摘掉。

### 5.3 锁的顺序，为什么不会死锁

```text
ep->mtx ─→ 对象锁 ─→ wq->lock ─→ ep->lock ─→ ep->pollwq.lock ─→ p->lock
   │          ↑ ep_attach 里 poll_wait          ↑
   ├→ ep_file_lock                  ep->mtx ────┘ （ctl 入队、wait 摘队头）
   └→ wq->lock（remove_wait_queue）            epoll_table_lock → ep->lock
```

这是一张有向无环图。几条规则保证它没有环：

1. **睡眠锁在最外层。** 持任何自旋锁时都不拿 `ep->mtx`（持自旋锁时中断是关的，不能睡）。所以没有边指向 `ep->mtx`。
2. **`f_op->poll` 只持 `ep->mtx`。** 唤醒路径是“对象锁 → `wq->lock` → `ep->lock`”。如果 poll（要拿对象锁）时还持着 `ep->lock`，就会出现 `ep->lock → 对象锁` 的反向边，形成 AB-BA。`epoll_wait` 因此每次先在 `ep->lock` 下摘一个 epitem，放锁，再 poll；ADD 的 `ep_attach` 也只持 `ep->mtx`。
3. **唤醒不调 poll。** `ep_poll_callback` 只拿 `ep->lock`，所以不存在 `wq->lock → 对象锁` 或 `ep->lock → 对象锁`。
4. **挂、摘只拿队列锁。** `add_wait_queue` 在 `f_op->poll` 里、对象锁下调用；`remove_wait_queue` 只持 `ep->mtx`。两者都不在队列锁下再拿别的锁。
5. **`eventpoll_release` 先找后锁。** 顺序要求先 `ep->mtx` 后 `ep_file_lock`，所以它在 `ep_file_lock` 下只记下 `ep`，放掉，再拿 `ep->mtx`，拿到后重新查找。`epolls[]` 是静态数组，放锁期间 `ep` 指针不会失效。
6. **`fileclose` 不持 `ftable.lock` 进 epoll**，epoll 也从不在持 `ep->mtx` 时关闭文件。
7. **中断。** `acquire` 里 `push_off` 关中断。唯一在硬中断里进 epoll 的是 `epoll_timer_tick`（拿 `ep->lock`）；同一个核上持 `ep->lock` 的代码不会被时钟打断，所以不会自己等自己。
8. **嵌套 epoll。** `ep_attach` 不把一个 epoll 的项挂到另一个 epoll 的 `ep->pollwq` 上，所以 A 监视 B、B 又监视 A 也不会互相唤醒、形成 `A.ep->lock → B.ep->lock → A.ep->lock` 的环。外层 `epoll_wait` poll 内层时是“外层 `ep->mtx` → 内层 `ep->lock`”，`epoll_file_poll` 不拿内层 mutex。

### 5.4 与 Linux 对比

| | xv6 | Linux（`fs/eventpoll.c`） |
|---|---|---|
| 实例锁 | `ep->mtx` mutex + `ep->lock` 自旋锁 | 同样是 `ep->mtx` mutex + `ep->lock`（自旋类锁） |
| 事件到达 | 每个 epitem 在文件的等待队列上挂一个 `ep_poll_callback`，`wake_up_poll` 时持队列锁调用 | 相同；`ep_poll_callback` 还处理 `EPOLLEXCLUSIVE`，`epoll_wait` 扫描期间来的事件先放进 `ovflist` |
| 等待 | `sleep(ep)`，`sleep/wakeup` 以地址为通道 | 等待者挂在 `ep->wq` 等待队列上 |
| 嵌套 | 不挂队列，内层有事件不唤醒外层 | 加入嵌套 epoll 时检查环和嵌套深度，内层事件经 `ep->poll_wait` 唤醒外层 |

结构上一样：ADD 时用 `poll_table` 把回调挂到文件的等待队列，唤醒只入队、不 poll，poll 在可睡的 mutex 下做。函数名 `poll_wait`、`ep_ptable_queue_proc`、`ep_poll_callback`、`wake_up_poll` 都和 Linux 相同。改成等待队列之前，xv6 没有等待队列，用的是驱动显式调 `epollnotify_*`、在全局事件源哈希里找 epitem。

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

1. N 个连接握手完成，排进监听 socket 的 accept 队列；TCP 调 `tcp_wake_poll(监听)`，监听连接等待队列上 lfd 的项回调 `ep_poll_callback`，lfd 的 epitem 进就绪队列，叫醒睡在 `epoll_wait(-1)` 的进程。
2. `accept_all()` 循环 `socket_accept` 直到返回 -1，每个新连接 `epoll_ctl(ADD)`：**红黑树插入**一次，同时把 wait 项挂到新连接的等待队列上。
3. 客户发请求，TCP 对每个连接 `wake_up_poll`，就绪队列攒了 k 项；一次 `epoll_wait` 全部带回（实测最多 39 个），这一步**不碰红黑树**。
4. `service()` 读到 -1、解析、写到 -1；发送队列（8 KiB）满了就 `watch(c, EPOLLOUT)`，即 `epoll_ctl(MOD)`：**红黑树查找**；对端 ACK 后收到 `EPOLLOUT`，写完再 MOD 回 `EPOLLIN`。
5. 客户关闭，`read` 返回 0，`drop()` 做 `epoll_ctl(DEL)`（**rb_erase**）再 `close`。

时序图右边一列是每个阶段在内核里实际走的函数，和左边的箭头对齐，用同一条底色带连起来。

- **收包一侧：** 按实板的 SDIO Wi-Fi（brcmfmac）画。
  - 中断里只做一件事：`devintr → arasan_sdio_irq` 关掉 CARD_INT，`brcmfmac_sdio_irq → napi_schedule` 把收包排进 `brcmf0_wq`。
  - 收包在 `brcmf0_wq` 里：`napi_workfn → brcmf_napi_poll → brcmf_rx_dispatch_locked`（持 `brcmf_bus.lock` 从 SDIO 读 SDPCM 帧），放锁后 `net_rx_dev → tcp_rx → tcp_wake_poll → wake_up_poll → ep_poll_callback → ep_queue_locked → wakeup(ep)`。
  - QEMU 测试用的是 usb-net，收包从 `dwc2_irq` 经 `dwc2_cdc_rx_work → usbnet_rx` 进来，`net_rx_dev` 之后完全相同。
- **进程一侧：** 从 `usertrap → syscall` 进来。
  - `epoll_wait` 只在 `sleep(ep, &ep->lock)` 处阻塞。
  - `epoll_ctl` 的 ADD/MOD/DEL 经过 `ep_find`、`ep_rb_insert`、`rb_erase`。
  - `read`/`write`/`accept` 走到 `net_tcp_*` 时都是非阻塞返回。

调用链里标出了查树、阻塞的位置，以及队列锁、`ep->lock` 在哪一步拿。

红黑树只在 `epoll_ctl` 的 ADD / MOD / DEL（以及 close 时自动摘除）里用到，用来按 `(file, fd)` 查重、查找和删除；事件到达走文件的等待队列，`epoll_wait` 只看就绪队列。Linux 也一样：`ep_find()` 只在 `epoll_ctl` 里查树，事件由 `ep_poll_callback` 挂进 `rdllist`。整个服务器只阻塞在 `epoll_wait(-1)`，`accept`、`read`、`write` 都是非阻塞的。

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
| 改成等待队列后重测：40 个长连接、3 轮，测试端逐个连接串行发请求 | 120/120 OK；5 个并发 `/big` 内容正确；全部关闭后一次 `epoll_wait` 返回 40 个事件；`/quit` 正常退出。120 个请求用时约 18 s（每个约 150 ms），改动前的内核用同一脚本也是 18 s |
| 5 个连接同时下载 `/big` | 每个 65536 字节，内容正确，0.2 s |
| 客户端全部关闭 | 一次 `epoll_wait` 返回 39 个事件（max batch 39） |
| `/quit` | 返回 "bye"，服务器打印 peak 40 connections、169 requests、259 waits 后退出 |

下图用 `mutex-two-procs.svg` 的画法，一步一步画三个客户（C1、C2、C3）连进来、发请求、断开时，`epollweb`（W，CPU0）和 Wi-Fi 收包线程 `brcmf0_wq`（K，CPU1）怎样共用一个 epoll 实例：

![epollweb 和三个客户连接的通信流程](images/epoll-webserver-flow.svg)

- **左边一列：** 摘出 `epollweb.c`、`epollctl`、`ep_attach`、`ep_remove`、`epollwait`、`socket_poll`、`net_tcp_poll`、`tcp_rx`、`tcp_wake_poll`、`wake_up_poll`、`ep_poll_callback` 的相关行，每行标出 W 或 K 在第几步执行它。
- **中间每一行：** 是这一步之后的 `proc W`、`struct epoll`（`ep->mtx`、`nready`、`rdllist`）、红黑树和 TCP 连接。TCP 框每行分三格，下标都是 i：`tcp_connections[i]` 是连接本身（`struct tcp_conn`，状态和收包缓冲）；`tcp_pollwq[i]` 是这条连接的等待队列（`wait_queue_head`，一把锁加一条链表）；第三格是挂在这条链表上的 epitem，它的 `wait.func` 是 `ep_poll_callback`。蓝色加粗的格子表示这一步 K 调了 `tcp_wake_poll` → `wake_up_poll(&tcp_pollwq[i])`，链表上这一项的回调被调用，把 epitem 放进 `rdllist`（第 ③ 步 lfd，第 ⑦ 步 lfd 和 c1，第 ⑨ 步 c3）。还没 accept 的连接，等待队列是空的。C1、C2、C3 的 fd 是 5、6、7（0–2 是控制台，3 是 `lfd`，4 是 `epfd`）。
- **下方“三个挂钩”一栏：** 画第 ⑧ 步之后 c1 的 epitem 本身，包括它的 `rbn`、`wait`（`func`、`private`、`link`）、`rdllink`、`hnext` 等字段，以及每个字段挂在哪里：
  - `rbn` 挂在红黑树上。节点的键是 `(file 指针, fd)`。
  - `wait.link` 就是 `tcp_pollwq[1]` 链表上的那一项。`tcp_pollwq[NTCP]` 是 `net.c:116` 的静态数组，和 `tcp_connections[]` 下标相同。它没有放进 `tcp_conn`，因为连接槽重用时会被清零。
  - `rdllink` 挂在就绪链表上。

  颜色表示内存归属，每个框顶上的标签写着这块内存属于谁：
  - **橙色**：epitem 本身，由 `epollctl` 用 `kmalloc` 从内核堆上分配（epoll.c:449），归 epoll。
  - **绿色**：`struct epoll`（静态数组 `epolls[]`），里面放红黑树的根指针和就绪链表的头。
  - **紫色**：`net.c` 的静态数组 `tcp_pollwq[]`、`tcp_connections[]`，永不释放。

  三条链的头分在三处，节点却都在同一块 epitem 里：树上的每个圆、net 队列上的每个 wait 项、就绪链表上的每一格，都是 epitem 内部的字段。所以 net 的 `list` 指针是指进 epoll 堆内存里的。

  epitem 框右边一列写着保护每个字段的锁。`wait.link` 归 net 队列的锁，`rdllink` 归 `ep->lock`，`hnext` 归 `ep_file_lock`，其余归 `ep->mtx`。

  epitem 框下方的虚线框写这块内存的一生：`ep_remove` 先 `remove_wait_queue`（:269），再出 hash、出就绪链表、`rb_erase`，最后 `kfree`（:282）。这个顺序不能反：如果 net 的 `list` 还指着它时就释放，下一次 `wake_up_poll` 会调到已释放内存里的 `func`。

  栏下方的文字写事件到来时的路径：`wake_up_poll` 遍历队列 → `e->func` → `e->private` → `rdllink`，全程不碰 `rbn`。

  右边写红黑树什么时候查、比较什么：
  - `ep_cmp` 先比 file 地址，再比 fd；
  - 两个例子：⑧ ADD c3 比 2 次，⑨ DEL c1 比 1 次；
  - 哪些路径走树（ctl、close、attach），哪些不走（TCP 事件、`epoll_wait`）。
- **“wake_up_poll 在哪一层”一栏：** 分三层画：
  - **上层**是拥有队列的五种对象：TCP 连接、管道、pty、evdev，以及 epoll 实例本身。它们各自的队列头分别是 `tcp_pollwq[i]`、`pi->pollwq`、`pt->pollwq`、`dev->pollwq`、`ep->pollwq`。图里标出了谁在源码哪一行调 `wake_up_poll`。
  - **中层**是通用的等待队列层（`include/kernel/wait.h`、`kernel/fs/poll.c`），有四个函数：`poll_wait`、`add_wait_queue`、`remove_wait_queue`、`wake_up_poll`。`wake_up_poll` 只做一件事：持着 `wq->lock`，把队列上每一项的 `e->func(e)` 调一遍。它不认识 TCP，也不认识 epoll。
  - **下层**是在队列上等的两种调用者：epoll 和 `poll()`。图里写了它们怎么经 `f_op->poll` 挂项（`ep_ptable_queue_proc`、`__pollwait`），各自的回调是什么（`ep_poll_callback`、`pollwake`），什么时候摘下，以及挂多久（epoll 从 ADD 到 DEL；`poll()` 只挂一次调用）。

  所以 `wake_up_poll` 不属于 epoll。epoll 用这一层，并提供回调。

  右边对比 `894bce6` 前后：
  - **之前**：驱动要分别调 `epollnotify_*`，epoll 再去查 `ep_src_hash`；`poll()` 每个时钟节拍被叫醒一次（原 trap.c:186 的 `wakeup(&poll_wait)`），把所有 fd 重新问一遍。
  - **现在**：驱动只认自己的队列。

  Linux 也是同样的分层：`__wake_up` 在 `kernel/sched/wait.c`。

图里的 9 步依次是：
1. W 用 `epoll_ctl(ADD)` 注册监听 socket：插进红黑树，`ep_attach` 经 `socket_poll → net_tcp_poll → poll_wait` 把 wait 项挂到监听连接的 `tcp_pollwq[0]`；
2. W 第一次 `epoll_wait` 查一遍没事，放掉 `ep->mtx`，睡在 `ep->lock` 上；
3. K 收到 C1 握手的最后一个 ACK，`tcp_wake_poll(listener)` → `wake_up_poll(&tcp_pollwq[0])`，队列上 lfd 的项调 `ep_poll_callback`，把 epitem 放进就绪链表，`wakeup(ep)`；
4. W 醒来，对 lfd 调 `.poll`（`pt = 0`，只问）再确认一次，返回 1 个事件；
5. W `accept` C1，`epoll_ctl(ADD)` 把它插进红黑树，wait 项挂到 c1 的 `tcp_pollwq[1]`；
6. W 再次 `epoll_wait`，链表里的两项都白查，W 又睡下；
7. K 一批处理三帧：C1 的请求、C2 和 C3 的握手。C2、C3 两次唤醒 lfd 的队列，但 `on_ready` 去重，lfd 只进链表一次；
8. W 一次拿到 c1、lfd 两个事件：答复 C1，`accept_all` 从 lfd 的一个事件里 accept 出 C2、C3 两个连接，树里变成 4 个节点（插入 c2 时旋转一次，插入 c3 时只变色）；
9. C1 的 FIN 和 C3 的请求在同一批到达：W 一次 `epoll_wait` 拿到两个事件。c1 读到 0，`epoll_ctl(DEL)` 先把 wait 项从 c1 的等待队列上摘下，再从文件哈希、链表和树里删掉；c3 读到请求后写回答复。

图下方说明了几件事：
- 红黑树由内核 mutex `ep->mtx` 保护，和用户态 ksync 无关；
- 几把锁各管什么；
- 文件的 `.poll(f, events, pt)` 有两种用法：ADD 时 `pt` 非 0，把 epitem 挂到文件的等待队列；`epoll_wait` 时 `pt = 0`，只问现状；
- 唤醒是推送的：拥有队列的一方只调 `wake_up_poll`，`ep_poll_callback` 把 epitem 放进就绪链表，不扫描红黑树，也没有事件源哈希；
- 和 Linux 的 `fs/eventpoll.c` 同构，函数名相同。

生成脚本是 `tools/epoll_flow_figure.py`。

### 8.3 回归

用改动前的 `rpi3-lock`（`cb9f75b`）做对照，`forktest`、`clonetest`、`posixtest`、`cowtest`、`ptytest`、`mmaptest`、`pcachetest` 以及一条 shell 管道，在新旧两个内核上的输出完全相同。

改成等待队列后（`894bce6`），`polltest`（管道、ping-pong、超时、kill、20 个管道、epoll 套 poll）和 `epolltest` 全部通过，`epollweb` 的结果见 8.2。

`usertests` 在旧内核上同样会卡住（完整跑停在 `execout`，单独跑 `usertests pipe1` 也停在开头），所以没有用它做对照。

## 9. 没有做的

- **嵌套 epoll**：一个 epoll 监视另一个 epoll 时，`ep_attach` 不把项挂到内层的 `ep->pollwq` 上，内层有事件不会叫醒外层。`epoll_file_poll` 能返回正确的掩码；`poll()` 监视 epfd 则会被叫醒。
- **超时精度**：纯超时仍按 100 ms 向上取整（`ticks` 的粒度）；事件到来能立即唤醒。
- **`NEPOLL` 仍是 16**：实例放在静态数组里，`eventpoll_release` 依赖这一点（放锁之后 `ep` 指针仍然有效）。改成动态分配需要给实例加引用计数。
- `EPOLLONESHOT`、`EPOLLEXCLUSIVE` 没有实现。
- 等待队列版本在 `rpi3-mygres` 上测过 `tcpd`、`epollserver`、`sshd`；在本分支只测了 `polltest`、`epolltest`、`epollweb`。evdev、摄像头（`campoll` 还没有等待队列，`poll()` 对它每个时钟看一次）和实板都没有测。
