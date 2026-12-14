#!/usr/bin/env python3
# Generates doc/readme/rpi3/images/usbkbd-register-timeline.svg (see doc/readme/rpi3/usb-hw-registers.md).
import sys
W,H=1400,1580
X={'kbd':140,'drv':420,'reg':770,'tt':1050,'dev':1285}
out=[]
def esc(s): return s.replace('&','&amp;').replace('<','&lt;').replace('>','&gt;')
def t(x,y,s,size=13,fill='#333',anchor='middle',bold=False,bg=True):
    st=' style="paint-order:stroke" stroke="#fafbfc" stroke-width="5" stroke-linejoin="round"' if bg else ''
    out.append(f'<text x="{x}" y="{y}" font-size="{size}" fill="{fill}" text-anchor="{anchor}"{" font-weight=\"bold\"" if bold else ""}{st}>{esc(s)}</text>')
def msg(y,a,b,s,color='#333',dash=False,s2=None):
    x1,x2=X[a],X[b]
    d=x2-x1; sgn=1 if d>0 else -1
    da=' stroke-dasharray="7 5"' if dash else ''
    out.append(f'<line x1="{x1+sgn*4}" y1="{y}" x2="{x2-sgn*6}" y2="{y}" stroke="{color}" stroke-width="2"{da} marker-end="url(#ar)"/>')
    mx=(x1+x2)/2
    if s2:
        t(mx,y-24,s,fill=color); t(mx,y-7,s2,fill=color)
    else:
        t(mx,y-7,s,fill=color)
def note(who,y,lines,color='#2f6fd0',w=300,fill='#fff'):
    x=X[who]-w/2; h=12+20*len(lines)
    out.append(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="6" fill="{fill}" stroke="{color}" stroke-width="1.5"/>')
    for i,l in enumerate(lines):
        t(X[who],y+22+20*i,l,fill='#222',bg=False)
    return y+h
def band(y,label,color):
    out.append(f'<rect x="20" y="{y}" width="{W-40}" height="26" rx="4" fill="{color}" opacity="0.13"/>')
    t(32,y+18,label,size=15,fill=color,anchor='start',bold=True,bg=False)

out.append(f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" viewBox="0 0 {W} {H}" font-family="\'PingFang SC\',\'Hiragino Sans GB\',\'Noto Sans CJK SC\',\'Helvetica Neue\',Arial,sans-serif" font-size="13">')
out.append('<defs><marker id="ar" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse"><path d="M0,0 L10,5 L0,10 z" fill="context-stroke"/></marker></defs>')
out.append(f'<rect width="{W}" height="{H}" fill="#fafbfc"/>')
t(W/2,38,'USB 键盘：从初始化到收到一次按键 —— 寄存器时序（rpi3 / DWC2）',size=22,fill='#111',bold=True,bg=False)
t(W/2,64,'ch0 = 控制传输（枚举、类请求） · ch6 = 键盘中断 IN 端点 · 键盘挂在 LAN7515 Hub 下，所以全程走 split 事务',size=14,fill='#666',bg=False)
heads=[('kbd','usbkbd 驱动','usbkbd.c','#8e44ad'),('drv','dwc2 驱动（CPU）','dwc2.c','#2f6fd0'),
       ('reg','DWC2 寄存器 / 硬件','通道 + 协议引擎 + DMA','#2e9d5b'),('tt','LAN7515 Hub · TT','高速 ↔ 低速','#d07a1c'),('dev','USB 键盘','EP0 + EP1 IN','#c0392b')]
for k,a,b,c in heads:
    x=X[k]
    out.append(f'<line x1="{x}" y1="130" x2="{x}" y2="{H-80}" stroke="{c}" stroke-width="1.5" stroke-dasharray="3 5" opacity="0.6"/>')
    out.append(f'<rect x="{x-105}" y="84" width="210" height="48" rx="8" fill="#fff" stroke="{c}" stroke-width="2"/>')
    t(x,104,a,size=15,fill=c,bold=True,bg=False); t(x,123,b,size=12,fill='#666',bg=False)

BL,GR,OR,RD,PU='#2f6fd0','#2e9d5b','#d07a1c','#c0392b','#8e44ad'
band(150,'阶段 0  给 USB 上电（GPU 管电源域）',BL)
note('drv',186,['VC 邮箱：MBOX_WRITE ← 消息地址|通道 8','SET_POWER_STATE(USB_HCD, on|wait)，轮询 MBOX_READ'],BL,w=440)
band(250,'阶段 1  核初始化 dwc2_init()',BL)
msg(300,'drv','reg','GAHBCFG=0 · 等 AHBIDLE · GRSTCTL.CSFTRST=1，等硬件自清 0',BL)
msg(335,'drv','reg','GUSBCFG |= FORCEHOST → 读 GINTSTS.CURMODE 确认主机',BL)
msg(370,'drv','reg','GINTMSK = HCHINT · GAHBCFG = DMA_EN | GLBL_INTR_EN',BL)
band(395,'阶段 2  根端口 + 枚举（全部在 ch0 上）',GR)
msg(445,'drv','reg','HPRT0：PWR → 等 CONNSTS → RST 50 ms → 等 ENA（high speed）',GR)
msg(475,'reg','tt','线上 SE0 复位 + chirp',GR)
note('tt',488,['Hub 先被枚举，再给键盘端口','PORT_POWER / PORT_RESET（也走 ch0）'],OR,w=270)
msg(580,'drv','reg','ch0: HCSPLT(Hub,端口) · HCDMA=setup_buf · HCTSIZ(8,1包,SETUP)','#222',s2='HCCHAR = addr 0 | EP0 | CONTROL | MPS 8 | LSPDDEV | CHENA')
msg(610,'reg','tt','SSPLIT + SETUP: 80 06 00 01 00 00 08 00',GR)
msg(635,'tt','dev','低速 SETUP → ACK',OR)
msg(660,'tt','reg','CSPLIT → ACK（未完成则 NYET 再取）',OR)
note('drv',675,['DATA 阶段（DATA1 IN）、STATUS 阶段（长度 0）同理','GET_DESCRIPTOR → SET_ADDRESS(n) → 读配置','→ SET_CONFIGURATION，之后 DEVADDR 填 n'],'#555',w=380)
band(760,'阶段 3  usbkbd_probe()：切 boot 协议，挂上中断 URB',PU)
msg(805,'kbd','drv','control(0x21, SET_PROTOCOL, boot)',PU)
msg(830,'drv','reg','ch0 SETUP: 21 0B 00 00 intf 00 00 00（无 DATA 阶段）','#222')
msg(860,'kbd','drv','control(0x21, SET_IDLE, 0)',PU)
msg(885,'drv','reg','ch0 SETUP: 21 0A 00 00 intf 00 00 00 → 只在变化时回数据','#222')
msg(915,'kbd','drv','usb_fill_int_urb(report[8]) + usb_submit_urb',PU)
msg(975,'drv','reg','ch6: halt · HCINT=0x3fff · HCINTMSK · HCSPLT(SSPLIT) · HCDMA=report','#222',s2='HCTSIZ(8,1包,DATA0/1) · HAINTMSK|=bit6 · HCCHAR=INTR|IN|EP1|CHENA')
band(1000,'阶段 4  一次轮询（循环）：SSPLIT → CSPLIT → 结果',RD)
msg(1045,'reg','tt','① SSPLIT + IN',GR)
msg(1070,'tt','reg','ACK（TT 收下了）',OR)
msg(1100,'reg','drv','HCINT6.ACK → HAINT bit6 → HCHINT → GIC IRQ',RD,dash=True)
note('drv',1112,['dwc2_irq → irq_fast（中断里直接做，不能 printf）','忙等 HFNUM 前进 2 个微帧 → HCSPLT |= COMPSPLT'],RD,w=380)
msg(1185,'drv','reg','重写 HCCHAR | CHENA',RD)
msg(1150,'tt','dev','② 低速 IN',OR)
msg(1180,'dev','tt','DATA 8 字节 / NAK',RD)
msg(1215,'reg','tt','③ CSPLIT + IN',GR)
msg(1245,'tt','reg','NYET → 下一微帧再 CSPLIT（≤3 次）',OR)
msg(1272,'tt','reg','NAK → 释放 ch6，bInterval 后回 ①',OR)
msg(1300,'tt','reg','DATA 8 字节 → DMA 写 report → XFERCOMPL',GR)
msg(1330,'reg','drv','④ IRQ：HAINTMSK &= ~bit6，schedule_work',RD,dash=True)
note('drv',1342,['⑤ rx_complete：读 / 写 1 清 HCINT6','实收 = 8 − HCTSIZ 剩余 · cache invalidate','包数为奇 → toggle ^= 1 · 释放 ch6'],BL,w=330)
msg(1440,'drv','kbd','giveback → usbkbd_irq_complete',PU)
note('kbd',1452,['⑥ rx_work：02 00 04 00 … = Shift+A','input_report_key / input_sync','usb_submit_urb → 回到 ①'],PU,w=250)
out.append(f'<line x1="40" y1="{H-50}" x2="{W-40}" y2="{H-50}" stroke="#ddd"/>')
out.append(f'<line x1="50" y1="{H-24}" x2="100" y2="{H-24}" stroke="#333" stroke-width="2" marker-end="url(#ar)"/>')
t(110,H-20,'实线：寄存器写 / 线上发包',anchor='start',bg=False)
out.append(f'<line x1="330" y1="{H-24}" x2="380" y2="{H-24}" stroke="{RD}" stroke-width="2" stroke-dasharray="7 5" marker-end="url(#ar)"/>')
t(390,H-20,'红虚线：中断',anchor='start',bg=False)
t(540,H-20,'源码：dwc2.c dwc2_init / control / dwc2_interrupt_rx_start / dwc2_irq / dwc2_interrupt_rx_complete；usbkbd.c probe / rx_work',anchor='start',fill='#666',bg=False)
out.append('</svg>')
open(sys.argv[1] if len(sys.argv) > 1 else 'doc/readme/rpi3/images/usbkbd-register-timeline.svg','w').write('\n'.join(out))
