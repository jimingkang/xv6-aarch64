#!/usr/bin/env python3
"""Draw doc/readme/images/fork-vfork-thread.svg: fork, vfork and thread
creation as three settings of one function, do_clone() (kernel/core/proc.c).

Top: the four entries (fork, vfork, thread_create/pthread_create, Linux
clone) and the flags each passes, into do_clone's eight steps.
Middle: for fork, vfork and a thread, which of the address space,
descriptor table, cwd and user stack the child shares (one wide box) or
copies (two boxes), and a timeline of parent and child.
Bottom: how a thread and a whole thread group end.

Run: python3 tools/clone_figure.py
"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from epoll_comm_figure import (  # noqa: E402
    Svg, W, BLUE, BLUEF, YEL, YELF, GRAY, GRAYF, PUR, PURF, RED, GREEN)

OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'doc',
                   'readme', 'images', 'fork-vfork-thread.svg')
INK = '#24292f'
REDF = '#ffebe9'
GREENF = '#dafbe1'
TEAL, TEALF = '#0a7d8c', '#e0f5f7'


def lines(s, x, y, ls, size=11.5, step=18):
    for i, t in enumerate(ls):
        col, bold = INK, False
        if isinstance(t, tuple):
            t, col = t[0], t[1]
            bold = len(t) and col in (RED, GREEN)
        s.text(x, y + i * step, t, size=size, fill=col, bold=bold)
    return y + len(ls) * step


def entries(s, y):
    s.text(40, y, '一、四个入口，一个 do_clone（kernel/core/proc.c:1222，仿 Linux copy_process）',
           size=16, bold=True)
    ey = y + 16
    ents = [
        ('fork()', BLUE, BLUEF, ['SYS_fork → fork()（proc.c:1468）'],
         'SIGCHLD'),
        ('vfork()', RED, REDF, ['usys.S：mov x0, #0x4111', '→ SYS_clone_flags'],
         'CLONE_VM | CLONE_VFORK | SIGCHLD'),
        ('thread_create / pthread_create', GREEN, GREENF,
         ['malloc 栈 → thread_clone(entry, arg, top)', '→ SYS_clone → threadclone（:1478）'],
         'VM | FS | FILES | SIGHAND | THREAD'),
        ('clone(fn, stack, flags, arg, …)', PUR, PURF,
         ['posix.c → __clone → SYS_clone_flags', '子进程：blr fn → exit(fn(arg))'],
         '由调用者自己组合'),
    ]
    w, g = 318, 12
    for k, (t, c, f, ls, fl) in enumerate(ents):
        x = 45 + k * (w + g)
        s.rect(x, ey, w, 112, f, c, sw=2, rx=7)
        s.text(x + 12, ey + 22, t, size=13, bold=True, fill=c, mono=True)
        lines(s, x + 12, ey + 42, ls)
        s.rect(x + 8, ey + 80, w - 16, 24, '#fff', c, rx=4)
        s.text(x + w / 2, ey + 96, fl, size=11, fill=c, bold=True, anchor='middle',
               mono=True)
        s.line(x + w / 2, ey + 112, x + w / 2, ey + 146, c,
               {BLUE: 'ab', RED: 'ar', GREEN: 'ag', PUR: 'ap'}[c], sw=2)
    # do_clone
    dy = ey + 148
    s.rect(45, dy, 1310, 214, YELF, YEL, sw=2.5, rx=8)
    s.text(60, dy + 24, 'do_clone(flags, stack, ptid, ctid, entry, arg)：每个子任务都有自己的 proc 槽、'
           'pid、内核栈、trapframe；flags 只决定共享什么、复制什么', size=13.5, bold=True,
           fill=YEL)
    steps = [
        ('检查 flags', 'THREAD ⇒ SIGHAND ⇒ VM；CLONE_VM 而不是 VFORK 时 stack 不能为 0'),
        ('fd 表、cwd', 'FILES：files_get 共享 ／ files_dup 复制；FS：fs_get ／ fs_copy'),
        ('allocproc()', '新 proc 槽、pid、内核栈、trapframe、context'),
        ('地址空间', 'VM：np->vm = vm，refcount++、users++ ／ 否则 uvmcopy（COW）+ dup_mmap + flush_tlb'),
        ('线程组', 'THREAD：is_thread = 1，tgid = 父 tgid ／ 否则 tgid = 自己的 pid'),
        ('用户态起点', '复制 trapframe；entry：elr = entry，x0 = arg ／ 否则 x0 = 0；stack：sp = stack'),
        ('调度属性', '继承 policy、rt_priority、nice、cpumask → make_runnable(np)'),
        ('VFORK', '父进程 sleep(&np->vfork_pending) 直到子进程 exec / exit 调 vfork_done'),
    ]
    for k, (a, b) in enumerate(steps):
        col, row = k // 4, k % 4
        x = 60 + col * 650
        yy = dy + 54 + row * 40
        s.add(f'<circle cx="{x + 10}" cy="{yy - 4}" r="10" fill="{YEL}"/>')
        s.text(x + 10, yy, str(k + 1), size=11, fill='#fff', bold=True, anchor='middle')
        s.text(x + 28, yy, a, size=12, bold=True)
        s.text(x + 28, yy + 18, b, size=11.5, fill=INK)
    return dy + 214


def column(s, x, y, w, title, c, f, rows, lanes, notes):
    h = 660
    s.rect(x, y, w, h, '#fff', c, sw=2, rx=8)
    s.rect(x, y, w, 36, f, c, sw=2, rx=8)
    s.text(x + 14, y + 24, title, size=14, bold=True, fill=c)
    lx, rx_, sw_ = x + 14, x + w / 2 + 6, w / 2 - 20
    s.text(lx + sw_ / 2, y + 58, '父', size=12, bold=True, anchor='middle', fill=GRAY)
    s.text(rx_ + sw_ / 2, y + 58, '子', size=12, bold=True, anchor='middle', fill=GRAY)
    # own proc rows
    for xx, t in ((lx, '父 proc（pid 5）'), (rx_, '子 proc（pid 6）')):
        s.rect(xx, y + 68, sw_, 48, BLUEF, BLUE, sw=1.5, rx=5)
        s.text(xx + sw_ / 2, y + 87, t, size=11.5, bold=True, anchor='middle')
        s.text(xx + sw_ / 2, y + 105, '内核栈 · trapframe · context', size=10.5,
               fill=GRAY, anchor='middle')
    s.text(x + w / 2, y + 132, '↑ 总是各有一份 ↑', size=10.5, fill=GRAY, anchor='middle')
    yy = y + 142
    for label, kind, a, b, col in rows:
        s.text(x + 14, yy + 14, label, size=11.5, bold=True, fill=GRAY)
        by = yy + 20
        if kind == 'share':
            s.rect(lx, by, w - 28, 44, TEALF, col, sw=2, rx=5)
            s.text(x + w / 2, by + 19, a, size=11.5, bold=True, anchor='middle', fill=col)
            s.text(x + w / 2, by + 36, b, size=10.5, anchor='middle', fill=GRAY)
        else:
            for xx, (t1, t2) in ((lx, a), (rx_, b)):
                s.rect(xx, by, sw_, 44, '#fff', col, sw=1.5, rx=5)
                s.text(xx + sw_ / 2, by + 19, t1, size=11.5, bold=True, anchor='middle',
                       fill=col)
                s.text(xx + sw_ / 2, by + 36, t2, size=10.5, anchor='middle', fill=GRAY)
        yy = by + 54
    # timeline
    ty = yy + 10
    s.text(x + 14, ty + 4, '时间线', size=11.5, bold=True, fill=GRAY)
    l0, l1 = x + 50, x + w - 16
    ys = {'P': ty + 30, 'C': ty + 76}
    s.text(x + 18, ys['P'] + 4, '父', size=11.5, bold=True)
    s.text(x + 18, ys['C'] + 4, '子', size=11.5, bold=True)
    for who, a, b, col, dash, lab in lanes['seg']:
        xa, xb = l0 + a * (l1 - l0), l0 + b * (l1 - l0)
        s.line(xa, ys[who], xb, ys[who], col, None, sw=5 if not dash else 3,
               dash='6 4' if dash else None)
        if lab:
            s.text((xa + xb) / 2, ys[who] - 8, lab, size=10.5, fill=col, anchor='middle')
    for who, a, lab, col, below in lanes['mark']:
        xa = l0 + a * (l1 - l0)
        s.line(xa, ys[who] - 7, xa, ys[who] + 7, col, None, sw=2)
        s.text(xa, ys[who] + (20 if below else -10), lab, size=10.5, fill=col,
               anchor='middle', bold=True)
    for a, frm, to, col, lab in lanes['arrow']:
        xa = l0 + a * (l1 - l0)
        y1, y2 = ys[frm], ys[to]
        y2 += -9 if y2 > y1 else 9
        s.line(xa, y1 + (6 if y2 > y1 else -6), xa, y2, col,
               {RED: 'ar', GREEN: 'ag', BLUE: 'ab', GRAY: 'agr'}[col], sw=1.6)
        if lab:
            s.text(xa + 6, (y1 + y2) / 2 + 4, lab, size=10.5, fill=col)
    lines(s, x + 14, ty + 128, notes, size=11.5, step=18)


def columns(s, y):
    s.text(40, y, '二、共享还是复制：一个宽框 = 父子共用同一个对象；两个框 = 各有一份', size=16,
           bold=True)
    y += 14
    w, g = 430, 10
    xs = [45 + k * (w + g) for k in range(3)]
    column(s, xs[0], y, w, 'fork：复制一切，内存写时复制', BLUE, BLUEF, [
        ('地址空间 vm', 'copy', ('vm A · 页表 A', 'mmap_lock + vm->lock'),
         ('vm B · 页表 B', 'uvmcopy + dup_mmap'), BLUE),
        ('fd 表 files', 'copy', ('files A', ''), ('files B', 'files_dup'), PUR),
        ('cwd fs', 'copy', ('fs A', ''), ('fs B', 'fs_copy'), PUR),
        ('用户栈', 'copy', ('栈（RO + COW）', '同一物理页，先写先复制'),
         ('栈（RO + COW）', 'cow_break 时各得一份'), GRAY),
    ], {
        'seg': [('P', 0, 1, BLUE, False, ''), ('C', 0.12, 0.72, GREEN, False, '')],
        'mark': [('P', 0.12, 'fork 返回 pid', BLUE, False),
                 ('C', 0.12, 'x0 = 0', GREEN, True), ('C', 0.72, 'exit', GREEN, True),
                 ('P', 0.86, 'wait 回收', BLUE, False)],
        'arrow': [(0.12, 'P', 'C', GRAY, ''), (0.75, 'C', 'P', GRAY, 'SIGCHLD')],
    }, [
        '父子各有一张页表；可写私有页两边都改成',
        '只读 + COW，count++，谁先写谁复制。',
        ('创建开销：走页表、改 PTE、复制 VMA、刷 TLB。', GRAY),
        ('tgid = 自己的 pid：一个新进程。', GRAY),
    ])
    column(s, xs[1], y, w, 'vfork：借父进程的内存和栈，父进程睡着', RED, REDF, [
        ('地址空间 vm', 'share', '同一个 vm A（借用）', 'refcount 2 · users 2 · 不复制页表', RED),
        ('fd 表 files', 'copy', ('files A', ''), ('files B', 'files_dup'), PUR),
        ('cwd fs', 'copy', ('fs A', ''), ('fs B', 'fs_copy'), PUR),
        ('用户栈', 'share', '父进程的栈：子进程直接在上面运行',
         'stack = 0：只有 CLONE_VFORK 允许', RED),
    ], {
        'seg': [('P', 0, 0.12, BLUE, False, ''),
                ('P', 0.12, 0.62, RED, True, 'sleep(&vfork_pending)'),
                ('P', 0.62, 1, BLUE, False, ''),
                ('C', 0.12, 0.62, RED, False, '在父进程栈上跑'),
                ('C', 0.62, 1, GREEN, False, '')],
        'mark': [('P', 0.12, 'vfork', RED, False), ('C', 0.62, 'exec（新映像）', GREEN, True)],
        'arrow': [(0.12, 'P', 'C', GRAY, ''), (0.62, 'C', 'P', GREEN, 'vfork_done')],
    }, [
        '子进程会写父进程的栈，所以父进程必须睡；',
        'exec 换上新页表（exec.c:559）或 exit',
        '（proc.c:1592）时 vfork_done 叫醒它。',
        ('用途：马上 exec，连 COW 都省掉。', GRAY),
    ])
    column(s, xs[2], y, w, '线程：共享内存、fd、cwd，只有自己的栈', GREEN, GREENF, [
        ('地址空间 vm', 'share', '同一个 vm A', 'refcount 2 · users 2', GREEN),
        ('fd 表 files', 'share', '同一个 files（CLONE_FILES）', 'files_get：ref 2', GREEN),
        ('cwd fs', 'share', '同一个 fs（CLONE_FS）', 'fs_get：ref 2', GREEN),
        ('用户栈', 'copy', ('主线程的栈', ''), ('malloc 的线程栈', '在进程的堆里；sp = top'),
         GREEN),
    ], {
        'seg': [('P', 0, 1, BLUE, False, ''), ('C', 0.12, 0.66, GREEN, False, 'fn(arg)')],
        'mark': [('P', 0.12, 'thread_create', BLUE, False),
                 ('C', 0.12, 'entry(arg)', GREEN, True), ('C', 0.66, 'texit', GREEN, True),
                 ('P', 0.84, 'tjoin', BLUE, False)],
        'arrow': [(0.12, 'P', 'C', GRAY, ''), (0.69, 'C', 'P', GRAY, '')],
    }, [
        'elr = thread_boot，x0 = arg；栈顶先',
        'fault_in_user_range 实际分配（:1264）。',
        ('is_thread = 1，tgid = 父 tgid：同一个线程组。', GRAY),
        ('创建开销：几乎只有 allocproc。', GRAY),
    ])
    return y + 660


def ending(s, y):
    s.text(40, y, '三、线程和线程组怎样结束', size=16, bold=True)
    y += 14
    boxes = [
        ('一个线程退出：texit → threadexit（proc.c:1488）', GREEN, [
            'vfork_done → vmspace_leave（users--）',
            '→ fdput_all、files_put、fs_put：只减自己的引用，',
            '   最后一个共享者才真正关文件、放 cwd',
            '→ 变成僵尸，由 tjoin / pthread_join 回收（wait 跳过 is_thread）']),
        ('整个进程退出：线程组主任务调 exit（:1581）', RED, [
            '给组内每个线程 killed = 1，睡着的 make_runnable',
            '→ sleep(p->vm, &wait_lock) 等它们全部结束，freeproc 收槽',
            '→ vmspace_leave：写回 MAP_SHARED 脏页 → fdput_all',
            '→ 自己变僵尸，父进程 wait 回收']),
        ('身份与限制', PUR, [
            '每个任务一个 pid（gettid 返回它）；tgid 串起线程组',
            'vm：refcount = 拿着页表的任务（含僵尸），users = 在上面跑的',
            'exec 共享 vm 时要求 thread_group_alone（exec.c:344），否则失败',
            ('kthread_create（:971）不经 do_clone：只 allocproc，无用户空间', GRAY)]),
    ]
    w, g = 430, 10
    for k, (t, c, ls) in enumerate(boxes):
        x = 45 + k * (w + g)
        s.rect(x, y, w, 120, '#fff', c, sw=2, rx=8)
        s.text(x + 12, y + 24, t, size=12.5, bold=True, fill=c)
        lines(s, x + 12, y + 46, ls, size=11.2, step=18)
    return y + 120


def figure():
    s = Svg()
    s.text(W / 2, 32, 'fork、vfork、线程创建：同一个 do_clone，flags 决定共享什么', size=20,
           bold=True, anchor='middle')
    s.text(W / 2, 54, 'CLONE_VM 共享地址空间 · CLONE_FILES 共享 fd 表 · CLONE_FS 共享 cwd · '
           'CLONE_THREAD 进同一个线程组 · CLONE_VFORK 父进程等子进程 exec / exit',
           size=12.5, fill=GRAY, anchor='middle')
    y = entries(s, 90)
    y = columns(s, y + 44)
    y = ending(s, y + 40)
    s.text(W / 2, y + 30, '源码：kernel/core/proc.c（do_clone :1222，fork :1468，threadclone :1478，'
           'vfork_done :1434，exit :1581）· kernel/core/sysproc.c · user/usys.S · user/thread.c · '
           'user/posix.c · 生成：tools/clone_figure.py', size=11, fill=GRAY, anchor='middle')
    return s.render(int(y + 50))


if __name__ == '__main__':
    with open(OUT, 'w') as f:
        f.write(figure())
    print(OUT)
