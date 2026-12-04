"""vpu-boot display: no takeover (yesterday, vpu_buddy) vs full takeover
(vc4_native, today), then the camera on the HVS overlay plane (camview -O).

Log lines are from the 2026-12-04 board log (vpu-boot ECTRL=fw,
vpunative=1 vpuectrl=0).  The overlay steps follow vc4_native.c
(plane_apply_locked / vc4_native_overlay_set) and win32k.c (sys_overlay);
camview -O has not run on the board yet.

Layout: serial log (left) | HVS dlist SRAM words 0-95 + DISPLIST1 (middle) |
DDR buffers, actors (ARM, VPU, DMA ch5, DMA ch4), screen and the camview
pipeline (right).  The yellow outline is the list the HVS scans (DISPLACT1).

Render (repo root):
    manim -qh --save_sections --media_dir build/manim \
        tools/manim/vc4_takeover_overlay_anim.py Vc4TakeoverOverlay
    cp build/manim/videos/vc4_takeover_overlay_anim/1080p60/Vc4TakeoverOverlay.mp4 \
       doc/readme/videos/vc4-takeover-overlay.mp4
    python3 tools/manim/make_steps_player.py \
       build/manim/videos/vc4_takeover_overlay_anim/1080p60/sections \
       doc/readme/videos/vc4-takeover-overlay "全接管 + camera overlay 平面"
"""
from manim import *

FONT = "Heiti SC"
MONO = "Menlo"

# dlist SRAM bar: words 0..95
NW = 96
BAR_X, BAR_W = -0.85, 1.6
TOP, H = 2.75, 0.058
VPU_C, RND_C = GREY_B, "#333333"
DESK_C, CUR_C, OVL_C, END_C = BLUE_D, PURPLE_B, TEAL_C, RED_D
L0, L1 = 32, 64                      # list regions (32 words each)

DDR_X, DDR_W = 1.25, 1.35
ACT_X = 3.3
SCR = (5.75, 1.95, 2.4, 1.35)        # x, y, w, h
SCREEN_DESK = "#1f7a7a"


def T(s, size=20, color=WHITE, **kw):
    return Text(s, font=FONT, font_size=size, color=color, **kw)


def M(s, size=14, color=WHITE):
    return Text(s, font=MONO, font_size=size, color=color)


def wy(i):
    return TOP - (i + 0.5) * H


class Vc4TakeoverOverlay(Scene):
    # ------------------------------------------------------------ static
    def build_static(self):
        # log panel
        self.logbox = RoundedRectangle(width=3.9, height=5.7, corner_radius=0.1,
                                       stroke_color=GREY_C, fill_color=BLACK, fill_opacity=0.6)
        self.logbox.move_to([-5.05, -0.1, 0])
        logt = T("串口日志 / 源码", 15, GREY_B).next_to(self.logbox, UP, buff=0.05).align_to(self.logbox, LEFT)
        self.add(self.logbox, logt)
        self.loglines = VGroup()

        # SRAM
        self.cells = VGroup()
        for i in range(NW):
            r = Rectangle(width=BAR_W, height=H, stroke_width=0.3, stroke_color=BLACK,
                          fill_color=VPU_C if i < 8 else RND_C, fill_opacity=0.9)
            r.move_to([BAR_X, wy(i), 0])
            self.cells.add(r)
        bart = T("HVS dlist SRAM（字 0–95）", 13, GREY_B).next_to(self.cells, UP, buff=0.05)
        idx = VGroup(*[M(str(i), 9, GREY_B).next_to(self.cells[i], LEFT, buff=0.04)
                       for i in (0, 8, L0, L0 + 22, L1, L1 + 22, 95)])
        self.lbl_vpu = T("0–7 VPU 的 list", 10, BLACK).move_to([BAR_X, wy(3.5), 0])
        self.lbl_l0 = T("32–63 list 0 区", 10, GREY_B).move_to([BAR_X, wy(47.5), 0])
        self.lbl_l1 = T("64–95 list 1 区", 10, GREY_B).move_to([BAR_X, wy(79.5), 0])
        self.add(self.cells, bart, idx, self.lbl_vpu, self.lbl_l0, self.lbl_l1)

        # DDR
        def ddr(y, h, name, addr, col):
            b = Rectangle(width=DDR_W, height=h, stroke_color=col, fill_color=BLACK, fill_opacity=0.5)
            b.move_to([DDR_X, y, 0])
            t = VGroup(T(name, 10, col), M(addr, 8, GREY_B)).arrange(RIGHT, buff=0.06)
            t.next_to(b, UP, buff=0.02)
            return b, t
        self.s0, s0t = ddr(2.2, 0.5, "slot 0", "c6000000", DESK_C)
        self.s1, s1t = ddr(1.45, 0.5, "slot 1", "c6384000", DESK_C)
        self.cpg, cpgt = ddr(0.82, 0.3, "光标页", "64×64", CUR_C)
        self.ovl = []
        ovlt = []
        for k in range(3):
            b, t = ddr(0.2 - k * 0.55, 0.32, f"overlay 缓冲 {k}", "320×240", OVL_C)
            self.ovl.append(b)
            ovlt.append(t)
        self.scb, scbt = ddr(-1.78, 0.28, "store_cb", "ch5 的 1 个 CB", YELLOW)
        self.cbs, cbst = ddr(-2.4, 0.28, "cbs", "ch4 的 CB 链", GREEN)
        ddrt = T("DDR", 14, GREY_B).move_to([DDR_X, 2.75 + 0.05, 0])
        self.add(ddrt, self.s0, s0t, self.s1, s1t, self.cpg, cpgt, self.scb, scbt, self.cbs, cbst)
        self.ovl_grp = VGroup(*self.ovl, *ovlt)
        self.ovl_grp.set_opacity(0.2)
        self.add(self.ovl_grp)
        self.s0_img = self.desk_img(self.s0, 0)
        self.s1_img = self.desk_img(self.s1, 1)
        self.add(self.s0_img, self.s1_img)

        # actors
        def actor(name, col, y, sub=None):
            b = RoundedRectangle(width=1.9, height=0.5 if sub is None else 0.62, corner_radius=0.08,
                                 stroke_color=col, fill_color=col, fill_opacity=0.18).move_to([ACT_X, y, 0])
            g = VGroup(T(name, 13, col))
            if sub:
                g.add(T(sub, 9, GREY_B))
            g.arrange(DOWN, buff=0.03).move_to(b)
            return VGroup(b, g)
        self.arm = actor("ARM（xv6 内核）", BLUE_B, 2.45, "vc4_native · win32k")
        self.vpu = actor("VPU（vpu-boot）", GREY_B, 1.55, "mailbox tag 0x48020")
        self.ch5 = actor("DMA ch5", YELLOW, 0.45, "写 HVS 字 / 寄存器")
        self.ch4 = actor("DMA ch4", GREEN, -0.55, "拷像素 shadow → slot")
        self.add(self.arm, self.vpu, self.ch5, self.ch4)

        # screen
        x, y, w, h = SCR
        self.scr = Rectangle(width=w, height=h, stroke_color=WHITE, stroke_width=3).move_to([x, y, 0])
        scrt = T("屏幕 1280×720", 11, GREY_B).next_to(self.scr, UP, buff=0.04)
        self.scr_img = self.desk_img(self.scr, 0, camview=True)
        self.frame_no = 0x11
        self.frame_t = M("帧 0x11", 11, GREY_B).next_to(self.scr, DOWN, buff=0.06).align_to(self.scr, LEFT)
        self.irq = VGroup(Dot(radius=0.06, color=GREY_D), M("IRQ 42", 10, GREY_D)).arrange(RIGHT, buff=0.05)
        self.irq.next_to(self.scr, DOWN, buff=0.06).align_to(self.scr, RIGHT)
        self.add(self.scr, scrt, self.scr_img, self.frame_t, self.irq)

        # DISPLIST1 + scan outline: before takeover the VPU list at 0
        self.dl = self.dl_box(0)
        self.scan = self.scan_box(0, 8)
        self.add(self.dl, self.scan)
        # VPU list pointer word 4 -> slot (vpu_buddy)
        self.vptr = self.ptr_arrow(4, self.s0, GREY_B)
        self.add(self.vptr)

        self.title = VGroup()
        self.cap = VGroup()
        self.extra = VGroup()

    # ------------------------------------------------------------ pieces
    def desk_img(self, box, n, camview=False, video=None, cover=False):
        w, h = box.width * 0.94, box.height * 0.86
        bg = Rectangle(width=w, height=h, stroke_width=0, fill_color=SCREEN_DESK, fill_opacity=1).move_to(box)
        bar = Rectangle(width=w, height=h * 0.12, stroke_width=0, fill_color=GREY_D,
                        fill_opacity=1).align_to(bg, DOWN).align_to(bg, LEFT)
        g = VGroup(bg, bar)
        if camview:
            win = Rectangle(width=w * 0.46, height=h * 0.55, stroke_width=1, stroke_color=WHITE,
                            fill_color=GREY_A, fill_opacity=1).move_to(bg.get_center() + [w * 0.12, h * 0.08, 0])
            vid = Rectangle(width=w * 0.40, height=h * 0.40, stroke_width=0,
                            fill_color=interpolate_color(BLUE_E, GOLD_E, ((video or 0) % 5) / 4),
                            fill_opacity=1).move_to(win.get_center() + [0, -h * 0.04, 0])
            g.add(win, vid)
            if cover:
                other = Rectangle(width=w * 0.35, height=h * 0.4, stroke_width=1, stroke_color=WHITE,
                                  fill_color=GREY_B, fill_opacity=1).move_to(bg.get_center() + [w * 0.28, -h * 0.05, 0])
                g.add(other)
        g.add(M(f"#{n}", max(6, int(9 * box.height)), WHITE).next_to(bar, UP, buff=0.01).align_to(bg, RIGHT))
        return g

    def video_rect(self):
        """Screen-space rectangle of camview's video (for the overlay outline)."""
        x, y, w, h = SCR
        w, h = w * 0.94, h * 0.86
        c = np.array([x, y, 0]) + [w * 0.12, h * 0.08 - h * 0.04, 0]
        return Rectangle(width=w * 0.40, height=h * 0.40).move_to(c)

    def dl_box(self, val):
        b = VGroup(M("DISPLIST1", 10, YELLOW), M(f"= 0x{val:x}" if val else "= 0", 13, YELLOW)).arrange(DOWN, buff=0.02)
        r = SurroundingRectangle(b, color=YELLOW, buff=0.05, corner_radius=0.05)
        g = VGroup(r, b).move_to([-2.45, wy(val) - 0.05 if val else 2.4, 0])
        a = Arrow(g.get_right(), [BAR_X - BAR_W / 2, wy(val), 0], buff=0.02, color=YELLOW,
                  stroke_width=3, max_tip_length_to_length_ratio=0.3)
        return VGroup(g, a)

    def scan_box(self, start, n):
        r = Rectangle(width=BAR_W + 0.1, height=n * H + 0.05, stroke_color=YELLOW_A, stroke_width=3.5)
        r.move_to([BAR_X, TOP - (start + n / 2) * H, 0])
        return VGroup(r)

    def ptr_arrow(self, word, box, col):
        start = [BAR_X + BAR_W / 2 + 0.02, wy(word), 0]
        end = box.get_left() + [-0.02, 0, 0]
        return Arrow(start, end, buff=0, color=col, stroke_width=2.2, max_tip_length_to_length_ratio=0.08)

    # ------------------------------------------------------------ narration
    def step(self, key, title, sub, lines, cap):
        self.next_section(key)
        t = VGroup(T(title, 26, YELLOW, weight=BOLD), T(sub, 14, GREY_B)).arrange(RIGHT, buff=0.3,
                                                                                  aligned_edge=DOWN)
        t.to_edge(UP, buff=0.12)
        ll = VGroup(*[M(s, 11, GREY_B if s.startswith(("//", "#")) else GREEN_B) for s in lines])
        if lines:
            ll.arrange(DOWN, aligned_edge=LEFT, buff=0.08)
            if ll.width > self.logbox.width - 0.22:
                ll.scale_to_fit_width(self.logbox.width - 0.22)
            ll.align_to(self.logbox, UP).align_to(self.logbox, LEFT).shift([0.11, -0.14, 0])
        c = T(cap, 16, WHITE).to_edge(DOWN, buff=0.15)
        if c.width > 13.6:
            c.scale_to_fit_width(13.6)
        anims = [FadeOut(self.title), FadeOut(self.cap)]
        if len(self.loglines):
            anims.append(FadeOut(self.loglines))
        if len(self.extra):
            anims.append(FadeOut(self.extra))
        self.play(*anims, run_time=0.3)
        self.extra = VGroup()
        shown = [FadeIn(t), FadeIn(c)]
        if lines:
            shown.append(LaggedStart(*[FadeIn(x, shift=RIGHT * 0.1) for x in ll], lag_ratio=0.2))
        self.play(*shown, run_time=1.1)
        self.wait(1.5)
        self.title, self.loglines, self.cap = t, ll, c

    def caption(self, cap, wait=1.5):
        c = T(cap, 16, WHITE).to_edge(DOWN, buff=0.15)
        if c.width > 13.6:
            c.scale_to_fit_width(13.6)
        self.play(FadeTransform(self.cap, c), run_time=0.4)
        self.cap = c
        self.wait(wait * 1.6 + 0.5)

    def hl(self, k, color=YELLOW):
        return Indicate(self.loglines[k], color=color, scale_factor=1.05)

    def note(self, mob):
        self.extra.add(mob)
        return mob

    # ------------------------------------------------------------ actions
    def ch5_kick(self):
        """ARM writes the CB into store_cb, then CS.ACTIVE on ch5."""
        p = Dot(self.arm.get_left(), radius=0.05, color=BLUE_B)
        self.play(p.animate.move_to(self.scb.get_right()), run_time=0.35)
        self.play(p.animate.move_to(self.ch5.get_left()), Indicate(self.ch5, color=YELLOW), run_time=0.35)
        self.remove(p)

    def ch5_words(self, words, colors, run=0.06):
        for i, c in zip(words, colors):
            p = Dot(self.ch5.get_left(), radius=0.04, color=YELLOW)
            self.play(p.animate.move_to(self.cells[i].get_right()), run_time=run, rate_func=linear)
            self.remove(p)
            self.cells[i].set_fill(c, 0.95)

    def ch5_reg(self, target):
        p = Dot(self.ch5.get_left(), radius=0.06, color=YELLOW)
        self.play(p.animate.move_to(target), run_time=0.5)
        self.remove(p)

    def set_displist(self, val, via_ch5=True):
        if via_ch5:
            self.ch5_reg(self.dl[0].get_right())
        new = self.dl_box(val)
        self.play(Transform(self.dl, new), run_time=0.6)

    def frame_tick(self, n=1, scr_new=None, scan_to=None, irq=False):
        for k in range(n):
            x, y, w, h = SCR
            sweep = Line([x - w / 2, y + h / 2, 0], [x + w / 2, y + h / 2, 0], color=YELLOW, stroke_width=3)
            self.add(sweep)
            self.play(sweep.animate.shift(DOWN * h), run_time=0.3, rate_func=linear)
            self.remove(sweep)
            self.frame_no += 1
            ft = M(f"帧 0x{self.frame_no:x}", 11, GREY_B).move_to(self.frame_t, aligned_edge=LEFT)
            anims = [Transform(self.frame_t, ft)]
            if k == 0 and scan_to is not None:
                anims.append(Transform(self.scan, self.scan_box(*scan_to)))
            if k == 0 and scr_new is not None:
                anims.append(FadeTransform(self.scr_img, scr_new))
            if irq:
                anims.append(Flash(self.irq[0], color=GREEN, flash_radius=0.16))
            self.play(*anims, run_time=0.4)
            if k == 0 and scr_new is not None:
                self.scr_img = scr_new

    def plane_cols(self, planes):
        cols = []
        for p in planes:
            cols += [{"desk": DESK_C, "ovl": OVL_C, "cur": CUR_C}[p]] * 7
        return cols + [END_C]

    def build_list(self, base, planes, run=0.035):
        """build_list(): non-control words first, control words last
        (top plane first), so the HVS never meets half a list."""
        cols = self.plane_cols(planes)
        n = len(cols)
        ctl = [7 * k for k in range(len(planes))][::-1]
        order = [i for i in range(n) if i not in ctl] + ctl
        for i in range(32):
            self.cells[base + i].set_fill(RND_C, 0.9)
        self.ch5_words([base + i for i in order], [cols[i] for i in order], run=run)

    def list_label(self, base, planes, slot):
        names = {"desk": f"桌面 → {slot}", "ovl": "overlay → 视频缓冲", "cur": "光标 → 光标页"}
        g = VGroup()
        for k, p in enumerate(planes):
            g.add(T(names[p], 8, WHITE).move_to([BAR_X, wy(base + 7 * k + 3), 0]))
        g.add(M("END", 7, WHITE).move_to([BAR_X, wy(base + 7 * len(planes)), 0]))
        return g

    def cross(self, a, b, label):
        ln = DashedLine(a, b, color=RED, stroke_width=3, dash_length=0.08)
        x = Cross(stroke_color=RED, stroke_width=5).scale(0.12).move_to(ln.get_center())
        t = T("✗ " + label, 12, RED).move_to([ACT_X, -1.45, 0])
        return VGroup(ln, x, t)

    # ------------------------------------------------------------ scene
    def construct(self):
        self.build_static()
        self.next_section("intro")
        intro = T("vpu-boot 下的显示：全接管 + camera overlay 平面", 34, WHITE, weight=BOLD)
        sub = T("昨天 vpu_buddy（VPU 管 list） vs 今天 vc4_native（ARM 经 DMA ch5 写 list）· camview -O", 18,
                GREY_B).next_to(intro, DOWN)
        bg = Rectangle(width=15, height=8.5, fill_color=BLACK, fill_opacity=0.88, stroke_width=0)
        self.add(bg, intro, sub)
        self.wait(2.5)
        self.play(FadeOut(bg), FadeOut(intro), FadeOut(sub))

        # 1 · yesterday -------------------------------------------------
        self.step("s1", "1 · 昨天：没接管", "退到 vpu_buddy，list 和指针都归 VPU",
                  ["DISPECTRL was 813f0000", "vpu-boot DISPECTRL=813f0000",
                   "  (bit31 SECURE_MODE set)", "HVS in secure mode: ARM stores",
                   "  to it hang; not taking over", "vpunative takeover failed;",
                   "  VPU-written list instead", "fb0: vpu-boot scans ARM buddy",
                   "  frames 1280x720 pa=0x6000000"],
                  "旧内核看到 bit31 置位就在写第一个 HVS 字之前放弃：ch5 虽已选好，一个字也没写")
        x1 = self.cross(self.arm.get_left() + [0, -0.1, 0], [BAR_X + BAR_W / 2 + 0.05, wy(20), 0],
                        "CPU 直接写 HVS → 该核卡死")
        self.play(Create(x1[0]), FadeIn(x1[1]), FadeIn(x1[2]), self.hl(3, RED), run_time=1)
        self.note(x1)
        self.caption("ARM 的 store 要过 ARM→VideoCore 的桥，写 HVS 时响应回不来；写 PV2、HD 都正常，只有 HVS 这样", 1.5)
        self.play(self.hl(7), Indicate(self.s0), Indicate(self.s1), run_time=1)
        self.caption("vpu_buddy：ARM 在 DDR 分配两块 slot，只往里画像素（win32k 合成 + ch4 拷贝），不碰 HVS", 1.2)
        # ch4 copies a frame into slot 1
        for _ in range(2):
            p = Dot(self.ch4.get_left(), radius=0.05, color=GREEN)
            self.play(p.animate.move_to(self.s1.get_right()), run_time=0.35)
            self.remove(p)
        # mailbox -> VPU rewrites its pointer word in place
        mb = Arrow(self.arm.get_bottom(), self.vpu.get_top(), buff=0.02, color=BLUE_B, stroke_width=3,
                   max_tip_length_to_length_ratio=0.3)
        mbt = M("WAIT_VSYNC + 0x48020(slot 1)", 9, BLUE_B).next_to(mb, RIGHT, buff=0.05)
        self.play(GrowArrow(mb), FadeIn(mbt), run_time=0.7)
        self.note(VGroup(mb, mbt))
        p = Dot(self.vpu.get_left(), radius=0.06, color=GREY_B)
        self.play(p.animate.move_to(self.cells[4].get_right()), run_time=0.6)
        self.remove(p)
        self.play(Transform(self.vptr, self.ptr_arrow(4, self.s1, GREY_B)), Indicate(self.cells[4], color=WHITE),
                  run_time=0.7)
        self.frame_tick(scr_new=self.desk_img(self.scr, 1, camview=True, video=1))
        self.caption("翻页 = 发 mailbox，VPU 在自己的 list（字 0–7）里原地改指针字 4；DISPLIST1 一直是 0", 2)
        self.caption("所以昨天：list、指针字、DISPLIST1 全由 VPU 写，ARM 一个 HVS 字都没写（ch4 拷像素与接管无关）", 2)

        # 2 · today: check + DMA test -----------------------------------
        self.step("s2", "2 · 今天：先确认能写", "ECTRL=fw 的 bootcode，ch5 试写一个寄存器",
                  ["vc4-native: taking over under", "  vpu-boot (experimental)",
                   "HVS stores by DMA channel 5", "  (hvsdma=1)",
                   "DISPECTRL was 71bf0000", "  (bit31 SECURE_MODE clear)",
                   "DMA store test DISPBKGND1,", "  reads 80000000"],
                  "今天 bit31 已清（ECTRL=fw）。工作区新代码：就算 bit31 置位，也先用 ch5 把它清掉再接管（未板测）")
        self.play(self.vpu.animate.set_opacity(0.25), self.hl(2), Indicate(self.ch5, color=YELLOW),
                  run_time=0.8)
        self.play(self.hl(4), run_time=0.6)
        reg = M("DISPBKGND1", 10, YELLOW).move_to(self.dl[0].get_center() + DOWN * 1.2)
        self.add(reg)
        self.note(reg)
        self.ch5_kick()
        self.ch5_reg(reg.get_bottom())
        ok = T("✓ 回读 80000000", 11, GREEN).next_to(reg, DOWN, buff=0.05)
        self.play(FadeIn(ok), self.hl(7, GREEN), run_time=0.7)
        self.note(ok)
        self.caption("ch5 的工作方式：ARM 在 DDR 的 store_cb 里写好一个 CB（源 = DDR 里的值，目的 = 0x7e4xxxxx），"
                     "再写 ch5 的 CS 启动；DMA 引擎自己把字写进 HVS", 2.5)
        self.caption("DMA 是 VideoCore 一侧的总线主设备，不过 ARM 的桥；写失败也只是 ch5 超时（2 ms 复位），CPU 不会卡", 2)

        # 3 · write two lists -----------------------------------------
        self.step("s3", "3 · ARM 经 ch5 写两张 list", "HVS 仍在扫 VPU 的 list（字 0–7）",
                  ["dlist write word 20 ... 27", "  (0x20 = 字 32 → list 0)",
                   "dlist write word 40 ... 47", "  (0x40 = 字 64 → list 1)",
                   "vc4-dlist 32: 47007817 ff000000", "  42d00500 c0c0c0c0 c6000000",
                   "  c0c0c0c0 1400 80000000"],
                  "每张：桌面平面 7 字 + END。先写非控制字，最后写控制字 47007817，HVS 永远看不到半张 list")
        self.play(FadeOut(self.lbl_l0), FadeOut(self.lbl_l1), self.hl(0), run_time=0.4)
        self.build_list(L0, ["desk"], run=0.1)
        self.l0_lbl = self.list_label(L0, ["desk"], "slot 0")
        self.l0_arr = self.ptr_arrow(L0 + 4, self.s0, DESK_C)
        self.play(FadeIn(self.l0_lbl), GrowArrow(self.l0_arr), run_time=0.5)
        self.play(self.hl(2), run_time=0.3)
        self.build_list(L1, ["desk"], run=0.1)
        self.l1_lbl = self.list_label(L1, ["desk"], "slot 1")
        self.l1_arr = self.ptr_arrow(L1 + 4, self.s1, DESK_C)
        self.play(FadeIn(self.l1_lbl), GrowArrow(self.l1_arr), run_time=0.5)
        self.play(self.hl(5), run_time=0.8)
        self.caption("字 3、5 读回 c0c0c0c0：这是 HVS 自己回写的上下文字，不是写坏；字 4 = c6000000 → slot 0（pa 0x6000000）", 2)

        # 4 · switch DISPLIST1 ----------------------------------------
        self.step("s4", "4 · 切 DISPLIST1", "0 → 0x20，下一帧开头 HVS 锁存",
                  ["write DISPLIST1 = 20", "DISPLIST1 now 20",
                   "frame ok 11", "alive 1s..5s after DISPLIST1", "  switch, DISPSTAT1=a00...",
                   "enable PV2 vblank IRQ 2a", "vc4-native: HVS1/PV2 owns", "  scanout 1280x720"],
                  "DISPLIST1 也经 ch5 写；只换 HVS 的 list，PV2 / HDMI / 像素时钟保持 VPU 设好的 720p")
        self.set_displist(L0)
        self.play(self.hl(1), run_time=0.4)
        self.frame_tick(scr_new=self.desk_img(self.scr, 0, camview=True, video=2), scan_to=(L0, 8))
        self.play(FadeOut(self.vptr), self.hl(2, GREEN), run_time=0.5)
        self.play(self.irq.animate.set_color(GREEN), self.hl(5), run_time=0.6)
        self.caption("从这一帧起 HVS 扫 ARM 的 list；VPU 的 list 留在字 0–7 不动（失败时可退回）。PV2 VFP 中断（IRQ 42）每帧一次", 2)

        # 5 · page flips ----------------------------------------------
        self.step("s5", "5 · 翻页", "写另一张 list → 写 DISPLIST1 → 等 vblank",
                  ["page flip, DISPLIST1 = 40", "flip diag #1: DISPLIST1=64",
                   "  written at line 487; 50 us", "  later line 490, DISPLACT1 32",
                   "  (old list); mid-frame",
                   "vpu-boot primary flips retire", "  the old buffer after one", "  extra vblank"],
                  "win32k 把新桌面拷进后缓冲 slot 1，然后 commit：在不被扫的 list 1 区重建，指针 → slot 1")
        d = self.desk_img(self.s1, 2, camview=True, video=3)
        p = Dot(self.ch4.get_left(), radius=0.05, color=GREEN)
        self.play(p.animate.move_to(self.s1.get_right()), FadeTransform(self.s1_img, d), run_time=0.6)
        self.remove(p)
        self.s1_img = d
        self.build_list(L1, ["desk"], run=0.03)
        self.set_displist(L1)
        self.play(self.hl(1), self.hl(3), run_time=0.8)
        self.caption("DISPLIST1 在帧中间（第 487 行）写入；50 µs 后 DISPLACT1 还是 32：这一帧照旧扫完旧 list，不撕裂", 1.5)
        self.frame_tick(scr_new=self.desk_img(self.scr, 2, camview=True, video=3), scan_to=(L1, 8), irq=True)
        self.play(self.hl(5), Indicate(self.s0), run_time=0.8)
        self.caption("vblank 后 HVS 扫 list 1 → slot 1；旧的 slot 0 再多等一个 vblank（FIFO 排空）才交回 win32k 画下一帧", 2)

        # 6 · cursor plane ---------------------------------------------
        self.step("s6", "6 · 光标平面", "list 变成：桌面 + 光标 + END（15 字）",
                  ["cursor image set c", "win32k: 1280x720 on native", "  HVS/PV2 KMS, vblank page",
                   "  flip, hardware cursor, DMA", "  copies",
                   "// plane_apply_locked():", "// 移动：原地改字 1、2（位置）",
                   "// 出现/消失：新 list + 切 DISPLIST1"],
                  "光标图（预乘 ARGB）拷进光标页；光标出现 = list 结构变化 → 在另一区重建 list 再切 DISPLIST1")
        cimg = Polygon([0, 0, 0], [0, -0.22, 0], [0.07, -0.16, 0], [0.14, -0.16, 0], color=BLACK,
                       fill_color=WHITE, fill_opacity=1, stroke_width=1).move_to(self.cpg)
        self.play(FadeIn(cimg), self.hl(0), run_time=0.6)
        self.build_list(L0, ["desk", "cur"], run=0.025)
        self.remove(self.l0_lbl)
        self.l0_lbl = self.list_label(L0, ["desk", "cur"], "slot 0")
        self.add(self.l0_lbl)
        c0 = self.ptr_arrow(L0 + 7 + 4, self.cpg, CUR_C)
        self.play(GrowArrow(c0), Transform(self.l0_arr, self.ptr_arrow(L0 + 4, self.s0, DESK_C)), run_time=0.5)
        self.set_displist(L0)
        cur = Polygon([0, 0, 0], [0, -0.16, 0], [0.05, -0.12, 0], [0.1, -0.12, 0], color=BLACK,
                      fill_color=WHITE, fill_opacity=1, stroke_width=1).move_to(self.scr.get_center() + [-0.5, 0.2, 0])
        self.frame_tick(scr_new=self.desk_img(self.scr, 3, camview=True, video=4), scan_to=(L0, 15), irq=True)
        self.play(FadeIn(cur), run_time=0.3)
        self.note(c0)
        self.caption("鼠标移动只改正在扫的那张 list 里光标项的字 1、2（位置），经 ch5 写，下一帧生效；不拷像素、不翻页", 1)
        for dx, dy in ((0.35, -0.1), (0.3, 0.15), (-0.2, -0.25)):
            self.ch5_words([L0 + 8, L0 + 9], [CUR_C, CUR_C], run=0.12)
            self.play(cur.animate.shift([dx, dy, 0]), run_time=0.35)
        self.cur = cur
        self.caption("硬件光标 = HVS 每帧把光标页叠在桌面上方；从此光标不再是 win32k 画进 slot 的像素", 1.5)

        # 7 · camview normal path ---------------------------------------
        self.step("s7", "7 · camview 普通路径", "每帧 5 次搬运才上屏",
                  ["camview: zero-copy V4L2 capture", "frame 60 seq 76 640x480",
                   "frame 420 seq 491 640x480", "  up 544 -> 719 (100 ms/tick)",
                   "# 360 帧 / 17.5 s ≈ 20.6 fps", "# 传感器 ≈ 23.7 fps，丢 ~13%"],
                  "CSI 收 RAW10 → camproc 去马赛克成 RGB（pic）→ BLIT 进窗口 surface → 合成进 shadow → ch4 → slot → 翻页")
        stages = ["CAMDMA RAW", "pic (RGB)", "surface", "shadow", "slot（后缓冲）", "屏幕"]
        cols = [GOLD, ORANGE, GREEN_B, GREEN, DESK_C, YELLOW]
        boxes = VGroup()
        for i, (s, c) in enumerate(zip(stages, cols)):
            b = RoundedRectangle(width=1.05, height=0.34, corner_radius=0.06, stroke_color=c,
                                 fill_color=c, fill_opacity=0.15)
            t = T(s, 9, c).move_to(b)
            boxes.add(VGroup(b, t))
        boxes.arrange(DOWN, buff=0.3)
        for b in boxes:
            b[0].stretch_to_fit_width(1.5)
        boxes.move_to([5.75, -1.2, 0])
        arrows = VGroup()
        for a in range(5):
            arrows.add(Arrow(boxes[a].get_bottom(), boxes[a + 1].get_top(), buff=0.02, stroke_width=2,
                             color=GREY_B, max_tip_length_to_length_ratio=0.35))
        hdr = T("camview 普通路径", 12, GREY_B).next_to(boxes, UP, buff=0.08)
        self.play(FadeIn(hdr), LaggedStart(*[FadeIn(b) for b in boxes], lag_ratio=0.2), run_time=1.2)
        self.play(LaggedStart(*[GrowArrow(a) for a in arrows], lag_ratio=0.3), run_time=1.2)
        self.note(VGroup(hdr, boxes, arrows))
        lab = VGroup(T("camproc convert（47 ms）", 9, ORANGE).next_to(arrows[0], RIGHT, buff=0.08),
                     T("BLIT", 9, GREEN_B).next_to(arrows[1], RIGHT, buff=0.08),
                     T("合成", 9, GREEN).next_to(arrows[2], RIGHT, buff=0.08),
                     T("DMA ch4", 9, GREEN).next_to(arrows[3], RIGHT, buff=0.08),
                     T("vblank 翻页", 9, YELLOW).next_to(arrows[4], RIGHT, buff=0.08))
        self.play(FadeIn(lab), self.hl(4), run_time=0.6)
        self.note(lab)
        self.caption("后三步（BLIT、合成、ch4 拷 slot）每帧都把视频像素再搬一遍，而且要等桌面翻页才能上屏", 2)

        # 8 · overlay plane on ------------------------------------------
        self.step("s8", "8 · camview -O：overlay 平面上 list", "桌面 → overlay → 光标 → END（22 字）",
                  ["$ camview -O", "// win32k sys_overlay():",
                   "//  窗口未被挡、在屏内 → 可上平面", "// drm_client_overlay_buffer():",
                   "//  3 块 320x240 缓冲（buddy）",
                   "vc4-native: overlay plane on:", "  new list, DISPLIST1 switch",
                   "// （camview -O 待上板验证）"],
                  "视频矩形完全可见时，win32k 把这扇窗的视频交给 HVS 的第二个 RGB 平面，相当于 Windows 的 MPO")
        self.play(self.ovl_grp.animate.set_opacity(1), self.hl(3), run_time=0.8)
        self.caption("平面出现 = list 结构变化：在不被扫的 list 1 区重建（overlay 夹在桌面和光标之间，光标永远在最上）", 1)
        self.build_list(L1, ["desk", "ovl", "cur"], run=0.02)
        self.remove(self.l1_lbl)
        self.l1_lbl = self.list_label(L1, ["desk", "ovl", "cur"], "slot 1")
        self.add(self.l1_lbl)
        o_arr = self.ptr_arrow(L1 + 7 + 4, self.ovl[0], OVL_C)
        c1 = self.ptr_arrow(L1 + 14 + 4, self.cpg, CUR_C)
        self.play(GrowArrow(o_arr), GrowArrow(c1), run_time=0.6)
        self.set_displist(L1)
        self.frame_tick(scan_to=(L1, 22), irq=True)
        vr = self.video_rect().set_stroke(OVL_C, 3)
        vt = T("overlay 平面", 9, OVL_C).next_to(vr, UP, buff=0.02)
        self.play(Create(vr), FadeIn(vt), self.hl(5, GREEN), run_time=0.7)
        self.ovl_box = VGroup(vr, vt)
        self.o_arr = o_arr
        self.note(c1)
        self.caption("屏幕上视频这一块不再来自 slot：HVS 扫到这一行时直接从 overlay 缓冲取像素，叠在桌面之上", 1.5)
        self.caption("像素格式就是 COLORREF（0x00BBGGRR），HVS 用 ORDER_ARGB 读、固定 alpha，不用转换", 1.2)

        # 9 · per frame -------------------------------------------------
        self.step("s9", "9 · 每帧：只换 overlay 指针", "不 BLIT、不合成、不拷 slot、不翻页",
                  ["// camview: camproc → pic[back]", "// OverlayFrame(hwnd,0,0,320,240,pic)",
                   "// sys_overlay: copyin → ovl 缓冲 i", "//  → clean dcache",
                   "// vc4_native_overlay_set():", "//  ch5 原地改 overlay 项", "//  字 1,2 位置  4 指针  6 pitch",
                   "// 换下的缓冲等 2 帧再复用"],
                  "3 块缓冲轮转：一块在屏上、一块等退役（HVS 锁存 + FIFO 排空要 2 帧）、一块给下一帧填")
        n_arr = self.o_arr
        for f in range(3):
            k = (f + 1) % 3
            p = Dot(self.arm.get_left(), radius=0.05, color=ORANGE)
            fill = Rectangle(width=self.ovl[k].width * 0.9, height=self.ovl[k].height * 0.75, stroke_width=0,
                             fill_color=interpolate_color(BLUE_E, GOLD_E, ((f + 5) % 5) / 4),
                             fill_opacity=1).move_to(self.ovl[k])
            self.play(p.animate.move_to(self.ovl[k].get_right()), FadeIn(fill), self.hl(2), run_time=0.5)
            self.remove(p)
            self.note(fill)
            self.ch5_words([L1 + 7 + 1, L1 + 7 + 2, L1 + 7 + 4, L1 + 7 + 6], [OVL_C] * 4, run=0.1)
            new_arr = self.ptr_arrow(L1 + 7 + 4, self.ovl[k], OVL_C)
            self.play(Transform(n_arr, new_arr), self.hl(5), run_time=0.4)
            vid = Rectangle(width=self.ovl_box[0].width, height=self.ovl_box[0].height, stroke_width=0,
                            fill_color=fill.get_fill_color(), fill_opacity=1).move_to(self.ovl_box[0])
            self.frame_tick(irq=True)
            self.play(FadeIn(vid), run_time=0.25)
            self.note(vid)
            self.bring_to_front(self.ovl_box, self.cur)
            if f == 0:
                self.caption("CPU copyin 一次（320×240×4 = 300 KiB）+ ch5 写 4 个字；下一帧开头 HVS 就从新缓冲取像素", 1)
        self.caption("对比普通路径：少了 BLIT、合成、ch4 拷 slot 三次搬运，视频也不再等桌面翻页（返回 1 = 已上屏，不发 WM_FDREADY）", 2)

        # 10 · covered / moved ------------------------------------------
        self.step("s10", "10 · 被挡住、被移动", "平面不裁剪：一被挡就关掉，交回合成",
                  ["// 每次 compose()（拖动/提升/最小化/", "//  移动/销毁）设 ovl_dirty",
                   "// present_fn 重新判断 overlay_want", "vc4-native: overlay plane off:",
                   "  new list, DISPLIST1 switch",
                   "// sys_overlay 返回 0 → camview", "//  照常 PostMessage → WM_PAINT"],
                  "另一个窗口压到视频上 → overlay 不再完全可见 → 下一次 present 去掉 overlay 平面")
        cov = self.desk_img(self.scr, 4, camview=True, video=2, cover=True)
        self.play(FadeTransform(self.scr_img, cov), run_time=0.6)
        self.scr_img = cov
        self.bring_to_front(self.ovl_box, self.cur)
        self.build_list(L0, ["desk", "cur"], run=0.02)
        self.set_displist(L0)
        self.frame_tick(scan_to=(L0, 15), irq=True)
        self.play(FadeOut(self.ovl_box), FadeOut(n_arr), self.hl(3, RED), run_time=0.6)
        self.caption("Z 序永远正确：被挡时视频走普通路径，由合成器按窗口顺序画；挡住的窗口移开后 overlay 再上来", 1.5)
        self.caption("拖动 camview：ovl_dirty → 平面位置（字 1、2）和新桌面进同一张 list、同一帧生效，不会错位", 1.5)

        # summary ---------------------------------------------------------
        self.next_section("summary")
        self.play(*[FadeOut(m) for m in self.mobjects], run_time=0.6)
        rows = [
            ("", "昨天（vpu_buddy）", "今天（全接管）", "camview -O"),
            ("谁建 list", "VPU", "ARM（ch5）", "ARM（ch5）"),
            ("DISPLIST1", "VPU 写一次，=0", "ARM 经 ch5，0x20/0x40", "同左"),
            ("翻页", "mailbox 0x48020，VPU 原地改指针", "写另一张 list + 切 DISPLIST1", "视频：只改 overlay 指针"),
            ("光标", "win32k 画进像素", "HVS 光标平面", "光标平面在最上"),
            ("视频上屏", "pic→surf→shadow→ch4→slot", "同左（5 次搬运）", "pic→overlay 缓冲（1 次）"),
        ]
        tab = VGroup()
        for r, row in enumerate(rows):
            line = VGroup()
            for c, s in enumerate(row):
                col = YELLOW if r == 0 else (GREY_B if c == 0 else WHITE)
                line.add(T(s, 15 if r else 17, col))
            tab.add(line)
        widths = [1.9, 3.9, 3.9, 3.4]
        for r, line in enumerate(tab):
            x = -6.6
            for c, m in enumerate(line):
                m.move_to([x + widths[c] / 2, 2.2 - r * 0.75, 0])
                x += widths[c]
        hdr = T("谁写 HVS", 28, YELLOW, weight=BOLD).to_edge(UP, buff=0.4)
        foot = T("ch4（拷像素）三种情况都在用，和接管无关；横纹是 ch4 等 END 改为等 ACTIVE 修好的", 15,
                 GREY_B).to_edge(DOWN, buff=0.5)
        self.play(FadeIn(hdr), LaggedStart(*[FadeIn(l) for l in tab], lag_ratio=0.25), run_time=2)
        self.play(FadeIn(foot), run_time=0.6)
        self.wait(6)
