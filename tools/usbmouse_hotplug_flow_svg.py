#!/usr/bin/env python3
"""Draw every USB transfer of a mouse-receiver hotplug on the Pi 3B+, plug-in to unplug, broken
into stages and transactions (same layout as tools/usbkbd_flow_svg.py).

Source: doc/readme/rpi3/logs/pi3bplus-hotplug-logitech.log (plug, left column "P<line>") and
pi3bplus-hotplug-logitech-unplug.log ("U<line>").  The receiver is Logitech 46d:c534 (one boot
keyboard and one boot mouse interface), full speed, on port 3 of the LAN7515 first-level hub.
Requests to the hub (address 1, high speed) are not printed by the default build; they follow
from dwc2.c (dwc2_hub_event_worker, dwc2_init) and are marked "代码".

    python3 tools/usbmouse_hotplug_flow_svg.py
writes doc/readme/rpi3/images/usbmouse-hotplug-flow.svg
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import usbkbd_flow_svg as kf  # noqa: E402
from usbkbd_flow_svg import STAGE, W, X0, ROWH, nodata, read, setup, text, tw  # noqa: E402

OUT = os.path.join(os.path.dirname(__file__), "..", "doc", "readme", "rpi3", "images", "usbmouse-hotplug-flow.svg")


def wordwrap(s, width, size):
    """wrap without splitting ASCII words (kf.wrap cuts anywhere)"""
    toks, cur, lines = [], "", []
    for ch in s:
        if ch.isascii() and not ch.isspace():
            cur += ch
        else:
            if cur:
                toks.append(cur)
                cur = ""
            toks.append(ch)
    if cur:
        toks.append(cur)
    line = ""
    for t in toks:
        if tw(line + t, size) > width and line:
            lines.append(line.rstrip())
            line = t.lstrip()
        else:
            line += t
    return lines + [line] if line else lines


kf.wrap = wordwrap


def irq(lab, kind="I"):
    return (kind, "IN", lab)


def stall_nodata():
    return [setup(), ("T", "IN", "STALL")]


PHASES = [
    ("① 发现插入", "ch7 → 第一级 Hub（地址 1，高速直连）状态变化端点 EP1 IN，mps 1，bInterval 12 = 每 256 ms 一次；没变化时 Hub 回 NAK", [
        ("代码", "Hub 状态端点轮询", "地址 1 EP1 · Interrupt IN", [irq("NAK", "N"), irq("NAK", "N"), irq("D0·1B")],
         "插入前每次都是 NAK；插入后 Hub 回 1 字节位图 08 = bit 3 = 口 3 有变化 → dwc2_hub_urb_complete → queue_work(hub_event)", False),
        ("代码", "GET_STATUS(口 3)", "Hub 类 · Control Read", read([4]),
         "01 01 01 00：已连接、供电，b9/b10 都是 0 = 全速；变化位 C_CONNECTION", False),
        ("代码", "CLEAR_FEATURE(C_PORT_CONNECTION)", "Hub 类 · No-data", nodata(),
         "清掉变化位，Hub 的状态端点才会安静下来", False),
        ("P1", "connected 2 → a；reprobe", "软件", [],
         "连接位图从 0b0010（口 1：嵌套 Hub）变成 0b1010（口 1 + 口 3）→ 关 HAINTMSK、注销子设备、usbnet_detach()、停 8 个通道、dwc2_init()", False),
    ]),
    ("② 整棵树重建", "dwc2_init()：软复位、根口复位，再把第一级 Hub、嵌套 Hub、LAN7800 全部枚举一遍（与开机相同，这里只列第一级 Hub）", [
        ("P2–5", "根口 HPRT0 上电 · 复位 50 ms", "线态，不是传输", [], "SE0 复位 + chirp，Hub 重新回到地址 0", False),
        ("代码", "GET_DESCRIPTOR(设备, 8)", "地址 0 · Control Read", read([8]),
         "12 01 00 02 09 00 02 40：Hub，EP0 mps 64（字节见 pi3bplus-usbkbd-bytes-trace2.log）", False),
        ("P6", "GET_DESCRIPTOR(设备, 18)", "地址 0 · Control Read", read([18]), "424:2514，mps 64 一包就装下 18 字节", False),
        ("代码", "SET_ADDRESS(1)", "地址 0 · No-data", nodata(), "Hub 改用地址 1", False),
        ("代码", "GET_DESCRIPTOR(配置, 9)", "地址 1 · Control Read", read([9]), "09 02 29 00 …：wTotalLength = 41", False),
        ("代码", "GET_DESCRIPTOR(配置, 41)", "地址 1 · Control Read", read([41]), "里面有状态端点 07 05 81 03 01 00 0c：EP1 IN · 中断 · mps 1 · bInterval 12", False),
        ("代码", "SET_CONFIGURATION(1)", "地址 1 · No-data", nodata(), "", False),
        ("P7", "GET_DESCRIPTOR(Hub, 9)", "Hub 类 · Control Read", read([9]), "09 29 04 …：4 个下行口", False),
        ("代码", "SET_FEATURE(PORT_POWER) ×4", "Hub 类 · No-data，口 1–4 各一次", nodata(), "给 4 个口上电（只画 1 次）", False),
        ("P8–16", "口 1：嵌套 Hub（地址 2）+ LAN7800（地址 8）", "约 30 次传输，从略", [],
         "复位口 1、枚举嵌套 Hub、扫它的 3 个口、枚举 LAN7800；插一次鼠标，以太网也被重建", True),
        ("P17", "GET_STATUS(口 2)", "Hub 类 · Control Read", read([4]), "00 01 00 00：只供电，没有设备，跳过", False),
    ]),
    ("③ 复位口 3", "仍是 ch0 → Hub 地址 1，不 split", [
        ("P18", "GET_STATUS(口 3)", "Hub 类 · Control Read", read([4]),
         "01 01 01 00：连接、全速；C_CONNECTION（Hub 刚被复位过，变化位又置上了）", False),
        ("代码", "SET_FEATURE(PORT_RESET)", "Hub 类 · No-data", nodata(), "Hub 在口 3 上打 ≥10 ms SE0，接收器回到地址 0", False),
        ("P19", "GET_STATUS(口 3)", "Hub 类 · Control Read", read([4]),
         "03 01 11 00：+使能（0x0103，全速）；变化位 C_CONNECTION + C_RESET（按规范）", False),
        ("代码", "CLEAR_FEATURE(C_PORT_CONNECTION)", "Hub 类 · No-data", nodata(), "23 01 10 00 03 00 00 00", False),
        ("代码", "CLEAR_FEATURE(C_PORT_RESET)", "Hub 类 · No-data", nodata(),
         "23 01 14 00 03 00 00 00；之后 usb_route[0] = {hub 1, port 3, 全速} → HCSPLT = 8000c083", False),
    ]),
    ("④ 枚举接收器", "ch0 → 接收器 EP0；全速设备挂在高速 Hub 后面，每个事务在高速线上都是 SSPLIT + CSPLIT（SPLIT 令牌 S = 0）", [
        ("P20", "GET_DESCRIPTOR(设备, 8)", "地址 0 · Control Read", read([8]),
         "12 01 … 08：bMaxPacketSize0 = 8。HCCHAR0 = 0x40：mps 还是 64（嵌套 Hub 在地址 0 时留下的），只读 8 字节不影响", False),
        ("P24", "GET_DESCRIPTOR(设备, 18)", "地址 0 · Control Read", read([8, 8, 2]),
         "VID 046d、PID c534、class 0（类在接口里）", False),
        ("P32", "SET_ADDRESS(4)", "地址 0 · No-data", nodata(), "地址 = 口号 + 1 = 4", False),
        ("P35", "GET_DESCRIPTOR(配置, 9)", "地址 4 · Control Read", read([8, 1]), "09 02 3b 00 …：wTotalLength = 59", False),
        ("P41", "GET_DESCRIPTOR(配置, 59)", "地址 4 · Control Read", read([8, 8, 8, 8, 8, 8, 8, 3]),
         "接口 0 = 3/1/1 boot 键盘（EP1 IN mps 8 bInterval 8），接口 1 = 3/1/2 boot 鼠标", False),
        ("P59", "GET_DESCRIPTOR(配置, 9 / 59)", "旧内核重复读", read([8, 1]),
         "P59–82 是板上旧内核把配置描述符又读了一遍，38c8c1e 起只读一次", True),
        ("P83", "SET_CONFIGURATION(1)", "地址 4 · No-data", nodata(), "两个接口的中断端点从此可用", False),
    ]),
    ("⑤ 两个 HID 驱动", "接口 0 → 内置 usbkbd；接口 1 → 没有内置驱动 → request_module() 读 /lib/modules/usbmouse.ko", [
        ("P85", "SET_PROTOCOL(0) 接口 0", "HID 类 · No-data", nodata(), "21 0b 00 00 00 00 00 00：boot 协议", False),
        ("P87", "SET_IDLE(0) 接口 0", "HID 类 · No-data", nodata(), "21 0a …：只在变化时报告 → ch6 布防 EP1（P91–92）", False),
        ("P98", "SET_PROTOCOL(0) 接口 1", "HID 类 · No-data", nodata(), "usbmouse.ko 加载后 probe 发出", False),
        ("P100", "SET_IDLE(0) 接口 1", "HID 类 · No-data", stall_nodata(),
         "状态阶段被 STALL（HCINT0 = 0x0a）：鼠标接口不支持 SET_IDLE。probe 不检查这个返回值；但日志里之后没有 registered as event1，鼠标 probe 没有走完（待查）", False),
        ("P105", "ch7 重新布防", "软件", [], "dwc2_start_hub_monitor()，又回到 ① 的 NAK 轮询", False),
    ]),
    ("⑥ 拔出", "同一条路：ch7 拿到位图 08 → 读口 3 → 整树重建，这次口 3 是空的", [
        ("代码", "Hub 状态端点", "地址 1 EP1 · Interrupt IN", [irq("NAK", "N"), irq("D0·1B")], "位图 08：口 3 又变了", False),
        ("代码", "GET_STATUS(口 3)", "Hub 类 · Control Read", read([4]), "00 01 01 00：没连接，只供电；C_CONNECTION", False),
        ("代码", "CLEAR_FEATURE(C_PORT_CONNECTION)", "Hub 类 · No-data", nodata(), "", False),
        ("U1–2", "connected a → 2；reprobe", "软件", [],
         "usb_device_unregister → usbkbd_remove：input event0 disconnected；没有鼠标的那一行（它没注册成功）", False),
        ("U3–17", "整棵树重建（同 ②）", "约 40 次传输，从略", [], "", True),
        ("U18", "GET_STATUS(口 3)", "Hub 类 · Control Read", read([4]), "00 01 00 00：口 3 空了", False),
        ("U19", "GET_STATUS(口 4)", "Hub 类 · Control Read", read([4]),
         "00 01 00 00：也空 → no supported USB child → ch7 重新布防（U20–23）", False),
    ]),
]


def main():
    o = []
    y = 112
    for title, note, rows in PHASES:
        o.append(f'<rect x="{X0}" y="{y}" width="{W-2*X0}" height="30" rx="4" fill="#263238"/>')
        text(o, X0 + 12, y + 21, title, 15, fill="white", bold=True)
        text(o, X0 + max(150, tw(title, 15) + 30), y + 20, note, 12, fill="#E0E0E0")
        y += 34
        for r in rows:
            kf.row(o, y, *r)
            o.append(f'<line x1="{X0}" y1="{y+ROWH-2}" x2="{W-X0}" y2="{y+ROWH-2}" stroke="#ececec"/>')
            y += ROWH
        y += 8
    notes = [
        "每一行是一次传输（一次 control() 调用或一次中断 IN），每个小块是一个事务：上行是令牌，下行是数据包 PID 与字节数；虚线框圈出同一阶段的事务。"
        "标 ×4 的行（PORT_POWER 口 1–4）只画了一次。",
        "左列：P/U 是插入 / 拔出日志（pi3bplus-hotplug-logitech*.log）的行号；“代码”是默认构建不打印、按 dwc2.c 推出来的 Hub 请求。"
        "①②③⑥ 发往高速 Hub，不用 split；④⑤ 发往全速接收器，每个事务在高速线上都是 SSPLIT + CSPLIT。",
        "灰掉的行：从略的部分（与开机相同）和旧内核的重复读取。接收器返回的字节默认构建没有打印，只有长度和 VID/PID/类；逐包内容见 usbmouse-hotplug-anim.svg。",
    ]
    for n in notes:
        for ln in wordwrap(n, W - 2 * X0, 12):
            text(o, X0, y + 14, ln, 12, fill="#595959")
            y += 18
    H = y + 10
    head = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" viewBox="0 0 {W} {H}">',
            f'<rect width="{W}" height="{H}" fill="white"/>']
    text(head, W / 2, 30, "无线鼠标接收器热插拔：从 Hub 报告变化到驱动接管、再到拔出，每次传输、每个阶段、每个事务", 19,
         anchor="middle", bold=True)
    text(head, W / 2, 54, "树莓派 3B+，罗技接收器 46d:c534（接口 0 boot 键盘 + 接口 1 boot 鼠标）插在 LAN7515 第一级 Hub 的口 3（全速，最终地址 4）",
         12.5, anchor="middle", fill="#595959")
    lx = X0
    for st, lab in (("S", "Setup 阶段的事务"), ("D", "Data 阶段的事务"), ("T", "Status 阶段的事务"),
                    ("I", "中断 IN 拿到数据"), ("N", "中断 IN 被 NAK")):
        fill, edge, _ = STAGE[st]
        head.append(f'<rect x="{lx}" y="70" width="26" height="18" rx="3" fill="{fill}" stroke="{edge}"/>')
        text(head, lx + 32, 84, lab, 12, fill="#4D4D4D")
        lx += 32 + tw(lab, 12) + 22
    text(head, lx, 84, "灰掉的行：从略 / 旧内核的重复读取", 12, fill="#9E9E9E")
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with open(OUT, "w") as f:
        f.write("\n".join(head + o + ["</svg>"]) + "\n")
    print(os.path.normpath(OUT), W, H)


if __name__ == "__main__":
    main()
