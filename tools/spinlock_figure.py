#!/usr/bin/env python3
"""Draw doc/readme/images/spinlock-two-cpus.svg: two CPUs contend for one
spinlock, instruction by instruction -- push_off, sevl/wfe, ldaxrb/stxrb,
dmb, stlr waking the waiter, pop_off.  Same layout as mutex-two-procs.svg:
the source on the left, one row per step with a snapshot of each CPU (DAIF,
noff, intena, event register, exclusive monitor) and of the lock in memory.

Run: python3 tools/spinlock_figure.py
"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from epoll_figures import Svg, IMG, RED, HASH, TREE, READY  # noqa: E402

C0C, C1C = '#2c6fb7', '#8e44ad'
C0F, C1F = '#d6e6f7', '#ecdff4'
PSTATE = {
    'run': ('#b9dbb8', '运行，中断开'),
    'off': ('#f5cba7', '关中断'),
    'crit': ('#1e8449', '持锁'),
    'spin': (RED, 'wfe 等待'),
}
ST_COL = {'运行': '#555', '持锁': TREE, 'wfe 等待': RED, 'wfe 被唤醒': HASH}

# (title, notes, events); event = (side, text, state changes, mark)
STEPS = [
    ('① CPU0 拿锁：没人竞争', [
        '先关中断再拿锁：持锁时本 CPU 的中断',
        '处理程序若也要这把锁，会自己等自己。',
        'sevl 让第一次 wfe 直接穿过，',
        '不用先等一个事件。',
        '无竞争时只有一次 ldaxrb + 一次 stxrb。',
    ], [
        (1, 'acquire(&lk)', {}, ''),
        (1, '  push_off：intena = 1（原来开着）', {}, ''),
        (1, '    msr daifset：关中断；noff = 1', {'c0': 'off'}, ''),
        (1, '  holding(&lk)：locked = 0 → 不是递归', {}, ''),
        (1, '  sevl：本 CPU 的 event 寄存器置 1', {}, ''),
        (1, '  1: wfe：event = 1 → 清 0，不停，往下', {}, ''),
        (1, '  2: ldaxrb 读 locked = 0；监视器标记 &lk', {}, ''),
        (1, '  stxrb 写 1：标记还在 → 成功（w0 = 0）', {}, ''),
        (1, '  dmb ish；lk->cpu = CPU0', {'c0': 'crit'}, ''),
    ]),
    ('② CPU1 来拿：读到 1，停在 wfe', [
        '自旋，但不是空转读内存：',
        'CPU1 关着中断停在 wfe，省电、不占总线。',
        '独占监视器还盯着 &lk 所在的地址，',
        '谁写它，CPU1 就会收到事件。',
    ], [
        (2, 'acquire(&lk)', {}, ''),
        (2, '  push_off：intena = 1；关中断；noff = 1', {'c1': 'off'}, ''),
        (2, '  sevl；1: wfe 穿过（同 ①）', {}, ''),
        (2, '  2: ldaxrb 读 locked = 1；监视器标记 &lk', {}, ''),
        (2, '  cbnz w0, 1b：不是 0 → 回到 wfe', {}, ''),
        (2, '  1: wfe：event = 0 → CPU1 停下等事件', {'c1': 'spin'}, ''),
    ]),
    ('③ CPU0 嵌套拿第二把锁 lk2：noff 计数', [
        'push_off / pop_off 成对计数：',
        '拿几把锁就要放几次，最后一次才开中断。',
        'intena 只在 noff 从 0 变 1 时记录。',
    ], [
        (1, 'acquire(&lk2)：push_off，noff 1 → 2', {}, ''),
        (1, '  intena 不变（noff ≠ 0 时不记）', {}, ''),
        (1, '  ldaxrb / stxrb 拿到 lk2 …', {}, ''),
        (1, 'release(&lk2)：pop_off，noff 2 → 1', {}, ''),
        (1, '  noff ≠ 0 → 中断继续关着', {}, ''),
    ]),
    ('④ CPU0 放锁：stlr 写 0，CPU1 收到事件', [
        'dmb + stlr：临界区里的写先对别的 CPU',
        '可见，然后别人才看到锁变成 0。',
        '写 &lk 会清掉 CPU1 对它的独占标记；',
        'Arm 规定这会给 CPU1 一个 WFE 唤醒事件，',
        '所以 release 不用 sev。',
    ], [
        (1, 'release(&lk)', {}, ''),
        (1, '  holding(&lk) ✓', {}, ''),
        (1, '  lk->cpu = 0', {}, ''),
        (1, '  dmb ish：临界区的读写都在这之前完成', {}, ''),
        (1, '  stlr wzr, [lk]：store-release 写 0', {}, 'W'),
        (1, '    清掉 CPU1 的监视器 → CPU1 收到事件', {}, 'W'),
        (1, '  pop_off：noff 1 → 0；intena = 1', {}, ''),
        (1, '    msr daifclr：开中断', {'c0': 'run'}, ''),
    ]),
    ('⑤ CPU1 醒来：再读一次，拿到', [
        'ldaxr 带 acquire 语义：临界区的读写',
        '不会被提到拿锁之前。',
        'stxrb 失败（w0 = 1）说明有人在',
        'ldaxrb 和 stxrb 之间写过 → 回 2: 重读。',
    ], [
        (2, '  wfe 返回（事件到了）', {}, ''),
        (2, '  2: ldaxrb 读 locked = 0；重新标记 &lk', {}, ''),
        (2, '  cbnz：是 0 → 往下', {}, ''),
        (2, '  stxrb 写 1：成功 → locked = 1', {}, ''),
        (2, '  dmb ish；lk->cpu = CPU1', {'c1': 'crit'}, ''),
    ]),
    ('⑥ CPU1 放锁：回到开中断', [
        'pop_off 恢复进入 acquire 前的中断状态：',
        '原来开着就开，原来关着就继续关。',
    ], [
        (2, 'release(&lk)：lk->cpu = 0；dmb；stlr 写 0', {}, ''),
        (2, '  pop_off：noff 1 → 0；intena = 1 → 开中断', {'c1': 'run'}, ''),
    ]),
]

# snapshot after each step
def cpu(irq, noff, intena, ev, mon, st):
    return dict(irq=irq, noff=noff, intena=intena, ev=ev, mon=mon, st=st)


SNAPS = [
    dict(cap='此刻：CPU0 持锁，中断关着',
         c0=cpu('关', 1, 1, 0, '开放', '持锁'), c1=cpu('开', 0, '–', 0, '开放', '运行'),
         lk=(1, 'CPU0'), lk2=None),
    dict(cap='此刻：CPU1 停在 wfe，盯着 &lk',
         c0=cpu('关', 1, 1, 0, '开放', '持锁'), c1=cpu('关', 1, 1, 0, '独占 &lk', 'wfe 等待'),
         lk=(1, 'CPU0'), lk2=None),
    dict(cap='此刻：lk2 已放，noff 回到 1，中断仍关',
         c0=cpu('关', 1, 1, 0, '开放', '持锁'), c1=cpu('关', 1, 1, 0, '独占 &lk', 'wfe 等待'),
         lk=(1, 'CPU0'), lk2=(0, '0')),
    dict(cap='此刻：锁是 0，CPU1 的事件已到',
         c0=cpu('开', 0, 1, 0, '开放', '运行'), c1=cpu('关', 1, 1, 1, '已被清掉', 'wfe 被唤醒'),
         lk=(0, '0'), lk2=None, wake=True),
    dict(cap='此刻：CPU1 持锁',
         c0=cpu('开', 0, 1, 0, '开放', '运行'), c1=cpu('关', 1, 1, 0, '开放', '持锁'),
         lk=(1, 'CPU1'), lk2=None),
    dict(cap='此刻：全空，两个 CPU 都开着中断',
         c0=cpu('开', 0, 1, 0, '开放', '运行'), c1=cpu('开', 0, 1, 0, '开放', '运行'),
         lk=(0, '0'), lk2=None),
]

A, B = 'A', 'B'
SOURCE = [
    ('include/kernel/spinlock.h', 'struct spinlock', [
        (5, 'struct spinlock {', []),
        (6, '  uint locked;       // Is the lock held?', []),
        (9, '  char *name;        // Name of lock.', []),
        (10, '  struct cpu *cpu;   // The cpu holding the lock.', []),
        (11, '};', []),
    ]),
    ('kernel/core/spinlock.c', 'acquire', [
        (21, 'void', []),
        (22, 'acquire(struct spinlock *lk)', [(1, A), (2, B), (5, B)]),
        (23, '{', []),
        (24, '  unsigned char tmp, l = 1;', []),
        (26, '  push_off();', [(1, A), (2, B)]),
        (27, '  if(holding(lk))', [(1, A), (2, B)]),
        (28, '    panic("acquire");', []),
        (30, '  asm volatile(', []),
        (31, '    "sevl\\n"', [(1, A), (2, B)]),
        (32, '    "1: wfe\\n"', [(1, A), (2, B), (5, B)]),
        (33, '    "2: ldaxrb %w0, [%1]\\n"', [(1, A), (2, B), (5, B)]),
        (34, '    "cbnz   %w0, 1b\\n"', [(1, A), (2, B), (5, B)]),
        (35, '    "stxrb  %w0, %w2, [%1]\\n"', [(1, A), (5, B)]),
        (36, '    "cbnz   %w0, 2b\\n"', [(1, A), (5, B)]),
        (37, '    : "=&r"(tmp) : "r"(&lk->locked), "r"(l) : "memory"', []),
        (38, '  );', []),
        (43, '  __sync_synchronize();', [(1, A), (5, B)]),
        (46, '  lk->cpu = mycpu();', [(1, A), (5, B)]),
        (47, '}', []),
    ]),
    ('kernel/core/spinlock.c', 'release', [
        (50, 'void', []),
        (51, 'release(struct spinlock *lk)', [(4, A), (6, B)]),
        (52, '{', []),
        (53, '  if(!holding(lk))', [(4, A), (6, B)]),
        (54, '    panic("release");', []),
        (56, '  lk->cpu = 0;', [(4, A), (6, B)]),
        (63, '  __sync_synchronize();', [(4, A), (6, B)]),
        (69, '  __sync_lock_release(&lk->locked);', [(4, A), (6, B)]),
        (71, '  pop_off();', [(4, A), (6, B)]),
        (72, '}', []),
    ]),
    ('kernel/kernel.asm', 'release 编译后', [
        (0, 'bl    holding', []),
        (0, 'str   xzr, [x19, #16]      // lk->cpu = 0', [(4, A), (6, B)]),
        (0, 'dmb   ish                  // __sync_synchronize', [(4, A), (6, B)]),
        (0, 'stlr  wzr, [x19]           // locked = 0，store-release', [(4, A), (6, B)]),
        (0, 'b     pop_off', [(4, A), (6, B)]),
    ]),
    ('kernel/core/spinlock.c', 'holding', [
        (76, 'int', []),
        (77, 'holding(struct spinlock *lk)', [(1, A), (2, B), (4, A), (6, B)]),
        (78, '{', []),
        (80, '  r = (lk->locked && lk->cpu == mycpu());', [(1, A), (2, B), (4, A), (6, B)]),
        (82, '}', []),
    ]),
    ('kernel/core/spinlock.c', 'push_off', [
        (88, 'void', []),
        (89, 'push_off(void)', [(1, A), (2, B), (3, A)]),
        (90, '{', []),
        (91, '  int old = intr_get();', [(1, A), (2, B), (3, A)]),
        (93, '  intr_off();', [(1, A), (2, B), (3, A)]),
        (94, '  if(mycpu()->noff == 0)', [(1, A), (2, B), (3, A)]),
        (95, '    mycpu()->intena = old;', [(1, A), (2, B)]),
        (96, '  mycpu()->noff += 1;', [(1, A), (2, B), (3, A)]),
        (97, '}', []),
    ]),
    ('kernel/core/spinlock.c', 'pop_off', [
        (99, 'void', []),
        (100, 'pop_off(void)', [(3, A), (4, A), (6, B)]),
        (101, '{', []),
        (102, '  struct cpu *c = mycpu();', []),
        (103, '  if(intr_get())', [(3, A), (4, A), (6, B)]),
        (104, '    panic("pop_off - interruptible");', []),
        (105, '  if(c->noff < 1)', [(3, A), (4, A), (6, B)]),
        (106, '    panic("pop_off");', []),
        (107, '  c->noff -= 1;', [(3, A), (4, A), (6, B)]),
        (108, '  if(c->noff == 0 && c->intena)', [(3, A), (4, A), (6, B)]),
        (109, '    intr_on();', [(4, A), (6, B)]),
        (110, '}', []),
    ]),
]
CIRC = '①②③④⑤⑥'
NOTES = {
    ('acquire', 26): '先关中断',
    ('acquire', 28): '同一 CPU 递归拿 → panic',
    ('acquire', 32): '② CPU1 停在这里',
    ('acquire', 35): '← 写 1 = 拿到',
    ('acquire', 43): 'dmb ish',
    ('release', 69): '← 编译成 stlr',
    ('holding', 80): '只认本 CPU',
    ('push_off', 95): '只记第一次',
    ('pop_off', 109): '最后一次才开',
}
CW = 600
LH = 15


def source_column(o, top, bottom):
    x0 = 14
    o.rect(x0, top, CW - 26, 34, fill='#f4f4f4', stroke='#999', sw=1.2)
    o.text(x0 + 10, top + 22, '源码（去掉注释，行号是文件里的真实行号）', size=12.5, bold=True,
           fill='#333')
    o.rect(x0, top + 46, CW - 26, bottom - top - 46, fill='#fcfcfc', stroke='#ccc', rx=6)
    y = top + 62
    o.text(x0 + 10, y, '每行左边的标签：哪个 CPU 在第几步执行这一行', size=10.5, fill='#555')
    lx = x0 + 300
    for who, col, name in ((A, C0C, 'CPU0'), (B, C1C, 'CPU1')):
        o.add(f'<rect x="{lx}" y="{y - 11}" width="18" height="14" rx="3" fill="{col}"/>')
        o.text(lx + 9, y, '①', size=10, fill='#fff', anchor='middle', bold=True)
        o.text(lx + 22, y, name, size=10.5, fill=col, bold=True)
        lx += 64
    y += 14
    for path, name, lines in SOURCE:
        y += 10
        asm = path.endswith('.asm')
        o.add(f'<rect x="{x0 + 6}" y="{y}" width="{CW - 38}" height="20" rx="3" '
              f'fill="{"#7f6a3a" if asm else "#8a2e2e"}"/>')
        title = name if (asm or name.startswith('struct')) else f'{name}()'
        o.text(x0 + 14, y + 14, title, size=11.5, bold=True, fill='#fff', mono=True)
        ref = path if asm else f'{path}:{lines[1][0]}'
        o.text(x0 + CW - 40, y + 14, ref, size=10, fill='#f3e3e3', anchor='end', mono=True)
        y += 22
        for no, code, tags in lines:
            if tags:
                who = {w for _, w in tags}
                bg = C0F if who == {A} else C1F if who == {B} else '#eeeeee'
                o.add(f'<rect x="{x0 + 6}" y="{y + 2}" width="{CW - 38}" height="{LH - 1}" '
                      f'fill="{bg}"/>')
            for i, (step, w) in enumerate(tags):
                tx = x0 + 9 + i * 19
                col = C0C if w == A else C1C
                o.add(f'<rect x="{tx}" y="{y + 3}" width="17" height="12" rx="3" fill="{col}"/>')
                o.text(tx + 8.5, y + 13, CIRC[step - 1], size=9.5, fill='#fff',
                       anchor='middle', bold=True)
            if no:
                o.text(x0 + 114, y + 13, str(no), size=9.5, fill='#999', anchor='end', mono=True)
            o.text(x0 + 120, y + 13, code, size=10, mono=True, fill='#222')
            note = NOTES.get((name, no))
            if note:
                o.text(x0 + CW - 32, y + 13, note, size=10, bold=True, fill='#b03a2e',
                       anchor='end')
            y += LH
    return y


W = 1760
X1, X1T = 26, 44          # CPU0 state bar, text
XS = 432                  # snapshot column
X2, X2T = 1010, 1028      # CPU1 state bar, text
XN = 1404                 # notes
ROW, HEAD = 19, 26
SH = 168


def cpu_box(s, x, y, name, col, fill, d):
    s.rect(x, y, 178, 136, fill=fill, stroke=col, sw=1.3, rx=6)
    s.text(x + 8, y + 16, name, size=11.5, bold=True, fill=col)
    st = d['st']
    s.text(x + 170, y + 16, st, size=11, bold=True, anchor='end', fill=ST_COL[st])
    rows = [
        ('中断（DAIF.I）', d['irq'], RED if d['irq'] == '关' else TREE),
        ('noff', str(d['noff']), '#222'),
        ('intena', str(d['intena']), '#222'),
        ('event 寄存器', str(d['ev']), HASH if d['ev'] else '#888'),
        ('独占监视器', d['mon'], RED if d['mon'].startswith('独占') else
         HASH if d['mon'].startswith('已') else '#888'),
    ]
    for i, (k, v, c) in enumerate(rows):
        yy = y + 24 + i * 22
        s.rect(x + 6, yy, 166, 19, fill='#fff', stroke='#ddd', rx=3)
        s.text(x + 12, yy + 14, k, size=10.5, fill='#555')
        s.text(x + 166, yy + 14, v, size=11, bold=True, anchor='end', fill=c,
               mono=v.isdigit() or v == '–')


def lock_box(s, x, y, name, v, top=False):
    locked, holder = v
    col = C0C if holder == 'CPU0' else C1C if holder == 'CPU1' else '#999'
    fill = C0F if holder == 'CPU0' else C1F if holder == 'CPU1' else '#fff'
    s.rect(x, y, 160, 60, fill=fill, stroke=col, sw=1.4, rx=6)
    s.text(x + 8, y + 16, f'struct spinlock {name}', size=10.5, bold=True, mono=True, fill='#333')
    s.text(x + 10, y + 35, f'locked = {locked}', size=12, bold=True, mono=True,
           fill=col if locked else '#888')
    s.text(x + 10, y + 52, f'cpu = {holder}', size=10.5, mono=True, fill=col if locked else '#888')


def snapshot(s, x, y, d):
    s.text(x, y + 13, d['cap'], size=11.5, bold=True, fill='#333')
    top = y + 22
    cpu_box(s, x, top, 'CPU0', C0C, C0F, d['c0'])
    mx = x + 198
    s.rect(mx - 6, top, 172, 136, fill='#fbfbfb', stroke='#bbb', rx=6, dash='4,3')
    s.text(mx + 80, top + 14, '内存（两个 CPU 共享）', size=10, anchor='middle', fill='#777')
    lock_box(s, mx, top + 22, 'lk', d['lk'])
    if d['lk2'] is not None:
        lock_box(s, mx, top + 88, 'lk2', d['lk2'])
    cpu_box(s, x + 384, top, 'CPU1', C1C, C1F, d['c1'])
    if d['c1']['mon'].startswith('独占'):
        s.path(f'M {x + 384} {top + 124} C {x + 360} {top + 124}, {mx + 180} {top + 52}, '
               f'{mx + 162} {top + 52}', color=RED, sw=1.3, dash='4,3')
    if d.get('wake'):
        s.path(f'M {mx + 160} {top + 40} C {mx + 176} {top + 40}, {x + 370} {top + 101}, '
               f'{x + 384} {top + 101}', color=HASH, sw=1.6, dash='5,3')
        s.text(mx + 4, top + 112, 'stlr 写 &lk →', size=10, bold=True, fill=HASH)
        s.text(mx + 4, top + 126, 'CPU1 收到 WFE 事件', size=10, bold=True, fill=HASH)


def figure():
    s = Svg(W, 100)
    hy = 66
    s.rect(X1 - 6, hy, 396, 34, fill=C0F, stroke=C0C, sw=1.4)
    s.text(X1 + 4, hy + 22, 'CPU0 执行的语句 / 指令', size=13, bold=True, fill=C0C)
    s.rect(XS - 4, hy, 572, 34, fill='#fbf3f3', stroke='#8a2e2e', sw=1.2)
    s.text(XS + 6, hy + 22, '这一步之后：两个 CPU 的状态和内存里的锁', size=12.5, bold=True,
           fill='#8a2e2e')
    s.rect(X2 - 6, hy, 384, 34, fill=C1F, stroke=C1C, sw=1.4)
    s.text(X2 + 4, hy + 22, 'CPU1 执行的语句 / 指令', size=13, bold=True, fill=C1C)
    s.text(XN, hy + 22, '说明', size=13, bold=True, fill='#333')

    st = {'c0': 'run', 'c1': 'run'}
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
        for side, text, ch, mark in events:
            st.update(ch)
            rows.append((yy, yy + ROW, dict(st)))
            tx = X1T if side == 1 else X2T
            if mark == 'W':
                s.add(f'<rect x="{tx - 4}" y="{yy + 1}" width="370" height="{ROW - 2}" '
                      f'fill="#eaf2fb"/>')
            s.text(tx, yy + 14, text, size=11, mono=True,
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

    for key, x in (('c0', X1), ('c1', X2)):
        for y0, y1, v in runs(key):
            col, label = PSTATE[v]
            s.add(f'<rect x="{x - 6}" y="{y0}" width="12" height="{y1 - y0}" fill="{col}"/>')
            if y1 - y0 >= 50 and v != 'run':
                cx, cy = x, (y0 + y1) / 2
                tc = '#fff' if v in ('crit', 'spin') else '#333'
                s.add(f'<text x="{cx}" y="{cy}" font-family="PingFang SC, sans-serif" '
                      f'font-size="10" fill="{tc}" font-weight="bold" text-anchor="middle" '
                      f'dominant-baseline="middle" transform="rotate(-90 {cx} {cy})">{label}</text>')

    # legend and key points
    y += 14
    s.rect(14, y, W - 28, 226, fill='#fff', stroke='#999', rx=6)
    s.text(28, y + 22, '图例', size=12.5, bold=True)
    lx = 70
    for k in ('run', 'off', 'crit', 'spin'):
        col, label = PSTATE[k]
        s.add(f'<rect x="{lx}" y="{y + 11}" width="12" height="14" fill="{col}"/>')
        s.text(lx + 17, y + 22, label, size=11)
        lx += 32 + len(label) * 12
    s.add(f'<rect x="{lx}" y="{y + 11}" width="26" height="14" fill="#eaf2fb"/>')
    s.text(lx + 32, y + 22, '这一句给对方发了事件', size=11)
    lx += 190
    s.line(lx, y + 18, lx + 30, y + 18, color=RED, sw=1.3, dash='4,3')
    s.text(lx + 36, y + 22, '独占监视器盯着的地址', size=11)
    pts = [
        ('四件事', '关中断（本 CPU 不会被自己的中断打断）＋ ldaxrb/stxrb 原子地把 0 改成 1'
                 '（多个 CPU 只有一个成功）＋ acquire/release 内存序（dmb、ldaxr、stlr）＋ wfe 省电等待。'),
        ('为什么关中断', 'CPU0 持着 lk 时来了中断，中断处理程序也要 lk：它会在 CPU0 上自旋，'
                      '而持锁的代码在它下面永远回不来。所以持锁期间本 CPU 中断一律关掉。'),
        ('为什么用 wfe', '读到 1 后不是反复读内存，而是停在 wfe 等事件。别的 CPU 写 &lk'
                      '（release 的 stlr）会清掉这里的独占标记，硬件因此给这个 CPU 发一个唤醒事件。'),
        ('locked 是 uint', '指令是 ldaxrb / stxrb（按字节），小端下读写的是最低字节；'
                         'release 的 __sync_lock_release 编译成 stlr wzr 写整个字，结果都是 0。'),
        ('持锁不能睡', 'sched() 要求 noff == 1（只持 p->lock），否则 panic("sched locks")'
                    '（proc.c:1873）。要在持锁时等待，就得用 sleep(chan, lk) 先放锁，或者换成 mutex。'),
        ('和 mutex 的关系', 'mutex / rwsem 的 wait_lock、ksync 的 o->lock、p->lock、pipe 的 pi->lock '
                         '都是这把锁：只保护几条指令；真正长时间的等待交给 sleep / wakeup。'),
        ('和 Linux 比', 'Linux arm64 用 qspinlock（MCS 队列，按到达顺序、每个 CPU 自旋在自己的节点上）；'
                     '这里是 test-and-set，不排队，谁先 stxrb 成功谁拿到。'),
    ]
    for i, (h, t) in enumerate(pts):
        yy = y + 50 + i * 24
        s.text(28, yy, h, size=11.5, bold=True, fill='#8a2e2e')
        s.text(150, yy, t, size=11.5, fill='#333')
    s.h = y + 236

    o = Svg(W + CW, s.h)
    o.text(20, 30, '两个 CPU 竞争同一个 spinlock：左边是 acquire / release / holding / push_off / '
           'pop_off 的源码，右边一条指令一条指令看中断、独占监视器、event 寄存器和锁',
           size=17, bold=True)
    o.text(20, 50, 'kernel/core/spinlock.c；release 的汇编取自 kernel/kernel.asm；'
           'intr_on / intr_off 是 msr daifclr / daifset #0xf（kernel/aarch64.h）',
           size=11.5, fill='#555')
    source_column(o, 66, s.h - 14)
    o.add(f'<g transform="translate({CW},0)">')
    o.out.extend(s.out)
    o.add('</g>')
    return o.render().replace(f'width="{o.w}" height="{o.h}">',
                              f'width="100%" style="max-width:{o.w}px">', 1).replace(
        '<svg xmlns=', '<svg xml:space="preserve" xmlns=', 1)


def main():
    path = os.path.join(IMG, 'spinlock-two-cpus.svg')
    with open(path, 'w', encoding='utf-8') as f:
        f.write(figure())
    print('wrote', os.path.relpath(path, os.path.dirname(IMG)))


if __name__ == '__main__':
    main()
