#!/usr/bin/env python3
"""The five kinds of mmap(2) mapping in xv6-aarch64, side by side.

  python3 tools/mmap_kinds_svg.py  ->  doc/readme/images/mmap-kinds.svg

Each column shows two processes, their PTEs, the physical pages they reach
and what backs those pages, followed by a comparison table and a note on
why ld-xv6 maps libc with MAP_PRIVATE (not MAP_SHARED).
"""
import os, sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from rpi3_sdio_wifi_svg import Svg, C  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, 'doc/readme/images')
W = 1900
B, O, R, G, GR, P, T, GOLD = C['blue'], C['orange'], C['red'], C['green'], C['gray'], C['purple'], C['teal'], C['gold']


def arrow(s, x1, y1, x2, y2, col, sw=1.5, dash=False):
    da = ' stroke-dasharray="6 4"' if dash else ''
    my = (y1 + y2) / 2
    s.o(f'<path d="M{x1},{y1} C{x1},{my} {x2},{my} {x2},{y2 - 2}" fill="none" stroke="{col}" '
        f'stroke-width="{sw}"{da} marker-end="url(#ar)"/>')


# frames: id -> (label, sublabel, stroke, fill, slot 0..2)
COLS = [
    dict(title='① 私有文件映射', call='MAP_PRIVATE, fd', col=G, fill=C['lgreen'],
         procs=[('进程 A', 'PTE 只读+COW', 'P', 'A 写后 → A′'), ('进程 B', 'PTE 只读', 'P', '')],
         frames={'P': ('缓存页 P', 'pcache (inode,页号)', G, C['lgreen'], 2),
                 "A'": ('私有副本 A′', 'kalloc，只属 A', O, C['lorange'], 0)},
         extra=[('进程 A', "A'", True)],
         back='libc.so（磁盘）', back_note='缺页读入 P；写永不回写', back_to='P', back_dir='up'),
    dict(title='② 共享文件映射', call='MAP_SHARED, fd', col=T, fill=C['lteal'],
         procs=[('进程 A', 'PTE 可写（脏）', 'P', ''), ('进程 B', 'PTE 可写', 'P', '')],
         frames={'P': ('缓存页 P', 'pcache (inode,页号)', T, C['lteal'], 1)},
         extra=[],
         back='数据文件（磁盘）', back_note='读入 P；msync/munmap/exit 写回', back_to='P', back_dir='both'),
    dict(title='③ 私有匿名映射', call='MAP_PRIVATE|MAP_ANONYMOUS', col=O, fill=C['lorange'],
         procs=[('进程 A', 'PTE 可写', 'a', ''), ('进程 B', 'PTE 可写', 'b', '')],
         frames={'a': ('零页 a', 'kalloc+清零', O, C['lorange'], 0),
                 'b': ('零页 b', 'kalloc+清零', O, C['lorange'], 2)},
         extra=[],
         back='（无后备）', back_note='内容从 0 开始，进程退出即丢', back_to=None, back_dir=None),
    dict(title='④ 共享匿名映射', call='MAP_SHARED|MAP_ANONYMOUS', col=P, fill=C['lpur'],
         procs=[('父进程', 'PTE 可写', 'S', ''), ('fork 的子进程', 'PTE 可写', 'S', '')],
         frames={'S': ('共享页 S', 'pcache (shm_object,页号)', P, C['lpur'], 1)},
         extra=[],
         back='shm_object（内核对象）', back_note='无名字，靠 fork 继承；引用归零才释放', back_to='S', back_dir='none'),
    dict(title='⑤ 设备映射 VM_PFNMAP', call='MAP_SHARED, /dev/fb0 的 fd', col=GR, fill=C['lgray'],
         procs=[('进程 A', 'PTE 设备/NC 属性', 'F', ''), ('进程 B', 'PTE 设备/NC', 'F', '')],
         frames={'F': ('物理帧 F', '显存/寄存器，无 struct page', GR, C['lgray'], 1)},
         extra=[],
         back='硬件（帧缓冲、MMIO）', back_note='mmap 时 remap_pfn_range 直接装 PTE', back_to='F', back_dir='none'),
]


def main():
    s = Svg(W)
    s.text(W / 2, 40, 'xv6 的五种 mmap 映射：PTE 指向哪一页、页从哪里来、写了去哪里', size=24, anchor='middle', weight='bold')
    s.text(W / 2, 66, '共享与否看「两个进程的 PTE 是否指向同一物理页、写了对方能否看见」；有无名字看「不相关进程能否找到它」'
                      '（kernel/mm/mmap.c __handle_mm_fault）', size=13, anchor='middle', fill=GR)
    X0, Y0, GAP = 30, 90, 16
    CW = (W - 2 * X0 - 4 * GAP) / 5
    for ci, c in enumerate(COLS):
        x = X0 + ci * (CW + GAP)
        col = c['col']
        s.rect(x, Y0, CW, 520, fill='#ffffff', stroke=col, rx=8, sw=1.8)
        s.rect(x, Y0, CW, 56, fill=c['fill'], stroke=col, rx=8, sw=1.8)
        s.text(x + CW / 2, Y0 + 24, c['title'], size=15.5, anchor='middle', weight='bold', fill=col)
        s.text(x + CW / 2, Y0 + 45, c['call'], size=11.5, anchor='middle', mono=True)
        # processes
        pw, py = (CW - 36) / 2, Y0 + 76
        ppos = {}
        for i, (name, pte, tgt, note) in enumerate(c['procs']):
            px = x + 12 + i * (pw + 12)
            s.rect(px, py, pw, 70, fill=C['lblue'], stroke=B, rx=6)
            s.text(px + pw / 2, py + 20, name, size=12.5, anchor='middle', weight='bold', fill=B)
            s.rect(px + 8, py + 30, pw - 16, 26, fill='#ffffff', stroke=B, rx=4)
            s.text(px + pw / 2, py + 47, pte, size=10.6, anchor='middle')
            ppos[name] = px + pw / 2
            if note:
                s.text(px + 4, py + 128, note, size=10.6, fill=O, weight='bold')
        # frames
        fy, fw = Y0 + 250, CW * 0.42
        fpos = {}
        for fid, (lab, sub, st, fl, slot) in c['frames'].items():
            cx = x + CW * (0.26, 0.5, 0.74)[slot]
            fx = cx - fw / 2
            s.rect(fx, fy, fw, 64, fill=fl, stroke=st, rx=6, sw=1.6)
            s.text(cx, fy + 26, lab, size=12.5, anchor='middle', weight='bold', fill=st)
            s.text(cx, fy + 46, sub, size=9.8, anchor='middle')
            fpos[fid] = cx
        s.text(x + 12, fy - 14, '物理页', size=11, fill=GR)
        for name, pte, tgt, note in c['procs']:
            dash = any(e[0] == name for e in c['extra'])
            arrow(s, ppos[name], py + 70 + (22 if dash else 0), fpos[tgt], fy, B, dash=dash)
        for name, tgt, dash in c['extra']:
            s.o(f'<path d="M{ppos[name] - 20},{py + 70} C{ppos[name] - 20},{fy - 60} {fpos[tgt]},{fy - 60} {fpos[tgt]},{fy - 2}" '
                f'fill="none" stroke="{O}" stroke-width="1.8" marker-end="url(#ar)"/>')
        # backing
        by = Y0 + 410
        s.rect(x + 18, by, CW - 36, 52, fill=C['lyel'] if c['back_to'] else '#fafafa', stroke=GOLD if c['back_to'] else GR,
               rx=6, sw=1.3, )
        s.text(x + CW / 2, by + 22, c['back'], size=12.5, anchor='middle', weight='bold')
        s.text(x + CW / 2, by + 41, c['back_note'], size=10.2, anchor='middle', fill='#444')
        if c['back_to']:
            fx = fpos[c['back_to']]
            d = c['back_dir']
            if d in ('up', 'both'):
                s.o(f'<path d="M{fx - 12},{by} V{fy + 66}" stroke="{GOLD}" stroke-width="1.8" fill="none" marker-end="url(#ar)"/>')
                s.text(fx - 18, by - 12, '读入', size=10.2, anchor='end', fill=GOLD)
            if d == 'both':
                s.o(f'<path d="M{fx + 12},{fy + 64} V{by - 2}" stroke="{R}" stroke-width="1.8" fill="none" marker-end="url(#ar)"/>')
                s.text(fx + 18, by - 12, '写回', size=10.2, fill=R)
            if d == 'none':
                s.o(f'<path d="M{fx},{by} V{fy + 66}" stroke="{GR}" stroke-width="1.4" stroke-dasharray="4 3" fill="none"/>')
        if c['back_dir'] == 'up':
            s.text(fpos[c['back_to']] + 4, by - 12, '✗ 写不回', size=10.2, fill=R)
        s.text(x + CW / 2, Y0 + 500, {0: 'A、B 共享同一页，直到谁写谁复制',
                                       1: 'A、B 共享同一页，写互相可见',
                                       2: '各自一页，互不相干',
                                       3: '父子共享同一页，写互相可见',
                                       4: '直接是硬件的那一页'}[ci], size=12, anchor='middle', weight='bold', fill=col)

    # ------------------------------------------------------------------ table
    rows = [
        ('内容从哪来', ['文件', '文件', '全 0', '全 0', '设备']),
        ('读缺页', ['shared_page_get + get_page；PTE 只读', 'shared_page_get；PTE 先只读', 'kalloc + memset 0',
                    'shared_page_get(key=shm)', '不缺页（已装 PTE）']),
        ('写', ['cow_break 复制成私有页', '直接写缓存页，置脏', '直接写自己的页', '直接写共享页', '直接写硬件']),
        ('写回文件', ['从不', 'msync / munmap / exit', '—', '—', '—']),
        ('fork 之后', ['仍共享缓存页（只读）', '共享同一页', '写时复制', '共享同一页', '共享同一帧']),
        ('别的进程怎么找到', ['打开同一文件（inode）', '打开同一文件（inode）', '找不到', '只能 fork 继承', '打开同一设备']),
        ('xv6 例子', ['ld-xv6 映射 libc 代码段和数据段', 'mmaptest file shared', 'malloc 大块、libc .bss 尾部',
                     'mmaptest 共享匿名、/dev/zero', '/dev/fb0、/dev/mem、/dev/video0']),
        ('典型应用', ['装载程序和动态库；只读大文件', '原地改文件、数据库页、文件做 IPC', '堆、线程栈、JIT 缓冲',
                     'fork 型服务器共享区（PostgreSQL）', '显存、寄存器、DMA 缓冲']),
    ]
    TY = Y0 + 545
    LW = 150
    rh = 30
    s.rect(X0, TY, W - 2 * X0, rh * (len(rows) + 1) + 4, fill='#ffffff', stroke=GR, rx=6)
    for ci, c in enumerate(COLS):
        x = X0 + LW + ci * ((W - 2 * X0 - LW) / 5)
        s.rect(x, TY, (W - 2 * X0 - LW) / 5, rh, fill=c['fill'], stroke=c['col'], rx=0)
        s.text(x + (W - 2 * X0 - LW) / 10, TY + 20, c['title'][2:], size=12.5, anchor='middle', weight='bold', fill=c['col'])
    for ri, (lab, vals) in enumerate(rows):
        y = TY + rh * (ri + 1)
        if ri % 2 == 0:
            s.rect(X0 + 1, y, W - 2 * X0 - 2, rh, fill='#f6f6f6', stroke='none', rx=0)
        s.text(X0 + 12, y + 20, lab, size=12, weight='bold')
        for ci, v in enumerate(vals):
            x = X0 + LW + ci * ((W - 2 * X0 - LW) / 5)
            s.text(x + 10, y + 20, v, size=11, fill='#222')

    # ------------------------------------------------------------------ ld-xv6 note
    NY = TY + rh * (len(rows) + 1) + 24
    s.rect(X0, NY, W - 2 * X0, 132, fill=C['lred'], stroke=R, rx=8, sw=1.6)
    s.text(X0 + 16, NY + 26, '为什么 ld-xv6 映射 libc 仍用 MAP_PRIVATE，而不是 MAP_SHARED？', size=15, weight='bold', fill=R)
    lines = [
        '这次改的不是映射类型，而是内核里「私有文件映射」的读缺页：以前 kalloc 一页再拷文件（每个进程一份），现在直接映射页缓存里的那一页（全系统一份）。',
        '代码段：MAP_PRIVATE 读缺页就已经共享缓存页了，效果和 MAP_SHARED 一样省内存，但多一层保护——即使有人改写（如调试器打断点），也只复制自己那页。',
        '数据段：.got/.data 要被每个进程各自重定位、修改。若用 MAP_SHARED，所有进程会改同一页，而且脏页还会写回磁盘上的 libc.so，把文件改坏。',
        '所以要「读时共享、写时私有」——这正是 MAP_PRIVATE + 页缓存 + COW 的语义；Linux 的 ld.so 装载每个共享库也是 MAP_PRIVATE。',
    ]
    for i, l in enumerate(lines):
        s.text(X0 + 16, NY + 52 + i * 20, l, size=12, fill='#333')

    h = NY + 132 + 30
    out = os.path.join(OUT, 'mmap-kinds.svg')
    s.save(out, h)
    txt = open(out).read().replace('<svg ', '<svg xml:space="preserve" ', 1)
    open(out, 'w').write(txt)


if __name__ == '__main__':
    main()
