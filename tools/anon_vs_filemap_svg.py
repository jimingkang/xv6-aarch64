#!/usr/bin/env python3
"""Anonymous memory + pread vs. a private file mapping, for loading libc.so.

  python3 tools/anon_vs_filemap_svg.py  ->  doc/readme/images/anon-vs-filemap.svg

Three lanes: (A) what ld-xv6 does today, (B) the same libc mapped with
MAP_PRIVATE from the file on today's kernel, (C) a private file mapping whose
read faults use the page cache (Linux).  Page counts come from user/libc.so.
"""
import os, struct, sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from rpi3_sdio_wifi_svg import Svg, C  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, 'doc/readme/images')
W = 1860
B, O, R, G, GR, P, T, GOLD = C['blue'], C['orange'], C['red'], C['green'], C['gray'], C['purple'], C['teal'], C['gold']


def libc_loads():
    d = open(os.path.join(ROOT, 'user/libc.so'), 'rb').read()
    phoff, = struct.unpack_from('<Q', d, 0x20)
    phnum, = struct.unpack_from('<H', d, 0x38)
    out = []
    for i in range(phnum):
        typ, flags, off, va, pa, fsz, msz, al = struct.unpack_from('<IIQQQQQQ', d, phoff + i * 56)
        if typ == 1:
            out.append((off, va, fsz, msz, flags))
    return out


def path(s, d, col, sw=1.6, dash=False, arrow=True):
    da = ' stroke-dasharray="6 4"' if dash else ''
    m = ' marker-end="url(#ar)"' if arrow else ''
    s.o(f'<path d="{d}" fill="none" stroke="{col}" stroke-width="{sw}"{da}{m}/>')


def strip(s, x, y, ncode, ndata, cw, ch, code_fill, data_fill, code_dash=False, label=None):
    """one process's libc pages: ncode code pages + ndata data page(s)"""
    for i in range(ncode):
        s.rect(x + i * cw, y, cw - 2, ch, fill=code_fill, stroke=B, rx=2, dash=code_dash)
    for j in range(ndata):
        s.rect(x + (ncode + j) * cw, y, cw - 2, ch, fill=data_fill, stroke=O, rx=2)
    if label:
        s.text(x - 8, y + ch * 0.7, label, size=12, anchor='end', weight='bold')
    return x + (ncode + ndata) * cw


def main():
    loads = libc_loads()
    (o1, v1, f1, m1, _), (o2, v2, f2, m2, _) = loads
    span = (v2 + m2 + 0xfff) & ~0xfff
    npg = span // 0x1000
    ncode = (v1 + m1 + 0xfff) // 0x1000          # LOAD #1 pages (text, rodata, dynsym...)
    ndata = npg - ncode                          # LOAD #2 page (.dynamic .got .got.plt .data .bss)

    s = Svg(W)
    s.text(W / 2, 34, '匿名内存 + pread  对比  私有文件映射：同样把 libc.so 装进进程，区别在哪里', size=21, anchor='middle', weight='bold')
    s.text(W / 2, 58, f'libc.so：LOAD #1 文件 0x{o1:x}+0x{f1:x} → 0x{v1:x}（代码、只读），LOAD #2 文件 0x{o2:x}+0x{f2:x} → 0x{v2:x}'
                      f'（GOT/数据）；共 0x{span:x} = {npg} 页：{ncode} 页代码 + {ndata} 页数据', size=12.5, anchor='middle', fill=GR)
    # answer banner
    s.rect(30, 74, W - 60, 50, fill=C['lyel'], stroke=GOLD, rx=6)
    s.text(48, 96, '结论：A、B 两种做法都要把镜像从块缓存拷一份到每个进程的私有页，拷贝次数一样。A 是 cd17b70 之前真实跑的代码；B 是假设（ld-xv6 用文件映射、内核缺页仍是旧的），从未单独提交过。', size=14, weight='bold', fill='#5a4100')
    s.text(48, 116, '区别在于：谁来拷（用户态 pread / 内核缺页处理）、什么时候拷（一次全拷 / 用到哪页拷哪页）、内核是否知道这页「来自 libc.so 第 N 页」——'
                    '只有知道来源，才能让只读页直接共用页缓存（C 栏，现在的 xv6 和 Linux），一次都不拷。', size=12.5, fill='#5a4100')

    lanes = [
        ('A', '匿名内存 + pread（cd17b70 之前 ld-xv6 的实际做法）', R, C['lred']),
        ('B', '假设：私有文件映射 + 改动前的内核缺页（从未提交）', P, C['lpur']),
        ('C', '私有文件映射 + 读缺页走页缓存（cd17b70 起的 xv6；Linux）', G, C['lgreen']),
    ]
    lw, gap, x0, y0 = 586, 18, 30, 140
    steps = {
        'A': [
            ('1', 'mmap(0, 0x%x, RWX, MAP_PRIVATE|MAP_ANONYMOUS, -1, 0)' % span, True),
            ('', '→ 建一个 VMA：vm_file = 0（没有来源），一页都不分配', False),
            ('2', 'pread(fd, base+0x%x, 0x%x, 0x%x)   // LOAD #1' % (v1, f1, o1), True),
            ('', '→ 内核 filepread → read_at 往用户地址写', False),
            ('', '→ 碰到没映射的页：缺页 → kalloc + memset 0（白清零）', False),
            ('', '→ 块缓存 → 私有页（拷贝 ①）', False),
            ('3', 'pread(fd, base+0x%x, 0x%x, 0x%x)   // LOAD #2' % (v2, f2, o2), True),
            ('4', 'relocate：写 .got.plt → 页早就私有，直接写', True),
            ('', '一次把 %d 页全读进来，用不到的代码页也读' % npg, False),
        ],
        'B': [
            ('1', 'mmap(0, 0x%x, R|X, MAP_PRIVATE, fd, 0)   // 预留整个镜像 = 代码段' % span, True),
            ('', 'mmap(base+0x%x, 0x%x, RW, MAP_PRIVATE|MAP_FIXED, fd, 0x%x) // 数据段' % (v2 & ~0xfff, ndata * 0x1000, o2 & ~0xfff), True),
            ('', '→ VMA：vm_file = libc.so，vm_pgoff = 页号（知道来源）', False),
            ('2', '进程第一次碰某页 → 缺页 handle_mm_fault', True),
            ('', '→ 私有分支：kalloc → file_fill_page(memset 0 + read_at)', False),
            ('', '→ 块缓存 → 私有页（拷贝 ①），用到哪页拷哪页', False),
            ('3', 'relocate：写 .got.plt → 该页已是私有副本，直接写', True),
            ('', '不需要 pread；没碰过的代码页不读', False),
            ('', '但每个进程仍各拷一份 → 还是不共享', False),
        ],
        'C': [
            ('1', '与 B 相同的两次 mmap（即现在 user/ldso.c 的 load_libc）', True),
            ('2', '读缺页（取指令、读 .rodata）', True),
            ('', '→ 查页缓存（inode, 页号）：有就直接映射，没有才读一次', False),
            ('', '→ PTE 设成只读，mapcount++，不拷贝', False),
            ('3', '写数据页（先清 .bss 尾，再 relocate 写 .got）', True),
            ('', '→ 页还不在：kalloc + file_fill_page，直接成私有页（已映射缓存页则 cow_break 复制）', False),
            ('', '→ 只有被写的 %d 页变成私有副本' % ndata, False),
            ('', '代码页全系统一份；内存紧时没写过的页可直接丢掉，', False),
            ('', '下次缺页再从文件读（匿名页只能换出到 swap）', False),
        ],
    }
    cw, ch = 38, 26
    for k, (tag, title, col, fill) in enumerate(lanes):
        x = x0 + k * (lw + gap)
        top = y0
        s.rect(x, top, lw, 790, fill='#ffffff', stroke=col, rx=8, sw=1.6)
        s.rect(x, top, lw, 36, fill=fill, stroke=col, rx=8, sw=1.6)
        s.o(f'<circle cx="{x + 22}" cy="{top + 18}" r="12" fill="{col}"/>')
        s.text(x + 22, top + 23, tag, size=13, anchor='middle', fill='#fff', weight='bold')
        s.text(x + 42, top + 24, title, size=14.5, weight='bold', fill=col)
        # steps
        yy = top + 60
        for num, t, code in steps[tag]:
            if num:
                s.o(f'<circle cx="{x + 22}" cy="{yy - 4}" r="8" fill="none" stroke="{col}"/>')
                s.text(x + 22, yy, num, size=10.5, anchor='middle', fill=col, weight='bold')
            s.text(x + 38 if num or not code else x + 38, yy, t, size=11.2 if code else 11.8, mono=code and t[:1].isascii(),
                   fill='#222' if code else '#444')
            yy += 21
        # diagram
        dy = top + 270
        cx = x + lw / 2
        s.rect(x + 40, dy, lw - 80, 40, fill=C['lgray'], stroke=GR)
        s.text(cx, dy + 17, '磁盘：/lib/libc.so', size=12.5, anchor='middle', weight='bold')
        s.text(cx, dy + 33, 'ext2 数据块', size=10.5, anchor='middle', fill=GR)
        by = dy + 74
        s.rect(x + 40, by, lw - 80, 40, fill=C['lteal'], stroke=T)
        s.text(cx, by + 17, '块缓存 bcache（buf，内核）', size=12.5, anchor='middle', weight='bold', fill=T)
        s.text(cx, by + 33, '按 1 KB 块缓存文件内容；不是进程能映射的页', size=10.5, anchor='middle', fill=GR)
        path(s, f'M{cx},{dy + 40} V{by - 2}', GR)
        s.text(cx + 8, dy + 60, '读盘（只在不命中时）', size=10.5, fill=GR)

        sx = x + 110
        ya, yb = by + 230, by + 330
        if tag == 'C':
            py = by + 100
            s.rect(x + 40, py, lw - 80, 64, fill=C['lgreen'], stroke=G, sw=1.4)
            s.text(x + 52, py + 18, '页缓存 pcache（key = inode, 页号；mapcount = 映射它的 PTE 数）', size=11.5, weight='bold', fill=G)
            px = sx
            for i in range(ncode):
                s.rect(px + i * cw, py + 28, cw - 2, ch, fill=C['lblue'], stroke=B, rx=2)
            for j in range(ndata):
                s.rect(px + (ncode + j) * cw, py + 28, cw - 2, ch, fill='#ffffff', stroke=O, rx=2, dash=True)
                s.text(px + (ncode + j) * cw + cw / 2 - 1, py + 45, '无', size=10, anchor='middle', fill=O)
            s.text(px - 8, py + 46, '一份', size=11.5, anchor='end', weight='bold', fill=G)
            path(s, f'M{cx},{by + 40} V{py - 2}', T, sw=1.8)
            s.text(cx + 8, by + 64, '拷贝 ①：全系统只这一次', size=10.5, fill=T, weight='bold')
            # processes map the same physical code pages
            for lab, yp in (('进程 A', ya), ('进程 B', yb)):
                strip(s, sx, yp, ncode, 0, cw, ch, '#ffffff', None, code_dash=True, label=lab)
                for i in range(ncode):
                    s.text(sx + i * cw + cw / 2 - 1, yp + 17, '→', size=11, anchor='middle', fill=B)
                s.rect(sx + ncode * cw, yp, cw - 2, ch, fill=C['lorange'], stroke=R, rx=2, sw=1.8)
                s.text(sx + ncode * cw + cw / 2 - 1, yp + 17, '私', size=10.5, anchor='middle', fill=R, weight='bold')
            for i in (0, ncode // 2, ncode - 1):
                path(s, f'M{sx + i * cw + cw / 2 - 1},{py + 28 + ch} V{ya - 2}', B, sw=1.1, dash=True)
            path(s, f'M{sx + 2},{py + 28 + ch} C{sx - 40},{py + 140} {sx - 40},{yb - 20} {sx + 4},{yb - 2}', B, sw=1.1, dash=True)
            s.text(sx + ncode * cw / 2, ya - 14, 'PTE 只读，指向页缓存里同一物理页（虚线框 = 没有自己的页）', size=10.5, anchor='middle', fill=B)
            dxp = sx + ncode * cw + cw / 2 - 1
            ex = x + lw - 16
            path(s, f'M{x + lw - 40},{by + 20} H{ex} V{ya + 13} H{dxp + cw / 2 + 2}', R, sw=1.4)
            path(s, f'M{ex},{ya + 13} V{yb + 13} H{dxp + cw / 2 + 2}', R, sw=1.4)
            s.text(ex - 8, ya + 50, '清 .bss 尾：写缺页，页不在', size=10.5, fill=R, anchor='end')
            s.text(ex - 8, ya + 64, 'kalloc + 从块缓存读 ②③', size=10.5, fill=R, weight='bold', anchor='end')
            s.text(ex - 8, ya + 78, '数据页不进页缓存', size=10.5, fill=R, anchor='end')
        else:
            for lab, yp in (('进程 A', ya), ('进程 B', yb)):
                strip(s, sx, yp, ncode, ndata, cw, ch, C['lblue'], C['lorange'], label=lab)
                s.text(sx + (ncode + ndata) * cw / 2, yp + ch + 16, f'{npg} 页私有物理页（kalloc）', size=10.5, anchor='middle', fill=GR)
            lab = 'pread → read_at 拷到用户页' if tag == 'A' else '缺页 → file_fill_page 拷到新页'
            mid = sx + (ncode + ndata) * cw / 2
            path(s, f'M{mid - 60},{by + 40} V{ya - 2}', col, sw=1.8)
            ex = x + lw - 16
            path(s, f'M{x + lw - 40},{by + 20} H{ex} V{yb + 13} H{sx + (ncode + ndata) * cw + 2}', col, sw=1.8)
            s.text(mid - 52, by + 80, '拷贝 ①（进程 A）', size=11, fill=col, weight='bold')
            s.text(mid - 52, by + 96, lab, size=10.5, fill=col)
            s.text(mid - 52, by + 112, '先清零再覆盖' if tag == 'A' else '用到哪页拷哪页', size=10.5, fill=GR)
            s.text(ex - 8, ya + 66, '拷贝 ②（进程 B，', size=11, fill=col, weight='bold', anchor='end')
            s.text(ex - 8, ya + 82, '同样再拷一遍）', size=11, fill=col, weight='bold', anchor='end')
        # memory tally
        ty = yb + 80
        tally = {
            'A': (f'2 个进程：{2 * npg} 页；N 个进程：N × {npg} 页', R),
            'B': (f'2 个进程：最多 {2 * npg} 页（只算碰过的页）；N × ≤{npg}', P),
            'C': (f'2 个进程：{ncode} + 2 × {ndata} = {ncode + 2 * ndata} 页；N 个：{ncode} + N × {ndata}', G),
        }[tag]
        s.rect(x + 20, ty - 18, lw - 40, 30, fill=fill, stroke=col, rx=5)
        s.text(cx, ty + 2, tally[0], size=12.5, anchor='middle', weight='bold', fill=tally[1])

    # legend
    ly = y0 + 806
    s.rect(30, ly, 14, 14, fill=C['lblue'], stroke=B, rx=2)
    s.text(50, ly + 12, f'代码页（LOAD #1，{ncode} 页，只读可执行）', size=11.5)
    s.rect(330, ly, 14, 14, fill=C['lorange'], stroke=O, rx=2)
    s.text(350, ly + 12, f'数据页（LOAD #2：.dynamic .got .got.plt .data .bss，{ndata} 页，要写）', size=11.5)
    s.rect(760, ly, 14, 14, fill='#fff', stroke=B, rx=2, dash=True)
    s.text(780, ly + 12, '只有 PTE、没有自己的物理页', size=11.5)

    # comparison table
    ty = ly + 34
    rows = [
        ('', 'A 匿名内存 + pread（原 ld-xv6）', 'B 假设：文件映射 + 旧缺页', 'C 文件映射 + 页缓存（xv6 现在；Linux）'),
        ('VMA 记录', 'vm_file = 0，只知道「一段要清零的内存」', 'vm_file = libc.so，vm_pgoff = 页号', '同 B'),
        ('页的初始内容', '全 0；内容由 ld-xv6 用 pread 写进去', '文件对应页（内核缺页时读）', '文件对应页（页缓存里那一页）'),
        ('谁拷贝、何时拷', '用户态发起，mmap 后一次全拷', '内核缺页时，用到哪页拷哪页', '代码页读：不拷；数据页写缺页：kalloc + 读入'),
        ('每个进程拷几页', f'{npg}（含先清零 {npg} 页）', f'≤ {npg}（碰过的页）', f'{ndata}（只有被写的数据页）'),
        ('两个进程能否共用代码页', '不能：内核不知道两块匿名页内容相同', '不能：私有分支不查页缓存', '能：同一 (inode, 页号) 一份物理页'),
        ('内存紧张时', '只能换出到 swap（xv6 没有 swap）', '同 A', '没写过的页可直接丢，下次缺页再读文件（Linux）'),
        ('写入会不会回到文件', '不会', '不会（MAP_PRIVATE）', '不会（写的是副本）'),
        ('用户态要做的事', 'mmap + pread + 自己算段的位置', '预留镜像 + MAP_FIXED 数据段；清 .bss 尾', '同 B'),
    ]
    cws = [200, 520, 520, 560]
    rh = 26
    for i, row in enumerate(rows):
        xx = 30
        for j, cell in enumerate(row):
            hdr = i == 0 or j == 0
            colr = [None, R, P, G][j]
            bg = '#f3f5f7' if hdr else '#ffffff'
            s.rect(xx, ty + i * rh, cws[j], rh, fill=bg, stroke='#c8ccd0', rx=0)
            s.text(xx + 10, ty + i * rh + 18, cell, size=12 if hdr else 11.8,
                   weight='bold' if hdr else 'normal', fill=(colr if (i == 0 and colr) else '#222'))
            xx += cws[j]
    h = ty + len(rows) * rh + 24
    s.text(30, h - 6, '源码：user/ldso.c load_libc（A 是旧版，C 是现版）；kernel/mm/mmap.c __handle_mm_fault 私有文件分支 → shared_page_get + get_page，PTE 只读 + PTE_COW；vm.c cow_break → put_user_page。',
           size=10.5, fill=GR)
    out = os.path.join(OUT, 'anon-vs-filemap.svg')
    s.save(out, h + 8)
    txt = open(out).read().replace('<svg ', '<svg xml:space="preserve" ', 1)
    open(out, 'w').write(txt)
    print(out, npg, ncode, ndata)


if __name__ == '__main__':
    main()
