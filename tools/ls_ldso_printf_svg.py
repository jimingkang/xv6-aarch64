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
W = 2230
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

    # ======================================================== libc: load_libc + its own relocation
    X3, W3 = X2 + W2 + 30, W - 50 - (X2 + W2 + 30)
    lc = open(libc, 'rb').read()
    cs = lsecs
    cdyn = []
    for ln in run(RE, '-dW', libc).splitlines():
        m = re.match(r'\s*0x[0-9a-f]+ \((\w+)\)\s+(.*)$', ln)
        if m:
            cdyn.append((m.group(1), m.group(2).strip()))
    cph = []
    phoff, = struct.unpack_from('<Q', lc, 0x20)
    phnum, = struct.unpack_from('<H', lc, 0x38)
    for i in range(phnum):
        cph.append(struct.unpack_from('<IIQQQQQQ', lc, phoff + i * 56))
    cl = [p for p in cph if p[0] == 1]
    maxend = max(p[3] + p[6] for p in cl)
    csym = []
    for i in range(cs['.dynsym']['size'] // 24):
        nm, info, oth, shn, val, sz = struct.unpack_from('<IBBHQQ', lc, cs['.dynsym']['off'] + i * 24)
        csym.append((i, nm, cstr(lc[cs['.dynstr']['off']:], nm), info, shn, val))
    crel = [struct.unpack_from('<QQq', lc, cs['.rela.plt']['off'] + i * 24) for i in range(cs['.rela.plt']['size'] // 24)]
    gp = cs['.got.plt']

    def cgot(a):
        return struct.unpack_from('<Q', lc, gp['off'] + a - gp['va'])[0]

    def cfind(name):
        return next(x for x in csym[1:] if x[2] == name and x[4] != 0 and (x[3] >> 4) in (1, 2))
    WR = 'write'
    w_i = next(i for i, r in enumerate(crel) if csym[r[1] >> 32][2] == WR)
    w_off, w_info, _ = crel[w_i]
    w_sym = cfind(WR)
    w_rt = LIBC_BASE + w_sym[5]
    w_where = LIBC_BASE + w_off
    WB = B

    y3 = Y1
    s.rect(X3, y3, W3, 22, fill=O, stroke=O, rx=6)
    s.text(X3 + 10, y3 + 16, 'libc.so：第 4 步 load_libc 装入，第 5 步 relocate(&libc) 改它自己的 GOT', size=12.5, weight='bold',
           fill='#fff')
    y3 += 30
    # ---- load_libc
    lines4 = [
        ('open("/lib/libc.so")', '只认这一个 DT_NEEDED'),
        (f'pread(&eh, 64, 0)', f'ET_DYN · phoff {phoff} · phnum {phnum}'),
        (f'pread(ph, {phnum}×56, {phoff})', ' · '.join(
            f'{ {1: "LOAD", 2: "DYNAMIC"}.get(p[0], p[0])} off 0x{p[2]:x}→va 0x{p[3]:x} fsz 0x{p[5]:x}' for p in cph[:2])),
        (f'maxend = 0x{cl[-1][3]:x}+0x{cl[-1][6]:x} = 0x{maxend:x}', f'→ mmap 长度 PGROUNDUP = 0x{(maxend + 0xfff) & ~0xfff:x}'),
        ('mmap(0, 0xb000, RWX, PRIVATE|ANON)', f'内核选 MMAP_TOP − 0xb000 = 0x{LIBC_BASE:x}；页在第一次写时才分配、清零'),
        *[(f'pread(base+0x{p[3]:x}, 0x{p[5]:x}, off 0x{p[2]:x})', f'LOAD → 0x{LIBC_BASE + p[3]:x}' +
           ('（.bss 0x%x 不读，已是零）' % (p[6] - p[5]) if p[6] > p[5] else '')) for p in cl],
        (f'dynamic = base+0x{cph[2][3]:x}; parse_dynamic(libc)', f'JMPREL 0x{cs[".rela.plt"]["va"]:x} · PLTRELSZ {cs[".rela.plt"]["size"]} '
                                                                 f'= {len(crel)}×24 · nsyms {len(csym)}'),
    ]
    h4 = 30 + len(lines4) * 30
    box(s, X3, y3, W3, h4, 'load_libc（user/ldso.c）', '第 4 步', '#fff1e4', O)
    num(s, X3 + W3 - 70, y3 + 11, '4', G)
    for j, (a, b) in enumerate(lines4):
        yy = y3 + 34 + j * 30
        s.text(X3 + 10, yy, a, size=10.2, mono=True, fill='#222', weight='bold')
        s.text(X3 + 22, yy + 14, b, size=9.6, mono=b[:1].isascii(), fill=GR)
    y3 += h4 + 12

    # ---- libc LOAD #1
    f1top = y3
    s.rect(X3, y3, 380, 20, fill=T, stroke=T, rx=5)
    s.text(X3 + 8, y3 + 14, f'libc LOAD #1  0x{LIBC_BASE:x}–0x{LIBC_BASE + cl[0][5] - 1:x}  R E', size=11, weight='bold', fill='#fff')
    y3 += 26
    lst = [('.hash', '.dynsym', '.dynstr', '.rela.plt', '.plt', '.text', '.rodata')]
    for j, n in enumerate(lst[0]):
        x = X3 + 10 + (j % 4) * 150
        yy = y3 + 12 + (j // 4) * 15
        s.text(x, yy, f'{n} 0x{cs[n]["va"]:x}', size=9.6, mono=True, fill='#333')
    y3 += 38
    # .dynsym excerpt
    rows = [csym[1], csym[2], None, csym[pf_lidx], None, w_sym, None]
    dh_ = 30 + len(rows) * 13.5
    box(s, X3 + 8, y3, W3 - 16, dh_, '.dynsym（libc）', f'0x{cs[".dynsym"]["va"]:x} · {len(csym)} 项 · lookup 逐项比较',
        '#eef6f5', T)
    lsym_y = None
    for j, x in enumerate(rows):
        yy = y3 + 32 + j * 13.5
        if x is None:
            s.text(X3 + 18, yy, '…', size=10, mono=True, fill=GR)
            continue
        i, nm, name, info, shn, val = x
        col = R if name == PF else (WB if name == WR else '#333')
        if name in (PF, WR):
            hl(s, X3 + 11, yy - 10, W3 - 22, 13, col)
        s.text(X3 + 18, yy, f'[{i:>3}] st_name 0x{nm:<4x} {name:<14} GLOBAL FUNC  shndx {shn}  value 0x{val:x}',
               size=9.5, mono=True, fill=col, weight='bold' if name in (PF, WR) else 'normal')
        if name == PF:
            lsym_y = yy - 4
            s.text(X3 + W3 - 14, yy, f'→ 0x{pf_rt:x}', size=9.5, mono=True, fill=R, anchor='end', weight='bold')
        if name == WR:
            wsym_y = yy - 4
            s.text(X3 + W3 - 14, yy, f'→ 0x{w_rt:x}', size=9.5, mono=True, fill=WB, anchor='end', weight='bold')
    num(s, X3 + 140, y3 + 11, '7', R)
    y3 += dh_ + 8
    # .rela.plt excerpt
    rr = [crel[0], crel[1], None, crel[w_i], None]
    rh_ = 30 + len(rr) * 13.5
    box(s, X3 + 8, y3, W3 - 16, rh_, '.rela.plt（libc）', f'0x{cs[".rela.plt"]["va"]:x} · {len(crel)} 项，sym 全是 libc 自己定义的',
        '#eef6f5', T)
    for j, r in enumerate(rr):
        yy = y3 + 32 + j * 13.5
        if r is None:
            s.text(X3 + 18, yy, '…', size=10, mono=True, fill=GR)
            continue
        off, info, add = r
        nm = csym[info >> 32][2]
        col = WB if nm == WR else '#333'
        if nm == WR:
            hl(s, X3 + 11, yy - 10, W3 - 22, 13, WB)
            wrel_y = yy - 4
        s.text(X3 + 18, yy, f'r_offset 0x{off:x}  r_info 0x{info:x}  sym {info >> 32:<3} JUMP_SLOT  {nm}', size=9.5,
               mono=True, fill=col, weight='bold' if nm == WR else 'normal')
    num(s, X3 + 150, y3 + 11, '5', O)
    y3 += rh_ + 8
    # .plt write stub
    wplt = next(a for a in range(cs['.plt']['va'] + 32, cs['.plt']['va'] + cs['.plt']['size'], 16)
                if struct.unpack_from('<I', lc, a + 4)[0] >> 10 & 0xfff == ((w_off & 0xfff) >> 3))
    box(s, X3 + 8, y3, W3 - 16, 78, '.plt（libc）', f'0x{cs[".plt"]["va"]:x} · PLT0 + {len(crel)} 桩', '#eef6f5', T)
    for j, t in enumerate([f'{WR}@plt 0x{wplt:x}（运行时 0x{LIBC_BASE + wplt:x}）',
                           f'  adrp x16, 0x{w_off & ~0xfff:x}      x16 = base + 0x{w_off & ~0xfff:x}（PC 相对，自动带上 base）',
                           f'  ldr  x17, [x16, #0x{w_off & 0xfff:x}]  x17 = GOT[base + 0x{w_off:x}]',
                           '  add x16, x16, #0x%x ; br x17' % (w_off & 0xfff)]):
        s.text(X3 + 18, y3 + 32 + j * 13, t, size=9.5, mono=True, fill=WB if j else '#222', weight='bold' if j == 0 else 'normal')
    wplt_y = y3 + 28 + 2 * 13
    y3 += 86
    # .text: printf + putc
    pfd = []
    for ln in run(OD, '-d', '--no-show-raw-insn', f'--start-address=0x{pf_lval:x}',
                  f'--stop-address=0x{pf_lval + lsym_size:x}', libc).splitlines():
        m = re.match(r'^\s+([0-9a-f]+):\t(\S+)\t?(.*)$', ln)
        if m:
            pfd.append((int(m.group(1), 16), m.group(2), re.sub(r'\s*//.*$', '', m.group(3)).strip()))
    pc_addr = next(int(l.split()[1], 16) for l in run(RE, '-sW', libc).splitlines()
                   if l.split()[-1:] == ['putc'] and 'FUNC' in l)
    pc = (None, 0, 'putc', 0, 6, pc_addr)
    pcd = []
    for ln in run(OD, '-d', '--no-show-raw-insn', f'--start-address=0x{pc[5]:x}', f'--stop-address=0x{pc[5] + 0x28:x}',
                  libc).splitlines():
        m = re.match(r'^\s+([0-9a-f]+):\t(\S+)\t?(.*)$', ln)
        if m:
            pcd.append((int(m.group(1), 16), m.group(2), re.sub(r'\s*//.*$', '', m.group(3)).strip()))
    PNOTE = {0x4e8c: '144 B 栈帧', 0x4e94: 'x1..x7 存进保存区', 0x4e98: '__stack = sp+0x90',
             0x4e9c: '__stack / __gr_top', 0x4ea0: '__vr_top', 0x4ea8: '__gr_offs = −56',
             0x4eb0: 'x1 = fmt', 0x4eb4: '__vr_offs = 0', 0x4eb8: 'w0 = 1（stdout）',
             0x4ec0: '拷 va_list → sp+16', 0x4ed0: 'x2 = &ap', 0x4ee0: '恢复 x29/x30', 0x4ee4: '回到 ls',
             pc[5] + 0x4: 'n = 1', pc[5] + 0x10: 'x1 = &c'}
    LHc = 12.4
    th_ = 40 + (len(pfd) + len(pcd) + 2) * LHc + 8
    box(s, X3 + 8, y3, W3 - 16, th_, '.text（libc）', f'0x{cs[".text"]["va"]:x} · printf {lsym_size} B → vfdprintf → putc → write@plt',
        '#f7fbfb', T)
    ltext_y = y3 + 31
    yy = y3 + 34

    def dis(lst, title, col_t):
        nonlocal yy
        s.text(X3 + 18, yy, title, size=10, mono=True, weight='bold', fill=col_t)
        yy += LHc
        for a, op, ins in lst:
            call = op == 'bl'
            plt_ = call and '@plt' in ins
            if call:
                ins = re.sub(r'^[0-9a-f]+ <(.+)>$', r'\1', ins)
                hl(s, X3 + 11, yy - 9.5, W3 - 22, LHc, WB, op=0.15 if plt_ else 0.08)
            s.text(X3 + 18, yy, f'{a:x}', size=9, mono=True, fill=GR)
            s.text(X3 + 52, yy, op, size=9, mono=True, fill=WB if call else '#333', weight='bold' if call else 'normal')
            s.text(X3 + 88, yy, ins.replace(', ', ',')[:28], size=9, mono=True, fill=WB if call else '#333')
            nt = PNOTE.get(a, '')
            if call:
                nt = 'LOCAL 函数：直接 bl，不经 PLT' if not plt_ else '导出函数：经 PLT → GOT（libc 自己的重定位）'
            if nt:
                s.text(X3 + 290, yy, nt, size=9, fill=WB if call else GR, weight='bold' if plt_ else 'normal')
            if plt_:
                dis.bl_y = yy - 4
            yy += LHc
    hl(s, X3 + 11, yy - 10, W3 - 22, 14, R)
    dis(pfd, f'<printf> 0x{pf_lval:x} = 0x{pf_rt:x}', R)
    dis(pcd, f'<putc> 0x{pc[5]:x}（static；vfdprintf 每输出一个字符调用一次）', '#222')
    bl_w_y = dis.bl_y
    y3 += th_ + 8
    s.rect(X3, f1top, W3, y3 - f1top, fill='none', stroke=T, sw=2.2, rx=8)
    y3 += 10

    # ---- libc LOAD #2
    f2top = y3
    l2 = cl[1]
    s.rect(X3, y3, 420, 20, fill=GOLD, stroke=GOLD, rx=5)
    s.text(X3 + 8, y3 + 14, f'libc LOAD #2  0x{LIBC_BASE + l2[3]:x}–0x{LIBC_BASE + l2[3] + l2[6] - 1:x}  RW', size=11,
           weight='bold', fill='#fff')
    y3 += 28
    half = (len(cdyn) + 1) // 2
    dh2 = 30 + half * 13.5
    box(s, X3 + 8, y3, W3 - 16, dh2, '.dynamic（libc）', f'0x{l2[3]:x} · {len(cdyn)} 项 · 第 4 步 parse_dynamic 读', C['lyel'], GOLD)
    for j, (tag, val) in enumerate(cdyn):
        v = val.split('[')[-1].rstrip(']') if tag == 'SONAME' else val.split()[0]
        s.text(X3 + 18 + (j // half) * 290, y3 + 32 + (j % half) * 13.5, f'{tag:<9} {v}', size=9.5, mono=True, fill='#333')
    y3 += dh2 + 8
    g0 = cs['.got']
    box(s, X3 + 8, y3, W3 - 16, 36, '.got（libc）', f'0x{g0["va"]:x}', C['lyel'], GOLD)
    s.text(X3 + 18, y3 + 30, f'[0] = 0x{struct.unpack_from("<Q", lc, g0["off"])[0]:x}（_DYNAMIC 的链接地址；libc 没有 RELATIVE 重定位，不加 base，也没人读）',
           size=9.4, fill='#333')
    y3 += 44
    grows = [(gp['va'] + k * 8, None) for k in range(3)] + [(crel[0][0], crel[0]), (crel[1][0], crel[1]), None,
                                                           (w_off, crel[w_i]), None]
    gh2 = 44 + len(grows) * 14
    box(s, X3 + 8, y3, W3 - 16, gh2, '.got.plt（libc）', f'0x{gp["va"]:x} · 3 + {len(crel)} 槽 · 地址都要加 base', C['lyel'], GOLD)
    s.text(X3 + 18, y3 + 30, '槽（运行时地址）           文件初值   relocate(&libc) 写入后', size=9.3, mono=True, fill=GR)
    for j, g in enumerate(grows):
        yy = y3 + 44 + j * 14
        if g is None:
            s.text(X3 + 18, yy, '…', size=10, mono=True, fill=GR)
            continue
        a, r = g
        if r is None:
            after, nm = '不填', ''
        else:
            nm = csym[r[1] >> 32][2]
            after = f'0x{LIBC_BASE + cfind(nm)[5]:x}'
        col = WB if nm == WR else '#333'
        if nm == WR:
            hl(s, X3 + 11, yy - 10, W3 - 22, 13.5, WB)
            wgot_y = yy - 4
        s.text(X3 + 18, yy, f'0x{a:x}（0x{LIBC_BASE + a:x}）  0x{cgot(a):<6x}  {after}', size=9.4, mono=True, fill=col,
               weight='bold' if nm == WR else 'normal')
        s.text(X3 + W3 - 16, yy, nm, size=9, mono=True, anchor='end', fill=GR)
    y3 += gh2 + 8
    box(s, X3 + 8, y3, W3 - 16, 34, '.data .bss', f'0x{cs[".data"]["va"]:x} / 0x{cs[".bss"]["va"]:x}', '#fffbe6', GOLD)
    s.text(X3 + 140, y3 + 15, f'.bss 0x{cs[".bss"]["size"]:x} B：memsz − filesz，匿名页本来就是零', size=9.4, fill='#333')
    y3 += 42
    s.rect(X3, f2top, W3, y3 - f2top, fill='none', stroke=GOLD, sw=2.2, rx=8)
    y3 += 12

    # ---- step 5 worked example
    ex = [
        f'relocate_table(&libc, JMPREL base+0x{cs[".rela.plt"]["va"]:x}, {cs[".rela.plt"]["size"]} B) 第 {w_i + 1} 项：',
        f'  r_offset 0x{w_off:x} · sym {w_info >> 32} → libc .dynsym[{w_info >> 32}] st_name → "{WR}"',
        f'  resolve：lookup(main, "{WR}") ls 没有定义 → lookup(libc, "{WR}") 命中 [{w_sym[0]}] value 0x{w_sym[5]:x}',
        f'  value = 0x{LIBC_BASE:x} + 0x{w_sym[5]:x} = 0x{w_rt:x}',
        f'  where = libc base + r_offset = 0x{LIBC_BASE:x} + 0x{w_off:x} = 0x{w_where:x}   ← 这里也加 base',
        f'  *where：0x{cgot(w_off):x}（PLT0）→ 0x{w_rt:x}',
        '运行时：ls → printf → vfdprintf → putc → bl write@plt → ldr GOT → write → svc',
    ]
    eh = 28 + len(ex) * 15
    s.rect(X3, y3, W3, eh, fill=C['lblue'], stroke=WB, sw=1.4, rx=6)
    num(s, X3 + 16, y3 + 15, '5', O)
    s.text(X3 + 32, y3 + 19, f'relocate(&libc)：以 {WR} 为例（libc 自己调用自己导出的函数，也走 GOT）', size=11.5, weight='bold', fill=WB)
    for j, t in enumerate(ex):
        s.text(X3 + 12, y3 + 38 + j * 15, t, size=9.8, mono=t[:1].isascii(), fill='#222' if j < 6 else WB,
               weight='bold' if j in (3, 6) else 'normal')
    y3 += eh + 12
    s.rect(X3, y3, W3, 70, fill=C['lpur'], stroke=P, sw=1.4, rx=6)
    s.text(X3 + 10, y3 + 18, 'ld-xv6.so  VA 0x2000（exec 已装入）· ldso_start 的顺序：', size=11.5, weight='bold', fill=P)
    s.text(X3 + 10, y3 + 38, 'main_image → parse_dynamic → load_libc → relocate(&libc) → relocate(&main) → entry()', size=9.8,
           mono=True, fill='#333')
    s.text(X3 + 10, y3 + 56, '全部在 main 之前完成：立即绑定，PLT0 / GOT[0..2] 永远不用', size=10, fill=P, weight='bold')
    y3 += 80
    # arrows inside libc column (blue = write chain)
    lane = X3 + W3 + 8
    path(s, f'M{X3 + W3 - 2},{bl_w_y} H{lane} V{wplt_y + 4} H{X3 + W3 - 10}', WB, sw=1.5)
    path(s, f'M{X3 + W3 - 2},{wplt_y + 14} H{lane + 8} V{wgot_y} H{X3 + W3 - 10}', WB, sw=1.5, dash=True)
    path(s, f'M{X3 + W3 - 2},{wrel_y} H{lane + 16} V{wgot_y + 3} H{X3 + W3 - 10}', T, sw=1.3, dash=True)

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
    y = Y1 + H1 + 24
    steps = [
        ('1', P, 'ldso_start', '从栈上的 auxv 取 AT_PHDR 0x40、AT_PHNUM 5、AT_ENTRY 0x5a8（exec 填的）。'),
        ('2', P, 'main_image', '扫描内存里的程序头，PT_DYNAMIC → .dynamic 在 0x1900；主程序 base = 0。'),
        ('3', G, 'parse_dynamic', '读 .dynamic：HASH 0x168、STRTAB 0x320、SYMTAB 0x1b8、JMPREL 0x380、PLTRELSZ 312、PLTREL RELA；nsyms = hash[1] = 15。'),
        ('4', G, 'load_libc', 'DT_NEEDED 0x4a → "libc.so"；open，读 ELF 头和 3 个程序头，mmap 0xb000 匿名内存 → 0x%x，pread 两个 LOAD 到 base + vaddr，再 parse_dynamic(libc)。' % LIBC_BASE),
        ('5', O, 'relocate(&libc)', '先修 libc 自己的 74 个 JUMP_SLOT：where = libc base + r_offset，value 也在 main、libc 里按名字查（如 write → 0x3fefff8410）。改的是 libc 的 .got.plt，.dynsym 本身不改。'),
        ('6', R, 'relocate(&main)', f'relocate_table(0x380, 312 B) 逐项处理；第 {pf_i + 1} 项 r_offset 0x{pf_off:x}，'
                                    f'r_info 0x{pf_info:x} → sym {pf_sym}、type 1026 JUMP_SLOT。'),
        ('7', R, 'resolve / lookup', f'.dynsym[{pf_sym}] 是 UND GLOBAL，st_name 0x{pf_name:x} → "printf"；lookup(main) 跳过 UND 未命中，'
                                     f'lookup(libc) 找到 [{pf_lidx}] value 0x{pf_lval:x}，加上 libc base。'),
        ('8', R, '*where = value', f'value = 0x{pf_rt:x} + addend 0，写进 GOT 槽 0x{pf_off:x}，覆盖初值 0x4b8；其余 12 槽同理，GOT[0..2] 不填。'),
        ('9', O, '运行时', f'ld-xv6 调 entry(argc, argv) 进入 main；bl {PF}@plt → adrp/ldr 读 GOT 0x{pf_off:x} → br x17 直接进 libc，不再经过 ld.so。'),
    ]
    s.rect(20, y, X3 - 40, 28 + len(steps) * 19 + 10, fill='#fff', stroke='#bbb', rx=8)
    s.text(36, y + 22, f'ld-xv6.so 处理 {PF} 动态加载项的步骤（user/ldso.c）', size=13.5, weight='bold', fill='#111')
    for i, (n, col, fn, t) in enumerate(steps):
        yy = y + 46 + i * 19
        num(s, 46, yy - 4, n, col)
        s.text(62, yy, fn, size=11.2, mono=fn[:1].isascii(), weight='bold', fill=col)
        s.text(180, yy, t, size=10.4, fill='#222')
    os.makedirs(OUT, exist_ok=True)
    out_ = os.path.join(OUT, 'ls-ldso-printf.svg')
    s.save(out_, max(y + 28 + len(steps) * 19 + 24, y3 + 10))
    t_ = open(out_).read().replace('<svg ', '<svg xml:space="preserve" ', 1)
    open(out_, 'w').write(t_)


if __name__ == '__main__':
    main()
