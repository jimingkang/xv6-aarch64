#!/usr/bin/env python3
"""Draw one concrete example of each USB transfer type, opened down to
its packets, in the style of usb-control-stages.svg.

  control      GET_DESCRIPTOR(device, 18), SET_ADDRESS(4), SET_CONFIGURATION(1)
               (real 3B+ keyboard log, doc/readme/rpi3/logs/pi3bplus-usbkbd-bytes-trace2.log)
  bulk         MT7601U on the Pi 3B: bulk IN EP4 (0x84) receives a frame,
               bulk OUT EP8 (firmware / commands) with NAK, PING and retry
  interrupt    keyboard EP1 IN every 10 ms through the hub's TT (split),
               hub status-change EP1 IN on channel 7
  isochronous  illustration only (no USB isochronous device in this project)

Token CRC5 and data CRC16 are computed here for every packet whose bytes
are known.

    python3 tools/usb_transfer_examples_svg.py
writes doc/readme/rpi3/images/usb-transfer-examples.svg, plus one file per
transfer type (usb-transfer-examples-{control,bulk,interrupt,iso}.svg).
The book uses PDFs of those:
    rsvg-convert -f pdf -o xv6-book/figure/usb-xfer-control.pdf \
        doc/readme/rpi3/images/usb-transfer-examples-control.svg   (etc.)
"""
import os
from html import escape

OUT = os.path.join(os.path.dirname(__file__), "..", "doc", "readme", "rpi3",
                   "images", "usb-transfer-examples.svg")

TEXT = "'PingFang SC', 'Hiragino Sans GB', 'Noto Sans CJK SC', Helvetica, sans-serif"
MONO = "Menlo, 'DejaVu Sans Mono', monospace"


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


PIDS = {"OUT": 0xE1, "IN": 0x69, "SETUP": 0x2D, "PING": 0xB4, "SOF": 0xA5,
        "DATA0": 0xC3, "DATA1": 0x4B, "ACK": 0xD2, "NAK": 0x5A, "NYET": 0x96,
        "STALL": 0x1E}


# ---------------------------------------------------------------- packets
# packet = (who, [(style, line1, line2)]); who: H host, D device, T hub TT
def tok(name, addr=None, ep=0, who="H"):
    if addr is None:
        return (who, [("pid", name, "%02X" % PIDS[name]),
                      ("adr", "ADDR", "ENDP %s" % ep), ("crc", "CRC5", "")])
    return (who, [("pid", name, "%02X" % PIDS[name]),
                  ("adr", "ADDR %d" % addr, "ENDP %d" % ep),
                  ("crc", "CRC5", "%02x" % crc5(addr | (ep << 7)))])


def dat(who, pid, payload=None, text=None):
    if text is not None:
        return (who, [("pid", pid, "%02X" % PIDS[pid]), ("pay", text[0], text[1]),
                      ("crc", "CRC16", text[2] if len(text) > 2 else "")])
    c = crc16(payload)
    if not payload:
        l1, l2 = "0 字节", "（零长包）"
    else:
        l1, l2 = hx(payload[:4]), hx(payload[4:8])
    return (who, [("pid", pid, "%02X" % PIDS[pid]), ("pay", l1, l2),
                  ("crc", "CRC16", "%02x %02x" % (c & 0xff, c >> 8))])


def hs(who, name):
    return (who, [("pid", name, "%02X" % PIDS[name])])


def split(sc, hub=1, port=3, who="H"):
    name = "CSPLIT" if sc else "SSPLIT"
    return (who, [("pid", name, "78"), ("spl", "HUB %d" % hub, "SC %d" % sc),
                  ("spl", "PORT %d" % port, "S1 ET3"), ("crc", "CRC5", "")])


def sof(n):
    return ("H", [("pid", "SOF", "A5"), ("adr", "FRAME", n), ("crc", "CRC5", "")])


DEV18 = bytes.fromhex("1201100100000008" "7a2a478a01000001" "0001")
SETUP_GETDEV = bytes([0x80, 0x06, 0x00, 0x01, 0x00, 0x00, 0x12, 0x00])
SETUP_SETADDR = bytes([0x00, 0x05, 0x04, 0x00, 0x00, 0x00, 0x00, 0x00])
SETUP_SETCFG = bytes([0x00, 0x09, 0x01, 0x00, 0x00, 0x00, 0x00, 0x00])
KEY_A = bytes([0, 0, 0x04, 0, 0, 0, 0, 0])
KEY_UP = bytes(8)

# card = (style, title, [packets]); style picks the title-bar colour
# row  = (label, sub, [cards], [(first, last, brace label)])
SECTIONS = [
    ("控制传输", "端点 0、mps 8；Setup → Data → Status 三个阶段。3B+ 上键盘是低速设备，下面每个事务在高速线上实际还要经第一级 Hub 的 TT 拆成 SSPLIT + CSPLIT（日志 633–660）", [
        ("GET_DESCRIPTOR|(设备, 18)", "地址 0（还没分配地址）；18 = 8 + 8 + 2，Data 阶段 3 个 IN 事务；VID 2a7a PID 8a47", [
            ("su", "SETUP (0)", [tok("SETUP", 0), dat("H", "DATA0", SETUP_GETDEV), hs("D", "ACK")]),
            ("dt", "IN (1)  第 1 包", [tok("IN", 0), dat("D", "DATA1", DEV18[0:8]), hs("H", "ACK")]),
            ("dt", "IN (0)  第 2 包", [tok("IN", 0), dat("D", "DATA0", DEV18[8:16]), hs("H", "ACK")]),
            ("dt", "IN (1)  第 3 包", [tok("IN", 0), dat("D", "DATA1", DEV18[16:18]), hs("H", "ACK")]),
            ("st", "OUT (1)  状态", [tok("OUT", 0), dat("H", "DATA1", b""), hs("D", "ACK")]),
        ], [(0, 0, "Setup Stage"), (1, 3, "Data Stage"), (4, 4, "Status Stage")]),
        ("SET_ADDRESS(4)|SET_CONFIG(1)", "左：发往地址 0，状态阶段完成后设备才改用地址 4；右：发往地址 4。两者都没有 Data 阶段", [
            ("su", "SETUP (0)", [tok("SETUP", 0), dat("H", "DATA0", SETUP_SETADDR), hs("D", "ACK")]),
            ("st", "IN (1)  状态", [tok("IN", 0), dat("D", "DATA1", b""), hs("H", "ACK")]),
            ("gap", "", []),
            ("su", "SETUP (0)", [tok("SETUP", 4), dat("H", "DATA0", SETUP_SETCFG), hs("D", "ACK")]),
            ("st", "IN (1)  状态", [tok("IN", 4), dat("D", "DATA1", b""), hs("H", "ACK")]),
        ], [(0, 0, "Setup"), (1, 1, "Status"), (3, 3, "Setup"), (4, 4, "Status")]),
    ]),
    ("批量传输", "MT7601U（树莓派 3B，地址 3，高速，mps 512，直连高速 Hub，不经 TT）；没有阶段，只是一串同方向的事务；有握手，NAK 了就重来，不丢数据", [
        ("bulk IN EP4|0x84 · ch4", "收一个 802.11 帧：设备没帧时 NAK；有帧就按 512 字节一包送，DATA0/1 逐包翻转；最后一个不满 512 的短包表示这次传输结束", [
            ("nk", "IN  → NAK", [tok("IN", 3, 4), hs("D", "NAK")]),
            ("dt", "IN (0)  第 1 包", [tok("IN", 3, 4), dat("D", "DATA0", text=("RXINFO+RXWI", "+ 帧头 512 B")), hs("H", "ACK")]),
            ("dt", "IN (1)  第 2 包", [tok("IN", 3, 4), dat("D", "DATA1", text=("帧体", "512 字节")), hs("H", "ACK")]),
            ("dt", "IN (0)  第 3 包", [tok("IN", 3, 4), dat("D", "DATA0", text=("剩余 n 字节", "n < 512 短包")), hs("H", "ACK")]),
        ], [(0, 0, "还没有帧"), (1, 3, "一次 bulk IN 传输")]),
        ("bulk OUT EP8|0x08 · ch5", "下发固件 / 命令：设备缓冲满回 NAK，数据作废、PID 不翻转；高速下主机先用 PING 问“有空了吗”，ACK 后重发同一包", [
            ("dt", "OUT (0)  第 1 包", [tok("OUT", 3, 8), dat("H", "DATA0", text=("固件块", "512 字节")), hs("D", "ACK")]),
            ("nk", "OUT (1)  第 2 包", [tok("OUT", 3, 8), dat("H", "DATA1", text=("固件块", "512 字节")), hs("D", "NAK")]),
            ("nk", "PING", [tok("PING", 3, 8), hs("D", "NAK")]),
            ("nk", "PING", [tok("PING", 3, 8), hs("D", "ACK")]),
            ("dt", "OUT (1)  重发第 2 包", [tok("OUT", 3, 8), dat("H", "DATA1", text=("同一块", "512 字节")), hs("D", "ACK")]),
        ], [(0, 0, "发出"), (1, 1, "缓冲满"), (2, 3, "探询（只问不发数据）"), (4, 4, "重传")]),
    ]),
    ("中断传输", "按 bInterval 周期轮询；有握手、出错会在下个周期重试。“中断”不是设备打断主机：数据仍要主机发 IN 去取，只是由 DWC2 周期地自动发，取到了才给 CPU 一个 IRQ", [
        ("键盘 EP1 IN|0 ms：没按键", "高速线上是 split 事务（Hub 1、口 3、S=1 低速、ET=3 中断），中间的低速事务由 TT 代主机在键盘那条线上执行", [
            ("sp", "SSPLIT（高速线）", [split(0), tok("IN", 4, 1)]),
            ("ls", "TT ↔ 键盘（低速线）", [tok("IN", 4, 1, who="T"), hs("D", "NAK")]),
            ("nk", "CSPLIT（高速线）", [split(1), tok("IN", 4, 1), hs("T", "NAK")]),
        ], [(0, 0, "① 开始分割"), (1, 1, "TT 执行"), (2, 2, "② 完成分割")]),
        ("键盘 EP1 IN|10 ms：按下 a", "第一次 CSPLIT 来早了，TT 还没拿到结果回 NYET；下一个微帧再 CSPLIT 拿到 8 字节报告（键码 0x04 = a）。TT 已在低速线上 ACK 过键盘，主机不再回 ACK", [
            ("sp", "SSPLIT（高速线）", [split(0), tok("IN", 4, 1)]),
            ("ls", "TT ↔ 键盘（低速线）", [tok("IN", 4, 1, who="T"), dat("D", "DATA0", KEY_A), hs("T", "ACK")]),
            ("nk", "CSPLIT → NYET", [split(1), tok("IN", 4, 1), hs("T", "NYET")]),
            ("dt", "CSPLIT → DATA0", [split(1), tok("IN", 4, 1), dat("T", "DATA0", KEY_A)]),
        ], [(0, 0, "① 开始分割"), (1, 1, "TT 执行"), (2, 3, "② 完成分割")]),
        ("键盘 EP1 IN|20 ms：松开", "上一次成功拿到数据，PID 翻转成 DATA1；全 0 报告表示没有键按着", [
            ("sp", "SSPLIT（高速线）", [split(0), tok("IN", 4, 1)]),
            ("ls", "TT ↔ 键盘（低速线）", [tok("IN", 4, 1, who="T"), dat("D", "DATA1", KEY_UP), hs("T", "ACK")]),
            ("dt", "CSPLIT → DATA1", [split(1), tok("IN", 4, 1), dat("T", "DATA1", KEY_UP)]),
        ], [(0, 0, "① 开始分割"), (1, 1, "TT 执行"), (2, 2, "② 完成分割")]),
        ("Hub 状态变化|EP1 IN（ch7）", "第一级 Hub 地址 1 是高速设备，不用 split；mps 1，bInterval 12。没变化回 NAK（日志 811 首个 IRQ hcint=12 就是 NAK）；位图 bit 3 = 口 3 有变化", [
            ("nk", "IN → NAK", [tok("IN", 1, 1), hs("D", "NAK")]),
            ("nk", "IN → NAK", [tok("IN", 1, 1), hs("D", "NAK")]),
            ("dt", "IN (0)  键盘插入", [tok("IN", 1, 1), dat("D", "DATA0", bytes([0x08])), hs("H", "ACK")]),
        ], [(0, 1, "规范周期：2^(12-1) 微帧 = 256 ms 问一次"), (2, 2, "口 3 变化")]),
    ]),
    ("同步传输", "示意：本项目没有 USB 同步设备（树莓派摄像头走 CSI / Unicam）。按帧/微帧定时，每周期固定一个事务；没有握手、不重传、PID 一直是 DATA0，错了就丢", [
        ("USB 声卡播放|全速 OUT", "48 kHz × 16 位 × 2 声道 = 192 字节/ms：每个 1 ms 帧开头主机广播 SOF，紧跟一个 192 字节的 OUT 事务", [
            ("sof", "SOF  帧 N", [sof("N")]),
            ("dt", "OUT  帧 N", [tok("OUT"), dat("H", "DATA0", text=("PCM 样本", "192 字节"))]),
            ("sof", "SOF  帧 N+1", [sof("N+1")]),
            ("dt", "OUT  帧 N+1", [tok("OUT"), dat("H", "DATA0", text=("PCM 样本", "192 字节"))]),
        ], [(0, 1, "1 ms"), (2, 3, "1 ms")]),
        ("USB 摄像头|高速 IN", "每 125 µs 微帧取一包 ≤ 1024 字节；中间一包 CRC 错，主机直接丢弃、不重传，画面少一块，后面照常", [
            ("dt", "IN  微帧 k", [tok("IN"), dat("D", "DATA0", text=("视频数据", "≤ 1024 B"))]),
            ("nk", "IN  微帧 k+1", [tok("IN"), dat("D", "DATA0", text=("CRC 错", "→ 丢弃", "✗"))]),
            ("dt", "IN  微帧 k+2", [tok("IN"), dat("D", "DATA0", text=("视频数据", "≤ 1024 B"))]),
        ], [(0, 0, "125 µs"), (1, 1, "125 µs"), (2, 2, "125 µs")]),
    ]),
]

NOTES = [
    "每个大框是一个事务，里面依次是这个事务的包（SYNC、EOP 未画），左侧标签是发这个包的一方；PID 下的十六进制是线上字节，CRC5 / CRC16 按规范算出。",
    "批量和中断都有握手、会重试；区别是批量见缝插针、不保证时间，中断按 bInterval 定期轮询；同步按时但不重试；控制传输是唯一分阶段的传输。",
    "split 包的字段：HUB = Hub 地址，SC = 0 开始 / 1 完成，PORT = Hub 口号，S = 1 低速，ET = 3 中断端点（CRC5 未标值）。",
]

TITLE = {"su": "#DBF4F5", "dt": "#E8E8FF", "st": "#FFEDD6", "nk": "#EFEFEF",
         "sp": "#E4F7F7", "ls": "#FFF6D5", "sof": "#F2F2F2"}
EDGE = {"su": "#168285", "dt": "#00008C", "st": "#BF6000", "nk": "#7A7A7A",
        "sp": "#168285", "ls": "#B08A00", "sof": "#7A7A7A"}
FSTY = {"pid": ("#FFEDD6", "#BF6000"), "adr": ("#E4F7F7", "#168285"),
        "pay": ("#E6E6FF", "#00008C"), "crc": ("#D6FFD6", "#008000"),
        "spl": ("#D9F0EF", "#0E6E70")}
TAG = {"H": ("主机", "#1F6F8B"), "D": ("设备", "#B4561A"), "T": ("TT", "#6B4FA0")}
BL = "#4D4D4D"
NOTE = "#595959"

FS = 10.5
CW = 236
GAPCOL = 26
GAPX = 12
HDR = 26
STRIP = 32
SGAP = 5
TAGW = 30
LEFT = 160
W = LEFT + 5 * (CW + GAPX) + 20


def tw(s, size, mono):
    return sum(size if ord(c) > 0x2E80 else size * (0.602 if mono else 0.56) for c in s)


def is_mono(s):
    return all(ord(c) < 0x2E80 for c in s) and "µ" not in s and "✗" not in s


def fieldw(l1, l2):
    return max(tw(l1, FS, is_mono(l1)), tw(l2, FS, is_mono(l2)), 26) + 10


def text(o, x, y, s, size, fam=TEXT, anchor="start", fill="#1a1a1a", bold=False):
    b = ' font-weight="bold"' if bold else ""
    o.append(f'<text x="{x:.1f}" y="{y:.1f}" text-anchor="{anchor}" font-family="{fam}" '
             f'font-size="{size}" fill="{fill}"{b}>{escape(s)}</text>')


def wrap(s, width, size):
    lines, cur = [], ""
    for ch in s:
        if tw(cur + ch, size, False) > width:
            lines.append(cur)
            cur = ch
        else:
            cur += ch
    return lines + [cur] if cur else lines


def brace(x0, x1, y):
    a, xm = 6, (x0 + x1) / 2
    q = a / 2
    return (f"M{x0:.1f},{y:.1f} Q{x0:.1f},{y-q:.1f} {x0+q:.1f},{y-q:.1f} "
            f"L{xm-q:.1f},{y-q:.1f} Q{xm:.1f},{y-q:.1f} {xm:.1f},{y-a:.1f} "
            f"Q{xm:.1f},{y-q:.1f} {xm+q:.1f},{y-q:.1f} L{x1-q:.1f},{y-q:.1f} "
            f"Q{x1:.1f},{y-q:.1f} {x1:.1f},{y:.1f}")


def cardh(n):
    return HDR + 8 + n * STRIP + (n - 1) * SGAP + 8


def card(o, x, y, h, sty, title, packets):
    o.append(f'<rect x="{x:.1f}" y="{y:.1f}" width="{CW}" height="{h}" rx="5" fill="white" '
             f'stroke="{EDGE[sty]}" stroke-width="1.2"/>')
    o.append(f'<path d="M{x:.1f},{y+HDR:.1f} V{y+5:.1f} Q{x:.1f},{y:.1f} {x+5:.1f},{y:.1f} '
             f'H{x+CW-5:.1f} Q{x+CW:.1f},{y:.1f} {x+CW:.1f},{y+5:.1f} V{y+HDR:.1f} Z" '
             f'fill="{TITLE[sty]}" stroke="{EDGE[sty]}" stroke-width="1.2"/>')
    text(o, x + CW / 2, y + 18, title, 13, anchor="middle", bold=True)
    sy = y + HDR + 8
    for who, fields in packets:
        lab, col = TAG[who]
        o.append(f'<rect x="{x+7:.1f}" y="{sy:.1f}" width="{TAGW}" height="{STRIP}" rx="4" fill="{col}"/>')
        text(o, x + 7 + TAGW / 2, sy + STRIP / 2 + 4, lab, 10.5, anchor="middle", fill="white", bold=True)
        fx = x + 7 + TAGW + 5
        for st, l1, l2 in fields:
            w = fieldw(l1, l2)
            fill, edge = FSTY[st]
            o.append(f'<rect x="{fx:.1f}" y="{sy:.1f}" width="{w:.1f}" height="{STRIP}" fill="{fill}" '
                     f'stroke="{edge}" stroke-width="0.9"/>')
            red = "#C62828" if l2 == "✗" or l1 == "CRC 错" else "#1a1a1a"
            if l2:
                text(o, fx + w / 2, sy + 13.5, l1, FS, MONO if is_mono(l1) else TEXT, "middle", red)
                text(o, fx + w / 2, sy + 27, l2, FS, MONO if is_mono(l2) else TEXT, "middle", red)
            else:
                text(o, fx + w / 2, sy + STRIP / 2 + 4, l1, FS, MONO if is_mono(l1) else TEXT, "middle")
            fx += w + 3
        sy += STRIP + SGAP


def render(sections, heading, out):
    o = []
    y = 104
    for sec, secnote, rows in sections:
        o.append(f'<rect x="12" y="{y:.1f}" width="{W-24}" height="30" rx="4" fill="#263238"/>')
        text(o, 24, y + 21, sec, 16, fill="white", bold=True)
        lines = wrap(secnote, W - 200, 12.5)
        for i, ln in enumerate(lines):
            text(o, 120, y + 19 + i * 16 - (len(lines) - 1) * 8, ln, 12.5, fill="#E0E0E0")
        y += 30 + 16
        for label, sub, cards, braces in rows:
            subl = wrap(sub, W - LEFT - 30, 12.5)
            for i, ln in enumerate(subl):
                text(o, LEFT, y + 14 + i * 17, ln, 12.5, fill="#7a3d00")
            y += 14 + 17 * (len(subl) - 1) + 44
            n = max(len(c[2]) for c in cards)
            h = cardh(n)
            xs, x = [], LEFT
            for c in cards:
                xs.append(x)
                x += (GAPCOL if c[0] == "gap" else CW) + GAPX
            l1, l2 = label.split("|")
            text(o, LEFT - 14, y + h / 2 - 4, l1, 13.5, anchor="end", fill=BL, bold=True)
            text(o, LEFT - 14, y + h / 2 + 14, l2, 13, anchor="end", fill=BL, bold=True)
            for a, b, name in braces:
                xa, xb = xs[a] + 4, xs[b] + CW - 4
                o.append(f'<path d="{brace(xa, xb, y - 8)}" fill="none" stroke="#8C8C8C" stroke-width="1.1"/>')
                text(o, (xa + xb) / 2, y - 20, name, 12.5, anchor="middle", fill=BL, bold=True)
            for (sty, title, pk), cx in zip(cards, xs):
                if sty == "gap":
                    o.append(f'<line x1="{cx+GAPCOL/2:.1f}" y1="{y-30:.1f}" x2="{cx+GAPCOL/2:.1f}" '
                             f'y2="{y+h:.1f}" stroke="#C8C8C8" stroke-dasharray="4 3"/>')
                    continue
                card(o, cx, y, h, sty, title, pk)
            y += h + 22
        y += 10
    for i, n in enumerate(NOTES):
        text(o, 20, y + i * 20, n, 12.5, fill=NOTE)
    H = y + 20 * len(NOTES) + 6
    head = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{W:.0f}" height="{H:.0f}" '
            f'viewBox="0 0 {W:.0f} {H:.0f}">',
            f'<rect width="{W:.0f}" height="{H:.0f}" fill="white"/>']
    text(head, W / 2, 30, heading, 19, anchor="middle", bold=True)
    text(head, W / 2, 54, "传输 → 事务（大框）→ 包（框里每一条）；控制、中断例子来自 3B+ 键盘日志，批量例子是 3B 上的 MT7601U，同步是示意",
         12.5, anchor="middle", fill=NOTE)
    lx = 20
    for k in ("H", "D", "T"):
        lab, col = TAG[k]
        head.append(f'<rect x="{lx}" y="68" width="30" height="18" rx="4" fill="{col}"/>')
        text(head, lx + 15, 81, lab, 10.5, anchor="middle", fill="white", bold=True)
        name = {"H": "主机发", "D": "设备发", "T": "Hub 的 TT 发（代主机或代设备）"}[k]
        text(head, lx + 36, 81, name, 12, fill=BL)
        lx += 36 + tw(name, 12, False) + 24
    for st, name in (("pid", "PID"), ("adr", "地址 + 端点 / 帧号"), ("spl", "SPLIT 字段"),
                     ("pay", "数据负载"), ("crc", "校验")):
        fill, edge = FSTY[st]
        head.append(f'<rect x="{lx}" y="69" width="22" height="16" fill="{fill}" stroke="{edge}"/>')
        text(head, lx + 28, 81, name, 12, fill=BL)
        lx += 28 + tw(name, 12, False) + 22
    os.makedirs(os.path.dirname(out), exist_ok=True)
    with open(out, "w") as f:
        f.write("\n".join(head + o + ["</svg>"]) + "\n")
    print(os.path.normpath(out))


SPLIT = {"控制传输": "control", "批量传输": "bulk", "中断传输": "interrupt", "同步传输": "iso"}


def main():
    render(SECTIONS, "四种 USB 传输的具体例子，展开到每个包", OUT)
    # one file per transfer type, for the book (xv6-book/figure/usb-xfer-*.pdf)
    for sec in SECTIONS:
        render([sec], sec[0] + "的例子，展开到每个包",
               OUT.replace("usb-transfer-examples", "usb-transfer-examples-" + SPLIT[sec[0]]))


if __name__ == "__main__":
    main()
