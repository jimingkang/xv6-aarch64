#!/usr/bin/env python3
"""NAPI receive path of the rpi3 on-board Wi-Fi (brcmfmac over Arasan SDIO):
why the work cannot run in the IRQ handler, the five steps from DAT1 to
net_rx_dev(), the interrupt-mode / polling-mode state machine with budget
and missed, and what low vs high traffic does to the IRQ re-enable path.

  python3 tools/rpi3_sdio_napi_svg.py   ->  doc/readme/rpi3/images/sdio-wifi-napi.svg
"""
import os, sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from rpi3_sdio_wifi_svg import Svg, C, OUT, esc  # noqa: E402

W = 1500


def path(s, d, col="#555", sw=1.4, dash=False, arrow=True):
    da = ' stroke-dasharray="5 3"' if dash else ""
    m = ' marker-end="url(#ar)"' if arrow else ""
    s.o(f'<path d="{d}" fill="none" stroke="{col}" stroke-width="{sw}"{da}{m}/>')


def step(s, x, y, w, h, num, head, ref, lines, col, fill):
    s.rect(x, y, w, h, fill=fill, stroke=col, sw=1.5, rx=6)
    s.text(x + 12, y + 22, f"{num}  {head}", size=14, fill=col, weight="bold")
    if ref:
        s.text(x + w - 10, y + 22, ref, size=11, fill=C["gray"], anchor="end", mono=True)
    for i, l in enumerate(lines):
        mono = l.startswith("$")
        t = l[1:] if mono else l
        n = len(t) - len(t.lstrip(" "))
        s.text(x + 16 + n * 7, y + 42 + i * 17, t.lstrip(" "), size=12, mono=mono, fill="#222")


def main():
    s = Svg(W)
    s.text(20, 32, "NAPI 收包：一个 DAT1 卡中断到 net_rx_dev()", size=20, weight="bold", fill="#111")
    s.text(20, 55, "顶半部只关中断、记一笔；SDIO 总线读写放进 brcmf0_wq 工作线程。"
           "流量大时停在轮询模式，一次中断收很多帧；收空了才回到中断模式。", size=12, fill=C["gray"])

    # ------------------------------------------------------------ left: flow
    X, BW = 30, 600
    lane = [("BCM43455 芯片", C["green"], C["lgreen"]),
            ("ARM：Arasan + 顶半部（中断上下文）", C["red"], C["lred"]),
            ("net.c NAPI 核心", C["purple"], C["lpur"]),
            ("brcmf0_wq 工作线程（可以睡眠、可以发 CMD53）", C["blue"], C["lblue"])]
    y = 80
    step(s, X, y, BW, 78, "①", "帧到达，芯片拉低 DAT1", "芯片内部",
         ["固件把帧放进 F2 FIFO → SDIO core INTSTATUS bit6 = 1",
          "& HOSTINTMASK → CCCR 0x05 bit1 = 1 → DAT1 低（电平，不应答就一直低）"],
         *lane[0][1:])
    s.line(X + BW / 2, y + 78, X + BW / 2, y + 98, col=lane[1][1])
    y = 178
    step(s, X, y, BW, 112, "②", "Arasan 锁存 CARD_INT → IRQ 62 → 顶半部", "arasan_sdio.c:647",
         ["$status = rd(EMMC_INTERRUPT);  if(status & INT_CARD_INT)",
          "$  arasan_card_irq_off();   // EN=0, MASK=0, 写 1 清",
          "$  arasan_card_irq_pending = 1;",
          "$  brcmfmac_sdio_irq();     // → napi_schedule()"],
         *lane[1][1:])
    s.line(X + BW / 2, y + 112, X + BW / 2, y + 132, col=lane[2][1])
    y = 310
    step(s, X, y, BW, 78, "③", "napi_schedule()", "net.c:198",
         ["scheduled == 0 → 置 1，queue_work(brcmf0_wq)",
          "已经 scheduled（poll 正在跑）→ missed = 1，这次通知不丢"],
         *lane[2][1:])
    s.line(X + BW / 2, y + 78, X + BW / 2, y + 98, col=lane[3][1])
    y = 408
    step(s, X, y, BW, 146, "④", "brcmf_napi_poll(napi, budget = 16)", "brcmfmac.c:1698",
         ["while(work_done < 16):  brcmf_rx_dispatch_locked()",
          "  CMD52 读 CCCR 0x05            → 卡里有没有中断",
          "  CMD53 F1 读 INTSTATUS，写 1 清 → 芯片松开 DAT1",
          "  CMD53 F2 读 SDPCM 帧 → 按通道：0 控制 / 1 事件 / 2 数据",
          "  数据帧去 BDC 头 → net_rx_dev(wlan0) → ARP / IP / TCP",
          "  读不到帧了 → drained = 1，跳出"],
         *lane[3][1:])
    # decision
    dy = 590
    cx = X + BW / 2
    s.line(cx, 554, cx, dy - 22, col=C["blue"])
    s.o(f'<polygon points="{cx},{dy-22} {cx+180},{dy} {cx},{dy+22} {cx-180},{dy}" '
        f'fill="#fff" stroke="{C["blue"]}" stroke-width="1.5"/>')
    s.text(cx, dy + 5, "收空了？（drained 且 < 16 帧）", size=13, anchor="middle", weight="bold", fill=C["blue"])
    # 5a
    ay = 650
    s.line(cx - 180, dy, X + 150, dy, col=C["green"], arrow=False)
    s.line(X + 150, dy, X + 150, ay, col=C["green"])
    s.text(X + 158, dy + 30, "是", size=12, fill=C["green"], weight="bold")
    step(s, X, ay, 290, 128, "⑤a", "napi_complete_done()", "net.c:216",
         ["missed == 1 → 再排一次 poll（回④）",
          "否则 scheduled = 0，然后",
          "arasan_sdio_irq_complete():",
          "  清状态 → 开 MASK → 开 EN",
          "→ 回到中断模式，等下一个 DAT1"],
         C["green"], C["lgreen"])
    # 5b
    bx = X + 310
    s.line(cx + 180, dy, bx + 145, dy, col=C["orange"], arrow=False)
    s.line(bx + 145, dy, bx + 145, ay, col=C["orange"])
    s.text(bx + 153, dy + 30, "否", size=12, fill=C["orange"], weight="bold")
    step(s, bx, ay, 290, 128, "⑤b", "16 帧用完，还没收空", "net.c:153",
         ["budget_exhausted++",
          "不开卡中断，直接 queue_work",
          "→ 下一轮 poll（回④）",
          "→ 一直停在轮询模式",
          "  让同队列的其他工作插进来跑"],
         C["orange"], C["lorange"])
    # loops back to 4
    path(s, f"M {bx+290} {ay+64} H {X+BW+22} V 480 H {X+BW+2}", col=C["orange"])
    path(s, f"M {X} {ay+30} H {X-14} V 480 H {X-2}", col=C["green"], dash=True)
    # back to 1
    path(s, f"M {X+145} {ay+128} V {ay+150} H {X-22} V 119 H {X-2}", col=C["green"])
    s.text(X + 150, ay + 146, "回到 ①：中断模式", size=11, fill=C["green"])

    # ------------------------------------------------------ right: state machine
    RX = 690
    s.text(RX, 92, "两种模式（状态机）", size=15, weight="bold", fill="#111")
    s.rect(RX, 108, 340, 118, fill=C["lgreen"], stroke=C["green"], sw=2, rx=14)
    s.text(RX + 170, 134, "中断模式", size=16, anchor="middle", weight="bold", fill=C["green"])
    for i, l in enumerate(["IRPT_MASK[8] = 1  检测 DAT1", "IRPT_EN[8] = 1    发 IRQ 62",
                           "scheduled = 0     没有 poll 在跑", "CPU 什么都不做，等芯片通知"]):
        s.text(RX + 18, 158 + i * 17, l, size=12, mono=i < 3)
    s.rect(RX + 450, 108, 340, 118, fill=C["lblue"], stroke=C["blue"], sw=2, rx=14)
    s.text(RX + 620, 134, "轮询模式", size=16, anchor="middle", weight="bold", fill=C["blue"])
    for i, l in enumerate(["IRPT_MASK[8] = 0  检测停掉", "IRPT_EN[8] = 0    不发 IRQ",
                           "scheduled = 1     brcmf0_wq 在跑 poll", "主机主动发 CMD52/CMD53 收帧"]):
        s.text(RX + 468, 158 + i * 17, l, size=12, mono=i < 3)
    path(s, f"M {RX+340} 140 H {RX+448}", col=C["red"], sw=1.8)
    s.text(RX + 395, 128, "DAT1 → IRQ 62", size=11, anchor="middle", fill=C["red"], weight="bold")
    s.text(RX + 395, 156, "②③ 关卡中断", size=11, anchor="middle", fill=C["red"])
    path(s, f"M {RX+450} 196 H {RX+342}", col=C["green"], sw=1.8)
    s.text(RX + 395, 186, "⑤a 收空", size=11, anchor="middle", fill=C["green"], weight="bold")
    s.text(RX + 395, 214, "清→MASK→EN", size=11, anchor="middle", fill=C["green"])
    path(s, f"M {RX+700} 226 C {RX+700} 272, {RX+540} 272, {RX+540} 228", col=C["orange"], sw=1.8)
    s.text(RX + 620, 270, "⑤b 16 帧用完 / missed=1 → 再排一次 poll", size=11, anchor="middle",
           fill=C["orange"])

    # ------------------------------------------------ why not in the IRQ handler
    y = 300
    s.text(RX, y, "为什么不在中断里直接收包", size=15, weight="bold", fill="#111")
    s.rect(RX, y + 12, 790, 112, fill="#fff", stroke="#ccc", rx=6)
    for i, (h, t) in enumerate([
            ("电平中断要走总线应答：", "DAT1 一直低，直到主机用 CMD53 把 F1 INTSTATUS 写 1 清；不应答就退出会马上再进"),
            ("总线操作慢、要等待：", "一条 CMD53 读一帧要几十到几百 µs，要等 CMD/DATA 完成，不能在中断上下文里做"),
            ("所以分两半：", "顶半部 ② 只关卡中断 + napi_schedule；④ 在工作线程里做所有 CMD52/CMD53"),
            ("Linux 对照：", "brcmfmac 用 SDIO 中断线程 + brcmf_sdio_dpc 工作队列，思路相同；这里复用 net.c 的 NAPI")]):
        s.text(RX + 14, y + 36 + i * 25, h, size=12, weight="bold", fill=C["blue"])
        s.text(RX + 168, y + 36 + i * 25, t, size=12)

    # ------------------------------------------------ low vs high traffic
    y = 460
    s.text(RX, y, "流量大小决定「重开中断」有多频繁", size=15, weight="bold", fill="#111")
    tx0, tx1 = RX + 110, RX + 780

    def timeline(yy, label, events):
        s.text(RX, yy + 5, label, size=12, weight="bold")
        s.line(tx0, yy, tx1, yy, col="#999", arrow=True, sw=1)
        for kind, t in events:
            x = tx0 + t * (tx1 - tx0 - 20)
            if kind == "irq":
                s.line(x, yy + 22, x, yy + 3, col=C["red"], sw=2)
            elif kind == "frame":
                s.rect(x - 4, yy - 12, 8, 10, fill=C["green"], stroke=C["green"], rx=1)
            elif kind == "reopen":
                s.o(f'<circle cx="{x:.1f}" cy="{yy}" r="5" fill="#fff" stroke="{C["gold"]}" stroke-width="2"/>')
            elif kind == "budget":
                s.line(x, yy - 16, x, yy + 6, col=C["orange"], sw=1, arrow=False, dash=True)

    small = []
    for k in range(7):
        t = 0.04 + k * 0.137
        small += [("irq", t), ("frame", t + 0.012), ("reopen", t + 0.035)]
    timeline(y + 40, "包少（关联、DHCP）", small)
    big = [("irq", 0.04)]
    for k in range(60):
        big.append(("frame", 0.055 + k * 0.0145))
    for k in range(1, 4):
        big.append(("budget", 0.055 + k * 16 * 0.0145 - 0.007))
    big.append(("reopen", 0.055 + 59 * 0.0145 + 0.03))
    timeline(y + 100, "包多（大流量）", big)
    ly = y + 140
    s.line(RX + 4, ly + 2, RX + 4, ly - 16, col=C["red"], sw=2)
    s.text(RX + 14, ly, "IRQ 62", size=11)
    s.rect(RX + 76, ly - 10, 8, 10, fill=C["green"], stroke=C["green"], rx=1)
    s.text(RX + 90, ly, "一帧", size=11)
    s.o(f'<circle cx="{RX+136}" cy="{ly-4}" r="5" fill="#fff" stroke="{C["gold"]}" stroke-width="2"/>')
    s.text(RX + 146, ly, "⑤a 重开中断（旧代码只开 EN → 可能来一次伪中断）", size=11)
    s.line(RX + 466, ly + 2, RX + 466, ly - 14, col=C["orange"], sw=1, arrow=False, dash=True)
    s.text(RX + 474, ly, "⑤b 16 帧用完，接着轮询", size=11)
    s.rect(RX, ly + 14, 790, 60, fill=C["lyel"], stroke=C["gold"], rx=6)
    s.text(RX + 14, ly + 36, "包少：每帧都走一遍 ①→⑤a，重开中断次数 ≈ 帧数 → 旧的 IRPT_MASK 漏洞被放大：sup_wpa 后 2.4 s 伪中断 269 次。",
           size=12)
    s.text(RX + 14, ly + 58, "包多：一次 IRQ 连收 16×N 帧，最后才重开一次。修复 7e999b7：② 关 MASK，⑤a 先清再开 MASK、EN。",
           size=12)

    # ------------------------------------------------ poll hook
    y = 700
    s.text(RX, y, "另一个入口：net.c 忙轮询的 poll 钩子", size=15, weight="bold", fill="#111")
    s.rect(RX, y + 12, 790, 82, fill=C["lgray"], stroke="#bbb", rx=6)
    s.text(RX + 14, y + 36, "net_dhcp_dev() 等回复 → netdev_poll_all() → brcmfmac_poll_device()   (brcmfmac.c:1690)",
           size=12, mono=True)
    s.text(RX + 14, y + 58, "以前：每次都 napi_schedule → ④ 里一条 CMD52 读到 0 → DHCP 0.6 s 空跑 28209 次", size=12,
           fill=C["red"])
    s.text(RX + 14, y + 80, "587db88：先看 arasan_sdio_irq_pending()，只有 ② 置过才调度 NAPI；帧照样由 DAT1 中断送进来",
           size=12, fill=C["green"])

    s.save(os.path.join(OUT, "sdio-wifi-napi.svg"), 830)


if __name__ == "__main__":
    main()
