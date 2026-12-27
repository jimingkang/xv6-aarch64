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
    ('④ P2 调 sleep()：到 sched() 才真正睡', [
        '调用 sleep() 不等于马上睡：sleep() 里这几句',
        '都还在 CPU1 上运行，到 sched() 切走才让出 CPU。',
        '第二层等待：在 mutex 上睡眠，不占 CPU。',
        '不丢唤醒：P2 放 wait_lock 之前已拿到 P2->lock；',
        'P1 的 wakeup 必须拿 P2->lock，这把锁要等',
        'P2 已经 SLEEPING、切走之后，',
        '才由 scheduler 放开。',
    ], [
        (2, '  while(!granted) 调 sleep(&waiter, &m->wait_lock)', {}, ''),
        (2, '  进入 sleep()：仍在 CPU1 上运行，还没睡', {}, ''),
        (2, '    acquire(&P2->lock)', {'pl': 'P2'}, ''),
        (2, '    release(&m->wait_lock)：stlr 0 → CPU0 收到事件', {'wl': ''}, 'EV'),
        (1, '    wfe 醒 → ldaxrb 读到 0 → stxrb 1：拿到', {'wl': 'P1', 's1': 'run'}, 'EVT'),
        (2, '    chan = &waiter；state = SLEEPING（只改字段）', {}, ''),
        (2, '    sched() → swtch：这时才让出 CPU1，真正睡着', {'s2': 'sleep'}, ''),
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

# The source, statement for statement (comments dropped).  Tags say which
# process runs the line in which step: (step, 1 | 2).
A, B = 1, 2
SOURCE = [
    ('kernel/core/mutex.c', 'mutex_lock', [
        (28, 'void', []),
        (29, 'mutex_lock(struct mutex *m)', [(1, A), (2, B)]),
        (30, '{', []),
        (31, '  struct proc *p = myproc();', []),
        (32, '  struct cpu *boot = p ? 0 : &cpus[cpuid()];', []),
        (33, '  struct mutex_waiter waiter;', [(2, B)]),
        (35, '  acquire(&m->wait_lock);', [(1, A), (2, B)]),
        (36, '  if((p && m->owner == p) || (boot && m->boot_owner == boot))', []),
        (37, '    panic("mutex_lock: recursive");', []),
        (38, '  if(m->owner == 0 && m->boot_owner == 0 && m->head == 0){', [(1, A), (2, B)]),
        (39, '    m->owner = p;', [(1, A)]),
        (40, '    m->boot_owner = boot;', [(1, A)]),
        (41, '    release(&m->wait_lock);', [(1, A)]),
        (42, '    return;', [(1, A)]),
        (43, '  }', []),
        (46, '  if(p == 0){', []),
        (47, '    release(&m->wait_lock);', []),
        (48, '    panic("mutex_lock: contention without process");', []),
        (49, '  }', []),
        (51, '  waiter.next = 0;', [(2, B)]),
        (52, '  waiter.task = p;', [(2, B)]),
        (53, '  waiter.granted = 0;', [(2, B)]),
        (54, '  if(m->tail)', [(2, B)]),
        (55, '    m->tail->next = &waiter;', []),
        (56, '  else', []),
        (57, '    m->head = &waiter;', [(2, B)]),
        (58, '  m->tail = &waiter;', [(2, B)]),
        (59, '  while(!waiter.granted)', [(4, B), (6, B)]),
        (60, '    sleep(&waiter, &m->wait_lock);', [(4, B), (6, B)]),
        (62, '  release(&m->wait_lock);', [(6, B)]),
        (63, '}', []),
    ]),
    ('kernel/core/mutex.c', 'mutex_unlock', [
        (82, 'void', []),
        (83, 'mutex_unlock(struct mutex *m)', [(3, A), (7, B)]),
        (84, '{', []),
        (85, '  struct proc *p = myproc();', []),
        (86, '  struct cpu *boot = p ? 0 : &cpus[cpuid()];', []),
        (87, '  struct mutex_waiter *w;', []),
        (89, '  acquire(&m->wait_lock);', [(3, A), (4, A), (7, B)]),
        (90, '  if((p && m->owner != p) || (boot && m->boot_owner != boot))', [(5, A), (7, B)]),
        (91, '    panic("mutex_unlock: not owner");', []),
        (92, '  m->boot_owner = 0;', []),
        (93, '  w = m->head;', [(5, A), (7, B)]),
        (94, '  if(w){', [(5, A), (7, B)]),
        (95, '    m->head = w->next;', [(5, A)]),
        (96, '    if(m->head == 0)', [(5, A)]),
        (97, '      m->tail = 0;', [(5, A)]),
        (98, '    m->owner = w->task;', [(5, A)]),
        (99, '    w->granted = 1;', [(5, A)]),
        (100, '    wakeup(w);', [(5, A)]),
        (101, '  } else {', []),
        (102, '    m->owner = 0;', [(7, B)]),
        (103, '  }', []),
        (104, '  release(&m->wait_lock);', [(5, A), (7, B)]),
        (105, '}', []),
    ]),
    ('kernel/core/proc.c', 'sleep', [
        (1945, 'void', []),
        (1946, 'sleep(void *chan, struct spinlock *lk)', [(4, B)]),
        (1947, '{', []),
        (1948, '  struct proc *p = myproc();', []),
        (1957, '  acquire(&p->lock);', [(4, B)]),
        (1958, '  release(lk);', [(4, B)]),
        (1961, '  p->chan = chan;', [(4, B)]),
        (1962, '  p->state = SLEEPING;', [(4, B)]),
        (1964, '  sched();', [(4, B), (6, B)]),
        (1967, '  p->chan = 0;', [(6, B)]),
        (1970, '  release(&p->lock);', [(6, B)]),
        (1971, '  acquire(lk);', [(6, B)]),
        (1972, '}', []),
    ]),
    ('kernel/core/proc.c', 'wakeup', [
        (1976, 'void', []),
        (1977, 'wakeup(void *chan)', [(5, A)]),
        (1978, '{', []),
        (1979, '  struct proc *p;', []),
        (1981, '  for(p = proc_head; p; p = p->next) {', [(5, A)]),
        (1982, '    if(p != myproc()){', []),
        (1983, '      acquire(&p->lock);', [(5, A)]),
        (1984, '      if(p->state == SLEEPING && p->chan == chan) {', [(5, A)]),
        (1985, '        make_runnable(p, 0);', [(5, A)]),
        (1986, '      }', []),
        (1987, '      release(&p->lock);', [(5, A)]),
        (1988, '    }', []),
        (1989, '  }', []),
        (1990, '}', []),
    ]),
]
CIRC = '①②③④⑤⑥⑦'
NOTES = {
    ('mutex_lock', 35): '只为改下面的字段',
    ('mutex_lock', 39): '← 这句才是拿到 mutex',
    ('mutex_lock', 41): '放的是 wait_lock',
    ('mutex_lock', 60): '← 调 sleep()，到 sched() 才睡',
    ('mutex_lock', 62): '醒来时 owner 已是自己',
    ('mutex_unlock', 89): '③ P1 在这里 wfe 自旋',
    ('mutex_unlock', 98): '← 直接交给队头',
    ('mutex_unlock', 100): '持着 wait_lock 叫醒',
    ('sleep', 1957): '← 先拿 p->lock',
    ('sleep', 1958): '← 再放 wait_lock',
    ('sleep', 1962): '只改字段，还在运行',
    ('sleep', 1964): '← 这里才让出 CPU 睡着',
    ('sleep', 1971): '重新拿 wait_lock',
    ('wakeup', 1983): '← 同一把 p->lock',
}
CW = 530                  # width of the source column
LH = 15                   # source line height


def source_column(o, top, bottom):
    x0 = 14
    o.rect(x0, top, CW - 26, 34, fill='#f4f4f4', stroke='#999', sw=1.2)
    o.text(x0 + 10, top + 22, '源码（去掉注释，行号是文件里的真实行号）', size=12.5, bold=True,
           fill='#333')
    o.rect(x0, top + 46, CW - 26, bottom - top - 46, fill='#fcfcfc', stroke='#ccc', rx=6)
    y = top + 62
    o.text(x0 + 10, y, '每行左边的标签：哪个进程在第几步执行这一行', size=10.5, fill='#555')
    lx = x0 + 300
    for who, col, name in ((A, P1C, 'P1'), (B, P2C, 'P2')):
        o.add(f'<rect x="{lx}" y="{y - 11}" width="18" height="14" rx="3" fill="{col}"/>')
        o.text(lx + 9, y, '①', size=10, fill='#fff', anchor='middle', bold=True)
        o.text(lx + 22, y, name, size=10.5, fill=col, bold=True)
        lx += 50
    y += 14
    for path, name, lines in SOURCE:
        y += 10
        o.add(f'<rect x="{x0 + 6}" y="{y}" width="{CW - 38}" height="20" rx="3" fill="#5b3f73"/>')
        o.text(x0 + 14, y + 14, f'{name}()', size=11.5, bold=True, fill='#fff', mono=True)
        o.text(x0 + CW - 40, y + 14, f'{path}:{lines[1][0]}', size=10, fill='#e8dcf2',
               anchor='end', mono=True)
        y += 22
        for no, code, tags in lines:
            if tags:
                who = {w for _, w in tags}
                bg = P1F if who == {A} else P2F if who == {B} else '#eeeeee'
                o.add(f'<rect x="{x0 + 6}" y="{y + 2}" width="{CW - 38}" height="{LH - 1}" '
                      f'fill="{bg}"/>')
            for i, (step, w) in enumerate(tags):
                tx = x0 + 9 + i * 19
                col = P1C if w == A else P2C
                o.add(f'<rect x="{tx}" y="{y + 3}" width="17" height="12" rx="3" fill="{col}"/>')
                o.text(tx + 8.5, y + 13, CIRC[step - 1], size=9.5, fill='#fff',
                       anchor='middle', bold=True)
            o.text(x0 + 94, y + 13, str(no), size=9.5, fill='#999', anchor='end', mono=True)
            o.text(x0 + 100, y + 13, code, size=10, mono=True, fill='#222')
            note = NOTES.get((name, no))
            if note:
                o.text(x0 + CW - 32, y + 13, note, size=10, bold=True, fill='#b03a2e',
                       anchor='end')
            y += LH
    return y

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

    # The source on the left, the steps shifted right by CW.
    o = Svg(W + CW, s.h)
    o.text(20, 30, '两个进程竞争同一个 mutex：左边是 mutex_lock / mutex_unlock / sleep / wakeup '
           '的源码，右边一步一步看 wait_lock、mutex（owner）、P2->lock 在两个进程之间怎么交替',
           size=17, bold=True)
    o.text(20, 50, 'kernel/core/mutex.c、kernel/core/proc.c（sleep/wakeup）、'
           'kernel/core/spinlock.c（acquire/release）', size=11.5, fill='#555')
    source_column(o, 66, s.h - 14)
    o.add(f'<g transform="translate({CW},0)">')
    o.out.extend(s.out)
    o.add('</g>')
    # Scale to the window instead of a fixed width that needs scrolling.
    # xml:space keeps the indentation for rsvg-convert (the book's PDF);
    # browsers ignore it and rely on the no-break spaces instead.
    return o.render().replace(f'width="{o.w}" height="{o.h}">',
                              f'width="100%" style="max-width:{o.w}px">', 1).replace(
        '<svg xmlns=', '<svg xml:space="preserve" xmlns=', 1)


def main():
    path = os.path.join(IMG, 'mutex-two-procs.svg')
    with open(path, 'w', encoding='utf-8') as f:
        f.write(figure())
    print('wrote', os.path.relpath(path, os.path.dirname(IMG)))


if __name__ == '__main__':
    main()
