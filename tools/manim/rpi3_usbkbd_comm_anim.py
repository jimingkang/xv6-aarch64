"""USB keyboard communication diagram on the Raspberry Pi 3B+, animated.
Static version: doc/readme/rpi3/images/usbkbd-comm.svg (tools/rpi3_usbkbd_comm_svg.py);
same layout, contexts, DWC2 channel table, DDR box and messages 0-8.  Values from
doc/readme/rpi3/logs/pi3bplus-usbkbd-bytes-trace2.log (keyboard addr 4 behind the LAN7515 hub).

    manim -qh --media_dir build/manim tools/manim/rpi3_usbkbd_comm_anim.py UsbKbdComm
    cp build/manim/videos/rpi3_usbkbd_comm_anim/1080p60/UsbKbdComm.mp4 \
       doc/readme/rpi3/videos/usbkbd-comm.mp4
"""
from manim import *

FONT, MONO = "Heiti SC", "Menlo"
INK, MUTED = "#24292f", "#57606a"
BLUE, BLUE_BG = "#1f6fd6", "#e3f2fd"
RED, RED_BG = "#d0312d", "#fdeaea"
GREEN, GREEN_BG = "#2e8b3e", "#e8f8ea"
YEL, YEL_BG = "#9a7000", "#fff8dc"
PUR, PUR_BG = "#8e44ad", "#f6ecfb"
BRN, BRN_BG = "#a0661a", "#fbf3e8"
GRAY, GRAY_BG = "#666666", "#f4f5f6"
TEAL = "#0d5a61"
config.background_color = WHITE

S = 13.9 / 2300          # svg px -> manim units (same coordinates as the static SVG)
OX, OY = -6.95, 3.385


def P(x, y):
    return np.array([OX + x * S, OY - y * S, 0])


K = 0.8                  # manim Text is ~1.25x wider than the SVG text at the same size


def T(s, size=12, color=INK, k=K, **kw):
    return Text(s, font=FONT, font_size=size * k, color=color, **kw)


def M(s, size=11, color=INK, k=K):
    return Text(s, font=MONO, font_size=size * k, color=color)


def place(mob, x, y, anchor='start'):
    """put text with its baseline-ish at svg (x, y)"""
    c = P(x, y - 5)
    if anchor == 'start':
        mob.move_to(c + RIGHT * mob.width / 2)
    elif anchor == 'end':
        mob.move_to(c + LEFT * mob.width / 2)
    else:
        mob.move_to(c)
    return mob


def rect(x, y, w, h, stroke, fill, dash=False, sw=2.4):
    r = RoundedRectangle(width=w * S, height=h * S, corner_radius=0.08, stroke_color=stroke,
                         stroke_width=sw, fill_color=fill, fill_opacity=1)
    r.move_to(P(x + w / 2, y + h / 2))
    if dash:
        r = DashedVMobject(r, num_dashes=90)
    return r


class Card(VGroup):
    def __init__(self, x, y, w, h, stroke, fill, title, lines, lock=None, dash=False, tcolor=None):
        super().__init__()
        self.box = rect(x, y, w, h, stroke, fill, dash)
        self.title = place(T(title, 14, tcolor or stroke, weight=BOLD), x + 18, y + 30)
        if self.title.width > w * S - 0.2:
            self.title.scale_to_fit_width(w * S - 0.2).move_to(P(x + 18, y + 25) + RIGHT * (w * S - 0.2) / 2)
        self.lines = VGroup()
        for i, s in enumerate(lines):
            ind = 18 if s.startswith('  ') else 0
            t = place(T(s.strip(), 11.5), x + 18 + ind, y + 62 + i * 24)
            self.lines.add(t)
        self.add(self.box, self.title, self.lines)
        self.lock = None
        if lock:
            self.lock = place(M(lock, 10, BRN), x + w - 14, y + h - 12, 'end')
            self.add(self.lock)


class Path(VGroup):
    def __init__(self, pts, color, label=None, lx=0, ly=0, anchor='start'):
        super().__init__()
        p = [P(*q) for q in pts]
        self.line = VMobject(stroke_color=color, stroke_width=3.2).set_points_as_corners(p)
        self.tip = Arrow(p[-2], p[-1], buff=0, color=color, stroke_width=3.2, max_tip_length_to_length_ratio=1,
                         tip_length=0.13)
        self.tip = self.tip.get_tip() if hasattr(self.tip, 'get_tip') else self.tip
        self.add(self.line, self.tip)
        self.color_ = color
        self.lab = None
        if label:
            self.lab = place(T(label, 12, color, weight=BOLD), lx, ly, anchor)
            self.add(self.lab)


class UsbKbdComm(Scene):
    def construct(self):
        self.note_m = None
        self.st = None
        self.drawn = set()
        self.intro()
        self.layout()
        self.msg0()
        self.idle()
        self.press()
        self.release()
        self.summary()

    # ------------------------------------------------------------ helpers
    def note(self, s, color=INK):
        n = T(s, 16, color, k=1)
        if n.width > 13.4:
            n.scale_to_fit_width(13.4)
        bg = RoundedRectangle(width=13.8, height=0.56, corner_radius=0.08, stroke_color=MUTED, stroke_width=1.5,
                              fill_color="#f6f8fa", fill_opacity=1).move_to([0, -3.66, 0])
        n.move_to(bg)
        g = VGroup(bg, n)
        if self.note_m is None:
            self.play(FadeIn(g), run_time=0.3)
        else:
            self.play(FadeOut(self.note_m), FadeIn(g), run_time=0.3)
        self.note_m = g

    def step_title(self, s):
        t = T(s, 21, INK, k=1, weight=BOLD).to_edge(UP, buff=0.1)
        if self.st is not None:
            self.play(ReplacementTransform(self.st, t), run_time=0.4)
        else:
            self.play(FadeIn(t), run_time=0.4)
        self.st = t

    def send(self, key, label, run=0.9, color=None):
        """move a labelled dot along message path `key` (draw the path the first time)"""
        pth = self.paths[key]
        if key not in self.drawn:
            self.play(Create(pth.line), FadeIn(pth.tip), *( [FadeIn(pth.lab)] if pth.lab else []), run_time=0.6)
            self.remove(pth.line, pth.tip, *( [pth.lab] if pth.lab else []))
            self.add(pth)
            self.drawn.add(key)
        c = color or pth.color_
        d = Dot(radius=0.075, color=c)
        lab = T(label, 12, c, weight=BOLD)
        lab.add_updater(lambda m: m.next_to(d, UR, buff=0.03))
        d.move_to(pth.line.get_start())
        self.add(d, lab)
        self.play(MoveAlongPath(d, pth.line), run_time=run, rate_func=smooth)
        lab.clear_updaters()
        self.remove(d, lab)

    def hi(self, mob, color=RED, run=0.6):
        self.play(Indicate(mob, color=color, scale_factor=1.05), run_time=run)

    def ring(self, mob, color=RED, run=0.7):
        self.play(Circumscribe(mob, color=color, buff=0.04, stroke_width=4), run_time=run)

    def setv(self, key, s, color=INK, size=11):
        old = self.val[key]
        new = M(s, size, color).move_to(old, aligned_edge=LEFT)
        self.play(Transform(old, new), run_time=0.35)

    # ------------------------------------------------------------ scenes
    def intro(self):
        t = T("USB 键盘通信图：上下文、DWC2 通道、0–8 号消息与锁", 34, INK, k=1, weight=BOLD)
        s = T("树莓派 3B+ · xv6 rpi3-lock · 键盘 addr 4 经 LAN7515 Hub 口 3（低速，split 事务）", 18, MUTED, k=1)
        g = VGroup(t, s).arrange(DOWN, buff=0.3)
        self.play(Write(t), run_time=1.2)
        self.play(FadeIn(s))
        self.wait(1.5)
        self.play(FadeOut(g))

    def layout(self):
        self.step_title("角色：四种执行上下文 · 片内 DWC2 · 内存 · 键盘与人")
        self.boot = Card(25, 105, 565, 205, BLUE, BLUE_BG, '启动上下文（initcall，单 CPU 同步）', [
            'dwc2_init → 根口复位 → 枚举 Hub（addr 1）',
            'Hub 口 3 复位 → 键盘 split 枚举（ch0）',
            'SET_ADDRESS 4 · SET_CONFIGURATION 1',
            'usbkbd_probe：SET_PROTOCOL · SET_IDLE',
            'event0 注册 → usb_submit_urb'], lock='usb_lock')
        self.sh = Card(645, 105, 565, 205, YEL, YEL_BG, '用户进程 sh + 控制台', [
            'read(0) → consoleread → sleep(&cons.r)',
            'sh 不去“拉”键盘，只是睡着等字符',
            'consoleintr(c)：回显，存进 cons.buf',
            '一行结束 → wakeup(&cons.r) → read 返回'], lock='cons.lock')
        self.kw = Card(1265, 105, 565, 205, GREEN, GREEN_BG, 'kworker：三条工作队列（各自单线程）', [
            'system_wq：dwc2_interrupt_urb_work',
            '  读 HCINT6 → giveback → irq_complete',
            'dwc2_periodic_wq：retry_work（10 ms）',
            'usbkbd_wq：usbkbd_rx_work',
            '  dc ivac 读 report → 差分 → 再提交 URB'], lock='usb_lock · kbd->lock')
        self.irq = Card(25, 455, 565, 205, RED, RED_BG, '中断上下文 dwc2_irq（GINTSTS.HCHINT）', [
            '读 HAINT & HAINTMSK → 哪个通道完成',
            '快路径：SSPLIT ACK → 等 2 微帧 → CSPLIT',
            '  CSPLIT NYET → 同一帧内重发 ≤3 次',
            '其余：HAINTMSK &= ~bit6',
            '  → schedule_work(system_wq)，不 printf'], lock='usb_lock')
        self.term = place(M('$ ', 13, INK), 680, 290)
        self.sh.add(self.term)

        # DWC2 (on-chip)
        X, Y, Wd, Hd = 645, 430, 1185, 305
        self.dwc = VGroup(rect(X, Y, Wd, Hd, GRAY, GRAY_BG))
        inner = DashedVMobject(rect(X + 8, Y + 8, Wd - 16, Hd - 16, "#999999", GRAY_BG, sw=1.4), num_dashes=140)
        self.dwc.add(inner, place(T('DWC2 主机控制器（BCM2837 片内硬件 @ 0x3F98_0000）：每个通道一次只跑一个事务',
                                    14, INK, weight=BOLD), X + 20, Y + 32))
        rows = [('ch0', 'EP0 控制（枚举）', 'control()：SETUP/DATA/STATUS，CPU 忙等 HCINT0', INK),
                ('ch1–5', '批量：usb-net / MT7601U', '与键盘无关', MUTED),
                ('ch6', 'EP1 IN（键盘报告）', 'interrupt_rx[4] 轮转，一次 1 个 split 事务', BLUE),
                ('', '', 'HCSPLT6=8000c083 · HCCHAR6=810e8808 · HCDMA6=c03de080', BLUE),
                ('ch7', 'Hub EP1 IN（状态变化）', '热插拔位图，dwc2_hub_wq', INK)]
        self.rowm = {}
        for i, (ch, ep, nt, c) in enumerate(rows):
            yy = Y + 72 + i * 38
            g = VGroup()
            if ch:
                b = RoundedRectangle(width=88 * S, height=30 * S, corner_radius=0.03, stroke_color=INK, stroke_width=1.6,
                                     fill_color=WHITE, fill_opacity=1).move_to(P(X + 64, yy - 6))
                g.add(b, M(ch, 12, INK).move_to(b), place(T(ep, 12, c, weight=BOLD), X + 118, yy))
            g.add(place((M if ch == '' else T)(nt, 11 if ch == '' else 11.5, c if c != INK else MUTED), X + 410, yy))
            self.dwc.add(g)
            self.rowm[ch or 'regs'] = g
        self.hw = VGroup(
            place(T('通道 = 片内硬件：8 组寄存器（0x500 + 0x20·n）+ 协议引擎状态机，个数由 GHWCFG2 固定，不在内存里开辟',
                    11.5, TEAL, weight=BOLD), X + 20, Y + 262),
            place(T('数据 FIFO 也是片内 SRAM；CPU 经 AHB 从口按 MMIO 访问这些寄存器', 11.5, TEAL), X + 20, Y + 285))
        self.dwc.add(self.hw)
        self.val = {}
        self.val['hcint'] = place(M('HCINT6=00000000', 12, RED), X + 930, Y + 148)
        self.dwc.add(self.val['hcint'])

        # DDR
        self.ddr = Card(1890, 430, 385, 305, BRN, BRN_BG, '内存 DDR（软件开辟）', [
            'report[8] @ PA 0x003D_E080',
            '',
            'interrupt_rx[4]：.bss 0x000F_DE80',
            '  [0] 键盘：',
            'URB · ctrl_buf · usb_route[]',
            '  只有 CPU 读写，DWC2 不读',
            '通道本身不占内存'])
        self.val['rep'] = place(M('00 00 00 00 00 00 00 00', 11.5, BRN), 1908, 430 + 62 + 24)
        self.val['req'] = place(M('空', 11.5, MUTED), 2030, 430 + 62 + 3 * 24)
        self.ddr.add(self.val['rep'], self.val['req'])

        self.lockb = Card(25, 805, 565, 225, INK, WHITE, '锁与上下文规则', [
            'usb_lock：interrupt_rx[] · ch6 布防 · 快路径',
            '  IRQ 和 kworker 都拿；acquire 关本 CPU 中断',
            'kbd->lock：usbkbd 状态（irq_complete ↔ rx_work）',
            'cons.lock：consoleintr 写 cons.buf ↔ read',
            '中断上下文不睡眠、不 printf（守 125 µs 微帧）',
            'URB 在 HCD 手里时驱动不碰 report[8]'], dash=True)
        self.kbd = Card(645, 805, 700, 225, PUR, PUR_BG, '键盘 2a7a:8a47（USB 1.1 低速，经板载 LAN7515 Hub 口 3）', [
            'addr 4 · EP0 控制 · EP1 IN 中断（bInterval 10 ms）',
            '8 B 报告 [mod][0][k1…k6]',
            '无变化 → NAK；有变化 → DATA0/1（交替）',
            '按下 l：00 00 0f 00 00 00 00 00',
            '松开：00 00 00 00 00 00 00 00'])
        self.person = Card(1455, 805, 375, 225, INK, GRAY_BG, '人', [
            '按下 / 松开 l',
            '扫描矩阵状态变了才有新报告',
            '一次按键 = 2 份报告'])

        # message paths (same coordinates as the SVG)
        self.paths = {
            0: Path([(525, 310), (525, 378), (740, 378), (740, 430)], BLUE, '0 probe：ch0 枚举 + 提交 URB 挂 ch6', 40, 368),
            1: Path([(1330, 735), (1330, 764), (1060, 764), (1060, 805)], PUR, '1 SSPLIT / CSPLIT + IN（ch6）', 1080, 792),
            2: Path([(1455, 915), (1347, 915)], BRN, '2 按键', 1402, 896, 'middle'),
            3: Path([(820, 805), (820, 746), (740, 746), (740, 735)], RED, '3 DATA 8 B 或 NAK → HCINT6', 800, 784, 'end'),
            4: Path([(645, 565), (590, 565)], RED, '4 IRQ 9', 618, 545, 'middle'),
            5: Path([(310, 455), (310, 410), (1305, 410), (1305, 310)], RED, '5 schedule_work(system_wq)', 850, 400),
            6: Path([(1415, 310), (1415, 430)], BLUE, '6 NAK：10 ms 后再布防', 1425, 352),
            7: Path([(1738, 310), (1738, 430)], GREEN, '7 再提交 URB', 1748, 384),
            8: Path([(1290, 310), (1290, 336), (930, 336), (930, 310)], YEL, '8 consoleintr(c)', 950, 362),
            'dma': Path([(1830, 585), (1890, 585)], BRN, 'DMA', 1860, 570, 'middle'),
        }

        self.note("四种执行上下文：启动（同步）、用户进程 sh、kworker、中断——同一份报告要穿过其中三个")
        self.play(LaggedStart(*[FadeIn(c) for c in (self.boot, self.sh, self.kw, self.irq)], lag_ratio=0.25), run_time=1.6)
        self.wait(1)
        self.note("DWC2 是片内硬件：8 个通道就是 8 组寄存器 + 状态机，数量固定，不需要在内存里开辟")
        self.play(FadeIn(self.dwc), run_time=0.8)
        self.ring(self.hw, TEAL, 1.0)
        self.wait(1)
        self.note("内存里只有数据缓冲和驱动的记账：report[8]、interrupt_rx[4]、URB —— DWC2 只经 AHB 主口碰数据缓冲")
        self.play(FadeIn(self.ddr), run_time=0.6)
        self.wait(1)
        self.note("下排：锁的规则、键盘（经 Hub 的 TT 做 split 事务）、按键的人")
        self.play(LaggedStart(FadeIn(self.lockb), FadeIn(self.kbd), FadeIn(self.person), lag_ratio=0.3), run_time=1.2)
        self.wait(1.2)

    def msg0(self):
        self.step_title("0 启动：枚举键盘，提交第一个 URB")
        self.note("启动上下文同步枚举：ch0 上发 SETUP/DATA/STATUS，CPU 忙等 HCINT0（经 TT split）")
        self.hi(self.rowm['ch0'], BLUE)
        self.send(0, 'GET_DESCRIPTOR · SET_ADDRESS 4 …', 1.2)
        self.hi(self.boot.lines[3], BLUE)
        self.note("probe 末尾 usb_submit_urb：拿 usb_lock，interrupt_rx[0].pending=1")
        self.setv('req', 'pending', BLUE)
        self.ring(self.lockb.lines[0], BRN)
        self.note("ch6 空闲 → 写 HCSPLT6/HCDMA6/HCTSIZ6，最后 HCCHAR6.CHENA=1：通道开始工作")
        self.send(0, 'HCCHAR6.CHENA=1', 0.8)
        self.setv('req', 'inflight（占 ch6）', BLUE)
        self.hi(self.rowm['regs'], BLUE)
        self.wait(0.8)

    def poll(self, data=None, fast=False):
        r = 0.45 if fast else 0.9
        self.send(1, 'SSPLIT + IN', r)
        if not fast:
            self.note("周期 SSPLIT 在线上没有握手：DWC2 发完自己置 HCINT6=0x22（ACK|CHHLTD）")
        self.setv('hcint', 'HCINT6=00000022', RED)
        self.send(4, 'IRQ 9', r * 0.6)
        if not fast:
            self.hi(self.irq.lines[1])
            self.note("中断上下文快路径：拿 usb_lock，等 2 微帧，HCSPLT6 改 8001c083 再发 CSPLIT（这里不 printf）")
        self.send(1, 'CSPLIT + IN', r)
        if data is None:
            self.send(3, 'NAK', r)
            self.setv('hcint', 'HCINT6=00000012', RED)
        else:
            self.send(3, data, r)
            self.setv('hcint', 'HCINT6=00000023', GREEN)

    def idle(self):
        self.step_title("空闲轮询：每 10 ms 一圈，没按键就是 NAK")
        self.poll()
        self.note("TT 交回键盘的 NAK：HCINT6=0x12（NAK|CHHLTD），主口一个字节都不搬")
        self.send(4, 'IRQ 9', 0.5)
        self.hi(self.irq.lines[3])
        self.note("这次不走快路径：关 HAINTMSK bit6，schedule_work 交给 system_wq")
        self.send(5, 'schedule_work', 1.0)
        self.hi(self.kw.lines[0], GREEN)
        self.note("system_wq 读到 NAK：释放 ch6；DWC2 没有周期调度表，由 dwc2_periodic_wq 10 ms 后再布防")
        self.setv('req', 'pending（10 ms）', MUTED)
        self.hi(self.kw.lines[2], GREEN)
        self.send(6, '10 ms 后 CHENA', 0.8)
        self.setv('req', 'inflight（占 ch6）', BLUE)
        self.note("没按键时就这样一圈一圈：每圈 2 次 IRQ 9、约 20 次寄存器访问、0 字节 DMA")
        for _ in range(2):
            self.poll(fast=True)
            self.send(4, 'IRQ 9', 0.3)
            self.send(5, '', 0.45)
            self.send(6, '', 0.35)
        self.wait(0.5)

    def press(self):
        self.step_title("按下 l：一份报告从键盘走到 sh")
        self.note("人按下 l：键盘扫描矩阵变了，下一次 IN 就有新报告")
        self.send(2, 'l', 0.8)
        self.hi(self.kbd.lines[3], PUR)
        self.poll(data='DATA1 8 B', fast=True)
        self.note("DATA 经 FIFO → AHB 主口 DMA → DDR report[8]；HCINT6=0x23（完成|停|ACK）")
        self.send('dma', '8 B', 0.7)
        self.setv('rep', '00 00 0f 00 00 00 00 00', GREEN, 11.5)
        self.send(4, 'IRQ 9', 0.5)
        self.send(5, 'schedule_work', 0.9)
        self.note("system_wq：读 HCINT6=0x23 → usb_hcd_giveback_urb → usbkbd_irq_complete（拿 kbd->lock）→ queue_work")
        self.hi(self.kw.lines[1], GREEN)
        self.ring(self.kw.lock, BRN)
        self.note("usbkbd_wq：dc ivac 让 cache 失效后读 report，和上次比较：0x0f 是新按下的键 → 'l'")
        self.hi(self.kw.lines[4], GREEN)
        self.hi(self.ddr.lines[0], BRN)
        self.send(8, "'l'", 0.9)
        self.play(Transform(self.term, place(M('$ l', 13, INK), 680, 290)), run_time=0.3)
        self.ring(self.sh.lock, BRN)
        self.note("consoleintr('l')：拿 cons.lock 回显、存 cons.buf；回车时 wakeup(&cons.r)，sh 的 read 才返回")
        self.wait(0.8)
        self.note("rx_work 末尾 usb_submit_urb：同一个 URB 再挂回 ch6，回到空闲轮询")
        self.send(7, 'usb_submit_urb', 0.8)
        self.setv('req', 'inflight（占 ch6）', BLUE)
        self.wait(0.6)

    def release(self):
        self.step_title("松开 l：第二份报告全 0")
        self.send(2, '松开', 0.6)
        self.hi(self.kbd.lines[4], PUR)
        self.poll(data='DATA0 8 B', fast=True)
        self.send('dma', '8 B', 0.5)
        self.setv('rep', '00 00 00 00 00 00 00 00', BRN, 11.5)
        self.send(4, 'IRQ 9', 0.4)
        self.send(5, '', 0.6)
        self.note("全 0：0x0f 不见了 = 松开。不产生字符，只给 evdev 发 KEY_L 松开；PID 又换回 DATA0")
        self.hi(self.kw.lines[4], GREEN)
        self.send(7, 'usb_submit_urb', 0.6)
        self.wait(0.8)

    def summary(self):
        self.step_title("一次按键：两份报告，穿过中断、两个 kworker、控制台")
        new = [pth for k, pth in self.paths.items() if k not in self.drawn]
        if new:
            self.play(*[FadeIn(p) for p in new], run_time=0.5)
        self.note("锁：IRQ 与 kworker 共用 usb_lock；kbd->lock 保护 usbkbd 状态；cons.lock 保护控制台缓冲")
        self.ring(self.lockb, INK, 1.2)
        self.wait(1.5)
        self.note("QEMU 不模拟 TT：没有 SSPLIT/CSPLIT 两段，1 直接得到 DATA（HCINT6=03）或 NAK（12）", MUTED)
        self.wait(3)
