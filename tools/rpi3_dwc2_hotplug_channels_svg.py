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
    W, H = 2960, 1560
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
    thread_column(s, rows_y, RH, MX, MW)
    return s.render()

# --------------------------------------------------------------------------- click-to-step player
STEP_JS = r"""
(function(){
  var g=[].slice.call(document.querySelectorAll('g.stp')), i=0;
  function show(n){
    i=Math.max(0,Math.min(g.length-1,n));
    g.forEach(function(e,k){e.setAttribute('display',k===i?'inline':'none');});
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


def step_group(i, n, body):
    """one step's overlay; only step 0 is visible without script (e.g. inside a Markdown <img>)"""
    return (f'<g class="stp" data-i="{i}" display="{"inline" if i == 0 else "none"}">\n'
            + '\n'.join(body) + f'\n<text x="350" y="62" font-size="15" font-weight="600" fill="{YEL}">第 {i + 1} / {n} 步</text>\n</g>')


def stepper_controls(W, n):
    """buttons (reset / prev / next), clickable step dots, keyboard ← → / space, and the script"""
    out = []
    for i in range(n):
        out.append(f'<rect class="st-dot" data-i="{i}" x="{W / 2 - n * 22 + i * 44}" y="48" width="36" height="22" '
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


# --------------------------------------------------------------------------- thread column (static)
TX, TW = 2390, 550


def thread_column(s, rows_y, RH, MX, MW):
    """kernel threads to the right of the memory column: who takes each queue's work items"""
    top, bot = 100, 1510
    s.rect(TX, top, TW, bot - top, '#fffdf5', YEL, rx=10, sw=2)
    s.text(TX + 18, top + 32, '内核线程：谁把内存里的工单拿去执行', 19, YEL, weight='600')
    s.lines(TX + 18, top + 56, ['队列 = struct workqueue{lock, head, tail}；工单 = work_struct',
                                'kworker（workqueue.c:17）：for(;;){ 队空就 sleep(wq)；取队头；',
                                '  work->func(work) }；queue_work = 挂队尾 + wakeup(wq)'], 13, gap=18, fill=GREY)

    def chip(x, y, t, c, w=None):
        w = w or int(sum(_w(ch) for ch in t) * 12.5) + 18
        s.rect(x, y, w, 26, '#ffffff', c, rx=13, sw=1.4)
        s.text(x + w / 2, y + 18, t, 12, c, anchor='middle', mono=True)
        return x + w + 8

    def worker(x, y, label, c, r=26):
        s.add(f'<ellipse cx="{x}" cy="{y}" rx="{r + 18}" ry="{r}" fill="#ffffff" stroke="{c}" '
              f'stroke-width="1.6" stroke-dasharray="5 3"/>')
        s.text(x, y - 3, label, 12, c, weight='600', anchor='middle')
        s.text(x, y + 14, 'sleep(wq)', 11, GREY, anchor='middle', mono=True)

    def letter(x, y, t, c):
        s.add(f'<circle cx="{x}" cy="{y}" r="12" fill="{c}"/>')
        s.text(x, y + 5, t, 14, '#ffffff', weight='600', anchor='middle')

    boxes = {}
    # tick + delayed_head
    y = 204
    s.rect(TX + 14, y, TW - 28, 74, GREEN_L, GREEN, rx=8, sw=1.6)
    s.text(TX + 28, y + 26, '时钟 tick：cpu0 每 10 ms 调 workqueue_timer_tick()', 15, GREEN, weight='600')
    s.text(TX + 28, y + 52, 'work_jiffies++；到期的 delayed_work 摘下 → queue_work(target)', 13, INK)
    letter(TX + TW - 34, y + 22, 'a', GREEN)
    y = 290
    s.rect(TX + 14, y, TW - 28, 136, ORANGE_L, ORANGE, rx=8, sw=1.6)
    s.text(TX + 28, y + 26, '定时链表 delayed_head（按 expires 排序，不是线程）', 15, ORANGE, weight='600')
    s.lines(TX + 28, y + 52, [('dwc2_hub_retry_work → dwc2_hub_wq，+26 tick', INK),
                              ('interrupt_rx[0].retry_work → dwc2_periodic_wq，+1 tick', INK),
                              ('interrupt_rx[1].retry_work → dwc2_periodic_wq（鼠标）', INK),
                              ('谁挂上去：mod_delayed_work()（NAK 后、看门狗）', GREY)], 13, gap=22)
    boxes['dly'] = y
    s.path([(TX + 60, 278), (TX + 60, 290)], GREEN, sw=2)

    def wq(y, h, name, n, c, light, items, func, workers):
        s.rect(TX + 14, y, TW - 28, h, light, c, rx=8, sw=1.8)
        s.text(TX + 28, y + 26, name, 16, c, weight='600', mono=True)
        s.text(TX + TW - 54, y + 26, f'{n} 个 kworker', 13, c, anchor='end')
        s.text(TX + 28, y + 56, '队列：head →', 13, GREY)
        x = TX + 116
        for it in items:
            x = chip(x, y + 38, it, c)
        s.lines(TX + 28, y + 88, func, 13, gap=20)
        for i, (wx, lab) in enumerate(workers):
            worker(wx, y + h - 34, lab, c)
        return y

    boxes['hub'] = wq(436, 196, 'dwc2_hub_wq', 1, RED, RED_L,
                      ['hub_interrupt_rx.work', 'hub_event_work'],
                      ['urb_work：读 HCINT7 → giveback（插拔 ②–③）',
                       'event_worker：ch0 GET_STATUS → 整树重建',
                       'retry_worker：NAK 后到期，重新布防 ch7'],
                      [(TX + 270, 'kworker')])
    boxes['per'] = wq(644, 150, 'dwc2_periodic_wq', 1, ORANGE, ORANGE_L,
                      ['interrupt_rx[0].retry_work'],
                      ['dwc2_interrupt_retry_work：pending=1',
                       '  → 轮转 schedule_locked → 布防 ch6（SSPLIT）'],
                      [(TX + TW - 80, 'kworker')])
    boxes['sys'] = wq(806, 200, 'system_wq', 4, PURP, PURP_L,
                      ['interrupt_rx[0].work'],
                      ['dwc2_interrupt_urb_work → rx_complete：',
                       '  数据 → usb_hcd_giveback_urb → URB 回调',
                       '  NAK → 放开 ch6，retry_work 挂 delayed_head'],
                      [(TX + 70 + i * 120, f'#{i}') for i in range(4)])
    # hand-drawn last box: usbkbd_wq
    boxes['kbd'] = wq(1018, 130, 'usbkbd_wq · usbmouse_wq', '各 1', GREEN, GREEN_L,
                      ['kbd->rx_work'],
                      ['usbkbd_rx_work：报告差分 → consoleintr / evdev',
                       '  → usb_submit_urb：同一个 URB 再进 interrupt_rx[0]'],
                      [])
    letter(TX + TW - 34, 644 + 22, 'b', ORANGE)
    letter(TX + TW - 34, 806 + 22, 'f', PURP)
    letter(TX + TW - 34, 806 + 100, 'g', PURP)
    letter(TX + TW - 34, 1018 + 22, 'h', GREEN)
    # keyboard data flow, real board (split through the LAN7515 TT)
    y = 1160
    s.rect(TX + 14, y, TW - 28, 340, '#ffffff', PURP, rx=8, sw=1.6)
    s.text(TX + 28, y + 26, '键盘按一次键（ch6，经 TT split）', 15, PURP, weight='600')
    s.lines(TX + 28, y + 52, [
        'a tick 到期 → [0].retry_work 进 dwc2_periodic_wq',
        'b periodic kworker：选中 [0]，写 ch6 发 SSPLIT',
        'c TT 回 ACK（HCINT6=0x22）→ IRQ 9',
        'd IRQ 快速路径：忙等 2 微帧 → 改发 CSPLIT（不排工单）',
        'e CSPLIT 带回 8 字节（0x23）→ IRQ 9 → schedule_work',
        'f system_wq：读 HCTSIZ6 剩 0 → 8 字节，dc ivac，放开 ch6',
        'g URB 回调：usb_hcd_giveback_urb 持 urb->lock 置',
        '  SUBMITTED→IDLE、status、actual、completing=1，放锁调',
        '  urb->complete = usbkbd_irq_complete（system_wq 线程里）',
        '  → queue_work(usbkbd_wq)；回来 completing=0、wakeup(urb)',
        'h usbkbd_rx_work：E 键 → consoleintr / evdev → 重提交',
        '没按键：CSPLIT 回 NAK（0x12）→ f 里挂 retry_work → 回 a'], 13, gap=20)

    # arrows: memory rows -> the queue that owns their work items
    r6 = rows_y[6] + RH / 2 - 3
    r7 = rows_y[7] + RH / 2 - 3
    x0 = MX + MW - 12
    s.path([(x0, r7 + 6), (TX - 70, r7 + 6), (TX - 70, boxes['hub'] + 100), (TX + 12, boxes['hub'] + 100)],
           RED, sw=2)
    s.path([(x0, r6 - 8), (TX - 52, r6 - 8), (TX - 52, boxes['dly'] + 80), (TX + 12, boxes['dly'] + 80)],
           ORANGE, sw=2, dash='6 4')
    s.path([(x0, r6), (TX - 34, r6), (TX - 34, boxes['sys'] + 100), (TX + 12, boxes['sys'] + 100)], PURP, sw=2)
    s.path([(x0, r6 + 8), (TX - 16, r6 + 8), (TX - 16, boxes['kbd'] + 70), (TX + 12, boxes['kbd'] + 70)],
           GREEN, sw=2, dash='6 4')
    # delayed_head expiry -> periodic queue / hub queue
    s.path([(TX + TW - 20, boxes['dly'] + 120), (TX + TW - 8, boxes['dly'] + 120), (TX + TW - 8, boxes['per'] + 50),
            (TX + TW - 16, boxes['per'] + 50)], ORANGE, sw=1.8)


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
    k(t='3 TT 回 ACK：SSPLIT 被接受，通道停下 → IRQ 9',
      d=['LAN7515 的事务翻译器（TT）收下请求，回 ACK。通道置 HCINT6 = ACK | CHHLTD = 0x22，经 HAINT bit 6、',
         'GINTSTS.HCHINT 送到 IRQ 9。键盘还没被问到：TT 要在之后的全速帧里替主机去发 IN。'],
      regs=dict(ARMED_SS, HCCHAR6=0x010c8808, HCINT6=0x22), g=dict(HAINTMSK=0xc0, HAINT=0x40, HFNUM='n+1'),
      th=dict(dly=dict(q=DLY_NO0), irq=dict(w='GINTSTS.HCHINT → dwc2_irq 进来', hot=1)),
      mem=dict(sch=SCH_BUSY, r0=['pending=0  inflight=1  complete_split=0', 'last_issue_frame = n', '']),
      bus=['高速：SSPLIT IN → TT 回 ACK', 'TT 记下请求，稍后在全速线上代办'], seg='hs',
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


def kbd_anim_figure():
    W, H = 1900, 1150
    N = len(KSTEPS)
    s = Svg(W, H)
    s.text(20, 30, 'USB 键盘中断传输逐步动画（3B+ 真机，罗技接收器经 LAN7515 TT）：ch6 寄存器 → 内存队列 → 内核线程',
           22, INK, weight='600')
    for i in range(N):
        s.rect(W / 2 - N * 22 + i * 44, 52, 36, 14, '#e5e5e5', '#bbb', rx=7, sw=1)
    s.rect(20, 76, W - 40, 96, '#fffdf5', YEL, rx=8, sw=1.6)
    AX, AW = 20, 540
    BX, BW = 600, 500
    CX, CW = 1140, 740
    TOP, BOT = 190, 1000
    s.rect(AX, TOP, AW, BOT - TOP, '#fafafa', '#444', rx=10, sw=2)
    s.text(AX + 16, TOP + 26, 'DWC2：通道 6 的寄存器', 18, INK, weight='600')
    s.rect(BX, TOP, BW, BOT - TOP, ORANGE_L, ORANGE, rx=10, sw=2)
    s.text(BX + 16, TOP + 26, '内存：ch6 的队列与记录', 18, ORANGE, weight='600')
    s.rect(CX, TOP, CW, BOT - TOP, '#fffdf5', YEL, rx=10, sw=2)
    s.text(CX + 16, TOP + 26, '内核线程：谁在处理这些队列', 18, YEL, weight='600')
    G = ['HAINTMSK', 'HAINT', 'HFNUM']
    for i, gname in enumerate(G):
        s.rect(AX + 14 + i * 174, TOP + 40, 164, 54, '#ffffff', '#bbb', rx=5, sw=1)
        s.text(AX + 24 + i * 174, TOP + 58, gname, 13, ORANGE, weight='600', mono=True)
    reg_y = {r: TOP + 106 + i * 66 for i, r in enumerate(KREGS)}
    for r, y in reg_y.items():
        s.rect(AX + 14, y, AW - 28, 58, '#ffffff', '#ccc', rx=5, sw=1)
        s.text(AX + 26, y + 24, r, 14, GREY, weight='600', mono=True)
    # bus sketch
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
    mem_y = {key: TOP + 44 + i * 124 for i, (key, _) in enumerate(KMEM)}
    for key, title in KMEM:
        y = mem_y[key]
        s.rect(BX + 12, y, BW - 24, 114, '#fbf6ee', '#ddd', rx=6, sw=1)
    th_y = {}
    y = TOP + 40
    for key, title, c, l, h in KTH:
        th_y[key] = (y, h)
        s.rect(CX + 12, y, CW - 24, h, '#ffffff', c, rx=8, sw=1.4)
        s.text(CX + 26, y + 26, title, 16, c, weight='600')
        y += h + 8
    s.lines(20, BOT + 30, [
        'QEMU 没有 TT：通道直接回 HCINT6 = 0x03（XFERCOMPL | CHHLTD），第 3–4 步不出现（qemu-usbkbd-trace2.log L202–212）。'
        '　TT 还没结果时 CSPLIT 回 NYET（0x42）：快速路径在同一帧内最多重发 3 次（dwc2.c:1094）。',
        '颜色：红 = 硬中断　橙 = 定时 / dwc2_periodic_wq　紫 = system_wq　绿 = usbkbd_wq / DMA　'
        '白底内存行 = 这一步改了它；粗框线程 = 这一步在干活；寄存器值带 * 的按代码推算。'], 13, gap=24, fill=GREY)
    base = s.o
    s.o = []

    def anchor(a):
        kind, key = a.split(':')
        if kind == 'T':
            y, h = th_y[key]
            return ('T', CX + 12, y + h / 2, y, h)
        if kind == 'M':
            return ('M', BX + 12, mem_y[key] + 57, BX + BW - 12)
        return ('R', AX + AW - 14, reg_y[key] + 29)

    def arrow(o, a, b, c):
        A, B = anchor(a), anchor(b)
        if A[0] == 'T' and B[0] == 'T':
            x = CX + CW - 40
            y0 = A[3] + A[4] if B[3] > A[3] else A[3]
            y1 = B[3] if B[3] > A[3] else B[3] + B[4]
            o.path([(x, y0), (x, y1)], c, sw=3)
        elif A[0] == 'T' and B[0] == 'M':
            o.path([(A[1], A[2]), (CX - 20, A[2]), (CX - 20, B[2]), (B[3] + 2, B[2])], c, sw=3)
        elif A[0] == 'M' and B[0] == 'R':
            o.path([(A[1], A[2]), (BX - 20, A[2]), (BX - 20, B[2]), (B[1] + 2, B[2])], c, sw=3)
        elif A[0] == 'R' and B[0] == 'M':
            o.path([(A[1], A[2]), (BX - 20, A[2]), (BX - 20, B[2]), (B[1] - 2, B[2])], c, sw=3)

    def overlay(i, st):
        o = Svg(W, H)
        o.rect(W / 2 - N * 22 + i * 44, 52, 36, 14, YEL, YEL, rx=7, sw=1)
        o.text(40, 108, st['t'], 20, INK, weight='600')
        o.text(40, 136, st['d'][0], 14, GREY)
        o.text(40, 160, st['d'][1], 14, GREY)
        o.text(W - 40, 108, st['src'], 12, ORANGE, anchor='end', mono=True)
        for gi, gname in enumerate(G):
            v = st['g'][gname]
            o.text(AX + 24 + gi * 174, TOP + 84, v if isinstance(v, str) else f'0x{v:02x}', 16, INK, mono=True)
        for r in KREGS:
            y = reg_y[r]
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
            hot = r in ('HCINT6',) and v not in (None, 0) or (r == 'HCSPLT6' and v == 0x8001c083)
            if v is None:
                o.text(AX + 160, y + 24, '—', 16, '#aaa', mono=True)
                continue
            o.text(AX + 160, y + 24, f'0x{v:08x}' if r != 'HCINT6' and r != 'HCINTMSK6' else f'0x{v:x}', 16,
                   RED if hot else INK, weight='600' if hot else None, mono=True)
            o.text(AX + 26, y + 46, dec, 12, GREY)
        # bus
        segc = {'hs': [0], 'fs': [1], 'both': [0, 1]}.get(st['seg'], [])
        for sgi in segc:
            x = AX + 170 + sgi * 176
            o.add(f'<line x1="{x}" y1="{BY + 67}" x2="{x + 36}" y2="{BY + 67}" stroke="{PURP}" stroke-width="7"/>')
        o.lines(AX + 30, BY + 130, st['bus'], 14, gap=24)
        # memory
        for key, title in KMEM:
            y = mem_y[key]
            ch = key in st['chg']
            o.rect(BX + 12, y, BW - 24, 114, '#ffffff' if ch else '#fbf6ee', ORANGE if ch else '#ddd', rx=6,
                   sw=2.4 if ch else 1)
            o.text(BX + 24, y + 22, title, 13, ORANGE if ch else GREY, weight='600')
            ln = st['mem'][key]
            o.lines(BX + 24, y + 48, [x for x in ln], 13, gap=22, fill=INK if ch else GREY)
        # threads
        for key, title, c, l, h in KTH:
            y, h = th_y[key]
            t = st['th'].get(key, {})
            hot = t.get('hot')
            if hot:
                o.rect(CX + 12, y, CW - 24, h, l, c, rx=8, sw=3.2)
                o.text(CX + 26, y + 26, title, 16, c, weight='600')
            if key in ('dly', 'per', 'sys', 'kbd'):
                o.text(CX + 26, y + 58, '队列 head →', 13, GREY)
                x = CX + 116
                for it in t.get('q', DLY_NO0 if key == 'dly' else []):
                    w = int(sum(_w(ch) for ch in it) * 12) + 18
                    o.rect(x, y + 40, w, 26, '#ffffff', c, rx=13, sw=1.4)
                    o.text(x + w / 2, y + 58, it, 12, c, anchor='middle', mono=True)
                    x += w + 8
                if key != 'dly':
                    nw = 4 if key == 'sys' else 1
                    for wi in range(nw):
                        wx = CX + CW - 70 - (nw - 1 - wi) * 86
                        run = t.get('run') and wi == nw - 1
                        o.add(f'<ellipse cx="{wx}" cy="{y + h - 30}" rx="38" ry="20" fill="{c if run else "#ffffff"}" '
                              f'stroke="{c}" stroke-width="1.6"{"" if run else " stroke-dasharray=\"5 3\""}/>')
                        o.text(wx, y + h - 26, (f'#{wi} ' if nw > 1 else '') + ('RUN' if run else 'SLEEP'), 11,
                               '#ffffff' if run else c, weight='600', anchor='middle')
            default = {'irq': '空闲', 'dly': 'cpu0 每 10 ms：work_jiffies++，扫到期项', 'per': 'SLEEPING  sleep(wq)',
                       'sys': 'SLEEPING  sleep(wq)', 'kbd': 'SLEEPING  sleep(wq)',
                       'out': '睡在 read() / poll() 上'}[key]
            wy = y + (h - 14 if key in ('per', 'sys', 'kbd') else 62 if key != 'dly' else 92)
            o.text(CX + 26, wy, t.get('w', default), 14, INK if hot else GREY, weight='600' if hot else None)
        for a, b, c in st['arrows']:
            arrow(o, a, b, c)
        s.markers |= o.markers
        return step_group(i, N, o.o)

    s.o = base + [overlay(i, st) for i, st in enumerate(KSTEPS)] + stepper_controls(W, N)
    return s.render()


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
    return [('chip', 'bus', seg, s0 + 0.05, 'SS/ACK', c), ('chip', 'bus', seg, s0 + 1.2, 'TT:IN', c),
            ('chip', 'bus', seg, s0 + 2.3, f'CS/{result}', RED if result != 'NAK' else c),
            ('spike', 'irq', seg, s0 + 0.55, 'ACK', RED), ('fast', 'irq', seg, s0 + 0.6, s0 + 1.4, '忙等 2 微帧', RED),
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
    LH, Y0 = 64, 170
    lane_y = {k: Y0 + i * LH for i, (k, _, _) in enumerate(TL_LANES)}
    YE = Y0 + len(TL_LANES) * LH
    H = YE + 214
    s = Svg(W, H)
    s.text(LX, 36, 'ch6 上键盘和鼠标轮流：同一个罗技接收器的两个 boot 接口共用一个通道（3B+，经 LAN7515 TT split）', 24, INK,
           weight='600')
    s.text(LX, 64, '横轴是事件顺序，不是比例时间：一段之内，微帧级事件（125 µs）和线程调度（未测）画在同一刻度上；段与段之间约 10 ms（一个 tick）。'
           '依据 dwc2.c:996（schedule_locked）、1027（release）、1368（retry_work）、1393–1515（rx_complete）、workqueue.c:189–266', 14, GREY)
    s.lines(LX, 92, ['规则：ch6 同时只给一个 interrupt_rx[i]。只在两个时刻交接：放开 ch6 时（rx_complete 拿到数据或 NAK）和请求变成 pending 时'
                     '（retry_work 到期、usb_submit_urb），两处都调 schedule_locked，从 rotate 开始找下一个 pending。'], 15)
    s.text(LX, 118, '颜色：蓝 = 键盘 interrupt_rx[0]　青 = 鼠标 interrupt_rx[1]　红 = 硬中断　紫 = system_wq　橙 = dwc2_periodic_wq　绿 = 驱动队列', 14, GREY)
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

    for e in tl_events():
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
    # notes
    for si, sx in enumerate(seg_x):
        n = TL_SEGS[si][1]
        s.rect(sx - 6, YE + 14, n * SW + 12, 186, '#fffdf5', YEL, rx=6, sw=1.2)
        s.lines(sx + 6, YE + 40, TL_NOTES[si], 13, gap=19)
    s.lines(LX, YE + 40, [('对照 Linux dwc2：', INK), '每个端点一个 QH，', '从通道池按帧借通道；',
                          '键盘、鼠标可在', '同一帧各占一个通道，', '不用互相等；', 'SOF 中断推进 split，', 'NAK 不唤醒线程。'],
            13, gap=22, fill=GREY)
    return s.render()


def main():
    os.makedirs(IMG, exist_ok=True)
    with open(os.path.join(IMG, 'dwc2-hotplug-channels.svg'), 'w', encoding='utf-8') as f:
        f.write(static_figure())
    with open(os.path.join(IMG, 'dwc2-hotplug-channels-anim.svg'), 'w', encoding='utf-8') as f:
        f.write(anim_figure())
    with open(os.path.join(IMG, 'dwc2-kbd-intr-anim.svg'), 'w', encoding='utf-8') as f:
        f.write(kbd_anim_figure())
    with open(os.path.join(IMG, 'dwc2-ch6-kbd-mouse-timeline.svg'), 'w', encoding='utf-8') as f:
        f.write(timeline_figure())
    print('wrote dwc2-hotplug-channels.svg, dwc2-hotplug-channels-anim.svg, dwc2-kbd-intr-anim.svg, dwc2-ch6-kbd-mouse-timeline.svg')


if __name__ == '__main__':
    main()
