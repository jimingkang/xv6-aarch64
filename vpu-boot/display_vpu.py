"""HDMI scanout from the VPU stage-1: PLLH, HDMI, PixelValve 2 and HVS.

SPDX-License-Identifier: GPL-2.0-or-later

A fixed 1280x720@60 HDMI mode (or 640x480 with MODE=vga), 32 bpp, two buffers stacked
vertically at FB_PA, the layout bcm2708_fb.c asks the firmware for.  The
sequence follows the Linux vc4 driver for BCM2835 (drivers/gpu/drm/vc4:
vc4_hdmi.c, vc4_hdmi_phy.c, vc4_crtc.c, vc4_hvs.c), the HDMI power domain from
drivers/pmdomain/bcm/bcm2835-power.c and PLLH from drivers/clk/bcm/
clk-bcm2835.c, GPL-2.0.  Every wait has a timeout; the first one that
expires leaves its step code (0x5nn) in A_DSTEP and the sequence goes on, so
the report shows how far the hardware got.

Order (vc4_crtc_atomic_enable): HDMI power, HSM clock, PLLH (pixel clock),
HDMI core reset, PHY reset, HDMI timings, PV2 timings, HVS channel 1,
CSC/FIFO, PV2 enable, VID_CTL, DVI mode, FIFO recenter.
"""
import os
from arm_vpu import (PASS, ST_CLO, CM_SRC_PLLC_PER, CM_ENAB, CM_GATE, A2W_XOSC_CTRL,
                     AVAR, A_DSTEP, A_LOCK, A_SCHED, A_PVSTAT, A_HVSSTAT,
                     A_HDREV0, A_HDMCTL, A_HDREV1, A_HVSBASE, A_ECTRL0, A_ECTRL1, A_ECTRL2, A_PLLD, CM_SRC_PLLD_PER, CM_MASH1)

# mode.  Default 1280x720@60 (CEA VIC 4, 74.25 MHz, +hsync +vsync): what
# start.elf picks from the EDID of the Hitachi TV on the bench, which shows
# nothing at all for 640x480.  make MODE=vga (VPU_MODE=vga): 640x480@60,
# 25.2 MHz, -hsync -vsync (CEA VIC 1).
MODE = os.environ.get('VPU_MODE') or '720p'
if MODE == 'vga':
    HACT, HFP, HSYNC, HBP = 640, 16, 96, 48
    VACT, VFP, VSYNC, VBP = 480, 10, 2, 33
    SYNC_POS = False
else:
    assert MODE == '720p', MODE
    HACT, HFP, HSYNC, HBP = 1280, 110, 40, 220
    VACT, VFP, VSYNC, VBP = 720, 5, 5, 20
    SYNC_POS = True
PITCH = HACT * 4
FB_PA = 0x3c000000                     # start of VC_MEM (mbox_vpu.VC_MEM)
FB_BUS = 0xc0000000 | FB_PA            # uncached alias, as the firmware returns
FB_SIZE = PITCH * VACT * 2
FB_FILL = 0xff203060                   # XRGB: dark blue until xv6 draws

# power / clocks
PM_HDMI, PM_HDMI_RSTDR, PM_HDMI_LDOPD, PM_HDMI_CTRLEN = 0x7e100058, 1 << 19, 1 << 1, 1 << 0
CM_HSMCTL, CM_HSMDIV = 0x7e101088, 0x7e10108c
A2W_XOSC_PLLCEN, A2W_XOSC_HDMIEN = 0x1, 0x2
CM_PLLH, CM_LOCK = 0x7e101110, 0x7e101114
CM_PLL_ANARST, CM_PLLH_LOADPIX, CM_LOCK_FLOCKH = 0x100, 0x1, 1 << 12
A2W_PLLH_ANA = (0x7e102070, 0x7e102074, 0x7e102078, 0x7e10207c)
A2W_PLLH_CTRL, A2W_PLLH_FRAC, A2W_PLLH_PIX = 0x7e102160, 0x7e102260, 0x7e102560
A2W_PLL_CTRL_PWRDN, A2W_PLL_CTRL_PRST_DISABLE = 1 << 16, 1 << 17
# PLLH VCO = 19.2 MHz * (39 + 393216/2^20) = 756 MHz; PIX channel /3 =
# 252 MHz, then the fixed /10 = 25.2 MHz pixel clock (CEA 640x480@60).
# start.elf runs PLLH at 864 MHz (NDIV 45) with ANA0..3 = 900000, c, 0, 0;
# a 1510.5 MHz VCO with the same analog settings never locked.
PLLH_NDIV, PLLH_FRAC, PLLH_PIXDIV = 39, 393216, 3
if MODE == '720p':
    # start.elf for 720p: PLLH_CTRL=0x21026, FRAC=0xac000, PIX=1:
    # 19.2 MHz * (38 + 704512/2^20) = 742.5 MHz, /1, fixed /10 = 74.25 MHz
    PLLH_NDIV, PLLH_FRAC, PLLH_PIXDIV = 38, 0xac000, 1
PLLH_ANA_VALUES = (0x900000, 0xc, 0x0, 0x0)    # as start.elf leaves them
# HDMI: HD block and HDMI core
HD, HDMI = 0x7e808000, 0x7e902000
HD_M_CTL, HD_VID_CTL, HD_CSC_CTL = HD + 0x0c, HD + 0x38, HD + 0x40
HDMI_SW_RESET, HDMI_FIFO_CTL, HDMI_RAM_PACKET = HDMI + 0x04, HDMI + 0x5c, HDMI + 0xa0
HDMI_SCHED, HDMI_HORZA, HDMI_HORZB = HDMI + 0xc0, HDMI + 0xc4, HDMI + 0xc8
HDMI_VERTA0, HDMI_VERTB0, HDMI_VERTA1, HDMI_VERTB1 = HDMI + 0xcc, HDMI + 0xd0, HDMI + 0xd4, HDMI + 0xd8
HDMI_RAM_PACKET_STATUS = HDMI + 0xa4
HDMI_RAM_PACKET_START = HDMI + 0x400  # packet RAM, 0x24 bytes per packet id
HDMI_4C = HDMI + 0x4c                # bit 17 set by start.elf in HDMI mode only
HDMI_TX_PHY_RESET = HDMI + 0x2c0
HDMI_TX_PHY_CTL0 = HDMI + 0x2c4      # bit 25 RNG_PWRDN: start.elf 0x8c000000, ours was 0x8e000000
HDMI_CORE_REV = HDMI + 0x000         # 0x600 on BCM2837; "dbus" when the core is dead
DBUS = 0x64627573
# HDMI analog (A2W), "related to hdmi boost" in librerpi/lk-overlay
# platform/bcm28xx/vc4-hdmi/hdmi.c; written 3..0 like the PLL ANA registers
# Values as start.elf leaves them in 640x480 DVI (hdmi_group=1 hdmi_mode=1);
# we used to write 0x18008e / 0x11c00 / 0x470238 and the monitor stayed dark.
A2W_HDMI_CTL = ((0x7e10208c, 0x40), (0x7e102088, 0x180086),
                (0x7e102084, 0x10c00), (0x7e102080, 0x430218))
# HDMI (not DVI) output: TVs such as the Hitachi on the bench show "no
# signal" for DVI.  make DVI=1 (VPU_DVI=1) restores the old DVI output.
HDMI_MODE = os.environ.get('VPU_DVI') != '1'
# AVI InfoFrame, CEA VIC 1 (640x480p60), RGB full range, 4:3, packed the way
# Linux vc4_hdmi_write_infoframe() lays it into packet RAM: a 24-bit header
# word, then 32-bit / 24-bit words per 7-byte subpacket.
#   HB = 82 02 0d, PB0 = checksum, PB2 = 0x18 (4:3, R = same), PB4 = VIC 1
AVI_ID = 2                           # InfoFrame type 0x82 - 0x80
AVI_WORDS = (0x000d0282, 0x00180056, 0x00000001, 0, 0, 0, 0, 0, 0)
# Packet RAM as start.elf leaves it for 720p (RAM_PACKET_CONFIG=0x10015):
#   id 0: General Control Packet, id 2: AVI (PB1=0x10 A0, PB2=0xa8 16:9,
#   VIC 4), id 4: SPD InfoFrame "Broadcom" / "Videocore".
PACKETS = {2: AVI_WORDS}
if MODE == '720p':
    PACKETS = {
        0: (0x3, 0x10, 0, 0x10, 0, 0x10, 0, 0x10, 0),
        2: (0x000d0282, 0x00a810b3, 0x00000004, 0, 0, 0, 0, 0, 0),
        4: (0x00190183, 0x6f72428f, 0x00636461, 0x69566d6f, 0x006f6564,
            0x65726f63, 0, 0, 0xd),
    }
# HD CSC: 720p is a CE mode, so start.elf converts to limited range RGB
# (CSC_CTL=0x2f and these coefficients at HD+0x44..0x58).
CSC_CTL, CSC_COEF = 1 << 5, ()
if MODE == '720p':
    CSC_CTL = 0x2f
    CSC_COEF = (0, 0x010006e0, 0x06e00000, 0x01000000, 0x000006e0, 0x01000000)
# PixelValve 2 (HDMI)
PV = 0x7e807000
PV_CONTROL, PV_V_CONTROL, PV_VSYNCD_EVEN = PV + 0x00, PV + 0x04, PV + 0x08
PV_HORZA, PV_HORZB, PV_VERTA, PV_VERTB = PV + 0x0c, PV + 0x10, PV + 0x14, PV + 0x18
PV_INTEN, PV_INTSTAT, PV_STAT = PV + 0x24, PV + 0x28, PV + 0x2c
PV_EN, PV_FIFO_CLR, PV_VIDEN, PV_CONTINUOUS = 1 << 0, 1 << 1, 1 << 0, 1 << 1
PV_INT_VFP_START = 1 << 7
PV_CTL = ((46 << 15) | (1 << 14) | (1 << 13) | (1 << 12)   # FIFO level 64-3*6-1,
          | (1 << 2))                                    # CLR_AT_START, UNDERFLOW,
                                                         # WAIT_HSTART, CLK = HDMI
                                                         # (level 46: start.elf PV2_CTL=0x177005)
# HVS
HVS = 0x7e400000
HVS_DISPCTRL, HVS_DISPSTAT, HVS_DISPLIST1 = HVS + 0x00, HVS + 0x04, HVS + 0x24
HVS_DISPECTRL = HVS + 0x0c
ECTRL = os.environ.get('VPU_ECTRL', '')
HVS_DISPCTRL1, HVS_DISPBKGND1, HVS_DISPSTAT1, HVS_DISPBASE1 = HVS + 0x50, HVS + 0x54, HVS + 0x58, HVS + 0x5c
HVS_DLIST = HVS + 0x2000               # dlist word 0; xv6 vc4-native uses 32 and 48
HVS_DLIST_PTR = HVS_DLIST + 4 * 4      # word 4: framebuffer pointer (page flip)
DLIST = (
    (1 << 30) | (7 << 24) | (3 << 13) | (3 << 11) | (1 << 4) | 7,  # VALID, 7 words,
                                       # ABGR order, expand, unity, RGBA8888
    0xff << 24,                        # x = y = 0, fixed alpha 255
    (1 << 30) | (VACT << 16) | HACT,   # fixed alpha, size
    0xc0c0c0c0,                        # context, owned by the HVS
    FB_BUS,                            # pointer 0
    0xc0c0c0c0,                        # pointer context
    PITCH,
    1 << 31)                           # END
# make DLIST=empty (debug): no plane, the HVS only emits its background colour
# and never reads SDRAM; tells an HVS fetch problem from a PV2/HDMI one.
if os.environ.get('VPU_DLIST') == 'empty':
    DLIST = (1 << 31,)


class Display:
    def __init__(self, arm, say=None):
        self.arm, self.a, self.d, self.sd = arm, arm.a, arm.d, arm.sd
        self.say = say

    def mark(self, text):
        """Progress on the UART, flushed: a block that stalls the bus stops
        the VPU, and the last mark shows which one."""
        if self.say:
            self.say(text)
            self.arm.wait_tx_idle()

    def w(self, addr, v):
        self.arm.w(addr, v)

    def wait(self, addr, mask, want, us, code):
        """Poll until (*addr & mask) is non-zero (want=1) or zero (want=0);
        after `us` microseconds record `code` in A_DSTEP (first one only)."""
        a, arm = self.a, self.arm
        t, ok, keep = arm.tag('dw'), arm.tag('dwok'), arm.tag('dwkeep')
        self.sd.t0()
        a.label(t)
        a.mov(1, addr); a.ld(2, 1); a.mov(3, mask); a.op('and', 2, 3); a.opi('cmp', 2, 0)
        a.b('ne' if want else 'eq', ok, short=False)
        a.mov(1, ST_CLO); a.ld(1, 1); a.op('sub', 1, 15); a.mov(2, us); a.op('cmp', 1, 2)
        a.b('lt', t, short=False)
        arm.ldv(0, A_DSTEP); a.opi('cmp', 0, 0); a.b('ne', keep, short=False)
        a.mov(0, code); arm.save(0, A_DSTEP)
        a.label(keep)
        a.label(ok)

    def hdmi_power(self):
        d, sd = self.d, self.sd
        d.rmw(PM_HDMI, orm=PASS | PM_HDMI_RSTDR)
        d.rmw(PM_HDMI, orm=PASS | PM_HDMI_CTRLEN)
        d.rmw(PM_HDMI, andm=~PM_HDMI_LDOPD & 0xffffffff, orm=PASS)
        sd.udelay(200)
        d.rmw(PM_HDMI, andm=~PM_HDMI_RSTDR & 0xffffffff, orm=PASS)
        for reg, v in A2W_HDMI_CTL:
            self.w(reg, PASS | v)

    def hsm_clock(self):
        """HDMI state machine clock.  start.elf leaves CM_HSMCTL = 0x2d6, which
        includes bit 6 (CM_GATE, as in its CM_VPUCTL 0x245 and CM_PERIICTL
        0x40); without it we read back 0x296/0x295 and the HDMI core stays
        "dbus".  Officially CM_HSMCTL = 0x2d6,
        CM_HSMDIV = 0x30e0: PLLD_PER / (3 + 224/4096) = 163.7 MHz, MASH 1.
        Same here when ARM.plld() locked; otherwise PLLC_PER / 4 = 125 MHz
        (Linux asks for at least 120 MHz).  The HDMI core stalls the bus
        without it."""
        a, arm = self.a, self.arm
        pllc, done = arm.tag('hsmc'), arm.tag('hsmd')
        if os.environ.get('VPU_HSM') == 'pllc':
            # Experiment (make HSM=pllc): exactly librerpi/lk-overlay's
            # clock_set_hsm(125 MHz, PLLC_PER): divider, then source + ENAB.
            self.w(CM_HSMCTL, PASS | CM_GATE | CM_SRC_PLLC_PER)
            self.w(CM_HSMDIV, PASS | (4 << 12))
            self.w(CM_HSMCTL, PASS | CM_GATE | CM_SRC_PLLC_PER | CM_ENAB)
            return
        arm.ldv(0, A_PLLD); a.opi('cmp', 0, 0); a.b('ne', pllc, short=False)
        self.w(CM_HSMCTL, PASS | CM_GATE | CM_MASH1 | CM_SRC_PLLD_PER)
        self.w(CM_HSMDIV, PASS | 0x30e0)
        self.w(CM_HSMCTL, PASS | CM_GATE | CM_MASH1 | CM_SRC_PLLD_PER | CM_ENAB)
        a.b('al', done, short=False)
        a.label(pllc)
        self.w(CM_HSMCTL, PASS | CM_GATE | CM_SRC_PLLC_PER)
        self.w(CM_HSMDIV, PASS | (4 << 12))
        self.w(CM_HSMCTL, PASS | CM_GATE | CM_SRC_PLLC_PER | CM_ENAB)
        a.label(done)

    def pllh(self):
        """bcm2835_pll_off / set_rate / on, then the PIX divider."""
        a, d = self.a, self.d
        d.rmw(A2W_XOSC_CTRL, orm=PASS | A2W_XOSC_PLLCEN | A2W_XOSC_HDMIEN)
        self.w(CM_PLLH, PASS | CM_PLL_ANARST)
        ctrl = PLLH_NDIV | (1 << 12)                         # PDIV = 1
        self.w(A2W_PLLH_CTRL, PASS | ctrl | A2W_PLL_CTRL_PWRDN)
        # ANA: KA = 2, KI low = 2 (ANA0); KP = 6, no prediv (ANA1).  Written
        # 3..0: ANA0 latches the set (bcm2835_pll_write_ana).
        for r, v in zip(reversed(A2W_PLLH_ANA), reversed(PLLH_ANA_VALUES)):
            self.w(r, PASS | v)
        self.w(A2W_PLLH_FRAC, PASS | PLLH_FRAC)
        self.w(A2W_PLLH_CTRL, PASS | ctrl | A2W_PLL_CTRL_PWRDN)
        self.w(A2W_PLLH_CTRL, PASS | ctrl)                   # power up
        self.w(CM_PLLH, PASS)                                # out of reset
        self.wait(CM_LOCK, CM_LOCK_FLOCKH, 1, 100000, 0x501)
        self.w(A2W_PLLH_CTRL, PASS | ctrl | A2W_PLL_CTRL_PRST_DISABLE)
        self.w(A2W_PLLH_PIX, PASS | PLLH_PIXDIV)             # channel on, /3
        self.w(CM_PLLH, PASS | CM_PLLH_LOADPIX)
        self.w(CM_PLLH, PASS)
        a.mov(1, CM_LOCK); a.ld(0, 1); self.arm.save(0, A_LOCK)

    def hdmi_configure(self):
        """Rest of vc4_hdmi_reset, vc4_hdmi_phy_init, pre_crtc_configure (DVI)."""
        d, sd = self.d, self.sd
        self.w(HDMI_SW_RESET, 3); self.w(HDMI_SW_RESET, 0)   # HDMI | FORMAT_DETECT
        self.w(HDMI_TX_PHY_RESET, 0xf << 16); self.w(HDMI_TX_PHY_RESET, 0)
        d.rmw(HDMI_TX_PHY_CTL0, andm=~(1 << 25) & 0xffffffff)  # RNG on, as start.elf
        d.rmw(HDMI_SCHED, orm=(1 << 15) | (1 << 5))          # MANUAL_FORMAT, IGNORE_VSYNC_PREDICTS
        # VPOS (bit 13) / HPOS (bit 14) for +vsync/+hsync (start.elf 720p: 0x6500)
        self.w(HDMI_HORZA, HACT | ((3 << 13) if SYNC_POS else 0))
        self.w(HDMI_HORZB, (HBP << 20) | (HSYNC << 10) | HFP)
        verta = (VSYNC << 20) | (VFP << 13) | VACT
        self.w(HDMI_VERTA0, verta); self.w(HDMI_VERTA1, verta)
        self.w(HDMI_VERTB0, VBP); self.w(HDMI_VERTB1, VBP)

    def hd_reset(self):
        """First half of vc4_hdmi_reset: HD_M_CTL SW_RST, then ENABLE.  Linux
        and librerpi/lk-overlay (hdmi.c, vc4_hdmi_reset) do this before any
        access to the HDMI core at 0x7e902000; lk-overlay does not even need
        PLLH for it.  Without HD_M_CTL.ENABLE the core reads back "dbus".
        HDMI_CORE_REV before and after, and HD_M_CTL, go into the report."""
        a, arm, sd = self.a, self.arm, self.sd
        a.mov(1, HDMI_CORE_REV); a.ld(0, 1); arm.save(0, A_HDREV0)
        self.w(HD_M_CTL, 1 << 2); sd.udelay(1)               # SW_RST
        self.w(HD_M_CTL, 0)
        self.w(HD_M_CTL, 1 << 0)                             # ENABLE
        sd.udelay(10)
        a.mov(1, HD_M_CTL); a.ld(0, 1); arm.save(0, A_HDMCTL)
        a.mov(1, HDMI_CORE_REV); a.ld(0, 1); arm.save(0, A_HDREV1)

    def pixel_valve(self):
        """vc4_crtc_config_pv: PV2 timings, disabled."""
        self.w(PV_V_CONTROL, 0)
        self.w(PV_CONTROL, 0)
        self.w(PV_CONTROL, PV_FIFO_CLR)
        self.w(PV_HORZA, (HBP << 16) | HSYNC)
        self.w(PV_HORZB, (HFP << 16) | HACT)
        self.w(PV_V_CONTROL, PV_CONTINUOUS)
        self.w(PV_VSYNCD_EVEN, 0)
        self.w(PV_VERTA, (VBP << 16) | VSYNC)
        self.w(PV_VERTB, (VFP << 16) | VACT)
        self.w(PV_INTEN, 0)
        self.w(PV_CONTROL, PV_FIFO_CLR | PV_CTL)

    def hvs(self):
        """Display list 0 on HVS channel 1 (feeds PV2), as vc4-native does."""
        # Global HVS enable first, as Linux (vc4_hvs_bind) does long before
        # any channel is set up: with DISPCTRL.ENABLE still clear the
        # channel registers below read back 0 (DISPBASE1=0, DISPBKGND1=0)
        # and channel 1 stays in MODE INIT with a zero-sized FIFO.
        # DISPECTRL as found (reported on the UART: "vpu-boot ECTRL=...").
        a = self.a
        a.mov(1, HVS_DISPECTRL); a.ld(0, 1); self.arm.save(0, A_ECTRL0)
        # make ECTRL=pre (experiment): clear bit 31 while the HVS is still
        # disabled, in case the bit only takes a write before DISPCTRL.ENABLE.
        if ECTRL == 'pre':
            self.d.rmw(HVS_DISPECTRL, andm=0x7fffffff)
        self.d.rmw(HVS_DISPCTRL, andm=~(3 << 18) & 0xffffffff, orm=(1 << 31) | (3 << 18))
        # make ECTRL=1|se|pre (make nosecure): DISPECTRL is left at its reset
        # value 0x813f0000, start.elf leaves 0x71bf0000.  Bit 31 (SECURE_MODE
        # in Linux vc4_regs.h): with it set, ARM stores to the HVS stall the
        # CPU that issues them (board, ab82595).  1 and pre clear bit 31
        # (pre also before the enable above), se writes start.elf's value.
        if ECTRL in ('1', 'pre'):
            self.d.rmw(HVS_DISPECTRL, andm=0x7fffffff)
        elif ECTRL in ('se', 'fw'):
            self.w(HVS_DISPECTRL, 0x71bf0000)
        if ECTRL == 'fw':
            # make ECTRL=fw (experiment): DISPCTRL as start.elf leaves it too,
            # 0x9a0c0fff (panic levels bits 30:25, interrupt enables 11:0);
            # ARM stores to the HVS work under start.elf.
            self.w(HVS_DISPCTRL, 0x9a0c0fff)
        a.mov(1, HVS_DISPECTRL); a.ld(0, 1); self.arm.save(0, A_ECTRL1)
        # The display-list RAM ignores writes while DISPCTRL.ENABLE is clear
        # too: written before the enable, the board read back power-on junk
        # in words 0..31 (word 0 = 0xdff72ffe) and channel 1 scanned that.
        for i, v in enumerate(DLIST):
            self.w(HVS_DLIST + 4 * i, v)
        self.w(HVS_DISPCTRL1, 0)
        self.w(HVS_DISPCTRL1, 1 << 30)                       # channel reset
        self.w(HVS_DISPCTRL1, 0)
        self.w(HVS_DISPBASE1, (12287 << 16) | 6144)          # COB split as Linux
        self.w(HVS_DISPBKGND1, 1 << 31)                      # AUTOHS
        self.w(HVS_DISPLIST1, 0)
        self.w(HVS_DISPSTAT, 0xffffffff)
        self.w(HVS_DISPCTRL1, (1 << 31) | (HACT << 12) | VACT)
        a = self.a
        a.mov(1, HVS_DISPBASE1); a.ld(0, 1); self.arm.save(0, A_HVSBASE)

    def hdmi_enable(self):
        """pre_crtc_enable (CSC, FIFO), PV2 on, post_crtc_enable (DVI)."""
        d, sd = self.d, self.sd
        for i, v in enumerate(CSC_COEF):                     # HD+0x44..0x58
            self.w(HD_CSC_CTL + 4 + 4 * i, v)
        self.w(HD_CSC_CTL, CSC_CTL)                          # 0x20 VGA: CSC off; 0x2f 720p
        self.w(HDMI_FIFO_CTL, 1 << 0)                        # MASTER_SLAVE_N
        d.rmw(PV_CONTROL, orm=PV_EN)
        d.rmw(PV_V_CONTROL, orm=PV_VIDEN)
        # ENABLE, FRAME_COUNTER_RESET, VSYNC_LOW, HSYNC_LOW, CLRRGB.  No
        # UNDERFLOW_ENABLE: start.elf leaves HD_VID_CTL = 0x98000000.
        if SYNC_POS:                                         # start.elf 720p: 0x80000000
            self.w(HD_VID_CTL, (1 << 31) | (1 << 29))
        else:
            self.w(HD_VID_CTL, (1 << 31) | (1 << 29) | (1 << 28) | (1 << 27) | (1 << 23))
        d.rmw(HD_VID_CTL, andm=~(1 << 18) & 0xffffffff)      # BLANKPIX off
        if HDMI_MODE:
            # vc4_hdmi_encoder_post_crtc_enable, is_hdmi branch; start.elf
            # (hdmi_mode=1, no hdmi_drive) leaves SCHED=0xcb02b,
            # RAM_PACKET_CONFIG=0x10015, register 0x4c bit 17 set.
            d.rmw(HDMI_4C, orm=1 << 17)
            d.rmw(HDMI_SCHED, orm=1)                         # MODE_HDMI
            self.wait(HDMI_SCHED, 1 << 1, 1, 100000, 0x506)  # HDMI_ACTIVE sets
            self.w(HDMI_RAM_PACKET, 0)
            ids = 0
            for pid, words in sorted(PACKETS.items()):
                base = HDMI_RAM_PACKET_START + 0x24 * pid
                for i, v in enumerate(words):
                    self.w(base + 4 * i, v)
                ids |= 1 << pid
            self.w(HDMI_RAM_PACKET, (1 << 16) | ids)         # ENABLE | packets
            self.wait(HDMI_RAM_PACKET_STATUS, 1 << AVI_ID, 1, 100000, 0x507)
        else:
            d.rmw(HDMI_RAM_PACKET, andm=~(1 << 16) & 0xffffffff) # DVI: no packets
            d.rmw(HDMI_SCHED, andm=~1 & 0xffffffff)              # MODE_HDMI off
            self.wait(HDMI_SCHED, 1 << 1, 0, 100000, 0x502)      # HDMI_ACTIVE clears
        # vc4_hdmi_recenter_fifo, twice
        for _ in range(2):
            d.rmw(HDMI_FIFO_CTL, andm=0xefff & ~(1 << 6))
            d.rmw(HDMI_FIFO_CTL, andm=0xefff, orm=1 << 6)
            if _ == 0:
                sd.udelay(1000)
        self.wait(HDMI_FIFO_CTL, 1 << 14, 1, 10000, 0x503)   # RECENTER_DONE
        if not HDMI_MODE:
            self.w(HDMI_FIFO_CTL, 1 << 0)                    # start.elf DVI leaves 0x1

    def fill(self):
        """Both buffers to FB_FILL, so a working link shows as a blue screen."""
        a, arm = self.a, self.arm
        t = arm.tag('fill')
        a.mov(0, FB_FILL); a.mov(5, FB_BUS); a.mov(4, FB_BUS + FB_SIZE)
        a.label(t)
        a.st(0, 5); a.opi('add', 5, 4); a.op('cmp', 5, 4)
        a.b('lt', t, short=False)

    def init(self):
        a, arm = self.a, self.arm
        a.mov(0, 0); arm.save(0, A_DSTEP)
        self.mark('\r\n  display: fill')
        self.fill()
        self.mark(' hdmi-power')
        self.hdmi_power()
        self.mark(' hsm')
        self.hsm_clock()
        self.mark(' pllh')
        self.pllh()
        # Without a locked PLLH the HDMI core does not answer ("dbus") and a
        # running PV2/HVS without a pixel clock has hung the system later on:
        # leave the scanout off and let the report say why.
        skip = arm.tag('dskip')
        arm.ldv(0, A_DSTEP); a.opi('cmp', 0, 0); a.b('ne', skip, short=False)
        self.mark(' hd-reset')
        self.hd_reset()
        # The HDMI core answers "dbus" while it is not clocked/powered: then
        # stop here too (step 0x505), with nothing enabled.
        alive = arm.tag('dalive')
        a.mov(1, HDMI_CORE_REV); a.ld(0, 1); a.mov(2, DBUS); a.op('cmp', 0, 2)
        a.b('ne', alive, short=False)
        a.mov(0, 0x505); arm.save(0, A_DSTEP); a.b('al', skip, short=False)
        a.label(alive)
        self.mark(' hdmi')
        self.hdmi_configure()
        self.mark(' pv2')
        self.pixel_valve()
        # make DISP_STOP=hvs / pv2 (bisecting the hang once the chain runs):
        # stop before the HVS channel, or before PV2/HDMI are enabled.  PV2
        # stays disabled in both, so xv6 keeps the firmware backend.
        stop = os.environ.get('VPU_DISP_STOP', '')
        if stop != 'hvs':
            self.mark(' hvs')
            self.hvs()
        if stop not in ('hvs', 'pv2'):
            self.mark(' enable')
            self.hdmi_enable()
        self.mark(' done' if not stop else ' stop-' + stop)
        a.label(skip)
        self.wait(HVS_DISPSTAT1, 0x3f << 12, 1, 100000, 0x504)  # frame counter moves
        for reg, idx in ((HDMI_SCHED, A_SCHED), (PV_STAT, A_PVSTAT), (HVS_DISPSTAT1, A_HVSSTAT),
                         (HVS_DISPECTRL, A_ECTRL2)):
            a.mov(1, reg); a.ld(0, 1); arm.save(0, idx)
