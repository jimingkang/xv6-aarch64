#!/usr/bin/env python3
"""Draw the three EP0 control-transfer sequences (book figure
fig:usb-control-stages, USB 2.0 spec figure 8-37) as SVG, with every
transaction opened up into its packets: token, data, handshake.

Control Write is drawn in its general form; Control Read and No-data
Control use the keyboard's real requests (address 4, EP0, mps 8):
GET_DESCRIPTOR(configuration, 59) and SET_CONFIGURATION(1).  Token
CRC5 and data CRC16 are computed here, not copied.

    python3 tools/usb_control_stages_svg.py
writes doc/readme/rpi3/images/usb-control-stages.svg
"""
import os
from html import escape

OUT = os.path.join(os.path.dirname(__file__), "..", "doc", "readme", "rpi3",
                   "images", "usb-control-stages.svg")

TEXT = "'PingFang SC', 'Hiragino Sans GB', 'Noto Sans CJK SC', Helvetica, sans-serif"
MONO = "Menlo, 'DejaVu Sans Mono', monospace"

# keyboard configuration descriptor (59 bytes, real 3B+ log)
CFG = bytes.fromhex(
    "09023b00020100a032" "090400000103010100" "092110010001224000" "0705810308000a"
    "090401000103000000" "092110010001228000" "0705820304000a")


# ---------------------------------------------------------------- CRCs
def crc5(v, n=11):
    c = 0x1f
    for i in range(n):
        b = (v >> i) & 1
        c = (c >> 1) ^ 0x14 if (c ^ b) & 1 else c >> 1
    return c ^ 0x1f


def crc16(bs):
    c = 0xffff
    for x in bs:
        c ^= x
        for _ in range(8):
            c = (c >> 1) ^ 0xa001 if c & 1 else c >> 1
    return c ^ 0xffff


def hx(bs):
    return " ".join("%02x" % b for b in bs)


PIDS = {"OUT": 0xE1, "IN": 0x69, "SETUP": 0x2D, "DATA0": 0xC3, "DATA1": 0x4B,
        "ACK": 0xD2, "DATA0/1": None}


# ---------------------------------------------------------------- packets
# a packet = (sender 'H' or 'D', [(style, line1, line2), ...])
def token(name, addr=None, ep=0):
    if addr is None:
        return ("H", [("pid", name, "%02X" % PIDS[name]),
                      ("adr", "ADDR", "ENDP 0"), ("crc", "CRC5", "")])
    c = crc5(addr | (ep << 7))
    return ("H", [("pid", name, "%02X" % PIDS[name]),
                  ("adr", "ADDR %d" % addr, "ENDP %d" % ep), ("crc", "CRC5", "%02x" % c)])


def data(sender, pid, payload, generic=None):
    if generic is not None:
        code = "C3/4B" if PIDS[pid] is None else "%02X" % PIDS[pid]
        return (sender, [("pid", pid, code),
                         ("pay", generic[0], generic[1]), ("crc", "CRC16", "")])
    c = crc16(payload)
    if payload:
        l1, l2 = hx(payload[:4]), hx(payload[4:8])
    else:
        l1, l2 = "0 字节", "（零长包）"
    return (sender, [("pid", pid, "%02X" % PIDS[pid]), ("pay", l1, l2),
                     ("crc", "CRC16", "%02x %02x" % (c & 0xff, c >> 8))])


def ack(sender):
    return (sender, [("pid", "ACK", "D2")])


SETUP_GETCFG = bytes([0x80, 0x06, 0x00, 0x02, 0x00, 0x00, 0x3B, 0x00])
SETUP_SETCFG = bytes([0x00, 0x09, 0x01, 0x00, 0x00, 0x00, 0x00, 0x00])

# a card = (box style, title, [packets]); "dots" = elision column
ROWS = [
    ("Control|Write", "通用形式：主机 → 设备写数据（每包 ≤ mps）", [
        ("su", "SETUP (0)", [token("SETUP"), data("H", "DATA0", None, ("8 字节请求", "方向位 = 0")), ack("D")]),
        ("dt", "OUT (1)", [token("OUT"), data("H", "DATA1", None, ("第 1 包", "≤ mps 字节")), ack("D")]),
        ("dt", "OUT (0)", [token("OUT"), data("H", "DATA0", None, ("第 2 包", "≤ mps 字节")), ack("D")]),
        ("dots", "", []),
        ("dt", "OUT (0/1)", [token("OUT"), data("H", "DATA0/1", None, ("最后一包", "剩余字节")), ack("D")]),
        ("st", "IN (1)", [token("IN"), data("D", "DATA1", b""), ack("H")]),
    ], [(0, 0, "Setup Stage"), (1, 4, "Data Stage"), (5, 5, "Status Stage")]),
    ("Control|Read", "例：GET_DESCRIPTOR(配置, 59) → 地址 4，mps 8：59 = 7×8 + 3，Data 阶段 8 个 IN 事务", [
        ("su", "SETUP (0)", [token("SETUP", 4), data("H", "DATA0", SETUP_GETCFG), ack("D")]),
        ("dt", "IN (1)  第 1 包", [token("IN", 4), data("D", "DATA1", CFG[0:8]), ack("H")]),
        ("dt", "IN (0)  第 2 包", [token("IN", 4), data("D", "DATA0", CFG[8:16]), ack("H")]),
        ("dots", "第 3–7 包", []),
        ("dt", "IN (0)  第 8 包", [token("IN", 4), data("D", "DATA0", CFG[56:59]), ack("H")]),
        ("st", "OUT (1)", [token("OUT", 4), data("H", "DATA1", b""), ack("D")]),
    ], [(0, 0, "Setup Stage"), (1, 4, "Data Stage"), (5, 5, "Status Stage")]),
    ("No-data|Control", "例：SET_CONFIGURATION(1) → 地址 4，没有 Data 阶段", [
        ("su", "SETUP (0)", [token("SETUP", 4), data("H", "DATA0", SETUP_SETCFG), ack("D")]),
        ("st", "IN (1)", [token("IN", 4), data("D", "DATA1", b""), ack("H")]),
    ], [(0, 0, "Setup Stage"), (1, 1, "Status Stage")]),
]

NOTES = [
    "每个大框是一个事务，里面三条依次是令牌包、数据包、握手包（SYNC 与 EOP 未画）。左侧标签是发这个包的一方：令牌永远是主机发，数据由数据的源头发，握手由数据的接收方发。",
    "框标题括号里是数据包 PID 编号：SETUP 恒用 DATA0；Data 阶段第一包 DATA1、之后逐包翻转；Status 阶段恒为反方向的零长 DATA1（零字节的 CRC16 是 00 00）。",
    "设备没准备好时，IN 事务以 NAK 代替数据包、OUT 事务以 NAK 代替 ACK，主机稍后重试；SETUP 事务设备必须 ACK。键盘是低速设备，经第一级 Hub 的 TT 时每个事务在高速线上还要拆成 SSPLIT + CSPLIT。",
]

FILL = {"su": "#DBF4F5", "dt": "#E8E8FF", "st": "#FFEDD6"}
EDGE = {"su": "#168285", "dt": "#00008C", "st": "#BF6000"}
FSTY = {"pid": ("#FFEDD6", "#BF6000"), "adr": ("#E4F7F7", "#168285"),
        "pay": ("#E6E6FF", "#00008C"), "crc": ("#D6FFD6", "#008000")}
TAG = {"H": ("主机", "#1F6F8B"), "D": ("设备", "#B4561A")}
BL = "#4D4D4D"

FS = 10.5           # field text size
CW = 236            # card width
DOTW = 58           # elision column width
GAPX = 12
HDR = 26            # card title bar
STRIP = 32
SGAP = 5
TAGW = 30
CARDH = HDR + 8 + 3 * STRIP + 2 * SGAP + 8
LEFT = 118          # x of first card
ROWH = CARDH + 92


def tw(s, size, mono):
    w = 0.0
    for ch in s:
        if ord(ch) > 0x2E80:
            w += size
        elif mono:
            w += size * 0.602
        else:
            w += size * 0.56
    return w


def is_mono(s):
    return all(ord(ch) < 0x2E80 for ch in s)


def fieldw(l1, l2):
    return max(tw(l1, FS, is_mono(l1)), tw(l2, FS, is_mono(l2)), 26) + 10


def brace(x0, x1, y):
    a, xm = 6, (x0 + x1) / 2
    q = a / 2
    return (f"M{x0:.1f},{y:.1f} Q{x0:.1f},{y-q:.1f} {x0+q:.1f},{y-q:.1f} "
            f"L{xm-q:.1f},{y-q:.1f} Q{xm:.1f},{y-q:.1f} {xm:.1f},{y-a:.1f} "
            f"Q{xm:.1f},{y-q:.1f} {xm+q:.1f},{y-q:.1f} L{x1-q:.1f},{y-q:.1f} "
            f"Q{x1:.1f},{y-q:.1f} {x1:.1f},{y:.1f}")


def text(o, x, y, s, size, fam=TEXT, anchor="middle", fill="#1a1a1a", bold=False):
    b = ' font-weight="bold"' if bold else ""
    o.append(f'<text x="{x:.1f}" y="{y:.1f}" text-anchor="{anchor}" font-family="{fam}" '
             f'font-size="{size}" fill="{fill}"{b}>{escape(s)}</text>')


def card(o, x, y, sty, title, packets):
    o.append(f'<rect x="{x:.1f}" y="{y:.1f}" width="{CW}" height="{CARDH}" rx="5" '
             f'fill="white" stroke="{EDGE[sty]}" stroke-width="1.2"/>')
    o.append(f'<path d="M{x:.1f},{y+HDR:.1f} V{y+5:.1f} Q{x:.1f},{y:.1f} {x+5:.1f},{y:.1f} '
             f'H{x+CW-5:.1f} Q{x+CW:.1f},{y:.1f} {x+CW:.1f},{y+5:.1f} V{y+HDR:.1f} Z" '
             f'fill="{FILL[sty]}" stroke="{EDGE[sty]}" stroke-width="1.2"/>')
    text(o, x + CW / 2, y + 18, title, 13.5, bold=True)
    sy = y + HDR + 8
    for sender, fields in packets:
        lab, col = TAG[sender]
        o.append(f'<rect x="{x+7:.1f}" y="{sy:.1f}" width="{TAGW}" height="{STRIP}" rx="4" fill="{col}"/>')
        text(o, x + 7 + TAGW / 2, sy + STRIP / 2 + 4, lab, 10.5, fill="white", bold=True)
        fx = x + 7 + TAGW + 5
        for st, l1, l2 in fields:
            w = fieldw(l1, l2)
            fill, edge = FSTY[st]
            o.append(f'<rect x="{fx:.1f}" y="{sy:.1f}" width="{w:.1f}" height="{STRIP}" '
                     f'fill="{fill}" stroke="{edge}" stroke-width="0.9"/>')
            if l2:
                text(o, fx + w / 2, sy + 13.5, l1, FS, MONO if is_mono(l1) else TEXT)
                text(o, fx + w / 2, sy + 27, l2, FS, MONO if is_mono(l2) else TEXT)
            else:
                text(o, fx + w / 2, sy + STRIP / 2 + 4, l1, FS, MONO if is_mono(l1) else TEXT)
            fx += w + 3
        sy += STRIP + SGAP


def main():
    colx = []
    widest = 0
    for _, _, cards, _ in ROWS:
        xs, x = [], LEFT
        for sty, _, _ in cards:
            xs.append(x)
            x += (DOTW if sty == "dots" else CW) + GAPX
        colx.append(xs)
        widest = max(widest, x)
    W = widest + 10
    top = 78
    H = top + ROWH * len(ROWS) + 22 * len(NOTES) + 6
    o = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{W:.0f}" height="{H:.0f}" '
         f'viewBox="0 0 {W:.0f} {H:.0f}">',
         f'<rect width="{W:.0f}" height="{H:.0f}" fill="white"/>']
    text(o, W / 2, 28, "端点 0 control 传输的三种序列，展开到每个包（USB 2.0 规范图 8-37）", 18, bold=True)
    # legend
    lx = 20
    for key in ("H", "D"):
        lab, col = TAG[key]
        o.append(f'<rect x="{lx}" y="44" width="30" height="18" rx="4" fill="{col}"/>')
        text(o, lx + 15, 57, lab, 10.5, fill="white", bold=True)
        text(o, lx + 36, 57, "发出" if key == "H" else "发出", 12, anchor="start", fill=BL)
        lx += 80
    for st, name in (("pid", "PID（十六进制是线上字节）"), ("adr", "地址 + 端点"),
                     ("pay", "数据负载"), ("crc", "校验")):
        fill, edge = FSTY[st]
        o.append(f'<rect x="{lx}" y="45" width="22" height="16" fill="{fill}" stroke="{edge}"/>')
        text(o, lx + 28, 57, name, 12, anchor="start", fill=BL)
        lx += 28 + tw(name, 12, False) + 22
    for r, (label, sub, cards, stages) in enumerate(ROWS):
        y0 = top + r * ROWH
        cy = y0 + 62
        xs = colx[r]
        l1, l2 = label.split("|")
        text(o, LEFT - 14, cy + CARDH / 2 - 4, l1, 14, anchor="end", fill=BL, bold=True)
        text(o, LEFT - 14, cy + CARDH / 2 + 14, l2, 14, anchor="end", fill=BL, bold=True)
        text(o, LEFT, y0 + 12, sub, 13, anchor="start", fill="#7a3d00")
        for a, b, name in stages:
            xa = xs[a] + 4
            xb = xs[b] + (DOTW if cards[b][0] == "dots" else CW) - 4
            o.append(f'<path d="{brace(xa, xb, cy - 8)}" fill="none" stroke="#8C8C8C" stroke-width="1.1"/>')
            text(o, (xa + xb) / 2, cy - 20, name, 13.5, fill=BL, bold=True)
        for (sty, title, packets), x in zip(cards, xs):
            if sty == "dots":
                text(o, x + DOTW / 2, cy + CARDH / 2, "···", 22)
                if title:
                    text(o, x + DOTW / 2, cy + CARDH / 2 + 20, title, 11, fill=BL)
                continue
            card(o, x, cy, sty, title, packets)
    ny = top + ROWH * len(ROWS) + 4
    for i, n in enumerate(NOTES):
        text(o, 20, ny + i * 22, n, 12.5, anchor="start", fill="#595959")
    o.append("</svg>")
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with open(OUT, "w") as f:
        f.write("\n".join(o) + "\n")
    print(os.path.normpath(OUT))


if __name__ == "__main__":
    main()
