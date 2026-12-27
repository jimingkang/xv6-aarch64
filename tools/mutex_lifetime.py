#!/usr/bin/env python3
"""Draw doc/readme/images/mutex-lifetime.svg: where three kinds of lock live,
who creates them, when they are locked, and when they go away.

  1. f->pos_lock  - a struct mutex inside struct file (slab), prodcons > out.txt
  2. ep->mtx      - a struct mutex inside static epolls[16], epollweb
  3. mutex_t      - the user's ksync handle, not a struct mutex, prodcons

Run: python3 tools/mutex_lifetime.py
"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from epoll_figures import Svg, IMG, RED, HASH, TREE, READY  # noqa: E402

W = 1560
GREY = '#8a8a8a'
PURPLE = '#8e44ad'
USERF, USERS = '#f3f7fc', '#9fb7d3'
KERNF, KERNS = '#fdf8ef', '#d9b77a'

CHIP = {
    '开机': '#7f8c8d',
    '创建': TREE,
    '分配': TREE,
    '共享': HASH,
    '加锁': RED,
    '释放': PURPLE,
    '回收': PURPLE,
    '复用': READY,
}

# (title, colour, timeline); each stage is (chip, headline, lines) and a line
# 'code|file.c:NN' draws the source reference right-aligned.
CASES = [
    ('① f->pos_lock：struct file 里的 struct mutex', RED,
     '例：prodcons > out.txt。打开文件的进程触发创建，归 struct file 所有，跟着引用计数走', [
         ('开机', 'init 打开控制台：pos_lock 已经创建', [
             'init: open("/dev/ttyS0") → sys_open → filealloc()|sysfile.c:972',
             '  kmem_cache_alloc(&file_cache)；mutex_init(&f->pos_lock)|file.c:88',
             'dup(0) ×2：fd 0/1/2 是同一个 struct file',
         ]),
         ('创建', 'sh 处理 > out.txt：又一个 struct file、又一把 pos_lock', [
             'sh 子进程: close(1)；open("out.txt") → filealloc()',
             '  新 struct file，新 pos_lock：只有这一把会被抢',
         ]),
         ('共享', 'exec 和 fork 只加引用，不新建', [
             'exec prodcons：fd 表原样保留',
             'fork → filedup：ref = 2，不新建 file，也不新建 mutex',
         ]),
         ('加锁', '两个进程写同一个文件', [
             'printf → write(1) → filewrite → generic_file_fwrite|file.c:284',
             '  mutex_lock(&f->pos_lock)；写；f->off += n；mutex_unlock',
             '写控制台走驱动，不碰 pos_lock：那一把创建了但从不加锁',
         ]),
         ('释放', '随 struct file 一起消失', [
             '两进程 exit → fileclose：ref 减到 0',
             '  kmem_cache_free(&file_cache, f)，没有 mutex_destroy|file.c:144',
         ]),
     ]),
    ('② ep->mtx：静态数组 epolls[16] 里的 struct mutex', HASH,
     '例：epollweb。内核开机时创建，和任何进程无关；epoll_create 只借一个槽', [
         ('开机', '内核自己创建，只做一次', [
             'main → fileinit → epollinit|epoll.c:309',
             '  16 个槽: initlock(&ep->lock)；mutex_init(&ep->mtx)',
         ]),
         ('分配', 'epoll_create 借一个空槽', [
             'sys_epoll_create → epollalloc()：找 !used 的槽|epoll.c:320',
             '  used = 1；gen++；清红黑树和就绪队列，不 mutex_init',
             'filealloc：FD_EPOLL 的 struct file，f->epoll = ep',
         ]),
         ('加锁', '进程上下文才锁 ep->mtx', [
             'epoll_ctl / epoll_wait / eventpoll_release → mutex_lock(&ep->mtx)',
             'epollweb 单线程：同一时刻只有一个系统调用，从不争抢',
             '收包 ep_notify（brcmf0_wq）只拿 ep_src_lock 和 ep->lock',
         ]),
         ('回收', '最后一次 close(epfd)', [
             'fileclose → epoll_file_release → epollclose|epoll.c:347',
             '  mutex_lock；删全部监视项；used = 0；wakeup(ep)；mutex_unlock',
             'struct file 被 kmem_cache_free；槽和 mtx 留在数组里',
         ]),
         ('复用', '下一次 epoll_create', [
             '拿到同一个槽、同一把 mtx，靠 gen 区分新旧实例',
         ]),
     ]),
    ('③ 用户的 mutex_t（ksync）：不是 struct mutex', PURPLE,
     '例：prodcons 的 q.lock。父进程在 fork 之前创建；用户手里只有一个整数句柄', [
         ('开机', '槽在开机时准备好', [
             'syncinit()：synctable.object[64] 每个槽 initlock|sync.c:36',
         ]),
         ('创建', '父进程 queue_init，在 fork 之前', [
             'mutex_init(&q.lock) → sync_create(SYNC_MUTEX, 1)',
             '  ksync_create：找 !used 的槽，used = 1，value = 1|sync.c:72',
             '  返回句柄 = (代数 << 8) + 槽号 + 1，存进用户栈上的 q.lock',
         ]),
         ('共享', 'fork 复制的是句柄', [
             '子进程复制用户内存：两份 q.lock，值相同',
             '指向内核里同一个 ksync 对象',
         ]),
         ('加锁', '每次加锁、解锁都是系统调用', [
             'mutex_lock → sync_wait → ksync_wait|sync.c:105',
             '  while(value == 0) sleep(o, &o->lock)；value--；owner = pid',
             'mutex_unlock → ksync_signal → wakeup(o)：全叫醒，重新抢|sync.c:163',
         ]),
         ('释放', '显式归还槽', [
             'queue_destroy → sync_destroy → ksync_destroy|sync.c:183',
             '  used = 0；generation++：旧句柄从此无效',
         ]),
     ]),
]

TX, TW = 20, 770          # timeline column
MX, MW = 810, 730         # memory picture column
LINE = 17


def lock(s, x, y, color, filled):
    """A small padlock, top-left at (x, y)."""
    s.add(f'<path d="M {x + 3} {y + 8} v -3 a 5 5 0 0 1 10 0 v 3" fill="none" '
          f'stroke="{color}" stroke-width="2"/>')
    s.add(f'<rect x="{x}" y="{y + 7}" width="16" height="12" rx="2" '
          f'fill="{color if filled else "#fff"}" stroke="{color}" stroke-width="1.3"/>')


def timeline(s, y, stages):
    top = y
    chips = []
    for chip, head, lines in stages:
        chips.append(y + 10)
        s.rect(TX + 14, y, 50, 21, fill=CHIP[chip], stroke=CHIP[chip], rx=10)
        s.text(TX + 39, y + 15, chip, size=12, bold=True, fill='#fff', anchor='middle')
        s.text(TX + 76, y + 15, head, size=13, bold=True, fill='#222')
        for i, ln in enumerate(lines):
            code, _, ref = ln.partition('|')
            yy = y + 15 + LINE * (i + 1)
            s.text(TX + 80, yy, code, size=11.5, mono=True, fill='#333')
            if ref:
                s.text(TX + TW - 6, yy, ref, size=11, mono=True, fill=GREY, anchor='end')
        y += 28 + LINE * len(lines) + 10
    s.add(f'<line x1="{TX + 39}" y1="{chips[0]}" x2="{TX + 39}" y2="{chips[-1]}" '
          f'stroke="#ccc" stroke-width="3"/>')
    # Chips go over the line: draw them again on top.
    for (chip, _, _), cy in zip(stages, chips):
        s.rect(TX + 14, cy - 10, 50, 21, fill=CHIP[chip], stroke=CHIP[chip], rx=10)
        s.text(TX + 39, cy + 5, chip, size=12, bold=True, fill='#fff', anchor='middle')
    return y - top


def region(s, x, y, w, h, user):
    if user:
        s.rect(x, y, w, h, fill=USERF, stroke=USERS, rx=8, dash='5,4')
        s.text(x + 10, y + 17, '用户空间（每个进程一份）', size=11.5, bold=True, fill='#5b7fa6')
    else:
        s.rect(x, y, w, h, fill=KERNF, stroke=KERNS, rx=8)
        s.text(x + 10, y + 17, '内核空间（所有进程共用一份）', size=11.5, bold=True, fill='#a67c2e')


def fdcells(s, x, y, labels, hot):
    """fd cells left to right; returns the bottom-centre of each."""
    pts = []
    for i, lab in enumerate(labels):
        cx = x + i * 54
        c = hot.get(i)
        s.rect(cx, y, 46, 24, fill='#fff' if not c else '#fff5f5' if c == RED else '#eef5fc',
               stroke=c or '#999', sw=1.6 if c else 1, rx=3)
        s.text(cx + 23, y + 16, lab, size=11, mono=True, anchor='middle', fill=c or '#444')
        pts.append((cx + 23, y + 24))
    return pts


def lockrow(s, x, y, w, name, note, color, filled):
    s.rect(x, y, w, 40, fill='#fff' if not filled else '#fff5f5' if color == RED else '#eef5fc',
           stroke=color, sw=1.4, rx=4)
    lock(s, x + 8, y + 9, color, filled)
    s.text(x + 32, y + 17, name, size=11.5, mono=True, bold=True, fill='#222')
    s.text(x + 32, y + 33, note, size=11, fill=color if filled else GREY)


def mem_file(s, x, y):
    region(s, x, y, MW, 104, True)
    s.rect(x + 16, y + 28, 330, 66, fill='#fff', stroke='#2c6fb7', sw=1.3)
    s.text(x + 26, y + 46, '生产者（子进程）', size=12, bold=True, fill='#2c6fb7')
    s.text(x + 26, y + 66, 'fd 表', size=11, fill=GREY)
    p = fdcells(s, x + 170, y + 40, ['0', '1', '2'], {1: RED})
    s.rect(x + 384, y + 28, 330, 66, fill='#fff', stroke=PURPLE, sw=1.3)
    s.text(x + 394, y + 46, '消费者（父进程）', size=12, bold=True, fill=PURPLE)
    s.text(x + 394, y + 66, 'fd 表', size=11, fill=GREY)
    c = fdcells(s, x + 538, y + 40, ['0', '1', '2'], {1: RED})

    ky = y + 124
    region(s, x, ky, MW, 250, False)
    s.rect(x + 12, ky + 26, MW - 24, 214, fill='none', stroke='#b9a06a', rx=6, dash='4,3')
    s.text(x + 22, ky + 232, 'slab：file_cache（kmem_cache_alloc 分配，kmem_cache_free 归还）',
           size=11, fill='#8a6d2b')
    fa, fb = (x + 28, ky + 38), (x + 380, ky + 38)
    for (fx, fy), name, rows in (
            (fa, '/dev/ttyS0（init 打开）',
             ['ref = 3 起（init、sh、prodcons…）', 'f_op → 控制台驱动']),
            (fb, 'out.txt（sh 重定向时打开）',
             ['ref = 2（生产者、消费者）', 'off：共享的文件偏移', 'f_op → generic_file_fread/fwrite'])):
        s.rect(fx, fy, 322, 160, fill='#fff', stroke='#7d5a99', sw=1.3, rx=6)
        s.text(fx + 10, fy + 18, 'struct file', size=12, mono=True, bold=True, fill='#5b3f73')
        s.text(fx + 104, fy + 18, name, size=11.5, fill='#555')
        for i, r in enumerate(rows):
            s.text(fx + 12, fy + 40 + i * 17, r, size=11, mono=True, fill='#444')
    lockrow(s, fa[0] + 10, fa[1] + 108, 302, 'pos_lock  struct mutex',
            '创建了，但写控制台从不加锁', GREY, False)
    lockrow(s, fb[0] + 10, fb[1] + 108, 302, 'pos_lock  struct mutex',
            '两个进程在这里抢（mutex-two-procs 图）', RED, True)
    # fd → struct file
    ta = fa[1]
    for (px, py), tx in ((p[0], fa[0] + 120), (p[2], fa[0] + 200),
                         (c[0], fa[0] + 260), (c[2], fa[0] + 300)):
        s.line(px, py, tx, ta, color='#555', sw=1, dash='4,3')
    s.line(p[1][0], p[1][1], fb[0] + 60, ta, color=RED, sw=1.8)
    s.line(c[1][0], c[1][1], fb[0] + 180, ta, color=RED, sw=1.8)
    return 374


def mem_epoll(s, x, y):
    region(s, x, y, MW, 104, True)
    s.rect(x + 16, y + 28, 360, 66, fill='#fff', stroke=HASH, sw=1.3)
    s.text(x + 26, y + 46, 'epollweb 进程', size=12, bold=True, fill=HASH)
    s.text(x + 26, y + 66, 'fd 表', size=11, fill=GREY)
    p = fdcells(s, x + 146, y + 40, ['3', '4', '5…'], {1: HASH})
    s.text(x + 146 + 23, y + 88, '监听', size=10, fill=GREY, anchor='middle')
    s.text(x + 146 + 77, y + 88, 'epfd', size=10, fill=HASH, anchor='middle')
    s.text(x + 146 + 131, y + 88, '连接', size=10, fill=GREY, anchor='middle')
    s.rect(x + 404, y + 28, 310, 66, fill='#fff', stroke='#999', sw=1.2, dash='5,4')
    s.text(x + 414, y + 46, '假如 fork 后另一个进程也用 epfd', size=11.5, bold=True, fill='#777')
    s.text(x + 414, y + 66, '这时两边才会抢 ep->mtx', size=11, fill=RED)
    q = fdcells(s, x + 650, y + 40, ['4'], {0: HASH})

    ky = y + 124
    region(s, x, ky, MW, 256, False)
    # slab: the epoll struct file
    s.rect(x + 12, ky + 26, 236, 218, fill='none', stroke='#b9a06a', rx=6, dash='4,3')
    s.text(x + 22, ky + 42, 'slab：file_cache', size=11, fill='#8a6d2b')
    fx, fy = x + 24, ky + 54
    s.rect(fx, fy, 212, 160, fill='#fff', stroke='#7d5a99', sw=1.3, rx=6)
    s.text(fx + 10, fy + 18, 'struct file', size=12, mono=True, bold=True, fill='#5b3f73')
    for i, r in enumerate(['type = FD_EPOLL', 'f->epoll = &epolls[0]', 'epoll_create 时分配']):
        s.text(fx + 12, fy + 40 + i * 17, r, size=11, mono=True, fill='#444')
    lockrow(s, fx + 8, fy + 108, 196, 'pos_lock', '不加锁（没有读写）', GREY, False)
    # static array
    ax = x + 262
    s.rect(ax, ky + 26, MW - 274, 218, fill='none', stroke='#b9a06a', rx=6)
    s.text(ax + 10, ky + 42, '.bss：static struct epoll epolls[16]（开机就在）', size=11,
           fill='#8a6d2b')
    ex, ey = ax + 12, ky + 54
    s.rect(ex, ey, 222, 160, fill='#fff', stroke=HASH, sw=1.5, rx=6)
    s.text(ex + 10, ey + 18, 'epolls[0]  used = 1', size=12, mono=True, bold=True, fill=HASH)
    for i, r in enumerate(['lock   spinlock', 'gen = 3   rbr 红黑树', 'rdllist 就绪队列']):
        s.text(ex + 12, ey + 40 + i * 17, r, size=11, mono=True, fill='#444')
    lockrow(s, ex + 8, ey + 108, 206, 'mtx  struct mutex', 'epoll_ctl / epoll_wait 锁', HASH, True)
    # the other 15 slots
    gx, gy = ex + 236, ey
    for i in range(15):
        cx, cy = gx + (i % 3) * 68, gy + (i // 3) * 30
        s.rect(cx, cy, 62, 24, fill='#fafafa', stroke='#bbb', rx=3)
        s.text(cx + 6, cy + 16, f'[{i + 1}]', size=10, mono=True, fill='#777')
        lock(s, cx + 40, cy + 2, '#aaa', False)
    s.text(gx, gy + 168, '16 把 mtx 开机时全部 mutex_init；', size=10.5, fill='#555')
    s.text(gx, gy + 182, '空槽的 mtx 也在，复用时不重建', size=10.5, fill='#555')
    # arrows
    s.line(p[1][0], p[1][1], fx + 110, fy, color=HASH, sw=1.8)
    s.path(f'M {q[0][0]} {q[0][1]} V {y + 114} H {fx + 180} V {fy}',
           color=HASH, sw=1.3, dash='5,4')
    s.line(fx + 212, fy + 57, ex, fy + 57, color=HASH, sw=1.8)
    return 380


def mem_ksync(s, x, y):
    region(s, x, y, MW, 128, True)
    names = ['empty', 'full', 'lock', 'put', 'get', 'slot[]']
    locks = []
    for bx, who, col in ((x + 16, '生产者（子进程）', '#2c6fb7'), (x + 372, '消费者（父进程）', PURPLE)):
        s.rect(bx, y + 28, 342, 90, fill='#fff', stroke=col, sw=1.3)
        s.text(bx + 10, y + 46, who, size=12, bold=True, fill=col)
        s.text(bx + 130, y + 46, '用户栈：struct shared_queue q', size=10.5, mono=True, fill=GREY)
        for i, n in enumerate(names):
            cx = bx + 10 + i * 55
            hot = n == 'lock'
            s.rect(cx, y + 58, 50, 46, fill='#fff5f5' if hot else '#fafafa',
                   stroke=RED if hot else '#bbb', sw=1.6 if hot else 1, rx=3)
            s.text(cx + 25, y + 74, n, size=10, mono=True, anchor='middle',
                   fill=RED if hot else '#777')
            s.text(cx + 25, y + 94, f'h{i}' if i < 5 else 'h5…', size=11.5, mono=True,
                   bold=hot, anchor='middle', fill=RED if hot else '#444')
            if hot:
                locks.append((cx + 25, y + 104))
    s.text(x + MW - 12, y + 17, 'fork 复制了 q：两份句柄，值相同', size=11, fill=RED, anchor='end')

    ky = y + 148
    region(s, x, ky, MW, 212, False)
    s.rect(x + 12, ky + 26, MW - 24, 176, fill='none', stroke='#b9a06a', rx=6)
    s.text(x + 22, ky + 194, '.bss：synctable.object[64]（开机 syncinit 就在）', size=11,
           fill='#8a6d2b')
    # slot strip
    for i in range(10):
        cx, cy = x + 24 + i * 40, ky + 54
        used = i < 10 and i != 9
        hot = i == 2
        s.rect(cx, cy, 36, 24, fill='#fff5f5' if hot else '#fff' if used else '#fafafa',
               stroke=RED if hot else '#999' if used else '#ccc', sw=1.6 if hot else 1, rx=3)
        s.text(cx + 18, cy + 16, f'[{i}]' if i < 9 else '…', size=10, mono=True,
               anchor='middle', fill=RED if hot else '#666')
    s.text(x + 24, ky + 154, 'q 的 9 个句柄各占一个槽（设表原来是空的）', size=10.5, fill='#555')
    s.text(x + 24, ky + 170, '（2 个 SEM、1 个 MUTEX、6 个 ATOMIC）', size=10.5, fill='#555')
    # expanded ksync
    ex, ey = x + 440, ky + 50
    s.rect(ex, ey, 272, 144, fill='#fff', stroke=RED, sw=1.5, rx=6)
    s.text(ex + 10, ey + 18, 'struct ksync  object[2]', size=12, mono=True, bold=True, fill=RED)
    rows = ['lock     spinlock', 'used = 1  type = SYNC_MUTEX', 'value 1 → 0（拿到）',
            'waiters  等待者个数', 'owner = pid']
    for i, r in enumerate(rows):
        s.text(ex + 12, ey + 40 + i * 17, r, size=11, mono=True, fill='#444')
    s.text(ex + 12, ey + 132, '没有 struct mutex，也没有等待队列', size=11, bold=True, fill=RED)
    sx = x + 24 + 2 * 40 + 18
    s.path(f'M {sx} {ky + 78} V {ky + 124} H {ex}', color=RED, sw=1.3)
    # handles → slot 2
    for lx, ly in locks:
        s.path(f'M {lx} {ly} C {lx} {ky + 20}, {x + 122} {ky + 20}, {x + 122} {ky + 54}',
               color=RED, sw=1.6)
    lock(s, ex + 240, ey + 4, RED, True)
    return 360


MEM = [mem_file, mem_epoll, mem_ksync]

TABLE = [
    ('', 'f->pos_lock', 'ep->mtx', '用户的 mutex_t（ksync）'),
    ('类型', 'struct mutex', 'struct mutex', 'ksync 对象：spinlock + sleep/wakeup'),
    ('内存在哪', 'slab file_cache，在 struct file 里', '静态数组 epolls[16]', '静态数组 synctable.object[64]'),
    ('什么时候初始化', '每次 filealloc：open、pipe、socket、accept、epoll_create',
     '开机 epollinit，只做一次', '槽在开机 syncinit；sync_create 时占一个槽'),
    ('谁触发创建', '打开这个文件的进程', '内核自己', '调 mutex_init 的进程'),
    ('什么时候消失', '最后一次 fileclose → kmem_cache_free', '不消失，槽回收后复用（gen 区分）',
     'sync_destroy 时归还槽（generation++）'),
    ('谁会来抢', '共享 struct file 的进程读写普通文件或 lseek', '共享同一个 epfd 的进程或线程',
     '持有同一个句柄的进程'),
    ('在示例里', '写控制台不锁；> out.txt 时两进程抢', 'epollweb 单线程，从不争抢',
     'prodcons 的生产者和消费者真正在抢的就是它'),
]


def table(s, y):
    cols = [20, 170, 640, 1050, W - 20]
    rh = 26
    s.text(20, y - 10, '对照', size=15, bold=True, fill='#222')
    for r, row in enumerate(TABLE):
        yy = y + r * rh
        if r == 0:
            s.rect(cols[0], yy, cols[-1] - cols[0], rh, fill='#f0f0f0', stroke='#ccc', rx=0)
        elif r % 2 == 0:
            s.rect(cols[0], yy, cols[-1] - cols[0], rh, fill='#fafafa', stroke='none', rx=0)
        for c, cell in enumerate(row):
            col = [None, RED, HASH, PURPLE][c] if r == 0 else '#222'
            s.text(cols[c] + 10, yy + 18, cell, size=12, bold=(r == 0 or c == 0),
                   mono=(r == 0 and c > 0), fill=col or '#222')
    yb = y + len(TABLE) * rh
    for cx in cols:
        s.add(f'<line x1="{cx}" y1="{y}" x2="{cx}" y2="{yb}" stroke="#ccc"/>')
    s.add(f'<line x1="{cols[0]}" y1="{yb}" x2="{cols[-1]}" y2="{yb}" stroke="#ccc"/>')
    return yb


def figure():
    s = Svg(W, 10)
    s.text(20, 34, 'mutex 在哪里、谁创建、什么时候锁、什么时候消失：三种情况',
           size=20, bold=True)
    s.text(20, 56, '左边是时间线（带源码位置），右边是那一刻的内存：用户空间里只有 fd 或句柄，'
           '锁本身都在内核里', size=12.5, fill='#555')
    y = 76
    for (title, col, sub, stages), mem in zip(CASES, MEM):
        s.rect(10, y, W - 20, 30, fill=col, stroke=col, rx=5)
        s.text(22, y + 21, title, size=15, bold=True, fill='#fff')
        s.text(W - 22, y + 20, sub, size=12, fill='#fff', anchor='end')
        top = y + 44
        h = max(timeline(s, top, stages), mem(s, MX, top))
        y = top + h + 22
        s.add(f'<line x1="{MX - 14}" y1="{top}" x2="{MX - 14}" y2="{top + h}" '
              f'stroke="#e3e3e3" stroke-width="1.5"/>')
    y = table(s, y + 22)
    s.h = y + 20
    return s.render().replace(f'width="{s.w}" height="{s.h}">',
                              f'width="100%" style="max-width:{s.w}px">', 1).replace(
        '<svg xmlns=', '<svg xml:space="preserve" xmlns=', 1)


def main():
    path = os.path.join(IMG, 'mutex-lifetime.svg')
    with open(path, 'w', encoding='utf-8') as f:
        f.write(figure())
    print('wrote', os.path.relpath(path, os.path.dirname(IMG)))


if __name__ == '__main__':
    main()
