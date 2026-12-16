#!/usr/bin/env python3
"""Mouse-receiver hotplug on the Pi 3B+: one card per step (function chain, board log) with a
clickable step-through panel -- DWC2 registers, hub / receiver state, and every packet on the wire.

Same panels as tools/rpi3_usbkbd_comm_steps_anim.py, relabelled for a full-speed device
(rpi3_usbkbd_reg_steps.Panel(dev=MOUSE_DEV)).  Packets come from usbmouse_hotplug_pk.py.

Sources: doc/readme/rpi3/logs/pi3bplus-hotplug-logitech.log (plug, P<line>),
         doc/readme/rpi3/logs/pi3bplus-hotplug-logitech-unplug.log (U<line>),
         the hub's bytes from pi3bplus-usbkbd-bytes-trace2.log (same LAN7515 hub),
         the request sequence and register writes from kernel/drivers/usb/host/dwc2.c.
The default build that printed the hotplug log does not print the bytes the receiver returned:
those are ?? in the packets.

    python3 tools/usbmouse_hotplug_anim.py
    -> doc/readme/rpi3/images/usbmouse-hotplug-anim.svg
       (the animation is JavaScript inside the SVG: open the .svg itself in a browser)
"""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import rpi3_usbkbd_comm_steps_anim as cs  # noqa: E402
import rpi3_usbkbd_reg_steps as rs  # noqa: E402
from rpi3_usbkbd_reg_steps import (BLUE, BLUE_S, GREEN_S, GREY_S, ORANGE_S, PURP, PURP_S, RED, RED_L, YEL, YEL_S)  # noqa: E402
from usbmouse_hotplug_pk import (H, SEP, fs_in, hcchar, hctsiz, hub_ctl, hub_irq_in, sig, sp_in, sp_out0,  # noqa: E402
                                 sp_setup, fspl, tok)

ROOT = cs.ROOT
IMG = cs.IMG
W, CX, CW, PX = cs.W, cs.CX, cs.CW, cs.PX
B_, G_, P_, R_, O_ = BLUE_S, GREEN_S, PURP_S, RED, ORANGE_S


def _read(name):
    p = os.path.join(ROOT, 'doc/readme/rpi3/logs', name)
    return [l.rstrip('\n') for l in open(p, encoding='utf-8')]


LOGP = _read('pi3bplus-hotplug-logitech.log')
LOGU = _read('pi3bplus-hotplug-logitech-unplug.log')


def logs(*specs):
    """('P', 20) or ('P', 20, 33) or ('U', 1, 2) -> lines prefixed with their source and number"""
    out = []
    for sp in specs:
        src, a = sp[0], sp[1]
        b = sp[2] if len(sp) > 2 else a
        L = LOGP if src == 'P' else LOGU
        out += [f'{src}{i:<3} {L[i - 1]}' for i in range(a, b + 1)]
    return out


MOUSE_DEV = dict(
    sw=[('kmod', 'kmod 工作队列', 'request_module → 读 .ko', YEL, YEL_S),
        ('ukwq', 'usbkbd_wq / usbmouse_wq', 'rx_work · probe', BLUE, BLUE_S),
        ('kw', 'dwc2_hub_wq', 'hub_event · retry · urb_work', BLUE, BLUE_S),
        ('irq', 'IRQ 9 顶半部', 'dwc2_irq', RED_L, RED),
        ('usb', 'usb.c / 设备核心', 'match · probe · unregister', PURP, PURP_S),
        ('boot', 'dwc2_init（在 hub_wq 上）', 'control() · channel_xfer()', BLUE, BLUE_S)],
    hub_rows=[('hstate', 'Hub 设备状态 / 地址'), ('bitmap', '状态位图 · 连接位图'), ('portst', '口 3 wPortStatus'),
              ('portch', '口 3 wPortChange'), ('tt', 'TT 缓冲')],
    hub_dy=24, hub_h=21,
    hub_title='LAN7515 内的 Hub 424:2514（地址 1，高速）',
    hub_notes=['Status b0 连接 b1 使能 b4 复位中 b8 供电 b9 低速 b10 高速', 'Change b0 C_CONNECTION b4 C_RESET；位图 bit n = 口 n'],
    wire_notes=['接收器是全速设备（12 Mb/s）：DWC2 仍不', '直接跟它说话，事务先交给 Hub 的 TT', '（SSPLIT，令牌里 S = 0 全速），TT 在全速线',
                '上自己去问接收器，主机再用 CSPLIT 取结果'],
    pair_label='全速 D+/D− 12 Mb/s（口 3 ↔ 接收器）',
    dev_title='罗技接收器 46d:c534（全速，芯片内部状态）',
    dev_rows=[('state', '设备状态'), ('addr', '地址'), ('mps0', 'EP0 最大包'), ('cfg', '当前配置'),
              ('if0', '接口 0 · boot 键盘'), ('if1', '接口 1 · boot 鼠标'), ('desc', '已读描述符'), ('ep1', '中断 IN')],
    report_label='dwc2_hub_status（ch7 位图）')

# ------------------------------------------------------------------ register helpers
HUB_SET = hcchar(1, 64)                 # ch0 SETUP / OUT to the hub at address 1
HUB_IN = hcchar(1, 64, din=True)
CH7 = '0x' + format(0x80000000 | int(hcchar(1, 1, ep=1, din=True, eptype=3), 16), '08x')   # + CHENA


def hub_regs(setup, reply_len=None):
    acts = [('ch', 'ch0'), ('rv', 'HCSPLT', '0x00000000'), ('rv', 'HCCHAR', HUB_SET),
            ('rv', 'HCTSIZ', hctsiz('SETUP', 8)), ('rv', 'HCDMA', 'ctrl_buf'), ('cv', 'ctrlbuf', setup)]
    if reply_len is not None:
        acts += [('rv', 'HCCHAR', HUB_IN), ('rv', 'HCTSIZ', hctsiz('DATA1', reply_len))]
    return acts + [('rv', 'HCINT', '0x00000023' if reply_len else '0x00000021')]


def hub_beat(cap, cap2, setup, reply=None, extra=(), arrows=True):
    acts = hub_regs(setup, len(H(reply)) if reply else None)
    if arrows:
        acts += [('hs', 'SETUP ' + ' '.join(setup.split()[:3]) + ' …', 'r')]
        if reply:
            acts += [('hs', 'DATA1 ' + reply, 'l')]
    return (cap, cap2, acts + list(extra) + [('pk', hub_ctl(1, setup, reply))])


BASE_DWC = list(cs.BASE_DWC)
BASE_HUB = [('cv', 'hstate', 'Configured · 地址 1'), ('cv', 'bitmap', '— · 0b0010（口 1）'), ('cv', 'portst', '0x0100 供电'),
            ('cv', 'portch', '0x0000'), ('cv', 'tt', '空')]
BASE_DEV = [('cv', 'state', 'Configured'), ('cv', 'addr', '4'), ('cv', 'mps0', '8'), ('cv', 'cfg', '1'),
            ('cv', 'desc', '设备 18 B · 配置 59 B')]

# ------------------------------------------------------------------ steps
STEPS = [
    dict(n=0, col=GREY_S, title='插入检测：ch7 轮询 Hub 状态端点 → 位图 08 → hub_event 读口 3 → 拓扑变了',
         ctx='dwc2_hub_wq（kworker）+ IRQ 9 · dwc2_hub_interrupt_start / _complete → dwc2_hub_urb_complete → dwc2_hub_event_worker',
         lock='usb_lock',
         desc=['ch7 只盯第一级 Hub 的状态变化端点（EP1 IN，中断，mps 1，bInterval 12 = 2^11 微帧 = 256 ms）。没变化时 Hub 回 NAK，',
               'retry_work 隔 26 jiffies（≈ 260 ms）再布防；空闲时不发任何 GET_STATUS。插入后 Hub 在位图里置 bit 3，下一次 IN 就拿到 1 字节 08，',
               '这时才在 hub_wq 上读口 3 的状态、清变化位，并和上次的连接位图比较：变了就 reprobe。'],
         calls=[(0, 'dwc2_hub_interrupt_start()', 'HCSPLT7 = 0 · HCDMA7 · HCTSIZ7 · HAINTMSK |= b7 · HCCHAR7'),
                (0, 'dwc2_irq() → queue_work(&hub_interrupt_rx.work)', '通道 7 停下就进来'),
                (1, 'dwc2_hub_interrupt_complete()', 'NAK → mod_delayed_work(retry, 26)'),
                (1, 'dwc2_hub_urb_complete(urb)', 'changes = 0x08 → queue_work(hub_event)'),
                (0, 'dwc2_hub_event_worker()', ''),
                (1, 'control(1, 0xa3, GET_STATUS, 0, 3, buf, 4)', '只读位图里点到的口'),
                (1, 'control(1, 0x23, CLEAR_FEATURE, C_PORT_CONNECTION, 3)', ''),
                (1, 'bitmap 0b0010 → 0b1010 ≠ 旧值', '→ reprobe（步骤 1）')],
         logs=logs(('P', 1)),
         beats=[
             ('ch7 布防：HCSPLT7 = 0（Hub 直连、高速，不 split），HCTSIZ7 = 00080001（DATA0 · 1 包 · 1 B），HAINTMSK |= b7，最后写 HCCHAR7',
              f'HCCHAR7 = {CH7}：CHENA · DEVADDR 1 · EPTYPE 3（中断）· EPDIR IN · EPNUM 1 · MPS 1（ODDFRM 视当前帧号）',
              BASE_DWC + BASE_HUB + [('sw', 'kw'), ('cv', 'state', '（没插）'), ('ch', 'ch7'), ('rv', 'HCSPLT', '0x00000000'),
                                     ('rv', 'HCDMA', 'bus(dwc2_hub_status)'), ('rv', 'HCTSIZ', hctsiz('DATA0', 1)),
                                     ('rv', 'HAINTMSK', '0x00000080'), ('rv', 'HCCHAR', CH7), ('cv', 'report', '00'),
                                     ('code', ['dwc2_hub_interrupt_start():', '  wr(HCSPLT(7), 0);   // root hub is high-speed',
                                               '  wr(HCDMA(7), DWC2_DMA_BUS(urb->transfer_buffer));',
                                               '  wr(HCTSIZ(7), XFERSIZE(1) | PKTCNT(1) | PID(DATA0));',
                                               '  wr(HCCHAR(7), DEVADDR(1)|EPNUM(1)|EPTYPE(INTR)|MPS(1)|EPDIR_IN|CHENA);'])]),
             ('第一个事务：IN 令牌（ADDR 1 · ENDP 1）→ Hub 回 NAK：没有口变化。HCINT7 = 0x12（NAK | CHHLTD）',
              '日志（每代第一次）：dwc2: hub ch7 first IRQ hcint=12 hctsiz=80080001',
              [('hs', 'IN ep1', 'r'), ('hs', 'NAK', 'l', R_), ('rv', 'HCINT', '0x00000012'), ('rv', 'HCTSIZ', '0x80080001'),
               ('pk', [SEP('中断 IN 事务（高速，直连 Hub）')] + hub_irq_in())]),
             ('IRQ 9 → dwc2_hub_interrupt_complete：NAK 不算完成 → 关 HAINTMSK b7，mod_delayed_work(retry_work, 26)',
              '260 ms 后 retry_work 再调 dwc2_hub_interrupt_start；URB 一直归 HCD，不回调驱动',
              [('sw', 'irq'), ('mv', 'irq', 'kw', 'queue_work', R_), ('rv', 'HAINTMSK', '0x00000000'),
               ('code', ['if(intr & HCINT_NAK){', '  wr(HAINTMSK, rd(HAINTMSK) & ~(1U << 7));',
                         '  mod_delayed_work(&dwc2_hub_wq, &dwc2_hub_retry_work, 26);   // 256 ms → 26 jiffies',
                         '  return -2;   // "no hub event", not a completion', '}']), ('pk', [])]),
             ('插上接收器：全速设备用 1.5 kΩ 把 D+ 上拉 → 口 3 线态从 SE0 变成 J。Hub 去抖后 wPortStatus 0x0101、wPortChange 0x0001',
              '并把状态变化位图的 bit 3 置上；这些都在 Hub 内部，主机还不知道',
              [('sw', 'kw'), ('cv', 'state', 'Attached · Powered'), ('cv', 'portst', '0x0101 连接·供电（全速）'),
               ('cv', 'portch', '0x0001 C_CONNECTION'), ('cv', 'bitmap', '08 · 0b0010'), ('mv', 'b:kbd', 'b:hub', 'D+ 上拉 → J', G_),
               ('pk', [cs.lines('Hub 口 3 的 D+/D−：插入前 → 插入（全速）',
                                [('没插', 'Hub 的 15 kΩ 下拉', 'SE0', '000'),
                                 ('插入', '接收器 D+ 上拉 1.5 kΩ', 'J（全速空闲）', 'JJJJJ')],
                                '全速：J = D+ 高（≈ 3.3 V），SE0 = 两根都低；低速设备则是 D− 上拉，空闲 J = D− 高')])]),
             ('retry_work 再布防 → IN 令牌 → 这次 Hub 回 DATA0 08（1 字节位图：bit 3 = 口 3）→ 主机 ACK',
              'DMA 1 字节进 dwc2_hub_status；HCINT7 = 0x23（XFERCOMPL | CHHLTD | ACK），HCTSIZ7 剩 0；DATA 翻转（下次 DATA1）',
              [('sw', 'kw'), ('rv', 'HAINTMSK', '0x00000080'), ('rv', 'HCCHAR', CH7), ('hs', 'IN ep1', 'r'), ('hs', 'DATA0 08', 'l'),
               ('hs', 'ACK', 'r'), ('mv', 'dwc2', 'ddr', 'DMA 1 B', O_), ('cv', 'report', '08'), ('rv', 'HCINT', '0x00000023'),
               ('rv', 'HCTSIZ', '0x00000000'), ('pk', [SEP('中断 IN 事务（高速）')] + hub_irq_in([0x08]))]),
             ('IRQ 9 → hub_interrupt_rx.work → dwc2_hub_interrupt_complete 返回 1 → dwc2_hub_urb_complete：changes = 0x08 ≠ 0',
              '→ queue_work(&dwc2_hub_wq, &dwc2_hub_event_work)；URB 先不重新提交',
              [('sw', 'irq'), ('mv', 'irq', 'kw', 'queue_work', R_), ('mv', 'ddr', 'kw', '08', O_),
               ('code', ['dwc2_hub_urb_complete(urb):', '  for(i < actual_length) changes |= dwc2_hub_status[i] << (i*8);',
                         '  if(changes != 0){ queue_work(&dwc2_hub_wq, &dwc2_hub_event_work); return; }']), ('pk', [])]),
             ('hub_event：位图只点了口 3 → GET_STATUS(口 3)：SETUP a3 00 00 00 03 00 04 00 → Hub 回 01 01 01 00',
              'wPortStatus 0x0101 = 连接 b0 + 供电 b8，b9（低速）b10（高速）都是 0 = 全速；wPortChange 0x0001 = C_CONNECTION',
              hub_regs('a3 00 00 00 03 00 04 00', 4) +
              [('sw', 'kw'), ('hs', 'SETUP a3 00 00 …', 'r'), ('hs', 'DATA1 01 01 01 00', 'l'), ('cv', 'ctrlbuf', '01 01 01 00'),
               ('pk', hub_ctl(1, 'a3 00 00 00 03 00 04 00', '01 01 01 00'))]),
             ('CLEAR_FEATURE(C_PORT_CONNECTION, 3)：23 01 10 00 03 00 00 00 —— 没有数据阶段，状态阶段是 IN 0 字节',
              '变化位清掉后 Hub 的状态端点才会重新回 NAK',
              hub_regs('23 01 10 00 03 00 00 00') +
              [('hs', 'SETUP 23 01 10 …', 'r'), ('cv', 'portch', '0x0000'), ('cv', 'bitmap', '00 · 0b0010'),
               ('pk', hub_ctl(1, '23 01 10 00 03 00 00 00'))]),
             ('连接位图 0b0010 → 0b1010（口 1 + 口 3）≠ 上次 → 拓扑变了，reprobe',
              '日志 P1：dwc2: hub IRQ change=8 connected=2->a; reprobe',
              [('cv', 'bitmap', '00 · 0b1010（口 1、3）'),
               ('code', ['if(bitmap == dwc2_hub_bitmap){ usb_submit_urb(dwc2_hub_urb); return; }',
                         'printf("dwc2: hub IRQ change=%x connected=%x->%x; reprobe\\n", …);',
                         '// → 步骤 1：拆掉整棵树，dwc2_init() 重来']), ('pk', [])]),
         ]),
    dict(n=1, col=BLUE_S, title='拆树、主控重新初始化、第一级 Hub 重新枚举（与开机相同）',
         ctx='dwc2_hub_wq · dwc2_hub_event_worker → dwc2_init()', lock='usb_lock（关中断那几行）',
         desc=['xv6 还没有“逐口增删”的 usb_device：拓扑一变就关 HAINTMSK、注销全部子设备、usbnet_detach()、停 8 个通道，再整个 dwc2_init()。',
               '于是根口重新复位，第一级 Hub 回到地址 0，重新读描述符、分配地址 1、选配置、读 Hub 描述符、给 4 个口上电。字节与开机日志相同。'],
         calls=[(0, 'dwc2_hub_monitoring = 0; wr(HAINTMSK, 0)', '先让通道中断停下'),
                (0, 'usb_device_unregister(…); usbnet_detach()', '插入前没有 HID 子设备'),
                (0, 'halt_channel(0..7); dwc2_init()', ''),
                (1, '软复位 · FORCEHOST · HPRT0 供电 → RST 50 ms → ENA', 'P2–5'),
                (1, 'get_device_descriptor(0) → SET_ADDRESS(1)', 'P6：424:2514 mps 64'),
                (1, 'GET_DESCRIPTOR(配置, 9 / 41) → SET_CONFIGURATION(1)', '状态端点 EP1 IN mps 1'),
                (1, 'GET_DESCRIPTOR(Hub, 9) → SET_FEATURE(PORT_POWER) ×4', 'P7：4 个口')],
         logs=logs(('P', 2, 7)),
         beats=[
             ('拆树：dwc2_hub_monitoring = 0，HAINTMSK = 0（所有通道中断关掉），注销子设备，usbnet_detach()，halt_channel(0..7)',
              '顺序要紧：先让中断停下，再调驱动的 remove，免得别的 CPU 还在用旧 URB',
              BASE_DWC + BASE_HUB + [('cv', 'bitmap', '00 · 0b1010（口 1、3）'), ('cv', 'state', 'Attached · Powered'),
                                     ('cv', 'portst', '0x0101 连接·供电（全速）'), ('sw', 'kw'), ('rv', 'HAINTMSK', '0x00000000'),
                                     ('code', ['dwc2_hub_monitoring = 0; cancel_delayed_work_sync(&dwc2_hub_retry_work);',
                                               'acquire(&usb_lock); wr(HAINTMSK, 0); … release(&usb_lock);',
                                               'usb_device_unregister(&usb_hid_child[i]) …; usbnet_detach();',
                                               'for(ch < 8){ halt_channel(ch); wr(HCINTMSK(ch), 0); }', 'dwc2_init();']),
                                     ('pk', [])]),
             ('dwc2_init：邮箱上电、GRSTCTL 软复位、GUSBCFG.FORCEHOST、GAHBCFG = 0x21、GINTMSK = HCHINT —— 和开机一样',
              '日志 P2–3：dwc2: firmware USB HCD power on / host-channel IRQ enabled',
              [('sw', 'boot'), ('rv', 'GRSTCTL', '0x80000000'), ('rv', 'GUSBCFG', 'b29=1'), ('rv', 'GAHBCFG', '0x00000021'),
               ('rv', 'GINTMSK', '0x02000000'), ('pk', [])]),
             ('根口：HPRT0 供电 → CONNSTS → RST 保持 50 ms（Hub 回 chirp K，进高速）→ ENA。第一级 Hub 回到 Default、地址 0',
              '日志 P4：dwc2: host hprt=100f —— 连接 b0 · 使能 b2 · 供电 b12 · 速度 b18:17 = 00 高速',
              [('rv', 'HPRT0', '0x0000100f'), ('cv', 'hstate', 'Default · 地址 0'), ('cv', 'bitmap', '— · —'),
               ('hs', 'SE0 复位 50 ms', 'r', GREY_S), ('hs', 'Chirp K', 'l'), ('hs', 'SOF 每 125 µs', 'r', GREY_S), ('pk', [])]),
             ('GET_DESCRIPTOR(设备, 8)：地址 0，mps 先按 8 → Hub 回 12 01 00 02 09 00 02 40（class 9，mps 64）',
              '每个请求仍是三阶段：SETUP / IN 数据 / OUT 0 B 状态；高速直连，不 split',
              [('ch', 'ch0'), ('rv', 'HCSPLT', '0x00000000'), ('rv', 'HCCHAR', hcchar(0, 8, din=True)),
               ('rv', 'HCTSIZ', hctsiz('DATA1', 8)), ('cv', 'ctrlbuf', '12 01 00 02 09 00 02 40'),
               ('hs', 'SETUP 80 06 00 01 …', 'r'), ('hs', 'DATA1 12 01 00 02 …', 'l'), ('rv', 'HCINT', '0x00000023'),
               ('pk', cs.ctl_hs(0, '80 06 00 01 00 00 08 00', '12 01 00 02 09 00 02 40'))]),
             ('GET_DESCRIPTOR(设备, 18)：mps 64，一个 DATA1 包就装下 18 字节 → 424:2514',
              '日志 P6：dwc2: root device class=9 vid=424 pid=2514 configs=1 mps=64',
              [('rv', 'HCCHAR', hcchar(0, 64, din=True)), ('rv', 'HCTSIZ', hctsiz('DATA1', 18)),
               ('cv', 'ctrlbuf', '12 01 00 02 09 00 02 40 …'),
               ('pk', cs.ctl_hs(0, '80 06 00 01 00 00 12 00', '12 01 00 02 09 00 02 40 24 04 14 25 b3 0b 00 00 00 01'))]),
             ('SET_ADDRESS(1)：00 05 01 00 00 00 00 00；状态阶段完成后 Hub 改用地址 1',
              '', [('rv', 'HCCHAR', hcchar(0, 64)), ('rv', 'HCTSIZ', hctsiz('SETUP', 8)), ('cv', 'ctrlbuf', '00 05 01 00 00 00 00 00'),
                   ('cv', 'hstate', 'Address · 地址 1'), ('pk', cs.ctl_hs(0, '00 05 01 00 00 00 00 00'))]),
             hub_beat('GET_DESCRIPTOR(配置, 41)：先读 9 字节拿 wTotalLength = 0x29，再读整个 41 字节（这里画第二次）',
                      '里面的端点 07 05 81 03 01 00 0c：EP1 IN · 中断 · mps 1 · bInterval 12 → 就是 ch7 盯的状态端点',
                      '80 06 00 02 00 00 29 00', ' '.join(f'{b:02x}' for b in cs.HUBCFG41)),
             hub_beat('SET_CONFIGURATION(1)：00 09 01 00 00 00 00 00 → Hub 进入 Configured', '',
                      '00 09 01 00 00 00 00 00', extra=[('cv', 'hstate', 'Configured · 地址 1')]),
             hub_beat('GET_DESCRIPTOR(Hub, 9)：a0 06 00 29 …（a0 = 读·类·设备）→ 09 29 04 0d 00 32 01 02 ff：4 个下行口',
                      '日志 P7：dwc2: hub interrupt-IN ep=1 mps=1 interval=12 ports=4',
                      'a0 06 00 29 00 00 09 00', '09 29 04 0d 00 32 01 02 ff'),
             hub_beat('SET_FEATURE(PORT_POWER, 1..4)：23 03 08 00 0n 00 00 00 各一次（这里画口 3 那次），再等 100 ms',
                      'PORT_POWER = 8；之后才开始逐口读状态（步骤 2、3）',
                      '23 03 08 00 03 00 00 00', extra=[('cv', 'portst', '0x0100 供电')]),
         ]),
    dict(n=2, col=GREY_S, title='口 1（嵌套 Hub + LAN7800，从略）、口 2（空）',
         ctx='dwc2_init 逐口扫：for(idx = 1; idx <= 4; idx++)', lock='无',
         desc=['口 1 是 3B+ 板上的第二级 Hub（地址 2），它的口 1 是以太网 LAN7800（地址 8）：复位、枚举、扫 3 个口，约 30 次传输，与开机相同，这里不展开。',
               '口 2 只供电、没连接，读一次状态就跳过。找到 boot-HID 设备的那个口之后循环就 break，所以插入时口 4 不读。'],
         calls=[(0, 'idx 1：PORT_RESET → get_device_descriptor(0) → SET_ADDRESS(2)', '424:2514 高速'),
                (1, 'find_boot_input_below_hub(2, 1, &sel)', 'LAN7800 → 地址 8，不是 HID'),
                (0, 'idx 2：control(1, 0xa3, GET_STATUS, 0, 2, buf, 4)', '00 01 00 00 → continue')],
         logs=logs(('P', 8, 17)),
         beats=[
             ('口 1：GET_STATUS → 0x0101 → PORT_RESET → 0x0503（高速、使能）→ 嵌套 Hub 地址 2 → 扫它的口 → LAN7800 地址 8',
              '日志 P8–16；这些请求都是 ch0 → 高速设备，不 split，过程同本页的步骤 1、3',
              BASE_DWC + BASE_HUB + [('cv', 'bitmap', '00 · 0b0010（口 1）'), ('cv', 'state', 'Attached · Powered'),
                                     ('cv', 'portst', '0x0101 连接·供电（全速）'), ('cv', 'portch', '0x0001 C_CONNECTION'),
                                     ('sw', 'boot'), ('pk', [])]),
             hub_beat('口 2：GET_STATUS(2) → 00 01 00 00：只供电、没连接 → 跳过', '日志 P17：dwc2: hub port 2 status=100 change=0',
                      'a3 00 00 00 02 00 04 00', '00 01 00 00'),
         ]),
    dict(n=3, col=PURP_S, title='口 3：读状态 → PORT_RESET → 使能（全速）→ 清变化位 → split 路由（S = 0）',
         ctx='dwc2_init · 口 3（kernel/drivers/usb/host/dwc2.c）', lock='无',
         desc=['Hub 被根口复位过，所以口 3 的 C_CONNECTION 又置上了。PORT_RESET 后口使能；b9、b10 都是 0 = 全速。',
               '全速设备在高速 Hub 后面同样要 split：usb_route[0] = {hub 1, port 3, low_speed 0}，HCSPLT0 = 8000c083，',
               '和低速键盘的值一样（HCSPLT 里没有速度位）；区别在 HCCHAR0.LSPDDEV = 0，以及 SPLIT 令牌里 S = 0。'],
         calls=[(0, 'control(1, 0xa3, GET_STATUS, 0, 3, buf, 4)', '0x0101 · 0x0001'),
                (0, 'control(1, 0x23, SET_FEATURE, PORT_RESET, 3)', '轮询到 Enable'),
                (0, 'control(1, 0x23, CLEAR_FEATURE, C_PORT_CONNECTION / C_PORT_RESET, 3)', ''),
                (0, 'usb_route[0] = {hub 1, port 3, low_speed 0}', '→ HCSPLT0 = 8000c083')],
         logs=logs(('P', 18, 19)),
         beats=[
             hub_beat('GET_STATUS(口 3) → 01 01 01 00：连接 + 供电，全速；C_CONNECTION', '日志 P18：dwc2: hub port 3 status=101 change=1',
                      'a3 00 00 00 03 00 04 00', '01 01 01 00',
                      extra=BASE_DWC + BASE_HUB + [('cv', 'bitmap', '00 · 0b0010（口 1）'), ('cv', 'state', 'Attached · Powered'),
                                                   ('cv', 'portst', '0x0101 连接·供电（全速）'), ('cv', 'portch', '0x0001 C_CONNECTION'),
                                                   ('sw', 'boot')]),
             ('SET_FEATURE(PORT_RESET, 3)：23 03 04 00 03 00 00 00 → Hub 在口 3 上打 ≥10 ms SE0；接收器回到 Default、只认地址 0',
              '全速设备复位后不做 chirp（它不会高速），复位结束线回到 J',
              hub_regs('23 03 04 00 03 00 00 00') +
              [('hs', 'SETUP 23 03 04 …', 'r'), ('mv', 'b:hub', 'b:kbd', 'SE0 复位', O_), ('cv', 'portst', '0x0111 复位中'),
               ('cv', 'state', 'Default'), ('cv', 'addr', '0'),
               ('pk', hub_ctl(1, '23 03 04 00 03 00 00 00') +
                [SEP('然后'), cs.lines('Hub 口 3 → 接收器：复位（全速线）',
                                       [('复位', 'Hub 驱动 SE0', '≥ 10 ms', '0000'), ('结束', '回到空闲', 'J', 'JJJ')],
                                       '全速：J = D+ 高；复位 = 两根都低')])]),
             hub_beat('再 GET_STATUS → 03 01 11 00：0x0103 = +使能 b1；change 0x0011 = C_CONNECTION + C_RESET（按规范，复位完成置 C_RESET）',
                      '日志 P19：dwc2: hub port 3 after-reset status=103 speed=full',
                      'a3 00 00 00 03 00 04 00', '03 01 11 00',
                      extra=[('cv', 'portst', '0x0103 连接·使能（全速）'), ('cv', 'portch', '0x0011 C_CONN·C_RESET')]),
             hub_beat('CLEAR_FEATURE(C_PORT_CONNECTION, 3)：23 01 10 00 03 00 00 00', 'C_PORT_RESET 再来一遍，wValue = 0x14（20）',
                      '23 01 10 00 03 00 00 00', extra=[('cv', 'portch', '0x0010 C_RESET')]),
             hub_beat('CLEAR_FEATURE(C_PORT_RESET, 3)：23 01 14 00 03 00 00 00 → wPortChange = 0', '',
                      '23 01 14 00 03 00 00 00', extra=[('cv', 'portch', '0x0000')]),
             ('全速 ⇒ 仍要 split：usb_route[0] = {hub 1, port 3, low_speed 0}；HCSPLT0 = 8000c083；HCCHAR0.LSPDDEV（b17）= 0',
              '8000c083 = SPLTENA b31 · XACTPOS b15:14 = 11 · HUBADDR b13:7 = 1 · PRTADDR b6:0 = 3；CSPLIT 时再置 COMPSPLT b16',
              [('rv', 'HCSPLT', '0x8000c083'), ('rv', 'HCCHAR', hcchar(0, 64)),
               ('code', ['usb_route[0] = { .hub = 1, .port = 3, .low_speed = 0 };',
                         'HCSPLT0 = SPLTENA | XACTPOS_ALL | HUBADDR(1) | PRTADDR(3) = 0x8000c083',
                         'HCCHAR0：LSPDDEV = 0（全速）；mps 还是 64：usb_ep0_mps[0] 是嵌套 Hub 在地址 0 时留下的']),
               ('pk', [SEP('SPLIT 令牌：S = 0（全速），对比低速键盘 S = 1'), fspl(0, 0)])]),
         ]),
    dict(n=4, col=PURP_S, title='枚举接收器：地址 0 读设备描述符 → SET_ADDRESS 4 → 配置描述符 59 B → SET_CONFIGURATION',
         ctx='dwc2_init · get_device_descriptor(0) / read_config_desc(4)，ch0 split', lock='无',
         desc=['每个事务三段：SSPLIT（高速，TT 回 ACK）→ TT 在全速线上自己做 → CSPLIT（高速）取结果。日志里的 ch0 SSPLIT ACK / CSPLIT complete 就是这两段。',
               '默认构建只打了长度和寄存器值：接收器返回的字节除了 VID/PID、类、mps、wTotalLength 之外都画成 ??（CRC16 也就无从算起）。',
               '第一次读 8 字节时 HCCHAR0 的 mps 还是 64（上一个在地址 0 的设备是嵌套 Hub），只读 8 字节，所以没关系；读到 bMaxPacketSize0 = 8 后才改。'],
         calls=[(0, 'get_device_descriptor(0, ctrl_buf)', '8 B，再 18 B（mps 8：8 + 8 + 2）'),
                (1, 'channel_xfer(): SSPLIT ACK → 等微帧 → CSPLIT', 'HCINT0 0x22 → 0x21/0x23'),
                (0, 'control(0, 0x00, SET_ADDRESS, 4)', '地址 = 口号 + 1'),
                (0, 'read_config_desc(4)', '9 B → wTotalLength 59 → 59 B（7×8 + 3）'),
                (0, 'control(4, 0x00, SET_CONFIGURATION, 1)', '两个接口生效')],
         logs=logs(('P', 20, 24), ('P', 32, 35), ('P', 41, 42), ('P', 83, 84)),
         beats=[
             ('SSPLIT + SETUP 80 06 00 01 00 00 08 00（GET_DESCRIPTOR 设备 8 B）→ TT 收下回 ACK；HCINT0 = 0x22（ACK | CHHLTD）',
              '日志 P20：ch0 SSPLIT ACK addr=0 in=0 hcint=22 hcsplt=8000c083 hcchar=40 hctsiz=60080008',
              BASE_DWC + BASE_HUB + [('cv', 'bitmap', '00 · 0b0010（口 1）'), ('cv', 'portst', '0x0103 连接·使能（全速）'),
                                     ('cv', 'state', 'Default'), ('cv', 'addr', '0'), ('sw', 'boot'), ('ch', 'ch0'),
                                     ('rv', 'HCSPLT', '0x8000c083'), ('rv', 'HCCHAR', '0x00000040'),
                                     ('rv', 'HCTSIZ', '0x60080008'), ('rv', 'HCDMA', 'ctrl_buf'), ('cv', 'ctrlbuf', '80 06 00 01 00 00 08 00'),
                                     ('hs', 'SSPLIT + SETUP', 'r', P_), ('hs', 'ACK', 'l'), ('mv', 'b:tt', 'b:kbd', 'SETUP', O_),
                                     ('mv', 'b:kbd', 'b:tt', 'ACK', G_), ('rv', 'HCINT', '0x00000022'),
                                     ('pk', sp_setup(0, '80 06 00 01 00 00 08 00'))]),
             ('数据阶段：SSPLIT + IN → TT 问接收器 → DATA1 8 B → CSPLIT + IN 取回；HCINT0 = 0x23',
              '日志 P21–22：SSPLIT ACK in=1 hctsiz=40080008 / CSPLIT complete bytes=8/8 —— 12 01 … 00 … 08：class 0，bMaxPacketSize0 = 8',
              [('rv', 'HCCHAR', '0x00008040'), ('rv', 'HCTSIZ', '0x40080008'), ('hs', 'SSPLIT + IN', 'r', P_),
               ('mv', 'b:tt', 'b:kbd', 'IN', O_), ('mv', 'b:kbd', 'b:tt', 'DATA1 8 B', G_), ('hs', 'CSPLIT + IN', 'r', P_),
               ('hs', 'DATA1 12 01 …', 'l'), ('rv', 'HCSPLT', '0x8001c083'), ('rv', 'HCINT', '0x00000023'),
               ('cv', 'ctrlbuf', '12 01 ?? ?? 00 ?? ?? 08'), ('cv', 'mps0', '8'), ('cv', 'desc', '设备前 8 B'),
               ('pk', sp_in(0, 0, 'DATA1', '12 01 ?? ?? 00 ?? ?? 08', '② 数据阶段（IN）'))]),
             ('状态阶段：SSPLIT + OUT + DATA1 0 B → TT ACK；TT 在全速线上发给接收器；CSPLIT 取回接收器的 ACK',
              '日志 P23：SSPLIT ACK in=0 hctsiz=40080000 —— 一次控制读，split 后高速线上 3 × 2 段，全速线上 3 个事务',
              [('rv', 'HCSPLT', '0x8000c083'), ('rv', 'HCCHAR', '0x00000040'), ('rv', 'HCTSIZ', '0x40080000'),
               ('hs', 'SSPLIT + OUT', 'r', P_), ('mv', 'b:tt', 'b:kbd', 'OUT 0 B', O_), ('hs', 'CSPLIT', 'r', P_), ('hs', 'ACK', 'l'),
               ('rv', 'HCINT', '0x00000021'), ('pk', sp_out0(0))]),
             ('GET_DESCRIPTOR(设备, 18)：mps 改成 8 → 数据阶段 3 个 IN 事务 8 + 8 + 2（DATA1 / DATA0 / DATA1），各自 SSPLIT / CSPLIT',
              '第 9–12 字节 6d 04 34 c5 = idVendor 046d · idProduct c534（日志 P34）；HCCHAR0 = 0x00008008（mps 8）',
              [('rv', 'HCCHAR', '0x00008008'), ('rv', 'HCTSIZ', '0x40080002'), ('cv', 'ctrlbuf', '6d 04 34 c5 ?? ?? ?? ??'),
               ('cv', 'desc', '设备 18 B · 46d:c534'),
               ('pk', [SEP('② 数据阶段：3 个 IN 事务（每个前后还有 SSPLIT / CSPLIT，这里只画全速线上的）')] +
                fs_in(0, 'DATA1', '12 01 ?? ?? 00 ?? ?? 08') + fs_in(0, 'DATA0', '6d 04 34 c5 ?? ?? ?? ??') +
                fs_in(0, 'DATA1', '?? ??'))]),
             ('SET_ADDRESS(4)：SSPLIT + SETUP 00 05 04 00 00 00 00 00 → TT ACK → 全速线上转给接收器 → CSPLIT 取回 ACK',
              '日志 P32：ch0 SSPLIT ACK addr=0 in=0 … hcchar=8 hctsiz=60080008',
              [('rv', 'HCCHAR', '0x00000008'), ('rv', 'HCTSIZ', '0x60080008'), ('cv', 'ctrlbuf', '00 05 04 00 00 00 00 00'),
               ('hs', 'SSPLIT + SETUP', 'r', P_), ('mv', 'b:tt', 'b:kbd', 'SET_ADDRESS 4', O_), ('rv', 'HCINT', '0x00000022'),
               ('pk', sp_setup(0, '00 05 04 00 00 00 00 00'))]),
             ('状态阶段是 IN：CSPLIT + IN 取回 0 字节 DATA1 → 接收器改用地址 4；之后 HCCHAR0 = 0x01000008（DEVADDR 4 · mps 8）',
              '日志 P33–34：SSPLIT ACK in=1 hctsiz=40080000；dwc2: hub port=3 child class=0 vid=46d pid=c534 mps=8',
              [('rv', 'HCCHAR', '0x00008008'), ('rv', 'HCTSIZ', '0x40080000'), ('hs', 'CSPLIT + IN', 'r', P_), ('hs', 'DATA1 0 B', 'l'),
               ('rv', 'HCINT', '0x00000021'), ('cv', 'state', 'Address'), ('cv', 'addr', '4'), ('rv', 'HCCHAR', '0x01000008'),
               ('pk', sp_in(0, 0, 'DATA1', [], '③ 状态阶段（IN 0 B）'))]),
             ('GET_DESCRIPTOR(配置, 9) → 09 02 3b 00 02 …：wTotalLength 59，2 个接口；再读 59 字节：8 个 DATA 包（7 × 8 + 3），令牌 ADDR = 4',
              '日志 P35–40（9 B：8 + 1）、P41–58（59 B）；默认构建没打字节，下面只画全速线上的第 1–3 包和最后一包',
              [('rv', 'HCCHAR', '0x01008008'), ('rv', 'HCTSIZ', '0x40080008'), ('cv', 'ctrlbuf', '09 02 3b 00 02 ?? ?? ??'),
               ('hs', 'CSPLIT + IN', 'r', P_), ('hs', 'DATA1 09 02 3b …', 'l'), ('cv', 'desc', '设备 18 B · 配置 59 B'),
               ('pk', [SEP('② 数据阶段：59 B 的第 1、2、3、8 个 IN 事务（全速线）')] +
                fs_in(4, 'DATA1', '09 02 3b 00 02 ?? ?? ??') + fs_in(4, 'DATA0', '?? 09 04 00 00 ?? 03 01') +
                fs_in(4, 'DATA1', '01 ?? ?? ?? ?? ?? ?? ??') + fs_in(4, 'DATA0', '?? ?? ??'))]),
             ('配置里的两个接口：接口 0 = 03/01/01 boot 键盘（EP1 IN · mps 8 · bInterval 8），接口 1 = 03/01/02 boot 鼠标',
              '这些值来自日志 P92–94（usbkbd ready ep=1 mps=8 interval=8；HID boot mouse intf 1）；接口 1 的端点号日志里没有',
              [('cv', 'if0', '03/01/01 · EP1 IN mps 8'), ('cv', 'if1', '03/01/02 · 中断 IN'),
               ('code', ['09 04 00 00 ?? 03 01 01 ??   接口 0：class 3 sub 1 proto 1（键盘）',
                         '09 04 01 00 ?? 03 01 02 ??   接口 1：class 3 sub 1 proto 2（鼠标）',
                         '07 05 81 03 08 00 08         EP 0x81 IN · 中断 · mps 8 · bInterval 8',
                         'P59–82：板上旧内核又读了一遍 9 + 59 B；38c8c1e 起只读一次']), ('pk', [])]),
             ('SET_CONFIGURATION(1)：SSPLIT + SETUP 00 09 01 00 00 00 00 00 → 接收器进入 Configured，两个接口的端点生效',
              '日志 P83–84；wValue = 配置描述符第 5 字节（默认构建没打印，几乎所有设备都是 1，这里按 1 画）',
              [('rv', 'HCCHAR', '0x01000008'), ('rv', 'HCTSIZ', '0x60080008'), ('cv', 'ctrlbuf', '00 09 01 00 00 00 00 00'),
               ('mv', 'b:tt', 'b:kbd', 'SET_CONFIG 1', O_), ('cv', 'state', 'Configured'), ('cv', 'cfg', '1'),
               ('rv', 'HCINT', '0x00000022'), ('pk', sp_setup(4, '00 09 01 00 00 00 00 00'))]),
         ]),
    dict(n=5, col=YEL_S, title='接口 0 → usbkbd：SET_PROTOCOL / SET_IDLE → event0 → ch6 布防 EP1',
         ctx='hub_wq · usb_device_register(usbH0) → usb_match → usbkbd_probe', lock='device 链表锁 · usb_lock',
         desc=['dwc2 给每个 boot-HID 接口发布一个 usb_device；接口 0（3/1/1）命中内置的 usbhid-keyboard。',
               'probe 发两个 HID 类请求（21 = 写·类·接口，wIndex = 接口号 0），都是经 TT 的 split 控制传输；再提交中断 URB，dwc2 布防通道 6。'],
         calls=[(0, 'usb_device_register(&usb_hid_child[0])', 'usbH0：addr 4 intf 0'),
                (1, 'usb_match → usbkbd_probe(udev)', 'c03 s01 p01'),
                (2, 'control(4, 0x21, SET_PROTOCOL, 0, 0)', 'boot'),
                (2, 'control(4, 0x21, SET_IDLE, 0, 0)', '只报变化'),
                (2, 'input_register_device → event0', 'P89'),
                (2, 'usb_submit_urb → dwc2_interrupt_rx_start', 'ch6：HCCHAR6 = 810c8808')],
         logs=logs(('P', 85, 93)),
         beats=[
             ('usb_device_register(usbH0)：地址 4、接口 0、class 3/1/1 → usb_match 命中 usbhid-keyboard → usbkbd_probe',
              '纯软件，线上没有包', BASE_DWC + BASE_HUB + BASE_DEV +
              [('cv', 'bitmap', '00 · 0b1010（口 1、3）'), ('cv', 'portst', '0x0103 连接·使能（全速）'),
               ('cv', 'if0', '03/01/01 · EP1 IN mps 8'), ('cv', 'if1', '03/01/02 · 中断 IN'), ('sw', 'usb'),
               ('mv', 'boot', 'usb', 'usb_device_register', P_), ('mv', 'usb', 'ukwq', 'probe', P_), ('pk', [])]),
             ('SET_PROTOCOL(0)：SETUP 21 0b 00 00 00 00 00 00 —— wValue 0 = boot 协议，wIndex 0 = 接口 0',
              '日志 P85–86：ch0 SSPLIT ACK addr=4 in=0 … / in=1 hctsiz=40080000（状态阶段 IN 0 B）',
              [('ch', 'ch0'), ('rv', 'HCSPLT', '0x8000c083'), ('rv', 'HCCHAR', '0x01000008'), ('rv', 'HCTSIZ', '0x60080008'),
               ('cv', 'ctrlbuf', '21 0b 00 00 00 00 00 00'), ('hs', 'SSPLIT + SETUP', 'r', P_),
               ('mv', 'b:tt', 'b:kbd', 'SET_PROTOCOL', O_), ('cv', 'if0', 'boot 协议 · EP1 mps 8'),
               ('pk', sp_setup(4, '21 0b 00 00 00 00 00 00'))]),
             ('SET_IDLE(0)：SETUP 21 0a 00 00 00 00 00 00 —— 只在状态变化时报告', '日志 P87–88',
              [('cv', 'ctrlbuf', '21 0a 00 00 00 00 00 00'), ('mv', 'b:tt', 'b:kbd', 'SET_IDLE 0', O_),
               ('cv', 'if0', 'boot · idle 0 · EP1 mps 8'), ('pk', sp_setup(4, '21 0a 00 00 00 00 00 00'))]),
             ('input_register_device → event0；usb_submit_urb → 通道 6：HCSPLT6 = 8000c083，HCTSIZ6 = 00080008，HAINTMSK |= b6',
              '日志 P89–92：registered as event0 / ch6 armed addr=4 ep=1 split=8000c083 hcchar=810c8808 haintmsk=40',
              [('sw', 'ukwq'), ('ch', 'ch6'), ('rv', 'HCSPLT', '0x8000c083'), ('rv', 'HCTSIZ', '0x00080008'),
               ('rv', 'HAINTMSK', '0x00000040'), ('rv', 'HCCHAR', '0x810c8808'), ('cv', 'ep1', 'EP1 轮询中（8 ms）'),
               ('hs', 'SSPLIT + IN', 'r', P_),
               ('code', ['810c8808 = CHENA | DEVADDR(4) | EPTYPE(3 中断) | EPDIR IN | EPNUM(1) | MPS(8)',
                         '         LSPDDEV = 0：全速（低速键盘是 810e8808）']),
               ('pk', [SEP('中断 IN 事务 · SSPLIT（高速，周期 SSPLIT 没有握手）'), fspl(0, 3), tok('IN', 4, 1, '主机→Hub'),
                       sig('Hub TT→主机', '握手', '—', '无（周期 SSPLIT）', 'sof')])]),
         ]),
    dict(n=6, col=ORANGE_S, title='接口 1 → request_module("usb:c03s01p02") → usbmouse.ko → SET_PROTOCOL / SET_IDLE（STALL）',
         ctx='hub_wq · usb_device_register(usbH1) → 没有驱动 → kmod_wq 读 .ko → usbmouse 初始化 → bind → usbmouse_probe',
         lock='device_core.lock（bind 时不持有）',
         desc=['接口 1（3/1/2）没有内置驱动：device_register 按 MODALIAS usb:c03s01p02 调 request_module，kmod 工作队列从根文件系统读',
               '/lib/modules/usbmouse.ko、重定位、跑它的 init：usb_register_driver 的绑定扫描把 usbH1 交给 usbmouse_probe。',
               'SET_IDLE 的状态阶段被接收器 STALL：对鼠标接口这是可选请求，设备用 STALL 表示不支持，probe 不检查返回值。',
               '但日志里之后没有 input: … registered as event1 / usbmouse: … ready，拔出时也没有鼠标的 disconnected：鼠标 probe 没有走完，原因待查。'],
         calls=[(0, 'usb_device_register(&usb_hid_child[1])', 'usbH1：addr 4 intf 1'),
                (1, 'request_module("usb:c03s01p02")', '→ kmod_wq（P96）'),
                (2, 'load_module_image("usbmouse.ko") → init', 'usbmouse_wq（P97）'),
                (3, 'usb_register_driver → bind → usbmouse_probe', ''),
                (4, 'control(4, 0x21, SET_PROTOCOL, 0, 1)', 'P98–99'),
                (4, 'control(4, 0x21, SET_IDLE, 0, 1)', 'P100–103：STALL'),
                (0, 'dwc2_start_hub_monitor()', 'ch7 回到步骤 0 的 NAK 轮询')],
         logs=logs(('P', 94, 106)),
         beats=[
             ('usb_device_register(usbH1)：地址 4、接口 1、class 3/1/2 —— 总线上没有驱动认领 → request_module("usb:c03s01p02")',
              '日志 P94、P96：HID boot mouse intf 1 handed to usb bus / request_module: loading /lib/modules/usbmouse.ko',
              BASE_DWC + BASE_HUB + BASE_DEV +
              [('cv', 'bitmap', '00 · 0b1010（口 1、3）'), ('cv', 'portst', '0x0103 连接·使能（全速）'),
               ('cv', 'if0', 'boot · idle 0 · EP1 mps 8'), ('cv', 'if1', '03/01/02 · 无驱动'), ('cv', 'ep1', 'EP1 轮询中（8 ms）'),
               ('sw', 'usb'), ('mv', 'usb', 'kmod', 'request_module', YEL_S),
               ('code', ['device_register(dev):', '  for each driver: bind(dev, drv) → 都不匹配',
                         '  bus->modalias(dev) = "usb:c03s01p02" → request_module(alias)',
                         '  // modules.alias 表：usb:c03s01p02 → usbmouse.ko']), ('pk', [])]),
             ('kmod_wq：读 /lib/modules/usbmouse.ko（1912 B）、重定位、跑 init → 建 usbmouse_wq，usb_register_driver → 绑定扫描 → usbmouse_probe(usbH1)',
              '日志 P97：workqueue: usbmouse_wq worker=0 pid=20（P104 的 module: loaded 在 init 返回后才打印）',
              [('sw', 'kmod'), ('mv', 'kmod', 'ukwq', 'usbmouse init', YEL_S), ('mv', 'kmod', 'usb', 'usb_register_driver', P_),
               ('mv', 'usb', 'ukwq', 'probe(usbH1)', P_), ('pk', [])]),
             ('SET_PROTOCOL(0)：SETUP 21 0b 00 00 01 00 00 00 —— wIndex 1 = 接口 1；状态阶段 IN 0 B 正常完成',
              '日志 P98–99',
              [('sw', 'ukwq'), ('ch', 'ch0'), ('rv', 'HCSPLT', '0x8000c083'), ('rv', 'HCCHAR', '0x01000008'),
               ('rv', 'HCTSIZ', '0x60080008'), ('cv', 'ctrlbuf', '21 0b 00 00 01 00 00 00'), ('hs', 'SSPLIT + SETUP', 'r', P_),
               ('mv', 'b:tt', 'b:kbd', 'SET_PROTOCOL', O_), ('cv', 'if1', 'boot 协议'), ('pk', sp_setup(4, '21 0b 00 00 01 00 00 00'))]),
             ('SET_IDLE(0)：SETUP 21 0a 00 00 01 00 00 00 → SETUP 阶段正常（TT ACK，接收器 ACK）',
              '日志 P100–101：SSPLIT ACK addr=4 in=0 hctsiz=60080008 / in=1 hctsiz=40080000（状态阶段开始）',
              [('cv', 'ctrlbuf', '21 0a 00 00 01 00 00 00'), ('mv', 'b:tt', 'b:kbd', 'SET_IDLE', O_),
               ('pk', sp_setup(4, '21 0a 00 00 01 00 00 00'))]),
             ('状态阶段 IN：TT 问接收器 → 接收器回 STALL（不支持这个请求）→ CSPLIT 取回 STALL；HCINT0 = 0x0a（STALL | CHHLTD）',
              '日志 P102–103：channel 0 error intr=a hcchar=1008008 hctsiz=40080000 / control status failed req=10 addr=4 result=-1',
              [('rv', 'HCCHAR', '0x01008008'), ('rv', 'HCTSIZ', '0x40080000'), ('hs', 'CSPLIT + IN', 'r', P_), ('hs', 'STALL', 'l', R_),
               ('mv', 'b:kbd', 'b:tt', 'STALL', R_), ('rv', 'HCINT', '0x0000000a'), ('cv', 'if1', 'boot · SET_IDLE 被 STALL'),
               ('pk', sp_in(4, 0, 'DATA1', [], '③ 状态阶段（IN 0 B）', end='stall'))]),
             ('usbmouse_probe 不检查 SET_IDLE 的返回值，按代码应接着 input_register_device → event1 → 提交中断 URB',
              '但日志 P104 之后没有 registered as event1、也没有 usbmouse: … ready：probe 没有走完（原因待查），鼠标接口实际没有在轮询',
              [('cv', 'if1', '驱动没接上（日志看不到 event1）'),
               ('code', ['udev->ops->control(udev, 0x21, HID_REQ_SET_IDLE, 0, intf, 0, 0);   // 返回值不看',
                         'input_register_device(mouse->input)   // 成功会打印 "registered as event1" —— 日志里没有',
                         'usb_submit_urb(mouse->irq_urb)        // 成功会打印 "usbmouse: … ready" —— 日志里没有']),
               ('pk', [])]),
             ('dwc2_start_hub_monitor()：ch7 重新挂上 Hub 状态端点 → IN → NAK（HCINT7 = 0x12）：没有新变化',
              '日志 P105–106：hub ch7 scheduler alive / hub ch7 first IRQ hcint=12 hctsiz=80080001',
              [('sw', 'kw'), ('ch', 'ch7'), ('rv', 'HCSPLT', '0x00000000'), ('rv', 'HCCHAR', CH7), ('rv', 'HAINTMSK', '0x000000c0'),
               ('hs', 'IN ep1', 'r'), ('hs', 'NAK', 'l', R_), ('rv', 'HCINT', '0x00000012'), ('cv', 'report', '00'),
               ('pk', [SEP('中断 IN 事务（高速，直连 Hub）')] + hub_irq_in())]),
         ]),
    dict(n=7, col=RED, title='拔出：ch7 位图 08 → 口 3 没连接 → 拓扑 a → 2 → 拆树（event0 断开）→ 重建，口 3 空',
         ctx='接收器断电 → Hub 口 3 去抖 → 状态端点 → dwc2_hub_event_worker → reprobe → dwc2_init', lock='usb_lock',
         desc=['拔掉后 D+ 的上拉没了，Hub 的下拉把口 3 拉回 SE0；Hub 记下 C_CONNECTION、在位图里置 bit 3。',
               '同一条路：ch7 拿到 08 → 读口 3 = 0x0100（只供电）→ 清变化位 → 连接位图 0b1010 → 0b0010 → 拆树：usbkbd_remove 打印 event0 disconnected。',
               '然后整棵树按步骤 1、2 重建；这次口 3、口 4 都只供电 → no supported USB child → ch7 继续盯着。'],
         calls=[(0, 'dwc2_hub_urb_complete：changes = 0x08', '→ hub_event'),
                (0, 'control(1, 0xa3, GET_STATUS, 0, 3)', '00 01 01 00'),
                (0, 'control(1, 0x23, CLEAR_FEATURE, C_PORT_CONNECTION, 3)', ''),
                (0, 'usb_device_unregister(usbH0) → usbkbd_remove', 'U2：event0 disconnected'),
                (0, 'usb_device_unregister(usbH1)', '没有驱动，没有输出'),
                (0, 'usbnet_detach(); dwc2_init()', 'U3–17'),
                (1, 'GET_STATUS(3) / GET_STATUS(4)', 'U18–19：00 01 00 00'),
                (1, 'dwc2_start_hub_monitor()', 'U20–23')],
         logs=logs(('U', 1, 2), ('U', 17, 23)),
         beats=[
             ('拔掉：接收器的 D+ 上拉没了，Hub 的 15 kΩ 下拉把口 3 拉回 SE0 → wPortStatus 0x0100，C_CONNECTION，位图 bit 3',
              '线上：J → SE0（持续 ≥ 2.5 µs 就是断开，和 EOP 的 2 位 SE0 靠时长区分）',
              BASE_DWC + BASE_HUB + BASE_DEV +
              [('cv', 'bitmap', '08 · 0b1010（口 1、3）'), ('cv', 'portst', '0x0100 供电'), ('cv', 'portch', '0x0001 C_CONNECTION'),
               ('cv', 'state', '（拔掉了）'), ('cv', 'if0', 'event0（还在）'), ('cv', 'if1', '驱动没接上'), ('cv', 'ep1', 'EP1 轮询中（8 ms）'),
               ('sw', 'kw'), ('mv', 'b:kbd', 'b:hub', '上拉消失 → SE0', R_),
               ('pk', [cs.lines('Hub 口 3 的 D+/D−：拔出',
                                [('插着', '接收器 D+ 上拉', 'J（全速空闲）', 'JJJJ'),
                                 ('拔掉', 'Hub 下拉', 'SE0 ≥ 2.5 µs = 断开', '000000')],
                                '断开和复位都是 SE0：断开是设备那头没了，复位是 Hub 主动驱动 ≥ 10 ms')])]),
             ('ch7：IN → Hub 回 DATA0 08 → ACK；HCINT7 = 0x23。dwc2_hub_urb_complete：changes = 0x08 → queue_work(hub_event)',
              '重建后的 ch7 从 DATA0 开始（dwc2_start_hub_monitor 清零了 dwc2_root_hub）',
              [('ch', 'ch7'), ('rv', 'HCSPLT', '0x00000000'), ('rv', 'HCCHAR', CH7), ('hs', 'IN ep1', 'r'), ('hs', 'DATA0 08', 'l'),
               ('hs', 'ACK', 'r'), ('mv', 'dwc2', 'ddr', 'DMA 1 B', O_), ('cv', 'report', '08'), ('rv', 'HCINT', '0x00000023'),
               ('pk', [SEP('中断 IN 事务（高速）')] + hub_irq_in([0x08]))]),
             hub_beat('GET_STATUS(口 3) → 00 01 01 00：wPortStatus 0x0100 = 只供电；wPortChange 0x0001 = C_CONNECTION', '',
                      'a3 00 00 00 03 00 04 00', '00 01 01 00', extra=[('sw', 'kw')]),
             hub_beat('CLEAR_FEATURE(C_PORT_CONNECTION, 3)：23 01 10 00 03 00 00 00', '',
                      '23 01 10 00 03 00 00 00', extra=[('cv', 'portch', '0x0000'), ('cv', 'bitmap', '00 · 0b0010（口 1）')]),
             ('连接位图 0b1010 → 0b0010 → reprobe：HAINTMSK = 0，usb_device_unregister(usbH0) → usbkbd_remove → input event0 disconnected',
              '日志 U1–2；usbH1 上没有驱动（鼠标 probe 没走完），注销时没有输出；随后 usbnet_detach、halt 通道、dwc2_init',
              [('rv', 'HAINTMSK', '0x00000000'), ('sw', 'usb'), ('mv', 'usb', 'ukwq', 'remove', P_), ('cv', 'if0', '—'),
               ('cv', 'if1', '—'), ('cv', 'ep1', '—'), ('cv', 'state', '—'), ('cv', 'addr', '—'), ('cv', 'cfg', '—'),
               ('cv', 'mps0', '—'), ('cv', 'desc', '—'),
               ('code', ['usb_device_unregister(&usb_hid_child[0]);   // usbkbd_remove: kill URB, input_unregister',
                         'usb_device_unregister(&usb_hid_child[1]);   // 没绑驱动', 'usbnet_detach(); halt_channel(0..7); dwc2_init();']),
               ('pk', [])]),
             hub_beat('重建（同步骤 1、2）之后：GET_STATUS(口 3) → 00 01 00 00，GET_STATUS(口 4) 也一样 → 没有可用的子设备',
                      '日志 U18–23：hub port 3 status=100 change=0 … no supported USB child … hub ch7 first IRQ hcint=12',
                      'a3 00 00 00 03 00 04 00', '00 01 00 00',
                      extra=[('sw', 'boot'), ('cv', 'hstate', 'Configured · 地址 1'), ('cv', 'portst', '0x0100 供电'),
                             ('cv', 'portch', '0x0000'), ('cv', 'bitmap', '— · 0b0010（口 1）')]),
         ]),
]


# ------------------------------------------------------------------ cards
def draw_card(d, y, c, specs):
    h = cs.card_h(c)
    col = c['col']
    d.r(CX, y, CW, h, '#fff', '#c9ced6', 1.2, 10)
    d.o.append(f'<circle cx="{CX + 32}" cy="{y + 30}" r="17" fill="{col}"/>')
    d.t(CX + 32, y + 36, str(c['n']), 17, '#fff', 'middle', True)
    d.t(CX + 62, y + 30, c['title'], 17, '#111', bold=True)
    d.t(CX + 62, y + 52, c['ctx'], 12.5, col)
    d.t(CX + CW - 20, y + 30, '锁：' + c['lock'], 12, YEL_S, 'end')
    yy = y + 76
    for s in c['desc']:
        d.t(CX + 62, yy, s, 12.6, '#333')
        yy += 18
    yy += 12
    d.t(CX + 22, yy, '函数', 12.5, ORANGE_S, bold=True)
    for depth, code, note in c['calls']:
        xx = CX + 110 + depth * 22
        if depth:
            d.t(xx - 16, yy, '└', 12, '#999', mono=True)
        d.t(xx, yy, code, 12, PURP_S, mono=True)
        if note:
            d.o.append(f'<path d="M{xx + 7.3 * len(code) + 8:.0f},{yy - 4} H{CX + 860}" stroke="#ddd" stroke-dasharray="3 3"/>')
            d.t(CX + 870, yy, note, 11.8, '#555')
        yy += 18
    yy += 10
    if c['logs']:
        lh = 26 + 16 * len(c['logs'])
        d.r(CX + 22, yy - 8, CW - 44, lh, '#f5f6f8', '#d5d9df', 1, 6)
        d.t(CX + 34, yy + 8, '3B+ 实板日志（默认构建；P = pi3bplus-hotplug-logitech.log 插入，U = …-unplug.log 拔出；行号在前）', 11, '#777')
        for i, l in enumerate(c['logs']):
            d.t(CX + 34, yy + 26 + 16 * i, l[:150], 11.2, '#1b3a57', mono=True)
        yy += lh + 8
    p = rs.Panel(f'm{c["n"]}', PX, yy, f'逐步演示 · 步骤 {c["n"]}（DWC2 寄存器 · Hub / 接收器状态 · 线上的包）', '',
                 pkt=cs.strip_h(c), dev=MOUSE_DEV)
    p.build()
    specs[p.id] = p.spec(c['beats'])
    d.o += p.o
    return y + h + 18


def flow_overview(d, y):
    """the transfers-flow chart on top, inlined"""
    import re
    src = open(os.path.join(IMG, 'usbmouse-hotplug-flow.svg'), encoding='utf-8').read()
    m = re.match(r'\s*<svg\b([^>]*)>', src)
    vw = float(re.search(r'width="([\d.]+)"', m.group(1)).group(1))
    vh = float(re.search(r'height="([\d.]+)"', m.group(1)).group(1))
    h = vh * CW / vw
    body = src[m.end():src.rindex('</svg>')]
    d.o.append(f'<svg x="{CX}" y="{y}" width="{CW}" height="{h:.0f}" viewBox="0 0 {vw:.0f} {vh:.0f}">{body}</svg>')
    return y + h


def main(svg_path):
    d = cs.Doc()
    specs = {}
    d.t(W / 2, 34, '无线鼠标接收器热插拔（3B+，DWC2）：每一步的函数链、寄存器、Hub / 接收器状态和线上的每个包', 20, '#1f2328',
        'middle', True)
    d.t(W / 2, 56, '上：传输总图（usbmouse-hotplug-flow.svg）。下：步骤 0–7，每步一张卡片 + 一块可点的逐步演示（重来 / 上一步 / 下一步 / 自动）。'
        '在浏览器里打开才会动。', 12.5, GREY_S, 'middle')
    y = flow_overview(d, 70) + 20
    d.t(CX, y + 4, '0–7 步逐步说明（?? = 默认构建的日志里没有的字节；要看到真实字节，用 make USBKBD_TRACE=2 的内核在板上再插拔一次）。在浏览器里直接打开本 SVG 才会动', 16,
        '#1f2328', bold=True)
    y += 22
    for c in STEPS:
        y = draw_card(d, y, c, specs)
    H_ = y + 10
    head = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H_:.0f}" viewBox="0 0 {W} {H_:.0f}" '
            f'font-family="PingFang SC, Hiragino Sans GB, Noto Sans CJK SC, Helvetica Neue, Arial, sans-serif">',
            f'<rect width="{W}" height="{H_:.0f}" fill="#ffffff"/>']
    script = ('<script type="text/javascript"><![CDATA[\nwindow.USBKBD_PANELS=' +
              json.dumps(specs, ensure_ascii=False, separators=(',', ':')) + ';\n' + rs.JS + ']]></script>')
    svg = '\n'.join(head + d.o + [script, '</svg>']) + '\n'
    open(svg_path, 'w', encoding='utf-8').write(svg)
    print(svg_path, W, round(H_), sum(len(c['beats']) for c in STEPS), 'beats')


if __name__ == '__main__':
    main(sys.argv[1] if len(sys.argv) > 1 else os.path.join(IMG, 'usbmouse-hotplug-anim.svg'))
