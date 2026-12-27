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
from epoll_figures import Svg, IMG, RED, HASH, TREE  # noqa: E402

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
        'P2 已经 SLEEPING、切走之后才由 scheduler 放开。',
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
        'Linux 默认允许正在运行的进程插队，就是为了填这个空窗。',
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

W = 1500
X1, X1T = 26, 44          # P1 state bar, P1 text
LANES = [('wl', 'wait_lock', 474), ('ow', 'owner', 548),
         ('q', 'head 队列', 622), ('pl', 'P2->lock', 696)]
LW = 68
XL = 372                  # labels of the cross-CPU arrows
X2, X2T = 784, 802        # P2 state bar, P2 text
XN = 1178                 # notes
ROW, HEAD = 19, 26


def lane_fill(key, v):
    if not v:
        return '#ffffff', ''
    if key == 'q':
        return '#fff3cd', v
    return (P1F if v == 'P1' else P2F), v


def figure():
    s = Svg(W, 100)
    s.text(20, 30, '两个进程竞争同一个 mutex：mutex_lock / mutex_unlock 每一步的交互',
           size=17, bold=True)
    s.text(20, 50, 'kernel/core/mutex.c、kernel/core/spinlock.c（acquire/release）、'
           'kernel/core/proc.c（sleep/wakeup/scheduler）', size=11.5, fill='#555')

    # column heads
    hy = 66
    s.rect(X1 - 6, hy, 436, 34, fill=P1F, stroke=P1C, sw=1.4)
    s.text(X1 + 4, hy + 22, 'P1（在 CPU0 上运行）', size=13, bold=True, fill=P1C)
    for key, name, x in LANES:
        s.rect(x, hy, LW, 34, fill='#f4f4f4', stroke='#999')
        s.text(x + LW / 2, hy + 21, name, size=10, bold=True, anchor='middle', fill='#333')
    s.rect(X2 - 6, hy, 384, 34, fill=P2F, stroke=P2C, sw=1.4)
    s.text(X2 + 4, hy + 22, 'P2（在 CPU1 上运行）', size=13, bold=True, fill=P2C)
    s.text(XN, hy + 22, '说明', size=13, bold=True, fill='#333')

    st = {'wl': '', 'ow': '', 'q': '', 'pl': '', 's1': 'run', 's2': 'run'}
    rows = []            # (y0, y1, state snapshot)
    marks = {}
    y = hy + 46
    for si, (title, notes, events) in enumerate(STEPS):
        top = y
        need = HEAD + len(events) * ROW + 8
        need = max(need, HEAD + len(notes) * 16 + 10)
        band = '#f3f5f8' if si % 2 == 0 else '#ffffff'
        s.add(f'<rect x="14" y="{top}" width="{W - 28}" height="{need}" fill="{band}"/>')
        s.text(X1T, top + 18, title, size=12.5, bold=True, fill='#222')
        rows.append((top, top + HEAD, dict(st)))
        for i, t in enumerate(notes):
            s.text(XN, top + 18 + i * 16, t, size=11, fill='#333')
        yy = top + HEAD
        for side, text, ch, mark in events:
            st.update(ch)
            rows.append((yy, yy + ROW, dict(st)))
            ty = yy + 14
            if side == 1:
                if mark == 'R':
                    s.add(f'<rect x="{X1T - 4}" y="{yy + 1}" width="440" height="{ROW - 2}" fill="#fdecea"/>')
                s.text(X1T, ty, text, size=11, mono=True, fill='#1d3557')
            else:
                tx = X2T
                col = '#4a235a' if side == 2 else '#555'
                s.text(tx, ty, text, size=11, mono=True, fill=col)
            if mark:
                marks[mark] = (side, yy + ROW / 2)
            yy += ROW
        rows.append((yy, top + need, dict(st)))
        y = top + need

    # cross-CPU interactions (drawn first: the lane bars cover them)
    _, ye = marks['EV']
    _, yt = marks['EVT']
    s.path(f'M {X2T - 4} {ye} C {X2 - 120} {ye}, {XL + 120} {yt}, {XL - 6} {yt}',
           color=RED, sw=1.6, dash='5,3')
    s.text(XL, yt - 6, '事件唤醒 wfe', size=10.5, fill=RED, bold=True)
    _, yw = marks['WK']
    s.line(XL - 6, yw, X2 - 8, yw, color=HASH, sw=1.6, dash='5,3')
    s.text(XL, yw - 6, '唤醒 P2', size=10.5, fill=HASH, bold=True)
    s.text(XL, yw + 15, '睡眠 → 就绪', size=10.5, fill=HASH, bold=True)

    # lane bars, merged into runs
    def runs(key):
        out = []
        for y0, y1, snap in rows:
            v = snap[key]
            if out and out[-1][2] == v and abs(out[-1][1] - y0) < 0.5:
                out[-1][1] = y1
            else:
                out.append([y0, y1, v])
        return out

    for key, _, x in LANES:
        for y0, y1, v in runs(key):
            fill, label = lane_fill(key, v)
            s.add(f'<rect x="{x}" y="{y0}" width="{LW}" height="{y1 - y0}" fill="{fill}" '
                  f'stroke="#bbb" stroke-width="0.6"/>')
            if label and y1 - y0 >= 14:
                col = P1C if v == 'P1' else (P2C if v == 'P2' else '#8a6d00')
                s.text(x + LW / 2, y0 + 13, label, size=10.5, bold=True,
                       anchor='middle', fill=col, mono=True)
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

    # legend and key points
    y += 14
    s.rect(14, y, W - 28, 150, fill='#fff', stroke='#999', rx=6)
    s.text(28, y + 22, '图例', size=12.5, bold=True)
    lx = 70
    for k in ('run', 'crit', 'spin', 'sleep', 'runnable'):
        col, label = PSTATE[k]
        s.add(f'<rect x="{lx}" y="{y + 11}" width="12" height="14" fill="{col}"/>')
        s.text(lx + 17, y + 22, label, size=11)
        lx += 30 + len(label) * 13
    for fill, label in ((P1F, '格子里是 P1：被 P1 持有'), (P2F, '格子里是 P2：被 P2 持有'),
                        ('#fff3cd', '[P2]：队列里有 P2 的 waiter')):
        s.add(f'<rect x="{lx}" y="{y + 11}" width="22" height="14" fill="{fill}" stroke="#bbb"/>')
        s.text(lx + 28, y + 22, label, size=11)
        lx += 46 + len(label) * 11.5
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
    return s.render().replace('<svg xmlns=', '<svg xml:space="preserve" xmlns=', 1)


def main():
    path = os.path.join(IMG, 'mutex-two-procs.svg')
    with open(path, 'w', encoding='utf-8') as f:
        f.write(figure())
    print('wrote', os.path.relpath(path, os.path.dirname(IMG)))


if __name__ == '__main__':
    main()
