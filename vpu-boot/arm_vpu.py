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
A2W_PLLC_CTRL_PRSTN = 0x20000
CM_PLLC = 0x7e101108
CM_PLLC_LOADCORE0, CM_PLLC_HOLDCORE0, CM_PLLC_HOLDCORE1 = 0x1, 0x2, 0x8
CM_PLLC_HOLDCORE2, CM_PLLC_HOLDPER, CM_PLLC_DIGRST = 0x20, 0x80, 0x200
CM_VPUCTL, CM_VPUDIV = 0x7e101008, 0x7e10100c
CM_TIMERCTL, CM_TIMERDIV = 0x7e1010e8, 0x7e1010ec
CM_SRC_OSC, CM_SRC_PLLC_CORE0, CM_FRAC, CM_GATE, CM_ENAB = 1, 5, 0x200, 0x40, 0x10
A2W_PLLB_DIG = (0x7e1020e0, 0x7e1020e4, 0x7e1020e8, 0x7e1020ec)
A2W_PLLB_ANA = (0x7e1020f0, 0x7e1020f4, 0x7e1020f8, 0x7e1020fc)
A2W_PLLB_CTRL, A2W_PLLB_FRAC, A2W_PLLB_ARM = 0x7e1021e0, 0x7e1022e0, 0x7e1023e0
CM_PLLB, CM_ARMCTL = 0x7e101170, 0x7e1011b0
CM_PLLB_LOADARM, CM_PLLB_HOLDARM, CM_PLLB_ANARST, CM_PLLB_DIGRST = 0x1, 0x2, 0x100, 0x200
# power
PM_PROC, PM_PROC_ARMRSTN = 0x7e100110, 0x40
PM_POWUP, PM_POWOK, PM_ISPOW, PM_MEMREP, PM_MRDONE, PM_ISFUNC = 0x1, 0x2, 0x4, 0x8, 0x10, 0x20
PM_UNK_CFG_CLR = 0xfffcffff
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

AVAR = 0x8001f200
(A_STEP, A_MU16, A_BAUD, A_PROC, A_ID, A_C0, A_DIG0, A_DIG1, A_DIG2,
 A_DIG3) = range(10)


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
    def pm_write(self):                                      # PM_PROC = r12
        self.a.mov(1, PM_PROC); self.a.st(12, 1)

    def pm_wait(self, bit, us, label_ok):                    # branch if bit set within us
        a, sd = self.a, self.sd; t = self.tag('pm')
        sd.t0()
        a.label(t)
        a.mov(1, PM_PROC); a.ld(2, 1); a.opi('and', 2, bit); a.opi('cmp', 2, 0)
        a.b('ne', label_ok, short=False)
        a.mov(1, ST_CLO); a.ld(1, 1); a.op('sub', 1, 15); a.mov(2, us); a.op('cmp', 1, 2)
        a.b('lt', t, short=False)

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
        ok = self.tag('powok')
        for i in range(1, 5):
            self.pm_wait(PM_POWOK, 1000, ok)
            if i == 4:
                a.mov(10, 0x401); a.b('al', 'arm_fail', short=False)
            else:
                a.opi('and', 12, PM_UNK_CFG_CLR); a.opi('or', 12, i << 16); self.pm_write()
        a.label(ok)
        a.opi('or', 12, PM_ISPOW); self.pm_write()
        a.opi('or', 12, PM_MEMREP); self.pm_write()
        mr = self.tag('mrdone')
        self.pm_wait(PM_MRDONE, 10000, mr)
        a.mov(10, 0x402); a.b('al', 'arm_fail', short=False)
        a.label(mr)
        a.opi('or', 12, PM_ISFUNC); self.pm_write()
        # bridgeStart(true): reset, cycle BRESP, reset, release REQSTOP
        d.rmw(PM_PROC, orm=PASS | PM_PROC_ARMRSTN); sd.udelay(300)
        for v in BRESP_TAB:
            d.rmw(ARM_CONTROL0, andm=~ARM_C0_BRESP12 & 0xffffffff, orm=v); sd.udelay(30)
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
                          (' PM_PROC=0x', A_PROC), (' C0=0x', A_C0)):
            puts_hex(text, AVAR + 4 * idx)
