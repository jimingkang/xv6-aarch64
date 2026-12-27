#!/usr/bin/env python3
"""Draw doc/readme/images/rwsem-two-procs.svg: two processes share one
inode's i_rwsem -- read together, a writer waits for the reader, the lock is
handed to it, a reader queues behind the writer, and up_write lets the
reader run through.  Same layout as mutex-two-procs.svg: the source on the
left, one row per step with a snapshot of the data structures in the middle.

Run: python3 tools/rwsem_figure.py
"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from epoll_figures import Svg, IMG, RED, HASH, TREE, READY  # noqa: E402

P1C, P2C = '#2c6fb7', '#8e44ad'
P1F, P2F = '#d6e6f7', '#ecdff4'
PSTATE = {
    'run': ('#b9dbb8', '运行'),
    'rd': ('#1e8449', '读临界区'),
    'wr': (RED, '写临界区'),
    'sleep': ('#c8c8c8', '睡眠'),
    'runnable': ('#e5b73b', '就绪'),
}
STATE_COL = {'运行': '#555', '在读': TREE, '在写': RED, '睡眠': '#777', '就绪': '#b7950b'}

# (title, notes, events); event = (side, text, state changes)
STEPS = [
    ('① P1 读文件：没人写、没人排队，直接进', [
        'down_read 的快路径：',
        'writer == 0 且 head == 0 → readers++。',
        '读的时候可能等磁盘而睡眠，',
        '所以这是“会睡的锁”，不能用自旋锁。',
    ], [
        (1, 'read(fd) → generic_file_fread → ireadlock(ip)', {}),
        (1, '  down_read(&ip->i_rwsem)', {}),
        (1, '  acquire(&sem->wait_lock)', {}),
        (1, '  writer == 0 && head == 0 → readers++（= 1）', {}),
        (1, '  release(&sem->wait_lock)', {}),
        (1, '  返回：读 inode、拷贝数据', {'s1': 'rd'}),
    ]),
    ('② P2 也来读：读者之间共享，readers = 2', [
        '和 mutex 的最大区别：',
        '两个读者同时在临界区里。',
        'readers 只是一个计数，',
        '不记是谁在读。',
    ], [
        (2, 'read(fd) → ireadlock(ip)', {}),
        (2, '  down_read(&ip->i_rwsem)', {}),
        (2, '  acquire(&sem->wait_lock)', {}),
        (2, '  writer == 0 && head == 0 → readers++（= 2）', {}),
        (2, '  release(&sem->wait_lock)', {}),
        (2, '  返回：和 P1 同时读', {'s2': 'rd'}),
    ]),
    ('③ P2 读完：readers = 1，不叫醒任何人', [
        '还有读者在，就不调 rwsem_grant。',
    ], [
        (2, 'ireadunlock(ip) → up_read(&ip->i_rwsem)', {}),
        (2, '  acquire(&sem->wait_lock)', {}),
        (2, '  readers--（= 1）；readers != 0 → 不 grant', {}),
        (2, '  release(&sem->wait_lock)', {'s2': 'run'}),
    ]),
    ('④ P2 要写：P1 还在读，排队睡下', [
        '写者要等所有读者走光。',
        'waiter 在 P2 自己的内核栈上，writer = 1。',
        '这时若 P3 来读：head ≠ 0，',
        '也得排在 P2 后面 —— 不让写者饿死。',
    ], [
        (2, 'write(fd) → file_write_at → ilock(ip)', {}),
        (2, '  down_write(&ip->i_rwsem)', {}),
        (2, '  acquire(&sem->wait_lock)', {}),
        (2, '  readers = 1 ≠ 0 → 要等', {}),
        (2, '  栈上 waiter = {task=P2, writer=1, granted=0}', {}),
        (2, '  rwsem_enqueue：head = tail = &waiter', {}),
        (2, '  while(!granted) sleep(&waiter, &wait_lock)', {}),
        (2, '    先拿 P2->lock、放 wait_lock，sched() 才睡', {'s2': 'sleep'}),
    ]),
    ('⑤ P1 读完：readers = 0 → rwsem_grant 交给写者 P2', [
        '直接交接：P1 替 P2 填好 writer，',
        '再置 granted、叫醒；',
        'P2 醒来不用再抢。',
        '和 mutex_unlock 的 owner = w->task 一样。',
    ], [
        (1, 'ireadunlock(ip) → up_read(&ip->i_rwsem)', {'s1': 'run'}),
        (1, '  acquire(&sem->wait_lock)', {}),
        (1, '  readers--（= 0）→ rwsem_grant(sem)', {}),
        (1, '    head 是写者，readers == 0', {}),
        (1, '    head = tail = 0；writer = P2', {}),
        (1, '    granted = 1；wakeup(&waiter) → P2 就绪', {'s2': 'runnable'}),
        (1, '  release(&sem->wait_lock)', {}),
    ]),
    ('⑥ P2 醒来去写；P1 又来读：有写者，排队睡下', [
        '写的时候谁都不能读：',
        'down_read 看到 writer ≠ 0，',
        '读者也要进队列睡眠。',
        'waiter 这次在 P1 的栈上，writer = 0。',
    ], [
        (2, '    sleep 返回，重新拿 wait_lock', {'s2': 'run'}),
        (2, '  while 看到 granted = 1 → 退出', {}),
        (2, '  release(&sem->wait_lock)；写 inode、数据块', {'s2': 'wr'}),
        (1, 'read(fd) → ireadlock → down_read', {}),
        (1, '  acquire(&sem->wait_lock)', {}),
        (1, '  writer = P2 ≠ 0 → 要等', {}),
        (1, '  栈上 waiter = {task=P1, writer=0, granted=0}', {}),
        (1, '  rwsem_enqueue；sleep(&waiter, &wait_lock)', {'s1': 'sleep'}),
    ]),
    ('⑦ P2 写完：up_write → 队头的读者成串放行', [
        '读者成串放行：队头连续的读者',
        '一次全部 granted，readers 加相应次数，',
        '遇到写者就停。',
        '这里队里只有 P1 一个读者。',
    ], [
        (2, 'iunlock(ip) → up_write(&ip->i_rwsem)', {'s2': 'run'}),
        (2, '  acquire(&sem->wait_lock)', {}),
        (2, '  writer = 0 → rwsem_grant(sem)', {}),
        (2, '    head 是读者：while 循环摘下', {}),
        (2, '    readers++（= 1）；granted = 1；wakeup', {'s1': 'runnable'}),
        (2, '  release(&sem->wait_lock)', {}),
        (1, '    sleep 返回，granted = 1 → 读', {'s1': 'rd'}),
    ]),
    ('⑧ P1 读完：readers = 0，队列空', [
        'rwsem_grant 看到 head == 0，直接返回。',
        '回到 ① 之前的样子。',
    ], [
        (1, 'up_read：readers--（= 0）→ rwsem_grant', {'s1': 'run'}),
        (1, '  head == 0 → 什么都不做', {}),
    ]),
]

# Snapshot after each step.
SNAPS = [
    dict(cap='此刻：一个读者', wl='', rd=['P1'], wr='', q=[], w1=None, w2=None,
         p1='在读', p2='运行', c1=0, c2=0),
    dict(cap='此刻：两个读者同时在读', wl='', rd=['P1', 'P2'], wr='', q=[], w1=None, w2=None,
         p1='在读', p2='在读', c1=0, c2=0),
    dict(cap='此刻：P2 走了，P1 还在读', wl='', rd=['P1'], wr='', q=[], w1=None, w2=None,
         p1='在读', p2='运行', c1=0, c2=0),
    dict(cap='此刻：写者 P2 排在队里睡', wl='', rd=['P1'], wr='', q=['P2 写'], w1=None,
         w2=(1, 0), p1='在读', p2='睡眠', c1=0, c2=1),
    dict(cap='此刻：锁已交给 P2，P2 还没运行', wl='P1', rd=[], wr='P2', q=[], w1=None,
         w2=(1, 1), p1='运行', p2='就绪', c1=0, c2=1, wake=2),
    dict(cap='此刻：P2 在写，读者 P1 排在队里睡', wl='', rd=[], wr='P2', q=['P1 读'],
         w1=(0, 0), w2=None, p1='睡眠', p2='在写', c1=1, c2=0),
    dict(cap='此刻：P1 被放行，readers = 1', wl='', rd=['P1'], wr='', q=[], w1=None,
         w2=None, p1='在读', p2='运行', c1=0, c2=0),
    dict(cap='此刻：全空', wl='', rd=[], wr='', q=[], w1=None, w2=None,
         p1='运行', p2='运行', c1=0, c2=0),
]

A, B = 'A', 'B'
SOURCE = [
    ('kernel/core/rwsem.c', 'down_read', [
        (69, 'void', []),
        (70, 'down_read(struct rw_semaphore *sem)', [(1, A), (2, B), (6, A)]),
        (71, '{', []),
        (72, '  struct proc *p = myproc();', []),
        (73, '  struct rwsem_waiter waiter;', [(6, A)]),
        (75, '  acquire(&sem->wait_lock);', [(1, A), (2, B), (6, A)]),
        (76, '  if(sem->writer == 0 && sem->boot_writer == 0 && sem->head == 0){',
         [(1, A), (2, B), (6, A)]),
        (77, '    sem->readers++;', [(1, A), (2, B)]),
        (78, '    release(&sem->wait_lock);', [(1, A), (2, B)]),
        (79, '    return;', [(1, A), (2, B)]),
        (80, '  }', []),
        (85, '  waiter.task = p;', [(6, A)]),
        (86, '  waiter.writer = 0;', [(6, A)]),
        (87, '  waiter.granted = 0;', [(6, A)]),
        (88, '  rwsem_enqueue(sem, &waiter);', [(6, A)]),
        (89, '  while(!waiter.granted)', [(6, A), (7, A)]),
        (90, '    sleep(&waiter, &sem->wait_lock);', [(6, A), (7, A)]),
        (91, '  release(&sem->wait_lock);', [(7, A)]),
        (92, '}', []),
    ]),
    ('kernel/core/rwsem.c', 'up_read', [
        (107, 'void', []),
        (108, 'up_read(struct rw_semaphore *sem)', [(3, B), (5, A), (8, A)]),
        (109, '{', []),
        (110, '  acquire(&sem->wait_lock);', [(3, B), (5, A), (8, A)]),
        (111, '  if(sem->readers <= 0)', []),
        (112, '    panic("up_read");', []),
        (113, '  sem->readers--;', [(3, B), (5, A), (8, A)]),
        (114, '  if(sem->readers == 0)', [(3, B), (5, A), (8, A)]),
        (115, '    rwsem_grant(sem);', [(5, A), (8, A)]),
        (116, '  release(&sem->wait_lock);', [(3, B), (5, A), (8, A)]),
        (117, '}', []),
    ]),
    ('kernel/core/rwsem.c', 'down_write', [
        (119, 'void', []),
        (120, 'down_write(struct rw_semaphore *sem)', [(4, B)]),
        (121, '{', []),
        (122, '  struct rwsem_waiter waiter;', [(4, B)]),
        (126, '  acquire(&sem->wait_lock);', [(4, B)]),
        (129, '  if(sem->writer == 0 && sem->boot_writer == 0 && sem->readers == 0 &&',
         [(4, B)]),
        (130, '     sem->head == 0){', []),
        (131, '    sem->writer = p;', []),
        (133, '    release(&sem->wait_lock);', []),
        (134, '    return;', []),
        (135, '  }', []),
        (140, '  waiter.task = p;', [(4, B)]),
        (141, '  waiter.writer = 1;', [(4, B)]),
        (142, '  waiter.granted = 0;', [(4, B)]),
        (143, '  rwsem_enqueue(sem, &waiter);', [(4, B)]),
        (144, '  while(!waiter.granted)', [(4, B), (6, B)]),
        (145, '    sleep(&waiter, &sem->wait_lock);', [(4, B), (6, B)]),
        (146, '  release(&sem->wait_lock);', [(6, B)]),
        (147, '}', []),
    ]),
    ('kernel/core/rwsem.c', 'up_write', [
        (166, 'void', []),
        (167, 'up_write(struct rw_semaphore *sem)', [(7, B)]),
        (168, '{', []),
        (172, '  acquire(&sem->wait_lock);', [(7, B)]),
        (173, '  if((p && sem->writer != p) || (boot && sem->boot_writer != boot))', [(7, B)]),
        (174, '    panic("up_write: not owner");', []),
        (175, '  sem->writer = 0;', [(7, B)]),
        (176, '  sem->boot_writer = 0;', [(7, B)]),
        (177, '  rwsem_grant(sem);', [(7, B)]),
        (178, '  release(&sem->wait_lock);', [(7, B)]),
        (179, '}', []),
    ]),
    ('kernel/core/rwsem.c', 'rwsem_grant', [
        (29, 'static void', []),
        (30, 'rwsem_grant(struct rw_semaphore *sem)', [(5, A), (7, B), (8, A)]),
        (31, '{', []),
        (32, '  struct rwsem_waiter *w;', []),
        (34, '  if(sem->writer || sem->boot_writer || sem->head == 0)',
         [(5, A), (7, B), (8, A)]),
        (35, '    return;', [(8, A)]),
        (36, '  if(sem->head->writer){', [(5, A), (7, B)]),
        (37, '    if(sem->readers != 0)', [(5, A)]),
        (38, '      return;', []),
        (39, '    w = sem->head;', [(5, A)]),
        (40, '    sem->head = w->next;', [(5, A)]),
        (41, '    if(sem->head == 0)', [(5, A)]),
        (42, '      sem->tail = 0;', [(5, A)]),
        (43, '    sem->writer = w->task;', [(5, A)]),
        (44, '    w->granted = 1;', [(5, A)]),
        (45, '    wakeup(w);', [(5, A)]),
        (46, '    return;', [(5, A)]),
        (47, '  }', []),
        (48, '  while((w = sem->head) != 0 && !w->writer){', [(7, B)]),
        (49, '    sem->head = w->next;', [(7, B)]),
        (50, '    if(sem->head == 0)', [(7, B)]),
        (51, '      sem->tail = 0;', [(7, B)]),
        (52, '    sem->readers++;', [(7, B)]),
        (53, '    w->granted = 1;', [(7, B)]),
        (54, '    wakeup(w);', [(7, B)]),
        (55, '  }', []),
        (56, '}', []),
    ]),
]
CIRC = '①②③④⑤⑥⑦⑧'
NOTES = {
    ('down_read', 76): '',
    ('down_read', 77): '← 快路径：只加计数',
    ('down_read', 90): '有写者或有人排队就睡',
    ('up_read', 115): '最后一个读者才 grant',
    ('down_write', 131): '← 全空才直接拿到',
    ('down_write', 145): '④ 在这里睡',
    ('up_write', 177): '',
    ('rwsem_grant', 43): '← 直接交给写者',
    ('rwsem_grant', 48): '读者成串放行',
    ('rwsem_grant', 52): '← 替读者加计数',
}
CW = 560
LH = 15


def source_column(o, top, bottom):
    x0 = 14
    o.rect(x0, top, CW - 26, 34, fill='#f4f4f4', stroke='#999', sw=1.2)
    o.text(x0 + 10, top + 22, '源码（去掉注释，行号是 rwsem.c 里的真实行号）', size=12.5,
           bold=True, fill='#333')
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
        o.add(f'<rect x="{x0 + 6}" y="{y}" width="{CW - 38}" height="20" rx="3" fill="#1e6f50"/>')
        o.text(x0 + 14, y + 14, f'{name}()', size=11.5, bold=True, fill='#fff', mono=True)
        o.text(x0 + CW - 40, y + 14, f'{path}:{lines[1][0]}', size=10, fill='#d5efe3',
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


W = 1730
X1, X1T = 26, 44          # P1 state bar, text
XS = 424                  # snapshot column
X2, X2T = 1010, 1028        # P2 state bar, text
XN = 1404                 # notes
ROW, HEAD = 19, 26
SH = 170


def holder(v):
    return {'P1': (P1F, P1C), 'P2': (P2F, P2C)}.get(v, ('#ffffff', '#999'))


def padlock(s, x, y, v):
    fill, stroke = holder(v)
    body = stroke if v else '#fff'
    s.add(f'<path d="M {x + 3} {y + 8} v -3 a 5 5 0 0 1 10 0 v 3" fill="none" '
          f'stroke="{stroke}" stroke-width="2"/>')
    s.add(f'<rect x="{x}" y="{y + 7}" width="16" height="12" rx="2" fill="{body}" '
          f'stroke="{stroke}" stroke-width="1.3"/>')


def proc_box(s, x, y, name, col, fill, state, chan, cpu):
    s.rect(x, y, 82, 124, fill=fill, stroke=col, sw=1.3)
    s.text(x + 41, y + 18, f'proc {name}', size=11, bold=True, anchor='middle', fill=col)
    s.text(x + 41, y + 40, state, size=11.5, bold=True, anchor='middle', fill=STATE_COL[state])
    s.text(x + 41, y + 62, 'chan=' + ('&waiter' if chan else '0'), size=9.5, anchor='middle',
           mono=True, fill='#333' if chan else '#888')
    s.text(x + 41, y + 112, cpu, size=10, anchor='middle', fill='#666')


def stack_box(s, x, y, who, w):
    s.rect(x, y, 80, 124, fill='#fff', stroke='#999', rx=6, dash='4,3')
    s.text(x + 40, y + 16, f'{who} 内核栈', size=10, bold=True, anchor='middle', fill='#555')
    if w is None:
        s.text(x + 40, y + 66, '没有 waiter', size=9.5, anchor='middle', fill='#aaa')
        return
    wr, g = w
    s.rect(x + 5, y + 26, 70, 72, fill='#fff3cd', stroke='#b7950b', rx=4)
    s.text(x + 40, y + 42, 'waiter', size=10.5, bold=True, anchor='middle', mono=True)
    s.text(x + 40, y + 58, f'writer={wr}', size=9.5, anchor='middle', mono=True,
           fill=RED if wr else TREE, bold=True)
    s.text(x + 40, y + 73, f'granted={g}', size=9.5, anchor='middle', mono=True,
           fill=TREE if g else '#555', bold=bool(g))
    s.text(x + 40, y + 88, f'task={who}', size=9.5, anchor='middle', mono=True, fill='#555')


def snapshot(s, x, y, d):
    s.text(x, y + 13, d['cap'], size=11.5, bold=True, fill='#333')
    top = y + 22
    proc_box(s, x, top, 'P1', P1C, P1F, d['p1'], d['c1'], 'CPU0')
    stack_box(s, x + 90, top, 'P1', d['w1'])
    # struct rw_semaphore
    mx = x + 180
    s.rect(mx, top, 196, 136, fill='#f3faf6', stroke='#1e6f50', sw=1.3, rx=8)
    s.text(mx + 8, top + 16, 'ip->i_rwsem', size=10.5, bold=True, fill='#1e6f50', mono=True)
    s.rect(mx + 6, top + 22, 184, 24, fill=holder(d['wl'])[0], stroke=holder(d['wl'])[1],
           rx=4)
    padlock(s, mx + 10, top + 24, d['wl'])
    s.text(mx + 32, top + 38, 'wait_lock', size=10.5, bold=True, mono=True)
    s.text(mx + 184, top + 38, (d['wl'] + ' 持有') if d['wl'] else '空闲', size=10.5,
           bold=True, anchor='end', fill=holder(d['wl'])[1] if d['wl'] else '#888')
    # readers
    n = len(d['rd'])
    s.rect(mx + 6, top + 52, 184, 26, fill='#fff', stroke=TREE if n else '#bbb', rx=4,
           sw=1.4 if n else 1)
    s.text(mx + 12, top + 69, f'readers = {n}', size=11, bold=True, mono=True,
           fill=TREE if n else '#777')
    for i, r in enumerate(d['rd']):
        f, c = holder(r)
        s.rect(mx + 110 + i * 38, top + 57, 34, 16, fill=f, stroke=c, rx=8)
        s.text(mx + 127 + i * 38, top + 69, r, size=10, bold=True, fill=c, anchor='middle')
    # writer
    f, c = holder(d['wr'])
    s.rect(mx + 6, top + 82, 184, 24, fill=f if d['wr'] else '#fff', stroke=RED if d['wr'] else '#bbb',
           rx=4, sw=1.4 if d['wr'] else 1)
    s.text(mx + 12, top + 98, 'writer = ' + (d['wr'] or '0'), size=11, bold=True, mono=True,
           fill=RED if d['wr'] else '#777')
    # queue
    q = d['q']
    s.rect(mx + 6, top + 110, 184, 22, fill='#fff', stroke='#bbb', rx=4)
    s.text(mx + 12, top + 125, 'head = tail = ' + ('&waiter' if q else '0'), size=10.5,
           mono=True, fill='#8a6d00' if q else '#555', bold=bool(q))
    stack_box(s, x + 386, top, 'P2', d['w2'])
    proc_box(s, x + 476, top, 'P2', P2C, P2F, d['p2'], d['c2'], 'CPU1')
    # pointers
    if q and d['w1'] is not None:
        s.path(f'M {mx + 6} {top + 121} C {mx - 6} {top + 121}, {x + 172} {top + 62}, '
               f'{x + 166} {top + 62}', color='#555', sw=1.3)
    if q and d['w2'] is not None:
        s.path(f'M {mx + 190} {top + 121} C {mx + 202} {top + 121}, {x + 380} {top + 62}, '
               f'{x + 388} {top + 62}', color='#555', sw=1.3)
    if d['w2'] is not None:
        s.line(x + 466, top + 88, x + 476, top + 88, color='#555', sw=1.1)
    if d['w1'] is not None:
        s.line(x + 90, top + 88, x + 82, top + 88, color='#555', sw=1.1)
    if d['c2']:
        s.line(x + 476, top + 58, x + 468, top + 58, color=READY, sw=1.3)
    if d['c1']:
        s.line(x + 82, top + 58, x + 88, top + 58, color=READY, sw=1.3)
    if d['wr'] == 'P2':
        s.path(f'M {mx + 190} {top + 94} H {mx + 200} V {top + 142} H {x + 517} V {top + 124}',
               color='#555', sw=1.3)
    if d.get('wake') == 2:
        s.path(f'M {x + 41} {top + 124} V {top + 146} H {x + 535} V {top + 126}',
               color=HASH, sw=1.5, dash='5,3')
        s.text(x + 50, top + 142, 'wakeup(&waiter) → P2 就绪', size=10, bold=True, fill=HASH)


def figure():
    s = Svg(W, 100)
    hy = 66
    s.rect(X1 - 6, hy, 390, 34, fill=P1F, stroke=P1C, sw=1.4)
    s.text(X1 + 4, hy + 22, 'P1（在 CPU0 上运行）', size=13, bold=True, fill=P1C)
    s.rect(XS - 4, hy, 568, 34, fill='#f3faf6', stroke='#1e6f50', sw=1.2)
    s.text(XS + 6, hy + 22, '这一步之后的数据结构：读者计数、写者、等待队列', size=12.5,
           bold=True, fill='#1e6f50')
    s.rect(X2 - 6, hy, 384, 34, fill=P2F, stroke=P2C, sw=1.4)
    s.text(X2 + 4, hy + 22, 'P2（在 CPU1 上运行）', size=13, bold=True, fill=P2C)
    s.text(XN, hy + 22, '说明', size=13, bold=True, fill='#333')

    st = {'s1': 'run', 's2': 'run'}
    rows = []
    y = hy + 46
    for si, (title, notes, events) in enumerate(STEPS):
        top = y
        need = max(HEAD + len(events) * ROW + 8, HEAD + len(notes) * 17 + 10, SH + 10)
        bg = '#f3f5f8' if si % 2 == 0 else '#ffffff'
        s.add(f'<rect x="14" y="{top}" width="{W - 28}" height="{need}" fill="{bg}"/>')
        s.text(X1T, top + 18, title, size=12.5, bold=True, fill='#222')
        rows.append((top, top + HEAD, dict(st)))
        for i, t in enumerate(notes):
            s.text(XN, top + 18 + i * 17, t, size=11, fill='#333')
        snapshot(s, XS, top + 4, SNAPS[si])
        yy = top + HEAD
        for side, text, ch in events:
            st.update(ch)
            rows.append((yy, yy + ROW, dict(st)))
            s.text(X1T if side == 1 else X2T, yy + 14, text, size=11, mono=True,
                   fill='#1d3557' if side == 1 else '#4a235a')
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
            if y1 - y0 >= 50 and v != 'run':
                cx, cy = x, (y0 + y1) / 2
                tc = '#fff' if v in ('rd', 'wr') else '#333'
                s.add(f'<text x="{cx}" y="{cy}" font-family="PingFang SC, sans-serif" '
                      f'font-size="10" fill="{tc}" font-weight="bold" text-anchor="middle" '
                      f'dominant-baseline="middle" transform="rotate(-90 {cx} {cy})">{label}</text>')

    # how the lock state moves
    y += 14
    s.rect(14, y, W - 28, 112, fill='#fff', stroke='#999', rx=6)
    s.text(28, y + 24, '按步骤看 rw_semaphore 的三个字段', size=13, bold=True)
    seq = [
        ('readers', ['1', '2', '1', '1', '0', '0', '1', '0']),
        ('writer', ['0', '0', '0', '0', 'P2', 'P2', '0', '0']),
        ('等待队列', ['', '', '', 'P2 写', '', 'P1 读', '', '']),
    ]
    cx0, cw = 200, 92
    for j in range(8):
        s.text(cx0 + j * cw + cw / 2, y + 46, CIRC[j] + ' 之后', size=10.5, anchor='middle',
               fill='#555')
    for i, (name, vals) in enumerate(seq):
        ry = y + 52 + i * 19
        s.text(28, ry + 13, name, size=11, bold=True, mono=(i < 2))
        for j, v in enumerate(vals):
            if i == 0:
                fill, stroke = ('#e8f5ec', TREE) if v != '0' else ('#fff', '#ccc')
            elif i == 1:
                fill, stroke = (P2F, RED) if v != '0' else ('#fff', '#ccc')
            else:
                fill, stroke = ('#fff3cd', '#b7950b') if v else ('#fff', '#ccc')
            s.rect(cx0 + j * cw + 2, ry, cw - 4, 16, fill=fill, stroke=stroke, rx=3)
            s.text(cx0 + j * cw + cw / 2, ry + 12, v or '空', size=10, bold=bool(v and v != '0'),
                   anchor='middle', fill=stroke if (v and v != '0') else '#999')
    tx = cx0 + 8 * cw + 16
    s.text(tx, y + 64, 'readers 和 writer 永远不会同时非零：', size=11, fill='#333')
    s.text(tx, y + 82, '要么一群读者，要么一个写者。', size=11, fill='#333')
    s.text(tx, y + 100, '队列里一有人（④⑥），后来的读者也得排队。', size=11, fill='#333')

    y += 126
    s.rect(14, y, W - 28, 176, fill='#fff', stroke='#999', rx=6)
    s.text(28, y + 22, '图例', size=12.5, bold=True)
    lx = 70
    for k in ('run', 'rd', 'wr', 'sleep', 'runnable'):
        col, label = PSTATE[k]
        s.add(f'<rect x="{lx}" y="{y + 11}" width="12" height="14" fill="{col}"/>')
        s.text(lx + 17, y + 22, label, size=11)
        lx += 30 + len(label) * 13
    for v, label in (('P1', 'P1 持有 wait_lock'), ('', '空闲')):
        padlock(s, lx, y + 6, v)
        s.text(lx + 22, y + 22, label, size=11)
        lx += 40 + len(label) * 9
    s.add(f'<rect x="{lx}" y="{y + 11}" width="22" height="14" fill="#fff3cd" stroke="#b7950b"/>')
    s.text(lx + 28, y + 22, 'waiter：排队进程栈上的局部变量', size=11)
    lx += 230
    s.line(lx, y + 18, lx + 30, y + 18, color='#555', sw=1.3)
    s.text(lx + 36, y + 22, '指针', size=11)
    pts = [
        ('用在哪', 'ip->i_rwsem：read、stat、目录查找走 ireadlock → down_read，write、改元数据走 '
                 'ilock → down_write（fs.c:508、559）；vm->mmap_lock：缺页 down_read，'
                 'mmap / munmap / exit down_write（mmap.c、proc.c:1089）。'),
        ('为什么不用 mutex', '读远多于写：多个 read 同一个文件、多个线程同时缺页，'
                         '彼此不冲突，用 mutex 会白白排队。'),
        ('和 mutex 相同', 'wait_lock 只保护字段；waiter 在栈上；sleep(&waiter, &wait_lock) 不丢唤醒；'
                       '直接交接（grant 替等待者填好 writer 或 readers）。'),
        ('FIFO，不饿死写者', 'down_read 的快路径要求 head == 0：只要有写者在排队，新读者也排在它后面。'
                          '代价是读者不能递归 down_read（持读锁时再读，会排到写者后面而死锁）。'),
        ('读者成串放行', 'rwsem_grant 一次摘下队头所有连续的读者，readers 一次加够；'
                       '队头是写者时，要等 readers 归零才交给它。'),
    ]
    for i, (h, t) in enumerate(pts):
        yy = y + 50 + i * 24
        s.text(28, yy, h, size=11.5, bold=True, fill=TREE)
        s.text(160, yy, t, size=11.5, fill='#333')
    s.h = y + 186

    o = Svg(W + CW, s.h)
    o.text(20, 30, '两个进程共用一个 rw_semaphore（inode 的 i_rwsem）：左边是 down_read / up_read / '
           'down_write / up_write / rwsem_grant 的源码，右边一步一步看读者、写者和队列',
           size=17, bold=True)
    o.text(20, 50, 'kernel/core/rwsem.c；调用方 kernel/fs/fs.c 的 ireadlock / ilock；'
           'sleep / wakeup 的细节同 mutex-two-procs.svg', size=11.5, fill='#555')
    source_column(o, 66, s.h - 14)
    o.add(f'<g transform="translate({CW},0)">')
    o.out.extend(s.out)
    o.add('</g>')
    return o.render().replace(f'width="{o.w}" height="{o.h}">',
                              f'width="100%" style="max-width:{o.w}px">', 1).replace(
        '<svg xmlns=', '<svg xml:space="preserve" xmlns=', 1)


def main():
    path = os.path.join(IMG, 'rwsem-two-procs.svg')
    with open(path, 'w', encoding='utf-8') as f:
        f.write(figure())
    print('wrote', os.path.relpath(path, os.path.dirname(IMG)))


if __name__ == '__main__':
    main()
