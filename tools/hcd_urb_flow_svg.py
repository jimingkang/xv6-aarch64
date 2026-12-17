#!/usr/bin/env python3
"""A keyboard's interrupt-IN URB on dwc2 (this project), OHCI, EHCI and xHCI, told like
usbkbd-hotplug-urb-token.svg: the URB is a token that one owner holds at a time, and each beat draws
numbered arrows for who touches what -- class driver, USB core, the HCD (CPU), the queues in memory,
the controller's registers, the controller itself and the keyboard.

  board   columns: usbkbd / usb.c+hcd.c / HCD driver / queues in memory + registers / controller and
          keyboard.  The memory column draws each controller's queues the way hcd-register-compare.svg
          does (purple = only the CPU reads it, blue = the controller DMA-reads it):
            dwc2  interrupt_rx[4] slots · usb_route[] · system_wq / dwc2_periodic_wq / usbkbd_wq · report
            OHCI  HCCA int_table[32] · ED fields · TD + dummy TD · Done queue · buffer
            EHCI  periodic frame list · QH fields · qTD + dummy · (no done queue: intr_qh_list) · buffer
            xHCI  DCBAA → Device Context · Transfer Ring · Event Ring · Command Ring · buffer
  steps   per controller: allocate · submit · enqueue · kick · polling · data · write-back · HCD finds
          the completion · giveback · resubmit · kill.  Player (dwc2 / OHCI / EHCI / xHCI, restart /
          back / next / auto) is JavaScript in the SVG.
  table   the same eleven steps side by side, for viewers without JavaScript.

dwc2 names are this project's (kernel/drivers/usb/host/dwc2.c, core/usb.c, input/usbkbd.c).  The
other three follow Linux (drivers/usb/host/ohci-q.c, ehci-q.c, ehci-sched.c, xhci-ring.c) and the
OHCI 1.0a, EHCI 1.0 and xHCI 1.2 specifications.  The keyboard is full-speed behind a high-speed hub,
bInterval 10 ms, 8-byte reports, as on the rpi3 board.

  python3 tools/hcd_urb_flow_svg.py  ->  doc/readme/rpi3/images/hcd-urb-flow.svg
"""
import json
import os
import re

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, 'doc/readme/rpi3/images/hcd-urb-flow.svg')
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
BRN, BRN_BG = '#8a5a12', '#f4dcae'
HL = '#ff8c00'
W = 1500
o = []
_warned = set()
_print = print


def print(*a):            # each layout warning once
    if a not in _warned:
        _warned.add(a)
        _print(*a)


def esc(s):
    return s.replace('&', '&amp;').replace('<', '&lt;').replace('>', '&gt;')


def tw(s, size, mono=False):
    return sum((size * 0.61 if mono else size * 0.6) if ord(c) < 128 else size for c in s)


def t(x, y, s, size=12.5, fill=INK, anchor='start', weight='normal', mono=False, id=None):
    fam = f' font-family="{MONO}"' if mono else ''
    i = f' id="{id}"' if id else ''
    o.append(f'<text{i} x="{x:.1f}" y="{y:.1f}" font-size="{size}" fill="{fill}" text-anchor="{anchor}" '
             f'font-weight="{weight}"{fam} xml:space="preserve">{esc(s)}</text>')


def r(x, y, w, h, fill='#fff', stroke=MUTED, rx=6, sw=1.3, dash=False, id=None):
    d = ' stroke-dasharray="6 4"' if dash else ''
    i = f' id="{id}" data-s="{stroke}" data-w="{sw}"' if id else ''
    o.append(f'<rect{i} x="{x:.1f}" y="{y:.1f}" width="{w:.1f}" height="{h:.1f}" rx="{rx}" fill="{fill}" '
             f'stroke="{stroke}" stroke-width="{sw}"{d}/>')


# ---------------------------------------------------------------------------------------------
# geometry
TOP = 236                     # board top
BH = 600                      # board height
HCS = ['dwc2', 'ohci', 'ehci', 'xhci']
C = {'drv': (40, 140), 'core': (205, 140), 'hcd': (370, 210), 'mem': (610, 590), 'hc': (1240, 220)}
LANE = {('drv', 'core'): 192, ('core', 'hcd'): 357, ('hcd', 'mem'): 595, ('mem', 'hc'): 1220}
ORDER = ['drv', 'core', 'hcd', 'mem', 'hc']
PLACE = {'drv': (50, TOP + 86), 'core': (212, TOP + 200), 'hcd': (412, TOP + BH - 118), 'cb': (50, TOP + BH - 118)}
TOKW, TOKH = 126, 46
MX, MW, MY = C['mem'][0] + 8, C['mem'][1] - 16, TOP + 34      # memory drawing origin
REGY = 404                                                      # register rows, relative to MY
ANCH = {
    'drv': (C['drv'][0], TOP + 40, C['drv'][1], 120),
    'cb': (C['drv'][0], TOP + BH - 170, C['drv'][1], 130),
    'core': (C['core'][0], TOP + 170, C['core'][1], 120),
    'hcd': (C['hcd'][0], TOP + 30, C['hcd'][1], BH - 40),
    'hc': (C['hc'][0], TOP + 30, C['hc'][1], 300),
    'dev': (C['hc'][0], TOP + BH - 140, C['hc'][1], 100),
}
COLOF = {'drv': 'drv', 'cb': 'drv', 'core': 'core', 'hcd': 'hcd', 'hc': 'hc', 'dev': 'hc'}
ELEM = {h: {} for h in HCS}          # memory / register element key -> absolute rect, filled by draw_mem()


def E(h, key, x, y, w, hh, fill, stroke, rx=4, dash=False, sw=1.3):
    """a highlightable memory element (relative to the memory origin)"""
    r(MX + x, MY + y, w, hh, fill, stroke, rx, sw, dash, id=f'{h}_{key}')
    ELEM[h][key] = (MX + x, MY + y, w, hh)


def T(x, y, s, size=10.5, fill=INK, anchor='start', weight='normal', mono=False):
    t(MX + x, MY + y, s, size, fill, anchor, weight, mono)


def CELL(x, y, w, hh, label, col=INK, bg='#fff', st=None, size=10, mono=False, dash=False, sub=None, rx=3):
    r(MX + x, MY + y, w, hh, bg, st or col, rx=rx, sw=1.1, dash=dash)
    if sub is None:
        T(x + w / 2, y + hh / 2 + size * 0.36, label, size, col, 'middle', mono=mono)
    else:
        T(x + w / 2, y + hh / 2 - 2, label, size, col, 'middle', 'bold')
        T(x + w / 2, y + hh / 2 + 10, sub, size - 0.5, INK, 'middle', mono=True)
    if tw(label, size, mono) > w - 4 or (sub and tw(sub, size - 0.5, True) > w - 4):
        print('WARN cell', label, sub)


def L(pts, col=GRAY, dash=False):
    d = 'M' + ' L'.join(f'{MX + x:.1f},{MY + y:.1f}' for x, y in pts)
    da = ' stroke-dasharray="4 3"' if dash else ''
    o.append(f'<path d="{d}" fill="none" stroke="{col}" stroke-width="1.3"{da} marker-end="url(#m{col[1:]})"/>')


def PANEL(h, key, y, hh, title, desc, col=BLUE, bg=BLUE_BG, dash=False):
    E(h, key, 0, y, MW, hh, bg, col, rx=5, dash=dash)
    T(8, y + 16, title, 12, col, weight='bold')
    if desc:
        T(18 + tw(title, 12) * 1.12, y + 16, desc, 10.5, MUTED)
    if tw(title, 12) + tw(desc, 10.5) + 24 > MW:
        print('WARN panel', title)


def BUF(h, y, title, note):
    PANEL(h, 'buf', y, 50, title, '8 字节报告')
    for i, v in enumerate(['00', '00', '0f', '00', '00', '00', '00', '00']):
        CELL(8 + i * 30, y + 24, 28, 20, v, INK, '#fff', GREEN, 10, True)
    T(260, y + 33, note[0], 10.5, INK)
    T(260, y + 46, note[1], 10.5, MUTED)


def mem_dwc2(h='dwc2'):
    PANEL(h, 'irx', 0, 108, 'interrupt_rx[4]', 'struct dwc2_interrupt_request · dwc2.c:171 · 只有 CPU 读', PUR, PUR_BG)
    slots = [('[0] 键盘', ['urb → kbd->irq_urb', 'mps 8 · pending', 'inflight · csplit', 'work · retry_work']),
             ('[1] 鼠标（若有）', ['urb → 鼠标的 URB', '字段同左']),
             ('[2]', ['urb = 0：空槽']), ('[3]', ['urb = 0：空槽'])]
    for i, (hd, ls) in enumerate(slots):
        x = 8 + i * 141
        if i == 0:
            E(h, 'irx0', x, 24, 135, 66, '#fff', PUR, rx=3)
        else:
            r(MX + x, MY + 24, 135, 66, '#fff', PUR, rx=3, sw=1.1, dash=i > 1)
        T(x + 7, 38, hd, 10.5, PUR, weight='bold')
        for j, l in enumerate(ls):
            T(x + 7, 51 + j * 11, l, 9.5, INK if i < 2 else MUTED, mono=j > 0 or i > 0)
    T(8, 103, 'interrupt_rx_inflight：哪个槽占着通道 6（-1 = 空闲）  ·  interrupt_rx_rotate：轮转起点', 10.5, INK)
    PANEL(h, 'route', 116, 48, 'usb_route[128]', '按设备地址查 · 只有 CPU 读', PUR, PUR_BG)
    for i, n in enumerate(['[1]', '[2]', '[3]']):
        CELL(8 + i * 38, 140, 34, 18, n, MUTED, '#fff', PUR, 9.5, True)
    CELL(124, 140, 180, 18, '[键盘]：hub · port · low_speed', PUR, '#fff', PUR, 9.5)
    T(318, 153, '…   rx_start 据此填 HCSPLT6（Hub / 口）', 10.5, INK)
    PANEL(h, 'wq', 172, 104, '工作队列', 'CPU 靠它们排“下一步”，代替主控的调度器', PUR, PUR_BG)
    rows = [('wq_sys', 'system_wq', 'interrupt_rx[i].work', 'kworker：dwc2_interrupt_urb_work'),
            ('wq_per', 'dwc2_periodic_wq', 'retry_work（+bInterval）', 'retry_work 到期 → pending = 1'),
            ('wq_kbd', 'usbkbd_wq', 'kbd->rx_work', 'usbkbd_rx_work：上报、重提交')]
    for j, (key, q, item, run) in enumerate(rows):
        y = 196 + j * 26
        E(h, key, 8, y, MW - 16, 22, '#fff', PUR, rx=3, sw=1.1)
        T(16, y + 15, q, 10, PUR, mono=True, weight='bold')
        CELL(130, y + 3, 150, 16, item, INK, PUR_BG, PUR, 9.5, True)
        L([(282, y + 11), (300, y + 11)], PUR)
        T(306, y + 15, run, 10, INK)
    PANEL(h, 'other', 284, 44, '其它账本', '（键盘用不到）', PUR, PUR_BG)
    x = 8
    for s in ['hub_interrupt_rx · ch7 根 Hub', 'async_rx[4] · ch4 批量收', 'ctrl_buf / ctrl_bounce · ch0']:
        wd = tw(s, 9.5) + 14
        CELL(x, 308, wd, 17, s, MUTED, '#fff', PUR, 9.5, dash=True)
        x += wd + 8
    BUF(h, 334, 'kbd->report[8]', ['HCDMA6 = DWC2_DMA_BUS(report)', '提交时 cache clean，完成后 invalidate'])


def mem_ohci(h='ohci'):
    PANEL(h, 'hcca', 0, 96, 'HCCA', '256 B，HcHCCA 指向 · 主控 DMA 读写')
    T(8, 41, 'int_table', 10, MUTED, mono=True)
    for i in range(32):
        on = i % 8 == 3
        r(MX + 76 + i * 13, MY + 28, 13, 17, BLUE if on else '#fff', BLUE, rx=1, sw=0.9)
    for i in (0, 3, 11, 19, 27, 31):
        T(76 + i * 13 + 6.5, 56, str(i), 8.5, BLUE if i % 8 == 3 else MUTED, 'middle')
    T(496, 41, '第 n ms 用', 10, MUTED)
    T(496, 54, '[n % 32]', 10, MUTED, mono=True)
    CELL(8, 64, 130, 22, 'HccaFrameNumber', INK, '#fff', BLUE, 10, True)
    CELL(146, 64, 196, 22, 'HccaDoneHead → Done 队列', INK, '#fff', BLUE, 10)
    T(352, 79, '实心 4 格 → 键盘 ED（10 → 8 ms）', 10.5, INK)
    PANEL(h, 'ed', 104, 62, 'ED', '端点一个 · 第一次提交时建好，挂进中断树')
    flds = [('hwINFO', 'FA·EN·MPS 8·K', 200), ('hwTailP', '→ 哑 TD', 92), ('hwHeadP', 'H · C', 110), ('hwNextED', '→ 下一 ED', 144)]
    x = 8
    pos = {}
    for n, v, wd in flds:
        CELL(x, 126, wd, 32, n, BLUE, '#fff', BLUE, 10, sub=v)
        pos[n] = x + wd / 2
        x += wd + 4
    PANEL(h, 'td', 176, 72, 'TD 队列', '')
    for j, l in enumerate(['每个 URB 一个 TD', '尾部总挂一个哑 TD', 'HeadP==TailP 跳过']):
        T(8, 216 + j * 13, l, 10, MUTED)
    r(MX + 130, MY + 196, 280, 46, '#fff', BLUE, rx=3, sw=1.1)
    T(138, 208, 'TD（本 URB）', 9.5, BLUE, weight='bold')
    x = 136
    for n, wd in [('hwINFO CC·DP·T', 106), ('hwCBP', 50), ('hwNextTD', 64), ('hwBE', 40)]:
        CELL(x, 214, wd, 22, n, INK, BLUE_BG, BLUE, 9.5, True)
        x += wd + 4
    CELL(430, 200, 130, 40, '哑 TD', MUTED, '#fff', BLUE, 10, dash=True, sub='TailP 指这里')
    L([(412, 219), (428, 219)], BLUE)
    L([(pos['hwHeadP'], 158), (pos['hwHeadP'], 194)], BLUE)
    L([(pos['hwTailP'], 158), (pos['hwTailP'], 171), (495, 171), (495, 198)], BLUE, True)
    PANEL(h, 'done', 256, 66, 'Done 队列', '主控把做完的 TD 倒序串起，帧尾写 HccaDoneHead')
    x = 8
    for i, (n, wd) in enumerate([('HccaDoneHead', 108), ('TD c', 64), ('TD b', 64), ('TD a', 64), ('0', 26)]):
        CELL(x, 284, wd, 24, n, INK, '#fff' if i else BLUE_BG, BLUE, 10, i == 0)
        if i < 4:
            L([(x + wd, 296), (x + wd + 22, 296)], BLUE)
        x += wd + 24
    T(x + 4, 293, 'HCD 读 DoneHead，', 10.5, INK)
    T(x + 4, 308, '反转成 a → b → c', 10.5, INK)
    BUF(h, 330, 'transfer_buffer', ['TD.hwCBP 指向这里', '完成后主控把 hwCBP 写成 0'])


def mem_ehci(h='ehci'):
    PANEL(h, 'fl', 0, 96, '周期帧表', '1024 × 4 B，PERIODICLISTBASE 指向 · 主控 DMA 读')
    T(8, 41, 'frame[]', 10, MUTED, mono=True)
    for i in range(25):
        on = i % 8 == 0
        r(MX + 76 + i * 14, MY + 28, 14, 17, BLUE if on else '#fff', BLUE, rx=1, sw=0.9)
    for i in (0, 8, 16, 24):
        T(76 + i * 14 + 7, 56, str(i), 8.5, BLUE, 'middle')
    CELL(430, 28, 26, 17, '…', MUTED, '#fff', BLUE, 10)
    CELL(460, 28, 50, 17, '[1023]', MUTED, '#fff', BLUE, 9, True)
    T(8, 80, 'FRINDEX / 8 选格；周期 8 帧：每第 8 格（实心）经静态树指向键盘的中断 QH', 10.5, INK)
    PANEL(h, 'qh', 104, 70, 'QH', '端点一个 · split 要的 Hub / 口都记在这里')
    x = 8
    pos = {}
    for n, v, wd in [('link', '下一 QH', 58), ('EP 特征', 'addr·EP1·MPS 8·FS', 128), ('EP 能力', 'S/C-mask·Hub·口', 124),
                     ('cur qTD', '→ qTD', 70), ('overlay', 'token·DT·buf', 118)]:
        CELL(x, 128, wd, 36, n, BLUE, '#fff', BLUE, 10, sub=v)
        pos[n] = x + wd / 2
        x += wd + 6
    PANEL(h, 'qtd', 182, 66, 'qTD 队列', '')
    for j, l in enumerate(['每个 URB 一个 qTD', '尾部挂一个哑 qTD', '遇到 Active=0 就停']):
        T(8, 218 + j * 13, l, 10, MUTED)
    r(MX + 130, MY + 200, 290, 42, '#fff', BLUE, rx=3, sw=1.1)
    T(138, 211, 'qTD（本 URB）', 9.5, BLUE, weight='bold')
    x = 136
    for n, wd in [('next', 40), ('token Active·IOC·字节·DT', 164), ('buf[0..4]', 66)]:
        CELL(x, 216, wd, 21, n, INK, BLUE_BG, BLUE, 9.5, n != 'token Active·IOC·字节·DT')
        x += wd + 4
    CELL(436, 202, 124, 38, '哑 qTD', MUTED, '#fff', BLUE, 10, dash=True, sub='Active = 0')
    L([(422, 221), (434, 221)], BLUE)
    L([(pos['cur qTD'], 164), (pos['cur qTD'], 198)], BLUE)
    PANEL(h, 'nodone', 256, 66, '没有完成队列', '主控只在原地把 qTD.Active 清 0，不串链表', GRAY, GRAY_BG, dash=True)
    T(8, 298, 'HCD 自己的 intr_qh_list：', 10.5, INK)
    x = 172
    for i in range(3):
        CELL(x, 284, 58, 22, 'QH', PUR, PUR_BG, PUR, 10)
        if i < 2:
            L([(x + 58, 295), (x + 76, 295)], PUR)
        x += 78
    T(x + 4, 293, 'scan_intr 逐个看：', 10.5, INK)
    T(x + 4, 308, '哪个 qTD 的 Active=0', 10.5, INK)
    BUF(h, 330, 'transfer_buffer', ['qTD buf[0] 指向这里', '剩余字节写回 qTD token'])


def mem_xhci(h='xhci'):
    PANEL(h, 'ctx', 0, 96, 'DCBAA → Device Context', 'Address / Configure Endpoint 时建好 · 主控读写')
    for i, (n, wd) in enumerate([('[0]', 32), ('[1]', 32), ('[slot]', 48)]):
        CELL(8 + i * 36 if i < 2 else 80, 48, wd, 22, n, INK, '#fff', BLUE, 9.5, True)
    T(8, 40, 'DCBAA', 9.5, MUTED, mono=True)
    L([(128, 59), (156, 59)], BLUE)
    r(MX + 160, MY + 26, 406, 64, '#fff', BLUE, rx=3, sw=1.1)
    T(168, 39, 'Device Context（这个槽）', 9.5, BLUE, weight='bold')
    x = 166
    pos = {}
    for n, v, wd, on in [('Slot', 'route·TT 槽·口', 120, False), ('EP0', '控制', 46, False), ('EP1 OUT', '—', 58, False),
                         ('EP1 IN · DCI 3', 'Interval·TR Deq·DCS', 158, True)]:
        CELL(x, 46, wd, 36, n, BLUE, BLUE_BG if on else '#fff', BLUE, 9.5, sub=v)
        pos[n] = x + wd / 2
        x += wd + 6
    PANEL(h, 'tr', 104, 72, 'Transfer Ring', 'EP1 IN 一条')
    for j, l in enumerate(['Normal TRB：', '缓冲 · 8 B · IOC', 'C 位 = 新旧']):
        T(8, 142 + j * 13, l, 10, MUTED)
    trbs = [('C=0 空', False), ('C=0 空', False), ('C=0 空', False), ('Normal 旧', False), ('Normal 旧', False),
            ('新 C=1', True), ('Link', False)]
    for i, (n, on) in enumerate(trbs):
        x = 120 + i * 64
        CELL(x, 130, 60 if n != 'Link' else 50, 22, n, INK if on or n == 'Link' else MUTED,
             BLUE_BG if on else '#fff', BLUE, 9.5, dash=n.startswith('C=0'))
    L([(pos['EP1 IN · DCI 3'], 82), (pos['EP1 IN · DCI 3'], 98), (440 + 10, 98), (450, 128)], BLUE)
    L([(529, 152), (529, 158), (150, 158), (150, 154)], BLUE, True)
    T(152, 171, '↑ Enqueue（HCD 下一个写这里）', 9.5, PUR)
    T(392, 171, 'Dequeue（主控）↑', 9.5, GREEN)
    PANEL(h, 'er', 184, 66, 'Event Ring', '主控写，HCD 读')
    for j, l in enumerate(['ERST → 段', '每条事件 16 B']):
        T(8, 222 + j * 13, l, 10, MUTED)
    x = 120
    for n, wd, on in [('Transfer Event C=1', 120, True), ('Cmd Cmpl C=1', 90, False), ('C=0', 50, False), ('C=0', 50, False),
                      ('…', 30, False)]:
        CELL(x, 208, wd, 22, n, INK, BLUE_BG if on else '#fff', BLUE, 9.5, dash=n == 'C=0')
        x += wd + 6
    T(122, 244, '↑ ERDP（HCD 处理到这）', 9.5, PUR)
    T(486, 222, 'C 位翻转', 10, MUTED)
    T(486, 236, '= 新事件', 10, MUTED)
    PANEL(h, 'cr', 258, 64, 'Command Ring', 'HCD 写，CRCR 指向')
    x = 120
    for n, wd in [('Stop Endpoint', 100), ('Set TR Deq', 84), ('C=0', 50), ('…', 30)]:
        CELL(x, 284, wd, 22, n, INK, '#fff', BLUE, 9.5, dash=n == 'C=0')
        x += wd + 6
    T(x + 6, 293, '敲 Doorbell[0] 后', 10.5, INK)
    T(x + 6, 308, '主控来读', 10.5, INK)
    BUF(h, 330, 'transfer_buffer', ['Normal TRB 指向这里', '剩余长度写进 Transfer Event'])


MEMDRAW = {'dwc2': mem_dwc2, 'ohci': mem_ohci, 'ehci': mem_ehci, 'xhci': mem_xhci}
REGS = {
    'dwc2': [('HCCHAR6', 'char', 'CHENA=开始 · 地址 · EP1 · 中断型 · MPS 8 · IN'),
             ('HCSPLT6', 'splt', 'SPLTENA · Hub 地址 / 口 · COMPSPLT'),
             ('HCTSIZ6', 'tsiz', '8 字节 · PKTCNT 1 · PID；完成后 = 剩余'),
             ('HCDMA6', 'dma', 'report 的总线地址（0xc0000000 | 物理）'),
             ('HCINT6', 'int', 'ACK · NYET · NAK · XFERCOMPL（写 1 清）'),
             ('HAINT / GINTSTS', 'haint', '第 6 位 · HCHINT → 中断 CPU')],
    'ohci': [('HcControl', 'ctl', 'PLE=1 周期链开着 · CLE / BLE'),
             ('HcHCCA', 'rhcca', 'HCCA 物理地址（初始化写一次）'),
             ('HcCommandStatus', 'cs', 'CLF / BLF：控制 / 批量有新 TD'),
             ('HcInterruptStatus', 'is', 'WDH=DoneHead 已写 · SF=帧开始'),
             ('HcFmNumber', 'fm', '当前帧号 → int_table[帧号 % 32]')],
    'ehci': [('USBCMD', 'cmd', 'PSE 周期调度 · ASE 异步 · IAAD'),
             ('USBSTS', 'sts', 'USBINT 有完成 · IAA · 写 1 清'),
             ('USBINTR', 'intr', '允许哪些中断'),
             ('PERIODICLISTBASE', 'plb', '帧表地址（初始化写一次）'),
             ('FRINDEX', 'fri', '微帧号；帧表下标 = FRINDEX / 8')],
    'xhci': [('Doorbell[slot]', 'db', '写 DCI=3：EP1 IN 有新 TRB'),
             ('Doorbell[0]', 'db0', '命令环有新命令'),
             ('IMAN', 'iman', 'IP 中断挂起（写 1 清）· IE'),
             ('ERDP', 'erdp', 'HCD 处理到哪个事件'),
             ('DCBAAP / CRCR', 'base', 'Context 表、命令环地址（初始化）')],
}


def draw_mem(h):
    MEMDRAW[h]()
    T(2, REGY - 6, '寄存器（MMIO）', 11.5, ORA, weight='bold')
    for i, (name, key, desc) in enumerate(REGS[h]):
        y = REGY + i * 25
        E(h, 'r_' + key, 0, y, MW, 22, ORA_BG, ORA, rx=3, sw=1.1)
        T(8, y + 15, name, 11, ORA, mono=True, weight='bold')
        T(150, y + 15, desc, 11, INK)


HCI = {
    'dwc2': {'name': 'dwc2', 'hcd': 'dwc2.c（本项目）',
             'line': ['DWC2 OTG 主控（host 模式）', '8 个通道，没有周期调度器', 'DMA 只搬数据，不读描述符'],
             'drv': ['usbkbd_probe', '/ usbkbd_remove'], 'cb': ['usbkbd_irq_complete', '（回调）'], 'tok': 'URB kbd->irq_urb',
             'cj': ['每轮询一次（10 ms）：', '· 挑槽、写 5 个通道寄存器', '· SSPLIT ACK 中断里发 CSPLIT',
                    '· NAK：中断 → work → 定时器', '· 有数据：读 HCTSIZ6 算长度', '· 自己翻 DATA0/1、刷缓存'],
             'hp': ['dwc2 不用 urb->hcpriv：', '按 urb 指针扫 interrupt_rx[]']},
    'ohci': {'name': 'OHCI', 'hcd': 'ohci-hcd（ohci-q.c）',
             'line': ['USB 1.1 主控（全/低速）', '每 1 ms 帧自己扫一遍表', '自己 DMA 读描述符、写回结果'],
             'drv': ['usb_kbd_probe', '/ open / close'], 'cb': ['usb_kbd_irq', '（回调）'], 'tok': 'URB kbd->irq',
             'cj': ['只在两处：', '· 提交：填 TD、挂到 ED 尾', '· WDH 中断：收 Done 队列', '', 'NAK、重试、翻 DATA0/1',
                    '都由主控按帧自己做'],
             'hp': ['urb->hcpriv → urb_priv', '（td[]）；ED 跟着端点走']},
    'ehci': {'name': 'EHCI', 'hcd': 'ehci-hcd（ehci-q.c / -sched.c）',
             'line': ['USB 2.0 高速主控', '每 125 µs 微帧扫帧表', '自己 DMA 读描述符、写回结果'],
             'drv': ['usb_kbd_probe', '/ open / close'], 'cb': ['usb_kbd_irq', '（回调）'], 'tok': 'URB kbd->irq',
             'cj': ['只在两处：', '· 提交：建 qTD、挂到 QH', '· USBINT 中断：扫 QH 链', '', 'split、NAK、翻 DATA0/1',
                    '都由主控按微帧自己做'],
             'hp': ['urb->hcpriv → QH', 'qTD 挂在 QH 的 qtd_list']},
    'xhci': {'name': 'xHCI', 'hcd': 'xhci-hcd（xhci-ring.c）',
             'line': ['USB 3.x 主控（兼管 2.0）', '按 EP Context 间隔自己调度', '自己 DMA 读 TRB、写事件'],
             'drv': ['usb_kbd_probe', '/ open / close'], 'cb': ['usb_kbd_irq', '（回调）'], 'tok': 'URB kbd->irq',
             'cj': ['只在两处：', '· 提交：写 TRB、敲门铃', '· 中断：读 Event Ring', '', 'split、NAK、调度间隔',
                    '都由主控按 EP Context 做'],
             'hp': ['urb->hcpriv → urb_priv（td）', 'td 指向环上的 TRB']},
}
HCNAME = {h: HCI[h]['name'] for h in HCS}


def anchor(h, name):
    if name in ANCH:
        return ANCH[name], COLOF[name]
    return ELEM[h][name], 'mem'


def arrow_svg(h, items):
    """items: (from, to, colour); returns the svg for the numbered arrows of one beat"""
    out = []
    lane_use, tgt_use, vuse, hcu = {}, {}, {True: 0, False: 0}, [0]
    for k, (a, b, col) in enumerate(items):
        (ax, ay, aw, ah), ca = anchor(h, a)
        (bx, by, bw, bh), cb_ = anchor(h, b)
        num = '①②③④⑤⑥'[k]
        if ca == cb_ == 'hc':                       # controller <-> keyboard, vertical
            down = ay < by
            n = vuse[down]
            vuse[down] = n + 1
            x = ax + (aw * (0.22 + 0.13 * n) if down else aw * (0.78 - 0.13 * n))
            y1, y2 = (ay + ah, by) if down else (ay, by + bh)
            pts = [(x, y1), (x, y2 - (4 if down else -4))]
            mx, my = x, (y1 + y2) / 2 + (12 if down else -12) * (n % 2)
        else:
            ia, ib = ORDER.index(ca), ORDER.index(cb_)
            if ia < ib:
                sx, tx, lane = ax + aw, bx, LANE[(ORDER[ib - 1], ORDER[ib])]
            else:
                sx, tx, lane = ax, bx + bw, LANE[(ORDER[ib], ORDER[ib + 1])]
            n = lane_use.get(lane, 0)
            lane_use[lane] = n + 1
            lane += (n - 0.5) * 10 if lane in (192, 357) else (n - 1) * 9
            if b in ('hcd', 'hc') and ca == 'mem':      # tall target: arrive level with the source row
                ty = min(max(ay + ah / 2, by + 10), by + bh - 10)
                if b == 'hc' and ty == by + bh - 10:
                    ty -= 16 * hcu[0]
                    hcu[0] += 1
            else:
                ty = by + bh / 2 + 16 * tgt_use.get(b, 0) - (8 if b in [x for x, *_ in items[k + 1:]] else 0)
                tgt_use[b] = tgt_use.get(b, 0) + 1
            sy = min(max(ty, ay + 10), ay + ah - 10)
            if a == 'hc' and sy == ay + ah - 10:
                sy -= 16 * hcu[0]
                hcu[0] += 1
            if ca in ('drv', 'core'):
                sy = ay + ah / 2
            end = tx - 3 if ia < ib else tx + 3
            if abs(sy - ty) < 0.5:
                pts = [(sx, sy), (end, ty)]
                mx, my = (sx + end) / 2, ty
            else:
                pts = [(sx, sy), (lane, sy), (lane, ty), (end, ty)]
                mx, my = (lane, (sy + ty) / 2 + 24 * n) if abs(sy - ty) > 26 else ((lane + end) / 2, ty)
        d = 'M' + ' L'.join(f'{x:.1f},{y:.1f}' for x, y in pts)
        out.append(f'<path d="{d}" fill="none" stroke="{col}" stroke-width="2" marker-end="url(#m{col[1:]})" '
                   f'class="flow"/>')
        out.append(f'<circle cx="{pts[0][0]:.1f}" cy="{pts[0][1]:.1f}" r="3.4" fill="{col}"/>')
        out.append(f'<circle cx="{mx:.1f}" cy="{my:.1f}" r="9.5" fill="#fff" stroke="{col}" stroke-width="1.6"/>')
        out.append(f'<text x="{mx:.1f}" y="{my + 4.5:.1f}" font-size="12" fill="{col}" text-anchor="middle" '
                   f'font-weight="bold">{num}</text>')
    return ''.join(out)


# ---------------------------------------------------------------------------------------------
# the steps: (step, title, sub, (place, state), highlights, arrows[(from, to, colour, label)],
#             chain lines, HCD function lines, table cell (two short lines))
STEPN = ['分配', '提交', '登记', '启动', '轮询', '数据', '写回', '收结果', '归还', '重提交', '取消']


def common_first(h):
    return [
        (0, '分配：probe 里建好 URB（主人：类驱动）', '这一步 OHCI / EHCI / xHCI（和 dwc2）都一样：URB 只是内存里的请求单，还没交给任何人',
         ('drv', 'IDLE'), ['drv'], [],
         ['usb_kbd_probe()', '  → usb_alloc_urb(0, GFP_KERNEL)', '  → usb_fill_int_urb(kbd->irq, dev, pipe, kbd->new, 8,',
          '                     usb_kbd_irq, kbd, ep->bInterval = 10)'],
         ['（还没调到 HCD）', ''], ['类驱动填好 URB，状态 IDLE', '标准主控相同']),
        (1, '提交：usb_submit_urb 把 URB 交给 HCD', 'usb.c / hcd.c 检查后挂到端点的 urb_list，调这台主控驱动的 urb_enqueue',
         ('core', 'SUBMITTED'), ['drv', 'core'],
         [('drv', 'core', BLUE, 'usb_submit_urb(kbd->irq)：主人从此变成 HCD'),
          ('core', 'hcd', BLUE, f'usb_hcd_submit_urb → hcd->driver->urb_enqueue（{HCNAME[h].lower()}_urb_enqueue）')],
         ['usb_kbd_open()', '  → usb_submit_urb(kbd->irq, GFP_KERNEL)', '  → usb_hcd_submit_urb()',
          '  → usb_hcd_link_urb_to_ep()', f'  → {HCNAME[h].lower()}_urb_enqueue()'],
         [f'{HCNAME[h].lower()}_urb_enqueue()', ''], ['usb_submit_urb → urb_enqueue', '状态 SUBMITTED']),
    ]


def common_tail(h, fin, resub, kill):
    return [
        (8, '归还：giveback，回调拿到报告', 'HCD 把 URB 还给 USB 核心；回调里 URB 已是 IDLE，主人回到类驱动',
         ('cb', 'IDLE'), ['hcd', 'core', 'cb'],
         [('hcd', 'core', PUR, 'usb_hcd_giveback_urb(urb, 0)：从端点 urb_list 摘下'),
          ('core', 'cb', BLUE, 'urb->complete = usb_kbd_irq：读 kbd->new[0..7]，上报按键')],
         [f'{fin}', '  → usb_hcd_giveback_urb()', '  → __usb_hcd_giveback_urb()', '  → usb_kbd_irq()',
          '  → input_report_key() / input_sync()'],
         ['usb_hcd_giveback_urb()', ''], ['giveback → usb_kbd_irq', '标准主控相同']),
        (9, '重新提交：在回调里再交一次', resub[0],
         ('hcd', 'SUBMITTED'), ['cb', 'core', 'hcd'] + resub[2],
         [('cb', 'core', BLUE, 'usb_kbd_irq 末尾：usb_submit_urb(urb, GFP_ATOMIC)'),
          ('core', 'hcd', BLUE, resub[1])] + resub[3],
         ['usb_kbd_irq()', '  → usb_submit_urb(urb, GFP_ATOMIC)', f'  → {HCNAME[h].lower()}_urb_enqueue()'] + resub[4],
         [f'{HCNAME[h].lower()}_urb_enqueue()', ''], resub[5]),
        (10, '取消：拔出键盘，usb_kill_urb', kill[0],
         ('drv', 'KILLED'), ['drv', 'hcd'] + kill[1],
         [('drv', 'core', BLUE, 'usb_kbd_close / disconnect：usb_kill_urb(kbd->irq)')] + kill[2]
         + [('hcd', 'drv', PUR, 'giveback(-ENOENT)：usb_kill_urb 等到这里才返回')],
         ['usb_kill_urb()', '  → usb_hcd_unlink_urb()', f'  → {HCNAME[h].lower()}_urb_dequeue()'] + kill[3],
         [f'{HCNAME[h].lower()}_urb_dequeue()', ''], kill[4]),
    ]


def steps_ohci():
    h = 'ohci'
    return common_first(h) + [
        (2, '登记：建 ED、填 TD，挂进 HCCA 的中断表', 'urb->hcpriv = urb_priv（td[]）；ED 是端点的，第一次提交时建好以后一直留着',
         ('hcd', 'SUBMITTED'), ['hcd', 'ed', 'td', 'hcca'],
         [('hcd', 'ed', PUR, 'ed_get()：中断 ED，FA=键盘地址、MPS=8，interval 10→8 ms'),
          ('hcd', 'td', PUR, 'td_submit_urb → td_fill：写进当前哑 TD，再挂一个新哑 TD，移 TailP'),
          ('hcd', 'hcca', PUR, 'ed_schedule → link_periodic：ED 挂进 int_table[b + 8i]')],
         ['ohci_urb_enqueue()', '  → ed_get()           // 端点的 ED', '  → ed_schedule() → link_periodic()',
          '  → td_submit_urb() → td_fill()'],
         ['ohci_urb_enqueue()', 'ed_get / td_fill'], ['ED（中断树）+ TD，哑 TD 收尾', 'hcpriv = urb_priv']),
        (3, '启动：中断传输不用敲门', '周期链在初始化时就开着（HcControl.PLE=1）；控制 / 批量才要写 HcCommandStatus 的 CLF / BLF',
         ('hcd', 'SUBMITTED'), ['r_ctl'],
         [('hcd', 'r_ctl', PUR, '不写寄存器：PLE 早已是 1，主控下一帧自己会看到新 TD')],
         ['（无寄存器写入）', '  控制 / 批量：ohci_writel(CLF / BLF, &regs->cmdstatus)'],
         ['（什么都不用做）', ''], ['周期链已开，不写寄存器', '控制/批量才写 CLF/BLF']),
        (4, '轮询：主控每 1 ms 自己扫表，NAK 不打扰 CPU', '没按键时键盘回 NAK：TD 原地不动，没有中断，CPU 完全不参与',
         ('hcd', 'SUBMITTED'), ['hc', 'r_fm', 'hcca', 'ed', 'td', 'dev'],
         [('hc', 'r_fm', GREEN, '帧号 n：用 HCCA.int_table[n % 32]'),
          ('hc', 'hcca', GREEN, 'DMA 读 int_table 项 → ED'),
          ('hc', 'td', GREEN, 'DMA 读 ED.HeadP → TD（HeadP≠TailP 才有活）'),
          ('hc', 'dev', GREEN, 'IN 令牌（全速，经 Hub 转发）'),
          ('dev', 'hc', ORA, 'NAK：TD 留在原处，等 8 ms 后的下一轮')],
         ['（主控硬件，没有软件）', '  每帧：int_table[n%32] → ED → TD → IN'],
         ['（CPU 空闲）', ''], ['主控按帧扫 HCCA→ED→TD', 'NAK 硬件自己再来']),
        (5, '数据：按下一个键，报告进缓冲', '主控 DMA 直接把 8 字节写到 TD.hwCBP 指的缓冲，CPU 还不知道',
         ('hcd', 'SUBMITTED'), ['dev', 'hc', 'buf'],
         [('dev', 'hc', ORA, 'DATA0：8 字节报告（按下 L：00 00 0f 00 …）'),
          ('hc', 'buf', GREEN, 'DMA 写到 TD.hwCBP 指向的 transfer_buffer')],
         ['（主控硬件）', '  DATA → DMA → 缓冲，hwCBP 前移'],
         ['（CPU 空闲）', ''], ['DATA0 → DMA 写缓冲', '']),
        (6, '写回：TD 进 Done 队列，帧尾写 DoneHead', '主控改写 TD 和 ED，把 TD 倒序挂进 Done 队列，帧尾写进 HCCA.DoneHead 并置 WDH',
         ('hcd', 'SUBMITTED'), ['td', 'ed', 'done', 'r_is'],
         [('hc', 'td', GREEN, '写 TD.CC=NoError、hwCBP=0；ED.HeadP 前移、C=翻转进位'),
          ('hc', 'done', GREEN, '帧尾写 HCCA.DoneHead（做完的 TD 倒序成链）'),
          ('hc', 'r_is', RED, 'HcInterruptStatus.WDH=1 → 中断 CPU')],
         ['（主控硬件）', '  TD → Done 队列 → HCCA.DoneHead → WDH'],
         ['（CPU 被中断）', ''], ['TD 进 Done 队列，写 DoneHead', 'WDH 中断']),
        (7, 'HCD 收结果：读 DoneHead，反转链表', '有现成的完成链表：读 DoneHead 就知道哪些 TD 做完，不用扫',
         ('hcd', 'SUBMITTED'), ['hcd', 'done', 'r_is'],
         [('r_is', 'hcd', RED, 'ohci_irq：读到 WDH'),
          ('done', 'hcd', PUR, 'dl_done_list → update_done_list：读 DoneHead，反转成正序'),
          ('hcd', 'r_is', PUR, '写 1 清 WDH，主控才会写下一个 DoneHead')],
         ['ohci_irq()', '  → dl_done_list()', '  → update_done_list()   // 反转', '  → takeback_td() → finish_urb()'],
         ['ohci_irq()', 'dl_done_list()'], ['读 DoneHead，反转链表', 'takeback_td → finish_urb']),
    ] + common_tail(h, 'finish_urb()',
                    ('ED 还在中断树上，只往它后面挂一个新 TD；主控下一轮扫到就接着轮询',
                     'ohci_urb_enqueue：ED 不动，td_fill 挂新 TD', ['td'],
                     [('hcd', 'td', PUR, 'td_fill：写进哑 TD，再挂新哑 TD')], ['  → td_submit_urb() → td_fill()'],
                     ['同一个 ED，挂新 TD', '']),
                    ('不能直接摘 ED：主控可能正缓存着它。先置跳过位，等下一帧开始（SF）确认主控不再用，才归还 URB',
                     ['ed', 'r_is'],
                     [('hcd', 'ed', PUR, 'start_ed_unlink：ED 置 sKip（ED_DEQUEUE），开 SF 中断'),
                      ('r_is', 'hcd', RED, '下一帧 SF 中断 → finish_unlinks：摘 ED 上的 TD')],
                     ['  → start_ed_unlink()   // sKip', '  … SF 中断 → finish_unlinks()'],
                     ['ED 置 sKip，等下一帧 SF', 'finish_unlinks → giveback']))


def steps_ehci():
    h = 'ehci'
    return common_first(h) + [
        (2, '登记：建 QH、qTD，挂进周期帧表', 'urb->hcpriv = qh；全速键盘在高速 Hub 后面，QH 里记下 Hub 地址 / 口，用 split 经 TT 传',
         ('hcd', 'SUBMITTED'), ['hcd', 'qtd', 'qh', 'fl'],
         [('hcd', 'qtd', PUR, 'qh_urb_transaction：建 qTD（IN、8 字节、IOC=1）'),
          ('hcd', 'qh', PUR, 'qh_make：S-mask / C-mask、Hub 地址 / 口；qh_append_tds 挂 qTD'),
          ('hcd', 'fl', PUR, 'qh_schedule → qh_link_periodic：每第 8 项指向这个 QH')],
         ['ehci_urb_enqueue()', '  → intr_submit()', '  → qh_urb_transaction()  // qTD',
          '  → qh_append_tds()', '  → qh_schedule() → qh_link_periodic()'],
         ['intr_submit()', 'qh_make / qh_link_periodic'], ['QH（S/C-mask、TT）+ qTD', '挂进帧表，hcpriv = qh']),
        (3, '启动：第一次打开周期调度', '只有周期表从空变成非空时才写 USBCMD.PSE；以后再提交都不用碰寄存器',
         ('hcd', 'SUBMITTED'), ['r_cmd'],
         [('hcd', 'r_cmd', PUR, 'enable_periodic：USBCMD.PSE=1（之后就一直开着）')],
         ['qh_link_periodic()', '  → enable_periodic()', '  → ehci_writel(cmd | CMD_PSE, &regs->command)'],
         ['enable_periodic()', ''], ['第一次：USBCMD.PSE=1', '以后不写']),
        (4, '轮询：每个微帧扫帧表，NAK 不打扰 CPU', 'S-mask 指定的微帧发 SSPLIT，C-mask 的微帧发 CSPLIT；键盘 NAK 时 qTD 仍 Active，没有中断',
         ('hcd', 'SUBMITTED'), ['hc', 'r_fri', 'fl', 'qh', 'qtd', 'dev'],
         [('hc', 'r_fri', GREEN, 'FRINDEX / 8 → 帧表下标'),
          ('hc', 'fl', GREEN, 'DMA 读帧表项 → QH'),
          ('hc', 'qh', GREEN, '读 QH overlay（当前 qTD 副本）'),
          ('hc', 'dev', GREEN, 'SSPLIT / CSPLIT：Hub 的 TT 转成全速 IN'),
          ('dev', 'hc', ORA, 'NAK：qTD 仍 Active，8 ms 后再来')],
         ['（主控硬件，没有软件）', '  每微帧：帧表 → QH → overlay → split'],
         ['（CPU 空闲）', ''], ['主控按微帧扫帧表→QH', 'split 经 TT；NAK 硬件再来']),
        (5, '数据：按下一个键，报告进缓冲', 'CSPLIT 收到 DATA0；主控 DMA 把 8 字节写到 qTD 缓冲指针处',
         ('hcd', 'SUBMITTED'), ['dev', 'hc', 'buf'],
         [('dev', 'hc', ORA, 'CSPLIT 拿到 DATA0：8 字节报告'),
          ('hc', 'buf', GREEN, 'DMA 写到 qTD 缓冲指针指的 transfer_buffer')],
         ['（主控硬件）', '  DATA → DMA → 缓冲'],
         ['（CPU 空闲）', ''], ['DATA0 → DMA 写缓冲', '']),
        (6, '写回：清 qTD 的 Active，置 USBINT', '没有完成链表：主控只在原地改 qTD token（Active=0、剩余字节、DT），IOC=1 就中断',
         ('hcd', 'SUBMITTED'), ['qtd', 'qh', 'r_sts'],
         [('hc', 'qtd', GREEN, '写 qTD token：Active=0、Total Bytes=0、DT 翻转'),
          ('hc', 'qh', GREEN, '更新 QH overlay，指向下一个（哑）qTD'),
          ('hc', 'r_sts', RED, 'IOC → USBSTS.USBINT=1 → 中断 CPU')],
         ['（主控硬件）', '  qTD.token.Active = 0 → USBSTS.USBINT'],
         ['（CPU 被中断）', ''], ['原地清 qTD.Active', 'USBINT 中断']),
        (7, 'HCD 收结果：自己扫 QH 找做完的 qTD', '中断只说“有东西完成了”，HCD 得遍历周期调度里的 QH，逐个看 qTD 的 Active 位',
         ('hcd', 'SUBMITTED'), ['hcd', 'qh', 'qtd', 'r_sts'],
         [('r_sts', 'hcd', RED, 'ehci_irq：读 USBSTS，写 1 清 USBINT'),
          ('hcd', 'qh', PUR, 'scan_intr：遍历中断 QH 链'),
          ('qtd', 'hcd', PUR, 'qh_completions：Active=0 的 qTD 就是做完的')],
         ['ehci_irq()', '  → ehci_work()', '  → scan_intr()', '  → qh_completions()', '  → ehci_urb_done()'],
         ['ehci_work()', 'scan_intr / qh_completions'], ['扫 QH，看 qTD.Active', 'qh_completions → urb_done']),
    ] + common_tail(h, 'ehci_urb_done()',
                    ('QH 还挂在帧表上，只往它后面接一个新 qTD；PSE 早开着，不碰寄存器',
                     'ehci_urb_enqueue：同一个 QH，qh_append_tds 接新 qTD', ['qtd'],
                     [('hcd', 'qtd', PUR, 'qh_append_tds：新 qTD 写进哑 qTD 位置')], ['  → qh_append_tds()'],
                     ['同一个 QH，挂新 qTD', '']),
                    ('中断 QH 先从帧表摘下，再等一帧（hrtimer）确认主控不再读它，才归还 URB；异步 QH 要敲 IAAD 门铃等 IAA',
                     ['fl', 'qh'],
                     [('hcd', 'fl', PUR, 'start_unlink_intr → qh_unlink_periodic：帧表不再指向 QH'),
                      ('hcd', 'qh', PUR, '等一帧（hrtimer）→ end_unlink_intr')],
                     ['  → start_unlink_intr()', '  → qh_unlink_periodic()', '  … 一帧后 end_unlink_intr()'],
                     ['从帧表摘 QH，等一帧', '异步 QH 用 IAAD 门铃']))


def steps_xhci():
    h = 'xhci'
    return common_first(h) + [
        (2, '登记：在端点的 Transfer Ring 写一个 TRB', 'urb->hcpriv = urb_priv（td）；间隔、TT 等早在 Configure Endpoint 时写进 Context，这里只写 TRB',
         ('hcd', 'SUBMITTED'), ['hcd', 'tr', 'ctx'],
         [('hcd', 'tr', PUR, 'queue_trb：Normal TRB（缓冲、8 字节、IOC、ISP），最后翻 cycle 位'),
          ('hcd', 'ctx', PUR, '（只读）EP Context：Interval、TR Dequeue 已在配置时写好')],
         ['xhci_urb_enqueue()', '  → xhci_queue_intr_tx()', '  → xhci_queue_bulk_tx()',
          '  → prepare_transfer() → queue_trb()', '  → giveback_first_trb()'],
         ['xhci_urb_enqueue()', 'queue_trb()'], ['Transfer Ring 写 Normal TRB', 'hcpriv = urb_priv']),
        (3, '启动：敲门铃', '每次入队都要写 Doorbell：告诉主控这个槽的 EP1 IN（DCI 3）有新 TRB',
         ('hcd', 'SUBMITTED'), ['r_db'],
         [('hcd', 'r_db', PUR, 'xhci_ring_ep_doorbell：Doorbell[slot] = 3（EP1 IN）')],
         ['giveback_first_trb()', '  → xhci_ring_ep_doorbell()', '  → writel(DB_VALUE(ep_index, stream), db_addr)'],
         ['xhci_ring_ep_doorbell()', ''], ['写 Doorbell[slot]=3', '每次入队都敲']),
        (4, '轮询：主控按间隔自己调度，NAK 不打扰 CPU', '主控按 EP Context 的 Interval 服务这个端点；全速设备经 TT 的 split 也由主控自己做',
         ('hcd', 'SUBMITTED'), ['hc', 'ctx', 'tr', 'dev'],
         [('hc', 'ctx', GREEN, '读 EP Context：Interval、TR Dequeue 指针、DCS'),
          ('hc', 'tr', GREEN, 'DMA 读 TRB：cycle 位等于 DCS 才是新的'),
          ('hc', 'dev', GREEN, 'IN（经 Hub 的 TT，split 主控自己做）'),
          ('dev', 'hc', ORA, 'NAK：主控按间隔再试，不写事件')],
         ['（主控硬件，没有软件）', '  按 Interval：EP Context → TRB → IN'],
         ['（CPU 空闲）', ''], ['主控按 Interval 读 TRB', 'split、NAK 都由主控处理']),
        (5, '数据：按下一个键，报告进缓冲', '主控 DMA 把 8 字节写到 Normal TRB 指的缓冲',
         ('hcd', 'SUBMITTED'), ['dev', 'hc', 'buf'],
         [('dev', 'hc', ORA, 'DATA0：8 字节报告'),
          ('hc', 'buf', GREEN, 'DMA 写到 TRB 指向的 transfer_buffer')],
         ['（主控硬件）', '  DATA → DMA → 缓冲'],
         ['（CPU 空闲）', ''], ['DATA0 → DMA 写缓冲', '']),
        (6, '写回：在 Event Ring 写一个 Transfer Event', '结果不改 TRB 本身：主控往事件环写一条事件，带上完成的 TRB 地址、完成码、剩余长度',
         ('hcd', 'SUBMITTED'), ['er', 'r_iman'],
         [('hc', 'er', GREEN, 'Transfer Event TRB：TRB 指针 · Success · 剩余 0 · cycle 位'),
          ('hc', 'r_iman', RED, 'IMAN.IP=1 → MSI / 中断 CPU')],
         ['（主控硬件）', '  Event Ring ← Transfer Event → IMAN.IP'],
         ['（CPU 被中断）', ''], ['事件环写 Transfer Event', 'IMAN.IP 中断']),
        (7, 'HCD 收结果：读事件环，按 TRB 指针找到 td', '事件里直接带着 TRB 地址，不用扫；处理完把 ERDP 写到最新位置',
         ('hcd', 'SUBMITTED'), ['hcd', 'er', 'r_iman', 'r_erdp'],
         [('r_iman', 'hcd', RED, 'xhci_irq：写 1 清 IMAN.IP'),
          ('er', 'hcd', PUR, 'handle_tx_event：事件的 TRB 指针 → 端点环上的 td'),
          ('hcd', 'r_erdp', PUR, '写 ERDP：事件处理到这里')],
         ['xhci_irq()', '  → xhci_handle_event()', '  → handle_tx_event()', '  → process_bulk_intr_td() → finish_td()',
          '  → xhci_giveback_urb_in_irq()'],
         ['handle_tx_event()', 'finish_td()'], ['读事件，按 TRB 指针找 td', '写 ERDP']),
    ] + common_tail(h, 'xhci_giveback_urb_in_irq()',
                    ('同一个 Transfer Ring 往后写下一个 TRB，再敲一次门铃',
                     'xhci_urb_enqueue：环上写下一个 TRB，再敲门铃', ['tr', 'r_db'],
                     [('hcd', 'tr', PUR, 'queue_trb：enqueue 指针后移，写新 Normal TRB'),
                      ('hcd', 'r_db', PUR, '再敲 Doorbell[slot] = 3')], ['  → queue_trb() → xhci_ring_ep_doorbell()'],
                     ['环上写下一个 TRB', '再敲门铃']),
                    ('要先让主控停下这个端点：命令环写 Stop Endpoint，等完成事件，再用 Set TR Dequeue Pointer 跳过被取消的 TRB',
                     ['cr', 'r_db0', 'er'],
                     [('hcd', 'cr', PUR, 'xhci_queue_stop_endpoint：命令环写 Stop Endpoint，敲 Doorbell[0]'),
                      ('hc', 'er', GREEN, 'Command Completion Event：端点已停'),
                      ('hcd', 'cr', PUR, 'Set TR Dequeue Pointer：跳过被取消的 td')],
                     ['  → xhci_queue_stop_endpoint()', '  … xhci_handle_cmd_stop_ep()',
                      '  → xhci_queue_new_dequeue_state()'],
                     ['Stop Endpoint 命令 + 事件', 'Set TR Dequeue Pointer']))


def steps_dwc2():
    return [
        (0, '分配：probe 里建好 URB（主人：类驱动）', '本项目 usbkbd.c：usb_alloc_urb + usb_fill_int_urb；URB 只是内存里的请求单，还没交给 dwc2',
         ('drv', 'IDLE'), ['drv'], [],
         ['usbkbd_probe()   // input/usbkbd.c', '  → kbd->irq_urb = usb_alloc_urb()',
          '  → usb_fill_int_urb(kbd->irq_urb, udev, ep,', '        kbd->report, 8, usbkbd_irq_complete, kbd, interval)'],
         ['（还没调到 HCD）', ''], ['类驱动填好 URB，状态 IDLE', '四种主控相同']),
        (1, '提交：usb_submit_urb 把 URB 交给 dwc2', 'usb.c 把状态改成 SUBMITTED，再调这台主控的 ops->submit_urb = dwc2_submit_urb',
         ('core', 'SUBMITTED'), ['drv', 'core'],
         [('drv', 'core', BLUE, 'usb_submit_urb(kbd->irq_urb)：usb.c:203，IDLE → SUBMITTED，主人变成 HCD'),
          ('core', 'hcd', BLUE, 'udev->ops->submit_urb(urb) = dwc2_submit_urb（dwc2.c:1302）')],
         ['usbkbd_probe()', '  → usb_submit_urb(kbd->irq_urb)   // usb.c:203', '  → urb->state = URB_SUBMITTED',
          '  → udev->ops->submit_urb(urb)', '  → dwc2_submit_urb()   // dwc2.c:1302'],
         ['dwc2_submit_urb()', ''], ['usb_submit_urb → ops->submit_urb', '状态 SUBMITTED']),
        (2, '登记：在 interrupt_rx[4] 里占一个槽', '没有 hcpriv，也没有主控能读的描述符：按 urb 指针找同一个槽（重提交）或空槽，记下 urb、mps，pending = 1',
         ('hcd', 'SUBMITTED'), ['hcd', 'irx0', 'buf'],
         [('hcd', 'irx0', PUR, '找槽：interrupt_rx[i].urb == urb，否则 urb == 0 的空槽；写 urb、mps = 8、pending = 1'),
          ('hcd', 'buf', PUR, 'memset 清零 + cache_clean_invalidate_range：DMA 前把缓存刷进内存')],
         ['dwc2_submit_urb()', '  for i: interrupt_rx[i].urb == urb ?', '  else:  interrupt_rx[i].urb == 0',
          '  memset(report); cache_clean_invalidate_range()', '  req->urb = urb; req->mps = 8; req->pending = 1',
          '  → dwc2_interrupt_schedule_locked()'],
         ['dwc2_submit_urb()', '找槽 · pending = 1'], ['interrupt_rx[i]：urb、pending = 1', '软件数组，主控看不见']),
        (3, '启动：CPU 挑一个 pending 槽，写满通道 6', '通道 6 空闲（interrupt_rx_inflight = -1）才发；从 rotate 起轮转挑 pending 槽，查 usb_route 得 Hub / 口，最后写 HCCHAR6.CHENA',
         ('hcd', 'SUBMITTED'), ['hcd', 'irx0', 'route', 'r_splt', 'r_dma', 'r_tsiz', 'r_char'],
         [('hcd', 'irx0', PUR, 'schedule_locked：pending = 0、inflight = 1，interrupt_rx_inflight = i'),
          ('route', 'hcd', PUR, '读 usb_route[键盘地址]：hub、port（键盘在 Hub 后面，要 split）'),
          ('hcd', 'r_splt', PUR, 'HCSPLT6 = SPLTENA | HUBADDR | PRTADDR'),
          ('hcd', 'r_tsiz', PUR, 'HCTSIZ6 = 8 字节 · 1 包 · PID DATA0/1（CPU 自己记的翻转位）'),
          ('hcd', 'r_dma', PUR, 'HCDMA6 = DWC2_DMA_BUS(report)'),
          ('hcd', 'r_char', PUR, 'HCCHAR6 = 地址 · EP1 · 中断 · MPS 8 · IN | CHENA → 通道开始')],
         ['dwc2_interrupt_schedule_locked()', '  i = rotate 起第一个 pending 的槽', '  pending = 0; inflight = 1',
          '  → dwc2_interrupt_rx_start(req)   // dwc2.c:932', '  wr(HCSPLT(6)); wr(HCDMA(6)); wr(HCTSIZ(6))',
          '  wr(HCCHAR(6), … | HCCHAR_CHENA)'],
         ['dwc2_interrupt_rx_start()', '← schedule_locked()'], ['CPU 写 HCSPLT / HCDMA / HCTSIZ / HCCHAR', '每轮询一次都写一遍']),
        (4, '轮询：通道发 SSPLIT / CSPLIT，每一步都回到 CPU', '键盘在 Hub 后面：SSPLIT 得 ACK 后在中断里立刻发 CSPLIT；回 NAK 就放掉通道，retry_work 等 bInterval 后回到步骤 3',
         ('hcd', 'SUBMITTED'), ['hc', 'dev', 'r_int', 'r_splt', 'wq_per'],
         [('hc', 'dev', GREEN, 'SSPLIT（Hub / 口来自 HCSPLT6）：让 Hub 的 TT 去问键盘'),
          ('dev', 'hc', ORA, 'TT 回 ACK → HCINT6.ACK → 中断 CPU'),
          ('hcd', 'r_splt', PUR, 'dwc2_irq → irq_fast：置 COMPSPLT，重写 HCCHAR6 发 CSPLIT（在中断里赶微帧）'),
          ('dev', 'hc', ORA, 'CSPLIT 回 NAK（没按键）或 NYET（TT 还没结果）'),
          ('r_int', 'hcd', RED, 'HCINT6.NAK → 中断 → schedule_work → rx_complete：放掉通道 6'),
          ('hcd', 'wq_per', PUR, 'mod_delayed_work(dwc2_periodic_wq, retry_work)：10 ms 后 pending = 1，回到步骤 3')],
         ['dwc2_irq()   // HCINT6.ACK', '  → dwc2_interrupt_rx_irq_fast()   // 写 COMPSPLT',
          'dwc2_irq()   // HCINT6.NAK → schedule_work()', '  → dwc2_interrupt_rx_complete()',
          '  → release_locked(); mod_delayed_work(retry_work)', 'dwc2_interrupt_retry_work()   // 10 ms 后',
          '  → pending = 1 → schedule_locked() → 步骤 3'],
         ['rx_irq_fast()', 'rx_complete → retry_work'], ['每次轮询：中断 + work + 定时器', 'CPU 重写通道寄存器']),
        (5, '数据：按下一个键，通道 DMA 写进 report', 'CSPLIT 拿到 DATA0；通道按 HCDMA6 的地址把 8 字节写进 kbd->report，CPU 还不知道',
         ('hcd', 'SUBMITTED'), ['dev', 'hc', 'buf', 'r_dma'],
         [('dev', 'hc', ORA, 'CSPLIT 拿到 DATA0：8 字节报告（按下 L：00 00 0f 00 …）'),
          ('r_dma', 'hc', GREEN, '目的地址来自 HCDMA6'),
          ('hc', 'buf', GREEN, 'DMA 写 8 字节到 kbd->report')],
         ['（通道硬件）', '  DATA0 → DMA → HCDMA6 指的 report'],
         ['（CPU 空闲）', ''], ['DATA0 → DMA 写 report', '地址来自 HCDMA6']),
        (6, '写回：结果只写进通道寄存器', '内存里没有任何结果：通道停下，HCINT6.XFERCOMPL、HCTSIZ6 剩余 0；HAINT 第 6 位 → GINTSTS.HCHINT → 中断',
         ('hcd', 'SUBMITTED'), ['r_tsiz', 'r_int', 'r_haint'],
         [('hc', 'r_tsiz', GREEN, 'HCTSIZ6：剩余字节 = 0'),
          ('hc', 'r_int', GREEN, 'HCINT6 = XFERCOMPL · CHHLTD，通道停下'),
          ('hc', 'r_haint', RED, 'HAINT 第 6 位 → GINTSTS.HCHINT → 中断 CPU')],
         ['（通道硬件）', '  HCINT6 / HCTSIZ6 → HAINT → GINTSTS.HCHINT'],
         ['（CPU 被中断）', ''], ['HCINT6.XFERCOMPL、HCTSIZ6 剩余', '结果只在寄存器里']),
        (7, 'HCD 收结果：中断 → system_wq → 读通道寄存器', 'dwc2_irq 只屏蔽通道、排一个 work；kworker 里 rx_complete 读 HCINT6 / HCTSIZ6 算长度，翻 PID，invalidate，放掉通道 6',
         ('hcd', 'SUBMITTED'), ['hcd', 'r_haint', 'wq_sys', 'r_int', 'buf', 'irx0'],
         [('r_haint', 'hcd', RED, 'dwc2_irq：HAINT 第 6 位；屏蔽 HAINTMSK，dwc2_irq_pending |= 1 << 6'),
          ('hcd', 'wq_sys', PUR, 'schedule_work(&interrupt_rx[inflight].work)'),
          ('r_int', 'hcd', PUR, 'kworker：dwc2_interrupt_urb_work → rx_complete 读 HCINT6、HCTSIZ6 → 8 字节'),
          ('hcd', 'buf', PUR, 'cache_invalidate_range(report)：读到 DMA 写进来的新数据'),
          ('hcd', 'irx0', PUR, 'release_locked：inflight = 0，interrupt_rx_inflight = -1；再 schedule 下一个')],
         ['dwc2_irq()   // dwc2.c:2008', '  → wr(HAINTMSK, … & ~(1 << 6))', '  → schedule_work(&ch6_req->work)   // system_wq',
          'dwc2_interrupt_urb_work()   // kworker', '  → dwc2_interrupt_rx_complete()   // HCINT6, HCTSIZ6',
          '  → cache_invalidate_range(); 翻 PID; release', '  → usb_hcd_giveback_urb(urb, 0, 8)'],
         ['dwc2_interrupt_urb_work()', 'rx_complete()'], ['中断 → system_wq → 读 HCINT6 / HCTSIZ6', '放掉通道 6']),
        (8, '归还：giveback，回调排一个 work 处理报告', 'usb.c 把 URB 从 SUBMITTED 改回 IDLE 再调回调；usbkbd_irq_complete 很短，只把 rx_work 排进 usbkbd_wq',
         ('cb', 'IDLE'), ['hcd', 'core', 'cb'],
         [('hcd', 'core', PUR, 'usb_hcd_giveback_urb(urb, 0, 8)：usb.c:236，SUBMITTED → IDLE'),
          ('core', 'cb', BLUE, 'complete = usbkbd_irq_complete → queue_work(&usbkbd_wq, &kbd->rx_work)')],
         ['usb_hcd_giveback_urb()   // usb.c:236', '  → urb->state = URB_IDLE', '  → usbkbd_irq_complete()',
          '  → queue_work(&usbkbd_wq, &kbd->rx_work)', 'usbkbd_rx_work()   // kworker', '  → input_report_key() / input_sync()'],
         ['usb_hcd_giveback_urb()', ''], ['giveback → usbkbd_irq_complete', 'rx_work 里上报按键']),
        (9, '重新提交：rx_work 末尾再交一次', '同一个 URB 回到同一个槽，pending = 1；通道空闲就马上把通道寄存器全部重写一遍（又是步骤 3）',
         ('hcd', 'SUBMITTED'), ['cb', 'core', 'hcd', 'irx0', 'r_char'],
         [('cb', 'core', BLUE, 'usbkbd_rx_work 末尾：usb_submit_urb(kbd->irq_urb)'),
          ('core', 'hcd', BLUE, 'dwc2_submit_urb：找到同一个槽'),
          ('hcd', 'irx0', PUR, 'pending = 1'),
          ('hcd', 'r_char', PUR, 'schedule → rx_start：HCSPLT6 / HCDMA6 / HCTSIZ6 / HCCHAR6 全部重写')],
         ['usbkbd_rx_work()', '  → usb_submit_urb(kbd->irq_urb)', '  → dwc2_submit_urb()   // 同一个槽',
          '  → dwc2_interrupt_schedule_locked()', '  → dwc2_interrupt_rx_start()'],
         ['dwc2_submit_urb()', '→ rx_start()'], ['同一个槽，pending = 1', '通道寄存器全部重写']),
        (10, '取消：拔出键盘，usb_kill_urb', '没有描述符要摘：清 pending；正在通道上就 halt 通道 6、关它的中断；取消 retry_work 和 work，最后清空槽',
         ('drv', 'KILLED'), ['drv', 'hcd', 'irx0', 'r_char', 'wq_per'],
         [('drv', 'core', BLUE, 'usbkbd_remove → usb_kill_urb(kbd->irq_urb)：killed = 1'),
          ('core', 'hcd', BLUE, 'ops->kill_urb = dwc2_kill_urb（dwc2.c:1536）'),
          ('hcd', 'r_char', PUR, '正在通道上：halt_channel(6)，HCINTMSK6 = 0，HAINTMSK 清第 6 位，HCSPLT6 = 0'),
          ('hcd', 'wq_per', PUR, 'cancel_delayed_work_sync(retry_work)、cancel_work_sync(work)'),
          ('hcd', 'irx0', PUR, 'req->urb = 0：槽空出来，再 schedule 别的 pending 槽'),
          ('core', 'drv', BLUE, 'usb_kill_urb 等 completing 归 0，state = URB_KILLED（不调回调）')],
         ['usbkbd_remove()', '  → usb_kill_urb()   // usb.c:278', '  → dwc2_kill_urb()   // dwc2.c:1536',
          '  → halt_channel(6); 关 HCINTMSK6 / HAINTMSK', '  → cancel_delayed_work_sync(&req->retry_work)',
          '  → req->urb = 0; dwc2_interrupt_schedule_locked()', '  → urb->state = URB_KILLED'],
         ['dwc2_kill_urb()', ''], ['halt 通道 6，取消定时器', '清空槽；不调回调']),
    ]


ALL = {'dwc2': steps_dwc2(), 'ohci': steps_ohci(), 'ehci': steps_ehci(), 'xhci': steps_xhci()}
NCHAIN, NLEG = 7, 6


def build_beats():
    beats = []
    for h in HCS:
        for (s, title, sub, (place, state), hl, arrows, chain, fn, tab) in ALL[h]:
            x, y = PLACE[place]
            for n in hl + [a for a, *_ in arrows] + [b for _, b, *_ in arrows]:
                if n not in ANCH and n not in ELEM[h]:
                    print('WARN unknown element', h, s, n)
            beats.append({
                'h': h, 's': s, 'title': title, 'sub': sub,
                'tok': [x, y, state, place],
                'hl': [f'{h}_{n}' if n not in ANCH else n for n in hl],
                'arrows': arrow_svg(h, [(a, b, c) for a, b, c, _ in arrows]),
                'leg': [['①②③④⑤⑥'[i] + ' ' + lab, c] for i, (_, _, c, lab) in enumerate(arrows)],
                'chain': chain, 'fn': fn, 'tab': tab,
            })
            for i, f in enumerate(fn):
                if tw(f, 11.5 if i == 0 else 11, True) > C['hcd'][1] - 18:
                    print('WARN fn', h, s, f)
            for l in chain:
                if tw(l, 11.5, True) > 516:
                    print('WARN chain', h, s, l)
            for l, _ in beats[-1]['leg']:
                if tw(l, 12) > 840:
                    print('WARN leg', h, s, l)
            if len(chain) > NCHAIN:
                print('WARN chain lines', h, s)
            if tw(title, 16) + 60 > W - 160 or tw(sub, 12.5) > W - 80:
                print('WARN title', h, s)
    return beats


# ---------------------------------------------------------------------------------------------
SC = {'SUBMITTED': (RED_BG, RED), 'IDLE': (BLUE_BG, BLUE), 'KILLED': (GRAY_BG, GRAY)}
HCX = {   # a small picture of each controller inside its box
    'dwc2': ('host channel × 8（硬件）', [('ch0', '控制'), ('ch1', ''), ('ch2', ''), ('ch3', ''), ('ch4', '批量'),
                                       ('ch5', ''), ('ch6', 'HID 中断'), ('ch7', '根 Hub')],
             ['没有调度器：寄存器写满 + CHENA', '就发一次，完了停下等 CPU']),
    'ohci': ('List processor（每 1 ms）', [('SOF', ''), ('周期', 'HCCA 树'), ('控制', 'ED 链'), ('批量', 'ED 链')],
             ['每帧先走周期链，余下时间', '给控制 / 批量；结果进 Done 队列']),
    'ehci': ('两个调度器', [('periodic', '帧表'), ('async', 'QH 环')],
             ['periodic 每微帧按帧表走；', 'async 绕 QH 环；结果原地写回 qTD']),
    'xhci': ('Doorbell → 端点调度', [('Slot', 'Context'), ('EP', 'Interval'), ('Ring', 'TRB')],
             ['敲门铃后主控自己按间隔', '读环；结果写 Event Ring']),
}


def draw_hcx(h, on):
    title, cells, notes = HCX[h]
    o.append(f'<g id="hcx_{h}"{"" if on else " display=\"none\""}>')
    x0, y0 = C['hc'][0] + 12, TOP + 132
    t(x0, y0, title, 11.5, GREEN, weight='bold')
    n = len(cells)
    per = 4 if n > 4 else n
    cw = (C['hc'][1] - 24 - (per - 1) * 5) / per
    for i, (a, b) in enumerate(cells):
        x, y = x0 + (i % per) * (cw + 5), y0 + 10 + (i // per) * 40
        hot = a == 'ch6'
        r(x, y, cw, 34, RED_BG if hot else '#fff', RED if hot else GREEN, rx=3, sw=1.4 if hot else 1.1)
        t(x + cw / 2, y + 15, a, 10.5, RED if hot else GREEN, 'middle', 'bold', mono=True)
        if b:
            t(x + cw / 2, y + 28, b, 9.5, INK, 'middle')
    ny = y0 + 10 + ((n - 1) // per + 1) * 40 + 14
    for j, s in enumerate(notes):
        t(x0, ny + j * 16, s, 10.5, MUTED)
        if tw(s, 10.5) > C['hc'][1] - 20:
            print('WARN hcx', h, s)
    o.append('</g>')


def draw_board(b0):
    h0 = b0['h']
    I = HCI[h0]
    t(W / 2, 32, 'dwc2 / OHCI / EHCI / xHCI 上一个键盘中断 URB 的流转：谁持有 URB、谁读写内存里的队列、谁敲寄存器', 19, INK,
      'middle', 'bold')
    t(W / 2, 56, 'dwc2 用本项目的函数名（kernel/drivers/usb/host/dwc2.c、input/usbkbd.c）；OHCI / EHCI / xHCI 按 Linux 的 '
      'ohci-q.c / ehci-q.c / ehci-sched.c / xhci-ring.c，字段名按三份规范', 12.5, MUTED, 'middle')
    t(W / 2, 76, '内存里紫色 = 只有 CPU 读写的软件队列，蓝色 = 主控按规范格式 DMA 读写，绿色 = 数据缓冲；'
      '在浏览器里打开可选主控、逐拍播放（参照 hcd-register-compare.svg 的账本画法）', 12, MUTED, 'middle')
    # controls
    cy = 96
    x = 40
    for hid in HCS:
        on = hid == h0
        o.append(f'<g id="hc_{hid}" class="btn" style="cursor:pointer"><rect id="hc_{hid}_r" x="{x}" y="{cy}" '
                 f'width="68" height="30" rx="6" fill="{BRN if on else "#fff"}" stroke="{BRN}" stroke-width="1.4"/>'
                 f'<text id="hc_{hid}_t" x="{x + 34}" y="{cy + 20}" font-size="14" font-weight="bold" '
                 f'fill="{"#fff" if on else BRN}" text-anchor="middle">{HCNAME[hid]}</text></g>')
        x += 74
    x += 10
    for bid, s in [('b_restart', '⟲ 重来'), ('b_prev', '◀ 上一拍'), ('b_next', '下一拍 ▶'), ('b_auto', '▶▶ 自动')]:
        wd = tw(s, 13) + 22
        o.append(f'<g id="{bid}" class="btn" style="cursor:pointer"><rect x="{x}" y="{cy}" width="{wd:.0f}" height="30" '
                 f'rx="15" fill="#fff" stroke="{MUTED}" stroke-width="1.3"/><text id="{bid}_t" x="{x + wd / 2:.0f}" '
                 f'y="{cy + 20}" font-size="13" fill="{INK}" text-anchor="middle">{esc(s)}</text></g>')
        x += wd + 8
    x += 10
    for si, n in enumerate(STEPN):
        wd = tw(n, 12) + 24
        on = si == b0['s']
        o.append(f'<g id="chip{si}" class="btn" style="cursor:pointer"><rect id="chip{si}_r" x="{x:.0f}" y="{cy}" '
                 f'width="{wd:.0f}" height="30" rx="6" fill="{BRN if on else "#fff"}" stroke="{BRN}" stroke-width="1.2"/>'
                 f'<text id="chip{si}_t" x="{x + wd / 2:.0f}" y="{cy + 20}" font-size="12" '
                 f'fill="{"#fff" if on else BRN}" text-anchor="middle">{si} {esc(n)}</text></g>')
        x += wd + 4
    if x > W - 30:
        print('WARN controls too wide', x)
    t(40, 152, f"步骤 {b0['s']}：{b0['title']}", 16, INK, weight='bold', id='cap')
    t(40, 174, b0['sub'], 12.5, MUTED, id='sub')
    t(W - 40, 152, '', 12, MUTED, 'end', id='beatno')
    # board frame
    r(30, TOP - 34, W - 60, BH + 44, '#fcfcfd', '#d0d7de', rx=10)
    heads = {'drv': ('类驱动 usbkbd', 'URB 的主人（IDLE）'), 'core': ('USB 核心', 'usb.c / hcd.c'),
             'hcd': ('HCD 驱动（CPU）', ''), 'mem': ('内存里的队列 + 寄存器', '紫 = 只有 CPU 读写 · 蓝 = 主控 DMA 读写'),
             'hc': ('主控 + 键盘', '')}
    for k, (x0, w0) in C.items():
        t(x0 + w0 / 2, TOP - 14, heads[k][0], 13.5, INK, 'middle', 'bold')
        if heads[k][1]:
            t(x0 + w0 / 2, TOP + 2, heads[k][1], 11, MUTED, 'middle')
    t(C['hcd'][0] + C['hcd'][1] / 2, TOP + 2, I['hcd'], 11, MUTED, 'middle', id='hcdname')
    # driver / core / hcd columns
    r(*ANCH['drv'], BLUE_BG, BLUE, id='drv')
    t(48, TOP + 58, I['drv'][0], 10.5, BLUE, mono=True, id='drvt0')
    t(48, TOP + 74, I['drv'][1], 10.5, BLUE, mono=True, id='drvt1')
    r(*ANCH['cb'], PUR_BG, PUR, id='cb')
    t(48, TOP + BH - 152, I['cb'][0], 10.5, PUR, mono=True, id='cbt0')
    t(48, TOP + BH - 137, I['cb'][1], 10.5, PUR, id='cbt1')
    r(*ANCH['core'], BLUE_BG, BLUE, id='core')
    t(212, TOP + 188, 'usb_submit_urb', 11, BLUE, mono=True)
    t(212, TOP + 276, 'usb_hcd_giveback_urb', 11, BLUE, mono=True)
    r(*ANCH['hcd'], PUR_BG, PUR, id='hcd')
    hx = C['hcd'][0] + 10
    t(hx, TOP + 52, '当前在跑：', 11.5, MUTED)
    t(hx, TOP + 72, b0['fn'][0], 11.5, PUR, mono=True, weight='bold', id='fn0')
    t(hx, TOP + 90, b0['fn'][1], 11, PUR, mono=True, id='fn1')
    o.append(f'<line x1="{hx}" y1="{TOP + 112}" x2="{hx + C["hcd"][1] - 20}" y2="{TOP + 112}" stroke="#d8b9ff"/>')
    t(hx, TOP + 134, 'CPU 在这条路上的活：', 11.5, INK, weight='bold')
    for h in HCS:
        for j, s in enumerate(HCI[h]['cj']):
            if tw(s, 11) > C['hcd'][1] - 22:
                print('WARN cj', h, s)
    for j in range(6):
        s = I['cj'][j]
        t(hx, TOP + 154 + j * 18, s, 11, INK if s.startswith('·') or j == 0 else MUTED, id=f'cj{j}')
    t(hx, TOP + BH - 130, 'SUBMITTED 时 URB 在这里', 11, MUTED)
    for h in HCS:
        for s in HCI[h]['hp']:
            if tw(s, 11) > C['hcd'][1] - 22:
                print('WARN hp', h, s)
    t(hx, TOP + BH - 50, I['hp'][0], 11, MUTED, id='hp0')
    t(hx, TOP + BH - 34, I['hp'][1], 11, MUTED, id='hp1')
    # memory column: one group per controller
    x, w = C['mem']
    r(x, TOP + 24, w, BH - 28, '#fff', '#d0d7de', rx=8)
    for h in HCS:
        disp = '' if h == h0 else ' display="none"'
        o.append(f'<g id="mem_{h}"{disp}>')
        draw_mem(h)
        o.append('</g>')
    # controller + keyboard
    r(*ANCH['hc'], GREEN_BG, GREEN, id='hc')
    hx = C['hc'][0] + 12
    t(hx, TOP + 52, I['name'] + ' 主控', 13, GREEN, weight='bold', id='hcn')
    for j in range(3):
        t(hx, TOP + 72 + j * 18, I['line'][j], 11.5, INK if j < 2 else MUTED, id=f'hcl{j}')
    for h in HCS:
        draw_hcx(h, h == h0)
    r(*ANCH['dev'], GRAY_BG, MUTED, id='dev')
    t(hx, TOP + BH - 120, '键盘 EP1 IN（全速）', 12.5, INK, weight='bold')
    t(hx, TOP + BH - 101, '在高速 Hub 后面，经 TT · 8 字节', 11.5, MUTED)
    t(hx, TOP + BH - 84, 'bInterval 10 ms', 11.5, MUTED)
    t(C['hc'][0] + C['hc'][1] / 2, TOP + BH - 190, 'USB 总线', 11, MUTED, 'middle')
    # arrows + token
    o.append(f'<g id="arrows">{b0["arrows"]}</g>')
    x0, y0, st, _ = b0['tok']
    bg, fg = SC[st]
    o.append(f'<g id="tok" class="tk" transform="translate({x0},{y0})">'
             f'<rect id="tok_bg" width="{TOKW}" height="{TOKH}" rx="8" fill="{bg}" stroke="{fg}" stroke-width="2"/>'
             f'<text id="tok_n" x="9" y="18" font-size="11.5" font-weight="bold" fill="{INK}">{esc(I["tok"])}</text>'
             f'<text id="tok_st" x="9" y="36" font-size="11" fill="{fg}" font-family="{MONO}">{st}</text></g>')
    # legend + chain
    ly = TOP + BH + 22
    bh_ = 28 + NCHAIN * 20
    r(40, ly, 860, bh_, '#fff', '#d0d7de')
    t(52, ly + 18, '本拍的箭头', 12.5, INK, weight='bold')
    for i in range(NLEG):
        s, c = (b0['leg'][i] if i < len(b0['leg']) else ['', INK])
        t(52, ly + 38 + i * 20, s, 12, c, id=f'leg{i}')
    r(920, ly, 540, bh_, '#fff', '#d0d7de')
    t(932, ly + 18, '调用链', 12.5, INK, weight='bold')
    for i in range(NCHAIN):
        s = b0['chain'][i] if i < len(b0['chain']) else ''
        t(932, ly + 38 + i * 20, s, 11.5, INK, mono=True, id=f'chain{i}')
    return ly + bh_


def draw_table(y, beats):
    t(40, y + 26, '十一步并排（不开 JavaScript 也能看）：同一个 URB 在四种主控上分别发生了什么', 16, INK, weight='bold')
    t(40, y + 46, 'dwc2 这一列的“启动 / 轮询 / 写回 / 收结果”全是 CPU 在写读通道寄存器，内存里只有 CPU 自己的软件队列；'
      '另外三种主控的队列在内存里，主控自己 DMA 读写', 12, MUTED)
    y += 60
    cx = [40, 140, 470, 800, 1130, 1460]
    for j, hd in enumerate(['步骤'] + [HCNAME[h] for h in HCS]):
        t(cx[j] + 10, y + 18, hd, 13, INK if j == 0 else (PUR if j == 1 else GREEN), weight='bold')
    o.append(f'<line x1="40" y1="{y + 26}" x2="1460" y2="{y + 26}" stroke="{MUTED}"/>')
    rh = 42
    by = {h: [b for b in beats if b['h'] == h] for h in HCS}
    for i, n in enumerate(STEPN):
        yy = y + 28 + i * rh
        if i % 2 == 0:
            o.append(f'<rect x="40" y="{yy}" width="1420" height="{rh}" fill="{GRAY_BG}"/>')
        t(cx[0] + 10, yy + 25, f'{i} {n}', 12.5, INK, weight='bold')
        hot = i in (3, 4, 6, 7, 10)
        for j, h in enumerate(HCS):
            l1, l2 = by[h][i]['tab']
            t(cx[j + 1] + 10, yy + 17, l1, 12, RED if hot else INK)
            t(cx[j + 1] + 10, yy + 35, l2, 11.5, MUTED)
            if tw(l1, 12) > 318 or tw(l2, 11.5) > 318:
                print('WARN table', h, i, l1, l2)
    y += 28 + len(STEPN) * rh + 10
    t(40, y + 10, '红字是差别最大的几步：怎么启动（dwc2 每次写满通道 / OHCI 不写 / EHCI 第一次写 PSE / xHCI 每次敲门铃）、'
      '完成怎么回来（寄存器 / Done 队列 / 原地清 Active / 事件环）、怎么取消（halt 通道 / sKip+SF / 摘 QH / Stop Endpoint）。',
      12, MUTED)
    return y + 24


JS = r'''
(function(){
var D=window.HCDURB, k=0, timer=null, HL=window.HCDHL, HS=window.HCS, I=window.HCI;
function $(i){return document.getElementById(i);}
function txt(i,v){var e=$(i); if(e) e.textContent=v||'';}
var SC={SUBMITTED:['#ffebe9','#cf222e'],IDLE:['#ddf4ff','#0969da'],KILLED:['#f6f8fa','#6e7781']};
function show(n){ if(n<0||n>=D.length) return; k=n; var b=D[k], c=I[b.h];
  HS.forEach(function(h){ ['mem_','hcx_'].forEach(function(p){ var g=$(p+h); if(h===b.h) g.removeAttribute('display'); else g.setAttribute('display','none'); });
    $('hc_'+h+'_r').setAttribute('fill',h===b.h?'#8a5a12':'#fff'); $('hc_'+h+'_t').setAttribute('fill',h===b.h?'#fff':'#8a5a12'); });
  var tk=$('tok'); tk.setAttribute('transform','translate('+b.tok[0]+','+b.tok[1]+')');
  var s=SC[b.tok[2]]; $('tok_bg').setAttribute('fill',s[0]); $('tok_bg').setAttribute('stroke',s[1]);
  $('tok_st').setAttribute('fill',s[1]); txt('tok_st', b.tok[3]==='cb'?'IDLE · completing':b.tok[2]); txt('tok_n',c.tok);
  HL.forEach(function(h){var e=$(h); if(!e) return; var on=b.hl.indexOf(h)>=0;
    e.setAttribute('stroke',on?'#ff8c00':e.getAttribute('data-s')); e.setAttribute('stroke-width',on?3.2:(e.getAttribute('data-w')||1.3));});
  var g=$('arrows'); while(g.firstChild) g.removeChild(g.firstChild);
  var doc=new DOMParser().parseFromString('<svg xmlns="http://www.w3.org/2000/svg">'+b.arrows+'</svg>','image/svg+xml');
  var ch=doc.documentElement.childNodes; for(var i=0;i<ch.length;i++) g.appendChild(document.importNode(ch[i],true));
  txt('cap','步骤 '+b.s+'：'+b.title); txt('sub',b.sub); txt('fn0',b.fn[0]); txt('fn1',b.fn[1]);
  txt('hcdname',c.hcd); txt('hcn',c.name+' 主控'); for(var i=0;i<3;i++) txt('hcl'+i,c.line[i]);
  txt('drvt0',c.drv[0]); txt('drvt1',c.drv[1]); txt('cbt0',c.cb[0]); txt('cbt1',c.cb[1]); txt('hp0',c.hp[0]); txt('hp1',c.hp[1]);
  for(var i=0;i<6;i++){ txt('cj'+i,c.cj[i]); $('cj'+i).setAttribute('fill',(i===0||c.cj[i].charAt(0)==='·')?'#24292f':'#57606a'); }
  for(var i=0;i<%NL%;i++){ var l=b.leg[i]; txt('leg'+i,l?l[0]:''); if(l) $('leg'+i).setAttribute('fill',l[1]); }
  for(var i=0;i<%NC%;i++) txt('chain'+i,b.chain[i]);
  for(var s2=0;s2<%NS%;s2++){ $('chip'+s2+'_r').setAttribute('fill',s2===b.s?'#8a5a12':'#fff'); $('chip'+s2+'_t').setAttribute('fill',s2===b.s?'#fff':'#8a5a12'); }
  txt('beatno','第 '+(k+1)+' / '+D.length+' 拍');
}
function first(h,s){ for(var i=0;i<D.length;i++) if(D[i].h===h&&(s===undefined||D[i].s===s)) return i; return 0; }
function stop(){ if(timer){clearInterval(timer); timer=null; txt('b_auto_t','▶▶ 自动');} }
$('b_restart').addEventListener('click',function(){stop();show(first(D[k].h));});
$('b_prev').addEventListener('click',function(){stop();show(k-1);});
$('b_next').addEventListener('click',function(){stop();show(k+1);});
$('b_auto').addEventListener('click',function(){ if(timer){stop();return;} txt('b_auto_t','■ 停');
  timer=setInterval(function(){ if(k>=D.length-1){stop();return;} show(k+1); },3000); });
HS.forEach(function(h){ $('hc_'+h).addEventListener('click',function(){stop();show(first(h));}); });
for(var s=0;s<%NS%;s++)(function(s){ $('chip'+s).addEventListener('click',function(){stop();show(first(D[k].h,s));}); })(s);
document.addEventListener('keydown',function(e){ if(e.key==='ArrowRight'){stop();show(k+1);} if(e.key==='ArrowLeft'){stop();show(k-1);} });
show(0);
})();
'''


def apply_hl(names):
    for i, line in enumerate(o):
        for n in names:
            if line.startswith(f'<rect id="{n}" '):
                o[i] = re.sub(r' stroke="([^"]*)" stroke-width="[^"]*"', f' stroke="{HL}" stroke-width="3.2"', line, count=1)


def main():
    o.clear()
    for h in HCS:                    # first pass: register every element's rectangle
        draw_mem(h)
    o.clear()
    beats = build_beats()
    bottom = draw_board(beats[0])
    H = int(draw_table(bottom + 14, beats) + 10)
    hl = ['drv', 'cb', 'core', 'hcd', 'hc', 'dev'] + [f'{h}_{k}' for h in HCS for k in ELEM[h]]
    apply_hl(beats[0]['hl'])
    cols = {INK, MUTED, GREEN, BLUE, YEL, RED, PUR, ORA, GRAY}
    defs = ''.join(f'<marker id="m{c[1:]}" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" '
                   f'orient="auto-start-reverse"><path d="M0,0 L10,5 L0,10 z" fill="{c}"/></marker>' for c in cols)
    style = ('<style>.tk{transition:transform .75s ease;}.btn:hover rect{stroke:#ff8c00;}'
             '.flow{stroke-dasharray:7 5;animation:flow 1s linear infinite;}@keyframes flow{to{stroke-dashoffset:-24;}}</style>')
    data = {'HCDURB': beats, 'HCDHL': hl, 'HCS': HCS, 'HCI': HCI}
    js = JS.replace('%NL%', str(NLEG)).replace('%NC%', str(NCHAIN)).replace('%NS%', str(len(STEPN)))
    script = ('<script type="text/javascript"><![CDATA[\n' + ''.join(
        f'window.{k}=' + json.dumps(v, ensure_ascii=False, separators=(',', ':')).replace(']]>', ']]\\u003e') + ';\n'
        for k, v in data.items()) + js + ']]></script>')
    svg = (f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" viewBox="0 0 {W} {H}" '
           f'font-family="{FONT}">\n<defs>{defs}</defs>{style}\n<rect width="{W}" height="{H}" fill="#ffffff"/>\n'
           + '\n'.join(o) + '\n' + script + '\n</svg>\n')
    open(OUT, 'w', encoding='utf-8').write(svg)
    print(OUT, W, H, len(beats), 'beats')
    if os.environ.get('HCDURB_BAKE'):         # debug: one static SVG per beat (no script)
        d = os.environ['HCDURB_BAKE']
        for k, b in enumerate(beats):
            o.clear()
            bottom = draw_board(b)
            hh = int(bottom + 10)
            apply_hl(b['hl'])
            one = (f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{hh}" viewBox="0 0 {W} {hh}" '
                   f'font-family="{FONT}">\n<defs>{defs}</defs>\n<rect width="{W}" height="{hh}" fill="#ffffff"/>\n'
                   + '\n'.join(o) + '\n</svg>\n')
            open(os.path.join(d, f'beat{k:02d}.svg'), 'w', encoding='utf-8').write(one)


if __name__ == '__main__':
    main()
