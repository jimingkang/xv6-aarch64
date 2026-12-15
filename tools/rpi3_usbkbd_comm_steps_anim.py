#!/usr/bin/env python3
"""USB keyboard on the Pi 3B+: communication diagram on top, steps 0-9 below, each step a card with
its function call chain, real-board log lines, and a clickable step-through panel.

Layout follows rpi3_sdio-wifi-comm-steps.svg (overview, then one card per step).  The panels are the
ones of tools/rpi3_usbkbd_reg_steps.py with a packet strip added: every transaction on the wire is
drawn field by field (SYNC, PID, ADDR, ENDP, CRC5, SPLIT hub/SC/port/S/E/ET, DATA, CRC16, EOP).
CRC5 / CRC16 are computed, the bytes are the ones in doc/readme/rpi3/logs/pi3bplus-usbkbd-bytes-trace2.log.

    python3 tools/rpi3_usbkbd_comm_steps_anim.py
    -> doc/readme/rpi3/images/usbkbd-comm-steps-anim.svg  (open in a browser: needs JavaScript)
       doc/readme/rpi3/usbkbd-comm-steps-anim.html
"""
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import rpi3_usbkbd_reg_steps as rs  # noqa: E402
from rpi3_usbkbd_reg_steps import (BLUE_S, GREEN_S, GREY_S, ORANGE_S, PURP_S, RED, YEL_S, e)  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
IMG = os.path.join(ROOT, 'doc/readme/rpi3/images')
LOG = os.path.join(ROOT, 'doc/readme/rpi3/logs/pi3bplus-usbkbd-bytes-trace2.log')
W = 1400
CX, CW = 30, W - 60
PX = CX + (CW - rs.PANEL_W) // 2
MONO = 'Menlo, DejaVu Sans Mono, monospace'
B_, G_, P_, R_, O_ = BLUE_S, GREEN_S, PURP_S, RED, ORANGE_S


# ------------------------------------------------------------------ packets
def crc5(v, n):
    c = 0x1f
    for i in range(n):
        c = ((c >> 1) ^ 0x14) if ((c ^ (v >> i)) & 1) else c >> 1
    return c ^ 0x1f


def crc16(bs):
    c = 0xffff
    for x in bs:
        for i in range(8):
            c = ((c >> 1) ^ 0xa001) if ((c ^ (x >> i)) & 1) else c >> 1
    c ^= 0xffff
    return f'{c & 0xff:02x} {c >> 8:02x}'


assert crc5(0, 11) == 0x02 and crc5(1, 11) == 0x1d                      # 2D 00 10 / 2D 01 E8
assert crc16([0x80, 6, 0, 1, 0, 0, 0x40, 0]) == 'dd 94'                  # well-known GET_DESCRIPTOR capture

PIDV = dict(OUT=0x1, IN=0x9, SOF=0x5, SETUP=0xd, DATA0=0x3, DATA1=0xb, ACK=0x2, NAK=0xa, STALL=0xe, NYET=0x6,
            SPLIT=0x8)


def pidf(name):
    v = PIDV[name]
    return ['PID', 8, f'{name} {(v | ((~v & 0xf) << 4)):02X}']


def _lsb(v, n):
    return [(v >> i) & 1 for i in range(n)]


def wire(fields, hs):
    """Line states of one packet: idle, SYNC, the fields (NRZI + bit stuffing), EOP, idle.
    fields = [(name, bits)] after SYNC.  Returns (states, [(start, name)]) where a state is
    J, K or 0 (SE0).  Low/full speed idle is J and EOP is SE0 SE0 J; high speed idles in
    SE0, uses a 32-bit SYNC and ends with an 8-bit EOP that breaks the stuffing rule."""
    st = [] if hs else ['J', 'J']
    marks = []
    cur = 'J'
    sync = [0] * 31 + [1] if hs else [0] * 7 + [1]
    ones = 0
    for name, bits in [('SYNC', sync)] + fields:
        marks.append((len(st), name))
        for b in bits:
            cur = cur if b else ('K' if cur == 'J' else 'J')
            st.append(cur)
            ones = ones + 1 if b else 0
            if ones == 6 and name != 'SYNC':
                cur = 'K' if cur == 'J' else 'J'
                st.append(cur)
                ones = 0
    marks.append((len(st), 'EOP'))
    if hs:
        cur = 'K' if cur == 'J' else 'J'
        st += [cur] * 8
        st = ['0', '0'] + st + ['0', '0']
        marks = [(m + 2, n) for m, n in marks]
    else:
        st += ['0', '0', 'J', 'J', 'J']
    return ''.join(st), marks


def wired(d, fields, hs):
    d['w'], marks = wire(fields, hs)
    d['wm'] = [m for m, _ in marks]
    d['hs'] = 1 if hs else 0
    return d


def PB(name):
    v = PIDV[name]
    return _lsb(v | ((~v & 0xf) << 4), 8)


def SY(hs):
    return ['SYNC', 32 if hs else 8, 'KJ…KJKK' if hs else 'KJKJKJKK']


def EO(hs):
    return ['EOP', 8 if hs else 3, '无填充' if hs else 'SE0 SE0 J']


def tok(pid, addr, ep, who, hs=True):
    return wired(dict(t=f'{who} · {pid} 令牌（{"高速" if hs else "低速"}）', c='tok',
                  f=[SY(hs), pidf(pid), ['ADDR', 7, str(addr)], ['ENDP', 4, str(ep)],
                     ['CRC5', 5, f'{crc5(addr | ep << 7, 11):05b}'], EO(hs)]),
             [('PID', PB(pid)), ('ADDR', _lsb(addr, 7)), ('ENDP', _lsb(ep, 4)),
              ('CRC5', _lsb(crc5(addr | ep << 7, 11), 5))], hs)


def spl(sc, et, who='主机→Hub'):
    v = 1 | sc << 7 | 3 << 8 | 1 << 15 | et << 17
    return wired(dict(t=f'{who} · {"CSPLIT" if sc else "SSPLIT"} 令牌（高速）', c='spl',
                  f=[SY(True), pidf('SPLIT'), ['Hub', 7, '1'], ['SC', 1, '1 完成' if sc else '0 开始'], ['Port', 7, '3'],
                     ['S', 1, '1 低速'], ['E', 1, '0'], ['ET', 2, {0: '00 控制', 3: '11 中断'}[et]],
                     ['CRC5', 5, f'{crc5(v, 19):05b}'], EO(True)]),
             [('PID', PB('SPLIT')), ('Hub..ET', _lsb(v, 19)), ('CRC5', _lsb(crc5(v, 19), 5))], True)


def H(s):
    return [int(x, 16) for x in s.split()]


def dat(pid, bs, who, hs=True, show=8):
    bs = H(bs) if isinstance(bs, str) else bs
    txt = ' '.join(f'{x:02x}' for x in bs[:show]) + (' …' if len(bs) > show else '') if bs else '（0 字节）'
    return wired(dict(t=f'{who} · {pid}（{len(bs)} B）', c='dat',
                  f=[SY(hs), pidf(pid), ['DATA', len(bs) * 8, txt], ['CRC16', 16, crc16(bs)], EO(hs)]),
             [('PID', PB(pid)), ('DATA', [b for x in bs for b in _lsb(x, 8)]),
              ('CRC16', [b for x in H(crc16(bs)) for b in _lsb(x, 8)])], hs)


def hsk(pid, who, hs=True):
    return wired(dict(t=f'{who} · {pid}', c='hs' if pid == 'ACK' else 'bad', f=[SY(hs), pidf(pid), EO(hs)]),
             [('PID', PB(pid))], hs)


def sof(frame):
    return wired(dict(t='主机→所有设备 · SOF（每 125 µs 一个微帧，8 个同号）', c='sof',
                  f=[SY(True), pidf('SOF'), ['Frame', 11, f'0x{frame:03x}'], ['CRC5', 5, f'{crc5(frame, 11):05b}'], EO(True)]),
             [('PID', PB('SOF')), ('Frame', _lsb(frame, 11)), ('CRC5', _lsb(crc5(frame, 11), 5))], True)


def sig(t, name, bits, val, c='sof'):
    return dict(t=t, c=c, f=[[name, bits, val]])


# host <-> hub at high speed, hub TT <-> keyboard at low speed
def setup_hs(addr, bs):                     # plain high-speed SETUP transaction (hub)
    return [tok('SETUP', addr, 0, '主机→Hub'), dat('DATA0', bs, '主机→Hub'), hsk('ACK', 'Hub→主机')]


def in_hs(addr, bs, pid='DATA1'):
    return [tok('IN', addr, 0, '主机→Hub'), dat(pid, bs, 'Hub→主机'), hsk('ACK', '主机→Hub')]


def out0_hs(addr):
    return [tok('OUT', addr, 0, '主机→Hub'), dat('DATA1', [], '主机→Hub'), hsk('ACK', 'Hub→主机')]


def ssplit_setup(addr, bs):
    return [spl(0, 0), tok('SETUP', addr, 0, '主机→Hub'), dat('DATA0', bs, '主机→Hub'), hsk('ACK', 'Hub TT→主机')]


def ls_setup(addr, bs):
    return [tok('SETUP', addr, 0, 'TT→键盘', False), dat('DATA0', bs, 'TT→键盘', False), hsk('ACK', '键盘→TT', False)]


def csplit_in(addr, ep, pid, bs, et=0):
    return [spl(1, et), tok('IN', addr, ep, '主机→Hub'), dat(pid, bs, 'Hub TT→主机')]


def lines(t, segs, wl):
    """Line states that are not packets (connect, reset, chirp): one box per segment, each with its
    own states.  J/K/0 = full level / SE0; lower-case j/k = chirp, driven by current (~800 mV)."""
    return dict(t=t, c='sof', f=[[a, b, c] for a, b, c, _ in segs], wf=[w for *_, w in segs], hs=1, wl=wl)


def SEP(t):
    return dict(sep=t)


def in0_hs(addr):                           # status stage of a request without data / with OUT data
    return in_hs(addr, [])


def ctl_hs(addr, setup, data=None):
    """a whole high-speed control transfer: SETUP stage, optional IN data stage, status stage"""
    pk = [SEP('① SETUP 阶段')] + setup_hs(addr, setup)
    if data is not None:
        pk += [SEP('② 数据阶段（IN）')] + in_hs(addr, data)
        pk += [SEP('③ 状态阶段（OUT 0 B）')] + out0_hs(addr)
    else:
        pk += [SEP('③ 状态阶段（IN 0 B）')] + in0_hs(addr)
    return pk


def sp_setup(addr, bs, stage='① SETUP 阶段'):
    """SETUP stage to the low-speed keyboard: SSPLIT (HS) / TT on the LS wire / CSPLIT (HS)"""
    return ([SEP(stage + ' · SSPLIT')] + ssplit_setup(addr, bs) +
            [SEP('TT↔键盘（低速）')] + ls_setup(addr, bs) +
            [SEP('CSPLIT')] + [spl(1, 0), tok('SETUP', addr, 0, '主机→Hub'), hsk('ACK', 'Hub TT→主机')])


def sp_in(addr, ep, pid, bs, stage, et=0, nak=False):
    """one IN transaction to the keyboard through the TT"""
    ss = [spl(0, et), tok('IN', addr, ep, '主机→Hub')]
    ss += [hsk('ACK', 'Hub TT→主机')] if et == 0 else [sig('Hub TT→主机', '握手', '—', '无（周期 SSPLIT）', 'sof')]
    ls = [tok('IN', addr, ep, 'TT→键盘', False)]
    ls += [hsk('NAK', '键盘→TT', False)] if nak else [dat(pid, bs, '键盘→TT', False), hsk('ACK', 'TT→键盘', False)]
    cs = [spl(1, et), tok('IN', addr, ep, '主机→Hub')]
    cs += [hsk('NAK', 'Hub TT→主机')] if nak else [dat(pid, bs, 'Hub TT→主机')]
    return [SEP(stage + ' · SSPLIT')] + ss + [SEP('TT↔键盘（低速）')] + ls + [SEP('CSPLIT（主机不回握手）')] + cs


def sp_out0(addr, stage='③ 状态阶段（OUT 0 B）'):
    return ([SEP(stage + ' · SSPLIT'), spl(0, 0), tok('OUT', addr, 0, '主机→Hub'), dat('DATA1', [], '主机→Hub'),
             hsk('ACK', 'Hub TT→主机'), SEP('TT↔键盘（低速）'), tok('OUT', addr, 0, 'TT→键盘', False),
             dat('DATA1', [], 'TT→键盘', False), hsk('ACK', '键盘→TT', False), SEP('CSPLIT'), spl(1, 0),
             tok('OUT', addr, 0, '主机→Hub'), hsk('ACK', 'Hub TT→主机')])


def ls_in(pid, bs):                          # one IN transaction as seen on the low-speed wire only
    return [tok('IN', 4, 0, 'TT→键盘', False), dat(pid, bs, '键盘→TT', False), hsk('ACK', 'TT→键盘', False)]


# packet-strip height: same width estimate as the JavaScript layout
def _tw(t, sz, mono=False):
    return sum(sz if ord(c) > 0x2e80 else sz * (0.62 if mono else 0.56) for c in t)


def pk_rows(pks, width=rs.PANEL_W - 32):
    if not pks:
        return 0
    x, rows = 0, 1
    for k in pks:
        if 'sep' in k:
            if x > 0:
                x, rows = 0, rows + 1
            x += _tw(k['sep'], 10.5) + 14 + 10
            continue
        ws = [max(_tw(f'{f[0]}({f[1]})', 9.5), _tw(str(f[2]), 11, True)) + 10 for f in k['f']]
        lw = _tw(k['t'], 10.5)
        if x + max(sum(ws), lw) > width and x > 0:
            x, rows = 0, rows + 1
        x += max(sum(ws), lw) + 14
    return rows


# ------------------------------------------------------------------ log lines
LOGL = [l.rstrip('\n') for l in open(LOG, encoding='utf-8', errors='replace')] if os.path.exists(LOG) else []


def logs(*specs):
    out = []
    for sp in specs:
        if isinstance(sp, int):
            out.append(LOGL[sp - 1])
        else:
            a, b = sp
            out += LOGL[a - 1:b]
    return out


# ------------------------------------------------------------------ baselines carried between steps
BASE_DWC = [('rv', 'GAHBCFG', '0x00000021'), ('rv', 'GUSBCFG', 'b29=1'), ('rv', 'GINTMSK', '0x02000000'),
            ('rv', 'HPRT0', '0x0000100f'), ('rv', 'GRSTCTL', '0x80000000')]
BASE_HUB = [('cv', 'hstate', 'Configured · 地址 1')]
BASE_KBD = [('cv', 'state', 'Configured'), ('cv', 'addr', '4'), ('cv', 'mps0', '8'), ('cv', 'cfg', '1'),
            ('cv', 'desc', '设备 18 B · 配置 59 B'), ('cv', 'portst', '0x0303 连接·使能·低速'), ('cv', 'portch', '0x0000')]
BASE_RUN = BASE_DWC + BASE_HUB + BASE_KBD + [('cv', 'proto', 'boot（8 B 报告）'), ('cv', 'idle', '0（只报变化）'),
                                             ('ch', 'ch6'), ('rv', 'HCCHAR', '0x810e8808'), ('rv', 'HCSPLT', '0x8000c083'),
                                             ('rv', 'HCDMA', '0xc03de080'), ('rv', 'HAINTMSK', '0x00000040')]

CFG59 = H('09 02 3b 00 02 01 00 a0 32 09 04 00 00 01 03 01 01 00 09 21 10 01 00 01 22 40 00 07 05 81 03 08 '
          '00 0a 09 04 01 00 01 03 00 00 00 09 21 10 01 00 01 22 80 00 07 05 82 03 04 00 0a')
assert len(CFG59) == 59
HUBCFG41 = H('09 02 29 00 01 01 00 e0 01 09 04 00 00 01 09 00 01 00 07 05 81 03 01 00 0c 09 04 00 01 01 09 00 02 00 '
             '07 05 81 03 01 00 0c')
assert len(HUBCFG41) == 41

# ------------------------------------------------------------------ steps
STEPS = [
    dict(n=0, col=GREY_S, title='模块加载：usbhid-kbd（order 2）先于 dwc2（order 4）',
         ctx='启动上下文 · main() → do_initcalls() → module_init 按 order 排序', lock='usb_bus 驱动链表',
         desc=['usbkbd 先把 usb_driver 挂到 usb 总线并建好 usbkbd_wq；dwc2 后注册 platform 设备，一匹配就调 dwc2_probe()。',
               '这一步只有软件：USB 线上还没有任何包，DWC2 寄存器也还没碰。'],
         calls=[(0, 'usbkbd_driver_init()', 'kernel/drivers/input/usbkbd.c'),
                (1, 'init_workqueue(&usbkbd_wq, 1)', '单 worker：报告按顺序处理'),
                (1, 'usb_register_driver(&usbkbd_driver)', 'id_table：class 3 / sub 1 / proto 1'),
                (0, 'dwc2_driver_init()', 'MMIO 0x3f980000，IRQ 9'),
                (1, 'platform_device_register + platform_driver_register', ''),
                (2, 'dwc2_probe()：dwc2_periodic_wq / dwc2_hub_wq，init_work ×4', 'interrupt_rx[i].work / retry_work'),
                (2, 'dwc2_init()', '→ 步骤 1')],
         logs=logs(1, 3),
         beats=[
             ('do_initcalls：usbhid-kbd 是 order 2 —— 建 usbkbd_wq，把 usbkbd_driver 挂到 usb 总线',
              '此时总线上还没有设备，driver 只是等着',
              [('sw', 'boot'), ('mv', 'boot', 'ukwq', 'init_workqueue', B_), ('mv', 'boot', 'usb', 'usb_register_driver', P_),
               ('code', ['usbkbd_driver_init():', '  init_workqueue(&usbkbd_wq, "usbkbd_wq", 1);',
                         '  usb_register_driver(&usbkbd_driver);   // id_table 3/1/1'])]),
             ('dwc2 是 order 4：注册 platform 设备 bcm2837-dwc2（MMIO 0x3f980000，按 Device-nGnRnE 映射），驱动匹配 → dwc2_probe',
              'dwc2_probe 建两条工作队列：dwc2_periodic_wq（中断端点重试）、dwc2_hub_wq（热插拔）',
              [('mv', 'boot', 'kw', 'periodic_wq / hub_wq', B_), ('hl', 'dwc2'),
               ('code', ['dwc2_probe(pdev):', '  init_workqueue(&dwc2_periodic_wq); init_workqueue(&dwc2_hub_wq);',
                         '  for i < 4: init_work(&interrupt_rx[i].work) …', '  dwc2_init();   // → 步骤 1'])]),
             ('寄存器都还是复位值；线上没有包。下一步 dwc2_init 才开始写寄存器',
              '读者可以对照右边：Hub、键盘的状态都还是“—”', [('hl', 'b:hub'), ('hl', 'b:kbd'), ('pk', [])]),
         ]),
    dict(n=1, col=BLUE_S, title='主控初始化：上电、软复位、强制主机、开中断、根口复位（高速 chirp）、SOF',
         ctx='启动上下文 · dwc2_probe → dwc2_init（kernel/drivers/usb/host/dwc2.c）', lock='无（单 CPU 同步）',
         desc=['VideoCore 邮箱 SET_POWER_STATE 给 USB 上电；GRSTCTL 软复位后才置 GUSBCFG.FORCEHOST；GINTMSK 只开 HCHINT。',
               'HPRT0 供电 → 看到 CONNSTS → RST 保持 50 ms，期间 Hub 用 Chirp K 表示自己能跑高速 → ENA=1，SPD=0（高速）。',
               '端口使能后 DWC2 自己每 125 µs 发一个 SOF，HFNUM 计数；软件不用管。'],
         calls=[(0, 'usb_firmware_power_on()', 'mbox tag 0x28001，id 3'),
                (0, 'wr(GRSTCTL, CSFTRST); 等 AHBIDLE', ''),
                (0, 'wr(GUSBCFG, FORCEHOST)', 'GINTSTS.CURMOD = 1'),
                (0, 'wr(GINTMSK, HCHINT); wr(GAHBCFG, DMA_EN | GLBL_INTR_EN)', '只要通道中断 → IRQ 9'),
                (0, 'wr(HPRT0, PWR) … PWR|RST（50 ms）… 清 RST', 'hprt=100f'),
                (0, 'HFNUM 开始走：SOF 每 125 µs', 'hfnum=174009c')],
         logs=logs((6, 11)),
         beats=[
             ('mailbox SET_POWER_STATE(USB HCD)：VideoCore 先给 USB 控制器上电；读 GSNPSID = 4f54280a（Synopsys OTG 2.80a）',
              '日志：dwc2_init: mailbox SET_POWER_STATE(USB HCD) done, GSNPSID=4f54280a',
              [('sw', 'boot'), ('hl', 'dwc2'), ('code', ['usb_firmware_power_on();', 'rd(GSNPSID) == 0x4f54280a'])]),
             ('GRSTCTL.CSFTRST（b0）= 1 → 硬件做完清 0；再等 AHBIDLE（b31）',
              '先复位再置 FORCEHOST：反过来会被复位冲掉',
              [('rv', 'GRSTCTL', '0x00000001'), ('rv', 'GRSTCTL', '0x80000000'),
               ('code', ['wr(GRSTCTL, CSFTRST);', 'while(rd(GRSTCTL) & CSFTRST) ;', 'while(!(rd(GRSTCTL) & AHBIDLE)) ;'])]),
             ('GUSBCFG.FORCEHOST（b29）= 1；GINTSTS.CURMOD（b0）读回 1 = 主机模式；GAHBCFG = 0x21，GINTMSK 只开 HCHINT（b25）',
              '以后只有“某个通道停了”才会拉 IRQ 9',
              [('rv', 'GUSBCFG', 'b29=1'), ('rv', 'GINTSTS', 'CURMOD=1'), ('rv', 'GAHBCFG', '0x00000021'),
               ('rv', 'GINTMSK', '0x02000000')]),
             ('HPRT0.PWR（b12）= 1 开 VBUS；Hub 的 D+ 上拉被看到：CONNSTS（b0）= CONNDET（b1）= 1',
              '复位前所有设备都按全速连上（D+ 上拉），高速要靠下一步的 chirp 协商',
              [('rv', 'HPRT0', '0x00001003'), ('hl', 'b:hub'),
               ('pk', [lines('根口 D+/D−：上电前 → Hub 接上（全速空闲态）',
                             [('VBUS 关', '无上拉', 'SE0', '000'), ('PWR=1', 'Hub D+ 上拉 1.5 kΩ', 'J 空闲', 'JJJJJ')],
                             '全速线态：J = D+ 高（≈ 3.3 V），SE0 = 两根都低；横轴是时间顺序，不按比例')])]),
             ('HPRT0.RST（b8）= 1 保持 50 ms：根口打 SE0；Hub 在复位里回 Chirp K，主机回 K-J-K-J… → 双方切到 480 Mb/s',
              '这几段是线态，不是包：没有 SYNC/PID',
              [('rv', 'HPRT0', '0x00001103'), ('hs', 'SE0 复位', 'r', '#57606a'), ('hs', 'Chirp K', 'l'),
               ('hs', 'K J K J …', 'r', '#57606a'),
               ('pk', [lines('根口 D+/D−：总线复位 + 高速握手（线态，不是包：没有 SYNC / PID / EOP）',
                             [('连接', '复位前', 'J', 'JJ'), ('RST=1', '主机拉低', 'SE0', '000'),
                              ('Chirp K', 'Hub 发 1–7 ms', 'D− ≈ 800 mV', 'kkkkkk'), ('间隙', '< 100 µs', 'SE0', '0'),
                              ('主机 chirp', '每段 40–60 µs', 'K J K J …', 'kjkjkjkjkj'),
                              ('Hub 切高速', '看到 3 对 KJ', '去上拉 · 接 45 Ω', 'kjkj'), ('RST=0', '满 50 ms', 'SE0', '00')],
                             '细线 = chirp（电流驱动，≈ 800 mV）；粗线 = 全速 3.3 V；整段 50 ms，横轴不按比例')])]),
             ('清 RST → ENA（b2）= ENCHNG（b3）= 1，SPD（b18:17）= 00 高速：hprt=100f',
              '日志：dwc2: host hprt=100f hcfg=0 hfnum=174009c',
              [('rv', 'HPRT0', '0x0000100f'), ('cv', 'hstate', 'Default · 地址 0'),
               ('pk', [lines('根口 D+/D−：高速空闲，等第一个 SOF',
                             [('线态', '高速空闲', 'SE0（两根 ≈ 0 V）', '000000'),
                              ('下一个微帧', 'SOF 的 SYNC', 'K J K J …', 'KJKJKJKJ')],
                             '高速：J = D+ 高（≈ 400 mV），空闲就是 SE0；不再是全速的 J')])]),
             ('端口使能后 DWC2 自己发 SOF：HFNUM = 0x0174009c → 低 16 位 0x009c = 帧 0x013、微帧 4；8 个微帧发同一个帧号',
              'SOF 字段：SYNC · PID A5 · 11 位帧号 · CRC5 · EOP；它让 Hub/设备保持同步，CSPLIT 的“过 2 个微帧”就是按它数的',
              [('hs', 'SOF', 'r', '#57606a'), ('pk', [sof(0x013)]),
               ('code', ['HFNUM = 0x0174009c', '  FRNUM[15:0] = 0x009c → frame 0x009c>>3 = 0x013，µframe 4',
                         '  FRREM[31:16] = 剩余时间'])]),
         ]),
    dict(n=2, col=BLUE_S, title='枚举根设备 = Hub 424:2514：地址 0 → 地址 1 的每一个包',
         ctx='启动上下文 · dwc2_init → control() → channel_xfer(ch0)，CPU 忙等 HCINT0', lock='无',
         desc=['Hub 是高速设备，直接说话，不用 split（HCSPLT0 = 0）。一次控制传输 = SETUP 事务 + 数据事务（可无）+ 状态事务；',
               '每个事务 = 令牌包 + 数据包 + 握手包。get_device_descriptor 在地址 0 读两次设备描述符：先 8 字节拿 bMaxPacketSize0，再 18 字节拿 VID/PID；然后 SET_ADDRESS 1；',
               '之后所有令牌的 ADDR 字段 = 1。读配置描述符找状态变化端点（EP1 IN，以后交给通道 7），SET_CONFIGURATION，读 Hub 描述符，各口 PORT_POWER。'],
         calls=[(0, 'get_device_descriptor(0, ctrl_buf)', '一次调用 = 两次 GET_DESCRIPTOR(设备)'),
                (1, 'control(0, 0x80, GET_DESCRIPTOR, DEVICE<<8, 0, 8)', 'ep0_mps 先按 8 → 读到 bMaxPacketSize0 = 64'),
                (1, 'control(0, 0x80, GET_DESCRIPTOR, DEVICE<<8, 0, 18)', 'mps 64，一个包装下 → VID 424 PID 2514'),
                (2, 'channel_xfer(0, …, PID_SETUP) → 数据阶段 → 状态阶段', 'HCDMA = 0xc0000000 | V2P(ctrl_buf)'),
                (0, 'control(0, 0x00, SET_ADDRESS, 1)', 'usb_ep0_mps[1] = 64'),
                (0, 'read_config_desc(1)', '一次调用 = 两次 GET_DESCRIPTOR(配置)'),
                (1, 'control(1, 0x80, GET_DESCRIPTOR, CONFIG<<8, 0, 9)', 'wTotalLength = 0x29 = 41'),
                (1, 'control(1, 0x80, GET_DESCRIPTOR, CONFIG<<8, 0, 41)', 'EP1 IN 中断，mps 1，bInterval 12'),
                (0, 'control(1, 0x00, SET_CONFIGURATION, 1)', ''),
                (0, 'control(1, 0xa0, GET_DESCRIPTOR, HUB<<8, 0, 9)', '4 个口'),
                (0, 'control(1, 0x23, SET_FEATURE, PORT_POWER, n)', 'n = 1..4')],
         logs=logs((12, 19), (20, 21), (23, 30), (33, 38)),
         beats=[
             ('GET_DESCRIPTOR(设备, 8) 的 SETUP 事务：SETUP 令牌（ADDR 0，ENDP 0）+ DATA0 8 字节 + Hub 回 ACK',
              'SETUP 数据：80 = 读·标准·设备；06 = GET_DESCRIPTOR；wValue 0100 = 类型 1（设备）序号 0；wIndex 0；wLength 8',
              BASE_DWC + [('sw', 'boot'), ('ch', 'ch0'), ('rv', 'HCSPLT', '0x00000000'), ('rv', 'HCCHAR', '0x00000008'),
                          ('rv', 'HCTSIZ', '0x60080008'), ('rv', 'HCDMA', 'ctrl_buf'), ('cv', 'ctrlbuf', '80 06 00 01 00 00 08 00'),
                          ('cv', 'hstate', 'Default · 地址 0'),
                          ('hs', 'SETUP', 'r'), ('hs', 'DATA0 80 06 …', 'r'), ('hs', 'ACK', 'l'), ('rv', 'HCINT', '0x00000023'),
                          ('pk', [SEP('① SETUP 阶段')] + setup_hs(0, '80 06 00 01 00 00 08 00')),
                          ('code', ['HCCHAR0 = 0x00000008：DEVADDR 0 · EPNUM 0 · 控制 · OUT · MPS 8（还不知道）',
                                    'HCTSIZ0 = 0x60080008：PID SETUP(3)<<29 · 1 包<<19 · 8 B',
                                    'HCCHAR0 |= CHENA → DWC2 从 HCDMA 取 8 B 发出；HCINT0 = 0x23'])]),
             ('数据事务（IN）：HCCHAR0.EPDIR = 1；Hub 回 DATA1 8 字节，主机回 ACK',
              '12 01 00 02 09 00 02 40：bLength 18 · 类型 1 · bcdUSB 2.00 · class 9（Hub）· sub 0 · proto 2（多 TT）· bMaxPacketSize0 = 64',
              [('rv', 'HCCHAR', '0x00008008'), ('rv', 'HCTSIZ', '0x40080008'), ('hs', 'IN', 'r'), ('hs', 'DATA1 12 01 …', 'l'),
               ('hs', 'ACK', 'r'), ('cv', 'ctrlbuf', '12 01 00 02 09 00 02 40'), ('rv', 'HCINT', '0x00000023'),
               ('pk', [SEP('② 数据阶段（IN）')] + in_hs(0, '12 01 00 02 09 00 02 40'))]),
             ('状态事务：方向和数据阶段相反 → OUT 令牌 + 0 字节 DATA1（CRC16 = 00 00）+ Hub ACK；从此 EP0 按 mps 64 发',
              '控制传输的状态阶段永远是 DATA1；0 字节包只有 SYNC、PID、CRC16、EOP',
              [('rv', 'HCCHAR', '0x00000008'), ('rv', 'HCTSIZ', '0x40080000'), ('hs', 'OUT', 'r'), ('hs', 'DATA1 0 B', 'r'),
               ('hs', 'ACK', 'l'), ('pk', [SEP('③ 状态阶段（OUT 0 B）')] + out0_hs(0))]),
             ('GET_DESCRIPTOR(设备, 18)：mps 64，一个 DATA1 就装下 18 字节',
              '…24 04 14 25 b3 0b 00 00 00 01：idVendor 0x0424 · idProduct 0x2514 · bcdDevice 0x0bb3 · 字符串都没有 · 1 个配置',
              [('rv', 'HCCHAR', '0x00008040'), ('rv', 'HCTSIZ', '0x40080012'), ('hs', 'DATA1 18 B', 'l'),
               ('cv', 'ctrlbuf', '… 24 04 14 25 b3 0b'),
               ('pk', ctl_hs(0, '80 06 00 01 00 00 12 00', '12 01 00 02 09 00 02 40 24 04 14 25 b3 0b 00 00 00 01'))]),
             ('SET_ADDRESS(1)：SETUP 00 05 01 00 00 00 00 00 —— 写·标准·设备，bRequest 5，wValue 1，没有数据阶段',
              '令牌 ADDR 仍是 0：Hub 要等状态阶段结束才换地址',
              [('rv', 'HCCHAR', '0x00000040'), ('rv', 'HCTSIZ', '0x60080008'), ('cv', 'ctrlbuf', '00 05 01 00 00 00 00 00'),
               ('hs', 'SETUP 00 05 01 …', 'r'), ('hs', 'ACK', 'l'), ('pk', [SEP('① SETUP 阶段（没有数据阶段）')] + setup_hs(0, '00 05 01 00 00 00 00 00'))]),
             ('状态事务是 IN：Hub 回 0 字节 DATA1，主机 ACK → Hub 改用地址 1；之后 HCCHAR0.DEVADDR（b28:22）= 1',
              '日志：root device 424:2514 class=9: GET_DESCRIPTOR(8) -> bMaxPacketSize0=64, SET_ADDRESS 1',
              [('rv', 'HCCHAR', '0x00008040'), ('rv', 'HCTSIZ', '0x40080000'), ('hs', 'IN', 'r'), ('hs', 'DATA1 0 B', 'l'),
               ('hs', 'ACK', 'r'), ('cv', 'hstate', 'Address · 地址 1'), ('pk', [SEP('③ 状态阶段（IN 0 B）')] + in0_hs(0))]),
             ('地址 1：GET_DESCRIPTOR(配置, 41)；令牌 ADDR = 1，CRC5 跟着变（11101）',
              '09 02 29 00 01 01 00 e0 01：总长 41 · 1 个接口 · 配置值 1 · e0 = 自供电 + 远程唤醒 · 2 mA',
              [('rv', 'HCCHAR', '0x00408040'), ('rv', 'HCTSIZ', '0x40080029'), ('hs', 'IN', 'r'), ('hs', 'DATA1 41 B', 'l'),
               ('cv', 'ctrlbuf', '09 02 29 00 01 01 00 e0 …'), ('pk', ctl_hs(1, '80 06 00 02 00 00 29 00', HUBCFG41)),
               ('code', ['09 04 00 00 01 09 00 01 00   接口 0 alt 0：1 个端点 · class 9 · proto 1（单 TT）',
                         '07 05 81 03 01 00 0c         EP 0x81 IN · 中断 · mps 1 · bInterval 12 → 2^11 微帧 = 256 ms',
                         '09 04 00 01 01 09 00 02 00   alt 1：proto 2（多 TT），xv6 用 alt 0'])]),
             ('SET_CONFIGURATION(1)：SETUP 00 09 01 00 00 00 00 00 → Hub 进入 Configured，下游口才能供电',
              '状态阶段：IN 令牌 + 0 字节 DATA1（同上一拍的格式）',
              [('rv', 'HCCHAR', '0x00400040'), ('rv', 'HCTSIZ', '0x60080008'), ('cv', 'ctrlbuf', '00 09 01 00 00 00 00 00'),
               ('hs', 'SETUP 00 09 01 …', 'r'), ('hs', 'ACK', 'l'), ('cv', 'hstate', 'Configured · 地址 1'),
               ('pk', ctl_hs(1, '00 09 01 00 00 00 00 00'))]),
             ('Hub 类请求 GET_DESCRIPTOR(Hub, 9)：SETUP a0 06 00 29 00 00 09 00 —— a0 = 读·类·设备，wValue 0x2900 = 类型 0x29',
              '09 29 04 0d 00 32 01 02 ff：4 个口 · wHubCharacteristics 0x000d · 上电到稳定 0x32×2 = 100 ms · 口 1 不可拔（板载）',
              [('rv', 'HCCHAR', '0x00408040'), ('rv', 'HCTSIZ', '0x40080009'), ('cv', 'ctrlbuf', '09 29 04 0d 00 32 01 02'),
               ('hs', 'SETUP a0 06 00 29 …', 'r'), ('hs', 'DATA1 09 29 04 …', 'l'),
               ('pk', ctl_hs(1, 'a0 06 00 29 00 00 09 00', '09 29 04 0d 00 32 01 02 ff'))]),
             ('SET_FEATURE(PORT_POWER, n)：SETUP 23 03 08 00 0n 00 00 00 —— 23 = 写·类·其他（口），bRequest 3，wValue 8，wIndex 口号',
              '对口 1..4 各发一次；之后口 3 有键盘就会在 wPortStatus 里看到“连接”',
              [('rv', 'HCCHAR', '0x00400040'), ('rv', 'HCTSIZ', '0x60080008'), ('cv', 'ctrlbuf', '23 03 08 00 03 00 00 00'),
               ('hs', 'SETUP 23 03 08 00 03 …', 'r'), ('hs', 'ACK', 'l'), ('cv', 'portst', '0x0100 供电'),
               ('pk', ctl_hs(1, '23 03 08 00 03 00 00 00'))]),
         ]),
    dict(n=3, col=PURP_S, title='Hub 口 3 复位 → split 路由 → 键盘地址 0 → 4 → 配置描述符 → SET_CONFIGURATION',
         ctx='启动上下文 · dwc2_init 扫 Hub 各口（HUB_GET_STATUS / SET_FEATURE(PORT_RESET)），再枚举口上的设备', lock='无',
         desc=['口 3 状态 0x0301：连接 + 供电 + 低速。PORT_RESET 后 0x0303（使能）。低速设备挂在高速 Hub 后面：主机不能直接用 1.5 Mb/s 说话，',
               '必须把事务交给 Hub 的 TT：SSPLIT（开始拆分，Hub ACK 表示收下）→ TT 在低速线上自己完成 → 主机过 2 个微帧发 CSPLIT 取结果。',
               '于是 usb_route[addr] = {hub 1, port 3, low_speed}，以后每次写 HCSPLT0 = 8000c083（CSPLIT 时 b16 = 1）。'],
         calls=[(0, 'control(1, 0xa3, GET_STATUS, 0, 3, buf, 4)', 'wPortStatus / wPortChange'),
                (0, 'control(1, 0x23, SET_FEATURE, PORT_RESET, 3)', '轮询到 Enable'),
                (0, 'control(1, 0x23, CLEAR_FEATURE, C_PORT_CONNECTION / C_PORT_RESET, 3)', ''),
                (0, 'usb_route[0] = {hub 1, port 3, low_speed 1}', '→ HCSPLT'),
                (0, 'get_device_descriptor(0) → SET_ADDRESS 4', '2a7a:8a47'),
                (1, 'channel_xfer(): SSPLIT ACK → udelay(125) → CSPLIT', 'NYET 再发 CSPLIT'),
                (0, 'GET_DESCRIPTOR(配置, 9) → (配置, 59)', '接口 0 = 3/1/1'),
                (0, 'control(4, 0x00, SET_CONFIGURATION, 1)', 'Configured')],
         logs=logs((614, 628), 629, 630, 650, 651, 653, (720, 720), 725),
         beats=[
             ('GET_STATUS(口 3)：SETUP 事务发给 Hub（地址 1，高速，不 split）—— a3 = 读·类·其他（口），wIndex 3，wLength 4',
              '紧接着 IN 事务取 4 字节',
              BASE_DWC + [('sw', 'boot'), ('ch', 'ch0'), ('cv', 'hstate', 'Configured · 地址 1'), ('cv', 'portst', '0x0100 供电'),
                          ('rv', 'HCSPLT', '0x00000000'), ('rv', 'HCCHAR', '0x00400040'), ('rv', 'HCTSIZ', '0x60080008'),
                          ('rv', 'HCDMA', 'ctrl_buf'), ('cv', 'ctrlbuf', 'a3 00 00 00 03 00 04 00'),
                          ('hs', 'SETUP a3 00 …', 'r'), ('hs', 'ACK', 'l'), ('pk', [SEP('① SETUP 阶段')] + setup_hs(1, 'a3 00 00 00 03 00 04 00'))]),
             ('Hub 回 01 03 01 00：wPortStatus 0x0301 = 连接 b0 + 供电 b8 + 低速 b9；wPortChange 0x0001 = C_CONNECTION',
              '日志：dwc2: hub port 3 status=301 change=1 → hub external port 3 connected',
              [('rv', 'HCCHAR', '0x00408040'), ('rv', 'HCTSIZ', '0x40080004'), ('hs', 'IN', 'r'), ('hs', 'DATA1 01 03 01 00', 'l'),
               ('cv', 'ctrlbuf', '01 03 01 00'), ('cv', 'portst', '0x0301 连接·供电·低速'), ('cv', 'portch', '0x0001 C_CONNECTION'),
               ('cv', 'state', 'Powered'), ('pk', [SEP('② 数据阶段（IN）')] + in_hs(1, '01 03 01 00') + [SEP('③ 状态阶段（OUT 0 B）')] + out0_hs(1))]),
             ('SET_FEATURE(PORT_RESET, 3)：23 03 04 00 03 00 00 00 → Hub 在口 3 的低速线上打 ≥10 ms SE0',
              '复位后键盘回到 Default 状态，只认地址 0',
              [('rv', 'HCCHAR', '0x00400040'), ('rv', 'HCTSIZ', '0x60080008'), ('cv', 'ctrlbuf', '23 03 04 00 03 00 00 00'),
               ('hs', 'SETUP 23 03 04 …', 'r'), ('mv', 'b:hub', 'b:kbd', 'SE0 复位', O_), ('cv', 'portst', '0x0311 复位中'),
               ('cv', 'state', 'Default'), ('cv', 'addr', '0'),
               ('pk', ctl_hs(1, '23 03 04 00 03 00 00 00') + [SEP('然后'), sig('Hub 口 3→键盘 · 复位（低速线）', 'D+/D−', 'SE0', '≥10 ms')])]),
             ('再 GET_STATUS → 03 03 11 00：0x0303 = +使能；change 0x0011 = C_CONNECTION + C_RESET（复位完成）',
              '完整的一次控制传输：SETUP 阶段 + IN 数据阶段 + OUT 0 字节状态阶段，共 9 个包',
              [('cv', 'ctrlbuf', '03 03 11 00'), ('cv', 'portst', '0x0303 连接·使能·低速'), ('cv', 'portch', '0x0011 C_CONN·C_RESET'),
               ('pk', ctl_hs(1, 'a3 00 00 00 03 00 04 00', '03 03 11 00'))]),
             ('CLEAR_FEATURE(C_PORT_CONNECTION, 3)：23 01 10 00 03 00 00 00；没有数据阶段，状态阶段是 IN 0 字节',
              'C_PORT_RESET 再来一遍，只是 wValue = 0x14（20）；两条之后 wPortChange = 0',
              [('cv', 'ctrlbuf', '23 01 10 00 03 00 00 00'), ('cv', 'portch', '0x0000'),
               ('pk', ctl_hs(1, '23 01 10 00 03 00 00 00'))]),
             ('低速 ⇒ split：usb_route[0] = {hub 1, port 3, low}，HCSPLT0 = 8000c083；HCCHAR0.LSPDDEV（b17）= 1',
              '8000c083 = SPLTENA b31 · XACTPOS b15:14 = 11（全部）· HUBADDR b13:7 = 1 · PRTADDR b6:0 = 3；CSPLIT 时再置 COMPSPLT b16',
              [('rv', 'HCSPLT', '0x8000c083'), ('rv', 'HCCHAR', '0x00020040'),
               ('code', ['usb_route[0] = { .hub = 1, .port = 3, .low_speed = 1 };',
                         'HCSPLT0 = SPLTENA | XACTPOS_ALL | HUBADDR(1) | PRTADDR(3) = 0x8000c083',
                         'HCCHAR0 |= LSPDDEV (b17)  → 0x00020040'])]),
             ('SSPLIT + SETUP：先发 SPLIT 令牌（Hub 1、SC=0 开始、口 3、S=1 低速、ET=00 控制），再接 SETUP 令牌和 DATA0；TT 收下回 ACK',
              'HCINT0 = 0x22（ACK | CHHLTD）—— 日志：ch0 SSPLIT ACK addr=0 in=0 hcint=22 hcsplt=8000c083 hcchar=20040',
              [('rv', 'HCTSIZ', '0x60080008'), ('cv', 'ctrlbuf', '80 06 00 01 00 00 08 00'), ('hs', 'SSPLIT', 'r', P_),
               ('hs', 'SETUP + DATA0', 'r'), ('hs', 'ACK', 'l'), ('rv', 'HCINT', '0x00000022'), ('cv', 'tt', 'SETUP 8 B 待转发'),
               ('pk', [SEP('① SETUP 阶段 · SSPLIT（高速）')] + ssplit_setup(0, '80 06 00 01 00 00 08 00'))]),
             ('TT 在 1.5 Mb/s 线上自己完成：SETUP 令牌 + DATA0 + 键盘 ACK（低速 SYNC 只有 8 位）',
              '这段主机看不见，DWC2 寄存器不变；TT 把结果（ACK）留在缓冲里等 CSPLIT 来取',
              [('mv', 'b:tt', 'b:kbd', 'SETUP + DATA0', O_), ('mv', 'b:kbd', 'b:tt', 'ACK', G_), ('cv', 'tt', '结果：ACK'),
               ('pk', [SEP('① SETUP 阶段 · TT↔键盘（低速）')] + ls_setup(0, '80 06 00 01 00 00 08 00'))]),
             ('过 2 个微帧发 CSPLIT（SC=1，HCSPLT0 = 8001c083）+ 同样的 SETUP 令牌 → TT 交回 ACK，SETUP 阶段完成',
              'HCINT0 = 0x21（XFERCOMPL | CHHLTD）；CSPLIT 不带数据包',
              [('rv', 'HCSPLT', '0x8001c083'), ('hs', 'CSPLIT + SETUP', 'r', P_), ('hs', 'ACK', 'l'), ('rv', 'HCINT', '0x00000021'),
               ('cv', 'tt', '空'), ('pk', [SEP('① SETUP 阶段 · CSPLIT（高速）'), spl(1, 0), tok('SETUP', 0, 0, '主机→Hub'), hsk('ACK', 'Hub TT→主机')])]),
             ('数据阶段：SSPLIT + IN（ACK）→ TT 问键盘 → 键盘 DATA1 8 字节 → CSPLIT + IN 取回；CSPLIT IN 主机不回握手',
              '12 01 10 01 00 00 00 08：bcdUSB 1.10 · class 0 · bMaxPacketSize0 = 8 —— 日志：CSPLIT complete addr=0 bytes=8/8 hcint=21',
              [('rv', 'HCSPLT', '0x8000c083'), ('rv', 'HCCHAR', '0x00028040'), ('rv', 'HCTSIZ', '0x40080008'),
               ('mv', 'b:tt', 'b:kbd', 'IN', O_), ('mv', 'b:kbd', 'b:tt', 'DATA1 8 B', G_), ('rv', 'HCSPLT', '0x8001c083'),
               ('hs', 'CSPLIT + IN', 'r', P_), ('hs', 'DATA1 12 01 10 01 …', 'l'), ('rv', 'HCINT', '0x00000021'),
               ('cv', 'ctrlbuf', '12 01 10 01 00 00 00 08'), ('cv', 'mps0', '8'), ('cv', 'desc', '设备前 8 B'),
               ('pk', sp_in(0, 0, 'DATA1', '12 01 10 01 00 00 00 08', '② 数据阶段（IN）'))]),
             ('状态阶段（OUT 0 字节 DATA1）也要拆三段：SSPLIT + OUT + DATA1 → TT ACK；TT 在低速线上发给键盘；CSPLIT 取回键盘的 ACK',
              '到这里 GET_DESCRIPTOR(8) 才算完：SETUP 阶段 10 个包、数据阶段 9 个、状态阶段 10 个，共 29 个（直连的高速 Hub 只要 9 个）',
              [('rv', 'HCSPLT', '0x8000c083'), ('rv', 'HCCHAR', '0x00020008'), ('rv', 'HCTSIZ', '0x40080000'),
               ('hs', 'SSPLIT + OUT', 'r', P_), ('mv', 'b:tt', 'b:kbd', 'OUT 0 B', O_), ('mv', 'b:kbd', 'b:tt', 'ACK', G_),
               ('hs', 'CSPLIT', 'r', P_), ('hs', 'ACK', 'l'), ('rv', 'HCINT', '0x00000021'),
               ('pk', sp_out0(0))]),
             ('GET_DESCRIPTOR(设备, 18)：mps 8，control() 一包一包发：8 + 8 + 2（DATA1/0/1，各自 SSPLIT/CSPLIT）',
              '7a 2a 47 8a 01 00 00 01 00 01：idVendor 2a7a · idProduct 8a47 · bcdDevice 0001 · iProduct 1 · 1 个配置',
              [('rv', 'HCCHAR', '0x00028008'), ('rv', 'HCTSIZ', '0x40080002'), ('cv', 'ctrlbuf', '7a 2a 47 8a 01 00 00 01'),
               ('cv', 'desc', '设备 18 B · 2a7a:8a47'),
               ('pk', [SEP('② 数据阶段：3 个 IN 事务（每个都拆 SSPLIT / 低速 / CSPLIT，这里只画低速线上的）')] +
                ls_in('DATA1', '12 01 10 01 00 00 00 08') + ls_in('DATA0', '7a 2a 47 8a 01 00 00 01') +
                ls_in('DATA1', '00 01'))]),
             ('SET_ADDRESS(4)：SSPLIT + SETUP 00 05 04 00 00 00 00 00 → TT 收下（ACK）→ 在低速线上转给键盘 → CSPLIT 取回 ACK',
              '00 = 写·标准·设备，bRequest 5，wValue 4；没有数据阶段',
              [('rv', 'HCSPLT', '0x8000c083'), ('rv', 'HCCHAR', '0x00020008'), ('rv', 'HCTSIZ', '0x60080008'),
               ('cv', 'ctrlbuf', '00 05 04 00 00 00 00 00'), ('hs', 'SSPLIT + SETUP', 'r', P_), ('hs', 'ACK', 'l'),
               ('mv', 'b:tt', 'b:kbd', 'SET_ADDRESS 4', O_), ('rv', 'HCINT', '0x00000022'),
               ('pk', sp_setup(0, '00 05 04 00 00 00 00 00'))]),
             ('状态阶段是 IN：CSPLIT + IN 取回 0 字节 DATA1 → 键盘改用地址 4；之后 HCCHAR0 = 0x01020008（DEVADDR 4 · LSPDDEV · mps 8）',
              '日志：hub port 3: PORT_RESET -> enabled low speed; route SPLIT via hub TT',
              [('rv', 'HCSPLT', '0x8001c083'), ('rv', 'HCCHAR', '0x00028008'), ('rv', 'HCTSIZ', '0x40080000'),
               ('hs', 'CSPLIT + IN', 'r', P_), ('hs', 'DATA1 0 B', 'l'), ('rv', 'HCINT', '0x00000021'),
               ('cv', 'state', 'Address'), ('cv', 'addr', '4'), ('rv', 'HCCHAR', '0x01020008'),
               ('pk', sp_in(0, 0, 'DATA1', [], '③ 状态阶段（IN 0 B）'))]),
             ('GET_DESCRIPTOR(配置, 59)：令牌 ADDR = 4；8 个 DATA 包（7×8 + 3），每包一对 SSPLIT/CSPLIT',
              '09 02 3b 00 02 01 00 a0 32：总长 59 · 2 个接口 · 配置值 1 · a0 = 总线供电 + 远程唤醒 · 100 mA',
              [('rv', 'HCCHAR', '0x01028008'), ('rv', 'HCTSIZ', '0x40080008'), ('cv', 'ctrlbuf', '09 02 3b 00 02 01 00 a0'),
               ('hs', 'CSPLIT + IN', 'r', P_), ('hs', 'DATA1 09 02 3b …', 'l'),
               ('pk', [SEP('② 数据阶段：第 1–3 个 IN 事务（低速线上；每个前后还有 SSPLIT / CSPLIT）')] +
                ls_in('DATA1', CFG59[0:8]) + ls_in('DATA0', CFG59[8:16]) + ls_in('DATA1', CFG59[16:24]))]),
             ('第 4、5 包里是键盘接口的端点：07 05 81 03 08 00 0a = EP1 IN · 中断 · mps 8 · 每 10 ms',
              '接口 0 = class 3 / sub 1 / proto 1（boot 键盘），HID 描述符说 report 描述符 64 B；接口 1 是多媒体键（EP2），xv6 不用',
              [('rv', 'HCTSIZ', '0x00080003'), ('cv', 'desc', '设备 18 B · 配置 59 B'),
               ('pk', [SEP('② 数据阶段：第 4、5、8 个 IN 事务（第 6、7 个同理）')] + ls_in('DATA0', CFG59[24:32]) +
                ls_in('DATA1', CFG59[32:40]) + ls_in('DATA0', CFG59[56:59]) +
                [SEP('③ 状态阶段：OUT 0 B，同 GET_DESCRIPTOR(8) 的状态阶段')]),
               ('code', ['09 04 00 00 01 03 01 01 00   接口 0：1 个端点 · class 3 sub 1 proto 1',
                         '09 21 10 01 00 01 22 40 00   HID 1.10 · report 描述符 64 B',
                         '07 05 81 03 08 00 0a         EP 0x81 IN · 中断(3) · mps 8 · bInterval 10',
                         '第 8 包只有 3 B（04 00 0a），HCTSIZ0 = 00080003（DATA0）'])]),
             ('SET_CONFIGURATION(1)：SSPLIT + SETUP 00 09 01 00 00 00 00 00 → 键盘进入 Configured，EP1 生效',
              '日志：kbd3: SET_CONFIGURATION 1 on addr 4 -> configured',
              [('rv', 'HCSPLT', '0x8000c083'), ('rv', 'HCCHAR', '0x01020008'), ('rv', 'HCTSIZ', '0x60080008'),
               ('cv', 'ctrlbuf', '00 09 01 00 00 00 00 00'), ('mv', 'b:tt', 'b:kbd', 'SET_CONFIG 1', O_),
               ('cv', 'state', 'Configured'), ('cv', 'cfg', '1'), ('rv', 'HCINT', '0x00000022'),
               ('pk', sp_setup(4, '00 09 01 00 00 00 00 00'))]),
         ]),
    dict(n=4, col=YEL_S, title='注册 usb_device → usb 总线 match → probe',
         ctx='启动上下文 · usb_device_register → bus_probe_device → usb_match / usb_probe（drivers/usb/core/usb.c）',
         lock='device / driver 链表锁',
         desc=['每个 boot-HID 接口发布一个 usb_device（usbH0..3）。usb_match 只比较 id_table 里 match_flags 指定的字段：',
               'CLASS | SUBCLASS | PROTOCOL = 3/1/1，不看 VID/PID。纯软件步骤，线上没有包。'],
         calls=[(0, 'usb_device_register(&usb_hid_child[0])', 'dev.bus = &usb_bus'),
                (1, 'device_register → 遍历 usb_bus 的驱动', ''),
                (2, 'usb_match(dev, drv)', 'c03 s01 p01 == id_table[0]'),
                (2, 'usb_probe(dev) → usbkbd_probe(udev)', '→ 步骤 5')],
         logs=logs((726, 728)),
         beats=[
             ('usb_device_register(usbH0)：地址 4、接口 0、class 3/1/1 挂到 usb 总线',
              '日志：kbd4: usb_device_register(usbH0) addr=4 intf=0 -> bus_type usb: match/probe',
              BASE_DWC + BASE_HUB + BASE_KBD + [('sw', 'boot'), ('mv', 'boot', 'usb', 'usb_device_register', P_), ('pk', []),
                                                ('code', ['usb_hid_child[0] = { .addr = 4, .intf = 0, .cls = 3,',
                                                          '                     .sub = 1, .proto = 1, .ep = 0x81, .mps = 8 };',
                                                          'usb_device_register(&usb_hid_child[0]);'])]),
             ('usb_match：(c3 s1 p1) 命中 usbhid-keyboard 的 id_table', '日志：usb_match: usbH0 (2a7a:8a47 c3s1p1) ~ id_table of driver usbhid-keyboard',
              [('sw', 'usb'), ('code', ['usb_match(dev, drv):', '  id->match_flags = CLASS | SUBCLASS | PROTOCOL',
                                        '  3 == 3 && 1 == 1 && 1 == 1 → 匹配'])]),
             ('usb_probe → usbkbd_probe(udev)：驱动拿到设备，进入步骤 5', '日志：usb_probe: dev->driver=usbhid-keyboard -> usbhid-keyboard->probe()',
              [('mv', 'usb', 'ukwq', 'probe', P_), ('hl', 'b:kbd')]),
         ]),
    dict(n=5, col=ORANGE_S, title='usbkbd_probe：SET_PROTOCOL / SET_IDLE（split 控制传输）→ 提交中断 URB → 布防通道 6',
         ctx='启动上下文 · usbkbd_probe → usb_submit_urb → dwc2_submit_urb → dwc2_interrupt_rx_start', lock='urb->lock · usb_lock',
         desc=['SET_PROTOCOL(0 = boot) 让报告固定 8 字节；SET_IDLE(0) 让键盘只在状态变化时回报告。两个都是类请求（21 = 写·类·接口），走 ch0 split。',
               'URB 提交后归 HCD：dwc2 把它放进 interrupt_rx[0]，写通道 6 的 HCSPLT/HCDMA/HCTSIZ/HCINTMSK、HAINTMSK |= b6，最后 HCCHAR6.CHENA。',
               '中断端点的 SPLIT 令牌 ET = 11；周期性 SSPLIT 没有握手（Hub 不回 ACK），DWC2 发完自己置 HCINT6 = 0x22。'],
         calls=[(0, 'control(4, 0x21, HID_SET_PROTOCOL, 0, 0)', ''),
                (0, 'control(4, 0x21, HID_SET_IDLE, 0, 0)', ''),
                (0, 'input_register_device(kbd->input)', '/dev/input/event0'),
                (0, 'usb_fill_int_urb(urb, udev, 1, report, 8, usbkbd_irq_complete, kbd, 10)', ''),
                (0, 'usb_submit_urb(urb)', 'IDLE → SUBMITTED'),
                (1, 'dwc2_submit_urb(urb)', 'interrupt_rx[0].pending = 1'),
                (2, 'dwc2_interrupt_schedule_locked()', '轮转选一个 pending'),
                (3, 'dwc2_interrupt_rx_start(req)', 'HCSPLT/HCDMA/HCTSIZ/HAINTMSK/HCCHAR')],
         logs=logs(729, (732, 733), (736, 743)),
         beats=[
             ('SET_PROTOCOL(0)：SETUP 21 0b 00 00 00 00 00 00 —— 21 = 写·类·接口，bRequest 0x0b，wValue 0 = boot，wIndex 接口 0',
              '和步骤 3 一样走 SSPLIT → TT → CSPLIT；状态阶段 IN 0 字节',
              BASE_DWC + BASE_HUB + BASE_KBD + [('sw', 'boot'), ('ch', 'ch0'), ('rv', 'HCSPLT', '0x8000c083'),
                                                ('rv', 'HCCHAR', '0x01020008'), ('rv', 'HCTSIZ', '0x60080008'),
                                                ('rv', 'HCDMA', 'ctrl_buf'), ('cv', 'ctrlbuf', '21 0b 00 00 00 00 00 00'),
                                                ('hs', 'SSPLIT + SETUP', 'r', P_), ('mv', 'b:tt', 'b:kbd', 'SET_PROTOCOL', O_),
                                                ('cv', 'proto', 'boot（8 B 报告）'),
                                                ('pk', sp_setup(4, '21 0b 00 00 00 00 00 00'))]),
             ('SET_IDLE(0)：SETUP 21 0a 00 00 00 00 00 00 —— wValue 高字节 0 = 不定时重发，只有按键变化才回报告',
              '所以没按键时每次 IN 都是 NAK（步骤 6）',
              [('cv', 'ctrlbuf', '21 0a 00 00 00 00 00 00'), ('mv', 'b:tt', 'b:kbd', 'SET_IDLE 0', O_), ('cv', 'idle', '0（只报变化）'),
               ('pk', sp_setup(4, '21 0a 00 00 00 00 00 00'))]),
             ('input_register_device → event0；usb_fill_int_urb：report[8] 在 DDR 0x003de080，完成回调 usbkbd_irq_complete，间隔 10',
              '日志：usb_fill_int_urb(ep1, buf=report[8], complete=usbkbd_irq_complete, interval=10)',
              [('sw', 'ukwq'), ('cv', 'report', '00 00 00 00 00 00 00 00'), ('hl', 'ddr'), ('pk', [])]),
             ('usb_submit_urb → dwc2_submit_urb：interrupt_rx[0] = {addr 4, ep1, mps 8, split hub1/port3}，pending = 1',
              '通道 6 空闲 → 立刻 dwc2_interrupt_rx_start',
              [('mv', 'ukwq', 'dwc2', 'usb_submit_urb', B_), ('ch', 'ch6'), ('rv', 'HCINT', '0x00000000'),
               ('code', ['dwc2_submit_urb(urb):   🔒 usb_lock', '  req = &interrupt_rx[0]; req->urb = urb; req->pending = 1;',
                         '  dwc2_interrupt_schedule_locked() → dwc2_interrupt_rx_start(req)'])]),
             ('写通道 6：HCSPLT6 = 8000c083、HCDMA6 = c03de080（0xc0000000 | report 物理地址）、HCTSIZ6 = 00080008（DATA0 · 1 包 · 8 B）',
              'HCINTMSK6 开 XFERCOMPL/CHHLTD/NAK/ACK…，HAINTMSK |= b6',
              [('rv', 'HCSPLT', '0x8000c083'), ('rv', 'HCDMA', '0xc03de080'), ('rv', 'HCTSIZ', '0x00080008'),
               ('rv', 'HAINTMSK', '0x00000040')]),
             ('最后写 HCCHAR6 = 810e8808：CHENA · DEVADDR 4 · EPTYPE 3（中断）· LSPDDEV · EPDIR IN · EPNUM 1 · MPS 8 → 通道开跑',
              '第一个事务：SPLIT（ET=11 中断）+ IN 令牌（ADDR 4 ENDP 1）；周期 SSPLIT 没有握手',
              [('rv', 'HCCHAR', '0x810e8808'), ('hs', 'SSPLIT + IN', 'r', P_), ('cv', 'ep1', '轮询中（每 10 ms）'),
               ('pk', [SEP('中断 IN 事务 · SSPLIT（高速）'), spl(0, 3), tok('IN', 4, 1, '主机→Hub'),
                       sig('Hub TT→主机', '握手', '—', '无（周期 SSPLIT）', 'sof')]),
               ('code', ['810e8808 = CHENA b31 | DEVADDR(4) b28:22 | EC b21:20=1',
                         '         | EPTYPE(3) b19:18 | LSPDDEV b17 | EPDIR b15 | EPNUM(1) | MPS(8)',
                         'dwc2: ch6 armed addr=4 ep=1 split=8000c083 hcchar=10e8808'])]),
         ]),
    dict(n=6, col='#0d5a61', title='通道 6 轮询：SSPLIT → IRQ 快路径 CSPLIT → 没按键 = NAK → 10 ms 后再布防',
         ctx='硬件发包 + 中断上下文（split 快路径）+ kworker（system_wq / dwc2_periodic_wq）', lock='usb_lock',
         desc=['DWC2 没有周期调度表：一次只跑一个事务。SSPLIT 发完 HCINT6 = 0x22 → IRQ 9；dwc2_irq 的快路径在中断里等 2 个微帧，',
               '把 HCSPLT6 改成 8001c083 再置 CHENA 发 CSPLIT（时间窗只有几个微帧，不能交给 kworker）。',
               'TT 交回 NAK → HCINT6 = 0x12，交给 system_wq，再由 dwc2_periodic_wq 隔 1 jiffy（10 ms）重新布防；DATA 不翻转。'],
         calls=[(0, 'dwc2_irq() → dwc2_interrupt_rx_irq_fast()', 'SSPLIT ACK：等 2 微帧 → CSPLIT'),
                (1, 'wr(HCSPLT6, … | COMPSPLT); wr(HCCHAR6, … | CHENA)', '8001c083'),
                (0, 'dwc2_irq(): HCINT6 = NAK → HAINTMSK &= ~b6', ''),
                (1, 'schedule_work(&interrupt_rx[0].work)', 'system_wq'),
                (0, 'dwc2_interrupt_urb_work → rx_complete(): NAK', 'release ch6'),
                (1, 'mod_delayed_work(&dwc2_periodic_wq, &req->retry_work, 1)', '10 ms'),
                (0, 'dwc2_interrupt_retry_work() → rx_start()', '再 SSPLIT')],
         logs=[],
         beats=[
             ('SSPLIT + IN：通道 6 发 SPLIT（Hub 1、SC=0、口 3、低速、ET=11 中断）+ IN（ADDR 4，ENDP 1）；没有握手',
              'DWC2 发完就停：HCINT6 = 0x22 → HAINT b6 → GINTSTS.HCHINT → IRQ 9',
              BASE_RUN + [('rv', 'HCTSIZ', '0x00080008'), ('cv', 'ep1', '轮询中（每 10 ms）'), ('hs', 'SSPLIT + IN', 'r', P_),
                          ('rv', 'HCINT', '0x00000022'), ('rv', 'HAINT', '0x00000040'), ('rv', 'GINTSTS', 'HCHINT b25'),
                          ('cv', 'tt', 'IN 待转发'), ('mv', 'r:HAINT', 'irq', 'IRQ 9', R_),
                          ('pk', [SEP('SSPLIT（高速）'), spl(0, 3), tok('IN', 4, 1, '主机→Hub'),
                                  sig('Hub TT→主机', '握手', '—', '无（周期 SSPLIT）', 'sof')])]),
             ('TT 在低速线上问键盘：IN 令牌（ADDR 4，ENDP 1，低速）→ 键盘没变化，回 NAK',
              '这一段主机看不到；TT 把 NAK 存着',
              [('mv', 'b:tt', 'b:kbd', 'IN', O_), ('mv', 'b:kbd', 'b:tt', 'NAK', R_), ('cv', 'tt', '结果：NAK'),
               ('pk', [SEP('TT↔键盘（低速）'), tok('IN', 4, 1, 'TT→键盘', False), hsk('NAK', '键盘→TT', False)])]),
             ('IRQ 9 快路径：🔒 usb_lock，等 2 个微帧，HCSPLT6 = 8001c083 再 CHENA → CSPLIT + IN；TT 交回 NAK',
              'HCINT6 = 0x12（NAK | CHHLTD）：没有数据，DMA 0 字节',
              [('sw', 'irq'), ('rv', 'HCSPLT', '0x8001c083'), ('mv', 'irq', 'dwc2', 'CSPLIT', R_), ('hs', 'CSPLIT + IN', 'r', P_),
               ('hs', 'NAK', 'l', R_), ('rv', 'HCINT', '0x00000012'), ('cv', 'tt', '空'),
               ('pk', [SEP('CSPLIT（高速）'), spl(1, 3), tok('IN', 4, 1, '主机→Hub'), hsk('NAK', 'Hub TT→主机')])]),
             ('dwc2_irq：HAINTMSK &= ~b6（防止重入），schedule_work → system_wq；kworker 读到 NAK，放掉通道 6',
              'mod_delayed_work(dwc2_periodic_wq, retry_work, 1 jiffy = 10 ms)',
              [('rv', 'HAINTMSK', '0x00000000'), ('mv', 'irq', 'kw', 'schedule_work', R_), ('sw', 'kw'), ('pk', [])]),
             ('10 ms 后 retry_work：HCSPLT6 回 8000c083，HCTSIZ6 仍是 DATA0（NAK 不翻转），HAINTMSK |= b6，CHENA → 回到第 1 拍',
              '没按键时就这样一圈一圈：每圈 2 次 IRQ 9、约 20 次寄存器访问、0 字节 DMA',
              [('mv', 'kw', 'dwc2', '10 ms 后 CHENA', B_), ('rv', 'HCSPLT', '0x8000c083'), ('rv', 'HAINTMSK', '0x00000040'),
               ('rv', 'HCINT', '0x00000000'), ('pk', [SEP('又一次 SSPLIT'), spl(0, 3), tok('IN', 4, 1, '主机→Hub')])]),
         ]),
    dict(n=7, col=RED, title='按下 l：键盘回 DATA0 报告 → DMA 进 DDR → XFERCOMPL → IRQ 9（上半部）',
         ctx='硬件 + 中断上下文 · el1 IRQ 向量 → devintr() → IRQ_PENDING_1 b9 → dwc2_irq()', lock='usb_lock（快路径）',
         desc=['按下 l，键盘扫描矩阵变了，下一次 IN 就回 8 字节 DATA0：00 00 0f 00 00 00 00 00（0x0f = 键码 l）。',
               'CSPLIT 拿到数据后 DWC2 经 FIFO 和 AHB 主口把 8 字节 DMA 到 0x003de080，HCINT6 = 0x23，HAINT b6 → GINTSTS.HCHINT → IRQ 9。',
               'dwc2_irq 不处理数据：屏蔽 HAINTMSK b6，schedule_work 交给 system_wq。'],
         calls=[(0, 'devintr(): irq == DWC2_IRQ (9)', 'trap.c'),
                (1, 'dwc2_irq()', ''),
                (2, 'GINTSTS & GINTMSK & HCHINT ; ch = HAINT & HAINTMSK', '= 0x40'),
                (2, 'dwc2_interrupt_rx_irq_fast()', 'XFERCOMPL → 0（交给下半部）'),
                (2, 'wr(HAINTMSK, ~ch); dwc2_irq_pending |= ch', ''),
                (2, 'schedule_work(&interrupt_rx[0].work)', 'system_wq')],
         logs=[],
         beats=[
             ('按下 l：键盘准备好 00 00 0f 00 00 00 00 00 —— [修饰键][保留][键 1…6]，0x0f = l',
              '下一次 IN 就不是 NAK 了',
              BASE_RUN + [('rv', 'HCTSIZ', '0x00080008'), ('rv', 'HCINT', '0x00000000'), ('cv', 'ep1', '00 00 0f 00 00 00 00 00'),
                          ('hl', 'b:kbd'), ('pk', [])]),
             ('SSPLIT + IN（HCINT6 = 0x22）→ TT 问键盘 → 键盘回 DATA0 8 字节，TT 回 ACK（低速）',
              '低速数据包：SYNC 8 位 · PID C3 · 8 字节 · CRC16 · EOP',
              [('hs', 'SSPLIT + IN', 'r', P_), ('rv', 'HCINT', '0x00000022'), ('mv', 'b:tt', 'b:kbd', 'IN', O_),
               ('mv', 'b:kbd', 'b:tt', 'DATA0 8 B', G_), ('cv', 'tt', 'DATA0 8 B'),
               ('pk', [SEP('SSPLIT（高速）'), spl(0, 3), tok('IN', 4, 1, '主机→Hub'),
                       sig('Hub TT→主机', '握手', '—', '无（周期 SSPLIT）', 'sof'), SEP('TT↔键盘（低速）'),
                       tok('IN', 4, 1, 'TT→键盘', False),
                       dat('DATA0', '00 00 0f 00 00 00 00 00', '键盘→TT', False), hsk('ACK', 'TT→键盘', False)])]),
             ('IRQ 快路径发 CSPLIT + IN → TT 交回 DATA0 8 字节（高速）→ DWC2 经 FIFO、AHB 主口 DMA 到 DDR 0x003de080',
              'HCINT6 = 0x23（XFERCOMPL | CHHLTD | ACK）；HCTSIZ6 剩余 0，下一次 PID 是 DATA1',
              [('rv', 'HCSPLT', '0x8001c083'), ('hs', 'CSPLIT + IN', 'r', P_), ('hs', 'DATA0 00 00 0f …', 'l'),
               ('mv', 'dwc2', 'ddr', 'DMA 8 B', O_), ('cv', 'report', '00 00 0f 00 00 00 00 00'), ('rv', 'HCINT', '0x00000023'),
               ('rv', 'HCTSIZ', '0x40000000'), ('cv', 'tt', '空'),
               ('pk', [SEP('CSPLIT（高速，主机不回握手）')] + csplit_in(4, 1, 'DATA0', '00 00 0f 00 00 00 00 00', et=3))]),
             ('HCINT6 & HCINTMSK6 → HAINT b6 → GINTSTS.HCHINT（b25）→ ARMCTRL IRQ_PENDING_1 b9 → 本地中断控制器 → CPU IRQ',
              'devintr() 看到 9 → dwc2_irq()',
              [('rv', 'HAINT', '0x00000040'), ('rv', 'GINTSTS', 'HCHINT b25'), ('mv', 'r:HAINT', 'irq', 'IRQ 9', R_), ('sw', 'irq'),
               ('pk', []), ('code', ['ARMCTRL 0x3f00b204 IRQ_PENDING_1 bit9 = 1', 'CORE0_IRQ_SOURCE 0x40000060 bit8 = GPU',
                                     'devintr() → dwc2_irq()'])]),
             ('dwc2_irq：HAINTMSK &= ~b6（防重入风暴），dwc2_irq_pending |= b6，schedule_work → system_wq；中断上下文不 printf',
              '数据已经在 DDR 里了，但 cache 里可能还是旧值：要等下半部 dc ivac',
              [('rv', 'HAINTMSK', '0x00000000'), ('mv', 'irq', 'kw', 'schedule_work', R_),
               ('code', ['dwc2_irq():', '  ch = rd(HAINT) & rd(HAINTMSK);        // 0x40',
                         '  wr(HAINTMSK, rd(HAINTMSK) & ~ch); dwc2_irq_pending |= ch;',
                         '  schedule_work(&interrupt_rx[0].work);'])]),
         ]),
    dict(n=8, col=PURP_S, title='dwc2 下半部：读结果、翻转 DATA toggle、cache 失效、归还 URB',
         ctx='kworker（system_wq）· dwc2_interrupt_urb_work → dwc2_interrupt_rx_complete → usb_hcd_giveback_urb',
         lock='usb_lock → urb->lock（回调前释放）',
         desc=['🔒 usb_lock 读 HCINT6 = 0x23、HCTSIZ6 剩余 0 → 实收 8 字节；收到 1 个包 → interrupt_in_toggle ^= 1（下次 DATA1）。',
               'dc ivac 让 report[] 的 cache 行失效，CPU 才看得到 DMA 写进去的值。放掉通道 6 给别的中断端点，',
               'usb_hcd_giveback_urb：URB 状态 SUBMITTED → IDLE，调用 usbkbd_irq_complete，它只 queue_work(usbkbd_wq)。'],
         calls=[(0, 'dwc2_interrupt_urb_work(work)', ''),
                (1, 'dwc2_interrupt_rx_complete(req)', 'XFERCOMPL，8 字节'),
                (2, 'cache_invalidate_range(report, 8)', 'dc ivac'),
                (2, 'dwc2_interrupt_release_locked + schedule_locked', '通道 6 空出'),
                (1, 'usb_hcd_giveback_urb(urb, 0, 8)', 'urb->state = IDLE'),
                (2, 'urb->complete(urb) = usbkbd_irq_complete', '🔒 kbd->lock'),
                (3, 'queue_work(&usbkbd_wq, &kbd->rx_work)', '')],
         logs=[],
         beats=[
             ('system_wq：🔒 usb_lock，读 HCINT6 = 0x23（完成），HCTSIZ6 = 0x40000000（剩 0 字节，下次 PID = DATA1）',
              '8 − 0 = 8 字节到手；写 HCINT6 = 0x3fff 清状态',
              BASE_RUN + [('rv', 'HAINTMSK', '0x00000000'), ('rv', 'HCINT', '0x00000023'), ('rv', 'HCTSIZ', '0x40000000'),
                          ('cv', 'report', '00 00 0f 00 00 00 00 00'), ('sw', 'kw'), ('pk', []),
                          ('code', ['dwc2_interrupt_rx_complete(req):   🔒 usb_lock', '  hcint = rd(HCINT(6));      // 0x23',
                                    '  left = rd(HCTSIZ(6)) & 0x7ffff; got = 8 - left;   // 8'])]),
             ('interrupt_in_toggle ^= 1 → 下一次 DATA1；cache_invalidate_range(report, 8)：dc ivac 丢掉旧 cache 行',
              '不做这一步，CPU 可能读到 DMA 之前的旧报告',
              [('mv', 'ddr', 'kw', 'dc ivac', O_), ('rv', 'HCINT', '0x00000000'),
               ('code', ['req->toggle ^= 1;                 // DATA0 → DATA1', 'cache_invalidate_range(report, 8);   // dc ivac ×1 行'])]),
             ('放掉通道 6（interrupt_rx 轮转里如果有别的 pending 端点，现在轮到它）；usb_hcd_giveback_urb：URB 还给键盘驱动',
              'usbkbd_irq_complete 只 🔒 kbd->lock 记状态，然后 queue_work(usbkbd_wq)',
              [('rv', 'HCCHAR', '0x010e8808'), ('cv', 'ep1', '等待再提交'), ('mv', 'kw', 'ukwq', 'queue_work', B_),
               ('code', ['dwc2_interrupt_release_locked(req);', 'usb_hcd_giveback_urb(urb, 0, 8);   // SUBMITTED → IDLE',
                         '  → usbkbd_irq_complete(urb) → queue_work(&usbkbd_wq, &kbd->rx_work)'])]),
         ]),
    dict(n=9, col=GREEN_S, title='usbkbd_rx_work：报告差分 → consoleintr / input 事件 → 重新提交 URB（DATA1）',
         ctx='kworker（usbkbd_wq）· usbkbd_rx_work → consoleintr()（tty）+ input_report_key / input_sync（evdev）',
         lock='kbd->lock · cons.lock · input dev->lock',
         desc=['和上一份报告比：新出现的 usage = 按下，消失的 = 松开。0x0f 是新按下 → 查表得 \'l\' → consoleintr(\'l\')：回显、存进 cons.buf；',
               '回车时 wakeup(&cons.r)，sh 的 read 返回。同时给 evdev 报 KEY_L。最后 usb_submit_urb 重新挂上，这次 PID 是 DATA1。'],
         calls=[(0, 'usbkbd_rx_work(work)', ''),
                (1, 'for 新 usage: usbkbd_key(kbd, mod, 0x0f)', "keymap[0x0f] = 'l'"),
                (2, "consoleintr('l')", '🔒 cons.lock · echo · cons.buf'),
                (2, 'input_report_key(input, KEY_L, 1)', 'evdev'),
                (1, 'input_sync(input)', 'EV_SYN'),
                (1, 'usb_submit_urb(kbd->irq_urb)', '→ dwc2_submit_urb → 通道 6')],
         logs=[],
         beats=[
             ('usbkbd_wq：🔒 kbd->lock，old = 00…，new = 00 00 0f …：0x0f 新出现 = 按下 l',
              '修饰键字节 0 = 没有 Shift/Ctrl',
              BASE_RUN + [('rv', 'HAINTMSK', '0x00000000'), ('rv', 'HCTSIZ', '0x40000000'), ('cv', 'report', '00 00 0f 00 00 00 00 00'),
                          ('sw', 'ukwq'), ('pk', []),
                          ('code', ['usbkbd_rx_work(work):   🔒 kbd->lock', '  for k in new[2..7] not in old[2..7]: usbkbd_key(kbd, new[0], k)',
                                    "  0x0f → keymap → 'l'"])]),
             ("consoleintr('l')：🔒 cons.lock，回显 l、存进 cons.buf；同时 input_report_key(KEY_L, 1) + input_sync",
              '一行结束（回车）才 wakeup(&cons.r) 唤醒 sh 的 read',
              [('mv', 'ukwq', 'sh', "consoleintr('l')", YEL_S), ('sw', 'sh')]),
             ('usb_submit_urb → 通道 6 再布防：HCTSIZ6 = 40080008（DATA1 · 1 包 · 8 B），HAINTMSK |= b6，HCCHAR6 CHENA',
              '回到步骤 6 的轮询；松开 l 时键盘回 DATA1 全 0 报告，差分得到“松开”，只给 evdev 发 KEY_L 0',
              [('mv', 'ukwq', 'dwc2', 'usb_submit_urb', B_), ('rv', 'HCTSIZ', '0x40080008'), ('rv', 'HAINTMSK', '0x00000040'),
               ('rv', 'HCCHAR', '0x810e8808'), ('rv', 'HCSPLT', '0x8000c083'), ('cv', 'ep1', '轮询中（每 10 ms）'),
               ('hs', 'SSPLIT + IN', 'r', P_), ('pk', [SEP('SSPLIT（高速）'), spl(0, 3), tok('IN', 4, 1, '主机→Hub')])]),
             ('松开 l：下一份报告 00 00 00 00 00 00 00 00（DATA1）→ 0x0f 消失 = 松开；不产生字符',
              'PID 又换回 DATA0',
              [('cv', 'ep1', '00 00 00 00 00 00 00 00'), ('cv', 'report', '00 00 00 00 00 00 00 00'),
               ('pk', sp_in(4, 1, 'DATA1', '00 00 00 00 00 00 00 00', '中断 IN 事务', et=3))]),
         ]),
]


# ------------------------------------------------------------------ card drawing
class Doc:
    def __init__(self):
        self.o = []

    def t(self, x, y, s, size=13, fill='#1f2328', anchor='start', bold=False, mono=False):
        fam = f' font-family="{MONO}"' if mono else ''
        self.o.append(f'<text x="{x:.1f}" y="{y:.1f}" font-size="{size}" fill="{fill}" text-anchor="{anchor}" '
                      f'font-weight="{"bold" if bold else "normal"}"{fam} xml:space="preserve">{e(s)}</text>')

    def r(self, x, y, w, h, fill, stroke, sw=1.2, rx=8):
        self.o.append(f'<rect x="{x:.1f}" y="{y:.1f}" width="{w:.1f}" height="{h:.1f}" rx="{rx}" fill="{fill}" '
                      f'stroke="{stroke}" stroke-width="{sw}"/>')


def strip_h(c):
    rows = max([2] + [pk_rows(a[1]) for _, _, acts in c['beats'] for a in acts if a[0] == 'pk'])
    return rows * 106 + 30


def card_h(c):
    h = 70 + 18 * len(c['desc']) + 12 + 18 * len(c['calls']) + 10
    if c['logs']:
        h += 34 + 16 * len(c['logs'])
    return h + rs.PANEL_H + strip_h(c) + 24


def draw_card(d, y, c, specs):
    h = card_h(c)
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
        d.t(CX + 34, yy + 8, '3B+ 实板日志（make USBKBD_TRACE=2，pi3bplus-usbkbd-bytes-trace2.log，行尾按 80 列截断）', 11, '#777')
        for i, l in enumerate(c['logs']):
            d.t(CX + 34, yy + 26 + 16 * i, l[:150], 11.2, '#1b3a57', mono=True)
        yy += lh + 8
    p = rs.Panel(f's{c["n"]}', PX, yy, f'逐步演示 · 步骤 {c["n"]}（DWC2 寄存器 · Hub / 键盘状态 · 线上的包）', '', pkt=strip_h(c))
    p.build()
    specs[p.id] = p.spec(c['beats'])
    d.o += p.o
    return y + h + 18


CONCEPT = [
    ('包：最小单位，PID 低 4 位是类型、高 4 位是它的反码（括号里是线上那个字节）', B_, [
        ('令牌', 'OUT E1 · IN 69 · SOF A5 · SETUP 2D', '只带 ADDR(7) + ENDP(4) + CRC5；SOF 带 11 位帧号'),
        ('数据', 'DATA0 C3 · DATA1 4B · DATA2 87 · MDATA 0F', '0–1024 字节 + CRC16；DATA2/MDATA 只在高速同步 / 高带宽传输里用'),
        ('握手', 'ACK D2 · NAK 5A · STALL 1E · NYET 96', '只有 PID，没有地址和 CRC'),
        ('特殊', 'SPLIT 78 · PING B4 · PRE / ERR 3C', 'SPLIT、PING、ERR 只在高速线上；PRE 是全速主机对低速设备的前缀')]),
    ('事务：一个令牌开头的“一问一答”—— 不一定是 3 个包', R_, [
        ('SETUP', '3 包：SETUP + DATA0（8 B）+ ACK', '设备必须 ACK，不许 NAK'),
        ('IN', '3 包：IN + DATA + 主机 ACK；或 2 包：IN + NAK / STALL', '没数据（键盘没按键）就是 2 包'),
        ('OUT', '3 包：OUT + DATA + ACK / NAK / STALL / NYET', 'NYET 只在高速'),
        ('同步 IN/OUT', '2 包：令牌 + DATA，没有握手', '错了也不重传'),
        ('PING', '2 包：PING + ACK / NAK（高速）', '先问“有空吗”再发 OUT 数据'),
        ('SOF', '1 包，不算事务', '没人回应，只给大家对时'),
        ('出错', '少了握手：接收方 CRC 错或超时就不回应', '主机重试，连续 3 次出错才放弃（HCINT.XACTERR）'),
        ('SPLIT', 'SSPLIT 事务 + TT 在低速线上的事务 + CSPLIT 事务', 'SPLIT 令牌是前缀；周期性 SSPLIT 没有握手')]),
    ('传输：驱动发起的一次请求 —— 只有控制传输分“阶段”', G_, [
        ('控制', 'SETUP 阶段 → 数据阶段（可无）→ 状态阶段', 'GET_DESCRIPTOR / GET_STATUS：3 个阶段；SET_ADDRESS / SET_CONFIG 无数据：2 个'),
        ('', 'SETUP 阶段 = 1 个 SETUP 事务；数据阶段 = 0..N 个同方向事务', '数据阶段从 DATA1 开始，DATA1/0 交替；按 mps 切包'),
        ('', '状态阶段 = 1 个反方向的 0 字节事务，固定 DATA1', '读请求的状态阶段是 OUT，写请求 / 无数据的是 IN'),
        ('批量', '没有阶段：同方向的一串 IN（或 OUT）事务', '按 mps 切包，凑够长度或遇到短包结束；NAK 就重试（usb-net、MT7601U）'),
        ('中断', '没有阶段：每个 bInterval 一次事务，通常 1 个包', '键盘 EP1、Hub 状态 EP1；没变化就是 NAK'),
        ('同步', '没有阶段：每个（微）帧一次事务，无握手', '摄像头、音频；保证带宽，不保证送达'),
        ('结论', '阶段只属于控制传输；每个阶段由完整的事务组成', '不会有“半个事务”：SETUP / 状态阶段各 1 个，数据阶段 0..N 个'),
        ('DWC2', '一个通道一次跑一个阶段：HCTSIZ 的 PKTCNT 个包，起始 PID 由 HCTSIZ.PID 给',
         'split 时 xv6 每个包单独跑一次（每包一对 SSPLIT / CSPLIT）')]),
]


LAYERS = [
    ('传输', '驱动发起的一次请求', ['控制 / 批量 / 中断 / 同步', '例：一次 GET_DESCRIPTOR'], G_),
    ('阶段', '只有控制传输有', ['SETUP（1 个事务）· 数据（0..N）', '· 状态（1 个，反方向 0 B）'], O_),
    ('逻辑事务', '令牌开头的一问一答', ['SETUP / IN / OUT 事务', '数据超过 mps 就拆成多个'], R_),
    ('线上事务', '真正在线上跑的', ['直连：1 个；经 TT：3 个', 'SSPLIT · 低速 · CSPLIT', '另加 NAK / NYET 重试'], P_),
    ('包', '1–3 个', ['令牌 · 数据 · 握手', 'SYNC 开头，EOP 结尾'], B_),
    ('位 / 线态', 'D+ / D− 上的电平', ['NRZI：0 翻转，1 不变', 'J / K / SE0（见下面时序图）'], GREY_S),
]
LAYER_EX = [
    ('Hub 的 GET_DESCRIPTOR(设备, 18)', '64', '1 个（18 B 一包装下）', '1 个 · 3 包', '阶段 = 事务'),
    ('键盘的 GET_DESCRIPTOR(设备, 8)', '8', '1 个', '3 个 · 9 包', '逻辑上 1 个，线上拆 3 段'),
    ('键盘的 GET_DESCRIPTOR(设备, 18)', '8', '3 个：8 + 8 + 2（DATA1/0/1）', '9 个 · 27 包', '数据阶段 ≠ 一个事务'),
    ('键盘的 GET_DESCRIPTOR(配置, 59)', '8', '8 个：7 × 8 + 3', '24 个 · 72 包', ''),
    ('SET_ADDRESS / SET_CONFIGURATION / SET_IDLE', '—', '0 个（没有数据阶段）', '0', '只有 SETUP + 状态 2 个阶段'),
]


def layers(d, y):
    d.t(CX + 22, y + 20, '层次：一次传输一直拆到 D+/D− 上的电平', 13.5, '#1f2328', bold=True)
    y += 34
    bw, gap = 196, 26
    for i, (name, sub, lines, col) in enumerate(LAYERS):
        x = CX + 22 + i * (bw + gap)
        d.r(x, y, bw, 98, '#fff', col, 1.6, 8)
        d.t(x + bw / 2, y + 22, name, 14, col, 'middle', True)
        d.t(x + bw / 2, y + 40, sub, 11.5, GREY_S, 'middle')
        for k, l in enumerate(lines):
            d.t(x + bw / 2, y + 60 + k * 16, l, 11.5, '#1f2328', 'middle')
        if i:
            d.o.append(f'<path d="M{x - gap + 3},{y + 49} H{x - 5}" stroke="#57606a" stroke-width="1.6"/>'
                       f'<path d="M{x - 11},{y + 44} L{x - 4},{y + 49} L{x - 11},{y + 54}" fill="none" stroke="#57606a" stroke-width="1.6"/>')
    y += 118
    cols = [CX + 40, CX + 400, CX + 450, CX + 720, CX + 880]
    for x, h in zip(cols, ['请求', 'mps', '数据阶段里的逻辑事务', '数据阶段的线上事务', '说明']):
        d.t(x, y, h, 12, GREY_S, bold=True)
    for r in LAYER_EX:
        y += 20
        for k, (x, v) in enumerate(zip(cols, r)):
            d.t(x, y, v, 12.2, '#1f2328' if k != 4 else R_, mono=(k == 1))
    y += 16
    d.t(CX + 40, y + 4, '线上事务按数据阶段算；整个请求还要加 SETUP 阶段和状态阶段（经 TT 各 3 个线上事务、10 个包）。'
        'DWC2：一次通道运行跑完一个阶段（HCTSIZ.PKTCNT 个包），split 时 xv6 每包一次。', 11.8, GREY_S)
    return y + 20


def nrzi_packet():
    """IN token to addr 4 / EP1 on the low-speed wire: bit list with field names, stuffing and NRZI states"""
    fields = [('SYNC', [0] * 7 + [1])]
    lsb = lambda v, n: [(v >> i) & 1 for i in range(n)]
    pid = PIDV['IN'] | ((~PIDV['IN'] & 0xf) << 4)
    fields += [('PID 69（IN）', lsb(pid, 8)), ('ADDR 4', lsb(4, 7)), ('ENDP 1', lsb(1, 4)),
               ('CRC5', lsb(crc5(4 | 1 << 7, 11), 5))]
    cells, ones, st = [], 0, 'J'
    for name, bits in fields:
        for b in bits:
            st = st if b else ('K' if st == 'J' else 'J')
            cells.append((name, str(b), st))
            ones = ones + 1 if b else 0
            if ones == 6:                                   # bit stuffing
                st = 'K' if st == 'J' else 'J'
                cells.append((name, 's', st))
                ones = 0
    return cells + [('EOP', '', 'SE0'), ('EOP', '', 'SE0'), ('EOP', '', 'J')]


def jk_timing(d, y):
    d.t(CX + 22, y + 20, 'D+ / D− 线上：TT 发给键盘的 IN 令牌（地址 4，端点 1，低速 1.5 Mb/s，即步骤 6 里每 10 ms 一次的那个）',
        13.5, '#1f2328', bold=True)
    cells = [('空闲', '', 'J'), ('空闲', '', 'J')] + nrzi_packet() + [('空闲', '', 'J'), ('空闲', '', 'J')]
    cw = min(28, (CW - 190) / len(cells))
    x0 = CX + 150
    yf, yb, yj = y + 44, y + 92, y + 110          # field row, bit row, J/K row
    dp_hi, dp_lo = y + 130, y + 170                # D+ trace
    dm_hi, dm_lo = y + 196, y + 236                # D- trace
    # fields
    i = 0
    while i < len(cells):
        j = i
        while j < len(cells) and cells[j][0] == cells[i][0]:
            j += 1
        name = cells[i][0]
        col = {'SYNC': GREY_S, 'EOP': GREY_S, '空闲': '#8c959f'}.get(name, B_ if 'PID' in name else (O_ if 'CRC' in name else P_))
        xa, xb = x0 + i * cw, x0 + j * cw
        d.o.append(f'<path d="M{xa + 2},{yf + 14} V{yf + 20} H{xb - 2} V{yf + 14}" fill="none" stroke="{col}" stroke-width="1.4"/>')
        d.t((xa + xb) / 2, yf + 8, name, 11.5, col, 'middle', True)
        i = j
    # grid, bits, J/K
    for k, (name, b, stt) in enumerate(cells):
        x = x0 + k * cw
        d.o.append(f'<path d="M{x},{yb - 14} V{dm_lo + 6}" stroke="#eaeef2" stroke-width="1"/>')
        if b:
            d.t(x + cw / 2, yb, b if b != 's' else '0', 11, R_ if b == 's' else '#1f2328', 'middle', b == 's', True)
        d.t(x + cw / 2, yj, stt, 10.5 if stt != 'SE0' else 8.5, {'J': B_, 'K': O_}.get(stt, R_), 'middle', True)
    # traces (low speed: J = D- high, K = D+ high, SE0 = both low)
    def trace(hi, lo, high_when, col):
        pts = []
        for k, (_, _, stt) in enumerate(cells):
            yv = hi if stt == high_when else lo
            pts += [(x0 + k * cw, yv), (x0 + (k + 1) * cw, yv)]
        dd = 'M' + ' L'.join(f'{px:.1f},{py}' for px, py in pts)
        d.o.append(f'<path d="{dd}" fill="none" stroke="{col}" stroke-width="2.4"/>')
    trace(dp_hi, dp_lo, 'K', '#0969da')
    trace(dm_hi, dm_lo, 'J', '#bc4c00')
    for name, hi, lo, col in (('D+', dp_hi, dp_lo, '#0969da'), ('D−', dm_hi, dm_lo, '#bc4c00')):
        d.t(CX + 40, (hi + lo) / 2 + 5, name, 15, col, bold=True)
        d.t(x0 - 8, hi + 4, '3.3 V', 10, GREY_S, 'end')
        d.t(x0 - 8, lo + 4, '0 V', 10, GREY_S, 'end')
    d.t(CX + 40, yb, '位', 11.5, GREY_S, bold=True)
    d.t(CX + 40, yj, '线态', 11.5, GREY_S, bold=True)
    # time axis
    ty = dm_lo + 22
    for k in range(2, len(cells) - 1, 4):            # t = 0 at the first SYNC bit
        x = x0 + k * cw
        d.o.append(f'<path d="M{x},{ty - 8} V{ty - 2}" stroke="#57606a"/>')
        d.t(x, ty + 10, f'{(k - 2) * 0.667:.1f}', 9.5, GREY_S, 'middle')
    d.t(x0 + len(cells) * cw + 6, ty + 10, 'µs（1 位 = 667 ns）', 10, GREY_S)
    notes = [
        '低速：J = D− 高、D+ 低；K = D+ 高、D− 低；SE0 = 两根都低。空闲 = J，因为键盘在 D− 上接 1.5 kΩ 上拉（主机靠这个认出低速设备）。',
        '全速 / 高速极性相反：J = D+ 高（全速设备的上拉在 D+）。高速是 17.78 mA 电流驱动，摆幅只有 400 mV，EOP 改成故意违反位填充的 8 位。',
        'NRZI：位 0 = 线态翻转，位 1 = 保持；所以 SYNC 00000001 变成 KJKJKJKK，最后两个 K 告诉接收方“同步结束，下面是 PID”。',
        '位填充：连续 6 个 1 后插一个 0（红色），防止长时间不翻转丢时钟；这个令牌里没有 6 个连 1，所以没有插。每个字段低位先发。',
        'EOP：SE0 两个位时间 + 一个 J，然后回到空闲。整包 = 8 SYNC + 8 PID + 7 ADDR + 4 ENDP + 5 CRC5 + 3 EOP = 35 位 ≈ 23 µs。',
    ]
    ny = ty + 34
    for n in notes:
        d.t(CX + 40, ny, n, 12, '#333')
        ny += 19
    return ny


PACE = [
    ('端口 port', '物理', '插口 + D+/D− 导线 + VBUS\n焊在板子上，数量固定', 'Hub 上（下游口）；\nDWC2 的根口是 HPRT0', 'Hub 1 的口 3',
     '硬件决定：插在哪个口\n就是哪个口', 'Hub 类请求 wIndex = 3；\nSPLIT 令牌 Port；HCSPLT.PRTADDR'),
    ('地址 addr', '逻辑', '7 位编号 1–127\n复位后都是 0', '整个设备一个', '键盘 4 · Hub 1\n第二级 Hub 2 · 网卡 8',
     '主机枚举时 SET_ADDRESS\n分配；拔插后重新分', '令牌 ADDR 字段；\nHCCHAR.DEVADDR'),
    ('端点 EP', '逻辑', '设备内部的缓冲区 + 方向\nEP0 每个设备都有', '设备里，一个设备多个', '键盘 EP0、EP1 IN（0x81）\nHub EP0、EP1 IN',
     '设备固件定好；主机读\n配置描述符才知道', '令牌 ENDP 字段；\nHCCHAR.EPNUM / EPDIR'),
    ('通道 ch', '主机硬件', 'DWC2 里的收发引擎\n共 8 个，线上看不到', '主机控制器里', 'ch0 控制 · ch6 键盘\nch7 Hub 状态',
     '驱动挑一个，每次用前\n写 HCCHAR 指向“地址+端点”', 'HCCHARn / HCSPLTn /\nHCTSIZn / HCINTn'),
]


def pace(d, y):
    d.t(CX + 22, y + 20, '端口 · 地址 · 端点 · 通道：端口是物理的（插口和导线），地址和端点是逻辑的（编号），通道是主机里的硬件',
        13.5, '#1f2328', bold=True)
    y0 = y + 40
    dash = lambda x, yy, w, h, col: d.o.append(
        f'<rect x="{x}" y="{yy}" width="{w}" height="{h}" rx="5" fill="#fff" stroke="{col}" stroke-width="1.4" stroke-dasharray="5 3"/>')
    cable = lambda x1, y1, x2, y2: d.o.append(
        f'<path d="M{x1},{y1} H{(x1 + x2) / 2} V{y2} H{x2}" fill="none" stroke="#57606a" stroke-width="5" stroke-linejoin="round"/>')
    port = lambda x, yy, lab: (d.r(x - 9, yy - 9, 18, 18, '#57606a', '#24292f', 1.2, 2),
                               d.t(x, yy + 4, lab, 10, '#fff', 'middle', True))
    C6, C7, C0 = R_, P_, O_
    # DWC2
    hx, hw, hh = CX + 22, 290, 236
    d.r(hx, y0, hw, hh, '#f6f8fa', GREY_S, 1.4, 8)
    d.t(hx + 14, y0 + 22, 'DWC2 主机控制器（SoC 里）', 13, '#1f2328', bold=True)
    d.t(hx + 14, y0 + 40, '通道：主机侧的硬件，临时指向一个端点', 11, GREY_S)
    for k, (ch, tgt, col) in enumerate((('ch0', '→ 当前请求的设备的 EP0', C0), ('ch6', '→ 地址 4 · EP1 IN（键盘）', C6),
                                        ('ch7', '→ 地址 1 · EP1 IN（Hub 状态）', C7), ('ch1–5', '→ 网卡的批量端点', GREY_S))):
        yy = y0 + 54 + k * 38
        d.r(hx + 14, yy, hw - 50, 30, '#fff', col, 1.6, 6)
        d.t(hx + 26, yy + 20, ch, 12.5, col, bold=True, mono=True)
        d.t(hx + 76, yy + 20, tgt, 11.5, '#1f2328')
    rpx, rpy = hx + hw, y0 + 120
    port(rpx, rpy, 'R')
    d.t(rpx + 14, rpy + 28, '根口 HPRT0', 10.5, GREY_S)
    # Hub
    bx, bw = CX + 420, 330
    d.r(bx, y0, bw, hh, '#fbf8ff', P_, 1.6, 8)
    d.t(bx + 22, y0 + 22, 'Hub 424:2514（LAN7515 里）', 13, P_, bold=True)
    dash(bx + 22, y0 + 32, 150, 24, P_)
    d.t(bx + 97, y0 + 49, '地址 1（逻辑）', 11.5, P_, 'middle', True)
    for k, (ep, note, col) in enumerate((('EP0', '控制，双向', C0), ('EP1 IN 0x81', '中断，端口变化位图  ← ch7', C7))):
        yy = y0 + 70 + k * 40
        dash(bx + 22, yy, bw - 44, 30, col)
        d.t(bx + 34, yy + 20, ep, 12, col, bold=True, mono=True)
        d.t(bx + 124, yy + 20, note, 11, '#1f2328')
    port(bx, rpy, '↑')
    cable(rpx + 9, rpy, bx - 9, rpy)
    d.t((rpx + bx) / 2, rpy - 12, '高速 480 Mb/s', 10.5, GREY_S, 'middle')
    d.t(bx + 22, y0 + 172, '下游口（物理）：', 11.5, '#1f2328', bold=True)
    pys = {}
    for k in range(4):
        px, py = bx + 150 + k * 44, y0 + 168
        port(px, py, str(k + 1))
        pys[k + 1] = (px, py)
    d.t(bx + 22, y0 + 204, '口 1 → 第二级 Hub（地址 2）', 11, GREY_S)
    d.t(bx + 22, y0 + 222, '口 2、4 空；口 3 → 键盘', 11, GREY_S)
    # keyboard
    kx, kw = CX + 900, CW - 900 - 22
    d.r(kx, y0, kw, hh, '#fff8f8', R_, 1.6, 8)
    d.t(kx + 22, y0 + 22, '键盘 2a7a:8a47（低速 1.5 Mb/s）', 13, R_, bold=True)
    dash(kx + 22, y0 + 32, 250, 24, R_)
    d.t(kx + 147, y0 + 49, '地址 4（逻辑，SET_ADDRESS 分的）', 11.5, R_, 'middle', True)
    for k, (ep, note, col) in enumerate((('EP0', '控制，双向；枚举时用  ← ch0', C0),
                                         ('EP1 IN 0x81', '中断，8 字节按键报告，10 ms  ← ch6', C6),
                                         ('EP2 IN 0x82', '多媒体键（接口 1），xv6 不用', GREY_S))):
        yy = y0 + 70 + k * 40
        dash(kx + 22, yy, kw - 44, 30, col)
        d.t(kx + 34, yy + 20, ep, 12, col, bold=True, mono=True)
        d.t(kx + 130, yy + 20, note, 11, '#1f2328')
    kpy = y0 + 210
    port(kx, kpy, '↑')
    p3x, p3y = pys[3]
    d.o.append(f'<path d="M{p3x},{p3y + 9} V{kpy} H{kx - 9}" fill="none" stroke="#57606a" stroke-width="5" stroke-linejoin="round"/>')
    gx = (bx + bw + kx) / 2
    d.t(gx, kpy - 30, '物理：USB 线', 10.5, GREY_S, 'middle')
    d.t(gx, kpy - 15, 'D+ / D− / VBUS / GND', 10.5, GREY_S, 'middle')
    # legend
    ly = y0 + hh + 22
    d.o.append(f'<path d="M{CX + 40},{ly - 4} H{CX + 80}" stroke="#57606a" stroke-width="5"/>')
    d.t(CX + 88, ly, '粗线和方块 = 物理（导线、插口）', 11.5, '#1f2328')
    dash(CX + 330, ly - 14, 40, 16, GREY_S)
    d.t(CX + 378, ly, '虚线框 = 逻辑编号（地址、端点）', 11.5, '#1f2328')
    d.t(CX + 640, ly, '颜色 = 哪个通道指向这个端点', 11.5, '#1f2328')
    # table
    cols = [CX + 40, CX + 140, CX + 220, CX + 430, CX + 600, CX + 790, CX + 1010]
    ty = ly + 30
    for x, h in zip(cols, ['', '性质', '是什么', '在哪', '例子', '谁决定、何时', '出现在哪']):
        d.t(x, ty, h, 12, GREY_S, bold=True)
    for row in PACE:
        cells = [c.split('\n') for c in row]
        n = max(len(c) for c in cells)
        for k, (x, c) in enumerate(zip(cols, cells)):
            for j, line in enumerate(c):
                col = {0: '#1f2328', 1: ('#24292f' if row[1] == '物理' else (B_ if row[1] == '逻辑' else G_))}.get(k, '#1f2328')
                d.t(x, ty + 22 + j * 16, line, 12.3 if k < 2 else 11.8, col, bold=(k < 2))
        ty += 8 + n * 16
        d.o.append(f'<path d="M{CX + 36},{ty + 4} H{CX + CW - 30}" stroke="#eaeef2"/>')
    ty += 26
    for n in ['寻址一个端点 = 地址 + 端点号 + 方向（令牌里的 ADDR / ENDP，加上 IN 或 OUT）。口号不在普通令牌里，只在 Hub 类请求的 wIndex 和 SPLIT 令牌里出现（告诉 TT 转到哪个口）。',
              '同一个口换插别的设备，会重新分地址；同一个设备换一个口插，地址也重新分。端点号是设备自己定的，不随口和地址变。xv6 的规则：第一级 Hub 下的设备地址 = 口号 + 1，所以口 3 → 地址 4。']:
        d.t(CX + 40, ty, n, 11.8, '#333')
        ty += 19
    return ty


ENUM_ORDER = [
    ('① 端口', '发给 Hub 地址 1\nwIndex = 口 3', GREY_S, [
        ('614–617', '1', 'GET_STATUS(口 3)', 'a3 00 00 00 03 00 04 00', '读到 01 03 01 00：有设备接入（C_CONNECTION），低速'),
        ('619', '1', 'SET_FEATURE(PORT_RESET)', '23 03 04 00 03 00 00 00', 'Hub 在口 3 上打 SE0 10–20 ms；复位后键盘只认地址 0'),
        ('621–624', '1', 'GET_STATUS(口 3)', 'a3 00 00 00 03 00 04 00', '读到 03 03 11 00：复位结束、口已使能、低速 → 以后走 split'),
        ('625、627', '1', 'CLEAR_FEATURE ×2', '23 01 10/14 00 03 00 00 00', '清 C_PORT_CONNECTION、C_PORT_RESET 两个变化位'),
    ]),
    ('② 设备', '地址 0（默认地址）\n只有 EP0 能用', O_, [
        ('633', '0', 'GET_DESCRIPTOR(设备, 8)', '80 06 00 01 00 00 08 00', '读到 12 01 10 01 00 00 00 08：EP0 的 mps = 8（之前按 64 发）'),
        ('644', '0', 'GET_DESCRIPTOR(设备, 18)', '80 06 00 01 00 00 12 00', 'VID:PID 2a7a:8a47、class 0（看接口）、bNumConfigurations = 1'),
        ('650', '0 → 4', 'SET_ADDRESS(4)', '00 05 04 00 00 00 00 00', '状态阶段仍发往地址 0，结束后键盘才改用 4；地址 0 让给下一个设备'),
    ]),
    ('③ 配置', '地址 4\n接口、端点一起读', B_, [
        ('660', '4', 'GET_DESCRIPTOR(配置, 9)', '80 06 00 02 00 00 09 00', 'wValue 0x0200 = 类型 2、索引 0；读到 wTotalLength = 59、2 个接口、配置号 1'),
        ('681', '4', 'GET_DESCRIPTOR(配置, 59)', '80 06 00 02 00 00 3b 00', '配置 + 接口 0 + HID + 端点 0x81 + 接口 1 + HID + 端点 0x82'),
        ('693、714', '4', '再读一次 9 和 59', '（同上）', '旧内核多余的一次（扫口探测读一遍，HID 路径又读一遍）；现在复用第一次读到的，已去掉'),
        ('720', '—', '解析（不发请求）', '', '接口 0 = 3/1/1 boot 键盘，中断 IN EP1，mps 8，间隔 10 ms → 值得启用'),
        ('723–725', '4', 'SET_CONFIGURATION(1)', '00 09 01 00 00 00 00 00', 'wValue = 描述符里的 bConfigurationValue（不是索引）；EP1、EP2 启用，DATA0 复位'),
    ]),
    ('④ 接口', '驱动绑定接口 0\nwIndex = 接口号 0', G_, [
        ('726–728', '—', 'match / probe（不发请求）', '', 'usbH0（接口 0，3/1/1）匹配 usbhid-keyboard 的 id_table → usbkbd_probe'),
        ('732', '4', 'HID SET_PROTOCOL(0)', '21 0b 00 00 00 00 00 00', '接口 0 用 boot 协议：报告固定 8 字节，不用读 HID 报告描述符'),
        ('736', '4', 'HID SET_IDLE(0)', '21 0a 00 00 00 00 00 00', '按键不变就不报告 → 平时 IN 得到 NAK'),
    ]),
    ('⑤ 端点', '没有请求能“设置”端点\n只是开始使用', R_, [
        ('739–740', '—', 'usb_fill_int_urb / submit', '', 'URB 挂到 EP1 IN，缓冲区 report[8]'),
        ('742–743', '4', '通道 6 布防', 'HCCHAR6 810e8808', '指向地址 4 · EP1 IN，HCSPLT 8000c083；以后每 10 ms 一个 IN 事务（步骤 6）'),
    ]),
]


def enum_order(d, y):
    d.t(CX + 22, y + 20, '枚举顺序（实板日志行号）：先读后设，由外向内——端口 → 设备 → 配置 → 接口 → 端点', 13.5, '#1f2328', bold=True)
    cols = [CX + 150, CX + 222, CX + 282, CX + 510, CX + 720]
    y += 44
    for x, h in zip(cols, ['日志行', '地址', '请求', 'SETUP 8 字节', '读到 / 设了什么']):
        d.t(x, y, h, 12, GREY_S, bold=True)
    y += 8
    for name, sub, col, rows in ENUM_ORDER:
        h = max(len(rows), 3) * 21 + 8
        d.r(CX + 22, y + 2, 116, h - 4, '#fff', col, 1.6, 6)
        d.t(CX + 80, y + h / 2 - 2, name, 13, col, 'middle', True)
        for k, l in enumerate(sub.split('\n')):
            d.t(CX + 80, y + h / 2 + 13 + k * 13, l, 9.5, GREY_S, 'middle')
        for k, (ln, ad, rq, su, res) in enumerate(rows):
            yy = y + 18 + k * 21
            d.t(cols[0], yy, ln, 11.5, GREY_S, mono=True)
            d.t(cols[1], yy, ad, 11.5, col if ad not in ('—', '1') else GREY_S, bold=True, mono=True)
            d.t(cols[2], yy, rq, 12, '#1f2328', bold=('不发' not in rq and '布防' not in rq and '再读' not in rq))
            d.t(cols[3], yy, su, 11, B_ if su[:1].isdigit() or su[:1] in 'abc' else GREY_S, mono=True)
            d.t(cols[4], yy, res, 11.8, R_ if '多余' in res else '#333')
        y += h + 4
    y += 14
    for n in ['地址 0 是默认地址，同一时刻只有一个刚复位的设备在用：19–20 行 LAN7515 第一级 Hub → 1，68 行第二级 Hub → 2，142 行网卡 → 8，633–650 行键盘 → 4。',
              '接口描述符、端点描述符没有单独的读请求，只能跟着 GET_DESCRIPTOR(配置) 一起读出来，所以先读 9 字节拿总长，再读全长。',
              '“设置”只有三处：SET_ADDRESS（地址）、SET_CONFIGURATION（配置，连带启用接口和端点）、类请求（接口）；有备用设置的接口还要 SET_INTERFACE，键盘没有。']:
        d.t(CX + 40, y, n, 11.8, '#333')
        y += 19
    return y


def topo(d, y):
    d.t(CX + 22, y + 20, '拓扑：根口 → Hub 1 → 键盘（口 = 物理，地址 = 逻辑；设备 ⊃ 配置 ⊃ 接口 ⊃ 端点，EP0 在配置外）',
        13.5, '#1f2328', bold=True)
    y0 = y + 40
    dash = lambda x, yy, w, h, col, fill='#fff': d.o.append(
        f'<rect x="{x}" y="{yy}" width="{w}" height="{h}" rx="5" fill="{fill}" stroke="{col}" stroke-width="1.4" stroke-dasharray="5 3"/>')
    wire = lambda pts: d.o.append('<path d="M' + ' L'.join(f'{a},{b}' for a, b in pts) +
                                  '" fill="none" stroke="#57606a" stroke-width="5" stroke-linejoin="round"/>')
    port = lambda x, yy, lab: (d.r(x - 9, yy - 9, 18, 18, '#57606a', '#24292f', 1.2, 2),
                               d.t(x, yy + 4, lab, 10, '#fff', 'middle', True))

    def ep(x, yy, w, name, note, col):
        dash(x, yy, w, 28, col)
        d.t(x + 10, yy + 19, name, 11.5, col, bold=True, mono=True)
        d.t(x + 104, yy + 19, note, 11, '#1f2328')

    def device(x, w, h, title, addr, col, fill):
        d.r(x, y0, w, h, fill, col, 1.8, 8)
        d.t(x + 14, y0 + 22, title, 13, col, bold=True)
        dash(x + w - 132, y0 + 8, 118, 24, col)
        d.t(x + w - 73, y0 + 25, addr, 12, col, 'middle', True)

    # root
    rx, rw = CX + 22, 130
    d.r(rx, y0 + 60, rw, 92, '#f6f8fa', GREY_S, 1.4, 8)
    d.t(rx + rw / 2, y0 + 84, 'DWC2 主机', 13, '#1f2328', 'middle', True)
    d.t(rx + rw / 2, y0 + 104, '根口 HPRT0', 11.5, GREY_S, 'middle')
    d.t(rx + rw / 2, y0 + 122, '只有 1 个口', 11, GREY_S, 'middle')
    d.t(rx + rw / 2, y0 + 140, '主机没有地址', 11, GREY_S, 'middle')
    py = y0 + 106
    port(rx + rw, py, 'R')
    # hub 1
    hx, hw, hh = CX + 262, 460, 300
    device(hx, hw, hh, 'Hub 424:2514（LAN7515 第一级）', '地址 1', P_, '#fbf8ff')
    port(hx, py, '↑')
    wire([(rx + rw + 9, py), (hx - 9, py)])
    d.t((rx + rw + hx) / 2, py - 26, '根口', 11, GREY_S, 'middle', True)
    d.t((rx + rw + hx) / 2, py - 12, '（地址 1）', 11, P_, 'middle', True)
    d.t((rx + rw + hx) / 2, py + 26, '高速', 10.5, GREY_S, 'middle')
    ep(hx + 16, y0 + 44, hw - 32, 'EP0', '控制 · mps 64 · 设备级，不属于任何配置', O_)
    d.r(hx + 16, y0 + 84, hw - 32, 176, '#fff', B_, 1.4, 6)
    d.t(hx + 28, y0 + 103, '配置 1 · 41 B · 自供电 · 远程唤醒（bmAttributes e0）', 12, B_, bold=True)
    d.r(hx + 28, y0 + 114, hw - 56, 136, '#fff', G_, 1.4, 6)
    d.t(hx + 40, y0 + 133, '接口 0 · class 9（Hub）', 12, G_, bold=True)
    d.t(hx + 40, y0 + 151, '备用设置 0 = 单 TT · 1 = 多 TT（xv6 用 0）', 11, GREY_S)
    ep(hx + 40, y0 + 162, hw - 80, 'EP1 IN 0x81', '中断 · 1 B · 256 ms · 端口变化位图 ← ch7', P_)
    d.t(hx + 40, y0 + 212, '两个备用设置各带一个同样的 EP1 IN', 11, GREY_S)
    d.t(hx + 40, y0 + 230, '配置描述符 41 B = 9 + (9 + 7) × 2', 11, GREY_S)
    pyb = y0 + hh
    pxs = {k: hx + 70 + (k - 1) * 100 for k in range(1, 5)}
    for k, px in pxs.items():
        port(px, pyb, str(k))
    d.t(hx + 16, pyb - 16, '下游口：', 11, '#1f2328', bold=True)
    d.t(pxs[2], pyb - 16, '空', 10.5, GREY_S, 'middle')
    d.t(pxs[4], pyb - 16, '空', 10.5, GREY_S, 'middle')
    # keyboard
    kx = hx + hw + 30
    kw = CX + CW - 22 - kx
    device(kx, kw, hh, '键盘 2a7a:8a47（低速 1.5 Mb/s）', '地址 4', R_, '#fff8f8')
    ep(kx + 16, y0 + 44, kw - 32, 'EP0', '控制 · mps 8 · 设备级；枚举全靠它 ← ch0', O_)
    d.r(kx + 16, y0 + 84, kw - 32, 200, '#fff', B_, 1.4, 6)
    d.t(kx + 28, y0 + 103, '配置 1 · 59 B · 总线供电 100 mA · 远程唤醒（a0 32）', 12, B_, bold=True)
    iw = (kw - 32 - 36) / 2
    for k, (nm, sub, hid, epn, epnote, col) in enumerate((
            ('接口 0 · 3/1/1', 'boot 键盘 → usbkbd 驱动', 'HID 描述符 · 报告描述符 64 B', 'EP1 IN 0x81', '中断 8 B · 10 ms ← ch6', R_),
            ('接口 1 · 3/0/0', '多媒体键 · xv6 不用', 'HID 描述符 · 报告描述符 128 B', 'EP2 IN 0x82', '中断 4 B · 10 ms', GREY_S))):
        ix = kx + 28 + k * (iw + 12)
        d.r(ix, y0 + 114, iw, 160, '#fff', G_, 1.4, 6)
        d.t(ix + 12, y0 + 133, nm, 12, G_, bold=True, mono=False)
        d.t(ix + 12, y0 + 151, sub, 11, GREY_S)
        d.r(ix + 12, y0 + 162, iw - 24, 26, '#f6f8fa', '#d0d7de', 1, 4)
        d.t(ix + 22, y0 + 180, hid, 10.5, GREY_S)
        dash(ix + 12, y0 + 198, iw - 24, 28, col)
        d.t(ix + 22, y0 + 217, epn, 11.5, col, bold=True, mono=True)
        d.t(ix + 22, y0 + 246, epnote, 11, '#1f2328')
        d.t(ix + 22, y0 + 264, '（属于接口 %d）' % k, 10.5, GREY_S)
    kpx = kx + 60
    port(kpx, pyb, '↑')
    wire([(pxs[3], pyb + 9), (pxs[3], pyb + 40), (kpx, pyb + 40), (kpx, pyb + 9)])
    d.t((pxs[3] + kpx) / 2, pyb + 60, '口 3（地址 4）· 低速，走 split', 11, R_, 'middle', True)
    # hub 2 + LAN7800 (summary)
    by = pyb + 66
    wire([(pxs[1], pyb + 9), (pxs[1], by + 22), (hx + 120, by + 22)])
    d.t(pxs[1] + 8, pyb + 30, '口 1（地址 2）', 11, P_, bold=True)
    d.r(hx + 120, by, 250, 44, '#fbf8ff', P_, 1.4, 6)
    d.t(hx + 132, by + 19, 'Hub 424:2514（第二级）· 地址 2', 11.5, P_, bold=True)
    d.t(hx + 132, by + 36, 'EP0 · 配置 1 · 接口 0 · EP1 IN · 3 个口', 10.5, GREY_S)
    wire([(hx + 370, by + 22), (hx + 450, by + 22)])
    d.t(hx + 410, by + 14, '口 1（地址 8）', 10.5, GREY_S, 'middle', True)
    d.r(hx + 450, by, 300, 44, '#f6f8fa', GREY_S, 1.4, 6)
    d.t(hx + 462, by + 19, '网卡 LAN7800 424:7800 · 地址 8', 11.5, '#1f2328', bold=True)
    d.t(hx + 462, by + 36, 'EP0 · 配置 1 · 接口 0 · 批量 IN/OUT + 中断 IN', 10.5, GREY_S)
    ly = by + 72
    items = [('#57606a', '方块 / 粗线 = 物理口和线'), (P_, '虚线框 = 地址（SET_ADDRESS 分配）'), (B_, '蓝框 = 配置（SET_CONFIGURATION 选）'),
             (G_, '绿框 = 接口（驱动绑定的单位）'), (R_, '虚线小框 = 端点（← 用它的通道）')]
    for k, (col, txt) in enumerate(items):
        x = CX + 40 + k * 262
        d.r(x, ly - 11, 12, 12, '#fff', col, 1.6, 2)
        d.t(x + 18, ly, txt, 11, '#1f2328')
    return ly + 10


DESC_TREE = [
    (0, '设备描述符', '18 B · 类型 1', None, '12 01 10 01 00 00 00 08 7a 2a 47 8a 01 00 00 01 00 01', GREY_S,
     '[2] bcdUSB 1.10 · [4] class 0（看接口）· [7] EP0 mps 8 · [8] VID 2a7a · [10] PID 8a47 · [15] iProduct 1 · [17] 配置数 1'),
    (1, '配置描述符', '9 B · 类型 2', (0, 8), '09 02 3b 00 02 01 00 a0 32', B_,
     '[2] wTotalLength 0x003b = 59 · [4] 接口数 2 · [5] bConfigurationValue 1（SET_CONFIGURATION 用它）· [7] a0 总线供电 + 远程唤醒 · [8] 0x32 × 2 mA = 100 mA'),
    (2, '接口 0', '9 B · 类型 4', (9, 17), '09 04 00 00 01 03 01 01 00', G_,
     '[2] 接口号 0 · [3] 备用设置 0 · [4] 端点数 1 · [5] class 3 HID · [6] subclass 1 Boot · [7] protocol 1 键盘 → usbkbd 绑定它'),
    (3, 'HID 描述符', '9 B · 类型 0x21', (18, 26), '09 21 10 01 00 01 22 40 00', P_,
     '[2] bcdHID 1.10 · [4] 国家码 0 · [5] 下级描述符 1 个 · [6] 类型 0x22 报告描述符 · [7] 长度 0x0040 = 64 B（boot 协议用不着读）'),
    (3, '端点 0x81', '7 B · 类型 5', (27, 33), '07 05 81 03 08 00 0a', R_,
     '[2] 0x81 = IN（bit7）+ 端点 1 · [3] 03 中断 · [4] wMaxPacketSize 8 · [6] bInterval 10 ms → 通道 6 每 10 ms 一个 IN'),
    (2, '接口 1', '9 B · 类型 4', (34, 42), '09 04 01 00 01 03 00 00 00', G_,
     '[2] 接口号 1 · [3] 备用设置 0 · [4] 端点数 1 · [5–7] 3/0/0：HID 但不是 boot（多媒体键）→ xv6 不绑定'),
    (3, 'HID 描述符', '9 B · 类型 0x21', (43, 51), '09 21 10 01 00 01 22 80 00', P_,
     '[7] 报告描述符长度 0x0080 = 128 B'),
    (3, '端点 0x82', '7 B · 类型 5', (52, 58), '07 05 82 03 04 00 0a', GREY_S,
     '[2] 0x82 = IN + 端点 2 · [3] 中断 · [4] wMaxPacketSize 4 · [6] 10 ms（xv6 不用）'),
]


def desc_tree(d, y):
    d.t(CX + 22, y + 20, '描述符树：设备描述符单独读；配置、接口、HID、端点描述符连成一串 59 字节，由 GET_DESCRIPTOR(配置, 59) 一次读回',
        13.5, '#1f2328', bold=True)
    y += 36
    rh, ind = 50, 34
    right = CX + CW - 22
    mids = {}
    for k, (lv, name, size, off, hexs, col, fields) in enumerate(DESC_TREE):
        x = CX + 22 + lv * ind
        yy = y + k * (rh + 6)
        d.r(x, yy, right - x, rh, '#fff', col, 1.5, 6)
        d.t(x + 12, yy + 20, name, 13, col, bold=True)
        d.t(x + 100, yy + 20, size, 11, GREY_S)
        d.t(x + 210, yy + 20, hexs, 12, '#1f2328', mono=True)
        d.t(right - 12, yy + 20, ('字节 %d–%d' % off) if off else '不在 59 字节里（GET_DESCRIPTOR(设备, 18)）', 11, GREY_S, 'end')
        d.t(x + 12, yy + 40, fields, 11.3, '#333')
        mids[k] = (x, yy + rh / 2)
        # connector from the closest shallower row above
        for j in range(k - 1, -1, -1):
            if DESC_TREE[j][0] == lv - 1:
                px = mids[j][0] + 14
                py = y + j * (rh + 6) + rh
                d.o.append(f'<path d="M{px},{py} V{yy + rh / 2} H{x}" fill="none" stroke="#8c959f" stroke-width="1.4"/>')
                break
    y += len(DESC_TREE) * (rh + 6) + 18
    # 59-byte strip
    d.t(CX + 22, y + 4, 'GET_DESCRIPTOR(配置, 59) 返回的字节串（偏移从 0 数，逐项按第 0 字节 bLength 前进）', 12.5, '#1f2328', bold=True)
    y += 18
    allb = []
    for lv, name, size, off, hexs, col, fields in DESC_TREE[1:]:
        for i, h in enumerate(hexs.split()):
            allb.append((h, col, i, name))
    assert len(allb) == 59
    x0 = CX + 30
    cw = (CW - 60) / 59
    for i, (h, col, j, name) in enumerate(allb):
        x = x0 + i * cw
        fill = '#fff' if j > 1 else '#f6f8fa'
        d.o.append(f'<rect x="{x:.1f}" y="{y + 16}" width="{cw:.1f}" height="24" fill="{fill}" stroke="{col}" stroke-width="{1.4 if j < 2 else 0.6}"/>')
        d.t(x + cw / 2, y + 32, h, 10.5, col if j < 2 else '#1f2328', 'middle', j < 2, True)
        if j == 0:
            d.t(x + 1, y + 10, str(i), 10, GREY_S, mono=True)
    # segment brackets
    i = 0
    for lv, name, size, off, hexs, col, fields in DESC_TREE[1:]:
        n = len(hexs.split())
        xa, xb = x0 + i * cw, x0 + (i + n) * cw
        d.o.append(f'<path d="M{xa + 2},{y + 46} V{y + 52} H{xb - 2} V{y + 46}" fill="none" stroke="{col}" stroke-width="1.4"/>')
        d.t((xa + xb) / 2, y + 66, name.replace('描述符', ''), 11.5, col, 'middle', True)
        d.t((xa + xb) / 2, y + 81, '%d B' % n, 10.5, GREY_S, 'middle')
        i += n
    y += 104
    for n in ['灰底粗边的两格是每个描述符的头：bLength（这段多长）和 bDescriptorType（2 配置、4 接口、0x21 HID、5 端点）。9 + 9 + 9 + 7 + 9 + 9 + 7 = 59 = wTotalLength。',
              '解析（dwc2.c HID 路径）：off 从 0 开始，每次 off += buf[off]；遇到类型 4 记下接口号和 class，只有 3/1/1 的接口才收它后面的类型 5、IN、中断端点 → 得到 EP1、mps 8、10 ms。',
              '端点描述符永远跟在它所属的接口后面，直到下一个接口描述符为止；所以 0x82 属于接口 1，不会被误当成键盘的报告端点。EP0 没有端点描述符。']:
        d.t(CX + 40, y, n, 11.8, '#333')
        y += 19
    return y


def concept_card(d, y):
    rows = sum(len(r) for _, _, r in CONCEPT)
    y0 = y
    o0 = len(d.o)
    d.t(CX + 22, y + 30, '先分清几层：传输 → 阶段 → 事务 → 包 → 位（下面每一拍的“线上的包”都按这个分）', 17, '#111', bold=True)
    yy = layers(d, y + 44)
    for title, col, items in CONCEPT:
        yy += 26
        d.t(CX + 22, yy, title, 13.5, col, bold=True)
        yy += 8
        for name, what, note in items:
            yy += 20
            d.t(CX + 40, yy, name, 12.5, col, bold=True)
            d.t(CX + 140, yy, what, 12.5, '#1f2328')
            d.t(CX + 640, yy, note, 12, '#555')
    yy = pace(d, yy + 24)
    yy = topo(d, yy + 24)
    yy = desc_tree(d, yy + 24)
    yy = enum_order(d, yy + 24)
    yy = jk_timing(d, yy + 24)
    h = yy - y0 + 10
    d.o.insert(o0, f'<rect x="{CX}" y="{y0}" width="{CW}" height="{h}" rx="10" fill="#fff" stroke="#c9ced6" stroke-width="1.2"/>')
    return y0 + h + 18


def comm_overview(d, y):
    src = open(os.path.join(IMG, 'usbkbd-comm.svg'), encoding='utf-8').read()
    src = re.sub(r'<\?xml[^>]*>\s*', '', src)
    m = re.match(r'\s*<svg\b([^>]*)>', src)
    vb = re.search(r'viewBox="([^"]+)"', m.group(1)).group(1)
    vw, vh = [float(v) for v in vb.split()[2:]]
    w = CW
    h = vh * w / vw
    body = src[m.end():src.rindex('</svg>')]
    body = re.sub(r'id="([^"]+)"', r'id="ov-\1"', body)
    body = re.sub(r'url\(#([^)]+)\)', r'url(#ov-\1)', body)
    d.o.append(f'<svg x="{CX}" y="{y}" width="{w}" height="{h:.0f}" viewBox="{vb}">{body}</svg>')
    return y + h


def main(svg_path, html_path):
    d = Doc()
    specs = {}
    d.t(W / 2, 34, 'USB 键盘（3B+，DWC2）加载与通信图：上下文、0–8 号消息、每一步的函数链、寄存器与线上的包', 20, '#1f2328',
        'middle', True)
    d.t(W / 2, 56, '上：通信总图（与 usbkbd-comm.svg 相同）。下：步骤 0–9，每步一张卡片 + 一块可点的逐步演示（重来 / 上一步 / 下一步 / 自动）。'
        '在浏览器里打开才会动。', 12.5, GREY_S, 'middle')
    y = comm_overview(d, 70) + 20
    d.t(CX, y + 4, '0–9 步逐步说明（函数调用链 + 实板日志 + 逐拍演示：寄存器值、Hub/键盘内部状态、每个包的各个字段）', 16, '#1f2328',
        bold=True)
    y += 22
    y = concept_card(d, y)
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
    open(html_path, 'w', encoding='utf-8').write(
        '<!DOCTYPE html>\n<html lang="zh"><head><meta charset="utf-8"><title>USB 键盘通信图与逐步演示（DWC2）</title>'
        '<style>body{margin:0;background:#fff}svg{display:block;margin:0 auto;max-width:100%;height:auto}</style>'
        '</head><body>\n' + svg + '</body></html>\n')
    print(svg_path, html_path, W, round(H_), sum(len(c['beats']) for c in STEPS), 'beats')


if __name__ == '__main__':
    main(sys.argv[1] if len(sys.argv) > 1 else os.path.join(IMG, 'usbkbd-comm-steps-anim.svg'),
         sys.argv[2] if len(sys.argv) > 2 else os.path.join(ROOT, 'doc/readme/rpi3/usbkbd-comm-steps-anim.html'))
