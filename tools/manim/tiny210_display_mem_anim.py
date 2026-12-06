"""Tiny210 display, step by step against memory: what each step writes where.

Same layout idea as tools/manim/vc4_native_steps_anim.py on the rpi3 branch:
serial log (left) | FIMD registers, shadow and active columns (middle) |
DDR buffers by physical address, screen and actors (right).  The yellow
outline in the DDR column is the buffer FIMD window 0 is actually scanning;
it moves only at VSYNC, when the shadow registers are latched.

Steps follow doc/readme/tiny210/drm-kms.md (sections 4.1, 4.8, 7 and the
windemo-vm / display-out diagrams).  Buffer numbers ①-⑥ match display-out.svg.
Every step is a section, so --save_sections also writes one clip per step for
the button player (tools/manim/make_steps_player.py).

Render (repo root):
    manim -qm --save_sections --media_dir build/manim tools/manim/tiny210_display_mem_anim.py Tiny210DisplayMem
    cp build/manim/videos/tiny210_display_mem_anim/720p30/Tiny210DisplayMem.mp4 \
       doc/readme/tiny210/videos/display-mem-steps.mp4
    python3 tools/manim/make_steps_player.py \
       build/manim/videos/tiny210_display_mem_anim/720p30/sections \
       doc/readme/tiny210/videos/display-mem-steps "Tiny210 显示：逐步对照内存"
"""
from manim import *

FONT = "Hiragino Sans GB"
MONO = "Menlo"

ARENA_C, SLOT0_C, SLOT1_C, CUR_C, USER_C = GREEN_C, BLUE_C, ORANGE, PURPLE_B, TEAL_C
DESK_C = "#1f6f8b"

# FIMD register bank
RX, RW = -0.85, 4.0
RTOP, RH = 2.55, 0.36
VS, VA = 0.33, 1.48   # value column centres (from RX)
# DDR column
DX, DW = 2.45, 2.15
# screen
SCR = (5.75, 2.05, 2.55, 1.53)


def T(s, size=20, color=WHITE, **kw):
    return Text(s, font=FONT, font_size=size, color=color, **kw)


def M(s, size=14, color=WHITE):
    return Text(s, font=MONO, font_size=size, color=color)


REGS = [
    # key, label, shadow, active, colour
    ("VIDCON0", "VIDCON0", "0x153", "0x153", GREY_B),
    ("VIDTCON", "VIDTCON0..2", "时序", "时序", GREY_B),
    ("WINCON0", "WINCON0", "0x2d", "0x2d", BLUE_B),
    ("ADD0B0", "VIDW00ADD0B0", "0x28000000", "0x28000000", BLUE_B),
    ("ADD1B0", "VIDW00ADD1B0", "0x28177000", "0x28177000", BLUE_B),
    ("INTCON", "VIDINTCON0", "0", "0", GREY_B),
    ("SHADOW", "SHADOWCON", "0x1", "0x1", YELLOW),
    ("WINCON4", "WINCON4", "0", "0", CUR_C),
    ("OSD4A", "VIDOSD4A", "0", "0", CUR_C),
    ("OSD4B", "VIDOSD4B", "0", "0", CUR_C),
    ("W4ADD0", "VIDW04ADD0B0", "0", "0", CUR_C),
]


class Tiny210DisplayMem(Scene):
    # ---------------------------------------------------------------- pieces
    def build_static(self):
        # log panel
        self.logbox = RoundedRectangle(width=4.1, height=5.9, corner_radius=0.1,
                                       stroke_color=GREY_C, fill_color=BLACK, fill_opacity=0.6)
        self.logbox.move_to([-5.0, -0.2, 0])
        logt = T("串口日志（实板 / 文档）", 15, GREY_B).next_to(self.logbox, UP, buff=0.05).align_to(self.logbox, LEFT)
        self.add(self.logbox, logt)
        self.loglines = VGroup()

        # FIMD registers
        head = VGroup(T("FIMD 寄存器 0xF8000000", 15, GREY_B),).move_to([RX, RTOP + 0.55, 0])
        ch = VGroup(T("影子 · CPU 写", 10, YELLOW).move_to([RX + VS, RTOP + 0.2, 0]),
                    T("活动 · FIMD 用", 10, GREEN_B).move_to([RX + VA, RTOP + 0.2, 0]))
        self.add(head, ch)
        self.rows = {}
        frame = Rectangle(width=RW, height=len(REGS) * RH + 0.1, stroke_color=GREY_C, stroke_width=1.5)
        frame.move_to([RX, RTOP - len(REGS) * RH / 2, 0])
        self.add(frame)
        for i, (k, lab, sv, av, c) in enumerate(REGS):
            y = RTOP - (i + 0.5) * RH
            bg = Rectangle(width=RW - 0.06, height=RH - 0.04, stroke_width=0,
                           fill_color=c, fill_opacity=0.12).move_to([RX, y, 0])
            name = M(lab, 11, c).move_to([RX - RW / 2 + 0.08, y, 0], aligned_edge=LEFT)
            s = M(sv, 10, WHITE).move_to([RX + VS, y, 0])
            a = M(av, 10, WHITE).move_to([RX + VA, y, 0])
            self.add(bg, name, s, a)
            self.rows[k] = {"bg": bg, "s": s, "a": a, "sv": sv, "av": av, "y": y, "c": c}
        sep = DashedLine([RX + 0.9, RTOP, 0], [RX + 0.9, RTOP - len(REGS) * RH, 0],
                         color=GREY_C, stroke_width=1.5, dash_length=0.06)
        self.add(sep)
        self.vs_lbl = T("VSYNC 时 影子 → 活动", 12, GREY_B).next_to(frame, DOWN, buff=0.08)
        self.add(self.vs_lbl)

        # window 4 mini: "cursor plane" note
        self.win_note = T("window 0 = 主平面 · window 4 = 光标平面", 11, GREY_B).next_to(self.vs_lbl, DOWN, buff=0.05)
        self.add(self.win_note)

        # DDR column (physical, high address on top)
        def ddr(y, h, name, addr, col, dashed=False):
            if dashed:
                b = DashedVMobject(Rectangle(width=DW, height=h, stroke_color=col), num_dashes=30)
            else:
                b = Rectangle(width=DW, height=h, stroke_color=col, fill_color=BLACK, fill_opacity=0.5)
            b.move_to([DX, y, 0])
            t = VGroup(T(name, 11, col), M(addr, 10, GREY_B)).arrange(RIGHT, buff=0.08)
            t.next_to(b, UP, buff=0.07)
            self.add(b, t)
            return b
        self.add(T("DDR（物理地址）", 15, GREY_B).move_to([DX, 3.1, 0]))
        self.hole = ddr(2.62, 0.18, "未映射", "0x28400000", RED, dashed=True)
        self.cur = ddr(2.13, 0.3, "⑥ 光标缓冲", "0x28377000", CUR_C)
        self.s1 = ddr(1.25, 0.88, "⑤ slot 1", "0x28200000", SLOT1_C)
        self.s0 = ddr(0.0, 0.88, "⑤ slot 0", "0x28000000", SLOT0_C)
        self.arena = ddr(-1.45, 1.5, "GUI arena 16 MiB", "0x27000000", ARENA_C)
        self.kpool = ddr(-2.95, 0.72, "kalloc 池（windemo 用户页）", "< 0x27000000", USER_C)

        # arena sub-buffers (appear in step 3)
        def sub(dx, dy, w, h, label, col):
            r = Rectangle(width=w, height=h, stroke_color=col, stroke_width=1.5,
                          fill_color=col, fill_opacity=0.2).move_to(self.arena.get_center() + [dx, dy, 0])
            return VGroup(r, T(label, 10, WHITE).move_to(r))
        self.shadow = sub(-0.45, 0.3, 1.05, 0.62, "④ shadow\n800×480", ARENA_C)
        self.surf = sub(0.58, 0.36, 0.8, 0.42, "③ surf", GREEN_B)
        self.back = sub(0.58, -0.22, 0.8, 0.42, "② back", GREEN_A)
        self.ktmp = sub(-0.45, -0.45, 1.05, 0.34, "GDI 临时缓冲", GREY_B)
        # user pages (appear in step 4)
        self.ustack = sub(-0.52, 0.0, 0.95, 0.48, "用户栈 km", USER_C)
        self.ubss = sub(0.52, 0.0, 0.95, 0.48, "① batch[]", ORANGE)
        for g in (self.ustack, self.ubss):
            g.move_to(self.kpool.get_center() + [g.get_center()[0] - self.arena.get_center()[0], 0, 0])

        # scanned outline
        self.scan = self.scan_box(self.s0)
        self.add(self.scan)

        # screen
        x, y, w, h = SCR
        self.scr = Rectangle(width=w, height=h, stroke_color=WHITE, stroke_width=3).move_to([x, y, 0])
        scrt = T("S70 屏 800×480", 12, GREY_B).next_to(self.scr, UP, buff=0.05)
        self.scr_img = self.fbcon_img(self.scr)
        self.s0_img = self.fbcon_img(self.s0)
        self.s1_img = self.black_img(self.s1)
        self.vbl = 47956
        self.vbl_t = M(f"vblank {self.vbl}", 11, GREY_B).next_to(self.scr, DOWN, buff=0.08).align_to(self.scr, LEFT)
        self.irq = VGroup(Dot(radius=0.07, color=GREY_D), M("IRQ 65", 11, GREY_D)).arrange(RIGHT, buff=0.06)
        self.irq.next_to(self.scr, DOWN, buff=0.08).align_to(self.scr, RIGHT)
        self.add(self.scr, scrt, self.scr_img, self.s0_img, self.s1_img, self.vbl_t, self.irq)

        # actors
        def actor(name, col, pos, w=2.7):
            b = RoundedRectangle(width=w, height=0.42, corner_radius=0.08, stroke_color=col,
                                 fill_color=col, fill_opacity=0.18).move_to(pos)
            return VGroup(b, T(name, 12, col).move_to(b))
        self.a_user = actor("drmtest / windemo（用户态）", TEAL_B, [5.7, 0.55, 0])
        self.a_win = actor("win32k（内核 DRM 客户端）", GREEN_B, [5.7, -0.05, 0])
        self.a_drm = actor("drm_simple_kms", BLUE_B, [5.7, -0.65, 0])
        self.a_fimd = actor("exynos_drm_fimd / s3c-fb", RED_B, [5.7, -1.25, 0])
        self.a_usb = actor("EHCI → usbmouse（IRQ 55）", GOLD, [5.7, -1.85, 0])
        self.a_cpu = actor("CPU memmove（D-cache 关）", GREY_B, [5.7, -2.55, 0])
        self.actors = VGroup(self.a_user, self.a_win, self.a_drm, self.a_fimd, self.a_usb, self.a_cpu)
        for a in self.actors:
            self.dim(a)
        self.add(self.actors)

        self.title = VGroup()
        self.cap = VGroup()

    # ---------------------------------------------------------- images
    def fbcon_img(self, box):
        w, h = box.width * 0.94, box.height * 0.86
        r = Rectangle(width=w, height=h, stroke_width=0, fill_color=BLACK, fill_opacity=1).move_to(box)
        lines = VGroup(*[Rectangle(width=w * f, height=h * 0.06, stroke_width=0, fill_color=GREY_B,
                                   fill_opacity=0.8) for f in (0.7, 0.5, 0.62, 0.3)])
        lines.arrange(DOWN, aligned_edge=LEFT, buff=h * 0.08).align_to(r, UP + LEFT).shift([w * 0.05, -h * 0.1, 0])
        return VGroup(r, lines)

    def black_img(self, box):
        return Rectangle(width=box.width * 0.94, height=box.height * 0.86, stroke_width=0,
                         fill_color="#111111", fill_opacity=1).move_to(box)

    def grad_img(self, box):
        w, h = box.width * 0.94, box.height * 0.86
        n = 12
        g = VGroup(*[Rectangle(width=w / n, height=h, stroke_width=0,
                               fill_color=interpolate_color(BLACK, BLUE_B, i / (n - 1)), fill_opacity=1)
                     for i in range(n)]).arrange(RIGHT, buff=0).move_to(box)
        return g

    def bars_img(self, box):
        w, h = box.width * 0.94, box.height * 0.86
        cols = [WHITE, YELLOW, TEAL, GREEN, PURPLE, RED, BLUE]
        return VGroup(*[Rectangle(width=w / 7, height=h, stroke_width=0, fill_color=c, fill_opacity=1)
                        for c in cols]).arrange(RIGHT, buff=0).move_to(box)

    def desk_img(self, box, n=0, explorer=True):
        w, h = box.width * 0.94, box.height * 0.86
        bg = Rectangle(width=w, height=h, stroke_width=0, fill_color=DESK_C, fill_opacity=1).move_to(box)
        bar = Rectangle(width=w, height=h * 0.08, stroke_width=0, fill_color=GREY_D,
                        fill_opacity=1).align_to(bg, DOWN).align_to(bg, LEFT)
        g = VGroup(bg, bar)
        if explorer:
            win = Rectangle(width=w * 0.46, height=h * 0.75, stroke_width=1, stroke_color=WHITE,
                            fill_color=GREY_A, fill_opacity=1).move_to(bg.get_center() + [-w * 0.2, h * 0.04, 0])
            tb = Rectangle(width=w * 0.46, height=h * 0.08, stroke_width=0, fill_color=BLUE_D,
                           fill_opacity=1).align_to(win, UP).align_to(win, LEFT)
            g.add(win, tb)
            term = Rectangle(width=w * 0.5, height=h * 0.4, stroke_width=1, stroke_color=WHITE,
                             fill_color=BLACK, fill_opacity=1).move_to(bg.get_center() + [w * 0.22, -h * 0.18, 0])
            g.add(term)
        if n:
            g.add(M(f"#{n}", max(7, int(10 * box.height)), WHITE).next_to(bar, UP, buff=0.02).align_to(bg, RIGHT))
        return g

    def cursor_shape(self, s):
        return Polygon([0, 0, 0], [0, -s, 0], [s * 0.3, -s * 0.72, 0], [s * 0.62, -s * 0.72, 0],
                       color=BLACK, fill_color=WHITE, fill_opacity=1, stroke_width=1)

    def scan_box(self, box):
        r = Rectangle(width=box.width + 0.12, height=box.height + 0.1, stroke_color=YELLOW, stroke_width=4)
        r.move_to(box)
        t = T("FIMD\n正在扫", 11, YELLOW).next_to(r, RIGHT, buff=0.08)
        return VGroup(r, t)

    # ---------------------------------------------------------- narration
    def step(self, key, title, sub, lines, cap):
        self.next_section(key)
        t = VGroup(T(title, 28, YELLOW, weight=BOLD), T(sub, 15, GREY_B)).arrange(RIGHT, buff=0.3,
                                                                                  aligned_edge=DOWN)
        t.to_edge(UP, buff=0.1)
        ll = VGroup(*[M(s, 12, GREY_B if s.startswith(("#", "(")) else GREEN_B) for s in lines])
        if lines:
            ll.arrange(DOWN, aligned_edge=LEFT, buff=0.09)
            if ll.width > self.logbox.width - 0.25:
                ll.scale_to_fit_width(self.logbox.width - 0.25)
            ll.align_to(self.logbox, UP).align_to(self.logbox, LEFT).shift([0.12, -0.15, 0])
        c = self.cap_text(cap)
        anims = [FadeOut(self.title), FadeOut(self.cap)]
        if len(self.loglines):
            anims.append(FadeOut(self.loglines))
        self.play(*anims, run_time=0.3)
        shown = [FadeIn(t), FadeIn(c)]
        if lines:
            shown.append(LaggedStart(*[FadeIn(x, shift=RIGHT * 0.1) for x in ll], lag_ratio=0.2))
        self.play(*shown, run_time=1.2)
        self.wait(1.2)
        self.title, self.loglines, self.cap = t, ll, c

    def cap_text(self, cap):
        c = T(cap, 17, WHITE).to_edge(DOWN, buff=0.12)
        if c.width > 13.6:
            c.scale_to_fit_width(13.6)
        return c

    def caption(self, cap, wait=2.5):
        c = self.cap_text(cap)
        self.play(FadeTransform(self.cap, c), run_time=0.4)
        self.cap = c
        self.wait(wait)

    @staticmethod
    def dim(a, lit=False):
        a[0].set_stroke(opacity=1 if lit else 0.3)
        a[0].set_fill(opacity=0.22 if lit else 0.04)
        a[1].set_opacity(1 if lit else 0.3)
        return a

    def on(self, *actors):
        anims = []
        for a in self.actors:
            tgt = self.dim(a.copy(), a in actors)
            anims.append(Transform(a, tgt))
        self.play(*anims, run_time=0.4)

    # ---------------------------------------------------------- memory actions
    def set_reg(self, key, val, both=False, run=0.5):
        """CPU writes the shadow column (both=True: registers with no shadow)."""
        r = self.rows[key]
        anims = []
        ns = M(val, 10, YELLOW).move_to(r["s"])
        anims.append(Transform(r["s"], ns))
        r["sv"] = val
        if both:
            na = M(val, 10, GREEN_B).move_to(r["a"])
            anims.append(Transform(r["a"], na))
            r["av"] = val
        anims.append(Indicate(r["bg"], color=YELLOW, scale_factor=1.0))
        self.play(*anims, run_time=run)

    def latch(self, scr_new=None, scan_to=None, front_img=None):
        """VSYNC: IRQ 65, every pending shadow value becomes active."""
        x, y, w, h = SCR
        sweep = Line([x - w / 2, y + h / 2, 0], [x + w / 2, y + h / 2, 0], color=YELLOW, stroke_width=3)
        self.add(sweep)
        self.play(sweep.animate.shift(DOWN * h), run_time=0.4, rate_func=linear)
        self.remove(sweep)
        anims = []
        for k, r in self.rows.items():
            if r["sv"] != r["av"]:
                na = M(r["sv"], 10, GREEN_B).move_to(r["a"])
                anims.append(Transform(r["a"], na))
                anims.append(Indicate(r["bg"], color=GREEN, scale_factor=1.0))
                r["av"] = r["sv"]
        self.vbl += 1
        anims.append(Transform(self.vbl_t, M(f"vblank {self.vbl}", 11, GREY_B).move_to(self.vbl_t, aligned_edge=LEFT)))
        anims.append(Flash(self.irq[0], color=GREEN, flash_radius=0.2))
        anims.append(self.irq.animate.set_color(GREEN))
        if scan_to is not None:
            anims.append(Transform(self.scan, self.scan_box(scan_to)))
        if scr_new is not None:
            anims.append(FadeTransform(self.scr_img, scr_new))
        self.play(*anims, run_time=0.7)
        if scr_new is not None:
            self.scr_img = scr_new

    def packet(self, src, dst, col, label=None, n=4, run=1.0, path_arc=0):
        """A few blocks flying from src to dst = a memmove / DMA."""
        dots = VGroup(*[Square(0.1, stroke_width=0, fill_color=col, fill_opacity=1) for _ in range(n)])
        for d in dots:
            d.move_to(src.get_center())
        lbl = None
        anims = [LaggedStart(*[d.animate(path_arc=path_arc).move_to(dst.get_center()) for d in dots],
                             lag_ratio=0.25)]
        if label:
            lbl = T(label, 12, col).move_to((src.get_center() + dst.get_center()) / 2 + [0, 0.18, 0])
            lbl.add_background_rectangle(color=BLACK, opacity=0.75)
            self.add(lbl)
        self.add(dots)
        self.play(*anims, run_time=run)
        self.remove(*dots, dots)
        if lbl is not None:
            self.play(FadeOut(lbl), run_time=0.25)

    def put_img(self, attr, new, run=0.4):
        old = getattr(self, attr)
        self.play(FadeTransform(old, new), run_time=run)
        setattr(self, attr, new)

    # ------------------------------------------------------------- scene
    def construct(self):
        self.build_static()
        self.next_section("intro")
        intro = T("Tiny210 显示：每一步写了哪块内存、哪个寄存器", 32, WHITE, weight=BOLD)
        sub = T("S5PV210 FIMD · 两个扫描槽 · 影子寄存器 + VSYNC · window 4 硬件光标 · 没有 GPU / DMA 引擎",
                17, GREY_B).next_to(intro, DOWN)
        sub2 = T("缓冲编号 ①–⑥ 同 display-out.svg / windemo-vm.svg", 15, GREY_B).next_to(sub, DOWN)
        bg = Rectangle(width=15, height=8.5, fill_color=BLACK, fill_opacity=0.88, stroke_width=0)
        self.add(bg, intro, sub, sub2)
        self.wait(2.5)
        self.play(FadeOut(bg), FadeOut(intro), FadeOut(sub), FadeOut(sub2))

        # 0 ------------------------------------------------------------
        self.step("t0", "0 · 上电：s3c-fb 点亮 FIMD", "时序寄存器只写一次",
                  ["s3c-fb: S70 800x480,", "  pixel clock 27791666 Hz,", "  fb 28000000",
                   "fb0: s3c-fb 800x480 32 bpp,", "  1536000 bytes at 28000000",
                   "# fbcon 画在 slot 0"],
                  "s3c_fb_probe 写 VIDCON0 / VIDTCON / WINCON0，window 0 从 0x28000000 读 800×480×4 = 1.5 MiB")
        self.on(self.a_fimd)
        self.play(*[Indicate(self.rows[k]["bg"], color=YELLOW, scale_factor=1.0)
                    for k in ("VIDCON0", "VIDTCON", "WINCON0", "ADD0B0", "ADD1B0")], run_time=0.9)
        self.caption("ADD0B0 = 起点 0x28000000，ADD1B0 = 终点 0x28177000（= 起点 + 0x177000 = 1536000 B）")
        self.on(self.a_cpu)
        self.packet(self.a_cpu, self.s0, GREY_B, "fbcon 写字", run=0.8)
        self.caption("帧缓冲保留区 0x28000000–0x283FFFFF：Normal 不可缓存、XN；D-cache 本来就关，CPU 写直达 DDR")

        # 1 ------------------------------------------------------------
        self.step("t1", "1 · exynos-drm 注册 card0", "两个扫描槽，各 2 MiB 对齐",
                  ["drm: card0 exynos, 800x480@57,", "  2 scanout buffers, IRQ vblank",
                   "exynos-drm: FIMD S70,", "  slots at 28000000 and 28200000",
                   "# request_irq(65) 成功 → IRQ 模式"],
                  "slot 0 = 0x28000000，slot 1 = 0x28200000；屏上那块是前台，另一块是 CPU 能放心画的后台")
        self.on(self.a_drm, self.a_fimd)
        self.play(Indicate(self.s0, color=SLOT0_C), Indicate(self.s1, color=SLOT1_C), run_time=0.9)
        self.set_reg("INTCON", "0x9001", both=True)
        self.caption("VIDINTCON0 = 0x9001：打开帧中断 → VIC 的 IRQ 65 = vblank；这个寄存器没有影子，直接生效")

        # 2 ------------------------------------------------------------
        self.step("t2", "2 · drmtest：用户态 master", "slot 直接 mmap 进进程",
                  ["drmtest: 2 dumb buffers 800x480", "  pitch 3200, 2097152 bytes each",
                   "  fb 256 and 257",
                   "drmtest: modeset 800x480,", "  crtc 1 shows fb 256",
                   "drmtest: displayed fb=257", "  sequence=47957",
                   "drmtest: vblank 47965 -> 47966", "  in 16865 us",
                   "drmtest: OK"],
                  "MAP_DUMB 给 offset = slot × 0x200000 → mmap → L1[0x100..0x103] 用户段直通 0x28000000（AP=11）")
        self.on(self.a_user, self.a_drm)
        self.packet(self.a_user, self.s0, TEAL_B, "用户直接写像素", run=0.9)
        self.put_img("s0_img", self.grad_img(self.s0))
        self.latch(scr_new=self.grad_img(self.scr))
        self.caption("modeset：crtc 1 显示 fb 256 = slot 0 的渐变（实板 2026-12-06 看到了）")
        self.packet(self.a_user, self.s1, TEAL_B, "画 slot 1", run=0.8)
        self.put_img("s1_img", self.bars_img(self.s1))
        self.on(self.a_drm, self.a_fimd)
        self.set_reg("ADD0B0", "0x28200000")
        self.set_reg("ADD1B0", "0x28377000")
        self.caption("PAGE_FLIP：set_scanout 只写两个影子地址；FIMD 这一帧还在扫 slot 0，所以不会撕裂", wait=1.8)
        self.latch(scr_new=self.bars_img(self.scr), scan_to=self.s1)
        self.caption("VSYNC：IRQ 65，影子 → 活动，下一帧从 slot 1 读；两次 vblank 间隔 16865 µs（实测 59.3 Hz）")
        self.set_reg("ADD0B0", "0x28000000")
        self.set_reg("ADD1B0", "0x28177000")
        self.latch(scr_new=self.grad_img(self.scr), scan_to=self.s0)
        self.caption("drmtest 退出：切回 slot 0，release master；用户映射在进程退出时随 L1 一起清掉", wait=1.8)

        # 3 ------------------------------------------------------------
        self.step("t3", "3 · windemo 第一次 CreateWindow", "win32k 成为内核 master",
                  ["# W32_CREATE → ensure_display()", "drm_client_acquire → commit(0)",
                   "shadow = win_alloc(800*480*4)", "cursor_set(12x19 ARGB)",
                   "win32k: 800x480 on S5PV210", "  FIMD KMS, vblank page flip,",
                   "  hardware cursor"],
                  "drm_client_acquire：master = 内核客户端，fbcon 暂停；从 slot 0 开始，front = 0")
        self.on(self.a_win, self.a_drm)
        self.play(FadeIn(self.shadow), run_time=0.6)
        self.caption("④ shadow 在 GUI arena 0x27000000 起：800×480×4 = 1.5 MiB，win32k 合成整屏用，CPU 专用")
        self.play(FadeIn(self.surf), FadeIn(self.back), FadeIn(self.ktmp), run_time=0.6)
        self.caption("每个顶层窗口再分配 ③ surf + ② back 两块（explorer 370×360×4 = 520 KiB × 2）；5 个窗口约 6.9 MiB")
        self.on(self.a_win, self.a_fimd, self.a_cpu)
        self.packet(self.a_cpu, self.cur, CUR_C, "箭头 → 光标缓冲", run=0.8)
        self.cur_img = self.cursor_shape(0.22).move_to(self.cur)
        self.play(FadeIn(self.cur_img), run_time=0.3)
        self.set_reg("WINCON4", "0x476")
        self.set_reg("W4ADD0", "0x28377010")
        self.caption("⑥ 光标缓冲 0x28377000（slot 1 之后，72×64×4 = 18 KiB）；WINCON4 = A888 每像素 α，先不开 ENWIN")

        # 4 ------------------------------------------------------------
        self.step("t4", "4 · WM_PAINT：用户页里只有命令", "① batch[] 在 windemo 的 bss",
                  ["# GetMessage → W32_GETMSG", "  copyout(km) → 用户栈",
                   "# BeginPaint / FillRect / TextOut", "  → batch[16384]（只记命令）",
                   "# 满了或 EndPaint → W32_GDI"],
                  "windemo 的用户页来自 kalloc 池：栈 4 页、bss 里 16 KiB 的 batch[]；它看不到 arena 和 slot")
        self.on(self.a_user, self.a_win)
        self.play(FadeIn(self.ustack), FadeIn(self.ubss), run_time=0.5)
        self.packet(self.a_win, self.ustack, TEAL_B, "copyout 消息", run=0.8)
        self.packet(self.ustack, self.ubss, ORANGE, "GDI 命令", n=3, run=0.7)
        self.caption("① batch[] 只有命令（坐标、颜色、字），没有像素；VA 0x65C8 起，L2[0x06..0x0A]")
        self.packet(self.ubss, self.ktmp, ORANGE, "W32_GDI copyin", run=0.9)
        self.caption("内核用 walkaddr 查 windemo 的 L2 得 PA，kva = PA 读出来，拷进 arena 里的临时缓冲")

        # 5 ------------------------------------------------------------
        self.step("t5", "5 · 内核画：② back → ③ surf → ④ shadow", "全在 GUI arena 里，CPU memmove",
                  ["# sys_gdi: 逐条光栅化 → back", "# W32_ENDPAINT: back → surf", "#   (只拷 painting 区)",
                   "# compose: 按 Z 序 surf → shadow", "#   只拷没被挡住的块",
                   "# damage ∪= 改动区"],
                  "sys_gdi 把命令画进 ② back；EndPaint 把 back 拷进 ③ surf（合成器只看 surf，看不到画一半的窗口）")
        self.on(self.a_win, self.a_cpu)
        self.packet(self.ktmp, self.back, GREEN_A, None, run=0.7)
        self.packet(self.back, self.surf, GREEN_B, None, run=0.7)
        self.packet(self.surf, self.shadow, ARENA_C, None, run=0.7)
        self.caption("compose 只拷交集非空的块；交集为空时 risect 得负宽 → 曾经变成 4 GiB 的 memmove（第 9 步）")

        # 6 ------------------------------------------------------------
        self.step("t6", "6 · present：shadow → 后台 slot", "win32k-present 工作队列",
                  ["# b = 1 - front = 1", "# 区域 = damage ∪ 上一帧 damage",
                   "copy_to_buffer(1, 区域)", "drm_client_flip(1)", "  → commit_locked",
                   "  → set_scanout + vblank_wait"],
                  "后台是 slot 1；要拷的是 damage ∪ 上一帧 damage（slot 1 还缺上一帧的改动）")
        self.on(self.a_win, self.a_cpu)
        self.packet(self.shadow, self.s1, SLOT1_C, "copy_to_buffer", n=6, run=1.2)
        self.put_img("s1_img", self.desk_img(self.s1, 1))
        self.on(self.a_drm, self.a_fimd)
        self.set_reg("ADD0B0", "0x28200000")
        self.set_reg("ADD1B0", "0x28377000")
        self.caption("CPU 逐行 memmove 到不可缓存的 slot，没有 DMA、不用清 cache；然后只写两个影子地址，睡在 vblank 上")

        # 7 ------------------------------------------------------------
        self.step("t7", "7 · VSYNC：FIMD 换到 slot 1", "IRQ 65 → fimd_irq → vblank",
                  ["# fimd_irq: 清 INT_FRAME", "drm_simple_handle_vblank()", "  vbl_count++, wakeup",
                   "# present_fn 醒来: front = 1"],
                  "VSYNC 时 FIMD 自己把影子锁存成活动值，下一帧按物理地址 DMA 读 slot 1——不经过 MMU")
        self.latch(scr_new=self.desk_img(self.scr, 1), scan_to=self.s1)
        self.on(self.a_win)
        self.caption("present_fn 醒来，front = 1；slot 0 变成后台，下一帧往那里拷")

        # 8 ------------------------------------------------------------
        self.step("t8", "8 · 鼠标：只改 window 4 的寄存器", "不碰像素、不等 vblank",
                  ["# ehci_irq (IRQ 55) → usbmouse", "# input_work_fn → mouse_move",
                   "cursor_update → drm_client_cursor_move", "  → fimd_cursor_move(400, 240)",
                   "SHADOWCON |= PROTECT4", "VIDOSD4A/B, W4ADD0B0 ...", "SHADOWCON &= ~PROTECT4"],
                  "USB 报告经 EHCI 周期调度进 DDR，IRQ 55 → input core → win32k 命中测试")
        self.on(self.a_usb, self.a_win)
        self.packet(self.a_usb, self.a_win, GOLD, "REL_X / REL_Y", n=3, run=0.7)
        self.on(self.a_fimd)
        self.set_reg("SHADOW", "0x4011", both=True)
        self.set_reg("OSD4A", "0xc80f0")
        self.set_reg("OSD4B", "0xcd902")
        self.set_reg("WINCON4", "0x477")
        self.set_reg("SHADOW", "0x11", both=True)
        self.caption("PROTECT4 先挡住锁存，写完 5 个寄存器再放开：下一帧一起生效，箭头不会一半在旧位置")
        cur = self.cursor_shape(0.22).move_to(self.scr.get_center() + [0.08, 0.0, 0])
        self.latch()
        self.play(FadeIn(cur), Indicate(self.cur, color=CUR_C), run_time=0.5)
        self.caption("window 4 读 ⑥ 光标缓冲，混合器按每像素 α 叠在 window 0 上；slot 里的桌面一个像素都没改")
        cur2 = cur.copy().shift([0.3, -0.15, 0])
        self.set_reg("OSD4A", "0xd20fa", run=0.35)
        self.set_reg("OSD4B", "0xd790c", run=0.35)
        self.latch()
        self.play(Transform(cur, cur2), run_time=0.4)
        self.caption("移到 (420, 250)：只改 VIDOSD4A/B（x<<11 | y），下一帧生效；不重画桌面、不触发 present")

        # 9 ------------------------------------------------------------
        self.step("t9", "9 · 那次 panic：读穿到 0x28400000", "2026-12-06 已修",
                  ["# 双击窗口 → compose()", "# risect(不相交) → w < 0",
                   "# (uint)w*4 ≈ 4 GiB memmove", "data abort at 0x28400000",
                   "# 修复: rempty(&r) → continue"],
                  "compose 里两个 x 不相交的矩形求交，宽度为负，转成 uint 后是近 4 GiB 的 memmove")
        self.on(self.a_win, self.a_cpu)
        path = VGroup(self.arena, self.s0, self.s1, self.cur, self.hole)
        rd = Arrow(self.arena.get_right() + [0.1, 0, 0], self.hole.get_right() + [0.1, 0, 0],
                   path_arc=0.6, color=RED, stroke_width=4, buff=0)
        self.play(Create(rd), run_time=1.2)
        self.play(Indicate(self.hole, color=RED, scale_factor=1.15), run_time=0.6)
        self.caption("从 arena 一路读过 slot 0、slot 1、光标缓冲，到 0x28400000 没有映射 → data abort")
        fix = T("修复：if(rempty(&r)) continue;", 14, GREEN_B).next_to(self.vs_lbl, DOWN, buff=0.45)
        self.play(FadeOut(rd), FadeIn(fix), run_time=0.6)
        self.caption("修复：交集为空就跳过（win32k.c compose / ENDPAINT 两处），rpi3 同样修了", wait=2)
        self.play(FadeOut(fix), run_time=0.3)

        # 10 -----------------------------------------------------------
        self.step("t10", "10 · 一帧接一帧", "两个 slot 轮流，CPU 只写后台",
                  ["# 帧 n: 拷进 slot 0, flip(0)", "# 帧 n+1: 拷进 slot 1, flip(1)",
                   "# 每帧最多翻一次", "# 输入和系统调用不等 vblank"],
                  "下一帧：front = 1，后台是 slot 0；拷 damage ∪ 上一帧 damage，再翻回 slot 0")
        for k, (dst, attr, slot, add0, add1) in enumerate(
                [(self.s0, "s0_img", self.s0, "0x28000000", "0x28177000"),
                 (self.s1, "s1_img", self.s1, "0x28200000", "0x28377000")]):
            n = 2 + k
            self.on(self.a_win, self.a_cpu)
            self.packet(self.shadow, dst, SLOT0_C if k == 0 else SLOT1_C, None, n=5, run=0.8)
            self.put_img(attr, self.desk_img(dst, n), run=0.3)
            self.on(self.a_fimd)
            self.set_reg("ADD0B0", add0, run=0.35)
            self.set_reg("ADD1B0", add1, run=0.35)
            self.latch(scr_new=self.desk_img(self.scr, n), scan_to=slot)
        self.caption("CPU 永远只写 FIMD 没在扫的那块；FIMD 只在 VSYNC 换块——所以既不撕裂，也不用 DMA 引擎")

        # summary ------------------------------------------------------
        self.next_section("summary")
        self.play(FadeOut(self.title), FadeOut(self.cap), FadeOut(self.loglines), run_time=0.3)
        bg = Rectangle(width=15, height=8.5, fill_color=BLACK, fill_opacity=0.9, stroke_width=0)
        rows = [
            ("① batch[]", "windemo bss（kalloc 页）", "用户态写命令", ORANGE),
            ("② back / ③ surf", "GUI arena 0x27000000", "sys_gdi 画 · EndPaint 拷", GREEN_B),
            ("④ shadow", "GUI arena", "compose 按 Z 序合成", ARENA_C),
            ("⑤ slot 0 / 1", "0x28000000 / 0x28200000", "CPU copy_to_buffer → 影子地址 → VSYNC", SLOT1_C),
            ("⑥ 光标缓冲", "0x28377000", "window 4；移动只改 VIDOSD4A/B", CUR_C),
            ("寄存器", "0xF8000000", "影子写 · VSYNC 锁存 · IRQ 65 唤醒", YELLOW),
        ]
        tbl = VGroup()
        for a, b, c, col in rows:
            tbl.add(VGroup(T(a, 20, col),
                           M(b, 15, GREY_B), T(c, 18, WHITE)))
        for r in tbl:
            r[0].move_to([-5.0, 0, 0], aligned_edge=LEFT)
            r[1].move_to([-1.9, 0, 0], aligned_edge=LEFT)
            r[2].move_to([1.6, 0, 0], aligned_edge=LEFT)
        for i, r in enumerate(tbl):
            r.shift([0, 1.6 - i * 0.62, 0])
        head = T("总结：一帧像素在内存里的路", 30, YELLOW, weight=BOLD).move_to([0, 2.8, 0])
        foot = T("用户态只碰 ①；②–⑥ 和寄存器都在内核特权段，windemo 看不见", 18, GREY_B).move_to([0, -2.6, 0])
        self.play(FadeIn(bg), FadeIn(head), run_time=0.6)
        self.play(LaggedStart(*[FadeIn(r, shift=RIGHT * 0.2) for r in tbl], lag_ratio=0.3), run_time=2.4)
        self.play(FadeIn(foot), run_time=0.5)
        self.wait(4)
