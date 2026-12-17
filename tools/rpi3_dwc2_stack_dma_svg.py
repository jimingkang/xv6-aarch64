#!/usr/bin/env python3
"""Why a USB Wi-Fi dongle (MT7601U) on rpi3 reads garbage registers and can reset the board:
mt7601u_read32() hands dwc2 a uint8 data[4] on its own kernel stack, and dwc2 DMAs to
0xC0000000 | V2P(data).  V2P() is only right inside the linear map; kernel stacks of kworkers
and processes live in the KSTACK window near MAXVA, so the 4 reply bytes land at the top of
the 1 GiB SDRAM -- VideoCore's memory -- and data[] keeps stale stack bytes.

  1  the same read on two stacks: boot stack (works) vs kworker/process stack (breaks)
  2  address map: kernel VA -> page table vs V2P() -> DWC2 bus address -> SDRAM
  3  what the user sees: hot-plug probe "ASIC mismatch", "channel switch failed", resets
  4  the fix (6276a4d): control() stages such data in ctrl_bounce; tiny210 EHCI / Linux compared

Sources: kernel/drivers/net/wireless/mt7601u.c (mt7601u_read32, poll32, rf_write, bbp_write,
set_channel, probe), kernel/drivers/usb/host/dwc2.c (control, channel_xfer, DWC2_DMA_BUS,
dwc2_dma_safe), kernel/memlayout.h (KERNBASE, V2P, MAXVA, KSTACK), kernel/core/proc.c,
kernel/arch/arm64/entry.S (stack0), tiny210:kernel/drivers/usb/host/ehci-hcd.c (control_qh).

  python3 tools/rpi3_dwc2_stack_dma_svg.py  ->  doc/readme/rpi3/images/dwc2-stack-dma.svg
"""
import os

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, 'doc/readme/rpi3/images/dwc2-stack-dma.svg')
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


def t(x, y, s, size=12.5, fill=INK, anchor='start', weight='normal', mono=False):
    fam = f' font-family="{MONO}"' if mono else ''
    o.append(f'<text x="{x:.1f}" y="{y:.1f}" font-size="{size}" fill="{fill}" text-anchor="{anchor}" '
             f'font-weight="{weight}"{fam} xml:space="preserve">{esc(s)}</text>')


def r(x, y, w, h, fill='#fff', stroke=MUTED, rx=6, sw=1.3, dash=False):
    d = ' stroke-dasharray="6 4"' if dash else ''
    o.append(f'<rect x="{x:.1f}" y="{y:.1f}" width="{w:.1f}" height="{h:.1f}" rx="{rx}" fill="{fill}" '
             f'stroke="{stroke}" stroke-width="{sw}"{d}/>')


def arrow(pts, color=INK, sw=1.6, dash=False, dot=True):
    d = ' stroke-dasharray="6 4"' if dash else ''
    path = 'M' + ' L'.join(f'{x:.1f},{y:.1f}' for x, y in pts)
    o.append(f'<path d="{path}" fill="none" stroke="{color}" stroke-width="{sw}"{d} '
             f'marker-end="url(#a{color[1:]})"/>')
    if dot:
        o.append(f'<circle cx="{pts[0][0]:.1f}" cy="{pts[0][1]:.1f}" r="3.6" fill="{color}"/>')


def bg_label(x, y, s, color=MUTED, size=11, anchor='middle', mono=False, weight='normal'):
    wd = sum(size * (0.62 if ord(c) < 128 else 1.02) for c in s) + 8
    x0 = x - wd / 2 if anchor == 'middle' else (x - wd if anchor == 'end' else x - 4)
    o.append(f'<rect x="{x0:.1f}" y="{y - size:.1f}" width="{wd:.1f}" height="{size + 5:.1f}" '
             f'fill="#fff" opacity="0.95"/>')
    t(x, y, s, size, color, anchor, weight, mono)


def section(y, num, title, sub=''):
    o.append(f'<circle cx="44" cy="{y - 5}" r="13" fill="{INK}"/>')
    t(44, y, num, 14, '#fff', 'middle', 'bold')
    t(66, y, title, 17, INK, 'start', 'bold')
    if sub:
        t(66, y + 21, sub, 12.5, MUTED)


def step_box(x, y, w, lines, fill, stroke, h=None, title=None, tcol=None):
    """a box of text lines; each line is (text, mono, colour or None)"""
    lh = 18
    hh = h or (len(lines) * lh + 14 + (20 if title else 0))
    r(x, y, w, hh, fill, stroke)
    yy = y + 20
    if title:
        t(x + 12, yy, title, 13, tcol or stroke, 'start', 'bold')
        yy += 20
    for s, mono, col in lines:
        t(x + 12, yy, s, 11.8 if mono else 12.5, col or INK, mono=mono)
        yy += lh
    return y + hh


# ---------------------------------------------------------------------------------------------
def part1(y):
    section(y, '1', '同一行 mt7601u_read32()，换一个栈就读错',
            'uint8 data[4] 是局部变量，在“调用它的线程”的内核栈上；dwc2 的 control() 直接把它当 DMA 目标：'
            'HCDMA = 0xC0000000 | V2P(data)')
    y += 40
    # the shared code at the top
    r(450, y, 600, 96, GRAY_BG, MUTED)
    t(462, y + 20, 'mt7601u.c:367  两种情况跑的是同一段代码', 12.5, MUTED, weight='bold')
    code = ['uint8 data[4];                       // 栈上',
            'udev->ops->control(udev, 0xc0, MT_VEND_MULTI_READ,',
            '                   0, reg, data, 4); // dwc2 → control()',
            '*value = data[0] | data[1]<<8 | ...;']
    for i, s in enumerate(code):
        t(462, y + 40 + i * 15, s, 11.5, INK, mono=True)
    yb = y + 96
    LX, RX, CW = 40, 770, 690
    arrow([(600, yb), (600, yb + 14), (LX + CW / 2, yb + 14), (LX + CW / 2, yb + 30)], GREEN, dot=False)
    arrow([(900, yb), (900, yb + 14), (RX + CW / 2, yb + 14), (RX + CW / 2, yb + 30)], RED, dot=False)
    y = yb + 34

    L = [
        ('谁在调用：main() → do_initcalls() → late_initcall("mt7601u")', False, None),
        ('          → usb_register_driver → bind → mt7601u_probe()', False, None),
        ('（网卡开机前就插着；probe 里的 set_channel(1) 也在这里）', False, MUTED),
    ]
    R = [
        ('谁在调用（任意一个）：', False, None),
        ('· dwc2_hub_wq 的 kworker：热插拔 reprobe → dwc2_init → probe', False, None),
        ('· mt7601u_wq 的 kworker：state_worker / napi → set_channel', False, None),
        ('· /bin/wifi 的 sys_wifi_connect → mt7601u_connect', False, None),
    ]
    h = 4 * 18 + 14 + 20
    step_box(LX, y, CW, L, GREEN_BG, GREEN, h, '情况 A：开机栈（能读对）')
    step_box(RX, y, CW, R, RED_BG, RED, h, '情况 B：kworker / 进程的内核栈（读错）')
    y += h + 10

    rowsL = [
        ('data 的虚拟地址', 'stack0 + …  ≈ 0xffffff80000xxxxx', '在内核镜像里（entry.S：ldr x0, =stack0），属于线性映射'),
        ('V2P(a) = a − KERNBASE', '0x000xxxxx', '✓ 就是 data 真实所在的物理地址'),
        ('DWC2_DMA_BUS', '0xC0000000 | 0x000xxxxx', '总线别名 0xC000_0000 = SDRAM 从 0 开始（不经 L2）'),
        ('设备回的 4 字节写到', 'data[] 本身', '✓ 读到 ASIC=76010001  MAC=76010500'),
    ]
    rowsR = [
        ('data 的虚拟地址', 'KSTACK(slot) + … = 0xffffffbfffffe000 − slot·0x2000',
         'MAXVA − (slot+1)·8 KiB：内核栈区，不在线性映射里'),
        ('V2P(a) = a − KERNBASE', '0x3f_ffff_e000 − slot·0x2000', '✗ 约 256 GiB，根本不是物理地址'),
        ('DWC2_DMA_BUS', '(uint32) 截断 → 0xFFFF_E000 | 0xC000_0000', '高位被丢掉，低 32 位全是 1 开头'),
        ('设备回的 4 字节写到', 'SDRAM 0x3FFF_E000 − slot·0x2000', '✗ 1 GiB 顶端（VideoCore）；data[] 原封不动'),
    ]
    rh = 52
    for i in range(4):
        yy = y + i * (rh + 6)
        for (X, rows, col, bg) in ((LX, rowsL, GREEN, '#fff'), (RX, rowsR, RED, '#fff')):
            k, v, n = rows[i]
            r(X, yy, CW, rh, bg, col, sw=1.1)
            t(X + 12, yy + 21, k, 12, MUTED)
            t(X + 190, yy + 21, v, 12, INK, mono=True, weight='bold')
            t(X + 190, yy + 41, n, 12, col if i in (1, 3) else MUTED)
            if i < 3:
                arrow([(X + 95, yy + rh), (X + 95, yy + rh + 6)], col, sw=1.3, dot=False)
    y += 4 * (rh + 6) + 4
    t(LX, y + 14, '结果：probe 成功，固件上传、寄存器表、切到 ch1 都成功（日志里的 ch1 能收到 beacon）', 12.5, GREEN,
      weight='bold')
    t(RX, y + 14, '结果：data[] 里是栈上的旧字节（例如 0x1b），control() 仍返回 0，驱动当成真值用', 12.5, RED,
      weight='bold')
    return y + 30


# ---------------------------------------------------------------------------------------------
def part2(y):
    section(y, '2', '地址图：页表把 KSTACK 映射到真正的栈页，V2P() 却算到了 VideoCore 的内存',
            '图不按比例：内核虚拟地址空间 256 GiB，SDRAM 1 GiB；“ARM / VideoCore 分界”由 config.txt 的 gpu_mem 决定（DTB 里报告）')
    y += 44
    X0, X1 = 150, 1450
    # kernel VA bar
    t(40, y + 28, '内核虚拟地址', 13, INK, weight='bold')
    t(40, y + 46, 'TTBR1', 11.5, MUTED, mono=True)
    bh = 46
    segs = [
        (X0, 560, BLUE_BG, BLUE, '线性映射 [KERNBASE, +1 GiB)', '内核镜像（stack0、ctrl_buf、ctrl_bounce）· kalloc 的页'),
        (560, 1170, '#fff', MUTED, '没有映射（约 255 GiB）', ''),
        (1170, X1, ORA_BG, ORA, 'KSTACK 区（靠近 MAXVA）', '每个 proc / kworker 的内核栈 + 保护页'),
    ]
    for a, b, bg, col, s1, s2 in segs:
        r(a, y, b - a, bh, bg, col, rx=3, dash=(bg == '#fff'))
        t((a + b) / 2, y + 19, s1, 12.5, col, 'middle', 'bold')
        if s2:
            t((a + b) / 2, y + 37, s2, 11.3, MUTED, 'middle')
    t(X0, y - 6, '0xffffff8000000000 = KERNBASE', 11, MUTED, mono=True)
    t(X1, y - 6, 'MAXVA = 0xffffffc000000000', 11, MUTED, 'end', mono=True)
    # stack0 and KSTACK markers
    sx, kx = 250, 1330
    r(sx - 34, y + bh - 2, 68, 14, GREEN, GREEN, rx=2)
    t(sx, y + bh + 9, 'stack0', 10.5, '#fff', 'middle', mono=True)
    r(kx - 60, y + bh - 2, 120, 14, RED, RED, rx=2)
    t(kx, y + bh + 9, 'kworker 栈 data[4]', 10, '#fff', 'middle')

    # SDRAM bar
    y2 = y + 250
    t(40, y2 + 24, 'SDRAM 物理', 13, INK, weight='bold')
    t(40, y2 + 42, '= DWC2 总线', 11.5, MUTED)
    t(40, y2 + 58, '0xC000_0000+', 11.5, MUTED, mono=True)
    split = 1100
    hot = (1404, X1 - 4)
    r(X0, y2, split - X0, bh, GREEN_BG, GREEN, rx=3)
    t((X0 + split) / 2, y2 + 19, 'ARM 内存（kalloc / 内核镜像）', 12.5, GREEN, 'middle', 'bold')
    t((X0 + split) / 2, y2 + 37, '0x0000_0000 起，到 gpu_mem 分界为止', 11.3, MUTED, 'middle')
    r(split, y2, X1 - split, bh, PUR_BG, PUR, rx=3)
    t((split + hot[0]) / 2, y2 + 19, 'VideoCore 的内存（gpu_mem）', 12.5, PUR, 'middle', 'bold')
    t((split + hot[0]) / 2, y2 + 37, '固件代码 / 堆 / 显存，ARM 不该碰', 11.3, MUTED, 'middle')
    t(X0, y2 + bh + 16, '0x0000_0000', 11, MUTED, mono=True)
    t(X1, y2 + bh + 16, '0x3FFF_FFFF (1 GiB)', 11, MUTED, 'end', mono=True)
    r(hot[0], y2 + 3, hot[1] - hot[0], bh - 6, RED, RED, rx=2)
    t(X1, y2 + bh + 32, '红块 0x3FFE_0000–0x3FFF_FFFF：错误 DMA 的落点', 11, RED, 'end', weight='bold')

    # arrows
    real_page = 930
    r(real_page - 50, y2 + 3, 100, bh - 6, '#fff', ORA, rx=2, dash=True)
    t(real_page, y2 + 27, '真正的栈页', 11, ORA, 'middle')
    # boot stack: V2P right
    arrow([(sx, y + bh + 12), (sx, y2 - 2)], GREEN, sw=2)
    bg_label(sx + 8, y + 118, 'V2P(a) = a − KERNBASE', GREEN, 11.5, 'start', mono=True)
    bg_label(sx + 8, y + 136, '✓ = 页表给的物理地址', GREEN, 11.5, 'start')
    bg_label(sx + 8, y + 154, 'DMA 写进 data[]', GREEN, 11.5, 'start')
    # KSTACK: page table -> real page (dashed orange)
    arrow([(kx - 30, y + bh + 12), (kx - 30, y + 110), (real_page, y + 110), (real_page, y2 - 2)], ORA, sw=1.6,
          dash=True)
    bg_label((kx + real_page) / 2 - 40, y + 104, 'CPU 走页表：alloc_kstack() 映射的 kalloc 页——data[] 实际在这里，CPU 读它',
             ORA, 11.5)
    # KSTACK: V2P -> top of SDRAM (red)
    arrow([(kx + 30, y + bh + 12), (kx + 30, y + 160), ((hot[0] + hot[1]) / 2, y + 160),
           ((hot[0] + hot[1]) / 2, y2 - 2)], RED, sw=2.2)
    bg_label(kx + 40, y + 154, 'DMA 用 V2P()：', RED, 11.5, 'end')
    bg_label(kx - 76, y + 180, '0x3f_ffff_xxxx → (uint32) 0xFFFF_xxxx → SDRAM 0x3FFF_xxxx', RED, 11.5, 'middle',
             mono=True)
    bg_label(kx - 76, y + 198, '设备回的 4 字节被写进 VideoCore 的内存', RED, 11.5, 'middle', weight='bold')
    return y2 + bh + 60


# ---------------------------------------------------------------------------------------------
def part3(y):
    section(y, '3', '用户看到的三种现象，都是这一个原因',
            '每次寄存器读都是一次 ch0 控制传输（SETUP / DATA IN 4 字节 / STATUS），读错的同时也往 VideoCore 的内存写了 4 字节')
    y += 44
    CW, gap = 460, 15
    xs = [40, 40 + CW + gap, 40 + 2 * (CW + gap)]
    cols = [
        (ORA, ORA_BG, '① 开机后再插：probe 失败', [
            ('dwc2_hub_event_worker  （dwc2_hub_wq）', True, None),
            ('  → dwc2_init → usb_device_register', True, None),
            ('  → bind → mt7601u_probe', True, None),
            ('  → read32(ASIC_VERSION), read32(MAC_CSR0)', True, None),
            ('两次都读到同一个栈位置的旧值：', False, None),
            ('mt7601u: ASIC mismatch asic=1b mac=1b', True, RED),
            ('probe 返回 -1，没有 wlan1。只读了 2 次，', False, MUTED),
            ('VideoCore 内存只被写了 8 字节，不一定会复位。', False, MUTED),
        ]),
        (YEL, YEL_BG, '② 开机前插着：切信道失败', [
            ('mt7601u_wq kworker / sys_wifi_connect', True, None),
            ('  → mt7601u_set_channel', True, None),
            ('  → rf_write / bbp_write', True, None),
            ('  → poll32(…_CSR_CFG, KICK/BUSY 清零)', True, None),
            ('  → read32 × 最多 100 / 1000 次', True, None),
            ('旧值里 KICK 位是 1 → 轮询全部超时：', False, None),
            ('mt7601u: channel switch to 3 failed', True, RED),
            ('只有 probe 时在开机栈上切的 ch1 是对的。', False, MUTED),
        ]),
        (RED, RED_BG, '③ 不断重启（推断）', [
            ('一次 set_channel = 7 次 rf_write + 3 次 bbp_write', False, None),
            ('每次前后各轮询一遍 → 最坏上千次控制读', False, None),
            ('每次读都往 SDRAM 0x3FFF_xxxx 写 4 字节', False, None),
            ('退回板载 Wi-Fi 后，状态机还在切信道：', False, None),
            ('mt7601u: channel switch to 5 failed', True, RED),
            ('VideoCore 固件的代码/数据被写坏 → 整板复位', False, RED),
            ('日志在 brcmfmac 关联中途中断，没有 panic，', False, MUTED),
            ('像硬件复位，不像内核崩溃。', False, MUTED),
        ]),
    ]
    h = 8 * 18 + 14 + 20
    for x, (col, bg, title, lines) in zip(xs, cols):
        step_box(x, y, CW, lines, bg, col, h, title, col)
    return y + h + 20


# ---------------------------------------------------------------------------------------------
def part4(y):
    section(y, '4', '修复 6276a4d：control() 先检查缓冲区，不能直接 DMA 就走 ctrl_bounce',
            '只改 dwc2.c；驱动不用改。dwc2 自己的 ctrl_buf、usbnet 的 usbnet_ctrl_buf 是对齐的静态数组，照旧直接 DMA')
    y += 76
    # flow
    r(40, y, 250, 60, GRAY_BG, MUTED)
    t(52, y + 22, 'control(addr, …, data, len)', 12, INK, mono=True, weight='bold')
    t(52, y + 44, 'data 可能在任何栈上', 12, MUTED)
    dx = 330
    o.append(f'<polygon points="{dx},{y + 30} {dx + 150},{y - 6} {dx + 300},{y + 30} {dx + 150},{y + 66}" '
             f'fill="{BLUE_BG}" stroke="{BLUE}" stroke-width="1.3"/>')
    t(dx + 150, y + 22, 'dwc2_dma_safe(data, len)?', 12, BLUE, 'middle', mono=True, weight='bold')
    t(dx + 150, y + 42, '线性映射 1 GiB 内 且 64 字节对齐', 11.3, MUTED, 'middle')
    arrow([(290, y + 30), (dx - 2, y + 30)], INK, dot=False)
    # yes
    r(720, y - 30, 330, 48, GREEN_BG, GREEN)
    t(732, y - 10, '是：直接 DMA 到 data', 12.5, GREEN, weight='bold')
    t(732, y + 9, 'ctrl_buf / usbnet_ctrl_buf / 开机栈', 11.5, MUTED)
    arrow([(dx + 300, y + 30), (690, y + 30), (690, y - 6), (718, y - 6)], GREEN, dot=False)
    bg_label(670, y + 22, '是', GREEN, 11.5)
    # no
    r(720, y + 44, 330, 66, RED_BG, RED)
    t(732, y + 64, '否：DMA 到 ctrl_bounce[512]', 12.5, RED, weight='bold')
    t(732, y + 83, 'IN 方向传完再 memmove 回 data', 11.5, MUTED)
    t(732, y + 101, 'len > 512 就报错返回 -1', 11.5, MUTED)
    arrow([(dx + 150, y + 66), (dx + 150, y + 77), (718, y + 77)], RED, dot=False)
    bg_label(dx + 190, y + 90, '否（kworker / 进程栈）', RED, 11.5, 'start')
    # result
    r(1090, y - 30, 370, 140, '#fff', BLUE)
    t(1102, y - 8, '修好后预期（真机待验证）', 13, BLUE, weight='bold')
    for i, s in enumerate(['热插拔 probe：ASIC=7601xxxx，开始加载固件',
                           'set_channel 的轮询读到真值，不再超时',
                           '“tuning to AP channel …” 之后进入认证/握手',
                           '不再往 0x3FFE_0000+ 写 → 不该再复位',
                           '（ch0 仍无锁，热插拔时并发控制传输是旧问题）']):
        t(1102, y + 16 + i * 19, s, 12, MUTED if i == 4 else INK)
    y += 132

    # comparison table
    heads = ['', '数据阶段的 DMA 目标', '栈地址经 V2P() 对不对', '结果']
    rows = [
        ('tiny210（EHCI control_qh）', '总是先进 ctrl_buf[1024]，再 memmove', '对：KERNBASE = 0，kstack = kalloc 的页',
         '驱动同样传栈数组，从没出事', GREEN),
        ('rpi3 dwc2（修复前）', '调用者的 data，直接 DMA', '错：KSTACK 区不在线性映射里',
         'ASIC mismatch / 切信道失败 / 复位', RED),
        ('rpi3 dwc2（6276a4d）', '不安全时走 ctrl_bounce[512]', '不再拿栈地址去 DMA',
         '和 tiny210 一样稳', BLUE),
        ('Linux', 'usb_hcd_map_urb_for_dma 拒绝栈上缓冲区', '“transfer buffer is on stack”',
         'mt7601u 用 kmalloc 的 dev->vend_buf', PUR),
    ]
    cx = [40, 290, 650, 1010, 1460]
    rh = 32
    for j, hd in enumerate(heads):
        t(cx[j] + 10, y + 20, hd, 12.5, INK, weight='bold')
    o.append(f'<line x1="40" y1="{y + 28}" x2="1460" y2="{y + 28}" stroke="{MUTED}" stroke-width="1"/>')
    for i, row in enumerate(rows):
        yy = y + 30 + i * rh
        col = row[4]
        if i % 2 == 0:
            o.append(f'<rect x="40" y="{yy}" width="1420" height="{rh}" fill="{GRAY_BG}"/>')
        for j in range(4):
            t(cx[j] + 10, yy + 21, row[j], 12, col if j in (0, 3) else INK, weight='bold' if j == 0 else 'normal')
    return y + 30 + len(rows) * rh + 20


def main():
    o.clear()
    t(W / 2, 32, 'USB Wi-Fi（MT7601U）为什么读错寄存器、还会让整板重启：栈上的缓冲区被 DMA 到了 VideoCore 的内存',
      19, INK, 'middle', 'bold')
    t(W / 2, 56, '源码 kernel/drivers/net/wireless/mt7601u.c、kernel/drivers/usb/host/dwc2.c、kernel/memlayout.h、'
      'kernel/core/proc.c；对照 tiny210 的 ehci-hcd.c；修复提交 6276a4d', 12.5, MUTED, 'middle')
    y = part1(100)
    y = part2(y + 20)
    y = part3(y + 10)
    y = part4(y + 10)
    H = int(y + 10)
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
