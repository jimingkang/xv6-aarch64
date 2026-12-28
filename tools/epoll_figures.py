#!/usr/bin/env python3
"""Figures for doc/readme/epoll.md and the book's epoll section.

  python3 tools/epoll_figures.py          write doc/readme/images/epoll-*.svg
  python3 tools/epoll_figures.py --book   also write xv6-book/figure/epoll-*.pdf
                                          (needs rsvg-convert)
"""
import os
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
IMG = os.path.join(ROOT, 'doc', 'readme', 'images')
BOOK_FIG = os.path.join(ROOT, 'xv6-book', 'figure')

FONT = 'PingFang SC, Noto Sans CJK SC, Microsoft YaHei, sans-serif'
MONO = 'Menlo, Consolas, PingFang SC, monospace'

TREE = '#1e8449'      # red-black tree links
READY = '#b7950b'     # ready list
HASH = '#2c6fb7'      # wait queues
KERN = '#c97a12'
RED = '#c0392b'


def esc(s):
    return s.replace('&', '&amp;').replace('<', '&lt;').replace('>', '&gt;')


class Svg:
    def __init__(self, w, h):
        self.w, self.h = w, h
        self.out = []

    def add(self, s):
        self.out.append(s)

    def rect(self, x, y, w, h, fill='#fff', stroke='#999', rx=5, sw=1, dash=None):
        d = f' stroke-dasharray="{dash}"' if dash else ''
        self.add(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="{rx}" '
                 f'fill="{fill}" stroke="{stroke}" stroke-width="{sw}"{d}/>')

    def text(self, x, y, s, size=12, fill='#222', bold=False, mono=False,
             anchor='start'):
        fam = MONO if mono else FONT
        b = ' font-weight="bold"' if bold else ''
        if mono:
            # Browsers ignore xml:space on the root and collapse the
            # indentation of code; no-break spaces keep it everywhere.
            s = s.replace(' ', '\u00a0')
        self.add(f'<text x="{x}" y="{y}" font-family="{fam}" font-size="{size}" '
                 f'fill="{fill}" text-anchor="{anchor}"{b}>{esc(s)}</text>')

    def line(self, x1, y1, x2, y2, color='#555', sw=1.3, arrow=True, dash=None):
        m = f' marker-end="url(#a{color[1:]})"' if arrow else ''
        d = f' stroke-dasharray="{dash}"' if dash else ''
        self.add(f'<line x1="{x1}" y1="{y1}" x2="{x2}" y2="{y2}" stroke="{color}" '
                 f'stroke-width="{sw}"{m}{d}/>')

    def path(self, d, color='#555', sw=1.3, arrow=True, dash=None):
        m = f' marker-end="url(#a{color[1:]})"' if arrow else ''
        da = f' stroke-dasharray="{dash}"' if dash else ''
        self.add(f'<path d="{d}" fill="none" stroke="{color}" stroke-width="{sw}"{m}{da}/>')

    def render(self):
        colors = ['#555', TREE, READY, HASH, KERN, RED]
        marks = ''.join(
            f'<marker id="a{c[1:]}" viewBox="0 0 10 10" refX="9" refY="5" '
            f'markerWidth="7" markerHeight="7" orient="auto-start-reverse">'
            f'<path d="M0,0 L10,5 L0,10 z" fill="{c}"/></marker>' for c in colors)
        return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {self.w} {self.h}" '
                f'width="{self.w}" height="{self.h}">\n<defs>{marks}</defs>\n'
                f'<rect x="0" y="0" width="{self.w}" height="{self.h}" fill="#fff"/>\n'
                + '\n'.join(self.out) + '\n</svg>\n')


# ---------------------------------------------------------------------------
# Figure 1: data structures

def structures():
    s = Svg(1200, 800)
    s.text(20, 30, 'epoll 的数据结构：每个 epitem 挂在红黑树、就绪队列，以及被监视文件自己的等待队列上',
           size=17, bold=True)

    # -- left: fd table and struct epoll
    s.rect(20, 50, 310, 222, fill='#eaf2fb', stroke=HASH)
    s.text(32, 70, '进程的 fd 表（files_struct，NOFILE = 64）', bold=True, fill=HASH)
    rows = [('3', 'epfd', '→ struct file (FD_EPOLL)', True),
            ('4', '监听 socket', 'tcp_conn 0', False),
            ('5', '客户端 socket', 'tcp_conn 1', False),
            ('6', '管道读端', 'struct pipe', False),
            ('7', 'pty 主端', 'struct pty', False),
            ('8', '客户端 socket', 'tcp_conn 2', False)]
    for i, (fd, what, obj, hl) in enumerate(rows):
        y = 80 + i * 30
        s.rect(32, y, 286, 26, fill='#ffd8a8' if hl else '#fff',
               stroke=KERN if hl else '#bbb', rx=3)
        s.text(42, y + 18, fd, mono=True, bold=True)
        s.text(66, y + 18, what, size=12)
        s.text(170, y + 18, obj, size=11, fill='#555')
    s.line(60, 106, 60, 296, color=KERN)

    s.rect(20, 298, 310, 232, fill='#fdf3e6', stroke=KERN)
    s.text(32, 318, 'struct epoll（静态表 epolls[16] 之一）', bold=True, fill=KERN)
    fields = [('mtx', 'mutex：树、epitem 寿命', TREE),
              ('lock', 'spinlock：就绪队列', READY),
              ('rbr', '→ 红黑树的根', TREE),
              ('rdllist', '→ 就绪队列（循环双链表）', READY),
              ('nready', '2', READY),
              ('nitems', '5', TREE),
              ('timed_waiters', '带超时、正在睡的 wait 数', READY),
              ('gen', '槽位复用的代数', '#888')]
    for i, (f, d, c) in enumerate(fields):
        y = 340 + i * 23
        s.rect(32, y - 11, 8, 8, fill=c, stroke=c, rx=1)
        s.text(46, y - 3, f, mono=True, size=11)
        s.text(150, y - 3, d, size=11, fill='#444')
    s.path('M 300 383 C 340 383, 330 300, 348 300', color=TREE)
    s.path('M 300 406 C 340 406, 340 415, 368 415', color=READY)

    # -- middle: red-black tree
    s.rect(350, 50, 460, 300, fill='#f1f9f3', stroke=TREE)
    s.text(362, 70, 'rbr：红黑树，键 = (file 指针, fd)，EPOLL_CTL_* 查找 O(log n)',
           bold=True, fill=TREE, size=12)
    nodes = {
        'C': (520, 86, 'black', 'C  管道读端', '(f_pipe, 6)'),
        'A': (400, 166, 'black', 'A  监听 socket', '(f_lsn, 4)'),
        'E': (640, 166, 'black', 'E  客户端 2', '(f_c2, 8)'),
        'B': (440, 252, 'red', 'B  客户端 1', '(f_c1, 5)'),
        'D': (600, 252, 'red', 'D  pty 主端', '(f_pty, 7)'),
    }
    ready = {'B', 'C'}
    W, H = 130, 50
    for a, b in [('C', 'A'), ('C', 'E'), ('A', 'B'), ('E', 'D')]:
        xa, ya = nodes[a][0] + W / 2, nodes[a][1] + H
        xb, yb = nodes[b][0] + W / 2, nodes[b][1]
        s.line(xa, ya, xb, yb, color=TREE, arrow=False, sw=1.6)
    for k, (x, y, col, title, key) in nodes.items():
        head = '#2b2b2b' if col == 'black' else RED
        body = '#fff3c4' if k in ready else '#fff'
        s.rect(x, y, W, H, fill=body, stroke=head, sw=1.5 if k in ready else 1)
        s.add(f'<rect x="{x}" y="{y}" width="{W}" height="20" rx="5" fill="{head}"/>')
        s.text(x + 8, y + 15, title, size=12, fill='#fff', bold=True)
        s.text(x + 8, y + 39, key, size=11, mono=True)
    s.text(362, 322, '黑节点 / 红节点；黄底 = 当前在就绪队列上（B、C）。', size=11, fill='#555')
    s.text(362, 340, '图中左右次序只是示意，实际按 file 指针地址排序，同一 file 再按 fd。',
           size=11, fill='#555')

    # -- ready list
    s.rect(350, 362, 460, 118, fill='#fffbe6', stroke=READY)
    s.text(362, 382, 'rdllist：就绪队列（ep->lock 保护，FIFO）', bold=True, fill=READY)
    s.rect(370, 398, 92, 34, fill='#fff', stroke=READY)
    s.text(416, 420, 'rdllist 头', size=12, anchor='middle')
    for i, k in enumerate(['B', 'C']):
        x = 512 + i * 130
        s.rect(x, 398, 92, 34, fill='#fff3c4', stroke=READY)
        s.text(x + 46, 420, 'epitem ' + k, size=12, anchor='middle')
    for x1, x2 in [(462, 512), (604, 642)]:
        s.line(x1 + 2, 409, x2 - 2, 409, color=READY)
        s.line(x2 - 2, 421, x1 + 2, 421, color=READY)
    s.path('M 734 432 C 734 452, 416 452, 416 434', color=READY)
    s.text(580, 472, 'ep_poll_callback 挂到队尾，epoll_wait 从队头摘；on_ready 防重复', size=11,
           fill='#555', anchor='middle')

    # -- struct epitem
    s.rect(350, 490, 460, 160, fill='#fff', stroke='#888')
    s.text(362, 510, 'struct epitem（kmalloc，每个监视项一个）', bold=True)
    ef = [(TREE, 'rbn', 'parent / left / right / color：挂在 ep->rbr'),
          (READY, 'rdllink, on_ready', '挂在 ep->rdllist'),
          (HASH, 'wait', '挂在文件的等待队列，func = ep_poll_callback'),
          ('#888', 'hnext, hpprev', '挂在 ep_file_hash：close 时按 file 找'),
          ('#888', 'ep, file, fd', 'file 不持引用：最后一次 close 时自动摘除'),
          ('#888', 'events, data', 'ADD / MOD 给的掩码和用户数据')]
    for i, (c, f, d) in enumerate(ef):
        y = 532 + i * 19
        s.rect(362, y - 10, 8, 8, fill=c, stroke=c, rx=1)
        s.text(376, y - 2, f, mono=True, size=11)
        s.text(512, y - 2, d, size=11, fill='#444')

    # -- right: objects and their wait queues
    s.rect(830, 50, 350, 150, fill='#f4f4f4', stroke='#999')
    s.text(842, 70, '对象 → 等待队列 → 谁调 wake_up_poll', bold=True)
    srcs = [('TCP 连接', 'tcp_pollwq[i]', 'net.c tcp_wake_poll'),
            ('管道', 'pi->pollwq', 'pipewrite / piperead / close'),
            ('pty', 'pt->pollwq', 'pty.c pty_wake_poll'),
            ('evdev', 'dev->pollwq', 'input.c，一帧报告结束')]
    for i, (a, f, w) in enumerate(srcs):
        y = 92 + i * 27
        s.text(842, y, a, size=12)
        s.text(930, y, f, size=11, mono=True, fill=HASH)
        s.text(930, y + 12, w, size=9, fill='#777')
    s.line(1005, 200, 1005, 226, color=HASH)
    s.text(1012, 218, 'wake_up_poll：逐个调 func', size=11, fill=HASH)

    s.rect(830, 228, 350, 300, fill='#eef4fb', stroke=HASH)
    s.text(842, 248, '各对象的等待队列（每个一把 wq->lock）', bold=True, fill=HASH)
    queues = [('tcp_pollwq[0]', [('A', 'A 的 wait')]),
              ('tcp_pollwq[1]', [('B', 'B 的 wait'), ('P', 'poll() 的项')]),
              ('pipe pollwq', [('C', 'C 的 wait'), ('X', '另一个 epoll')]),
              ('pty pollwq', [('D', 'D 的 wait')]),
              ('tcp_pollwq[2]', [('E', 'E 的 wait')])]
    for i, (b, chain) in enumerate(queues):
        y = 262 + i * 44
        s.rect(842, y, 112, 28, fill='#fff', stroke=HASH, rx=3)
        s.text(898, y + 19, b, size=10.5, mono=True, anchor='middle')
        x = 966
        prev = 954
        for k, lab in chain:
            s.line(prev, y + 14, x - 2, y + 14, color=HASH)
            fill = '#fff3c4' if k in ready else ('#eee' if k in 'XP' else '#fff')
            s.rect(x, y, 96, 28, fill=fill, stroke=HASH, rx=3)
            s.text(x + 8, y + 18, lab, size=11)
            prev = x + 96
            x += 106
    s.text(842, 486, '唤醒只走这一个对象的队列，不扫描红黑树，也不查表；', size=11, fill='#444')
    s.text(842, 504, '一个对象可以被多个 epoll、poll() 同时等（B、C）。', size=11, fill='#444')

    # -- bottom: locks and legend
    s.rect(20, 660, 1160, 126, fill='#fafafa', stroke='#999')
    s.text(32, 682, '锁，从外到内（A → B 表示持 A 再拿 B）', bold=True)
    chain = [('ep->mtx', 'mutex', '树、epitem 寿命；', 'ctl、wait、release', TREE),
             ('对象锁', 'spinlock', 'c->lock、pi->lock…', 'f_op->poll 里拿', '#888'),
             ('wq->lock', 'spinlock', '队列上的项；', 'wake_up_poll 持着', HASH),
             ('ep->lock', 'spinlock', '就绪队列、nready；', 'wait 睡在 ep 上', READY),
             ('p->lock', 'spinlock', 'sleep / wakeup', '', '#888')]
    for i, (n, t, d1, d2, c) in enumerate(chain):
        x = 40 + i * 228
        s.rect(x, 694, 190, 64, fill='#fff', stroke=c, sw=1.5)
        s.text(x + 10, 714, n, mono=n.isascii(), bold=True, fill=c, size=13)
        s.text(x + 180, 714, t, size=11, fill='#777', anchor='end')
        s.text(x + 10, 734, d1, size=11)
        s.text(x + 10, 750, d2, size=11, fill='#555')
        if i < 4:
            s.line(x + 192, 726, x + 226, 726, color='#555')
    s.text(32, 778, '唤醒路径从对象锁开始：对象锁 → wq->lock → ep->lock，不拿 ep->mtx、不调 poll；'
           'f_op->poll() 只在持 ep->mtx 时调用（ADD 挂队列、wait 只问），所以不会和唤醒路径反向。',
           size=11, fill='#444')
    return s.render()


# ---------------------------------------------------------------------------
# Figure 2: the four paths

def step(s, x, y, w, h, title, sub, color, fill='#fff', sub2=None):
    s.rect(x, y, w, h, fill=fill, stroke=color, sw=1.3)
    s.text(x + 9, y + 20, title, size=12, bold=True, mono=title[:1].isascii())
    s.text(x + 9, y + 38, sub, size=11, fill='#444')
    if sub2:
        s.text(x + 9, y + 54, sub2, size=11, fill='#444')


def lane(s, y, h, title, ctx, color, fill):
    s.rect(20, y, 1160, h, fill=fill, stroke=color, rx=8)
    s.text(34, y + 24, title, size=14, bold=True, fill=color)
    s.text(34, y + 44, ctx, size=11, fill='#555')


def flows():
    s = Svg(1200, 880)
    s.text(20, 30, 'epoll 的四条路径：注册、事件到达、等待、关闭', size=17, bold=True)

    W, H, G = 182, 62, 14
    X0 = 190

    def row(y, items, color, fill='#fff'):
        for i, it in enumerate(items):
            x = X0 + i * (W + G)
            step(s, x, y, W, H, it[0], it[1], color, fill, it[2] if len(it) > 2 else None)
            if i:
                s.line(x - G + 1, y + H / 2, x - 2, y + H / 2, color=color)

    # 1 ctl ADD
    lane(s, 46, 104, '① epoll_ctl(ADD)', '进程上下文', TREE, '#f1f9f3')
    row(66, [('mutex_lock(ep->mtx)', '和 wait、其他 ctl 互斥'),
             ('ep_find(file, fd)', '在树里查 O(log n)', '已存在 → 返回 -1'),
             ('kmalloc(epitem)', 'rb_link_node +', 'rb_insert_color 再平衡'),
             ('ep_attach', 'f_op->poll(f, ev, &pt)：', 'wait 挂到文件的队列'),
             ('ep->lock：入队尾', '下一次 wait 先看一次', '它的当前状态')], TREE)
    s.text(1170, 140, 'MOD 改 events/data 后也入队；DEL = ep_remove', size=11, fill='#555',
           anchor='end')

    # 2 notify
    lane(s, 162, 104, '② 事件到达', '任意上下文：中断、', HASH, '#eef4fb')
    s.text(34, 222, 'kworker；可能持着', size=11, fill='#555')
    s.text(34, 238, '对象自己的锁', size=11, fill='#555')
    row(182, [('对象状态改变', 'TCP 收到段 / 连接建立、', '管道读写、pty 输出、按键'),
              ('wake_up_poll(&wq)', '对象只认得自己的队列，', '不知道谁在等'),
              ('wq->lock', '逐个调项的 func：', 'ep_poll_callback(e)'),
              ('ep->lock', '不在队列 → 挂到队尾', 'wakeup(ep)')], HASH)
    step(s, X0 + 4 * (W + G), 182, W, H, '只搬指针', '不调 f_op->poll、', HASH,
         '#fffbe6', '不分配内存、不睡眠')

    # 3 wait
    lane(s, 278, 250, '③ epoll_wait', '进程上下文', READY, '#fffbe6')
    row(298, [('mutex_lock(ep->mtx)', '持有期间 epitem 不会被', '释放，file 也还活着'),
              ('预算 = nready', '每个就绪项最多看一次，', 'LT 放回的不会无限循环'),
              ('ep->lock：摘队头', 'on_ready = 0', '放 ep->lock'),
              ('f_op->poll(f, ev, 0)', '只问不挂；只持 ep->mtx，', 'poll 会拿 c->lock 等'),
              ('有事件 → out[]', '攒满 16 个 copyout 一次', '到 maxevents 为止')], READY)
    y2 = 400
    cx = [X0 + i * (W + G) for i in range(5)]
    step(s, cx[4], y2, W, H, 'LT 且仍就绪', '放回队尾，下次还会报；', READY, '#fff',
         'ET：不放回，等新唤醒')
    step(s, cx[3], y2, W, H, '预算用完或队列空？', '否：摘下一个', READY, '#fff',
         '是：看有没有结果')
    step(s, cx[2], y2, W, H, '有结果', 'mutex_unlock，', READY, '#fff', '返回个数')
    step(s, cx[1], y2, W, H, '没有结果', 'mutex_unlock；持 ep->lock', READY, '#fff',
         'sleep(ep, &ep->lock)')
    step(s, cx[0], y2, W, H, '醒来', 'kill / 超时 / epoll 关闭：', RED, '#fdecea',
         '返回；否则从头再来')
    mid = y2 + H / 2
    s.line(cx[4] + W / 2, 298 + H, cx[4] + W / 2, y2 - 2, color=READY)
    s.line(cx[4] - 1, mid, cx[3] + W + 2, mid, color=READY)
    s.line(cx[3] - 1, mid, cx[2] + W + 2, mid, color=READY)
    s.line(cx[2] + W / 2, y2 + H, cx[2] + W / 2, y2 + H + 14, color=READY, arrow=False)
    s.path(f'M {cx[2] + W / 2} {y2 + H + 14} L {cx[1] + W / 2} {y2 + H + 14} '
           f'L {cx[1] + W / 2} {y2 + H + 2}', color=READY)
    s.line(cx[1] - 1, mid, cx[0] + W + 2, mid, color=RED)
    s.path(f'M {cx[3] + 30} {y2} C {cx[3] + 30} 380, {cx[2] + W / 2} 380, '
           f'{cx[2] + W / 2} {298 + H + 2}', color=READY, dash='4,3')
    s.path(f'M {cx[0] + 30} {y2} L {cx[0] + 30} {298 + H + 2}', color=RED, dash='4,3')
    s.text(34, 486, '超时：时钟中断每 100 ms', size=11, fill='#555')
    s.text(34, 502, '调 epoll_timer_tick()，', size=11, fill='#555')
    s.text(34, 518, '叫醒 timed_waiters 检查期限', size=11, fill='#555')
    s.text(cx[0], 498, '旧实现：带超时的等待睡在 &ticks 上，事件到了也要等下一个 100 ms 时钟；'
           'epoll_wait(-1) 被 kill 叫醒后又睡回去。', size=11, fill=RED)
    s.text(cx[0], 516, '现在：所有等待都睡在 ep 上，入队即醒；每次睡前检查 killed。',
           size=11, fill=TREE)

    # 4 close
    lane(s, 540, 104, '④ close 最后一个引用', 'fileclose()，可睡眠', KERN, '#fdf3e6')
    row(560, [('fileclose：ref → 0', '先不拆 file：', 'wait 可能正在 poll 它'),
              ('eventpoll_release(f)', 'ep_file_lock 下找', 'file == f 的 epitem'),
              ('mutex_lock(它的 mtx)', '等正在 poll 这个 file', '的 epoll_wait 用完'),
              ('ep_remove', '摘 wait 项、出哈希、', '出就绪队列、rb_erase'),
              ('f_op->release', '真正关闭管道端 / socket', '对端读到 EOF')], KERN)

    # bottom: old vs new
    s.rect(20, 660, 1160, 210, fill='#fafafa', stroke='#999')
    s.text(34, 682, '与旧实现对照', bold=True, size=14)
    cols = [(34, '项目'), (230, '旧：定长数组'), (700, '新：红黑树 + 等待队列')]
    for x, t in cols:
        s.text(x, 706, t, bold=True, size=12)
    rows = [('监视项', '每个 epoll 16 个槽，按 fd 线性查找', '红黑树，键 (file, fd)，数量只受内存限制'),
            ('事件通知', '扫描全部 16 个 epoll × 16 个槽，拿 16 次锁', 'wake_up_poll 只走这个对象的等待队列'),
            ('就绪队列', '16 项数组，出队时整体前移', '循环双链表，O(1) 入队、出队、删除'),
            ('带超时等待', '睡在 &ticks，最迟 100 ms 后才发现事件', '睡在 ep，事件入队立即唤醒（实测 20 ms 事件 21 ms 返回）'),
            ('kill', 'epoll_wait(-1) 醒了又睡，杀不掉', '睡前检查 killed，返回 -1'),
            ('文件引用', 'filedup 持引用：close(fd) 关不掉管道和 socket', '不持引用；最后一次 close 自动摘除'),
            ('ET', '只在 poll 掩码变化时报', '每次唤醒后再报一次（与 Linux 相同）')]
    for i, (a, o, n) in enumerate(rows):
        y = 728 + i * 20
        s.text(34, y, a, size=11)
        s.text(230, y, o, size=11, fill=RED)
        s.text(700, y, n, size=11, fill=TREE)
    return s.render()


# ---------------------------------------------------------------------------
# Figure 3: where it blocks, which locks

def chip(s, x, y, label, color, w=None):
    w = w or (sum(13 if ord(ch) > 0x2e00 else 7 for ch in label) + 16)
    s.rect(x, y, w, 20, fill='#fff', stroke=color, rx=10, sw=1.3)
    s.text(x + w / 2, y + 14, label, size=11, mono=True, fill=color, anchor='middle')
    return x + w


def blocking():
    s = Svg(1200, 1060)
    s.text(20, 30, 'epoll 的阻塞点与锁：每条路径在什么上下文、按什么顺序拿哪些锁、会不会睡',
           size=17, bold=True)

    MTX, SRC, EPL, SRCL, PL, EFL = TREE, HASH, READY, KERN, '#777', '#5d6d7e'
    SLEEP_MAIN, SLEEP_SHORT, NOSLEEP = RED, '#d68910', TREE

    # -- panel A: table
    cols = [(20, 190, '路径'), (210, 150, '上下文'), (360, 470, '拿锁的顺序（→ 表示持左边再拿右边）'),
            (830, 350, '会不会睡')]
    y0 = 50
    s.rect(20, y0, 1160, 30, fill='#f0f0f0', stroke='#bbb', rx=0)
    for x, w, t in cols:
        s.text(x + 10, y0 + 20, t, bold=True, size=12)
    rows = [
        ('epollweb 主循环', '用户态', [],
         '只用户态数据，不进内核锁',
         (SLEEP_MAIN, '只阻塞在 epoll_wait(-1)'),
         'accept / read / write 都非阻塞：没有就立即返回 -1'),
        ('epoll_create', '进程', [('epoll_table_lock', SRCL), ('ep->lock', EPL)], None,
         (NOSLEEP, '从不睡'), '在静态表 epolls[16] 里找空槽'),
        ('epoll_ctl', '进程',
         [('ep->mtx', MTX), ('对象锁', SRCL), ('wq->lock', SRC)],
         'ADD 的 ep_attach 经 f_op->poll 挂队列；另在 mtx 下各拿一次 ep_file_lock、ep->lock',
         (SLEEP_SHORT, '可能短暂睡'), '等 ep->mtx（别的线程在 ctl / 扫描）；copyin 缺页'),
        ('唤醒', 'kworker / 进程',
         [('对象锁', SRCL), ('wq->lock', SRC), ('ep->lock', EPL), ('p->lock', PL)],
         '对象锁：TCP c->lock、管道 pi->lock、evdev dev->lock；回调 ep_poll_callback',
         (NOSLEEP, '从不睡'), '只搬指针 + wakeup(ep)；可在任何上下文调用'),
        ('epoll_wait 扫描', '进程',
         [('ep->mtx', MTX), ('ep->lock', EPL)],
         '放 ep->lock 后 poll（pt = 0）：ep->mtx → c->lock / pi->lock / pt->lock / dev->lock',
         (SLEEP_SHORT, '可能短暂睡'), '等 ep->mtx；持 mtx 时 copyout 缺页'),
        ('epoll_wait 等待', '进程',
         [('ep->lock', EPL), ('p->lock', PL)],
         '先放 ep->mtx；sleep(ep, &ep->lock) 原子地放 ep->lock',
         (SLEEP_MAIN, '主阻塞点：睡在 ep 上'), '醒来条件：有项入队 / kill / 超时 / epoll 被关闭'),
        ('时钟中断', 'IRQ',
         [('ep->lock', EPL), ('p->lock', PL)],
         'epoll_timer_tick：每 100 ms，只看 timed_waiters > 0 的实例',
         (NOSLEEP, '从不睡'), '叫醒带超时的等待者去检查期限'),
        ('close 最后引用', '进程',
         [('ep_file_lock', EFL), ('ep->mtx', MTX), ('wq->lock', SRC), ('ep->lock', EPL)],
         '不持 ftable.lock；先在 ep_file_lock 下找，放掉，再拿 ep->mtx；ep_remove 先摘 wait 项',
         (SLEEP_SHORT, '可能短暂睡'), '等正在 poll 这个 file 的 epoll_wait 放 ep->mtx'),
    ]
    RH = 58
    for i, (name, ctx, locks, note, (sc, st), sn) in enumerate(rows):
        y = y0 + 30 + i * RH
        s.rect(20, y, 1160, RH, fill='#fff' if i % 2 else '#fbfbfb', stroke='#ddd', rx=0)
        s.text(30, y + 24, name, size=13, bold=True, mono=name[:1].isascii())
        s.text(220, y + 24, ctx, size=12)
        x = 370
        if name == 'close 最后引用':
            x = chip(s, x, y + 8, 'ep_file_lock', EFL)
            s.text(x + 6, y + 22, '放', size=11, fill='#777')
            x += 24
            locks = locks[1:]
        for j, (l, c) in enumerate(locks):
            if j:
                s.text(x + 4, y + 22, '→', size=13, fill='#555')
                x += 20
            x = chip(s, x, y + 8, l, c)
        if not locks and name != 'close 最后引用':
            s.text(370, y + 22, '—', size=13, fill='#999')
        if note:
            s.text(370, y + 46, note, size=10.5, fill='#555')
        s.rect(840, y + 8, 12, 12, fill=sc, stroke=sc, rx=6)
        s.text(860, y + 19, st, size=12, bold=True, fill=sc)
        s.text(840, y + 42, sn, size=10.5, fill='#555')
    yA = y0 + 30 + len(rows) * RH
    s.add(f'<line x1="20" y1="{yA}" x2="1180" y2="{yA}" stroke="#bbb"/>')

    # -- panel B: lock graph
    yb = yA + 24
    s.rect(20, yb, 700, 440, fill='#fafafa', stroke='#999', rx=8)
    s.text(34, yb + 24, '锁图（A → B：持 A 时拿 B）——一张有向无环图', bold=True, size=14)
    N = {
        'mtx': (40, yb + 170, 'ep->mtx', 'mutex（睡眠锁）', MTX),
        'tbl': (40, yb + 300, 'epoll_table_lock', 'spinlock', SRCL),
        'efl': (40, yb + 56, 'ep_file_lock', 'spinlock，文件哈希', EFL),
        'src': (240, yb + 56, '对象锁', 'c->lock pi->lock pt->lock dev->lock', SRCL),
        'eps': (420, yb + 170, 'wq->lock', 'spinlock，每个等待队列一把', SRC),
        'epl': (420, yb + 300, 'ep->lock', 'spinlock', EPL),
        'pl': (540, yb + 368, 'p->lock', 'sleep/wakeup', PL),
    }
    BW, BH = 150, 46
    for k, (x, y, t, sub, c) in N.items():
        w = 230 if k == 'src' else BW
        s.rect(x, y, w, BH, fill='#fff', stroke=c, sw=1.8)
        s.text(x + 8, y + 19, t, size=13, bold=True, mono=t.isascii(), fill=c)
        s.text(x + 8, y + 37, sub, size=9.5, fill='#666')

    def edge(a, b, label, color='#555', dash=None, dx=0, dy=0, lx=0, ly=0):
        xa, ya = N[a][0], N[a][1]
        xb, yb_ = N[b][0], N[b][1]
        wa = 230 if a == 'src' else BW
        wb = 230 if b == 'src' else BW
        ax, ay = xa + wa / 2, ya + BH / 2
        bx, by = xb + wb / 2, yb_ + BH / 2
        # clip to box borders
        def clip(cx, cy, w, tx, ty):
            ddx, ddy = tx - cx, ty - cy
            if ddx == 0 and ddy == 0:
                return cx, cy
            sx = (w / 2) / abs(ddx) if ddx else 1e9
            sy = (BH / 2) / abs(ddy) if ddy else 1e9
            t = min(sx, sy)
            return cx + ddx * t, cy + ddy * t
        x1, y1 = clip(ax + dx, ay + dy, wa, bx, by)
        x2, y2 = clip(bx + dx, by + dy, wb, ax, ay)
        s.line(x1, y1, x2, y2, color=color, sw=1.5, dash=dash)
        s.text((x1 + x2) / 2 + lx, (y1 + y2) / 2 + ly, label, size=10, fill=color, anchor='middle')

    edge('mtx', 'src', 'f_op->poll', MTX, lx=-40, ly=-2)
    edge('mtx', 'efl', 'ADD / ep_remove', MTX, lx=-48)
    edge('mtx', 'eps', 'remove_wait_queue', MTX, ly=-6)
    edge('mtx', 'epl', 'ctl / wait 出入队', MTX, lx=10, ly=-8)
    edge('src', 'eps', 'poll_wait / wake_up_poll', SRCL, lx=70, ly=-2)
    edge('eps', 'epl', 'ep_poll_callback', SRC, lx=52)
    edge('tbl', 'epl', 'epoll_create', SRCL, ly=-6)
    edge('epl', 'pl', 'wakeup / sleep', EPL, lx=62, ly=0)
    s.text(34, yb + 404, '没有边指向 ep->mtx：持任何自旋锁时都不拿睡眠锁。', size=11, fill='#444')
    s.text(34, yb + 424, '对象锁和 ep->lock 之间只有一个方向：poll 时只持 ep->mtx，不持 ep->lock。', size=11,
           fill='#444')

    # -- panel C: key points
    xc = 740
    s.rect(xc, yb, 440, 440, fill='#fdf3e6', stroke=KERN, rx=8)
    s.text(xc + 14, yb + 24, '要点', bold=True, size=14, fill=KERN)
    pts = [
        ('只有一个真正的阻塞点', 'sleep(ep, &ep->lock)。睡之前先放 ep->mtx，所以'),
        ('', '睡着时不持有任何 epoll 的锁，ctl 和 close 照常进行。'),
        ('不丢唤醒', '检查 nready 和 sleep 都在 ep->lock 下；ep_poll_callback'),
        ('', '要拿同一把 ep->lock 才能入队并 wakeup(ep)。'),
        ('唤醒从不睡', '只拿自旋锁、搬指针、不分配内存、不调 poll，'),
        ('', '所以能在 kworker、持对象锁甚至中断里调用。'),
        ('自旋锁关中断', 'acquire 里 push_off：时钟中断里的 epoll_timer_tick'),
        ('', '不会在同一个核上撞上被打断的 ep->lock 持有者。'),
        ('mutex 只做两件事', '让 poll 能拿对象锁（避开 AB-BA），并保证 poll 时'),
        ('', 'epitem 和 file 不被 close 释放。'),
        ('持 mutex 可以睡', 'copyout 缺页时会睡，只挡住同一实例的 ctl / close，'),
        ('', '不挡唤醒：唤醒不拿 mutex，事件照样入队。'),
        ('select', 'xv6 没有 select；poll() 也挂等待队列，但每次 O(n)。'),
    ]
    yy = yb + 50
    for h, t in pts:
        if h:
            yy += 6
            s.text(xc + 14, yy, h, size=12, bold=True)
            yy += 18
        s.text(xc + 14, yy, t, size=11, fill='#333')
        yy += 17

    # legend
    yl = yb + 462
    for i, (c, t) in enumerate([(SLEEP_MAIN, '主阻塞点'), (SLEEP_SHORT, '可能短暂睡（等锁或缺页）'),
                                (NOSLEEP, '从不睡')]):
        x = 30 + i * 260
        s.rect(x, yl, 12, 12, fill=c, stroke=c, rx=6)
        s.text(x + 18, yl + 11, t, size=12)
    chip(s, 820, yl - 4, 'ep->mtx', MTX)
    chip(s, 900, yl - 4, 'wq->lock', SRC)
    chip(s, 985, yl - 4, 'ep->lock', EPL)
    chip(s, 1065, yl - 4, '对象锁', SRCL)
    return s.render()


# ---------------------------------------------------------------------------
# Figure 4: a Linux epoll web server next to user/epollweb.c

def code_box(s, x, y, w, title, color, lines):
    """lines: (text, mark, markcolor); mark is drawn right-aligned."""
    h = 34 + len(lines) * 17 + 10
    s.rect(x, y, w, h, fill='#fbfbfb', stroke=color, sw=1.5, rx=6)
    s.add(f'<rect x="{x}" y="{y}" width="{w}" height="26" rx="6" fill="{color}"/>')
    s.text(x + 12, y + 18, title, size=13, bold=True, fill='#fff')
    for i, (t, mark, mc) in enumerate(lines):
        yy = y + 46 + i * 17
        if mc == RED and mark:
            s.add(f'<rect x="{x + 4}" y="{yy - 12}" width="{w - 8}" height="16" fill="#fdecea"/>')
        elif mc == TREE and mark:
            s.add(f'<rect x="{x + 4}" y="{yy - 12}" width="{w - 8}" height="16" fill="#eaf6ee"/>')
        s.text(x + 12, yy, t, size=11.5, mono=True)
        if mark:
            s.text(x + w - 10, yy, mark, size=11, fill=mc, bold=True, anchor='end')
    return y + h


def webserver():
    s = Svg(1400, 1400)
    s.text(20, 30, 'epoll web 服务器：Linux 的典型写法与 xv6 的 user/epollweb.c——'
           '接受大量连接的通信逻辑、红黑树的作用、哪里阻塞', size=17, bold=True)

    LNX = '#34495e'
    XV6 = KERN
    rb = '← 红黑树插入'
    linux = [
        ('lfd = socket(AF_INET, SOCK_STREAM | SOCK_NONBLOCK, 0);', '', ''),
        ('bind(lfd, &addr, sizeof addr);  listen(lfd, SOMAXCONN);', '', ''),
        ('epfd = epoll_create1(0);', '', ''),
        ('ev.events = EPOLLIN;  ev.data.fd = lfd;', '', ''),
        ('epoll_ctl(epfd, EPOLL_CTL_ADD, lfd, &ev);', rb, TREE),
        ('for(;;){', '', ''),
        ('  n = epoll_wait(epfd, events, MAX, -1);', '← 唯一阻塞', RED),
        ('  for(i = 0; i < n; i++){', '', ''),
        ('    if(events[i].data.fd == lfd){', '', ''),
        ('      while((c = accept4(lfd, 0, 0, SOCK_NONBLOCK)) >= 0){', '', ''),
        ('        ev.events = EPOLLIN | EPOLLET;  ev.data.fd = c;', '', ''),
        ('        epoll_ctl(epfd, EPOLL_CTL_ADD, c, &ev);', rb, TREE),
        ('      }                      // errno == EAGAIN：队列空了', '', ''),
        ('    } else {', '', ''),
        ('      // ET：必须 read 到 EAGAIN，否则剩下的不再通知', '', ''),
        ('      handle(events[i].data.fd);   // 写满时 MOD 加 EPOLLOUT', '← MOD：查树', TREE),
        ('    }                        // 对端关闭：close(fd) 自动摘除', '', ''),
        ('  }', '', ''),
        ('}', '', ''),
    ]
    xv6 = [
        ('lfd = socket_listen(port, 16);  set_nonblocking(lfd);', '', ''),
        ('epfd = epoll_create();', '', ''),
        ('ev.events = EPOLLIN;  ev.data.fd = lfd;', '', ''),
        ('epoll_ctl(epfd, EPOLL_CTL_ADD, lfd, &ev);', rb, TREE),
        ('for(;;){', '', ''),
        ('  n = epoll_wait(epfd, events, 64, -1);', '← 唯一阻塞', RED),
        ('  for(i = 0; i < n; i++){', '', ''),
        ('    if(events[i].data.fd == lfd){ accept_all(); continue; }', '', ''),
        ('    c = conn_of(events[i].data.fd);   // 56 个槽线性找', '', ''),
        ('    r = service(c, events[i].events);', '', ''),
        ('    if(r <= 0) drop(c);        // DEL + close', '← DEL：rb_erase', TREE),
        ('  }', '', ''),
        ('}', '', ''),
        ('accept_all: while((fd = socket_accept(lfd)) >= 0){', '', ''),
        ('    set_nonblocking(fd);  epoll_ctl(ADD, fd, EPOLLIN); }', rb, TREE),
        ('service: read 到 -1 → parse 出完整请求 → write 到 -1', '', ''),
        ('    watch(c, 还没写完 ? EPOLLOUT : EPOLLIN);', '← MOD：查树', TREE),
        ('    // LT：没读完的数据下次 epoll_wait 还会报', '', ''),
    ]
    ya = code_box(s, 20, 48, 670, 'Linux 典型写法（非阻塞 + ET，与 man 7 epoll 的示例同一结构）',
                  LNX, linux)
    yb = code_box(s, 710, 48, 670, 'xv6：user/epollweb.c（单进程、非阻塞、LT、keep-alive）', XV6, xv6)
    y = max(ya, yb) + 16

    # -- differences
    s.rect(20, y, 1360, 236, fill='#fff', stroke='#999', rx=6)
    s.text(32, y + 22, '两边的差别', bold=True, size=14)
    cols = [(32, '项目'), (190, 'Linux 典型写法'), (720, 'xv6 epollweb')]
    for x, t in cols:
        s.text(x, y + 46, t, bold=True, size=12)
    rows = [
        ('监听', 'socket + bind + listen，SOCK_NONBLOCK', 'socket_listen(port, backlog) 一个调用，再 fcntl 设 O_NONBLOCK'),
        ('接受', 'accept4(…, SOCK_NONBLOCK) 循环到 EAGAIN', 'socket_accept 循环到 -1，每个新 fd 再 fcntl'),
        ('触发方式', '常用 EPOLLET：每次通知必须读 / 写到 EAGAIN', 'LT：读不完、写不完都会再报，逻辑更简单'),
        ('写满', 'write 返回 EAGAIN 时 MOD 加 EPOLLOUT', '只在发送队列（8 KiB）满时 MOD 成 EPOLLOUT，写完 MOD 回 EPOLLIN'),
        ('关闭', 'close(fd)：最后一个引用消失时内核自动摘除', 'DEL 再 close；只 close 也会自动摘除（本次改动后）'),
        ('错误', 'errno 区分 EAGAIN / EINTR / ECONNRESET', '只返回 -1，非阻塞时当作“暂时没有”'),
        ('找连接', '常把 data.ptr 指向连接结构，O(1)', 'data.fd + conn_of() 在 56 个槽里线性找'),
        ('上限', 'ulimit -n、内存，可到数十万', 'NOFILE 64 → MAXCONN 56；TCP 表 NTCP 48（监听占一个）'),
    ]
    for i, (a, b, c) in enumerate(rows):
        yy = y + 68 + i * 21
        s.text(32, yy, a, size=11.5)
        s.text(190, yy, b, size=11.5, fill=LNX)
        s.text(720, yy, c, size=11.5, fill=XV6)
    y += 250

    # -- sequence diagram, with the kernel call chain of each stage beside it
    py = y
    panel_idx = len(s.out)
    s.text(32, py + 24, '很多客户同时连进来：一次完整的通信过程（xv6，Linux 的顺序相同）'
           '——右边是每一步在内核里实际走的函数', bold=True, size=14)
    L = {'cli': 104, 'tcp': 288, 'ep': 522, 'proc': 786}
    heads = [('cli', '客户端 × N', 'curl，keep-alive', '#555'),
             ('tcp', '内核 TCP', 'net.c，NAPI 里收包', '#555'),
             ('ep', 'epoll 实例', '等待队列项 / 就绪队列 / 红黑树', READY),
             ('proc', 'epollweb 进程', '单线程', XV6)]
    for k, t, sub, c in heads:
        x = L[k]
        s.rect(x - 78, py + 36, 156, 40, fill='#fff', stroke=c, sw=1.4)
        s.text(x, py + 53, t, size=12, bold=True, anchor='middle', fill=c)
        s.text(x, py + 69, sub, size=10, anchor='middle', fill='#666')
    CX, CW = 948, 424          # call-chain column
    s.text(CX, py + 53, '函数调用链', size=12.5, bold=True, fill='#333')
    lx = CX + 76
    for label, col in [('查树', TREE), ('阻塞', RED), ('wq->lock', HASH),
                       ('ep->lock', READY), ('非阻塞返回', '#777')]:
        s.add(f'<rect x="{lx}" y="{py + 44}" width="9" height="9" fill="{col}"/>')
        s.text(lx + 13, py + 53, label, size=10, fill=col)
        lx += 24 + sum(13 if ord(ch) > 127 else 6.2 for ch in label)
    s.text(CX, py + 70, '收包按实板的 SDIO Wi-Fi（brcmfmac）；QEMU 用 usb-net，'
           'net_rx_dev 之后相同', size=10, fill='#666')
    life_idx = len(s.out)
    bands = []

    def arrow(a, b, yy, label, color='#555'):
        xa, xb = L[a], L[b]
        d = 6 if xb > xa else -6
        s.line(xa + d, yy, xb - d, yy, color=color, sw=1.4)
        s.text((xa + xb) / 2, yy - 5, label, size=10.5, fill=color, anchor='middle')

    def note(k, yy, lines, color, fill='#fff', w=236):
        x = L[k] - w / 2
        h = 6 + 15 * len(lines)
        s.rect(x, yy, w, h, fill=fill, stroke=color, rx=4)
        for i, t in enumerate(lines):
            s.text(x + 7, yy + 15 + i * 15, t, size=10.5, fill=color if color != '#999' else '#333')
        return h

    def bar(y1, y2, color, label=None, sub=()):
        x = L['proc']
        s.add(f'<rect x="{x - 5}" y="{y1}" width="10" height="{y2 - y1}" fill="{color}" opacity="0.8"/>')
        if label:
            s.text(x + 12, y1 + 15, label, size=10.5 if color == RED else 11, bold=True,
                   mono=color != RED, fill=RED if color == RED else XV6)
            for i, t in enumerate(sub):
                s.text(x + 12, y1 + 31 + i * 15, t, size=10.5, fill='#444')

    def chain(yy, title, ctx, lines):
        """One stage's call chain; lines are (text, mark, markcolor)."""
        h = 28 + 15 * len(lines) + 4
        s.rect(CX, yy, CW, h, fill='#fff', stroke='#aaa', rx=5)
        s.text(CX + 8, yy + 17, title, size=11.5, bold=True, fill='#222')
        s.text(CX + CW - 8, yy + 17, ctx, size=10, fill='#777', anchor='end')
        for i, (t, mark, mc) in enumerate(lines):
            ly = yy + 34 + i * 15
            if mc in (RED, TREE):
                bg = '#fdecea' if mc == RED else '#eaf6ee'
                s.add(f'<rect x="{CX + 3}" y="{ly - 11}" width="{CW - 6}" height="14" fill="{bg}"/>')
            s.text(CX + 8, ly, t, size=10.3, mono=True)
            if mark:
                s.text(CX + CW - 8, ly, mark, size=10, fill=mc, bold=True, anchor='end')
        return yy + h

    stage = {}

    def begin(yy, title, ctx, lines):
        stage['top'] = yy - 16
        stage['end'] = chain(yy - 12, title, ctx, lines)

    def end(cur):
        """Close the stage: leave room for its chain box, record its band."""
        cur = max(cur, stage['end'] + 6)
        bands.append((stage['top'], cur - 4))
        return cur + 12

    c = py + 104
    t0 = c - 12
    # ① handshake completes: the listener becomes readable
    begin(c, '① 握手完成 → 通知监听 socket', '中断 → brcmf0_wq', [
        ('IRQ 62：devintr → arasan_sdio_irq', '中断', '#777'),
        ('  关 CARD_INT → brcmfmac_sdio_irq', '', ''),
        ('  → napi_schedule → queue_work(brcmf0_wq)', '', ''),
        ('brcmf0_wq：napi_workfn → brcmf_napi_poll', '', ''),
        ('  → brcmf_rx_dispatch_locked：SDPCM 读帧', 'brcmf_bus.lock', '#777'),
        ('  放锁 → net_rx_dev → tcp_rx', '', ''),
        ('    SYN_RCVD 收到 ACK → 进 acceptq', '', ''),
        ('  → tcp_wake_poll(listener) → wake_up_poll', 'wq->lock', HASH),
        ('    → ep_poll_callback(lfd 的 wait 项)', '', ''),
        ('      → ep_queue_locked → wakeup(ep)', 'ep->lock', READY),
    ])
    arrow('cli', 'tcp', c, '① N 个连接同时 SYN')
    c += 6 + note('tcp', c + 6, ['握手完成，排进监听 socket', '的 accept 队列（backlog）'], '#999', w=200)
    c += 18
    arrow('tcp', 'ep', c, 'wake_up_poll(监听连接的队列)', HASH)
    c += 6 + note('ep', c + 6, ['队列上 lfd 的项回调 ep_poll_callback', '→ 就绪队列 [lfd] → wakeup(ep)'], READY, '#fffbe6')
    c = end(c + 10)
    # ② epoll_wait wakes up and returns lfd
    begin(c, '② epoll_wait 醒来，返回 lfd', '进程上下文', [
        ('usertrap → syscall → sys_epoll_wait', '', ''),
        ('  → epollwait：mutex_lock(&ep->mtx)', '', ''),
        ('    rdllist 空 → mutex_unlock', '', ''),
        ('    → sleep(ep, &ep->lock)', '阻塞', RED),
        ('    ← wakeup(ep)；再 mutex_lock，摘 rdllist', '不查树', READY),
        ('    → filepoll(…, 0) → socket_poll → net_tcp_poll', '只问', '#777'),
        ('    → copyout(events) → 返回 1', '', ''),
    ])
    arrow('ep', 'proc', c, '② 返回 1 个事件：lfd', READY)
    bar(t0, c, RED, '睡在 epoll_wait(-1)')
    t0 = c
    c = end(c + 8)
    # accept_all: accept until -1, ADD each new fd
    begin(c, 'accept_all()：接受 + epoll_ctl(ADD)', '进程上下文', [
        ('sys_socket_accept → net_tcp_accept(h, 1)', '', ''),
        ('  acceptq 空 → 返回 -1，不 sleep', '非阻塞', '#777'),
        ('  → filealloc → fdalloc：新 fd', '', ''),
        ('sys_epoll_ctl(ADD) → fdget → epollctl', '', ''),
        ('  mutex_lock(&ep->mtx) → ep_find', '查重', TREE),
        ('  kmalloc → ep_rb_insert → rb_insert_color', '插入', TREE),
        ('  ep_attach → net_tcp_poll → poll_wait', 'wq->lock', HASH),
        ('  ep_queue_locked：先报一次当前状态', 'ep->lock', READY),
    ])
    arrow('proc', 'ep', c, 'socket_accept × N 直到 -1，每个 epoll_ctl(ADD)', TREE)
    c += 6 + note('ep', c + 6, ['红黑树插入 N 次，每次 O(log n)', 'wait 项挂到新连接的队列，入队一次'], TREE, '#eaf6ee')
    c += 12
    bar(t0, c, TREE, 'accept_all()')
    t0 = c
    c = end(c)
    # ③④ requests arrive, one epoll_wait returns k of them
    begin(c, '③④ 请求到达 → 一次返回 k 个', 'brcmf0_wq → 进程', [
        ('brcmf0_wq：同 ① … → tcp_rx：数据进 c->rx', '', ''),
        ('  → tcp_wake_poll(c) → ep_poll_callback', '这条连接的队列', HASH),
        ('    → ep_queue_locked → wakeup(ep)', 'ep->lock', READY),
        ('epollwait 同 ②：每项 filepoll 一次', '不查树', READY),
        ('  LT 项仍就绪 → 重新挂回 rdllist 尾部', '', ''),
    ])
    arrow('cli', 'tcp', c, '③ 若干连接发 GET')
    c += 24
    arrow('tcp', 'ep', c, 'wake_up_poll(c 的队列) × k', HASH)
    c += 6 + note('ep', c + 6, ['就绪队列 [c7, c3, c12, …]', '不查树：唤醒走连接的等待队列'], READY, '#fffbe6')
    c += 20
    arrow('ep', 'proc', c, '④ 一次返回 k 个（实测最多 39）', READY)
    bar(t0, c, RED, '睡在 epoll_wait(-1)')
    t0 = c
    c = end(c + 8)
    # ⑤ service: read, write, and MOD to EPOLLOUT when the send queue is full
    begin(c, '⑤ service()：读、写、MOD', '进程上下文', [
        ('sys_read → fileread → socket_fread', '', ''),
        ('  → net_tcp_read(…, nonblock)：没数据 -1', '非阻塞', '#777'),
        ('sys_write → filewrite → socket_fwrite', '', ''),
        ('  → net_tcp_write：copyin 进 txq', '', ''),
        ('    → tcp_start_queued_locked；满了 -1', '非阻塞', '#777'),
        ('sys_epoll_ctl(MOD) → epollctl → ep_find', '查树', TREE),
        ('  改 events → ep_queue_locked', 'ep->lock', READY),
    ])
    arrow('proc', 'tcp', c, 'read 到 -1 → parse → write → 发送队列', '#555')
    c += 22
    arrow('tcp', 'cli', c, 'HTTP/1.1 200 OK', '#555')
    c += 6 + note('tcp', c + 6, ['/big：发送队列 8 KiB 满，', 'write 返回 -1'], '#999', w=200)
    c += 22
    arrow('proc', 'ep', c, '⑤ watch(c, EPOLLOUT) = epoll_ctl(MOD)', TREE)
    c += 6 + note('ep', c + 6, ['红黑树查找 O(log n)，改 events'], TREE, '#eaf6ee')
    c += 8
    bar(t0, c, TREE, 'service() × k', ['read / parse / write'])
    t0 = c
    c = end(c)
    # the peer ACKs: EPOLLOUT, write the rest, MOD back to EPOLLIN
    begin(c, '对端 ACK → EPOLLOUT → 写完 MOD 回去', 'brcmf0_wq → 进程', [
        ('brcmf0_wq：… → tcp_rx：累计 ACK，txq 腾出', '', ''),
        ('  → tcp_wake_poll(c) → … → wakeup(ep)', '', ''),
        ('epollwait 返回 EPOLLOUT', '', ''),
        ('write 剩下的；sys_epoll_ctl(MOD) → ep_find', '查树', TREE),
    ])
    arrow('tcp', 'ep', c, '对端 ACK，队列腾出空间 → wake_up_poll', HASH)
    c += 22
    arrow('ep', 'proc', c, 'EPOLLOUT', READY)
    bar(t0, c, RED, '睡')
    t0 = c
    c += 22
    arrow('proc', 'tcp', c, '写剩下的；watch(c, EPOLLIN) = MOD', '#555')
    c += 8
    bar(t0, c, TREE)
    t0 = c
    c = end(c)
    # ⑥ the client closes: read returns 0, DEL + close
    begin(c, '⑥ 客户端关闭：DEL + close', 'brcmf0_wq → 进程', [
        ('brcmf0_wq：tcp_rx 收到 FIN → tcp_wake_poll(c)', '', ''),
        ('sys_read → … → net_tcp_read 返回 0', '', ''),
        ('sys_epoll_ctl(DEL) → epollctl → ep_find', '查树', TREE),
        ('  → ep_remove：remove_wait_queue', 'wq->lock', HASH),
        ('    → ep_unqueue_locked', 'ep->lock', READY),
        ('    → rb_erase → kfree', '删除', TREE),
        ('sys_close → fileclose → eventpoll_release', '已无监视项', '#777'),
        ('  → socket_release → net_tcp_close：发 FIN', '', ''),
    ])
    arrow('cli', 'tcp', c, '⑥ 客户端关闭：FIN')
    c += 22
    arrow('tcp', 'ep', c, 'wake_up_poll', HASH)
    c += 22
    arrow('ep', 'proc', c, 'EPOLLIN', READY)
    bar(t0, c, RED, '睡')
    t0 = c
    c += 22
    arrow('proc', 'ep', c, 'read 返回 0 → drop()：epoll_ctl(DEL) + close', TREE)
    c += 6 + note('ep', c + 6, ['摘 wait 项、rb_erase、kfree'], TREE, '#eaf6ee', w=200)
    c += 6
    bar(t0, c, TREE)
    bar(c, c + 26, RED, '回到 epoll_wait(-1)')
    c = max(c + 34, stage['end'] + 6)
    bands.append((stage['top'], c - 4))
    c += 10
    ph = c - py
    for k in L:
        s.out.insert(life_idx, f'<line x1="{L[k]}" y1="{py + 76}" x2="{L[k]}" y2="{c - 8}" '
                               f'stroke="#bbb" stroke-width="1" stroke-dasharray="3,3"/>')
    for i, (b1, b2) in reversed(list(enumerate(bands))):
        fill = '#eef2f6' if i % 2 == 0 else '#fafafa'
        s.out.insert(panel_idx, f'<rect x="24" y="{b1}" width="1352" height="{b2 - b1}" '
                                f'rx="4" fill="{fill}"/>')
    s.out.insert(panel_idx, f'<rect x="20" y="{py}" width="1360" height="{ph}" rx="8" '
                            f'fill="#fafafa" stroke="#999" stroke-width="1"/>')

    # -- red-black tree panel, below the sequence
    x0, ty = 20, py + ph + 16
    th = 266
    s.rect(x0, ty, 1360, th, fill='#f1f9f3', stroke=TREE, rx=8)
    s.text(x0 + 14, ty + 24, '红黑树在这里做什么', bold=True, size=14, fill=TREE)
    s.text(x0 + 14, ty + 44, '接受 6 个连接后的树（键 = (file, fd)）', size=11, fill='#444')
    tx, ty2 = x0 + 10, ty + 4
    nodes = [(tx + 205, ty2 + 60, 'fd 7', 'B'),
             (tx + 105, ty2 + 118, 'fd 3 lfd', 'B'), (tx + 305, ty2 + 118, 'fd 9', 'B'),
             (tx + 55, ty2 + 176, 'fd 5', 'R'), (tx + 155, ty2 + 176, 'fd 6', 'R'),
             (tx + 255, ty2 + 176, 'fd 8', 'R'), (tx + 355, ty2 + 176, 'fd 10', 'R')]
    for (xa, ya, _, _), (xb, yb2, _, _) in [(nodes[0], nodes[1]), (nodes[0], nodes[2]),
                                            (nodes[1], nodes[3]), (nodes[1], nodes[4]),
                                            (nodes[2], nodes[5]), (nodes[2], nodes[6])]:
        s.line(xa, ya + 30, xb, yb2, color=TREE, arrow=False, sw=1.5)
    for xn, yn, t, col in nodes:
        fc = '#2b2b2b' if col == 'B' else RED
        s.rect(xn - 40, yn, 80, 30, fill=fc, stroke=fc, rx=15)
        s.text(xn, yn + 20, t, size=11, fill='#fff', bold=True, anchor='middle', mono=True)
    s.text(x0 + 14, ty + 238, '图中按 fd 排只是示意；实际按 file 指针，再按 fd。', size=10.5, fill='#666')

    items = [
        ('用到树', TREE, [
            'ADD：accept_all 每接一个连接插入一次（测试 41 次）',
            'MOD：watch() 在 EPOLLIN 和 EPOLLOUT 之间切换',
            'DEL：drop() 里 rb_erase；只 close 也会查树摘除',
        ]),
        ('不用树', READY, [
            '事件到达：连接的等待队列回调 ep_poll_callback，挂就绪队列',
            'epoll_wait：只摘就绪队列，259 次 wait 没碰过树',
        ]),
        ('为什么要树', KERN, [
            'n 个监视项，树高 ≤ 2·log2(n+1)：41 项最多比较约 10 次',
            '旧实现是 16 个槽的数组，40 个连接根本放不下',
            'ctl 要按 (file, fd) 查重、查找、删除，树让它不随 n 线性变慢',
        ]),
        ('Linux 相同', LNX, [
            'ep_find() 只在 epoll_ctl 里查红黑树；事件由文件的 wait queue',
            '回调 ep_poll_callback 挂进 rdllist，epoll_wait 也只看 rdllist',
        ]),
        ('测试里树的大小', '#555', [
            '开始 1 个（lfd）→ 40 个连接同时打开时 41 个',
            '→ 客户端全部关闭、drop() 之后回到 1 个',
            '一次 epoll_wait 最多返回过 39 个事件（/stats 的 maxbatch）',
        ]),
        ('用户态那张表', XV6, [
            'conn_of() 在 epollweb 自己的 conns[56] 里线性找，',
            '和内核的树无关；Linux 程序常用 data.ptr 省掉这一步',
        ]),
    ]
    for col, group in enumerate((items[:3], items[3:])):
        gx = x0 + 450 + col * 460
        yy = ty + 30
        for h, c, ls in group:
            s.text(gx, yy, h, size=12.5, bold=True, fill=c)
            yy += 18
            for t in ls:
                s.text(gx + 8, yy, '· ' + t, size=10.8, fill='#333')
                yy += 17
            yy += 8

    # -- blocking strip
    y = ty + th + 16
    s.rect(20, y, 1360, 150, fill='#fdecea', stroke=RED, rx=8)
    s.text(32, y + 24, '哪里阻塞', bold=True, size=14, fill=RED)
    cols3 = [
        (32, RED, '会阻塞（进程睡眠）', [
            'epoll_wait(epfd, …, -1)：两边都只有这一处',
            'xv6 睡在 sleep(ep, &ep->lock)；Linux 睡在 ep->wq 上',
            '被通知入队、kill、超时或 epoll 关闭叫醒',
        ]),
        (480, TREE, '不阻塞，立即返回', [
            'accept4 / socket_accept：没有连接 → EAGAIN / -1',
            'read：没有数据 → EAGAIN / -1；对端关闭 → 0',
            'write：发送队列满 → EAGAIN / -1，改等 EPOLLOUT',
            'epoll_ctl：只可能很短地等 ep->mtx',
        ]),
        (930, KERN, '容易踩的坑', [
            '忘了 O_NONBLOCK：accept_all 最后一次 socket_accept',
            '会睡住，整个单线程服务器卡死，别的连接都没人管',
            'ET 没读到 EAGAIN：剩下的数据不会再通知',
            'xv6 没有 select；poll() 每次调用都要挂、摘全部 fd 的队列',
        ]),
    ]
    for x, c, h, ls in cols3:
        s.text(x, y + 50, h, size=12.5, bold=True, fill=c)
        for i, t in enumerate(ls):
            s.text(x, y + 72 + i * 18, t, size=11, fill='#333')
    s.h = y + 166
    return s.render().replace('<svg xmlns=', '<svg xml:space="preserve" xmlns=', 1)


def main():
    os.makedirs(IMG, exist_ok=True)
    figs = {'epoll-structures': structures(), 'epoll-flows': flows(),
            'epoll-blocking-locks': blocking(), 'epoll-webserver': webserver()}
    for name, svg in figs.items():
        path = os.path.join(IMG, name + '.svg')
        with open(path, 'w', encoding='utf-8') as f:
            f.write(svg)
        print('wrote', os.path.relpath(path, ROOT))
    if '--book' in sys.argv:
        os.makedirs(BOOK_FIG, exist_ok=True)
        for name in figs:
            src = os.path.join(IMG, name + '.svg')
            dst = os.path.join(BOOK_FIG, name + '.pdf')
            subprocess.run(['rsvg-convert', '-f', 'pdf', src, '-o', dst], check=True)
            print('wrote', os.path.relpath(dst, ROOT))


if __name__ == '__main__':
    main()
