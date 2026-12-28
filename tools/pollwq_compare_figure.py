#!/usr/bin/env python3
"""Draw doc/readme/images/pollwq-tcp-vs-evdev.svg: the network's wait queue
tcp_pollwq[i] beside the keyboard's dev->pollwq, layer by layer.

Neither queue is in the hardware driver.  tcp_pollwq[i] belongs to the TCP
layer, one per connection, because an fd is a socket and one network card
carries every connection; dev->pollwq belongs to the input core, one per
input device, shared by every open file of it.  The epoll code that hangs
an epitem on either of them is the same.

Run: python3 tools/pollwq_compare_figure.py
"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from epoll_comm_figure import (  # noqa: E402
    Svg, W, BLUE, BLUEF, YEL, YELF, GRAY, GRAYF, PUR, PURF, RED, GREEN, LOCK)

OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'doc',
                   'readme', 'images', 'pollwq-tcp-vs-evdev.svg')
INK = '#24292f'
REDF = '#ffebe9'
LX, LW = 130, 560          # network column
RX, RW = 750, 560          # keyboard column
LANE_L, LANE_R = 718, 1338  # where the callback arrows go up


def lines(s, x, y, rows, step=20):
    for i, r in enumerate(rows):
        t, c, b = (r, INK, False) if isinstance(r, str) else (r + (False,))[:3]
        s.text(x, y + i * step, t, size=12.5, fill=c, bold=b)


def panel(s, x, y, w, h, fill, stroke, title, rows, dash=None):
    s.rect(x, y, w, h, fill, stroke, sw=2, rx=8, dash=dash)
    s.text(x + 14, y + 22, title, size=14, bold=True)
    lines(s, x + 14, y + 44, rows)


def chip(s, x, y, w, t, sub, c):
    s.rect(x, y, w, 36, '#fff', c, rx=4)
    s.text(x + w / 2, y + 15, t, size=11.5, bold=True, fill=c, anchor='middle')
    s.text(x + w / 2, y + 30, sub, size=10.5, fill=GRAY, anchor='middle')


def row_label(s, y, h, t):
    s.rect(40, y, 76, h, GRAYF, '#d0d7de', rx=4)
    for i, part in enumerate(t.split('\n')):
        s.text(78, y + h / 2 + 5 + (i - (t.count('\n')) / 2) * 17, part,
               size=12.5, bold=True, fill=GRAY, anchor='middle')


def figure():
    s = Svg()
    s.text(W / 2, 30, 'tcp_pollwq[i] 和 dev->pollwq：两条队列都不在硬件驱动里，'
           '挂在 fd 所代表的对象上', size=20, bold=True, anchor='middle')
    s.text(W / 2, 52, '网络：fd = 一条 TCP 连接 → 队列在 TCP 协议层，每条连接一条；'
           '键盘：fd = 一个输入设备 → 队列在输入核心的 input_dev 里，每个设备一条',
           fill=GRAY, anchor='middle')

    # the shared epoll code
    y = 70
    s.rect(40, y, W - 80, 64, PURF, PUR, sw=2, rx=8)
    s.text(W / 2, y + 24, 'epoll.c：两边一行不差', size=14.5, bold=True,
           anchor='middle')
    s.text(W / 2, y + 46, '挂：epoll_ctl(ADD) → ep_attach → filepoll → f_op->poll → '
           'poll_wait → ep_ptable_queue_proc → add_wait_queue(队列, &it->wait)；'
           '叫醒：e->func = ep_poll_callback → rdllist → wakeup(ep)',
           size=12, anchor='middle')

    # column headers
    y = 152
    s.text(LX + LW / 2, y, '网络 TCP（kernel/net/net.c）', size=16, bold=True,
           fill=BLUE, anchor='middle')
    s.text(RX + RW / 2, y, '键盘 evdev（kernel/drivers/input/input.c）', size=16,
           bold=True, fill=GREEN, anchor='middle')

    # row 1: user + struct file
    y = 168
    row_label(s, y, 108, '用户 fd\nstruct file')
    panel(s, LX, y, LW, 108, BLUEF, BLUE, 'epoll_ctl(epfd, ADD, cfd, &ev)', [
        'cfd → struct file：FD_SOCKET，f->socket = handle',
        '.poll = socket_poll → net_tcp_poll(handle, …)',
        ('listen / connect 之前 f->socket < 0：没有队列可交', RED)])
    panel(s, RX, y, RW, 108, BLUEF, BLUE, 'epoll_ctl(epfd, ADD, kfd, &ev)', [
        'kfd → struct file：chrdev INPUT，private_data = client A',
        '.poll = evdev_poll → client->dev',
        ('open 成功就有队列（probe 时已建好）', GREEN)])

    # row 2: where the queue lives
    y = 312
    H = 728
    row_label(s, y, H, '队列\n所在对象')
    # network: one queue per connection
    s.rect(LX, y, LW, H, PURF, PUR, sw=2, rx=8)
    s.text(LX + 14, y + 22, 'TCP 协议层：tcp_connections[NTCP] 与 tcp_pollwq[NTCP] 并排',
           size=13.5, bold=True)
    s.text(LX + 14, y + 42, 'static，.bss；下标 i 一一对应；NTCP = 48', size=11.5,
           fill=GRAY)
    slots = [('[0] 监听 :80', 'LISTEN  aq_count', [('epitem', 'epoll 等 lfd', RED)]),
             ('[1] c1', 'ESTAB  rxlen', [('epitem', 'epoll 等 c1', RED)]),
             ('[2] c2', 'ESTAB  rxlen', [('pollwake', '某个 poll(c2)', BLUE),
                                         ('epitem', 'epoll 等 c2', RED)])]
    for k, (a, b, ents) in enumerate(slots):
        x = LX + 14 + k * 180
        s.rect(x, y + 54, 168, 52, '#fff', PUR, rx=4)
        s.text(x + 10, y + 74, 'tcp_connections' + a.split(' ')[0], size=11.5,
               bold=True, mono=True)
        s.text(x + 10, y + 94, ' '.join(a.split(' ')[1:]) + '  ' + b, size=11,
               fill=GRAY)
        s.rect(x, y + 114, 168, 136, REDF, RED, sw=2, rx=4)
        s.text(x + 10, y + 134, 'tcp_pollwq' + a.split(' ')[0], size=11.5,
               bold=True, mono=True, fill=RED)
        s.text(x + 10, y + 150, f'{LOCK} wq->lock', size=10.5, fill=GRAY)
        for j, (t, sub, c) in enumerate(ents):
            chip(s, x + 10, y + 158 + j * 42, 148, t, sub, c)

    # network: a packet on c2 walks tcp_pollwq[2], item by item
    ny = y + 262
    s.line(LX + 458, y + 250, LX + 458, ny + 22, RED, 'ar', sw=2)
    s.rect(LX + 14, ny + 24, LW - 28, 270, REDF, RED, sw=2, rx=4)
    s.text(LX + 24, ny + 44, '包到达 c2：tcp_rx → tcp_wake_poll(c) → wake_up_poll(&tcp_pollwq[2])',
           size=11.5, fill=RED, bold=True)
    s.text(LX + 24, ny + 62, f'{LOCK} 持 wq->lock，从队头逐项调 e->func(e)；'
           '[0]、[1] 两条这次不动', size=11, fill=GRAY)
    ncy = ny + 74
    nchains = [
        (LX + 24, BLUE, '① pollwake 项（进程 2 poll(c2)）',
         ['e->func = pollwake(e)', 'poll_trigger(pwq = e->private)',
          'pwq->lock：triggered = 1', 'wakeup(pwq)：扫描进程链表',
          'chan == pwq 且 SLEEPING → RUNNABLE']),
        (LX + 286, RED, '② epitem（进程 1 epoll 等 c2）',
         ['e->func = ep_poll_callback(e)', 'it = e->private；ep = it->ep',
          'ep->lock：it 进 rdllist，nready++', 'wakeup(ep)：扫描进程链表',
          'chan == ep 且 SLEEPING → RUNNABLE']),
    ]
    for x, c, head, steps in nchains:
        s.rect(x, ncy, 250, 26, '#fff', c, sw=2, rx=4)
        s.text(x + 125, ncy + 17, head, size=11.5, fill=c, bold=True, anchor='middle')
        yy = ncy + 36
        for k, t in enumerate(steps):
            s.line(x + 125, yy - 9, x + 125, yy - 1, c, None, sw=1.4)
            s.rect(x, yy, 250, 24, '#fff', c, rx=4)
            s.text(x + 125, yy + 16, t, size=11, fill=c if k == 0 else INK,
                   bold=k in (0, 4), anchor='middle', mono=k == 0)
            yy += 32
    s.line(LX + 276, ncy + 13, LX + 284, ncy + 13, RED, 'ar', sw=2)
    npy = ny + 306
    nprocs = [
        (LX + 14, BLUE, '进程 2：poll(c2)', ['睡在 sleep(&pwq, &pwq.lock)',
                                          '醒来：triggered 已置 → 再问每个 fd',
                                          'socket_poll → net_tcp_poll → POLLIN']),
        (LX + 284, RED, '进程 1：epollweb 的 epoll_wait', ['睡在 sleep(ep, &ep->lock)',
                                                      '醒来：重查 nready → 取 rdllist 头',
                                                      'net_tcp_poll(pt = 0) → EPOLLIN']),
    ]
    for x, c, t, ls in nprocs:
        s.line(x + 135, ny + 294, x + 135, npy - 2, c, 'ar' if c == RED else 'ab', sw=2)
        s.rect(x, npy, 262, 86, BLUEF, c, sw=2, rx=6)
        s.text(x + 12, npy + 20, t, size=12.5, bold=True, fill=c)
        for k, l in enumerate(ls):
            s.text(x + 12, npy + 40 + k * 17, l, size=11.5)
    s.text(LX + 160, ny + 303, '调度器选中后运行', size=10.5, fill=GRAY)
    s.text(LX + 430, ny + 303, '调度器选中后运行', size=10.5, fill=GRAY)
    s.text(LX + 14, npy + 108, '三个 epitem 都属于进程 1 的同一个 ep：包到 c1 只遍历 [1]、新连接只遍历 [0]，',
           size=11.5, fill=RED)
    s.text(LX + 14, npy + 126, '回调链和 ② 一样，最后都是 wakeup(ep) 叫醒进程 1；一个事件只遍历一条、一次。',
           size=11.5, fill=RED)
    s.text(LX + 14, npy + 144, 'read(cfd) 阻塞的进程不在 pollwq：睡在 sleep(c)，由 wakeup(c) 叫醒。',
           size=11.5, fill=GRAY)

    # keyboard: one queue per device, and a key press walking it
    s.rect(RX, y, RW, H, PURF, PUR, sw=2, rx=8)
    s.text(RX + 14, y + 22, '输入核心：struct input_dev（event0，slab）', size=13.5,
           bold=True)
    s.text(RX + 14, y + 42, 'input_allocate_device 时建；不是 usbkbd 驱动自己的结构',
           size=11.5, fill=GRAY)
    qy = y + 54
    s.rect(RX + 14, qy, RW - 28, 300, REDF, RED, sw=2, rx=4)
    s.text(RX + 24, qy + 20, 'dev->pollwq：一个设备一条，所有打开者共用', size=12.5,
           bold=True, fill=RED)
    s.text(RX + 24, qy + 38, f'{LOCK} wq->lock', size=10.5, fill=GRAY)
    s.text(RX + 120, qy + 38, '按键时 wake_up_poll(&dev->pollwq)：持 wq->lock，'
           '从队头逐项调 e->func(e)', size=11, fill=RED, bold=True)
    cy = qy + 50
    chip(s, RX + 24, cy, 250, '① epitem', '进程 1 的 epoll，经 client A 的 file', RED)
    chip(s, RX + 286, cy, 250, '② pollwake 项', '进程 2 poll(fd)，经 client B 的 file',
         BLUE)
    s.line(RX + 16, cy + 18, RX + 22, cy + 18, RED, 'ar', sw=2)
    s.line(RX + 274, cy + 18, RX + 284, cy + 18, RED, 'ar', sw=2)
    chains = [
        (RX + 24, RED, ['e->func = ep_poll_callback(e)',
                        'it = e->private；ep = it->ep',
                        'ep->lock：it 进 rdllist，nready++',
                        'wakeup(ep)：扫描进程链表',
                        'chan == ep 且 SLEEPING → RUNNABLE']),
        (RX + 286, BLUE, ['e->func = pollwake(e)',
                          'poll_trigger(pwq = e->private)',
                          'pwq->lock：triggered = 1',
                          'wakeup(pwq)：扫描进程链表',
                          'chan == pwq 且 SLEEPING → RUNNABLE']),
    ]
    for x, c, steps in chains:
        yy = cy + 46
        for k, t in enumerate(steps):
            s.line(x + 125, yy - 9, x + 125, yy - 1, c, None, sw=1.4)
            s.rect(x, yy, 250, 26, '#fff', c, rx=4)
            s.text(x + 125, yy + 17, t, size=11, fill=c if k == 0 else INK,
                   bold=k in (0, 4), anchor='middle', mono=k == 0)
            yy += 36
    # the two processes
    py = qy + 312
    procs = [
        (RX + 14, RED, '进程 1：epoll_wait', ['睡在 sleep(ep, &ep->lock)',
                                            '醒来：重查 nready → evdev_poll(pt = 0)',
                                            '→ packet_head != tail → EPOLLIN']),
        (RX + 284, BLUE, '进程 2：poll(fd)', ['睡在 sleep(&pwq, &pwq.lock)',
                                            '醒来：triggered = 1 → 每个 fd',
                                            '重新 evdev_poll → POLLIN']),
    ]
    for x, c, t, ls in procs:
        s.line(x + 135, qy + 300, x + 135, py - 2, c, 'ar' if c == RED else 'ab', sw=2)
        s.rect(x, py, 262, 86, BLUEF, c, sw=2, rx=6)
        s.text(x + 12, py + 20, t, size=12.5, bold=True, fill=c)
        for k, l in enumerate(ls):
            s.text(x + 12, py + 40 + k * 17, l, size=11.5)
    s.text(RX + 160, qy + 309, '调度器选中后运行', size=10.5, fill=GRAY)
    s.text(RX + 430, qy + 309, '调度器选中后运行', size=10.5, fill=GRAY)
    # clients and notes
    ky = py + 98
    for k, (t, sub) in enumerate([('client A（进程 1 的 kfd）', 'buffer[256]，没有自己的队列'),
                                   ('client B（进程 2 的 fd）', 'buffer[256]，没有自己的队列')]):
        x = RX + 14 + k * 270
        s.rect(x, ky, 262, 46, '#fff', PUR, rx=4)
        s.text(x + 10, ky + 19, t, size=12, bold=True)
        s.text(x + 10, ky + 37, sub, size=11, fill=GRAY)
    s.text(RX + 14, ky + 64, '每个 client 的 SYN_REPORT 各遍历一次整条队列：A、B 两个打开者 → 遍历 2 次；',
           size=11.5, fill=RED)
    s.text(RX + 14, ky + 82, '第二次 ① 已在 rdllist（on_ready），只多一次 wakeup(ep)；② 再置一次 triggered。',
           size=11.5, fill=RED)
    s.text(RX + 14, ky + 100, 'read 阻塞的进程不在 pollwq：睡在 client 通道，由前一行 wakeup(client) 叫醒。',
           size=11.5, fill=GRAY)

    # poll_wait arrows, file -> queue
    s.line(LX + 520, 276, LX + 520, y + 52, BLUE, 'ab', sw=2)
    s.text(LX + 510, 298, 'poll_wait(f, &tcp_pollwq[i], pt)', size=11.5, fill=BLUE,
           mono=True, anchor='end')
    s.line(RX + 500, 276, RX + 500, y + 52, BLUE, 'ab', sw=2)
    s.text(RX + 490, 298, 'poll_wait(f, &dev->pollwq, pt)', size=11.5, fill=BLUE,
           mono=True, anchor='end')

    # callback lanes up to the epoll box
    for xl, yq in ((LANE_L, y + 200), (LANE_R, y + 122)):
        s.path(f'M{xl - 26} {yq} H{xl} V136', RED, sw=2)
        s.line(xl, 150, xl, 136, RED, 'ar', sw=2)
    for xl in (LANE_L, LANE_R):
        s.add(f'<text x="{xl + 14}" y="300" font-size="11" fill="{RED}" '
              f'text-anchor="middle" transform="rotate(-90 {xl + 14} 300)">'
              f'ep_poll_callback</text>')

    # row 3: who wakes it
    y3 = y + H + 30
    row_label(s, y3, 112, '叫醒')
    panel(s, LX, y3, LW, 112, YELF, YEL, '协议层 tcp_rx 查出连接 i 才知道叫谁', [
        '改 rxlen / state / aq_count → tcp_wake_poll(c)',
        '→ wake_up_poll(&tcp_pollwq[c - tcp_connections])',
        ('14 处：tcp_rx、net_tcp_tick（net_wq）、accept/read/write/close', GRAY)])
    panel(s, RX, y3, RW, 112, YELF, YEL, '输入核心 evdev_pass_event（每个打开者）', [
        'input_sync → SYN_REPORT：写好 buffer，packet_head 前移',
        '→ wakeup(client)（read）+ wake_up_poll(&dev->pollwq)',
        ('N 个打开者叫 N 次同一条；拔出时 unregister 再叫一次', GRAY)])
    s.line(LX + 280, y3, LX + 280, y + H + 2, RED, 'ar', sw=2.5)
    s.text(LX + 290, y3 - 8, 'wake_up_poll', size=11.5, fill=RED, bold=True)
    s.line(RX + 280, y3, RX + 280, y + H + 2, RED, 'ar', sw=2.5)
    s.text(RX + 290, y3 - 8, 'wake_up_poll', size=11.5, fill=RED, bold=True)

    # row 4: the hardware driver
    y4 = y3 + 112 + 28
    row_label(s, y4, 92, '硬件\n驱动')
    panel(s, LX, y4, LW, 92, BLUEF, BLUE, '网卡驱动 usbnet（dwc2 CDC-ECM）/ brcmfmac', [
        '只收发帧：usbnet_rx / brcmf_napi_poll → net_rx_dev → tcp_rx',
        ('没有等待队列；net_device_ops.poll 是收包轮询，与 epoll 无关', GRAY)])
    panel(s, RX, y4, RW, 92, BLUEF, BLUE, '键盘驱动 usbkbd（usbkbd_wq kworker）', [
        'usbkbd_rx_work：HID 报告 → input_report_key / input_sync',
        ('也没有等待队列：队列在输入核心分配的 input_dev 里', GRAY)])
    s.line(LX + 280, y4, LX + 280, y3 + 114, GRAY, 'agr', sw=2)
    s.line(RX + 280, y4, RX + 280, y3 + 114, GRAY, 'agr', sw=2)
    s.text(LX + 290, y4 - 8, 'system_wq / brcmf0_wq kworker', size=11, fill=GRAY)
    s.text(RX + 290, y4 - 8, 'usbkbd_wq kworker', size=11, fill=GRAY)

    # row 5: hardware
    y5 = y4 + 92 + 28
    row_label(s, y5, 56, '硬件')
    panel(s, LX, y5, LW, 56, GRAYF, GRAY, '一块网卡：承载所有连接', [])
    panel(s, RX, y5, RW, 56, GRAYF, GRAY, '一个 USB 键盘：一个 input_dev', [])
    s.text(LX + 14, y5 + 44, '所以队列不能挂在网卡上：网卡不知道包属于哪个 fd', size=12,
           fill=RED)
    s.text(RX + 14, y5 + 44, '设备和 fd 一对多：多个 open 共用设备的那条队列', size=12,
           fill=RED)
    s.line(LX + 280, y5, LX + 280, y4 + 94, GRAY, 'agr', sw=2)
    s.line(RX + 280, y5, RX + 280, y4 + 94, GRAY, 'agr', sw=2)
    s.text(LX + 290, y5 - 8, '中断 → 排工作', size=11, fill=GRAY)
    s.text(RX + 290, y5 - 8, 'URB 完成中断 → 排工作', size=11, fill=GRAY)

    # comparison table
    rows = [
        ('定义', 'net.c:116，static struct wait_queue_head tcp_pollwq[NTCP]',
         'input.h:129，struct input_dev 的字段 pollwq'),
        ('所在层', 'TCP 协议层（net.c）', '输入核心（input.c），不是 usbkbd 驱动'),
        ('粒度', '每条连接一条（NTCP = 48）', '每个设备一条（最多 4 个设备），所有打开者共用'),
        ('内存 / 寿命', '.bss，一直在；槽复用只清 tcp_connections[i]', 'slab，随 input_dev；refs 到 0 才释放'),
        ('初始化', 'net 初始化时 init_waitqueue_head（net.c:846）', 'input_allocate_device（input.c:280）'),
        ('何时挂得上', 'listen / connect 之后；之前靠 eventpoll_attach 补挂', 'open 之后随时'),
        ('.poll / 持锁', 'socket_poll → net_tcp_poll（net.c:1490），c->lock', 'evdev_poll（input.c:187），dev->lock'),
        ('叫醒函数', 'tcp_wake_poll（net.c:120），14 个调用点', 'evdev_pass_event（input.c:81）；unregister（:377）'),
        ('一次事件叫几次', '1 次', '打开者个数 N 次（同一条队列）'),
        ('数据在哪', 'tcp_conn 的接收缓冲', '每个 client 自己的 buffer[256]'),
        ('Linux 对应', 'sk->sk_wq->wait；sock_def_readable 叫醒', '每个 client 一条 client->wait；evdev_pass_values 叫醒'),
    ]
    yt = y5 + 56 + 36
    rh = 24
    s.text(40, yt, '逐项对比', size=16, bold=True)
    yt += 12
    cols = [40, 200, 780, 1360]
    s.rect(40, yt, 1320, rh, GRAYF, '#d0d7de', rx=0)
    for x, t, c in zip(cols, ['', 'tcp_pollwq[i]', 'dev->pollwq'], [INK, BLUE, GREEN]):
        s.text(x + 8, yt + 17, t, size=12.5, bold=True, fill=c, mono=bool(t))
    for k, (a, b, c) in enumerate(rows):
        yy = yt + rh * (k + 1)
        s.rect(40, yy, 1320, rh, '#fbfcfd' if k % 2 == 0 else '#fff', '#d0d7de',
               rx=0)
        s.text(48, yy + 17, a, size=12.5, bold=True)
        s.text(208, yy + 17, b, size=12)
        s.text(788, yy + 17, c, size=12, fill=RED if k in (1, 2, 8) else INK)
    for x in cols[1:3]:
        s.line(x, yt, x, yt + rh * (len(rows) + 1), '#d0d7de', sw=1)
    yb = yt + rh * (len(rows) + 1) + 34

    s.rect(40, yb - 22, 1320, 64, PURF, PUR, rx=6)
    s.text(56, yb, 'xv6 全部 5 条 pollwq，规律相同：队列挂在 fd 所代表的对象上', size=13.5,
           bold=True)
    s.text(56, yb + 24, 'tcp_pollwq[i]（一条连接）· dev->pollwq（一个输入设备）· '
           'pi->pollwq（一个管道，两端共用）· pty 的 pollwq（一对 pty）· '
           'ep->pollwq（一个 epoll 实例，epfd 被 poll 时用）', size=12.5)
    s.text(W / 2, yb + 70, '生成：tools/pollwq_compare_figure.py', size=11.5,
           fill=GRAY, anchor='middle')
    return s.render(int(yb + 86))


if __name__ == '__main__':
    with open(OUT, 'w') as f:
        f.write(figure())
    print(OUT)
