# Linux 按键驱动的等待队列

用一个最小的 GPIO 按键驱动 `wqkey`，说明 Linux 的等待队列：按一次键，谁被叫醒，事件又怎样到达进程。这个驱动是为讲解写的示例，没有在真实内核上编译验证过。API 按 Linux 6.x 写：`from_timer` 在较新的内核里改名为 `timer_container_of`；旧内核用 `del_timer_sync` 代替 `timer_delete_sync`；6.11 以前 `.remove` 返回 `int`。

xv6 里对应的机制见 [epoll.md](epoll.md)。

![Linux 按键驱动的等待队列](images/linux-key-waitqueue.svg)

图由 `tools/linux_key_wq_figure.py` 生成。

## 两个问题

**等待队列是把所有等按键的进程都放进去吗？**

不是。队列上的每一项是“此刻正在等的一个等待者”，没在等就不在队列上。等待者有三种，每种各挂一项：

| 项 | 谁挂的 | 什么时候挂 | 什么时候摘 | `func` |
|---|---|---|---|---|
| A | 阻塞在 `read` 里的进程 | `read` 发现缓冲空，`wait_event_interruptible` | 被叫醒时 `autoremove_wake_function` 自己摘；或返回前 `finish_wait` | `autoremove_wake_function` → `try_to_wake_up` |
| B | 一次 `poll()` 调用 | `poll` → `wqkey_poll` → `poll_wait` → `__pollwait` | `poll()` 返回前 `poll_freewait` | `pollwake` |
| C | 一个 epoll 实例 | `epoll_ctl(ADD)` → `ep_ptable_queue_proc` | `epoll_ctl(DEL)` 或 `close` | `ep_poll_callback` |

一个进程打开了按键却在做别的事，它在队列上就没有项。

**按键怎么知道把数据发给对应的进程？**

它不知道，也不发。`wake_up_interruptible_poll(&k->wq, EPOLLIN)` 只带一个“可读”掩码，不带数据。具体过程：

- 事件放在设备缓冲 `k->buf` 里，被叫醒的进程自己调 `read()` 去取。
- 这个示例只有一个共享缓冲，所以谁先拿到 `k->lock`，谁就拿到这个事件。图里 P1 取走了，P2、P3 白醒一次，重新查询发现没有数据，又睡下。这就是“惊群”。
- 因此 `read` 必须在锁下再查一次缓冲；非阻塞的 `read` 拿不到数据时返回 `-EAGAIN`。

真正的输入子系统 evdev 让每个打开者都拿到全部按键，做法是每个 `open()` 一份缓冲：

- `open(/dev/input/eventN)` 建一个 `evdev_client`，`file->private_data` 指向它。
- `input_event` → `evdev_events` 遍历 `client_list`，由 `evdev_pass_values` 把事件拷进每个 client 自己的缓冲。
- 一帧 `SYN_REPORT` 凑齐后，才叫醒这个 client 的等待者。
- `read()` 经 `private_data` 找到自己的 client，只读自己那份。

xv6 的 `kernel/drivers/input/input.c` 也是每个 client 一份缓冲，唤醒的是 `dev->pollwq`。

如果一个事件只该交给一个人处理，用独占等待：
- `wait_event_interruptible_exclusive` 挂的项带 `WQ_FLAG_EXCLUSIVE`，排在队尾；
- `wake_up` 叫醒所有非独占项，独占项只叫醒一个就停；
- epoll 里对应的是 `EPOLLEXCLUSIVE`。

## 驱动：`wqkey.c`

设备树：

```dts
key0 {
    compatible = "demo,wq-key";
    key-gpios = <&gpio1 18 GPIO_ACTIVE_LOW>;
};
```

```c
// SPDX-License-Identifier: GPL-2.0
#include <linux/module.h>
#include <linux/platform_device.h>
#include <linux/gpio/consumer.h>
#include <linux/interrupt.h>
#include <linux/miscdevice.h>
#include <linux/fs.h>
#include <linux/poll.h>
#include <linux/wait.h>
#include <linux/timer.h>
#include <linux/uaccess.h>

#define KEY_BUF 16                     /* 环形缓冲，2 的幂 */

struct key_event {
	u32 pressed;                   /* 1 按下，0 松开 */
	u64 time_ns;
};

struct wqkey {
	struct miscdevice misc;        /* /dev/wqkey */
	struct gpio_desc *gpio;
	int irq;
	struct timer_list debounce;    /* 消抖定时器 */

	spinlock_t lock;               /* 保护 buf/head/tail */
	struct key_event buf[KEY_BUF];
	unsigned int head, tail;       /* head 写，tail 读 */

	wait_queue_head_t wq;          /* 本设备的等待队列 */
};

static bool wqkey_has_event(struct wqkey *k)
{
	return READ_ONCE(k->head) != READ_ONCE(k->tail);
}

/* ① 硬中断：只重新启动消抖定时器，不碰缓冲 */
static irqreturn_t wqkey_isr(int irq, void *dev_id)
{
	struct wqkey *k = dev_id;

	mod_timer(&k->debounce, jiffies + msecs_to_jiffies(20));
	return IRQ_HANDLED;
}

/* ② 定时器（软中断上下文）：电平稳定了，记一个事件，叫醒等待队列 */
static void wqkey_debounce_fn(struct timer_list *t)
{
	struct wqkey *k = from_timer(k, t, debounce);
	unsigned long flags;

	spin_lock_irqsave(&k->lock, flags);
	if (k->head - k->tail == KEY_BUF)          /* 满了丢最旧的 */
		k->tail++;
	k->buf[k->head % KEY_BUF] = (struct key_event){
		.pressed = gpiod_get_value(k->gpio),
		.time_ns = ktime_get_ns(),
	};
	k->head++;
	spin_unlock_irqrestore(&k->lock, flags);

	/* 状态变了：叫醒队列上的每一项，并告诉它们是“可读” */
	wake_up_interruptible_poll(&k->wq, EPOLLIN | EPOLLRDNORM);
}

static struct wqkey *to_wqkey(struct file *f)
{
	/* misc_open() 把 file->private_data 设成 &misc */
	return container_of(f->private_data, struct wqkey, misc);
}

/* ③ 阻塞 read：没有事件就睡在同一个等待队列上 */
static ssize_t wqkey_read(struct file *f, char __user *ubuf,
			  size_t len, loff_t *ppos)
{
	struct wqkey *k = to_wqkey(f);
	struct key_event ev;
	unsigned long flags;
	int ret;

	if (len < sizeof(ev))
		return -EINVAL;

	for (;;) {
		if (!wqkey_has_event(k)) {
			if (f->f_flags & O_NONBLOCK)
				return -EAGAIN;
			ret = wait_event_interruptible(k->wq, wqkey_has_event(k));
			if (ret)
				return ret;            /* 被信号打断：-ERESTARTSYS */
		}
		spin_lock_irqsave(&k->lock, flags);
		if (k->head != k->tail) {      /* 可能被别的读者抢先取走 */
			ev = k->buf[k->tail % KEY_BUF];
			k->tail++;
			spin_unlock_irqrestore(&k->lock, flags);
			break;
		}
		spin_unlock_irqrestore(&k->lock, flags);
	}

	if (copy_to_user(ubuf, &ev, sizeof(ev)))
		return -EFAULT;
	return sizeof(ev);
}

/* ④ poll：挂到等待队列 + 回答现在是否可读 */
static __poll_t wqkey_poll(struct file *f, poll_table *pt)
{
	struct wqkey *k = to_wqkey(f);

	poll_wait(f, &k->wq, pt);              /* poll/epoll 在这里挂项 */
	return wqkey_has_event(k) ? (EPOLLIN | EPOLLRDNORM) : 0;
}

static const struct file_operations wqkey_fops = {
	.owner  = THIS_MODULE,
	.read   = wqkey_read,
	.poll   = wqkey_poll,
	.llseek = noop_llseek,
};

static int wqkey_probe(struct platform_device *pdev)
{
	struct device *dev = &pdev->dev;
	struct wqkey *k;
	int ret;

	k = devm_kzalloc(dev, sizeof(*k), GFP_KERNEL);
	if (!k)
		return -ENOMEM;

	spin_lock_init(&k->lock);
	init_waitqueue_head(&k->wq);           /* 初始化等待队列 */
	timer_setup(&k->debounce, wqkey_debounce_fn, 0);

	k->gpio = devm_gpiod_get(dev, "key", GPIOD_IN);
	if (IS_ERR(k->gpio))
		return PTR_ERR(k->gpio);
	k->irq = gpiod_to_irq(k->gpio);
	if (k->irq < 0)
		return k->irq;
	ret = devm_request_irq(dev, k->irq, wqkey_isr,
			       IRQF_TRIGGER_RISING | IRQF_TRIGGER_FALLING,
			       "wqkey", k);
	if (ret)
		return ret;

	k->misc.minor = MISC_DYNAMIC_MINOR;
	k->misc.name  = "wqkey";
	k->misc.fops  = &wqkey_fops;
	k->misc.parent = dev;
	platform_set_drvdata(pdev, k);
	return misc_register(&k->misc);
}

static void wqkey_remove(struct platform_device *pdev)
{
	struct wqkey *k = platform_get_drvdata(pdev);

	misc_deregister(&k->misc);
	disable_irq(k->irq);                   /* 先停中断，不再启动定时器 */
	timer_delete_sync(&k->debounce);
}

static const struct of_device_id wqkey_of_match[] = {
	{ .compatible = "demo,wq-key" },
	{ }
};
MODULE_DEVICE_TABLE(of, wqkey_of_match);

static struct platform_driver wqkey_driver = {
	.probe  = wqkey_probe,
	.remove = wqkey_remove,
	.driver = {
		.name = "wqkey",
		.of_match_table = wqkey_of_match,
	},
};
module_platform_driver(wqkey_driver);
MODULE_LICENSE("GPL");
```

## 用户态：用 epoll 等按键

```c
int fd = open("/dev/wqkey", O_RDONLY | O_NONBLOCK);
int ep = epoll_create1(0);
struct epoll_event ev = { .events = EPOLLIN, .data.fd = fd };
epoll_ctl(ep, EPOLL_CTL_ADD, fd, &ev);        // → wqkey_poll → poll_wait 挂项 C

for (;;) {
	struct epoll_event out;
	epoll_wait(ep, &out, 1, -1);           // 睡在 epoll 实例上
	struct key_event k;
	while (read(fd, &k, sizeof k) == sizeof k)
		printf("%s at %llu\n", k.pressed ? "down" : "up", k.time_ns);
}
```

## `wait_event` 展开与三种回调

`read` 里的 `wait_event_interruptible(k->wq, wqkey_has_event(k))` 是一个宏。`wqkey_has_event(k)` 不是回调：宏把它原样抄进一个循环，由睡着的进程 P1 自己求值。项 A 真正的回调是 `autoremove_wake_function`，它由宏展开后的 `init_wait_entry` 填进 `__wq_entry.func`，同时 `private = current`。

`autoremove_wake_function` 做两件事：

1. **叫醒 P1**：调 `default_wake_function`，再到 `try_to_wake_up`，把 P1 从 `TASK_INTERRUPTIBLE` 改回 `TASK_RUNNING`，放回运行队列。
2. **把项 A 从队列上摘下**：只在第 1 步真的叫醒了 P1 时才摘。

摘下有三个用处：

- 同一队列再次 `wake_up` 时不会再调到 A。
- A 在 P1 的栈上。`finish_wait` 一旦看到 A 已被摘下，就不再拿锁，也不再碰这块栈。
- 醒来后如果条件仍不满足，下一轮 `prepare_to_wait_event` 会把 A 重新挂上。

A 的回调不看事件掩码 key。B 的 `pollwake` 和 C 的 `ep_poll_callback` 会先比较掩码，再决定是否继续。

宏里的顺序是：先挂队列并改状态，再查条件，最后 `schedule()`。所以按键即使恰好落在“查条件”和 `schedule()` 之间，P1 也已经被改回 RUNNING，`schedule()` 会很快返回，不会丢掉这次唤醒。

下图画了四部分：

- 宏展开，以及 `k->wq` 上的三个项；
- `__wake_up_common` 的遍历循环；
- 三个回调的代码；
- `autoremove_wake_function` 的作用，以及上面所说情况的时间线。

生成脚本是 `tools/linux_wait_event_figure.py`。

![wait_event 展开与三种回调](images/linux-wait-event-callbacks.svg)

## 按一次键的完整路径

```
GPIO 中断（硬中断）  wqkey_isr → mod_timer(+20ms)
        ↓ 20 ms 后
定时器软中断        wqkey_debounce_fn：事件写进 k->buf
                    wake_up_interruptible_poll(&k->wq, EPOLLIN)
                      → __wake_up_common：持 k->wq.lock 遍历，每项调 curr->func(curr, mode, wake_flags, key)
                         ├ A 阻塞读者：autoremove_wake_function → 叫醒 P1，摘下 A
                         ├ B poll()：pollwake → key 与 entry->key 相交 → triggered = 1，叫醒 P2
                         └ C epoll：ep_poll_callback → key 与 events 相交 → epitem 进 rdllist，叫醒 P3
进程上下文          P1 取走事件；P2、P3 重新查询发现缓冲已空，继续睡
```

## 和 xv6 比

| | Linux | xv6 |
|---|---|---|
| 队列头 | `wait_queue_head_t`，放在设备结构体里 | `struct wait_queue_head`：`dev->pollwq`、`tcp_pollwq[i]`、`pi->pollwq` |
| 唤醒 | `wake_up_interruptible_poll(&wq, 掩码)`，带事件掩码，回调先比较掩码再决定是否入队 | `wake_up_poll(&wq)`，不带掩码，一律入队，`epoll_wait` 时再查询过滤 |
| 阻塞 `read` | 也挂在同一个队列上（`wait_event` 挂项 A），驱动只调一次 `wake_up` | 用另一套 `sleep(chan)` / `wakeup(chan)`，所以驱动里 `wakeup` 和 `wake_up_poll` 两行挨着写 |
| 独占唤醒 | `WQ_FLAG_EXCLUSIVE`、`EPOLLEXCLUSIVE` | 没有 |

## xv6 的键盘 evdev：epoll 怎样挂到 `dev->pollwq`

xv6 的 USB 键盘也有 evdev 接口（`kernel/drivers/input/input.c`）。用 epoll 监视 `/dev/input/event0` 时，epoll 一侧走的代码和监视 TCP socket 时完全一样：

```text
epoll_ctl(ADD) → ep_attach → filepoll → f_op->poll → poll_wait → ep_ptable_queue_proc → add_wait_queue
```

驱动一侧换了三样东西：

- **`.poll`**：换成 `evdev_poll`。它持 `dev->lock` 调 `poll_wait(f, &dev->pollwq, pt)`。
- **交出的队列**：换成 `dev->pollwq`。它在 `struct input_dev` 里，一个设备一条，所有打开者共用；Linux 是每个 client 各一条 `client->wait`。
- **叫醒的地方**：换成 `evdev_pass_event`。它在 `usbkbd_wq` kworker 里运行，收到 `SYN_REPORT` 时先 `wakeup(client)` 叫醒阻塞在 `read` 的进程，再 `wake_up_poll(&dev->pollwq)` 叫醒 poll/epoll。每个打开者都会叫一次同一条队列。

`poll_wait` 不是把队列交给某个进程，而是交给 `pt` 的主人，有三种情况：

| 调用方 | 传入的 `pt` | 结果 |
|---|---|---|
| epoll | `ep_ptable_queue_proc` | 挂上 `epitem.wait` |
| `poll()` | `__pollwait` | 挂上 `pollwake` 项 |
| 其他 | 0 | 不挂，只回答状态 |

下图画了完整流程：

- 上半部分：0–11 号消息；
- 中间两块："poll_wait 交给谁"，以及与网络 epoll 的逐项对比；
- 下半部分：每条消息一张卡片，包含调用链和锁。

生成脚本是 `tools/evdev_epoll_figure.py`。xv6 里目前还没有哪个用户程序会用 epoll 监视 evdev（`evtest` 用的是阻塞 `read`），所以这张图是按源码画的，没有实际跑过。

![xv6 键盘 evdev 的 epoll 挂队列流程](images/evdev-epoll-steps.svg)
