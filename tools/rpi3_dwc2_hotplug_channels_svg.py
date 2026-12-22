#!/usr/bin/env python3
"""DWC2 hotplug on the Pi 3B+, channel by channel: every host channel's registers next to the
in-memory queue / record the CPU keeps for it, plus a step-by-step animation of one plug and
one unplug of the Logitech receiver.

Values come from doc/readme/rpi3/logs/pi3bplus-hotplug-logitech.log (P<line>),
pi3bplus-hotplug-logitech-unplug.log (U<line>) and qemu-usbkbd-hotplug.log; values the default
build never prints are computed from the register writes in kernel/drivers/usb/host/dwc2.c and
marked with '*'.

    python3 tools/rpi3_dwc2_hotplug_channels_svg.py
    -> doc/readme/rpi3/images/dwc2-hotplug-channels.svg       (static: channels + memory queues)
       doc/readme/rpi3/images/dwc2-hotplug-channels-anim.svg  (SMIL animation, plays in <img>)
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
    W, H = 2330, 1560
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
    return s.render()

# --------------------------------------------------------------------------- animation
T = 5.0   # seconds per step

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
    s.text(W / 2, 38, 'DWC2 热插拔逐步动画：每个通道的寄存器 + 对应的内存队列（自动播放，每步 5 秒）',
           24, INK, weight='600', anchor='middle')
    # step dots
    for i in range(N):
        s.rect(W / 2 - N * 22 + i * 44, 52, 36, 14, '#e5e5e5', '#bbb', rx=7, sw=1)
    # caption frame
    s.rect(20, 76, W - 40, 96, '#fffdf5', YEL, rx=8, sw=1.6)
    # contexts column
    CTX = [('irq', 'cpu0 硬中断 dwc2_irq', RED, RED_L), ('hub', 'dwc2_hub_wq kworker', RED, RED_L),
           ('sys', 'system_wq / dwc2_periodic_wq', PURP, PURP_L), ('dly', '定时链表 delayed_head（cpu0 tick）', ORANGE, ORANGE_L)]
    ctx_y = {}
    for i, (k, title, c, l) in enumerate(CTX):
        y = 200 + i * 150
        ctx_y[k] = y
        s.rect(20, y, 380, 130, '#ffffff', c, rx=8, sw=1.6)
        s.text(36, y + 28, title, 16, c, weight='600')
    # DWC2 + memory frames
    DX, DW = 430, 860
    MX, MW = 1310, 430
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
                o.rect(20, y, 380, 130, l, c, rx=8, sw=3)
                o.text(36, y + 28, title, 16, c, weight='600')
            txt = st['ctx'].get(k, '')
            o.lines(36, y + 62, wrap(txt, 23)[:3], 15, gap=24, fill=INK if hot else GREY)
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
            o.path([(400, y0), (415, y0), (415, y1), (DX + 14, y1)], colr, sw=3)
        s.markers |= o.markers
        if i == 0:
            vals, kt = '1;0', f'0;{1 / N:.5f}'
            init = '1'
        elif i == N - 1:
            vals, kt = '0;1', f'0;{i / N:.5f}'
            init = '0'
        else:
            vals, kt = '0;1;0', f'0;{i / N:.5f};{(i + 1) / N:.5f}'
            init = '0'
        anim = (f'<animate attributeName="opacity" calcMode="discrete" dur="{N * T:g}s" '
                f'repeatCount="indefinite" values="{vals}" keyTimes="{kt}"/>')
        return f'<g opacity="{init}">{anim}\n' + '\n'.join(o.o) + '\n</g>'

    overlays = [overlay(i, st) for i, st in enumerate(STEPS)]
    s.o = base_frames + overlays
    # legend
    s.text(20, H - 6, '图例：绿 = 布防中（通道在总线上轮询）　红 = 已停等 CPU 取结果　蓝 = CPU 原地忙等（同步控制传输）　橙 = 复位　灰 = 空闲；'
           '* 值见静态图说明', 13, GREY)
    return s.render()


def main():
    os.makedirs(IMG, exist_ok=True)
    with open(os.path.join(IMG, 'dwc2-hotplug-channels.svg'), 'w', encoding='utf-8') as f:
        f.write(static_figure())
    with open(os.path.join(IMG, 'dwc2-hotplug-channels-anim.svg'), 'w', encoding='utf-8') as f:
        f.write(anim_figure())
    print('wrote dwc2-hotplug-channels.svg, dwc2-hotplug-channels-anim.svg')


if __name__ == '__main__':
    main()
