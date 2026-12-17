#!/usr/bin/env python3
"""How dwc2, OHCI, EHCI and xHCI work through their HCD queues.

  1  dwc2: the queue (interrupt_rx[4]) lives in RAM, the 8 channels are hardware, and the CPU
     carries one entry at a time into a channel's registers: read entry -> write HCSPLT/HCDMA/
     HCTSIZ/HCCHAR(CHENA) -> channel runs one transaction -> DMA writes the data buffer only ->
     HCINT6 -> HAINT -> GINTSTS -> IRQ 9 -> read HCINT6/HCTSIZ6 -> update the entry, give back
  2  side by side: who reads the queue -- the CPU (dwc2) or the controller's DMA (OHCI/EHCI/xHCI)
  3  table: queue shape, enqueue, who takes the next entry, in flight, NAK, completion, toggle, cancel

Sources: kernel/drivers/usb/host/dwc2.c (register offsets :17-87, interrupt_rx :152-172,
dwc2_interrupt_rx_start :932, dwc2_interrupt_schedule_locked :996, dwc2_interrupt_rx_complete
:1393, dwc2_interrupt_urb_work :1518, async_rx / dwc2_async_rx_start :1590, dwc2_irq :2008),
OHCI 1.0a, EHCI 1.0, xHCI 1.2 specifications, tiny210:kernel/drivers/usb/host/ehci-hcd.c.

  python3 tools/rpi3_hcd_queue_compare_svg.py  ->  doc/readme/rpi3/images/hcd-queue-compare.svg
"""
import os

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, 'doc/readme/rpi3/images/hcd-queue-compare.svg')
FONT = "'PingFang SC','Hiragino Sans GB','Noto Sans CJK SC','Helvetica Neue',Arial,sans-serif"
MONO = "Menlo,'SF Mono',Consolas,monospace"
INK, MUTED = '#24292f', '#57606a'
GREEN, GREEN_BG = '#1a7f37', '#dafbe1'
BLUE, BLUE_BG = '#0969da', '#ddf4ff'
YEL, YEL_BG = '#9a6700', '#fff8c5'
RED, RED_BG = '#cf222e', '#ffebe9'
PUR, PUR_BG = '#8250df', '#fbefff'
ORA, ORA_BG = '#bc4c00', '#fff1e5'
GRAY_BG = '#f6f8fa'
W = 1500
o = []


def esc(s):
    return s.replace('&', '&amp;').replace('<', '&lt;').replace('>', '&gt;')


def tw(s, size, mono=False):
    return sum(size * (0.61 if mono else 0.6) if ord(c) < 128 else size * 1.0 for c in s)


def t(x, y, s, size=12.5, fill=INK, anchor='start', weight='normal', mono=False):
    fam = f' font-family="{MONO}"' if mono else ''
    o.append(f'<text x="{x:.1f}" y="{y:.1f}" font-size="{size}" fill="{fill}" text-anchor="{anchor}" '
             f'font-weight="{weight}"{fam} xml:space="preserve">{esc(s)}</text>')


def r(x, y, w, h, fill='#fff', stroke=MUTED, rx=6, sw=1.3, dash=False):
    d = ' stroke-dasharray="6 4"' if dash else ''
    o.append(f'<rect x="{x:.1f}" y="{y:.1f}" width="{w:.1f}" height="{h:.1f}" rx="{rx}" fill="{fill}" '
             f'stroke="{stroke}" stroke-width="{sw}"{d}/>')


def arrow(pts, color=INK, sw=1.7, dash=False, dot=True, both=False):
    d = ' stroke-dasharray="6 4"' if dash else ''
    st = f' marker-start="url(#a{color[1:]})"' if both else ''
    path = 'M' + ' L'.join(f'{x:.1f},{y:.1f}' for x, y in pts)
    o.append(f'<path d="{path}" fill="none" stroke="{color}" stroke-width="{sw}"{d}{st} '
             f'marker-end="url(#a{color[1:]})"/>')
    if dot and not both:
        o.append(f'<circle cx="{pts[0][0]:.1f}" cy="{pts[0][1]:.1f}" r="3.4" fill="{color}"/>')


def lab(x, y, s, color=INK, size=11.5, anchor='middle', mono=False, weight='bold'):
    wd = tw(s, size, mono) + 8
    x0 = x - wd / 2 if anchor == 'middle' else (x - wd + 4 if anchor == 'end' else x - 4)
    o.append(f'<rect x="{x0:.1f}" y="{y - size:.1f}" width="{wd:.1f}" height="{size + 5:.1f}" '
             f'fill="#fff" opacity="0.95"/>')
    t(x, y, s, size, color, anchor, weight, mono)


def section(y, num, title, sub=''):
    o.append(f'<circle cx="44" cy="{y - 5}" r="13" fill="{INK}"/>')
    t(44, y, num, 14, '#fff', 'middle', 'bold')
    t(66, y, title, 17, INK, 'start', 'bold')
    if sub:
        t(66, y + 21, sub, 12.5, MUTED)


def col_head(x, w, y, title, sub, col):
    t(x + w / 2, y, title, 14, col, 'middle', 'bold')
    t(x + w / 2, y + 17, sub, 11.5, MUTED, 'middle')


# ---------------------------------------------------------------------------------------------
def part1(y):
    section(y, '1', 'dwc2：队列在内存，8 个通道是硬件——中间靠 CPU 一项一项抄进寄存器',
            '通道硬件从不读 interrupt_rx[]，它连这个数组在哪都不知道；寄存器里只装“当前这一个事务”。'
            '硬件唯一会碰的内存是 HCDMA 指向的数据缓冲（ch6 为例）')
    y += 50
    MX, MW = 40, 380          # memory
    CX, CW = 470, 320         # CPU
    RX, RW = 840, 330         # registers
    HX, HW = 1210, 250        # hardware
    col_head(MX, MW, y, '内存（RAM）', 'HCD 的账本 + 数据缓冲', BLUE)
    col_head(CX, CW, y, 'CPU（软件）', 'dwc2.c，持 usb_lock', PUR)
    col_head(RX, RW, y, 'DWC2 寄存器（MMIO）', '0x3F980000 + 偏移，ch6 = 0x500 + 6·0x20', ORA)
    col_head(HX, HW, y, '通道硬件 / USB 总线', 'BCM2837 里的 DWC2 核', GREEN)
    y0 = y + 34

    # memory column
    r(MX, y0, MW, 176, BLUE_BG, BLUE)
    t(MX + 12, y0 + 20, 'interrupt_rx[4]   队列（dwc2.c:170）', 12.5, BLUE, weight='bold')
    rows = [('[0]', 'urb=kbd->irq_urb  pending=1  mps=8'),
            ('[1]', 'urb=mouse->irq_urb  pending=0'),
            ('[2]', 'urb=0  （空槽）'),
            ('[3]', 'urb=0  （空槽）')]
    for i, (k, v) in enumerate(rows):
        yy = y0 + 30 + i * 26
        r(MX + 12, yy, MW - 24, 22, '#fff', BLUE, rx=3, sw=1)
        t(MX + 20, yy + 16, k, 11.5, BLUE, mono=True, weight='bold')
        t(MX + 50, yy + 16, v, 11.5, INK, mono=True)
    t(MX + 12, y0 + 156, 'interrupt_rx_inflight（谁占着 ch6）· _rotate（轮转游标）', 11.3, MUTED)
    r(MX, y0 + 190, MW, 46, BLUE_BG, BLUE)
    t(MX + 12, y0 + 209, 'udev->interrupt_in_toggle', 12, BLUE, mono=True, weight='bold')
    t(MX + 12, y0 + 227, 'DATA0/DATA1 也记在内存里，由软件翻转', 11.5, MUTED)
    r(MX, y0 + 252, MW, 78, GREEN_BG, GREEN)
    t(MX + 12, y0 + 272, 'urb->transfer_buffer（8 字节报告）', 12.5, GREEN, weight='bold')
    t(MX + 12, y0 + 291, '硬件唯一会写的内存：地址由 HCDMA6 给出', 11.5, INK)
    t(MX + 12, y0 + 309, 'giveback 后 usbkbd 才读它（先做 cache 维护）', 11.5, MUTED)

    # CPU column
    boxes = {
        'A': (y0, 62, 'dwc2_interrupt_schedule_locked()', '从 rotate 起找 pending 的项，ch6 空闲才动'),
        'B': (y0 + 78, 86, 'dwc2_interrupt_rx_start(req)', '把 req / urb 的字段算成寄存器值'),
        'D': (y0 + 184, 88, 'dwc2_interrupt_rx_complete()', 'system_wq 里跑：读 HCINT6 / HCTSIZ6'),
        'C': (y0 + 300, 62, 'dwc2_irq()  ← IRQ 9', '读 GINTSTS / HAINT，schedule_work'),
    }
    for k, (yy, h, f, s) in boxes.items():
        r(CX, yy, CW, h, PUR_BG, PUR)
        t(CX + 12, yy + 22, f, 12, PUR, mono=True, weight='bold')
        t(CX + 12, yy + 42, s, 11.5, INK)
    t(CX + 12, y0 + 78 + 62, 'halt_channel(6); 清 HCINT6', 11, MUTED, mono=True)
    t(CX + 12, y0 + 184 + 62, 'NAK→retry_work 延时再排；', 11, MUTED)
    t(CX + 12, y0 + 184 + 76, '有数据→翻 toggle，giveback', 11, MUTED)
    arrow([(CX + 60, y0 + 62), (CX + 60, y0 + 78)], PUR, sw=1.4, dot=False)
    arrow([(CX + 60, y0 + 300), (CX + 60, y0 + 274)], PUR, sw=1.4, dot=False)
    lab(CX + 160, y0 + 291, 'schedule_work(system_wq)', PUR, 10.5, mono=True, weight='normal')

    # register column
    regs = [('HCSPLT6', '0x5C4', 'SPLTENA | Hub 1 | 口 3', 'w'),
            ('HCDMA6', '0x5D4', '0xC0000000 | V2P(buffer)', 'w'),
            ('HCTSIZ6', '0x5D0', '8 字节 | 1 包 | DATA0/1', 'rw'),
            ('HCCHAR6', '0x5C0', 'addr|ep1|中断|IN|CHENA=1', 'w'),
            ('HCINTMSK6', '0x5CC', '要哪些位报中断', 'w'),
            ('HCINT6', '0x5C8', 'XFERCOMPL / NAK / ACK …', 'r'),
            ('HAINT', '0x414', 'bit6 = ch6 有事', 'r'),
            ('HAINTMSK', '0x418', 'IRQ 里先屏蔽 bit6', 'rw'),
            ('GINTSTS', '0x014', 'HCHINT (bit25) → IRQ 9', 'r')]
    r(RX, y0, RW, 34 * len(regs) + 6, ORA_BG, ORA)
    for i, (n, off, v, rw) in enumerate(regs):
        yy = y0 + 4 + i * 34
        r(RX + 8, yy, RW - 16, 30, '#fff', ORA, rx=3, sw=1)
        t(RX + 16, yy + 20, n, 12, ORA, mono=True, weight='bold')
        t(RX + 100, yy + 20, off, 11, MUTED, mono=True)
        t(RX + 148, yy + 20, v, 11.3, INK)
    regy = {n: y0 + 4 + i * 34 + 15 for i, (n, *_ ) in enumerate(regs)}
    # internal OR chain HCINT6 -> HAINT -> GINTSTS
    arrow([(RX + RW - 18, regy['HCINT6'] + 8), (RX + RW - 18, regy['HAINT'] - 8)], ORA, sw=1.2, dot=False)
    arrow([(RX + RW - 18, regy['HAINT'] + 8), (RX + RW - 18, regy['HAINTMSK'] + 8),
           (RX + RW - 18, regy['GINTSTS'] - 8)], ORA, sw=1.2, dot=False)

    # hardware column
    r(HX, y0 + 96, 212, 104, GREEN_BG, GREEN)
    t(HX + 12, y0 + 118, '通道 6 状态机', 12.5, GREEN, weight='bold')
    t(HX + 12, y0 + 138, 'CHENA 后只做一个事务：', 11.5, INK)
    t(HX + 12, y0 + 156, 'SSPLIT / CSPLIT 或 IN', 11.5, INK)
    t(HX + 12, y0 + 174, '做完就停（CHHLTD）', 11.5, INK)
    t(HX + 12, y0 + 192, '不会自己再发下一次', 11.5, RED)
    r(HX, y0 + 226, 212, 66, GREEN_BG, GREEN)
    t(HX + 12, y0 + 246, 'DMA 引擎', 12.5, GREEN, weight='bold')
    t(HX + 12, y0 + 265, '只按 HCDMA6 搬数据', 11.5, INK)
    t(HX + 12, y0 + 283, '不读任何描述符', 11.5, INK)
    arrow([(HX + 100, y0 + 200), (HX + 100, y0 + 224)], GREEN, sw=1.3, dot=False)
    r(HX, y0 + 318, HW, 70, GRAY_BG, MUTED)
    t(HX + 12, y0 + 338, 'USB 总线', 12.5, INK, weight='bold')
    t(HX + 12, y0 + 357, '→ Hub(1) 口 3 → 键盘 EP1 IN', 11.5, INK)
    t(HX + 12, y0 + 375, '回 DATA（8 字节）或 NAK', 11.5, MUTED)

    # numbered arrows
    arrow([(MX + MW, y0 + 41), (CX - 2, y0 + 41)], PUR)
    lab((MX + MW + CX) / 2, y0 + 33, '①', PUR, 12)
    lab((MX + MW + CX) / 2, y0 + 58, 'CPU 读', PUR, 10.5, weight='normal')
    arrow([(CX + CW, y0 + 100), (RX - 2, y0 + 100)], ORA)
    lab((CX + CW + RX) / 2, y0 + 92, '②', ORA, 12)
    lab((CX + CW + RX) / 2, y0 + 116, '写 3 个', ORA, 10.5, weight='normal')
    arrow([(CX + CW, y0 + 150), (RX - 2, regy['HCCHAR6'])], ORA)
    lab((CX + CW + RX) / 2 + 4, y0 + 162, '最后写', ORA, 10.5, weight='normal')
    arrow([(RX + RW, regy['HCCHAR6']), (HX - 2, regy['HCCHAR6'])], GREEN)
    lab((RX + RW + HX) / 2, regy['HCCHAR6'] - 8, '③', GREEN, 12)
    lab((RX + RW + HX) / 2, regy['HCCHAR6'] + 18, '启动', GREEN, 10.5, weight='normal')
    arrow([(HX + 212, y0 + 150), (HX + 232, y0 + 150), (HX + 232, y0 + 316)], GREEN, both=True)
    lab(HX + 232, y0 + 250, '④', GREEN, 12)
    arrow([(HX, y0 + 272), (HX - 18, y0 + 272), (HX - 18, y0 + 414), (MX + 200, y0 + 414),
           (MX + 200, y0 + 332)], GREEN, sw=2)
    lab(760, y0 + 408, '⑤ 有数据时：通道 DMA 把 8 字节写到 HCDMA6 指的地址（transfer_buffer）——硬件碰内存只有这一下',
        GREEN, 11.5)
    arrow([(HX, y0 + 186), (HX - 22, y0 + 186), (HX - 22, regy['HCINT6']), (RX + RW + 2, regy['HCINT6'])], RED)
    lab(HX - 22, regy['HCINT6'] - 16, '⑥', RED, 12)
    arrow([(RX, regy['GINTSTS']), (CX + CW + 2, regy['GINTSTS'])], RED)
    lab((CX + CW + RX) / 2, regy['GINTSTS'] - 8, '⑥ IRQ 9', RED, 11.5)
    arrow([(RX, regy['HCINT6']), (CX + CW + 2, regy['HCINT6'])], ORA)
    lab((CX + CW + RX) / 2, regy['HCINT6'] - 8, '⑦', ORA, 12)
    lab((CX + CW + RX) / 2, regy['HCINT6'] + 18, 'CPU 读', ORA, 10.5, weight='normal')
    arrow([(CX, y0 + 200), (MX + MW + 26, y0 + 200), (MX + MW + 26, y0 + 150), (MX + MW + 2, y0 + 150)], PUR)
    arrow([(CX, y0 + 222), (MX + MW + 2, y0 + 222)], PUR)
    lab((MX + MW + CX) / 2, y0 + 216, '⑧', PUR, 12)
    lab((MX + MW + CX) / 2, y0 + 240, 'CPU 写回', PUR, 10.5, weight='normal')
    arrow([(CX, y0 + 262), (MX + MW + 14, y0 + 262), (MX + MW + 14, y0 + 292), (MX + MW + 2, y0 + 292)], PUR,
          dash=True)

    # step legend
    yl = y0 + 444
    steps = [
        ('①', PUR, 'CPU 从内存读出一项：pending / urb / mps / 路由（usb_route[addr]）'),
        ('②', ORA, 'CPU 写 HCSPLT6、HCDMA6、HCTSIZ6（MMIO store，每次事务都重写）'),
        ('③', GREEN, '最后写 HCCHAR6，CHENA=1：通道开始干活'),
        ('④', GREEN, '通道在总线上发令牌、收数据或 NAK；split 时 SSPLIT/CSPLIT 各一次'),
        ('⑤', GREEN, '有数据：DMA 写进 transfer_buffer；NAK 时内存一个字节都不动'),
        ('⑥', RED, '通道置 HCINT6 → HAINT bit6 → GINTSTS.HCHINT → GIC 送 IRQ 9'),
        ('⑦', ORA, 'CPU 读 HCINT6（结果）和 HCTSIZ6（剩多少字节），写 1 清 HCINT6'),
        ('⑧', PUR, 'CPU 改写队列项：inflight=0、翻 toggle 或挂 retry_work，giveback URB'),
    ]
    for i, (n, col, s) in enumerate(steps):
        xx = 40 + (i % 2) * 715
        yy = yl + (i // 2) * 22
        t(xx, yy, n, 13, col, weight='bold')
        t(xx + 22, yy, s, 12.3, INK)
    yb = yl + 4 * 22 + 6
    r(40, yb, 1420, 70, YEL_BG, YEL)
    t(54, yb + 22, '所以“通过寄存器吗？”——是，但寄存器不是队列：', 13, YEL, weight='bold')
    t(54, yb + 42, '队列 interrupt_rx[] / async_rx[] 只有 CPU 读写；寄存器只是一次事务的“参数窗口 + 结果窗口”。'
      '每次 NAK 或换一个端点，CPU 都要回到 ① 重新抄一遍。', 12.3, INK)
    t(54, yb + 58, 'ch4 的 async_rx[4]（MT7601U 接收）同理：dwc2_async_rx_start 挑第一个 RX_QUEUED 的槽，'
      '写 HCDMA4/HCTSIZ4/HCCHAR4；IRQ 后由 bulk_rx_complete 读 HCINT4。', 11.5, MUTED)
    return yb + 86


# ---------------------------------------------------------------------------------------------
def part2(y):
    section(y, '2', '四种主控并排：谁去读队列？',
            '紫色 = CPU 读队列再写寄存器（dwc2）；绿色 = 主控自己 DMA 读描述符、写回状态（OHCI / EHCI / xHCI）。'
            '橙色 = CPU 碰寄存器的次数')
    y += 46
    PW, gap = 345, 13
    panels = [
        ('dwc2（本项目）', PUR,
         ['interrupt_rx[4] · async_rx[4]', 'dwc2_hub_urb（ch7）', '纯软件数组，硬件不认识'],
         ['每个事务都要写：', 'HCSPLT/HCDMA/HCTSIZ/HCCHAR', '每次中断都要读：HCINT/HCTSIZ'],
         ['8 个通道，一次一个事务', '没有帧表，不会自己轮询', 'NAK 也报中断，等 CPU 重排'],
         'cpu', '完成：读 HCINT(ch)，每通道一个中断位'),
        ('OHCI', GREEN,
         ['HCCA：32 项中断表 + DoneHead', 'ED → TD → TD → 哑 TD', '控制链、批量链各一条'],
         ['初始化写一次 HcHCCA、HeadED', '有新 TD：写 CommandStatus', '中断：HcInterruptStatus.WDH'],
         ['每 1 ms 帧自己扫表', '先周期表，再控制/批量（CBSR）', 'NAK 自己重试，不打扰 CPU'],
         'dma', '完成：TD 串成 Done 队列，写 DoneHead'),
        ('EHCI', GREEN,
         ['帧表 1024 项 → 中断 QH', '异步环：QH → qTD → 哑 qTD', 'QH 里有 overlay（当前 qTD 副本）'],
         ['初始化写一次：PERIODICLISTBASE、', 'ASYNCLISTADDR；USBCMD.PSE/ASE', '摘 QH：IAAD 门铃；中断 USBINT'],
         ['每 125 µs 微帧扫帧表', '剩下时间在异步环上轮转', 'NAK 计数重载后重试'],
         'dma', '完成：清 qTD token 的 Active，HCD 自己扫'),
        ('xHCI', GREEN,
         ['DCBAA → Device / EP Context', '每端点一个 Transfer Ring（TRB）', 'Event Ring：主控写，HCD 读'],
         ['初始化写一次：DCBAAP、CRCR、', 'ERSTBA；每次入队敲 Doorbell', '处理完事件写 ERDP'],
         ['按 EP Context 的间隔自己调度', '带宽在 Configure EP 时检查', 'NAK 重试、翻转位都自己管'],
         'dma', '完成：写 Transfer Event TRB 到事件环'),
    ]
    for i, (name, col, mem, reg, hw, kind, done) in enumerate(panels):
        x = 40 + i * (PW + gap)
        r(x, y, PW, 404, '#fff', col, sw=1.6)
        t(x + PW / 2, y + 24, name, 15, col, 'middle', 'bold')
        bands = [(y + 40, '内存（队列）', BLUE_BG, BLUE, mem),
                 (y + 152, '寄存器', ORA_BG, ORA, reg),
                 (y + 264, '主控硬件', GREEN_BG, GREEN, hw)]
        for by, bt, bg, bc, lines in bands:
            r(x + 12, by, PW - 64, 94, bg, bc, rx=4)
            t(x + 22, by + 19, bt, 12, bc, weight='bold')
            for j, s in enumerate(lines):
                t(x + 22, by + 39 + j * 18, s, 11.5, INK)
        ax = x + PW - 30
        if kind == 'cpu':
            r(x + PW - 46, y + 120, 36, 26, PUR_BG, PUR, rx=4)
            t(x + PW - 28, y + 138, 'CPU', 10.5, PUR, 'middle', weight='bold')
            arrow([(ax, y + 86), (ax, y + 118)], PUR, sw=1.8, dot=False)
            arrow([(ax, y + 146), (ax, y + 198)], PUR, sw=1.8, dot=False)
            arrow([(ax, y + 210), (ax, y + 308)], ORA, sw=1.8, dot=False)
            t(x + 22, y + 384, done, 11.5, PUR, weight='bold')
        else:
            arrow([(ax, y + 310), (ax, y + 88)], GREEN, sw=2.2, both=True)
            lab(ax, y + 228, 'DMA', GREEN, 10.5)
            arrow([(ax - 16, y + 200), (ax - 16, y + 262)], ORA, sw=1.3, dot=False, dash=True)
            t(x + 22, y + 384, done, 11.5, GREEN, weight='bold')
        t(x + 22, y + 374 - 8, '', 1)
    t(40, y + 424, '紫色实线：CPU 读队列 → 写寄存器 → 通道执行。绿色双向：主控用 DMA 自己读描述符、写回状态，'
      'CPU 只在初始化和“有新东西”时碰一下寄存器（橙色虚线）。', 12, MUTED)
    return y + 454


# ---------------------------------------------------------------------------------------------
def part3(y):
    section(y, '3', '逐项对比：入队、取下一项、NAK、完成、翻转位、取消')
    y += 22
    cx = [40, 170, 495, 820, 1140, 1460]
    heads = ['', 'dwc2（本项目）', 'OHCI', 'EHCI', 'xHCI']
    hc = [INK, PUR, GREEN, GREEN, GREEN]
    rows = [
        ('队列长什么样', ['固定小数组，不是链表', '每端点一个 ED，下挂 TD 链', '异步 QH 环 + qTD；', '每端点一个 TRB 环'],
         ['ch6 interrupt_rx[4]，ch4 async_rx[4]', '周期：HCCA 32 项 + ED 树', '周期：1024 项帧表', '加命令环、事件环']),
        ('入队', ['持 usb_lock 找空槽，置 pending', '在哑 TD 上填写，再挂新哑 TD', '填哑 qTD，换新哑 qTD', '写 TRB、翻 cycle 位'],
         ['再调 schedule_locked', '写 CommandStatus.CLF/BLF', '（PSE/ASE 已打开就不用写）', '再敲 Doorbell']),
        ('谁取下一项', ['CPU：通道空了，从 rotate 起轮转', '主控：每 1 ms 帧扫表', '主控：每 125 µs 微帧', '主控：按 EP Context 间隔'],
         ['抄进 HCCHAR/HCTSIZ/HCDMA', '周期 → 控制/批量（CBSR）', '先帧表，再异步环', '自己调度']),
        ('同时在飞', ['每通道 1 个：interrupt_rx_inflight、', '所有 ED 都在表里，', '所有 QH 都在表里，', '每端点独立'],
         ['async_rx_active', '硬件逐个处理', '硬件逐个处理', '']),
        ('NAK', ['软件：释放 ch6，retry_work', '硬件重试，TD 留原地', '硬件重试（NakCnt 重载）', '硬件重试'],
         ['按 bInterval（10 ms tick）再排', 'CPU 不知道', 'split 由 C-mask 安排', '']),
        ('完成后怎么找', ['IRQ 9 → 读 HCINT(ch)，', 'Done 队列（倒序）→ DoneHead', '只清 token 的 Active 位，', 'Event TRB 指向完成的 TRB'],
         ['谁占着通道就是谁的结果', '+ WDH 中断，HCD 反转后归还', 'HCD 自己扫 QH 找', 'HCD 消费后写 ERDP']),
        ('DATA0/1 翻转', ['软件：udev->…_toggle', 'ED / TD 的 toggleCarry', 'QH overlay 的 DT 位', '主控维护在端点状态里'],
         ['按包数计算', '', '', '']),
        ('取消', ['持 usb_lock 停通道、清槽', 'ED 置 sKip，等下一帧再摘', '异步：摘 QH + IAA 门铃', 'Stop Endpoint +'],
         ['（dwc2_kill_urb）', '', '周期：摘掉后等一帧', 'Set TR Dequeue Pointer']),
    ]
    for j, hd in enumerate(heads):
        t(cx[j] + 10, y + 20, hd, 13, hc[j], weight='bold')
    o.append(f'<line x1="40" y1="{y + 30}" x2="1460" y2="{y + 30}" stroke="{MUTED}" stroke-width="1"/>')
    rh = 44
    for i, (k, l1, l2) in enumerate(rows):
        yy = y + 32 + i * rh
        if i % 2 == 0:
            o.append(f'<rect x="40" y="{yy}" width="1420" height="{rh}" fill="{GRAY_BG}"/>')
        t(cx[0] + 10, yy + 27, k, 12.5, INK, weight='bold')
        for j in range(4):
            for n, s in enumerate((l1[j], l2[j])):
                if not s:
                    continue
                if tw(s, 12) > cx[j + 2] - cx[j + 1] - 16:
                    print('WARN wide cell:', k, s)
                t(cx[j + 1] + 10, yy + 18 + n * 18, s, 12, PUR if j == 0 else INK)
    y += 32 + len(rows) * rh + 14
    t(40, y + 4, 'Linux 的 dwc2 驱动比本项目复杂：有 dwc2_qh / dwc2_qtd 软件队列和 inactive / ready / assigned 几条调度链，'
      '按微帧给 QH 分配通道，等于用软件模拟 EHCI 的调度器。', 12, MUTED)
    return y + 20


def main():
    o.clear()
    t(W / 2, 32, 'dwc2 / OHCI / EHCI / xHCI 怎么处理 HCD 队列：谁读队列、谁执行、完成怎么回来', 19, INK, 'middle', 'bold')
    t(W / 2, 56, '源码 kernel/drivers/usb/host/dwc2.c（寄存器 :17–87，interrupt_rx :170，rx_start :932，schedule :996，'
      'rx_complete :1393，dwc2_irq :2008）；OHCI 1.0a / EHCI 1.0 / xHCI 1.2 规范', 12.5, MUTED, 'middle')
    y = part1(100)
    y = part2(y + 14)
    y = part3(y + 10)
    H = int(y + 12)
    cols = {INK, MUTED, GREEN, BLUE, YEL, RED, PUR, ORA}
    defs = ''.join(f'<marker id="a{c[1:]}" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" '
                   f'orient="auto-start-reverse"><path d="M0,0 L10,5 L0,10 z" fill="{c}"/></marker>' for c in cols)
    svg = (f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" viewBox="0 0 {W} {H}" '
           f'font-family="{FONT}">\n<defs>{defs}</defs>\n<rect width="{W}" height="{H}" fill="#ffffff"/>\n'
           + '\n'.join(o) + '\n</svg>\n')
    open(OUT, 'w', encoding='utf-8').write(svg)
    print(OUT, W, H)


if __name__ == '__main__':
    main()
