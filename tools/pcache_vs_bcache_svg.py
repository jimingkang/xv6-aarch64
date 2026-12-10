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


def cells(s, x, y, n, cw, ch, fill, stroke, labels=None, dash=False):
    for i in range(n):
        s.rect(x + i * cw, y, cw - 3, ch, fill=fill, stroke=stroke, rx=2, dash=dash)
        if labels:
            s.text(x + i * cw + (cw - 3) / 2, y + ch / 2 + 4, labels[i], size=10, anchor='middle', mono=True)


def main():
    s = Svg(W)
    s.text(W / 2, 34, '页缓存 pcache 与块缓存 bcache：两层缓存，各管一件事', size=21, anchor='middle', weight='bold')
    s.text(W / 2, 58, '左：/lib/libc.so 的一页怎样从磁盘到达进程；右：两者逐项对比；下：read()/write() 经过页缓存的过程（xv6-aarch64，rpi3-lock）',
           size=12.5, anchor='middle', fill=GR)

    # ---------------- left: layers ----------------
    L, LW = 30, 900
    # processes
    py = 86
    box(s, L, py, 280, 128, '进程 A：/bin/ls', ['mmap(libc.so, MAP_PRIVATE)', 'PTE → 页缓存的页（只读）',
                                                'read(fd, buf, n) → buf 在自己的页'], B, C['lblue'])
    box(s, L + 310, py, 280, 128, '进程 B：/bin/sh', ['mmap(libc.so, MAP_PRIVATE)', 'PTE → 同一个物理页',
                                                  '写 .got.plt → 写时复制成私有页'], B, C['lblue'])
    box(s, L + 620, py, 280, 128, '进程 C：cat /lib/libc.so', ['read(fd, buf, 4096)', '不 mmap，也经过页缓存：',
                                                           '缓存页 → buf（不命中才读块缓存）'], P, C['lpur'])
    # syscall/fault boundary
    s.o(f'<line x1="{L}" y1="{py + 150}" x2="{L + LW}" y2="{py + 150}" stroke="#999" stroke-dasharray="8 5"/>')
    s.text(L + 850, py + 145, '用户态 EL0 ↑   内核 EL1 ↓', size=11, anchor='end', fill=GR)

    # pcache
    cy = py + 196
    s.rect(L, cy, 590, 250, fill=C['lgreen'], stroke=G, rx=8, sw=1.8)
    s.text(L + 14, cy + 25, '页缓存 pcache', size=15, weight='bold', fill=G)
    s.text(L + 450, cy + 25, 'kernel/mm/mmap.c', size=12, mono=True, fill=G)
    cells(s, L + 24, cy + 40, 6, 74, 40, '#ffffff', G, ['ls 0', 'ls 1', 'libc 0', 'libc 1', 'libc 2', 'libc 9'])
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

    # arrows
    path(s, f'M{L + 120},{dy - 2} V{by + 202}', GR)
    s.text(L + 126, dy - 10, '① bread：不命中才读盘（DMA/PIO）', size=11, fill=GR)
    # bcache -> pcache via file_fill_page
    fx = L + 24 + 3 * 84 + 40
    path(s, f'M{fx},{by + 82} V{cy + 252}', T, sw=2)
    s.text(fx - 10, by - 24, '② file_fill_page → read_at', size=11.4, fill=T, weight='bold', anchor='end')
    s.text(fx - 10, by - 8, '块缓存 → 页缓存（拷贝）', size=11.4, fill=T, weight='bold', anchor='end')
    # pcache -> processes A and B (PTE, no copy)
    ax = L + 24 + 2 * 74 + 35
    bx = L + 24 + 3 * 74 + 35
    path(s, f'M{ax},{cy + 40} V{py + 130}', G, sw=2, dash=True)
    path(s, f'M{bx},{cy + 40} C{bx},{py + 175} {L + 450},{py + 175} {L + 450},{py + 130}', G, sw=2, dash=True)
    s.text(ax - 10, cy - 22, '③ 读缺页：PTE 直接', size=11.4, fill=G, weight='bold', anchor='end')
    s.text(ax - 10, cy - 6, '指向缓存页（不拷贝）', size=11.4, fill=G, weight='bold', anchor='end')
    # B write -> private copy
    path(s, f'M{L + 540},{py + 128} C{L + 560},{py + 190} {L + 720},{py + 170} {L + 740},{cy + 38}', O, sw=1.8)
    s.text(L + 752, cy + 10, '④ 写：COW', size=11.4, fill=O, weight='bold')
    # read() path for C
    rx = L + 24 + 4 * 84 + 40
    path(s, f'M{L + 590},{cy + 150} H{L + 605} V{cy + 22} H{L + 870} V{py + 130}', P, sw=2)
    s.text(L + 618, cy + 190, '⑤ read()：缓存页 → 用户 buf', size=11.4, fill=P, weight='bold')
    s.text(L + 618, cy + 208, '（不命中时先经块缓存填进缓存页）', size=11, fill=P)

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

    # ---------------- bottom: read()/write() through the page cache ----------------
    y0 = max(dy + 58, ny + 330) + 10
    PW = W - 60
    s.rect(30, y0, PW, 536, fill='#ffffff', stroke=P, rx=8, sw=1.8)
    s.text(46, y0 + 28, '⑥ read() / write() 经过页缓存的过程（603ee74 起；xv6fs、ext2 的普通文件）', size=16, weight='bold', fill=P)
    s.text(46, y0 + 50, 'mmap 和 read/write 用同一份缓存页；FAT32、procfs、netfs 按路径命名、没有稳定 inode 号，仍走旧路径（read_at 直接读块缓存）',
           size=11.8, fill=GR)
    flows = [
        ('读', P, C['lpur'], [
            ('1  read(fd, buf, n)', ['generic_file_fread（read）', 'filepread（pread）', 'ireadlock(ip)：inode 读锁']),
            ('2  pcache_read', ['普通文件 + 有 inode 号？', '否 → PCACHE_NOCACHE，', '    回到旧路径 read_at', 'n 截到文件尾']),
            ('3  逐页查缓存', ['key = dev<<32 | inum', 'index = off / 4096', '命中：get_page 钉住', '→ PcacheReadHit+1']),
            ('4  不命中：填一页', ['kalloc + file_fill_locked', 'read_at：块缓存 → 新页', '（块缓存不命中才读盘）', 'insert：mapcount 0, persist']),
            ('5  拷给用户', ['either_copyout：页 → buf', 'put_page 松开', '下一页重复 3–5', 'ireadunlock；返回字节数']),
        ]),
        ('写', R, C['lred'], [
            ('1  write(fd, buf, n)', ['generic_file_fwrite', 'filepwrite（pwrite）', '→ file_write_at']),
            ('2  加锁', ['begin_op（xv6fs 日志事务）', 'ilock(ip)：inode 写锁', '读者、缺页填页都被挡住', '按日志容量分块循环']),
            ('3  写穿', ['f_op->write_at', '用户 buf → 块缓存', '→ 日志 / 磁盘', '文件变大则更新 size']),
            ('4  刷新缓存页', ['pcache_write_refresh', '只处理已在缓存的页：', 'read_at 把写到的范围重读', '不在缓存的页不管']),
            ('5  解锁', ['iunlock；end_op', '映射这页的进程立刻看到', '之后的 read 也读到新内容', 'mmap 写回时源页=缓存页，跳过']),
        ]),
    ]
    bw = (PW - 16 - 40 - 4 * 22 + 12 - 16) / 5   # last box ends 16 px inside the panel
    for k, (tag, col, fill, steps) in enumerate(flows):
        yy = y0 + 70 + k * 172
        s.rect(46, yy, 30, 150, fill=fill, stroke=col, rx=5)
        s.text(61, yy + 82, tag, size=15, anchor='middle', weight='bold', fill=col)
        for i, (t, ls) in enumerate(steps):
            x = 46 + 40 + i * (bw + 22)
            s.rect(x, yy, bw - 12, 150, fill=fill, stroke=col, rx=6, sw=1.3)
            s.text(x + 10, yy + 22, t, size=12.6, weight='bold', fill=col, mono=t[3:4].isascii())
            for j, l in enumerate(ls):
                s.text(x + 10, yy + 46 + j * 23, l, size=11.2, fill='#222', mono=l[:1].isascii() and l.strip()[:1].isascii())
            if i < 4:
                path(s, f'M{x + bw - 12},{yy + 75} H{x + bw + 8}', col, sw=1.6)
    # lifecycle row
    ly = y0 + 70 + 2 * 172
    s.rect(46, ly, PW - 32, 100, fill=C['lgreen'], stroke=G, rx=6, sw=1.3)
    s.text(60, ly + 24, '缓存页的寿命', size=13.5, weight='bold', fill=G)
    life = [
        '• 最后一个映射消失、文件也关了，页仍留在缓存里（persist：干净、空闲），下次 read/mmap 直接命中。',
        '• 失效：ftruncate / O_TRUNC 丢掉新文件尾之后的页（还被映射的清零超出部分）；删除文件（iput 时 nlink = 0）丢掉全部页；卸载文件系统丢掉该设备的页。',
        '• 回收：__alloc_pages 分配失败 → pcache_reclaim 丢掉 mapcount = 0 且 page_count = 1 的页再试（PcacheReclaim）；被钉住或被映射的页不动。',
    ]
    for i, t in enumerate(life):
        s.text(60, ly + 48 + i * 20, t, size=11.6, fill='#1f3d1f')

    h = y0 + 536 + 40
    s.text(30, h - 14, '源码：kernel/fs/bio.c bread/brelse；kernel/mm/mmap.c shared_page_get / file_fill_page / put_user_page / '
                       'pcache_read / pcache_write_refresh / pcache_reclaim；kernel/fs/file.c file_write_at；'
                       'kernel/mm/vm.c cow_break；include/kernel/param.h NBUF。', size=10.5, fill=GR)
    out = os.path.join(OUT, 'pcache-vs-bcache.svg')
    s.save(out, h)
    txt = open(out).read().replace('<svg ', '<svg xml:space="preserve" ', 1)
    open(out, 'w').write(txt)


if __name__ == '__main__':
    main()
