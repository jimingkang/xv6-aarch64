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
HASH = '#2c6fb7'      # source hash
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
    s.text(20, 30, 'epoll 的数据结构：每个 epitem 同时挂在三处——红黑树、就绪队列、事件源哈希',
           size=17, bold=True)

    # -- left: fd table and struct epoll
    s.rect(20, 50, 310, 222, fill='#eaf2fb', stroke=HASH)
    s.text(32, 70, '进程的 fd 表（files_struct，NOFILE = 64）', bold=True, fill=HASH)
    rows = [('3', 'epfd', '→ struct file (FD_EPOLL)', True),
            ('4', '监听 socket', 'TCP 句柄 1', False),
            ('5', '客户端 socket', 'TCP 句柄 2', False),
            ('6', '管道读端', 'struct pipe', False),
            ('7', 'pty 主端', 'struct pty', False),
            ('8', '客户端 socket', 'TCP 句柄 3', False)]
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
    s.text(580, 472, '通知挂到队尾，epoll_wait 从队头摘；on_ready 防止重复入队', size=11,
           fill='#555', anchor='middle')

    # -- struct epitem
    s.rect(350, 490, 460, 160, fill='#fff', stroke='#888')
    s.text(362, 510, 'struct epitem（kmalloc，每个监视项一个）', bold=True)
    ef = [(TREE, 'rbn', 'parent / left / right / color：挂在 ep->rbr'),
          (READY, 'rdllink, on_ready', '挂在 ep->rdllist'),
          (HASH, 'hnext, hpprev', '挂在 ep_src_hash 的一个桶'),
          (HASH, 'srctype, srcval', '事件源：SOCKET 句柄 / PTY 端 / FILE 指针'),
          ('#888', 'ep, file, fd', 'file 不持引用：最后一次 close 时自动摘除'),
          ('#888', 'events, data', 'ADD / MOD 给的掩码和用户数据')]
    for i, (c, f, d) in enumerate(ef):
        y = 532 + i * 19
        s.rect(362, y - 10, 8, 8, fill=c, stroke=c, rx=1)
        s.text(376, y - 2, f, mono=True, size=11)
        s.text(512, y - 2, d, size=11, fill='#444')

    # -- right: sources and hash
    s.rect(830, 50, 350, 150, fill='#f4f4f4', stroke='#999')
    s.text(842, 70, '事件源 → 通知函数（驱动在状态变化时调用）', bold=True)
    srcs = [('TCP 连接', 'epollnotify_socket(句柄)', 'net.c tcp_epollnotify'),
            ('管道一端', 'epollnotify_file(file)', 'pipewrite / piperead / close'),
            ('pty 一端', 'epollnotify_pty(pt, master)', 'pty.c'),
            ('evdev 客户端', 'epollnotify_file(file)', 'input.c，一帧报告结束')]
    for i, (a, f, w) in enumerate(srcs):
        y = 92 + i * 27
        s.text(842, y, a, size=12)
        s.text(930, y, f, size=11, mono=True, fill=HASH)
        s.text(930, y + 12, w, size=9, fill='#777')
    s.line(1005, 200, 1005, 226, color=HASH)
    s.text(1012, 218, '按 (srctype, srcval) 选桶', size=11, fill=HASH)

    s.rect(830, 228, 350, 300, fill='#eef4fb', stroke=HASH)
    s.text(842, 248, 'ep_src_hash[64]：全局，ep_src_lock 保护', bold=True, fill=HASH)
    buckets = [('7', [('A', 'SOCKET 1')]),
               ('19', [('B', 'SOCKET 2')]),
               ('33', [('C', 'FILE f_pipe'), ('X', '另一个 epoll')]),
               ('41', []),
               ('50', [('D', 'PTY pt|1')]),
               ('58', [('E', 'SOCKET 3')])]
    for i, (b, chain) in enumerate(buckets):
        y = 262 + i * 38
        s.rect(842, y, 46, 28, fill='#fff', stroke=HASH, rx=3)
        s.text(865, y + 19, '[' + b + ']', size=11, mono=True, anchor='middle')
        x = 902
        prev = 888
        for k, lab in chain:
            s.line(prev, y + 14, x - 2, y + 14, color=HASH)
            fill = '#fff3c4' if k in ready else ('#eee' if k == 'X' else '#fff')
            s.rect(x, y, 118, 28, fill=fill, stroke=HASH, rx=3)
            s.text(x + 8, y + 18, k + '  ' + lab, size=11)
            prev = x + 118
            x += 136
        if not chain:
            s.text(902, y + 19, '空', size=11, fill='#999')
    s.text(842, 498, '通知只走一个桶，不再扫描全部 epoll 的全部监视项；', size=11, fill='#444')
    s.text(842, 516, '同一个源可以被多个 epoll 实例监视（C 和 X）。', size=11, fill='#444')

    # -- bottom: locks and legend
    s.rect(20, 660, 1160, 126, fill='#fafafa', stroke='#999')
    s.text(32, 682, '三把锁，从外到内（A → B 表示持 A 再拿 B）', bold=True)
    chain = [('ep->mtx', 'mutex', '树、epitem 的字段与寿命；', 'ctl、wait、release 持有', TREE),
             ('ep_src_lock', 'spinlock', '事件源哈希；', '通知可在中断里拿', HASH),
             ('ep->lock', 'spinlock', '就绪队列、nready；', 'wait 睡在 ep 上', READY),
             ('p->lock', 'spinlock', 'sleep / wakeup', '', '#888')]
    for i, (n, t, d1, d2, c) in enumerate(chain):
        x = 40 + i * 285
        s.rect(x, 694, 230, 64, fill='#fff', stroke=c, sw=1.5)
        s.text(x + 10, 714, n, mono=True, bold=True, fill=c, size=13)
        s.text(x + 120, 714, t, size=11, fill='#777')
        s.text(x + 10, 734, d1, size=11)
        s.text(x + 10, 750, d2, size=11, fill='#555')
        if i < 3:
            s.line(x + 232, 726, x + 283, 726, color='#555')
    s.text(32, 778, '源自己的锁（TCP 的 c->lock、pi->lock、pt->lock）→ ep_src_lock → ep->lock；'
           'f_op->poll() 只在持 ep->mtx 时调用，它去拿源锁时不持任何 epoll 自旋锁，所以不会和通知路径反向。',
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
             ('ep_src_lock', 'src_key(file) 算出源，', '挂进对应的哈希桶'),
             ('ep->lock：入队尾', '下一次 wait 先看一次', '它的当前状态')], TREE)
    s.text(1170, 140, 'MOD 改 events/data 后也入队；DEL = ep_remove', size=11, fill='#555',
           anchor='end')

    # 2 notify
    lane(s, 162, 104, '② 事件到达', '任意上下文：中断、', HASH, '#eef4fb')
    s.text(34, 222, 'kworker；可能持着', size=11, fill='#555')
    s.text(34, 238, '源自己的锁', size=11, fill='#555')
    row(182, [('源状态改变', 'TCP 收到段 / 连接建立、', '管道读写、pty 输出、按键'),
              ('epollnotify_*(源)', 'socket → 句柄', 'pty → (pt, 端)，其余 → file'),
              ('ep_src_lock', '只看一个桶里', 'srctype、srcval 都相同的'),
              ('it->ep->lock', '不在队列 → 挂到队尾', 'wakeup(ep)')], HASH)
    step(s, X0 + 4 * (W + G), 182, W, H, '只搬指针', '不调 f_op->poll、', HASH,
         '#fffbe6', '不分配内存、不睡眠')

    # 3 wait
    lane(s, 278, 250, '③ epoll_wait', '进程上下文', READY, '#fffbe6')
    row(298, [('mutex_lock(ep->mtx)', '持有期间 epitem 不会被', '释放，file 也还活着'),
              ('预算 = nready', '每个就绪项最多看一次，', 'LT 放回的不会无限循环'),
              ('ep->lock：摘队头', 'on_ready = 0', '放 ep->lock'),
              ('f_op->poll(file)', '只持 ep->mtx；poll 会拿', 'c->lock、pi->lock'),
              ('有事件 → out[]', '攒满 16 个 copyout 一次', '到 maxevents 为止')], READY)
    y2 = 400
    cx = [X0 + i * (W + G) for i in range(5)]
    step(s, cx[4], y2, W, H, 'LT 且仍就绪', '放回队尾，下次还会报；', READY, '#fff',
         'ET：不放回，等新通知')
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
              ('eventpoll_release(f)', 'ep_src_lock 下找', 'file == f 的 epitem'),
              ('mutex_lock(它的 mtx)', '等正在 poll 这个 file', '的 epoll_wait 用完'),
              ('ep_remove', '出哈希、出就绪队列、', 'rb_erase、kfree'),
              ('f_op->release', '真正关闭管道端 / socket', '对端读到 EOF')], KERN)

    # bottom: old vs new
    s.rect(20, 660, 1160, 210, fill='#fafafa', stroke='#999')
    s.text(34, 682, '与旧实现对照', bold=True, size=14)
    cols = [(34, '项目'), (230, '旧：定长数组'), (700, '新：红黑树 + 源哈希')]
    for x, t in cols:
        s.text(x, 706, t, bold=True, size=12)
    rows = [('监视项', '每个 epoll 16 个槽，按 fd 线性查找', '红黑树，键 (file, fd)，数量只受内存限制'),
            ('事件通知', '扫描全部 16 个 epoll × 16 个槽，拿 16 次锁', '按源选一个桶，只看相关 epitem'),
            ('就绪队列', '16 项数组，出队时整体前移', '循环双链表，O(1) 入队、出队、删除'),
            ('带超时等待', '睡在 &ticks，最迟 100 ms 后才发现事件', '睡在 ep，事件入队立即唤醒（实测 20 ms 事件 21 ms 返回）'),
            ('kill', 'epoll_wait(-1) 醒了又睡，杀不掉', '睡前检查 killed，返回 -1'),
            ('文件引用', 'filedup 持引用：close(fd) 关不掉管道和 socket', '不持引用；最后一次 close 自动摘除'),
            ('ET', '只在 poll 掩码变化时报', '每次通知后再报一次（与 Linux 相同）')]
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

    MTX, SRC, EPL, SRCL, PL = TREE, HASH, READY, KERN, '#777'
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
         [('ep->mtx', MTX), ('ep_src_lock', SRC), ('ep->lock', EPL)],
         'fdget 先在 files->lock 下钉住目标 file（多线程时）',
         (SLEEP_SHORT, '可能短暂睡'), '等 ep->mtx（别的线程在 ctl / 扫描）；copyin 缺页'),
        ('事件通知', 'kworker / 进程',
         [('源锁', SRCL), ('ep_src_lock', SRC), ('ep->lock', EPL), ('p->lock', PL)],
         '源锁：TCP c->lock、evdev dev->lock、ptyclose pt->lock；管道放锁后才通知',
         (NOSLEEP, '从不睡'), '只搬指针 + wakeup(ep)；可在任何上下文调用'),
        ('epoll_wait 扫描', '进程',
         [('ep->mtx', MTX), ('ep->lock', EPL)],
         '放 ep->lock 后 poll：ep->mtx → c->lock / pi->lock / pt->lock / dev->lock',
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
         [('ep_src_lock', SRC), ('ep->mtx', MTX), ('ep_src_lock', SRC), ('ep->lock', EPL)],
         '不持 ftable.lock；先在 ep_src_lock 下找，放掉，再拿 ep->mtx',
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
            x = chip(s, x, y + 8, 'ep_src_lock', SRC)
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
        'src': (240, yb + 56, '源锁', 'c->lock pi->lock pt->lock dev->lock', SRCL),
        'eps': (420, yb + 170, 'ep_src_lock', 'spinlock', SRC),
        'epl': (420, yb + 300, 'ep->lock', 'spinlock', EPL),
        'pl': (540, yb + 368, 'p->lock', 'sleep/wakeup', PL),
    }
    BW, BH = 150, 46
    for k, (x, y, t, sub, c) in N.items():
        w = 230 if k == 'src' else BW
        s.rect(x, y, w, BH, fill='#fff', stroke=c, sw=1.8)
        s.text(x + 8, y + 19, t, size=13, bold=True, mono=True, fill=c)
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

    edge('mtx', 'src', 'wait 里 f_op->poll', MTX, lx=-62, ly=-2)
    edge('mtx', 'eps', 'ctl ADD / ep_remove', MTX, ly=-6)
    edge('mtx', 'epl', 'ctl / wait 出入队', MTX, lx=10, ly=-8)
    edge('src', 'eps', '通知（持源锁）', SRCL, lx=48, ly=-2)
    edge('eps', 'epl', '通知 / rekey', SRC, lx=40)
    edge('tbl', 'epl', 'epoll_create', SRCL, ly=-6)
    edge('epl', 'pl', 'wakeup / sleep', EPL, lx=62, ly=0)
    s.text(34, yb + 404, '没有边指向 ep->mtx：持任何自旋锁时都不拿睡眠锁。', size=11, fill='#444')
    s.text(34, yb + 424, '源锁和 ep->lock 之间只有一个方向：poll 时只持 ep->mtx，不持 ep->lock。', size=11,
           fill='#444')

    # -- panel C: key points
    xc = 740
    s.rect(xc, yb, 440, 440, fill='#fdf3e6', stroke=KERN, rx=8)
    s.text(xc + 14, yb + 24, '要点', bold=True, size=14, fill=KERN)
    pts = [
        ('只有一个真正的阻塞点', 'sleep(ep, &ep->lock)。睡之前先放 ep->mtx，所以'),
        ('', '睡着时不持有任何 epoll 的锁，ctl 和 close 照常进行。'),
        ('不丢唤醒', '检查 nready 和 sleep 都在 ep->lock 下；通知方要拿'),
        ('', '同一把 ep->lock 才能入队并 wakeup(ep)。'),
        ('通知从不睡', '只拿自旋锁、搬指针、不分配内存、不调 poll，'),
        ('', '所以能在 kworker、持源锁甚至中断里调用。'),
        ('自旋锁关中断', 'acquire 里 push_off：时钟中断里的 epoll_timer_tick'),
        ('', '不会在同一个核上撞上被打断的 ep->lock 持有者。'),
        ('mutex 只做两件事', '让 poll 能拿源锁（避开 AB-BA），并保证 poll 时'),
        ('', 'epitem 和 file 不被 close 释放。'),
        ('持 mutex 可以睡', 'copyout 缺页时会睡，只挡住同一实例的 ctl / close，'),
        ('', '不挡通知：通知不拿 mutex，事件照样入队。'),
        ('select', 'xv6 没有 select；poll() 每 100 ms 轮询一遍。'),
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
    chip(s, 900, yl - 4, 'ep_src_lock', SRC)
    chip(s, 1005, yl - 4, 'ep->lock', EPL)
    chip(s, 1085, yl - 4, '源锁', SRCL)
    return s.render()


def main():
    os.makedirs(IMG, exist_ok=True)
    figs = {'epoll-structures': structures(), 'epoll-flows': flows(),
            'epoll-blocking-locks': blocking()}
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
