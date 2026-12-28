#!/usr/bin/env python3
"""Draw doc/readme/images/epoll-comm-steps.svg: the xv6 epoll as a
communication figure, in the style of the MT7601U one.  The top half puts
every context that runs epoll.c code in a box (the user process, the
network kworkers, the timer interrupt, another process that polls the epoll
descriptor) around the data they share (the epoll instance, its epitems,
one TCP connection and its wait queue), and numbers the messages 0-11
between them.  The bottom half explains each message: its call chain,
indented by depth, the locks it takes and the structures it touches.

epoll has no thread of its own: each function runs in its caller's
context, which is what the figure is meant to show.

Run: python3 tools/epoll_comm_figure.py
"""

import os
import re

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, '..', 'doc', 'readme', 'images',
                   'epoll-comm-steps.svg')

W = 1400
BLUE, BLUEF = '#0969da', '#ddf4ff'
YEL, YELF = '#9a6700', '#fff8c5'
GRAY, GRAYF = '#57606a', '#f6f8fa'
PUR, PURF = '#8250df', '#fbefff'
RED = '#cf222e'
GREEN = '#1a7f37'
ORANGE = '#bc4c00'
FONT = 'WenQuanYi Zen Hei, PingFang SC, Noto Sans CJK SC, sans-serif'
MONO = 'Menlo, SFMono-Regular, Consolas, monospace'
LOCK, SLEEP = '\U0001F512', '\U0001F4A4'


def esc(t):
    return t.replace('&', '&amp;').replace('<', '&lt;').replace('>', '&gt;')


def width(t, size, mono=False):
    w = 0.0
    for ch in t:
        if ord(ch) >= 0x2e80:
            w += size
        else:
            w += size * (0.6 if mono else 0.56)
    return w


NOSTART = '，。、；：）)」'


def wrap(t, size, maxw):
    """Break at CJK characters or spaces, never inside a Latin word, and
    never put closing punctuation at the start of a line."""
    toks = re.findall(r'[\x21-\x7e]+|\s|.', t)
    lines, cur = [], ''
    for tok in toks:
        if width(cur + tok, size) > maxw and cur.strip() and \
                tok[0] not in NOSTART:
            lines.append(cur.rstrip())
            cur = tok.lstrip()
        else:
            cur += tok
    if cur:
        lines.append(cur)
    return lines


class Svg:
    def __init__(self):
        self.parts = []

    def add(self, s):
        self.parts.append(s)

    def text(self, x, y, t, size=13, fill='#24292f', bold=False,
             anchor='start', mono=False):
        a = ' font-weight="bold"' if bold else ''
        a += f' text-anchor="{anchor}"' if anchor != 'start' else ''
        a += f' font-family="{MONO}"' if mono else ''
        self.add(f'<text x="{x:.0f}" y="{y:.0f}" font-size="{size}" '
                 f'fill="{fill}"{a}>{esc(t)}</text>')

    def rect(self, x, y, w, h, fill, stroke, sw=1, rx=8, dash=None):
        d = f' stroke-dasharray="{dash}"' if dash else ''
        self.add(f'<rect x="{x:.0f}" y="{y:.0f}" width="{w:.0f}" '
                 f'height="{h:.0f}" rx="{rx}" fill="{fill}" stroke="{stroke}" '
                 f'stroke-width="{sw}"{d}/>')

    def line(self, x1, y1, x2, y2, color, mark=None, sw=2, dash=None):
        d = f' stroke-dasharray="{dash}"' if dash else ''
        m = f' marker-end="url(#{mark})"' if mark else ''
        self.add(f'<line x1="{x1:.0f}" y1="{y1:.0f}" x2="{x2:.0f}" '
                 f'y2="{y2:.0f}" stroke="{color}" stroke-width="{sw}"{d}{m}/>')

    def path(self, d, color, sw=1, dash=None, fill='none'):
        dd = f' stroke-dasharray="{dash}"' if dash else ''
        self.add(f'<path d="{d}" fill="{fill}" stroke="{color}" '
                 f'stroke-width="{sw}"{dd}/>')

    def render(self, h):
        marks = ''.join(
            f'<marker id="{i}" viewBox="0 0 10 10" refX="9" refY="5" '
            f'markerWidth="8" markerHeight="8" orient="auto">'
            f'<path d="M0,0L10,5L0,10z" fill="{c}"/></marker>'
            for i, c in (('a', '#333'), ('ab', BLUE), ('ar', RED),
                         ('ag', GREEN), ('ay', YEL), ('ap', PUR),
                         ('agr', GRAY)))
        return (f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" '
                f'height="{h}" viewBox="0 0 {W} {h}" font-family="{FONT}" '
                f'font-size="13">\n<defs>{marks}</defs>\n'
                f'<rect width="{W}" height="{h}" fill="#fff"/>\n'
                + '\n'.join(self.parts) + '\n</svg>\n')


def box(s, x, y, w, h, title, lines, kind, dash=None):
    stroke, fill = {'proc': (BLUE, BLUEF), 'irq': (YEL, YELF),
                    'hw': (GRAY, GRAYF), 'data': (PUR, PURF)}[kind]
    s.rect(x, y, w, h, fill, stroke, sw=2, dash=dash)
    s.text(x + w / 2, y + 24, title, size=15, bold=True, anchor='middle')
    for i, ln in enumerate(lines):
        t, c = (ln, '#24292f') if isinstance(ln, str) else ln
        s.text(x + 15, y + 48 + i * 20, t, size=12.5, fill=c)


def sub(s, x, y, w, h, title, lines):
    s.rect(x, y, w, h, '#fff', PUR, rx=6)
    s.text(x + 10, y + 19, title, size=12.5, bold=True)
    for i, ln in enumerate(lines):
        t, c = (ln, '#24292f') if isinstance(ln, str) else ln
        s.text(x + 10, y + 39 + i * 18, t, size=12, fill=c)


def label(s, x, y, t, color, anchor='start'):
    s.text(x, y, t, size=11.5, fill=color, anchor=anchor)


# ---------------------------------------------------------------------------
# Top half: who talks to whom

def overview(s):
    s.text(W / 2, 30, 'xv6 epoll 通信图：谁在什么上下文里调用 epoll.c，'
           '0–11 号消息，每条路径上的锁', size=20, bold=True, anchor='middle')
    s.text(W / 2, 52, f'蓝框 = 进程（用户进程 / kworker 线程），黄框 = 中断上下文，'
           f'紫框 = 内核数据（没有自己的线程），灰框 = 硬件；'
           f'{LOCK} = 自旋锁（持有期间关中断），{SLEEP} = 睡眠锁',
           fill=GRAY, anchor='middle')

    # left column
    box(s, 40, 90, 260, 210, '进程 1：用户进程 epollweb', [
        'epfd = epoll_create()',
        'epoll_ctl(epfd, ADD, fd, &ev)',
        'epoll_wait(epfd, evs, 64, -1)',
        'listen / connect / accept',
        'close(cfd)、close(epfd)',
        ('epoll.c 的函数就在它的系统调用里跑', GRAY),
        ('7 条消息从这里发出', GRAY)], 'proc')
    box(s, 40, 335, 260, 75, '启动：main → fileinit', [
        ('单核初始化，只跑一次', GRAY)], 'proc', dash='6 4')
    box(s, 40, 445, 260, 115, '进程 2：另一个进程 poll(epfd)', [
        'sys_poll → epoll_file_poll',
        '把自己的 entry 挂到 ep->pollwq',
        ('睡在自己的 pwq 上，不睡在 ep 上', GRAY)], 'proc', dash='6 4')

    # the epoll instance
    x0, w0 = 450, 410
    s.rect(x0, 90, w0, 470, PURF, PUR, sw=2)
    s.text(x0 + w0 / 2, 114, 'epoll 实例 epolls[i]（kernel/fs/epoll.c）',
           size=15, bold=True, anchor='middle')
    s.text(x0 + w0 / 2, 134, '没有自己的线程：每个函数都跑在调用者的上下文里',
           size=12, fill=RED, bold=True, anchor='middle')
    sub(s, x0 + 15, 146, w0 - 30, 122, 'struct epoll（静态数组，共 16 个）', [
        f'{SLEEP} mtx：保护红黑树和 epitem 的生命周期',
        f'{LOCK} lock：rdllist / nready / used，也是 sleep 用的锁',
        'rbr 红黑树（按 file 地址、fd 排序）  nitems',
        'rdllist 就绪表  nready  timed_waiters  gen',
        ('pollwq：只在别人 poll(epfd) 时用', GRAY)])
    sub(s, x0 + 15, 280, w0 - 30, 122, 'struct epitem（kmalloc，每个监视项一个）', [
        ('① rbn → ep->rbr', '#24292f'),
        ('② wait → 文件的等待队列，func = ep_poll_callback', RED),
        ('③ rdllink → ep->rdllist（on_ready 时）', '#24292f'),
        'hnext → ep_file_hash；file 指针，不持引用',
        ('ep → 所属实例；fd、events、data', GRAY)])
    sub(s, x0 + 15, 414, w0 - 30, 66, f'全局：ep_file_hash[64]  {LOCK} ep_file_lock', [
        'close(fd) 时按 file 地址反查是哪个实例在监视它',
        f'{LOCK} epoll_table_lock：分配 epolls[] 的槽'])
    s.text(x0 + 15, 504, 'epoll_wait 的进程：sleep(ep, &ep->lock)，', size=12,
           fill=GRAY)
    s.text(x0 + 15, 522, '睡在通道 ep 上，不是等待队列（Linux 是 ep->wq）',
           size=12, fill=GRAY)
    s.text(x0 + 15, 544, 'epitem 在内核堆，struct epoll 在 .bss，两者都不属于任何进程',
           size=12, fill=GRAY)

    # right column
    xr, wr = 1040, 320
    box(s, xr, 90, wr, 85, '中断上下文：定时器 clockintr', [
        'ticks++ → epoll_timer_tick()',
        ('每 tick（100 ms）一次', GRAY)], 'irq')
    box(s, xr, 205, wr, 165, 'net.c：连接 i（内核数据）', [
        f'tcp_connections[i]  {LOCK} c->lock',
        '  rxlen / state / aq_count / txq_len',
        f'tcp_pollwq[i]  {LOCK} wq->lock',
        ('  链着 epitem.wait、poll() 的 entry', RED),
        ('NTCP = 48：一个连接一个队列', GRAY),
        ('队列放在 tcp_connections[] 旁边', GRAY)], 'data')
    box(s, xr, 420, wr, 140, '进程 3：网络 kworker', [
        'system_wq：dwc2_cdc_rx_work → usbnet_rx',
        'brcmf0_wq：brcmf_napi_poll',
        '  → net_rx_dev → tcp_rx',
        'net_wq：net_tcp_tick（重传、超时）',
        ('accept/read/write/close 系统调用也会叫', GRAY)], 'proc')
    box(s, xr, 610, wr, 90, '网卡（硬件）', [
        'usb0 CDC-ECM（dwc2）', '板载 Wi-Fi（brcmfmac）'], 'hw')

    # left <-> epoll instance: the system calls
    xa, xb = 300, 450
    rows = [(112, '1: epoll_create', BLUE, 'ab', None, 1),
            (140, '2: epoll_ctl(ADD)', BLUE, 'ab', None, 1),
            (168, '3: epoll_wait 睡下', BLUE, 'ab', '5 4', 1),
            (196, '6: 醒来，返回事件', GREEN, 'ag', None, -1),
            (224, '8: listen / connect', BLUE, 'ab', None, 1),
            (252, '9: close(cfd)', BLUE, 'ab', None, 1),
            (280, '10: close(epfd)', BLUE, 'ab', None, 1)]
    for y, t, c, m, d, dirn in rows:
        if dirn > 0:
            s.line(xa, y, xb - 2, y, c, m, dash=d)
        else:
            s.line(xb, y, xa + 2, y, c, m, dash=d)
        label(s, xa + (16 if dirn < 0 else 6), y - 5, t, c)
    s.line(xa, 372, xb - 2, 372, BLUE, 'ab', dash='5 4')
    label(s, xa + 6, 367, '0: epollinit', BLUE)
    s.line(xa, 478, xb - 2, 478, BLUE, 'ab', dash='5 4')
    label(s, xa + 6, 473, '11: poll(epfd)', BLUE)
    s.line(xb, 520, xa + 2, 520, PUR, 'ap', dash='5 4')
    label(s, xa + 16, 515, '11: pollwake 叫醒', PUR)

    # epoll instance <-> connection i
    xc, xd = 860, 1040
    s.line(xc, 232, xd - 2, 232, BLUE, 'ab')
    label(s, xc + 5, 227, '2: add_wait_queue', BLUE)
    s.line(xc, 262, xd - 2, 262, GREEN, 'ag', dash='5 4')
    label(s, xc + 5, 257, '6: filepoll(…, 0)', GREEN)
    s.line(xd, 302, xc + 2, 302, RED, 'ar', sw=3)
    label(s, xc + 16, 295, '5: ep_poll_callback', RED)
    s.line(xc, 340, xd - 2, 340, GRAY, 'agr')
    label(s, xc + 5, 335, '9: remove_wait_queue', GRAY)
    s.line(xc, 366, xd - 2, 366, BLUE, 'ab', dash='5 4')
    label(s, xc + 5, 361, '8: ep_attach 补挂', BLUE)
    s.line(xd, 132, xc + 2, 132, YEL, 'ay')
    label(s, xc + 16, 126, '7: wakeup(ep)', YEL)

    # right column, upward
    s.line(1200, 610, 1200, 562, GRAY, 'agr')
    label(s, 1210, 592, '4: IRQ → 排工作', GRAY)
    s.line(1200, 420, 1200, 372, RED, 'ar')
    label(s, 1210, 402, '4: tcp_wake_poll', RED)

    # the key path, under the diagram
    s.text(40, 600, '关键路径 4 → 5 → 6：包到达 → kworker 里 tcp_wake_poll → '
           'wake_up_poll 调 epitem.wait.func = ep_poll_callback', size=12.5,
           fill=RED, bold=True)
    s.text(40, 620, '→ epitem 进 rdllist、wakeup(ep) → 进程 1 醒来，只对 rdllist '
           '上的项再问一次 filepoll(…, 0)', size=12.5, fill=RED, bold=True)
    s.text(40, 642, '回调跑在 kworker 里，持着 c->lock 和 wq->lock，'
           '所以只能拿自旋锁 ep->lock，不能拿睡眠锁 ep->mtx', size=12,
           fill=GRAY)

    # lock summary
    y = 712
    s.rect(40, y, W - 80, 228, GRAYF, '#8c959f', rx=6)
    s.text(60, y + 26, '这些路径上的锁（epoll 自己 4 把，外面 4 把）', size=15,
           bold=True)
    rows = [
        [(f'{SLEEP} ep->mtx（"epoll mtx"，睡眠锁，每个实例一把）：', '#24292f', True),
         ('保护红黑树和 epitem 的生命周期。ctl / wait / close / listen 都先拿它；'
          'epoll_wait 睡前放开。', '#24292f', False)],
        [(f'{LOCK} ep->lock（"epoll"）：', '#24292f', True),
         ('rdllist、nready、used、timed_waiters；也是 sleep(ep, &ep->lock) 的锁。'
          '回调和定时器只拿它。', '#24292f', False)],
        [(f'{LOCK} ep_file_lock（"epoll files"）：', '#24292f', True),
         ('全局文件哈希和 ep_total_items。  ', '#24292f', False),
         (f'{LOCK} epoll_table_lock（"epoll table"）：', '#24292f', True),
         ('分配 epolls[] 的槽。', '#24292f', False)],
        [('外面的：', '#24292f', True),
         (f'{LOCK} wq->lock（"wait queue"，每个 tcp_pollwq[i] 一把）  '
          f'{LOCK} c->lock（"tcp conn"）  {LOCK} ftable.lock  '
          f'{LOCK} tickslock', '#24292f', False)],
    ]
    for i, parts in enumerate(rows):
        x = 60
        for t, c, b in parts:
            s.text(x, y + 52 + i * 22, t, size=12.5, fill=c, bold=b)
            x += width(t, 12.5) * (0.97 if b else 1) + 8
    s.text(60, y + 150, '锁的顺序', size=13, bold=True)
    s.text(140, y + 150, 'ep->mtx → c->lock → wq->lock → ep->lock → ep->pollwq.lock；'
           'ep->mtx → ep_file_lock；ep_remove 里几把锁先后拿，不嵌套。', size=12.5,
           fill=RED)
    s.text(60, y + 176, '上下文', size=13, bold=True)
    s.text(140, y + 176, 'epoll.c 跑在 4 种上下文里：① 进程 1 的系统调用（1 2 3 6 8 9 10）'
           '② 网络 kworker（4 5）③ 定时器中断（7）④ 进程 2 的 poll（11）；'
           '0 只在启动时跑一次。', size=12.5)
    s.text(140, y + 200, '它没有自己的 kthread，也不轮询：不调用就不运行，'
           '事件全靠驱动的 wake_up_poll 回调进来。', size=12.5, fill=GRAY)
    return y + 228


# ---------------------------------------------------------------------------
# When the driver's .poll runs

def poll_panel(s, py):
    """Who calls f_op->poll, with which poll_table, and what poll_wait then
    does; and the other direction, where the driver wakes the queue without
    calling .poll at all."""
    PH = 470
    s.rect(40, py, W - 80, PH, '#fff', '#8c959f', rx=6)
    s.text(60, py + 28, '.poll 的调用时机：只有 filepoll() 调 f_op->poll，'
           '一共 3 个调用者、4 种情况；事件到来时驱动不调 .poll', size=15,
           bold=True)
    s.text(60, py + 48, '“问”的方向（左 → 右）：谁调 .poll，传什么 pt；'
           '“推”的方向（右下）：驱动改完状态只 wake_up_poll，叫醒的一方再回头调 .poll',
           size=12, fill=GRAY)

    # the four cases
    cases = [
        ('A  sys_poll 第一轮', 'poll.c:235，每次调用 poll()', 'pt->qproc = __pollwait', BLUE, 'ab'),
        ('B  sys_poll 被叫醒后的各轮', 'poll.c:239 把 pt 清成 0；所有 fd 重问', 'pt = 0', GRAY, 'agr'),
        ('C  ep_attach', 'epoll_ctl(ADD)；listen/connect 时 eventpoll_attach',
         'pt->qproc = ep_ptable_queue_proc', RED, 'ar'),
        ('D  epollwait', 'epoll.c:551，只问 rdllist 上的项', 'pt = 0', GREEN, 'ag'),
    ]
    fx, fy = 470, py + 76                    # filepoll box
    for k, (t, w, ptv, c, m) in enumerate(cases):
        y = py + 70 + k * 82
        s.rect(60, y, 330, 68, '#fff', c, sw=2, rx=6)
        s.text(74, y + 20, t, size=13, bold=True)
        s.text(74, y + 39, w, size=11.5, fill=GRAY)
        s.text(74, y + 58, ptv, size=12, fill=c, bold=True, mono=True)
        s.line(390, y + 34, fx - 2, fy + 18 + k * 7, c, m, sw=1.6,
               dash='5 4' if ptv == 'pt = 0' else None)

    # the chain into the driver
    s.rect(fx, fy, 300, 58, BLUEF, BLUE, rx=6)
    s.text(fx + 12, fy + 22, 'filepoll(f, events, pt)', size=12.5, bold=True,
           mono=True)
    s.text(fx + 12, fy + 44, 'file.c:314 → f->f_op->poll', size=11.5, fill=GRAY)
    s.line(fx + 150, fy + 58, fx + 150, fy + 84, '#333', 'a')
    s.rect(fx, fy + 86, 300, 58, BLUEF, BLUE, rx=6)
    s.text(fx + 12, fy + 108, 'socket_poll', size=12.5, bold=True, mono=True)
    s.text(fx + 110, fy + 108, 'sysfile.c:78，socket 的 .poll', size=11.5,
           fill=GRAY)
    s.text(fx + 12, fy + 130, 'f->socket < 0 → return 0：没调 poll_wait',
           size=11.5, fill=RED)
    s.line(fx + 150, fy + 144, fx + 150, fy + 170, '#333', 'a')
    s.rect(fx, fy + 172, 300, 104, PURF, PUR, sw=2, rx=6)
    s.text(fx + 12, fy + 194, 'net_tcp_poll', size=12.5, bold=True, mono=True)
    s.text(fx + 116, fy + 194, 'net.c:1490，持 c->lock', size=11.5, fill=GRAY)
    s.text(fx + 12, fy + 218, '① poll_wait(f, &tcp_pollwq[i], pt)', size=12,
           fill=RED, bold=True, mono=True)
    s.text(fx + 30, fy + 236, '交出自己的队列，挂不挂、挂什么看 pt', size=11.5,
           fill=GRAY)
    s.text(fx + 12, fy + 258, '② 看 aq_count / rxlen / state', size=12,
           mono=True)
    s.text(fx + 30, fy + 274, '→ 返回 1 | 4 | 8（IN / OUT / 出错）', size=11.5,
           fill=GRAY)

    # what poll_wait does, by pt
    bx = 850
    outs = [
        ('__pollwait', '挂一个 pollwake 项（poll 的栈上数组）',
         'poll() 返回前全部摘掉；下次再挂', BLUE, 'ab'),
        ('ep_ptable_queue_proc', '挂 epitem.wait，func = ep_poll_callback',
         '只挂一次（wait.head 判重），DEL / close 才摘', RED, 'ar'),
        ('pt = 0', '什么都不做，只回答状态',
         'B、D：被叫醒后回头来问', GREEN, 'ag'),
    ]
    for k, (t, a, b, c, m) in enumerate(outs):
        y = py + 70 + k * 92
        s.rect(bx, y, 300, 72, '#fff', c, sw=2, rx=6)
        s.text(bx + 12, y + 21, t, size=12.5, bold=True, mono=True, fill=c)
        s.text(bx + 12, y + 42, a, size=11.5)
        s.text(bx + 12, y + 60, b, size=11.5, fill=GRAY)
        s.line(fx + 300, fy + 214, bx - 2, y + 36, c, m, sw=1.6,
               dash='5 4' if k == 2 else None)

    # the queue, and the push side
    qx = 1190
    s.rect(qx, py + 70, 170, 164, PURF, PUR, sw=2, rx=6)
    s.text(qx + 85, py + 92, 'tcp_pollwq[i]', size=13, bold=True, mono=True,
           anchor='middle')
    s.text(qx + 12, py + 114, f'{LOCK} wq->lock', size=11.5)
    s.text(qx + 12, py + 136, '链着：', size=11.5, fill=GRAY)
    s.text(qx + 12, py + 156, 'pollwake 项（A 挂）', size=11.5, fill=BLUE)
    s.text(qx + 12, py + 176, 'epitem.wait（C 挂）', size=11.5, fill=RED)
    s.text(qx + 12, py + 200, '一个连接一条', size=11.5, fill=GRAY)
    s.text(qx + 12, py + 218, 'NTCP = 48', size=11.5, fill=GRAY)
    s.line(bx + 300, py + 106, qx - 2, py + 130, BLUE, 'ab', sw=1.6)
    s.line(bx + 300, py + 198, qx - 2, py + 170, RED, 'ar', sw=1.6)

    s.rect(qx, py + 266, 170, 128, YELF, YEL, sw=2, rx=6)
    s.text(qx + 85, py + 288, '推：驱动这边', size=13, bold=True, anchor='middle')
    for k, t in enumerate(['tcp_rx 等 14 处', '改 rxlen / state 后', 'tcp_wake_poll(c)',
                           '→ wake_up_poll', '→ 每项 e->func(e)']):
        s.text(qx + 12, py + 310 + k * 17, t, size=11.5,
               mono=k in (2,), fill='#24292f')
    s.line(qx + 85, py + 266, qx + 85, py + 236, YEL, 'ay', sw=2)
    s.text(qx + 93, py + 256, '不调 .poll', size=11.5, fill=RED, bold=True)

    # notes
    ny = py + 410
    s.text(60, ny, '一句话：.poll 是“被问”的接口，顺带把问的人挂到队列上（A、C）；'
           'wake_up_poll 是“推”的接口，只叫醒，不传数据，也不调 .poll。'
           'epoll_ctl(MOD / DEL) 不调 .poll。', size=12.5, bold=True)
    s.text(60, ny + 22, 'Linux 按键驱动的时机相同：ep_insert → ep_item_poll（带 qproc，'
           '= C）；do_poll 第一轮带 _qproc、之后清 NULL（= A、B）；ep_send_events '
           '用 NULL（= D）；中断 → 去抖定时器 → wake_up 也不调 .poll。', size=12,
           fill=GRAY)
    s.text(60, ny + 42, '唯一的不同在 socket：listen / connect 之前还没有连接，'
           'socket_poll 不调 poll_wait，C 什么也没挂上，要等 eventpoll_attach '
           '再调一次 .poll 补挂（步骤 8）；按键驱动从 probe 起就有 k->wq。',
           size=12, fill=GRAY)
    return py + PH


# ---------------------------------------------------------------------------
# Bottom half: one card per message

STEPS = [
    dict(n=0, title='启动：建好 16 个空实例', route='启动（main，单核）→ epolls[16]',
         locks='锁：只做 initlock，不拿锁',
         desc='epolls[] 是 .bss 里的静态数组；启动时给每个实例初始化两把锁和一个等待队列头。'
              '之后 epoll_create 只是在这 16 个里找一个空槽，不再分配 struct epoll。',
         tree=[(0, 'main', 'kernel/init/main.c'),
               (1, 'fileinit()', 'file.c:70'),
               (2, 'epollinit()', 'epoll.c:321'),
               (3, 'initlock(&epoll_table_lock) / initlock(&ep_file_lock)', ''),
               (3, 'for i in 0..NEPOLL-1:', 'NEPOLL = 16'),
               (4, 'initlock(&ep->lock, "epoll")', '自旋锁'),
               (4, 'init_waitqueue_head(&ep->pollwq)', '给 poll(epfd) 用'),
               (4, 'mutex_init(&ep->mtx, "epoll mtx")', '睡眠锁')]),
    dict(n=1, title='epoll_create：占一个静态槽，配一个 file',
         route='用户进程 → epolls[i]',
         locks=f'锁：epoll_table_lock · ep->lock · ftable.lock',
         desc='epollalloc 持 epoll_table_lock，逐个看 used；找到空槽后清空树和就绪表，gen 加 1'
              '（让还睡在旧实例上的 epoll_wait 知道换了主人）。file 的 f_op 换成 epoll_file_ops，'
              '于是 epfd 自己也能被 poll，也能在 close 时收尾。',
         tree=[(0, 'epoll_create()', '用户进程'),
               (1, 'sys_epoll_create', 'sysfile.c:574'),
               (2, 'epollalloc()', 'epoll.c:333，持 epoll_table_lock'),
               (3, 'acquire(&ep->lock); if(!ep->used)', '逐个槽看'),
               (3, 'used = 1; gen++; rbr = RB_ROOT', ''),
               (3, 'list_init(&rdllist); nready = timed_waiters = 0', ''),
               (2, 'filealloc(); f->type = FD_EPOLL', 'ftable.lock'),
               (2, 'epollfile_setup(f, ep)', 'epoll.c:314'),
               (3, 'f->epoll = ep; f->f_op = &epoll_file_ops', '.poll / .release'),
               (2, 'fdalloc(f)', '返回 epfd')],
         data=[('struct epoll（epolls[i]，.bss）', [
             ('lock', 'spinlock', 110, '#ffebe9'), ('mtx', 'mutex', 110, '#fff8c5'),
             ('used', 'int', 60, '#f6f8fa'), ('gen', 'uint', 60, '#f6f8fa'),
             ('rbr', 'rb_root', 90, '#dafbe1'), ('nitems', 'int', 70, '#dafbe1'),
             ('rdllist', 'list_head', 100, '#ddf4ff'), ('nready', 'int', 70, '#ddf4ff'),
             ('timed_waiters', 'int', 110, '#f6f8fa'), ('pollwq', 'wait_queue_head', 140, '#fbefff')],
             [('used / gen', '槽是否占用；每次分配 gen + 1'),
              ('rbr / nitems', '红黑树：所有 epitem，按 (file, fd)'),
              ('rdllist / nready', '就绪表：可能有事件的 epitem'),
              ('timed_waiters', '带超时睡着的 epoll_wait 数'),
              ('pollwq', 'epfd 被 poll 时挂在这里（步骤 11）')])]),
    dict(n=2, title='epoll_ctl(ADD)：建 epitem，挂到四个地方',
         route='用户进程 → epoll 实例 → tcp_pollwq[i]',
         locks=f'锁：{SLEEP} ep->mtx · ep_file_lock · c->lock · wq->lock · ep->lock',
         desc='先在红黑树上查重，再 kmalloc 一个 epitem，依次挂上：① 红黑树、文件哈希、'
              '② 被监视文件的等待队列（通过它自己的 .poll 和 poll_wait 挂上）、③ 就绪表'
              '（先排一次，让下次 epoll_wait 看一眼当前状态）。挂 ② 时 epoll 并不认识 TCP，'
              '只是调用 filepoll，由 net_tcp_poll 告诉它队列在哪。',
         tree=[(0, 'sys_epoll_ctl', 'sysfile.c:596，copyin ev，fdget(fd)'),
               (1, 'epollctl(ep, ADD, fd, file, &ev)', 'epoll.c:434'),
               (2, 'mutex_lock(&ep->mtx)', f'{SLEEP} 整个 ctl 期间持有'),
               (2, 'ep_find(ep, file, fd)', ':218，ep_cmp 比 (file 地址, fd)'),
               (2, 'it = kmalloc(sizeof(struct epitem))', '内核堆'),
               (2, 'ep_rb_insert(ep, it)', '① rbn 进红黑树'),
               (2, 'file_link(it)', '持 ep_file_lock，挂文件哈希'),
               (2, 'ep_attach(it)', ':193，wait.func = ep_poll_callback'),
               (3, 'filepoll(file, events, &pq.pt)', 'file.c:314，pt.qproc 有值'),
               (4, 'socket_poll → net_tcp_poll', 'net.c:1490，持 c->lock'),
               (5, 'poll_wait(f, &tcp_pollwq[i], pt)', '驱动交出自己的队列'),
               (6, 'ep_ptable_queue_proc', 'epoll.c:177'),
               (7, 'add_wait_queue(wq, &it->wait)', '② 持 wq->lock 挂上')],
         tree2=[(2, 'ep_queue_locked(ep, it)', '③ 持 ep->lock，先排一次'),
                (2, 'mutex_unlock(&ep->mtx)', '')],
         data=[('struct epitem（kmalloc，内核堆）', [
             ('rbn ①', 'rb_node', 100, '#dafbe1'), ('rdllink ③', 'list_head', 100, '#ddf4ff'),
             ('on_ready', 'int', 70, '#ddf4ff'), ('hnext/hpprev', '哈希链', 110, '#f6f8fa'),
             ('wait ②', 'wait_queue_entry', 150, '#ffebe9'), ('ep', 'epoll*', 70, '#f6f8fa'),
             ('file', 'file*', 70, '#f6f8fa'), ('fd', 'int', 50, '#f6f8fa'),
             ('events', 'uint32', 70, '#fff8c5'), ('data', 'uint64', 70, '#fff8c5')],
             [('rbn', '① 挂在 ep->rbr；查找和去重'),
              ('wait', '② 挂在 tcp_pollwq[i]；func 回调'),
              ('rdllink', '③ 挂在 ep->rdllist；on_ready 标记'),
              ('hnext', '文件哈希；close 时反查实例'),
              ('file', '不持引用，靠 fileclose 回调清理'),
              ('events/data', '用户的 ev，原样还给用户')])]),
    dict(n=3, title='epoll_wait：没有就绪项，放开 mtx 睡下',
         route='用户进程 → sleep(ep)',
         locks=f'锁：{SLEEP} ep->mtx（睡前放开）· ep->lock',
         desc='rdllist 为空，又不是 timeout = 0，就睡。睡前先放开 ep->mtx，让别的线程的 epoll_ctl、'
              'close 能进来。xv6 的 epoll_wait 没有等待队列，sleep 的通道就是实例地址 ep；'
              '醒来后要重新检查 used 和 gen，实例可能已经被关掉或换了主人。',
         tree=[(0, 'sys_epoll_wait', 'sysfile.c:618'),
               (1, 'epollwait(ep, evs, 64, -1)', 'epoll.c:509'),
               (2, 'mutex_lock(&ep->mtx); gen = ep->gen', ''),
               (2, 'budget = nready = 0', '没有可取的'),
               (2, 'timeout == 0 ? return 0', '不等就直接返回'),
               (2, 'mutex_unlock(&ep->mtx)', '睡前放开'),
               (2, 'acquire(&ep->lock); timed_waiters++', '只在有超时时 ++'),
               (2, 'for(;;) 检查 used / gen / nready / killed / 超时', ''),
               (3, 'sleep(ep, &ep->lock)', '通道 = ep 的地址')],
         tip=['叫醒它的有三个地方：步骤 5 的 wakeup(ep)（有事件）、步骤 7 的定时器（超时）、'
              '步骤 10 的 epollclose（实例被关）。']),
    dict(n=4, title='包到达：kworker 改连接状态，叫等待队列',
         route='网卡 → 网络 kworker → tcp_connections[i] → tcp_pollwq[i]',
         locks='锁：c->lock',
         desc='网卡中断只把工作排进工作队列，协议栈在 kworker 线程里跑。tcp_rx 持 c->lock 改 '
              'rxlen / state / aq_count，凡是等待者可能关心的变化都调 tcp_wake_poll。net.c 里共有 '
              '14 处调用：tcp_rx 的各个分支、net_tcp_tick 的重传超时，以及 accept / read / write / '
              'close 系统调用本身。',
         tree=[(0, 'dwc2 IRQ → schedule_work(&cdc_rx_work)', 'dwc2.c:2174'),
               (1, 'dwc2_cdc_rx_work → dwc2_cdc_poll', 'system_wq 线程'),
               (2, 'usbnet_rx(packet, len)', 'usbnet.c:130'),
               (3, 'net_rx_dev(dev, packet, len)', 'net.c:1250'),
               (4, 'tcp_rx(dev, eth, ip, …)', 'net.c:603'),
               (5, 'acquire(&c->lock)', ''),
               (5, '改 c->rxlen / state / aq_count', ''),
               (5, 'tcp_wake_poll(c)', 'net.c:120 → 步骤 5'),
               (5, 'release(&c->lock)', '')],
         tip=['Wi-Fi 走 brcmf0_wq：brcmf_napi_poll → net_rx_dev → tcp_rx；'
              '重传走 net_wq：net_tcp_tick → tcp_wake_poll。']),
    dict(n=5, title='wake_up_poll → ep_poll_callback：驱动叫回 epoll',
         route='tcp_pollwq[i] → epoll 实例 → 叫醒进程 1',
         locks='锁：c->lock → wq->lock → ep->lock → ep->pollwq.lock',
         desc='wake_up_poll 不知道队列上是谁，只是挨个调用每一项的 func。epitem.wait 的 func 是 '
              'ep_poll_callback：它从 e->private 拿回 epitem，再从 it->ep 拿回实例，把 epitem '
              '放进就绪表尾部，然后 wakeup(ep)。整个过程不查红黑树。',
         tree=[(0, 'tcp_wake_poll(c)', 'net.c:120，kworker 里'),
               (1, 'wake_up_poll(&tcp_pollwq[i])', 'poll.c:62，持 wq->lock'),
               (2, 'for each e on wq: e->func(e)', '每一项都调'),
               (3, 'ep_poll_callback(e)', 'epoll.c:161'),
               (4, 'it = e->private; ep = it->ep', '不查树'),
               (4, 'acquire(&ep->lock)', '只能拿自旋锁'),
               (4, 'ep_queue_locked(ep, it)', 'epoll.c:134'),
               (5, 'list_add(&it->rdllink, rdllist 尾)', '已在表上就跳过'),
               (5, 'wakeup(ep)', '叫醒步骤 3 睡着的进程'),
               (5, 'wake_up_poll(&ep->pollwq)', '有人 poll(epfd) → 步骤 11'),
               (3, 'pollwake(e)', '若这一项是 poll() 的 entry')],
         data=[('struct wait_queue_entry（epitem 里的 wait 字段）', [
             ('func', '= ep_poll_callback', 190, '#ffebe9'),
             ('private', '= it（epitem）', 150, '#ddf4ff'),
             ('head', '= &tcp_pollwq[i]', 160, '#fbefff'),
             ('link', 'list_head', 120, '#f6f8fa')],
             [('func', 'wake_up_poll 调的就是它'),
              ('private', '回调里拿回 epitem，再到 ep'),
              ('head', '挂在哪条队列；0 = 没挂'),
              ('link', '链在 wq->list 上')])]),
    dict(n=6, title='epoll_wait 醒来：只对就绪项再问一次',
         route='epoll 实例 → 用户进程（并查询 tcp_connections[i]）',
         locks=f'锁：{SLEEP} ep->mtx · ep->lock · c->lock',
         desc='醒来后重新拿 mtx，确认实例没换主人。budget = nready：每个就绪项最多看一次。'
              '逐个从 rdllist 头取下，用 filepoll(…, 0) 问它现在的状态：pt = 0，所以 poll_wait '
              '什么都不做，不会重复挂队列。没设 EPOLLET 的项有事件就放回表尾，这就是水平触发。',
         tree=[(0, 'sleep(ep) 返回', 'nready > 0'),
               (1, 'release(&ep->lock); mutex_lock(&ep->mtx)', '检查 used / gen'),
               (1, 'budget = ep->nready', '每项最多看一次'),
               (1, 'it = rdllist 头; ep_unqueue_locked', 'epoll.c:146'),
               (1, 'filepoll(it->file, it->events, 0)', 'pt = 0：只问不挂'),
               (2, 'socket_poll → net_tcp_poll', '持 c->lock 读状态'),
               (1, 'out[nout++] = {current, it->data}', '有事件才记'),
               (1, 'nout == 16 ? copyout 一批', 'EP_BATCH = 16'),
               (1, '!(events & EPOLLET) ? ep_queue_locked', '放回表尾：水平触发'),
               (1, 'copyout 剩余; mutex_unlock; return total', '')],
         data=[('struct epoll_event（copyout 给用户，16 B）', [
             ('events', 'uint32', 130, '#fff8c5'), ('pad', 'uint32', 100, '#f6f8fa'),
             ('data', 'epoll_data_t（u64）', 260, '#ddf4ff')],
             [('events', 'net_tcp_poll 返回的位'),
              ('data', 'ADD 时用户给的 ev.data，原样')])]),
    dict(n=7, title='定时器：让带超时的 epoll_wait 醒来检查',
         route='定时器中断 → epoll 实例',
         locks='锁：tickslock · ep->lock',
         desc='带超时的 epoll_wait 也睡在 ep 上，没有自己的定时器。时钟中断每 tick 看一遍 16 个实例，'
              '对 timed_waiters 不为 0 的实例 wakeup(ep)；醒来的进程比较 ticks - start，'
              '到了就返回 0。超时按 100 ms 向上取整。',
         tree=[(0, 'clockintr()', 'trap.c:180，中断上下文'),
               (1, 'acquire(&tickslock); ticks++; wakeup(&ticks)', ''),
               (1, 'epoll_timer_tick()', 'epoll.c:492'),
               (2, 'for i in 0..15: timed_waiters == 0 ? 跳过', '不加锁偷看'),
               (2, 'acquire(&ep->lock); wakeup(ep)', ''),
               (1, 'poll_timer_tick()', 'poll() 的超时，另一套')]),
    dict(n=8, title='listen / connect：给早先加的 epitem 补挂队列',
         route='用户进程 → epoll 实例 → tcp_pollwq[i]',
         locks=f'锁：{SLEEP} ep->mtx（16 个依次）· c->lock · wq->lock · ep->lock',
         desc='socket 在 listen / connect 之前还没有连接，net_tcp_poll 没有队列可给，'
              '步骤 2 的 ep_attach 什么也没挂上。拿到连接后，eventpoll_attach 把所有监视这个 '
              'file 的 epitem 补挂上，并各排一次，防止中间已经就绪却没人叫。',
         tree=[(0, 'sys_listen / sys_connect', 'sysfile.c:410 / :429'),
               (1, 'net_tcp_listen / net_tcp_connect', '拿到 handle'),
               (1, 'f->socket = handle', ''),
               (1, 'eventpoll_attach(f)', 'epoll.c:410'),
               (2, 'for i in 0..15: mutex_lock(&ep->mtx)', ''),
               (3, 'rb_first … rb_next：it->file == f', '中序遍历'),
               (4, 'ep_attach(it)', '这次挂得上 ②'),
               (4, 'ep_queue_locked(ep, it)', '③ 排一次')]),
    dict(n=9, title='close(cfd)：拆掉监视它的 epitem',
         route='用户进程 → epoll 实例 → tcp_pollwq[i]',
         locks=f'锁：ftable.lock · ep_file_lock · {SLEEP} ep->mtx · wq->lock · ep->lock',
         desc='epoll 不持有 file 的引用，所以 file 的最后一个引用消失时，由 fileclose 回调 '
              'eventpoll_release，在 file 还完整时把它从每个实例里摘掉。先用文件哈希找到实例，'
              '再在该实例的树上按 file 地址查，ep_remove 把四处全拆掉再 kfree。',
         tree=[(0, 'close(cfd) → sys_close → fileclose(f)', 'file.c:107'),
               (1, '--f->ref == 0', 'ftable.lock'),
               (1, 'eventpoll_release(f)', 'epoll.c:378'),
               (2, 'ep_total_items == 0 ? return', '没人用 epoll：快速路径'),
               (2, 'ep_file_hash[file_bucket(f)] → ep', '持 ep_file_lock'),
               (2, 'mutex_lock(&ep->mtx)', ''),
               (2, 'ep_find_file(ep, f)', ':234，只比 file 地址'),
               (2, 'ep_remove(ep, it)', 'epoll.c:267'),
               (3, 'remove_wait_queue(&it->wait)', '摘 ②，之后不会再被回调'),
               (3, 'file_unlink(it)', '摘哈希'),
               (3, 'ep_unqueue_locked(ep, it)', '摘 ③'),
               (3, 'rb_erase(&it->rbn, &ep->rbr)', '摘 ①'),
               (3, 'kfree(it)', ''),
               (1, 'ff.f_op->release(&ff)', 'file.c:134，之后才拆 file')]),
    dict(n=10, title='close(epfd)：关掉整个实例',
         route='用户进程 → epoll 实例',
         locks=f'锁：{SLEEP} ep->mtx · ep->lock',
         desc='epfd 的 f_op->release 是 epoll_file_release。epollclose 把树上的 epitem 一个个 '
              'ep_remove，再把 used 清 0 并 wakeup(ep)：还睡在这个实例上的 epoll_wait 醒来，'
              '看到 used = 0 就返回 -1。',
         tree=[(0, 'fileclose(epfile)', 'file.c:107'),
               (1, 'eventpoll_release(epfile)', '没人监视 epfd，直接返回'),
               (1, 'f_op->release = epoll_file_release', 'epoll.c:303'),
               (2, 'epollclose(ep)', 'epoll.c:360'),
               (3, 'mutex_lock(&ep->mtx)', ''),
               (3, 'while(rbr.node) ep_remove(根)', '同步骤 9'),
               (3, 'acquire(&ep->lock); used = 0; wakeup(ep)', '睡着的 epoll_wait 返回 -1'),
               (3, 'mutex_unlock(&ep->mtx)', '')]),
    dict(n=11, title='另一个进程 poll(epfd)：epoll 自己也有等待队列',
         route='进程 2 → epoll 实例 → 进程 2',
         locks='锁：ep->lock · ep->pollwq.lock · pwq.lock',
         desc='epfd 也是文件，它的 .poll 是 epoll_file_poll：把调用者的 entry 挂到 ep->pollwq，'
              'nready > 0 就报 POLLIN。步骤 5 的 ep_queue_locked 最后会 wake_up_poll(&ep->pollwq)，'
              '把这个 poll 叫醒。ep_attach 不给 FD_EPOLL 的文件挂队列，所以两个 epoll 互相监视'
              '时不会互相无限叫醒。',
         tree=[(0, 'sys_poll', 'poll.c:180，pt.qproc = __pollwait'),
               (1, 'filepoll(epfile, POLLIN, &pt)', ''),
               (2, 'epoll_file_poll', 'epoll.c:289，持 ep->lock'),
               (3, 'poll_wait(f, &ep->pollwq, pt) → __pollwait', '挂上 pollwake'),
               (3, 'nready ? POLLIN : 0', ''),
               (1, 'sleep(&pwq, &pwq.lock)', '睡在自己的 pwq 上'),
               (0, '…步骤 5：ep_queue_locked', ''),
               (1, 'wake_up_poll(&ep->pollwq)', ''),
               (2, 'pollwake(e)', 'poll.c:117，triggered = 1，wakeup')]),
]


def draw_tree(s, y, tree, first=True):
    if first:
        s.text(94, y, '函数', size=12.5, fill=BLUE, bold=True)
    for d, code, note in tree:
        x = 180 + d * 22
        if d > 0:
            s.path(f'M{x - 15} {y - 14}V{y - 4}H{x - 4}', '#8c959f')
        s.text(x, y, code, size=12, fill=PUR, mono=True)
        if note:
            x1 = x + width(code, 12, mono=True) + 8
            s.line(x1, y - 4, 832, y - 4, '#d0d7de', sw=1, dash='1 3')
            s.text(840, y, note, size=11.5, fill=GRAY)
        y += 18
    return y


def draw_data(s, y, data):
    s.text(94, y, '数据结构', size=12.5, fill=ORANGE, bold=True)
    for name, fields, notes in data:
        s.text(180, y, '▸ ' + name, size=12.5, fill=ORANGE, bold=True)
        y += 12
        x = 180
        for f, t, w, fill in fields:
            s.rect(x, y, w, 36, fill, GRAY, rx=0)
            s.text(x + w / 2, y + 16, f, size=11.5, anchor='middle')
            s.text(x + w / 2, y + 30, t, size=9.5, fill=GRAY, anchor='middle')
            x += w
        y += 56
        for i, (f, t) in enumerate(notes):
            cx = 180 if i % 2 == 0 else 770
            cy = y + (i // 2) * 18
            s.text(cx, cy, f, size=11.5, fill=BLUE, bold=True, mono=True)
            s.text(cx + 130, cy, t, size=11.5)
        y += ((len(notes) + 1) // 2) * 18 + 14
    return y


def card(s, y, st):
    top = y
    parts = []           # drawn after the frame
    inner = Svg()
    inner.text(94, y + 24, st['title'], size=15, bold=True)
    inner.text(W - 55, y + 24, st['locks'], size=12, fill=YEL, anchor='end')
    inner.text(94, y + 44, st['route'], size=12, fill=BLUE)
    yy = y + 64
    for ln in wrap(st['desc'], 12.5, W - 160):
        inner.text(94, yy, ln, size=12.5)
        yy += 19
    yy += 12
    yy = draw_tree(inner, yy, st['tree'])
    if 'tree2' in st:
        yy = draw_tree(inner, yy, st['tree2'], first=False)
    if 'data' in st:
        yy += 14
        yy = draw_data(inner, yy, st['data'])
    if 'tip' in st:
        yy += 6
        lines = [l for t in st['tip'] for l in wrap(t, 12, W - 220)]
        inner.rect(94, yy - 2, W - 150, 14 + 18 * len(lines), GRAYF, '#d0d7de',
                   rx=4)
        for i, ln in enumerate(lines):
            inner.text(108, yy + 16 + i * 18, ln, size=12, fill=GREEN)
        yy += 14 + 18 * len(lines) + 10
    h = yy - top + 6
    s.rect(40, top, W - 80, h, '#fff', '#8c959f', rx=8)
    s.add(f'<circle cx="68" cy="{top + 25}" r="14" fill="{BLUE}"/>')
    s.text(68, top + 30, str(st['n']), size=14, fill='#fff', bold=True,
           anchor='middle')
    s.parts.extend(inner.parts)
    return top + h + 14


def figure():
    s = Svg()
    y = poll_panel(s, overview(s) + 24) + 40
    s.text(40, y, '0–11 号消息逐步说明（函数按调用链逐行缩进，右侧是源码位置和说明）',
           size=18, bold=True)
    y += 20
    for st in STEPS:
        y = card(s, y, st)
    s.text(W / 2, y + 16, '源码：kernel/fs/epoll.c · kernel/fs/poll.c · '
           'kernel/fs/file.c · kernel/fs/sysfile.c · kernel/net/net.c · '
           'kernel/core/trap.c；生成：tools/epoll_comm_figure.py',
           size=11.5, fill=GRAY, anchor='middle')
    return s.render(int(y + 34))


if __name__ == '__main__':
    with open(OUT, 'w') as f:
        f.write(figure())
    print(OUT)
