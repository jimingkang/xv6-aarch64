#!/usr/bin/env python3
"""Draw every USB transfer of the keyboard bring-up, from port detection
to the 10 ms interrupt polls, broken into stages and transactions.

Source: doc/readme/rpi3/logs/pi3bplus-usbkbd-bytes-trace2.log (Pi 3B+,
keyboard 2a7a:8a47 on port 3 of the LAN7515 first-level hub).  Each row is
one transfer (one control() call or one interrupt URB completion); each
chip is one transaction, coloured by the stage it belongs to.

    python3 tools/usbkbd_flow_svg.py
writes doc/readme/rpi3/images/usbkbd-transfers-flow.svg
(the book uses xv6-book/figure/usbkbd-transfers-flow.pdf, made with
 rsvg-convert -f pdf).
"""
import os
from html import escape

OUT = os.path.join(os.path.dirname(__file__), "..", "doc", "readme", "rpi3",
                   "images", "usbkbd-transfers-flow.svg")

TEXT = "'PingFang SC', 'Hiragino Sans GB', 'Noto Sans CJK SC', Helvetica, sans-serif"
MONO = "Menlo, 'DejaVu Sans Mono', monospace"

STAGE = {  # fill, stroke, label
    "S": ("#DBF4F5", "#168285", "Setup"),
    "D": ("#E8E8FF", "#00008C", "Data"),
    "T": ("#FFEDD6", "#BF6000", "Status"),
    "I": ("#E8E8FF", "#00008C", "中断 IN"),
    "N": ("#EFEFEF", "#7A7A7A", "中断 IN"),
}


def setup():
    return ("S", "SETUP", "D0·8B")


def din(pid, n):
    return ("D", "IN", "D%d·%dB" % (pid, n))


def st_out():
    return ("T", "OUT", "D1·0B")


def st_in():
    return ("T", "IN", "D1·0B")


def read(lengths):
    """Control Read: SETUP, IN data packets with toggling PID, OUT status."""
    return [setup()] + [din(1 - i % 2, n) for i, n in enumerate(lengths)] + [st_out()]


def nodata():
    return [setup(), st_in()]


# phase = (title, note, [rows]); row = (log line, name, kind, [transactions], result, dim)
PHASES = [
    ("① 发现", "ch0 → 第一级 Hub（地址 1，高速直连，EP0 mps 64）；启动时逐口问状态，热插拔时先由 ch7 的中断 IN 拿到位图 08（口 3 变化）", [
        ("614", "GET_STATUS(口 3)", "Hub 类 · Control Read", read([4]),
         "01 03 01 00：已连接、低速；变化位 C_CONNECTION", False),
    ]),
    ("② 复位口 3", "仍是 ch0 → Hub 地址 1；复位后口才使能，Hub 才会把包转给键盘", [
        ("619", "SET_FEATURE(PORT_RESET)", "Hub 类 · No-data", nodata(), "让 Hub 在口 3 上发复位信号", False),
        ("621", "GET_STATUS(口 3)", "Hub 类 · Control Read", read([4]),
         "03 03 11 00：已使能、低速；变化位 C_CONNECTION + C_RESET", False),
        ("625", "CLEAR_FEATURE(C_PORT_CONNECTION)", "Hub 类 · No-data", nodata(), "清掉“连接变化”位", False),
        ("627", "CLEAR_FEATURE(C_PORT_RESET)", "Hub 类 · No-data", nodata(), "清掉“复位完成”位", False),
    ]),
    ("③ 枚举", "ch0 → 键盘 EP0；键盘是低速设备，下面每个事务在高速线上都是 SSPLIT + CSPLIT 两步（经 Hub 1 的 TT）", [
        ("633", "GET_DESCRIPTOR(设备, 8)", "地址 0 · Control Read", read([8]),
         "12 01 10 01 00 00 00 08：先只读 8 字节，拿到 bMaxPacketSize0 = 8", False),
        ("644", "GET_DESCRIPTOR(设备, 18)", "地址 0 · Control Read", read([8, 8, 2]),
         "完整设备描述符：VID 2a7a、PID 8a47、1 个配置", False),
        ("650", "SET_ADDRESS(4)", "地址 0 · No-data", nodata(),
         "状态阶段完成后键盘改用地址 4", False),
        ("660", "GET_DESCRIPTOR(配置, 9)", "地址 4 · Control Read", read([8, 1]),
         "09 02 3b 00 …：wTotalLength = 0x3b = 59", False),
        ("681", "GET_DESCRIPTOR(配置, 59)", "地址 4 · Control Read", read([8, 8, 8, 8, 8, 8, 8, 3]),
         "配置 + 2 个接口 + HID + 端点；接口 0 = 3/1/1 boot 键盘，EP1 IN 0x81", False),
        ("693", "GET_DESCRIPTOR(配置, 9 / 59)", "旧内核重复读", read([8, 1]),
         "693、714 两行是旧内核把配置描述符又读了一遍，38c8c1e 已去掉", True),
        ("723", "SET_CONFIGURATION(1)", "地址 4 · No-data", nodata(),
         "选配置 1，端点 EP1 IN 从此可用", False),
    ]),
    ("④ HID 驱动 probe", "usb_match 命中 usbhid-keyboard，usbkbd_probe() 发两个 HID 类请求（ch0 → 地址 4 EP0，仍经 TT）", [
        ("732", "SET_PROTOCOL(0)", "HID 类 · No-data", nodata(), "21 0b …：用 boot 协议，报告固定 8 字节", False),
        ("736", "SET_IDLE(0)", "HID 类 · No-data", nodata(), "21 0a …：只在按键变化时报告，不重复发", False),
    ]),
    ("⑤ 数据", "中断传输：ch6 → 地址 4 EP1 IN，bInterval 10 ms；每次传输只有一个 IN 事务、没有阶段，经 TT 拆成 SSPLIT + CSPLIT", [
        ("741…", "每 10 ms 一次中断传输", "地址 4 EP1 · Interrupt IN",
         [("N", "IN", "NAK"), ("N", "IN", "NAK"), ("I", "IN", "D0·8B"), ("N", "IN", "NAK"),
          ("I", "IN", "D1·8B"), ("N", "IN", "NAK")],
         "NAK = 没按键；D0 00 00 04 00… = 按下 a；D1 全 0 = 松开（PID 只在拿到数据时翻转）", False),
    ]),
]

W = 1440
X0 = 18
LINEW = 52
NAMEX = X0 + LINEW
NAMEW = 262
CX = NAMEX + NAMEW + 10
CHW, CHH, CHG = 58, 34, 4
SGAP = 10
RX = CX + 10 * (CHW + CHG) + 2 * SGAP + 14
ROWH = 62


def tw(s, size):
    return sum(size if ord(c) > 0x2E80 else size * 0.58 for c in s)


def text(o, x, y, s, size, fam=TEXT, anchor="start", fill="#1a1a1a", bold=False):
    b = ' font-weight="bold"' if bold else ""
    o.append(f'<text x="{x:.1f}" y="{y:.1f}" text-anchor="{anchor}" font-family="{fam}" '
             f'font-size="{size}" fill="{fill}"{b}>{escape(s)}</text>')


def wrap(s, width, size):
    lines, cur = [], ""
    for ch in s:
        if tw(cur + ch, size) > width:
            lines.append(cur)
            cur = ch
        else:
            cur += ch
    return lines + [cur] if cur else lines


def row(o, y, line, name, kind, txs, result, dim):
    op = ' opacity="0.45"' if dim else ""
    o.append(f'<g{op}>')
    text(o, X0 + 4, y + 34, line, 12, MONO, fill="#7a3d00")
    text(o, NAMEX, y + 30, name, 13.5, MONO if name.isascii() else TEXT, bold=True)
    text(o, NAMEX, y + 48, kind, 11.5, fill="#595959")
    # group consecutive transactions of the same stage
    groups = []
    for t in txs:
        if groups and groups[-1][0] == t[0] and t[0] in "SDT":
            groups[-1][1].append(t)
        else:
            groups.append((t[0], [t]))
    x = CX
    cy = y + 20
    for st, ts in groups:
        fill, edge, lab = STAGE[st]
        gw = len(ts) * (CHW + CHG) - CHG
        if st in "SDT":
            o.append(f'<rect x="{x-3:.1f}" y="{cy-14:.1f}" width="{gw+6:.1f}" height="{CHH+17:.1f}" rx="5" '
                     f'fill="none" stroke="{edge}" stroke-width="1" stroke-dasharray="3 2"/>')
            text(o, x + 1, cy - 4, lab, 9.5, fill=edge, bold=True)
        for t in ts:
            o.append(f'<rect x="{x:.1f}" y="{cy:.1f}" width="{CHW}" height="{CHH}" rx="3" fill="{fill}" '
                     f'stroke="{edge}" stroke-width="1"/>')
            text(o, x + CHW / 2, cy + 14, t[1], 11.5, MONO, "middle", bold=True)
            text(o, x + CHW / 2, cy + 28, t[2], 10, MONO, "middle", fill="#333")
            x += CHW + CHG
        x += SGAP - CHG + CHG
    for i, ln in enumerate(wrap(result, W - RX - 16, 12)):
        text(o, RX, y + 30 + i * 16, ln, 12, fill="#333")
    o.append('</g>')


def main():
    o = []
    y = 112
    for title, note, rows in PHASES:
        o.append(f'<rect x="{X0}" y="{y}" width="{W-2*X0}" height="30" rx="4" fill="#263238"/>')
        text(o, X0 + 12, y + 21, title, 15, fill="white", bold=True)
        text(o, X0 + max(150, tw(title, 15) + 30), y + 20, note, 12, fill="#E0E0E0")
        y += 34
        for r in rows:
            row(o, y, *r)
            o.append(f'<line x1="{X0}" y1="{y+ROWH-2}" x2="{W-X0}" y2="{y+ROWH-2}" stroke="#ececec"/>')
            y += ROWH
        y += 8
    notes = [
        "每一行是一次传输（一次 control() 调用或一次中断 URB 完成），每个小块是一个事务：上行是令牌，下行是数据包 PID 与字节数（D0·8B = DATA0、8 字节）；"
        "虚线框把同一阶段的事务圈在一起。",
        "每个事务内部还是令牌 + 数据 + 握手三个包（见事务类别图）；控制传输的 Data 阶段按 mps 切包，DATA0/1 从 DATA1 开始逐包翻转，Status 阶段是反方向的零长 DATA1。",
        "左列数字是日志 pi3bplus-usbkbd-bytes-trace2.log 的行号。①② 发往高速 Hub，不用 split；③④⑤ 发往低速键盘，每个事务在高速线上都是 SSPLIT + CSPLIT。",
    ]
    for n in notes:
        for ln in wrap(n, W - 2 * X0, 12):
            text(o, X0, y + 14, ln, 12, fill="#595959")
            y += 18
    H = y + 10
    head = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" viewBox="0 0 {W} {H}">',
            f'<rect width="{W}" height="{H}" fill="white"/>']
    text(head, W / 2, 30, "USB 键盘从被发现到送出按键：每次传输、每个阶段、每个事务", 19, anchor="middle", bold=True)
    text(head, W / 2, 54, "树莓派 3B+，键盘 2a7a:8a47 插在 LAN7515 第一级 Hub 的口 3（低速，最终地址 4）", 12.5,
         anchor="middle", fill="#595959")
    lx = X0
    for st in ("S", "D", "T"):
        fill, edge, lab = STAGE[st]
        head.append(f'<rect x="{lx}" y="70" width="26" height="18" rx="3" fill="{fill}" stroke="{edge}"/>')
        text(head, lx + 32, 84, lab + " 阶段的事务", 12, fill="#4D4D4D")
        lx += 32 + tw(lab + " 阶段的事务", 12) + 22
    fill, edge, _ = STAGE["I"]
    head.append(f'<rect x="{lx}" y="70" width="26" height="18" rx="3" fill="{fill}" stroke="{edge}"/>')
    text(head, lx + 32, 84, "中断 IN 拿到数据", 12, fill="#4D4D4D")
    lx += 32 + tw("中断 IN 拿到数据", 12) + 22
    fill, edge, _ = STAGE["N"]
    head.append(f'<rect x="{lx}" y="70" width="26" height="18" rx="3" fill="{fill}" stroke="{edge}"/>')
    text(head, lx + 32, 84, "中断 IN 被 NAK（没数据）", 12, fill="#4D4D4D")
    lx += 32 + tw("中断 IN 被 NAK（没数据）", 12) + 22
    text(head, lx, 84, "灰掉的行：旧内核的重复读取", 12, fill="#9E9E9E")
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with open(OUT, "w") as f:
        f.write("\n".join(head + o + ["</svg>"]) + "\n")
    print(os.path.normpath(OUT))


if __name__ == "__main__":
    main()
