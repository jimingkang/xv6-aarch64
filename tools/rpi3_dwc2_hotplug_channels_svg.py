#!/usr/bin/env python3
"""DWC2 hotplug on the Pi 3B+, channel by channel: every host channel's registers next to the
in-memory queue / record the CPU keeps for it, plus a step-by-step animation of one plug and
one unplug of the Logitech receiver.

Values come from doc/readme/rpi3/logs/pi3bplus-hotplug-logitech.log (P<line>),
pi3bplus-hotplug-logitech-unplug.log (U<line>) and qemu-usbkbd-hotplug.log; values the default
build never prints are computed from the register writes in kernel/drivers/usb/host/dwc2.c and
marked with '*'.

    python3 tools/rpi3_dwc2_hotplug_channels_svg.py
    -> doc/readme/rpi3/images/dwc2-hotplug-channels.svg         (static: channels, memory queues, threads)
       doc/readme/rpi3/images/dwc2-hotplug-channels-anim.svg    (click-to-step: plug / unplug)
       doc/readme/rpi3/images/dwc2-kbd-intr-anim.svg            (click-to-step: one key press on ch6)
       doc/readme/rpi3/images/dwc2-ch6-kbd-mouse-timeline.svg   (static: keyboard / mouse sharing ch6)
The two animations step on button / dot / arrow-key clicks when the SVG is opened directly in a
browser; inside a Markdown <img> no script runs and only step 0 is shown.
"""
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
IMG = os.path.join(ROOT, 'doc/readme/rpi3/images')
FONT = "'PingFang SC','Hiragino Sans GB','Noto Sans CJK SC','Helvetica Neue',Arial,sans-serif"
MONO = 'Menlo,Consolas,monospace'

BLUE, BLUE_L = '#1f6fd6', '#e8f1fc'
RED, RED_L = '#d0312d', '#fdeceb'
GREEN, GREEN_L = '#2e8b3e', '#e9f6eb'
ORANGE, ORANGE_L = '#a0661a', '#fbf1e1'
PURP, PURP_L = '#8e44ad', '#f4ebf8'
GREY, GREY_L = '#555555', '#f3f3f3'
YEL, YEL_L = '#b8860b', '#fdf7e1'
TEAL, TEAL_L = '#16808a', '#e3f4f5'
INK = '#222222'


# --------------------------------------------------------------------------- register decoding
def d_hcchar(v):
    if v is None:
        return ''
    if v == 0:
        return '已停（CHENA = 0）'
    t = ['控制', '等时', '批量', '中断'][(v >> 18) & 3]
    s = f"addr{(v >> 22) & 0x7f} EP{(v >> 11) & 0xf} {'IN' if (v >> 15) & 1 else 'OUT'} {t} mps{v & 0x7ff}"
    if (v >> 17) & 1:
        s += ' 低速'
    return s


def d_hcsplt(v):
    if v is None:
        return ''
    if not (v >> 31) & 1:
        return '不 split（高速直连）'
    return f"split → hub{(v >> 7) & 0x7f} 口{v & 0x7f}" + (' CSPLIT' if (v >> 16) & 1 else ' SSPLIT')


def d_hctsiz(v):
    if v is None:
        return ''
    pid = {0: 'DATA0', 1: 'DATA2', 2: 'DATA1', 3: 'SETUP'}[(v >> 29) & 3]
    return f"{pid} {(v >> 19) & 0x3ff} 包 {v & 0x7ffff} B"


HCINT_BITS = [(0, 'XFERCOMPL'), (1, 'CHHLTD'), (2, 'AHBERR'), (3, 'STALL'), (4, 'NAK'),
              (5, 'ACK'), (6, 'NYET'), (7, 'XACTERR'), (8, 'BBLERR'), (9, 'FRMOVRUN'), (10, 'DTERR')]


def d_hcint(v):
    if v is None:
        return ''
    if v == 0x79f:
        return '完成 停 NAK 错误'
    if v == 0x7ff:
        return '再加 ACK NYET'
    if v == 0x3fff:
        return '写 1 清全部'
    if v == 0:
        return '不开中断'
    return ' '.join(n for b, n in HCINT_BITS if (v >> b) & 1)


def hcchar(addr, ep, din, eptype, mps, low=False, chena=True):
    v = (addr << 22) | (ep << 11) | (eptype << 18) | mps
    if din:
        v |= 1 << 15
    if low:
        v |= 1 << 17
    if chena:
        v |= 1 << 31
    return v


MASK_STD = 0x79f       # XFERCOMPL | CHHLTD | NAK | HCINT_ERRORS
MASK_SPLIT = 0x7ff     # + ACK | NYET (channel 6 split state machine)
CH7_HCCHAR = hcchar(1, 1, True, 3, 1)          # 0x804c8801 (+ODDFRM on even frames)
CH7_HCTSIZ = (1 << 19) | 1                     # DATA0/1, 1 packet, 1 byte (4 ports + hub bit)
CH0_HUB_IN = hcchar(1, 0, True, 0, 64, chena=False)   # GET_STATUS data stage to the hub


# --------------------------------------------------------------------------- tiny SVG writer
def _w(ch):
    return 1.0 if ord(ch) > 0x2e7f else 0.56


def wrap(txt, units):
    """greedy wrap by display width (CJK = 1 unit, Latin ~0.56), never splitting identifiers"""
    import re
    toks = re.findall(r'[A-Za-z0-9_.\[\]()&=<>~|*/+-]+|\s+|.', txt)
    out, cur, w = [], '', 0.0
    for t in toks:
        tw = sum(_w(c) for c in t)
        if cur and w + tw > units:
            out.append(cur.rstrip())
            cur, w = t.lstrip(), sum(_w(c) for c in t.lstrip())
        else:
            cur, w = cur + t, w + tw
    if cur.strip():
        out.append(cur.rstrip())
    return out or ['']


def esc(s):
    return str(s).replace('&', '&amp;').replace('<', '&lt;').replace('>', '&gt;')


class Svg:
    def __init__(self, w, h):
        self.w, self.h, self.o, self.markers = w, h, [], set()

    def add(self, s):
        self.o.append(s)

    def rect(self, x, y, w, h, fill='none', stroke=GREY, rx=8, sw=1.5, dash=None, op=None):
        d = f' stroke-dasharray="{dash}"' if dash else ''
        o = f' opacity="{op}"' if op is not None else ''
        self.add(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="{rx}" fill="{fill}" '
                 f'stroke="{stroke}" stroke-width="{sw}"{d}{o}/>')

    def text(self, x, y, s, size=15, fill=INK, weight=None, anchor='start', mono=False):
        f = f' font-family="{MONO}"' if mono else ''
        wt = f' font-weight="{weight}"' if weight else ''
        a = f' text-anchor="{anchor}"' if anchor != 'start' else ''
        self.add(f'<text x="{x}" y="{y}" font-size="{size}" fill="{fill}"{wt}{a}{f}>{esc(s)}</text>')

    def lines(self, x, y, rows, size=15, gap=None, fill=INK, mono=False):
        gap = gap or int(size * 1.55)
        for i, r in enumerate(rows):
            if isinstance(r, tuple):
                self.text(x, y + i * gap, r[0], size, r[1], mono=mono)
            else:
                self.text(x, y + i * gap, r, size, fill, mono=mono)
        return y + len(rows) * gap

    def path(self, pts, color, sw=2.2, dash=None, head=True):
        mid = 'a' + color.lstrip('#')
        self.markers.add(color)
        d = 'M' + ' L'.join(f'{x},{y}' for x, y in pts)
        da = f' stroke-dasharray="{dash}"' if dash else ''
        mk = f' marker-end="url(#{mid})"' if head else ''
        self.add(f'<path d="{d}" fill="none" stroke="{color}" stroke-width="{sw}"{da}{mk}/>')

    def box(self, x, y, w, h, title, color, light, rows=(), size=15, foot=None, title_size=18):
        self.rect(x, y, w, h, light, color, rx=10, sw=2)
        self.text(x + 18, y + 32, title, title_size, color, weight='600')
        self.lines(x + 18, y + 62, rows, size)
        if foot:
            self.text(x + w - 14, y + h - 12, foot, 13, ORANGE, anchor='end', mono=True)

    def render(self, extra_defs=''):
        defs = ''.join(
            f'<marker id="a{c.lstrip("#")}" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="5.5" '
            f'markerHeight="5.5" orient="auto-start-reverse"><path d="M0,0 L10,5 L0,10 z" fill="{c}"/></marker>'
            for c in sorted(self.markers))
        return (f'<svg xmlns="http://www.w3.org/2000/svg" xml:space="preserve" width="{self.w}" '
                f'height="{self.h}" viewBox="0 0 {self.w} {self.h}" font-family="{FONT}">\n'
                f'<defs>{defs}{extra_defs}</defs>\n<rect width="100%" height="100%" fill="#ffffff"/>\n'
                + '\n'.join(self.o) + '\n</svg>\n')


# --------------------------------------------------------------------------- channel table
# (ch, use, hcchar, hcsplt, hctsiz, hcintmsk, how the CPU waits, memory queue lines, colour)
CHANNELS = [
    (0, 'EP0 控制（所有设备）', 0x01008008, 0x8000c083, 0x40080008, 0,
     '调用者原地读 HCINT0（同步）',
     ['无队列：setup_buf / ctrl_buf / ctrl_bounce 静态缓冲',
      '调用者排队靠自己：hub kworker、probe 并发调 control()'], BLUE),
    (1, 'CDC 网卡发包 bulk OUT', None, 0, None, 0,
     '持 usb_lock 忙等（usbnet）',
     ['无队列：tx_buf[2048] 单缓冲', '一次只发一包，发完才返回'], GREY),
    (2, 'CDC 网卡收包 bulk IN', None, 0, None, MASK_STD,
     'IRQ 置 pending，usbnet 轮询取',
     ['rx_buf + rx_deliver_buf，rx_armed 标志', '只有一个在途请求，取走再 arm_rx()'], GREY),
    (3, '通用 bulk IN（MCU 响应）', None, None, None, 0,
     '调用者原地读 HCINT3（同步）',
     ['无队列：调用者给的缓冲（mt7601u 命令响应）', 'split 与否由 usb_route[addr] 决定'], GREY),
    (4, '异步 bulk IN 收包（mt7601u）', None, 0, None, MASK_STD,
     'IRQ → NAPI（mt7601u_wq）',
     ['async_rx[4]：FREE→QUEUED→ACTIVE→DONE', 'async_rx_active = 占用通道 4 的槽'], GREY),
    (5, '通用 bulk OUT（发包、命令）', None, None, None, 0,
     '调用者原地读 HCINT5（同步）',
     ['无队列：调用者给的缓冲', '发包、固件下载都走这里'], GREY),
    (6, 'HID 中断 IN（键盘、鼠标轮流）', 0x810c8808, 0x8000c083, 0x00080008, MASK_SPLIT,
     'IRQ 快速路径 + system_wq',
     ['interrupt_rx[4]：urb·pending·inflight·work·retry_work',
      'rotate 游标轮转；URB → kbd->report[8]'], PURP),
    (7, 'Hub 状态变化 IN（插拔检测）', CH7_HCCHAR, 0, CH7_HCTSIZ, MASK_STD,
     'IRQ → dwc2_hub_wq',
     ['hub_interrupt_rx{urb, work, active} → dwc2_hub_urb',
      'dwc2_hub_status[1]；hub_event_work、hub_retry_work'], RED),
]
HOT = {0, 6, 7}


def hx(v):
    return '—' if v is None else f'0x{v:08x}'


def static_figure():
    W, H = 3200, 1560
    s = Svg(W, H)
    s.text(W / 2, 42, 'RPi3（rpi3-lock）USB 热插拔通道图：DWC2 八个通道的寄存器、各自在内存里的队列、①–⑨ 号插入流程',
           28, INK, weight='600', anchor='middle')
    s.text(W / 2, 74, '源码 kernel/drivers/usb/host/dwc2.c；寄存器值取自 pi3bplus-hotplug-logitech.log（3B+ 实板，罗技接收器 46d:c534 插 LAN7515 口 3），'
           '带 * 的按代码计算', 15, GREY, anchor='middle')

    # ---- top row: contexts
    s.box(30, 100, 760, 250, 'dwc2_hub_wq：1 个 kworker（热插拔全在这里）', RED, RED_L, [
        'hub_interrupt_rx.work → dwc2_hub_urb_work：读 HCINT7 / HCTSIZ7，giveback',
        '  → dwc2_hub_urb_complete：位图非 0 → queue_work(dwc2_hub_event_work)',
        'dwc2_hub_event_worker：ch0 GET_STATUS 变化的口，位图变了就',
        '  拆旧拓扑 → dwc2_init() 整棵树重新枚举 → probe → start_hub_monitor',
        'dwc2_hub_retry_work（定时，~260 ms）：NAK 后重新布防 ch7，兼看门狗'],
        foot='usb_lock · cancel_delayed_work_sync')
    s.box(820, 100, 700, 250, 'system_wq · dwc2_periodic_wq · usbkbd_wq（ch6）', PURP, PURP_L, [
        'system_wq（4 线程）：dwc2_interrupt_urb_work 读 HCINT6',
        '  有数据 → usb_hcd_giveback_urb → usbkbd_irq_complete',
        '  NAK / NYET 过期 → 放开 ch6，retry_work 定时（10 ms tick）',
        'dwc2_periodic_wq（1 线程）：retry_work → pending=1 → 轮转调度',
        'usbkbd_wq / usbmouse_wq：处理报告，再 usb_submit_urb'],
        foot='usb_lock · kbd->lock')
    s.box(1550, 100, 750, 250, '网卡与同步批量（本次插拔没用到）', GREY, GREY_L, [
        'mt7601u_wq：NAPI poll → dwc2_usb_bulk_rx_complete（ch4）',
        '  NAK → 槽改回 QUEUED，下一个 QUEUED 槽上通道 4',
        'usbnet（CDC，QEMU usb-net）：发包 ch1、收包 ch2，网络轮询驱动',
        'dwc2_usb_bulk：ch3（IN）/ ch5（OUT）同步忙等',
        '插拔时 usbnet_detach()，网卡跟着整树重建'],
        foot='usb_lock')

    M0 = 440                      # top of the middle band
    DX, DW = 560, 1180
    MX, MW = 1780, 520
    BH = 700                      # height of the DWC2 / memory frames
    # ---- IRQ context
    s.box(30, M0 + 20, 500, 300, '中断上下文 dwc2_irq（IRQ 9，cpu0）', RED, RED_L, [
        '读 GINTSTS.HCHINT → HAINT & HAINTMSK',
        'ch6 split：ACK → 忙等 HFNUM +2 微帧 → CSPLIT',
        '      NYET → 同一帧内重发（≤3 次）',
        '其余：HAINTMSK &= ~bit、pending |= bit',
        'ch4 → mt7601u_rx_irq() → napi_schedule',
        'ch6 → schedule_work(system_wq)',
        'ch7 → queue_work(dwc2_hub_wq)'], foot='usb_lock（仅 ch6 快速路径）')

    # ---- DWC2
    s.rect(DX, M0, DW, BH, '#fafafa', '#444', rx=10, sw=2.4)
    s.rect(DX + 8, M0 + 8, DW - 16, BH - 16, 'none', '#999', rx=8, sw=1, dash='5 4')
    s.text(DX + 24, M0 + 38, 'DWC2 主机控制器（0x3F98_0000）：8 组通道寄存器 0x500 + 0x20·n；每个通道一次只跑一个事务',
           19, INK, weight='600')
    gy = M0 + 56
    s.rect(DX + 20, gy, DW - 40, 128, '#ffffff', '#bbb', rx=6, sw=1)
    s.text(DX + 34, gy + 24, '全局寄存器', 15, ORANGE, weight='600')
    s.lines(DX + 34, gy + 50, [
        'GAHBCFG = 0x00000021（DMA_EN | GLBL_INTR_EN）  GUSBCFG.FORCEHOST = 1  HCFG = 0  GRSTCTL.CSFTRST：dwc2_init 软复位',
        'GINTMSK = 0x02000000（只开 HCHINT：没有 SOF、端口中断，根口靠轮询 HPRT0）  GINTSTS.HCHINT = bit 25',
        'HAINT / HAINTMSK：bit n = 通道 n；dwc2_irq 清掉已完成的位，下次布防再置；HFNUM：帧号 + 微帧号（split 计时）',
        'HPRT0 = 0x0000100f（PWR | ENCHNG | ENA | CONNDET | CONNSTS，速度位 00 = 高速），日志 P4'],
        14, gap=21)
    cols = [(DX + 24, 'ch'), (DX + 70, '用途'), (DX + 300, 'HCCHAR'), (DX + 490, 'HCSPLT'),
            (DX + 650, 'HCTSIZ'), (DX + 790, 'HCINTMSK'), (DX + 930, '谁用、什么情况')]
    hy = gy + 156
    for x, t in cols:
        s.text(x, hy, t, 15, GREY, weight='600')
    RH = 50
    rows_y = {c[0]: hy + 12 + i * RH for i, c in enumerate(CHANNELS)}
    for ch, use, cc, sp, ts, im, wait, mem, col in CHANNELS:
        y = rows_y[ch]
        hot = ch in HOT
        s.rect(DX + 20, y, DW - 40, RH - 6, {0: BLUE_L, 6: PURP_L, 7: RED_L}.get(ch, '#ffffff'),
               col if hot else '#ccc', rx=5, sw=1.6 if hot else 1)
        s.rect(DX + 26, y + 7, 36, 30, '#ffffff', col if hot else '#999', rx=5, sw=1.6)
        s.text(DX + 44, y + 28, f'ch{ch}', 15, col if hot else GREY, weight='600', anchor='middle', mono=True)
        s.text(cols[1][0], y + 19, use, 14, col if hot else GREY, weight='600' if hot else None)
        s.text(cols[1][0], y + 38, wait, 12, GREY)
        star = '' if ch in (0, 6) else '*'
        for k, (v, dec) in enumerate([(cc, d_hcchar(cc)), (sp, d_hcsplt(sp)), (ts, d_hctsiz(ts)),
                                      (im, d_hcint(im) if im is not None else '')]):
            x = cols[2 + k][0]
            if v is None:
                s.text(x, y + 19, '按设备', 13, GREY)
                continue
            vs = hx(v) + (star if k < 3 and v != 0 else '')
            s.text(x, y + 19, vs, 13, col if hot else GREY, mono=True)
            s.text(x, y + 38, dec[:28], 11, GREY)
        s.text(cols[6][0], y + 19, {0: '枚举、Hub 口请求', 6: '键盘 [0]、鼠标 [1] 轮流',
                                    7: '插拔：状态端点 1 字节位图'}.get(ch, '本次插拔未用'), 13,
               col if hot else GREY)
        s.text(cols[6][0], y + 38, {0: '插拔时 hub kworker 用它',
                                    6: '同一时刻只有一个在通道上',
                                    7: '没变化回 NAK（HCINT 0x12）'}.get(ch, ''), 12, GREY)
    tail = rows_y[7] + RH + 6
    s.text(DX + 24, tail + 18, '▲ 通道是片内硬件，个数由 GHWCFG2 固定为 8；本内核给每个通道固定用途（Linux dwc2 则从 free_hc_list 按需借用）',
           14, TEAL, weight='600')
    s.text(DX + 24, tail + 40, 'CPU 依次写 HCINT/HCINTMSK/HCSPLT/HCDMA/HCTSIZ、HAINTMSK，最后写 HCCHAR.CHENA；通道停下置 HCINT.CHHLTD → HAINT → GINTSTS.HCHINT → IRQ 9',
           13, GREY)

    # ---- memory column aligned with the channel rows
    s.rect(MX, M0, MW, BH, ORANGE_L, ORANGE, rx=10, sw=2)
    s.text(MX + 18, M0 + 34, '内存 DDR：每个通道对应的软件队列', 19, ORANGE, weight='600')
    s.text(MX + 18, M0 + 60, '通道从不读这些结构：CPU 挑出一项，再写通道寄存器', 13, GREY)
    s.lines(MX + 18, M0 + 92, ['DMA 缓冲用总线别名 0xC000_0000 | 物理地址（HCDMA）',
                               'dc cvac / ivac 维护 cache；栈上缓冲改走 ctrl_bounce',
                               'delayed_head：全局定时链表，cpu0 每 10 ms 推进'], 13, gap=21)
    for ch, use, cc, sp, ts, im, wait, mem, col in CHANNELS:
        y = rows_y[ch]
        hot = ch in HOT
        s.rect(MX + 14, y, MW - 28, RH - 6, '#ffffff', col if hot else '#ccc', rx=5, sw=1.4 if hot else 1)
        s.text(MX + 26, y + 19, mem[0], 13, col if hot else GREY)
        s.text(MX + 26, y + 38, mem[1], 12, GREY)
        s.path([(DX + DW + 2, y + RH / 2 - 3), (MX + 12, y + RH / 2 - 3)], col if hot else '#aaa', sw=1.6,
               dash='4 3')

    # ---- bottom: hub, devices, person, notes
    by = M0 + BH + 40
    s.rect(DX, by, 1180, 330, PURP_L, PURP, rx=10, sw=2)
    s.text(DX + 18, by + 32, 'LAN7515 根 Hub：addr 1，高速，4 口；状态端点 EP1 IN，mps 1，bInterval 12（2048 微帧 ≈ 256 ms → 26 tick）',
           17, PURP, weight='600')
    ports = [('口 1', '嵌套 Hub addr 2（高速）', '其口 1：LAN7800 addr 8', '只在枚举时扫一次，没有监视'),
             ('口 2', '空', '', ''),
             ('口 3', '罗技接收器 46d:c534', '全速 addr 4，经 TT split', '接口 0 键盘、接口 1 鼠标'),
             ('口 4', '空', '', '')]
    for i, (p, a, b, c) in enumerate(ports):
        x = DX + 20 + i * 288
        hot = i == 2
        s.rect(x, by + 52, 272, 150, '#ffffff', RED if hot else '#bbb', rx=8, sw=2 if hot else 1)
        s.text(x + 14, by + 78, p, 16, RED if hot else GREY, weight='600')
        s.lines(x + 14, by + 106, [a, b, c], 13, gap=22)
    s.lines(DX + 20, by + 238, [
        '状态端点每次回 1 字节位图：bit n = 口 n 有变化（bit 0 = Hub 自己）；插入口 3 → 0x08',
        'GET_STATUS(口 3)：01 01 01 00 = 连接 + C_CONNECTION；复位后 0x0103 = 使能、全速',
        '低速 / 全速设备挂在高速 Hub 下：主机发 SSPLIT / CSPLIT，由 Hub 的 TT 在全速线上代办'], 14, gap=24)
    s.box(MX, by, MW, 330, '人', GREY, GREY_L, [
        '插入 / 拔出接收器（口 3）',
        '插入：P1 change=8 connected=2->a',
        '拔出：U1 change=8 connected=a->2',
        '两次都整棵树重建：LAN7800 也被',
        '  重新枚举，网络会断',
        '拔出后只剩 ch7 布防，ch6 空闲'], size=15)
    s.box(30, M0 + 360, 500, by + 330 - (M0 + 360), '插拔流程里的规则与问题', GREY, '#ffffff', [
        '检测是事件驱动：只有 ch7 收到位图才处理，',
        '  空闲时不发 GET_STATUS',
        '处理是整树重建：先 HAINTMSK=0、注销子设备、',
        '  停 8 个通道，再 dwc2_init() 从根口重来；',
        '  Linux 只对变化的口 hub_port_connect()',
        '只监视第一级 Hub；嵌套 Hub 的口插拔看不到',
        '枚举全在 hub kworker 里同步做（ch0 忙等），',
        '  这期间新的 hub 事件不会被处理',
        'usb_lock 管 interrupt_rx[]、hub_interrupt_rx、',
        '  通道布防；IRQ 与 kworker 都拿，关本 CPU 中断',
        '问题（见 locking-review.md）：',
        '  P0-1 dwc2_irq 改 HAINTMSK 没拿锁',
        '  P0-2 delayed_head 与 mod_delayed_work 竞争',
        '  P0-3 control() 没串行化（ch0 共用）',
        '  P0-5 IRQ 里忙等 HFNUM 最多 500 µs'], size=15)

    # ---- numbered insertion flow
    p3c = DX + 20 + 2 * 288 + 136
    s.path([(MX, by + 216), (p3c, by + 216), (p3c, by + 205)], ORANGE, sw=2.6)
    s.text(MX - 20, by + 240, '① 插入', 16, ORANGE, weight='600', anchor='end')
    s.path([(DX + 1060, by), (DX + 1060, M0 + BH + 2)], RED, sw=2.6)
    s.text(DX + 1048, by - 14, '② ch7 IN 收到 0x08 → HCINT7 = XFERCOMPL | CHHLTD', 15, RED, weight='600',
           anchor='end')
    s.path([(DX, M0 + 170), (532, M0 + 170)], RED, sw=2.6)
    s.text(545, M0 + 160, '③', 16, RED, weight='600', anchor='middle')
    s.path([(120, M0 + 20), (120, 352)], RED, sw=2.6)
    s.text(132, M0 - 14, '④ queue_work(dwc2_hub_wq)', 15, RED, weight='600')
    s.path([(600, 350), (600, M0 - 2)], BLUE, sw=2.6)
    s.text(612, M0 - 14, '⑤–⑨ hub kworker 同步：ch0 GET_STATUS → 拆旧拓扑 → dwc2_init → ch0 枚举 → probe 布防 ch6 → start_hub_monitor 布防 ch7',
           15, BLUE, weight='600')
    queue_and_thread_columns(s, rows_y, RH, MX, MW)
    return s.render()

# --------------------------------------------------------------------------- click-to-step player
STEP_JS = r"""
(function(){
  var g=[].slice.call(document.querySelectorAll('g.stp')), i=0;
  function show(n){
    i=Math.max(0,Math.min(g.length-1,n));
    g.forEach(function(e,k){e.setAttribute('display',k===i?'inline':'none');});
    var c=g[i].classList; if(c){c.remove('play'); void g[i].getBoundingClientRect(); c.add('play');}
  }
  function on(id,f){var e=document.getElementById(id); if(e) e.addEventListener('click',f);}
  on('st-next',function(){show(i+1);});
  on('st-prev',function(){show(i-1);});
  on('st-home',function(){show(0);});
  [].slice.call(document.querySelectorAll('rect.st-dot')).forEach(function(e){
    e.addEventListener('click',function(){show(+e.getAttribute('data-i'));});
  });
  document.addEventListener('keydown',function(ev){
    if(ev.key==='ArrowRight'||ev.key===' '||ev.key==='PageDown'){show(i+1);ev.preventDefault();}
    else if(ev.key==='ArrowLeft'||ev.key==='PageUp'){show(i-1);ev.preventDefault();}
    else if(ev.key==='Home'){show(0);}
  });
  show(0);
})();
"""


SEQ_CSS = ('<style>.play .seq{animation:seqin .45s ease-out both;animation-delay:calc(var(--k) * .75s)}'
           '@keyframes seqin{from{opacity:0}to{opacity:1}}</style>')


def seq_group(k, body):
    """one numbered thing inside a step; fades in after k earlier ones when the step is shown (script only)"""
    return f'<g class="seq" style="--k:{k}">' + '\n'.join(body) + '</g>'


def badge(o, x, y, n, c):
    o.add(f'<circle cx="{x}" cy="{y}" r="11" fill="#ffffff" stroke="{c}" stroke-width="2.2"/>')
    o.text(x, y + 4.5, str(n), 12, c, weight='600', anchor='middle')


def step_group(i, n, body):
    """one step's overlay; only step 0 is visible without script (e.g. inside a Markdown <img>)"""
    return (f'<g class="stp" data-i="{i}" display="{"inline" if i == 0 else "none"}">\n'
            + '\n'.join(body) + f'\n<text x="350" y="62" font-size="15" font-weight="600" fill="{YEL}">第 {i + 1} / {n} 步</text>\n</g>')


def stepper_controls(W, n, dot_dx=0, dot_pitch=44, dot_w=36):
    """buttons (reset / prev / next), clickable step dots, keyboard ← → / space, and the script"""
    out = []
    for i in range(n):
        out.append(f'<rect class="st-dot" data-i="{i}" x="{W / 2 - n * dot_pitch / 2 + i * dot_pitch + dot_dx}" y="48" '
                   f'width="{dot_w}" height="22" '
                   f'fill="#000" fill-opacity="0" style="cursor:pointer"/>')
    x = 20
    for bid, label, w in [('st-home', '⟲ 重来', 92), ('st-prev', '◀ 上一步', 112), ('st-next', '下一步 ▶', 112)]:
        out.append(f'<g id="{bid}" style="cursor:pointer"><rect x="{x}" y="40" width="{w - 10}" height="32" rx="7" '
                   f'fill="{"#b8860b" if bid == "st-next" else "#ffffff"}" stroke="#b8860b" stroke-width="1.5"/>'
                   f'<text x="{x + (w - 10) / 2}" y="61" font-size="15" text-anchor="middle" font-weight="600" '
                   f'fill="{"#ffffff" if bid == "st-next" else "#b8860b"}">{label}</text></g>')
        x += w
    out.append(f'<text x="{W - 20}" y="64" font-size="12" fill="{GREY}" text-anchor="end">'
               '浏览器里直接打开本 SVG：点按钮或圆点，或按 → / 空格 / ←</text>')
    out.append('<script type="text/javascript"><![CDATA[' + STEP_JS + ']]></script>')
    return out


# --------------------------------------------------------------------------- animation

IDLE_CH = {
    7: dict(hcchar=CH7_HCCHAR, hcsplt=0, hctsiz=CH7_HCTSIZ, hcint=0x12, mask=MASK_STD, st='armed',
            note='NAK：Hub 没有变化'),
}
BLANK = dict(hcchar=None, hcsplt=None, hctsiz=None, hcint=None, mask=None, st='idle', note='')


def ch(**kw):
    d = dict(BLANK)
    d.update(kw)
    return d


STEPS = [
    dict(t='0 空闲：ch7 每 ~260 ms 问一次 Hub 状态端点',
         d=['ch7 布防后 Hub 回 NAK（HCINT7 = 0x12）→ IRQ 9 → hub_urb_work 看到 NAK → HAINTMSK 去掉 bit 7、',
            'retry_work 定时 26 tick → 重新布防。其余通道都空闲：插入前口 3 是空的，LAN7800 没有驱动。'],
         ctx=dict(irq='NAK 也进 IRQ：屏蔽 bit 7、排工单', hub='hub_urb_work：NAK → 定时重布防',
                  sys='空闲', dly='dwc2_hub_retry_work（26 tick）'),
         g=dict(GINTMSK=0x02000000, HAINTMSK=0x80, HAINT=0x00, HPRT0=0x100f),
         ch={7: ch(hcchar=CH7_HCCHAR, hcsplt=0, hctsiz=CH7_HCTSIZ, hcint=0x12, mask=MASK_STD, st='armed',
                   note='NAK：没有变化')},
         mem={7: ['hub_interrupt_rx.active = 1，urb = dwc2_hub_urb', 'dwc2_hub_status[0] = 0x00'],
              6: ['interrupt_rx[0..3] 全空', 'rotate = 0，inflight = -1']},
         hub={2: '空', 0: '嵌套 Hub → LAN7800'}, hot=['hub', 'dly'], src='U22–U23：first IRQ hcint=12'),
    dict(t='1 插入接收器：Hub 口 3 连接，状态端点这一轮有数据',
         d=['Hub 在下一次轮询时回 DATA（1 字节 0x08 = 口 3 变化），通道 7 把它 DMA 进 dwc2_hub_status，',
            '置 HCINT7 = XFERCOMPL | CHHLTD，经 HAINT bit 7 → GINTSTS.HCHINT → IRQ 9。'],
         ctx=dict(irq='—', hub='睡眠', sys='空闲', dly='dwc2_hub_retry_work（看门狗）'),
         g=dict(GINTMSK=0x02000000, HAINTMSK=0x80, HAINT=0x80, HPRT0=0x100f),
         ch={7: ch(hcchar=CH7_HCCHAR & ~(1 << 31), hcsplt=0, hctsiz=None, hcint=0x03, mask=MASK_STD,
                   st='done', note='DATA 1 字节 → 已停，等 CPU')},
         mem={7: ['dwc2_hub_status[0] = 0x08（DMA 写入）', 'URB 仍归 HCD（SUBMITTED）'],
              6: ['interrupt_rx[0..3] 全空', '']},
         hub={2: '接收器插入：连接 + C_CONNECTION', 0: '嵌套 Hub → LAN7800'}, hot=[],
         src='QEMU 日志：ch7 hcint=3；P1 change=8'),
    dict(t='2 IRQ 9：dwc2_irq 屏蔽通道 7、排工单',
         d=['读 HAINT = 0x80；HAINTMSK &= ~0x80（P0-1：这次读改写没拿锁），dwc2_irq_pending |= 0x80，',
            'queue_work(&dwc2_hub_wq, &hub_interrupt_rx.work)：工单挂到队尾，wakeup(wq) 叫醒 hub kworker。'],
         ctx=dict(irq='HAINTMSK &= ~0x80，pending |= 0x80', hub='队列：hub_interrupt_rx.work',
                  sys='空闲', dly='dwc2_hub_retry_work'),
         g=dict(GINTMSK=0x02000000, HAINTMSK=0x00, HAINT=0x80, HPRT0=0x100f),
         ch={7: ch(hcchar=CH7_HCCHAR & ~(1 << 31), hcsplt=0, hctsiz=None, hcint=0x03, mask=MASK_STD,
                   st='done', note='屏蔽，等 kworker 取结果')},
         mem={7: ['dwc2_irq_pending |= 0x80', 'hub_interrupt_rx.work 进 dwc2_hub_wq'], 6: ['interrupt_rx[0..3] 全空', '']},
         hub={2: '接收器已连接', 0: '嵌套 Hub → LAN7800'}, hot=['irq', 'hub'], link=('irq', 7),
         src='dwc2.c:2056–2068'),
    dict(t='3 hub kworker：dwc2_hub_urb_work 取结果、交还 URB',
         d=['dwc2_hub_interrupt_complete 读 HCINT7、HCTSIZ7 → 收到 1 字节，翻转 DATA0/1，active = 0，取消看门狗；',
            'usb_hcd_giveback_urb → dwc2_hub_urb_complete：changes = 0x08 ≠ 0 → queue_work(dwc2_hub_event_work)。'],
         ctx=dict(irq='—', hub='运行 hub_urb_work → 排 hub_event_work', sys='空闲', dly='（看门狗已取消）'),
         g=dict(GINTMSK=0x02000000, HAINTMSK=0x00, HAINT=0x00, HPRT0=0x100f),
         ch={7: ch(hcchar=None, hcsplt=0, hctsiz=None, hcint=0x00, mask=MASK_STD, st='idle', note='已读走结果，空闲')},
         mem={7: ['hub_interrupt_rx.active = 0；URB 交还（IDLE）', 'changes = 0x08 → hub_event_work 入队'],
              6: ['interrupt_rx[0..3] 全空', '']},
         hub={2: '接收器已连接', 0: '嵌套 Hub → LAN7800'}, hot=['hub'], link=('hub', 7),
         src='dwc2.c:1238–1283、1730–1753'),
    dict(t='4 hub_event_worker：ch0 问口 3 的状态，连接位图变了',
         d=['只问位图里点名的口：GET_STATUS(口 3) 经通道 0 同步完成 → 01 01 01 00（连接 + C_CONNECTION），',
            'CLEAR_FEATURE(C_PORT_CONNECTION)。连接位图 0x2 → 0xa，打印 “hub IRQ change=8 connected=2->a; reprobe”。'],
         ctx=dict(irq='—', hub='运行 hub_event_worker（ch0 忙等）', sys='空闲', dly='—'),
         g=dict(GINTMSK=0x02000000, HAINTMSK=0x00, HAINT=0x00, HPRT0=0x100f),
         ch={0: ch(hcchar=CH0_HUB_IN, hcsplt=0, hctsiz=(2 << 29) | (1 << 19) | 4, hcint=0x23, mask=0,
                   st='busy', note='GET_STATUS 数据阶段，CPU 原地等'),
             7: ch(hcint=0, mask=MASK_STD, st='idle', note='空闲')},
         mem={0: ['ctrl_buf ← 01 01 01 00', 'setup_buf = a3 00 00 00 03 00 04 00'],
              7: ['dwc2_hub_bitmap 0x2 → 0xa', 'hub_interrupt_rx.active = 0'],
              6: ['interrupt_rx[0..3] 全空', '']},
         hub={2: 'status 0101：连接 + C_CONNECTION', 0: '嵌套 Hub → LAN7800'}, hot=['hub'], link=('hub', 0),
         src='P1；dwc2.c:1812–1858'),
    dict(t='5 拆旧拓扑：关 HAINTMSK、清请求表、停 8 个通道',
         d=['dwc2_hub_monitoring = 0，cancel_delayed_work_sync(retry)；持 usb_lock：HAINTMSK = 0，interrupt_rx[] 和',
            'hub_interrupt_rx 清空；注销 HID 子设备（usbkbd_remove → usb_kill_urb）、usbnet_detach；8 个通道 CHDIS、HCINTMSK = 0、HCINT 写 0x3fff。'],
         ctx=dict(irq='（HAINTMSK = 0，不再有通道中断）', hub='拆旧拓扑', sys='空闲', dly='—'),
         g=dict(GINTMSK=0x02000000, HAINTMSK=0x00, HAINT=0x00, HPRT0=0x100f),
         ch={n: ch(hcchar=0, hcsplt=None, hctsiz=None, hcint=0x3fff, mask=0, st='reset', note='halt_channel：CHDIS')
             for n in range(8)},
         mem={7: ['hub_interrupt_rx.active = 0', 'dwc2_hub_monitoring = 0'],
              6: ['interrupt_rx[i]：pending = inflight = 0', 'interrupt_rx_inflight = -1'],
              4: ['async_rx[]：dwc2_init 里清空', '']},
         hub={2: '接收器已连接', 0: '嵌套 Hub → LAN7800'}, hot=['hub'],
         src='dwc2.c:1860–1897'),
    dict(t='6 dwc2_init：固件上电、核心软复位、根口复位',
         d=['mailbox 打开 USB HCD 电源 → GRSTCTL.CSFTRST → GUSBCFG.FORCEHOST → GINTMSK = HCHINT → GAHBCFG = 0x21；',
            'HPRT0：PWR → 等 CONNSTS → RST 50 ms → 放开 → ENA，读回 0x100f（高速）。这一切仍在 hub kworker 里同步做。'],
         ctx=dict(irq='—', hub='dwc2_init()（同步）', sys='空闲', dly='—'),
         g=dict(GINTMSK=0x02000000, HAINTMSK=0x00, HAINT=0x00, HPRT0=0x100f),
         ch={},
         mem={7: ['dwc2_hub_ports = 0，bitmap = 0', '（重新枚举后再填）'],
              6: ['interrupt_rx[0..3] 全空', '']},
         hub={2: '接收器已连接', 0: '嵌套 Hub → LAN7800'}, hot=['hub'],
         src='P2–P4；dwc2.c:2218–2290'),
    dict(t='7 ch0 枚举：根 Hub（addr 1）→ 嵌套 Hub、LAN7800 → 复位口 3',
         d=['高速直连不用 split：GET_DESCRIPTOR、SET_ADDRESS 1、SET_CONFIG、Hub 描述符、PORT_POWER；口 1 嵌套 Hub 与',
            'LAN7800 照旧重建；口 3：SET_FEATURE(PORT_RESET) → status 0x0103 全速，usb_route[0] = {hub 1, 口 3}。'],
         ctx=dict(irq='—', hub='dwc2_init：枚举 Hub', sys='空闲', dly='—'),
         g=dict(GINTMSK=0x02000000, HAINTMSK=0x00, HAINT=0x00, HPRT0=0x100f),
         ch={0: ch(hcchar=CH0_HUB_IN, hcsplt=0, hctsiz=(2 << 29) | (1 << 19) | 4, hcint=0x23, mask=0,
                   st='busy', note='对 Hub 的控制请求，忙等')},
         mem={0: ['ctrl_buf ← 设备 / 配置 / Hub 描述符', 'usb_route[0] = {hub 1, 口 3, 全速}'],
              6: ['interrupt_rx[0..3] 全空', '']},
         hub={2: '复位后 0x0103：使能，全速', 0: '嵌套 Hub addr 2 → LAN7800 addr 8'}, hot=['hub'], link=('hub', 0),
         src='P5–P19'),
    dict(t='8 ch0 split 枚举接收器：SET_ADDRESS 4、读描述符、SET_CONFIG',
         d=['全速设备在高速 Hub 下：HCSPLT0 = 0x8000c083（SpltEna、XactPos=ALL、Hub 1、口 3）。TT 对 SSPLIT 回 ACK',
            '（HCINT0 = 0x22），CSPLIT 带回数据（0x23 / 0x21）。CPU 一直原地读 HCINT0，NAK 时 udelay(100) 再发。'],
         ctx=dict(irq='—', hub='dwc2_init：split 枚举', sys='空闲', dly='—'),
         g=dict(GINTMSK=0x02000000, HAINTMSK=0x00, HAINT=0x00, HPRT0=0x100f),
         ch={0: ch(hcchar=0x01008008, hcsplt=0x8000c083, hctsiz=0x40080008, hcint=0x22, mask=0,
                   st='busy', note='SSPLIT ACK → CSPLIT complete')},
         mem={0: ['ctrl_buf ← 46d:c534 设备 / 配置描述符', 'usb_route[4] = {hub 1, 口 3, 全速}'],
              6: ['interrupt_rx[0..3] 全空', '']},
         hub={2: '接收器 addr 4（TT 代办 split）', 0: '嵌套 Hub addr 2 → LAN7800 addr 8'}, hot=['hub'],
         link=('hub', 0), src='P20–P88'),
    dict(t='9 probe：键盘、鼠标接口挂进 interrupt_rx，ch6 布防',
         d=['dwc2_publish_hid 每个 boot 接口发布一个 usb_device → usbkbd_probe（同一个 hub kworker）→ usb_submit_urb →',
            'interrupt_rx[0]，轮转调度占 ch6；鼠标接口 request_module(usbmouse.ko) → interrupt_rx[1]，排队轮流用 ch6。'],
         ctx=dict(irq='ch6：ACK → CSPLIT，NAK → 排工单', hub='usbkbd_probe、加载 usbmouse.ko',
                  sys='dwc2_interrupt_urb_work', dly='interrupt_rx[i].retry_work'),
         g=dict(GINTMSK=0x02000000, HAINTMSK=0x40, HAINT=0x00, HPRT0=0x100f),
         ch={6: ch(hcchar=0x810c8808, hcsplt=0x8000c083, hctsiz=0x00080008, hcint=None, mask=MASK_SPLIT,
                   st='armed', note='SSPLIT 轮询键盘 EP1'),
             0: ch(hcchar=0x01000008, hcsplt=0x8000c083, hctsiz=0x60080008, hcint=0x22, mask=0, st='busy',
                   note='SET_PROTOCOL / SET_IDLE')},
         mem={6: ['interrupt_rx[0]：键盘 URB，inflight', 'interrupt_rx[1]：鼠标 URB，pending'],
              0: ['SET_IDLE 被鼠标 STALL（intr=0xa），无害', '']},
         hub={2: '接收器 addr 4：键盘 + 鼠标接口', 0: '嵌套 Hub addr 2 → LAN7800 addr 8'},
         hot=['hub', 'irq', 'sys', 'dly'], link=('sys', 6), src='P89–P104'),
    dict(t='10 start_hub_monitor：ch7 重新布防，回到空闲',
         d=['重填 dwc2_hub_urb，mod_delayed_work(dwc2_hub_retry_work, 26 tick)；到期 retry_work → usb_submit_urb →',
            'dwc2_submit_hub_urb → ch7 布防，HAINTMSK |= 0x80。第一次中断 hcint=12（NAK）：新一代监视开始。'],
         ctx=dict(irq='ch6、ch7 的 NAK', hub='retry_work → 布防 ch7', sys='dwc2_interrupt_urb_work',
                  dly='dwc2_hub_retry_work'),
         g=dict(GINTMSK=0x02000000, HAINTMSK=0xc0, HAINT=0x00, HPRT0=0x100f),
         ch={6: ch(hcchar=0x810c8808, hcsplt=0x8000c083, hctsiz=0x00080008, hcint=None, mask=MASK_SPLIT,
                   st='armed', note='键盘 / 鼠标轮流'),
             7: ch(hcchar=CH7_HCCHAR, hcsplt=0, hctsiz=CH7_HCTSIZ, hcint=0x12, mask=MASK_STD, st='armed',
                   note='first IRQ hcint=12：NAK')},
         mem={7: ['hub_interrupt_rx.active = 1，status[0] = 0', 'dwc2_hub_monitoring = 1'],
              6: ['interrupt_rx[0]：键盘，interrupt_rx[1]：鼠标', 'rotate 轮转，同一时刻一个 inflight']},
         hub={2: '接收器 addr 4 工作中', 0: '嵌套 Hub addr 2 → LAN7800 addr 8'}, hot=['hub', 'dly', 'sys'],
         link=('dly', 7), src='P95、P105–P106'),
    dict(t='11 拔出：同样走 1–6，口 3 为空，只剩 ch7 布防',
         d=['ch7 再收到 0x08 → connected=a->2 → 注销键盘（event0 disconnected）、停通道、dwc2_init 整树重建；',
            '口 3 status=0100，“no supported USB child”，interrupt_rx[] 保持为空，ch6 不再布防，HAINTMSK 只有 bit 7。'],
         ctx=dict(irq='只有 ch7 的 NAK', hub='整树重建后重新布防 ch7', sys='空闲', dly='dwc2_hub_retry_work'),
         g=dict(GINTMSK=0x02000000, HAINTMSK=0x80, HAINT=0x00, HPRT0=0x100f),
         ch={7: ch(hcchar=CH7_HCCHAR, hcsplt=0, hctsiz=CH7_HCTSIZ, hcint=0x12, mask=MASK_STD, st='armed',
                   note='U23 first IRQ hcint=12')},
         mem={7: ['hub_interrupt_rx.active = 1', 'dwc2_hub_bitmap = 0x2'],
              6: ['interrupt_rx[0..3] 全空', 'usbkbd_remove → usb_kill_urb']},
         hub={2: '空：status 0100', 0: '嵌套 Hub addr 2 → LAN7800 addr 8'}, hot=['hub'], src='U1–U23'),
]

ST_COL = {'armed': (GREEN, GREEN_L, '布防中'), 'done': (RED, RED_L, '已停'), 'busy': (BLUE, BLUE_L, 'CPU 忙等'),
          'reset': (ORANGE, ORANGE_L, '复位'), 'idle': (GREY, '#ffffff', '空闲')}


def anim_figure():
    W, H = 1760, 1120
    N = len(STEPS)
    s = Svg(W, H)
    s.text(20, 30, 'DWC2 热插拔逐步动画：通道寄存器 → 内存队列 → 处理它的内核线程', 22, INK, weight='600')
    # step dots
    for i in range(N):
        s.rect(W / 2 - N * 22 + i * 44, 52, 36, 14, '#e5e5e5', '#bbb', rx=7, sw=1)
    # caption frame
    s.rect(20, 76, W - 40, 96, '#fffdf5', YEL, rx=8, sw=1.6)
    # contexts column
    CTX = [('irq', 'cpu0 硬中断 dwc2_irq', RED, RED_L), ('hub', 'dwc2_hub_wq kworker', RED, RED_L),
           ('sys', 'system_wq / dwc2_periodic_wq', PURP, PURP_L), ('dly', '定时链表 delayed_head（cpu0 tick）', ORANGE, ORANGE_L)]
    # columns: DWC2 registers | memory queues | kernel threads that work those queues
    DX, DW = 20, 860
    MX, MW = 900, 430
    CX, CW = 1360, 380
    s.text(CX, 216, '内核线程（谁在处理这些队列）', 18, RED, weight='600')
    ctx_y = {}
    for i, (k, title, c, l) in enumerate(CTX):
        y = 236 + i * 150
        ctx_y[k] = y
        s.rect(CX, y, CW, 130, '#ffffff', c, rx=8, sw=1.6)
        s.text(CX + 16, y + 28, title, 16, c, weight='600')
    s.rect(DX, 190, DW, 800, '#fafafa', '#444', rx=10, sw=2)
    s.text(DX + 16, 216, 'DWC2 寄存器', 18, INK, weight='600')
    s.rect(MX, 190, MW, 800, ORANGE_L, ORANGE, rx=10, sw=2)
    s.text(MX + 16, 216, '内存：这个通道的队列 / 记录', 18, ORANGE, weight='600')
    s.lines(MX + 16, 244, ['通道从不读这些结构：CPU 挑出一项，再写寄存器',
                           '白底 = 这一步改了它；米色 = 没碰（灰字是它的名字）'], 13, gap=22, fill=GREY)
    # global registers row labels
    G = ['GINTMSK', 'HAINTMSK', 'HAINT', 'HPRT0']
    for i, gname in enumerate(G):
        x = DX + 16 + i * 210
        s.rect(x, 230, 200, 56, '#ffffff', '#bbb', rx=5, sw=1)
        s.text(x + 10, 250, gname, 13, ORANGE, weight='600', mono=True)
    # channel rows
    RY0, RH = 306, 84
    cols = [(DX + 70, 'HCCHAR'), (DX + 250, 'HCSPLT'), (DX + 410, 'HCTSIZ'), (DX + 560, 'HCINT'),
            (DX + 700, 'HCINTMSK')]
    for x, t in cols:
        s.text(x, RY0 - 4, t, 13, GREY, weight='600', mono=True)
    row_y = {n: RY0 + 6 + n * RH for n in range(8)}
    # hub strip
    HY = 1010
    s.rect(20, HY, W - 40, 92, PURP_L, PURP, rx=8, sw=1.6)
    s.text(36, HY + 26, 'LAN7515 根 Hub（addr 1）', 15, PURP, weight='600')
    for i, p in enumerate(['口 1', '口 2', '口 3', '口 4']):
        s.rect(260 + i * 370, HY + 12, 350, 68, '#ffffff', '#bbb', rx=6, sw=1)
        s.text(272 + i * 370, HY + 34, p, 14, PURP, weight='600')

    base_frames = s.o
    s.o = []

    # ---- per-step overlays (discrete SMIL timeline)
    def overlay(i, st):
        o = Svg(W, H)
        # active dot
        o.rect(W / 2 - N * 22 + i * 44, 52, 36, 14, YEL, YEL, rx=7, sw=1)
        o.text(40, 108, st['t'], 21, INK, weight='600')
        o.text(40, 136, st['d'][0], 15, GREY)
        o.text(40, 160, st['d'][1], 15, GREY)
        o.text(W - 40, 108, st.get('src', ''), 13, ORANGE, anchor='end', mono=True)
        # contexts
        for k, title, c, l in CTX:
            y = ctx_y[k]
            hot = k in st.get('hot', [])
            if hot:
                o.rect(CX, y, CW, 130, l, c, rx=8, sw=3)
                o.text(CX + 16, y + 28, title, 16, c, weight='600')
            txt = st['ctx'].get(k, '')
            o.lines(CX + 16, y + 62, wrap(txt, 23)[:3], 15, gap=24, fill=INK if hot else GREY)
        # globals
        for gi, gname in enumerate(G):
            x = DX + 16 + gi * 210
            v = st['g'][gname]
            o.text(x + 10, 276, f'0x{v:08x}' if gname not in ('HAINTMSK', 'HAINT') else f'0x{v:02x}',
                   16, INK, mono=True)
        # channels
        for n in range(8):
            y = row_y[n]
            c = st['ch'].get(n, BLANK)
            col, light, label = ST_COL[c['st']]
            o.rect(DX + 16, y, DW - 32, RH - 8, light, col, rx=6, sw=2 if c['st'] != 'idle' else 1)
            o.text(DX + 30, y + 26, f'ch{n}', 16, col, weight='600', mono=True)
            o.text(DX + 30, y + 66, label, 12, col)
            vals = [c['hcchar'], c['hcsplt'], c['hctsiz'], c['hcint'], c['mask']]
            decs = [d_hcchar(c['hcchar']), d_hcsplt(c['hcsplt']), d_hctsiz(c['hctsiz']),
                    d_hcint(c['hcint']), '']
            for k, (x, _) in enumerate(cols):
                v = vals[k]
                if v is None:
                    o.text(x, y + 26, '—', 14, '#aaa', mono=True)
                    continue
                o.text(x, y + 26, f'0x{v:08x}' if k < 3 else f'0x{v:x}', 14, INK, mono=True)
                dec = decs[k]
                if dec:
                    o.text(x, y + 46, dec[:27], 11, GREY)
            if c['note']:
                o.text(DX + DW - 30, y + 70, c['note'], 12, col, anchor='end')
            # memory row
            mem = st['mem'].get(n)
            o.rect(MX + 12, y, MW - 24, RH - 8, '#ffffff' if mem else '#fbf6ee', col if mem else '#ddd',
                   rx=6, sw=1.6 if mem else 1)
            o.text(MX + 24, y + 22, f'ch{n}', 12, col if mem else '#bbb', weight='600', mono=True)
            if mem:
                o.text(MX + 24, y + 44, mem[0], 13, INK)
                o.text(MX + 24, y + 64, mem[1], 12, GREY)
            else:
                o.text(MX + 64, y + 22, {0: '无队列（同步，调用者自己的缓冲）', 1: 'tx_buf', 2: 'rx_buf / rx_armed',
                                         3: '调用者缓冲', 4: 'async_rx[4]', 5: '调用者缓冲',
                                         6: 'interrupt_rx[4]', 7: 'hub_interrupt_rx'}[n], 12, '#999')
        # hub ports
        for p, txt in st['hub'].items():
            for li, part in enumerate(wrap(txt, 21)[:2]):
                o.text(320 + p * 370, HY + 34 + li * 24, part, 13, RED if p == 2 else INK,
                       weight='600' if p == 2 and li == 0 else None)
        for p in range(4):
            if p not in st['hub']:
                o.text(320 + p * 370, HY + 34, '空', 13, '#999')
        # link arrow from context to channel row
        if st.get('link'):
            k, n = st['link']
            y0 = ctx_y[k] + 65
            y1 = row_y[n] + 38
            colr = {'irq': RED, 'hub': RED, 'sys': PURP, 'dly': ORANGE}[k]
            o.path([(CX, y0), (CX - 15, y0), (CX - 15, y1), (MX + MW - 10, y1)], colr, sw=3)
        s.markers |= o.markers
        return step_group(i, N, o.o)

    overlays = [overlay(i, st) for i, st in enumerate(STEPS)]
    s.o = base_frames + overlays + stepper_controls(W, N)
    # legend
    s.text(20, H - 6, '图例：绿 = 布防中（通道在总线上轮询）　红 = 已停等 CPU 取结果　蓝 = CPU 原地忙等（同步控制传输）　橙 = 复位　灰 = 空闲；'
           '* 值见静态图说明', 13, GREY)
    return s.render()


# --------------------------------------------------------------------------- queue + thread columns (static)
QX, QW = 2370, 440          # memory: struct workqueue / delayed_head
KX, KW = 2840, 330          # kernel threads

# (queue key, title, colour, light, items [(work item, what it does to the host controller)], threads)
WQS = [
    ('dly', 'delayed_head（定时链表，按 expires 排序）', ORANGE, ORANGE_L,
     [('dwc2_hub_retry_work', '+26 tick → dwc2_hub_wq：重新布防 ch7'),
      ('interrupt_rx[0].retry_work', 'NAK 后 +1 tick → dwc2_periodic_wq'),
      ('interrupt_rx[1].retry_work', '鼠标的，同上')],
     ('cpu0 时钟 tick（中断，不是线程）', ['每 10 ms workqueue_timer_tick()', '摘下到期项 → queue_work(target)'], 0)),
    ('hub', 'struct workqueue dwc2_hub_wq', RED, RED_L,
     [('hub_interrupt_rx.work', 'HCINT7 → IRQ 排的；读 HCINT7 / HCTSIZ7'),
      ('dwc2_hub_event_work', '位图非 0 时排；ch0 写 HCCHAR0… 问口状态'),
      ('dwc2_hub_retry_work.work', '写 HCSPLT7 / HCTSIZ7 / HCCHAR7 布防')],
     ('kworker “dwc2_hub_wq” ×1', ['urb_work / event_worker / retry_worker', '插拔 ②–⑨ 都在这个线程里'], 1)),
    ('per', 'struct workqueue dwc2_periodic_wq', ORANGE, ORANGE_L,
     [('interrupt_rx[0].retry_work.work', '写 HCSPLT6 / HCTSIZ6 / HCCHAR6、HAINTMSK')],
     ('kworker “dwc2_periodic_wq” ×1', ['dwc2_interrupt_retry_work：pending=1', '→ schedule_locked → 布防 ch6'], 1)),
    ('sys', 'struct workqueue system_wq', PURP, PURP_L,
     [('interrupt_rx[0].work', 'HCINT6 → IRQ 排的；读清 HCINT6、读 HCTSIZ6')],
     ('kworker “system_wq” ×4', ['dwc2_interrupt_urb_work → rx_complete', '→ giveback → URB 回调'], 4)),
    ('kbd', 'struct workqueue usbkbd_wq / usbmouse_wq', GREEN, GREEN_L,
     [('kbd->rx_work', '读 kbd->report：HCDMA6 DMA 进来的 8 B')],
     ('kworker “usbkbd_wq” ×1', ['usbkbd_rx_work：差分 → consoleintr', '/ evdev → usb_submit_urb'], 1)),
]


def queue_and_thread_columns(s, rows_y, RH, MX, MW):
    top, bot = 100, 1080
    s.rect(QX, top, QW, bot - top, ORANGE_L, ORANGE, rx=10, sw=2)
    s.text(QX + 16, top + 32, '内存：工作队列和定时链表', 19, ORANGE, weight='600')
    s.lines(QX + 16, top + 56, ['struct workqueue{lock, head, tail}：work_struct 单链表，',
                                'queue_work 挂到 tail，kworker 从 head 取一项执行；',
                                '每一项都是因某个寄存器状态排进来、去读写某组寄存器'], 13, gap=19, fill=GREY)
    s.rect(KX, top, KW, bot - top, '#fffdf5', YEL, rx=10, sw=2)
    s.text(KX + 16, top + 32, '内核线程：取一项来处理', 19, YEL, weight='600')
    s.lines(KX + 16, top + 56, ['kworker（workqueue.c:17）：', 'for(;;){ 队空 sleep(wq)；取 head；', '  running=1；work->func(work) }'],
            13, gap=19, fill=GREY)
    y = top + 130
    qbox = {}
    for key, title, c, l, items, (tname, tlines, nworkers) in WQS:
        h = max(46 + len(items) * 56, 118)
        qbox[key] = (y, h)
        s.rect(QX + 12, y, QW - 24, h, '#ffffff', c, rx=8, sw=1.8)
        s.text(QX + 24, y + 24, title, 14, c, weight='600', mono=key != 'dly')
        s.text(QX + QW - 24, y + 24, 'head', 11, GREY, anchor='end', mono=True)
        for i, (name, note) in enumerate(items):
            iy = y + 36 + i * 56
            s.rect(QX + 24, iy, QW - 48, 46, l, c, rx=6, sw=1.2)
            s.text(QX + 34, iy + 18, name, 13, c, weight='600', mono=True)
            s.text(QX + 34, iy + 37, note, 12, INK)
            if i:
                s.path([(QX + 60, iy - 10), (QX + 60, iy - 1)], c, sw=1.4)
                s.text(QX + 68, iy - 2, 'next', 10, GREY, mono=True)
        # matching thread box
        s.rect(KX + 12, y, KW - 24, h, l if nworkers else GREEN_L, c if nworkers else GREEN, rx=8, sw=1.8)
        s.text(KX + 24, y + 24, tname, 14, c if nworkers else GREEN, weight='600')
        s.lines(KX + 24, y + 48, tlines, 12, gap=18)
        for wi in range(nworkers):
            wx = KX + 52 + wi * 70
            s.add(f'<ellipse cx="{wx}" cy="{y + h - 24}" rx="30" ry="15" fill="#ffffff" stroke="{c}" '
                  f'stroke-width="1.4" stroke-dasharray="4 3"/>')
            s.text(wx, y + h - 20, f'#{wi}' if nworkers > 1 else 'sleep', 11, c, anchor='middle', mono=True)
        # thread takes the head item
        s.path([(KX + 12, y + 58), (QX + QW - 20, y + 58)], c if nworkers else GREEN, sw=2.2)
        s.text(KX + 6, y + 52, '取 head' if nworkers else '摘到期项', 11, c if nworkers else GREEN, anchor='end')
        y += h + 12
    # delayed_head expiry feeds the target queues
    dy, dh = qbox['dly']
    py, _ = qbox['per']
    s.path([(QX + 14, dy + dh - 30), (QX + 4, dy + dh - 30), (QX + 4, py + 30), (QX + 10, py + 30)], ORANGE, sw=1.8)
    # channel memory rows -> the queue whose items serve them
    r6 = rows_y[6] + RH / 2 - 3
    r7 = rows_y[7] + RH / 2 - 3
    x0 = MX + MW - 12
    hy, hh = qbox['hub']
    sy, sh = qbox['sys']
    ky, kh = qbox['kbd']
    s.path([(x0, r7 + 6), (QX - 50, r7 + 6), (QX - 50, hy + 60), (QX + 10, hy + 60)], RED, sw=2)
    s.path([(x0, r6 - 8), (QX - 38, r6 - 8), (QX - 38, dy + 100), (QX + 10, dy + 100)], ORANGE, sw=2, dash='6 4')
    s.path([(x0, r6), (QX - 26, r6), (QX - 26, sy + 60), (QX + 10, sy + 60)], PURP, sw=2)
    s.path([(x0, r6 + 8), (QX - 14, r6 + 8), (QX - 14, ky + 60), (QX + 10, ky + 60)], GREEN, sw=2, dash='6 4')

    # keyboard data flow under both columns
    y = bot + 30
    s.rect(QX, y, KX + KW - QX, 1510 - y, '#ffffff', PURP, rx=10, sw=1.6)
    s.text(QX + 18, y + 28, '键盘按一次键（ch6，经 TT split）：哪个线程从哪个队列取哪一项、碰哪些寄存器', 15, PURP, weight='600')
    s.lines(QX + 18, y + 56, [
        'a tick：[0].retry_work 从 delayed_head 摘下 → 挂进 dwc2_periodic_wq',
        'b kworker “dwc2_periodic_wq” 取它 → pending=1 → 写 HCSPLT6 / HCTSIZ6 / HCCHAR6 发 SSPLIT',
        'c 周期 SSPLIT 无握手：DWC2 发完自置 HCINT6=0x22 → IRQ 9；d 快速路径忙等 2 微帧 → 发 CSPLIT（不排工单）',
        'e CSPLIT 带回 8 字节（HCINT6=0x23）→ IRQ：HAINTMSK &= ~0x40，[0].work 挂进 system_wq',
        'f kworker “system_wq” 取 [0].work → 读清 HCINT6、读 HCTSIZ6 → 放开 ch6（HCSPLT6=0）',
        'g 同一线程 giveback → URB 回调 usbkbd_irq_complete → kbd->rx_work 挂进 usbkbd_wq',
        'h kworker “usbkbd_wq” 取 rx_work → 读 report → consoleintr / evdev → usb_submit_urb → 回 b',
        '没按键：CSPLIT 回 NAK（0x12）→ f 里 [0].retry_work 挂回 delayed_head → 回 a'], 13, gap=20)


# --------------------------------------------------------------------------- keyboard animation
KREGS = ['HCCHAR6', 'HCSPLT6', 'HCTSIZ6', 'HCINT6', 'HCINTMSK6', 'HCDMA6']
KMEM = [('r0', 'interrupt_rx[0]：键盘接口的请求'), ('r1', 'interrupt_rx[1]：鼠标接口的请求'),
        ('sch', 'ch6 归属：inflight · rotate · irq_pending'), ('urb', 'kbd->irq_urb（struct urb）'),
        ('rep', 'kbd->report[8]：HCDMA6 指向它'), ('prev', 'kbd->previous[8] → 控制台 / evdev')]
KTH = [('irq', 'cpu0 硬中断 dwc2_irq（IRQ 9）', RED, RED_L, 104),
       ('dly', '时钟 tick → 定时链表 delayed_head', ORANGE, ORANGE_L, 104),
       ('per', 'dwc2_periodic_wq（1 个 kworker）', ORANGE, ORANGE_L, 120),
       ('sys', 'system_wq（4 个 kworker）', PURP, PURP_L, 140),
       ('kbd', 'usbkbd_wq（1 个 kworker）', GREEN, GREEN_L, 120),
       ('out', '读者：控制台 tty / evdev 进程', GREY, GREY_L, 104)]

ARMED_SS = dict(HCCHAR6=0x810c8808, HCSPLT6=0x8000c083, HCTSIZ6=0x00080008, HCINT6=0, HCINTMSK6=0x7ff)
IDLE6 = dict(HCCHAR6=0x010c8808, HCSPLT6=0, HCTSIZ6=None, HCINT6=0, HCINTMSK6=0x7ff)
DLY_ALL = ['hub_retry +26', '[0].retry_work +1', '[1].retry_work']
DLY_NO0 = ['hub_retry', '[1].retry_work']
R0_WAIT = ['pending=0  inflight=0  complete_split=0', 'retry_work 挂在 delayed_head（+1 tick）',
           'NAK 不交还 URB：URB 仍归 HCD']
R1 = ['鼠标：retry_work 也在 delayed_head', '和键盘共用 ch6：键盘 inflight 时只能等', '']
SCH_IDLE = ['interrupt_rx_inflight = -1（ch6 空闲）', 'interrupt_rx_rotate = 0', 'dwc2_irq_pending bit 6 = 0']
SCH_BUSY = ['interrupt_rx_inflight = 0（[0] 占着 ch6）', 'interrupt_rx_rotate = 1', 'dwc2_irq_pending bit 6 = 0']
URB_SUB = ['state = URB_SUBMITTED（归 HCD）', 'complete = usbkbd_irq_complete', 'transfer_buffer = kbd->report']
REP0 = ['00 00 00 00 00 00 00 00', '重提交时 memset 0 + 清 cache', '']
PREV0 = ['previous = 00 00 00 00 00 00 00 00', '读者睡在 read() / poll() 上', '']


def k(**kw):
    d = dict(regs=dict(IDLE6), g=dict(HAINTMSK=0x80, HAINT=0x00, HFNUM='—'), bus=[], seg=None,
             mem=dict(r0=R0_WAIT, r1=R1, sch=SCH_IDLE, urb=URB_SUB, rep=REP0, prev=PREV0), chg=[],
             th={}, arrows=[], src='')
    for key, v in kw.items():
        if key in ('regs', 'g', 'mem'):
            d[key] = dict(d[key])
            d[key].update(v)
        else:
            d[key] = v
    return d


KSTEPS = [
    k(t='0 等 bInterval：ch6 空闲，键盘的 retry_work 挂在定时链表上',
      d=['上一次轮询拿到 NAK（没有新按键）后，rx_complete 放开 ch6，mod_delayed_work(dwc2_periodic_wq, retry_work, 1)：',
         'bInterval 8 ms 向上取整为 1 个 10 ms tick。此刻没有线程在跑，HAINTMSK 只开着 ch7（插拔检测）。'],
      th=dict(dly=dict(q=DLY_ALL, w='cpu0 每 10 ms：work_jiffies++，扫到期项'),
              per=dict(w='SLEEPING  sleep(wq)'), sys=dict(w='4 个都 SLEEPING'), kbd=dict(w='SLEEPING')),
      bus=['ch6 空闲：线上没有键盘的事务', '（Hub 还在回 ch7 的 NAK）'],
      arrows=[('T:dly', 'M:r0', ORANGE)], src='dwc2.c:1453–1468；trace3-idle L4'),
    k(t='1 tick 到期：retry_work 从 delayed_head 摘下，排进 dwc2_periodic_wq',
      d=['workqueue_timer_tick() 持 delayed_lock 摘下到期项，放锁后 queue_work(due->target, &due->work)：',
         '挂到 dwc2_periodic_wq 队尾，wakeup(wq) 让睡在 &dwc2_periodic_wq 上的 kworker 变 RUNNABLE。'],
      th=dict(dly=dict(q=DLY_NO0, w='到期：摘下 [0].retry_work → queue_work', hot=1),
              per=dict(q=['[0].retry_work.work'], w='wakeup(wq)：kworker 被叫醒', hot=1)),
      mem=dict(r0=['pending=0  inflight=0', 'retry_work：delayed_head → periodic 队列', 'URB 仍归 HCD']),
      chg=['r0'], arrows=[('T:dly', 'T:per', ORANGE)], src='workqueue.c:244–266'),
    k(t='2 periodic kworker：pending=1 → 轮转选中 [0] → 写 ch6 发 SSPLIT',
      d=['dwc2_interrupt_retry_work 持 usb_lock：[0].pending=1 → schedule_locked 从 rotate 开始找到 [0]，inflight=1 →',
         'dwc2_interrupt_rx_start：HCINT6=0x3fff、HCINTMSK6=0x7ff、HCSPLT6、HCDMA6、HCTSIZ6、HAINTMSK|=0x40，最后 HCCHAR6.CHENA。'],
      regs=dict(ARMED_SS), g=dict(HAINTMSK=0xc0, HFNUM='issue = n'),
      th=dict(per=dict(w='RUNNING dwc2_interrupt_retry_work', hot=1, run=1), dly=dict(q=DLY_NO0)),
      mem=dict(r0=['pending 1→0  inflight=1  complete_split=0', 'last_issue_frame = HFNUM（n）', 'csplit_retries = 0'],
               sch=['interrupt_rx_inflight = 0', 'interrupt_rx_rotate = 1（下次先看鼠标）', 'dwc2_irq_pending &= ~0x40']),
      chg=['r0', 'sch'], bus=['CHENA 之后由通道自己发：高速 SSPLIT', '（Hub 1 口 3）+ IN 令牌'], seg='hs',
      arrows=[('T:per', 'M:r0', ORANGE), ('M:r0', 'R:HCCHAR6', PURP)], src='dwc2.c:1368、996、932–970；P91'),
    k(t='3 SSPLIT 发完：周期 split 没有握手，DWC2 自己置 ACK | CHHLTD → IRQ 9',
      d=['中断端点的 SSPLIT（ET = 11）在线上只有 SPLIT + IN 两个令牌，Hub 不回握手；DWC2 发完就置 HCINT6 = ACK | CHHLTD = 0x22，经 HAINT bit 6、',
         'GINTSTS.HCHINT 送到 IRQ 9。键盘还没被问到：TT 要在之后的全速帧里替主机去发 IN。'],
      regs=dict(ARMED_SS, HCCHAR6=0x010c8808, HCINT6=0x22), g=dict(HAINTMSK=0xc0, HAINT=0x40, HFNUM='n+1'),
      th=dict(dly=dict(q=DLY_NO0), irq=dict(w='GINTSTS.HCHINT → dwc2_irq 进来', hot=1)),
      mem=dict(sch=SCH_BUSY, r0=['pending=0  inflight=1  complete_split=0', 'last_issue_frame = n', '']),
      bus=['高速：SSPLIT + IN，没有握手', 'TT 记下请求，稍后在全速线上代办'], seg='hs',
      arrows=[('R:HCINT6', 'M:sch', RED)], src='P20（ch0 同样的 0x22）'),
    k(t='4 IRQ 快速路径：等满 2 个微帧，同一个通道改发 CSPLIT',
      d=['dwc2_interrupt_rx_irq_fast 持 usb_lock：ACK 且 complete_split=0 → 置 1、记 ssplit_ack_frame；dwc2_wait_frame_delta 在',
         'yield 循环里读 HFNUM 等到 issue+2（≤500 µs），再调 rx_start 带 COMPSPLT。返回 1：不屏蔽 HAINTMSK、不排工单。'],
      regs=dict(ARMED_SS, HCSPLT6=0x8001c083), g=dict(HAINTMSK=0xc0, HAINT=0x00, HFNUM='n+2 → CSPLIT'),
      th=dict(dly=dict(q=DLY_NO0), irq=dict(w='持 usb_lock 忙等 HFNUM，再写 ch6', hot=1, run=1)),
      mem=dict(sch=SCH_BUSY, r0=['complete_split = 1（下一个是 CSPLIT）', 'ssplit_ack_frame = HFNUM', 'last_issue_frame = n+2']),
      chg=['r0'], bus=['CPU 在中断里等 2 个微帧再发 CSPLIT', '这段时间 TT 在全速线上发 IN'], seg='fs',
      arrows=[('T:irq', 'M:r0', RED), ('M:r0', 'R:HCSPLT6', RED)], src='dwc2.c:1055–1092、2023'),
    k(t='5 按下 E：键盘回 8 字节，CSPLIT 把它带回，DMA 进 kbd->report',
      d=['全速线上 TT 发 IN，键盘回 DATA0：00 00 08 00 00 00 00 00（修饰键 0，键码 0x08 = E）。CSPLIT 从 TT 取回这 8 字节，',
         '通道按 HCDMA6 写进 kbd->report，置 HCINT6 = XFERCOMPL | CHHLTD | ACK = 0x23，HCTSIZ6 剩 0 字节。'],
      regs=dict(ARMED_SS, HCCHAR6=0x010c8808, HCSPLT6=0x8001c083, HCTSIZ6=0x40000000, HCINT6=0x23),
      g=dict(HAINTMSK=0xc0, HAINT=0x40, HFNUM='n+2'),
      th=dict(dly=dict(q=DLY_NO0)),
      mem=dict(sch=SCH_BUSY, r0=['complete_split = 1  inflight = 1', '', ''],
               rep=['00 00 08 00 00 00 00 00 ← DMA 写入', '修饰键 00，键码 0x08 = E', 'CPU cache 里还是旧值：要 dc ivac']),
      chg=['rep'], bus=['全速：TT → 键盘 IN，键盘回 DATA0 8 字节', '高速：CSPLIT IN → TT 交回这 8 字节'], seg='both',
      arrows=[('R:HCDMA6', 'M:rep', GREEN)], src='P22（ch0 CSPLIT 0x23）'),
    k(t='6 IRQ 9：这回是数据，屏蔽 ch6、排工单到 system_wq',
      d=['快速路径只管 SSPLIT 的 ACK 和窗口内的 NYET，这里返回 0。dwc2_irq 接着 HAINTMSK &= ~0x40、dwc2_irq_pending |= 0x40，',
         'schedule_work(&interrupt_rx[0].work)：挂进 system_wq 队尾，wakeup(wq)，4 个 kworker 里先被调度的那个来处理。'],
      regs=dict(ARMED_SS, HCCHAR6=0x010c8808, HCSPLT6=0x8001c083, HCTSIZ6=0x40000000, HCINT6=0x23),
      g=dict(HAINTMSK=0x80, HAINT=0x40, HFNUM='n+3'),
      th=dict(dly=dict(q=DLY_NO0), irq=dict(w='HAINTMSK &= ~0x40；schedule_work', hot=1, run=1),
              sys=dict(q=['interrupt_rx[0].work'], w='wakeup(wq)', hot=1)),
      mem=dict(r0=['complete_split = 1  inflight = 1', '', ''],
               sch=['dwc2_irq_pending |= 0x40', 'interrupt_rx_inflight = 0', 'HAINTMSK bit 6 关掉：只排一次工单'],
               rep=['00 00 08 00 00 00 00 00', '', '']),
      chg=['sch'], arrows=[('T:irq', 'M:sch', RED), ('T:irq', 'T:sys', RED)],
      src='dwc2.c:2052–2061；QEMU trace2 L202'),
    k(t='7 system_wq kworker：rx_complete 读结果、放开 ch6',
      d=['dwc2_interrupt_urb_work → dwc2_interrupt_rx_complete 持 usb_lock：确认 ch6 归 [0] 且 pending bit 6 置着，读清 HCINT6；',
         'HCTSIZ6 剩 0 → 收到 8 字节，dc ivac，toggle 翻成 DATA1；放开 ch6（inflight=-1、HCSPLT6=0），鼠标若 pending 就接手。'],
      regs=dict(HCCHAR6=0x010c8808, HCSPLT6=0, HCTSIZ6=0x40000000, HCINT6=0, HCINTMSK6=0x7ff),
      g=dict(HAINTMSK=0x80, HAINT=0x00, HFNUM='n+?'),
      th=dict(dly=dict(q=DLY_NO0), sys=dict(w='#3 RUNNING dwc2_interrupt_urb_work', hot=1, run=1)),
      mem=dict(r0=['inflight = 0（等驱动重提交）', '下一个 PID = DATA1', 'complete_split 下次被选中时清零'],
               sch=['dwc2_irq_pending bit 6 清零', 'interrupt_rx_inflight = -1', '若 [1] pending：rotate 让鼠标接手 ch6'],
               rep=['dc ivac 后 CPU 读到 00 00 08 …', '', '']),
      chg=['r0', 'sch', 'rep'], arrows=[('T:sys', 'M:sch', PURP)],
      src='dwc2.c:1518、1393–1515；trace2 L203'),
    k(t='8 URB 回调：usb_hcd_giveback_urb 把 URB 交还驱动，调 usbkbd_irq_complete',
      d=['giveback 持 urb->lock：SUBMITTED → IDLE、status=0、actual_length=8、completing=1，取出 complete 指针后放锁再调用。',
         '回调 = usbkbd_irq_complete：kbd = urb->context，持 kbd->lock 计数、queue_work(usbkbd_wq)；返回后 completing=0、wakeup(urb)。'],
      regs=dict(HCCHAR6=0x010c8808, HCSPLT6=0, HCTSIZ6=0x40000000, HCINT6=0, HCINTMSK6=0x7ff),
      g=dict(HAINTMSK=0x80, HAINT=0x00, HFNUM='n+?'),
      th=dict(dly=dict(q=DLY_NO0), sys=dict(w='#3 RUNNING giveback → complete(urb)', hot=1, run=1),
              kbd=dict(q=['kbd->rx_work'], w='queue_work：wakeup(wq)', hot=1)),
      mem=dict(r0=['inflight = 0', '', ''],
               sch=['interrupt_rx_inflight = -1', '', ''],
               urb=['state SUBMITTED → IDLE，status 0，actual 8', 'completing = 1 → 调 complete(urb) → 0',
                    'context = kbd；wakeup(urb) 给 usb_kill_urb'],
               rep=['00 00 08 00 00 00 00 00', '', '']),
      chg=['urb'], arrows=[('T:sys', 'M:urb', PURP), ('T:sys', 'T:kbd', PURP)],
      src='usb.c:236–275；usbkbd.c:260–274；trace2 L205–206'),
    k(t='9 usbkbd_wq kworker：和上一份报告做差分 → E 按下',
      d=['usbkbd_rx_work：报告 [0 0 8 0 0 0 0 0] 与 previous 比，0x08 是新键 → usbkbd_key → consoleintr(\'e\')（控制台回显、',
         '唤醒 read()），input_report_key(KEY_E=18, 1) + input_sync → evdev 读者被 wakeup。然后 previous = report。'],
      th=dict(dly=dict(q=DLY_NO0), kbd=dict(w='RUNNING usbkbd_rx_work', hot=1, run=1),
              out=dict(w='tty 回显 e；evdev：EV_KEY 18 1、EV_SYN', hot=1)),
      mem=dict(r0=['inflight = 0', '', ''], urb=['IDLE（归驱动）', 'status 0，actual 8', ''],
               rep=['00 00 08 00 00 00 00 00', '', ''],
               prev=['新键 0x08 → KEY_E(18)，consoleintr(\'e\')', 'input_report_key + input_sync', 'previous = 00 00 08 …（E 按住）']),
      chg=['prev'], arrows=[('T:kbd', 'M:prev', GREEN), ('T:kbd', 'T:out', GREEN)],
      src='usbkbd.c:163–247；trace2 L208–211'),
    k(t='10 重提交：同一个 URB 立刻再进 interrupt_rx[0]，ch6 马上发下一次 SSPLIT',
      d=['usb_submit_urb(kbd->irq_urb) → dwc2_submit_urb：memset report、pending=1 → schedule_locked 选中 [0] → SSPLIT，',
         'PID 这次是 DATA1（HCTSIZ6 = 0x40080008）。数据之后不等 bInterval；松开 E 时下一份报告全 0，同样走 3–9。'],
      regs=dict(ARMED_SS, HCTSIZ6=0x40080008), g=dict(HAINTMSK=0xc0, HAINT=0x00, HFNUM='issue = m'),
      th=dict(dly=dict(q=DLY_NO0), kbd=dict(w='RUNNING：usb_submit_urb', hot=1, run=1)),
      mem=dict(r0=['pending=1 → 立刻选中：inflight = 1', 'complete_split = 0，SSPLIT DATA1', '数据后马上再轮询，不挂 retry_work'],
               sch=['interrupt_rx_inflight = 0', 'interrupt_rx_rotate = 1', ''],
               urb=['IDLE → SUBMITTED', 'dwc2_submit_urb：memset report 0', ''],
               rep=REP0, prev=['previous = 00 00 08 …（E 按住）', '', '']),
      chg=['r0', 'urb', 'rep'], bus=['高速：SSPLIT IN（DATA1）', ''], seg='hs',
      arrows=[('T:kbd', 'M:urb', GREEN), ('M:r0', 'R:HCCHAR6', PURP)], src='dwc2.c:1302–1350；trace2 L212–214'),
    k(t='11 没有新按键：CSPLIT 拿回 NAK，挂 retry_work，回到第 0 步',
      d=['键盘回 NAK，CSPLIT 带回 HCINT6 = NAK | CHHLTD = 0x12。快速路径不管 NAK → system_wq → rx_complete 走 NAK 分支：',
         '不交还 URB，放开 ch6，mod_delayed_work(dwc2_periodic_wq, retry_work, 1 tick)。空闲键盘每 10 ms 一轮，每轮两次 IRQ。'],
      regs=dict(ARMED_SS, HCCHAR6=0x010c8808, HCSPLT6=0x8001c083, HCINT6=0x12), g=dict(HAINTMSK=0x80, HAINT=0x40, HFNUM='—'),
      th=dict(dly=dict(q=DLY_ALL, w='retry_work 又挂回来（+1 tick）', hot=1),
              irq=dict(w='NAK → 屏蔽 ch6，schedule_work', hot=1),
              sys=dict(w='#3 RUNNING：NAK → 放开 ch6', hot=1, run=1)),
      mem=dict(r0=['NAK：complete_split=0  inflight=0', 'retry_work → delayed_head（+1 tick）', 'URB 仍归 HCD'],
               sch=['interrupt_rx_inflight = -1', '', ''], prev=['previous = 00 00 08 …', '', '']),
      chg=['r0', 'sch'], bus=['全速：键盘回 NAK（没有新按键）', '高速：CSPLIT 拿回 NAK'], seg='both',
      arrows=[('T:sys', 'M:r0', PURP), ('T:sys', 'T:dly', ORANGE)], src='dwc2.c:1453–1468；trace3-idle L3–4'),
]


# queues live in memory; the named kworker takes one item out and runs it
KQ = [('dly', 'delayed_head（定时链表）', ORANGE, ORANGE_L, 3),
      ('per', 'struct workqueue dwc2_periodic_wq', ORANGE, ORANGE_L, 1),
      ('sys', 'struct workqueue system_wq', PURP, PURP_L, 1),
      ('kbd', 'struct workqueue usbkbd_wq', GREEN, GREEN_L, 1)]
KT = [('irq', 'cpu0 硬中断 dwc2_irq（IRQ 9）', RED, RED_L, 100, 0),
      ('tick', 'cpu0 时钟 tick（中断，不是线程）', GREEN, GREEN_L, 92, 0),
      ('per', 'kworker “dwc2_periodic_wq” ×1', ORANGE, ORANGE_L, 128, 1),
      ('sys', 'kworker “system_wq” ×4', PURP, PURP_L, 140, 4),
      ('kbd', 'kworker “usbkbd_wq” ×1', GREEN, GREEN_L, 128, 1),
      ('out', '读者进程：sh 的 read() / evdev 读者', GREY, GREY_L, 96, 0)]
ITEM_NOTE = {
    'hub_retry': '→ dwc2_hub_wq：重新布防 ch7（HCCHAR7）',
    '[0].retry_work': '键盘：到期 → dwc2_periodic_wq',
    '[1].retry_work': '鼠标：到期 → dwc2_periodic_wq',
    '[0].retry_work.work': '写 HCSPLT6 / HCTSIZ6 / HCCHAR6、HAINTMSK',
    'interrupt_rx[0].work': 'HCINT6 → IRQ 排进来；读清 HCINT6、读 HCTSIZ6',
    'kbd->rx_work': '读 kbd->report（HCDMA6 DMA 写入的 8 B）'}
ITEM_REGS = {'[0].retry_work.work': ['HCSPLT6', 'HCTSIZ6', 'HCCHAR6', 'HAINTMSK'],
             'interrupt_rx[0].work': ['HCINT6', 'HCTSIZ6', 'HCSPLT6'],
             'kbd->rx_work': ['HCDMA6']}
CUR_DEFAULT = {'per': '[0].retry_work.work', 'sys': 'interrupt_rx[0].work', 'kbd': 'kbd->rx_work'}
TSHORT = {'irq': 'dwc2_irq', 'per': 'kworker dwc2_periodic_wq', 'sys': 'kworker system_wq', 'kbd': 'kworker usbkbd_wq'}


def item_note(name):
    for kk, v in ITEM_NOTE.items():
        if name.startswith(kk) and (kk != '[0].retry_work' or not name.startswith('[0].retry_work.work')):
            return v
    return ''


KNEW = {
    0: dict(arrows=[('Q:dly', 'M:r0', ORANGE)]),
    1: dict(arrows=[('T:tick', 'Q:dly', GREEN), ('Q:dly', 'Q:per', ORANGE)], tick='摘下到期的 [0].retry_work → queue_work'),
    2: dict(arrows=[('T:per', 'Q:per', ORANGE), ('Q:per', 'M:r0', ORANGE), ('M:r0', 'R:HCCHAR6', PURP)]),
    3: dict(arrows=[('R:HCINT6', 'M:sch', RED)]),
    4: dict(arrows=[('T:irq', 'M:r0', RED), ('M:r0', 'R:HCSPLT6', RED)], irqregs=['HCINT6', 'HCSPLT6', 'HCCHAR6']),
    5: dict(arrows=[('R:HCDMA6', 'M:rep', GREEN)]),
    6: dict(arrows=[('T:irq', 'M:sch', RED), ('T:irq', 'Q:sys', RED)], irqregs=['HAINT', 'HAINTMSK', 'HCINT6']),
    7: dict(arrows=[('T:sys', 'Q:sys', PURP), ('Q:sys', 'M:sch', PURP)]),
    8: dict(arrows=[('T:sys', 'Q:sys', PURP), ('Q:sys', 'M:urb', PURP), ('T:sys', 'Q:kbd', PURP)], kregs=[]),
    9: dict(arrows=[('T:kbd', 'Q:kbd', GREEN), ('Q:kbd', 'M:prev', GREEN), ('T:kbd', 'T:out', GREEN)]),
    10: dict(arrows=[('T:kbd', 'Q:kbd', GREEN), ('Q:kbd', 'M:urb', GREEN), ('M:r0', 'R:HCCHAR6', PURP)],
             kregs=['HCSPLT6', 'HCTSIZ6', 'HCCHAR6', 'HAINTMSK']),
    11: dict(arrows=[('T:sys', 'Q:sys', PURP), ('Q:sys', 'M:r0', PURP), ('T:sys', 'Q:dly', ORANGE)],
             irqregs=['HAINTMSK', 'HCINT6'], tick='—'),
}
for _i, _v in KNEW.items():
    KSTEPS[_i].update(_v)
# step 11: the IRQ queued [0].work, a system_wq kworker took it
KSTEPS[11]['th']['irq']['run'] = 0


def kbd_anim_figure():
    W, H = 1900, 1150
    N = len(KSTEPS)
    s = Svg(W, H)
    s.text(20, 30, 'USB 键盘中断传输逐步动画（3B+，罗技接收器经 LAN7515 TT）：ch6 寄存器 → 内存（记录 + 工作队列）→ 取工单的内核线程',
           21, INK, weight='600')
    for i in range(N):
        s.rect(W / 2 - N * 22 + i * 44 + 200, 52, 36, 14, '#e5e5e5', '#bbb', rx=7, sw=1)
    s.rect(20, 76, W - 40, 96, '#fffdf5', YEL, rx=8, sw=1.6)
    AX, AW = 20, 540
    B1, B1W = 600, 410
    B2, B2W = 1050, 410
    CX, CW = 1500, 380
    TOP, BOT = 190, 1000
    s.rect(AX, TOP, AW, BOT - TOP, '#fafafa', '#444', rx=10, sw=2)
    s.text(AX + 16, TOP + 26, 'DWC2：通道 6 的寄存器', 18, INK, weight='600')
    s.rect(B1, TOP, B2 + B2W - B1, BOT - TOP, ORANGE_L, ORANGE, rx=10, sw=2)
    s.text(B1 + 16, TOP + 26, '内存：ch6 的记录与 URB', 18, ORANGE, weight='600')
    s.text(B2, TOP + 26, '内存：工作队列（work_struct 单链表）', 18, ORANGE, weight='600')
    s.add(f'<line x1="{B2 - 20}" y1="{TOP + 40}" x2="{B2 - 20}" y2="{BOT - 10}" stroke="{ORANGE}" stroke-width="1" '
          f'stroke-dasharray="4 4"/>')
    s.rect(CX, TOP, CW, BOT - TOP, '#fffdf5', YEL, rx=10, sw=2)
    s.text(CX + 16, TOP + 26, '内核线程：从队列取一项处理', 18, YEL, weight='600')
    G = ['HAINTMSK', 'HAINT', 'HFNUM']
    gbox = {}
    for i, gname in enumerate(G):
        gbox[gname] = (AX + 14 + i * 174, TOP + 40, 164, 54)
        s.rect(AX + 14 + i * 174, TOP + 40, 164, 54, '#ffffff', '#bbb', rx=5, sw=1)
        s.text(AX + 24 + i * 174, TOP + 58, gname, 13, ORANGE, weight='600', mono=True)
    reg_y = {r: TOP + 106 + i * 66 for i, r in enumerate(KREGS)}
    for r, y in reg_y.items():
        s.rect(AX + 14, y, AW - 28, 58, '#ffffff', '#ccc', rx=5, sw=1)
        s.text(AX + 26, y + 24, r, 14, GREY, weight='600', mono=True)
    BY = TOP + 520
    s.rect(AX + 14, BY, AW - 28, BOT - BY - 14, '#ffffff', '#bbb', rx=6, sw=1)
    s.text(AX + 26, BY + 24, '总线上这一步', 14, GREY, weight='600')
    for i, (t1, t2) in enumerate([('主机 DWC2', '高速'), ('LAN7515 TT', 'Hub 1 口 3'), ('接收器 addr 4', '全速，接口 0 键盘')]):
        x = AX + 30 + i * 176
        s.rect(x, BY + 40, 140, 54, '#f7f7f7', '#999', rx=6, sw=1.2)
        s.text(x + 70, BY + 62, t1, 13, INK, weight='600', anchor='middle')
        s.text(x + 70, BY + 82, t2, 11, GREY, anchor='middle')
    for i in range(2):
        x = AX + 170 + i * 176
        s.add(f'<line x1="{x}" y1="{BY + 67}" x2="{x + 36}" y2="{BY + 67}" stroke="#bbb" stroke-width="3"/>')
    mem_y = {key: TOP + 44 + i * 126 for i, (key, _) in enumerate(KMEM)}
    q_y, y = {}, TOP + 44
    for key, title, c, l, nitems in KQ:
        h = 40 + nitems * 44 + 34
        q_y[key] = (y, h)
        y += h + 12
    t_y, y = {}, TOP + 40
    for key, title, c, l, h, nw in KT:
        t_y[key] = (y, h)
        s.rect(CX + 12, y, CW - 24, h, '#ffffff', c, rx=8, sw=1.4)
        s.text(CX + 24, y + 24, title, 14, c, weight='600')
        y += h + 8
    s.lines(20, BOT + 30, [
        '读法：线程栏的 kworker 从中间工作队列的 head 取一项（取出后不在链表里，running=1），执行时读写的寄存器在左栏用同色框出；'
        '工作队列里每一项旁边写着它因哪个寄存器状态排进来、会碰哪些寄存器。',
        'QEMU 没有 TT：通道直接回 HCINT6 = 0x03，第 3–4 步不出现（qemu-usbkbd-trace2.log L202–212）。'
        'TT 还没结果时 CSPLIT 回 NYET（0x42）：快速路径同一帧内最多重发 3 次（dwc2.c:1094）。寄存器值带 * 的按代码推算。'],
        13, gap=24, fill=GREY)
    base = s.o
    s.o = []

    def anchor(a):
        kind, key = a.split(':')
        if kind == 'T':
            y, h = t_y[key]
            return ('T', CX + 12, y + h / 2, y, h)
        if kind == 'Q':
            y, h = q_y[key]
            return ('Q', B2 + 12, y + 30, y, h, B2 + B2W - 12)
        if kind == 'M':
            return ('M', B1 + 12, mem_y[key] + 57, B1 + B1W - 12)
        return ('R', AX + AW - 14, reg_y[key] + 29)

    def arrow(o, a, b, c, k):
        rec = []

        def P(pts, col, sw=3):
            rec.append(pts)
            o.path(pts, col, sw=sw)

        keep, o.o = o.o, []
        A, B = anchor(a), anchor(b)
        if A[0] == 'T' and B[0] == 'T':
            x = CX + CW - 30
            down = B[3] > A[3]
            P([(x, A[3] + A[4] if down else A[3]), (x, B[3] if down else B[3] + B[4])], c, sw=3)
        elif A[0] == 'T' and B[0] == 'Q':
            P([(A[1], A[2]), (CX - 20, A[2]), (CX - 20, B[2] + 8), (B[5] + 2, B[2] + 8)], c, sw=3)
        elif A[0] == 'T' and B[0] == 'M':           # routed above the queue column
            P([(A[1], A[2]), (CX - 8, A[2]), (CX - 8, TOP - 8), (B2 - 20, TOP - 8), (B2 - 20, B[2]),
                    (B[3] + 2, B[2])], c, sw=3)
        elif A[0] == 'Q' and B[0] == 'M':
            P([(A[1], A[2]), (B2 - 30, A[2]), (B2 - 30, B[2] + 10), (B[3] + 2, B[2] + 10)], c, sw=3)
        elif A[0] == 'Q' and B[0] == 'Q':
            P([(A[1], A[3] + A[4] - 16), (B2 + 2, A[3] + A[4] - 16), (B2 + 2, B[2]), (B[1] - 2, B[2])], c, sw=3)
        elif A[0] == 'M' and B[0] == 'R':
            P([(A[1], A[2]), (B1 - 20, A[2]), (B1 - 20, B[2]), (B[1] + 2, B[2])], c, sw=3)
        elif A[0] == 'R' and B[0] == 'M':
            P([(A[1], A[2]), (B1 - 20, A[2]), (B1 - 20, B[2]), (B[1] - 2, B[2])], c, sw=3)
        if rec:
            (bx, by), (nx, ny) = rec[0][-1], rec[0][-2]
            ln = max(abs(nx - bx) + abs(ny - by), 1)
            t = min(30, ln / 2) / ln
            badge(o, bx + (nx - bx) * t, by + (ny - by) * t, k + 1, c)
        part, o.o = o.o, keep
        if part:
            o.add(seq_group(k, part))

    prevq = {}

    def overlay(i, st):
        o = Svg(W, H)
        o.rect(W / 2 - N * 22 + i * 44 + 200, 52, 36, 14, YEL, YEL, rx=7, sw=1)
        o.text(40, 108, st['t'], 20, INK, weight='600')
        o.text(40, 136, st['d'][0], 14, GREY)
        o.text(40, 160, st['d'][1], 14, GREY)
        o.text(W - 40, 108, st['src'], 12, ORANGE, anchor='end', mono=True)
        # which thread runs which item, and which registers that touches
        hl = {}
        for key in ('per', 'sys', 'kbd'):
            t = st['th'].get(key, {})
            if t.get('run'):
                for r in st.get('kregs', ITEM_REGS.get(t.get('cur', CUR_DEFAULT[key]), [])):
                    hl[r] = (key, {'per': ORANGE, 'sys': PURP, 'kbd': GREEN}[key])
        if st['th'].get('irq', {}).get('run') or st.get('irqregs'):
            for r in st.get('irqregs', []):
                hl.setdefault(r, ('irq', RED))
        for gi, gname in enumerate(G):
            v = st['g'][gname]
            x, y, w, h = gbox[gname]
            if gname in hl:
                o.rect(x, y, w, h, 'none', hl[gname][1], rx=5, sw=3)
            o.text(AX + 24 + gi * 174, TOP + 84, v if isinstance(v, str) else f'0x{v:02x}', 16, INK, mono=True)
        for r in KREGS:
            y = reg_y[r]
            if r in hl:
                o.rect(AX + 14, y, AW - 28, 58, 'none', hl[r][1], rx=5, sw=3)
                o.text(AX + AW - 26, y + 22, '← ' + TSHORT[hl[r][0]], 11, hl[r][1], anchor='end', weight='600')
            if r == 'HCDMA6':
                v, dec = 0xc03de080, 'kbd->report 的总线地址（bytes-trace2 L741）'
            else:
                v = st['regs'][r]
                dec = {'HCCHAR6': d_hcchar, 'HCSPLT6': d_hcsplt, 'HCTSIZ6': d_hctsiz,
                       'HCINT6': d_hcint, 'HCINTMSK6': lambda x: '完成 停 NAK ACK NYET 错误'}[r](v)
                if r == 'HCCHAR6' and v is not None and not (v >> 31) & 1:
                    dec = d_hcchar(v) + '（CHENA=0，已停）'
                if r == 'HCTSIZ6' and v == 0x40000000:
                    dec = '剩 0 B：8 字节都收到了（*）'
            hot = (r == 'HCINT6' and v not in (None, 0)) or (r == 'HCSPLT6' and v == 0x8001c083)
            if v is None:
                o.text(AX + 160, y + 24, '—', 16, '#aaa', mono=True)
                continue
            o.text(AX + 160, y + 24, f'0x{v:08x}' if r not in ('HCINT6', 'HCINTMSK6') else f'0x{v:x}', 16,
                   RED if hot else INK, weight='600' if hot else None, mono=True)
            o.text(AX + 26, y + 46, dec, 12, GREY)
        segc = {'hs': [0], 'fs': [1], 'both': [0, 1]}.get(st['seg'], [])
        for sgi in segc:
            x = AX + 170 + sgi * 176
            o.add(f'<line x1="{x}" y1="{BY + 67}" x2="{x + 36}" y2="{BY + 67}" stroke="{PURP}" stroke-width="7"/>')
        o.lines(AX + 30, BY + 130, st['bus'], 14, gap=24)
        # ch6 records
        for key, title in KMEM:
            y = mem_y[key]
            ch = key in st['chg']
            o.rect(B1 + 12, y, B1W - 24, 116, '#ffffff' if ch else '#fbf6ee', ORANGE if ch else '#ddd', rx=6,
                   sw=2.4 if ch else 1)
            o.text(B1 + 24, y + 22, title, 13, ORANGE if ch else GREY, weight='600')
            o.lines(B1 + 24, y + 48, st['mem'][key], 12, gap=21, fill=INK if ch else GREY)
        # work queues in memory
        for key, title, c, l, nitems in KQ:
            y, h = q_y[key]
            q = st['th'].get(key, {}).get('q', DLY_NO0 if key == 'dly' else [])
            t = st['th'].get(key, {})
            changed = prevq.get(key) is not None and prevq.get(key) != q
            running = t.get('run') and key != 'dly'
            o.rect(B2 + 12, y, B2W - 24, h, '#ffffff' if (changed or running) else '#fbf6ee', c,
                   rx=8, sw=2.6 if (changed or running) else 1.2)
            o.text(B2 + 24, y + 22, title, 13, c, weight='600', mono=key != 'dly')
            o.text(B2 + 24, y + 40, 'head →' if q else 'head = 0（空）', 11, GREY, mono=True)
            for j, it in enumerate(q):
                iy = y + 46 + j * 44
                o.rect(B2 + 30, iy, B2W - 60, 38, l, c, rx=6, sw=1.2)
                o.text(B2 + 40, iy + 16, it, 12, c, weight='600', mono=True)
                o.text(B2 + 40, iy + 32, item_note(it), 11, INK)
            if running:
                cur = t.get('cur', CUR_DEFAULT[key])
                o.text(B2 + 24, y + h - 12, f'已出队、running=1：{cur}', 12, c, weight='600', mono=False)
            prevq[key] = q
        # threads
        for key, title, c, l, h, nw in KT:
            y, h = t_y[key]
            tk = 'dly' if key == 'tick' else key
            t = st['th'].get(tk, {})
            hot = t.get('hot') if key != 'tick' else (st.get('tick') not in (None, '—') or t.get('hot'))
            if key == 'tick' and st.get('tick') == '—':
                hot = False
            if hot:
                o.rect(CX + 12, y, CW - 24, h, l, c, rx=8, sw=3.2)
                o.text(CX + 24, y + 24, title, 14, c, weight='600')
            if key == 'tick':
                txt = st.get('tick') if st.get('tick') not in (None, '—') else '每 10 ms：work_jiffies++，扫 delayed_head'
                o.lines(CX + 24, y + 50, wrap(txt, 24)[:2], 13, gap=20, fill=INK if hot else GREY)
                continue
            if key in ('irq', 'out'):
                default = {'irq': '空闲', 'out': '睡在 read() / poll() 上'}[key]
                o.lines(CX + 24, y + 50, wrap(t.get('w', default), 24)[:2], 13, gap=20, fill=INK if hot else GREY)
                continue
            run = t.get('run')
            cur = t.get('cur', CUR_DEFAULT[key])
            line1 = f'RUNNING：取出 {cur}' if run else f'SLEEPING：sleep(chan = &{ {"per": "dwc2_periodic_wq", "sys": "system_wq", "kbd": "usbkbd_wq"}[key]})'
            o.text(CX + 24, y + 46, line1, 12, c if run else GREY, weight='600' if run else None)
            w = t.get('w', '')
            if w and not w.startswith('SLEEPING') and 'SLEEPING' not in w:
                o.text(CX + 24, y + 66, w, 12, INK if hot else GREY)
            for wi in range(nw):
                wx = CX + CW - 64 - (nw - 1 - wi) * 76
                isrun = run and wi == nw - 1
                o.add(f'<ellipse cx="{wx}" cy="{y + h - 24}" rx="32" ry="15" fill="{c if isrun else "#ffffff"}" '
                      f'stroke="{c}" stroke-width="1.5"{"" if isrun else " stroke-dasharray=\"5 3\""}/>')
                o.text(wx, y + h - 20, (f'#{wi} ' if nw > 1 else '') + ('RUN' if isrun else 'sleep'), 11,
                       '#ffffff' if isrun else c, weight='600', anchor='middle')
        for k, (a, b, c) in enumerate(st['arrows']):
            arrow(o, a, b, c, k)
        s.markers |= o.markers
        return step_group(i, N, o.o)

    s.o = base + [overlay(i, st) for i, st in enumerate(KSTEPS)] + stepper_controls(W, N, dot_dx=200)
    return s.render(SEQ_CSS)


# --------------------------------------------------------------------------- ch6 keyboard / mouse timeline
KB, MS = BLUE, TEAL
TL_LANES = [('tick', '时钟 tick · delayed_head', 'cpu0 每 10 ms 摘到期项'),
            ('per', 'dwc2_periodic_wq', '1 个 kworker：跑 [i].retry_work'),
            ('ch6', 'ch6 归属', 'interrupt_rx_inflight'),
            ('bus', '总线：split 事务', '高速 SS/CS ↔ TT ↔ 全速'),
            ('irq', 'cpu0 IRQ 9', 'dwc2_irq（快速路径）'),
            ('sys', 'system_wq', '4 个 kworker：rx_complete'),
            ('kwq', 'usbkbd_wq', 'usbkbd_rx_work'),
            ('mwq', 'usbmouse_wq', 'usbmouse_rx_work'),
            ('r0', 'interrupt_rx[0] 键盘', '请求状态'),
            ('r1', 'interrupt_rx[1] 鼠标', '请求状态')]
ST_FILL = {'wait': ('#f0f0f0', '#999', '等 tick'), 'pend': (YEL_L, YEL, 'pending：等 ch6'),
           'fly': (None, None, 'inflight'), 'give': (GREEN_L, GREEN, '回调'),
           'drv': ('#ffffff', GREEN, 'URB 归驱动')}


def split_pair(seg, who, s0, result):
    """events of one SSPLIT/CSPLIT pair starting at slot s0: returns bus chips + irq spikes"""
    c = KB if who == 0 else MS
    return [('chip', 'bus', seg, s0 + 0.05, 'SSPLIT', c), ('chip', 'bus', seg, s0 + 1.2, 'TT:IN', c),
            ('chip', 'bus', seg, s0 + 2.3, f'CS/{result}', RED if result != 'NAK' else c),
            ('spike', 'irq', seg, s0 + 0.55, '0x22', RED), ('fast', 'irq', seg, s0 + 0.6, s0 + 1.4, '忙等 2 微帧', RED),
            ('spike', 'irq', seg, s0 + 2.75, result, RED)]


def tl_events():
    E = []
    # ---- segment 0: tick k, both idle
    E += [('mark', 'tick', 0, 0.2, '①', GREEN),
          ('bar', 'per', 0, 0.4, 1.4, '[0]', ORANGE), ('bar', 'per', 0, 1.45, 2.3, '[1]', ORANGE),
          ('call', 'per', 0, 0.9, '②'), ('call', 'per', 0, 1.9, '③'),
          ('own', 'ch6', 0, 1.4, 5.0, '键盘 [0]', KB), ('own', 'ch6', 0, 5.0, 8.7, '鼠标 [1]', MS)]
    E += split_pair(0, 0, 1.5, 'NAK') + split_pair(0, 1, 5.1, 'NAK')
    E += [('bar', 'sys', 0, 4.35, 5.0, '#0', PURP), ('call', 'sys', 0, 4.7, '④'),
          ('bar', 'sys', 0, 7.95, 8.7, '#1', PURP), ('call', 'sys', 0, 8.3, '⑤'),
          ('hand', 0, 5.0, MS), ('st', 'r0', 0, 0, 0.4, 'wait'), ('st', 'r0', 0, 0.4, 1.4, 'pend'),
          ('st', 'r0', 0, 1.4, 5.0, 'fly'), ('st', 'r0', 0, 5.0, 11, 'wait'),
          ('st', 'r1', 0, 0, 1.45, 'wait'), ('st', 'r1', 0, 1.45, 5.0, 'pend'), ('st', 'r1', 0, 5.0, 8.7, 'fly'),
          ('st', 'r1', 0, 8.7, 11, 'wait')]
    # ---- segment 1: tick k+1, keyboard has data (E pressed)
    E += [('mark', 'tick', 1, 0.2, '⑥', GREEN),
          ('bar', 'per', 1, 0.4, 1.4, '[0]', ORANGE), ('bar', 'per', 1, 1.45, 2.3, '[1]', ORANGE),
          ('own', 'ch6', 1, 1.4, 5.0, '键盘 [0]', KB), ('own', 'ch6', 1, 5.0, 8.7, '鼠标 [1]', MS),
          ('own', 'ch6', 1, 8.7, 12.4, '键盘 [0] DATA1', KB)]
    E += split_pair(1, 0, 1.5, '8 B') + split_pair(1, 1, 5.1, 'NAK') + split_pair(1, 0, 8.8, 'NAK')
    E += [('bar', 'sys', 1, 4.35, 6.3, '#2 数据', PURP), ('call', 'sys', 1, 5.6, '⑦'),
          ('bar', 'kwq', 1, 6.3, 7.6, 'rx_work', GREEN), ('call', 'kwq', 1, 6.95, '⑧'),
          ('mark2', 'kwq', 1, 7.6, 'submit', GREEN), ('call', 'r0', 1, 8.1, '⑨'),
          ('bar', 'sys', 1, 7.95, 8.7, '#3', PURP), ('call', 'sys', 1, 8.3, '⑩'),
          ('bar', 'sys', 1, 11.65, 12.4, '#0', PURP), ('call', 'sys', 1, 12.0, '⑪'),
          ('hand', 1, 5.0, MS), ('hand', 1, 8.7, KB),
          ('st', 'r0', 1, 0, 0.4, 'wait'), ('st', 'r0', 1, 0.4, 1.4, 'pend'), ('st', 'r0', 1, 1.4, 5.0, 'fly'),
          ('st', 'r0', 1, 5.0, 6.3, 'give'), ('st', 'r0', 1, 6.3, 7.6, 'drv'), ('st', 'r0', 1, 7.6, 8.7, 'pend'),
          ('st', 'r0', 1, 8.7, 12.4, 'fly'), ('st', 'r0', 1, 12.4, 14, 'wait'),
          ('st', 'r1', 1, 0, 1.45, 'wait'), ('st', 'r1', 1, 1.45, 5.0, 'pend'), ('st', 'r1', 1, 5.0, 8.7, 'fly'),
          ('st', 'r1', 1, 8.7, 14, 'wait')]
    # ---- segment 2: tick k+2, the mouse retry_work was queued first last round, mouse has data
    E += [('mark', 'tick', 2, 0.2, '⑫', GREEN),
          ('bar', 'per', 2, 0.4, 1.4, '[1]', ORANGE), ('bar', 'per', 2, 1.45, 2.3, '[0]', ORANGE),
          ('own', 'ch6', 2, 1.4, 5.0, '鼠标 [1]', MS), ('own', 'ch6', 2, 5.0, 8.7, '键盘 [0]', KB),
          ('own', 'ch6', 2, 8.7, 12.4, '鼠标 [1]', MS)]
    E += split_pair(2, 1, 1.5, '数据') + split_pair(2, 0, 5.1, 'NAK') + split_pair(2, 1, 8.8, 'NAK')
    E += [('bar', 'sys', 2, 4.35, 6.3, '#1 数据', PURP), ('call', 'sys', 2, 5.6, '⑬'),
          ('bar', 'mwq', 2, 6.3, 7.6, 'rx_work', MS), ('call', 'mwq', 2, 6.95, '⑭'),
          ('mark2', 'mwq', 2, 7.6, 'submit', MS),
          ('bar', 'sys', 2, 7.95, 8.7, '#2', PURP), ('call', 'sys', 2, 8.3, '⑮'),
          ('bar', 'sys', 2, 11.65, 12.4, '#3', PURP),
          ('hand', 2, 5.0, KB), ('hand', 2, 8.7, MS),
          ('st', 'r1', 2, 0, 0.4, 'wait'), ('st', 'r1', 2, 0.4, 1.4, 'pend'), ('st', 'r1', 2, 1.4, 5.0, 'fly'),
          ('st', 'r1', 2, 5.0, 6.3, 'give'), ('st', 'r1', 2, 6.3, 7.6, 'drv'), ('st', 'r1', 2, 7.6, 8.7, 'pend'),
          ('st', 'r1', 2, 8.7, 12.4, 'fly'), ('st', 'r1', 2, 12.4, 14, 'wait'),
          ('st', 'r0', 2, 0, 1.45, 'wait'), ('st', 'r0', 2, 1.45, 5.0, 'pend'), ('st', 'r0', 2, 5.0, 8.7, 'fly'),
          ('st', 'r0', 2, 8.7, 14, 'wait')]
    return E


TL_SEGS = [('tick k：两个都没有新数据（各一对 split，都 NAK）', 11),
           ('tick k+1：按下 E，键盘带回数据', 14),
           ('tick k+2：移动鼠标，这次鼠标先跑', 14)]
TL_NOTES = [
    ['① 两个 retry_work 同一 tick 到期：到期相同的按挂入顺序排（workqueue.c:192），',
     '   依次进 dwc2_periodic_wq；它只有 1 个 kworker，两项按序执行',
     '② [0]：pending=1 → schedule_locked 从 rotate 找到 [0] → 写 ch6 发 SSPLIT，rotate=1',
     '③ [1]：pending=1，但 interrupt_rx_inflight ≥ 0 → 直接返回，鼠标留在 pending',
     '④ CSPLIT 回 NAK → rx_complete：放开 ch6、[0].retry_work +1 tick，',
     '   再 schedule_locked → 从 rotate=1 找到 [1]，鼠标立刻接手 ch6',
     '⑤ 鼠标也 NAK：放开 ch6、[1].retry_work +1；没人 pending，ch6 空闲'],
    ['⑥ [0] 的 retry_work 上一轮先挂回，这一 tick 仍是键盘先',
     '⑦ CSPLIT 带回 8 字节：rx_complete 先放开 ch6，让 pending 的鼠标接手；',
     '   放锁后 giveback → URB 回调 usbkbd_irq_complete → queue_work(usbkbd_wq)',
     '⑧ usbkbd_rx_work：报告差分 → consoleintr(\'e\')、evdev EV_KEY 18',
     '⑨ usb_submit_urb：[0] pending=1，但鼠标正占着 ch6 → 等（不用等 tick）',
     '⑩ 鼠标 NAK → 放开 ch6 → schedule_locked 立刻把 ch6 交给 [0]（DATA1）',
     '⑪ E 还按着、报告没变 → NAK：[0].retry_work +1 tick（这回比鼠标晚挂）'],
    ['⑫ 上一轮鼠标的 retry_work 先挂回，这一 tick 鼠标先跑：rotate=2，[0] 等',
     '⑬ 鼠标带回位移报告：放开 ch6 → [0] 接手；giveback → usbmouse_irq_complete',
     '   → queue_work(usbmouse_wq)',
     '⑭ usbmouse_rx_work：REL_X / REL_Y + EV_SYN；重提交时 ch6 被键盘',
     '   占着 → pending',
     '⑮ 键盘 NAK → 放开 ch6 → [1] 接手；鼠标 NAK → retry +1 tick',
     '谁先跑：看上一轮谁先挂回 retry_work；同时 pending 时由 rotate 轮转'],
]


def timeline_figure():
    SW, LX, X0, GAP = 58, 20, 300, 80
    seg_x, x = [], X0
    for _, n in TL_SEGS:
        seg_x.append(x)
        x += n * SW + GAP
    W = x - GAP + 30
    LH, Y0 = 64, 220
    lane_y = {k: Y0 + i * LH for i, (k, _, _) in enumerate(TL_LANES)}
    YE = Y0 + len(TL_LANES) * LH
    H = YE + 214
    s = Svg(W, H)
    s.text(LX, 30, 'ch6 上键盘和鼠标轮流：同一个罗技接收器的两个 boot 接口共用一个通道（3B+，经 LAN7515 TT split）', 24, INK,
           weight='600')
    s.text(LX, 104, '横轴是事件顺序，不是比例时间：一段之内，微帧级事件（125 µs）和线程调度（未测）画在同一刻度上；段与段之间约 10 ms（一个 tick）。'
           '依据 dwc2.c:996（schedule_locked）、1027（release）、1368（retry_work）、1393–1515（rx_complete）、workqueue.c:189–266', 14, GREY)
    s.lines(LX, 132, ['规则：ch6 同时只给一个 interrupt_rx[i]。只在两个时刻交接：放开 ch6 时（rx_complete 拿到数据或 NAK）和请求变成 pending 时'
                     '（retry_work 到期、usb_submit_urb），两处都调 schedule_locked，从 rotate 开始找下一个 pending。'], 15)
    s.text(LX, 158, '颜色：蓝 = 键盘 interrupt_rx[0]　青 = 鼠标 interrupt_rx[1]　红 = 硬中断　紫 = system_wq　橙 = dwc2_periodic_wq　绿 = 驱动队列', 14, GREY)
    # lanes
    for i, (k, name, sub) in enumerate(TL_LANES):
        y = lane_y[k]
        s.rect(LX, y + 2, W - 2 * LX, LH - 4, '#fafafa' if i % 2 else '#ffffff', '#eee', rx=4, sw=1)
        col = {'r0': KB, 'r1': MS, 'irq': RED, 'sys': PURP, 'per': ORANGE, 'kwq': GREEN, 'mwq': MS,
               'tick': GREEN}.get(k, INK)
        s.text(LX + 12, y + 28, name, 15, col, weight='600')
        s.text(LX + 12, y + 48, sub, 12, GREY)
    for si, ((title, n), sx) in enumerate(zip(TL_SEGS, seg_x)):
        s.rect(sx - 6, Y0 - 34, n * SW + 12, YE - Y0 + 38, 'none', '#bbb', rx=6, sw=1, dash='4 4')
        s.text(sx, Y0 - 12, title, 15, INK, weight='600')
        s.add(f'<line x1="{sx + 0.2 * SW}" y1="{Y0}" x2="{sx + 0.2 * SW}" y2="{YE}" stroke="{GREEN}" '
              f'stroke-width="1.5" stroke-dasharray="6 4"/>')
        if si:
            bx = sx - GAP / 2
            s.text(bx, Y0 + (YE - Y0) / 2, '≈10 ms', 13, GREY, anchor='middle')
            s.add(f'<path d="M{bx - 8},{Y0 + 10} l16,-10 M{bx - 8},{YE} l16,-10" stroke="#999" stroke-width="2"/>')

    def X(seg, sl):
        return seg_x[seg] + sl * SW

    def draw(s, e):
        kind = e[0]
        if kind == 'own':
            _, ln, seg, a, b, lab, c = e
            y = lane_y[ln]
            s.rect(X(seg, a), y + 12, (b - a) * SW - 2, LH - 24, c, c, rx=6, sw=1)
            s.text(X(seg, a) + 8, y + 37, lab, 14, '#ffffff', weight='600')
        elif kind == 'bar':
            _, ln, seg, a, b, lab, c = e
            y = lane_y[ln]
            s.rect(X(seg, a), y + 16, (b - a) * SW - 2, LH - 32, '#ffffff', c, rx=5, sw=1.8)
            s.text(X(seg, a) + 5, y + 37, lab, 12, c, weight='600')
        elif kind == 'st':
            _, ln, seg, a, b, st = e
            y = lane_y[ln]
            fill, stroke, lab = ST_FILL[st]
            c = KB if ln == 'r0' else MS
            if st == 'fly':
                fill, stroke = (BLUE_L if ln == 'r0' else TEAL_L), c
            s.rect(X(seg, a), y + 14, (b - a) * SW - 2, LH - 28, fill, stroke, rx=4, sw=1.2)
            if (b - a) * SW > 60:
                s.text(X(seg, a) + 6, y + 37, lab, 12, stroke if st != 'wait' else GREY)
        elif kind == 'chip':
            _, ln, seg, a, lab, c = e
            y = lane_y[ln]
            w = int(sum(_w(ch) for ch in lab) * 12) + 12
            s.rect(X(seg, a), y + 18, w, 26, '#ffffff', c, rx=13, sw=1.4)
            s.text(X(seg, a) + w / 2, y + 36, lab, 12, c, anchor='middle')
        elif kind == 'spike':
            _, ln, seg, a, lab, c = e
            y = lane_y[ln]
            xx = X(seg, a)
            s.add(f'<path d="M{xx},{y + 54} L{xx},{y + 10}" stroke="{c}" stroke-width="3"/>')
            s.text(xx + 4, y + 20, lab, 11, c, weight='600')
        elif kind == 'fast':
            _, ln, seg, a, b, lab, c = e
            y = lane_y[ln]
            s.rect(X(seg, a), y + 30, (b - a) * SW, 18, RED_L, c, rx=3, sw=1)
            s.text(X(seg, a) + 3, y + 43, lab, 10, c)
        elif kind == 'mark':
            _, ln, seg, a, lab, c = e
            y = lane_y[ln]
            s.add(f'<circle cx="{X(seg, a)}" cy="{y + 32}" r="13" fill="{c}"/>')
            s.text(X(seg, a), y + 37, lab, 14, '#ffffff', weight='600', anchor='middle')
            s.text(X(seg, a) + 20, y + 30, '两个 retry_work 到期', 12, c)
            s.text(X(seg, a) + 20, y + 47, '→ queue_work(periodic)', 12, c)
        elif kind == 'mark2':
            _, ln, seg, a, lab, c = e
            y = lane_y[ln]
            s.path([(X(seg, a), y + 32), (X(seg, a), lane_y['r0' if ln == 'kwq' else 'r1'] + 14)], c, sw=2)
            s.text(X(seg, a) + 4, y + 56, 'usb_submit_urb', 11, c)
        elif kind == 'call':
            _, ln, seg, a, lab = e
            y = lane_y[ln]
            s.text(X(seg, a), y + 12, lab, 15, INK, weight='600', anchor='middle')
        elif kind == 'hand':
            _, seg, a, c = e
            xx = X(seg, a)
            s.path([(xx, lane_y['sys'] + 16), (xx, lane_y['ch6'] + LH - 10)], c, sw=2.4)
            s.text(xx + 4, lane_y['bus'] + 60, 'schedule_locked', 11, c)
    def pos(e):
        return (e[1], e[2]) if e[0] == 'hand' else (e[2], e[3])

    EV = tl_events()
    CIRC = '①②③④⑤⑥⑦⑧⑨⑩⑪⑫⑬⑭⑮'
    marks = sorted(((pos(e), e[4], e) for e in EV if e[0] in ('mark', 'call') and e[4] in CIRC),
                   key=lambda t: t[0])
    # notes
    for si, sx in enumerate(seg_x):
        n = TL_SEGS[si][1]
        s.rect(sx - 6, YE + 14, n * SW + 12, 186, '#fffdf5', YEL, rx=6, sw=1.2)
        s.lines(sx + 6, YE + 40, TL_NOTES[si], 13, gap=19)
    s.lines(LX, YE + 40, [('对照 Linux dwc2：', INK), '每个端点一个 QH，', '从通道池按帧借通道；',
                          '键盘、鼠标可在', '同一帧各占一个通道，', '不用互相等；', 'SOF 中断推进 split，', 'NAK 不唤醒线程。'],
            13, gap=22, fill=GREY)
    NM = len(marks)
    DDX = 520
    for k in range(NM):
        s.rect(W / 2 - NM * 22 + k * 44 + DDX, 52, 36, 14, '#e5e5e5', '#bbb', rx=7, sw=1)
    base = s.o
    groups = []
    for k, (mp, lab, me) in enumerate(marks):
        cut = marks[k + 1][0] if k + 1 < len(marks) else (99, 0)
        o = Svg(W, H)
        o.rect(W / 2 - NM * 22 + k * 44 + DDX, 52, 36, 14, YEL, YEL, rx=7, sw=1)
        for e in EV:
            if pos(e) < cut:
                draw(o, e)
        seg, a = mp
        xx = X(seg, a)
        if cut[0] == seg:
            cx = X(seg, cut[1]) - 4
        else:
            cx = seg_x[seg] + TL_SEGS[seg][1] * SW
        o.add(f'<line x1="{cx}" y1="{Y0 - 30}" x2="{cx}" y2="{YE}" stroke="{YEL}" stroke-width="3" stroke-dasharray="8 5"/>')
        ly = lane_y[me[1]]
        cy = ly + 32 if me[0] == 'mark' else ly + 8
        o.add(f'<circle cx="{xx}" cy="{cy}" r="19" fill="none" stroke="{YEL}" stroke-width="4"/>')
        for j, line in enumerate(TL_NOTES[seg]):
            if line.startswith(lab):
                jj = j
                while jj + 1 < len(TL_NOTES[seg]) and TL_NOTES[seg][jj + 1].startswith('   '):
                    jj += 1
                o.rect(seg_x[seg], YE + 26 + j * 19, TL_SEGS[seg][1] * SW, (jj - j + 1) * 19 + 2, YEL, YEL,
                       rx=4, sw=1, op=0.22)
        o.text(560, 62, f'当前：{lab}　{TL_NOTES[seg][[l.startswith(lab) for l in TL_NOTES[seg]].index(True)][1:].strip()}',
               15, INK, weight='600')
        s.markers |= o.markers
        groups.append(step_group(k, len(marks), o.o))
    s.o = base + groups + stepper_controls(W, NM, dot_dx=DDX)
    return s.render()


# --------------------------------------------------------------------------- usbkbd-comm-steps 0-8, queue view
CQ_REGS = [('GINTMSK', '全局'), ('HPRT0', '根口'), ('HFNUM', '帧号'), ('HAINTMSK', '通道中断屏蔽'), ('HAINT', '通道中断'),
           ('HCCHAR0', 'ch0'), ('HCSPLT0', 'ch0'), ('HCINT0', 'ch0'),
           ('HCCHAR6', 'ch6'), ('HCSPLT6', 'ch6'), ('HCTSIZ6', 'ch6'), ('HCINT6', 'ch6'), ('HCDMA6', 'ch6'),
           ('HCCHAR7', 'ch7'), ('HCINT7', 'ch7'), ('HCTSIZ7', 'ch7')]
CQ_REC = [('ctrl', 'ch0：setup_buf / ctrl_buf（无队列，同步）'), ('route', 'usb_route[addr] / usb_ep0_mps[addr]'),
          ('bus', 'usb_bus：驱动链表、usb_device usbH0'), ('r0', 'interrupt_rx[0]（ch6 · 键盘）'),
          ('r1', 'interrupt_rx[1]（ch6 · 鼠标接口）'), ('sch', 'ch6 归属：inflight · rotate · irq_pending'),
          ('urb', 'kbd->irq_urb（struct urb）'), ('rep', 'kbd->report[8]（HCDMA6 指向它）'),
          ('hub', 'hub_interrupt_rx · dwc2_hub_status（ch7）')]
CQ_Q = [('dly', 'delayed_head（定时链表）', ORANGE, ORANGE_L, 2),
        ('hub', 'struct workqueue dwc2_hub_wq', RED, RED_L, 1),
        ('per', 'struct workqueue dwc2_periodic_wq', ORANGE, ORANGE_L, 1),
        ('sys', 'struct workqueue system_wq', PURP, PURP_L, 1),
        ('kbd', 'struct workqueue usbkbd_wq', GREEN, GREEN_L, 1)]
CQ_T = [('boot', 'cpu0 启动上下文：main() → do_initcalls()', BLUE, BLUE_L, 88, 0),
        ('irq', 'cpu0 硬中断 dwc2_irq（IRQ 9）', RED, RED_L, 76, 0),
        ('tick', 'cpu0 时钟 tick（中断）', GREEN, GREEN_L, 70, 0),
        ('hub', 'kworker “dwc2_hub_wq”（pid 9）', RED, RED_L, 96, 1),
        ('per', 'kworker “dwc2_periodic_wq”（pid 8）', ORANGE, ORANGE_L, 96, 1),
        ('sys', 'kworker “system_wq” ×4', PURP, PURP_L, 104, 4),
        ('kbd', 'kworker “usbkbd_wq” ×1', GREEN, GREEN_L, 96, 1),
        ('out', '读者进程：sh 的 read() / evdev 读者', GREY, GREY_L, 70, 0)]
CQ_NOTE = {'dwc2_hub_retry_work': '到期 → dwc2_hub_wq；会写 HCCHAR7、HAINTMSK',
           'hub_interrupt_rx.work': 'HCINT7 → IRQ 排的；读清 HCINT7、读 HCTSIZ7',
           'dwc2_hub_event_work': 'changes ≠ 0 时排；用 ch0 写 HCCHAR0… 问口状态',
           'dwc2_hub_retry_work.work': 'usb_submit_urb → 写 HCSPLT7 / HCTSIZ7 / HCCHAR7',
           'interrupt_rx[0].work': 'HCINT6 → IRQ 排的；读清 HCINT6、读 HCTSIZ6',
           'interrupt_rx[0].retry_work': 'NAK 后 +1 tick → dwc2_periodic_wq',
           'interrupt_rx[0].retry_work.work': '写 HCSPLT6 / HCTSIZ6 / HCCHAR6、HAINTMSK',
           'kbd->rx_work': '读 kbd->report（HCDMA6 写入的 8 B）'}
WHO = {'boot': ('启动上下文', BLUE), 'irq': ('dwc2_irq', RED), 'hub': ('kworker dwc2_hub_wq', RED),
       'per': ('kworker dwc2_periodic_wq', ORANGE), 'sys': ('kworker system_wq', PURP), 'dma': ('通道 DMA 写内存', GREEN),
       'kbd': ('kworker usbkbd_wq', GREEN),
       'hw': ('硬件自己改', GREY)}
CQ_STEPS = [
    dict(n='0', t='0 模块加载：启动上下文建好工作队列，kworker 刚创建、还没跑',
         d=['main() → do_initcalls()：usbhid-kbd（order 2）init_workqueue(&usbkbd_wq, 1)；dwc2（order 4）dwc2_probe 建 dwc2_periodic_wq（pid 8）、',
            'dwc2_hub_wq（pid 9），init_work 只把 work_struct 的 func 填好、不入队。所有队列 head = 0，寄存器一个没碰。'],
         src='usbkbd.c:399；dwc2.c:2644–2665；trace2 L1–5', boot=1, chgq=['hub', 'per', 'kbd'],
         th=dict(boot=('RUNNING：do_initcalls → init_workqueue ×3', 1)),
         rec=dict(bus=['usbkbd_driver 挂上 usb_bus', 'id_table：class 3 / sub 1 / proto 1', '总线上还没有设备'],
                  r0=['init_work(&work, dwc2_interrupt_urb_work)', 'init_delayed_work(&retry_work, …retry_work)',
                      'pending = 0，ch6 空闲'],
                  hub=['init_work(&hub_interrupt_rx.work, …urb_work)', 'dwc2_hub_urb = usb_alloc_urb()', '']),
         chg=['bus', 'r0', 'hub'], arrows=[('T:boot', 'Q:kbd', BLUE), ('T:boot', 'Q:per', BLUE), ('T:boot', 'Q:hub', BLUE)]),
    dict(n='1', t='1 dwc2_init：启动上下文直接写全局寄存器，不经任何队列',
         d=['邮箱上电 → GRSTCTL 软复位 → GUSBCFG.FORCEHOST → GAHBCFG = 0x21 → GINTMSK = 0x02000000（只开 HCHINT）→ HPRT0 供电、复位 50 ms → 0x100f。',
            '没有通道在跑，就没有 HCINT，也就没有工单。端口使能后 HFNUM 由硬件每 125 µs 自己加 1。'],
         src='dwc2.c:2177–；trace2 L6–10', boot=1,
         set=dict(GINTMSK=('0x02000000', '只开 HCHINT（没有 SOF 中断）'), HPRT0=('0x0000100f', '连接·使能·供电，SPD = 0 高速'),
                  HFNUM=('0x0174009c', '硬件自增（L10）')),
         hot=dict(GINTMSK='boot', HPRT0='boot', HFNUM='hw'),
         th=dict(boot=('RUNNING：dwc2_init() 写 GRSTCTL / GUSBCFG / GINTMSK / HPRT0', 1)),
         arrows=[('T:boot', 'R:GINTMSK', BLUE), ('T:boot', 'R:HPRT0', BLUE)]),
    dict(n='2', t='2 枚举 Hub：ch0 控制传输，CPU 在启动上下文里忙等 HCINT0',
         d=['control() → channel_xfer(0)：写 HCTSIZ0 / HCDMA0 / HCCHAR0.CHENA，再轮询 HCINT0 到 CHHLTD；SETUP、数据、状态阶段各一遍。',
            'HAINTMSK 不开 bit 0：ch0 不进中断、不进队列，ctrl_buf 就是它唯一的“槽”。Hub 是高速设备，HCSPLT0 = 0。'],
         src='dwc2.c:378 channel_xfer、582 control', boot=1,
         set=dict(HCCHAR0=('0x80008040 *', 'CHENA·addr 0·EP0 IN·mps 64'), HCSPLT0=('0x00000000', '不 split：Hub 高速直连'),
                  HCINT0=('0x23 *', 'XFERCOMPL·CHHLTD·ACK：CPU 轮询读到')),
         hot=dict(HCCHAR0='boot', HCSPLT0='boot', HCINT0='boot'),
         th=dict(boot=('RUNNING：control() → channel_xfer(0)，忙等 HCINT0', 1)),
         rec=dict(ctrl=['setup_buf = 80 06 00 01 00 00 12 00', 'ctrl_buf ← Hub 设备描述符（424:2514）', '同步：调用者等完才返回'],
                  route=['SET_ADDRESS 1，usb_ep0_mps[1] = 64', 'Hub EP1 IN 中断 → 以后给 ch7', '']),
         chg=['ctrl', 'route'], arrows=[('T:boot', 'M:ctrl', BLUE), ('M:ctrl', 'R:HCCHAR0', BLUE), ('R:HCINT0', 'M:ctrl', BLUE)]),
    dict(n='3', t='3 键盘枚举：还是启动上下文，ch0 改走 split（HCSPLT0 = 8000c083）',
         d=['Hub 口 3 复位后是低速设备：usb_route = {hub 1, 口 3, 低速}，ch0 每个事务先 SSPLIT（Hub 回 ACK，HCINT0 = 0x22）→ 等 → 置 COMPSPLT 发 CSPLIT。',
            'GET_DESCRIPTOR → SET_ADDRESS 4 → 配置描述符（接口 0 = 3/1/1）→ SET_CONFIGURATION。CPU 仍忙等 HCINT0，队列全空。'],
         src='trace2 L614–725、L730', boot=1,
         set=dict(HCCHAR0=('0x01020008', 'addr 4·EP0·低速·mps 8（L730）'), HCSPLT0=('0x8000c083', 'SPLTENA·Hub 1·口 3·SSPLIT'),
                  HCINT0=('0x22', 'ACK·CHHLTD：TT 收下 SSPLIT')),
         hot=dict(HCCHAR0='boot', HCSPLT0='boot', HCINT0='boot'),
         th=dict(boot=('RUNNING：Hub 口 3 复位 → 枚举键盘（ch0 split）', 1)),
         rec=dict(ctrl=['setup_buf = 00 09 01 00 00 00 00 00', 'ctrl_buf ← 配置描述符 59 B', '接口 0 = 3/1/1 boot 键盘'],
                  route=['usb_route[4] = {hub 1, 口 3, 低速}', 'usb_ep0_mps[4] = 8', '→ 以后每次写 HCSPLT']),
         chg=['ctrl', 'route'], arrows=[('T:boot', 'M:route', BLUE), ('M:route', 'R:HCSPLT0', BLUE), ('R:HCINT0', 'M:ctrl', BLUE)]),
    dict(n='4', t='4 注册 usb_device → match → probe：一串普通函数调用，也不经队列',
         d=['usb_device_register(usbH0) 遍历 usb_bus 的驱动链表，usb_match 只比 class / sub / proto = 3/1/1 → usb_probe → usbkbd_probe(udev)。',
            '调用者（启动上下文）一路调下去：没有 queue_work，寄存器不变，线上没有包。'],
         src='usb.c usb_device_register；trace2 L726–728', boot=1,
         th=dict(boot=('RUNNING：usb_device_register → usb_probe', 1)),
         rec=dict(bus=['usbH0：addr 4，intf 0，3/1/1', 'usb_match(usbH0, usbkbd_driver) 命中', '→ usb_probe → usbkbd_probe']),
         chg=['bus'], arrows=[('T:boot', 'M:bus', BLUE)]),
    dict(n='5', t='5 usbkbd_probe：提交 URB 第一次布防 ch6；dwc2 末尾把 hub_retry 挂上定时链表',
         d=['usb_submit_urb → dwc2_submit_urb：[0].pending = 1 → schedule_locked → rx_start 写 HCSPLT6 / HCDMA6 / HCTSIZ6、HAINTMSK |= 0x40、HCCHAR6.CHENA。',
            'dwc2_init 最后 mod_delayed_work(dwc2_hub_wq, hub_retry_work, 1 个周期)：ch7 留给调度器起来后的 hub kworker（L745）。仍在启动上下文。'],
         src='dwc2.c:1302、996、932–970、1781–1790；trace2 L729–745', boot=1,
         set=dict(HCCHAR6=('0x810e8808', 'CHENA·addr 4·EP1 IN·中断·低速·mps 8'), HCSPLT6=('0x8000c083', 'SSPLIT 经 Hub 1 口 3'),
                  HCTSIZ6=('0x00080008', 'DATA0·1 包·8 B'), HCDMA6=('0xc03de080', 'kbd->report 的总线地址'),
                  HAINTMSK=('0x40', '只开 ch6'), HCINT6=('0x0', '')),
         hot=dict(HCCHAR6='boot', HCSPLT6='boot', HCTSIZ6='boot', HCDMA6='boot', HAINTMSK='boot'),
         q=dict(dly=['dwc2_hub_retry_work']), chgq=['dly'],
         th=dict(boot=('RUNNING：usbkbd_probe → usb_submit_urb；dwc2_init 收尾', 1)),
         rec=dict(r0=['pending 1 → 0，inflight = 1', 'urb = kbd->irq_urb，toggle DATA0', ''],
                  urb=['IDLE → SUBMITTED（归 HCD）', 'complete = usbkbd_irq_complete', 'context = kbd，interval 10'],
                  rep=['00 × 8（memset + 清 cache）', '', ''],
                  hub=['usb_fill_int_urb(dwc2_hub_urb, ep1, …)', 'dwc2_hub_monitoring = 1', 'ch7 还没布防：等 hub_retry 到期']),
         chg=['r0', 'urb', 'rep', 'hub'], arrows=[('T:boot', 'M:r0', BLUE), ('M:r0', 'R:HCCHAR6', BLUE), ('T:boot', 'Q:dly', BLUE)]),
    dict(n='6a', t='6a 调度器起来：tick 把 hub_retry 送进 dwc2_hub_wq，pid 9 取出它布防 ch7',
         d=['do_initcalls 返回 → userinit → scheduler()。时钟 tick 摘下到期的 dwc2_hub_retry_work，queue_work 挂进 dwc2_hub_wq 并唤醒 pid 9；',
            'pid 9 从 head 取出 → dwc2_hub_retry_worker → usb_submit_urb(dwc2_hub_urb) → 写 HCSPLT7 / HCTSIZ7 / HCCHAR7、HAINTMSK |= 0x80（L810）。'],
         src='workqueue.c:244–266；dwc2.c:1180–1213；trace2 L810', boot=0,
         set=dict(HCCHAR7=('0x804c8801', 'CHENA·addr 1·EP1 IN·中断·mps 1'), HAINTMSK=('0xc0', 'ch6 + ch7')),
         hot=dict(HCCHAR7='hub', HAINTMSK='hub'), q=dict(dly=[], hub=[]), run=dict(hub='dwc2_hub_retry_work.work'),
         th=dict(tick=('到期：摘下 dwc2_hub_retry_work → queue_work', 1)),
         rec=dict(hub=['active = 1，dwc2_hub_urb SUBMITTED', 'dwc2_hub_status ← 端口变化位图', '口一变 → HCINT7 → hub_interrupt_rx.work']),
         chg=['hub'], arrows=[('T:tick', 'Q:dly', GREEN), ('Q:dly', 'Q:hub', ORANGE), ('T:hub', 'Q:hub', RED),
                              ('Q:hub', 'M:hub', RED), ('M:hub', 'R:HCCHAR7', RED)]),
    dict(n='6b', t='6b-1 ch6 硬件自己发 SSPLIT + IN（CPU 不参与）→ 发完自停，HCINT6 = 0x22 → IRQ 9',
         d=['上一步（5 / 6e / 9b）写完 HCCHAR6.CHENA 就返回了，kworker 回去 sleep(wq)，CPU 去跑别的进程或 wfi。通道自己等周期时隙发 SSPLIT + IN。',
            '周期 SSPLIT 线上没有握手：DWC2 发完自置 HCINT6 = ACK | CHHLTD = 0x22（事件位，W1C）→ & HCINTMSK6 → HAINT bit 6 → & HAINTMSK → GINTSTS.HCHINT → IRQ 9。'],
         src='dwc2.c:932–973、2008–2023', boot=0,
         set=dict(HCINT6=('0x22', 'ACK·CHHLTD：SSPLIT 这一相做完、通道已停'), HAINT=('0x40', 'bit 6 ← HCINT6 & HCINTMSK6'),
                  HCSPLT6=('0x8000c083', 'SSPLIT（COMPSPLT = 0）')),
         hot=dict(HCINT6='hw', HAINT='hw'), pkfirst=1,
         th=dict(per=('rx_start 写完 CHENA 已返回 → sleep(wq)：发包不需要 CPU', 1),
                 irq=('IRQ 9 进来：devintr → gic_iar = 9 → dwc2_irq', 1)),
         rec=dict(r0=['complete_split = 0（还在 SSPLIT 相）', 'last_issue_frame = 发令时的 HFNUM', 'inflight = 1']),
         chg=['r0'],
         qnote=['这一帧没有工作项：', '发 SSPLIT 的是 ch6 通道硬件，不是哪个 kworker。'],
         arrows=[('R:HAINT', 'T:irq', RED, 'HAINT & HAINTMSK → GINTSTS.HCHINT & GINTMSK → IRQ 9 → core 0')]),
    dict(n='6b2', t='6b-2 dwc2_irq 快速路径：不排任何队列，读清 HCINT6、记下微帧，关中断自旋等 2 个微帧',
         d=['dwc2_irq → dwc2_interrupt_rx_irq_fast 持 usb_lock：rd(HCINT6) = 0x22，complete_split == 0 且有 ACK → 是“SSPLIT 发完”，写 1 清掉 HCINT6；',
            'complete_split = 1、ssplit_ack_frame = HFNUM；dwc2_wait_frame_delta(last_issue_frame, 2)：yield 自旋读 HFNUM（≤ 500 µs）。这期间 TT 在低速线上问键盘。'],
         src='dwc2.c:1055–1080', boot=0,
         set=dict(HCINT6=('0x0', '写 1 清除（W1C）'), HFNUM=('发令帧 + 2', 'irq 自旋读：等 last_issue_frame + 2 个微帧')),
         hot=dict(HCINT6='irq', HFNUM='irq'),
         th=dict(irq=('RUNNING：irq_fast 持 usb_lock，关中断自旋等 2 微帧', 1)),
         rec=dict(r0=['complete_split = 0 → 1', 'ssplit_ack_frame = HFNUM', 'csplit_retries = 0']),
         chg=['r0'],
         qnote=['快速路径不经过任何工作队列：', 'CSPLIT 必须在 SSPLIT 后几个 125 µs 微帧内发，', '交给 kworker 会晚好几毫秒，所以留在硬中断里。'],
         arrows=[('T:irq', 'R:HCINT6', RED, 'rd(HCINT6) = 0x22 → wr(HCINT6, 0x22) 清除'),
                 ('T:irq', 'M:r0', RED, 'complete_split = 1；ssplit_ack_frame = HFNUM'),
                 ('T:irq', 'R:HFNUM', RED, 'dwc2_wait_frame_delta(last_issue_frame, 2)')]),
    dict(n='6b3', t='6b-3 还在中断里：rx_start 置 COMPSPLT 再 CHENA → ch6 发 CSPLIT + IN；返回 1，dwc2_irq 直接返回',
         d=['dwc2_interrupt_rx_start(req)：complete_split = 1 → HCSPLT6 = 8001c083，重写 HCDMA6 / HCTSIZ6，HAINTMSK |= 0x40，HCCHAR6.CHENA。',
            'irq_fast 返回 consumed = 1：dwc2_irq 不屏蔽 HAINTMSK、不 schedule_work，eret 回被打断的代码。CSPLIT 的结果（NAK / NYET / DATA）会再来一次 IRQ 9。'],
         src='dwc2.c:932–973、1069–1078、2023–2026', boot=0,
         set=dict(HCSPLT6=('0x8001c083', 'COMPSPLT = 1：改发 CSPLIT'), HAINTMSK=('0xc0', 'ch6 仍开着')),
         hot=dict(HCSPLT6='irq', HCCHAR6='irq', HAINTMSK='irq', HCTSIZ6='irq'),
         th=dict(irq=('RUNNING：rx_start 写 CHENA → 返回 1 → eret', 1)),
         rec=dict(r0=['complete_split = 1：下一个中断是 CSPLIT 的结果', 'last_issue_frame = 现在的 HFNUM', 'inflight = 1']),
         chg=['r0'],
         qnote=['仍然没有排工单：dwc2_irq_pending 不变，', 'HAINTMSK 的 bit 6 一直开着，', '等 CSPLIT 的结果再进 IRQ 9（→ 6c 或 7）。'],
         arrows=[('T:irq', 'M:r0', RED, 'dwc2_interrupt_rx_start(req)'),
                 ('M:r0', 'R:HCSPLT6', RED, 'HCSPLT6 |= COMPSPLT → 8001c083'),
                 ('M:r0', 'R:HCCHAR6', RED, 'HAINTMSK |= 0x40；HCCHAR6.CHENA')]),
    dict(n='6c', t='6c-1 CSPLIT 拿回 NAK：ch6 自己停下（CHENA 自动清 0），HCINT6 = 0x12 → IRQ 9（这一轮的第 2 次）',
         d=['Hub 把 TT 缓冲里键盘的 NAK 交回。DWC2 收到 NAK 就结束这一相：通道自停，HCCHAR6.CHENA 被硬件清 0，HCINT6 = NAK | CHHLTD = 0x12。',
            '停通道不用软件动手。0x12 & HCINTMSK6 → HAINT bit 6 → & HAINTMSK（6b-3 还开着）→ GINTSTS.HCHINT → IRQ 9 → core 0 → dwc2_irq。'],
         src='dwc2.c:2008–2014', boot=0,
         set=dict(HCINT6=('0x12', 'NAK·CHHLTD：键盘没有新报告，通道已停'), HAINT=('0x40', 'bit 6 ← HCINT6 & HCINTMSK6'),
                  HCCHAR6=('0x010e8808 *', 'CHENA 被硬件清 0：通道停了')),
         hot=dict(HCINT6='hw', HAINT='hw', HCCHAR6='hw'),
         th=dict(irq=('IRQ 9 进来：devintr → gic_iar = 9 → dwc2_irq', 1)),
         rec=dict(r0=['complete_split = 1（等的正是 CSPLIT 的结果）', 'inflight = 1：[0] 还占着 ch6', '']),
         chg=['r0'],
         qnote=['这一帧没有工作项：', '停通道、置 HCINT6、拉中断线都是 DWC2 硬件做的。'],
         arrows=[('R:HAINT', 'T:irq', RED, 'HAINT & HAINTMSK → GINTSTS.HCHINT & GINTMSK → IRQ 9 → core 0')]),
    dict(n='6c2', t='6c-2 dwc2_irq 先试快速路径：0x12 不是 SSPLIT 的 ACK、也不是 CSPLIT 的 NYET → 不接，返回 0',
         d=['dwc2_interrupt_rx_irq_fast 持 usb_lock 读 HCINT6 = 0x12：complete_split = 1 但没有 NYET → 两个分支都不进，不清 HCINT6，返回 consumed = 0。',
            '快速路径只管有微帧时限的中间相。NAK 是这一轮的终点：下一次轮询本来就要等 bInterval（10 ms ≈ 1 tick），在中断里多做什么都抢不到时间。'],
         src='dwc2.c:1040–1093、2023', boot=0,
         set=dict(),
         hot=dict(HCINT6='irq'),
         th=dict(irq=('RUNNING：irq_fast 读 HCINT6 = 0x12 → 返回 0', 1)),
         rec=dict(),
         chg=[],
         qnote=['快速路径只处理 SSPLIT 的 ACK、CSPLIT 的 NYET：', '它们要在几个 125 µs 微帧内接着发。', 'NAK 没有时限，留给 kworker。'],
         arrows=[('T:irq', 'R:HCINT6', RED, 'irq_fast：rd(HCINT6) = 0x12，不是 ACK / NYET → 不清，返回 0'),
                 ('T:irq', 'M:r0', RED, 'complete_split = 1 && !NYET → 不接')]),
    dict(n='6c3', t='6c-3 dwc2_irq 慢路径：关 HAINTMSK bit 6 让中断线落下，置交接位，把 interrupt_rx[0].work 挂进 system_wq',
         d=['HCINT6 原样留着 0x12（结果给 kworker 读）。wr(HAINTMSK, &~0x40)：HAINT & HAINTMSK = 0 → HCHINT 撤销 → 电平中断线落下，不会反复进中断。',
            'dwc2_irq_pending |= 0x40 是交接令牌；schedule_work(&interrupt_rx[0].work) 挂到 system_wq 的 tail 并 wakeup kworker；dwc2_irq 返回，eret。'],
         src='dwc2.c:2027–2066', boot=0,
         set=dict(HAINTMSK=('0x80', 'ch6 被屏蔽：只剩 ch7'), HAINT=('0x40', '还是 1，但被屏蔽了')),
         hot=dict(HAINTMSK='irq', HCINT6='irq'), q=dict(sys=['interrupt_rx[0].work']), chgq=['sys'],
         th=dict(irq=('RUNNING：HAINTMSK &= ~0x40；pending |= 0x40；schedule_work', 1),
                 sys=('RUNNABLE：被 wakeup，等调度器选中（→ 6d）', 1)),
         rec=dict(r0=['[0].work → system_wq', 'complete_split = 1，inflight = 1', 'HCINT6 没清：结果留给 kworker']),
         chg=['r0'],
         qnote=['IRQ 里只做三件事：撤中断线、留交接位、排工单。', '读结果、放开 ch6、排 retry 都在 6d 的 kworker 里，', '它能睡、能 printf、能跑在别的 CPU 上。'],
         arrows=[('T:irq', 'R:HAINTMSK', RED, 'wr(HAINTMSK, rd & ~0x40)：HCHINT 撤销，中断线落下'),
                 ('T:irq', 'M:sch', RED, 'dwc2_irq_pending |= 0x40（交接令牌）'),
                 ('T:irq', 'Q:sys', RED, 'schedule_work(&interrupt_rx[0].work) → wakeup')]),
    dict(n='6d', t='6d system_wq 的 kworker 取出 [0].work：NAK 分支放开 ch6，retry_work 挂回定时链表',
         d=['dwc2_interrupt_urb_work → rx_complete 持 usb_lock：读清 HCINT6 = 0x12 → NAK 分支：不交还 URB，inflight = -1、HCSPLT6 = 0 放开 ch6，',
            'mod_delayed_work(&dwc2_periodic_wq, &retry_work, (8+9)/10 = 1 tick)：retry_work 进 delayed_head。DATA toggle 不翻。'],
         src='dwc2.c:1518、1453–1468；trace3-idle L3–4', boot=0,
         set=dict(HCINT6=('0x0', '读清'), HCSPLT6=('0x00000000', '放开 ch6'), HAINT=('0x00', '')),
         hot=dict(HCINT6='sys', HCTSIZ6='sys', HCSPLT6='sys'), q=dict(sys=[], dly=['interrupt_rx[0].retry_work']),
         run=dict(sys='interrupt_rx[0].work'), chgq=['dly'],
         rec=dict(r0=['NAK：inflight = -1，complete_split = 0', 'retry_work → delayed_head（+1 tick）', 'URB 仍 SUBMITTED：不回调']),
         chg=['r0'], arrows=[('T:sys', 'Q:sys', PURP), ('Q:sys', 'M:r0', PURP), ('T:sys', 'Q:dly', PURP)]),
    dict(n='6e', t='6e 10 ms 后：tick 把 retry_work 送进 dwc2_periodic_wq，pid 8 取出它重新布防 ch6',
         d=['workqueue_timer_tick 摘下到期的 [0].retry_work → queue_work(dwc2_periodic_wq) → 唤醒 pid 8。pid 8 取出它执行 dwc2_interrupt_retry_work：',
            'pending = 1 → schedule_locked → rx_start 写 HCSPLT6 / HCTSIZ6 / HCCHAR6、HAINTMSK |= 0x40，又是 SSPLIT → 回到 6b。空闲键盘每 10 ms 一轮。'],
         src='workqueue.c:244–266；dwc2.c:1368、996、932–970', boot=0,
         set=dict(HCCHAR6=('0x810e8808', 'CHENA：再发 SSPLIT'), HCSPLT6=('0x8000c083', 'SSPLIT'),
                  HCTSIZ6=('0x00080008', 'DATA0（NAK 不翻转）'), HAINTMSK=('0xc0', 'ch6 + ch7')),
         hot=dict(HCCHAR6='per', HCSPLT6='per', HCTSIZ6='per', HAINTMSK='per'), q=dict(dly=[], per=[]),
         run=dict(per='interrupt_rx[0].retry_work.work'),
         th=dict(tick=('到期：摘下 [0].retry_work → queue_work', 1)),
         rec=dict(r0=['pending 1 → 0，inflight = 1', 'SSPLIT 又发出去', '空闲时就在 6b–6e 里转']),
         chg=['r0'], arrows=[('T:tick', 'Q:dly', GREEN), ('Q:dly', 'Q:per', ORANGE), ('T:per', 'Q:per', ORANGE),
                             ('Q:per', 'M:r0', ORANGE), ('M:r0', 'R:HCCHAR6', ORANGE)]),
    dict(n='6f', t='6f 一轮空闲轮询的全貌：定时器管节拍（什么时候问），中断管完成（问完了没、结果是什么）',
         d=['', ''], lg_top=1,
         src='workqueue.c:244；dwc2.c:1370、932、2008、1518', boot=0,
         set=dict(HCINT6=('0x22 → 0x12', '两次完成各置一次：SSPLIT 完、CSPLIT 拿回 NAK'),
                  HAINT=('0x40', '每次完成都置 bit 6 → IRQ 9')),
         hot=dict(HCCHAR6='per', HCSPLT6='irq', HCINT6='hw', HAINT='hw'),
         q=dict(dly=['interrupt_rx[0].retry_work'], per=[], sys=[]), chgq=['dly', 'per', 'sys'],
         th=dict(tick=('节拍源：每 10 ms 扫 delayed_head，到期的搬进目标队列', 1),
                 per=('节拍执行：取 retry_work → 到点重新布防 ch6', 1),
                 irq=('完成通知：每一相做完来一次（SSPLIT 后、CSPLIT 后）', 1),
                 sys=('完成处理：读结果；NAK 就把下一拍挂回定时链表', 1)),
         rec=dict(r0=['节拍：retry_work 每 bInterval（10 ms）一次', '完成：每轮 2 次 IRQ 9（SSPLIT 完、CSPLIT 完）', '有数据时不等节拍：9b 由 usbkbd 立刻重提交']),
         chg=['r0'],
         qnote=['绿 / 橙 = 节拍：什么时候开始问（定时器 → pid 8 → CHENA）', '红 / 紫 = 完成：问完了、结果是什么（通道 → IRQ 9）', 'NAK 后回到节拍；没有节拍，NAK 后只能立刻再问，', '每秒几千次中断，还违反 bInterval。'],
         seq=['a0', 'a1', 'a2', 'a3', 'a4', 'w0', 'p0', 'p1', 'p2', 'w1', 'a5', 'p3', 'p4', 'a6', 'w2', 'p5', 'p6', 'p7',
              'w3', 'a7', 'a8', 'a9', 'a10'],
         arrows=[('T:tick', 'Q:dly:interrupt_rx[0].retry_work', GREEN, '节拍：tick 到期'),
                 ('Q:dly:interrupt_rx[0].retry_work', 'Q:per:interrupt_rx[0].retry_work.work', GREEN, '搬进 dwc2_periodic_wq'),
                 ('T:per', 'Q:per:interrupt_rx[0].retry_work.work', ORANGE, 'pid 8 取出 retry_work'),
                 ('Q:per:interrupt_rx[0].retry_work.work', 'M:r0', ORANGE, 'pending = 1 → schedule_locked'),
                 ('M:r0', 'R:HCCHAR6', ORANGE, 'rx_start：CHENA，开始这一问'),
                 ('R:HAINT', 'T:irq', RED, '完成①：SSPLIT 发完 → IRQ 9'),
                 ('T:irq', 'R:HCSPLT6', RED, '快速路径：等 2 微帧，COMPSPLT + CHENA'),
                 ('R:HAINT', 'T:irq', RED, '完成②：CSPLIT 拿回 NAK → IRQ 9'),
                 ('T:irq', 'Q:sys:interrupt_rx[0].work', RED, 'schedule_work([0].work)'),
                 ('T:sys', 'Q:sys:interrupt_rx[0].work', PURP, 'system_wq 取出：NAK 分支'),
                 ('Q:sys:interrupt_rx[0].work', 'Q:dly:interrupt_rx[0].retry_work', PURP, 'mod_delayed_work(+1 tick) → 回到节拍')]),
    dict(n='7', t='7-1 按下 l：CSPLIT 带回 DATA0 8 字节 → 通道 DMA 写进 kbd->report、自停，HCINT6 = 0x23 → IRQ 9',
         d=['又一轮 6b 之后，TT 交回键盘的 DATA0：00 00 0f 00 00 00 00 00（0x0f = l）。ch6 按 HCDMA6 的总线地址把 8 字节写进 DRAM 里的 kbd->report，',
            '不经 CPU、不经 cache；HCTSIZ6 剩 0、PID 翻成 DATA1；通道自停（CHENA 清 0），HCINT6 = XFERCOMPL | CHHLTD | ACK = 0x23 → 屏蔽链 → IRQ 9。'],
         src='dwc2.c:2008–2014；comm-steps 步骤 7', boot=0,
         set=dict(HCINT6=('0x23', 'XFERCOMPL·CHHLTD·ACK：有数据，通道已停'), HCTSIZ6=('0x40000000 *', '剩 0 B，下个 PID DATA1'),
                  HCSPLT6=('0x8001c083', 'CSPLIT'), HAINT=('0x40', 'bit 6 ← HCINT6 & HCINTMSK6')),
         hot=dict(HCDMA6='dma', HCINT6='hw', HCTSIZ6='hw', HAINT='hw', HCCHAR6='hw'), pkfirst=1,
         th=dict(irq=('IRQ 9 进来：devintr → gic_iar = 9 → dwc2_irq', 1)),
         rec=dict(rep=['00 00 0f 00 00 00 00 00 ← DMA 写进 DRAM', '0x0f = l', 'CPU cache 里可能还是旧值：要 dc ivac']),
         chg=['rep'],
         qnote=['这一帧没有工作项：', '收包、DMA 写内存、停通道、拉中断线', '都是 DWC2 硬件做的。'],
         arrows=[('R:HCDMA6', 'M:rep', GREEN, 'ch6 DMA：8 B 写进 kbd->report（不经 CPU、不经 cache）'),
                 ('R:HAINT', 'T:irq', RED, 'HAINT & HAINTMSK → GINTSTS.HCHINT & GINTMSK → IRQ 9 → core 0')]),
    dict(n='72', t='7-2 dwc2_irq 先试快速路径：complete_split = 1，0x23 里的 ACK 不算 SSPLIT 的 ACK、也没有 NYET → 不接',
         d=['dwc2_interrupt_rx_irq_fast 读 HCINT6 = 0x23：第一个分支要 complete_split == 0，第二个要 NYET，都不满足 → 不清 HCINT6，返回 0。',
            '和 6c-2 一样：数据是这一轮的终点，没有微帧时限。读结果、cache 失效、交还 URB 都留给 kworker。'],
         src='dwc2.c:1040–1093、2023', boot=0,
         hot=dict(HCINT6='irq'),
         th=dict(irq=('RUNNING：irq_fast 读 HCINT6 = 0x23 → 返回 0', 1)),
         qnote=['快速路径只处理 SSPLIT 的 ACK、CSPLIT 的 NYET。', '数据到了也不在中断里读：', '要 dc ivac、翻 toggle、调类驱动回调。'],
         arrows=[('T:irq', 'R:HCINT6', RED, 'irq_fast：rd(HCINT6) = 0x23，complete_split = 1、无 NYET → 返回 0'),
                 ('T:irq', 'M:r0', RED, 'complete_split = 1 → 不是 SSPLIT 相')]),
    dict(n='73', t='7-3 dwc2_irq 慢路径：关 HAINTMSK bit 6、置交接位、把 interrupt_rx[0].work 挂进 system_wq',
         d=['和 6c-3 一模一样：HCINT6 原样留着 0x23；HAINTMSK &= ~0x40 让中断线落下；dwc2_irq_pending |= 0x40；',
            'schedule_work(&interrupt_rx[0].work) → system_wq 的 tail，wakeup 它的 kworker；eret。IRQ 不知道这次是 NAK 还是数据，也不需要知道。'],
         src='dwc2.c:2027–2066', boot=0,
         set=dict(HAINTMSK=('0x80', 'ch6 被屏蔽：只剩 ch7'), HAINT=('0x40', '还是 1，但被屏蔽了')),
         hot=dict(HAINTMSK='irq', HCINT6='irq'), q=dict(sys=['interrupt_rx[0].work']), chgq=['sys'],
         th=dict(irq=('RUNNING：HAINTMSK &= ~0x40；pending |= 0x40；schedule_work', 1),
                 sys=('RUNNABLE：被 wakeup，等调度器选中（→ 8a）', 1)),
         rec=dict(r0=['[0].work → system_wq', 'complete_split = 1，inflight = 1', 'HCINT6 没清：结果留给 kworker']),
         chg=['r0'],
         qnote=['IRQ 只做三件事：撤中断线、留交接位、排工单。', 'NAK（6c）和数据（7）走同一条慢路径，', '分支在 kworker 的 rx_complete 里。'],
         arrows=[('T:irq', 'R:HAINTMSK', RED, 'wr(HAINTMSK, rd & ~0x40)：HCHINT 撤销，中断线落下'),
                 ('T:irq', 'M:sch', RED, 'dwc2_irq_pending |= 0x40（交接令牌）'),
                 ('T:irq', 'Q:sys', RED, 'schedule_work(&interrupt_rx[0].work) → wakeup')]),
    dict(n='8a', t='8a-1 system_wq 的 kworker 取出 [0].work：rx_complete 持 usb_lock 认领结果、读清 HCINT6、算出实收 8 字节',
         d=['dwc2_interrupt_urb_work → dwc2_interrupt_rx_complete：acquire(usb_lock)；inflight 是 [0] 且交接位在 → pending &= ~0x40；',
            'intr = rd(HCINT6) = 0x23，wr(HCINT6, intr) 清掉；不是 SSPLIT ACK、不是 NYET、不是 NAK → left = HCTSIZ6 & 0x7ffff = 0 → result = 8 − 0 = 8。'],
         src='dwc2.c:1518–1529、1393–1474', boot=0,
         set=dict(HCINT6=('0x0', '读后写 1 清除'), HAINT=('0x00', '')),
         hot=dict(HCINT6='sys', HCTSIZ6='sys'), q=dict(sys=[]), run=dict(sys='interrupt_rx[0].work'),
         rec=dict(r0=['intr = 0x23 → 数据分支', 'left = 0 → result = 8', '']),
         chg=['r0'],
         arrows=[('T:sys', 'Q:sys', PURP, '取 head：dwc2_interrupt_urb_work'),
                 ('T:sys', 'M:sch', PURP, 'acquire(usb_lock)；认领交接位：pending &= ~0x40'),
                 ('T:sys', 'R:HCINT6', PURP, 'rd(HCINT6) = 0x23 → wr 清；不是 ACK / NYET / NAK'),
                 ('T:sys', 'R:HCTSIZ6', PURP, 'left = HCTSIZ6 & 0x7ffff = 0 → result = 8')]),
    dict(n='8a2', t='8a-2 还是这个 kworker：dc ivac 让 CPU 看到 DMA 写的 8 字节，翻 toggle，放开 ch6，放锁',
         d=['cache_invalidate_range(report, 8)：dc ivac 丢掉 cache 里的旧行，CPU 再读就从 DRAM 拿到 00 00 0f …；1 个包是奇数 → interrupt_in_toggle ^= 1（下次 DATA1）；',
            'release_locked：inflight = 0、interrupt_rx_inflight = -1、HCSPLT6 = 0；schedule_locked：[1] 没 pending → ch6 空着；release(usb_lock)。数据分支不挂 retry_work。'],
         src='dwc2.c:1475–1510、1027–1034、996–1022', boot=0,
         set=dict(HCSPLT6=('0x00000000', '放开 ch6')),
         hot=dict(HCSPLT6='sys'), run=dict(sys='interrupt_rx[0].work'),
         rec=dict(rep=['dc ivac 后 CPU 读到 00 00 0f …', '', ''],
                  r0=['toggle ^= 1 → 下次 DATA1', 'inflight = 0', '不挂 retry_work：类驱动会重新提交']),
         chg=['rep', 'r0'],
         arrows=[('T:sys', 'M:rep', PURP, 'cache_invalidate_range(report, 8)：dc ivac'),
                 ('T:sys', 'M:r0', PURP, 'packets = 1 → interrupt_in_toggle ^= 1'),
                 ('M:r0', 'R:HCSPLT6', PURP, 'release_locked：HCSPLT6 = 0，inflight = −1'),
                 ('T:sys', 'M:sch', PURP, 'schedule_locked：[1] 不 pending → ch6 空着；release(usb_lock)')]),
    dict(n='8b', t='8b 同一个 kworker 接着 giveback：URB 回调 usbkbd_irq_complete 把 rx_work 挂进 usbkbd_wq',
         d=['放掉 usb_lock 后 usb_hcd_giveback_urb：持 urb->lock 置 IDLE、status 0、actual 8、completing = 1，放锁调 complete(urb)；',
            'usbkbd_irq_complete 只 queue_work(&usbkbd_wq, &kbd->rx_work) 并唤醒它的 kworker；返回后 completing = 0。步骤 9 由那个 kworker 取出 rx_work。'],
         src='usb.c:236–275；usbkbd.c:260–274', boot=0,
         hot={}, q=dict(kbd=['kbd->rx_work']), chgq=['kbd'], run=dict(sys='interrupt_rx[0].work'),
         th=dict(kbd=('被 wakeup(&usbkbd_wq) 叫醒：下一步取 rx_work', 1)),
         rec=dict(urb=['SUBMITTED → IDLE，status 0，actual 8', 'completing = 1 → complete(urb) → 0', 'wakeup(urb)：给 usb_kill_urb']),
         chg=['urb'], arrows=[('T:sys', 'M:urb', PURP), ('T:sys', 'Q:kbd', PURP)]),
    dict(n='9a', t='9a usbkbd_wq 的 kworker 取出 kbd->rx_work：和 previous 做差分 → 控制台 / evdev',
         d=['usbkbd_rx_work 读 kbd->report = 00 00 0f 00 …（8a 里已 dc ivac）：0x0f 不在 previous 里 → 新按下 → hid_to_key[15] = KEY_L，',
            'consoleintr(\'l\') 回显并唤醒 read()；input_report_key(KEY_L, 1) + input_sync → evdev 读者被 wakeup；memmove(previous, report)。不碰寄存器。'],
         src='usbkbd.c:75、95–107、159、237–241', boot=0, hot={}, q=dict(kbd=[]), run=dict(kbd='kbd->rx_work'),
         th=dict(out=('tty 回显 l；evdev：EV_KEY 38 1、EV_SYN', 1)),
         rec=dict(rep=['report 00 00 0f … vs previous 00 × 8', '新键 0x0f → KEY_L，consoleintr(\'l\')', 'memmove(previous, report)']),
         chg=['rep'], arrows=[('T:kbd', 'Q:kbd', GREEN), ('Q:kbd', 'M:rep', GREEN), ('T:kbd', 'T:out', GREEN)]),
    dict(n='9b', t='9b 同一个 rx_work 末尾重提交 URB：ch6 立刻再发 SSPLIT，这次是 DATA1',
         d=['usb_submit_urb(kbd->irq_urb)（usbkbd.c:249）→ dwc2_submit_urb：memset report、pending = 1 → schedule_locked 选中 [0] → rx_start：',
            'HCSPLT6 = 8000c083、HCTSIZ6 = 0x40080008（DATA1，8a 里 toggle 翻过）、HAINTMSK |= 0x40、HCCHAR6.CHENA。数据之后不等 tick。'],
         src='usbkbd.c:249；dwc2.c:1302–1350、996、932–970', boot=0,
         set=dict(HCCHAR6=('0x810e8808', 'CHENA：发 SSPLIT'), HCSPLT6=('0x8000c083', 'SSPLIT'),
                  HCTSIZ6=('0x40080008', 'DATA1·1 包·8 B'), HAINTMSK=('0xc0', 'ch6 + ch7'), HCINT6=('0x0', '')),
         hot=dict(HCCHAR6='kbd', HCSPLT6='kbd', HCTSIZ6='kbd', HAINTMSK='kbd'), run=dict(kbd='kbd->rx_work'),
         rec=dict(urb=['IDLE → SUBMITTED（又归 HCD）', 'dwc2_submit_urb：memset report 0', ''],
                  r0=['pending 1 → 0，inflight = 1', 'toggle = DATA1', '不挂 retry_work：马上再轮询'],
                  rep=['00 × 8（memset + 清 cache）', 'previous = 00 00 0f …（l 按住）', '']),
         chg=['urb', 'r0', 'rep'], arrows=[('T:kbd', 'M:urb', GREEN), ('M:urb', 'M:r0', GREEN), ('M:r0', 'R:HCCHAR6', GREEN)]),
    dict(n='9c', t='9c 松开 l：下一轮带回 DATA1 全 0 → 又是 7 → 8 → 9，这次报告 KEY_L 抬起',
         d=['l 还按着时报告不变，键盘回 NAK（走 6c–6e）；松开后键盘回 DATA1：00 × 8。CSPLIT 带回，HCINT6 = 0x23 → IRQ → system_wq → giveback →',
            'usbkbd_wq：previous 里的 0x0f 不在新报告里 → input_report_key(KEY_L, 0) + input_sync。toggle 翻回 DATA0。'],
         src='usbkbd.c:222–237；comm-steps 步骤 9', boot=0, pkfirst=1,
         set=dict(HCINT6=('0x23', 'XFERCOMPL·CHHLTD·ACK：有数据'), HCTSIZ6=('0x00000000 *', '剩 0 B，下个 PID DATA0'),
                  HCSPLT6=('0x8001c083', 'CSPLIT'), HAINTMSK=('0x80', 'ch6 被屏蔽'), HAINT=('0x40', 'ch6')),
         hot=dict(HCDMA6='dma', HCINT6='irq', HAINTMSK='irq', HAINT='irq'), q=dict(sys=['interrupt_rx[0].work']), chgq=['sys'],
         th=dict(irq=('RUNNING：HAINTMSK &= ~0x40；schedule_work', 1)),
         rec=dict(rep=['00 00 00 00 00 00 00 00 ← DMA', '0x0f 不见了 → KEY_L 抬起', '（8a → 8b → 9a 再走一遍）']),
         chg=['rep'], arrows=[('R:HCDMA6', 'M:rep', GREEN), ('T:irq', 'Q:sys', RED)]),
]
for _st in CQ_STEPS:
    if _st['n'] in ('6c', '7'):
        _st['pkfirst'] = 1
CQ_STEPS += [    dict(n='10a', t='10a 拔出键盘：Hub 状态端点这一轮回 1 字节 0x08，ch7 停下 → IRQ 9 排 hub_interrupt_rx.work',
         d=['键盘拔掉，Hub 置口 3 的 C_CONNECTION。ch7 下一次 IN 拿到 0x08（bit 3 = 口 3 有变化），DMA 进 dwc2_hub_status，HCINT7 = XFERCOMPL | CHHLTD。',
            'dwc2_irq：HAINTMSK &= ~0x80、dwc2_irq_pending |= 0x80，queue_work(&dwc2_hub_wq, &hub_interrupt_rx.work)，唤醒 pid 9。'],
         src='dwc2.c:2056–2068；U1 change=8', boot=0,
         set=dict(HCINT7=('0x03', 'XFERCOMPL·CHHLTD（QEMU 日志 hcint=3）'), HCTSIZ7=('0x00000000 *', '剩 0 B：收到 1 字节'),
                  HAINTMSK=('0x40', 'ch7 被屏蔽'), HAINT=('0x80', 'ch7'),
                  HCINT6=('0x0', ''), HCSPLT6=('0x8000c083', '键盘还在轮询时的值'), HCTSIZ6=('0x00080008', ''),
                  HCCHAR6=('0x810e8808', '')),
         hot=dict(HCINT7='irq', HAINTMSK='irq', HAINT='irq', HCTSIZ7='hw'),
         q=dict(hub=['hub_interrupt_rx.work'], sys=[], kbd=[], per=[], dly=[]), chgq=['hub'],
         th=dict(irq=('RUNNING：HAINTMSK &= ~0x80；queue_work(dwc2_hub_wq)', 1)),
         rec=dict(hub=['dwc2_hub_status[0] = 0x08 ← DMA', 'bit 3 = 口 3 有变化', 'active 仍 = 1，等 kworker 取结果'],
                  rep=['00 × 8（l 早已松开）', '', ''], urb=['SUBMITTED（ch6 还在轮询）', '', ''],
                  r0=['键盘照常 6b–6e 轮询', '拔出后 SSPLIT 拿不到回包', '']),
         sch=['interrupt_rx_inflight = 0 / -1（轮询中）', '', ''],
         chg=['hub'], pkfirst=1,
         arrows=[('R:HCINT7', 'M:hub', RED, 'HCINT7 完成：0x08 已 DMA 进 dwc2_hub_status'),
                 ('T:irq', 'Q:hub', RED, 'queue_work(&dwc2_hub_wq, &hub_interrupt_rx.work)')]),
    dict(n='10b', t='10b pid 9 取出 hub_interrupt_rx.work：读结果、交还 URB，回调把 dwc2_hub_event_work 挂进同一队列',
         d=['dwc2_hub_urb_work → dwc2_hub_interrupt_complete 持 usb_lock：读清 HCINT7、读 HCTSIZ7 → 1 字节，翻 toggle，active = 0；',
            'usb_hcd_giveback_urb → 回调 dwc2_hub_urb_complete：changes = 0x08 ≠ 0 → queue_work(&dwc2_hub_wq, &dwc2_hub_event_work)。'],
         src='dwc2.c:1284、1238–1283、1730–1753', boot=0,
         set=dict(HCINT7=('0x0', '读清'), HAINT=('0x00', '')),
         hot=dict(HCINT7='hub', HCTSIZ7='hub'), q=dict(hub=['dwc2_hub_event_work']), chgq=['hub'],
         run=dict(hub='hub_interrupt_rx.work'),
         rec=dict(hub=['active = 0；URB SUBMITTED → IDLE', 'changes = 0x08', 'dwc2_hub_event_work → dwc2_hub_wq']),
         chg=['hub'],
         arrows=[('T:hub', 'Q:hub', RED, '取 head：dwc2_hub_urb_work'),
                 ('Q:hub', 'M:hub', RED, 'interrupt_complete → giveback → dwc2_hub_urb_complete'),
                 ('M:hub', 'Q:hub', RED, 'queue_work(&dwc2_hub_wq, &dwc2_hub_event_work)')]),
    dict(n='10c', t='10c pid 9 接着取出 dwc2_hub_event_work：ch0 问口 3 的状态 → 已断开',
         d=['dwc2_hub_event_worker 只问位图里点名的口：control(1, 0xa3, GET_STATUS, 0, 3) 走 ch0、CPU 忙等 → 00 01 01 00（wPortStatus 0x0100 只供电，',
            'wPortChange 0x0001 = C_CONNECTION），再 CLEAR_FEATURE(C_PORT_CONNECTION)。连接位图 0xa → 0x2：“hub IRQ change=8 connected=a->2; reprobe”。'],
         src='dwc2.c:1795–1858；U1', boot=0,
         set=dict(HCCHAR0=('0x80408040 *', 'CHENA·addr 1·EP0 IN·mps 64'), HCSPLT0=('0x00000000', '不 split：问的是 Hub'),
                  HCINT0=('0x23 *', 'XFERCOMPL·CHHLTD·ACK：CPU 轮询')),
         hot=dict(HCCHAR0='hub', HCSPLT0='hub', HCINT0='hub'), q=dict(hub=[]), run=dict(hub='dwc2_hub_event_work'),
         rec=dict(ctrl=['setup_buf = a3 00 00 00 03 00 04 00', 'dwc2_hub_port_status ← 00 01 01 00', '口 3：0x0100 只供电，C_CONNECTION'],
                  route=['dwc2_hub_bitmap 0xa → 0x2', '口 3 没设备了 → reprobe', '']),
         chg=['ctrl', 'route'],
         arrows=[('T:hub', 'Q:hub', RED, '取 head：dwc2_hub_event_worker'),
                 ('Q:hub', 'M:ctrl', RED, 'control(1, 0xa3, GET_STATUS, 0, 3)'),
                 ('M:ctrl', 'R:HCCHAR0', RED, 'channel_xfer(0)：CHENA，忙等 HCINT0')]),
    dict(n='10d', t='10d 还在 pid 9：拆旧拓扑——停监视、关 HAINTMSK、注销键盘、停 8 个通道',
         d=['dwc2_hub_monitoring = 0、cancel_delayed_work_sync(&dwc2_hub_retry_work)；持 usb_lock：HAINTMSK = 0、interrupt_rx[] 和 hub_interrupt_rx 清空；',
            'usb_device_unregister(usbH0) → usbkbd_remove → usb_kill_urb（等 completing = 0）；每个通道 CHDIS、HCINTMSK = 0、HCINT 写 0x3fff。'],
         src='dwc2.c:1857–1895', boot=0,
         set=dict(HAINTMSK=('0x00', '全关'), HCCHAR6=('0x00000000 *', 'CHDIS 后已停'), HCSPLT6=('0x00000000', ''),
                  HCCHAR7=('0x00000000 *', 'CHDIS 后已停'), HCINT6=('0x0', ''), HCINT7=('0x0', '')),
         hot=dict(HAINTMSK='hub', HCCHAR6='hub', HCCHAR7='hub'), run=dict(hub='dwc2_hub_event_work'),
         rec=dict(r0=['清空：urb = 0，pending = 0', 'retry_work 不再挂', ''],
                  urb=['usb_kill_urb：置 killed，等 completing = 0', '之后不再回调', 'usbkbd_remove 释放 kbd'],
                  bus=['usb_device_unregister(usbH0)', 'usbkbd_remove：event0 注销', ''],
                  rep=['kbd 已随 usbkbd_remove 释放', '', ''],
                  hub=['dwc2_hub_monitoring = 0', 'hub_interrupt_rx 清空', 'hub_retry_work 已 cancel']),
         sch=['interrupt_rx_inflight = -1', 'dwc2_irq_pending = 0', ''],
         chg=['r0', 'urb', 'bus', 'hub'],
         arrows=[('T:hub', 'R:HAINTMSK', RED, 'wr(HAINTMSK, 0)'),
                 ('T:hub', 'M:bus', RED, 'usb_device_unregister → usbkbd_remove → usb_kill_urb'),
                 ('T:hub', 'M:r0', RED, 'memset(interrupt_rx, 0)'),
                 ('M:r0', 'R:HCCHAR6', RED, 'halt_channel：CHDIS，HCINT 写 0x3fff')]),
    dict(n='10e', t='10e 还在 pid 9：dwc2_init 整树重建——复位根口、重新枚举 Hub；口 3 是空的',
         d=['和步骤 1–2 一样写 GRSTCTL / GUSBCFG / GINTMSK / HPRT0，ch0 枚举 Hub 和口 1 的 LAN7800——区别只是现在跑在 kworker 里，不在启动上下文。',
            '口 3 GET_STATUS = 0x0100：没有设备，“no supported USB child”，ch6 不布防；start_hub_monitor：hub_retry_work → delayed_head（26 tick）。'],
         src='dwc2.c:1895、2177–、1757–1790；U2–U21', boot=0,
         set=dict(HPRT0=('0x0000100f', '复位后又是高速使能'), HCINT0=('0x23 *', 'ch0 重新枚举 Hub'),
                  HCSPLT0=('0x00000000', '口 3 空：不再 split')),
         hot=dict(HPRT0='hub', HCCHAR0='hub', HCINT0='hub'), q=dict(dly=['dwc2_hub_retry_work']), chgq=['dly'],
         run=dict(hub='dwc2_hub_event_work'),
         rec=dict(route=['usb_route[] 重建：只有 Hub、LAN7800', '口 3：无设备', ''],
                  ctrl=['ctrl_buf ← Hub / LAN7800 的描述符', '', ''],
                  hub=['usb_fill_int_urb(dwc2_hub_urb, …)', 'dwc2_hub_monitoring = 1', 'ch7 等 hub_retry 到期']),
         chg=['route', 'ctrl', 'hub'],
         arrows=[('T:hub', 'R:HPRT0', RED, 'dwc2_init：wr(HPRT0, PWR | RST)'),
                 ('T:hub', 'M:ctrl', RED, 'control()：重新枚举 Hub（同步骤 2）'),
                 ('T:hub', 'Q:dly', RED, 'start_hub_monitor → mod_delayed_work(hub_retry_work, 26)')]),
    dict(n='10f', t='10f 26 tick 后 pid 9 取出 dwc2_hub_retry_work 布防 ch7：只剩 ch7 在轮询',
         d=['和 6a 一样：tick 摘下到期项 → dwc2_hub_wq → dwc2_hub_retry_worker → usb_submit_urb(dwc2_hub_urb) → 写 HCCHAR7、HAINTMSK = 0x80。',
            '第一次中断 HCINT7 = 0x12（NAK）。interrupt_rx[] 为空，ch6 不再布防：HAINTMSK 只有 bit 7。'],
         src='U22–U23；trace2 L810–811', boot=0,
         set=dict(HCCHAR7=('0x804c8801', 'CHENA·addr 1·EP1 IN·中断·mps 1'), HAINTMSK=('0x80', '只开 ch7'),
                  HCINT7=('0x12', 'NAK：口没有新变化'), HCTSIZ7=('0x80080001', 'L811')),
         hot=dict(HCCHAR7='hub', HAINTMSK='hub', HCINT7='hw'), q=dict(dly=[], hub=[]), run=dict(hub='dwc2_hub_retry_work.work'),
         th=dict(tick=('到期：摘下 dwc2_hub_retry_work → queue_work', 1)),
         rec=dict(hub=['active = 1，dwc2_hub_urb SUBMITTED', '等口变化', '']),
         chg=['hub'],
         arrows=[('T:tick', 'Q:dly', GREEN, 'workqueue_timer_tick：到期'),
                 ('Q:dly', 'Q:hub', ORANGE, 'queue_work(dwc2_hub_wq)'),
                 ('T:hub', 'Q:hub', RED, '取 head：dwc2_hub_retry_worker'),
                 ('Q:hub', 'M:hub', RED, 'usb_submit_urb(dwc2_hub_urb)'),
                 ('M:hub', 'R:HCCHAR7', RED, 'dwc2_hub_interrupt_start：CHENA')]),
    dict(n='11a', t='11a 插回键盘：ch7 带回 0x08 → IRQ → pid 9 先取 hub_interrupt_rx.work、再取 dwc2_hub_event_work',
         d=['和 10a–10c 一样：ch7 DATA 0x08 → HCINT7 → IRQ → dwc2_hub_wq；pid 9 取 hub_interrupt_rx.work 交还 URB，回调挂上 dwc2_hub_event_work，',
            '接着取它：GET_STATUS(口 3) = 01 03 01 00（0x0301 连接·供电·低速，C_CONNECTION），连接位图 0x2 → 0xa → reprobe。'],
         src='dwc2.c:1238–1283、1730–1858；P1', boot=0,
         set=dict(HAINTMSK=('0x00', 'ch7 被屏蔽'), HCINT7=('0x0', '已读清'), HCCHAR0=('0x80408040 *', 'CHENA·addr 1·EP0 IN'),
                  HCINT0=('0x23 *', '')),
         hot=dict(HCINT7='hub', HCTSIZ7='hub', HCCHAR0='hub', HCINT0='hub'), run=dict(hub='dwc2_hub_event_work'),
         rec=dict(hub=['dwc2_hub_status[0] = 0x08', 'changes = 0x08 → dwc2_hub_event_work', ''],
                  ctrl=['dwc2_hub_port_status ← 01 03 01 00', '口 3：0x0301 连接·供电·低速', ''],
                  route=['dwc2_hub_bitmap 0x2 → 0xa', '→ reprobe：整树重建', '']),
         chg=['hub', 'ctrl', 'route'], pkfirst=1,
         arrows=[('T:irq', 'Q:hub', RED, 'queue_work(&hub_interrupt_rx.work)'),
                 ('T:hub', 'Q:hub', RED, '取 head：urb_work，接着取 event_work'),
                 ('Q:hub', 'M:hub', RED, 'giveback → dwc2_hub_urb_complete'),
                 ('Q:hub', 'M:ctrl', RED, 'control(1, 0xa3, GET_STATUS, 0, 3)')]),
    dict(n='11b', t='11b 还在 pid 9：拆旧拓扑 + dwc2_init 重建，这次口 3 有键盘 → 再走一遍步骤 1–5，回到 6a',
         d=['10d 的拆除、10e 的重建，再加上口 3 复位 → split 枚举键盘（步骤 3）→ usb_device_register → usbkbd_probe → usb_submit_urb → 布防 ch6（步骤 4–5）。',
            '全部在 pid 9 里同步执行（开机时这些是在 do_initcalls 里做的）；末尾 start_hub_monitor 把 hub_retry_work 挂进 delayed_head → 回到 6a。'],
         src='dwc2.c:1857–1895、2177–；P2–P106', boot=0,
         set=dict(HCSPLT0=('0x8000c083', 'split 枚举键盘'), HCCHAR0=('0x01020008', 'addr 4·EP0·低速·mps 8'), HCINT0=('0x22', ''),
                  HCCHAR6=('0x810e8808', 'CHENA·addr 4·EP1 IN'), HCSPLT6=('0x8000c083', 'SSPLIT'), HCTSIZ6=('0x00080008', 'DATA0·8 B'),
                  HAINTMSK=('0x40', '只开 ch6（ch7 等 retry）'), HCCHAR7=('0x00000000 *', '等 hub_retry 到期')),
         hot=dict(HCSPLT0='hub', HCCHAR6='hub', HCSPLT6='hub', HAINTMSK='hub'), q=dict(dly=['dwc2_hub_retry_work']), chgq=['dly'],
         run=dict(hub='dwc2_hub_event_work'),
         rec=dict(route=['usb_route[4] = {hub 1, 口 3, 低速}', '键盘又是 addr 4', ''],
                  bus=['usbH0 重新注册 → usbkbd_probe', 'usbkbd_wq 是开机时建的，还在', ''],
                  r0=['pending 1 → 0，inflight = 1', '新 URB，toggle DATA0', ''],
                  urb=['新 URB：IDLE → SUBMITTED', 'complete = usbkbd_irq_complete', ''],
                  rep=['新 kbd->report：00 × 8', 'HCDMA6 指向它', ''],
                  hub=['dwc2_hub_monitoring = 1', 'ch7 等 hub_retry 到期', '']),
         sch=['interrupt_rx_inflight = 0（[0] 占 ch6）', 'interrupt_rx_rotate = 1', 'dwc2_irq_pending = 0'],
         chg=['route', 'bus', 'r0', 'urb', 'rep', 'hub'],
         arrows=[('T:hub', 'M:route', RED, 'dwc2_init → 口 3 复位、split 枚举键盘'),
                 ('T:hub', 'M:bus', RED, 'usb_device_register → usbkbd_probe'),
                 ('T:hub', 'M:r0', RED, 'usb_submit_urb → dwc2_submit_urb'),
                 ('M:r0', 'R:HCCHAR6', RED, 'rx_start：CHENA'),
                 ('T:hub', 'Q:dly', RED, 'start_hub_monitor → mod_delayed_work(26)')]),
]
CQ_ALBL = {
    '0': ['init_workqueue(&usbkbd_wq, 1)', 'init_workqueue(&dwc2_periodic_wq, 1)', 'init_workqueue(&dwc2_hub_wq, 1) + init_work'],
    '1': ['wr(GINTMSK, HCHINT)', 'wr(HPRT0, PWR | RST) … 读回 0x100f'],
    '2': ['get_device_descriptor → control()', 'channel_xfer(0)：HCDMA0 = setup_buf，CHENA', 'HCINT0 完成：ctrl_buf ← 12 01 00 02 …'],
    '3': ['usb_route[0] = {hub 1, 口 3, 低速}', 'HCSPLT0 = 8000c083', 'HCINT0 = 0x22（SSPLIT ACK）/ CSPLIT 数据'],
    '4': ['usb_device_register → usb_match → usbkbd_probe'],
    '5': ['usb_submit_urb → dwc2_submit_urb：pending = 1', 'rx_start：写 HCSPLT6 / HCDMA6 / HCTSIZ6，CHENA',
          'mod_delayed_work(&dwc2_hub_wq, &hub_retry_work, 26)'],
    '6a': ['workqueue_timer_tick：到期', 'queue_work(dwc2_hub_wq)', '取 head：dwc2_hub_retry_worker', 'usb_submit_urb(dwc2_hub_urb)',
           'dwc2_hub_interrupt_start：CHENA'],
    '6d': ['取 head：dwc2_interrupt_urb_work', 'rx_complete：NAK → release ch6', 'mod_delayed_work(&dwc2_periodic_wq, &retry_work, 1)'],
    '6e': ['workqueue_timer_tick：到期', 'queue_work(dwc2_periodic_wq)', '取 head：dwc2_interrupt_retry_work', 'pending = 1 → schedule_locked',
           'rx_start：CHENA'],
    '8b': ['usb_hcd_giveback_urb → complete(urb)', 'usbkbd_irq_complete → queue_work(&usbkbd_wq, &rx_work)'],
    '9a': ['取 head：usbkbd_rx_work', '读 report，与 previous 差分', "consoleintr('l')；input_report_key(KEY_L, 1)"],
    '9b': ['usb_submit_urb(kbd->irq_urb)', 'dwc2_submit_urb：pending = 1 → schedule_locked', 'rx_start：HCTSIZ6 = DATA1，CHENA'],
    '9c': ['DMA 8 B：00 00 00 00 00 00 00 00', 'schedule_work(&interrupt_rx[0].work)'],
}
for _st in CQ_STEPS:
    for _j, _lb in enumerate(CQ_ALBL.get(_st['n'], [])):
        if len(_st['arrows'][_j]) == 3:
            _st['arrows'][_j] = _st['arrows'][_j] + (_lb,)
for _st in CQ_STEPS:                      # the channel halts itself after every phase: CHENA drops to 0
    if _st['n'] in ('6b', '7', '9c'):
        _st.setdefault('set', {})['HCCHAR6'] = ('0x010e8808 *', 'CHENA 被硬件清 0：通道停了')
    if _st['n'] == '6b3':
        _st.setdefault('set', {})['HCCHAR6'] = ('0x810e8808', 'CHENA：发 CSPLIT')
CQ_SCH = {'5': ['interrupt_rx_inflight = 0（[0] 占 ch6）', 'interrupt_rx_rotate = 1', 'dwc2_irq_pending = 0'],
          '6c3': ['dwc2_irq_pending |= 0x40（交接令牌）', 'interrupt_rx_inflight = 0（[0] 仍占 ch6）', 'HAINTMSK bit 6 关：只排一次工单'],
          '6d': ['interrupt_rx_inflight = -1（ch6 空）', 'dwc2_irq_pending bit 6 清零', '[1] 若 pending：这时接手 ch6'],
          '6e': ['interrupt_rx_inflight = 0', 'interrupt_rx_rotate = 1', ''],
          '73': ['dwc2_irq_pending |= 0x40（交接令牌）', 'interrupt_rx_inflight = 0（[0] 仍占 ch6）', 'HAINTMSK bit 6 关：只排一次工单'],
          '8a': ['dwc2_irq_pending bit 6 清零（kworker 认领）', 'interrupt_rx_inflight = 0', ''],
          '8a2': ['interrupt_rx_inflight = -1（ch6 空）', 'schedule_locked：[1] 不 pending', '[1] 若 pending：这时接手 ch6'],
          '9b': ['interrupt_rx_inflight = 0', 'interrupt_rx_rotate = 1', ''],
          '9c': ['dwc2_irq_pending |= 0x40', 'interrupt_rx_inflight = 0', '']}
for _st in CQ_STEPS:
    if _st['n'] in CQ_SCH:
        _st['sch'] = CQ_SCH[_st['n']]


# --------------------------------------------------------------------------- wire packets for the queue view
def crc5(v, n):
    c = 0x1f
    for i in range(n):
        c = ((c >> 1) ^ 0x14) if ((c ^ (v >> i)) & 1) else c >> 1
    return c ^ 0x1f


def crc16(bs):
    c = 0xffff
    for x in bs:
        for i in range(8):
            c = ((c >> 1) ^ 0xa001) if ((c ^ (x >> i)) & 1) else c >> 1
    c ^= 0xffff
    return f'{c & 0xff:02x} {c >> 8:02x}'


assert crc5(0, 11) == 0x02 and crc5(1, 11) == 0x1d and crc16([0x80, 6, 0, 1, 0, 0, 0x40, 0]) == 'dd 94'


def P_tok(lane, pid, addr, ep, reg='', who='主机'):
    return (lane, 'd', f'{pid}', f'ADDR {addr} · ENDP {ep} · CRC5 {crc5(addr | ep << 7, 11):05b}', reg, who)


def P_spl(lane, sc, et, reg=''):
    v = 1 | sc << 7 | 3 << 8 | 1 << 15 | et << 17
    return (lane, 'd', 'CSPLIT' if sc else 'SSPLIT', f'Hub 1 · SC {sc} · 口 3 · S 1 · ET {et:02b} · CRC5 {crc5(v, 19):05b}',
            reg, '主机')


def P_dat(lane, d, pid, hexs, reg='', who=''):
    bs = [int(x, 16) for x in hexs.split()] if hexs else []
    txt = (' '.join(f'{x:02x}' for x in bs) if bs else '0 字节') + (f' · CRC16 {crc16(bs)}')
    return (lane, d, f'{pid}（{len(bs)} B）', txt, reg, who)


def P_hs(lane, d, pid, reg='', who=''):
    return (lane, d, pid, '只有 SYNC · PID · EOP', reg, who)


def P_sig(lane, d, name, txt, reg='', who=''):
    return (lane, d, name, txt, reg, who)


CQ_PK = {
    '1': [P_sig('hs', 'd', 'SE0 复位', 'D+ D− 都拉低 50 ms', '写 HPRT0.PRTRST = 1', '主机'),
          P_sig('hs', 'u', 'Chirp K', 'Hub 拉 D−：我能跑高速', '', 'Hub'),
          P_sig('hs', 'd', 'K J K J …', '主机回 chirp → 两边进高速', '清 PRTRST → HPRT0 = 0x100f', '主机'),
          P_sig('hs', 'd', 'SOF', 'Frame 11 位 · 每 125 µs 一个', 'HFNUM 跟着加 1', '主机')],
    '2': [P_tok('hs', 'SETUP', 0, 0, 'HCTSIZ0 PID=SETUP · HCCHAR0.CHENA'),
          P_dat('hs', 'd', 'DATA0', '80 06 00 01 00 00 08 00', 'DMA 读 HCDMA0 → setup_buf', '主机'),
          P_hs('hs', 'u', 'ACK', '→ HCINT0 XFERCOMPL·CHHLTD', 'Hub'),
          P_tok('hs', 'IN', 0, 0, '重写 HCTSIZ0 PID=DATA1 · CHENA'),
          P_dat('hs', 'u', 'DATA1', '12 01 00 02 09 00 02 40', 'DMA 写 ctrl_buf（trace2 L14）', 'Hub'),
          P_hs('hs', 'd', 'ACK', 'DWC2 自动回 → HCINT0 0x23', '主机'),
          P_tok('hs', 'OUT', 0, 0, '状态阶段：HCTSIZ0 0 B'),
          P_dat('hs', 'd', 'DATA1', '', '', '主机'),
          P_hs('hs', 'u', 'ACK', '→ HCINT0：control() 返回', 'Hub')],
    '3': [P_spl('hs', 0, 0, 'HCSPLT0 = 8000c083'),
          P_tok('hs', 'SETUP', 0, 0, 'HCCHAR0.CHENA'),
          P_dat('hs', 'd', 'DATA0', '80 06 00 01 00 00 08 00', 'HCDMA0 → setup_buf', '主机'),
          P_hs('hs', 'u', 'ACK', 'Hub 收下 → HCINT0 = 0x22（L730）', 'Hub'),
          P_tok('ls', 'SETUP', 0, 0, 'TT 代主机发（1.5 Mb/s）', 'TT'),
          P_dat('ls', 'd', 'DATA0', '80 06 00 01 00 00 08 00', '', 'TT'),
          P_hs('ls', 'u', 'ACK', '键盘收下 → 存进 TT 缓冲', '键盘'),
          P_spl('hs', 1, 0, 'HCSPLT0 b16 → 8001c083 · CHENA'),
          P_tok('hs', 'SETUP', 0, 0, ''),
          P_hs('hs', 'u', 'ACK', 'TT 交回结果 → HCINT0 XFERCOMPL', 'Hub')],
    '5': [P_spl('hs', 0, 3, 'HCSPLT6 = 8000c083'),
          P_tok('hs', 'IN', 4, 1, 'HCCHAR6.CHENA 一置位就发'),
          P_sig('hs', 'u', '（无握手）', '周期 SSPLIT 不回 ACK', 'DWC2 自置 HCINT6 = 0x22', 'Hub')],
    '6a': [P_tok('hs', 'IN', 1, 1, 'HCCHAR7.CHENA（Hub 高速，不 split）'),
           P_hs('hs', 'u', 'NAK', '口没变化 → HCINT7 = 0x12（L811）', 'Hub')],
    '6b': [P_spl('hs', 0, 3, 'HCSPLT6 = 8000c083（上一步写好）'),
           P_tok('hs', 'IN', 4, 1, 'HCCHAR6.CHENA：通道自己发'),
           P_sig('hs', 'u', '（无握手）', '周期 SSPLIT 不回 ACK', 'DWC2 自置 HCINT6 = 0x22', 'DWC2')],
    '6b2': [P_tok('ls', 'IN', 4, 1, 'TT 在低速帧里代问', 'TT'),
            P_hs('ls', 'u', 'NAK', '键盘没新报告 → TT 缓冲记下', '键盘')],
    '6b3': [P_spl('hs', 1, 3, 'HCSPLT6 = 8001c083（irq 写）'),
            P_tok('hs', 'IN', 4, 1, 'HCCHAR6.CHENA（满 2 微帧后）')],
    '6c': [P_hs('hs', 'u', 'NAK', 'TT 交回键盘的 NAK → HCINT6 = 0x12', 'Hub')],
    '6f': [P_spl('hs', 0, 3, '节拍：HCSPLT6 = 8000c083'),
           P_tok('hs', 'IN', 4, 1, 'HCCHAR6.CHENA（pid 8 写）'),
           P_sig('hs', 'u', '（无握手）', '周期 SSPLIT 不回 ACK', '完成①：HCINT6 = 0x22', 'DWC2'),
           P_tok('ls', 'IN', 4, 1, 'TT 代问', 'TT'),
           P_hs('ls', 'u', 'NAK', '键盘没新报告', '键盘'),
           P_spl('hs', 1, 3, 'irq 写 HCSPLT6 = 8001c083'),
           P_tok('hs', 'IN', 4, 1, 'HCCHAR6.CHENA（irq 写）'),
           P_hs('hs', 'u', 'NAK', '完成②：HCINT6 = 0x12', 'Hub')],
    '6e': [P_spl('hs', 0, 3, 'HCSPLT6 = 8000c083（pid 8 写）'),
           P_tok('hs', 'IN', 4, 1, 'HCCHAR6.CHENA'),
           P_sig('hs', 'u', '（无握手）', '周期 SSPLIT 不回 ACK', 'HCINT6 = 0x22 → 回 6b', 'DWC2')],
    '7': [P_spl('hs', 0, 3, '又一轮 SSPLIT（6b）'),
          P_tok('hs', 'IN', 4, 1, ''),
          P_tok('ls', 'IN', 4, 1, 'TT 代问', 'TT'),
          P_dat('ls', 'u', 'DATA0', '00 00 0f 00 00 00 00 00', '0x0f = l', '键盘'),
          P_hs('ls', 'd', 'ACK', 'TT 回键盘 → 键盘翻到 DATA1', 'TT'),
          P_spl('hs', 1, 3, 'HCSPLT6 = 8001c083'),
          P_tok('hs', 'IN', 4, 1, ''),
          P_dat('hs', 'u', 'DATA0', '00 00 0f 00 00 00 00 00', 'DMA 写 HCDMA6 → HCINT6 = 0x23', 'Hub')],
    '9b': [P_spl('hs', 0, 3, 'HCSPLT6 = 8000c083（rx_work 里写）'),
           P_tok('hs', 'IN', 4, 1, 'HCCHAR6.CHENA'),
           P_sig('hs', 'u', '（无握手）', '周期 SSPLIT 不回 ACK', 'HCINT6 = 0x22 → IRQ 快速路径', 'DWC2'),
           P_tok('ls', 'IN', 4, 1, 'TT 代问', 'TT'),
           P_hs('ls', 'u', 'NAK', 'l 还按着、报告没变', '键盘'),
           P_spl('hs', 1, 3, 'HCSPLT6 = 8001c083'),
           P_tok('hs', 'IN', 4, 1, ''),
           P_hs('hs', 'u', 'NAK', '→ HCINT6 = 0x12：走 6c–6e', 'Hub')],
    '9c': [P_tok('ls', 'IN', 4, 1, 'TT 代问（又一轮 SSPLIT 之后）', 'TT'),
           P_dat('ls', 'u', 'DATA1', '00 00 00 00 00 00 00 00', '全 0 = 都松开了', '键盘'),
           P_hs('ls', 'd', 'ACK', 'TT 回键盘 → 键盘翻到 DATA0', 'TT'),
           P_spl('hs', 1, 3, 'HCSPLT6 = 8001c083'),
           P_tok('hs', 'IN', 4, 1, ''),
           P_dat('hs', 'u', 'DATA1', '00 00 00 00 00 00 00 00', 'DMA 写 HCDMA6 → HCINT6 = 0x23', 'Hub')],
    '10a': [P_tok('hs', 'IN', 1, 1, 'HCCHAR7.CHENA（每 ~260 ms 一次）'),
            P_dat('hs', 'u', 'DATA0', '08', 'DMA 写 dwc2_hub_status → HCINT7 完成', 'Hub'),
            P_hs('hs', 'd', 'ACK', 'DWC2 自动回', '主机')],
    '10c': [P_tok('hs', 'SETUP', 1, 0, 'HCTSIZ0 PID=SETUP · HCCHAR0.CHENA'),
            P_dat('hs', 'd', 'DATA0', 'a3 00 00 00 03 00 04 00', 'GET_STATUS(口 3)，setup_buf', '主机'),
            P_hs('hs', 'u', 'ACK', '→ HCINT0', 'Hub'),
            P_tok('hs', 'IN', 1, 0, ''),
            P_dat('hs', 'u', 'DATA1', '00 01 01 00', 'wPortStatus 0100 · wChange 0001', 'Hub'),
            P_hs('hs', 'd', 'ACK', 'DWC2 自动回', '主机'),
            P_tok('hs', 'OUT', 1, 0, '状态阶段'),
            P_dat('hs', 'd', 'DATA1', '', '', '主机'),
            P_hs('hs', 'u', 'ACK', '→ control() 返回', 'Hub')],
    '10e': [P_sig('hs', 'd', 'SE0 复位', 'D+ D− 都拉低 50 ms', '写 HPRT0.PRTRST', '主机'),
            P_sig('hs', 'u', 'Chirp K', 'Hub：我能跑高速', '', 'Hub'),
            P_sig('hs', 'd', 'K J K J …', '两边进高速', 'HPRT0 = 0x100f', '主机'),
            P_sig('hs', 'd', 'SOF', '每 125 µs', 'HFNUM 重新计数', '主机'),
            P_tok('hs', 'SETUP', 0, 0, '重新枚举 Hub（同步骤 2）')],
    '10f': [P_tok('hs', 'IN', 1, 1, 'HCCHAR7.CHENA'),
            P_hs('hs', 'u', 'NAK', '口没变化 → HCINT7 = 0x12', 'Hub')],
    '11a': [P_tok('hs', 'IN', 1, 1, 'HCCHAR7.CHENA'),
            P_dat('hs', 'u', 'DATA1', '08', '口 3 变化 → HCINT7 完成', 'Hub'),
            P_hs('hs', 'd', 'ACK', 'DWC2 自动回', '主机'),
            P_tok('hs', 'SETUP', 1, 0, 'pid 9：control()'),
            P_dat('hs', 'd', 'DATA0', 'a3 00 00 00 03 00 04 00', 'GET_STATUS(口 3)', '主机'),
            P_hs('hs', 'u', 'ACK', '', 'Hub'),
            P_tok('hs', 'IN', 1, 0, ''),
            P_dat('hs', 'u', 'DATA1', '01 03 01 00', '0x0301 连接·供电·低速', 'Hub'),
            P_hs('hs', 'd', 'ACK', '', '主机')],
    '11b': [P_sig('hs', 'd', 'SE0 复位', '根口复位（同 10e）', 'HPRT0', '主机'),
            P_spl('hs', 0, 0, 'HCSPLT0 = 8000c083：枚举键盘'),
            P_tok('hs', 'SETUP', 0, 0, '同步骤 3'),
            P_tok('ls', 'SETUP', 0, 0, 'TT 代发', 'TT'),
            P_hs('ls', 'u', 'ACK', '键盘收下', '键盘'),
            P_spl('hs', 0, 3, 'HCSPLT6 = 8000c083：布防 ch6'),
            P_tok('hs', 'IN', 4, 1, 'HCCHAR6.CHENA → 回到 6b')],
}
CQ_PK_NOTE = {
    '0': '线上没有包：只有软件初始化', '4': '线上没有包：总线 match / probe 是纯软件',
    '3': '只画 GET_DESCRIPTOR 的 SETUP 阶段；数据阶段同样 SSPLIT → 低速 IN / DATA / ACK → CSPLIT 取回 12 01 10 01 …',
    '5': '之前的 SET_PROTOCOL / SET_IDLE 走 ch0，包和步骤 3 一样；这里是 ch6 第一次发出去的包',
    '6d': '软件：ch6 空着（CHENA = 0）；ch7 仍按 Hub 端点周期 IN → NAK', '8a': '软件：ch6 已放开，线上没有键盘的包',
    '8b': '软件：线上没有键盘的包', '6f': 'P1–P3 由节拍发起（pid 8 写 CHENA），P6–P8 由完成发起（IRQ 快速路径写 CHENA）', '8a2': '软件：ch6 已放开，线上没有键盘的包', '9a': '软件：rx_work 只读内存里的 report，线上没有键盘的包',
    '9b': '重提交后立即发出；l 还按着时这一轮是 NAK（之后走 6c–6e，每 10 ms 一轮）',
    '9c': '只画松开后那一轮带数据的部分；它前面的 SSPLIT + IN 同 6b',
    '10b': '软件：kworker 读寄存器、交还 URB，线上没有新包', '10c': 'CLEAR_FEATURE(C_PORT_CONNECTION) 也是一次 ch0 控制传输：SETUP 23 01 10 00 03 00 00 00 + 状态阶段',
    '10d': '软件：通道全停，线上只剩 SOF', '10e': '之后 ch0 枚举 Hub 和 LAN7800 的包同步骤 2；口 3 GET_STATUS = 00 01 00 00',
    '11a': '状态阶段 OUT 0 B 和 CLEAR_FEATURE 略', '11b': '只挑几个包：完整序列就是步骤 1、2、3、5',
    '7': '周期 CSPLIT 带回数据时主机不回握手；低速段的 ACK 是 TT 替主机回给键盘的'}
CQ_DEV = {
    '0': dict(hub=['未上电', '—', 'TT 空'], kbd=['未上电', '—', '—', '—']),
    '1': dict(hub=['供电、复位完：高速 Default，addr 0', '口 3 还没供电', 'TT 空']),
    '2': dict(hub=['Configured，addr 1，4 个口，多 TT', '各口 PORT_POWER', 'TT 空'],
              kbd=['口 3 供电：Powered（低速，D− 上拉）', 'addr 0', '—', '—']),
    '3': dict(hub=['addr 1，Configured', '口 3 wPortStatus 0x0303：连接·使能·低速', 'TT 缓冲：中转控制事务'],
              kbd=['Configured', 'addr 4，EP0 mps 8', '配置 1；协议默认 report', 'EP1 IN 未启用']),
    '5': dict(hub=['addr 1，Configured', '口 3 0x0303', 'TT：收下周期 SSPLIT（ET 11），排到低速帧'],
              kbd=['Configured', 'addr 4', 'SET_PROTOCOL 0（boot）· SET_IDLE 0', 'EP1 IN：DATA0，等 IN']),
    '6a': dict(hub=['addr 1：EP1 IN 状态端点被轮询', '口都没变化：回 NAK', 'TT 同上']),
    '6b': dict(hub=['addr 1', '口 3 0x0303', 'TT：收下 SSPLIT，排进低速周期调度'], kbd=['Configured', 'addr 4', 'boot · idle 0', 'EP1：等 IN']),
    '6f': dict(hub=['addr 1', '口 3 0x0303', 'TT：收下 SSPLIT → 问键盘 → CSPLIT 交回 NAK'],
               kbd=['Configured', 'addr 4', 'boot · idle 0', 'EP1：没变化 → NAK']),
    '6b2': dict(hub=['addr 1', '口 3 0x0303', 'TT：低速线上替主机问键盘，记下 NAK'], kbd=['Configured', 'addr 4', 'boot · idle 0', 'EP1：没变化 → NAK']),
    '6b3': dict(hub=['addr 1', '口 3 0x0303', 'TT：CSPLIT 来了 → 交出缓冲里的 NAK']),
    '6c': dict(hub=['addr 1', '口 3 0x0303', 'TT：CSPLIT 取走 NAK，缓冲清空']),
    '6e': dict(hub=['addr 1', '口 3 0x0303', 'TT：又收下一个 IN 请求']),
    '7': dict(hub=['addr 1', '口 3 0x0303', 'TT：存下 8 B → CSPLIT 交回'],
              kbd=['Configured', 'addr 4', 'boot · idle 0', 'EP1：扫到 l，回 DATA0 → 收 ACK 翻 DATA1']),
    '8a': dict(hub=['addr 1', '口 3 0x0303', 'TT 空']),
    '9b': dict(hub=['addr 1', '口 3 0x0303', 'TT：替主机问键盘，记下 NAK'],
               kbd=['Configured', 'addr 4', 'boot · idle 0', 'EP1：DATA1 待发；l 按着、报告没变 → NAK']),
    '10a': dict(hub=['addr 1：状态端点回 0x08', '口 3 0x0100：只供电；C_CONNECTION = 1', 'TT：口 3 没设备了'],
                kbd=['已拔出', '—', '—', '—']),
    '10c': dict(hub=['addr 1', '口 3 0x0100 → CLEAR_FEATURE 清 C_CONNECTION', 'TT 空']),
    '10e': dict(hub=['重新枚举：Configured，addr 1', '口 3 0x0100：空', 'TT 空']),
    '10f': dict(hub=['addr 1：状态端点被轮询', '口都没变化：回 NAK', 'TT 空']),
    '11a': dict(hub=['addr 1：状态端点回 0x08', '口 3 0x0301：连接·供电·低速；C_CONNECTION', 'TT 空'],
                kbd=['插上：Powered（低速，D− 上拉）', 'addr 0', '—', '—']),
    '11b': dict(hub=['addr 1', '口 3 0x0303：使能·低速', 'TT：先中转控制事务，再收周期 SSPLIT'],
                kbd=['Configured', 'addr 4', 'SET_PROTOCOL 0 · SET_IDLE 0', 'EP1 IN：DATA0，等 IN']),
    '9c': dict(hub=['addr 1', '口 3 0x0303', 'TT：存下 8 B 全 0 → CSPLIT 交回'],
               kbd=['Configured', 'addr 4', 'boot · idle 0', 'EP1：松开 → 回 DATA1 全 0，收 ACK 翻 DATA0']),
}


CQ_CHAN = [('g', '全局 + 根口', ['GINTMSK', 'HPRT0', 'HFNUM', 'HAINTMSK', 'HAINT']),
           ('0', 'ch0 · 控制传输 EP0 · 不开中断，CPU 忙等', ['HCCHAR0', 'HCSPLT0', 'HCINT0']),
           ('6', 'ch6 · 中断 IN · 键盘 EP1（split 经 TT）', ['HCCHAR6', 'HCSPLT6', 'HCTSIZ6', 'HCINT6', 'HCDMA6']),
           ('7', 'ch7 · 中断 IN · Hub 状态端点 EP1', ['HCCHAR7', 'HCINT7', 'HCTSIZ7'])]
CH_C = {'busy': BLUE, 'poll': GREEN, 'halt': RED, 'idle': GREY, 'off': GREY}
CQ_CHST = {
    '0': {'0': ('空闲', 'idle'), '6': ('空闲：还没分配', 'idle'), '7': ('空闲：还没分配', 'idle')},
    '2': {'0': ('控制传输：CPU 忙等 HCINT0', 'busy')},
    '3': {'0': ('split 控制传输：经 TT 到键盘，CPU 忙等', 'busy')},
    '4': {'0': ('空闲', 'idle')},
    '5': {'6': ('在线上：SSPLIT + IN（周期）', 'poll')},
    '6a': {'7': ('在线上：IN Hub 状态端点（NAK 就再轮）', 'poll')},
    '6b': {'6': ('已停：SSPLIT 发完自停（HCINT6 = 0x22）', 'halt')},
    '6f': {'6': ('一轮：节拍开头 → 两次完成 → 回到节拍', 'poll')},
    '6b2': {'6': ('已停：等 CPU 在中断里改发 CSPLIT', 'halt')},
    '6b3': {'6': ('在线上：CSPLIT + IN，等 TT 交回结果', 'poll')},
    '6c': {'6': ('已停：CSPLIT 拿回 NAK，通道自停', 'halt')},
    '6c3': {'6': ('已停：HAINTMSK 关了，结果等 kworker 取', 'halt')},
    '6d': {'6': ('空闲：已 release，等 +1 tick', 'idle')},
    '6e': {'6': ('在线上：SSPLIT + IN', 'poll')},
    '7': {'6': ('已停：8 B 已 DMA，通道自停', 'halt')},
    '73': {'6': ('已停：HAINTMSK 关了，结果等 kworker 取', 'halt')},
    '8a': {'6': ('已停：kworker 正在读结果', 'halt')},
    '8a2': {'6': ('空闲：已 release（HCSPLT6 = 0）', 'idle')},
    '9b': {'6': ('在线上：SSPLIT + IN（DATA1）', 'poll')},
    '9c': {'6': ('已停：8 B 全 0 已 DMA，等 kworker', 'halt')},
    '10a': {'6': ('在线上：键盘拔了，TT 回不来包', 'poll'), '7': ('已停：0x08 已 DMA，等 kworker', 'halt')},
    '10b': {'7': ('空闲：URB 已交还', 'idle')},
    '10c': {'0': ('控制传输：GET_STATUS(口 3)，CPU 忙等', 'busy')},
    '10d': {'0': ('CHDIS：停用', 'off'), '6': ('CHDIS：停用', 'off'), '7': ('CHDIS：停用', 'off')},
    '10e': {'0': ('控制传输：重新枚举 Hub，CPU 忙等', 'busy')},
    '10f': {'0': ('空闲', 'idle'), '7': ('在线上：IN Hub 状态端点（NAK）', 'poll')},
    '11a': {'0': ('控制传输：GET_STATUS(口 3)，CPU 忙等', 'busy'), '7': ('空闲：URB 已交还', 'idle')},
    '11b': {'0': ('空闲', 'idle'), '6': ('在线上：SSPLIT + IN（回到 6b）', 'poll'), '7': ('空闲：等 hub_retry 到期', 'idle')},
}
# every item a queue can hold; rows stay put, only their state changes from frame to frame
CQ_QI = {
    'dly': [('dwc2_hub_retry_work', '+26 tick → dwc2_hub_wq：重新布防 ch7'),
            ('interrupt_rx[0].retry_work', '键盘 NAK 后 +1 tick → dwc2_periodic_wq'),
            ('interrupt_rx[1].retry_work', '鼠标接口的，同上（这只键盘没有）')],
    'hub': [('hub_interrupt_rx.work', 'HCINT7 → IRQ 排的；读清 HCINT7、读 HCTSIZ7'),
            ('dwc2_hub_event_work', '位图 ≠ 0 时排；ch0 写 HCCHAR0… 问口状态'),
            ('dwc2_hub_retry_work.work', '写 HCCHAR7、HAINTMSK：布防 ch7')],
    'per': [('interrupt_rx[0].retry_work.work', '写 HCSPLT6 / HCTSIZ6 / HCCHAR6、HAINTMSK'),
            ('interrupt_rx[1].retry_work.work', 'ch6 轮到鼠标时，同上（这只键盘没有）')],
    'sys': [('interrupt_rx[0].work', 'HCINT6 → IRQ 排的；读清 HCINT6、读 HCTSIZ6'),
            ('interrupt_rx[1].work', 'ch6 给鼠标时，同上（这只键盘没有）')],
    'kbd': [('kbd->rx_work', '读 kbd->report（HCDMA6 写入的 8 B），差分出按键')],
}
# register <-> D+/D-: (register, label, 'b' = before the packets / 'a' = after them, packet it touches)
CQ_WIRE = {
    '1': [('HPRT0', 'HPRT0.PRTRST：根口打出 SE0 复位', 'b', 0), ('HPRT0', '复位结束：HPRT0 读回 0x100f（高速使能）', 'a', 3)],
    '2': [('HCCHAR0', 'HCCHAR0.CHENA：ch0 按 HCTSIZ0 发 SETUP', 'b', 0), ('HCINT0', 'DATA1 18 B → ctrl_buf，HCINT0 完成', 'a', 4)],
    '3': [('HCSPLT0', 'HCSPLT0.SPLTENA + CHENA：先 SSPLIT 再 SETUP', 'b', 0), ('HCINT0', '结果 → HCINT0 = 0x22', 'a', -1)],
    '5': [('HCCHAR6', 'HCCHAR6.CHENA：ch6 发 SSPLIT + IN', 'b', 0), ('HCINT6', '发完即置 HCINT6 = 0x22（周期 SSPLIT 无握手）', 'a', 1)],
    '6a': [('HCCHAR7', 'HCCHAR7.CHENA：ch7 发 IN', 'b', 0), ('HCINT7', 'NAK → HCINT7 = 0x12', 'a', 1)],
    '6b': [('HCINT6', '发完：DWC2 自置 HCINT6 = 0x22', 'a', 2)],
    '6f': [('HCCHAR6', '节拍：CHENA → 通道发 SSPLIT + IN', 'b', 0), ('HCINT6', '完成①：SSPLIT 发完，0x22', 'a', 2),
           ('HCSPLT6', '中断里：COMPSPLT + CHENA → CSPLIT + IN', 'b', 5), ('HCINT6', '完成②：NAK，0x12', 'a', 7)],
    '6b3': [('HCCHAR6', 'HCCHAR6.CHENA + COMPSPLT：ch6 发 CSPLIT + IN', 'b', 0)],
    '6c': [('HCINT6', 'Hub 交回 NAK → 通道自停，HCINT6 = 0x12', 'a', -1)],
    '6e': [('HCCHAR6', 'HCCHAR6.CHENA：重发 SSPLIT + IN', 'b', 0)],
    '7': [('HCDMA6', '8 B DMA 到 HCDMA6 → HCINT6 = 0x23 → IRQ', 'a', -1)],
    '9b': [('HCCHAR6', 'HCCHAR6.CHENA：DATA1，发 SSPLIT + IN', 'b', 0)],
    '9c': [('HCDMA6', '8 B 全 0 DMA 到 HCDMA6 → HCINT6 = 0x23', 'a', -1)],
    '10a': [('HCINT7', '0x08 DMA 进 dwc2_hub_status → HCINT7 = 0x03', 'a', 1)],
    '10c': [('HCCHAR0', 'HCCHAR0.CHENA：GET_STATUS(口 3)', 'b', 0), ('HCINT0', '00 01 01 00 → HCINT0 完成', 'a', 4)],
    '10e': [('HPRT0', 'HPRT0.PRTRST：根口复位', 'b', 0)],
    '10f': [('HCCHAR7', 'HCCHAR7.CHENA：ch7 发 IN', 'b', 0), ('HCINT7', 'NAK → HCINT7 = 0x12', 'a', 1)],
    '11a': [('HCINT7', '0x08 → HCINT7 → IRQ', 'a', 1), ('HCINT0', 'GET_STATUS：01 03 01 00 → HCINT0', 'a', 7)],
    '11b': [('HPRT0', 'HPRT0.PRTRST：根口复位', 'b', 0), ('HCCHAR6', 'HCCHAR6.CHENA：布防 ch6', 'b', 5)],
}
WIRE_X0 = 404
CHIP_H = 124


def sbadge(o, x, y, txt, c):
    w = 14 + len(txt) * 7
    o.rect(x - w / 2, y - 10, w, 20, c, c, rx=4, sw=1)
    o.text(x, y + 4.5, txt, 11, '#ffffff', weight='600', anchor='middle')


def legend_item(o, lg, W, mark, label, c):
    wid = 46 + sum(_w(ch) for ch in label) * 14.2
    if lg[0] + wid > W - 40:
        lg[0], lg[1] = 40, lg[1] + 22
    mark(lg[0] + 12, lg[1] - 5)
    o.text(lg[0] + 28, lg[1], label, 13, c, weight='600')
    lg[0] += wid


def draw_wire(o, st, devstate, Y, W, k0=0, kmap=None):
    """packets on D+/D- in send / receive order (P1, P2 ...); returns the top-centre of each chip"""
    pk = CQ_PK.get(st['n'], [])
    kmap = kmap or [k0 + i for i in range(len(pk))]
    HSY, LSY = Y + 52, Y + 200
    n = max(len(pk), 1)
    CWD = min(190, (W - 30 - WIRE_X0) / n)
    tops = []
    for idx, (lane, d, pid, fields, reg, who) in enumerate(pk):
        keep, o.o = o.o, []
        x = WIRE_X0 + idx * CWD
        y = HSY if lane == 'hs' else LSY
        tops.append((x + (CWD - 8) / 2, y))
        c = GREEN if d == 'u' else (PURP if pid in ('SSPLIT', 'CSPLIT') else BLUE)
        if pid.startswith('（'):
            c = GREY
        o.rect(x, y, CWD - 8, CHIP_H, '#ffffff', c, rx=6, sw=1.8, dash='5 3' if pid.startswith('（') else None)
        sbadge(o, x + 20, y + 16, f'P{idx + 1}', c)
        o.text(x + 40, y + 21, ('→ ' if d == 'd' else '← ') + pid, 13, c, weight='600', mono=True)
        if who:
            o.text(x + 8, y + 38, f'发送方：{who}', 10.5, GREY)
        o.lines(x + 8, y + 55, wrap(fields, (CWD - 18) / 12)[:3], 11, gap=14, fill=INK, mono=True)
        o.lines(x + 8, y + 101, wrap(reg, (CWD - 18) / 12.5)[:2], 11, gap=14, fill=ORANGE)
        o.add(f'<line x1="{x + 4}" y1="{y + CHIP_H + 3}" x2="{x + CWD - 12}" y2="{y + CHIP_H + 3}" stroke="{c}" '
              f'stroke-width="5"/>')
        body, o.o = o.o, keep
        o.add(seq_group(kmap[idx], body))
    if not pk:
        o.text(WIRE_X0 + 10, HSY + 60, '（这一步线上没有包）', 15, GREY)
    note = CQ_PK_NOTE.get(st['n'])
    if note:
        o.text(W - 40, Y + 22, note, 12.5, ORANGE, anchor='end')
    hub, kbd = devstate['hub'], devstate['kbd']
    o.lines(46, HSY + 58, wrap('状态：' + hub[0], 27)[:2] + wrap('口 3：' + hub[1], 27)[:3], 12, gap=16, fill=INK)
    o.lines(46, LSY + 58, wrap('缓冲：' + hub[2], 27)[:3] + ['下游：替主机发令牌、收键盘回包'], 12, gap=16, fill=INK)
    KBX, DY = W - 20 - 820, Y + 360
    for j, (lab, v) in enumerate([('设备状态', kbd[0]), ('地址', kbd[1]), ('配置 / 协议', kbd[2]), ('EP1 IN', kbd[3])]):
        xx, yy = KBX + 16 + (j % 2) * 300, DY + 52 + (j // 2) * 26
        if j == 3:
            xx, yy = KBX + 16, DY + 100
        o.text(xx, yy, f'{lab}：', 13, GREEN, weight='600')
        o.text(xx + 92, yy, v, 12.5, INK)
    return tops


def comm_queue_figure():
    W = 2000
    N = len(CQ_STEPS)
    DX0, DP = 480, 30
    AX, AW = 20, 500
    B1, B1W = 560, 400
    B2, B2W = 1000, 410
    CX, CW = 1450, 530
    TOP = 240
    RH = 42
    # register column grouped by channel
    grp_y, reg_y, y = {}, {}, TOP + 38
    for key, title, regs_ in CQ_CHAN:
        hh = 26 if key == 'g' else 46
        gh = hh + len(regs_) * (RH + 2) + 6
        grp_y[key] = (y, gh)
        for i, r in enumerate(regs_):
            reg_y[r] = y + hh + i * (RH + 2)
        y += gh + 8
    BOT = y + 4
    WY = BOT + 16
    H = WY + 360 + 130
    s = Svg(W, H)
    s.text(20, 30, 'USB 键盘全过程：上电枚举 0–5 → 轮询与按键 6–9 → 拔出 10 → 插回 11。寄存器（按通道）→ 内存（记录 + 工作队列）→ 从队列取一项处理的执行上下文 → D+/D− 线',
           21, INK, weight='600')
    for i in range(N):
        s.rect(DX0 + i * DP, 52, 24, 14, '#e5e5e5', '#bbb', rx=7, sw=1)
    s.rect(20, 76, W - 40, 152, '#fffdf5', YEL, rx=8, sw=1.6)
    s.add(f'<line x1="40" y1="172" x2="{W - 40}" y2="172" stroke="#e6d9a8" stroke-width="1"/>')
    s.rect(AX, TOP, AW, BOT - TOP, '#fafafa', '#444', rx=10, sw=2)
    s.text(AX + 16, TOP + 26, 'DWC2 寄存器：按它控制的通道分组', 18, INK, weight='600')
    for key, title, regs_ in CQ_CHAN:
        gy, gh = grp_y[key]
        s.rect(AX + 16, gy, AW - 24, gh, '#f3f3f3' if key == 'g' else '#eef3fb', '#bbb' if key == 'g' else '#9bb8e0',
               rx=8, sw=1.2)
        s.text(AX + 28, gy + 18, title, 13, INK if key == 'g' else BLUE, weight='600')
        for r in regs_:
            ry = reg_y[r]
            s.rect(AX + 26, ry, AW - 42, RH, '#ffffff', '#ccc', rx=5, sw=1)
            s.text(AX + 36, ry + 18, r, 13, GREY, weight='600', mono=True)
    s.rect(B1, TOP, B2 + B2W - B1, BOT - TOP, ORANGE_L, ORANGE, rx=10, sw=2)
    s.text(B1 + 16, TOP + 26, '内存：记录', 18, ORANGE, weight='600')
    s.text(B2 + 4, TOP + 26, '内存：工作队列（列出每个队列可能出现的项）', 17, ORANGE, weight='600')
    s.add(f'<line x1="{B2 - 20}" y1="{TOP + 40}" x2="{B2 - 20}" y2="{BOT - 10}" stroke="{ORANGE}" stroke-width="1" '
          f'stroke-dasharray="4 4"/>')
    s.rect(CX, TOP, CW, BOT - TOP, '#fffdf5', YEL, rx=10, sw=2)
    s.text(CX + 16, TOP + 26, '执行上下文：谁在跑，取了哪一项', 18, YEL, weight='600')
    rec_y = {key: TOP + 40 + i * 100 for i, (key, _) in enumerate(CQ_REC)}
    q_y, qi_y, y = {}, {}, TOP + 40
    for key, title, c, l, _n in CQ_Q:
        items = CQ_QI[key]
        h = 34 + len(items) * 50 + 4
        q_y[key] = (y, h)
        for j, (name, _) in enumerate(items):
            qi_y[(key, name)] = y + 34 + j * 50
        y += h + 12
    t_y, y = {}, TOP + 40
    for key, title, c, l, h, nw in CQ_T:
        t_y[key] = (y, h)
        s.rect(CX + 12, y, CW - 24, h, '#ffffff', c, rx=8, sw=1.4)
        s.text(CX + 24, y + 22, title, 14, c, weight='600')
        y += h + 10
    # wire band: hub's high-speed part on the left of the upper lane, its TT on the left of the lower lane
    HSY, LSY = WY + 52, WY + 200
    s.rect(20, WY, W - 40, 348, '#f7faff', BLUE, rx=10, sw=2)
    s.text(36, WY + 22, 'USB 线 D+ / D−：包按收发次序编 P1、P2 …（→ 主机发往设备，← 设备回给主机；橙字 = 哪个寄存器发出它 / 结果落到哪个寄存器）',
           15, BLUE, weight='600')
    for yy in (HSY + CHIP_H + 8, LSY + CHIP_H + 8):
        for dy in (0, 5):
            s.add(f'<line x1="30" y1="{yy + dy}" x2="{W - 30}" y2="{yy + dy}" stroke="#9bb8e0" stroke-width="2"/>')
    for by, fill, c, title, sub in [
            (HSY, '#faf5fd', PURP, 'Hub 424:2514 高速部分（addr 1）', '↔ 高速差分对 480 Mb/s：DWC2 ↔ Hub'),
            (LSY, '#fff7ec', ORANGE, 'Hub 的 TT（事务翻译器）· 口 3', '↔ 低速 D+/D− 1.5 Mb/s：TT ↔ 键盘')]:
        s.rect(30, by, 360, CHIP_H, fill, c, rx=8, sw=2)
        s.text(46, by + 20, title, 14, c, weight='600')
        s.text(46, by + 37, sub, 11, BLUE)
    KBX, DY = W - 20 - 820, WY + 360
    s.rect(KBX, DY, 820, 118, '#f1faf2', GREEN, rx=10, sw=2)
    s.text(KBX + 16, DY + 24, '键盘 2a7a:8a47（USB 1.1 低速，口 3 低速线的另一端）', 15, GREEN, weight='600')
    for dx in (0, 5):
        s.add(f'<line x1="{KBX + 60 + dx}" y1="{LSY + CHIP_H + 13}" x2="{KBX + 60 + dx}" y2="{DY}" stroke="#9bb8e0" '
              f'stroke-width="2"/>')
    foot = ['读法：标题下一行是图例。圆圈 ①②③ = 软件这一步的先后（箭头）；蓝方块“线” = 寄存器把事务交给 D+/D−，或线上的结果落回寄存器；P1、P2 … = 线上包的收发次序。'
            '它们按 ① … → 线 → P … 的顺序依次淡入；线上先有结果的帧（6b-1、6c-1、7、9c、10a、11a）反过来：P … → 线 → ① …。',
            '左栏按通道分组，每组写出这一帧通道在干什么（蓝 = CPU 忙等，绿 = 在线上，红 = 已停、等 CPU 取结果，灰 = 空闲 / 停用）；彩框 = 这一步谁读写了它。'
            '中栏工作队列列出每个队列可能出现的所有项：实框 = 在队，实底 + RUN = 已被 kworker 取出正在执行，虚框 = 这一帧不在队里。',
            '0–5 在启动上下文里同步做完；从 6a 起是“中断 / 时钟排工单 → 同名 kworker 从 head 取一项”。值带 * 的按代码推算，其余来自 pi3bplus-usbkbd-bytes-trace2.log。再点一次当前圆点可重播。']
    rows = [r for f in foot for r in wrap(f, (KBX - 60) / 13)]
    s.lines(30, DY + 16, rows, 12.5, gap=19, fill=GREY)
    base = s.o
    s.o = []
    cur = {}

    def anchor(a, as_src, other):
        kind, key, *item = a.split(':')
        if kind == 'Q' and item:
            y, h = q_y[key]
            return ('Q', B2 + 12, qi_y[(key, item[0])] + 22, y, h, B2 + B2W - 12)
        if kind == 'T':
            y, h = t_y[key]
            return ('T', CX + 12, y + h / 2, y, h)
        if kind == 'Q':
            y, h = q_y[key]
            run, qq, pv = cur['run'].get(key), cur['q'][key], cur['prev'][key]
            ok, okey = other.split(':')[:2]
            if as_src:
                cand = ([run] if run else []) + pv[-1:] + qq[-1:]
            else:
                cand = [run] if (ok == 'T' and okey == key and run) else []
                cand += qq[-1:] + ([run] if run else []) + pv[-1:]
            iy = next((qi_y[(key, c)] for c in cand if (key, c) in qi_y), None)
            return ('Q', B2 + 12, (iy + 22) if iy is not None else (y + 20), y, h, B2 + B2W - 12)
        if kind == 'M':
            return ('M', B1 + 12, rec_y[key] + 40, B1 + B1W - 12)
        return ('R', AX + AW - 16, reg_y[key] + RH / 2)

    def arrow(o, a, b, c, k, seqk, label='', lg=None):
        A, B = anchor(a, True, b), anchor(b, False, a)
        d = (k % 3) * 8
        pts = None
        if A[0] == 'T' and B[0] == 'Q':
            pts = [(A[1], A[2]), (CX - 14 - d, A[2]), (CX - 14 - d, B[2] + 6), (B[5] + 2, B[2] + 6)]
        elif A[0] == 'T' and B[0] == 'T':
            x = CX + CW - 26
            pts = [(x, A[3] + A[4]), (x, B[3])]
        elif A[0] == 'T' and B[0] == 'M':
            pts = [(A[1], A[2] - 6), (CX - 6, A[2] - 6), (CX - 6, TOP - 8), (B2 - 24, TOP - 8), (B2 - 24, B[2]),
                   (B[3] + 2, B[2])]
        elif A[0] == 'T' and B[0] == 'R':
            pts = [(A[1], A[2] + 6 + d), (CX - 6 - d, A[2] + 6 + d), (CX - 6 - d, TOP - 14 - d),
                   (AX + AW + 18 + d, TOP - 14 - d), (AX + AW + 18 + d, B[2]), (B[1] + 2, B[2])]
        elif A[0] == 'R' and B[0] == 'T':
            pts = [(A[1] + 2, A[2]), (AX + AW + 18 + d, A[2]), (AX + AW + 18 + d, TOP - 14 - d),
                   (CX - 6 - d, TOP - 14 - d), (CX - 6 - d, B[2] + 6 + d), (B[1], B[2] + 6 + d)]
        elif A[0] == 'Q' and B[0] == 'M':
            pts = [(A[1], A[2]), (B2 - 32, A[2]), (B2 - 32, B[2] + 10), (B[3] + 2, B[2] + 10)]
        elif A[0] == 'Q' and B[0] == 'Q':
            pts = [(A[1], A[3] + A[4] - 14), (B2 + 2, A[3] + A[4] - 14), (B2 + 2, B[2]), (B[1] - 2, B[2])]
        elif A[0] == 'M' and B[0] == 'R':
            pts = [(A[1], A[2]), (B1 - 20, A[2]), (B1 - 20, B[2]), (B[1] + 2, B[2])]
        elif A[0] == 'R' and B[0] == 'M':
            pts = [(A[1], A[2]), (B1 - 30, A[2]), (B1 - 30, B[2] + 12), (B[1] - 2, B[2] + 12)]
        elif A[0] == 'M' and B[0] == 'Q':
            pts = [(A[3] + 2, A[2] + 8), (B2 - 12, A[2] + 8), (B2 - 12, B[2] + 18), (B[1] - 2, B[2] + 18)]
        elif A[0] == 'M' and B[0] == 'M':
            pts = [(A[3] + 2, A[2] - 20), (B2 - 40, A[2] - 20), (B2 - 40, B[2] - 20), (B[3] + 2, B[2] - 20)]
        if pts is None:
            return
        keep, o.o = o.o, []
        o.path(pts, c, sw=2.6)
        bx, by = pts[-1]
        nx, ny = pts[-2]
        L = max(abs(nx - bx) + abs(ny - by), 1)
        t = min(30, L / 2) / L
        badge(o, bx + (nx - bx) * t, by + (ny - by) * t, k + 1, c)
        if label and lg is not None:
            legend_item(o, lg, W, lambda x, y: badge(o, x, y, k + 1, c), label, c)
        body, o.o = o.o, keep
        o.add(seq_group(seqk, body))

    def wire(o, reg, label, way, top, j, seqk, lg):
        """register <-> the D+/D- band: down the left edge of the register column, along the top of the band"""
        off = j * 5
        ry = reg_y[reg] + RH / 2 + (off - 7 if way == 'a' else off)
        vx, hy = AX + 9 - off, WY + 38 + off
        cx, cy = top
        pts = [(AX + 26, ry), (vx, ry), (vx, hy), (cx, hy), (cx, cy)]
        if way == 'a':
            pts = pts[::-1]
        keep, o.o = o.o, []
        o.path(pts, BLUE, sw=3, dash='9 4')
        bx, by = pts[-1]
        nx, ny = pts[-2]
        L = max(abs(nx - bx) + abs(ny - by), 1)
        t = min(34, L / 2) / L
        sbadge(o, bx + (nx - bx) * t, by + (ny - by) * t, '线', BLUE)
        legend_item(o, lg, W, lambda x, y: sbadge(o, x, y, '线', BLUE), label, BLUE)
        body, o.o = o.o, keep
        o.add(seq_group(seqk, body))

    dev = dict(hub=['—', '—', '—'], kbd=['—', '—', '—', '—'])
    regs = {r: ('—', '复位值 / 未用') for r, _ in CQ_REGS}
    rec = {key: ['—', '', ''] for key, _ in CQ_REC}
    rec['r1'] = ['这只键盘只有一个 boot 接口：[1] 空着', '组合设备（如罗技接收器）的鼠标接口在这里，', '和 [0] 轮流占 ch6（见 5.3 节时序图）']
    q = {key: [] for key, *_ in CQ_Q}
    chst = {}
    groups = []
    for i, st in enumerate(CQ_STEPS):
        prev = {k: list(v) for k, v in q.items()}
        regs.update(st.get('set', {}))
        rec.update(st.get('rec', {}))
        if 'sch' in st:
            rec['sch'] = st['sch']
        q.update(st.get('q', {}))
        dev.update(CQ_DEV.get(st['n'], {}))
        chnew = CQ_CHST.get(st['n'], {})
        chst.update(chnew)
        run = st.get('run', {})
        cur.update(run=run, q=q, prev=prev)
        o = Svg(W, H)
        pkl = CQ_PK.get(st['n'], [])
        npk = len(pkl)
        nar = len(st['arrows'])
        wires = CQ_WIRE.get(st['n'], [])
        wb = [w for w in wires if w[2] == 'b']
        wa = [w for w in wires if w[2] == 'a']
        pkfirst = bool(st.get('pkfirst'))
        if pkfirst:
            k_pk, k_wa, k_ar, k_wb = 0, npk, npk + len(wa), npk + len(wa) + nar
        else:
            k_ar, k_wb, k_pk = 0, nar, nar + len(wb)
            k_wa = k_pk + npk
        seqpos = {t: n for n, t in enumerate(st['seq'])} if 'seq' in st else None
        tops = draw_wire(o, st, dev, WY, W, k0=k_pk,
                         kmap=[seqpos[f'p{n}'] for n in range(npk)] if seqpos else None)
        o.rect(DX0 + i * DP, 52, 24, 14, YEL, YEL, rx=7, sw=1)
        o.text(40, 108, st['t'], 20, INK, weight='600')
        if not st.get('lg_top'):
            o.text(40, 136, st['d'][0], 14, GREY)
            o.text(40, 160, st['d'][1], 14, GREY)
        o.text(W - 40, 108, st['src'], 12, ORANGE, anchor='end', mono=True)
        for key, title, regs_ in CQ_CHAN:
            if key == 'g':
                continue
            gy, gh = grp_y[key]
            txt, kind = chst.get(key, ('空闲', 'idle'))
            c = CH_C[kind]
            if key in chnew:
                o.rect(AX + 16, gy, AW - 24, gh, 'none', c, rx=8, sw=2.6)
            o.add(f'<circle cx="{AX + 34}" cy="{gy + 34}" r="5" fill="{c}"/>')
            o.text(AX + 46, gy + 38, txt, 12.5, c, weight='600')
        hot = st.get('hot', {})
        for r, _ in CQ_REGS:
            y = reg_y[r]
            v, dec = regs[r]
            if r in hot:
                who, c = WHO[hot[r]]
                o.rect(AX + 26, y, AW - 42, RH, 'none', c, rx=5, sw=3)
                o.text(AX + AW - 26, y + 18, '← ' + who, 11, c, anchor='end', weight='600')
            o.text(AX + 132, y + 19, v, 15, INK if v != '—' else '#aaa', weight='600' if r in hot else None, mono=True)
            o.text(AX + 132, y + 36, dec, 11, INK if r in hot else GREY)
        for key, title in CQ_REC:
            y = rec_y[key]
            ch = key in st.get('chg', []) or (key == 'sch' and 'sch' in st)
            o.rect(B1 + 12, y, B1W - 24, 86, '#ffffff' if ch else '#fbf6ee', ORANGE if ch else '#ddd', rx=6,
                   sw=2.4 if ch else 1)
            o.text(B1 + 24, y + 21, title, 13, ORANGE if ch else GREY, weight='600')
            o.lines(B1 + 24, y + 42, rec[key], 12, gap=18, fill=INK if ch else GREY)
        for key, title, c, l, _n in CQ_Q:
            y, h = q_y[key]
            items = q[key]
            lit = key in st.get('chgq', []) or key in run
            o.rect(B2 + 12, y, B2W - 24, h, '#ffffff' if lit else '#fbf6ee', c, rx=8, sw=2.6 if lit else 1.2)
            o.text(B2 + 24, y + 22, title, 13, c, weight='600', mono=key != 'dly')
            right = ('init_workqueue：head = tail = 0' if (st['n'] == '0' and key != 'dly')
                     else (f'{len(items)} 项在队' if items else 'head = 0'))
            o.text(B2 + B2W - 24, y + 22, right, 10.5, GREY, anchor='end', mono=True)
            for j, (name, note) in enumerate(CQ_QI[key]):
                iy = qi_y[(key, name)]
                if run.get(key) == name:
                    o.rect(B2 + 26, iy, B2W - 52, 44, l, c, rx=6, sw=2.6)
                    o.rect(B2 + B2W - 96, iy + 6, 64, 18, c, c, rx=9, sw=1)
                    o.text(B2 + B2W - 64, iy + 19, 'RUN', 11, '#ffffff', weight='600', anchor='middle')
                    nc, tc = c, INK
                elif name in items:
                    pos = items.index(name)
                    o.rect(B2 + 26, iy, B2W - 52, 44, '#ffffff', c, rx=6, sw=2.4)
                    o.text(B2 + B2W - 36, iy + 18, 'head' if pos == 0 else f'#{pos + 1}', 11, c, weight='600',
                           anchor='end')
                    nc, tc = c, INK
                else:
                    o.rect(B2 + 26, iy, B2W - 52, 44, 'none', '#d8cbb5', rx=6, sw=1, dash='4 3')
                    nc, tc = '#b9a88c', '#b0a594'
                o.text(B2 + 36, iy + 18, name, 12, nc, weight='600', mono=True)
                o.text(B2 + 36, iy + 36, note, 11, tc)
        if st.get('qnote'):
            ny = q_y['kbd'][0] + q_y['kbd'][1] + 14
            o.rect(B2 + 12, ny, B2W - 24, BOT - ny - 12, '#fff1f1', RED, rx=8, sw=2, dash='6 4')
            o.lines(B2 + 26, ny + 24, st['qnote'], 12.5, gap=20, fill=RED)
        th = st.get('th', {})
        for key, title, c, l, h, nw in CQ_T:
            y, h = t_y[key]
            txt, lit = th.get(key, ('', 0))
            running = key in run
            if lit or running:
                o.rect(CX + 12, y, CW - 24, h, l, c, rx=8, sw=3)
                o.text(CX + 24, y + 22, title, 14, c, weight='600')
            if key == 'boot':
                txt = txt or ('（0–5 已做完：do_initcalls → userinit → scheduler()）' if not st['boot'] else '')
            elif key == 'irq':
                txt = txt or ('还没开始用：0–5 里 ch0 是轮询的' if st['boot'] else '空闲')
            elif key == 'tick':
                txt = txt or '每 10 ms：work_jiffies++，扫 delayed_head'
            elif key == 'out':
                txt = txt or '睡在 read() / poll() 上'
            elif running:
                txt = f'RUNNING：从 head 取出 {run[key]}'
            elif not txt:
                txt = 'kthread_create 完，还没被调度' if st['boot'] else 'SLEEPING：sleep(wq)，等 queue_work 唤醒'
            o.lines(CX + 24, y + 46, wrap(txt, 38)[:1 if (running and key == 'sys' and st['n'] == '8b') else 2], 12, gap=18,
                    fill=INK if (lit or running) else GREY)
            if running and key == 'sys' and st['n'] == '8b':
                o.text(CX + 24, y + 64, '同一项还没返回：giveback → complete(urb)', 12, c, weight='600')
            for wi in range(nw):
                wx = CX + CW - 60 - (nw - 1 - wi) * 72
                isrun = running and wi == nw - 1
                o.add(f'<ellipse cx="{wx}" cy="{y + h - 20}" rx="30" ry="13" fill="{c if isrun else "#ffffff"}" '
                      f'stroke="{c}" stroke-width="1.4"{"" if isrun else " stroke-dasharray=\"5 3\""}/>')
                o.text(wx, y + h - 16, 'RUN' if isrun else ('new' if st['boot'] else 'sleep'), 11,
                       '#ffffff' if isrun else c, weight='600', anchor='middle')
        lg = [40, 138] if st.get('lg_top') else [40, 196]

        def do_arrows():
            for k, ar in enumerate(st['arrows']):
                a, b, c = ar[:3]
                arrow(o, a, b, c, k, k_ar + k, ar[3] if len(ar) > 3 else '', lg)

        def do_wires(ws, k0):
            for j, (reg, label, way, pi) in enumerate(ws):
                if tops:
                    wire(o, reg, label, way, tops[pi], j, k0 + j, lg)

        if seqpos:
            for t in st['seq']:
                if t[0] == 'a':
                    k = int(t[1:])
                    ar = st['arrows'][k]
                    arrow(o, ar[0], ar[1], ar[2], k, seqpos[t], ar[3] if len(ar) > 3 else '', lg)
                elif t[0] == 'w' and tops:
                    jj = int(t[1:])
                    reg, label, way, pi = wires[jj]
                    wire(o, reg, label, way, tops[pi], jj, seqpos[t], lg)
        elif pkfirst:
            do_wires(wa, k_wa)
            do_arrows()
            do_wires(wb, k_wb)
        else:
            do_arrows()
            do_wires(wb, k_wb)
            do_wires(wa, k_wa)
        s.markers |= o.markers
        groups.append(step_group(i, N, o.o))
    s.o = base + groups + stepper_controls(W, N, dot_dx=DX0 - W / 2 + N * DP / 2, dot_pitch=DP, dot_w=24)
    return s.render(SEQ_CSS)




# --------------------------------------------------------------------------- OHCI / EHCI / xHCI vs DWC2, same layout
HC_CTX_STD = [('hw', '主机控制器硬件：按内存里的调度表自己跑', BLUE),
              ('irq', 'CPU 硬中断', RED),
              ('bh', '下半部 BH：usb_hcd_giveback_urb', PURP),
              ('cls', 'usbhid：hid_irq_in → input 子系统', GREEN),
              ('cpu', 'CPU 其余时间：跑别的进程 / 空闲', GREY)]
HC = {
    'ohci': dict(name='OHCI', irq='ohci_irq',
                 regs=[('HcControl', '控制'), ('HcHCCA', 'HCCA 物理地址'), ('HcFmNumber', '帧号'),
                       ('HcPeriodicStart', '周期表开始时刻'), ('HcInterruptEnable', '中断使能'),
                       ('HcInterruptStatus', '中断状态'), ('HcRhPortStatus[1]', '根口 1')],
                 mem=[('hcca', 'M1', 'HCCA（256 B，硬件每帧读）', BLUE, 4), ('ed', 'M1', '键盘 ED（端点描述符）', BLUE, 4),
                      ('td', 'M1', 'TD（传输描述符）', BLUE, 4),
                      ('urb', 'M2', 'struct urb（hid->urbin）', PURP, 3), ('report', 'M2', 'report 缓冲（8 B，TD 的 CBP 指向它）', GREEN, 2),
                      ('swq', 'M2', '软件队列', GREY, 3)],
                 lanes=[('ls', 'OHCI 根口 1（低速设备）', '↔ 低速 D+/D− 1.5 Mb/s：根口 ↔ 键盘', ORANGE)],
                 nolane2='OHCI 根口直接跑全速 / 低速：没有 TT，也没有 split'),
    'ehci': dict(name='EHCI', irq='ehci_irq',
                 regs=[('USBCMD', '命令'), ('USBSTS', '状态'), ('USBINTR', '中断使能'), ('FRINDEX', '微帧号'),
                       ('PERIODICLISTBASE', '周期帧表地址'), ('PORTSC[1]', '根口 1')],
                 mem=[('fl', 'M1', '周期帧表（1024 项 × 4 B，硬件每帧读一项）', BLUE, 3), ('qh', 'M1', '键盘的中断 QH（队列头）', BLUE, 5),
                      ('qtd', 'M1', 'qTD（传输描述符）', BLUE, 4),
                      ('urb', 'M2', 'struct urb（hid->urbin）', PURP, 3), ('report', 'M2', 'report 缓冲（8 B，qTD 的 buffer 指向它）', GREEN, 2),
                      ('swq', 'M2', '软件队列', GREY, 3)],
                 lanes=[('hs', 'Hub 高速部分（addr 1）', '↔ 高速 480 Mb/s：EHCI ↔ Hub', PURP),
                        ('ls', 'Hub 的 TT · 口 3', '↔ 低速 1.5 Mb/s：TT ↔ 键盘', ORANGE)]),
    'xhci': dict(name='xHCI', irq='xhci_irq',
                 regs=[('USBCMD', '命令'), ('USBSTS', '状态'), ('DCBAAP', '设备上下文表地址'), ('IMAN[0]', '中断器 0 管理'),
                       ('IMOD[0]', '中断限速'), ('ERDP[0]', '事件环出队指针'), ('DB[slot]', '门铃')],
                 mem=[('slot', 'M1', 'Device Context：Slot Context', BLUE, 3), ('epctx', 'M1', 'Device Context：EP Context（DCI 3）', BLUE, 3),
                      ('ring', 'M1', '传输环（Transfer Ring）', BLUE, 3), ('ev', 'M1', '事件环（Event Ring）', BLUE, 3),
                      ('urb', 'M2', 'struct urb（hid->urbin）', PURP, 3), ('report', 'M2', 'report 缓冲（8 B，TRB 指向它）', GREEN, 2),
                      ('swq', 'M2', '软件队列', GREY, 3)],
                 lanes=[('hs', 'Hub 高速部分（addr 1）', '↔ 高速 480 Mb/s：xHCI ↔ Hub', PURP),
                        ('ls', 'Hub 的 TT · 口 3', '↔ 低速 1.5 Mb/s：TT ↔ 键盘', ORANGE)]),
    'dwc2': dict(name='DWC2（本内核）', irq='dwc2_irq',
                 regs=[('GINTMSK', '全局中断屏蔽'), ('HAINTMSK', '通道中断屏蔽'), ('HCCHAR6', 'ch6'), ('HCSPLT6', 'ch6'),
                       ('HCTSIZ6', 'ch6'), ('HCINT6', 'ch6')],
                 mem=[('dly', 'M1', 'delayed_head（定时链表）', ORANGE, 2), ('per', 'M1', 'dwc2_periodic_wq', ORANGE, 2),
                      ('sys', 'M1', 'system_wq', PURP, 2),
                      ('r0', 'M2', 'interrupt_rx[0]（软件记的状态）', ORANGE, 3), ('report', 'M2', 'kbd->report（HCDMA6 指向它）', GREEN, 2),
                      ('swq', 'M2', '硬件调度表', GREY, 3)],
                 ctx=[('tick', 'cpu0 时钟 tick：节拍源', GREEN), ('per', 'kworker dwc2_periodic_wq（pid 8）', ORANGE),
                      ('irq', 'cpu0 硬中断 dwc2_irq（IRQ 9）', RED), ('sys', 'kworker system_wq', PURP),
                      ('cls', 'kworker usbkbd_wq', GREEN)],
                 lanes=[('hs', 'Hub 高速部分（addr 1）', '↔ 高速 480 Mb/s：DWC2 ↔ Hub', PURP),
                        ('ls', 'Hub 的 TT · 口 3', '↔ 低速 1.5 Mb/s：TT ↔ 键盘', ORANGE)]),
}
_NOSW = ['没有 retry_work、没有 dwc2_periodic_wq：', '“什么时候再问”由硬件的调度表决定，', 'NAK 不产生中断，CPU 看不到。']

HC_FR = [
    # ------------------------------------------------------------------ OHCI
    dict(hc='ohci', t='OHCI-1 登记一次：hid 提交 URB，ohci 把一个 TD 挂到键盘 ED 的尾巴上',
         d=['键盘 ED 早在 set_config 时挂进 HCCA 中断表的 8 ms 分支（bInterval 10 → 取不超过它的 2 的幂）；HcControl.PLE = 1 开机就开了。',
            '这次只在内存里改：填 TD（CBP → report，toggle 交给 ED），ED.TailP 后移。不写任何寄存器，也不需要定时器。'],
         regs={'HcControl': ('PLE·CLE·BLE·Operational', '周期表开机就开着'), 'HcHCCA': ('HCCA 的物理地址', ''),
               'HcFmNumber': ('每 1 ms +1', '硬件自增'), 'HcPeriodicStart': ('帧的 90% 处', '之后跑周期表'),
               'HcInterruptEnable': ('MIE·WDH·RHSC', '不开 SF（帧中断）'), 'HcInterruptStatus': ('0', ''),
               'HcRhPortStatus[1]': ('CCS·PES·LSDA', '低速键盘直接接在根口')},
         hot={}, mem={'hcca': ['InterruptTable[32]：第 n 帧走第 n%32 格的 ED 链', '每 8 格就有一格指向键盘 ED', 'FrameNumber：硬件每帧写', 'DoneHead = 0'],
                      'ed': ['FA 4 · EN 1 · D=IN · S=低速 · MPS 8', 'HeadP → TD（H = 0），C = toggle（硬件带着）', 'TailP 后移：新 TD 进队', 'NextED → 同一分支的下一个 ED'],
                      'td': ['CC = 0xF（NotAccessed）', 'CBP → report，BE = report + 7', 'T = 由 ED 的 C 决定', 'DI = 0（做完尽快报）'],
                      'urb': ['usb_submit_urb(hid->urbin)', 'ohci_urb_enqueue → td_submit_urb', 'SUBMITTED'],
                      'report': ['00 × 8', ''], 'swq': _NOSW},
         chg=['td', 'ed', 'urb'], ctx={'cls': ('usb_submit_urb：probe 里提交一次，以后每次回调里再提交', 1)},
         arrows=[('C:cls', 'M:urb', GREEN, 'usb_submit_urb(hid->urbin)'),
                 ('M:urb', 'M:td', PURP, 'ohci_urb_enqueue → td_submit_urb：填 TD'),
                 ('M:td', 'M:ed', PURP, 'ED.TailP 后移：TD 进 ED 的队列'),
                 ('M:ed', 'M:hcca', BLUE, 'ED 早已挂在中断表的 8 ms 分支上')]),
    dict(hc='ohci', t='OHCI-2 空闲：每 8 ms 硬件扫到键盘 ED 就发 IN；NAK 时 TD 不退休，下回再问，CPU 完全不知道',
         d=['每 1 ms 一帧：HcFmNumber +1，硬件在 HcPeriodicStart 之后读 HCCA.InterruptTable[帧号 % 32]，顺着 ED 链走。',
            '走到键盘 ED：HeadP ≠ TailP 有 TD → 按 ED/TD 在低速线上发 IN。键盘回 NAK：TD 原样留着，没有完成、没有中断。'],
         regs={'HcFmNumber': ('…+1', '每 1 ms 硬件自增'), 'HcInterruptStatus': ('0', '没有 WDH：NAK 不算完成')},
         hot={'HcFmNumber': 'hw', 'HcInterruptStatus': 'hw'},
         mem={'td': ['CC 仍是 0xF：没做完', 'CBP 不动', 'NAK 只让硬件下回再试', 'DI = 0']},
         chg=['hcca', 'ed', 'td'], ctx={'hw': ('RUNNING：扫周期表 → 发 IN → 收 NAK → 继续扫', 1),
                                       'cpu': ('跑别的进程：这一问没有任何中断', 1)},
         pk=[P_tok('ls', 'IN', 4, 1, '硬件按 ED 发：ADDR/ENDP 来自 ED', 'OHCI'),
             P_hs('ls', 'u', 'NAK', 'TD 留在 ED 上', '键盘')],
         kbd='EP1：没变化 → NAK',
         seq=['a0', 'a1', 'a2', 'a3', 'p0', 'p1', 'a4'],
         arrows=[('R:HcFmNumber', 'C:hw', BLUE, '每 1 ms 一帧：帧号 +1'),
                 ('C:hw', 'M:hcca', BLUE, '读 InterruptTable[帧号 % 32]'),
                 ('M:hcca', 'M:ed', BLUE, '顺着 ED 链走到键盘 ED'),
                 ('M:ed', 'P:0', BLUE, '按 ED/TD 发 IN'),
                 ('P:1', 'M:td', BLUE, 'NAK：TD 不退休，下回再问')]),
    dict(hc='ohci', t='OHCI-3 按下 l：DATA0 8 B → DMA 进 report；TD 退休进完成队列，写 HccaDoneHead，置 WDH → IRQ',
         d=['键盘回 DATA0 00 00 0f 00 …，主机回 ACK；硬件把 8 B 写进 CBP 指向的 report，翻 ED 的 toggle（C 位），',
            'TD：CC = NoError、CBP = 0，从 ED 摘下挂进完成队列；DI 帧后把它写进 HCCA.DoneHead，置 HcInterruptStatus.WDH → 中断。'],
         regs={'HcInterruptStatus': ('WDH', 'DoneHead 写回了')}, hot={'HcInterruptStatus': 'hw'},
         mem={'td': ['CC = 0（NoError）：做完了', 'CBP = 0：8 B 全收', '已从 ED 摘下 → 完成队列', ''],
              'ed': ['FA 4 · EN 1 · D=IN · S=低速 · MPS 8', 'HeadP = TailP：空了（H = 0）', 'C 翻转：下次 DATA1', ''],
              'hcca': ['InterruptTable[32]', '', 'FrameNumber', 'DoneHead → 这个 TD'],
              'report': ['00 00 0f 00 00 00 00 00 ← DMA', '0x0f = l']},
         chg=['td', 'ed', 'hcca', 'done', 'report'], ctx={'hw': ('RUNNING：收数据 → DMA → TD 退休 → 写 DoneHead', 1)},
         pk=[P_tok('ls', 'IN', 4, 1, '硬件按 ED 发', 'OHCI'),
             P_dat('ls', 'u', 'DATA0', '00 00 0f 00 00 00 00 00', 'DMA → report', '键盘'),
             P_hs('ls', 'd', 'ACK', '主机回：键盘翻 toggle', 'OHCI')],
         kbd='EP1：按下 l → DATA0，收 ACK 翻 DATA1',
         seq=['p0', 'p1', 'a0', 'p2', 'a1', 'a2', 'a3', 'a4'],
         arrows=[('P:1', 'M:report', GREEN, 'DMA：8 B 写进 report'),
                 ('C:hw', 'M:td', BLUE, 'TD 退休：CC = NoError'),
                 ('M:td', 'M:done', BLUE, '串进 Done 队列，写 HccaDoneHead'),
                 ('C:hw', 'R:HcInterruptStatus', BLUE, '置 WDH'),
                 ('R:HcInterruptStatus', 'C:irq', RED, 'WDH & HcInterruptEnable → IRQ')]),
    dict(hc='ohci', t='OHCI-4 CPU：ohci_irq 读 WDH、摘完成队列 → giveback → hid_irq_in 出 KEY_L → 再提交一个 TD',
         d=['ohci_irq：读 HcInterruptStatus = WDH，写 1 清除；读 HccaDoneHead 后清 0；dl_done_list 把 TD 倒序成完成顺序，finish_urb。',
            'usb_hcd_giveback_urb（Linux 的 HCD_BH 放到 BH 里）→ hid_irq_in → hid_input_report → KEY_L；回调末尾 usb_submit_urb：新 TD 挂回 ED。'],
         regs={'HcInterruptStatus': ('0', '写 1 清除了 WDH')}, hot={'HcInterruptStatus': 'irq'},
         mem={'hcca': ['InterruptTable[32]', '', 'FrameNumber', 'DoneHead = 0（ohci_irq 清掉）'],
              'td': ['新 TD：CC = 0xF', 'CBP → report', '挂在 ED 尾巴上', ''],
              'urb': ['SUBMITTED → IDLE → complete()', 'hid_irq_in 里重新提交', 'SUBMITTED'],
              'swq': ['只有 Linux 的 BH 队列：giveback 在那里调 complete', '没有 retry 队列：下一问还是硬件按表发', '']},
         chg=['hcca', 'done', 'td', 'ed', 'urb', 'swq'],
         ctx={'irq': ('RUNNING：清 WDH，摘 DoneHead → finish_urb', 1), 'bh': ('giveback → complete(urb)', 1),
              'cls': ('hid_irq_in：KEY_L 按下；usb_submit_urb', 1)},
         arrows=[('C:irq', 'R:HcInterruptStatus', RED, '读 WDH，写 1 清除'),
                 ('C:irq', 'M:done', RED, '读 DoneHead → dl_done_list'),
                 ('C:irq', 'C:bh', RED, 'finish_urb → giveback'),
                 ('C:bh', 'M:urb', PURP, 'urb->complete(urb)'),
                 ('C:bh', 'C:cls', PURP, 'hid_irq_in → KEY_L'),
                 ('C:cls', 'M:td', GREEN, 'usb_submit_urb：新 TD 挂回 ED')]),
    # ------------------------------------------------------------------ EHCI
    dict(hc='ehci', t='EHCI-1 登记一次：qTD 挂进键盘的 QH；QH 早已按 8 ms 挂进周期帧表，split 的微帧写在 S-mask / C-mask 里',
         d=['set_config 时 ehci 建好 QH：端点特征里有 Hub addr 1、Port 3（TT 信息），S-mask 选 SSPLIT 的微帧、C-mask 选 CSPLIT 的微帧，',
            '再把 QH 每隔 8 项挂进周期帧表。这次只填一个 qTD（Active、PID = IN、8 B、IOC）接到 QH 后面。USBCMD.PSE 开机就开了。'],
         regs={'USBCMD': ('RS·PSE·ITC', '周期调度开着'), 'USBSTS': ('0', ''), 'USBINTR': ('USBINT·USBERRINT·PCD', '不开 FRI'),
               'FRINDEX': ('每 125 µs +1', '硬件自增'), 'PERIODICLISTBASE': ('帧表物理地址', ''), 'PORTSC[1]': ('CCS·PE·高速', 'Hub 接在这里')},
         hot={}, mem={'fl': ['第 n 帧读第 n % 1024 项', '每 8 项指向键盘 QH（8 ms 一次）', ''],
                      'qh': ['addr 4 · EP1 · EPS = 低速 · MPS 8', 'Hub addr 1 · Port 3：硬件据此做 split', 'S-mask 0x01：第 0 微帧发 SSPLIT',
                             'C-mask 0x1c：第 2–4 微帧发 CSPLIT', 'next qTD → 新 qTD'],
                      'qtd': ['token：Active · PID IN · 8 B · IOC', 'buffer → report', 'dt：toggle 由硬件回写', ''],
                      'urb': ['usb_submit_urb(hid->urbin)', 'ehci_urb_enqueue → qh_append_tds', 'SUBMITTED'],
                      'report': ['00 × 8', ''], 'swq': _NOSW},
         chg=['qtd', 'qh', 'urb'], ctx={'cls': ('usb_submit_urb：probe 里提交一次，以后每次回调里再提交', 1)},
         arrows=[('C:cls', 'M:urb', GREEN, 'usb_submit_urb(hid->urbin)'),
                 ('M:urb', 'M:qtd', PURP, 'qh_append_tds：填 qTD（Active、IOC）'),
                 ('M:qtd', 'M:qh', PURP, '接到 QH 的 next qTD'),
                 ('M:qh', 'M:fl', BLUE, 'QH 早已每 8 项挂进帧表')]),
    dict(hc='ehci', t='EHCI-2 空闲：硬件在 S-mask 的微帧发 SSPLIT，在 C-mask 的微帧发 CSPLIT；NAK 时 qTD 仍 Active，CPU 不知道',
         d=['每 125 µs：FRINDEX +1；每 1 ms 读帧表[FRINDEX/8] → 走到键盘 QH。第 0 微帧（S-mask）发 SSPLIT + IN；TT 在低速线上问键盘；',
            '第 2–4 微帧（C-mask）发 CSPLIT + IN，拿回 NAK：硬件把 qTD 留成 Active，8 ms 后再来。DWC2 里这些全要 CPU 在 IRQ 里做。'],
         regs={'FRINDEX': ('…+1', '每 125 µs 硬件自增'), 'USBSTS': ('0', '没有 USBINT：NAK 不算完成')},
         hot={'FRINDEX': 'hw', 'USBSTS': 'hw'},
         mem={'qtd': ['token：仍 Active', 'NAK 不改 qTD', '下个周期再问', '']},
         chg=['fl', 'qh', 'qtd'], ctx={'hw': ('RUNNING：S-mask 发 SSPLIT，C-mask 发 CSPLIT，收 NAK', 1),
                                     'cpu': ('跑别的进程：split 和 NAK 都没有中断', 1)},
         pk=[P_spl('hs', 0, 3, 'S-mask 微帧：硬件发'), P_tok('hs', 'IN', 4, 1, '来自 QH'),
             P_tok('ls', 'IN', 4, 1, 'TT 代问', 'TT'), P_hs('ls', 'u', 'NAK', '键盘没变化', '键盘'),
             P_spl('hs', 1, 3, 'C-mask 微帧：硬件发'), P_tok('hs', 'IN', 4, 1, '来自 QH'),
             P_hs('hs', 'u', 'NAK', 'qTD 仍 Active', 'Hub')],
         kbd='EP1：没变化 → NAK',
         seq=['a0', 'a1', 'a2', 'a3', 'p0', 'p1', 'p2', 'p3', 'a4', 'p4', 'p5', 'p6', 'a5'],
         arrows=[('R:FRINDEX', 'C:hw', BLUE, '每 125 µs 微帧号 +1'),
                 ('C:hw', 'M:fl', BLUE, '读帧表[FRINDEX / 8]'),
                 ('M:fl', 'M:qh', BLUE, '走到键盘 QH'),
                 ('M:qh', 'P:0', BLUE, 'S-mask 微帧：SSPLIT + IN'),
                 ('M:qh', 'P:4', BLUE, 'C-mask 微帧：CSPLIT + IN'),
                 ('P:6', 'M:qtd', BLUE, 'NAK：qTD 仍 Active')]),
    dict(hc='ehci', t='EHCI-3 按下 l：CSPLIT 带回 DATA0 → DMA 进 report；qTD 写回 Active = 0、剩 0 B、toggle；IOC → USBINT → IRQ',
         d=['同样的 SSPLIT / CSPLIT，这次 TT 交回键盘的 DATA0 00 00 0f …。硬件把 8 B 写进 qTD 的 buffer（report），',
            '回写 qTD token：Active = 0、Total Bytes = 0、dt 翻转；因为 IOC，到 ITC 阈值置 USBSTS.USBINT → 中断。'],
         regs={'USBSTS': ('USBINT', 'IOC 的 qTD 完成了')}, hot={'USBSTS': 'hw'},
         mem={'qtd': ['token：Active = 0 · Total = 0', 'buffer → report（已写入）', 'dt 翻转：下次 DATA1', ''],
              'report': ['00 00 0f 00 00 00 00 00 ← DMA', '0x0f = l']},
         chg=['qtd', 'report'], ctx={'hw': ('RUNNING：CSPLIT 收数据 → DMA → 回写 qTD', 1)},
         pk=[P_spl('hs', 0, 3, 'S-mask'), P_tok('hs', 'IN', 4, 1, ''), P_tok('ls', 'IN', 4, 1, 'TT 代问', 'TT'),
             P_dat('ls', 'u', 'DATA0', '00 00 0f 00 00 00 00 00', '存进 TT', '键盘'), P_hs('ls', 'd', 'ACK', 'TT 替主机回', 'TT'),
             P_spl('hs', 1, 3, 'C-mask'), P_tok('hs', 'IN', 4, 1, ''),
             P_dat('hs', 'u', 'DATA0', '00 00 0f 00 00 00 00 00', 'DMA → report', 'Hub')],
         kbd='EP1：按下 l → DATA0，收 ACK 翻 DATA1',
         seq=['p0', 'p1', 'p2', 'p3', 'p4', 'p5', 'p6', 'p7', 'a0', 'a1', 'a2', 'a3'],
         arrows=[('P:7', 'M:report', GREEN, 'DMA：8 B 写进 report'),
                 ('C:hw', 'M:qtd', BLUE, '回写 token：Active = 0'),
                 ('C:hw', 'R:USBSTS', BLUE, 'IOC → 置 USBINT'),
                 ('R:USBSTS', 'C:irq', RED, 'USBINT & USBINTR → IRQ')]),
    dict(hc='ehci', t='EHCI-4 CPU：ehci_irq 清 USBSTS → 扫周期调度里的 QH → giveback → hid_irq_in → 再挂一个 qTD',
         d=['ehci_irq：读 USBSTS，写 1 清 USBINT；scan_intr → qh_completions：看 qTD 的 Active = 0、剩余字节 → 实收 8 B。',
            'giveback（BH）→ hid_irq_in → KEY_L；回调末尾 usb_submit_urb：新 qTD 接到 QH。下一问仍是硬件按帧表发。'],
         regs={'USBSTS': ('0', '写 1 清除了 USBINT')}, hot={'USBSTS': 'irq'},
         mem={'qtd': ['新 qTD：Active · IN · 8 B · IOC', 'buffer → report', '', ''],
              'urb': ['SUBMITTED → IDLE → complete()', 'hid_irq_in 里重新提交', 'SUBMITTED'],
              'swq': ['只有 Linux 的 BH 队列：giveback 在那里调 complete', '没有 retry 队列', '']},
         chg=['qtd', 'qh', 'nodone', 'urb', 'swq'],
         ctx={'irq': ('RUNNING：清 USBINT，scan_intr → qh_completions', 1), 'bh': ('giveback → complete(urb)', 1),
              'cls': ('hid_irq_in：KEY_L 按下；usb_submit_urb', 1)},
         arrows=[('C:irq', 'R:USBSTS', RED, '写 1 清 USBINT'),
                 ('C:irq', 'M:nodone', RED, 'scan_intr → qh_completions'),
                 ('C:irq', 'C:bh', RED, 'giveback'),
                 ('C:bh', 'M:urb', PURP, 'urb->complete(urb)'),
                 ('C:bh', 'C:cls', PURP, 'hid_irq_in → KEY_L'),
                 ('C:cls', 'M:qtd', GREEN, 'usb_submit_urb：新 qTD')]),
    dict(hc='map', t='EHCI 没有通道：DWC2 一个通道的那组寄存器，在 EHCI 里就是这个端点的 QH + qTD',
         d=['QH = 一个端点（长期挂在帧表上：地址、MPS、Hub / 口、S/C-mask、overlay）；qTD = 一次传输（字节数、PID、Active、状态、缓冲区）。',
            '左边每一格，DWC2 每次轮询都要 CPU 重写或软件记；右边对应的字段登记时写一次，之后主控自己读写。圆圈按顺序点亮每一组对应。']),
    # ------------------------------------------------------------------ xHCI
    dict(hc='xhci', t='xHCI-1 登记一次：在端点的传输环上放一个 Normal TRB，再敲一下门铃',
         d=['Configure Endpoint 时 EP Context 已写好：类型 = 中断 IN、Interval、MPS 8、TR Dequeue Pointer；Slot Context 里有 TT 的 Hub slot 和口号。',
            '这次：xhci_queue_intr_tx 在环上放 Normal TRB（buffer = report、8 B、IOC、Cycle 位），写 DB[slot] = 3（DCI）敲门铃。'],
         regs={'USBCMD': ('R/S·INTE', '运行、开中断'), 'USBSTS': ('0', ''), 'DCBAAP': ('设备上下文表地址', ''),
               'IMAN[0]': ('IE = 1', ''), 'IMOD[0]': ('间隔（例如 40 µs）', '中断限速'), 'ERDP[0]': ('事件环出队位置', ''),
               'DB[slot]': ('3', '敲门铃：DCI 3 = EP1 IN')},
         hot={'DB[slot]': 'cls'},
         mem={'slot': ['Route String 3 · Speed = 低速', 'TT Hub Slot · TT Port 3', '硬件据此做 split'],
              'epctx': ['EP Type = 中断 IN · MPS 8', 'Interval：8 ms（2^n × 125 µs）', 'TR Dequeue Pointer → 环上的 TRB'],
              'ring': ['Normal TRB：buffer → report · 8 B', 'IOC = 1 · Cycle = 1', 'Link TRB 绕回'],
              'ev': ['Transfer Event 将写在这里', 'Cycle 位翻转标记新事件', ''],
              'urb': ['usb_submit_urb(hid->urbin)', 'xhci_queue_intr_tx', 'SUBMITTED'], 'report': ['00 × 8', ''], 'swq': _NOSW},
         chg=['ring', 'urb', 'epctx'], ctx={'cls': ('usb_submit_urb：probe 里提交一次，以后每次回调里再提交', 1)},
         arrows=[('C:cls', 'M:urb', GREEN, 'usb_submit_urb(hid->urbin)'),
                 ('M:urb', 'M:ring', PURP, 'xhci_queue_intr_tx：放 Normal TRB'),
                 ('M:ring', 'R:DB[slot]', PURP, '写 DB[slot] = 3：敲门铃'),
                 ('R:DB[slot]', 'C:hw', BLUE, '硬件接手这个端点')]),
    dict(hc='xhci', t='xHCI-2 空闲：硬件按 EP Context 的 Interval 每 8 ms 调度一次；split 用 Slot Context 的 TT 信息，NAK 都在硬件里',
         d=['硬件自己记着每个周期端点下次该什么时候问：到点从 TR Dequeue Pointer 取 TRB，按 Slot Context 的 TT Hub / Port 发 SSPLIT、CSPLIT。',
            '拿回 NAK：TRB 不完成、不写事件、不中断；下个 Interval 再来。CPU 敲过一次门铃以后就不管了。'],
         regs={'USBSTS': ('0', '没有 EINT：NAK 不产生事件'), 'IMAN[0]': ('IE = 1 · IP = 0', '')},
         hot={'USBSTS': 'hw', 'IMAN[0]': 'hw'},
         mem={'ring': ['Normal TRB 还在：没完成', 'Dequeue 不动', '']},
         chg=['epctx', 'slot', 'ring'], ctx={'hw': ('RUNNING：按 Interval 调度 → SSPLIT / CSPLIT → 收 NAK', 1),
                                            'cpu': ('跑别的进程：split 和 NAK 都没有中断', 1)},
         pk=[P_spl('hs', 0, 3, 'TT 信息来自 Slot Context'), P_tok('hs', 'IN', 4, 1, ''),
             P_tok('ls', 'IN', 4, 1, 'TT 代问', 'TT'), P_hs('ls', 'u', 'NAK', '键盘没变化', '键盘'),
             P_spl('hs', 1, 3, '硬件自己发'), P_tok('hs', 'IN', 4, 1, ''),
             P_hs('hs', 'u', 'NAK', 'TRB 不完成', 'Hub')],
         kbd='EP1：没变化 → NAK',
         seq=['a0', 'a1', 'a2', 'p0', 'p1', 'p2', 'p3', 'p4', 'p5', 'p6', 'a3'],
         arrows=[('C:hw', 'M:epctx', BLUE, '按 Interval：这个端点到点了'),
                 ('M:epctx', 'M:ring', BLUE, '从 TR Dequeue Pointer 取 TRB'),
                 ('M:slot', 'P:0', BLUE, 'TT Hub / Port：硬件发 SSPLIT'),
                 ('P:6', 'M:ring', BLUE, 'NAK：TRB 不完成')]),
    dict(hc='xhci', t='xHCI-3 按下 l：DATA0 → DMA 进 report；硬件在事件环写 Transfer Event，置 IMAN.IP → 中断（受 IMOD 限速）',
         d=['CSPLIT 带回 DATA0 00 00 0f …：硬件把 8 B 写进 TRB 的 buffer（report），toggle 记在端点里；',
            '在事件环写 Transfer Event TRB（Completion Code = Success、剩余 0 B、指向那个 TRB），置 USBSTS.EINT、IMAN.IP → MSI / IRQ。'],
         regs={'USBSTS': ('EINT', '有事件'), 'IMAN[0]': ('IE = 1 · IP = 1', '中断挂起')}, hot={'USBSTS': 'hw', 'IMAN[0]': 'hw'},
         mem={'ev': ['Transfer Event：CC = Success', '剩余 0 B · 指向那个 TRB · Slot / EP', 'Cycle 位翻转：新事件'],
              'ring': ['TRB 完成：Dequeue 前移', '', ''], 'report': ['00 00 0f 00 00 00 00 00 ← DMA', '0x0f = l']},
         chg=['ev', 'ring', 'report'], ctx={'hw': ('RUNNING：收数据 → DMA → 写事件 → 置 IP', 1)},
         pk=[P_spl('hs', 0, 3, ''), P_tok('hs', 'IN', 4, 1, ''), P_tok('ls', 'IN', 4, 1, 'TT 代问', 'TT'),
             P_dat('ls', 'u', 'DATA0', '00 00 0f 00 00 00 00 00', '存进 TT', '键盘'), P_hs('ls', 'd', 'ACK', 'TT 替主机回', 'TT'),
             P_spl('hs', 1, 3, ''), P_tok('hs', 'IN', 4, 1, ''),
             P_dat('hs', 'u', 'DATA0', '00 00 0f 00 00 00 00 00', 'DMA → report', 'Hub')],
         kbd='EP1：按下 l → DATA0，收 ACK 翻 DATA1',
         seq=['p0', 'p1', 'p2', 'p3', 'p4', 'p5', 'p6', 'p7', 'a0', 'a1', 'a2', 'a3'],
         arrows=[('P:7', 'M:report', GREEN, 'DMA：8 B 写进 report'),
                 ('C:hw', 'M:ev', BLUE, '写 Transfer Event TRB'),
                 ('C:hw', 'R:IMAN[0]', BLUE, '置 IP（EINT）'),
                 ('R:IMAN[0]', 'C:irq', RED, 'IP & IE，IMOD 到点 → IRQ')]),
    dict(hc='xhci', t='xHCI-4 CPU：xhci_irq 清 EINT / IP → 读事件环 → giveback → hid_irq_in → 再放一个 TRB、敲门铃',
         d=['xhci_irq：写 1 清 USBSTS.EINT、IMAN.IP；读事件环上 Cycle 位对得上的事件 → handle_tx_event：CC = Success、实收 8 B；更新 ERDP、清 EHB。',
            'giveback（BH）→ hid_irq_in → KEY_L；回调末尾 usb_submit_urb：新 Normal TRB 放上环，再敲 DB[slot]。'],
         regs={'USBSTS': ('0', '写 1 清了 EINT'), 'IMAN[0]': ('IE = 1 · IP = 0', '写 1 清了 IP'), 'ERDP[0]': ('前移一格', 'EHB 写 1 清')},
         hot={'USBSTS': 'irq', 'IMAN[0]': 'irq', 'ERDP[0]': 'irq', 'DB[slot]': 'cls'},
         mem={'ev': ['事件已读：ERDP 前移', '', ''], 'ring': ['新 Normal TRB：buffer → report', 'IOC = 1', ''],
              'urb': ['SUBMITTED → IDLE → complete()', 'hid_irq_in 里重新提交', 'SUBMITTED'],
              'swq': ['只有 Linux 的 BH 队列：giveback 在那里调 complete', '没有 retry 队列', '']},
         chg=['ev', 'ring', 'urb', 'swq'],
         ctx={'irq': ('RUNNING：清 EINT / IP，读事件环，handle_tx_event', 1), 'bh': ('giveback → complete(urb)', 1),
              'cls': ('hid_irq_in：KEY_L 按下；usb_submit_urb', 1)},
         arrows=[('C:irq', 'R:IMAN[0]', RED, '写 1 清 IP（和 USBSTS.EINT）'),
                 ('C:irq', 'M:ev', RED, '读 Transfer Event'),
                 ('C:irq', 'R:ERDP[0]', RED, '更新 ERDP，清 EHB'),
                 ('C:irq', 'C:bh', RED, 'handle_tx_event → giveback'),
                 ('C:bh', 'C:cls', PURP, 'hid_irq_in → KEY_L'),
                 ('C:cls', 'M:ring', GREEN, 'usb_submit_urb：新 TRB'),
                 ('M:ring', 'R:DB[slot]', GREEN, '敲门铃 DB[slot] = 3')]),
    # ------------------------------------------------------------------ DWC2
    dict(hc='mapx', t='xHCI 也没有通道：DWC2 一个通道的那组寄存器，在 xHCI 里分散到 Context、三种环和门铃',
         d=['Slot / EP Context = 设备和端点是谁（Configure Endpoint 时由命令环建好）；Transfer Ring 上的 TRB = 一次传输；Event Ring = 结果；Doorbell = 开始。',
            '左边每一格，DWC2 每次轮询都要 CPU 重写或软件记；右边对应的在 xHCI 里登记一次、或者干脆藏在主控内部。圆圈按顺序点亮每一组对应。']),
    dict(hc='dwc2', t='DWC2（本内核）一轮空闲轮询：没有调度表，节拍靠定时器 + pid 8，split 和 NAK 都要 CPU 在 IRQ / kworker 里做',
         d=['同一只低速键盘、同一个 Hub：别的控制器里“硬件按表发、NAK 吞掉”的每一步，这里都要软件做：定时器到点 → pid 8 写 CHENA → SSPLIT 后 IRQ 9',
            '→ 快速路径发 CSPLIT → NAK 再 IRQ 9 → system_wq 读结果 → retry_work 挂回定时链表。每 10 ms 一轮：2 次 IRQ、2 次 kworker 唤醒。详见 6f。'],
         regs={'GINTMSK': ('0x02000000', '只开 HCHINT'), 'HAINTMSK': ('0xc0', 'ch6、ch7'), 'HCCHAR6': ('CHENA', '每轮软件写'),
               'HCSPLT6': ('8000c083 / 8001c083', 'SSPLIT / CSPLIT 软件切换'), 'HCTSIZ6': ('DATA0 · 8 B', 'toggle 软件维护'),
               'HCINT6': ('0x22 → 0x12', '每轮两次完成')},
         hot={'HCCHAR6': 'per', 'HCSPLT6': 'irq', 'HCINT6': 'hw'},
         mem={'dly': ['interrupt_rx[0].retry_work（+1 tick）', ''], 'per': ['interrupt_rx[0].retry_work.work', ''],
              'sys': ['interrupt_rx[0].work', ''],
              'r0': ['pending / inflight / complete_split', 'toggle、last_issue_frame', '全由软件维护'],
              'report': ['00 × 8', ''], 'swq': ['没有：DWC2 只有 8 个通道和寄存器，', '谁什么时候发、发 SSPLIT 还是 CSPLIT，', '每一相都由 CPU 写寄存器决定。']},
         chg=['dly', 'per', 'sys', 'r0'],
         ctx={'tick': ('每 10 ms 扫 delayed_head', 1), 'per': ('取 retry_work → rx_start 写 CHENA', 1),
              'irq': ('每轮 2 次：SSPLIT 完 → 发 CSPLIT；NAK → 排工单', 1), 'sys': ('NAK 分支 → retry_work 挂回定时链表', 1),
              'cls': ('空闲时不醒：只有数据才排 rx_work', 0)},
         pk=[P_spl('hs', 0, 3, 'pid 8 写'), P_tok('hs', 'IN', 4, 1, ''),
             P_tok('ls', 'IN', 4, 1, 'TT 代问', 'TT'), P_hs('ls', 'u', 'NAK', '键盘没变化', '键盘'),
             P_spl('hs', 1, 3, 'IRQ 里写'), P_tok('hs', 'IN', 4, 1, ''),
             P_hs('hs', 'u', 'NAK', 'HCINT6 = 0x12 → IRQ', 'Hub')],
         kbd='EP1：没变化 → NAK',
         seq=['a0', 'a1', 'a2', 'a3', 'p0', 'p1', 'a4', 'p2', 'p3', 'a5', 'p4', 'p5', 'p6', 'a6', 'a7', 'a8', 'a9'],
         arrows=[('C:tick', 'M:dly', GREEN, '每 10 ms：到期'),
                 ('M:dly', 'M:per', GREEN, '搬进 dwc2_periodic_wq'),
                 ('C:per', 'M:per', ORANGE, 'pid 8 取出'),
                 ('C:per', 'R:HCCHAR6', ORANGE, 'rx_start：CHENA'),
                 ('R:HCINT6', 'C:irq', RED, 'SSPLIT 完 → IRQ 9'),
                 ('C:irq', 'R:HCSPLT6', RED, '快速路径：COMPSPLT + CHENA'),
                 ('R:HCINT6', 'C:irq', RED, 'NAK → IRQ 9'),
                 ('C:irq', 'M:sys', RED, 'schedule_work'),
                 ('C:sys', 'M:sys', PURP, '取出：NAK 分支'),
                 ('M:sys', 'M:dly', PURP, 'retry_work 挂回定时链表')]),
    dict(hc='cmp', t='对比：谁决定什么时候问、NAK 让谁知道、一次按键要几次中断',
         d=['线上四家一样：主机按 bInterval 轮询，键盘没变化就回 NAK。不同的是“轮询”由谁来做：OHCI / EHCI / xHCI 把它写进内存里的调度表交给硬件，',
            'CPU 只在有数据时被中断一次；DWC2 没有调度表，本内核用定时器 + pid 8 布防、每一相一次 IRQ 9，空闲键盘也要 CPU 每 10 ms 跑一轮。']),
]

CMP_ROWS = [
    ('谁决定“什么时候问”', '硬件：HCCA 中断表（1 ms 一帧）', '硬件：周期帧表 + S/C-mask', '硬件：EP Context 的 Interval',
     'CPU：定时链表 → pid 8 写 CHENA'),
    ('低速键盘在 Hub 后的 split', '不需要：根口直接跑低速', '硬件按 S-mask / C-mask 发', '硬件按 Slot Context 的 TT 信息发',
     'CPU：IRQ 9 快速路径里等 2 微帧再写 CSPLIT'),
    ('NAK 谁处理、CPU 知不知道', '硬件：TD 不退休，CPU 不知道', '硬件：qTD 仍 Active，CPU 不知道', '硬件：TRB 不完成，CPU 不知道',
     'CPU：IRQ 9 + system_wq 读结果，再排 retry'),
    ('DATA toggle', '硬件：ED 的 C 位', '硬件：qTD / QH overlay 的 dt', '硬件：端点内部', '软件：interrupt_in_toggle ^= 1'),
    ('完成记录写在哪', 'HCCA.DoneHead + TD 的 CC', 'qTD token（Active = 0）', '事件环上的 Transfer Event', 'HCINT6 / HCTSIZ6 寄存器'),
    ('空闲键盘每秒的 IRQ', '0', '0', '0', '≈ 200（每 10 ms 2 次）+ ch7 Hub ≈ 4'),
    ('空闲键盘每秒的软件唤醒', '0', '0', '0', '≈ 100 次 pid 8 + 100 次 system_wq'),
    ('按一次 l（按下 + 松开）的 IRQ', '2', '2', '2（IMOD 可再合并）', '2 次数据 IRQ + 期间照常的轮询 IRQ'),
]


# --------------------------------------------------------------------------- compare figure: memory drawn as real structures
class MemCol:
    """one memory column: panels stacked top-down, each registered as an arrow anchor"""

    def __init__(self, o, box, chg, x, w, y):
        self.o, self.box, self.chg, self.x, self.w, self.y = o, box, set(chg), x, w, y

    def lit(self, *keys):
        return any(k in self.chg for k in keys)

    def panel(self, key, h, title, desc, col, bg, dash=False, alias=()):
        y, o, x = self.y, self.o, self.x
        on = self.lit(key, *alias)
        o.rect(x, y, self.w, h, bg if on else '#ffffff', col, rx=5, sw=2.8 if on else 1.1, dash='6 4' if dash else None)
        o.text(x + 10, y + 19, title, 13.5, col, weight='600')
        o.text(x + 22 + sum(1 if ord(ch) > 255 else 0.62 for ch in title) * 13.5, y + 19, desc, 11.5, GREY)
        if on:
            o.text(x + self.w - 10, y + 19, '本步改了', 11, col, anchor='end', weight='600')
        for k in (key,) + tuple(alias):
            self.box['M:' + k] = (x, y, self.w, h, 1)
        self.y += h + 10
        return y

    def cell(self, x, y, w, h, label, col=INK, bg='#ffffff', st=None, size=11.5, mono=False, dash=False, sub=None, bold=False):
        o = self.o
        o.rect(self.x + x, y, w, h, bg, st or col, rx=3, sw=1.1, dash='4 3' if dash else None)
        cx = self.x + x + w / 2
        if sub is None:
            o.text(cx, y + h / 2 + size * 0.36, label, size, col, anchor='middle', mono=mono, weight='600' if bold else None)
        else:
            o.text(cx, y + h / 2 - 3, label, size, col, anchor='middle', weight='600')
            o.text(cx, y + h / 2 + 12, sub, size - 1, INK, anchor='middle', mono=True)

    def arr(self, pts, col=BLUE, dash=False):
        self.o.path([(self.x + a, b) for a, b in pts], col, sw=1.4, dash='4 3' if dash else None)

    def txt(self, x, y, s, size=11.5, fill=INK, **kw):
        self.o.text(self.x + x, y, s, size, fill, **kw)

    def report(self, s, note):
        y = self.panel('report', 58, 'report 缓冲（transfer_buffer）', '8 字节报告 · 绿 = 数据', GREEN, GREEN_L)
        vals = ['00', '00', '0f', '00', '00', '00', '00', '00'] if s >= 3 else ['00'] * 8
        for i, v in enumerate(vals):
            self.cell(10 + i * 34, y + 28, 30, 22, v, RED if v == '0f' else INK, '#ffffff', GREEN, 11, True)
        self.txt(300, y + 38, note[0], 11.5)
        self.txt(300, y + 52, note[1], 11, GREY)
        if s >= 3:
            self.txt(self.w - 10, y + 45, '0x0f = l', 12, RED, anchor='end', weight='600')

    def urb(self, s, hcpriv):
        y = self.panel('urb', 60, 'struct urb（hid->urbin）', '只有 CPU 读写', PURP, PURP_L)
        st = {1: 'SUBMITTED', 2: 'SUBMITTED', 3: 'SUBMITTED（CPU 还不知道）', 4: 'IDLE → complete → SUBMITTED'}[s]
        x = 10
        for lab, wd in [(f'status：{st}', 250), (f'hcpriv {hcpriv}', 200), ('buffer → report', 120), ('complete = hid_irq_in', 170)]:
            self.cell(x, y + 28, wd, 24, lab, PURP if lab.startswith('status') else INK, '#ffffff', PURP, 11)
            x += wd + 6

    def swq(self, s, extra='下一问仍是硬件按表发'):
        y = self.panel('swq', 54, 'HCD 的软件队列', '（Linux 驱动）', PURP, PURP_L, dash=True)
        self.cell(10, y + 26, 200, 22, 'retry / 定时队列：没有', GREY, '#ffffff', '#bbb', 11, dash=True)
        self.cell(220, y + 26, 250, 22, 'BH：giveback_urb_bh（HCD_BH）', PURP, PURP_L if s == 4 else '#ffffff', PURP, 11)
        self.txt(484, y + 41, extra if s != 4 else 'BH 里调 urb->complete', 11.5, INK if s == 4 else GREY)


def uf_strip(m, title, desc, per, asy, hot):
    """one 1 ms frame as 8 microframes: per[k] = (text, busy) for the periodic part, asy[k] for the async part"""
    yu = m.panel('uf', 124, title, desc, BLUE, BLUE_L)
    cw = (m.w - 20) / 8
    for k in range(8):
        x = 10 + k * cw
        m.txt(x + cw / 2, yu + 38, f'µf{k}' + ('（S-mask）' if k == 0 else '（C-mask）' if k in (2, 3, 4) else ''), 10, GREY, anchor='middle')
        txt, busy = per.get(k, ('（没有周期项）', False))
        pw = (cw - 6) * (0.34 if busy else 0.06)
        m.o.rect(m.x + x + 3, yu + 44, pw, 12, BLUE, BLUE, rx=1, sw=0.6)
        m.o.rect(m.x + x + 3 + pw, yu + 44, cw - 6 - pw, 12, '#cfe0f7', BLUE, rx=1, sw=0.6)
        t8 = m.x + x + 3 + (cw - 6) * 0.8
        m.o.add(f'<line x1="{t8}" y1="{yu + 41}" x2="{t8}" y2="{yu + 59}" stroke="{RED}" stroke-width="1" stroke-dasharray="2 2"/>')
        m.o.lines(m.x + x + 4, yu + 74, wrap(txt, (cw - 8) / 10.5)[:2], 10, gap=12,
                  fill=RED if ('p', k) in hot else (BLUE if busy else '#999'))
        m.o.lines(m.x + x + 4, yu + 100, wrap(asy.get(k, ''), (cw - 8) / 10.5)[:2], 10, gap=12,
                  fill=RED if ('a', k) in hot else GREY)
        if k:
            m.o.add(f'<line x1="{m.x + x}" y1="{yu + 32}" x2="{m.x + x}" y2="{yu + 118}" stroke="#d5e2f2" stroke-width="1"/>')


def mem_ohci(m, s):
    y = m.panel('hcca', 100, 'HCCA', '256 B，HcHCCA 指向 · 主控每帧 DMA 读', BLUE, BLUE_L)
    m.txt(10, y + 48, 'int_table', 11, GREY, mono=True)
    for i in range(32):
        on = i % 8 == 3
        m.o.rect(m.x + 90 + i * 17, y + 34, 17, 20, BLUE if on else '#ffffff', BLUE, rx=1, sw=0.9)
    for i in (0, 3, 11, 19, 27, 31):
        m.txt(90 + i * 17 + 8.5, y + 66, str(i), 9.5, BLUE if i % 8 == 3 else GREY, anchor='middle')
    m.txt(650, y + 44, '第 n ms 用', 11, GREY)
    m.txt(650, y + 58, 'int_table[n % 32]', 11, GREY, mono=True)
    m.cell(10, y + 72, 160, 22, 'HccaFrameNumber', INK, '#ffffff', BLUE, 11, True)
    dh = {3: 'HccaDoneHead → TD', 4: 'HccaDoneHead = 0（HCD 清）'}.get(s, 'HccaDoneHead = 0')
    m.cell(178, y + 72, 230, 22, dh, BLUE if s == 3 else INK, BLUE_L if s == 3 else '#ffffff', BLUE, 11)
    m.txt(420, y + 88, '实心 4 格 → 键盘 ED（bInterval 10 → 8 ms）', 11.5, INK)
    y = m.panel('ed', 78, 'ED（键盘 EP1 IN）', 'set_config 时建好，挂进中断树的 8 ms 分支', BLUE, BLUE_L)
    head = {1: 'H 0 · C 0 → TD', 2: 'H 0 · C 0 → TD', 3: '= TailP · C 1（空）', 4: 'C 1 → 新 TD'}[s]
    x, pos = 10, {}
    for n, v, wd in [('hwINFO', 'FA 4·EN 1·低速·MPS 8', 230), ('hwTailP', '→ 哑 TD', 120), ('hwHeadP', head, 200),
                     ('hwNextED', '→ 同分支下一 ED', 170)]:
        m.cell(x, y + 28, wd, 40, n, BLUE, BLUE_L if (n == 'hwHeadP' and s >= 3) else '#ffffff', BLUE, 11.5, sub=v)
        pos[n] = x + wd / 2
        x += wd + 6
    y = m.panel('td', 92, 'TD 队列', 'HeadP 到 TailP 之间 = 待做的 TD；尾部总挂一个哑 TD', BLUE, BLUE_L)
    if s != 3:
        m.o.rect(m.x + 10, y + 30, 480, 54, '#ffffff', BLUE, rx=3, sw=1.1)
        m.txt(18, y + 44, 'TD（新 URB）' if s == 4 else 'TD（本 URB）', 11, BLUE, weight='600')
        cc = {1: 'CC 0xF 未做', 2: 'CC 0xF（NAK 不改）', 4: 'CC 0xF 未做'}[s]
        x = 16
        for n, wd in [(cc, 150), ('CBP → report', 120), ('NextTD → 哑 TD', 120), ('BE = report+7', 70)]:
            m.cell(x, y + 52, wd, 24, n, INK, BLUE_L, BLUE, 10.5, True)
            x += wd + 4
        m.arr([(492, y + 64), (508, y + 64)])
    else:
        m.txt(14, y + 56, 'TD 已退休：CC = 0、CBP = 0，', 12, BLUE, weight='600')
        m.txt(14, y + 74, '主控把它从 ED 摘下，串进 Done 队列', 12, BLUE)
    m.cell(512, y + 32, 140, 50, '哑 TD', GREY, '#ffffff', BLUE, 11.5, dash=True, sub='TailP 指这里')
    note = {1: ('ED.TailP 后移', '新 TD 进队'), 2: ('NAK：TD 原样留着', '下个 8 ms 再问'),
            3: ('HeadP = TailP', '队列空了'), 4: ('回调里重新提交', '新 TD 进队')}[s]
    m.txt(668, y + 52, note[0], 12, INK if s in (2, 3) else GREY, weight='600')
    m.txt(668, y + 70, note[1], 11.5, GREY)
    y = m.panel('done', 62, 'Done 队列', '主控把做完的 TD 串起，帧尾写 HccaDoneHead，置 WDH', BLUE, BLUE_L, alias=())
    m.cell(10, y + 30, 130, 24, 'HccaDoneHead', INK, BLUE_L, BLUE, 11, True)
    if s == 3:
        m.arr([(140, y + 42), (162, y + 42)])
        m.cell(164, y + 30, 190, 24, 'TD：CC 0 · CBP 0', BLUE, '#ffffff', BLUE, 11, bold=True)
        m.arr([(354, y + 42), (376, y + 42)])
        m.cell(378, y + 30, 34, 24, '0', GREY, '#ffffff', BLUE, 11)
        m.txt(430, y + 47, '等 CPU 来取', 11.5, INK)
    elif s == 4:
        m.txt(152, y + 47, '= 0：ohci_irq 读走 → dl_done_list 反转 → finish_urb', 11.5, INK)
    else:
        m.txt(152, y + 47, '= 0：空（NAK 不进 Done 队列）', 11.5, GREY)
    m.urb(s, '→ urb_priv：td[0]')
    m.report(s, ('TD.hwCBP 指向这里', '完成后主控把 hwCBP 写成 0'))
    m.swq(s)


def mem_ehci(m, s):
    cur = {1: 5, 2: 16, 3: 24, 4: 25}[s]
    kb = cur % 8 == 0
    y = m.panel('fl', 112, '周期帧表 frame[1024]', 'PERIODICLISTBASE 指向 · 每 1 ms 只读一项：第 (FRINDEX >> 3) % 1024 项', BLUE, BLUE_L)
    m.txt(10, y + 52, 'frame[]', 11, GREY, mono=True)
    for i in range(32):
        on, c = i % 8 == 0, i == cur
        m.o.rect(m.x + 90 + i * 17, y + 38, 17, 18, BLUE if on else '#ffffff', RED if c else BLUE, rx=1, sw=2.4 if c else 0.9)
    for i in (0, 8, 16, 24):
        m.txt(90 + i * 17 + 8.5, y + 34, str(i), 9.5, BLUE, anchor='middle')
        m.o.add(f'<line x1="{m.x + 90 + i * 17 + 8.5}" y1="{y + 56}" x2="{m.x + 90 + i * 17 + 8.5}" y2="{y + 66}" stroke="{BLUE}" stroke-width="1.2"/>')
    m.arr([(90 + 8.5, y + 66), (640, y + 66)])
    m.cell(640, y + 38, 26, 18, '…', GREY, '#ffffff', BLUE, 11)
    m.cell(670, y + 38, 60, 18, '[1023]', GREY, '#ffffff', BLUE, 10.5, True)
    m.cell(642, y + 58, 170, 18, '静态树 → 键盘 QH', BLUE, '#ffffff', BLUE, 10.5)
    m.txt(90 + cur * 17 + 8.5, y + 80, f'▲ 这 1 ms 读第 {cur} 项' + ('：链上有键盘 QH' if kb else '：链上没有键盘 QH'), 10.5, RED,
          anchor='middle' if cur < 20 else 'end', weight='600')
    m.txt(10, y + 100, '键盘 QH 只挂在第 0、8、16 … 项（实心）的链上 → 每 8 ms 问一次；读到其余 7 项的那 1 ms 不问键盘', 11, INK)
    per = {0: ('链上没有键盘 QH：不问', False)} if not kb else \
        {0: ('SSPLIT + IN（键盘 QH）', True), 2: ('CSPLIT + IN → NYET', True),
         3: ('CSPLIT + IN → ' + ('DATA0 8 B' if s == 3 else 'NAK'), True), 4: ('这次已结束：不发', False)}
    uf_strip(m, '这 1 ms 的 8 个微帧', '键盘 QH 的包就是 split 的两半：µf0 SSPLIT，µf2–4 CSPLIT · 深蓝 = 周期项，浅蓝 = 剩下给异步环',
             per, {0: '剩下给异步环'}, {('p', 3)} if s == 3 else set())
    y = m.panel('qh', 80, 'QH（键盘 EP1 IN）', '端点一个 · split 要的 Hub / 口和微帧都记在这里', BLUE, BLUE_L)
    ov = {1: 'token · DT 0', 2: 'Active · 等下一轮', 3: 'Active 0 · DT 1', 4: '→ 新 qTD'}[s]
    x = 10
    for n, v, wd in [('link', '→ 下一 QH', 100), ('EP 特征', 'addr 4·EP1·MPS 8·LS', 190), ('EP 能力', 'S 0x01·C 0x1c·Hub 1·口 3', 220),
                     ('cur qTD', '→ qTD', 90), ('overlay', ov, 170)]:
        m.cell(x, y + 30, wd, 40, n, BLUE, BLUE_L if (n == 'overlay' and s >= 2) else '#ffffff', BLUE, 11.5, sub=v)
        x += wd + 6
    y = m.panel('qtd', 92, 'qTD 队列', '每个 URB 一个 qTD，尾部挂一个哑 qTD', BLUE, BLUE_L)
    m.o.rect(m.x + 10, y + 30, 480, 54, '#ffffff', BLUE, rx=3, sw=1.1)
    m.txt(18, y + 44, 'qTD（新 URB）' if s == 4 else 'qTD（本 URB）', 11, BLUE, weight='600')
    tok = {1: 'Active · IN · 8 B · IOC', 2: 'Active（NAK 不改）', 3: 'Active 0 · 剩 0 B · DT 1', 4: 'Active · IN · 8 B · IOC'}[s]
    x = 16
    for n, wd in [('next → 哑', 80), (f'token：{tok}', 250), ('buf[0] → report', 130)]:
        m.cell(x, y + 52, wd, 24, n, RED if (s == 3 and n.startswith('token')) else INK, BLUE_L, BLUE, 10.5, n.startswith('buf'))
        x += wd + 4
    m.arr([(492, y + 64), (508, y + 64)])
    m.cell(512, y + 32, 140, 50, '哑 qTD', GREY, '#ffffff', BLUE, 11.5, dash=True, sub='Active = 0')
    note = {1: ('qh_append_tds', '接到 QH 后面'), 2: ('NAK：qTD 仍 Active', '8 ms 后再问'),
            3: ('原地写回 token', '不串任何链表'), 4: ('回调里重新提交', '新 qTD 接上')}[s]
    m.txt(668, y + 52, note[0], 12, INK if s in (2, 3) else GREY, weight='600')
    m.txt(668, y + 70, note[1], 11.5, GREY)
    y = m.panel('nodone', 62, '没有完成队列', '主控只在原地把 qTD.Active 清 0；HCD 自己扫', GREY, GREY_L, dash=True)
    m.txt(10, y + 47, 'HCD 的 intr_qh_list：', 11.5, PURP)
    x = 160
    for i, n in enumerate(['QH', '键盘 QH', 'QH']):
        m.cell(x, y + 30, 80, 24, n, PURP, PURP_L if (i == 1 and s == 4) else '#ffffff', PURP, 11, bold=i == 1)
        if i < 2:
            m.arr([(x + 80, y + 42), (x + 98, y + 42)], PURP)
        x += 100
    m.txt(470, y + 47, 'scan_intr 逐个看哪个 qTD 的 Active = 0' if s == 4 else 'ehci_irq 时 scan_intr 逐个看 Active', 11.5,
          INK if s == 4 else GREY)
    m.urb(s, '→ QH')
    m.report(s, ('qTD buf[0] 指向这里', '剩余字节写回 qTD token'))
    m.swq(s)


def mem_xhci(m, s):
    y = m.panel('ctx', 92, 'DCBAA → Device Context', 'Configure Endpoint 时建好 · 主控读写', BLUE, BLUE_L, alias=('slot', 'epctx'))
    m.txt(10, y + 44, 'DCBAA', 11, GREY, mono=True)
    for i, (n, wd) in enumerate([('[0]', 34), ('[1]', 34), ('[slot]', 54)]):
        m.cell(10 + sum([34, 34, 54][:i]) + 4 * i, y + 52, wd, 24, n, INK, '#ffffff', BLUE, 10.5, True)
    m.arr([(144, y + 64), (168, y + 64)])
    m.o.rect(m.x + 170, y + 28, 640, 58, '#ffffff', BLUE, rx=3, sw=1.1)
    x = 176
    epv = {1: 'Interval 8 ms · TR Deq', 2: '到点就调度 · TR Deq', 3: 'TR Deq 前移', 4: 'TR Deq · 已敲门铃'}[s]
    for n, v, wd, on in [('Slot', 'route 3·低速·TT 槽·口 3', 210, 'slot' in m.chg), ('EP0', '控制', 64, False),
                         ('EP1 OUT', '—', 76, False), ('EP1 IN · DCI 3', epv, 252, 'epctx' in m.chg)]:
        m.cell(x, y + 34, wd, 46, n, BLUE, BLUE_L if on else '#ffffff', BLUE, 11.5, sub=v)
        x += wd + 6
    y = m.panel('ring', 92, 'Transfer Ring（EP1 IN）', 'Normal TRB：buffer · 8 B · IOC；C 位分新旧', BLUE, BLUE_L)
    st = {1: (['Normal 旧', 'Normal 旧', '新 C=1', 'C=0', 'C=0', 'C=0'], 2, 3),
          2: (['Normal 旧', 'Normal 旧', '新 C=1', 'C=0', 'C=0', 'C=0'], 2, 3),
          3: (['Normal 旧', 'Normal 旧', '已完成', 'C=0', 'C=0', 'C=0'], 3, 3),
          4: (['Normal 旧', 'Normal 旧', '已完成', '新 C=1', 'C=0', 'C=0'], 3, 4)}[s]
    trbs, deq, enq = st
    for i, n in enumerate(trbs + ['Link']):
        x = 10 + i * 96
        m.cell(x, y + 30, 90, 26, n, BLUE if n.startswith('新') else (INK if n != 'C=0' else GREY),
               BLUE_L if n.startswith('新') else '#ffffff', BLUE, 11, dash=n == 'C=0', bold=n.startswith('新'))
    m.arr([(10 + 6 * 96 + 45, y + 56), (10 + 6 * 96 + 45, y + 62), (55, y + 62), (55, y + 57)], BLUE, True)
    m.txt(10 + enq * 96 + 45, y + 76, '↑ Enqueue（HCD 下一个写这）', 10.5, PURP, anchor='middle')
    m.txt(10 + deq * 96 + 45, y + 89, '↑ Dequeue（主控做到这）', 10.5, GREEN, anchor='middle')
    m.txt(700, y + 48, {2: 'NAK：TRB 不完成', 3: 'TRB 完成，Dequeue 前移'}.get(s, ''), 11.5, INK, weight='600')
    y = m.panel('ev', 66, 'Event Ring', '主控写，HCD 读 · ERDP 记处理到哪', BLUE, BLUE_L)
    cells = [('Cmd Cmpl（旧）', 130), ('Transfer Event C=1 · Success · 剩 0', 260) if s >= 3 else ('C=0', 70), ('C=0', 70), ('C=0', 70), ('…', 34)]
    x, xs = 10, []
    for i, (n, wd) in enumerate(cells):
        xs.append(x)
        m.cell(x, y + 28, wd, 24, n, BLUE if i == 1 and s >= 3 else (GREY if n == 'C=0' else INK),
               BLUE_L if (i == 1 and s == 3) else '#ffffff', BLUE, 11, dash=n == 'C=0', bold=i == 1 and s == 3)
        x += wd + 6
    m.txt(xs[2 if s == 4 else 1] + 4, y + 64, '↑ ERDP（HCD 处理到这）', 10.5, PURP)
    y = m.panel('cr', 54, 'Command Ring', 'HCD 写，CRCR 指向 · 键盘轮询用不到', BLUE, '#ffffff')
    x = 10
    for n, wd in [('Configure EP（旧）', 150), ('C=0', 70), ('…', 34)]:
        m.cell(x, y + 26, wd, 22, n, GREY, '#ffffff', BLUE, 11, dash=n == 'C=0')
        x += wd + 6
    m.urb(s, '→ urb_priv：td → TRB')
    m.report(s, ('Normal TRB 指向这里', '剩余长度写进 Transfer Event'))
    m.swq(s)


def mem_dwc2(m, s):
    y = m.panel('r0', 126, 'interrupt_rx[4]', 'struct dwc2_interrupt_request · 只有 CPU 读写', PURP, PURP_L)
    slots = [('[0] 键盘', ['urb → kbd->irq_urb', 'pending · inflight', 'complete_split · toggle', 'work · retry_work']),
             ('[1] 鼠标（若有）', ['urb → 鼠标的 URB', '和 [0] 轮流用 ch6']),
             ('[2]', ['urb = 0：空槽']), ('[3]', ['urb = 0：空槽'])]
    for i, (hd, ls) in enumerate(slots):
        x = 10 + i * 202
        m.o.rect(m.x + x, y + 28, 196, 74, '#ffffff', PURP, rx=3, sw=1.6 if i == 0 else 1.1, dash='4 3' if i > 1 else None)
        m.txt(x + 8, y + 42, hd, 11.5, PURP, weight='600')
        for j, l in enumerate(ls):
            m.txt(x + 8, y + 58 + j * 13, l, 10.5, INK if i < 2 else GREY, mono=True)
    m.txt(10, y + 118, 'interrupt_rx_inflight：哪个槽占着 ch6（−1 = 空闲）· interrupt_rx_rotate：轮转起点', 11.5, INK)
    y = m.panel('route', 54, 'usb_route[128]', '按设备地址查 · 只有 CPU 读', PURP, PURP_L)
    for i, n in enumerate(['[1]', '[2]', '[3]']):
        m.cell(10 + i * 44, y + 26, 40, 22, n, GREY, '#ffffff', PURP, 10.5, True)
    m.cell(144, y + 26, 290, 22, '[4] 键盘：hub 1 · port 3 · low_speed', PURP, '#ffffff', PURP, 11)
    m.txt(446, y + 42, 'rx_start 据此填 HCSPLT6（Hub / 口）', 11.5, INK)
    y = m.panel('wq', 28 + 4 * 30 + 4, '定时链表 + 工作队列', 'CPU 靠它们排“下一步”，代替主控的调度表', PURP, PURP_L)
    rows = [('dly', 'delayed_head', 'interrupt_rx[0].retry_work', '+1 tick 到期 → 搬进 dwc2_periodic_wq', ORANGE),
            ('per', 'dwc2_periodic_wq', 'retry_work.work', 'pid 8：pending = 1 → rx_start', ORANGE),
            ('sys', 'system_wq', 'interrupt_rx[0].work', 'kworker：dwc2_interrupt_urb_work', PURP),
            ('kbdq', 'usbkbd_wq', 'kbd->rx_work', 'usbkbd_rx_work：上报、重提交（只在有数据时）', GREEN)]
    for j, (key, q, item, run, c) in enumerate(rows):
        yy = y + 28 + j * 30
        on = key in m.chg
        m.o.rect(m.x + 8, yy, m.w - 16, 26, PURP_L if on else '#ffffff', c, rx=3, sw=2.4 if on else 1.1)
        m.txt(18, yy + 18, q, 11.5, c, mono=True, weight='600')
        m.cell(170, yy + 4, 230, 18, item, INK, PURP_L if on else '#fbf6ff', c, 10.5, True)
        m.arr([(402, yy + 13), (420, yy + 13)], c)
        m.txt(426, yy + 18, run, 11.5, INK if on else GREY)
        m.box['M:' + key] = (m.x + 8, yy, m.w - 16, 26, 1)
    m.report(1, ('HCDMA6 = DWC2_DMA_BUS(report)', '提交时 cache clean，完成后 invalidate'))
    y = m.panel('swq', 56, '硬件调度表：没有', 'DWC2 只有 8 个通道寄存器', GREY, GREY_L, dash=True)
    m.txt(10, y + 44, '发 SSPLIT 还是 CSPLIT、什么时候发，每一相都由 CPU 写 HCSPLT6 / HCCHAR6 决定；NAK 也要 CPU 读 HCINT6 才知道。', 11.5, INK)


MEM_DRAW = {'ohci': mem_ohci, 'ehci': mem_ehci, 'xhci': mem_xhci, 'dwc2': mem_dwc2}


# --------------------------------------------------------------------------- compare figure: DWC2 channel registers <-> EHCI QH / qTD
MAP_L = [('HCCHAR6', 'DevAddr 4 · EPNum 1 · IN · 中断 · MPS 8 · LSpdDev', ORANGE),
         ('HCSPLT6', 'SpltEna · HubAddr 1 · PrtAddr 3 · XactPos', ORANGE),
         ('HCTSIZ6', 'XferSize 8 · PktCnt 1 · PID DATA0', ORANGE),
         ('HCDMA6', 'report 的总线地址', ORANGE),
         ('HCCHAR6.CHENA', '软件写 1 开始；一相做完硬件清 0', ORANGE),
         ('HCINT6', 'XferCompl · ACK · NAK · NYET · ChHltd（写 1 清）', ORANGE),
         ('HAINT · GINTSTS.HCHINT', '第 6 位 → IRQ 9', ORANGE),
         ('interrupt_rx[0].complete_split', '软件记：下一相该发 CSPLIT', PURP),
         ('interrupt_rx[0].toggle', '软件翻 DATA0 / DATA1', PURP),
         ('interrupt_rx_inflight · 8 个通道', '谁占着 ch6；键盘、鼠标轮流借', PURP),
         ('retry_work + dwc2_periodic_wq', '软件节拍：每 10 ms 重新布防', PURP)]
# (left index, right key, colour, title, detail)
MAP_M = [(0, 'char', BLUE, '端点是谁', '通道每次重填 ↔ QH 固定记着自己的端点'),
         (1, 'cap', BLUE, 'split 去哪个 Hub / 口', 'HCSPLT6 每次写 ↔ QH 端点能力 + S/C-mask'),
         (2, 'tok', BLUE, '传多少、什么 PID', 'HCTSIZ6 ↔ qTD token：Total Bytes · PID'),
         (3, 'buf', BLUE, '缓冲区在哪', 'HCDMA6 ↔ qTD buffer[0..4]（5 个 4 KB 页）'),
         (4, 'act', BLUE, '开始 / 做完', 'CHENA 1 → 0 ↔ qTD token.Active 1 → 0'),
         (5, 'st', RED, '这一相的结果', 'HCINT6 各位 ↔ qTD 状态位（NAK 不写，下回再问）'),
         (6, 'usbsts', RED, '通知 CPU', 'HAINT → GINTSTS ↔ USBSTS.USBINT（只为 IOC 的 qTD）'),
         (7, 'split', PURP, '下一相发 CSPLIT', 'complete_split（软件）↔ overlay split 进度（硬件）'),
         (8, 'dt', PURP, 'DATA0 / DATA1', 'toggle ^= 1（软件）↔ overlay DT（硬件自己翻）'),
         (9, 'link', PURP, '谁占着通道', '8 个通道轮着借 ↔ 每个端点一个 QH，链起来'),
         (10, 'fl', PURP, '什么时候问', 'retry_work + pid 8 ↔ 帧表每 8 格 + S-mask')]

MAP_LX = MAP_L + [('usb_route[128]', '软件路由表：地址 → Hub / 口 / 速度', PURP)]
MAP_MX = [(0, 'epctx', BLUE, '端点是谁', 'HCCHAR6 每次重填 ↔ EP Context：EP Type · MPS（Slot 里有地址）'),
          (1, 'slot', BLUE, 'split 去哪个 Hub / 口', 'HCSPLT6 每次写 ↔ Slot Context：TT Hub Slot · TT Port'),
          (2, 'trblen', BLUE, '传多少', 'HCTSIZ6 ↔ Normal TRB：Transfer Length 8 · IOC'),
          (3, 'trb', BLUE, '缓冲区在哪', 'HCDMA6 ↔ Normal TRB：Data Buffer Pointer'),
          (4, 'db', BLUE, '开始', 'CHENA ↔ TRB 的 Cycle 位翻成“新” + 敲 Doorbell[slot] = 3'),
          (5, 'ev', RED, '这一相的结果', 'HCINT6 各位 ↔ Transfer Event 的 Completion Code（NAK 不出事件）'),
          (6, 'iman', RED, '通知 CPU', 'HAINT → GINTSTS ↔ IMAN.IP · USBSTS.EINT（IMOD 限速）'),
          (7, 'internal', PURP, '下一相发 CSPLIT', 'complete_split（软件）↔ 主控内部端点状态（软件看不到）'),
          (8, 'internal', PURP, 'DATA0 / DATA1', 'toggle ^= 1（软件）↔ 主控内部 DT（Reset EP 才清 0）'),
          (9, 'dcbaa', PURP, '谁占着通道', '8 个通道轮着借 ↔ 每设备一个 Device Context，每端点一条环'),
          (10, 'interval', PURP, '什么时候问', 'retry_work + pid 8 ↔ EP Context 的 Interval（主控调度）'),
          (11, 'cmd', PURP, '端点怎么建起来', 'usb_route 软件表 ↔ 命令环：Address Device / Configure EP')]


def map_right_ehci(o, RX, RW, TOP, ry):
    y = TOP + 44

    def row(key, x, w, h, label, sub, c=BLUE, bg='#ffffff'):
        o.rect(x, y, w, h, bg, c, rx=4, sw=1.3)
        o.text(x + 10, y + 19, label, 12.5, c, weight='600')
        o.text(x + 10, y + 37, sub, 11.5, INK)
        ry[key] = (x, y + h / 2)

    o.text(RX + 6, TOP + 28, 'EHCI：通道的状态全搬进内存（每个端点一个 QH）', 17, BLUE, weight='600')
    row('fl', RX, RW, 46, '周期帧表（1024 项，PERIODICLISTBASE）', '每 8 项指向键盘 QH：主控每帧自己读，节拍在这里', BLUE, BLUE_L)
    y += 54
    o.rect(RX, y, RW, 6 * 50 + 46 + 4, '#ffffff', BLUE, rx=6, sw=2)
    o.text(RX + 10, y + 20, 'QH（键盘 EP1 IN）· 端点一个 · 长期挂在帧表上', 13.5, BLUE, weight='600')
    y += 28
    for key, lab, sub in [('link', 'Horizontal Link', '→ 下一个 QH：多少端点都行，只受内存限制'),
                          ('char', '端点特征', 'DevAddr 4 · EndPt 1 · EPS 低速 · MaxPkt 8 · DTC · RL'),
                          ('cap', '端点能力', 'S-mask 0x01 · C-mask 0x1c · Hub Addr 1 · Port 3 · Mult')]:
        row(key, RX + 10, RW - 20, 44, lab, sub)
        y += 50
    o.text(RX + 10, y + 4, '…… Current qTD 指针 ↓', 11.5, GREY)
    y += 12
    o.rect(RX + 10, y, RW - 20, 2 * 50 + 26, BLUE_L, BLUE, rx=5, sw=1.2, dash='5 3')
    o.text(RX + 20, y + 18, 'overlay：主控正在做的那个 qTD 的工作副本', 12, BLUE, weight='600')
    y += 24
    for key, lab, sub in [('dt', 'overlay token', 'DT（主控自己翻）· 剩余字节 · CERR · 状态'),
                          ('split', 'overlay 缓冲指针里的 split 进度', 'C-prog-mask · S-bytes · FrameTag：记着该发 CSPLIT 了')]:
        row(key, RX + 20, RW - 40, 44, lab, sub)
        y += 50
    y += 16
    o.rect(RX, y, RW, 5 * 50 + 32, '#ffffff', BLUE, rx=6, sw=2)
    o.text(RX + 10, y + 20, 'qTD · 一次传输（一个 URB）· 后面挂哑 qTD', 13.5, BLUE, weight='600')
    y += 28
    for key, lab, sub, c in [('tok', 'token：字节数 / PID', 'Total Bytes 8 · PID IN · IOC · DT', BLUE),
                             ('act', 'token.Active', '1 = 待做；主控做完写 0', BLUE),
                             ('st', 'token 状态位', 'Halted · XactErr · Babble · Missed µframe', RED),
                             ('buf', 'buffer[0..4]', '→ report（8 B）', BLUE)]:
        row(key, RX + 10, RW - 20, 44, lab, sub, c)
        y += 50
    y += 12
    row('usbsts', RX, RW, 46, 'USBSTS.USBINT（寄存器）', 'IOC 的 qTD 完成后置位 → 中断', RED, RED_L)
    return y + 56


def map_right_xhci(o, RX, RW, TOP, ry):
    y = TOP + 44

    def row(key, x, w, h, label, sub, c=BLUE, bg='#ffffff'):
        o.rect(x, y, w, h, bg, c, rx=4, sw=1.3)
        o.text(x + 10, y + 19, label, 12.5, c, weight='600')
        o.text(x + 10, y + 37, sub, 11.5, INK)
        ry[key] = (x, y + h / 2)

    def box(h, title, c=BLUE):
        o.rect(RX, y, RW, h, '#ffffff', c, rx=6, sw=2)
        o.text(RX + 10, y + 20, title, 13.5, c, weight='600')

    o.text(RX + 6, TOP + 28, 'xHCI：通道的状态在 Context 和三种环里', 17, BLUE, weight='600')
    row('dcbaa', RX, RW, 46, 'DCBAA（DCBAAP 指向）', '[slot] → 每个设备一个 Device Context：多少设备都行，只受内存限制', BLUE, BLUE_L)
    y += 54
    box(4 * 50 + 32, 'Device Context（键盘这个槽）· Configure Endpoint 时建好')
    y += 28
    for key, lab, sub, bg in [('slot', 'Slot Context', 'Route String 3 · Speed 低速 · Device Address · TT Hub Slot · TT Port 3', '#ffffff'),
                              ('epctx', 'EP Context（DCI 3 = EP1 IN）', 'EP Type 中断 IN · MPS 8 · TR Dequeue Pointer · DCS', '#ffffff'),
                              ('interval', 'EP Context.Interval', '6 → 2^6 × 125 µs = 8 ms：主控按它自己调度', '#ffffff'),
                              ('internal', '主控私有的端点状态', 'DT · split / TT 进度 · NAK 重试：软件看不到', GREY_L)]:
        row(key, RX + 10, RW - 20, 44, lab, sub, GREY if key == 'internal' else BLUE, bg)
        y += 50
    y += 12
    box(2 * 50 + 32, 'Transfer Ring（每个端点一条）· HCD 生产 → 主控消费')
    y += 28
    for key, lab, sub in [('trb', 'Normal TRB：Data Buffer Pointer', '→ report（8 B）'),
                          ('trblen', 'Normal TRB：Length · IOC · Cycle', 'Transfer Length 8 · IOC 1 · C 位标新旧；末尾 Link TRB 绕回')]:
        row(key, RX + 10, RW - 20, 44, lab, sub)
        y += 50
    y += 12
    box(50 + 32, 'Event Ring（每个中断器一条）· 主控生产 → HCD 消费', RED)
    y += 28
    row('ev', RX + 10, RW - 20, 44, 'Transfer Event TRB', 'Completion Code（Success / Short / Xact Err / Stall）· 剩余长度 · TRB 指针', RED)
    y += 62
    box(50 + 32, 'Command Ring（整个主控一条）· HCD 生产 → 主控消费', PURP)
    y += 28
    row('cmd', RX + 10, RW - 20, 44, '命令 TRB（敲 Doorbell[0]）', 'Enable Slot · Address Device · Configure EP · Stop / Reset EP → Command Completion Event', PURP)
    y += 62
    row('db', RX, RW, 46, 'Doorbell[slot]（寄存器）', '写 DCI 3：EP1 IN 的环上有新 TRB', ORANGE, ORANGE_L)
    y += 54
    row('iman', RX, RW, 46, 'IMAN.IP · USBSTS.EINT · ERDP（寄存器）', '有新事件 → 中断；HCD 处理完写 ERDP', RED, RED_L)
    return y + 56


def map_body(o, W, TOP, kind='ehci'):
    ML, MM = (MAP_L, MAP_M) if kind == 'ehci' else (MAP_LX, MAP_MX)
    LX, LW = 30, 500
    CX0, CWD = 612, 436
    RX, RW = 1104, W - 30 - 1104
    PITCH = 62
    o.rect(LX - 10, TOP, LW + 20, len(ML) * PITCH + 60, '#fafafa', '#444', rx=10, sw=2)
    o.text(LX + 6, TOP + 28, 'DWC2 ch6：一个通道 = 一组寄存器（共 8 组）', 17, INK, weight='600')
    ly = {}
    for i, (name, txt, c) in enumerate(ML):
        y = TOP + 44 + i * PITCH
        o.rect(LX, y, LW, PITCH - 8, '#ffffff' if c == ORANGE else PURP_L, c, rx=5, sw=1.6)
        o.text(LX + 12, y + 22, name, 13.5, c, weight='600', mono=True)
        o.text(LX + 12, y + 42, txt, 12, INK)
        if c == PURP:
            o.text(LX + LW - 10, y + 22, '软件变量', 11, PURP, anchor='end')
        ly[i] = y + (PITCH - 8) / 2
    if True:
        y = TOP + 44 + 7 * PITCH - 6
        o.add(f'<line x1="{LX}" y1="{y}" x2="{LX + LW}" y2="{y}" stroke="{PURP}" stroke-width="1" stroke-dasharray="5 4"/>')
    ry = {}
    keep, o.o = o.o, []
    yb = (map_right_ehci if kind == 'ehci' else map_right_xhci)(o, RX, RW, TOP, ry)
    right, o.o = o.o, keep
    o.rect(RX - 10, TOP, RW + 20, max(len(ML) * PITCH + 60, yb - TOP - 40), '#f5f9ff', BLUE, rx=10, sw=2)
    o.o += right
    bottom = max(yb, TOP + len(ML) * PITCH + 70)
    # middle chips + connectors, one sequence step each
    for k, (li, rk, c, title, det) in enumerate(MM):
        keep, o.o = o.o, []
        cy = TOP + 44 + k * PITCH + (PITCH - 8) / 2
        o.rect(CX0, cy - 25, CWD, 50, '#ffffff', c, rx=6, sw=1.8)
        badge(o, CX0 + 18, cy - 8, k + 1, c)
        o.text(CX0 + 36, cy - 3, title, 13, c, weight='600')
        o.text(CX0 + 12, cy + 17, det, 11.5, INK)
        lx = 556 + k * 4
        o.path([(LX + LW, ly[li]), (lx, ly[li]), (lx, cy), (CX0, cy)], c, sw=2)
        rxp, ryp = ry[rk]
        if sum(1 for m in MM[:k] if m[1] == rk):
            ryp += 8
        gx = CX0 + CWD + 6 + k * 4
        o.path([(CX0 + CWD, cy), (gx, cy), (gx, ryp), (rxp, ryp)], c, sw=2)
        body, o.o = o.o, keep
        o.add(seq_group(k, body))
    o.lines(30, bottom + 10, (['橙框 = DWC2 每次布防都要 CPU 重写的寄存器；紫框 = 本内核只能用软件变量记的状态。右边的 QH 在登记时写一次，之后硬件自己更新 overlay 和 qTD。',
                               '所以 EHCI 不需要“通道”：同一时刻总线上只有一个事务，主控每个微帧按帧表顺着 QH 链一个个做；DWC2 的 8 个通道相当于只能同时摆 8 个 QH，还要 CPU 一相一相地摆。']
                              if kind == 'ehci' else
                              ['三种环方向不同：Transfer Ring 和 Command Ring 由 HCD 写、主控读（HCD 记 Enqueue，主控记 Dequeue，靠 Cycle 位分新旧，敲门铃通知）；',
                               'Event Ring 反过来由主控写、HCD 读（HCD 读完写 ERDP 告诉主控）。xHCI 连 DT、split 进度都藏在主控内部，比 EHCI 的 overlay 更“黑盒”。']),
            12.5, gap=20, fill=GREY)
    return bottom + 60


# --------------------------------------------------------------------------- tiny210: MT7601U send / receive on EHCI (tiny210 branch code)
HC['mt'] = dict(name='EHCI + MT7601U（tiny210）', irq='ehci_irq（IRQ 55）', dev='MT7601U 内部（MCU + MAC + 射频）',
                regs=[('USBCMD', '命令'), ('USBSTS', '状态'), ('USBINTR', '中断使能'), ('ASYNCLISTADDR', '异步环入口'),
                      ('PORTSC[1]', '根口 1')],
                ctx=[('enum', 'ehci-enum 内核线程：枚举 + mt7601u_probe', GREY),
                     ('hw', 'EHCI 硬件：绕异步环执行 QH', BLUE),
                     ('irq', 'CPU 硬中断：ehci_irq（IRQ 55）', RED),
                     ('nwq', 'kworker mt7601u_wq：NAPI 收包 / state_work', PURP),
                     ('usr', '用户进程：dhcp / wifi 的系统调用里', GREEN),
                     ('tick', 'PWM timer4 时钟中断（100 Hz）', ORANGE)],
                lanes=[('hs', 'EHCI → Hub → MT7601U（地址 2）', '↔ 高速 480 Mb/s：Hub 只转发，不用 split', PURP),
                       ('air', 'MT7601U ↔ 路由器（空口）', '↔ 2.4 GHz 802.11：→ 网卡发出，← 网卡收到', ORANGE)])


def mt_overlay(m, y, cells, lit):
    """the QH's transfer overlay: same layout as a qTD, the HC's working copy"""
    m.o.rect(m.x + 10, y, m.w - 20, 48, ORANGE_L if lit else '#fffaf2', ORANGE, rx=3, sw=2.2 if lit else 1.1)
    m.txt(18, y + 14, 'overlay（QH 里的工作副本：next · alt · token · buf[0..4]，格式和 qTD 一样）', 10.5, ORANGE, weight='600')
    x = 16
    for n, wd, col in cells:
        m.cell(x, y + 20, wd, 22, n, col, '#ffffff', ORANGE, 10.5)
        x += wd + 4


def mt_vlink(m, x, y0, y1, col, label, ly, dash=False):
    """an arrow between a QH's overlay and a qTD in the panel below, label on the label row"""
    m.arr([(x, y0), (x, y1)], col, dash)
    m.txt(x + 6, ly, label, 10.5, col, weight='600')


QTD_TITLE = 'qTD 链：qtds[96] 池里单独分配的内存块，不在 QH 里'


def mem_mt(m, s):
    """stage: 1 ready, 2 idle, 3 tx build, 4 tx on USB, 5 rx on USB, 6 IRQ, 7 NAPI, 8 state machine"""
    # ---- the ring
    yr = m.panel('ring', 84, '异步调度环', 'ASYNCLISTADDR = phys(head_qh)；每个 QH 的 horiz = phys(下一个 QH) | 2（类型 = QH）', BLUE, BLUE_L)
    cur = {2: 'QH EP4', 4: 'QH EP8', 5: 'QH EP4', 8: 'QH EP8'}.get(s)
    names = ['head_qh', 'QH EP4', 'QH EP5', 'QH EP8', 'EP0 · 地址 2', '地址 0、Hub …']
    cx = {}
    for i, n in enumerate(names):
        x = 10 + i * 114
        on = n == cur
        m.cell(x, yr + 36, 100, 24, n, BLUE if on else (INK if i < 5 else GREY), BLUE_L if on else '#ffffff', BLUE, 10.5,
               bold=on, dash=i in (0, 5))
        cx[n] = x + 50
        if i < len(names) - 1:
            m.arr([(x + 100, yr + 48), (x + 112, yr + 48)])
    m.arr([(cx[names[-1]], yr + 36), (cx[names[-1]], yr + 29), (60, yr + 29), (60, yr + 35)], BLUE, True)
    m.txt(700, yr + 52, '← 主控现在在这' if cur else '', 11, BLUE, weight='600')
    m.txt(430, yr + 77, 'qh_create 总插在 head_qh 后面：越晚建的越靠前', 10, GREY)
    # ---- QH EP8: its own fields + the overlay
    y8 = m.panel('ep8', 112, 'QH EP8（bulk OUT）= qhs[] 里的一项', '就是环里那个 “QH EP8” 格子', BLUE, BLUE_L)
    m.arr([(cx['QH EP8'], yr + 60), (cx['QH EP8'], y8)], BLUE, True)
    busy = s in (3, 4, 8)
    x = 10
    for n, wd, col in [('horiz → EP0（地址 2）', 170, BLUE), ('epchar：addr 2 · EP8 · 高速 · MPS 512 · RL 8', 300, BLUE),
                       ('cur → ' + ('这一帧的 qTD' if s == 4 else '上一帧（已完成）'), 160, BLUE), ('软件：dummy → 哑', 150, PURP)]:
        m.cell(x, y8 + 28, wd, 22, n, col, '#ffffff', col, 10.5)
        x += wd + 6
    if s == 4:
        ov = [('next → 新哑', 110, INK), ('token：OUT · 388 → 0 B · Active → 0', 300, RED), ('buf[0..4] = mt_tx_buf 的页', 220, INK)]
    else:
        ov = [('next → ' + ('这一帧（旧哑）' if busy else '哑 qTD'), 150, INK),
              ('token：不活跃（上一帧的结果）', 260, GREY), ('buf：上一帧的', 160, GREY)]
    mt_overlay(m, y8 + 56, ov, s == 4)
    ov8 = y8 + 104
    # ---- EP8's qTDs, a separate block of memory
    yq8 = m.panel('q8', 100, QTD_TITLE, '', BLUE, '#f7fbff')
    cq = yq8 + 48
    m.cell(610, cq, 120, 40, '哑 qTD', GREY, '#ffffff', BLUE, 10.5, dash=True, sub='Active = 0')
    if busy:
        tok = {4: 'Active 0 · 剩 0 B：发完了', 8: 'OUT · Auth / EAPOL · Active'}.get(s, 'OUT · 388 B · IOC · Active')
        m.o.rect(m.x + 10, cq - 4, 586, 48, BLUE_L if s == 4 else '#ffffff', BLUE, rx=3, sw=1.4)
        m.txt(18, cq + 24, 'qTD', 11, BLUE, weight='600')
        m.txt(18, cq + 37, '（旧哑）', 9.5, GREY)
        x = 70
        for n, wd in [('next → 新哑', 90), (f'token：{tok}', 260), ('buf[0] = phys(mt_tx_buf)', 160)]:
            m.cell(x, cq + 6, wd, 26, n, RED if (n.startswith('token') and s == 4) else INK, '#ffffff', BLUE, 10)
            x += wd + 4
        m.arr([(596, cq + 20), (608, cq + 20)])
        if s == 4:
            mt_vlink(m, 220, cq - 4, ov8, ORANGE, '① 拷入', yq8 + 38)
            mt_vlink(m, 330, ov8, cq - 4, RED, '② 写回 token → wait_qtd 看到', yq8 + 38)
        else:
            mt_vlink(m, 220, ov8, cq - 4, BLUE, 'overlay.next 本来就指着它：qh_append 只填旧哑 qTD，QH 不用改', yq8 + 38, True)
    else:
        m.txt(14, cq + 24, '只有哑 qTD：主控每圈来看一眼，不是 Active 就走', 11, GREY)
        mt_vlink(m, 670, ov8, cq, BLUE, 'overlay.next', yq8 + 38, True)
    # ---- the TX buffer
    ytx = m.panel('tx', 54, 'mt_tx_buf', '发送缓冲 · 绿 = 数据', GREEN, GREEN_L)
    if busy:
        m.arr([(70 + 90 + 4 + 260 + 4 + 80, cq + 32), (70 + 90 + 4 + 260 + 4 + 80, ytx + 26)], GREEN)
        segs = [('TXINFO 4', 70), ('TXWI 20', 64), ('802.11 头 24', 92), ('LLC 8', 50), ('IP+UDP+BOOTP 328', 150), ('0 × 4', 50)]
        if s == 8:
            segs = [('TXINFO 4', 70), ('TXWI 20', 64), ('802.11 管理帧 / EAPOL', 220)]
        x = 10
        for n, wd in segs:
            m.cell(x, ytx + 28, wd, 20, n, INK, GREEN_L, GREEN, 10.5)
            x += wd + 2
        if s != 8:
            m.txt(x + 8, ytx + 42, '= 388 B', 11, INK, weight='600')
    else:
        m.txt(10, ytx + 42, '空着', 11, GREY)
    # ---- QH EP4: its own fields + the overlay
    y4 = m.panel('ep4', 112, 'QH EP4（bulk IN）= qhs[] 里的一项', '就是环里那个 “QH EP4” 格子', BLUE, BLUE_L)
    xr = cx['QH EP4']
    m.arr([(xr, yr + 60), (xr, yr + 89), (-6, yr + 89), (-6, y4 + 14), (0, y4 + 14)], BLUE, True)
    order = [1, 2, 3, 0] if s >= 7 else [0, 1, 2, 3]
    curq = {1: None, 2: 0, 3: 0, 4: 0, 5: 0}.get(s, 1)
    head = 1 if s >= 7 else 0
    x = 10
    for n, wd, col in [('horiz → QH EP5', 130, BLUE), ('epchar：addr 2 · EP4 · 高速 · MPS 512 · RL 8', 300, BLUE),
                       ('cur → ' + (f'rx{curq}' if curq is not None else '0（还没拷过）'), 140, BLUE),
                       (f'软件：head → rx{head} · dummy → 哑', 220, PURP)]:
        m.cell(x, y4 + 28, wd, 22, n, col, '#ffffff', col, 10.5)
        x += wd + 6
    if curq is None:
        ov = [('next → rx0', 110, INK), ('token：0（不活跃，还没拷入）', 280, GREY), ('buf：空', 120, GREY)]
    elif s == 5:
        ov = [('next → rx1', 110, INK), ('token：IN · 16384 → 剩 16384−n B · 短包 → Active 0', 400, RED),
              ('buf[0] = mt_rx_buf[0]（DMA 用这个）', 260, INK)]
    else:
        nk = ' · NAK 计数减 1' if s == 2 else ''
        ov = [(f'next → rx{curq + 1}', 110, INK), (f'token：IN · 16384 B · Active{nk}', 300, ORANGE if s in (2, 6) else INK),
              (f'buf[0..4] = mt_rx_buf[{curq}] 的页', 230, INK)]
    mt_overlay(m, y4 + 56, ov, s in (2, 5, 6))
    ov4 = y4 + 104
    # ---- EP4's qTDs, a separate block of memory
    yq4 = m.panel('q4', 100, QTD_TITLE, '', BLUE, '#f7fbff')
    yq = yq4 + 48
    pos = {}
    for j, i in enumerate(order):
        x = 10 + j * 164
        done = s in (5, 6) and i == 0
        new = s == 7 and i == 0
        sub = 'Active 0 · 收到一段' if done else ('Active（刚挂回队尾）' if new else 'IN 16 KiB · Active')
        m.cell(x, yq, 150, 44, f'qTD rx{i} → mt_rx_buf[{i}]', RED if done else BLUE, BLUE_L if (done or new) else '#ffffff', BLUE, 10.5, sub=sub)
        m.arr([(x + 150, yq + 22), (x + 162, yq + 22)])
        pos[i] = x + 75
    m.cell(10 + 4 * 164, yq, 110, 44, '哑 qTD', GREY, '#ffffff', BLUE, 10.5, dash=True, sub='Active = 0')
    ly = yq4 + 38
    if s == 1:
        mt_vlink(m, pos[0] - 30, ov4, yq, BLUE, 'overlay.next → rx0：rx0 就是 qh_create 时的哑 qTD，qh_append 把它填好、置 Active', ly, True)
    elif s == 2:
        mt_vlink(m, pos[0] - 30, yq, ov4, ORANGE, '① 拷入：rx0 是 Active → 整个拷进 overlay，cur = rx0', ly)
        m.txt(m.w - 14, ly, 'NAK 只改 overlay，rx0 不动', 10.5, GREY, anchor='end')
    elif s == 5:
        mt_vlink(m, pos[0] + 30, ov4, yq, RED, '② 写回：overlay 的 token（Active 0、剩余字节）写回 rx0', ly)
    elif s == 6:
        mt_vlink(m, pos[1] - 30, yq, ov4, ORANGE, '③ 推进：顺着 next 拷入 rx1，cur = rx1（和 IRQ 同时进行）', ly)
    else:
        mt_vlink(m, pos[curq] - 30, ov4, yq, BLUE, f'overlay 是 rx{curq} 的副本，主控每圈按它发 IN', ly, True)
    # ---- the receive buffers, linked from each qTD's buf[0]
    yb = m.panel('buf', 128, 'mt_rx_buf[4][16 KiB]（mt7601u.c 的静态数组）', '每个 qTD 的 buf[0] 指向其中一块 · 绿 = 数据', GREEN, GREEN_L)
    for j, i in enumerate(order):
        xs, xd = pos[i], 10 + i * 164 + 75
        hy = yb - 6 + j * 1.5
        m.arr([(xs, yq + 44), (xs, hy), (xd, hy), (xd, yb + 28)], GREEN)
    for i in range(4):
        filled = s in (5, 6) and i == 0
        m.cell(10 + i * 164, yb + 30, 150, 36, f'mt_rx_buf[{i}]', GREEN, GREEN_L if filled else '#ffffff', GREEN, 10.5,
               sub='收到一段' if filled else '16 KiB')
    if s in (5, 6):
        x = 10
        m.txt(10, yb + 84, 'mt_rx_buf[0] 里：', 10.5, GREEN, weight='600')
        x = 120
        for n, wd in [('DMA 长度 4', 86), ('RXWI 28', 76), ('802.11 帧：DHCP Offer', 200), ('尾 4', 46)]:
            m.cell(x, yb + 72, wd, 20, n, INK, GREEN_L, GREEN, 10.5)
            x += wd + 2
        m.txt(x + 8, yb + 86, '可能聚合好几段', 10.5, GREY)
    elif s == 7:
        m.txt(10, yb + 86, 'mt_rx_buf[0]：rx_parse 拆完、转成以太帧；bulk_rx_arm(同一块) 再做一个 qTD 挂回 EP4 队尾', 11, INK)
    else:
        m.txt(10, yb + 86, '空着等主控 DMA', 11, GREY)
    m.txt(10, yb + 112, 'qtd_fill：buf[0] = phys(mt_rx_buf[i])（含页内偏移），buf[1..4] = 后面 4 个 4 KiB 页的地址；token 写 16384 字节', 10.5, INK)
    # ---- napi, workqueue, net
    y = m.panel('napi', 56, 'mt7601u.napi', 'scheduled 防重复排队 · missed 记住 poll 期间来的中断 · weight 4', PURP, PURP_L)
    sch = {6: '1（刚排上）', 7: '1 → 0（napi_complete_done）'}.get(s, '0')
    x = 10
    for n, wd in [(f'scheduled = {sch}', 260), ('missed = 0', 120), ('weight = 4（4 个接收缓冲）', 220)]:
        m.cell(x, y + 26, wd, 22, n, PURP if n.startswith('scheduled') and s in (6, 7) else INK, '#ffffff', PURP, 11)
        x += wd + 6
    y = m.panel('wq', 28 + 2 * 30 + 4, 'mt7601u_wq（1 个 kworker）+ 定时链表', '收包和状态机共用一个线程', PURP, PURP_L)
    for j, (item, run, lit) in enumerate([
            ('napi work', 'napi_workfn → mt7601u_napi_poll → service(1,0)', s in (6, 7)),
            ('state_work（delayed）', 'mt7601u_state_worker → service(0,1)；mod_delayed_work 再排', s in (1, 8))]):
        yy = y + 28 + j * 30
        m.o.rect(m.x + 8, yy, m.w - 16, 26, PURP_L if lit else '#ffffff', PURP, rx=3, sw=2.4 if lit else 1.1)
        m.cell(10, yy + 4, 200, 18, item, INK, '#fbf6ff', PURP, 10.5, True)
        m.arr([(212, yy + 13), (230, yy + 13)], PURP)
        m.txt(236, yy + 18, run, 11.5, INK if lit else GREY)
    y = m.panel('net', 56, 'wlan0 · net.c 协议栈 · 等着的进程', '', PURP, PURP_L)
    m.txt(10, y + 44, {1: '还没连上：握手完成后才注册 wlan0', 2: '没有帧：dhcp / ping 睡着等回包（或者没人在等）',
                       3: 'dhcp 系统调用：udp → ip → netdev_xmit_on(wlan0) → mt7601u_net_xmit（持 dev->lock）',
                       4: 'dhcp 还在系统调用里：wait_qtd 忙等 EP8 的 qTD', 5: 'dhcp 睡着等 Offer', 6: 'dhcp 睡着等 Offer',
                       7: 'net_rx_dev(wlan0) → ip → udp → dhcp 等的端口有数据 → 唤醒 dhcp',
                       8: 'wifi_connect 睡在 &ticks 上，等 handshake_done'}[s], 12, INK)


MEM_DRAW['mt'] = mem_mt

MT_FR = [
    dict(hc='mt', t='MT-1 准备好：probe 末尾，异步环上挂好 EP0 / EP8 / EP4 / EP5 四个 QH，EP4 上预先排 4 个接收 qTD',
         d=['ehci-enum 线程里枚举完 Hub（地址 1）和网卡（地址 2）；每个 QH 由 qh_create 插在 head_qh 后面，所以建得越晚越靠前：EP8（下固件）→ EP5（MCU 应答）→ EP4。',
            'mt7601u_probe 最后 bulk_rx_arm(EP4) × 4：每次 qtd_fill 让 qTD 的 buf[0] 指向一块 mt_rx_buf[i]，挂到 EP4 的 QH 后面，不等。再排上 state_work，开始扫描。'],
         regs={'USBCMD': ('RS · ASE', '异步环开着'), 'USBSTS': ('0', ''), 'USBINTR': ('USBINT · ERR · PCD', ''),
               'ASYNCLISTADDR': ('head_qh 的物理地址', ''), 'PORTSC[1]': ('CCS · PE · 高速', 'USB2514 Hub 接在这里')},
         hot={'USBCMD': 'enum'}, chg=['ring', 'ep4', 'q4', 'wq'],
         ctx={'enum': ('RUNNING：qh_create × 4 → bulk_rx_arm × 4 → 排 state_work', 1)},
         kbd='固件已经跑起来：MCU 等主机的帧和命令',
         arrows=[('C:enum', 'M:ring', GREY, 'qh_create：每个新 QH 插在 head_qh 后面'),
                 ('C:enum', 'M:q4', GREY, 'bulk_rx_arm(EP4) × 4：16 KiB IN qTD'),
                 ('C:enum', 'R:USBCMD', GREY, 'ASE = 1：异步调度开着'),
                 ('C:enum', 'M:wq', GREY, 'queue_delayed_work(state_work)')]),
    dict(hc='mt', t='MT-2 空闲：主控绕异步环走到 EP4，发 IN，网卡没帧就回 NAK；NAK 计数用完换下一个 QH，CPU 完全不知道',
         d=['和键盘那张图的 EHCI 一样：NAK 不完成 qTD、不产生中断。区别是这里走异步环（bulk），不是周期帧表；',
            'NAK reload = 8：同一个 QH 连着 NAK 8 次就先去别的 QH，下一圈再来，免得一个端点把总线占满。'],
         regs={'USBSTS': ('0', '没有 USBINT：NAK 不算完成')}, hot={'USBSTS': 'hw'}, chg=['ring', 'ep4'],
         ctx={'hw': ('RUNNING：绕环 → EP4 发 IN → 收 NAK → 下一个 QH', 1)},
         pk=[P_tok('hs', 'IN', 2, 4, 'QH EP4（硬件按环发）', 'EHCI'), P_hs('hs', 'u', 'NAK', '没有帧：qTD 仍 Active', 'MT7601U')],
         kbd='空口没收到给自己的帧：EP4 没东西可交',
         seq=['a0', 'a1', 'p0', 'p1', 'a2'],
         arrows=[('C:hw', 'M:ring', BLUE, '绕环：走到 QH EP4'),
                 ('M:ep4', 'P:0', BLUE, '按最老的 qTD 发 IN'),
                 ('P:1', 'M:ep4', BLUE, 'NAK：qTD 仍 Active，NAK 计数减 1')]),
    dict(hc='mt', t='MT-3 发（CPU 这边）：dhcp 系统调用里组帧，加 802.11 头、TXINFO、TXWI，挂一个 EP8 OUT qTD',
         d=['DHCP Discover：以太帧 342 B → mt7601u_send_llc 换成 802.11 头 24 B + LLC/SNAP 8 B → mt7601u_tx_raw 前面加 TXINFO 4 + TXWI 20、尾补 4 个 0 = 388 B。',
            'ehci_usb_bulk(EP8) 拿睡眠锁 xfer_lock，做一个 OUT · 388 B · IOC 的 qTD，qh_append 挂上；然后 wait_qtd 在原地循环读 token.Active。'],
         chg=['q8', 'tx', 'net'],
         ctx={'usr': ('RUNNING：dhcp → sys → net_xmit → tx_raw → ehci_usb_bulk', 1)},
         kbd='还没收到：主控还没绕到 EP8',
         arrows=[('C:usr', 'M:net', GREEN, 'udp → ip → netdev_xmit_on(wlan0)'),
                 ('C:usr', 'M:tx', GREEN, 'send_llc + tx_raw：在 mt_tx_buf 组 388 B'),
                 ('C:usr', 'M:q8', GREEN, 'ehci_usb_bulk：OUT qTD，qh_append'),
                 ('M:q8', 'C:usr', GREEN, 'wait_qtd：忙等 Active，不让出 CPU')]),
    dict(hc='mt', t='MT-4 发（线上）：主控绕到 EP8，OUT + DATA 388 B + ACK；网卡把 802.11 帧发上空口；qTD 写回 Active 0',
         d=['388 B 小于 MPS 512，一个短包就完。网卡忙时回 NYET / NAK，主控自己发 PING 探到 ACK 再发，CPU 不管。',
            '主控写回 token（Active 0、剩 0 B），wait_qtd 看到就返回。这个 qTD 也带 IOC，所以还会来一次 IRQ 55，NAPI 看一眼没有完成的接收就结束。'],
         regs={'USBSTS': ('USBINT', 'OUT qTD 也带 IOC')}, hot={'USBSTS': 'hw'}, chg=['ring', 'ep8', 'q8'],
         ctx={'hw': ('RUNNING：绕到 EP8 → OUT + DATA → 收 ACK → 写回 qTD', 1),
              'usr': ('wait_qtd 看到 Active 0 → 返回，dhcp 去睡着等 Offer', 1)},
         pk=[P_tok('hs', 'OUT', 2, 8, 'QH EP8', 'EHCI'),
             P_sig('hs', 'd', 'DATAx 388 B', 'TXINFO 4 + TXWI 20 + MPDU 360 + 0 × 4（短包）', '来自 TX 帧缓冲', 'EHCI'),
             P_hs('hs', 'u', 'ACK', '网卡收下；忙时 NYET → 主控 PING', 'MT7601U'),
             P_sig('air', 'd', '802.11 Data', 'DHCP Discover（广播）：To DS，目的 ff:ff:ff:ff:ff:ff', '网卡按 TXWI 的速率发', 'MT7601U'),
             P_sig('air', 'u', '（无 ACK）', '广播帧空口不回 ACK；单播帧路由器会回 ACK，没收到网卡自己重传', '', '路由器')],
         kbd='MAC 取出 TXWI 定速率、加 FCS，射频发出去',
         seq=['a0', 'a1', 'p0', 'p1', 'p2', 'a2', 'a3', 'p3', 'p4'],
         arrows=[('C:hw', 'M:ring', BLUE, '绕环：走到 QH EP8'),
                 ('M:ep8', 'P:0', BLUE, '按 qTD 发 OUT + DATA'),
                 ('P:2', 'M:ep8', BLUE, 'ACK：overlay 写回 qTD'),
                 ('M:q8', 'C:usr', GREEN, 'wait_qtd 看到 Active 0，返回')]),
    dict(hc='mt', t='MT-5 收（线上）：路由器发来 DHCP Offer → 网卡 ACK → 下一次 EP4 IN 拿到数据 → DMA 进 buf[0] → qTD 完成 → USBINT',
         d=['网卡硬件在空口回 ACK（不用主机），把帧连同 RXWI 放进内部队列；主控下一次对 EP4 发 IN，网卡就回数据（可能把几帧聚合成一次 bulk IN，以短包结束）。',
            '主控把数据 DMA 进最老那个 qTD 指向的 mt_rx_buf[0]，写回 token：Active 0、剩余字节；因为 IOC，置 USBSTS.USBINT → IRQ 55。'],
         regs={'USBSTS': ('USBINT', 'EP4 的 qTD 完成')}, hot={'USBSTS': 'hw'}, chg=['ring', 'ep4', 'q4', 'buf'],
         ctx={'hw': ('RUNNING：EP4 IN 收数据 → DMA → 写回 qTD → USBINT', 1)},
         pk=[P_sig('air', 'u', '802.11 Data', 'DHCP Offer：From DS，CCMP 加密（网卡硬件解密）', '', '路由器'),
             P_sig('air', 'd', 'ACK', '网卡硬件 SIFS 后自己回', '', 'MT7601U'),
             P_tok('hs', 'IN', 2, 4, 'QH EP4', 'EHCI'),
             P_sig('hs', 'u', 'DATAx（短包）', '长度 4 + RXWI 28 + 802.11 帧 + 尾 4', 'DMA → mt_rx_buf[0]', 'MT7601U'),
             P_hs('hs', 'd', 'ACK', '', 'EHCI')],
         kbd='MAC 收帧、解密、加 RXWI，排进 EP4 的发送队列',
         seq=['p0', 'p1', 'a0', 'p2', 'p3', 'p4', 'a1', 'a2', 'a3', 'a4'],
         arrows=[('C:hw', 'M:ring', BLUE, '绕环：走到 QH EP4'),
                 ('P:3', 'M:buf', GREEN, 'DMA：写进 mt_rx_buf[0]'),
                 ('C:hw', 'M:q4', BLUE, 'rx0：写回 Active 0、剩余字节'),
                 ('C:hw', 'R:USBSTS', BLUE, 'IOC → USBINT'),
                 ('R:USBSTS', 'C:irq', RED, 'USBINT & USBINTR → IRQ 55')]),
    dict(hc='mt', t='MT-6 上半部：ehci_irq 只写 1 清 USBSTS、调 mt7601u_rx_irq → napi_schedule，马上返回',
         d=['IRQ 55 → VIC → ehci_irq：读 USBSTS，写 1 清；USBINT 时先 ehci_intr_reap（HID 用），再 mt7601u_rx_irq → napi_schedule：',
            'scheduled 从 0 变 1 才 queue_work，已经是 1 就只记 missed。拆帧、协议处理都要拿锁、可能还要发 USB 传输，中断里做不了。'],
         regs={'USBSTS': ('0', '写 1 清掉了 USBINT')}, hot={'USBSTS': 'irq'}, chg=['napi', 'wq', 'ep4'],
         ctx={'irq': ('RUNNING：清 USBSTS → napi_schedule → 返回', 1)},
         kbd='EP4 还有 3 个 qTD 排着，可以接着收',
         arrows=[('C:irq', 'R:USBSTS', RED, '读 USBSTS，写 1 清'),
                 ('C:irq', 'M:napi', RED, 'mt7601u_rx_irq → napi_schedule'),
                 ('M:napi', 'M:wq', PURP, 'scheduled 0 → 1：queue_work(napi)'),
                 ('M:wq', 'C:nwq', PURP, '唤醒 kworker mt7601u_wq')]),
    dict(hc='mt', t='MT-7 下半部：NAPI poll 摘下最老的完成 qTD，拆帧，同一缓冲挂回队尾；net_rx_dev 交给协议栈，唤醒 dhcp',
         d=['mt7601u_napi_poll（预算 4）→ mt7601u_service(1,0)：持 dev->lock，bulk_rx_complete 摘 rx0 → rx_parse 按段拆 RXWI + 802.11 → 数据帧转以太帧，',
            '管理帧 / EAPOL 交给状态机；bulk_rx_arm 把 buf[0] 再挂回 EP4 队尾。放锁后 net_rx_dev(wlan0) → ip → udp → 唤醒 dhcp。没用满预算就 napi_complete_done。'],
         chg=['ep4', 'q4', 'buf', 'napi', 'wq', 'net'],
         ctx={'nwq': ('RUNNING：napi_poll → service(1,0) → net_rx_dev', 1), 'usr': ('dhcp 被唤醒：拿到 Offer', 1)},
         kbd='EP4 又是 4 个 qTD 排着',
         arrows=[('C:nwq', 'M:wq', PURP, '取出 napi work → napi_poll'),
                 ('C:nwq', 'M:q4', PURP, 'bulk_rx_complete：摘 rx0'),
                 ('C:nwq', 'M:buf', PURP, 'rx_parse：拆段 → 以太帧'),
                 ('M:buf', 'M:q4', PURP, 'bulk_rx_arm：buf[0] 挂回队尾'),
                 ('C:nwq', 'M:net', PURP, 'net_rx_dev(wlan0) → ip → udp'),
                 ('C:nwq', 'M:napi', PURP, 'napi_complete_done：scheduled = 0'),
                 ('M:net', 'C:usr', GREEN, '唤醒 dhcp')]),
    dict(hc='mt', t='MT-8 连接状态机：100 Hz tick 让 state_work 到期，mt7601u_wq 推进扫描 / 认证 / 关联 / WPA2 四次握手',
         d=['wifi_connect 只设目标、睡在 &ticks 上；推进连接的是 state_work：发 Probe / Auth / Assoc / EAPOL 2/4、4/4 都走同一条 EP8 发送路径，',
            '路由器的回应（Beacon、Auth、Assoc Resp、EAPOL 1/4、3/4）走 MT-5 到 MT-7 的接收路径交给状态机；超时由 mod_delayed_work 重新排期。'],
         chg=['wq', 'q8', 'tx', 'net'],
         ctx={'tick': ('workqueue_timer_tick：到期的 delayed work 入队', 1), 'nwq': ('RUNNING：state_worker → service(0,1)', 1),
              'usr': ('wifi_connect 睡着等 handshake_done', 1)},
         pk=[P_sig('air', 'd', 'Auth / Assoc Req / EAPOL 2/4', 'state_work 组帧，经 EP8 发出', '', 'MT7601U'),
             P_sig('air', 'u', 'Auth / Assoc Resp / EAPOL 1/4、3/4', '经 EP4 收进来，NAPI 交给状态机', '', '路由器')],
         kbd='握手成功后把 CCMP 密钥写进 WCID 表，之后硬件加解密',
         seq=['a0', 'a1', 'a2', 'p0', 'p1', 'a3', 'a4'],
         arrows=[('C:tick', 'M:wq', ORANGE, 'state_work 到期：入队'),
                 ('C:nwq', 'M:wq', PURP, '取出 → mt7601u_service(0,1)'),
                 ('C:nwq', 'M:q8', PURP, '管理帧 / EAPOL：挂 EP8 OUT qTD'),
                 ('C:nwq', 'M:wq', PURP, 'mod_delayed_work：按超时再排'),
                 ('C:usr', 'M:net', GREEN, 'wifi_connect：sleep(&ticks)')]),
]


# --------------------------------------------------------------------------- tiny210: USB keyboard + MT7601U on one EHCI
def P_spl2(sc, port=2, et=3):
    """split token to hub 1, port `port`, low speed (S = 1)"""
    v = 1 | sc << 7 | port << 8 | 1 << 15 | et << 17
    return ('hs', 'd', 'CSPLIT' if sc else 'SSPLIT', f'Hub 1 · SC {sc} · 口 {port} · S 1 · ET {et:02b} · CRC5 {crc5(v, 19):05b}',
            '', '主机')


HC['mk'] = dict(name='EHCI：键盘 + MT7601U（tiny210）', irq='ehci_irq（IRQ 55）', dev='键盘（地址 3）+ MT7601U（地址 2）',
                regs=[('USBCMD', '命令'), ('USBSTS', '状态'), ('USBINTR', '中断使能'), ('FRINDEX', '微帧计数'),
                      ('PERIODICLISTBASE', '周期帧表'), ('ASYNCLISTADDR', '异步环入口')],
                ctx=[('enum', 'ehci-enum 线程：usbkbd_probe / mt7601u_probe', GREY),
                     ('hw', 'EHCI 硬件：每个微帧先周期表、后异步环', BLUE),
                     ('irq', 'CPU 硬中断：ehci_irq（IRQ 55）', RED),
                     ('kwq', 'kworker usbkbd_wq：rx_work', PURP),
                     ('nwq', 'kworker mt7601u_wq：NAPI 收包', PURP),
                     ('usr', '用户进程：dhcp 的系统调用里', GREEN)],
                lanes=[('hs', 'EHCI → USB2514 Hub（地址 1）', '高速 480 Mb/s：键盘的包外面套 SSPLIT / CSPLIT', PURP),
                       ('ls', 'Hub 的 TT → 键盘（口 2，地址 3）', '低速 1.5 Mb/s：TT 替主机发 IN、回 ACK', PURP),
                       ('air', 'MT7601U（口 3，地址 2）↔ 路由器', '2.4 GHz 802.11', ORANGE)])


def mem_mk(m, s):
    """stage: 1 ready, 2 idle frame, 3 key press, 4 NIC rx, 5 IRQ, 6 usbkbd_wq, 7 NAPI, 8 tx while key released"""
    # ---- the two schedules
    ys = m.panel('sched', 100, '两张调度表', '每个微帧先按 FRINDEX 走周期帧表（1024 项都指 anchor_qh：每 1 ms 都问键盘），剩下的时间绕异步环', BLUE, BLUE_L)
    kon = s in (2, 3, 8)
    aon = {2: 'QH EP4', 4: 'QH EP4', 8: 'QH EP8'}.get(s)
    m.txt(10, ys + 47, '周期', 11, BLUE, weight='600')
    for i, n in enumerate(['[0]', '[1]', '[2]', '…', '[1023]']):
        m.cell(46 + i * 44, ys + 32, 40, 22, n, INK, '#ffffff', BLUE, 10, mono=True)
    m.arr([(266, ys + 43), (284, ys + 43)])
    m.cell(286, ys + 32, 110, 22, 'anchor_qh', GREY, '#ffffff', BLUE, 10.5, dash=True)
    m.arr([(396, ys + 43), (414, ys + 43)])
    m.cell(416, ys + 32, 150, 22, 'QH 键盘 EP1', BLUE if kon else INK, BLUE_L if kon else '#ffffff', BLUE, 10.5, bold=kon)
    m.txt(576, ys + 47, '→ T（链尾）', 10.5, GREY)
    m.txt(m.w - 10, ys + 47, '入口 PERIODICLISTBASE', 10, GREY, anchor='end')
    m.txt(m.w - 10, ys + 83, '入口 ASYNCLISTADDR', 10, GREY, anchor='end')
    m.txt(10, ys + 83, '异步', 11, BLUE, weight='600')
    for i, n in enumerate(['head_qh', 'QH EP4', 'QH EP5', 'QH EP8', 'EP0 …']):
        on = n == aon
        m.cell(46 + i * 96, ys + 68, 86, 22, n, BLUE if on else INK, BLUE_L if on else '#ffffff', BLUE, 10.5, bold=on, dash=i == 0)
        if i < 4:
            m.arr([(132 + i * 96, ys + 79), (142 + i * 96, ys + 79)])
    m.txt(556, ys + 83, '↺ 回到 head_qh', 10.5, GREY)
    # ---- one 1 ms frame, 8 microframes: periodic first, the rest of each microframe for the async ring
    per = {0: 'SSPLIT + IN 键盘', 2: 'CSPLIT → NYET / NAK', 3: 'CSPLIT → NAK', 4: 'CSPLIT → NAK'}
    asy = {k: '从停下的 QH 接着绕' for k in range(1, 8)}
    asy[0] = '绕环：EP4 NAK、EP5 …'
    hot = set()
    if s in (3, 4, 8):
        per = {0: 'SSPLIT + IN 键盘', 2: 'CSPLIT → 8 B 数据' + ('（松键）' if s == 8 else ''), 3: '已完成：不再发', 4: '已完成：不再发'}
        hot.add(('p', 2))
    elif s == 5:
        per = {0: '键盘 qTD 不活跃：跳过'}
    if s == 4:
        asy[3] = 'EP4 → DATA（Offer）'
        hot.add(('a', 3))
    if s == 8:
        asy[1] = 'EP8：OUT + DATA 388 B'
        hot.add(('a', 1))
    uf_strip(m, '一个 1 ms 帧 = 8 个微帧', '深蓝 = 周期表的项（最多到红虚线 80%），浅蓝 = 剩下的时间绕异步环；两张表不相连，只按时间分',
             {k: (v, not v.startswith(('已完成', '键盘 qTD'))) for k, v in per.items()}, asy, hot)
    # ---- keyboard QH (periodic)
    yk = m.panel('kqh', 112, 'QH 键盘 EP1 IN = qhs[] 里的一项', '周期帧表里那个格子就是它', BLUE, BLUE_L)
    m.arr([(491, ys + 32), (491, ys + 26), (m.w + 6, ys + 26), (m.w + 6, yk + 14), (m.w, yk + 14)], BLUE, True)
    x = 10
    for n, wd, col in [('horiz → T（链尾）', 130, BLUE), ('epchar：addr 3 · EP1 · 低速 · MPS 8 · DTC 0', 300, BLUE),
                       ('epcap：S 0x01 · C 0x1c · Hub 1 · 口 2', 250, BLUE), ('软件：dummy', 100, PURP)]:
        m.cell(x, yk + 28, wd, 22, n, col, '#ffffff', col, 10.5)
        x += wd + 6
    ov = {1: [('next → 键盘 qTD', 130, INK), ('token：0（还没拷入）', 220, GREY), ('buf：空', 100, GREY)],
          2: [('next → 哑', 100, INK), ('token：IN · 8 B · Active · split 进度 · NAK 后仍 Active', 400, ORANGE), ('buf[0] = report', 150, INK)],
          3: [('next → 哑', 100, INK), ('token：IN · 8 → 0 B · DT 翻转 · Active → 0', 360, RED), ('buf[0] = report（DMA 用这个）', 230, INK)],
          6: [('next → 旧哑（刚填好）', 170, INK), ('token：不活跃 · DT 留着', 220, GREY), ('buf：上一次的', 120, GREY)],
          7: [('next → 新哑', 100, INK), ('token：IN · 8 B · Active（下一帧拷入的）', 300, INK), ('buf[0] = report', 150, INK)],
          8: [('next → 新哑', 100, INK), ('token：IN · 8 → 0 B · Active → 0（松键）', 330, RED), ('buf[0] = report', 150, INK)]}.get(
        s, [('next → 哑', 100, INK), ('token：不活跃（上一次的结果，DT 留着）', 300, GREY), ('buf：上一次的', 120, GREY)])
    mt_overlay(m, yk + 56, ov, s in (2, 3, 8))
    ovk = yk + 104
    # ---- keyboard qTDs
    ykq = m.panel('kq', 96, QTD_TITLE, '', BLUE, '#f7fbff')
    cq, ly = ykq + 48, ykq + 38
    if s == 5:
        m.cell(10, cq, 230, 40, '键盘 qTD：qtd_free 还回池里', GREY, '#ffffff', '#bbb', 10.5, dash=True)
    else:
        sub = {3: 'Active 0 · 收到 8 B', 4: 'Active 0 · 收到 8 B', 8: 'Active 0 · 收到 8 B（松键）'}.get(s, 'IN 8 B · IOC · Active')
        lab = '键盘 qTD（旧哑，重新填）' if s >= 6 else '键盘 qTD → report'
        m.cell(10, cq, 230, 40, lab, RED if s in (3, 4, 8) else BLUE, BLUE_L if s in (3, 4, 6, 8) else '#ffffff', BLUE, 10.5, sub=sub)
        m.arr([(240, cq + 20), (258, cq + 20)])
    m.cell(260, cq, 120, 40, '新哑 qTD' if s >= 6 else '哑 qTD', GREY, '#ffffff', BLUE, 10.5, dash=True, sub='Active = 0')
    if s == 1:
        mt_vlink(m, 60, ovk, cq, BLUE, 'overlay.next → 它：qh_append 把内容填进旧哑 qTD、置 Active', ly, True)
    elif s == 2:
        mt_vlink(m, 60, cq, ovk, ORANGE, '① 拷入：Active → 拷进 overlay；NAK 只改 overlay，不写回', ly)
    elif s in (3, 8):
        mt_vlink(m, 160, ovk, cq, RED, '② 写回：Active 0、剩 0 B → qTD', ly)
    elif s == 6:
        mt_vlink(m, 60, ovk, cq, BLUE, 'overlay.next 本来就指着旧哑：置 Active 后，下一帧主控就拷入', ly, True)
    m.txt(400, cq + 25, {4: '键盘 QH 现在停在哑 qTD 上：主控来问也只看到不活跃，直接走',
                         5: '在 URB 重新提交前，主控不会再问键盘', 7: '键盘 QH 又有活了'}.get(s, ''), 10.5, GREY)
    # ---- report buffer
    yrp = m.panel('rep', 54, 'report 缓冲（urb->transfer_buffer，8 B）', '绿 = 数据', GREEN, GREEN_L)
    vals = ['00', '00', '0f', '00', '00', '00', '00', '00'] if 3 <= s <= 7 else ['00'] * 8
    for i, v in enumerate(vals):
        m.cell(10 + i * 34, yrp + 26, 30, 22, v, RED if v == '0f' else (INK if s >= 3 else GREY), '#ffffff', GREEN, 10.5, True)
    m.txt(300, yrp + 41, {3: '0x0f = l 键按下（HID 用法码）', 8: '全 0 = 松开'}.get(s, ''), 11, INK)
    if s != 5:
        m.arr([(120, cq + 40), (120, yrp + 26)], GREEN)
    # ---- intrs[4]
    yi = m.panel('intrs', 56, 'intrs[4]（ehci-hcd.c 的软件表，只有 CPU 看）', 'ehci_intr_reap 扫它找完成的 qTD', PURP, PURP_L)
    s0 = '[0] 空：reap 清掉了' if s == 5 else '[0] urb = 键盘 · qh = 键盘 QH · qtd = 键盘 qTD'
    m.cell(10, yi + 26, 360, 22, s0, PURP if s in (5, 6) else INK, '#ffffff', PURP, 10.5)
    for i in range(1, 4):
        m.cell(376 + (i - 1) * 140, yi + 26, 134, 22, f'[{i}] 空（鼠标可用）' if i == 1 else f'[{i}] 空', GREY, '#ffffff', PURP, 10.5)
    # ---- MT7601U EP4, compact
    y4 = m.panel('ep4', 56, 'QH EP4（bulk IN）= 异步环里那个格子', '细节见 tiny210-mt7601u-queues.svg', BLUE, BLUE_L)
    m.arr([(46 + 96 + 43, ys + 90), (46 + 96 + 43, ys + 105), (-6, ys + 105), (-6, y4 + 14), (0, y4 + 14)], BLUE, True)
    ovt = {4: 'overlay：剩余字节写回 rx0 → 推进到 rx1'}.get(s, 'overlay：rx0 的副本 · next → rx1' if s < 4 else 'overlay：rx1 的副本 · next → rx2')
    x = 10
    for n, wd, col in [('horiz → QH EP5', 120, BLUE), ('epchar：addr 2 · EP4 · 高速 · MPS 512', 260, BLUE), (ovt, 390, ORANGE)]:
        m.cell(x, y4 + 26, wd, 22, n, col, ORANGE_L if col == ORANGE else '#ffffff', col, 10.5)
        x += wd + 6
    order = [1, 2, 3, 0] if s >= 7 else [0, 1, 2, 3]
    yq4 = m.panel('q4', 72, QTD_TITLE, '', BLUE, '#f7fbff')
    pos = {}
    for j, i in enumerate(order):
        x = 10 + j * 164
        done = s in (4, 5, 6) and i == 0
        m.cell(x, yq4 + 28, 150, 36, f'rx{i} → mt_rx_buf[{i}]', RED if done else BLUE, BLUE_L if done or (s == 7 and i == 0) else '#ffffff',
               BLUE, 10.5, sub='Active 0' if done else ('Active（挂回队尾）' if s >= 7 and i == 0 else 'IN 16 KiB · Active'))
        m.arr([(x + 150, yq4 + 46), (x + 162, yq4 + 46)])
        pos[i] = x + 75
    m.cell(10 + 4 * 164, yq4 + 28, 110, 36, '哑 qTD', GREY, '#ffffff', BLUE, 10.5, dash=True)
    yb = m.panel('buf', 58, 'mt_rx_buf[4][16 KiB]', '每个 qTD 的 buf[0] 指向一块 · 绿 = 数据', GREEN, GREEN_L)
    for j, i in enumerate(order):
        xs, xd = pos[i], 10 + i * 164 + 75
        hy = yb - 6 + j * 1.5
        m.arr([(xs, yq4 + 64), (xs, hy), (xd, hy), (xd, yb + 26)], GREEN)
    for i in range(4):
        filled = s in (4, 5, 6) and i == 0
        m.cell(10 + i * 164, yb + 26, 150, 24, f'mt_rx_buf[{i}]' + ('：DHCP Offer' if filled else ''), GREEN,
               GREEN_L if filled else '#ffffff', GREEN, 10.5)
    # ---- EP8 send path, compact
    y8 = m.panel('ep8', 54, '发送路径 EP8', '细节见 tiny210-mt7601u-queues.svg', BLUE, BLUE_L)
    for x, wd, n, on in [(10, 110, 'QH EP8', s == 8), (140, 250, 'qTD：OUT 388 B · ' + ('Active → 0' if s == 8 else '没有'), s == 8),
                         (420, 140, 'mt_tx_buf', s == 8)]:
        m.cell(x, y8 + 26, wd, 22, n, (GREEN if n == 'mt_tx_buf' else BLUE) if on else GREY, '#ffffff', GREEN if n == 'mt_tx_buf' else BLUE, 10.5)
    m.arr([(120, y8 + 37), (138, y8 + 37)])
    m.arr([(390, y8 + 37), (418, y8 + 37)], GREEN)
    m.txt(574, y8 + 41, 'overlay.next → qTD，qTD.buf[0] → 缓冲', 10.5, GREY)
    # ---- workqueues
    yw = m.panel('wq', 28 + 3 * 30 + 4, '工作队列（各 1 个 kworker 线程）', '', PURP, PURP_L)
    for j, (q, item, run, lit) in enumerate([
            ('usbkbd_wq', 'rx_work', 'usbkbd_rx_work → input_report_key → usb_submit_urb', s in (5, 6)),
            ('mt7601u_wq', 'napi work', 'mt7601u_napi_poll → service(1,0) → net_rx_dev', s in (5, 7)),
            ('mt7601u_wq', 'state_work（delayed）', '连上之后：超时、统计', False)]):
        yy = yw + 28 + j * 30
        m.o.rect(m.x + 8, yy, m.w - 16, 26, PURP_L if lit else '#ffffff', PURP, rx=3, sw=2.4 if lit else 1.1)
        m.txt(16, yy + 18, q, 10.5, PURP, mono=True, weight='600')
        m.cell(110, yy + 4, 170, 18, item, INK, '#fbf6ff', PURP, 10.5, True)
        m.arr([(282, yy + 13), (298, yy + 13)], PURP)
        m.txt(304, yy + 18, run, 11.5, INK if lit else GREY)
    # ---- consumers
    yo = m.panel('out', 56, 'input 子系统 · wlan0 协议栈', '', PURP, PURP_L)
    m.txt(10, yo + 44, {6: 'input_report_key(KEY_L, 1) + input_sync → kbd 处理器 / evdev → 终端读到 “l”',
                        7: 'net_rx_dev(wlan0) → ip → udp → 唤醒 dhcp', 8: 'dhcp 系统调用里：mt7601u_net_xmit → ehci_usb_bulk'}.get(s, '等着'),
          12, INK if s in (6, 7, 8) else GREY)


MEM_DRAW['mk'] = mem_mk

MK_REG0 = {'USBCMD': ('RS · PSE · ASE · ITC 1', '两张表都开着'), 'USBSTS': ('0', ''), 'USBINTR': ('USBINT · ERR', ''),
           'FRINDEX': ('一直在走', '每 125 µs 加 1，8 个微帧 = 1 帧'), 'PERIODICLISTBASE': ('phys(frame_list)', '1024 项'),
           'ASYNCLISTADDR': ('phys(head_qh)', '')}

MK_FR = [
    dict(hc='mk', t='K-1 两种设备、两张调度表：键盘的中断 QH 挂在周期帧表上，网卡的 bulk QH 在异步环上，共用一个 EHCI 和 IRQ 55',
         d=['usbkbd_probe → usb_submit_urb → ehci_submit_urb：第一次先 qh_create_intr 建键盘 QH（插在 anchor_qh 后面），再 qtd_fill 一个 8 B IN、IOC 的 qTD，qh_append 挂上，记进 intrs[0]。',
            '网卡和上一张图 MT-1 一样：EP4 上排好 4 个 16 KiB 接收 qTD。地址按枚举顺序分，这里假设网卡在 Hub 口 3（地址 2）、键盘在口 2（地址 3）。'],
         regs=MK_REG0, hot={'USBCMD': 'enum'}, chg=['sched', 'uf', 'kqh', 'kq', 'intrs', 'q4'],
         ctx={'enum': ('usbkbd_probe → usb_submit_urb；mt7601u_probe → bulk_rx_arm × 4', 1)},
         kbd='键盘等主机来问；网卡等主机来取帧',
         arrows=[('C:enum', 'M:sched', GREY, 'qh_create_intr：插在 anchor_qh 后'),
                 ('C:enum', 'M:kq', GREY, 'qtd_fill 8 B + qh_append'),
                 ('C:enum', 'M:intrs', GREY, 'intrs[0] = 键盘的 urb'),
                 ('C:enum', 'M:q4', GREY, 'bulk_rx_arm(EP4) × 4')]),
    dict(hc='mk', t='K-2 空闲的 1 ms：微帧 0 发 SSPLIT，TT 在低速线上问键盘（NAK），微帧 2 起发 CSPLIT 取结果；剩下的时间绕异步环问 EP4（NAK）',
         d=['键盘是低速设备，挂在高速 Hub 后面，主机不能直接用 1.5 Mb/s 和它说话：SSPLIT 把请求交给 Hub 的 TT，TT 在低速线上发 IN；CSPLIT 再去 TT 取结果（C-mask 0x1c = 微帧 2、3、4）。',
            'split 进度记在 QH 的 overlay 里。NAK 不完成 qTD、不写回、不产生中断；周期部分做完，主控在这一帧剩下的时间里绕异步环，EP4 也是 NAK。CPU 完全不知道。'],
         regs={'USBSTS': ('0', 'NAK 不算完成')}, hot={'USBSTS': 'hw'}, chg=['sched', 'uf', 'kqh', 'ep4'],
         ctx={'hw': ('RUNNING：周期表 → 键盘 QH（split）→ 异步环 → EP4', 1)},
         pk=[P_spl2(0), P_tok('hs', 'IN', 3, 1, '键盘 QH，S-mask 微帧 0', 'EHCI'), P_tok('ls', 'IN', 3, 1, 'TT 替主机发', 'Hub TT'),
             P_hs('ls', 'u', 'NAK', '没按键', '键盘'), P_spl2(1), P_tok('hs', 'IN', 3, 1, 'C-mask：微帧 2', 'EHCI'),
             P_hs('hs', 'u', 'NAK', 'TT 转告：键盘 NAK', 'Hub'), P_tok('hs', 'IN', 2, 4, '异步环：QH EP4', 'EHCI'),
             P_hs('hs', 'u', 'NAK', '网卡没帧', 'MT7601U')],
         kbd='键盘没按键：回 NAK；网卡没收到帧：回 NAK',
         seq=['a0', 'a1', 'p0', 'p1', 'p2', 'p3', 'p4', 'p5', 'p6', 'a2', 'a3', 'p7', 'p8'],
         arrows=[('C:hw', 'M:sched', BLUE, '按 FRINDEX：帧表 → 键盘 QH'),
                 ('M:kqh', 'P:0', BLUE, '按 overlay 发 SSPLIT + IN'),
                 ('P:6', 'M:kqh', BLUE, 'NAK：只改 overlay'),
                 ('M:ep4', 'P:7', BLUE, '再绕异步环：EP4 发 IN')]),
    dict(hc='mk', t='K-3 按键：TT 在低速线上收到键盘的 8 B 报告，CSPLIT 取回 → DMA 进 report → overlay 写回键盘 qTD → USBINT',
         d=['键盘回 DATA0 8 B（00 00 0f … = l 键），TT 替主机回 ACK、先存在自己的缓冲里；主机在 C-mask 的微帧发 CSPLIT + IN，Hub 把这 8 B 交上来。',
            '主控按 overlay 的 buf[0] 把 8 B DMA 进 report，剩余字节 8 → 0、DT 翻转，再把 token（Active 0）写回键盘 qTD；qTD 带 IOC，置 USBSTS.USBINT。'],
         regs={'USBSTS': ('USBINT', '键盘 qTD 完成')}, hot={'USBSTS': 'hw'}, chg=['sched', 'uf', 'kqh', 'kq', 'rep'],
         ctx={'hw': ('RUNNING：CSPLIT 取回 8 B → DMA → 写回 qTD → USBINT', 1)},
         pk=[P_spl2(0), P_tok('hs', 'IN', 3, 1, '', 'EHCI'), P_tok('ls', 'IN', 3, 1, 'TT 替主机发', 'Hub TT'),
             P_dat('ls', 'u', 'DATA0', '00 00 0f 00 00 00 00 00', '存进 TT 的缓冲', '键盘'), P_hs('ls', 'd', 'ACK', 'TT 替主机回', 'Hub TT'),
             P_spl2(1), P_tok('hs', 'IN', 3, 1, '', 'EHCI'), P_dat('hs', 'u', 'DATA0', '00 00 0f 00 00 00 00 00', 'DMA → report', 'Hub')],
         kbd='l 键按下：键盘的 EP1 交出 8 B 报告',
         seq=['a0', 'p0', 'p1', 'p2', 'p3', 'p4', 'p5', 'p6', 'p7', 'a1', 'a2', 'a3', 'a4'],
         arrows=[('M:kqh', 'P:0', BLUE, '按 overlay 发 SSPLIT + IN'),
                 ('P:7', 'M:rep', GREEN, 'DMA：8 B 写进 report'),
                 ('C:hw', 'M:kq', BLUE, 'overlay 写回 qTD：Active 0'),
                 ('C:hw', 'R:USBSTS', BLUE, 'IOC → USBINT'),
                 ('R:USBSTS', 'C:irq', RED, 'USBINT → IRQ 55')]),
    dict(hc='mk', t='K-4 同一帧剩下的时间：网卡也收到 DHCP Offer → EP4 IN 拿到数据 → 写回 rx0 → 还是同一个 USBINT 位',
         d=['和 MT-5 一样：网卡在空口收帧、回 ACK；主控绕到 EP4 时拿到数据，DMA 进 mt_rx_buf[0]，overlay 写回 rx0。',
            'USBSTS 只有一个 USBINT 位，不记是哪个 qTD 完成的。两次完成落在同一个中断阈值里（ITC = 1 微帧）就只来一次 IRQ 55，ehci_irq 只能两边都看一遍。'],
         regs={'USBSTS': ('USBINT', '还是这一位')}, hot={'USBSTS': 'hw'}, chg=['sched', 'uf', 'ep4', 'q4', 'buf'],
         ctx={'hw': ('RUNNING：异步环 → EP4 收数据 → 写回 rx0', 1)},
         pk=[P_sig('air', 'u', '802.11 Data', 'DHCP Offer（网卡硬件解密）', '', '路由器'), P_sig('air', 'd', 'ACK', '网卡硬件自己回', '', 'MT7601U'),
             P_tok('hs', 'IN', 2, 4, 'QH EP4', 'EHCI'),
             P_sig('hs', 'u', 'DATAx（短包）', '长度 4 + RXWI 28 + 802.11 帧 + 尾 4', 'DMA → mt_rx_buf[0]', 'MT7601U'),
             P_hs('hs', 'd', 'ACK', '', 'EHCI')],
         kbd='网卡 MAC 把收到的帧排进 EP4；键盘等下一帧',
         seq=['p0', 'p1', 'a0', 'p2', 'p3', 'p4', 'a1', 'a2', 'a3'],
         arrows=[('M:ep4', 'P:2', BLUE, '按 overlay 发 IN'),
                 ('P:3', 'M:buf', GREEN, 'DMA → mt_rx_buf[0]'),
                 ('C:hw', 'M:q4', BLUE, '写回 rx0：Active 0'),
                 ('C:hw', 'R:USBSTS', BLUE, 'IOC → 同一个 USBINT')]),
    dict(hc='mk', t='K-5 IRQ 55：ehci_irq 分不清是谁完成的，两边都看：ehci_intr_reap 交还键盘的 URB，mt7601u_rx_irq 排 NAPI',
         d=['ehci_irq 读 USBSTS、写 1 清；USBINT 时先 ehci_intr_reap 扫 intrs[4]：键盘 qTD 不 Active → 清掉 intrs[0]，qtd_free，usb_hcd_giveback_urb → urb 变 IDLE → usbkbd_irq → queue_work(usbkbd_wq)。',
            '再调 mt7601u_rx_irq → napi_schedule → queue_work(mt7601u_wq)。两件事在硬中断里都只做登记，真正的处理交给两个 kworker。'],
         regs={'USBSTS': ('0', '写 1 清掉')}, hot={'USBSTS': 'irq'}, chg=['kq', 'intrs', 'wq'],
         ctx={'irq': ('RUNNING：清 USBSTS → reap 键盘 URB → napi_schedule', 1)},
         kbd='键盘 QH 停在哑 qTD 上：URB 重新提交前，主控不会再问键盘',
         arrows=[('R:USBSTS', 'C:irq', RED, '读 USBSTS，写 1 清'),
                 ('C:irq', 'M:intrs', RED, 'ehci_intr_reap：扫 intrs[4]'),
                 ('C:irq', 'M:kq', RED, 'qtd_free 键盘 qTD'),
                 ('C:irq', 'M:wq', RED, 'giveback → usbkbd_irq → queue_work'),
                 ('C:irq', 'M:wq', RED, 'mt7601u_rx_irq → napi_schedule'),
                 ('M:wq', 'C:kwq', PURP, '唤醒 usbkbd_wq'),
                 ('M:wq', 'C:nwq', PURP, '唤醒 mt7601u_wq')]),
    dict(hc='mk', t='K-6 usbkbd_wq：和上一份报告比较，报 KEY_L，再提交同一个 URB：qtd_fill + qh_append 让键盘 QH 重新有活',
         d=['usbkbd_rx_work → usbkbd_report：和上一份报告比较，input_report_key(KEY_L, 1) + input_sync，交给 input 子系统（kbd 处理器 / evdev）。',
            'usb_submit_urb → ehci_submit_urb：qtd_fill 一个新的 8 B IN qTD，qh_append 把它填进旧哑 qTD、再挂新哑；intrs[0] 重新记上。overlay 的 next 本来就指着旧哑，下一帧主控就拷入。'],
         chg=['kqh', 'kq', 'intrs', 'wq', 'out'],
         ctx={'kwq': ('RUNNING：usbkbd_rx_work → input_report_key → usb_submit_urb', 1)},
         kbd='下一个 1 ms 帧起，键盘又会被问到',
         arrows=[('M:wq', 'C:kwq', PURP, '取出 rx_work'),
                 ('C:kwq', 'M:rep', PURP, '读报告，和上一份比较'),
                 ('C:kwq', 'M:out', PURP, 'input_report_key(KEY_L) + sync'),
                 ('C:kwq', 'M:kq', PURP, 'qtd_fill + qh_append'),
                 ('C:kwq', 'M:intrs', PURP, 'intrs[0] = urb')]),
    dict(hc='mk', t='K-7 mt7601u_wq：NAPI 收包。两个 kworker 各跑各的，主控也同时在问两个设备',
         d=['mt7601u_napi_poll → service(1,0)：bulk_rx_complete 摘 rx0 → rx_parse → bulk_rx_arm 把 mt_rx_buf[0] 挂回 EP4 队尾 → net_rx_dev(wlan0) → 唤醒 dhcp。',
            '两个 kworker 各是一个线程，由调度器轮流跑；键盘 QH 和 EP4 QH 各有各的 qTD 链，CPU 处理哪一个都不影响主控继续问另一个。'],
         chg=['q4', 'buf', 'wq', 'out'],
         ctx={'nwq': ('RUNNING：napi_poll → bulk_rx_complete → rx_parse → net_rx_dev', 1), 'usr': ('dhcp 被唤醒：拿到 Offer', 1)},
         kbd='EP4 又是 4 个 qTD 排着；键盘每 1 ms 被问一次',
         arrows=[('M:wq', 'C:nwq', PURP, '取出 napi work'),
                 ('C:nwq', 'M:q4', PURP, 'bulk_rx_complete：摘 rx0'),
                 ('C:nwq', 'M:buf', PURP, 'rx_parse：拆帧'),
                 ('M:buf', 'M:q4', PURP, 'bulk_rx_arm：挂回队尾'),
                 ('C:nwq', 'M:out', PURP, 'net_rx_dev(wlan0)'),
                 ('M:out', 'C:usr', GREEN, '唤醒 dhcp')]),
    dict(hc='mk', t='K-8 发包时松开键：dhcp 持 dev->lock（自旋锁，中断关着）在 wait_qtd 里忙等 EP8；主控照样问键盘，但 IRQ 55 要等放锁才进来',
         d=['mt7601u_net_xmit 拿 dev->lock：xv6 的 acquire 会 push_off 关掉本 CPU 的中断（S5PV210 只有一个核）；ehci_usb_bulk 在锁里挂 EP8 qTD，wait_qtd 忙等 Active。',
            '主控不受影响：周期部分照样问键盘，松键报告（全 0）照样 DMA、写回、置 USBINT（低速一侧的 SSPLIT 那半没画）。但 CPU 中断关着，IRQ 55 先挂着，release(&dev->lock) 开中断后才进 ehci_irq。'],
         regs={'USBSTS': ('USBINT', '置上了，CPU 中断关着')}, hot={'USBSTS': 'hw'}, chg=['sched', 'uf', 'kqh', 'kq', 'rep', 'ep8', 'out'],
         ctx={'usr': ('RUNNING：持 dev->lock（中断关）→ wait_qtd 忙等 EP8', 1), 'hw': ('RUNNING：周期表问键盘，异步环发 EP8', 1),
              'irq': ('IRQ 55 挂着：等 CPU 开中断', 1)},
         pk=[P_tok('hs', 'OUT', 2, 8, 'QH EP8', 'EHCI'), P_sig('hs', 'd', 'DATAx 388 B', 'TXINFO + TXWI + MPDU + 0 × 4', '来自 mt_tx_buf', 'EHCI'),
             P_hs('hs', 'u', 'ACK', '', 'MT7601U'), P_spl2(1), P_tok('hs', 'IN', 3, 1, '', 'EHCI'),
             P_dat('hs', 'u', 'DATA1', '00 00 00 00 00 00 00 00', 'DMA → report（松键）', 'Hub')],
         kbd='l 键松开：键盘报告变成全 0',
         seq=['a0', 'a1', 'p0', 'p1', 'p2', 'p3', 'p4', 'p5', 'a2', 'a3', 'a4', 'a5'],
         arrows=[('C:usr', 'M:ep8', GREEN, 'ehci_usb_bulk：挂 EP8 qTD'),
                 ('M:ep8', 'P:0', BLUE, '异步环：OUT + DATA'),
                 ('P:5', 'M:rep', GREEN, 'DMA：松键报告'),
                 ('C:hw', 'R:USBSTS', BLUE, 'USBINT 置上'),
                 ('R:USBSTS', 'C:irq', RED, '挂着：中断关'),
                 ('M:ep8', 'C:usr', GREEN, 'wait_qtd 返回 → 放锁 → IRQ 进来')]),
]


# --------------------------------------------------------------------------- URB handling: EHCI (tiny210) vs DWC2 (rpi3)
def urb_cells(o, x, y, w, rows, col, bg, title, sub=''):
    """a struct drawn as a titled box of field rows; returns the y of each row's centre"""
    h = 30 + len(rows) * 24 + 6
    o.rect(x, y, w, h, bg, col, rx=6, sw=1.8)
    o.text(x + 10, y + 20, title, 13.5, col, weight='600')
    if sub:
        o.text(x + w - 10, y + 20, sub, 11, GREY, anchor='end')
    ys = []
    for i, r in enumerate(rows):
        yy = y + 30 + i * 24
        o.rect(x + 8, yy, w - 16, 20, '#ffffff', col, rx=3, sw=0.9)
        o.text(x + 16, yy + 14.5, r, 11, INK, mono=True)
        ys.append(yy + 10)
    return h, ys


def urb_compare_figure():
    W = 2000
    s = Svg(W, 10)
    s.text(20, 34, 'URB 交给主控驱动之后：EHCI（tiny210）一次翻译成描述符交给硬件，DWC2（rpi3）只登记成软件请求、每一相由 CPU 推进', 21, INK, weight='600')
    s.text(20, 60, '同一只低速键盘（接在 Hub 后面，要 split）、同一个 usbkbd 驱动：类驱动一侧完全一样，区别全在 HCD。'
                   '紫 = 只有 CPU 读写 · 蓝 = 主控读写（EHCI 在内存里，DWC2 是 MMIO 寄存器）· 绿 = 数据', 13.5, GREY)
    # ---------------- memory: what the HCD makes from one URB
    TOP = 80
    HALF = (W - 60) / 2
    for k, (name, col) in enumerate([('EHCI（tiny210 ehci-hcd.c）：URB → qTD 挂在 QH 上', BLUE), ('DWC2（rpi3 dwc2.c）：URB → interrupt_rx[i]，等着轮到通道 6', RED)]):
        x0 = 20 + k * (HALF + 20)
        s.rect(x0, TOP, HALF, 480, '#fcfcfd', col, rx=10, sw=2)
        s.text(x0 + 16, TOP + 28, name, 16, col, weight='600')
    URB_ROWS = ['dev = 键盘 · endpoint = 1 · IN', 'transfer_buffer → report（8 B）', 'complete = usbkbd_irq', 'state = SUBMITTED']
    # EHCI side
    x0 = 20
    hu, yu = urb_cells(s, x0 + 16, TOP + 46, 300, URB_ROWS, PURP, PURP_L, 'struct urb', '类驱动的')
    hi, yi = urb_cells(s, x0 + 16, TOP + 56 + hu, 300, ['urb → 上面这个 urb', 'qh  → 键盘 QH', 'qtd → 键盘 qTD'], PURP, PURP_L,
                       'intrs[i]', '只用来在完成时找回 urb')
    s.path([(x0 + 316, TOP + 56 + hu + 40), (x0 + 340, TOP + 56 + hu + 40), (x0 + 340, TOP + 46 + 40), (x0 + 318, TOP + 46 + 40)], PURP, 1.4)
    qx = x0 + 420
    s.text(qx, TOP + 62, '周期帧表 [n] → anchor_qh →', 11.5, BLUE, mono=True)
    hq, yq = urb_cells(s, qx, TOP + 72, 520, ['epchar：addr 3 · EP1 · 低速 · MPS 8', 'epcap：S 0x01 · C 0x1c · Hub 1 · 口 2',
                                              'overlay：next → qTD · DT · split 进度'], BLUE, BLUE_L, 'QH 键盘 EP1（qhs[] 里的一项）',
                       '第一次提交时 qh_create_intr 建')
    hd, yd = urb_cells(s, qx, TOP + 92 + hq, 520, ['next → 哑 qTD', 'token：IN · 8 B · IOC · Active', 'buf[0] = phys(transfer_buffer)'],
                       BLUE, BLUE_L, 'qTD（qtds[] 池里单独分配）', 'qtd_fill + qh_append')
    s.path([(qx + 260, TOP + 72 + hq), (qx + 260, TOP + 92 + hq)], BLUE, 1.6, '5 3')
    s.text(qx + 268, TOP + 86 + hq, 'overlay.next', 10.5, BLUE)
    s.path([(x0 + 340, yi[1]), (x0 + 380, yi[1]), (x0 + 380, yq[0]), (qx, yq[0])], PURP, 1.2, '4 3')
    s.path([(x0 + 316, yi[2]), (x0 + 395, yi[2]), (x0 + 395, yd[1]), (qx, yd[1])], PURP, 1.2, '4 3')
    by = TOP + 112 + hq + hd
    s.rect(qx, by, 520, 40, GREEN_L, GREEN, rx=6, sw=1.6)
    s.text(qx + 10, by + 25, 'report 缓冲（transfer_buffer，8 B）：主控 DMA 直接写进来', 12, GREEN, weight='600')
    s.path([(qx + 470, yd[2]), (qx + 540, yd[2]), (qx + 540, by + 20), (qx + 522, by + 20)], GREEN, 1.6)
    s.path([(x0 + 316, yu[1]), (x0 + 360, yu[1]), (x0 + 360, by + 30), (qx, by + 30)], GREEN, 1.2, '4 3')
    s.lines(x0 + 16, TOP + 412, ['提交时一次性把 URB 翻译成主控认识的格式（qTD 挂在 QH 上），之后硬件自己按周期帧表每 1 ms 去问。',
                                 'NAK、split 进度、toggle 都在 QH 的 overlay 里，CPU 不管；只有 qTD 写回 Active 0 才来一次中断。',
                                 '每个端点一个 QH：键盘、鼠标、网卡的 URB 同时挂在硬件上，互不排队。'], 12.5, gap=20)
    # DWC2 side
    x0 = 40 + HALF
    hu, yu = urb_cells(s, x0 + 16, TOP + 46, 300, URB_ROWS, PURP, PURP_L, 'struct urb', '类驱动的')
    hr, yr = urb_cells(s, x0 + 16, TOP + 56 + hu, 300, ['urb → 上面这个 urb', 'pending = 1（等通道 6）', 'inflight · complete_split',
                                                         'csplit_retries · last_issue_frame', 'retry_work（dwc2_periodic_wq）',
                                                         'work（system_wq）'], PURP, PURP_L, 'interrupt_rx[i]（4 个槽）', 'dwc2_submit_urb 填')
    s.path([(x0 + 316, yr[0]), (x0 + 340, yr[0]), (x0 + 340, TOP + 46 + 40), (x0 + 318, TOP + 46 + 40)], PURP, 1.4)
    cx = x0 + 420
    hs_, ys_ = urb_cells(s, cx, TOP + 46, 520, ['interrupt_rx_inflight = i（谁占着通道 6）', 'udev->interrupt_in_toggle（软件记 DATA0/1）'],
                         PURP, PURP_L, '其他软件状态', '')
    hc, yc = urb_cells(s, cx, TOP + 66 + hs_, 520, ['HCCHAR6：addr 3 · EP1 · 低速 · 中断 · CHENA', 'HCSPLT6：Hub 1 · 口 2 · COMPSPLT 0/1',
                                                    'HCTSIZ6：8 B · 1 包 · DATA0/1', 'HCDMA6 = transfer_buffer', 'HCINT6：ACK / NYET / NAK / XFERCOMPL'],
                       BLUE, BLUE_L, '通道 6 寄存器（MMIO，8 个通道里的一个）', '每一相 CPU 写一遍')
    s.path([(x0 + 316, yr[2]), (x0 + 380, yr[2]), (x0 + 380, yc[0]), (cx, yc[0])], RED, 1.6)
    s.text(x0 + 376, (yr[2] + yc[0]) / 2 - 2, 'rx_start', 11, RED, weight='600', anchor='end')
    s.text(x0 + 376, (yr[2] + yc[0]) / 2 + 12, 'CPU 抄', 10.5, RED, anchor='end')
    by = TOP + 86 + hs_ + hc
    s.rect(cx, by, 520, 40, GREEN_L, GREEN, rx=6, sw=1.6)
    s.text(cx + 10, by + 25, 'report 缓冲：提交时 cache clean，完成后 invalidate', 12, GREEN, weight='600')
    s.path([(cx + 470, yc[3]), (cx + 540, yc[3]), (cx + 540, by + 20), (cx + 522, by + 20)], GREEN, 1.6)
    s.lines(x0 + 16, TOP + 412, ['提交时只登记成软件请求，硬件什么都不知道；主控只认通道寄存器，每一相（SSPLIT、CSPLIT、重试）都要 CPU 从 interrupt_rx 抄过去。',
                                 'split 进度、toggle、重试次数都在软件里。NAK、NYET、ACK 每一个都进中断。',
                                 '中断传输只有通道 6：几个 URB 轮流用它（interrupt_rx_rotate），一次只有一个在途。'], 12.5, gap=20)
    # ---------------- two swim-lane timelines for one key press
    LANES = [('cls', '类驱动 usbkbd', GREEN), ('hcd', 'HCD 提交（调用者上下文）', GREEN), ('wq', '工作队列 / 定时器', PURP),
             ('hw', '主控硬件', BLUE), ('irq', 'CPU 硬中断', RED)]
    LX, LW, CX0 = 20, 200, 240
    COLW = (W - 20 - CX0) / 11

    def timeline(y, title, col, evs, tally):
        LH = 116
        H = 40 + len(LANES) * LH + 40
        s.rect(20, y, W - 40, H, '#ffffff', col, rx=10, sw=2)
        s.text(36, y + 26, title, 16, col, weight='600')
        ly = {}
        for i, (k, name, c) in enumerate(LANES):
            yy = y + 40 + i * LH
            ly[k] = yy
            s.rect(LX + 10, yy + 4, LW - 10, LH - 8, '#fafafa', c, rx=6, sw=1.2)
            s.lines(LX + 20, yy + 30, wrap(name, 11), 13, gap=18, fill=c)
            s.add(f'<line x1="{CX0}" y1="{yy + LH}" x2="{W - 30}" y2="{yy + LH}" stroke="#eee" stroke-width="1"/>')
        prev = None
        for n, (lane, c0, span, txt) in enumerate(evs):
            c = dict((k, cc) for k, _, cc in LANES)[lane]
            x = CX0 + c0 * COLW + 4
            w = span * COLW - 8
            yy = ly[lane] + 6
            s.rect(x, yy, w, LH - 12, '#ffffff', c, rx=6, sw=1.8)
            sbadge(s, x + 14, yy + 14, str(n + 1), c)
            tx = x + (34 if n >= 9 else 28)
            s.lines(tx, yy + 19, wrap(txt, (x + w - tx - 8) / 12.5)[:6], 11.5, gap=16, fill=INK)
            if prev:
                px, pyy, pw = prev
                a = (px + pw, pyy + (LH - 12) / 2)
                b = (x, yy + (LH - 12) / 2)
                mx = (a[0] + b[0]) / 2 if b[0] > a[0] + 8 else a[0] + 4
                s.path([a, (mx, a[1]), (mx, b[1]), b], GREY, 1.4)
            prev = (x, yy, w)
        s.text(36, y + H - 14, tally, 13.5, col, weight='600')
        return H

    ty = TOP + 500
    E = [('cls', 0, 1, 'usb_submit_urb(urb)'),
         ('hcd', 1, 1, 'ehci_submit_urb：qtd_fill + qh_append，intrs[i] 记下'),
         ('hw', 2, 5, '每 1 ms 按帧表：SSPLIT + IN（微帧 0）→ CSPLIT + IN（微帧 2–4）→ NAK。NAK 只改 overlay，不写回、不中断，CPU 完全不知道 …… × N'),
         ('hw', 7, 1, '按键：CSPLIT 拿到 8 B → DMA → 写回 qTD → 置 USBINT'),
         ('irq', 8, 2, 'ehci_irq → ehci_intr_reap 扫 intrs → giveback（就在硬中断里）→ usbkbd_irq → queue_work'),
         ('cls', 10, 1, 'usbkbd_wq：rx_work → input_report_key → usb_submit_urb（回到 1）')]
    h1 = timeline(ty, 'EHCI：一次按键，CPU 只进来 3 次（提交、1 次中断、1 次 work）；没按键时一次都不进来', BLUE, E,
                  '空闲时每次轮询的 CPU 开销：0。硬件自己按帧表问，NAK 不产生中断。')
    D = [('cls', 0, 1, 'usb_submit_urb(urb)'),
         ('hcd', 1, 1, 'dwc2_submit_urb：占一个 interrupt_rx 槽，pending = 1，cache clean；不碰硬件'),
         ('wq', 2, 1, 'dwc2_periodic_wq：retry_work 到期 → 通道 6 空 → rx_start 写寄存器：SSPLIT'),
         ('hw', 3, 1, 'SSPLIT + IN → Hub 回 ACK'),
         ('irq', 4, 1, '快路径：complete_split = 1，等 2 个微帧，rx_start：CSPLIT'),
         ('hw', 5, 1, 'CSPLIT + IN → NYET（TT 还没结果）'),
         ('irq', 6, 1, '快路径：同一帧内再发 CSPLIT（最多 3 次）'),
         ('hw', 7, 1, 'CSPLIT → NAK（没按键）或 DATA 8 B（按键）'),
         ('irq', 8, 1, '屏蔽 HAINTMSK → schedule_work 交给 system_wq'),
         ('wq', 9, 1, 'system_wq：rx_complete。NAK → 放通道，等下个 bInterval（回 3）；数据 → toggle → giveback'),
         ('cls', 10, 1, 'usbkbd_wq：rx_work → input → usb_submit_urb（回到 1）')]
    h2 = timeline(ty + h1 + 20, 'DWC2：一次按键，CPU 每一相都要进来；没按键时每次轮询也要 1 次 retry_work + 2–4 次硬中断 + 1 次 system_wq', RED, D,
                  '空闲时每次轮询的 CPU 开销：定时器 work 1 次 + 硬中断 2–4 次 + system_wq 1 次（rpi3 上按 bInterval 换算成 10 ms 的 tick）。')
    y = ty + h1 + 20 + h2 + 20
    s.lines(30, y + 10, ['两边相同的是：giveback 到类驱动重新提交之间，这个端点没人去问。EHCI 是 QH 停在不活跃的哑 qTD 上，DWC2 是通道已释放、请求不再 pending。',
                         'EHCI 部分按 tiny210 分支的 ehci-hcd.c（ehci_submit_urb、ehci_intr_reap、ehci_irq）画；DWC2 部分按本分支 dwc2.c（dwc2_submit_urb、dwc2_interrupt_rx_irq_fast、dwc2_interrupt_rx_complete）画。'],
            12.5, gap=20, fill=GREY)
    s.h = int(y + 60)
    return s.render()


# --------------------------------------------------------------------------- EHCI vs xHCI: why the design differs
def xd_cell(o, x, y, w, h, label, col=INK, bg='#ffffff', st=None, size=11.5, dash=False, mono=False, bold=False):
    o.rect(x, y, w, h, bg, st or col, rx=3, sw=1.1, dash='4 3' if dash else None)
    o.text(x + w / 2, y + h / 2 + size * 0.36, label, size, col, anchor='middle', mono=mono, weight='600' if bold else None)


def xd_tag(o, x, y, label, col, up=True):
    """a pointer marker under (or over) a ring cell"""
    o.path([(x, y + (14 if up else -14)), (x, y)], col, 1.6)
    o.text(x, y + (28 if up else -18), label, 11, col, anchor='middle', weight='600')


def ehci_xhci_figure():
    W = 2000
    s = Svg(W, 10)
    s.text(20, 34, 'EHCI 和 xHCI 的设计区别：EHCI 是“软件排表、硬件照表走”，xHCI 是“软件放活、敲门铃，调度交给控制器”', 21, INK, weight='600')
    s.text(20, 60, '紫 = 软件写的指针 / 字段 · 蓝 = 控制器写的 · 绿 = 软件敲的门铃 · 红圈 = 设计上的难点，绿圈 = xHCI 的对应解法', 13.5, GREY)
    # ---------------- row A: who does the scheduling
    y = 84
    s.text(20, y + 14, 'CPU 管的事越来越少 →', 13, GREY, weight='600')
    bw = (W - 40 - 2 * 50) / 3
    for k, (name, col, rows) in enumerate([
            ('DWC2（rpi3）', RED, ['8 个通道寄存器，CPU 每一相写一遍', '每个 ACK / NYET / NAK 都进中断', '调度、split、toggle 全在软件']),
            ('EHCI（tiny210）', BLUE, ['软件在内存里建调度表：帧表 + 异步环', 'split 的微帧（S/C-mask）、带宽由软件算', '只管高速；全 / 低速根口靠 OHCI / UHCI']),
            ('xHCI', GREEN, ['软件只交代端点类型和 Interval', '往环上放 TRB、敲门铃；何时问、split、带宽由控制器定', '低 / 全 / 高 / 超速一个控制器全包'])]):
        x = 20 + k * (bw + 50)
        s.rect(x, y + 24, bw, 104, '#ffffff', col, rx=8, sw=2)
        s.text(x + 14, y + 48, name, 16, col, weight='600')
        s.lines(x + 14, y + 72, ['· ' + r for r in rows], 12.5, gap=19)
        if k < 2:
            s.path([(x + bw + 6, y + 76), (x + bw + 44, y + 76)], GREY, 2.4)
    # ---------------- row B: the data structures
    TOP = y + 150
    PH = 530
    HALF = (W - 60) / 2
    s.rect(20, TOP, HALF, PH, '#fcfdff', BLUE, rx=10, sw=2)
    s.text(36, TOP + 28, 'EHCI：内存里两张调度表，软件和控制器共用链表', 16, BLUE, weight='600')
    s.rect(40 + HALF, TOP, HALF, PH, '#fbfefb', GREEN, rx=10, sw=2)
    s.text(56 + HALF, TOP + 28, 'xHCI：每个端点一条环，外加命令环、事件环；没有调度表', 16, GREEN, weight='600')
    # EHCI side
    x0 = 36
    for i, n in enumerate(['PERIODICLISTBASE', 'FRINDEX', 'ASYNCLISTADDR', 'USBSTS.USBINT']):
        xd_cell(s, x0 + i * 230, TOP + 44, 220, 24, n, BLUE, BLUE_L, size=11, mono=True)
    yy = TOP + 96
    s.text(x0, yy + 16, '周期', 12, BLUE, weight='600')
    for i, n in enumerate(['[0]', '[1]', '…', '[1023]']):
        xd_cell(s, x0 + 40 + i * 52, yy, 46, 24, n, INK, mono=True, size=10.5)
    s.path([(x0 + 248, yy + 12), (x0 + 270, yy + 12)], BLUE, 1.4)
    xd_cell(s, x0 + 272, yy, 250, 24, 'QH 中断端点（S-mask / C-mask）', BLUE, '#ffffff', size=11)
    s.path([(x0 + 522, yy + 12), (x0 + 544, yy + 12)], BLUE, 1.4)
    xd_cell(s, x0 + 546, yy, 110, 24, 'qTD', BLUE, size=11)
    s.path([(x0 + 656, yy + 12), (x0 + 678, yy + 12)], BLUE, 1.4)
    xd_cell(s, x0 + 680, yy, 100, 24, '哑 qTD', GREY, dash=True, size=11)
    s.text(x0 + 272, yy + 44, '软件决定挂在哪些帧项上、哪个微帧发 SSPLIT / CSPLIT', 11.5, PURP)
    yy += 72
    s.text(x0, yy + 16, '异步', 12, BLUE, weight='600')
    for i, n in enumerate(['head_qh', 'QH EP4', 'QH EP8', 'QH EP0 …']):
        xd_cell(s, x0 + 40 + i * 140, yy, 124, 24, n, BLUE, dash=i == 0, size=11)
        if i < 3:
            s.path([(x0 + 164 + i * 140, yy + 12), (x0 + 178 + i * 140, yy + 12)], BLUE, 1.4)
    s.path([(x0 + 40 + 3 * 140 + 62, yy + 24), (x0 + 40 + 3 * 140 + 62, yy + 36), (x0 + 102, yy + 36), (x0 + 102, yy + 26)], BLUE, 1.2, '4 3')
    xd_cell(s, x0 + 650, yy, 130, 24, 'qTD → qTD → 哑', BLUE, size=11)
    s.path([(x0 + 320, yy), (x0 + 320, yy - 10), (x0 + 715, yy - 10), (x0 + 715, yy)], BLUE, 1.2)
    s.text(x0 + 40, yy + 58, 'ASE = 1 时控制器一圈圈绕环读 QH，哪怕所有端点都没活', 11.5, GREY)
    issues = [
        ('调度表由软件建：帧表 1024 项挂哪些、S-mask / C-mask、周期带宽都要 HCD 自己算。'),
        ('软件和控制器同时读写同一条链表：挂 qTD 要用“填旧哑 qTD、最后置 Active”的技巧；摘 QH 要按 IAA 门铃，等控制器放手才能释放。'),
        ('完成时只有一个 USBINT 位：软件要扫 qTD，找 Active 变成 0 的那个（tiny210 扫 intrs[4]，Linux 扫整个周期调度）。'),
        ('异步环开着就一直读内存；空闲时只能关 ASE 来省电。'),
        ('只管高速：全 / 低速设备插根口要交给伴随的 OHCI / UHCI，PORT_OWNER 来回切；qTD 最多 5 页（20 KB）。')]
    ly = TOP + 296
    for i, t in enumerate(issues):
        sbadge(s, x0 + 10, ly - 4, str(i + 1), RED)
        rows = wrap(t, 70)
        s.lines(x0 + 26, ly, rows, 12.5, gap=18)
        ly += len(rows) * 18 + 10
    # xHCI side
    x0 = 56 + HALF
    for i, n in enumerate(['DCBAAP', 'CRCR（命令环）', 'ERSTBA / ERDP', 'Doorbell[0..255]']):
        xd_cell(s, x0 + i * 230, TOP + 44, 220, 24, n, BLUE, BLUE_L, size=11, mono=True)
    yy = TOP + 88
    s.text(x0, yy + 16, 'DCBAA', 12, BLUE, weight='600', mono=True)
    xd_cell(s, x0 + 60, yy, 70, 24, '[slot]', INK, mono=True, size=10.5)
    s.path([(x0 + 130, yy + 12), (x0 + 150, yy + 12)], BLUE, 1.4)
    s.rect(x0 + 152, yy - 6, 720, 60, '#ffffff', BLUE, rx=4, sw=1.2)
    s.text(x0 + 162, yy + 9, 'Device Context（控制器维护，软件经命令修改）', 11, BLUE, weight='600')
    xd_cell(s, x0 + 162, yy + 18, 330, 26, 'Slot：速度 · TT 的 Hub 槽 / 口 · 地址（控制器分）', INK, size=10.5)
    xd_cell(s, x0 + 500, yy + 18, 362, 26, 'EP1 IN：类型 中断 · Interval · MPS · TR Dequeue', INK, size=10.5)
    s.text(x0 + 162, yy + 74, '软件只写 Interval 和 TT 信息：什么时候问、split 在哪个微帧，都由控制器排', 11.5, PURP)
    # transfer ring
    yy = TOP + 182
    s.text(x0, yy + 16, '传输环', 12, BLUE, weight='600')
    s.text(x0, yy + 32, '（EP1 IN）', 10.5, GREY)
    trb = [('已完成', GREY, 0), ('已完成', GREY, 0), ('Normal 8 B', BLUE, 1), ('Normal 8 B', BLUE, 1), ('空', '#999', 0), ('空', '#999', 0), ('Link → 环头', INK, 0)]
    for i, (n, c, cy) in enumerate(trb):
        xd_cell(s, x0 + 70 + i * 116, yy + 4, 108, 28, n + (' · C=1' if cy else ''), c, BLUE_L if cy else '#ffffff', BLUE, 10.5)
    s.path([(x0 + 70 + 6 * 116 + 54, yy + 4), (x0 + 70 + 6 * 116 + 54, yy - 6), (x0 + 124, yy - 6), (x0 + 124, yy + 3)], INK, 1.2, '4 3')
    xd_tag(s, x0 + 70 + 2 * 116 + 54, yy + 32, 'Dequeue（控制器）', BLUE)
    xd_tag(s, x0 + 70 + 4 * 116 + 54, yy + 32, 'Enqueue（软件）', PURP)
    s.path([(x0 + 905, TOP + 68), (x0 + 905, yy + 18), (x0 + 884, yy + 18)], GREEN, 1.6)
    s.text(x0 + 895, TOP + 152, '敲 Doorbell[slot]：', 11, GREEN, weight='600', anchor='end')
    s.text(x0 + 895, TOP + 166, '“EP1 的环上有新 TRB”', 11, GREEN, anchor='end')
    # event ring
    yy = TOP + 262
    s.text(x0, yy + 16, '事件环', 12, BLUE, weight='600')
    ev = [('已读', GREY), ('Transfer Event：EP1 · 成功 · 剩 0', BLUE), ('Port Status Change', BLUE), ('空', '#999')]
    xs = x0 + 70
    for n, c in ev:
        wd = 250 if n.startswith('Transfer') else (150 if n.startswith('Port') else 80)
        xd_cell(s, xs, yy + 4, wd, 28, n, c, BLUE_L if c == BLUE else '#ffffff', BLUE, 10.5)
        if n.startswith('Transfer'):
            xd_tag(s, xs + 40, yy + 32, 'ERDP（软件读到这）', PURP)
        if n == '空':
            xd_tag(s, xs + 40, yy + 32, '控制器往这写', BLUE)
        xs += wd + 8
    s.text(xs + 10, yy + 22, '按完成顺序报告，不用扫描', 11.5, GREY)
    # command ring
    yy = TOP + 334
    s.text(x0, yy + 16, '命令环', 12, BLUE, weight='600')
    xs = x0 + 70
    for n in ['Enable Slot', 'Address Device（控制器分配地址）', 'Configure Endpoint（检查带宽）']:
        wd = 110 if n == 'Enable Slot' else 250
        xd_cell(s, xs, yy + 4, wd, 28, n, INK, '#ffffff', BLUE, 10.5)
        xs += wd + 8
    s.text(x0 + 70, yy + 50, '软件敲 Doorbell[0]；控制器做完在事件环里写 Command Completion Event', 11.5, GREY)
    fixes = [
        ('没有调度表：Interval 写进 EP Context，控制器自己决定哪一帧、哪个微帧去问，split 也由它根据 Slot Context 的 TT 信息做。'),
        ('单向环：软件只动 Enqueue，控制器只动 Dequeue，用 Cycle bit 区分新旧 TRB；不需要哑 TRB，也不需要 IAA。'),
        ('事件环：每个完成都是一条事件，写明哪个槽、哪个端点、剩多少字节；软件从 ERDP 往后读，读完写回 ERDP。'),
        ('门铃：没敲就不读那条环，空闲时不碰内存；周期端点由控制器按 Interval 自己去问。'),
        ('所有速度一个控制器，没有伴随控制器；TRB 可以用 Chain / Link 接任意长的缓冲，64 位地址，多个 interrupter / MSI-X。')]
    ly = TOP + 412
    for i, t in enumerate(fixes):
        sbadge(s, x0 + 10, ly - 4, str(i + 1), GREEN)
        rows = wrap(t, 70)
        s.lines(x0 + 26, ly, rows, 12.5, gap=18)
        ly += len(rows) * 18 + 8
    # ---------------- row C: side-by-side table
    ty = TOP + PH + 24
    cols = [('方面', 170), ('EHCI', 560), ('xHCI', 620), ('为什么这样改', 570)]
    rows = [
        ('调度', '软件建帧表 + 异步环，硬件照表走', '没有调度表：每个端点一条环，Interval 写在 EP Context，控制器排', 'USB 3 速度高、端点多，软件排表跟不上，也不知道真实时序'),
        ('低 / 全速 split', '软件算 S-mask / C-mask 写进 QH', '控制器按 Slot Context 的 TT 信息自己做', '微帧级的时序交给硬件更准'),
        ('带宽', 'HCD 自己记账', 'Configure Endpoint 命令由控制器检查，不够就报错', '只有控制器知道真实占用'),
        ('交给硬件', '改共享链表：哑 qTD、摘 QH 要 IAA', '单向环 + Cycle bit：软件动 Enqueue，硬件动 Dequeue', '去掉软硬件同时改链表的竞争'),
        ('空闲时', 'ASE 开着就一直绕异步环读内存', '不敲门铃就不读', '省电、省内存带宽'),
        ('完成', '一个 USBINT 位，软件扫 qTD', '事件环按顺序写 Transfer Event，软件从 ERDP 读', '不用扫描；可多个 interrupter / MSI-X'),
        ('设备管理', '软件发 SET_ADDRESS、自己记设备状态', '命令环：Enable Slot、Address Device（控制器分配地址）', '设备状态在控制器里，便于电源管理、虚拟化'),
        ('速度 / 缓冲', '只有高速；qTD 最多 5 页（20 KB）', '低 / 全 / 高 / 超速；TRB 可链接任意长，64 位', '一个驱动、一套结构；大数据量、UAS 的 Streams')]
    x = 20
    for n, wd in cols:
        s.rect(x, ty, wd, 30, BLUE_L if n == 'EHCI' else (GREEN_L if n == 'xHCI' else '#f3f3f3'), '#bbb', rx=0, sw=1)
        s.text(x + 10, ty + 20, n, 13.5, BLUE if n == 'EHCI' else (GREEN if n == 'xHCI' else INK), weight='600')
        x += wd
    yy = ty + 30
    for r in rows:
        x = 20
        for (n, wd), v in zip(cols, r):
            s.rect(x, yy, wd, 30, '#ffffff', '#ddd', rx=0, sw=1)
            s.text(x + 10, yy + 20, v, 12.5, INK, weight='600' if n == '方面' else None)
            x += wd
        yy += 30
    s.lines(30, yy + 30, ['EHCI 部分按 EHCI 1.0 规范和 tiny210 分支的 ehci-hcd.c 画；xHCI 部分按 xHCI 1.2 规范和 Linux xhci-hcd 的做法画，本内核没有 xHCI 驱动。'],
            12.5, fill=GREY)
    s.h = int(yy + 60)
    return s.render()


def hc_compare_figure(FR=None, fig_title=None, foot=None):
    FR = FR or HC_FR
    W = 2000
    N = len(FR)
    DX0, DP = 640, 44
    AX, AW = 20, 500
    M1X, M1W = 560, 440
    M2X, M2W = 1040, 370
    CX, CW = 1450, 530
    TOP = 240
    s = Svg(W, 10)
    groups = []
    Hmax = 0
    for i, fr in enumerate(FR):
        o = Svg(W, 10)
        o.rect(DX0 + i * DP, 52, 36, 14, YEL, YEL, rx=7, sw=1)
        o.text(40, 108, fr['t'], 20, INK, weight='600')
        o.text(40, 136, fr['d'][0], 14, GREY)
        o.text(40, 160, fr['d'][1], 14, GREY)
        if fr['hc'] in ('cmp', 'map', 'mapx'):
            Hmax = max(Hmax, cmp_body(o, W, TOP) if fr['hc'] == 'cmp' else map_body(o, W, TOP, 'ehci' if fr['hc'] == 'map' else 'xhci'))
            s.markers |= o.markers
            groups.append(step_group(i, N, o.o))
            continue
        hc = HC[fr['hc']]
        o.text(W - 40, 108, hc['name'], 15, BLUE, anchor='end', weight='600')
        box = {}
        # registers
        o.rect(AX, TOP, AW, 10, 'none', 'none')
        y = TOP + 38
        for name, grp in hc['regs']:
            box['R:' + name] = (AX + 14, y, AW - 28, 46, 0)
            y += 50
        # memory: real structures, drawn aside and inserted after the column frames
        stage = [f2 for f2 in FR if f2['hc'] == fr['hc']].index(fr) + 1
        keep, o.o = o.o, []
        mc = MemCol(o, box, fr.get('chg', []), M1X + 12, M2X + M2W - M1X - 24, TOP + 40)
        MEM_DRAW[fr['hc']](mc, stage)
        mem_body, o.o = o.o, keep
        ym = {'M1': mc.y, 'M2': mc.y}
        # contexts
        yc = TOP + 40
        ctxl = hc.get('ctx', HC_CTX_STD)
        for cid, title, c in ctxl:
            box['C:' + cid] = (CX + 12, yc, CW - 24, 86, 2)
            yc += 96
        BOT = max(y, ym['M1'], ym['M2'], yc) + 10
        # frames
        o.rect(AX, TOP, AW, BOT - TOP, '#fafafa', '#444', rx=10, sw=2)
        o.text(AX + 16, TOP + 26, f'{hc["name"]} 寄存器', 18, INK, weight='600')
        o.rect(M1X, TOP, M2X + M2W - M1X, BOT - TOP, ORANGE_L, ORANGE, rx=10, sw=2)
        o.text(M1X + 16, TOP + 26, '内存', 18, ORANGE, weight='600')
        o.text(M1X + 70, TOP + 26, '紫 = 只有 CPU 读写的软件队列 · 蓝 = 主控按规范格式 DMA 读写 · 绿 = 数据缓冲；粗框 = 本步改了', 13, GREY)
        o.o += mem_body
        o.rect(CX, TOP, CW, BOT - TOP, '#fffdf5', YEL, rx=10, sw=2)
        o.text(CX + 16, TOP + 26, '执行者：谁在跑', 18, YEL, weight='600')
        regs = {}
        for f2 in FR:                          # cumulative register state within one controller
            if f2['hc'] != fr['hc']:
                continue
            regs.update(f2.get('regs', {}))
            if f2 is fr:
                break
        hot = fr.get('hot', {})
        WHO2 = {'hw': ('硬件自己改', BLUE), 'irq': ('CPU 硬中断', RED), 'cls': ('类驱动提交时', GREEN), 'per': ('pid 8', ORANGE),
                'usr': ('dhcp 进程', GREEN), 'enum': ('ehci-enum', GREY), 'kwq': ('usbkbd_wq', PURP)}
        for name, grp in hc['regs']:
            x, yy, w, h, _ = box['R:' + name]
            v, dec = regs.get(name, ('—', ''))
            lit = name in hot
            c = WHO2[hot[name]][1] if lit else '#ccc'
            o.rect(x, yy, w, h, '#ffffff', c, rx=5, sw=3 if lit else 1)
            o.text(x + 10, yy + 19, name, 12.5, GREY, weight='600', mono=True)
            o.text(x + 10, yy + 37, grp, 10.5, '#999')
            o.text(x + 170, yy + 19, v, 13.5, INK, weight='600' if lit else None, mono=True)
            o.text(x + 170, yy + 37, dec, 11, INK if lit else GREY)
            if lit:
                o.text(x + w - 10, yy + 37, '← ' + WHO2[hot[name]][0], 10.5, c, anchor='end', weight='600')
        ctx = fr.get('ctx', {})
        for cid, title, c in ctxl:
            x, yy, w, h, _ = box['C:' + cid]
            txt, lit = ctx.get(cid, ('', 0))
            o.rect(x, yy, w, h, {BLUE: BLUE_L, RED: RED_L, PURP: PURP_L, GREEN: GREEN_L, GREY: GREY_L, ORANGE: ORANGE_L}[c] if lit else '#ffffff',
                   c, rx=8, sw=3 if lit else 1.2)
            o.text(x + 12, yy + 22, title + (f'：{hc["irq"]}' if cid == 'irq' and 'ctx' not in hc else ''), 13.5, c, weight='600')
            if not txt:
                txt = {'hw': '照着内存里的表跑', 'irq': '空闲', 'bh': '空闲', 'cls': '空闲', 'cpu': '跑别的进程'}.get(cid, '空闲')
            o.lines(x + 12, yy + 46, wrap(txt, 38)[:2], 12, gap=18, fill=INK if lit else GREY)
        # wire band
        WY = BOT + 16
        lanes = hc['lanes']
        BH = 52 + 148 * max(2, len(lanes))
        o.rect(20, WY, W - 40, BH, '#f7faff', BLUE, rx=10, sw=2)
        o.text(36, WY + 22, 'USB 线：包按收发次序编 P1、P2 …（→ 主机发往设备，← 设备回给主机；橙字 = 由谁发出 / 结果落到哪里）', 15, BLUE, weight='600')
        lanes = hc['lanes']
        lane_y = {}
        for li, (lk, title, sub, c) in enumerate(lanes):
            ly = WY + 52 + li * 148
            lane_y[lk] = ly
            o.rect(30, ly, 360, 124, '#fff7ec' if c == ORANGE else '#faf5fd', c, rx=8, sw=2)
            o.text(46, ly + 20, title, 14, c, weight='600')
            o.text(46, ly + 37, sub, 11, BLUE)
            for dy in (0, 5):
                o.add(f'<line x1="30" y1="{ly + 132 + dy}" x2="{W - 30}" y2="{ly + 132 + dy}" stroke="#9bb8e0" stroke-width="2"/>')
        if len(lanes) == 1:
            o.text(46, WY + 230, hc.get('nolane2', ''), 13, GREY)
        pk = fr.get('pk', [])
        seq = fr.get('seq') or ([f'a{k}' for k in range(len(fr.get('arrows', [])))] + [f'p{k}' for k in range(len(pk))])
        sp = {t: n for n, t in enumerate(seq)}
        n = max(len(pk), 1)
        CWD = min(190, (W - 30 - 404) / n)
        for idx, (lane, d, pid, fields, reg, who) in enumerate(pk):
            keep, o.o = o.o, []
            x = 404 + idx * CWD
            yy = lane_y[lane]
            box[f'P:{idx}'] = (x, yy, CWD - 8, 124, 9)
            c = GREEN if d == 'u' else (PURP if pid in ('SSPLIT', 'CSPLIT') else BLUE)
            o.rect(x, yy, CWD - 8, 124, '#ffffff', c, rx=6, sw=1.8)
            sbadge(o, x + 20, yy + 16, f'P{idx + 1}', c)
            o.text(x + 40, yy + 21, ('→ ' if d == 'd' else '← ') + pid, 13, c, weight='600', mono=True)
            if who:
                o.text(x + 8, yy + 38, f'发送方：{who}', 10.5, GREY)
            o.lines(x + 8, yy + 55, wrap(fields, (CWD - 18) / 12)[:3], 11, gap=14, fill=INK, mono=True)
            o.lines(x + 8, yy + 101, wrap(reg, (CWD - 18) / 12.5)[:2], 11, gap=14, fill=ORANGE)
            o.add(f'<line x1="{x + 4}" y1="{yy + 127}" x2="{x + CWD - 12}" y2="{yy + 127}" stroke="{c}" stroke-width="5"/>')
            body, o.o = o.o, keep
            o.add(seq_group(sp.get(f'p{idx}', idx), body))
        if not pk:
            o.text(414, WY + 110, '（这一步线上没有包）', 15, GREY)
        DY = WY + BH + 12
        KBX = W - 20 - 820
        o.rect(KBX, DY, 820, 70, '#f1faf2', GREEN, rx=10, sw=2)
        o.text(KBX + 16, DY + 24, hc.get('dev', '键盘（USB 1.1 低速）'), 15, GREEN, weight='600')
        o.text(KBX + 16, DY + 50, fr.get('kbd', 'EP1 IN：等主机来问'), 13, INK)
        Hmax = max(Hmax, DY + 90)
        # arrows
        lg = [40, 196]

        def edge(b, side):
            x, yy, w, h, _ = b
            return (x + w, yy + h / 2) if side == 'r' else (x, yy + h / 2)

        for k, (a, b, c, label) in enumerate(fr.get('arrows', [])):
            A, B = box[a], box[b]
            off = (k % 4) * 6
            wire = a.startswith('P:') or b.startswith('P:')
            if wire:
                P, Q = (A, B) if a.startswith('P:') else (B, A)
                px = P[0] + P[2] / 2
                hy = WY + 38 + off
                if Q[4] == 0:
                    gx = AX + 8 - off
                    qy = Q[1] + Q[3] / 2
                    pts = [(Q[0], qy), (gx, qy), (gx, hy), (px, hy), (px, P[1])]
                else:
                    gx = Q[0] - 10 - off
                    qy = Q[1] + Q[3] / 2
                    pts = [(Q[0], qy), (gx, qy), (gx, hy), (px, hy), (px, P[1])]
                if not b.startswith('P:'):
                    pts = pts[::-1]
            else:
                ay, by = A[1] + A[3] / 2, B[1] + B[3] / 2
                ca, cb = A[4], B[4]
                if ca == cb:
                    gx = A[0] + A[2] + 10 + off
                    pts = [(A[0] + A[2], ay), (gx, ay), (gx, by), (B[0] + B[2], by)]
                elif abs(ca - cb) == 1:
                    if ca < cb:
                        gx = B[0] - 14 - off
                        pts = [(A[0] + A[2], ay), (gx, ay), (gx, by), (B[0], by)]
                    else:
                        gx = A[0] - 14 - off
                        pts = [(A[0], ay), (gx, ay), (gx, by), (B[0] + B[2], by)]
                else:
                    ty = TOP - 10 - off
                    if ca < cb:
                        pts = [(A[0] + A[2], ay), (A[0] + A[2] + 12 + off, ay), (A[0] + A[2] + 12 + off, ty),
                               (B[0] - 14 - off, ty), (B[0] - 14 - off, by), (B[0], by)]
                    else:
                        pts = [(A[0], ay), (A[0] - 14 - off, ay), (A[0] - 14 - off, ty),
                               (B[0] + B[2] + 12 + off, ty), (B[0] + B[2] + 12 + off, by), (B[0] + B[2], by)]
            keep, o.o = o.o, []
            o.path(pts, BLUE if wire else c, sw=3 if wire else 2.6, dash='9 4' if wire else None)
            bx, byy = pts[-1]
            nx, ny = pts[-2]
            L = max(abs(nx - bx) + abs(ny - byy), 1)
            t = min(30, L / 2) / L
            badge(o, bx + (nx - bx) * t, byy + (ny - byy) * t, k + 1, BLUE if wire else c)
            legend_item(o, lg, W, lambda x, y, k=k, cc=(BLUE if wire else c): badge(o, x, y, k + 1, cc), label,
                        BLUE if wire else c)
            body, o.o = o.o, keep
            o.add(seq_group(sp.get(f'a{k}', k), body))
        s.markers |= o.markers
        groups.append(step_group(i, N, o.o))
    H = Hmax + 60
    s.h = H
    s.text(20, 30, fig_title or 'USB 键盘中断传输：OHCI / EHCI / xHCI 把轮询交给硬件，DWC2 要 CPU 每一相都参与（同一只低速键盘、同一种按键）', 21, INK, weight='600')
    for i in range(N):
        s.rect(DX0 + i * DP, 52, 36, 14, '#e5e5e5', '#bbb', rx=7, sw=1)
    s.rect(20, 76, W - 40, 152, '#fffdf5', YEL, rx=8, sw=1.6)
    s.add(f'<line x1="40" y1="172" x2="{W - 40}" y2="172" stroke="#e6d9a8" stroke-width="1"/>')
    s.lines(30, H - 34, [(foot or 'OHCI / EHCI / xHCI 部分按规范和 Linux 驱动（ohci-hcd、ehci-hcd、xhci-hcd、usbhid）的做法画，本内核没有这些控制器；DWC2 部分来自本内核 dwc2.c。')
                         + '圆圈 = 先后，蓝虚线 = 和线上的包相连，P1、P2 … = 线上收发次序；再点一次当前圆点可重播。'], 12.5, gap=19, fill=GREY)
    s.o = s.o + groups + stepper_controls(W, N, dot_dx=DX0 - W / 2 + N * DP / 2)
    return s.render(SEQ_CSS)


def cmp_body(o, W, TOP):
    """comparison frame: a table and a 0-40 ms timeline per controller"""
    cols = [('', 360), ('OHCI', 380), ('EHCI', 380), ('xHCI', 380), ('DWC2（本内核）', 460)]
    x0, y = 20, TOP
    xs = [x0]
    for _, w in cols:
        xs.append(xs[-1] + w)
    RHh = 44
    for j, (name, w) in enumerate(cols):
        o.rect(xs[j], y, w, 34, '#eef3fb' if j < 4 else RED_L, '#9bb8e0' if j < 4 else RED, rx=0, sw=1)
        o.text(xs[j] + 12, y + 23, name, 15, BLUE if j < 4 else RED, weight='600')
    y += 34
    for r, row in enumerate(CMP_ROWS):
        for j, cell in enumerate(row):
            w = cols[j][1]
            o.rect(xs[j], y, w, RHh, '#ffffff' if r % 2 else '#fafafa', '#ddd', rx=0, sw=1)
            o.lines(xs[j] + 12, y + 18, wrap(cell, (w - 24) / 13.5)[:2], 12.5, gap=17,
                    fill=(INK if j else GREY) if j < 4 else RED)
        y += RHh
    # timeline
    y += 30
    o.text(20, y, '0–40 ms 时间线：上行 = 线上每次轮询（灰 = NAK，绿 = DATA），下行 = CPU 被打扰（红 = IRQ，橙 = 定时器 / pid 8，紫 = BH / system_wq，绿 = 类驱动）；l 在 21 ms 按下',
           15, INK, weight='600')
    y += 20
    TX, TW = 240, W - 300
    sc = TW / 40.0
    for ms in range(0, 41, 5):
        xx = TX + ms * sc
        o.add(f'<line x1="{xx}" y1="{y}" x2="{xx}" y2="{y + 4 * 92 + 10}" stroke="#eee" stroke-width="1"/>')
        o.text(xx, y + 4 * 92 + 28, f'{ms} ms', 12, GREY, anchor='middle')
    kx = TX + 21 * sc
    o.add(f'<line x1="{kx}" y1="{y}" x2="{kx}" y2="{y + 4 * 92 + 10}" stroke="{GREEN}" stroke-width="2" stroke-dasharray="6 4"/>')
    o.text(kx + 6, y + 12, '按下 l', 12, GREEN, weight='600')
    rows = [('OHCI', [0, 8, 16, 24, 32, 40], 24, []),
            ('EHCI', [0, 8, 16, 24, 32, 40], 24, []),
            ('xHCI', [0, 8, 16, 24, 32, 40], 24, []),
            ('DWC2（本内核）', [0, 10, 20, 30, 30.6, 40.6], 30, 'dwc2')]
    for r, (name, polls, data_at, kind) in enumerate(rows):
        yy = y + 10 + r * 92
        o.rect(20, yy, W - 40, 84, '#ffffff', RED if kind else '#ccc', rx=6, sw=1.4 if kind else 1)
        o.text(32, yy + 30, name, 15, RED if kind else BLUE, weight='600')
        o.text(32, yy + 52, '线上', 11, GREY)
        o.text(32, yy + 72, 'CPU', 11, GREY)
        o.add(f'<line x1="{TX}" y1="{yy + 46}" x2="{TX + TW}" y2="{yy + 46}" stroke="#ddd" stroke-width="1"/>')
        o.add(f'<line x1="{TX}" y1="{yy + 70}" x2="{TX + TW}" y2="{yy + 70}" stroke="#ddd" stroke-width="1"/>')
        for t in polls:
            if t > 40:
                continue
            xx = TX + t * sc
            data = abs(t - data_at) < 0.01
            o.rect(xx - 5, yy + 34, 10, 14, GREEN if data else '#bbb', GREEN if data else '#999', rx=2, sw=1)
            if kind:      # DWC2: every poll costs CPU work; the resubmit after data needs no timer
                if t == int(t):
                    o.add(f'<rect x="{xx - 7}" y="{yy + 62}" width="4" height="14" fill="{ORANGE}"/>')
                o.add(f'<rect x="{xx - 1}" y="{yy + 62}" width="3" height="14" fill="{RED}"/>')
                o.add(f'<rect x="{xx + 4}" y="{yy + 62}" width="3" height="14" fill="{RED}"/>')
                o.add(f'<rect x="{xx + 9}" y="{yy + 62}" width="5" height="14" fill="{PURP}"/>')
                if data:
                    o.add(f'<rect x="{xx + 15}" y="{yy + 62}" width="5" height="14" fill="{GREEN}"/>')
            elif data:
                o.add(f'<rect x="{xx - 2}" y="{yy + 62}" width="4" height="14" fill="{RED}"/>')
                o.add(f'<rect x="{xx + 4}" y="{yy + 62}" width="6" height="14" fill="{PURP}"/>')
                o.add(f'<rect x="{xx + 12}" y="{yy + 62}" width="5" height="14" fill="{GREEN}"/>')
        summary = ('空闲时 CPU 一次都不被打扰；只有带数据的那一问（24 ms）来 1 次 IRQ + BH' if not kind else
                   '每一问都要：定时器 + pid 8 布防、2 次 IRQ 9、1 次 system_wq；数据在 30 ms 到，之后 usbkbd 立刻重提交再问一次')
        o.text(TX + TW, yy + 20, summary, 12, RED if kind else GREY, anchor='end')
    return y + 4 * 92 + 60

BOOK_FIG = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'xv6-book', 'figure')
# (source SVG, step to show or None for a static figure, PDF written into xv6-book/figure)
BOOK_PDFS = [
    (os.path.join(IMG, '..', '..', 'images', 'locking-review.svg'), None, 'locking-review.pdf'),
    (os.path.join(IMG, 'dwc2-hotplug-channels.svg'), None, 'dwc2-hotplug-channels.pdf'),
    (os.path.join(IMG, 'usb-hc-compare-queues.svg'), 6, 'usb-hc-compare-ehci3.pdf'),
    (os.path.join(IMG, 'usb-hc-compare-queues.svg'), 14, 'usb-hc-compare-dwc2.pdf'),
    (os.path.join(IMG, 'usb-urb-ehci-vs-dwc2.svg'), None, 'usb-urb-ehci-vs-dwc2.pdf'),
    (os.path.join(IMG, 'usb-ehci-vs-xhci-design.svg'), None, 'usb-ehci-vs-xhci-design.pdf'),
    (os.path.join(IMG, 'tiny210-mt7601u-usbkbd-queues.svg'), 3, 'tiny210-mt7601u-usbkbd-k4.pdf'),
]


def book_pdfs():
    """--book: one frame of each stepper (controls and script removed) and the static figures, as PDF for the LaTeX book"""
    import re
    import subprocess
    import tempfile
    os.makedirs(BOOK_FIG, exist_ok=True)
    for src, step, pdf in BOOK_PDFS:
        svg = open(src, encoding='utf-8').read()
        if step is not None:
            svg = re.sub(r'<g class="stp" data-i="(\d+)" display="(?:inline|none)">',
                         lambda m: f'<g class="stp" data-i="{m.group(1)}" display="{"inline" if int(m.group(1)) == step else "none"}">', svg)
            svg = re.sub(r'<rect class="st-dot"[^>]*/>', '', svg)
            svg = re.sub(r'<g id="st-(?:home|prev|next)".*?</g>', '', svg)
            svg = re.sub(r'<text[^>]*>浏览器里直接打开本 SVG[^<]*</text>', '', svg)
            svg = re.sub(r'<text[^>]*>第 \d+ / \d+ 步</text>', '', svg)
            svg = re.sub(r'<script.*?</script>', '', svg, flags=re.S)
        with tempfile.NamedTemporaryFile('w', suffix='.svg', delete=False, encoding='utf-8') as t:
            t.write(svg)
        subprocess.run(['rsvg-convert', '-f', 'pdf', t.name, '-o', os.path.join(BOOK_FIG, pdf)], check=True)
        os.unlink(t.name)
        print('wrote xv6-book/figure/' + pdf)


def main():
    if '--book' in sys.argv:
        book_pdfs()
        return
    os.makedirs(IMG, exist_ok=True)
    with open(os.path.join(IMG, 'dwc2-hotplug-channels.svg'), 'w', encoding='utf-8') as f:
        f.write(static_figure())
    with open(os.path.join(IMG, 'dwc2-hotplug-channels-anim.svg'), 'w', encoding='utf-8') as f:
        f.write(anim_figure())
    with open(os.path.join(IMG, 'dwc2-kbd-intr-anim.svg'), 'w', encoding='utf-8') as f:
        f.write(kbd_anim_figure())
    with open(os.path.join(IMG, 'dwc2-ch6-kbd-mouse-timeline.svg'), 'w', encoding='utf-8') as f:
        f.write(timeline_figure())
    with open(os.path.join(IMG, 'usbkbd-comm-steps-queues.svg'), 'w', encoding='utf-8') as f:
        f.write(comm_queue_figure())
    with open(os.path.join(IMG, 'usb-hc-compare-queues.svg'), 'w', encoding='utf-8') as f:
        f.write(hc_compare_figure())
    with open(os.path.join(IMG, 'usb-ehci-vs-xhci-design.svg'), 'w', encoding='utf-8') as f:
        f.write(ehci_xhci_figure())
    with open(os.path.join(IMG, 'usb-urb-ehci-vs-dwc2.svg'), 'w', encoding='utf-8') as f:
        f.write(urb_compare_figure())
    with open(os.path.join(IMG, 'tiny210-mt7601u-usbkbd-queues.svg'), 'w', encoding='utf-8') as f:
        f.write(hc_compare_figure(MK_FR, 'tiny210 一个 EHCI 同时带 USB 键盘和 MT7601U：周期帧表 + 异步环，共用 IRQ 55，各自的 kworker',
                                  '按 tiny210 分支的 ehci-hcd.c、usbkbd.c、mt7601u.c 画，本分支没有这些代码；键盘接 Hub 口 2、地址 3 是举例。'))
    with open(os.path.join(IMG, 'tiny210-mt7601u-queues.svg'), 'w', encoding='utf-8') as f:
        f.write(hc_compare_figure(MT_FR, 'tiny210 MT7601U 无线网卡的收发：EHCI 异步环上的 QH / qTD → IRQ 55 → NAPI → 协议栈',
                                  '按 tiny210 分支的 ehci-hcd.c、mt7601u.c、net.c 画，本分支没有这些代码。'))
    print('wrote dwc2-hotplug-channels.svg, dwc2-hotplug-channels-anim.svg, dwc2-kbd-intr-anim.svg, dwc2-ch6-kbd-mouse-timeline.svg, usbkbd-comm-steps-queues.svg')


if __name__ == '__main__':
    main()
