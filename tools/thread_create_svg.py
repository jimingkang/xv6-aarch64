#!/usr/bin/env python3
"""Snapshot of a dynamically linked process right after it created two threads.

  python3 tools/thread_create_svg.py  ->  doc/readme/images/thread-create.svg

Data: MMU_TRACE=2 kernel (kernel/core/proc.c mmu_trace_thread, printed by
do_clone before make_runnable), QEMU raspi3b, `threadtest` as pid 17 creating
tid 18 and tid 19.

Top: one column per task: struct proc and context, a table of each object's
virtual and physical address, and the kernel stack page with its trapframe.
Bottom: three columns. Thread a's virtual addresses on the left, the physical
pages sorted by address in the middle, thread b's virtual addresses on the
right, and one line per translation. The user rows are the same on both sides
(one TTBR0); the last two rows are each thread's own kernel objects (TTBR1).
"""
import os, sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from rpi3_sdio_wifi_svg import Svg, C  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, 'doc/readme/images')
W = 2100
B, O, R, G, GR, P, T, GOLD = C['blue'], C['orange'], C['red'], C['green'], C['gray'], C['purple'], C['teal'], C['gold']

TASKS = [
    dict(key='m', title='pid 17 · 主线程（创建者）', col=B, fill=C['lblue'],
         ids='pid=17  tgid=17  is_thread=0  RUNNING',
         ctx=['正在 CPU 上跑 sys_clone：context 是它', '上次 swtch 时存的，此刻用不到'],
         addr=[('struct proc', '0xffffff80080357d0', '0x080357d0'),
               ('内核栈（槽 15）', '0xffffffbffffe0000', '0x262000'),
               ('trapframe', '0xffffffbffffe0ef0', '0x262ef0'),
               ('用户 sp', '0x8970', '0x27f970'),
               ('用户 elr', '0x3fefff9908', '0x3ba908'),
               ('vmspace（共用）', '0xffffff8008016960', '0x08016960'),
               ('页表根 TTBR0（共用）', '—', '0x266000')],
         regs=[('elr', '0x3fefff9908', 'libc __syscall+0x20：svc 的下一条'),
               ('sp', '0x8970', '主栈'),
               ('x7', 'SYS_clone', 'x0 = thread_boot  x1 = start  x2 = 栈顶'),
               ('x0', '18 / 19', 'sys_clone 返回时写入：新线程的 tid')],
         kpa='0x262000'),
    dict(key='a', title='tid 18 · 线程 a（worker）', col=G, fill=C['lgreen'],
         ids='pid=18  tgid=17  is_thread=1  RUNNABLE',
         ctx=['sp = 0xffffffbffffdeef0（= trapframe）', 'x30 = forkret 0xffffff8000082be4'],
         addr=[('struct proc', '0xffffff8008035960', '0x08035960'),
               ('内核栈（槽 16）', '0xffffffbffffde000', '0x25a000'),
               ('trapframe', '0xffffffbffffdeef0', '0x25aef0'),
               ('用户 sp（栈顶）', '0x28ff0', '0x25fff0'),
               ('用户 elr', '0x3fefffa898', '0x3bb898'),
               ('x0 = start', '0x24fa0', '0x260fa0'),
               ('页表根 TTBR0（共用）', '—', '0x266000')],
         regs=[('elr', '0x3fefffa898', 'libc thread_boot'),
               ('sp', '0x28ff0', '线程 a 的栈顶（堆里）'),
               ('x0', '0x24fa0', 'start = {worker, &loops}（用完即 free）'),
               ('x30', '0', '没有返回地址：thread_boot 以 texit 结束')],
         kpa='0x25a000'),
    dict(key='b', title='tid 19 · 线程 b（worker）', col=T, fill=C['lteal'],
         ids='pid=19  tgid=17  is_thread=1  RUNNABLE',
         ctx=['sp = 0xffffffbffffdcef0（= trapframe）', 'x30 = forkret 0xffffff8000082be4'],
         addr=[('struct proc', '0xffffff8008035af0', '0x08035af0'),
               ('内核栈（槽 17）', '0xffffffbffffdc000', '0x270000'),
               ('trapframe', '0xffffffbffffdcef0', '0x270ef0'),
               ('用户 sp（栈顶）', '0x24fb0', '0x260fb0'),
               ('用户 elr', '0x3fefffa898', '0x3bb898'),
               ('x0 = start', '0x20f60', '0x24ef60'),
               ('页表根 TTBR0（共用）', '—', '0x266000')],
         regs=[('elr', '0x3fefffa898', '同一个 thread_boot'),
               ('sp', '0x24fb0', '线程 b 的栈顶（堆里）'),
               ('x0', '0x20f60', 'b 自己的 start 记录'),
               ('x30', '0', 'spsr = 0x20000000（EL0t）')],
         kpa='0x270000'),
]

# Virtual side: (key, va, label, kind, height, markers); key links to PA rows.
VROWS = [
    ('tt0', '0x0000', 'threadtest .text', 'cache', 36, []),
    ('tt1', '0x1000', 'threadtest .data/.bss（counter）', 'priv', 36, []),
    ('ld', '0x2000', 'ld-xv6.so .text', 'cache', 36, []),
    ('ld', '0x3000', 'ld-xv6.so .data', 'cache', 36, []),
    ('grd', '0x4000', '保护页（PTE_U 已清）', 'guard', 34, []),
    ('stk', '0x5000', '主栈 4 页（到 0x8fff）', 'priv', 48, [('m', 'sp')]),
    ('h9', '0x9000', '堆第 1 页', 'priv', 36, []),
    (None, '0xa000', '堆 0xa000–0x1ffff：没碰过', 'none', 30, []),
    ('h20', '0x20000', '堆：b 的 start、b 栈底', 'priv', 36, [('b', 'x0')]),
    (None, '0x21000', '0x21000–0x23fff：没碰过', 'none', 28, []),
    ('h24', '0x24000', '堆：b 栈顶、a 栈底', 'priv', 40, [('b', 'sp'), ('a', 'x0')]),
    (None, '0x25000', '0x25000–0x27fff：没碰过', 'none', 28, []),
    ('h28', '0x28000', '堆：a 栈顶（brk 0x29000）', 'priv', 36, [('a', 'sp')]),
    (None, '…', '0x29000 – 0x3fefff4fff：没有映射', 'gap', 28, []),
    ('lc0', '0x3fefff5000', 'libc 代码第 0 页', 'cache', 32, []),
    ('lc1', '0x3fefff6000', 'libc 代码第 1 页', 'cache', 30, []),
    ('lc2', '0x3fefff7000', 'libc 代码第 2 页', 'cache', 30, []),
    ('lc3', '0x3fefff8000', 'libc 代码第 3 页', 'cache', 30, []),
    ('lc4', '0x3fefff9000', 'libc 代码第 4 页（__syscall）', 'cache', 34, [('m', 'elr')]),
    ('lc5', '0x3fefffa000', 'libc 代码第 5 页（thread_boot）', 'cache', 34, [('a', 'elr'), ('b', 'elr')]),
    (None, '0x3fefffb000', 'libc 代码第 6–9 页：没碰过', 'none', 30, []),
    ('ld9', '0x3feffff000', 'libc 数据页（文件第 9 页）', 'priv', 36, []),
]

# Kernel addresses (TTBR1), only the column's own objects
KROWS = {
    'a': [('procs', '0x…8035960', 'struct proc  0xffffff8008035960', 'kern', 36, []),
          ('ka', '0x…fffde000', '内核栈  0xffffffbffffde000', 'ka', 36, [])],
    'b': [('procs', '0x…8035af0', 'struct proc  0xffffff8008035af0', 'kern', 36, []),
          ('kb', '0x…fffdc000', '内核栈  0xffffffbffffdc000', 'kb', 36, [])],
}

# Physical side, sorted by address: (key, pa, label, kind)
PROWS = [
    ('h20', '0x24e000', '堆页（VA 0x20000）', 'priv'),
    ('h9', '0x252000', '堆页（VA 0x9000）', 'priv'),
    ('ka', '0x25a000', 'tid 18 的内核栈（VA 0xffffffbffffde000）', 'ka'),
    ('h28', '0x25f000', '堆页（VA 0x28000）：a 的栈顶', 'priv'),
    ('h24', '0x260000', '堆页（VA 0x24000）：b 栈顶 + a 栈底', 'priv'),
    ('km', '0x262000', 'pid 17 的内核栈（VA 0xffffffbffffe0000）', 'km'),
    ('ld9', '0x265000', 'libc 数据页的私有副本', 'priv'),
    ('root', '0x266000', 'TTBR0 根页表（L1），三个任务共用', 'kern'),
    ('tt0', '0x267000', 'threadtest 文件第 0 页（页缓存）', 'cache'),
    ('kb', '0x270000', 'tid 19 的内核栈（VA 0xffffffbffffdc000）', 'kb'),
    ('tt1', '0x27a000', 'threadtest 含 .bss 的页（exec 时 kalloc）', 'priv'),
    ('grd', '0x27b000', '保护页的物理页（EL0 不可访问）', 'guard'),
    ('stk', '0x27c000–0x27f000', '主栈 4 页', 'priv'),
    ('ld', '0x3ae000', 'ld-xv6.so 第 0 页（页缓存，映射两次）', 'cache'),
    ('lc2', '0x3b6000', 'libc 文件第 2 页（页缓存）', 'cache'),
    ('lc1', '0x3b7000', 'libc 文件第 1 页（页缓存）', 'cache'),
    ('lc3', '0x3b9000', 'libc 文件第 3 页（页缓存）', 'cache'),
    ('lc4', '0x3ba000', 'libc 文件第 4 页（页缓存）', 'cache'),
    ('lc5', '0x3bb000', 'libc 文件第 5 页（页缓存）', 'cache'),
    ('vm', '0x8016000', 'slab 页：vmspace 在 +0x960', 'kern'),
    ('procs', '0x8035000', '三个 struct proc（+0x7d0/+0x960/+0xaf0）', 'kern'),
    ('lc0', '0x803d000', 'libc 文件第 0 页（页缓存）', 'cache'),
]

TCOL = {'m': B, 'a': G, 'b': T}
TNAME = {'m': '主线程', 'a': 'tid 18', 'b': 'tid 19'}


def style(kind):
    return {'cache': (C['lgreen'], G, False), 'priv': (C['lorange'], O, False),
            'guard': (C['lgray'], GR, True), 'none': ('#ffffff', '#aab', True),
            'gap': ('#f4f4f4', '#ccc', True), 'kern': (C['lpur'], P, False),
            'km': (C['lblue'], B, False), 'ka': (C['lgreen'], G, False), 'kb': (C['lteal'], T, False)}[kind]


def task_column(s, t, x, y, w):
    col, fill = t['col'], t['fill']
    s.rect(x, y, w, 770, fill='#fcfcfd', stroke='#d5d9de', rx=10)
    s.text(x + w / 2, y + 30, t['title'], size=19, anchor='middle', weight='bold', fill=col)
    # struct proc + context
    py = y + 50
    s.rect(x + 12, py, w - 24, 104, fill=fill, stroke=col, rx=6, sw=1.4)
    s.text(x + 26, py + 24, 'struct proc', size=15, weight='bold', fill=col)
    s.text(x + 26, py + 46, t['ids'], size=12, mono=True, fill='#333')
    s.text(x + 26, py + 68, 'context：', size=12, fill='#333')
    for i, l in enumerate(t['ctx']):
        s.text(x + 96, py + 68 + i * 19, l, size=11.6, mono=l[:1].isascii(), fill='#333')
    # address table: virtual | physical
    ty = py + 118
    s.rect(x + 12, ty, w - 24, 236, fill='#ffffff', stroke=col, rx=6, sw=1.4)
    c0, c1, c2 = x + 24, x + 190, x + 420
    s.text(c0, ty + 22, '对象', size=12.5, weight='bold', fill=GR)
    s.text(c1, ty + 22, '虚拟地址', size=12.5, weight='bold', fill=P)
    s.text(c2, ty + 22, '物理地址', size=12.5, weight='bold', fill=O)
    s.line(x + 20, ty + 30, x + w - 20, ty + 30, col='#ddd', sw=1, arrow=False)
    for i, (name, va, pa) in enumerate(t['addr']):
        yy = ty + 52 + i * 26
        s.text(c0, yy, name, size=12, fill='#333')
        s.text(c1, yy, va, size=12.2, mono=True, fill=P)
        s.text(c2, yy, pa, size=12.2, mono=True, fill=O, weight='bold')
    # kernel stack page with the trapframe at its top
    ky = ty + 250
    s.rect(x + 12, ky, w - 24, 340, fill=C['lorange'], stroke=O, rx=6, sw=1.4)
    s.text(x + 26, ky + 24, f"内核栈（1 页，pa {t['kpa']}）", size=15, weight='bold', fill=O)
    s.text(x + w - 26, ky + 24, 'top = kstack + 0x1000', size=11.5, anchor='end', mono=True, fill=O)
    s.rect(x + 26, ky + 38, w - 52, 166, fill='#ffffff', stroke=O, rx=5, sw=1.4)
    s.text(x + 38, ky + 58, 'trapframe（272 B）= top − 0x110：寄存器里存的都是虚拟地址', size=12.5, weight='bold', fill=O)
    for i, (r, v, note) in enumerate(t['regs']):
        yy = ky + 84 + i * 28
        s.text(x + 40, yy, f'{r:<4}= {v}', size=12.4, mono=True, fill=col, weight='bold')
        s.text(x + 230, yy, note, size=11.4, fill='#333')
    s.text(x + 40, ky + 196, '其余 x 寄存器：创建者 svc 时的值（整份复制）' if t['key'] != 'm'
           else '这份 trapframe 是 svc 进内核时保存的', size=11, fill=GR)
    s.rect(x + 26, ky + 216, w - 52, 110, fill='none', stroke=O, rx=5, sw=1, dash=True)
    if t['key'] == 'm':
        msg = ['下面是 sys_clone → do_clone 的调用帧', '（allocproc、fault_in_user_range …）', '↓ 栈向低地址长']
    else:
        msg = ['空：调度后 swtch 把 sp 设为 trapframe', 'forkret → usertrapret 从这里往下压栈，', 'eret 到 elr = thread_boot']
    for i, m in enumerate(msg):
        s.text(x + w / 2, ky + 248 + i * 24, m, size=11.8, anchor='middle', fill=O)


def pill(s, x, y, k, m):
    s.rect(x, y - 10, 92, 20, fill='#ffffff', stroke=TCOL[k], rx=10, sw=1.5)
    s.text(x + 46, y + 4, f'{TNAME[k]} {m}', size=10.8, anchor='middle', fill=TCOL[k], weight='bold')


def main():
    s = Svg(W)
    s.text(W / 2, 38, '线程刚创建完：threadtest（pid 17）clone 出 tid 18、19，三个 struct proc 共用一个地址空间', size=26,
           anchor='middle', weight='bold')
    s.text(W / 2, 70, '数据来自 MMU_TRACE=2 内核的 mmu_trace_thread（do_clone 里、make_runnable 之前打印），QEMU raspi3b。'
                      '紫色 = 虚拟地址，橙色 = 物理地址；内核对象 PA = VA − KERNBASE（0xffffff8000000000，直接映射），'
                      '内核栈和用户页要查页表。', size=14, anchor='middle', fill=GR)

    cw = (W - 60 - 2 * 20) / 3
    for i, t in enumerate(TASKS):
        task_column(s, t, 30 + i * (cw + 20), 92, cw)

    # ---------------------------- thread a's VA | physical | thread b's VA
    ay = 92 + 770 + 30
    PH = 36
    rows = {k: VROWS + KROWS[k] for k in 'ab'}
    vtotal = sum(r[4] for r in rows['a'])
    body = max(vtotal, PH * len(PROWS))
    s.rect(30, ay, W - 60, body + 290, fill='#fcfcfd', stroke='#d5d9de', rx=10)
    s.text(50, ay + 32, '两个线程的虚拟地址分列左右，物理地址在中间：左边 tid 18（线程 a），右边 tid 19（线程 b）',
           size=18, weight='bold', fill='#333')
    s.text(50, ay + 58, '每条连线是一次地址翻译。绿 = 页缓存里的页（全系统共用）；橙 = 私有页；虚线框 = 在 VMA 或 brk 里但还没有物理页。'
                        '粗线 = 这个线程自己在用的页：绿色是 a 的，青色是 b 的。', size=12.5, fill=GR)
    VW, PX, PW = 350, 810, 480
    BX = {'a': 240, 'b': W - 240 - VW}
    top = ay + 124
    s.text(BX['a'] + VW / 2, top - 14, 'tid 18 · 线程 a 的虚拟地址', size=16, anchor='middle', weight='bold', fill=G)
    s.text(PX + PW / 2, top - 14, '物理地址（按地址排序）', size=16, anchor='middle', weight='bold', fill=O)
    s.text(BX['b'] + VW / 2, top - 14, 'tid 19 · 线程 b 的虚拟地址', size=16, anchor='middle', weight='bold', fill=T)

    ppos = {}
    y = top + (body - PH * len(PROWS)) / 2
    for key, pa, lab, kind in PROWS:
        fill, stroke, dash = style(kind)
        s.rect(PX, y + 2, PW, PH - 4, fill=fill, stroke=stroke, rx=3, sw=1.2, dash=dash)
        s.text(PX + 12, y + PH / 2 + 5, pa, size=12, mono=True, fill=O, weight='bold')
        s.text(PX + 150, y + PH / 2 + 5, lab, size=12, fill=stroke, weight='bold' if kind != 'kern' else 'normal')
        ppos[key] = y + PH / 2
        y += PH

    for k in 'ab':
        left = k == 'a'
        bx, own = BX[k], TCOL[k]
        edge = bx + VW if left else bx           # side facing the physical column
        tip = PX - 4 if left else PX + PW + 4
        bend = 110 if left else -110
        ypos = {}
        lines = []
        y = top
        for key, va, lab, kind, h, marks in rows[k]:
            fill, stroke, dash = style(kind)
            s.rect(bx, y + 2, VW, h - 4, fill=fill, stroke=stroke, rx=3, sw=1.2, dash=dash)
            s.text(bx - 10 if left else bx + VW + 10, y + h / 2 + 5, va, size=12, mono=True, fill=P,
                   anchor='end' if left else 'start')
            strong = kind not in ('none', 'gap', 'guard')
            s.text(bx + 10, y + h / 2 + 5, lab, size=12, fill=stroke if strong else '#666',
                   weight='bold' if strong else 'normal')
            mine = [m for who, m in marks if who == k]
            for m in mine:
                pill(s, bx + VW - 98, y + h / 2, k, m)
            ypos[va] = (y, h)
            if key:
                col = G if kind == 'cache' else GR if kind == 'guard' else O
                use = bool(mine) or kind in ('ka', 'kb', 'kern') or (k == 'b' and key == 'h20')
                lines.append((use, y + h / 2, ppos[key], own if use else col))
            y += h
        for use, vy, py, col in sorted(lines):   # own pages drawn last, on top
            s.o(f'<path d="M{edge},{vy} C{edge + bend},{vy} {tip - bend},{py} {tip},{py}" fill="none" '
                f'stroke="{col}" stroke-width="{2.8 if use else 1.2}" stroke-opacity="{0.95 if use else 0.55}" '
                f'marker-end="url(#ar)"/>')
        # this thread's stack, bracketed on the outer side
        va0, va1, f0, f1, rng = (('0x24000', '0x28000', 0.75, 0.6, ('0x24fe0', '–0x28ff0')) if left else
                                 ('0x20000', '0x24000', 0.75, 0.3, ('0x20fa0', '–0x24fb0')))
        y0 = ypos[va0][0] + ypos[va0][1] * f0
        y1 = ypos[va1][0] + ypos[va1][1] * f1
        x = bx - 110 if left else bx + VW + 110
        d = 10 if left else -10
        s.o(f'<path d="M{x + d},{y0} H{x} V{y1} H{x + d}" fill="none" stroke="{own}" stroke-width="2.4"/>')
        tx, anc = (x - 8, 'end') if left else (x + 8, 'start')
        ym = (y0 + y1) / 2
        s.text(tx, ym - 14, f'{k} 的栈', size=12.5, fill=own, weight='bold', anchor=anc)
        for i, r in enumerate(rng):
            s.text(tx, ym + 4 + i * 15, r, size=11, fill=own, mono=True, anchor=anc)

    ny = top + body + 24
    notes = [
        '• 左右两列的用户部分（0x0 – 0x3feffff000）完全一样：两个线程用同一张页表（TTBR0 = 0x266000），同一个 VA 翻译成同一个 PA。主线程 pid 17 也用这张表。',
        '• 不同的是各自用哪一段：a 的 sp 在 0x28000 页（PA 0x25f000），b 的 sp 在 0x24000 页（PA 0x260000）；elr 相同，都落在 libc 第 5 页（PA 0x3bb000）。',
        '• 最下面两行是内核地址（TTBR1）。内核映射也是共用的，这里每列只列该线程自己的 struct proc 和内核栈：内核栈是不同的物理页，两个 struct proc 在同一个 slab 页里，偏移不同。',
        '• 线程栈的 VA 连续，PA 不连续：每个栈跨 5 页，只有碰过的首尾两页有物理页，中间 3 页还是空的。',
        '• 0x24000 这一页同时装着 b 的栈顶和 a 的栈底，两个栈之间没有保护页。ld-xv6.so 的两个 VA 页指向同一个物理页 0x3ae000。',
        '• a 的 x0 和 b 的 sp 不是同一时刻的值：a 的 start（0x24fa0–0x24faf）在 a 跑起来后就被 thread_boot free 了，随后 malloc 的 b 栈把这 16 字节用作栈顶（sp = 0x24fb0）。',
    ]
    for i, n in enumerate(notes):
        s.text(50, ny + i * 24, n, size=12.8, fill='#333')

    h = ay + body + 290 + 40
    s.text(30, h - 14, '源码：kernel/core/proc.c do_clone / threadclone / mmu_trace_thread；kernel/core/sysproc.c sys_clone；'
                       'user/thread.c thread_create / thread_boot；user/ldso.c load_libc；user/threadtest.c。',
           size=11, fill=GR)
    out = os.path.join(OUT, 'thread-create.svg')
    s.save(out, h)
    txt = open(out).read().replace('<svg ', '<svg xml:space="preserve" ', 1)
    open(out, 'w').write(txt)


if __name__ == '__main__':
    main()
