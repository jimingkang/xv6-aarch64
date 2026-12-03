"""vc4_native under vpu-boot (vpunative=1): takeover, page flips and the
hardware cursor, step by step against the 2026-12-03 board log.  Steps are
numbered like doc/readme/readme_vc4_native_steps.md (0-8).

Layout: serial log (left) | dlist SRAM words 0-63 with DISPLIST1 (middle) |
DDR buffers, screen, win32k / vc4_native / DMA ch5 (right).  The yellow
outline is the list the HVS is actually scanning (DISPLACT1); it moves only
at a frame start, after DISPLIST1 has been written.

Render (repo root):
    manim -qh --media_dir build/manim tools/manim/vc4_native_steps_anim.py Vc4NativeSteps
    cp build/manim/videos/vc4_native_steps_anim/1080p60/Vc4NativeSteps.mp4 \
       doc/readme/videos/vc4-native-steps.mp4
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
        self.cpg, cpgt = ddr(-1.05, 0.5, "光标页", "12×19 ARGB", CUR_C)
        ddrt = T("DDR", 15, GREY_B).move_to([DDR_X, 3.15, 0])
        self.add(ddrt, self.vfb, vfbt, self.cpg, cpgt)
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
            b = RoundedRectangle(width=1.75, height=0.5, corner_radius=0.08, stroke_color=col,
                                 fill_color=col, fill_opacity=0.18).move_to(pos)
            return VGroup(b, T(name, 14, col).move_to(b))
        self.win = actor("win32k", GREEN, [5.85, -0.15, 0])
        self.vc4 = actor("vc4_native", TEAL, [5.85, -1.15, 0])
        self.dma = actor("DMA 通道 5", YELLOW, [3.15, -2.15, 0])
        self.dma.set_opacity(0.25)
        self.add(self.win, self.vc4, self.dma)
        self.add(Arrow(self.vc4.get_left(), self.dma.get_right() + UP * 0.05, buff=0.05,
                       stroke_width=2, color=GREY_C, max_tip_length_to_length_ratio=0.12))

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
        t = VGroup(T(title, 28, YELLOW, weight=BOLD), T(sub, 15, GREY_B)).arrange(RIGHT, buff=0.3,
                                                                                  aligned_edge=DOWN)
        t.to_edge(UP, buff=0.12)
        ll = VGroup(*[M(s, 12, GREEN_B if s.startswith(("$", "(")) is False else GREY_B) for s in lines])
        ll.arrange(DOWN, aligned_edge=LEFT, buff=0.09)
        if ll.width > self.logbox.width - 0.25:
            ll.scale_to_fit_width(self.logbox.width - 0.25)
        ll.align_to(self.logbox, UP).align_to(self.logbox, LEFT).shift([0.12, -0.15, 0])
        c = T(cap, 17, WHITE).to_edge(DOWN, buff=0.15)
        if c.width > 13.6:
            c.scale_to_fit_width(13.6)
        anims = [FadeOut(self.title), FadeOut(self.loglines), FadeOut(self.cap)]
        self.play(*anims, run_time=0.3)
        self.play(FadeIn(t), FadeIn(c), LaggedStart(*[FadeIn(x, shift=RIGHT * 0.1) for x in ll],
                                                    lag_ratio=0.25), run_time=1.2)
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
            p = Dot(self.dma.get_top(), radius=0.05, color=YELLOW)
            self.play(p.animate.move_to(self.cells[i].get_right()), run_time=run, rate_func=linear)
            self.remove(p)
            self.cells[i].set_fill(c, 0.95)

    def dma_reg(self, label):
        p = Dot(self.dma.get_top(), radius=0.06, color=YELLOW)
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
        n = 15 if cursor else 8
        cols = [col] * 7 + ([CUR_C] * 7 if cursor else []) + [END_C]
        self.dma_write(range(base, base + n), cols, run=run)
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
        intro = T("vc4_native 在 vpu-boot 下：接管、翻页、硬件光标", 34, WHITE, weight=BOLD)
        sub = T("对照 2026-12-03 板上日志 · vpunative=1 · HVS 写全部走 DMA 通道 5", 18, GREY_B).next_to(intro, DOWN)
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

        # 8 -------------------------------------------------------------
        self.step("8 · camview", "桌面平面里的一个窗口，随整帧翻页",
                  ["$ camview &", "camview: zero-copy V4L2 capture",
                   "camview: frame 60 seq 208", "camview: frame 120 seq 414",
                   "(没有 page flip failed)"],
                  "每帧：camview 画进 win32k → 拷进后缓冲 → 重建另一张 list（带光标）→ 切 DISPLIST1 → vblank")
        front = 48
        n = 3
        for k in range(4):
            base = 32 if front == 48 else 48
            slot = self.s1 if base == 32 and False else None
            back_box = self.s1 if (n % 2) else self.s0
            img = self.desk_img(back_box, n, camview=True)
            if back_box is self.s1:
                self.play(FadeTransform(self.s1_img, img), run_time=0.35)
                self.s1_img = img
            else:
                self.play(FadeTransform(self.s0_img, img), run_time=0.35)
                self.s0_img = img
            for i in range(base, base + 15):
                self.cells[i].set_fill(GREY_D)
            self.build_list(base, back_box, L0_C if base == 32 else L1_C, cursor=True, run=0.025)
            lab = self.list_labels(base, None, True, "slot 1" if back_box is self.s1 else "slot 0")
            arr = self.ptr_arrow(base + 4, back_box, L0_C if base == 32 else L1_C)
            carr = self.ptr_arrow(base + 10, self.cpg, CUR_C)
            if base == 32:
                self.play(Transform(self.l0_lbl, lab), Transform(self.l0_arr, arr), run_time=0.25)
            else:
                self.play(Transform(self.l1_lbl, lab), Transform(self.l1_arr, arr), run_time=0.25)
            self.add(carr)
            self.set_displist(base)
            self.frame_tick(scr_new=self.desk_img(self.scr, n, camview=True, cursor=(0.3, 0.3)),
                            scan_to=(base, 15), irq=True)
            front = base
            n += 1
        self.play(self.hl(2), self.hl(3), run_time=0.8)
        self.caption("第 60→120 帧之间传感器从 seq 208 走到 414：显示 1 帧时传感器出了约 3.4 帧 → 慢在 camview 的处理，不在显示", 2.5)
        self.play(self.hl(4, GREEN), run_time=0.8)
        self.caption("没有 page flip failed：2353a46 多等最多 3 帧生效，win32k 一直双缓冲 → 不再有粗条", 2.5)

        # summary ------------------------------------------------------
        rows = [("时刻", "DISPLIST1", "HVS 扫哪张", "屏幕"),
                ("接管前", "0", "字 0–7 → fc000000", "vpu-boot 画面"),
                ("写完两张表", "0", "仍是字 0–7", "不变"),
                ("write DISPLIST1 = 20 后下一帧", "32", "list 0 → slot 0", "黑（刚清零）"),
                ("page flip = 30", "48", "list 1 → slot 1", "第一帧桌面"),
                ("之后每帧", "32 ⇄ 48", "轮流", "前后缓冲轮流"),
                ("第一次动鼠标", "切到另一张", "15 字：桌面+光标+END", "叠上硬件光标"),
                ("之后动鼠标", "不变", "改字 40/41/43/45", "光标移动，桌面不重画")]
        tab = VGroup()
        for r, row in enumerate(rows):
            line = VGroup(*[T(s, 17 if r else 18, YELLOW if r == 0 else WHITE) for s in row])
            for j, x in enumerate((-4.6, -1.3, 1.4, 4.6)):
                line[j].move_to([x, 2.4 - r * 0.62, 0])
            tab.add(line)
        bg = Rectangle(width=15, height=8.5, fill_color=BLACK, fill_opacity=1, stroke_width=0)
        st = T("画面切换时间线", 30, YELLOW, weight=BOLD).to_edge(UP, buff=0.3)
        rule = T("规则：不在 HVS 正在扫的表上做结构修改（光标 4 个位置字除外）· HVS 写全走 DMA ch5 · 换表只在帧开头锁存",
                 15, GREY_B).to_edge(DOWN, buff=0.4)
        self.play(FadeIn(bg), FadeIn(st), run_time=0.6)
        self.play(LaggedStart(*[FadeIn(l, shift=UP * 0.1) for l in tab], lag_ratio=0.3), run_time=3)
        self.play(FadeIn(rule))
        self.wait(5)
