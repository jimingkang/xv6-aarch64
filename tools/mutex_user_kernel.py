#!/usr/bin/env python3
"""Draw doc/readme/images/mutex-user-vs-kernel.svg: the user-space mutex
(a ksync object, kernel/core/sync.c) next to the kernel mutex
(kernel/core/mutex.c) -- how each is reached, what each looks like in
memory, what happens when P1 unlocks with P2 and P3 waiting, a row-by-row
comparison with the reason for each difference, and the spinlock +
sleep/wakeup core the two share.

Run: python3 tools/mutex_user_kernel.py
"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from epoll_figures import Svg, IMG, RED, HASH, TREE, READY, KERN  # noqa: E402

W = 1600
UC, UF = HASH, '#e8f0fa'        # user ksync side
KC, KF = KERN, '#fdf1e1'        # kernel mutex side
LX, RX, CW = 20, 816, 764       # left / right column x and width
STATE = {
    'run': ('#b9dbb8', '运行', '#1b4d1b'),
    'hold': (TREE, '持锁', '#fff'),
    'sleep': ('#cfcfcf', '睡眠', '#333'),
    'ready': ('#f2d16b', '就绪', '#5a4500'),
}


def section(s, y, title, sub=''):
    s.add(f'<rect x="14" y="{y}" width="{W - 28}" height="30" rx="4" fill="#f1f1f1"/>')
    s.text(26, y + 21, title, size=14.5, bold=True, fill='#222')
    if sub:
        tw = sum(15 if ord(c) > 0x2000 else 8.5 for c in title)
        s.text(26 + tw + 18, y + 21, sub, size=11.5, fill='#666')
    return y + 42


def col_head(s, x, y, text, col, fill):
    s.rect(x, y, CW, 30, fill=fill, stroke=col, sw=1.4)
    s.text(x + 12, y + 20, text, size=13, bold=True, fill=col)


def box(s, x, y, w, h, head, ref, lines, col, fill):
    s.rect(x, y, w, h, fill=fill, stroke=col, sw=1.2, rx=6)
    s.text(x + 10, y + 17, head, size=11.5, bold=True, fill=col)
    if ref:
        s.text(x + w - 10, y + 17, ref, size=10, fill='#777', anchor='end', mono=True)
    for i, (t, mono) in enumerate(lines):
        s.text(x + 14, y + 36 + i * 17, t, size=11 if mono else 11, mono=mono,
               fill='#222' if mono else '#555')


# ---------------------------------------------------------------- part 1

def call_paths(s, y):
    y = section(s, y, '① 怎么走到加锁代码', '用户态每次都要陷入内核；内核代码直接调用函数')
    col_head(s, LX, y, '用户态 mutex（ksync 对象，kernel/core/sync.c）', UC, UF)
    col_head(s, RX, y, '内核 mutex（kernel/core/mutex.c）', KC, KF)
    y += 42
    bw, bh, gap = CW, 58, 20
    # user chain
    ly = y
    box(s, LX, ly, bw, bh, '用户进程 P2（EL0）', 'user/sync.h:26', [
        ('mutex_t lock;  mutex_lock(&lock);   →   sync_wait(lock)', True),
        ('mutex_t 就是 int：一个句柄，不是结构体', False)], '#555', '#f7f7f7')
    ly += bh
    s.add(f'<line x1="{LX}" y1="{ly + gap / 2}" x2="{LX + bw}" y2="{ly + gap / 2}" '
          f'stroke="{RED}" stroke-width="1.3" stroke-dasharray="6,4"/>')
    s.add(f'<rect x="{LX + 24}" y="{ly + 1}" width="330" height="18" fill="#fff"/>')
    s.text(LX + 30, ly + 15, 'svc #0：EL0 → EL1，没有竞争也要陷入一次', size=11, bold=True,
           fill=RED)
    ly += gap
    box(s, LX, ly, bw, bh, 'sys_sync_wait', 'kernel/core/sysproc.c:261', [
        ('argint(0, &handle)   →   ksync_wait(handle)', True),
        ('从陷入帧里取出用户传来的整数', False)], UC, UF)
    s.line(LX + bw / 2, ly - gap + 2, LX + bw / 2, ly - 1, color=UC)
    ly += bh + gap
    box(s, LX, ly, bw, bh, 'ksync_wait → getobject', 'kernel/core/sync.c:105 / :54', [
        ('idx = (handle & 0xff) - 1;  gen = handle >> 8;  acquire(&o->lock);', True),
        ('槽位没在用，或者 generation 对不上 → 返回 -1（句柄过期）', False)], UC, UF)
    s.line(LX + bw / 2, ly - gap, LX + bw / 2, ly - 1, color=UC)
    ly += bh + gap
    box(s, LX, ly, bw, bh, '等待循环', 'sync.c:115-123', [
        ('o->waiters++;  while(o->value == 0){ if(killed) return -1; sleep(o, &o->lock); }', True),
        ('o->value--;  o->owner = pid;  o->waiters--;  release(&o->lock);', True)], UC, UF)
    s.line(LX + bw / 2, ly - gap, LX + bw / 2, ly - 1, color=UC)
    ly += bh
    # kernel chain
    ry = y
    box(s, RX, ry, bw, bh, '内核代码（已经在 EL1）', 'file.c / epoll.c', [
        ('mutex_lock(&f->pos_lock);        mutex_lock(&ep->mtx);', True),
        ('struct mutex 嵌在 struct file / struct eventpoll 里，直接传指针', False)], '#555',
        '#f7f7f7')
    ry += bh + gap
    s.text(RX + bw / 2 + 12, ry - 5, '普通函数调用，没有陷入', size=11, fill='#777')
    ry += gap
    box(s, RX, ry, bw, bh, 'mutex_lock', 'kernel/core/mutex.c:29', [
        ('acquire(&m->wait_lock);  if(owner == p) panic("recursive");', True),
        ('if(owner == 0 && head == 0){ owner = p; release; return; }   ← 快路径', True)],
        KC, KF)
    s.line(RX + bw / 2, y + bh + 2, RX + bw / 2, ry - 1, color=KC)
    ry += bh + gap
    box(s, RX, ry, bw, bh + 20 + gap, '等待循环', 'mutex.c:51-62', [
        ('waiter = {task = p, granted = 0};       // 在 P2 自己的内核栈上', True),
        ('挂到 m->tail 后面', False),
        ('while(!waiter.granted) sleep(&waiter, &m->wait_lock);', True),
        ('release(&m->wait_lock);     // owner 已由放锁者填好', True)], KC, KF)
    s.line(RX + bw / 2, ry - gap, RX + bw / 2, ry - 1, color=KC)
    return max(ly, ry + bh + 20 + gap) + 24


# ---------------------------------------------------------------- part 2

def field_rows(s, x, y, w, rows, col):
    for i, (k, v, c) in enumerate(rows):
        yy = y + i * 22
        s.rect(x, yy, w, 19, fill='#fff', stroke='#ddd', rx=3)
        s.text(x + 8, yy + 14, k, size=10.5, mono=True, fill='#333')
        s.text(x + w - 8, yy + 14, v, size=10.5, mono=True, bold=True, fill=c or col,
               anchor='end')


def structures(s, y):
    y = section(s, y, '② 在内存里长什么样', '同一时刻：P1 持锁，P2、P3 在等')
    top = y
    # ---- user side
    s.rect(LX, top, 190, 64, fill='#f7f7f7', stroke='#999', rx=6)
    s.text(LX + 10, top + 17, 'P1 / P2 / P3 的用户内存', size=11, bold=True, fill='#555')
    s.text(LX + 10, top + 40, 'mutex_t lock = 0x301', size=11.5, mono=True, bold=True, fill=UC)
    s.text(LX + 10, top + 57, '各自一份，值相同（fork 继承）', size=10, fill='#777')
    s.text(LX + 10, top + 90, 'handle = (generation << 8)', size=10.5, mono=True, fill='#555')
    s.text(LX + 10, top + 106, '       | (下标 + 1)', size=10.5, mono=True, fill='#555')
    s.text(LX + 10, top + 122, '0x301：generation 3，object[0]', size=10.5, fill='#555')
    gx = LX + 220
    s.rect(gx, top, 544, 250, fill='#fbfbfb', stroke='#bbb', rx=6, dash='4,3')
    s.text(gx + 10, top + 17, '内核 .bss：synctable.object[NSYNC = 64]', size=11, bold=True,
           fill='#555')
    for i in range(8):
        cx = gx + 12 + i * 66
        hot = i == 0
        s.rect(cx, top + 28, 60, 26, fill=UF if hot else '#fff', stroke=UC if hot else '#ccc',
               sw=1.4 if hot else 1, rx=3)
        s.text(cx + 30, top + 45, f'[{i}]' if i < 7 else '… [63]', size=10, mono=True,
               anchor='middle', fill=UC if hot else '#999')
    s.path(f'M {LX + 190} {top + 36} L {gx + 10} {top + 41}', color=UC, sw=1.4)
    ox, oy = gx + 12, top + 66
    s.rect(ox, oy, 300, 176, fill=UF, stroke=UC, sw=1.4, rx=6)
    s.text(ox + 8, oy + 16, 'struct ksync  object[0]', size=11, bold=True, mono=True, fill=UC)
    field_rows(s, ox + 6, oy + 22, 288, [
        ('spinlock lock', '空闲', '#888'),
        ('used / generation', '1 / 3', None),
        ('type', 'SYNC_MUTEX', None),
        ('value', '0', RED),
        ('waiters', '2', None),
        ('owner', 'pid(P1)', TREE),
    ], UC)
    s.text(ox + 312, oy + 30, '只有计数：', size=11, bold=True, fill='#333')
    s.text(ox + 312, oy + 48, '不知道是谁在等、', size=11, fill='#333')
    s.text(ox + 312, oy + 66, '谁先来的', size=11, fill='#333')
    s.text(ox + 312, oy + 96, 'P2、P3 都睡在', size=11, fill='#333')
    s.text(ox + 312, oy + 114, 'chan = o', size=11, mono=True, bold=True, fill=UC)
    s.text(ox + 312, oy + 132, '（同一个地址）', size=11, fill='#333')
    # ---- kernel side
    mx = RX
    s.rect(mx, top, 300, 166, fill=KF, stroke=KC, sw=1.4, rx=6)
    s.text(mx + 8, top + 16, 'struct mutex m（嵌在 struct file 里）', size=11, bold=True, fill=KC)
    field_rows(s, mx + 6, top + 24, 288, [
        ('spinlock wait_lock', '空闲', '#888'),
        ('struct proc *owner', '→ P1', TREE),
        ('struct cpu *boot_owner', '0', '#888'),
        ('head', '→', None),
        ('tail', '→', None),
        ('char *name', '"pos_lock"', '#888'),
    ], KC)
    px = mx + 340
    s.rect(px, top, 120, 40, fill='#fff', stroke=TREE, sw=1.4, rx=6)
    s.text(px + 60, top + 25, 'proc P1', size=11.5, bold=True, mono=True, fill=TREE,
           anchor='middle')
    s.path(f'M {mx + 294} {top + 57} C {mx + 320} {top + 57}, {px - 20} {top + 20}, '
           f'{px} {top + 20}', color=TREE, sw=1.3)
    w2x, w3x, wy = mx + 340, mx + 560, top + 70
    for wx, who, nxt in ((w2x, 'P2', '→'), (w3x, 'P3', '0')):
        s.rect(wx - 8, wy - 4, 204, 112, fill='#fbfbfb', stroke='#bbb', rx=6, dash='4,3')
        s.text(wx, wy + 11, f'{who} 的内核栈', size=10.5, fill='#777')
        s.rect(wx, wy + 18, 188, 82, fill='#fff7d6', stroke=READY, sw=1.3, rx=5)
        s.text(wx + 8, wy + 34, 'struct mutex_waiter', size=10.5, bold=True, mono=True,
               fill='#7a6000')
        s.text(wx + 8, wy + 52, f'task = {who}', size=10.5, mono=True)
        s.text(wx + 8, wy + 70, 'granted = 0', size=10.5, mono=True)
        s.text(wx + 8, wy + 88, f'next = {nxt}', size=10.5, mono=True)
    s.path(f'M {mx + 294} {top + 101} C {mx + 318} {top + 101}, {w2x - 26} {wy + 50}, '
           f'{w2x} {wy + 50}', color=READY, sw=1.3)
    s.path(f'M {w2x + 80} {wy + 84} C {w2x + 200} {wy + 84}, {w3x - 40} {wy + 50}, '
           f'{w3x} {wy + 50}', color=READY, sw=1.3)
    s.path(f'M {mx + 294} {top + 123} C {mx + 310} {top + 250}, {w3x + 40} {top + 250}, '
           f'{w3x + 80} {wy + 101}', color=READY, sw=1.3, dash='4,3')
    s.text(mx + 6, top + 190, '按到达顺序排队：P2 在前，P3 在后。', size=11, fill='#333')
    s.text(mx + 6, top + 208, 'P2 睡在 chan = &P2 的 waiter，P3 睡在', size=11, fill='#333')
    s.text(mx + 6, top + 226, 'chan = &P3 的 waiter：各睡各的。', size=11, fill='#333')
    s.text(LX + 10, top + 150, '内核 mutex 记 proc 指针，', size=10.5, fill='#555')
    s.text(LX + 10, top + 166, 'ksync 只能记 pid，因为', size=10.5, fill='#555')
    s.text(LX + 10, top + 182, '它要跨进程、跨系统调用，', size=10.5, fill='#555')
    s.text(LX + 10, top + 198, '只给出一个整数', size=10.5, fill='#555')
    return top + 266


# ---------------------------------------------------------------- part 3

def chips(s, x, y, states):
    for i, st in enumerate(states):
        fill, label, tc = STATE[st]
        cx = x + i * 62
        s.rect(cx, y, 58, 36, fill=fill, stroke='#999', sw=0.8, rx=4)
        s.text(cx + 29, y + 14, f'P{i + 1}', size=10.5, bold=True, fill=tc, anchor='middle')
        s.text(cx + 29, y + 29, label, size=10.5, fill=tc, anchor='middle')


USER_STEPS = [
    ('开始', ['value = 0，owner = P1，waiters = 2', 'P2、P3 都睡在 chan = o'],
     ('hold', 'sleep', 'sleep')),
    ('a  P1 mutex_unlock → ksync_signal', ['owner == pid ✓ → owner = 0；value = 1',
                                          'wakeup(o)：P2、P3 都变成 RUNNABLE'],
     ('run', 'ready', 'ready')),
    ('b  P3 先被调度上来：它抢到了', ['sleep 返回、拿 o->lock；value 1 → 0，owner = P3',
                                   '先来的 P2 被插队：没有 FIFO'],
     ('run', 'ready', 'hold')),
    ('c  P2 后上来：白醒一次', ['拿 o->lock；value == 0 → 回 while，再 sleep(o)',
                             '惊群：叫醒 N 个，只有 1 个拿到'],
     ('run', 'sleep', 'hold')),
]
KERN_STEPS = [
    ('开始', ['owner = P1；head → P2 的 waiter → P3 的 waiter', 'P2、P3 各睡在自己的 &waiter 上'],
     ('hold', 'sleep', 'sleep')),
    ('a  P1 mutex_unlock', ['w = head（P2）；head = P3 的 waiter；owner = P2',
                            'granted = 1；wakeup(&w)：只有 P2 变成 RUNNABLE'],
     ('run', 'ready', 'sleep')),
    ('b  P2 被调度上来：已经是 owner', ['sleep 返回、拿 wait_lock；granted == 1 → 退出 while',
                                     '不用抢：owner 早被 P1 填好（直接交接）'],
     ('run', 'hold', 'sleep')),
    ('c  P3 一直睡着', ['没被叫醒，也不用白跑一趟',
                     '下次 P2 unlock，同样直接交给 P3'],
     ('run', 'hold', 'sleep')),
]


def scenario(s, y):
    y = section(s, y, '③ 同一个场景：P1 放锁，P2、P3 在等', '左右两边谁拿到锁、谁被白叫醒')
    col_head(s, LX, y, '用户 ksync：放锁 = value 置 1，wakeup(o) 叫醒所有人，谁先上来谁拿', UC, UF)
    col_head(s, RX, y, '内核 mutex：放锁 = 直接交给队头，只叫醒它一个', KC, KF)
    y += 40
    rh = 62
    for side, x, steps, col in ((0, LX, USER_STEPS, UC), (1, RX, KERN_STEPS, KC)):
        for i, (title, lines, st) in enumerate(steps):
            yy = y + i * rh
            if i % 2 == 0:
                s.add(f'<rect x="{x}" y="{yy}" width="{CW}" height="{rh}" fill="#f6f7f9"/>')
            s.text(x + 10, yy + 18, title, size=12, bold=True, fill=col)
            for j, t in enumerate(lines):
                s.text(x + 22, yy + 36 + j * 17, t, size=11, fill='#333')
            chips(s, x + CW - 194, yy + 13, st)
    y += len(USER_STEPS) * rh + 10
    s.text(LX + 10, y + 12, '如果这时又来一个 P4 调 mutex_lock：ksync 里它看到 value = 1 就直接拿走，'
           'P2、P3 都输；内核 mutex 里 head != 0，它排到 P3 后面。', size=11.5, fill='#333')
    s.text(LX + 10, y + 32, '插队也有好处：内核 mutex 的直接交接会形成“锁护航”（locking-review.md 7.2），'
           'Linux 的 mutex 默认允许抢锁，被饿太久才用 HANDOFF 直接交接。', size=11.5, fill='#666')
    return y + 52


# ---------------------------------------------------------------- part 4

ROWS = [
    ('怎么找到对象', '传指针 struct mutex *', '整数句柄 → getobject 校验下标和 generation',
     '用户给的值不可信：对象可能已销毁、槽位已被复用'),
    ('谁能用', '只有内核代码', '任何知道句柄的用户进程（fork 后共用）',
     'ksync 是给用户进程之间同步用的内核对象'),
    ('无竞争的开销', '一次 spinlock', '一次系统调用 + 一次 spinlock',
     '用户态没有快路径（Linux futex 先在用户态 CAS）'),
    ('锁本身', 'owner 指针（struct proc *）', 'value 计数；MUTEX 另记 owner = pid',
     '同一个结构还要当 semaphore（0..N）和 event'),
    ('等待者', '栈上 waiter + head/tail 队列', '只有计数 waiters',
     'ksync 只需要知道“有没有人在等”，用来拒绝 destroy'),
    ('chan', '&waiter：每个等待者一个', 'o：整个对象一个', '内核只叫醒队头；ksync 叫醒所有人'),
    ('放锁', '直接交接：填 owner、granted = 1', 'value = 1，醒来的人自己抢',
     '公平 vs 简单（还有惊群）'),
    ('公平性', '严格 FIFO，不会饿死', '没有顺序，可能被插队、饿死', '同上'),
    ('出错', 'panic', '返回 -1', '内核写错是 bug，应停机；用户写错不能搞挂内核'),
    ('递归加锁', 'panic("mutex_lock: recursive")', '不检查：value == 0，自己把自己睡死',
     '只害它自己，可以 kill'),
    ('被 kill', '不可中断：醒来接着睡', '检查 killed，返回 -1',
     '内核持锁路径必须做完；用户进程应尽快退出'),
    ('生命周期', '嵌在 file / eventpoll 里，随外层释放', 'object[64]，create / destroy；有人等就拒绝 destroy',
     '保证睡着的人醒来时 o 仍有效'),
]


def table(s, y):
    y = section(s, y, '④ 逐项对比')
    cols = [(LX, 116, '', '#333'), (LX + 120, 330, '内核 mutex', KC),
            (LX + 454, 450, '用户 ksync', UC), (LX + 908, W - 28 - 908 - 6, '为什么不一样', '#333')]
    for x, w, h, c in cols:
        if h:
            s.rect(x, y, w, 26, fill=KF if c == KC else UF if c == UC else '#f1f1f1',
                   stroke=c, sw=1.1, rx=3)
            s.text(x + 10, y + 18, h, size=12, bold=True, fill=c)
    y += 30
    for i, row in enumerate(ROWS):
        yy = y + i * 25
        if i % 2 == 0:
            s.add(f'<rect x="{LX}" y="{yy}" width="{W - 40}" height="25" fill="#f6f7f9"/>')
        for j, (x, w, h, c) in enumerate(cols):
            s.text(x + 10, yy + 17, row[j], size=11.5, bold=(j == 0),
                   fill='#8a2e2e' if j == 0 else '#222' if j < 3 else '#555')
    return y + len(ROWS) * 25 + 16


# ---------------------------------------------------------------- part 5

def core(s, y):
    y = section(s, y, '⑤ 一样的地方：都是 spinlock + while + sleep/wakeup',
                '不丢唤醒的原因也相同：sleep 先拿 p->lock 再放条件锁')
    s.rect(LX, y, 470, 118, fill='#fbfbfb', stroke='#999', rx=6)
    code = ['acquire(锁);', 'while(条件不满足)',
            '  sleep(chan, 锁);   // 在 sleep 里放锁，醒来再拿', '改字段;', 'release(锁);']
    for i, t in enumerate(code):
        s.text(LX + 14, y + 22 + i * 21, t, size=12, mono=True, fill='#222')
    tx = LX + 500
    hdr = [('', 0), ('锁', 110), ('等待条件', 300), ('chan', 500), ('醒来后', 640)]
    for h, dx in hdr:
        s.text(tx + dx, y + 20, h, size=11.5, bold=True, fill='#555')
    for k, (name, col, vals) in enumerate((
            ('内核 mutex', KC, ['m->wait_lock', '!waiter.granted', '&waiter', '锁已经是自己的']),
            ('用户 ksync', UC, ['o->lock', 'o->value == 0', 'o', '自己 value--、记 owner']))):
        yy = y + 50 + k * 34
        s.rect(tx - 8, yy - 18, 1050, 28, fill=KF if col == KC else UF, stroke=col, rx=4)
        s.text(tx, yy, name, size=12, bold=True, fill=col)
        for (h, dx), v in zip(hdr[1:], vals):
            s.text(tx + dx, yy, v, size=11.5, mono=dx < 640, fill='#222')
    s.text(tx, y + 112, '还用这套写法的：rwsem（readers / writer）、pipe（nread / nwrite）、'
           'console、log、workqueue、epoll ……', size=11.5, fill='#555')
    return y + 132


def figure():
    s = Svg(W, 100)
    s.text(20, 30, '用户态 mutex（ksync）和内核 mutex：同一套 spinlock + sleep/wakeup，两种包装',
           size=18, bold=True)
    s.text(20, 52, 'kernel/core/sync.c 对 kernel/core/mutex.c；用户态的 mutex 就是 type = SYNC_MUTEX 的 '
           'ksync 对象，sem_wait / mutex_lock 走同一个系统调用 sync_wait', size=12, fill='#555')
    y = 70
    y = call_paths(s, y)
    y = structures(s, y)
    y = scenario(s, y)
    y = table(s, y)
    y = core(s, y)
    s.h = y + 10
    return s.render().replace(f'width="{s.w}" height="{s.h}">',
                              f'width="100%" style="max-width:{s.w}px">', 1).replace(
        '<svg xmlns=', '<svg xml:space="preserve" xmlns=', 1)


def main():
    path = os.path.join(IMG, 'mutex-user-vs-kernel.svg')
    with open(path, 'w', encoding='utf-8') as f:
        f.write(figure())
    print('wrote', os.path.relpath(path, os.path.dirname(IMG)))


if __name__ == '__main__':
    main()
