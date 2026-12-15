#!/usr/bin/env python3
# Generates doc/readme/rpi3/images/usbkbd-poll-hw.svg (see doc/readme/rpi3/usb-keyboard.md, step 6).
# One interrupt-IN poll of the low-speed keyboard on channel 6, drawn on the hardware it crosses:
# A53 <-> interconnect <-> DWC2 (AHB slave registers / AHB master DMA / IRQ line) <-> UTMI+/PHY
# <-> 480 Mb/s pair <-> LAN7515 hub TT <-> 1.5 Mb/s pair <-> keyboard.
# Register values from logs/pi3bplus-usbkbd-bytes-trace2.log; code in kernel/drivers/usb/host/dwc2.c
# (dwc2_interrupt_rx_start, dwc2_interrupt_rx_irq_fast, dwc2_irq) and kernel/arch/arm64/bcm2837.c.
import sys

W, H = 1800, 1640
BL, GR, OR, RD, PU, GY, TE, BR = '#2f6fd0', '#2e9d5b', '#d07a1c', '#c0392b', '#8e44ad', '#555', '#16808a', '#7a5c2e'
out = []


def esc(s):
    return s.replace('&', '&amp;').replace('<', '&lt;').replace('>', '&gt;')


def T(x, y, s, size=13, fill='#222', anchor='middle', bold=False, bg=False, mono=False):
    st = ' style="paint-order:stroke" stroke="#fafbfc" stroke-width="5" stroke-linejoin="round"' if bg else ''
    b = ' font-weight="bold"' if bold else ''
    f = ' font-family="Menlo,Consolas,monospace"' if mono else ''
    out.append(f'<text x="{x}" y="{y}" font-size="{size}" fill="{fill}" text-anchor="{anchor}"{b}{f}{st}>{esc(s)}</text>')


def box(x, y, w, h, color, title=None, sub=None, op=0.10, rx=8, sw=1.6, dash=None):
    d = f' stroke-dasharray="{dash}"' if dash else ''
    out.append(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="{rx}" fill="{color}" fill-opacity="{op}" '
               f'stroke="{color}" stroke-width="{sw}"{d}/>')
    if title:
        T(x + w / 2, y + 22, title, size=15, fill='#111', bold=True)
    if sub:
        T(x + w / 2, y + 40, sub, size=12, fill='#555')


def lines(x, y, rows, size=12.5, pitch=18, anchor='start', mono=False, fill='#222'):
    for i, s in enumerate(rows):
        T(x, y + i * pitch, s, size=size, fill=fill, anchor=anchor, mono=mono)


def path(d, color, w=2.6, dash=None, head=True):
    da = f' stroke-dasharray="{dash}"' if dash else ''
    mk = f' marker-end="url(#a{color[1:]})"' if head else ''
    out.append(f'<path d="{d}" fill="none" stroke="{color}" stroke-width="{w}" stroke-linejoin="round"{da}{mk}/>')


def badge(x, y, n, color):
    out.append(f'<circle cx="{x}" cy="{y}" r="13" fill="{color}" stroke="#fff" stroke-width="2"/>')
    T(x, y + 4.5, n, size=13.5, fill='#fff', bold=True)


out.append(f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" viewBox="0 0 {W} {H}" '
           f'font-family="\'PingFang SC\',\'Hiragino Sans GB\',\'Noto Sans CJK SC\',\'Helvetica Neue\',Arial,sans-serif" font-size="13">')
out.append('<defs>')
for c in (BL, GR, OR, RD, PU, GY, TE, BR):
    out.append(f'<marker id="a{c[1:]}" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="7" markerHeight="7" '
               f'orient="auto-start-reverse"><path d="M0,0 L10,5 L0,10 z" fill="{c}"/></marker>')
out.append('</defs>')
out.append(f'<rect width="{W}" height="{H}" fill="#fafbfc"/>')
T(W / 2, 40, '步骤 6 的一次轮询画在硬件上：ch6 中断 IN（真机 3B+，低速键盘经 LAN7515 TT）', size=23, fill='#111', bold=True)
T(W / 2, 68, '① 寄存器布防 → ②③ 线上 SSPLIT / 快路径中断 → ④ TT 在低速线上问键盘 → ⑤ CSPLIT 取结果 → ⑥ DMA 写 DDR → ⑦ 中断线 → ⑧ 下半部 / 10 ms 后重来',
  size=14, fill='#555')

# ---------------- blocks ----------------
# CPU side
box(40, 110, 290, 220, GY, 'Cortex-A53 core0', 'EL1 · xv6 内核')
lines(58, 175, ['el1_irq 向量 → arch_irq()', '  → dwc2_irq()（上半部）',
                'system_wq → 下半部：读 HCINT6', 'dc ivac report[8]（DMA 后失效）',
                'dwc2_periodic_wq：NAK 后 1 jiffy', '  = 10 ms 再布防'], size=12.5, pitch=21)

box(40, 395, 290, 108, RD, '本地中断控制器 0x4000_0000', 'BCM2836 local intc')
lines(58, 457, ['GPU_INT_ROUTE (+0x0c) → core0', 'CORE_IRQ_SOURCE(0) (+0x60) bit8 = GPU'],
      size=12, pitch=20, mono=False)

box(40, 540, 290, 118, RD, 'ARMCTRL 0x3F00_B200', 'VideoCore 外设中断汇总')
lines(58, 602, ['ENABLE_IRQS_1 (+0x210) bit9 = DWC2', 'IRQ_PENDING_1 (+0x204) bit9 置 1', '（xv6：DWC2_IRQ = 9）'],
      size=12, pitch=19)

# interconnect + DDR
box(370, 110, 600, 50, GY, None, op=0.12)
T(670, 141, 'AXI 互连 · ARM→VC 地址桥（PA 0x3F98_0000 ↔ 总线 0x7E98_0000）', size=13.5, fill='#222', bold=True)
box(370, 200, 250, 130, OR, 'DDR（SDRAM）', None)
lines(386, 252, ['report[8] @ PA 0x003D_E080', 'DMA 用总线地址 0xC03D_E080', '= 0xC000_0000 | V2P(buf)',
                 '映射：Normal 可缓存'], size=12.5, pitch=19)

# DWC2
DX, DY, DW, DH = 660, 190, 650, 552
box(DX, DY, DW, DH, BL, None, op=0.05, sw=2.2)
T(DX + DW / 2, DY + DH - 14, 'DWC2 OTG 主控 @ PA 0x3F98_0000（Device-nGnRnE 映射）', size=16, fill='#111', bold=True)
# AHB slave register file
box(DX + 16, DY + 40, 330, 262, BL, 'AHB 从口：ch6 寄存器组', '0x3F98_05C0 起，每通道 0x20', op=0.10)
lines(DX + 30, DY + 104, [
    'HCCHAR6   +5C0  810e8808',
    '  CHENA · addr 4 · ep1 IN',
    '  中断型 · LSPDDEV · mps 8',
    'HCSPLT6   +5C4  8000c083',
    '  SPLTENA · 全部 · hub 1 · 口 3',
    '  CSPLIT 时 +bit16 → 8001c083',
    'HCINT6    +5C8  22 / 12 / 23',
    'HCINTMSK6 +5CC  XFERCOMPL|CHHLTD|NAK|ACK…',
    'HCTSIZ6   +5D0  00080008（8 B,1 包,DATA0）',
    'HCDMA6    +5D4  c03de080',
], size=11.8, pitch=19.5, mono=True)
# global regs
box(DX + 16, DY + 316, 330, 190, RD, '中断汇总（全局寄存器）', None, op=0.08)
lines(DX + 30, DY + 362, [
    'HCINT6 & HCINTMSK6 ≠ 0',
    '  → HAINT +414 bit6 (=0x40)',
    '  & HAINTMSK +418 bit6',
    '  → GINTSTS +014 bit25 HCHINT',
    '  & GINTMSK bit25',
    '  & GAHBCFG.GLBL_INTR_EN → 中断线',
    'HFNUM +408：帧号/微帧（等 2 微帧）',
], size=11.8, pitch=19.5, mono=True)
# DMA / FIFO / protocol engine
box(DX + 366, DY + 40, 268, 84, OR, 'AHB 主口（DMA）', '按 HCDMA6 读写 DDR', op=0.10)
T(DX + 500, DY + 106, 'GAHBCFG.DMA_EN', size=12, fill='#555', mono=True)
box(DX + 366, DY + 140, 268, 70, GY, '数据 FIFO', '8 字节报告暂存', op=0.08)
box(DX + 366, DY + 226, 268, 110, TE, '协议引擎 + 帧定时器', None, op=0.10)
lines(DX + 380, DY + 278, ['按 HCCHAR6/HCSPLT6 拼令牌', 'SSPLIT/CSPLIT + IN、校验 CRC',
                           '收 NAK/NYET/DATA → 写 HCINT6'], size=12, pitch=18)
box(DX + 366, DY + 352, 268, 70, PU, 'UTMI+ 接口', '并行 8/16 位 · 60/30 MHz', op=0.10)
box(DX + 366, DY + 436, 268, 70, PU, 'USB 2.0 PHY', 'NRZI · 位填充 · SYNC/EOP', op=0.10)

# hub + keyboard
HX = 1420
box(HX, 190, 340, 250, PU, 'LAN7515 Hub（3B+ 板载）', '高速 Hub · 地址 1', op=0.08)
box(HX + 20, 255, 300, 120, PU, 'TT（事务翻译器）', None, op=0.14)
lines(HX + 36, 300, ['收 SSPLIT：记下“问 addr4 ep1”', '在低速口上自己发 IN', '把结果存着，等 CSPLIT 来取',
                     'CSPLIT 来早了 → NYET'], size=12.5, pitch=18)
T(HX + 170, 410, '下游口 3（低速，1.5 Mb/s）', size=12.5, fill='#555')
box(HX, 560, 340, 150, OR, 'USB 键盘 2a7a:8a47', '低速 · addr 4 · ep1 IN mps 8 · bInterval 10', op=0.10)
lines(HX + 20, 625, ['有按键变化 → DATA0/1 8 字节', '无变化 → NAK', '收到数据后等 TT 回 ACK'], size=12.5, pitch=19)

# ---------------- wires ----------------
# interconnect <-> DWC2 slave (register access), DDR <-> interconnect, DWC2 master <-> interconnect
path('M330,170 L370,170', GY, w=3, head=False)
T(350, 188, 'AXI', size=11, fill='#777')
# ① CPU register writes: from core box down the interconnect into AHB slave
path(f'M470,160 L470,180 L{DX + 120},180 L{DX + 120},{DY + 40}', BL, w=3)
badge(500, 180, '①', BL)
T(560, 184, '', size=1)
# ⑥ DMA write: DWC2 master -> interconnect -> DDR
path(f'M{DX + 560},{DY + 40} L{DX + 560},150 L{DX + 560},160', OR, w=0.1, head=False)
path(f'M{DX + 500},{DY + 40} L{DX + 500},175 L640,175 L640,225 L620,225', OR, w=3)
badge(DX + 500, 175, '⑥', OR)
# FIFO <-> master, engine <-> FIFO, engine <-> UTMI <-> PHY
path(f'M{DX + 500},{DY + 140} L{DX + 500},{DY + 126}', OR, w=2)
path(f'M{DX + 500},{DY + 226} L{DX + 500},{DY + 212}', TE, w=2)
path(f'M{DX + 500},{DY + 336} L{DX + 500},{DY + 350}', PU, w=2)
path(f'M{DX + 500},{DY + 422} L{DX + 500},{DY + 434}', PU, w=2)
# engine reads channel regs (internal)
path(f'M{DX + 366},{DY + 270} L{DX + 346},{DY + 270}', TE, w=2)
T(DX + 356, DY + 262, '', size=1)
# HS pair: PHY -> hub
y_hs = DY + 471
path(f'M{DX + 634},{y_hs} L{HX - 40},{y_hs} L{HX - 40},330 L{HX + 18},330', PU, w=4)
out.append(f'<text x="{HX - 52}" y="520" font-size="13" fill="{PU}" font-weight="bold" text-anchor="middle" '
           f'transform="rotate(-90 {HX - 52} 520)" style="paint-order:stroke" stroke="#fafbfc" stroke-width="5">'
           f'D+/D− 高速 480 Mb/s · SSPLIT/CSPLIT + IN</text>')
badge(DX + 690, y_hs, '②', PU)
badge(HX - 40, 352, '⑤', PU)
# LS pair: hub port 3 -> keyboard
path(f'M{HX + 170},440 L{HX + 170},556', OR, w=4)
T(HX + 156, 490, 'D+/D− 低速 1.5 Mb/s', size=12.5, fill=OR, anchor='end', bg=True)
T(HX + 186, 508, 'IN → NAK 或 DATA → ACK', size=12, fill='#555', anchor='start', bg=True)
badge(HX + 170, 500, '④', OR)
# ⑦ IRQ line: DWC2 global regs -> ARMCTRL -> local intc -> core
path(f'M{DX + 16},{DY + 470} L600,{DY + 470} L600,600 L330,600', RD, w=3)
badge(630, DY + 470, '⑦', RD)
T(470, DY + 458, 'DWC2 中断线（电平）', size=12.5, fill=RD, bg=True)
path('M185,540 L185,505', RD, w=3)
T(195, 527, 'bit9 → GPU IRQ', size=11.5, fill=RD, anchor='start', bg=True)
path('M185,395 L185,332', RD, w=3)
T(195, 368, 'nIRQ → core0', size=11.5, fill=RD, anchor='start', bg=True)
badge(160, 365, '③', RD)
badge(300, 300, '⑧', GY)

# CPU -> AXI label for ①
T(520, 205, '', size=1)
T(470, 368, '', size=1)

# legend of colored paths
LY = 778
items = [(BL, '① CPU 经 AHB 从口写/读 ch6 寄存器（MMIO，不经 cache）'),
         (OR, '⑥ DWC2 经 AHB 主口 DMA 写 DDR（只在有报告时，8 字节）'),
         (RD, '③⑦ 中断线：DWC2 → ARMCTRL bit9 → 本地 intc → core0'),
         (PU, '②⑤ 高速线：DWC2 ↔ Hub TT（SPLIT 令牌 + IN）'),
         (OR, '④ 低速线：TT ↔ 键盘（普通低速 IN 事务）')]
for i, (c, s) in enumerate(items):
    x = 40 + (i % 3) * 590
    y = LY + (i // 3) * 26
    out.append(f'<line x1="{x}" y1="{y - 4}" x2="{x + 36}" y2="{y - 4}" stroke="{c}" stroke-width="4"/>')
    T(x + 46, y + 1, s, size=13, fill='#222', anchor='start')

# ---------------- step table ----------------
TY = 840
box(20, TY, W - 40, H - TY - 20, GY, None, op=0.03, rx=10, sw=1.2)
T(40, TY + 30, '一次轮询的逐步过程（真机；寄存器值取自 pi3bplus-usbkbd-bytes-trace2.log）', size=17, fill='#111',
  anchor='start', bold=True)
cols = [40, 110, 520, 1130]
T(cols[0], TY + 62, '步', size=13.5, fill='#666', anchor='start', bold=True)
T(cols[1], TY + 62, '走哪条硬件路径', size=13.5, fill='#666', anchor='start', bold=True)
T(cols[2], TY + 62, '寄存器 / 线上内容', size=13.5, fill='#666', anchor='start', bold=True)
T(cols[3], TY + 62, '代码', size=13.5, fill='#666', anchor='start', bold=True)
steps = [
    ('①', BL, 'CPU → AXI → DWC2 AHB 从口',
     ['HCINT6=3fff（清）· HCINTMSK6 · HCSPLT6=8000c083', 'HCDMA6=c03de080 · HCTSIZ6=00080008 · HAINTMSK|=0x40',
      '最后写 HCCHAR6=810e8808（bit31 CHENA = 开始）'],
     ['dwc2_interrupt_rx_start()', 'dwc2.c:865']),
    ('②', PU, '协议引擎 → UTMI+ → PHY → 480 Mb/s 线 → Hub TT',
     ['下一个微帧发 SSPLIT(hub 1, 口 3, S=1, ET=中断) + IN(addr 4, ep1)', '周期 SSPLIT 在线上没有握手包',
      'DWC2 发完自己置 HCINT6 = 0x22（ACK|CHHLTD）'],
     ['（纯硬件）', '']),
    ('③', RD, 'HCINT6 → HAINT → GINTSTS → IRQ 9 → core0',
     ['dwc2_irq 快路径：看到 ACK 且非 CSPLIT', '按 HFNUM 等到 SSPLIT 后 2 个微帧',
      '再写 HCSPLT6=8001c083（bit16 COMPSPLT）+ HCCHAR6.CHENA'],
     ['dwc2_interrupt_rx_irq_fast()', 'dwc2.c:1013（不 printf，守 125 µs）']),
    ('④', OR, 'Hub TT → 口 3 低速线 → 键盘',
     ['TT 在 1.5 Mb/s 线上发 IN(addr 4, ep1)', '键盘：无变化回 NAK；有变化回 DATA0/1 8 B，TT 回 ACK',
      '结果存在 TT 里，CPU 和 DWC2 都看不到这一段'],
     ['（纯硬件，与 ③ 同时）', '']),
    ('⑤', PU, 'DWC2 → 480 Mb/s 线 → Hub TT → 返回',
     ['CSPLIT + IN；TT 回：NYET（还没好）/ NAK / DATA 8 B', 'NYET → 同一帧内再发 CSPLIT，最多 3 次',
      'NAK → HCINT6=0x12（NAK|CHHLTD），DMA 0 字节'],
     ['dwc2_interrupt_rx_irq_fast()', 'NYET 分支 dwc2.c:1035']),
    ('⑥', OR, 'FIFO → AHB 主口 → AXI → DDR 0x003DE080',
     ['DATA 8 B 经 DMA 写到总线地址 c03de080', 'HCTSIZ6 剩余 0、PID 翻转（下次 40080008 = DATA1）',
      'HCINT6 = 0x23（XFERCOMPL|CHHLTD|ACK）'],
     ['（纯硬件）', '']),
    ('⑦', RD, 'DWC2 中断线 → ARMCTRL bit9 → 本地 intc → core0',
     ['IRQ_PENDING_1 bit9 · CORE_IRQ_SOURCE(0) bit8', 'dwc2_irq：GINTSTS.HCHINT、HAINT=0x40',
      'HAINTMSK &= ~0x40（屏蔽）→ schedule_work(system_wq)'],
     ['dwc2_irq()', 'dwc2.c:1941 · bcm2837.c:99']),
    ('⑧', GY, 'CPU 读 HCINT6 / 读 DDR',
     ['0x23：dc ivac report[8] → urb 完成 → usbkbd 差分', '0x12：释放 ch6，mod_delayed_work(periodic_wq, 1 jiffy)',
      '10 ms 后 retry_work → 回到 ①（DWC2 这里没有周期调度表）'],
     ['dwc2 下半部 · dwc2.c:1340–1410', 'dwc2_interrupt_retry_work()']),
]
y = TY + 92
for n, c, hw, regs, code in steps:
    out.append(f'<line x1="40" y1="{y - 18}" x2="{W - 40}" y2="{y - 18}" stroke="#ddd"/>')
    badge(60, y + 6, n, c)
    T(cols[1], y + 2, hw, size=13, fill=c, anchor='start', bold=True)
    lines(cols[2], y + 2, regs, size=12.5, pitch=19, mono=False)
    lines(cols[3], y + 2, code, size=12, pitch=19, mono=True, fill='#444')
    y += 3 * 19 + 26
T(40, y + 2, 'QEMU 区别：QEMU 不模拟 TT，没有 ②③⑤ 的 split 两段：SSPLIT 直接得到 HCINT6=0x12（NAK）或 0x03（数据），'
  '所以 manim 第 6 步图里 NAK 直接从“SSPLIT 在飞”出来；真机上 NAK 是 ⑤ CSPLIT 带回来的。', size=13, fill='#a33', anchor='start')

out.append('</svg>')
p = sys.argv[1] if len(sys.argv) > 1 else 'doc/readme/rpi3/images/usbkbd-poll-hw.svg'
with open(p, 'w') as f:
    f.write('\n'.join(out) + '\n')
print(p, W, H, 'table-end', y)
