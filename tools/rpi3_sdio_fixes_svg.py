#!/usr/bin/env python3
"""Diagrams for doc/readme/rpi3/sdio-fixes.md: the six SDIO problems on the
Raspberry Pi 3 Wi-Fi bus and the three found on a 3B+ afterwards, with the
numbers from the board logs.

  python3 tools/rpi3_sdio_fixes_svg.py

sdio-fix-overview.svg   problem -> cause -> fix -> result on the board
sdio-fix-cmd53.svg      64 B limit: byte mode vs FBR block size + block mode,
                        how sdio_rw() splits a transfer, the window cache
sdio-fix-clock.svg      SDCLK divider (12.5 -> 25 MHz) and the 50 MHz switch
sdio-fix-credit.svg     SDPCM credit window, superframe split, RF_TERM
sdio-fix-tail.svg       firmware tail read-back: odd start vs aligned words
sdio-fix-irq.svg        card-interrupt storm (IRPT_MASK) and the DHCP busy poll
"""
import os, sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from rpi3_sdio_wifi_svg import Svg, C, OUT  # noqa: E402


def box(s, x, y, w, h, title, lines, col, fill, size=12, tsize=13):
    s.rect(x, y, w, h, fill=fill, stroke=col, sw=1.4)
    s.text(x + 10, y + 20, title, size=tsize, fill=col, weight="bold")
    for i, l in enumerate(lines):
        mono = l.startswith("$")
        s.text(x + 10, y + 40 + i * 17, l[1:] if mono else l, size=size,
               mono=mono, fill="#222")


def title(s, t, sub=None):
    s.text(20, 30, t, size=18, weight="bold", fill="#111")
    if sub:
        s.text(20, 52, sub, size=12, fill=C["gray"])


# ================================================================ overview
ROWS = [
    ("1", "64 B CRC 上限", "F1 字节模式 CMD53 超过块大小(64)\n就出 CRC；以前从不设 FBR 块大小",
     "FBR 块大小 F1=64、F2=512；整块走\n块模式，字节模式只发零头", "ok", "固件 600 KB 走块模式写完，\n无重试"),
    ("2", "块模式 / 多块 / 窗口缓存", "每次最多 64 B；每条 backplane\n访问前都写 3 条 CMD52 设窗口",
     "sdio_rw()：最多 511 块/条；\n窗口不变就不再写 SBADDR", "ok", "固件下载 550 ms"),
    ("3", "主机 DMA (ADMA2)", "实板 CAP0=0：控制器没有\nADMA2/SDMA（Linux 也只用 PIO）",
     "改用系统 DMA（DREQ 11）：\nARASAN_DMA=1，默认关", "part", "硬件做不到 ADMA2；\n系统 DMA 未上板"),
    ("4", "50 MHz 高速", "分频按 2 的幂算，标称 25 MHz\n实际只有 12.5 MHz",
     "SDHCI 3.0 分频 base/(2N)；CCCR\nEHS + CIS 读回比较后切 50 MHz", "ok", "sdio: high speed,\nbus clock 50000000 Hz"),
    ("5", "glom 超帧", "自写的 glom 读法在实板上\n关联失败",
     "改用 rpi3-java：超帧拆分 +\nRF_TERM；bus:rxglom=0", "part", "接收正确；不主动\n要求 glom"),
    ("6", "SDPCM credit 流控", "从不看 tx_max，一帧一等",
     "rpi3-java：有 credit 直接发，\n没有就边读边等 ≤20 ms", "ok", "window=40，\ncredit-wait=0"),
    ("A", "固件末尾校验误报", "609309 字节不是 4 的倍数，\n从奇数地址 0x94bdd 读回错位",
     "只比较对齐的整字；不一致\n只警告（d732a44）", "ok", "reset-vector verified"),
    ("B", "卡中断风暴", "IRPT_MASK 一直开，只开关\nIRPT_EN：重开即再触发",
     "按 SDHCI 规范同时开关检测\n与信号（7e999b7）", "ok", "伪中断 269 → 0；\nIRQ 300+ → 35"),
    ("C", "DHCP 忙轮询", "poll 钩子每次都调度 NAPI，\n每次一条 CMD52",
     "只在有挂起中断时调度\n（587db88）", "ok", "0.6 s 内 28209 次空跑；\n修改待实板验证"),
]


def overview():
    W = 1180
    s = Svg(W)
    title(s, "树莓派 3 SDIO Wi-Fi：问题 → 原因 → 修改 → 实板结果",
          "1–6：原来列出的 6 个 SDIO 问题；A–C：3B+ 实板上新发现的问题")
    cols = [(20, 40, "#"), (60, 190, "问题"), (250, 300, "原因"), (550, 300, "修改"),
            (850, 70, "状态"), (920, 240, "实板")]
    y = 72
    for x, w, t in cols:
        s.rect(x, y, w, 26, fill="#e3e8ef", stroke="#b0bac8", rx=0)
        s.text(x + 8, y + 18, t, size=13, weight="bold")
    y += 26
    st = {"ok": (C["green"], C["lgreen"], "解决"), "part": (C["gold"], C["lyel"], "部分")}
    for n, prob, cause, fix, status, res in ROWS:
        h = 46
        col, fill, label = st[status]
        bg = "#ffffff" if n.isdigit() else "#f6f1fb"
        for x, w, _ in cols:
            s.rect(x, y, w, h, fill=bg, stroke="#d0d6de", rx=0)
        s.text(40, y + 28, n, size=14, weight="bold", anchor="middle",
               fill=C["blue"] if n.isdigit() else C["purple"])
        s.text(68, y + 28, prob, size=13, weight="bold")
        for x, txt in ((258, cause), (558, fix), (928, res)):
            for i, l in enumerate(txt.split("\n")):
                s.text(x, y + 19 + i * 17, l, size=12)
        s.rect(858, y + 12, 54, 22, fill=fill, stroke=col, rx=11)
        s.text(885, y + 28, label, size=12, fill=col, anchor="middle", weight="bold")
        y += h
    s.save(os.path.join(OUT, "sdio-fix-overview.svg"), y + 20)


# ================================================================== cmd53
def cmd53():
    W = 1080
    s = Svg(W)
    title(s, "问题 1、2：64 B 上限、块模式和窗口缓存",
          "CMD53 有两种模式：字节模式（count = 字节数）和块模式（count = 块数，块大小由 FBR 设定）")
    # old
    y = 75
    box(s, 20, y, 500, 150, "以前：只用字节模式，从不设 FBR 块大小", [
        "F1 一次发 512 / 256 / 128 B 的字节模式 CMD53",
        "→ 芯片回 data CRC 错误，只有 64 B 稳定",
        "驱动只好把上限一路减半到 64 B",
        "600 KB 固件 = 9500 多条 CMD53，",
        "每条前面还有 3 条 CMD52 设窗口",
    ], C["red"], C["lred"])
    box(s, 560, y, 500, 150, "原因：F1 字节模式不能超过块大小", [
        "BCM4345 的 F1 块大小是 64 B",
        "SDIO 规范允许卡把字节模式限制在块大小以内",
        "（Linux：MMC_QUIRK_BLKSZ_FOR_BYTE_MODE）",
        "Linux 的 sdio_io_rw_ext_helper() 整块走块模式，",
        "所以 Linux 在 F1 上从不发 >64 B 的字节模式",
    ], C["gold"], C["lyel"])
    # split diagram
    y = 250
    s.text(20, y, "现在：sdio_rw() 把一次传输拆成「整块（块模式）+ 零头（字节模式）」", size=14,
           weight="bold", fill=C["green"])
    s.text(20, y + 20, "例：固件最后一段 3101 B，F1 块大小 64", size=12, fill=C["gray"])
    x0, y0, Wbar = 20, y + 34, 1040
    total = 3101
    blk = 3072
    wb = Wbar * blk / total
    s.rect(x0, y0, wb, 40, fill=C["lgreen"], stroke=C["green"], rx=2)
    for i in range(1, 48):
        xx = x0 + wb * i / 48
        s.line(xx, y0 + 2, xx, y0 + 38, col="#9ccc9f", sw=0.6, arrow=False)
    s.text(x0 + wb / 2, y0 + 25, "48 块 × 64 B = 3072 B：一条块模式 CMD53（count=48）",
           size=13, anchor="middle", weight="bold", fill=C["green"])
    s.rect(x0 + wb, y0, Wbar - wb, 40, fill=C["lorange"], stroke=C["orange"], rx=2)
    s.text(x0 + Wbar, y0 + 60, "29 B：一条字节模式 CMD53", size=12,
           anchor="end", fill=C["orange"])
    s.line(x0 + wb + (Wbar - wb) / 2, y0 + 48, x0 + wb + (Wbar - wb) / 2, y0 + 41,
           col=C["orange"])
    # rules
    y = y0 + 85
    box(s, 20, y, 330, 150, "块大小（brcmf_probe）", [
        "$FBR1 0x110/0x111 <- 64",
        "$FBR2 0x210/0x211 <- 512",
        "写完读回确认；CCCR SMB=1 且",
        "主机 max_blocks>1 才开块模式",
        "SDIO_BLOCK_MODE=0 可关掉对比",
    ], C["blue"], C["lblue"])
    box(s, 375, y, 330, 150, "出错退路（brcmf_backplane_transfer）", [
        "块模式 CMD53 出错 → 本次开机",
        "改用字节模式",
        "字节模式出错 → 上限减半",
        "（最小 4 B，即原来的行为）",
        "主机每条最多 511 块",
    ], C["purple"], C["lpur"])
    box(s, 730, y, 330, 150, "窗口缓存（brcmf_set_backplane_window）", [
        "backplane 地址高 17 位写进",
        "$SBADDR 0x1000a/b/c（3 条 CMD52）",
        "记住当前窗口，相同就跳过",
        "任何传输出错都作废缓存",
        "固件 19 个 32 KB 窗口 → 19 次",
    ], C["teal"], C["lteal"])
    y += 170
    s.text(20, y, "实板：brcmfmac: firmware reset-vector=b83ef198 verified (550 ms, F1 block mode)；"
           "全程没有 “block-mode CMD53 failed”", size=12, fill=C["green"])
    s.save(os.path.join(OUT, "sdio-fix-cmd53.svg"), y + 20)


# ================================================================== clock
def clock():
    W = 1080
    s = Svg(W)
    title(s, "问题 4：SDIO 时钟——分频错误和 50 MHz 高速",
          "EMMC 基频由邮箱查询得到：实板 200 MHz（QEMU 50 MHz）")
    y = 75
    box(s, 20, y, 500, 170, "以前：分频按 2 的幂", [
        "$SDCLK = base / 2^k，取不超过目标的最大值",
        "$200 MHz / 8  = 25 MHz  ← 应该这样",
        "$200 MHz / 16 = 12.5 MHz ← 代码实际给出",
        "标称 25 MHz，实际只有一半",
        "（所以 64 B 上限不是时钟太快造成的）",
    ], C["red"], C["lred"])
    box(s, 560, y, 500, 170, "现在：SDHCI 3.0 的 10 位分频", [
        "$SDCLK = base / (2N)，N = 1..1023",
        "$400 kHz : N = 250 (0xfa)",
        "$25 MHz  : N = 4",
        "$50 MHz  : N = 2",
        "clock_divider() 返回实际频率并打印",
    ], C["green"], C["lgreen"])
    # HS steps
    y = 270
    s.text(20, y, "sdio_set_speed()：切到 50 MHz 的步骤（Pi 3 只有 3.3 V，UHS-I 用不了，50 MHz 是上限）",
           size=14, weight="bold")
    steps = [
        ("① 25 MHz 读参照", "CMD53 读 32 B\n公共 CIS"),
        ("② CCCR 0x13", "SHS=1 才继续；\n写 EHS"),
        ("③ 主机升频", "N=2 → 50 MHz\n（不设 HS 位）"),
        ("④ 再读 CIS", "与参照逐字节\n比较"),
        ("⑤ 结果", "一致：留在 50 MHz\n不一致：清 EHS 回 25"),
    ]
    bw, gap = 190, 22
    for i, (t, d) in enumerate(steps):
        x = 20 + i * (bw + gap)
        col = C["green"] if i == 4 else C["blue"]
        fill = C["lgreen"] if i == 4 else C["lblue"]
        s.rect(x, y + 15, bw, 80, fill=fill, stroke=col, sw=1.3)
        s.text(x + 10, y + 37, t, size=13, weight="bold", fill=col)
        for j, l in enumerate(d.split("\n")):
            s.text(x + 10, y + 58 + j * 17, l, size=12)
        if i < 4:
            s.line(x + bw + 2, y + 55, x + bw + gap - 2, y + 55)
    y += 120
    s.text(20, y, "实板日志：", size=12, weight="bold")
    for i, l in enumerate(["arasan-sdio: bus clock 25000000 Hz (asked 25000000)",
                           "arasan-sdio: bus clock 50000000 Hz (asked 50000000)",
                           "sdio: high speed, bus clock 50000000 Hz"]):
        s.text(90, y + i * 17, l, size=12, mono=True, fill=C["green"])
    s.text(20, y + 62, "SDIO_HS=0 可停在 25 MHz 做对比；主机侧不设 CONTROL0 的 HS 位，"
           "与 Linux 的 SDHCI_QUIRK_NO_HISPD_BIT 一致", size=12, fill=C["gray"])
    s.save(os.path.join(OUT, "sdio-fix-clock.svg"), y + 80)


# ================================================================= credit
def credit():
    W = 1080
    s = Svg(W)
    title(s, "问题 5、6：SDPCM credit 流控和超帧（采用 rpi3-java 的实现）",
          "SDPCM 头 12 字节：len、~len、seq、chan、nextlen、doff、fc、tx_max(hdr[9])")
    # sequence ring as a strip
    y = 80
    s.text(20, y, "credit：固件在每个收到的帧头里给出 tx_max，主机只能发 seq ∈ [tx_seq, tx_max)（模 256）",
           size=14, weight="bold")
    x0, y0, cw = 20, y + 20, 26
    tx_seq, tx_max = 22, 30
    for i in range(40):
        seq = 14 + i
        if seq < tx_seq:
            fill, col = C["lgray"], "#aaa"
        elif seq < tx_max:
            fill, col = C["lgreen"], C["green"]
        else:
            fill, col = C["lred"], C["red"]
        s.rect(x0 + i * cw, y0, cw - 2, 30, fill=fill, stroke=col, rx=2)
        s.text(x0 + i * cw + cw / 2 - 1, y0 + 20, str(seq % 100), size=10, anchor="middle")
    xa = x0 + (tx_seq - 14) * cw
    xb = x0 + (tx_max - 14) * cw
    s.line(xa + 10, y0 + 58, xa + 10, y0 + 33, col=C["green"])
    s.text(xa - 10, y0 + 72, "tx_seq（下一帧）", size=12, fill=C["green"])
    s.line(xb + 10, y0 + 58, xb + 10, y0 + 33, col=C["red"])
    s.text(xb - 10, y0 + 72, "tx_max（不可发）", size=12, fill=C["red"])
    s.text(x0 + 14 * cw + 300, y0 + 72, "灰：已发   绿：可发（credit）   红：要等固件再给",
           size=12, fill=C["gray"])
    y = y0 + 95
    s.text(20, y, "可以发送 ⇔ (u8)(tx_max - tx_seq) != 0 且 < 0x80；窗口 > 0x40 视为异常，按 tx_seq+2 处理（同 Linux）",
           size=12, mono=False, fill="#333")
    y += 20
    box(s, 20, y, 500, 140, "发送 brcmf_send_ether_locked()", [
        "有 credit：直接写 F2，可以连续多帧",
        "没 credit：继续从 F2 读帧（帧头带回新的",
        "tx_max，读到的帧进 RX 队列给 NAPI）",
        "约 20 ms 仍没有 → 丢这一帧并打印",
        "控制帧 BCDC 一次只有一个，不等 credit",
    ], C["green"], C["lgreen"])
    box(s, 560, y, 500, 140, "实板（wifi10 行）", [
        "$tx ch=2 len=152 type=888e seq=22 tx_max=62",
        "$    window=40 credit-wait=0",
        "固件给的窗口很宽（40），发送从不用等",
        "以前完全不读 hdr[9]：负载一大，",
        "超出窗口的帧会被固件丢掉",
    ], C["blue"], C["lblue"])
    # superframe
    y += 165
    s.text(20, y, "超帧（glom）：一个 F2 帧里装多个子帧", size=14, weight="bold")
    y += 15
    s.rect(20, y, 1040, 46, fill=C["lpur"], stroke=C["purple"])
    s.text(30, y + 18, "超帧头 len > BRCMF_FRAME_MAX", size=12, fill=C["purple"], weight="bold")
    s.text(30, y + 36, "整个读进 16 KB super[]", size=12, fill=C["purple"])
    xs = 260
    for i, (lab, w) in enumerate([("子帧 1：SDPCM 头 + 事件", 260), ("子帧 2：数据", 240),
                                  ("子帧 3", 160)]):
        s.rect(xs, y + 6, w, 34, fill="#fff", stroke=C["purple"])
        s.text(xs + 8, y + 28, lab, size=12)
        xs += w + 10
    s.text(xs + 4, y + 28, "…", size=14)
    y += 60
    box(s, 20, y, 500, 120, "rpi3-java 的做法", [
        "brcmf_super_next_locked() 逐个拆出子帧，",
        "每个子帧都更新 tx_max，再按 chan 分发",
        "帧头校验失败：brcmf_rx_terminate_locked()",
        "写 FRAMECTRL=RF_TERM 丢掉这帧，避免错位",
    ], C["purple"], C["lpur"])
    box(s, 560, y, 500, 120, "和原来 6 个问题的差别", [
        "我自写的 glom/发送队列在实板上关联失败，已删除",
        "bus:rxglom=0：不主动请求超帧，",
        "固件自己发来的照常拆开",
        "所以「一次 CMD53 读多帧」的提速没有做",
    ], C["gold"], C["lyel"])
    s.save(os.path.join(OUT, "sdio-fix-credit.svg"), y + 140)


# =================================================================== tail
def tail():
    W = 1080
    s = Svg(W)
    title(s, "问题 A：固件末尾校验误报（firmware tail verify failed at 94bdd）",
          "BCM43455 固件 609309 = 0x94c1d 字节，不是 4 的倍数；backplane 访问是 32 位的")
    y = 80
    x0, cw = 40, 48
    base = 0x94bd8
    # words
    s.text(20, y, "TCM 里的 32 位字（地址 = rambase + 偏移）", size=13, weight="bold")
    y0 = y + 16
    for i in range(20):
        a = base + i * 4
        x = x0 + i * cw
        inimg = a + 4 <= 0x94c1d
        part = a < 0x94c1d < a + 4
        fill = C["lgreen"] if inimg else (C["lyel"] if part else C["lgray"])
        s.rect(x, y0, cw - 3, 34, fill=fill, stroke="#9aa", rx=2)
        s.text(x + (cw - 3) / 2, y0 + 50, f"{a & 0xfff:03x}", size=10, anchor="middle",
               mono=True, fill=C["gray"])
    s.text(x0 + 20 * cw + 8, y0 + 22, "…", size=14)
    s.text(x0, y0 + 68, "绿：完整的 4 字节在镜像内    黄：最后 1 个字节（0x94c1c）    灰：镜像之后",
           size=12, fill=C["gray"])

    def mark(off, label, col, yy, below=True):
        x = x0 + (off - base) / 4 * cw
        s.line(x, yy, x, y0 - 2 if not below else y0 + 36, col=col, sw=1.6)
        s.text(x + 4, yy + (4 if not below else 12), label, size=12, fill=col, weight="bold")

    y1 = y0 + 100
    # old window
    xo = x0 + (0x94bdd - base) / 4 * cw
    xe = x0 + (0x94c1d - base) / 4 * cw
    s.rect(xo, y1, xe - xo, 26, fill=C["lred"], stroke=C["red"])
    s.text(xo + 8, y1 + 18, "以前：从 0x94bdd 读 64 B（奇数起点）", size=12, fill=C["red"],
           weight="bold")
    s.line(xo, y1, xo, y0 + 36, col=C["red"], dash=True, arrow=False)
    xn = x0 + (0x94bdc - base) / 4 * cw
    xne = x0 + (0x94c1c - base) / 4 * cw
    y2 = y1 + 40
    s.rect(xn, y2, xne - xn, 26, fill=C["lgreen"], stroke=C["green"])
    s.text(xn + 8, y2 + 18, "现在：0x94bdc..0x94c1c，16 个对齐整字", size=12, fill=C["green"],
           weight="bold")
    s.line(xne, y2 + 26, xne, y0 + 36, col=C["green"], dash=True, arrow=False)
    y = y2 + 60
    box(s, 20, y, 500, 160, "为什么会错", [
        "CMD53 地址带 SBSDIO_SB_ACCESS_2_4B_FLAG，",
        "芯片按 32 位字读写，地址低 2 位不起作用",
        "从 0x94bdd 开始读，读回来的是 0x94bdc 起的字，",
        "和缓冲区里的字节错开 1 个字节",
        "→ memcmp 必然不一致 → 判定加载失败",
    ], C["red"], C["lred"])
    box(s, 560, y, 500, 160, "为什么 rpi3-java 没事，QEMU 也测不出", [
        "rpi3-java 只读回地址 0 的复位向量（对齐的）",
        "末尾校验是 8ef23b4 新加的，只有这个分支有",
        "QEMU 不模拟 Wi-Fi 芯片，这段代码跑不到",
        "修改（d732a44）：只比对齐整字，",
        "不一致只打印 warning，复位向量检查照旧",
    ], C["gold"], C["lyel"])
    y += 180
    s.text(20, y, "实板：修改后 brcmfmac: firmware reset-vector=b83ef198 verified，没有 warning："
           "说明块模式写入本身是对的，只是校验写错了", size=12, fill=C["green"])
    s.save(os.path.join(OUT, "sdio-fix-tail.svg"), y + 20)


# ==================================================================== irq
def irq():
    W = 1080
    s = Svg(W)
    title(s, "问题 B、C：卡中断风暴和 DHCP 忙轮询",
          "SDHCI 卡中断有两个开关：IRPT_MASK(0x34) bit8 = 检测（status enable），"
          "IRPT_EN(0x38) bit8 = 发出 IRQ（signal enable）")
    lanes = ["DAT1", "CARD_INT 状态", "IRQ 62", "NAPI / CMD52"]

    def timeline(y, label, col, events, note):
        s.text(20, y, label, size=14, weight="bold", fill=col)
        for i, l in enumerate(lanes):
            yy = y + 22 + i * 30
            s.text(20, yy + 15, l, size=12, fill=C["gray"])
            s.line(140, yy + 20, 1060, yy + 20, col="#ccd", sw=1, arrow=False)
        for lane, x, w, fill, stroke, txt in events:
            yy = y + 22 + lane * 30
            s.rect(x, yy + 4, w, 20, fill=fill, stroke=stroke, rx=3)
            if txt:
                s.text(x + 4, yy + 18, txt, size=11)
        s.text(140, y + 22 + 4 * 30 + 12, note, size=12, fill=col)

    ev_old = [(0, 150, 50, C["lblue"], C["blue"], "卡拉低"),
              (1, 150, 880, C["lred"], C["red"], "锁存后一直为 1（检测一直开着）"),
              ]
    x = 160
    for k in range(9):
        ev_old.append((2, x, 18, C["lred"], C["red"], ""))
        ev_old.append((3, x + 22, 60, C["lorange"], C["orange"], "空读" if k else "读到帧"))
        x += 100
    timeline(75, "以前：只开关 IRPT_EN", C["red"], ev_old,
             "NAPI 处理完一重开 IRPT_EN，锁存的 CARD_INT 立刻再触发；CCCR 0x05 读到 0 → 伪中断。"
             "2.4 s 里 269 次，每 8 次延后 1 个 tick")
    ev_new = [(0, 150, 50, C["lblue"], C["blue"], "卡拉低"),
              (1, 150, 30, C["lgreen"], C["green"], ""),
              (2, 160, 18, C["lgreen"], C["green"], ""),
              (3, 182, 70, C["lgreen"], C["green"], "读到帧"),
              (1, 260, 350, C["lgray"], "#aaa", "检测关闭时清掉；重开后保持 0"),
              (1, 620, 30, C["lgreen"], C["green"], ""),
              (1, 730, 330, C["lgray"], "#aaa", "只在卡真拉低 DAT1 时才置位"),
              (0, 620, 50, C["lblue"], C["blue"], "下一帧"),
              (2, 630, 18, C["lgreen"], C["green"], ""),
              (3, 652, 70, C["lgreen"], C["green"], "读到帧")]
    timeline(285, "现在（7e999b7）：同时开关 IRPT_MASK 和 IRPT_EN", C["green"], ev_new,
             "进中断：关检测+关 IRQ；NAPI 结束：先清状态，再开检测、开 IRQ。"
             "发命令前清状态时也不再清掉 CARD_INT（会丢真中断）")
    y = 500
    box(s, 20, y, 500, 150, "实板对比（WIFI_TRACE=1）", [
        "sup_wpa 之后 2.4 s 的伪中断：269 → 0",
        "到 wifi: associated 的 IRQ 总数：300+ → 35",
        "每个 IRQ 都读到帧（spurious-before=0）",
        "关联时间不变（约 10 s，主要花在 WPA 握手）",
        "SDHCI 规范和 Linux sdhci 都是这样做的",
    ], C["green"], C["lgreen"])
    box(s, 560, y, 500, 150, "问题 C：DHCP 期间的忙轮询（587db88）", [
        "net.c 等回复时循环调用 netdev_poll_one/all",
        "brcmfmac_poll_device() 每次都调度 NAPI，",
        "每次一条 CMD52：0.6 s 里 28209 次空跑",
        "现在只在 arasan_sdio_irq_pending() 时调度，",
        "与连接看门狗一致；帧靠 DAT1 中断送达",
    ], C["purple"], C["lpur"])
    s.save(os.path.join(OUT, "sdio-fix-irq.svg"), y + 170)


if __name__ == "__main__":
    overview()
    cmd53()
    clock()
    credit()
    tail()
    irq()
