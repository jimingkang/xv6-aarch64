#!/usr/bin/env python3
# Generates doc/readme/rpi3/images/usbkbd-ahb-path.svg (see doc/readme/rpi3/usb-hw-registers.md, section 10).
# One USB keyboard poll on the Pi 3B+, drawn on the DWC2 AHB slave/master port model:
# which bus or wire each step uses, from the A53 down to the keyboard and back into DDR.
import sys

W, H = 1800, 1640
out = []
BL, GR, RD, GY, OR, PU, CA = '#2f6fd0', '#2e9d5b', '#c0392b', '#666666', '#d07a1c', '#8e44ad', '#8a6d1f'


def esc(s):
    return s.replace('&', '&amp;').replace('<', '&lt;').replace('>', '&gt;')


def T(x, y, s, size=13, fill='#222', anchor='middle', bold=False, mono=False, bg=False):
    b = ' font-weight="bold"' if bold else ''
    f = ' font-family="Menlo,Consolas,monospace"' if mono else ''
    st = ' style="paint-order:stroke" stroke="#fafbfc" stroke-width="5" stroke-linejoin="round"' if bg else ''
    out.append(f'<text x="{x}" y="{y}" font-size="{size}" fill="{fill}" text-anchor="{anchor}"{b}{f}{st}>{esc(s)}</text>')


def box(x, y, w, h, color, title, lines=(), fill=None, tsize=16, lsize=13, mono_lines=False, align='middle'):
    out.append(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="8" fill="{fill or "#fff"}" stroke="{color}" stroke-width="1.6"/>')
    tx = x + w / 2 if align == 'middle' else x + 14
    T(tx, y + 26, title, size=tsize, fill=color, anchor=align, bold=True)
    for i, ln in enumerate(lines):
        T(tx, y + 50 + i * (lsize + 6), ln, size=lsize, fill='#333', anchor=align, mono=mono_lines)


def arrow(pts, color, width=2.4, dash=None, both=False):
    d = 'M' + ' L'.join(f'{x},{y}' for x, y in pts)
    da = f' stroke-dasharray="{dash}"' if dash else ''
    mid = color.lstrip('#')
    ms = f' marker-start="url(#s{mid})"' if both else ''
    out.append(f'<path d="{d}" fill="none" stroke="{color}" stroke-width="{width}"{da}{ms} marker-end="url(#e{mid})"/>')


def tag(x, y, label, color, w=150):
    out.append(f'<rect x="{x}" y="{y - 15}" width="{w}" height="21" rx="10" fill="{color}" opacity="0.14" stroke="{color}"/>')
    T(x + w / 2, y + 1, label, size=12.5, fill=color, bold=True)


out.append(f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" viewBox="0 0 {W} {H}" '
           f'font-family="\'PingFang SC\',\'Hiragino Sans GB\',\'Noto Sans CJK SC\',\'Helvetica Neue\',Arial,sans-serif" font-size="13">')
out.append('<defs>')
for c in (BL, GR, RD, GY, OR, PU, CA):
    m = c.lstrip('#')
    out.append(f'<marker id="e{m}" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto">'
               f'<path d="M0,0 L10,5 L0,10 z" fill="{c}"/></marker>')
    out.append(f'<marker id="s{m}" viewBox="0 0 10 10" refX="1" refY="5" markerWidth="7" markerHeight="7" orient="auto">'
               f'<path d="M10,0 L0,5 L10,10 z" fill="{c}"/></marker>')
out.append('</defs>')
out.append(f'<rect width="{W}" height="{H}" fill="#fafbfc"/>')
T(W / 2, 40, 'usbkbd 一次轮询走过的总线和连线：以 DWC2 的 AHB 从口 / 主口为骨架（Pi 3B+ 真机）', size=23, fill='#111', bold=True)
T(W / 2, 66, '寄存器和 DDR 在同一张 ARM 物理地址表里，但分别走 ① 从口 和 ② 主口；USB 包只在 DWC2 内部、UTMI+、PHY 和 D+/D− 上流动，不经过任何 AHB 口',
  size=14, fill='#666')

# ---------------- row 1: masters, IRQ controller, DDR ----------------
box(90, 100, 360, 84, BL, 'A53 ×4（xv6）', ['ldr/str 虚拟地址 0xFFFFFF80_3F98_05C0', '= 线性映射 PA + KERNBASE'])
box(90, 214, 360, 76, BL, 'ARM→VC 地址桥', ['PA 0x3F98_05C0 → 总线 0x7E98_05C0'])
box(640, 214, 230, 76, RD, '中断控制器', ['GPU IRQ 9 → A53'])
box(900, 100, 170, 84, '#5b4fc4', 'VideoCore', ['另一个总线主设备'])
box(1110, 92, 650, 206, GR, 'DDR（内存控制器后面）· Normal 写回缓存', [
    'PA 0x003D_E080  report[8]：② DMA 写入；CPU 读之前先 dc ivac',
    'SETUP / OUT 缓冲：CPU 写完先 dc cvac，② DMA 再读走',
    'interrupt_rx[4]、urb、usb_route[]：只有 CPU 访问',
    'CPU 看到 VA 0xFFFFFF80_003D_E080',
    'DWC2 看到总线地址 0xC03D_E080（DWC2_DMA_BUS）',
    '寄存器窗口 0x3F00_0000–0x3FFF_FFFF 不在这里',
], align='start', lsize=13.5)

# ---------------- row 3: interconnect ----------------
out.append(f'<rect x="90" y="330" width="1670" height="66" rx="10" fill="#fbf0de" stroke="#9a6a1b" stroke-width="1.6"/>')
T(1255, 358, '片内互连（“VC 总线”）：按地址译码转发 + 多主仲裁', size=17, fill='#7a4d0b', bold=True)
T(1255, 382, 'AXI 主干；0x7E98_xxxx 转给 DWC2 从口，0xC000_0000 起的别名转给内存控制器', size=13, fill='#8a5a14')

# ---------------- row 4: bridges ----------------
box(110, 432, 410, 56, BL, 'AXI → AHB 桥', [], tsize=15)
box(1340, 432, 400, 56, GR, 'AHB → AXI 桥', [], tsize=15)

# ---------------- DWC2 ----------------
out.append(f'<rect x="90" y="520" width="1670" height="290" rx="12" fill="#eef7f2" stroke="#1f7a55" stroke-width="2"/>')
T(925, 546, 'DWC2 USB 主机控制器（Synopsys HS OTG 2.80a，强制主机模式）', size=17, fill='#1f6b4b', bold=True)
box(110, 560, 410, 236, BL, 'AHB 从口 · 寄存器文件', [
    'GINTSTS     0x3F98_0014',
    'HFNUM       0x3F98_0408',
    'HAINT/MSK   0x3F98_0414/0418',
    'HCCHAR6     0x3F98_05C0',
    'HCSPLT6     0x3F98_05C4',
    'HCINT6      0x3F98_05C8',
    'HCINTMSK6   0x3F98_05CC',
    'HCTSIZ6     0x3F98_05D0',
    'HCDMA6      0x3F98_05D4',
], align='start', mono_lines=True, lsize=13)
box(560, 560, 380, 92, GY, '帧计时器', ['每 125 µs 一个 SOF，微帧 Y0..Y7', 'CPU 只能经 ① 读 HFNUM 看到它'])
box(560, 672, 380, 124, GY, '协议引擎（链路层）', ['按通道 6 寄存器组包：PID、ADDR/ENDP、', 'SPLIT 字段、CRC5/CRC16、DATA0/1', '判断握手 → 改写 HCINT6、拉中断'])
box(980, 560, 320, 236, GY, '数据 FIFO（片上 SRAM）', ['主口和协议引擎之间的缓冲', '', '8 字节报告在这里中转', '只有握手（NAK/NYET/ACK）', '时这里没有数据'])
box(1340, 560, 400, 236, GR, 'AHB 主口（DMA）', ['按 HCDMA6 = 0xC03D_E080', '= 0xC000_0000 | PA', '主动读写 DDR 0x003D_E080', '', 'GAHBCFG.DMA_EN 打开后才工作'])

# arrows inside DWC2
arrow([(520, 734), (560, 734)], GY)
arrow([(940, 734), (980, 734)], GY, both=True)
arrow([(1300, 678), (1340, 678)], GR, both=True)

# ① slave path
arrow([(270, 184), (270, 214)], BL)
arrow([(270, 290), (270, 330)], BL)
arrow([(270, 396), (270, 432)], BL)
arrow([(270, 488), (270, 560)], BL)
T(290, 418, '① CPU 读写寄存器：Device-nGnRnE，不进缓存、不重排', size=13, fill=BL, anchor='start', bold=True, bg=True)

# ② master path
arrow([(1540, 560), (1540, 488)], GR)
arrow([(1540, 432), (1540, 396)], GR)
arrow([(1540, 330), (1540, 298)], GR)
T(1520, 418, '② DMA 访问 DDR：只在有数据时动', size=13, fill=GR, anchor='end', bold=True, bg=True)

# VideoCore
arrow([(985, 184), (985, 330)], '#5b4fc4')

# ③ IRQ line: from DWC2 top edge up, hopping over the interconnect
out.append('<rect x="745" y="326" width="20" height="74" fill="#fbf0de"/>')
arrow([(755, 520), (755, 290)], RD, dash='7 4')
arrow([(640, 252), (600, 252), (600, 160), (450, 160)], RD, dash='7 4')
T(770, 470, '③ 中断线：一根电平信号，', size=13, fill=RD, anchor='start', bold=True, bg=True)
T(770, 490, '不经过互连，不带数据', size=13, fill=RD, anchor='start', bold=True, bg=True)

# ---------------- visibility boundary ----------------
out.append('<line x1="40" y1="830" x2="1760" y2="830" stroke="#999" stroke-width="1.5" stroke-dasharray="10 6"/>')
T(60, 824, '↑ CPU 地址空间能看到的：MMIO 寄存器 + DDR', size=13.5, fill='#555', anchor='start', bold=True)
T(60, 850, '↓ CPU 看不到：只能通过 DWC2 间接访问（USB 设备没有 CPU 地址）', size=13.5, fill='#555', anchor='start', bold=True)

# ---------------- UTMI+ and PHY ----------------
box(560, 866, 380, 90, GY, '④ UTMI+（片内并行接口）', ['8/16 位数据 + TxValid/RxValid/LineState', '一个时钟交一个字节，不是可寻址总线'])
box(1000, 866, 420, 90, GY, '④ USB 2.0 PHY（片内）', ['并串转换 · SYNC/EOP · 位填充 · NRZI', '高速 400 mV 差分 + 45 Ω 终端'])
arrow([(750, 796), (750, 866)], GY, both=True)
arrow([(940, 911), (1000, 911)], GY, both=True)

# ---------------- wires, hub, keyboard ----------------
box(600, 994, 410, 100, OR, 'LAN7515：Hub 地址 1', ['中继 + TT：收下 SSPLIT，在口 3 重发低速事务', 'CSPLIT 时交回 NYET / NAK / DATA'])
box(90, 994, 330, 100, PU, '键盘 地址 4（2a7a:8a47）', ['EP0 控制 · EP1 0x81 中断 IN', 'D− 上 1.5 kΩ 上拉 = 低速'])
arrow([(1210, 956), (1210, 1044), (1010, 1044)], OR, width=3, both=True)
T(1225, 1004, '⑤ D+/D− PCB 差分对 90 Ω', size=13, fill=OR, anchor='start', bold=True)
T(1225, 1024, '高速 480 Mb/s', size=13, fill=OR, anchor='start', bold=True)
arrow([(600, 1044), (420, 1044)], PU, width=3, both=True)
T(510, 1030, '⑥ 口 3 线缆', size=13, fill=PU, bold=True, bg=True)
T(510, 1068, '低速 1.5 Mb/s', size=13, fill=PU, bold=True, bg=True)

# legend
lx, ly = 1430, 980
out.append(f'<rect x="{lx}" y="{ly}" width="330" height="124" rx="8" fill="#fff" stroke="#ccc"/>')
for i, (lab, c) in enumerate([('① 从口（寄存器）', BL), ('② 主口（DMA）', GR), ('③ 中断线 IRQ 9', RD),
                              ('④ UTMI+ / PHY', GY), ('⑤ 高速差分线', OR), ('⑥ 低速线缆', PU)]):
    cx, cy = lx + 14 + (i % 2) * 165, ly + 26 + (i // 2) * 34
    out.append(f'<line x1="{cx}" y1="{cy - 4}" x2="{cx + 22}" y2="{cy - 4}" stroke="{c}" stroke-width="3"/>')
    T(cx + 28, cy, lab, size=12, fill=c, anchor='start', bold=True)

# ---------------- step table ----------------
ty = 1140
T(90, ty, '一次按下 \'l\' 的轮询：每一步走哪条路（寄存器值取自真机日志，报告字节取自通道队列视频步骤 4）',
  size=17, fill='#111', anchor='start', bold=True)
hy = ty + 30
out.append(f'<rect x="90" y="{hy - 20}" width="1670" height="28" fill="#eef1f5"/>')
for x, s in ((100, '#'), (140, '路径'), (330, '动作'), (1010, '寄存器 / 线上字节')):
    T(x, hy, s, size=13.5, fill='#333', anchor='start', bold=True)
rows = [
    ('1', [('① 从口', BL)], 'arm 通道 6：CPU 写 8 次、读 2 次，最后置 CHENA',
     'HCSPLT6=8000c083 HCDMA6=c03de080 HCTSIZ6=00080008 HCCHAR6=810e8808'),
    ('2', [('④⑤ PHY/高速', OR)], 'Y0：协议引擎组 SSPLIT + IN，经 UTMI+ 交给 PHY 串行发出',
     '78 [Hub1 Port3 S=1 ET=11 · CRC5 11000]  69 [ADDR4 EP1 · 11001]，各约 0.15 µs'),
    ('3', [('③ 中断线', RD)], '周期 SSPLIT 线上没有握手，DWC2 自己置 ACK 并拉 IRQ 9',
     'HCINT6=0x22（ACK | CHHLTD）'),
    ('4', [('① 从口', BL)], 'IRQ 快路径：读状态、清 HCINT6、忙等到 Y+2、改成 CSPLIT 再置 CHENA',
     'rd GINTSTS / HAINT / HCINT6 / HFNUM；wr HCSPLT6=8001c083（bit16 COMPSPLT）'),
    ('5', [('⑥ 低速', PU)], '同时 TT 在口 3 上跑低速事务，约 110 µs',
     '69 [4,1] → C3 00 00 0f 00 00 00 00 00 BF 0B → TT 回 D2'),
    ('6', [('⑤④ 高速/PHY', OR)], 'Y2：CSPLIT + IN，TT 交回 DATA0，经 PHY、UTMI+ 进入 FIFO',
     '78 [SC=1 · CRC5 00011] 69 → C3 + 8 字节 + CRC16'),
    ('7', [('② 主口', GR)], 'DMA：FIFO 里的 8 字节经 AHB→AXI 桥写进 DDR',
     '总线地址 0xC03DE080 → PA 0x003DE080，8 字节'),
    ('8', [('③ 中断线', RD)], '传输完成，再拉一次 IRQ 9',
     'HCINT6=0x23（XFERCOMPL | CHHLTD | ACK）'),
    ('9', [('① 从口', BL)], 'system_wq：读剩余长度和下一个 PID，释放通道 6',
     'HCTSIZ6 剩余 0、下一个 PID=DATA1；HAINTMSK 清 bit6'),
    ('10', [('CPU 缓存', CA)], 'dc ivac report[]，经缓存读 DDR → usbkbd_wq 解析出 \'l\'',
     '00 00 0f 00 00 00 00 00 → usage 0x0f → consoleintr / evdev'),
    ('11', [('① 从口', BL)], '过 bInterval（10 ms）重新提交，回到第 1 步',
     'HCTSIZ6=40080008（DATA1）'),
]
for i, (n, tags, act, val) in enumerate(rows):
    y = hy + 32 + i * 31
    if i % 2:
        out.append(f'<rect x="90" y="{y - 20}" width="1670" height="31" fill="#f3f5f8"/>')
    T(104, y, n, size=13.5, fill='#333', anchor='start', bold=True)
    for lab, c in tags:
        tag(140, y - 4, lab, c, w=170)
    T(330, y, act, size=13.5, fill='#222', anchor='start')
    T(1010, y, val, size=12.5, fill='#333', anchor='start', mono=True)
ny = hy + 32 + len(rows) * 31 + 14
T(90, ny, '没有按键时：第 5 步键盘回 NAK 5A（约 40 µs），第 6 步 TT 交回 NAK，HCINT6=0x12（NAK | CHHLTD）；第 7 步主口传 0 字节，第 10 步不发生，10 ms 后再从第 1 步开始。',
  size=13.5, fill='#444', anchor='start')
T(90, ny + 24, '每次轮询至少 2 次中断、约 20 次寄存器访问，主口只在有报告时搬 8 字节。CRC 按 USB 2.0 算法计算；UTMI+ 位宽未在实板上读 GHWCFG2 核实。',
  size=13, fill='#777', anchor='start')

out.append('</svg>')
open(sys.argv[1] if len(sys.argv) > 1 else 'doc/readme/rpi3/images/usbkbd-ahb-path.svg', 'w').write('\n'.join(out))
