#!/usr/bin/env python3
"""Draw the USB packet field layout (book figure fig:usb-packet-format) as SVG.

Same rows, colours and notes as the TikZ figure in
xv6-book/chapters/07-drivers.tex: Token, SOF, SPLIT, Data, Handshake.

    python3 tools/usb_packet_format_svg.py
writes doc/readme/rpi3/images/usb-packet-format.svg
"""
import os
from html import escape

OUT = os.path.join(os.path.dirname(__file__), "..", "doc", "readme", "rpi3",
                   "images", "usb-packet-format.svg")

MONO = "Menlo, 'DejaVu Sans Mono', monospace"
TEXT = "'PingFang SC', 'Hiragino Sans GB', 'Noto Sans CJK SC', sans-serif"

# (fill, stroke) from the TikZ styles; structurecolor = RGB(31,186,190)
STY = {
    "syc": ("#EDEDED", "#5A5A5A"),
    "pid": ("#FFEDD6", "#BF6000"),
    "adr": ("#E4F7F7", "#168285"),
    "pay": ("#E6E6FF", "#00008C"),
    "crc": ("#D6FFD6", "#008000"),
    "eop": ("#FFE6E6", "#990000"),
}


def tw(s, size, mono=False):
    """Rough text width in px."""
    w = 0.0
    for ch in s:
        if ord(ch) > 0x2E80:
            w += size
        elif mono:
            w += size * 0.6
        elif ch in "il.,:;|!' ":
            w += size * 0.3
        elif ch.isupper() or ch.isdigit():
            w += size * 0.64
        else:
            w += size * 0.52
    return w


# A field: kind, list of (text, size, mono) lines, minimum width
def F(kind, lines, minw=0):
    return (kind, lines, minw)


def big(s):
    return (s, 13, True)


def small(s):
    return (s, 9.5, False)


ROWS = [
    ("Token", [
        F("syc", [big("SYNC")]),
        F("pid", [big("PID"), small("OUT E1 / IN 69"), small("SETUP 2D / PING B4")]),
        F("adr", [big("ADDR(7)"), big("ENDP(4)")]),
        F("crc", [big("CRC5")]),
        F("eop", [big("EOP")]),
    ], ["开启一个事务：对哪个地址、哪个端点、做什么",
        "例：IN → 地址 4 端点 1 = 69 84 98"]),
    ("SOF", [
        F("syc", [big("SYNC")]),
        F("pid", [big("PID"), small("SOF A5")]),
        F("adr", [("帧号", 12, False), big("FRAME(11)")]),
        F("crc", [big("CRC5")]),
        F("eop", [big("EOP")]),
    ], ["也属令牌类，但没有地址和端点；每 1 ms（高速每",
        "125 µs 微帧）广播一个，没人回应，不算事务"]),
    ("SPLIT", [
        F("syc", [big("SYNC")]),
        F("pid", [big("PID"), small("SPLIT 78")]),
        F("adr", [big("HUB(7)"), big("SC(1)")]),
        F("adr", [big("PORT(7) S(1)"), big("E(1) ET(2)")]),
        F("crc", [big("CRC5")]),
        F("eop", [big("EOP")]),
    ], ["只在高速线上，前缀在真正的令牌前；SC=0 开始（SSPLIT）、",
        "1 完成（CSPLIT）；S 低速、ET 端点类型；例：Hub 1 口 3"]),
    ("Data", [
        F("syc", [big("SYNC")]),
        F("pid", [big("PID"), small("DATA0 C3 / DATA1 4B"), small("DATA2 87 / MDATA 0F")]),
        F("pay", [big("PAYLOAD"), ("0..mps 字节", 12, False)], 150),
        F("crc", [big("CRC16")]),
        F("eop", [big("EOP")]),
    ], ["负载上限 = 端点的 mps：控制 8（低速）/ 64；批量 64（全速）/ 512（高速）；",
        "中断 8 / 64 / 1024；同步 1023（全速）/ 1024（高速）。DATA2/MDATA 只用于高速高带宽同步"]),
    ("Handshake", [
        F("syc", [big("SYNC")]),
        F("pid", [big("PID"), small("ACK D2 / NAK 5A / STALL 1E / NYET 96")], 170),
        F("eop", [big("EOP")]),
    ], ["整个包只有 PID 一个字节；由数据的接收方发；NYET 只在高速"]),
]

FOOT = ("SYNC：低速、全速 8 位（KJKJKJKK），高速 32 位；EOP：低速、全速是 SE0 两个位时间加一个 J。"
        "所有字段低位先发，PID 后的十六进制是线上那个字节")

X0 = 120          # left edge of the first field
BOXH = 46
GAP = 4           # between fields
PADX = 8
ROWSTEP = 102
TOP = 58


def main():
    out = []
    width = 840
    height = TOP + ROWSTEP * len(ROWS) + 14
    out.append(f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" '
               f'viewBox="0 0 {width} {height}">')
    out.append(f'<rect width="{width}" height="{height}" fill="white"/>')
    out.append(f'<text x="{width/2}" y="30" text-anchor="middle" font-family="{TEXT}" '
               f'font-size="17" font-weight="bold">USB 包的场布局：令牌 / SOF / SPLIT / 数据 / 握手</text>')
    for r, (name, fields, notes) in enumerate(ROWS):
        y = TOP + r * ROWSTEP
        out.append(f'<text x="{X0-18}" y="{y+BOXH/2+5}" text-anchor="end" font-family="{TEXT}" '
                   f'font-size="15" font-weight="bold">{name}</text>')
        x = X0
        for kind, lines, minw in fields:
            w = max(minw, max(tw(t, s, m) for t, s, m in lines) + 2 * PADX)
            fill, stroke = STY[kind]
            out.append(f'<rect x="{x:.1f}" y="{y}" width="{w:.1f}" height="{BOXH}" '
                       f'fill="{fill}" stroke="{stroke}" stroke-width="1"/>')
            sizes = [s for _, s, _ in lines]
            total = sum(s * 1.15 for s in sizes)
            ty = y + (BOXH - total) / 2
            for t, s, m in lines:
                ty += s * 1.15
                fam = MONO if m else TEXT
                out.append(f'<text x="{x + w/2:.1f}" y="{ty - s*0.22:.1f}" text-anchor="middle" '
                           f'font-family="{fam}" font-size="{s}">{escape(t)}</text>')
            x += w + GAP
        for i, line in enumerate(notes):
            out.append(f'<text x="{X0}" y="{y + BOXH + 17 + i*15}" font-family="{TEXT}" '
                       f'font-size="11.5" fill="#595959">{escape(line)}</text>')
    out.append(f'<text x="20" y="{height-12}" font-family="{TEXT}" font-size="11" '
               f'fill="#595959">{escape(FOOT)}</text>')
    out.append('</svg>')
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with open(OUT, "w") as f:
        f.write("\n".join(out) + "\n")
    print(os.path.normpath(OUT))


if __name__ == "__main__":
    main()
