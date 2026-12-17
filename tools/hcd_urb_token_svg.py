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
HCS = ['ohci', 'ehci', 'xhci']
HNAME = {'ohci': 'OHCI', 'ehci': 'EHCI', 'xhci': 'xHCI'}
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
CY = TOP + 330                       # band C column headers
HH = 100                              # header height
SLOT0 = CY + HH + 12
CBOT = SLOT0 + 3 * 38 + 6             # bottom of the slot area
BANDC_BOT = CBOT + 10
COLS = {'sch': (230, 190), 'hq': (432, 240), 'kq': (684, 240), 'hc': (936, 210), 'dn': (1158, 302)}
DEV = (COLS['hc'][0], SLOT0 + 20, COLS['hc'][1], CBOT - SLOT0 - 20)
PLACES = {'hdrv': (PX[0], AY), 'cb': (PX[1], AY), 'kdrv': (PX[2], AY), 'dead': (PX[3], AY),
          'hep': (PX[0], BY), 'kep': (PX[1], BY), 'bhq': (PX[2], BY), 'unl': (PX[3], BY)}
GUT = {'bh': (AY, PH), 'irq': (BY, PH), 'wq': (CY, 120)}
TOKW, TOKH = 136, 36
DW, DH = 196, 32                      # descriptor tokens
DWC = 168                             # the command TRB (sch column)

BOX = {}
for _k, (_x, _y) in PLACES.items():
    BOX[_k] = (_x, _y, PW, PH)
for _k, (_x, _w) in COLS.items():
    BOX[_k] = (_x, CY, _w, HH)
BOX['dev'] = DEV
BOX['cmd'] = (COLS['sch'][0] + 10, SLOT0, DWC, DH)
for _k, (_y, _h) in GUT.items():
    BOX[_k] = (GX, _y, GW, _h)


def token_xy(tid, place):
    x, y = PLACES[place]
    return (x + 10, y + 62) if tid == 'kbd' else (x + PW - 10 - TOKW, y + 62)


def desc_xy(col, i):
    x, _ = COLS[col]
    return x + 10, SLOT0 + i * 38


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
    if kb == 'cmd' and band(ka) == 'B':                               # a command TRB queued from band B
        cy = SLOT0 + DH / 2
        return [(x1, y1), (x1, GBC), (426, GBC), (426, cy), (x2 + DWC, cy)]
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
    'wq': {h: ('hub 线程', ['kworker “usb_hub_wq”', 'hub_event()', '枚举、probe、断开', '都在这里（可以睡眠）']) for h in HCS},
}
GUT_TXT['bh']['ohci'] = ('（OHCI 没有 BH）', ['hc_driver.flags 不含', 'HCD_BH：回调就在', 'ohci_irq 里直接调'])

PLACE_TXT = {
    'hdrv': ('hub 驱动持有', {h: 'hub->urb · hub_irq / hub_event' for h in HCS}),
    'cb': ('urb->complete() 回调中', {'ohci': '在 ohci_irq 里直接调（硬中断）', 'ehci': '在 BH 里调（softirq）',
                                     'xhci': '在 BH 里调（softirq）'}),
    'kdrv': ('usbkbd 持有', {h: 'kbd->irq · probe / irq / disconnect' for h in HCS}),
    'dead': ('usb_free_urb → 释放', {h: 'kref 归零，kfree(urb)' for h in HCS}),
    'hep': ('Hub EP1 IN 的 ep->urb_list', {'ohci': 'hcpriv → urb_priv{ ed, td[] }', 'ehci': 'hcpriv → Hub 的 QH',
                                          'xhci': 'hcpriv → urb_priv{ td[] }'}),
    'kep': ('键盘 EP1 IN 的 ep->urb_list', {'ohci': 'hcpriv → urb_priv{ ed, td[] }', 'ehci': 'hcpriv → 键盘的 QH',
                                         'xhci': 'hcpriv → urb_priv{ td[] }'}),
    'bhq': ('已交还，排队等 BH', {'ohci': '（OHCI 不经过这里）', 'ehci': '已离开 urb_list · hcd->high_prio_bh 上',
                               'xhci': '已离开 urb_list · hcd->high_prio_bh 上'}),
    'unl': ('正在 unlink：等主控放手', {h: 'urb->unlinked = -ENOENT · 仍在链上' for h in HCS}),
}
COL_TXT = {
    'ohci': {'sch': ('HCCA int_table[32]', ['32 个 ED 链表头', '每帧取 [帧号 % 32]']),
             'hq': ('Hub 的 ED（EP1 IN）', ['FA=2 · 每 32 ms 一格', 'HeadP → TD，TailP → dummy']),
             'kq': ('键盘的 ED（EP1 IN）', ['FA=4 · 全速 · 每 8 ms 一格', 'HeadP → TD，TailP → dummy']),
             'hc': ('OHCI 主控', ['每 1 ms 一帧，自己扫 ED/TD', 'DMA 读写 · NAK 不写回']),
             'dn': ('Done 队列（HCCA.DoneHead）', ['主控把做完的 TD 倒序串起来', '再置 WDH 中断'])},
    'ehci': {'sch': ('周期帧表（1024 项）', ['每项指向一串 QH', '每 125 µs 微帧取一次']),
             'hq': ('Hub 的 QH（高速）', ['地址 2 EP1 · 每 256 ms', 'overlay ← 当前 qTD']),
             'kq': ('键盘的 QH（split）', ['Hub 2 口 3 · S 01 / C 1c', '每 8 ms · overlay ← qTD']),
             'hc': ('EHCI 主控', ['每 125 µs 一个微帧', 'split 交给 Hub 的 TT']),
             'dn': ('没有 Done 队列', ['做完的 qTD 只清 Active 位，', '还挂在 QH 上，等 HCD 来扫'])},
    'xhci': {'sch': ('Command Ring', ['Slot 2 = Hub · 3 = 键盘', 'Device Context 在 DCBAA']),
             'hq': ('Hub EP1 IN 的 Transfer Ring', ['HCD 写 Enqueue，主控读', 'Dequeue · 靠 C 位交接']),
             'kq': ('键盘 EP1 IN 的 Transfer Ring', ['DCI 3 · Interval 6 = 8 ms', 'TT：Slot Context 记 Hub 口']),
             'hc': ('xHCI 主控', ['门铃 DB[slot] = DCI 唤醒端点', '按 EP Context 间隔自己调度']),
             'dn': ('Event Ring（主控写）', ['Transfer Event / 命令完成', 'HCD 处理完写 ERDP'])},
}
DEV_TXT = ['总线：Hub（地址 2）', '口 3：全速键盘', '2a7a:8a47 · EP1 IN 8 B']
DNAME = {'ohci': 'TD', 'ehci': 'qTD', 'xhci': 'TRB'}
DLABEL = {'ohci': {'d_h': 'TD · Hub EP1 IN', 'd_k': 'TD · 键盘 EP1 IN'},
          'ehci': {'d_h': 'qTD · Hub EP1 IN', 'd_k': 'qTD · 键盘 EP1 IN'},
          'xhci': {'d_h': 'Normal TRB · Hub 环', 'd_k': 'Normal TRB · 键盘环', 'd_ev': 'Transfer Event TRB',
                   'd_cmd': '命令 TRB'}}
DCOLS = {'r': (RED, RED_BG), 'b': (BLUE, BLUE_BG), 'g': (GRAY, GRAY_BG), 'o': (ORA, ORA_BG), 't': (TEAL, TEAL_BG),
         'p': (PUR, PUR_BG)}


# ------------------------------------------------------------------ steps
def S(cap, sub, stack, code, *ops, arrows=(), hl=()):
    return dict(cap=cap, sub=sub, stack=list(stack), code=list(code), ops=list(ops), arrows=list(arrows), hl=list(hl))


STEP_TITLES = [
    '空闲：两条链表都在主控手里，Hub 的 URB 挂在端点上，CPU 不参与轮询',
    '插入：Hub 回 08，Hub 的 URB 完成、交还 hub 驱动，回调里立刻重提交',
    'hub_event：usb_hub_wq 线程读口 3（控制传输也走 URB）',
    '枚举 + probe：usb_kbd_probe 分配 kbd->irq，usb_kbd_open 才提交',
    'NAK 轮询：两个令牌都挂在端点上，主控自己每 8 ms 问键盘',
    '按键：K 完成 → giveback → usb_kbd_irq 上报，回调里立刻重提交',
    '拔出：键盘端点先报错，Hub 报告断开，usb_kill_urb 以 -ENOENT 收回 K',
]


def steps_for(h):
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
        return [('d', did, 'dn', {'ohci': f'CC=0 · {nbytes}', 'ehci': f'Active=0 · {nbytes}'}[h], 't', tid)]

    gone_ops = lambda did: [('d', did, None)] + ([('d', 'd_ev', None)] if h == 'xhci' else [])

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
          arrows=[('dev.t:0.7', 'hc.b:0.7', 'DATA 08', ORA), ('hc.r:0.8', 'dn.l:0.8', wb, BLUE)], hl=['hc']),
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
          *([('d', 'd_cmd', 'sch', 'Enable Slot → Address', 'b', None)] if xcmd else []),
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
          *([('d', 'd_cmd', 'sch', 'Configure Endpoint', 'b', None)] if xcmd else []),
          ('note', 'kq', {'ohci': '（ED 还没建：首个 URB 提交时 ed_get）', 'ehci': '（QH 未建：首个 URB 提交时 qh_make）',
                          'xhci': 'EP Context 已生效 · 环是空的'}[h]),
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
          arrows=[('hc.l', 'kq.r', kbd_poll, BLUE), ('hc.b:0.3', 'dev.t:0.3', 'IN' if h == 'ohci' else 'SSPLIT / CSPLIT · IN', ORA),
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
          arrows=[('dev.t:0.7', 'hc.b:0.7', 'DATA0 8 B', ORA), ('hc.r:0.8', 'dn.l:0.8', wb, BLUE)], hl=['dev']),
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
        e_ops = [('d', 'd_k', 'dn', {'ohci': 'CC=5 · ED.H=1', 'ehci': 'Halted · XactErr'}[h], 'o', 'kbd')]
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
          arrows=[('hc.b:0.3', 'dev.t:0.3', 'IN → 没有回应', ORA), ('hc.r:0.8', 'dn.l:0.8', '写回错误', RED)], hl=['dev']),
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
          ('note', 'kq', {'ohci': '（键盘 ED 已释放）', 'ehci': '（键盘 QH 已释放）', 'xhci': '（Slot 3 已禁用）'}[h]),
          ('f', 1, 'kbd->irq：已释放'), ('f', 3, '/dev/input/event0：已注销'), ('f', 4, 'kbd->new[8]：已释放'),
          arrows=[('kdrv.t:0.5', 'dead.t:0.5', 'usb_free_urb(K)', GRAY)]),
    ]
    st.append(s6)
    return st


INIT_F = ['hub->urb：-EINPROGRESS，挂在 Hub EP1 IN', 'kbd->irq：（还没分配）', 'Hub 口 3：空', '/dev/input/event0：—', 'kbd->new[8]：—']


def run_steps(h):
    steps = steps_for(h)
    assert len(steps) == len(STEP_TITLES)
    st = dict(tok={'hub': [None, '', 'r'], 'kbd': [None, '', 'b']}, d={}, dorder=[], note={}, f=list(INIT_F))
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
            beats.append(dict(step=si, b=b, st=json.loads(json.dumps(st))))
    return beats


def build_beats(h):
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
            x, y = desc_xy(col, i)
            dd[did] = [x, y, 1, s, c]
            if tw(s, 10) > (DWC if did == 'd_cmd' else DW) - 12:
                warn('desc text too wide: ' + s)
            if urb and tok[urb][2]:
                tethers.append(tether_svg((x, y), DWC if did == 'd_cmd' else DW, tok[urb][:2]))
        for did in dids:
            if did not in dd:
                dd[did] = [0, 0, 0, '', 'g']
        arrows = ''.join(tethers) + ''.join(arrow_svg(a[0], a[1], '①②③④⑤'[i] + ' ' + a[2], *a[3:]) for i, a in enumerate(bb['arrows']))
        out.append(dict(s=bt['step'], cap=bb['cap'], sub=bb['sub'], stack=bb['stack'], code=bb['code'], f=st['f'],
                        note=st['note'], hl=bb['hl'], tok=tok, d=dd, arrows=arrows))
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
    b = beats[k]
    d = []
    # highlight frames
    for key in b['hl']:
        x, y, w, hh = BOX[key]
        R(x - 2, y - 2, w + 4, hh + 4, 'none', HL, 9, 3.2, out=d)
    # notes
    for key, s in b['note'].items():
        x, y, w, _ = BOX[key]
        T(x + 10, y + 90 if key in COLS else y + 54, s, 11, PUR, out=d, maxw=w - 16)
    d.append(b['arrows'])
    # chips
    xs = CHIPX
    for si in range(len(STEP_TITLES)):
        if si == b['s']:
            R(xs[si], CTRL_Y, 34, 30, BRN, BRN, 6, 1.2, out=d, extra=' pointer-events="none"')
            T(xs[si] + 17, CTRL_Y + 20, str(si), 14, '#fff', 'middle', 'bold', out=d)
    hx = HCHIPX[h]
    R(hx[0], CTRL_Y, hx[1], 30, TEAL, TEAL, 15, 1.2, out=d, extra=' pointer-events="none"')
    T(hx[0] + hx[1] / 2, CTRL_Y + 20, HNAME[h], 13.5, '#fff', 'middle', 'bold', out=d)
    same = [i for i, x in enumerate(beats) if x['s'] == b['s']]
    T(BEATNO_X, CTRL_Y + 20, f'{HNAME[h]} · 第 {k + 1} / {len(beats)} 拍 · 本步 {k - same[0] + 1} / {len(same)}', 13, MUTED, out=d)
    T(40, CTRL_Y + 54, f"步骤 {b['s']}：{STEP_TITLES[b['s']]}", 15.5, BRN, weight='bold', out=d)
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


# ------------------------------------------------------------------ static drawing
CTRL_Y = 296
CHIPX, HCHIPX, BEATNO_X = [], {}, 0
INFO_Y = BANDC_BOT + 14
INFO_H = 104
PAN_Y = INFO_Y + INFO_H + 12
PAN_H = 40 + NCODE * 17 + 4


def draw_static():
    global BEATNO_X
    T(W / 2, 34, 'URB 令牌在 OHCI / EHCI / xHCI 上怎么变：键盘热插拔（Linux），对照本项目 dwc2 的令牌图', 20, INK, 'middle', 'bold')
    T(W / 2, 58, '令牌 = URB（同一时刻只有一个持有者）；主控只认识描述符（TD / qTD / TRB），不认识 URB。'
      '在浏览器里直接打开本 SVG，先选主控，再用按钮逐拍演示', 12.5, MUTED, 'middle')
    R(40, 74, 1420, 116, '#fff', '#d0d7de', 8, 1)
    rules = [
        ('令牌规则（Linux 没有 URB_IDLE / SUBMITTED 字段，持有者由这几个字段看出来）', INK, True),
        ('① 驱动持有：urb_list 不在任何端点上，use_count = 0；只有这时能 usb_fill_*、改缓冲区、usb_submit_urb。', INK, False),
        ('② HCD 持有：usb_submit_urb 置 status = -EINPROGRESS、use_count = 1，usb_hcd_link_urb_to_ep 挂上 ep->urb_list，urb->hcpriv 指向 HCD 自己的结构。', RED, False),
        ('③ 主控持有的是描述符：HCD 把 URB 翻译成 TD / qTD / TRB 放进主控按规范格式 DMA 读的内存；紫色虚线 = 描述符记着的 urb。NAK 时主控自己重试，URB 一个字段都不变。', TEAL, False),
        ('④ 交还的唯一出口仍是 usb_hcd_giveback_urb：先摘下 urb_list，status 定下来（被 unlink 的用 urb->unlinked），再调 complete（OHCI 在硬中断里，EHCI / xHCI 在 BH 里）；', BLUE, False),
        ('   usb_kill_urb 也走这个出口：回调照样被调用，只是 status = -ENOENT。', BLUE, False),
    ]
    for i, (s, c, bold) in enumerate(rules):
        T(56, 94 + i * 17.5, s, 13 if bold else 12.2, c, weight='bold' if bold else 'normal', maxw=1395)
    # legend
    ly = 200
    R(40, ly, 1420, 84, '#fff', '#d0d7de', 8, 1)
    T(56, ly + 20, '图例', 13, INK, weight='bold')
    R(56, ly + 32, TOKW, TOKH, RED_BG, RED, 18, 2.2)
    o.append(f'<circle cx="73" cy="{ly + 50}" r="9" fill="{BLUE}"/>')
    T(73, ly + 54, 'H', 10, '#fff', 'middle', 'bold')
    T(88, ly + 47, 'hub->urb', 10.5, INK, mono=True, weight='bold')
    T(88, ly + 61, '-EINPROGRESS', 10.5, RED, mono=True, weight='bold')
    T(202, ly + 44, 'URB 令牌：H = hub->urb，K = kbd->irq；下行是 urb->status 等字段，', 11.3, INK)
    T(202, ly + 61, '红 = HCD 持有，蓝 = 驱动持有 / 回调中，橙 = 出错或正在 unlink，灰 = 已收回', 11.3, MUTED)
    R(760, ly + 33, DW, DH, RED_BG, RED, 4, 1.3)
    T(768, ly + 46, 'qTD · 键盘 EP1 IN', 10.5, INK, mono=True, weight='bold')
    T(768, ly + 59, 'Active=1 · 等主控', 10, RED, mono=True)
    T(966, ly + 44, '描述符：主控 DMA 读写的 TD / qTD / TRB，下行是它的状态位；', 11.3, INK)
    T(966, ly + 61, '青 = 主控已写回、等 HCD 认领；紫色虚线指向它属于的 URB', 11.3, MUTED)
    o.append(f'<path d="M966,{ly + 74} H1010" stroke="{PUR}" stroke-width="1.4" stroke-dasharray="3 3"/>')
    T(1016, ly + 78, 'td->urb / qtd->urb', 10.5, PUR, mono=True)
    # controls
    x = 40
    for hh in HCS:
        wd = 64
        o.append(f'<g id="hb_{hh}" class="btn" style="cursor:pointer"><rect x="{x}" y="{CTRL_Y}" width="{wd}" height="30" rx="15" '
                 f'fill="#fff" stroke="{TEAL}" stroke-width="1.4"/><text x="{x + wd / 2}" y="{CTRL_Y + 20}" font-size="13.5" '
                 f'text-anchor="middle" font-weight="bold" fill="{TEAL}">{HNAME[hh]}</text></g>')
        HCHIPX[hh] = (x, wd)
        x += wd + 8
    x += 14
    for bid, s in [('b_restart', '⟲ 重来'), ('b_prev', '◀ 上一拍'), ('b_next', '下一拍 ▶'), ('b_auto', '▶▶ 自动')]:
        wd = tw(s, 13) + 26
        o.append(f'<g id="{bid}" class="btn" style="cursor:pointer"><rect x="{x}" y="{CTRL_Y}" width="{wd:.0f}" height="30" rx="15" '
                 f'fill="#f6f8fa" stroke="#8c959f" stroke-width="1.2"/><text x="{x + wd / 2:.1f}" y="{CTRL_Y + 20}" font-size="13" '
                 f'text-anchor="middle" fill="{INK}" id="{bid}_t">{esc(s)}</text></g>')
        x += wd + 10
    x += 12
    for si in range(len(STEP_TITLES)):
        o.append(f'<g id="chip{si}" class="btn" style="cursor:pointer"><rect x="{x}" y="{CTRL_Y}" width="34" height="30" rx="6" '
                 f'fill="#fff" stroke="{BRN}" stroke-width="1.2"/><text x="{x + 17}" y="{CTRL_Y + 20}" font-size="14" '
                 f'text-anchor="middle" font-weight="bold" fill="{BRN}">{si}</text></g>')
        CHIPX.append(x)
        x += 40
    BEATNO_X = x + 10
    # bands
    R(220, TOP, 1250, 140, '#f3f8ff', '#b6d4fb', 10, 1)
    T(232, TOP + 17, '驱动持有 · 不在端点上（use_count 0）', 12.5, BLUE, weight='bold')
    R(220, TOP + 146, 1250, 140, '#fff6f5', '#f5c2bf', 10, 1)
    T(232, TOP + 163, 'HCD 持有 · status = -EINPROGRESS · use_count 1（交还后、回调前也画在这一行）', 12.5, RED, weight='bold')
    R(220, TOP + 300, 1250, BANDC_BOT - TOP - 300, '#f2fbfa', '#9fd8d3', 10, 1)
    T(232, TOP + 317, '主控的内存（规范格式，主控自己 DMA 读写）· 主控 · 总线：令牌到不了这里，到这里的是描述符', 12.5, TEAL, weight='bold')
    # per-HCD static layer
    for hh in HCS:
        o.append(f'<g id="st_{hh}"' + ('' if hh == 'ohci' else ' display="none"') + '>')
        for key, txt in GUT_TXT.items():
            title, lines = txt[hh]
            x, y, w, h_ = BOX[key]
            col = {'bh': BLUE, 'irq': RED, 'wq': BRN}[key]
            bg = {'bh': BLUE_BG, 'irq': RED_BG, 'wq': BRN_BG}[key]
            if key == 'bh' and hh == 'ohci':
                col, bg = GRAY, GRAY_BG
            R(x, y, w, h_, bg, col, 8, 1.4, dash=(key == 'bh' and hh == 'ohci'))
            T(x + 10, y + 21, title, 13, col, weight='bold', maxw=w - 14)
            for i, s in enumerate(lines):
                T(x + 10, y + 42 + i * 17, s, 11, INK, mono=s.endswith(')') or '_' in s, maxw=w - 14)
        for key, (title, subs) in PLACE_TXT.items():
            x, y = PLACES[key]
            col = BLUE if y == AY else RED
            if key == 'dead':
                col = GRAY
            dash = key in ('cb', 'bhq', 'unl')
            if key == 'bhq' and hh == 'ohci':
                R(x, y, PW, PH, GRAY_BG, '#c2c8ce', 8, 1.2, dash=True)
                T(x + 12, y + 20, title, 13, GRAY, weight='bold')
                T(x + 12, y + 38, subs[hh], 11, MUTED)
                continue
            R(x, y, PW, PH, '#fff', col, 8, 1.4, dash=dash)
            T(x + 12, y + 20, title, 13, col, weight='bold', maxw=PW - 20)
            T(x + 12, y + 37, subs[hh], 11, MUTED, mono='->' in subs[hh] or '{' in subs[hh], maxw=PW - 20)
        for key, (title, lines) in COL_TXT[hh].items():
            x, y, w, h_ = BOX[key]
            ctl = key == 'hc'
            R(x, y, w, h_, '#fff' if not ctl else '#eef6ff', TEAL if not ctl else BLUE, 6, 1.4)
            T(x + 10, y + 20, title, 12.3, TEAL if not ctl else BLUE, weight='bold', maxw=w - 14)
            for i, s in enumerate(lines):
                T(x + 10, y + 40 + i * 17, s, 11, INK, maxw=w - 14)
            if not ctl:
                R(x, SLOT0 - 6, w, CBOT - SLOT0 + 2, 'none', '#bfe3df', 6, 1, dash=True)
        x, y, w, h_ = DEV
        R(x, y, w, h_, GRAY_BG, GRAY, 8, 1.4)
        for i, s in enumerate(DEV_TXT):
            T(x + 10, y + 22 + i * 18, s, 11.5 if i else 12, INK if i else GRAY, weight='bold' if i == 0 else 'normal', maxw=w - 14)
        T(x + 10, y + 22 + 3 * 18 + 6, 'IN / DATA / NAK 在这条线上', 10.5, MUTED)
        o.append('</g>')
    # info panels
    R(40, INFO_Y, 1420, INFO_H, '#fff', '#d0d7de', 8, 1)
    R(40, PAN_Y, 516, PAN_H, GRAY_BG, '#d0d7de', 8, 1)
    T(54, PAN_Y + 22, '当前上下文 / 调用链', 12.5, INK, weight='bold')
    R(568, PAN_Y, 546, PAN_H, '#fff', '#d0d7de', 8, 1)
    T(582, PAN_Y + 22, '代码（Linux，节选）', 12.5, INK, weight='bold')
    R(1114 + 0, PAN_Y, 346, PAN_H, '#fff', '#d0d7de', 8, 1)
    T(1128, PAN_Y + 22, '令牌和设备状态', 12.5, INK, weight='bold')
    # dynamic layer, then tokens
    o.append('<g id="dyn"></g>')
    for hh in HCS:
        for did, label in DLABEL[hh].items():
            w = DWC if did == 'd_cmd' else DW
            o.append(f'<g id="d_{hh}_{did}" class="tk" opacity="0">')
            o.append(f'<rect id="d_{hh}_{did}_bg" x="0" y="0" width="{w}" height="{DH}" rx="4" fill="{RED_BG}" stroke="{RED}" stroke-width="1.3"/>')
            T(8, 13, label, 10.5, INK, mono=True, weight='bold', maxw=w - 12)
            o.append(f'<text id="d_{hh}_{did}_st" x="8" y="26" font-size="10" fill="{RED}" font-family="{MONO}" xml:space="preserve"></text>')
            o.append('</g>')
    for tid, name in (('hub', 'hub->urb'), ('kbd', 'kbd->irq')):
        o.append(f'<g id="tok_{tid}" class="tk">')
        o.append(f'<rect id="tok_{tid}_bg" x="0" y="0" width="{TOKW}" height="{TOKH}" rx="18" fill="{RED_BG}" stroke="{RED}" stroke-width="2.2"/>')
        o.append(f'<circle cx="17" cy="18" r="9" fill="{PUR if tid == "kbd" else BLUE}"/>')
        T(17, 22, 'K' if tid == 'kbd' else 'H', 10, '#fff', 'middle', 'bold')
        T(32, 15, name, 10.5, INK, mono=True, weight='bold')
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
    T(40, y, '描述符那一侧：三种主控各不相同（令牌规则 ③ 的展开）', 16, INK, weight='bold')
    y += 14
    cw = [130, 430, 430, 430]
    head = ('', 'OHCI（ED / TD）', 'EHCI（QH / qTD）', 'xHCI（TRB 环）')
    for i, row in enumerate([head] + DSIDE):
        x = 40
        for j, cell in enumerate(row):
            fill = '#eaeef2' if i == 0 else ('#fff' if i % 2 else GRAY_BG)
            R(x, y + i * 26, cw[j], 26, fill, '#d0d7de', 0, 1)
            T(x + 8, y + i * 26 + 17, cell, 11.3 if i else 12, INK, weight='bold' if i == 0 or j == 0 else 'normal', maxw=cw[j] - 10)
            x += cw[j]
    y += 26 * (len(DSIDE) + 1) + 24
    T(40, y, '和本项目 dwc2 的区别一句话：dwc2 的“描述符”只是 CPU 的 interrupt_rx[] 和通道寄存器，每次 NAK 都要 CPU 走一圈；这里 NAK 由主控吸收，'
      'CPU 只在提交和完成两处出现。', 12.3, INK, maxw=1420)
    T(40, y + 20, 'Linux 函数名按 torvalds/linux master 核对过：hcd.c / urb.c / hub.c / usbkbd.c / ohci-q.c / ehci-q.c / ehci-timer.c / xhci-ring.c；'
      'xHCI 是否设 HCD_BH、OHCI 的 cc_to_error 映射按记忆写。', 11.5, MUTED, maxw=1420)
    return y + 36


# ------------------------------------------------------------------ JS + bake
JS = r'''
(function(){
var A=window.HCDTOK, HS=['ohci','ehci','xhci'], h='ohci', k=0, timer=null;
function $(i){return document.getElementById(i);}
var CL={r:['#ffebe9','#cf222e'],b:['#ddf4ff','#0969da'],g:['#f6f8fa','#6e7781'],o:['#fff1e5','#bc4c00'],t:['#dcf5f3','#0a7a83'],p:['#fbefff','#8250df']};
function mv(e,x,y,v){e.style.transform='translate('+x+'px,'+y+'px)'; e.style.opacity=v?1:0;}
function paint(pre,v){var c=CL[v[4]]||CL.g; $(pre+'_bg').setAttribute('fill',c[0]); $(pre+'_bg').setAttribute('stroke',c[1]);
  var s=$(pre+'_st'); s.textContent=v[3]||''; s.setAttribute('fill',c[1]);}
function show(n){
  var D=A[h].beats; k=Math.max(0,Math.min(D.length-1,n)); var b=D[k];
  HS.forEach(function(x){ $('st_'+x).setAttribute('display',x===h?'inline':'none'); });
  for(var t in b.tok){ var v=b.tok[t]; mv($('tok_'+t),v[0],v[1],v[2]); paint('tok_'+t,v); }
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
    H = int(draw_tables(bottom + 16) + 10)
    dyns = {h: [dyn_svg(h, allb[h], k) for k in range(len(allb[h]))] for h in HCS}
    cols = {INK, MUTED, GREEN, BLUE, YEL, RED, PUR, ORA, GRAY, TEAL}
    defs = ''.join(f'<marker id="m{c[1:]}" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" '
                   f'orient="auto-start-reverse"><path d="M0,0 L10,5 L0,10 z" fill="{c}"/></marker>' for c in cols)
    style = ('<style>.tk{transition:transform .75s ease, opacity .45s ease;}.btn:hover rect{stroke:#ff8c00;}'
             '.flow{stroke-dasharray:7 5;animation:flow 1s linear infinite;}@keyframes flow{to{stroke-dashoffset:-24;}}</style>')
    static = '\n'.join(o)
    body = bake(static, 'ohci', allb['ohci'], dyns['ohci'], 0)
    data = {h: {'beats': [dict(s=b['s'], tok=b['tok'], d=b['d']) for b in allb[h]], 'dyn': dyns[h]} for h in HCS}
    script = ('<script type="text/javascript"><![CDATA[\nwindow.HCDTOK=' +
              json.dumps(data, ensure_ascii=False, separators=(',', ':')).replace(']]>', ']]\\u003e') + ';\n' +
              JS.replace('%NSTEP%', str(len(STEP_TITLES))) + ']]></script>')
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
