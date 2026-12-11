#!/usr/bin/env python3
"""/bin/ls as an ELF file: every program header (segment), the sections each
one covers, how the two PT_LOAD segments land in memory, the 13 PLT stubs,
and the full annotated disassembly of main / fmtname / ls.

  python3 tools/ls_elf_svg.py [user/_ls]  ->  doc/readme/images/ls-elf-segments.svg

Reads the binary with aarch64-elf-readelf and aarch64-elf-objdump (Homebrew
aarch64-elf binutils), so the picture follows the current build.
"""
import os, re, subprocess, sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from rpi3_sdio_wifi_svg import Svg, C  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, 'doc/readme/images')
RE = os.environ.get('READELF', 'aarch64-elf-readelf')
OD = os.environ.get('OBJDUMP', 'aarch64-elf-objdump')
W = 1500
P, G, B, GOLD, GR = C['purple'], C['green'], C['blue'], C['gold'], C['gray']


def run(*a):
    return subprocess.run(a, check=True, capture_output=True, text=True).stdout


def sections(path):
    out = []
    for m in re.finditer(r'\[\s*(\d+)\]\s+(\S+)\s+(\S+)\s+([0-9a-f]+)\s+([0-9a-f]+)\s+([0-9a-f]+)\s+\S+\s+(\S*)\s',
                         run(RE, '-SW', path)):
        if m.group(2) == 'NULL':
            continue
        fl = m.group(7) if m.group(7).isalpha() else ''
        out.append(dict(name=m.group(2), type=m.group(3), va=int(m.group(4), 16), off=int(m.group(5), 16),
                        size=int(m.group(6), 16), flags=fl))
    return out


def phdrs(path):
    out = []
    for m in re.finditer(r'^\s+(PHDR|INTERP|LOAD|DYNAMIC|GNU_\w+)\s+0x([0-9a-f]+)\s+0x([0-9a-f]+)\s+0x[0-9a-f]+\s+'
                         r'0x([0-9a-f]+)\s+0x([0-9a-f]+)\s+([RWE ]+?)\s+0x([0-9a-f]+)', run(RE, '-lW', path), re.M):
        out.append(dict(type=m.group(1), off=int(m.group(2), 16), va=int(m.group(3), 16), fsz=int(m.group(4), 16),
                        msz=int(m.group(5), 16), flg=m.group(6).strip(), align=int(m.group(7), 16)))
    return out


def rodata(path, secs):
    ro = next(s for s in secs if s['name'] == '.rodata')
    raw = bytearray()
    for ln in run(OD, '-s', '-j', '.rodata', path).splitlines():
        m = re.match(r'\s*[0-9a-f]+ ((?:[0-9a-f]{2,8} ?){1,4})', ln)
        if m:
            raw += bytes.fromhex(m.group(1).replace(' ', ''))
    strs, i = {}, 0
    while i < len(raw):
        j = raw.index(0, i)
        strs[ro['va'] + i] = raw[i:j].decode().replace('\n', '\\n')
        i = j + 1
    return strs


def disasm(path):
    funcs, cur = {}, None
    for ln in run(OD, '-d', '--no-show-raw-insn', path).splitlines():
        m = re.match(r'^([0-9a-f]+) <([^>]+)>:', ln)
        if m:
            cur = m.group(2)
            funcs[cur] = []
            continue
        m = re.match(r'^\s+([0-9a-f]+):\t(\S+)\t?(.*)$', ln)
        if m and cur:
            ins = re.sub(r'\s*//.*$', '', m.group(3)).strip()
            funcs[cur].append((int(m.group(1), 16), m.group(2), ins))
    return funcs


# hand-written notes keyed by address (the generic ones are computed below)
NOTE = {
    0x5a8: '入口 e_entry：ld.so 直接调用，没有 crt0', 0x5b4: 'argc < 2 ?', 0x5d0: 'w20 = argc', 0x5d4: 'i = 1',
    0x5d8: 'x0 = argv[i]', 0x5e0: 'argv 存栈：bl 会破坏 x1', 0x5f4: '→ exit(0)',
    0x604: 'x20 = path', 0x610: 'p = path + strlen(path)', 0x614: 'p >= path ?', 0x61c: 'p++（跳过 /）',
    0x628: 'strlen(p) >= DIRSIZ(30) → return p', 0x66c: "' '", 0x670: '30 - strlen(p)',
    0x690: "*p == '/' ?", 0x69c: 'p--',
    0x6a4: '912 字节栈帧：buf 512 + target 256 + de + st', 0x6b8: 'x20 = path', 0x6cc: 'fd >= 0 ?',
    0x6f8: '尾调用：b 不是 bl，返回到 ls 的调用者', 0x6fc: 'w21 = fd', 0x700: '&st = sp+0x58',
    0x708: 'fstat >= 0 ?', 0x720: '公共出口：close(fd)', 0x744: 'st.type', 0x748: 'T_DIR ?',
    0x750: 'T_FILE(2) / T_DEVICE(3) ?', 0x768: 'st.size', 0x770: 'st.type', 0x77c: 'st.ino',
    0x790: 'strlen + 1 + 30 + 1 > 512 ?', 0x7b0: 'buf = sp+0x190', 0x7d4: 'p = buf + strlen(buf)',
    0x7dc: "*p++ = '/'", 0x7e0: '&de = sp+0x70', 0x7e8: 'sizeof(de) = 32', 0x7f0: '读满一个目录项 ?',
    0x7fc: 'de.inum == 0 → continue', 0x800: 'de.name', 0x810: 'p[DIRSIZ] = 0', 0x814: 'target = sp+0x90',
    0x828: '是符号链接 ?', 0x830: 'target[rl] = 0', 0x85c: 'stat >= 0 ?', 0x87c: 'st.size', 0x884: 'st.type',
    0x88c: 'st.ino',
}


def annotate(funcs, strs, secs, plt):
    bss = next(s for s in secs if s['name'] == '.bss')
    lines = []
    for fn in ('main', 'fmtname', 'ls'):
        lines.append(('head', fn, funcs[fn][0][0]))
        page = {}
        for a, op, ins in funcs[fn]:
            note, kind = NOTE.get(a, ''), 'plain'
            m = re.match(r'([0-9a-f]+) <(.+)>', ins)
            if op in ('bl', 'b') and m and m.group(2).endswith('@plt'):
                name = m.group(2)[:-4]
                kind = 'plt'
                note = note or f'{name}：PLT → GOT 0x{plt[name][1]:x} → libc'
                ins = f'{m.group(1)} <{m.group(2)}>'
            elif op == 'bl' and m:
                kind, note = 'local', note or f'本地函数，PC 相对，不经 PLT'
            elif op == 'adrp':
                r, base = re.match(r'(\w+), ([0-9a-f]+)', ins).groups()
                page[r] = int(base, 16)
                ins = f'{r}, 0x{int(base, 16):x}'
                kind = 'pcrel'
                note = note or '页基址（PC 相对）'
            elif op == 'add' and re.match(r'(\w+), (\w+), #0x([0-9a-f]+)$', ins):
                d, s_, imm = re.match(r'(\w+), (\w+), #0x([0-9a-f]+)$', ins).groups()
                if s_ in page:
                    tgt = page.pop(s_) + int(imm, 16)
                    kind = 'pcrel'
                    if tgt in strs:
                        note = f'"{strs[tgt]}"'
                    elif bss['va'] <= tgt < bss['va'] + bss['size']:
                        note = f'0x{tgt:x}：.bss static buf'
                    else:
                        note = f'0x{tgt:x}'
            lines.append((kind, a, op, ins, note))
    return lines


def main():
    path = sys.argv[1] if len(sys.argv) > 1 else os.path.join(ROOT, 'user/_ls')
    secs, ph = sections(path), phdrs(path)
    strs, funcs = rodata(path, secs), disasm(path)
    plt = {}
    for name, body in funcs.items():
        if name.endswith('@plt'):
            off = int(re.search(r'#(\d+)\]', body[1][2]).group(1))
            plt[name[:-4]] = (body[0][0], 0x1000 + off)
    rela = re.findall(r'^([0-9a-f]+)\s+[0-9a-f]+\s+R_AARCH64_JUMP_SLOT\s+[0-9a-f]+\s+(\w+)', run(RE, '-rW', path), re.M)

    s = Svg(W)
    total = os.path.getsize(path)
    s.text(20, 32, f'/bin/ls（user/_ls，{total} 字节）：segment、section 与反汇编', size=19, weight='bold', fill='#111')
    s.text(20, 54, 'readelf -lSW 列出段和节，objdump -d / -s 给出反汇编和常量；只有两个 PT_LOAD 会被 exec 装进内存，'
           '其余程序头只是指向 LOAD 里某一块的指针。', size=12, fill=GR)

    # ------------------------------------------------ program header table
    y = 76
    s.text(20, y + 14, '程序头（readelf -lW）', size=14, weight='bold', fill='#111')
    cols = [(20, 'Type'), (100, 'Offset'), (170, 'VirtAddr'), (250, 'FileSiz'), (320, 'MemSiz'), (390, 'Flg'),
            (440, 'Align'), (510, '用途')]
    y += 24
    for x, t in cols:
        s.text(x + 6, y + 15, t, size=11, weight='bold', fill='#444')
    use = {'PHDR': '程序头表本身 → ld.so 经 AT_PHDR 读', 'INTERP': '"/lib/ld-xv6.so" → 内核 readinterp',
           'DYNAMIC': '.dynamic → ld.so parse_dynamic'}
    rowc = {'LOAD': C['lteal'], 'PHDR': '#fff', 'INTERP': '#fff', 'DYNAMIC': '#fff'}
    loads = [p for p in ph if p['type'] == 'LOAD']
    for p in ph:
        y += 22
        s.rect(20, y, 740, 22, fill=rowc.get(p['type'], '#fff'), stroke='#ccc', rx=0)
        vals = [p['type'], f"0x{p['off']:x}", f"0x{p['va']:x}", f"0x{p['fsz']:x}", f"0x{p['msz']:x}", p['flg'],
                f"0x{p['align']:x}"]
        for (x, _), v in zip(cols, vals):
            s.text(x + 6, y + 15, v, size=11, mono=True, weight='bold' if v == 'LOAD' else 'normal')
        u = use.get(p['type'])
        if p['type'] == 'LOAD':
            u = 'exec loadimage：只读代码 + 常量' if 'W' not in p['flg'] else \
                f"exec loadimage：数据，MemSiz−FileSiz = 0x{p['msz'] - p['fsz']:x} 是 .bss"
        s.text(516, y + 15, u, size=11, fill=C['teal'] if p['type'] == 'LOAD' else GR)
    ph_bottom = y + 22

    # ------------------------------------------------ section table + brackets
    y = ph_bottom + 26
    s.text(20, y + 14, '节在文件和内存里的位置（readelf -SW），左边括号是 LOAD 段', size=14, weight='bold', fill='#111')
    y += 24
    hdr = [(70, 'File off'), (150, 'Size'), (210, 'Section'), (330, 'VA'), (400, 'Flg'), (450, '内容')]
    for x, t in hdr:
        s.text(x + 6, y + 15, t, size=11, weight='bold', fill='#444')
    desc = {'.interp': '解释器路径', '.hash': 'SysV 符号哈希', '.dynsym': '动态符号：13 个 UND 函数',
            '.dynstr': '动态符号名', '.rela.plt': f'{len(rela)} 条 JUMP_SLOT 重定位', '.plt': 'PLT0 + 每函数 16 B 桩',
            '.text': 'main · fmtname · ls', '.rodata': '格式串、"."', '.dynamic': 'NEEDED/HASH/JMPREL …',
            '.got': 'GOT[0]：_DYNAMIC 地址', '.got.plt': '3 保留 + 13 函数槽', '.bss': 'fmtname 的 static buf',
            '.symtab': '全部符号（调试用）', '.strtab': '符号名', '.shstrtab': '节名'}
    rows_y, seg_of = {}, {}
    ehdr_y = y + 22
    s.rect(70, ehdr_y, 690, 20, fill=C['lgray'], stroke='#ccc', rx=0)
    s.text(76, ehdr_y + 14, '0x0', size=10.5, mono=True)
    s.text(156, ehdr_y + 14, '0x158', size=10.5, mono=True)
    s.text(216, ehdr_y + 14, 'ELF 头 + 程序头', size=10.5)
    s.text(336, ehdr_y + 14, '0x0', size=10.5, mono=True)
    s.text(456, ehdr_y + 14, 'e_entry 0x5a8 · 5 个程序头 × 56 B', size=10.5, fill=GR)
    y = ehdr_y + 20
    debug = [x for x in secs if x['name'].startswith('.debug') or x['name'] == '.comment']
    for sec in secs:
        if sec in debug:
            continue
        inload = None
        for i, p in enumerate(loads):
            if sec['flags'] and 'A' in sec['flags'] and p['va'] <= sec['va'] < p['va'] + p['msz']:
                inload = i
        fill = (C['lteal'] if inload == 0 else C['lyel']) if inload is not None else '#fff'
        rows_y[sec['name']] = y
        seg_of[sec['name']] = inload
        s.rect(70, y, 690, 20, fill=fill, stroke='#ccc', rx=0)
        vals = [(70, f"0x{sec['off']:x}"), (150, f"0x{sec['size']:x}"), (210, sec['name']),
                (330, f"0x{sec['va']:x}" if sec['va'] or inload is not None else '—'), (400, sec['flags'])]
        for x, v in vals:
            s.text(x + 6, y + 14, v, size=10.5, mono=True, weight='bold' if x == 210 else 'normal',
                   fill=GR if inload is None else '#222')
        s.text(456, y + 14, desc.get(sec['name'], ''), size=10.5, fill=GR)
        y += 20
        if sec['name'] == '.bss':
            dsz = sum(d['size'] for d in debug)
            s.rect(70, y, 690, 20, fill='#fff', stroke='#ccc', rx=0)
            s.text(76, y + 14, f"0x{debug[0]['off']:x}", size=10.5, mono=True, fill=GR)
            s.text(156, y + 14, f'0x{dsz:x}', size=10.5, mono=True, fill=GR)
            s.text(216, y + 14, f'.comment + .debug_* （{len(debug)} 节）', size=10.5, fill=GR)
            s.text(456, y + 14, 'gdb 用，不装入', size=10.5, fill=GR)
            rows_y['debug'] = y
            y += 20
    # LOAD brackets
    first = [n for n in rows_y if seg_of.get(n) == 0]
    second = [n for n in rows_y if seg_of.get(n) == 1]
    for names, col, lab, top in ((first, C['teal'], 'LOAD #1\nR E', ehdr_y), (second, GOLD, 'LOAD #2\nRW', None)):
        y0 = top if top is not None else rows_y[names[0]]
        y1 = rows_y[names[-1]] + 20
        s.o(f'<path d="M64,{y0 + 2} h-8 V{y1 - 2} h8" fill="none" stroke="{col}" stroke-width="2.4"/>')
        for j, t in enumerate(lab.split('\n')):
            s.text(50, (y0 + y1) / 2 - 4 + j * 14, t, size=10.5, anchor='end', weight='bold', fill=col)
    s.o(f'<path d="M64,{rows_y["debug"] + 2} h-8 V{y - 2} h8" fill="none" stroke="#bbb" stroke-width="2"/>')
    s.text(50, (rows_y['debug'] + y) / 2 + 4, '不装入', size=10.5, anchor='end', fill=GR)
    sec_bottom = y

    # ------------------------------------------------ right: memory + PLT
    RX = 800
    s.text(RX, 90, 'exec 之后的内存（第 1 页映射页缓存，第 2 页清零 + loadseg 拷贝）', size=14, weight='bold', fill='#111')
    my = 104
    mem = [
        ('0x0000', '页缓存里 ls 的文件页 0（不拷贝）', '头 · .interp … .plt · .text · .rodata', C['lteal'], C['teal'], 58),
        ('0x08f9', '页内剩余：文件里随后的字节（只读，不用）', '', '#eeeeee', '#bbb', 22),
        ('0x1000', '零（kalloc 清零，无文件内容）', '', '#fff', '#bbb', 26),
        ('0x1900', '文件 0x900–0xaa8 拷入', '.dynamic · .got · .got.plt（ld.so 改写）', C['lyel'], GOLD, 50),
        ('0x1aa8', '.bss 0x20：零', 'static char buf[31]', C['lyel'], GOLD, 40),
        ('0x1ac8', '页内剩余：零；0x2000 起是 ld-xv6.so', '', '#fff', '#bbb', 24),
    ]
    for a, t1, t2, fill, col, h in mem:
        s.text(RX + 62, my + 13, a, size=10.5, mono=True, anchor='end')
        s.rect(RX + 70, my, 330, h, fill=fill, stroke=col, sw=1.2, rx=0)
        s.text(RX + 80, my + 16, t1, size=11, weight='bold' if t2 else 'normal', fill='#222' if t2 else GR)
        if t2:
            s.text(RX + 80, my + 33, t2, size=10.5, fill=GR)
        my += h
    s.text(RX + 412, 120, '第 1 页：R E 段', size=11, fill=C['teal'])
    s.text(RX + 412, 138, '（只读 + PTE_COW，所有 ls 共用）', size=10.5, fill=GR)
    s.text(RX + 412, 190, '第 2 页：RW 段', size=11, fill=GOLD)
    s.text(RX + 412, 208, 'vaddr − off = 0x1000', size=10.5, mono=True, fill=GR)
    s.text(RX + 412, 224, '含 .bss → 私有页（RWX）', size=10.5, fill=GR)

    py = my + 26
    s.text(RX, py, f'.plt：PLT0 + {len(plt)} 个桩（每个 adrp / ldr / add / br）', size=14, weight='bold', fill='#111')
    py += 12
    s.rect(RX, py, 680, 22, fill='#fff', stroke=C['red'], rx=0, dash=True)
    s.text(RX + 8, py + 15, '0x4b8  PLT0', size=11, mono=True, weight='bold', fill=C['red'])
    s.text(RX + 150, py + 15, 'ldr x17, GOT[2] 0x1a38 (= 0); br x17 — 延迟绑定入口，ld-xv6 立即绑定，从不走到',
           size=10.5, fill=C['red'])
    py += 22
    items = sorted(plt.items(), key=lambda kv: kv[1][0])
    per = (len(items) + 1) // 2
    for i, (name, (va, slot)) in enumerate(items):
        cx = RX + (i // per) * 340
        cy = py + (i % per) * 20
        s.rect(cx, cy, 340, 20, fill=C['lgreen'] if i % 2 == 0 else '#fff', stroke='#ccc', rx=0)
        s.text(cx + 8, cy + 14, f'0x{va:x}', size=10.5, mono=True)
        s.text(cx + 60, cy + 14, f'{name}@plt', size=10.5, mono=True, weight='bold', fill=G)
        s.text(cx + 190, cy + 14, f'→ GOT 0x{slot:x}', size=10.5, mono=True, fill=GOLD)
    py += per * 20 + 8
    s.text(RX, py + 10, f'GOT 槽 = .rela.plt 的 r_offset，{len(rela)} 条一一对应；文件里的初值都是 0x4b8（PLT0），'
           'ld-xv6 启动时改成 libc 地址。', size=10.5, fill=GR)
    right_bottom = py + 16

    # ------------------------------------------------ disassembly
    lines = annotate(funcs, strs, secs, plt)
    y = max(sec_bottom, right_bottom) + 34
    s.text(20, y, '.text 反汇编（objdump -d --no-show-raw-insn），颜色区分三种寻址', size=14, weight='bold', fill='#111')
    legend = [(P, 'bl/b xxx@plt：外部函数，经 PLT → GOT，需要 JUMP_SLOT 重定位'),
              (G, 'bl 本地函数：PC 相对，不需要重定位'),
              (B, 'adrp + add：PC 相对取 .rodata / .bss 地址，不需要重定位')]
    lx = 20
    y += 20
    for col, t in legend:
        s.rect(lx, y - 11, 12, 12, fill=col, stroke=col, rx=2)
        s.text(lx + 18, y, t, size=11.5, fill=col)
        lx += 490
    y += 14
    LH = 15.5
    ncol = 3
    # column 1: main + fmtname; columns 2-3: ls split in half
    k = next(i for i, ln in enumerate(lines) if ln[0] == 'head' and ln[1] == 'ls')
    rest = lines[k:]
    half = (len(rest) + 1) // 2
    cont = ('head', 'ls（续）', rest[half][1])
    chunks = [lines[:k], rest[:half], [cont] + rest[half:]]
    CWD = 480
    top = y
    for c, chunk in enumerate(chunks):
        x0 = 20 + c * (CWD + 10)
        h = len(chunk) * LH + 10
        s.rect(x0, top, CWD, h, fill='#fff', stroke='#ccc', rx=6)
        yy = top + 16
        for ln in chunk:
            if ln[0] == 'head':
                s.rect(x0 + 1, yy - 12, CWD - 2, LH, fill=C['lgray'], stroke='none', rx=0)
                s.text(x0 + 8, yy, f'{ln[2]:016x} <{ln[1]}>:', size=10.5, mono=True, weight='bold', fill='#111')
                yy += LH
                continue
            kind, a, op, ins, note = ln
            col = {'plt': P, 'local': G, 'pcrel': B}.get(kind, '#222')
            if kind != 'plain':
                s.rect(x0 + 1, yy - 11, 4, LH - 2, fill=col, stroke='none', rx=0)
            s.text(x0 + 10, yy, f'{a:x}', size=10, mono=True, fill=GR)
            s.text(x0 + 40, yy, f'{op:<5} {ins}', size=10, mono=True, fill=col,
                   weight='bold' if kind in ('plt', 'local') else 'normal')
            if note:
                s.text(x0 + 262, yy, note if len(note) < 34 else note[:33] + '…', size=10,
                       mono=note.startswith('"') or note.startswith('0x'), fill=col if kind != 'plain' else GR)
            yy += LH
    y = top + max(len(ch) for ch in chunks) * LH + 30

    s.rect(20, y, 1460, 82, fill='#fff', stroke='#bbb', rx=8)
    s.text(36, y + 22, '读图要点', size=13, weight='bold', fill='#111')
    notes = ['ls 自己的函数和常量全是 PC 相对寻址，所以没有 .rela.dyn、没有 RELATIVE；整个程序只有 .got.plt 的 13 个槽需要 ld.so 填。',
             'fmtname 调了 5 次 strlen：编译器不知道它是纯函数，每次都走 PLT → GOT → libc。0x6f8 是尾调用（b fprintf@plt）。',
             '.rodata 的 M（merge）标志：0x8ac "ls: cannot stat %s\\n" 被 fprintf 和 printf 两处共用。']
    for i, t in enumerate(notes):
        s.text(36, y + 42 + i * 16, '· ' + t, size=11.5)
    os.makedirs(OUT, exist_ok=True)
    s.save(os.path.join(OUT, 'ls-elf-segments.svg'), y + 96)


if __name__ == '__main__':
    main()
