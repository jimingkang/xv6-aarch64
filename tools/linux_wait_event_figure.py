#!/usr/bin/env python3
"""Draw doc/readme/images/linux-wait-event-callbacks.svg: what
wait_event_interruptible(k->wq, wqkey_has_event(k)) expands to in the wqkey
key driver of doc/readme/linux-key-waitqueue.md, the three entries on k->wq
and their wake functions, and what autoremove_wake_function is for.

The condition is not a callback: the macro copies it into a loop that the
sleeping process runs itself.  The callback of the read() entry is
autoremove_wake_function, set by init_wait_entry(): it wakes the task and,
if that worked, takes the entry off the queue.  Kernel code follows Linux
6.x (include/linux/wait.h, kernel/sched/wait.c, fs/select.c,
fs/eventpoll.c), simplified.

Run: python3 tools/linux_wait_event_figure.py
"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from epoll_comm_figure import (  # noqa: E402
    Svg, width, W, BLUE, BLUEF, YEL, YELF, GRAY, GRAYF, PUR, PURF, RED,
    GREEN, ORANGE, LOCK)

OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'doc',
                   'readme', 'images', 'linux-wait-event-callbacks.svg')
INK = '#24292f'
REDF, GREENF = '#ffebe9', '#dafbe1'


def code(s, x, y, lines, size=12, step=19):
    """lines: (text, colour, note).  The note goes at the right edge."""
    for i, (t, c, note) in enumerate(lines):
        ind = len(t) - len(t.lstrip(' '))
        s.text(x + ind * size * 0.6, y + i * step, t.lstrip(' ').replace(' ', '\u00a0'),
               size=size, fill=c, mono=True,
               bold=c not in (INK, GRAY))
        if note:
            s.text(note[0], y + i * step, note[1], size=11.5,
                   fill=c if c != INK else GRAY)
    return y + len(lines) * step


def arrow_path(s, d, color, sw=1.6, dash=None, mark='a'):
    dd = f' stroke-dasharray="{dash}"' if dash else ''
    s.add(f'<path d="{d}" fill="none" stroke="{color}" stroke-width="{sw}"'
          f'{dd} marker-end="url(#{mark})"/>')


def badge(s, x, y, n, color):
    s.add(f'<circle cx="{x}" cy="{y - 4}" r="9" fill="{color}"/>')
    s.text(x, y, str(n), size=11, fill='#fff', bold=True, anchor='middle')


# ---------------------------------------------------------------------------

def expansion(s, py):
    """The macro, expanded, beside the queue it puts entry A on."""
    PH = 552
    s.rect(40, py, 770, PH, '#fff', BLUE, sw=2)
    s.text(58, py + 26, 'P1：read() 里的 wait_event_interruptible 展开（进程上下文）',
           size=15, bold=True)
    s.text(58, py + 46, 'include/linux/wait.h，Linux 6.x，简化；'
           'wqkey_has_event(k) 被宏原样抄进循环，由 P1 自己求值', size=12,
           fill=GRAY)
    NX = 560
    L = [
        ('ret = wait_event_interruptible(k->wq,', INK, None),
        ('                               wqkey_has_event(k));', GREEN,
         (NX, '条件只是参数，不是回调')),
        ('', INK, None),
        ('if (!wqkey_has_event(k)) {', GREEN, (NX, '快速路径：有数据就不挂')),
        ('  struct wait_queue_entry __wq_entry;', RED, (NX, '项 A：在 P1 的内核栈上')),
        ('  init_wait_entry(&__wq_entry, 0);', RED, None),
        ('    // .private = current      (P1)', GRAY, None),
        ('    // .func = autoremove_wake_function', RED, (NX, '回调在这里定下')),
        ('    // .flags = 0              (非独占)', GRAY, None),
        ('  for (;;) {', INK, None),
        ('    __int = prepare_to_wait_event(&k->wq,', BLUE, (NX, '持 k->wq.lock')),
        ('              &__wq_entry, TASK_INTERRUPTIBLE);', BLUE, None),
        ('      // A 不在链表上 → 挂上（非独占挂队头）', GRAY, (NX, '醒来后再进来会重挂')),
        ('      // set_current_state(TASK_INTERRUPTIBLE)', GRAY, (NX, '先改状态，再查条件')),
        ('    if (wqkey_has_event(k))', GREEN, (NX, '每次醒来都重查')),
        ('      break;', GREEN, None),
        ('    if (__int) { ret = __int; goto out; }', INK, (NX, '有信号：-ERESTARTSYS')),
        ('    schedule();', PUR, (NX, '真正睡下；叫醒后从这里返回')),
        ('  }', INK, None),
        ('  finish_wait(&k->wq, &__wq_entry);', GRAY, (NX, '状态改回 RUNNING')),
        ('    // A 还在链表上才拿锁摘下', GRAY, (NX, '已被回调摘下就不拿锁')),
        ('}', INK, None),
    ]
    y0 = py + 78
    code(s, 84, y0, L)
    # badges on the key lines
    for n, idx, c in [(1, 3, GREEN), (2, 4, RED), (3, 10, BLUE), (4, 14, GREEN),
                      (5, 17, PUR), (6, 19, GRAY)]:
        badge(s, 68, y0 + idx * 19, n, c)
    # the loop
    ys, ye = y0 + 17 * 19 - 4, y0 + 9 * 19 - 4
    arrow_path(s, f'M58 {ys} H50 V{ye} H76', PUR, mark='ap')
    s.text(46, (ys + ye) / 2, '醒来', size=11, fill=PUR, anchor='end')
    yb = y0 + len(L) * 19 + 8
    s.text(58, yb, '顺序是关键：先挂队列、改状态（③），再查条件（④），最后 schedule（⑤）。'
           '按键若落在 ④ 和 ⑤ 之间，', size=12, fill=RED)
    s.text(58, yb + 18, '回调已把 P1 改回 RUNNING，schedule() 很快返回，下一轮 ④ 看到数据——'
           '不会丢唤醒（见下方时间线）。', size=12, fill=RED)
    return py + PH


def queue(s, py):
    x, w = 840, 520
    s.rect(x, py, w, 552, PURF, PUR, sw=2)
    s.text(x + w / 2, py + 26, 'k->wq：struct wait_queue_head', size=15,
           bold=True, anchor='middle', mono=True)
    s.rect(x + 20, py + 42, w - 40, 34, '#fff', PUR, rx=4)
    s.text(x + 32, py + 64, f'{LOCK} lock（spinlock）    head（list_head）→ A → B → C',
           size=12.5)
    ents = [
        ('A  阻塞在 read 的 P1', RED, REDF, [
            ('位置：P1 内核栈上的 __wq_entry', INK),
            ('func = autoremove_wake_function', RED),
            ('private = P1 的 task_struct；flags = 0', INK),
            ('挂：prepare_to_wait_event（每轮不在才挂）', GRAY),
            ('摘：回调叫醒成功时自己摘；或 finish_wait', GRAY)]),
        ('B  一次 poll() 调用（P2）', BLUE, BLUEF, [
            ('位置：P2 的 poll_wqueues → poll_table_entry', INK),
            ('func = pollwake', BLUE),
            ('private = &pwq（polling_task = P2）', INK),
            ('挂：wqkey_poll → poll_wait → __pollwait', GRAY),
            ('摘：poll 返回前 poll_freewait', GRAY)]),
        ('C  一个 epoll 实例（P3 等它）', GREEN, GREENF, [
            ('位置：eppoll_entry.wait（slab，堆上）', INK),
            ('func = ep_poll_callback', GREEN),
            ('base → epitem；epi->event.events', INK),
            ('挂：epoll_ctl(ADD) → ep_ptable_queue_proc', GRAY),
            ('摘：epoll_ctl(DEL) 或 close', GRAY)]),
    ]
    y = py + 92
    for i, (t, c, f, lines) in enumerate(ents):
        s.rect(x + 20, y, w - 40, 130, f, c, sw=2, rx=6)
        s.text(x + 34, y + 22, t, size=13.5, bold=True, fill=c)
        for k, (ln, lc) in enumerate(lines):
            s.text(x + 34, y + 44 + k * 19, ln, size=12, fill=lc,
                   mono='=' in ln and k == 1, bold=k == 1)
        if i < 2:
            s.line(x + w / 2, y + 130, x + w / 2, y + 140, '#555', 'a', sw=1.4)
        y += 142
    return py + 552


# ---------------------------------------------------------------------------

def wake_side(s, py):
    PH = 176
    s.rect(40, py, W - 80, PH, YELF, YEL, sw=2)
    s.text(58, py + 26, '叫醒：去抖定时器里 wake_up_interruptible_poll(&k->wq, EPOLLIN | EPOLLRDNORM)'
           '（软中断上下文）', size=15, bold=True)
    chain = ('wake_up_interruptible_poll → __wake_up(wq, TASK_INTERRUPTIBLE, nr_exclusive = 1, '
             'key = poll_to_key(EPOLLIN|…)) → __wake_up_common_lock：spin_lock_irqsave(&k->wq.lock)')
    s.text(58, py + 50, chain, size=12, mono=True)
    L = [
        ('__wake_up_common(wq_head, mode, nr_exclusive, wake_flags, key):', INK, None),
        ('  list_for_each_entry_safe_from(curr, next, &wq_head->head, entry) {', INK,
         (760, '_safe：回调可能把 curr 自己摘掉')),
        ('    ret = curr->func(curr, mode, wake_flags, key);', RED,
         (760, '只认函数指针，不知道是谁、条件是什么')),
        ('    if (ret < 0) break;', INK, None),
        ('    if (ret && (curr->flags & WQ_FLAG_EXCLUSIVE) && !--nr_exclusive) break;',
         INK, (760, '独占项叫醒一个就停（返回 1 才算）')),
        ('  }', INK, None),
    ]
    code(s, 74, py + 76, L, size=12, step=17)
    return py + PH


def callbacks(s, py):
    cw, gap = 420, 20
    cols = [
        ('A  autoremove_wake_function', RED, REDF, 'kernel/sched/wait.c', [
            ('ret = default_wake_function(', INK),
            ('          wq_entry, mode, sync, key);', INK),
            ('  // → try_to_wake_up(wq_entry->private,', GRAY),
            ('  //                  mode, wake_flags)', GRAY),
            ('if (ret)', RED),
            ('    list_del_init_careful(&wq_entry->entry);', RED),
            ('return ret;', INK)], [
            ('不看 key：任何一次 wake_up 都叫醒 P1', RED),
            ('try_to_wake_up：P1 从 INTERRUPTIBLE 改回', INK),
            ('RUNNING、放回运行队列；已在运行则返回 0', INK),
            ('叫醒成功才把 A 摘下；P1 醒来自己查条件', INK)]),
        ('B  pollwake', BLUE, BLUEF, 'fs/select.c', [
            ('entry = container_of(wait,', INK),
            ('          struct poll_table_entry, wait);', INK),
            ('if (key && !(key_to_poll(key) & entry->key))', BLUE),
            ('    return 0;               /* 不关心 */', BLUE),
            ('/* __pollwake */', GRAY),
            ('pwq->triggered = 1;', INK),
            ('return default_wake_function(&dummy_wait…);', INK)], [
            ('先比较掩码：poll 只等 POLLOUT 就不叫醒', BLUE),
            ('triggered = 1：P2 醒来知道“有动静”', INK),
            ('dummy_wait.private = polling_task = P2', INK),
            ('不摘：poll() 返回前 poll_freewait 统一摘', INK)]),
        ('C  ep_poll_callback', GREEN, GREENF, 'fs/eventpoll.c', [
            ('epi = ep_item_from_wait(wait);', INK),
            ('if (pollflags &&', GREEN),
            ('    !(pollflags & epi->event.events))', GREEN),
            ('    goto out;               /* 不关心 */', GREEN),
            ('if (!ep_is_linked(epi))', INK),
            ('    list_add_tail(&epi->rdllink, &ep->rdllist);', INK),
            ('wake_up(&ep->wq);', INK)], [
            ('也先比较掩码；不叫醒进程，先进就绪表', GREEN),
            ('wake_up(&ep->wq)：ep->wq 上是 epoll_wait 的项，', INK),
            ('func = ep_autoremove_wake_function → P3', INK),
            ('不摘：DEL / close 时 ep_remove 才摘', INK)]),
    ]
    PH = 330
    for i, (t, c, f, src, code_lines, notes) in enumerate(cols):
        x = 40 + i * (cw + gap)
        s.rect(x, py, cw, PH, f, c, sw=2, rx=8)
        s.text(x + 14, py + 24, t, size=14.5, bold=True, fill=c, mono=True)
        s.text(x + cw - 12, py + 24, src, size=11, fill=GRAY, anchor='end')
        s.rect(x + 10, py + 36, cw - 20, 150, '#fff', '#d0d7de', rx=4)
        code(s, x + 20, py + 58, [(a, b, None) for a, b in code_lines],
             size=11.2, step=19)
        for k, (n, nc) in enumerate(notes):
            s.text(x + 16, py + 212 + k * 21, n, size=12, fill=nc,
                   bold=k == 0)
        s.text(x + 16, py + 312, '返回 1 = 叫醒了；0 = 跳过', size=11,
               fill=GRAY)
    # fan-out arrows from the loop above
    for i in range(3):
        cx = 40 + i * (cw + gap) + cw / 2
        s.line(cx, py - 22, cx, py - 2, RED, 'ar', sw=2)
    s.text(W / 2, py - 6, '', size=1)
    return py + PH


def purpose(s, py):
    PH = 262
    s.rect(40, py, W - 80, PH, GRAYF, '#8c959f', rx=6)
    s.text(60, py + 28, 'autoremove_wake_function 的作用：叫醒 + 摘下，'
           '给 wait_event 这种“栈上一项、醒来再查”的用法配套', size=15, bold=True)
    pts = [
        ('1 叫醒', 'default_wake_function → try_to_wake_up(P1)：状态从 TASK_INTERRUPTIBLE 改回 '
                   'TASK_RUNNING、放回运行队列；P1 已在运行就返回 0。'),
        ('2 摘下', '返回 1 才 list_del_init_careful(&A->entry)：之后同一队列再 wake_up 不会'
                   '再调到 A，不会反复叫醒一个已经在醒来的进程。'),
        ('3 安全', 'A 在 P1 的栈上。摘下用 release 语义，finish_wait 用 list_empty_careful 看到'
                   '已摘就不拿锁，也不再碰这块栈；没被摘的才拿 k->wq.lock 摘。'),
        ('4 循环', '醒来条件仍不满足：下一轮 prepare_to_wait_event 发现 A 不在链表上，'
                   '就重新挂上再睡。所以 A 只在“真睡着”时挂在队列上。'),
        ('5 独占', '返回值 1 才计入 nr_exclusive。wait_event_interruptible_exclusive 的 A 带 '
                   'WQ_FLAG_EXCLUSIVE，挂在队尾，叫醒一个就停。'),
    ]
    for i, (a, b) in enumerate(pts):
        y = py + 56 + i * 24
        s.text(60, y, a, size=12.5, bold=True, fill=RED)
        s.text(118, y, b, size=12.5)
    y = py + 190
    s.text(60, y, '三种“叫醒进程”的 func 对比', size=13, bold=True)
    rows = [
        ('default_wake_function', 'init_waitqueue_entry / DECLARE_WAITQUEUE', '只叫醒，不摘；调用者自己 remove_wait_queue'),
        ('autoremove_wake_function', 'init_wait / DEFINE_WAIT / wait_event', '叫醒成功才摘（本图的项 A）'),
        ('ep_autoremove_wake_function', 'epoll_wait 挂在 ep->wq 上的项', '叫醒后总是摘'),
    ]
    for i, (a, b, c) in enumerate(rows):
        yy = y + 22 + i * 18
        s.text(70, yy, a, size=11.5, mono=True, fill=PUR, bold=True)
        s.text(330, yy, b, size=11.5, fill=GRAY)
        s.text(680, yy, c, size=11.5)
    return py + PH


def timeline(s, py):
    PH = 250
    s.rect(40, py, W - 80, PH, '#fff', '#8c959f', rx=6)
    s.text(60, py + 28, '时间线：按键恰好落在“查条件”和 schedule() 之间，为什么不丢', size=15,
           bold=True)
    l1, l2 = py + 92, py + 182
    s.text(60, l1 + 4, 'P1（进程）', size=13, bold=True, fill=BLUE)
    s.text(60, l2 + 4, '去抖定时器', size=13, bold=True, fill=YEL)
    s.line(160, l1, 1340, l1, BLUE, sw=1.5)
    s.line(160, l2, 1340, l2, YEL, sw=1.5)
    evs = [
        (230, l1, '③ prepare_to_wait_event', 'A 挂上；state = INTERRUPTIBLE', BLUE),
        (430, l1, '④ wqkey_has_event → false', '缓冲还空', GREEN),
        (860, l1, '⑤ schedule()', 'P1 仍可运行，很快返回', PUR),
        (1050, l1, '③ 再 prepare：A 重新挂上', '④ wqkey_has_event → true', GREEN),
        (1250, l1, 'break → finish_wait', '摘 A，返回读数据', GRAY),
    ]
    for x, y, a, b, c in evs:
        if a:
            s.add(f'<circle cx="{x}" cy="{y}" r="5" fill="{c}"/>')
            s.text(x, y - 14, a, size=12, fill=c, bold=True, anchor='middle')
        s.text(x, y + 20, b, size=11.5, fill=INK, anchor='middle')
    s.add(f'<circle cx="640" cy="{l2}" r="5" fill="{RED}"/>')
    s.line(640, l2 - 6, 640, l1 + 8, RED, 'ar', sw=2)
    s.text(652, l2 - 14, '写 buf[head++]；wake_up_interruptible_poll', size=12,
           fill=RED, bold=True)
    s.text(652, l2 + 20, 'autoremove_wake_function：try_to_wake_up(P1)，'
           'state → RUNNING；A 摘下', size=11.5)
    s.text(652, l1 - 40, '', size=1)
    s.text(60, py + 236, '若反过来先查条件、后挂队列：按键落在两者之间时队列上还没有 A，'
           'wake_up 谁也叫不醒，P1 睡下后就丢了这次按键。', size=12, fill=GRAY)
    return py + PH


def figure():
    s = Svg()
    s.text(W / 2, 30, 'Linux wait_event 展开与等待队列上的三种回调'
           '（以 wqkey 按键驱动的 k->wq 为例）', size=20, bold=True, anchor='middle')
    s.text(W / 2, 52, 'wqkey_has_event 不是回调：它是条件，由睡着的进程自己查；'
           '回调是每一项的 func，挂上时就定好，wake_up 只管挨个调用', fill=GRAY,
           anchor='middle')
    top = 74
    y1 = expansion(s, top)
    queue(s, top)
    s.line(810, top + 78 + 4 * 19 - 4, 858, top + 92 + 30, RED, 'ar', sw=1.6)
    y = wake_side(s, y1 + 20)
    y = callbacks(s, y + 30)
    y = purpose(s, y + 20)
    y = timeline(s, y + 20)
    s.text(60, y + 28, 'xv6 对照：evdev 的 read 用 while(packet_head == tail) sleep(client, &dev->lock)，'
           '叫醒用 wakeup(client)——按通道找进程，没有 func 和 key；只有 poll / epoll 走带 func 的 '
           'wake_up_poll(&dev->pollwq)。', size=12, fill=GRAY)
    s.text(W / 2, y + 54, '源码按 Linux 6.x 简化：include/linux/wait.h · kernel/sched/wait.c · '
           'fs/select.c · fs/eventpoll.c；示例驱动见 doc/readme/linux-key-waitqueue.md；'
           '生成：tools/linux_wait_event_figure.py', size=11.5, fill=GRAY, anchor='middle')
    return s.render(int(y + 72))


if __name__ == '__main__':
    with open(OUT, 'w') as f:
        f.write(figure())
    print(OUT)
