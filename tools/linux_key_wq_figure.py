#!/usr/bin/env python3
"""Draw doc/readme/images/linux-key-waitqueue.svg: a Linux GPIO key driver
(the wqkey example in doc/readme/linux-key-waitqueue.md) and its wait queue.
One key press goes GPIO interrupt -> debounce timer -> event into the
device's ring buffer -> wake_up_interruptible_poll(&k->wq, EPOLLIN), which
calls the function of each entry on the queue: a reader blocked in read()
(autoremove_wake_function), a poll() call (pollwake) and an epoll instance
(ep_poll_callback).  The wake-up says who to wake, not what to give them:
the event stays in the buffer and each woken process reads it itself.

Run: python3 tools/linux_key_wq_figure.py
"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from epoll_figures import Svg, IMG, RED, HASH, TREE, READY, KERN  # noqa: E402

W = 1720
QC = '#555'                       # the queue itself
PF = '#fdf2e3'                    # producer fill
LANES = {                         # entry name -> (colour, fill)
    'A': (TREE, '#eaf6ee'),
    'B': (READY, '#fdf8e4'),
    'C': (RED, '#fbecea'),
}


def code(s, x, y, lines, size=10.5, hot=(), step=16):
    for i, t in enumerate(lines):
        s.text(x, y + i * step, t, size=size, mono=True, bold=i in hot,
               fill=HASH if i in hot else '#222')


def figure():
    s = Svg(W, 1060)
    s.text(20, 34, 'Linux 按键驱动的等待队列：按一次键，wake_up 叫醒队列上的每一项；'
           '队列只决定“叫醒谁”，事件留在缓冲里，由醒来的进程自己 read', size=18, bold=True)
    s.text(20, 56, '示例驱动 wqkey（doc/readme/linux-key-waitqueue.md）；函数名按 Linux 6.x：'
           'include/linux/wait.h、kernel/sched/wait.c、fs/select.c、fs/eventpoll.c', size=11.5,
           fill='#555')

    # ---------------- producer ----------------
    px, pw = 20, 440
    s.rect(px, 82, pw, 96, fill=PF, stroke=KERN, sw=1.4, rx=6)
    s.text(px + 10, 102, '① GPIO 中断：wqkey_isr（硬中断）', size=12.5, bold=True, fill=KERN)
    code(s, px + 14, 124, ['mod_timer(&k->debounce, jiffies + 20ms);',
                           'return IRQ_HANDLED;'])
    s.text(px + 14, 166, '不碰缓冲，也不叫醒：按键抖动会连来几次中断，只留最后一次', size=10.5,
           fill='#555')
    s.line(px + pw / 2, 178, px + pw / 2, 212, color=KERN, sw=1.6)
    s.text(px + pw / 2 + 10, 200, '20 ms 后电平稳定', size=10.5, fill=KERN)

    s.rect(px, 214, pw, 160, fill=PF, stroke=KERN, sw=1.4, rx=6)
    s.text(px + 10, 234, '② 消抖定时器：wqkey_debounce_fn（软中断）', size=12.5, bold=True,
           fill=KERN)
    code(s, px + 14, 256, ['spin_lock_irqsave(&k->lock, flags);',
                           'k->buf[k->head % 16] = { pressed, time };',
                           'k->head++;',
                           'spin_unlock_irqrestore(&k->lock, flags);',
                           'wake_up_interruptible_poll(&k->wq,',
                           '                EPOLLIN | EPOLLRDNORM);'], hot=(4, 5))
    s.text(px + 14, 366, '先把事件放进缓冲，再叫醒；叫醒只带“可读”这个掩码，不带数据', size=10.5,
           fill='#555')

    s.rect(px, 400, pw, 132, fill='#eef4fb', stroke=HASH, sw=1.6, rx=6)
    s.text(px + 10, 420, '③ __wake_up_common（持 k->wq.lock，关中断）', size=12.5, bold=True,
           fill=HASH)
    code(s, px + 14, 442, ['list_for_each_entry_safe(curr, next,',
                           '                         &wq->head, entry)',
                           '    ret = curr->func(curr, TASK_INTERRUPTIBLE,',
                           '                     0, key /* EPOLLIN */);'], hot=(2, 3))
    s.text(px + 14, 512, '对每一项调它自己的 func；独占项叫醒够数才停', size=10.5, fill='#555')
    s.text(px + 14, 527, '（本例三项都不是独占，全部叫醒）', size=10.5, fill='#555')
    s.line(px + pw / 2, 374, px + pw / 2, 398, color=HASH, sw=1.6)

    # ---------------- struct wqkey ----------------
    mx, mw = 500, 560
    s.rect(mx, 82, mw, 712, fill='#fafafa', stroke=QC, sw=1.4, rx=8)
    s.text(mx + 12, 104, 'struct wqkey（probe 里 devm_kzalloc，每个按键一个）', size=12.5,
           bold=True, fill='#333')
    # ring buffer
    s.text(mx + 16, 132, 'k->buf[16]：环形缓冲，k->lock 保护', size=11, bold=True, fill=KERN)
    cw = 31
    bx0 = mx + 16
    for i in range(16):
        new = i == 5
        s.rect(bx0 + i * (cw + 2), 142, cw, 26, fill='#fde3b8' if new else '#fff',
               stroke=KERN if new else '#bbb', sw=1.8 if new else 1, rx=2)
        if new:
            s.text(bx0 + i * (cw + 2) + cw / 2, 160, '新', size=11, bold=True, fill=KERN,
                   anchor='middle')
    s.text(bx0 + 5 * (cw + 2) + cw / 2 + 5, 184, 'tail↑', size=10, mono=True, anchor='end',
           fill='#555')
    s.text(bx0 + 6 * (cw + 2) + cw / 2 - 5, 184, '↑head', size=10, mono=True, fill='#555')
    s.text(mx + 300, 184, '②写入 head；进程 read 时从 tail 取', size=10, fill='#555')
    s.path(f'M {px + pw} 272 H {px + pw + 22} V 155 H {bx0 - 2}', color=KERN, sw=1.5)
    s.text(px + pw + 26, 148, '写入', size=10, bold=True, fill=KERN)

    # the queue head
    s.text(mx + 16, 214, 'k->wq：wait_queue_head_t（probe 里 init_waitqueue_head）', size=11,
           bold=True, fill=QC)
    s.rect(mx + 16, 224, 230, 40, fill='#fff', stroke=QC, sw=1.4, rx=4)
    s.text(mx + 26, 249, 'spinlock_t lock │ list_head head', size=10.5, mono=True)
    s.text(mx + 260, 242, '队列上每一项 = 此刻正在等的一个等待者', size=10.5, bold=True, fill='#333')
    s.text(mx + 260, 258, '不是“所有可能读按键的进程”；没在等就不在队列上', size=10, fill='#555')
    s.line(px + pw, 318, mx + 16, 254, color=HASH, sw=1.6)

    entries = [
        ('A', 'wait_queue_entry（在 P1 的内核栈上）', [
            ('func', 'autoremove_wake_function'),
            ('private', 'P1 的 task_struct（current）')],
         '挂：P1 的 read 发现缓冲空 → wait_event_interruptible',
         '摘：叫醒时 autoremove 自己摘下；或返回前 finish_wait'),
        ('B', 'poll_table_entry 里的 wait（P2 的 poll_wqueues，内核栈）', [
            ('func', 'pollwake'),
            ('private', 'P2 的 poll_wqueues；entry->key = P2 关心的事件')],
         '挂：P2 的 poll() → wqkey_poll → poll_wait → __pollwait',
         '摘：poll() 返回前 poll_freewait 把这次挂的全部摘下'),
        ('C', 'eppoll_entry 里的 wait（epoll 从 slab 分配，堆上）', [
            ('func', 'ep_poll_callback'),
            ('base', 'epitem（event.events = EPOLLIN）')],
         '挂：epoll_ctl(ADD) → ep_item_poll → poll_wait → ep_ptable_queue_proc',
         '摘：epoll_ctl(DEL) 或 close 时 ep_remove'),
    ]
    ey0, eh, egap = 300, 128, 34
    centers = {}
    for i, (name, what, fields, hang, drop) in enumerate(entries):
        col, bg = LANES[name]
        ey = ey0 + i * (eh + egap)
        ex = mx + 46
        s.rect(ex, ey, mw - 62, eh, fill=bg, stroke=col, sw=1.6, rx=6)
        s.text(ex + 10, ey + 20, f'{name}  {what}', size=11.5, bold=True, fill=col)
        for j, (k_, v) in enumerate(fields):
            s.text(ex + 16, ey + 42 + j * 18, f'{k_:<8}= ', size=10.5, mono=True, fill='#555')
            s.text(ex + 96, ey + 42 + j * 18, v, size=10.5, mono=('_' in v and '；' not in v),
                   bold=(j == 0), fill='#222')
        s.text(ex + 16, ey + 98, hang, size=10.3, fill='#333')
        s.text(ex + 16, ey + 116, drop, size=10.3, fill='#555')
        centers[name] = ey + eh / 2
        # list links: head -> A -> B -> C
        s.line(mx + 30, ey + 20, ex, ey + 20, color=QC, sw=1.3)
        # ③ calls this entry's func
        s.path(f'M {px + pw} {470 + i * 16} H {px + pw + 18 + i * 6} V {ey + eh - 14} H {ex}',
               color=col if col in (TREE, READY, RED) else HASH, sw=1.5, dash='5,3')
    s.line(mx + 30, 264, mx + 30, ey0 + 2 * (eh + egap) + 20, color=QC, sw=1.3, arrow=False)
    s.text(mx + 50, 778, '链表 next：head → A → B → C（挂的先后，独占项挂在队尾）', size=10,
           fill='#555')

    # ---------------- the waiters ----------------
    lx, lw = 1100, W - 20 - 1100
    lanes = [
        ('A', 'P1：阻塞在 read()', [
            'autoremove_wake_function → try_to_wake_up(P1)，A 从队列摘下',
            'P1 在 wait_event 里醒来，重新检查 head != tail',
            '拿 k->lock，取 buf[tail++]，copy_to_user',
            '假设 P1 最先拿到锁：这个事件归 P1'], 3),
        ('B', 'P2：poll(fds, n, -1)', [
            'pollwake：key 里的 EPOLLIN 和 entry->key 相交',
            '  → pwq->triggered = 1，叫醒 P2',
            'P2 重新问一遍所有 fd：wqkey_poll 此时缓冲已空 → 0',
            '没有就绪的：poll() 不返回，项还挂着，继续睡'], 3),
        ('C', 'P3：epoll_wait(epfd, …)', [
            'ep_poll_callback：key & epi->event.events ≠ 0',
            '  → epi 挂进 ep->rdllist，wake_up(&ep->wq) 叫醒 P3',
            'ep_send_events：pt = NULL 再调 wqkey_poll，缓冲已空 → 0',
            '这一项不报告；epoll_wait 没有事件，继续睡'], 3),
    ]
    for name, title, lines, hot in lanes:
        col, bg = LANES[name]
        cy = centers[name]
        ly = cy - 64
        s.rect(lx, ly, lw, 128, fill=bg, stroke=col, sw=1.6, rx=6)
        s.text(lx + 12, ly + 22, title, size=12.5, bold=True, fill=col)
        for j, t in enumerate(lines):
            s.text(lx + 16, ly + 46 + j * 19, t, size=10.5, bold=(j == hot),
                   fill=col if j == hot else '#333')
        s.line(mx + mw - 16, cy, lx, cy, color=col, sw=1.8)
        s.text((mx + mw + lx) / 2 - 4, cy - 6, 'func', size=10, mono=True, bold=True, fill=col,
               anchor='middle')

    # ---------------- bottom: who gets the data ----------------
    by = 812
    bw = (W - 40 - 2 * 16) / 3
    panels = [
        ('按键怎么知道把数据给谁？它不知道', KERN, [
            '· 等待队列只决定“叫醒谁”：每项的 private / base 指向等的人',
            '· 唤醒只带一个掩码 EPOLLIN，不带数据；事件留在 k->buf',
            '· 醒来的进程自己 read()：谁先拿到 k->lock，谁取走这个事件',
            '· 本例只有一个共享缓冲：P1 取走，P2、P3 白醒一次 —— 惊群',
            '· 所以 read 必须在锁下再查一次缓冲，非阻塞时返回 -EAGAIN',
        ]),
        ('真正的输入子系统 evdev：每个 open() 一份缓冲', HASH, [
            '· open(/dev/input/eventN) 建一个 evdev_client，file->private_data 指向它',
            '· input_event → evdev_events：对 client_list 上每个 client，',
            '  evdev_pass_values 把事件拷进它自己的 buffer',
            '· 一帧 SYN_REPORT 凑齐，才叫醒这个 client 的等待队列',
            '· read() 经 private_data 找到自己的 client：每个打开者都拿到全部按键',
            '· xv6 的 input.c 也是每个 client 一份缓冲，队列是 dev->pollwq',
        ]),
        ('只想叫醒一个：独占等待', TREE, [
            '· wait_event_interruptible_exclusive：项带 WQ_FLAG_EXCLUSIVE，挂到队尾',
            '· wake_up 叫醒全部非独占项，独占项只叫醒 nr_exclusive（=1）个就停',
            '· epoll 对应 EPOLLEXCLUSIVE（多个 epoll 实例监视同一个 fd）',
            '· 适合“一个事件只该一个人处理”的场合，比如 accept',
            '· 锁：__wake_up 持 k->wq.lock（irqsave）调每个 func，',
            '  func 都在软中断里跑，只能拿自旋锁、做记号、叫醒，不能睡',
        ]),
    ]
    for i, (title, col, lines) in enumerate(panels):
        x = 20 + i * (bw + 16)
        s.rect(x, by, bw, 200, fill='#fff', stroke=col, sw=1.4, rx=6)
        s.text(x + 12, by + 24, title, size=12.5, bold=True, fill=col)
        for j, t in enumerate(lines):
            s.text(x + 12, by + 50 + j * 22, t, size=10.8, fill='#333')
    s.h = by + 216
    return s.render().replace(f'width="{s.w}" height="{s.h}">',
                              f'width="100%" style="max-width:{s.w}px">', 1).replace(
        '<svg xmlns=', '<svg xml:space="preserve" xmlns=', 1)


def main():
    path = os.path.join(IMG, 'linux-key-waitqueue.svg')
    with open(path, 'w', encoding='utf-8') as f:
        f.write(figure())
    print('wrote', os.path.relpath(path, os.path.dirname(IMG)))


if __name__ == '__main__':
    main()
