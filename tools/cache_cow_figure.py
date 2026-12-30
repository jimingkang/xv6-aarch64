#!/usr/bin/env python3
"""Draw doc/readme/images/bcache-pcache-cow.svg.

Top: the two caches as layers.  read / mmap / exec come in through the page
cache (mm/mmap.c pcache), which fills a missing page through the
filesystem's read_at -> readi -> bread, i.e. through the block cache
(fs/bio.c bcache).  write and the filesystem's own metadata go straight to
the block cache; write then refreshes any cached page.  FAT32 bypasses both.

Bottom: one page-cache page through exec -> fork -> a store, with its page
count and mapcount, beside an anonymous page for contrast.

Run: python3 tools/cache_cow_figure.py
"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from epoll_comm_figure import (  # noqa: E402
    Svg, W, BLUE, BLUEF, YEL, YELF, GRAY, GRAYF, PUR, PURF, RED, GREEN, LOCK)

OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'doc',
                   'readme', 'images', 'bcache-pcache-cow.svg')
INK = '#24292f'
REDF = '#ffebe9'
GREENF = '#dafbe1'
TEAL, TEALF = '#0a7d8c', '#e0f5f7'


def box(s, x, y, w, h, c, f, title, lines=(), size=12.5, sw=2):
    s.rect(x, y, w, h, f, c, sw=sw, rx=7)
    s.text(x + 12, y + 22, title, size=size, bold=True, fill=c)
    for i, t in enumerate(lines):
        col = INK
        if isinstance(t, tuple):
            t, col = t
        s.text(x + 12, y + 42 + i * 18, t, size=11.5, fill=col)


def chip(s, x, y, w, t1, t2, c, f='#fff', h=42):
    s.rect(x, y, w, h, f, c, sw=1.5, rx=5)
    s.text(x + w / 2, y + 17, t1, size=11, bold=True, anchor='middle', fill=c,
           mono=True)
    s.text(x + w / 2, y + 34, t2, size=10.5, anchor='middle', fill=GRAY)


def vlabel(s, x, y, t, c):
    s.add(f'<text x="{x}" y="{y}" font-size="11" fill="{c}" text-anchor="middle" '
          f'font-family="PingFang SC, sans-serif" '
          f'transform="rotate(-90 {x} {y})">{t}</text>')


def layers(s, y0):
    s.text(40, y0, '一、两层缓存：页缓存在上，块缓存在下', size=16, bold=True)
    ey = y0 + 16
    # entries above the page cache
    ent = [
        ('read(fd)', BLUE, BLUEF, ['generic_file_fread', '→ ireadlock → pcache_read']),
        ('mmap 文件', PUR, PURF, ['缺页 handle_mm_fault：SHARED 映射', '缓存页；PRIVATE 映射成 RO+COW']),
        ('exec', GREEN, GREENF, ['PT_LOAD 的整页', '→ pcache_exec_page → RO+COW']),
    ]
    for k, (t, c, f, ls) in enumerate(ent):
        x = 45 + k * 330
        box(s, x, ey, 310, 74, c, f, t, ls)
        s.line(x + 155, ey + 74, x + 155, ey + 118, c,
               {BLUE: 'ab', PUR: 'ap', GREEN: 'ag'}[c], sw=2)
    s.text(45 + 165, ey + 100, '命中：直接拷给用户', size=11, fill=BLUE)
    s.text(375 + 165, ey + 100, '映射同一个物理页', size=11, fill=PUR)
    s.text(705 + 165, ey + 100, '所有运行者共享', size=11, fill=GREEN)
    # right column: write and metadata
    box(s, 1080, ey, 275, 74, RED, REDF, 'write(fd)',
        ['file_write_at：begin_op', '→ ilock → writei（直写）'])
    box(s, 1080, ey + 104, 275, 92, YEL, YELF, '文件系统自己',
        ['balloc 位图、inode 块、目录、', '间接块、超级块、日志',
         ('只走块缓存，不进页缓存', GRAY)])

    # page cache
    py = ey + 120
    s.rect(45, py, 970, 190, TEALF, TEAL, sw=2.5, rx=8)
    s.text(60, py + 24, '页缓存 pcache（kernel/mm/mmap.c）：文件里的一页，4 KiB，可以直接映射给进程',
           size=14, bold=True, fill=TEAL)
    s.text(60, py + 44, f'{LOCK} pcache.lock（spinlock，管哈希表）· 填页时不持它，持 inode 的 i_rwsem，'
           '填完再查一次 · 1024 个哈希桶，键 (key, index)', size=11.5, fill=GRAY)
    chips_ = [
        ('(dev<<32|inum, 3)', 'sh 的第 3 页 · mapcount 2', TEAL),
        ('(dev<<32|inum, 0)', 'ls 的第 0 页 · idle', GRAY),
        ('(dev<<32|inum, 7)', 'data.db · read 缓存的', TEAL),
        ('(shm_object, 0)', '共享匿名 / /dev/zero', PUR),
    ]
    for k, (a, b, c) in enumerate(chips_):
        chip(s, 60 + k * 238, py + 58, 226, a, b, c)
    s.text(60, py + 126, 'idle 页：最后一个映射没了还留着；write 是直写、脏页在 munmap 时写回，所以它一定干净。',
           size=11.5)
    s.text(60, py + 146, 'kalloc 分不到页 → pcache_reclaim 丢 idle 页（kalloc.c:307）；truncate、unlink、umount 主动清掉。',
           size=11.5)
    s.text(60, py + 166, '不进页缓存：目录；FAT32、procfs、netfs 的 read（没有稳定 inode 号）。', size=11.5,
           fill=GRAY)

    # page cache -> block cache
    by = py + 270
    s.line(300, py + 190, 300, by - 2, TEAL, 'ab', sw=2.4)
    s.text(312, py + 212, '未命中才往下：file_fill_locked / pcache_get_pinned', size=11.5,
           fill=TEAL, bold=True)
    s.text(312, py + 230, '→ f_op->read_at → readi / ext2 读 → bread → memmove 到缓存页',
           size=11.5, fill=TEAL)
    s.text(312, py + 248, '同一段文件数据在两层里各有一份', size=11, fill=GRAY)

    # write lane down the gap, refresh dashed back into the page cache
    s.path(f'M1080 {ey + 37} H1045 V{by + 40} H1018', RED, sw=2)
    s.line(1030, by + 40, 1018, by + 40, RED, 'ar', sw=2)
    vlabel(s, 1036, by - 40, 'writei → log_write', RED)
    s.path(f'M1045 {py + 150} H1018', RED, sw=1.6, dash='5 3')
    s.line(1026, py + 150, 1017, py + 150, RED, 'ar', sw=1.6)
    s.text(1010, py + 186, '← write 之后 pcache_write_refresh：重新 read_at 盖掉缓存页',
           size=11, fill=RED, anchor='end')
    # metadata lane
    s.path(f'M1217 {ey + 196} V{by + 100} H1018', YEL, sw=2)
    s.line(1030, by + 100, 1018, by + 100, YEL, 'ay', sw=2)

    # block cache
    s.rect(45, by, 970, 150, YELF, YEL, sw=2.5, rx=8)
    s.text(60, by + 24, '块缓存 bcache（kernel/fs/bio.c）：一个磁盘块，NBUF = 64 个，共 256 KiB，只在内核里用',
           size=14, bold=True, fill=YEL)
    s.text(60, by + 44, f'{LOCK} bcache.lock（spinlock：LRU 链表、refcnt，短）· {LOCK} b->lock（sleeplock：'
           '块内容，持着它睡等 I/O）', size=11.5, fill=GRAY)
    bufs = [('blk 1', '超级块'), ('blk 58', '位图'), ('blk 32', 'inode 块'),
            ('blk 812', '目录'), ('blk 2077', '文件数据'), ('log 3', '日志 · bpin')]
    s.text(60, by + 84, 'head →', size=11.5, mono=True, bold=True)
    for k, (a, b) in enumerate(bufs):
        x = 112 + k * 130
        chip(s, x, by + 60, 116, a, b, RED if k == 5 else YEL)
        if k:
            s.line(x - 14, by + 81, x - 2, by + 81, GRAY, 'agr', sw=1.2)
    s.text(900, by + 78, '← 最近用的', size=11, fill=GRAY)
    s.text(900, by + 96, 'LRU 尾回收', size=11, fill=GRAY)
    s.text(60, by + 126, 'bread(dev, blockno)：命中 refcnt++；未命中从 LRU 尾找 refcnt == 0 的回收 → blk_rw 读盘 → brelse 移到头部',
           size=11.5)
    s.text(60, by + 144, '日志：log_write 用 bpin 钉住改过的块，end_op 提交（先写日志区，再写回原处）后才放开',
           size=11.5, fill=GRAY)

    # driver / disk
    dy = by + 200
    s.line(300, by + 150, 300, dy - 2, YEL, 'ay', sw=2.4)
    s.text(312, by + 178, 'blk_rw：持 b->lock 睡着等 I/O 完成', size=11.5, fill=YEL)
    s.rect(45, dy, 970, 50, GRAYF, GRAY, sw=2, rx=8)
    s.text(60, dy + 30, '块设备驱动：blkdev → virtio_disk / sdhost / sd（spinlock，与中断共享）→ 磁盘、SD 卡',
           size=12.5, bold=True)
    box(s, 1080, dy - 20, 275, 70, PUR, PURF, 'FAT32（fat32.c）',
        ['sdsector 直接读写，自带暂存页，', ('两层缓存都不经过', GRAY)])
    s.line(1080, dy + 25, 1018, dy + 25, PUR, 'ap', sw=2)
    return dy + 50


def panel(s, x, y, w, h, title, c, cache, page, ptes, newpage, notes, meminfo):
    s.rect(x, y, w, h, '#fff', c, sw=2, rx=8)
    s.text(x + 12, y + 24, title, size=13, bold=True, fill=c)
    # cache holder
    cy = y + 42
    if cache:
        s.rect(x + 12, cy, 120, 52, TEALF, TEAL, sw=1.5, rx=5)
        s.text(x + 72, cy + 20, '页缓存', size=11.5, bold=True, fill=TEAL, anchor='middle')
        s.text(x + 72, cy + 38, '(sh, 3) 持 1 个', size=10.5, fill=GRAY, anchor='middle')
        s.line(x + 132, cy + 26, x + w - 142, cy + 26, TEAL, 'ab', sw=1.6)
    else:
        s.rect(x + 12, cy, 120, 52, GRAYF, GRAY, sw=1, rx=5, dash='4 3')
        s.text(x + 72, cy + 22, '不在页缓存', size=11, fill=GRAY, anchor='middle')
        s.text(x + 72, cy + 38, '堆 / 栈的页', size=10.5, fill=GRAY, anchor='middle')
    # physical page P
    pt, pc, pcol = page
    s.rect(x + w - 140, cy, 128, 52, '#fff', pcol, sw=2.2, rx=5)
    s.text(x + w - 76, cy + 20, pt, size=11.5, bold=True, anchor='middle', mono=True)
    s.text(x + w - 76, cy + 40, pc, size=11, anchor='middle', fill=pcol, bold=True)
    # new page P'
    if newpage:
        nt, nc = newpage
        s.rect(x + w - 140, y + 186, 128, 52, GREENF, GREEN, sw=2.2, rx=5)
        s.text(x + w - 76, y + 206, nt, size=11.5, bold=True, anchor='middle', mono=True)
        s.text(x + w - 76, y + 226, nc, size=11, anchor='middle', fill=GREEN, bold=True)
    # PTEs
    for k, (t, flags, target, fc) in enumerate(ptes):
        py = y + 120 + k * 66
        s.rect(x + 12, py, 120, 46, BLUEF, BLUE, sw=1.5, rx=5)
        s.text(x + 72, py + 19, t, size=11.5, bold=True, anchor='middle')
        s.text(x + 72, py + 36, flags, size=10.5, anchor='middle', fill=fc, mono=True)
        if target == 'P':
            s.line(x + 132, py + 23, x + w - 142, cy + 46, BLUE, 'ab', sw=1.6)
        elif target == "P'":
            s.line(x + 132, py + 23, x + w - 142, y + 212, GREEN, 'ag', sw=1.6)
    yy = y + 262
    for t in notes:
        col = INK
        if isinstance(t, tuple):
            t, col = t
        s.text(x + 12, yy, t, size=11.5, fill=col)
        yy += 18
    s.rect(x + 8, y + h - 32, w - 16, 24, GRAYF, '#d0d7de', rx=4)
    s.text(x + 16, y + h - 15, '/proc/meminfo：' + meminfo, size=11, fill=GRAY, mono=True)


def cow(s, y0):
    s.text(40, y0, '二、进程创建里的写时复制：同一个缓存页经过 exec → fork → 写', size=16,
           bold=True)
    s.text(40, y0 + 22, 'count = 物理页的引用数（struct page->refcount）；mapcount = 映射它的 PTE 数'
           '（pcache_page->mapcount）', size=12, fill=GRAY)
    y = y0 + 36
    w, g, h = 320, 10, 380
    xs = [45 + k * (w + g) for k in range(4)]
    panel(s, xs[0], y, w, h, '① exec 装载（exec.c:256）', GREEN, True,
          ('物理页 P', 'count 2 · map 1', TEAL),
          [('进程 A', 'RO + COW', 'P', RED)], None,
          ['pcache_exec_page：缓存里没有就分一页、',
           '从文件读满、插进缓存；有就直接用。',
           'mappages：PTE 指向缓存页本身，',
           '只读 + PTE_COW。第二个运行 sh 的',
           '进程映射的是同一个 P。'],
          'PcacheExecMap +1')
    panel(s, xs[1], y, w, h, '② fork → uvmcopy（vm.c:785）', BLUE, True,
          ('物理页 P', 'count 3 · map 2', TEAL),
          [('进程 A（父）', 'RO + COW', 'P', RED), ('进程 B（子）', 'RO + COW', 'P', RED)],
          None,
          ['已是 COW 的页：子进程映射同一个 pa，',
           'get_user_page：count++，mapcount++。',
           '父进程原本可写的私有页：两边 PTE',
           '都改成 RO + COW（vm.c:817）。',
           '不拷贝任何数据。'],
          'CowShared +1')
    panel(s, xs[2], y, w, h, '③ 子进程写这一页 → cow_break', RED, True,
          ('物理页 P', 'count 2 · map 1', TEAL),
          [('进程 A（父）', 'RO + COW', 'P', RED), ('进程 B（子）', 'RW', "P'", GREEN)],
          ("新页 P'", 'count 1'),
          ['权限缺页 → cow_break（vm.c:905）：',
           ('count ≠ 1 → kalloc + memmove，', RED),
           "B 的 PTE 指向 P' 并恢复可写；",
           'put_user_page(P)：count--、mapcount--。',
           ('缓存持 1 个：缓存页永远不会被原地改。', RED)],
          'CowCopied +1')
    panel(s, xs[3], y, w, h, '④ 对比：匿名页（堆、栈）', PUR, False,
          ('物理页 Q', 'count 2 → 1', PUR),
          [('进程 A（父）', 'RO+COW → RW', 'P', GREEN), ('进程 B（子）', 'RW', "P'", GREEN)],
          ("新页 Q'", 'count 1'),
          ['fork 后 count 2。B 先写 → 复制 Q\'，',
           'Q 的 count 降到 1。',
           'A 再写 → cow_break 看到 count == 1：',
           ('不复制，直接去掉 RO + COW 原地复用。', GREEN),
           '页缓存页走不到这一步。'],
          'CowCopied +1，CowReused +1')
    return y + h


def figure():
    s = Svg()
    s.text(W / 2, 32, '块缓存与页缓存：用在哪里，以及 exec / fork 怎样写时复制页缓存页',
           size=20, bold=True, anchor='middle')
    s.text(W / 2, 54, '块缓存缓存磁盘块，给文件系统自己用；页缓存缓存文件页，给 read、mmap、exec 用，'
           '可直接映射进进程地址空间', size=12.5, fill=GRAY, anchor='middle')
    y = layers(s, 92)
    y = cow(s, y + 50)
    s.text(W / 2, y + 30, '源码：fs/bio.c · mm/mmap.c（pcache_read :679，pcache_exec_page :624，'
           'pcache_write_refresh :717，get/put_user_page :180）· mm/vm.c（uvmcopy :785，'
           'cow_break :905）· fs/exec.c:256 · 生成：tools/cache_cow_figure.py', size=11,
           fill=GRAY, anchor='middle')
    return s.render(int(y + 50))


if __name__ == '__main__':
    with open(OUT, 'w') as f:
        f.write(figure())
    print(OUT)
