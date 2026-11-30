"""LPDDR2 SDRAM bring-up for the VPU stage-1, emitted through vpuasm.

SPDX-License-Identifier: GPL-2.0-or-later

This is a hand translation of sdram.c from rpi-open-firmware
(https://github.com/christinaa/rpi-open-firmware), Copyright (C) 2016-2017
Authors of rpi-open-firmware, GPLv2 or later.  Register addresses and bit
positions come from the Broadcom register headers released with it under the
BSD 3-Clause License (Copyright (c) 2009-2014, Broadcom Corporation).

Differences from the C original: every busy-wait has a 1 s system-timer
timeout, failures record a step code instead of panicking, the VPU stays on
the 19.2 MHz crystal (SDRAM clocks do not depend on it), and the BCM2837
("st", VPU id 0x14) slew settings are fixed at build time.

Register use: r0-r3, r10 (step), r12, r15 (timer).
"""

# --- registers (Broadcom headers) -------------------------------------------
PASS = 0x5a000000
A2W_SMPS_LDO0, A2W_SMPS_LDO1, A2W_XOSC_CTRL = 0x7e1020d0, 0x7e1020d4, 0x7e102190
A2W_XOSC_CTRL_DDREN = 0x10
PM_SMPS = 0x7e10006c
CM_SDCCTL, CM_SDCDIV = 0x7e1011a8, 0x7e1011ac
CM_SDCCTL_ACCPT, CM_SDCCTL_UPDATE, CM_SDCCTL_BUSY, CM_SDCCTL_ENAB = 0x10000, 0x20000, 0x80, 0x10
CM_SDCCTL_CTRL = 0xf000
CM_SRC_OSC = 1
APHY_GLBL_ADDR_DLL_RESET = 0x7ee06004
APHY_GLBL_ADR_DLL_LOCK_STAT = 0x7ee06020
APHY_DDR_PLL_GLOBAL_RESET = 0x7ee06024
APHY_DDR_PLL_POST_DIV_RESET = 0x7ee06028
APHY_DDR_PLL_VCO_FREQ_CNTRL0 = 0x7ee0602c
APHY_DDR_PLL_VCO_FREQ_CNTRL1 = 0x7ee06030
APHY_DDR_PLL_MDIV_VALUE = 0x7ee06034
APHY_DDR_PLL_LOCK_STATUS = 0x7ee06048
APHY_DDR_PLL_PWRDWN = 0x7ee06058
APHY_ADDR_PAD_DRV_SLEW_CTRL = 0x7ee06068
APHY_ADDR_PVT_COMP_CTRL = 0x7ee06070
APHY_ADDR_PVT_COMP_STATUS = 0x7ee06078
APHY_PHY_BIST_CNTRL_SPR = 0x7ee06080
DPHY_GLBL_DQ_DLL_RESET = 0x7ee07004
DPHY_GLBL_MSTR_DLL_LOCK_STAT = 0x7ee07018
DPHY_BOOT_READ_DQS_GATE_CTRL = 0x7ee07040
DPHY_DQ_PHY_MISC_CTRL = 0x7ee07048
DPHY_DQ_PAD_DRV_SLEW_CTRL = 0x7ee0704c
DPHY_DQ_PAD_MISC_CTRL = 0x7ee07050
DPHY_DQ_PVT_COMP_CTRL = 0x7ee07054
DPHY_DQ_PVT_COMP_STATUS = 0x7ee0705c
SD_CS, SD_SA, SD_SB, SD_SC, SD_PT2, SD_PT1 = 0x7ee00000, 0x7ee00004, 0x7ee00008, 0x7ee0000c, 0x7ee00010, 0x7ee00014
SD_PHYC, SD_MRT, SD_MR, SD_SD, SD_SE = 0x7ee00060, 0x7ee00064, 0x7ee00090, 0x7ee00094, 0x7ee00098
SD_CS_RESTRT, SD_CS_EN, SD_CS_DPD, SD_CS_STBY, SD_CS_STATEN, SD_CS_STOP = 1, 2, 4, 8, 0x40, 0x80
SD_CS_SDUP, SD_CS_DEL_KEEP, SD_CS_ASHDN_T_LSB = 0x8000, 0x40000, 19
SD_MR_DONE, SD_MR_TIMEOUT, SD_MR_HI_Z, SD_MR_RW = 0x80000000, 0x40000000, 0x20000000, 0x10000000
SD_SA_POWSAVE, SD_SA_CLKSTOP, SD_SA_PGEHLDE, SD_SA_RFSH_T_LSB = 1, 0x80, 0x100, 16
SD_SB_EIGHTBANK, SD_SB_REORDER = 0x10, 0x80
MR_DEVICE_FEATURE_2, MR_IO_CONFIG, MR_MANUFACTURER_ID, MR_METRICS, MR_CALIBRATION = 2, 3, 5, 8, 10

# --- timing (g_InitSdramParameters) -----------------------------------------
T = dict(tREFI=3113, tRFCab=50, tRRD=2, tWR=7, tWTR=4, tRPab=7, tRC=24, tXP=1,
         tRASmin=15, tRPpb=6, tRCD=6, tFAW=18, tRTP=1, tXSR=54,
         tINIT1=40, tINIT3=79800, tINIT5=3990)
SA = (T['tREFI'] << SD_SA_RFSH_T_LSB) | SD_SA_PGEHLDE | SD_SA_CLKSTOP | SD_SA_POWSAVE | 0x3214
def SB(banklow, rowbits, colbits):
    return SD_SB_REORDER | (banklow << 5) | SD_SB_EIGHTBANK | (rowbits << 2) | colbits
SB_1GB, SB_512MB = SB(3, 3, 3), SB(2, 2, 2)
SC = (T['tRFCab'] << 24) | (T['tRRD'] << 20) | (T['tWR'] << 8) | (T['tWTR'] << 4) | 3
SDv = ((T['tRPab'] << 28) | (T['tRC'] << 20) | (T['tXP'] << 16) | (T['tRASmin'] << 8)
       | (T['tRPpb'] << 4) | T['tRCD'])
SE = (1 << 28) | (4 << 20) | (T['tFAW'] << 12) | (T['tRTP'] << 8) | T['tXSR']
PT1 = (T['tINIT3'] << 8) | T['tINIT1']
PT2 = T['tINIT5']
MRT = 3
CS_ON = ((((4 << SD_CS_ASHDN_T_LSB) | SD_CS_STATEN | SD_CS_EN)
          & ~(SD_CS_STOP | SD_CS_STBY)) | SD_CS_RESTRT)

DVAR = 0x8001f100
(D_STEP, D_MR5, D_MR8, D_CS, D_BADADDR, D_BADVAL, D_OLDMRT) = range(7)
RAM = 0xc0000000                      # uncached SDRAM alias
TEST_AT = (0x0, 0xff00000, 0x1ff00000, 0x2ff00000, 0x3ff00000)
PATS = (0xaaaaaaaa, 0xff00aa00, 0x99999999, 0xaaaaaaaa)


class DRAM:
    def __init__(self, a, store, sd):
        self.a, self.store, self.sd, self.n = a, store, sd, 0

    def tag(self, s):
        self.n += 1
        return 'dr_%s_%d' % (s, self.n)

    def w(self, addr, v): self.store(addr, v)

    def rd(self, reg, addr):
        self.a.mov(1, addr); self.a.ld(reg, 1)

    def save(self, reg, idx):
        self.a.mov(1, DVAR + 4 * idx); self.a.st(reg, 1)

    def rmw(self, addr, andm=0xffffffff, orm=0):   # *addr = (*addr & andm) | orm
        a = self.a
        self.rd(0, addr)
        if andm != 0xffffffff: a.opi('and', 0, andm)
        if orm: a.opi('or', 0, orm)
        a.mov(1, addr); a.st(0, 1)

    def wait(self, step, addr, mask, value):       # until (*addr & mask) == value
        a = self.a; t, d = self.tag('w'), self.tag('wd')
        a.mov(10, step); self.sd.t0()
        a.label(t)
        self.rd(2, addr); a.opi('and', 2, mask); a.mov(3, value); a.op('cmp', 2, 3)
        a.b('eq', d, short=False)
        self.sd.elapsed_ge(1000000, 'dram_fail')
        a.b('al', t, short=False)
        a.label(d)

    # --- clock manager / PHY helpers --------------------------------------
    def update_begin(self, step):
        self.rmw(CM_SDCCTL, orm=PASS | CM_SDCCTL_UPDATE)
        self.wait(step, CM_SDCCTL, CM_SDCCTL_ACCPT, CM_SDCCTL_ACCPT)

    def update_end(self, step):
        self.rmw(CM_SDCCTL, andm=~CM_SDCCTL_UPDATE & 0xffffffff, orm=PASS)
        self.wait(step, CM_SDCCTL, CM_SDCCTL_ACCPT, 0)

    def set_ctrl(self, step, ctrl):
        self.update_begin(step)
        self.rmw(CM_SDCCTL, andm=~CM_SDCCTL_CTRL & 0xffffffff, orm=PASS | (ctrl << 12))
        self.update_end(step + 1)

    def reset_phy_dll(self, step):
        self.w(APHY_PHY_BIST_CNTRL_SPR, 0x30)
        self.w(DPHY_GLBL_DQ_DLL_RESET, 1); self.w(APHY_GLBL_ADDR_DLL_RESET, 1)
        for _ in range(4):
            self.rd(0, SD_CS)                       # stall
        self.w(DPHY_GLBL_DQ_DLL_RESET, 0); self.w(APHY_GLBL_ADDR_DLL_RESET, 0)
        self.wait(step, DPHY_GLBL_MSTR_DLL_LOCK_STAT, 0xffff, 0xffff)

    def write_mr(self, step, addr, data, wait):
        a = self.a
        self.wait(step, SD_MR, SD_MR_DONE, SD_MR_DONE)
        self.w(SD_MR, (addr & 0xff) | ((data & 0xff) << 8) | SD_MR_RW)
        if wait:
            self.wait(step + 1, SD_MR, SD_MR_DONE, SD_MR_DONE)
            self.rd(2, SD_MR); a.opi('btest', 2, 30)
            a.b('ne', 'dram_fail', short=False)

    def read_mr(self, step, addr, idx):            # DVAR[idx] = MR data
        a = self.a
        self.wait(step, SD_MR, SD_MR_DONE, SD_MR_DONE)
        self.w(SD_MR, addr & 0xff)
        self.wait(step + 1, SD_MR, SD_MR_DONE, SD_MR_DONE)
        self.rd(2, SD_MR)
        a.mov(10, step + 2); a.opi('btest', 2, 30); a.b('ne', 'dram_fail', short=False)
        a.opi('lsr', 2, 16); a.opi('and', 2, 0xff)
        self.save(2, idx)

    # --- the sequence -------------------------------------------------------
    def run(self):
        """Code 0x3nn on failure (D_STEP), 0 on success."""
        a = self.a
        a.mov(0, 0xffffffff); self.save(0, D_STEP)
        a.mov(0, 0)
        for i in range(1, D_OLDMRT):
            self.save(0, i)
        self.w(PM_SMPS, PASS | 1)
        self.w(A2W_SMPS_LDO1, PASS | 0x40000)
        self.w(A2W_SMPS_LDO0, PASS | 0)
        self.rmw(A2W_XOSC_CTRL, orm=PASS | A2W_XOSC_CTRL_DDREN)
        # step 1: low-frequency clock from the crystal, controller up, calibrate
        self.w(CM_SDCDIV, PASS | (1 << 12))
        self.rmw(CM_SDCCTL, andm=0xfffffff0, orm=PASS | CM_SRC_OSC)
        self.rmw(CM_SDCCTL, orm=PASS | CM_SDCCTL_ENAB)
        self.wait(0x301, CM_SDCCTL, CM_SDCCTL_BUSY, CM_SDCCTL_BUSY)
        self.set_ctrl(0x302, 0)
        # reset_phy()
        self.w(SD_PHYC, 1); self.sd.udelay(64); self.w(SD_PHYC, 0)
        self.w(DPHY_DQ_PHY_MISC_CTRL, 7); self.w(DPHY_DQ_PAD_MISC_CTRL, 0)
        self.w(DPHY_BOOT_READ_DQS_GATE_CTRL, 0x11)
        self.reset_phy_dll(0x304)
        self.w(APHY_PHY_BIST_CNTRL_SPR, 0)
        for reg, v in ((SD_SA, 0x006e3395), (SD_SB, 0x0f9), (SD_SC, 0x6000431),
                       (SD_SD, 0x10000011), (SD_SE, 0x10106000), (SD_PT1, 0x0af002),
                       (SD_PT2, 0x8c), (SD_MRT, 0x3), (SD_CS, 0x200042)):
            self.w(reg, v)
        self.wait(0x305, SD_CS, SD_CS_SDUP, SD_CS_SDUP)
        self.write_mr(0x306, MR_DEVICE_FEATURE_2, 4, False)      # RL 6 / WL 3
        # calibrate_pvt_early(), BCM2837 ("st"): dq_slew 2, IO config 3
        self.write_mr(0x308, 0xff, 0, True)
        self.write_mr(0x30a, MR_DEVICE_FEATURE_2, 4, True)
        self.w(APHY_ADDR_PAD_DRV_SLEW_CTRL, 0x333)
        self.w(DPHY_DQ_PAD_DRV_SLEW_CTRL, (2 << 8) | (2 << 4) | 3)
        self.w(APHY_PHY_BIST_CNTRL_SPR, 0x20)
        self.w(APHY_ADDR_PVT_COMP_CTRL, 1)
        self.wait(0x30c, APHY_ADDR_PVT_COMP_STATUS, 2, 2)
        self.w(DPHY_DQ_PVT_COMP_CTRL, 1)
        self.wait(0x30d, DPHY_DQ_PVT_COMP_STATUS, 2, 2)
        self.w(APHY_PHY_BIST_CNTRL_SPR, 0)
        self.rd(0, SD_MRT); self.save(0, D_OLDMRT)
        self.w(SD_MRT, 20)
        self.w(SD_MR, MR_CALIBRATION | (0xff << 8) | SD_MR_RW | SD_MR_HI_Z)
        self.wait(0x30e, SD_MR, SD_MR_DONE, SD_MR_DONE)
        a.mov(1, DVAR + 4 * D_OLDMRT); a.ld(0, 1); a.mov(1, SD_MRT); a.st(0, 1)
        self.write_mr(0x310, MR_IO_CONFIG, 3, False)
        # identify the part
        self.read_mr(0x312, MR_MANUFACTURER_ID, D_MR5)
        self.read_mr(0x315, MR_METRICS, D_MR8)
        a.mov(1, DVAR + 4 * D_MR8); a.ld(0, 1)
        a.mov(12, SB_1GB); a.opi('cmp', 0, 0x58); a.b('eq', 'dram_sb', short=False)
        a.mov(12, SB_512MB); a.opi('cmp', 0, 0x18); a.b('eq', 'dram_sb', short=False)
        a.mov(10, 0x318); a.b('al', 'dram_fail', short=False)     # only 512MB/1GB
        a.label('dram_sb')
        # step 2: reset_with_timing(), master DDR PLL at 400 MHz
        self.rmw(SD_CS, andm=~(SD_CS_DEL_KEEP | SD_CS_DPD | SD_CS_RESTRT) & 0xffffffff,
                 orm=SD_CS_STBY)
        self.wait(0x320, SD_CS, SD_CS_SDUP, 0)
        self.update_begin(0x321)
        self.rmw(CM_SDCCTL, andm=~(CM_SDCCTL_ENAB | CM_SDCCTL_CTRL) & 0xffffffff, orm=PASS)
        self.update_end(0x322)
        self.w(APHY_DDR_PLL_PWRDWN, 0); self.w(APHY_DDR_PLL_GLOBAL_RESET, 0)
        self.w(APHY_DDR_PLL_POST_DIV_RESET, 0)
        self.w(APHY_DDR_PLL_VCO_FREQ_CNTRL0, (1 << 16) | 0x53)
        self.w(APHY_DDR_PLL_VCO_FREQ_CNTRL1, 0); self.w(APHY_DDR_PLL_MDIV_VALUE, 0)
        self.w(APHY_DDR_PLL_GLOBAL_RESET, 1)
        self.wait(0x323, APHY_DDR_PLL_LOCK_STATUS, 1 << 16, 1 << 16)
        self.w(APHY_DDR_PLL_POST_DIV_RESET, 1)
        self.set_ctrl(0x324, 4)
        self.w(SD_SA, SA)
        a.mov(1, SD_SB); a.st(12, 1)
        for reg, v in ((SD_SC, SC), (SD_SD, SDv), (SD_SE, SE), (SD_PT1, PT1),
                       (SD_PT2, PT2), (SD_MRT, MRT)):
            self.w(reg, v)
        self.reset_phy_dll(0x326)
        self.wait(0x327, APHY_GLBL_ADR_DLL_LOCK_STAT, 0xffffffff, 3)
        self.w(APHY_PHY_BIST_CNTRL_SPR, 0)
        self.w(SD_CS, CS_ON)
        self.rd(0, SD_CS); self.save(0, D_CS)
        self.selftest()
        a.mov(0, 0); self.save(0, D_STEP)
        a.b('al', 'dram_end', short=False)
        a.label('dram_fail')
        self.save(10, D_STEP)
        self.rd(0, SD_CS); self.save(0, D_CS)
        a.label('dram_end')

    def selftest(self):
        """Write/verify 16 KiB of patterns at five places (1 GiB part);
        on mismatch record address and value, code 0x33n."""
        a = self.a
        for k, off in enumerate(TEST_AT):
            base = RAM + off
            fill, chk, bad, ok = self.tag('fill'), self.tag('chk'), self.tag('bad'), self.tag('ok')
            if off >= 0x1ff00000:                    # 512 MiB parts stop here
                a.mov(1, DVAR + 4 * D_MR8); a.ld(0, 1); a.opi('cmp', 0, 0x58)
                a.b('ne', 'dram_tdone', short=False)
            a.mov(12, base); a.mov(3, base + 0x4000)
            a.label(fill)
            for p in PATS:
                a.mov(0, p); a.st(0, 12); a.opi('add', 12, 4)
            a.op('cmp', 12, 3); a.b('ne', fill, short=False)
            a.mov(12, base)
            a.label(chk)
            for p in PATS:
                a.ld(0, 12); a.mov(2, p); a.op('cmp', 0, 2); a.b('ne', bad, short=False)
                a.opi('add', 12, 4)
            a.op('cmp', 12, 3); a.b('ne', chk, short=False)
            a.b('al', ok, short=False)
            a.label(bad)
            self.save(12, D_BADADDR); self.save(0, D_BADVAL)
            a.mov(10, 0x330 + k); a.b('al', 'dram_fail', short=False)
            a.label(ok)
        a.label('dram_tdone')

    def report(self, puts_hex):
        for text, idx in (('\r\n  SDRAM step=0x', D_STEP), (' MR5=0x', D_MR5),
                          (' MR8=0x', D_MR8), (' SD_CS=0x', D_CS),
                          (' bad@0x', D_BADADDR), ('=0x', D_BADVAL)):
            puts_hex(text, DVAR + 4 * idx)
