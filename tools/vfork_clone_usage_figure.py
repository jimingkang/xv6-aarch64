#!/usr/bin/env python3
"""Draw doc/readme/images/vfork-clone-usage.svg: where vfork and clone are
used, each traced from the user program through the libc stub, the svc
registers and the kernel entry to the branches do_clone takes and what the
parent and child do afterwards.

Five columns: vfork + exec, clone(CLONE_VM | CLONE_VFORK) with its own
stack (posix_spawn style), clone with thread flags, the thread library's
thread_create / pthread_create (SYS_clone, threadclone), and clone sharing
only the descriptor table.  Below: why vfork cannot make a thread and what
clone needs to.

Run: python3 tools/vfork_clone_usage_figure.py
"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from epoll_comm_figure import (  # noqa: E402
    Svg, wrap, W, BLUE, BLUEF, YEL, YELF, GRAY, GRAYF, PUR, PURF, RED, GREEN)

OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'doc',
                   'readme', 'images', 'vfork-clone-usage.svg')
INK = '#24292f'
REDF = '#ffebe9'
GREENF = '#dafbe1'
TEAL, TEALF = '#0a7d8c', '#e0f5f7'
X0, CW, GAP = 116, 248, 6

COLS = [
    dict(c=RED, f=REDF, title='vfork + exec',
         who=['谁用：clonetest:213、mmaptest:162', '场景：shell、system、popen 起外部程序'],
         code=['pid = vfork();', 'if(pid == 0){', '  exec("/bin/echo", argv);',
               '  _exit(127);', '}', 'wait(&st);'],
         libc=['user/usys.S:34 vfork：', 'x0 = 0x4111，x1–x4 = 0', '（stack = 0：用父进程的栈）'],
         svc=['svc #0 · x7 = SYS_clone_flags', 'x0 = 0x4111 · x1 = 0'],
         entry=['sysproc.c:62 sys_clone_flags', '→ do_clone(flags, 0, 0, 0, 0, 0)'],
         kern=['stack == 0：只因 CLONE_VFORK 才允许', 'np->vm = 父 vm：不复制页表',
               'files_dup、fs_copy · tgid = 新 pid', 'trapframe 照抄，x0 = 0',
               ('父进程 sleep(&np->vfork_pending)', RED)],
         res=['子进程在父进程的栈上运行', '→ exec（exec.c:559）或 exit（:1592）',
              '→ vfork_done 叫醒父进程', '父进程 wait 回收']),
    dict(c=YEL, f=YELF, title='clone(CLONE_VM | CLONE_VFORK)',
         who=['谁用：clonetest:207', '场景：posix_spawn（新版 glibc 的做法）'],
         code=['pid = clone(child, stk_top,', '   CLONE_VM | CLONE_VFORK', '   | SIGCHLD, arg);',
               '// child：在小栈上', '//   exec 或 exit'],
         libc=['libc_syscall.c:172 clone()', '→ __clone（usys.S:15）：x9 = fn，', 'x10 = arg，参数排成 Linux 顺序'],
         svc=['svc #0 · x7 = SYS_clone_flags', 'x0 = flags · x1 = stk_top'],
         entry=['sysproc.c:62 sys_clone_flags', '→ do_clone(flags, stk_top, …)'],
         kern=['np->vm = 父 vm：不复制页表', 'sp = stk_top：子进程有自己的栈',
               'files_dup、fs_copy · tgid = 新 pid', 'x0 = 0 → __clone 里 blr fn',
               ('父进程 sleep(&np->vfork_pending)', RED)],
         res=['子进程在自己的栈上运行：不会弄坏', '父进程的栈帧，比裸 vfork 安全',
              'exec / exit → vfork_done 叫醒父进程', '父进程 wait 回收']),
    dict(c=GREEN, f=GREENF, title='clone：线程的 flags',
         who=['谁用：clonetest 的 CLONE_VM 组合', '场景：自己写线程库（glibc pthread）'],
         code=['tid = clone(fn, stk_top,', '  CLONE_VM | CLONE_FS', '  | CLONE_FILES | CLONE_SIGHAND',
               '  | CLONE_THREAD, arg);', '// 回收：tjoin(tid)'],
         libc=['libc_syscall.c:172 clone()', '→ __clone（usys.S:15）', '栈由调用者 malloc / mmap'],
         svc=['svc #0 · x7 = SYS_clone_flags', 'x0 = flags · x1 = stk_top'],
         entry=['sysproc.c:62 sys_clone_flags', '→ do_clone(flags, stk_top, …)'],
         kern=['检查 THREAD ⇒ SIGHAND ⇒ VM', 'CLONE_VM 必须给 stack（≠ 0）',
               '共享 vm、files、fs：只加引用计数', 'is_thread = 1，tgid = 父 tgid',
               ('父进程不等，立即返回 tid', GREEN)],
         res=['与父进程并行运行', 'fn 返回 → __clone 调 SYS_exit',
              '→ exit 看到 is_thread → threadexit', 'tjoin 回收（wait 跳过线程）']),
    dict(c=TEAL, f=TEALF, title='thread_create / pthread_create',
         who=['谁用：camserver:761、threadtest、', 'posixtest:111；场景：本仓库的线程'],
         code=['thread_create(&t, worker, arg);', '/* 与 worker 并行 */',
               'thread_join(&t, &st);', '// pthread_create / join', '// 走同一条路'],
         libc=['thread.c:23：malloc 栈 + 启动记录', '→ libc_syscall.c:164', 'thread_clone(thread_boot, start, top)'],
         svc=['svc #0 · x7 = SYS_clone', 'x0 = entry · x1 = arg · x2 = top'],
         entry=['sysproc.c:48 sys_clone', '→ threadclone（proc.c:1478）', '→ do_clone(固定的线程 flags, …)'],
         kern=['flags 写死在内核：固定线程 ABI', 'fault_in_user_range：栈顶先分配',
               'elr = thread_boot，x0 = start', 'sp = top · 共享 vm、files、fs', 'is_thread = 1，tgid = 父 tgid',
               ('父进程不等，立即返回 tid', GREEN)],
         res=['thread_boot → fn(arg) → texit(0)', '→ threadexit：users--，放引用',
              'thread_join → tjoin 回收，free 栈', '']),
    dict(c=PUR, f=PURF, title='clone：只共享 fd 表',
         who=['谁用：clonetest:130–165', '场景：共享 fd 表或 cwd，内存各自一份'],
         code=['pid = clone(fn, stk_top,', '   CLONE_FILES | SIGCHLD, arg);', '// 或 CLONE_FS：共享 cwd',
               'waitpid(pid, &st, 0);'],
         libc=['libc_syscall.c:172 clone()', '→ __clone（usys.S:15）', ''],
         svc=['svc #0 · x7 = SYS_clone_flags', 'x0 = flags · x1 = stk_top'],
         entry=['sysproc.c:62 sys_clone_flags', '→ do_clone(flags, stk_top, …)'],
         kern=['不带 VM：uvmcopy（COW）+ dup_mmap', 'CLONE_FILES：files_get 共享',
               '没带 FS：fs_copy', 'sp = stk_top · tgid = 新 pid',
               ('父进程不等，立即返回 pid', GREEN)],
         res=['一个独立进程，内存 COW 分开', '子进程 close(fd)，父进程的也关了',
              'exit → 父进程 wait 回收', '']),
]

ROWS = [('场景', 'who', 64), ('用户程序', 'code', 118), ('libc / 桩', 'libc', 78),
        ('svc', 'svc', 58), ('内核入口', 'entry', 76), ('do_clone', 'kern', 118),
        ('之后', 'res', 92)]


def cell(s, x, y, w, h, c, f, items, mono=False, size=11):
    s.rect(x, y, w, h, f, c, sw=1.5, rx=5)
    yy = y + 18
    for t in items:
        col = INK
        if isinstance(t, tuple):
            t, col = t
        if not t:
            continue
        if mono:
            ind = len(t) - len(t.lstrip(' '))
            s.text(x + 10 + ind * size * 0.6, yy, t.lstrip(' ').replace(' ', '\u00a0'),
                   size=size, mono=True, fill=GRAY if t.lstrip().startswith(('//', '/*')) else INK)
            yy += 17
        else:
            for ln in wrap(t, size, w - 18):
                s.text(x + 9, yy, ln, size=size, fill=col, bold=col in (RED, GREEN))
                yy += 16


def figure():
    s = Svg()
    s.text(W / 2, 32, 'vfork 与 clone 用在哪里：从用户程序到 svc 到内核函数', size=20, bold=True,
           anchor='middle')
    s.text(W / 2, 54, '五种用法最后都进 do_clone（kernel/core/proc.c:1222），区别只在 flags、'
           'stack 和 entry；只有 clone 带 CLONE_VM 并给栈时，才是能并行运行的线程',
           size=12.5, fill=GRAY, anchor='middle')
    # group bars
    gy = 72
    groups = [(0, 2, RED, 'vfork 一类：父进程睡到子进程 exec / exit'),
              (2, 4, GREEN, '线程：共享地址空间，与父进程并行'),
              (4, 5, PUR, '部分共享')]
    for a, b, c, t in groups:
        xa = X0 + a * (CW + GAP)
        xb = X0 + b * (CW + GAP) - GAP
        s.rect(xa, gy, xb - xa, 26, c, c, rx=5)
        s.text((xa + xb) / 2, gy + 18, t, size=12.5, bold=True, fill='#fff', anchor='middle')
    # column titles
    ty = gy + 34
    for k, col in enumerate(COLS):
        x = X0 + k * (CW + GAP)
        s.rect(x, ty, CW, 32, col['f'], col['c'], sw=2, rx=6)
        s.text(x + CW / 2, ty + 21, col['title'], size=12, bold=True, fill=col['c'],
               anchor='middle', mono=True)
    y = ty + 44
    for label, key, h in ROWS:
        s.rect(30, y, 78, h, GRAYF, '#d0d7de', rx=5)
        s.text(69, y + h / 2 + 5, label, size=12, bold=True, anchor='middle', fill=GRAY)
        for k, col in enumerate(COLS):
            x = X0 + k * (CW + GAP)
            fill = '#fff' if key not in ('kern',) else col['f']
            if key == 'svc':
                fill = GRAYF
            cell(s, x, y, CW, h, col['c'], fill, col[key], mono=key == 'code')
            if key != 'res':
                s.line(x + CW / 2, y + h, x + CW / 2, y + h + 15, col['c'],
                       {RED: 'ar', YEL: 'ay', GREEN: 'ag', TEAL: 'ab', PUR: 'ap'}[col['c']],
                       sw=1.6)
        y += h + 16
    # the two shared kernel entries
    y += 4
    w2 = (1384 - 30 - 10) / 2
    boxes = [
        ('vfork 不能用来建线程', RED, [
            '父进程睡到子进程 exec 或 exit（proc.c:1417）：两个执行流从不同时运行。',
            '子进程在父进程的栈上运行：父进程醒来之前，不能有第二个执行流用这个栈。',
            '没有 CLONE_THREAD：tgid 是新的，它是一个进程；wait 回收它，不是 tjoin。',
            'exec 之后子进程换上自己的页表，和父进程彻底分开。']),
        ('clone 建线程需要什么', GREEN, [
            '至少 CLONE_VM；内核要求 CLONE_THREAD ⇒ CLONE_SIGHAND ⇒ CLONE_VM（:1234）。',
            '必须给一个独立的栈：CLONE_VM 而不是 VFORK 时 stack == 0 会被拒绝（:1242）。',
            '加 CLONE_THREAD 才进同一个线程组：wait 跳过它，要用 tjoin 回收。',
            '内核不支持 TLS 和 CLONE_CHILD_CLEARTID：平时用 thread_create / pthread_create。']),
    ]
    for k, (t, c, ls) in enumerate(boxes):
        x = 30 + k * (w2 + 10)
        s.rect(x, y, w2, 128, '#fff', c, sw=2, rx=8)
        s.text(x + 14, y + 24, t, size=14, bold=True, fill=c)
        for j, l in enumerate(ls):
            s.text(x + 16, y + 48 + j * 20, '• ' + l, size=11.5)
    y += 128
    s.text(W / 2, y + 28, 'SYS_clone_flags（Linux arm64 参数顺序 flags, stack, ptid, tls, ctid）与 SYS_clone'
           '（固定线程 ABI entry, arg, stack）是两个系统调用号 · 生成：tools/vfork_clone_usage_figure.py',
           size=11, fill=GRAY, anchor='middle')
    return s.render(int(y + 48))


if __name__ == '__main__':
    with open(OUT, 'w') as f:
        f.write(figure())
    print(OUT)
