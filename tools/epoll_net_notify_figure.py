#!/usr/bin/env python3
"""Draw doc/readme/images/epoll-net-notify.svg: how a TCP packet ends up
waking the process asleep in epoll_wait, as a sequence diagram.  Lanes are
the process, the scheduler's process list, the epoll instance, the
connection's wait queue tcp_pollwq[i], the connection tcp_connections[i]
and the network kworker; arrows are coloured by whose context runs them.

Three phases: the process goes to sleep on the channel ep; the kworker's
tcp_rx -> tcp_wake_poll -> wake_up_poll -> ep_poll_callback ->
ep_queue_locked -> wakeup(ep) makes it runnable; the process wakes, asks
net_tcp_poll again and reports the event.  Below: why no wake-up is lost,
what the notification carries, and the Linux equivalent.

Run: python3 tools/epoll_net_notify_figure.py
"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from epoll_comm_figure import (  # noqa: E402
    Svg, wrap, W, BLUE, BLUEF, YEL, YELF, GRAY, GRAYF, PUR, PURF, RED, GREEN,
    LOCK, SLEEP)

OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'doc',
                   'readme', 'images', 'epoll-net-notify.svg')
INK = '#24292f'
REDF = '#ffebe9'
P, S, E, Q, C, K = range(6)
LANES = [
    ('进程 1', 'epollweb：epoll_wait', BLUE, BLUEF),
    ('调度器 / 进程表', 'p->state，p->chan', GRAY, GRAYF),
    ('epoll 实例 ep', 'ep->lock，rdllist', PUR, PURF),
    ('tcp_pollwq[i]', 'wq->lock，epitem.wait', RED, REDF),
    ('tcp_connections[i]', 'c->lock，rxlen', PUR, PURF),
    ('网络 kworker', '网卡中断排的工作', YEL, YELF),
]
LX0, LSTEP, LHW = 105, 150, 70
DX, DW = 945, 410             # description column


def lx(i):
    return LX0 + i * LSTEP


# (n, from, to, colour, code, explanation, state-note, dashed)
PHASES = [
    ('① 等待：epoll_wait 没有就绪项，进程 1 睡在通道 ep 上', [
        (1, P, E, BLUE, 'epollwait：mutex_lock(&ep->mtx)；nready == 0',
         'rdllist 是空的，没有可报的事件。', None, False),
        (2, P, E, BLUE, 'mutex_unlock(&ep->mtx)；acquire(&ep->lock)',
         '睡前放开 mtx，让 epoll_ctl / close 能进来。再查一次 nready，查和睡都在 ep->lock 下。',
         None, False),
        (3, P, S, BLUE, 'sleep(ep, &ep->lock)',
         'acquire(&p->lock) → release(&ep->lock) → p->chan = ep，p->state = SLEEPING → sched() 切走。',
         ('SLEEPING', 'chan = ep'), False),
    ]),
    ('② 通知：包到达，kworker 一路调用到 wakeup(ep)', [
        (4, K, K, YEL, '网卡中断 → schedule_work → dwc2_cdc_rx_work',
         '→ usbnet_rx → net_rx_dev → tcp_rx。跑在 system_wq kworker（Wi-Fi 是 brcmf0_wq），'
         '不是进程 1，也不是中断。', None, False),
        (5, K, C, YEL, 'tcp_rx：acquire(&c->lock)；rxlen += len',
         '数据进连接 i 的接收缓冲，之后就待在这里，等 read 来拿。', None, False),
        (6, C, Q, YEL, 'tcp_wake_poll(c) → wake_up_poll(&tcp_pollwq[i])',
         '下标 i = c - tcp_connections。持 wq->lock，遍历队列上每一项，调 e->func(e)。',
         None, False),
        (7, Q, E, RED, 'e->func = ep_poll_callback(e)',
         'it = e->private；ep = it->ep。挂上时就存好了，不查红黑树。', None, False),
        (8, E, E, YEL, 'acquire(&ep->lock)；ep_queue_locked(ep, it)',
         'it->rdllink 进 rdllist 尾，on_ready = 1，nready++；已在表上就不重复入队。',
         None, False),
        (9, E, S, RED, 'wakeup(ep)',
         '遍历进程链表 proc_head：对每个进程拿 p->lock，p->state == SLEEPING && p->chan == ep '
         '→ make_runnable(p)。', ('RUNNABLE', '进运行队列'), False),
        (10, E, E, YEL, 'wake_up_poll(&ep->pollwq)',
         '只有别的进程 poll(epfd) 时队列上才有项；没人就空跑一遍。', None, True),
        (11, K, K, YEL, '依次放开 ep->lock、wq->lock、c->lock',
         'kworker 接着处理下一个包。它不等进程 1，也不把数据交给它。', None, False),
    ]),
    ('③ 醒来：进程 1 自己去问、自己去拿', [
        (12, S, P, GRAY, 'scheduler 选中进程 1 → swtch → sched() 返回',
         '可能在另一个 CPU 上；make_runnable 里的 resched_hint 让它尽快被调度。',
         ('RUNNING', ''), False),
        (13, P, P, BLUE, 'sleep 收尾：p->chan = 0；放开 p->lock',
         '再 acquire(&ep->lock)：从 sleep 返回时又拿着 ep->lock。', None, False),
        (14, P, E, BLUE, 'used、gen 没变；nready > 0 → 跳出；mutex_lock(&ep->mtx)',
         '叫醒也可能来自 kill、超时或 close(epfd)，所以醒来要重查条件。', None, False),
        (15, P, E, BLUE, '取 rdllist 头 → ep_unqueue_locked(ep, it)',
         '只看就绪表上的项，不扫描全部监视项。', None, False),
        (16, P, C, BLUE, 'filepoll(it->file, events, 0) → net_tcp_poll',
         'pt = 0：只问不挂。持 c->lock 看到 rxlen > 0 → 返回 EPOLLIN。', None, False),
        (17, P, P, BLUE, 'out[0] = {EPOLLIN, data}；放回 rdllist；copyout；返回 1',
         '没设 EPOLLET，所以放回表尾（水平触发），下次 epoll_wait 还会再问一次。',
         None, False),
        (18, P, C, BLUE, '用户态 read(cfd) → net_tcp_read',
         '数据到这里才离开内核；读完再 tcp_wake_poll 一次。', None, False),
    ]),
]


def step(s, y, st):
    n, a, b, c, code, expl, state, dash = st
    el = wrap(expl, 12, DW - 30) if expl else []
    h = 22 + 17 * len(el) + 12
    if state:
        h = max(h, 62)
    ay = y + 16
    mark = {BLUE: 'ab', YEL: 'ay', RED: 'ar', GRAY: 'agr'}[c]
    if a == b:
        s.rect(lx(a) - 7, y + 4, 14, 24, c, c, rx=2)
        s.text(lx(a) + 12, ay + 4, str(n), size=11, fill=c, bold=True)
    else:
        x1, x2 = lx(a), lx(b)
        x2 += -9 if x2 > x1 else 9
        s.line(x1, ay, x2, ay, c, mark, sw=2.4 if c == RED else 1.8,
               dash='5 4' if dash else None)
        s.text((x1 + x2) / 2, ay - 5, str(n), size=11, fill=c, bold=True,
               anchor='middle')
    if state:
        t1, t2 = state
        s.rect(lx(S) - 62, y + 26, 124, 32, '#fff', GRAY, rx=4)
        s.text(lx(S), y + 40, '进程 1：' + t1, size=11, bold=True, anchor='middle',
               fill=RED if t1 == 'SLEEPING' else (GREEN if t1 != 'RUNNABLE' else YEL))
        if t2:
            s.text(lx(S), y + 53, t2, size=10.5, fill=GRAY, anchor='middle')
    # description
    s.add(f'<circle cx="{DX - 12}" cy="{y + 12}" r="10" fill="{c}"/>')
    s.text(DX - 12, y + 16, str(n), size=10.5, fill='#fff', bold=True,
           anchor='middle')
    s.text(DX + 4, y + 16, code, size=11.5, fill=c if c != YEL else '#7d4e00',
           bold=True, mono=True)
    for i, t in enumerate(el):
        s.text(DX + 4, y + 34 + i * 17, t, size=12)
    s.line(30, y + h, W - 30, y + h, '#eaeef2', sw=1)
    return y + h


def bottom(s, y):
    cw, gap = 430, 15
    boxes = [
        ('为什么不会丢通知（xv6 用锁，不用等待队列）', RED, [
            '进程 1 查 nready 和调 sleep 都持 ep->lock；sleep 先拿 p->lock，再放 ep->lock。',
            '回调要入队必须拿 ep->lock；wakeup 要改进程状态必须拿 p->lock。',
            '回调早于进程 1 查 nready → 看到 nready > 0，不睡。',
            '回调晚于它 → 要等 sleep 放开 ep->lock 才进得来，那时进程 1 已是 SLEEPING，'
            'wakeup 一定找得到。']),
        ('通知里带了什么', BLUE, [
            '只带“这个 epitem 可能就绪”：它被挂进了 rdllist。',
            '没有数据，也没有事件掩码：xv6 的 wake_up_poll 不带 key。',
            '数据一直在 tcp_connections[i] 的接收缓冲里；epoll_wait 再问 net_tcp_poll 确认，'
            '用户 read 才拿走。',
            '所以 kworker 只负责“叫”，进程 1 负责“问”和“拿”。']),
        ('和 Linux 对比', GREEN, [
            'Linux：epoll_wait 的进程挂在 ep->wq 等待队列上（ep_autoremove_wake_function，'
            '独占）；回调 wake_up(&ep->wq) 只叫醒这条队列上的项。',
            'xv6：sleep(ep) 只是在进程上记 chan = ep；wakeup(ep) 扫描整个进程链表找它。',
            'Linux 的 wake_up 带 key，回调先比掩码再入队；xv6 一律入队，epoll_wait 再问时过滤。']),
    ]
    hmax = 0
    rendered = []
    for t, c, pts in boxes:
        ls = []
        for p in pts:
            ws = wrap(p, 12, cw - 44)
            ls.append(ws)
        h = 44 + sum(len(w) for w in ls) * 18 + len(ls) * 6 + 6
        hmax = max(hmax, h)
        rendered.append((t, c, ls))
    for k, (t, c, ls) in enumerate(rendered):
        x = 40 + k * (cw + gap)
        s.rect(x, y, cw, hmax, '#fff', c, sw=2, rx=8)
        s.text(x + 14, y + 24, t, size=14, bold=True, fill=c)
        yy = y + 48
        for ws in ls:
            s.text(x + 16, yy, '•', size=12, fill=c)
            for w in ws:
                s.text(x + 28, yy, w, size=12)
                yy += 18
            yy += 6
    return y + hmax


def figure():
    s = Svg()
    s.text(W / 2, 30, '网络 epoll 怎样通知等待的进程：包到达 → kworker → tcp_pollwq[i] → '
           'ep_poll_callback → wakeup(ep) → 进程 1 醒来自己去问', size=19, bold=True,
           anchor='middle')
    s.text(W / 2, 52, '纵向是时间；箭头颜色 = 在谁的上下文里执行：蓝 = 进程 1（系统调用），'
           '橙 = 网络 kworker，红 = kworker 里调到 epoll 的回调，灰 = 调度器', fill=GRAY,
           anchor='middle')
    top = 70
    for i, (t, sub, c, f) in enumerate(LANES):
        s.rect(lx(i) - LHW, top, LHW * 2, 52, f, c, sw=2, rx=6)
        s.text(lx(i), top + 22, t, size=13, bold=True, anchor='middle')
        s.text(lx(i), top + 41, sub, size=11, fill=GRAY, anchor='middle')
    s.rect(DX - 12, top, W - 40 - (DX - 12), 52, GRAYF, '#d0d7de', rx=6)
    s.text(DX + 2, top + 22, '每一步做什么', size=13, bold=True)
    s.text(DX + 2, top + 41, '代码（kernel/fs/epoll.c、net.c、core/proc.c）与说明',
           size=11, fill=GRAY)
    y = top + 64
    y0 = y
    marks = []
    for title, steps in PHASES:
        s.rect(30, y, W - 60, 28, '#f6f8fa', '#d0d7de', rx=4)
        s.text(44, y + 19, title, size=13.5, bold=True)
        marks.append(y)
        y += 34
        for st in steps:
            y = step(s, y, st)
        y += 8
    # lifelines underneath everything: insert at the start of the drawing
    life = [f'<line x1="{lx(i)}" y1="{top + 52}" x2="{lx(i)}" y2="{y}" '
            f'stroke="{LANES[i][2]}" stroke-width="1" stroke-dasharray="3 4" '
            f'opacity="0.6"/>' for i in range(6)]
    s.parts[0:0] = life
    y = bottom(s, y + 16)
    s.text(W / 2, y + 26, '源码：kernel/fs/epoll.c（epollwait :509，ep_poll_callback :161，'
           'ep_queue_locked :134）· kernel/net/net.c（tcp_wake_poll :120，net_tcp_poll :1490）'
           '· kernel/core/proc.c（sleep :1946，wakeup :1977）；生成：tools/epoll_net_notify_figure.py',
           size=11, fill=GRAY, anchor='middle')
    return s.render(int(y + 44))


if __name__ == '__main__':
    with open(OUT, 'w') as f:
        f.write(figure())
    print(OUT)
