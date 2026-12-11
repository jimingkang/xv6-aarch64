#!/usr/bin/env python3
"""How a user thread is created, runs and is joined in xv6.

  python3 tools/thread_flow_svg.py  ->  doc/readme/images/thread-create-flow.svg

Follows thread_create() (user/thread.c; pthread_create in user/posix.c is
the same) through SYS_clone -> threadclone -> do_clone (kernel/core/proc.c),
the new thread's thread_boot -> texit -> threadexit, and thread_join ->
tjoin -> threadjoin.  Below: the memory picture after creation and how
glibc on Linux differs (mmap'd stack, guard page, TLS, futex join).
"""
import os, sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from rpi3_sdio_wifi_svg import Svg, C  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, 'doc/readme/images')
W = 1800
B, O, R, G, GR, P, T, GOLD = C['blue'], C['orange'], C['red'], C['green'], C['gray'], C['purple'], C['teal'], C['gold']

LX = {'u': 30, 'k': 620, 't': 1210}      # lanes: creator | kernel | new thread
LW = 560
Y0, RH, BH = 130, 96, 80                 # first row, row pitch, box height

# (lane, row, number, title, lines)
STEPS = [
    ('u', 0, 1, '分配线程栈', ['thread->stack = malloc(THREAD_STACK_SIZE + 16)',
                               '16 KB < malloc 的 mmap 阈值 128 KB → 从 sbrk 堆里切',
                               '堆页懒分配：此刻可能还没有物理页']),
    ('u', 1, 2, '启动记录 + 栈顶对齐', ['start = malloc(sizeof {fn, arg})',
                                     'top = (stack + 16 KB + 16) & ~15',
                                     'AArch64 要求 sp 16 字节对齐']),
    ('u', 2, 3, 'thread_clone(thread_boot, start, top)', ['svc #0：x7 = SYS_clone',
                                                          'x0 = entry  x1 = arg  x2 = 栈顶',
                                                          '（不是 Linux 的 clone 参数顺序）']),
    ('k', 3, 4, 'sys_clone → threadclone → do_clone', ['flags = CLONE_VM | CLONE_FS | CLONE_FILES |',
                                                       '        CLONE_SIGHAND | CLONE_THREAD',
                                                       'fault_in_user_range(top − 1)：先把栈顶页缺页填上']),
    ('k', 4, 5, 'allocproc()', ['新 proc 槽、pid（= tid）、4 KB 内核栈、trapframe',
                                '还有一个空的 vmspace（下一步换掉）',
                                '返回时持有 np->lock']),
    ('k', 5, 6, '共享地址空间（CLONE_VM）', ['walkaddr(entry)、walkaddr(top − 1) 必须已映射',
                                           'vm->refcount++、vm->users++',
                                           'vmspace_put(np->vm)；np->vm = 创建者的 vm']),
    ('k', 6, 7, '设置新线程的用户态寄存器', ['*np->trapframe = *p->trapframe（先整份复制）',
                                            'elr = thread_boot  x0 = start  x30 = 0  sp = top',
                                            'files / fs 只加引用（CLONE_FILES / CLONE_FS）']),
    ('k', 7, 8, '加入线程组，变成可运行', ['is_thread = 1；tgid = 创建者的 tgid',
                                           'parent = 创建者；make_runnable(np)',
                                           '返回 tid：创建者的 x0']),
    ('u', 8, 9, 'thread_join(&t) → tjoin(tid)', ['threadjoin：扫同 tgid 的线程',
                                                 '还不是 ZOMBIE → sleep(p->vm, &wait_lock)',
                                                 '（创建者在 9 之前可以做别的事）']),
    ('t', 8, 10, '第一次被调度 → eret 到 EL0', ['pc = thread_boot，sp = top，x0 = start',
                                               'thread_boot 拷出 {fn, arg}，free(start)',
                                               '调用 fn(arg)：和创建者跑在同一页表上']),
    ('t', 9, 11, 'texit(0) → exit → threadexit', ['vmspace_leave；files_put；fs_put',
                                                  'reparent 自己 fork 的子进程',
                                                  'wakeup(p->vm)；state = ZOMBIE；sched()']),
    ('u', 10, 12, '醒来，回收', ['threadjoin 找到 ZOMBIE：拷出 xstate，freeproc(t)',
                                'thread_join：free(thread->stack)',
                                '内核栈、trapframe、proc 槽都已还回']),
]


def path(s, d, col, sw=1.5, dash=False):
    da = ' stroke-dasharray="6 4"' if dash else ''
    s.o(f'<path d="{d}" fill="none" stroke="{col}" stroke-width="{sw}"{da} marker-end="url(#ar)"/>')


def box_pos(lane, row):
    return LX[lane], Y0 + row * RH


def main():
    s = Svg(W)
    s.text(W / 2, 36, '用户态线程的创建、运行和回收：thread_create → SYS_clone → do_clone', size=22,
           anchor='middle', weight='bold')
    s.text(W / 2, 62, 'pthread_create（user/posix.c）走的是同一条路。fork、vfork 和线程都汇到 do_clone，'
                      '区别只在 flags；三者都不调用 mmap。', size=13, anchor='middle', fill=GR)

    lanes = [('u', '创建者线程（用户态）', B, C['lblue']), ('k', '内核（kernel/core/proc.c）', P, C['lpur']),
             ('t', '新线程（用户态）', G, C['lgreen'])]
    ytop, ybot = Y0 - 40, Y0 + 11 * RH - 4
    for key, name, col, fill in lanes:
        x = LX[key]
        s.rect(x - 10, ytop, LW + 20, ybot - ytop, fill='#ffffff', stroke=col, rx=8, sw=1.2, dash=True)
        s.text(x + LW / 2, ytop + 24, name, size=15, anchor='middle', weight='bold', fill=col)
    colf = {'u': (B, C['lblue']), 'k': (P, C['lpur']), 't': (G, C['lgreen'])}

    pos = {}
    for lane, row, num, title, lines in STEPS:
        x, y = box_pos(lane, row)
        col, fill = colf[lane]
        s.rect(x, y, LW, BH, fill=fill, stroke=col, rx=6, sw=1.4)
        s.o(f'<circle cx="{x + 20}" cy="{y + 20}" r="12" fill="{col}"/>')
        s.text(x + 20, y + 25, str(num), size=12.5, anchor='middle', fill='#fff', weight='bold')
        s.text(x + 40, y + 25, title, size=13.5, weight='bold', fill=col, mono=title[:1].isascii())
        for i, t in enumerate(lines):
            s.text(x + 40, y + 45 + i * 15, t, size=11.2, fill='#333', mono=t[:1].isascii() and t[:1] != '（')
        pos[num] = (x, y)

    def bottom(n):
        x, y = pos[n]
        return x + LW / 2, y + BH

    def top(n):
        x, y = pos[n]
        return x + LW / 2, y

    # same-lane arrows
    for a, b in ((1, 2), (2, 3), (4, 5), (5, 6), (6, 7), (7, 8), (10, 11)):
        x1, y1 = bottom(a)
        x2, y2 = top(b)
        path(s, f'M{x1},{y1} V{y2 - 2}', colf[{1: 'u', 2: 'u', 10: 't'}.get(a, 'k')][0], sw=1.5)
    # 3 -> 4: system call
    x3, y3 = pos[3]
    x4, y4 = pos[4]
    path(s, f'M{x3 + LW},{y3 + BH / 2} H{x3 + LW + 25} V{y4 + BH / 2} H{x4 - 2}', R, sw=1.8)
    s.text(x3 + LW + 32, y3 + BH / 2 + 34, 'svc：进内核', size=11.5, fill=R, weight='bold')
    # 8 -> 9: return tid to the creator
    x8, y8 = pos[8]
    x9, y9 = pos[9]
    path(s, f'M{x8},{y8 + BH / 2} H{x9 + LW + 30} V{y9 + BH / 2} H{x9 + LW + 2}', B, sw=1.6)
    s.text(x9 + LW + 36, y9 + BH / 2 - 8, 'eret：返回 tid', size=11.5, fill=B, weight='bold')
    # 8 -> 10: the scheduler starts the new thread
    x10, y10 = pos[10]
    path(s, f'M{x8 + LW},{y8 + BH / 2} H{x10 + LW / 2} V{y10 - 2}', G, sw=1.6)
    s.text(x10 + LW / 2 + 8, y8 + BH / 2 - 8, '调度器选中 np', size=11.5, fill=G, weight='bold')
    # 9 sleeps until 11 wakes it, then 12
    xb, yb = bottom(9)
    x12, y12 = top(12)
    path(s, f'M{xb},{yb} V{y12 - 2}', B, sw=1.4, dash=True)
    s.text(xb + 8, yb + 30, '睡在 p->vm 上', size=11, fill=B)
    x11, y11 = pos[11]
    path(s, f'M{x11},{y11 + BH / 2} H{x11 - 30} V{y12 + BH / 2} H{x12 + LW / 2 + 2}', G, sw=1.6)
    s.text(x11 - 36, y11 + BH / 2 + 66, 'wakeup(p->vm)', size=11.5, fill=G, weight='bold', anchor='end', mono=True)

    # ---------------------------------------------------------------- memory
    my = ybot + 34
    s.rect(30, my, W - 60, 330, fill='#ffffff', stroke='#c8ccd0', rx=8)
    s.text(46, my + 28, '创建完成后（第 8 步之后）：两个 proc，一个地址空间', size=15, weight='bold', fill=B)
    # two procs
    for i, (name, sp, pc) in enumerate((('创建者 proc（pid 5，tgid 5）', 'sp = 主栈', 'pc = thread_create 之后'),
                                        ('新线程 proc（pid 6，tgid 5）', 'sp = top', 'pc = thread_boot'))):
        px, py = 60, my + 56 + i * 124
        col = B if i == 0 else G
        s.rect(px, py, 360, 104, fill=C['lblue'] if i == 0 else C['lgreen'], stroke=col, rx=6, sw=1.4)
        s.text(px + 12, py + 22, name, size=13, weight='bold', fill=col)
        s.text(px + 12, py + 44, '自己的：内核栈、trapframe、上下文、pid', size=11.2, fill='#333')
        s.text(px + 12, py + 63, f'trapframe：{pc}，{sp}', size=11.2, fill='#333', mono=False)
        s.text(px + 12, py + 82, '共用：vm、files、fs（各自只是引用）', size=11.2, fill='#333')
        path(s, f'M{px + 360},{py + 52} H{486}', col, sw=1.6)
    # vmspace
    vx, vy = 490, my + 100
    s.rect(vx, vy, 250, 120, fill=C['lpur'], stroke=P, rx=6, sw=1.4)
    s.text(vx + 12, vy + 24, 'struct vmspace（一份）', size=13, weight='bold', fill=P)
    s.text(vx + 12, vy + 46, 'refcount = 2，users = 2', size=11.5, mono=True)
    s.text(vx + 12, vy + 66, 'pagetable：同一棵页表', size=11.5)
    s.text(vx + 12, vy + 86, 'VMA 链表、brk 也是同一份', size=11.5)
    s.text(vx + 12, vy + 106, '一个线程 mmap，另一个立刻看得到', size=11, fill=GR)
    path(s, f'M{vx + 250},{vy + 60} H{796}', P, sw=1.6)
    # address space bar
    ax, ay, aw = 800, my + 62, 960
    segs = [('程序 .text/.data', 110, C['lgray'], GR), ('堆（sbrk）', 420, C['lorange'], O),
            ('……', 60, '#ffffff', GR), ('mmap 区：libc', 140, C['lgreen'], G), ('……', 60, '#ffffff', GR),
            ('主栈', 120, C['lblue'], B)]
    x = ax
    for lab, w, fill, col in segs:
        s.rect(x, ay, w, 54, fill=fill, stroke=col, rx=3, sw=1.2)
        s.text(x + w / 2, ay + 32, lab, size=11.5, anchor='middle', fill=col, weight='bold')
        x += w
    s.text(ax, ay - 8, '用户地址空间（低 → 高）', size=11.5, fill=GR)
    # zoom into the heap
    hx = ax + 110
    zy = ay + 100
    path(s, f'M{hx + 10},{ay + 54} L{hx + 10},{zy - 2}', O, sw=1.1, dash=True)
    path(s, f'M{hx + 410},{ay + 54} L{hx + 410},{zy - 2}', O, sw=1.1, dash=True)
    parts = [('别的 malloc', 70, '#ffffff', GR), ('start {fn, arg}', 90, C['lyel'], GOLD),
             ('线程栈 16 KB（malloc）', 250, C['lgreen'], G), ('', 0, '', '')]
    x = hx
    for lab, w, fill, col in parts:
        if w == 0:
            break
        s.rect(x, zy, w, 50, fill=fill, stroke=col, rx=3, sw=1.4)
        s.text(x + w / 2, zy + 30, lab, size=11.2, anchor='middle', fill=col, weight='bold')
        x += w
    sx = hx + 160 + 250
    s.line(sx, zy + 90, sx, zy + 54, col=G, sw=1.6)
    s.text(sx, zy + 106, 'sp = top（向下长）', size=11.2, anchor='middle', fill=G, weight='bold')
    s.text(hx + 165, zy + 72, '↑ 栈底：没有保护页，溢出会写坏左边的堆块', size=11, fill=R)
    s.text(hx + 440, zy + 22, 'start 由新线程 free（第 10 步）', size=11, fill=GOLD)
    s.text(hx + 440, zy + 40, '线程栈由 thread_join free（第 12 步）', size=11, fill=G)

    # ---------------------------------------------------------------- Linux
    ly = my + 350
    s.rect(30, ly, W - 60, 300, fill=C['lyel'], stroke=GOLD, rx=8)
    s.text(46, ly + 28, '和 Linux（glibc pthread_create + clone3）的区别', size=15, weight='bold', fill='#5a4100')
    cols = [(46, 220), (266, 690), (956, 790)]
    hdr = ('', 'xv6', 'Linux / glibc')
    rows = [
        ('线程栈', 'malloc 16 KB，来自 sbrk 堆', 'mmap 匿名映射，默认 8 MB（RLIMIT_STACK）；用过的栈缓存起来复用'),
        ('保护页', '没有', '栈底一页 mprotect(PROT_NONE)，溢出立刻 SIGSEGV'),
        ('TLS / 线程指针', '不支持，tls 参数被忽略', '栈区顶部放 TCB + TLS，CLONE_SETTLS 设 tpidr_el0'),
        ('创建的系统调用', 'SYS_clone(entry, arg, top)：内核直接跳到 entry', 'clone3：子线程从系统调用返回 0，由 glibc 的汇编跳到 start_routine'),
        ('join', 'tjoin 系统调用：内核扫 ZOMBIE，sleep(p->vm)', 'CLONE_CHILD_CLEARTID：线程退出时内核把 tid 清 0 并 futex_wake'),
        ('', '', 'pthread_join 在这个 tid 字上 futex_wait；不需要专门的 join 系统调用'),
        ('线程退出后', 'joiner 调 freeproc 回收 proc 槽', '内核自己回收 task；栈的内存由 glibc 回收'),
    ]
    for j, (cx, cw) in enumerate(cols):
        s.text(cx, ly + 56, hdr[j], size=12.5, weight='bold', fill='#5a4100')
    for i, row in enumerate(rows):
        yy = ly + 82 + i * 30
        for j, (cx, cw) in enumerate(cols):
            s.text(cx, yy, row[j], size=11.6, weight='bold' if j == 0 else 'normal', fill='#3b2d00')
    h = ly + 300 + 34
    s.text(30, h - 12, '源码：user/thread.c thread_create / thread_join；user/posix.c pthread_create；user/libc_syscall.c '
                       'thread_clone；kernel/core/sysproc.c sys_clone / sys_texit / sys_tjoin；kernel/core/proc.c '
                       'threadclone / do_clone / threadexit / threadjoin。', size=10.5, fill=GR)
    out = os.path.join(OUT, 'thread-create-flow.svg')
    s.save(out, h)
    txt = open(out).read().replace('<svg ', '<svg xml:space="preserve" ', 1)
    open(out, 'w').write(txt)


if __name__ == '__main__':
    main()
