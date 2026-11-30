#!/usr/bin/env python3
"""bootcode.lst: the disassembly of bootcode.bin explained line by line.

  python3 -I vpulist.py videocoreiv.arch bootcode.bin bootcode.map.json > bootcode.lst

For every instruction it prints the address, the bytes, the disassembly by
vc4dis.py (so the listing still checks every encoding), what the instruction
does in C-like pseudo code, and above each group of instructions the Python
line (with its comment block) that emitted them.  Register addresses and
labels are replaced by their names (CM_PLLH, GPFSEL4, AVAR.A_EXP, fat_find...).
"""
import json, os, re, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import vc4dis

arch, binf, mapf = sys.argv[1:4]
here = os.path.dirname(os.path.abspath(__file__))     # the .py sources
data = open(binf, 'rb').read()
m = json.load(open(mapf))
base = m['base']
names = {int(k, 16): v for k, v in m['symbols'].items()}
for k, v in m['labels'].items(): names.setdefault(v, k)
ctx = vc4dis.load(arch)
HEX = re.compile(r'#?0x([0-9a-fA-F]{6,8})\b')
def sym(text):
    def rep(mo):
        v = int(mo.group(1), 16)
        return names[v] if v in names else mo.group(0)
    return HEX.sub(rep, text)

# CM_*, A2W_*, PM_* writes carry the password 0x5a in the top byte
PASSWD = re.compile(r'\b0x5a([0-9a-f]{6})\b')
srcs = {}
def lines(f):
    if f not in srcs:
        try: srcs[f] = open(os.path.join(here, f)).read().splitlines()
        except OSError: srcs[f] = []
    return srcs[f]
def block(f, n):
    """The source line n (1-based) and the comment lines right above it."""
    L = lines(f)
    if not 0 < n <= len(L): return []
    out = [L[n - 1].strip()]; i = n - 2
    while i >= 0 and L[i].strip().startswith('#') and len(out) < 8:
        out.insert(0, L[i].strip()); i -= 1
    return out

print(__doc__.split('\n\n')[0].replace('bootcode.lst', os.path.basename(binf) + ' listing'))
print('; address   bytes                 disassembly                      | meaning')
# Small emit helpers: the listing explains the line that called them.
HELPERS = {'store', 'delay', 'wait_bit', 'tx', 'ARM.w', 'DRAM.w', 'Display.w', 'DRAM.rmw', 'DRAM.rd', 'SD.rd', 'SD.wr',
           'ARM.save', 'DRAM.save', 'SD.save', 'ARM.ldv', 'SD.ldv', 'SD.t0', 'SD.udelay'}
last = None
for it in m['items']:
    pc = it[0]
    if it[1] == 'label':
        print('\n%s:' % it[2]); last = None; continue
    size, (kind, sem, chain) = it[2], it[3]
    chain = [tuple(c) for c in chain] or [('?', 0, '?')]
    k = 0
    while k + 1 < len(chain) and chain[k][2] in HELPERS: k += 1
    f, n, fn = chain[k]
    key = chain[k]
    if key != last:
        up = chain[k + 1] if k + 1 < len(chain) else None
        print('\n    ; ---- %s:%d  %s%s' % (f, n, fn, ('   <- %s:%d %s' % up) if up else ''))
        for s in block(f, n): print('    ;      ' + s)
        if k:
            print('    ;      (via %s)' % chain[0][2])
        last = key
    off = pc - base
    if kind != 'code':
        if kind == 'str':
            dis = '.asciz %s' % sem
        elif kind == 'word':
            dis = '.word %s' % sym(sem)
        else:
            dis = '.fill %s' % sem
        print('%08x:  %-21s %s' % (pc, data[off:off + min(size, 6)].hex(' ') + (' ..' if size > 6 else ''), dis))
        continue
    L, text = vc4dis.decode(data, off, base, ctx)
    assert L == size, (hex(pc), L, size)
    sem = PASSWD.sub(lambda mo: 'PASSWD | 0x%x' % int(mo.group(1), 16), sym(sem))
    print('%08x:  %-21s %-32s | %s' % (pc, data[off:off + L].hex(' '), sym(text), sem))
