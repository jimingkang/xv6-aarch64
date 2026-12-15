#!/usr/bin/env python3
"""Draw USB transaction kinds and their packet sequences as SVG.

The layer between packets (usb-packet-format.svg) and transfers
(usb-control-stages.svg): SETUP, IN, OUT, PING, isochronous, and the
split transactions a high-speed host uses through a hub's TT, each with
the packets it is made of, who sends each one, and the alternative
answers (ACK / NAK / STALL / NYET).

    python3 tools/usb_transactions_svg.py
writes doc/readme/rpi3/images/usb-transactions.svg
"""
import os
from html import escape

OUT = os.path.join(os.path.dirname(__file__), "..", "doc", "readme", "rpi3",
                   "images", "usb-transactions.svg")

TEXT = "'PingFang SC', 'Hiragino Sans GB', 'Noto Sans CJK SC', Helvetica, sans-serif"
MONO = "Menlo, 'DejaVu Sans Mono', monospace"

CLS = {  # packet class -> (fill, stroke)
    "tok": ("#FFEDD6", "#BF6000"),
    "dat": ("#E6E6FF", "#00008C"),
    "hs": ("#D6FFD6", "#008000"),
    "spl": ("#E4F7F7", "#168285"),
}
WHO = {"H": ("主机", "#1F6F8B"), "D": ("设备", "#B4561A"), "B": ("Hub", "#6B4FA0")}
BL = "#4D4D4D"
NOTE = "#595959"


def P(who, cls, name, sub=""):
    return ("pkt", who, cls, name, sub)


def ALT(*branches):
    """branches: (list of packets, note)"""
    return ("alt", branches)


# (title, subtitle lines, steps, trailing note for a straight sequence)
ROWS = [
    ("SETUP 事务", ["只在控制传输的 Setup 阶段", "例：枚举时的每个请求"], [
        P("H", "tok", "SETUP 2D", "地址·端点·CRC5"),
        P("H", "dat", "DATA0 C3", "8 字节请求·CRC16"),
        ALT(([P("D", "hs", "ACK D2")], "设备必须 ACK，不许 NAK；坏包就不回，主机重发"),),
    ]),
    ("IN 事务", ["控制 Data/Status、批量、中断", "例：键盘每 10 ms 一次"], [
        P("H", "tok", "IN 69", "地址·端点·CRC5"),
        ALT(([P("D", "dat", "DATA0/1", "≤ mps 字节·CRC16"), P("H", "hs", "ACK D2")],
             "有数据：设备发、主机收下回 ACK（键盘有按键）"),
            ([P("D", "hs", "NAK 5A")], "没数据，过会再问（键盘没按键）"),
            ([P("D", "hs", "STALL 1E")], "端点停止：请求不支持或出错")),
    ]),
    ("OUT 事务", ["控制 Data/Status、批量、中断", "例：Control Read 的状态阶段"], [
        P("H", "tok", "OUT E1", "地址·端点·CRC5"),
        P("H", "dat", "DATA0/1", "≤ mps 字节·CRC16"),
        ALT(([P("D", "hs", "ACK D2")], "收下了"),
            ([P("D", "hs", "NAK 5A")], "缓冲满，数据作废，主机重发"),
            ([P("D", "hs", "NYET 96")], "收下了，但下一包可能没空（仅高速）"),
            ([P("D", "hs", "STALL 1E")], "端点停止")),
    ]),
    ("PING 事务", ["仅高速批量/控制 OUT", "先问有没有空，再发数据"], [
        P("H", "tok", "PING B4", "地址·端点·CRC5"),
        ALT(([P("D", "hs", "ACK D2")], "有空，接着发 OUT 事务"),
            ([P("D", "hs", "NAK 5A")], "没空，过会再 PING"),
            ([P("D", "hs", "STALL 1E")], "端点停止")),
    ]),
    ("同步事务", ["Isochronous：音视频流", "无握手、不重传、不翻转"], [
        ALT(([P("H", "tok", "IN 69", "地址·端点·CRC5"), P("D", "dat", "DATA0", "≤ mps 字节·CRC16")],
             "设备发数据，主机不回握手；错了就丢"),
            ([P("H", "tok", "OUT E1", "地址·端点·CRC5"), P("H", "dat", "DATA0", "≤ mps 字节·CRC16")],
             "主机发数据，设备不回握手")),
    ]),
    ("Split 事务：非周期", ["控制、批量经 Hub 的 TT", "例：键盘枚举（日志 629–631）"], ("phases", [
        ("① 开始分割", [
            P("H", "spl", "SSPLIT 78", "SC=0·Hub·口号"), P("H", "tok", "SETUP/OUT/IN", "设备地址·端点"),
            P("H", "dat", "DATA0/1", "仅 SETUP/OUT 带"),
            ALT(([P("B", "hs", "ACK D2")], "Hub 收下，TT 去低速/全速线上执行"),
                ([P("B", "hs", "NAK 5A")], "TT 缓冲忙，稍后重发 SSPLIT"))]),
        ("② 完成分割", [
            P("H", "spl", "CSPLIT 78", "SC=1·Hub·口号"), P("H", "tok", "SETUP/OUT/IN", "同一个令牌"),
            ALT(([P("B", "dat", "DATA0/1", "IN 的结果")], "IN 的数据由 Hub 交回，主机不回握手"),
                ([P("B", "hs", "ACK D2")], "SETUP/OUT 已完成"),
                ([P("B", "hs", "NYET 96")], "TT 还没做完，再发 CSPLIT"),
                ([P("B", "hs", "NAK / STALL")], "设备在低速线上回的 NAK 或 STALL，原样交回"))]),
    ])),
    ("Split 事务：周期", ["中断、同步经 Hub 的 TT", "例：键盘轮询 地址 4 端点 1"], ("phases", [
        ("① 开始分割", [
            P("H", "spl", "SSPLIT 78", "SC=0·Hub 1·口 3"), P("H", "tok", "IN 69", "地址 4·端点 1")]),
        ("② 完成分割", [
            P("H", "spl", "CSPLIT 78", "SC=1·Hub 1·口 3"), P("H", "tok", "IN 69", "地址 4·端点 1"),
            ALT(([P("B", "dat", "DATA0/1", "8 字节报告")], "拿到报告；主机不回 ACK（TT 已在低速线上 ACK 过键盘）"),
                ([P("B", "hs", "NAK 5A")], "键盘没按键"),
                ([P("B", "hs", "NYET 96")], "TT 还没拿到结果，下个微帧再 CSPLIT"))]),
    ])),
]

TRANSFERS = [
    ("控制", "SETUP 事务 + 若干 IN/OUT 事务（+ 高速 PING）", "枚举：GET_DESCRIPTOR、SET_ADDRESS、SET_CONFIGURATION"),
    ("批量", "IN 或 OUT 事务（+ 高速 PING），有握手、可重传", "U 盘、USB Wi-Fi 网卡 MT7601U 的数据（ch1–5）"),
    ("中断", "按 bInterval 周期性的 IN 或 OUT 事务，有握手", "键盘 EP1 IN 每 10 ms（ch6）、Hub 状态变化（ch7）"),
    ("同步", "按周期的 IN 或 OUT 事务，无握手、不重传", "摄像头、音频"),
]

X0 = 20
LABW = 222
SX = X0 + LABW + 22      # first packet x
PW, PH = 150, 40         # packet chip size
PILL = 32
GAP = 26
VSTEP = PH + 12


def tw(s, size):
    return sum(size if ord(c) > 0x2E80 else size * 0.58 for c in s)


def text(o, x, y, s, size, fam=TEXT, anchor="start", fill="#1a1a1a", bold=False):
    b = ' font-weight="bold"' if bold else ""
    o.append(f'<text x="{x:.1f}" y="{y:.1f}" text-anchor="{anchor}" font-family="{fam}" '
             f'font-size="{size}" fill="{fill}"{b}>{escape(s)}</text>')


def arrow(o, x0, y0, x1, y1):
    o.append(f'<path d="M{x0:.1f},{y0:.1f} L{x1-6:.1f},{y1:.1f}" stroke="#777" stroke-width="1.3" fill="none"/>')
    o.append(f'<path d="M{x1:.1f},{y1:.1f} l-7,-3.5 v7 z" fill="#777"/>')


def chip(o, x, y, p):
    _, who, cls, name, sub = p
    fill, edge = CLS[cls]
    lab, col = WHO[who]
    o.append(f'<rect x="{x:.1f}" y="{y:.1f}" width="{PW}" height="{PH}" rx="4" fill="{fill}" '
             f'stroke="{edge}" stroke-width="1.1"/>')
    o.append(f'<path d="M{x+4:.1f},{y:.1f} H{x+PILL:.1f} V{y+PH:.1f} H{x+4:.1f} '
             f'Q{x:.1f},{y+PH:.1f} {x:.1f},{y+PH-4:.1f} V{y+4:.1f} Q{x:.1f},{y:.1f} {x+4:.1f},{y:.1f} Z" '
             f'fill="{col}"/>')
    text(o, x + PILL / 2, y + PH / 2 + 4, lab, 10.5 if who != "B" else 10, anchor="middle",
         fill="white", bold=True)
    cx = x + PILL + (PW - PILL) / 2
    if sub:
        text(o, cx, y + 17, name, 12.5, MONO, "middle", bold=True)
        text(o, cx, y + 32, sub, 10, anchor="middle", fill="#333")
    else:
        text(o, cx, y + PH / 2 + 5, name, 12.5, MONO, "middle", bold=True)


def seq_width(n):
    return n * PW + (n - 1) * GAP


def nlines(steps):
    return max([len(s[1]) for s in steps if s[0] == "alt"] + [1])


def row_lines(steps):
    if isinstance(steps, tuple) and steps[0] == "phases":
        return sum(nlines(st) for _, st in steps[1])
    return nlines(steps)


PHW = 84


def draw_entry(o, y, steps):
    if not (isinstance(steps, tuple) and steps[0] == "phases"):
        draw_row(o, y, steps)
        return
    for tag, st in steps[1]:
        o.append(f'<rect x="{SX:.1f}" y="{y+8:.1f}" width="{PHW}" height="{PH-16}" rx="12" '
                 f'fill="#FFF8E1" stroke="#C9A227"/>')
        text(o, SX + PHW / 2, y + PH / 2 + 4.5, tag, 12, anchor="middle", bold=True, fill="#7a5a00")
        draw_row(o, y, st, SX + PHW + GAP, (SX + PHW, y + PH / 2))
        if all(x[0] == "pkt" for x in st) and "SSPLIT" in st[0][3]:
            n = len(st)
            text(o, SX + PHW + GAP + seq_width(n) + 10, y + PH / 2 + 5,
                 "没有握手：TT 按微帧调度去低速线上问键盘", 12, fill=NOTE)
        y += nlines(st) * VSTEP


def draw_row(o, y, steps, x=None, prev=None):
    """Returns the number of lines (alternatives) the row used."""
    x = SX if x is None else x
    lines = 1
    for st in steps:
        if st[0] == "pkt":
            if prev:
                arrow(o, prev[0], prev[1], x, y + PH / 2)
            chip(o, x, y, st)
            prev = (x + PW, y + PH / 2)
            x += PW + GAP
            continue
        branches = st[1]
        lines = len(branches)
        fx = x - GAP / 2 if prev else x - GAP / 2
        if prev:
            o.append(f'<path d="M{prev[0]:.1f},{prev[1]:.1f} H{fx:.1f}" stroke="#777" stroke-width="1.3"/>')
        else:
            o.append(f'<path d="M{X0+LABW:.1f},{y+PH/2:.1f} H{fx:.1f}" stroke="#777" stroke-width="1.3"/>')
        if lines > 1:
            o.append(f'<path d="M{fx:.1f},{y+PH/2:.1f} V{y+PH/2+(lines-1)*VSTEP:.1f}" '
                     f'stroke="#777" stroke-width="1.3"/>')
        for i, (pkts, note) in enumerate(branches):
            by = y + i * VSTEP
            arrow(o, fx, by + PH / 2, x, by + PH / 2)
            bx = x
            for j, p in enumerate(pkts):
                if j:
                    arrow(o, bx - GAP, by + PH / 2, bx, by + PH / 2)
                chip(o, bx, by, p)
                bx += PW + GAP
            text(o, bx - GAP + 10, by + PH / 2 + 5, note, 12, fill=NOTE)
    return lines


def main():
    W = 1460
    top = 120
    heights = []
    for _, _, steps in ROWS:
        heights.append(max(row_lines(steps) * VSTEP, 66) + 26)
    ty = top + sum(heights) + 20
    H = ty + 34 + 26 * len(TRANSFERS) + 40
    o = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H:.0f}" viewBox="0 0 {W} {H:.0f}">',
         f'<rect width="{W}" height="{H:.0f}" fill="white"/>']
    text(o, W / 2, 30, "USB 事务的类别与包序列：包 → 事务 → 传输 的中间一层", 19, anchor="middle", bold=True)
    text(o, W / 2, 54, "事务 = 主机发一个令牌开头、到握手（或无握手）结束的一问一答；每种事务由固定几种包按固定顺序组成。"
         "SOF 只有一个包、没人回应，不算事务。", 12.5, anchor="middle", fill=NOTE)
    # legend
    lx = X0
    for k in ("H", "D", "B"):
        lab, col = WHO[k]
        o.append(f'<rect x="{lx}" y="72" width="34" height="18" rx="4" fill="{col}"/>')
        text(o, lx + 17, 85, lab, 10.5, anchor="middle", fill="white", bold=True)
        text(o, lx + 40, 85, {"H": "主机发", "D": "设备发", "B": "Hub（TT）代设备发"}[k], 12, fill=BL)
        lx += 40 + tw({"H": "主机发", "D": "设备发", "B": "Hub（TT）代设备发"}[k], 12) + 22
    for k, name in (("tok", "令牌包"), ("spl", "SPLIT 前缀（特殊令牌）"), ("dat", "数据包"), ("hs", "握手包")):
        fill, edge = CLS[k]
        o.append(f'<rect x="{lx}" y="73" width="24" height="16" rx="3" fill="{fill}" stroke="{edge}"/>')
        text(o, lx + 30, 85, name, 12, fill=BL)
        lx += 30 + tw(name, 12) + 22
    text(o, lx, 85, "竖线分叉 = 只会出现其中一种回应", 12, fill=BL)
    y = top
    for (title, subs, steps), h in zip(ROWS, heights):
        o.append(f'<line x1="{X0}" y1="{y-12:.1f}" x2="{W-20}" y2="{y-12:.1f}" stroke="#e2e2e2"/>')
        o.append(f'<rect x="{X0}" y="{y:.1f}" width="{LABW}" height="{h-26:.1f}" rx="6" fill="#F4F4F4" '
                 f'stroke="#BDBDBD"/>')
        text(o, X0 + 12, y + 20, title, 14.5, bold=True)
        for i, s in enumerate(subs):
            text(o, X0 + 12, y + 38 + i * 16, s, 11.5, fill=NOTE)
        draw_entry(o, y, steps)
        y += h
    # transfers table
    o.append(f'<line x1="{X0}" y1="{ty-12:.1f}" x2="{W-20}" y2="{ty-12:.1f}" stroke="#bbb"/>')
    text(o, X0, ty + 10, "往上一层：四种传输各用哪些事务", 15, bold=True)
    cols = (X0, X0 + 70, X0 + 520)
    for i, (k, how, eg) in enumerate(TRANSFERS):
        yy = ty + 38 + i * 26
        text(o, cols[0], yy, k + "传输", 13, bold=True)
        text(o, cols[1], yy, how, 13)
        text(o, cols[2], yy, "例：" + eg, 13, fill=NOTE)
    text(o, X0, H - 14, "PID 后的十六进制是线上字节；包的字段格式见 usb-packet-format.svg，控制传输三阶段展开见 usb-control-stages.svg。",
         11.5, fill=NOTE)
    o.append("</svg>")
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with open(OUT, "w") as f:
        f.write("\n".join(o) + "\n")
    print(os.path.normpath(OUT))


if __name__ == "__main__":
    main()
