#!/usr/bin/env python3
# Generates doc/readme/rpi3/images/usbkbd-comm.svg (see doc/readme/rpi3/usb-keyboard.md).
# Communication diagram in the style of the MT7601U one: contexts (boot / user process /
# kworkers / interrupt), the DWC2 channel table, the device and the person pressing a key,
# with numbered messages 0-8 and the locks taken on the way.
# Source: kernel/drivers/usb/host/dwc2.c, kernel/drivers/input/usbkbd.c, kernel/console.c;
# values from logs/pi3bplus-usbkbd-bytes-trace2.log (Pi 3B+, keyboard addr 4 behind the LAN7515 hub).
import sys

W, H = 2300, 1110
out = []
BL, RD, GR, YE, PU, GY, BR, TE = '#1f6fd6', '#d0312d', '#2e8b3e', '#b8860b', '#8e44ad', '#555', '#a0661a', '#16808a'


def esc(s):
    return s.replace('&', '&amp;').replace('<', '&lt;').replace('>', '&gt;')


def T(x, y, s, size=16, fill='#222', anchor='start', bold=False, mono=False, bg=False):
    b = ' font-weight="bold"' if bold else ''
    f = ' font-family="Menlo,Consolas,monospace"' if mono else ''
    st = ' style="paint-order:stroke" stroke="#ffffff" stroke-width="6" stroke-linejoin="round"' if bg else ''
    out.append(f'<text x="{x}" y="{y}" font-size="{size}" fill="{fill}" text-anchor="{anchor}"{b}{f}{st}>{esc(s)}</text>')


def card(x, y, w, h, stroke, fill, title, lines, dash=None, tcolor=None, lock=None):
    d = f' stroke-dasharray="{dash}"' if dash else ''
    out.append(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="12" fill="{fill}" stroke="{stroke}" stroke-width="2.4"{d}/>')
    T(x + 20, y + 33, title, size=19, fill=tcolor or stroke, bold=True)
    for i, s in enumerate(lines):
        T(x + 20, y + 64 + i * 23, s, size=16)
    if lock:
        T(x + w - 16, y + h - 14, lock, size=13.5, fill=BR, anchor='end', mono=True)


def path(d, color, w=3):
    out.append(f'<path d="{d}" fill="none" stroke="{color}" stroke-width="{w}" stroke-linejoin="round" '
               f'marker-end="url(#a{color[1:]})"/>')


def label(x, y, s, color, anchor='start', size=16.5):
    T(x, y, s, size=size, fill=color, anchor=anchor, bold=True, bg=True)


out.append(f'<svg xmlns="http://www.w3.org/2000/svg" xml:space="preserve" width="{W}" height="{H}" viewBox="0 0 {W} {H}" '
           f'font-family="\'PingFang SC\',\'Hiragino Sans GB\',\'Noto Sans CJK SC\',\'Helvetica Neue\',Arial,sans-serif">')
out.append('<defs>')
for c in (BL, RD, GR, YE, PU, GY, BR, TE):
    out.append(f'<marker id="a{c[1:]}" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="5.5" markerHeight="5.5" '
               f'orient="auto-start-reverse"><path d="M0,0 L10,5 L0,10 z" fill="{c}"/></marker>')
out.append('</defs>')
out.append(f'<rect width="{W}" height="{H}" fill="#ffffff"/>')
T(350, 44, 'RPi3（rpi3-lock）USB 键盘通信图：DWC2 通道式主机控制器、进程/上下文、0–8 号消息与锁',
  size=25, fill='#222', bold=True)
T(350, 76, '源码：kernel/drivers/usb/host/dwc2.c、kernel/drivers/input/usbkbd.c、kernel/console.c；'
  '寄存器值取自 pi3bplus-usbkbd-bytes-trace2.log（3B+ 实板，键盘 addr 4 经 LAN7515 Hub 口 3）', size=16, fill='#555')

# ---- row 1 ----
card(25, 105, 565, 205, BL, '#e3f2fd', '启动上下文（initcall，单 CPU 同步）', [
    'dwc2_init → 根口复位 → 枚举 Hub（addr 1）',
    '→ Hub 口 3 复位 → 键盘 split 枚举（ch0）',
    '→ SET_ADDRESS 4 · SET_CONFIGURATION 1',
    '→ usb_bus 匹配 → usbkbd_probe()：SET_PROTOCOL',
    '(boot) · SET_IDLE(0) · event0 注册 · 提交 URB'])
card(645, 105, 565, 205, YE, '#fff8dc', '用户进程 sh + 控制台（/bin/sh）', [
    'read(0) → consoleread() → sleep(&cons.r)',
    '键盘不被“拉取”：sh 只是睡着等字符',
    'consoleintr(c)：回显、行编辑，存进 cons.buf',
    '一行结束 → wakeup(&cons.r) → read 返回',
    'evdev 读者：read(/dev/input/event0)'], tcolor='#9a7000', lock='cons.lock')
card(1265, 105, 565, 205, GR, '#e8f8ea', 'kworker：三条工作队列（线程数见每行）', [
    'system_wq（NCPU=4 线程）：dwc2_interrupt_urb_work 读 HCINT6',
    '  → usb_hcd_giveback_urb → usbkbd_irq_complete',
    'dwc2_periodic_wq（1 线程）：retry_work（bInterval 10 ms）',
    'usbkbd_wq（1 线程）：usbkbd_rx_work：dc ivac 读 report[8]',
    '  与上次比较 → 按下/松开 → 重新提交 URB'], lock='usb_lock · kbd->lock')

# ---- row 2 ----
card(25, 455, 565, 205, RD, '#fdeaea', '中断上下文 dwc2_irq（GINTSTS.HCHINT）', [
    '读 HAINT & HAINTMSK → 哪些通道完成',
    'ch6 快路径：SSPLIT ACK → 等 2 微帧 → CSPLIT',
    '  CSPLIT NYET → 同一帧内重发（≤3 次）',
    '其余：HAINTMSK &= ~bit6 · dwc2_irq_pending |= bit6',
    'ch6 → schedule_work(system_wq)（不 printf）'], lock='usb_lock')

# DWC2 channel table
X, Y, Wd, Hd = 645, 430, 1185, 305
out.append(f'<rect x="{X}" y="{Y}" width="{Wd}" height="{Hd}" rx="12" fill="#f7f7f8" stroke="#666" stroke-width="2.4"/>')
out.append(f'<rect x="{X + 8}" y="{Y + 8}" width="{Wd - 16}" height="{Hd - 16}" rx="8" fill="none" stroke="#999" '
           f'stroke-width="1.4" stroke-dasharray="3 4"/>')
T(X + 20, Y + 33, 'DWC2 主机控制器（BCM2837 片内硬件 @ 0x3F98_0000）：每个通道一次只跑一个事务；NAK / DATA0-1 / split 由软件处理',
  size=19, fill='#222', bold=True)
T(X + 20, Y + 262, '▲ 通道 = 片内硬件：8 组寄存器（0x500 + 0x20·n）+ 协议引擎状态机，个数由 GHWCFG2 固定为 8，不能在内存里“开”',
  size=15.5, fill='#0d5a61', bold=True)
T(X + 20, Y + 283, '数据 FIFO 也是片内 SRAM（GRXFSIZ / GNPTXFSIZ / HPTXFSIZ 只划分大小）；CPU 经 AHB 从口按 MMIO 访问它们',
  size=15, fill='#0d5a61')
rows = [
    ('ch0', 'EP0 控制（枚举）', 'control() 三段 SETUP/DATA/STATUS，经 TT split，CPU 忙等 HCINT0', '#222'),
    ('ch1/2', 'usb-net 批量', '与键盘无关；ch3–5 归 MT7601U', '#888'),
    ('ch6', 'EP1 IN（键盘报告）', '异步：interrupt_rx[4] 请求表轮转，一次 1 个 split 事务', BL),
    ('', '', 'HCSPLT6=8000c083 · HCCHAR6=810e8808 · HCTSIZ6=00080008 · HCDMA6=c03de080', BL),
    ('ch7', 'Hub EP1 IN（状态变化）', '热插拔位图，dwc2_hub_wq 处理', '#222'),
]
for i, (ch, ep, note, c) in enumerate(rows):
    yy = Y + 70 + i * 38
    if ch:
        out.append(f'<rect x="{X + 20}" y="{yy - 22}" width="94" height="32" rx="6" fill="#fff" stroke="#333" stroke-width="1.6"/>')
        T(X + 67, yy, ch, size=16, fill='#111', anchor='middle', bold=True, mono=True)
        T(X + 130, yy, ep, size=17, fill=c, bold=True)
    T(X + 390, yy, note, size=15.5, fill=c if c != '#222' else '#555', mono=(ch == ''))

# ---- row 3 ----
card(25, 805, 565, 225, GY, '#ffffff', '锁与上下文规则', [
    'usb_lock：interrupt_rx[] · ch6 布防 · 快路径',
    '  IRQ 和 kworker 都拿；acquire 关本 CPU 中断',
    'kbd->lock：usbkbd 状态（irq_complete ↔ rx_work）',
    'cons.lock：consoleintr 写 cons.buf ↔ consoleread',
    '中断上下文不睡眠、不 printf（守 125 µs 微帧）',
    'URB 在 HCD 手里时驱动不碰 report[8]'], dash='9 6', tcolor='#222')
card(645, 805, 700, 225, PU, '#f6ecfb', '键盘 2a7a:8a47（USB 1.1 低速，经板载 LAN7515 Hub）', [
    'addr 4，Hub 口 3：主机经 TT 发 split 事务',
    'EP0 控制：描述符 / SET_ADDRESS / SET_CONFIG /',
    '  SET_PROTOCOL(boot) / SET_IDLE(0)',
    'EP1 IN 中断：8 B 报告 [mod][0][k1…k6]，bInterval 10',
    '无变化回 NAK；有变化回 DATA0/1（交替）',
    '按下 \'l\'：00 00 0f 00 00 00 00 00'])
card(1455, 805, 375, 225, GY, '#f7f7f8', '人', [
    '按下 / 松开 \'l\'',
    '键盘扫描矩阵，状态变了',
    '才有新报告',
    '一次按键 = 2 份报告',
    '（按下 + 全 0 松开）'], tcolor='#222')

# ---- messages ----
# 0 boot -> DWC2
path('M525,310 L525,378 L740,378 L740,428', BL)
label(40, 368, '0 probe：ch0 枚举 + 提交 URB 挂 ch6', BL)
# 1 DWC2 -> keyboard
path(f'M1330,{Y + Hd} L1330,764 L1060,764 L1060,803', PU)
label(1080, 792, '1 SSPLIT / CSPLIT + IN（ch6，每 10 ms 一轮）', PU)
# 2 person -> keyboard
path('M1453,915 L1349,915', BR)
label(1402, 900, '2 按键', BR, anchor='middle')
# 3 keyboard -> DWC2
path(f'M820,803 L820,746 L740,746 L740,{Y + Hd + 2}', RD)
label(800, 784, '3 DATA 8 B（或 NAK）→ HCINT6 · DMA → report[8]', RD, anchor='end')
# 4 DWC2 -> irq
path(f'M{X},565 L593,565', RD)
label(618, 552, '4', RD, anchor='middle')
T(618, 590, 'IRQ 9', size=13, fill=RD, anchor='middle', bold=True)
# 5 irq -> kworker (system_wq)
path('M310,455 L310,410 L1305,410 L1305,312', RD)
label(850, 400, '5 schedule_work(system_wq)', RD)
# 6 NAK: periodic_wq re-arms ch6
path(f'M1415,310 L1415,{Y - 2}', BL)
label(1425, 352, '6 NAK：10 ms 后再布防 ch6', BL)
# 7 data: rx_work resubmits URB
path(f'M1738,310 L1738,{Y - 2}', GR)
label(1748, 384, '7 有报告：rx_work 末尾', GR)
label(1748, 406, '  usb_submit_urb 再挂', GR)
# 8 kworker -> console
path('M1290,310 L1290,336 L930,336 L930,312', YE)
label(950, 362, '8 consoleintr(c) / input_report_key', '#9a7000')

T(1860, 760, '', size=1)
T(1470, 762, '注：QEMU 不模拟 TT，没有 SSPLIT/CSPLIT 两段，', size=14.5, fill='#777')
T(1470, 782, '1 直接得到 DATA（HCINT6=03）或 NAK（12）。', size=14.5, fill='#777')

# ---- memory: what software actually allocates ----
card(1890, 430, 385, 305, BR, '#fbf3e8', '内存 DDR（软件开辟）', [
    'report[8] @ PA 0x003D_E080',
    '  HCDMA6 只存它的总线地址 0xC03D_E080',
    'ctrl_buf：控制传输 SETUP/数据',
    'interrupt_rx[4]：内核 .bss 静态数组',
    '  PA 0x000F_DE80，608 B（4 × 152）',
    'URB · usb_route[]：同样在内存',
    '  这些只有 CPU 读写，DWC2 不读',
    '通道本身不占内存',
    'DMA 不经 cache：dc cvac / ivac'], tcolor=BR)
path(f'M{X + Wd},585 L1888,585', BR)
path('M1888,615 L1832,615', BR)
label(1860, 572, 'DMA', BR, anchor='middle', size=14)
label(1860, 642, '主口', BR, anchor='middle', size=14)

out.append('</svg>')
p = sys.argv[1] if len(sys.argv) > 1 else 'doc/readme/rpi3/images/usbkbd-comm.svg'
with open(p, 'w') as f:
    f.write('\n'.join(out) + '\n')
print(p)
