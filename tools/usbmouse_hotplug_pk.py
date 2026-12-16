#!/usr/bin/env python3
"""Packets and register values for the mouse-receiver hotplug figures (Pi 3B+).

The receiver (Logitech 46d:c534, two boot-HID interfaces) is a *full-speed* device on port 3 of
the LAN7515 first-level hub (address 1, high speed).  Every transaction to it is split: SSPLIT
to the hub's TT at 480 Mb/s, the TT's own transaction on the 12 Mb/s wire, CSPLIT to fetch the
result.  The SPLIT token's S bit is 0 (full speed), unlike the low-speed keyboard's 1.

Board log: doc/readme/rpi3/logs/pi3bplus-hotplug-logitech.log (plug) and
           doc/readme/rpi3/logs/pi3bplus-hotplug-logitech-unplug.log.
That log is the default (no USBKBD_TRACE) build: it has the split transactions' lengths, HCCHAR /
HCTSIZ / HCINT values and the descriptors' VID/PID/class, not the bytes the receiver returned.
Bytes nobody logged are drawn as ?? and their CRC16 as "未记录"; their J/K waveform is left out.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import rpi3_usbkbd_comm_steps_anim as cs  # noqa: E402
from rpi3_usbkbd_comm_steps_anim import (EO, H, PB, SEP, SY, _lsb, crc5, pidf, sig, tok, dat, hsk,  # noqa: E402,F401
                                         wired)

DEV = '接收器'


# ------------------------------------------------------------------ single packets
def ftok(pid, addr, ep, who):
    """full-speed token on the hub-port-3 wire"""
    d = tok(pid, addr, ep, who, False)
    d['t'] = d['t'].replace('低速', '全速')
    d['fs'] = 1
    return d


def fdat(pid, bs, who):
    d = dat(pid, bs, who, False)
    d['fs'] = 1
    return d


def fhsk(pid, who):
    d = hsk(pid, who, False)
    d['fs'] = 1
    return d


def udat(pid, txt, n, who, hs=True):
    """a DATA packet whose bytes the log does not have: field boxes only, no waveform"""
    d = dict(t=f'{who} · {pid}（{n} B）', c='dat',
             f=[SY(hs), pidf(pid), ['DATA', n * 8, txt], ['CRC16', 16, '未记录'], EO(hs)])
    if not hs:
        d['fs'] = 1
    return d


def data(pid, bs, who, hs=True):
    """bs: list of ints (known), or a string that may contain ?? (unknown bytes)"""
    if isinstance(bs, str) and '?' in bs:
        n = len(bs.split())
        txt = ' '.join(bs.split()[:8]) + (' …' if n > 8 else '')
        return udat(pid, txt, n, who, hs)
    return dat(pid, bs, who, hs) if hs else fdat(pid, bs, who)


def fspl(sc, et, who='主机→Hub'):
    """SPLIT token to hub 1 port 3, S = 0 (full speed), E = 0"""
    v = 1 | sc << 7 | 3 << 8 | 0 << 15 | et << 17
    return wired(dict(t=f'{who} · {"CSPLIT" if sc else "SSPLIT"} 令牌（高速）', c='spl',
                      f=[SY(True), pidf('SPLIT'), ['Hub', 7, '1'], ['SC', 1, '1 完成' if sc else '0 开始'], ['Port', 7, '3'],
                         ['S', 1, '0 全速'], ['E', 1, '0'], ['ET', 2, {0: '00 控制', 3: '11 中断'}[et]],
                         ['CRC5', 5, f'{crc5(v, 19):05b}'], EO(True)]),
                 [('PID', PB('SPLIT')), ('Hub..ET', _lsb(v, 19)), ('CRC5', _lsb(crc5(v, 19), 5))], True)


# ------------------------------------------------------------------ transactions
# high speed, straight to the hub (address 1, or 0 while it is being enumerated)
def hs_setup(addr, bs):
    return [tok('SETUP', addr, 0, '主机→Hub'), dat('DATA0', bs, '主机→Hub'), hsk('ACK', 'Hub→主机')]


def hs_in(addr, bs, pid='DATA1', ep=0):
    return [tok('IN', addr, ep, '主机→Hub'), data(pid, bs, 'Hub→主机'), hsk('ACK', '主机→Hub')]


def hs_out0(addr):
    return [tok('OUT', addr, 0, '主机→Hub'), dat('DATA1', [], '主机→Hub'), hsk('ACK', 'Hub→主机')]


def hub_ctl(addr, setup, reply=None):
    """one whole high-speed control transfer to the hub: SETUP, [IN data], status"""
    pk = [SEP('① SETUP 阶段')] + hs_setup(addr, setup)
    if reply is not None:
        pk += [SEP('② 数据阶段（IN）')] + hs_in(addr, reply)
        pk += [SEP('③ 状态阶段（OUT 0 B）')] + hs_out0(addr)
    else:
        pk += [SEP('③ 状态阶段（IN 0 B）')] + hs_in(addr, [])
    return pk


def hub_irq_in(bs=None):
    """ch7: interrupt IN on the hub's status-change endpoint (EP1, mps 1).  bs None = NAK"""
    pk = [tok('IN', 1, 1, '主机→Hub')]
    if bs is None:
        return pk + [hsk('NAK', 'Hub→主机')]
    return pk + [dat('DATA0', bs, 'Hub→主机'), hsk('ACK', '主机→Hub')]


# full speed, through the TT on hub 1 port 3
def sp_setup(addr, bs, stage='① SETUP 阶段'):
    return ([SEP(stage + ' · SSPLIT（高速）'), fspl(0, 0), tok('SETUP', addr, 0, '主机→Hub'),
             dat('DATA0', bs, '主机→Hub'), hsk('ACK', 'Hub TT→主机'),
             SEP('TT↔接收器（全速）'), ftok('SETUP', addr, 0, 'TT→接收器'), fdat('DATA0', bs, 'TT→接收器'),
             fhsk('ACK', '接收器→TT'),
             SEP('CSPLIT（高速）'), fspl(1, 0), tok('SETUP', addr, 0, '主机→Hub'), hsk('ACK', 'Hub TT→主机')])


def sp_in(addr, ep, pid, bs, stage, et=0, end='data'):
    """one IN transaction through the TT.  end: 'data', 'nak' or 'stall' (what the receiver says)"""
    ss = [fspl(0, et), tok('IN', addr, ep, '主机→Hub')]
    ss += [hsk('ACK', 'Hub TT→主机')] if et == 0 else [sig('Hub TT→主机', '握手', '—', '无（周期 SSPLIT）', 'sof')]
    ls = [ftok('IN', addr, ep, 'TT→接收器')]
    cs_ = [fspl(1, et), tok('IN', addr, ep, '主机→Hub')]
    if end == 'nak':
        ls += [fhsk('NAK', '接收器→TT')]
        cs_ += [hsk('NAK', 'Hub TT→主机')]
    elif end == 'stall':
        ls += [fhsk('STALL', '接收器→TT')]
        cs_ += [hsk('STALL', 'Hub TT→主机')]
    else:
        ls += [data(pid, bs, '接收器→TT', False), fhsk('ACK', 'TT→接收器')]
        cs_ += [data(pid, bs, 'Hub TT→主机')]
    return ([SEP(stage + ' · SSPLIT')] + ss + [SEP('TT↔接收器（全速）')] + ls +
            [SEP('CSPLIT（主机不回握手）' if end == 'data' else 'CSPLIT')] + cs_)


def sp_out0(addr, stage='③ 状态阶段（OUT 0 B）'):
    return ([SEP(stage + ' · SSPLIT'), fspl(0, 0), tok('OUT', addr, 0, '主机→Hub'), dat('DATA1', [], '主机→Hub'),
             hsk('ACK', 'Hub TT→主机'), SEP('TT↔接收器（全速）'), ftok('OUT', addr, 0, 'TT→接收器'),
             fdat('DATA1', [], 'TT→接收器'), fhsk('ACK', '接收器→TT'), SEP('CSPLIT'), fspl(1, 0),
             tok('OUT', addr, 0, '主机→Hub'), hsk('ACK', 'Hub TT→主机')])


def fs_in(addr, pid, bs):
    """one IN transaction as seen on the full-speed wire only (long data stages)"""
    return [ftok('IN', addr, 0, 'TT→接收器'), data(pid, bs, '接收器→TT', False), fhsk('ACK', 'TT→接收器')]


# ------------------------------------------------------------------ register values
def hcchar(addr, mps, ep=0, din=False, eptype=0, ls=False, ena=False):
    v = mps | ep << 11 | (1 << 15 if din else 0) | (1 << 17 if ls else 0) | eptype << 18 | addr << 22
    return f'0x{v | (1 << 31 if ena else 0):08x}'


def hctsiz(pid, n, pkts=1):
    return f'0x{({"DATA0": 0, "DATA2": 1, "DATA1": 2, "SETUP": 3}[pid] << 29) | pkts << 19 | n:08x}'
