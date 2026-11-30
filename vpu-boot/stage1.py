#!/usr/bin/env python3
"""xv6 VPU stage-1 (step 1): a bootcode.bin that replaces the firmware's.

The BCM2837 Boot ROM loads bootcode.bin from the SD card's first FAT
partition into the 128 KiB L2 cache and starts VPU core 0 at offset 0x200
(the first 0x200 bytes are not executed).  Nothing else is set up: the VPU
runs from the 19.2 MHz crystal and SDRAM is not initialised yet.

This step proves the toolchain and the serial line:
  1. park any VPU core other than core 0;
  2. route GPIO14/15 to the mini UART (ALT5), pulls disabled;
  3. 115200 8N1 from the 19.2 MHz clock (AUX_MU_BAUD = 20, 114286 baud, -0.8%);
  4. print a banner, the VPU `version` register and the PM reset status;
  5. echo characters typed on the serial console, forever.
"""
import sys
import os; sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from vpuasm import Asm

GPFSEL1, GPPUD, GPPUDCLK0 = 0x7e200004, 0x7e200094, 0x7e200098
AUX_ENABLES = 0x7e215004
MU_IO, MU_IER, MU_IIR, MU_LCR = 0x7e215040, 0x7e215044, 0x7e215048, 0x7e21504c
MU_MCR, MU_LSR, MU_CNTL, MU_BAUD = 0x7e215050, 0x7e215054, 0x7e215060, 0x7e215068
PM_RSTS = 0x7e100020
CLOCK, BAUD = 19200000, 115200

a = Asm(0x80000000)
a.fill(0x200)

def store(addr, value):          # *(addr) = value, uses r0/r1
    a.mov(1, addr); a.mov(0, value); a.st(0, 1)

def delay(n, tag):               # ~n loop iterations, uses r0
    a.mov(0, 0); a.label(tag); a.nop(); a.opi('add', 0, 1)
    a.opi('cmp', 0, n); a.b('ne', tag)

def tx_wait_store(reg, tag):     # send low byte of `reg`, uses r1/r2
    a.label(tag)
    a.mov(1, MU_LSR); a.ld(2, 1); a.opi('and', 2, 0x20); a.opi('cmp', 2, 0)
    a.b('eq', tag)
    a.mov(1, MU_IO); a.st(reg, 1)

# --- entry: core 0 only ---------------------------------------------------
a.label('start')
a.version(0)
a.opi('btest', 0, 16)            # same test the official bootcode.bin uses
a.b('ne', 'park', short=False)
a.op('mov', 7, 0)                # keep version for printing

# --- GPIO14/15 -> ALT5 (mini UART TXD1/RXD1) ------------------------------
a.mov(1, GPFSEL1); a.ld(0, 1)
a.opi('and', 0, ~(0x3f << 12))
a.opi('or', 0, (2 << 12) | (2 << 15))
a.st(0, 1)
store(GPPUD, 0); delay(150, 'd1')
store(GPPUDCLK0, (1 << 14) | (1 << 15)); delay(150, 'd2')
store(GPPUDCLK0, 0)

# --- mini UART 115200 8N1 -------------------------------------------------
store(AUX_ENABLES, 1)
store(MU_IER, 0)
store(MU_CNTL, 0)
store(MU_LCR, 3)
store(MU_MCR, 0)
store(MU_IIR, 0xc6)
store(MU_BAUD, round(CLOCK / (8 * BAUD)) - 1)   # 20 -> 114286 baud, -0.8%
store(MU_CNTL, 3)                # TX and RX on

# --- report -----------------------------------------------------------------
a.lea(6, 'banner'); a.bl('puts')
a.lea(6, 'msg_ver'); a.bl('puts')
a.op('mov', 0, 7); a.bl('puthex')
a.lea(6, 'msg_rsts'); a.bl('puts')
a.mov(1, PM_RSTS); a.ld(0, 1); a.bl('puthex')
a.lea(6, 'msg_echo'); a.bl('puts')

# --- echo loop --------------------------------------------------------------
a.label('echo')
a.mov(1, MU_LSR); a.ld(2, 1); a.opi('and', 2, 1); a.opi('cmp', 2, 0)
a.b('eq', 'echo')
a.mov(1, MU_IO); a.ld(3, 1)
tx_wait_store(3, 'echo_tx')
a.b('al', 'echo', short=False)

a.label('park')
a.nop()
a.b('al', 'park')

# --- puts(r6): NUL-terminated string; clobbers r1-r3, r6 ---------------------
a.label('puts')
a.ld(3, 6, 'b')
a.opi('cmp', 3, 0)
a.b('eq', 'puts_done')
tx_wait_store(3, 'puts_tx')
a.opi('add', 6, 1)
a.b('al', 'puts')
a.label('puts_done')
a.ret()

# --- puthex(r0): 8 hex digits; clobbers r0-r4 ------------------------------
a.label('puthex')
a.mov(4, 8)
a.label('hex_loop')
a.op('mov', 3, 0)
a.opi('lsr', 3, 28)
a.opi('shl', 0, 4)
a.opi('cmp', 3, 10)
a.b('lt', 'hex_digit')
a.opi('add', 3, 7)
a.label('hex_digit')
a.opi('add', 3, 0x30)
tx_wait_store(3, 'hex_tx')
a.opi('sub', 4, 1)
a.b('ne', 'hex_loop', short=False)
a.ret()

a.label('banner');   a.string('\r\n\r\nxv6 VPU stage-1: hello from VideoCore IV (19.2 MHz, no SDRAM yet)\r\n')
a.label('msg_ver');  a.string('  VPU version = 0x')
a.label('msg_rsts'); a.string('\r\n  PM_RSTS     = 0x')
a.label('msg_echo'); a.string('\r\n  echo mode: type on the console\r\n')

img = a.assemble()
out = sys.argv[1] if len(sys.argv) > 1 else 'bootcode.bin'
open(out, 'wb').write(img)
print(f'{out}: {len(img)} bytes, entry 0x80000200, labels:',
      {k: hex(v) for k, v in a.labels.items() if not k.startswith(('d', 'hex_', 'puts_', 'echo_'))})
