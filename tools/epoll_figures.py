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


def main():
    os.makedirs(IMG, exist_ok=True)
    figs = {'epoll-structures': structures(), 'epoll-flows': flows()}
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
