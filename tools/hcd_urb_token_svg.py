#!/usr/bin/env python3
"""The keyboard hotplug of usbkbd-hotplug-urb-token.svg, retold on Linux with OHCI, EHCI and xHCI:
the URB is still a token that exactly one owner holds at a time, but the controller now reads the
HCD's queue by itself, so the board shows how the URB's own fields change (status, hcpriv,
urb_list, use_count, unlinked) and, underneath, how its descriptor (TD / qTD / TRB) changes.

  board   band A = the class driver holds the URB (hub->urb in the hub driver, kbd->irq in usbkbd,
          inside urb->complete(), freed);  band B = the HCD holds it (on ep->urb_list, waiting for the
          BH after giveback, being unlinked);  band C = memory the controller DMA-reads, in the
          controller's own format (OHCI HCCA / ED / TD / Done queue, EHCI frame list / QH / qTD,
          xHCI Command Ring / Transfer Rings / Event Ring), the controller and the bus.
  tokens  H = hub->urb, K = kbd->irq, and the descriptors that carry them; the purple dashed line
          from a descriptor to its URB is td->urb: the controller never sees a struct urb.
  steps   0 idle · 1 plug: the hub URB completes and is resubmitted · 2 hub_event · 3 enumerate,
          probe, open · 4 NAK polling · 5 a key press · 6 unplug: errors, usb_kill_urb, free.
          Player (OHCI / EHCI / xHCI, restart / back / next / auto) is JavaScript in the SVG.
  tables  below the board: the URB's fields through its life, then the descriptor side per HCD.

Linux names follow torvalds/linux master (drivers/usb/core/{hcd,urb,hub,message}.c,
drivers/hid/usbhid/usbkbd.c, drivers/usb/host/{ohci-hcd,ohci-q,ehci-hcd,ehci-q,ehci-sched,
ehci-timer,xhci,xhci-ring}.c).  Topology as in the rest of the chapter: a full-speed keyboard
(bInterval 10) on port 3 of an external hub.

  python3 tools/hcd_urb_token_svg.py  ->  doc/readme/rpi3/images/hcd-urb-token.svg
"""
import json
import os
import re

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, 'doc/readme/rpi3/images/hcd-urb-token.svg')
FONT = "'PingFang SC','Hiragino Sans GB','Noto Sans CJK SC','Helvetica Neue',Arial,sans-serif"
MONO = "Menlo,'SF Mono',Consolas,monospace"
INK, MUTED = '#24292f', '#57606a'
GREEN, GREEN_BG = '#1a7f37', '#dafbe1'
BLUE, BLUE_BG = '#0969da', '#ddf4ff'
YEL, YEL_BG = '#9a6700', '#fff8c5'
RED, RED_BG = '#cf222e', '#ffebe9'
PUR, PUR_BG = '#8250df', '#fbefff'
ORA, ORA_BG = '#bc4c00', '#fff1e5'
GRAY, GRAY_BG = '#6e7781', '#f6f8fa'
TEAL, TEAL_BG = '#0a7a83', '#dcf5f3'
BRN, BRN_BG = '#8a5a12', '#f4dcae'
HL = '#ff8c00'
W = 1500
HCS = ['dwc2', 'ohci', 'ehci', 'xhci']
LINUX = ['ohci', 'ehci', 'xhci']
HNAME = {'dwc2': 'dwc2', 'ohci': 'OHCI', 'ehci': 'EHCI', 'xhci': 'xHCI'}
o = []
_warned = set()


def warn(s):
    if s not in _warned:
        _warned.add(s)
        print('WARN', s)


def esc(s):
    return s.replace('&', '&amp;').replace('<', '&lt;').replace('>', '&gt;')


def tw(s, size):
    return sum(size * (0.62 if ord(c) < 128 else 1.0) for c in s)


def T(x, y, s, size=12.5, fill=INK, anchor='start', weight='normal', mono=False, id=None, out=None, maxw=None):
    if maxw and tw(s, size) > maxw:
        warn(f'text too wide ({tw(s, size):.0f} > {maxw:.0f}): {s}')
    fam = f' font-family="{MONO}"' if mono else ''
    i = f' id="{id}"' if id else ''
    (o if out is None else out).append(
        f'<text{i} x="{x:.1f}" y="{y:.1f}" font-size="{size}" fill="{fill}" text-anchor="{anchor}" '
        f'font-weight="{weight}"{fam} xml:space="preserve">{esc(s)}</text>')


def R(x, y, w, h, fill='#fff', stroke=MUTED, rx=6, sw=1.3, dash=False, id=None, extra='', out=None):
    d = ' stroke-dasharray="6 4"' if dash else ''
    i = f' id="{id}"' if id else ''
    (o if out is None else out).append(
        f'<rect{i} x="{x:.1f}" y="{y:.1f}" width="{w:.1f}" height="{h:.1f}" rx="{rx}" fill="{fill}" '
        f'stroke="{stroke}" stroke-width="{sw}"{d}{extra}/>')


# ------------------------------------------------------------------ geometry
TOP = 360
GX, GW = 40, 165
PX = [230, 540, 850, 1160]
PW, PH = 290, 104
AY, BY = TOP + 26, TOP + 172
GAB, GBC = TOP + 143, TOP + 293
CY = TOP + 330                       # band C: memory structures, controller, bus
CBOT = CY + 336
BANDC_BOT = CBOT + 10
SLOTY = CY + 130                      # descriptor slot under the ED / QH / context / channel registers
COLS = {'sch': (230, 190), 'hq': (432, 240), 'kq': (684, 240), 'hc': (936, 210), 'dn': (1158, 302)}
DEV = (COLS['hc'][0], CY + 168, COLS['hc'][1], CBOT - CY - 168)
PLACES = {'hdrv': (PX[0], AY), 'cb': (PX[1], AY), 'kdrv': (PX[2], AY), 'dead': (PX[3], AY),
          'hep': (PX[0], BY), 'kep': (PX[1], BY), 'bhq': (PX[2], BY), 'unl': (PX[3], BY)}
GUT = {'bh': (AY, PH), 'irq': (BY, PH), 'wq': (CY, 120)}
TOKW, TOKH = 136, 36
DW, DH = 196, 32                      # descriptor tokens
DWC = 168                             # the command TRB (sch column)
WW = 172                              # dwc2 work tokens
LANES = ['sys', 'hub', 'per', 'kbd', 'dl']
LANE_NAME = {'sys': 'system_wq ×4', 'hub': 'dwc2_hub_wq', 'per': 'dwc2_periodic_wq', 'kbd': 'usbkbd_wq', 'dl': 'delayed_head'}
LANE_SUB = {'sys': '4 个 kworker', 'hub': '1 个 kworker', 'per': '1 个 kworker', 'kbd': '1 个 kworker', 'dl': '定时链表'}

BOX = {}
for _k, (_x, _y) in PLACES.items():
    BOX[_k] = (_x, _y, PW, PH)
for _k, (_x, _w) in COLS.items():
    BOX[_k] = (_x, CY, _w, CBOT - CY)
BOX['hc'] = (COLS['hc'][0], CY, COLS['hc'][1], 140)
BOX['dev'] = DEV
BOX['cmd'] = (COLS['sch'][0] + 10, CY + 152, DWC, DH)
for _i, _l in enumerate(LANES):
    BOX['L_' + _l] = (1166, CY + 28 + _i * 38, 286, 72 if _l == 'dl' else 34)
for _k, (_y, _h) in GUT.items():
    BOX[_k] = (GX, _y, GW, _h)
# dwc2: workqueues on top (they drive the channels), CPUs / channels / controller / bus below
R2 = CY + 156                         # top of the lower row (IRQ 9 strip sits between)
IRQY = CY + 114
LANEX = {'sys': (230, 190), 'hub': (432, 240), 'per': (684, 240), 'kbd': (936, 210), 'dl': (1158, 302)}
D2SLOT = R2 + 104
BOXH = {'dwc2': {'sch': (230, R2, 190, CBOT - R2), 'hq': (432, R2, 240, CBOT - R2), 'kq': (684, R2, 240, CBOT - R2),
                 'hc': (936, R2, 214, CBOT - R2), 'dev': (1210, R2, 250, CBOT - R2),
                 'irq9': (230, IRQY, 1230, 32),
                 **{'L_' + _l: (_x, CY + 24, _w, 76) for _l, (_x, _w) in LANEX.items()}}}
BOX_BASE = dict(BOX)


def use_h(h):
    BOX.clear()
    BOX.update(BOX_BASE)
    BOX.update(BOXH.get(h, {}))


def token_xy(tid, place):
    x, y = PLACES[place]
    return (x + 10, y + 62) if tid == 'kbd' else (x + PW - 10 - TOKW, y + 62)


def desc_xy(h, col, i):
    if col.startswith('q_'):
        x, y, _, _ = BOXH['dwc2']['L_' + col[2:]]
        if col == 'q_dl':
            return x + 122, y + 3 + i * 37
        return x + 9, y + 38
    if h == 'dwc2' and col in ('hq', 'kq'):
        return COLS[col][0] + 10, D2SLOT
    if col == 'sch':
        return BOX['cmd'][0], BOX['cmd'][1]
    if col == 'dn':
        return 1168, CY + 62 + i * 38
    return COLS[col][0] + 10, SLOTY


def dwidth(did):
    return DWC if did == 'd_cmd' else (WW if did.startswith('w_') else DW)


def pt(spec):
    """'key.side' or 'key.side:frac' -> (x, y, side)"""
    key, rest = spec.split('.', 1)
    x, y, w, h = BOX[key]
    if '@' in rest:
        side, _, ax = rest.partition('@')
        f = (float(ax) - (x if side in 'tb' else y)) / (w if side in 'tb' else h)
    else:
        side, _, f = rest.partition(':')
        f = float(f) if f else 0.5
    return {'t': (x + w * f, y, 't'), 'b': (x + w * f, y + h, 'b'),
            'l': (x, y + h * f, 'l'), 'r': (x + w, y + h * f, 'r')}[side]


def band(key):
    if key in PLACES:
        return 'A' if PLACES[key][1] == AY else 'B'
    if key in GUT:
        return 'G'
    return 'C'


def route(a, b):
    ka, kb = a.split('.', 1)[0], b.split('.', 1)[0]
    x1, y1, s1 = pt(a)
    x2, y2, s2 = pt(b)
    if ka == 'hc' and kb == 'irq':                                   # the controller raises its interrupt
        iy = BY + 70
        return [(x1, y1), (x1, GBC + 2), (213, GBC + 2), (213, iy), (GX + GW, iy)]
    if ka == 'irq':                                                   # the top half gives the URB back
        if band(kb) == 'A':
            return [(x1, y1), (214, y1), (214, GAB), (x2, GAB), (x2, y2)]
        return [(x1, y1), (214, y1), (214, GBC - 6), (x2, GBC - 6), (x2, y2)]
    if ka == 'bh':                                                    # the BH runs urb->complete()
        return [(x1, y1), (214, y1), (214, GAB), (x2, GAB), (x2, y2)]
    if kb.startswith('L_') and ka.startswith('L_'):                   # lane -> lane, under the lanes
        yb = CY + 107
        return [(x1, y1), (x1, yb), (x2, yb), (x2, y2)]
    if kb.startswith('L_'):                                           # something queues a work item
        ty = GBC - 6
        if ka == 'irq9':                                              # straight up from the IRQ strip
            return [(x1, y1), (x2, y2)]
        if ka == 'irq':
            return [(x1, y1), (214, y1), (214, ty), (x2, ty), (x2, y2)]
        if band(ka) == 'A':
            gx = min((535, 845, 1155), key=lambda g: abs(g - x1))
            return [(x1, y1), (x1, GAB), (gx, GAB), (gx, ty), (x2, ty), (x2, y2)]
        return [(x1, y1), (x1, ty), (x2, ty), (x2, y2)]
    if ka == 'hc' and kb == 'irq' and s1 == 'l':                      # dwc2: up the gap left of the controller
        iy = BY + 70
        return [(x1, y1), (x1 - 6, y1), (x1 - 6, GBC + 2), (213, GBC + 2), (213, iy), (GX + GW, iy)]
    if kb == 'cmd' and band(ka) == 'B':                               # a command TRB queued from band B
        cy = BOX['cmd'][1] + DH / 2
        return [(x1, y1), (x1, GBC), (426, GBC), (426, cy), (x2, cy)]
    if kb == 'wq':                                                    # a callback queues hub->events
        return [(x1, y1), (x1, GAB), (212, GAB), (212, y2), (x2, y2)]
    if ka == 'wq' and kb == 'dev':                                    # control transfers on EP0
        yb = BANDC_BOT - 5
        return [(x1, y1), (218, y1), (218, yb), (x2, yb), (x2, y2)]
    if ka == 'wq' and band(kb) in 'AB':
        gy = GAB if band(kb) == 'A' else GBC - 4
        gaps = [216, 535, 845, 1155]
        gx = max(g for g in gaps if g < x2)
        if band(kb) == 'B' or gx == 216:
            return [(x1, y1), (216, y1), (216, gy), (x2, gy), (x2, y2)]
        return [(x1, y1), (216, y1), (216, GBC - 4), (gx, GBC - 4), (gx, gy), (x2, gy), (x2, y2)]
    if ka in COLS and kb in COLS and s1 == 't' and s2 == 't':         # column -> column through the top strip
        yt = CY - 12
        return [(x1, y1), (x1, yt), (x2, yt), (x2, y2)]
    if s1 in 'tb' and s2 in 'tb':
        if band(ka) == band(kb) and band(ka) in 'AB' and s1 == s2:    # neighbours in one row: loop outside it
            yy = y1 - 9 if s1 == 't' else y1 + 9
            return [(x1, y1), (x1, yy), (x2, yy), (x2, y2)]
        if abs(x1 - x2) < 1:
            return [(x1, y1), (x2, y2)]
        my = (y1 + y2) / 2
        if band(ka) == 'B' and band(kb) == 'C' or band(kb) == 'B' and band(ka) == 'C':
            my = GBC
        return [(x1, y1), (x1, my), (x2, my), (x2, y2)]
    if s1 in 'lr' and s2 in 'lr':
        if abs(y1 - y2) < 1:
            return [(x1, y1), (x2, y2)]
        mx = (x1 + x2) / 2
        return [(x1, y1), (mx, y1), (mx, y2), (x2, y2)]
    if s1 in 'lr':
        return [(x1, y1), (x2, y1), (x2, y2)]
    return [(x1, y1), (x1, y2), (x2, y2)]


def arrow_svg(a, b, label, col, at=None):
    pts = route(a, b)
    d = 'M' + ' L'.join(f'{x:.1f},{y:.1f}' for x, y in pts)
    segs = list(zip(pts, pts[1:]))
    (x1, y1), (x2, y2) = max(segs, key=lambda s: abs(s[1][0] - s[0][0]) + abs(s[1][1] - s[0][1]))
    lx, ly = (x1 + x2) / 2, (y1 + y2) / 2 + 4
    if abs(x1 - x2) < 1:                          # vertical: put the label in the gap between bands it crosses
        for g in (GAB, GBC):
            if min(y1, y2) < g < max(y1, y2):
                ly = g + 4
                break
    if '~' in label:                               # number only, right of a vertical segment
        label = label.split(' ')[0]
        lx = x1 + 15
    if at:
        lx, ly = at[0], at[1] + 4
    wd = tw(label, 11) + 10
    return (f'<path d="{d}" fill="none" stroke="{col}" stroke-width="2.4" stroke-linejoin="round" '
            f'marker-end="url(#m{col[1:]})" class="flow"/>'
            f'<circle cx="{pts[0][0]:.1f}" cy="{pts[0][1]:.1f}" r="4" fill="{col}"/>'
            f'<rect x="{lx - wd / 2:.1f}" y="{ly - 12:.1f}" width="{wd:.1f}" height="17" rx="8" fill="#fff" stroke="{col}" '
            f'stroke-width="1"/><text x="{lx:.1f}" y="{ly + 1:.1f}" font-size="11" fill="{col}" text-anchor="middle" '
            f'font-weight="bold">{esc(label)}</text>')


def tether_svg(dxy, dw, txy):
    x1, y1 = dxy[0] + dw - 14, dxy[1]
    x2, y2 = txy[0] + TOKW / 2, txy[1] + TOKH
    return (f'<path d="M{x1:.1f},{y1:.1f} C{x1:.1f},{(y1 + y2) / 2:.1f} {x2:.1f},{(y1 + y2) / 2 + 30:.1f} {x2:.1f},{y2 + 2:.1f}" '
            f'fill="none" stroke="{PUR}" stroke-width="1.4" stroke-dasharray="3 3" opacity="0.8" marker-end="url(#m{PUR[1:]})"/>')


# ------------------------------------------------------------------ per-HCD static text
GUT_TXT = {
    'bh': {h: ('giveback BH', ['softirq，不是线程', 'usb_giveback_urb_bh()', 'system_bh_highpri_wq'])
           for h in ('ehci', 'xhci')},
    'irq': {'ohci': ('IRQ 顶半部', ['ohci_irq()', '读 HcInterruptStatus', 'WDH / SF']),
            'ehci': ('IRQ 顶半部', ['ehci_irq()', '读 USBSTS', 'USBINT / USBERRINT']),
            'xhci': ('IRQ 顶半部', ['xhci_irq()', '读 USBSTS.EINT', '再读 Event Ring'])},
    'wq': {h: ('hub 线程', ['kworker “usb_hub_wq”', 'hub_event()', '枚举、probe、断开', '都在这里（可以睡眠）']) for h in LINUX},
}
GUT_TXT['bh']['ohci'] = ('（OHCI 没有 BH）', ['hc_driver.flags 不含', 'HCD_BH：回调就在', 'ohci_irq 里直接调'])
GUT_TXT['bh']['dwc2'] = ('kworker 执行工单', ['work->func(work)', 'giveback、complete()', '都在 kworker 线程里', '（可以睡眠）'])
GUT_TXT['irq']['dwc2'] = ('（IRQ 9 在下面）', ['画在第三行：工作队列', '和通道寄存器之间，', '是两者的桥梁'])
GUT_TXT['wq']['dwc2'] = ('hub 线程', ['kworker dwc2_hub_wq', 'dwc2_hub_event_worker', '枚举、probe、拔出', '都在这里'])

PLACE_TXT = {
    'hdrv': ('hub 驱动持有', {h: 'hub->urb · hub_irq / hub_event' for h in LINUX}),
    'cb': ('urb->complete() 回调中', {'ohci': '在 ohci_irq 里直接调（硬中断）', 'ehci': '在 BH 里调（softirq）',
                                     'xhci': '在 BH 里调（softirq）'}),
    'kdrv': ('usbkbd 持有', {h: 'kbd->irq · probe / irq / disconnect' for h in LINUX}),
    'dead': ('usb_free_urb → 释放', {h: 'kref 归零，kfree(urb)' for h in LINUX}),
    'hep': ('Hub EP1 IN 的 ep->urb_list', {'ohci': 'hcpriv → urb_priv{ ed, td[] }', 'ehci': 'hcpriv → Hub 的 QH',
                                          'xhci': 'hcpriv → urb_priv{ td[] }'}),
    'kep': ('键盘 EP1 IN 的 ep->urb_list', {'ohci': 'hcpriv → urb_priv{ ed, td[] }', 'ehci': 'hcpriv → 键盘的 QH',
                                         'xhci': 'hcpriv → urb_priv{ td[] }'}),
    'bhq': ('已交还，排队等 BH', {'ohci': '（OHCI 不经过这里）', 'ehci': '已离开 urb_list · hcd->high_prio_bh 上',
                               'xhci': '已离开 urb_list · hcd->high_prio_bh 上'}),
    'unl': ('正在 unlink：等主控放手', {h: 'urb->unlinked = -ENOENT · 仍在链上' for h in LINUX}),
}
PLACE_DWC2 = {'hdrv': ('dwc2 Hub 监视持有', 'dwc2_hub_urb · start_hub_monitor'),
              'cb': ('complete() 回调中', 'giveback 在 kworker 里 · completing'),
              'kdrv': ('usbkbd 持有', 'kbd->irq_urb · probe / rx_work'),
              'dead': ('KILLED → usb_free_urb', 'usb_kill_urb 之后不许再提交'),
              'hep': ('hub_interrupt_rx（HCD 记录）', 'urb · active · work（没有 hcpriv）'),
              'kep': ('interrupt_rx[0]（HCD 记录）', 'urb · pending · inflight · retry_work'),
              'bhq': ('（dwc2 不经过这里）', '没有 BH：giveback 在 kworker 线程里'),
              'unl': ('（dwc2 不经过这里）', 'dwc2_kill_urb 同步停通道，不等主控')}
BAND_TXT = {
    'dwc2': ('URB_IDLE · 类驱动持有（usb.c 的 urb->state）',
             'URB_SUBMITTED · HCD 持有：记在 hub_interrupt_rx / interrupt_rx[] 里（在通道上时也算）',
             '软件方式：CPU 自己的数组 + 通道寄存器 + 四条工作队列和定时链表，主控不读内存里的任何队列'),
}
for _h in LINUX:
    BAND_TXT[_h] = ('驱动持有 · 不在端点上（use_count 0）',
                    'HCD 持有 · status = -EINPROGRESS · use_count 1（交还后、回调前也画在这一行）',
                    '硬件方式：内存里只放规范格式的队列结构，主控自己 DMA 读写；令牌到不了这里，到这里的是描述符')
HC_TXT = {
    'dwc2': ('DWC2 OTG 主控（8 个通道）', ['ch0 控制 · ch2/ch4 usbnet', 'ch6 中断请求轮流 · ch7 Hub', '没有周期调度器，不读内存队列',
                                         'HAINT · HAINTMSK', 'GINTSTS · HFNUM']),
    'ohci': ('OHCI 主控', ['每 1 ms 一帧：扫', 'IntTable[FrameNo % 32]，', '再扫控制链、批量链', '寄存器：HcHCCA · HcFmNumber',
                           'HcInterruptStatus：WDH / SF']),
    'ehci': ('EHCI 主控', ['每 125 µs 一个微帧：', 'frame[FRINDEX / 8]，S-mask', '选微帧，split 交给 TT', '寄存器：PERIODICLISTBASE',
                           'ASYNCLISTADDR · USBSTS']),
    'xhci': ('xHCI 主控', ['门铃 DB[slot] = DCI 唤醒端点，', '按 EP Context.Interval', '自己调度', '寄存器：DCBAAP · CRCR',
                           'ERSTBA · ERDP · IMAN']),
}
DEV_TXT = ['总线：Hub（地址 2）', '口 3：全速键盘', '2a7a:8a47 · EP1 IN 8 B']
DNAME = {'ohci': 'TD', 'ehci': 'qTD', 'xhci': 'TRB'}
DLABEL = {'dwc2': {'d_h': '通道 7 · Hub EP1 IN', 'd_k': '通道 6 · 键盘 EP1 IN', 'w_hub': 'hub_interrupt_rx.work→H',
                   'w_ev': 'dwc2_hub_event_work 全局', 'w_hre': 'dwc2_hub_retry_work 全局', 'w_k6': 'interrupt_rx[0].work→K',
                   'w_kre': 'interrupt_rx[0].retry→K', 'w_rx': 'kbd->rx_work→K'},
          'ohci': {'d_h': 'TD · Hub EP1 IN', 'd_k': 'TD · 键盘 EP1 IN'},
          'ehci': {'d_h': 'qTD · Hub EP1 IN', 'd_k': 'qTD · 键盘 EP1 IN'},
          'xhci': {'d_h': 'Normal TRB · Hub 环', 'd_k': 'Normal TRB · 键盘环', 'd_ev': 'Transfer Event TRB',
                   'd_cmd': '命令 TRB'}}
DCOLS = {'r': (RED, RED_BG), 'b': (BLUE, BLUE_BG), 'g': (GRAY, GRAY_BG), 'o': (ORA, ORA_BG), 't': (TEAL, TEAL_BG),
         'p': (PUR, PUR_BG)}


# ------------------------------------------------------------------ steps
def S(cap, sub, stack, code, *ops, arrows=(), hl=()):
    return dict(cap=cap, sub=sub, stack=list(stack), code=list(code), ops=list(ops), arrows=list(arrows), hl=list(hl))


STEP_LINUX = [
    '空闲：两条链表都在主控手里，Hub 的 URB 挂在端点上，CPU 不参与轮询',
    '插入：Hub 回 08，Hub 的 URB 完成、交还 hub 驱动，回调里立刻重提交',
    'hub_event：usb_hub_wq 线程读口 3（控制传输也走 URB）',
    '枚举 + probe：usb_kbd_probe 分配 kbd->irq，usb_kbd_open 才提交',
    'NAK 轮询：两个令牌都挂在端点上，主控自己每 8 ms 问键盘',
    '按键：K 完成 → giveback → usb_kbd_irq 上报，回调里立刻重提交',
    '拔出：键盘端点先报错，Hub 报告断开，usb_kill_urb 以 -ENOENT 收回 K',
]
STEP_DWC2 = [
    '空闲：Hub 的 URB 记在 hub_interrupt_rx，CPU 每 ~260 ms 写一次通道 7 去问 Hub',
    '插入：通道 7 拿到 08，kworker 里 giveback 把 Hub 的 URB 交回驱动，不重提交',
    'hub_event：dwc2_hub_wq 线程用通道 0 读口 3（控制传输不走 URB）',
    '枚举 + probe：usbkbd_probe 分配 kbd->irq_urb 并直接提交',
    'NAK 轮询：每 10 ms 一圈 IRQ → system_wq → 定时链表 → dwc2_periodic_wq',
    '按键：DATA 经 system_wq 交还，usbkbd_wq 的 rx_work 处理完再提交',
    '拔出：Hub 的 URB 照常报信，dwc2_kill_urb 把键盘的 URB 置 KILLED（不调回调）',
]
STEP_TITLES = {'dwc2': STEP_DWC2, **{h: STEP_LINUX for h in LINUX}}


def steps_for(h):
    if h == 'dwc2':
        return steps_dwc2()
    D = DNAME[h]
    bh = h != 'ohci'
    cbp = 'bhq' if bh else 'cb'           # where giveback leaves the URB
    ctx_irq = {'ohci': 'IRQ → ohci_irq()', 'ehci': 'IRQ → ehci_irq()', 'xhci': 'IRQ → xhci_irq()'}[h]
    d_wait = {'ohci': 'CC=0xF 未访问', 'ehci': 'Active=1 · 等主控', 'xhci': 'C=1 · 归主控'}[h]
    d_new = {'ohci': '新 TD · CC=0xF', 'ehci': '新 qTD · Active=1', 'xhci': '新 TRB · C=1 · IOC'}[h]
    enq = {'ohci': 'ohci_urb_enqueue → td_submit_urb：新 TD 填进旧 dummy',
           'ehci': 'intr_submit → qh_append_tds：qTD 接到 QH 尾',
           'xhci': 'xhci_queue_intr_tx → queue_trb → 翻 C 位 → 门铃'}[h]
    enq_short = {'ohci': 'td_submit_urb：填 TD', 'ehci': 'qh_append_tds：挂 qTD', 'xhci': 'queue_trb · 敲门铃 DB'}[h]
    wb = {'ohci': '写回 CC=0，TD 进 Done 队列', 'ehci': '写回 Active=0（qTD 留在 QH）', 'xhci': '写 Transfer Event'}[h]
    irqname = {'ohci': '中断 WDH', 'ehci': '中断 USBINT', 'xhci': '中断：Event Ring 非空'}[h]
    hp = {'ohci': 'urb_priv{ ed, td[] }', 'ehci': '键盘 / Hub 的 QH', 'xhci': 'urb_priv{ td[] }'}[h]
    find = {'ohci': ['ohci_irq()  WDH', '  → update_done_list()   收 DoneHead，倒序再倒回来', '  → ohci_work() → process_done_list()',
                     '    → takeback_td() → finish_urb()', '      → usb_hcd_giveback_urb()'],
            'ehci': ['ehci_irq()  USBINT', '  → ehci_work() → scan_intr()   扫 intr_qh_list', '    → qh_completions(qh)   Active=0 的 qTD',
                     '      → ehci_urb_done()', '        → usb_hcd_giveback_urb()'],
            'xhci': ['xhci_irq() → xhci_handle_event_trb()', '  → handle_tx_event()   按 TRB 地址找到 td',
                     '    → process_bulk_intr_td() → finish_td()', '      → xhci_td_cleanup() → xhci_giveback_urb_in_irq()',
                     '        → usb_hcd_giveback_urb()']}[h]
    find_code = {
        'ohci': ['// update_done_list：', 'td = dma_to_td(hcca->done_head);  hcca->done_head = 0;', '// takeback_td → finish_urb：',
                 'urb->actual_length = 长度;  td_free(td);', 'usb_hcd_unlink_urb_from_ep(hcd, urb);',
                 'usb_hcd_giveback_urb(hcd, urb, status);   // 无 HCD_BH：', '//   直接 urb->complete(urb)'],
        'ehci': ['// qh_completions：', 'list_for_each_entry_safe(qtd, …, &qh->qtd_list) {', '  if (token & QTD_STS_ACTIVE) break;  // 主控还没做完',
                 '  urb->actual_length += 长度;  ehci_qtd_free(qtd);', '}', 'ehci_urb_done(ehci, urb, status);',
                 '  → usb_hcd_giveback_urb()   // HCD_BH：挂 high_prio_bh'],
        'xhci': ['// handle_tx_event：', 'ep_ring = …(slot_id, ep_index);  td = 链表头的 td;', 'if (trb 地址 ∈ td)  process_bulk_intr_td(…)',
                 'inc_deq(event_ring);  写 ERDP;', 'xhci_giveback_urb_in_irq(xhci, td, status);', '  usb_hcd_unlink_urb_from_ep(hcd, urb);',
                 '  usb_hcd_giveback_urb(hcd, urb, status);   // HCD_BH'],
    }[h]
    giveback_sub = ('giveback 先 usb_hcd_unlink_urb_from_ep：离开 ep->urb_list，hcpriv 不再有效，status 定为 0。' +
                    ('OHCI 不设 HCD_BH，紧接着就在 ohci_irq 里调 urb->complete（硬中断上下文）。' if not bh else
                     '设了 HCD_BH：URB 挂到 hcd->high_prio_bh，回调交给 softirq，顶半部马上返回。'))
    poll = {'ohci': ['// 主控每 1 ms：', 'ed = hcca->int_table[frame % 32];', 'for (; ed; ed = ed->NextED)',
                     '  if (ed->HeadP != ed->TailP)  执行 HeadP 指的 TD;', '// 设备回 NAK：TD 不动，CC 仍 0xF',
                     '// 不进 Done 队列，不置 WDH', '// 下一个轮到的帧再来'],
            'ehci': ['// 主控每 125 µs：', 'qh = periodic[frame % 1024];', '按 S-mask 决定这个微帧做不做',
                     '用 QH overlay（= 当前 qTD）发 IN', '// NAK：overlay 不变，Active 仍为 1', '// 不置 USBINT，下一个周期再来'],
            'xhci': ['// 主控按 EP Context.Interval：', 'trb = 端点的 Dequeue;', 'if (trb->C == 环的 CCS)  执行它;',
                     '// NAK：Dequeue 不动', '// 不写 Event TRB，不置 IMAN.IP', '// 到下一个服务间隔再试']}[h]
    hub_poll = {'ohci': '每 32 ms 读 Hub 的 ED/TD', 'ehci': '每 256 ms 读 Hub 的 QH/qTD', 'xhci': '每 256 ms 读 Hub 环'}[h]
    kbd_poll = {'ohci': '每 8 ms 读键盘的 ED/TD', 'ehci': '每 8 ms 读键盘 QH（split）', 'xhci': '每 8 ms 读键盘环'}[h]
    d_done = {'ohci': 'CC=0 · 在 Done 队列', 'ehci': 'Active=0 · 剩 0 B', 'xhci': '已执行 · Dequeue 越过'}[h]

    def wb_ops(did, tid, nbytes):
        if h == 'xhci':
            return [('d', did, 'kq' if did == 'd_k' else 'hq', '已执行 · Dequeue 越过', 'g', tid),
                    ('d', 'd_ev', 'dn', f'Success · {nbytes}', 't', tid)]
        if h == 'ehci':                    # no done queue: the qTD stays on its QH with Active cleared
            return [('d', did, 'kq' if did == 'd_k' else 'hq', f'Active=0 · {nbytes}', 't', tid),
                    ('note', 'dn', '有 qTD 的 Active 变 0 了（主控没说是哪个）')]
        return [('d', did, 'dn', f'CC=0 · {nbytes}', 't', tid), ('note', 'dn', 'HCCA.DoneHead → TD（主控写回）')]

    def wb_arrow(did, label, col=BLUE):
        if h == 'ehci':
            if did == 'd_h':
                return ('hc.t:0.25', 'hq.t:0.8', label, col)
            return ('hc.t:0.1', 'kq.t:0.9', label, col)
        return (f'hc.r@{CY + 78}', f'dn.l@{CY + 78}', label, col)

    def gone_ops(did):
        out = [('d', did, None)]
        if h == 'xhci':
            out += [('d', 'd_ev', None), ('note', 'dn', 'ERDP 已写回 · IMAN.IP 清 0')]
        elif h == 'ohci':
            out += [('note', 'dn', 'DoneHead 已收走（update_done_list）')]
        else:
            out += [('note', 'dn', 'scan_intr 扫过 intr_qh_list')]
        return out

    st = []
    # ---- step 0
    st.append([
        S('起点：hub->urb 是 -EINPROGRESS，挂在 Hub EP1 IN 的 ep->urb_list；描述符放在主控能 DMA 读的内存里',
          {'ohci': 'URB 本身不进主控的表，进的是 TD：TD 挂在 Hub 的 ED 上，ED 挂进 int_table。紫色虚线 = td->urb，主控根本不认识 struct urb。',
           'ehci': 'URB 本身不进主控的表，进的是 qTD：qTD 挂在 Hub 的 QH 上，QH 挂进周期帧表。紫色虚线 = qtd->urb，主控根本不认识 struct urb。',
           'xhci': 'URB 本身不进主控的表，进的是 TRB：Normal TRB 写在 Hub EP1 IN 的环上，C 位等于主控的周期位才归主控。紫色虚线 = td->urb。'}[h],
          ['（没有线程在跑：主控自己按帧扫描）'],
          ['struct urb {', '  struct list_head urb_list;  // 挂在 ep->urb_list 上', f'  void *hcpriv;               // {hp}',
           '  int status;                 // -EINPROGRESS', '  int unlinked;               // 0', '  u32 actual_length;          // 0',
           '  atomic_t use_count;         // 1 = 在 HCD 手里', '  usb_complete_t complete;    // hub_irq'],
          ('tok', 'hub', 'hep', '-EINPROGRESS', 'r'), ('d', 'd_h', 'hq', d_wait, 'r', 'hub')),
        S(f'主控扫到 Hub 的 {D} → 发 IN → Hub 回 NAK（口没变化）：{D} 原样留着，不写回、不中断',
          'CPU 一条指令都没执行，H 的字段一个都没变。对照本项目的 dwc2：每次 NAK 都要 IRQ → work → 定时器 → 重写通道寄存器，CPU 走一圈。',
          ['（主控硬件在做，没有 CPU 上下文）'], poll,
          arrows=[('hc.t', 'hq.t', hub_poll, BLUE), ('hc.b:0.3', 'dev.t:0.3', 'IN', ORA), ('dev.t:0.7', 'hc.b:0.7', 'NAK', RED)],
          hl=['hc']),
    ])
    # ---- step 1
    s1 = [
        S('插上键盘：Hub 在口 3 置“连接”和“连接变化”位，状态端点的位图 = 0x08。要等主控下一次来问',
          'USB 设备不能主动说话：Hub 把变化记在状态端点里，等主机的 IN。',
          ['（没有线程在跑）'], ['// Hub 内部：', 'wPortStatus(3) |= PORT_CONNECTION;', 'wPortChange(3) |= C_PORT_CONNECTION;',
                              '状态端点位图 = 0x08;   // bit 3 = 口 3'],
          ('f', 2, 'Hub 口 3：已连接，变化位待读'), hl=['dev']),
        S({'ohci': '主控：IN → Hub 回 DATA 08 → DMA 写进 hub->buffer；TD 写回 CC=0，挂进 Done 队列，置 WDH',
           'ehci': '主控：IN → Hub 回 DATA 08 → DMA 写进 hub->buffer；qTD 写回 Active=0、剩 0 字节，IOC → 置 USBINT',
           'xhci': '主控：IN → Hub 回 DATA 08 → DMA 写进 hub->buffer；Dequeue 越过 TRB，在 Event Ring 写 Transfer Event'}[h],
          '令牌还在 HCD 手里：主控只改了描述符，URB 的 status 仍是 -EINPROGRESS，要等 CPU 来认领。',
          ['（主控硬件在做）'],
          {'ohci': ['// 主控做完 TD：', 'td->CC = 0 (NoError);  td->CBP = 0;', 'ed->HeadP = td->NextTD;   // ED 指向 dummy',
                    'td->NextTD = 原 DoneHead;  DoneHead = td;', '// 帧末：hcca->done_head = DoneHead', 'HcInterruptStatus |= WDH;   // → IRQ'],
           'ehci': ['// 主控做完 qTD：', 'qtd->token: Active = 0, 剩余字节 = 0;', 'QH overlay 前进到 qtd->next（dummy）;',
                    'if (IOC)  USBSTS |= USBINT;   // → IRQ', '// 没有 Done 队列：qTD 还挂在 QH 上'],
           'xhci': ['// 主控做完 TRB：', '端点 Dequeue 越过这个 TRB;', 'event = { TRB 地址, 剩 0 B, Success, Slot 2, EP 3 };',
                    '写到 Event Ring 的 Enqueue，C = 生产者周期位;', 'IMAN.IP = 1;   // → MSI / IRQ']}[h],
          *wb_ops('d_h', 'hub', '1 B'),
          arrows=[('dev.t:0.7', 'hc.b:0.7', 'DATA 08', ORA), wb_arrow('d_h', wb)], hl=['hc']),
        S({'ohci': 'ohci_irq：WDH → update_done_list 收 DoneHead → ohci_work → takeback_td → finish_urb → usb_hcd_giveback_urb：在中断里直接调 hub_irq',
           'ehci': 'ehci_irq：USBINT → ehci_work → scan_intr 扫 intr_qh_list → qh_completions 看到 Active=0 → ehci_urb_done → giveback：排进 BH',
           'xhci': 'xhci_irq：读 Event Ring → handle_tx_event → process_bulk_intr_td → finish_td → xhci_giveback_urb_in_irq → giveback：排进 BH'}[h],
          giveback_sub, [ctx_irq] + find[1:], find_code,
          *gone_ops('d_h'), ('tok', 'hub', cbp, '0 · 等 BH' if bh else '0 · 回调中', 'b'),
          ('f', 0, 'hub->urb：status 0，actual_length 1'),
          arrows=[('hc.t', 'irq.r', irqname, RED), ('irq.r:0.3', f'{cbp}.b:0.25', 'giveback：摘下 urb_list，status 0', BLUE, (380, GBC - 6) if bh else None)],
          hl=['irq']),
    ]
    if bh:
        s1.append(S('BH（softirq）：usb_giveback_urb_bh 取下 high_prio_bh 上的 URB → __usb_hcd_giveback_urb → urb->complete = hub_irq',
                    'BH 不是线程：BH 工作队列在软中断里跑，和 tasklet 一样不能睡眠，所以回调里只能 GFP_ATOMIC、只能排工作。',
                    ['softirq → system_bh_highpri_wq', '  → usb_giveback_urb_bh()', '    → __usb_hcd_giveback_urb(urb)', '      → hub_irq(urb)'],
                    ['// usb_giveback_urb_bh：', 'list_replace_init(&bh->head, &local_list);', 'while (!list_empty(&local_list)) {',
                     '  urb = list_entry(…);  list_del_init(&urb->urb_list);', '  __usb_hcd_giveback_urb(urb);   // → urb->complete(urb)', '}'],
                    ('tok', 'hub', 'cb', '0 · 回调中', 'b'),
                    arrows=[('bh.r:0.85', 'cb.b:0.3', 'BH：调 complete()', BLUE)], hl=['bh']))
    s1.append(S('hub_irq：status 0 → event_bits = 0x08 → kick_hub_wq：queue_work(hub_wq, &hub->events)；随即 hub_resubmit_irq_urb 重新提交 H',
                f'和本项目的 dwc2 不同：Linux 的 hub_irq 不等 hub_event，回调里马上 usb_submit_urb(GFP_ATOMIC)。新的 {D} 挂上去，主控继续轮询 Hub。',
                (['softirq → usb_giveback_urb_bh()'] if bh else [ctx_irq + ' → … → finish_urb()']) +
                ['  → hub_irq(urb)', '    → kick_hub_wq(hub)   queue_work(hub_wq, &hub->events)', '    → hub_resubmit_irq_urb(hub)',
                 '      → usb_submit_urb(hub->urb, GFP_ATOMIC)', '        → ' + enq.split('：')[0]],
                ['static void hub_irq(struct urb *urb)', '{', '  switch (status) { case -ENOENT: case -ECONNRESET:',
                 '                   case -ESHUTDOWN: return; … }', '  hub->event_bits[0] = hub->buffer[0];   // 0x08',
                 '  kick_hub_wq(hub);          // 交给 usb_hub_wq', 'resubmit:', '  hub_resubmit_irq_urb(hub); // H 立刻回 HCD'],
                ('tok', 'hub', 'hep', '-EINPROGRESS', 'r'), ('d', 'd_h', 'hq', d_new, 'r', 'hub'),
                ('f', 0, 'hub->urb：-EINPROGRESS（已重提交）'),
                arrows=[('cb.l:0.85', 'hdrv.r:0.85', '记 event_bits', BLUE), ('hdrv.b:0.62', 'wq.r:0.3', 'kick_hub_wq', ORA, (122, TOP + 306)),
                        ('hdrv.b:0.3', 'hep.t:0.3', 'resubmit H', BLUE), ('hep.b@480', 'hq.t@480', enq_short, BLUE)]))
    st.append(s1)
    # ---- step 2
    xcmd = h == 'xhci'
    s2 = [
        S('kworker “usb_hub_wq”：hub_event → port_event(hub, 3)：GET_STATUS(口 3) = 已连接 + 连接变化 → CLEAR_FEATURE(C_PORT_CONNECTION)',
          'Linux 的控制传输也是 URB：usb_control_msg 临时 usb_alloc_urb，挂到 Hub 的 EP0 上，原地 wait 完成；这些短命 URB 图里没画。H 照常在 Hub EP1 上轮询。',
          ['kthread → worker_thread(usb_hub_wq)', '  → hub_event(work)', '    → port_event(hub, 3)', '      → hub_port_status()   usb_control_msg(GET_STATUS)',
           '      → usb_clear_port_feature(C_PORT_CONNECTION)'],
          ['// usb_control_msg → usb_internal_control_msg：', 'urb = usb_alloc_urb(0, GFP_NOIO);', 'usb_fill_control_urb(urb, hub, pipe(EP0), …);',
           'usb_start_wait_urb(urb, timeout, &len);', '  // submit → 等 completion → usb_free_urb', '// 回来：wPortStatus = 0x0101，wPortChange = 0x0001'],
          ('f', 2, 'Hub 口 3：已连接（变化位已清）'),
          arrows=[('wq.b:0.5', 'dev.b:0.5', 'EP0：GET_STATUS(3) · CLEAR_FEATURE', ORA)], hl=['wq']),
        S('hub_port_connect_change → hub_port_connect：去抖 → usb_alloc_dev → hub_port_init：复位口 3 → ' +
          ('Enable Slot、Address Device 两条命令（主控自己发 SET_ADDRESS）' if xcmd else 'SET_ADDRESS(4)（EP0 的 ' +
           ('ED' if h == 'ohci' else 'QH') + ' 第一次提交时才建）'),
          ('xHCI 的地址由主控分配：HCD 往 Command Ring 放命令 TRB、敲 DB[0]，主控做完在 Event Ring 写命令完成事件。' if xcmd else
           ('ohci_urb_enqueue 里 ed_get 发现 ep->hcpriv 为空才新建 ED；端点的描述符都是懒建的。' if h == 'ohci' else
            'qh_append_tds 发现端点还没有 QH 才 qh_make；端点的描述符都是懒建的。')),
          ['kthread → worker_thread(usb_hub_wq)', '  → hub_event → port_event', '    → hub_port_connect_change()', '      → hub_port_connect()',
           '        → usb_alloc_dev() → hub_port_init()'] + (['          → xhci_alloc_dev / xhci_address_device'] if xcmd else []),
          (['// Enable Slot：', 'xhci_queue_slot_control(xhci, cmd, TRB_ENABLE_SLOT, 0);', '// 完成事件带回 slot_id = 3',
            '// Address Device：', 'xhci_setup_device(hcd, udev, SETUP_CONTEXT_ADDRESS, …);', '// 主控填 Slot Context 的地址，自己发 SET_ADDRESS']
           if xcmd else ['hub_port_reset(hub, 3, udev, …);   // 复位 10 ms+', 'hub_set_address(udev, devnum = 4);',
                         '  // = usb_control_msg(SET_ADDRESS)，EP0 的 URB', 'usb_get_device_descriptor(udev, 8);  // mps0 = 8']),
          *([('d', 'd_cmd', 'sch', 'Enable Slot → Address', 'b', None), ('cover', 'kq', 'Slot 3 已启用 · EP1 IN 还没配置')] if xcmd else []),
          ('f', 2, 'Hub 口 3：已复位，键盘地址 4'),
          arrows=[('wq.b:0.5', 'dev.b:0.5', 'EP0：复位口 3 · 设地址', ORA)] + ([('wq.b@150', 'cmd.l', '命令 TRB · DB[0]', BLUE, (110, CY + 150))] if xcmd else []),
          hl=['wq']),
    ]
    st.append(s2)
    # ---- step 3
    s3 = [
        S('usb_new_device：GET_DESCRIPTOR(设备 18 / 配置 59) → usb_set_configuration(1)' +
          ('：usb_hcd_alloc_bandwidth → xhci_check_bandwidth 发 Configure Endpoint，主控建好 EP1 IN 的环' if xcmd else
           '：端点只登记在 udev->ep_in[1]，' + ('ED' if h == 'ohci' else 'QH') + ' 还没建'),
          ('xhci_add_endpoint 只填输入上下文，不发命令；Configure Endpoint 由 xhci_check_bandwidth 统一发出。' if xcmd else
           '带宽检查只是软件记账；描述符等第一次 usb_submit_urb 才分配。'),
          ['kthread → worker_thread(usb_hub_wq)', '  → hub_port_connect() → usb_new_device(udev)', '    → usb_enumerate_device()   读描述符',
           '    → device_add(&udev->dev) → usb_generic_driver_probe()', '      → usb_set_configuration(udev, 1)'] +
          (['        → usb_hcd_alloc_bandwidth() → xhci_check_bandwidth()'] if xcmd else []),
          (['ret = usb_hcd_alloc_bandwidth(dev, cp, NULL, NULL);', '  // xhci_add_endpoint：xhci_endpoint_init，只填上下文',
            '  // xhci_check_bandwidth → xhci_configure_endpoint：', '  //   Command Ring ← Configure Endpoint', '// 主控：EP1 IN 的 EP Context 生效，TR Dequeue 指向新环']
           if xcmd else ['ret = usb_hcd_alloc_bandwidth(dev, cp, NULL, NULL);', '  // OHCI / EHCI 的 hc_driver 没有 add_endpoint：直接返回 0',
                         'usb_control_msg(SET_CONFIGURATION, 1);', '// 键盘 EP1 IN：bInterval 10 → 实际每 8 ms']),
          *([('d', 'd_cmd', 'sch', 'Configure Endpoint', 'b', None), ('cover', 'kq', None)] if xcmd else []),
          *([('note', 'kq', 'EP Context 已生效 · 环是空的')] if xcmd else []),
          arrows=[('wq.b:0.5', 'dev.b:0.5', 'EP0：GET_DESCRIPTOR · SET_CONFIGURATION', ORA)] +
          ([('wq.b@150', 'cmd.l', 'Configure Endpoint', BLUE, (110, CY + 150))] if xcmd else []), hl=['wq']),
        S('device_add(接口) → 匹配 usbkbd → usb_kbd_probe：usb_kbd_alloc_mem → usb_alloc_urb() 生出 K；usb_fill_int_urb(…, usb_kbd_irq, 10)',
          'probe 只分配、填好，不提交：K 归 usbkbd，status 还没有意义。input_register_device 之后 /dev/input/event0 出现。',
          ['kthread → worker_thread(usb_hub_wq)', '  → … → usb_set_configuration() → device_add(接口)', '    → usb_probe_interface()',
           '      → usb_kbd_probe(iface, id)', '        → usb_kbd_alloc_mem() → usb_alloc_urb(0, GFP_KERNEL)', '        → input_register_device()'],
          ['kbd->irq = usb_alloc_urb(0, GFP_KERNEL);   // kref = 1', 'kbd->new = usb_alloc_coherent(dev, 8, …, &kbd->new_dma);',
           'usb_fill_int_urb(kbd->irq, dev, pipe, kbd->new,', '                 maxp, usb_kbd_irq, kbd, endpoint->bInterval);',
           'kbd->irq->transfer_flags |= URB_NO_TRANSFER_DMA_MAP;', 'input_register_device(kbd->dev);   // event0', '// 没有 usb_submit_urb'],
          ('tok', 'kbd', 'kdrv', '新分配 · 未提交', 'b'), *([('d', 'd_cmd', None)] if xcmd else []),
          ('f', 1, 'kbd->irq：已分配，未提交'), ('f', 3, '/dev/input/event0：已注册，没人打开'),
          arrows=[('wq.r:0.5', 'kdrv.b:0.3', 'usb_kbd_probe → usb_alloc_urb', PUR)], hl=['wq']),
        S('usb_kbd_open（有进程打开 event0）→ usb_submit_urb(kbd->irq, GFP_KERNEL)：status = -EINPROGRESS，use_count 1 → usb_hcd_link_urb_to_ep → ' +
          {'ohci': 'ohci_urb_enqueue：ed_get 建键盘 ED，ed_schedule 挂进 int_table，td_submit_urb 填 TD',
           'ehci': 'intr_submit：qh_make 建 split QH，qh_link_periodic 挂进帧表和 intr_qh_list，qh_append_tds 挂 qTD',
           'xhci': 'xhci_urb_enqueue → xhci_queue_bulk_tx：写 Normal TRB，giveback_first_trb 翻 C 位，门铃 DB[3] = 3'}[h],
          'K 从驱动交给 HCD：从这一刻到 giveback，usbkbd 不许碰 kbd->new。',
          ['input_open_device() → usb_kbd_open(dev)', '  → usb_submit_urb(kbd->irq, GFP_KERNEL)', '    → usb_hcd_submit_urb()',
           '      → hcd->driver->urb_enqueue()'] +
          {'ohci': ['        → ed_get() · usb_hcd_link_urb_to_ep()', '        → ed_schedule() → periodic_link() · td_submit_urb()'],
           'ehci': ['        → intr_submit() → qh_append_tds() → qh_make()', '        → qh_schedule() → qh_link_periodic()'],
           'xhci': ['        → xhci_queue_intr_tx() → xhci_queue_bulk_tx()', '        → queue_trb() → giveback_first_trb() → 门铃']}[h],
          {'ohci': ['// ohci_urb_enqueue：', 'ed = ed_get(ohci, ep, dev, pipe, 10);   // 新 ED + dummy TD', 'usb_hcd_link_urb_to_ep(hcd, urb);',
                    'if (ed->state == ED_IDLE)  ed_schedule(ohci, ed);', '  // periodic_link：int_table[i] 每 8 格一项指向 ED',
                    'urb->hcpriv = urb_priv;', 'td_submit_urb(ohci, urb);   // td_fill：TD 填进旧 dummy'],
           'ehci': ['// intr_submit：', 'usb_hcd_link_urb_to_ep(hcd, urb);', 'qh = qh_append_tds(ehci, urb, &qtd_list, …);',
                    '  // 没有 QH → qh_make：S-mask 01，C-mask 1c，Hub 2 口 3', '  // urb->hcpriv = qh', 'if (qh->qh_state == QH_STATE_IDLE)  qh_schedule(ehci, qh);',
                    '  // qh_link_periodic：帧表每 8 项 → QH；加进 intr_qh_list'],
           'xhci': ['// xhci_queue_bulk_tx：', 'prepare_transfer(…);   // urb->hcpriv = urb_priv，td 记下起始 TRB',
                    'queue_trb(xhci, ring, …, lower(dma), upper(dma),', '          TRB_LEN(8) | TRB_INTR_TARGET(0),', '          TRB_TYPE(TRB_NORMAL) | TRB_IOC | 先不给 C 位);',
                    'giveback_first_trb(…);   // 最后才翻 C 位', '  → xhci_ring_ep_doorbell(slot 3, DCI 3)']}[h],
          ('tok', 'kbd', 'kep', '-EINPROGRESS', 'r'), ('d', 'd_k', 'kq', d_wait if h != 'xhci' else 'C=1 · 8 B · IOC', 'r', 'kbd'),
          ('cover', 'kq', None),
          ('note', 'kq', {'ohci': 'ED 已挂进 int_table（每 8 ms）', 'ehci': 'QH 已挂进帧表 · intr_qh_list', 'xhci': 'Enqueue 前进一格 · 门铃已敲'}[h]),
          ('f', 1, 'kbd->irq：-EINPROGRESS，use_count 1'), ('f', 3, '/dev/input/event0：已打开'),
          arrows=[('kdrv.b:0.25', 'kep.t:0.65', 'usb_submit_urb(K)', BLUE), ('kep.b@760', 'kq.t@760', enq_short, BLUE)]),
    ]
    st.append(s3)
    # ---- step 4
    st.append([
        S({'ohci': '主控每 8 ms 遇到键盘 ED → IN → 键盘回 NAK：TD 原样，不写回、不中断',
           'ehci': '主控在微帧 0 发 SSPLIT、微帧 2–4 发 CSPLIT → Hub 的 TT 转来键盘的 NAK：qTD 原样，不中断',
           'xhci': '主控每 8 ms 服务键盘 EP1 IN（split 由 Hub 的 TT 做）→ NAK：不写 Event，不中断'}[h],
          'H 同样挂在 Hub 端点上被定期问。CPU 完全空闲。对照 dwc2：每 10 ms 一圈 IRQ → system_wq → 定时器 → dwc2_periodic_wq，还要重写通道寄存器。',
          ['（主控硬件在做，没有 CPU 上下文）'], poll,
          arrows=[('hc.t:0.2', 'kq.t:0.8', kbd_poll, BLUE), ('hc.b:0.3', 'dev.t:0.3', 'IN' if h == 'ohci' else 'SPLIT · IN', ORA),
                  ('dev.t:0.7', 'hc.b:0.7', 'NAK', RED)], hl=['hc']),
    ])
    # ---- step 5
    s5 = [
        S({'ohci': '按下 l：键盘回 DATA0 8 B → 主控 DMA 写 kbd->new，TD 写回 CC=0，挂进 Done 队列 → WDH',
           'ehci': '按下 l：CSPLIT 拿到 DATA0 8 B → DMA 写 kbd->new，qTD 写回 Active=0（IOC）→ USBINT',
           'xhci': '按下 l：DATA0 8 B → DMA 写 kbd->new，主控写 Transfer Event（Success）→ 中断'}[h],
          'DATA0/1 的翻转由主控记在 ' + {'ohci': 'ED 的 toggleCarry 位', 'ehci': 'QH overlay 的 dt 位', 'xhci': 'EP Context 里'}[h] + '，HCD 不用管。',
          ['（主控硬件在做）'], ['// 键盘 report：', '00 00 0f 00 00 00 00 00   // 0x0f = l', '// 主控：DMA 8 字节 → kbd->new', '// 然后：' + wb],
          *wb_ops('d_k', 'kbd', '8 B'), ('f', 4, 'kbd->new[8]：00 00 0f 00 00 00 00 00'),
          arrows=[('dev.t:0.7', 'hc.b:0.7', 'DATA0 8 B', ORA), wb_arrow('d_k', wb)], hl=['dev']),
        S({'ohci': 'ohci_irq：WDH → update_done_list → takeback_td → finish_urb → giveback(K, 0)：在中断里直接调 usb_kbd_irq',
           'ehci': 'ehci_irq → ehci_work → scan_intr → qh_completions → ehci_urb_done → giveback(K, 0)：排进 BH',
           'xhci': 'xhci_irq → handle_tx_event → process_bulk_intr_td → finish_td → giveback(K, 0)：排进 BH'}[h],
          giveback_sub.replace('status 定为 0。', 'status = 0、actual_length = 8。'), [ctx_irq] + find[1:], find_code,
          *gone_ops('d_k'), ('tok', 'kbd', cbp, '0 · 等 BH' if bh else '0 · 回调中', 'b'),
          ('f', 1, 'kbd->irq：status 0，actual_length 8'),
          arrows=[('hc.t', 'irq.r', irqname, RED), ('irq.r:0.3', f'{cbp}.b:0.25', 'giveback(K, 0)：摘下 urb_list', BLUE, (380, GBC - 6) if bh else None)], hl=['irq']),
    ]
    if bh:
        s5.append(S('BH（softirq）：usb_giveback_urb_bh → __usb_hcd_giveback_urb → urb->complete = usb_kbd_irq',
                    '中断 URB 走 high_prio_bh（system_bh_highpri_wq），延迟比普通 URB 小。',
                    ['softirq → system_bh_highpri_wq', '  → usb_giveback_urb_bh()', '    → __usb_hcd_giveback_urb(urb)', '      → usb_kbd_irq(urb)'],
                    ['__usb_hcd_giveback_urb(urb):', '  if (urb->unlinked)  status = urb->unlinked;   // 这次 0', '  urb->status = status;',
                     '  urb->complete(urb);          // usb_kbd_irq', '  usb_anchor_resume_wakeups(urb);', '  atomic_dec(&urb->use_count);'],
                    ('tok', 'kbd', 'cb', '0 · 回调中', 'b'),
                    arrows=[('bh.r:0.85', 'cb.b:0.3', 'BH：调 complete()', BLUE)], hl=['bh']))
    s5.append(S('usb_kbd_irq：status 0 → input_report_key(KEY_L) … input_sync → resubmit：usb_submit_urb(urb, GFP_ATOMIC)，K 回到键盘端点',
                '回调在' + ('硬中断' if not bh else ' softirq ') + '里跑完，没有排工作队列。对照本项目：usbkbd_irq_complete 把活交给 usbkbd_wq 的 rx_work，在线程里再提交。',
                ([ctx_irq + ' → … → finish_urb()'] if not bh else ['softirq → usb_giveback_urb_bh()']) +
                ['  → usb_kbd_irq(urb)', '    → input_report_key(kbd->dev, KEY_L, 1)', '    → input_sync(kbd->dev)',
                 '    → usb_submit_urb(urb, GFP_ATOMIC)', '      → ' + enq.split('：')[0]],
                ['switch (urb->status) {', 'case 0: break;                       // 成功', 'case -ECONNRESET: case -ENOENT: case -ESHUTDOWN: return;',
                 'default: goto resubmit;              // 其他错误', '}', 'for (i = 0; i < 8; i++) input_report_key(…);  input_sync(…);',
                 'resubmit:', '  i = usb_submit_urb(urb, GFP_ATOMIC);'],
                ('tok', 'kbd', 'kep', '-EINPROGRESS', 'r'), ('d', 'd_k', 'kq', d_new, 'r', 'kbd'),
                ('f', 1, 'kbd->irq：-EINPROGRESS（已重提交）'), ('f', 3, '/dev/input/event0：KEY_L 按下'),
                arrows=[('cb.b:0.3', 'kep.t:0.3', 'resubmit K', BLUE), ('kep.b@760', 'kq.t@760', enq_short, BLUE)]))
    st.append(s5)
    # ---- step 6
    err = {'ohci': '-ETIME', 'ehci': '-EPROTO', 'xhci': '-EPROTO'}[h]
    if h == 'xhci':
        e_ops = [('d', 'd_k', 'kq', '已执行 · 端点 Halted', 'g', 'kbd'), ('d', 'd_ev', 'dn', 'USB Transaction Error', 'o', 'kbd')]
    else:
        e_ops = [('d', 'd_k', 'dn' if h == 'ohci' else 'kq', {'ohci': 'CC=5 · ED.H=1', 'ehci': 'Halted · XactErr'}[h], 'o', 'kbd')]
    unl_txt = {'ohci': 'ohci_urb_dequeue → start_ed_unlink：ED 从 int_table 摘下，等下一个 SF（帧开始）中断',
               'ehci': 'ehci_urb_dequeue → start_unlink_intr：QH 从帧表摘下，hrtimer 等约 1.1 ms 让主控放手',
               'xhci': 'xhci_urb_dequeue → Command Ring 放 Stop Endpoint，敲 DB[0]'}[h]
    s6 = [
        S({'ohci': '拔掉键盘：主控下次问键盘没人回，连错 3 次 → TD 写回 CC=5（DeviceNotResponding），ED 置 Halted，TD 进 Done 队列',
           'ehci': '拔掉键盘：split 事务出错（XactErr），qTD 的 CERR 从 3 数到 0 → Halted → USBERRINT',
           'xhci': '拔掉键盘：主控写 Transfer Event（USB Transaction Error），键盘端点进 Halted'}[h],
          '键盘每 8 ms 被问一次，Hub 要几十到几百 ms 才被问一次：几乎总是键盘端点先报错。' +
          ('ehci 的 qh_completions 还会先自己重试几次（QH_XACTERR_MAX），仍然错才交上去。' if h == 'ehci' else ''),
          ['（主控硬件在做）'], ['// 设备不在了：IN 发出去没有任何回应', {'ohci': '// 3 次超时 → td->CC = DEVICE_NOT_RESPONDING (5)',
                                                       'ehci': '// 每次超时 CERR--，到 0 → token: Halted | XactErr',
                                                       'xhci': '// 完成码 = USB Transaction Error'}[h],
                                         {'ohci': '// ed->HeadP |= H（端点停住）', 'ehci': '// QH overlay 也停住', 'xhci': '// 端点状态 → Halted'}[h]],
          *e_ops, ('f', 2, 'Hub 口 3：已断开（Hub 还没被问到）'),
          arrows=[('hc.b:0.3', 'dev.t:0.3', 'IN → 没有回应', ORA), wb_arrow('d_k', '写回错误', RED)], hl=['dev']),
        S(f'giveback(K, {err}) → usb_kbd_irq：default → goto resubmit，K 又挂回端点（每 8 ms 再错一次，直到 hub_wq 处理断开）',
          {'ohci': 'OHCI 的 td_done 用 cc_to_error[] 把 CC 换成 errno；ED 的 Halted 位由 HCD 收尾时清掉，再提交才能跑。',
           'ehci': 'XactErr 换成 -EPROTO；QH 停住后由 HCD 收尾再放行。',
           'xhci': 'Transaction Error 换成 -EPROTO；端点 Halted 要 HCD 发 Reset Endpoint 命令后才能继续。'}[h],
          ([ctx_irq] + find[1:3] if not bh else ['softirq → usb_giveback_urb_bh()']) + ['  → usb_kbd_irq(urb)   status = ' + err,
                                                                                      '    → default: goto resubmit', '    → usb_submit_urb(urb, GFP_ATOMIC)'],
          ['switch (urb->status) {', 'case 0: break;', 'case -ECONNRESET: case -ENOENT: case -ESHUTDOWN: return;',
           f'default: goto resubmit;      // {err} 走这里', '}', 'resubmit:', '  usb_submit_urb(urb, GFP_ATOMIC);   // 设备已经不在了'],
          *gone_ops('d_k'), ('tok', 'kbd', 'kep', '-EINPROGRESS', 'r'), ('d', 'd_k', 'kq', d_new, 'r', 'kbd'),
          ('f', 1, f'kbd->irq：回调收到 {err}，又重提交'),
          arrows=[('hc.t', 'irq.r', irqname.replace('USBINT', 'USBERRINT'), RED), ('kep.b@760', 'kq.t@760', 'resubmit：' + enq_short, BLUE)],
          hl=['irq']),
        S('Hub 下一次被问：DATA 08 → hub_irq（同步骤 1，H 立刻重提交）→ kick_hub_wq → hub_event → port_event(3)：GET_STATUS = 未连接 → hub_port_connect → usb_disconnect',
          'hub_event 在 usb_hub_wq 线程里，可以睡眠；下面 usb_kill_urb 就是在这个线程里等。',
          ['kthread → worker_thread(usb_hub_wq)', '  → hub_event → port_event(hub, 3)', '    → hub_port_connect_change() → hub_port_connect()',
           '      → usb_disconnect(&port_dev->child)', '        → usb_disable_device(udev, 0)', '          → device_del(接口) → usb_kbd_disconnect()'],
          ['// usb_disable_device：先注销接口（驱动的 disconnect 在这里跑）', 'for (i = 0; i < nintf; i++)', '  device_del(&intf[i]->dev);   // → usb_kbd_disconnect',
           '// 然后才关端点：', 'usb_disable_device_endpoints(udev, 0);'],
          ('f', 2, 'Hub 口 3：hub_event 确认断开'),
          arrows=[('dev.t:0.7', 'hc.b:0.7', 'Hub：DATA 08', ORA), ('wq.b:0.5', 'dev.b:0.5', 'EP0：GET_STATUS(3) = 断开', ORA)], hl=['wq']),
        S('usb_kbd_disconnect → usb_kill_urb(kbd->irq)：reject++ → usb_hcd_unlink_urb(urb, -ENOENT) → ' + unl_txt,
          'K 还挂在 urb_list 上，status 仍是 -EINPROGRESS，只多了 urb->unlinked = -ENOENT。主控可能正在读这个描述符，HCD 必须等它确认放手才能交还；usb_kill_urb 在 wait_event 里睡，直到 use_count 归 0。',
          ['kthread → worker_thread(usb_hub_wq)', '  → … → usb_kbd_disconnect(intf)', '    → usb_kill_urb(kbd->irq)', '      → usb_hcd_unlink_urb(urb, -ENOENT)',
           '        → ' + unl_txt.split('：')[0], '      → wait_event(usb_kill_urb_queue, use_count == 0)'],
          ['void usb_kill_urb(struct urb *urb)', '{', '  atomic_inc(&urb->reject);        // 之后的 submit 都会失败',
           '  usb_hcd_unlink_urb(urb, -ENOENT); // → urb->unlinked = -ENOENT', '  wait_event(usb_kill_urb_queue,', '             atomic_read(&urb->use_count) == 0);',
           '  atomic_dec(&urb->reject);', '}'],
          ('tok', 'kbd', 'unl', 'unlink 中', 'o'),
          *([('d', 'd_cmd', 'sch', 'Stop Endpoint', 'b', None)] if xcmd else []),
          ('note', 'kq', {'ohci': 'ED 已摘出 int_table，等 SF', 'ehci': 'QH 已摘出帧表，等 hrtimer', 'xhci': '等 Stop Endpoint 完成'}[h]),
          ('f', 1, 'kbd->irq：unlinked = -ENOENT，use_count 1'),
          arrows=[('kep.b:0.5', 'unl.b:0.4', 'usb_kill_urb → unlink(-ENOENT)', ORA, (760, BY + PH + 9))] +
          ([('unl.b:0.6', 'cmd.r', 'Stop Endpoint · DB[0]', BLUE, (1060, GBC))] if xcmd else [('unl.b:0.6', 'kq.t:0.75', unl_txt.split('：')[0].split(' → ')[1], BLUE)]),
          hl=['wq']),
        S({'ohci': 'SF 中断：ohci_irq → ohci_work → finish_unlinks：TD 摘下 → finish_urb → giveback：status = urb->unlinked = -ENOENT → usb_kbd_irq 直接 return',
           'ehci': 'hrtimer 到期：ehci_handle_intr_unlinks → end_unlink_intr → qh_completions → ehci_urb_done → giveback(-ENOENT) → BH → usb_kbd_irq 直接 return',
           'xhci': 'Stop Endpoint 完成 → xhci_handle_cmd_stop_ep → xhci_invalidate_cancelled_tds → Set TR Dequeue 越过 TD → giveback(-ENOENT) → BH → usb_kbd_irq return'}[h],
          'Linux 的 kill 会调用回调：__usb_hcd_giveback_urb 里 status = urb->unlinked = -ENOENT，回调看到它就不再提交；use_count 归 0，唤醒 usb_kill_urb。对照本项目：dwc2_kill_urb 直接置 URB_KILLED，不调回调。',
          {'ohci': ['ohci_irq()  SF', '  → ohci_work() → finish_unlinks()', '    → finish_urb(ohci, urb, 0)', '      → usb_hcd_giveback_urb()   status ← unlinked',
                    '        → usb_kbd_irq(urb)   -ENOENT → return', '（hub_wq 线程里：wait_event 醒来）'],
           'ehci': ['hrtimer → ehci_handle_intr_unlinks()', '  → end_unlink_intr(ehci, qh)', '    → qh_completions() → ehci_urb_done()',
                    'softirq → usb_giveback_urb_bh()', '  → usb_kbd_irq(urb)   -ENOENT → return', '（hub_wq 线程里：wait_event 醒来）'],
           'xhci': ['xhci_irq → handle_cmd_completion()', '  → xhci_handle_cmd_stop_ep() → xhci_invalidate_cancelled_tds()',
                    '  → (Set TR Deq 完成) xhci_handle_cmd_set_deq()', '    → xhci_giveback_invalidated_tds() → giveback',
                    'softirq → usb_kbd_irq(urb)   -ENOENT → return', '（hub_wq 线程里：wait_event 醒来）']}[h],
          ['__usb_hcd_giveback_urb(urb):', '  if (unlikely(urb->unlinked))', '    status = urb->unlinked;        // -ENOENT', '  urb->status = status;',
           '  urb->complete(urb);              // usb_kbd_irq：return', '  if (atomic_dec_return(&urb->use_count) == 0)',
           '    wake_up(&usb_kill_urb_queue);  // usb_kill_urb 返回'],
          *gone_ops('d_k'), *([('d', 'd_cmd', 'sch', 'Set TR Dequeue', 'b', None)] if xcmd else []),
          ('tok', 'kbd', 'kdrv', '-ENOENT 已收回', 'g'),
          ('note', 'kq', {'ohci': 'ED 已离开调度（ED_IDLE）', 'ehci': 'QH 已离开调度（QH_STATE_IDLE）', 'xhci': '端点已停 · Dequeue 越过被取消的 TD'}[h]),
          ('f', 1, 'kbd->irq：status -ENOENT，use_count 0'),
          arrows=[('hc.t', 'irq.r', {'ohci': 'SF 中断', 'ehci': '（hrtimer，不是主控中断）', 'xhci': '命令完成事件'}[h], RED),
                  ('unl.t:0.3', 'kdrv.b:0.8', 'giveback(-ENOENT)：回调不提交', GRAY)] if h != 'ehci' else
          [('unl.t:0.3', 'kdrv.b:0.8', 'giveback(-ENOENT)：回调不提交', GRAY)], hl=['irq'] if h != 'ehci' else []),
        S('usb_kill_urb 返回 → input_unregister_device（event0 消失）→ usb_kbd_free_mem → usb_free_urb(kbd->irq)：K 释放；之后 usb_disable_device 关端点' +
          {'ohci': '，键盘 ED 释放', 'ehci': '，键盘 QH 释放', 'xhci': '，xhci_free_dev 发 Disable Slot'}[h],
          'K 的一生：usb_alloc_urb（步骤 3）→ 若干圈 -EINPROGRESS / 回调 → -ENOENT → free。H 一直挂在 Hub 端点上，回到步骤 0。',
          ['kthread → worker_thread(usb_hub_wq)', '  → … → usb_kbd_disconnect(intf)', '    → input_unregister_device(kbd->dev)',
           '    → usb_kill_urb(kbd->led)', '    → usb_kbd_free_mem() → usb_free_urb(kbd->irq)', '  → usb_disable_device_endpoints()'],
          ['usb_kill_urb(kbd->irq);', 'input_unregister_device(kbd->dev);', 'usb_kill_urb(kbd->led);', 'usb_kbd_free_mem(dev, kbd);',
           '  // usb_free_urb(kbd->irq)：kref_put → kfree', 'kfree(kbd);'] +
          (['// 之后 xhci_free_dev → xhci_disable_slot(slot 3)'] if xcmd else []),
          ('tok', 'kbd', 'dead', '已释放', 'g'), *([('d', 'd_cmd', 'sch', 'Disable Slot', 'b', None)] if xcmd else []),
          ('cover', 'kq', {'ohci': '键盘的 ED 已释放', 'ehci': '键盘的 QH 已释放', 'xhci': 'Slot 3 已禁用（Disable Slot）'}[h]),
          ('f', 1, 'kbd->irq：已释放'), ('f', 3, '/dev/input/event0：已注销'), ('f', 4, 'kbd->new[8]：已释放'),
          arrows=[('kdrv.t:0.5', 'dead.t:0.5', 'usb_free_urb(K)', GRAY)]),
    ]
    st.append(s6)
    return st


def steps_dwc2():
    KW = 'kthread_entry → kworker(&{})'
    SUB, IDLE = 'SUBMITTED', 'IDLE'
    gb = ('bh.r:0.85', 'cb.b:0.3', 'kworker：giveback → complete()', BLUE)
    def up(label):                                # channel halts -> IRQ 9 (label left of the arrow, inside the strip)
        return ('hc.t@1120', 'irq9.b@1120', label, RED, (1112 - tw(label, 11) / 2 - 6, IRQY + 16))

    def q(lane, label):                           # IRQ 9 queues a work item into a lane
        xx = {'sys': 400, 'hub': 640}[lane]
        return ('irq9.t@%d' % xx, f'L_{lane}.b@{xx}', label, RED, (xx + tw(label, 11) / 2 + 12, IRQY + 16))

    def ch7(lane='hub'):
        return ('L_hub.b@552', 'hq.t@552', 'kworker 写通道 7 · CHENA', BLUE, (552, CY + 107))

    def ch6(lane):
        if lane == 'per':
            return ('L_per.b@804', 'kq.t@804', 'kworker 写通道 6 · CHENA', BLUE, (804, CY + 107))
        if lane == 'kbd':
            return ('L_kbd.b:0.3', 'kq.t:0.85', 'rx_start：写通道 6', BLUE, (930, CY + 107))
        return ('L_hub.b:0.85', 'kq.t:0.3', '→ rx_start：写通道 6', BLUE, (700, CY + 107))
    st = []
    st.append([
        S('起点：dwc2_hub_urb 是 SUBMITTED，记在 HCD 的 hub_interrupt_rx 里；通道 7 空闲，dwc2_hub_retry_work 挂在定时链表上',
          'dwc2 没有 urb->hcpriv，也没有主控能读的描述符：“队列”是 CPU 自己的数组和工作队列，主控只会执行 CPU 写进通道寄存器的一次事务。紫色虚线 = 工单 / 通道事务属于哪个 URB。',
          ['（没有线程在跑：所有 kworker 都 SLEEPING）'],
          ['static struct dwc2_hub_request {', '  struct urb *urb;          // = dwc2_hub_urb（令牌在这）', '  struct work_struct work;  // 中断时排进 dwc2_hub_wq',
           '  int active;               // 1 = HCD 正持有', '} hub_interrupt_rx;', 'static struct dwc2_interrupt_request interrupt_rx[4];',
           '  // urb · work · retry_work · pending · inflight · …'],
          ('tok', 'hub', 'hep', SUB, 'r'), ('d', 'w_hre', 'q_dl', '定时 · 26 tick 后到期', 'g', 'hub')),
        S('cpu0 时钟中断：workqueue_timer_tick 摘下到期的 dwc2_hub_retry_work → queue_work：挂到 dwc2_hub_wq 尾，wakeup(&dwc2_hub_wq)',
          '时钟中断不是线程，只做两件事：把到期工单从 delayed_head 摘下，排进目标队列并 wakeup。kworker 从 SLEEPING 变 RUNNABLE，'
          '但还没在跑，要等某个 CPU 的 scheduler 挑中它。26 tick ≈ 260 ms（Hub 的 bInterval 12 = 256 ms）。',
          ['cpu0：时钟中断 → timerintr()          timer.c:81', '  → workqueue_timer_tick()               workqueue.c:244',
           '    摘下 delayed_head 上到期的 retry_work', '    → queue_work(&dwc2_hub_wq, &retry_work.work)', '      挂到 wq->tail，wakeup(wq)'],
          ['// queue_work()                       workqueue.c:94', 'acquire(&wq->lock);', 'work->pending = 1;',
           'if(wq->tail) wq->tail->next = work;', 'else         wq->head = work;', 'wq->tail = work;',
           'wakeup(wq);           // kworker：SLEEPING → RUNNABLE', 'release(&wq->lock);'],
          ('d', 'w_hre', 'q_hub', '排队中 · 等 kworker', 'g', 'hub'),
          arrows=[('L_dl.b:0.2', 'L_hub.b:0.3', '到期 → queue_work', GREEN)]),
        S('cpu1 的 scheduler 挑中这个 kworker（RUNNABLE → RUNNING）：从 wq->head 摘下工单 → dwc2_hub_retry_worker → dwc2_hub_interrupt_start 写通道 7',
          'kworker 的循环：取 head、pending = 0、running = 1、放锁、调 func(work)。哪个 CPU 抢到不固定，图里只是一例。'
          '通道 7 的寄存器每次都由 CPU 重写。',
          ['cpu1：scheduler() → pick_next() → swtch', 'kworker(&dwc2_hub_wq)                  workqueue.c:17',
           '  work = wq->head;  wq->head = work->next', '  → dwc2_hub_retry_worker()             dwc2.c:1183',
           '    → dwc2_hub_interrupt_start()        dwc2.c:1147'],
          ['// kworker 循环里：', 'while(wq->head == 0) sleep(wq, &wq->lock);', 'work = wq->head; wq->head = work->next;',
           'work->pending = 0; work->running = 1; release(&wq->lock);', 'work->func(work);   // dwc2_hub_retry_worker',
           '// → wr(HCSPLT(7), 0); wr(HCDMA(7), …); wr(HCTSIZ(7), …);', '//   wr(HCCHAR(7), … | CHENA);'],
          ('d', 'w_hre', 'q_hub', '已出队 · kworker 在跑', 'b', 'hub'), ('d', 'd_h', 'hq', 'CHENA=1 · 发 IN', 'r', 'hub'),
          arrows=[ch7()]),
        S('通道 7 发 IN → Hub 回 NAK（口没变化）→ HCINT7 = NAK → IRQ 9：dwc2_irq 把 hub_interrupt_rx.work 排进 dwc2_hub_wq',
          '上一拍的 kworker 做完 func 回到循环顶部，head 为空，又 sleep(wq)；这次 queue_work 再把它 wakeup 成 RUNNABLE。'
          'NAK 也要中断 CPU；OHCI / EHCI / xHCI 这一步由主控自己吸收，CPU 什么都不知道。',
          ['IRQ 9 → dwc2_irq()                               dwc2.c:2008', '  HAINT bit 7 → HAINTMSK &= ~b7',
           '  → queue_work(&dwc2_hub_wq, &hub_interrupt_rx.work)'],
          ['if(channels & (1U << 7))', '  queue_work(&dwc2_hub_wq, &hub_interrupt_rx.work);'],
          ('d', 'w_hre', None), ('d', 'd_h', 'hq', 'HCINT7 = NAK', 'o', 'hub'), ('d', 'w_hub', 'q_hub', '排队中 · 等 kworker', 'g', 'hub'),
          arrows=[('hc.r:0.4', 'dev.l:0.4', 'IN', ORA), ('dev.l:0.7', 'hc.r:0.7', 'NAK', RED), up('IRQ 9：HCINT7 = NAK'),
                  q('hub', 'queue_work(hub_interrupt_rx.work)')], hl=['irq9']),
        S('kworker：dwc2_hub_urb_work → NAK 不算完成，返回 -2，不 giveback；放开通道 7，mod_delayed_work(retry, 26)',
          '令牌留在 hub_interrupt_rx（仍 SUBMITTED），complete 不会被调用。空闲时就这样每 ~260 ms 一圈：定时器 → kworker → 通道 → IRQ → kworker。',
          [KW.format('dwc2_hub_wq'), '  → dwc2_hub_urb_work(work)                      dwc2.c:1284', '    req = container_of(work, …, work)',
           '    → dwc2_hub_interrupt_complete(req->urb) = -2', '      → mod_delayed_work(&dwc2_hub_wq, &dwc2_hub_retry_work, 26)'],
          ['struct dwc2_hub_request *req = (void *)((char *)work -', '    offsetof(struct dwc2_hub_request, work));', 'if(intr & HCINT_NAK){',
           '  mod_delayed_work(&dwc2_hub_wq, &dwc2_hub_retry_work, 26);', '  return -2;                           // 不 giveback', '}'],
          ('d', 'w_hub', 'q_hub', '已出队 · kworker 在跑', 'b', 'hub'), ('d', 'd_h', None), ('d', 'w_hre', 'q_dl', '定时 · 26 tick', 'g', 'hub'),
          ('note', 'hep', 'active = 1 · retry 计时中'),
          arrows=[('L_hub.b:0.3', 'L_dl.b:0.2', 'mod_delayed_work(26)', GREEN)]),
    ])
    st.append([
        S('插上键盘：Hub 在口 3 置“连接”和“连接变化”位，状态端点位图 = 0x08。要等通道 7 下一次来问',
          'USB 设备不能主动说话：Hub 把变化记在状态端点里，等主机的 IN。',
          ['（kworker 都睡着；定时链表上 retry_work 在倒数）'], ['// Hub 内部：wPortStatus(3) |= CONNECTION', '//           wPortChange(3) |= C_CONNECTION',
                                                               '//           状态端点位图 = 0x08（bit 3 = 口 3）'],
          ('f', 2, 'Hub 口 3：已连接，变化位待读'), hl=['dev']),
        S('260 ms 后：retry → 通道 7 再发 IN → Hub 回 DATA 08 → DMA 写 dwc2_hub_status → XFERCOMPL → IRQ 9 → queue_work(hub_interrupt_rx.work)',
          '通道 7 真正完成了一次传输，但令牌还在 HCD 手里，要等 kworker 来交接。结果只在 HCINT7 / HCTSIZ7 里，内存里没有完成记录。',
          ['时钟 → kworker(&dwc2_hub_wq) → dwc2_hub_retry_worker()', '  → dwc2_hub_interrupt_start()   CHENA',
           'IRQ 9 → dwc2_irq()', '  → queue_work(&dwc2_hub_wq, &hub_interrupt_rx.work)'],
          ['// HCINT7 = XFERCOMPL | CHHLTD | ACK', '// dwc2_hub_status[0] = 0x08'],
          ('d', 'w_hre', None), ('d', 'd_h', 'hq', 'XFERCOMPL · 1 B', 't', 'hub'), ('d', 'w_hub', 'q_hub', '排队中 · 等 kworker', 'g', 'hub'),
          arrows=[('dev.l:0.7', 'hc.r:0.7', 'DATA 08', ORA), up('IRQ 9：XFERCOMPL'),
                  q('hub', 'queue_work(hub_interrupt_rx.work)')], hl=['irq9']),
        S('kworker：dwc2_hub_urb_work → 返回 1 → usb_hcd_giveback_urb：SUBMITTED → IDLE（completing = 1），同一线程里调 dwc2_hub_urb_complete',
          'giveback 是 HCD 交还令牌的唯一出口：先改状态，再调回调。dwc2 的回调在 kworker 线程里跑（Linux 在硬中断或 BH 里）。',
          [KW.format('dwc2_hub_wq'), '  → dwc2_hub_urb_work(work)                      dwc2.c:1284', '    → dwc2_hub_interrupt_complete() = 1',
           '    → usb_hcd_giveback_urb(urb, 0, 1)            usb.c:236', '      → dwc2_hub_urb_complete(urb)   ← 断点 ①'],
          ['urb->status = status; urb->actual_length = actual_length;', 'urb->state = URB_IDLE;   // 令牌回到驱动', 'urb->completing = 1;',
           'release(&urb->lock);', 'complete(urb);           // dwc2_hub_urb_complete'],
          ('d', 'w_hub', 'q_hub', '已出队 · kworker 在跑', 'b', 'hub'), ('d', 'd_h', None), ('tok', 'hub', 'cb', 'IDLE·回调中', 'b'),
          ('note', 'hep', '空 · urb 已交还（active = 0）'), ('f', 0, 'dwc2_hub_urb：IDLE · completing'),
          arrows=[gb], hl=['bh']),
        S('dwc2_hub_urb_complete：changes = 08 → queue_work(&dwc2_hub_wq, &dwc2_hub_event_work)，不重新提交',
          'event_work 排在同一条 dwc2_hub_wq 上：要等这个 kworker 从 func 返回、回到循环顶部才取到它（单线程，天然串行）。'
          'Linux 的 hub_irq 在回调里马上重提交；本项目把 Hub 的 URB 留在驱动手里（IDLE），等 hub_event 处理完再交出去。',
          [KW.format('dwc2_hub_wq'), '  → dwc2_hub_urb_work → usb_hcd_giveback_urb', '    → dwc2_hub_urb_complete(urb)',
           '      → queue_work(&dwc2_hub_wq, &dwc2_hub_event_work)'],
          ['for(i = 0; i < n; i++) changes |= dwc2_hub_status[i] << (i * 8);', 'if(changes != 0){',
           '  queue_work(&dwc2_hub_wq, &dwc2_hub_event_work);', '  return;              // 令牌不再交出', '}', 'usb_submit_urb(urb);   // changes == 0 才重新提交'],
          ('d', 'w_hub', None), ('d', 'w_ev', 'q_hub', '排队中 · 等 kworker', 'g', 'hub'), ('tok', 'hub', 'hdrv', IDLE, 'b'),
          ('f', 0, 'dwc2_hub_urb：IDLE · 驱动持有'),
          arrows=[('cb.l:0.85', 'hdrv.r:0.85', '回调返回：不提交', BLUE, (530, AY + PH + 9)), ('cb.b:0.7', 'L_hub.t:0.3', 'queue_work(event_work)', ORA)]),
    ])
    st.append([
        S('kworker：dwc2_hub_event_worker → 通道 0：GET_STATUS(3) → CLEAR_FEATURE(C_PORT_CONNECTION)',
          '控制传输在 kworker 里同步等完成，不用 URB（Linux 的 usb_control_msg 也是 URB）。Hub 的 URB 在驱动手里不动，event_worker 只读它的缓冲区。',
          [KW.format('dwc2_hub_wq'), '  → dwc2_hub_event_worker()   ← 断点 ②          dwc2.c:1795', '    → control(1, 0xa3, GET_STATUS, 0, 3, buf, 4)',
           '    → control(1, 0x23, CLEAR_FEATURE, C_PORT_CONNECTION, 3)'],
          ['n = dwc2_hub_urb->actual_length;          // 读令牌里的结果', 'changes = dwc2_hub_status[0];             // 0x08',
           'control(1, 0xa3, GET_STATUS, 0, 3, buf, 4);  // → 0x0101 0x0001', 'control(1, 0x23, CLEAR_FEATURE, C_PORT_CONNECTION, 3, …);'],
          ('d', 'w_ev', 'q_hub', '已出队 · kworker 在跑', 'b', 'hub'), ('f', 2, 'Hub 口 3：已连接（变化位已清）'),
          arrows=[('wq.b:0.5', 'dev.b:0.5', '通道 0：GET_STATUS(3) · CLEAR_FEATURE', ORA)], hl=['wq']),
        S('位图 0b0010 → 0b1010：reprobe。dwc2_hub_monitoring = 0，cancel_delayed_work_sync(retry)，HAINTMSK = 0，注销旧设备',
          '整棵树拆掉重建：interrupt_rx[] 全清，usbnet 也会重新枚举。',
          [KW.format('dwc2_hub_wq'), '  → dwc2_hub_event_worker()', '    dwc2_hub_monitoring = 0', '    → cancel_delayed_work_sync(&dwc2_hub_retry_work)',
           '    → usb_device_unregister(旧的子设备) · usbnet_detach()'],
          ['dwc2_hub_monitoring = 0;', 'cancel_delayed_work_sync(&dwc2_hub_retry_work);', 'wr(HAINTMSK, 0);', 'hub_interrupt_rx.active = 0;',
           'for(...) usb_device_unregister(&usb_hid_child[i]);'],
          ('f', 2, 'Hub 连接位图：0b0010 → 0b1010'), hl=['wq']),
    ])
    st.append([
        S('dwc2_init()：根口复位 → 枚举 Hub → 各口复位 → 键盘经 TT 枚举：GET_DESCRIPTOR · SET_ADDRESS 4 · SET_CONFIGURATION 1',
          '几百毫秒都在这个 kworker 里，控制传输全走通道 0（split）。',
          [KW.format('dwc2_hub_wq'), '  → dwc2_init()   （event_worker 尾调用）       dwc2.c:2177', '    → … 通道 0 控制传输（split）'],
          ['GET_DESCRIPTOR(设备, 8)  → mps0 = 8', 'SET_ADDRESS(4)', 'GET_DESCRIPTOR(设备, 18) → 2a7a:8a47',
           'GET_DESCRIPTOR(配置, 59) → HID boot 键盘 · EP1 IN · bInterval 10', 'SET_CONFIGURATION(1)'],
          ('f', 2, 'Hub 口 3：已复位，键盘地址 4'),
          arrows=[('wq.b:0.5', 'dev.b:0.5', '通道 0：复位 → 枚举 → SET_ADDRESS 4', ORA)], hl=['wq']),
        S('dwc2_publish_hid → usb_device_register → bind → usbkbd_probe：usb_alloc_urb() 生出 K（IDLE），usb_fill_int_urb',
          '新 URB 从 slab urb_cache 分配，状态 IDLE，归 usbkbd。fill 只在 IDLE 时允许。',
          [KW.format('dwc2_hub_wq'), '  → dwc2_init() → dwc2_publish_hid(4, 8, …)     dwc2.c:2082', '    → usb_device_register → device_register → bind()',
           '      → usbkbd_probe(udev)   ← 断点 ③            usbkbd.c:277', '        → usb_alloc_urb()                        usb.c:160'],
          ['kbd = kalloc();', 'kbd->input = input_allocate_device();', 'kbd->irq_urb = usb_alloc_urb();   // state = URB_IDLE',
           'init_work(&kbd->rx_work, usbkbd_rx_work);', 'input_register_device(kbd->input);   // event0',
           'usb_fill_int_urb(kbd->irq_urb, udev, 1,', '                 kbd->report, 8, usbkbd_irq_complete, kbd, 10);'],
          ('tok', 'kbd', 'kdrv', IDLE, 'b'), ('f', 1, 'kbd->irq_urb：IDLE · usbkbd 持有'), ('f', 3, '/dev/input/event0：已注册'),
          ('d', 'w_ev', 'q_hub', '已出队 · kworker 在跑', 'b', 'kbd'),
          arrows=[('wq.r:0.5', 'kdrv.b:0.3', 'usbkbd_probe → usb_alloc_urb', PUR)], hl=['wq']),
        S('usb_submit_urb：IDLE → SUBMITTED → dwc2_submit_urb 记进 interrupt_rx[0]（pending）→ schedule → rx_start 写 HCSPLT6 / HCDMA6 / HCTSIZ6 / HCCHAR6，通道 6 发 SSPLIT',
          'usbkbd 在 probe 里就提交（Linux 的 usbkbd 等 open 才提交）。usb.c 先改状态再调 ops->submit_urb；通道 6 一次只服务一个中断端点。',
          [KW.format('dwc2_hub_wq'), '  → … → usbkbd_probe(udev)', '    → usb_submit_urb(kbd->irq_urb)               usb.c:203',
           '      → dwc2_submit_urb(urb)                     dwc2.c:1302', '        → dwc2_interrupt_schedule_locked()       dwc2.c:996',
           '          → dwc2_interrupt_rx_start()            dwc2.c:932'],
          ['urb->state = URB_SUBMITTED;       // usb_submit_urb', '// dwc2_submit_urb：', 'req->urb = urb;  req->pending = 1;',
           '// schedule：req->pending = 0; req->inflight = 1;', 'wr(HCSPLT(6), SPLTENA | HUBADDR(2) | PRTADDR(3));', 'wr(HCDMA(6), DWC2_DMA_BUS(kbd->report));',
           'wr(HCTSIZ(6), XFERSIZE(8) | PKTCNT(1) | PID(dt));', 'wr(HCCHAR(6), ... | CHENA);'],
          ('tok', 'kbd', 'kep', SUB, 'r'), ('note', 'kep', 'inflight = 1 · 通道 6 在做'), ('d', 'd_k', 'kq', 'SSPLIT · CHENA=1', 'r', 'kbd'),
          ('f', 1, 'kbd->irq_urb：SUBMITTED · HCD 持有'),
          arrows=[('kdrv.b:0.25', 'kep.t:0.65', 'usb_submit_urb：IDLE → SUBMITTED', BLUE), ch6('hub')]),
        S('probe 返回 → dwc2_start_hub_monitor()：重新 fill Hub URB，monitoring = 1，mod_delayed_work(retry, 26)',
          'Hub 的令牌还在驱动手里（IDLE）：fill 完不立刻提交，等 26 tick 后由 retry_worker 提交。event_worker 返回，kworker 去睡。',
          [KW.format('dwc2_hub_wq'), '  → dwc2_init()', '    → dwc2_start_hub_monitor()                   dwc2.c:1757',
           '      → mod_delayed_work(&dwc2_hub_wq, &dwc2_hub_retry_work, 26)'],
          ['usb_fill_int_urb(dwc2_hub_urb, &dwc2_root_hub, ep,', '                 dwc2_hub_status, 1, dwc2_hub_urb_complete, 0, 12);',
           'dwc2_hub_monitoring = 1;', 'mod_delayed_work(&dwc2_hub_wq, &dwc2_hub_retry_work, 26);'],
          ('d', 'w_ev', None), ('d', 'w_hre', 'q_dl', '定时 · 26 tick', 'g', 'hub'), ('note', 'hep', '空 · 等 retry 提交'),
          arrows=[('L_hub.b:0.3', 'L_dl.b:0.2', 'mod_delayed_work(26)', GREEN)]),
    ])
    st.append([
        S('SSPLIT ACK → 中断里发 CSPLIT（rx_irq_fast）→ 键盘回 NAK → HCINT6 = NAK → IRQ 9：schedule_work(&interrupt_rx[0].work) 排进 system_wq',
          '一次 split 的 NAK 要中断两次。system_wq 有 4 个 kworker 睡在同一个 chan 上，wakeup 把 4 个都叫醒，先抢到锁的那个取走工单。',
          ['IRQ 9 → dwc2_irq()                               dwc2.c:2008', '  → dwc2_interrupt_rx_irq_fast()   SSPLIT ACK：写 CSPLIT',
           'IRQ 9 → dwc2_irq()   NAK', '  → schedule_work(&ch6_req->work)   = queue_work(&system_wq, …)'],
          ['if(split && (intr & HCINT_ACK) && !complete_split){', '  wr(HCSPLT(6), rd(HCSPLT(6)) | COMPSPLT);   // CSPLIT', '  wr(HCCHAR(6), … | CHENA);  return;', '}',
           'if((channels & (1U << 6)) && ch6_req)', '  schedule_work(&ch6_req->work);'],
          ('d', 'd_k', 'kq', 'HCINT6 = NAK', 'o', 'kbd'), ('d', 'w_k6', 'q_sys', '排队中 · 等 kworker', 'g', 'kbd'),
          arrows=[('hc.r:0.4', 'dev.l:0.4', 'S/CSPLIT', ORA), ('dev.l:0.7', 'hc.r:0.7', 'NAK', RED),
                  up('IRQ 9（ACK、NAK 各一次）'), ('irq9.b@880', 'kq.t@880', '快路径：写 CSPLIT', BLUE, (880 - tw('③ 快路径：写 CSPLIT', 11) / 2 - 6, IRQY + 16)), q('sys', 'schedule_work(interrupt_rx[0].work)')],
          hl=['irq9']),
        S('system_wq 的 kworker：dwc2_interrupt_urb_work → NAK → 放开通道 6 → mod_delayed_work(&dwc2_periodic_wq, &retry_work, 1)',
          '返回 -2，不 giveback：令牌留在 interrupt_rx[0]（仍 SUBMITTED），等 bInterval = 10 ms 后再问。',
          [KW.format('system_wq') + '  #1', '  → dwc2_interrupt_urb_work(work)                dwc2.c:1518', '    → dwc2_interrupt_rx_complete(req) = -2       dwc2.c:1393',
           '      → mod_delayed_work(&dwc2_periodic_wq, &retry_work, 1)'],
          ['if(intr & HCINT_NAK){', '  dwc2_interrupt_release_locked(req);   // inflight = 0', '  mod_delayed_work(&dwc2_periodic_wq, &req->retry_work, 1);',
           '  return -2;                           // 不 giveback', '}'],
          ('d', 'w_k6', 'q_sys', '已出队 · kworker 在跑', 'b', 'kbd'), ('d', 'd_k', None), ('d', 'w_kre', 'q_dl', '定时 · 1 tick', 'g', 'kbd'),
          ('note', 'kep', 'inflight = 0 · retry_work 计时'),
          arrows=[('L_sys.b:0.5', 'L_dl.b:0.2', 'mod_delayed_work(1)', GREEN)]),
        S('10 ms 后 tick：retry_work 进 dwc2_periodic_wq → kworker：dwc2_interrupt_retry_work → pending = 1 → schedule → 通道 6 再发 SSPLIT',
          '没人按键时就这样每 10 ms 一圈：IRQ → system_wq → 定时链表 → dwc2_periodic_wq → 写通道 6。令牌一直是 SUBMITTED，usbkbd 完全不知道。',
          ['时钟中断 → workqueue_timer_tick()', '  → queue_work(&dwc2_periodic_wq, &interrupt_rx[0].retry_work.work)', KW.format('dwc2_periodic_wq'),
           '  → dwc2_interrupt_retry_work(work)              dwc2.c:1368', '    → dwc2_interrupt_schedule_locked() → dwc2_interrupt_rx_start()'],
          ['if(req->urb && req->urb->dev && !req->inflight)', '  req->pending = 1;', 'dwc2_interrupt_schedule_locked();'],
          ('d', 'w_kre', 'q_per', '已出队 · kworker 在跑', 'b', 'kbd'), ('d', 'd_k', 'kq', 'SSPLIT · CHENA=1', 'r', 'kbd'), ('note', 'kep', 'inflight = 1'),
          arrows=[('L_dl.b:0.2', 'L_per.b:0.7', '到期 → queue_work', GREEN), ch6('per')]),
        S('同时 Hub 的 retry 到期：dwc2_hub_retry_worker → usb_submit_urb(dwc2_hub_urb)：IDLE → SUBMITTED → hub_interrupt_rx → 通道 7',
          'dwc2_submit_hub_urb：hub_interrupt_rx.urb = urb，active = 1，立刻写通道 7。Hub 这边回到步骤 0 的循环（之后不再画）。',
          [KW.format('dwc2_hub_wq'), '  → dwc2_hub_retry_worker()                      dwc2.c:1183', '    → usb_submit_urb(dwc2_hub_urb)               usb.c:203',
           '      → dwc2_submit_hub_urb()                    dwc2.c:1216', '        → dwc2_hub_interrupt_start()             dwc2.c:1147'],
          ['else if(dwc2_hub_monitoring && dwc2_hub_urb != 0)', '  resubmit = 1;', 'if(resubmit && usb_submit_urb(dwc2_hub_urb) < 0)',
           '  mod_delayed_work(&dwc2_hub_wq, &dwc2_hub_retry_work, 26);'],
          ('d', 'w_kre', None), ('d', 'w_hre', 'q_hub', '已出队 · kworker 在跑', 'b', 'hub'), ('tok', 'hub', 'hep', SUB, 'r'),
          ('d', 'd_h', 'hq', 'CHENA=1 · 发 IN', 'r', 'hub'), ('note', 'hep', 'active = 1'), ('f', 0, 'dwc2_hub_urb：SUBMITTED · HCD 持有'),
          arrows=[('L_dl.b:0.2', 'L_hub.b:0.3', '到期', GREEN), ('hdrv.b:0.3', 'hep.t:0.3', 'usb_submit_urb(H)', BLUE), ch7()]),
    ])
    st.append([
        S('按下 l：CSPLIT 拿到 DATA0 8 B → DMA 写进 kbd->report → HCINT6 = XFERCOMPL → IRQ 9 → schedule_work(&interrupt_rx[0].work)',
          '令牌还在 HCD 手里，数据已经在令牌的缓冲区里了。（Hub 那边照步骤 0 循环，这里起不再画它的工单和通道。）',
          ['IRQ 9 → dwc2_irq()', '  → schedule_work(&interrupt_rx[0].work)'],
          ['// HCINT6 = XFERCOMPL | ACK · HCTSIZ6 剩余 0', '// kbd->report = 00 00 0f 00 00 00 00 00'],
          ('d', 'w_hre', None), ('d', 'd_h', None), ('d', 'd_k', 'kq', 'XFERCOMPL · 8 B', 't', 'kbd'),
          ('d', 'w_k6', 'q_sys', '排队中 · 等 kworker', 'g', 'kbd'), ('f', 4, 'kbd->report[8]：00 00 0f 00 00 00 00 00'),
          arrows=[('dev.l:0.7', 'hc.r:0.7', 'DATA0 8 B', ORA), up('IRQ 9：XFERCOMPL'),
                  q('sys', 'schedule_work(interrupt_rx[0].work)')], hl=['irq9']),
        S('system_wq 的 kworker：dwc2_interrupt_urb_work → rx_complete = 8（读 HCTSIZ6、翻 DATA0/1、失效 cache）→ giveback：SUBMITTED → IDLE，调 usbkbd_irq_complete',
          '长度要 CPU 从 HCTSIZ6 的剩余量算，DATA0/1 也是 CPU 自己记、自己翻；回调和 HCD 代码在同一个 system_wq 线程里。',
          [KW.format('system_wq') + '  #2', '  → dwc2_interrupt_urb_work(work)                dwc2.c:1518', '    → dwc2_interrupt_rx_complete() = 8',
           '    → usb_hcd_giveback_urb(urb, 0, 8)            usb.c:236', '      → usbkbd_irq_complete(urb)                 usbkbd.c:260'],
          ['len = 8 - (rd(HCTSIZ(6)) & XFERSIZE_MASK);', 'req->data_toggle ^= 1;', 'cache_invalidate(kbd->report, 8);',
           'usb_hcd_giveback_urb(urb, 0, len);', '// → urb->state = URB_IDLE; completing = 1; complete(urb);'],
          ('d', 'w_k6', 'q_sys', '已出队 · kworker 在跑', 'b', 'kbd'), ('d', 'd_k', None), ('tok', 'kbd', 'cb', 'IDLE·回调中', 'b'),
          ('note', 'kep', 'inflight = 0 · urb 已交还'), ('f', 1, 'kbd->irq_urb：IDLE · completing'),
          arrows=[gb], hl=['bh']),
        S('usbkbd_irq_complete 只做一件事：queue_work(&usbkbd_wq, &kbd->rx_work)。令牌停在 usbkbd 手里（IDLE），通道 6 不再轮询',
          '回调里不处理按键、不重新提交：慢活交给 usbkbd_wq。对照 Linux：usb_kbd_irq 在回调里上报并重提交。',
          [KW.format('system_wq') + '  #2', '  → … → usbkbd_irq_complete(urb)', '    → queue_work(&usbkbd_wq, &kbd->rx_work)'],
          ['kbd->status = urb->status;', 'kbd->actual = urb->actual_length;', 'queue_work(&usbkbd_wq, &kbd->rx_work);'],
          ('d', 'w_rx', 'q_kbd', '排队中 · 等 kworker', 'g', 'kbd'), ('tok', 'kbd', 'kdrv', IDLE, 'b'),
          ('f', 1, 'kbd->irq_urb：IDLE · usbkbd 持有'),
          arrows=[('cb.r:0.85', 'kdrv.l:0.85', '回调返回', BLUE, (840, AY + PH + 9)), ('cb.b:0.7', 'L_kbd.t:0.5', 'queue_work(&usbkbd_wq, rx_work)', ORA)]),
        S('usbkbd_wq 的 kworker：usbkbd_rx_work → KEY_L → kbd_tty；末尾 usb_submit_urb(kbd->irq_urb) → interrupt_rx[0] → 通道 6',
          '一次按键，令牌转一圈。松开时还会再来一份全 0 报告，令牌再走一遍同样的路。',
          [KW.format('usbkbd_wq'), '  → usbkbd_rx_work(work)                         usbkbd.c:163', '    → input_report_key(kbd->input, KEY_L, 1) → kbd_tty()',
           '    → usb_submit_urb(kbd->irq_urb)               usbkbd.c:249', '      → dwc2_submit_urb → schedule → rx_start'],
          ['for(新出现的键) input_report_key(…, 1);', 'input_sync(kbd->input);', 'kbd_tty(kbd, c);   // → consoleintr(c)',
           'if(rearm && usb_submit_urb(kbd->irq_urb) < 0){ … }'],
          ('d', 'w_rx', 'q_kbd', '已出队 · kworker 在跑', 'b', 'kbd'), ('tok', 'kbd', 'kep', SUB, 'r'), ('d', 'd_k', 'kq', 'SSPLIT · CHENA=1', 'r', 'kbd'),
          ('note', 'kep', 'inflight = 1'), ('f', 1, 'kbd->irq_urb：SUBMITTED · HCD 持有'), ('f', 3, '/dev/input/event0：KEY_L 按下'),
          arrows=[('kdrv.b:0.25', 'kep.t:0.65', 'rx_work：usb_submit_urb', BLUE), ch6('kbd')]),
    ])
    st.append([
        S('拔掉键盘：通道 7 下一次 IN 拿到 08 → IRQ → hub_interrupt_rx.work → giveback → dwc2_hub_urb_complete → queue_work(event_work)',
          '和插入时（步骤 1）同一条路：Hub 的令牌回到驱动，event_work 排进 dwc2_hub_wq。',
          [KW.format('dwc2_hub_wq'), '  → dwc2_hub_urb_work → usb_hcd_giveback_urb', '    → dwc2_hub_urb_complete(urb)   ← 断点 ①',
           '      → queue_work(&dwc2_hub_wq, &dwc2_hub_event_work)'],
          ['changes = 0x08;', 'queue_work(&dwc2_hub_wq, &dwc2_hub_event_work);'],
          ('d', 'w_rx', None), ('tok', 'hub', 'hdrv', IDLE, 'b'), ('d', 'w_ev', 'q_hub', '排队中 · 等 kworker', 'g', 'hub'),
          ('note', 'hep', '空 · urb 已交还'), ('f', 0, 'dwc2_hub_urb：IDLE · 驱动持有'), ('f', 2, 'Hub 口 3：已断开，变化位待读'),
          arrows=[('dev.l:0.7', 'hc.r:0.7', 'DATA 08', ORA), up('IRQ 9'),
                  ('cb.b:0.7', 'L_hub.t:0.3', 'giveback → complete → queue_work(event)', ORA)], hl=['dev']),
        S('dwc2_hub_event_worker：GET_STATUS(3) = 没连接 → reprobe：HAINTMSK = 0，interrupt_rx[] 的 inflight / pending 清零（通道 6 静默）',
          '先让 HCD 停止产生中断，再调驱动的 remove：否则另一个 CPU 可能还在用旧 URB 走通道 6 的快路径。',
          [KW.format('dwc2_hub_wq'), '  → dwc2_hub_event_worker()   ← 断点 ②', '    wr(HAINTMSK, 0)', '    interrupt_rx[i].inflight = pending = 0'],
          ['acquire(&usb_lock);', 'wr(HAINTMSK, 0);', 'interrupt_rx_inflight = -1;', 'for(i…) interrupt_rx[i].inflight = interrupt_rx[i].pending = 0;',
           'release(&usb_lock);'],
          ('d', 'w_ev', 'q_hub', '已出队 · kworker 在跑', 'b', 'hub'), ('d', 'd_k', None), ('note', 'kep', 'inflight = pending = 0（已静默）'),
          ('f', 2, 'Hub 连接位图：0b1010 → 0b0010'),
          arrows=[('wq.b:0.5', 'dev.b:0.5', '通道 0：GET_STATUS(3) = 断开', ORA)], hl=['wq']),
        S('usb_device_unregister → usbkbd_remove → usb_kill_urb → dwc2_kill_urb：halt 通道 6、cancel retry_work / work、req->urb = 0 → URB_KILLED',
          '对照 Linux：usb_kill_urb 先 unlink、等主控放手，再以 -ENOENT 调回调。本项目这一步同步做完，回调不会被调用。',
          [KW.format('dwc2_hub_wq'), '  → dwc2_hub_event_worker()', '    → usb_device_unregister(&usb_hid_child[0])',
           '      → usbkbd_remove(udev)                      usbkbd.c:355', '        → usb_kill_urb(kbd->irq_urb) → dwc2_kill_urb()'],
          ['urb->killed = 1;                     // usb_kill_urb', 'udev->ops->kill_urb(urb);            // dwc2_kill_urb：',
           '  halt_channel(6); HAINTMSK &= ~b6;', '  cancel_delayed_work_sync(&req->retry_work);', '  cancel_work_sync(&req->work);',
           '  req->urb = 0;', 'urb->state = URB_KILLED;'],
          ('tok', 'kbd', 'dead', 'KILLED', 'g'), ('d', 'w_kre', None), ('note', 'kep', '空（urb = 0）'), ('f', 1, 'kbd->irq_urb：KILLED'),
          arrows=[('kep.t:0.3', 'dead.b:0.3', 'usb_kill_urb → KILLED（不调回调）', GRAY)]),
        S('cancel_work_sync(&kbd->rx_work) · input_unregister_device（event0 消失）· usb_free_urb：令牌回 slab',
          '键盘 URB 的一生：usb_alloc_urb（步骤 3）→ 若干圈 SUBMITTED / IDLE → KILLED → free。',
          [KW.format('dwc2_hub_wq'), '  → … → usbkbd_remove(udev)', '    → cancel_work_sync(&kbd->rx_work)', '    → input_unregister_device()',
           '    → usb_free_urb(kbd->irq_urb)                 usb.c:171'],
          ['cancel_work_sync(&kbd->rx_work);', 'input_unregister_device(kbd->input);', 'usb_free_urb(kbd->irq_urb);   // kmem_cache_free', 'kfree(kbd);'],
          ('tok', 'kbd', 'dead', '已释放', 'g'), ('f', 1, 'kbd->irq_urb：已释放'), ('f', 3, '/dev/input/event0：已注销'), ('f', 4, 'kbd->report[8]：—'),
          arrows=[('wq.r:0.5', 'dead.b:0.7', 'cancel rx_work · usb_free_urb', GRAY)]),
        S('dwc2_init() 重新枚举（没有键盘了）→ dwc2_start_hub_monitor()：fill Hub URB，retry 26 tick 后提交 → 回到步骤 0',
          'Hub 的令牌整个过程中只有这一个：每一代 Hub 都重新 fill，从不释放。',
          [KW.format('dwc2_hub_wq'), '  → dwc2_init()   （event_worker 尾调用）', '    → dwc2_start_hub_monitor()'],
          ['usb_fill_int_urb(dwc2_hub_urb, …, dwc2_hub_urb_complete, …);', 'dwc2_hub_monitoring = 1;',
           'mod_delayed_work(&dwc2_hub_wq, &dwc2_hub_retry_work, 26);'],
          ('d', 'w_ev', None), ('d', 'w_hre', 'q_dl', '定时 · 26 tick', 'g', 'hub'), ('note', 'hep', '空 · 等 retry 提交'),
          arrows=[('wq.b:0.5', 'dev.b:0.5', '通道 0：重新枚举（没有键盘）', ORA), ('L_hub.b:0.3', 'L_dl.b:0.2', 'mod_delayed_work(26)', GREEN)]),
    ])
    def run(lane, cpu, who=None):
        return [('th', lane, who or f'kworker RUN@cpu{cpu}', 'b'), ('cpu', cpu, 'RUNNING', 'kworker ' + LANE_NAME[lane], 'b')]

    def idle(cpu):
        return [('cpu', cpu, '空闲', 'scheduler() 轮询 proc[]', 'g')]

    def slp(lane):
        return [('th', lane, '4× SLEEPING' if lane == 'sys' else 'kworker SLEEPING', 'g')]

    def wake(lane):
        return [('th', lane, '4× RUNNABLE' if lane == 'sys' else 'kworker RUNNABLE', 'o')]
    irq = [('cpu', 0, '硬中断', 'IRQ 9 → dwc2_irq()', 'r')]
    tick = [('cpu', 0, '时钟中断', 'workqueue_timer_tick()', 'r')]
    sys2 = [('th', 'sys', '#1 RUN@cpu2', 'b'), ('cpu', 2, 'RUNNING', 'kworker #1 system_wq', 'b')]
    EXTRA = [
        ('cpu0 时钟中断', tick + wake('hub')),
        ('cpu1 的 scheduler', idle(0) + run('hub', 1)),
        ('通道 7 发 IN → Hub 回 NAK', slp('hub') + idle(1) + irq + wake('hub')),
        ('kworker：dwc2_hub_urb_work → NAK', idle(0) + run('hub', 1)),
        ('插上键盘', slp('hub') + idle(1) + [('d', 'w_hub', None)]),
        ('260 ms 后', irq + wake('hub')),
        ('kworker：dwc2_hub_urb_work → 返回 1', idle(0) + run('hub', 1)),
        ('probe 返回', slp('hub') + idle(1)),
        ('SSPLIT ACK', irq + wake('sys')),
        ('system_wq 的 kworker：dwc2_interrupt_urb_work → NAK', idle(0) + sys2),
        ('10 ms 后 tick', slp('sys') + idle(2) + run('per', 3) + [('d', 'w_k6', None)]),
        ('同时 Hub 的 retry 到期', slp('per') + idle(3) + run('hub', 1)),
        ('按下 l', slp('hub') + idle(1) + irq + wake('sys')),
        ('system_wq 的 kworker：dwc2_interrupt_urb_work → rx_complete', idle(0) + sys2),
        ('usbkbd_irq_complete 只做', wake('kbd')),
        ('usbkbd_wq 的 kworker', slp('sys') + idle(2) + run('kbd', 1) + [('d', 'w_k6', None)]),
        ('拔掉键盘', slp('kbd') + run('hub', 1)),
        ('dwc2_init() 重新枚举', slp('hub') + idle(1)),
    ]
    flat = [b for bl in st for b in bl]
    for pre, ops in EXTRA:
        hit = [b for b in flat if b['cap'].startswith(pre)]
        assert len(hit) == 1, pre
        hit[0]['ops'] += ops
    return st


INIT = {
    'dwc2': dict(f=['dwc2_hub_urb：SUBMITTED · HCD 持有', 'kbd->irq_urb：（还没分配）', 'Hub 口 3：空', '/dev/input/event0：—', 'kbd->report[8]：—'],
                 note={'hep': 'active = 1 · 等 retry 布防', 'kep': '空（还没有键盘）'}, cover={},
                 th={'sys': ['4× SLEEPING', 'g'], 'hub': ['kworker SLEEPING', 'g'], 'per': ['kworker SLEEPING', 'g'],
                     'kbd': ['kworker SLEEPING', 'g'], 'dl': ['cpu0 时钟中断来扫', 'g']},
                 cpu=[['空闲', 'scheduler() 轮询 proc[]', 'g'] for _ in range(4)]),
    'ohci': dict(cover={'kq': '键盘的 ED 还没建（首次 submit 时 ed_get）'}),
    'ehci': dict(cover={'kq': '键盘的 QH 还没建（首次 submit 时 qh_make）'}),
    'xhci': dict(cover={'kq': 'Slot 3 还没启用（没有 Device Context）'}),
}


INIT_F = ['hub->urb：-EINPROGRESS，挂在 Hub EP1 IN', 'kbd->irq：（还没分配）', 'Hub 口 3：空', '/dev/input/event0：—', 'kbd->new[8]：—']


def run_steps(h):
    steps = steps_for(h)
    assert len(steps) == len(STEP_TITLES[h])
    ini = INIT[h]
    st = dict(tok={'hub': [None, '', 'r'], 'kbd': [None, '', 'b']}, d={}, dorder=[], note=dict(ini.get('note', {})),
              f=list(ini.get('f', INIT_F)), cover=dict(ini.get('cover', {})),
              th=json.loads(json.dumps(ini.get('th', {}))), cpu=json.loads(json.dumps(ini.get('cpu', []))))
    beats = []
    for si, bl in enumerate(steps):
        for b in bl:
            for op in b['ops']:
                k = op[0]
                if k == 'tok':
                    st['tok'][op[1]] = [op[2], op[3], op[4]]
                elif k == 'd':
                    did = op[1]
                    if did in st['dorder']:
                        st['dorder'].remove(did)
                    if op[2] is None:
                        st['d'].pop(did, None)
                    else:
                        st['d'][did] = [op[2], op[3], op[4], op[5]]
                        st['dorder'].append(did)
                elif k == 'note':
                    st['note'][op[1]] = op[2]
                elif k == 'f':
                    st['f'][op[1]] = op[2]
                elif k == 'th':
                    st['th'][op[1]] = [op[2], op[3]]
                elif k == 'cpu':
                    st['cpu'][op[1]] = [op[2], op[3], op[4]]
                elif k == 'cover':
                    if op[2] is None:
                        st['cover'].pop(op[1], None)
                    else:
                        st['cover'][op[1]] = op[2]
            beats.append(dict(step=si, b=b, st=json.loads(json.dumps(st))))
    return beats


def build_beats(h):
    use_h(h)
    raw = run_steps(h)
    dids = list(DLABEL[h])
    out = []
    for bt in raw:
        st, bb = bt['st'], bt['b']
        tok = {}
        for tid in ('hub', 'kbd'):
            pl, s, c = st['tok'][tid]
            tok[tid] = [*(token_xy(tid, pl) if pl else (0, 0)), 1 if pl else 0, s, c, pl]
            if tw(s, 10.5) > TOKW - 36:
                warn('token text too wide: ' + s)
        cnt = {}
        dd = {}
        tethers = []
        for did in st['dorder']:
            col, s, c, urb = st['d'][did]
            i = cnt.get(col, 0)
            cnt[col] = i + 1
            x, y = desc_xy(h, col, i)
            dd[did] = [x, y, 1, s, c]
            if tw(s, 10) > dwidth(did) - 12:
                warn('desc text too wide: ' + s)
            if tw(DLABEL[h][did], 10.5) > dwidth(did) - 12:
                warn('desc label too wide: ' + DLABEL[h][did])
            if urb and tok[urb][2] and not did.startswith('w_'):
                tethers.append(tether_svg((x, y), dwidth(did), tok[urb][:2]))
        for did in dids:
            if did not in dd:
                dd[did] = [0, 0, 0, '', 'g']
        arrows = ''.join(tethers) + ''.join(arrow_svg(a[0], a[1], '①②③④⑤'[i] + ' ' + a[2], *a[3:]) for i, a in enumerate(bb['arrows']))
        out.append(dict(s=bt['step'], cap=bb['cap'], sub=bb['sub'], stack=bb['stack'], code=bb['code'], f=st['f'],
                        note=st['note'], cover=st['cover'], th=st['th'], cpu=st['cpu'], hl=bb['hl'], tok=tok, d=dd, arrows=arrows))
    # a hidden token waits where it was last seen (or first appears), so it fades in place
    for key, ids in (('tok', ('hub', 'kbd')), ('d', dids)):
        for tid in ids:
            seq = [b[key][tid] for b in out]
            for i, v in enumerate(seq):
                if not v[2]:
                    alt = next((x for x in reversed(seq[:i]) if x[2]), None) or next((x for x in seq[i:] if x[2]), None)
                    if alt:
                        v[0], v[1] = alt[0], alt[1]
    return out


# ------------------------------------------------------------------ dynamic layer (per beat)
NSTACK, NCODE = 7, 8


def wrap(s, size, maxw):
    out, cur = [], ''
    for ch in s:
        if tw(cur + ch, size) > maxw:
            cut = max(cur.rfind(c) for c in '，；：→ ')
            if cut > len(cur) * 0.6:
                out.append(cur[:cut + 1].rstrip())
                cur = cur[cut + 1:].lstrip()
            else:
                out.append(cur)
                cur = ''
        cur += ch
    return out + [cur]


def dyn_svg(h, beats, k):
    use_h(h)
    b = beats[k]
    d = []
    # highlight frames
    for key in b['hl']:
        x, y, w, hh = BOX[key]
        R(x - 2, y - 2, w + 4, hh + 4, 'none', HL, 9, 3.2, out=d)
    for key, s in b['cover'].items():
        cover_svg(h, key, s, d)
    for i, (state, detail, c) in enumerate(b['cpu']):
        fg, bg = DCOLS[c]
        y = R2 + 22 + i * 30
        R(240, y, 170, 27, bg, fg, 4, 1.3 if c != 'g' else 1, out=d)
        T(247, y + 12, f'cpu{i} · {state}', 10.5, fg, weight='bold', out=d)
        T(247, y + 24, detail, 9.2, INK if c != 'g' else MUTED, mono=True, out=d, maxw=158)
    for lane, (s, c) in b['th'].items():
        x, y, _, _ = BOX['L_' + lane]
        fg = DCOLS[c][0]
        T(x + 6, y + 30, s, 9.6, fg, mono=True, weight='bold' if c != 'g' else 'normal', out=d, maxw=110)
    # notes
    for key, s in b['note'].items():
        x, y, w, _ = BOX[key]
        if key in COLS:
            R(x + 6, CBOT - 27, w - 12, 20, '#fff', PUR, 10, 1, out=d)
            T(x + 14, CBOT - 13, s, 10.8, PUR, out=d, maxw=w - 24, weight='bold')
        else:
            T(x + 10, y + 54, s, 11, PUR, out=d, maxw=w - 16)
    d.append(b['arrows'])
    # chips
    xs = CHIPX
    for si in range(len(STEP_TITLES[h])):
        if si == b['s']:
            R(xs[si], CTRL_Y, 34, 30, BRN, BRN, 6, 1.2, out=d, extra=' pointer-events="none"')
            T(xs[si] + 17, CTRL_Y + 20, str(si), 14, '#fff', 'middle', 'bold', out=d)
    hx = HCHIPX[h]
    R(hx[0], CTRL_Y, hx[1], 30, TEAL, TEAL, 15, 1.2, out=d, extra=' pointer-events="none"')
    T(hx[0] + hx[1] / 2, CTRL_Y + 20, HNAME[h], 13.5, '#fff', 'middle', 'bold', out=d)
    same = [i for i, x in enumerate(beats) if x['s'] == b['s']]
    T(BEATNO_X, CTRL_Y + 20, f'{HNAME[h]} · 第 {k + 1} / {len(beats)} 拍 · 本步 {k - same[0] + 1} / {len(same)}', 13, MUTED, out=d)
    T(40, CTRL_Y + 54, f"步骤 {b['s']}：{STEP_TITLES[h][b['s']]}", 15.5, BRN, weight='bold', out=d)
    # panels
    y = INFO_Y + 24
    for ln in wrap(b['cap'], 14.5, 1395):
        T(54, y, ln, 14.5, INK, weight='bold', out=d)
        y += 21
    y += 3
    for ln in wrap(b['sub'], 12.3, 1395):
        T(54, y, ln, 12.3, MUTED, out=d)
        y += 18
    if y > INFO_Y + INFO_H + 4:
        warn('info box overflow: ' + b['cap'][:40])
    for i, s in enumerate(b['stack'][:NSTACK]):
        T(54, PAN_Y + 44 + i * 18, s, 11.2, INK, mono=True, out=d, maxw=500)
    if len(b['stack']) > NSTACK:
        warn('stack too long: ' + b['cap'][:30])
    for i, s in enumerate(b['code'][:NCODE]):
        T(582, PAN_Y + 44 + i * 17, s, 11, PUR, mono=True, out=d, maxw=520)
    if len(b['code']) > NCODE:
        warn('code too long: ' + b['cap'][:30])
    for i, s in enumerate(b['f']):
        T(1128, PAN_Y + 46 + i * 22, s, 11.8, INK, out=d, maxw=320)
    return ''.join(d)


# ------------------------------------------------------------------ band C: memory structures per HCD
def cell(x, y, w, h, s, fill='#fff', stroke=TEAL, size=10.5, col=INK, mono=True, bold=False, dash=False, out=None):
    R(x, y, w, h, fill, stroke, 3, 1, dash=dash, out=out)
    T(x + 6, y + h / 2 + size * 0.36, s, size, col, mono=mono, weight='bold' if bold else 'normal', maxw=w - 8, out=out)


def link(pts, col=TEAL, dash=False, out=None):
    d = 'M' + ' L'.join(f'{x:.1f},{y:.1f}' for x, y in pts)
    (out if out is not None else o).append(
        f'<path d="{d}" fill="none" stroke="{col}" stroke-width="1.3"' + (' stroke-dasharray="3 2"' if dash else '') +
        f' marker-end="url(#s{col[1:]})"/>')


def coltitle(key, title, col=TEAL):
    x, y, w, h = BOX[key]
    R(x, y, w, h, '#fff', col, 6, 1.4)
    T(x + 10, y + 18, title, 12.3, col, weight='bold', maxw=w - 14)


def slot(key, s='（描述符槽）'):
    x, y = COLS[key][0] + 10, SLOTY
    R(x, y, DW, DH, 'none', '#bfe3df', 4, 1, dash=True)
    T(x + DW / 2, y + 20, s, 10, '#9aa5b1', 'middle')


def fields(key, rows, y0=CY + 26, rh=22, hl=()):
    x, _, w, _ = BOX[key]
    for i, r in enumerate(rows):
        cell(x + 10, y0 + i * rh, w - 20, rh, r, fill=TEAL_BG if i in hl else '#fff')
    return y0


def foot(key, lines, y=CY + 240):
    x, _, w, _ = BOX[key]
    for i, s in enumerate(lines):
        T(x + 10, y + i * 15, s, 10.3, MUTED, maxw=w - 14)


def mem_ohci():
    coltitle('sch', 'HCCA（256 B）')
    x = 240
    rows = ['IntTable[0] → Hub ED', 'IntTable[1..7] → 0', 'IntTable[8] → 键盘 ED', 'IntTable[16] → 键盘 ED',
            'IntTable[24] → 键盘 ED', 'IntTable[31] → 0', 'FrameNo · DoneHead']
    for i, r in enumerate(rows):
        cell(x, CY + 26 + i * 21, 170, 21, r, fill=TEAL_BG if i == 6 else '#fff', size=10)
    foot('sch', ['每 1 ms 一帧，取', 'IntTable[FrameNo % 32]，', '沿 NextED 走完一串；', 'Hub ED 的 NextED → 键盘 ED'], y=CY + 190)
    for key, who, fa, nxt in (('hq', 'Hub', 'FA=2 · EN=1 · MPS=1', 'NextED → 键盘 ED'), ('kq', '键盘', 'FA=4 · EN=1 · MPS=8', 'NextED → 0')):
        coltitle(key, f'{who} 的 ED（EP1 IN）')
        bx = COLS[key][0]
        fields(key, [fa, 'HeadP → TD · H=0 C=0', 'TailP → dummy TD', nxt], hl=(1,))
        slot(key, '（TD 槽：HeadP 指着）')
        cell(bx + 10, CY + 172, DW, 26, 'dummy TD（空，TailP 指着）', fill=GRAY_BG, stroke=GRAY, size=10, col=GRAY)
        link([(bx + 6, CY + 59), (bx + 4, CY + 59), (bx + 4, SLOTY + 16), (bx + 9, SLOTY + 16)])
        link([(bx + 230, CY + 81), (bx + 234, CY + 81), (bx + 234, CY + 185), (bx + 207, CY + 185)])
        link([(bx + 100, SLOTY + DH), (bx + 100, CY + 171)], col=GRAY)
        T(bx + 106, CY + 169, 'NextTD', 9.5, GRAY, mono=True)
        foot(key, ['登记 = 新 TD 写进旧 dummy，', '再挂一个新 dummy 当 TailP（td_fill）'], y=CY + 222)
    coltitle('dn', 'Done 队列 · 控制链 / 批量链')
    cell(1168, CY + 26, 150, 24, 'HCCA.DoneHead →', fill=TEAL_BG, size=10.5, bold=True)
    for i in range(2):
        R(1168, CY + 62 + i * 38, DW, DH, 'none', '#bfe3df', 4, 1, dash=True)
    link([(1200, CY + 50), (1200, CY + 61)])
    T(1372, CY + 76, '新做完的在前，', 10, MUTED)
    T(1372, CY + 90, 'NextTD 倒序串', 10, MUTED)
    T(1168, CY + 154, 'HcControlHeadED', 9.8, INK, mono=True)
    T(1168, CY + 196, 'HcBulkHeadED', 9.8, INK, mono=True)
    for yy, chain in ((CY + 160, ['ED', 'TD', 'TD']), (CY + 202, ['ED', 'TD'])):
        xx = 1168
        for j, c in enumerate(chain):
            cell(xx, yy, 40, 20, c, size=10)
            if j < len(chain) - 1:
                link([(xx + 40, yy + 10), (xx + 54, yy + 10)])
            xx += 54
        T(xx + 4, yy + 14, '主控每帧剩余时间扫', 9.8, MUTED)
    foot('dn', ['主控做完一个 TD：写回 CC，挂到 DoneHead 前面；', '帧末把链头写进 HCCA.DoneHead，置 WDH 中断'], y=CY + 244)


def mem_ehci():
    coltitle('sch', '周期帧表（1024 项）')
    rows = ['frame[0] → Hub QH', 'frame[8] → 键盘 QH', 'frame[16] → 键盘 QH', 'frame[256] → Hub QH', 'frame[1023] → 键盘 QH',
            'PERIODICLISTBASE', 'FRINDEX（微帧号）']
    for i, r in enumerate(rows):
        cell(240, CY + 26 + i * 21, 170, 21, r, fill=TEAL_BG if i >= 5 else '#fff', size=10)
    foot('sch', ['每 125 µs 一个微帧，取', 'frame[FRINDEX / 8]；', 'S-mask 决定哪个微帧做；', 'Hub QH → 键盘 QH（慢在前）'], y=CY + 190)
    for key, who, a, m, nxt in (('hq', 'Hub', 'addr 2 · EP1 · 高速 · MPS 1', 'S-mask 01 · C-mask 00', 'Horizontal → 键盘 QH'),
                                ('kq', '键盘', 'addr 4 · EP1 · 全速 · MPS 8', 'S 01 · C 1c · Hub 2 口 3', 'Horizontal → T（终止）')):
        coltitle(key, f'{who} 的 QH' + ('（高速）' if key == 'hq' else '（split）'))
        bx = COLS[key][0]
        fields(key, [nxt, a, m, 'overlay · Next qTD →'], hl=(3,))
        slot(key, '（qTD 槽：overlay 指着）')
        cell(bx + 10, CY + 172, DW, 26, 'dummy qTD（Halt：主控停这）', fill=GRAY_BG, stroke=GRAY, size=10, col=GRAY)
        link([(bx + 6, CY + 103), (bx + 4, CY + 103), (bx + 4, SLOTY + 16), (bx + 9, SLOTY + 16)])
        link([(bx + 100, SLOTY + DH), (bx + 100, CY + 171)], col=GRAY)
        T(bx + 106, CY + 169, 'next', 9.5, GRAY, mono=True)
        foot(key, ['登记 = qtd_fill() + qh_append_tds()', '（dummy 法：新 qTD 换进旧 dummy）'], y=CY + 222)
    coltitle('dn', '无 Done 队列 · intr_qh_list · 异步环')
    T(1168, CY + 44, '做完的 qTD 只清 Active，留在 QH 上', 10.5, INK)
    T(1168, CY + 70, 'ehci->intr_qh_list（软件链，主控不读）', 10.3, PUR, mono=False, weight='bold')
    xx = 1168
    for j, c in enumerate(['head', 'Hub QH', '键盘 QH']):
        w = 48 if j == 0 else 76
        cell(xx, CY + 78, w, 22, c, fill=PUR_BG, stroke=PUR, size=10)
        if j < 2:
            link([(xx + w, CY + 89), (xx + w + 14, CY + 89)], col=PUR)
        xx += w + 14
    T(1168, CY + 118, 'scan_intr 逐个 QH 扫 qTD 链，找 Active=0', 10, MUTED)
    T(1168, CY + 146, 'async 环（控制 / 批量）', 10.3, TEAL, weight='bold')
    xx = 1168
    for j, c in enumerate(['ASYNCLISTADDR', 'QH·H=1', 'QH']):
        w = 102 if j == 0 else 60
        cell(xx, CY + 154, w, 22, c, size=9.8)
        if j < 2:
            link([(xx + w, CY + 165), (xx + w + 12, CY + 165)])
        xx += w + 12
    link([(xx - 12 - 30, CY + 176), (xx - 42, CY + 186), (1168 + 114 + 30, CY + 186), (1168 + 114 + 30, CY + 177)])
    T(xx - 4, CY + 170, '↺', 12, TEAL)
    xx = 1168
    for j, c in enumerate(['QH', 'qTD', 'qTD', 'dummy']):
        w = 44 if j < 3 else 56
        cell(xx, CY + 196, w, 20, c, size=9.8, fill=GRAY_BG if j == 3 else '#fff')
        if j < 3:
            link([(xx + w, CY + 206), (xx + w + 12, CY + 206)])
        xx += w + 12
    foot('dn', ['完成时只置 USBSTS.USBINT：HCD 不知道是哪个 QH，', '只能把 intr_qh_list 整串扫一遍'], y=CY + 244)


def mem_xhci():
    coltitle('sch', 'DCBAA · Command Ring')
    rows = ['DCBAA[0] → scratchpad', 'DCBAA[1] → 0', 'DCBAA[2] → Hub 设备上下文', 'DCBAA[3] → 键盘设备上下文']
    for i, r in enumerate(rows):
        cell(240, CY + 26 + i * 21, 170, 21, r, size=9.8)
    T(240, CY + 124, 'DCBAAP · CRCR 寄存器指向', 9.6, MUTED, maxw=176)
    T(240, CY + 144, 'Command Ring：', 10.3, TEAL, weight='bold')
    R(240, CY + 152, DWC, DH, 'none', '#bfe3df', 4, 1, dash=True)
    xx = 240
    for j, c in enumerate(['TRB C=0', 'TRB C=0', 'Link']):
        cell(xx, CY + 194, 52, 20, c, size=9.4, fill=GRAY_BG if j == 2 else '#fff')
        if j < 2:
            link([(xx + 52, CY + 204), (xx + 58, CY + 204)])
        xx += 58
    foot('sch', ['命令写进环，敲 DB[0]；', '完成进 Event Ring（Command', 'Completion Event）'], y=CY + 236)
    for key, who, sc, iv, db in (('hq', 'Hub', 'Slot Context · Hub=1 · 4 口', 'EP1 IN（DCI 3）· Interval 11', 'DB[2]'),
                                 ('kq', '键盘', 'Slot Context · TT：Hub 2 口 3', 'EP1 IN（DCI 3）· Interval 6', 'DB[3]')):
        coltitle(key, f'{who}：设备上下文 + 传输环')
        bx = COLS[key][0]
        fields(key, [sc, 'EP0 Context（DCI 1）', iv, 'TR Dequeue → 环 · DCS=1'], hl=(3,))
        slot(key, '（TRB 槽：Enqueue）')
        cell(bx + 10, CY + 170, 96, 24, 'TRB · C=0', size=9.8)
        cell(bx + 110, CY + 170, 96, 24, 'Link TRB · TC', size=9.8, fill=GRAY_BG)
        link([(bx + 6, CY + 103), (bx + 4, CY + 103), (bx + 4, SLOTY + 16), (bx + 9, SLOTY + 16)])
        link([(bx + 206, CY + 182), (bx + 216, CY + 182), (bx + 216, SLOTY + 8), (bx + 207, SLOTY + 8)], col=GRAY)
        foot(key, [f'登记 = 写 TRB、最后翻 C 位、敲 {db}；', '主控只认 C 位 == 环 CCS 的 TRB'], y=CY + 222)
    coltitle('dn', 'Event Ring（主控写 · ERST[0] 一段）')
    cell(1168, CY + 26, 160, 24, 'ERST[0] → 段 · ERDP →', fill=TEAL_BG, size=10, bold=True)
    for i in range(2):
        R(1168, CY + 62 + i * 38, DW, DH, 'none', '#bfe3df', 4, 1, dash=True)
    link([(1200, CY + 50), (1200, CY + 61)])
    T(1372, CY + 76, 'ERDP 指下一个', 10, MUTED)
    T(1372, CY + 90, '要读的事件', 10, MUTED)
    xx = 1168
    for j, c in enumerate(['Evt C=1', 'Evt C=1', '（空）C=0']):
        cell(xx, CY + 158, 80 if j < 2 else 96, 22, c, size=9.8, fill=GRAY_BG if j == 2 else '#fff')
        xx += 86
    T(1168, CY + 200, 'IMAN.IP · ERDP.EHB · Interrupter 0', 10, INK, mono=True)
    foot('dn', ['主控写事件（含 TRB 地址）再置 IMAN.IP；', 'HCD 处理完把 ERDP 写回，空出位置'], y=CY + 244)


def mem_dwc2():
    R(230, CY + 2, 1230, 102, '#fffaf2', '#e3c9a8', 6, 1, dash=True)
    T(240, CY + 17, '工作队列（CPU 线程）：工单在这里排队 → kworker 出队执行 → 执行时写下面通道的寄存器；通道的结果经 IRQ 再变成工单',
      11.5, BRN, weight='bold', maxw=1210)
    for l in LANES:
        x, y, w, h = BOX['L_' + l]
        R(x, y, w, h, BRN_BG if l != 'dl' else '#fff', BRN, 5, 1, dash=(l == 'dl'))
        T(x + 6, y + 15, LANE_NAME[l], 10.5, BRN, mono=True, weight='bold', maxw=110 if l == 'dl' else w - 12)
        if l == 'dl':
            for i in range(2):
                R(x + 122, y + 3 + i * 37, WW, DH, 'none', '#e3c9a8', 4, 1, dash=True)
            T(x + 6, y + 46, '每 10 ms 扫一次，', 9.4, MUTED)
            T(x + 6, y + 60, '到期 → queue_work', 9.4, MUTED)
        else:
            R(x + 9, y + 38, WW, DH, 'none', '#e3c9a8', 4, 1, dash=True)
            T(x + 9 + WW / 2, y + 58, 'head →（空）', 9.6, '#c4a98a', 'middle')
    x, y, w, h = BOX['irq9']
    R(x, y, w, h, RED_BG, RED, 6, 1.4)
    T(1452, y + 14, 'IRQ 9 顶半部 · dwc2_irq() · cpu0', 11.5, RED, 'end', 'bold')
    T(1452, y + 27, '通道 → 读 HAINT、屏蔽 → 排工单；ACK 时直接写 CSPLIT', 9.6, RED, 'end')
    coltitle('sch', 'CPU 调度（4 核）', col=BLUE)
    for i in range(4):
        R(240, R2 + 22 + i * 30, 170, 27, GRAY_BG, GRAY, 4, 1)
    T(240, R2 + 155, 'scheduler 挑 RUNNABLE → swtch', 9.6, INK, maxw=176)
    T(240, R2 + 170, 'kworker 可以落在任意 CPU', 9.6, MUTED, maxw=176)
    for key, n, rows, tail in (
            ('hq', 7, ['HCCHAR7：DEVADDR 2 · EP1 IN · 中断', 'HCSPLT7 = 0（高速，不 split）', 'HCTSIZ7：1 B · PKTCNT 1 · PID',
                       'HCDMA7 → dwc2_hub_status'], 'HCINT7：XFERCOMPL / NAK / CHHLTD'),
            ('kq', 6, ['HCCHAR6：DEVADDR 4 · EP1 IN · 中断', 'HCSPLT6：SPLTENA · HUB 2 · PORT 3', 'HCTSIZ6：8 B · PKTCNT 1 · PID',
                       'HCDMA6 → kbd->report'], 'HCINT6：ACK / NAK / XFERCOMPL')):
        coltitle(key, f'通道 {n} 的寄存器（' + ('Hub' if n == 7 else '键盘') + ' EP1 IN）', col=BLUE)
        bx = COLS[key][0]
        for i, r in enumerate(rows):
            cell(bx + 10, R2 + 22 + i * 20, 220, 20, r, fill='#eef6ff', stroke=BLUE, size=9.4)
        R(bx + 10, D2SLOT, DW, DH, 'none', '#bfe3df', 4, 1, dash=True)
        T(bx + 10 + DW / 2, D2SLOT + 20, f'（通道 {n} 正在做的事务）', 10, '#9aa5b1', 'middle')
        cell(bx + 10, D2SLOT + 38, 220, 20, tail, fill='#eef6ff', stroke=BLUE, size=9.4)
        T(bx + 10, D2SLOT + 70, 'CPU 每次重写再 CHENA；做完一个事务就停', 9.6, MUTED, maxw=222)


MEM = {'dwc2': mem_dwc2, 'ohci': mem_ohci, 'ehci': mem_ehci, 'xhci': mem_xhci}
# a translucent sheet over structures that do not exist yet (or any more)
COVER = {'ohci': {'kq': [BOX['kq'], (240, CY + 68, 170, 63)]},
         'ehci': {'kq': [BOX['kq'], (240, CY + 47, 170, 42), (240, CY + 110, 170, 21)]},
         'xhci': {'kq': [BOX['kq'], (240, CY + 89, 170, 21)]},
         'dwc2': {}}


def cover_svg(h, key, s, out):
    for i, (x, y, w, hh) in enumerate(COVER[h].get(key, [])):
        R(x + 2, y + (22 if i == 0 else 0), w - 4, hh - (24 if i == 0 else 0), '#f6f8fa', '#afb8c1', 4, 1, dash=True,
          extra=' fill-opacity="0.93"', out=out)
        if i == 0:
            for j, ln in enumerate(wrap(s, 12, w - 30)):
                T(x + w / 2, y + 120 + j * 18, ln, 12, GRAY, 'middle', 'bold', out=out)


# ------------------------------------------------------------------ static drawing
CTRL_Y = 296
CHIPX, HCHIPX, BEATNO_X = [], {}, 0
INFO_Y = BANDC_BOT + 14
INFO_H = 104
PAN_Y = INFO_Y + INFO_H + 12
PAN_H = 40 + NCODE * 17 + 4


RULES = {
    'dwc2': [
        ('令牌规则（本项目 usb.c 有 urb->state 字段：URB_IDLE / URB_SUBMITTED / URB_KILLED）', INK, True),
        ('① IDLE：驱动持有，只有这时能 usb_fill_int_urb、改缓冲区、usb_submit_urb。', INK, False),
        ('② SUBMITTED：HCD 持有，记在 hub_interrupt_rx / interrupt_rx[] 里；没有 hcpriv，也没有 ep->urb_list。', RED, False),
        ('③ 主控只执行通道里的一次事务：CPU 每次重写 HCCHAR / HCSPLT / HCTSIZ / HCDMA；NAK 也中断 CPU，重试靠工作队列 + 定时链表 + kworker 线程 —— 软件方式。', TEAL, False),
        ('④ 交还的唯一出口是 usb_hcd_giveback_urb（在 kworker 线程里）：先 state = IDLE、completing = 1，再调 complete；', BLUE, False),
        ('   usb_kill_urb → dwc2_kill_urb：同步停通道、取消工单，state = KILLED，回调不会被调用。', BLUE, False),
    ],
    'linux': [
        ('令牌规则（Linux 没有 URB_IDLE / SUBMITTED 字段，持有者由这几个字段看出来）', INK, True),
        ('① 驱动持有：urb_list 不在任何端点上，use_count = 0；只有这时能 usb_fill_*、改缓冲区、usb_submit_urb。', INK, False),
        ('② HCD 持有：usb_submit_urb 置 status = -EINPROGRESS、use_count = 1，usb_hcd_link_urb_to_ep 挂上 ep->urb_list，urb->hcpriv 指向 HCD 自己的结构。', RED, False),
        ('③ 主控持有的是描述符：HCD 把 URB 翻译成 TD / qTD / TRB 放进主控按规范格式 DMA 读的内存 —— 硬件方式，NAK 时主控自己重试，URB 一个字段都不变。', TEAL, False),
        ('④ 交还的唯一出口仍是 usb_hcd_giveback_urb：先摘下 urb_list，status 定下来（被 unlink 的用 urb->unlinked），再调 complete（OHCI 在硬中断里，EHCI / xHCI 在 BH 里）；', BLUE, False),
        ('   usb_kill_urb 也走这个出口：回调照样被调用，只是 status = -ENOENT。', BLUE, False),
    ],
}
TOKNAME = {'dwc2': {'hub': 'dwc2_hub_urb', 'kbd': 'kbd->irq_urb'}, **{h: {'hub': 'hub->urb', 'kbd': 'kbd->irq'} for h in LINUX}}


def draw_rules_legend(hh, ly):
    for i, (s, c, bold) in enumerate(RULES['dwc2' if hh == 'dwc2' else 'linux']):
        T(56, 94 + i * 17.5, s, 13 if bold else 12.2, c, weight='bold' if bold else 'normal', maxw=1395)
    dw = hh == 'dwc2'
    R(56, ly + 32, TOKW, TOKH, RED_BG, RED, 18, 2.2)
    o.append(f'<circle cx="73" cy="{ly + 50}" r="9" fill="{BLUE}"/>')
    T(73, ly + 54, 'H', 10, '#fff', 'middle', 'bold')
    T(88, ly + 47, TOKNAME[hh]['hub'], 10.5, INK, mono=True, weight='bold')
    T(88, ly + 61, 'SUBMITTED' if dw else '-EINPROGRESS', 10.5, RED, mono=True, weight='bold')
    T(202, ly + 44, f"URB 令牌：H = {TOKNAME[hh]['hub']}，K = {TOKNAME[hh]['kbd']}；下行是 " + ('urb->state' if dw else 'urb->status 等字段') + '，', 11.3, INK)
    T(202, ly + 61, '红 = HCD 持有，蓝 = 驱动持有 / 回调中，橙 = 出错或正在 unlink，灰 = 已收回', 11.3, MUTED)
    if dw:
        R(760, ly + 33, DW, DH, RED_BG, RED, 4, 1.3)
        T(768, ly + 46, '通道 6 · 键盘 EP1 IN', 10.5, INK, mono=True, weight='bold')
        T(768, ly + 59, 'SSPLIT · CHENA=1', 10, RED, mono=True)
        T(966, ly + 44, '通道事务：紫色虚线指向它正在搬数据的 URB；', 11.3, INK)
        T(966, ly + 61, '工单名后 →H / →K = container_of 找到的 URB，“全局” = 不属于 URB', 11.3, MUTED, maxw=490)
        T(966, ly + 78, '线程：', 11.3, INK)
        T(1000, ly + 78, 'SLEEPING', 11, GRAY, mono=True, weight='bold')
        T(1064, ly + 78, 'RUNNABLE', 11, ORA, mono=True, weight='bold')
        T(1128, ly + 78, 'RUN@cpuN', 11, BLUE, mono=True, weight='bold')
        T(1196, ly + 78, '（wakeup 只让它可运行，scheduler 挑中才跑）', 11, MUTED)
    else:
        R(760, ly + 33, DW, DH, RED_BG, RED, 4, 1.3)
        T(768, ly + 46, 'qTD · 键盘 EP1 IN', 10.5, INK, mono=True, weight='bold')
        T(768, ly + 59, 'Active=1 · 等主控', 10, RED, mono=True)
        T(966, ly + 44, '描述符：主控 DMA 读写的 TD / qTD / TRB，下行是它的状态位；', 11.3, INK)
        T(966, ly + 61, '青 = 主控已写回、等 HCD 认领；紫色虚线指向它属于的 URB', 11.3, MUTED)
        o.append(f'<path d="M966,{ly + 74} H1010" stroke="{PUR}" stroke-width="1.4" stroke-dasharray="3 3"/>')
        T(1016, ly + 78, 'td->urb / qtd->urb', 10.5, PUR, mono=True)


def draw_static():
    global BEATNO_X
    T(W / 2, 34, 'URB 令牌在 dwc2 / OHCI / EHCI / xHCI 上怎么变：键盘热插拔，线程和内存里的队列结构', 20, INK, 'middle', 'bold')
    T(W / 2, 58, 'dwc2 = 本项目（软件方式：CPU 的数组 + 通道寄存器 + 工作队列）；OHCI / EHCI / xHCI = Linux（硬件方式：主控自己读内存里的队列）。'
      '在浏览器里打开本 SVG，先选主控，再逐拍演示', 12.5, MUTED, 'middle')
    R(40, 74, 1420, 116, '#fff', '#d0d7de', 8, 1)
    ly = 200
    R(40, ly, 1420, 84, '#fff', '#d0d7de', 8, 1)
    T(56, ly + 20, '图例', 13, INK, weight='bold')
    # controls
    x = 40
    for hh in HCS:
        wd = 64
        o.append(f'<g id="hb_{hh}" class="btn" style="cursor:pointer"><rect x="{x}" y="{CTRL_Y}" width="{wd}" height="30" rx="15" '
                 f'fill="#fff" stroke="{TEAL}" stroke-width="1.4"/><text x="{x + wd / 2}" y="{CTRL_Y + 20}" font-size="13.5" '
                 f'text-anchor="middle" font-weight="bold" fill="{TEAL}">{HNAME[hh]}</text></g>')
        HCHIPX[hh] = (x, wd)
        x += wd + 8
    x += 10
    for bid, s in [('b_restart', '⟲ 重来'), ('b_prev', '◀ 上一拍'), ('b_next', '下一拍 ▶'), ('b_auto', '▶▶ 自动')]:
        wd = tw(s, 13) + 22
        o.append(f'<g id="{bid}" class="btn" style="cursor:pointer"><rect x="{x}" y="{CTRL_Y}" width="{wd:.0f}" height="30" rx="15" '
                 f'fill="#f6f8fa" stroke="#8c959f" stroke-width="1.2"/><text x="{x + wd / 2:.1f}" y="{CTRL_Y + 20}" font-size="13" '
                 f'text-anchor="middle" fill="{INK}" id="{bid}_t">{esc(s)}</text></g>')
        x += wd + 8
    x += 10
    for si in range(len(STEP_DWC2)):
        o.append(f'<g id="chip{si}" class="btn" style="cursor:pointer"><rect x="{x}" y="{CTRL_Y}" width="34" height="30" rx="6" '
                 f'fill="#fff" stroke="{BRN}" stroke-width="1.2"/><text x="{x + 17}" y="{CTRL_Y + 20}" font-size="14" '
                 f'text-anchor="middle" font-weight="bold" fill="{BRN}">{si}</text></g>')
        CHIPX.append(x)
        x += 40
    BEATNO_X = x + 10
    # bands
    R(220, TOP, 1250, 140, '#f3f8ff', '#b6d4fb', 10, 1)
    R(220, TOP + 146, 1250, 140, '#fff6f5', '#f5c2bf', 10, 1)
    R(220, TOP + 300, 1250, BANDC_BOT - TOP - 300, '#f2fbfa', '#9fd8d3', 10, 1)
    # per-HCD static layer
    for hh in HCS:
        use_h(hh)
        o.append(f'<g id="st_{hh}"' + ('' if hh == 'dwc2' else ' display="none"') + '>')
        draw_rules_legend(hh, ly)
        ta, tb, tc = BAND_TXT[hh]
        T(232, TOP + 17, ta, 12.5, BLUE, weight='bold')
        T(232, TOP + 163, tb, 12.5, RED, weight='bold')
        T(232, TOP + 313, tc, 12, TEAL, weight='bold')
        for key, txt in GUT_TXT.items():
            title, lines = txt[hh]
            x, y, w, h_ = BOX[key]
            col = {'bh': BLUE, 'irq': RED, 'wq': BRN}[key]
            bg = {'bh': BLUE_BG, 'irq': RED_BG, 'wq': BRN_BG}[key]
            moved = (key == 'bh' and hh == 'ohci') or (key == 'irq' and hh == 'dwc2')
            if moved:
                col, bg = GRAY, GRAY_BG
            R(x, y, w, h_, bg, col, 8, 1.4, dash=moved)
            T(x + 10, y + 21, title, 13, col, weight='bold', maxw=w - 14)
            for i, s in enumerate(lines):
                T(x + 10, y + 42 + i * 17, s, 11, INK, mono=s.endswith(')') or '_' in s, maxw=w - 14)
        for key in PLACES:
            x, y = PLACES[key]
            if hh == 'dwc2':
                title, sub = PLACE_DWC2[key]
            else:
                title, sub = PLACE_TXT[key][0], PLACE_TXT[key][1][hh]
            col = BLUE if y == AY else RED
            if key == 'dead':
                col = GRAY
            dash = key in ('cb', 'bhq', 'unl')
            if (key == 'bhq' and hh in ('ohci', 'dwc2')) or (key == 'unl' and hh == 'dwc2'):
                R(x, y, PW, PH, GRAY_BG, '#c2c8ce', 8, 1.2, dash=True)
                T(x + 12, y + 20, title, 13, GRAY, weight='bold')
                T(x + 12, y + 38, sub, 11, MUTED, maxw=PW - 20)
                continue
            R(x, y, PW, PH, '#fff', col, 8, 1.4, dash=dash)
            T(x + 12, y + 20, title, 13, col, weight='bold', maxw=PW - 20)
            T(x + 12, y + 37, sub, 11, MUTED, mono='->' in sub or '{' in sub, maxw=PW - 20)
        MEM[hh]()
        title, lines = HC_TXT[hh]
        x, y, w, h_ = BOX['hc']
        R(x, y, w, h_, '#eef6ff', BLUE, 6, 1.4)
        T(x + 10, y + 20, title, 12.3, BLUE, weight='bold', maxw=w - 14)
        for i, s in enumerate(lines):
            T(x + 10, y + 40 + i * 17, s, 10.8, INK if i < 3 else MUTED, maxw=w - 14, mono=i >= 3)
        x, y, w, h_ = BOX['dev']
        R(x, y, w, h_, GRAY_BG, GRAY, 8, 1.4)
        for i, s in enumerate(DEV_TXT):
            T(x + 10, y + 22 + i * 18, s, 11.5 if i else 12, INK if i else GRAY, weight='bold' if i == 0 else 'normal', maxw=w - 14)
        T(x + 10, y + 22 + 3 * 18 + 6, ('SSPLIT / CSPLIT / DATA / NAK' if hh != 'ohci' else 'IN / DATA / NAK') + ' 在线上', 10.5, MUTED)
        o.append('</g>')
    # info panels
    R(40, INFO_Y, 1420, INFO_H, '#fff', '#d0d7de', 8, 1)
    R(40, PAN_Y, 516, PAN_H, GRAY_BG, '#d0d7de', 8, 1)
    T(54, PAN_Y + 22, '当前上下文 / 调用链', 12.5, INK, weight='bold')
    R(568, PAN_Y, 546, PAN_H, '#fff', '#d0d7de', 8, 1)
    T(582, PAN_Y + 22, '代码（节选）', 12.5, INK, weight='bold')
    R(1114 + 0, PAN_Y, 346, PAN_H, '#fff', '#d0d7de', 8, 1)
    T(1128, PAN_Y + 22, '令牌和设备状态', 12.5, INK, weight='bold')
    # dynamic layer, then tokens
    o.append('<g id="dyn"></g>')
    for hh in HCS:
        for did, label in DLABEL[hh].items():
            w = dwidth(did)
            o.append(f'<g id="d_{hh}_{did}" class="tk" opacity="0">')
            o.append(f'<rect id="d_{hh}_{did}_bg" x="0" y="0" width="{w}" height="{DH}" rx="4" fill="{RED_BG}" stroke="{RED}" stroke-width="1.3"/>')
            T(8, 13, label, 10.5, INK, mono=True, weight='bold', maxw=w - 12)
            o.append(f'<text id="d_{hh}_{did}_st" x="8" y="26" font-size="10" fill="{RED}" font-family="{MONO}" xml:space="preserve"></text>')
            o.append('</g>')
    for tid in ('hub', 'kbd'):
        o.append(f'<g id="tok_{tid}" class="tk">')
        o.append(f'<rect id="tok_{tid}_bg" x="0" y="0" width="{TOKW}" height="{TOKH}" rx="18" fill="{RED_BG}" stroke="{RED}" stroke-width="2.2"/>')
        o.append(f'<circle cx="17" cy="18" r="9" fill="{PUR if tid == "kbd" else BLUE}"/>')
        T(17, 22, 'K' if tid == 'kbd' else 'H', 10, '#fff', 'middle', 'bold')
        o.append(f'<text id="tok_{tid}_nm" x="32" y="15" font-size="10.5" fill="{INK}" font-family="{MONO}" font-weight="bold">'
                 f'{esc(TOKNAME["dwc2"][tid])}</text>')
        o.append(f'<text id="tok_{tid}_st" x="32" y="29" font-size="10.5" fill="{RED}" font-family="{MONO}" font-weight="bold" '
                 f'xml:space="preserve"></text>')
        o.append('</g>')
    return PAN_Y + PAN_H


# ------------------------------------------------------------------ static tables
LIFE = [
    ('usb_alloc_urb', 'usbkbd', '0', 'NULL', '不在链上', '0', '0', 'kref = 1，空壳'),
    ('usb_fill_int_urb', 'usbkbd', '0', 'NULL', '不在链上', '0', '0', '填 pipe / buffer / complete / interval'),
    ('usb_submit_urb', 'HCD', '-EINPROGRESS', 'HCD 结构', 'ep->urb_list', '1', '0', 'link_urb_to_ep，再 urb_enqueue'),
    ('主控 NAK 重试', 'HCD（主控在读描述符）', '-EINPROGRESS', '不变', '不变', '1', '0', 'URB 一个字段都不变'),
    ('主控写回完成', 'HCD（描述符已完成）', '-EINPROGRESS', '不变', '不变', '1', '0', '只有描述符变了，等中断'),
    ('giveback：摘下', '交还中', '0 / 错误码', '失效', '摘下（或挂 BH 链）', '1', '0', 'actual_length 定下来'),
    ('complete() 里', '回调', '0 / 错误码', '—', '不在端点上', '1', '0', '可以直接 resubmit'),
    ('回调返回', 'usbkbd', '同上', '—', '不在端点上', '0', '0', 'use_count-- ；resubmit 了就又是 1'),
    ('usb_kill_urb', 'HCD（unlink 中）', '-EINPROGRESS', '有效', 'ep->urb_list', '1', '-ENOENT', 'reject++，等主控放手'),
    ('回调（-ENOENT）', '回调', '-ENOENT', '—', '不在端点上', '1→0', '-ENOENT', '回调不提交；唤醒 kill'),
    ('usb_free_urb', '—', '—', '—', '—', '—', '—', 'kref 归 0，kfree'),
]
DWC2_COL = ['记进 interrupt_rx[0]，CPU 写 HCSPLT6 / HCTSIZ6 / HCDMA6 / HCCHAR6',
            'IRQ → system_wq → 定时链表 1 tick → dwc2_periodic_wq → 重写通道',
            '通道停下，HCINT6 = XFERCOMPL；长度由 CPU 读 HCTSIZ6 算',
            'HAINT 的位就是通道号：ch6 → interrupt_rx[0].urb',
            'kworker 线程（system_wq），回调里再排 usbkbd_wq',
            'dwc2_kill_urb：同步 halt 通道 6、取消工单，state = KILLED，不调回调',
            '通道报错 → retry 工单；拔出后由 hub_event 静默、kill']
DSIDE = [
    ('提交时 HCD 写什么', 'TD 填进旧 dummy，新 dummy 当 TailP；首次 ed_get + periodic_link',
     'qTD 接到 QH 尾；首次 qh_make（S/C-mask）+ qh_link_periodic',
     'Normal TRB 写到 Enqueue，最后翻 C 位，敲门铃 DB[slot] = DCI'),
    ('NAK', '主控按帧自己重试，TD 不动', '主控按微帧重试（split：SSPLIT / CSPLIT），qTD 不动', '主控按 Interval 重试，不写 Event'),
    ('完成时主控写什么', 'TD：CC=0，挂进 Done 队列，DoneHead → HCCA，WDH', 'qTD：Active=0、剩余字节，IOC → USBINT（不移动）',
     'Dequeue 越过 TRB，Event Ring 写 Transfer Event，IMAN.IP'),
    ('HCD 怎么找到 URB', 'update_done_list 收 DoneHead，td->urb', 'scan_intr 扫 intr_qh_list，qh_completions 找 Active=0',
     'handle_tx_event：Event 里的 TRB 地址 → 端点环上的 td'),
    ('回调在哪个上下文', 'ohci_irq（硬中断）', 'BH（softirq，system_bh_highpri_wq）', 'BH（softirq）'),
    ('unlink（kill）', 'start_ed_unlink：ED 摘出 int_table，SF 中断 → finish_unlinks',
     'start_unlink_intr：QH 摘出帧表，hrtimer → end_unlink_intr', 'Stop Endpoint 命令 → 作废 TD → Set TR Dequeue'),
    ('设备拔掉、端点出错', 'CC=5 DeviceNotResponding，ED.H=1 → -ETIME', 'XactErr，CERR 3→0，Halted → -EPROTO',
     'USB Transaction Error Event，端点 Halted → -EPROTO'),
]


def draw_tables(y):
    T(40, y + 22, 'URB 自己的字段一生怎么变（三种主控相同：这部分全在 usb core 里）', 16, INK, weight='bold')
    T(40, y + 42, '“持有者”这一列在 Linux 里没有字段，是由 urb_list / use_count / unlinked 推出来的；对照本项目 usb.c 的 urb->state（IDLE / SUBMITTED / KILLED）',
      12, MUTED)
    y += 54
    cw = [150, 170, 120, 100, 160, 80, 90, 550]
    head = ('时刻', '持有者', 'status', 'hcpriv', 'urb_list', 'use_count', 'unlinked', '说明')
    for i, row in enumerate([head] + LIFE):
        x = 40
        for j, cell in enumerate(row):
            fill = '#eaeef2' if i == 0 else ('#fff' if i % 2 else GRAY_BG)
            R(x, y + i * 26, cw[j], 26, fill, '#d0d7de', 0, 1)
            col = INK
            if i and j == 2:
                col = RED if cell == '-EINPROGRESS' else (GRAY if cell.startswith('-E') else BLUE)
            T(x + 8, y + i * 26 + 17, cell, 11.5 if i else 12, col, weight='bold' if i == 0 or j == 0 else 'normal',
              mono=(i > 0 and j in (2, 5, 6)), maxw=cw[j] - 10)
            x += cw[j]
    y += 26 * (len(LIFE) + 1) + 28
    T(40, y, 'HCD 那一侧：四种主控各不相同（令牌规则 ③ 的展开）', 16, INK, weight='bold')
    y += 14
    cw = [120, 325, 325, 325, 325]
    head = ('', 'dwc2（本项目：通道 + 工作队列）', 'OHCI（ED / TD）', 'EHCI（QH / qTD）', 'xHCI（TRB 环）')
    rows = [head] + [(r[0], DWC2_COL[i], *r[1:]) for i, r in enumerate(DSIDE)]
    for i, row in enumerate(rows):
        x = 40
        for j, cell in enumerate(row):
            fill = '#eaeef2' if i == 0 else ('#fff' if i % 2 else GRAY_BG)
            R(x, y + i * 34, cw[j], 34, fill, '#d0d7de', 0, 1)
            ln = wrap(cell, 10.8, cw[j] - 12) if i else [cell]
            for q, t_ in enumerate(ln[:2]):
                T(x + 6, y + i * 34 + (21 if len(ln) == 1 else 14 + q * 14), t_, 10.8 if i else 12, INK if j != 1 or i == 0 else BRN,
                  weight='bold' if i == 0 or j == 0 else 'normal', maxw=cw[j] - 8)
            if len(ln) > 2:
                warn('DSIDE cell too long: ' + cell)
            x += cw[j]
    y += 34 * (len(DSIDE) + 1) + 24
    T(40, y, '一句话：dwc2 是软件方式 —— 队列在 CPU 的数组和四条工作队列里，处理靠线程，每次 NAK 都要 CPU 走一圈；OHCI / EHCI / xHCI 是硬件方式 ——'
      '内存里只放规范格式的队列结构，主控自己扫，CPU 只在提交和完成两处出现。', 12.3, INK, maxw=1420)
    T(40, y + 20, 'Linux 函数名按 torvalds/linux master 核对过：hcd.c / urb.c / hub.c / usbkbd.c / ohci-q.c / ehci-q.c / ehci-timer.c / xhci-ring.c；'
      'xHCI 是否设 HCD_BH、OHCI 的 cc_to_error 映射按记忆写。', 11.5, MUTED, maxw=1420)
    T(40, y + 38, 'dwc2 的函数和行号对应本分支 kernel/drivers/usb/host/dwc2.c、core/usb.c、input/usbkbd.c、core/workqueue.c。', 11.5, MUTED, maxw=1420)
    return y + 54


# ------------------------------------------------------------------ dwc2 memory map: queues, work items, records, URBs
def draw_wqmap(y0):
    T(40, y0 + 22, '队列、工单、记录和 URB：谁指向谁（dwc2 内存快照：键盘刚收到一个按键，IRQ 9 已把工单排进 system_wq）', 16, INK, weight='bold')
    T(40, y0 + 42, '队列只是一串工单的链表；工单嵌在“记录”结构体里，本身不存 URB；kworker 执行 func(work) 时从工单地址倒推出记录，再从记录里拿 URB。'
      '字段名都取自 dwc2.c、usbkbd.c、workqueue.h、usb.h。', 12, MUTED, maxw=1420)
    Y = y0 + 76

    def box(x, y, w, h, title, sub, col, bg):
        R(x, y, w, h, bg, col, 6, 1.4)
        T(x + 10, y + 18, title, 12.5, col, weight='bold', mono=True, maxw=w - 16)
        if sub:
            T(x + 18 + tw(title, 12.5) * 1.05, y + 18, sub, 10, MUTED, maxw=w - 26 - tw(title, 12.5) * 1.05)

    def fld(x, y, w, s, col=INK, fill='#fff', stroke='#d0d7de', h=20, size=10, bold=False):
        R(x, y, w, h, fill, stroke, 3, 1)
        T(x + 6, y + h / 2 + 4, s, size, col, weight='bold' if bold else 'normal', mono=True, maxw=w - 10)

    def path(d, col, dash=False, w=1.5, arrow=True):
        da = ' stroke-dasharray="5 3"' if dash else ''
        mk = f' marker-end="url(#s{col[1:]})"' if arrow else ''
        o.append(f'<path d="{d}" stroke="{col}" stroke-width="{w}" fill="none"{da}{mk}/>')

    for x, t, col in ((40, '队列（struct workqueue）', BRN), (372, '记录（HCD / 驱动的结构体，工单嵌在里面）', BLUE), (850, 'URB（struct urb）', TEAL),
                      (1172, '怎么读这张图', INK)):
        T(x, Y - 8, t, 12.5, col, weight='bold')

    # ---- column A: queues
    QX, QW = 40, 270
    q = {}

    def queue(key, y, name, workers, note, col=BRN, bg=BRN_BG):
        box(QX, y, QW, 74, name, workers, col, bg)
        fld(QX + 10, y + 28, 120, 'head ●', col, bold=True)
        fld(QX + 136, y + 28, 124, 'tail · lock', col)
        T(QX + 10, y + 64, note, 10, MUTED, maxw=QW - 20)
        q[key] = (QX + QW, y + 38)
    queue('sys', Y, 'system_wq', 'kworker × 4', 'head → interrupt_rx[0].work → NULL')
    queue('per', Y + 90, 'dwc2_periodic_wq', 'kworker × 1', 'head → NULL（retry 还没到期）')
    dy = Y + 180
    box(QX, dy, QW, 74, 'delayed_head', '全局 · workqueue.c', RED, RED_BG)
    fld(QX + 10, dy + 28, 250, '按 expires 排序 · cpu0 每 10 ms 扫', RED, bold=True)
    T(QX + 10, dy + 64, '到期 → queue_work(target, &dwork->work)', 10, MUTED, maxw=QW - 20)
    q['dly'] = (QX + QW, dy + 38)
    queue('hub', Y + 300, 'dwc2_hub_wq', 'kworker × 1', 'head → NULL（空）')
    queue('kbd', Y + 470, 'usbkbd_wq', 'kworker × 1', 'head → NULL（giveback 后才挂 rx_work）')

    # ---- column B: records
    BX, BW = 372, 430
    r = {}

    def urbfld(y, key, label='urb ●'):
        fld(BX + BW - 130, y + 28, 120, label, TEAL, bold=True)
        r[key] = (BX + BW, y + 38)
    ry = Y
    box(BX, ry, BW, 150, 'interrupt_rx[0]', 'struct dwc2_interrupt_request · 键盘', BLUE, BLUE_BG)
    fld(BX + 10, ry + 28, 284, 'inflight=1 · pending=0 · complete_split', INK)
    urbfld(ry, 'k_urb')
    fld(BX + 10, ry + 54, 410, 'work: func=dwc2_interrupt_urb_work · next=NULL · pending=1', BRN, '#fff8ec', BRN, h=24, bold=True)
    fld(BX + 10, ry + 84, 410, 'retry_work: { work: func=dwc2_interrupt_retry_work }', RED, '#fff', RED, h=24)
    fld(BX + 10, ry + 112, 410, '  next · target=&dwc2_periodic_wq · expires · delayed=0', RED, '#fff', '#f0b8b8', h=22)
    k_work_y, k_hdr_y = ry + 66, ry + 18
    ry = Y + 166
    box(BX, ry, BW, 112, 'interrupt_rx[1]', 'struct dwc2_interrupt_request · 鼠标', BLUE, BLUE_BG)
    fld(BX + 10, ry + 28, 284, 'inflight=0 · pending=1（等通道 6 空出来）', INK)
    urbfld(ry, 'm_urb')
    fld(BX + 10, ry + 54, 410, 'work: func=dwc2_interrupt_urb_work · 不在任何队列', MUTED, h=22)
    fld(BX + 10, ry + 82, 410, 'retry_work: expires = now+1 · delayed=1 · next ●', RED, '#fff', RED, h=22, bold=True)
    m_retry_y = ry + 93
    ry = Y + 294
    box(BX, ry, BW, 84, '全局工单', '不在任何记录里，也不指向 URB', GRAY, GRAY_BG)
    fld(BX + 10, ry + 28, 410, 'dwc2_hub_event_work: func=dwc2_hub_event_worker', MUTED, h=22)
    fld(BX + 10, ry + 54, 410, 'dwc2_hub_retry_work: target=&dwc2_hub_wq · now+26', RED, '#fff', RED, h=22, bold=True)
    g_retry_y = ry + 65
    ry = Y + 394
    box(BX, ry, BW, 60, 'hub_interrupt_rx', 'struct dwc2_hub_request · Hub', BLUE, BLUE_BG)
    fld(BX + 10, ry + 28, 284, 'active=1 · work: func=dwc2_hub_urb_work', MUTED)
    urbfld(ry, 'h_urb')
    ry = Y + 470
    box(BX, ry, BW, 84, 'kbd', 'struct usbkbd_state · usbkbd 驱动', ORA, ORA_BG)
    fld(BX + 10, ry + 28, 284, 'report[64]（DMA 写到这里）', INK)
    urbfld(ry, 'kb_urb', 'irq_urb ●')
    fld(BX + 10, ry + 54, 410, 'rx_work: func=usbkbd_rx_work · giveback 后才排进 usbkbd_wq', BRN, '#fff', BRN, h=22)
    kb_rx_y, kb_y = ry + 65, ry

    # ---- column C: URBs
    CX, CW = 850, 290
    u = {}

    def urb(key, y, name, rows):
        h = 30 + len(rows) * 24
        box(CX, y, CW, h, name, '', TEAL, TEAL_BG)
        for i, (t, col) in enumerate(rows):
            fld(CX + 10, y + 28 + i * 24, CW - 20, t, col, h=20)
        u[key] = (CX, y + 18)
        return y + h
    urb('K', Y, 'kbd->irq_urb  K', [('dev=键盘 · endpoint=1 IN · interval=10', INK), ('transfer_buffer ● → kbd->report', MUTED),
                                   ('complete = usbkbd_irq_complete', ORA), ('context ● → kbd', ORA), ('state = SUBMITTED（HCD 持有）', TEAL)])
    urb('M', Y + 166, '鼠标的 irq_urb  M', [('complete = usbmouse 的回调', ORA), ('state = SUBMITTED', TEAL)])
    hb = urb('H', Y + 394, 'dwc2_hub_urb  H', [('transfer_buffer → dwc2_hub_status', MUTED), ('complete = dwc2_hub_urb_complete', ORA)])

    # ---- arrows
    # queue links (brown / red)
    x1, y1 = q['sys']
    path(f'M{x1},{y1} L{x1 + 26},{y1} L{x1 + 26},{k_work_y} L{BX + 8},{k_work_y}', BRN, w=1.8)
    x1, y1 = q['dly']
    path(f'M{x1},{y1} L{x1 + 26},{y1} L{x1 + 26},{m_retry_y} L{BX + 8},{m_retry_y}', RED, w=1.6)
    xn = BX + BW
    path(f'M{xn - 12},{m_retry_y} L{xn + 14},{m_retry_y} L{xn + 14},{g_retry_y} L{xn - 2},{g_retry_y}', RED, w=1.5)
    T(xn + 11, Y + 290, 'next', 9.5, RED, 'end', 'bold')
    x1, y1 = q['kbd']
    path(f'M{x1},{y1} L{x1 + 26},{y1} L{x1 + 26},{kb_rx_y} L{BX + 8},{kb_rx_y}', BRN, dash=True, w=1.4)
    T(x1 + 30, kb_rx_y + 16, '下一步', 9.5, BRN)
    # offsetof: work -> its record (left side, purple)
    path(f'M{BX + 8},{k_work_y - 8} C{BX - 24},{k_work_y - 12} {BX - 24},{k_hdr_y - 4} {BX + 4},{k_hdr_y - 8}', PUR, dash=True, w=1.5)
    T(BX - 4, k_work_y + 22, 'offsetof 倒推回记录', 9.5, PUR, 'end', 'bold')
    # record.urb -> URB (teal), straight right
    for a_, b_ in (('k_urb', 'K'), ('m_urb', 'M'), ('h_urb', 'H')):
        x1, y1 = r[a_]; x2, y2 = u[b_]
        path(f'M{x1},{y1} L{CX - 24},{y1} L{CX - 24},{y2} L{CX - 2},{y2}', TEAL, w=1.6)
    T(CX - 46, u['K'][1] + 34, 'HCD', 9.5, TEAL, weight='bold')
    T(CX - 46, u['K'][1] + 46, '指着', 9.5, TEAL, weight='bold')
    x1, y1 = r['kb_urb']
    path(f'M{x1},{y1} L{CX - 12},{y1} L{CX - 12},{u["K"][1] + 40} L{CX - 2},{u["K"][1] + 40}', TEAL, w=1.6)
    T(x1 + 6, y1 - 5, '驱动也指着同一个 K', 9.5, TEAL, weight='bold')
    # K.context / transfer_buffer -> kbd (orange)
    yo = kb_y + 70
    path(f'M{CX + CW},{Y + 112} L{CX + CW + 14},{Y + 112} L{CX + CW + 14},{yo} L{BX + BW + 2},{yo}', ORA, dash=True, w=1.5)
    T(CX + 4, yo + 16, 'K 的 context → kbd · transfer_buffer → kbd->report', 10, ORA, weight='bold')

    # ---- column D: how to read
    DX = 1172
    notes = [
        ('① 队列 = 链表', BRN, ['head / next 指向的就是嵌在记录里的', 'work_struct 本身，不拷贝、不装 URB。']),
        ('② 工单 → 记录 → URB', PUR, ['kworker 调 func(work)；func 用 offsetof', '从工单地址倒推出记录（container_of），', '再读 record->urb。']),
        ('③ 一个记录 ↔ 一个 URB', BLUE, ['每个记录固定 1–2 个工单（work、retry_work）；', '已在排队时再排只置 pending / rerun，', '所以一个 URB 在一条队列里最多一个工单。']),
        ('④ 定时工单先挂 delayed_head', RED, ['retry_work 用自己的 next 串在全局链表上，', '到期才被 cpu0 的时钟搬进 target 队列。']),
        ('⑤ 全局工单不绑 URB', GRAY, ['dwc2_hub_event_work 读 dwc2_hub_status 的', '端口位图逐口处理，和哪个 URB 无关。']),
        ('⑥ URB 怎么连回驱动', ORA, ['giveback 调 urb->complete(urb)；', 'usbkbd_irq_complete 用 urb->context 找到 kbd，', '再 queue_work(&usbkbd_wq, &kbd->rx_work)。']),
    ]
    yy = Y + 6
    for head, col, lines in notes:
        T(DX, yy, head, 12, col, weight='bold')
        for i, t in enumerate(lines):
            T(DX, yy + 17 + i * 15, t, 10.5, INK, maxw=1462 - DX)
        yy += 24 + len(lines) * 15 + 10
    return max(Y + 560, yy) + 10


# ------------------------------------------------------------------ Linux HCDs: queues, URB, hcpriv, DMA descriptor queues
def draw_wqmap_linux(y0):
    T(40, y0 + 22, 'OHCI / EHCI / xHCI 的同一张图：进度记在主控读的描述符里，完成时顺着描述符里的 urb 指针找回 URB', 16, INK, weight='bold')
    T(40, y0 + 42, '四栏和上面 dwc2 那张对应：软件队列 · URB · HCD 私有结构（urb->hcpriv）· 主控用 DMA 读写的队列。紫色虚线是“从描述符找回 URB”的那根指针；'
      '字段名按 Linux 的 ohci / ehci / xhci 驱动和 hcd.c、hub.c。', 12, MUTED, maxw=1420)

    def box(x, y, w, h, title, sub, col, bg):
        R(x, y, w, h, bg, col, 6, 1.4)
        T(x + 10, y + 17, title, 12, col, weight='bold', mono=True, maxw=w - 16)
        if sub:
            T(x + 18 + tw(title, 12) * 1.05, y + 17, sub, 9.5, MUTED, maxw=w - 26 - tw(title, 12) * 1.05)

    def fld(x, y, w, s, col=INK, fill='#fff', stroke='#d0d7de', h=19, size=9.6, bold=False):
        R(x, y, w, h, fill, stroke, 3, 1)
        T(x + 5, y + h / 2 + 3.6, s, size, col, weight='bold' if bold else 'normal', mono=True, maxw=w - 8)

    def path(d, col, dash=False, w=1.5):
        da = ' stroke-dasharray="5 3"' if dash else ''
        o.append(f'<path d="{d}" stroke="{col}" stroke-width="{w}" fill="none"{da} marker-end="url(#s{col[1:]})"/>')

    AX, AW, BX, BW, CX, CW = 40, 240, 300, 250, 570, 300
    y = y0 + 58
    for x, t, col in ((AX, '软件队列', BRN), (BX, 'URB（struct urb）', TEAL), (CX, 'HCD 私有（urb->hcpriv）', BLUE), (890, '主控读写的队列（DMA 内存）', ORA)):
        T(x, y + 10, t, 12, col, weight='bold')
    y += 20

    def common(ry, bh):
        # column A: giveback list (or none) + hub_wq ; column B: the keyboard URB
        if bh:
            box(AX, ry, AW, 86, 'hcd->high_prio_bh', 'HCD_BH', BRN, BRN_BG)
            fld(AX + 8, ry + 26, AW - 16, 'head ● → K（用 urb->urb_list 挂）', BRN, bold=True)
            T(AX + 8, ry + 62, 'giveback 时才挂上；BH 在软中断里', 9.6, MUTED)
            T(AX + 8, ry + 76, '取下 → usb_kbd_irq（不能睡）', 9.6, MUTED)
        else:
            box(AX, ry, AW, 86, '没有传输队列', '无 HCD_BH', GRAY, GRAY_BG)
            T(AX + 8, ry + 36, 'WDH → ohci_irq（硬中断）', 9.6, INK)
            T(AX + 8, ry + 51, '→ update_done_list → takeback_td', 9.6, INK)
            T(AX + 8, ry + 66, '→ finish_urb → giveback', 9.6, INK)
            T(AX + 8, ry + 81, '→ usb_kbd_irq 就在硬中断里跑', 9.6, INK)
        box(AX, ry + 96, AW, 70, 'usb_hub_wq', 'kworker', BRN, BRN_BG)
        fld(AX + 8, ry + 122, AW - 16, 'head → hub->events（口有变化时）', BRN)
        T(AX + 8, ry + 158, 'work 嵌在 struct usb_hub，container_of', 9.4, MUTED)
        box(BX, ry, BW, 140, 'urb  K', 'usbkbd 的 kbd->irq', TEAL, TEAL_BG)
        fld(BX + 8, ry + 26, BW - 16, 'hcpriv ●', TEAL, bold=True)
        fld(BX + 8, ry + 48, BW - 16, 'urb_list ∈ ep->urb_list' + ('，之后挂 bh' if bh else ''), INK)
        fld(BX + 8, ry + 70, BW - 16, 'complete = usb_kbd_irq', ORA)
        fld(BX + 8, ry + 92, BW - 16, 'context → kbd', ORA)
        fld(BX + 8, ry + 114, BW - 16, 'transfer_buffer → kbd->new', MUTED)
        if bh:
            path(f'M{AX + AW},{ry + 35} L{BX - 2},{ry + 35}', BRN, dash=True)
        return (BX + BW, ry + 35), (BX + 2, ry + 132)   # hcpriv dot, back-pointer target (bottom-left of K)

    def back(x1, y1, target, ylow, label):
        tx_, ty_ = target
        path(f'M{x1},{y1} L{x1},{ylow} L{tx_ + 30},{ylow} L{tx_ + 30},{ty_ + 10}', PUR, dash=True, w=1.6)
        T(tx_ + 36, ylow - 5, label, 9.6, PUR, weight='bold')

    # ---------------- OHCI
    ry = y
    T(40, ry + 14, 'OHCI：HCCA → ED → TD，完成的 TD 由主控串进 done_head', 13, BRN, weight='bold')
    ry += 22
    hp, ktgt = common(ry, False)
    box(CX, ry, CW, 92, 'urb_priv', 'K 的 hcpriv', BLUE, BLUE_BG)
    fld(CX + 8, ry + 26, CW - 16, 'ed ● → 键盘端点的 ED', BLUE, bold=True)
    fld(CX + 8, ry + 47, CW - 16, 'length = 1 · td_cnt', INK)
    fld(CX + 8, ry + 68, CW - 16, 'td[0] ● → K 的 TD', BLUE, bold=True)
    T(CX, ry + 110, 'ep->hcpriv = ED：端点第一次提交时 ed_get 才建', 9.6, MUTED)
    path(f'M{hp[0]},{hp[1]} L{CX - 2},{ry + 17}', TEAL)
    hx, ex, tx2 = 890, 1060, 1260
    box(hx, ry, 150, 92, 'HCCA', '', ORA, ORA_BG)
    fld(hx + 8, ry + 26, 134, 'int_table[32] ●', ORA, bold=True)
    fld(hx + 8, ry + 47, 134, 'done_head ●', ORA, bold=True)
    fld(hx + 8, ry + 68, 134, 'frame_no', INK)
    box(ex, ry, 180, 92, 'ED', '键盘端点', ORA, ORA_BG)
    fld(ex + 8, ry + 26, 164, 'hwHeadP ● → TD', INK)
    fld(ex + 8, ry + 47, 164, 'hwTailP ● → dummy', INK)
    fld(ex + 8, ry + 68, 164, 'hwNextED → 下一个 ED', MUTED)
    box(tx2, ry, 200, 92, 'TD', 'K 的', ORA, ORA_BG)
    fld(tx2 + 8, ry + 26, 184, 'hwCBP → kbd->new', INK)
    fld(tx2 + 8, ry + 47, 184, 'hwNextTD → dummy', INK)
    fld(tx2 + 8, ry + 68, 184, 'urb ● · ed', PUR, bold=True)
    box(tx2, ry + 104, 200, 30, 'dummy TD', '队尾，主控停在这', GRAY, GRAY_BG)
    path(f'M{CX + CW},{ry + 36} L{CX + CW + 6},{ry + 36} L{CX + CW + 6},{ry - 8} L{ex + 90},{ry - 8} L{ex + 90},{ry - 2}', BLUE)
    path(f'M{CX + CW},{ry + 78} L{CX + CW + 12},{ry + 78} L{CX + CW + 12},{ry + 146} L{tx2 + 100},{ry + 146} L{tx2 + 100},{ry + 136}', BLUE)
    path(f'M{hx + 142},{ry + 36} L{ex - 2},{ry + 36}', ORA)
    path(f'M{ex + 172},{ry + 36} L{tx2 - 2},{ry + 36}', ORA)
    path(f'M{hx + 142},{ry + 57} L{hx + 152},{ry + 57} L{hx + 152},{ry + 120} L{tx2 - 30},{ry + 120} L{tx2 - 30},{ry + 64} L{tx2 - 2},{ry + 64}', ORA, dash=True)
    T(hx + 158, ry + 115, '完成后主控把 TD 串进 done_head', 9.6, ORA, weight='bold')
    back(tx2 + 190, ry + 78, ktgt, ry + 176, 'td->urb：从 done_head 的 TD 找回 K')
    y = ry + 196

    # ---------------- EHCI
    ry = y
    T(40, ry + 14, 'EHCI：periodic[] 帧表 → QH → qTD，主控把 qTD 的 Active 位清 0', 13, BRN, weight='bold')
    ry += 22
    hp, ktgt = common(ry, True)
    box(CX, ry, CW, 114, 'ehci_qh', 'K 的 hcpriv = ep->hcpriv', BLUE, BLUE_BG)
    fld(CX + 8, ry + 26, CW - 16, 'hw ● → QH 硬件部分', BLUE, bold=True)
    fld(CX + 8, ry + 47, CW - 16, 'qtd_list ● → K 的 qTD', BLUE, bold=True)
    fld(CX + 8, ry + 68, CW - 16, 'intr_node ∈ ehci->intr_qh_list', INK)
    fld(CX + 8, ry + 89, CW - 16, 'dummy ● · qh_next（影子链）', MUTED)
    path(f'M{hp[0]},{hp[1]} L{CX - 2},{ry + 17}', TEAL)
    px, qx, dx_ = 890, 1060, 1260
    box(px, ry, 150, 70, 'periodic[1024]', '', ORA, ORA_BG)
    fld(px + 8, ry + 26, 134, 'periodic[i] ● → QH', ORA, bold=True)
    fld(px + 8, ry + 47, 134, 'pshadow[i]（软件影子）', MUTED)
    box(qx, ry, 180, 92, 'QH（硬件部分）', '', ORA, ORA_BG)
    fld(qx + 8, ry + 26, 164, 'hw_next → 下一个 QH', MUTED)
    fld(qx + 8, ry + 47, 164, 'hw_qtd_next ● → qTD', INK)
    fld(qx + 8, ry + 68, 164, 'hw_token（overlay）', INK)
    box(dx_, ry, 200, 92, 'qTD', 'K 的', ORA, ORA_BG)
    fld(dx_ + 8, ry + 26, 184, 'hw_token：Active=1 → 0', INK)
    fld(dx_ + 8, ry + 47, 184, 'hw_buf[0] → kbd->new', INK)
    fld(dx_ + 8, ry + 68, 184, 'urb ● · qtd_list', PUR, bold=True)
    box(dx_, ry + 104, 200, 30, 'dummy qTD', '', GRAY, GRAY_BG)
    path(f'M{CX + CW},{ry + 36} L{CX + CW + 6},{ry + 36} L{CX + CW + 6},{ry - 8} L{qx + 90},{ry - 8} L{qx + 90},{ry - 2}', BLUE)
    path(f'M{CX + CW},{ry + 57} L{CX + CW + 12},{ry + 57} L{CX + CW + 12},{ry + 146} L{dx_ + 100},{ry + 146} L{dx_ + 100},{ry + 136}', BLUE)
    T(CX + CW + 18, ry + 142, 'qtd_list 也串着 dummy', 9.4, BLUE)
    path(f'M{px + 142},{ry + 36} L{qx - 2},{ry + 36}', ORA)
    path(f'M{qx + 172},{ry + 57} L{dx_ - 2},{ry + 57}', ORA)
    back(dx_ + 190, ry + 78, ktgt, ry + 176, 'qtd->urb：scan_intr 扫 intr_qh_list，看到 Active=0 的 qTD，找回 K')
    y = ry + 196

    # ---------------- xHCI
    ry = y
    T(40, ry + 14, 'xHCI：设备上下文 → 传输环（TRB），完成写进事件环，事件里是 TRB 的地址', 13, BRN, weight='bold')
    ry += 22
    hp, ktgt = common(ry, True)
    box(CX, ry, CW, 92, 'urb_priv', 'K 的 hcpriv', BLUE, BLUE_BG)
    fld(CX + 8, ry + 26, CW - 16, 'num_tds = 1', INK)
    fld(CX + 8, ry + 47, CW - 16, 'td[0]: urb ● · td_list ∈ ring->td_list', BLUE, bold=True)
    fld(CX + 8, ry + 68, CW - 16, 'td[0]: 首 / 尾 TRB ● → 传输环', BLUE, bold=True)
    box(CX, ry + 100, CW, 40, 'xhci_virt_ep', '', BLUE, BLUE_BG)
    fld(CX + 120, ry + 110, CW - 128, 'ring ● → 传输环', BLUE, bold=True)
    path(f'M{hp[0]},{hp[1]} L{CX - 2},{ry + 17}', TEAL)
    cx_, rx_, ex_ = 890, 1060, 1260
    box(cx_, ry, 150, 70, 'DCBAA[slot]', '', ORA, ORA_BG)
    fld(cx_ + 8, ry + 26, 134, '→ 设备上下文', INK)
    fld(cx_ + 8, ry + 47, 134, 'EP 上下文 TR Deq ●', ORA, bold=True)
    box(rx_, ry, 180, 92, '传输环', 'xhci_ring', ORA, ORA_BG)
    fld(rx_ + 8, ry + 26, 164, 'Normal TRB → kbd->new', INK)
    fld(rx_ + 8, ry + 47, 164, 'enqueue / dequeue', MUTED)
    fld(rx_ + 8, ry + 68, 164, 'td_list ● → td[0]', BLUE)
    box(ex_, ry, 200, 70, '事件环', 'interrupter 0', ORA, ORA_BG)
    fld(ex_ + 8, ry + 26, 184, 'Transfer Event：TRB 地址 ●', INK)
    fld(ex_ + 8, ry + 47, 184, 'ERDP（CPU 读到哪）', MUTED)
    path(f'M{CX + CW},{ry + 78} L{rx_ - 2},{ry + 78}', BLUE)
    path(f'M{CX + CW},{ry + 120} L{CX + CW + 30},{ry + 120} L{CX + CW + 30},{ry + 86} L{rx_ - 2},{ry + 86}', BLUE)
    path(f'M{cx_ + 142},{ry + 57} L{rx_ - 2},{ry + 57}', ORA)
    path(f'M{ex_ + 100},{ry + 72} L{ex_ + 100},{ry + 110} L{rx_ + 120},{ry + 110} L{rx_ + 120},{ry + 94}', ORA, dash=True)
    T(rx_ + 126, ry + 124, '事件指回完成的 TRB', 9.6, ORA, weight='bold')
    tx_, ty_ = ktgt
    path(f'M{CX + CW},{ry + 56} L{CX + CW + 16},{ry + 56} L{CX + CW + 16},{ry + 176} L{tx_ + 30},{ry + 176} L{tx_ + 30},{ty_ + 10}', PUR, dash=True, w=1.6)
    T(tx_ + 36, ry + 171, 'handle_tx_event：按事件里的 TRB 地址在 ring->td_list 里找到 td，td->urb 找回 K', 9.6, PUR, weight='bold')
    y = ry + 196

    lines = [
        '· 和 dwc2 对比：dwc2 的进度在软件里（工单 → offsetof → 记录 → urb）；这三种主控的进度在描述符里（TD / qTD / TRB），主控用 DMA 自己沿着链表或环往下走，'
        'CPU 完成时顺着描述符里的 urb 指针找回 URB。',
        '· 软件队列只剩两处：giveback 的 BH 链表（EHCI / xHCI 设了 HCD_BH，URB 用自己的 urb_list 挂到 hcd->high_prio_bh），',
        '  和 Hub 事件的 usb_hub_wq（hub->events 嵌在 struct usb_hub 里，hub_event 用 container_of 找回 hub，和 dwc2 的记录一个思路）。',
        '· usbkbd 不排工单：usb_kbd_irq 在回调里直接上报按键、重新 usb_submit_urb（GFP_ATOMIC），新的 TD / qTD / TRB 又挂回主控的队列。',
    ]
    for i, s in enumerate(lines):
        T(40, y + 12 + i * 18, s, 11.5, INK, maxw=1420)
    return y + 12 + len(lines) * 18 + 6


# ------------------------------------------------------------------ dwc2 zoom figure: three real-scale levels + channel ownership
ZX0, ZX1 = 200, 1440
ZOWN = {'free': ('#f6f8fa', '#d0d7de'), 'cpu': (BLUE_BG, BLUE), 'hw': (TEAL_BG, TEAL), 'done': (ORA_BG, ORA),
        'spin': (PUR_BG, PUR)}
ZRUN = {'irq': (RED_BG, RED), 'tick': (RED, RED), 'kw': (BLUE_BG, BLUE), 'other': ('#f3f4f6', '#e5e7eb')}


def draw_zoom(y0):
    T(40, y0 + 22, 'dwc2 放大镜：CPU 和通道各走各的拍子，只在交接点碰一下（三层，每层都按真实比例）', 16, INK, weight='bold')
    T(40, y0 + 42, '第 1 层是两个键盘轮询周期（20 ms），第 2 层放大其中一次事务（400 µs，细竖线 = 125 µs 微帧），第 3 层放大 kworker 写寄存器的那几微秒。'
      '“接力棒”一行画通道 6 此刻归谁。时长按代码和 USB 规范估算，没有实测。', 12, MUTED, maxw=1420)

    def panel(top, title, t0, t1, unit, ticks, rows, rh=30):
        k = (ZX1 - ZX0) / (t1 - t0)
        X = lambda t: ZX0 + (t - t0) * k
        T(40, top + 14, title, 13, BRN, weight='bold')
        ry = {}
        y = top + 24
        for name, sub in rows:
            ry[name] = y
            R(40, y, 1420, rh, '#fff', '#eaeef2', 0, 1)
            T(48, y + (13 if sub else 19), name, 11.5, BLUE if name.startswith(('cpu', 'kworker', 'system', 'periodic')) else
              (TEAL if '接力棒' in name else GRAY), weight='bold')
            if sub:
                T(48, y + 25, sub, 9.5, MUTED)
            y += rh
        for t in ticks:
            t, lab = t if isinstance(t, tuple) else (t, f'{t:g} {unit}')
            o.append(f'<line x1="{X(t):.1f}" y1="{top + 24}" x2="{X(t):.1f}" y2="{y}" stroke="#d8dee4" stroke-width="1"/>')
            T(X(t), y + 13, lab, 9.5, MUTED, 'middle')
        return X, ry, y + 16

    def seg(X, y, a, b, kind, table, rh=30, label=None, lc=None, inside=False, lab_dx=3):
        fill, stroke = table[kind]
        x1, x2 = X(a), X(b)
        R(x1, y + 7, max(x2 - x1, 2), rh - 14, fill, stroke, 2, 1)
        if label:
            if inside:
                T((x1 + x2) / 2, y + rh / 2 + 4, label, 9.6, lc or stroke, 'middle', 'bold', maxw=x2 - x1 - 4)
            else:
                T(x2 + lab_dx, y + rh / 2 + 4, label, 9.6, lc or stroke, weight='bold')

    def zoom_link(X_up, a, b, y_up, y_down):
        xa, xb = X_up(a), X_up(b)
        o.append(f'<path d="M{xa:.1f},{y_up} L{ZX0},{y_down} L{ZX1},{y_down} L{xb:.1f},{y_up} Z" fill="#8250df" fill-opacity="0.05" '
                 f'stroke="#8250df" stroke-opacity="0.45" stroke-width="1" stroke-dasharray="4 3"/>')
        R(xa - 1, y_up - 6, max(xb - xa, 2) + 2, 6, 'none', PUR, 1, 1.2)

    # ---- level 1: 20 ms, two keyboard poll periods
    top1 = y0 + 62
    rows1 = [('通道 6 接力棒', '此刻归谁'), ('cpu0', '时钟 + 中断'), ('cpu1', ''), ('cpu2', ''), ('cpu3', '')]
    X1, r1, b1 = panel(top1, '① 两个轮询周期：0 – 20 ms（键盘 bInterval 10 ms = 1 jiffy）', 0, 20.5, 'ms', [0, 2.5, 5, 7.5, 10, 12.5, 15, 17.5, 20], rows1)
    for c in ('cpu0', 'cpu1', 'cpu2', 'cpu3'):
        seg(X1, r1[c], 0, 20.5, 'other', ZRUN)
    seg(X1, r1['通道 6 接力棒'], 0, 20.5, 'free', ZOWN)
    kw1 = {0: ('cpu3', 'cpu2'), 10: ('cpu1', 'cpu3'), 20: ('cpu3', 'cpu2')}
    for p in (0, 10, 20):
        seg(X1, r1['cpu0'], p, p + 0.003, 'tick', ZRUN)
        seg(X1, r1['cpu0'], p + 0.14, p + 0.26, 'irq', ZRUN)
        seg(X1, r1['cpu0'], p + 0.268, p + 0.275, 'irq', ZRUN)
        a, b = kw1[p]
        seg(X1, r1[a], p + 0.02, p + 0.05, 'kw', ZRUN)
        seg(X1, r1[b], p + 0.30, p + 0.33, 'kw', ZRUN)
        seg(X1, r1['通道 6 接力棒'], p + 0.044, p + 0.33, 'hw', ZOWN)
    T(X1(0.45), r1['通道 6 接力棒'] + 19, '← 每 10 ms 里只有约 0.3 ms 有事务（彩色细条），其余 9.7 ms 通道空着', 10.5, TEAL, weight='bold')
    T(X1(0.45), r1['cpu0'] + 19, '← 时钟中断 + 两次 IRQ 9（含中断里忙等约 0.12 ms）', 10.5, RED, weight='bold')
    T(X1(0.45), r1['cpu1'] + 19, '灰色 = 跑别的进程或空闲：USB 只占几道细缝', 10.5, MUTED)
    T(X1(10.45), r1['cpu1'] + 19, '← 这一圈 periodic_wq 的 kworker 落在 cpu1', 10.5, BLUE)
    T(X1(10.45), r1['cpu3'] + 19, '← system_wq 的 kworker 落在 cpu3（谁空闲谁跑）', 10.5, BLUE)
    T(X1(0.45), r1['cpu3'] + 19, '← periodic_wq 写寄存器', 10.5, BLUE)
    T(X1(0.45), r1['cpu2'] + 19, '← system_wq 取结果、放开通道', 10.5, BLUE)
    T(1452, top1 + 14, '每 10 ms：通道被硬件占用约 0.1 ms，CPU 花在 USB 上约 0.19 ms ≈ 单核 2%（四核合计约 0.5%）', 11, INK, 'end', 'bold')

    # ---- level 2: one transaction, 0 – 400 us
    top2 = b1 + 46
    zoom_link(X1, 0, 0.4, b1 - 16, top2 + 22)
    rows2 = [('高速总线', '主机 ↔ Hub'), ('全速总线', 'Hub TT ↔ 键盘'), ('通道 6 接力棒', '此刻归谁'), ('cpu0', '中断'),
             ('periodic_wq', 'kworker（cpu3）'), ('system_wq', 'kworker（cpu2）')]
    X2, r2, b2 = panel(top2, '② 放大一次事务：0 – 400 µs（idle 键盘：SSPLIT → ACK，TT 问键盘得 NAK，CSPLIT → NAK）', 0, 400, 'µs',
                       [(10, '10 µs · 微帧 n 开始'), (135, '135 µs · 微帧 n+1'), (260, '260 µs · 微帧 n+2'), (385, '385 µs · n+3')], rows2)
    seg(X2, r2['高速总线'], 136, 141, 'done', {'done': (ORA_BG, ORA)}, label='SSPLIT · ACK')
    seg(X2, r2['高速总线'], 262, 267, 'done', {'done': (ORA_BG, ORA)}, label='CSPLIT · NAK')
    seg(X2, r2['全速总线'], 165, 190, 'done', {'done': (ORA_BG, ORA)}, label='IN → 键盘 NAK（TT 自己去问，主机不管）')
    own = [(0, 44, 'free', ''), (44, 47, 'cpu', ''), (47, 140, 'hw', '硬件：等微帧，发 SSPLIT'), (140, 143, 'done', ''),
           (143, 260, 'spin', 'CPU 拿着不放：中断里等到微帧 n+2'), (260, 268, 'hw', ''), (268, 305, 'done', '已停 · 等 kworker'),
           (305, 330, 'cpu', ''), (330, 400, 'free', '空闲')]
    for a, b, kd, lab in own:
        seg(X2, r2['通道 6 接力棒'], a, b, kd, ZOWN, label=lab or None, inside=bool(lab), lc=ZOWN[kd][1])
    seg(X2, r2['cpu0'], 0, 3, 'tick', ZRUN, label='tick：retry_work 到期 → queue_work')
    seg(X2, r2['cpu0'], 140, 260, 'irq', ZRUN, label='IRQ 9：ACK → dwc2_wait_frame_delta 忙等 → 写 CSPLIT', inside=True)
    seg(X2, r2['cpu0'], 268, 275, 'irq', ZRUN, label='IRQ 9：NAK → 屏蔽 → schedule_work')
    seg(X2, r2['periodic_wq'], 20, 50, 'kw', ZRUN, label='retry_work → rx_start → 睡')
    seg(X2, r2['system_wq'], 300, 330, 'kw', ZRUN, label='urb_work：NAK → 放开 → retry 1 jiffy')
    for t, la, lb, col in ((47, 'periodic_wq', '通道 6 接力棒', BLUE), (140, '通道 6 接力棒', 'cpu0', RED),
                           (260, 'cpu0', '通道 6 接力棒', BLUE), (268, '通道 6 接力棒', 'cpu0', RED)):
        ya, yb = r2[la] + (23 if r2[la] < r2[lb] else 7), r2[lb] + (7 if r2[la] < r2[lb] else 23)
        o.append(f'<path d="M{X2(t):.1f},{ya} L{X2(t):.1f},{yb}" stroke="{col}" stroke-width="1.6" marker-end="url(#s{col[1:]})"/>')

    # ---- level 3: the register writes, 44 – 50.5 us
    top3 = b2 + 46
    zoom_link(X2, 44, 50.5, b2 - 16, top3 + 22)
    rows3 = [('cpu3', 'rx_start（持 usb_lock）'), ('通道 6 接力棒', '此刻归谁')]
    X3, r3, b3 = panel(top3, '③ 放大交接：kworker 写寄存器的几微秒（每次 MMIO 约 0.3 – 0.6 µs，估算）', 44, 50.5, 'µs', [44, 45, 46, 47, 48, 49, 50], rows3, rh=34)
    steps = [(44.0, 44.5, 'rd HCCHAR'), (44.5, 44.8, 'HCINT 清'), (44.8, 45.1, 'HCINTMSK'), (45.1, 45.4, 'HCSPLT'),
             (45.4, 45.7, 'HCDMA'), (45.7, 46.0, 'HCTSIZ'), (46.0, 46.6, 'HAINTMSK |= 6'), (46.6, 46.9, 'CHENA'),
             (46.9, 47.4, 'rd HFNUM')]
    for a, b, lab in steps:
        seg(X3, r3['cpu3'], a, b, 'kw', ZRUN, rh=34, label=lab, inside=True)
    seg(X3, r3['cpu3'], 47.4, 50.5, 'other', ZRUN, rh=34, label='放锁、return → kworker 看队列空了就 sleep → scheduler 换别的进程', inside=True, lc=MUTED)
    seg(X3, r3['通道 6 接力棒'], 44, 46.9, 'cpu', ZOWN, rh=34, label='CPU 拿着：可以随便写通道 6 的寄存器', inside=True)
    seg(X3, r3['通道 6 接力棒'], 46.9, 50.5, 'hw', ZOWN, rh=34, label='硬件拿着：CPU 不再碰 HCxxx(6)，直到 CHHLTD → IRQ 9', inside=True)
    o.append(f'<path d="M{X3(46.9):.1f},{r3["cpu3"] + 27} L{X3(46.9):.1f},{r3["通道 6 接力棒"] + 7}" stroke="{BLUE}" stroke-width="2" '
             f'marker-end="url(#s{BLUE[1:]})"/>')
    T(X3(46.9) + 6, r3['通道 6 接力棒'] - 1, '交棒', 10, BLUE, weight='bold')

    # ---- legend + takeaways
    ly = b3 + 14
    x = 40
    for kd, s in (('free', '空闲：没有事务'), ('cpu', 'CPU 拿着：写寄存器 / 取结果 / 放开'), ('hw', '硬件拿着：CHENA 之后发包、收应答'),
                  ('done', '已停：结果在 HCINT，等 CPU 来取'), ('spin', 'CPU 拿着不放：中断里忙等下一个微帧')):
        fill, stroke = ZOWN[kd]
        R(x, ly, 24, 12, fill, stroke, 2, 1)
        T(x + 30, ly + 10, s, 11, INK)
        x += 44 + tw(s, 11)
    notes = [
        '· 拍子不同：通道跟着 USB 微帧走（125 µs 一格，TT 跟 1 ms 全速帧）；CPU 跟着调度器走，只有时钟到期或 IRQ 9 来了才被叫来。两边不互相等，只在交棒点碰头。',
        '· 交棒只有三种：kworker 写 CHENA 把通道交给硬件；通道停下发 IRQ 9 把结果交回 CPU；CPU 取完结果把通道放开，留给下一个请求。',
        '· 拿着棒的一方才能动通道 6：CPU 写完 CHENA 就不再碰它的寄存器；HAINTMSK 在 IRQ 里屏蔽、下次写通道时才打开，所以一次事务只交回一次。',
        '· 唯一“陪着等”的地方是 split：ACK 之后要等到微帧 n+2 才能发 CSPLIT，dwc2 在 cpu0 的中断里忙等（紫色）。控制传输整段都这样，见下面泳道 ⑤。',
    ]
    for i, s in enumerate(notes):
        T(40, ly + 36 + i * 18, s, 11.8, INK, maxw=1420)
    return ly + 36 + len(notes) * 18 + 6


# ------------------------------------------------------------------ dwc2 swimlane timeline (static)
TL_WINS = [(0.0, 0.8, '① 空闲轮询：键盘 NAK'), (5.0, 5.5, '② 通道 7 问 Hub'), (10.0, 10.8, '③ 下一圈（cpu2 正忙）'),
           (20.0, 21.4, '④ 按下 l：DATA → 交还 → 重新提交'), (30.0, 31.0, '⑤ 控制传输：CPU 轮询通道 0')]
TL_X0, TL_X1, TL_GAP = 214, 1452, 40
TL_K = (TL_X1 - TL_X0 - TL_GAP * (len(TL_WINS) - 1)) / sum(b - a for a, b, _ in TL_WINS)
TL_LANES = [('cpu0', '中断都在这里'), ('cpu1', ''), ('cpu2', ''), ('cpu3', ''), ('通道 0', '控制 · 不开中断'), ('通道 6', '键盘 EP1 IN'), ('通道 7', 'Hub EP1 IN'),
            ('高速总线', '主机 ↔ Hub'), ('全速总线', 'Hub TT ↔ 键盘')]
TL_LH = 50


def tx(t):
    x = TL_X0
    for a, b, _ in TL_WINS:
        if a - 1e-9 <= t <= b + 1e-9:
            return x + (t - a) * TL_K
        x += (b - a) * TL_K + TL_GAP
    raise ValueError(t)


def draw_timeline(y0):
    T(40, y0 + 22, 'dwc2 泳道时间线：CPU 处理工单和通道 / 总线上的事务同时进行，只在“写寄存器”和“中断”两点交汇', 16, INK, weight='bold')
    T(40, y0 + 42, '横轴是时间（五个窗口，中间省略的几毫秒里通道空闲、CPU 跑别的）；细竖线 = 125 µs 微帧。CPU 上各段的长短是示意，没有实测；'
      '中断落在 cpu0 是日志里看到的（kbd7: IRQ 9 cpu0）。⑤ 是例外：控制传输不开中断，CPU 原地轮询通道。', 12, MUTED, maxw=1420)
    top = y0 + 92
    lane_y = {name: top + i * TL_LH for i, (name, _) in enumerate(TL_LANES)}
    bot = top + len(TL_LANES) * TL_LH
    # window headers, microframe grid, breaks
    x = TL_X0
    for i, (a, b, title) in enumerate(TL_WINS):
        w = (b - a) * TL_K
        R(x, top - 30, w, 22, '#f6f8fa', '#d0d7de', 4, 1)
        T(x + 6, top - 15, title, 11.5, BRN, weight='bold', maxw=w - 10)
        t = a
        while t <= b + 1e-9:
            gx = tx(t)
            major = abs((t * 4) - round(t * 4)) < 1e-6
            o.append(f'<line x1="{gx:.1f}" y1="{top}" x2="{gx:.1f}" y2="{bot}" stroke="{"#d0d7de" if major else "#eef1f4"}" stroke-width="1"/>')
            if major:
                T(gx, bot + 14, f'{t:g} ms', 9.5, MUTED, 'middle')
            t += 0.125
        x += w
        if i < len(TL_WINS) - 1:
            gap_ms = TL_WINS[i + 1][0] - b
            for dx in (8, 16):
                o.append(f'<path d="M{x + dx},{top - 4} l8,{bot - top + 8}" stroke="#afb8c1" stroke-width="1.2" fill="none"/>')
            T(x + TL_GAP / 2, top - 34, f'…{gap_ms:g} ms…', 9.5, MUTED, 'middle')
            x += TL_GAP
    for i, (name, sub) in enumerate(TL_LANES):
        ly = lane_y[name]
        R(40, ly, 1420, TL_LH, '#fff' if i % 2 else '#fafbfc', '#eaeef2', 0, 1)
        col = BLUE if name.startswith('cpu') else (TEAL if name.startswith('通道') else GRAY)
        T(50, ly + 21, name, 12.5, col, weight='bold')
        if sub:
            T(50, ly + 37, sub, 10, MUTED)
    # vertical lines on top of the lane backgrounds again (lanes were drawn over them)
    x = TL_X0
    for i, (a, b, _) in enumerate(TL_WINS):
        t = a
        while t <= b + 1e-9:
            gx = tx(t)
            major = abs((t * 4) - round(t * 4)) < 1e-6
            o.append(f'<line x1="{gx:.1f}" y1="{top}" x2="{gx:.1f}" y2="{bot}" stroke="{"#d8dee4" if major else "#eef1f4"}" stroke-width="1"/>')
            t += 0.125

    KIND = {'irq': (RED, RED_BG), 'kw': (BLUE, BLUE_BG), 'other': (GRAY, GRAY_BG), 'ch': (TEAL, TEAL_BG),
            'bus': (ORA, ORA_BG), 'tick': (RED, '#fff'), 'spin': (PUR, PUR_BG)}

    def bar(lane, t1, t2, kind, label, pos='up'):
        fg, bg = KIND[kind]
        x1, x2 = tx(t1), tx(t2)
        ly = lane_y[lane]
        R(x1, ly + 18, max(x2 - x1, 4), 14, bg, fg, 3, 1.2)
        T(x1 + 1, ly + (13 if pos == 'up' else 45), label, 9.6, fg, weight='bold' if kind != 'other' else 'normal',
          mono=kind in ('kw', 'irq', 'tick', 'spin'))

    def arr(t, la, lb, kind, label=None, dt=0.0):
        col = {'start': BLUE, 'irq': RED, 'wake': ORA, 'poll': PUR}[kind]
        x1, x2 = tx(t), tx(t + dt)
        ya = lane_y[la] + (32 if lane_y[la] < lane_y[lb] else 18)
        yb = lane_y[lb] + (18 if lane_y[la] < lane_y[lb] else 32)
        dash = {'wake': ' stroke-dasharray="4 3"', 'poll': ' stroke-dasharray="1.5 2.5"'}.get(kind, '')
        o.append(f'<path d="M{x1:.1f},{ya} L{x2:.1f},{yb}" stroke="{col}" stroke-width="1.5" fill="none"{dash} '
                 f'marker-end="url(#s{col[1:]})"/>')
        if label:
            T(x2 + 3, (ya + yb) / 2 + 3, label, 9.4, col, weight='bold')

    def split_cycle(t0, cpu, lane_cpu_label, result, other_cpu=None, data=False):
        # kworker writes channel 6 -> SSPLIT/ACK -> IRQ fast path busy-waits 2 uframes -> CSPLIT -> NAK/DATA -> IRQ -> work
        arr(t0, cpu, '通道 6', 'start')
        bar('通道 6', t0, t0 + 0.07, 'ch', 'SSPLIT')
        bar('高速总线', t0 + 0.01, t0 + 0.07, 'bus', 'SSPLIT→ACK')
        arr(t0 + 0.07, '通道 6', 'cpu0', 'irq')
        bar('cpu0', t0 + 0.07, t0 + 0.25, 'irq', 'IRQ 快路径：忙等 2 微帧')
        bar('全速总线', t0 + 0.09, t0 + 0.2, 'bus', 'TT 发 IN → ' + ('DATA0 8 B' if data else 'NAK'))
        arr(t0 + 0.25, 'cpu0', '通道 6', 'start')
        bar('通道 6', t0 + 0.25, t0 + 0.32, 'ch', 'CSPLIT', 'down')
        bar('高速总线', t0 + 0.26, t0 + 0.32, 'bus', 'CSPLIT→' + ('DATA0' if data else 'NAK'), 'down')
        arr(t0 + 0.32, '通道 6', 'cpu0', 'irq')
        bar('cpu0', t0 + 0.32, t0 + 0.36, 'irq', 'IRQ：schedule_work', 'down')

    # ① idle poll on channel 6
    bar('cpu0', 0.0, 0.015, 'tick', 'tick')
    arr(0.015, 'cpu0', 'cpu3', 'wake', None, 0.02)
    bar('cpu3', 0.04, 0.09, 'kw', 'periodic_wq：rx_start')
    bar('cpu1', 0.0, 0.8, 'other', 'sh / 其他进程', 'down')
    split_cycle(0.09, 'cpu3', 'periodic_wq', 'NAK')
    arr(0.45, 'cpu0', 'cpu2', 'wake', None, 0.03)
    bar('cpu2', 0.5, 0.62, 'kw', 'system_wq：NAK → retry(1)', 'up')
    # ② channel 7 asks the hub while CPUs do other things
    bar('cpu0', 5.0, 5.015, 'tick', 'tick')
    arr(5.015, 'cpu0', 'cpu1', 'wake', None, 0.02)
    bar('cpu1', 5.04, 5.1, 'kw', 'hub_wq：写通道 7')
    arr(5.1, 'cpu1', '通道 7', 'start')
    bar('通道 7', 5.1, 5.19, 'ch', 'IN')
    bar('高速总线', 5.11, 5.19, 'bus', 'IN→Hub NAK')
    arr(5.19, '通道 7', 'cpu0', 'irq')
    bar('cpu0', 5.19, 5.22, 'irq', 'IRQ：queue_work', 'down')
    arr(5.22, 'cpu0', 'cpu1', 'wake', None, 0.03)
    bar('cpu1', 5.27, 5.36, 'kw', 'hub_wq：NAK → retry(26)', 'down')
    bar('cpu2', 5.0, 5.5, 'other', 'usbnet 收包 / 其他进程', 'down')
    # ③ the next round: cpu2 busy, the system_wq kworker lands on cpu1
    bar('cpu0', 10.0, 10.015, 'tick', 'tick')
    arr(10.015, 'cpu0', 'cpu3', 'wake', None, 0.02)
    bar('cpu3', 10.04, 10.09, 'kw', 'periodic_wq：rx_start')
    bar('cpu2', 10.0, 10.8, 'other', '其他进程占着 cpu2', 'down')
    split_cycle(10.09, 'cpu3', 'periodic_wq', 'NAK')
    arr(10.45, 'cpu0', 'cpu1', 'wake', None, 0.03)
    bar('cpu1', 10.5, 10.62, 'kw', 'system_wq：NAK → retry(1)', 'down')
    # ④ key press
    bar('cpu0', 20.0, 20.015, 'tick', 'tick')
    arr(20.015, 'cpu0', 'cpu3', 'wake', None, 0.02)
    bar('cpu3', 20.04, 20.09, 'kw', 'periodic_wq：rx_start')
    split_cycle(20.09, 'cpu3', 'periodic_wq', 'DATA', data=True)
    o.append(f'<text x="{tx(20.30):.1f}" y="{lane_y["通道 6"] + 13}" font-size="9.6" fill="{ORA}" font-weight="bold">DMA → kbd-&gt;report</text>')
    arr(20.45, 'cpu0', 'cpu2', 'wake', None, 0.03)
    bar('cpu2', 20.5, 20.7, 'kw', 'system_wq：giveback → irq_complete', 'down')
    arr(20.7, 'cpu2', 'cpu1', 'wake', None, 0.04)
    bar('cpu1', 20.76, 21.0, 'kw', 'usbkbd_wq：KEY_L · 重新提交', 'down')
    arr(21.0, 'cpu1', '通道 6', 'start')
    bar('通道 6', 21.0, 21.07, 'ch', 'SSPLIT')
    bar('高速总线', 21.01, 21.07, 'bus', 'SSPLIT→ACK')
    arr(21.07, '通道 6', 'cpu0', 'irq')
    bar('cpu0', 21.07, 21.25, 'irq', 'IRQ 快路径…')
    bar('全速总线', 21.09, 21.2, 'bus', 'TT 发 IN → NAK')
    bar('cpu3', 21.08, 21.4, 'other', 'sh：read() 拿到 l', 'down')
    # ⑤ control transfer on channel 0: no IRQ, the hub kworker spins on HCINT; channel 6 keeps going on IRQs meanwhile
    bar('cpu1', 30.0, 30.05, 'kw', 'hub_event_worker')
    bar('cpu1', 30.05, 30.68, 'spin', 'GET_STATUS：一直读 HCINT，不睡', 'down')
    for t1, t2, lab, pos in ((30.05, 30.09, 'SETUP', 'up'), (30.22, 30.26, 'IN→NAK', 'down'),
                             (30.45, 30.49, 'IN→4 B', 'up'), (30.62, 30.66, 'OUT', 'down')):
        arr(t1, 'cpu1', '通道 0', 'start')
        bar('通道 0', t1, t2, 'ch', lab, pos)
        bar('高速总线', t1 + 0.005, t2, 'bus', '')
        arr(t2, '通道 0', 'cpu1', 'poll')
    bar('cpu1', 30.68, 30.78, 'kw', '')
    bar('cpu0', 30.0, 30.015, 'tick', 'tick')
    arr(30.015, 'cpu0', 'cpu3', 'wake', None, 0.02)
    bar('cpu3', 30.04, 30.1, 'kw', 'periodic_wq')
    split_cycle(30.1, 'cpu3', 'periodic_wq', 'NAK')
    arr(30.46, 'cpu0', 'cpu2', 'wake', None, 0.03)
    bar('cpu2', 30.51, 30.63, 'kw', 'system_wq：retry(1)', 'down')
    # legend + takeaways
    ly = bot + 30
    items = [(BLUE, '— 写寄存器：CPU 启动通道（写完就走，不等结果）', False), (RED, '— 中断：通道停下 → IRQ 9（cpu0）', False),
             (ORA, '- - queue_work + wakeup：另一个 CPU 的 scheduler 稍后才挑中 kworker', True),
             (PUR, '⋯ 轮询：CPU 自己读 HCINT（控制传输）', 'dot')]
    x = 40
    for col, s, dash in items:
        o.append(f'<path d="M{x},{ly - 4} h26" stroke="{col}" stroke-width="2"' +
                 (' stroke-dasharray="1.5 2.5"' if dash == 'dot' else ' stroke-dasharray="4 3"' if dash else '') +
                 f' marker-end="url(#s{col[1:]})"/>')
        T(x + 32, ly, s.split(' ', 1)[1], 11, col, weight='bold')
        x += 40 + tw(s, 11)
    x = 40
    for kind, s in (('irq', '中断上下文'), ('kw', 'kworker 执行工单'), ('other', '其他进程'), ('ch', '通道在跑（CHENA → 停）'), ('bus', '总线上的包'), ('spin', '空转等通道')):
        fg, bg = KIND[kind]
        R(x, ly + 12, 26, 12, bg, fg, 3, 1.2)
        T(x + 32, ly + 22, s, 11, INK)
        x += 50 + tw(s, 11)
    notes = [
        '· 通道和 Hub 的 TT 在总线上跑的时候，四个 CPU 都在做别的事；两边只在“写寄存器”（蓝）和“中断”（红）两点交汇，数据靠 DMA 直接进 kbd->report。',
        '· 中断总在 cpu0，工单由 scheduler 放到当时空闲的 CPU：③ 里 cpu2 被别的进程占着，system_wq 的 kworker 就跑在 cpu1 上。',
        '· split 的 ACK → CSPLIT 在中断里忙等两个微帧（dwc2_wait_frame_delta，最多 500 µs），不经调度器；NAK / 完成则要排工单，晚一点才在线程里处理。'
        '这段时间 TT 正在全速总线上问键盘。',
        '· HAINTMSK 握手：dwc2_irq 先屏蔽通道 6，再排工单；下一次写通道（rx_start）才重新打开，所以一次事务只会产生一个工单。',
        '· ⑤ 控制传输（通道 0）从不打开 HAINTMSK：Hub kworker 写完 CHENA 后在 channel_xfer() 里反复读 HCINT（紫色点线），NAK 就 udelay(100) 重发；',
        '  SETUP、数据、状态三个阶段一路空转到底，cpu1 干不了别的。同一时间通道 6 的键盘轮询照样走中断和工单，其他 CPU 也不受影响。',
    ]
    for i, s in enumerate(notes):
        T(40, ly + 48 + i * 18, s, 11.8, INK, maxw=1420)
    return ly + 48 + len(notes) * 18 + 6


# ------------------------------------------------------------------ JS + bake
JS = r'''
(function(){
var A=window.HCDTOK, HS=['dwc2','ohci','ehci','xhci'], h='dwc2', k=0, timer=null;
function $(i){return document.getElementById(i);}
var CL={r:['#ffebe9','#cf222e'],b:['#ddf4ff','#0969da'],g:['#f6f8fa','#6e7781'],o:['#fff1e5','#bc4c00'],t:['#dcf5f3','#0a7a83'],p:['#fbefff','#8250df']};
function mv(e,x,y,v){e.style.transform='translate('+x+'px,'+y+'px)'; e.style.opacity=v?1:0;}
function paint(pre,v){var c=CL[v[4]]||CL.g; $(pre+'_bg').setAttribute('fill',c[0]); $(pre+'_bg').setAttribute('stroke',c[1]);
  var s=$(pre+'_st'); s.textContent=v[3]||''; s.setAttribute('fill',c[1]);}
function show(n){
  var D=A[h].beats; k=Math.max(0,Math.min(D.length-1,n)); var b=D[k];
  HS.forEach(function(x){ $('st_'+x).setAttribute('display',x===h?'inline':'none'); });
  for(var t in b.tok){ var v=b.tok[t]; mv($('tok_'+t),v[0],v[1],v[2]); paint('tok_'+t,v); $('tok_'+t+'_nm').textContent=A[h].names[t]; }
  HS.forEach(function(x){ var dd=A[x].beats[0].d; for(var did in dd){ var e=$('d_'+x+'_'+did);
    if(x!==h){ e.style.opacity=0; continue; } var v=b.d[did]; mv(e,v[0],v[1],v[2]); paint('d_'+x+'_'+did,v); } });
  var g=$('dyn'); while(g.firstChild) g.removeChild(g.firstChild);
  var doc=new DOMParser().parseFromString('<svg xmlns="http://www.w3.org/2000/svg">'+A[h].dyn[k]+'</svg>','image/svg+xml');
  var ch=doc.documentElement.childNodes; for(var i=0;i<ch.length;i++) g.appendChild(document.importNode(ch[i],true));
}
function stop(){ if(timer){clearInterval(timer); timer=null; $('b_auto_t').textContent='▶▶ 自动';} }
HS.forEach(function(x){ $('hb_'+x).addEventListener('click',function(){ stop(); var s=A[h].beats[k].s; h=x;
  var D=A[h].beats; for(var i=0;i<D.length;i++) if(D[i].s===s){show(i);return;} show(0); }); });
$('b_restart').addEventListener('click',function(){stop();show(0);});
$('b_prev').addEventListener('click',function(){stop();show(k-1);});
$('b_next').addEventListener('click',function(){stop();show(k+1);});
$('b_auto').addEventListener('click',function(){ if(timer){stop();return;} $('b_auto_t').textContent='■ 停止';
  timer=setInterval(function(){ if(k>=A[h].beats.length-1){stop();return;} show(k+1); },2800); });
for(var s=0;s<%NSTEP%;s++)(function(s){ $('chip'+s).addEventListener('click',function(){stop();
  var D=A[h].beats; for(var i=0;i<D.length;i++) if(D[i].s===s){show(i);return;} }); })(s);
document.addEventListener('keydown',function(e){ if(e.key==='ArrowRight'){stop();show(k+1);} if(e.key==='ArrowLeft'){stop();show(k-1);} });
show(0);
})();
'''


def bake(body, h, beats, dyns, k):
    b = beats[k]

    def settext(i, v):
        nonlocal body
        body = re.sub(rf'(<text id="{re.escape(i)}"[^>]*>)[^<]*(</text>)', lambda m: m.group(1) + esc(v or '') + m.group(2), body, count=1)

    def setattr_(i, a, v):
        nonlocal body

        def f(m):
            tag = m.group(0)
            if f' {a}="' in tag:
                return re.sub(rf' {a}="[^"]*"', f' {a}="{v}"', tag)
            return tag.replace(f'id="{i}"', f'id="{i}" {a}="{v}"', 1)
        body = re.sub(rf'<[a-z]+ id="{re.escape(i)}"[^>]*>', f, body, count=1)

    for hh in HCS:
        setattr_(f'st_{hh}', 'display', 'inline' if hh == h else 'none')
    for tid, v in b['tok'].items():
        body = body.replace(f'<g id="tok_{tid}" class="tk">',
                            f'<g id="tok_{tid}" class="tk" transform="translate({v[0]},{v[1]})" opacity="{v[2]}">', 1)
        bg, fg = DCOLS[v[4]][1], DCOLS[v[4]][0]
        setattr_(f'tok_{tid}_bg', 'fill', bg)
        setattr_(f'tok_{tid}_bg', 'stroke', fg)
        setattr_(f'tok_{tid}_st', 'fill', fg)
        settext(f'tok_{tid}_st', v[3])
        settext(f'tok_{tid}_nm', TOKNAME[h][tid])
    for did, v in b['d'].items():
        body = body.replace(f'<g id="d_{h}_{did}" class="tk" opacity="0">',
                            f'<g id="d_{h}_{did}" class="tk" transform="translate({v[0]},{v[1]})" opacity="{v[2]}">', 1)
        bg, fg = DCOLS[v[4]][1], DCOLS[v[4]][0]
        setattr_(f'd_{h}_{did}_bg', 'fill', bg)
        setattr_(f'd_{h}_{did}_bg', 'stroke', fg)
        setattr_(f'd_{h}_{did}_st', 'fill', fg)
        settext(f'd_{h}_{did}_st', v[3])
    body = body.replace('<g id="dyn"></g>', '<g id="dyn">' + dyns[k] + '</g>', 1)
    return body


def main():
    o.clear()
    allb = {h: build_beats(h) for h in HCS}
    bottom = draw_static()
    H = int(draw_tables(draw_timeline(draw_zoom(draw_wqmap_linux(draw_wqmap(bottom + 16) + 16) + 16) + 16) + 16) + 10)
    dyns = {h: [dyn_svg(h, allb[h], k) for k in range(len(allb[h]))] for h in HCS}
    cols = {INK, MUTED, GREEN, BLUE, YEL, RED, PUR, ORA, GRAY, TEAL, BRN}
    defs = ''.join(f'<marker id="m{c[1:]}" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" '
                   f'orient="auto-start-reverse"><path d="M0,0 L10,5 L0,10 z" fill="{c}"/></marker>' for c in cols) + \
        ''.join(f'<marker id="s{c[1:]}" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="5" markerHeight="5" '
                f'orient="auto"><path d="M0,0 L10,5 L0,10 z" fill="{c}"/></marker>' for c in (TEAL, PUR, GRAY, BLUE, RED, ORA, BRN))
    style = ('<style>.tk{transition:transform .75s ease, opacity .45s ease;}.btn:hover rect{stroke:#ff8c00;}'
             '.flow{stroke-dasharray:7 5;animation:flow 1s linear infinite;}@keyframes flow{to{stroke-dashoffset:-24;}}</style>')
    static = '\n'.join(o)
    body = bake(static, 'dwc2', allb['dwc2'], dyns['dwc2'], 0)
    data = {h: {'beats': [dict(s=b['s'], tok=b['tok'], d=b['d']) for b in allb[h]], 'dyn': dyns[h], 'names': TOKNAME[h]} for h in HCS}
    script = ('<script type="text/javascript"><![CDATA[\nwindow.HCDTOK=' +
              json.dumps(data, ensure_ascii=False, separators=(',', ':')).replace(']]>', ']]\\u003e') + ';\n' +
              JS.replace('%NSTEP%', str(len(STEP_DWC2))) + ']]></script>')
    head = (f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" viewBox="0 0 {W} {H}" font-family="{FONT}">\n'
            f'<defs>{defs}</defs>')
    svg = head + style + f'\n<rect width="{W}" height="{H}" fill="#ffffff"/>\n' + body + '\n' + script + '\n</svg>\n'
    open(OUT, 'w', encoding='utf-8').write(svg)
    print(OUT, W, H, {h: len(allb[h]) for h in HCS}, 'beats')
    if os.environ.get('HCDTOK_BAKE'):                # debug: one static SVG per beat, no script
        d = os.environ['HCDTOK_BAKE']
        for h in HCS:
            for k in range(len(allb[h])):
                one = head + f'\n<rect width="{W}" height="{H}" fill="#ffffff"/>\n' + bake(static, h, allb[h], dyns[h], k) + '\n</svg>\n'
                open(os.path.join(d, f'{h}{k:02d}.svg'), 'w', encoding='utf-8').write(one)


if __name__ == '__main__':
    main()
