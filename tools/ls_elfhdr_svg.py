#!/usr/bin/env python3
"""Where the ELF header and the program headers of /bin/ls point: the 64
header bytes field by field, the five program headers, the file layout they
describe and how the two PT_LOAD segments land in memory.

  python3 tools/ls_elfhdr_svg.py [user/_ls]  ->  doc/readme/images/ls-elf-header.svg

The header and program headers are decoded here with struct; section
offsets come from aarch64-elf-readelf -SW (READELF= to override).
"""
import os, struct, sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from rpi3_sdio_wifi_svg import Svg, C  # noqa: E402
from ls_elf_svg import sections  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, 'doc/readme/images')
W = 1500
P, G, B, GOLD, GR, T, R = C['purple'], C['green'], C['blue'], C['gold'], C['gray'], C['teal'], C['red']
PT = {1: 'LOAD', 2: 'DYNAMIC', 3: 'INTERP', 6: 'PHDR', 0x6474e551: 'GNU_STACK'}


def flags(f):
    return ('R' if f & 4 else ' ') + ('W' if f & 2 else ' ') + ('E' if f & 1 else ' ')


def main():
    path = sys.argv[1] if len(sys.argv) > 1 else os.path.join(ROOT, 'user/_ls')
    data = open(path, 'rb').read()
    (e_type, e_machine, e_version, e_entry, e_phoff, e_shoff, e_flags, e_ehsize, e_phentsize, e_phnum,
     e_shentsize, e_shnum, e_shstrndx) = struct.unpack_from('<HHIQQQIHHHHHH', data, 16)
    phs = [dict(zip(('type', 'flags', 'off', 'va', 'pa', 'fsz', 'msz', 'align'),
                    struct.unpack_from('<IIQQQQQQ', data, e_phoff + i * e_phentsize))) for i in range(e_phnum)]
    secs = sections(path)
    byname = {x['name']: x for x in secs}
    shend = e_shoff + e_shnum * e_shentsize

    s = Svg(W)
    s.text(20, 32, f'/bin/ls 的 ELF 头和程序头指向哪里（文件 {len(data)} 字节）', size=19, weight='bold', fill='#111')
    s.text(20, 54, 'ELF 头是目录：e_phoff 指向程序头表（加载用），e_shoff 指向节头表（链接/调试用），e_entry 是入口的虚拟地址。'
           '程序头里只有 PT_LOAD 要搬字节，其余三项指向的范围已在 LOAD 之内。', size=12, fill=GR)

    # ---------------------------------------------------------- header fields
    fields = [  # (offset, size, name, value text, meaning, colour)
        (0, 4, 'magic', '7f "ELF"', 'exec 检查 ELF_MAGIC', GR),
        (4, 1, 'EI_CLASS', '2 = ELF64', 'exec 检查 elf[0] == 2', GR),
        (5, 1, 'EI_DATA', '1 = 小端', 'exec 检查 elf[1] == 1', GR),
        (6, 1, 'EI_VERSION', '1', '', GR),
        (7, 9, 'EI_OSABI / pad', '0 = System V', '', '#bbb'),
        (16, 2, 'e_type', f'{e_type} = ET_DYN', 'PIE → exec 当作动态程序', C['orange']),
        (18, 2, 'e_machine', f'0x{e_machine:x} = AArch64', 'exec 检查 EM_AARCH64', C['orange']),
        (20, 4, 'e_version', str(e_version), '', '#bbb'),
        (24, 8, 'e_entry', f'0x{e_entry:x}', '入口虚拟地址 → main（AT_ENTRY）', R),
        (32, 8, 'e_phoff', f'0x{e_phoff:x}', '程序头表的文件偏移', T),
        (40, 8, 'e_shoff', f'0x{e_shoff:x}', '节头表的文件偏移（文件末尾）', B),
        (48, 4, 'e_flags', f'0x{e_flags:x}', '', '#bbb'),
        (52, 2, 'e_ehsize', str(e_ehsize), 'ELF 头大小', GR),
        (54, 2, 'e_phentsize', str(e_phentsize), '每个程序头字节数', T),
        (56, 2, 'e_phnum', str(e_phnum), '程序头个数', T),
        (58, 2, 'e_shentsize', str(e_shentsize), '每个节头字节数', B),
        (60, 2, 'e_shnum', str(e_shnum), '节头个数', B),
        (62, 2, 'e_shstrndx', str(e_shstrndx), '节名表 = 第 25 节 .shstrtab', B),
    ]
    colour = {}
    for off, n, name, *_rest, col in fields:
        for k in range(off, off + n):
            colour[k] = (col, name)
    LX = 20
    s.text(LX, 88, 'ELF 头：文件 0x00–0x3f（xxd）', size=14, weight='bold', fill='#111')
    CW, CH = 29, 24
    for r in range(4):
        yy = 98 + r * (CH + 4)
        s.text(LX + 34, yy + 16, f'{r * 16:02x}', size=10.5, mono=True, anchor='end', fill=GR)
        for c in range(16):
            k = r * 16 + c
            col, _ = colour[k]
            s.rect(LX + 40 + c * CW, yy, CW - 2, CH, fill=col, stroke=col, rx=2, op=0.18 if col in ('#bbb', GR) else 0.28)
            s.text(LX + 40 + c * CW + (CW - 2) / 2, yy + 16, f'{data[k]:02x}', size=11, mono=True, anchor='middle')
    y = 98 + 4 * (CH + 4) + 10
    s.text(LX + 6, y + 12, '偏移', size=10.5, weight='bold', fill='#444')
    s.text(LX + 46, y + 12, '字段', size=10.5, weight='bold', fill='#444')
    s.text(LX + 150, y + 12, '值', size=10.5, weight='bold', fill='#444')
    s.text(LX + 290, y + 12, '用途', size=10.5, weight='bold', fill='#444')
    y += 18
    rowy = {}
    for off, n, name, val, mean, col in fields:
        rowy[name] = y
        s.rect(LX, y, 560, 18, fill='#fff', stroke='#e3e3e3', rx=0)
        s.rect(LX, y, 4, 18, fill=col, stroke=col, rx=0)
        s.text(LX + 8, y + 13, f'0x{off:02x}', size=10.5, mono=True, fill=GR)
        s.text(LX + 46, y + 13, name, size=10.5, mono=True, weight='bold', fill=col if col not in ('#bbb',) else GR)
        s.text(LX + 150, y + 13, val, size=10.5, mono=val[:1].isascii())
        s.text(LX + 290, y + 13, mean, size=10.5, fill=GR)
        y += 18

    # ---------------------------------------------------------- program headers
    y += 22
    s.text(LX, y, f'程序头表：文件 0x{e_phoff:x}，{e_phnum} × {e_phentsize} 字节（readelf -lW）', size=14, weight='bold', fill='#111')
    y += 10
    pcols = [(0, 'p_type'), (70, 'flags'), (112, 'p_offset'), (182, 'p_vaddr'), (252, 'p_filesz'), (322, 'p_memsz'),
             (392, 'p_align'), (452, 'exec')]
    for x, t in pcols:
        s.text(LX + 8 + x, y + 14, t, size=10.5, weight='bold', fill='#444')
    y += 20
    phcol, phy = [], []
    for i, p in enumerate(phs):
        name = PT.get(p['type'], hex(p['type']))
        col = T if name == 'LOAD' and not p['flags'] & 2 else GOLD if name == 'LOAD' else P
        if name == 'LOAD':
            col = T if not p['flags'] & 2 else GOLD
        phcol.append(col)
        phy.append(y)
        s.rect(LX, y, 560, 22, fill=C['lteal'] if col == T else C['lyel'] if col == GOLD else '#fff', stroke=col, sw=1.2, rx=0)
        vals = [name, flags(p['flags']), f"0x{p['off']:x}", f"0x{p['va']:x}", f"0x{p['fsz']:x}", f"0x{p['msz']:x}",
                f"0x{p['align']:x}", '搬字节' if name == 'LOAD' else '跳过']
        for (x, _), v in zip(pcols, vals):
            s.text(LX + 8 + x, y + 15, v, size=10.5, mono=x < 452, fill=col if x in (0, 452) else '#222',
                   weight='bold' if x in (0, 452) else 'normal')
        y += 22
    left_bottom = y

    # ---------------------------------------------------------- file layout
    FX, FW = 730, 250
    s.text(FX, 88, '文件（偏移）', size=14, weight='bold', fill='#111')
    load1, load2 = [p for p in phs if p['type'] == 1]
    debug_start = min(x['off'] for x in secs if x['name'] in ('.comment',) or x['name'].startswith('.debug'))
    rows = [  # (start, end, label, kind)
        (0, e_ehsize, 'ELF 头', 'l1'),
        (e_phoff, e_phoff + e_phnum * e_phentsize, '程序头表', 'l1'),
        (byname['.interp']['off'], byname['.hash']['off'], '.interp', 'l1'),
        (byname['.hash']['off'], byname['.plt']['off'], '.hash .dynsym .dynstr .rela.plt', 'l1'),
        (byname['.plt']['off'], byname['.text']['off'], '.plt', 'l1'),
        (byname['.text']['off'], byname['.rodata']['off'], '.text', 'l1'),
        (byname['.rodata']['off'], load1['off'] + load1['fsz'], '.rodata', 'l1'),
        (load1['off'] + load1['fsz'], load2['off'], '对齐填充', 'pad'),
        (byname['.dynamic']['off'], byname['.got']['off'], '.dynamic', 'l2'),
        (byname['.got']['off'], load2['off'] + load2['fsz'], '.got .got.plt', 'l2'),
        (load2['off'] + load2['fsz'], e_shoff, '.comment .debug_* .symtab .strtab .shstrtab', 'no'),
        (e_shoff, shend, '节头表', 'no'),
    ]
    hts = {'ELF 头': 34, '程序头表': 52, '.interp': 22, '.text': 52, '对齐填充': 16, '节头表': 40,
           '.comment .debug_* .symtab .strtab .shstrtab': 54}
    y = 100
    fpos = {}
    for st, en, lab, kind in rows:
        h = hts.get(lab, 30)
        fill = {'l1': C['lteal'], 'l2': C['lyel'], 'pad': '#fff', 'no': C['lgray']}[kind]
        stroke = {'l1': T, 'l2': GOLD, 'pad': '#ccc', 'no': '#aaa'}[kind]
        s.rect(FX, y, FW, h, fill=fill, stroke=stroke, sw=1.2, rx=0)
        s.text(FX + FW - 6, y + 12, f'0x{st:x}', size=10, mono=True, anchor='end', fill=GR)
        s.text(FX + 8, y + h / 2 + 4, lab if len(lab) < 34 else '.comment .debug_* .symtab …', size=11 if len(lab) < 24 else 10.5, mono=lab[0] == '.', weight='bold' if kind != 'pad' else 'normal',
               fill='#222' if kind != 'pad' else GR)
        fpos[lab] = (y, y + h)
        y += h
    s.text(FX + FW - 6, y + 14, f'0x{shend:x}（文件末尾）', size=10, mono=True, anchor='end', fill=GR)
    file_bottom = y

    # ---------------------------------------------------------- memory layout
    MX, MW = 1120, 200
    s.text(MX, 88, '内存（虚拟地址）', size=14, weight='bold', fill='#111')
    l1top, l1bot = fpos['ELF 头'][0], fpos['.rodata'][1]
    mrows = [(l1top, l1bot, 0x0, 'LOAD #1 内容', 'l1')]
    y = l1bot
    mrows.append((y, y + 26, load1['va'] + load1['fsz'], '零（uvmalloc 清零）', 'pad'))
    y += 26
    m2top = y
    y += (fpos['.got .got.plt'][1] - fpos['.dynamic'][0])
    mrows.append((m2top, y, load2['va'], 'LOAD #2 内容', 'l2'))
    mrows.append((y, y + 24, load2['va'] + load2['fsz'], '.bss 0x%x：零' % (load2['msz'] - load2['fsz']), 'l2b'))
    y += 24
    mrows.append((y, y + 26, load2['va'] + load2['msz'], '余量；0x2000 起 ld-xv6.so', 'pad'))
    y += 26
    for a, b, va, lab, kind in mrows:
        fill = {'l1': C['lteal'], 'l2': C['lyel'], 'l2b': '#fffbe6', 'pad': '#fff'}[kind]
        stroke = {'l1': T, 'l2': GOLD, 'l2b': GOLD, 'pad': '#ccc'}[kind]
        s.rect(MX, a, MW, b - a, fill=fill, stroke=stroke, sw=1.2, rx=0, dash=kind == 'l2b')
        s.text(MX + MW - 6, a + 12, f'0x{va:x}', size=10, mono=True, anchor='end', fill=GR)
        if kind == 'l1':
            for st, en, fl, k2 in rows:
                if k2 == 'l1':
                    fa_, fb_ = fpos[fl]
                    s.line(MX, fb_, MX + MW, fb_, col='#9cc', sw=0.8, arrow=False)
                    s.text(MX + 8, (fa_ + fb_) / 2 + 4, fl if len(fl) < 24 else '.hash … .rela.plt', size=10.5, mono=fl[0] == '.', fill='#355')
            continue
        s.text(MX + 8, a + (b - a) / 2 + 4, lab, size=10.5 if kind in ('pad', 'l2b') else 11.5,
               weight='bold' if kind in ('l1', 'l2') else 'normal', fill='#222' if kind != 'pad' else GR)
    # mapping trapezoids
    f2top, f2bot = fpos['.dynamic'][0], fpos['.got .got.plt'][1]
    for (fa, fb, ma, mb, col, lab) in ((l1top, l1bot, l1top, l1bot, T, 'LOAD #1 R E\n0x0+0x8f9 → 0x0'),
                                       (f2top, f2bot, m2top, m2top + (f2bot - f2top), GOLD,
                                        'LOAD #2 RW\n0x900+0x1a8 → 0x1900')):
        s.o(f'<path d="M{FX + FW},{fa} L{MX},{ma} L{MX},{mb} L{FX + FW},{fb} Z" fill="{col}" fill-opacity="0.12" '
            f'stroke="{col}" stroke-width="1" stroke-dasharray="4 3"/>')
        for j, t in enumerate(lab.split('\n')):
            s.text((FX + FW + MX) / 2, (fa + fb + ma + mb) / 4 - 4 + j * 15, t, size=11 if j == 0 else 10.5,
                   anchor='middle', weight='bold' if j == 0 else 'normal', fill=col, mono=j == 1)
    # entry marker on memory .text
    ty = (fpos['.text'][0] + fpos['.text'][1]) / 2
    s.line(MX + MW + 40, ty, MX + MW + 2, ty, col=R, sw=2)
    s.text(MX + MW + 44, ty - 4, 'e_entry', size=11, mono=True, weight='bold', fill=R)
    s.text(MX + MW + 44, ty + 12, '0x5a8 = main', size=10.5, mono=True, fill=R)
    s.text(MX + MW + 44, ty + 26, '（ld.so 经 AT_ENTRY 调用）', size=10, fill=R)
    s.line(MX + MW + 40, (fpos['程序头表'][0] + fpos['程序头表'][1]) / 2, MX + MW + 2,
           (fpos['程序头表'][0] + fpos['程序头表'][1]) / 2, col=P, sw=1.6)
    s.text(MX + MW + 44, fpos['程序头表'][0] + 22, 'AT_PHDR', size=11, mono=True, weight='bold', fill=P)
    s.text(MX + MW + 44, fpos['程序头表'][0] + 38, '= base + e_phoff', size=10.5, mono=True, fill=P)

    # ---------------------------------------------------------- header arrows
    def harrow(name, ty, col, label, dash=False):
        y0 = rowy[name] + 9
        path = f'M{LX + 560},{y0} C{LX + 620},{y0} {FX - 90},{ty} {FX - 2},{ty}'
        da = ' stroke-dasharray="5 4"' if dash else ''
        s.o(f'<path d="{path}" fill="none" stroke="{col}" stroke-width="1.8"{da} marker-end="url(#ar)"/>')
        if label:
            s.text(FX - 64, ty - 6, label, size=10, fill=col, anchor='end')
    harrow('e_phoff', fpos['程序头表'][0] + 10, T, '')
    harrow('e_shoff', fpos['节头表'][0] + 12, B, '')
    harrow('e_shstrndx', fpos['.comment .debug_* .symtab .strtab .shstrtab'][1] - 8, B, '', dash=True)
    harrow('e_entry', (fpos['.text'][0] + fpos['.text'][1]) / 2, R, '')

    # ---------------------------------------------------------- program header brackets on the file bar
    def span_y(off, size):
        for st, en, lab, kind in rows:
            if st <= off < max(en, st + 1):
                a, b = fpos[lab]
                y0 = a + (b - a) * (off - st) / max(en - st, 1)
                break
        end = off + size
        for st, en, lab, kind in rows:
            if st < end <= en:
                a, b = fpos[lab]
                return y0, a + (b - a) * (end - st) / max(en - st, 1)
        return y0, y0 + 6
    for i, p in enumerate(phs):
        y0, y1 = span_y(p['off'], max(p['fsz'], 1))
        if p['type'] == 1:
            y1 = fpos['.rodata'][1] if p['off'] == 0 else fpos['.got .got.plt'][1]
        bx = FX - 18 - i * 0  # same column; colours tell them apart
        bx = FX - 60 + i * 10
        s.o(f'<path d="M{bx + 6},{y0 + 1} h-6 V{y1 - 1} h6" fill="none" stroke="{phcol[i]}" stroke-width="2.4"/>')
        # link from the program header row
        sy = phy[i] + 11
        s.o(f'<path d="M{LX + 560},{sy} C{LX + 600},{sy} {bx - 30},{(y0 + y1) / 2} {bx - 2},{(y0 + y1) / 2}" fill="none" '
            f'stroke="{phcol[i]}" stroke-width="1.2" stroke-opacity="0.75" marker-end="url(#ar)"/>')

    # ---------------------------------------------------------- notes
    y = max(left_bottom, file_bottom, y) + 30
    s.rect(20, y, 1460, 126, fill='#fff', stroke='#bbb', rx=8)
    s.text(36, y + 24, '为什么加载时只有两项', size=14, weight='bold', fill='#111')
    notes = [
        ('只认 PT_LOAD：', 'exec 的 loadimage 对 type != ELF_PROG_LOAD 一律 continue；只有 LOAD 的意思是「文件 [off, off+filesz) 放到 vaddr，补零到 memsz」。'),
        ('其余三项在 LOAD 里：', 'PHDR（0x40）、INTERP（0x158）在 LOAD #1 内，DYNAMIC（0x900）在 LOAD #2 内；它们只是指针。INTERP 由内核在加载前直接从文件读出。'),
        ('按权限分两段：', '只读可执行（代码 + 常量，未用 -z separate-code）和可读写（GOT 要被 ld.so 改写、.bss）；vaddr − off = 0x1000，代码与数据不共页。'),
        ('其余不加载：', f'.comment/.debug_*/.symtab/.strtab/.shstrtab 和节头表（0x{load2["off"] + load2["fsz"]:x}–0x{shend:x}）只给链接器和调试器；'
                     f'实际装入 0x{load1["fsz"]:x} + 0x{load2["fsz"]:x} = {load1["fsz"] + load2["fsz"]} 字节。'),
    ]
    for i, (h, t) in enumerate(notes):
        s.text(36, y + 48 + i * 19, h, size=12, weight='bold', fill=B)
        s.text(176, y + 48 + i * 19, t, size=12)
    os.makedirs(OUT, exist_ok=True)
    s.save(os.path.join(OUT, 'ls-elf-header.svg'), y + 140)


if __name__ == '__main__':
    main()
