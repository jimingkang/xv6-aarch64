"""Start the Cortex-A53 cores from the VPU stage-1, emitted through vpuasm.

SPDX-License-Identifier: GPL-2.0-or-later

The PLLC/PLLB, ARM power-domain and ARM-control sequences are hand
translations of romstage.c (switch_vpu_to_pllc), drivers/BCM2708ArmControl.cc
and drivers/BCM2708PowerManagement.cc from rpi-open-firmware
(https://github.com/christinaa/rpi-open-firmware), Copyright (C) 2016-2017
Authors of rpi-open-firmware, GPLv2 or later.  Register addresses come from
the Broadcom headers released with it under the BSD 3-Clause License.

Changes: the core clock ends at 250 MHz (as in the original, CM_VPUDIV 4), which is what xv6's
UART and SDHOST drivers assume (config.txt core_freq=250); ARM starts in
AArch64 (ARM_C0_AARCH64) with our own armstub (armstub_vpu.S) at ARM
physical 0; waits have timeouts and record step codes 0x4nn.
"""
PASS = 0x5a000000
ST_CLO = 0x7e003004
# clocks
A2W_XOSC_CTRL, A2W_XOSC_PLLCEN, A2W_XOSC_PLLBEN = 0x7e102190, 0x1, 0x80
A2W_PLLC_DIG = (0x7e102020, 0x7e102024, 0x7e102028, 0x7e10202c)
A2W_PLLC_ANA = (0x7e102030, 0x7e102034, 0x7e102038, 0x7e10203c)
A2W_PLLC_CTRL, A2W_PLLC_FRAC, A2W_PLLC_CORE0 = 0x7e102120, 0x7e102220, 0x7e102620
A2W_PLLC_PER = 0x7e102520
CM_PLLC_LOADPER = 0x40
CM_EMMCCTL, CM_EMMCDIV = 0x7e1011c0, 0x7e1011c4
CM_GP2CTL, CM_GP2DIV, CM_MASH1 = 0x7e101080, 0x7e101084, 0x200
GPFSEL2, GPFSEL4, GPSET0, GPSET1 = 0x7e200008, 0x7e200010, 0x7e20001c, 0x7e200020
GPCLR1, GPLEV1 = 0x7e20002c, 0x7e200038
# Pi 3B+ firmware GPIO expander: FXL6408 at 0x43 on a bit-banged I2C bus,
# SDA = GPIO46, SCL = GPIO47.  Line 1 is WL_ON (Linux raspberrypi,firmware-gpio).
EXP_SDA, EXP_SCL, EXP_ADDR = 46, 47, 0x43
FXL_DIR, FXL_OUT, FXL_HIZ = 0x03, 0x05, 0x07
EXP_WL_ON = 1 << 1
A2W_PLLC_CTRL_PRSTN = 0x20000
CM_PLLC = 0x7e101108
CM_PLLC_LOADCORE0, CM_PLLC_HOLDCORE0, CM_PLLC_HOLDCORE1 = 0x1, 0x2, 0x8
CM_PLLC_HOLDCORE2, CM_PLLC_HOLDPER, CM_PLLC_DIGRST = 0x20, 0x80, 0x200
CM_VPUCTL, CM_VPUDIV = 0x7e101008, 0x7e10100c
CM_TIMERCTL, CM_TIMERDIV = 0x7e1010e8, 0x7e1010ec
CM_SRC_OSC, CM_SRC_PLLC_CORE0, CM_FRAC, CM_GATE, CM_ENAB = 1, 5, 0x200, 0x40, 0x10
CM_SRC_PLLC_PER = 5                    # peripheral-clock mux: 4 PLLA, 5 PLLC_PER, 6 PLLD_PER
A2W_PLLB_DIG = (0x7e1020e0, 0x7e1020e4, 0x7e1020e8, 0x7e1020ec)
A2W_PLLB_ANA = (0x7e1020f0, 0x7e1020f4, 0x7e1020f8, 0x7e1020fc)
A2W_PLLB_CTRL, A2W_PLLB_FRAC, A2W_PLLB_ARM = 0x7e1021e0, 0x7e1022e0, 0x7e1023e0
CM_PLLB, CM_ARMCTL = 0x7e101170, 0x7e1011b0
CM_PLLB_LOADARM, CM_PLLB_HOLDARM, CM_PLLB_ANARST, CM_PLLB_DIGRST = 0x1, 0x2, 0x100, 0x200
# PLLD, as Linux drivers/clk/bcm/clk-bcm2835.c ("plld", "plld_per").  Its
# reference is gated by A2W_XOSC_CTRL.DDREN (already on after the SDRAM).
A2W_PLLD_ANA = (0x7e102050, 0x7e102054, 0x7e102058, 0x7e10205c)
A2W_PLLD_CTRL, A2W_PLLD_FRAC, A2W_PLLD_PER = 0x7e102140, 0x7e102240, 0x7e102540
CM_PLLD, CM_LOCK = 0x7e10110c, 0x7e101114
CM_PLL_ANARST, CM_LOCK_FLOCKD = 0x100, 1 << 11
CM_PLLD_LOADPER, CM_PLLD_HOLDPER = 0x10, 0x20
A2W_PLL_CTRL_PWRDN, A2W_XOSC_DDREN = 0x10000, 0x10
CM_SRC_PLLD_PER = 6
# PLLA, with the values start.elf leaves (kernel vc4-regs dump, 2026-12-01):
# CM_PLLA=0x8a, A2W_PLLA_CTRL=0x2103a (NDIV 58, PDIV 1, PRSTN), FRAC 0x98000,
# ANA0..3 = 0, 0x144000, 0, 0x100, CORE channel /3, DSI0/PER/CCP2 off.
A2W_PLLA_ANA = (0x7e102010, 0x7e102014, 0x7e102018, 0x7e10201c)
A2W_PLLA_CTRL, A2W_PLLA_FRAC = 0x7e102100, 0x7e102200
A2W_PLLA_DSI0, A2W_PLLA_CORE, A2W_PLLA_PER, A2W_PLLA_CCP2 = 0x7e102300, 0x7e102400, 0x7e102500, 0x7e102600
CM_PLLA, CM_LOCK_FLOCKA, CM_PLLA_LOADCORE, CM_PLLA_HOLDS = 0x7e101104, 1 << 8, 0x10, 0x8a
# power
PM_PROC, PM_PROC_ARMRSTN = 0x7e100110, 0x40
PM_POWUP, PM_POWOK, PM_ISPOW, PM_MEMREP, PM_MRDONE, PM_ISFUNC = 0x1, 0x2, 0x4, 0x8, 0x10, 0x20
PM_UNK_CFG_CLR = 0xfffcffff
PM_IMAGE, PM_IMAGE_PERIRSTN, PM_USB, PM_USB_CTRLEN = 0x7e100108, 0x40, 0x7e10005c, 0x1
CM_PERIICTL, CM_PERIICTL_GATE = 0x7e101020, 0x40
A2W_XOSC_USBEN, A2W_XOSC_USBOK = 0x4, 0x4000
CM_TDCLKEN, CM_TDCLKEN_USBDFT = 0x7e101144, 0x800
# GRAFX (V3D) domain, as Linux drivers/pmdomain/bcm/bcm2835-power.c
PM_GRAFX, PM_GRAFX_V3DRSTN = 0x7e10010c, 0x40
CM_V3DCTL, CM_V3DDIV = 0x7e101038, 0x7e10103c
ASB_V3D_S_CTRL, ASB_V3D_M_CTRL = 0x7e00a008, 0x7e00a00c     # 0x10.. ISP, 0x18.. H264
ASB_REQ_STOP, ASB_ACK = 0x1, 0x2
# ARM control
ARM_BASE = 0x7e00b000
ARM_CONTROL0, ARM_TRANSLATE, ARM_IRQ_ENBL3 = ARM_BASE, ARM_BASE + 0x100, ARM_BASE + 0x218
ARM_CONTROL1, ARM_ID = ARM_BASE + 0x440, ARM_BASE + 0x44c
ARM_C0_BRESP12, ARM_C0_APROTPASS, ARM_C0_SIZ1G, ARM_C0_FULLPERI = 0xc, 0xa000, 0x3, 0x40
ARM_C0_AARCH64, ARM_C1_PERSON, ARM_C1_REQSTOP, ARM_IE_MAIL = 0x200, 0x100, 0x200, 0x2
BRESP_TAB = (
    0x10, 0x14, 0x10, 0x14, 0x10, 0x14, 0x10, 0x14, 0x10, 0x1C, 0x18, 0x1C, 0x18, 0x0,
    0x10, 0x14, 0x10, 0x1C, 0x10, 0x14, 0x10, 0x14, 0x10, 0x14, 0x10, 0x14, 0x10, 0x0,
    0x10, 0x14, 0x10, 0x1C, 0x18, 0x1C, 0x10, 0x14, 0x18, 0x1C, 0x10, 0x14, 0x10, 0x0,
    0x10, 0x14, 0x18, 0x14, 0x10, 0x14, 0x10, 0x14, 0x10, 0x14, 0x10, 0x14, 0x10, 0x0,
    0x10, 0x14, 0x18, 0x14, 0x18, 0x14, 0x10, 0x14, 0x10, 0x14, 0x10, 0x14, 0x18, 0x0)
# mini UART
MU_IO, MU_LSR, MU_BAUD = 0x7e215040, 0x7e215054, 0x7e215068

# armstub_vpu.S assembled with aarch64 binutils (see that file)
ARMSTUB = (
    0xd53800a6, 0x924004c6, 0x58000240, 0xd51be000, 0xd539f220, 0xb27a0000,
    0xd519f220, 0xd5033fdf, 0xb50000a6, 0x580001a1, 0xb900003f, 0x52b00000,
    0xb9000820, 0xd2800000, 0xd2800001, 0xd2800002, 0xd2800003, 0x580000e4,
    0xd61f0080, 0x00000000, 0x0124f800, 0x00000000, 0x40000000, 0x00000000,
    0x00080000, 0x00000000)
ARM_RAM = 0xc0000000                  # ARM physical 0, uncached alias

import os
import subprocess


def _git_rev():
    try:
        return subprocess.run(['git', 'rev-parse', '--short', 'HEAD'], capture_output=True,
                              text=True, timeout=5).stdout.strip() or '?'
    except Exception:
        return '?'


AVAR = 0x8001f200
(A_STEP, A_MU16, A_BAUD, A_PROC, A_ID, A_C0, A_DIG0, A_DIG1, A_DIG2,
 A_DIG3, A_PWR, A_IMAGE, A_USB, A_GPWR, A_GRAFX, A_ASBS, A_ASBM, A_V3DCTL, A_EMMC,
 A_EXP, A_DSTEP, A_LOCK, A_SCHED, A_PVSTAT, A_HVSSTAT, A_PLLD, A_PLLDLOCK,
 A_HDREV0, A_HDMCTL, A_HDREV1, A_PLLA, A_PLLALOCK, A_HVSBASE,
 A_ECTRL0, A_ECTRL1, A_ECTRL2) = range(36)


class ARM:
    def __init__(self, a, store, sd, dram):
        self.a, self.store, self.sd, self.d, self.n = a, store, sd, dram, 0

    def tag(self, s):
        self.n += 1
        return 'arm_%s_%d' % (s, self.n)

    def w(self, addr, v): self.store(addr, v)

    def save(self, reg, idx):
        self.a.mov(1, AVAR + 4 * idx); self.a.st(reg, 1)

    def ldv(self, reg, idx):
        self.a.mov(1, AVAR + 4 * idx); self.a.ld(reg, 1)

    # --- core clock -> PLLC_CORE0 / 2 = 250 MHz -----------------------------
    def pllc_250(self):
        d = self.d
        d.rmw(A2W_XOSC_CTRL, orm=PASS | A2W_XOSC_PLLCEN)
        # VCO = 2 * 19.2 * 52.083 = 2000 MHz: ANA1 bit 14 is the feedback
        # pre-divider (Linux clk-bcm2835 fb_prediv_mask), which doubles it.
        self.w(A2W_PLLC_FRAC, PASS | 87380)
        self.w(A2W_PLLC_CTRL, PASS | 52 | 0x1000)
        for r, v in zip(reversed(A2W_PLLC_ANA), (0x100, 0x0, 0x144000, 0x0)):
            self.w(r, PASS | v)
        hold = CM_PLLC_DIGRST | CM_PLLC_HOLDPER | CM_PLLC_HOLDCORE2 | CM_PLLC_HOLDCORE1 | CM_PLLC_HOLDCORE0
        self.w(CM_PLLC, PASS | CM_PLLC_DIGRST)
        self.w(CM_PLLC, PASS | hold)
        for r, v in zip(reversed(A2W_PLLC_DIG), (0x0, 0x400000, 0x5, 52 | 0x555000)):
            self.w(r, PASS | v)
        self.w(A2W_PLLC_CTRL, PASS | 52 | 0x1000 | A2W_PLLC_CTRL_PRSTN)
        for r, v in zip(reversed(A2W_PLLC_DIG), (0x42, 0x500401, 0x4005, 52 | 0x555000)):
            self.w(r, PASS | v)
        self.w(A2W_PLLC_CORE0, PASS | 2)                     # CORE0 = 1000 MHz
        self.w(CM_PLLC, PASS | hold | CM_PLLC_LOADCORE0)
        self.w(CM_PLLC, PASS | hold)
        self.w(CM_PLLC, PASS | (hold & ~CM_PLLC_HOLDCORE0))
        self.w(CM_VPUCTL, PASS | CM_FRAC | CM_SRC_OSC | CM_GATE)
        self.w(CM_VPUDIV, PASS | (4 << 12))                  # 1000 / 4 = 250 MHz
        self.w(CM_VPUCTL, PASS | CM_SRC_PLLC_CORE0 | CM_GATE)
        self.w(CM_VPUCTL, PASS | CM_SRC_PLLC_CORE0 | CM_GATE | CM_ENAB)
        self.w(CM_TIMERDIV, PASS | (19 << 12) | 819)         # system timer: 19.2 MHz / 19.2
        self.w(CM_TIMERCTL, PASS | CM_SRC_OSC | 0x10)
        # PLLC_PER = 2000 / 4 = 500 MHz, for the peripheral clocks below
        held = hold & ~CM_PLLC_HOLDCORE0
        self.w(A2W_PLLC_PER, PASS | 4)
        self.w(CM_PLLC, PASS | held | CM_PLLC_LOADPER)
        self.w(CM_PLLC, PASS | held)
        self.w(CM_PLLC, PASS | (held & ~CM_PLLC_HOLDPER))

    def wifi_power(self):
        """What start.elf sets up for the CYW43455 WiFi/BT chip on a Pi 3B+:
        GPIO43 = GPCLK2, its 32.768 kHz sleep clock; WL_ON (line 1 of the
        FXL6408 expander on GPIO46/47) driven high; GPIO29 = the green ACT
        LED, switched on."""
        a, d, sd = self.a, self.d, self.sd
        # GPCLK2 = 19.2 MHz / (585 + 3840/4096) = 32768 Hz, MASH 1
        self.w(CM_GP2CTL, PASS | CM_MASH1 | CM_SRC_OSC)
        self.w(CM_GP2DIV, PASS | (585 << 12) | 3840)
        self.w(CM_GP2CTL, PASS | CM_MASH1 | CM_SRC_OSC | CM_ENAB)
        d.rmw(GPFSEL4, andm=~(7 << 9) & 0xffffffff, orm=4 << 9)   # GPIO43 -> ALT0
        # GPIO29 -> output high (ACT LED)
        d.rmw(GPFSEL2, andm=~(7 << 27) & 0xffffffff, orm=1 << 27)
        self.w(GPSET0, 1 << 29)
        # WL_ON: set the output level before enabling the driver
        self.exp_write([(FXL_OUT, EXP_WL_ON), (FXL_DIR, EXP_WL_ON),
                        (FXL_HIZ, 0xff & ~EXP_WL_ON)])
        sd.udelay(150000)                                    # let the chip power up

    @staticmethod
    def i2c_steps(writes):
        """Open-drain line states for register writes to the expander, one
        GPFSEL4 field per half bit: a pin pulled low is an output (its level
        latch holds 0), a released pin is an input pulled up externally."""
        steps, sda, scl = [], 0, 0          # 1 = held low
        def put(s, c, sample=0):            # sample: read SDA (ACK) after it
            nonlocal sda, scl
            sda, scl = s, c
            steps.append((s << (3 * (EXP_SDA - 40))) | (c << (3 * (EXP_SCL - 40))) | sample)
        def byte(b):
            for bit in range(7, -1, -1):
                put(0 if (b >> bit) & 1 else 1, 1)
                put(sda, 0); put(sda, 1)
            put(0, 1); put(0, 0, 1); put(0, 1)  # ninth clock: the chip ACKs
        for reg, val in writes:
            put(0, 0); put(1, 0); put(1, 1)  # START
            for b in (EXP_ADDR << 1, reg, val):
                byte(b)
            put(1, 1); put(1, 0); put(0, 0)  # STOP
        return steps

    def exp_write(self, writes):
        """Replay i2c_steps from a table, 5 us per step (~100 kHz).  Uses
        r0-r5, r7 and r15.  Bit 0 of a step (GPIO40's FSEL field, never
        written) asks for SDA to be sampled: the number of NACKs goes to
        A_EXP (0 = all 9 bytes acknowledged)."""
        a, sd = self.a, self.sd
        tab, loop, done = self.tag('i2ctab'), self.tag('i2cl'), self.tag('i2cd')
        field = (7 << (3 * (EXP_SDA - 40))) | (7 << (3 * (EXP_SCL - 40)))
        a.mov(0, 0xdead); self.save(0, A_EXP)               # 0xdead: never finished
        self.w(GPCLR1, (1 << (EXP_SDA - 32)) | (1 << (EXP_SCL - 32)))
        a.b('al', loop + 's', short=False)
        a.align(4)
        a.label(tab)
        for v in self.i2c_steps(writes):
            sda, scl = v >> (3 * (EXP_SDA - 40)) & 1, v >> (3 * (EXP_SCL - 40)) & 1
            a.word(v, 'SDA %s  SCL %s%s' % ('low ' if sda else 'high', 'low ' if scl else 'high',
                                            '  sample SDA (ACK)' if v & 1 else ''))
        a.word(0xffffffff, 'end of table')
        a.label(loop + 's')
        a.lea(5, tab); a.mov(7, 0)
        a.label(loop)
        a.ld(3, 5); a.opi('add', 5, 4)
        a.mov(4, 0xffffffff); a.op('cmp', 3, 4)
        a.b('eq', done, short=False)
        a.op('mov', 4, 3); a.opi('and', 4, ~1 & 0xffffffff)
        self.d.rd(0, GPFSEL4); a.opi('and', 0, ~field & 0xffffffff); a.op('or', 0, 4)
        a.mov(1, GPFSEL4); a.st(0, 1)
        sd.udelay(5)
        a.opi('and', 3, 1); a.opi('cmp', 3, 0); a.b('eq', loop, short=False)
        a.mov(1, GPLEV1); a.ld(0, 1); a.opi('and', 0, 1 << (EXP_SDA - 32))
        a.opi('cmp', 0, 0); a.b('eq', loop, short=False)
        a.opi('add', 7, 1)
        a.b('al', loop, short=False)
        a.label(done)
        self.save(7, A_EXP)

    def plld(self):
        """PLLD VCO = 2 * 19.2 * (52 + 87380/2^20) = 2000 MHz, as start.elf;
        PLLD_PER = 2000 / 4 = 500 MHz for the CAM1 (Unicam) and HSM clocks.
        bcm2835_pll_off / set_rate / on, then the PER divider.  A2W_PLLD_CTRL
        bit 17 (PRST_DISABLE) is A2W_PLLC_CTRL_PRSTN.  On no lock A_PLLD =
        0x421 and PLLD_PER stays off; callers then keep using PLLC_PER."""
        a, d, sd = self.a, self.d, self.sd
        ok, done = self.tag('plldok'), self.tag('plldend')
        d.rmw(A2W_XOSC_CTRL, orm=PASS | A2W_XOSC_DDREN)
        self.w(CM_PLLD, PASS | CM_PLL_ANARST)
        ctrl = 52 | (1 << 12)                                # NDIV 52, PDIV 1
        self.w(A2W_PLLD_CTRL, PASS | ctrl | A2W_PLL_CTRL_PWRDN)
        # bcm2835_ana_default: KA 2 (ANA3), KI 2 / KP 8 + feedback prediv
        # (ANA1); written 3..0 so ANA0 latches them.  Same values as PLLC.
        for r, v in zip(reversed(A2W_PLLD_ANA), (0x100, 0x0, 0x144000, 0x0)):
            self.w(r, PASS | v)
        self.w(A2W_PLLD_FRAC, PASS | 87380)
        self.w(A2W_PLLD_CTRL, PASS | ctrl)                   # power up
        self.w(CM_PLLD, PASS)                                # out of reset
        a.mov(10, 0x421)
        self.pm_wait(CM_LOCK_FLOCKD, 100000, ok, CM_LOCK)    # 100 ms
        a.b('al', done, short=False)
        a.label(ok)
        self.w(A2W_PLLD_CTRL, PASS | ctrl | A2W_PLLC_CTRL_PRSTN)
        self.w(A2W_PLLD_PER, PASS | 4)                       # channel on, /4
        self.w(CM_PLLD, PASS | CM_PLLD_LOADPER)
        self.w(CM_PLLD, PASS)
        a.mov(10, 0)
        a.label(done)
        self.save(10, A_PLLD)
        a.mov(1, CM_LOCK); a.ld(0, 1); self.save(0, A_PLLDLOCK)

    def plla(self):
        """PLLA as start.elf leaves it: VCO 19.2 * (58 + 0x98000/2^20) = 1125
        MHz, CORE channel /3 = 375 MHz, the other channels held off.  vpu-boot
        never started PLLA, and it is the one PLL start.elf has locked
        (CM_LOCK 0x1f1f vs 0x1e1e) while the HDMI core still reads "dbus".
        A_PLLA = 0x431 if FLOCKA does not come within 100 ms."""
        a = self.a
        ok, done = self.tag('pllaok'), self.tag('pllaend')
        self.w(CM_PLLA, PASS | CM_PLL_ANARST)
        ctrl = 58 | (1 << 12)
        self.w(A2W_PLLA_CTRL, PASS | ctrl | A2W_PLL_CTRL_PWRDN)
        for r, v in zip(reversed(A2W_PLLA_ANA), (0x100, 0x0, 0x144000, 0x0)):
            self.w(r, PASS | v)
        self.w(A2W_PLLA_FRAC, PASS | 0x98000)
        self.w(A2W_PLLA_CTRL, PASS | ctrl)
        self.w(CM_PLLA, PASS)
        a.mov(10, 0x431)
        self.pm_wait(CM_LOCK_FLOCKA, 100000, ok, CM_LOCK)
        a.b('al', done, short=False)
        a.label(ok)
        self.w(A2W_PLLA_CTRL, PASS | ctrl | A2W_PLLC_CTRL_PRSTN)
        for r in (A2W_PLLA_DSI0, A2W_PLLA_PER, A2W_PLLA_CCP2):
            self.w(r, PASS | 0x100)                          # channel disabled
        self.w(A2W_PLLA_CORE, PASS | 3)
        self.w(CM_PLLA, PASS | CM_PLLA_HOLDS | CM_PLLA_LOADCORE)
        self.w(CM_PLLA, PASS | CM_PLLA_HOLDS)
        a.mov(10, 0)
        a.label(done)
        self.save(10, A_PLLA)
        a.mov(1, CM_LOCK); a.ld(0, 1); self.save(0, A_PLLALOCK)

    def emmc_clock(self):
        """Arasan EMMC (SDIO WiFi on GPIO34-39): PLLC_PER / 2 = 250 MHz, the
        rate the mailbox reports for clock 1.  Without it the host never
        leaves software reset ("arasan-sdio: host reset failed")."""
        a = self.a
        self.w(CM_EMMCCTL, PASS | CM_SRC_PLLC_PER)
        self.w(CM_EMMCDIV, PASS | (2 << 12))
        self.w(CM_EMMCCTL, PASS | CM_SRC_PLLC_PER | CM_ENAB)
        self.sd.udelay(10)
        a.mov(1, CM_EMMCCTL); a.ld(0, 1); self.save(0, A_EMMC)

    # --- measure the mini UART clock and set 115200 -------------------------
    def set_baud(self):
        """T = us for 160 bits at MU_BAUD=100; MU_BAUD = 140278 / T - 1."""
        a, sd = self.a, self.sd
        self.wait_tx_idle()
        self.w(MU_BAUD, 100)
        a.mov(1, ST_CLO); a.ld(15, 1)
        a.mov(4, 16)
        t = self.tag('b')
        a.label(t)
        tr = self.tag('room')
        a.label(tr)
        a.mov(1, MU_LSR); a.ld(2, 1); a.opi('and', 2, 0x20); a.opi('cmp', 2, 0); a.b('eq', tr)
        self.w(MU_IO, 0)
        a.opi('sub', 4, 1); a.opi('cmp', 4, 0); a.b('ne', t, short=False)
        self.wait_tx_idle()
        a.mov(1, ST_CLO); a.ld(0, 1); a.op('sub', 0, 15)
        self.save(0, A_MU16)
        a.op('mov', 2, 0); a.mov(0, 140278)
        self.udiv()                                          # r3 = r0 / r2
        a.opi('sub', 3, 1); self.save(3, A_BAUD)
        a.mov(1, MU_BAUD); a.st(3, 1)

    def wait_tx_idle(self):
        a = self.a; t = self.tag('idle')
        a.label(t)
        a.mov(1, MU_LSR); a.ld(2, 1); a.opi('and', 2, 0x40); a.opi('cmp', 2, 0); a.b('eq', t)

    def udiv(self):
        """r3 = r0 / r2 (both < 2^31); clobbers r0, r1, r4, r5."""
        a = self.a; t, s = self.tag('div'), self.tag('divs')
        a.mov(3, 0); a.mov(4, 0); a.mov(5, 32)
        a.label(t)
        a.opi('shl', 4, 1); a.op('mov', 1, 0); a.opi('lsr', 1, 31); a.op('or', 4, 1)
        a.opi('shl', 0, 1); a.opi('shl', 3, 1)
        a.op('cmp', 4, 2); a.b('lt', s, short=False)
        a.op('sub', 4, 2); a.opi('or', 3, 1)
        a.label(s)
        a.opi('sub', 5, 1); a.opi('cmp', 5, 0); a.b('ne', t, short=False)

    # --- ARM -------------------------------------------------------------------
    def pm_write(self, reg=PM_PROC):                         # *reg = r12
        self.a.mov(1, reg); self.a.st(12, 1)

    def pm_wait(self, bit, us, label_ok, reg=PM_PROC):       # branch if bit set within us
        a, sd = self.a, self.sd; t = self.tag('pm')
        sd.t0()
        a.label(t)
        a.mov(1, reg); a.ld(2, 1); a.opi('and', 2, bit); a.opi('cmp', 2, 0)
        a.b('ne', label_ok, short=False)
        a.mov(1, ST_CLO); a.ld(1, 1); a.op('sub', 1, 15); a.mov(2, us); a.op('cmp', 1, 2)
        a.b('lt', t, short=False)

    def wait_powok(self, reg, fail_code, fail_label):
        """BCM2708PowerDomain::waitForPOWOK(): try CFG 1..3 (pmv in r12)."""
        a = self.a; ok = self.tag('powok')
        for i in range(1, 5):
            self.pm_wait(PM_POWOK, 1000, ok, reg)
            if i == 4:
                a.mov(10, fail_code); a.b('al', fail_label, short=False)
            else:
                a.opi('and', 12, PM_UNK_CFG_CLR); a.opi('or', 12, i << 16); self.pm_write(reg)
        a.label(ok)

    def complete_powerup(self, reg, fail_code, fail_label):
        a = self.a; mr = self.tag('mrdone')
        a.opi('or', 12, PM_ISPOW); self.pm_write(reg)
        a.opi('or', 12, PM_MEMREP); self.pm_write(reg)
        self.pm_wait(PM_MRDONE, 10000, mr, reg)
        a.mov(10, fail_code); a.b('al', fail_label, short=False)
        a.label(mr)
        a.opi('or', 12, PM_ISFUNC); self.pm_write(reg)

    def power_image_usb(self):
        """PEStartPlatform(): USB domain off, IMAGE domain (PERII/USB, H264,
        ISP) on and its peripherals reset, USB domain on, USB PHY clock on.
        Failures (0x41n) are recorded in A_PWR; the ARM is started anyway."""
        a, d, sd = self.a, self.d, self.sd
        a.mov(0, 0xffffffff); self.save(0, A_PWR)
        self.w(PM_USB, PASS); sd.udelay(200000)
        a.mov(1, PM_IMAGE); a.ld(12, 1); a.opi('or', 12, PASS | 0x10000); self.pm_write(PM_IMAGE)
        a.opi('or', 12, PM_POWUP); self.pm_write(PM_IMAGE)
        self.wait_powok(PM_IMAGE, 0x411, 'pwr_fail')
        a.opi('and', 12, ~PM_POWUP & 0xffffffff); self.pm_write(PM_IMAGE)
        a.opi('or', 12, 0x30000); self.pm_write(PM_IMAGE)        # second pass, CFG 3
        a.opi('or', 12, PM_POWUP); self.pm_write(PM_IMAGE)
        self.wait_powok(PM_IMAGE, 0x412, 'pwr_fail')
        self.complete_powerup(PM_IMAGE, 0x413, 'pwr_fail')
        # resetPeripheralsUngated() (the original's v16mov is left out)
        self.w(CM_PERIICTL, PASS | CM_PERIICTL_GATE)
        self.w(CM_PERIICTL, PASS); sd.udelay(2)
        d.rmw(PM_IMAGE, orm=PASS | PM_IMAGE_PERIRSTN)
        self.w(CM_PERIICTL, PASS | CM_PERIICTL_GATE)
        d.rmw(PM_USB, orm=PASS | PM_USB_CTRLEN); sd.udelay(600)
        # USB PHY clock (BCM2708UsbPhy::start, before its MDIO setup)
        d.rmw(A2W_XOSC_CTRL, orm=PASS | A2W_XOSC_USBEN)
        a.mov(10, 0x414)
        ok = self.tag('usbok')
        self.pm_wait(A2W_XOSC_USBOK, 10000, ok, A2W_XOSC_CTRL)
        a.b('al', 'pwr_fail', short=False)
        a.label(ok)
        d.rmw(CM_TDCLKEN, orm=PASS | CM_TDCLKEN_USBDFT)
        a.mov(10, 0)
        a.label('pwr_fail')
        self.save(10, A_PWR)
        a.mov(1, PM_IMAGE); a.ld(0, 1); self.save(0, A_IMAGE)
        a.mov(1, PM_USB); a.ld(0, 1); self.save(0, A_USB)

    def asb_enable(self, reg, fail_code, fail_label):
        """bcm2835_asb_enable(): clear REQ_STOP, wait until ACK drops."""
        a, d, sd = self.a, self.d, self.sd; t, ok = self.tag('asb'), self.tag('asbok')
        d.rmw(reg, andm=~ASB_REQ_STOP & 0xffffffff, orm=PASS)
        sd.t0()
        a.label(t)
        a.mov(1, reg); a.ld(2, 1); a.opi('and', 2, ASB_ACK); a.opi('cmp', 2, 0)
        a.b('eq', ok, short=False)
        a.mov(1, ST_CLO); a.ld(1, 1); a.op('sub', 1, 15); a.mov(2, 1000); a.op('cmp', 1, 2)
        a.b('lt', t, short=False)
        a.mov(10, fail_code); a.b('al', fail_label, short=False)
        a.label(ok)

    def power_grafx(self):
        """Power the GRAFX domain and bring V3D out of reset with its clock
        at PLLC_CORE0 / 4 = 250 MHz, as start.elf leaves it.  Without this the
        first ARM read of a V3D register (vc4_v3d.c ident_ok()) hangs the VPU
        bus and the mailbox server stops.  Failures (0x42n) go to A_GPWR."""
        a, d, sd = self.a, self.d, self.sd
        a.mov(0, 0xffffffff); self.save(0, A_GPWR)
        a.mov(1, PM_GRAFX); a.ld(12, 1)
        a.opi('and', 12, PM_UNK_CFG_CLR); a.opi('or', 12, PASS | 0x10000); self.pm_write(PM_GRAFX)
        a.opi('or', 12, PM_POWUP); self.pm_write(PM_GRAFX)
        self.wait_powok(PM_GRAFX, 0x421, 'gfx_fail')
        self.complete_powerup(PM_GRAFX, 0x422, 'gfx_fail')
        # bcm2835_asb_power_on(): clock pulse with reset held, release reset,
        # clock on, then open the master and slave bridges.
        src = PASS | CM_SRC_PLLC_CORE0
        self.w(CM_V3DCTL, src)
        self.w(CM_V3DDIV, PASS | (4 << 12))
        self.w(CM_V3DCTL, src | CM_ENAB); sd.udelay(2)
        self.w(CM_V3DCTL, src); sd.udelay(2)
        d.rmw(PM_GRAFX, orm=PASS | PM_GRAFX_V3DRSTN)
        self.w(CM_V3DCTL, src | CM_ENAB); sd.udelay(2)
        self.asb_enable(ASB_V3D_M_CTRL, 0x423, 'gfx_fail')
        self.asb_enable(ASB_V3D_S_CTRL, 0x424, 'gfx_fail')
        a.mov(10, 0)
        a.label('gfx_fail')
        self.save(10, A_GPWR)
        a.mov(1, PM_GRAFX); a.ld(0, 1); self.save(0, A_GRAFX)
        a.mov(1, ASB_V3D_S_CTRL); a.ld(0, 1); self.save(0, A_ASBS)
        a.mov(1, ASB_V3D_M_CTRL); a.ld(0, 1); self.save(0, A_ASBM)
        a.mov(1, CM_V3DCTL); a.ld(0, 1); self.save(0, A_V3DCTL)

    def start(self):
        a, d, sd = self.a, self.d, self.sd
        a.mov(0, 0xffffffff); self.save(0, A_STEP)
        # armstub at ARM physical 0
        for i, wd in enumerate(ARMSTUB):
            a.mov(0, wd); a.mov(1, ARM_RAM + 4 * i); a.st(0, 1)
        # ARM physical 16 MiB pages -> VC bus: RAM at 0, peripherals at 0x3f000000
        for i in range(62):
            self.w(ARM_TRANSLATE + 4 * i, (ARM_RAM + i * 0x1000000) >> 21)
        self.w(ARM_TRANSLATE + 4 * 0x3f, 0x7e000000 >> 21)
        a.mov(1, ARM_ID); a.ld(0, 1); self.save(0, A_ID)
        d.rmw(ARM_CONTROL0, orm=0x008 | ARM_C0_APROTPASS | ARM_C0_SIZ1G | ARM_C0_FULLPERI | ARM_C0_AARCH64)
        d.rmw(ARM_CONTROL1, orm=ARM_C1_PERSON)
        d.rmw(ARM_IRQ_ENBL3, orm=ARM_IE_MAIL)
        # PLLB / ARM clock
        d.rmw(A2W_XOSC_CTRL, orm=PASS | A2W_XOSC_PLLBEN)
        self.w(A2W_PLLB_FRAC, PASS | 0xeaaa8)
        self.w(A2W_PLLB_CTRL, PASS | 48 | 0x1000)
        self.w(CM_PLLB, PASS | CM_PLLB_DIGRST | CM_PLLB_ANARST)
        self.w(CM_PLLB, PASS | CM_PLLB_DIGRST | CM_PLLB_ANARST | CM_PLLB_HOLDARM)
        for r, v in zip(reversed(A2W_PLLB_ANA), (0x100, 0x0, 0x140000, 0x0)):
            self.w(r, PASS | v)
        # setDigValues()
        for i in range(4):
            a.mov(1, A2W_PLLB_DIG[i]); a.ld(0, 1); self.save(0, A_DIG0 + i)
        self.w(CM_PLLB, PASS | 0xaa)
        for i, andm in ((3, 0xffffffff), (2, 0xffeffbfe), (1, ~(1 << 14) & 0xffffffff), (0, 0xffffffff)):
            self.ldv(0, A_DIG0 + i); a.opi('and', 0, andm); a.opi('or', 0, PASS)
            a.mov(1, A2W_PLLB_DIG[i]); a.st(0, 1)
        d.rmw(A2W_PLLB_CTRL, orm=PASS | 0x20000)
        for i, orm in ((3, 0x42), (2, 0), (1, 0), (0, 0)):
            self.ldv(0, A_DIG0 + i); a.opi('or', 0, PASS | orm)
            a.mov(1, A2W_PLLB_DIG[i]); a.st(0, 1)
        self.w(A2W_PLLB_ARM, PASS | 2)
        hold = PASS | CM_PLLB_DIGRST | CM_PLLB_ANARST | CM_PLLB_HOLDARM
        self.w(CM_PLLB, hold | CM_PLLB_LOADARM)
        self.w(CM_PLLB, hold)
        self.w(CM_PLLB, PASS)
        self.w(CM_ARMCTL, PASS | 4 | CM_ENAB)
        # ARM power domain on
        a.mov(1, PM_PROC); a.ld(12, 1)
        a.opi('and', 12, ~PM_PROC_ARMRSTN & PM_UNK_CFG_CLR); a.opi('or', 12, PASS)
        self.pm_write(); sd.udelay(15)
        a.opi('or', 12, PM_POWUP); self.pm_write()
        self.wait_powok(PM_PROC, 0x401, 'arm_fail')
        self.complete_powerup(PM_PROC, 0x402, 'arm_fail')
        # bridgeStart(true): reset, cycle BRESP, reset, release REQSTOP
        d.rmw(PM_PROC, orm=PASS | PM_PROC_ARMRSTN); sd.udelay(300)
        # BRESP=1c: clear all three bits the table cycles (0x1c), so the
        # closing 0 entries really leave the field at 0.  With only 0xc in
        # the mask bit 4 stays set (C0=0xa253 on the board).
        bmask = 0x1c if os.environ.get('VPU_BRESP') == '1c' else ARM_C0_BRESP12
        for v in BRESP_TAB:
            d.rmw(ARM_CONTROL0, andm=~bmask & 0xffffffff, orm=v); sd.udelay(30)
        d.rmw(PM_PROC, orm=PASS | PM_PROC_ARMRSTN); sd.udelay(300)
        d.rmw(ARM_CONTROL1, andm=~ARM_C1_REQSTOP & 0xffffffff); sd.udelay(300)
        a.mov(0, 0); self.save(0, A_STEP)
        a.b('al', 'arm_end', short=False)
        a.label('arm_fail')
        self.save(10, A_STEP)
        a.label('arm_end')
        a.mov(1, PM_PROC); a.ld(0, 1); self.save(0, A_PROC)
        a.mov(1, ARM_CONTROL0); a.ld(0, 1); self.save(0, A_C0)

    def report(self, puts_hex):
        for text, idx in (('  MU16_US=0x', A_MU16), (' MU_BAUD=0x', A_BAUD),
                          ('\r\n  ARM step=0x', A_STEP), (' ARM_ID=0x', A_ID),
                          (' PM_PROC=0x', A_PROC), (' C0=0x', A_C0),
                          ('\r\n  power IMAGE/USB step=0x', A_PWR), (' PM_IMAGE=0x', A_IMAGE),
                          (' PM_USB=0x', A_USB),
                          ('\r\n  power GRAFX/V3D step=0x', A_GPWR), (' PM_GRAFX=0x', A_GRAFX),
                          ('\r\n  ASB_V3D_S=0x', A_ASBS), (' ASB_V3D_M=0x', A_ASBM),
                          (' CM_V3DCTL=0x', A_V3DCTL), (' CM_EMMCCTL=0x', A_EMMC),
                          ('\r\n  PLLD step=0x', A_PLLD), (' CM_LOCK=0x', A_PLLDLOCK),
                          ('\r\n  PLLA step=0x', A_PLLA), (' CM_LOCK=0x', A_PLLALOCK),
                          ('\r\n  FXL6408 WL_ON NACKs=0x', A_EXP),
                          ('\r\n  display step=0x', A_DSTEP), (' CM_LOCK=0x', A_LOCK),
                          (' HDMI_SCHED=0x', A_SCHED), (' PV2_STAT=0x', A_PVSTAT),
                          (' HVS_DISPSTAT1=0x', A_HVSSTAT),
                          ('\r\n  HDMI_CORE_REV before HD_M_CTL=0x', A_HDREV0),
                          (' HD_M_CTL=0x', A_HDMCTL), (' after=0x', A_HDREV1),
                          (' HVS_DISPBASE1=0x', A_HVSBASE),
                          ('\r\n  vpu-boot ECTRL=%s BRESP=%s build %s: DISPECTRL before=0x'
                           % (os.environ.get('VPU_ECTRL') or '0',
                              os.environ.get('VPU_BRESP') or 'c', _git_rev()), A_ECTRL0),
                          (' after=0x', A_ECTRL1), (' at ARM release=0x', A_ECTRL2)):
            puts_hex(text, AVAR + 4 * idx)
