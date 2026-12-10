#!/usr/bin/env python3
"""From user malloc() to the kernel's kalloc() in xv6-aarch64.

  python3 tools/malloc_kalloc_svg.py  ->  doc/readme/images/malloc-kalloc.svg

Left: the three ways malloc() gets memory (free list, sbrk, anonymous
mmap), what the kernel does at call time (only reserve virtual space) and at
the first touch (page fault -> kalloc).  Right: malloc vs kmalloc vs kalloc.
"""
import os, sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from rpi3_sdio_wifi_svg import Svg, C  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, 'doc/readme/images')
W = 1640
B, O, R, G, GR, P, T, GOLD = C['blue'], C['orange'], C['red'], C['green'], C['gray'], C['purple'], C['teal'], C['gold']


def path(s, d, col, sw=1.6, dash=False):
    da = ' stroke-dasharray="6 4"' if dash else ''
    s.o(f'<path d="{d}" fill="none" stroke="{col}" stroke-width="{sw}"{da} marker-end="url(#ar)"/>')


def box(s, x, y, w, h, title, lines, col, fill, tsize=13.5):
    s.rect(x, y, w, h, fill=fill, stroke=col, rx=7, sw=1.6)
    s.text(x + 12, y + 22, title, size=tsize, weight='bold', fill=col, mono=title[:1].isascii())
    for i, t in enumerate(lines):
        s.text(x + 12, y + 44 + i * 19, t, size=11.5, fill='#333', mono=t[:1].isascii() and t[:1] != '(')


def main():
    s = Svg(W)
    s.text(W / 2, 34, '从用户 malloc 到内核 kalloc：内存是怎么一层层来的', size=21, anchor='middle', weight='bold')
    s.text(W / 2, 58, '调用 malloc 时内核只预订虚拟地址；第一次访问某页时，缺页处理才用 kalloc 拿一个物理页（xv6-aarch64，rpi3-lock）',
           size=12.5, anchor='middle', fill=GR)

    # columns
    AX, AW = 30, 220      # free-list hit
    BX, BW = 280, 330     # brk lane
    CX, CW = 640, 340     # mmap lane
    SX, SW = 1010, 200    # slab
    RX = 1240             # right panel

    # ---- user space ----
    s.rect(20, 76, 1200, 252, fill='#f4f8fe', stroke='#c9d7ea', rx=10)
    s.text(34, 96, '用户态 EL0：libc.so 里的 malloc（user/umalloc.c）', size=12.5, weight='bold', fill=B)
    my = 106
    box(s, 420, my, 400, 84, 'malloc(n)', ['① 先查空闲链表（free 回来的块都在这里）',
                                          '② 没有合适的块：n 小 → morecore；n 大 → mmap_alloc'],
        B, C['lblue'], tsize=15)
    ry = 222
    box(s, AX, ry, AW, 96, '命中：直接返回', ['从空闲块切一块', '不进内核', '不分配新的物理页'], G, C['lgreen'])
    box(s, BX, ry, BW, 96, 'morecore → sbrk(bytes)', ['n < mmap_threshold（128 KiB 起）',
                                                     '一次至少扩 4096 个 Header（64 KiB）',
                                                     '新块挂进空闲链表，再从中切'], B, C['lblue'])
    box(s, CX, ry, CW, 96, 'mmap_alloc → mmap(...)', ['mmap(0, len, PROT_READ|PROT_WRITE,',
                                                     '     MAP_PRIVATE|MAP_ANONYMOUS, -1, 0)',
                                                     'free 时 munmap，整块立刻归还'], O, C['lorange'])
    path(s, f'M440,{my + 84} C440,{my + 100} {AX + AW / 2},{my + 96} {AX + AW / 2},{ry}', G)
    path(s, f'M{BX + BW / 2},{my + 84} V{ry}', B)
    path(s, f'M800,{my + 84} C800,{my + 100} {CX + CW / 2},{my + 96} {CX + CW / 2},{ry}', O)
    s.text(AX + AW / 2 + 14, my + 104, '链表有块', size=11, fill=G)
    s.text(BX + BW / 2 + 8, my + 112, '小请求', size=11, fill=B)
    s.text(CX + CW / 2 + 8, my + 112, '大请求（≥ 阈值）', size=11, fill=O)

    # ---- EL0 / EL1 ----
    s.o(f'<line x1="20" y1="344" x2="1220" y2="344" stroke="#999" stroke-width="1.2" stroke-dasharray="8 5"/>')
    s.text(1214, 338, '用户态 EL0 ↑   svc 系统调用   内核 EL1 ↓', size=11, anchor='end', fill=GR)

    # ---- kernel, at call time ----
    ky = 384
    s.rect(20, 356, 1200, 166, fill='#fffaf0', stroke='#ecdcb5', rx=10)
    s.text(34, 376, '① 调用时：只预订虚拟地址，不分配物理页、不建 PTE', size=12.5, weight='bold', fill=GOLD)
    box(s, BX, ky, BW, 124, 'sys_sbrk → growproc', ['kernel/core/proc.c',
                                                   'vm->brk += n',
                                                   '只记下合法区间 start_brk..brk',
                                                   '返回旧 brk 给 malloc'], B, '#ffffff')
    box(s, CX, ky, CW, 124, 'do_mmap', ['kernel/mm/mmap.c',
                                       '找一段空闲虚拟地址',
                                       'kmem_cache_alloc(&vma_cache) → VMA',
                                       'vma_link 挂到进程，返回地址'], O, '#ffffff')
    box(s, SX, ky, SW, 124, 'slab（kmalloc 这层）', ['kernel/mm/slab.c',
                                                  '只给 VMA 结构体用',
                                                  '每个 slab 是一页，',
                                                  '也是从 kalloc 拿的'], P, C['lpur'], tsize=13)
    path(s, f'M{BX + BW / 2},{ry + 96} V{ky}', B, sw=1.8)
    path(s, f'M{CX + CW / 2},{ry + 96} V{ky}', O, sw=1.8)
    path(s, f'M{CX + CW},{ky + 82} H{SX}', P, sw=1.6)

    # ---- kernel, first touch ----
    fy = 600
    s.rect(20, 534, 1200, 202, fill='#fff6f6', stroke='#efcaca', rx=10)
    s.text(34, 554, '② 第一次读/写某一页：缺页', size=12.5, weight='bold', fill=R)
    s.text(34, 576, 'CPU 访问没有 PTE 的地址 → 数据中止 → trap.c usertrap → handle_user_mm_fault → __handle_mm_fault 按地址分发',
           size=11.5, fill='#333')
    box(s, BX, fy, BW, 124, '__handle_brk_fault', ['va 在 start_brk..brk 内？否则 SIGSEGV',
                                                  'mem = kalloc()',
                                                  'memset(mem, 0, PGSIZE)',
                                                  'PTE：用户读写、不可执行'], B, '#ffffff')
    box(s, CX, fy, CW, 124, '私有匿名 VMA 分支', ['va 在某个 VMA 内？否则 SIGSEGV',
                                                'mem = kalloc()',
                                                'memset(mem, 0, PGSIZE)',
                                                'PTE 按 VMA 权限（mmap.c:838）'], O, '#ffffff')
    path(s, f'M{BX + BW / 2},{ky + 124} V{fy}', B, sw=1.8, dash=True)
    path(s, f'M{CX + CW / 2},{ky + 124} V{fy}', O, sw=1.8, dash=True)
    s.text(BX + BW / 2 + 8, ky + 150, '首次访问（每页一次）', size=11, fill=B)
    s.text(CX + CW / 2 + 8, ky + 150, '首次访问；MAP_POPULATE 会提前做', size=11, fill=O)
    s.text(SX + 4, fy + 30, '只有被访问到的页', size=11.5, fill=R, weight='bold')
    s.text(SX + 4, fy + 50, '才占物理内存：', size=11.5, fill=R, weight='bold')
    s.text(SX + 4, fy + 72, '1 MB 只用了 3 页，', size=11.5, fill='#333')
    s.text(SX + 4, fy + 92, '就只占 3 页', size=11.5, fill='#333')

    # ---- kalloc ----
    ay = 770
    box(s, BX, ay, SX + SW - BX, 124, 'kalloc() → __alloc_pages(0)          kernel/mm/kalloc.c',
        ['rmqueue_pcplist：本 CPU 的空闲页列表，空了从伙伴系统批量补',
         '伙伴系统 zone：按 2^order 个连续页管理全部物理内存',
         '不够 → drain 各 CPU 列表 → pcache_reclaim 回收空闲缓存页再试 → 仍不够返回 0（VM_FAULT_OOM）',
         '返回 P2V(pa)：内核线性映射里的地址；填 PTE 时用 V2P 换回物理地址'], T, C['lteal'], tsize=15)
    path(s, f'M{BX + BW / 2},{fy + 124} V{ay}', T, sw=2)
    path(s, f'M{CX + CW / 2},{fy + 124} V{ay}', T, sw=2)
    path(s, f'M{SX + SW - 30},{ky + 124} V{ay}', P, sw=1.6, dash=True)
    s.text(SX + SW - 36, ay - 10, 'slab 用完时要新页', size=11, fill=P, anchor='end')
    s.text(30, ay + 30, '物理页', size=12.5, weight='bold', fill=T)
    s.text(30, ay + 50, '都从这里来', size=12.5, weight='bold', fill=T)

    # ---- right panel: three names ----
    s.rect(RX, 76, W - RX - 20, 818, fill='#fffdf3', stroke=GOLD, rx=10, sw=1.5)
    s.text(RX + 16, 104, '三个名字，三层东西', size=16, weight='bold', fill=GOLD)
    items = [
        ('malloc', B, ['用户态 libc 函数（user/umalloc.c）',
                       '管的是进程自己的虚拟地址：',
                       '在堆里切块、维护空闲链表',
                       '不够了才找内核：sbrk 或 mmap',
                       '返回用户虚拟地址']),
        ('kmalloc / kmem_cache_alloc', P, ['内核对象分配器（slab）',
                                           '给内核自己的小结构体：',
                                           'VMA、pcache_page、shm_object…',
                                           'kmalloc 32 B–2 KB，更大直接要页',
                                           '用户 malloc 不会直接用到它，',
                                           '只在 mmap 路径为 VMA 用一次']),
        ('kalloc / __alloc_pages', T, ['内核页分配器（伙伴系统）',
                                      '一次一个 4 KB 物理页',
                                      '用户页、页缓存页、slab 的页、',
                                      '页表页，全都从这里来']),
    ]
    y = 132
    for name, col, ls in items:
        s.rect(RX + 14, y, W - RX - 48, 34 + len(ls) * 20, fill='#ffffff', stroke=col, rx=6, sw=1.3)
        s.text(RX + 26, y + 22, name, size=13.5, weight='bold', fill=col, mono=True)
        for i, t in enumerate(ls):
            s.text(RX + 26, y + 44 + i * 20, t, size=11.5, fill='#333')
        y += 34 + len(ls) * 20 + 16
    s.text(RX + 16, y + 10, '前面说的「第一、二步」', size=13, weight='bold', fill=GOLD)
    for i, t in enumerate(['指的是用户态的 malloc：',
                           '① 查空闲链表；② 不够就 sbrk/mmap。',
                           '它既不是 kmalloc 也不是 kalloc，',
                           '只是 libc 里的函数名。',
                           '内核这边的「调用时 / 首次访问时」',
                           '是左图的 ① ② 两个横带。']):
        s.text(RX + 16, y + 34 + i * 20, t, size=11.5, fill='#3b2d00')

    h = 940
    s.text(30, h - 16, '源码：user/umalloc.c malloc/morecore/mmap_alloc；kernel/core/proc.c growproc；kernel/mm/mmap.c do_mmap / '
                       '__handle_mm_fault / __handle_brk_fault；kernel/mm/slab.c；kernel/mm/kalloc.c kalloc / __alloc_pages。',
           size=10.5, fill=GR)
    out = os.path.join(OUT, 'malloc-kalloc.svg')
    s.save(out, h)
    txt = open(out).read().replace('<svg ', '<svg xml:space="preserve" ', 1)
    open(out, 'w').write(txt)


if __name__ == '__main__':
    main()
