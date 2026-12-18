"""dwc2 on rpi3-lock: how the CPU works the queues while the channels run, animated.
Combines the two static figures in doc/readme/rpi3/images/hcd-urb-token.svg
(tools/hcd_urb_token_svg.py): the dwc2 structure panel (work queues, IRQ 9 strip,
CPU scheduling, channel 6/7 registers, bus) and the swimlane timeline.  Upper half:
what is where right now; lower half: the same events laid out on the time axis.

Two meeting points only: the CPU writes channel registers (blue), the channel halts
and raises IRQ 9 on cpu0 (red).  Everything else is queues + kworkers on whatever
CPU the scheduler picks.  Window 5 is the exception: control transfers on channel 0
never enable the interrupt, the CPU polls HCINT0 in place.

Durations inside the windows are illustrative (same as the SVG), not measured.

    manim -qh --media_dir build/manim tools/manim/rpi3_dwc2_cpu_channel_anim.py Dwc2CpuChannel
    cp build/manim/videos/rpi3_dwc2_cpu_channel_anim/1080p60/Dwc2CpuChannel.mp4 \
       doc/readme/rpi3/videos/dwc2-cpu-channel.mp4
"""
from manim import *
import numpy as np

FONT, MONO = "Heiti SC", "Menlo"
INK, MUTED = "#24292f", "#57606a"
TEAL, TEAL_BG = "#0f766e", "#d5f5f0"
BLUE, BLUE_BG = "#0969da", "#ddf4ff"
BRN, BRN_BG = "#9a6700", "#f6e7c6"
RED, RED_BG = "#cf222e", "#ffebe9"
ORA, ORA_BG = "#bc4c00", "#fff1e5"
PUR, PUR_BG = "#8250df", "#f3e8ff"
GRAY, GRAY_BG = "#6e7781", "#eaeef2"
config.background_color = WHITE

KIND = {"irq": (RED, RED_BG), "kw": (BLUE, BLUE_BG), "other": (GRAY, GRAY_BG), "ch": (TEAL, TEAL_BG),
        "bus": (ORA, ORA_BG), "spin": (PUR, PUR_BG), "idle": ("#d0d7de", WHITE)}

# timeline: four windows of the SVG timeline (③ is folded into ④'s note)
WINS = [(0.0, 0.8, "① 空闲轮询：键盘 NAK"), (5.0, 5.5, "② 通道 7 问 Hub"),
        (20.0, 21.4, "④ 按下 l：DATA → 交还 → 重新提交"), (30.0, 31.0, "⑤ 控制传输：CPU 轮询通道 0")]
LANES = ["cpu0", "cpu1", "cpu2", "cpu3", "通道 0", "通道 6", "通道 7", "高速总线", "全速总线"]
TL_X0, TL_W, TL_GAP = -5.85, 3.05, 0.2
LANE_TOP, LANE_H = -0.5, 0.3
IRQ_IDLE = "IRQ 9 顶半部 · dwc2_irq() · cpu0：通道停下 → 读 HAINT、屏蔽 → 排工单；ACK 时直接写 CSPLIT"


def T(s, size=14, color=INK, **kw):
    return Text(s, font=FONT, font_size=size, color=color, **kw)


def M(s, size=12, color=INK, **kw):
    return Text(s, font=MONO, font_size=size, color=color, **kw)


def fit(m, w, h=None):
    if m.width > w:
        m.scale_to_fit_width(w)
    if h is not None and m.height > h:
        m.scale_to_fit_height(h)
    return m


def rbox(w, h, stroke, fill, sw=2, r=0.07):
    return RoundedRectangle(width=w, height=h, corner_radius=r, stroke_color=stroke, stroke_width=sw,
                            fill_color=fill, fill_opacity=1)


def tx(w, t):
    t0, t1 = WINS[w][:2]
    return TL_X0 + w * (TL_W + TL_GAP) + (t - t0) / (t1 - t0) * TL_W


def lane_y(i):
    return LANE_TOP - LANE_H / 2 - i * LANE_H


class Dwc2CpuChannel(Scene):
    def construct(self):
        self.note_m, self.st = None, None
        self.chips = {}
        self.w = 0
        self.opening()
        self.build()
        self.win1()
        self.win2()
        self.win4()
        self.win5()
        self.ending()

    # ================================================================== helpers
    def note(self, s, color=INK, wait=0.9):
        n = fit(T(s, 16, color), 13.5)
        bg = rbox(13.9, 0.52, MUTED, "#f6f8fa", 1.4).move_to([0, -3.72, 0])
        n.move_to(bg)
        g = VGroup(bg, n)
        if self.note_m is None:
            self.play(FadeIn(g), run_time=0.3)
        else:
            self.play(FadeOut(self.note_m), FadeIn(g), run_time=0.3)
        self.note_m = g
        if wait:
            self.wait(wait)

    def step_title(self, s):
        t = fit(T(s, 21, INK, weight=BOLD), 13.6).move_to([0, 3.76, 0])
        if self.st is not None:
            self.play(ReplacementTransform(self.st, t), run_time=0.4)
        else:
            self.play(FadeIn(t), run_time=0.4)
        self.st = t

    def fly(self, a, b, color, label=None, run=0.6, dashed=False):
        d = Dot(radius=0.07, color=color)
        g = VGroup(d)
        if label:
            g.add(fit(T(label, 10, color, weight=BOLD), 2.2).next_to(d, UP, buff=0.03))
        g.move_to(a)
        self.add(g)
        self.play(g.animate.move_to(b), run_time=run, rate_func=smooth)
        self.remove(g)

    # ------------------------------------------------------------- structure panel
    def panel(self, x, ytop, w, h, title, color, bg, sub=None):
        b = rbox(w, h, color, bg, 2).move_to([x, ytop - h / 2, 0])
        t = fit(T(title, 13, color, weight=BOLD), w - 0.2)
        t.move_to(b.get_corner(UL) + RIGHT * (0.1 + t.width / 2) + DOWN * 0.17)
        g = VGroup(b, t)
        if sub:
            s = fit(T(sub, 9.5, MUTED), w - 0.2)
            s.move_to(b.get_corner(UL) + RIGHT * (0.1 + s.width / 2) + DOWN * 0.38)
            g.add(s)
        return g

    def row(self, x, y, w, text, color=INK, fill=WHITE, stroke="#d0d7de", h=0.25, size=11):
        r = rbox(w, h, stroke, fill, 1.1, 0.04).move_to([x, y, 0])
        t = fit(M(text, size, color), w - 0.12, h - 0.06)
        t.move_to(r.get_left() + RIGHT * (0.06 + t.width / 2))
        return VGroup(r, t)

    def set_row(self, g, text, color=INK, fill=None):
        r, t = g[0], g[1]
        nt = fit(M(text, 11, color), r.width - 0.12, r.height - 0.06)
        nt.move_to(r.get_left() + RIGHT * (0.06 + nt.width / 2))
        anims = [Transform(t, nt)]
        if fill is not None:
            anims.append(r.animate.set_fill(fill))
        return anims

    def build_structure(self):
        g = VGroup()
        # queues (row A)
        self.q = {}
        qs = [("sys", "system_wq ×4", "kworker × 4"), ("hub", "dwc2_hub_wq", "kworker × 1"),
              ("per", "dwc2_periodic_wq", "kworker × 1"), ("kbd", "usbkbd_wq", "kworker × 1"),
              ("dly", "delayed_head · cpu0 每 10 ms 扫", None)]
        for i, (k, t, s) in enumerate(qs):
            col, bg = (RED, RED_BG) if k == "dly" else (BRN, BRN_BG)
            p = self.panel(-5.6 + i * 2.8, 3.45, 2.6, 0.82, t, col, bg, s)
            self.q[k] = p
            g.add(p)
        lab = T("工作队列（CPU 线程）：工单在这里排队 → kworker 出队执行 → 执行时写下面通道的寄存器", 11, BRN)
        lab.move_to([0, 2.5, 0])
        g.add(lab)
        # IRQ 9 strip (row B)
        self.irq = rbox(13.8, 0.36, RED, RED_BG, 2).move_to([0, 2.12, 0])
        self.irq_t = fit(T(IRQ_IDLE, 12, RED, weight=BOLD), 13.5).move_to(self.irq)
        g.add(self.irq, self.irq_t)
        # row C: CPUs, ch7, ch6, global+ch0, bus
        ytop, h = 1.82, 1.95
        self.cpu_p = self.panel(-5.6, ytop, 2.6, h, "CPU 调度（4 核）", BLUE, WHITE)
        self.cpu = []
        for i in range(4):
            r = self.row(-5.6, ytop - 0.52 - i * 0.37, 2.4, f"cpu{i} · 空闲", MUTED, h=0.3)
            self.cpu.append(r)
            self.cpu_p.add(r)
        g.add(self.cpu_p)
        self.reg = {}
        self.chp = {}
        defs = [(7, -2.8, "通道 7 寄存器（Hub EP1 IN）", [("HCCHAR", "HCCHAR7: ep1 IN · 中断"), ("HCSPLT", "HCSPLT7: 0（高速）"),
                                                        ("HCTSIZ", "HCTSIZ7: 1 B · PID"), ("HCDMA", "HCDMA7 → dwc2_hub_status"),
                                                        ("HCINT", "HCINT7: —")]),
                (6, 0.0, "通道 6 寄存器（键盘 EP1 IN）", [("HCCHAR", "HCCHAR6: ep1 IN · 中断"), ("HCSPLT", "HCSPLT6: hub 2 · port 3"),
                                                        ("HCTSIZ", "HCTSIZ6: 8 B · PID"), ("HCDMA", "HCDMA6 → kbd->report"),
                                                        ("HCINT", "HCINT6: —")]),
                (0, 2.8, "全局 + 通道 0（控制）", [("HAINTMSK", "HAINTMSK: —"), ("HAINT", "HAINT: —"),
                                                 ("HCCHAR", "HCCHAR0: ep0 控制"), ("HCTSIZ", "HCTSIZ0: —"),
                                                 ("HCINT", "HCINT0: —（不开中断）")])]
        for ch, x, title, rows in defs:
            p = self.panel(x, ytop, 2.6, h, title, TEAL if ch else PUR, WHITE)
            self.chp[ch] = p
            self.reg[ch] = {}
            for i, (k, t) in enumerate(rows):
                r = self.row(x, ytop - 0.48 - i * 0.3, 2.42, t, INK, h=0.25)
                self.reg[ch][k] = r
                p.add(r)
            g.add(p)
        self.bus_p = self.panel(5.6, ytop, 2.6, h, "总线", ORA, WHITE)
        self.bus = {}
        for i, (k, t) in enumerate([("hs", "高速：主机 ↔ Hub"), ("fs", "全速：Hub TT ↔ 键盘")]):
            lt = T(t, 10.5, MUTED).move_to([5.6, ytop - 0.5 - i * 0.75, 0])
            r = self.row(5.6, ytop - 0.78 - i * 0.75, 2.42, "（空闲）", MUTED, h=0.3)
            self.bus[k] = r
            self.bus_p.add(lt, r)
        g.add(self.bus_p)
        return g

    # ------------------------------------------------------------- timeline panel
    def build_timeline(self):
        g = VGroup()
        for i, name in enumerate(LANES):
            y = lane_y(i)
            bg = Rectangle(width=13.9, height=LANE_H, stroke_width=0,
                           fill_color="#f6f8fa" if i % 2 == 0 else WHITE, fill_opacity=1).move_to([0, y, 0])
            lab = fit(T(name, 11, TEAL if name.startswith("通道") else (ORA if name.endswith("总线") else BLUE), weight=BOLD), 0.85)
            lab.move_to([-6.5, y, 0])
            g.add(bg, lab)
        for w, (t0, t1, title) in enumerate(WINS):
            x0, x1 = tx(w, t0), tx(w, t1)
            fr = Rectangle(width=x1 - x0, height=LANE_H * len(LANES), stroke_color="#d0d7de", stroke_width=1).move_to(
                [(x0 + x1) / 2, LANE_TOP - LANE_H * len(LANES) / 2, 0])
            lt = fit(T(title, 10.5, BRN, weight=BOLD), TL_W - 0.05).move_to([(x0 + x1) / 2, LANE_TOP + 0.14, 0])
            a0 = T(f"{t0:g} ms", 8.5, MUTED).next_to(fr, DOWN, buff=0.02).align_to(fr, LEFT)
            a1 = T(f"{t1:g} ms", 8.5, MUTED).next_to(fr, DOWN, buff=0.02).align_to(fr, RIGHT)
            # microframe ticks (125 µs)
            n = int(round((t1 - t0) / 0.125))
            ticks = VGroup(*[Line([tx(w, t0 + k * 0.125), LANE_TOP, 0],
                                  [tx(w, t0 + k * 0.125), LANE_TOP - LANE_H * len(LANES), 0],
                                  stroke_color="#d0d7de", stroke_width=0.6) for k in range(1, n)])
            g.add(ticks, fr, lt, a0, a1)
        self.cursor = Line([tx(0, 0), LANE_TOP, 0], [tx(0, 0), LANE_TOP - LANE_H * len(LANES), 0],
                           stroke_color=RED, stroke_width=2.5, stroke_opacity=0.7)
        return g

    def at(self, t, run=0.35):
        x = tx(self.w, t)
        self.play(self.cursor.animate.set_x(x), run_time=run)

    def tbar(self, lane, t0, t1, kind, label=None, lab_dir=RIGHT):
        li = LANES.index(lane)
        col, bg = KIND[kind]
        x0, x1 = tx(self.w, t0), tx(self.w, t1)
        wdt = max(0.05, x1 - x0)
        r = Rectangle(width=wdt, height=LANE_H * 0.58, stroke_color=col, stroke_width=1.4, fill_color=bg,
                      fill_opacity=1).move_to([x0 + wdt / 2, lane_y(li), 0])
        g = VGroup(r)
        if label:
            t = fit(T(label, 8.5, col), 1.6, 0.16)
            if t.width + 0.06 < wdt:
                t.move_to(r)
            else:
                t.next_to(r, lab_dir, buff=0.03)
            g.add(t)
        return g

    def show_bars(self, *bars, run=0.5):
        self.play(*[GrowFromEdge(b, LEFT) for b in bars], run_time=run)
        self.tl_items.add(*bars)

    # ------------------------------------------------------------- structure actions
    def cpu_set(self, i, text, kind="idle"):
        col, bg = KIND[kind]
        return self.set_row(self.cpu[i], text, MUTED if kind == "idle" else col, bg)

    def chip_new(self, key, text, q, slot=0):
        c = VGroup(rbox(2.3, 0.22, BRN if q != "dly" else RED, WHITE, 1.4, 0.05),
                   fit(M(text, 10, BRN if q != "dly" else RED, weight=BOLD), 2.2, 0.17))
        c[1].move_to(c[0])
        self.chips[key] = c
        return c

    def slot(self, q, key):
        n = sum(1 for k, v in self.chips.items() if k != key and getattr(v, "q", None) == q)
        return self.q[q][0].get_bottom() + UP * (0.16 + 0.27 * n)

    def put(self, key, text, q, src, color=BRN, label="queue_work", run=0.7):
        c = self.chip_new(key, text, q)
        dst = self.slot(q, key)
        c.move_to(src).scale(0.6)
        c.q = q
        self.add(c)
        lab = fit(T(label, 10, color, weight=BOLD), 2.0).next_to(c, UP, buff=0.04)
        self.play(c.animate.scale(1 / 0.6).move_to(dst), FadeIn(lab), run_time=run)
        self.play(FadeOut(lab), run_time=0.2)

    def move_chip(self, key, q, label, color=RED):
        c = self.chips[key]
        dst = self.slot(q, key)
        lab = fit(T(label, 10, color, weight=BOLD), 2.4).next_to(c, DOWN, buff=0.04)
        self.play(FadeIn(lab), run_time=0.2)
        self.play(c.animate.move_to(dst), lab.animate.next_to(dst, DOWN, buff=0.04), run_time=0.8)
        c.q = q
        self.play(FadeOut(lab), run_time=0.2)

    def take(self, key, cpu, text, kind="kw", bar=None):
        c = self.chips.pop(key)
        anims = [c.animate.move_to(self.cpu[cpu].get_center()).scale(0.5).set_opacity(0)]
        self.play(*anims, run_time=0.6)
        self.remove(c)
        extra = [GrowFromEdge(bar, LEFT)] if bar is not None else []
        if bar is not None:
            self.tl_items.add(bar)
        self.play(*self.cpu_set(cpu, text, kind), *extra, run_time=0.45)

    def write_regs(self, cpu, ch, writes, label="写寄存器", run=1.4):
        """CPU -> channel registers (AHB slave).  writes: list of (panel_ch, key, text)."""
        self.fly(self.cpu[cpu].get_right(), self.chp[ch][0].get_left() + RIGHT * 0.1 + DOWN * 0.2, BLUE, label, 0.5)
        # (a rect .animate inside AnimationGroup/LaggedStart blanks the text in manim 0.20:
        #  only the text transforms are lagged, the fills are plain parallel animations)
        texts = [self.set_row(self.reg[pc][k], t, BLUE)[0] for pc, k, t in writes]
        fills = [self.reg[pc][k][0].animate.set_fill(BLUE_BG) for pc, k, _ in writes]
        self.play(LaggedStart(*texts, lag_ratio=0.35), *fills, run_time=run)
        self.play(*[r[0].animate.set_fill(WHITE) for r in [self.reg[pc][k] for pc, k, _ in writes]], run_time=0.2)

    def ch_run(self, ch, on=True):
        p = self.chp[ch][0]
        return p.animate.set_stroke(TEAL if on else (TEAL if ch else PUR), width=6 if on else 2)

    def bus_set(self, k, text, color=ORA):
        return self.set_row(self.bus[k], text, color, ORA_BG if color == ORA else WHITE)

    def irq_hit(self, ch, text):
        self.fly(self.chp[ch][0].get_top(), [self.chp[ch][0].get_x(), self.irq.get_y(), 0], RED, "IRQ 9", 0.45)
        nt = T(text, 12, RED, weight=BOLD).move_to(self.irq)
        fit(nt, 13.5)
        self.play(self.irq.animate.set_fill("#ffc9c9"), Transform(self.irq_t, nt), run_time=0.35)

    def irq_done(self):
        nt = fit(T(IRQ_IDLE, 12, RED, weight=BOLD), 13.5).move_to(self.irq)
        self.play(self.irq.animate.set_fill(RED_BG), Transform(self.irq_t, nt), run_time=0.25)

    # ------------------------------------------------------------- composite: one split cycle on channel 6
    def tick(self, t, moves, quiet=False):
        """10 ms timer on cpu0: expired delayed work moves from delayed_head to its target queue."""
        self.at(t)
        b = self.tbar("cpu0", t, t + 0.012, "irq", "tick" if not quiet else None, UP)
        self.play(*self.cpu_set(0, "cpu0 · 时钟中断 tick", "irq"), GrowFromEdge(b, LEFT), run_time=0.4)
        self.tl_items.add(b)
        for key, q in moves:
            self.move_chip(key, q, "到期 → queue_work(target)")
        self.play(*self.cpu_set(0, "cpu0 · 空闲", "idle"), run_time=0.25)

    def split_cycle(self, t, cpu, wq_label, result, fs_text, csplit_text, after_kw_label, quick=False):
        """kworker writes ch6 (SSPLIT) -> ACK -> IRQ busy-waits 2 µframes -> CSPLIT -> result -> IRQ queues work."""
        rt = 0.7 if quick else 1.0
        # 1. kworker on `cpu` runs rx_start: register writes
        self.at(t)
        kb = self.tbar(LANES[cpu], t, t + 0.06, "kw", wq_label)
        self.tl_items.add(kb)
        self.play(GrowFromEdge(kb, LEFT), *self.cpu_set(cpu, f"cpu{cpu} · kworker：{wq_label}", "kw"), run_time=0.4)
        if not quick:
            self.note("dwc2_interrupt_rx_start：halt → 清 HCINT → HCINTMSK → HCSPLT → HCDMA → HCTSIZ → HAINTMSK|=ch6 → HCCHAR|CHENA")
        self.write_regs(cpu, 6, [(6, "HCINT", "HCINT6: 清 0"), (6, "HCSPLT", "HCSPLT6: SSPLIT · port 3"),
                                 (6, "HCDMA", "HCDMA6 → kbd->report"), (6, "HCTSIZ", "HCTSIZ6: 8 B · DATA0"),
                                 (0, "HAINTMSK", "HAINTMSK: ch6 打开"), (6, "HCCHAR", "HCCHAR6: CHENA=1 ▶")],
                        "rx_start", run=1.4 if not quick else 0.9)
        # 2. channel runs, CPU goes to sleep
        self.at(t + 0.065, 0.25)
        cb = self.tbar("通道 6", t + 0.065, t + 0.115, "ch", "SSPLIT", UP)
        bb = self.tbar("高速总线", t + 0.07, t + 0.11, "bus", "SSPLIT→ACK", RIGHT)
        self.tl_items.add(cb, bb)
        self.play(self.ch_run(6), GrowFromEdge(cb, LEFT), GrowFromEdge(bb, LEFT), *self.bus_set("hs", "SSPLIT → ACK"),
                  *self.cpu_set(cpu, f"cpu{cpu} · 写完就走（睡眠/别的活）", "idle"), run_time=0.6 * rt)
        if not quick:
            self.note("写完 CHENA，kworker 放锁返回：通道和 Hub 在总线上跑，CPU 不等结果", wait=0.8)
        # 3. ACK -> channel halts -> IRQ 9 fast path busy-waits
        self.at(t + 0.12, 0.25)
        self.play(*self.set_row(self.reg[6]["HCINT"], "HCINT6: ACK · CHHLTD", RED, RED_BG), self.ch_run(6, False),
                  run_time=0.35 * rt)
        self.irq_hit(6, "IRQ 9 · cpu0：通道 6 停（ACK）→ 屏蔽 ch6 → 忙等 2 微帧（dwc2_wait_frame_delta）→ 写 CSPLIT")
        ib = self.tbar("cpu0", t + 0.12, t + 0.37, "irq", "IRQ 快路径：忙等 2 微帧", UP)
        fb = self.tbar("全速总线", t + 0.15, t + 0.25, "bus", fs_text, RIGHT)
        self.tl_items.add(ib, fb)
        self.play(*self.cpu_set(0, "cpu0 · IRQ 9：忙等 2 微帧", "irq"), *self.set_row(self.reg[0]["HAINTMSK"], "HAINTMSK: ch6 屏蔽", RED),
                  *self.set_row(self.reg[0]["HAINT"], "HAINT: ch6", RED), GrowFromEdge(ib, LEFT), run_time=0.5 * rt)
        self.play(GrowFromEdge(fb, LEFT), *self.bus_set("fs", fs_text), run_time=0.6 * rt)
        if not quick:
            self.note("这 250 µs 里 TT 自己在全速总线上问键盘；cpu0 在中断里空转等微帧，别的 CPU 照常干活", wait=0.8)
        # 4. CPU0 writes CSPLIT from the IRQ
        self.at(t + 0.37, 0.3)
        self.write_regs(0, 6, [(6, "HCSPLT", "HCSPLT6: CSPLIT（compsplt=1）"), (0, "HAINTMSK", "HAINTMSK: ch6 打开"),
                               (6, "HCCHAR", "HCCHAR6: CHENA=1 ▶")], "IRQ 里写 CSPLIT", run=0.8)
        cb2 = self.tbar("通道 6", t + 0.375, t + 0.42, "ch", "CSPLIT", UP)
        bb2 = self.tbar("高速总线", t + 0.38, t + 0.415, "bus", csplit_text, RIGHT)
        self.tl_items.add(cb2, bb2)
        self.play(self.ch_run(6), GrowFromEdge(cb2, LEFT), GrowFromEdge(bb2, LEFT), *self.bus_set("hs", csplit_text),
                  *self.cpu_set(0, "cpu0 · 返回", "idle"), run_time=0.6 * rt)
        self.irq_done()
        # 5. result -> IRQ 9 -> queue work on system_wq
        self.at(t + 0.425, 0.25)
        self.play(*self.set_row(self.reg[6]["HCINT"], f"HCINT6: {result} · CHHLTD", RED, RED_BG), self.ch_run(6, False),
                  run_time=0.35 * rt)
        self.irq_hit(6, f"IRQ 9 · cpu0：通道 6 停（{result}）→ 屏蔽 ch6 → queue_work(system_wq, interrupt_rx[0].work)")
        ib2 = self.tbar("cpu0", t + 0.425, t + 0.45, "irq", "IRQ：queue_work", DOWN)
        self.tl_items.add(ib2)
        self.play(*self.cpu_set(0, "cpu0 · IRQ 9：排工单", "irq"), *self.set_row(self.reg[0]["HAINTMSK"], "HAINTMSK: ch6 屏蔽", RED),
                  GrowFromEdge(ib2, LEFT), run_time=0.4 * rt)
        self.put("rx0", "interrupt_rx[0].work", "sys", self.irq.get_center() + LEFT * 5.6)
        self.play(*self.cpu_set(0, "cpu0 · 空闲", "idle"), *self.set_row(self.reg[0]["HAINT"], "HAINT: —", INK),
                  *self.bus_set("hs", "（空闲）", MUTED), *self.bus_set("fs", "（空闲）", MUTED), run_time=0.3)
        self.irq_done()

    # ================================================================== scenes
    def opening(self):
        t = T("dwc2：CPU 操作队列，寄存器控制通道", 36, INK, weight=BOLD)
        s = T("上半屏：此刻东西在哪（队列 / IRQ 9 / 4 个 CPU / 通道寄存器 / 总线）· 下半屏：同一件事在时间轴上的位置", 16, MUTED)
        s2 = T("两边只在两个点交汇：CPU 写寄存器启动通道（蓝），通道停下发 IRQ 9（红）", 16, BLUE)
        g = VGroup(t, s, s2).arrange(DOWN, buff=0.3)
        self.play(Write(t), run_time=1.2)
        self.play(FadeIn(s), FadeIn(s2))
        self.wait(2.5)
        self.play(FadeOut(g))

    def build(self):
        self.step_title("布局：上面是结构，下面是泳道时间线")
        self.tl_items = VGroup()
        st = self.build_structure()
        tl = self.build_timeline()
        self.play(FadeIn(st), run_time=1.0)
        self.note("第一行：五条工作队列（CPU 线程）；红条：IRQ 9；第三行：CPU、通道 7 / 6 / 0 的寄存器、总线", wait=1.5)
        self.play(FadeIn(tl), FadeIn(self.cursor), run_time=1.0)
        self.note("下面是时间轴：每格 125 µs 一个微帧，四个窗口取自泳道时间线；红竖线是“现在”", wait=1.5)
        # initial state: the two retry works sit on delayed_head
        self.put("rx0r", "interrupt_rx[0].retry_work", "dly", self.q["per"][0].get_center(), RED, "上一轮 NAK → retry(1)", 0.6)
        self.note("起点：上一轮键盘 NAK，interrupt_rx[0].retry_work 挂在 delayed_head 上，1 jiffy（10 ms）后到期", wait=1.2)

    def win1(self):
        self.w = 0
        self.step_title("① 空闲轮询：kworker 写通道 6 → 硬件跑 split → IRQ 9 → 排工单 → 另一个 CPU 处理 NAK")
        self.play(self.cursor.animate.set_x(tx(0, 0)), run_time=0.3)
        self.note("t = 0：cpu0 的 10 ms 时钟扫 delayed_head，到期的 retry_work 被搬进它的 target 队列 dwc2_periodic_wq")
        self.tick(0.0, [("rx0r", "per")])
        self.note("dwc2_periodic_wq 的 kworker 被调度到 cpu3（哪个核空闲就在哪个核），摘下工单执行")
        bar = None
        self.take("rx0r", 3, "cpu3 · kworker：periodic_wq", "kw")
        self.split_cycle(0.02, 3, "periodic_wq：rx_start", "NAK", "TT 发 IN → NAK", "CSPLIT → NAK",
                         "system_wq：NAK → retry(1)")
        self.note("IRQ 只排工单不处理：system_wq 的 kworker 稍后在 cpu2 上被调度执行")
        self.at(0.5)
        kb = self.tbar("cpu2", 0.5, 0.58, "kw", "system_wq：NAK → retry(1)")
        self.take("rx0", 2, "cpu2 · kworker：NAK → retry(1)", "kw", kb)
        self.note("NAK：键盘没按键 → mod_delayed_work(dwc2_periodic_wq, retry_work, 1)：重新挂回 delayed_head")
        self.put("rx0r", "interrupt_rx[0].retry_work", "dly", self.cpu[2].get_center(), RED, "mod_delayed_work(…, 1)")
        self.play(*self.cpu_set(2, "cpu2 · 空闲", "idle"), *self.cpu_set(3, "cpu3 · 空闲", "idle"), run_time=0.3)
        self.at(0.8, 0.4)
        self.note("一圈下来：CPU 只在“写寄存器”和“中断”两处碰通道；其余 9.x ms 通道空闲，CPU 跑别的进程", BLUE, wait=2.0)

    def win2(self):
        self.w = 1
        self.step_title("② 通道 7 问 Hub：同一套路，但高速直连，不用 split")
        self.put("hubr", "dwc2_hub_retry_work", "dly", self.q["hub"][0].get_center(), RED, "上一轮 retry(26)", 0.5)
        self.note("Hub 状态端点 bInterval 256 ms → 26 jiffy；dwc2_hub_retry_work 也挂在 delayed_head 上")
        self.play(self.cursor.animate.set_x(tx(1, 5.0)), run_time=0.4)
        self.tick(5.0, [("hubr", "hub")])
        self.at(5.03)
        kb = self.tbar("cpu1", 5.03, 5.09, "kw", "hub_wq：写通道 7", UP)
        self.take("hubr", 1, "cpu1 · kworker：hub_wq", "kw", kb)
        self.write_regs(1, 7, [(7, "HCINT", "HCINT7: 清 0"), (7, "HCDMA", "HCDMA7 → dwc2_hub_status"),
                               (7, "HCTSIZ", "HCTSIZ7: 1 B · PID"), (0, "HAINTMSK", "HAINTMSK: ch7 打开"),
                               (7, "HCCHAR", "HCCHAR7: CHENA=1 ▶")], "写通道 7", 1.0)
        self.at(5.1, 0.25)
        cb = self.tbar("通道 7", 5.1, 5.19, "ch", "IN", UP)
        bb = self.tbar("高速总线", 5.11, 5.17, "bus", "IN → Hub NAK", RIGHT)
        self.tl_items.add(cb, bb)
        self.play(self.ch_run(7), GrowFromEdge(cb, LEFT), GrowFromEdge(bb, LEFT), *self.bus_set("hs", "IN → Hub NAK"),
                  *self.cpu_set(1, "cpu1 · 写完就走", "idle"), run_time=0.6)
        self.at(5.2, 0.25)
        self.play(*self.set_row(self.reg[7]["HCINT"], "HCINT7: NAK · CHHLTD", RED, RED_BG), self.ch_run(7, False), run_time=0.35)
        self.irq_hit(7, "IRQ 9 · cpu0：通道 7 停（NAK）→ 屏蔽 ch7 → queue_work(dwc2_hub_wq, hub_interrupt_rx.work)")
        ib = self.tbar("cpu0", 5.2, 5.225, "irq", "IRQ：queue_work", UP)
        self.tl_items.add(ib)
        self.play(*self.cpu_set(0, "cpu0 · IRQ 9：排工单", "irq"), *self.set_row(self.reg[0]["HAINTMSK"], "HAINTMSK: ch7 屏蔽", RED),
                  GrowFromEdge(ib, LEFT), run_time=0.4)
        self.put("hubw", "hub_interrupt_rx.work", "hub", self.irq.get_center() + LEFT * 2.8)
        self.play(*self.cpu_set(0, "cpu0 · 空闲", "idle"), *self.bus_set("hs", "（空闲）", MUTED), run_time=0.3)
        self.irq_done()
        self.at(5.3)
        kb2 = self.tbar("cpu1", 5.3, 5.37, "kw", "hub_wq：NAK → retry(26)")
        self.take("hubw", 1, "cpu1 · kworker：NAK → retry(26)", "kw", kb2)
        self.put("hubr", "dwc2_hub_retry_work", "dly", self.cpu[1].get_center(), RED, "mod_delayed_work(…, 26)")
        self.play(*self.cpu_set(1, "cpu1 · 空闲", "idle"), run_time=0.3)
        self.at(5.5, 0.3)
        self.note("没有口变化：Hub NAK，260 ms 后再问。通道 7 和通道 6 各跑各的，共用同一根 IRQ 9", BLUE, wait=1.8)
        self.play(FadeOut(self.chips.pop("hubr")), run_time=0.3)

    def win4(self):
        self.w = 2
        self.step_title("④ 按下 l：CSPLIT 收到 DATA0 → 交还 URB → usbkbd 线程 → 重新提交")
        self.play(self.cursor.animate.set_x(tx(2, 20.0)), run_time=0.4)
        self.note("又过了两圈。这一圈键盘有数据：前半段和 ① 一样（这次快放）")
        self.tick(20.0, [("rx0r", "per")])
        self.take("rx0r", 3, "cpu3 · kworker：periodic_wq", "kw")
        self.split_cycle(20.02, 3, "periodic_wq：rx_start", "XFERCOMPL", "TT 发 IN → DATA0 8 B", "CSPLIT → DATA0",
                         "system_wq：giveback", quick=True)
        self.note("CSPLIT 拿到 DATA0：8 字节已经 DMA 进 kbd->report（不经 CPU），IRQ 9 照样只排工单")
        self.at(20.55)
        kb = self.tbar("cpu2", 20.55, 20.7, "kw", "system_wq：giveback → irq_complete")
        self.take("rx0", 2, "cpu2 · kworker：giveback", "kw", kb)
        self.note("cpu2 被别的进程占着时，scheduler 会把这个 kworker 放到别的空闲核（③）。这里 cpu2 空闲")
        self.note("dwc2_interrupt_urb_work → usb_hcd_giveback_urb → usbkbd_irq_complete：把 kbd->rx_work 排进 usbkbd_wq")
        self.put("kbdrx", "kbd->rx_work", "kbd", self.cpu[2].get_center())
        self.play(*self.cpu_set(2, "cpu2 · 空闲", "idle"), run_time=0.3)
        self.at(20.8)
        kb2 = self.tbar("cpu1", 20.8, 21.0, "kw", "usbkbd_wq：KEY_L · 重新提交")
        self.take("kbdrx", 1, "cpu1 · usbkbd_wq：KEY_L", "kw", kb2)
        self.note("usbkbd_rx_work 解析报告 → 上报 KEY_L → usb_submit_urb 重新提交：直接走 rx_start 写通道 6")
        self.write_regs(1, 6, [(6, "HCSPLT", "HCSPLT6: SSPLIT"), (0, "HAINTMSK", "HAINTMSK: ch6 打开"),
                               (6, "HCCHAR", "HCCHAR6: CHENA=1 ▶")], "重新提交 → rx_start", 0.8)
        self.at(21.0, 0.3)
        cb = self.tbar("通道 6", 21.0, 21.05, "ch", "SSPLIT", UP)
        sb = self.tbar("cpu3", 21.0, 21.3, "other", "sh：read() 拿到 l", DOWN)
        self.tl_items.add(cb, sb)
        self.play(self.ch_run(6), GrowFromEdge(cb, LEFT), GrowFromEdge(sb, LEFT),
                  *self.cpu_set(1, "cpu1 · 空闲", "idle"), *self.cpu_set(3, "cpu3 · sh：read() 拿到 l", "other"), run_time=0.6)
        self.at(21.4, 0.4)
        self.note("通道 6 已经在等下一个按键；同时 cpu3 上的 sh 从 read() 拿到字符 l", BLUE, wait=2.0)
        self.play(self.ch_run(6, False), *self.cpu_set(3, "cpu3 · 空闲", "idle"),
                  *self.set_row(self.reg[6]["HCINT"], "HCINT6: —", INK), run_time=0.3)

    def win5(self):
        self.w = 3
        self.step_title("⑤ 例外：控制传输不开中断，CPU 原地轮询通道 0")
        self.play(self.cursor.animate.set_x(tx(3, 30.0)), run_time=0.4)
        self.note("Hub 口有变化 → dwc2_hub_event_work 排进 dwc2_hub_wq；cpu1 的 kworker 执行 hub_event_worker")
        self.put("hev", "dwc2_hub_event_work", "hub", self.irq.get_center() + LEFT * 2.8)
        self.at(30.0)
        kb = self.tbar("cpu1", 30.0, 30.06, "kw", "hub_event_worker", UP)
        self.take("hev", 1, "cpu1 · hub_event_worker", "kw", kb)
        self.note("GET_STATUS(口 3) 走 control() → channel_xfer(ch0)：写寄存器，然后 for(;;) 读 HCINT0，不睡")
        self.write_regs(1, 0, [(0, "HCTSIZ", "HCTSIZ0: 8 B · SETUP"), (0, "HCCHAR", "HCCHAR0: CHENA=1 ▶")], "SETUP", 0.7)
        stages = [(30.08, 30.13, "SETUP", "SETUP → ACK", "HCINT0: XFERCOMPL"),
                  (30.28, 30.32, "IN→NAK", "IN → NAK", "HCINT0: NAK → udelay(100) 重发"),
                  (30.48, 30.53, "IN→4 B", "IN → DATA 4 B", "HCINT0: XFERCOMPL · 4 B"),
                  (30.7, 30.75, "OUT", "OUT（状态）→ ACK", "HCINT0: XFERCOMPL")]
        sp = self.tbar("cpu1", 30.06, 30.85, "spin", "GET_STATUS：一直读 HCINT0，不睡", DOWN)
        self.tl_items.add(sp)
        self.play(GrowFromEdge(sp, LEFT), *self.cpu_set(1, "cpu1 · 轮询 HCINT0（自旋）", "spin"), run_time=0.6)
        loop = CurvedArrow(self.cpu[1].get_right() + UP * 0.05, self.reg[0]["HCINT"].get_left(), angle=-0.4,
                           color=PUR, stroke_width=3, tip_length=0.14)
        loop2 = CurvedArrow(self.reg[0]["HCINT"].get_left() + DOWN * 0.05, self.cpu[1].get_right() + DOWN * 0.05,
                            angle=-0.4, color=PUR, stroke_width=3, tip_length=0.14)
        self.play(Create(loop), Create(loop2), run_time=0.6)
        for i, (a, b, lab, bus, hc) in enumerate(stages):
            self.at(a, 0.3)
            if i:
                self.write_regs(1, 0, [(0, "HCCHAR", "HCCHAR0: CHENA=1 ▶")], "下一阶段" if i != 2 else "重发", 0.4)
            cb = self.tbar("通道 0", a, b, "ch", lab, RIGHT)
            bb = self.tbar("高速总线", a + 0.005, b - 0.005, "bus", None)
            self.tl_items.add(cb, bb)
            self.play(self.ch_run(0), GrowFromEdge(cb, LEFT), GrowFromEdge(bb, LEFT), *self.bus_set("hs", bus), run_time=0.45)
            self.play(*self.set_row(self.reg[0]["HCINT"], hc, PUR, PUR_BG), self.ch_run(0, False),
                      Indicate(loop, color=PUR), run_time=0.5)
            if i == 0:
                self.note("同一时间通道 6 的 split 周期照常进行：cpu3 写通道 6，IRQ 9 打在 cpu0，和 cpu1 的轮询互不相干")
                kb3 = self.tbar("cpu3", 30.02, 30.07, "kw", None)
                c6 = self.tbar("通道 6", 30.08, 30.13, "ch", None)
                i6 = self.tbar("cpu0", 30.13, 30.38, "irq", "IRQ 快路径", UP)
                c62 = self.tbar("通道 6", 30.38, 30.42, "ch", None)
                i62 = self.tbar("cpu0", 30.43, 30.455, "irq", None)
                k2 = self.tbar("cpu2", 30.55, 30.62, "kw", "retry(1)", UP)
                self.show_bars(kb3, c6, i6, c62, i62, k2, run=1.0)
            if i == 1:
                self.note("NAK：Hub 还没准备好 → channel_xfer 里 udelay(100) 后重发，仍在 cpu1 上空转")
        self.at(30.85, 0.3)
        self.play(FadeOut(loop), FadeOut(loop2), *self.set_row(self.reg[0]["HCINT"], "HCINT0: —（不开中断）", INK),
                  *self.bus_set("hs", "（空闲）", MUTED), run_time=0.4)
        rb = self.tbar("cpu1", 30.85, 30.95, "kw", None)
        self.show_bars(rb, run=0.3)
        self.play(*self.cpu_set(1, "cpu1 · hub_event：口 3 已连接", "kw"), run_time=0.3)
        self.at(31.0, 0.3)
        self.note("HAINTMSK 从不给通道 0 开位：没有 IRQ、没有工单，cpu1 自己从头等到尾（紫色）", PUR, wait=2.0)
        self.play(*self.cpu_set(1, "cpu1 · 空闲", "idle"), run_time=0.3)

    def ending(self):
        self.step_title("总结：CPU 和通道各走各的拍子，只在两处交汇")
        lines = [("蓝 · 写寄存器：kworker（或 IRQ 里的快路径）写完 HCCHAR|CHENA 就走，不等结果", BLUE),
                 ("红 · IRQ 9：通道停下才打断 cpu0；顶半部屏蔽该通道、排工单，ACK 时就地写 CSPLIT", RED),
                 ("棕 · 工单：从 IRQ 或时钟进队列，由 scheduler 挑一个空闲 CPU 上的 kworker 执行", BRN),
                 ("紫 · 例外：控制传输（通道 0）不开中断，CPU 在 channel_xfer 里一直读 HCINT0", PUR)]
        g = VGroup(*[fit(T(s, 17, c, weight=BOLD), 13) for s, c in lines]).arrange(DOWN, buff=0.22, aligned_edge=LEFT)
        bg = rbox(g.width + 0.5, g.height + 0.4, MUTED, WHITE, 2).move_to(g)
        grp = VGroup(bg, g).move_to([0, 0.4, 0])
        self.play(FadeIn(bg), run_time=0.3)
        for m in g:
            self.play(FadeIn(m, shift=RIGHT * 0.2), run_time=0.5)
        self.note("每 10 ms：通道被硬件占用约 0.1 ms，CPU 花在 USB 上约 0.19 ms ≈ 单核 2%（估算）", wait=3.0)
        self.play(*[FadeOut(m) for m in self.mobjects], run_time=0.8)
