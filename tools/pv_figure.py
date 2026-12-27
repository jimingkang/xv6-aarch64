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
    s.text(x + w - 12, y + 20, '圈号 = 下表的步骤', size=11, fill=GREY, anchor='end')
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


RUN = [
    ('', '初始：sem_init(empty, 4)；sem_init(full, 0)；mutex_init(lock)', 4, 0,
     [None] * 4, 0, 0, '运行', '运行'),
    ('C', 'P(full)：value = 0 → 在 ksync_wait 里 sleep(o_full)', 4, 0,
     [None] * 4, 0, 0, '运行', 'zz full'),
    ('P', '放 1：P(empty) 4→3；lock；slot[0]=1，put=1；unlock；V(full) 0→1，wakeup(o_full)', 3, 1,
     [1, None, None, None], 1, 0, '运行', '就绪'),
    ('C', '醒，while 再看 full=1 → 0；mutex_lock 拿到 lock', 3, 0,
     [1, None, None, None], 1, 0, '运行', '持 lock'),
    ('P', '放 2：P(empty) 3→2；mutex_lock：lock 被占 → sleep(o_lock)', 2, 0,
     [1, None, None, None], 1, 0, 'zz lock', '持 lock'),
    ('C', '取 slot[0]=1，get=1；unlock：V(lock)，wakeup(o_lock)；V(empty) 2→3', 3, 0,
     [None] * 4, 1, 1, '就绪', '运行'),
    ('P', '醒，拿到 lock；slot[1]=2，put=2；unlock；V(full) 0→1', 3, 1,
     [None, 2, None, None], 2, 1, '运行', '运行'),
    ('P', '消费者暂时没被调度，整个 produce 跑 3 遍，放 3、4、5：empty 3→0，full 1→4', 0, 4,
     [5, 2, 3, 4], 1, 1, '运行', '就绪'),
    ('P', '放 6：P(empty)：value = 0 → sleep(o_empty)（缓冲区满）', 0, 4,
     [5, 2, 3, 4], 1, 1, 'zz empty', '就绪'),
    ('C', 'P(full) 4→3；lock；取 slot[1]=2，get=2；unlock；V(empty) 0→1，wakeup(o_empty)', 1, 3,
     [5, None, 3, 4], 1, 2, '就绪', '运行'),
    ('P', '醒，empty 1→0；lock；slot[1]=6，put=2；unlock；V(full) 3→4', 0, 4,
     [5, 6, 3, 4], 2, 2, '运行', '运行'),
]


def run_table(s, y):
    cols = [20, 60, 96, 760, 830, 900, 1210, 1390, W - 20]
    heads = ['步', '谁', '做了什么', 'empty', 'full', 'slot[0..3]　（▲p = put，▲g = get）',
             '生产者', '消费者']
    rh = 34
    s.rect(cols[0], y, cols[-1] - cols[0], 26, fill='#eef1f4', stroke='#ccc', rx=0)
    for c, hd in enumerate(heads):
        s.text(cols[c] + 8, y + 18, hd, size=12, bold=True, fill=PVC)
    y0 = y + 26
    for r, (who, what, em, fu, slots, put, get, ps, cs) in enumerate(RUN):
        yy = y0 + r * rh
        if r % 2:
            s.rect(cols[0], yy, cols[-1] - cols[0], rh, fill='#fafafa', stroke='none', rx=0)
        s.text(cols[0] + 20, yy + 22, CIRC[r], size=15, fill=PVC, anchor='middle')
        wc = '#2c6fb7' if who == 'P' else '#8e44ad' if who == 'C' else '#666'
        s.text(cols[1] + 8, yy + 21, who, size=12.5, bold=True, fill=wc)
        s.text(cols[2] + 8, yy + 21, what, size=11.5, fill='#222')
        for c, v in ((3, em), (4, fu)):
            s.text(cols[c] + 30, yy + 21, str(v), size=13, mono=True, bold=True,
                   fill=SEMA if v else GREY, anchor='middle')
        for k in range(4):
            cx = cols[5] + 10 + k * 44
            v = slots[k]
            s.rect(cx, yy + 5, 38, 20, fill=LIGHT[ATOM] if v else '#fff', stroke=ATOM, rx=3)
            if v:
                s.text(cx + 19, yy + 19, str(v), size=11.5, mono=True, bold=True, fill=ATOM,
                       anchor='middle')
        s.text(cols[5] + 10 + put * 44 + 10, yy + 33, '▲p', size=8.5, fill=ATOM,
               anchor='middle')
        s.text(cols[5] + 10 + get * 44 + 29, yy + 33, '▲g', size=8.5, fill='#8e44ad',
               anchor='middle')
        for c, st in ((6, ps), (7, cs)):
            sleep = st.startswith('zz')
            col = SEMA if sleep and 'lock' not in st else MUTX if sleep else '#333'
            if sleep:
                s.rect(cols[c] + 6, yy + 6, 110, 22, fill=LIGHT[col], stroke=col, rx=11)
                s.text(cols[c] + 61, yy + 21, '睡在 ' + st[3:], size=11.5, bold=True, fill=col,
                       anchor='middle')
            else:
                s.text(cols[c] + 10, yy + 21, st, size=12, fill=col)
    yb = y0 + len(RUN) * rh
    for cx in cols:
        s.add(f'<line x1="{cx}" y1="{y}" x2="{cx}" y2="{yb}" stroke="#ddd"/>')
    s.add(f'<line x1="{cols[0]}" y1="{yb}" x2="{cols[-1]}" y2="{yb}" stroke="#ccc"/>')
    return yb


def section_d(s, y):
    y = band(s, y, 'D  完整示例：user/prodcons.c，代码旁的圈号就是下表这次运行的步骤',
             'RTOS 书里的 FIFO 同一结构：RoomLeft = empty，CurrentSize = full，FIFOmutex = lock', PVC)
    h = code(s, 20, y, 774, '生产者 produce()', PRODUCE, P_STEPS, '#2c6fb7')
    code(s, 806, y, 774, '消费者 consume()', CONSUME, C_STEPS, '#8e44ad')
    y += h + 10
    s.text(20, y + 14, '实心圈号是在这一行睡下（⑧睡、④睡、①睡），浅色是在这一行醒来或叫醒对方；'
           '③④⑤ 是 mutex 的互斥，①②⑧⑨⑩ 是 semaphore 的同步，每一行 get/set 由 atomic 保证。',
           size=12, fill='#333')
    y += 26
    yb = run_table(s, y)
    y = yb + 12
    s.rect(20, y, W - 40, 50, fill='#fff8e6', stroke=KERN, rx=6)
    s.text(32, y + 20, '顺序：先 P(empty) 再 P(lock)，不能反。', size=12.5, bold=True, fill=KERN)
    s.text(300, y + 20, '反过来，缓冲区满时生产者拿着 lock 睡在 empty 上；消费者要先拿 lock 才能取数据、'
           'V(empty)，于是两边都睡死（死锁）。', size=12, fill='#333')
    s.text(32, y + 40, '读出来的顺序是 1、2、3、4、5、6，先进先出。睡在 full / empty 是等条件（同步），'
           '睡在 lock 是等别人出临界区（互斥），三处都是 while(value == 0) sleep(o, &o->lock)。',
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
