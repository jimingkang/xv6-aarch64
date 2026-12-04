"""vc4_native under vpu-boot (vpunative=1): takeover, page flips and the
hardware cursor, step by step against the 2026-12-03 board log.  Steps are
numbered like doc/readme/readme_vc4_native_steps.md (0-8).

Layout: serial log (left) | dlist SRAM words 0-63 with DISPLIST1 (middle) |
DDR buffers, screen, win32k / vc4_native / DMA ch5 (right).  The yellow
outline is the list the HVS is actually scanning (DISPLACT1); it moves only
at a frame start, after DISPLIST1 has been written.

Steps 8-12 follow one camview frame through the five buffers (①CAMDMA ->
②pic -> ③surface -> ④shadow -> ⑤slot), DMA ch4 with its CB chain in `cbs`
and DMA ch5 with its single CB in `store_cb`.  Every step is a section, so
--save_sections also writes one clip per step for the button player
(tools/manim/make_steps_player.py builds it).

Render (repo root):
    manim -qh --save_sections --media_dir build/manim tools/manim/vc4_native_steps_anim.py Vc4NativeSteps
    cp build/manim/videos/vc4_native_steps_anim/1080p60/Vc4NativeSteps.mp4 \
       doc/readme/videos/vc4-native-steps.mp4
    python3 tools/manim/make_steps_player.py \
       build/manim/videos/vc4_native_steps_anim/1080p60/sections \
       doc/readme/videos/vc4-native-steps
"""
from manim import *

FONT = "Heiti SC"
MONO = "Menlo"

# dlist SRAM bar
BAR_X, BAR_W = 0.15, 2.2
TOP, H = 2.75, 0.0875
VPU_C, RND_C, L0_C, L1_C, CUR_C, END_C = GREY_B, "#333333", BLUE_D, ORANGE, PURPLE_B, RED_D
DESK_C = "#1f7a7a"

# right side
DDR_X, DDR_W = 3.15, 1.7
SCR = (5.85, 1.55, 2.5, 1.4)       # x, y, w, h


def T(s, size=20, color=WHITE, **kw):
    return Text(s, font=FONT, font_size=size, color=color, **kw)


def M(s, size=14, color=WHITE):
    return Text(s, font=MONO, font_size=size, color=color)


def wy(i):
    return TOP - (i + 0.5) * H


class Vc4NativeSteps(Scene):
    # ---------------------------------------------------------------- pieces
    def build_static(self):
        # log panel
        self.logbox = RoundedRectangle(width=4.55, height=5.75, corner_radius=0.1,
                                       stroke_color=GREY_C, fill_color=BLACK, fill_opacity=0.6)
        self.logbox.move_to([-4.75, -0.1, 0])
        logt = T("串口日志", 16, GREY_B).next_to(self.logbox, UP, buff=0.05).align_to(self.logbox, LEFT)
        self.add(self.logbox, logt)
        self.loglines = VGroup()

        # SRAM cells
        self.cells = VGroup()
        for i in range(64):
            r = Rectangle(width=BAR_W, height=H, stroke_width=0.4, stroke_color=BLACK,
                          fill_color=VPU_C if i < 8 else RND_C, fill_opacity=0.9)
            r.move_to([BAR_X, wy(i), 0])
            self.cells.add(r)
        bart = T("HVS dlist SRAM（字 0–63）", 15, GREY_B).next_to(self.cells, UP, buff=0.05)
        idx = VGroup(*[M(str(i), 10, GREY_B).next_to(self.cells[i], LEFT, buff=0.04)
                       for i in (0, 8, 32, 48, 63)])
        self.lbl_vpu = T("0–7 VPU 旧表 → fc000000", 11, BLACK).move_to([BAR_X, wy(3.5), 0])
        self.lbl_rnd = T("8–31 随机（没人用）", 12, GREY_B).move_to([BAR_X, wy(19.5), 0])
        self.lbl_r32 = T("32–47 随机", 12, GREY_B).move_to([BAR_X, wy(39.5), 0])
        self.lbl_r48 = T("48–63 随机", 12, GREY_B).move_to([BAR_X, wy(55.5), 0])
        self.add(self.cells, bart, idx, self.lbl_vpu, self.lbl_rnd, self.lbl_r32, self.lbl_r48)

        # DDR
        def ddr(y, h, name, addr, col):
            b = Rectangle(width=DDR_W, height=h, stroke_color=col, fill_color=BLACK, fill_opacity=0.5)
            b.move_to([DDR_X, y, 0])
            t = VGroup(T(name, 12, col), M(addr, 10, GREY_B)).arrange(RIGHT, buff=0.08)
            t.next_to(b, UP, buff=0.03)
            return b, t
        self.vfb, vfbt = ddr(2.35, 0.55, "VPU 帧缓冲", "fc000000", GREY_B)
        self.s0, s0t = ddr(1.25, 0.7, "slot 0", "c6000000", L0_C)
        self.s1, s1t = ddr(0.05, 0.7, "slot 1", "c6384000", L1_C)
        self.cpg, cpgt = ddr(-0.85, 0.4, "光标页", "12×19 ARGB", CUR_C)
        self.scb, scbt = ddr(-1.55, 0.35, "store_cb", "1 页 · 1 个 CB", YELLOW)
        self.cbs, cbst = ddr(-2.3, 0.4, "cbs", "64 KiB · 2048 CB", GREEN)
        ddrt = T("DDR", 15, GREY_B).move_to([DDR_X, 3.15, 0])
        # Neither of these holds pixels: store_cb feeds ch5 (list words and
        # registers into the HVS), cbs feeds ch4 (shadow rows into a slot).
        scbn = T("ch5 → HVS SRAM / 寄存器，不写 slot", 9, YELLOW).move_to(self.scb)
        cbsn = T("ch4 指令：shadow 行 → slot 行", 9, GREEN).move_to(self.cbs)
        self.add(ddrt, self.vfb, vfbt, self.cpg, cpgt, self.scb, scbt, self.cbs, cbst, scbn, cbsn)
        self.s0t, self.s1t = s0t, s1t
        self.vfb_img = self.boot_img(self.vfb)
        self.add(self.vfb_img)

        # screen
        x, y, w, h = SCR
        self.scr = Rectangle(width=w, height=h, stroke_color=WHITE, stroke_width=3)
        self.scr.move_to([x, y, 0])
        scrt = T("屏幕（PV2 → HDMI 1280×720）", 12, GREY_B).next_to(self.scr, UP, buff=0.05)
        self.scr_img = self.boot_img(self.scr)
        self.frame_no = 0x34
        self.frame_t = M("帧 0x34", 12, GREY_B).next_to(self.scr, DOWN, buff=0.08).align_to(self.scr, LEFT)
        self.irq = VGroup(Dot(radius=0.07, color=GREY_D), M("IRQ 42", 11, GREY_D)).arrange(RIGHT, buff=0.06)
        self.irq.next_to(self.scr, DOWN, buff=0.08).align_to(self.scr, RIGHT)
        self.add(self.scr, scrt, self.scr_img, self.frame_t, self.irq)

        # actors
        def actor(name, col, pos):
            b = RoundedRectangle(width=2.3, height=0.5, corner_radius=0.08, stroke_color=col,
                                 fill_color=col, fill_opacity=0.18).move_to(pos)
            return VGroup(b, T(name, 14, col).move_to(b))
        self.win = actor("win32k", GREEN, [5.85, -0.15, 0])
        self.vc4 = actor("vc4_native", TEAL, [5.85, -1.15, 0])
        self.dma = actor("DMA ch5 · 写 HVS", YELLOW, [3.15, -3.0, 0])
        self.ch4 = actor("DMA ch4 · 拷像素", GREEN, [5.85, -2.15, 0])
        self.dma.set_opacity(0.25)
        self.ch4.set_opacity(0.25)
        self.add(self.win, self.vc4, self.dma, self.ch4)

        # DISPLIST1 register + HVS scan outline
        self.dl_val = 0
        self.dl = self.dl_box(0)
        self.scan = self.scan_box(0, 8)
        self.add(self.dl, self.scan)
        self.vpu_arrow = self.ptr_arrow(4, self.vfb, GREY_B)
        self.add(self.vpu_arrow)

        # step title / caption
        self.title = VGroup()
        self.cap = VGroup()

    def boot_img(self, box):
        r = Rectangle(width=box.width * 0.94, height=box.height * 0.86, stroke_width=0,
                      fill_color="#5a5a6a", fill_opacity=1).move_to(box)
        t = T("vpu-boot 画面", max(8, int(12 * box.height)), WHITE).move_to(r)
        return VGroup(r, t)

    def black_img(self, box):
        return Rectangle(width=box.width * 0.94, height=box.height * 0.86, stroke_width=0,
                         fill_color=BLACK, fill_opacity=1).move_to(box)

    def desk_img(self, box, n, camview=False, cursor=None):
        w, h = box.width * 0.94, box.height * 0.86
        bg = Rectangle(width=w, height=h, stroke_width=0, fill_color=DESK_C, fill_opacity=1).move_to(box)
        bar = Rectangle(width=w, height=h * 0.12, stroke_width=0, fill_color=GREY_D,
                        fill_opacity=1).align_to(bg, DOWN).align_to(bg, LEFT)
        win = Rectangle(width=w * 0.45, height=h * 0.45, stroke_width=1, stroke_color=WHITE,
                        fill_color=GREY_A, fill_opacity=1).move_to(bg.get_center() + [-w * 0.18, h * 0.08, 0])
        g = VGroup(bg, bar, win)
        if camview:
            cam = Rectangle(width=w * 0.38, height=h * 0.42, stroke_width=1, stroke_color=WHITE,
                            fill_color=interpolate_color(BLUE_E, GOLD_E, (n % 7) / 6),
                            fill_opacity=1).move_to(bg.get_center() + [w * 0.22, h * 0.05, 0])
            g.add(cam, T("camview", max(6, int(9 * box.height)), WHITE).move_to(cam))
        g.add(M(f"#{n}", max(7, int(10 * box.height)), WHITE).next_to(bar, UP, buff=0.02).align_to(bg, RIGHT))
        if cursor is not None:
            g.add(self.cursor_shape(box.height * 0.18).move_to(
                bg.get_center() + [cursor[0] * w / 2, cursor[1] * h / 2, 0]))
        return g

    def cursor_shape(self, s):
        return Polygon([0, 0, 0], [0, -s, 0], [s * 0.3, -s * 0.72, 0], [s * 0.62, -s * 0.72, 0],
                       color=BLACK, fill_color=WHITE, fill_opacity=1, stroke_width=1)

    def dl_box(self, val):
        b = VGroup(M("DISPLIST1", 11, YELLOW), M(f"= {val}", 15, YELLOW)).arrange(DOWN, buff=0.03)
        r = SurroundingRectangle(b, color=YELLOW, buff=0.06, corner_radius=0.05)
        g = VGroup(r, b)
        g.move_to([-1.75, wy(val) - 0.1 if val else 2.35, 0])
        a = Arrow(g.get_right(), [BAR_X - BAR_W / 2, wy(val), 0], buff=0.02, color=YELLOW,
                  stroke_width=3, max_tip_length_to_length_ratio=0.3)
        return VGroup(g, a)

    def scan_box(self, start, n):
        r = Rectangle(width=BAR_W + 0.12, height=n * H + 0.06, stroke_color=YELLOW_A, stroke_width=4)
        r.move_to([BAR_X, TOP - (start + n / 2) * H, 0])
        t = T("HVS 正在扫", 11, YELLOW_A).next_to(r, RIGHT, buff=0.03).align_to(r, UP)
        return VGroup(r, t)

    def ptr_arrow(self, word, box, col, dashed=False):
        start = [BAR_X + BAR_W / 2 + 0.02, wy(word), 0]
        end = box.get_left() + [-0.02, 0, 0]
        if dashed:
            return DashedLine(start, end, color=col, stroke_width=2, dash_length=0.08).add_tip(tip_length=0.12)
        return Arrow(start, end, buff=0, color=col, stroke_width=2.5, max_tip_length_to_length_ratio=0.08)

    # ---------------------------------------------------------- narration
    def step(self, title, sub, lines, cap):
        # One section per step: the HTML player (--save_sections) steps
        # through them with buttons.
        self.next_section("step" + title.split(" ")[0])
        t = VGroup(T(title, 28, YELLOW, weight=BOLD), T(sub, 15, GREY_B)).arrange(RIGHT, buff=0.3,
                                                                                  aligned_edge=DOWN)
        t.to_edge(UP, buff=0.12)
        ll = VGroup(*[M(s, 12, GREEN_B if s.startswith(("$", "(")) is False else GREY_B) for s in lines])
        if lines:
            ll.arrange(DOWN, aligned_edge=LEFT, buff=0.09)
            if ll.width > self.logbox.width - 0.25:
                ll.scale_to_fit_width(self.logbox.width - 0.25)
            ll.align_to(self.logbox, UP).align_to(self.logbox, LEFT).shift([0.12, -0.15, 0])
        c = T(cap, 17, WHITE).to_edge(DOWN, buff=0.15)
        if c.width > 13.6:
            c.scale_to_fit_width(13.6)
        anims = [FadeOut(self.title), FadeOut(self.cap)]
        if len(self.loglines):
            anims.append(FadeOut(self.loglines))
        self.play(*anims, run_time=0.3)
        shown = [FadeIn(t), FadeIn(c)]
        if lines:
            shown.append(LaggedStart(*[FadeIn(x, shift=RIGHT * 0.1) for x in ll], lag_ratio=0.25))
        self.play(*shown, run_time=1.2)
        self.wait(1.5)
        self.title, self.loglines, self.cap = t, ll, c

    def caption(self, cap, wait=1.5):
        c = T(cap, 17, WHITE).to_edge(DOWN, buff=0.15)
        if c.width > 13.6:
            c.scale_to_fit_width(13.6)
        self.play(FadeTransform(self.cap, c), run_time=0.4)
        self.cap = c
        self.wait(wait * 1.6 + 0.5)

    def hl(self, k, color=YELLOW):
        return Indicate(self.loglines[k], color=color, scale_factor=1.05)

    # ---------------------------------------------------------- HVS actions
    def dma_write(self, words, colors, run=0.12):
        """DMA ch5 carries each word into the SRAM cell."""
        for i, c in zip(words, colors):
            p = Dot(self.scb.get_left(), radius=0.05, color=YELLOW)
            self.play(p.animate.move_to(self.cells[i].get_right()), run_time=run, rate_func=linear)
            self.remove(p)
            self.cells[i].set_fill(c, 0.95)

    def dma_reg(self, label):
        p = Dot(self.scb.get_left(), radius=0.06, color=YELLOW)
        tgt = self.dl[0].get_bottom() if label == "DISPLIST1" else self.reg_target
        self.play(p.animate.move_to(tgt), run_time=0.6)
        self.remove(p)

    def set_displist(self, val):
        new = self.dl_box(val)
        self.dma_reg("DISPLIST1")
        self.play(Transform(self.dl, new), run_time=0.7)
        self.dl_val = val

    def frame_tick(self, n=1, scr_new=None, scan_to=None, irq=False):
        """One frame start: HVS latches DISPLIST1, screen shows the new list."""
        for k in range(n):
            x, y, w, h = SCR
            sweep = Line([x - w / 2, y + h / 2, 0], [x + w / 2, y + h / 2, 0], color=YELLOW, stroke_width=3)
            self.add(sweep)
            self.play(sweep.animate.shift(DOWN * h), run_time=0.35, rate_func=linear)
            self.remove(sweep)
            self.frame_no += 1
            ft = M(f"帧 0x{self.frame_no:x}", 12, GREY_B).move_to(self.frame_t, aligned_edge=LEFT)
            anims = [Transform(self.frame_t, ft)]
            if k == 0 and scan_to is not None:
                anims.append(Transform(self.scan, self.scan_box(*scan_to)))
            if k == 0 and scr_new is not None:
                anims.append(FadeTransform(self.scr_img, scr_new))
            if irq:
                anims.append(Flash(self.irq[0], color=GREEN, flash_radius=0.18))
            self.play(*anims, run_time=0.45)
            if k == 0 and scr_new is not None:
                self.scr_img = scr_new

    def build_list(self, base, slot_box, col, cursor=False, run=0.06):
        # build_list(): every non-control word first, then the plane control
        # words last (top plane first), so the HVS never sees half a list.
        n = 15 if cursor else 8
        cols = [col] * 7 + ([CUR_C] * 7 if cursor else []) + [END_C]
        ctl = [7, 0] if cursor else [0]
        order = [i for i in range(n) if i not in ctl] + ctl
        self.dma_write([base + i for i in order], [cols[i] for i in order], run=run)
        return n

    def list_labels(self, base, col, cursor, slot):
        g = VGroup(T(f"list {0 if base == 32 else 1} · 桌面 → {slot}", 11, WHITE).move_to([BAR_X, wy(base + 3), 0]))
        if cursor:
            g.add(T("光标 → 光标页", 11, WHITE).move_to([BAR_X, wy(base + 10), 0]))
            g.add(M("END", 9, WHITE).move_to([BAR_X, wy(base + 14), 0]))
        else:
            g.add(M("END", 9, WHITE).move_to([BAR_X, wy(base + 7), 0]))
        return g

    # ------------------------------------------------------------- scene
    def construct(self):
        self.build_static()
        self.reg_target = self.dl[0].get_top() + UP * 0.25
        self.next_section("intro")
        intro = T("vc4_native 在 vpu-boot 下：接管、翻页、光标、camview 像素链", 32, WHITE, weight=BOLD)
        sub = T("对照 2026-12-03 板上日志 · vpunative=1 · HVS 写走 DMA ch5 · 像素拷贝走 DMA ch4", 18, GREY_B).next_to(intro, DOWN)
        bg = Rectangle(width=15, height=8.5, fill_color=BLACK, fill_opacity=0.85, stroke_width=0)
        self.add(bg, intro, sub)
        self.wait(2.5)
        self.play(FadeOut(bg), FadeOut(intro), FadeOut(sub))

        # 0 -------------------------------------------------------------
        self.step("0 · 触发", "explorer → win32k 第一次打开 card0",
                  ["$ explorer &", "vc4-native: vpunative=1, ARM writes",
                   "  the HVS list under vpu-boot", "vc4-native: vpuectrl=0 (from cmdline)"],
                  "接管前：DISPLIST1 = 0，HVS 每行扫字 0–7 的 VPU 表，屏幕来自 VPU 帧缓冲 fc000000")
        self.play(Indicate(self.win), run_time=0.8)
        self.play(Indicate(self.vc4), run_time=0.8)
        self.wait(1.5)

        # 1 -------------------------------------------------------------
        self.step("1 · 只读快照", "vc4regs=1：只读，不写",
                  ["vc4-regs: HVS_CTRL=9a0c0fff", "  HVS_ECTRL=71bf0000 HVS_LIST1=0",
                   "vc4-dlist 0: 47007817 ff000000", "  42d00500 1960000 fc000000",
                   "  fc24f400 1400 80000000", "vc4-dlist 32: ff7f7fff ...", "vc4-dlist 48: 757ebeff ..."],
                  "字 3、5 是上下文字（1960000 / fc24f400），HVS 正在扫这张表所以一直在变；字 32、48 起是上电随机值")
        self.play(self.hl(1), Indicate(self.scan), run_time=1)
        for _ in range(2):
            self.play(Indicate(self.cells[3], color=WHITE), Indicate(self.cells[5], color=WHITE), run_time=0.5)
        self.play(self.hl(5), Indicate(self.lbl_r32), Indicate(self.lbl_r48), run_time=1)
        self.wait(1)

        # 2 -------------------------------------------------------------
        self.step("2 · 准备", "DMA 通道 5 + 8 MiB 扫描缓冲",
                  ["taking over under vpu-boot", "HVS stores by DMA channel 5", "  (hvsdma=1)",
                   "registers saved, DISPLIST1 was 0", "alloc scanout, order b",
                   "clear scanout pa 6000000", "clean scanout from dcache"],
                  "所有 HVS 写改走 DMA 通道 5（ARM 直接写 HVS 会卡死）；分配 2^11 页 = 两帧 1280×720×4")
        self.play(self.dma[0].animate.set_stroke(opacity=1).set_fill(opacity=0.18),
                  self.dma[1].animate.set_opacity(1), self.hl(1), run_time=0.8)
        self.play(FadeIn(self.s0), FadeIn(self.s0t), FadeIn(self.s1), FadeIn(self.s1t), self.hl(4), run_time=0.8)
        b0, b1 = self.black_img(self.s0), self.black_img(self.s1)
        self.play(FadeIn(b0), FadeIn(b1), self.hl(5), run_time=0.6)
        self.s0_img, self.s1_img = b0, b1
        self.caption("slot 0 = 0x06000000、slot 1 = 0x06384000，清零并刷 dcache；屏幕不受影响（HVS 还在读 VPU 帧缓冲）")

        # 3 -------------------------------------------------------------
        self.step("3 · 安全检查", "不通过就保留 VPU 画面",
                  ["DISPECTRL was 71bf0000", "  (bit31 SECURE_MODE clear)",
                   "DMA store test DISPBKGND1,", "  reads 80000000"],
                  "bit31 已清 → 可以继续；用 DMA 把 DISPBKGND1 原值写回再读：80000000，DMA 能写 HVS")
        self.play(self.hl(1), run_time=0.8)
        rt = M("DISPBKGND1 = 80000000", 11, YELLOW).move_to(self.reg_target).shift(UP * 0.15)
        self.reg_target = rt.get_bottom()
        self.play(FadeIn(rt), run_time=0.3)
        self.dma_reg("DISPBKGND1")
        ok = T("✓ 回读一致", 12, GREEN).next_to(rt, DOWN, buff=0.04)
        self.play(FadeIn(ok), self.hl(3, GREEN), run_time=0.8)
        self.wait(1.2)
        self.play(FadeOut(rt), FadeOut(ok), run_time=0.3)

        # 4 -------------------------------------------------------------
        self.step("4 · 写两张 list", "逐字经 DMA 写入，HVS 仍在扫旧表",
                  ["dlist write word 20 ... 27", "  (0x20.. = 字 32–39 = list 0)",
                   "dlist write word 30 ... 37", "  (0x30.. = 字 48–55 = list 1)",
                   "vc4-dlist 0:  ... 2850000 ... fc37a000",
                   "vc4-dlist 32: 47007817 ... c6000000", "vc4-dlist 48: 47007817 ... c6384000",
                   "alive 1s ... 5s"],
                  "list 0：桌面 7 字 + END，指针 → slot 0；list 1 一样，指针 → slot 1（还没光标，各 8 字）")
        self.play(FadeOut(self.lbl_r32), FadeOut(self.lbl_r48), self.hl(0), run_time=0.4)
        self.build_list(32, self.s0, L0_C, run=0.12)
        self.l0_lbl = self.list_labels(32, L0_C, False, "slot 0")
        self.l0_arr = self.ptr_arrow(36, self.s0, L0_C)
        self.play(FadeIn(self.l0_lbl), GrowArrow(self.l0_arr), run_time=0.6)
        self.play(self.hl(2), run_time=0.4)
        self.build_list(48, self.s1, L1_C, run=0.12)
        self.l1_lbl = self.list_labels(48, L1_C, False, "slot 1")
        self.l1_arr = self.ptr_arrow(52, self.s1, L1_C)
        self.play(FadeIn(self.l1_lbl), GrowArrow(self.l1_arr), run_time=0.6)
        self.play(self.hl(4), Indicate(self.cells[3], color=WHITE), Indicate(self.cells[5], color=WHITE), run_time=1)
        self.caption("字 0 那行的字 3、5 又变了 → HVS 还在扫 VPU 旧表；新表写在别处，屏幕不变。字 40–47、56–63 在 END 之后，不会被读", 2.5)

        # 5 -------------------------------------------------------------
        self.step("5 · 画面第一次切换", "DISPLIST1 0 → 0x20（字 32）",
                  ["frame count 34", "1280x720 kept from the firmware", "write DISPLIST1 = 20",
                   "DISPLIST1 now 20", "frame ok 35", "enable PV2 vblank IRQ 2a",
                   "vc4-drm: card0 native HVS/PV2 KMS,", "  2 scanout buffers, vblank page-flip"],
                  "只换 HVS 的 list，PV2/HDMI/像素时钟都保持 VPU 设好的 720p")
        self.play(self.hl(1), run_time=0.6)
        self.set_displist(32)
        self.play(self.hl(3), run_time=0.5)
        self.caption("DISPLIST1 已写成 32，但 HVS 要到下一帧开头才锁存：这一帧还在扫字 0–7", 1.2)
        self.frame_tick(scr_new=self.black_img(self.scr), scan_to=(32, 8))
        self.play(self.hl(4, GREEN), run_time=0.5)
        self.caption("帧 0x35：HVS 改扫 list 0 → slot 0（刚清零）→ 屏幕变黑。VPU 旧表留在字 0–7 不动，失败时可退回", 2)
        self.play(self.irq.animate.set_color(GREEN), self.hl(5), run_time=0.8)
        self.caption("打开 PV2 的 VFP 中断（IRQ 42）：之后每帧一次，翻页靠它唤醒；card0 改用 native 后端，2 块缓冲", 1.5)

        # 6 -------------------------------------------------------------
        self.step("6 · 第 1、2 次翻页 + 光标图", "画进后缓冲 → 重建另一张 list → 切 DISPLIST1 → 等 vblank",
                  ["page flip, DISPLIST1 = 30", "cursor image set c",
                   "win32k: 1280x720 on native HVS/PV2 KMS,", "  vblank page flip, hardware cursor,",
                   "  DMA copies", "page flip, DISPLIST1 = 20", "explorer: desktop up"],
                  "第 1 次：前缓冲是 slot 0，所以 win32k 把桌面拷进 slot 1")
        d1 = self.desk_img(self.s1, 1)
        self.play(Indicate(self.win), FadeTransform(self.s1_img, d1), run_time=1)
        self.s1_img = d1
        self.caption("commit_locked(1)：当前在扫 list 0，所以在 list 1（字 48）重建，指针 c6384000", 0.5)
        for i in range(48, 56):
            self.cells[i].set_fill(GREY_D)
        self.build_list(48, self.s1, L1_C, run=0.07)
        self.play(self.hl(0), run_time=0.3)
        self.set_displist(48)
        self.caption("写 DISPLIST1 = 0x30，然后睡眠等 PV2 中断", 0.6)
        self.frame_tick(scr_new=self.desk_img(self.scr, 1), scan_to=(48, 8), irq=True)
        chk = T("DISPLACT1 ∈ 48–62 ✓", 12, GREEN).next_to(self.scan, RIGHT, buff=0.03).shift(DOWN * 0.3)
        self.play(FadeIn(chk), run_time=0.4)
        self.caption("中断唤醒 → 检查 DISPLACT1 已在新 list 里（不在就再等，最多 3 帧）→ 屏幕显示第一帧桌面", 1.5)
        self.play(FadeOut(chk), run_time=0.2)

        cimg = self.cursor_shape(0.38).move_to(self.cpg)
        self.play(self.hl(1), FadeIn(cimg), run_time=0.8)
        self.caption("cursor image set c：12×19 箭头 → 预乘 ARGB 拷进光标页。只是准备好图，还没进 list", 1.5)

        d2 = self.desk_img(self.s0, 2)
        self.play(FadeTransform(self.s0_img, d2), Indicate(self.win), run_time=0.8)
        self.s0_img = d2
        for i in range(32, 40):
            self.cells[i].set_fill(GREY_D)
        self.build_list(32, self.s0, L0_C, run=0.07)
        self.play(self.hl(5), run_time=0.3)
        self.set_displist(32)
        self.frame_tick(scr_new=self.desk_img(self.scr, 2), scan_to=(32, 8), irq=True)
        self.caption("第 2 次：slot 0 画好 → 重建 list 0 → DISPLIST1 = 0x20。之后两张表轮流（vstep 只打印前两次）", 2)

        # 7 -------------------------------------------------------------
        self.step("7 · 鼠标", "第一次动：结构变化 → 新 list；之后：原地改 4 个字",
                  ["(动鼠标后才会出现)", "vc4-native: cursor plane on:", "  new list, DISPLIST1 switch",
                   "(之后每次动：不打印，", " 只改字 40/41/43/45)"],
                  "第一次 cursor_move：光标可见但当前 list 没有光标平面 → commit_locked(front)，在另一张 list 写 15 字")
        for i in range(48, 56):
            self.cells[i].set_fill(GREY_D)
        self.play(FadeOut(self.l1_lbl), run_time=0.2)
        self.build_list(48, self.s0, L1_C, cursor=True, run=0.06)
        self.l1_lbl = self.list_labels(48, L1_C, True, "slot 0")
        new_arr = self.ptr_arrow(52, self.s0, L1_C)
        self.cur_arr = self.ptr_arrow(58, self.cpg, CUR_C)
        self.play(FadeIn(self.l1_lbl), Transform(self.l1_arr, new_arr), GrowArrow(self.cur_arr), run_time=0.8)
        self.caption("list 1 = 桌面 7 字（仍指 slot 0，同一帧内容）+ 光标 7 字（指光标页）+ END", 1)
        self.set_displist(48)
        self.frame_tick(scr_new=self.desk_img(self.scr, 2, cursor=(0.0, 0.0)), scan_to=(48, 15), irq=True)
        self.play(self.hl(1), run_time=0.6)
        self.caption("HVS 每行先画桌面，再把光标叠上去（逐行合成，不写回内存）→ 屏幕出现硬件光标", 1.5)

        self.caption("之后每次动：只改正在扫的 list 里光标的位置字 56/57（list 0 时为 40/41）、指针 59、跨度 61，不切 DISPLIST1", 0.3)
        pos = [(0.0, 0.0), (0.25, -0.15), (0.5, -0.3), (0.3, 0.3)]
        for k in range(1, 4):
            self.play(*[Indicate(self.cells[i], color=WHITE) for i in (56, 57, 59, 61)], run_time=0.35)
            self.dma_write([56, 57, 59, 61], [CUR_C] * 4, run=0.08)
            self.frame_tick(scr_new=self.desk_img(self.scr, 2, cursor=pos[k]))
        self.caption("HVS 下一帧开头重新读这几个字 → 光标到新位置；桌面缓冲一个像素都不动", 1.5)

        # 8-12: camview, one frame through ①..⑤ -------------------------
        # The log panel turns into the pixel chain; the DDR column keeps the
        # scanout slots, store_cb (ch5) and cbs (ch4).
        LX = -4.75
        PY = [2.3, 1.25, 0.2, -0.85, -1.9]
        specs = [("① CAMDMA 槽 · RAW10", "pa 07200000 · 2 × 384000 B", "Unicam 写 · mmap 只读", BLUE_C),
                 ("② pic[0..2] · RGB", "用户 malloc · 320×240×4", "camproc 去马赛克", TEAL_C),
                 ("③ 窗口 back → surf", "win32k 内核 kmalloc · 整窗", "BLIT 进 back，EndPaint 拷进 surf", GREEN_C),
                 ("④ desktop shadow", "buddy order 10 · 4 MiB", "compose() 按 Z 序", PINK),
                 ("⑤ 后缓冲 slot", "8 MiB 块里的 slot 0 / 1", "DMA ch4 拷入", ORANGE)]
        pipe = VGroup()
        boxes = []
        for (name, addr, who, col), y in zip(specs, PY):
            b = RoundedRectangle(width=4.25, height=0.8, corner_radius=0.08, stroke_color=col,
                                 fill_color=col, fill_opacity=0.12).move_to([LX, y, 0])
            tx = VGroup(T(name, 14, col), M(addr, 10, GREY_B), T(who, 11, GREY_A)).arrange(
                DOWN, aligned_edge=LEFT, buff=0.03)
            tx.move_to(b).align_to(b, LEFT).shift(RIGHT * 0.12)
            slot = Rectangle(width=0.95, height=0.6, stroke_color=GREY_C, stroke_width=1).move_to(
                b.get_right() + LEFT * 0.6)
            boxes.append((b, slot))
            pipe.add(b, tx, slot)
        links = VGroup()
        for k in range(4):
            a = Arrow(boxes[k][0].get_bottom(), boxes[k + 1][0].get_top(), buff=0.02, stroke_width=2.5,
                      color=GREY_B, max_tip_length_to_length_ratio=0.35)
            links.add(a)
        link_lbl = VGroup(*[T(s_, 11, GREY_B).next_to(links[k], RIGHT, buff=0.05)
                            for k, s_ in enumerate(["DQBUF → camproc（CPU）", "W32_BLIT copyin + EndPaint（CPU）",
                                                     "compose（CPU）", "DMA ch4（cbs 里的 CB 链）"])])
        five_link = DashedLine(boxes[4][0].get_right(), self.s1.get_left(), color=ORANGE,
                               stroke_width=2, dash_length=0.08)

        def token(n, box, kind):
            """The frame's picture as it looks in each buffer."""
            w, h = box.width * 0.9, box.height * 0.85
            if kind == "raw":
                g = VGroup()
                for yy in range(4):
                    for xx in range(6):
                        c = [RED_D, GREEN_D, GREEN_D, BLUE_D][(xx & 1) + 2 * (yy & 1)]
                        g.add(Square(side_length=h / 4, stroke_width=0, fill_color=c, fill_opacity=1))
                g.arrange_in_grid(4, 6, buff=0)
                g.stretch_to_fit_width(w).stretch_to_fit_height(h)
                return g.move_to(box)
            r = Rectangle(width=w, height=h, stroke_width=0, fill_opacity=1,
                          fill_color=interpolate_color(BLUE_E, GOLD_E, (n % 7) / 6)).move_to(box)
            if kind == "desk":
                bg = Rectangle(width=w, height=h, stroke_width=0, fill_color=DESK_C, fill_opacity=1).move_to(box)
                r.scale(0.45).move_to(box.get_center() + [w * 0.18, 0, 0])
                return VGroup(bg, r)
            return r

        self.step("8 · camview：①→②", "传感器 → Unicam DMA → camproc",
                  [], "一帧画面要经过 5 块内存：只有 ① 是摄像头数据；④ shadow 是 win32k 合成好的整个桌面；⑤ 是 HVS 扫描的 slot")
        self.play(FadeIn(pipe), LaggedStart(*[GrowArrow(a) for a in links], lag_ratio=0.2),
                  FadeIn(link_lbl), Create(five_link), run_time=1.5)
        n = 3
        tk1 = token(n, boxes[0][1], "raw")
        self.play(FadeIn(tk1, shift=DOWN * 0.2), Indicate(boxes[0][0], color=BLUE_C), run_time=0.8)
        self.caption("Unicam 把一帧 RAW10（每像素一种颜色，4 像素打包 5 字节）DMA 进 CAMDMA 槽；camview 用 DQBUF 拿到这个槽的所有权", 1.2)
        self.caption("DQBUF 时内核先对这个槽做 dc civac（用户映射现在可缓存），丢掉旧缓存行，camview 才读到新数据", 1.2)
        tk2 = token(n, boxes[1][1], "rgb")
        self.play(TransformFromCopy(tk1, tk2), Indicate(link_lbl[0]), run_time=1.0)
        self.caption("camproc_rgb_raw()（用户态）：拆包 → 减黑电平 → 白平衡/亮度查表 → 2×2 Bayer 合成 1 个 RGB，缩成 320×240，写进 pic[back]", 1.6)

        self.step("9 · ②→③→④", "BLIT 进窗口，再合成进 shadow",
                  [], "三次 CPU 拷贝（pic→back→surf→shadow），各约 300 KB，每次不到 1 ms")
        tk3 = token(n, boxes[2][1], "rgb")
        self.play(TransformFromCopy(tk2, tk3), Indicate(link_lbl[1]), Indicate(self.win), run_time=1.0)
        self.caption("W32_BLIT：内核 copyin 把 pic 拷进窗口的 back（GDI 私有画布，跨用户/内核地址空间，只能 CPU）", 1.2)
        self.caption("EndPaint：把画好的区域从 back 拷进 surf（窗口已发布的画面）；合成器只读 surf，永远看不到画了一半的窗口", 1.2)
        tk4 = token(n, boxes[3][1], "desk")
        self.play(TransformFromCopy(tk3, tk4), Indicate(link_lbl[2]), run_time=1.0)
        self.caption("compose()：按 Z 序把各窗口的 surf 叠进 shadow（整屏 1280×720 的普通可缓存内存），damage = camview 窗口这块矩形", 1.2)
        self.caption("拷给 DMA 之前：对 shadow 里这块矩形逐行 dc cvac，把缓存里的新像素刷回 DRAM（DMA 不走 CPU 缓存）", 1.4)

        # ---- 10: DMA ch4 and the CB chain in cbs
        self.step("10 · ④→⑤ DMA ch4", "bcm2835_dma_copy()：每行一个 CB",
                  [], "矩形比屏幕窄 → 每行在 shadow 和 slot 里都不连续 → 每行一个 CB，CB 放在 cbs（64 KiB 内核内存）")
        self.play(FadeOut(pipe), FadeOut(links), FadeOut(link_lbl), FadeOut(tk1), FadeOut(tk2), FadeOut(tk3),
                  FadeOut(tk4), FadeOut(five_link), run_time=0.4)
        self.play(self.ch4[0].animate.set_stroke(opacity=1).set_fill(opacity=0.18),
                  self.ch4[1].animate.set_opacity(1), Indicate(self.cbs, color=GREEN), run_time=0.8)
        rows = [0, 1, 2, 3, 4, 5, 6, 239]
        RY = [1.5 - 0.44 * k for k in range(7)] + [-1.75]
        hdr = VGroup(T("shadow 行", 12, PINK).move_to([-6.25, 1.88, 0]),
                     T("cbs：CB → dst", 12, GREEN).move_to([-4.75, 1.88, 0]),
                     T("slot 1 行", 12, ORANGE).move_to([-3.25, 1.88, 0]))
        sh_rows, cb_rows, sl_rows, row_lbl = VGroup(), VGroup(), VGroup(), VGroup()
        for k, (r_, y) in enumerate(zip(rows, RY)):
            shr = Rectangle(width=1.0, height=0.32, stroke_width=0.8, stroke_color=PINK,
                            fill_color=interpolate_color(BLUE_E, GOLD_E, (n % 7) / 6),
                            fill_opacity=1).move_to([-6.25, y, 0])
            sh_rows.add(shr)
            row_lbl.add(M(f"行{200 + r_}", 8, WHITE).move_to(shr))
            # camview picture at (400, 200), 320x240; slot 1 = 0x06384000,
            # pitch 5120: dst = c6384000 + ((200+k)*1280 + 400)*4
            dst = 0xC6384000 + ((200 + r_) * 1280 + 400) * 4
            cb = VGroup(Rectangle(width=1.55, height=0.4, stroke_color=GREEN, stroke_width=1,
                                  fill_color=GREEN_E, fill_opacity=0.25),
                        M(f"CB{r_}→{dst:08x}", 8.5, WHITE))
            cb[1].move_to(cb[0])
            cb.move_to([-4.75, y, 0])
            cb_rows.add(cb)
            sl_rows.add(Rectangle(width=1.0, height=0.32, stroke_width=0.8, stroke_color=ORANGE,
                                  fill_color=GREY_D, fill_opacity=1).move_to([-3.25, y, 0]))
        dots = VGroup(*[M("⋮", 14, GREY_B).move_to([x, -1.38, 0]) for x in (-6.25, -4.75, -3.25)])
        nexts = VGroup(*[Arrow(cb_rows[k].get_bottom(), cb_rows[k + 1].get_top(), buff=0.01, stroke_width=1.5,
                               color=GREEN, max_tip_length_to_length_ratio=0.5) for k in range(6)])
        cbfmt = VGroup(M("camview 画面 (400,200) 320×240 → 240 个 CB", 8.5, GREY_B),
                       M("CB k: src=shadow 行 200+k  dst=c647e640+5120·k", 8.5, GREY_B),
                       M("      len=1280  next=CB k+1（CB239: next=0）", 8.5, GREY_B)).arrange(
            DOWN, aligned_edge=LEFT, buff=0.03).move_to([-4.75, 2.17, 0])
        cs = VGroup(M("CS:", 11, GREY_B), M("ACTIVE", 11, GREY_D), M("END", 11, GREY_D)).arrange(RIGHT, buff=0.2)
        cs.move_to([-4.75, -2.4, 0])
        conblk = M("CONBLK_AD = 0xC0000000 | cbs_pa", 10, GREY_B).next_to(cs, DOWN, buff=0.06)
        sl_lbl = VGroup(*[M(f"行{200 + r_}", 8, GREY_B).move_to(sl_rows[k])
                          for k, r_ in enumerate(rows)])
        zoom = VGroup(hdr, sh_rows, cb_rows, sl_rows, dots, nexts, cbfmt, cs, conblk, row_lbl, sl_lbl)
        link = DashedLine(self.cbs.get_left(), cb_rows.get_right() + RIGHT * 0.05, color=GREEN,
                          stroke_width=1.5, dash_length=0.06)
        self.play(FadeIn(zoom), Create(link), run_time=1.0)
        self.caption("CPU 只做三件事：填好 240 个 CB（各 32 B）→ dc cvac 刷 CB → 写 CONBLK_AD 和 CS.ACTIVE；之后搬运全由 DMA 引擎做", 1.4)

        def set_cs(active, end):
            na = M("ACTIVE", 11, YELLOW if active else GREY_D).move_to(cs[1])
            ne = M("END", 11, RED if end else GREY_D).move_to(cs[2])
            return [Transform(cs[1], na), Transform(cs[2], ne)]

        def run_cb(k, rt=0.35):
            d = Dot(sh_rows[k].get_right(), radius=0.05, color=YELLOW)
            self.play(Indicate(cb_rows[k], color=YELLOW, scale_factor=1.08), run_time=rt * 0.6)
            self.play(d.animate.move_to(sl_rows[k].get_left()), run_time=rt, rate_func=linear)
            self.remove(d)
            sl_rows[k].set_fill(sh_rows[k].get_fill_color(), 1)
            sl_lbl[k].set_color(WHITE)
            self.play(*set_cs(True, True), run_time=0.15)
            self.play(*set_cs(True, False), run_time=0.1)

        # the bug
        title_bug = T("旧代码：等 END", 14, RED).move_to([-4.75, 2.6, 0])
        self.play(FadeIn(title_bug), *set_cs(True, False), run_time=0.4)
        run_cb(0)
        ret = T("END=1 → 函数返回！", 13, RED).next_to(cb_rows[0], RIGHT, buff=0.1)
        self.play(FadeIn(ret), run_time=0.4)
        self.caption("END 在每个 CB 结束时都会置 1：第 1 行拷完就返回 → win32k 立刻翻页，可剩下 239 行还在拷", 1.2)
        striped = VGroup(*[Rectangle(width=self.scr.width * 0.94, height=self.scr.height * 0.86 / 8,
                                     stroke_width=0,
                                     fill_color=interpolate_color(BLUE_E, GOLD_E, (n % 7) / 6) if k % 3 == 0 else DESK_C,
                                     fill_opacity=1) for k in range(8)]).arrange(DOWN, buff=0).move_to(self.scr)
        old_scr = self.scr_img
        self.play(FadeIn(striped), run_time=0.5)
        self.caption("HVS 扫到的 slot：已拷的行是新帧，其余是两帧前的旧画面 → 横纹 / 阶梯；下一帧还会改写 CONBLK_AD 截断旧链", 1.6)
        self.play(FadeOut(striped), FadeOut(ret), FadeOut(title_bug), run_time=0.4)
        for r_ in sl_rows:
            r_.set_fill(GREY_D, 1)
        sl_lbl.set_color(GREY_B)

        # the fix
        title_fix = T("修复：等 ACTIVE 清零", 14, GREEN).move_to([-4.75, 2.6, 0])
        self.play(FadeIn(title_fix), *set_cs(True, False), run_time=0.4)
        for k in range(7):
            run_cb(k, 0.3 if k < 2 else 0.15)
        self.play(Indicate(dots), run_time=0.4)
        run_cb(7, 0.3)
        self.play(*set_cs(False, True), run_time=0.4)
        ok = T("next=0 做完 → ACTIVE=0 → 返回 ✓", 13, GREEN).next_to(cs, UP, buff=0.08)
        self.play(FadeIn(ok), run_time=0.4)
        img = self.desk_img(self.s1, n, camview=True)
        self.play(FadeTransform(self.s1_img, img), run_time=0.6)
        self.s1_img = img
        self.caption("bcm2835-dma.c：轮询 CS.ACTIVE（带 100 ms 超时和 ERROR 检查）。返回时 slot 1 每一行都是同一帧", 1.6)
        self.play(FadeOut(zoom), FadeOut(link), FadeOut(ok), FadeOut(title_fix), run_time=0.5)

        # ---- 11: DMA ch5 builds the list, DISPLIST1, vblank
        self.step("11 · 搬完以后谁通知谁", "ch4 无中断 → ch5 写表 / DISPLIST1 → HVS 帧首自己锁存 → PV2 IRQ 42 只给 ARM",
                  [], "240 行搬完，没有任何中断去通知 HVS：是 ARM 用 DMA ch5 改 list 和 DISPLIST1，HVS 到下一帧开头自己取")
        scb_zoom = VGroup(
            RoundedRectangle(width=4.2, height=2.0, corner_radius=0.08, stroke_color=YELLOW,
                             fill_color=BLACK, fill_opacity=0.6),
        ).move_to([LX, 1.6, 0])
        z1 = VGroup(M("store_cb（4 KiB 页）", 12, YELLOW),
                    M("+0  CB: ti | src=store_pa+64", 10, WHITE),
                    M("       dst=7e402000+4·字号", 10, WHITE),
                    M("       len=4·n | next=0", 10, WHITE),
                    M("+64 数据字（这次要写的值）", 10, WHITE)).arrange(DOWN, aligned_edge=LEFT, buff=0.06)
        z1.move_to(scb_zoom[0])
        def ent(a, b_, col):
            return VGroup(T(a, 13, col), T(b_, 11.5, GREY_A)).arrange(DOWN, aligned_edge=LEFT, buff=0.03)
        order = VGroup(T("搬完以后：谁通知谁？", 13, YELLOW),
                       ent("① DMA ch4：CB239 做完 → CS.ACTIVE=0", "不发中断（TI 没开 INTEN），CPU 轮询看到", GREEN),
                       ent("② win32k：dma_copy 返回 → drm_client_flip", "present_fn 把刚拷好的后缓冲交给驱动", GREEN),
                       ent("③ vc4_native：ch5 写另一张 list + DISPLIST1", "非控制字先、控制字后；指针 = 新 slot", YELLOW),
                       ent("④ HVS：没人通知它，下一帧开头自己锁存", "DISPLIST1，从这一帧起逐行读新 slot", PURPLE_B),
                       ent("⑤ PV2：VFP 时发 IRQ 42 给 ARM（不是给 HVS）", "唤醒 commit_locked，查 DISPLACT1 → 翻页完成", BLUE_B)
                       ).arrange(DOWN, aligned_edge=LEFT, buff=0.12)
        order.move_to([LX, -1.2, 0])
        if order.width > 4.3:
            order.scale_to_fit_width(4.3).move_to([LX, -1.2, 0])
        link5 = DashedLine(self.scb.get_left(), scb_zoom.get_right(), color=YELLOW, stroke_width=1.5,
                           dash_length=0.06)
        self.play(FadeIn(scb_zoom), FadeIn(z1), Create(link5), Indicate(self.scb), run_time=0.8)
        self.play(FadeIn(order), run_time=0.6)
        self.play(Indicate(order[1]), Indicate(self.ch4, color=GREEN), run_time=0.8)
        self.caption("ch4 的 CS.ACTIVE 清零只是一个状态位：bcm2835_dma_copy() 一直在轮询它（等待时 yield），看到 0 就返回", 1.2)
        self.play(Indicate(order[2]), Indicate(self.win), run_time=0.8)
        self.caption("present_fn() 接着调 drm_client_flip(1)：通知的是显示驱动 vc4_native（函数调用），不是 HVS", 1.0)
        base, front = (48, 32) if self.dl_val == 32 else (32, 48)
        for i in range(base, base + 15):
            self.cells[i].set_fill(GREY_D)
        self.play(Indicate(order[3]), Indicate(self.vc4), run_time=0.6)
        self.build_list(base, self.s1, L0_C if base == 32 else L1_C, cursor=True, run=0.05)
        lab = self.list_labels(base, None, True, "slot 1")
        arr = self.ptr_arrow(base + 4, self.s1, L0_C if base == 32 else L1_C)
        if base == 32:
            self.play(Transform(self.l0_lbl, lab), Transform(self.l0_arr, arr), run_time=0.5)
        else:
            self.play(Transform(self.l1_lbl, lab), Transform(self.l1_arr, arr), run_time=0.5)
        self.caption(f"list 在字 {base}..{base + 14}：桌面平面指针 → slot 1（刚拷好的帧），光标平面 → 光标页；HVS 此时还在扫字 {front} 那张", 1.2)
        self.set_displist(base)
        self.caption("DISPLIST1 默认立刻写（vc4flipvbl=1 时改在 PV2 的 VFP 中断里写）。写完 HVS 还在扫旧表：它只在帧开头取 DISPLIST1", 1.4)
        self.play(Indicate(order[4]), run_time=0.6)
        self.frame_tick(scr_new=self.desk_img(self.scr, n, camview=True, cursor=(0.3, 0.3)),
                        scan_to=(base, 15))
        self.caption("下一帧开头：HVS 锁存 DISPLIST1 → 黄框跳到新 list → 每行按指针读 slot 1 → 新画面上屏。HVS 没收到任何中断", 1.4)
        self.play(Indicate(order[5]), Flash(self.irq[0], color=GREEN, flash_radius=0.25), run_time=0.9)
        self.caption("PV2 每帧在 VFP（垂直前沿）给 ARM 发 IRQ 42：唤醒睡着的 commit_locked，确认 DISPLACT1 已在新 list → 翻页完成，win32k 才可重用旧 slot", 1.8)
        self.play(FadeOut(scb_zoom), FadeOut(z1), FadeOut(order), FadeOut(link5), run_time=0.4)

        # ---- 12: steady state, frame after frame
        self.step("12 · 一帧接一帧", "①→⑤ 每帧重复，两个 slot 轮流",
                  [], "每帧：①DQBUF → ②camproc → ③BLIT → ④compose → ⑤ch4 拷入后缓冲 → ch5 重建另一张表 → DISPLIST1 → vblank")
        self.play(FadeIn(pipe), FadeIn(links), FadeIn(link_lbl), FadeIn(five_link), run_time=0.5)
        front = self.dl_val
        n += 1
        back_box = self.s0              # slot 1 is on screen after step 11
        for k in range(3):
            base = 32 if front == 48 else 48
            slot_name = "slot 0" if back_box is self.s0 else "slot 1"
            t1 = token(n, boxes[0][1], "raw")
            t2 = token(n, boxes[1][1], "rgb")
            t3 = token(n, boxes[2][1], "rgb")
            t4 = token(n, boxes[3][1], "desk")
            t5 = token(n, boxes[4][1], "desk")
            self.play(FadeIn(t1), run_time=0.2)
            self.play(TransformFromCopy(t1, t2), run_time=0.25)
            self.play(TransformFromCopy(t2, t3), run_time=0.25)
            self.play(TransformFromCopy(t3, t4), run_time=0.25)
            px = Dot(boxes[3][1].get_right(), radius=0.07, color=GREEN)
            self.play(TransformFromCopy(t4, t5), Indicate(self.ch4, color=GREEN),
                      Indicate(self.cbs, color=GREEN), run_time=0.3)
            self.play(px.animate.move_to(back_box.get_left()), run_time=0.35)
            self.remove(px)
            img = self.desk_img(back_box, n, camview=True)
            if back_box is self.s1:
                self.play(FadeTransform(self.s1_img, img), run_time=0.3)
                self.s1_img = img
            else:
                self.play(FadeTransform(self.s0_img, img), run_time=0.3)
                self.s0_img = img
            for i in range(base, base + 15):
                self.cells[i].set_fill(GREY_D)
            self.build_list(base, back_box, L0_C if base == 32 else L1_C, cursor=True, run=0.02)
            lab = self.list_labels(base, None, True, slot_name)
            arr = self.ptr_arrow(base + 4, back_box, L0_C if base == 32 else L1_C)
            if base == 32:
                self.play(Transform(self.l0_lbl, lab), Transform(self.l0_arr, arr), run_time=0.25)
            else:
                self.play(Transform(self.l1_lbl, lab), Transform(self.l1_arr, arr), run_time=0.25)
            self.set_displist(base)
            self.frame_tick(scr_new=self.desk_img(self.scr, n, camview=True, cursor=(0.3, 0.3)),
                            scan_to=(base, 15), irq=True)
            self.play(FadeOut(VGroup(t1, t2, t3, t4, t5)), run_time=0.2)
            front = base
            back_box = self.s1 if back_box is self.s0 else self.s0
            n += 1
        self.caption("显示一帧时传感器约出 3.4 帧（seq 208→414 对 frame 60→120）：慢在 ② camproc 读 RAW，不在显示链", 2.2)
        self.play(FadeOut(pipe), FadeOut(links), FadeOut(link_lbl), FadeOut(five_link), run_time=0.4)

        # summary ------------------------------------------------------
        rows = [("时刻", "DISPLIST1", "HVS 扫哪张", "屏幕"),
                ("接管前", "0", "字 0–7 → fc000000", "vpu-boot 画面"),
                ("写完两张表", "0", "仍是字 0–7", "不变"),
                ("write DISPLIST1 = 20 后下一帧", "32", "list 0 → slot 0", "黑（刚清零）"),
                ("page flip = 30", "48", "list 1 → slot 1", "第一帧桌面"),
                ("之后每帧", "32 ⇄ 48", "轮流", "前后缓冲轮流"),
                ("第一次动鼠标", "切到另一张", "15 字：桌面+光标+END", "叠上硬件光标"),
                ("之后动鼠标", "不变", "改字 56/57/59/61", "光标移动，桌面不重画"),
                ("camview 每帧", "32 ⇄ 48", "ch4 拷像素 → ch5 写表", "①→⑤ 一帧画面")]
        tab = VGroup()
        for r, row in enumerate(rows):
            line = VGroup(*[T(s, 17 if r else 18, YELLOW if r == 0 else WHITE) for s in row])
            for j, x in enumerate((-4.6, -1.3, 1.4, 4.6)):
                line[j].move_to([x, 2.6 - r * 0.58, 0])
            tab.add(line)
        self.next_section("summary")
        bg = Rectangle(width=15, height=8.5, fill_color=BLACK, fill_opacity=1, stroke_width=0)
        st = T("画面切换时间线", 30, YELLOW, weight=BOLD).to_edge(UP, buff=0.3)
        rule = T("规则：不在 HVS 正在扫的表上做结构修改（光标 4 个位置字除外）· HVS 写全走 DMA ch5 · 换表只在帧开头锁存",
                 15, GREY_B).to_edge(DOWN, buff=0.4)
        self.play(FadeIn(bg), FadeIn(st), run_time=0.6)
        self.play(LaggedStart(*[FadeIn(l, shift=UP * 0.1) for l in tab], lag_ratio=0.3), run_time=3)
        self.play(FadeIn(rule))
        self.wait(5)
