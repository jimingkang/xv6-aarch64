#!/usr/bin/env python3
"""xv6 VPU stage-1 (step 1): a bootcode.bin that replaces the firmware's.

The BCM2837 Boot ROM loads bootcode.bin from the SD card's first FAT
partition into the 128 KiB L2 cache and starts VPU core 0 at offset 0x200
(the first 0x200 bytes are not executed).  Nothing else is set up: the VPU
runs from the 19.2 MHz crystal and SDRAM is not initialised yet.

This step proves the toolchain and the serial line:
  1. park any VPU core other than core 0;
  2. route GPIO14/15 to the PL011 UART (ALT0), pulls disabled;
  3. give the PL011 its own clock: CM_UART from the 19.2 MHz crystal / 6.4
     = 3 MHz, IBRD=1 FBRD=40 -> 115384 baud.  This is what rpi-open-firmware
     does, and it does not depend on the VPU clock the Boot ROM left behind
     (the first version used the mini UART, which runs from the VPU clock,
     and printed only '?' on a real Pi 3: the VPU is not at 19.2 MHz then);
  4. print a banner, the VPU `version` register, the PM reset status and the
     VPU clock-manager registers (to learn what the Boot ROM set up);
  5. echo characters typed on the serial console, forever.
"""
import sys
import os; sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from vpuasm import Asm

GPFSEL1, GPPUD, GPPUDCLK0 = 0x7e200004, 0x7e200094, 0x7e200098
UART_DR, UART_FR = 0x7e201000, 0x7e201018
UART_IBRD, UART_FBRD, UART_LCRH = 0x7e201024, 0x7e201028, 0x7e20102c
UART_CR, UART_ICR = 0x7e201030, 0x7e201044
FR_RXFE, FR_TXFF = 0x10, 0x20
CM_PASSWORD = 0x5a000000
CM_VPUCTL, CM_VPUDIV = 0x7e101008, 0x7e10100c
CM_UARTCTL, CM_UARTDIV = 0x7e1010f0, 0x7e1010f4
CM_SRC_OSC, CM_FRAC, CM_ENAB = 1, 0x200, 0x10
PM_RSTS = 0x7e100020

a = Asm(0x80000000)
a.fill(0x200)

def store(addr, value):          # *(addr) = value, uses r0/r1
    a.mov(1, addr); a.mov(0, value); a.st(0, 1)

def delay(n, tag):               # ~n loop iterations, uses r0
    a.mov(0, 0); a.label(tag); a.nop(); a.opi('add', 0, 1)
    a.opi('cmp', 0, n); a.b('ne', tag)

def tx_wait_store(reg, tag):     # send low byte of `reg`, uses r1/r2
    a.label(tag)
    a.mov(1, UART_FR); a.ld(2, 1); a.opi('and', 2, FR_TXFF); a.opi('cmp', 2, 0)
    a.b('ne', tag)               # wait while the TX FIFO is full
    a.mov(1, UART_DR); a.st(reg, 1)

# --- entry: core 0 only ---------------------------------------------------
a.label('start')
a.version(0)
a.opi('btest', 0, 16)            # same test the official bootcode.bin uses
a.b('ne', 'park', short=False)
a.op('mov', 7, 0)                # keep version for printing

# --- GPIO14/15 -> ALT0 (PL011 TXD0/RXD0) ---------------------------------
a.mov(1, GPFSEL1); a.ld(0, 1)
a.opi('and', 0, ~(0x3f << 12))
a.opi('or', 0, (4 << 12) | (4 << 15))
a.st(0, 1)
store(UART_CR, 0)
store(GPPUD, 0); delay(150, 'd1')
store(GPPUDCLK0, (1 << 14) | (1 << 15)); delay(150, 'd2')
store(GPPUDCLK0, 0)

# --- PL011 115200 8N1 on its own 3 MHz clock (rpi-open-firmware uart_init) --
store(CM_UARTDIV, CM_PASSWORD | 0x6666)          # 19.2 MHz / 6.4 = 3 MHz
store(CM_UARTCTL, CM_PASSWORD | CM_SRC_OSC | CM_FRAC | CM_ENAB)
store(UART_ICR, 0x7ff)
store(UART_IBRD, 1)                              # 3e6 / (16 * 1.625) = 115384
store(UART_FBRD, 40)
store(UART_LCRH, 0x70)                           # 8N1, FIFOs on
store(UART_CR, 0x301)                            # UARTEN | TXE | RXE

# --- report -----------------------------------------------------------------
a.lea(6, 'banner'); a.bl('puts')
a.lea(6, 'msg_ver'); a.bl('puts')
a.op('mov', 0, 7); a.bl('puthex')
a.lea(6, 'msg_rsts'); a.bl('puts')
a.mov(1, PM_RSTS); a.ld(0, 1); a.bl('puthex')
a.lea(6, 'msg_vpuctl'); a.bl('puts')
a.mov(1, CM_VPUCTL); a.ld(0, 1); a.bl('puthex')
a.lea(6, 'msg_vpudiv'); a.bl('puts')
a.mov(1, CM_VPUDIV); a.ld(0, 1); a.bl('puthex')
a.lea(6, 'msg_echo'); a.bl('puts')

# --- echo loop --------------------------------------------------------------
a.label('echo')
a.mov(1, UART_FR); a.ld(2, 1); a.opi('and', 2, FR_RXFE); a.opi('cmp', 2, 0)
a.b('ne', 'echo')                # wait while the RX FIFO is empty
a.mov(1, UART_DR); a.ld(3, 1)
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

a.label('banner');   a.string('\r\n\r\nxv6 VPU stage-1: hello from VideoCore IV (PL011, no SDRAM yet)\r\n')
a.label('msg_ver');  a.string('  VPU version = 0x')
a.label('msg_rsts'); a.string('\r\n  PM_RSTS     = 0x')
a.label('msg_vpuctl'); a.string('\r\n  CM_VPUCTL   = 0x')
a.label('msg_vpudiv'); a.string('\r\n  CM_VPUDIV   = 0x')
a.label('msg_echo'); a.string('\r\n  echo mode: type on the console\r\n')

img = a.assemble()
out = sys.argv[1] if len(sys.argv) > 1 else 'bootcode.bin'
open(out, 'wb').write(img)
print(f'{out}: {len(img)} bytes, entry 0x80000200, labels:',
      {k: hex(v) for k, v in a.labels.items() if not k.startswith(('d', 'hex_', 'puts_', 'echo_'))})
