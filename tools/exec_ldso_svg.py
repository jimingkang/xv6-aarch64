#!/usr/bin/env python3
"""fork -> exec -> ld-xv6.so -> main for a dynamic (PIE) user program, with
/bin/ls as the example: what the kernel maps, the initial stack and auxv it
hands over, what the user-space interpreter loads and relocates, and how a
libc call goes through PLT/GOT afterwards.

  python3 tools/exec_ldso_svg.py  ->  doc/readme/images/fork-exec-ldso.svg

Addresses are from `aarch64-elf-readelf -lrd user/_ls user/ld-xv6.so
user/libc.so` of the current build; code references are kernel/core/proc.c,
kernel/fs/exec.c, user/ldso.c and the Makefile.
"""
import os, sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from rpi3_sdio_wifi_svg import Svg, C  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, 'doc/readme/images')
W = 1500


def mono(s):
    return s[:1].isascii() and s[:1] not in '·→'


def stage(s, x, y, w, h, title, sub, col, fill, lines, note):
    s.rect(x, y, w, h, fill=fill, stroke=col, sw=1.8, rx=10, op=0.6)
    s.rect(x, y, w, 34, fill=col, stroke=col, rx=10)
    s.rect(x, y + 20, w, 14, fill=col, stroke=col, rx=0)
    s.text(x + 12, y + 23, title, size=14.5, fill='#fff', weight='bold')
    s.text(x + w - 10, y + 23, sub, size=11, fill='#fff', anchor='end', mono=True)
    yy = y + 56
    for ln in lines:
        if isinstance(ln, tuple):
            n, t = ln
            s.o(f'<circle cx="{x + 20}" cy="{yy - 4}" r="8" fill="{col}"/>')
            s.text(x + 20, yy, str(n), size=10, fill='#fff', anchor='middle', weight='bold')
            s.text(x + 34, yy, t, size=11.5, mono=mono(t))
        else:
            s.text(x + 34, yy, ln, size=11, fill=C['gray'], mono=mono(ln.strip()))
        yy += 19
    s.rect(x + 10, y + h - 44, w - 20, 34, fill='#fff', stroke=col, rx=6, dash=True)
    s.text(x + w / 2, y + h - 22, note, size=11.5, fill=col, anchor='middle', weight='bold')


def main():
    s = Svg(W)
    s.text(20, 32, 'fork → exec → ld-xv6.so → main：动态程序 /bin/ls 是怎样跑起来的', size=19, weight='bold', fill='#111')
    s.text(20, 54, '内核只映射主程序和解释器、把信息放进 auxv；打开 libc、查符号、填 GOT 全在用户态的 ld.so 里做（与 Linux 同样分工）。'
           '地址取自当前构建的 readelf。', size=12, fill=C['gray'])

    Y, H, CW, GAP = 72, 300, 350, 20
    xs = [20 + i * (CW + GAP) for i in range(4)]
    stage(s, xs[0], Y, CW, H, '① fork（sh 进程）', 'proc.c:1408', C['blue'], C['lblue'], [
        (1, 'do_clone(SIGCHLD)，不带 CLONE_VM'),
        (2, 'uvmcopy：父子映射同一批物理页'),
        '   可写页两边都改成 PTE_RO | PTE_COW',
        '   谁先写谁复制那一页',
        (3, 'dup_mmap：mmap 区一起继承'),
        '   sh 已重定位好的 libc 也在里面',
        (4, '子进程 trapframe->x0 = 0'),
        '   fork 在子进程返回 0',
        (5, '子进程 exec("/bin/ls", argv)'),
    ], 'fork 不加载任何东西')
    stage(s, xs[1], Y, CW, H, '② exec（内核，EL1）', 'fs/exec.c:217', C['teal'], C['lteal'], [
        (1, '读 ELF 头：AArch64，ET_DYN → 动态'),
        (2, 'readinterp：PT_INTERP 段'),
        '   = "/lib/ld-xv6.so"',
        (3, 'uvmcreate 新页表'),
        (4, 'loadimage(ls, base 0)'),
        '   uvmalloc 清零 + loadseg 拷文件内容',
        (5, 'loadimage(ld.so, base 0x2000)'),
        (6, '保护页 + 4 页栈；压 argv/envp/auxv'),
        (7, 'exit_mmap 卸掉旧 libc，换页表'),
        (8, 'elr = 0x2000+0x784 = ldso_start'),
        '   x0 = argc，x1 = sp，spsr = 0 → EL0',
    ], '不打开 libc、不查符号、不重定位')
    stage(s, xs[2], Y, CW, H, '③ ld-xv6.so（EL0）', 'user/ldso.c', C['purple'], C['lpur'], [
        (1, 'auxv = argv + argc + 2'),
        '   取 PHDR / PHNUM / ENTRY',
        (2, 'main_image：PT_DYNAMIC → parse_dynamic'),
        (3, 'DT_NEEDED 只能有一个：libc.so'),
        (4, 'open("/lib/libc.so")'),
        '   mmap 0xb000 RWX，pread 两个 LOAD',
        (5, 'relocate(libc)：74 个 JUMP_SLOT'),
        (6, 'relocate(ls)：13 个 JUMP_SLOT → GOT'),
        (7, '打印 relocated libc.so in user space'),
        (8, 'entry(argc, argv)，返回后 exit'),
    ], '自身无重定位项，不用 libc，只走 raw syscall')
    stage(s, xs[3], Y, CW, H, '④ ls 的 main（EL0）', '-e main，无 crt0', C['green'], C['lgreen'], [
        (1, 'main(argc, argv)'),
        (2, 'printf(...) 编译成 bl printf@plt'),
        (3, 'PLT 桩：adrp/ldr x17, GOT[0x1a48]'),
        '   br x17',
        (4, 'GOT 已被 ③-6 填好'),
        '   直接跳进 libc 的 printf',
        (5, 'libc write() → svc → 内核'),
        (6, 'main 返回 → ld.so xexit(status)'),
        '',
        '立即绑定：没有 _dl_runtime_resolve',
    ], '之后的库调用：PLT → GOT → libc')
    for i in range(3):
        s.line(xs[i] + CW + 2, Y + H / 2, xs[i + 1] - 2, Y + H / 2, col='#333', sw=2.2)

    # ------------------------------------------------- address space (left)
    y0 = Y + H + 30
    s.text(20, y0 + 16, 'exec 之后 / ld.so 之后的 ls 地址空间', size=14, weight='bold', fill='#111')
    K, L = C['teal'], C['purple']
    regs = [
        ('0x0000', 'ls 代码 .text .plt', 'R E', 46, K, '#fff', 'exec'),
        ('0x1900', 'ls 数据 .dynamic .got', 'RW', 46, K, C['lyel'], 'exec 放 · ld.so 填 GOT'),
        ('0x2000', 'ld-xv6.so', '0x1da8', 46, K, '#fff', 'exec'),
        ('0x4000', '保护页（清 PTE_U）', '', 26, '#999', C['lgray'], ''),
        ('0x5000', '用户栈 4 页', '↑ sp', 50, K, '#fff', 'exec 压 argv/auxv'),
        ('0x9000', 'brk 堆起点（sz）', '', 26, '#999', '#fff', 'malloc / sbrk'),
        (None, '', '', 30, None, None, ''),
        ('0x3fefff5000', 'libc.so（0xb000）', 'RWX', 50, L, C['lpur'], 'ld.so mmap + pread'),
        ('0x3ff0000000', 'MMAP_TOP（mmap 自顶向下分配）', '', 0, None, None, ''),
    ]
    yy = y0 + 32
    bx, bw = 112, 200
    for a, name, perm, h, col, fill, who in regs:
        if a is None:
            s.o(f'<path d="M{bx},{yy + 8} l20,8 l-20,8 M{bx + bw},{yy + 8} l-20,8 l20,8" fill="none" stroke="#999"/>')
            s.text(bx + bw / 2, yy + 20, '⋯ 约 256 GiB 空洞 ⋯', size=11, fill=C['gray'], anchor='middle')
            yy += h
            continue
        s.text(bx - 8, yy + 5, a, size=10.5, mono=True, anchor='end', fill='#333')
        if h == 0:
            s.line(bx, yy, bx + bw, yy, col='#999', arrow=False)
            s.text(bx + 6, yy + 16, name, size=10.5, fill=C['gray'])
            continue
        s.rect(bx, yy, bw, h, fill=fill, stroke=col, sw=1.4, rx=0)
        s.text(bx + 8, yy + h / 2 + 4, name, size=11.5, weight='bold', fill='#222')
        if perm:
            s.text(bx + bw - 6, yy + h / 2 + 4, perm, size=10.5, mono=perm[0].isascii(), anchor='end', fill=C['gray'])
        if who:
            s.text(bx + bw + 8, yy + h / 2 + 4, who, size=10.5, fill=col)
        yy += h
    s.text(20, yy + 34, '全部页 PTE_U、可读写可执行：exec 不分段设权限，ld.so 也还没有 mprotect。',
           size=11, fill=C['red'])
    s.text(20, yy + 52, '主程序基址固定为 0，没有 ASLR。', size=11, fill=C['red'])
    bottom_left = yy + 60

    # ------------------------------------------------- initial stack (middle)
    mx = 500
    s.text(mx, y0 + 16, 'exec 交给 ld.so 的初始栈（x1 = sp）', size=14, weight='bold', fill='#111')
    rows = [
        ('sp →', 'argv[0]', '→ "ls"（栈顶的字符串区）', False),
        ('', 'argv[1]', 'NULL', False),
        ('', 'envp[0]', 'NULL（没有环境变量）', False),
        ('', 'AT_PHDR    3', '0x40     ls 的程序头', True),
        ('', 'AT_PHENT   4', '56', True),
        ('', 'AT_PHNUM   5', '5', True),
        ('', 'AT_PAGESZ  6', '4096', False),
        ('', 'AT_BASE    7', '0x2000   ld.so 基址', False),
        ('', 'AT_ENTRY   9', '0x5a8    ls 的 main', True),
        ('', 'AT_NULL    0', '0', False),
    ]
    yy = y0 + 32
    for lab, k, v, used in rows:
        s.text(mx + 36, yy + 17, lab, size=11, anchor='end', fill=C['red'], weight='bold', mono=True)
        s.rect(mx + 42, yy, 120, 24, fill=C['lpur'] if used else '#fff', stroke='#888', rx=0)
        s.text(mx + 50, yy + 16, k, size=11, mono=True)
        s.rect(mx + 162, yy, 270, 24, fill=C['lpur'] if used else '#fff', stroke='#888', rx=0)
        s.text(mx + 170, yy + 16, v, size=11, mono=mono(v))
        yy += 24
    s.text(mx + 42, yy + 20, '高地址 0x9000：字符串 "ls\\0"，16 字节对齐', size=11, fill=C['gray'])
    s.rect(mx + 42, yy + 32, 14, 12, fill=C['lpur'], stroke='#888', rx=0)
    s.text(mx + 62, yy + 42, 'ld.so 真正用到的项', size=11, fill=C['purple'])
    s.text(mx + 42, yy + 64, 'ldso_start(argc, argv)：auxv 从 argv + argc + 2 开始', size=11, mono=False)
    s.text(mx + 42, yy + 82, '（跳过 argv 末尾的 NULL 和 envp 的 NULL）', size=11, fill=C['gray'])
    bottom_mid = yy + 90

    # ------------------------------------------------- PLT/GOT (right)
    rx0 = 980
    s.text(rx0, y0 + 16, '一次库调用：printf 怎样绑定到 libc', size=14, weight='bold', fill='#111')
    bxs = [
        (y0 + 36, 'ls .text', 'bl printf@plt', C['green']),
        (y0 + 108, 'ls .plt（只读代码）', 'adrp x16, 0x1000\nldr  x17, [x16, #0xa48]\nbr   x17', C['green']),
        (y0 + 210, 'ls .got.plt  0x1a48（可写数据）', '填之前：0x4b8 = PLT0（延迟绑定入口，不会走到）\n填之后：libc_base + printf 偏移', C['gold']),
        (y0 + 300, 'libc.so  printf', '0x3fefff5000 + st_value', C['purple']),
    ]
    for (yy, h1, body, col) in bxs:
        n = body.count('\n') + 1
        hh = 30 + n * 17
        s.rect(rx0 + 40, yy, 300, hh, fill='#fff', stroke=col, sw=1.5, rx=6)
        s.text(rx0 + 50, yy + 18, h1, size=12, weight='bold', fill=col)
        for j, ln in enumerate(body.split('\n')):
            s.text(rx0 + 50, yy + 36 + j * 17, ln, size=11, mono=mono(ln))
    s.line(rx0 + 190, y0 + 83, rx0 + 190, y0 + 106, col='#333', sw=1.8)
    s.line(rx0 + 190, y0 + 189, rx0 + 190, y0 + 208, col='#333', sw=1.8)
    s.line(rx0 + 190, y0 + 274, rx0 + 190, y0 + 298, col='#333', sw=1.8)
    s.text(rx0 + 198, y0 + 290, 'br 跳到 GOT 里的地址', size=10.5, fill='#333')
    # ld.so writes GOT
    s.rect(rx0 + 352, y0 + 214, 140, 56, fill=C['lpur'], stroke=C['purple'], rx=6)
    s.text(rx0 + 422, y0 + 236, 'ld.so ③-6', size=12, weight='bold', fill=C['purple'], anchor='middle')
    s.text(rx0 + 422, y0 + 254, 'resolve("printf")', size=10.5, mono=True, anchor='middle')
    s.line(rx0 + 352, y0 + 242, rx0 + 344, y0 + 242, col=C['purple'], sw=1.8)
    s.text(rx0 + 40, y0 + 370, '查找顺序：先 ls 再 libc（程序可覆盖 libc 函数），', size=11, fill=C['gray'])
    s.text(rx0 + 40, y0 + 388, '线性扫描符号表；弱符号找不到填 0。', size=11, fill=C['gray'])
    bottom_right = y0 + 396

    # ------------------------------------------------- notes
    y = max(bottom_left, bottom_mid, bottom_right) + 14
    s.rect(20, y, 1460, 118, fill='#fff', stroke='#bbb', rx=8)
    s.text(36, y + 24, '要点', size=14, weight='bold', fill='#111')
    notes = [
        ('fork 便宜、exec 贵：', 'fork 靠 COW 继承已重定位的 libc；exec 先 exit_mmap 卸掉旧 libc，ld.so 每次重新 open + pread 约 40 KB + 87 次符号查找。'),
        ('ld.so 自举条件：', '链接为 -shared -Bsymbolic -e ldso_start，readelf 显示没有任何重定位项，所以内核放在 0x2000 也能直接跑。'),
        ('简化之处：', '只认一个 /lib/libc.so；全部立即绑定；整块读入不按需缺页；全部 RWX；无 ASLR。'),
        ('静态程序：', 'DYNAMIC_USER=0 链接为 ET_EXEC（-N -Ttext 0），exec 直接把 elr 设成 main，不经过 ld.so。'),
    ]
    for i, (h, t) in enumerate(notes):
        s.text(36, y + 48 + i * 18, h, size=12, weight='bold', fill=C['blue'])
        s.text(160, y + 48 + i * 18, t, size=12)
    os.makedirs(OUT, exist_ok=True)
    s.save(os.path.join(OUT, 'fork-exec-ldso.svg'), y + 134)


if __name__ == '__main__':
    main()
