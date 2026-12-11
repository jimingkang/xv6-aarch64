#!/usr/bin/env python3
"""mmap(2) in xv6-aarch64: what the call builds and what the first access does.

  python3 tools/xv6_mmap_svg.py  ->  doc/readme/images/xv6-mmap.svg

Left: sys_mmap -> do_mmap (only a VMA is created).  Middle: struct vmspace,
its address-sorted VMA list, and the TTBR0 address space.  Right: proc ->
files_struct -> struct file -> inode -> page cache.  Bottom: the page fault
that finally allocates memory, for file and anonymous mappings.  Example
VMAs are the ones /bin/sh has after ld-xv6 mapped libc, plus one anonymous
mmap.
"""
import os, sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from rpi3_sdio_wifi_svg import Svg, C  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, 'doc/readme/images')
W = 1900
B, O, R, G, GR, P, T, GOLD = C['blue'], C['orange'], C['red'], C['green'], C['gray'], C['purple'], C['teal'], C['gold']
LIBC = 0x3fefff5000


def path(s, d, col, sw=1.6, dash=False):
    da = ' stroke-dasharray="6 4"' if dash else ''
    s.o(f'<path d="{d}" fill="none" stroke="{col}" stroke-width="{sw}"{da} marker-end="url(#ar)"/>')


def field(s, x, y, w, txt, col, fill='#ffffff', h=24, size=11.2):
    s.rect(x, y, w, h, fill=fill, stroke=col, rx=4)
    s.text(x + 8, y + h / 2 + 4, txt, size=size, mono=True)


def main():
    s = Svg(W)
    s.text(W / 2, 40, 'xv6 的 mmap：调用时只建 VMA，内存没涨；第一次访问时才缺页、分配', size=24,
           anchor='middle', weight='bold')
    s.text(W / 2, 66, '例子：/bin/sh 里 ld-xv6 按段把 libc.so 私有文件映射成两个 VMA（见 ②），另有一个无关的 mmap(0, 0x3000, RW, MAP_PRIVATE|MAP_ANONYMOUS)'
                      '；源码 kernel/fs/sysfile.c、kernel/mm/mmap.c、include/kernel/mm.h', size=13, anchor='middle', fill=GR)

    # ------------------------------------------------------------------ call chain
    X0, Y0, CW = 30, 92, 600
    chain = [
        (0, 'sys_mmap()', 'kernel/fs/sysfile.c', None),
        (1, 'argaddr/argint 取 6 个参数', '', None),
        (1, 'f = fget(fd)', '经 files->fd[fd] 取 struct file，ref+1（匿名映射跳过）', 'fget'),
        (1, 'do_mmap(f, addr, len, prot, flags, off)', 'kernel/mm/mmap.c', None),
        (2, '检查 flags/prot/off 对齐；len 取整到页', '', None),
        (2, 'prot → vm_flags：VM_READ/WRITE/EXEC/SHARED', '', None),
        (2, '文件：readable？f_op->mmap 或通用路径', '通用路径要求 FD_INODE + read_at', None),
        (2, 'down_write(&vm->mmap_lock)', '', None),
        (2, 'MAP_FIXED ? __do_munmap(覆盖区) :', '', None),
        (3, 'get_unmapped_area(vm, len)', '从 MMAP_TOP 往下找空洞', 'gua'),
        (2, 'vma = kmem_cache_alloc(&vma_cache)', '', 'new'),
        (2, 'vm_start/end, vm_flags, vm_pgoff = off/4096', '', None),
        (2, 'vm_file = filedup(f)', 'VMA 自己持有文件引用', 'filedup'),
        (2, 'f_op->mmap(f, vma)？', '设备：remap_pfn_range 直接装 PTE', None),
        (2, '共享匿名：vm_shmkey = shm_create()', '', None),
        (2, 'vma_link(vm, vma)', '按地址插入有序链表（持 vm->lock）', 'link'),
        (2, 'up_write；MAP_POPULATE ? 逐页 handle_mm_fault', '', None),
        (1, 'fileclose(f)', '放掉 fget 那份引用；VMA 那份还在', None),
        (1, 'return addr', '', None),
    ]
    s.rect(X0, Y0, CW, 40 + len(chain) * 31 + 70, fill='#ffffff', stroke=B, rx=8, sw=1.6)
    s.text(X0 + 14, Y0 + 26, '① mmap() 调用时：只登记，不分配', size=15, weight='bold', fill=B)
    anchors = {}
    for i, (lvl, code, note, key) in enumerate(chain):
        yy = Y0 + 58 + i * 31
        xx = X0 + 18 + lvl * 26
        if lvl:
            s.text(xx - 16, yy, '└', size=12, fill=GR)
        s.text(xx, yy, code, size=12.2, mono=code[:1].isascii(), fill=B if lvl < 2 else '#222',
               weight='bold' if lvl == 0 else 'normal')
        if note:
            s.text(xx + 12, yy + 14, note, size=10.3, fill=GR)
        if key:
            anchors[key] = yy - 4
    yb = Y0 + 58 + len(chain) * 31
    s.rect(X0 + 14, yb, CW - 28, 52, fill=C['lyel'], stroke=GOLD, rx=5)
    s.text(X0 + 26, yb + 21, '结果：多了一个 vm_area_struct（约 80 字节），页表里没有新 PTE，', size=12, fill='#5a4100',
           weight='bold')
    s.text(X0 + 26, yb + 40, '页缓存里也没有新页——mmap 一个 1 GB 文件，MemFree 不变。', size=12, fill='#5a4100', weight='bold')

    # ------------------------------------------------------------------ vmspace + VMAs
    VX, VY = 680, 120
    s.rect(VX, VY, 300, 196, fill=C['lblue'], stroke=B, rx=8, sw=1.5)
    s.text(VX + 12, VY + 22, 'struct vmspace（mm_struct）', size=13.5, weight='bold', fill=B)
    for i, t in enumerate(['pagetable  TTBR0 页表根', 'sz         镜像+栈的顶', 'start_brk / brk  堆',
                           'mmap_lock  rw 信号量', 'lock       PTE 与链表', 'mmap  → VMA 链表头']):
        field(s, VX + 12, VY + 34 + i * 26, 276, t, B, h=22, size=10.8)
    s.text(VX + 210, VY - 10, 'proc->vm', size=11, fill=P, mono=True)

    vmas = [
        ('匿名（非 libc）', LIBC - 0x3000, LIBC, 'rw-p', 'vm_pgoff = 0', 'vm_file = 0（匿名）', O, C['lorange']),
        ('libc 代码 VMA', LIBC, LIBC + 0xa000, 'r-xp', 'vm_pgoff = 0', 'vm_file → libc.so', G, C['lgreen']),
        ('libc 数据 VMA', LIBC + 0xa000, LIBC + 0xb000, 'rw-p', 'vm_pgoff = 9', 'vm_file → libc.so', G, C['lgreen']),
    ]
    vy0 = VY + 250
    vpos = []
    for i, (name, a, b, perm, pg, fl, col, fill) in enumerate(vmas):
        y = vy0 + i * 150
        s.rect(VX, y, 300, 130, fill=fill, stroke=col, rx=7, sw=1.5)
        s.text(VX + 12, y + 20, 'vm_area_struct：' + name, size=12.5, weight='bold', fill=col)
        field(s, VX + 12, y + 30, 276, f'vm_start 0x{a:x}', col, h=21, size=10.8)
        field(s, VX + 12, y + 53, 276, f'vm_end   0x{b:x}', col, h=21, size=10.8)
        field(s, VX + 12, y + 76, 134, f'{perm}  {pg}', col, h=21, size=10.2)
        field(s, VX + 150, y + 76, 138, fl, col, h=21, size=10.2)
        s.text(VX + 14, y + 118, 'vm_next →' if i < 2 else 'vm_next = 0', size=10.5, mono=True, fill=GR)
        vpos.append(y)
        if i < 2:
            path(s, f'M{VX + 150},{y + 130} V{y + 148}', GR, sw=1.2)
    path(s, f'M{VX + 288},{VY + 34 + 5 * 26 + 11} C{VX + 330},{VY + 200} {VX + 330},{vy0 - 30} {VX + 240},{vy0 - 2}', B, sw=1.4)
    s.text(VX + 12, vy0 - 14, '按地址排序的单链表（Linux：maple tree）', size=10.8, fill=GR)
    # call-chain arrows to the structures
    path(s, f'M{X0 + CW - 6},{anchors["new"]} C{X0 + CW + 30},{anchors["new"]} {VX - 40},{vpos[1] + 40} {VX - 2},{vpos[1] + 40}', O, sw=1.6)
    s.text(X0 + CW + 6, anchors['new'] - 8, '创建 VMA', size=11, fill=O, weight='bold')
    path(s, f'M{X0 + CW - 6},{anchors["link"]} C{X0 + CW + 40},{anchors["link"]} {VX - 30},{VY + 170} {VX - 2},{VY + 170}', B, sw=1.4,
         dash=True)

    # ------------------------------------------------------------------ address space
    AX, AY, AW = 1040, 120, 200
    s.text(AX + AW / 2, AY - 10, '用户地址空间（TTBR0，0 – 256 GiB）', size=12.5, anchor='middle', weight='bold')
    segs = [
        ('MMAP_TOP 之上 256 MiB 留空', 30, C['lgray'], GR),
        ('libc 数据  0x3feffff000', 34, C['lgreen'], G),
        ('libc 代码  0x3fefff5000', 46, C['lgreen'], G),
        ('匿名（malloc 等）0x3fefff2000', 34, C['lorange'], O),
        ('… mmap 区，自顶向下分配 …', 120, '#ffffff', GR),
        ('MMAP_MIN = 64 GiB', 22, C['lgray'], GR),
        ('↑ 堆 start_brk … brk（惰性）', 70, C['lyel'], GOLD),
        ('栈 4 页 + 保护页', 34, C['lblue'], B),
        ('ld-xv6.so', 30, C['lblue'], B),
        ('/bin/sh 镜像（从 0 开始）', 34, C['lblue'], B),
    ]
    yy = AY
    seg_y = {}
    for lab, h, fill, col in segs:
        s.rect(AX, yy, AW, h, fill=fill, stroke=col, rx=0, sw=1.2)
        s.text(AX + AW / 2, yy + h / 2 + 4, lab, size=10.6, anchor='middle', fill='#222')
        seg_y[lab.split()[0] + lab.split()[1] if len(lab.split()) > 1 else lab] = (yy, h)
        yy += h
    s.text(AX + AW + 4, AY + 34, '← 0x3ff0000000', size=9.6, mono=True, fill=GR)
    s.text(AX + AW + 4, yy, '← 0', size=9.6, mono=True, fill=GR)
    s.rect(AX, yy + 18, AW, 40, fill=C['lgray'], stroke=GR, rx=0)
    s.text(AX + AW / 2, yy + 36, '内核（TTBR1，0xffffff80…）', size=10.6, anchor='middle')
    s.text(AX + AW / 2, yy + 52, '不在这张页表里', size=10, anchor='middle', fill=GR)
    # VMA -> region arrows
    targets = [AY + 30 + 34 + 46 + 17, AY + 30 + 34 + 23, AY + 30 + 17]
    for i in range(3):
        col = O if i == 0 else G
        path(s, f'M{VX + 300},{vpos[i] + 40} C{VX + 340},{vpos[i] + 40} {AX - 40},{targets[i]} {AX - 2},{targets[i]}', col,
             sw=1.4)

    # ------------------------------------------------------------------ proc / file / inode / pcache
    PX, PY = 1335, 100
    s.rect(PX, PY, 250, 118, fill=C['lpur'], stroke=P, rx=8, sw=1.5)
    s.text(PX + 12, PY + 22, 'struct proc（/bin/sh）', size=13, weight='bold', fill=P)
    field(s, PX + 12, PY + 32, 226, 'pid', P, h=21, size=10.8)
    field(s, PX + 12, PY + 56, 226, 'vm    → struct vmspace', P, h=21, size=10.8)
    field(s, PX + 12, PY + 80, 226, 'files → files_struct', P, h=21, size=10.8)
    path(s, f'M{PX + 12},{PY + 66} H{PX - 22} V{84} H{VX + 200} V{VY - 2}', P, sw=1.3)

    FX, FY = 1600, 100
    s.rect(FX, FY, 270, 150, fill='#ffffff', stroke=P, rx=8, sw=1.3)
    s.text(FX + 12, FY + 22, 'files_struct（打开文件表）', size=12.5, weight='bold', fill=P)
    for i, t in enumerate(['fd[0..2]  控制台', 'fd[3]  → struct file（libc.so）', '…  NOFILE 项']):
        field(s, FX + 12, FY + 34 + i * 30, 246, t, P, h=24, size=10.6)
    path(s, f'M{PX + 238},{PY + 90} C{PX + 270},{PY + 90} {FX - 30},{FY + 60} {FX - 2},{FY + 60}', P, sw=1.3)
    s.text(FX + 12, FY + 140, 'ld-xv6 mmap 之后 close(fd)：这一项清空', size=10.2, fill=GR)

    SX, SY = 1600, 300
    s.rect(SX, SY, 270, 182, fill=C['lpur'], stroke=P, rx=8, sw=1.5)
    s.text(SX + 12, SY + 22, 'struct file（include/kernel/file.h）', size=12, weight='bold', fill=P)
    for i, t in enumerate(['type = FD_INODE', 'ref  fd 表 + 每个 VMA 各 1', 'f_op → 文件系统操作', 'ip   → struct inode',
                           'readable / writable', 'off（mmap 不用）']):
        field(s, SX + 12, SY + 32 + i * 24, 246, t, P, h=21, size=10.6)
    path(s, f'M{FX + 140},{FY + 34 + 30 + 24} V{SY - 2}', P, sw=1.3)
    # VMA vm_file -> struct file
    for i in (1, 2):
        path(s, f'M{VX + 288},{vpos[i] + 86} C{VX + 420},{vpos[i] + 86} {SX - 60},{SY + 120} {SX - 2},{SY + 120}', G, sw=1.3,
             dash=True)
    s.text(SX - 280, SY + 210, 'vm_file：VMA 自己的引用（filedup）', size=10.8, fill=G)

    IX, IY = 1600, 520
    s.rect(IX, IY, 270, 66, fill=C['lteal'], stroke=T, rx=8, sw=1.3)
    s.text(IX + 12, IY + 22, 'struct inode（libc.so，ext2）', size=12, weight='bold', fill=T)
    s.text(IX + 12, IY + 44, 'size 186440；块映射 → 磁盘块', size=10.8, fill='#333')
    s.text(IX + 12, IY + 60, '(dev, inum) = 页缓存的 key', size=10.8, fill=R, weight='bold')
    path(s, f'M{SX + 140},{SY + 182} V{IY - 2}', P, sw=1.3)

    CX, CY = 1300, 650
    s.rect(CX, CY, 570, 180, fill=C['lgreen'], stroke=G, rx=8, sw=1.6)
    s.text(CX + 12, CY + 22, '页缓存 pcache：全局哈希（Linux：每个 inode 一棵 xarray）', size=12.5, weight='bold', fill=G)
    s.text(CX + 12, CY + 42, 'key = (dev<<32|inum | shm_object, 文件内页号)；每页 pcache_page{key, index, pa, mapcount}', size=10.6, fill='#333')
    hit = {0, 1, 2, 4, 5, 9}
    for k in range(10):
        x = CX + 14 + k * 44
        s.rect(x, CY + 56, 40, 36, fill='#ffffff' if k in hit else 'none', stroke=G, rx=3, dash=k not in hit)
        s.text(x + 20, CY + 72, str(k), size=10.6, anchor='middle', mono=True, fill=G if k in hit else GR)
        s.text(x + 20, CY + 86, 'mc 2' if k in hit else '未读', size=8.8, anchor='middle', fill='#333' if k in hit else GR)
    s.rect(CX + 14 + 10 * 44 + 10, CY + 56, 96, 36, fill='#ffffff', stroke=P, rx=3)
    s.text(CX + 14 + 10 * 44 + 58, CY + 72, 'shm k, 0', size=10.4, anchor='middle', mono=True, fill=P)
    s.text(CX + 14 + 10 * 44 + 58, CY + 86, '共享匿名', size=8.8, anchor='middle', fill='#333')
    s.text(CX + 14, CY + 108, '↑ libc.so 文件页 0–9（= 代码 VMA）：只有被读缺页碰过的才在；mc = mapcount = 指向它的 PTE 数', size=10.4, fill=G)
    s.text(CX + 12, CY + 130, 'sh 和 ls 两个进程的代码 PTE 都指向这同一批页（只读 + PTE_COW），所以 mapcount = 2', size=10.8, fill='#333',
           weight='bold')
    s.text(CX + 12, CY + 150, '映射消失后作为干净的空闲页留着，内存不够时回收；数据页的私有副本、私有匿名页不进这里', size=10.6, fill='#333')
    s.text(CX + 12, CY + 170, 'read()/write() 也用这些页：read 从这里拷出，write 写穿后刷新', size=10.6, fill=GR)
    path(s, f'M{IX + 60},{IY + 66} V{CY - 2}', T, sw=1.3, dash=True)
    s.text(IX + 68, IY + 92, '不命中：file_fill_page', size=10.2, fill=T)
    s.text(IX + 68, IY + 108, '经块缓存读入新缓存页', size=10.2, fill=T)

    # private pages next to the address space: where the other two VMAs' pages live
    QX, QW = 1040, 200
    s.rect(QX, 660, QW, 74, fill=C['lorange'], stroke=O, rx=6, sw=1.4)
    s.text(QX + 10, 680, 'libc 数据页（sh 私有）', size=11.6, weight='bold', fill=O)
    s.text(QX + 10, 698, 'shared_page_get + 复制', size=10.2, mono=True)
    s.text(QX + 10, 714, '清 .bss 尾时写缺页、页不在：', size=10, fill='#333')
    s.text(QX + 10, 728, '文件页进 pcache，私有页是副本', size=10, fill='#333')
    s.rect(QX, 748, QW, 62, fill=C['lorange'], stroke=O, rx=6, sw=1.4)
    s.text(QX + 10, 768, '匿名页（sh 私有）', size=11.6, weight='bold', fill=O)
    s.text(QX + 10, 786, 'kalloc + memset 0', size=10.2, mono=True)
    s.text(QX + 10, 802, '第一次访问时才分配', size=10, fill='#333')
    # PTE arrows: address-space segment -> physical page
    ya_data, ya_code, ya_anon = AY + 30 + 17, AY + 30 + 34 + 23, AY + 30 + 34 + 46 + 17
    path(s, f'M{AX + AW},{ya_code} H{CX + 24} V{CY - 2}', G, sw=1.8)
    s.text(CX + 30, CY - 40, '代码 PTE：读缺页', size=10.4, fill=G, weight='bold')
    s.text(CX + 30, CY - 25, '→ 指向缓存页', size=10.4, fill=G, weight='bold')
    path(s, f'M{AX + AW},{ya_data} H{AX + AW + 22} V{697} H{QX + QW + 2}', O, sw=1.5)
    path(s, f'M{AX + AW},{ya_anon} H{AX + AW + 40} V{779} H{QX + QW + 2}', O, sw=1.5)

    # ------------------------------------------------------------------ ld-xv6 per-segment mapping
    LY = 850
    s.rect(30, LY, W - 60, 236, fill='#ffffff', stroke=G, rx=8, sw=1.6)
    s.text(46, LY + 28, '② 例子：ld-xv6 按段映射 libc.so（user/ldso.c load_libc）——全是 MAP_PRIVATE 文件映射，不再是「匿名内存 + pread 拷贝」',
           size=15, weight='bold', fill=G)
    s.text(46, LY + 50, 'libc.so 的 PT_LOAD：代码 off 0 / va 0 / filesz 0x97f2 R E；数据 off 0x97f8 / va 0xa7f8 / filesz 0x374 / memsz 0x3c0 RW'
                        '（.dynamic .got .data，.bss 尾 0x4c 字节）', size=11.5, fill='#333', mono=False)
    steps = [
        ('1  预留整个镜像', ['base = mmap(0, 0xb000, R|X,', '    MAP_PRIVATE, fd, 0)', '→ 一个 r-xp VMA，vm_pgoff 0',
                             '代码段 va == off，这一步', '已经就是代码段的映射'], G, C['lgreen']),
        ('2  数据段覆盖最后一页', ['mmap(base+0xa000, 0x1000, R|W,', '    MAP_PRIVATE|MAP_FIXED, fd, 0x9000)',
                                  '→ __do_munmap 切掉末页', '→ 新 rw-p VMA，vm_pgoff 9', '（va−off 须是页的整数倍）'], G, C['lgreen']),
        ('3  清 .bss 尾部', ['zero(base+0xab6c, 0x494)', '→ 写缺页，页还不在：', '文件页读进页缓存，',
                            '再复制成 A 的私有页', '.bss 超出一页才再 mmap 匿名'], O, C['lorange']),
        ('4  close(fd)，重定位', ['VMA 仍持有 vm_file', '重定位写 .got → 改的是', '第 3 步的私有页',
                                 '代码页从未被写过', ''], P, C['lpur']),
        ('5  调用 printf：取指缺页', ['私有文件映射 · 读缺页', 'shared_page_get(libc, 4)', '→ 映射页缓存里那一页',
                                    'PTE 只读，全系统一份', 'PageCache 不随进程数增长'], R, C['lred']),
    ]
    sw_ = (W - 60 - 32 - 4 * 18) / 5
    for i, (t, ls, col, fill) in enumerate(steps):
        x = 46 + i * (sw_ + 18)
        s.rect(x, LY + 66, sw_, 150, fill=fill, stroke=col, rx=6, sw=1.4)
        s.text(x + 10, LY + 88, t, size=12.5, weight='bold', fill=col)
        for j, l in enumerate(ls):
            s.text(x + 10, LY + 110 + j * 20, l, size=10.6, fill='#222', mono=l[:1].isascii() and l.strip()[:1].isascii())
        if i < 4:
            path(s, f'M{x + sw_},{LY + 141} H{x + sw_ + 16}', GR, sw=1.4)

    # ------------------------------------------------------------------ fault path
    FY0 = LY + 236 + 24
    s.rect(30, FY0, W - 60, 380, fill='#ffffff', stroke=R, rx=8, sw=1.6)
    s.text(46, FY0 + 28, '③ 第一次访问映射里的地址：缺页，内存这时才涨', size=15, weight='bold', fill=R)
    flow = [
        ('EL0 访问 va', 'ldr/str/取指 → 页表里没有 PTE\n→ Data/Instruction Abort'),
        ('usertrap()', 'kernel/core/trap.c\n读 FAR_EL1 = va'),
        ('handle_user_mm_fault', '写且 PTE_COW → cow_break\nva 在 brk 堆 → 堆缺页'),
        ('__handle_mm_fault', 'find_vma(vm, va)\n查权限 VM_READ/WRITE/EXEC'),
        ('index =', 'vm_pgoff +\n(va − vm_start)/4096'),
    ]
    bx, bw = 46, 270
    for i, (t1, t2) in enumerate(flow):
        x = bx + i * (bw + 30)
        s.rect(x, FY0 + 46, bw, 70, fill=C['lred'] if i == 0 else '#fff5f5', stroke=R, rx=6)
        s.text(x + 10, FY0 + 66, t1, size=12.2, weight='bold', mono=t1[:1].isascii(), fill=R)
        for j, l in enumerate(t2.split('\n')):
            s.text(x + 10, FY0 + 86 + j * 17, l, size=10.6, fill='#333', mono=l[:1].isascii())
        if i < len(flow) - 1:
            path(s, f'M{x + bw},{FY0 + 81} H{x + bw + 28}', R, sw=1.5)
    # branches
    brs = [
        ('文件 · MAP_SHARED', G, C['lgreen'],
         ['shared_page_get(vma, index)', '查 pcache；没有就 kalloc +', 'file_fill_page（块缓存 → 新页）', 'mapcount++；PTE 先只读，',
          '第一次写时再改可写（= 脏）']),
        ('文件 · MAP_PRIVATE · 读', G, C['lgreen'],
         ['shared_page_get + get_page', 'PTE 只读（VMA 可写则加 PTE_COW）', '和别的进程共用缓存页', '例：libc 代码页',
          '']),
        ('文件 · MAP_PRIVATE · 写（页不在）', O, C['lorange'],
         ['shared_page_get：文件页进 pcache', 'kalloc + 复制成私有页，PTE 可写', '（Linux do_cow_fault）', '例：ld-xv6 清 .bss → libc 数据页',
          '已在的 COW 页：cow_break 复制']),
        ('匿名 · MAP_PRIVATE', O, C['lorange'],
         ['kalloc + memset 0', '私有页，PTE 按 VMA 权限', '（Linux 读时先映射共用零页）', '例：malloc 大块、本图匿名 VMA',
          'fork 后写时复制']),
        ('匿名 · MAP_SHARED / /dev/zero', P, C['lpur'],
         ['shared_page_get(key = shm_object)', 'kalloc + memset 0，进 pcache', '页一直留到 shm_object 销毁', 'fork 的父子共用这一页',
          '（PostgreSQL 的 shared_buffers 就是这种）']),
        ('设备 · VM_PFNMAP', GR, C['lgray'],
         ['f_op->mmap 时 remap_pfn_range', '已装好 PTE，不缺页', '或 vm_ops->fault 返回帧号', '例：/dev/fb0、/dev/mem',
          '']),
    ]
    ry = FY0 + 150
    rw = (W - 60 - 32 - 5 * 14) / 6
    for i, (title, col, fill, lines) in enumerate(brs):
        x = 46 + i * (rw + 14)
        s.rect(x, ry, rw, 150, fill=fill, stroke=col, rx=6, sw=1.4)
        s.text(x + 10, ry + 20, title, size=11.8, weight='bold', fill=col)
        for j, l in enumerate(lines):
            s.text(x + 10, ry + 42 + j * 20, l, size=10.4, fill='#333', mono=l[:1].isascii() and l[:1] != '（')
        path(s, f'M{46 + 4 * (bw + 30) + bw / 2},{FY0 + 116} C{46 + 4 * (bw + 30) + bw / 2},{ry - 20} {x + rw / 2},{ry - 26} '
                f'{x + rw / 2},{ry - 2}', col, sw=1.1)
    s.text(46, ry + 182, '最后：sync_icache_page（可执行页）→ 在 vm->lock 下写 PTE（PA | 权限 | PTE_AF | PTE_V）→ flush_tlb → 回到 EL0 重新执行那条指令。'
                         '  munmap / exit：zap_range 拆 PTE，共享文件的脏页 writeback_page 写回，私有页 put_user_page。',
           size=11.6, fill='#333')
    s.text(46, ry + 204, '对比 Linux：VMA 用 maple tree、相邻 VMA 会合并、页缓存挂在 inode->i_mapping、匿名读缺页先映射零页、'
                         '内存紧张时回收干净的文件页；xv6 都做了简化，但「mmap 只建 VMA，缺页才分配」这条主线相同。',
           size=11.6, fill=GR)

    h = FY0 + 380 + 30
    out = os.path.join(OUT, 'xv6-mmap.svg')
    s.save(out, h)
    txt = open(out).read().replace('<svg ', '<svg xml:space="preserve" ', 1)
    open(out, 'w').write(txt)


if __name__ == '__main__':
    main()
