#!/usr/bin/env python3
"""exec("/bin/ls") loading the two PT_LOAD segments, with the kernel
function and what it does written on each arrow: file (left) -> kernel
temporaries / page table / user pages (right).

  python3 tools/exec_load_svg.py  ->  doc/readme/images/exec-ls-load.svg

Layout follows the rpi3 exec-ls figure (steps -> page table -> physical
pages).  File offsets and sizes are those of the current user/_ls and
user/ld-xv6.so; physical addresses are the MMU_TRACE=3 run of pid 18 (the
second ls after login, so ls's file page 0 was already in the page cache).
Since 390cecc whole file pages map the page cache (RO + PTE_COW).
"""
import os, sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from rpi3_sdio_wifi_svg import Svg, C, esc, FONT, MONO  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, 'doc/readme/images')
W = 1640
T, GOLD, P, B, R, G, GR, O = C['teal'], C['gold'], C['purple'], C['blue'], C['red'], C['green'], C['gray'], C['orange']


def halo(s, x, y, t, size=11, fill='#222', weight='normal', mono=False, anchor='start'):
    fam = f' font-family="{MONO}"' if mono else ''
    s.o(f'<text x="{x:.1f}" y="{y:.1f}" font-size="{size}" fill="{fill}" font-weight="{weight}" text-anchor="{anchor}"'
        f'{fam} stroke="#ffffff" stroke-width="4" stroke-linejoin="round" paint-order="stroke">{esc(t)}</text>')


def num(s, x, y, n, col):
    s.o(f'<circle cx="{x}" cy="{y}" r="10" fill="{col}"/>')
    s.text(x, y + 4, n, size=11, fill='#fff', anchor='middle', weight='bold')


def edge(s, x1, y1, x2, y2, col, n, lines, lx, ly, dash=False, sw=1.8, bend=0.5):
    """curve from (x1,y1) to (x2,y2); label (circled n + lines) at (lx,ly)"""
    cx1 = x1 + (x2 - x1) * bend
    cx2 = x2 - (x2 - x1) * bend
    da = ' stroke-dasharray="6 4"' if dash else ''
    s.o(f'<path d="M{x1},{y1} C{cx1},{y1} {cx2},{y2} {x2 - 2},{y2}" fill="none" stroke="{col}" stroke-width="{sw}"{da} '
        f'marker-end="url(#ar)"/>')
    label(s, lx, ly, n, lines, col)


def label(s, lx, ly, n, lines, col):
    num(s, lx, ly - 4, n, col)
    for j, t in enumerate(lines):
        halo(s, lx + 15, ly + j * 15, t, size=11.5 if j == 0 else 10.5, fill=col if j == 0 else '#333',
             weight='bold' if j == 0 else 'normal', mono=j == 0)


def main():
    s = Svg(W)
    s.text(W / 2, 34, 'exec("/bin/ls")：整页来自文件的页映射页缓存，其余的页清零再拷贝', size=20, weight='bold', fill='#111',
           anchor='middle')
    s.text(W / 2, 56, 'kernel/fs/exec.c + kernel/mm/vm.c · 箭头上写的是做这一步的函数和它做了什么 · 左边是文件，右边是内核临时变量、'
           '新页表和用户页（物理地址取自 MMU_TRACE=3 实测，pid 18）', size=12, fill=GR, anchor='middle')

    # ------------------------------------------------------------------ left: exec + files
    FX, FW = 80, 330
    s.rect(FX, 74, FW, 46, fill=C['lblue'], stroke=B, sw=1.6, rx=8)
    s.text(FX + 12, 94, 'exec("/bin/ls", argv)', size=13, weight='bold', mono=True, fill=B)
    s.text(FX + 12, 111, '子进程在 fork 之后调用；旧地址空间还在', size=10.5, fill=GR)

    fy = 160
    s.rect(FX, fy, FW, 22, fill='#333', stroke='#333', rx=4)
    s.text(FX + 10, fy + 15, '/bin/ls（ext2，10344 B）', size=12, weight='bold', fill='#fff')
    rows = [
        ('ehdr', 'ELF 头', '0x000', 'e_phoff 0x40 · e_entry 0x5a8', 34, 'l1'),
        ('ph0', '[0] PHDR', '0x040', 'off 0x40  fsz 0x118', 22, 'ph'),
        ('ph1', '[1] INTERP', '0x078', 'off 0x158 fsz 0xf', 22, 'ph'),
        ('ph2', '[2] LOAD R E', '0x0b0', '0x0 → va 0x0  fsz 0x8f9', 22, 'phl'),
        ('ph3', '[3] LOAD RW', '0x0e8', '0x900→va 0x1900 fsz 0x1a8 msz 0x1c8', 22, 'phl'),
        ('ph4', '[4] DYNAMIC', '0x120', 'off 0x900 fsz 0x120', 22, 'ph'),
        ('interp', '.interp', '0x158', '"/lib/ld-xv6.so\\0"', 34, 'l1'),
        ('meta', '.hash .dynsym .dynstr .rela.plt .plt', '0x168', '', 26, 'l1'),
        ('text', '.text', '0x5a8', 'main · fmtname · ls', 34, 'l1'),
        ('rodata', '.rodata（到 0x8f8）', '0x898', '', 24, 'l1'),
        ('data', '.dynamic .got .got.plt', '0x900', '到 0xaa7；.bss 不占文件', 36, 'l2'),
        ('rest', '.comment .debug_* .symtab … 节头表', '0xaa8', '不在任何 LOAD：exec 不读', 34, 'no'),
    ]
    y = fy + 22
    pos = {}
    for key, name, off, sub, h, kind in rows:
        ph = kind in ('ph', 'phl')
        fill = {'l1': C['lteal'], 'l2': C['lyel'], 'ph': '#f6f0fb', 'phl': '#eaf6f4', 'no': C['lgray']}[kind]
        if key == 'ph3':
            fill = '#fdf6dc'
        s.rect(FX, y, FW, h, fill=fill, stroke='#bbb', sw=1, rx=0)
        s.text(FX + 6, y + 14, off, size=9.5, mono=True, fill=GR)
        s.text(FX + 46, y + 14, name, size=10.5 if ph else 11, mono=name[0] in '.[', weight='bold',
               fill={'ph': P, 'phl': T if key == 'ph2' else GOLD}.get(kind, '#222'))
        if sub:
            if ph:
                s.text(FX + 134, y + 14, sub, size=9.2, mono=True, fill='#444')
            else:
                s.text(FX + 46, y + 28, sub, size=9.5, mono=sub[:1].isascii(), fill='#444')
        pos[key] = (y, y + h)
        y += h
    fbot = y
    s.o(f'<path d="M{FX - 4},{pos["ph0"][0] + 1} h-6 V{pos["ph4"][1] - 1} h6" fill="none" stroke="{P}" stroke-width="2"/>')
    s.text(FX - 40, (pos['ph0'][0] + pos['ph4'][1]) / 2 - 2, '程序', size=10, fill=P, anchor='end')
    s.text(FX - 40, (pos['ph0'][0] + pos['ph4'][1]) / 2 + 12, '头表', size=10, fill=P, anchor='end')
    for a_, b_, col in ((pos['ehdr'][0], pos['rodata'][1], T), (pos['data'][0], pos['data'][1], GOLD)):
        s.o(f'<path d="M{FX + FW + 4},{a_ + 1} h8 V{b_ - 1} h-8" fill="none" stroke="{col}" stroke-width="2.6"/>')
    s.text(FX + FW + 16, pos['ehdr'][0] - 4, 'LOAD #1', size=10, weight='bold', fill=T)
    halo(s, FX + FW + 16, pos['data'][1] + 13, 'LOAD #2', size=10, weight='bold', fill=GOLD)
    for k in ('ph0', 'ph4'):
        halo(s, FX + FW - 6, pos[k][0] + 15, '✗ continue', size=10, fill=R, anchor='end', weight='bold')
    for k, tgt, col, dx in (('ph1', 'interp', P, 0), ('ph2', 'ehdr', T, 8), ('ph3', 'data', GOLD, 16)):
        a_ = sum(pos[k]) / 2
        b_ = pos[tgt][0] + 10
        lane = FX - 18 - dx
        s.o(f'<path d="M{FX},{a_} H{lane} V{b_} H{FX - 2}" fill="none" stroke="{col}" stroke-width="1.2" '
            f'stroke-dasharray="3 2" marker-end="url(#ar)"/>')

    ly = fbot + 34
    s.rect(FX, ly, FW, 22, fill='#333', stroke='#333', rx=4)
    s.text(FX + 10, ly + 15, '/lib/ld-xv6.so（ELF 解释器）', size=12, weight='bold', fill='#fff')
    lrows = [('lehdr', 'ELF 头 + 程序头', 'e_entry 0x784 = ldso_start', 30, '#f2f2f2'),
             ('ltext', 'LOAD R E', '0x0   → va 0x0     fsz 0xd86', 40, C['lteal']),
             ('ldata', 'LOAD RW', '0xd88 → va 0x1d88  fsz 0xe0', 40, C['lyel'])]
    y = ly + 22
    for key, name, sub, h, fill in lrows:
        s.rect(FX, y, FW, h, fill=fill, stroke='#bbb', rx=0)
        s.text(FX + 8, y + 18, name, size=11, weight='bold')
        s.text(FX + 120, y + 18, sub, size=9.5, mono=True, fill='#444')
        pos[key] = (y, y + h)
        y += h
    lbot = y
    s.rect(FX, lbot + 30, FW, 40, fill='#fff', stroke='#888', rx=6)
    s.text(FX + 10, lbot + 48, 'argv = { "ls", 0 }（内核已拷进来的参数）', size=11, fill='#333')
    s.text(FX + 10, lbot + 63, 'exec 自己的数据，不来自文件', size=10, fill=GR)
    pos['argv'] = (lbot + 30, lbot + 70)

    # ------------------------------------------------------------------ right column
    RX, RW = 1040, 330
    LANE = RX + RW + 16          # kernel-internal steps are labelled on the right
    mid = lambda k: sum(pos[k]) / 2
    # page table
    s.rect(RX, 74, RW, 46, fill='#fdebd0', stroke=O, sw=1.5, rx=6)
    s.text(RX + 10, 93, '新页表（TTBR0 根，暂不生效）', size=12, weight='bold', fill=O)
    s.text(RX + 10, 111, 'L1 0x25F000 → L2 0x26D000 → L3 0x26A000', size=9.8, mono=True)
    pos['pt'] = (74, 120)
    # kernel temporaries
    s.rect(RX, 150, RW, 112, fill='#fff', stroke='#888', sw=1.2, rx=6)
    s.text(RX + 10, 168, 'exec() 栈上的临时变量', size=12, weight='bold', fill='#333')
    temps = [('t_elf', 'struct elfhdr elf', 'phoff 0x40 · entry 0x5a8 · ET_DYN'),
             ('t_max', 'ld[]（kmalloc）', '2 个 LOAD · maxend 0x1ac8'),
             ('t_int', 'char interp[128]', '"/lib/ld-xv6.so"')]
    for j, (k, a_, b_) in enumerate(temps):
        yy = 192 + j * 26
        s.text(RX + 12, yy, a_, size=10.5, mono=a_[:1].isascii(), weight='bold')
        s.text(RX + 140, yy, b_, size=9.8, fill='#444', mono=b_[:1].isascii())
        pos[k] = (yy - 4, yy - 4)

    # user pages
    s.text(RX, 286, '进程的用户页：VA → PA（页内按比例；虚线框 = 页缓存的页）', size=12, weight='bold', fill='#333')
    PX0 = RX + 96
    PW = RW - 96
    pages = [
        ('p0', '0x0000', '0x270000', [(0, 0x8f9, T, 'ls LOAD #1'), (0x8f9, 0x1000, GR, '')], 'ls 文件页 0 · RO+COW', 60),
        ('p1', '0x1000', '0x279000', [(0x900, 0xaa8, GOLD, '#2'), (0xaa8, 0xac8, R, '')], '私有：零 + RW + .bss', 60),
        ('p2', '0x2000', '0x3A5000', [(0, 0xd86, T, 'ld.so R E'), (0xd86, 0x1000, GR, '')], '', 50),
        ('p3', '0x3000', '0x3A5000', [(0, 0xd88, GR, '同一物理页'), (0xd88, 0xe68, GOLD, ''), (0xe68, 0x1000, GR, '')], 'ld.so RW', 50),
        ('p4', '0x4000', '0x27A000', [], '保护页（无 PTE_U）', 36),
        ('p5', '0x5000–7fff', '…27B–27D000', [], '栈 3 页', 40),
        ('p8', '0x8000', '0x27E000', [(0xf60, 0x1000, R, '')], '栈顶 argv/auxv', 50),
    ]
    y = 300
    for key, va, pa, fills, cap, h in pages:
        s.text(RX + 2, y + 12, va, size=10.5, mono=True, weight='bold')
        s.text(RX + 2, y + h - 9, pa, size=9, mono=True, fill=G)
        cache = key in ('p0', 'p2', 'p3')
        s.rect(PX0, y, PW, h - 6, fill=C['lgray'] if key == 'p4' else '#fff', stroke=G if cache else '#999',
               sw=1.8 if cache else 1.1, rx=2, dash=cache)
        for a_, b_, col, t in fills:
            x0 = PX0 + PW * a_ / 0x1000
            x1 = PX0 + PW * b_ / 0x1000
            s.rect(x0, y + 1, x1 - x0, h - 8, fill=col, stroke=col, rx=0, op=0.35)
            if t:
                s.text(x0 + 4, y + 15, t, size=9.5, fill='#222', weight='bold')
        if cap:
            s.text(PX0 + PW - 4, y + h - 11, cap, size=9.5, anchor='end', fill='#444')
        pos[key] = (y, y + h - 6)
        y += h
    for off in (0, 0x900, 0x1000):
        s.text(PX0 + PW * off / 0x1000, 297, f'+0x{off:x}', size=8.5, mono=True, fill=GR, anchor='middle')
    pbot = y
    s.rect(RX, pbot + 14, RW, 50, fill=C['lblue'], stroke=B, sw=1.4, rx=6)
    s.text(RX + 10, pbot + 33, 'trapframe / TTBR0_EL1', size=12, weight='bold', fill=B)
    s.text(RX + 10, pbot + 53, 'elr 0x2784 · sp 0x8F60 · TTBR0 ← L1', size=10.5, mono=True)
    pos['regs'] = (pbot + 14, pbot + 64)

    # ------------------------------------------------------------------ steps that read the file: left -> right
    XR = FX + FW + 16
    BX0, BX1 = XR + 70, 880        # horizontal bus: function name on the line, what it does under it

    def step(y_src, bus, x_dst, y_dst, col, n, title, subs, sw=2, x_src=None):
        x_src = x_src or XR
        s.o(f'<path d="M{x_src},{y_src} C{x_src + 40},{y_src} {BX0 - 40},{bus} {BX0},{bus} H{BX1} '
            f'C{BX1 + 60},{bus} {x_dst - 60},{y_dst} {x_dst - 2},{y_dst}" fill="none" stroke="{col}" stroke-width="{sw}" '
            f'marker-end="url(#ar)"/>')
        num(s, BX0 + 14, bus, n, col)
        halo(s, BX0 + 30, bus - 5, title, size=11.5, fill=col, weight='bold', mono=True)
        for j, t in enumerate(subs):
            s.text(BX0 + 30, bus + 15 + j * 14, t, size=10.3, fill='#333')

    s.line(FX + 60, 120, FX + 60, fy - 2, col=B, sw=1.8)
    label(s, FX + 76, 140, '1', ['srcopen("/bin/ls")', 'namei + ilock，begin_op'], B)
    step(mid('ehdr'), 176, RX, mid('t_elf'), B, '2', 'srcread(&elf, off 0, 64)',
         ['查 magic · ELF64 · 小端 · AArch64 · ET_DYN'])
    step(mid('ph3'), 222, RX, mid('t_max'), T, '5', 'loadimage(base 0) 第一遍',
         ['srcread(phoff + i×56) 逐个读 5 个程序头', 'LOAD 记进 kmalloc 的 ld[]，maxend = 0x1ac8；其余 continue'])
    step(mid('interp'), 290, RX, mid('t_int'), P, '3', 'readinterp()',
         ['找到 PT_INTERP → srcread(interp, 0x158, 0xf)'])
    step(mid('text'), 344, PX0, mid('p0'), G, '7', 'pcache_exec_page(ip, 0)',
         ['整页只属于 LOAD #1、无 .bss → 映射 ls 文件页 0', '已在缓存（上一个 ls 读过）：不读盘、不拷贝'], sw=2.6)
    x9 = PX0 + PW * 0x900 / 0x1000
    step(mid('data'), 400, x9, mid('p1'), GOLD, '8', 'loadseg(va 0x1900, off 0x900, 0x1a8)',
         ['第 1 页含 .bss → 私有页；从页内 0x900 起写 424 B', '（loadseg 跳过 PTE_COW 的第 0 页）'], sw=2.6)
    step(mid('ltext'), 462, PX0, mid('p2'), G, '9', 'srcopen(interp) + loadimage(base 0x2000)',
         ['VA 0x2000：代码页 → ld-xv6 文件页 0', '没有 .bss，两页都整页来自文件'], x_src=FX + FW + 2)
    x3 = PX0 + PW * 0xd88 / 0x1000
    step(mid('ldata'), 530, x3, mid('p3'), G, '9', 'VA 0x3000 → 也是文件页 0',
         ['off 0xd88 − (0x3d88 − 0x3000) = 0：同一物理页', '写它时 cow_break 复制；ld-xv6 实测没写过'], x_src=FX + FW + 2)
    step(mid('argv'), 598, PX0 + PW * 0xf50 / 0x1000, mid('p8'), R, '11', 'copyout(新表, sp, …)',
         ['"ls\\0"、argv[]、envp NULL、auxv 依次压栈 → sp 0x8f60', 'AT_PHDR 0x40 · AT_BASE 0x2000 · AT_ENTRY 0x5a8'], x_src=FX + FW + 2)

    # ------------------------------------------------------------------ kernel-internal steps: labelled on the right
    def kstep(keys, n, lines, ly):
        for k in keys:
            yk = mid(k)
            s.o(f'<path d="M{LANE + 4},{ly - 4} C{LANE - 8},{ly - 4} {RX + RW + 30},{yk} {RX + RW + 2},{yk}" fill="none" '
                f'stroke="{O}" stroke-width="1.6" marker-end="url(#ar)"/>')
        label(s, LANE + 14, ly, n, lines, O)
    kstep(['pt'], '4', ['uvmcreate()', 'kalloc 一页清零 = 新 L1', '旧页表仍是 TTBR0'], 92)
    kstep(['p0', 'p1'], '6', ['逐页 image_file_page()', '第 0 页 → 页缓存，RO+COW', '第 1 页 → kalloc 清零', 'mappages；walk 建 L2/L3'], 330)
    kstep(['p4', 'p5', 'p8'], '10', ['uvmalloc(0x4000, 0x9000)', '1 保护页 + 4 页栈（私有）', 'uvmclear(0x4000)：清 PTE_U'], 545)
    kstep(['regs'], '12', ['elr = 0x2000 + 0x784', 'exit_mmap；换 vm->pagetable', 'uvmsync_icache；switchuvm()',
                           'TTBR0 ← 新 L1；uvmfree(旧)'], pos['regs'][0] + 14)

    # ------------------------------------------------------------------ bottom notes
    y = max(pos['regs'][1] + 40, pos['argv'][1]) + 26
    s.rect(20, y, W - 40, 112, fill='#fff', stroke='#bbb', rx=8)
    s.text(36, y + 22, '要点', size=13.5, weight='bold', fill='#111')
    notes = [
        '一页只属于一个 LOAD、(vaddr − off) 页对齐、页内没有 .bss，就映射页缓存里的文件页（只读 + PTE_COW，同 Linux elf_map）；页内段外的字节就是文件里相邻的字节（灰色）。',
        '其余的页（这里只有含 .bss 的第 1 页）kalloc 清零后由 loadseg 拷入，loadseg 跳过 PTE_COW 的页。镜像 4 页里 3 页是页缓存的页，0x2000 和 0x3000 是同一个物理页 0x3A5000。',
        '第二次 exec ls 时第 0 页已在缓存：pid 17 和 pid 18 的 VA 0 都是 0x270000；所有跑 ls 的进程共用它，ld-xv6 的那一页则被所有动态程序共用。',
        '写这些页（重定位、写 .data）触发 cow_break，复制出私有页；缓存持有自己的引用，缓存页永远不被改。390cecc 之前所有页都是 uvmalloc 清零 + loadseg 拷贝。',
    ]
    for i, t in enumerate(notes):
        s.text(36, y + 44 + i * 17, '· ' + t, size=11.2)
    os.makedirs(OUT, exist_ok=True)
    s.save(os.path.join(OUT, 'exec-ls-load.svg'), y + 126)


if __name__ == '__main__':
    main()
