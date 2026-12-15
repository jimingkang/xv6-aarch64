#!/usr/bin/env python3
"""Draw the keyboard's data transfers (interrupt IN on ch6) as a timing
diagram: microframes left to right, four lanes top to bottom -- software,
DWC2 channel 6, the high-speed bus (DWC2 <-> first-level hub) and the
low-speed bus (hub TT <-> keyboard).

Three polls: no key (NAK), 'a' pressed (NYET then DATA0), released (DATA1).
Register and software steps follow kernel/drivers/usb/host/dwc2.c
(dwc2_interrupt_rx_start, dwc2_interrupt_rx_irq_fast,
dwc2_interrupt_rx_complete) and kernel/drivers/input/usbkbd.c.  The exact
microframe in which the TT runs the low-speed transaction is illustrative.

    python3 tools/usbkbd_data_svg.py
writes doc/readme/rpi3/images/usbkbd-data-transfer.svg
(the book uses xv6-book/figure/usbkbd-data-transfer.pdf, via rsvg-convert -f pdf).
"""
import os
from html import escape

OUT = os.path.join(os.path.dirname(__file__), "..", "doc", "readme", "rpi3",
                   "images", "usbkbd-data-transfer.svg")

TEXT = "'PingFang SC', 'Hiragino Sans GB', 'Noto Sans CJK SC', Helvetica, sans-serif"
MONO = "Menlo, 'DejaVu Sans Mono', monospace"

CLS = {"tok": ("#FFEDD6", "#BF6000"), "dat": ("#E6E6FF", "#00008C"),
       "hs": ("#D6FFD6", "#008000"), "spl": ("#E4F7F7", "#168285")}
WHO = {"H": "#1F6F8B", "D": "#B4561A", "T": "#6B4FA0"}


def P(who, cls, s):
    return (who, cls, s)


SS = [P("H", "spl", "SSPLIT  Hub1·口3"), P("H", "tok", "IN  69 84 98")]
CS = [P("H", "spl", "CSPLIT  Hub1·口3"), P("H", "tok", "IN  69 84 98")]

# block: title, slot labels, hs {slot: packets}, ls (a, b, packets),
#        dwc [(a, b, text)], sw [(a, b, text)]
BLOCKS = [
    ("轮询 1：没按键 → NAK", ["µf n", "µf n+1", "µf n+2", "之后"],
     {0: SS + [("", "", "（周期型 SSPLIT 无握手）")],
      2: CS + [P("T", "hs", "← NAK 5A")]},
     (1, 1, [P("T", "tok", "IN 69 84 98"), P("D", "hs", "← NAK 5A")]),
     [(0, 0, "武装 ch6：HCSPLT = 8000c083，HCTSIZ = 8 B / 1 包 / DATA0，HCDMA = report，HCCHAR 置 CHENA"),
      (1, 1, "HCINT.ACK = SSPLIT 已发完；快速路径置 COMPSPLT，等 2 个微帧"),
      (2, 2, "HCINT.NAK：这次没有报告"),
      (3, 3, "释放 ch6；retry_work 延后 bInterval")],
     [(0, 2, "URB 已提交，类驱动什么都不用做：寄存器配好就返回，不忙等 HCINT"),
      (3, 3, "10 ms 后 dwc2_periodic_wq 重新武装 ch6")]),
    ("轮询 2：按下 a → NYET，再 CSPLIT 拿到 DATA0", ["µf m", "µf m+1", "µf m+2", "µf m+3", "之后"],
     {0: SS,
      2: CS + [P("T", "hs", "← NYET 96")],
      3: CS + [P("T", "dat", "← DATA0 00 00 04…")]},
     (1, 1, [P("T", "tok", "IN 69 84 98"), P("D", "dat", "← DATA0 8 B"), P("T", "hs", "ACK D2 →")]),
     [(0, 0, "同上武装，PID = DATA0"),
      (1, 1, "HCINT.ACK → 改发 CSPLIT"),
      (2, 2, "HCINT.NYET：TT 还没结果；同一帧内重试（≤ 3 次），等 1 µf"),
      (3, 3, "DMA 写 report[8]；HCINT.XFERCOMPL；HAINT bit 6 → GINTSTS.HCHINT → IRQ 9"),
      (4, 4, "屏蔽 ch6，schedule_work")],
     [(0, 2, "（等待中，CPU 不参与）"),
      (3, 4, "HCD work：dc ivac、actual_length = 8、PID 翻转为 DATA1、giveback → usbkbd_irq_complete() → queue_work(usbkbd_wq) → usbkbd_rx_work()：新键 0x04 → consoleintr('a')、input_report_key(KEY_A, 1)、input_sync → usb_submit_urb() 重新提交")]),
    ("轮询 k：松开 → DATA1 全 0", ["µf p", "µf p+1", "µf p+2", "之后"],
     {0: SS,
      2: CS + [P("T", "dat", "← DATA1 00 00 00…")]},
     (1, 1, [P("T", "tok", "IN 69 84 98"), P("D", "dat", "← DATA1 8 B"), P("T", "hs", "ACK D2 →")]),
     [(0, 0, "武装，PID = DATA1"),
      (1, 1, "HCINT.ACK → CSPLIT"),
      (2, 2, "XFERCOMPL → IRQ 9"),
      (3, 3, "PID 翻回 DATA0")],
     [(0, 1, "中间若干次轮询都是 NAK，各隔 10 ms"),
      (2, 3, "usbkbd_rx_work()：0x04 不见了 → input_report_key(KEY_A, 0)、input_sync；重新提交")]),
]

LANES = [("软件", "usbkbd / HCD work", 150), ("DWC2 ch6", "寄存器与中断", 112),
         ("高速线", "DWC2 ↔ 第一级 Hub", 100), ("低速线", "Hub 的 TT ↔ 键盘", 100)]

LEFT = 150
SW = 126
BGAP = 46
TOP = 104


def tw(s, size, mono=False):
    return sum(size if ord(c) > 0x2E80 else size * (0.602 if mono else 0.62) for c in s)


def text(o, x, y, s, size, fam=TEXT, anchor="start", fill="#1a1a1a", bold=False):
    b = ' font-weight="bold"' if bold else ""
    o.append(f'<text x="{x:.1f}" y="{y:.1f}" text-anchor="{anchor}" font-family="{fam}" '
             f'font-size="{size}" fill="{fill}"{b}>{escape(s)}</text>')


def wrap(s, width, size):
    """Greedy wrap that keeps ASCII words (identifiers, register names) whole."""
    toks, cur = [], ""
    for ch in s:
        if ord(ch) < 0x2E80 and not ch.isspace() and ch not in "，；、（）：":
            cur += ch
        else:
            if cur:
                toks.append(cur)
                cur = ""
            toks.append(ch)
    if cur:
        toks.append(cur)
    lines, line = [], ""
    for t in toks:
        if tw(line + t, size) <= width:
            line += t
            continue
        if line.strip():
            lines.append(line.rstrip())
        line = "" if t.isspace() else t
        while tw(line, size) > width:          # a single over-long word
            k = len(line)
            while k > 1 and tw(line[:k], size) > width:
                k -= 1
            lines.append(line[:k])
            line = line[k:]
    if line.strip():
        lines.append(line.rstrip())
    return lines


def chips(o, x, y, w, pkts):
    for who, cls, s in pkts:
        if not cls:
            text(o, x + 2, y + 13, s, 9.5, fill="#777")
            y += 20
            continue
        fill, edge = CLS[cls]
        o.append(f'<rect x="{x:.1f}" y="{y:.1f}" width="{w:.1f}" height="20" rx="3" fill="{fill}" '
                 f'stroke="{edge}" stroke-width="0.9"/>')
        o.append(f'<rect x="{x:.1f}" y="{y:.1f}" width="5" height="20" rx="1.5" fill="{WHO[who]}"/>')
        fam = MONO if all(ord(c) < 0x2E80 for c in s.replace("·", "").replace("←", "").replace("→", "").replace("…", "")) else TEXT
        text(o, x + 9, y + 14, s, 10, fam)
        y += 23


def main():
    lane_y = []
    y = TOP + 56
    for _, _, h in LANES:
        lane_y.append((y, h))
        y += h + 6
    bottom = y
    xs = []
    x = LEFT
    for b in BLOCKS:
        xs.append(x)
        x += len(b[1]) * SW + BGAP
    W = x - BGAP + 20
    o = []
    # lanes
    for (name, sub, h), (ly, _) in zip(LANES, lane_y):
        o.append(f'<rect x="12" y="{ly}" width="{W-24}" height="{h}" rx="4" fill="#FAFAFA" stroke="#E0E0E0"/>')
        text(o, 22, ly + 24, name, 14, bold=True)
        text(o, 22, ly + 42, sub, 11, fill="#666")
    for bi, (title, slots, hs, ls, dwc, sw) in enumerate(BLOCKS):
        bx = xs[bi]
        bw = len(slots) * SW
        o.append(f'<rect x="{bx}" y="{TOP}" width="{bw-6}" height="28" rx="4" fill="#263238"/>')
        text(o, bx + 10, TOP + 19, title, 13, fill="white", bold=True)
        for i, s in enumerate(slots):
            sx = bx + i * SW
            text(o, sx + SW / 2 - 3, TOP + 47, s, 11.5, MONO if s.isascii() or "µf" in s else TEXT,
                 "middle", fill="#555")
            o.append(f'<line x1="{sx:.1f}" y1="{TOP+52}" x2="{sx:.1f}" y2="{bottom-6}" stroke="#D0D0D0" '
                     f'stroke-dasharray="3 3"/>')
        o.append(f'<line x1="{bx+bw:.1f}" y1="{TOP+52}" x2="{bx+bw:.1f}" y2="{bottom-6}" stroke="#D0D0D0" '
                 f'stroke-dasharray="3 3"/>')
        # software lane
        ly, lh = lane_y[0]
        for a, b, t in sw:
            x0 = bx + a * SW + 6
            w = (b - a + 1) * SW - 14
            for k, ln in enumerate(wrap(t, w, 11)):
                text(o, x0, ly + 18 + k * 15, ln, 11, fill="#333")
        # dwc lane
        ly, lh = lane_y[1]
        for a, b, t in dwc:
            x0 = bx + a * SW + 6
            w = (b - a + 1) * SW - 14
            for k, ln in enumerate(wrap(t, w, 10.5)):
                text(o, x0, ly + 18 + k * 14, ln, 10.5, fill="#7a3d00")
        # hs lane
        ly, lh = lane_y[2]
        for s, pk in hs.items():
            chips(o, bx + s * SW + 5, ly + 8, SW - 14, pk)
        # ls lane
        ly, lh = lane_y[3]
        a, b, pk = ls
        chips(o, bx + a * SW + 5, ly + 8, (b - a + 1) * SW - 14, pk)
        # break marks between blocks
        if bi < len(BLOCKS) - 1:
            mx = bx + bw + BGAP / 2 - 3
            text(o, mx, TOP + 47, "≈10 ms" if bi == 0 else "…", 11, anchor="middle", fill="#999")
            for k in range(4):
                o.append(f'<path d="M{mx-6},{TOP+60+k*12} l12,-6" stroke="#BBB"/>')
    notes = [
        "每次中断传输只有一个 IN 事务；键盘是低速设备，这个事务在高速线上拆成 SSPLIT（把 IN 交给 TT）和 CSPLIT（取结果），中间由 TT 在低速线上真正去问键盘。"
        "周期型 SSPLIT 在线上没有握手，DWC2 发完后在 HCINT 里置 ACK 位，xv6 据此转入 CSPLIT。",
        "CSPLIT 的回答：NAK = 键盘没按键（TT 原样转回），NYET = TT 还没拿到结果（同一帧内再来），DATA0/1 = 报告。拿到数据主机不回 ACK，TT 已在低速线上 ACK 过键盘。"
        "PID 只在拿到数据后翻转。NAK 后等 bInterval（10 ms）再问；拿到报告后类驱动马上重新提交 URB。",
        "微帧 125 µs；TT 在哪个微帧执行低速事务是示意。寄存器与函数名见 dwc2.c 的 dwc2_interrupt_rx_start / dwc2_interrupt_rx_irq_fast / dwc2_interrupt_rx_complete 和 usbkbd.c。",
    ]
    y = bottom + 8
    for n in notes:
        for ln in wrap(n, W - 40, 12):
            text(o, 20, y + 12, ln, 12, fill="#595959")
            y += 18
    H = y + 10
    head = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{W:.0f}" height="{H:.0f}" viewBox="0 0 {W:.0f} {H:.0f}">',
            f'<rect width="{W:.0f}" height="{H:.0f}" fill="white"/>']
    text(head, W / 2, 30, "键盘的数据传输：ch6 上的中断 IN，按微帧展开到包、寄存器和软件", 19, anchor="middle", bold=True)
    text(head, W / 2, 54, "地址 4、EP1 IN、mps 8、bInterval 10 ms，经第一级 Hub（地址 1）口 3 的 TT；三次轮询：没按键、按下 a、松开",
         12.5, anchor="middle", fill="#595959")
    lx = 20
    for k, name in (("H", "主机发"), ("T", "TT 发"), ("D", "键盘发")):
        head.append(f'<rect x="{lx}" y="70" width="10" height="16" rx="2" fill="{WHO[k]}"/>')
        text(head, lx + 16, 83, name, 12, fill="#4D4D4D")
        lx += 16 + tw(name, 12) + 20
    for k, name in (("spl", "SPLIT"), ("tok", "令牌"), ("dat", "数据"), ("hs", "握手")):
        fill, edge = CLS[k]
        head.append(f'<rect x="{lx}" y="70" width="22" height="16" rx="3" fill="{fill}" stroke="{edge}"/>')
        text(head, lx + 28, 83, name, 12, fill="#4D4D4D")
        lx += 28 + tw(name, 12) + 20
    text(head, lx, 83, "棕色字 = DWC2 寄存器动作", 12, fill="#7a3d00")
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with open(OUT, "w") as f:
        f.write("\n".join(head + o + ["</svg>"]) + "\n")
    print(os.path.normpath(OUT))


if __name__ == "__main__":
    main()
