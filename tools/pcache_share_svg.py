#!/usr/bin/env python3
"""How one page of libc.so is shared through the page cache, step by step.

  python3 tools/pcache_share_svg.py  ->  doc/readme/images/pcache-share.svg

Follows libc text page 4 (printf, 0x4e8c) and data page 9 (file offset
0x9000, mapped at base+0xa000: .dynamic .got .got.plt .data .bss) through
mmap, faults, fork, copy-on-write and exit, with mapcount / page_count of
the cached frame after every step (kernel/mm/mmap.c, kernel/mm/vm.c).
"""
import os, sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from rpi3_sdio_wifi_svg import Svg, C  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, 'doc/readme/images')
W = 1860
B, O, R, G, GR, P, T, GOLD = C['blue'], C['orange'], C['red'], C['green'], C['gray'], C['purple'], C['teal'], C['gold']

# Each step: title, lines, processes {name: (p4, p9)} where target is a page id or
# None / '' (no VMA yet: '-'), pages [(id, kind, label)], counters, highlight set.
STEPS = [
    dict(t='mmap：ld-xv6 在进程 A（sh）里映射 libc.so',
         lines=['mmap(0, 0xb000, R|X, MAP_PRIVATE, fd, 0)',
                'mmap(base+0xa000, 0x1000, R|W, MAP_PRIVATE|MAP_FIXED, fd, 0x9000)',
                '只建两个 VMA：vm_file = libc.so，vm_pgoff = 0 / 9',
                '一个物理页都不分配，PTE 全空'],
         procs={'A': (None, None)}, pages=[], cnt=(None, None, 0, 0, 0), hl=set()),
    dict(t='A 先写数据页（清 .bss 尾部）→ 写缺页，页不在（cd17b70 时）',
         lines=['__handle_mm_fault：write = 1，私有分支',
                'kalloc → file_fill_page：块缓存 → 新页（拷贝）',
                'PTE 可写；这一页从一开始就是 A 私有的，',
                '不进页缓存（之后 relocate 直接写 .got.plt）'],
         procs={'A': (None, 'DA')}, pages=[('DA', 'priv', 'A 的数据页')], cnt=(None, None, 0, 0, 0), hl={'DA'}),
    dict(t='A 第一次执行 printf → 取指缺页，页缓存不命中',
         lines=['私有文件映射 + 读：shared_page_get(libc, 4)',
                '不命中：kalloc → file_fill_page → 插入哈希',
                'PG_pcache；page->freelist → pcache_page；get_page',
                'PTE 只读（VMA 不可写，无需 PTE_COW）；sync_icache_page'],
         procs={'A': ('P4', 'DA')}, pages=[('P4', 'cache', 'libc 第 4 页'), ('DA', 'priv', 'A 的数据页')],
         cnt=(1, 2, 1, 1, 1), hl={'P4'}),
    dict(t='进程 B（ls）执行 printf → 页缓存命中，不拷贝',
         lines=['B 的 ld-xv6 同样 mmap + 写数据页（得到私有 DB）',
                '取指缺页：shared_page_get 命中 → mapcount++',
                'get_page → page_count++',
                'B 的 PTE 指向同一物理页：两进程共用一份代码'],
         procs={'A': ('P4', 'DA'), 'B': ('P4', 'DB')},
         pages=[('P4', 'cache', 'libc 第 4 页'), ('DA', 'priv', 'A 的数据页'), ('DB', 'priv', 'B 的数据页')],
         cnt=(2, 3, 1, 1, 2), hl={'P4'}),
    dict(t='B fork 出 C → dup_mmap 复制 PTE',
         lines=['代码页 P4：get_user_page → page_count++，mapcount++',
                '数据页 DB：get_page，B、C 的 PTE 都改成 RO + PTE_COW',
                '（普通的 fork 写时复制，cow_stat.shared++）',
                '还是一份代码页、一份 B 的数据页'],
         procs={'A': ('P4', 'DA'), 'B': ('P4', 'DB*'), 'C': ('P4', 'DB*')},
         pages=[('P4', 'cache', 'libc 第 4 页'), ('DA', 'priv', 'A 的数据页'), ('DB', 'cow', 'DB（B、C 共用）')],
         cnt=(3, 4, 1, 1, 2), hl={'DB'}),
    dict(t='C 写自己的 .data → cow_break 复制数据页',
         lines=['DB 的 page_count = 2 > 1：kalloc + memmove → DC',
                'C 的 PTE 改指 DC、可写；put_user_page(DB)',
                'DB 不是缓存页：只 put_page（B 独占，下次写原地复用）',
                '代码页 P4 不受影响'],
         procs={'A': ('P4', 'DA'), 'B': ('P4', 'DB*'), 'C': ('P4', 'DC')},
         pages=[('P4', 'cache', 'libc 第 4 页'), ('DA', 'priv', 'A 的数据页'), ('DB', 'priv', 'B 的数据页'),
                ('DC', 'priv', 'C 的数据页')],
         cnt=(3, 4, 1, 1, 2), hl={'DC'}),
    dict(t='A 退出 → zap_range 拆掉 A 的 PTE',
         lines=['P4：put_user_page → put_page（page_count−1）',
                '      再 pcache_put（mapcount−1），还有人映射，留着',
                'DA：put_user_page → put_page → 归零释放',
                '页缓存里仍是这一页，B、C 继续用'],
         procs={'B': ('P4', 'DB*'), 'C': ('P4', 'DC')},
         pages=[('P4', 'cache', 'libc 第 4 页'), ('DB', 'priv', 'B 的数据页'), ('DC', 'priv', 'C 的数据页')],
         cnt=(2, 3, 1, 1, 2), hl={'P4'}),
    dict(t='B、C 也退出 → 最后一个映射消失，页离开页缓存',
         lines=['最后一次 pcache_put：mapcount = 0 → 从哈希摘下',
                'pcache_free：清 PG_pcache、freelist；kfree',
                '此时 page_count = 1（只剩缓存自己那一份），kfree 合法',
                '下一个进程再用 printf，会重新 file_fill_page（PcacheFilled+1）'],
         procs={}, pages=[], cnt=(0, 0, 0, 1, 2), hl=set()),
]


def path(s, d, col, sw=1.5, dash=False):
    da = ' stroke-dasharray="6 4"' if dash else ''
    s.o(f'<path d="{d}" fill="none" stroke="{col}" stroke-width="{sw}"{da} marker-end="url(#ar)"/>')


def main():
    s = Svg(W)
    s.text(W / 2, 34, '页缓存共享的过程：libc 第 4 页（printf）怎样被三个进程共用，数据页怎样各自私有', size=21,
           anchor='middle', weight='bold')
    s.text(W / 2, 58, 'P4 = libc.so 文件第 4 页（.text，printf @ 0x4e8c）；D* = 文件第 9 页映射到 base+0xa000 的数据页'
                      '（.dynamic .got .got.plt .data .bss）。右栏是每一步之后 P4 的计数。', size=12.5, anchor='middle', fill=GR)

    X1, X2, X3 = 30, 640, 1450        # text | diagram | counters
    RH, y = 168, 80
    # column headers
    s.text(X1 + 10, y + 14, '步骤与内核动作', size=13, weight='bold', fill=GR)
    s.text(X2 + 10, y + 14, '进程的 PTE → 物理页', size=13, weight='bold', fill=GR)
    s.text(X3 + 10, y + 14, 'P4 的计数（之后）', size=13, weight='bold', fill=GR)
    y += 24
    pcx = {'A': X2 + 20, 'B': X2 + 280, 'C': X2 + 540}
    for k, st in enumerate(STEPS):
        top = y + k * RH
        s.rect(X1, top, W - 60, RH - 10, fill='#ffffff', stroke='#c8ccd0', rx=7)
        # step text
        s.o(f'<circle cx="{X1 + 22}" cy="{top + 22}" r="13" fill="{B}"/>')
        s.text(X1 + 22, top + 27, str(k + 1), size=13, anchor='middle', fill='#fff', weight='bold')
        s.text(X1 + 44, top + 27, st['t'], size=13.5, weight='bold')
        for i, t in enumerate(st['lines']):
            s.text(X1 + 44, top + 52 + i * 22, t, size=11.5, mono=t[:1].isascii() and t[:1] != ' ', fill='#333')
        # diagram
        pages = st['pages']
        ppos = {}
        cache_x, priv_x0 = X2 + 20, X2 + 280
        for pid, kind, lab in pages:
            if kind == 'cache':
                x = cache_x
            else:
                idx = {'DA': 0, 'DB': 1, 'DC': 2}[pid]
                x = priv_x0 + idx * 175
            py = top + 100
            fill = {'cache': C['lgreen'], 'priv': C['lorange'], 'cow': C['lyel']}[kind]
            stroke = {'cache': G, 'priv': O, 'cow': GOLD}[kind]
            sw = 2.6 if pid in st['hl'] else 1.3
            w = 230 if kind == 'cache' else 160
            s.rect(x, py, w, 44, fill=fill, stroke=stroke, rx=5, sw=sw)
            s.text(x + 10, py + 18, pid + '  ' + lab, size=11.8, weight='bold', fill=stroke)
            sub = {'cache': '页缓存页 PG_pcache', 'priv': '私有页（kalloc）', 'cow': '私有页，B、C RO+COW 共用'}[kind]
            s.text(x + 10, py + 36, sub, size=10.5, fill=GR)
            ppos[pid] = (x, py, w)
        if not st['procs']:
            s.text(X2 + 20, top + 60, '（没有进程映射 libc 的这两页）', size=12, fill=GR)
        for name, (p4, p9) in st['procs'].items():
            bx = pcx[name]
            s.rect(bx, top + 14, 230, 50, fill=C['lblue'], stroke=B, rx=5)
            s.text(bx + 8, top + 30, f'进程 {name}' + {'A': '（sh）', 'B': '（ls）', 'C': '（B 的子进程）'}[name],
                   size=11.5, weight='bold', fill=B)
            for j, tgt in enumerate((p4, p9)):
                sx = bx + 8 + j * 112
                lab = ('p4 ' if j == 0 else 'p9 ') + ('空' if tgt is None else ('RO' if j == 0 else
                       ('RO+COW' if tgt.endswith('*') else 'RW')))
                s.rect(sx, top + 37, 104, 20, fill='#ffffff', stroke=B, rx=3, dash=tgt is None)
                s.text(sx + 52, top + 51, lab, size=10.5, anchor='middle', mono=True)
                if tgt:
                    tid = tgt.rstrip('*')
                    px, py, pw = ppos[tid]
                    tx = px + pw / 2 + (sx - bx - 60) * 0.25 + {'A': -30, 'B': 0, 'C': 30}[name] * (tid == 'P4' or tid == 'DB')
                    col = G if tid == 'P4' else O
                    path(s, f'M{sx + 52},{top + 57} C{sx + 52},{top + 80} {tx},{top + 76} {tx},{py - 2}', col, sw=1.6,
                         dash=tid == 'P4')
        # counters
        mc, pc, pcache, filled, priv = st['cnt']
        s.rect(X3, top + 8, W - 30 - X3 - 8, RH - 26, fill='#f7f9fb', stroke='#d5d9de', rx=5)
        rows = [('mapcount(P4)', '—' if mc is None else str(mc), '映射 P4 的 PTE 数'),
                ('page_count(P4)', '—' if pc is None else str(pc), '1（缓存）+ 私有 PTE 数'),
                ('PageCache', str(pcache), '/proc/meminfo，页'),
                ('PcacheFilled', str(filled), '累计读入缓存'),
                ('PcachePrivMap', str(priv), '累计命中/建立私有映射')]
        for i, (a, v, note) in enumerate(rows):
            yy = top + 32 + i * 25
            s.text(X3 + 14, yy, a, size=11.5, mono=True, fill='#333')
            s.text(X3 + 160, yy, v, size=13, weight='bold', fill=G if i < 2 else B, mono=True)
            s.text(X3 + 190, yy, note, size=10.5, fill=GR)

    # bottom notes
    ny = y + len(STEPS) * RH + 6
    s.rect(30, ny, W - 60, 150, fill=C['lyel'], stroke=GOLD, rx=7)
    s.text(46, ny + 26, '要点', size=14, weight='bold', fill='#5a4100')
    notes = [
        '• 只读的代码页：第一个用到它的进程把它读进页缓存，之后的进程缺页时只是让 PTE 指向它，mapcount / page_count 各加 1，不拷贝。',
        '• 私有 PTE 多持一个页引用，所以 page_count ≥ 2：若某进程对一个「先读后写」的私有文件页（RO + PTE_COW 的缓存页）写入，cow_break 看到',
        '  page_count > 1 一定复制，然后 put_user_page 同时减 page_count 和 mapcount——缓存页本身永远不会被私有写入改动。',
        '• 第 2 步是 cd17b70 时的行为。现在按 Linux do_cow_fault：写缺页先把文件第 9 页读进页缓存，再复制出私有页（PcacheFilled、PcachePrivCopy 各 +1）；私有页仍每个进程一份。',
        '• 第 8 步是 cd17b70 时的行为；现在 ext2/xv6fs 文件的页在最后一个映射消失后作为干净的空闲页留在缓存里，内存不够时才由 pcache_reclaim 回收。',
    ]
    for i, t in enumerate(notes):
        s.text(46, ny + 52 + i * 20, t, size=11.8, fill='#3b2d00')
    h = ny + 150 + 34
    s.text(30, h - 12, '源码：kernel/mm/mmap.c __handle_mm_fault / shared_page_get / put_user_page / get_user_page / '
                       'pcache_put / pcache_free / dup_mmap / zap_range；kernel/mm/vm.c cow_break；user/ldso.c load_libc。',
           size=10.5, fill=GR)
    out = os.path.join(OUT, 'pcache-share.svg')
    s.save(out, h)
    txt = open(out).read().replace('<svg ', '<svg xml:space="preserve" ', 1)
    open(out, 'w').write(txt)


if __name__ == '__main__':
    main()
