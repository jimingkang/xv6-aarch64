"""Inline SMIL animation panel for each step card of sdio-wifi-comm-steps.svg.

One panel per step, 1250 x PANEL_H, drawn inside the card:
  top row     software: boot context, /bin/wifi, net.c, brcmf0_wq, IRQ 62, sdio/mmc core
  bottom row  hardware: microSD (SDHOST), BCM2837 + Arasan, CLK/CMD/DAT0-3 on GPIO34-39,
              CYW43455 (F0 CCCR, F1 backplane, F2 FIFO, CR4 + TCM), AP
  caption     what the current beat does

A step is a list of beats (seconds, caption, actions).  Every animated element
uses the same period (sum of beats + pause) with keyTimes, so the panel loops
forever without chained begin= references.  Actions:

  ('sw', key) / ('hw', key)     highlight a box
  ('move', a, b, label, color)  packet from anchor a to anchor b
  ('cmd', label, 'r'|'l')       packet on the CMD line (host -> card / card -> host)
  ('dat', label, 'r'|'l')       packet on the DAT0-3 bundle
  ('dat1',)                     DAT1 held low (card interrupt)
  ('clk', label)                clock running, label on CLK
  ('wires',)                    all six lines highlighted (pinmux)
  ('reg', text) / ('chip', text)  status line under Arasan / CYW43455, kept until replaced
"""
from html import escape

PANEL_H = 300
MONO = 'DejaVu Sans Mono, Menlo, monospace'
BLUE, BLUE_S = '#ddf4ff', '#0969da'
YEL, YEL_S = '#fff8c5', '#9a6700'
GREY, GREY_S = '#f6f8fa', '#57606a'
GREEN, GREEN_S = '#dafbe1', '#1a7f37'
PURP, PURP_S = '#fbefff', '#8250df'
ORANGE, ORANGE_S = '#fff1e5', '#bc4c00'
RED = '#cf222e'

SW = [('boot', '启动上下文 main()', BLUE, BLUE_S, True), ('wifi', '/bin/wifi（进程 3）', BLUE, BLUE_S, False),
      ('net', '网络核心 net.c', PURP, PURP_S, False), ('wq', 'brcmf0_wq（NAPI）', BLUE, BLUE_S, False),
      ('irq', 'IRQ 62 顶半部', YEL, YEL_S, False), ('mmc', 'sdio.c / mmc core', GREY, GREY_S, False)]
WIRES = [('CLK', 'GPIO34'), ('CMD', 'GPIO35'), ('DAT0', 'GPIO36'), ('DAT1', 'GPIO37'), ('DAT2', 'GPIO38'),
         ('DAT3', 'GPIO39')]
FADE = 0.12


def e(s):
    return escape(str(s), quote=True)


def tw(s, size):
    return sum(size if ord(ch) > 0x2e80 else size * 0.6 for ch in s)


class Panel:
    def __init__(self, x0, y0, uid):
        self.x0, self.y0, self.uid = x0, y0, uid
        self.o = []
        self.anchors = {}
        self.boxes = {}
        self.static()

    # ------------------------------------------------------------- drawing
    def t(self, x, y, s, size=12, fill='#1f2328', bold=False, anchor='middle', mono=False, extra=''):
        fam = f' font-family="{MONO}"' if mono else ''
        self.o.append(f'<text x="{x:.1f}" y="{y:.1f}" font-size="{size}" fill="{fill}" '
                      f'font-weight="{"bold" if bold else "normal"}" text-anchor="{anchor}"{fam}{extra}>{e(s)}</text>')

    def r(self, x, y, w, h, fill, stroke, sw=1.5, rx=6, dash=None, extra=''):
        d = f' stroke-dasharray="{dash}"' if dash else ''
        self.o.append(f'<rect x="{x:.1f}" y="{y:.1f}" width="{w:.1f}" height="{h:.1f}" rx="{rx}" fill="{fill}" '
                      f'stroke="{stroke}" stroke-width="{sw}"{d}{extra}/>')

    def static(self):
        x0, y0 = self.x0, self.y0
        self.r(x0, y0, 1250, PANEL_H, '#fbfcfd', '#d0d7de', 1, 6)
        self.t(x0 + 1240, y0 + 14, '▶ 动画（循环播放）', 10.5, '#8c959f', anchor='end')
        # software row
        sy, bw, gap = y0 + 20, 192, 19.6
        for i, (k, name, fill, st, dash) in enumerate(SW):
            x = x0 + 6 + i * (bw + gap)
            self.r(x, sy, bw, 44, fill, st, 1.5, 6, '5 3' if dash else None)
            self.t(x + bw / 2, sy + 27, name, 13, bold=True)
            self.boxes[k] = (x, sy, bw, 44, st)
            self.anchors[k] = (x + bw / 2, sy + 44)
        # hardware row
        hy = y0 + 92
        self.hy = hy
        self.r(x0 + 6, hy + 30, 82, 96, GREY, GREY_S, 1.2, 6)
        for j, s in enumerate(['microSD', 'bootfs', 'FAT32', '(SDHOST)']):
            self.t(x0 + 47, hy + 56 + j * 18, s, 11.5, GREY_S if j == 3 else '#1f2328', bold=j == 0)
        self.boxes['sd'] = (x0 + 6, hy + 30, 82, 96, GREY_S)
        self.anchors['sd'] = (x0 + 47, hy + 30)
        ax, aw = x0 + 104, 200
        self.chipbody(ax, hy, aw, 160, BLUE_S)
        self.t(ax + aw / 2, hy + 48, 'BCM2837', 17, bold=True)
        self.t(ax + aw / 2, hy + 68, 'Arasan EMMC', 12.5, BLUE_S, mono=True)
        self.t(ax + aw / 2, hy + 85, '0x3f300000', 12.5, BLUE_S, mono=True)
        self.boxes['arasan'] = (ax, hy, aw, 160, BLUE_S)
        self.anchors['arasan'] = (ax + aw / 2, hy)
        self.reg_xy = (ax + aw / 2, hy + 118)
        self.wx0, self.wx1 = ax + aw + 10, x0 + 896
        self.wy = [hy + 22 + i * 22 for i in range(6)]
        for i, (n, g) in enumerate(WIRES):
            y = self.wy[i]
            dash = ' stroke-dasharray="9 6"' if n == 'CLK' else ''
            anim = ''
            if n == 'CLK':
                anim = '<animate attributeName="stroke-dashoffset" from="30" to="0" dur="0.6s" repeatCount="indefinite"/>'
            self.o.append(f'<path d="M{self.wx0},{y} H{self.wx1}" stroke="#4a90d9" stroke-width="3"{dash}>{anim}</path>')
            self.t(self.wx0 + 4, y - 5, n, 11.5, '#1f2328', bold=True, anchor='start', mono=True)
            self.t(self.wx0 + 4 + tw(n, 11.5) + 6, y - 5, g, 9.5, '#57606a', anchor='start', mono=True)
        cx, cw = x0 + 906, 236
        self.chipbody(cx, hy, cw, 160, GREEN_S)
        self.t(cx + cw / 2, hy + 22, 'CYW43455', 15, bold=True)
        inner = [('f0', 'F0 CCCR', cx + 12, hy + 32), ('f1', 'F1 backplane', cx + 124, hy + 32),
                 ('f2', 'F2 FIFO', cx + 12, hy + 72), ('cr4', 'CR4 + TCM', cx + 124, hy + 72)]
        for k, name, x, y in inner:
            col = ORANGE_S if k == 'cr4' else GREEN_S
            self.r(x, y, 100, 32, ORANGE if k == 'cr4' else GREEN, col, 1.2, 5)
            self.t(x + 50, y + 21, name, 12, col, bold=True)
            self.boxes[k] = (x, y, 100, 32, col)
            self.anchors[k] = (x + 50, y + 16)
        self.boxes['chip'] = (cx, hy, cw, 160, GREEN_S)
        self.anchors['chip'] = (cx, (self.wy[0] + self.wy[-1]) / 2)
        self.chip_xy = (cx + cw / 2, hy + 132)
        px = x0 + 1160
        self.r(px, hy + 40, 84, 70, GREY, GREY_S, 1.2, 6)
        self.t(px + 42, hy + 70, 'AP', 15, bold=True)
        self.t(px + 42, hy + 90, '802.11', 11, GREY_S)
        self.o.append(f'<path d="M{cx + cw},{hy + 75} H{px}" stroke="#8c959f" stroke-dasharray="3 4"/>')
        self.boxes['ap'] = (px, hy + 40, 84, 70, GREY_S)
        self.anchors['ap'] = (px + 42, hy + 75)
        self.anchors['arasan_r'] = (self.wx0, (self.wy[0] + self.wy[-1]) / 2)
        self.cap_xy = (x0 + 625, y0 + PANEL_H - 14)

    def chipbody(self, x, y, w, h, col):
        for i in range(6):
            px = x + 18 + i * (w - 36) / 5
            self.r(px - 5, y - 8, 10, 8, '#fff', col, 1.2, 1)
            self.r(px - 5, y + h, 10, 8, '#fff', col, 1.2, 1)
        self.r(x, y, w, h, '#fff', col, 2.2, 8)

    # ----------------------------------------------------------- animation
    def vis(self, s, f, period):
        a, b = s / period, f / period
        e1, e2 = min(a + FADE / period, b), max(b - FADE / period, a)
        kt = [0, a, e1, e2, b, 1]
        for i in range(1, 6):
            kt[i] = max(kt[i], kt[i - 1] + 1e-4)
        kt = [min(k, 1) for k in kt]
        kt[-1] = 1
        return (f'<animate attributeName="opacity" values="0;0;1;1;0;0" keyTimes="{";".join(f"{k:.4f}" for k in kt)}" '
                f'dur="{period:.2f}s" repeatCount="indefinite"/>')

    def motion(self, s, f, period, x1, y1, x2, y2):
        a, b = s / period, max(f - 0.15, s + 0.2) / period
        return (f'<animateMotion path="M{x1:.1f},{y1:.1f} L{x2:.1f},{y2:.1f}" keyPoints="0;0;1;1" '
                f'keyTimes="0;{a:.4f};{b:.4f};1" calcMode="linear" dur="{period:.2f}s" repeatCount="indefinite"/>')

    def pkt(self, label, color, s, f, period, p1, p2):
        w = tw(label, 11.5) + 16
        self.o.append(f'<g opacity="0">{self.vis(s, f, period)}{self.motion(s, f, period, *p1, *p2)}'
                      f'<rect x="{-w / 2:.1f}" y="-10" width="{w:.1f}" height="20" rx="5" fill="{color}"/>'
                      f'<text x="0" y="4" font-size="11.5" fill="#fff" font-weight="bold" text-anchor="middle">{e(label)}</text></g>')

    def hl(self, key, s, f, period, color=None):
        x, y, w, h, st = self.boxes[key]
        c = color or st
        self.o.append(f'<rect x="{x - 3:.1f}" y="{y - 3:.1f}" width="{w + 6:.1f}" height="{h + 6:.1f}" rx="8" '
                      f'fill="{c}" fill-opacity="0.12" stroke="{c}" stroke-width="3.5" opacity="0">'
                      f'{self.vis(s, f, period)}</rect>')

    def run(self, beats):
        period = sum(b[0] for b in beats) + 1.0
        t = 0.3
        holds = {'reg': [], 'chip': []}
        for i, (dur, cap, acts) in enumerate(beats):
            s, f = t, t + dur
            for act in acts:
                k = act[0]
                if k in ('sw', 'hw'):
                    self.hl(act[1], s, f, period)
                elif k == 'move':
                    _, a, b, label, col = act
                    pa = self.anchors[a]
                    pb = self.anchors[b]
                    self.pkt(label, col, s, f, period, pa, pb)
                elif k in ('cmd', 'dat'):
                    _, label, d = act
                    y = self.wy[1] if k == 'cmd' else (self.wy[2] + self.wy[5]) / 2
                    lx, rx = self.wx0 + 60 + tw(label, 11.5) / 2, self.wx1 - 10 - tw(label, 11.5) / 2
                    p1, p2 = ((lx, y), (rx, y)) if d == 'r' else ((rx, y), (lx, y))
                    col = BLUE_S if k == 'cmd' else (GREEN_S if d == 'l' else PURP_S)
                    if k == 'dat':
                        self.o.append(f'<rect x="{self.wx0}" y="{self.wy[2] - 8}" width="{self.wx1 - self.wx0}" '
                                      f'height="{self.wy[5] - self.wy[2] + 16}" fill="{col}" fill-opacity="0.10" opacity="0">'
                                      f'{self.vis(s, f, period)}</rect>')
                    self.pkt(label, col, s, f, period, p1, p2)
                elif k == 'dat1':
                    self.o.append(f'<path d="M{self.wx0},{self.wy[3]} H{self.wx1}" stroke="{RED}" stroke-width="5" opacity="0">'
                                  f'{self.vis(s, f, period)}</path>')
                    self.o.append(f'<g opacity="0">{self.vis(s, f, period)}'
                                  f'<text x="{(self.wx0 + self.wx1) / 2:.1f}" y="{self.wy[3] + 15}" font-size="11" fill="{RED}" '
                                  f'font-weight="bold" text-anchor="middle">DAT1 低 = 卡中断</text></g>')
                elif k == 'clk':
                    self.o.append(f'<g opacity="0">{self.vis(s, f, period)}'
                                  f'<rect x="{(self.wx0 + self.wx1) / 2 - 60:.1f}" y="{self.wy[0] - 16}" width="120" height="18" rx="4" fill="#fff" stroke="{BLUE_S}"/>'
                                  f'<text x="{(self.wx0 + self.wx1) / 2:.1f}" y="{self.wy[0] - 3}" font-size="12" fill="{BLUE_S}" '
                                  f'font-weight="bold" text-anchor="middle">{e(act[1])}</text></g>')
                elif k == 'wires':
                    for y in self.wy:
                        self.o.append(f'<path d="M{self.wx0},{y} H{self.wx1}" stroke="{ORANGE_S}" stroke-width="5" opacity="0">'
                                      f'{self.vis(s, f, period)}</path>')
                elif k in ('reg', 'chip'):
                    holds[k].append((s, act[1]))
            # caption
            col = '#1f2328'
            self.o.append(f'<g opacity="0">{self.vis(s, f, period)}'
                          f'<text x="{self.cap_xy[0]}" y="{self.cap_xy[1]}" font-size="13.5" fill="{col}" text-anchor="middle">'
                          f'<tspan font-weight="bold" fill="{BLUE_S}">{i + 1}/{len(beats)}  </tspan>{e(cap)}</text></g>')
            t = f
        end = t
        for k, lst in holds.items():
            x, y = self.reg_xy if k == 'reg' else self.chip_xy
            col = BLUE_S if k == 'reg' else ORANGE_S
            for j, (s, txt) in enumerate(lst):
                f = lst[j + 1][0] if j + 1 < len(lst) else end
                size = 11.5 if tw(txt, 11.5) < 225 else 11.5 * 225 / tw(txt, 11.5)
                self.o.append(f'<g opacity="0">{self.vis(s, f, period)}'
                              f'<text x="{x:.1f}" y="{y:.1f}" font-size="{size:.1f}" fill="{col}" font-weight="bold" '
                              f'text-anchor="middle" font-family="{MONO}">{e(txt)}</text></g>')
        return self.o


# ------------------------------------------------------------------ beats
P, G, B, R, O = PURP_S, GREEN_S, BLUE_S, RED, ORANGE_S

STEP_BEATS = {
    0: [
        (2.6, 'main() 在 CPU0 上：device_init → sdio_bus_init，先注册 sdio 总线（还没有进程）', [('sw', 'boot'), ('sw', 'mmc')]),
        (2.8, 'do_initcalls：arasan-sdio 是 order 1 的 module_init → 立即 probe（消息 1）', [('sw', 'boot'), ('move', 'boot', 'arasan', 'arasan_probe', B)]),
        (2.8, '枚举出 sdio0:1/2/3（消息 2）：CMD0/5/3/7/52 只走命令线', [('cmd', 'CMD0/5/3/7/52', 'r'), ('hw', 'f0'), ('sw', 'mmc')]),
        (2.6, '挂 rootfs：bootfs 在 microSD 上，走另一个控制器 SDHOST，不是 SDIO', [('hw', 'sd'), ('move', 'sd', 'boot', 'FAT32 挂载', '#57606a')]),
        (2.8, 'brcmfmac 是 late order 2：init_workqueue(brcmf0_wq)，sdio_register_driver → brcmf_probe（消息 3）', [('move', 'boot', 'wq', 'init_workqueue', B), ('sw', 'wq')]),
        (2.6, 'userinit → /init → /bin/wifi：进程开始存在，连接走消息 6、7', [('move', 'boot', 'wifi', 'userinit', B), ('sw', 'wifi')]),
    ],
    1: [
        (3.0, 'gpio_init：GPIO34–39 的 GPFSEL 设成 ALT3（SD1 → Arasan），35–39 上拉（GPPUDCLK1=0xf8）', [('wires',), ('reg', 'GPFSEL3/4 = ALT3'), ('hw', 'arasan')]),
        (2.6, '复位控制器：CONTROL1.SRST_HC=1，关所有中断，数据超时 0xe', [('reg', 'CONTROL1.SRST_HC = 1'), ('hw', 'arasan')]),
        (2.6, '经 VideoCore 邮箱取 EMMC 基准时钟（GET_CLOCK_RATE）', [('reg', 'base = 200 MHz'), ('sw', 'boot')]),
        (3.0, '分频到 ≤400 kHz，等 CLK_STABLE，CLK_EN 把时钟送到 GPIO34', [('clk', '400 kHz'), ('reg', 'CONTROL1 分频，CLK_EN=1')]),
        (3.0, 'mmc_add_host 枚举完后提速：25 MHz；rpi3-lock 再经 CCCR 0x13 EHS 切 50 MHz', [('clk', '25 → 50 MHz'), ('reg', 'divider = 2 (50 MHz)')]),
    ],
    2: [
        (2.4, 'CMD0：卡复位到 idle（没有响应）', [('cmd', 'CMD0', 'r'), ('clk', '400 kHz'), ('chip', 'idle')]),
        (2.4, 'CMD5 arg=0：问 I/O OCR', [('cmd', 'CMD5 arg=0', 'r')]),
        (2.4, 'R4：NF=3（3 个 I/O function），电压窗口', [('cmd', 'R4 NF=3', 'l'), ('hw', 'f0')]),
        (2.6, '带上电压位反复发 CMD5，直到 R4 bit31 IORDY=1', [('cmd', 'CMD5 OCR', 'r'), ('chip', '等 IORDY')]),
        (2.2, 'IORDY=1：卡上电完成', [('cmd', 'R4 IORDY=1', 'l'), ('chip', 'ready')]),
        (2.4, 'CMD3：卡报出 RCA', [('cmd', 'CMD3', 'r')]),
        (2.2, 'R6：RCA=0x0001', [('cmd', 'R6 RCA', 'l')]),
        (2.4, 'CMD7(RCA<<16)：选中卡，进入 transfer 状态', [('cmd', 'CMD7 RCA', 'r'), ('chip', 'transfer')]),
        (2.8, 'CMD52 W F0 0x07 = 2 → 4-bit；host CONTROL0 也切 4-bit', [('cmd', 'CMD52 W 0x07=2', 'r'), ('hw', 'f0'), ('reg', 'CONTROL0: 4-bit')]),
        (2.6, 'CMD52 读 FBR + CIS：MANFID 02d0:a9a6 → device_register(sdio0:1/2/3)', [('cmd', 'CMD52 R FBR/CIS', 'r'), ('hw', 'f0'), ('sw', 'mmc')]),
    ],
    3: [
        (2.8, 'sdio_match → brcmf_probe(F1)，仍在启动上下文', [('sw', 'boot'), ('move', 'mmc', 'boot', 'brcmf_probe', B)]),
        (2.8, 'CMD52 W F0 IO_ENABLE |= 0x02，轮询 IO_READY：打开 F1（F2 等固件起来才 ready）', [('cmd', 'CMD52 W IO_EN=2', 'r'), ('hw', 'f0')]),
        (2.8, 'F1 CHIPCLKCSR 请求 ALP 时钟，等 ALP_AVAIL', [('cmd', 'CMD52 W F1 CLKCSR', 'r'), ('hw', 'f1'), ('chip', 'ALP clock')]),
        (2.8, '写 0x1000a/b/c 把 backplane 窗口对准 0x18000000（ChipCommon）', [('cmd', 'CMD52 ×3 窗口', 'r'), ('hw', 'f1')]),
        (2.8, 'CMD53 R F1：CHIPID = 0x15264345 → BCM4345 rev 6', [('dat', 'CHIPID 4345', 'l'), ('hw', 'f1'), ('chip', 'CHIPID 0x4345')]),
        (3.0, '从 bootfs 流式读 BCM43455.BIN / .TXT / .CLM（SDHOST 控制器，不走 SDIO）', [('hw', 'sd'), ('move', 'sd', 'boot', 'BIN/TXT/CLM', '#57606a')]),
    ],
    4: [
        (2.8, '经 F1 读 EROM：各 core 基址；CR4 bank → TCM 大小，RAM base 0x198000', [('dat', 'EROM', 'l'), ('hw', 'f1')]),
        (2.6, 'set_passive：halt CR4（写 CR4 wrapper ioctrl）', [('cmd', 'CMD53 W ioctrl', 'r'), ('hw', 'cr4'), ('chip', 'CR4 halted')]),
        (2.2, 'BIN 写 TCM：每块 8 KB，块模式 CMD53（F1 块大小 64）', [('dat', 'BIN 8 KB', 'r'), ('hw', 'cr4'), ('chip', 'TCM ← BIN')]),
        (1.4, '……约 600 KB', [('dat', 'BIN 8 KB', 'r'), ('hw', 'cr4')]),
        (1.4, '……rpi3-lock 实板 550 ms 写完', [('dat', 'BIN 8 KB', 'r'), ('hw', 'cr4')]),
        (2.6, 'NVRAM 写到 TCM 尾部（板级参数）', [('dat', 'NVRAM', 'r'), ('hw', 'cr4'), ('chip', 'TCM 尾部 ← NVRAM')]),
        (2.6, '读回复位向量校验（末尾只比对齐的整字，d732a44）', [('dat', 'reset vector', 'l'), ('hw', 'cr4')]),
        (2.6, 'set_active：放开 CR4，固件开始运行', [('cmd', 'CMD53 W ioctrl', 'r'), ('hw', 'cr4'), ('chip', 'CR4 running')]),
    ],
    5: [
        (2.6, 'CHIPCLKCSR |= FORCE_HT；TOSBMAILBOXDATA 写协议版本 4', [('dat', 'FORCE_HT / mbox', 'r'), ('hw', 'f1')]),
        (2.8, 'CCCR IO_ENABLE = F1|F2，等 IO_READY：固件起来了 F2 才 ready', [('cmd', 'CMD52 W IO_EN=6', 'r'), ('hw', 'f0'), ('hw', 'f2'), ('chip', 'F2 ready')]),
        (2.6, '轮询 TOHOSTMAILBOXDATA：FWREADY，协议版本 4', [('dat', 'FWREADY', 'l'), ('hw', 'cr4')]),
        (2.6, 'HOSTINTMASK 打开：哪些芯片内部事件会拉 DAT1', [('dat', 'HOSTINTMASK', 'r'), ('hw', 'f1'), ('chip', 'HOSTINTMASK=0x200000f0')]),
        (2.8, '第一次 BCDC 往返：ch0 GET "ver"', [('dat', 'ch0 ver', 'r'), ('hw', 'f2'), ('sw', 'boot')]),
        (2.4, '固件回复版本串', [('dat', 'ch0 reply', 'l'), ('hw', 'f2')]),
        (2.6, 'register_netdev(wlan0)：网络核心看到一块以太网卡', [('move', 'boot', 'net', 'wlan0', P), ('sw', 'net')]),
        (2.8, '打开 DAT1 卡中断：CCCR INT_ENABLE，Arasan IRPT_MASK/IRPT_EN 的 CARD_INT', [('cmd', 'CMD52 INT_EN', 'r'), ('reg', 'MASK[8]=1 EN[8]=1'), ('hw', 'arasan')]),
    ],
    6: [
        (2.8, 'brcmf_iovar 把 "名字\\0"+值 放进 iovar_buf：🔒 brcmf-iovar', [('sw', 'wifi')]),
        (2.8, 'brcmf_dcmd：🔒 brcmfmac，reqid++，填 16 B BCDC 头；每条 CMD 拿 💤 mmc-request', [('move', 'wifi', 'arasan', 'brcmf_dcmd', B)]),
        (2.4, 'CMD52 ×3 设窗口', [('cmd', 'CMD52 ×3', 'r'), ('hw', 'f1')]),
        (2.8, 'CMD53 W F2：SDPCM 头（ch0）+ BCDC 头 + 载荷', [('dat', 'ch0 BCDC id=N', 'r'), ('hw', 'f2')]),
        (2.4, '固件处理命令', [('move', 'f2', 'cr4', 'cmd', O), ('hw', 'cr4')]),
        (2.4, '回复放进 F2 FIFO，芯片拉低 DAT1', [('move', 'cr4', 'f2', 'reply', O), ('dat1',)]),
        (2.6, 'CMD52 INT_PENDING → CMD53 F1 INTSTATUS 清 → CMD53 R F2', [('cmd', 'CMD52 0x05', 'r'), ('dat1',)]),
        (2.6, '读到 ch0 回复', [('dat', 'ch0 reply id=N', 'l'), ('hw', 'f2')]),
        (2.8, '按 id 匹配：拷进 bus->ctl，brcmf_dcmd 返回（≤3 s 超时）', [('move', 'arasan', 'wifi', 'reply', G), ('sw', 'wifi')]),
    ],
    7: [
        (2.8, '准备：DOWN/UP、订阅事件、SET_INFRA/AUTH/WSEC、wpa_auth=WPA2_PSK；PBKDF2 算 PMK', [('sw', 'wifi'), ('dat', 'ch0 设参数', 'r')]),
        (2.4, 'SET_SSID（ch0）', [('dat', 'ch0 SET_SSID', 'r'), ('hw', 'cr4')]),
        (2.4, '固件自己完成 auth / assoc', [('move', 'cr4', 'ap', 'auth/assoc', O), ('hw', 'ap')]),
        (2.4, 'AP 接受关联', [('move', 'ap', 'cr4', 'assoc resp', '#57606a')]),
        (2.6, '事件 ch1：SET_SSID / LINK 上报（主机轮询 GET_BSSID 确认）', [('dat1',), ('dat', 'ch1 LINK', 'l'), ('sw', 'wq')]),
        (2.4, 'EAPOL M1 从 AP 来', [('move', 'ap', 'cr4', 'M1', '#57606a'), ('hw', 'cr4')]),
        (2.6, 'ch2 收到 M1（NAPI，消息 9）→ 主机做 supplicant', [('dat1',), ('dat', 'ch2 M1', 'l'), ('move', 'wq', 'wifi', 'M1', G)]),
        (2.4, '主机发 M2（消息 10）', [('dat', 'ch2 M2', 'r'), ('move', 'cr4', 'ap', 'M2', O)]),
        (2.4, 'M3 来：带 GTK', [('move', 'ap', 'cr4', 'M3', '#57606a'), ('dat', 'ch2 M3', 'l')]),
        (2.6, '装 PTK/GTK（wsec_key），发 M4', [('dat', 'wsec_key + M4', 'r'), ('move', 'cr4', 'ap', 'M4', O), ('chip', 'PTK/GTK 已装')]),
        (2.8, 'DHCP：DISCOVER/OFFER/REQUEST/ACK → 192.168.0.201；SET_PM=0 关省电', [('sw', 'net'), ('move', 'net', 'arasan', 'DHCP', P), ('move', 'cr4', 'ap', 'DHCP', O)]),
    ],
    8: [
        (2.6, 'AP 发来一帧，固件把它放进 F2 FIFO', [('move', 'ap', 'cr4', '802.11 帧', '#57606a'), ('hw', 'cr4')]),
        (2.4, 'SDIO core 置 INTSTATUS.FRAME_IND（bit6）', [('move', 'cr4', 'f2', 'frame', O), ('hw', 'f2'), ('chip', 'INTSTATUS bit6 = 1')]),
        (2.6, 'INTSTATUS & HOSTINTMASK ≠ 0 → 芯片在中断周期把 DAT1 拉低', [('dat1',), ('chip', 'CCCR 0x05 bit1 = 1')]),
        (2.6, 'Arasan 检测到 DAT1 低，锁存 INTERRUPT.CARD_INT（bit8）', [('dat1',), ('hw', 'arasan'), ('reg', 'INTERRUPT[8] = 1')]),
        (2.6, 'IRPT_EN[8]=1 → GIC → IRQ 62 → devintr → arasan_sdio_irq', [('dat1',), ('move', 'arasan', 'irq', 'IRQ 62', R), ('sw', 'irq')]),
        (2.8, '顶半部：EN=0、MASK=0（rpi3-lock 7e999b7）、写 1 清；不碰 SDIO 总线', [('dat1',), ('reg', 'EN=0 MASK=0 清'), ('sw', 'irq')]),
        (2.8, 'brcmfmac_sdio_irq → napi_schedule → queue_work(brcmf0_wq)：🔒 napi 🔒 brcmf0_wq', [('move', 'irq', 'wq', 'napi_schedule', YEL_S), ('sw', 'wq')]),
    ],
    9: [
        (2.6, 'brcmf0_wq：napi_workfn → brcmf_napi_poll(budget 16)，🔒 bus->lock', [('sw', 'wq'), ('move', 'wq', 'arasan', 'poll', B), ('dat1',)]),
        (2.4, 'CMD52 R F0 0x05 INT_PENDING', [('cmd', 'CMD52 R 0x05', 'r'), ('hw', 'f0'), ('dat1',)]),
        (2.2, 'R5 = 0x02：F1 有中断（为 0 就是假中断，退出）', [('cmd', 'R5 = 02', 'l'), ('dat1',)]),
        (2.4, 'CMD53 R F1 INTSTATUS = 0x40（FRAME_IND）', [('dat', 'INTSTATUS 0x40', 'l'), ('hw', 'f1'), ('dat1',)]),
        (2.4, '写同值清除 → 芯片松开 DAT1', [('dat', '写 1 清', 'r'), ('hw', 'f1'), ('chip', 'INTSTATUS = 0')]),
        (2.6, 'CMD53 R F2：先读 64 B 拿 SDPCM 头，再读剩下的块', [('dat', 'SDPCM 帧', 'l'), ('hw', 'f2')]),
        (2.6, '按通道分流：ch0 → bus->ctl，ch1 → 事件，ch2 → EAPOL 或 net_rxq', [('sw', 'wq'), ('reg', 'chan 0 / 1 / 2')]),
        (2.8, '出队 → 放掉 bus->lock → net_rx_dev（协议栈可能马上回 ACK）', [('move', 'wq', 'net', 'net_rx_dev', P), ('sw', 'net')]),
    ],
    10: [
        (2.6, '调用者上下文（TCP 定时器 / write / NAPI 回 ACK）→ netdev_xmit_on → brcmfmac_xmit', [('sw', 'net')]),
        (2.6, '🔒 bus->lock，加 BCDC 头（flags=0x20）+ SDPCM 头（ch2, tx_seq）', [('move', 'net', 'arasan', 'xmit', P)]),
        (2.8, '等信用：window = (uint8)(tx_max − tx_seq) > 0 才能发', [('reg', 'tx_seq=0x2d tx_max=0x32'), ('hw', 'arasan')]),
        (2.4, 'CMD52 ×3 设窗口', [('cmd', 'CMD52 ×3', 'r')]),
        (2.8, 'CMD53 W F2：整块走块模式 + 零头字节模式（1500 B ≈ 3 块 512）', [('dat', 'ch2 以太网帧', 'r'), ('hw', 'f2')]),
        (2.6, '固件加 802.11 头、加密，发到空口', [('move', 'f2', 'cr4', 'frame', O), ('move', 'cr4', 'ap', '802.11', O)]),
        (2.6, '之后每个上行帧头 byte 9 带回新的 tx_max（发送信用）', [('dat', 'hdr[9] tx_max', 'l'), ('reg', 'tx_max=0x33')]),
    ],
    11: [
        (2.4, 'poll 继续：CMD52 R F0 0x05', [('sw', 'wq'), ('cmd', 'CMD52 R 0x05', 'r')]),
        (2.4, 'R5 = 0x00，读到 len=0：FIFO 空 → drained', [('cmd', 'R5 = 00', 'l'), ('chip', 'FIFO 空')]),
        (2.6, 'frames < 16 且收空 → napi_complete_done（missed=1 就再排一次）', [('sw', 'wq'), ('reg', 'scheduled = 0')]),
        (3.0, 'arasan_sdio_irq_complete：先清状态 → 开 MASK → 开 EN，回到中断模式', [('move', 'wq', 'arasan', 'irq_complete', G), ('reg', '清 → MASK=1 → EN=1')]),
        (2.8, '16 帧用完则保持 scheduled，重新排队，不开中断', [('sw', 'wq'), ('reg', 'budget 用完：不开中断')]),
        (3.0, '假中断（CCCR=0）连续 8 次 → irq_work 隔 1 tick 再开 CARD_INT（兜底）', [('sw', 'irq'), ('reg', 'irq_work +1 tick')]),
        (3.2, '拆除：brcmf_remove：ready=0 → sdio_release_irq → unregister_netdev → brcmf_free_bus', [('sw', 'boot'), ('sw', 'net'), ('reg', 'EN=0 MASK=0')]),
    ],
}


def panel(n, x0, y0):
    beats = STEP_BEATS.get(n)
    if not beats:
        return None
    return Panel(x0, y0, f's{n}').run(beats)
