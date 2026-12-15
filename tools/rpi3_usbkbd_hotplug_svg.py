#!/usr/bin/env python3
# Generates doc/readme/rpi3/images/usbkbd-hotplug.svg (see doc/readme/rpi3/usb-keyboard.md).
# Sequence diagram of plugging / unplugging a USB keyboard behind the hub in QEMU,
# drawn from doc/readme/rpi3/logs/qemu-usbkbd-hotplug.log (tools/qemu_usbkbd_run.py --hotplug)
# and the code paths in kernel/drivers/usb/host/dwc2.c.
import sys

W = 1920
BL, GR, OR, RD, PU, GY, TE = '#2f6fd0', '#2e9d5b', '#d07a1c', '#c0392b', '#8e44ad', '#555', '#16808a'
out = []


def esc(s):
    return s.replace('&', '&amp;').replace('<', '&lt;').replace('>', '&gt;')


def T(x, y, s, size=13, fill='#222', anchor='middle', bold=False, bg=False, mono=False):
    st = ' style="paint-order:stroke" stroke="#fafbfc" stroke-width="5" stroke-linejoin="round"' if bg else ''
    b = ' font-weight="bold"' if bold else ''
    f = ' font-family="Menlo,Consolas,monospace"' if mono else ''
    out.append(f'<text x="{x}" y="{y}" font-size="{size}" fill="{fill}" text-anchor="{anchor}"{b}{f}{st}>{esc(s)}</text>')


def rect(x, y, w, h, color, op=0.12, rx=6, dash=None, sw=1.3):
    d = f' stroke-dasharray="{dash}"' if dash else ''
    out.append(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="{rx}" fill="{color}" fill-opacity="{op}" '
               f'stroke="{color}" stroke-width="{sw}"{d}/>')


# ---- lanes -----------------------------------------------------------------
LANES = [
    ('HMP 监视器', 'QEMU：device_add / del', GY),
    ('usb-kbd', 'QEMU 设备 627:1', OR),
    ('Hub 409:55aa', '地址 1 · 口 1（=1.1）', PU),
    ('DWC2 硬件', 'ch7 Hub 中断 · ch0 控制', BL),
    ('IRQ 9 上半部', 'dwc2_irq → urb 完成回调', RD),
    ('dwc2_hub_wq', 'dwc2_hub_event_worker', TE),
    ('dwc2_init()', '整棵树重新枚举', GR),
    ('usbkbd / input', 'probe · remove · event0', '#7a5c2e'),
]
LX = [112 + i * 237 for i in range(len(LANES))]
LCOL = [c for _, _, c in LANES]
HEAD_Y = 172
TOP = HEAD_Y + 62


def arrow(y, a, b, label, color=None, dash=False, sub=None, mono=False):
    color = color or LCOL[a]
    x0, x1 = LX[a], LX[b]
    s = 1 if x1 > x0 else -1
    x0 += s * 7
    x1 -= s * 7
    d = ' stroke-dasharray="6 4"' if dash else ''
    out.append(f'<line x1="{x0}" y1="{y}" x2="{x1}" y2="{y}" stroke="{color}" stroke-width="2"{d}/>')
    out.append(f'<path d="M{x1},{y} l{-s * 10},-5 l0,10 z" fill="{color}"/>')
    T((x0 + x1) / 2, y - 7, label, size=12.5, fill='#222', bg=True, mono=mono)
    if sub:
        T((x0 + x1) / 2, y + 16, sub, size=11.5, fill='#666', bg=True, mono=True)


def act(y, lane, lines, color=None, w=226, span=1, x=None):
    """activation box on a lane (optionally spanning lanes to the right)."""
    color = color or LCOL[lane]
    h = 8 + 17 * len(lines)
    if x is None:
        x = LX[lane] - w / 2
    ww = w + (span - 1) * 237
    rect(x, y - 13, ww, h, color, op=0.13)
    for i, s in enumerate(lines):
        T(x + ww / 2, y + 3 + i * 17, s, size=12.5, fill='#222')
    return h


def num(y, n, color='#333'):
    out.append(f'<circle cx="26" cy="{y - 4}" r="11" fill="{color}"/>')
    T(26, y + 0.5, str(n), size=12, fill='#fff', bold=True)


def phase(y0, y1, title, color):
    rect(8, y0, W - 16, y1 - y0, color, op=0.04, rx=10, dash='8 5', sw=1.6)
    T(52, y0 + 24, title, size=16, fill=color, anchor='start', bold=True)


# ---- build rows (collect first so the phase heights are known) -----------
rows = []          # callables taking y
R = 38             # default row pitch


def row(fn, pitch=R):
    rows.append((fn, pitch))


# phase A: plug in
A = []
A.append((lambda y: (act(y, 3, ['ch7：IN ep1 每 255 帧发一次'], w=226),
                     act(y, 2, ['无变化 → NAK'], w=180),
                     T(LX[4], y + 3, '（NAK 不进 CPU：空闲时没有中断）', size=12, fill='#888')), 40))
A.append((lambda y: arrow(y, 0, 1, 'device_add usb-kbd,port=1.1,id=kbd0'), R))
A.append((lambda y: arrow(y, 1, 2, '口 1 连接（全速，D+ 上拉）', sub='PORT_CONNECTION=1, C_CONNECTION=1'), 46))
A.append((lambda y: (arrow(y, 3, 2, 'IN ep1', dash=True),), 30))
A.append((lambda y: arrow(y, 2, 3, 'DATA 02 00 → 位图 bit1 = 口 1 有变化', sub='HCINT7=3 (XFERCOMPL|CHHLTD)'), 46))
A.append((lambda y: arrow(y, 3, 4, 'GINTSTS.HCHINT, HAINT bit7'), R))
A.append((lambda y: arrow(y, 4, 5, 'urb_complete: changes=0x2 → queue_work', sub='dwc2_hub_urb_complete()'), 46))
A.append((lambda y: arrow(y, 5, 2, 'ch0 GET_STATUS(口1)', sub='a3 00 00 00 01 00 04 00', color=TE), 46))
A.append((lambda y: arrow(y, 2, 5, '01 01 01 00：status 0x0101 连接+供电，change 0x0001', dash=True), R))
A.append((lambda y: arrow(y, 5, 2, 'CLEAR_FEATURE(C_PORT_CONNECTION)', sub='23 01 10 00 01 00 00 00', color=TE), 46))
A.append((lambda y: act(y, 5, ['位图 0 → 2（≠ 旧值）', '“connected=0->2; reprobe”',
                               'HAINTMSK=0 · 注销子设备 · halt ch0–7'], w=300, x=LX[5] - 150), 66))
A.append((lambda y: arrow(y, 5, 6, '调用 dwc2_init()', color=TE), R))
A.append((lambda y: act(y, 6, ['固件 SET_POWER_STATE · CSFTRST', '根口 HPRT0：PWR → RST 50 ms → ENA',
                               'Hub 地址 0→1 · SET_CONFIG · PORT_POWER×8'], w=330, x=LX[6] - 165), 66))
A.append((lambda y: arrow(y, 6, 2, '逐口 GET_STATUS：口 1 = 01 01 01 00', color=GR), R))
A.append((lambda y: arrow(y, 6, 2, 'SET_FEATURE(PORT_RESET, 口1)', sub='23 03 04 00 01 00 00 00', color=GR), 46))
A.append((lambda y: arrow(y, 2, 1, '口 1 复位（SE0 10 ms 级）→ 使能'), R))
A.append((lambda y: arrow(y, 2, 6, '03 01 13 00：status 0x0103 +ENABLE，change 0x0013', dash=True), R))
A.append((lambda y: arrow(y, 6, 2, 'CLEAR C_PORT_CONNECTION · CLEAR C_PORT_RESET', sub='23 01 10 … / 23 01 14 …', color=GR), 46))
A.append((lambda y: arrow(y, 6, 1, 'split（经 TT）地址 0：GET_DESCRIPTOR 8 → 18 → SET_ADDRESS 2', color=GR,
                          sub='12 01 00 02 … 27 06 01 00 → 627:1, mps 8'), 46))
A.append((lambda y: arrow(y, 6, 1, '地址 2：配置描述符 9 → 34 B → SET_CONFIGURATION 1', color=GR,
                          sub='class 3/1/1 boot keyboard, ep1 IN mps 8 bInterval 10'), 46))
A.append((lambda y: arrow(y, 6, 7, 'usb_device_register → usb_match → probe', color=GR), R))
A.append((lambda y: act(y, 7, ['usbkbd_probe：', 'SET_PROTOCOL(boot)', 'SET_IDLE(0) · event0 注册'], w=226), 66))
A.append((lambda y: arrow(y, 7, 3, 'usb_submit_urb → ch6 SSPLIT addr 2 ep1（每 10 帧）', color=LCOL[7]), R))
A.append((lambda y: act(y, 6, ['dwc2_start_hub_monitor：', 'ch7 URB 一个周期后重新挂上'], w=232), 50))
A.append((lambda y: arrow(y, 0, 1, 'sendkey … → echo hotplug-ok 输出正常', dash=True), R))

# phase B: unplug
B = []
B.append((lambda y: arrow(y, 0, 1, 'device_del kbd0'), R))
B.append((lambda y: arrow(y, 1, 2, '口 1 断开', sub='CONNECTION=0 · ENABLE=0 · C_CONNECTION=C_ENABLE=1'), 46))
B.append((lambda y: arrow(y, 2, 3, 'ch7 IN ep1 → DATA 02 00', sub='HCINT7=3'), 46))
B.append((lambda y: arrow(y, 3, 5, 'IRQ 9 → urb_complete changes=0x2 → queue_work', color=RD), R))
B.append((lambda y: arrow(y, 5, 2, 'GET_STATUS(口1)', color=TE), 30))
B.append((lambda y: arrow(y, 2, 5, '00 01 03 00：status 0x0100 只剩供电，change 0x0003', dash=True), R))
B.append((lambda y: arrow(y, 5, 2, 'CLEAR C_PORT_CONNECTION · CLEAR C_PORT_ENABLE', sub='23 01 10 … / 23 01 11 …', color=TE), 46))
B.append((lambda y: act(y, 5, ['位图 2 → 0：“connected=2->0; reprobe”', 'HAINTMSK=0 先关通道中断，再注销'],
                        w=300, x=LX[5] - 150), 50))
B.append((lambda y: arrow(y, 5, 7, 'usb_device_unregister → usbkbd_remove', color=TE), R))
B.append((lambda y: act(y, 7, ['kill ch6 URB · 释放 report[8]', '“event0 disconnected”'], w=232), 50))
B.append((lambda y: arrow(y, 5, 6, 'halt ch0–7 → dwc2_init()', color=TE), R))
B.append((lambda y: act(y, 6, ['重新枚举 Hub，再扫 8 个口：', '空口每口 GET_STATUS 最多 50 次 × 10 ms',
                               '≈ 0.5 s/口，8 口 ≈ 4 s、约 400 次控制传输', '→ “no supported USB child”',
                               '→ ch7 URB 重新挂上'], w=330, x=LX[6] - 165), 100))

# phase C: plug in again
C = []
C.append((lambda y: arrow(y, 0, 1, 'device_add … id=kbd1（落在上面的空口扫描期间，扫到口 6）'), R))
C.append((lambda y: arrow(y, 1, 2, '口 1 连接', sub='Hub 锁存 C_CONNECTION=1：事件不会丢'), 46))
C.append((lambda y: act(y, 6, ['口 1 已经扫过，本轮看不到', '扫描结束 → ch7 URB 挂上'], w=232), 50))
C.append((lambda y: arrow(y, 2, 3, '第一次 IN ep1 就拿到 DATA 02 00', sub='→ IRQ 9 → worker → reprobe'), 46))
C.append((lambda y: act(y, 3, ['之后与 Ⓐ 第 8–25 步完全相同：键盘再次可用，echo 再次输出'], w=226, span=5), 34))


def height(rs):
    return sum(p for _, p in rs)


PH_PAD_TOP, PH_PAD_BOT, PH_GAP = 46, 14, 18
yA0 = TOP
yA1 = yA0 + PH_PAD_TOP + height(A) + PH_PAD_BOT
yB0 = yA1 + PH_GAP
yB1 = yB0 + PH_PAD_TOP + height(B) + PH_PAD_BOT
yC0 = yB1 + PH_GAP
yC1 = yC0 + PH_PAD_TOP + height(C) + PH_PAD_BOT
NOTE_Y = yC1 + 30
H = NOTE_Y + 300

out.append(f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" viewBox="0 0 {W} {H}" '
           f'font-family="\'PingFang SC\',\'Hiragino Sans GB\',\'Noto Sans CJK SC\',\'Helvetica Neue\',Arial,sans-serif" font-size="13">')
out.append(f'<rect width="{W}" height="{H}" fill="#fafbfc"/>')
T(W / 2, 40, 'QEMU 里热插拔 USB 键盘：Hub 状态变化中断（ch7）→ 工作队列 → 整棵树重新枚举', size=23, fill='#111', bold=True)
T(W / 2, 68, '拓扑：DWC2 根口 → usb-hub 409:55aa（地址 1，8 口，全速）→ 口 1 usb-kbd 627:1（全速，split 经 TT）。'
  '数据取自 logs/qemu-usbkbd-hotplug.log（USBKBD_TRACE=2，QEMU 11.0.0）', size=14, fill='#555')
T(W / 2, 92, 'tools/qemu_usbkbd_run.py --hotplug：插入 → 打字 → 拔出 → 再插入 → 再打字。'
  '实线 = 请求 / 事件，虚线 = 应答；灰色等宽字 = 线上 SETUP 字节', size=14, fill='#555')

phase(yA0, yA1, 'Ⓐ 插入（device_add）', OR)
phase(yB0, yB1, 'Ⓑ 拔出（device_del）', RD)
phase(yC0, yC1, 'Ⓒ 再插入（device_add，碰上空口扫描）', PU)

# lane headers and lifelines (lifelines first so everything draws on top)
for i, (t, s, c) in enumerate(LANES):
    out.append(f'<line x1="{LX[i]}" y1="{HEAD_Y + 46}" x2="{LX[i]}" y2="{yC1}" stroke="{c}" '
               f'stroke-opacity="0.45" stroke-width="1.5" stroke-dasharray="3 5"/>')
for i, (t, s, c) in enumerate(LANES):
    rect(LX[i] - 108, HEAD_Y - 30, 216, 52, c, op=0.16, rx=8, sw=1.6)
    T(LX[i], HEAD_Y - 9, t, size=15, fill='#111', bold=True)
    T(LX[i], HEAD_Y + 11, s, size=12, fill='#555')
# software/hardware divider over the headers
T((LX[3] + LX[4]) / 2, HEAD_Y - 40, '硬件 ⟵ │ ⟶ 软件（xv6 内核）', size=12.5, fill='#777')
out.append(f'<line x1="{(LX[3] + LX[4]) / 2}" y1="{HEAD_Y - 34}" x2="{(LX[3] + LX[4]) / 2}" y2="{HEAD_Y + 24}" '
           f'stroke="#999" stroke-width="1.2"/>')


def draw(rs, y0, color, start=1):
    y = y0 + PH_PAD_TOP + 14
    for k, (fn, pitch) in enumerate(rs):
        num(y, start + k, color)
        fn(y)
        y += pitch


draw(A, yA0, OR)
draw(B, yB0, RD)
draw(C, yC0, PU)

# ---- notes -------------------------------------------------------------------
NW = (W - 16 - 2 * 20) / 3
cols = [
    ('Hub 口状态 4 字节（GET_STATUS 返回）', PU, [
        'wPortStatus（低 16 位）：',
        '  bit0 CONNECTION · bit1 ENABLE · bit4 RESET',
        '  bit8 POWER · bit9 LOW_SPEED · bit10 HIGH_SPEED',
        'wPortChange（高 16 位）：',
        '  bit0 C_CONNECTION · bit1 C_ENABLE · bit4 C_RESET',
        '插入 01 01 01 00 · 复位后 03 01 13 00',
        '拔出 00 01 03 00（ENABLE 掉了，多一个 C_ENABLE）',
        'change 位不清掉，ep1 会一直报这个口',
    ]),
    ('xv6 与 Linux hub_event 的差别', TE, [
        '检测：两者一样，靠 Hub ep1 的状态变化位图，',
        '  空闲时只有 NAK，不轮询 GET_STATUS',
        '处理：xv6 只要位图变了就 dwc2_init() 整树重来，',
        '  Hub、usbnet、键盘全部重新枚举',
        'Linux：hub_port_connect_change() 只处理变化的口，',
        '  其他口上的设备不受影响',
        '先 HAINTMSK=0 再 remove：防止别的 CPU',
        '  在 ch6 快路径上用到正被释放的键盘 URB',
    ]),
    ('QEMU 与真机的差别', GY, [
        'device_add/del 是瞬间的：没有触点抖动，',
        '  也没有 100 ms 的上电 / 去抖等待需求',
        'QEMU 不模拟 TT 握手：split 直接给数据',
        '  （HCINT=3）或 NAK，没有 NYET / 线上 ACK',
        '空口扫描 50×10 ms 是 xv6 的等待循环，',
        '  真机 LAN7515 上同样耗时',
        '单步：make qemu-gdb，断点 dwc2_hub_urb_complete',
        '  / dwc2_hub_event_worker，再手动 device_add',
    ]),
]
for i, (title, c, lines) in enumerate(cols):
    x = 8 + i * (NW + 20)
    rect(x, NOTE_Y, NW, 262, c, op=0.07, rx=10, sw=1.4)
    T(x + 18, NOTE_Y + 30, title, size=15.5, fill=c, anchor='start', bold=True)
    for k, s in enumerate(lines):
        ind = 22 if s.startswith('  ') else 0
        T(x + 18 + ind, NOTE_Y + 60 + k * 25, s.strip(), size=13.5, fill='#222', anchor='start')

out.append('</svg>')
path = sys.argv[1] if len(sys.argv) > 1 else 'doc/readme/rpi3/images/usbkbd-hotplug.svg'
with open(path, 'w') as f:
    f.write('\n'.join(out) + '\n')
print(path, W, H)
