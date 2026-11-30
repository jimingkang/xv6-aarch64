#!/usr/bin/env python3
"""Table-driven VideoCore IV VPU disassembler driven by hermanhermitage's videocoreiv.arch."""
import re, sys
def parse_arch(path):
    tables, signed, pats = {}, set(), []
    order = [1,0]
    src = open(path).read()
    for line in src.splitlines():
        s = line.strip()
        if not s or s.startswith('#'): continue
        m = re.match(r'\(set-byte-order ([\d ]+)\)', s)
        if m: order = [int(x) for x in m.group(1).split()]; continue
        m = re.match(r'\(define-signed (\w)\)', s)
        if m: signed.add(m.group(1)); continue
        m = re.match(r'\(define-table (\w) \[(.*)\]?\)?', s)
        if m:
            tables[m.group(1)] = re.findall(r'"([^"]*)"', m.group(2)); continue
        m = re.match(r'^([01\-?!a-zA-Z ]+?)\s+"(.*?)"', s)
        if m:
            bits = m.group(1).replace(' ', '')
            if len(bits) % 16: continue
            pats.append((bits, m.group(2), list(order)))
    return tables, signed, pats
def match(bits, word):
    f = {}
    for b, w in zip(bits, word):
        if b in '01':
            if b != w: return None
        elif b in '-?!': pass
        else: f[b] = f.get(b, '') + w
    return f
FMT = re.compile(r'%(0?\d*)([sidx])\{([^}]*)\}')
def render(fmt, f, tables, signed, pc):
    env = {}
    for k, v in f.items():
        n = int(v, 2)
        if k in signed and v[0] == '1': n -= 1 << len(v)
        env[k] = n
    def ev(e):
        e = e.replace('$', '__pc')
        return eval(e, {'__builtins__': {}}, dict(env, __pc=pc))
    def rep(m):
        w, t, e = m.groups()
        try:
            if t == 's':
                tab = tables.get(e.strip())
                if tab is not None:
                    i = env[e.strip()]; return tab[i] if i < len(tab) else '?'
                return str(ev(e))
            v = ev(e)
            if t == 'x': return format(v & 0xffffffff, (w or '') + 'x')
            return str(v)
        except Exception:
            return '<' + e + '>'
    return FMT.sub(rep, fmt).lstrip('; ').strip()
def length_of(h0):
    if h0 & 0x8000 == 0: return 2
    if h0 & 0xf000 in (0x8000,0x9000,0xa000,0xb000,0xc000,0xd000): return 4
    if h0 & 0xf000 == 0xe000: return 6
    if h0 & 0xf800 == 0xf000: return 6
    return 10
def decode(data, off, base, ctx):
    """One instruction at data[off]: returns (length, text)."""
    tables, signed, bypat = ctx
    h0 = data[off] | data[off+1] << 8
    L = length_of(h0)
    chunk = data[off:off+L]
    if len(chunk) != L: return 2, '.half 0x%04x ; ???' % h0
    for bits, fmt, order in bypat.get(L, []):
        word = ''.join(format(chunk[i], '08b') for i in order[:L])
        f = match(bits, word)
        if f is not None: return L, render(fmt, f, tables, signed, base + off)
    return L, '.half 0x%04x ; ???' % h0
def load(arch):
    tables, signed, pats = parse_arch(arch)
    bypat = {}
    for p in pats: bypat.setdefault(len(p[0]) // 8, []).append(p)
    return tables, signed, bypat
def main():
    arch, binf, base = sys.argv[1], sys.argv[2], int(sys.argv[3], 0)
    start = int(sys.argv[4], 0) if len(sys.argv) > 4 else 0
    count = int(sys.argv[5], 0) if len(sys.argv) > 5 else 1 << 30
    tables, signed, pats = parse_arch(arch)
    bypat = {}
    for p in pats: bypat.setdefault(len(p[0]) // 8, []).append(p)
    data = open(binf, 'rb').read()
    off = start; n = 0
    while off + 2 <= len(data) and n < count:
        h0 = data[off] | data[off+1] << 8
        L = length_of(h0)
        chunk = data[off:off+L]
        text = '.half 0x%04x ; ???' % h0
        if len(chunk) == L:
            for bits, fmt, order in bypat.get(L, []):
                word = ''.join(format(chunk[i], '08b') for i in order[:L])
                f = match(bits, word)
                if f is not None:
                    text = render(fmt, f, tables, signed, base + off); break
        else: L = 2
        print('%08x: %-22s %s' % (base + off, chunk.hex(' '), text))
        off += L; n += 1
if __name__ == '__main__':
    main()
