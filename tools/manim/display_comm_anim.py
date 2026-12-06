"""Animated walk through doc/readme/tiny210/images/display-comm.svg: the
Tiny210 display + input communication paths, one step at a time.

Same lanes and step numbers as the diagram:
  0 register card0, 1-2 drmtest (user-space DRM master), 3-8 a win32
  application's window from CreateWindow to the picture on the S70,
  9-10 USB mouse -> FIMD window 4 cursor, 11-12 release / text console.

Render (from the repository root):
    manim -qm --media_dir build/manim tools/manim/display_comm_anim.py DisplayComm
    manim -qh --media_dir build/manim tools/manim/display_comm_anim.py DisplayComm
  -> copy media/videos/display_comm_anim/<q>/DisplayComm.mp4 to
     doc/readme/tiny210/videos/display-comm-anim.mp4
Fonts: ANIM_CJK / ANIM_MONO (default Hiragino Sans GB / Menlo on macOS).
"""
import os

from manim import *

FONT = os.environ.get("ANIM_CJK", "Hiragino Sans GB")
MONO = os.environ.get("ANIM_MONO", "Menlo")

C_TEAL, C_BLUE, C_PURPLE, C_RED, C_OR, C_GREEN, C_GRAY = (
    "#26a69a", "#5c9ded", "#b388ff", "#ef5350", "#ffa726", "#66bb6a", "#9e9e9e")
STEP_C = {0: C_PURPLE, 1: C_BLUE, 2: C_BLUE, 3: C_TEAL, 4: C_TEAL, 5: C_TEAL, 6: C_RED,
          7: C_RED, 8: C_RED, 9: C_OR, 10: C_OR, 11: C_GRAY, 12: C_GRAY}

LANES = [("用户空间", C_TEAL, 2.55), ("系统调用", C_GREEN, 1.6), ("win32k", C_TEAL, 0.65),
         ("DRM 核心", C_BLUE, -0.3), ("驱动", C_PURPLE, -1.25), ("硬件", C_RED, -2.2)]

# key: (title, sub, lane index, x, color)
BOXES = {
    "drmtest": ("drmtest", "用户态 DRM master", 0, -3.7, C_BLUE),
    "app": ("win32 应用", "windemo · explorer", 0, 0.2, C_TEAL),
    "sh": ("sh · printf", "文本控制台", 0, 4.4, C_GRAY),
    "card0": ("/dev/dri/card0", "kms_open/ioctl/mmap", 1, -3.7, C_GREEN),
    "sys": ("SYS_win32k", "sys_win32k(op)", 1, 0.2, C_GREEN),
    "fb0": ("/dev/fb0", "fbcon · s3c_fb_pan", 1, 4.4, C_GREEN),
    "input": ("输入", "input_work_fn", 2, -3.7, C_OR),
    "wm": ("窗口 + 消息", "wins[] · kq", 2, -1.3, C_TEAL),
    "gdi": ("GDI + 合成", "back→surf→shadow", 2, 1.1, C_TEAL),
    "present": ("present_fn", "shadow→后台 slot", 2, 3.6, C_RED),
    "obj": ("对象 + master", "dumb · fb_id", 3, -3.7, C_BLUE),
    "client": ("drm_client_*", "acquire·flip·cursor", 3, -1.0, C_BLUE),
    "commit": ("commit_locked", "set_scanout+等vblank", 3, 1.6, C_BLUE),
    "vblank": ("vblank 计数", "vbl_count++ wakeup", 3, 4.3, C_BLUE),
    "ehci": ("EHCI→usbmouse", "→ input core", 4, -3.7, C_OR),
    "scan": ("fimd_set_scanout", "s3c_fb_set_scanout", 4, -0.5, C_PURPLE),
    "cur": ("fimd_cursor_move", "window 4 寄存器", 4, 2.0, C_OR),
    "irq": ("fimd_irq", "IRQ 65", 4, 4.5, C_RED),
    "usb": ("USB 接收器", "046d:c534 → hub", 5, -3.7, C_RED),
    "fimd": ("FIMD", "window 0 / 4 · 影子寄存器", 5, 0.2, C_RED),
    "vic": ("VIC", "IRQ 65/55/25", 5, 2.8, C_RED),
    "lcd": ("S70 LCD", "800×480 RGB", 5, 5.3, C_RED),
}


def T(s, size=20, color=WHITE, **kw):
    return Text(s, font=FONT, font_size=size, color=color, **kw)


def M(s, size=16, color=WHITE):
    return Text(s, font=MONO, font_size=size, color=color)


class DisplayComm(Scene):
    def setup_diagram(self):
        lanes = VGroup()
        for name, col, y in LANES:
            band = Rectangle(width=13.9, height=0.86, stroke_color=col, stroke_width=1,
                             fill_color=col, fill_opacity=0.07).move_to([0.05, y, 0])
            lab = T(name, 16, col, weight=BOLD).move_to([-6.35, y, 0])
            lanes.add(VGroup(band, lab))
        self.box = {}
        boxes = VGroup()
        for k, (t, s, li, x, col) in BOXES.items():
            y = LANES[li][2]
            r = RoundedRectangle(width=2.05, height=0.7, corner_radius=0.1, stroke_color=col,
                                 stroke_width=2, fill_color="#1e1e1e", fill_opacity=1)
            r.move_to([x, y, 0])
            lab = VGroup(T(t, 15, col, weight=BOLD), T(s, 11, GRAY_B)).arrange(DOWN, buff=0.04)
            lab.move_to(r)
            g = VGroup(r, lab)
            self.box[k] = g
            boxes.add(g)
        return lanes, boxes

    # ------------------------------------------------------------------ helpers
    def header(self, n, title, sub):
        c = STEP_C[n]
        dot = Circle(radius=0.24, fill_color=c, fill_opacity=1, stroke_width=0)
        num = T(str(n), 20, WHITE, weight=BOLD).move_to(dot)
        t = T(title, 26, c, weight=BOLD)
        g = VGroup(VGroup(dot, num), t).arrange(RIGHT, buff=0.2)
        s = T(sub, 15, GRAY_B)
        h = VGroup(g, s).arrange(DOWN, buff=0.06).to_edge(UP, buff=0.08)
        return h

    def caption(self, lines):
        g = VGroup(*[T(l, 16, WHITE) for l in lines]).arrange(DOWN, buff=0.08, aligned_edge=LEFT)
        g.to_edge(DOWN, buff=0.12)
        return g

    def show_step(self, n, title, sub, cap):
        h = self.header(n, title, sub)
        c = self.caption(cap)
        anims = [FadeIn(h, shift=DOWN * 0.2), FadeIn(c)]
        if self.cur_head is not None:
            anims = [FadeOut(self.cur_head), FadeOut(self.cur_cap)] + anims
        self.play(*anims, run_time=0.6)
        self.cur_head, self.cur_cap = h, c

    def hl(self, keys, col):
        return [self.box[k][0].animate.set_stroke(col, width=5) for k in keys]

    def unhl(self):
        return [b[0].animate.set_stroke(BOXES[k][4], width=2) for k, b in self.box.items()]

    def flow(self, keys, col, labels=(), run=0.7, keep=False):
        """A packet travels box to box; label i rides on segment i."""
        arrows, tags = VGroup(), VGroup()
        pkt = Dot(radius=0.11, color=col).move_to(self.box[keys[0]])
        self.add(pkt)
        for i in range(len(keys) - 1):
            a, b = self.box[keys[i]], self.box[keys[i + 1]]
            ar = Arrow(a.get_center(), b.get_center(), buff=0.38, color=col, stroke_width=4,
                       max_tip_length_to_length_ratio=0.12)
            anims = [GrowArrow(ar), pkt.animate.move_to(b), self.box[keys[i + 1]][0].animate.set_stroke(col, 5)]
            if i < len(labels) and labels[i]:
                tg = M(labels[i], 15, col)
                tg.add_background_rectangle(color="#111111", opacity=0.85, buff=0.05)
                tg.next_to(ar.get_center(), UP if abs(ar.get_vector()[1]) < 0.2 else RIGHT, buff=0.06)
                tags.add(tg)
                anims.append(FadeIn(tg))
            arrows.add(ar)
            self.play(*anims, run_time=run)
        self.play(FadeOut(pkt), run_time=0.2)
        if keep:
            return VGroup(arrows, tags)
        self.wait(0.6)
        self.play(FadeOut(arrows), FadeOut(tags), *self.unhl(), run_time=0.4)
        return None

    def memo(self, lines, col, pos):
        g = VGroup(*[M(l, 14, col) if all(ord(ch) < 128 for ch in l) else T(l, 14, col) for l in lines])
        g.arrange(DOWN, buff=0.06, aligned_edge=LEFT)
        bg = SurroundingRectangle(g, color=col, buff=0.12, corner_radius=0.08, fill_color="#121212",
                                  fill_opacity=0.95)
        m = VGroup(bg, g).move_to(pos)
        return m

    # ------------------------------------------------------------------ scene
    def construct(self):
        self.camera.background_color = "#141414"
        self.cur_head = self.cur_cap = None
        title = T("Tiny210 显示通信逻辑", 40, WHITE, weight=BOLD)
        sub = T("win32 应用 / drmtest → win32k → DRM 核心 → exynos FIMD → S70；USB 鼠标 → window 4 光标", 18, GRAY_B)
        g = VGroup(title, sub).arrange(DOWN, buff=0.25)
        self.play(FadeIn(g, shift=UP * 0.3))
        self.wait(1.5)
        self.play(FadeOut(g))
        lanes, boxes = self.setup_diagram()
        self.play(LaggedStart(*[FadeIn(l) for l in lanes], lag_ratio=0.1), run_time=1.2)
        self.play(LaggedStart(*[FadeIn(b, scale=0.9) for b in boxes], lag_ratio=0.04), run_time=2)
        self.show_step(0, "六层泳道", "用户空间 → 系统调用 → win32k → DRM 核心 → 驱动 → 硬件",
                       ["像素全靠 CPU 写：S5PV210 没有 GPU，也没有拷贝引擎。",
                        "同一时间只有一个 DRM master：drmtest 或 win32k。"])
        self.wait(2.5)

        # 0 register
        self.show_step(0, "注册 card0", "s3c_fb_probe 点亮 FIMD → fimd_kms_init → drm_simple_display_register",
                       ["s3c-fb 先写时序寄存器并开扫描，fbcon 在 slot 0 画字；",
                        "exynos-drm 把它包成 /dev/dri/card0：2 个 1 MiB 对齐的 slot，vblank 用 IRQ 65。"])
        self.flow(["fimd", "scan", "obj", "card0"], C_PURPLE, ["VIDTCON·ENVID", "slot0/1", "drm_dev_register"])

        # 1 drmtest open / mmap
        self.show_step(1, "drmtest：open + mmap", "用户态 DRM master",
                       ["kms_open：master = user_file（已有 master 就返回 -1），fbcon_pause(1)；",
                        "CREATE_DUMB 不分配内存，handle = slot+1；mmap → remap_pfn_range 1 MiB 段。"])
        self.flow(["drmtest", "card0", "obj"], C_BLUE, ["open·ioctl·mmap", "kms_create_dumb"])
        m = self.memo(["用户 VA 0x10000000 → slot0 0x28000000", "用户 VA 0x10200000 → slot1 0x28200000"], C_BLUE,
                      [3.9, 1.1, 0])
        self.play(FadeIn(m))
        self.wait(2)
        self.play(FadeOut(m))

        # 2 PAGE_FLIP
        self.show_step(2, "drmtest：PAGE_FLIP", "kms_page_flip → commit_locked → set_scanout → 睡到 vblank",
                       ["用户直接写后台 slot，再翻页；ioctl 同步返回（没有 event 队列）。"])
        self.flow(["drmtest", "card0", "obj", "commit", "scan", "fimd"], C_BLUE,
                  ["PAGE_FLIP", "", "kms_show_fb", "set_scanout", "VIDW00ADD0B0"])

        # 3 create window
        self.show_step(3, "win32 应用建窗：win32k 接管显示", "CreateWindow → W32_CREATE → ensure_display → drm_client_acquire",
                       ["第一个窗口让 win32k 成为 master（kclient_file），并在 GUI arena 里分配 shadow；",
                        "每个窗口再分配 surf + back 两块；光标图交给 window 4。"])
        self.flow(["app", "sys", "wm", "client"], C_TEAL, ["W32_CREATE", "sys_create", "acquire"])

        # 4 GDI
        self.show_step(4, "GDI 画进 back", "WM_PAINT → BeginPaint → FillRect / TextOut → W32_GDI",
                       ["user32 只把命令攒进 batch[]（用户 bss），一次系统调用交给内核；",
                        "sys_gdi copyin 后逐条光栅化到窗口的 back（GUI arena）。"])
        self.flow(["app", "sys", "gdi"], C_TEAL, ["W32_GDI batch", "sys_gdi → back"])

        # 5 EndPaint
        self.show_step(5, "EndPaint：合成到 shadow", "W32_ENDPAINT：back → surf → window_to_screen → shadow",
                       ["只拷没被上层窗口挡住的部分；damage ∪= 改动区，然后 queue_present()。",
                        "（2026-12-06 修过：compose 不跳过空交集会 memmove 负长度，读穿到 0x28400000）"])
        self.flow(["app", "sys", "gdi", "present"], C_TEAL, ["W32_ENDPAINT", "", "damage"])

        # 6 present
        self.show_step(6, "present_fn：拷进后台 slot", "工作队列 win32k-present · copy_to_buffer",
                       ["b = 1 − front；reg = damage ∪ prev_damage；shadow → slot 逐行 memmove；",
                        "slot 不可缓存（板上 D-cache 也关着）：写进去 FIMD 立刻看得见。"])
        m = self.memo(["slot0 0x28000000  front（屏上）", "slot1 0x28200000  back ← CPU 写"], C_RED, [-3.9, 1.1, 0])
        self.play(FadeIn(m))
        self.flow(["present", "client"], C_RED, ["drm_client_flip(b)"])
        self.play(FadeOut(m))

        # 7 shadow registers
        self.show_step(7, "写影子寄存器", "commit_locked → fimd_set_scanout → s3c_fb_set_scanout(pa)",
                       ["VIDW00ADD0B0 = 0x28200000，VIDW00ADD1B0 = 起始 + 800×480×4；",
                        "这是影子值：下一个 VSYNC 才锁存，所以换 slot 不撕裂。flip 线程睡在 vbl_count 上。"])
        self.flow(["client", "commit", "scan", "fimd"], C_RED, ["", "set_scanout", "影子寄存器"])

        # 8 vsync
        self.show_step(8, "VSYNC → 唤醒", "帧中断 → VIC → fimd_irq → drm_simple_handle_vblank",
                       ["FIMD 锁存新地址并开始从 slot1 扫描；帧中断 IRQ 65（板上每 16.9 ms 一次）；",
                        "fimd_irq 清 INTFRMPND → vbl_count++ → wakeup：flip 返回，front = b。"])
        self.flow(["fimd", "vic", "irq", "vblank", "commit"], C_RED, ["帧中断", "IRQ 65", "handle_vblank", "wakeup"],
                  run=0.6)
        self.flow(["fimd", "lcd"], C_RED, ["RGB 并口"], run=0.6)

        # 9 mouse
        self.show_step(9, "USB 鼠标报告", "ehci_irq（IRQ 55）→ usbmouse → input core → win32k",
                       ["接收器接口 1 是鼠标（复合设备，修过注册）；报告经 hub 分割事务、EHCI 周期调度进 DDR；",
                        "input_work_fn：mouse_move / button → 命中测试 → post_win → GETMSG 醒来。"])
        self.flow(["usb", "ehci", "input", "wm", "app"], C_OR, ["IRQ 55", "win32k_input_event", "post_win", "GETMSG"])

        # 10 cursor
        self.show_step(10, "光标：只改 window 4 寄存器", "cursor_update → drm_client_cursor_move → fimd_cursor_move",
                       ["PROTECT4 置位 → VIDOSD4A/B（位置）+ VIDW04ADD0B0/1B0/ADD2 → 清 PROTECT4；",
                        "下一帧一起生效：不改任何像素，也不触发 present。"])
        self.flow(["input", "client", "cur", "fimd"], C_OR, ["cursor_move", "funcs->cursor_move", "VIDOSD4A/B"])

        # 11 release
        self.show_step(11, "最后一个窗口关掉：交还显示", "present_fn → drm_client_release",
                       ["commit(0) 回到 slot 0、关 window 4、master = 0、fbcon_pause(0) 清屏恢复控制台；",
                        "drmtest close 走同样的 kms_postclose。之后用户态才能再 open card0。"])
        self.flow(["present", "client", "commit", "scan", "fimd"], C_GRAY, ["release", "commit(0)", "", "slot 0"])

        # 12 fbcon
        self.show_step(12, "文本控制台 / fb0", "fbcon 在 slot 0 画字 · /dev/fb0 平移不经过 DRM",
                       ["有 master 时 fbcon 暂停（嵌套计数）；fb0 的第二帧在 +1.5 MiB，和 slot 1 重叠，别同时用。"])
        self.flow(["sh", "fb0", "scan", "fimd", "lcd"], C_GRAY, ["write", "fbcon / pan", "", ""])

        # summary
        self.show_step(8, "一帧画面的完整路径", "GDI → back → surf → shadow → slot → 影子寄存器 → VSYNC → S70",
                       ["应用从不碰显存：像素在内核 GUI arena 里合成，CPU 拷进不在屏上的 slot，FIMD 在 VSYNC 换过去。"])
        keep = self.flow(["app", "sys", "gdi", "present", "client", "commit", "scan", "fimd", "lcd"], C_RED,
                         run=0.45, keep=True)
        self.wait(2.5)
        self.play(FadeOut(keep), FadeOut(self.cur_head), FadeOut(self.cur_cap), FadeOut(boxes), FadeOut(lanes))
        end = VGroup(T("图：doc/readme/tiny210/images/display-comm.svg", 20, GRAY_B),
                     T("文档：doc/readme/tiny210/drm-kms.md", 20, GRAY_B)).arrange(DOWN, buff=0.2)
        self.play(FadeIn(end))
        self.wait(2)
