#!/usr/bin/env python3
"""Draw the three EP0 control-transfer sequences (book figure
fig:usb-control-stages, USB 2.0 spec figure 8-37) as SVG.

Same coordinates and colours as the TikZ figure in
xv6-book/chapters/07-drivers.tex.

    python3 tools/usb_control_stages_svg.py
writes doc/readme/rpi3/images/usb-control-stages.svg
"""
import os
from html import escape

OUT = os.path.join(os.path.dirname(__file__), "..", "doc", "readme", "rpi3",
                   "images", "usb-control-stages.svg")

TEXT = "'PingFang SC', 'Hiragino Sans GB', 'Noto Sans CJK SC', Helvetica, sans-serif"
K = 6.0                 # px per mm of the TikZ picture
X0, Y0 = -34.0, 20.0    # TikZ point mapped to the SVG origin
BW, BH = 17.0, 7.5      # box size in mm

FILL = {"su": "#DBF4F5", "dt": "#E8E8FF", "st": "#FFEDD6"}
STROKE = "#606060"
DP = "#464646"
BL = "#4D4D4D"


def px(x):
    return (x - X0) * K


def py(y):
    return (Y0 - y) * K


# (row label, y, [(kind, x, token, data pid)], [(x0, x1, stage)])
ROWS = [
    ("Control|Write", 0, [
        ("su", 0, "SETUP (0)", "DATA0"),
        ("dt", 22, "OUT (1)", "DATA1"),
        ("dt", 44, "OUT (0)", "DATA0"),
        ("dots", 63, "", ""),
        ("dt", 82, "OUT (0/1)", "DATA0/1"),
        ("st", 106, "IN (1)", "DATA1"),
    ], [(-8.5, 8.5, "Setup Stage"), (13.5, 90.5, "Data Stage"), (97.5, 114.5, "Status Stage")]),
    ("Control|Read", -16, [
        ("su", 0, "SETUP (0)", "DATA0"),
        ("dt", 22, "IN (1)", "DATA1"),
        ("dt", 44, "IN (0)", "DATA0"),
        ("dots", 63, "", ""),
        ("dt", 82, "IN (0/1)", "DATA0/1"),
        ("st", 106, "OUT (1)", "DATA1"),
    ], []),
    ("No-data|Control", -36, [
        ("su", 0, "SETUP (0)", "DATA0"),
        ("st", 22, "IN (1)", "DATA1"),
    ], [(-8.5, 8.5, "Setup Stage"), (13.5, 30.5, "Status Stage")]),
]

NOTES = [
    "框里是令牌（SETUP/OUT/IN）与其后数据包的 PID 编号，框下是实际的数据包类型；每个框是一个事务（令牌 + 数据 + 握手，握手未画）。",
    "三处不变量：SETUP 恒用 DATA0；Data 阶段第一包用 DATA1、之后逐包翻转（··· 表示按 wLength 重复若干包）；",
    "Status 阶段恒为反方向的零长 DATA1。No-data Control（如 SET_ADDRESS、SET_CONFIGURATION）没有 Data 阶段。",
]


def brace(x0, x1, y):
    """Upward curly brace from x0 to x1 at height y (mm), like TikZ brace."""
    a, r = 4 / 2.845, 2 / 2.845           # amplitude 4pt, raise 2pt in mm
    yb = y + r
    xm = (x0 + x1) / 2
    q = a / 2
    return ("M{:.1f},{:.1f} Q{:.1f},{:.1f} {:.1f},{:.1f} L{:.1f},{:.1f} "
            "Q{:.1f},{:.1f} {:.1f},{:.1f} Q{:.1f},{:.1f} {:.1f},{:.1f} "
            "L{:.1f},{:.1f} Q{:.1f},{:.1f} {:.1f},{:.1f}").format(
        px(x0), py(yb), px(x0), py(yb + q), px(x0 + q), py(yb + q),
        px(xm - q), py(yb + q), px(xm), py(yb + q), px(xm), py(yb + a),
        px(xm), py(yb + q), px(xm + q), py(yb + q),
        px(x1 - q), py(yb + q), px(x1), py(yb + q), px(x1), py(yb))


def main():
    w = px(120)
    h = py(-58)
    o = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{w:.0f}" height="{h:.0f}" '
         f'viewBox="0 0 {w:.0f} {h:.0f}">',
         f'<rect width="{w:.0f}" height="{h:.0f}" fill="white"/>',
         f'<text x="{w/2:.0f}" y="26" text-anchor="middle" font-family="{TEXT}" font-size="17" '
         f'font-weight="bold">端点 0 control 传输的三种序列（USB 2.0 规范图 8-37）</text>']
    for label, y, cells, stages in ROWS:
        l1, l2 = label.split("|")
        for i, t in enumerate((l1, l2)):
            o.append(f'<text x="{px(-11):.1f}" y="{py(y) - 3 + i*16:.1f}" text-anchor="end" '
                     f'font-family="{TEXT}" font-size="13.5" font-weight="bold" fill="{BL}">{t}</text>')
        for kind, x, tok, pid in cells:
            if kind == "dots":
                o.append(f'<text x="{px(x):.1f}" y="{py(y)+5:.1f}" text-anchor="middle" '
                         f'font-family="{TEXT}" font-size="18">···</text>')
                continue
            o.append(f'<rect x="{px(x - BW/2):.1f}" y="{py(y + BH/2):.1f}" width="{BW*K:.1f}" '
                     f'height="{BH*K:.1f}" rx="4" fill="{FILL[kind]}" stroke="{STROKE}" stroke-width="1"/>')
            o.append(f'<text x="{px(x):.1f}" y="{py(y)+5:.1f}" text-anchor="middle" '
                     f'font-family="{TEXT}" font-size="14">{escape(tok)}</text>')
            o.append(f'<text x="{px(x):.1f}" y="{py(y - 3.9)+16:.1f}" text-anchor="middle" '
                     f'font-family="{TEXT}" font-size="13" fill="{DP}">{pid}</text>')
        for x0, x1, name in stages:
            yb = y + 4.5
            o.append(f'<path d="{brace(x0, x1, yb)}" fill="none" stroke="#8C8C8C" stroke-width="1"/>')
            o.append(f'<text x="{px((x0+x1)/2):.1f}" y="{py(yb + 2.3) - 8:.1f}" text-anchor="middle" '
                     f'font-family="{TEXT}" font-size="13.5" font-weight="bold" fill="{BL}">{name}</text>')
    for i, n in enumerate(NOTES):
        o.append(f'<text x="20" y="{py(-48) + i*19:.1f}" font-family="{TEXT}" font-size="12.5" '
                 f'fill="#595959">{escape(n)}</text>')
    o.append("</svg>")
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with open(OUT, "w") as f:
        f.write("\n".join(o) + "\n")
    print(os.path.normpath(OUT))


if __name__ == "__main__":
    main()
