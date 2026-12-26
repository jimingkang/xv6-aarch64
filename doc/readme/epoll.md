# epoll：红黑树、就绪队列与事件源哈希

本文说明 `rpi3-lock` 分支上的 epoll 实现（`ed277f7`、`44c640f`、`fe12cff`、`2205aef`）：数据结构、四条路径、锁的顺序，以及用 `epolltest` 和 HTTP 服务器 `epollweb` 做的测试。图由 `python3 tools/epoll_figures.py` 生成，加 `--book` 同时生成书里用的 PDF。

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

`epollweb` 只有一个进程，所有 socket 都设成 `O_NONBLOCK`。它唯一会阻塞的地方是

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

## 5. 锁的顺序

```text
ep->mtx  →  ep_src_lock  →  ep->lock  →  p->lock
（mutex）    （spinlock）     （spinlock）   （sleep/wakeup）

源自己的锁（c->lock、pi->lock、pt->lock） →  ep_src_lock  →  ep->lock
```

| 锁 | 保护 | 谁拿 |
|---|---|---|
| `ep->mtx` | 红黑树、epitem 的字段和寿命 | `epoll_ctl`、`epoll_wait`、`eventpoll_release`、`epollclose` |
| `ep_src_lock` | 全局事件源哈希、`ep_total_items` | 通知、ADD、删除、rekey |
| `ep->lock` | 就绪队列、`nready`、`timed_waiters` | 通知、wait 出入队、睡眠 |

`f_op->poll` 只在持 `ep->mtx` 时调用；它去拿源锁时不持任何 epoll 自旋锁，所以不会和通知路径形成环。`fileclose` 调 `eventpoll_release` 时不持 `ftable.lock`，也从不在持某个 `ep->mtx` 时调 `fileclose`。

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

### 8.3 回归

用改动前的 `rpi3-lock`（`cb9f75b`）做对照，`forktest`、`clonetest`、`posixtest`、`cowtest`、`ptytest`、`mmaptest`、`pcachetest` 以及一条 shell 管道，在新旧两个内核上的输出完全相同。

`usertests` 在旧内核上同样会卡住（完整跑停在 `execout`，单独跑 `usertests pipe1` 也停在开头），所以没有用它做对照。

## 9. 没有做的

- **嵌套 epoll**：一个 epoll 监视另一个 epoll 时，内层有事件不会叫醒外层。`epoll_file_poll` 能返回正确的掩码，但没有通知。
- **超时精度**：纯超时仍按 100 ms 向上取整（`ticks` 的粒度）；事件到来能立即唤醒。
- **`NEPOLL` 仍是 16**：实例放在静态数组里，`eventpoll_release` 依赖这一点（放锁之后 `ep` 指针仍然有效）。改成动态分配需要给实例加引用计数。
- `EPOLLONESHOT`、`EPOLLEXCLUSIVE` 没有实现。
- `epollserver`、`sshd`、`tcpd`、`camserver` 这些已有的 epoll 用户没有单独重测。
