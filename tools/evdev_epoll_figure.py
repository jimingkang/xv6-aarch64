#!/usr/bin/env python3
"""Draw doc/readme/images/evdev-epoll-steps.svg: how an epoll watch on the
xv6 USB keyboard (/dev/input/event0) gets onto the device's wait queue,
and how a key press comes back through it.  Same style as
epoll-comm-steps.svg (tools/epoll_comm_figure.py), whose drawing helpers
this script borrows.

The epoll side is the same code as for a TCP socket: epoll_ctl(ADD) ->
ep_attach -> filepoll -> the driver's .poll -> poll_wait ->
ep_ptable_queue_proc -> add_wait_queue.  What differs is the driver side:
evdev_poll hands over dev->pollwq, one queue per input device shared by
every open file of it, and evdev_pass_event wakes it from the usbkbd_wq
kworker once the frame is complete (SYN_REPORT).

Run: python3 tools/evdev_epoll_figure.py
"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from epoll_comm_figure import (  # noqa: E402
    Svg, box, sub, label, card, width, W, BLUE, BLUEF, YEL, YELF, GRAY,
    GRAYF, PUR, PURF, RED, GREEN, LOCK, SLEEP)

OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'doc',
                   'readme', 'images', 'evdev-epoll-steps.svg')


# ---------------------------------------------------------------------------
# Top half

def overview(s):
    s.text(W / 2, 30, 'xv6 键盘 evdev 的 epoll：epitem 怎样挂到 dev->pollwq，'
           '按一次键怎样叫回 epoll（0–11 号消息）', size=20, bold=True,
           anchor='middle')
    s.text(W / 2, 52, f'蓝框 = 进程 / kworker，黄框 = 中断上下文，紫框 = 内核数据，'
           f'灰框 = 硬件；{LOCK} = 自旋锁，{SLEEP} = 睡眠锁；'
           f'epoll 一侧和 TCP 完全相同，不同的是驱动一侧', fill=GRAY,
           anchor='middle')

    top = 112
    # process 1
    box(s, 40, top, 280, 225, '进程 1：用户程序（例如 GUI）', [
        'kfd = open("/dev/input/event0")',
        'epfd = epoll_create()',
        'ev = {EPOLLIN, .data = kfd}',
        'epoll_ctl(epfd, ADD, kfd, &ev)',
        'epoll_wait(epfd, evs, 8, -1)',
        'read(kfd, buf, …) 取 input_event',
        ('数据只在 read 时拿；epoll 只告诉', GRAY),
        ('“kfd 可读了”', GRAY)], 'proc')
    box(s, 40, 372, 280, 92, '进程 2：另一个打开者', [
        'open 同一个 event0 → client B',
        ('read() 阻塞：sleep(client B)', GRAY)], 'proc', dash='6 4')

    # epoll instance
    ex, ew = 450, 380
    s.rect(ex, top, ew, 300, PURF, PUR, sw=2)
    s.text(ex + ew / 2, top + 24, 'epoll 实例 epolls[i]（epoll.c）', size=15,
           bold=True, anchor='middle')
    s.text(ex + ew / 2, top + 44, '和 TCP 用的是同一套代码，一行没变', size=12,
           fill=RED, bold=True, anchor='middle')
    sub(s, ex + 15, top + 56, ew - 30, 122, 'struct epitem（kmalloc）', [
        '① rbn → ep->rbr（按 file 地址、fd）',
        ('② wait → dev->pollwq', RED),
        ('    func = ep_poll_callback，private = it', RED),
        '③ rdllink → ep->rdllist',
        ('file = kfd 的 struct file（不持引用）', GRAY)])
    sub(s, ex + 15, top + 190, ew - 30, 94, 'struct epoll', [
        f'{SLEEP} mtx：ctl / wait / close 先拿',
        f'{LOCK} lock：rdllist、nready',
        ('epoll_wait 睡在 sleep(ep, &ep->lock)', GRAY)])

    # input device
    dx, dw = 960, 400
    s.rect(dx, top, dw, 352, PURF, PUR, sw=2)
    s.text(dx + dw / 2, top + 24, 'struct input_dev（event0，kmem_cache）',
           size=15, bold=True, anchor='middle')
    s.text(dx + 15, top + 46, f'{LOCK} lock（"input-device"）；'
           'clients 链表 → A → B', size=12)
    # pollwq with its entries
    s.rect(dx + 15, top + 58, dw - 30, 96, '#fff', RED, sw=2, rx=6)
    s.text(dx + 25, top + 77, 'pollwq：一个设备一条，所有打开者共用', size=12.5,
           bold=True, fill=RED)
    s.text(dx + 25, top + 95, f'{LOCK} wq->lock  list:', size=11.5, fill=GRAY)
    ents = [('epitem.wait', '进程 1 的 epoll', RED),
            ('pollwake 项', '若有人 poll(kfd)', BLUE)]
    for k, (a, b, c) in enumerate(ents):
        x = dx + 25 + k * 182
        s.rect(x, top + 104, 170, 40, '#fff', c, rx=4)
        s.text(x + 85, top + 120, a, size=12, fill=c, bold=True, anchor='middle')
        s.text(x + 85, top + 137, b, size=11, fill=GRAY, anchor='middle')
    s.line(dx + 195, top + 124, dx + 205, top + 124, '#555', 'a', sw=1.2)
    # clients
    sub(s, dx + 15, top + 166, dw - 30, 86, 'client A（进程 1 的 kfd，slab）', [
        'buffer[256]  head / packet_head / tail',
        'file → kfd 的 struct file',
        ('每个 open 一个，事件各收一份', GRAY)])
    sub(s, dx + 15, top + 262, dw - 30, 76, 'client B（进程 2 的 fd）', [
        '自己的 buffer[256]',
        ('read 的进程睡在 client B 上，不走 pollwq', GRAY)])

    # bottom row: producers
    by = 540
    box(s, 40, by, 300, 92, '硬件：USB 键盘', [
        'HID 中断端点，每次按 / 放一份报告',
        ('8 字节：修饰键 + 6 个键码', GRAY)], 'hw')
    box(s, 450, by, 380, 92, '中断上下文：dwc2 USB IRQ', [
        'URB 完成 → usbkbd_irq_complete',
        '→ queue_work(usbkbd_wq)：只排工作'], 'irq')
    box(s, 960, by, 400, 118, '进程 3：usbkbd_wq kworker', [
        'usbkbd_rx_work：解析 HID 报告',
        '→ input_report_key(KEY_A, 1) …',
        '→ input_sync → SYN_REPORT',
        ('wake_up_poll 就在这个线程里调', GRAY)], 'proc')
    box(s, 450, 680, 380, 70, 'USB 枚举：usb_probe → usbkbd_probe / remove', [
        ('插入时建 input_dev，拔出时 unregister', GRAY)], 'proc', dash='6 4')

    # arrows: process 1 <-> epoll
    xa, xb = 320, 450
    for y, t, c, m, d, dirn in [
            (top + 30, '2: epoll_create', BLUE, 'ab', None, 1),
            (top + 62, '3: epoll_ctl(ADD)', BLUE, 'ab', None, 1),
            (top + 94, '4: epoll_wait 睡下', BLUE, 'ab', '5 4', 1),
            (top + 126, '8: 返回 EPOLLIN', GREEN, 'ag', None, -1),
            (top + 158, '10: close(kfd)', GRAY, 'agr', None, 1)]:
        if dirn > 0:
            s.line(xa, y, xb - 2, y, c, m, dash=d)
            label(s, xa + 6, y - 5, t, c)
        else:
            s.line(xb, y, xa + 2, y, c, m, dash=d)
            label(s, xa + 16, y - 5, t, c)

    # process 1 -> client A over the top
    s.path(f'M180 {top} V78 H1160 V{top - 2}', BLUE, sw=2)
    s.line(1160, 100, 1160, top - 2, BLUE, 'ab')
    label(s, 330, 73, '1: open(event0) → evdev_open：建 client A，挂到 dev->clients',
          BLUE)
    s.path(f'M240 {top} V96 H1100', GREEN, sw=2, dash='5 4')
    s.line(1100, 96, 1100, top - 2, GREEN, 'ag', dash='5 4')
    label(s, 860, 91, '9: read(kfd) → evdev_read', GREEN)

    # process 2 -> client B under the epoll box
    s.path(f'M320 440 H{dx + 15 - 2}', BLUE, sw=1.5, dash='5 4')
    s.line(dx + 5, 440, dx + 13, 440, BLUE, 'ab', sw=1.5)
    label(s, 460, 434, 'open / read 同一个设备（另一份 client）', BLUE)

    # epoll <-> input_dev
    xc, xd = ex + ew, dx
    s.line(xc, top + 120, xd + 13, top + 120, BLUE, 'ab')
    label(s, xc + 5, top + 114, '3: add_wait_queue', BLUE)
    s.line(xd + 13, top + 150, xc + 2, top + 150, RED, 'ar', sw=3)
    label(s, xc + 16, top + 144, '7: ep_poll_callback', RED)
    s.line(xc, top + 210, xd + 13, top + 210, GREEN, 'ag', dash='5 4')
    label(s, xc + 5, top + 204, '4/8: filepoll(…, 0)', GREEN)
    s.line(xc, top + 250, xd - 2, top + 250, GRAY, 'agr')
    label(s, xc + 5, top + 244, '10: 摘下 ②', GRAY)

    # bottom row arrows
    s.line(340, by + 46, 448, by + 46, GRAY, 'agr')
    label(s, 346, by + 40, '5: URB 完成', GRAY)
    s.line(830, by + 46, 958, by + 46, YEL, 'ay')
    label(s, 836, by + 40, '5: queue_work', YEL)
    s.line(1160, by, 1160, top + 354, RED, 'ar', sw=2.5)
    label(s, 1170, by - 22, '6: evdev_pass_event', RED)
    label(s, 1170, by - 8, '写 buffer + wake_up_poll', RED)
    s.path(f'M830 715 H905 V500 H1010 V{top + 364}', GRAY, sw=1.5, dash='5 4')
    s.line(1010, top + 374, 1010, top + 354, GRAY, 'agr', sw=1.5)
    label(s, 838, 733, '0: 建 / 11: 拔出', GRAY)

    s.text(40, 790, '关键路径 5 → 6 → 7 → 8：USB 中断 → usbkbd_wq 里 input_sync → '
           'evdev_pass_event 给每个打开者写 buffer，帧完整时 wake_up_poll(&dev->pollwq)',
           size=12.5, fill=RED, bold=True)
    s.text(40, 810, '→ epitem.wait.func = ep_poll_callback → epitem 进 rdllist、'
           'wakeup(ep) → 进程 1 的 epoll_wait 再问 evdev_poll（pt = 0）→ POLLIN → '
           '用户 read(kfd) 从 client A 的 buffer 取事件', size=12.5, fill=RED,
           bold=True)
    return 830


# ---------------------------------------------------------------------------
# Who poll_wait hands the queue to, and the comparison with TCP

def handover(s, py):
    PH = 200
    s.rect(40, py, W - 80, PH, GRAYF, '#8c959f', rx=6)
    s.text(60, py + 28, 'poll_wait 把队列交给谁：交给传进 pt 的那一方，'
           '不是交给某个进程', size=15, bold=True)
    s.text(60, py + 52, 'evdev_poll（input.c:187）持 dev->lock 调 '
           'poll_wait(f, &dev->pollwq, pt)；poll_wait 只做一件事：'
           'pt && pt->qproc 时调 pt->qproc(f, &dev->pollwq, pt)。', size=12.5)
    rows = [
        ('epoll_ctl(ADD) → ep_attach', 'ep_ptable_queue_proc',
         '交给 epoll：把 epitem.wait（func = ep_poll_callback）挂上，一直留到 DEL / close',
         RED),
        ('poll(kfd) 第一轮', '__pollwait',
         '交给 poll()：在调用者栈上的数组里挂一个 pollwake 项，poll 返回前摘掉', BLUE),
        ('epoll_wait 收集 / poll 醒来后各轮', 'pt = 0',
         '不交：只回答 packet_head != tail → POLLIN；disconnected → POLLERR', GREEN),
    ]
    for k, (a, b, c, col) in enumerate(rows):
        y = py + 84 + k * 34
        s.rect(60, y - 18, 1280, 28, '#fff', col, rx=4)
        s.text(72, y, a, size=12.5, bold=True)
        s.text(330, y, b, size=12.5, bold=True, mono=True, fill=col)
        s.text(530, y, c, size=12.5)
    s.text(60, py + 190, 'read() 不经过 pollwq：evdev_read 睡在 sleep(client)，'
           '由 evdev_pass_event 里的 wakeup(client) 叫醒；pollwq 只给 poll / epoll 用。',
           size=12, fill=GRAY)
    return py + PH


COMPARE = [
    ('.poll', 'socket_poll → net_tcp_poll（net.c:1490）', 'evdev_poll（input.c:187）'),
    ('交出的队列', 'tcp_pollwq[i]：net.c 静态数组，一个连接一条，NTCP = 48',
     'dev->pollwq：在 input_dev 里（slab），一个设备一条，所有打开者共用'),
    ('调 poll_wait 时持的锁', 'c->lock（"tcp conn"）', 'dev->lock（"input-device"）'),
    ('队列何时存在', 'listen / connect 之后；之前不挂，靠 eventpoll_attach 补挂',
     'probe 时 input_allocate_device 就建好；open 后随时挂得上'),
    ('谁叫醒、在哪个线程', 'tcp_rx 等 14 处：system_wq / brcmf0_wq / net_wq，以及系统调用',
     'evdev_pass_event 收到 SYN_REPORT：usbkbd_wq；拔出时 unregister'),
    ('一帧叫几次', '一次状态变化叫一次', '每个打开者各叫一次同一条队列：N 个打开者 → N 次'),
    ('就绪条件', 'aq_count / rxlen / state / txq_len → IN / OUT / 8',
     'packet_head != tail → POLLIN；disconnected → POLLERR'),
    ('数据在哪', 'tcp_conn 的接收缓冲', '每个打开者自己的 client->buffer[256]'),
    ('假唤醒', '少', 'grab 时别的打开者的 epitem 也被排进 rdllist；再问返回 0，不报'),
    ('Linux 对照', '每个 socket 一条 sk->sk_wq', '每个 client 一条 client->wait，不共用'),
]


def compare(s, py):
    rh = 24
    PH = 70 + rh * (len(COMPARE) + 1)
    s.rect(40, py, W - 80, PH, '#fff', '#8c959f', rx=6)
    s.text(60, py + 28, '和网络 epoll 的区别：epoll 一侧完全相同'
           '（ep_attach → filepoll → .poll → poll_wait → ep_ptable_queue_proc → '
           'add_wait_queue），不同全在驱动一侧', size=15, bold=True)
    cols = [60, 250, 800]
    y = py + 50
    s.rect(60, y, 1280, rh, GRAYF, '#d0d7de', rx=0)
    for x, t in zip(cols, ['', '网络 TCP', '键盘 evdev']):
        s.text(x + 8, y + 17, t, size=12.5, bold=True)
    for k, (a, b, c) in enumerate(COMPARE):
        y += rh
        s.rect(60, y, 1280, rh, '#fff' if k % 2 else '#fbfcfd', '#d0d7de', rx=0)
        s.text(68, y + 17, a, size=12.5, bold=True)
        s.text(258, y + 17, b, size=12)
        s.text(808, y + 17, c, size=12, fill=RED if k in (1, 5, 8) else '#24292f')
    for x in cols[1:]:
        s.line(x, py + 50, x, y + rh, '#d0d7de', sw=1)
    return py + PH


# ---------------------------------------------------------------------------
# Steps

STEPS = [
    dict(n=0, title='插上键盘：probe 建 input_dev 和它的 pollwq',
         route='USB 枚举 → usbkbd_probe → input_dev',
         locks='锁：input_devices_lock',
         desc='队列在驱动 probe 时就建好，和有没有人打开无关。这一点和 socket 不同：socket 要到 '
              'listen / connect 才有 tcp 连接和它的 tcp_pollwq[i]。',
         tree=[(0, 'usb_probe → usbkbd_probe(udev)', 'usb.c:49 / usbkbd.c:277'),
               (1, 'kbd->input = input_allocate_device()', 'input.c:270'),
               (2, 'kmem_cache_alloc(&input_dev_cache); memset', 'slab'),
               (2, 'initlock(&dev->lock, "input-device")', ''),
               (2, 'init_waitqueue_head(&dev->pollwq)', 'input.c:280，空队列'),
               (1, 'input_set_capability(EV_KEY, …)', 'keybit'),
               (1, 'input_register_device(kbd->input)', 'input.c:309'),
               (2, 'devices[slot] = dev; registered = 1', 'input_devices_lock'),
               (2, 'device_register → /dev/input/event0', '')]),
    dict(n=1, title='open(event0)：每个打开者一个 client',
         route='进程 1 → evdev_open → client A',
         locks='锁：input_devices_lock → dev->lock',
         desc='Linux evdev 的做法：每次 open 都有自己的缓冲，读的人互不抢事件，也看不到打开之前的事件。'
              '但 xv6 的等待队列不在 client 里，而是整个设备共用 dev->pollwq。',
         tree=[(0, 'open("/dev/input/event0")', 'chrdev INPUT'),
               (1, 'evdev_open(f)', 'input.c:101'),
               (2, 'client = kmem_cache_alloc(&evdev_client_cache)', 'slab'),
               (2, 'dev = devices[minor]; dev->refs++', ''),
               (2, 'client->dev = dev; client->file = f', ''),
               (2, 'client->next = dev->clients; dev->clients = client', '挂 clients 链表'),
               (2, 'f->private_data = client', 'evdev_poll 从这里拿回')]),
    dict(n=2, title='epoll_create', route='进程 1 → epolls[i]',
         locks='锁：epoll_table_lock · ep->lock',
         desc='和网络完全一样：在 16 个静态实例里找一个空槽，配一个 file，f_op = epoll_file_ops。',
         tree=[(0, 'sys_epoll_create', 'sysfile.c:574'),
               (1, 'epollalloc → epollfile_setup → fdalloc', '返回 epfd')]),
    dict(n=3, title='epoll_ctl(ADD, kfd)：epitem 挂到 dev->pollwq（本图重点）',
         route='进程 1 → epoll 实例 → evdev_poll → dev->pollwq',
         locks=f'锁：{SLEEP} ep->mtx → ep_file_lock；ep->mtx → dev->lock → wq->lock；ep->lock',
         desc='epoll 不认识键盘，只调 filepoll。evdev_poll 是键盘的 .poll：它持 dev->lock 调 '
              'poll_wait，把 dev->pollwq 交给 pt 的主人。这里 pt 是 epoll 传的，qproc = '
              'ep_ptable_queue_proc，于是 epitem 的 wait 字段被挂到 pollwq 上。'
              '从 epollctl 到 ep_ptable_queue_proc，每一行都和 TCP 相同，只有中间的 .poll 换成了 evdev_poll。',
         tree=[(0, 'sys_epoll_ctl(epfd, ADD, kfd, &ev)', 'sysfile.c:596'),
               (1, 'epollctl(ep, ADD, kfd, file, &ev)', 'epoll.c:434'),
               (2, 'mutex_lock(&ep->mtx); ep_find → 无', ''),
               (2, 'it = kmalloc(epitem); ep_rb_insert; file_link', '① 树、哈希'),
               (2, 'ep_attach(it)', 'epoll.c:193'),
               (3, 'it->wait.func = ep_poll_callback; private = it', ''),
               (3, 'pq.pt.qproc = ep_ptable_queue_proc', 'epoll 的 pt'),
               (3, 'filepoll(file, EPOLLIN, &pq.pt)', 'file.c:314'),
               (4, 'f->f_op->poll = evdev_poll(f, EPOLLIN, pt)', 'input.c:187'),
               (5, 'client = f->private_data; dev = client->dev', ''),
               (5, 'acquire(&dev->lock)', '"input-device"'),
               (5, 'poll_wait(f, &dev->pollwq, pt)', 'input.c:195：交出队列'),
               (6, 'pt->qproc = ep_ptable_queue_proc', 'epoll.c:177'),
               (7, 'add_wait_queue(&dev->pollwq, &it->wait)', '② 持 wq->lock 挂上'),
               (5, 'packet_head == tail → 返回 0', '还没按键'),
               (2, 'ep_queue_locked(ep, it)', '③ 先排一次'),
               (2, 'mutex_unlock(&ep->mtx)', '')],
         data=[('struct wait_queue_entry（epitem.wait，挂上之后）', [
             ('func', '= ep_poll_callback', 190, '#ffebe9'),
             ('private', '= it（epitem）', 150, '#ddf4ff'),
             ('head', '= &dev->pollwq', 160, '#fbefff'),
             ('link', '链在 pollwq.list', 140, '#f6f8fa')],
             [('func', '键盘 wake_up_poll 时被调用'),
              ('head', '从 TCP 的 &tcp_pollwq[i] 换成这里')])]),
    dict(n=4, title='epoll_wait：rdllist 上的项问一次是空的，睡下',
         route='进程 1 → epoll 实例 → sleep(ep)',
         locks=f'锁：{SLEEP} ep->mtx · ep->lock · dev->lock',
         desc='步骤 3 先排的那一次被取出来，filepoll(…, 0) 再问 evdev_poll：pt = 0，poll_wait 什么都不做；'
              'packet_head == tail，返回 0，不报。rdllist 空了，放开 mtx，sleep(ep)。',
         tree=[(0, 'epollwait(ep, evs, 8, -1)', 'epoll.c:509'),
               (1, 'ep_unqueue_locked(ep, it)', '取下先排的那次'),
               (1, 'filepoll(kfd 的 file, EPOLLIN, 0)', 'pt = 0'),
               (2, 'evdev_poll：poll_wait(f, &dev->pollwq, 0)', '什么都不做'),
               (2, 'packet_head == tail → 0', ''),
               (1, 'mutex_unlock(&ep->mtx); sleep(ep, &ep->lock)', '')]),
    dict(n=5, title='按下 A：USB 中断只排工作',
         route='USB 键盘 → dwc2 IRQ → usbkbd_wq',
         locks='锁：kbd->lock',
         desc='中断上下文里不解析报告，也不碰 input_dev；只把 rx_work 排进 usbkbd_wq。'
              '后面的 input_report_key、evdev_pass_event、wake_up_poll 都在 kworker 线程里跑。',
         tree=[(0, 'dwc2 IRQ：中断端点 URB 完成', ''),
               (1, 'usbkbd_irq_complete(urb)', 'usbkbd.c:260'),
               (2, 'acquire(&kbd->lock); irq_count++', ''),
               (2, 'queue_work(&usbkbd_wq, &kbd->rx_work)', '排给 kworker')]),
    dict(n=6, title='kworker：写每个打开者的 buffer，帧完整时叫 pollwq',
         route='usbkbd_wq → input_dev → client A / client B → dev->pollwq',
         locks='锁：dev->lock → wq->lock → ep->lock',
         desc='input_report_key 持 dev->lock，给每个 client 推一个 EV_KEY；input_sync 再推 SYN_REPORT，'
              '这时 evdev_pass_event 才把 packet_head 前移（整帧可读），并且做两次叫醒：wakeup(client) '
              '给阻塞在 read 的进程，wake_up_poll(&dev->pollwq) 给 poll / epoll。'
              '因为队列按设备共用，每个 client 都会叫一次同一条 pollwq。',
         tree=[(0, 'usbkbd_rx_work(work)', 'usbkbd.c:163，usbkbd_wq'),
               (1, 'input_report_key(dev, KEY_A, 1)', 'input.c:396，持 dev->lock'),
               (2, 'input_queue_locked → 每个 client：evdev_pass_event', 'input.c:87'),
               (3, 'evdev_push：buffer[head++] = {EV_KEY, KEY_A, 1}', '还不可读'),
               (1, 'input_sync(dev)', 'input.c:425'),
               (2, 'input_queue_locked(EV_SYN, SYN_REPORT)', ''),
               (3, 'evdev_pass_event(client A, SYN_REPORT)', 'input.c:64'),
               (4, 'packet_head = head', '整帧可读'),
               (4, 'wakeup(client)', 'read() 的人'),
               (4, 'wake_up_poll(&client->dev->pollwq)', 'input.c:81 → 步骤 7'),
               (3, 'evdev_pass_event(client B, SYN_REPORT)', '同一条 pollwq 再叫一次')]),
    dict(n=7, title='wake_up_poll(&dev->pollwq) → ep_poll_callback',
         route='dev->pollwq → epoll 实例 → 叫醒进程 1',
         locks='锁：dev->lock → wq->lock → ep->lock',
         desc='和 TCP 的步骤 5 一模一样：遍历 pollwq 上每一项，调它的 func。epitem.wait 的 func 是 '
              'ep_poll_callback，靠 e->private 拿回 epitem，不查红黑树。第二次（client B 那次）叫到同一个 '
              'epitem 时，on_ready 已经是 1，不会重复入表，只是多一次 wakeup(ep)。',
         tree=[(0, 'wake_up_poll(&dev->pollwq)', 'poll.c:62，持 wq->lock'),
               (1, 'for each e: e->func(e)', ''),
               (2, 'ep_poll_callback(e)', 'epoll.c:161'),
               (3, 'it = e->private; ep = it->ep', ''),
               (3, 'acquire(&ep->lock); ep_queue_locked(ep, it)', ''),
               (4, 'list_add(rdllink, rdllist 尾)', 'on_ready 已为 1 就跳过'),
               (4, 'wakeup(ep)', '叫醒步骤 4 睡着的进程'),
               (2, 'pollwake(e)', '若这项是 poll(kfd) 挂的')]),
    dict(n=8, title='epoll_wait 醒来：再问 evdev_poll，报 EPOLLIN',
         route='epoll 实例 → evdev_poll → 进程 1',
         locks=f'锁：{SLEEP} ep->mtx · ep->lock · dev->lock',
         desc='只问 rdllist 上的这一个 epitem：pt = 0，evdev_poll 看到 packet_head != tail，返回 POLLIN。'
              'epoll_wait 拷出 {EPOLLIN, data = kfd}。没设 EPOLLET，所以 epitem 放回 rdllist（水平触发）。'
              'epoll_wait 本身不拷按键数据。',
         tree=[(0, 'sleep(ep) 返回; mutex_lock(&ep->mtx)', ''),
               (1, 'ep_unqueue_locked; filepoll(file, EPOLLIN, 0)', ''),
               (2, 'evdev_poll：packet_head != tail → POLLIN', '持 dev->lock'),
               (1, 'out[0] = {POLLIN, data = kfd}; copyout', ''),
               (1, '!EPOLLET → ep_queue_locked', '放回：水平触发')]),
    dict(n=9, title='read(kfd)：从 client A 的 buffer 取事件',
         route='进程 1 → evdev_read → client A',
         locks='锁：dev->lock',
         desc='数据始终在 client A 的 buffer 里，由 read 拿走：EV_KEY KEY_A 1 和 EV_SYN SYN_REPORT 0。'
              '读空后下一次 epoll_wait 再问 evdev_poll 得到 0，这个 epitem 不再上报，直到下一帧。',
         tree=[(0, 'evdev_read(f, …)', 'input.c:155'),
               (1, 'packet_head == tail ? sleep(client)', '有数据，不睡'),
               (1, 'ev = buffer[tail++]; either_copyout', '逐个 input_event')]),
    dict(n=10, title='close(kfd)：先摘 epitem，再拆 client',
         route='进程 1 → fileclose → epoll 实例 / input_dev',
         locks=f'锁：ftable.lock · ep_file_lock · {SLEEP} ep->mtx · wq->lock · dev->lock',
         desc='fileclose 先 eventpoll_release：epitem 从 dev->pollwq 摘下、kfree；然后才调 f_op->release = '
              'evdev_release，把 client 从 dev->clients 去掉并放掉 input_dev 的引用。顺序保证回调时 epitem 一定还在。',
         tree=[(0, 'fileclose(f)', 'file.c:107'),
               (1, 'eventpoll_release(f) → ep_remove(ep, it)', 'epoll.c:378 / :267'),
               (2, 'remove_wait_queue(&it->wait)', '离开 dev->pollwq'),
               (2, 'file_unlink; ep_unqueue_locked; rb_erase; kfree', ''),
               (1, 'f_op->release = evdev_release', 'input.c:133'),
               (2, '从 dev->clients 摘下 client; kmem_cache_free', ''),
               (2, 'input_put_device(dev)', 'refs 到 0 才释放 input_dev')]),
    dict(n=11, title='拔出键盘：pollwq 再叫一次，报 POLLERR',
         route='USB 枚举 → usbkbd_remove → input_dev → epoll',
         locks='锁：input_devices_lock → dev->lock → wq->lock → ep->lock',
         desc='input_unregister_device 置 disconnected，wakeup 每个 client（read 返回 -1），再 '
              'wake_up_poll(&dev->pollwq)。epoll_wait 醒来问 evdev_poll，得到 POLLERR，'
              '和 events 无关也会报出去。打开的文件还持有 input_dev 的引用，所以 pollwq 在 close 之前一直有效。',
         tree=[(0, 'usbkbd_remove(udev)', 'usbkbd.c:355'),
               (1, 'input_unregister_device(dev)', 'input.c:359'),
               (2, 'disconnected = 1; devices[slot] = 0', ''),
               (2, 'for each client: wakeup(c)', 'read 的人醒来返回 -1'),
               (2, 'wake_up_poll(&dev->pollwq)', 'input.c:377'),
               (3, 'ep_poll_callback → rdllist → wakeup(ep)', ''),
               (0, 'epoll_wait → evdev_poll → POLLERR', '用户应 close(kfd)')]),
]


def figure():
    s = Svg()
    y = overview(s) + 10
    y = handover(s, y) + 16
    y = compare(s, y) + 40
    s.text(40, y, '0–11 号消息逐步说明（函数按调用链逐行缩进，右侧是源码位置和说明）',
           size=18, bold=True)
    y += 20
    for st in STEPS:
        y = card(s, y, st)
    s.text(W / 2, y + 16, '源码：kernel/drivers/input/input.c · usbkbd.c · '
           'kernel/fs/epoll.c · poll.c · file.c · sysfile.c；'
           '生成：tools/evdev_epoll_figure.py', size=11.5, fill=GRAY,
           anchor='middle')
    return s.render(int(y + 34))


if __name__ == '__main__':
    with open(OUT, 'w') as f:
        f.write(figure())
    print(OUT)
