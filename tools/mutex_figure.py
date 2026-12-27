#!/usr/bin/env python3
"""Two processes contending for one kernel mutex (kernel/core/mutex.c).

  python3 tools/mutex_figure.py     write doc/readme/images/mutex-two-procs.svg

Each row is one step in time.  The middle lanes show who holds m->wait_lock,
m->owner, the wait queue and P2->lock after that step; the bars beside the
text show what each process is doing.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from epoll_figures import Svg, IMG, RED, HASH, TREE, READY  # noqa: E402

P1C, P2C = '#2c6fb7', '#8e44ad'
P1F, P2F = '#d6e6f7', '#ecdff4'
PSTATE = {
    'run': ('#b9dbb8', '运行'),
    'crit': ('#1e8449', '临界区'),
    'spin': (RED, '自旋'),
    'sleep': ('#c8c8c8', '睡眠'),
    'runnable': ('#e5b73b', '就绪'),
}

# (side, text, changes, mark)   side: 1 = P1, 2 = P2, 's' = CPU1's scheduler
STEPS = [
    ('① P1 拿锁：没人竞争', [
        'wait_lock 只保护 owner / head / tail 几个字段，',
        '持有时间只有几条指令。',
        '无竞争时一次拿、一次放，不睡眠。',
    ], [
        (1, 'mutex_lock(m)', {}, ''),
        (1, '  acquire(&m->wait_lock)：push_off 关中断', {'wl': 'P1'}, ''),
        (1, '    ldaxrb 读到 0 → stxrb 写 1 成功', {}, ''),
        (1, '  owner == 0 && head == 0 → owner = P1', {'ow': 'P1'}, ''),
        (1, '  release(&m->wait_lock)：stlr 0，pop_off', {'wl': ''}, ''),
        (1, '  返回，进入临界区', {'s1': 'crit'}, ''),
    ]),
    ('② P2 来拿锁：发现已被占', [
        '等待者 waiter 放在 P2 自己的内核栈上，',
        '不分配内存。',
        '这时 P2 还持着 wait_lock，别人改不了队列。',
    ], [
        (2, 'mutex_lock(m)', {}, ''),
        (2, '  acquire(&m->wait_lock) 成功', {'wl': 'P2'}, ''),
        (2, '  owner = P1 ≠ 0 → 要排队', {}, ''),
        (2, '  栈上 waiter = {task = P2, granted = 0}', {}, ''),
        (2, '  head = tail = &waiter', {'q': '[P2]'}, ''),
    ]),
    ('③ P1 放锁：撞上 wait_lock，自旋', [
        '第一层等待：在自旋锁上忙等。',
        'CPU0 关着中断停在 wfe，',
        '只等 P2 那几条指令，不会等到 P2 睡醒。',
    ], [
        (1, 'mutex_unlock(m)', {'s1': 'run'}, ''),
        (1, '  acquire(&m->wait_lock)：push_off 关中断', {}, ''),
        (1, '    ldaxrb 读到 1 → wfe，CPU0 停住', {'s1': 'spin'}, 'R'),
    ]),
    ('④ P2 去睡：先拿 P2->lock，再放 wait_lock', [
        '第二层等待：在 mutex 上睡眠，不占 CPU。',
        '不丢唤醒：P2 放 wait_lock 之前已拿到 P2->lock；',
        'P1 的 wakeup 必须拿 P2->lock，这把锁要等',
        'P2 已经 SLEEPING、切走之后，',
        '才由 scheduler 放开。',
    ], [
        (2, '  while(!granted) sleep(&waiter, &m->wait_lock)', {}, ''),
        (2, '    acquire(&P2->lock)', {'pl': 'P2'}, ''),
        (2, '    release(&m->wait_lock)：stlr 0 → CPU0 收到事件', {'wl': ''}, 'EV'),
        (1, '    wfe 醒 → ldaxrb 读到 0 → stxrb 1：拿到', {'wl': 'P1', 's1': 'run'}, 'EVT'),
        (2, '    chan = &waiter；state = SLEEPING', {'s2': 'sleep'}, ''),
        (2, '    sched() → swtch 到 CPU1 的 scheduler', {}, ''),
        ('s', 'scheduler(CPU1)：swtch 返回 → release(&P2->lock)', {'pl': ''}, ''),
    ]),
    ('⑤ P1 把锁直接交给 P2', [
        '直接交接：unlock 里就把 owner 设成 P2。',
        'P1 如果马上再 mutex_lock，看到 owner = P2，',
        '只能排到队尾，不能插队。',
        'wakeup 要扫整个进程链表，全程持着 wait_lock。',
    ], [
        (1, '  owner == P1 ✓（不是就 panic）', {}, ''),
        (1, '  w = head；head = tail = 0', {'q': ''}, ''),
        (1, '  owner = P2；w->granted = 1', {'ow': 'P2'}, ''),
        (1, '  wakeup(&waiter)：遍历进程链表', {}, ''),
        (1, '    acquire(&P2->lock)（CPU1 没放就再自旋）', {'pl': 'P1'}, ''),
        (1, '    SLEEPING && chan == &waiter → make_runnable', {'s2': 'runnable'}, 'WK'),
        (1, '    release(&P2->lock)', {'pl': ''}, ''),
        (1, '  release(&m->wait_lock)：stlr 0，pop_off', {'wl': ''}, ''),
        (1, '  返回，P1 继续做别的', {}, ''),
    ]),
    ('⑥ P2 被调度回来：拿到 mutex', [
        '交接空窗：从 ⑤ 到这里，锁已属于 P2，',
        '却没人在临界区里跑，要等调度器挑中 P2。',
        'Linux 默认允许正在运行的进程插队，',
        '就是为了填这个空窗。',
        'granted 挡住假唤醒：没被授予就继续睡。',
    ], [
        ('s', 'scheduler：acquire(&P2->lock)，RUNNING，swtch', {'pl': 'P2', 's2': 'run'}, ''),
        (2, '    sched() 返回 → chan = 0；release(&P2->lock)', {'pl': ''}, ''),
        (2, '    acquire(&m->wait_lock)', {'wl': 'P2'}, ''),
        (2, '  granted == 1 → 退出循环（owner 已是 P2）', {}, ''),
        (2, '  release(&m->wait_lock)', {'wl': ''}, ''),
        (2, '  返回，进入临界区', {'s2': 'crit'}, ''),
    ]),
    ('⑦ P2 放锁：没人在等', [
        '队列空：owner 清 0，下一个来的直接拿到。',
    ], [
        (2, 'mutex_unlock(m)', {'s2': 'run'}, ''),
        (2, '  acquire(&m->wait_lock)', {'wl': 'P2'}, ''),
        (2, '  owner == P2 ✓；head == 0 → owner = 0', {'ow': ''}, ''),
        (2, '  release(&m->wait_lock)', {'wl': ''}, ''),
    ]),
]

# One snapshot of the data structures per step, drawn in the middle column:
# who holds m->wait_lock, who owns the mutex, the waiter on P2's stack, and
# who holds P2->lock.
SNAPS = [
    dict(cap='此刻：wait_lock 已放开，mutex 仍归 P1', wl='', ow='P1', waiter=None,
         p1='临界区', p2='运行（别处）', pl='', chan=False),
    dict(cap='此刻：P2 持 wait_lock，挂上 waiter', wl='P2', ow='P1', waiter=0, q=True,
         p1='临界区', p2='运行', pl='', chan=False),
    dict(cap='此刻：P1 在 wait_lock 上 wfe 自旋', wl='P2', ow='P1', waiter=0, q=True,
         p1='自旋', p2='运行', pl='', chan=False, spin=True),
    dict(cap='此刻：wait_lock 换到 P1，P2->lock 留在 CPU1', wl='P1', ow='P1', waiter=0, q=True,
         p1='运行', p2='SLEEPING', pl='P2', chan=True),
    dict(cap='此刻：wakeup 中，P1 同时持两把自旋锁', wl='P1', ow='P2', waiter=1, q=False,
         p1='运行', p2='就绪', pl='P1', chan=True, wake=True),
    dict(cap='此刻：P2 重新拿到 wait_lock，granted = 1', wl='P2', ow='P2', waiter=1, q=False,
         p1='运行', p2='运行', pl='', chan=False),
    dict(cap='此刻：全部放开，owner = 0', wl='', ow='', waiter=None,
         p1='运行', p2='运行', pl='', chan=False, gone=True),
]
STATE_COL = {'临界区': '#1e8449', '运行': '#5a8f59', '运行（别处）': '#5a8f59',
             '自旋': RED, 'SLEEPING': '#777', '就绪': '#b7860b'}

W = 1650
X1, X1T = 26, 44          # P1 state bar, P1 text
XS = 424                  # snapshot column
X2, X2T = 952, 970        # P2 state bar, P2 text
XN = 1340                 # notes
ROW, HEAD = 19, 26
SH = 168                  # snapshot height


def holder_fill(v):
    return {'P1': (P1F, P1C), 'P2': (P2F, P2C)}.get(v, ('#ffffff', '#999'))


def padlock(s, x, y, v):
    """A small padlock at (x, y) (top-left), filled by its holder."""
    fill, stroke = holder_fill(v)
    body = stroke if v else '#fff'
    s.add(f'<path d="M {x + 3} {y + 8} v -3 a 5 5 0 0 1 10 0 v 3" fill="none" '
          f'stroke="{stroke}" stroke-width="2"/>')
    s.add(f'<rect x="{x}" y="{y + 7}" width="16" height="12" rx="2" fill="{body}" '
          f'stroke="{stroke}" stroke-width="1.3"/>')


def snapshot(s, x, y, d):
    s.text(x, y + 13, d['cap'], size=11.5, bold=True, fill='#333')
    # proc P1
    s.rect(x, y + 26, 92, 76, fill=P1F, stroke=P1C, sw=1.3)
    s.text(x + 46, y + 44, 'proc P1', size=11, bold=True, anchor='middle', fill=P1C)
    s.text(x + 46, y + 64, d['p1'], size=11, bold=True, anchor='middle',
           fill=STATE_COL[d['p1']])
    s.text(x + 46, y + 84, 'CPU0', size=10, anchor='middle', fill='#666')
    # struct mutex m
    mx = x + 124
    s.rect(mx, y + 22, 172, 124, fill='#fbf7ff', stroke='#7d5a99', sw=1.3, rx=8)
    s.text(mx + 8, y + 38, 'struct mutex m', size=10.5, bold=True, fill='#5b3f73', mono=True)
    fill, stroke = holder_fill(d['wl'])
    s.rect(mx + 6, y + 44, 160, 30, fill=fill, stroke=stroke, sw=1.2, rx=4)
    padlock(s, mx + 12, y + 48, d['wl'])
    s.text(mx + 34, y + 58, 'wait_lock', size=10.5, bold=True, mono=True)
    s.text(mx + 34, y + 70, '自旋锁', size=9.5, fill='#666')
    s.text(mx + 160, y + 64, (d['wl'] + ' 持有') if d['wl'] else '空闲', size=11,
           bold=True, anchor='end', fill=stroke if d['wl'] else '#888')
    fill, stroke = holder_fill(d['ow'])
    s.rect(mx + 6, y + 80, 160, 28, fill=fill, stroke=stroke, sw=1.2, rx=4)
    s.text(mx + 12, y + 93, 'owner = ' + (d['ow'] or '0'), size=10.5, bold=True, mono=True)
    s.text(mx + 12, y + 104, 'mutex 本身', size=9.5, fill='#666')
    s.text(mx + 160, y + 99, ('归 ' + d['ow']) if d['ow'] else '没人拿', size=11,
           bold=True, anchor='end', fill=stroke if d['ow'] else '#888')
    s.rect(mx + 6, y + 114, 160, 26, fill='#fff', stroke='#bbb', rx=4)
    q = d.get('q')
    s.text(mx + 12, y + 131, 'head = tail = ' + ('&waiter' if q else '0'), size=10.5,
           mono=True, fill='#8a6d00' if q else '#555', bold=bool(q))
    # P2's kernel stack with the waiter
    sx = x + 316
    s.rect(sx, y + 22, 86, 124, fill='#fff', stroke='#999', rx=6, dash='4,3')
    s.text(sx + 43, y + 38, 'P2 内核栈', size=10.5, bold=True, anchor='middle', fill='#555')
    if d['waiter'] is not None:
        s.rect(sx + 7, y + 48, 72, 56, fill='#fff3cd', stroke='#b7950b', rx=4)
        s.text(sx + 43, y + 64, 'waiter', size=10.5, bold=True, anchor='middle', mono=True)
        g = d['waiter']
        s.text(sx + 43, y + 81, f'granted={g}', size=10, anchor='middle', mono=True,
               fill=TREE if g else '#555', bold=bool(g))
        s.text(sx + 43, y + 96, 'task=P2', size=10, anchor='middle', mono=True, fill='#555')
    else:
        txt = ['mutex_lock', '已返回'] if d.get('gone') else ['还没进', 'mutex_lock']
        for i, t in enumerate(txt):
            s.text(sx + 43, y + 72 + i * 15, t, size=10, anchor='middle', fill='#999')
    # proc P2
    px = x + 420
    s.rect(px, y + 22, 84, 124, fill=P2F, stroke=P2C, sw=1.3)
    s.text(px + 42, y + 38, 'proc P2', size=11, bold=True, anchor='middle', fill=P2C)
    s.text(px + 42, y + 56, d['p2'], size=10.5, bold=True, anchor='middle',
           fill=STATE_COL[d['p2']])
    s.text(px + 42, y + 74, 'chan=' + ('&waiter' if d['chan'] else '0'), size=9.5,
           anchor='middle', mono=True, fill='#333' if d['chan'] else '#888')
    fill, stroke = holder_fill(d['pl'])
    s.rect(px + 4, y + 84, 76, 56, fill=fill, stroke=stroke, sw=1.2, rx=4)
    padlock(s, px + 8, y + 88, d['pl'])
    s.text(px + 28, y + 101, 'p->lock', size=10, bold=True, mono=True)
    s.text(px + 42, y + 130, (d['pl'] + ' 持有') if d['pl'] else '空闲', size=11,
           bold=True, anchor='middle', fill=stroke if d['pl'] else '#888')
    # pointers
    oy = y + 94
    if d['ow'] == 'P1':
        s.line(mx + 6, oy, x + 94, oy, color='#555', sw=1.3)
    elif d['ow'] == 'P2':
        s.path(f'M {mx + 166} {oy} H {mx + 182} V {y + 156} H {px + 42} V {y + 148}',
               color='#555', sw=1.3)
    if q:
        s.path(f'M {mx + 166} {y + 127} C {mx + 184} {y + 127}, {sx - 6} {y + 90}, '
               f'{sx + 5} {y + 90}', color='#555', sw=1.3)
    if d['waiter'] is not None:
        s.line(sx + 79, y + 60, px - 2, y + 60, color='#555', sw=1.1)
    if d['chan']:
        s.line(px, y + 72, sx + 81, y + 72, color=READY, sw=1.3)
    if d.get('spin'):
        s.path(f'M {x + 92} {y + 40} C {x + 108} {y + 40}, {mx - 10} {y + 58}, {mx + 10} {y + 58}',
               color=RED, sw=1.6, dash='4,3')
        s.text(x, y + 118, 'wfe 自旋，等 wait_lock', size=10, bold=True, fill=RED)
    if d.get('wake'):
        s.path(f'M {x + 92} {y + 92} H {x + 106} V {y + 162} H {px + 64} V {y + 148}',
               color=HASH, sw=1.5, dash='5,3')
        s.text(x, y + 118, 'wakeup(&waiter)', size=10, bold=True, fill=HASH, mono=True)
        s.text(x, y + 132, '→ P2 改为就绪', size=10, bold=True, fill=HASH)


def figure():
    s = Svg(W, 100)
    s.text(20, 30, '两个进程竞争同一个 mutex：mutex_lock / mutex_unlock 每一步，'
           '以及 wait_lock、mutex（owner）、P2->lock 在两个进程之间怎么交替',
           size=17, bold=True)
    s.text(20, 50, 'kernel/core/mutex.c、kernel/core/spinlock.c（acquire/release）、'
           'kernel/core/proc.c（sleep/wakeup/scheduler）', size=11.5, fill='#555')

    hy = 66
    s.rect(X1 - 6, hy, 390, 34, fill=P1F, stroke=P1C, sw=1.4)
    s.text(X1 + 4, hy + 22, 'P1（在 CPU0 上运行）', size=13, bold=True, fill=P1C)
    s.rect(XS - 4, hy, 512, 34, fill='#f6f2fa', stroke='#7d5a99', sw=1.2)
    s.text(XS + 6, hy + 22, '这一步之后的数据结构：锁的颜色 = 谁持有，箭头 = 指针',
           size=12.5, bold=True, fill='#5b3f73')
    s.rect(X2 - 6, hy, 376, 34, fill=P2F, stroke=P2C, sw=1.4)
    s.text(X2 + 4, hy + 22, 'P2（在 CPU1 上运行）', size=13, bold=True, fill=P2C)
    s.text(XN, hy + 22, '说明', size=13, bold=True, fill='#333')

    st = {'s1': 'run', 's2': 'run'}
    rows = []
    y = hy + 46
    for si, (title, notes, events) in enumerate(STEPS):
        top = y
        need = max(HEAD + len(events) * ROW + 8, HEAD + len(notes) * 17 + 10, SH + 10)
        band = '#f3f5f8' if si % 2 == 0 else '#ffffff'
        s.add(f'<rect x="14" y="{top}" width="{W - 28}" height="{need}" fill="{band}"/>')
        s.text(X1T, top + 18, title, size=12.5, bold=True, fill='#222')
        rows.append((top, top + HEAD, dict(st)))
        for i, t in enumerate(notes):
            s.text(XN, top + 18 + i * 17, t, size=11, fill='#333')
        snapshot(s, XS, top + 4, SNAPS[si])
        yy = top + HEAD
        for side, text, ch, mark in events:
            st.update({k: v for k, v in ch.items() if k in ('s1', 's2')})
            rows.append((yy, yy + ROW, dict(st)))
            if side == 1:
                if mark == 'R':
                    s.add(f'<rect x="{X1T - 4}" y="{yy + 1}" width="370" height="{ROW - 2}" fill="#fdecea"/>')
                s.text(X1T, yy + 14, text, size=11, mono=True, fill='#1d3557')
            else:
                s.text(X2T, yy + 14, text, size=11, mono=True,
                       fill='#4a235a' if side == 2 else '#555')
            yy += ROW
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

    for key, x in (('s1', X1), ('s2', X2)):
        for y0, y1, v in runs(key):
            col, label = PSTATE[v]
            s.add(f'<rect x="{x - 6}" y="{y0}" width="12" height="{y1 - y0}" fill="{col}"/>')
            if y1 - y0 >= 40 and v in ('spin', 'sleep', 'runnable'):
                cx, cy = x, (y0 + y1) / 2
                tc = '#fff' if v == 'spin' else '#333'
                s.add(f'<text x="{cx}" y="{cy}" font-size="10" fill="{tc}" font-weight="bold" '
                      f'text-anchor="middle" dominant-baseline="middle" '
                      f'transform="rotate(-90 {cx} {cy})">{label}</text>')

    # the three locks changing hands, then legend and key points
    y += 14
    s.rect(14, y, W - 28, 112, fill='#fff', stroke='#999', rx=6)
    s.text(28, y + 24, '三样东西在两个进程之间怎么交替（按步骤 ①–⑦）', size=13, bold=True)
    seq = [
        ('wait_lock（自旋锁）', ['P1', '', 'P2', 'P2', 'P1', 'P1', 'P2', '']),
        ('mutex 本身（owner）', ['P1', 'P1', 'P1', 'P1', 'P1', 'P2', 'P2', '']),
        ('P2->lock（自旋锁）', ['', '', '', '', 'P2', 'P1', '', '']),
    ]
    heads = ['①中', '①后', '②', '③', '④', '⑤', '⑥', '⑦后']
    cx0, cw = 230, 92
    for j, h in enumerate(heads):
        s.text(cx0 + j * cw + cw / 2, y + 46, h, size=10.5, anchor='middle', fill='#555')
    for i, (name, vals) in enumerate(seq):
        ry = y + 52 + i * 19
        s.text(28, ry + 13, name, size=11, bold=True)
        for j, v in enumerate(vals):
            fill, stroke = holder_fill(v)
            s.rect(cx0 + j * cw + 2, ry, cw - 4, 16, fill=fill, stroke=stroke if v else '#ccc', rx=3)
            s.text(cx0 + j * cw + cw / 2, ry + 12, v or '空闲', size=10, bold=bool(v),
                   anchor='middle', fill=stroke if v else '#999')
    s.text(cx0 + 8 * cw + 16, y + 64, 'wait_lock 每次只拿几条指令，在 P1、P2 之间来回换手；',
           size=11, fill='#333')
    s.text(cx0 + 8 * cw + 16, y + 82, 'mutex 一直归 P1，直到 ⑤ 由 P1 亲手交给 P2；',
           size=11, fill='#333')
    s.text(cx0 + 8 * cw + 16, y + 100, 'P2->lock 把 ④ 的“放 wait_lock”和 ⑤ 的 wakeup 隔开。',
           size=11, fill='#333')

    y += 126
    s.rect(14, y, W - 28, 150, fill='#fff', stroke='#999', rx=6)
    s.text(28, y + 22, '图例', size=12.5, bold=True)
    lx = 70
    for k in ('run', 'crit', 'spin', 'sleep', 'runnable'):
        col, label = PSTATE[k]
        s.add(f'<rect x="{lx}" y="{y + 11}" width="12" height="14" fill="{col}"/>')
        s.text(lx + 17, y + 22, label, size=11)
        lx += 30 + len(label) * 13
    for v, label in (('P1', 'P1 持有'), ('P2', 'P2 持有'), ('', '空闲')):
        padlock(s, lx, y + 6, v)
        s.text(lx + 22, y + 22, label, size=11)
        lx += 40 + len(label) * 11
    s.add(f'<rect x="{lx}" y="{y + 11}" width="22" height="14" fill="#fff3cd" stroke="#b7950b"/>')
    s.text(lx + 28, y + 22, 'waiter：P2 栈上的局部变量', size=11)
    lx += 210
    s.line(lx, y + 18, lx + 30, y + 18, color='#555', sw=1.3)
    s.text(lx + 36, y + 22, '指针', size=11)
    pts = [
        ('两层等待', '在 m->wait_lock 上自旋（③：关中断、wfe、只等几条指令）；'
                   '在 mutex 上睡眠（④–⑥：不持 wait_lock，让出 CPU）。'),
        ('不丢唤醒', 'sleep 先拿 P2->lock 再放 wait_lock；wakeup 要拿同一把 P2->lock。'
                   'P1 拿到 wait_lock 时 P2 一定已经在 sleep 里，wakeup 一定看到 SLEEPING。'),
        ('直接交接', 'mutex_unlock 替队头设 owner、置 granted，再叫醒它；'
                   'mutex_lock 醒来不再改 owner。公平（FIFO），代价是 ⑤→⑥ 的空窗。'),
        ('waiter 在栈上', 'unlock 先把它从队列摘下再置 granted = 1，'
                        'mutex_lock 返回后队列里不会留着已失效的栈地址。'),
    ]
    for i, (h, t) in enumerate(pts):
        yy = y + 50 + i * 24
        s.text(28, yy, h, size=11.5, bold=True, fill=TREE if i != 0 else RED)
        s.text(130, yy, t, size=11.5, fill='#333')
    s.h = y + 164
    # Scale to the window instead of a fixed 1650 px that needs scrolling.
    # xml:space keeps the indentation for rsvg-convert (the book's PDF);
    # browsers ignore it and rely on the no-break spaces instead.
    return s.render().replace(f'width="{s.w}" height="{s.h}">',
                              f'width="100%" style="max-width:{s.w}px">', 1).replace(
        '<svg xmlns=', '<svg xml:space="preserve" xmlns=', 1)


def main():
    path = os.path.join(IMG, 'mutex-two-procs.svg')
    with open(path, 'w', encoding='utf-8') as f:
        f.write(figure())
    print('wrote', os.path.relpath(path, os.path.dirname(IMG)))


if __name__ == '__main__':
    main()
