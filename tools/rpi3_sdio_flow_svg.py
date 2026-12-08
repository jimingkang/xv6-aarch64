#!/usr/bin/env python3
"""The Raspberry Pi 3B+ on-board Wi-Fi bring-up, stage by stage, as read from
a real WIFI_TRACE=1 boot log (7e999b7): from the Arasan host probe to data
frames on wlan0.

  python3 tools/rpi3_sdio_flow_svg.py

sdio-wifi-flow.svg        static sequence diagram, all nine stages
sdio-wifi-flow-anim.svg   the same, animated one stage at a time (SMIL; plays
                          in a browser, also when shown through <img>)
"""
import os, sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from rpi3_sdio_wifi_svg import C, OUT, FONT, MONO, esc  # noqa: E402

LANES = [
    ("host", "主机 CPU", "brcmfmac / net", C["purple"], C["lpur"]),
    ("arasan", "Arasan SDHCI", "CMD/DAT 线、IRQ 62", C["blue"], C["lblue"]),
    ("f0", "F0  CCCR/FBR", "卡公共寄存器", C["teal"], C["lteal"]),
    ("f1", "F1  backplane", "芯片内部总线", C["gold"], C["lyel"]),
    ("fw", "F2 / CR4 固件", "SDPCM 帧、BCDC", C["green"], C["lgreen"]),
    ("ap", "AP 路由器", "802.11 / EAPOL / IP", C["orange"], C["lorange"]),
]
LX = {k: 110 + i * 190 for i, (k, *_) in enumerate(LANES)}

# (name, time, summary, [(from, to, label, log-or-None)])
STAGES = [
    ("① 主机控制器上电", "t=187 ms", "GPIO 切到 Arasan，400 kHz 枚举时钟；CAP0=0 → 只能 PIO", [
        ("host", "arasan", "GPIO34-39 → ALT3，CMD/DAT 上拉", "wifi1: arasan probe ... GPIO34-39 ALT3"),
        ("host", "arasan", "SDCLK = 200 MHz / (2×250) = 400 kHz", "wifi1: arasan clock 400000 Hz (divider fa)"),
    ]),
    ("② SDIO 枚举", "t=213–288 ms", "CMD0/5/3/7 → 4 位总线 → 50 MHz → 读 CIS 认出 02d0:a9a6", [
        ("arasan", "f0", "CMD0 复位；CMD5 arg=0", None),
        ("f0", "arasan", "R4=30ffff00：3 个功能", "wifi2: CMD5 arg=0 -> OCR=30ffff00 functions=3"),
        ("arasan", "f0", "CMD5 arg=ffff00", None),
        ("f0", "arasan", "R4=b0ffff00：IORDY=1", "wifi2: CMD5 arg=ffff00 -> R4=b0ffff00 IORDY"),
        ("arasan", "f0", "CMD3 → RCA=1；CMD7 选中", "wifi2: CMD3 -> RCA=1; CMD7 select card"),
        ("arasan", "f0", "CMD52 CCCR 0x07=2：4 位总线", "wifi2: CCCR BUS_INTERFACE=42 (4-bit)"),
        ("arasan", "f0", "CCCR 0x13 EHS + CIS 比较 → 50 MHz", "sdio: high speed, bus clock 50000000 Hz"),
        ("f0", "host", "FBR/CIS：vendor 2d0 device a9a6", "wifi2: FBR1 class=0 CIS=1000 -> vendor=2d0 device=a9a6"),
    ]),
    ("③ 识别芯片（F1）", "t=4299–4355 ms", "打开 F1，设块大小；用 backplane 窗口读 CHIPID", [
        ("host", "f0", "IO_ENABLE=2 → IO_READY=2（3 µs）", "wifi3: CCCR IO_ENABLE=2 -> IO_READY=2"),
        ("host", "f0", "FBR 块大小 F1=64、F2=512", "brcmfmac: F1 block 64, F2 block 512, block mode on"),
        ("host", "f1", "SBADDR=0x18000000；CMD53 读 @8000", None),
        ("f1", "host", "CHIPID=15264345：BCM4345 rev 6", "wifi3: CHIPID=15264345 chip=4345 rev=6"),
    ]),
    ("④ 下载固件", "t=4395–5004 ms", "EROM 找核心 → 停 CR4 → 写 609 KB 固件和 NVRAM → 释放 CR4", [
        ("host", "f1", "读 EROM：5 个核心", "wifi4: EROM: 5 cores ChipCommon=18000000 ..."),
        ("host", "f1", "CR4 CPUHALT，D11 复位", "wifi4: set_passive: CR4 halted, D11 held in reset"),
        ("host", "fw", "固件 609309 B → TCM 0x198000（块模式，19 窗口）", "wifi4: BIN 609309 bytes -> TCM 198000, 19 windows, 557 ms"),
        ("host", "fw", "NVRAM 1748 B → RAM 末尾 + token", "wifi4: NVRAM 1748 bytes -> 25f92c token=fe4b01b4"),
        ("host", "fw", "复位向量写到地址 0，释放 CR4", "wifi4: set_active: reset vector b83ef198, CR4 released"),
    ]),
    ("⑤ 打开 F2，控制面就绪", "t=5098–5244 ms", "固件起来 → 邮箱 FWREADY → 第一批 BCDC 请求 → 开中断", [
        ("host", "f0", "IO_ENABLE=6：打开 F2", None),
        ("fw", "host", "87 ms 后 F2 就绪；邮箱 0x40008 协议 4", "wifi5: FWREADY mailbox=40008 protocol=4"),
        ("host", "fw", "BCDC GET ver", "wifi6: dcmd tx ch=0 id=1 cmd=262 ver GET"),
        ("fw", "host", "wl0: 7.45.265", "brcmfmac: firmware version wl0: ... 7.45.265"),
        ("host", "fw", "clmload ×3、cur_etheraddr、UP", "brcmfmac: wlan0 mac=b8:27:eb:72:b5:f6"),
        ("host", "f0", "CCCR INT_ENABLE=3；Arasan CARD_INT → IRQ 62", "wifi5: arasan IRPT_EN=CARD_INT -> IRQ 62 enabled"),
    ]),
    ("⑥ 配置连接参数", "t=5534–6129 ms", "/bin/wifi：DOWN/UP、事件掩码、INFRA/AUTH/WSEC → SET_SSID", [
        ("host", "fw", "DOWN / UP；event_msgs；mpc；rxglom=0", "wifi6: cmd=263 bus:rxglom SET"),
        ("host", "fw", "SET_INFRA、SET_AUTH、SET_WSEC=AES、wpa_auth", "wifi6: cmd=263 bsscfg:wpa_auth SET"),
        ("fw", "host", "sup_wpa → -23；SET_WSEC_PMK → -2", "brcmfmac: SET_WSEC_PMK unsupported; host EAPOL required"),
        ("host", "fw", "SET_SSID TP-Link_B114", "wifi7: join SET_SSID TP-Link_B114 (WPA2-PSK/AES)"),
        ("fw", "ap", "802.11 认证 + 关联请求", None),
        ("host", "fw", "GET_BSSID → -17（还没关联上）", "wifi6: cmd=23 GET ... status=-17"),
    ]),
    ("⑦ 关联与 WPA2 四次握手", "t=8777–16081 ms", "第一轮 M2 用后备 RSN IE 被拒；取到真实 IE 后第二轮成功", [
        ("fw", "host", "事件 ch1 + 超帧 ch3（拆开分发）", "wifi9: rx ch=3 len=512 seq=28 tx_max=62"),
        ("ap", "host", "EAPOL M1（ch2）", "brcmfmac: received EAPOL frame len=113 key-info=08a"),
        ("host", "ap", "M2（后备 RSN IE）×3 → 被忽略", "brcmfmac: sent WPA2 EAPOL M2 replay=0001 rsn=22 fallback"),
        ("host", "fw", "GET_BSSID ok；assoc_req_ies → 真实 RSN IE", "brcmfmac: association RSN IE captured len=22"),
        ("ap", "host", "M1（重新开始）", None),
        ("host", "ap", "M2（真实 RSN IE）", "brcmfmac: sent WPA2 EAPOL M2 replay=0001 rsn=22 firmware"),
        ("ap", "host", "M3：MIC + 加密的 GTK", "wifi7: EAPOL M3 rx key-info=13ca key-data=56"),
        ("host", "fw", "wsec_key ×2：装 PTK、GTK", "wifi6: cmd=263 bsscfg:wsec_key SET"),
        ("host", "ap", "M4 → 数据端口打开", "wifi7: WPA2 done: PTK + GTK installed"),
    ]),
    ("⑧ DHCP 与 ARP", "t=16588–16900 ms", "拿到 192.168.0.201，ARP 找到网关，关闭省电", [
        ("host", "ap", "DHCP DISCOVER（ch2 type=800）", "wifi10: tx ch=2 len=360 type=800 seq=34"),
        ("ap", "host", "DHCP OFFER", "wifi9: rx ch=2 len=608 seq=52"),
        ("host", "ap", "DHCP REQUEST → ACK", "dhcp: dev=wlan0 address=192.168.0.201"),
        ("host", "ap", "ARP 查网关", "arp: dev=wlan0 gateway 192.168.0.1 is f0:9:d:cb:b1:14"),
        ("host", "fw", "SET_PM 0：关闭省电", "brcmfmac: power save off"),
    ]),
    ("⑨ 稳定收发", "t≥17731 ms", "每帧：DAT1 中断 → NAPI → CCCR → INTSTATUS → F2 读帧；发帧看 credit", [
        ("fw", "arasan", "I_HMB_FRAME_IND → DAT1 拉低", None),
        ("arasan", "host", "CARD_INT → IRQ 62 → 关检测 → NAPI", "wifi8: irq DAT1 -> CARD_INT -> IRQ 62 x1"),
        ("host", "f0", "CMD52 读 CCCR 0x05：F1 有中断", None),
        ("host", "f1", "读 INTSTATUS=0x40，写 1 清零", None),
        ("fw", "host", "CMD53 读 F2：64 B + 余下 → 以太帧", "wifi9: rx ch=2 len=60 seq=57 tx_max=78 intstatus=40"),
        ("host", "arasan", "读空：清状态，开检测、开 IRQ", "wifi11: napi frames=2 drained=1 -> CARD_INT re-enabled"),
        ("host", "fw", "发帧：seq < tx_max → CMD53 写 F2", "wifi10: tx ch=2 len=60 type=806 seq=40 tx_max=80 window=40"),
    ]),
]

W = 1640
LOGX = 1170
HEAD_Y = 70
LANE_TOP = 70


def header(o, y=HEAD_Y):
    o.append(f'<rect x="{LOGX-10}" y="{y}" width="{W-LOGX}" height="46" rx="6" fill="#f0f2f5" stroke="#b9c1cc" stroke-width="1.2"/>')
    o.append(f'<text x="{LOGX}" y="{y+20}" font-size="14" font-weight="bold" fill="#444">对应的日志行</text>')
    o.append(f'<text x="{LOGX}" y="{y+37}" font-size="11" fill="#555">make WIFI_TRACE=1，3B+ 实板</text>')
    for k, name, sub, col, fill in LANES:
        x = LX[k]
        o.append(f'<rect x="{x-82}" y="{y}" width="164" height="46" rx="6" fill="{fill}" stroke="{col}" stroke-width="1.5"/>')
        o.append(f'<text x="{x}" y="{y+20}" text-anchor="middle" font-size="14" font-weight="bold" fill="{col}">{esc(name)}</text>')
        o.append(f'<text x="{x}" y="{y+37}" text-anchor="middle" font-size="11" fill="#555">{esc(sub)}</text>')


def svg_open(h, extra=""):
    return (f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{h}" viewBox="0 0 {W} {h}" '
            f'font-family="{FONT}" font-size="13">'
            '<defs><marker id="ar" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" '
            'orient="auto-start-reverse"><path d="M0,0 L10,5 L0,10 z" fill="context-stroke"/></marker></defs>'
            f'<rect width="{W}" height="{h}" fill="#fafbfc"/>{extra}')


def arrow(o, a, b, y, label, col, extra=""):
    x1, x2 = LX[a], LX[b]
    d = 1 if x2 > x1 else -1
    o.append(f'<line x1="{x1 + d*4}" y1="{y}" x2="{x2 - d*6}" y2="{y}" stroke="{col}" stroke-width="1.8" marker-end="url(#ar)"/>')
    lx = min(x1, x2) + 8
    o.append(f'<text x="{lx}" y="{y-6}" font-size="12" fill="#222">{esc(label)}</text>')


def lane_color(k):
    return {l[0]: l[3] for l in LANES}[k]


# ------------------------------------------------------------------ static
def static():
    o = []
    o.append(f'<text x="20" y="30" font-size="20" font-weight="bold" fill="#111">树莓派 3B+ 板载 Wi-Fi：从配置到数据收发（实板 WIFI_TRACE=1 日志）</text>')
    o.append(f'<text x="20" y="52" font-size="12" fill="#666">泳道：谁和谁通信；箭头上方是动作，最右一栏是对应的日志行。t = 开机后毫秒数</text>')
    header(o)
    y = HEAD_Y + 70
    lines_start = y - 14
    for name, t, summ, msgs in STAGES:
        o.append(f'<rect x="10" y="{y-16}" width="{W-20}" height="38" rx="4" fill="#e9edf3" stroke="#c5cdd8"/>')
        o.append(f'<text x="22" y="{y+8}" font-size="15" font-weight="bold" fill="#111">{esc(name)}</text>')
        o.append(f'<text x="250" y="{y+8}" font-size="12" fill="{C["blue"]}" font-weight="bold">{esc(t)}</text>')
        o.append(f'<text x="380" y="{y+8}" font-size="12" fill="#333">{esc(summ)}</text>')
        y += 44
        for a, b, label, log in msgs:
            arrow(o, a, b, y, label, lane_color(a))
            if log:
                o.append(f'<text x="{LOGX}" y="{y+4}" font-size="11" fill="#5f6b78" font-family="{MONO}">{esc(log)}</text>')
            y += 34
        y += 14
    lanes = []
    for k, *_ in LANES:
        lanes.append(f'<line x1="{LX[k]}" y1="{HEAD_Y+46}" x2="{LX[k]}" y2="{y}" stroke="#c9d0da" stroke-width="1.2" stroke-dasharray="4 4"/>')
    h = y + 20
    with open(os.path.join(OUT, "sdio-wifi-flow.svg"), "w") as f:
        f.write(svg_open(h) + "\n".join(lanes + o) + "</svg>\n")
    print("wrote sdio-wifi-flow.svg")


# ---------------------------------------------------------------- animated
STEP = 1.6     # seconds per message
PAUSE = 2.0    # after each stage


def anim():
    H = 700
    o = []
    # timing
    starts, t = [], 0.6
    for _, _, _, msgs in STAGES:
        starts.append(t)
        t += len(msgs) * STEP + PAUSE
    total = t + 1.0
    o.append(f'<rect id="clock" width="1" height="1" fill="none"><animate id="m" attributeName="x" '
             f'from="0" to="1" dur="{total:.1f}s" begin="0s;m.end"/></rect>')
    o.append(f'<text x="20" y="30" font-size="20" font-weight="bold" fill="#111">树莓派 3B+ 板载 Wi-Fi：从配置到数据收发（动画）</text>')
    o.append(f'<text x="20" y="52" font-size="12" fill="#666">按实板 WIFI_TRACE=1 日志逐阶段播放，约 {total:.0f} s 一轮，自动循环</text>')
    header(o)
    for k, *_ in LANES:
        o.append(f'<line x1="{LX[k]}" y1="{HEAD_Y+46}" x2="{LX[k]}" y2="{H-150}" stroke="#c9d0da" stroke-width="1.2" stroke-dasharray="4 4"/>')
    # stage strip at the bottom
    sw = (W - 40) / len(STAGES)
    for i, (name, tm, summ, msgs) in enumerate(STAGES):
        x = 20 + i * sw
        t0 = starts[i]
        t1 = starts[i + 1] if i + 1 < len(STAGES) else total
        o.append(f'<rect x="{x+2:.1f}" y="{H-60}" width="{sw-4:.1f}" height="44" rx="5" fill="#eef1f5" stroke="#c5cdd8">'
                 f'<set attributeName="fill" to="#eef1f5" begin="m.begin"/>'
                 f'<set attributeName="fill" to="{C["lblue"]}" begin="m.begin+{t0:.2f}s"/>'
                 f'<set attributeName="stroke" to="{C["blue"]}" begin="m.begin+{t0:.2f}s"/>'
                 f'<set attributeName="fill" to="{C["lgreen"]}" begin="m.begin+{t1:.2f}s"/>'
                 f'<set attributeName="stroke" to="{C["green"]}" begin="m.begin+{t1:.2f}s"/>'
                 f'<set attributeName="stroke" to="#c5cdd8" begin="m.begin"/></rect>')
        short = name.split(" ")[0] if False else name
        o.append(f'<text x="{x+sw/2:.1f}" y="{H-41}" text-anchor="middle" font-size="11" font-weight="bold">{esc(short[:9])}</text>')
        o.append(f'<text x="{x+sw/2:.1f}" y="{H-25}" text-anchor="middle" font-size="10" fill="#555">{esc(tm)}</text>')

    def vis(t0, t1):
        return (f'<set attributeName="opacity" to="0" begin="m.begin"/>'
                f'<set attributeName="opacity" to="1" begin="m.begin+{t0:.2f}s"/>'
                f'<set attributeName="opacity" to="0" begin="m.begin+{t1:.2f}s"/>')

    for i, (name, tm, summ, msgs) in enumerate(STAGES):
        t0 = starts[i]
        t1 = starts[i + 1] if i + 1 < len(STAGES) else total
        g = [f'<g opacity="0">{vis(t0, t1)}']
        g.append(f'<rect x="10" y="{HEAD_Y+56}" width="{W-20}" height="34" rx="4" fill="#e9edf3" stroke="#c5cdd8"/>')
        g.append(f'<text x="22" y="{HEAD_Y+79}" font-size="16" font-weight="bold">{esc(name)}</text>')
        g.append(f'<text x="250" y="{HEAD_Y+79}" font-size="12" font-weight="bold" fill="{C["blue"]}">{esc(tm)}</text>')
        g.append(f'<text x="380" y="{HEAD_Y+79}" font-size="12" fill="#333">{esc(summ)}</text>')
        g.append('</g>')
        o.extend(g)
        y = HEAD_Y + 125
        for j, (a, b, label, log) in enumerate(msgs):
            ts = t0 + j * STEP
            col = lane_color(a)
            x1, x2 = LX[a], LX[b]
            d = 1 if x2 > x1 else -1
            g = [f'<g opacity="0">{vis(ts, t1)}']
            g.append(f'<line x1="{x1 + d*4}" y1="{y}" x2="{x2 - d*6}" y2="{y}" stroke="{col}" stroke-width="2" marker-end="url(#ar)"/>')
            g.append(f'<text x="{min(x1, x2) + 8}" y="{y-7}" font-size="12">{esc(label)}</text>')
            if log:
                g.append(f'<text x="{LOGX}" y="{y+4}" font-size="11" fill="#5f6b78" font-family="{MONO}">{esc(log)}</text>')
            # travelling packet
            g.append(f'<circle r="6" cx="0" cy="0" fill="{col}" opacity="0">'
                     f'<set attributeName="opacity" to="0" begin="m.begin"/>'
                     f'<set attributeName="opacity" to="1" begin="m.begin+{ts:.2f}s"/>'
                     f'<set attributeName="opacity" to="0" begin="m.begin+{ts+0.9:.2f}s"/>'
                     f'<animateMotion path="M{x1},{y} L{x2},{y}" dur="0.9s" begin="m.begin+{ts:.2f}s" fill="freeze"/></circle>')
            g.append('</g>')
            o.extend(g)
            y += 40
    with open(os.path.join(OUT, "sdio-wifi-flow-anim.svg"), "w") as f:
        f.write(svg_open(H) + "\n".join(o) + "</svg>\n")
    print(f"wrote sdio-wifi-flow-anim.svg ({total:.0f} s loop)")


if __name__ == "__main__":
    static()
    anim()
