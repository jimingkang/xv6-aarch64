#!/usr/bin/env python3
# Generates doc/readme/rpi3/images/dwc2-ahb-reg-control.svg (see doc/readme/rpi3/usb-hw-registers.md).
# Re-draws the "two AHB ports of DWC2" block diagram (A53 / VideoCore / memory controller,
# interconnect, AXI->AHB and AHB->AXI bridges, DWC2 slave + master port) and extends it downward:
# which register groups sit behind the AHB slave port, how a channel's registers become the
# SPLIT / IN / DATA / handshake packets on the wire, and how the result comes back through
# HCINT -> HAINT -> GINTSTS -> IRQ 9.  Values from logs/pi3bplus-usbkbd-bytes-trace2.log
# (Pi 3B+, low-speed keyboard behind the LAN7515 hub, address 4, channel 6).
import sys

W, H = 1700, 2370
BL, GR, OR, RD, PU, GY, TE, BR, YE = ('#2f6fd0', '#2e9d5b', '#d07a1c', '#c0392b', '#8e44ad', '#666',
                                      '#16808a', '#7a5c2e', '#b8860b')
out = []


def esc(s):
    return s.replace('&', '&amp;').replace('<', '&lt;').replace('>', '&gt;')


def T(x, y, s, size=13, fill='#222', anchor='middle', bold=False, bg=False, mono=False):
    st = ' style="paint-order:stroke" stroke="#fafbfc" stroke-width="5" stroke-linejoin="round"' if bg else ''
    b = ' font-weight="bold"' if bold else ''
    f = ' font-family="Menlo,Consolas,monospace"' if mono else ''
    out.append(f'<text x="{x}" y="{y}" font-size="{size}" fill="{fill}" text-anchor="{anchor}"{b}{f}{st}>{esc(s)}</text>')


def box(x, y, w, h, color, title=None, sub=None, op=0.10, rx=8, sw=1.5, dash=None, tsize=15):
    d = f' stroke-dasharray="{dash}"' if dash else ''
    out.append(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="{rx}" fill="{color}" fill-opacity="{op}" '
               f'stroke="{color}" stroke-width="{sw}"{d}/>')
    if title:
        T(x + w / 2, y + 23, title, size=tsize, fill='#111', bold=True)
    if sub:
        T(x + w / 2, y + 42, sub, size=12.5, fill='#555')


def rows(x, y, items, size=12.3, pitch=18.5, mono=True, fill='#222', anchor='start'):
    for i, s in enumerate(items):
        ind = 18 if s.startswith('  ') else 0
        T(x + ind, y + i * pitch, s.strip(), size=size, fill=fill, anchor=anchor, mono=mono)


def path(d, color, w=2.6, dash=None, head=True):
    da = f' stroke-dasharray="{dash}"' if dash else ''
    mk = f' marker-end="url(#a{color[1:]})"' if head else ''
    out.append(f'<path d="{d}" fill="none" stroke="{color}" stroke-width="{w}" stroke-linejoin="round"{da}{mk}/>')


def badge(x, y, n, color):
    out.append(f'<circle cx="{x}" cy="{y}" r="13" fill="{color}" stroke="#fff" stroke-width="2"/>')
    T(x, y + 4.5, n, size=13.5, fill='#fff', bold=True)


out.append(f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" viewBox="0 0 {W} {H}" '
           f'xml:space="preserve" font-family="\'PingFang SC\',\'Hiragino Sans GB\',\'Noto Sans CJK SC\',\'Helvetica Neue\',Arial,sans-serif" font-size="13">')
out.append('<defs>')
for c in (BL, GR, OR, RD, PU, GY, TE, BR, YE):
    out.append(f'<marker id="a{c[1:]}" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="7" markerHeight="7" '
               f'orient="auto-start-reverse"><path d="M0,0 L10,5 L0,10 z" fill="{c}"/></marker>')
out.append('</defs>')
out.append(f'<rect width="{W}" height="{H}" fill="#fafbfc"/>')
T(W / 2, 40, '寄存器怎样控制 USB 设备：沿 DWC2 的 AHB 从口 / 主口 / 中断线 一路画到键盘', size=24, fill='#111', bold=True)
T(W / 2, 68, '上半部按 dwc2_ahb_master_slave_ports.svg 的布局；下半部展开 DWC2 内部与 USB 线。'
  '实例：Pi 3B+，低速键盘 addr 4 经 LAN7515 Hub 口 3，通道 6（值取自 pi3bplus-usbkbd-bytes-trace2.log）',
  size=14, fill='#555')

# ================= upper half: SoC bus (the user's diagram) =================
box(250, 100, 310, 78, BL, 'A53 ×4（xv6）', 'AXI 主口 · str/ldr 访问寄存器', op=0.12)
box(760, 100, 300, 78, PU, 'VideoCore GPU', '总线主设备（固件、显示…）', op=0.10)
box(1250, 100, 390, 206, OR, '内存控制器 → DDR', '从设备（只被访问）', op=0.10)
box(250, 210, 310, 66, GY, 'ARM→VC 地址桥', 'PA 0x3F98_0000 → 总线 0x7E98_0000', op=0.10)
box(40, 200, 185, 96, RD, 'ARMCTRL', '0x3F00_B200', op=0.10)
T(132, 282, 'PENDING_1 bit9', size=12, fill='#333', mono=True)
rows(1266, 175, ['report[8] @ PA 0x003D_E080（总线 0xC03D_E080）', 'ctrl_buf：控制传输的 SETUP 8 字节 / 数据',
                 '', 'CPU 走 L1/L2 cache 访问这里；', 'DWC2 主口直达 DDR，看不到 cache 里的脏数据',
                 '→ 软件用 dc cvac / dc ivac 维护一致性'],
     size=12.3, mono=False)
box(240, 320, W - 280, 70, YE, None, op=0.12)
T(240 + (W - 280) / 2, 350, '片内互连（“VC 总线”）：按地址译码转发 + 多主仲裁', size=16, fill='#111', bold=True)
T(240 + (W - 280) / 2, 373, 'AXI 主干，外设侧经 AHB/APB 桥；0x7E98_xxxx 译码到 DWC2，0xC000_0000 起的总线地址直达 DDR（不经 L1/L2）',
  size=12.5, fill='#6b5200')
box(280, 430, 250, 50, GY, 'AXI→AHB 桥', None, op=0.10)
box(1220, 430, 250, 50, GY, 'AHB→AXI 桥', None, op=0.10)

path('M405,178 L405,208', GY)
path('M405,276 L405,318', GY)
path('M910,178 L910,318', PU)
path('M1445,320 L1445,308', OR)
path('M405,390 L405,428', BL, w=3)
badge(440, 408, '①', BL)
T(462, 413, 'CPU 读写寄存器（MMIO）', size=12.5, fill=BL, anchor='start', bold=True)
path('M1345,428 L1345,392', OR, w=3)
badge(1310, 408, '②', OR)
T(1288, 413, 'DMA 访问 DDR', size=12.5, fill=OR, anchor='end', bold=True)
# ③ IRQ: ARMCTRL -> A53
path('M132,200 L132,139 L248,139', RD, w=2.6, dash='7 4')
T(190, 130, 'nIRQ', size=12, fill=RD, bg=True)

# ================= DWC2 =================
DX, DY, DW, DH = 40, 520, W - 80, 840
box(DX, DY, DW, DH, TE, None, op=0.05, sw=2.2, rx=12)
T(60, DY + DH - 16, 'DWC2 USB 控制器（Synopsys IP）@ 0x3F98_0000', size=16, fill='#0d5a61', anchor='start', bold=True)
T(W - 60, DY + DH - 16, 'CPU 从不“发包”：只把一次事务写进寄存器，包由 DWC2 自己拼', size=15, fill='#0d5a61',
  anchor='end', bold=True)
path(f'M405,480 L405,{DY + 50}', BL, w=3)
path(f'M1345,{DY + 50} L1345,482', OR, w=3)

# --- AHB slave: register file
SX, SY, SW, SH = 60, DY + 52, 470, 520
box(SX, SY, SW, SH, BL, 'AHB 从口：寄存器（被访问）', '每个字段都是一根“控制线”或一个“状态位”', op=0.08)
groups = [
    ('全局（core）', [
        'GAHBCFG  +008  DMA_EN b5 · GLBL_INTR_EN b0',
        'GUSBCFG  +00C  FORCEHOST b29 → 主机模式',
        'GRSTCTL  +010  CSFTRST b0 软复位',
        'GINTSTS  +014  HCHINT b25 · CURMOD b0',
        'GINTMSK  +018  只开 HCHINT',
    ]),
    ('主机（host）', [
        'HCFG     +400  FS/LS PHY 时钟选择',
        'HFNUM    +408  帧号 / 微帧（定时用）',
        'HAINT    +414  哪个通道有事 b0–b7',
        'HAINTMSK +418  通道中断开关',
        'HPRT0    +440  100f = 连接·使能·供电',
        '  PWR b12 · RST b8 · ENA b2 · CONNSTS b0',
    ]),
    ('通道 n（+0x500 + 0x20·n，这里 n=6）', [
        'HCCHAR6   +5C0  810e8808  事务“是谁”',
        'HCSPLT6   +5C4  8000c083  经哪个 TT',
        'HCTSIZ6   +5D0  00080008  字节/包/PID',
        'HCDMA6    +5D4  c03de080  数据放哪',
        'HCINTMSK6 +5CC  关心哪些结果',
        'HCINT6    +5C8  22/12/23  结果（写 1 清）',
    ]),
]
y = SY + 76
for title, items in groups:
    T(SX + 16, y, title, size=13.5, fill=BL, anchor='start', bold=True)
    rows(SX + 16, y + 22, items, size=12, pitch=19)
    y += 22 + 19 * len(items) + 18

# --- interrupt line (left bottom)
IX, IY, IW, IH = 60, DY + 590, 470, 200
box(IX, IY, IW, IH, RD, '中断线（边带信号，不走 AHB）', None, op=0.08)
rows(IX + 18, IY + 54, [
    'HCINT6 & HCINTMSK6 ≠ 0 → HAINT b6 (=0x40)',
    'HAINT & HAINTMSK → GINTSTS.HCHINT b25',
    'GINTSTS & GINTMSK & GLBL_INTR_EN → 拉高',
    '→ ARMCTRL IRQ_PENDING_1 b9 → core0 nIRQ',
    'dwc2_irq：先关 HAINTMSK b6，再交下半部',
    '下半部读 HCINT6、写 1 清，决定下一步',
], size=12.3, pitch=23, mono=False)
path(f'M{IX},{IY + 100} L25,{IY + 100} L25,250 L38,250', RD, w=2.6, dash='7 4')
badge(25, IY + 40, '③', RD)

# --- channel / protocol engine (middle)
CX, CY, CW, CH = 560, DY + 52, 560, 420
box(CX, CY, CW, CH, TE, 'USB 主机通道 ch0–7 + 协议引擎', '把通道寄存器翻译成线上的包；ch6 = 键盘', op=0.08)
rows(CX + 18, CY + 78, [
    '写 HCCHAR6.CHENA (b31) = “开始”：引擎在下一个（微）帧取这个通道',
    '',
    '1. HCSPLT6.SPLTENA=1 → 先发 SPLIT 令牌（给 Hub 的 TT 看）',
    '     HUBADDR=1, PRTADDR=3, COMPSPLT b16=0/1 → SSPLIT/CSPLIT',
    '2. 再发 IN 令牌：ADDR ← DEVADDR=4，ENDP ← EPNUM=1',
    '     EPDIR=IN · EPTYPE=中断 · LSPDDEV=1 · MPS=8',
    '3. 收 DATA：PID 应为 HCTSIZ6.PID（DATA0 → 下次 DATA1）',
    '     数据进 FIFO → 经 AHB 主口写到 HCDMA6 指的地址',
    '     XFERSIZE 8 → 0，PKTCNT 1 → 0',
    '4. 结果写 HCINT6：ACK b5 · NAK b4 · NYET b6 · STALL b3',
    '     XACTERR b7 · XFERCOMPL b0 · CHHLTD b1（通道停了）',
    '',
    '中断端点 NAK 后硬件不自动重试：停通道、报 HCINT，由软件决定',
    '（xv6：NAK 后 10 ms 由 dwc2_periodic_wq 再布防）',
], size=12.3, pitch=20, mono=False)
box(CX, CY + 440, 560, 70, GY, '数据 FIFO', 'RX/TX 暂存：线速（480/12/1.5 Mb/s）与 AHB 解耦', op=0.08)
box(CX, CY + 530, 560, 80, PU, '根口（HPRT0）+ UTMI+ 接口', None, op=0.08)
T(CX + 280, CY + 575, 'PWR → VBUS 开关 · RST → PHY 在线上打 SE0 复位 · ENA 后才发 SOF/令牌', size=12.3, fill='#555')
T(CX + 280, CY + 596, '读回：CONNSTS（D+/D− 上拉检测）· SPD（高/全/低速）', size=12.3, fill='#555')

# --- AHB master (right top)
MX, MY, MW, MH = 1150, DY + 52, 490, 300
box(MX, MY, MW, MH, OR, 'AHB 主口（DMA）', '按 HCDMA 地址主动读写 DDR', op=0.08)
rows(MX + 18, MY + 78, [
    '前提：GAHBCFG.DMA_EN=1（缓冲 DMA 模式）',
    'IN：FIFO → 写 DDR[HCDMA6]，HCDMA 自增',
    'OUT/SETUP：读 DDR[HCDMA0] → FIFO → 线上',
    '地址是 VC 总线地址：0xC000_0000 | PA',
    '不经过 CPU cache，所以软件要：',
    '  发前 dc cvac（清）· 收后 dc ivac（失效）',
    '键盘：只有收到 DATA 才搬 8 字节；',
    '  NAK 时主口一个字节都不动',
], size=12.3, pitch=24, mono=False)
# control transfer example (right bottom)
box(MX, MY + 320, MW, 290, BR, '同一套寄存器做控制传输（ch0）', '枚举时：SETUP 阶段 = 主口从 DDR 读 8 字节', op=0.07)
rows(MX + 18, MY + 392, [
    'HCCHAR0  01020008  addr 4 · ep0 · 控制 · OUT',
    'HCCHAR0  01028008  同上，EPDIR=IN（数据阶段）',
    'HCTSIZ0  60080008  PID=SETUP(3) · 8 B · 1 包',
    'HCSPLT0  8000c083  同样经 TT（hub 1 口 3）',
    'HCDMA0   → ctrl_buf：80 06 00 01 00 00 12 00',
    '         = GET_DESCRIPTOR(设备, 18)',
    'Hub 本身是高速设备：访问 addr 1 时 HCSPLT0=0',
    'HPRT0 不参与：Hub 口复位靠 SET_FEATURE 请求',
], size=11.8, pitch=22.5)

# internal arrows
path(f'M{SX + SW},{CY + 150} L{CX - 2},{CY + 150}', BL, w=3)
T((SX + SW + CX) / 2, CY + 140, '字段', size=12, fill=BL, bg=True)
path(f'M{CX - 2},{CY + 330} L{SX + SW + 2},{CY + 330}', RD, w=2.4)
T((SX + SW + CX) / 2, CY + 320, 'HCINT', size=12, fill=RD, bg=True)
path(f'M{SX + SW - 60},{SY + SH} L{SX + SW - 60},{IY - 2}', RD, w=2.4)
path(f'M{CX + 135},{CY + 422} L{CX + 135},{CY + 438}', TE, w=2)
path(f'M{CX + 560},{CY + 475} L{MX - 18},{CY + 475} L{MX - 18},{MY + 150} L{MX - 2},{MY + 150}', OR, w=3)
T(MX - 26, CY + 400, 'FIFO↔主口', size=12, fill=OR, anchor='end', bg=True)
path(f'M{CX + 280},{CY + 512} L{CX + 280},{CY + 528}', PU, w=2)

# ================= below DWC2: PHY, wire, hub, keyboard =================
WY = DY + DH + 30
box(560, WY, 260, 80, PU, 'USB 2.0 PHY', '串行化 · NRZI · 位填充 · SYNC/EOP', op=0.10)
path(f'M{CX + 280},{CY + 610} L{CX + 280},{WY - 2}', PU, w=3)
box(980, WY, 330, 80, PU, 'LAN7515 Hub（地址 1，高速）', 'TT：替主机在低速口上做事务', op=0.10)
box(1400, WY, 240, 80, OR, '键盘（addr 4，低速）', 'ep1 IN · mps 8 · 10 ms', op=0.10)
path(f'M820,{WY + 40} L978,{WY + 40}', PU, w=4)
T(899, WY + 30, '480 Mb/s', size=12.5, fill=PU, bold=True, bg=True)
path(f'M1310,{WY + 40} L1398,{WY + 40}', OR, w=4)
T(1354, WY + 30, '1.5 Mb/s', size=12.5, fill=OR, bold=True, bg=True)
T(250, WY + 36, '从这里往下 CPU 看不见：', size=14, fill='#444', bold=True)
T(250, WY + 58, '只能通过上面的寄存器“描述”与“读结果”', size=13, fill='#444')

# ================= packets: register field -> wire field =================
PY = WY + 120
T(40, PY, '一次轮询的线上包，每个字段来自哪个寄存器（高速段 DWC2 ↔ TT；低速段 TT ↔ 键盘由 TT 自己发）', size=17,
  fill='#111', anchor='start', bold=True)


def packet(y, label, fields, note=None, color=PU):
    """fields: list of (width_px, text, src, color)."""
    T(40, y + 30, label, size=14, fill=color, anchor='start', bold=True)
    x = 260
    for wpx, txt, src, c in fields:
        out.append(f'<rect x="{x}" y="{y + 8}" width="{wpx}" height="34" fill="{c}" fill-opacity="0.16" '
                   f'stroke="{c}" stroke-width="1.3"/>')
        T(x + wpx / 2, y + 30, txt, size=12.3, fill='#111', mono=True)
        if src:
            T(x + wpx / 2, y + 60, src, size=11.5, fill=c)
        x += wpx
    if note:
        T(x + 14, y + 30, note, size=12.5, fill='#444', anchor='start')


g = '#999'
y = PY + 20
packet(y, '① SSPLIT 令牌', [
    (70, 'SYNC', '', g), (90, 'PID 78', 'SPLIT', g), (150, 'Hub 0000001', '← HCSPLT.HUBADDR=1', BL),
    (80, 'SC 0', 'HCSPLT b16', BL), (140, 'Port 0000011', '← HCSPLT.PRTADDR=3', BL),
    (80, 'S 1', '← LSPDDEV', TE), (50, 'E 0', '', g), (100, 'ET 11', '← EPTYPE=中断', TE),
    (80, 'CRC5', '引擎算', g)], '→ 周期 SSPLIT 无握手：DWC2 自置 HCINT6=0x22')
y += 84
packet(y, '② IN 令牌', [
    (70, 'SYNC', '', g), (90, 'PID 69', '← EPDIR=IN', TE), (150, 'ADDR 0000100', '← HCCHAR.DEVADDR=4', TE),
    (110, 'ENDP 0001', '← EPNUM=1', TE), (80, 'CRC5', '引擎算', g)],
    '紧跟 SPLIT 发出；CSPLIT 时同样再发一次')
y += 84
packet(y, '③ CSPLIT 令牌', [
    (70, 'SYNC', '', g), (90, 'PID 78', 'SPLIT', g), (150, 'Hub 0000001', '同上', BL),
    (80, 'SC 1', 'COMPSPLT=1', RD), (140, 'Port 0000011', '同上', BL), (80, 'S 1', '', TE),
    (50, 'E 0', '', g), (100, 'ET 11', '', TE), (80, 'CRC5', '', g)],
    '软件在 SSPLIT 后 2 微帧把 HCSPLT6 改成 8001c083 再置 CHENA')
y += 84
packet(y, '④ TT 返回', [
    (70, 'SYNC', '', g), (120, 'PID DATA0/1', '须等于 HCTSIZ.PID', OR), (260, '8 字节 HID 报告', '→ FIFO → 主口 → DDR[HCDMA6]', OR),
    (90, 'CRC16', '引擎校验', g)],
    '或 NAK（HCINT b4）/ NYET（b6）/ STALL（b3）')
y += 84
T(40, y + 26, '结果', size=14, fill=RD, anchor='start', bold=True)
rows(260, y + 26, [
    '有数据：HCINT6 = 0x23（XFERCOMPL b0 | CHHLTD b1 | ACK b5），HCTSIZ6 剩余 0，下次 PID = DATA1（40080008）',
    '无按键：HCINT6 = 0x12（NAK b4 | CHHLTD b1），主口不搬数据；两种情况都经 HAINT b6 → GINTSTS b25 → IRQ 9 通知 CPU',
], size=12.8, pitch=24, mono=False)

# ================= channel queue: who owns which channel, and the software queues ========
QY = y + 80
box(40, QY, W - 80, 400, TE, None, op=0.04, rx=12, sw=1.8)
T(60, QY + 30, '通道队列：8 个硬件通道怎么分给设备，ch6 怎样被请求表轮转，结果经哪些工作队列走到 sh', size=17,
  fill='#0d5a61', anchor='start', bold=True)
T(60, QY + 52, 'DWC2 这里没有周期调度表（不用 SOF 调度），每个通道一次只做一个事务；“队列”在软件里：请求表 + 工作队列',
  size=13, fill='#555', anchor='start')
# hardware channels: 2 rows x 4
chans = [
    ('ch0', '+500', '控制传输', '同步轮询 HCINT0', GR),
    ('ch1', '+520', 'usb-net 批量 OUT', '', GY),
    ('ch2', '+540', 'usb-net 批量 IN', '', GY),
    ('ch3', '+560', 'MT7601U 批量', '', GY),
    ('ch4', '+580', 'MT7601U 异步收', '', GY),
    ('ch5', '+5A0', 'MT7601U 批量', '', GY),
    ('ch6', '+5C0', '中断 IN：HID', '键盘 / 鼠标轮流用', BL),
    ('ch7', '+5E0', '中断 IN：Hub 状态', '热插拔位图', PU),
]
T(60, QY + 86, '硬件通道（寄存器组 HCCHARn… 在 0x500 + 0x20·n）', size=13.5, fill='#333', anchor='start', bold=True)
cw, chh = 126, 92
for i, (n, off, use, note, c) in enumerate(chans):
    cx = 60 + (i % 4) * (cw + 8)
    cy = QY + 100 + (i // 4) * (chh + 10)
    box(cx, cy, cw, chh, c, None, op=0.14 if c != GY else 0.08, rx=6, sw=1.6 if c != GY else 1.0)
    T(cx + 10, cy + 22, n, size=15, fill='#111', anchor='start', bold=True)
    T(cx + cw - 10, cy + 22, off, size=11.5, fill='#666', anchor='end', mono=True)
    T(cx + cw / 2, cy + 48, use, size=11.8, fill='#222')
    if note:
        T(cx + cw / 2, cy + 70, note, size=11, fill=c)
CH6 = (60 + 2 * (cw + 8), QY + 100 + chh + 10)   # top-left of ch6 cell
T(60, QY + 330, 'ch0 由调用者同步等待（control() 轮询 HCINT0）；', size=12.3, fill='#444', anchor='start')
T(60, QY + 350, 'ch6/ch7 是中断驱动的；ch1–5 归 usbnet / MT7601U 驱动。', size=12.3, fill='#444', anchor='start')

# request table interrupt_rx[4]
RX = 640
T(RX + 140, QY + 86, '请求表 interrupt_rx[4]（usb_lock 保护）', size=13.5, fill='#333', bold=True)
reqs = [('interrupt_rx[0]', '键盘·占 ch6', BL), ('interrupt_rx[1]', '空 / 鼠标', GY),
        ('interrupt_rx[2]', '空', GY), ('interrupt_rx[3]', '空', GY)]
for i, (a, b, c) in enumerate(reqs):
    ry = QY + 100 + i * 50
    box(RX, ry, 280, 42, c, None, op=0.12 if c != GY else 0.05, rx=6, sw=1.4)
    T(RX + 14, ry + 26, a, size=13, fill='#111', anchor='start', mono=True)
    T(RX + 270, ry + 26, b, size=12, fill=c if c != GY else '#888', anchor='end')
T(RX + 140, QY + 318, 'interrupt_rx_inflight = 0 · rotate 轮转公平分配', size=12.5, fill=BL, mono=False)
T(RX + 140, QY + 340, '键盘、鼠标各提交自己的 URB → pending=1', size=12, fill='#555')
T(RX + 140, QY + 358, 'ch6 空出来 → dwc2_interrupt_schedule_locked() 选下一个', size=12, fill='#555')
path(f'M{RX},{QY + 121} L612,{QY + 121} L612,{QY + 308} L{CH6[0] + cw / 2},{QY + 308} L{CH6[0] + cw / 2},{CH6[1] + chh + 2}',
     BL, w=2.6)
T(470, QY + 326, '布防：写 ch6 寄存器', size=11.5, fill=BL, anchor='start', bg=True)

# software queues (right)
QX = 980
T(QX + 320, QY + 86, '结果怎样一路交出去（上半部 → 工作队列）', size=13.5, fill='#333', bold=True)
qs = [
    (QX, QY + 100, 'IRQ 9 · dwc2_irq', '中断上下文：SSPLIT ACK / NYET 就地重布防', YE),
    (QX + 340, QY + 100, 'system_wq', 'dwc2_interrupt_urb_work：读 HCINT6', BL),
    (QX + 340, QY + 190, 'usbkbd_wq', 'usbkbd_irq_complete → usbkbd_rx_work', BL),
    (QX + 340, QY + 280, 'consoleintr / evdev', 'sh 读到字符 · /dev/input/event0', GR),
    (QX, QY + 190, 'dwc2_periodic_wq', 'retry_work：1 jiffy=10 ms → pending=1 再布防', TE),
    (QX, QY + 280, 'dwc2_hub_wq', 'ch7：retry_work / event_work（热插拔）', PU),
]
for x, yy, a, b, c in qs:
    box(x, yy, 320, 66, c, None, op=0.14, rx=8, sw=1.5)
    T(x + 160, yy + 27, a, size=14, fill='#111', bold=True)
    T(x + 160, yy + 50, b, size=11.8, fill='#555')
path(f'M{QX + 320},{QY + 133} L{QX + 338},{QY + 133}', YE, w=2.6)
path(f'M{QX + 500},{QY + 166} L{QX + 500},{QY + 188}', BL, w=2.6)
T(QX + 506, QY + 182, '0x23 有数据', size=11.5, fill=BL, anchor='start', bg=True)
path(f'M{QX + 500},{QY + 256} L{QX + 500},{QY + 278}', GR, w=2.6)
path(f'M{QX + 360},{QY + 166} L{QX + 360},{QY + 176} L{QX + 160},{QY + 176} L{QX + 160},{QY + 188}', TE, w=2.4)
T(QX + 260, QY + 170, '0x12 NAK', size=11.5, fill=TE, bg=True)
# periodic_wq -> back to request table / ch6 (re-arm)
path(f'M{QX},{QY + 223} L{RX + 300},{QY + 223} L{RX + 300},{QY + 130} L{RX + 282},{QY + 130}', TE, w=2.4, dash='6 4')
T(QX, QY + 372, '每次轮询最少 2 次 IRQ 9（真机：SSPLIT 后、CSPLIT 后）；QEMU 无 TT，只有 1 次。', size=12.3, fill='#444',
  anchor='start')

out.append('</svg>')
p = sys.argv[1] if len(sys.argv) > 1 else 'doc/readme/rpi3/images/dwc2-ahb-reg-control.svg'
with open(p, 'w') as f:
    f.write('\n'.join(out) + '\n')
print(p, W, H, 'end', QY + 400)
