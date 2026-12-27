#!/usr/bin/env python3
"""Draw doc/readme/images/pv-prodcons.svg: from P/V to atomic, mutex and
semaphore, and how user/prodcons.c uses all three.

  A  P/V: Dijkstra's definition, a single-core RTOS (interrupts off, as in
     Valvano's Cortex-M RTOS book) and this kernel's ksync (spinlock +
     sleep/wakeup) side by side
  B  three primitives, what each solves, and what goes wrong with only it
  C  produce()/consume() line by line, tagged, beside the shared queue
  D  a run with NBUF = 4: the three places a process sleeps

Run: python3 tools/pv_figure.py
"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from epoll_figures import Svg, IMG, RED, TREE, KERN, HASH  # noqa: E402

W = 1600
PVC = '#34495e'
ATOM, MUTX, SEMA = KERN, RED, TREE
GREY = '#888'
LIGHT = {ATOM: '#fdf3e4', MUTX: '#fdecea', SEMA: '#e8f5ec', PVC: '#eef1f4', HASH: '#eaf2fb'}


def lock(s, x, y, color, filled=True):
    s.add(f'<path d="M {x + 3} {y + 8} v -3 a 5 5 0 0 1 10 0 v 3" fill="none" '
          f'stroke="{color}" stroke-width="2"/>')
    s.add(f'<rect x="{x}" y="{y + 7}" width="16" height="12" rx="2" '
          f'fill="{color if filled else "#fff"}" stroke="{color}" stroke-width="1.3"/>')


def band(s, y, text, sub, col):
    s.rect(10, y, W - 20, 30, fill=col, stroke=col, rx=5)
    s.text(22, y + 21, text, size=15.5, bold=True, fill='#fff')
    if sub:
        s.text(W - 22, y + 20, sub, size=12, fill='#fff', anchor='end')
    return y + 44


def card(s, x, y, w, h, title, col, lines, mono=False, size=11.5, step=17):
    s.rect(x, y, w, h, fill='#fff', stroke=col, sw=1.4, rx=7)
    s.rect(x, y, w, 26, fill=LIGHT.get(col, '#f4f4f4'), stroke=col, sw=1.4, rx=7)
    s.text(x + 10, y + 18, title, size=13, bold=True, fill=col)
    for i, ln in enumerate(lines):
        if isinstance(ln, tuple):
            ln, c = ln
        else:
            c = '#333'
        s.text(x + 12, y + 46 + i * step, ln, size=size, mono=mono, fill=c)


# ---------------------------------------------------------------------------
# A: P/V

DIJKSTRA = [
    '变量 S = 一个整数 + 一个等待集合',
    '',
    ('P(S)  proberen，"试"（wait / down / take）', PVC),
    '  S 够用就减 1 继续；不够就睡在 S 上等',
    ('V(S)  verhogen，"加"（signal / up / post / give）', PVC),
    '  S 加 1；有人在等就叫醒一个',
    '',
    '要求：读 S、改 S、决定睡不睡，',
    '这一串不可分割，中间不能插进别人的 P/V。',
    '',
    ('S 初值 1：互斥（mutex）', MUTX),
    ('S 初值 N：N 个资源（计数型，即后面的 semaphore）', SEMA),
    ('S 初值 0：等对方先 V（同步、通知）', SEMA),
]

RTOS = [
    ('OS_Wait(&s)            // P，自旋版', PVC),
    '  DisableInterrupts();',
    '  while(s == 0){',
    '    EnableInterrupts();  // 给别人 V 的机会',
    '    OS_Suspend();        // 可选：让出 CPU',
    '    DisableInterrupts();',
    '  }',
    '  s = s - 1;',
    '  EnableInterrupts();',
    ('OS_Signal(&s)          // V', PVC),
    '  sr = StartCritical(); s = s + 1;',
    '  EndCritical(sr);',
    ('阻塞版：P 里 s<0 就挂到 s 的链表并切走，', GREY),
    ('       V 里 s<=0 就从链表唤醒一个', GREY),
]

KSYNC = [
    ('ksync_wait(h)          // P   sync.c:105', PVC),
    '  getobject → acquire(&o->lock);',
    '  o->waiters++;',
    '  while(o->value == 0)',
    '    sleep(o, &o->lock);  // 放锁睡，醒来重拿',
    '  o->value--;',
    '  o->waiters--;',
    '  release(&o->lock);',
    ('ksync_signal(h, n)     // V   sync.c:135', PVC),
    '  getobject → acquire(&o->lock);',
    '  o->value += n;        // mutex 是置 1',
    '  wakeup(o);            // 叫醒全部',
    '  release(&o->lock);',
]

COMPARE = [
    ('', 'Dijkstra 定义', 'RTOS 单核（Cortex-M）', '本内核多核（ksync）'),
    ('不可分割靠', '定义本身要求', '关中断：单核上没人能插进来',
     'spinlock o->lock：关本核中断 + 跨核自旋'),
    ('等不到时', '睡在 S 上', '自旋版：开中断、让出、再试；阻塞版：挂链表切走',
     'sleep(o, &o->lock)：挂在 chan=o 上切走'),
    ('V 叫醒谁', '一个', '阻塞版：链表里的一个（先来或高优先级）',
     'wakeup(o)：全部，醒来在 while 里重查，抢不到再睡'),
    ('S 会不会为负', '经典写法可为负，负数 = 等待者个数', '阻塞版可为负',
     '不为负，等待者另记在 waiters'),
]


def section_a(s, y):
    y = band(s, y, 'A  PV 原理：变量 S 和两个不可分割的操作',
             '左：定义　中：RTOS 单核实现（参考 Valvano《Real-Time Operating Systems for ARM Cortex-M》）'
             '　右：本内核', PVC)
    h = 46 + 14 * 17 + 6
    card(s, 20, y, 440, h, '① Dijkstra 的 P / V（1965）', PVC, DIJKSTRA, size=12.5)
    card(s, 476, y, 520, h, '② RTOS 单核：关中断就是不可分割（书中写法大意）', HASH, RTOS, mono=True)
    card(s, 1012, y, 568, h, '③ 本内核多核：spinlock + sleep/wakeup', HASH, KSYNC, mono=True)
    for x in (462, 998):
        s.line(x, y + h / 2, x + 12, y + h / 2, color=HASH, sw=1.6)
    y += h + 14
    cols = [20, 150, 420, 900, W - 20]
    rh = 24
    for r, row in enumerate(COMPARE):
        yy = y + r * rh
        if r == 0:
            s.rect(cols[0], yy, cols[-1] - cols[0], rh, fill='#eef1f4', stroke='#ccc', rx=0)
        for c, cell in enumerate(row):
            s.text(cols[c] + 10, yy + 17, cell, size=12, bold=(r == 0 or c == 0),
                   fill=PVC if r == 0 else '#222')
    yb = y + len(COMPARE) * rh
    for cx in cols:
        s.add(f'<line x1="{cx}" y1="{y}" x2="{cx}" y2="{yb}" stroke="#ccc"/>')
    for r in range(len(COMPARE) + 1):
        s.add(f'<line x1="{cols[0]}" y1="{y + r * rh}" x2="{cols[-1]}" y2="{y + r * rh}" '
              f'stroke="#ddd"/>')
    return yb + 24


# ---------------------------------------------------------------------------
# B: three primitives

ROWS = ['解决什么', '和 PV 的关系', '用户接口', '内核实现', 'prodcons 里', '只用它会怎样']
PRIMS = [
    ('atomic：一个变量的一次 get / set', ATOM, [
        ['读、改、写一步完成：', '不丢更新，不读到写了一半的值'],
        ['不是 PV：没有等待，', '只是 P/V 内部“不可分割”那一小段'],
        ['katomic_load / store /', 'fetch_add / cas'],
        ['ksync_atomic：持 o->lock 读改写，', '返回旧值（sync.c:201）'],
        ['put、get 两个下标', 'slot[4] 里的数据'],
        ['不丢更新，但没有就减成负数；', '等条件只能 CAS 重试（忙等）'],
    ]),
    ('mutex：初值为 1 的 P / V，外加主人', MUTX, [
        ['一段代码只许一个进程进：', '几个变量要一起改'],
        ['P(lock) … 临界区 … V(lock)，', '同一个进程先 P 后 V'],
        ['mutex_lock / mutex_unlock', ''],
        ['type = SYNC_MUTEX：value 只取 0/1，', '记 owner；V 置 1 不累加'],
        ['q.lock 包住“读 put → 写 slot', '→ 推进 put”这三步'],
        ['等锁会睡，但等不了“有数据”：', '只能锁、看、放，轮询（spins）'],
    ]),
    ('semaphore：初值为 N 的 P / V，计资源', SEMA, [
        ['等条件、数资源：没有就睡，', '对方 V 时被叫醒'],
        ['一方 P(empty)，另一方 V(empty)：', 'P 和 V 在不同进程里'],
        ['sem_wait / sem_post /', 'sem_post_n'],
        ['type = SYNC_SEM：value ≥ 0 任意，', 'V 累加 n，谁都能 V'],
        ['empty = 4：空格子数', 'full = 0：数据个数'],
        ['能等条件，但两个生产者可能读到', '同一个 put，写进同一格'],
    ]),
]


def section_b(s, y):
    y = band(s, y, 'B  从 PV 得到的三种工具：各管一件事', 'mutexdemo 的三轮正好演示了“只用它会怎样”', PVC)
    lx, cw, gap = 20, 480, 12
    x0 = lx + 96
    rh = 42
    for i, (title, col, cells) in enumerate(PRIMS):
        cx = x0 + i * (cw + gap)
        s.rect(cx, y, cw, 30 + rh * len(ROWS) + 6, fill='#fff', stroke=col, sw=1.5, rx=7)
        s.rect(cx, y, cw, 30, fill=LIGHT[col], stroke=col, sw=1.5, rx=7)
        s.text(cx + 12, y + 20, title, size=13.5, bold=True, fill=col)
        for r, (a, b) in enumerate(cells):
            yy = y + 30 + r * rh
            if r % 2:
                s.rect(cx + 2, yy + 2, cw - 4, rh - 2, fill='#fafafa', stroke='none', rx=0)
            mono = r == 2
            s.text(cx + 14, yy + 18, a, size=12, mono=mono, fill='#222')
            s.text(cx + 14, yy + 35, b, size=12, mono=mono, fill='#222')
    for r, name in enumerate(ROWS):
        yy = y + 30 + r * rh
        s.text(lx, yy + 26, name, size=12, bold=True, fill=PVC)
    return y + 30 + rh * len(ROWS) + 6 + 24


# ---------------------------------------------------------------------------
# C: mutual exclusion and synchronization, one tool each

MUTEX_CODE = [
    '// user/mutexdemo.c 第 2 轮：生产者 +1、消费者 -1，各 2000 次',
    'mutex_lock(&lock);            // P(lock)',
    '  v = sh->count;  …；  sh->count = v ± 1;',
    'mutex_unlock(&lock);          // V(lock)：同一个进程',
]
SEM_CODE = [
    '// 生产者、消费者只用 semaphore：只有一个格子的信箱 box',
    'sem_init(&empty, 1); sem_init(&full, 0);  // 变量 S：空格 1 个，数据 0 个',
    '生产者：sem_wait(&empty); box = i; sem_post(&full);   // P 空格，放，V 数据',
    '消费者：sem_wait(&full);  v = box; sem_post(&empty);  // P 数据，取，V 空格',
]


def lane(s, x, y, w, name, col):
    s.text(x, y + 14, name, size=12, bold=True, fill=col)
    s.add(f'<line x1="{x + 70}" y1="{y + 10}" x2="{x + w}" y2="{y + 10}" '
          f'stroke="#ddd" stroke-width="1"/>')


def seg(s, x0, y, a, b, col, text, kind):
    """A segment on a lane: kind 'run' (solid) or 'wait' (dashed, asleep)."""
    if kind == 'run':
        s.rect(x0 + a, y + 1, b - a, 18, fill=LIGHT[col], stroke=col, sw=1.3, rx=3)
        s.text(x0 + (a + b) / 2, y + 14, text, size=10.5, fill=col, anchor='middle', bold=True)
    else:
        s.rect(x0 + a, y + 4, b - a, 12, fill='#fff', stroke='#aaa', sw=1, rx=6, dash='3,3')
        s.text(x0 + (a + b) / 2, y + 14, text, size=9.5, fill='#888', anchor='middle')


def section_c(s, y):
    y = band(s, y, 'C  互斥和同步：各举一个只用一种工具的例子',
             '互斥 = 不许同时，不管先后　同步（协同）= 规定先后，谁等谁', PVC)
    w, h = 774, 318
    # left: mutual exclusion
    x = 20
    s.rect(x, y, w, h, fill='#fff', stroke=MUTX, sw=1.5, rx=7)
    s.rect(x, y, w, 28, fill=LIGHT[MUTX], stroke=MUTX, sw=1.5, rx=7)
    s.text(x + 12, y + 19, '互斥：只用 mutex —— 不许同时改 count，谁先谁后不管', size=13.5, bold=True,
           fill=MUTX)
    for i, ln in enumerate(MUTEX_CODE):
        s.text(x + 14, y + 48 + i * 17, ln, size=11.2, mono=True,
               fill=GREY if ln.startswith('//') else '#222')
    ty, x0 = y + 128, x + 84
    lane(s, x + 14, ty, w - 30, '生产者', '#2c6fb7')
    lane(s, x + 14, ty + 34, w - 30, '消费者', '#8e44ad')
    for a, b, k, t in ((0, 90, 'run', '+1'), (190, 280, 'run', '+1'), (300, 390, 'run', '+1'),
                       (130, 190, 'wait', '睡在 lock'), (480, 570, 'run', '+1')):
        seg(s, x0, ty, a, b, MUTX, t, k)
    for a, b, k, t in ((40, 90, 'wait', '睡在 lock'), (90, 180, 'run', '−1'),
                       (390, 480, 'run', '−1'), (340, 390, 'wait', '睡在 lock'),
                       (580, 670, 'run', '−1')):
        seg(s, x0, ty + 34, a, b, MUTX, t, k)
    s.text(x0, ty + 70, '临界区（实心）从不重叠；次序是 生产 消费 生产 生产 消费 生产 消费…，每次运行都不同',
           size=11, fill='#555')
    notes = [
        'P(lock) 和 V(lock) 在同一个进程里成对出现：谁拿的锁谁放。',
        '保证的是“结果不坏”：count 最后是 0，不丢更新。',
        ('不保证“顺序对”：消费者可能先减，mutexdemo 里 count 最低到过 -60。', MUTX),
    ]
    for i, n in enumerate(notes):
        n, c = n if isinstance(n, tuple) else (n, '#333')
        s.text(x + 14, ty + 100 + i * 18, n, size=12, fill=c)

    # right: synchronization
    x = 806
    s.rect(x, y, w, h, fill='#fff', stroke=SEMA, sw=1.5, rx=7)
    s.rect(x, y, w, 28, fill=LIGHT[SEMA], stroke=SEMA, sw=1.5, rx=7)
    s.text(x + 12, y + 19, '同步（协同）：只用 semaphore —— 规定先后：先放后取，取了才能再放',
           size=13.5, bold=True, fill=SEMA)
    for i, ln in enumerate(SEM_CODE):
        s.text(x + 14, y + 48 + i * 17, ln, size=11.2, mono=True,
               fill=GREY if ln.startswith('//') else '#222')
    ty, x0 = y + 128, x + 84
    lane(s, x + 14, ty, w - 30, '生产者', '#2c6fb7')
    lane(s, x + 14, ty + 34, w - 30, '消费者', '#8e44ad')
    # producer: put, V(full), sleep on empty until the consumer's V(empty)
    for a, b, k, t in ((0, 60, 'run', '放 1'), (60, 140, 'wait', '睡在 empty'),
                       (140, 200, 'run', '放 2'), (200, 280, 'wait', '睡在 empty'),
                       (280, 340, 'run', '放 3'), (340, 420, 'wait', '睡在 empty'),
                       (420, 480, 'run', '放 4')):
        seg(s, x0, ty, a, b, SEMA, t, k)
    for a, b, k, t in ((0, 60, 'wait', '睡在 full'), (60, 130, 'run', '取 1'),
                       (130, 200, 'wait', '睡在 full'), (200, 270, 'run', '取 2'),
                       (270, 340, 'wait', '睡在 full'), (340, 410, 'run', '取 3'),
                       (410, 480, 'wait', '睡在 full'), (480, 550, 'run', '取 4')):
        seg(s, x0, ty + 34, a, b, SEMA, t, k)
    for t in (60, 200, 340, 480):              # V(full): producer → consumer
        s.line(x0 + t, ty + 19, x0 + t, ty + 34, color=TREE, sw=1.6)
    for t in (130, 270, 410):                  # V(empty): consumer → producer
        s.line(x0 + t, ty + 35, x0 + t + 8, ty + 20, color=TREE, sw=1.6)
    s.text(x0 + 570, ty + 14, '↓ V(full)', size=10.5, fill=SEMA)
    s.text(x0 + 570, ty + 48, '↗ V(empty)', size=10.5, fill=SEMA)
    s.text(x0, ty + 70, '次序被规定死：放 取 放 取…，每次运行都一样', size=11, fill='#555')
    notes = [
        'P 和 V 在不同进程里：生产者 V(full) 通知消费者，消费者 V(empty) 通知生产者。',
        '变量 S 记住通知：先 V 后 P 也不会丢，S 先变成 1，后来的 P 直接通过。',
        ('一个格子、一对一时不要 mutex：empty + full = 1，同一时刻只有一方能碰 box。', SEMA),
        ('格子多了、生产者多了，才要再加 mutex 管下标 —— 就是下面 D 的完整示例。', SEMA),
    ]
    for i, n in enumerate(notes):
        n, c = n if isinstance(n, tuple) else (n, '#333')
        s.text(x + 14, ty + 100 + i * 18, n, size=12, fill=c)
    return y + h + 24


# ---------------------------------------------------------------------------
# D: the complete example, its code tagged with the steps of one run

PRODUCE = [
    ('', 'static void produce(struct shared_queue *q, int value){'),
    ('sem P', '  sem_wait(&q->empty);       // 等一个空格子'),
    ('mutex P', '  mutex_lock(&q->lock);'),
    ('atomic', '  pos = katomic_load(&q->put);             // get'),
    ('atomic', '  katomic_store(&q->slot[pos], value);     // set'),
    ('atomic', '  katomic_store(&q->put, (pos + 1) % NBUF);// set'),
    ('mutex V', '  mutex_unlock(&q->lock);'),
    ('sem V', '  sem_post(&q->full);        // 多了一个数据'),
    ('', '}'),
]
CONSUME = [
    ('', 'static int consume(struct shared_queue *q){'),
    ('sem P', '  sem_wait(&q->full);        // 等一个数据'),
    ('mutex P', '  mutex_lock(&q->lock);'),
    ('atomic', '  pos = katomic_load(&q->get);             // get'),
    ('atomic', '  value = katomic_load(&q->slot[pos]);     // get'),
    ('atomic', '  katomic_store(&q->get, (pos + 1) % NBUF);// set'),
    ('mutex V', '  mutex_unlock(&q->lock);'),
    ('sem V', '  sem_post(&q->empty);       // 还回一个空格子'),
    ('', '  return value;  }'),
]
TAGC = {'sem P': SEMA, 'sem V': SEMA, 'mutex P': MUTX, 'mutex V': MUTX, 'atomic': ATOM}
CIRC = '⓪①②③④⑤⑥⑦⑧⑨⑩'

# Which steps of RUN pass each code line: (step, kind); kind '' plain,
# 'x3' three times, 'sleep' goes to sleep here, 'wake' wakes up here,
# 'wakeup' wakes the other process here.
_PA = [(2, ''), (6, ''), (7, 'x3'), (10, '')]
P_STEPS = {
    1: [(2, ''), (4, ''), (7, 'x3'), (8, 'sleep'), (10, 'wake')],
    2: [(2, ''), (4, 'sleep'), (6, 'wake'), (7, 'x3'), (10, '')],
    3: _PA, 4: _PA, 5: _PA, 6: _PA,
    7: [(2, 'wakeup'), (6, ''), (7, 'x3'), (10, '')],
}
_CA = [(5, ''), (9, '')]
C_STEPS = {
    1: [(1, 'sleep'), (3, 'wake'), (9, '')],
    2: [(3, ''), (9, '')],
    3: _CA, 4: _CA, 5: _CA,
    6: [(5, 'wakeup'), (9, '')],
    7: [(5, ''), (9, 'wakeup')],
}
KIND = {'': '', 'x3': '×3', 'sleep': '睡', 'wake': '醒', 'wakeup': '叫醒对方'}


def code(s, x, y, w, title, rows, steps, who):
    h = 30 + len(rows) * 23 + 8
    s.rect(x, y, w, h, fill='#fbfbfb', stroke='#bbb', rx=6)
    s.text(x + 10, y + 20, title, size=13, bold=True, fill=who)
    s.text(x + w - 12, y + 20, '圈号 = 下面的步骤', size=11, fill=GREY, anchor='end')
    for i, (tag, ln) in enumerate(rows):
        yy = y + 32 + i * 23
        if tag:
            c = TAGC[tag]
            s.rect(x + 8, yy, 62, 18, fill=LIGHT[c], stroke=c, rx=9)
            s.text(x + 39, yy + 13, tag, size=10.5, bold=True, fill=c, anchor='middle')
        s.text(x + 78, yy + 13, ln, size=11.2, mono=True, fill='#222')
        cx = x + 468
        for st, kind in steps.get(i, []):
            label = CIRC[st] + KIND[kind]
            cw = 22 + 12 * len(KIND[kind])
            c = TAGC[tag]
            if kind in ('sleep', 'wake', 'wakeup'):
                s.rect(cx, yy - 1, cw, 20, fill=c if kind == 'sleep' else LIGHT[c], stroke=c, rx=10)
                s.text(cx + cw / 2, yy + 14, label, size=11.5, bold=True,
                       fill='#fff' if kind == 'sleep' else c, anchor='middle')
            else:
                s.rect(cx, yy - 1, cw, 20, fill='#fff', stroke='#bbb', rx=10)
                s.text(cx + cw / 2, yy + 14, label, size=11.5, fill='#333', anchor='middle')
            cx += cw + 4
    return h


PC, CC = '#2c6fb7', '#8e44ad'          # producer, consumer
PF, CF = '#d6e6f7', '#ecdff4'
PSTATE = {
    'run': ('#b9dbb8', '运行'),
    'crit': ('#1e8449', '临界区'),
    'sleep': ('#c8c8c8', '睡眠'),
    'runnable': ('#e5b73b', '就绪'),
}

# (title, notes, events); event = (side, text, state changes, mark)
# side 1 = producer (child), 2 = consumer (parent); mark 'W' = wakes the other
STEPS_D = [
    ('⓪ 父进程建好对象，再 fork 出生产者', [
        '10 个 ksync 对象都在 fork 之前建好，',
        'fork 只复制句柄：两边指向同一批对象。',
        'prodcons 里父进程是消费者，子进程是生产者。',
    ], [
        (2, 'queue_init(&q)', {}, ''),
        (2, '  sem_init(&empty, 4)：空格子 4 个', {}, ''),
        (2, '  sem_init(&full, 0)：数据 0 个', {}, ''),
        (2, '  mutex_init(&lock)：value = 1，空闲', {}, ''),
        (2, '  katomic_init(put、get、slot[4])', {}, ''),
        (1, 'fork() 出来，句柄和父进程相同', {}, ''),
    ]),
    ('① 消费者先到：没有数据，睡在 full', [
        '同步：消费者要等生产者先 V(full)。',
        '睡之前先放 o_full->lock（sleep 里），',
        '不持锁睡觉。',
    ], [
        (2, 'consume()', {}, ''),
        (2, '  sem_wait(&full) → ksync_wait', {}, ''),
        (2, '    full.value == 0', {}, ''),
        (2, '    sleep(o_full, &o_full->lock) → sched()', {'c': 'sleep'}, ''),
    ]),
    ('② 生产者放 1，V(full) 叫醒消费者', [
        'P(empty) 4→3：拿到一个空格子，不睡。',
        'lock 包住“读 put → 写 slot → 推进 put”。',
        'V(full) 把消费者变成就绪；',
        '它要等调度器挑中才运行。',
    ], [
        (1, 'produce(1)', {}, ''),
        (1, '  sem_wait(&empty)：value 4 → 3，通过', {}, ''),
        (1, '  mutex_lock(&lock)：value 1 → 0，owner = 生产者', {'p': 'crit'}, ''),
        (1, '  pos = katomic_load(&put) = 0', {}, ''),
        (1, '  katomic_store(&slot[0], 1)', {}, ''),
        (1, '  katomic_store(&put, 1)', {}, ''),
        (1, '  mutex_unlock(&lock)：value = 1，owner = 0', {'p': 'run'}, ''),
        (1, '  sem_post(&full)：value 0 → 1，wakeup(o_full)', {'c': 'runnable'}, 'W'),
    ]),
    ('③ 消费者醒来，拿到 full 和 lock', [
        '醒来回到 while 再看 value：',
        'wakeup 叫醒全部，可能被别人抢先。',
        '这次 full = 1，减成 0，往下走。',
    ], [
        (2, '    醒来，回到 while：full.value = 1 → 0', {'c': 'run'}, ''),
        (2, '  mutex_lock(&lock)：value 1 → 0，owner = 消费者', {'c': 'crit'}, ''),
    ]),
    ('④ 生产者放 2：empty 通过，lock 被占，睡在 lock', [
        '互斥：等消费者出临界区。',
        '它已经拿到一个空格子（empty = 2），',
        '只差 lock。',
    ], [
        (1, 'produce(2)', {}, ''),
        (1, '  sem_wait(&empty)：value 3 → 2，通过', {}, ''),
        (1, '  mutex_lock(&lock)：value == 0，owner = 消费者', {}, ''),
        (1, '    sleep(o_lock, &o_lock->lock) → sched()', {'p': 'sleep'}, ''),
    ]),
    ('⑤ 消费者取 1，V(lock) 叫醒生产者，V(empty)', [
        'unlock 置 value = 1 再 wakeup：',
        '生产者醒来还要自己再抢一次。',
        'V(empty) 还回空格子，这时没人等 empty。',
    ], [
        (2, '  pos = katomic_load(&get) = 0', {}, ''),
        (2, '  value = katomic_load(&slot[0]) = 1', {}, ''),
        (2, '  katomic_store(&get, 1)', {}, ''),
        (2, '  mutex_unlock(&lock)：value = 1，wakeup(o_lock)', {'c': 'run', 'p': 'runnable'}, 'W'),
        (2, '  sem_post(&empty)：value 2 → 3', {}, ''),
        (2, '  return 1', {}, ''),
    ]),
    ('⑥ 生产者醒来拿到 lock，放 2', [
        '从 ④ 的 sleep 返回，回到 while：',
        'lock.value = 1 → 0，记 owner。',
        'V(full) 0→1：消费者没在等，只是记一笔。',
    ], [
        (1, '    醒来，回到 while：lock.value = 1 → 0', {'p': 'crit'}, ''),
        (1, '  slot[1] = 2；put = 2', {}, ''),
        (1, '  mutex_unlock(&lock)', {'p': 'run'}, ''),
        (1, '  sem_post(&full)：value 0 → 1，没人在等', {}, ''),
    ]),
    ('⑦ 消费者没被调度，生产者连放 3、4、5', [
        '每放一个：empty -1，full +1。',
        '放完缓冲区满：empty = 0，full = 4。',
        'put 绕回 slot[0]：环形缓冲区。',
    ], [
        (2, '（就绪，暂时没被调度）', {'c': 'runnable'}, ''),
        (1, 'produce(3)、produce(4)、produce(5)', {}, ''),
        (1, '  每次 P(empty)、lock、放、unlock、V(full)', {}, ''),
        (1, '  slot[2]=3，slot[3]=4，slot[0]=5，put = 1', {}, ''),
        (1, '  empty 3 → 0，full 1 → 4', {}, ''),
    ]),
    ('⑧ 生产者放 6：缓冲区满，睡在 empty', [
        '同步：等消费者腾出格子再 V(empty)。',
        '它在 lock 之前就睡下，不持 lock：',
        '消费者仍能进临界区取数据。',
    ], [
        (1, 'produce(6)', {}, ''),
        (1, '  sem_wait(&empty)：value == 0', {}, ''),
        (1, '    sleep(o_empty, &o_empty->lock) → sched()', {'p': 'sleep'}, ''),
    ]),
    ('⑨ 消费者取 2，V(empty) 叫醒生产者', [
        '这就是“先 P(empty) 再 P(lock)”的好处：',
        '睡在 empty 的生产者不挡消费者的 lock。',
        '反过来就会死锁。',
    ], [
        (2, 'consume()', {'c': 'run'}, ''),
        (2, '  sem_wait(&full)：value 4 → 3，通过', {}, ''),
        (2, '  mutex_lock(&lock)：value 1 → 0', {'c': 'crit'}, ''),
        (2, '  取 slot[1] = 2；get = 2', {}, ''),
        (2, '  mutex_unlock(&lock)', {'c': 'run'}, ''),
        (2, '  sem_post(&empty)：value 0 → 1，wakeup(o_empty)', {'p': 'runnable'}, 'W'),
    ]),
    ('⑩ 生产者醒来，把 6 放进刚腾出的 slot[1]', [
        '读出顺序 1、2、3、4、5、6：先进先出。',
        '三次睡眠（①full、④lock、⑧empty）',
        '都是 ksync_wait 里同一个 sleep。',
    ], [
        (1, '    醒来，回到 while：empty.value = 1 → 0', {'p': 'run'}, ''),
        (1, '  mutex_lock(&lock)：value 1 → 0', {'p': 'crit'}, ''),
        (1, '  slot[1] = 6；put = 2', {}, ''),
        (1, '  mutex_unlock(&lock)', {'p': 'run'}, ''),
        (1, '  sem_post(&full)：value 3 → 4', {}, ''),
    ]),
]

# after each step: empty, full, lock value, owner, sleepers {obj: who}, slots, put, get
SNAP_D = [
    (4, 0, 1, '', {}, [None] * 4, 0, 0),
    (4, 0, 1, '', {'full': 'C'}, [None] * 4, 0, 0),
    (3, 1, 1, '', {}, [1, None, None, None], 1, 0),
    (3, 0, 0, 'C', {}, [1, None, None, None], 1, 0),
    (2, 0, 0, 'C', {'lock': 'P'}, [1, None, None, None], 1, 0),
    (3, 0, 1, '', {}, [None] * 4, 1, 1),
    (3, 1, 1, '', {}, [None, 2, None, None], 2, 1),
    (0, 4, 1, '', {}, [5, 2, 3, 4], 1, 1),
    (0, 4, 1, '', {'empty': 'P'}, [5, 2, 3, 4], 1, 1),
    (1, 3, 1, '', {}, [5, None, 3, 4], 1, 2),
    (0, 4, 1, '', {}, [5, 6, 3, 4], 2, 2),
]
WHO = {'P': ('生产者', PC, PF), 'C': ('消费者', CC, CF)}

XP, XPT = 26, 44          # producer state bar, text
XS = 448                  # snapshot
XC, XCT = 958, 976        # consumer state bar, text
XN = 1336                 # notes
ROWD, HEADD, SHD = 19, 26, 132


def snapshot_d(s, x, y, d):
    empty, full, lv, owner, sleepers, slots, put, get = d
    objs = (('empty', 'SEM', empty, SEMA), ('full', 'SEM', full, SEMA),
            ('lock', 'MUTEX', lv, MUTX))
    for i, (name, typ, v, col) in enumerate(objs):
        bx = x + i * 160
        s.rect(bx, y, 150, 70, fill='#fff', stroke=col, sw=1.3, rx=6)
        s.text(bx + 8, y + 16, name, size=12, mono=True, bold=True, fill=col)
        s.text(bx + 142, y + 16, typ, size=9.5, fill=GREY, anchor='end')
        if name == 'lock':
            who = WHO.get(owner)
            lock(s, bx + 8, y + 20, who[1] if who else '#aaa', bool(who))
            s.text(bx + 30, y + 36, f'value={v}', size=11.5, mono=True, bold=True,
                   fill=MUTX if v == 0 else GREY)
            s.text(bx + 8, y + 50, f'owner = {who[0] if who else "无"}', size=10.5,
                   fill=who[1] if who else GREY)
        else:
            for k in range(4):
                s.add(f'<circle cx="{bx + 14 + k * 17}" cy="{y + 31}" r="6" '
                      f'fill="{col if k < v else "#fff"}" stroke="{col}" stroke-width="1.2"/>')
            s.text(bx + 88, y + 36, f'value={v}', size=11.5, mono=True, bold=True,
                   fill=col if v else GREY)
        sl = sleepers.get(name)
        if sl:
            nm, c, f = WHO[sl]
            s.rect(bx + 6, y + 54 if name != 'lock' else y + 56, 138, 12 if name == 'lock' else 14,
                   fill=f, stroke=c, rx=6)
            s.text(bx + 75, y + 65, f'睡着：{nm}', size=10, bold=True, fill=c, anchor='middle')
        elif name != 'lock':
            s.text(bx + 8, y + 63, '没人睡在这里', size=10, fill='#bbb')
    # ring buffer
    ry = y + 82
    s.text(x, ry + 15, 'slot', size=11, mono=True, bold=True, fill=ATOM)
    for k in range(4):
        cx = x + 40 + k * 50
        v = slots[k]
        s.rect(cx, ry, 44, 22, fill=LIGHT[ATOM] if v else '#fff', stroke=ATOM, rx=3)
        if v:
            s.text(cx + 22, ry + 16, str(v), size=12, mono=True, bold=True, fill=ATOM,
                   anchor='middle')
    s.text(x + 40 + put * 50 + 11, ry + 34, '▲p', size=9, fill=ATOM, anchor='middle')
    s.text(x + 40 + get * 50 + 33, ry + 34, '▲g', size=9, fill=CC, anchor='middle')
    s.text(x + 250, ry + 15, f'put(▲p) = {put}　get(▲g) = {get}', size=11, mono=True, fill=ATOM)
    s.text(x + 250, ry + 33, '（atomic 对象，每次读写一次系统调用）', size=10, fill=GREY)


def section_d(s, y):
    y = band(s, y, 'D  完整示例：user/prodcons.c 两个进程一步一步怎么交互',
             'RTOS 书里的 FIFO 同一结构：RoomLeft = empty，CurrentSize = full，FIFOmutex = lock', PVC)
    h = code(s, 20, y, 774, '生产者 produce()（子进程）', PRODUCE, P_STEPS, PC)
    code(s, 806, y, 774, '消费者 consume()（父进程）', CONSUME, C_STEPS, CC)
    y += h + 14

    hy = y
    s.rect(XP - 6, hy, 400, 32, fill=PF, stroke=PC, sw=1.4)
    s.text(XP + 4, hy + 21, '生产者（子进程）执行的语句', size=13, bold=True, fill=PC)
    s.rect(XS - 4, hy, 496, 32, fill='#f6f6f6', stroke='#999', sw=1.2)
    s.text(XS + 6, hy + 21, '这一步之后的对象：value、谁持有 lock、谁睡在哪', size=12.5,
           bold=True, fill='#333')
    s.rect(XC - 6, hy, 366, 32, fill=CF, stroke=CC, sw=1.4)
    s.text(XC + 4, hy + 21, '消费者（父进程）执行的语句', size=13, bold=True, fill=CC)
    s.text(XN, hy + 21, '说明', size=13, bold=True, fill='#333')

    st = {'p': 'run', 'c': 'run'}
    rows = []
    y = hy + 42
    for si, (title, notes, events) in enumerate(STEPS_D):
        top = y
        need = max(HEADD + len(events) * ROWD + 8, HEADD + len(notes) * 17 + 10, SHD + 8)
        bg = '#f3f5f8' if si % 2 == 0 else '#ffffff'
        s.add(f'<rect x="14" y="{top}" width="{W - 28}" height="{need}" fill="{bg}"/>')
        s.text(XPT, top + 18, title, size=12.5, bold=True, fill='#222')
        rows.append((top, top + HEADD, dict(st)))
        for i, t in enumerate(notes):
            s.text(XN, top + 18 + i * 17, t, size=11, fill='#333')
        snapshot_d(s, XS, top + 22, SNAP_D[si])
        yy = top + HEADD
        for side, text, ch, mark in events:
            st.update(ch)
            rows.append((yy, yy + ROWD, dict(st)))
            tx = XPT if side == 1 else XCT
            if mark == 'W':
                s.add(f'<rect x="{tx - 4}" y="{yy + 1}" width="{372 if side == 1 else 352}" '
                      f'height="{ROWD - 2}" fill="{LIGHT[SEMA] if "sem" in text else LIGHT[MUTX]}"/>')
            s.text(tx, yy + 14, text, size=10.8, mono=True, fill='#1d3557' if side == 1 else '#4a235a')
            yy += ROWD
        rows.append((yy, top + need, dict(st)))
        y = top + need

    def runs(key):
        out = []
        for y0, y1, snap in rows:
            v = snap[key]
            if out and out[-1][2] == v and abs(out[-1][1] - y0) < 0.5:
                out[-1][1] = y1
            else:
                out.append([y0, y1, v])
        return out

    for key, x in (('p', XP), ('c', XC)):
        for y0, y1, v in runs(key):
            col, label = PSTATE[v]
            s.add(f'<rect x="{x - 6}" y="{y0}" width="12" height="{y1 - y0}" fill="{col}"/>')
            if y1 - y0 >= 40 and v != 'run':
                cx, cy = x, (y0 + y1) / 2
                tc = '#fff' if v == 'crit' else '#333'
                s.add(f'<text x="{cx}" y="{cy}" font-family="PingFang SC, sans-serif" '
                      f'font-size="10" fill="{tc}" font-weight="bold" text-anchor="middle" '
                      f'dominant-baseline="middle" transform="rotate(-90 {cx} {cy})">{label}</text>')

    # legend + order note
    y += 12
    lx = 26
    for k in ('run', 'crit', 'sleep', 'runnable'):
        col, label = PSTATE[k]
        s.add(f'<rect x="{lx}" y="{y + 3}" width="12" height="14" fill="{col}"/>')
        s.text(lx + 17, y + 14, label, size=11)
        lx += 34 + len(label) * 13
    s.rect(lx, y + 2, 40, 16, fill=LIGHT[SEMA], stroke='none', rx=0)
    s.text(lx + 46, y + 14, '底色 = 这一句叫醒了对方', size=11)
    lx += 220
    for c, label in ((PC, '生产者持有 lock'), (CC, '消费者持有 lock'), ('#aaa', 'lock 空闲')):
        lock(s, lx, y - 2, c, c != '#aaa')
        s.text(lx + 22, y + 14, label, size=11)
        lx += 40 + len(label) * 12
    y += 30
    s.rect(20, y, W - 40, 50, fill='#fff8e6', stroke=KERN, rx=6)
    s.text(32, y + 20, '顺序：先 P(empty) 再 P(lock)，不能反。', size=12.5, bold=True, fill=KERN)
    s.text(300, y + 20, '反过来，⑧ 里生产者会拿着 lock 睡在 empty 上；消费者在 ⑨ 拿不到 lock，'
           '也就不能 V(empty)，两边都睡死（死锁）。', size=12, fill='#333')
    s.text(32, y + 40, '睡在 full / empty（①⑧）是等条件：同步；睡在 lock（④）是等别人出临界区：互斥；'
           '三处都是 while(value == 0) sleep(o, &o->lock)。每一次 get/set 由 atomic 保证不被打断。',
           size=12, fill='#333')
    return y + 50 + 20



def figure():
    s = Svg(W, 10)
    s.text(20, 34, 'PV 原语 → atomic、mutex、semaphore → 生产者 / 消费者', size=21, bold=True)
    s.text(20, 56, '三样东西各管一件事：atomic 管一次 get/set 不被打断，mutex 管一组读写不被同时进入，'
           'semaphore 管“有没有”并在没有时睡眠', size=12.5, fill='#555')
    y = 74
    for sec in (section_a, section_b, section_c, section_d):
        y = sec(s, y)
    s.h = y
    return s.render().replace(f'width="{s.w}" height="{s.h}">',
                              f'width="100%" style="max-width:{s.w}px">', 1).replace(
        '<svg xmlns=', '<svg xml:space="preserve" xmlns=', 1)


def main():
    path = os.path.join(IMG, 'pv-prodcons.svg')
    with open(path, 'w', encoding='utf-8') as f:
        f.write(figure())
    print('wrote', os.path.relpath(path, os.path.dirname(IMG)))


if __name__ == '__main__':
    main()
