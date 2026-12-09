#!/usr/bin/env python3
"""/bin/ls after exec: what is inside LOAD #1 (headers, .dynsym, .dynstr,
.rela.plt, .plt, the whole .text disassembly) and LOAD #2 (.dynamic, .got,
.got.plt), and how ld-xv6.so resolves printf's JUMP_SLOT into libc.

  PATH=/opt/homebrew/bin:$PATH python3 tools/ls_ldso_printf_svg.py
      ->  doc/readme/images/ls-ldso-printf.svg

Everything is read from user/_ls and user/libc.so (struct + readelf/objdump);
the libc base 0x3fefff5000 is where ld-xv6's mmap puts it (MMAP_TOP - 0xb000).
"""
import os, re, struct, sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from rpi3_sdio_wifi_svg import Svg, C, esc, MONO  # noqa: E402
from ls_elf_svg import run, RE, OD, sections, rodata, disasm, annotate  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, 'doc/readme/images')
W = 1840
T, GOLD, P, B, R, G, GR, O = C['teal'], C['gold'], C['purple'], C['blue'], C['red'], C['green'], C['gray'], C['orange']
LIBC_BASE = 0x3fefff5000
LH = 12.6  # disassembly line height


def halo(s, x, y, t, size=11, fill='#222', weight='normal', mono=False, anchor='start'):
    fam = f' font-family="{MONO}"' if mono else ''
    s.o(f'<text x="{x:.1f}" y="{y:.1f}" font-size="{size}" fill="{fill}" font-weight="{weight}" text-anchor="{anchor}"'
        f'{fam} stroke="#ffffff" stroke-width="4" stroke-linejoin="round" paint-order="stroke">{esc(t)}</text>')


def num(s, x, y, n, col):
    s.o(f'<circle cx="{x}" cy="{y}" r="9.5" fill="{col}"/>')
    s.text(x, y + 4, n, size=10.5, fill='#fff', anchor='middle', weight='bold')


def path(s, d, col, sw=1.6, dash=False, op=1):
    da = ' stroke-dasharray="6 4"' if dash else ''
    s.o(f'<path d="{d}" fill="none" stroke="{col}" stroke-width="{sw}"{da} stroke-opacity="{op}" marker-end="url(#ar)"/>')


def hl(s, x, y, w, h, col, op=0.18):
    s.rect(x, y, w, h, fill=col, stroke=col, sw=1.2, rx=2, op=op)


def box(s, x, y, w, h, title, off, fill, stroke):
    s.rect(x, y, w, h, fill=fill, stroke=stroke, sw=1.2, rx=4)
    s.text(x + 8, y + 15, title, size=11.5, weight='bold', mono=title[0] == '.', fill='#222')
    if off:
        s.text(x + w - 6, y + 14, off, size=9.5, mono=True, anchor='end', fill=GR)


def elf_tables(path_):
    data = open(path_, 'rb').read()
    secs = {x['name']: x for x in sections(path_)}
    ds = secs['.dynsym']
    syms = []
    for i in range(ds['size'] // 24):
        name, info, other, shndx, value, size = struct.unpack_from('<IBBHQQ', data, ds['off'] + i * 24)
        syms.append(dict(name=name, info=info, shndx=shndx, value=value))
    st = secs['.dynstr']
    strtab = data[st['off']:st['off'] + st['size']]
    rp = secs['.rela.plt']
    rela = [struct.unpack_from('<QQq', data, rp['off'] + i * 24) for i in range(rp['size'] // 24)]
    gp = secs['.got.plt']
    got = [struct.unpack_from('<Q', data, gp['off'] + i * 8)[0] for i in range(gp['size'] // 8)]
    g0 = secs['.got']
    got0 = struct.unpack_from('<Q', data, g0['off'])[0]
    return secs, syms, strtab, rela, got, got0


def cstr(tab, off):
    return tab[off:tab.index(b'\0', off)].decode()


def main():
    ls = os.path.join(ROOT, 'user/_ls')
    libc = os.path.join(ROOT, 'user/libc.so')
    secs, syms, strtab, rela, got, got0 = elf_tables(ls)
    lsyms, lsize = {}, {}
    for ln in run(RE, '--dyn-syms', '-W', libc).splitlines():
        m = re.match(r'\s*(\d+): ([0-9a-f]+)\s+\d+ (\w+)\s+(\w+)\s+\w+\s+(\w+) (\S+)$', ln)
        if m and m.group(5) != 'UND':
            lsyms[m.group(6)] = (int(m.group(1)), int(m.group(2), 16))
            lsize[m.group(6)] = int(ln.split()[2])
    nlibc = secs_libc = None
    lsecs = {x['name']: x for x in sections(libc)}
    nlibc = lsecs['.dynsym']['size'] // 24
    dyn = []
    for ln in run(RE, '-dW', ls).splitlines():
        m = re.match(r'\s*0x[0-9a-f]+ \((\w+)\)\s+(.*)$', ln)
        if m:
            dyn.append((m.group(1), m.group(2).strip()))
    funcs = disasm(ls)
    plt = {}
    for i, (off, info, add) in enumerate(rela):
        nm = cstr(strtab, syms[info >> 32]['name'])
        plt[nm] = (0x4d8 + 16 * i, off)
    strs = rodata(ls, list(secs.values()))
    lines = annotate(funcs, strs, list(secs.values()), plt)
    PF = 'printf'
    pf_i = next(i for i, (o, inf, a) in enumerate(rela) if cstr(strtab, syms[inf >> 32]['name']) == PF)
    pf_off, pf_info, _ = rela[pf_i]
    pf_sym = pf_info >> 32
    pf_name = syms[pf_sym]['name']
    pf_lidx, pf_lval = lsyms[PF]
    pf_rt = LIBC_BASE + pf_lval
    lsym_size = lsize[PF]

    s = Svg(W)
    s.text(W / 2, 32, f'/bin/ls 装入后两个 LOAD 里有什么，以及 ld-xv6.so 怎样把 {PF} 的 GOT 槽填成 libc 地址', size=19,
           weight='bold', fill='#111', anchor='middle')
    s.text(W / 2, 54, '全部内容取自 user/_ls、user/libc.so（struct 解码 + readelf / objdump）· 圆圈数字 = ld-xv6 的步骤（见底部）'
           ' · 红色 = printf 这一条重定位的路径', size=12, fill=GR, anchor='middle')

    # ======================================================== LOAD #1
    X1, W1, Y1 = 20, 1110, 104
    # ---------------- row A: headers / .dynsym / .dynstr
    ya = Y1 + 30
    # headers strip
    hx, hw = X1 + 12, 300
    box(s, hx, ya, hw, 214, 'ELF 头 · 程序头 · .interp · .hash', '0x0', '#f4f8f8', '#9cc')
    hdr = [('0x000', 'ELF 头 e_entry 0x5a8', '#222'), ('0x040', '程序头表 ← AT_PHDR', P),
           ('', '[0] PHDR   [1] INTERP', GR), ('', '[2] LOAD #1  [3] LOAD #2', GR), ('', '[4] DYNAMIC va 0x1900', P),
           ('0x158', '.interp "/lib/ld-xv6.so"', '#222'), ('0x168', '.hash nbucket 3 nchain 15', '#222'),
           ('', '→ nsyms = hash[1] = 15', GR)]
    hy = {}
    for j, (o, t, col) in enumerate(hdr):
        yy = ya + 36 + j * 21
        if o:
            s.text(hx + 8, yy, o, size=9.5, mono=True, fill=GR)
        s.text(hx + 50, yy, t, size=10.5, mono=t[:1].isascii() and t[0] != '程', fill=col,
               weight='bold' if col == P else 'normal')
        hy[j] = yy - 4
    num(s, hx + hw - 16, hy[1], '1', P)
    num(s, hx + hw - 16, hy[4], '2', P)
    num(s, hx + hw - 16, hy[7], '3', G)
    # .dynsym
    dx_, dw = hx + hw + 14, 380
    box(s, dx_, ya, dw, 214, '.dynsym', '0x%x · 15 × 24 B' % secs['.dynsym']['off'], '#eef6f5', T)
    s.text(dx_ + 8, ya + 31, 'idx  st_name        bind    shndx', size=9.3, mono=True, fill=GR)
    dsy = {}
    for i, sm in enumerate(syms):
        yy = ya + 44 + i * 11.3
        nm = cstr(strtab, sm['name']) if sm['name'] else ''
        bind = {0: 'LOCAL', 1: 'GLOBAL', 2: 'WEAK'}[sm['info'] >> 4]
        sh = 'UND' if sm['shndx'] == 0 else str(sm['shndx'])
        t = f'[{i:>2}] 0x{sm["name"]:02x} {nm:<9} {bind:<6}  {sh}'
        if i == pf_sym:
            hl(s, dx_ + 3, yy - 9.5, dw - 6, 11.5, R)
        s.text(dx_ + 8, yy, t, size=9.3, mono=True, fill=R if i == pf_sym else '#333',
               weight='bold' if i == pf_sym else 'normal')
        dsy[i] = yy - 3.5
    # .dynstr
    sx_, sw_ = dx_ + dw + 14, X1 + W1 - 12 - (dx_ + dw + 14)
    box(s, sx_, ya, sw_, 214, '.dynstr', '0x%x · %d B' % (secs['.dynstr']['off'], secs['.dynstr']['size']), '#eef6f5', T)
    soffs = []
    o = 1
    while o < len(strtab):
        e = strtab.index(b'\0', o)
        soffs.append((o, strtab[o:e].decode()))
        o = e + 1
    sty = {}
    for j, (o, t) in enumerate(soffs):
        yy = ya + 38 + j * 13.2
        s.text(sx_ + 8, yy, f'0x{o:02x}', size=9.5, mono=True, fill=GR)
        s.text(sx_ + 50, yy, f'"{t}"', size=10, mono=True, fill='#333')
        sty[o] = yy - 4
        if t == 'f' + PF:
            # suffix sharing: "printf" starts one byte into "fprintf"
            x0 = sx_ + 50 + 6.0 * 2
            hl(s, x0 - 1, yy - 10, 6.0 * len(PF) + 2, 13, R)
            s.text(sx_ + 50 + 6.0 * 11, yy, f'← 0x{pf_name:02x} = "{PF}"', size=9.5, mono=True, fill=R, weight='bold')
            sty['pf'] = yy - 4
        if t == 'libc.so':
            s.text(sx_ + 50 + 6.0 * 11, yy, '← DT_NEEDED', size=9.5, mono=True, fill=G, weight='bold')
            sty['libc'] = yy - 4
    s.text(sx_ + 8, ya + 206, '"printf" 与 "fprintf" 共用后缀，没有单独存', size=9.5, fill=GR)

    # ---------------- row B: .rela.plt / .plt
    yb = ya + 230
    rx_, rw = hx, 520
    nrel = len(rela)
    box(s, rx_, yb, rw, 44 + nrel * 12.4, '.rela.plt', '0x%x · %d × 24 B · DT_JMPREL' % (secs['.rela.plt']['off'], nrel),
        '#eef6f5', T)
    s.text(rx_ + 8, yb + 31, 'r_offset  r_info              sym  type          名字', size=9.3, mono=True, fill=GR)
    rly = {}
    for i, (off, info, add) in enumerate(rela):
        yy = yb + 44 + i * 12.4
        nm = cstr(strtab, syms[info >> 32]['name'])
        if i == pf_i:
            hl(s, rx_ + 3, yy - 9.5, rw - 6, 12, R)
        s.text(rx_ + 8, yy, f'0x{off:x}    0x{info:016x}  {info >> 32:>2}   JUMP_SLOT     {nm}', size=9.3, mono=True,
               fill=R if i == pf_i else '#333', weight='bold' if i == pf_i else 'normal')
        rly[i] = yy - 3.5
    rbot = yb + 44 + nrel * 12.4
    num(s, rx_ + rw - 16, rly[pf_i], '6', R)
    # .plt
    px_, pw = rx_ + rw + 14, X1 + W1 - 12 - (rx_ + rw + 14)
    box(s, px_, yb, pw, rbot - yb, '.plt', '0x4b8 · PLT0 + 13 × 16 B', '#eef6f5', T)
    pl = [('PLT0 0x4b8（立即绑定，不会执行）', None, GR), ('  stp x16, x30, [sp, #-16]!', None, GR),
          ('  adrp x16, 0x1000 ; ldr x17, [x16, #0xa38] ; br x17', None, GR),
          ('strcpy@plt 0x4d8 → GOT 0x1a40', None, '#333'),
          (f'{PF}@plt 0x4e8', 'h', R),
          ('  adrp x16, 0x1000          x16 = 0x1000', 'a', R),
          ('  ldr  x17, [x16, #0xa48]   x17 = GOT[0x1a48]', 'l', R),
          ('  add  x16, x16, #0xa48', None, R),
          ('  br   x17                  → libc printf', 'b', R),
          ('memmove@plt 0x4f8 … close@plt 0x5a0', None, '#333'),
          ('每个桩都是同样 4 条，只是 GOT 槽不同', None, GR)]
    ply = {}
    for j, (t, k, col) in enumerate(pl):
        yy = yb + 36 + j * 14.2
        if k == 'h':
            hl(s, px_ + 3, yy - 10, pw - 6, 14.2 * 5 + 1, R, op=0.1)
        s.text(px_ + 8, yy, t, size=9.6, mono=t.strip()[:1].isascii(), fill=col,
               weight='bold' if k == 'h' else 'normal')
        if k:
            ply[k] = yy - 4

    # ---------------- row C: .text
    yc = rbot + 16
    ncol = 3
    cols = [[], [], []]
    # main + fmtname | ls (first half) | ls (second half)
    cur = 0
    ls_start = next(i for i, l in enumerate(lines) if l[0] == 'head' and l[1] == 'ls')
    cols[0] = lines[:ls_start]
    rest = lines[ls_start:]
    half = (len(rest) + 1) // 2
    cols[1], cols[2] = rest[:half], rest[half:]
    nmax = max(len(c) for c in cols)
    th = 40 + nmax * LH + 8
    box(s, hx, yc, W1 - 24, th, '.text', '0x5a8 – 0x897 · objdump -d（' + '、'.join(
        f'{f} {len(funcs[f])} 条' for f in ('main', 'fmtname', 'ls')) + '）', '#f7fbfb', T)
    cw = (W1 - 24) / 3
    bl_pf = []
    for ci, col in enumerate(cols):
        cx = hx + ci * cw + 8
        for j, l in enumerate(col):
            yy = yc + 36 + j * LH
            if l[0] == 'head':
                s.text(cx, yy, f'<{l[1]}> 0x{l[2]:x}', size=10, mono=True, weight='bold', fill=B)
                continue
            kind, a, op, ins, note = l
            colr = {'plt': O, 'local': B, 'pcrel': P}.get(kind, '#333')
            if kind == 'plt' and f'<{PF}@plt>' in ins:
                colr = R
                hl(s, cx - 3, yy - 9.5, cw - 10, LH, R)
                bl_pf.append((cx, yy - 3.5))
            if kind == 'plt':
                ins = re.sub(r'^[0-9a-f]+ <(.+)>$', r'\1', ins)
            ins = ins.replace(', ', ',')
            s.text(cx, yy, f'{a:x}', size=9, mono=True, fill=GR)
            s.text(cx + 24, yy, op, size=9, mono=True, fill=colr, weight='bold' if kind == 'plt' else 'normal')
            s.text(cx + 58, yy, ins[:26], size=9, mono=True, fill=colr)
            if note:
                nt = note if len(note) <= 15 else note[:14] + '…'
                if kind == 'plt':
                    nt = ''
                s.text(cx + 210, yy, nt, size=8.8, fill=GR)
    ybot1 = yc + th + 8
    ro = secs['.rodata']
    s.rect(hx, ybot1, W1 - 24, 24, fill='#f7fbfb', stroke=T, sw=1.2, rx=4)
    s.text(hx + 8, ybot1 + 16, '.rodata 0x898：' + ' · '.join(f'"{v}"' for k, v in sorted(strs.items()))[:150],
           size=9.8, mono=False, fill='#333')
    H1 = ybot1 + 34 - Y1
    s.rect(X1, Y1, W1, H1, fill='none', stroke=T, sw=2.4, rx=8)
    s.rect(X1, Y1, 300, 22, fill=T, stroke=T, rx=6)
    s.text(X1 + 10, Y1 + 16, 'LOAD #1   VA 0x0–0x8f8   R E', size=12.5, weight='bold', fill='#fff')
    s.text(X1 + 314, Y1 + 16, '文件 0x0 原样放到 VA 0x0；只读部分：表、PLT、代码、常量', size=11, fill=T)

    # ======================================================== LOAD #2
    X2, W2 = X1 + W1 + 30, 340
    s.rect(X2, Y1, W2, 22, fill=GOLD, stroke=GOLD, rx=6)
    s.text(X2 + 10, Y1 + 16, 'LOAD #2   VA 0x1900–0x1ac7   RW', size=12.5, weight='bold', fill='#fff')
    y = Y1 + 30
    dh = 30 + len(dyn) * 14.5
    box(s, X2 + 10, y, W2 - 20, dh, '.dynamic', '0x1900 · %d × 16 B' % len(dyn), C['lyel'], GOLD)
    tgt = {'NEEDED': '→ .dynstr 0x4a', 'HASH': '→ .hash', 'STRTAB': '→ .dynstr', 'SYMTAB': '→ .dynsym',
           'PLTGOT': '→ .got.plt', 'JMPREL': '→ .rela.plt', 'PLTRELSZ': '= 13 × 24'}
    dyy = {}
    for j, (tag, val) in enumerate(dyn):
        yy = y + 34 + j * 14.5
        v = val.split('[')[-1].rstrip(']') if tag == 'NEEDED' else val.split()[0] if tag != 'FLAGS_1' else val
        s.text(X2 + 18, yy, f'{tag:<9}{v}', size=9.6, mono=True, fill='#333')
        if tag in tgt:
            s.text(X2 + W2 - 16, yy, tgt[tag], size=9.4, mono=True, anchor='end', fill=G)
        dyy[tag] = yy - 4
    num(s, X2 + 100, y + 11, '3', G)
    y += dh + 10
    box(s, X2 + 10, y, W2 - 20, 40, '.got', '0x1a20', C['lyel'], GOLD)
    s.text(X2 + 18, y + 32, f'[0] 0x1a20 = 0x{got0:x}（_DYNAMIC，无重定位，不改）', size=9.6, fill='#333')
    y += 50
    gh = 50 + len(got) * 15.5
    gy0 = y
    box(s, X2 + 10, y, W2 - 20, gh, '.got.plt', '0x1a28 · DT_PLTGOT', C['lyel'], GOLD)
    s.text(X2 + 18, y + 32, '地址      文件初值   ld-xv6 写入后', size=9.4, mono=True, fill=GR)
    gyy = {}
    for i, v in enumerate(got):
        a = secs['.got.plt']['va'] + i * 8
        yy = y + 46 + i * 15.5
        if i < 3:
            after, who = '不填（PLT0 用）', ''
        else:
            nm = cstr(strtab, syms[rela[i - 3][1] >> 32]['name'])
            after, who = f'0x{LIBC_BASE + lsyms[nm][1]:x}', nm
        if a == pf_off:
            hl(s, X2 + 13, yy - 10.5, W2 - 26, 14.5, R)
        s.text(X2 + 18, yy, f'0x{a:x}  0x{v:<6x}', size=9.4, mono=True, fill='#333')
        s.text(X2 + 140, yy, after, size=9.4, mono=after[:1].isascii(), fill=R if a == pf_off else (G if i >= 3 else GR),
               weight='bold' if a == pf_off else 'normal')
        if who:
            s.text(X2 + W2 - 16, yy, who, size=9, mono=True, anchor='end', fill=GR)
        gyy[a] = yy - 4
    num(s, X2 + 128, gyy[pf_off], '8', R)
    y += gh + 10
    bss = secs['.bss']
    box(s, X2 + 10, y, W2 - 20, 40, '.bss', '0x%x · 0x%x B' % (bss['va'], bss['size']), '#fffbe6', GOLD)
    s.text(X2 + 18, y + 32, 'memsz − filesz：exec 的 uvmalloc 已清零', size=9.6, fill='#333')
    y += 50
    s.rect(X2, Y1, W2, y - Y1, fill='none', stroke=GOLD, sw=2.4, rx=8)
    s.text(X2 + 6, y + 20, '初值 0x4b8 = PLT0：若做延迟绑定，第一次调用会进 PLT0；', size=10, fill=GR)
    s.text(X2 + 6, y + 35, 'ld-xv6 在 main 之前全部填好（立即绑定）。', size=10, fill=GR)

    # ======================================================== libc + ld.so
    X3, W3 = X2 + W2 + 30, W - 20 - (X2 + W2 + 30)
    y3 = Y1
    s.rect(X3, y3, W3, 22, fill=O, stroke=O, rx=6)
    s.text(X3 + 10, y3 + 16, 'libc.so（ld-xv6 mmap 装入）', size=12.5, weight='bold', fill='#fff')
    lb = [('base', f'mmap(0, 0xb000, RWX, PRIVATE|ANON)', '#333'),
          ('', f'= MMAP_TOP − 0xb000 = 0x{LIBC_BASE:x}', O),
          ('', 'pread 两个 LOAD；parse_dynamic(libc)', '#333')]
    for j, (k, t, col) in enumerate(lb):
        s.text(X3 + 10, y3 + 42 + j * 15, t, size=9.8, mono=t[:1].isascii(), fill=col)
    y3 += 90
    box(s, X3, y3, W3, 92, '.dynsym（libc）', f'{nlibc} 项', '#fff1e4', O)
    s.text(X3 + 8, y3 + 34, 'lookup(libc, "printf")：', size=10, fill='#333')
    s.text(X3 + 8, y3 + 49, f'从 [1] 线性比较名字（不用 .hash 桶）', size=9.6, fill=GR)
    hl(s, X3 + 3, y3 + 57, W3 - 6, 15, R)
    s.text(X3 + 8, y3 + 69, f'[{pf_lidx}] printf  value 0x{pf_lval:x}  FUNC', size=10, mono=True, fill=R, weight='bold')
    s.text(X3 + 8, y3 + 85, f'→ base + 0x{pf_lval:x} = 0x{pf_rt:x}', size=9.8, mono=True, fill=R)
    lsym_y = y3 + 65
    num(s, X3 + W3 - 14, y3 + 30, '7', R)
    y3 += 104
    # printf in libc, disassembled
    pfd = []
    for ln in run(OD, '-d', '--no-show-raw-insn', f'--start-address=0x{pf_lval:x}',
                  f'--stop-address=0x{pf_lval + lsym_size:x}', libc).splitlines():
        m = re.match(r'^\s+([0-9a-f]+):\t(\S+)\t?(.*)$', ln)
        if m:
            pfd.append((int(m.group(1), 16), m.group(2), re.sub(r'\s*//.*$', '', m.group(3)).strip()))
    PNOTE = {0x4e8c: '144 B 栈帧', 0x4e94: 'x1..x7 存进保存区', 0x4e98: '__stack = sp+0x90',
             0x4e9c: '__stack / __gr_top', 0x4ea0: '__vr_top', 0x4ea8: '__gr_offs = −56',
             0x4eb0: 'x1 = fmt', 0x4eb4: '__vr_offs = 0', 0x4eb8: 'w0 = 1（stdout）',
             0x4ec0: '拷 va_list → sp+16', 0x4ed0: 'x2 = &ap', 0x4ee0: '恢复 x29/x30', 0x4ee4: '回到 ls'}
    ph_ = 44 + len(pfd) * 12.2 + 24
    box(s, X3, y3, W3, ph_, '.text（libc）', f'printf {lsym_size} B', '#fff1e4', O)
    hl(s, X3 + 3, y3 + 22, W3 - 6, 15, R)
    s.text(X3 + 8, y3 + 33, f'0x{pf_rt:x} <printf>', size=10, mono=True, fill=R, weight='bold')
    ltext_y = y3 + 29
    for j, (a, op, ins) in enumerate(pfd):
        yy = y3 + 50 + j * 12.2
        call = op == 'bl'
        if call:
            hl(s, X3 + 3, yy - 9.5, W3 - 6, 12.2, B, op=0.12)
            ins = re.sub(r'^[0-9a-f]+ <(.+)>$', r'\1', ins)
        s.text(X3 + 6, yy, f'{a:x}', size=8.8, mono=True, fill=GR)
        s.text(X3 + 32, yy, op, size=8.8, mono=True, fill=B if call else '#333', weight='bold' if call else 'normal')
        s.text(X3 + 62, yy, ins.replace(', ', ',')[:20], size=8.8, mono=True, fill=B if call else '#333')
        nt = PNOTE.get(a, '')
        if call:
            nt = 'LOCAL 函数，直接 bl'
        if nt:
            s.text(X3 + 182, yy, nt, size=8.6, fill=B if call else GR)
    s.text(X3 + 8, y3 + ph_ - 8, '可变参数打包成 va_list，交给 vfdprintf(1, fmt, ap)', size=9.2, fill=GR)
    y3 += ph_ - 66
    y3 += 80
    box(s, X3, y3, W3, 64, 'libc 自己的 .rela.plt', '', '#fff1e4', O)
    s.text(X3 + 8, y3 + 34, '74 个 JUMP_SLOT，指向 libc 自身', size=9.8, fill='#333')
    s.text(X3 + 8, y3 + 50, '第 5 步先修它，再修 /bin/ls', size=9.8, fill='#333')
    num(s, X3 + W3 - 14, y3 + 12, '5', O)
    y3 += 80
    s.rect(X3, y3, W3, 116, fill=C['lpur'], stroke=P, sw=1.4, rx=6)
    s.text(X3 + 10, y3 + 18, 'ld-xv6.so  VA 0x2000（exec 已装入）', size=11.5, weight='bold', fill=P)
    for j, t in enumerate(['ldso_start(argc, argv)', '  main_image / parse_dynamic', '  load_libc', '  relocate(&libc) → relocate(&main)',
                           '    relocate_table → resolve → lookup', '  entry(argc, argv) = main 0x5a8']):
        s.text(X3 + 10, y3 + 36 + j * 13.5, t, size=9.6, mono=True, fill='#333')

    # ======================================================== arrows (printf chain)
    RL = X1 + W1   # right edge of LOAD #1
    # 6 -> dynsym[2]: rela row sym -> .dynsym row (inside LOAD#1, via lane left of dynsym)
    lane = dx_ - 7
    path(s, f'M{rx_ + 182},{rly[pf_i] - 5} C{rx_ + 182},{rly[pf_i] - 40} {lane},{dsy[pf_sym] + 60} {lane},{dsy[pf_sym] + 20} '
            f'V{dsy[pf_sym]} H{dx_ + 2}', R, sw=1.6)
    halo(s, rx_ + 190, rly[0] - 22, f'sym {pf_sym} → .dynsym[{pf_sym}]', size=10, fill=R, weight='bold')
    # dynsym st_name -> dynstr "printf"
    path(s, f'M{dx_ + dw - 6},{dsy[pf_sym]} C{dx_ + dw + 10},{dsy[pf_sym]} {sx_ - 10},{sty["pf"]} {sx_ + 60},{sty["pf"]}',
         R, sw=1.6)
    # dynstr "printf" -> libc dynsym (over the top)
    path(s, f'M{sx_ + sw_ - 6},{sty["pf"]} H{RL + 12} V{Y1 - 12} H{X3 - 14} V{lsym_y} H{X3 + 2}', R, sw=1.6)
    halo(s, X2 + 30, Y1 - 16, '7  resolve："printf" → lookup(main) 未找到（UND）→ lookup(libc)', size=10.5, fill=R,
         weight='bold')
    # libc value -> got slot
    path(s, f'M{X3 + 4},{lsym_y + 16} C{X3 - 40},{lsym_y + 16} {X3 - 40},{gyy[pf_off]} {X2 + W2 - 4},{gyy[pf_off]}', R, sw=2)
    halo(s, X3 - 6, gyy[pf_off] + 24, '8 *where', size=10.5, fill=R, weight='bold', anchor='end')
    # rela r_offset -> got slot
    path(s, f'M{rx_ + 20},{rly[pf_i] + 4} V{rbot + 8} H{RL + 8} V{gyy[pf_off] + 3} H{X2 + 12}', T, sw=1.6, dash=True)
    halo(s, rx_ + 30, rbot + 12, f'r_offset 0x{pf_off:x} = 要写的 GOT 槽', size=10, fill=T, weight='bold')
    # runtime: bl printf@plt -> stub
    path(s, f'M{px_ + 220},{yc + 2} V{ply["b"] + 6}', O, sw=2)
    halo(s, px_ + 230, rbot - 7, f'9  .text 里 {len(bl_pf)} 处 bl {PF}@plt（红框）都跳到这个桩', size=10.5, fill=O,
         weight='bold')
    # stub ldr -> got slot
    path(s, f'M{px_ + pw - 12},{ply["l"]} H{RL + 18} V{gyy[pf_off] - 4} H{X2 + 12}', O, sw=1.6)
    halo(s, RL - 16, ply['l'] - 4, 'ldr x17', size=10, fill=O, mono=True, weight='bold', anchor='end')
    # got slot -> libc printf (br x17)
    path(s, f'M{X2 + W2 - 4},{gyy[pf_off] + 4} C{X3 - 60},{gyy[pf_off] + 4} {X3 - 70},{ltext_y} {X3 + 2},{ltext_y}', O,
         sw=1.6, dash=True)
    halo(s, X3 - 6, gyy[pf_off] + 40, 'br x17', size=10, fill=O, mono=True, weight='bold', anchor='end')
    # .dynamic -> tables (green, dashed, along the left of LOAD #2)
    for tag, ty in (('SYMTAB', ya + 2), ('STRTAB', ya + 2), ('JMPREL', yb + 2)):
        pass
    gl = X2 - 12
    path(s, f'M{X2 + 14},{dyy["JMPREL"]} H{gl} V{yb + 10} H{RL - 4}', G, sw=1.3, dash=True)
    path(s, f'M{X2 + 14},{dyy["SYMTAB"]} H{gl - 6} V{ya + 6} H{RL - 4}', G, sw=1.3, dash=True)
    halo(s, gl - 8, yb + 24, 'JMPREL', size=9.5, mono=True, fill=G, anchor='end')
    halo(s, gl - 14, ya + 22, 'SYMTAB', size=9.5, mono=True, fill=G, anchor='end')

    # ======================================================== steps
    y = max(Y1 + H1, y3 + 120) + 24
    steps = [
        ('1', P, 'ldso_start', '从栈上的 auxv 取 AT_PHDR 0x40、AT_PHNUM 5、AT_ENTRY 0x5a8（exec 填的）。'),
        ('2', P, 'main_image', '扫描内存里的程序头，PT_DYNAMIC → .dynamic 在 0x1900；主程序 base = 0。'),
        ('3', G, 'parse_dynamic', '读 .dynamic：HASH 0x168、STRTAB 0x320、SYMTAB 0x1b8、JMPREL 0x380、PLTRELSZ 312、PLTREL RELA；nsyms = hash[1] = 15。'),
        ('4', G, 'load_libc', 'DT_NEEDED 0x4a → "libc.so"；open + mmap 0xb000 → 0x%x，pread 两个 LOAD，再 parse_dynamic(libc)。' % LIBC_BASE),
        ('5', O, 'relocate(&libc)', '先修 libc 自己的 74 个 JUMP_SLOT（它们也是在 main 和 libc 里查名字）。'),
        ('6', R, 'relocate(&main)', f'relocate_table(0x380, 312 B) 逐项处理；第 {pf_i + 1} 项 r_offset 0x{pf_off:x}，'
                                    f'r_info 0x{pf_info:x} → sym {pf_sym}、type 1026 JUMP_SLOT。'),
        ('7', R, 'resolve / lookup', f'.dynsym[{pf_sym}] 是 UND GLOBAL，st_name 0x{pf_name:x} → "printf"；lookup(main) 跳过 UND 未命中，'
                                     f'lookup(libc) 找到 [{pf_lidx}] value 0x{pf_lval:x}，加上 libc base。'),
        ('8', R, '*where = value', f'value = 0x{pf_rt:x} + addend 0，写进 GOT 槽 0x{pf_off:x}，覆盖初值 0x4b8；其余 12 槽同理，GOT[0..2] 不填。'),
        ('9', O, '运行时', f'ld-xv6 调 entry(argc, argv) 进入 main；bl {PF}@plt → adrp/ldr 读 GOT 0x{pf_off:x} → br x17 直接进 libc，不再经过 ld.so。'),
    ]
    s.rect(20, y, W - 40, 28 + len(steps) * 19 + 10, fill='#fff', stroke='#bbb', rx=8)
    s.text(36, y + 22, f'ld-xv6.so 处理 {PF} 动态加载项的步骤（user/ldso.c）', size=13.5, weight='bold', fill='#111')
    for i, (n, col, fn, t) in enumerate(steps):
        yy = y + 46 + i * 19
        num(s, 46, yy - 4, n, col)
        s.text(62, yy, fn, size=11.2, mono=fn[:1].isascii(), weight='bold', fill=col)
        s.text(200, yy, t, size=11.2, fill='#222')
    os.makedirs(OUT, exist_ok=True)
    s.save(os.path.join(OUT, 'ls-ldso-printf.svg'), y + 28 + len(steps) * 19 + 24)


if __name__ == '__main__':
    main()
