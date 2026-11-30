"""SDHOST (GPIO48-53) driver for the VPU stage-1, emitted through vpuasm.

Follows kernel/drivers/mmc/host/sdhost.c (the ARM xv6 driver), with polling
PIO and system-timer timeouts.  SDHOST is clocked by the core (VPU) clock,
which the Boot ROM leaves on the 19.2 MHz crystal.

Register use: r0-r5, r10 (step id), r12, r13 (RCA<<16), r14 (SDHC), r15
(timer).  Results go to the VAR_* words so the repeated report can print
them.  Every failing step jumps to sd_fail with its step id in r10.
"""
ST_CLO = 0x7e003004
GPIO = 0x7e200000
SD_BASE = 0x7e202000
SDCMD, SDARG, SDTOUT, SDCDIV, SDRSP0 = 0x00, 0x04, 0x08, 0x0c, 0x10
SDHSTS, SDVDD, SDEDM, SDHCFG, SDHBCT, SDDATA, SDHBLC = 0x20, 0x30, 0x34, 0x38, 0x3c, 0x40, 0x50
CMD_NEW, CMD_FAIL, CMD_BUSY, CMD_NORESP, CMD_LONGRESP, CMD_READ = 0x8000, 0x4000, 0x800, 0x400, 0x200, 0x40
HSTS_ERROR, HSTS_CLEAR = 0xf8, 0x7f8
HCFG_WIDE_INT, HCFG_REL_CMD, HCFG_SLOW_CARD = 2, 1, 8
CORE_HZ = 19200000

VAR = 0x8001f000                 # result words, in L2 above the code
(V_STEP, V_HSTS, V_CMD, V_OCR, V_RCA, V_SIG, V_P1TYPE, V_P1LBA,
 V_VBRSIG, V_FATLBA, V_DATALBA, V_SPC, V_CLUS, V_SECI, V_KCLUS, V_KSIZE,
 V_KMAGIC, V_KNCLUS, V_FATCACHE, V_FCLUS, V_FSIZE, V_ROOTCL, V_KW0,
 V_CFG, V_DST, V_LSTEP, V_LW0, V_LBYTES, V_NENT, V_NRCL) = range(30)
BUF0 = 0x80010000                # MBR
BUF1 = 0x80010200                # partition 1 boot sector
BUF2 = 0x80010400                # directory / file data sector
BUF3 = 0x80010600                # cached FAT sector
CFGBUF = 0x80011000              # config.txt, first cluster (<= 4 sectors)
LFNBUF = 0x80011800              # long file name being assembled
TGT = 0x80011a00                 # file name to look for (lower case)

class SD:
    def __init__(self, a, store):
        self.a, self.store, self.n = a, store, 0
        self.fail = 'sd_fail'            # where a failing step jumps

    def tag(self, s):
        self.n += 1
        return 'sd_%s_%d' % (s, self.n)

    # --- small helpers -------------------------------------------------------
    def rd(self, reg, off):
        self.a.mov(1, SD_BASE + off); self.a.ld(reg, 1)

    def wr(self, off, val):              # val: int or ('r', n)
        if isinstance(val, tuple):
            self.a.mov(1, SD_BASE + off); self.a.st(val[1], 1)
        else:
            self.store(SD_BASE + off, val)

    def save(self, reg, idx):
        self.a.mov(1, VAR + 4 * idx); self.a.st(reg, 1)

    def t0(self):
        self.a.mov(1, ST_CLO); self.a.ld(15, 1)

    def elapsed_ge(self, us, label):     # branch if now - t0 >= us
        a = self.a
        a.mov(1, ST_CLO); a.ld(1, 1); a.op('sub', 1, 15)
        a.mov(2, us); a.op('cmp', 1, 2)
        a.b('ge', label, short=False)

    def udelay(self, us):
        a = self.a; t = self.tag('ud')
        self.t0(); a.label(t)
        a.mov(1, ST_CLO); a.ld(1, 1); a.op('sub', 1, 15)
        a.mov(2, us); a.op('cmp', 1, 2)
        a.b('lt', t)

    def fail_if(self, reg, mask):        # if reg & mask: fail
        a = self.a
        a.opi('and', reg, mask); a.opi('cmp', reg, 0)
        a.b('ne', self.fail, short=False)

    def wait_cmd_idle(self):
        a = self.a; t = self.tag('idle'); d = self.tag('idled')
        self.t0(); a.label(t)
        self.rd(2, SDCMD); a.opi('and', 2, CMD_NEW); a.opi('cmp', 2, 0)
        a.b('eq', d, short=False)
        self.elapsed_ge(1000000, self.fail)
        a.b('al', t, short=False)
        a.label(d)

    def cmd(self, step, opcode, arg, flags=0, resp=None):
        """arg: int or ('r', n).  resp: register for SDRSP0."""
        a = self.a
        a.mov(10, 0x100 | step)          # failure code: 0x1nn
        self.wait_cmd_idle()
        self.rd(2, SDHSTS); self.wr(SDHSTS, ('r', 2))
        self.wr(SDARG, arg)
        self.wr(SDCMD, (opcode & 0x3f) | flags | CMD_NEW)
        self.wait_cmd_idle()
        self.rd(2, SDCMD); self.fail_if(2, CMD_FAIL)
        self.rd(2, SDHSTS); self.fail_if(2, HSTS_ERROR)
        if resp is not None:
            self.rd(resp, SDRSP0)

    # --- card bring-up ---------------------------------------------------------
    def init(self):
        a, store = self.a, self.store
        a.mov(0, 0xffffffff); self.save(0, V_STEP)
        a.mov(0, 0)
        for i in range(1, V_NRCL + 1):
            self.save(0, i)
        a.mov(0, 0xffffffff); self.save(0, V_LSTEP)
        a.mov(1, TGT); a.mov(0, 0); a.st(0, 1, 'b')
        # GPIO48-53 -> ALT0; pull-up on CMD/DAT0-3 (49-53), none on CLK
        a.mov(1, GPIO + 0x10); a.ld(0, 1)
        a.opi('and', 0, ~(0x3f << 24)); a.opi('or', 0, (4 << 24) | (4 << 27)); a.st(0, 1)
        a.mov(1, GPIO + 0x14); a.ld(0, 1)
        a.opi('and', 0, ~0xfff); a.opi('or', 0, 0x924); a.st(0, 1)
        store(GPIO + 0x94, 2); self.udelay(5)
        store(GPIO + 0x9c, 0x003e0000); self.udelay(5)
        store(GPIO + 0x94, 0); store(GPIO + 0x9c, 0)
        # reset_host()
        for off, v in ((SDVDD, 0), (SDCMD, 0), (SDARG, 0), (SDTOUT, 0xf00000),
                       (SDCDIV, 0x7ff), (SDHSTS, HSTS_CLEAR), (SDHCFG, 0),
                       (SDHBCT, 0), (SDHBLC, 0)):
            self.wr(off, v)
        self.rd(0, SDEDM)
        a.opi('and', 0, ~((0x1f << 14) | (0x1f << 9)))
        a.opi('or', 0, (4 << 14) | (4 << 9))
        self.wr(SDEDM, ('r', 0))
        self.udelay(20000)
        self.wr(SDVDD, 1)
        self.udelay(20000)
        div = CORE_HZ // 400000 - 2                   # 46 -> 400 kHz
        self.wr(SDCDIV, div); self.wr(SDTOUT, CORE_HZ // (div + 2) // 2)
        self.udelay(1000)
        a.mov(13, 0); a.mov(14, 0)
        self.cmd(0x00, 0, 0, CMD_NORESP)
        self.cmd(0x08, 8, 0x1aa, resp=3)              # SD v2 cards only
        a.opi('and', 3, 0xfff); a.mov(2, 0x1aa); a.op('cmp', 3, 2)
        a.b('ne', self.fail, short=False)
        # ACMD41 until the card is ready (bit 31), up to ~1 s
        a.mov(12, 1000)
        a.label('sd_acmd41')
        self.cmd(0x37, 55, ('r', 13))
        self.cmd(0x29, 41, 0x40ff8000, resp=3)
        a.opi('btest', 3, 31)
        a.b('ne', 'sd_ready', short=False)
        self.udelay(1000)
        a.mov(10, 0x141)
        a.opi('sub', 12, 1); a.opi('cmp', 12, 0)
        a.b('eq', self.fail, short=False)
        a.b('al', 'sd_acmd41', short=False)
        a.label('sd_ready')
        self.save(3, V_OCR)
        a.op('mov', 14, 3); a.opi('lsr', 14, 30); a.opi('and', 14, 1)   # SDHC
        self.cmd(0x02, 2, 0, CMD_LONGRESP)
        self.cmd(0x03, 3, 0, resp=13)
        a.mov(2, 0xffff0000); a.op('and', 13, 2)
        self.save(13, V_RCA)
        a.mov(10, 0x133); a.opi('cmp', 13, 0); a.b('eq', self.fail, short=False)
        self.cmd(0x07, 7, ('r', 13), CMD_BUSY)
        # SDSC cards address bytes and need CMD16; SDHC addresses sectors
        a.opi('cmp', 14, 0); a.b('ne', 'sd_hc', short=False)
        self.cmd(0x16, 16, 512)
        a.label('sd_hc')
        # data clock: 19.2 MHz / (2 + 2) = 4.8 MHz, 1-bit bus
        self.wr(SDHCFG, HCFG_WIDE_INT | HCFG_REL_CMD | HCFG_SLOW_CARD)
        self.wr(SDCDIV, 2); self.wr(SDTOUT, CORE_HZ // 4 // 2)
        self.udelay(1000)

    def read_sector(self, step, lba_reg, buf):
        """Read one 512-byte sector (LBA in lba_reg) to buf; clobbers r0-r5."""
        a = self.a
        a.op('mov', 3, lba_reg)
        nb = self.tag('nb')
        a.opi('cmp', 14, 0); a.b('ne', nb)
        a.opi('shl', 3, 9)
        a.label(nb)
        self.wr(SDHBCT, 512); self.wr(SDHBLC, 1)
        self.cmd(step, 17, ('r', 3), CMD_READ)
        if isinstance(buf, tuple):
            a.op('mov', 5, buf[1])
        else:
            a.mov(5, buf)
        a.mov(4, 128)
        word, wait, got = self.tag('w'), self.tag('wf'), self.tag('got')
        a.label(word)
        self.t0()
        a.label(wait)
        self.rd(2, SDEDM); a.opi('lsr', 2, 4); a.opi('and', 2, 0x1f)
        a.opi('cmp', 2, 0); a.b('ne', got, short=False)
        self.rd(2, SDHSTS); self.fail_if(2, HSTS_ERROR)
        self.elapsed_ge(1000000, self.fail)
        a.b('al', wait, short=False)
        a.label(got)
        self.rd(2, SDDATA); a.st(2, 5)
        a.opi('add', 5, 4)
        a.opi('sub', 4, 1); a.opi('cmp', 4, 0)
        a.b('ne', word, short=False)
        # wait_data_idle(): FSM back to IDENT/DATA, or force out of READWAIT
        idle, force, done = self.tag('di'), self.tag('force'), self.tag('done')
        self.t0()
        a.label(idle)
        self.rd(0, SDEDM); a.op('mov', 2, 0); a.opi('and', 2, 0xf)
        a.opi('cmp', 2, 0); a.b('eq', done, short=False)
        a.opi('cmp', 2, 1); a.b('eq', done, short=False)
        a.opi('cmp', 2, 4); a.b('eq', force, short=False)
        a.opi('cmp', 2, 0xa); a.b('eq', force, short=False)
        self.elapsed_ge(1000000, self.fail)
        a.b('al', idle, short=False)
        a.label(force)
        a.opi('or', 0, 1 << 19); self.wr(SDEDM, ('r', 0))
        a.label(done)
        self.rd(2, SDHSTS); a.op('mov', 0, 2); self.fail_if(2, HSTS_ERROR)
        self.wr(SDHSTS, ('r', 0))

    def ldh(self, reg, addr):            # 16-bit load from an absolute address
        self.a.mov(1, addr); self.a.ld(reg, 1, 'h')

    def run(self):
        """init, read MBR, read partition 1's boot sector; record results."""
        a = self.a
        self.init()
        a.mov(0, 0); self.read_sector(0x170, 0, BUF0)
        self.ldh(0, BUF0 + 0x1fe); self.save(0, V_SIG)
        a.mov(1, BUF0 + 0x1c2); a.ld(0, 1, 'b'); self.save(0, V_P1TYPE)
        self.ldh(12, BUF0 + 0x1c8); a.opi('shl', 12, 16)
        self.ldh(0, BUF0 + 0x1c6); a.op('or', 12, 0)
        self.save(12, V_P1LBA)
        self.read_sector(0x171, 12, BUF1)
        self.ldh(0, BUF1 + 0x1fe); self.save(0, V_VBRSIG)
        a.mov(0, 0); a.mov(1, BUF1 + 0x5a); a.st(0, 1, 'b')   # NUL after "FAT32   "
        self.fat()
        a.mov(0, 0); self.save(0, V_STEP)
        a.b('al', 'sd_end', short=False)
        a.label('sd_fail')
        self.save(10, V_STEP)
        self.rd(0, SDHSTS); self.save(0, V_HSTS)
        self.rd(0, SDCMD); self.save(0, V_CMD)
        a.label('sd_end')

    # --- FAT32 -------------------------------------------------------------------
    def ldv(self, reg, idx):
        self.a.mov(1, VAR + 4 * idx); self.a.ld(reg, 1)

    def ldm(self, reg, addr, w=''):
        self.a.mov(1, addr); self.a.ld(reg, 1, w)

    def ld_ent(self, reg, off, w=''):    # field of the directory entry at r6
        a = self.a
        a.op('mov', 1, 6); a.opi('add', 1, off); a.ld(reg, 1, w)

    def cluster_lba(self):               # r0 = data_lba + (CLUS-2)*spc + SECI
        a = self.a
        self.ldv(0, V_CLUS); a.opi('sub', 0, 2)
        self.ldv(2, V_SPC); a.op('mul', 0, 2)
        self.ldv(2, V_DATALBA); a.op('add', 0, 2)
        self.ldv(2, V_SECI); a.op('add', 0, 2)

    def fat_next(self):
        """V_CLUS = FAT[V_CLUS] & 0x0fffffff, also left in r0."""
        a = self.a; skip = self.tag('fatc')
        self.ldv(0, V_CLUS)
        a.op('mov', 11, 0); a.opi('and', 11, 0x7f); a.opi('shl', 11, 2)
        a.opi('lsr', 0, 7)
        self.ldv(2, V_FATLBA); a.op('add', 0, 2)
        self.ldv(2, V_FATCACHE); a.op('cmp', 0, 2)
        a.b('eq', skip, short=False)
        self.save(0, V_FATCACHE)
        self.read_sector(0x74, 0, BUF3)
        a.label(skip)
        a.mov(1, BUF3); a.op('add', 1, 11); a.ld(0, 1)
        a.opi('and', 0, 0x0fffffff)
        self.save(0, V_CLUS)

    def fat(self):
        """Find KERNEL8.IMG in the root directory, read its first sector and
        walk its cluster chain.  Failure codes 0x2nn, reads 0x172-0x174."""
        a = self.a
        a.mov(0, 0xffffffff); self.save(0, V_FATCACHE)
        a.mov(10, 0x201)                                   # 512 bytes/sector only
        self.ldm(0, BUF1 + 0x0b, 'b'); self.ldm(2, BUF1 + 0x0c, 'b')
        a.opi('shl', 2, 8); a.op('or', 0, 2)
        a.mov(2, 512); a.op('cmp', 0, 2); a.b('ne', self.fail, short=False)
        self.ldm(0, BUF1 + 0x0e, 'h')                      # reserved sectors
        self.ldv(2, V_P1LBA); a.op('add', 0, 2); self.save(0, V_FATLBA)
        self.ldm(2, BUF1 + 0x10, 'b'); self.ldm(3, BUF1 + 0x24)
        a.op('mul', 2, 3); a.op('add', 0, 2); self.save(0, V_DATALBA)
        self.ldm(0, BUF1 + 0x0d, 'b'); self.save(0, V_SPC)
        self.ldm(0, BUF1 + 0x2c); self.save(0, V_CLUS)     # root cluster
        self.save(0, V_ROOTCL)
        # --- config.txt: kernel=<name>, default kernel8.img ---
        a.mov(0, 0); self.save(0, V_CFG)
        self.copy_str('fat_s_config', TGT)
        a.bl('fat_find')
        a.opi('cmp', 0, 0); a.b('ne', 'fat_defname', short=False)
        self.parse_config()
        a.b('al', 'fat_havename', short=False)
        a.label('fat_defname')
        self.copy_str('fat_s_kernel8', TGT)
        a.label('fat_havename')
        # --- the kernel ---
        a.bl('fat_find')
        a.mov(10, 0x202)                                   # kernel not found
        a.opi('cmp', 0, 0); a.b('ne', self.fail, short=False)
        self.ldv(0, V_FCLUS); self.save(0, V_KCLUS); self.save(0, V_CLUS)
        self.ldv(0, V_FSIZE); self.save(0, V_KSIZE)
        a.b('al', 'fat_found', short=False)
        a.label('fat_s_config');  a.string('config.txt')
        a.label('fat_s_kernel8'); a.string('kernel8.img'); a.align(2)
        self.find_sub()
        # --- found: first sector, chain length ---
        a.label('fat_found')
        a.mov(0, 0); self.save(0, V_SECI)
        self.cluster_lba(); self.read_sector(0x73, 0, BUF2)
        self.ldm(0, BUF2 + 0x38); self.save(0, V_KMAGIC)   # arm64 Image: "ARM\x64"
        self.ldm(0, BUF2); self.save(0, V_KW0)
        a.mov(0, 1); self.save(0, V_KNCLUS)
        a.label('fat_kchain')
        self.fat_next()
        a.mov(2, 0x0ffffff8); a.op('cmp', 0, 2); a.b('ge', 'fat_kdone', short=False)
        a.mov(10, 0x204)                                   # bad cluster number
        a.opi('cmp', 0, 2); a.b('lt', self.fail, short=False)
        self.ldv(0, V_KNCLUS); a.opi('add', 0, 1); self.save(0, V_KNCLUS)
        a.b('al', 'fat_kchain', short=False)
        a.label('fat_kdone')

    def lower(self, reg):
        a = self.a; t = self.tag('lc')
        a.opi('cmp', reg, 0x41); a.b('lt', t, short=False)
        a.opi('cmp', reg, 0x5a); a.b('gt', t, short=False)
        a.opi('add', reg, 32)
        a.label(t)

    def copy_str(self, label, dst):      # NUL-terminated copy; r0, r6, r11
        a = self.a; t = self.tag('cp')
        a.lea(6, label); a.mov(11, dst)
        a.label(t)
        a.ld(0, 6, 'b'); a.st(0, 11, 'b')
        a.opi('add', 6, 1); a.opi('add', 11, 1)
        a.opi('cmp', 0, 0); a.b('ne', t, short=False)

    def parse_config(self):
        """Read config.txt's first cluster (at most 4 sectors) and copy the
        value of a line starting with kernel= into TGT, lower case.  Falls
        through to fat_defname when there is no such line."""
        a = self.a
        a.mov(0, 1); self.save(0, V_CFG)                   # 1 = config.txt found
        self.ldv(0, V_FCLUS); self.save(0, V_CLUS)
        a.mov(0, 0); self.save(0, V_SECI)
        a.mov(12, CFGBUF)
        a.label('cfg_sec')
        self.cluster_lba(); self.read_sector(0x75, 0, ('r', 12))
        a.mov(2, 512); a.op('add', 12, 2)
        self.ldv(0, V_SECI); a.opi('add', 0, 1); self.save(0, V_SECI)
        self.ldv(2, V_SPC); a.op('cmp', 0, 2); a.b('eq', 'cfg_read', short=False)
        a.opi('cmp', 0, 4); a.b('ne', 'cfg_sec', short=False)
        a.label('cfg_read')
        # NUL-terminate at min(size, bytes read - 1)
        self.ldv(0, V_FSIZE); a.op('mov', 2, 12); a.mov(3, CFGBUF + 1); a.op('sub', 2, 3)
        a.op('cmp', 0, 2); a.b('lt', 'cfg_term', short=False)
        a.op('mov', 0, 2)
        a.label('cfg_term')
        a.mov(1, CFGBUF); a.op('add', 1, 0); a.mov(0, 0); a.st(0, 1, 'b')
        a.mov(6, CFGBUF); a.mov(12, 1)                     # r12 = at line start
        a.label('cfg_ch')
        a.ld(0, 6, 'b'); a.opi('cmp', 0, 0); a.b('eq', 'fat_defname', short=False)
        a.opi('cmp', 12, 0); a.b('eq', 'cfg_next', short=False)
        a.mov(11, 0)
        a.label('cfg_key')
        a.op('mov', 1, 6); a.op('add', 1, 11); a.ld(0, 1, 'b')
        a.lea(2, 'cfg_s_kernel'); a.op('add', 2, 11); a.ld(2, 2, 'b')
        a.opi('cmp', 2, 0); a.b('eq', 'cfg_value', short=False)
        a.op('cmp', 0, 2); a.b('ne', 'cfg_next', short=False)
        a.opi('add', 11, 1); a.b('al', 'cfg_key', short=False)
        a.label('cfg_value')                               # r1 -> value
        a.mov(11, TGT)
        a.label('cfg_vch')
        a.ld(0, 1, 'b')
        for c in (0, 0x0d, 0x0a, 0x20, 0x23, 0x09):
            a.opi('cmp', 0, c); a.b('eq', 'cfg_vend', short=False)
        self.lower(0)
        a.st(0, 11, 'b'); a.opi('add', 1, 1); a.opi('add', 11, 1)
        a.b('al', 'cfg_vch', short=False)
        a.label('cfg_vend')
        a.mov(0, 0); a.st(0, 11, 'b')
        a.mov(0, 2); self.save(0, V_CFG)                   # 2 = kernel= used
        a.b('al', 'cfg_done', short=False)
        a.label('cfg_next')
        a.ld(0, 6, 'b'); a.mov(12, 0)
        a.opi('cmp', 0, 0x0a); a.b('ne', 'cfg_nl', short=False)
        a.mov(12, 1)
        a.label('cfg_nl')
        a.opi('add', 6, 1); a.b('al', 'cfg_ch', short=False)
        a.label('cfg_s_kernel'); a.string('kernel='); a.align(2)
        a.label('cfg_done')

    LFN_OFFS = (1, 3, 5, 7, 9, 14, 16, 18, 20, 22, 24, 28, 30)

    def find_sub(self):
        """bl fat_find: look for TGT (lower case) in the root directory, by
        long name or 8.3 name.  r0 = 0 found (V_FCLUS/V_FSIZE), 1 not.
        No bl inside, so lr survives."""
        a = self.a
        a.label('fat_find')
        self.ldv(0, V_ROOTCL); self.save(0, V_CLUS)
        a.mov(1, LFNBUF); a.mov(0, 0); a.st(0, 1, 'b')
        a.mov(0, 0); self.save(0, V_NENT); self.save(0, V_NRCL)
        a.label('ff_clus')
        self.ldv(0, V_NRCL); a.opi('add', 0, 1); self.save(0, V_NRCL)
        a.mov(0, 0); self.save(0, V_SECI)
        a.label('ff_sec')
        self.cluster_lba(); self.read_sector(0x72, 0, BUF2)
        a.mov(6, BUF2)
        a.label('ff_ent')
        self.ldv(0, V_NENT); a.opi('add', 0, 1); self.save(0, V_NENT)
        a.ld(0, 6, 'b'); a.opi('cmp', 0, 0); a.b('eq', 'ff_none', short=False)
        a.opi('cmp', 0, 0xe5); a.b('eq', 'ff_clear', short=False)
        self.ld_ent(2, 11, 'b'); a.opi('cmp', 2, 0x0f); a.b('eq', 'ff_lfn', short=False)
        a.opi('btest', 2, 3); a.b('ne', 'ff_clear', short=False)     # volume label
        # short entry: if no long name was collected, build "base.ext"
        a.mov(1, LFNBUF); a.ld(0, 1, 'b'); a.opi('cmp', 0, 0)
        a.b('ne', 'ff_cmp', short=False)
        a.mov(11, 0); a.mov(12, LFNBUF)
        a.label('ff_base')
        a.op('mov', 1, 6); a.op('add', 1, 11); a.ld(0, 1, 'b')
        a.opi('cmp', 0, 0x20); a.b('eq', 'ff_ext', short=False)
        self.lower(0); a.st(0, 12, 'b'); a.opi('add', 12, 1)
        a.opi('add', 11, 1); a.opi('cmp', 11, 8); a.b('ne', 'ff_base', short=False)
        a.label('ff_ext')
        self.ld_ent(0, 8, 'b'); a.opi('cmp', 0, 0x20); a.b('eq', 'ff_term', short=False)
        a.mov(0, 0x2e); a.st(0, 12, 'b'); a.opi('add', 12, 1)
        a.mov(11, 8)
        a.label('ff_extc')
        a.op('mov', 1, 6); a.op('add', 1, 11); a.ld(0, 1, 'b')
        a.opi('cmp', 0, 0x20); a.b('eq', 'ff_term', short=False)
        self.lower(0); a.st(0, 12, 'b'); a.opi('add', 12, 1)
        a.opi('add', 11, 1); a.opi('cmp', 11, 11); a.b('ne', 'ff_extc', short=False)
        a.label('ff_term')
        a.mov(0, 0); a.st(0, 12, 'b')
        a.label('ff_cmp')                                  # strcasecmp(LFNBUF, TGT)
        a.mov(11, 0)
        a.label('ff_cmpc')
        a.mov(1, LFNBUF); a.op('add', 1, 11); a.ld(0, 1, 'b'); self.lower(0)
        a.mov(1, TGT); a.op('add', 1, 11); a.ld(2, 1, 'b')
        a.op('cmp', 0, 2); a.b('ne', 'ff_clear', short=False)
        a.opi('cmp', 0, 0); a.b('eq', 'ff_found', short=False)
        a.opi('add', 11, 1); a.b('al', 'ff_cmpc', short=False)
        a.label('ff_lfn')                                  # r0 = sequence byte
        a.opi('btest', 0, 6); a.b('eq', 'ff_lfnput', short=False)
        a.mov(1, LFNBUF); a.mov(2, 0); a.mov(11, 66)      # last part comes first
        a.label('ff_zero')
        a.st(2, 1); a.opi('add', 1, 4); a.opi('sub', 11, 1); a.opi('cmp', 11, 0)
        a.b('ne', 'ff_zero', short=False)
        a.label('ff_lfnput')
        a.opi('and', 0, 0x1f); a.opi('sub', 0, 1); a.mov(2, 13); a.op('mul', 0, 2)
        a.mov(12, LFNBUF); a.op('add', 12, 0)
        for off in self.LFN_OFFS:                          # low byte of UCS-2
            t = self.tag('lfnc')
            self.ld_ent(0, off, 'b')
            a.opi('cmp', 0, 0xff); a.b('ne', t, short=False); a.mov(0, 0)
            a.label(t)
            a.st(0, 12, 'b'); a.opi('add', 12, 1)
        a.b('al', 'ff_next', short=False)
        a.label('ff_clear')
        a.mov(1, LFNBUF); a.mov(0, 0); a.st(0, 1, 'b')
        a.label('ff_next')
        a.opi('add', 6, 32); a.mov(2, BUF2 + 512); a.op('cmp', 6, 2)
        a.b('ne', 'ff_ent', short=False)
        self.ldv(0, V_SECI); a.opi('add', 0, 1); self.save(0, V_SECI)
        self.ldv(2, V_SPC); a.op('cmp', 0, 2); a.b('ne', 'ff_sec', short=False)
        self.fat_next()
        a.mov(2, 0x0ffffff8); a.op('cmp', 0, 2); a.b('ge', 'ff_none', short=False)
        a.b('al', 'ff_clus', short=False)
        a.label('ff_found')
        self.ld_ent(0, 0x14, 'h'); a.opi('shl', 0, 16)
        self.ld_ent(2, 0x1a, 'h'); a.op('or', 0, 2); self.save(0, V_FCLUS)
        self.ld_ent(0, 0x1c); self.save(0, V_FSIZE)
        a.mov(0, 0); a.ret()
        a.label('ff_none')
        a.mov(0, 1); a.ret()

    def load_kernel(self, dst):
        """Copy the kernel's whole cluster chain to dst (SDRAM).  Must run
        after run() succeeded.  V_LSTEP = 0 ok, else the failing step."""
        a = self.a
        self.fail = 'ld_fail'
        a.mov(0, 0xffffffff); self.save(0, V_LSTEP)
        a.mov(0, dst); self.save(0, V_DST)
        self.ldv(0, V_KCLUS); self.save(0, V_CLUS)
        a.label('ld_clus')
        a.mov(0, 0); self.save(0, V_SECI)
        a.label('ld_sec')
        self.cluster_lba()
        self.ldv(12, V_DST); self.read_sector(0x76, 0, ('r', 12))
        self.ldv(0, V_DST); a.mov(2, 512); a.op('add', 0, 2); self.save(0, V_DST)
        self.ldv(0, V_SECI); a.opi('add', 0, 1); self.save(0, V_SECI)
        self.ldv(2, V_SPC); a.op('cmp', 0, 2); a.b('ne', 'ld_sec', short=False)
        self.fat_next()
        a.mov(2, 0x0ffffff8); a.op('cmp', 0, 2); a.b('ge', 'ld_done', short=False)
        a.mov(10, 0x177); a.opi('cmp', 0, 2); a.b('lt', 'ld_fail', short=False)
        a.b('al', 'ld_clus', short=False)
        a.label('ld_done')
        self.ldv(0, V_DST); a.mov(2, dst); a.op('sub', 0, 2); self.save(0, V_LBYTES)
        a.mov(1, dst); a.ld(0, 1); self.save(0, V_LW0)
        a.mov(0, 0); self.save(0, V_LSTEP)
        a.b('al', 'ld_end', short=False)
        a.label('ld_fail')
        self.save(10, V_LSTEP)
        a.label('ld_end')
        self.fail = 'sd_fail'

    def report(self, puts_hex):
        """Emit the report lines; puts_hex(label_text, var_index or None)."""
        for text, idx in (('\r\n  SD step=0x', V_STEP), (' HSTS=0x', V_HSTS),
                          (' CMD=0x', V_CMD), (' OCR=0x', V_OCR),
                          (' RCA=0x', V_RCA),
                          ('\r\n  MBR sig=0x', V_SIG), (' p1 type=0x', V_P1TYPE),
                          (' lba=0x', V_P1LBA),
                          ('\r\n  p1 boot sig=0x', V_VBRSIG),
                          ('\r\n  kernel cluster=0x', V_KCLUS),
                          (' size=0x', V_KSIZE), (' clusters=0x', V_KNCLUS),
                          (' spc=0x', V_SPC),
                          ('\r\n  word0=0x', V_KW0), (' word@0x38=0x', V_KMAGIC),
                          (' config=0x', V_CFG), (' root entries=0x', V_NENT),
                          (' root clusters=0x', V_NRCL)):
            puts_hex(text, VAR + 4 * idx)
