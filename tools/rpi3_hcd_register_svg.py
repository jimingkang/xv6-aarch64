#!/usr/bin/env python3
""""HCD 登记" across host controllers: what the bookkeeping step of submit_urb is on
dwc2 (this project, rpi3), OHCI, EHCI and xHCI -- where the ledger lives, who reads it,
which register starts it, how completion comes back, how periodic transfers are scheduled.

  A  layers: class driver -> usb_submit_urb (usb.c) -> HCD submit_urb -> per-HCD ledger
     (memory) and execution (registers / controller); who reads the ledger: CPU vs controller DMA
  B  table: rows dwc2 / OHCI / EHCI / xHCI, six columns
  C  why dwc2 needs software polling and time slicing, and the others do not: a frame timeline

Sources: kernel/drivers/usb/host/dwc2.c (interrupt_rx, async_rx, hub_interrupt_rx,
dwc2_submit_urb, dwc2_interrupt_schedule_locked), kernel/drivers/usb/core/usb.c
(usb_submit_urb), tiny210:kernel/drivers/usb/host/ehci-hcd.c (qh_create, qtd_fill,
qh_append, ehci_submit_urb, frame_list); OHCI 1.0a, EHCI 1.0 and xHCI 1.2 specifications;
Linux drivers/usb/host/{ohci,ehci,xhci}-*.c and drivers/usb/dwc2/hcd.c for urb->hcpriv.

  python3 tools/rpi3_hcd_register_svg.py  ->  doc/readme/rpi3/images/hcd-register-compare.svg
"""
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, 'doc/readme/rpi3/images/hcd-register-compare.svg')
FONT = "'PingFang SC','Hiragino Sans GB','Noto Sans CJK SC','Helvetica Neue',Arial,sans-serif"
MONO = "Menlo,'SF Mono',Consolas,monospace"
INK, MUTED = '#24292f', '#57606a'
GREEN, GREEN_BG = '#1a7f37', '#dafbe1'
BLUE, BLUE_BG = '#0969da', '#ddf4ff'
YEL, YEL_BG = '#9a6700', '#fff8c5'
RED, RED_BG = '#cf222e', '#ffebe9'
PUR, PUR_BG = '#8250df', '#fbefff'
ORA, ORA_BG = '#bc4c00', '#fff1e5'
BRN, BRN_BG, BRN_D = '#8a5a12', '#f4dcae', '#e3bd78'
W = 1500
o = []
WARN = []

# column geometry shared by part A
CX0, CW, CG = 40, 340, 20
COLX = [CX0 + i * (CW + CG) for i in range(4)]
HCD = ['dwc2（本项目 rpi3）', 'OHCI（USB 1.1）', 'EHCI（USB 2.0）', 'xHCI（USB 3.x）']
HCOL = [RED, YEL, BLUE, PUR]
HBG = [RED_BG, YEL_BG, BLUE_BG, PUR_BG]


def esc(s):
    return s.replace('&', '&amp;').replace('<', '&lt;').replace('>', '&gt;')


def segs(s):
    """split on backticks: odd segments are code (monospace)"""
    return [(p, i % 2 == 1) for i, p in enumerate(s.split('`')) if p]


def tw(s, size):
    """rough rendered width, used to catch text that would overflow its box"""
    w = 0.0
    for p, mono in segs(s):
        for c in p:
            if mono:
                w += size * (0.6 if ord(c) < 128 else 1.0)
            else:
                w += size * (0.56 if ord(c) < 128 else 1.0)
    return w


def t(x, y, s, size=12.5, fill=INK, anchor='start', weight='normal', mono=False, maxw=None):
    """text; `code` in backticks is set in the monospace font (unless mono=True for all)"""
    if maxw is not None and tw(s if not mono else '`' + s + '`', size) > maxw:
        WARN.append(f'overflow {tw(s, size):.0f}>{maxw:.0f}: {s}')
    fam = f' font-family="{MONO}"' if mono else ''
    if mono or '`' not in s:
        body = esc(s.replace('`', ''))
    else:
        body = ''.join(f'<tspan font-family="{MONO}" font-size="{size - 0.5}">{esc(p)}</tspan>' if m else esc(p)
                       for p, m in segs(s))
    o.append(f'<text x="{x:.1f}" y="{y:.1f}" font-size="{size}" fill="{fill}" text-anchor="{anchor}" '
             f'font-weight="{weight}"{fam} xml:space="preserve">{body}</text>')


def r(x, y, w, h, fill='#fff', stroke=MUTED, rx=6, sw=1.3, dash=False):
    d = ' stroke-dasharray="6 4"' if dash else ''
    o.append(f'<rect x="{x:.1f}" y="{y:.1f}" width="{w:.1f}" height="{h:.1f}" rx="{rx}" fill="{fill}" '
             f'stroke="{stroke}" stroke-width="{sw}"{d}/>')


def arrow(pts, color=INK, sw=1.5, dash=False, dot=True):
    d = ' stroke-dasharray="5 4"' if dash else ''
    path = 'M' + ' L'.join(f'{x:.1f},{y:.1f}' for x, y in pts)
    o.append(f'<path d="{path}" fill="none" stroke="{color}" stroke-width="{sw}"{d} marker-end="url(#a{color[1:]})"/>')
    if dot:
        o.append(f'<circle cx="{pts[0][0]:.1f}" cy="{pts[0][1]:.1f}" r="3.2" fill="{color}"/>')


def bg_label(x, y, s, color=MUTED, size=11, anchor='middle', weight='normal'):
    wd = tw(s, size) + 10
    x0 = x - wd / 2 if anchor == 'middle' else (x - wd + 5 if anchor == 'end' else x - 5)
    o.append(f'<rect x="{x0:.1f}" y="{y - size:.1f}" width="{wd:.1f}" height="{size + 5:.1f}" rx="3" fill="#fff" '
             f'opacity="0.95"/>')
    t(x, y, s, size, color, anchor, weight)


def lines(x, y, rows, size=11.5, fill=INK, lh=None, maxw=None):
    lh = lh or size + 6
    for i, s in enumerate(rows):
        t(x, y + i * lh, s, size, fill, maxw=maxw)
    return y + len(rows) * lh


def cell(x, y, w, label, col, bg, sub=None, size=11, h=24, mono=True):
    """a small descriptor box (ED, TD, QH, TRB, ...)"""
    r(x, y, w, h, bg, col, 3, 1.2)
    t(x + w / 2, y + h / 2 + size * 0.36 + (0 if sub is None else -5), label, size, col, 'middle', 'bold', mono=mono,
      maxw=w - 4)
    if sub:
        t(x + w / 2, y + h / 2 + 10, sub, 9, MUTED, 'middle', maxw=w - 4)


def section(y, s, sub=''):
    t(40, y, s, 17, INK, weight='bold')
    if sub:
        t(40, y + 21, sub, 12, MUTED)


# ======================================================================== A
def part_a(y):
    section(y, 'A  分层：从 usb_submit_urb 到四种主控各自的“账本”和“执行”',
            '到 HCD 的 submit_urb 为止大家一样；之后的“登记”都是把 URB 记进一本账，区别在于账本放在哪、谁去读它。'
            '蓝底 = 内存，橙底 = 寄存器，紫箭头 = CPU 读，绿箭头 = 主控 DMA 读')
    y += 46
    # --- class driver and usb core
    bx, bw = 470, 560
    r(bx, y, bw, 44, '#f6f8fa', MUTED, 6)
    t(W / 2, y + 18, '类驱动（usbkbd / usbmouse / hub）', 12.5, INK, 'middle', 'bold')
    t(W / 2, y + 36, '`usb_fill_int_urb(urb, …, complete, ctx, interval)` → `usb_submit_urb(urb)`', 11.5, INK, 'middle')
    y2 = y + 70
    r(bx, y2, bw, 44, '#f6f8fa', MUTED, 6)
    t(W / 2, y2 + 18, '`usb.c:203 usb_submit_urb()`：检查参数，`state: IDLE → SUBMITTED`', 12, INK, 'middle')
    t(W / 2, y2 + 36, '`r = urb->dev->ops->submit_urb(urb)` —— 所有 HCD 共用到这里为止', 11.5, MUTED, 'middle')
    arrow([(W / 2, y + 44), (W / 2, y2 - 3)], INK, 1.4, dot=False)
    t(W / 2 + 10, y + 60, 'URB 令牌交给 usb core', 10.5, MUTED)
    t(bx + bw + 20, y + 30, '令牌（URB）内容各 HCD 一样：设备、端点、方向、', 11, MUTED)
    t(bx + bw + 20, y + 47, '`transfer_buffer`、长度、`complete`、`interval`', 11, MUTED)
    t(bx + bw + 20, y + 64, '不一样的是 HCD 收到后“记在哪、谁去做”', 11, MUTED)

    # --- HCD headers
    hy = y2 + 104
    subs = ['`dwc2_submit_urb()`  dwc2.c:1302', 'Linux `ohci_urb_enqueue()`',
            'tiny210 `ehci_submit_urb()` / Linux `ehci_urb_enqueue()`', 'Linux `xhci_urb_enqueue()`']
    for i, x in enumerate(COLX):
        arrow([(W / 2, y2 + 44), (W / 2, hy - 30), (x + CW / 2, hy - 30), (x + CW / 2, hy - 3)], INK, 1.3, dot=False)
        r(x, hy, CW, 50, HBG[i], HCOL[i], 6, 1.6)
        t(x + CW / 2, hy + 21, HCD[i], 14, HCOL[i], 'middle', 'bold')
        t(x + CW / 2, hy + 40, subs[i], 10.5, INK, 'middle', maxw=CW - 10)
    bg_label(W / 2, hy - 34, '.submit_urb 函数指针：各 HCD 自己的“登记”', INK, 11)

    # --- memory band
    my = hy + 74
    mh = 390
    r(28, my, W - 56, mh, '#f3f9ff', BLUE, 10, 1.2, dash=True)
    t(40, my + 20, '内存（DRAM）—— 账本：HCD 把 URB 记成这里的结构', 13, BLUE, weight='bold')
    t(W - 40, my + 20, 'dwc2 的账本只有 CPU 看；另外三种的账本格式由规范定死，主控自己用 DMA 读', 11.5, BLUE, 'end')
    bt = my + 34    # top of the per-column boxes
    bh = mh - 44
    for i, x in enumerate(COLX):
        r(x, bt, CW, bh, '#fff', HCOL[i], 6, 1.2)
    mem_dwc2(COLX[0], bt)
    mem_ohci(COLX[1], bt)
    mem_ehci(COLX[2], bt)
    mem_xhci(COLX[3], bt)

    # --- who reads the ledger (gap between bands)
    gy = my + mh
    ry = gy + 104   # register band top
    x = COLX[0]
    arrow([(x + 40, bt + bh), (x + 40, ry + 50)], PUR, 2)
    bg_label(x + 50, gy + 28, 'CPU 读账本（软件调度）', PUR, 11.5, 'start', 'bold')
    bg_label(x + 50, gy + 46, '`dwc2_interrupt_schedule_locked()`', PUR, 10.5, 'start')
    bg_label(x + 50, gy + 63, '挑一个 pending → 写通道寄存器', PUR, 10.5, 'start')
    for i in (1, 2, 3):
        x = COLX[i]
        arrow([(x + 70, ry + 96), (x + 70, bt + bh + 2)], GREEN, 2)
        bg_label(x + 80, gy + 30, '主控 DMA 读账本', GREEN, 11.5, 'start', 'bold')
        bg_label(x + 80, gy + 48, ['每 1 ms 帧自己扫', '每 125 µs 微帧自己扫', '门铃后按端点自己取 TRB'][i - 1],
                 GREEN, 10.5, 'start')
        arrow([(x + CW - 60, ry + 50), (x + CW - 60, bt + bh + 2)], ORA, 1.4, dash=True)
        bg_label(x + CW - 66, gy + 64, ['写回 DoneHead', '写回 qTD token', '写 Event TRB'][i - 1], ORA, 10.5, 'end')
    # dwc2: DMA touches only the data buffer
    x = COLX[0]
    arrow([(x + CW - 30, ry + 50), (x + CW - 30, bt + bh + 2)], GREEN, 1.4, dash=True)
    bg_label(x + CW - 38, gy + 82, 'DMA 只搬数据', GREEN, 10.5, 'end')
    bg_label(x + CW - 38, gy + 98, '（HCDMA → transfer_buffer）', GREEN, 10, 'end')

    # --- register band
    rh = 196
    r(28, ry, W - 56, rh, '#fffaf5', ORA, 10, 1.2, dash=True)
    t(40, ry + 20, '主控寄存器（MMIO）—— 执行：启动、状态、中断', 13, ORA, weight='bold')
    t(W - 40, ry + 20, 'dwc2 的寄存器就是“工单本身”；另外三种的寄存器只放账本的基地址和开关', 11.5, ORA, 'end')
    for i, x in enumerate(COLX):
        r(x, ry + 32, CW, rh - 42, '#fff', HCOL[i], 6, 1.2)
    regs = [
        ['通道 n（0–7）：`HCCHAR` `HCSPLT` `HCTSIZ` `HCDMA`',
         '写完 → `HCCHAR.CHENA = 1`：启动“一个事务”',
         '完成：`GINTSTS.HCINT` → `HAINT` 位 n',
         '→ `HCINT(n)`：XFERCOMPL / NAK / CHHLTD',
         'CPU 读 `HCTSIZ` 算剩余长度',
         '本项目：ch0 控制，ch2 批量，ch4 async_rx，',
         'ch6 interrupt_rx 轮转，ch7 Hub'],
        ['`HcHCCA` = HCCA 物理地址',
         '`HcControlHeadED` / `HcBulkHeadED`',
         '`HcControl`：CLE / BLE / PLE / IE 开各链表',
         '`HcCommandStatus`：CLF / BLF “链表有新 TD”',
         '`HcInterruptStatus.WDH`：DoneHead 已写回',
         '`HcFmNumber`：当前帧号'],
        ['`PERIODICLISTBASE` = 帧表物理地址',
         '`ASYNCLISTADDR` = 异步环里一个 QH',
         '`USBCMD`：RUN / PSE（周期）/ ASE（异步）',
         '`USBCMD.IAAD`：删 QH 前请主控“让一圈”',
         '`USBSTS.USBINT`：有 IOC 的 qTD 做完',
         '`FRINDEX`：当前微帧号'],
        ['`DCBAAP` = DCBAA 物理地址',
         '`CRCR` = Command Ring；`ERSTBA` / `ERDP` = Event Ring',
         '`Doorbell[slot]` = 端点 DCI：“这个 ring 有活”',
         '`Doorbell[0]`：Command Ring 有新命令',
         '`IMAN` / `IMOD`：中断使能、节流',
         '`USBCMD.R/S`、`MFINDEX`：微帧号'],
    ]
    for i, x in enumerate(COLX):
        lines(x + 12, ry + 54, regs[i], 11, INK, 19, maxw=CW - 20)

    # --- controller / bus band
    by = ry + rh + 18
    bh2 = 84
    r(28, by, W - 56, bh2, '#f6f8fa', MUTED, 10, 1.2, dash=True)
    t(40, by + 20, '主控硬件 → USB 总线', 13, MUTED, weight='bold')
    bus = [['8 个通道，每个一次只做一个事务；', '没有帧表：下一帧发什么全靠 CPU 再写一次'],
           ['帧调度器：每 1 ms 先走周期链（中断/同步），', '剩余时间轮流走控制链、批量链'],
           ['微帧调度器：每 125 µs 先按帧表跑周期 QH，', 'split 的 SSPLIT/CSPLIT 也按 S/C-mask 自己发'],
           ['端点调度器：按 Endpoint Context 的 Interval', '自己排周期端点，驱动不管帧']]
    for i, x in enumerate(COLX):
        arrow([(x + CW / 2, ry + rh - 10), (x + CW / 2, by + 28)], MUTED, 1.2, dot=False)
        lines(x + 12, by + 46, bus[i], 11, INK, 17, maxw=CW - 16)
    return by + bh2 + 30


def chain(x, y, items, col, bg, w=54, gap=16, h=24, size=10.5):
    """a horizontal singly linked list of descriptor cells; returns right edge"""
    for i, lab in enumerate(items):
        cx = x + i * (w + gap)
        cell(cx, y, w, lab, col, bg, size=size, h=h)
        if i + 1 < len(items):
            arrow([(cx + w, y + h / 2), (cx + w + gap - 2, y + h / 2)], col, 1.2, dot=False)
    return x + len(items) * (w + gap) - gap


def mem_dwc2(x, y):
    t(x + 12, y + 20, '软件数组（C 语言 static 变量），格式随便定', 11.5, RED, weight='bold', maxw=CW - 20)
    boxes = [
        ('`interrupt_rx[4]`', 'dwc2.c:152–172', 'struct dwc2_interrupt_request',
         ['`urb` · `pending` · `inflight` · `complete_split`', '`work` · `retry_work`（bInterval 定时）']),
        ('`async_rx[4]`', 'dwc2.c:184', 'struct dwc2_rx_request',
         ['`buffer` · `length` · `endpoint` · `state`', 'FREE → QUEUED → ACTIVE → DONE（批量收）']),
        ('`hub_interrupt_rx`', 'dwc2.c:244', 'struct dwc2_hub_request',
         ['`urb = dwc2_hub_urb` · `work` · `active`', '根 Hub 状态变化 URB，专用 ch7']),
    ]
    yy = y + 32
    for name, ref, typ, body in boxes:
        r(x + 10, yy, CW - 20, 82, RED_BG, RED, 4, 1.1)
        t(x + 18, yy + 17, name, 12, RED, weight='bold')
        t(x + CW - 18, yy + 17, ref, 10, MUTED, 'end')
        t(x + 18, yy + 34, typ, 10, MUTED, mono=True, maxw=CW - 36)
        lines(x + 18, yy + 52, body, 10.5, INK, 16, maxw=CW - 36)
        yy += 90
    t(x + 12, yy + 12, '登记 = 找空位/同一 URB 的槽，`req->urb = urb`、', 11, INK, maxw=CW - 20)
    t(x + 12, yy + 29, '`pending = 1`；硬件不知道这个数组存在', 11, INK, maxw=CW - 20)


def mem_ohci(x, y):
    t(x + 12, y + 20, 'ED / TD 链表 + HCCA（规范定义的格式）', 11.5, YEL, weight='bold', maxw=CW - 20)
    # HCCA
    r(x + 10, y + 32, 120, 132, YEL_BG, YEL, 4, 1.1)
    t(x + 70, y + 48, 'HCCA（256 B）', 11, YEL, 'middle', 'bold')
    for k, lab in enumerate(['IntTable[0]', 'IntTable[1]', '…', 'IntTable[31]']):
        cell(x + 18, y + 56 + k * 22, 104, lab, YEL, '#fff', size=9.5, h=19)
    t(x + 70, y + 156, 'FrameNo · DoneHead', 9.5, MUTED, 'middle', mono=True)
    # interrupt ED tree (simplified): IntTable[i] -> ED(8ms) -> ED(1ms)
    arrow([(x + 122, y + 66), (x + 150, y + 66)], YEL, 1.2, dot=False)
    arrow([(x + 122, y + 88), (x + 140, y + 88), (x + 140, y + 70), (x + 150, y + 70)], YEL, 1.2, dot=False)
    cell(x + 152, y + 56, 64, 'ED', YEL, YEL_BG, 'int 8 ms', size=11, h=30)
    arrow([(x + 216, y + 71), (x + 232, y + 71)], YEL, 1.2, dot=False)
    cell(x + 234, y + 56, 64, 'ED', YEL, YEL_BG, 'int 1 ms', size=11, h=30)
    arrow([(x + 184, y + 86), (x + 184, y + 102)], YEL, 1.2, dot=False)
    cell(x + 158, y + 104, 52, 'TD', YEL, '#fff', size=10.5, h=20)
    t(x + 222, y + 118, '32 项 × 二叉树', 9.5, MUTED)
    t(x + 222, y + 132, '= 1/2/4/…/32 ms', 9.5, MUTED)
    # control and bulk lists
    yy = y + 178
    t(x + 12, yy, '控制链（HcControlHeadED →）', 10.5, INK)
    chain(x + 12, yy + 8, ['ED', 'TD', 'TD'], YEL, YEL_BG, w=50, gap=16, h=22)
    t(x + 12, yy + 50, '批量链（HcBulkHeadED →）', 10.5, INK)
    chain(x + 12, yy + 58, ['ED', 'TD'], YEL, YEL_BG, w=50, gap=16, h=22)
    t(x + 212, yy + 22, '每端点 1 个 ED，', 10.5, INK)
    t(x + 212, yy + 38, '每段传输若干 TD', 10.5, INK)
    t(x + 160, yy + 74, '登记 = 分配 TD 挂到 ED 尾', 10.5, YEL, weight='bold')


def mem_ehci(x, y):
    t(x + 12, y + 20, 'QH / qTD + 周期帧表（规范定义的格式）', 11.5, BLUE, weight='bold', maxw=CW - 20)
    # periodic frame list
    r(x + 10, y + 32, 120, 132, BLUE_BG, BLUE, 4, 1.1)
    t(x + 70, y + 48, '帧表（4 KiB 对齐）', 10.5, BLUE, 'middle', 'bold')
    for k, lab in enumerate(['frame[0]', 'frame[1]', '…', 'frame[1023]']):
        cell(x + 18, y + 56 + k * 22, 104, lab, BLUE, '#fff', size=9.5, h=19)
    t(x + 70, y + 156, '1024 项 × 1 ms', 9.5, MUTED, 'middle')
    arrow([(x + 122, y + 66), (x + 150, y + 66)], BLUE, 1.2, dot=False)
    arrow([(x + 122, y + 88), (x + 140, y + 88), (x + 140, y + 70), (x + 150, y + 70)], BLUE, 1.2, dot=False)
    cell(x + 152, y + 56, 64, 'QH', BLUE, BLUE_BG, 'S-mask', size=11, h=30)
    arrow([(x + 216, y + 71), (x + 232, y + 71)], BLUE, 1.2, dot=False)
    cell(x + 234, y + 56, 64, 'iTD/siTD', BLUE, BLUE_BG, '同步', size=10, h=30)
    arrow([(x + 184, y + 86), (x + 184, y + 102)], BLUE, 1.2, dot=False)
    cell(x + 158, y + 104, 52, 'qTD', BLUE, '#fff', size=10.5, h=20)
    t(x + 222, y + 118, '中断端点 QH', 9.5, MUTED)
    t(x + 222, y + 132, '`qh_create_intr()`', 9.5, MUTED)
    # async ring
    yy = y + 178
    t(x + 12, yy, '异步环（ASYNCLISTADDR →）控制 + 批量', 10.5, INK, maxw=CW - 20)
    e = chain(x + 12, yy + 8, ['head', 'QH', 'QH'], BLUE, BLUE_BG, w=50, gap=16, h=22)
    o.append(f'<path d="M{e},{yy + 19} h10 v20 H{x + 22} v-9" fill="none" stroke="{BLUE}" stroke-width="1.2" '
             f'marker-end="url(#a{BLUE[1:]})"/>')
    t(e + 16, yy + 23, '↺ 环', 10, BLUE)
    t(x + 12, yy + 62, 'QH →', 10.5, INK, mono=True)
    chain(x + 50, yy + 50, ['qTD', 'qTD', 'dummy'], BLUE, '#fff', w=50, gap=14, h=20, size=10)
    t(x + 12, yy + 88, '登记 = `qtd_fill()` + `qh_append()`（dummy 法）', 10.5, BLUE, weight='bold', maxw=CW - 20)


def mem_xhci(x, y):
    t(x + 12, y + 20, 'Context + TRB 环（规范定义的格式）', 11.5, PUR, weight='bold', maxw=CW - 20)
    # DCBAA
    r(x + 10, y + 32, 96, 96, PUR_BG, PUR, 4, 1.1)
    t(x + 58, y + 48, 'DCBAA', 11, PUR, 'middle', 'bold', mono=True)
    for k, lab in enumerate(['[0]', '[slot]', '…']):
        cell(x + 18, y + 56 + k * 22, 80, lab, PUR, '#fff', size=9.5, h=19)
    # device context
    r(x + 130, y + 32, 196, 96, PUR_BG, PUR, 4, 1.1)
    t(x + 228, y + 48, 'Device Context', 11, PUR, 'middle', 'bold')
    cell(x + 138, y + 56, 180, 'Slot Context', PUR, '#fff', size=9.5, h=19)
    cell(x + 138, y + 78, 180, 'EP Context[DCI] · Interval', PUR, '#fff', size=9.5, h=19)
    cell(x + 138, y + 100, 180, '… 共 31 个端点', PUR, '#fff', size=9.5, h=19, mono=False)
    arrow([(x + 98, y + 88), (x + 128, y + 88), (x + 128, y + 66), (x + 136, y + 66)], PUR, 1.2, dot=False)
    # transfer ring
    yy = y + 146
    t(x + 12, yy, 'Transfer Ring（每端点一个；TR Dequeue 指针 ↑）', 10.5, INK, maxw=CW - 20)
    arrow([(x + 320, y + 88), (x + 330, y + 88), (x + 330, yy + 20), (x + 312, yy + 20)], PUR, 1.2, dot=False)
    labs = ['TRB', 'TRB', 'TRB', 'Link']
    for k, lab in enumerate(labs):
        cell(x + 12 + k * 72, yy + 8, 60, lab, PUR, PUR_BG if k < 3 else '#fff', size=10.5, h=24)
    t(x + 12, yy + 48, '每个 TRB 有 cycle 位：主控只取 cycle 对得上的', 10.5, INK, maxw=CW - 20)
    # event ring
    t(x + 12, yy + 72, 'Event Ring（主控写、驱动读）：', 10.5, INK)
    chain(x + 200, yy + 60, ['Evt', 'Evt'], PUR, '#fff', w=46, gap=14, h=20, size=10)
    t(x + 12, yy + 96, '登记 = 在端点 ring 上写 TRB、翻 cycle 位', 10.5, PUR, weight='bold', maxw=CW - 20)
    t(x + 12, yy + 114, '（Context 在 Address/Configure 命令时建好）', 10, MUTED, maxw=CW - 20)


# ======================================================================== B
TABLE_COLS = ['', '登记在哪（内存结构）', '谁去扫账本', '怎么启动（寄存器）', '完成怎么回来', '周期传输怎么排',
              '`urb->hcpriv` 指向什么']
TABLE = [
    [['dwc2', '（本项目', 'rpi3）'],
     ['软件数组：', '`interrupt_rx[4]`（dwc2.c:152–172）', '`async_rx[4]`（dwc2.c:184）',
      '`hub_interrupt_rx`（`dwc2_hub_urb`，', 'ch7 专用）；硬件完全看不见它们'],
     ['CPU：', '`dwc2_interrupt_schedule_locked()`', '挑一个 pending 的槽，', '写到空闲通道上'],
     ['写通道 n 的', '`HCCHAR`/`HCSPLT`/`HCTSIZ`/`HCDMA`，', '置 `HCCHAR.CHENA`；', '一个通道一次一个事务'],
     ['IRQ 9：`GINTSTS`→`HAINT`', '→`HCINT(n)`；CPU 读 `HCTSIZ`', '算长度 → workqueue →', '`usb_hcd_giveback_urb()`'],
     ['没有硬件周期表：', 'NAK 后 `mod_delayed_work(', '&dwc2_periodic_wq, retry_work)`', '按 bInterval 软件定时，',
      '再置 pending、轮转共用 ch6'],
     ['本项目 `struct urb` 没有', 'hcpriv：反向找', '`interrupt_rx[i].urb == urb`', 'Linux dwc2：`dwc2_hcd_urb`',
      '（软件 qtd → qh 队列）']],
    [['OHCI', '（USB 1.1）'],
     ['每端点一个 ED，', '下面挂 TD 链；', 'HCCA 里 32 项中断表', '指向中断 ED 树'],
     ['主控 DMA：', '每 1 ms 帧先扫周期链，', '再扫控制链、批量链'],
     ['TD 挂到 ED 尾后写', '`HcCommandStatus` CLF/BLF；', '`HcControl` CLE/BLE/PLE', '打开各链表'],
     ['主控把完成的 TD 反串成', 'done 链，写 `HccaDoneHead`，', '置 `WDH` 中断；驱动遍历', '→ giveback'],
     ['驱动把中断 ED 挂进', '32 项表的二叉树', '（1/2/4/8/16/32 ms 层），', '主控每帧取 table[帧号%32]'],
     ['`struct urb_priv`：', '所属 ED + `td[]` 数组', '（这个 URB 拆成的 TD）']],
    [['EHCI', '（USB 2.0）'],
     ['每端点一个 QH + qTD 链；', '控制/批量 QH 串成异步环；', '周期帧表 1024 项', '→ 中断 QH、iTD/siTD'],
     ['主控 DMA：', '每 125 µs 微帧先按', '`frame[FRINDEX>>3]` 跑周期，', '剩余时间绕异步环'],
     ['qTD 挂进 QH（dummy 法），', '主控下次扫到就做；', '`USBCMD` 的 PSE/ASE', '打开周期/异步调度'],
     ['主控清 qTD token 的', 'Active 位、写回剩余字节；', 'IOC → `USBSTS.USBINT`；', '驱动扫 qTD → giveback'],
     ['中断 QH 挂进帧表，', 'S-mask/C-mask 选微帧', '（split 也由主控发）；', '同步传输用 iTD/siTD'],
     ['Linux：端点的 `struct ehci_qh`；', 'tiny210 没有 hcpriv，', '用 `intrs[i]{urb, qh, qtd}`', '登记']],
    [['xHCI', '（USB 3.x）'],
     ['每端点一个 Transfer Ring', '（TRB）；Device Context /', 'Endpoint Context；', 'DCBAA[slot] → Device Ctx'],
     ['主控 DMA：', '门铃响后按端点读 TRB，', '只取 cycle 位对上的'],
     ['写 TRB、翻 cycle 位，', '再写 `Doorbell[slot]`', '= 端点 DCI'],
     ['主控往 Event Ring 写', 'Transfer Event TRB → 中断；', '驱动处理事件、推 `ERDP`', '→ giveback'],
     ['驱动不排表：', 'Endpoint Context 写 Interval，', '主控按 2^Interval × 125 µs', '自己调度'],
     ['`struct urb_priv`：', '`td[]`，每个 TD 记着它在', 'ring 上的起止 TRB']],
]


def part_b(y):
    section(y, 'B  总表：“HCD 登记”在四种主控里分别是什么',
            '四种都有登记这一步；dwc2 记在 CPU 自己的数组里、靠通道寄存器一次做一个事务，另外三种记在规范定义的内存描述符里、由主控 DMA 扫')
    y += 42
    cw = [110, 236, 226, 208, 216, 222, 202]
    lh = 17
    x0 = 40
    hh = 30
    x = x0
    for j, head in enumerate(TABLE_COLS):
        r(x, y, cw[j], hh, '#eaeef2', '#d0d7de', 0, 1)
        t(x + 8, y + 20, head, 12, INK, weight='bold', maxw=cw[j] - 10)
        x += cw[j]
    y += hh
    for i, row in enumerate(TABLE):
        n = max(len(c) for c in row)
        rh = n * lh + 14
        x = x0
        for j, c in enumerate(row):
            if j == 0:
                r(x, y, cw[j], rh, HBG[i], '#d0d7de', 0, 1)
                t(x + 8, y + 22, c[0], 14, HCOL[i], weight='bold')
                for k, s in enumerate(c[1:]):
                    t(x + 8, y + 42 + k * lh, s, 10.5, MUTED, maxw=cw[j] - 10)
            else:
                r(x, y, cw[j], rh, '#fff' if i % 2 == 0 else '#f6f8fa', '#d0d7de', 0, 1)
                lines(x + 8, y + 20, c, 11, INK, lh, maxw=cw[j] - 12)
            x += cw[j]
        y += rh
    return y + 30


# ======================================================================== C
def part_c(y):
    section(y, 'C  为什么 dwc2 要软件轮询、要分时间片，而 OHCI / EHCI / xHCI 不用',
            '同一个键盘中断端点（bInterval = 10 ms），没按键时设备一直回 NAK：看每一次轮询是谁发起的')
    y += 46
    x0, x1 = 230, 1460
    frames = 21
    fw = (x1 - x0) / frames
    rows = [('dwc2（本项目）', RED, RED_BG), ('EHCI（OHCI/xHCI 同理）', BLUE, BLUE_BG)]
    # frame ruler
    for k in range(frames + 1):
        xx = x0 + k * fw
        o.append(f'<line x1="{xx:.1f}" y1="{y}" x2="{xx:.1f}" y2="{y + 150}" stroke="#d0d7de" stroke-width="1"/>')
        if k < frames and k % 2 == 0:
            t(xx + fw / 2, y - 4, f'{k} ms', 9.5, MUTED, 'middle')
    t(x0 - 10, y - 4, 'USB 帧（1 ms）', 10.5, MUTED, 'end')
    # dwc2 row
    ry = y + 14
    t(40, ry + 22, rows[0][0], 13, RED, weight='bold')
    t(40, ry + 40, 'CPU 每次轮询都要参与', 10.5, MUTED)
    for k in (0, 10, 20):
        xx = x0 + k * fw
        cell(xx + 3, ry + 4, fw - 6, 'CPU', PUR, PUR_BG, size=9.5, h=18)
        cell(xx + 3, ry + 26, fw - 6, 'NAK', RED, RED_BG, size=9.5, h=18)
        if k < 20:
            arrow([(xx + fw - 3, ry + 13), (xx + 10 * fw + 2, ry + 13)], PUR, 1.1, dash=True, dot=False)
            bg_label(xx + 5 * fw + fw / 2, ry + 17,
                     'NAK → IRQ 9 → CPU 处理 → mod_delayed_work(…, bInterval) → 到期 work 再写 ch6', PUR, 10)
    t(x0 + 3, ry + 60, '每格 CPU = 写 HCSPLT/HCTSIZ/HCDMA/HCCHAR + 处理中断；低速键盘走 split 时 SSPLIT、CSPLIT 还要各写一次', 10.5,
      RED)
    # ehci row
    ry2 = y + 84
    t(40, ry2 + 22, rows[1][0], 13, BLUE, weight='bold')
    t(40, ry2 + 40, '主控自己按帧表扫', 10.5, MUTED)
    for k in range(frames):
        xx = x0 + k * fw
        if k % 8 == 0:
            cell(xx + 3, ry2 + 8, fw - 6, 'HC', GREEN, GREEN_BG, size=9.5, h=18)
            cell(xx + 3, ry2 + 30, fw - 6, 'NAK', BLUE, BLUE_BG, size=9.5, h=18)
        else:
            o.append(f'<rect x="{xx + 3:.1f}" y="{ry2 + 8}" width="{fw - 6:.1f}" height="18" rx="3" fill="#fff" '
                     f'stroke="{GREEN}" stroke-width="0.8" stroke-dasharray="3 3"/>')
    t(x0 + 3, ry2 + 64, '每格 HC = 主控 DMA 读 frame[n] → 中断 QH → 发 IN；bInterval 10 按 2 的幂取 8 ms，QH 只挂在每 8 项上；NAK 只改 QH overlay，不中断 CPU',
      10.5, BLUE)
    y += 172
    r(40, y, W - 80, 188, '#fff', '#d0d7de', 8, 1)
    t(56, y + 24, '要点', 13, INK, weight='bold')
    pts = [
        '① dwc2（Synopsys DWC OTG）的主机部分本质是“8 个可编程通道”：一个通道 = 一个端点的一次事务。它没有周期帧表，也不去内存里找下一项要做什么，'
        '所以“现在轮到谁”只能由 CPU 决定。',
        '② 通道比端点少（本项目 ch6 一个通道服务所有 HID 中断端点），于是 `interrupt_rx[4]` 只能轮转分时间片：`interrupt_rx_inflight` 记录谁占着 ch6，'
        '`interrupt_rx_rotate` 是公平游标。',
        '③ “每 bInterval 毫秒问一次”也得 CPU 自己记时：NAK 后 `mod_delayed_work(&dwc2_periodic_wq, &req->retry_work, …)`，'
        'workqueue 的 tick 是 10 ms，到期 work 把 pending 置回 1 再调度。',
        '④ OHCI / EHCI / xHCI 把这件事交给了硬件：驱动只把端点和传输写进规范规定格式的内存结构，主控每帧（1 ms）/每微帧（125 µs）'
        '自己 DMA 扫描、发包、处理 NAK 重试，只有完成（或出错）才中断 CPU。',
        '⑤ 所以“HCD 登记”到处都有，区别在于登记给谁看：dwc2 记给自己的软件调度器看（之后还要 CPU 写寄存器），'
        '另外三种记给主控看（写完描述符、开调度或敲门铃就结束）。',
        '⑥ 顺带：DWC2 核另有 Descriptor DMA 模式（主控读内存里的描述符列表），本项目用的是 Buffer DMA 模式，`HCDMA` 只指向数据缓冲区。',
    ]
    for k, s in enumerate(pts):
        t(56, y + 50 + k * 22, s, 11.5, INK, maxw=W - 112)
    return y + 188 + 24


def main():
    o.clear()
    WARN.clear()
    t(W / 2, 32, '“HCD 登记”在 dwc2 / OHCI / EHCI / xHCI 里分别是什么：账本放哪、谁去读、谁去做', 19, INK, 'middle', 'bold')
    t(W / 2, 56, '本项目 kernel/drivers/usb/host/dwc2.c、kernel/drivers/usb/core/usb.c；tiny210 分支 ehci-hcd.c；'
      'OHCI 1.0a / EHCI 1.0 / xHCI 1.2 规范；Linux drivers/usb/host', 12.5, MUTED, 'middle')
    y = part_a(96)
    y = part_b(y + 4)
    y = part_c(y + 4)
    H = int(y)
    cols = {INK, MUTED, GREEN, BLUE, YEL, RED, PUR, ORA, BRN}
    defs = ''.join(f'<marker id="a{c[1:]}" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" '
                   f'orient="auto-start-reverse"><path d="M0,0 L10,5 L0,10 z" fill="{c}"/></marker>' for c in cols)
    svg = (f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" viewBox="0 0 {W} {H}" font-family="{FONT}">\n'
           f'<defs>{defs}</defs>\n<rect width="{W}" height="{H}" fill="#ffffff"/>\n' + '\n'.join(o) + '\n</svg>\n')
    used = set(re.findall(r'url\(#a([0-9a-f]{6})\)', svg))
    missing = used - {c[1:] for c in cols}
    if missing:
        sys.exit(f'markers missing: {missing}')
    open(OUT, 'w', encoding='utf-8').write(svg)
    for w in WARN:
        print('WARN', w, file=sys.stderr)
    print(OUT, W, H)


if __name__ == '__main__':
    main()
