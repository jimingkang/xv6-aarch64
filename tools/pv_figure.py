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
    '信号量 S = 一个整数 + 一个等待集合',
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
    ('S 初值 N：N 个资源（计数信号量）', SEMA),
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
    y = band(s, y, 'A  PV 原理：信号量 S 和两个不可分割的操作',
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
# C: the complete example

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


def code(s, x, y, w, title, rows):
    s.rect(x, y, w, 30 + len(rows) * 21 + 8, fill='#fbfbfb', stroke='#bbb', rx=6)
    s.text(x + 10, y + 20, title, size=13, bold=True, fill='#222')
    for i, (tag, ln) in enumerate(rows):
        yy = y + 32 + i * 21
        if tag:
            c = TAGC[tag]
            s.rect(x + 8, yy, 62, 17, fill=LIGHT[c], stroke=c, rx=8)
            s.text(x + 39, yy + 13, tag, size=10.5, bold=True, fill=c, anchor='middle')
        s.text(x + 78, yy + 13, ln, size=11.2, mono=True, fill='#222')
    return 30 + len(rows) * 21 + 8


def queue(s, x, y, w):
    h = 226
    s.rect(x, y, w, h, fill='#fff', stroke='#999', rx=7)
    s.text(x + 10, y + 20, 'struct shared_queue q：用户栈上 10 个句柄 → 内核 10 个 ksync 对象',
           size=11.5, bold=True, fill='#333')
    # semaphores as tokens
    for i, (name, n, note) in enumerate((('empty', 4, '空格子：生产者 P、消费者 V'),
                                          ('full', 0, '数据：消费者 P、生产者 V'))):
        yy = y + 38 + i * 36
        s.rect(x + 12, yy, 70, 26, fill=LIGHT[SEMA], stroke=SEMA, rx=4)
        s.text(x + 47, yy + 18, f'{name}={n}', size=11.5, mono=True, bold=True, fill=SEMA,
               anchor='middle')
        for k in range(4):
            filled = k < n
            s.add(f'<circle cx="{x + 100 + k * 20}" cy="{yy + 13}" r="7" '
                  f'fill="{SEMA if filled else "#fff"}" stroke="{SEMA}" stroke-width="1.3"/>')
        s.text(x + 186, yy + 18, note, size=11, fill='#555')
    # mutex
    yy = y + 110
    s.rect(x + 12, yy, 70, 26, fill=LIGHT[MUTX], stroke=MUTX, rx=4)
    lock(s, x + 18, yy + 3, MUTX, False)
    s.text(x + 58, yy + 18, 'lock', size=11.5, mono=True, bold=True, fill=MUTX, anchor='middle')
    s.text(x + 100, yy + 18, 'value=1（空闲）owner=0：包住下标和格子的一组读写',
           size=11, fill='#555')
    # ring buffer
    yy = y + 150
    s.text(x + 12, yy + 10, 'atomic：', size=11.5, bold=True, fill=ATOM)
    for k in range(4):
        cx = x + 80 + k * 64
        s.rect(cx, yy, 58, 30, fill=LIGHT[ATOM], stroke=ATOM, rx=3)
        s.text(cx + 29, yy + 20, f'slot[{k}]', size=11, mono=True, fill=ATOM, anchor='middle')
    s.text(x + 80 + 29, yy + 48, '▲ put=0', size=11, mono=True, fill=ATOM, anchor='middle')
    s.text(x + 80 + 29, yy + 64, '▲ get=0', size=11, mono=True, fill=ATOM, anchor='middle')
    s.text(x + 348, yy + 12, '环形缓冲区：', size=11, fill='#555')
    s.text(x + 348, yy + 28, 'put 是生产者下一格，', size=11, fill='#555')
    s.text(x + 348, yy + 44, 'get 是消费者下一格；', size=11, fill='#555')
    s.text(x + 348, yy + 60, '每次 get/set 一次系统调用', size=11, fill='#555')
    return h


def section_c(s, y):
    y = band(s, y, 'C  完整示例：user/prodcons.c 一个生产者、一个消费者、容量 4',
             'RTOS 书里的 FIFO 是同一个结构：RoomLeft = empty，CurrentSize = full，FIFOmutex = lock', PVC)
    h1 = code(s, 20, y, 520, '生产者 produce()', PRODUCE)
    code(s, 552, y, 520, '消费者 consume()', CONSUME)
    queue(s, 1084, y, 496)
    y += max(h1, 226) + 12
    # order note
    s.rect(20, y, W - 40, 50, fill='#fff8e6', stroke=KERN, rx=6)
    s.text(32, y + 20, '顺序：先 P(empty) 再 P(lock)，不能反。', size=12.5, bold=True, fill=KERN)
    s.text(300, y + 20, '反过来，缓冲区满时生产者拿着 lock 睡在 empty 上；消费者要先拿 lock 才能取数据、'
           'V(empty)，于是两边都睡死（死锁）。', size=12, fill='#333')
    s.text(32, y + 40, '一层管一件事：sem 等“有没有”，mutex 管“别同时改这一组”，atomic 保证“每次 get/set 不被打断”。'
           '一对一时 put/get 各只有一方写，lock 是为多个生产者或消费者准备的。', size=12, fill='#333')
    return y + 50 + 24


# ---------------------------------------------------------------------------
# D: a run

RUN = [
    ('0', '', '初始：sem_init(empty, 4)；sem_init(full, 0)；mutex_init(lock)', 4, 0,
     [None] * 4, 0, 0, '运行', '运行'),
    ('1', 'C', 'P(full)：value = 0 → 在 ksync_wait 里 sleep(o_full)', 4, 0,
     [None] * 4, 0, 0, '运行', 'zz full'),
    ('2', 'P', '放 1：P(empty) 4→3；lock；slot[0]=1，put=1；unlock；V(full) 0→1，wakeup(o_full)', 3, 1,
     [1, None, None, None], 1, 0, '运行', '就绪'),
    ('3', 'C', '醒，while 再看 full=1 → 0；mutex_lock 拿到 lock', 3, 0,
     [1, None, None, None], 1, 0, '运行', '持 lock'),
    ('4', 'P', '放 2：P(empty) 3→2；mutex_lock：lock 被占 → sleep(o_lock)', 2, 0,
     [1, None, None, None], 1, 0, 'zz lock', '持 lock'),
    ('5', 'C', '取 slot[0]=1，get=1；unlock：V(lock)，wakeup(o_lock)；V(empty) 2→3', 3, 0,
     [None] * 4, 1, 1, '就绪', '运行'),
    ('6', 'P', '醒，拿到 lock；slot[1]=2，put=2；unlock；V(full) 0→1', 3, 1,
     [None, 2, None, None], 2, 1, '运行', '运行'),
    ('7', 'P', '消费者暂时没被调度，连放 3、4、5：empty 3→0，full 1→4', 0, 4,
     [5, 2, 3, 4], 1, 1, '运行', '就绪'),
    ('8', 'P', '放 6：P(empty)：value = 0 → sleep(o_empty)（缓冲区满）', 0, 4,
     [5, 2, 3, 4], 1, 1, 'zz empty', '就绪'),
    ('9', 'C', '取 slot[1]=2，get=2；V(empty) 0→1，wakeup(o_empty)', 1, 3,
     [5, None, 3, 4], 1, 2, '就绪', '运行'),
    ('10', 'P', '醒，empty 1→0；slot[1]=6，put=2；V(full) 3→4', 0, 4,
     [5, 6, 3, 4], 2, 2, '运行', '运行'),
]


def section_d(s, y):
    y = band(s, y, 'D  跑一遍：进程睡在三个地方（full、lock、empty），都是 ksync_wait 里的同一个 sleep',
             'P = 生产者　C = 消费者　zz = 睡眠', PVC)
    cols = [20, 60, 96, 760, 830, 900, 1210, 1390, W - 20]
    heads = ['#', '谁', '做了什么', 'empty', 'full', 'slot[0..3]　（▲p = put，▲g = get）', '生产者', '消费者']
    rh = 34
    s.rect(cols[0], y, cols[-1] - cols[0], 26, fill='#eef1f4', stroke='#ccc', rx=0)
    for c, hd in enumerate(heads):
        s.text(cols[c] + 8, y + 18, hd, size=12, bold=True, fill=PVC)
    y0 = y + 26
    for r, (n, who, what, em, fu, slots, put, get, ps, cs) in enumerate(RUN):
        yy = y0 + r * rh
        if r % 2:
            s.rect(cols[0], yy, cols[-1] - cols[0], rh, fill='#fafafa', stroke='none', rx=0)
        s.text(cols[0] + 8, yy + 21, n, size=12, mono=True, fill='#666')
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
    s.text(20, yb + 22, '读出来的顺序是 1、2、3、4、5、6：环形缓冲区保持先进先出。睡在 full / empty 是等条件（semaphore），'
           '睡在 lock 是等别人出临界区（mutex），三处都是 while(value == 0) sleep(o, &o->lock)。',
           size=12, fill='#333')
    return yb + 36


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
