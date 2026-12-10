#!/usr/bin/env python3
"""What commit 603ee74 (read()/write() go through the page cache) changed.

  python3 tools/pcache_rw_commit_svg.py  ->  doc/readme/images/pcache-rw-603ee74.svg

Top: the three problems before the commit and how each was fixed.  Middle:
every entry point the commit hooked, the call site, the new or changed
function in kernel/mm/mmap.c and its effect on the page cache.  Bottom:
tests, /proc/meminfo counters and what is still not done.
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


def card(s, x, y, w, h, title, lines, col, fill, tsize=13.5):
    s.rect(x, y, w, h, fill=fill, stroke=col, rx=7, sw=1.5)
    s.text(x + 12, y + 22, title, size=tsize, weight='bold', fill=col)
    for i, t in enumerate(lines):
        s.text(x + 12, y + 44 + i * 19, t, size=11.5, fill='#333')


def tag(s, x, y, t, col, fill):
    w = sum(7.2 if ord(ch) < 128 else 12 for ch in t) + 12
    s.rect(x, y, w, 17, fill=fill, stroke=col, rx=8, sw=1.2)
    s.text(x + w / 2, y + 12.5, t, size=10.5, anchor='middle', weight='bold', fill=col)
    return w


def main():
    s = Svg(W)
    s.text(W / 2, 34, '提交 603ee74：read()/write() 走页缓存', size=22, anchor='middle', weight='bold')
    s.text(W / 2, 58, 'xv6fs、ext2 的普通文件：mmap 与 read/write 共用一份缓存页；21 个文件，+581 / −97 行，主要在 kernel/mm/mmap.c（+349）',
           size=12.5, anchor='middle', fill=GR)

    # ---------------- 1. problems -> fixes ----------------
    y = 80
    s.text(30, y + 18, '一、改之前的三个问题 → 怎么解决', size=15, weight='bold', fill='#222')
    probs = [
        ('不一致', ['write() 改了文件，已映射的页看不到',
                   '共享映射写回时，旧页盖掉 write() 的内容']),
        ('页寿命太短', ['key 是 inode 指针（slot 会被复用）',
                      '最后一个映射消失就释放，下次 mmap 重读']),
        ('cow_break 陷阱', ['page_count == 1 时原地改成可写',
                           '私有写入会污染共享的缓存页']),
    ]
    fixes = [
        ('read 查缓存，write 写穿后刷新', ['pcache_read：从缓存页拷给用户',
                                        'pcache_write_refresh：重读写到的已缓存页']),
        ('key = (dev<<32)|inum，页常驻', ['persist：空闲干净页留在缓存里',
                                        '截断 / 删除 / 卸载作废，内存不够回收']),
        ('页缓存自己持有一个页引用', ['被映射的缓存页 page_count ≥ 2',
                                    'cow_break 一定复制，缓存页不被改']),
    ]
    pw, fw = 330, 360
    for i in range(3):
        yy = y + 32 + i * 92
        card(s, 30, yy, pw, 80, '✗ ' + probs[i][0], probs[i][1], R, C['lred'])
        card(s, 30 + pw + 60, yy, fw, 80, '✓ ' + fixes[i][0], fixes[i][1], G, C['lgreen'])
        path(s, f'M{30 + pw + 4},{yy + 40} H{30 + pw + 56}', GR, sw=2)

    # right of the problem rows: the cache structure after the commit
    X2 = 30 + pw + 60 + fw + 40
    W2 = W - 30 - X2
    s.rect(X2, y + 32, W2, 260, fill='#ffffff', stroke=G, rx=8, sw=1.6)
    s.text(X2 + 14, y + 56, '改完后的页缓存（kernel/mm/mmap.c）', size=14, weight='bold', fill=G)
    rows = [
        ('哈希表', 'PCACHE_HASH 1024 个桶 → struct pcache_page'),
        ('pcache_page', '{ next, key, index, pa, mapcount, persist }   persist 为新增'),
        ('key', 'file_key(ip)：xv6fs / ext2 → (dev<<32)|inum'),
        ('', 'FAT32 / procfs / netfs（pathbased）→ inode 指针，旧行为'),
        ('引用', '缓存持有 kalloc 那个引用；私有 PTE、read 拷贝时各 +1'),
        ('释放', 'mapcount 0 且 !persist 才释放；persist 页等作废或回收'),
        ('锁', 'vm->lock → pcache.lock；持 pcache.lock 时不 kalloc'),
        ('', '填页和发布在 ireadlock 下；write 刷新在 ilock 下'),
        ('计数', '/proc/meminfo：PcacheReadHit / ReadFill / Reclaim'),
    ]
    for i, (k, v) in enumerate(rows):
        yy = y + 84 + i * 23
        s.text(X2 + 14, yy, k, size=11.8, weight='bold', fill=G)
        s.text(X2 + 110, yy, v, size=11.5, fill='#333', mono=v[:1].isascii())

    # ---------------- 2. hooks ----------------
    y2 = y + 32 + 3 * 92 + 20
    s.text(30, y2 + 18, '二、改了哪些调用点：入口 → 调用位置 → mmap.c 里的函数 → 对缓存页的作用', size=15, weight='bold', fill='#222')
    tx = 30 + 760
    tag(s, W - 300, y2 + 4, '新增函数', G, C['lgreen'])
    tag(s, W - 220, y2 + 4, '修改', O, C['lorange'])
    cols = [(30, 250, '入口（用户看得到的）'), (300, 330, '调用位置（文件）'),
            (650, 330, 'kernel/mm/mmap.c'), (1000, W - 30 - 1000, '对缓存页的作用')]
    hy = y2 + 32
    for x, w, t in cols:
        s.rect(x, hy, w, 28, fill='#eef1f4', stroke='#ccd', rx=4, sw=1)
        s.text(x + 10, hy + 19, t, size=12.5, weight='bold', fill='#333')
    hooks = [
        ('read() / pread()', 'file.c  generic_file_fread / filepread', 'pcache_read', 'new',
         '命中：get_page 钉住 → either_copyout → put_page；不命中：file_fill_locked + insert(persist)', P),
        ('write() / pwrite()', 'file.c  file_write_at（ilock 下）', 'pcache_write_refresh', 'new',
         '写穿到块缓存后，把写到的已缓存页从文件重读；源就是缓存页（mmap 写回）时跳过', R),
        ('ftruncate / open(O_TRUNC)', 'file.c filetruncate；sysfile.c sys_open', 'pcache_truncate(ip, size)', 'new',
         '丢掉新文件尾之后的空闲页；还被映射或钉住的页，把超出文件尾的部分清零', O),
        ('unlink 后最后一次 close', 'fs.c  iput（nlink == 0，evict 前）', 'pcache_truncate(ip, 0)', 'new',
         '丢掉这个文件的全部页：防止同号 inode 的新文件读到旧页', O),
        ('umount', 'fs.c  fs_umount', 'pcache_purge_dev(dev)', 'new',
         '丢掉这个设备的全部页（key>>32 == dev）', O),
        ('分配失败（内存不够）', 'kalloc.c  __alloc_pages', 'pcache_reclaim(want)', 'new',
         '丢掉 mapcount 0 且 page_count 1 的空闲页，再 drain 后重试；仍不够才 OOM', T),
        ('mmap 缺页', 'mmap.c  handle_mm_fault', 'shared_page_get / vma_key', 'mod',
         '先分配好页和节点，在 ireadlock 下填页并发布；key 改用 file_key', G),
    ]
    rh = 46
    for i, (ent, site, fn, kind, eff, col) in enumerate(hooks):
        yy = hy + 36 + i * rh
        s.rect(30, yy, 250, rh - 8, fill='#ffffff', stroke=col, rx=5, sw=1.3)
        s.text(40, yy + 24, ent, size=12, weight='bold', fill=col, mono=ent[:1].isascii())
        s.rect(300, yy, 330, rh - 8, fill='#ffffff', stroke='#bbb', rx=5, sw=1)
        s.text(310, yy + 24, site, size=11.5, fill='#333', mono=True)
        kc, kf = (G, C['lgreen']) if kind == 'new' else (O, C['lorange'])
        s.rect(650, yy, 330, rh - 8, fill=kf, stroke=kc, rx=5, sw=1.4)
        s.text(660, yy + 24, fn, size=12, weight='bold', fill=kc, mono=True)
        s.rect(1000, yy, W - 30 - 1000, rh - 8, fill='#fbfbfb', stroke='#ddd', rx=5, sw=1)
        s.text(1010, yy + 24, eff, size=11.5, fill='#333')
        for x0, x1 in ((280, 300), (630, 650), (980, 1000)):
            path(s, f'M{x0 + 1},{yy + 19} H{x1 - 1}', col, sw=1.4)

    # ---------------- 3. tests / counters / not done ----------------
    y3 = hy + 36 + len(hooks) * rh + 14
    s.text(30, y3 + 18, '三、测试、计数和还没做的', size=15, weight='bold', fill='#222')
    by = y3 + 32
    bh = 196
    card(s, 30, by, 620, bh, 'user/pcachetest.c（新增，126 行）：pcachetest: OK', [
        '• 写后读两次，第二次命中缓存',
        '• 已有的映射能看到后来的 pwrite',
        '• 共享映射里的写入，pread 立刻读到',
        '• 私有映射：自己写之前跟随文件，写之后保留副本',
        '• ftruncate 缩小再扩大，扩出来的部分读到零',
        '• 删掉再建同名文件，不会读到旧页；O_TRUNC 后短写',
        '• QEMU：mmaptest / cowtest / forktest / clonetest 通过'], G, C['lgreen'])
    card(s, 670, by, 470, bh, 'usertests 与 /proc/meminfo', [
        '失败项都在已知基线名单里，没有新增',
        '没有 lost some free pages，没有 panic',
        'execout / sbrkfail 耗尽内存 → 回收被触发',
        '',
        'PageCache      9 pages',
        'PcacheReadHit  2092 pages   PcacheReadFill 99',
        'PcacheReclaim  22 pages'], T, C['lteal'])
    card(s, 1160, by, W - 30 - 1160, bh, '还没做的', [
        '• 文件数据在块缓存里仍多存一份',
        '  （Linux 的块缓存只管元数据）',
        '• write() 写穿，没有延迟写回',
        '• 没有预读（readahead）',
        '• exec 装主程序和 ld-xv6 仍是拷贝',
        '• read/write 的 buf 是同一文件的映射时，',
        '  inode 锁嵌套（原有隐患，未改）'], GR, C['lgray'])

    h = by + bh + 44
    s.text(30, h - 16, '源码：kernel/mm/mmap.c pcache_read / pcache_write_refresh / pcache_truncate / pcache_purge_dev / pcache_reclaim / '
                       'file_key / shared_page_get；kernel/fs/file.c；kernel/fs/fs.c；kernel/fs/sysfile.c；kernel/mm/kalloc.c；kernel/fs/vfs.c。',
           size=10.5, fill=GR)
    out = os.path.join(OUT, 'pcache-rw-603ee74.svg')
    s.save(out, h)
    txt = open(out).read().replace('<svg ', '<svg xml:space="preserve" ', 1)
    open(out, 'w').write(txt)


if __name__ == '__main__':
    main()
