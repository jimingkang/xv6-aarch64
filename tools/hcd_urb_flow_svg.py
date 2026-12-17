#!/usr/bin/env python3
"""A keyboard's interrupt-IN URB on OHCI, EHCI and xHCI, told like usbkbd-hotplug-urb-token.svg:
the URB is a token that one owner holds at a time, and each beat draws numbered arrows for who
touches what -- class driver, USB core, the HCD (CPU), the HCD's memory descriptors, the
controller's registers, the controller itself and the keyboard.

  board   columns: usbkbd / usb.c+hcd.c / HCD driver / memory descriptors + registers / controller
          and keyboard.  The memory column shows each controller's own structures:
            OHCI  HCCA int_table · ED · TD (+ dummy) · Done queue · buffer
            EHCI  periodic frame list · QH (S/C-mask, overlay) · qTD (+ dummy) · buffer
            xHCI  Device/EP Context · Transfer Ring (TRB) · Event Ring · Command Ring · buffer
  steps   per controller: allocate · submit · enqueue (urb->hcpriv) · kick · NAK polling (no CPU) ·
          data · write-back · HCD finds the completion · giveback + complete · resubmit · kill.
          Player (OHCI / EHCI / xHCI, restart / back / next / auto) is JavaScript in the SVG.
  table   the same eleven steps side by side, for viewers without JavaScript.

Function names follow Linux (drivers/usb/host/ohci-q.c, ehci-q.c, ehci-sched.c, xhci-ring.c,
drivers/usb/core/hcd.c, drivers/hid/usbhid/usbkbd.c); register and field names follow the OHCI
1.0a, EHCI 1.0 and xHCI 1.2 specifications.  The keyboard is full-speed behind a high-speed hub,
bInterval 10 ms, 8-byte reports, as on the rpi3 board in usbkbd-hotplug-urb-token.svg.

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
    i = f' id="{id}" data-s="{stroke}"' if id else ''
    o.append(f'<rect{i} x="{x:.1f}" y="{y:.1f}" width="{w:.1f}" height="{h:.1f}" rx="{rx}" fill="{fill}" '
             f'stroke="{stroke}" stroke-width="{sw}"{d}/>')


# ---------------------------------------------------------------------------------------------
# geometry
TOP = 236                     # board top
BH = 440                      # board height
C = {'drv': (40, 160), 'core': (220, 150), 'hcd': (390, 200), 'mem': (640, 510), 'hc': (1200, 260)}
LANE = {('drv', 'core'): 210, ('core', 'hcd'): 380, ('hcd', 'mem'): 615, ('mem', 'hc'): 1175}
ORDER = ['drv', 'core', 'hcd', 'mem', 'hc']
PLACE = {'drv': (52, TOP + 66), 'core': (227, TOP + 176), 'hcd': (422, TOP + 330), 'cb': (52, TOP + 330)}
TOKW, TOKH = 136, 46

MEM = {
    'ohci': [
        ('HCCA', 'hcca', ['HcHCCA 指向的 256 字节；int_table[32]：第 n ms 用第 n%32 项',
                          'interval 10 ms → 取 8 ms：ED 挂在 int_table[b]、[b+8]、[b+16]、[b+24]']),
        ('ED', 'ed', ['端点描述符：hwINFO（FA 键盘地址 · EN=1 · MPS=8 · K=sKip）',
                      'hwHeadP（C=翻转进位 · H=停）· hwTailP · hwNextED']),
        ('TD', 'td', ['hwINFO（CC · DP=IN · T 翻转）· hwCBP → 缓冲 · hwBE',
                      '后面总挂一个哑 TD（TailP 指它）：HeadP == TailP 主控就跳过']),
        ('Done 队列', 'done', ['做完的 TD 由主控倒序串起，帧尾写进 HCCA.DoneHead',
                              'HCD 读 DoneHead 后自己反转成提交顺序']),
        ('数据缓冲', 'buf', ['urb->transfer_buffer：8 字节报告，TD.hwCBP 指向它', '']),
    ],
    'ehci': [
        ('帧表', 'fl', ['PERIODICLISTBASE 指向，1024 项，每 1 ms 一项（一项管 8 个微帧）',
                       '周期取 8 帧：中断 QH 挂在每第 8 项上']),
        ('QH', 'qh', ['S/C-mask（SSPLIT / CSPLIT 的微帧）· Hub 地址 / 口',
                      'overlay：当前 qTD 的副本（token、DT 位、缓冲指针）']),
        ('qTD', 'qtd', ['token（Active · IOC · 剩余字节 · DT）· 缓冲指针[5]',
                        '后面总挂一个哑 qTD：遇到 Active=0 的哑 qTD 主控就停']),
        ('（没有 Done 队列）', 'nodone', ['完成只是把 qTD token 的 Active 清 0、写剩余字节',
                                       'HCD 要自己扫 QH 上的 qTD 才知道哪个做完了']),
        ('数据缓冲', 'buf', ['urb->transfer_buffer：8 字节报告，qTD 缓冲指针指向它', '']),
    ],
    'xhci': [
        ('Device Context', 'ctx', ['DCBAA[slot] → Slot Context（TT 的 Hub 槽号 / 口）',
                                   'EP Context（DCI 3 = EP1 IN）：Interval · TR Dequeue 指针 · DCS']),
        ('Transfer Ring', 'tr', ['EP1 IN 的 TRB 环：Normal TRB（缓冲 · 长度 · IOC · C 位）',
                                 '环尾 Link TRB 绕回开头；cycle 位翻转区分新旧']),
        ('Event Ring', 'er', ['主控写、HCD 读：Transfer Event（TRB 指针 · 完成码 · 剩余长度）',
                              'Command Completion Event 也写在这里']),
        ('Command Ring', 'cr', ['HCD 写命令：Stop Endpoint、Set TR Dequeue Pointer…',
                                '敲 Doorbell[0] 让主控去读']),
        ('数据缓冲', 'buf', ['urb->transfer_buffer：8 字节报告，Normal TRB 指向它', '']),
    ],
}
REGS = {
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
HCNAME = {'ohci': 'OHCI', 'ehci': 'EHCI', 'xhci': 'xHCI'}
HCDNAME = {'ohci': 'ohci-hcd（ohci-q.c）', 'ehci': 'ehci-hcd（ehci-q.c / -sched.c）', 'xhci': 'xhci-hcd（xhci-ring.c）'}
HCLINE = {'ohci': ['USB 1.1 主控（全/低速）', '每 1 ms 帧自己扫一遍表'],
          'ehci': ['USB 2.0 高速主控', '每 125 µs 微帧扫帧表'],
          'xhci': ['USB 3.x 主控（兼管 2.0）', '按 EP Context 间隔自己调度']}
MEMROW_H, REGROW_H = 52, 25


def mem_rows(h):
    """name -> (x, y, w, h) of each memory row and register row of controller h"""
    x, w = C['mem']
    rows = {}
    y = TOP + 34
    for name, key, _ in MEM[h]:
        rows[key] = (x + 8, y, w - 16, MEMROW_H - 6)
        y += MEMROW_H
    y += 18
    for name, key, _ in REGS[h]:
        rows['r_' + key] = (x + 8, y, w - 16, REGROW_H - 3)
        y += REGROW_H
    return rows


ANCH = {
    'drv': (C['drv'][0], TOP + 40, C['drv'][1], 110),
    'cb': (C['drv'][0], TOP + 300, C['drv'][1], 110),
    'core': (C['core'][0], TOP + 150, C['core'][1], 110),
    'hcd': (C['hcd'][0], TOP + 30, C['hcd'][1], BH - 40),
    'hc': (C['hc'][0], TOP + 30, C['hc'][1], 190),
    'dev': (C['hc'][0], TOP + 330, C['hc'][1], 90),
}
COLOF = {'drv': 'drv', 'cb': 'drv', 'core': 'core', 'hcd': 'hcd', 'hc': 'hc', 'dev': 'hc'}


def anchor(h, name):
    if name in ANCH:
        return ANCH[name], COLOF[name]
    return mem_rows(h)[name], 'mem'


def arrow_svg(h, items):
    """items: (from, to, colour); returns the svg for the numbered arrows of one beat"""
    out = []
    lane_use = {}
    tgt_use = {}
    for k, (a, b, col) in enumerate(items):
        (ax, ay, aw, ah), ca = anchor(h, a)
        (bx, by, bw, bh), cb_ = anchor(h, b)
        num = '①②③④⑤⑥'[k]
        if ca == cb_ == 'hc':                       # controller <-> keyboard, vertical
            down = ay < by
            x = ax + (aw * 0.36 if down else aw * 0.64)
            y1, y2 = (ay + ah, by) if down else (ay, by + bh)
            pts = [(x, y1), (x, y2 - (4 if down else -4))]
            mx, my = x, (y1 + y2) / 2
        else:
            ia, ib = ORDER.index(ca), ORDER.index(cb_)
            if ia < ib:
                sx, tx, lane = ax + aw, bx, LANE[(ORDER[ib - 1], ORDER[ib])]
            else:
                sx, tx, lane = ax, bx + bw, LANE[(ORDER[ib], ORDER[ib + 1])]
            n = lane_use.get(lane, 0)
            lane_use[lane] = n + 1
            lane += (n - 0.5) * 10 if lane in (210, 380) else (n - 1) * 11
            if b in ('hcd', 'hc') and ca == 'mem':      # tall target: arrive level with the source row
                ty = min(max(ay + ah / 2, by + 10), by + bh - 10)
            else:
                ty = by + bh / 2 + 20 * tgt_use.get(b, 0) - (10 if b in [x for x, *_ in items[k + 1:]] else 0)
                tgt_use[b] = tgt_use.get(b, 0) + 1
            sy = min(max(ty, ay + 10), ay + ah - 10)
            if ca in ('drv', 'core') and ca != 'hcd':
                sy = ay + ah / 2
            end = tx - 3 if ia < ib else tx + 3
            pts = [(sx, sy), (lane, sy), (lane, ty), (end, ty)]
            mx, my = (lane, (sy + ty) / 2) if abs(sy - ty) > 26 else ((lane + end) / 2, ty)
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
        (0, '分配：probe 里建好 URB（主人：类驱动）', '三种主控这一步都一样：URB 只是内存里的请求单，还没交给任何人',
         ('drv', 'IDLE'), ['drv'], [],
         ['usb_kbd_probe()', '  → usb_alloc_urb(0, GFP_KERNEL)', '  → usb_fill_int_urb(kbd->irq, dev, pipe, kbd->new, 8,',
          '                     usb_kbd_irq, kbd, ep->bInterval = 10)'],
         ['（还没调到 HCD）', ''], ['类驱动填好 URB，状态 IDLE', '三种主控相同']),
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
         ['usb_hcd_giveback_urb()', ''], ['giveback → usb_kbd_irq', '三种主控相同']),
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


ALL = {'ohci': steps_ohci(), 'ehci': steps_ehci(), 'xhci': steps_xhci()}
NCHAIN, NLEG = 6, 6


def build_beats():
    beats = []
    for h in ('ohci', 'ehci', 'xhci'):
        for (s, title, sub, (place, state), hl, arrows, chain, fn, tab) in ALL[h]:
            x, y = PLACE[place]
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
    return beats


# ---------------------------------------------------------------------------------------------
SC = {'SUBMITTED': (RED_BG, RED), 'IDLE': (BLUE_BG, BLUE), 'KILLED': (GRAY_BG, GRAY)}


def draw_board(b0):
    t(W / 2, 32, 'OHCI / EHCI / xHCI 上一个键盘中断 URB 的流转：谁持有 URB、谁读写描述符、谁敲寄存器', 19, INK,
      'middle', 'bold')
    t(W / 2, 56, '参照 usbkbd-hotplug-urb-token.svg 的画法（那张是本项目的 dwc2）；函数名按 Linux 的 ohci-q.c / ehci-q.c / '
      'ehci-sched.c / xhci-ring.c，字段名按三份规范', 12.5, MUTED, 'middle')
    t(W / 2, 76, '在浏览器里打开这个 SVG 可以逐拍播放：选主控、上一拍 / 下一拍 / 自动；每拍的箭头按顺序编号，'
      '下方列出每个箭头做了什么和调用链', 12, MUTED, 'middle')
    # controls
    cy = 96
    x = 40
    for hid in ('ohci', 'ehci', 'xhci'):
        on = hid == b0['h']
        o.append(f'<g id="hc_{hid}" class="btn" style="cursor:pointer"><rect id="hc_{hid}_r" x="{x}" y="{cy}" '
                 f'width="76" height="30" rx="6" fill="{BRN if on else "#fff"}" stroke="{BRN}" stroke-width="1.4"/>'
                 f'<text id="hc_{hid}_t" x="{x + 38}" y="{cy + 20}" font-size="14" font-weight="bold" '
                 f'fill="{"#fff" if on else BRN}" text-anchor="middle">{HCNAME[hid]}</text></g>')
        x += 86
    x += 16
    for bid, s in [('b_restart', '⟲ 重来'), ('b_prev', '◀ 上一拍'), ('b_next', '下一拍 ▶'), ('b_auto', '▶▶ 自动')]:
        wd = tw(s, 13) + 26
        o.append(f'<g id="{bid}" class="btn" style="cursor:pointer"><rect x="{x}" y="{cy}" width="{wd:.0f}" height="30" '
                 f'rx="15" fill="#fff" stroke="{MUTED}" stroke-width="1.3"/><text id="{bid}_t" x="{x + wd / 2:.0f}" '
                 f'y="{cy + 20}" font-size="13" fill="{INK}" text-anchor="middle">{esc(s)}</text></g>')
        x += wd + 10
    x += 16
    for si, n in enumerate(STEPN):
        wd = tw(n, 12) + 30
        on = si == b0['s']
        o.append(f'<g id="chip{si}" class="btn" style="cursor:pointer"><rect id="chip{si}_r" x="{x:.0f}" y="{cy}" '
                 f'width="{wd:.0f}" height="30" rx="6" fill="{BRN if on else "#fff"}" stroke="{BRN}" stroke-width="1.2"/>'
                 f'<text id="chip{si}_t" x="{x + wd / 2:.0f}" y="{cy + 20}" font-size="12" '
                 f'fill="{"#fff" if on else BRN}" text-anchor="middle">{si} {esc(n)}</text></g>')
        x += wd + 5
    if x > W - 30:
        print('WARN controls too wide', x)
    t(40, 152, f"步骤 {b0['s']}：{b0['title']}", 16, INK, weight='bold', id='cap')
    t(40, 174, b0['sub'], 12.5, MUTED, id='sub')
    t(W - 40, 152, '', 12, MUTED, 'end', id='beatno')
    # board frame
    r(30, TOP - 34, W - 60, BH + 44, '#fcfcfd', '#d0d7de', rx=10)
    heads = {'drv': ('类驱动 usbkbd', 'URB 的主人（IDLE）'), 'core': ('USB 核心', 'usb.c / hcd.c'),
             'hcd': ('HCD 驱动（CPU）', ''), 'mem': ('内存描述符 + 寄存器', '主控用 DMA 读写上半部'),
             'hc': ('主控 + 键盘', '')}
    for k, (x0, w0) in C.items():
        t(x0 + w0 / 2, TOP - 14, heads[k][0], 13.5, INK, 'middle', 'bold')
        if heads[k][1]:
            t(x0 + w0 / 2, TOP + 2, heads[k][1], 11, MUTED, 'middle')
    t(C['hcd'][0] + C['hcd'][1] / 2, TOP + 2, HCDNAME[b0['h']], 11, MUTED, 'middle', id='hcdname')
    # driver / core / hcd columns
    r(*ANCH['drv'], BLUE_BG, BLUE, id='drv')
    t(48, TOP + 58, 'usb_kbd_probe / open', 11.5, BLUE, mono=True)
    r(*ANCH['cb'], PUR_BG, PUR, id='cb')
    t(48, TOP + 318, 'usb_kbd_irq（回调）', 11.5, PUR)
    r(*ANCH['core'], BLUE_BG, BLUE, id='core')
    t(228, TOP + 168, 'usb_submit_urb', 11, BLUE, mono=True)
    t(228, TOP + 246, 'usb_hcd_giveback_urb', 11, BLUE, mono=True)
    r(*ANCH['hcd'], PUR_BG, PUR, id='hcd')
    t(400, TOP + 52, '当前在跑：', 11.5, MUTED)
    t(400, TOP + 72, b0['fn'][0], 11.5, PUR, mono=True, weight='bold', id='fn0')
    t(400, TOP + 90, b0['fn'][1], 11, PUR, mono=True, id='fn1')
    t(400, TOP + 312, 'SUBMITTED 时 URB 在这里', 11, MUTED)
    t(400, TOP + 392, 'urb->hcpriv 指向本 HCD 的描述符', 11, MUTED)
    # memory column: one group per controller
    x, w = C['mem']
    r(x, TOP + 24, w, BH - 28, '#fff', '#d0d7de', rx=8)
    for h in ('ohci', 'ehci', 'xhci'):
        disp = '' if h == b0['h'] else ' display="none"'
        o.append(f'<g id="mem_{h}"{disp}>')
        rows = mem_rows(h)
        for name, key, lines in MEM[h]:
            rx_, ry, rw, rh = rows[key]
            fill, st = (GREEN_BG, GREEN) if key == 'buf' else ((GRAY_BG, GRAY) if key == 'nodone' else (BLUE_BG, BLUE))
            r(rx_, ry, rw, rh, fill, st, rx=4, dash=key == 'nodone', id=f'{h}_{key}')
            t(rx_ + 8, ry + 17, name, 12, st, weight='bold')
            off = max(100, tw(name, 12) + 18)
            for j, s in enumerate(lines):
                if s:
                    t(rx_ + off if j == 0 else rx_ + 8, ry + 17 + j * 18, s, 11, INK)
                if tw(s, 11) + (off if j == 0 else 8) > rw - 4 and b0 is not None and h == b0['h']:
                    print('WARN mem', h, key, s)
        ry0 = rows['r_' + REGS[h][0][1]][1]
        t(x + 10, ry0 - 6, '寄存器（MMIO）', 11.5, ORA, weight='bold')
        for name, key, desc in REGS[h]:
            rx_, ry, rw, rh = rows['r_' + key]
            r(rx_, ry, rw, rh, ORA_BG, ORA, rx=3, sw=1.1, id=f'{h}_r_{key}')
            t(rx_ + 8, ry + 15, name, 11, ORA, mono=True, weight='bold')
            t(rx_ + 150, ry + 15, desc, 11, INK)
        o.append('</g>')
    # controller + keyboard
    r(*ANCH['hc'], GREEN_BG, GREEN, id='hc')
    hx = C['hc'][0] + 12
    t(hx, TOP + 52, HCNAME[b0['h']] + ' 主控', 13, GREEN, weight='bold', id='hcn')
    t(hx, TOP + 72, HCLINE[b0['h']][0], 11.5, INK, id='hcl0')
    t(hx, TOP + 90, HCLINE[b0['h']][1], 11.5, INK, id='hcl1')
    t(hx, TOP + 112, '自己用 DMA 读描述符、写回结果', 11.5, MUTED)
    r(*ANCH['dev'], GRAY_BG, MUTED, id='dev')
    t(hx, TOP + 350, '键盘 EP1 IN（全速）', 12.5, INK, weight='bold')
    t(hx, TOP + 369, '经高速 Hub 的 TT · 8 字节', 11.5, MUTED)
    t(hx, TOP + 386, 'bInterval 10 ms', 11.5, MUTED)
    t(C['hc'][0] + C['hc'][1] / 2, TOP + 268, 'USB 总线', 11, MUTED, 'middle')
    # arrows + token
    o.append(f'<g id="arrows">{b0["arrows"]}</g>')
    x0, y0, st, _ = b0['tok']
    bg, fg = SC[st]
    o.append(f'<g id="tok" class="tk" transform="translate({x0},{y0})">'
             f'<rect id="tok_bg" width="{TOKW}" height="{TOKH}" rx="8" fill="{bg}" stroke="{fg}" stroke-width="2"/>'
             f'<text x="10" y="18" font-size="12" font-weight="bold" fill="{INK}">URB kbd-&gt;irq</text>'
             f'<text id="tok_st" x="10" y="36" font-size="11.5" fill="{fg}" font-family="{MONO}">{st}</text></g>')
    # legend + chain
    ly = TOP + BH + 22
    r(40, ly, 860, 22 + NLEG * 20, '#fff', '#d0d7de')
    t(52, ly + 18, '本拍的箭头', 12.5, INK, weight='bold')
    for i in range(NLEG):
        s, c = (b0['leg'][i] if i < len(b0['leg']) else ['', INK])
        t(52, ly + 38 + i * 20, s, 12, c, id=f'leg{i}')
    r(920, ly, 540, 22 + NLEG * 20, '#fff', '#d0d7de')
    t(932, ly + 18, '调用链', 12.5, INK, weight='bold')
    for i in range(NCHAIN):
        s = b0['chain'][i] if i < len(b0['chain']) else ''
        t(932, ly + 38 + i * 20, s, 11.5, INK, mono=True, id=f'chain{i}')
    return ly + 22 + NLEG * 20


def draw_table(y, beats):
    t(40, y + 26, '十一步并排（不开 JavaScript 也能看）：同一个 URB 在三种主控上分别发生了什么', 16, INK, weight='bold')
    t(40, y + 46, '对照本项目的 dwc2：登记是软件数组 interrupt_rx[]，“启动 / 轮询 / NAK”都要 CPU 写通道寄存器'
      '（见 usbkbd-hotplug-urb-token.svg、hcd-queue-compare.svg）', 12, MUTED)
    y += 60
    cx = [40, 200, 620, 1040, 1460]
    for j, hd in enumerate(['步骤', 'OHCI', 'EHCI', 'xHCI']):
        t(cx[j] + 10, y + 18, hd, 13, INK if j == 0 else GREEN, weight='bold')
    o.append(f'<line x1="40" y1="{y + 26}" x2="1460" y2="{y + 26}" stroke="{MUTED}"/>')
    rh = 42
    by = {h: [b for b in beats if b['h'] == h] for h in ('ohci', 'ehci', 'xhci')}
    for i, n in enumerate(STEPN):
        yy = y + 28 + i * rh
        if i % 2 == 0:
            o.append(f'<rect x="40" y="{yy}" width="1420" height="{rh}" fill="{GRAY_BG}"/>')
        t(cx[0] + 10, yy + 25, f'{i} {n}', 12.5, INK, weight='bold')
        hot = i in (3, 4, 6, 7, 10)
        for j, h in enumerate(('ohci', 'ehci', 'xhci')):
            l1, l2 = by[h][i]['tab']
            t(cx[j + 1] + 10, yy + 17, l1, 12, RED if hot else INK)
            t(cx[j + 1] + 10, yy + 35, l2, 11.5, MUTED)
    y += 28 + len(STEPN) * rh + 10
    t(40, y + 10, '红字是三种主控差别最大的几步：怎么启动（不写 / 第一次写 PSE / 每次敲门铃）、完成怎么回来'
      '（Done 队列 / 原地清 Active 再扫 / 事件环）、怎么安全地取消（sKip+SF / 摘 QH 等一帧 / Stop Endpoint 命令）。', 12, MUTED)
    return y + 24


JS = r'''
(function(){
var D=window.HCDURB, k=0, timer=null, HL=window.HCDHL;
function $(i){return document.getElementById(i);}
function txt(i,v){var e=$(i); if(e) e.textContent=v||'';}
var SC={SUBMITTED:['#ffebe9','#cf222e'],IDLE:['#ddf4ff','#0969da'],KILLED:['#f6f8fa','#6e7781']};
function show(n){ if(n<0||n>=D.length) return; k=n; var b=D[k];
  ['ohci','ehci','xhci'].forEach(function(h){ var g=$('mem_'+h); if(h===b.h) g.removeAttribute('display'); else g.setAttribute('display','none');
    $('hc_'+h+'_r').setAttribute('fill',h===b.h?'#8a5a12':'#fff'); $('hc_'+h+'_t').setAttribute('fill',h===b.h?'#fff':'#8a5a12'); });
  var tk=$('tok'); tk.setAttribute('transform','translate('+b.tok[0]+','+b.tok[1]+')');
  var c=SC[b.tok[2]]; $('tok_bg').setAttribute('fill',c[0]); $('tok_bg').setAttribute('stroke',c[1]);
  $('tok_st').setAttribute('fill',c[1]); txt('tok_st', b.tok[3]==='cb'?'IDLE · completing':b.tok[2]);
  HL.forEach(function(h){var e=$(h); if(!e) return; var on=b.hl.indexOf(h)>=0;
    e.setAttribute('stroke',on?'#ff8c00':e.getAttribute('data-s')); e.setAttribute('stroke-width',on?3.2:1.3);});
  var g=$('arrows'); while(g.firstChild) g.removeChild(g.firstChild);
  var doc=new DOMParser().parseFromString('<svg xmlns="http://www.w3.org/2000/svg">'+b.arrows+'</svg>','image/svg+xml');
  var ch=doc.documentElement.childNodes; for(var i=0;i<ch.length;i++) g.appendChild(document.importNode(ch[i],true));
  txt('cap','步骤 '+b.s+'：'+b.title); txt('sub',b.sub); txt('fn0',b.fn[0]); txt('fn1',b.fn[1]);
  txt('hcdname',window.HCDN[b.h]); txt('hcn',window.HCN[b.h]+' 主控'); txt('hcl0',window.HCL[b.h][0]); txt('hcl1',window.HCL[b.h][1]);
  for(var i=0;i<%NL%;i++){ var l=b.leg[i]; txt('leg'+i,l?l[0]:''); if(l) $('leg'+i).setAttribute('fill',l[1]); }
  for(var i=0;i<%NC%;i++) txt('chain'+i,b.chain[i]);
  for(var s=0;s<%NS%;s++){ $('chip'+s+'_r').setAttribute('fill',s===b.s?'#8a5a12':'#fff'); $('chip'+s+'_t').setAttribute('fill',s===b.s?'#fff':'#8a5a12'); }
  txt('beatno','第 '+(k+1)+' / '+D.length+' 拍');
}
function first(h,s){ for(var i=0;i<D.length;i++) if(D[i].h===h&&(s===undefined||D[i].s===s)) return i; return 0; }
function stop(){ if(timer){clearInterval(timer); timer=null; txt('b_auto_t','▶▶ 自动');} }
$('b_restart').addEventListener('click',function(){stop();show(first(D[k].h));});
$('b_prev').addEventListener('click',function(){stop();show(k-1);});
$('b_next').addEventListener('click',function(){stop();show(k+1);});
$('b_auto').addEventListener('click',function(){ if(timer){stop();return;} txt('b_auto_t','■ 停');
  timer=setInterval(function(){ if(k>=D.length-1){stop();return;} show(k+1); },2800); });
['ohci','ehci','xhci'].forEach(function(h){ $('hc_'+h).addEventListener('click',function(){stop();show(first(h));}); });
for(var s=0;s<%NS%;s++)(function(s){ $('chip'+s).addEventListener('click',function(){stop();show(first(D[k].h,s));}); })(s);
document.addEventListener('keydown',function(e){ if(e.key==='ArrowRight'){stop();show(k+1);} if(e.key==='ArrowLeft'){stop();show(k-1);} });
show(0);
})();
'''


def apply_hl(names):
    for i, line in enumerate(o):
        for n in names:
            if line.startswith(f'<rect id="{n}" '):
                o[i] = re.sub(r' stroke="[^"]*" stroke-width="[^"]*"', f' stroke="{HL}" stroke-width="3.2"', line, count=1)


def main():
    o.clear()
    beats = build_beats()
    bottom = draw_board(beats[0])
    H = int(draw_table(bottom + 14, beats) + 10)
    hl = ['drv', 'cb', 'core', 'hcd', 'hc', 'dev'] + [f'{h}_{k}' for h in MEM for _, k, _ in MEM[h]] + \
         [f'{h}_r_{k}' for h in REGS for _, k, _ in REGS[h]]
    apply_hl(beats[0]['hl'])
    cols = {INK, MUTED, GREEN, BLUE, YEL, RED, PUR, ORA, GRAY}
    defs = ''.join(f'<marker id="m{c[1:]}" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" '
                   f'orient="auto-start-reverse"><path d="M0,0 L10,5 L0,10 z" fill="{c}"/></marker>' for c in cols)
    style = ('<style>.tk{transition:transform .75s ease;}.btn:hover rect{stroke:#ff8c00;}'
             '.flow{stroke-dasharray:7 5;animation:flow 1s linear infinite;}@keyframes flow{to{stroke-dashoffset:-24;}}</style>')
    data = {'HCDURB': beats, 'HCDHL': hl, 'HCDN': HCDNAME, 'HCN': HCNAME, 'HCL': HCLINE}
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
