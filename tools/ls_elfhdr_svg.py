#!/usr/bin/env python3
"""Where the ELF header and the program headers of /bin/ls point: the 64
header bytes field by field, the five program headers, the file layout they
describe, the references between sections (section headers -> sections,
.dynamic tags -> tables, .rela.plt -> GOT/.dynsym, PLT -> GOT) and how the
two PT_LOAD segments land in memory (link view vs execution view).

  python3 tools/ls_elfhdr_svg.py [user/_ls]  ->  doc/readme/images/ls-elf-header.svg

The header and program headers are decoded here with struct; section
offsets come from aarch64-elf-readelf -SW (READELF= to override).
"""
import os, re, struct, subprocess, sys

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

    # ---------------------------------------------------------- file layout (link view)
    FX, FW = 770, 300
    s.text(FX, 84, '文件 = 链接视图：节（readelf -S）', size=14, weight='bold', fill='#111')
    load1, load2 = [p for p in phs if p['type'] == 1]
    dyn = []
    for ln in subprocess.run([os.environ.get('READELF', 'aarch64-elf-readelf'), '-dW', path], check=True,
                             capture_output=True, text=True).stdout.splitlines():
        m = re.match(r'\s*0x[0-9a-f]+ \((\w+)\)\s+(.*)$', ln)
        if m:
            dyn.append((m.group(1), m.group(2).strip()))
    secidx = {x['name']: i + 1 for i, x in enumerate(secs)}
    nload = [x for x in secs if x['flags'] and 'A' in x['flags']]
    dbg = [x for x in secs if x['name'] == '.comment' or x['name'].startswith('.debug')]
    sht_lines = [(f"[{secidx[x['name']]:>2}] {x['name']:<10} 0x{x['off']:x}" + ('  NOBITS，不占文件' if x['type'] == 'NOBITS' else ''),
                  x['name']) for x in nload]
    sht_lines.append((f"[{secidx[dbg[0]['name']]}–{secidx[dbg[-1]['name']]}] .comment .debug_*", 'debug'))
    sht_lines.append((f"[{secidx['.symtab']}–{secidx['.shstrtab']}] .symtab .strtab .shstrtab", 'syms'))

    def dv(tag):
        return next((v for t, v in dyn if t == tag), '')
    ent = [
        ('ehdr', 'ELF 头', 0, [f'e_entry 0x{e_entry:x} · e_phoff 0x{e_phoff:x}', f'e_shoff 0x{e_shoff:x} · e_shstrndx {e_shstrndx}'], 'l1'),
        ('phdr', '程序头表', e_phoff, [f"[{i}] {PT.get(p['type'], '?'):<8} off 0x{p['off']:<4x} va 0x{p['va']:x}" for i, p in enumerate(phs)], 'l1'),
        ('.interp', '.interp', byname['.interp']['off'], ['"/lib/ld-xv6.so\\0"'], 'l1'),
        ('.hash', '.hash', byname['.hash']['off'], ['nbucket 3 · nchain 15'], 'l1'),
        ('.dynsym', '.dynsym', byname['.dynsym']['off'], ['15 × 24 B：[1..12,14] UND 函数，[13] _stack'], 'l1'),
        ('.dynstr', '.dynstr', byname['.dynstr']['off'], ['"\\0strcpy\\0memmove\\0…libc.so\\0_stack"'], 'l1'),
        ('.rela.plt', '.rela.plt', byname['.rela.plt']['off'], ['13 × 24 B JUMP_SLOT：r_offset → GOT 槽', '                   sym → .dynsym'], 'l1'),
        ('.plt', '.plt', byname['.plt']['off'], ['PLT0 + 13 桩：ldr x17, [GOT 槽]; br'], 'l1'),
        ('.text', '.text', byname['.text']['off'], ['main 0x5a8 · fmtname 0x5f8 · ls 0x6a4'], 'l1'),
        ('.rodata', '.rodata', byname['.rodata']['off'], ['7 个字符串（"ls: cannot open %s\\n" …）'], 'l1'),
        ('pad', '对齐填充', load1['off'] + load1['fsz'], [], 'pad'),
        ('.dynamic', '.dynamic', byname['.dynamic']['off'],
         [f'NEEDED   {dv("NEEDED").split("[")[-1].rstrip("]")}', f'HASH     {dv("HASH")}', f'STRTAB   {dv("STRTAB")}',
          f'SYMTAB   {dv("SYMTAB")}', f'PLTGOT   {dv("PLTGOT")}', f'JMPREL   {dv("JMPREL")}',
          f'PLTRELSZ {dv("PLTRELSZ").split()[0]} · PLTREL RELA', 'STRSZ · SYMENT · DEBUG · FLAGS_1 PIE · NULL'], 'l2'),
        ('.got', '.got', byname['.got']['off'], ['[0] = 0x1900（_DYNAMIC 的地址）'], 'l2'),
        ('.got.plt', '.got.plt', byname['.got.plt']['off'], ['[0..2] 保留，GOT[2] = 0', '0x1a40… 13 槽，初值 0x4b8 = PLT0'], 'l2'),
        ('debug', '.comment .debug_*', dbg[0]['off'], [f'{len(dbg)} 节，gdb 用'], 'no'),
        ('syms', '.symtab .strtab .shstrtab', byname['.symtab']['off'], ['全部符号 · 符号名 · 节名（e_shstrndx）'], 'no'),
        ('sht', '节头表', e_shoff, [t for t, _ in sht_lines], 'no'),
    ]
    LH = 15
    y = 100
    fpos, subs = {}, {}
    for key, lab, off, lines, kind in ent:
        h = 22 + LH * len(lines) + (4 if lines else -8)
        fill = {'l1': C['lteal'], 'l2': C['lyel'], 'pad': '#fff', 'no': C['lgray']}[kind]
        stroke = {'l1': T, 'l2': GOLD, 'pad': '#ccc', 'no': '#aaa'}[kind]
        s.rect(FX, y, FW, h, fill=fill, stroke=stroke, sw=1.2, rx=0)
        s.text(FX + FW - 6, y + 13, f'0x{off:x}', size=10, mono=True, anchor='end', fill=GR)
        s.text(FX + 8, y + 14 if lines else y + 10, lab, size=11.5 if lines else 9.5, mono=lab[0] == '.',
               weight='bold' if kind != 'pad' else 'normal', fill='#222' if kind != 'pad' else GR)
        subs[key] = []
        for j, ln in enumerate(lines):
            ly = y + 30 + j * LH
            s.text(FX + 14, ly, ln, size=9.8, mono=ln[:1].isascii(), fill='#333')
            subs[key].append(ly - 4)
        fpos[key] = (y, y + h)
        y += h
    s.text(FX + FW - 6, y + 14, f'0x{shend:x}（文件末尾）', size=10, mono=True, anchor='end', fill=GR)
    file_bottom = y + 20

    # ---------------------------------------------------------- memory (execution view)
    MX, MW = 1250, 140
    s.text(MX - 50, 84, '内存 = 执行视图：段', size=14, weight='bold', fill='#111')
    l1top, l1bot = fpos['ehdr'][0], fpos['.rodata'][1]
    f2top, f2bot = fpos['.dynamic'][0], fpos['.got.plt'][1]
    m2top = l1bot + 30
    m2bot = m2top + (f2bot - f2top)
    mrows = [(l1top, l1bot, 0x0, 'LOAD #1', 'l1'), (l1bot, m2top, load1['va'] + load1['fsz'], '零', 'pad'),
             (m2top, m2bot, load2['va'], 'LOAD #2', 'l2'),
             (m2bot, m2bot + 26, load2['va'] + load2['fsz'], '.bss 0x%x 零' % (load2['msz'] - load2['fsz']), 'l2b'),
             (m2bot + 26, m2bot + 50, load2['va'] + load2['msz'], '余量', 'pad')]
    # trapezoids behind everything else on the right
    for (fa, fb, ma, mb, col) in ((l1top, l1bot, l1top, l1bot, T), (f2top, f2bot, m2top, m2bot, GOLD)):
        s.o(f'<path d="M{FX + FW},{fa} L{MX},{ma} L{MX},{mb} L{FX + FW},{fb} Z" fill="{col}" fill-opacity="0.10" '
            f'stroke="{col}" stroke-width="1" stroke-dasharray="4 3"/>')
    for a, b, va, lab, kind in mrows:
        fill = {'l1': C['lteal'], 'l2': C['lyel'], 'l2b': '#fffbe6', 'pad': '#fff'}[kind]
        stroke = {'l1': T, 'l2': GOLD, 'l2b': GOLD, 'pad': '#ccc'}[kind]
        s.rect(MX, a, MW, b - a, fill=fill, stroke=stroke, sw=1.2, rx=0, dash=kind == 'l2b')
        s.text(MX + MW - 6, a + 12, f'0x{va:x}', size=10, mono=True, anchor='end', fill=GR)
        if kind == 'l1':
            for key in ('ehdr', 'phdr', '.interp', '.hash', '.dynsym', '.dynstr', '.rela.plt', '.plt', '.text'):
                s.line(MX, fpos[key][1], MX + MW, fpos[key][1], col='#9cc', sw=0.8, arrow=False)
            s.text(MX + 8, (a + b) / 2 - 8, 'LOAD #1  R E', size=12, weight='bold', fill=T)
            s.text(MX + 8, (a + b) / 2 + 8, '文件 0x0+0x%x' % load1['fsz'], size=10, mono=True, fill=T)
            s.text(MX + 8, (a + b) / 2 + 22, '→ VA 0x0', size=10, mono=True, fill=T)
        elif kind == 'l2':
            s.text(MX + 8, (a + b) / 2 - 8, 'LOAD #2  RW', size=12, weight='bold', fill=GOLD)
            s.text(MX + 8, (a + b) / 2 + 8, '文件 0x%x+0x%x' % (load2['off'], load2['fsz']), size=10, mono=True, fill=GOLD)
            s.text(MX + 8, (a + b) / 2 + 22, '→ VA 0x%x' % load2['va'], size=10, mono=True, fill=GOLD)
        else:
            s.text(MX + 8, (a + b) / 2 + 4, lab, size=10.5, fill=GR if kind == 'pad' else GOLD)
    ntop = max(fpos['debug'][0], m2bot + 70)
    s.rect(MX, ntop, MW, fpos['sht'][1] - ntop, fill='#fff', stroke='#bbb', rx=4, dash=True)
    s.text(MX + MW / 2, (ntop + fpos['sht'][1]) / 2, '不加载进内存', size=12, anchor='middle', fill=GR, weight='bold')
    s.text(MX + MW / 2, (ntop + fpos['sht'][1]) / 2 + 18, '只给 ld / readelf / gdb', size=10, anchor='middle', fill=GR)
    # runtime pointers into memory
    for key, lab1, lab2, col in (('phdr', 'AT_PHDR', 'base+e_phoff', P), ('.text', 'e_entry', 'AT_ENTRY', R)):
        ty = (fpos[key][0] + fpos[key][1]) / 2
        s.line(MX + MW + 26, ty, MX + MW + 2, ty, col=col, sw=2)
        s.text(MX + MW + 30, ty - 2, lab1, size=10.5, mono=True, weight='bold', fill=col)
        s.text(MX + MW + 30, ty + 12, lab2, size=9.5, mono=True, fill=col)

    # ---------------------------------------------------------- right lane: references inside the file
    def rlink(y0, y1, lane, col, dash=False, sw=1.3):
        da = ' stroke-dasharray="5 3"' if dash else ''
        s.o(f'<path d="M{FX + FW},{y0} H{lane} V{y1} H{FX + FW + 2}" fill="none" stroke="{col}" stroke-width="{sw}"{da} '
            f'marker-end="url(#ar)"/>')
    DG = C['green']
    dyn_targets = [(0, '.dynstr'), (1, '.hash'), (2, '.dynstr'), (3, '.dynsym'), (4, '.got.plt'), (5, '.rela.plt')]
    for j, (k, tgt) in enumerate(dyn_targets):
        rlink(subs['.dynamic'][k], fpos[tgt][0] + 8 + j % 2 * 4, FX + FW + 14 + j * 9, DG, dash=True)
    rlink(subs['.rela.plt'][0], fpos['.got.plt'][0] + 20, FX + FW + 76, T, sw=1.5)
    rlink(subs['.rela.plt'][1], fpos['.dynsym'][0] + 18, FX + FW + 84, T, sw=1.5)
    rlink(subs['.plt'][0], fpos['.got.plt'][0] + 28, FX + FW + 92, R, sw=1.5)

    # ---------------------------------------------------------- left lane: section headers -> sections
    tgt_key = {'.interp': '.interp', '.hash': '.hash', '.dynsym': '.dynsym', '.dynstr': '.dynstr', '.rela.plt': '.rela.plt',
               '.plt': '.plt', '.text': '.text', '.rodata': '.rodata', '.dynamic': '.dynamic', '.got': '.got',
               '.got.plt': '.got.plt', 'debug': 'debug', 'syms': 'syms'}
    k = 0
    for (txt, name), ly in zip(sht_lines, subs['sht']):
        if name not in tgt_key:
            continue
        lane = FX - 44 - k * 5
        ty = fpos[tgt_key[name]][0] + 10
        s.o(f'<path d="M{FX},{ly} H{lane} V{ty} H{FX - 2}" fill="none" stroke="{B}" stroke-width="1" '
            f'stroke-opacity="0.75" marker-end="url(#ar)"/>')
        k += 1
    lane_left = FX - 44 - k * 5

    # ---------------------------------------------------------- header arrows
    def harrow(name, ty, col, dash=False):
        y0 = rowy[name] + 9
        da = ' stroke-dasharray="5 4"' if dash else ''
        s.o(f'<path d="M{LX + 560},{y0} C{LX + 600},{y0} {lane_left - 10},{ty} {FX - 2},{ty}" fill="none" stroke="{col}" '
            f'stroke-width="1.8"{da} marker-end="url(#ar)"/>')
    harrow('e_phoff', fpos['phdr'][0] + 8, T)
    harrow('e_shoff', fpos['sht'][0] + 8, B)
    harrow('e_shstrndx', fpos['syms'][0] + 16, B, dash=True)
    harrow('e_entry', fpos['.text'][0] + 14, R)

    # ---------------------------------------------------------- program header brackets and links
    def at(off):
        for key, lab, o, lines, kind in ent:
            a, b = fpos[key]
            if key == 'phdr' and o <= off < o + e_phnum * e_phentsize:
                return a
        return None
    spans = []
    for p in phs:
        t = p['type']
        if t == 6:
            spans.append(fpos['phdr'])
        elif t == 3:
            spans.append(fpos['.interp'])
        elif t == 2:
            spans.append(fpos['.dynamic'])
        elif p['off'] == 0:
            spans.append((fpos['ehdr'][0], fpos['.rodata'][1]))
        else:
            spans.append((fpos['.dynamic'][0], fpos['.got.plt'][1]))
    for i, p in enumerate(phs):
        y0, y1 = spans[i]
        bx = FX - 10 - (i % 3) * 8 if p['type'] != 1 else FX - 34 + (0 if p['off'] == 0 else 8)
        s.o(f'<path d="M{bx + 6},{y0 + 2} h-6 V{y1 - 2} h6" fill="none" stroke="{phcol[i]}" stroke-width="2.6"/>')
        sy = phy[i] + 11
        my = (y0 + y1) / 2
        s.o(f'<path d="M{LX + 560},{sy} C{LX + 610},{sy} {lane_left - 30},{my} {bx - 2},{my}" fill="none" '
            f'stroke="{phcol[i]}" stroke-width="1.3" stroke-opacity="0.8" marker-end="url(#ar)"/>')

    # ---------------------------------------------------------- legend + notes
    y = max(left_bottom, file_bottom, m2bot + 50) + 20
    leg = [('#111', False, 'ELF 头字段 → 位置（e_phoff / e_shoff / e_shstrndx / e_entry）'),
           (T, False, '程序头 → 段内容（括号：exec、ld.so 用）'),
           (B, False, '节头 → 节（ld、readelf、gdb 用；运行时不读）'),
           (DG, True, '.dynamic {tag, val} → 各张表（ld-xv6 的目录）'),
           (T, False, '.rela.plt：r_offset → GOT 槽，sym → .dynsym'),
           (R, False, '.plt 桩读 GOT 槽；e_entry → main')]
    for i, (col, dash, t) in enumerate(leg):
        lx, ly = 20 + (i % 3) * 490, y + (i // 3) * 20
        da = ' stroke-dasharray="5 3"' if dash else ''
        s.o(f'<line x1="{lx}" y1="{ly}" x2="{lx + 30}" y2="{ly}" stroke="{col}" stroke-width="2"{da} marker-end="url(#ar)"/>')
        s.text(lx + 38, ly + 4, t, size=11, fill='#333')
    y += 40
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
