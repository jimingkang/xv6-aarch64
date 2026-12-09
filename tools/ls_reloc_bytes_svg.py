#!/usr/bin/env python3
"""Byte-level view of ld-xv6 steps 6-8 for /bin/ls's printf JUMP_SLOT:
.rela.plt entry -> .dynsym[2] -> .dynstr "printf" -> lookup(main) ->
lookup(libc) over libc's .dynsym -> base + st_value -> GOT slot 0x1a48.

  python3 tools/ls_reloc_bytes_svg.py  ->  doc/readme/images/ls-reloc-bytes.svg

All bytes are read from user/_ls and user/libc.so with struct.
"""
import os, struct, sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from rpi3_sdio_wifi_svg import Svg, C, esc, MONO  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, 'doc/readme/images')
W = 1720
T, GOLD, P, B, R, G, GR, O = C['teal'], C['gold'], C['purple'], C['blue'], C['red'], C['green'], C['gray'], C['orange']
LIBC_BASE = 0x3fefff5000
PF = b'printf'
CW, CH = 25, 22  # hex cell


def shdrs(d):
    shoff, = struct.unpack_from('<Q', d, 0x28)
    shnum, shstrndx = struct.unpack_from('<HH', d, 0x3c)
    raw = [struct.unpack_from('<IIQQQQIIQQ', d, shoff + i * 64) for i in range(shnum)]
    so = raw[shstrndx][4]
    out = {}
    for name, typ, flags, addr, off, size, link, info, al, ent in raw:
        out[cstr(d, so + name).decode()] = dict(addr=addr, off=off, size=size)
    return out


def cstr(d, o):
    return d[o:d.index(b'\0', o)]


def syms(d, sh):
    ds, st = sh['.dynsym'], sh['.dynstr']
    out = []
    for i in range(ds['size'] // 24):
        o = ds['off'] + i * 24
        name, info, other, shndx, value, size = struct.unpack_from('<IBBHQQ', d, o)
        out.append(dict(i=i, off=o, name=name, s=cstr(d, st['off'] + name), info=info, shndx=shndx, value=value,
                        size=size))
    return out


def halo(s, x, y, t, size=11, fill='#222', weight='normal', mono=False, anchor='start'):
    fam = f' font-family="{MONO}"' if mono else ''
    s.o(f'<text x="{x:.1f}" y="{y:.1f}" font-size="{size}" fill="{fill}" font-weight="{weight}" text-anchor="{anchor}"'
        f'{fam} stroke="#ffffff" stroke-width="4" stroke-linejoin="round" paint-order="stroke">{esc(t)}</text>')


def num(s, x, y, n, col, r=12):
    s.o(f'<circle cx="{x}" cy="{y}" r="{r}" fill="{col}"/>')
    s.text(x, y + 4.5, n, size=12, fill='#fff', anchor='middle', weight='bold')


def path(s, d, col, sw=1.6, dash=False):
    da = ' stroke-dasharray="6 4"' if dash else ''
    s.o(f'<path d="{d}" fill="none" stroke="{col}" stroke-width="{sw}"{da} marker-end="url(#ar)"/>')


def hexrow(s, x, y, addr, data, fields, ascii_=False, cw=CW):
    """draw bytes; fields = [(start, length, colour, line1, line2)] -> returns dict start -> (x0, x1)"""
    s.text(x - 8, y + 15, f'0x{addr:x}', size=10.5, mono=True, anchor='end', fill=GR)
    spans = {}
    fill = ['#fff'] * len(data)
    for st, ln, col, *_ in fields:
        for k in range(st, st + ln):
            fill[k] = col
    for k, b in enumerate(data):
        cx = x + k * cw
        col = fill[k]
        s.rect(cx, y, cw - 2, CH, fill=col if col == '#fff' else col, stroke='#999' if col == '#fff' else col, sw=1,
               rx=2, op=1 if col == '#fff' else 0.22)
        s.text(cx + (cw - 2) / 2, y + 15, f'{b:02x}', size=10.5, mono=True, anchor='middle', fill='#222')
        if ascii_:
            ch = chr(b) if 32 < b < 127 else ('\\0' if b == 0 else '.')
            s.text(cx + (cw - 2) / 2, y + CH + 14, ch, size=11, mono=True, anchor='middle', fill='#444')
    for st, ln, col, l1, l2 in fields:
        x0, x1 = x + st * cw, x + (st + ln) * cw - 2
        spans[st] = (x0, x1)
        if l1 is None:
            continue
        by = y + CH + (20 if ascii_ else 4)
        s.o(f'<path d="M{x0 + 1},{by} v5 H{x1 - 1} v-5" fill="none" stroke="{col}" stroke-width="1.6"/>')
        s.text((x0 + x1) / 2, by + 18, l1, size=10.5, mono=True, anchor='middle', fill=col, weight='bold')
        if l2:
            s.text((x0 + x1) / 2, by + 32, l2, size=10, anchor='middle', fill='#333')
    return spans


def panel(s, x, y, w, h, n, col, title, sub=''):
    s.rect(x, y, w, h, fill='#fff', stroke=col, sw=1.6, rx=8)
    num(s, x + 20, y + 20, n, col)
    s.text(x + 40, y + 25, title, size=14, weight='bold', fill=col)
    if sub:
        s.text(x + w - 12, y + 24, sub, size=10.5, fill=GR, anchor='end')


def firstdiff(a, b):
    for k in range(max(len(a), len(b))):
        ca = a[k:k + 1] or b'\0'
        cb = b[k:k + 1] or b'\0'
        if ca != cb:
            return k, ca, cb
    return -1, b'', b''


def main():
    ls = open(os.path.join(ROOT, 'user/_ls'), 'rb').read()
    lc = open(os.path.join(ROOT, 'user/libc.so'), 'rb').read()
    lsh, csh = shdrs(ls), shdrs(lc)
    lsy, csy = syms(ls, lsh), syms(lc, csh)
    rp = lsh['.rela.plt']
    rela = [struct.unpack_from('<QQq', ls, rp['off'] + i * 24) for i in range(rp['size'] // 24)]
    pi = next(i for i, (o, inf, a) in enumerate(rela) if lsy[inf >> 32]['s'] == PF)
    r_off, r_info, r_add = rela[pi]
    rel_at = rp['off'] + pi * 24
    sym = r_info >> 32
    ds = lsy[sym]
    lstr = lsh['.dynstr']['off']
    cstr_off = csh['.dynstr']['off']
    hit = next(x for x in csy[1:] if x['s'] == PF and x['shndx'] != 0 and (x['info'] >> 4) in (1, 2))
    value = LIBC_BASE + hit['value'] + r_add
    gp = lsh['.got.plt']
    got_file = ls[gp['off'] + (r_off - gp['addr']):gp['off'] + (r_off - gp['addr']) + 8]

    s = Svg(W)
    s.text(W / 2, 32, 'ld-xv6 第 6、7、8 步的字节：printf 的 JUMP_SLOT 怎样变成 GOT 槽里的 libc 地址', size=19, weight='bold',
           fill='#111', anchor='middle')
    s.text(W / 2, 54, '所有字节都取自 user/_ls 和 user/libc.so（小端：低字节在左）· /bin/ls 的 base = 0，所以文件偏移 = 虚拟地址；'
           f'libc 的 base = 0x{LIBC_BASE:x}（ld-xv6 mmap 的返回值）', size=12, fill=GR, anchor='middle')

    # ---------------------------------------------------------------- .dynamic directory (top strip)
    y = 74
    s.rect(20, y, W - 40, 44, fill=C['lyel'], stroke=GOLD, sw=1.2, rx=6)
    s.text(32, y + 18, '第 3 步已从 .dynamic 读出：', size=11.5, weight='bold', fill=GOLD)
    dirs = [('DT_JMPREL', f'0x{rp["addr"]:x}', '.rela.plt'), ('DT_PLTRELSZ', f'{rp["size"]}', f'{len(rela)} × 24 B'),
            ('DT_SYMTAB', f'0x{lsh[".dynsym"]["addr"]:x}', '.dynsym'), ('DT_STRTAB', f'0x{lstr:x}', '.dynstr'),
            ('libc DT_SYMTAB', f'0x{csh[".dynsym"]["off"]:x}', f'{len(csy)} 项'),
            ('libc DT_STRTAB', f'0x{cstr_off:x}', '+ base')]
    for j, (a, b, c) in enumerate(dirs):
        x = 220 + j * 250
        s.text(x, y + 18, a, size=10.5, mono=True, weight='bold', fill='#333')
        s.text(x, y + 35, f'{b}  {c}', size=10.5, mono=True, fill='#555')

    # ---------------------------------------------------------------- step 6: rela entry
    y = 134
    panel(s, 20, y, W - 40, 150, '6', R, 'relocate_table：读 .rela.plt 的第 %d 项（下标 %d）' % (pi + 1, pi),
          f'地址 = DT_JMPREL 0x{rp["addr"]:x} + {pi} × 24 = 0x{rel_at:x}')
    hx = 120
    hexrow(s, hx, y + 46, rel_at, ls[rel_at:rel_at + 24],
           [(0, 8, T, f'r_offset = 0x{r_off:x}', '要写的地址（GOT 槽）'),
            (8, 4, O, f'type 0x{r_info & 0xffffffff:x}', '低 32 位 JUMP_SLOT'),
            (12, 4, R, f'sym = {sym}', '高 32 位'),
            (16, 8, GR, f'r_addend = {r_add}', '最后加到值上')])
    cx = hx + 24 * CW + 40
    code = ['uint type   = ELF64_R_TYPE(r_info);   // 0x402', f'uint symbol = ELF64_R_SYM(r_info);    // {sym}',
            f'where = img->base + r_offset;       // 0 + 0x{r_off:x}',
            f'resolve(img, {sym}, main, libc, &sym);  // 进第 7 步']
    for j, t in enumerate(code):
        s.text(cx, y + 58 + j * 18, t, size=10.8, mono=True, fill='#333')
    s.text(cx, y + 136, '这 24 字节是链接器写进文件的，在只读的 LOAD #1 里，ld.so 只读不改。', size=10.5, fill=GR)
    rel_sym_x = hx + 14 * CW
    rel_off_x = hx + 4 * CW

    # ---------------------------------------------------------------- step 7a/7b: dynsym[2] + dynstr
    y = 300
    panel(s, 20, y, W - 40, 206, '7', R, f'resolve：序号 {sym} → .dynsym[{sym}] → st_name → .dynstr 里的名字',
          f'.dynsym[{sym}] 地址 = DT_SYMTAB 0x{lsh[".dynsym"]["addr"]:x} + {sym} × 24 = 0x{ds["off"]:x}')
    sp = hexrow(s, hx, y + 46, ds['off'], ls[ds['off']:ds['off'] + 24],
                [(0, 4, R, f'st_name 0x{ds["name"]:x}', '.dynstr 偏移'),
                 (4, 1, P, f'{ds["info"]:x}', None),
                 (5, 1, GR, None, None),
                 (6, 2, O, f'shndx {ds["shndx"]}', 'UND'),
                 (8, 8, GR, f'st_value = 0', 'ls 里没有'),
                 (16, 8, GR, 'st_size = 0', '')])
    path(s, f'M{rel_sym_x},{y - 70} C{rel_sym_x},{y - 10} {hx + 2 * CW},{y + 10} {hx + 2 * CW},{y + 44}', R, sw=1.8)
    halo(s, rel_sym_x + 10, y - 12, f'sym {sym} × 24', size=10.5, fill=R, weight='bold')
    # dynstr bytes
    so = lstr + ds['name']
    a0 = so - 9
    seg = ls[a0:a0 + 18]
    sx = cx - 10
    s.text(sx, y + 46 - 6, f'.dynstr：0x{lstr:x} + 0x{ds["name"]:x} = 0x{so:x}', size=11, weight='bold', fill=R)
    hexrow(s, sx + 40, y + 50, a0, seg,
           [(8, 1, GR, None, None), (9, len(PF) + 1, R, f'"printf\\0"  @0x{so:x}', '与 "fprintf"（从 0x%x 起）共用后缀' % (so - 1))],
           ascii_=True, cw=23)
    tx = sx + 40 + 12 * 23
    path(s, f'M{hx + 2 * CW},{y + 112} V{y + 140} H{tx} V{y + 132}', R, sw=1.8)
    s.text(hx + 2 * CW + 10, y + 134, f'name = strtab + st_name = 0x{lstr:x} + 0x{ds["name"]:x} = 0x{so:x} → "printf"',
           size=11, mono=True, fill=R, weight='bold')
    s.text(hx, y + 166, 'info 0x12 = (GLOBAL 1 << 4) | FUNC 2；'
           'st_value = 0、st_size = 0：ls 里没有 printf 的定义。', size=10.5, fill='#333')
    s.text(hx, y + 188, f'st_shndx = 0（SHN_UNDEF）：ls 只是「用」printf，定义在别处，所以要按名字去找。', size=10.5, fill='#333')

    # ---------------------------------------------------------------- lookup flow + why search again
    y = 522
    FH = 262
    panel(s, 20, y, W - 40, FH, '7', R, 'lookup 的流程，以及「已经拿到名字，为什么还要再找」')
    nodes = [('i = 1', 'n', '从 [1] 起，[0] 是空符号'),
             ('i < nsyms ?', 'd', 'nsyms = hash[1]'),
             ('s = &symtab[i]', 'n', '读 .dynsym 的 24 字节'),
             ('UND 或 LOCAL ?', 'd', '看 shndx、info'),
             ('name = strtab\n+ s->st_name', 'n', '到 .dynstr 取字符串'),
             ('streq(name,\n"printf") ?', 'd', '逐字节比较'),
             ('value = base\n+ st_value', 'g', 'return 1')]
    NW, NG, NH = 126, 16, 48
    ny = y + 56
    nx = [40 + k * (NW + NG) for k in range(len(nodes))]
    for k, (t, kind, sub) in enumerate(nodes):
        x = nx[k]
        fill = {'n': C['lblue'], 'd': '#fff4e0', 'g': C['lgreen']}[kind]
        stroke = {'n': B, 'd': O, 'g': G}[kind]
        s.rect(x, ny, NW, NH, fill=fill, stroke=stroke, sw=1.5, rx=4 if kind != 'd' else 14)
        ls_ = t.split('\n')
        for j, tl in enumerate(ls_):
            s.text(x + NW / 2, ny + NH / 2 + 4 + (j - (len(ls_) - 1) / 2) * 14, tl, size=10.5, mono=True, anchor='middle',
                   fill='#222', weight='bold' if kind == 'd' else 'normal')
        s.text(x + NW / 2, ny - 6, sub, size=9.5, anchor='middle', fill=GR)
        if k:
            yes = 'yes' if nodes[k - 1][1] == 'd' and k - 1 in (1, 5) else ('no' if k - 1 == 3 else '')
            s.line(nx[k - 1] + NW, ny + NH / 2, x - 2, ny + NH / 2, col='#555', sw=1.5)
            if yes:
                s.text(x - NG / 2, ny + NH / 2 - 5, yes, size=9, anchor='middle', fill=G if yes == 'yes' else R)
    # back edges through an i++ box
    iy = ny + NH + 44
    ix = nx[3]
    s.rect(ix, iy, NW, 30, fill='#f4f4f4', stroke='#888', sw=1.3, rx=4)
    s.text(ix + NW / 2, iy + 20, 'i++', size=11, mono=True, anchor='middle', weight='bold')
    path(s, f'M{nx[3] + NW / 2},{ny + NH} V{iy - 2}', O, sw=1.4)
    s.text(nx[3] + NW / 2 + 6, ny + NH + 22, 'yes：跳过', size=9.5, fill=O)
    path(s, f'M{nx[5] + NW / 2},{ny + NH} V{iy + 15} H{ix + NW + 2}', O, sw=1.4)
    s.text(nx[5] + NW / 2 + 6, ny + NH + 22, 'no：不等', size=9.5, fill=O)
    path(s, f'M{ix},{iy + 15} H{nx[1] + NW / 2} V{ny + NH + 2}', O, sw=1.4)
    # return 0
    ry = iy + 50
    s.rect(nx[1], ry, NW, 30, fill=C['lred'], stroke=R, sw=1.3, rx=4)
    s.text(nx[1] + NW / 2, ry + 20, 'return 0', size=11, mono=True, anchor='middle', weight='bold', fill=R)
    path(s, f'M{nx[1] + 14},{ny + NH} V{ry - 2}', R, sw=1.4)
    s.text(nx[1] + 18, ry - 8, 'no：扫完', size=9.5, fill=R)
    s.text(nx[3] + NW + 12, iy + 52, 'ls：[1]–[12]、[14] 都是 UND，在 UND 判断处被跳过；[13] _stack 不等 → return 0',
           size=10.3, fill=B)
    s.text(nx[3] + NW + 12, iy + 70, f'libc：[1]–[10] 名字不等，[{hit["i"]}] 相等 → 0x{LIBC_BASE:x} + 0x{hit["value"]:x}',
           size=10.3, fill=B)
    # why
    wx = nx[-1] + NW + 26
    s.rect(wx, y + 40, W - 40 - wx, FH - 52, fill='#fbf7ff', stroke=P, sw=1.2, rx=6)
    s.text(wx + 12, y + 60, '为什么拿到名字后还要再找一次？', size=12.5, weight='bold', fill=P)
    why = [('resolve 查的是 ls 自己的表：', '#222', True),
           (f'.dynsym[{sym}] 只说「我要一个叫 printf 的函数」，', '#333', False),
           ('shndx = UND、st_value = 0，没有地址。', '#333', False),
           ('地址只在定义它的映像里：', '#222', True),
           (f'libc .dynsym[{hit["i"]}]：shndx 6、st_value 0x{hit["value"]:x}。', '#333', False),
           (f'两边序号不同（{sym} 和 {hit["i"]}），表也不共享，', '#333', False),
           ('唯一的联系就是名字字符串。', '#333', False),
           ('所以拿名字去定义方的 .dynsym 里比：', '#222', True),
           ('先 main 后 libc：主程序定义的同名符号优先。', '#333', False),
           ('链接时只记名字：libc 里 printf 换了位置，ls 不用重新链接。', '#333', False)]
    for j, (t, col, b) in enumerate(why):
        s.text(wx + 12 + (0 if b else 10), y + 82 + j * 17, t, size=10.5, fill=col, weight='bold' if b else 'normal')

    # ---------------------------------------------------------------- step 7c/7d: lookups
    y = 522 + FH + 16
    rows_ls = lsy[1:]
    rows_c = csy[1:hit['i'] + 1]
    RH = 17
    h = max(88 + len(rows_ls) * RH + 24, 88 + len(rows_c) * RH + 18 + 56 + CH + 34)
    panel(s, 20, y, W - 40, h, '7', R, 'lookup(img, "printf")：从 [1] 起逐项比较名字，跳过 UND 和 LOCAL，命中即返回 base + st_value')
    # main
    lx = 40
    s.text(lx, y + 52, f'① lookup(main = /bin/ls, base 0)', size=12, weight='bold', fill=B)
    s.text(lx, y + 70, '[i]  st_name  名字        info  shndx  结果', size=10, mono=True, fill=GR)
    for k, x in enumerate(rows_ls):
        yy = y + 88 + k * RH
        und = x['shndx'] == 0
        if x['s'] == PF:
            s.rect(lx - 4, yy - 12, 560, RH - 1, fill=R, stroke=R, rx=2, op=0.12)
        res = 'UND → continue' if und else ('≠ "printf"' if x['s'] != PF else '✓')
        k_, ca, cb = firstdiff(x['s'], PF)
        if not und and x['s'] != PF:
            res = f'比较：第 {k_} 字节 {ca.decode()!r} ≠ {cb.decode()!r}'
        s.text(lx, yy, f'[{x["i"]:>2}] 0x{x["name"]:02x}     {x["s"].decode():<10}  0x{x["info"]:02x}  '
                       f'{"UND" if und else x["shndx"]:<5}', size=10, mono=True, fill='#333')
        s.text(lx + 345, yy, res, size=10, mono=res[:1].isascii(), fill=GR if und else B)
    yy = y + 88 + len(rows_ls) * RH + 4
    s.text(lx, yy, '[2] 名字就是 "printf"，但 shndx = UND 先被跳过：没找到 → return 0', size=11, weight='bold', fill=R)
    # libc
    lx2 = 640
    s.text(lx2, y + 52, f'② lookup(libc, base 0x{LIBC_BASE:x})：libc .dynsym 在文件 0x{csh[".dynsym"]["off"]:x}，'
                        f'{len(csy)} 项', size=12, weight='bold', fill=B)
    s.text(lx2, y + 70, '[i]  文件偏移  st_name  .dynstr 地址  名字            info shndx st_value', size=10,
           mono=True, fill=GR)
    s.text(lx2 + 600, y + 70, '与 "printf" 比较（streq）', size=10, fill=GR)
    for k, x in enumerate(rows_c):
        yy = y + 88 + k * RH
        ok = x is hit
        if ok:
            s.rect(lx2 - 4, yy - 12, W - 60 - lx2 + 4, RH - 1, fill=R, stroke=R, rx=2, op=0.15)
        k_, ca, cb = firstdiff(x['s'], PF)
        res = '✓ 相等，命中' if ok else f'第 {k_} 字节 {ca.decode()!r}≠{cb.decode()!r}'
        s.text(lx2, yy, f'[{x["i"]:>2}] 0x{x["off"]:<6x}  0x{x["name"]:<5x}  0x{cstr_off + x["name"]:<6x}     '
                        f'{x["s"].decode():<15} 0x{x["info"]:02x} {x["shndx"]:<5} 0x{x["value"]:<6x}', size=10, mono=True,
               fill=R if ok else '#333', weight='bold' if ok else 'normal')
        s.text(lx2 + 600, yy, res, size=10, mono=not ok, fill=R if ok else GR, weight='bold' if ok else 'normal')
    yy = y + 88 + len(rows_c) * RH
    s.text(lx2, yy + 2, f'[{hit["i"] + 1}…{len(csy) - 1}] 不再比较：找到即 return 1（不用 .hash 桶，线性扫描）', size=10.5, fill=GR)
    # hit bytes
    hy = yy + 18
    s.text(lx2, hy + 14, f'[{hit["i"]}] 的 24 字节：', size=11, weight='bold', fill=R)
    hexrow(s, lx2 + 140, hy, hit['off'], lc[hit['off']:hit['off'] + 24],
           [(0, 4, R, f'name 0x{hit["name"]:x}', None), (4, 1, P, f'0x{hit["info"]:x}', None), (5, 1, GR, None, None),
            (6, 2, O, f'shndx {hit["shndx"]}', None), (8, 8, G, f'st_value = 0x{hit["value"]:x}', None),
            (16, 8, GR, f'st_size = {hit["size"]}', None)], cw=22)
    nb = cstr_off + hit['name']
    s.text(lx2, hy + 70, f'libc .dynstr 0x{cstr_off:x} + 0x{hit["name"]:x} = 0x{nb:x}：', size=10.5, fill='#333')
    hexrow(s, lx2 + 300, hy + 56, nb, lc[nb:nb + 7], [(0, 7, R, None, None)], ascii_=True, cw=22)
    s.text(lx2 + 300 + 7 * 22 + 12, hy + 72, 'shndx 6 = .text：libc 定义了它', size=10.5, fill=O)
    ybot = y + h

    # ---------------------------------------------------------------- step 8
    y = ybot + 16
    panel(s, 20, y, W - 40, 176, '8', R, '*where = value：只改 GOT 槽这 8 个字节', 'relocate_table 末尾')
    calc = [f'value = libc base     + st_value   + r_addend',
            f'      = 0x{LIBC_BASE:x}  + 0x{hit["value"]:x}     + {r_add}',
            f'      = 0x{value:x}',
            f'where = ls base 0 + r_offset 0x{r_off:x}（第 6 步读出）→ *(uint64 *)0x{r_off:x} = value']
    for j, t in enumerate(calc):
        s.text(60, y + 58 + j * 20, t, size=11.5, mono=True, fill=R if j == 2 else '#333', weight='bold' if j == 2 else 'normal')
    gx = 760
    s.text(gx, y + 52, f'.got.plt 槽 0x{r_off:x}（LOAD #2，可写）', size=12, weight='bold', fill=GOLD)
    s.text(gx - 4, y + 80, '写之前（文件初值）', size=10.5, fill=GR, anchor='end')
    hexrow(s, gx + 70, y + 64, r_off, got_file,
           [(0, 8, GR, f'0x{struct.unpack("<Q", got_file)[0]:x} = PLT0', None)])
    s.text(gx - 4, y + 140, 'ld-xv6 写之后', size=10.5, fill=R, anchor='end', weight='bold')
    hexrow(s, gx + 70, y + 124, r_off, struct.pack('<Q', value), [(0, 8, R, f'0x{value:x} = libc printf', None)])
    path(s, f'M{gx + 70 + 6.5 * CW},{y + 92} V{y + 122}', R, sw=2)
    stub = ['printf@plt 0x4e8（LOAD #1，不改）', 'adrp x16, 0x1000', f'ldr  x17, [x16, #0x{r_off & 0xfff:x}]  ← 读这个槽',
            'add  x16, x16, #0x%x' % (r_off & 0xfff), 'br   x17  → 0x%x' % value]
    for j, t in enumerate(stub):
        s.text(gx + 70 + 8 * CW + 40, y + 60 + j * 18, t, size=10.8, mono=t[:1].isascii(), fill=O if j else '#333',
               weight='bold' if j in (0, 2) else 'normal')
    path(s, f'M{gx + 70 + 8 * CW + 36},{y + 96} C{gx + 70 + 8 * CW + 10},{y + 96} {gx + 70 + 8 * CW + 10},{y + 135} '
            f'{gx + 70 + 8 * CW},{y + 135}', O, sw=1.6)
    # r_offset arrow from step 6
    out = os.path.join(OUT, 'ls-reloc-bytes.svg')
    s.save(out, y + 196)
    txt = open(out).read().replace('<svg ', '<svg xml:space="preserve" ', 1)
    open(out, 'w').write(txt)


if __name__ == '__main__':
    main()
