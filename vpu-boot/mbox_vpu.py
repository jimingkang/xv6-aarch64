"""A minimal VideoCore property-mailbox server for the VPU stage-1.

After the ARM is released the VPU no longer idles: it plays the part of
start.elf for the property channel (8).  The ARM writes the physical address
of a tag buffer | 8 to its mailbox 1; we answer each tag in place, set the
buffer's response code and write the same word back to mailbox 0.

Supported tags answer as the real firmware would on a Pi 3B+, with values our
stage-1 actually set up; power, domain, GPIO-expander and clock-set requests
are acknowledged (USB/IMAGE were powered before the ARM started); the
UNICAM1 domain also switches the CSI1 PHY power in PM_CAM1.  Unknown
tags are left without the response bit, which drivers treat as failure.

Register use: r0-r5 scratch, r6 buffer, r7 tag pointer, r8 tag id,
r9 value size, r10 debug block, r11 mailbox word, r12 buffer end.
"""
import display_vpu as dv
VPU_MAIL1_RD, VPU_MAIL1_STA = 0x7e00b9a0, 0x7e00b9b8      # ARM -> VPU (ARM_1_MAIL1)
VPU_MAIL0_WRT, VPU_MAIL0_STA = 0x7e00b980, 0x7e00b998     # VPU -> ARM (ARM_1_MAIL0)
MS_FULL, MS_EMPTY = 0x80000000, 0x40000000
RESP = 0x80000000

MVAR = 0x8001f300
(M_COUNT, M_LASTTAG) = range(2)

# Debug block the ARM can read: ARM physical 0xf00 (end of page 0, which xv6
# maps for the spin table), written through the uncached 0xC alias.
DBG = 0xc0000f00
DBG_MAGIC = 0x4d425653                 # 'MBVS'
(D_MAGIC, D_BEAT, D_COUNT, D_STAGE, D_WORD, D_TAG, D_STA, D_TIME) = range(8)
ST_CLO = 0x7e003004                   # system timer, 1 MHz
PM_PASSWD = 0x5a000000
PM_CAM1, PM_CAM_ON = 0x7e100048, 0x7   # CTRLEN | LDOLPEN | LDOHPEN (bcm2835-power.c)
PM_DOMAIN_UNICAM1 = 14

BOARD_REV = 0x00a020d3                 # Pi 3B+ rev 1.3, 1 GB, Sony UK
ARM_MEM = (0x00000000, 0x3c000000)
VC_MEM = (0x3c000000, 0x03000000)
CLOCKS = {1: 250000000,                # EMMC
          2: 48000000,                 # UART
          3: 470000000,                # ARM (PLLB 939 MHz / 2)
          4: 250000000,                # CORE
          5: 250000000,                # V3D
          9: 25200000,                 # PIXEL (PLLH, display_vpu.py)
          10: 250000000}               # PWM

class MBOX:
    def __init__(self, a, store):
        self.a, self.store, self.n = a, store, 0

    def tag(self, s):
        self.n += 1
        return 'mb_%s_%d' % (s, self.n)

    def val(self, reg, i):             # reg = value word i of the current tag
        a = self.a
        a.op('mov', 1, 7); a.opi('add', 1, 12 + 4 * i); a.ld(reg, 1)

    def setval(self, i, v):            # value word i = v (int or ('r', n))
        a = self.a
        if isinstance(v, tuple):
            a.op('mov', 1, 7); a.opi('add', 1, 12 + 4 * i); a.st(v[1], 1)
        else:
            a.mov(0, v); a.op('mov', 1, 7); a.opi('add', 1, 12 + 4 * i); a.st(0, 1)

    def respond(self, nbytes):
        a = self.a
        a.mov(0, RESP | nbytes); a.op('mov', 1, 7); a.opi('add', 1, 8); a.st(0, 1)
        a.b('al', 'mb_next', short=False)

    def fb_offset_set(self):           # pan: y in 0..VACT, clamp, repoint dlist 0
        a = self.a; ok = self.tag('yok')
        self.val(2, 1)
        a.mov(3, dv.VACT); a.op('cmp', 2, 3); a.b('ls', ok, short=False)
        a.mov(2, dv.VACT)
        a.label(ok)
        self.setval(0, 0); self.setval(1, ('r', 2))
        a.mov(3, dv.PITCH); a.op('mul', 2, 3); a.mov(3, dv.FB_BUS); a.op('add', 2, 3)
        a.mov(1, dv.HVS_DLIST_PTR); a.st(2, 1)

    def fb_scanout_set(self):          # xv6 tag 0x48020: scan this bus address
        # The ARM allocated the frames itself (buddy) with our HACT x VACT
        # geometry and PITCH; it passes a frame's bus address (0xC alias) and
        # we repoint list 0's plane at it, exactly like a pan.  Only the VPU
        # writes HVS display-list memory: ARM stores to it hung the board.
        a = self.a
        self.val(2, 0)
        a.mov(1, dv.HVS_DLIST_PTR); a.st(2, 1)
        self.setval(0, ('r', 2))

    def fb_offset_get(self):           # y back from the dlist pointer
        a = self.a; t, done = self.tag('yg'), self.tag('ygd')
        a.mov(1, dv.HVS_DLIST_PTR); a.ld(2, 1); a.mov(3, dv.FB_BUS); a.op('sub', 2, 3)
        a.mov(4, 0); a.mov(3, dv.PITCH)
        a.label(t)
        a.op('cmp', 2, 3); a.b('lo', done, short=False)
        a.op('sub', 2, 3); a.opi('add', 4, 1); a.b('al', t, short=False)
        a.label(done)
        self.setval(0, 0); self.setval(1, ('r', 4))

    def fb_wait_vsync(self):           # PV2 vertical front porch, 50 ms at most
        a = self.a; t, done = self.tag('vs'), self.tag('vsd')
        self.store(dv.PV_INTSTAT, dv.PV_INT_VFP_START)
        a.mov(1, ST_CLO); a.ld(5, 1)
        a.label(t)
        a.mov(1, dv.PV_INTSTAT); a.ld(2, 1); a.opi('and', 2, dv.PV_INT_VFP_START)
        a.opi('cmp', 2, 0); a.b('ne', done, short=False)
        a.mov(1, ST_CLO); a.ld(2, 1); a.op('sub', 2, 5); a.mov(3, 50000); a.op('cmp', 2, 3)
        a.b('lo', t, short=False)
        a.label(done)
        self.setval(0, 0)

    def dbg(self, idx, reg):           # DBG[idx] = reg (uses r1; r10 = DBG)
        a = self.a
        a.op('mov', 1, 10)
        if idx:
            a.opi('add', 1, 4 * idx)
        a.st(reg, 1)

    def dbg_stage(self, v):            # uses r0, r1
        self.a.mov(0, v); self.dbg(D_STAGE, 0)

    def serve(self):
        a = self.a
        a.mov(0, 0); a.mov(1, MVAR); a.st(0, 1)
        # The Boot ROM may leave VPU interrupts enabled; a peripheral the ARM
        # turns on later (USB, ...) must not send us to a vector we never set.
        a._i(2, lambda pc: b'\x05\x00')                  # di
        a.mov(10, DBG)
        for i in range(1, 8):
            self.dbg(i, 0)
        a.mov(0, DBG_MAGIC); self.dbg(D_MAGIC, 0)
        a.label('mb_wait')
        self.dbg_stage(1)
        a.label('mb_poll')
        a.op('mov', 1, 10); a.opi('add', 1, 4 * D_BEAT); a.ld(0, 1); a.opi('add', 0, 1); a.st(0, 1)
        a.mov(1, ST_CLO); a.ld(0, 1); self.dbg(D_TIME, 0)
        a.mov(1, VPU_MAIL1_STA); a.ld(2, 1); a.mov(3, MS_EMPTY); a.op('and', 2, 3)
        a.opi('cmp', 2, 0); a.b('ne', 'mb_poll', short=False)
        a.mov(1, VPU_MAIL1_RD); a.ld(11, 1)
        a.mov(1, MVAR); a.ld(0, 1); a.opi('add', 0, 1); a.st(0, 1)
        self.dbg(D_COUNT, 0); self.dbg(D_WORD, 11); self.dbg_stage(2)
        a.op('mov', 0, 11); a.opi('and', 0, 0xf); a.opi('cmp', 0, 8)
        a.b('ne', 'mb_reply', short=False)                 # other channels: echo
        # buffer: ARM physical address -> uncached VC alias
        a.op('mov', 6, 11); a.opi('and', 6, 0x3ffffff0); a.opi('or', 6, 0xc0000000)
        a.ld(12, 6)                                        # size, sanity-checked:
        a.opi('cmp', 12, 12); a.b('lt', 'mb_reply', short=False)       # too small
        a.mov(2, 1024); a.op('cmp', 12, 2); a.b('gt', 'mb_reply', short=False)
        a.op('add', 12, 6)                                 # end = buf + size
        a.op('mov', 7, 6); a.opi('add', 7, 8)
        a.label('mb_tag')
        a.op('cmp', 7, 12); a.b('ge', 'mb_done', short=False)
        a.ld(8, 7); a.opi('cmp', 8, 0); a.b('eq', 'mb_done', short=False)
        a.mov(1, MVAR + 4 * M_LASTTAG); a.st(8, 1)
        self.dbg(D_TAG, 8)
        a.op('mov', 1, 7); a.opi('add', 1, 4); a.ld(9, 1)
        a.mov(2, 1024); a.op('cmp', 9, 2); a.b('gt', 'mb_done', short=False)
        handlers = []
        def on(tagid, fn):
            lab = 'mb_h_%x' % tagid
            a.mov(2, tagid); a.op('cmp', 8, 2); a.b('eq', lab, short=False)
            handlers.append((lab, fn))
        on(0x00000001, lambda: (self.setval(0, 0x5f1e7c00), self.respond(4)))   # firmware rev
        on(0x00010001, lambda: (self.setval(0, 0), self.respond(4)))            # board model
        on(0x00010002, lambda: (self.setval(0, BOARD_REV), self.respond(4)))
        on(0x00010004, lambda: (self.setval(0, 0xb827eb00), self.setval(1, 0x0001), self.respond(8)))  # serial
        on(0x00010005, lambda: (self.setval(0, ARM_MEM[0]), self.setval(1, ARM_MEM[1]), self.respond(8)))
        on(0x00010006, lambda: (self.setval(0, VC_MEM[0]), self.setval(1, VC_MEM[1]), self.respond(8)))
        def power_get():                                   # [id, state] -> on
            self.setval(1, 1); self.respond(8)
        def power_set():                                   # echo with bit0 (on) / bit1 clear
            self.val(0, 1); a.opi('and', 0, 1); self.setval(1, ('r', 0)); self.respond(8)
        on(0x00020001, power_get)
        on(0x00028001, power_set)
        on(0x00020002, lambda: (self.setval(1, 1000), self.respond(8)))         # power timing
        def clock_get():
            done = self.tag('clk')
            self.val(3, 0)
            for cid, hz in CLOCKS.items():
                nxt = self.tag('clkn')
                a.opi('cmp', 3, cid); a.b('ne', nxt, short=False)
                self.setval(1, hz); a.b('al', done, short=False)
                a.label(nxt)
            self.setval(1, 0)
            a.label(done)
            self.respond(8)
        for t in (0x00030002, 0x00030004, 0x00030007, 0x00030047):  # rate, max, min, measured
            on(t, clock_get)
        on(0x00030001, lambda: (self.setval(1, 1), self.respond(8)))            # clock state
        on(0x00038001, lambda: (self.respond(8)))                               # set clock state
        on(0x00038002, lambda: (self.respond(8)))                               # set clock rate: echo
        on(0x00030006, lambda: (self.setval(0, 45000), self.respond(8)))        # temperature
        on(0x0003000a, lambda: (self.setval(1, 85000), self.respond(8)))        # max temperature
        on(0x00030012, lambda: (self.setval(0, 0), self.respond(4)))            # enable QPU
        on(0x00030030, lambda: (self.setval(1, 1), self.respond(8)))            # get domain
        def domain_set():
            # Echo, except UNICAM1 (firmware id 14 = dt-binding 13 + 1): like
            # start.elf, switch the CSI1 PHY in PM_CAM1 (CTRLEN, LDOLPEN,
            # LDOHPEN).  Without the LDOs the lanes leave LP-stop but no
            # packet is ever received.
            skip, off, wr = self.tag('dskip'), self.tag('doff'), self.tag('dwr')
            self.val(3, 0); a.opi('cmp', 3, PM_DOMAIN_UNICAM1); a.b('ne', skip, short=False)
            self.val(3, 1)
            a.mov(1, PM_CAM1); a.ld(2, 1); a.opi('and', 2, 0x00fffff8)
            a.opi('btest', 3, 0); a.b('eq', off, short=False)
            a.opi('or', 2, PM_CAM_ON)
            a.label(off)
            a.opi('or', 2, PM_PASSWD); a.st(2, 1)
            a.label(skip)
            self.respond(8)
        on(0x00038030, domain_set)                                              # set domain
        on(0x00030041, lambda: (self.setval(1, 0), self.respond(8)))            # expander gpio get
        on(0x00038041, lambda: (self.setval(0, 0), self.respond(8)))            # expander gpio set: ok
        on(0x00030043, lambda: (self.respond(24)))                              # gpio config get
        on(0x00038043, lambda: (self.setval(0, 0), self.respond(24)))           # gpio config set: ok
        on(0x00030058, lambda: (self.respond(8)))                               # notify xhci/reboot: ok
        # framebuffer: the fixed 640x480x32, two-buffer scanout display_vpu.py set up
        on(0x00040001, lambda: (self.setval(0, dv.FB_BUS), self.setval(1, dv.FB_SIZE), self.respond(8)))
        on(0x00040008, lambda: (self.setval(0, dv.PITCH), self.respond(4)))     # pitch
        for t in (0x00040003, 0x00048003):                                      # physical size
            on(t, lambda: (self.setval(0, dv.HACT), self.setval(1, dv.VACT), self.respond(8)))
        for t in (0x00040004, 0x00048004):                                      # virtual size
            on(t, lambda: (self.setval(0, dv.HACT), self.setval(1, 2 * dv.VACT), self.respond(8)))
        for t in (0x00040005, 0x00048005):                                      # depth
            on(t, lambda: (self.setval(0, 32), self.respond(4)))
        for t in (0x00040006, 0x00048006):                                      # pixel order: RGB
            on(t, lambda: (self.setval(0, 1), self.respond(4)))
        on(0x00040009, lambda: (self.fb_offset_get(), self.respond(8)))
        on(0x00048009, lambda: (self.fb_offset_set(), self.respond(8)))
        on(0x0004800e, lambda: (self.fb_wait_vsync(), self.respond(4)))
        on(0x00048020, lambda: (self.fb_scanout_set(), self.respond(4)))     # xv6: scanout base
        a.b('al', 'mb_next', short=False)                  # unknown: leave untouched
        for lab, fn in handlers:
            a.label(lab); fn()
        a.label('mb_next')
        a.op('add', 7, 9); a.opi('add', 7, 12)
        a.opi('add', 7, 3); a.opi('and', 7, ~3 & 0xffffffff)
        a.b('al', 'mb_tag', short=False)
        a.label('mb_done')
        a.mov(0, RESP); a.op('mov', 1, 6); a.opi('add', 1, 4); a.st(0, 1)
        # Read the buffer back through the same uncached alias before ringing
        # the ARM: the stores must have reached SDRAM when it reads them.
        self.dbg_stage(3)
        a.op('mov', 7, 6)
        a.label('mb_flush')
        a.ld(0, 7); a.opi('add', 7, 4); a.op('cmp', 7, 12); a.b('lt', 'mb_flush', short=False)
        a.op('mov', 1, 6); a.opi('add', 1, 4); a.ld(0, 1)
        a.label('mb_reply')
        self.dbg_stage(4)
        a.label('mb_rpoll')
        a.mov(1, VPU_MAIL0_STA); a.ld(2, 1); self.dbg(D_STA, 2)
        a.mov(3, MS_FULL); a.op('and', 2, 3)
        a.opi('cmp', 2, 0); a.b('ne', 'mb_rpoll', short=False)
        a.mov(1, VPU_MAIL0_WRT); a.st(11, 1)
        a.b('al', 'mb_wait', short=False)
