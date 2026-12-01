#!/usr/bin/env python3
"""xv6 VPU stage-1 (step 1): a bootcode.bin that replaces the firmware's.

The BCM2837 Boot ROM loads bootcode.bin from the SD card's first FAT
partition into the 128 KiB L2 cache and starts VPU core 0 at offset 0x200
(the first 0x200 bytes are not executed).  SDRAM is not initialised yet,
and the VPU clock is whatever the Boot ROM chose.

Hardware history of this step on a Pi 3:
  v1  mini UART, assuming the VPU runs at 19.2 MHz  -> only '?' (wrong baud)
  v2  PL011 on its own CM_UART clock                 -> no output at all
  v3  (this) first put the VPU itself on the 19.2 MHz crystal through
      CM_VPUCTL/CM_VPUDIV, then use the mini UART again, whose wiring v1
      already proved.  Baud is now deterministic: 19.2 MHz/(8*(20+1)) =
      114286 (-0.8%).  The Boot ROM's CM_VPUCTL/DIV are saved before the
      switch and printed, so we learn what it had set up.
  sweep/v3 -> one character repeated forever.  Cause: puthex ended its loop
      with `sub r4,1; bne`, but VPU ALU ops do not set the flags, so bne
      saw the flags of an earlier cmp and puthex printed '0' forever (the
      baud also never moved).  v4 adds `cmp r4,0` before the branch.
`python3 stage1.py out.bin pl011` still builds the PL011 variant, now with
the clock-manager sequence done properly (disable, wait !BUSY, program).

Steps: park VPU cores other than core 0; VPU clock -> crystal; UART on
GPIO14/15; print banner, VPU version, PM_RSTS, Boot ROM CM_VPUCTL/DIV;
echo characters typed on the console forever.
"""
import sys
import os; sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from vpuasm import Asm
from sdvpu import SD
import sdvpu
from sdram_vpu import DRAM
from arm_vpu import ARM
from display_vpu import Display
from mbox_vpu import MBOX
import sdram_vpu

OUT = sys.argv[1] if len(sys.argv) > 1 else 'bootcode.bin'
UART = sys.argv[2] if len(sys.argv) > 2 else 'mini'
DISPLAY = os.environ.get('VPU_DISPLAY', '1') != '0'   # make DISPLAY=0: no HDMI init
assert UART in ('mini', 'pl011', 'sweep', 'probe')
SWEEP = UART == 'sweep'
PROBE = UART == 'probe'
if PROBE:
    UART = 'mini'
if SWEEP:
    UART = 'mini'

GPFSEL1, GPPUD, GPPUDCLK0 = 0x7e200004, 0x7e200094, 0x7e200098
CM_PASSWORD = 0x5a000000
CM_VPUCTL, CM_VPUDIV = 0x7e101008, 0x7e10100c
CM_UARTCTL, CM_UARTDIV = 0x7e1010f0, 0x7e1010f4
CM_SRC_OSC, CM_ENAB, CM_GATE, CM_BUSY, CM_FRAC = 1, 0x10, 0x40, 0x80, 0x200
PM_RSTS = 0x7e100020
# mini UART (AUX), clocked by the VPU clock
AUX_ENABLES = 0x7e215004
MU_IO, MU_IER, MU_IIR, MU_LCR = 0x7e215040, 0x7e215044, 0x7e215048, 0x7e21504c
MU_MCR, MU_LSR, MU_CNTL, MU_BAUD = 0x7e215050, 0x7e215054, 0x7e215060, 0x7e215068
# PL011, clocked by CM_UART
UART_DR, UART_FR = 0x7e201000, 0x7e201018
UART_IBRD, UART_FBRD, UART_LCRH = 0x7e201024, 0x7e201028, 0x7e20102c
UART_CR, UART_ICR = 0x7e201030, 0x7e201044
XTAL, BAUD = 19200000, 115200

if UART == 'mini':
    TX_STAT, TX_MASK, TX_READY_WHEN = MU_LSR, 0x20, 'set'     # TX empty
    RX_STAT, RX_MASK, RX_READY_WHEN = MU_LSR, 0x01, 'set'     # data ready
    DATA, ALT = MU_IO, 2                                      # ALT5
else:
    TX_STAT, TX_MASK, TX_READY_WHEN = UART_FR, 0x20, 'clear'  # TXFF
    RX_STAT, RX_MASK, RX_READY_WHEN = UART_FR, 0x10, 'clear'  # RXFE
    DATA, ALT = UART_DR, 4                                    # ALT0

a = Asm(0x80000000)
a.fill(0x200)

def store(addr, value):          # *(addr) = value, uses r0/r1
    a.mov(1, addr); a.mov(0, value); a.st(0, 1)

def delay(n, tag):               # ~n loop iterations, uses r0
    a.mov(0, 0); a.label(tag); a.nop(); a.opi('add', 0, 1)
    a.opi('cmp', 0, n); a.b('ne', tag)

def wait_bit(addr, mask, until, tag):   # poll *(addr) & mask; uses r1/r2
    a.label(tag)
    a.mov(1, addr); a.ld(2, 1); a.opi('and', 2, mask); a.opi('cmp', 2, 0)
    a.b('eq' if until == 'set' else 'ne', tag)

ST_CLO, GPSET0, GPCLR0 = 0x7e003004, 0x7e20001c, 0x7e200028
BIT_Q8 = round(1e6 / BAUD * 256)     # one bit in 1/256 us (2222 at 115200)

def tx(reg, tag):                # send low byte of `reg`, uses r1/r2 (+r11-r14 in probe)
    if PROBE:
        bitbang(reg, tag); return
    wait_bit(TX_STAT, TX_MASK, TX_READY_WHEN, tag)
    a.mov(1, DATA); a.st(reg, 1)

def bitbang(reg, tag):
    # 8N1 on GPIO14 (output).  Bit edges are scheduled on absolute system-
    # timer times t0 + i*8.68 us, so the VPU clock does not matter.
    a.op('mov', 11, reg); a.opi('and', 11, 0xff); a.opi('shl', 11, 1)
    a.opi('or', 11, 0x200)                         # start 0, 8 data, stop 1
    a.mov(1, ST_CLO); a.ld(13, 1)                  # r13 = t0
    a.mov(12, 0); a.mov(14, 10)
    a.label(tag + '_bit')
    a.mov(1, GPCLR0)
    a.opi('btest', 11, 0)
    a.b('eq', tag + '_lvl')
    a.mov(1, GPSET0)
    a.label(tag + '_lvl')
    a.mov(2, 1 << 14); a.st(2, 1)
    a.opi('lsr', 11, 1)
    a.opi('add', 12, BIT_Q8)
    a.label(tag + '_wait')
    a.op('mov', 2, 12); a.opi('lsr', 2, 8); a.op('add', 2, 13)   # target
    a.mov(1, ST_CLO); a.ld(1, 1); a.op('sub', 1, 2)
    a.opi('cmp', 1, 0)
    a.b('lt', tag + '_wait')
    a.opi('sub', 14, 1)
    a.opi('cmp', 14, 0)
    a.b('ne', tag + '_bit', short=False)

# --- entry: core 0 only ---------------------------------------------------
a.label('start')
a.version(0)
a.opi('btest', 0, 16)            # same test the official bootcode.bin uses
a.b('ne', 'park', short=False)
a.op('mov', 7, 0)                # r7 = version

# --- save what the Boot ROM left in the VPU clock manager ------------------
a.mov(1, CM_VPUCTL); a.ld(8, 1)  # r8 = CM_VPUCTL
a.mov(1, CM_VPUDIV); a.ld(9, 1)  # r9 = CM_VPUDIV

# --- probe mode: measure, then report by bit-banging -----------------------
# r5  = system-timer us taken by 100000 delay-loop iterations
# r10 = us the mini UART needs for 16 bytes at MU_BAUD=100 (160 bits), so
#       vpu_clk = 8 * 101 * 160 / r10 MHz = 129280 / r10 MHz
if PROBE:
    a.mov(1, GPFSEL1); a.ld(0, 1)                  # GPIO14 -> output, high
    a.opi('and', 0, ~(7 << 12)); a.opi('or', 0, 1 << 12); a.st(0, 1)
    store(GPSET0, 1 << 14)
    store(AUX_ENABLES, 1); store(MU_IER, 0); store(MU_CNTL, 0)
    store(MU_LCR, 3); store(MU_MCR, 0); store(MU_IIR, 0xc6)
    store(MU_BAUD, 100); store(MU_CNTL, 2)         # TX only, pin not muxed
    a.label('probe')
    a.mov(1, ST_CLO); a.ld(15, 1)
    delay(100000, 'probe_loop')
    a.mov(1, ST_CLO); a.ld(5, 1); a.op('sub', 5, 15)
    wait_bit(MU_LSR, 0x40, 'set', 'probe_idle0')
    a.mov(1, ST_CLO); a.ld(15, 1)
    a.mov(4, 16)
    a.label('probe_byte')
    wait_bit(MU_LSR, 0x20, 'set', 'probe_room')
    store(MU_IO, 0x55)
    a.opi('sub', 4, 1); a.opi('cmp', 4, 0); a.b('ne', 'probe_byte')
    wait_bit(MU_LSR, 0x40, 'set', 'probe_idle1')
    a.mov(1, ST_CLO); a.ld(10, 1); a.op('sub', 10, 15)
    a.lea(6, 'msg_p1'); a.bl('puts')
    a.op('mov', 0, 5); a.bl('puthex')
    a.lea(6, 'msg_p2'); a.bl('puts')
    a.op('mov', 0, 10); a.bl('puthex')
    a.lea(6, 'msg_sweep2'); a.bl('puts')
    a.op('mov', 0, 8); a.bl('puthex')
    a.lea(6, 'msg_sweep3'); a.bl('puts')
    a.op('mov', 0, 9); a.bl('puthex')
    a.lea(6, 'msg_p3'); a.bl('puts')
    a.op('mov', 0, 7); a.bl('puthex')
    a.lea(6, 'msg_crlf'); a.bl('puts')
    a.mov(1, ST_CLO); a.ld(15, 1)                  # wait ~1 s, then again
    a.label('probe_sec')
    a.mov(1, ST_CLO); a.ld(1, 1); a.op('sub', 1, 15)
    a.mov(2, 1000000); a.op('cmp', 1, 2)
    a.b('lt', 'probe_sec')
    a.b('al', 'probe', short=False)

# --- VPU clock -> 19.2 MHz crystal, divider 1 ------------------------------
# Same register sequence rpi-open-firmware uses to move the VPU onto PLLC,
# with the oscillator as the source instead.
# probe showed the Boot ROM already runs the VPU on the crystal (CTL=0x241,
# DIV=0x1000), so the switch is off by default; VPU_TO_OSC=1 re-enables it.
if not SWEEP and os.environ.get('VPU_TO_OSC') == '1':
    store(CM_VPUCTL, CM_PASSWORD | CM_FRAC | CM_SRC_OSC | CM_GATE)
    store(CM_VPUDIV, CM_PASSWORD | (1 << 12))
    store(CM_VPUCTL, CM_PASSWORD | CM_SRC_OSC | CM_GATE)
    store(CM_VPUCTL, CM_PASSWORD | CM_SRC_OSC | CM_GATE | CM_ENAB)
    delay(1000, 'settle')

# --- GPIO14/15 -> UART ---------------------------------------------------------
a.mov(1, GPFSEL1); a.ld(0, 1)
a.opi('and', 0, ~(0x3f << 12))
a.opi('or', 0, (ALT << 12) | (ALT << 15))
a.st(0, 1)
store(GPPUD, 0); delay(150, 'd1')
store(GPPUDCLK0, (1 << 14) | (1 << 15)); delay(150, 'd2')
store(GPPUDCLK0, 0)

if UART == 'mini':
    store(AUX_ENABLES, 1)
    store(MU_IER, 0)
    store(MU_CNTL, 0)
    store(MU_LCR, 3)             # 8 bit
    store(MU_MCR, 0)
    store(MU_IIR, 0xc6)          # clear FIFOs
    store(MU_BAUD, round(XTAL / (8 * BAUD)) - 1)   # 20 -> 114286 baud
    store(MU_CNTL, 3)            # TX and RX on
else:
    store(UART_CR, 0)
    # CM_UART: disable, wait until not BUSY, then program DIV and source.
    store(CM_UARTCTL, CM_PASSWORD | CM_SRC_OSC)
    wait_bit(CM_UARTCTL, CM_BUSY, 'clear', 'cm_busy')
    store(CM_UARTDIV, CM_PASSWORD | 0x6666)        # 19.2 MHz / 6.4 = 3 MHz
    store(CM_UARTCTL, CM_PASSWORD | CM_SRC_OSC | CM_FRAC)
    store(CM_UARTCTL, CM_PASSWORD | CM_SRC_OSC | CM_FRAC | CM_ENAB)
    store(UART_ICR, 0x7ff)
    store(UART_IBRD, 1)          # 3e6 / (16 * 1.625) = 115384
    store(UART_FBRD, 40)
    store(UART_LCRH, 0x70)       # 8N1, FIFOs on
    store(UART_CR, 0x301)        # UARTEN | TXE | RXE

# --- sweep mode: find the real VPU clock -------------------------------------
# The mini UART baud is vpu_clk / (8 * (MU_BAUD + 1)).  Print one tagged line
# for every MU_BAUD value; with the terminal at 115200 only the lines whose
# value matches the real clock are readable, so
#     vpu_clk ~= 115200 * 8 * (MU_BAUD + 1).
# Consecutive values differ by < 3% from MU_BAUD 33 up, inside a UART's
# tolerance, so every clock from ~19 MHz to ~650 MHz shows at least one line.
SWEEP_LO, SWEEP_HI = 10, 700
if SWEEP:
    a.label('sweep')
    a.mov(10, SWEEP_LO)
    a.label('sweep_next')
    wait_bit(MU_LSR, 0x40, 'set', 'sweep_idle')   # let the last line drain
    a.mov(1, MU_BAUD); a.st(10, 1)
    delay(2000, 'sweep_settle')
    a.lea(6, 'msg_sweep'); a.bl('puts')
    a.op('mov', 0, 10); a.bl('puthex')
    a.lea(6, 'msg_sweep2'); a.bl('puts')
    a.op('mov', 0, 8); a.bl('puthex')
    a.lea(6, 'msg_sweep3'); a.bl('puts')
    a.op('mov', 0, 9); a.bl('puthex')
    a.lea(6, 'msg_crlf'); a.bl('puts')
    a.opi('add', 10, 1)
    a.opi('cmp', 10, SWEEP_HI)
    a.b('ne', 'sweep_next', short=False)
    a.b('al', 'sweep', short=False)

# --- SD card: SDHOST init, read MBR and partition 1's boot sector -----------
sd = SD(a, store)
KERNEL_LOAD = 0xc0080000         # ARM physical 0x80000 through the uncached alias
dram = DRAM(a, store, sd)
if not SWEEP and not PROBE:
    sd.run()
    dram.run()                   # SDRAM (GPLv2+ port of rpi-open-firmware)
    a.mov(1, sdvpu.VAR + 4 * sdvpu.V_STEP); a.ld(0, 1)
    a.mov(1, sdram_vpu.DVAR + 4 * sdram_vpu.D_STEP); a.ld(2, 1)
    a.op('or', 0, 2); a.opi('cmp', 0, 0); a.b('ne', 'no_load', short=False)
    sd.load_kernel(KERNEL_LOAD)
    a.label('no_load')

# --- report (repeated every second until a key arrives, so a terminal opened
# after power-on still sees it) ---------------------------------------------
a.label('report')
a.lea(6, 'banner'); a.bl('puts')
a.lea(6, 'msg_ver'); a.bl('puts')
a.op('mov', 0, 7); a.bl('puthex')
a.lea(6, 'msg_rsts'); a.bl('puts')
a.mov(1, PM_RSTS); a.ld(0, 1); a.bl('puthex')
a.lea(6, 'msg_vpuctl'); a.bl('puts')
a.op('mov', 0, 8); a.bl('puthex')
a.lea(6, 'msg_vpudiv'); a.bl('puts')
a.op('mov', 0, 9); a.bl('puthex')
SD_STRINGS = []
def say(text):                  # print a fixed string now (progress marks)
    lab = 'sdmsg_%d' % len(SD_STRINGS); SD_STRINGS.append((lab, text))
    a.lea(6, lab); a.bl('puts')


def puts_hex(text, addr):
    lab = 'sdmsg_%d' % len(SD_STRINGS); SD_STRINGS.append((lab, text))
    a.lea(6, lab); a.bl('puts')
    a.mov(1, addr); a.ld(0, 1); a.bl('puthex')
if not SWEEP and not PROBE:
    sd.report(puts_hex)
    dram.report(puts_hex)
    for text, idx in (('\r\n  load step=0x', sdvpu.V_LSTEP), (' bytes=0x', sdvpu.V_LBYTES),
                      (' word0@0xC0080000=0x', sdvpu.V_LW0)):
        puts_hex(text, sdvpu.VAR + 4 * idx)
    a.mov(1, sd_vars := __import__('sdvpu').VAR); a.ld(0, 1)
    a.opi('cmp', 0, 0); a.b('ne', 'no_fs', short=False)
    a.lea(6, 'msg_fs'); a.bl('puts')
    a.mov(6, __import__('sdvpu').BUF1 + 0x52); a.bl('puts')
    a.lea(6, 'msg_q'); a.bl('puts')
    a.label('no_fs')
    a.lea(6, 'msg_kn'); a.bl('puts')
    a.mov(6, __import__('sdvpu').TGT); a.bl('puts')
    a.lea(6, 'msg_q'); a.bl('puts')
a.lea(6, 'msg_echo'); a.bl('puts')
a.mov(1, ST_CLO); a.ld(15, 1)
a.label('report_wait')
a.mov(1, RX_STAT); a.ld(2, 1); a.opi('and', 2, RX_MASK); a.opi('cmp', 2, 0)
a.b('ne' if RX_READY_WHEN == 'set' else 'eq', 'key_got', short=False)
a.mov(1, ST_CLO); a.ld(1, 1); a.op('sub', 1, 15)
a.mov(2, 1000000); a.op('cmp', 1, 2)
a.b('lt', 'report_wait')
a.b('al', 'report', short=False)

# --- a key: boot the ARM if the kernel is in SDRAM, else echo ---------------
BOOT = not SWEEP and not PROBE and UART == 'mini'
arm = ARM(a, store, sd, dram)
a.label('key_got')
if BOOT:
    a.mov(1, DATA); a.ld(3, 1)                       # consume the key
    a.mov(1, sdvpu.VAR + 4 * sdvpu.V_LSTEP); a.ld(0, 1)
    a.opi('cmp', 0, 0); a.b('ne', 'echo', short=False)
    a.lea(6, 'msg_boot'); a.bl('puts')
    arm.wait_tx_idle()
    arm.pllc_250()
    arm.set_baud()
    a.lea(6, 'msg_boot2'); a.bl('puts')
    arm.power_image_usb()
    arm.power_grafx()
    arm.emmc_clock()
    arm.plld()                   # PLLD_PER 500 MHz: CAM1 and HSM clocks
    arm.plla()                   # PLLA CORE 375 MHz, as start.elf
    arm.wifi_power()
    if DISPLAY:
        Display(arm, say).init()
    arm.start()
    arm.report(puts_hex)
    a.lea(6, 'msg_boot3'); a.bl('puts')
    arm.wait_tx_idle()
    MBOX(a, store).serve()                           # UART is xv6's; answer the mailbox
else:
    a.b('al', 'echo_got', short=False)

# --- echo loop --------------------------------------------------------------
a.label('echo')
wait_bit(RX_STAT, RX_MASK, RX_READY_WHEN, 'echo_rx')
a.label('echo_got')
a.mov(1, DATA); a.ld(3, 1)
tx(3, 'echo_tx')
a.b('al', 'echo', short=False)

a.label('park')
a.nop()
a.b('al', 'park')

# --- puts(r6): NUL-terminated string; clobbers r1-r3, r6 ---------------------
a.label('puts')
a.ld(3, 6, 'b')
a.opi('cmp', 3, 0)
a.b('eq', 'puts_done')
tx(3, 'puts_tx')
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
tx(3, 'hex_tx')
a.opi('sub', 4, 1)
a.opi('cmp', 4, 0)                # VPU ALU ops leave the flags alone
a.b('ne', 'hex_loop', short=False)
a.ret()

a.label('banner');     a.string('\r\n\r\nxv6 VPU stage-1 (%s UART, VPU 19.2 MHz, SDHOST)\r\n' % UART)
a.label('msg_ver');    a.string('  VPU version        = 0x')
a.label('msg_rsts');   a.string('\r\n  PM_RSTS            = 0x')
a.label('msg_vpuctl'); a.string('\r\n  ROM CM_VPUCTL      = 0x')
a.label('msg_vpudiv'); a.string('\r\n  ROM CM_VPUDIV      = 0x')
a.label('msg_sweep');  a.string('\r\nxv6-vpu MU_BAUD=0x')
a.label('msg_sweep2'); a.string(' ROM CM_VPUCTL=0x')
a.label('msg_sweep3'); a.string(' CM_VPUDIV=0x')
a.label('msg_crlf');   a.string('\r\n')
a.label('msg_p1');     a.string('\r\nxv6-vpu probe LOOP100K_US=0x')
a.label('msg_p2');     a.string(' MU16_US=0x')
a.label('msg_p3');     a.string(' VER=0x')
for lab, text in SD_STRINGS:
    a.label(lab); a.string(text)
a.label('msg_fs');     a.string(" fs='")
a.label('msg_q');      a.string("'")
a.label('msg_kn');     a.string(" kernel='")
a.label('msg_boot');   a.string('\r\n  booting ARM: core clock -> PLLC 250 MHz ...')
a.label('msg_boot2');  a.string('\r\n  core clock switched (this line is at the new baud)\r\n')
a.label('msg_boot3');  a.string('\r\n  ARM released; VPU serves the property mailbox, UART belongs to xv6 now\r\n\r\n')
a.label('msg_echo');   a.string('\r\n  press a key: boot xv6 if the kernel is loaded, else echo mode\r\n')

img = a.assemble()
open(OUT, 'wb').write(img)

# Source map for vpulist.py (bootcode.lst): every instruction with the Python
# line that emitted it, every label, and the register names of all modules.
import json, re
syms = {}
for mod in ('sdvpu', 'sdram_vpu', 'arm_vpu', 'display_vpu', 'mbox_vpu', '__main__'):
    m = sys.modules.get(mod)
    for k, v in sorted(vars(m).items()) if m else ():
        if k.isupper() and type(v) is int and 0x7e000000 <= v < 0x7f000000:
            syms.setdefault(v, k)
        elif k.isupper() and type(v) is tuple:          # A2W_PLLH_ANA, A2W_HDMI_CTL
            for i, x in enumerate(v):
                x = x[0] if type(x) is tuple and x else x
                if type(x) is int and 0x7e000000 <= x < 0x7f000000:
                    syms.setdefault(x, '%s[%d]' % (k, i))
for k, v in vars(sdvpu).items():                       # SDHOST registers are offsets
    if re.fullmatch(r'SD[A-Z0-9]+', k) and type(v) is int and v < 0x100:
        syms.setdefault(sdvpu.SD_BASE + v, k)
    if re.fullmatch(r'V_[A-Z0-9_]+', k) and type(v) is int:
        syms.setdefault(sdvpu.VAR + 4 * v, 'VAR.' + k)
import mbox_vpu
for pre, mod, base in (('D_', sdram_vpu, sdram_vpu.DVAR), ('M_', mbox_vpu, mbox_vpu.MVAR)):
    for k, v in vars(mod).items():
        if k.startswith(pre) and type(v) is int:
            syms.setdefault(base + 4 * v, k[0] + 'VAR.' + k)
import arm_vpu as _arm
for i in range(64):
    syms.setdefault(_arm.ARM_TRANSLATE + 4 * i, 'ARM_TRANSLATE[%d]' % i)
import display_vpu
for i in range(len(display_vpu.DLIST)):
    syms.setdefault(display_vpu.HVS_DLIST + 4 * i, 'HVS_DLIST[%d]' % i)
syms.setdefault(0x7e200014, 'GPFSEL5'); syms.setdefault(0x7e20009c, 'GPPUDCLK1')
import arm_vpu
for k, v in vars(arm_vpu).items():
    if k.startswith('A_') and type(v) is int:
        syms.setdefault(arm_vpu.AVAR + 4 * v, 'AVAR.' + k)
json.dump({'base': a.base,
           'items': [list(x) for x in a.listing],
           'labels': {k: v for k, v in a.labels.items()},
           'symbols': {'%x' % k: v for k, v in syms.items()}},
          open(os.path.splitext(OUT)[0] + '.map.json', 'w'))
print(f'{OUT}: {len(img)} bytes ({"sweep" if SWEEP else UART} UART), entry 0x80000200')
