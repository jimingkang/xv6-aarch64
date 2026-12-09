#!/usr/bin/env python3
"""Diagrams for doc/readme/rpi3/sdio-wifi-protocol.md (Raspberry Pi 3 on-board
BCM43438/BCM43455 Wi-Fi over SDIO).

  python3 tools/rpi3_sdio_wifi_svg.py
  for f in sdio-wifi-layers sdio-wifi-sequence sdio-wifi-formats; do
    rsvg-convert -z 1.5 doc/readme/rpi3/images/$f.svg -o doc/readme/rpi3/images/$f.png; done

sdio-wifi-layers.svg    protocol layers, the code that implements each item
                        (file:line) and whether it is done / partial / missing
sdio-wifi-sequence.svg  host <-> Arasan <-> F0/F1/F2 <-> chip CPU, from CMD0 to
                        the first BCDC reply, an event and a data frame;
                        where QEMU raspi3b stops and where BCM43430 stops
sdio-wifi-formats.svg   CMD52/CMD53 argument, R4/R5, SDPCM, BCDC and event
                        layouts bit by bit, with values computed as the code does

The QEMU lines are read from doc/readme/rpi3/logs/qemu-sdio-trace1.log
(make SDIO_TRACE=1 SDIO_TRACE_LIMIT=0 ...; boot in QEMU raspi3b).
"""
import os, re

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, "doc/readme/rpi3/images")
LOG = os.path.join(ROOT, "doc/readme/rpi3/logs/qemu-sdio-trace1.log")

FONT = "'PingFang SC','Hiragino Sans GB','Noto Sans CJK SC','Helvetica Neue',Arial,sans-serif"
MONO = "Menlo,'SF Mono',Consolas,monospace"

C = dict(blue="#1f5fae", purple="#7b3fb3", gold="#b07d00", orange="#c25a00",
         green="#2e7d32", teal="#00796b", red="#c62828", gray="#666",
         lblue="#dbe9fb", lgreen="#dff3df", lyel="#fff4c7", lpur="#efe3fb",
         lorange="#ffe6d2", lgray="#eceff1", lred="#fde0e0", lteal="#d7f2ee")

STATUS = {"ok": (C["green"], C["lgreen"], "已实现"),
          "part": (C["gold"], C["lyel"], "部分"),
          "no": (C["red"], C["lred"], "未实现")}


def esc(s):
    return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


class Svg:
    def __init__(self, w):
        self.w = w
        self.out = []

    def o(self, s):
        self.out.append(s)

    def text(self, x, y, s, size=13, fill="#222", anchor="start", weight="normal",
             mono=False, italic=False):
        fam = f' font-family="{MONO}"' if mono else ""
        st = ' font-style="italic"' if italic else ""
        self.o(f'<text x="{x:.1f}" y="{y:.1f}" font-size="{size}" fill="{fill}" '
               f'text-anchor="{anchor}" font-weight="{weight}"{fam}{st}>{esc(s)}</text>')

    def rect(self, x, y, w, h, fill="none", stroke="#999", rx=4, sw=1, dash=False, op=1):
        d = ' stroke-dasharray="5 3"' if dash else ""
        self.o(f'<rect x="{x:.1f}" y="{y:.1f}" width="{w:.1f}" height="{h:.1f}" rx="{rx}" '
               f'fill="{fill}" fill-opacity="{op}" stroke="{stroke}" stroke-width="{sw}"{d}/>')

    def line(self, x1, y1, x2, y2, col="#555", sw=1.3, dash=False, arrow=True):
        d = ' stroke-dasharray="5 3"' if dash else ""
        m = ' marker-end="url(#ar)"' if arrow else ""
        self.o(f'<line x1="{x1:.1f}" y1="{y1:.1f}" x2="{x2:.1f}" y2="{y2:.1f}" '
               f'stroke="{col}" stroke-width="{sw}"{d}{m}/>')

    def save(self, path, h):
        head = (f'<svg xmlns="http://www.w3.org/2000/svg" width="{self.w}" height="{h:.0f}" '
                f'viewBox="0 0 {self.w} {h:.0f}" font-family="{FONT}" font-size="13">'
                '<defs><marker id="ar" viewBox="0 0 10 10" refX="9" refY="5" '
                'markerWidth="7" markerHeight="7" orient="auto-start-reverse">'
                '<path d="M0,0 L10,5 L0,10 z" fill="context-stroke"/></marker></defs>'
                f'<rect width="{self.w}" height="{h:.0f}" fill="#fafbfc"/>')
        with open(path, "w") as f:
            f.write(head + "\n".join(self.out) + "</svg>\n")
        # every generated figure carries the author watermark (tools/svg_watermark.py)
        from svg_watermark import watermark_file
        watermark_file(path)
        print("wrote", path)


def load_log():
    if not os.path.exists(LOG):
        return []
    with open(LOG, "rb") as f:
        raw = f.read().decode("utf-8", "replace")
    return [l.rstrip("\r") for l in raw.splitlines()]


LOGL = load_log()


def grab(pattern):
    return [l for l in LOGL if re.search(pattern, l)]


# ================================================================== layers
LAYERS = [
    ("应用 / 网络栈", C["purple"], C["lpur"], [
        ("/bin/wifi → connect(ssid, psk)：DOWN/UP、event_msgs、SET_SSID…", "brcmfmac.c:2289", "ok"),
        ("wlan0 net_device：xmit / NAPI 收包 → net_rx_dev", "brcmfmac.c:1670,1698", "ok"),
        ("WPA2 四次握手在主机侧完成（EAPOL 走数据通道）", "brcmfmac.c:1243", "ok"),
    ]),
    ("Broadcom 协议\nBCDC", C["orange"], C["lorange"], [
        ("ch0 控制：BCDC ioctl 头 16B（cmd/len/flags=id<<16|SET/status）", "brcmfmac.c:207,1886", "ok"),
        ("iovar = GET_VAR(262)/SET_VAR(263) + \"name\\0\" + 值", "brcmfmac.c:1979", "ok"),
        ("ch1 事件：以太头 + bcmeth 10B + event_msg（大端）只打印", "brcmfmac.c:1596", "part"),
        ("ch2 数据：BCDC 数据头 4B（ver2、prio、ifidx、doff）", "brcmfmac.c:1118,1624", "ok"),
        ("优先级/ifidx 解析、多接口、TDLS/P2P、fws 流控(proptxstatus)", "—", "no"),
    ]),
    ("SDPCM 帧层", C["gold"], C["lyel"], [
        ("12B 头：len/~len、seq、ch、doff；TX 长度按 4B 补齐", "brcmfmac.c:1102", "ok"),
        ("RX：先读 64B 取 len，再读余下；坏头写 RF_TERM 丢弃", "brcmfmac.c:1480-1549,1348", "ok"),
        ("流控 credit：rx[9]=tx_max；无 credit 最多等约 20 ms", "brcmfmac.c:1130,1553", "ok"),
        ("超帧接收并拆分；bus:rxglom 设为 0", "brcmfmac.c:1369,1486", "part"),
        ("RX 序号检查、nextlen 预读", "—", "no"),
    ]),
    ("Broadcom SDIO\n设备核", C["teal"], C["lteal"], [
        ("F1 backplane 窗口：SBADDR 0x1000a/b/c + 0x8000，缓存当前窗口", "brcmfmac.c:444,532", "ok"),
        ("ChipCommon chipid、EROM 扫描、核复位(wrapper IOCTL/RESET_CTL)", "brcmfmac.c:682,762,791", "ok"),
        ("CR4 (BCM43455)：TCM@0x198000、复位向量写 0、解除 CPUHALT", "brcmfmac.c:734,817,994", "ok"),
        ("CM3 + SOCRAM (BCM43430/43438，树莓派 3B)：RAM@0", "brcmfmac.c:726 (需 CR4)", "no"),
        ("固件 BIN、NVRAM(TXT+token)、CLM(iovar clmload)", "brcmfmac.c:843,971,2077", "ok"),
        ("CHIPCLKCSR：ALP 等待；HT 只置 FORCE_HT 不等 HT_AVAIL", "brcmfmac.c:581,1017", "part"),
        ("邮箱 SDPCM v4、HOSTINTMASK、INTSTATUS W1C、FWREADY", "brcmfmac.c:1008,1459", "ok"),
        ("KSO 睡眠/唤醒、F2 水位以外的 DEVCTL 调优", "—", "no"),
    ]),
    ("SDIO 功能层\nCCCR / FBR / CIS", C["blue"], C["lblue"], [
        ("CCCR 0x02/0x03 IOE/IOR、0x04 IEN(主开关+F1)、0x05 INT_PENDING", "sdio.c:405,431,445", "ok"),
        ("CCCR 0x07 总线宽度=4 位", "sdio.c:637", "ok"),
        ("FBR 0x00 类别、0x09-0x0b CIS 指针；CIS MANFID 元组", "sdio.c:677,466", "ok"),
        ("FBR 0x10/0x11 块大小 F1=64、F2=512", "sdio.c:382", "ok"),
        ("CCCR 0x08 SMB、0x13 高速(EHS，校验后才用)", "sdio.c:553", "ok"),
        ("CCCR 0x06 abort、0x12 电源", "—", "no"),
    ]),
    ("SD/SDIO 命令层", C["blue"], C["lblue"], [
        ("CMD0 → CMD5(R4, nfn, IORDY) → CMD3(R6, RCA) → CMD7", "sdio.c:607-633", "ok"),
        ("CMD52 IO_RW_DIRECT：R/W、FN、addr17、data8；R5 flags & 0xcb00", "sdio.c:247-259", "ok"),
        ("CMD53 字节模式：单次 1..512B，OP=1 自增 / OP=0 固定(FIFO)", "sdio.c:271-297", "ok"),
        ("CMD53 块模式(bit27)、多块(≤511)", "sdio.c:303,337", "ok"),
        ("RAW(读后写)", "—", "no"),
    ]),
    ("主机控制器\nArasan SDHCI", C["gray"], C["lgray"], [
        ("EMMC@0x3F300000：ARG1/CMDTM/RESP0/DATA，PIO，多块", "arasan_sdio.c:471", "ok"),
        ("R4 不检查 CRC/索引；R5/R6/R1 检查", "arasan_sdio.c:485-489", "ok"),
        ("时钟：基频 200 MHz，base/2N 分频，400 kHz → 25/50 MHz", "arasan_sdio.c:233", "ok"),
        ("卡中断 INT_CARD_INT → GIC IRQ 62 → NAPI；连续 8 次伪中断才延后 1 tick", "arasan_sdio.c:647; trap.c:209", "ok"),
        ("多块 PIO；系统 DMA(DREQ 11) 可选；无 ADMA2", "arasan_sdio.c:307,371", "part"),
    ]),
    ("物理层", C["gray"], C["lgray"], [
        ("GPIO34-39 ALT3：CLK、CMD、DAT0-3；CMD/DAT 上拉，CLK 不拉", "arasan_sdio.c:213-227", "ok"),
        ("WL_REG_ON 上电（依赖 GPU 固件，DTB 无 wifi-pwrseq）", "—", "part"),
    ]),
]


def layers():
    W = 1400
    s = Svg(W)
    y = 30
    s.text(30, y, "树莓派 3 板载 Wi-Fi：SDIO 协议分层与本仓库实现对照（rpi3-lock）",
           size=22, weight="bold")
    y += 24
    s.text(30, y, "自上而下：网络栈 → BCDC → SDPCM → Broadcom 设备核 → CCCR/FBR → SDIO 命令 → 主机控制器 → 物理线；"
           "右列为代码位置（行号以本分支为准）", size=13, fill=C["gray"])
    y += 14
    # legend
    lx = 30
    for k in ("ok", "part", "no"):
        col, bg, name = STATUS[k]
        s.rect(lx, y + 4, 16, 16, fill=bg, stroke=col, rx=3)
        s.text(lx + 22, y + 17, name, size=13, fill=col, weight="bold")
        lx += 90
    y += 34
    X_L, W_L = 30, 170
    X_C = X_L + W_L + 10
    X_R = 960
    X_S = 1290
    RH = 24
    for name, col, bg, items in LAYERS:
        h = 14 + RH * len(items)
        s.rect(X_L, y, W - 60, h, fill="#fff", stroke=col, rx=6, sw=1.4)
        s.rect(X_L, y, W_L, h, fill=bg, stroke=col, rx=6, sw=1.4)
        parts = name.split("\n")
        ty = y + h / 2 - 9 * (len(parts) - 1) + 5
        for i, p in enumerate(parts):
            s.text(X_L + W_L / 2, ty + 18 * i, p, size=15, weight="bold",
                   fill=col, anchor="middle")
        yy = y + 7
        for i, (txt, ref, st) in enumerate(items):
            scol, sbg, sname = STATUS[st]
            if i:
                s.line(X_C, yy, W - 40, yy, col="#e3e6ea", sw=1, arrow=False)
            s.text(X_C + 6, yy + 17, txt, size=13)
            s.text(X_R, yy + 17, ref, size=12, mono=True, fill=C["blue"] if ref != "—" else "#aaa")
            s.rect(X_S, yy + 4, 70, 17, fill=sbg, stroke=scol, rx=8)
            s.text(X_S + 35, yy + 17, sname, size=12, fill=scol, anchor="middle",
                   weight="bold")
            yy += RH
        y += h + 10
    y += 6
    s.text(30, y + 6, "注：BCM43430 即树莓派 3B 上的 CYW43438（SDIO 02d0:a9a6）。它的 CPU 是 Cortex-M3、RAM 在 SOCRAM 核，"
           "本驱动的 brcmf_scan_cores() 必须找到 CR4(0x83e)，", size=13, fill=C["red"])
    s.text(30, y + 26, "所以 3B 上会停在 “AI core enumeration failed”；3B+ 的 BCM43455 走的是已实现的 CR4 路径。"
           "QEMU raspi3b 不模拟任何 Wi-Fi 芯片，枚举在 CMD5 超时。", size=13, fill=C["red"])
    s.save(os.path.join(OUT, "sdio-wifi-layers.svg"), y + 46)


# ================================================================ sequence
LANES = [("xv6 驱动", "sdio.c / brcmfmac.c", C["purple"]),
         ("Arasan 主机", "EMMC 0x3F300000", C["gray"]),
         ("F0  CCCR/FBR/CIS", "SDIO 规范寄存器", C["blue"]),
         ("F1  backplane 桥", "SBADDR 窗口", C["teal"]),
         ("F2  帧 FIFO", "SDPCM 帧", C["gold"]),
         ("芯片 CPU + RAM", "CR4 或 CM3", C["orange"])]

# (kind, ...) kinds: phase(title, color) | msg(from, to, label, ref, color)
#                    note(lane, text, color) | stop(lane_from, lane_to, text, color)
SEQ = [
    ("phase", "① 枚举：只有 CMD 线（sdio_scan_host）", C["blue"]),
    ("msg", 0, 1, "CMD0 GO_IDLE（无响应）", "sdio.c:607"),
    ("msg", 1, 2, "CMD5 arg=0 → R4：nfn=2，OCR", "sdio.c:608"),
    ("stop", 1, 2, "QEMU：CMD5 超时 irq=0x18001（CTO），‘no SDIO device found’", C["red"]),
    ("msg", 1, 2, "CMD5 arg=OCR 循环 → R4 bit31 IORDY=1", "sdio.c:617-626"),
    ("msg", 1, 2, "CMD3 → R6：RCA；CMD7 arg=RCA<<16 选卡", "sdio.c:629-633"),
    ("msg", 1, 2, "CMD52 W F0 0x07 ← 4 位总线；主机 CONTROL0.4BIT", "sdio.c:637-643"),
    ("msg", 1, 2, "CMD52 R F0 FBR 0x100/0x109.. → CIS → MANFID 02d0:a9a6/a9bf", "sdio.c:677-685"),
    ("phase", "② 打开 F1、请求 ALP 时钟（brcmf_probe）", C["teal"]),
    ("msg", 0, 2, "CMD52 W F0 0x02 IOE1；轮询 0x03 IOR1", "sdio.c:405"),
    ("msg", 0, 3, "CMD52 W F1 0x1000e ← ALP_AVAIL_REQ；读到 ALP_AVAIL(0x40)", "brcmfmac.c:581"),
    ("phase", "③ backplane 窗口：读 chipid、扫描 EROM、停 CPU", C["teal"]),
    ("msg", 0, 3, "3×CMD52 W F1 0x1000a/b/c ← 00,00,18（窗口 0x18000000）", "brcmfmac.c:444"),
    ("msg", 3, 5, "CMD53 R F1 0x8000 4B → ChipCommon 0x18000000 chipid", "brcmfmac.c:2543"),
    ("msg", 3, 5, "读 0x180000fc → EROM，逐条描述符 → 核列表", "brcmfmac.c:682"),
    ("stop", 3, 5, "BCM43430(3B)：没有 CR4 核 → ‘AI core enumeration failed’", C["red"]),
    ("msg", 3, 5, "wrapper IOCTL=CPUHALT、RESET_CTL：停 CR4，D11 保持复位", "brcmfmac.c:817"),
    ("phase", "④ 下载固件与 NVRAM（F1，CMD53 OP=1 地址自增）", C["orange"]),
    ("msg", 0, 3, "每块：3×CMD52 设窗口 + CMD53 W F1 inc ≤512B", "brcmfmac.c:532,843"),
    ("msg", 3, 5, "BIN → RAM 起点；NVRAM+token → RAM 末尾", "brcmfmac.c:971"),
    ("msg", 3, 5, "INTSTATUS 清零、复位向量写 0、解除 CPUHALT", "brcmfmac.c:994"),
    ("note", 5, "固件开始运行", C["orange"]),
    ("phase", "⑤ 打开 F2：时钟、邮箱、中断掩码", C["gold"]),
    ("msg", 0, 3, "CMD52 F1 0x1000e |= FORCE_HT", "brcmfmac.c:1017"),
    ("msg", 3, 5, "TOSBMAILBOXDATA ← SDPCM 版本 4<<16", "brcmfmac.c:1021"),
    ("msg", 0, 2, "CMD52 W F0 0x02 IOE2；固件就绪后 0x03 IOR2=1", "brcmfmac.c:1023"),
    ("msg", 3, 5, "HOSTINTMASK=0xf0|bit29；WATERMARK/DEVCTL/MESBUSY", "brcmfmac.c:1028-1042"),
    ("msg", 5, 3, "TOHOSTMAILBOXDATA：FWREADY/DEVREADY；回 SMB_INT_ACK", "brcmfmac.c:1044-1068"),
    ("phase", "⑥ 控制通道：一条 iovar \"ver\"（brcmf_dcmd）", C["orange"]),
    ("msg", 0, 4, "CMD53 W F2 fixed：SDPCM(ch0) + BCDC(cmd 262) + \"ver\\0\"", "brcmfmac.c:1886"),
    ("msg", 4, 5, "F2 DMA → 固件队列", ""),
    ("msg", 5, 3, "回复入队：INTSTATUS bit6 FRAME_IND", ""),
    ("msg", 2, 1, "INT_PENDING bit1 → 中断周期拉低 DAT1 → IRQ 62", "arasan_sdio.c:647"),
    ("msg", 0, 2, "CMD52 R F0 0x05 → bit1=1（不是伪中断）", "brcmfmac.c:1442"),
    ("msg", 0, 3, "CMD53 R F1 INTSTATUS → 写 1 清零（W1C）", "brcmfmac.c:1448-1460"),
    ("msg", 4, 0, "CMD53 R F2 64B 取 len，再读余下 → ch0 → ctl[]，id 匹配", "brcmfmac.c:1480,1587"),
    ("phase", "⑦ 事件与数据（NAPI 循环读到 len=0 为止）", C["purple"]),
    ("msg", 4, 0, "ch1 事件：0x886c bcmeth + event_msg（type/status/reason）", "brcmfmac.c:1596"),
    ("msg", 4, 0, "ch2 数据：BCDC 4B + 以太帧（EAPOL 0x888e / IP）", "brcmfmac.c:1624"),
    ("msg", 0, 4, "xmit：SDPCM(ch2) + BCDC v2 + 以太帧（按 credit）", "brcmfmac.c:1118"),
]


def sequence():
    W = 1400
    s = Svg(W)
    y = 30
    s.text(30, y, "SDIO Wi-Fi 启动与收发时序（rpi3-lock 代码路径）", size=22, weight="bold")
    y += 22
    s.text(30, y, "箭头上方为总线动作，右侧为代码位置；红色横条是实际会停下来的地方", size=13,
           fill=C["gray"])
    y += 22
    X0, X1 = 40, 1010
    lw = (X1 - X0) / len(LANES)
    cx = [X0 + lw * (i + 0.5) for i in range(len(LANES))]
    for i, (n, sub, col) in enumerate(LANES):
        s.rect(cx[i] - lw / 2 + 6, y, lw - 12, 44, fill="#fff", stroke=col, rx=6, sw=1.5)
        s.text(cx[i], y + 19, n, size=14, weight="bold", fill=col, anchor="middle")
        s.text(cx[i], y + 36, sub, size=11, fill=C["gray"], anchor="middle")
    y += 52
    top = y
    rows = []
    for e in SEQ:
        if e[0] == "phase":
            y += 10
            rows.append((y, e))
            y += 26
        elif e[0] == "stop":
            rows.append((y, e))
            y += 26
        else:
            rows.append((y, e))
            y += 30
    bottom = y + 6
    for i, (_, _, col) in enumerate(LANES):
        s.line(cx[i], top, cx[i], bottom, col="#c9ced6", sw=1.2, dash=True, arrow=False)
    for ry, e in rows:
        if e[0] == "phase":
            s.rect(20, ry, W - 40, 22, fill="#fff", stroke=e[2], rx=4, op=1)
            s.rect(20, ry, 6, 22, fill=e[2], stroke=e[2], rx=2)
            s.text(34, ry + 16, e[1], size=14, weight="bold", fill=e[2])
        elif e[0] == "stop":
            a, b = sorted((e[1], e[2]))
            x0, x1 = cx[a] - 30, cx[b] + 30
            s.rect(x0, ry + 2, X1 - x0 + 330, 20, fill=C["lred"], stroke=C["red"], rx=4)
            s.text(x0 + 8, ry + 17, "✕ " + e[3], size=13, fill=C["red"], weight="bold")
        elif e[0] == "note":
            s.rect(cx[e[1]] - 70, ry + 4, 140, 20, fill=C["lorange"], stroke=e[3], rx=8)
            s.text(cx[e[1]], ry + 18, e[2], size=12, fill=e[3], anchor="middle",
                   weight="bold")
        else:
            _, a, b, label, ref = e
            col = LANES[min(a, b) if a == 0 or b == 0 else b][2]
            col = LANES[b][2] if a < b else LANES[a][2]
            s.line(cx[a], ry + 22, cx[b], ry + 22, col=col, sw=1.6)
            lx = min(cx[a], cx[b]) + 6
            s.text(lx, ry + 16, label, size=12.5)
            if ref:
                s.text(X1 + 20, ry + 20, ref, size=12, mono=True, fill=C["blue"])
    y = bottom + 16
    q = grab(r"^(arasan-sdio:|sdio-cmd:)")
    if q:
        s.text(30, y, "QEMU raspi3b 实测（make SDIO_TRACE=1，doc/readme/rpi3/logs/qemu-sdio-trace1.log）：",
               size=13, weight="bold")
        y += 8
        s.rect(30, y, W - 60, 20 * len(q) + 12, fill="#20242a", stroke="#20242a", rx=6)
        for i, l in enumerate(q):
            s.text(42, y + 22 + 20 * i, l, size=12.5, mono=True,
                   fill="#ffb4a8" if "fail" in l or "error" in l or "no SDIO" in l else "#d8e3f0")
        y += 20 * len(q) + 30
    s.save(os.path.join(OUT, "sdio-wifi-sequence.svg"), y)


# ================================================================= formats
def bitfield(s, x, y, w, title, fields, total, example=None, unit="bit"):
    """fields: list of (hi, lo, name, color); bit numbering from total-1..0
    (unit='bit') or byte offsets 0.. (unit='byte', hi=offset, lo=size)."""
    s.text(x, y, title, size=14, weight="bold")
    y += 8
    bh = 34
    if unit == "bit":
        for hi, lo, name, col in fields:
            n = hi - lo + 1
            fx = x + w * (total - 1 - hi) / total
            fw = w * n / total
            s.rect(fx, y, fw, bh, fill=col, stroke="#556", rx=0)
            s.text(fx + fw / 2, y + 21, name, size=12 if fw > 60 else 10.5, anchor="middle")
            s.text(fx + 2, y + bh + 13, str(hi), size=10, fill=C["gray"], mono=True)
            if n > 1:
                s.text(fx + fw - 2, y + bh + 13, str(lo), size=10, fill=C["gray"],
                       mono=True, anchor="end")
    else:
        for off, size, name, col in fields:
            fx = x + w * off / total
            fw = w * size / total
            s.rect(fx, y, fw, bh, fill=col, stroke="#556", rx=0)
            s.text(fx + fw / 2, y + 21, name, size=12 if fw > 60 else 10.5, anchor="middle")
            s.text(fx + 2, y + bh + 13, f"+{off}", size=10, fill=C["gray"], mono=True)
    y += bh + 34
    for e in (example or []):
        s.text(x, y + 4, e, size=12, mono=True, fill="#333")
        y += 17
    return y + 14


def cmd52_arg(write, fn, addr, data=0, raw=0):
    return (write << 31) | (fn << 28) | (raw << 27) | ((addr & 0x1ffff) << 9) | (data if write else 0)


def cmd53_arg(write, fn, inc, addr, count, block=0):
    return (write << 31) | (fn << 28) | (block << 27) | (inc << 26) | ((addr & 0x1ffff) << 9) | (0 if count == 512 else count)


def formats():
    W = 1400
    s = Svg(W)
    y = 30
    s.text(30, y, "SDIO Wi-Fi 各层格式（逐位/逐字节），数值按本仓库代码计算", size=22, weight="bold")
    y += 34
    X, BW = 40, 1320
    y = bitfield(s, X, y, BW, "CMD52 IO_RW_DIRECT 参数（sdio.c:253）", [
        (31, 31, "R/W", C["lorange"]), (30, 28, "FN", C["lblue"]), (27, 27, "RAW", C["lgray"]),
        (26, 26, "0", "#fff"), (25, 9, "寄存器地址（17 位）", C["lteal"]), (8, 8, "0", "#fff"),
        (7, 0, "写数据 / 读时 0", C["lyel"])], 32, [
        f"读 F0 0x05 INT_PENDING     arg=0x{cmd52_arg(0,0,0x05):08x}",
        f"写 F1 0x1000a SBADDRLOW=0x80 arg=0x{cmd52_arg(1,1,0x1000a,0x80):08x}"
        "     RAW=1（读后写回）本仓库未用"])
    y = bitfield(s, X, y, BW, "CMD53 IO_RW_EXTENDED 参数（sdio.c:283）", [
        (31, 31, "R/W", C["lorange"]), (30, 28, "FN", C["lblue"]), (27, 27, "BLK", C["lred"]),
        (26, 26, "OP", C["lgreen"]), (25, 9, "起始地址（17 位）", C["lteal"]),
        (8, 0, "字节数 / 块数（0 = 512）", C["lyel"])], 32, [
        f"写固件一块 F1 0x9A00 512B 自增    arg=0x{cmd53_arg(1,1,1,0x9a00,512):08x}"
        f"     读 F2 帧头 0x8000 64B 固定   arg=0x{cmd53_arg(0,2,0,0x8000,64):08x}",
        "BLK=1 块模式：计数为块数，块长取 FBR(fn)+0x10/0x11 —— F1 块 64、F2 块 512，整块走 BLK=1"])
    y = bitfield(s, X, y, BW, "R4（CMD5 响应，48 位帧中的 32 位载荷 = RESP0；无 CRC，arasan_sdio.c:485）", [
        (31, 31, "C", C["lgreen"]), (30, 28, "功能数", C["lblue"]), (27, 27, "MP", C["lgray"]),
        (26, 24, "填充", "#fff"), (23, 0, "I/O OCR（电压窗：bit20=3.2-3.3 V，bit21=3.3-3.4 V…）", C["lyel"])], 32, [
        "C=IORDY（卡已上电就绪）。sdio.c:617 用第一次 R4 的 OCR 作为参数重发 CMD5，直到 C=1；功能数=2（F1、F2）"])
    y = bitfield(s, X, y, BW, "R5（CMD52/53 响应 RESP0；sdio.c:256 把 flags&0xcb 视为错误）", [
        (31, 16, "填充", "#fff"), (15, 15, "CRC", C["lred"]), (14, 14, "ILL", C["lred"]),
        (13, 12, "状态", C["lgray"]), (11, 11, "ERR", C["lred"]), (10, 10, "-", "#fff"),
        (9, 9, "FN", C["lred"]), (8, 8, "OOR", C["lred"]), (7, 0, "读出的数据", C["lyel"])], 32, [
        "状态 bit13:12 = DIS/CMD/TRN；0xcb00 = COM_CRC_ERROR | ILLEGAL_COMMAND | ERROR | FUNCTION_NUMBER | OUT_OF_RANGE；"
        "CMD52 读的值在 bit7:0，从 CMD 线返回"])
    y = bitfield(s, X, y, BW, "SDPCM 帧头 12 字节（小端；TX brcmfmac.c:1102，RX brcmfmac.c:1480-1562）", [
        (0, 2, "len", C["lyel"]), (2, 2, "~len", C["lyel"]), (4, 1, "seq", C["lgreen"]),
        (5, 1, "ch|flags", C["lblue"]), (6, 1, "nextlen", C["lgray"]), (7, 1, "doff", C["lteal"]),
        (8, 1, "fc", C["lred"]), (9, 1, "tx_max", C["lred"]), (10, 2, "保留", "#fff")], 12, [
        "ch：0=控制(BCDC ioctl) 1=事件 2=数据 3=glom 超帧；doff=载荷起点（本驱动 TX 固定 12）",
        "credit：固件在每个 RX 头里给出 tx_max，主机只能发 seq ∈ [tx_seq, tx_max)；fc 位图按优先级暂停 —— 本驱动检查 credit，fc 不用"],
        unit="byte")
    y = bitfield(s, X, y, BW, "BCDC 控制头 16 字节（ch0，struct brcmf_bcdc_dcmd，brcmfmac.c:207）", [
        (0, 4, "cmd", C["lorange"]), (4, 4, "len", C["lyel"]),
        (8, 4, "flags：id<<16 | ifidx<<12 | SET(2) | ERR(1)", C["lblue"]),
        (12, 4, "status（固件错误码）", C["lred"])], 16, [
        "例：iovar \"ver\" GET → cmd=262 len=259(4+255) flags=0x00010000，载荷 \"ver\\0\"，SDPCM len=287 → 线上 288B；"
        "回复同 id，载荷为版本字符串（brcmfmac.c:2126）"], unit="byte")
    y = bitfield(s, X, y, BW, "BCDC 数据头 4 字节（ch1/ch2，struct brcmf_bcdc_header，brcmfmac.c:214）", [
        (0, 1, "flags(ver<<4)", C["lorange"]), (1, 1, "prio", C["lgreen"]),
        (2, 1, "flags2(ifidx)", C["lblue"]), (3, 1, "doff×4", C["lteal"])], 4, [
        "TX：flags=0x20（版本 2），其余 0（brcmfmac.c:1126）；RX：跳过 4 + doff×4 字节后是以太帧（brcmfmac.c:1631）"],
        unit="byte")
    y = bitfield(s, X, y, BW, "事件包（ch1 载荷，BCDC 头之后；大端；brcmfmac.c:1596-1623）", [
        (0, 14, "以太头 type=0x886c", C["lgray"]), (14, 10, "bcmeth 10B", C["lyel"]),
        (24, 4, "ver|flags", C["lorange"]), (28, 4, "event_type", C["lred"]),
        (32, 4, "status", C["lorange"]), (36, 4, "reason", C["lorange"]),
        (40, 8, "auth/datalen", C["lgray"]), (48, 6, "addr", C["lblue"]),
        (54, 16, "ifname", C["lgray"]), (70, 2, "if/bss", C["lgray"])], 72, [
        "bcmeth = subtype 0x8001、length、version、OUI 00:10:18、usr_subtype 1",
        "订阅：iovar event_msgs 位图 16B，驱动打开 0,1,2,3,5,6,7,8,9,11,12,16,19,46（SET_SSID/JOIN/AUTH/ASSOC/LINK/PSK_SUP…，brcmfmac.c:2325）"],
        unit="byte")
    s.save(os.path.join(OUT, "sdio-wifi-formats.svg"), y + 6)


if __name__ == "__main__":
    os.makedirs(OUT, exist_ok=True)
    layers()
    sequence()
    formats()
