"""xv6-aarch64 rpi3 SDIO Wi-Fi: the problems met on a 3B+ and their fixes,
animated in the style of tools/sdio_cmd_anim/sdio_cmd_anim.py.  Numbers are
from real WIFI_TRACE=1 logs (doc/readme/rpi3/sdio-fixes.md).

Scenes:
  SpuriousOld   card interrupt with IRPT_MASK always on: the detector keeps
                its state, every IRPT_EN re-enable fires again (269 in 2.4 s)
  SpuriousFix   7e999b7: detection and signal toggled together (SDHCI spec)
  BusyPoll      587db88: DHCP busy-poll ran NAPI 28209 times in 0.6 s
  TailVerify    d732a44: firmware tail read-back from an odd address
  BlockMode     the 64 B limit: byte mode vs FBR block size + block mode
  NapiModes     NAPI interrupt mode <-> polling mode, budget 16, missed

Render (macOS fonts):
  ANIM_CJK="Hiragino Sans GB" ANIM_MONO=Menlo \
    manim -qm sdio_fix_anim.py SpuriousOld SpuriousFix BusyPoll TailVerify BlockMode NapiModes
Videos go to media/ (not committed).
"""
import os
from manim import *

CJK = os.environ.get("ANIM_CJK", "WenQuanYi Zen Hei")
MONO = os.environ.get("ANIM_MONO", "DejaVu Sans Mono")
config.background_color = WHITE

INK = "#222222"; SUB = "#666666"
BLU = "#2f6fb8"; GRN = "#2e9e4f"; RED_ = "#c0392b"; ORG = "#d35400"
PUR = "#7048b6"; GLD = "#b7860b"; GRY = "#9aa3ad"
LBLU = "#e8f1fb"; LRED = "#f6d5d0"; LGRN = "#e3f4e6"; LGRY = "#eef0f3"; LYEL = "#fff4c7"


def T(s, size=24, color=INK, mono=False, weight=NORMAL, **kw):
    return Text(s, font=MONO if mono else CJK, font_size=size, color=color, weight=weight, **kw)


def title(s, sub=None):
    t = T(s, 32, INK, weight=BOLD).to_edge(UP, buff=0.25).to_edge(LEFT, buff=0.35)
    if sub is None:
        return t
    st = T(sub, 17, SUB).next_to(t, DOWN, aligned_edge=LEFT, buff=0.12)
    return VGroup(t, st)


def box(w, h, stroke=BLU, fill=WHITE, r=0.1, sw=2.5):
    return RoundedRectangle(corner_radius=r, width=w, height=h, stroke_color=stroke,
                            stroke_width=sw, fill_color=fill, fill_opacity=1)


def labeled(w, h, head, sub=None, stroke=BLU, fill=LBLU, hs=22, ss=15, mono=True):
    b = box(w, h, stroke, fill)
    ht = T(head, hs, INK, mono=mono, weight=BOLD)
    if sub:
        st = T(sub, ss, SUB, mono=mono)
        g = VGroup(ht, st).arrange(DOWN, buff=0.1).move_to(b)
    else:
        g = VGroup(ht).move_to(b)
    for m in g:
        if m.width > w - 0.25:
            m.scale_to_fit_width(w - 0.25)
    return VGroup(b, g)


def pkt(s, color, size=16, txt=WHITE):
    t = T(s, size, txt, mono=True, weight=BOLD)
    r = RoundedRectangle(corner_radius=0.06, width=t.width + 0.24, height=t.height + 0.16,
                         fill_color=color, fill_opacity=1, stroke_width=0)
    t.move_to(r)
    return VGroup(r, t)


class Base(Scene):
    cap = None

    def say(self, s, color=INK, size=21, wait=0.3):
        self.next_section(s[:100])
        new = T(s, size, color).to_edge(DOWN, buff=0.3)
        if new.width > 13.4:
            new.scale_to_fit_width(13.4)
        if self.cap is None:
            self.play(FadeIn(new, shift=UP * 0.15), run_time=0.5)
        else:
            self.play(FadeOut(self.cap), FadeIn(new, shift=UP * 0.15), run_time=0.5)
        self.cap = new
        self.wait(wait)

    def flash(self, mob, color=RED_):
        self.play(Indicate(mob, color=color, scale_factor=1.06), run_time=0.6)


# --------------------------------------------------------------------- IRQ
class IrqStage(Base):
    """Software stack | Arasan registers + detector | wires | BCM43455."""

    def build(self, ttl, sub):
        self.add(title(ttl, sub))
        # software stack
        self.sw_net = labeled(3.5, 0.85, "net_rx_dev(wlan0)", "按以太类型分发").move_to([-5.0, 1.55, 0])
        self.sw_napi = labeled(3.5, 0.85, "brcmf_napi_poll", "brcmf0_wq · CMD52/CMD53",
                               stroke=RED_, fill=LBLU).move_to([-5.0, 0.4, 0])
        self.sw_irq = labeled(3.5, 0.85, "arasan_sdio_irq", "IRQ 62 顶半部",
                              stroke=RED_, fill=LRED).move_to([-5.0, -0.75, 0])
        self.add(self.sw_net, self.sw_napi, self.sw_irq)
        # Arasan + wires
        self.ar = labeled(2.3, 1.25, "Arasan", "0x3f300000", fill=LBLU, mono=False,
                          hs=24).move_to([-5.0, -2.25, 0])
        self.add(self.ar)
        self.wires = {}
        names = ["CLK", "CMD", "DAT0", "DAT1", "DAT2", "DAT3"]
        for i, n in enumerate(names):
            y = -1.6 - i * 0.27
            ln = Line([-3.75, y, 0], [3.4, y, 0], color=BLU, stroke_width=4)
            if n == "CLK":
                ln = DashedLine([-3.75, y, 0], [3.4, y, 0], color=BLU, stroke_width=3)
            lab = T(n, 13, INK, mono=True, weight=BOLD).next_to(ln.get_start(), UR, buff=0.02)
            self.wires[n] = ln
            self.add(ln, lab)
        # registers
        self.regs = {}
        rows = [("IRPT_MASK[8]", "检测", 1), ("IRPT_EN[8]", "发 IRQ", 1), ("INTERRUPT.CARD_INT", "状态", 0)]
        for i, (n, d, v) in enumerate(rows):
            y = 1.55 - i * 0.62
            nm = T(n, 16, INK, mono=True, weight=BOLD).move_to([-1.35, y, 0]).align_to([-2.85, 0, 0], LEFT)
            ds = T(d, 14, SUB).next_to(nm, RIGHT, buff=0.12)
            vb = box(0.55, 0.42, GRY, WHITE, r=0.06, sw=2).move_to([1.2, y, 0])
            vt = T(str(v), 20, INK, mono=True, weight=BOLD).move_to(vb)
            self.regs[n] = (vb, vt)
            self.add(nm, ds, vb, vt)
        self.add(T("Arasan 寄存器（bit 8 = CARD_INT）", 14, BLU).move_to([-1.3, 2.15, 0]))
        # detector
        self.det = labeled(2.0, 0.8, "卡中断检测", "采样 DAT1", stroke=ORG, fill=LYEL, hs=17, ss=13,
                           mono=False).move_to([0.7, -0.75, 0])
        self.det_dot = Dot(self.det.get_corner(UR) + DL * 0.2, radius=0.11, color=GRY)
        self.add(self.det, self.det_dot,
                 Arrow([0.7, -1.6 - 3 * 0.27 + 0.02, 0], self.det.get_bottom(), buff=0.05, color=ORG,
                       stroke_width=3, max_tip_length_to_length_ratio=0.15),
                 Arrow(self.det.get_top(), [1.2, 1.55 - 2 * 0.62 - 0.22, 0], buff=0.05, color=ORG,
                       stroke_width=3, max_tip_length_to_length_ratio=0.15))
        # chip
        chip = box(3.4, 5.6, GRN, WHITE, sw=3).move_to([5.25, -0.35, 0])
        self.add(chip, T("BCM43455", 22, INK, weight=BOLD).next_to(chip.get_top(), DOWN, buff=0.15))
        self.cr4 = labeled(3.0, 0.95, "CR4 固件", "802.11 ↔ 以太网", stroke=GRN, fill=LGRN, mono=False).move_to([5.25, 1.35, 0])
        self.core = labeled(3.0, 1.05, "SDIO core", "INTSTATUS bit6\nCCCR 0x05 bit1", stroke=RED_, fill=LRED,
                            mono=False, ss=13).move_to([5.25, 0.05, 0])
        self.fifo = labeled(3.0, 0.95, "F2 FIFO", "SDPCM 帧", stroke=GRN, fill=LGRN, mono=False).move_to([5.25, -1.3, 0])
        self.add(self.cr4, self.core, self.fifo)
        ap = labeled(1.3, 0.6, "AP", stroke=GRY, fill=LGRY, mono=False, hs=20).move_to([3.0, 2.7, 0])
        self.ant = Line([5.25, 2.35, 0], [5.25, 2.75, 0], color=INK, stroke_width=3)
        self.add(ap, self.ant)
        self.ap = ap
        self.counter_v = 0
        self.counter = VGroup(T("伪中断", 18, RED_, weight=BOLD),
                              T("0", 26, RED_, mono=True, weight=BOLD)).arrange(RIGHT, buff=0.2).move_to([1.2, 2.15, 0]).align_to([0.6, 0, 0], LEFT)
        self.add(self.counter)

    def setreg(self, name, v, color=None, run_time=0.4):
        vb, vt = self.regs[name]
        nt = T(str(v), 20, color or (RED_ if v else INK), mono=True, weight=BOLD).move_to(vb)
        self.play(Transform(vt, nt), vb.animate.set_stroke(color or (RED_ if v else GRY)), run_time=run_time)

    def dat1(self, low):
        self.play(self.wires["DAT1"].animate.set_color(RED_ if low else BLU), run_time=0.35)

    def detector(self, state):
        col = {"armed": GRY, "hit": RED_, "off": "#dddddd"}[state]
        anims = [self.det_dot.animate.set_color(col)]
        anims.append(self.det[0].animate.set_fill(LGRY if state == "off" else LYEL))
        self.play(*anims, run_time=0.35)

    def bump(self, n=1, run_time=0.25):
        self.counter_v += n
        nt = T(str(self.counter_v), 26, RED_, mono=True, weight=BOLD).next_to(self.counter[0], RIGHT, buff=0.2)
        self.play(Transform(self.counter[1], nt), run_time=run_time)

    def frame_arrives(self):
        p = pkt("帧", GRN, 15).move_to(self.ap)
        self.play(p.animate.move_to(self.ant.get_end()), run_time=0.4)
        self.play(p.animate.move_to(self.fifo), run_time=0.5)
        self.play(Indicate(self.core, color=RED_, scale_factor=1.04), run_time=0.5)
        return p

    def irq_path(self):
        a = Arrow(self.regs["INTERRUPT.CARD_INT"][0].get_left(), self.sw_irq.get_right(), buff=0.1,
                  color=RED_, stroke_width=4, max_tip_length_to_length_ratio=0.1)
        self.play(GrowArrow(a), Indicate(self.sw_irq, color=RED_, scale_factor=1.04), run_time=0.5)
        return a

    def bus_op(self, label, color=PUR, back=None):
        s = pkt(label, color, 13).move_to([-2.6, -1.25, 0])
        self.play(FadeIn(s), run_time=0.2)
        self.play(s.animate.move_to([3.0, -1.25, 0]), run_time=0.5)
        if back:
            r = pkt(back, color, 13).move_to([3.0, -1.25, 0])
            self.play(FadeOut(s), FadeIn(r), run_time=0.15)
            self.play(r.animate.move_to([-2.6, -1.25, 0]), run_time=0.45)
            self.play(FadeOut(r), run_time=0.15)
        else:
            self.play(FadeOut(s), run_time=0.15)


class SpuriousOld(IrqStage):
    def construct(self):
        self.build("伪中断：以前只开关 IRPT_EN",
                   "IRPT_MASK 一直是 1 → 检测电路从不重启；3B+ 实板：sup_wpa 之后 2.4 s 里 269 次")
        self.say("SDHCI 卡中断有两个开关：IRPT_MASK[8] 管「检测」，IRPT_EN[8] 管「发 IRQ」")
        self.say("一帧到达：固件把帧放进 F2 FIFO，SDIO core 置 INTSTATUS bit6，卡拉低 DAT1")
        p = self.frame_arrives()
        self.dat1(True)
        self.detector("hit")
        self.setreg("INTERRUPT.CARD_INT", 1)
        self.say("顶半部：IRPT_EN=0 屏蔽，INTERRUPT 写 1 清，napi_schedule()", RED_)
        a = self.irq_path()
        self.setreg("IRPT_EN[8]", 0, INK)
        self.setreg("INTERRUPT.CARD_INT", 0)
        self.play(FadeOut(a), run_time=0.2)
        self.say("NAPI：CMD52 读 CCCR 0x05 → bit1=1，确实有中断")
        self.play(Indicate(self.sw_napi, color=RED_, scale_factor=1.04), run_time=0.5)
        self.bus_op("CMD52 CCCR 0x05", PUR, "R5 = 02")
        self.say("F1 读 INTSTATUS 并写 1 清 → 卡松开 DAT1；F2 读出帧交给 net_rx_dev")
        self.bus_op("CMD53 F1 INTSTATUS", GLD, "0x40")
        self.dat1(False)
        self.play(p.animate.move_to([3.0, -1.25, 0]), run_time=0.3)
        self.play(p.animate.move_to(self.sw_net), run_time=0.7)
        self.play(FadeOut(p), run_time=0.2)
        self.say("问题：IRPT_MASK 一直开着，检测电路内部还记着这次（以及我们自己 CMD53 时 DAT1 的翻转）", ORG)
        self.play(Indicate(self.det, color=ORG, scale_factor=1.06), run_time=0.7)
        self.say("NAPI 结束：INTERRUPT 写 1 清 → 打开 IRPT_EN → 检测电路立刻又把 CARD_INT 置 1", RED_)
        self.setreg("IRPT_EN[8]", 1, INK)
        self.setreg("INTERRUPT.CARD_INT", 1)
        for k in range(8):
            a = self.irq_path()
            self.setreg("IRPT_EN[8]", 0, INK, run_time=0.2)
            self.setreg("INTERRUPT.CARD_INT", 0, run_time=0.2)
            self.play(FadeOut(a), run_time=0.1)
            if k == 0:
                self.say("又一次 IRQ → NAPI → CMD52 读 CCCR 0x05 = 0：卡里根本没有中断 → 伪中断", RED_)
                self.bus_op("CMD52 CCCR 0x05", PUR, "R5 = 00")
            else:
                self.bus_op("CMD52 CCCR 0x05", PUR, "R5 = 00") if k < 2 else None
            self.bump()
            self.setreg("IRPT_EN[8]", 1, INK, run_time=0.2)
            self.setreg("INTERRUPT.CARD_INT", 1, run_time=0.2)
        self.say("连续 8 次 → 兜底：IRPT_EN 关 1 个 tick（10 ms），真帧也要跟着等", ORG)
        self.setreg("IRPT_EN[8]", 0, INK)
        self.wait(0.8)
        self.say("实板 2.4 s：269 次伪中断、延后 32 次；每行 trace 占串口 7.5 ms，看起来像 8 ms 一次", RED_)
        nt = T("269", 26, RED_, mono=True, weight=BOLD).next_to(self.counter[0], RIGHT, buff=0.2)
        self.play(Transform(self.counter[1], nt), run_time=1.2)
        self.wait(2.5)


class SpuriousFix(IrqStage):
    def construct(self):
        self.build("修复（7e999b7）：检测和信号一起开关",
                   "SDHCI 规范：处理卡中断前清 Card Interrupt Status Enable，处理完再置上——检测随之重启")
        self.say("同样一帧到达，卡拉低 DAT1，检测电路置 CARD_INT")
        p = self.frame_arrives()
        self.dat1(True)
        self.detector("hit")
        self.setreg("INTERRUPT.CARD_INT", 1)
        self.say("arasan_card_irq_off()：IRPT_EN=0、IRPT_MASK=0（检测停掉）、清状态", GRN)
        a = self.irq_path()
        self.setreg("IRPT_EN[8]", 0, INK)
        self.setreg("IRPT_MASK[8]", 0, INK)
        self.detector("off")
        self.setreg("INTERRUPT.CARD_INT", 0)
        self.play(FadeOut(a), run_time=0.2)
        self.say("NAPI 照常：CCCR → INTSTATUS 写 1 清 → 读 F2；检测关着，CMD53 翻转 DAT1 也不会被记下")
        self.bus_op("CMD52 CCCR 0x05", PUR, "R5 = 02")
        self.bus_op("CMD53 F1 INTSTATUS", GLD, "0x40")
        self.dat1(False)
        self.bus_op("CMD53 F2 读帧", GRN)
        self.play(p.animate.move_to(self.sw_net), run_time=0.7)
        self.play(FadeOut(p), run_time=0.2)
        self.say("arasan_card_irq_on()：先清状态 → 再开 IRPT_MASK（检测从头开始）→ 再开 IRPT_EN", GRN)
        self.setreg("INTERRUPT.CARD_INT", 0)
        self.setreg("IRPT_MASK[8]", 1, INK)
        self.detector("armed")
        self.setreg("IRPT_EN[8]", 1, INK)
        self.say("DAT1 是高的，检测电路是新的 → CARD_INT 保持 0，不再有伪中断", GRN)
        self.wait(1.2)
        self.say("下一帧来时才真的拉低 DAT1 → 一次 IRQ，读到一帧（实板：每个 IRQ 都有帧）", GRN)
        p = self.frame_arrives()
        self.dat1(True)
        self.detector("hit")
        self.setreg("INTERRUPT.CARD_INT", 1)
        a = self.irq_path()
        self.play(FadeOut(a), FadeOut(p), run_time=0.3)
        self.say("另外：每条命令前清状态改成 ~CARD_INT，不再顺手抹掉刚锁存的真中断", GRN)
        self.wait(0.8)
        self.say("实板对比：伪中断 269 → 0；到 wifi: associated 的 IRQ 300+ → 35；关联时间不变", GRN)
        self.wait(3)


# ---------------------------------------------------------------- BusyPoll
class BusyPoll(Base):
    def construct(self):
        self.add(title("DHCP 忙轮询（587db88）",
                       "net.c 等回复时循环调用 netdev_poll_all()；poll 钩子每次都调度 NAPI，每次一条 CMD52"))
        dhcp = labeled(3.6, 0.85, "net_dhcp_dev()", "等 OFFER / ACK", stroke=PUR, fill=LBLU).move_to([-4.2, 1.5, 0])
        poll = labeled(3.6, 0.85, "netdev_poll_all()", "net.c:871", stroke=PUR, fill=LBLU).move_to([-4.2, 0.2, 0])
        hook = labeled(3.6, 0.85, "brcmfmac_poll_device", "brcmfmac.c:1690", stroke=RED_, fill=LRED).move_to([-4.2, -1.1, 0])
        napi = labeled(3.6, 0.85, "brcmf_napi_poll", "CMD52 CCCR 0x05", stroke=RED_, fill=LBLU).move_to([-4.2, -2.4, 0])
        self.add(dhcp, poll, hook, napi)
        for a, b in ((dhcp, poll), (poll, hook), (hook, napi)):
            self.add(Arrow(a.get_bottom(), b.get_top(), buff=0.05, color=INK, stroke_width=3,
                           max_tip_length_to_length_ratio=0.25))
        loop = CurvedArrow(napi.get_left() + LEFT * 0.05, dhcp.get_left() + LEFT * 0.05, angle=-PI / 3,
                           color=PUR, stroke_width=3)
        self.add(loop)
        chip = labeled(2.8, 1.4, "BCM43455", "CCCR 0x05 = 0", stroke=GRN, fill=LGRN, mono=False).move_to([4.6, -2.4, 0])
        self.add(chip)
        bus = Line([-2.3, -2.4, 0], [3.2, -2.4, 0], color=BLU, stroke_width=5)
        self.add(bus, T("SDIO 总线（50 MHz）", 15, BLU).next_to(bus, UP, buff=0.08))
        cnt_l = T("NAPI 空跑", 20, RED_, weight=BOLD).move_to([1.2, 1.6, 0])
        tv = ValueTracker(0)
        cnt = always_redraw(lambda: T(f"{int(tv.get_value())}", 40, RED_, mono=True, weight=BOLD)
                            .next_to(cnt_l, DOWN, buff=0.2))
        clock = ValueTracker(16.08)
        tlab = always_redraw(lambda: T(f"t = {clock.get_value():.2f} s", 18, SUB, mono=True)
                             .next_to(cnt, DOWN, buff=0.2))
        self.add(cnt_l, cnt, tlab)
        self.cap = None
        self.say("修改前：每圈都调度 NAPI → 一条 CMD52 → 读到 0 → 回去再轮询", RED_)
        for k in range(4):
            dot = Dot(color=PUR).move_to(dhcp.get_left())
            self.play(MoveAlongPath(dot, Line(dhcp.get_center(), napi.get_center())), run_time=0.5)
            s = pkt("CMD52", PUR, 13).move_to(bus.get_start())
            self.play(s.animate.move_to(bus.get_end()), run_time=0.35)
            self.play(FadeOut(s), FadeOut(dot), tv.animate.set_value(k + 1), run_time=0.15)
        self.say("实板 16.08 → 16.72 s：只有 1 个 IRQ，NAPI 空跑 28209 次（约 4.4 万次/秒）", RED_)
        self.play(tv.animate.set_value(28209), clock.animate.set_value(16.72), run_time=3, rate_func=linear)
        self.wait(1.5)
        self.say("修改：poll 钩子先看 arasan_sdio_irq_pending()，没有挂起中断就直接返回", GRN)
        gate = labeled(3.0, 0.7, "irq_pending() ?", None, stroke=GRN, fill=LGRN, hs=17).move_to([-0.6, -1.1, 0])
        self.play(FadeIn(gate), run_time=0.5)
        self.play(tv.animate.set_value(0), clock.animate.set_value(16.08), run_time=0.6)
        for k in range(3):
            dot = Dot(color=GRN).move_to(dhcp.get_center())
            self.play(MoveAlongPath(dot, Line(dhcp.get_center(), hook.get_center())), run_time=0.4)
            self.play(dot.animate.move_to(gate), run_time=0.25)
            x = T("否 → 返回", 16, GRN).next_to(gate, UP, buff=0.08)
            self.play(FadeIn(x), FadeOut(dot), run_time=0.25)
            self.play(FadeOut(x), run_time=0.15)
        self.say("帧到达 → DAT1 中断 → irq_pending=1 → 才调度 NAPI，一次读到帧", GRN)
        s = pkt("DAT1 中断", RED_, 13).move_to(bus.get_end())
        self.play(s.animate.move_to(gate), run_time=0.6)
        self.play(FadeOut(s), Indicate(napi, color=GRN), run_time=0.6)
        self.say("DHCP 回复本来就靠中断送进来，所以不受影响（实板待验证 spurious-before≈0）", GRN)
        self.wait(3)


# -------------------------------------------------------------- TailVerify
class TailVerify(Base):
    def construct(self):
        self.add(title("固件末尾校验误报（d732a44）",
                       "brcmfmac: firmware tail verify failed at 94bdd → 固件加载被判失败，wlan0 没建起来"))
        base = 0x94bd4
        cells = VGroup()
        for i in range(19):
            a = base + i * 4
            inimg = a + 4 <= 0x94c1d
            part = a < 0x94c1d < a + 4
            fill = LGRN if inimg else (LYEL if part else LGRY)
            r = Rectangle(width=0.66, height=0.6, fill_color=fill, fill_opacity=1, stroke_color=GRY, stroke_width=1.5)
            r.move_to([-6.1 + i * 0.68, 1.2, 0])
            lab = T(f"{a & 0xfff:03x}", 12, SUB, mono=True).next_to(r, DOWN, buff=0.06)
            cells.add(VGroup(r, lab))
        self.add(T("TCM 里的 32 位字（地址低 12 位）", 16, BLU).move_to([-3.2, 1.85, 0]), cells)
        leg = T("绿：4 字节都在镜像内   黄：最后 1 字节 0x94c1c   灰：镜像之后；镜像 609309 = 0x94c1d 字节", 14, SUB)
        self.add(leg.move_to([0, 0.45, 0]))
        self.cap = None
        self.say("backplane CMD53 带 ACCESS_2_4B 标志：芯片按 32 位字读写，地址低 2 位被忽略")

        def xat(addr):
            return -6.1 - 0.33 + (addr - base) / 4 * 0.68

        self.say("以前：最后 64 B 从 0x94bdd 开始读（609309 − 64），起点是奇数", RED_)
        want = Rectangle(width=(0x94c1d - 0x94bdd) / 4 * 0.68, height=0.32, fill_color=LRED, fill_opacity=1,
                         stroke_color=RED_, stroke_width=2).move_to([0, -0.3, 0]).align_to([xat(0x94bdd), 0, 0], LEFT)
        want_l = T("想读：0x94bdd..0x94c1c", 14, RED_).next_to(want, DOWN, buff=0.05)
        self.play(FadeIn(want), FadeIn(want_l), run_time=0.7)
        got = Rectangle(width=16 * 0.68, height=0.32, fill_color=LYEL, fill_opacity=1,
                        stroke_color=ORG, stroke_width=2).move_to([0, -1.2, 0]).align_to([xat(0x94bdc), 0, 0], LEFT)
        self.play(FadeIn(got), FadeIn(T("芯片实际给的：从 0x94bdc 起的整字", 14, ORG).next_to(got, DOWN, buff=0.05)), run_time=0.7)
        self.say("读回的字节和缓冲区错开 1 字节 → memcmp 必然不等 → “加载失败”", RED_)
        bytes_ok = VGroup(*[T(b, 16, INK, mono=True) for b in ["3d", "a1", "07", "5c", "e2", "90"]]).arrange(RIGHT, buff=0.25)
        bytes_got = VGroup(*[T(b, 16, RED_, mono=True) for b in ["xx", "3d", "a1", "07", "5c", "e2"]]).arrange(RIGHT, buff=0.25)
        rows = VGroup(VGroup(T("缓冲区", 15, SUB), bytes_ok).arrange(RIGHT, buff=0.3),
                      VGroup(T("读回  ", 15, SUB), bytes_got).arrange(RIGHT, buff=0.3)).arrange(DOWN, aligned_edge=LEFT).move_to([0, -2.35, 0])
        self.play(FadeIn(rows), run_time=0.6)
        self.wait(1.2)
        self.say("rpi3-java 只读回地址 0 的复位向量（对齐），QEMU 又没有 Wi-Fi 芯片 → 只有实板才暴露", ORG)
        self.wait(1)
        self.say("修改：只比较对齐的整字 0x94bdc..0x94c1c；不一致只警告，复位向量检查照旧", GRN)
        fix = Rectangle(width=16 * 0.68, height=0.32, fill_color=LGRN, fill_opacity=1,
                        stroke_color=GRN, stroke_width=2).move_to([0, -0.3, 0]).align_to([xat(0x94bdc), 0, 0], LEFT)
        fix_l = T("现在比较：0x94bdc..0x94c1b（16 个整字，末尾 1 字节不比）", 14, GRN).next_to(fix, DOWN, buff=0.05)
        self.play(FadeOut(rows), Transform(want, fix), Transform(want_l, fix_l), run_time=0.8)
        self.say("实板：firmware reset-vector=b83ef198 verified，没有 warning → 块模式写入本身是对的", GRN)
        self.wait(3)


# --------------------------------------------------------------- BlockMode
class BlockMode(Base):
    def construct(self):
        self.add(title("64 B 上限：字节模式 vs 块模式",
                       "以前 F1 上 512/256/128 B 字节模式 CMD53 报 data CRC 错，只有 64 B 稳定"))
        self.cap = None
        host = labeled(2.6, 1.0, "sdio_rw()", "sdio.c:337", stroke=PUR, fill=LBLU).move_to([-5.3, 0.6, 0])
        chip = labeled(2.8, 1.6, "BCM4345 F1", "块大小 = 64 B", stroke=GRN, fill=LGRN, mono=False).move_to([5.2, 0.6, 0])
        bus = Line([-3.9, 0.6, 0], [3.7, 0.6, 0], color=BLU, stroke_width=5)
        self.add(host, chip, bus)
        self.say("以前：从不写 FBR 块大小，全部用字节模式，一条发 512 B", RED_)
        p = pkt("CMD53 字节模式 count=512", RED_, 15).move_to(bus.get_start())
        self.play(p.animate.move_to(bus.get_end()), run_time=0.9)
        x = T("✗ data CRC 错", 22, RED_, weight=BOLD).next_to(chip, DOWN, buff=0.2)
        self.play(FadeIn(x), FadeOut(p), run_time=0.4)
        self.say("芯片的字节模式只在 ≤ 块大小时可靠；Linux 也从不在 F1 上发 >64 B 的字节模式", ORG)
        self.wait(0.8)
        self.play(FadeOut(x))
        self.say("修改：FBR1 0x110 写 64、FBR2 写 512；sdio_rw() 拆成「整块 + 零头」", GRN)
        bar_w = 12.6
        whole = Rectangle(width=bar_w * 3072 / 3101, height=0.6, fill_color=LGRN, fill_opacity=1, stroke_color=GRN)
        tail = Rectangle(width=bar_w * 29 / 3101 + 0.05, height=0.6, fill_color="#ffe0c2", fill_opacity=1, stroke_color=ORG)
        bar = VGroup(whole, tail).arrange(RIGHT, buff=0).move_to([0, -1.2, 0])
        ticks = VGroup(*[Line(whole.get_corner(UL) + RIGHT * whole.width * i / 48,
                              whole.get_corner(DL) + RIGHT * whole.width * i / 48, color="#9ccc9f", stroke_width=1)
                         for i in range(1, 48)])
        self.play(FadeIn(bar), FadeIn(ticks), FadeIn(T("例：固件最后一段 3101 B", 15, SUB).next_to(bar, UP, buff=0.1).align_to(bar, LEFT)))
        self.add(T("48 块 × 64 B = 3072 B", 18, GRN, weight=BOLD).move_to(whole))
        self.add(T("29 B", 14, ORG).next_to(tail, DOWN, buff=0.08))
        p1 = pkt("CMD53 块模式 count=48", GRN, 15).move_to(bus.get_start())
        self.play(p1.animate.move_to(bus.get_end()), run_time=0.9)
        p2 = pkt("CMD53 字节模式 29 B", ORG, 15).move_to(bus.get_start())
        self.play(FadeOut(p1), p2.animate.move_to(bus.get_end()), run_time=0.9)
        ok = T("✓", 30, GRN, weight=BOLD).next_to(chip, DOWN, buff=0.2)
        self.play(FadeOut(p2), FadeIn(ok))
        self.say("实板：600 KB 固件 550 ms 写完，没有 block-mode CMD53 failed；50 MHz 高速模式", GRN)
        self.wait(3)


# --------------------------------------------------------------- NapiModes
class NapiModes(Base):
    """Interrupt mode <-> polling mode: budget 16, missed, low vs high traffic."""

    def construct(self):
        self.add(title("NAPI 状态机：中断模式 ↔ 轮询模式",
                       "顶半部只关卡中断 + napi_schedule；brcmf0_wq 里 poll 每轮最多 16 帧；收空才重开中断"))
        self.cap = None
        # states
        self.st_irq = labeled(3.3, 1.35, "中断模式", "等芯片拉低 DAT1", stroke=GRN, fill=LGRN,
                              mono=False, hs=24).move_to([-3.1, 1.75, 0])
        self.st_poll = labeled(3.3, 1.35, "轮询模式", "主机主动 CMD52/CMD53", stroke=BLU, fill=LBLU,
                               mono=False, hs=24).move_to([1.9, 1.75, 0])
        self.add(self.st_irq, self.st_poll)
        a1 = Arrow(self.st_irq.get_right() + UP * 0.3, self.st_poll.get_left() + UP * 0.3, buff=0.05,
                   color=RED_, stroke_width=4, max_tip_length_to_length_ratio=0.12)
        a2 = Arrow(self.st_poll.get_left() + DOWN * 0.3, self.st_irq.get_right() + DOWN * 0.3, buff=0.05,
                   color=GRN, stroke_width=4, max_tip_length_to_length_ratio=0.12)
        l1 = T("DAT1 → IRQ 62", 14, RED_, weight=BOLD).next_to(a1, UP, buff=0.05)
        l2 = T("收空且 missed=0", 14, GRN, weight=BOLD).next_to(a2, DOWN, buff=0.05)
        a3 = CurvedArrow(self.st_poll.get_corner(UR) + LEFT * 0.5, self.st_poll.get_corner(UR) + DOWN * 0.45,
                         angle=-PI * 1.3, color=ORG, stroke_width=4)
        l3 = T("16 帧用完 / missed=1\n→ 再排一次 poll", 13, ORG).next_to(a3, RIGHT, buff=0.05)
        self.arrows = {"irq": (a1, l1), "done": (a2, l2), "again": (a3, l3)}
        self.add(a1, a2, l1, l2, a3, l3)
        # registers / NAPI fields
        self.cells = {}
        fields = [("IRPT_MASK[8]", "1"), ("IRPT_EN[8]", "1"), ("scheduled", "0"), ("missed", "0"),
                  ("budget", "0/16")]
        for i, (n, v) in enumerate(fields):
            x = -3.4 + i * 2.15
            nm = T(n, 15, INK, mono=True, weight=BOLD).move_to([x, 0.05, 0])
            vb = box(1.25, 0.5, GRY, WHITE, r=0.06, sw=2).move_to([x, -0.45, 0])
            vt = T(v, 20, INK, mono=True, weight=BOLD).move_to(vb)
            self.cells[n] = (vb, vt)
            self.add(nm, vb, vt)
        # chip FIFO, bus, net_rx_dev
        self.fifo_box = labeled(2.0, 1.3, "F2 FIFO", None, stroke=GRN, fill=LGRN, mono=False, hs=17
                                ).move_to([-5.6, -1.95, 0])
        self.fifo_box[1].shift(UP * 0.4)
        self.add(self.fifo_box, T("BCM43455", 15, GRN, weight=BOLD).next_to(self.fifo_box, UP, buff=0.08))
        self.bus = Line([-4.55, -2.1, 0], [4.35, -2.1, 0], color=BLU, stroke_width=5)
        self.add(self.bus, T("SDIO 总线：CMD52 CCCR → CMD53 INTSTATUS 清 → CMD53 F2 读帧", 14, BLU)
                 .next_to(self.bus, UP, buff=0.06))
        self.rx = labeled(2.0, 1.0, "net_rx_dev", "wlan0", stroke=PUR, fill=LBLU, hs=17).move_to([5.5, -2.1, 0])
        self.add(self.rx)
        self.fifo_n = 0
        self.fifo_g = VGroup()
        self.add(self.fifo_g)
        self.state = "irq"
        self.light("irq", run_time=0.01)

        self.say("初始：中断模式，MASK=1、EN=1，没有 poll 在跑，CPU 不管网卡")
        self.wait(0.6)
        # ---- one frame (low traffic)
        self.say("包少：来 1 帧 → 芯片拉低 DAT1 → IRQ 62", RED_)
        self.fifo_set(1)
        self.go_poll()
        self.say("poll：读走 1 帧 → 再查 CCCR 已是 0 → 收空（1 < 16）")
        self.poll_frames(1)
        self.go_irq()
        self.say("每一帧都要走一遍「关中断 → poll → 重开中断」：包少时重开次数 ≈ 帧数", ORG)
        for _ in range(2):
            self.fifo_set(1)
            self.go_poll(fast=True)
            self.poll_frames(1, fast=True)
            self.go_irq(fast=True)
        self.say("旧代码重开时只开 EN、不重启 MASK → 这一步可能多出一次伪中断（7e999b7 已修）", RED_)
        self.flash(self.arrows["done"][0], RED_)
        self.wait(0.5)
        # ---- burst (high traffic)
        self.say("包多：FIFO 里一下积了 20 帧 → 一次 IRQ 进入轮询模式", BLU)
        self.fifo_set(20)
        self.go_poll()
        self.say("一轮最多 16 帧（budget），用完了不开中断，直接再排一次 poll", ORG)
        self.poll_frames(16, fast=True)
        self.again()
        self.say("第二轮读 4 帧就收空 → 这时才重开中断：20 帧只用 1 次 IRQ、1 次重开", GRN)
        self.poll_frames(4, fast=True)
        self.go_irq()
        # ---- missed
        self.say("missed：poll 正在跑时又有 napi_schedule()（poll 钩子、连接看门狗）", PUR)
        self.fifo_set(2)
        self.go_poll()
        self.poll_frames(1)
        self.set_cell("missed", "1", PUR)
        self.say("scheduled 已是 1，不能再排 → 只置 missed=1，这次通知不丢", PUR)
        self.poll_frames(1)
        self.say("收空了，但 missed=1 → 清掉 missed，再排一次 poll，不回中断模式", ORG)
        self.set_cell("missed", "0")
        self.again()
        self.say("这一轮什么也没读到 → 收空且 missed=0 → 回中断模式", GRN)
        self.go_irq()
        self.say("总结：包多停在轮询模式摊薄中断；包少每帧一个来回，重开中断那一步必须做对", INK)
        self.wait(3)

    # ---- helpers
    def light(self, which, run_time=0.4):
        on, off = (self.st_irq, self.st_poll) if which == "irq" else (self.st_poll, self.st_irq)
        self.play(on[0].animate.set_stroke(width=7).set_fill(opacity=1),
                  off[0].animate.set_stroke(width=2).set_fill(opacity=0.35), run_time=run_time)

    def set_cell(self, n, v, color=None, run_time=0.3):
        vb, vt = self.cells[n]
        c = color or INK
        nt = T(v, 20, c, mono=True, weight=BOLD).move_to(vb)
        self.play(Transform(vt, nt), vb.animate.set_stroke(c if color else GRY), run_time=run_time)

    def fifo_set(self, n, run_time=0.4):
        self.fifo_n = n
        g = VGroup()
        for i in range(min(n, 8)):
            g.add(Square(0.2, fill_color=GRN, fill_opacity=1, stroke_width=0)
                  .move_to(self.fifo_box.get_center() + [(i % 4) * 0.3 - 0.45, -0.1 - (i // 4) * 0.3, 0]))
        if n > 8:
            g.add(T(f"共 {n} 帧", 13, GRN, weight=BOLD).next_to(self.fifo_box, DOWN, buff=0.06))
        self.play(Transform(self.fifo_g, g) if len(self.fifo_g) else FadeIn(g), run_time=run_time)
        if not len(self.fifo_g):
            self.fifo_g = g
        else:
            self.remove(g)

    def go_poll(self, fast=False):
        rt = 0.25 if fast else 0.45
        a, l = self.arrows["irq"]
        self.play(Indicate(a, color=RED_), Indicate(l, color=RED_), run_time=rt + 0.2)
        self.set_cell("IRPT_EN[8]", "0", RED_, run_time=rt)
        self.set_cell("IRPT_MASK[8]", "0", RED_, run_time=rt)
        self.set_cell("scheduled", "1", BLU, run_time=rt)
        self.budget_v = 0
        self.set_cell("budget", "0/16", run_time=0.1)
        self.light("poll", run_time=rt)

    def go_irq(self, fast=False):
        rt = 0.25 if fast else 0.45
        a, l = self.arrows["done"]
        self.play(Indicate(a, color=GRN), Indicate(l, color=GRN), run_time=rt + 0.2)
        self.set_cell("scheduled", "0", run_time=rt)
        self.set_cell("IRPT_MASK[8]", "1", run_time=rt)
        self.set_cell("IRPT_EN[8]", "1", run_time=rt)
        self.light("irq", run_time=rt)

    def again(self):
        a, l = self.arrows["again"]
        self.play(Indicate(a, color=ORG), Indicate(l, color=ORG), run_time=0.7)
        self.budget_v = 0
        self.set_cell("budget", "0/16")

    def poll_frames(self, k, fast=False):
        for i in range(k):
            p = Square(0.22, fill_color=GRN, fill_opacity=1, stroke_width=0).move_to(self.bus.get_start())
            self.fifo_set(self.fifo_n - 1, run_time=0.08 if fast else 0.2)
            self.add(p)
            self.play(p.animate.move_to(self.rx.get_left()), run_time=0.18 if fast else 0.6,
                      rate_func=linear if fast else smooth)
            self.remove(p)
            self.budget_v += 1
            done = self.budget_v
            self.set_cell("budget", f"{done}/16", ORG if done >= 16 else None, run_time=0.06 if fast else 0.2)
