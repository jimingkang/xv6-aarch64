#!/usr/bin/env python3
"""Page cache (pcache, mm/mmap.c) vs. buffer cache (bcache, fs/bio.c).

  python3 tools/pcache_vs_bcache_svg.py  ->  doc/readme/images/pcache-vs-bcache.svg

Left: where each cache sits between the disk and a process, following one
page of /lib/libc.so (ext2, 4 KiB blocks) and one read() call.  Right: the
two caches side by side.
"""
import os, sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from rpi3_sdio_wifi_svg import Svg, C  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, 'doc/readme/images')
W = 1820
B, O, R, G, GR, P, T, GOLD = C['blue'], C['orange'], C['red'], C['green'], C['gray'], C['purple'], C['teal'], C['gold']


def path(s, d, col, sw=1.6, dash=False):
    da = ' stroke-dasharray="6 4"' if dash else ''
    s.o(f'<path d="{d}" fill="none" stroke="{col}" stroke-width="{sw}"{da} marker-end="url(#ar)"/>')


def box(s, x, y, w, h, title, lines, col, fill, tsize=14):
    s.rect(x, y, w, h, fill=fill, stroke=col, rx=7, sw=1.6)
    s.text(x + 14, y + 23, title, size=tsize, weight='bold', fill=col)
    for i, t in enumerate(lines):
        s.text(x + 14, y + 46 + i * 19, t, size=11.6, mono=t[:1].isascii() and not t.startswith('('), fill='#333')


def pill(s, cx, y, t, col, fill='#fff7d6'):
    w = sum(7.2 if ord(ch) < 128 else 12 for ch in t) + 14
    s.rect(cx - w / 2, y, w, 17, fill=fill, stroke=col, rx=8, sw=1.3)
    s.text(cx, y + 12.5, t, size=10.8, anchor='middle', weight='bold', fill=col)


def cells(s, x, y, n, cw, ch, fill, stroke, labels=None, dash=False):
    for i in range(n):
        s.rect(x + i * cw, y, cw - 3, ch, fill=fill, stroke=stroke, rx=2, dash=dash)
        if labels:
            s.text(x + i * cw + (cw - 3) / 2, y + ch / 2 + 4, labels[i], size=10, anchor='middle', mono=True)


def main():
    s = Svg(W)
    s.text(W / 2, 34, '页缓存 pcache 与块缓存 bcache：两层缓存，各管一件事', size=21, anchor='middle', weight='bold')
    s.text(W / 2, 58, '左：/lib/libc.so 的一页从磁盘到进程（③ mmap 缺页，⑤⑥⑦ read/write）；黄色标签跟踪 libc 第 1 页：v1 原内容，v2 = ⑥ 写后，v1\' = B 的私有副本；右：逐项对比',
           size=12.5, anchor='middle', fill=GR)

    # ---------------- left: layers ----------------
    L, LW = 30, 900
    # processes
    py = 86
    box(s, L, py, 280, 128, '进程 A：/bin/ls', ['mmap(libc.so, MAP_PRIVATE)', 'PTE → 页缓存的页（只读）',
                                                '读这些地址：普通 load，不进内核'], B, C['lblue'])
    box(s, L + 310, py, 280, 128, '进程 B：/bin/sh', ['mmap(libc.so, MAP_PRIVATE)', 'PTE → 同一个物理页',
                                                  '写 .got.plt → 写时复制成私有页'], B, C['lblue'])
    # C's calls and the kernel hooks 603ee74 added behind each of them
    s.rect(L + 620, py, 280, 128, fill=C['lpur'], stroke=P, rx=7, sw=1.6)
    s.text(L + 634, py + 23, '进程 C：read / write 文件', size=14, weight='bold', fill=P)
    for i, (a_, b_) in enumerate([('read/pread', '→ pcache_read ⑤'),
                                  ('write/pwrite', '→ file_write_at ⑥'),
                                  ('', '→ pcache_write_refresh ⑦'),
                                  ('ftruncate/O_TRUNC', '→ pcache_truncate')]):
        s.text(L + 634, py + 46 + i * 19, a_, size=11.2, mono=True, fill='#333')
        s.text(L + 886, py + 46 + i * 19, b_, size=11.2, mono=True, fill=P if i == 0 else (R if i < 3 else O),
               anchor='end', weight='bold')
    s.text(L + 634, py + 122, '内核入口：603ee74 加的调用点', size=10, fill=GR)
    # syscall/fault boundary
    s.o(f'<line x1="{L}" y1="{py + 150}" x2="{L + LW}" y2="{py + 150}" stroke="#999" stroke-dasharray="8 5"/>')
    s.text(L + 850, py + 145, '用户态 EL0 ↑   内核 EL1 ↓', size=11, anchor='end', fill=GR)

    # pcache
    cy = py + 196
    s.rect(L, cy, 590, 250, fill=C['lgreen'], stroke=G, rx=8, sw=1.8)
    s.text(L + 14, cy + 25, '页缓存 pcache', size=15, weight='bold', fill=G)
    s.text(L + 450, cy + 25, 'kernel/mm/mmap.c', size=12, mono=True, fill=G)
    cells(s, L + 24, cy + 40, 6, 74, 40, '#ffffff', G, ['ls 0', 'ls 1', 'libc 0', 'libc 2', 'libc 9', 'libc 1'])
    s.text(L + 24, cy + 102, '哈希：(key = dev<<32|inum, index = 文件内页号) → struct pcache_page；单位 4 KB 物理页', size=11.2, fill='#333')
    s.text(L + 24, cy + 121, 'PTE 可以直接指向这些页', size=11.2, fill='#333')
    for i, t in enumerate(['inode=libc', 'idx 1', 'idx 2', 'idx 3', 'idx 9', 'inode=ls']):
        pass
    s.text(L + 24, cy + 146 - 2, 'pcache_page { key, index, pa, mapcount }', size=11.2, mono=True, fill=G)
    s.text(L + 24, cy + 165, 'mapcount = 映射这页的 PTE 数（共享 + 私有）', size=11.2, fill='#333')
    s.text(L + 24, cy + 184, 'struct page：flags |= PG_pcache，freelist → pcache_page', size=11.2, fill='#333')
    s.text(L + 24, cy + 203, '私有 PTE 另持一个页引用：page_count = 1 + 私有 PTE 数', size=11.2, fill='#333')
    s.text(L + 24, cy + 222, 'mapcount = 0 后仍留着（空闲、干净）；内存不够时 pcache_reclaim 回收', size=11.2, fill='#333')
    s.text(L + 24, cy + 241, 'mmap 和 read()/write() 共用：write() 写穿到文件系统后刷新缓存页', size=11.2, fill=R, weight='bold')

    # version tags for libc page 1 (see the timeline at the bottom)
    pill(s, L + 24 + 5 * 74 + 35.5, cy + 74, 'v1 → v2', GOLD)
    s.rect(L + 24 + 5 * 74, cy + 40, 71, 40, fill='none', stroke=GOLD, rx=2, sw=2)
    pill(s, L + 222, py + 6, '看到 v1 → v2', GOLD)
    pill(s, L + 310 + 222, py + 6, "写过后 v1'", O, C['lorange'])
    pill(s, L + 620 + 238, py + 6, 'buf=快照', P, C['lpur'])

    # private copy box (B's GOT)
    s.rect(L + 620, cy + 40, 280, 120, fill=C['lorange'], stroke=O, rx=7, sw=1.4)
    s.text(L + 634, cy + 63, '私有页（kalloc）', size=13.5, weight='bold', fill=O)
    s.text(L + 634, cy + 85, '进程 B 写 GOT → cow_break', size=11.4, fill='#333')
    s.text(L + 634, cy + 104, '复制页缓存的页 → 新页', size=11.4, fill='#333')
    s.text(L + 634, cy + 123, 'put_user_page：mapcount−1', size=11.4, fill='#333')
    s.text(L + 634, cy + 142, '不再属于页缓存', size=11.4, fill=GR)

    # bcache
    by = cy + 290
    s.rect(L, by, LW, 200, fill=C['lteal'], stroke=T, rx=8, sw=1.8)
    s.text(L + 14, by + 25, '块缓存 bcache（kernel/fs/bio.c）', size=15, weight='bold', fill=T)
    s.text(L + 14, by + 46, '链表 + LRU：(dev, blockno) → struct buf；固定 NBUF = 64 个，每个占一页', size=11.6, fill='#333')
    s.text(L + 14, by + 65, '块大小随设备：512 B（整卡扇区）、1 KB（xv6fs）、4 KB（ext2 根分区）', size=11.6, fill='#333')
    cells(s, L + 24, by + 82, 10, 84, 40, '#ffffff', T,
          ['inode', 'bitmap', 'dir', 'libc b0', 'libc b1', 'libc b2', 'log', 'sb', 'libc b9', '…'])
    s.text(L + 24, by + 145, 'bread → 用（持 buf 的 sleeplock）→ brelse；brelse 后这个 buf 随时可能装别的块', size=11.2, fill='#333')
    s.text(L + 24, by + 164, '所有文件系统 I/O 都经过它：read/write、目录、inode、位图、日志、file_fill_page', size=11.2, fill='#333')
    s.text(L + 24, by + 183, '不能映射给进程：内核只能短暂借用，所以要拷到页缓存的页或用户 buf', size=11.2, fill=R, weight='bold')

    # disk
    dy = by + 230
    s.rect(L, dy, LW, 58, fill=C['lgray'], stroke=GR, rx=8, sw=1.4)
    s.text(L + 14, dy + 24, '磁盘：SD 卡 mmcblk0p3（ext2）', size=14, weight='bold')
    s.text(L + 14, dy + 45, '/lib/libc.so 186440 字节 = 46 个 4 KB 块；块号由 inode 的块映射给出', size=11.6, fill='#333')
    pill(s, L + 760, dy + 20, '第 1 页：v1 → v2（⑥ 写穿）', GOLD)
    pill(s, L + 850, cy + 50, "v1'", O, '#ffffff')
    s.rect(L + 24 + 4 * 84, by + 82, 81, 40, fill='none', stroke=GOLD, rx=2, sw=2)
    pill(s, L + 24 + 4 * 84 + 40.5, by + 114, 'v1 → v2', GOLD)

    # arrows
    path(s, f'M{L + 120},{dy - 2} V{by + 202}', GR)
    s.text(L + 126, dy - 10, '① bread：不命中才读盘（DMA/PIO）', size=11, fill=GR)
    # bcache -> pcache via file_fill_page
    # libc b1 (block cache) -> libc 1 (page cache): the miss path of ③ and ⑤
    fx = L + 24 + 4 * 84 + 40
    path(s, f'M{fx},{by + 82} V{by - 34} H{L + 440} V{cy + 252}', T, sw=2)
    s.text(fx - 10, by - 22, '② 不命中才填页：read_at 读块缓存', size=11.4, fill=T, weight='bold', anchor='end')
    s.text(fx - 10, by - 7, 'libc b1 → libc 1（拷贝）', size=11.4, fill=T, weight='bold', anchor='end')
    # pcache -> processes A and B (PTE, no copy)
    ax = L + 24 + 2 * 74 + 35
    bx = L + 24 + 5 * 74 + 35
    path(s, f'M{bx - 16},{cy + 40} C{bx - 16},{cy - 10} {ax},{cy - 40} {ax},{py + 130}', G, sw=2, dash=True)
    path(s, f'M{bx},{cy + 40} C{bx},{py + 175} {L + 450},{py + 175} {L + 450},{py + 130}', G, sw=2, dash=True)
    s.text(ax - 10, cy - 22, '③ 读缺页：PTE 直接', size=11.4, fill=G, weight='bold', anchor='end')
    s.text(ax - 10, cy - 6, '指向缓存页（不拷贝）', size=11.4, fill=G, weight='bold', anchor='end')
    # B write -> private copy
    # B stores to a read-only cached page: cow_break copies it into a new
    # private page (cache page -> copy), and B's store goes to the copy.
    path(s, f'M{bx + 26},{cy + 40} C{L + 520},{cy + 6} {L + 640},{cy + 10} {L + 670},{cy + 38}', O, sw=1.8, dash=True)
    s.text(L + 612, cy + 4, '④ 复制', size=11.4, fill=O, weight='bold', anchor='middle')
    path(s, f'M{L + 545},{py + 130} C{L + 560},{py + 180} {L + 780},{py + 200} {L + 780},{cy + 38}', O, sw=1.8)
    s.text(L + 772, cy - 30, '④ B 写 GOT：cow_break 先复制缓存页，', size=11.4, fill=O, weight='bold', anchor='end')
    s.text(L + 772, cy - 15, 'B 的写入落到私有页（PTE 改指它）', size=11, fill=O, anchor='end')
    # read() path for C
    rx = L + 24 + 4 * 84 + 40
    # runs under the private-page box and up its right side, label on the line
    path(s, f'M{L + 24 + 5 * 74 + 71},{cy + 60} H{L + 605} V{cy + 172} H{L + 908} V{py + 150} H{L + 880} V{py + 130}', P, sw=2)
    s.text(L + 618, cy + 190, '⑤ fread / filepread → pcache_read', size=11.4, fill=P, weight='bold')
    s.text(L + 618, cy + 206, '   命中：钉住后拷到 buf；不命中先经 ② 填页', size=11, fill=P)
    # write(): write through to the buffer cache, then refresh cached pages
    path(s, f'M{L + 900},{py + 100} H{L + 918} V{by + 30} H{L + 902}', R, sw=2)
    s.text(L + 910, by - 22, '⑥ file_write_at（ilock）→ write_at', size=11.4, fill=R, weight='bold', anchor='end')
    s.text(L + 910, by - 7, '写穿：块缓存 → 日志/磁盘', size=11, fill=R, anchor='end')
    path(s, f'M{L + 640},{by - 2} V{cy + 225} H{L + 592}', R, sw=2)
    s.text(L + 650, cy + 240, '⑦ pcache_write_refresh（ilock 下）：', size=11.4, fill=R, weight='bold')
    s.text(L + 650, cy + 255, '把写到的已缓存页从文件重读', size=11, fill=R)

    # ---------------- right: comparison ----------------
    X = L + LW + 30
    TW = W - X - 30
    rows = [
        ('', '块缓存 bcache', '页缓存 pcache'),
        ('源码', 'kernel/fs/bio.c', 'kernel/mm/mmap.c'),
        ('缓存的是', '块设备上的一个块', '文件（或共享匿名对象）的一页'),
        ('索引', '(dev, blockno)', '(dev, inum, 页号) / shm_object'),
        ('单位', '设备块：512 B / 1 KB / 4 KB', '4 KB 物理页'),
        ('容量', '固定 NBUF = 64，LRU 复用', '不固定：占空闲内存，不够时回收'),
        ('生命周期', 'brelse 后可被别的块复用', '截断/删除/卸载或回收时释放'),
        ('使用者', '元数据 + 文件数据的底层', 'mmap 和普通文件 read/write'),
        ('能否映射给进程', '不能（内核临时借用）', '能（PTE 指向它）'),
        ('并发', '每个 buf 一把 sleeplock', '多个 PTE 同时只读映射'),
        ('写回磁盘', 'bwrite / 日志提交', '共享脏页：msync、munmap、exit'),
        ('在谁之上', '块设备驱动（blkdev）', '块缓存（经 read_at 读入）'),
        ('Linux 对应', 'buffer_head（只剩元数据）', 'page cache（read 也走它）'),
    ]
    cw0 = 150
    cw1 = (TW - cw0) / 2
    rh = 31
    ty = 90
    for i, row in enumerate(rows):
        xx = X
        for j, cell in enumerate(row):
            w = cw0 if j == 0 else cw1
            hdr = i == 0 or j == 0
            bg = '#f3f5f7' if hdr else ('#ffffff')
            if i == 0 and j == 1:
                bg = C['lteal']
            if i == 0 and j == 2:
                bg = C['lgreen']
            s.rect(xx, ty + i * rh, w, rh, fill=bg, stroke='#c8ccd0', rx=0)
            col = '#222'
            if i == 0:
                col = [None, T, G][j] or '#222'
            s.text(xx + 10, ty + i * rh + 20, cell, size=12.5 if hdr else 11.6, weight='bold' if hdr else 'normal',
                   fill=col, mono=(i > 0 and j > 0 and cell[:1].isascii() and cell[:1].isalpha()))
            xx += w

    # notes under the table
    ny = ty + len(rows) * rh + 30
    s.rect(X, ny, TW, 330, fill=C['lyel'], stroke=GOLD, rx=7)
    s.text(X + 14, ny + 26, '要点', size=14, weight='bold', fill='#5a4100')
    notes = [
        '• 层次：磁盘 → 块缓存 → 页缓存 → PTE。页缓存的内容是',
        '  从块缓存拷过来的（file_fill_page），它在块缓存之上。',
        '• 块缓存的 buf 只是内核的临时借用：brelse 之后可能被',
        '  换成别的块，所以不能让进程的 PTE 指向它。',
        '• 页缓存的页是稳定的物理页：同一 (inode, 页号) 全系统',
        '  一份，多个进程的 PTE 可以同时指向它。libc 代码因此',
        '  只占一份内存（/proc/meminfo 的 PageCache）。',
        '• 私有映射读时共享缓存页（只读 + PTE_COW），写时',
        '  cow_break 复制出私有页，缓存页本身永远不被改。',
        '• read()/write() 也走页缓存（xv6fs、ext2 的普通文件）：',
        '  read 从缓存页拷出；write 写穿到文件系统，再刷新缓存页，',
        '  所以 mmap 与 read/write 看到同一份数据。',
        '• 文件数据仍会在块缓存里再存一份（Linux 的块缓存只管元数据）。',
    ]
    for i, t in enumerate(notes):
        s.text(X + 14, ny + 52 + i * 21, t, size=11.8, fill='#3b2d00')

    # ---------------- bottom: how 4, 5, 6/7 interact on one cached page ----------------
    y0 = max(dy + 58, ny + 330) + 10
    PW = W - 60
    cols = [('时刻 / 动作', 330), ('缓存页（页缓存里那一页）', 250), ('进程 A（PTE 指向缓存页）', 250),
            ('进程 B（私有映射）', 300), ('⑤ C 的 read() 读到', 210), ('文件（块缓存 / 磁盘）', PW - 32 - 1340)]
    rows = [
        ('t0  开始：A、B 都只读过这一页（③）', ['v1', 'v1', 'v1（PTE 指向缓存页）', 'v1', 'v1'], [0, 0, 0, 0, 0]),
        ('t1  ④ B 写这一页：cow_break', ['v1（不变）', 'v1', "v1'（自己的私有副本）", 'v1', 'v1'], [0, 0, 2, 0, 0]),
        ('t2  ⑥ C write() 写穿 → ⑦ 刷新缓存页', ['v2', 'v2（同一物理页，立刻看到）', "v1'（看不到 v2）", '—', 'v2'], [1, 1, 2, 0, 1]),
        ('t3  ⑤ C read()', ['v2', 'v2', "v1'", 'v2', 'v2'], [1, 1, 2, 1, 1]),
        ('对照：B 若在 t1 没写这一页', ['v2', 'v2', 'v2（仍指向缓存页，跟随文件）', 'v2', 'v2'], [1, 1, 1, 1, 1]),
    ]
    rh = 30
    ph = 70 + rh * (len(rows) + 1) + 70
    s.rect(30, y0, PW, ph, fill='#ffffff', stroke=P, rx=8, sw=1.6)
    s.text(46, y0 + 28, '④ ⑤ ⑥ ⑦ 的关系：它们作用在同一个缓存页上（以 libc 的某一页为例，假设有人写这个文件）',
           size=15, weight='bold', fill=P)
    s.text(46, y0 + 50, 'v1 = 原内容，v2 = C 用 write() 写进文件的新内容，v1\' = B 自己写过的私有副本', size=11.8, fill=GR)
    ty0 = y0 + 62
    x = 46
    for name, w in cols:
        s.rect(x, ty0, w, rh, fill=C['lpur'], stroke='#c8b5e0', rx=0, sw=1)
        s.text(x + 10, ty0 + 20, name, size=12, weight='bold', fill=P)
        x += w
    fills = ['#ffffff', C['lgreen'], C['lorange']]
    for r, (act, vals, kinds) in enumerate(rows):
        yy = ty0 + rh * (r + 1)
        x = 46
        col0 = R if '⑥' in act else (O if '④' in act else (P if '⑤' in act else '#333'))
        s.rect(x, yy, cols[0][1], rh, fill='#fafafa', stroke='#ddd', rx=0, sw=1)
        s.text(x + 10, yy + 20, act, size=11.8, fill=col0, weight='bold' if col0 != '#333' else 'normal')
        x += cols[0][1]
        for (name, w), v, k in zip(cols[1:], vals, kinds):
            s.rect(x, yy, w, rh, fill=fills[k], stroke='#ddd', rx=0, sw=1)
            s.text(x + 10, yy + 20, v, size=11.8, fill='#222', mono=v[:2].isascii() and v[:1] != '—')
            x += w
    ly = ty0 + rh * (len(rows) + 1) + 24
    for i, t in enumerate([
            '• ④ 的写入只落在 B 的私有页：不进缓存页，不进文件，A 和 ⑤ 都看不到；B 从此和文件「脱钩」，⑥ 之后也看不到 v2。',
            '• ⑥ 写进文件后 ⑦ 立刻刷新缓存页：凡是 PTE 还指向缓存页的映射（A、没写过这页的 B）马上看到 v2，之后的 ⑤ read 也读到 v2。',
            '• 这正是 MAP_PRIVATE 的语义，user/pcachetest.c 测的就是它：私有映射在自己写之前跟随文件，写之后保留自己的副本。']):
        s.text(46, ly + i * 20, t, size=11.8, fill='#333')

    # ---------------- bottom 2: 4 and 6 change the same byte x ----------------
    y1 = y0 + ph + 16
    cards = [
        ('1  先 ④ 后 ⑥', O, C['lorange'], [
            'B 看到 x = b，其余字节停在 v1',
            '  （④ 那一刻的快照，新旧混合）',
            '文件、缓存页、A、⑤ read：x = c',
            '两边都「成功」，没有报错',
            'B 退出 / munmap：私有页丢掉，',
            '  b 从未进过文件']),
        ('2  先 ⑥ 后 ④', O, C['lorange'], [
            '⑦ 已把缓存页刷成 v2',
            '④ 复制的是 v2，再写 x = b',
            'B：x = b，其余是 v2',
            '其他人：x = c',
            '结论同 1：同一位置，',
            '  B 看自己的值，别人看文件的']),
        ('3  ④ ⑥ 同时发生', R, C['lred'], [
            'cow_break 复制时，⑦ 正在刷新',
            '→ 副本可能半新半旧（v1/v2 混合）',
            '复制完 B 才写 x，所以 B 的 x 一定是 b',
            'Linux 也不保证 mmap 与 write()',
            '  之间的原子性',
            '（xv6 这两段的锁未逐行核对）']),
        ('4  若 B 用 MAP_SHARED', P, C['lpur'], [
            'B、C 改的是同一个缓存页：真正在争',
            '后写的赢：C 后写 → ⑦ 只重读',
            '  写到的范围，x = c',
            'B 后写 → x = b，写回时覆盖文件里的 c',
            '没有锁、没有冲突检测：',
            '  要协调得靠 flock / fcntl 锁']),
        ('5  实例：运行时覆盖 libc.so', G, C['lgreen'], [
            'cp 原地写同一文件（= ⑥）：',
            '  已 COW 的页（GOT）不变',
            '  未写过的代码页立刻换成新指令',
            '  → 一半旧代码一半新代码，易崩溃',
            '正确做法：写新文件再 rename：',
            '  新 inode = 新 key，旧进程不受影响']),
    ]
    gap = 12
    cw = (PW - 32 - gap * (len(cards) - 1)) / len(cards)
    chh = 44 + 6 * 21 + 14
    ph2 = 62 + chh + 20
    s.rect(30, y1, PW, ph2, fill='#ffffff', stroke=O, rx=8, sw=1.6)
    s.text(46, y1 + 28, '如果 ④ 和 ⑥ 改的是同一个位置 x：B 往 x 写 b，C 用 write() 往 x 写 c，原值 a',
           size=15, weight='bold', fill=O)
    s.text(46, y1 + 50, '不会冲突，也不会合并：B 的副本和文件各存一个值；B 写的值只在 B 的内存里，永远不进文件',
           size=11.8, fill=GR)
    for i, (t, col, fill, ls) in enumerate(cards):
        x = 46 + i * (cw + gap)
        s.rect(x, y1 + 62, cw, chh, fill=fill, stroke=col, rx=6, sw=1.3)
        s.text(x + 10, y1 + 62 + 24, t, size=13, weight='bold', fill=col)
        for j, l in enumerate(ls):
            s.text(x + 10, y1 + 62 + 48 + j * 21, l, size=11.3, fill='#222')

    # ---------------- bottom 3: B's private page vs C's buf ----------------
    y2 = y1 + ph2 + 16
    crow = [
        ('典型数据', '程序镜像：共享库 / 可执行文件的 .data、GOT', '用户态数据：配置、文本、日志、管道 / socket 里的数据'),
        ('接口的承诺', 'mmap(MAP_PRIVATE)：这段地址就是文件内容，写的只属于你', 'read(fd, buf, n)：把这 n 个字节放进你给的内存'),
        ('谁触发复制', '硬件：写只读 PTE → 权限缺页 → cow_break', '程序：显式调用 read()，内核 either_copyout'),
        ('什么时候复制', '第一次写这一页时；只读就永远不复制（零拷贝）', '每次调用都立刻复制，只读也要复制'),
        ('复制多少', '整整一页 4 KB，只复制被写的页', '恰好 n 字节，文件任意偏移'),
        ('复制到哪', 'kalloc 新页，装进同一个虚拟地址（程序察觉不到）', '程序事先准备的 buf：堆、栈、任意地址'),
        ('复制前', '这个地址就是缓存页本身，所有进程共用一个物理页', 'buf 与文件无关'),
        ('文件之后被 ⑥ 改', '写过的页：不变（快照）；没写过的页：跟着变', '不变（快照），要再 read() 一次'),
        ('内存归谁', '文件 VMA 里的匿名页，munmap / 退出时 kfree', 'malloc 或栈管理，与文件无关'),
        ('换成另一种会怎样', '改用 read()：每个进程各拷一份，失去「全系统一份」', '改用 COW：buf 不一定页对齐、n 不一定整页；且共享的缓存页会被 ⑦ 改掉，不再是快照'),
    ]
    rh2 = 26
    c0, c1 = 150, (PW - 32 - 150) / 2
    ph3 = 62 + rh2 * (len(crow) + 1) + 42
    s.rect(30, y2, PW, ph3, fill='#ffffff', stroke=B, rx=8, sw=1.6)
    s.text(46, y2 + 28, 'B 的私有页 vs C 的 buf：都是从缓存页复制出来的一份，但用法完全不同', size=15, weight='bold', fill=B)
    s.text(46, y2 + 50, '一个是 COW 按需复制（程序镜像），一个是 read() 立刻复制（用户态数据）', size=11.8, fill=GR)
    ty2 = y2 + 62
    hdr = [('', c0, '#f3f3f3', '#333'), ('B 的私有页（④ cow_break）', c1, C['lorange'], O),
           ('C 的 buf（⑤ read()）', c1, C['lpur'], P)]
    x = 46
    for t, w, f, col in hdr:
        s.rect(x, ty2, w, rh2, fill=f, stroke='#ddd', rx=0, sw=1)
        s.text(x + 10, ty2 + 18, t, size=12.5, weight='bold', fill=col)
        x += w
    for r, (k, vb, vc) in enumerate(crow):
        yy = ty2 + rh2 * (r + 1)
        s.rect(46, yy, c0, rh2, fill='#fafafa', stroke='#ddd', rx=0, sw=1)
        s.text(56, yy + 18, k, size=11.8, weight='bold', fill='#333')
        for j, v in enumerate((vb, vc)):
            x = 46 + c0 + j * c1
            s.rect(x, yy, c1, rh2, fill='#fff9f3' if j == 0 else '#fbf7ff', stroke='#ddd', rx=0, sw=1)
            s.text(x + 10, yy + 18, v, size=11.6, fill='#222')
    ly2 = ty2 + rh2 * (len(crow) + 1) + 24
    s.text(46, ly2, '选择：多进程共享、大部分只读、按需访问 → mmap（MAP_PRIVATE，少量写靠 COW）；'
                    '小文件、顺序扫描、要快照、读完就转换、管道 / socket → read()；修改要写回或要别的进程看到 → MAP_SHARED 或 write()。',
           size=11.8, fill='#333')

    h = y2 + ph3 + 40
    s.text(30, h - 14, '源码：kernel/fs/bio.c bread/brelse；kernel/mm/mmap.c shared_page_get / file_fill_page / put_user_page / '
                       'pcache_read / pcache_write_refresh / pcache_reclaim；kernel/fs/file.c file_write_at；'
                       'kernel/mm/vm.c cow_break；include/kernel/param.h NBUF。', size=10.5, fill=GR)
    out = os.path.join(OUT, 'pcache-vs-bcache.svg')
    s.save(out, h)
    txt = open(out).read().replace('<svg ', '<svg xml:space="preserve" ', 1)
    open(out, 'w').write(txt)


if __name__ == '__main__':
    main()
