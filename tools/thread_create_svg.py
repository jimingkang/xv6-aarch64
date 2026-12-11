#!/usr/bin/env python3
"""Snapshot of a dynamically linked process right after it created two threads.

  python3 tools/thread_create_svg.py  ->  doc/readme/images/thread-create.svg

Data: MMU_TRACE=2 kernel (kernel/core/proc.c mmu_trace_thread, printed by
do_clone before make_runnable), QEMU raspi3b, `threadtest` as pid 17 creating
tid 18 and tid 19.  Top: the three tasks' struct proc, kernel stack,
trapframe and context.  Bottom: the one shared address space page by page:
threadtest, ld-xv6.so, the main stack, the heap holding both thread stacks,
and libc.so's two VMAs, each page marked page-cache or private.
"""
import os, sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from rpi3_sdio_wifi_svg import Svg, C  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, 'doc/readme/images')
W = 2100
B, O, R, G, GR, P, T, GOLD = C['blue'], C['orange'], C['red'], C['green'], C['gray'], C['purple'], C['teal'], C['gold']

LIBC = 0x3fefff5000
TASKS = [
    dict(key='m', title='pid 17 · 主线程（创建者）', col=B, fill=C['lblue'],
         proc='0xffffff80080357d0', ids='pid=17  tgid=17  is_thread=0  RUNNING',
         kstack='0xffffffbffffe0000（槽 15）', kpa='0x262000', tf='0xffffffbffffe0ef0',
         ctx=['正在 CPU 上跑 sys_clone：', 'context 是它上次 swtch 时存的，', '此刻用不到'],
         regs=[('elr', '0x3fefff9908', 'libc __syscall+0x20：svc 的下一条'),
               ('sp', '0x8970', '主栈（exec 时的 4 页栈）'),
               ('x7', 'SYS_clone', 'x0 = thread_boot  x1 = start  x2 = 栈顶'),
               ('x0', '18 / 19', 'sys_clone 返回时写入：新线程的 tid')]),
    dict(key='a', title='tid 18 · 线程 a（worker）', col=G, fill=C['lgreen'],
         proc='0xffffff8008035960', ids='pid=18  tgid=17  is_thread=1  RUNNABLE',
         kstack='0xffffffbffffde000（槽 16）', kpa='0x25a000', tf='0xffffffbffffdeef0',
         ctx=['sp  = 0xffffffbffffdeef0  ← 与 trapframe 同址', 'x30 = 0xffffff8000082be4  forkret',
              'x18–x29 = 0（allocproc 清零）'],
         regs=[('elr', '0x3fefffa898', 'libc thread_boot（libc 第 5 页）'),
               ('sp', '0x28ff0', '线程 a 的栈顶（堆里）'),
               ('x0', '0x24fa0', 'start = {worker, &loops}'),
               ('x30', '0', '没有返回地址：thread_boot 以 texit 结束')]),
    dict(key='b', title='tid 19 · 线程 b（worker）', col=T, fill=C['lteal'],
         proc='0xffffff8008035af0', ids='pid=19  tgid=17  is_thread=1  RUNNABLE',
         kstack='0xffffffbffffdc000（槽 17）', kpa='0x270000', tf='0xffffffbffffdcef0',
         ctx=['sp  = 0xffffffbffffdcef0  ← 与 trapframe 同址', 'x30 = 0xffffff8000082be4  forkret',
              'x18–x29 = 0（allocproc 清零）'],
         regs=[('elr', '0x3fefffa898', '同一个 thread_boot'),
               ('sp', '0x24fb0', '线程 b 的栈顶（堆里）'),
               ('x0', '0x20f60', 'b 自己的 start 记录'),
               ('x30', '0', 'spsr = 0x20000000（EL0t，C 位）')]),
]

# Address space rows: (va, label, pa, kind, note, height, markers)
# kind: cache | priv | guard | none | gap
ROWS = [
    ('0x0000', 'threadtest .text（文件第 0 页）', '0x267000', 'cache',
     'main 0x5d0、worker 0x6e0；整页映射页缓存，RO + COW', 40, []),
    ('0x1000', 'threadtest .data/.bss', '0x27a000', 'priv',
     '页里有 .bss → exec 时 kalloc；counter_lock 0x1a00、counter 0x1a04', 40, []),
    ('0x2000', 'ld-xv6.so .text（文件第 0 页）', '0x3ae000', 'cache', 'ldso_start 0x2784：exec 的入口', 40, []),
    ('0x3000', 'ld-xv6.so .data（文件第 0 页）', '0x3ae000', 'cache',
     '和上一行是同一个物理页：ld-xv6 从不写它', 40, []),
    ('0x4000', '保护页（PTE_U 已清）', '0x27b000', 'guard', '主栈溢出到这里就缺页', 36, []),
    ('0x5000', '主栈 4 页 0x5000–0x8fff', '0x27c000–0x27f000', 'priv', '', 56, [('m', 'sp 0x8970')]),
    ('0x9000', '堆第 1 页（start_brk）', '0x252000', 'priv', 'malloc 的第一个块', 40, []),
    ('0xa000', '堆 0xa000–0x1ffff：22 页，还没碰过', '—', 'none',
     'morecore 一次把 brk 推到 0x29000，页懒分配', 34, []),
    ('0x20000', '堆：线程 b 栈底所在页', '0x24e000', 'priv',
     'b 的 start 记录 0x20f60；b 的栈从 0x20fa0 起', 40, [('b', 'x0 0x20f60')]),
    ('0x21000', '0x21000–0x23fff：3 页没碰过', '—', 'none', '线程栈也是懒分配，用到才缺页', 30, []),
    ('0x24000', '堆：b 栈顶页 / a 栈底页', '0x260000', 'priv',
     'b 栈顶 0x24fb0；a 的 start 0x24fa0（a 已 free，b 的栈复用了它）；a 的栈从 0x24fe0 起', 46,
     [('b', 'sp 0x24fb0'), ('a', 'x0 0x24fa0')]),
    ('0x25000', '0x25000–0x27fff：3 页没碰过', '—', 'none', '', 30, []),
    ('0x28000', '堆：线程 a 栈顶页（brk = 0x29000）', '0x25f000', 'priv',
     'do_clone 的 fault_in_user_range 先把这页填上', 40, [('a', 'sp 0x28ff0')]),
    ('…', '0x29000 – 0x3fefff4fff：没有映射', '', 'gap', '', 30, []),
    ('0x3fefff5000', 'libc 代码第 0 页（ELF 头、.dynsym）', '0x803d000', 'cache', 'VMA r-xp，vm_pgoff 0，ino 89', 36, []),
    ('0x3fefff6000', 'libc 代码第 1 页', '0x3b7000', 'cache', '', 30, []),
    ('0x3fefff7000', 'libc 代码第 2 页', '0x3b6000', 'cache', '', 30, []),
    ('0x3fefff8000', 'libc 代码第 3 页', '0x3b9000', 'cache', '', 30, []),
    ('0x3fefff9000', 'libc 代码第 4 页', '0x3ba000', 'cache', '__syscall 0x3fefff98e8', 34, [('m', 'elr 0x3fefff9908')]),
    ('0x3fefffa000', 'libc 代码第 5 页', '0x3bb000', 'cache', 'thread_boot 0x3fefffa898', 34,
     [('a', 'elr'), ('b', 'elr')]),
    ('0x3fefffb000', 'libc 代码第 6–9 页：没碰过', '—', 'none', '用到时读缺页映射页缓存', 30, []),
    ('0x3feffff000', 'libc 数据页（文件第 9 页）', '0x265000', 'priv',
     'VMA rw-p，vm_pgoff 9：.got .data .bss；先进页缓存再复制（c8dd720）', 44, []),
]


def path(s, d, col, sw=1.5, dash=False):
    da = ' stroke-dasharray="6 4"' if dash else ''
    s.o(f'<path d="{d}" fill="none" stroke="{col}" stroke-width="{sw}"{da} marker-end="url(#ar)"/>')


def task_column(s, t, x, y, w):
    col, fill = t['col'], t['fill']
    s.rect(x, y, w, 650, fill='#fcfcfd', stroke='#d5d9de', rx=10)
    s.text(x + w / 2, y + 30, t['title'], size=19, anchor='middle', weight='bold', fill=col)
    # struct proc
    py = y + 52
    s.rect(x + 12, py, w - 24, 250, fill=fill, stroke=col, rx=6, sw=1.4)
    s.text(x + 26, py + 26, 'struct proc', size=16, weight='bold', fill=col)
    s.text(x + w - 26, py + 26, t['proc'], size=12, anchor='end', mono=True, fill=col)
    lines = [t['ids'], f"kstack    = {t['kstack']}", f"kstack_pa = {t['kpa']}", f"trapframe = {t['tf']}",
             'vm        = 0xffffff8008016960（三者同一个）', 'context（嵌在 proc 内）：']
    for i, l in enumerate(lines):
        s.text(x + 28, py + 54 + i * 22, l, size=12.2, mono=True, fill='#333')
    s.rect(x + 40, py + 180, w - 80, 62, fill='#ffffff', stroke=O, rx=5, sw=1.4)
    for i, l in enumerate(t['ctx']):
        s.text(x + 52, py + 200 + i * 18, l, size=11.4, mono=l[:1].isascii(), fill='#333')
    # kernel stack page with the trapframe at its top
    ky = py + 268
    s.rect(x + 12, ky, w - 24, 320, fill=C['lorange'], stroke=O, rx=6, sw=1.4)
    s.text(x + 26, ky + 24, f"内核栈（1 页，pa {t['kpa']}）", size=15, weight='bold', fill=O)
    s.text(x + w - 26, ky + 24, 'top = kstack + 0x1000', size=11.5, anchor='end', mono=True, fill=O)
    s.rect(x + 26, ky + 38, w - 52, 166, fill='#ffffff', stroke=O, rx=5, sw=1.4)
    s.text(x + 38, ky + 58, 'trapframe（272 B）= top − 0x110', size=13, weight='bold', fill=O)
    for i, (r, v, note) in enumerate(t['regs']):
        yy = ky + 84 + i * 28
        s.text(x + 40, yy, f'{r:<4}= {v}', size=12.4, mono=True, fill=col, weight='bold')
        s.text(x + 230, yy, note, size=11.4, fill='#333')
    s.text(x + 40, ky + 196, '其余 x 寄存器：创建者 svc 时的值（整份复制）' if t['key'] != 'm'
           else '这份 trapframe 是 svc 进内核时保存的', size=11, fill=GR)
    s.rect(x + 26, ky + 216, w - 52, 92, fill='none', stroke=O, rx=5, sw=1, dash=True)
    if t['key'] == 'm':
        msg = ['下面是 sys_clone → do_clone 的调用帧', '（allocproc、fault_in_user_range …）', '↓ 栈向低地址长']
    else:
        msg = ['空：调度后 swtch 把 sp 设为 trapframe', 'forkret → usertrapret 从这里往下压栈，', 'eret 到 elr = thread_boot']
    for i, m in enumerate(msg):
        s.text(x + w / 2, ky + 244 + i * 22, m, size=11.8, anchor='middle', fill=O)


def main():
    s = Svg(W)
    s.text(W / 2, 38, '线程刚创建完：threadtest（pid 17）clone 出 tid 18、19，三个 struct proc 共用一个地址空间', size=26,
           anchor='middle', weight='bold')
    s.text(W / 2, 70, '数据来自 MMU_TRACE=2 内核的 mmu_trace_thread（do_clone 里、make_runnable 之前打印），QEMU raspi3b。'
                      'ld-xv6.so 由 exec 映射在 0x2000，libc.so 由 ld-xv6 mmap 在 0x3fefff5000。', size=14,
           anchor='middle', fill=GR)

    cw = (W - 60 - 2 * 20) / 3
    for i, t in enumerate(TASKS):
        task_column(s, t, 30 + i * (cw + 20), 92, cw)

    # ------------------------------------------------------------ address space
    ay = 92 + 650 + 30
    total = sum(r[5] for r in ROWS)
    s.rect(30, ay, W - 60, total + 200, fill='#fcfcfd', stroke='#d5d9de', rx=10)
    s.text(50, ay + 32, '共用的用户地址空间（TTBR0 根 pa 0x266000；vmspace 0xffffff8008016960，refcount = users = 3）',
           size=18, weight='bold', fill=P)
    s.text(50, ay + 58, '一行一页（没碰过的连续页合成一行）。绿 = 页缓存里的页（全系统共用，只读）；橙 = 这个进程私有的页；'
                        '虚线 = 有 VMA 或在 brk 内、但还没有物理页。右边的标签是三个 trapframe 里 sp / elr / x0 指到的地方。',
           size=12.5, fill=GR)
    XVA, XB, BW, XPA, XN = 50, 200, 380, 600, 790
    s.text(XVA, ay + 88, 'VA', size=12.5, weight='bold', fill=GR)
    s.text(XB, ay + 88, '内容', size=12.5, weight='bold', fill=GR)
    s.text(XPA, ay + 88, '物理页', size=12.5, weight='bold', fill=GR)
    s.text(XN, ay + 88, '说明', size=12.5, weight='bold', fill=GR)
    XM = 1640
    s.text(XM, ay + 88, '谁指到这里', size=12.5, weight='bold', fill=GR)
    tcol = {t['key']: t['col'] for t in TASKS}
    tname = {'m': '主线程', 'a': 'tid 18', 'b': 'tid 19'}
    y = ay + 100
    rowy = {}
    for va, lab, pa, kind, note, h, marks in ROWS:
        fill, stroke, dash = {'cache': (C['lgreen'], G, False), 'priv': (C['lorange'], O, False),
                              'guard': (C['lgray'], GR, True), 'none': ('#ffffff', '#aab', True),
                              'gap': ('#f4f4f4', '#ccc', True)}[kind]
        s.rect(XB, y + 2, BW, h - 4, fill=fill, stroke=stroke, rx=3, sw=1.2, dash=dash)
        s.text(XVA, y + h / 2 + 5, va, size=12, mono=True, fill='#333')
        s.text(XB + 10, y + h / 2 + 5, lab, size=12.2, fill=stroke if kind in ('cache', 'priv') else '#555',
               weight='bold' if kind in ('cache', 'priv') else 'normal')
        s.text(XPA, y + h / 2 + 5, pa, size=12, mono=True, fill=G if kind == 'cache' else ('#333' if pa != '—' else GR))
        s.text(XN, y + h / 2 + 5, note, size=11.6, fill='#444')
        for j, (k, m) in enumerate(marks):
            mx = XM + j * 170
            s.rect(mx, y + h / 2 - 11, 160, 22, fill='#ffffff', stroke=tcol[k], rx=11, sw=1.5)
            s.text(mx + 80, y + h / 2 + 5, f'{tname[k]} {m}', size=11.4, anchor='middle', fill=tcol[k],
                   weight='bold', mono=False)
        rowy[va] = (y, h)
        y += h

    # brackets: the two thread stacks span heap rows
    def bracket(va0, va1, x, col, text, f0=0.5, f1=0.5):
        y0 = rowy[va0][0] + rowy[va0][1] * f0
        y1 = rowy[va1][0] + rowy[va1][1] * f1
        s.o(f'<path d="M{x - 10},{y0} H{x} V{y1} H{x - 10}" fill="none" stroke="{col}" stroke-width="2.2"/>')
        s.text(x + 8, (y0 + y1) / 2 - 4, text[0], size=12, fill=col, weight='bold')
        s.text(x + 8, (y0 + y1) / 2 + 13, text[1], size=11, fill=col)
    bracket('0x20000', '0x24000', 1370, T, ('线程 b 的栈', '0x20fa0–0x24fb0'), 0.75, 0.35)
    bracket('0x24000', '0x28000', 1490, G, ('线程 a 的栈', '0x24fe0–0x28ff0'), 0.8, 0.6)
    # bracket for the libc code VMA
    bracket('0x3fefff5000', '0x3fefffb000', 1370, G, ('libc 代码 VMA', '10 页，碰过的 6 页'), 0.1, 0.9)

    ny = y + 28
    notes = [
        '• 三个线程只有三份内核侧的东西（struct proc、内核栈、trapframe、context）；用户态的每一页都只有一份，所以 a、b 都能直接读写主线程 .bss 里的 counter。',
        '• 页缓存页（绿）不只是这个进程在用：threadtest、ld-xv6.so、libc 代码页是 exec / mmap 时从页缓存映射来的，sh、ls 等其他动态程序映射的是同样的物理页。',
        '• 两个线程栈都在堆里，挨着放，中间没有保护页：b 的栈顶 0x24fb0 再往上就是 a 的栈底 0x24fe0。a 已经 free 了自己的 start 记录，所以 b 的栈块盖住了 0x24fa0。',
    ]
    for i, n in enumerate(notes):
        s.text(50, ny + i * 22, n, size=12.6, fill='#333')

    h = ay + total + 200 + 40
    s.text(30, h - 14, '源码：kernel/core/proc.c do_clone / threadclone / mmu_trace_thread；kernel/core/sysproc.c sys_clone；'
                       'user/thread.c thread_create / thread_boot；user/ldso.c load_libc；user/threadtest.c。',
           size=11, fill=GR)
    out = os.path.join(OUT, 'thread-create.svg')
    s.save(out, h)
    txt = open(out).read().replace('<svg ', '<svg xml:space="preserve" ', 1)
    open(out, 'w').write(txt)


if __name__ == '__main__':
    main()
