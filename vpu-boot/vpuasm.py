#!/usr/bin/env python3
"""Tiny two-pass VideoCore IV VPU assembler for the subset used by stage-1.

Encodings follow hermanhermitage/videocoreiv videocoreiv.arch, and every
form below was checked against the official bootcode.bin disassembly:
  16-bit  op rd,#u5  011q qqqu uuuu dddd     op rd,rs  010p pppp ssss dddd
          ld/st      0000 1ww L ssss dddd    bcc       0001 1ccc cooo oooo
          b rd       0000 0000 010d dddd     version   0000 0000 111d dddd
  32-bit  bcc        1001 cccc 0ooo oooo | o16        (o: 23-bit halfwords)
          bl         1001 oooo 1ooo oooo | o16        (o: 27-bit halfwords)
  48-bit  op rd,#i32 1110 10pp pppd dddd | imm32
          lea        1110 0101 000d dddd | imm32      (rd = pc + imm)
Byte order: each 16-bit halfword little endian; the 48-bit immediate is a
little-endian 32-bit word after the opcode halfword.
"""
import os, struct, sys

def _where():
    """Where the instruction being emitted comes from: the Python frames
    outside this file, innermost first, as (file, line, function), at most 4."""
    f = sys._getframe(2); here = os.path.abspath(__file__); chain = []
    while f is not None and os.path.abspath(f.f_code.co_filename) == here:
        f = f.f_back
    while f is not None and len(chain) < 4:
        name = f.f_code.co_name
        slf = f.f_locals.get('self')
        if slf is not None and name != '<module>':
            name = type(slf).__name__ + '.' + name
        chain.append((os.path.basename(f.f_code.co_filename), f.f_lineno, name))
        f = f.f_back
    return chain

_OPS = {'mov':'{d} = {s}', 'add':'{d} += {s}', 'sub':'{d} -= {s}', 'mul':'{d} *= {s}',
        'and':'{d} &= {s}', 'or':'{d} |= {s}', 'eor':'{d} ^= {s}', 'bic':'{d} &= ~{s}',
        'not':'{d} = ~{s}', 'lsr':'{d} >>= {s}', 'asr':'{d} >>= {s} (signed)',
        'shl':'{d} <<= {s}', 'ror':'{d} = ror({d}, {s})', 'rsub':'{d} = {s} - {d}',
        'cmp':'flags = {d} - {s}', 'cmn':'flags = {d} + {s}',
        'btest':'Z = !({d} & (1 << {s}))', 'bitset':'{d} |= 1 << {s}',
        'bitclear':'{d} &= ~(1 << {s})', 'bitflip':'{d} ^= 1 << {s}',
        'bmask':'{d} &= (1 << {s}) - 1', 'max':'{d} = max({d}, {s})', 'min':'{d} = min({d}, {s})'}
_W = {'': '32', 'h': 'u16', 'b': 'u8', 'sh': 's16'}
_CONDS = {'eq':'Z', 'ne':'!Z', 'lo':'C (unsigned <)', 'hs':'!C (unsigned >=)', 'mi':'N', 'pl':'!N',
          'hi':'unsigned >', 'ls':'unsigned <=', 'ge':'signed >=', 'lt':'signed <',
          'gt':'signed >', 'le':'signed <=', 'al':'always'}

Q = {'mov':0,'add':1,'mul':2,'sub':3,'not':4,'cmp':5,'btest':6,'bmask':7,
     'bitset':8,'bitclear':9,'bitflip':10,'lsr':13,'shl':14,'asr':15}
P = {'mov':0,'cmn':1,'add':2,'bic':3,'mul':4,'eor':5,'sub':6,'and':7,'not':8,
     'ror':9,'cmp':10,'rsub':11,'btest':12,'or':13,'bmask':14,'max':15,
     'bitset':16,'min':17,'bitclear':18,'bitflip':20,'lsr':26,'shl':28,'asr':30}
C = {'eq':0,'ne':1,'lo':2,'hs':3,'mi':4,'pl':5,'vs':6,'vc':7,'hi':8,'ls':9,
     'ge':10,'lt':11,'gt':12,'le':13,'al':14}
W = {'':0,'h':1,'b':2,'sh':3}

class Asm:
    def __init__(self, base):
        self.base = base; self.items = []; self.labels = {}
    # --- emitters (record length, resolve later) ---
    def label(self, name): self.items.append(('label', name))
    def _i(self, size, fn, sem='', kind='code'):
        self.items.append(('ins', size, fn, (kind, sem, _where())))
    def op(self, name, rd, rs):            # rd = rd op rs (r0-r15)
        assert rd < 16 and rs < 16
        sem = _OPS[name].format(d='r%d' % rd, s='r%d' % rs)
        self._i(2, sem=sem, fn= lambda pc: struct.pack('<H', 0x4000 | P[name] << 8 | rs << 4 | rd))
    def opi(self, name, rd, imm):          # rd = rd op imm
        sem = _OPS[name].format(d='r%d' % rd, s=str(imm) if 0 <= imm <= 9 else '0x%x' % (imm & 0xffffffff))
        if name in Q and 0 <= imm < 32 and rd < 16:
            self._i(2, sem=sem, fn=lambda pc: struct.pack('<H', 0x6000 | Q[name] << 9 | imm << 4 | rd))
        else:
            self._i(6, sem=sem, fn=lambda pc: struct.pack('<HI', 0xe800 | P[name] << 5 | rd, imm & 0xffffffff))
    def mov(self, rd, imm): self._i(6, sem='r%d = 0x%x' % (rd, imm & 0xffffffff), fn=lambda pc: struct.pack('<HI', 0xe800 | rd, imm & 0xffffffff))
    def ld(self, rd, rs, w=''): self._i(2, sem='r%d = *(%s *)r%d' % (rd, _W[w], rs), fn=lambda pc: struct.pack('<H', 0x0800 | W[w] << 9 | rs << 4 | rd))
    def st(self, rd, rs, w=''): self._i(2, sem='*(%s *)r%d = r%d' % (_W[w], rs, rd), fn=lambda pc: struct.pack('<H', 0x0900 | W[w] << 9 | rs << 4 | rd))
    def version(self, rd): self._i(2, sem='r%d = core id/version' % rd, fn=lambda pc: struct.pack('<H', 0x00e0 | rd))
    def nop(self): self._i(2, sem='(delay)', fn=lambda pc: struct.pack('<H', 0x0001))
    def ret(self): self._i(2, sem='return (pc = lr)', fn=lambda pc: struct.pack('<H', 0x0040 | 26))   # b lr
    def lea(self, rd, label):
        self._i(6, sem='r%d = &%s' % (rd, label), fn=lambda pc: struct.pack('<HI', 0xe500 | rd, (self.labels[label] - pc) & 0xffffffff))
    def b(self, cond, label, short=True):
        sem = ('goto %s' if cond == 'al' else 'if (%s) goto %%s' % _CONDS[cond]) % label
        if short:
            def f(pc):
                o = (self.labels[label] - pc) // 2
                assert -64 <= o < 64, (label, o)
                return struct.pack('<H', 0x1800 | C[cond] << 7 | (o & 0x7f))
            self._i(2, f, sem)
        else:
            def f(pc):
                o = (self.labels[label] - pc) // 2
                assert -(1 << 22) <= o < (1 << 22)
                o &= (1 << 23) - 1
                return struct.pack('<HH', 0x9000 | C[cond] << 8 | (o >> 16), o & 0xffff)
            self._i(4, f, sem)
    def bl(self, label):
        def f(pc):
            o = ((self.labels[label] - pc) // 2) & ((1 << 27) - 1)
            return struct.pack('<HH', 0x9080 | (o >> 23) << 8 | ((o >> 16) & 0x7f), o & 0xffff)
        self._i(4, f, 'call %s (lr = return address)' % label)
    def string(self, s):
        data = s.encode() + b'\0'; self._i(len(data), lambda pc: data, repr(s), 'str')
    def align(self, n):
        self.items.append(('align', n))
    def word(self, v, note=''):
        self._i(4, lambda pc: struct.pack('<I', v), '0x%08x' % (v & 0xffffffff) + ('   | ' + note if note else ''), 'word')
    def fill(self, n, byte=0): self._i(n, lambda pc: bytes([byte]) * n, '%d x 0x%02x' % (n, byte), 'fill')
    # --- two passes ---
    def assemble(self):
        pc = self.base
        for it in self.items:
            if it[0] == 'label': self.labels[it[1]] = pc
            elif it[0] == 'align': pc = (pc + it[1] - 1) // it[1] * it[1]
            else: pc += it[1]
        out = bytearray(); pc = self.base; self.listing = []
        for it in self.items:
            if it[0] == 'label': self.listing.append((pc, 'label', it[1]))
            if it[0] == 'align':
                pad = (pc + it[1] - 1) // it[1] * it[1] - pc
                out += b'\0' * pad; pc += pad
            elif it[0] == 'ins':
                b = it[2](pc); assert len(b) == it[1]
                self.listing.append((pc, 'ins', it[1], it[3])); out += b; pc += it[1]
        return bytes(out)
