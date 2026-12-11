#!/usr/bin/env python3
"""read()/write() through the page cache (commit 603ee74), as a layer diagram.

  python3 tools/pcache_rw_commit_svg.py  ->  doc/readme/images/pcache-rw-603ee74.svg

Same layers as pcache-vs-bcache.svg (process, kernel call sites, page cache,
buffer cache, disk).  Each column follows one entry point the commit hooked:
read, write, truncate, unlink, umount and memory pressure.  Right: the read
and write steps and what the commit fixed.
"""
import os, sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from rpi3_sdio_wifi_svg import Svg, C  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, 'doc/readme/images')
W = 1720
B, O, R, G, GR, P, T, GOLD = C['blue'], C['orange'], C['red'], C['green'], C['gray'], C['purple'], C['teal'], C['gold']


def path(s, d, col, sw=1.6, dash=False):
    da = ' stroke-dasharray="6 4"' if dash else ''
    s.o(f'<path d="{d}" fill="none" stroke="{col}" stroke-width="{sw}"{da} marker-end="url(#ar)"/>')


def fbox(s, x, y, w, h, title, sub, col, fill, mono=True):
    s.rect(x, y, w, h, fill=fill, stroke=col, rx=5, sw=1.4)
    s.text(x + 8, y + 18, title, size=11.6, weight='bold', fill=col, mono=mono)
    for i, t in enumerate(sub):
        s.text(x + 8, y + 35 + i * 15, t, size=10.4, fill='#333', mono=t[:1].isascii())


def main():
    s = Svg(W)
    s.text(W / 2, 34, 'read() / write() 走页缓存（提交 603ee74）', size=22, anchor='middle', weight='bold')
    s.text(W / 2, 58, '框图同 pcache-vs-bcache：进程 → 内核调用点 → 页缓存 → 块缓存 → 磁盘；每一列是 603ee74 接上的一个入口（xv6fs、ext2 的普通文件）',
           size=12.5, anchor='middle', fill=GR)

    L = 30
    X0, CWD, GAP = L + 40, 153, 10            # column i: x = X0 + i*(CWD+GAP)
    col = [X0 + i * (CWD + GAP) for i in range(6)]
    RIGHT = col[5] + CWD                      # right edge of the layer boxes
    cx = [c + CWD / 2 for c in col]
    CR, CW_, CT, CU, CM, CF = P, R, O, O, O, T  # read, write, truncate, unlink, umount, reclaim
    ccol = [CR, CW_, CT, CU, CM, CF]

    # ---------------- processes / events ----------------
    py = 82
    pw = col[2] + CWD - X0
    s.rect(X0, py, pw, 118, fill=C['lpur'], stroke=P, rx=7, sw=1.6)
    s.text(X0 + 14, py + 24, '进程 C：用文件描述符读写', size=14.5, weight='bold', fill=P)
    for i, (t, c_) in enumerate([('read(fd, buf, n) / pread', CR), ('write(fd, buf, n) / pwrite', CW_),
                                 ('ftruncate / open(O_TRUNC)', CT)]):
        s.text(X0 + 14, py + 50 + i * 20, t, size=11.8, mono=True, fill=c_, weight='bold')
    s.text(X0 + 290, py + 50, 'buf：C 自己的内存', size=11.2, fill='#333')
    s.text(X0 + 290, py + 70, '（堆 / 栈）', size=11.2, fill='#333')
    s.text(X0 + 290, py + 90, '← ⑤ either_copyout 拷入', size=11.2, fill=CR, weight='bold')
    ex = col[3]
    s.rect(ex, py, RIGHT - ex, 118, fill=C['lgray'], stroke=GR, rx=7, sw=1.4)
    s.text(ex + 14, py + 24, '其他会动缓存页的事件', size=14.5, weight='bold', fill='#444')
    for i, (t, c_) in enumerate([('unlink 后最后一次 close', CU), ('umount 文件系统', CM), ('任意 kalloc 失败（内存不够）', CF)]):
        s.text(ex + 14, py + 50 + i * 20, t, size=11.8, fill=c_, weight='bold')

    # user / kernel boundary
    by0 = py + 136
    s.o(f'<line x1="{L}" y1="{by0}" x2="{RIGHT + 10}" y2="{by0}" stroke="#999" stroke-dasharray="8 5"/>')
    s.text(RIGHT + 6, by0 - 6, '用户态 EL0 ↑   内核 EL1 ↓', size=11, anchor='end', fill=GR)

    # ---------------- kernel call sites ----------------
    vy = by0 + 22
    s.rect(X0 - 14, vy, RIGHT - X0 + 28, 92, fill='#f6f7f9', stroke='#c5cbd3', rx=8, sw=1.3)
    s.text(X0 - 4, vy + 18, '调用点（kernel/fs/*.c、kernel/mm/kalloc.c）：603ee74 在这里接上页缓存', size=12, weight='bold', fill='#444')
    sites = [('generic_file_fread', ['filepread（pread）', 'ireadlock']),
             ('file_write_at', ['begin_op；ilock', '按日志容量分块']),
             ('filetruncate', ['sys_open(O_TRUNC)', '截断成功之后']),
             ('iput', ['nlink == 0', 'evict 之前']),
             ('fs_umount', ['super 注销之后', '']),
             ('__alloc_pages', ['rmqueue 失败、', 'drain 也不够'])]
    for i, (t, sub) in enumerate(sites):
        w = CWD if i != 1 else CWD - 34
        fbox(s, col[i], vy + 28, w, 56, t, sub, ccol[i], '#ffffff')
    for i in range(6):
        path(s, f'M{cx[i] if i != 1 else cx[i] - 17},{py + 118} V{vy + 28}', ccol[i], sw=1.6)

    # ---------------- page cache ----------------
    cy = vy + 92 + 34
    ch = 214
    s.rect(X0 - 14, cy, RIGHT - X0 + 28, ch, fill=C['lgreen'], stroke=G, rx=8, sw=1.8)
    s.text(X0 - 2, cy + 22, '页缓存 pcache（kernel/mm/mmap.c）：mmap 和 read/write 共用的一份', size=14, weight='bold', fill=G)
    fns = [('pcache_read', ['查缓存 → 拷给 buf']),
           ('…write_refresh', ['重读写到的已缓存页']),
           ('pcache_truncate', ['(ip, size)']),
           ('pcache_truncate', ['(ip, 0)：全部']),
           ('pcache_purge_dev', ['(dev)']),
           ('pcache_reclaim', ['(want) 回收空闲页'])]
    fy = cy + 34
    for i, (t, sub) in enumerate(fns):
        w = CWD if i != 1 else CWD - 34
        fbox(s, col[i], fy, w, 44, t, sub, ccol[i], '#ffffff')
        path(s, f'M{cx[i] if i != 1 else cx[i] - 17},{vy + 84} V{fy}', ccol[i], sw=1.6)
    # one cache page per column, showing the effect
    cells = [('libc 0', '命中 / 填页', CR, '#ffffff'),
             ('libc 1', 'v1 → v2', CW_, '#ffffff'),
             ('a.txt 3', '✗ 尾后丢弃', CT, C['lred']),
             ('tmp 0..n', '✗ 全部丢弃', CU, C['lred']),
             ('dev 的页', '✗ 全部丢弃', CM, C['lred']),
             ('空闲页', '✗ 回收', CF, C['lred'])]
    ky = fy + 66
    for i, (t, st, c_, f_) in enumerate(cells):
        w = CWD if i != 1 else CWD - 34
        s.rect(col[i], ky, w, 40, fill=f_, stroke=c_, rx=3, sw=1.3)
        s.text(col[i] + w / 2, ky + 17, t, size=11, anchor='middle', mono=True, fill='#222')
        s.text(col[i] + w / 2, ky + 33, st, size=10.6, anchor='middle', weight='bold', fill=c_)
        path(s, f'M{cx[i] if i != 1 else cx[i] - 17},{fy + 44} V{ky}', c_, sw=1.4)
    s.text(X0, ky + 60, 'key = (dev<<32)|inum（FAT32 / procfs / netfs 仍用 inode 指针）；pcache_page 新增 persist：没人映射也留在缓存里',
           size=11.2, fill='#333')
    s.text(X0, ky + 78, '页缓存自己持有一个页引用 → 被映射的页 page_count ≥ 2 → cow_break 一定复制；read 拷贝期间 get_page 钉住',
           size=11.2, fill='#333')

    # ---------------- buffer cache ----------------
    bby = cy + ch + 40
    s.rect(X0 - 14, bby, RIGHT - X0 + 28, 104, fill=C['lteal'], stroke=T, rx=8, sw=1.8)
    s.text(X0 - 2, bby + 22, '块缓存 bcache（kernel/fs/bio.c）：文件数据仍在这里多存一份（未改）', size=14, weight='bold', fill=T)
    fbox(s, col[0], bby + 34, CWD, 56, 'f_op->read_at', ['bread → 拷出 → brelse', ''], CR, '#ffffff')
    fbox(s, col[1], bby + 34, CWD - 34 + 34, 56, 'f_op->write_at', ['用户 buf → buf → 日志', ''], CW_, '#ffffff')
    for i in range(2, 6):
        s.rect(col[i], bby + 44, CWD, 36, fill='#ffffff', stroke=T, rx=2, sw=1)
        s.text(col[i] + CWD / 2, bby + 67, ['inode', 'dir', 'bitmap', 'log'][i - 2], size=10.5, anchor='middle', mono=True)

    # ---------------- disk ----------------
    dy = bby + 104 + 34
    s.rect(X0 - 14, dy, RIGHT - X0 + 28, 52, fill=C['lgray'], stroke=GR, rx=8, sw=1.4)
    s.text(X0 - 2, dy + 22, '磁盘：SD 卡（ext2 / xv6fs）', size=13.5, weight='bold')
    s.text(X0 - 2, dy + 41, 'write() 写穿：返回前数据已进日志；没有延迟写回、没有预读', size=11.2, fill='#333')

    # ---------------- arrows across layers ----------------
    # read miss: bcache read_at fills the cache page
    path(s, f'M{cx[0] + 30},{bby + 34} V{ky + 40}', CR, sw=1.8, dash=True)
    s.text(col[0] + 6, cy + ch + 16, '不命中：read_at 填页', size=10.6, fill=CR)
    # read hit: copy back to C's buf (outside lane on the left)
    lane = X0 - 26
    path(s, f'M{col[0]},{ky + 20} H{lane} V{py + 60} H{X0}', CR, sw=2.2)
    s.text(lane - 4, ky - 50, '⑤', size=14, weight='bold', fill=CR, anchor='end')
    # write: pass through the page cache to write_at (lane at the right of column 1)
    wl = col[1] + CWD - 14
    path(s, f'M{col[1] + CWD - 34},{vy + 56} H{wl} V{bby + 34}', CW_, sw=2.2)
    s.text(wl + 6, cy + ch + 28, '⑥ 写穿', size=11, fill=CW_, weight='bold')
    # write_at -> disk
    path(s, f'M{cx[1]},{bby + 90} V{dy}', CW_, sw=2)
    path(s, f'M{cx[0]},{dy} V{bby + 90}', GR, sw=1.4, dash=True)
    s.text(cx[0] + 6, dy - 8, '不命中才读盘', size=10.4, fill=GR)
    # refresh: the re-read comes back up from the buffer cache
    path(s, f'M{cx[1] - 40},{bby + 34} V{ky + 40}', CW_, sw=1.8, dash=True)
    s.text(cx[1] - 34, ky + 58 + 0, '', size=10)
    s.text(cx[1] - 44, cy + ch + 33, '⑦ 重读', size=10.6, fill=CW_, anchor='end')

    # ---------------- right panel ----------------
    RX = RIGHT + 40
    RW = W - 30 - RX
    s.rect(RX, 82, RW, dy + 52 - 82, fill='#fffdf3', stroke=GOLD, rx=10, sw=1.5)
    y = 110
    def section(title, colr, lines):
        nonlocal y
        s.text(RX + 16, y, title, size=14.5, weight='bold', fill=colr)
        for i, t in enumerate(lines):
            s.text(RX + 16, y + 24 + i * 20, t, size=11.6, fill='#333')
        y += 24 + len(lines) * 20 + 18
    section('⑤ read(fd, buf, n)', CR, [
        '1  generic_file_fread / filepread，ireadlock',
        '2  pcache_read：不是 xv6fs/ext2 普通文件 → 旧路径 read_at',
        '3  逐页查 key = (dev<<32)|inum、index = off/4096',
        '4  命中：get_page 钉住（PcacheReadHit）',
        '   不命中：kalloc + file_fill_locked，插入 persist 页',
        '5  either_copyout 拷到 buf，put_page；ireadunlock'])
    section('⑥⑦ write(fd, buf, n)', CW_, [
        '1  file_write_at：begin_op，ilock',
        '2  ⑥ f_op->write_at：buf → 块缓存 → 日志 / 磁盘',
        '3  ⑦ pcache_write_refresh：只处理已在缓存的页，',
        '     用 read_at 重读写到的范围（mmap 写回时跳过）',
        '4  iunlock，end_op：A 这种映射立刻看到新内容'])
    section('作废与回收', CT, [
        'ftruncate / O_TRUNC：尾后空闲页丢弃，被映射的清零',
        'unlink（iput，nlink 0）：全部丢弃，防止新文件读到旧页',
        'umount：丢掉 key>>32 == dev 的页',
        '内存不够：丢 mapcount 0 且 page_count 1 的页再试'])
    section('603ee74 解决的三个问题', G, [
        '✗ write() 后映射看不到  →  ✓ 写穿后刷新缓存页',
        '✗ key 是 inode 指针，页随映射消失  →  ✓ (dev,inum) + persist',
        '✗ read() 每次都走 64 个 buf 的块缓存  →  ✓ 命中页缓存直接拷'])

    # ---------------- read path: before vs after 603ee74 ----------------
    by0 = dy + 52 + 20
    s.rect(30, by0, W - 60, 246, fill='#ffffff', stroke='#999', rx=10, sw=1.4)
    s.text(46, by0 + 28, 'read(fd, buf, n) 的路径：603ee74 之前 vs 之后（读 /lib/libc.so 偏移 0x1000，4 KB）',
           size=15, weight='bold', fill='#222')

    def chain(y, label, lcol, boxes, note):
        s.text(46, y + 30, label, size=13.5, weight='bold', fill=lcol)
        x = 170
        for i, (t1, t2, col, fill) in enumerate(boxes):
            w = 240
            s.rect(x, y, w, 52, fill=fill, stroke=col, rx=6, sw=1.5)
            s.text(x + 10, y + 21, t1, size=12, weight='bold', fill=col, mono=True)
            s.text(x + 10, y + 41, t2, size=10.8, fill='#333')
            if t1 == '命中 / 不命中':
                s.text(x + 10, y + 70, '不命中：read_at → bread 填一页、插入', size=10.8, fill=CT)
                s.rect(x, y + 56, w + 60, 20, fill='none', stroke=CT, rx=4, sw=1, dash=True)
            if i < len(boxes) - 1:
                path(s, f'M{x + w},{y + 26} H{x + w + 26}', col, sw=1.8)
            x += w + 26
        s.text(x + 4, y + 22, note[0], size=11.4, fill=lcol, weight='bold')
        for i, t in enumerate(note[1:]):
            s.text(x + 4, y + 42 + i * 18, t, size=11, fill='#333')

    WH, LB = '#ffffff', C['lblue']
    chain(by0 + 50, '改之前', R, [
        ('generic_file_fread', 'ireadlock', CR, WH),
        ('f_op->read_at', 'ext2_read_at：按 off 算块号', CT, '#e6f4f1'),
        ('bread(dev, blk)', '64 个 buf 的 LRU；不在就读 SD 卡', CT, '#e6f4f1'),
        ('either_copyout', 'buf → 用户 buf；brelse', CR, WH)],
        ['每次 read 都走块缓存',
         '页缓存只给 mmap 用，读不到它；',
         '文件稍大，块缓存就被挤掉'])
    chain(by0 + 140, '改之后', G, [
        ('generic_file_fread', 'ireadlock', CR, WH),
        ('pcache_read', '按 (dev,inum,页号) 查', G, C['lgreen']),
        ('命中 / 不命中', '命中：get_page 钉住，直接用', G, C['lgreen']),
        ('either_copyout', '缓存页 → 用户 buf；put_page', CR, WH)],
        ['第二次起直接从缓存页拷',
         '页不随映射消失（persist），只在',
         '截断 / 删除 / 卸载 / 内存回收时丢'])
    s.text(46, by0 + 232, '不变：write() 照旧写穿到块缓存和磁盘（⑥），只多了 ⑦ 刷新；FAT32 / procfs / netfs 的 read 仍走改之前的路径。'
                          'usertests 一轮：PcacheReadHit 2092 页，PcacheReadFill 99 页。',
           size=11.4, fill='#555')

    h = by0 + 246 + 44
    s.text(30, h - 16, '源码：kernel/mm/mmap.c pcache_read / pcache_write_refresh / pcache_truncate / pcache_purge_dev / pcache_reclaim；'
                       'kernel/fs/file.c；kernel/fs/sysfile.c；kernel/fs/fs.c iput / fs_umount；kernel/mm/kalloc.c __alloc_pages。',
           size=10.5, fill=GR)
    out = os.path.join(OUT, 'pcache-rw-603ee74.svg')
    s.save(out, h)
    txt = open(out).read().replace('<svg ', '<svg xml:space="preserve" ', 1)
    open(out, 'w').write(txt)


if __name__ == '__main__':
    main()
