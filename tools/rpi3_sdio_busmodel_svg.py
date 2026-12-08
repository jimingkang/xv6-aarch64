#!/usr/bin/env python3
"""The rpi3 on-board Wi-Fi seen through the bus / driver model: three layers
of device + driver, each matched by its own bus, talking only through an ops
table; the probe chain on the left, receive and transmit data flow on the
right.

  python3 tools/rpi3_sdio_busmodel_svg.py  ->  doc/readme/rpi3/images/sdio-wifi-bus-model.svg
"""
import os, sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from rpi3_sdio_wifi_svg import Svg, C, OUT  # noqa: E402

W = 1500


def path(s, d, col, sw=1.6, dash=False):
    da = ' stroke-dasharray="6 4"' if dash else ''
    s.o(f'<path d="{d}" fill="none" stroke="{col}" stroke-width="{sw}"{da} marker-end="url(#ar)"/>')


def box(s, x, y, w, h, title, lines, col, fill, tsize=13, size=11.5, mono_from=0):
    s.rect(x, y, w, h, fill=fill, stroke=col, sw=1.4, rx=6)
    s.text(x + 10, y + 19, title, size=tsize, fill=col, weight='bold')
    for i, l in enumerate(lines):
        s.text(x + 10, y + 38 + i * 16, l, size=size, mono=i >= mono_from and l[:1].isascii(), fill='#222')


def band(s, y, h, name, sub, col, fill):
    s.rect(300, y, 712, h, fill=fill, stroke=col, sw=2, rx=10, op=0.55)
    s.text(314, y + 22, name, size=14.5, fill=col, weight='bold')
    s.text(1000, y + 22, sub, size=11.5, fill=C['gray'], anchor='end')


def main():
    s = Svg(W)
    s.text(20, 32, '总线驱动模型看 Wi-Fi：三层「设备 + 驱动」，每层一条总线匹配，层间只走 ops 表', size=19, weight='bold', fill='#111')
    s.text(20, 54, '下一层的 device 由上一层的 probe 创建，再交给下一条总线匹配驱动。'
           '收包：中断自下往上只是「通知」，搬数据由上层往下调用；发包：一路往下调用。', size=12, fill=C['gray'])

    # ---------------------------------------------------------------- center
    s.rect(300, 72, 712, 58, fill='#fff', stroke='#888', sw=1.2, rx=8)
    s.text(314, 94, '用户进程 / 协议栈', size=13.5, weight='bold', fill='#333')
    s.text(314, 116, '/bin/wifi → wifi_connect    net.c: arp_rx · ip_rx → tcp_rx / udp_rx · net_dhcp_dev · tcp_send',
           size=11.5, mono=True)

    L3, L2, L1, HW = 162, 352, 560, 768
    # layer 3
    band(s, L3, 150, '第 3 层  net 子系统（kernel/net/net.c）', '绑定③ net_bus 无 match，register_netdev 即绑定', C['purple'], C['lpur'])
    box(s, 314, L3 + 36, 214, 100, 'device：net_device', ['wlan0（dev.bus = net_bus）', 'mac · mtu · ip_addr', 'priv → brcmf_bus_state', 'parent → sdio0:1（F1）'],
        C['purple'], '#fff')
    box(s, 540, L3 + 36, 214, 100, 'driver：brcmfmac 自己填', ['.ops  = &brcmf_netdev_ops', '.priv = bus（= F1 的', '        driver_data）', 'brcmfmac.c:2147–2153'], C['purple'], '#fff')
    box(s, 766, L3 + 36, 234, 100, '接口：net_device_ops', ['.start_xmit = brcmfmac_xmit', '.poll  = brcmfmac_poll_device',
                                                      '上行：net_rx_dev(dev, frame)'], C['purple'], '#fff')
    # layer 2
    band(s, L2, 170, '第 2 层  sdio_bus（mmc/core/sdio.c，总线核心）',
         '绑定② .match = sdio_match  .probe = sdio_probe', C['blue'], C['lblue'])
    box(s, 314, L2 + 36, 214, 122, 'device：sdio_func', ['sdio0:1  F1 backplane', 'sdio0:2  F2 帧 FIFO',
                                                       'vendor 0x02d0', 'device 0xa9a6（43455）', '枚举时 device_register'],
        C['blue'], '#fff')
    box(s, 540, L2 + 36, 214, 122, 'driver：sdio_driver brcmfmac', ['.id_table = brcmf_ids', '  43430 / 43455, F1',
                                                                  '.probe  = brcmf_probe', '.remove = brcmf_remove',
                                                                  'brcmfmac.c:2648'], C['blue'], '#fff')
    box(s, 766, L2 + 36, 234, 122, '往下用：sdio.c 的 API', ['sdio_cmd52(func, rw, addr)', 'sdio_cmd53 / sdio_rw',
                                                        '  整块→块模式，零头→字节模式', 'enable_func · set_block_size',
                                                        'sdio_claim_irq'], C['blue'], '#fff')
    # layer 1
    band(s, L1, 170, '第 1 层  platform_bus（主机控制器）', '绑定① 按名字匹配 "bcm2837-arasan-sdio"', C['teal'], C['lteal'])
    box(s, 314, L1 + 36, 214, 122, 'device：platform', ['bcm2837-arasan-sdio', 'MMIO 0x3f300000（EMMC）', 'GPIO34–39 · mailbox',
                                                       'IRQ 62（SDIO_IRQ）'], C['teal'], '#fff')
    box(s, 540, L1 + 36, 214, 122, 'driver：arasan_sdio.c', ['.probe = arasan_probe', '  GPIO、复位、400 kHz', '  mmc_add_host()',
                                                           '    → sdio_scan_host', '中断：arasan_sdio_irq'], C['teal'], '#fff')
    box(s, 766, L1 + 36, 234, 122, '往上提供：mmc_host_ops', ['.request      一条命令+数据', '.set_clock    400k/25M/50M',
                                                         '.set_bus_width 1/4-bit', '寄存器：ARG1 CMDTM RESP0',
                                                         '  BLKSIZECNT DATA INTERRUPT'], C['teal'], '#fff')
    # hardware
    s.rect(300, HW, 712, 92, fill=C['lgreen'], stroke=C['green'], sw=2, rx=10)
    s.text(314, HW + 22, '硬件', size=14.5, fill=C['green'], weight='bold')
    hw = [('Arasan EMMC', '0x3f300000', 314), ('CLK/CMD/DAT0–3', 'GPIO34–39', 488), ('CYW43455', 'F0 · F1 · F2', 662),
          ('CR4 固件 → 空口', '802.11 → AP', 836)]
    for i, (a, b, x) in enumerate(hw):
        s.rect(x, HW + 34, 160, 48, fill='#fff', stroke=C['green'], rx=6)
        s.text(x + 80, HW + 54, a, size=12.5, anchor='middle', weight='bold')
        s.text(x + 80, HW + 72, b, size=11, anchor='middle', fill=C['gray'], mono=True)
        if i < 3:
            s.line(x + 160, HW + 58, x + 174, HW + 58, col=C['green'])

    # inter-layer arrows (creation)
    for y0, y1, lab in ((L2 + 8, L3 + 150, '③ register_netdev(wlan0)'), (L1 + 8, L2 + 170, 'device_register(sdio0:N) → ②'),
                        (HW + 4, L1 + 170, '芯片被 CMD5 枚举到')):
        s.line(420, y0, 420, y1 + 2, col='#444', sw=1.6)
        s.text(428, (y0 + y1) / 2 + 4, lab, size=11.5, fill='#444', mono=lab[0].isascii())
    for y0, y1, lab in ((L3 + 150, L2, 'ops->start_xmit / poll'), (L2 + 170, L1, 'host->ops->request'),
                        (L1 + 170, HW, 'wr()/rd() 寄存器')):
        s.line(880, y0 + 2, 880, y1 - 2, col='#444', sw=1.6)
        s.text(888, (y0 + y1) / 2 + 4, lab, size=11.5, fill='#444', mono=lab[0].isascii())

    # ------------------------------------------------------------ left: probe
    s.text(20, 92, '启动：两次总线匹配 + 一次注册', size=14, weight='bold', fill='#111')
    G = '#666'
    steps = [
        ('main.c:68 先建总线', 'sdio_bus_init(): bus_register\n(&mmc_bus) · (&sdio_bus)', G, ''),
        ('initcall order 1', 'platform_device_register\nplatform_driver_register', C['teal'], ''),
        ('platform_bus 按名字匹配', 'arasan_probe()\nGPIO · 复位 · 400 kHz', C['teal'], '绑定①'),
        ('mmc_add_host', 'host、card 挂 mmc_bus\nsdio_scan_host: CMD5/3/7 · CIS', C['blue'], ''),
        ('device_register(sdio0:N)', 'F1/F2 挂到 sdio_bus\n02d0:a9a6（sdio.c:693）', C['blue'], ''),
        ('initcall late 2', 'sdio_register_driver\n(&brcmf_driver)', C['blue'], ''),
        ('sdio_match 命中 F1', 'brcmf_ids → brcmf_probe(F1)\nF1.driver_data = bus', C['blue'], '绑定②'),
        ('brcmf_probe 中段', '下载固件 · NVRAM · F2 ready\nBCDC 读 MAC · C_UP', C['purple'], ''),
        ('register_netdev(wlan0)', 'ops · priv=bus · parent=F1\nnet_bus 无 match，填好即绑定', C['purple'], '绑定③'),
        ('打开卡中断', 'claim_irq · napi_enable\nIRQ 62 → brcmf0_wq，可收发', C['purple'], ''),
    ]
    y = 102
    for i, (h, b, col, tag) in enumerate(steps):
        s.rect(20, y, 266, 66, fill='#fff', stroke=col, sw=2.4 if tag else 1.3, rx=6)
        s.o(f'<circle cx="36" cy="{y + 16}" r="9" fill="{col}"/>')
        s.text(36, y + 20, str(i), size=10.5, fill='#fff', anchor='middle', weight='bold')
        s.text(52, y + 20, h, size=12, weight='bold', fill=col, mono=h[:1].isascii() and ' ' not in h[:8])
        if tag:
            s.rect(226, y + 6, 52, 20, fill=col, stroke=col, rx=10)
            s.text(252, y + 20, tag, size=11, fill='#fff', anchor='middle', weight='bold')
        for j, ln in enumerate(b.split('\n')):
            s.text(30, y + 38 + j * 16, ln, size=11, mono=ln[:1].isascii())
        if i < len(steps) - 1:
            s.line(153, y + 66, 153, y + 74, col='#666')
        y += 76

    # ----------------------------------------------------------- right: flows
    def lane(x, title, col, items, notes):
        s.text(x + 110, 92, title, size=14, weight='bold', fill=col, anchor='middle')
        for (yy, h, head, lines) in items:
            s.rect(x, yy, 220, h, fill='#fff', stroke=col, sw=1.4, rx=6)
            s.text(x + 10, yy + 18, head, size=12, weight='bold', fill=col)
            for j, ln in enumerate(lines):
                s.text(x + 10, yy + 36 + j * 15.5, ln, size=11, mono=ln[:1].isascii())
        for (x1, y1, x2, y2, dash, c) in notes:
            path(s, f'M{x1},{y1} L{x2},{y2}', c, 2, dash)

    rx = 1030
    lane(rx, '收包 RX', C['red'], [
        (104, 62, '5  协议栈', ['ip_rx → tcp_rx / udp_rx', '可能马上回 ACK → TX']),
        (L3 + 30, 90, '4  net_rx_dev(wlan0)', ['放掉 bus->lock 后交上去', 'ch2 去掉 BDC 头', '= 以太网帧']),
        (L2 + 20, 136, '3  brcmf_napi_poll', ['（brcmf0_wq，可睡眠）', '往下调：', 'sdio_cmd52(CCCR 0x05)', 'sdio_rw(F1 INTSTATUS)',
                                            'sdio_rw(F2 帧)', 'SDPCM ch0/ch1/ch2 分流']),
        (L1 + 24, 120, '2  arasan_sdio_irq', ['（IRQ 62，中断上下文）', '只碰自己的寄存器：', '关卡中断 EN/MASK',
                                            '回调 brcmfmac_sdio_irq', '→ napi_schedule']),
        (HW + 8, 76, '1  帧到达', ['F2 FIFO 有帧', 'INTSTATUS bit6', '→ 拉低 DAT1']),
    ], [(rx + 110, HW + 8, rx + 110, L1 + 146, True, C['red']),
        (rx + 110, L1 + 24, rx + 110, L2 + 158, True, C['red']),
        (rx + 110, L2 + 20, rx + 110, L3 + 122, False, C['red']),
        (rx + 110, L3 + 30, rx + 110, 168, False, C['red'])])
    s.text(rx + 118, L1 + 10, '通知（虚线）', size=10.5, fill=C['red'])
    # downward reads from NAPI
    path(s, f'M{rx},{L2 + 100} C {rx - 22},{L2 + 160} {rx - 22},{L1 + 60} {1004},{L1 + 100}', C['red'], 1.6)

    tx = 1262
    lane(tx, '发包 TX', C['purple'], [
        (104, 62, '1  协议栈', ['tcp_send → net_output_path', '路由 + ARP → netdev_xmit_on']),
        (L3 + 30, 90, '2  ops->start_xmit', ['= brcmfmac_xmit', '调用者上下文', '（定时器 / write / NAPI）']),
        (L2 + 20, 136, '3  brcmfmac', ['🔒 bus->lock', 'BDC 头 + SDPCM 头', '  ch2, seq = tx_seq++', '信用 tx_max − tx_seq > 0',
                                    'sdio_rw(F2, W)', '整块 + 零头']),
        (L1 + 24, 120, '4  host->ops->request', ['BLKSIZECNT / ARG1', 'CMDTM = CMD53 写', 'CPU PIO 写 DATA 口',
                                                '等 DATA_DONE']),
        (HW + 8, 76, '5  DAT0–3 → F2', ['固件加 802.11 头', 'AES 加密 → 空口']),
    ], [(tx + 110, 166, tx + 110, L3 + 28, False, C['purple']),
        (tx + 110, L3 + 120, tx + 110, L2 + 18, False, C['purple']),
        (tx + 110, L2 + 156, tx + 110, L1 + 22, False, C['purple']),
        (tx + 110, L1 + 144, tx + 110, HW + 6, False, C['purple'])])

    # ------------------------------------------------------------- bottom notes
    y = HW + 112
    s.rect(20, y, 1462, 118, fill='#fff', stroke='#bbb', rx=8)
    s.text(36, y + 24, '这样分层的好处（对照遇到过的问题）', size=14, weight='bold', fill='#111')
    notes = [
        ('换控制器不动上层：', '第 1 层只要实现 mmc_host_ops；块模式、50 MHz 在 sdio.c / Arasan 层，brcmfmac 只调 sdio_rw。'),
        ('换芯片不动下层：', 'brcmf_ids 同时有 43430（Pi 3B）和 43455（3B+），sdio_bus 按 ID 匹配到同一个驱动。'),
        ('问题按层定位：', '伪中断 → 第 1 层卡中断开关；固件末尾校验 → 第 2 层 backplane 32 位访问；DHCP 忙轮询 → 第 2/3 层之间的 ops->poll。'),
        ('别混两套「SD」：', 'microSD 是另一个 platform 设备 SDHOST（sdhost.c / sd.c），当块设备挂 FAT32，不进 sdio_bus，也不被 sdio_scan_host 枚举。'),
    ]
    for i, (h, t) in enumerate(notes):
        s.text(36, y + 48 + i * 18, h, size=12, weight='bold', fill=C['blue'])
        s.text(170, y + 48 + i * 18, t, size=12)
    s.save(os.path.join(OUT, 'sdio-wifi-bus-model.svg'), y + 134)


if __name__ == '__main__':
    main()
