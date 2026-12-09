#!/usr/bin/env python3
"""PLT/GOT and the R_AARCH64_JUMP_SLOT relocation for one call, printf in
/bin/ls: the ELF sections involved (left), what ld-xv6.so does with one
.rela.plt entry (middle) and the call path before/after the GOT is filled
(right).

  python3 tools/plt_got_svg.py  ->  doc/readme/images/ls-plt-got.svg

Every number is from `aarch64-elf-readelf -SdrW --dyn-syms` and
`aarch64-elf-objdump -d -s` of user/_ls and user/libc.so in the current
build; libc's base is the first anonymous mmap, MMAP_TOP - 0xb000.
"""
import os, sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from rpi3_sdio_wifi_svg import Svg, C  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, 'doc/readme/images')
W = 1500


def mono(t):
    return t[:1].isascii() and t[:1] not in '·→…'


def badge(s, x, y, n, col):
    s.o(f'<circle cx="{x}" cy="{y}" r="10" fill="{col}"/>')
    s.text(x, y + 4, n, size=11, fill='#fff', anchor='middle', weight='bold')


def main():
    s = Svg(W)
    s.text(20, 32, 'PLT / GOT 与动态重定位：/bin/ls 里的一次 printf', size=19, weight='bold', fill='#111')
    s.text(20, 54, '代码段从不修改：调用先到 PLT 桩，桩从 GOT 槽里取地址再跳；ld-xv6.so 按 .rela.plt 把 libc 里的真实地址写进 GOT 槽。'
           '数字取自 aarch64-elf-readelf / objdump。', size=12, fill=C['gray'])
    P = C['purple']

    # ------------------------------------------------------------ left: file
    LX, LW = 20, 450
    s.text(LX, 84, 'user/_ls 文件（readelf -S）', size=14, weight='bold', fill='#111')
    secs = [
        ('ro', None),
        ('0x158', '.interp', ['"/lib/ld-xv6.so"：exec 据此加载 ld.so'], C['gray'], ''),
        ('0x168', '.hash', ['nbucket 3, nchain 15：ld-xv6 只取符号个数'], C['gray'], ''),
        ('0x1b8', '.dynsym', ['[1] strcpy   UND', '[2] printf   UND  value 0  st_name 0x20', '…  [14] close'], C['blue'], '③'),
        ('0x320', '.dynstr', ['0x33f "fprintf\\0"：printf = 0x340', '（与 fprintf 共用后缀）'], C['blue'], '③'),
        ('0x380', '.rela.plt', ['13 条 Elf64_Rela，每条 24 字节', 'r_offset 0x1a48  r_info 0x2_00000402', 'r_addend 0'], P, '②'),
        ('0x4b8', '.plt', ['PLT0 0x4b8：ldr x17, GOT[2]; br x17', 'printf@plt 0x4e8：adrp / ldr / add / br'], C['green'], ''),
        ('0x5a8', '.text', ['0x780: bl 0x4e8 <printf@plt>'], C['green'], ''),
        ('rw', None),
        ('0x1900', '.dynamic', ['NEEDED libc.so · HASH · SYMTAB · STRTAB', 'JMPREL 0x380 · PLTRELSZ 312 = 13 × 24'], P, '①'),
        ('0x1a28', '.got.plt', ['GOT[0..2] 保留，GOT[2] = 0', '0x1a48 printf 槽 = 0x4b8（指向 PLT0）'], C['gold'], '⑥'),
    ]
    y = 96
    for sec in secs:
        if sec[1] is None:
            lab = 'LOAD #1  R E  文件 0x0–0x8f9 → VA 0x0（只读代码）' if sec[0] == 'ro' else \
                  'LOAD #2  RW   文件 0x900 → VA 0x1900（可写数据）'
            s.rect(LX, y, LW, 22, fill=C['lgray'], stroke='#bbb', rx=3)
            s.text(LX + 8, y + 15, lab, size=11, fill='#444', weight='bold')
            y += 28
            continue
        addr, name, lines, col, b = sec
        h = 12 + 16 * len(lines)
        s.rect(LX, y, LW, h, fill='#fff', stroke=col, sw=1.4, rx=4)
        s.rect(LX, y, 5, h, fill=col, stroke=col, rx=0)
        s.text(LX + 14, y + 17, addr, size=11, mono=True, fill=C['gray'])
        s.text(LX + 70, y + 17, name, size=12.5, mono=True, weight='bold', fill=col)
        for j, ln in enumerate(lines):
            s.text(LX + 160, y + 17 + j * 16, ln, size=11, mono=mono(ln))
        if b:
            badge(s, LX + LW - 16, y + 13, b, P)
        y += h + 6
    left_bottom = y

    # ------------------------------------------------------ middle: ld-xv6
    MX, MW = 510, 450
    s.text(MX, 84, 'ld-xv6.so 处理一条 .rela.plt（user/ldso.c）', size=14, weight='bold', fill='#111')
    steps = [
        ('①', 'parse_dynamic：读 .dynamic', ['JMPREL 0x380、PLTRELSZ 312 → 13 条', 'SYMTAB 0x1b8、STRTAB 0x320、HASH 0x168']),
        ('②', '取一条 Rela：relocate_table', ['r_offset = 0x1a48  → where = base 0 + 0x1a48',
                                          'r_info   = 0x0000_0002_0000_0402',
                                          '  高 32 位 sym = 2，低 32 位 type = 0x402',
                                          '  0x402 = 1026 = R_AARCH64_JUMP_SLOT']),
        ('③', '符号名：.dynsym[2] → .dynstr', ['st_name 0x20 → 0x320 + 0x20 = "printf"', 'shndx = UND：ls 里没有定义']),
        ('④', 'resolve("printf")：先 ls 后 libc', ['lookup(ls)：UND 跳过 → 没找到',
                                               'lookup(libc)：[11] printf value 0x4e8c', '（线性扫描 .dynsym，逐个 streq）']),
        ('⑤', '算值：S + A', ['libc.base + st_value + addend', '= 0x3fefff5000 + 0x4e8c + 0', '= 0x3fefff9e8c']),
        ('⑥', '写 GOT：*where = value', ['*(uint64 *)0x1a48 = 0x3fefff9e8c', '13 条逐一做完（libc 自己的 74 条先做）']),
    ]
    y = 96
    for i, (n, head, lines) in enumerate(steps):
        h = 30 + 16 * len(lines)
        s.rect(MX, y, MW, h, fill=C['lpur'], stroke=P, sw=1.4, rx=6)
        badge(s, MX + 18, y + 16, n, P)
        s.text(MX + 36, y + 21, head, size=12.5, weight='bold', fill=P)
        for j, ln in enumerate(lines):
            s.text(MX + 36, y + 40 + j * 16, ln, size=11, mono=mono(ln.strip()))
        if i < len(steps) - 1:
            s.line(MX + MW / 2, y + h, MX + MW / 2, y + h + 10, col=P, sw=1.6)
        y += h + 12
    mid_bottom = y

    # ------------------------------------------------------ right: runtime
    RX, RW = 1010, 470
    s.text(RX, 84, '运行时：ls 调用 printf（objdump -d）', size=14, weight='bold', fill='#111')
    G = C['green']
    s.rect(RX, 96, RW, 52, fill='#fff', stroke=G, sw=1.5, rx=6)
    s.text(RX + 12, 116, '.text  0x780', size=12.5, weight='bold', fill=G, mono=True)
    s.text(RX + 12, 136, '97ffff5a   bl 0x4e8 <printf@plt>', size=11.5, mono=True)
    s.text(RX + RW - 10, 116, 'PC 相对，无需重定位', size=10.5, anchor='end', fill=C['gray'])
    s.line(RX + 150, 148, RX + 150, 172, col='#333', sw=1.8)
    s.text(RX + 158, 165, 'imm26 = −0xa6，×4 = −0x298：0x780 − 0x298 = 0x4e8', size=10.5, fill='#333')

    s.rect(RX, 174, RW, 104, fill='#fff', stroke=G, sw=1.5, rx=6)
    s.text(RX + 12, 194, '.plt  printf@plt  0x4e8（只读、可执行）', size=12.5, weight='bold', fill=G)
    for j, (c, cm) in enumerate([('adrp x16, 0x1000', 'GOT 所在页'), ('ldr  x17, [x16, #0xa48]', 'x17 = *(0x1a48)'),
                                 ('add  x16, x16, #0xa48', '槽地址，延迟绑定才用'), ('br   x17', '跳到槽里的地址')]):
        s.text(RX + 12, 214 + j * 16, c, size=11.5, mono=True)
        s.text(RX + 230, 214 + j * 16, '; ' + cm, size=11, fill=C['gray'])
    s.line(RX + 150, 278, RX + 150, 300, col='#333', sw=1.8)
    s.text(RX + 158, 294, 'ldr 读 GOT 槽', size=10.5, fill='#333')

    gy = 302
    s.rect(RX, gy, RW, 120, fill=C['lyel'], stroke=C['gold'], sw=1.6, rx=6)
    s.text(RX + 12, gy + 20, '.got.plt  0x1a48  printf 槽（可写数据）', size=12.5, weight='bold', fill=C['gold'])
    badge(s, RX + RW - 18, gy + 16, '⑥', P)
    s.rect(RX + 12, gy + 32, 210, 76, fill='#fff', stroke='#bbb', rx=4, dash=True)
    s.text(RX + 22, gy + 50, '填之前（文件里的初值）', size=11, fill=C['gray'])
    s.text(RX + 22, gy + 72, '0x00000000000004b8', size=12, mono=True, fill=C['red'])
    s.text(RX + 22, gy + 92, '→ PLT0', size=11, fill=C['red'])
    s.rect(RX + 240, gy + 32, 218, 76, fill='#fff', stroke=P, sw=1.6, rx=4)
    s.text(RX + 250, gy + 50, '填之后（ld-xv6 ⑥ 写入）', size=11, fill=P)
    s.text(RX + 250, gy + 72, '0x0000003fefff9e8c', size=12, mono=True, fill=P, weight='bold')
    s.text(RX + 250, gy + 92, '→ libc printf', size=11, fill=P)
    s.line(RX + 222, gy + 70, RX + 238, gy + 70, col=P, sw=1.6)

    # left branch: PLT0 (never reached)
    by = gy + 150
    s.line(RX + 110, gy + 120, RX + 110, by - 2, col=C['red'], sw=1.4, dash=True)
    s.rect(RX, by, 220, 92, fill='#fff', stroke=C['red'], sw=1.2, rx=6, dash=True)
    s.text(RX + 10, by + 18, 'PLT0 0x4b8（延迟绑定入口）', size=11.5, weight='bold', fill=C['red'])
    s.text(RX + 10, by + 36, 'ldr x17, [GOT[2] 0x1a38]; br', size=10.5, mono=True)
    s.text(RX + 10, by + 54, 'glibc：_dl_runtime_resolve', size=10.5, mono=True, fill=C['gray'])
    s.text(RX + 10, by + 72, 'ld-xv6：GOT[2] = 0，从不走到', size=10.5, fill=C['red'])
    s.text(RX + 10, by + 88, '（若 GOT 没填 → elr = 0 异常）', size=10.5, fill=C['red'])
    # right branch: libc
    s.line(RX + 350, gy + 120, RX + 350, by - 2, col=P, sw=2)
    s.text(RX + 358, gy + 140, 'br x17', size=10.5, mono=True, fill=P)
    s.rect(RX + 240, by, 230, 92, fill=C['lpur'], stroke=P, sw=1.6, rx=6)
    s.text(RX + 250, by + 18, 'libc.so  printf', size=12.5, weight='bold', fill=P)
    s.text(RX + 250, by + 38, 'base 0x3fefff5000', size=11, mono=True)
    s.text(RX + 250, by + 56, '+ st_value 0x4e8c', size=11, mono=True)
    s.text(RX + 250, by + 74, '= 0x3fefff9e8c', size=11, mono=True, weight='bold')
    right_bottom = by + 92

    # ------------------------------------------------------- bottom notes
    y = max(left_bottom, mid_bottom, right_bottom) + 16
    s.rect(20, y, 1460, 136, fill='#fff', stroke='#bbb', rx=8)
    s.text(36, y + 24, '概念', size=14, weight='bold', fill='#111')
    notes = [
        ('动态重定位：', '链接时不知道的地址先留一条「把符号 S 的地址填到 r_offset」的记录（.rela.*），加载后由 ld.so 补上；只改可写数据（GOT），代码页不动。'),
        ('为什么要 PLT：', 'bl 只能跳到链接时已知的 PC 相对目标。PLT 桩就在 ls 自己里面，地址已知；真正的目标放进 GOT，运行时再填。'),
        ('立即绑定：', 'ld-xv6 在 main 之前填完全部槽（ls 13 条、libc 74 条），以后每次调用只是 bl → ldr → br；glibc 默认延迟绑定，第一次经 PLT0 解析。'),
        ('其他类型：', 'RELATIVE = base + addend（自身指针，不查符号）；GLOB_DAT = 外部变量地址进 .got；ABS64 = 数据里的绝对地址。ld-xv6 支持这四种。'),
        ('libc 也有 PLT：', 'libc 内部互调（printf → vprintf）也走自己的 PLT/GOT，允许程序覆盖 libc 函数；所以查找顺序是先主程序、后 libc。'),
    ]
    for i, (h, t) in enumerate(notes):
        s.text(36, y + 48 + i * 18, h, size=12, weight='bold', fill=C['blue'])
        s.text(150, y + 48 + i * 18, t, size=12)
    os.makedirs(OUT, exist_ok=True)
    s.save(os.path.join(OUT, 'ls-plt-got.svg'), y + 150)


if __name__ == '__main__':
    main()
