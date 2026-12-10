#!/usr/bin/env python3
"""exec maps the program and ld-xv6 from the page cache (readme section 25).

  python3 tools/exec_pcache_svg.py  ->  doc/readme/images/exec-pcache.svg

Two processes running /bin/cat.  Each image page either maps the shared
page-cache page of its file (read-only + PTE_COW) or is a private zeroed page
filled by loadseg.  Numbers are from user/_cat and user/ld-xv6.so.
"""
import os, sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from rpi3_sdio_wifi_svg import Svg, C  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, 'doc/readme/images')
W = 1700
B, O, R, G, GR, P, T, GOLD = C['blue'], C['orange'], C['red'], C['green'], C['gray'], C['purple'], C['teal'], C['gold']


def path(s, d, col, sw=1.6, dash=False):
    da = ' stroke-dasharray="6 4"' if dash else ''
    s.o(f'<path d="{d}" fill="none" stroke="{col}" stroke-width="{sw}"{da} marker-end="url(#ar)"/>')


def main():
    s = Svg(W)
    s.text(W / 2, 34, 'exec 走页缓存：主程序和 ld-xv6 的文件页直接映射，不再每个进程拷一份', size=21, anchor='middle', weight='bold')
    s.text(W / 2, 58, '两个进程都在跑 /bin/cat（数字取自 user/_cat 和 user/ld-xv6.so）；绿色虚线 = PTE 指向页缓存的页（只读 + PTE_COW），金色 = 私有页',
           size=12.5, anchor='middle', fill=GR)

    # ---------------- page cache in the middle ----------------
    MX, MW = 470, 420
    top = 90
    s.rect(MX, top, MW, 560, fill=C['lgreen'], stroke=G, rx=10, sw=1.8)
    s.text(MX + 16, top + 26, '页缓存 pcache（key = dev<<32 | inum）', size=14.5, weight='bold', fill=G)
    s.text(MX + 16, top + 46, 'pcache_exec_page(ip, 文件页号)：在 exec 的 ilock 下查找或填页', size=11.3, fill='#333')

    def cachepage(y, title, segs, note):
        s.rect(MX + 20, y, MW - 40, 170, fill='#ffffff', stroke=G, rx=6, sw=1.6)
        s.text(MX + 32, y + 22, title, size=13, weight='bold', fill=G, mono=True)
        bx, bw = MX + 32, MW - 64
        by = y + 36
        for off, end, lab, col, fill in segs:
            x0 = bx + bw * off / 0x1000
            x1 = bx + bw * end / 0x1000
            s.rect(x0, by, x1 - x0, 34, fill=fill, stroke=col, rx=2, sw=1)
            if x1 - x0 > 40:
                s.text((x0 + x1) / 2, by + 22, lab, size=10.5, anchor='middle', fill=col, weight='bold')
        for k, t in ((0, '0x000'), (0x800, '0x800'), (0x1000, '0x1000')):
            s.text(bx + bw * k / 0x1000, by + 50, t, size=9.5, anchor='middle', mono=True, fill=GR)
        for i, t in enumerate(note):
            s.text(MX + 32, y + 108 + i * 19, t, size=11.3, fill='#333')

    c1 = top + 64
    cachepage(c1, '/bin/cat 文件页 0', [
        (0, 0x4e8, '代码 + rodata', B, C['lblue']),
        (0x4e8, 0x658, '.data', GOLD, C['lyel']),
        (0x658, 0x1000, '文件其余字节（节头等）', GR, '#f4f4f4')],
        ['PT_LOAD #1：off 0, filesz 0x4e8（不到一页）',
         '映射它的 PTE：A、B 各 1 → mapcount 2',
         'page_count = 1（缓存）+ 2（两个 PTE）= 3'])
    c2 = c1 + 196
    cachepage(c2, '/lib/ld-xv6.so 文件页 0', [
        (0, 0xd86, '代码 + rodata', B, C['lblue']),
        (0xd88, 0xe68, '数据', GOLD, C['lyel']),
        (0xe68, 0x1000, '其余', GR, '#f4f4f4')],
        ['代码段（VA 0x2000）和数据段（VA 0x3000）都来自这一页',
         '数据页 ld.so 一写就 COW 复制走，只剩代码页共享',
         '最后 mapcount 2（A、B 的代码页）'])
    s.text(MX + 20, c2 + 200, '缓存持有自己的引用：被映射时 page_count ≥ 2，', size=11.3, fill='#333')
    s.text(MX + 20, c2 + 218, 'cow_break 一定复制，缓存页永远不被写', size=11.3, fill='#333')
    s.text(MX + 20, c2 + 240, '进程退出后 persist 页留在缓存，下次 exec 直接命中', size=11.3, fill='#333')

    # ---------------- processes ----------------
    rows = [
        ('0x0000', 'cat 代码页', 'cache', c1),
        ('0x1000', 'cat .data + .bss', 'priv', None),
        ('0x2000', 'ld-xv6 代码页', 'cache', c2),
        ('0x3000', 'ld-xv6 数据页', 'cow', c2),
        ('0x4000', '保护页（无 PTE_U）', 'guard', None),
        ('0x5000–0x8fff', '栈 4 页', 'priv', None),
    ]
    RH, ry0 = 78, 130

    def proc(x, w, name, side):
        s.rect(x, 90, w, 560, fill=C['lblue'], stroke=B, rx=10, sw=1.6)
        s.text(x + 14, 114, name, size=14.5, weight='bold', fill=B)
        for i, (va, lab, kind, cy) in enumerate(rows):
            y = ry0 + i * RH
            if kind == 'cache':
                f, c, l2 = '#ffffff', G, 'PTE → 缓存页，只读 + PTE_COW'
            elif kind == 'cow':
                f, c, l2 = C['lyel'], GOLD, 'exec 时 → 缓存页；ld.so 一写就 cow_break'
            elif kind == 'guard':
                f, c, l2 = '#eeeeee', GR, 'kalloc 清零，uvmclear 去掉 PTE_U'
            else:
                f, c, l2 = C['lyel'], GOLD, 'kalloc 清零'
            if va == '0x1000':
                l2 = '含 .bss：kalloc 清零 + loadseg 拷 0x170 字节'
            s.rect(x + 12, y, w - 24, RH - 12, fill=f, stroke=c, rx=5, sw=1.4,
                   dash=(kind == 'cache'))
            s.text(x + 22, y + 21, va, size=11.5, mono=True, fill='#333', weight='bold')
            s.text(x + 22 + (110 if len(va) < 8 else 120), y + 21, lab, size=12, weight='bold', fill=c)
            s.text(x + 22, y + 44, l2, size=11, fill='#333')
            if cy is not None:
                ty = cy + 60 + (12 if va == '0x3000' else 0) + (-12 if va == '0x2000' else 0)
                if side == 'L':
                    path(s, f'M{x + w - 12},{y + 33} C{x + w + 50},{y + 33} {MX - 40},{ty} {MX + 18},{ty}',
                         G if kind == 'cache' else GOLD, sw=1.8, dash=True)
                else:
                    path(s, f'M{x + 12},{y + 33} C{x - 50},{y + 33} {MX + MW + 40},{ty} {MX + MW - 18},{ty}',
                         G if kind == 'cache' else GOLD, sw=1.8, dash=True)
        s.text(x + 14, 90 + 560 - 14, 'libc.so 由 ld-xv6 mmap（第 21 节），不在这里', size=10.8, fill=GR)

    proc(30, 400, '进程 A：cat', 'L')
    proc(930, 400, '进程 B：cat', 'R')

    # ---------------- right panel ----------------
    RX, RW = 1360, W - 30 - 1360
    s.rect(RX, 90, RW, 560, fill='#fffdf3', stroke=GOLD, rx=10, sw=1.5)
    y = 116

    def section(title, col, lines):
        nonlocal y
        s.text(RX + 14, y, title, size=13.5, weight='bold', fill=col)
        for i, t in enumerate(lines):
            s.text(RX + 14, y + 22 + i * 19, t, size=11, fill='#333', mono=t[:1].isascii() and t[:1] != '(')
        y += 22 + len(lines) * 19 + 14
    section('哪些页映射缓存页', G, [
        'image_file_page() 全部满足：',
        '• 只属于一个 PT_LOAD，',
        '  没有别的段碰到这一页',
        '• (vaddr − off) 页对齐',
        '• 页内没有 .bss',
        '• 文件系统有稳定 inode 号',
        '  （FAT32 等全部拷贝）'])
    section('其余照旧', GOLD, [
        'kalloc 清零 → loadseg 拷入；',
        'loadseg 跳过 PTE_COW 的页'])
    section('相关改动', R, [
        'uvmunmap / growproc 缩小：',
        '  put_user_page',
        'uvmcopy（fork）：get_user_page',
        'PT_LOAD 表改用 kmalloc',
        '  （4 KB 内核栈曾溢出）',
        '/proc/meminfo: PcacheExecMap'])

    # ---------------- before / after ----------------
    ty = 670
    s.rect(30, ty, W - 60, 128, fill='#ffffff', stroke='#999', rx=8, sw=1.3)
    s.text(46, ty + 26, '改之前 → 改之后（每个 cat 进程，镜像 0x0000–0x3fff 四页）', size=14, weight='bold', fill='#222')
    cols = [('', 220), ('cat 代码', 220), ('cat .data/.bss', 220), ('ld-xv6 代码', 220), ('ld-xv6 数据', 220), ('私有页合计', W - 60 - 32 - 1100)]
    x = 46
    for t, w in cols:
        s.text(x + 8, ty + 54, t, size=12, weight='bold', fill='#333')
        x += w
    data = [('改之前', ['拷贝（私有）', '拷贝（私有）', '拷贝（私有）', '拷贝（私有）', '4 页']),
            ('改之后', ['共享缓存页', '拷贝（含 .bss）', '共享缓存页', 'COW 复制（ld.so 写）', '2 页，代码页全系统一份'])]
    for r, (k, vals) in enumerate(data):
        yy = ty + 78 + r * 26
        s.text(54, yy, k, size=12, weight='bold', fill=R if r == 0 else G)
        x = 46 + 220
        for i, v in enumerate(vals):
            col = G if '共享' in v else ('#333' if r == 0 else GOLD)
            s.text(x + 8, yy, v, size=12, fill=col, weight='bold' if '共享' in v else 'normal')
            x += cols[i + 1][1]

    h = ty + 128 + 40
    s.text(30, h - 14, '源码：kernel/fs/exec.c loadimage / image_file_page / loadseg；kernel/mm/mmap.c pcache_exec_page / get_user_page / put_user_page；'
                       'kernel/mm/vm.c uvmunmap / uvmcopy；kernel/core/proc.c growproc。', size=10.5, fill=GR)
    out = os.path.join(OUT, 'exec-pcache.svg')
    s.save(out, h)
    txt = open(out).read().replace('<svg ', '<svg xml:space="preserve" ', 1)
    open(out, 'w').write(txt)


if __name__ == '__main__':
    main()
