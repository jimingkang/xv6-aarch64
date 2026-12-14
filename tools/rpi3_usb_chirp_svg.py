#!/usr/bin/env python3
# Generates doc/readme/rpi3/images/usb-chirp-timing.svg (see doc/readme/rpi3/usb-hw-registers.md).
# Not to scale: shows D+/D- during attach and bus reset for high/full/low-speed devices,
# tied to the hub port-status values in logs/pi3bplus-usbkbd-bytes-trace2.log.
import sys

W, H = 1600, 1290
X0 = 250
out = []
BL, GR, OR, RD, PU, GY = '#2f6fd0', '#2e9d5b', '#d07a1c', '#c0392b', '#8e44ad', '#555'


def esc(s):
    return s.replace('&', '&amp;').replace('<', '&lt;').replace('>', '&gt;')


def T(x, y, s, size=13, fill='#222', anchor='middle', bold=False, bg=False):
    st = ' style="paint-order:stroke" stroke="#fafbfc" stroke-width="5" stroke-linejoin="round"' if bg else ''
    b = ' font-weight="bold"' if bold else ''
    out.append(f'<text x="{x}" y="{y}" font-size="{size}" fill="{fill}" text-anchor="{anchor}"{b}{st}>{esc(s)}</text>')


def wave(base, segs, color, width=2.5):
    """segs: list of (x0, x1, height_px)."""
    d = f'M{segs[0][0]},{base - segs[0][2]}'
    prev = segs[0][2]
    for x0, x1, h in segs:
        if h != prev:
            d += f' L{x0},{base - h}'
        d += f' L{x1},{base - h}'
        prev = h
    out.append(f'<path d="{d}" fill="none" stroke="{color}" stroke-width="{width}" stroke-linejoin="miter"/>')


def vline(x, y0, y1, color='#bbb', dash='4 4'):
    out.append(f'<line x1="{x}" y1="{y0}" x2="{x}" y2="{y1}" stroke="{color}" stroke-dasharray="{dash}"/>')


def bracket(x0, x1, y, label, color=GY, size=12):
    out.append(f'<path d="M{x0},{y - 5} L{x0},{y} L{x1},{y} L{x1},{y - 5}" fill="none" stroke="{color}" stroke-width="1.3"/>')
    T((x0 + x1) / 2, y + 16, label, size=size, fill=color)


def bar(x0, x1, y, label, color, h=24):
    out.append(f'<rect x="{x0 + 2}" y="{y}" width="{x1 - x0 - 4}" height="{h}" rx="4" fill="{color}" opacity="0.16" stroke="{color}"/>')
    T((x0 + x1) / 2, y + 17, label, size=12.5, fill='#222')


def rowlabel(y, a, b=None, color='#222'):
    T(X0 - 20, y, a, size=15, fill=color, anchor='end', bold=True)
    if b:
        T(X0 - 20, y + 18, b, size=12, fill='#666', anchor='end')


FS, CH, HS = 60, 40, 20          # drawn heights: 3.3 V, ~800 mV chirp, ~400 mV HS

out.append(f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" viewBox="0 0 {W} {H}" '
           f'font-family="\'PingFang SC\',\'Hiragino Sans GB\',\'Noto Sans CJK SC\',\'Helvetica Neue\',Arial,sans-serif" font-size="13">')
out.append(f'<rect width="{W}" height="{H}" fill="#fafbfc"/>')
T(W / 2, 38, 'USB 连接与复位期间的 D+/D− 波形：高速 Chirp 握手 vs 全速 vs 低速（示意，不按比例）', size=22, fill='#111', bold=True)
T(W / 2, 64, '右侧端口状态值取自 Pi 3B+ 真机日志：Hub1 口1 接内置 Hub2（高速），Hub1 口3 接键盘（低速）', size=14, fill='#666')

# ---------------- panel A: high-speed device ----------------
seg_w = [60, 80, 170, 70, 220, 30, 350, 100, 160]
xs = [X0]
for w in seg_w:
    xs.append(xs[-1] + w)
s = xs                            # boundaries s[0]..s[9]
pa_top = 90
out.append(f'<rect x="20" y="{pa_top}" width="{W - 40}" height="590" rx="10" fill="#fff" stroke="{BL}" stroke-width="1.5"/>')
T(40, pa_top + 26, 'A. 高速设备（Hub2 / LAN7515 网卡这一类）：先装成全速，复位期间用 Chirp 升级', size=16, fill=BL, anchor='start', bold=True)

phases = ['断电', '① VBUS', '② 接上拉 → 全速 J', '③ 复位', '④ 设备 Chirp K', '', '⑤ 主机 K-J-K-J…', '⑥ 保持 SE0', '⑦ 高速空闲 / SOF']
for i, p in enumerate(phases):
    if p:
        T((s[i] + s[i + 1]) / 2, pa_top + 56, p, size=13, fill=BL, bold=True)
for x in s:
    vline(x, pa_top + 64, pa_top + 470)

y_vbus, y_dp, y_dm = pa_top + 130, pa_top + 230, pa_top + 330
rowlabel(y_vbus - 20, 'VBUS', '5 V')
rowlabel(y_dp - 20, 'D+', None, BL)
rowlabel(y_dm - 20, 'D−', None, RD)
wave(y_vbus, [(s[0], s[1], 0), (s[1], s[9], 45)], GY)
T(s[1] + 8, y_vbus - 52, '5 V', size=12, fill=GY, anchor='start')

# host chirp K/J sequence: first 3 pairs at 800 mV, then 2 pairs at 400 mV
kj = []
px = s[6]
step = 35
for i in range(10):
    amp = CH if i < 6 else HS
    kj.append((px, px + step, 'K' if i % 2 == 0 else 'J', amp))
    px += step
dp = [(s[0], s[2], 0), (s[2], s[3], FS), (s[3], s[6], 0)]
dm = [(s[0], s[4], 0), (s[4], s[5], CH), (s[5], s[6], 0)]
for x0, x1, kind, amp in kj:
    dp.append((x0, x1, amp if kind == 'J' else 0))
    dm.append((x0, x1, amp if kind == 'K' else 0))
dp.append((s[7], s[8], 0))
dm.append((s[7], s[8], 0))
# HS idle then a SOF burst (differential, 400 mV)
sof = [(s[8], s[8] + 40, 0)]
bits = [1, 0, 1, 0, 0, 1, 1, 0]
bx = s[8] + 40
for b in bits:
    sof.append((bx, bx + 12, b))
    bx += 12
sof.append((bx, s[9], 0))
dp += [(a, b_, HS if v else 0) for a, b_, v in sof]
dm += [(a, b_, 0 if v or (a < s[8] + 40 or a >= bx) else HS) for a, b_, v in sof]
wave(y_dp, dp, BL)
wave(y_dm, dm, RD)
for x0, x1, kind, amp in kj:
    T((x0 + x1) / 2, (y_dp if kind == 'J' else y_dm) - amp - 6, kind, size=11, fill='#444')
T(s[2] + 6, y_dp - FS - 8, '全速 J（≈3.3 V）', size=12, fill=BL, anchor='start')
T((s[4] + s[5]) / 2, y_dm - CH - 8, 'Chirp K ≈ 800 mV', size=12, fill=RD)
T(s[8] + 92, y_dp - HS - 8, 'SOF 包（400 mV）', size=12, fill=BL)

# annotations for the amplitude change
xsw = s[6] + 6 * step
vline(xsw, pa_top + 64, pa_top + 470, PU, '6 3')
T(xsw + 6, y_dp - 80, '收到 3 对 KJ：500 µs 内断开 1.5 kΩ、接上 45 Ω', size=12, fill=PU, anchor='start', bg=True)
T(xsw + 6, y_dp - 62, '→ 幅度从 800 mV 降到 400 mV', size=12, fill=PU, anchor='start', bg=True)
T((s[4] + s[5]) / 2, y_dm + 30, '17.78 mA × 45 Ω（只有对端端接）', size=12, fill=RD, bg=True)
T(s[3] + 8, y_dp + 22, 'SE0：两根线都 ≈0', size=12, fill=GY, anchor='start')

# durations
yb = y_dm + 50
bracket(s[2], s[3], yb, '≥100 ms')
bracket(s[3], s[4], yb, '>2.5 µs 认出复位')
bracket(s[4], s[5], yb, '1–7 ms，复位后 7 ms 内结束')
bracket(s[5], s[6], yb + 26, '≤100 µs')
bracket(s[6], s[7], yb, '每个 K/J 40–60 µs')
bracket(s[7], s[8], yb, '结束前 100–500 µs')
bracket(s[3], s[8], yb + 58, '复位 SE0 总长 ≥10 ms（DWC2 根端口用 50 ms：HPRT0.RST）', color=OR, size=13)

# device termination row + port status row
y_res = pa_top + 480
rowlabel(y_res + 17, '设备端电阻', None, PU)
bar(s[0], s[2], y_res, '无', PU)
bar(s[2], xsw, y_res, 'D+ 接 1.5 kΩ 上拉（装成全速）', PU)
bar(xsw, s[9], y_res, 'D+、D− 各接 45 Ω 到地（高速端接）', PU)
y_st = pa_top + 520
rowlabel(y_st + 17, 'Hub 口状态', 'wPortStatus', GR)
bar(s[0], s[2], y_st, '0x0100 仅上电', GR)
bar(s[2], s[3], y_st, '0x0101 连接', GR)
bar(s[3], s[8], y_st, '0x0111 RESET 位置 1（SET_FEATURE(PORT_RESET)）', GR)
bar(s[8], s[9], y_st, '0x0503', GR)
T(s[2] + (s[3] - s[2]) / 2, y_st + 44, '日志 status=101', size=12, fill=GR)
T((s[8] + s[9]) / 2, y_st + 44, '日志 status=503 speed=high', size=12, fill=GR)
T((s[3] + s[8]) / 2, y_st + 44, 'bit10 HIGH_SPEED 和 bit1 ENABLE 在复位结束时由 Hub 硬件置位；软件只能看到前后两个值', size=12, fill='#666')


# ---------------- panel B / C: full-speed and low-speed ----------------
def simple_panel(top, title, color, line_hi, idle_label, status_before, status_after, log_txt, note, ls=False):
    out.append(f'<rect x="20" y="{top}" width="{W - 40}" height="210" rx="10" fill="#fff" stroke="{color}" stroke-width="1.5"/>')
    T(40, top + 26, title, size=16, fill=color, anchor='start', bold=True)
    b = [X0, X0 + 140, X0 + 310, X0 + 1080, X0 + 1240]
    for x in b:
        vline(x, top + 40, top + 150)
    T((b[0] + b[1]) / 2, top + 52, '上电', size=13, fill=color, bold=True)
    T((b[1] + b[2]) / 2, top + 52, '连接（J 态）', size=13, fill=color, bold=True)
    T((b[2] + b[3]) / 2, top + 52, '复位 SE0 ≥10 ms —— 没有 Chirp K，主机也就不发 KJ', size=13, fill=color, bold=True)
    T((b[3] + b[4]) / 2, top + 52, idle_label, size=13, fill=color, bold=True)
    ydp, ydm = top + 100, top + 150
    rowlabel(ydp - 14, 'D+', None, BL)
    rowlabel(ydm - 14, 'D−', None, RD)
    hi = [(b[0], b[1], 0), (b[1], b[2], FS * 0.6), (b[2], b[3], 0)]
    if ls:
        # low-speed keep-alive: EOP (SE0) dips once per ms on the D- idle level
        tail = []
        x = b[3]
        while x < b[4]:
            tail += [(x, x + 34, FS * 0.6), (x + 34, x + 40, 0)]
            x += 40
        tail[-1] = (tail[-1][0], b[4], tail[-1][2])
    else:
        tail = [(b[3], b[4], FS * 0.6)]
    hi += tail
    lo = [(b[0], b[4], 0)]
    if line_hi == 'dp':
        wave(ydp, hi, BL)
        wave(ydm, lo, RD)
    else:
        wave(ydp, lo, BL)
        wave(ydm, hi, RD)
    T((b[3] + b[4]) / 2, ydp - 10 if ls else ydp + 18, note, size=12, fill='#666')
    bar(b[0], b[2], top + 166, status_before, GR)
    bar(b[2], b[3], top + 166, '0x0111 / 0x0311 复位中', GR)
    bar(b[3], b[4], top + 166, status_after, GR)
    T(b[2] + 8, top + 132, '上拉一直保留', size=12, fill=PU, anchor='start')
    T(W - 40, top + 26, log_txt, size=13, fill=GR, anchor='end')


simple_panel(700, 'B. 全速设备：上拉在 D+，不会 Chirp，复位后仍是全速', BL, 'dp', '全速空闲 J / 1 ms SOF',
             '0x0101 连接', '0x0103 ENABLE', '（本次日志没有全速设备）', '空闲 = D+ 高')
simple_panel(930, 'C. 低速设备（我们的键盘，Hub1 口3）：上拉在 D−，状态位一开始就是低速', RD, 'dm', '低速空闲 + keep-alive',
             '0x0301 连接 + LOW_SPEED', '0x0303 ENABLE', '日志：status=301 → 303 speed=low', '每 1 ms 一个 EOP 保活', ls=True)

# ---------------- footer ----------------
fy = 1170
out.append(f'<line x1="40" y1="{fy - 16}" x2="{W - 40}" y2="{fy - 16}" stroke="#ddd"/>')
T(40, fy + 4, 'Hub 端口状态位（wPortStatus）：bit0 CONNECTION · bit1 ENABLE · bit4 RESET · bit8 POWER · bit9 LOW_SPEED · bit10 HIGH_SPEED',
  size=13, fill='#333', anchor='start')
T(40, fy + 28, '根端口：dwc2_init 写 HPRT0.RST 保持 50 ms，Chirp 由 DWC2 的 PHY 和 LAN7515 自动完成；HPRT0 bit18:17 = 0 即握手成功（日志 hprt=100f speed=high）。',
  size=13, fill='#333', anchor='start')
T(40, fy + 52, 'K/J：高速 Chirp 里 K = D− 高、J = D+ 高；低速设备的 J/K 与全速相反（低速 J = D− 高）。电平为示意：3.3 V 全速 / ≈800 mV Chirp / ≈400 mV 高速。',
  size=13, fill='#333', anchor='start')
T(40, fy + 76, '参考：USB 2.0 规范 7.1.7.5（Reset Signaling）与 7.1.5（Device Speed Identification）。',
  size=12, fill='#777', anchor='start')
out.append('</svg>')
open(sys.argv[1] if len(sys.argv) > 1 else 'doc/readme/rpi3/images/usb-chirp-timing.svg', 'w').write('\n'.join(out))
