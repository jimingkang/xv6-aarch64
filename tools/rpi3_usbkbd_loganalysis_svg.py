#!/usr/bin/env python3
# Generates doc/readme/rpi3/images/usbkbd-log-analysis.svg (see doc/readme/rpi3/usb-hw-registers.md).
import sys
W=1600
COLS=[('阶段',130,'#555'),('日志 / SETUP 字节',380,'#2f6fd0'),('线上数据包',330,'#d07a1c'),('主机 DWC2 寄存器变化',360,'#2e9d5b'),('Hub / 键盘内部变化',360,'#8e44ad')]
X0=20
ROWS=[
('① 根端口','#2f6fd0',
 ['GSNPSID=4f54280a  (OTG 2.80a)','hprt=100f hfnum=174009c','HPRT0: PWR→CONNSTS→RST 50ms→ENA'],
 ['SE0 ≥50 ms = 复位','chirp K ↔ KJKJ → 协商 480M','之后每 125 µs 一个 SOF'],
 ['HPRT0=0x100f：PWR(12) CONNSTS(0)','CONNDET(1) ENA(2) ENACHNG(3)','bit18:17=0 高速；HFNUM 递增'],
 ['LAN7515 上游口复位','切到 45 Ω 高速端接，地址=0']),
('② Hub 枚举','#2f6fd0',
 ['80 06 00 01 00 00 08 00','→ 12 01 00 02 09 00 02 40','00 05 01 00 00 00 00 00  SET_ADDRESS(1)'],
 ['SETUP+DATA0[8] → ACK','IN → DATA1[8] → ACK','OUT 零长 DATA1（状态阶段）'],
 ['HCCHAR: addr0 EP0 CTRL，MPS 8→64','HCTSIZ.PID: SETUP(3) → DATA1(2)','之后 DEVADDR=1'],
 ['0424:2514，USB2.0，class 9','protocol 2 = multi-TT（每口一个 TT）','状态阶段后 地址寄存器 ← 1']),
('③ 端口上电','#2f6fd0',
 ['a0 06 00 29 .. →','  09 29 04 0d 00 32 01 02 ff','23 03 08 00 0n 00 00 00  ×4 口'],
 ['HUB_GET_DESCRIPTOR','SET_FEATURE(PORT_POWER=8)'],
 ['4 口；0x000d=单口供电/复合/单口过流','0x32 → 上电稳定 100 ms','DeviceRemovable=02：口1 不可拔'],
 ['Hub 端口电源寄存器置位','PRTPWR 引脚 ↑ → 限流开关导通','USB-A 口 VBUS = 5 V']),
('④ 口3 连接','#d07a1c',
 ['a3 00 00 00 03 00 04 00 → 01 03 01 00','23 03 04 00 03 .. PORT_RESET','→ 03 03 11 00  status=303 low','23 01 10/14 .. 清 C_CONN/C_RESET'],
 ['D− 被键盘 1.5 kΩ 拉高 = 低速','Hub 在口3 驱动 SE0 ~10 ms'],
 ['usb_route[4]: hub=1 port=3','low_speed=1 → 之后全部走 split'],
 ['键盘 MCU 上电，D− 接上拉','SIE 见复位：地址←0，配置←0','EP1 关闭，toggle 复位','Hub 口状态 0x0301 → 0x0303']),
('⑤ 键盘描述符','#d07a1c',
 ['SSPLIT ACK addr=0 hcint=22','hcsplt=8000c083 hcchar=20040/28040','CSPLIT complete 8/8 hcint=21 hctsiz=0','→ 12 01 10 01 00 00 00 08'],
 ['高速: SSPLIT+SETUP+DATA0 → TT ACK','低速口: TT 发 SETUP / IN 给键盘','高速: CSPLIT IN → TT 交回数据'],
 ['HCSPLT=8000c083：hub 1 / port 3','HCCHAR bit17 LSPDDEV，bit15 IN','HCINT 22=ACK|CHHLTD → 发 CSPLIT','HCINT 21=ACK|XFERCOMPL；MPS→8'],
 ['SIE：SETUP 入 EP0 缓冲，必须 ACK','固件从 ROM 拷 8 字节进 EP0 IN','bMaxPacketSize0=8，USB 1.1','VID:PID = 2a7a:8a47']),
('⑥ 设地址','#d07a1c',
 ['00 05 04 00 00 00 00 00','之后 hcchar=1020008'],
 ['SETUP → 状态 IN 零长包 → ACK'],
 ['DEVADDR=4 → 0x1000000','0x1020008 = 地址4 | LSPDDEV | MPS 8'],
 ['状态阶段被 ACK 之后','地址寄存器 ← 4']),
('⑦ 配置描述符','#2e9d5b',
 ['80 06 00 02 00 00 3b 00  (59 字节)','bytes=8/8 ×7 + 3/3','hctsiz 0 / 40000000 交替'],
 ['8 对 SSPLIT / CSPLIT IN','DATA1, DATA0, DATA1 … 交替'],
 ['HCTSIZ.PID 0↔2 = DATA0/DATA1','接口0 03/01/01 = boot 键盘','EP 0x81 中断 MPS 8 间隔 10 ms'],
 ['ROM 描述符表按 8 字节分片','EP0 toggle 位逐包翻转','a0=总线供电+远程唤醒，100 mA']),
('⑧ 配置 + 类请求','#2e9d5b',
 ['00 09 01 00 00 00 00 00  SET_CONFIG','21 0b 00 00 00 00 00 00  SET_PROTOCOL','21 0a 00 00 00 00 00 00  SET_IDLE'],
 ['3 次控制传输，都无 DATA 阶段','SETUP → 状态 IN'],
 ['usb_match c3s1p1 → usbkbd_probe','input: event0 注册'],
 ['配置变量←1，EP1/EP2 使能','EP1 toggle←DATA0，状态=NAK','protocol←boot，idle←0','（只在按键变化时装填 EP1）']),
('⑨ ch6 布置','#c0392b',
 ['ch6 arm SSPLIT addr=4 ep1 IN DATA0','HCTSIZ=80008 HCCHAR=810e8808','HCDMA=c03de080'],
 ['每 10 ms：SSPLIT IN → CSPLIT IN','无按键：键盘回 NAK'],
 ['HCCHAR: CHENA|addr4|INTR|LS|IN|EP1|8','HCTSIZ: 1 包 8 字节 DATA0','HCDMA = kbd->report 总线地址'],
 ['EP1=NAK → SIE 自动回 NAK','固件约每 1 ms 扫描键盘矩阵']),
('⑩ 按下 e','#c0392b',
 ['HAINT=40 HCINT6=3','HCTSIZ left=0 → 8 bytes, next DATA1','report [0 0 8 0 0 0 0 0] → \'e\''],
 ['IN → DATA0[00 00 08 00 00 00 00 00]','→ ACK'],
 ['HAINT bit6；HCINT=XFERCOMPL|CHHLTD','cache invalidate，toggle → DATA1','下次 HCTSIZ=40080008'],
 ['矩阵行列导通 → usage 0x08','写 EP1 缓冲，状态=ACK 就绪','发出后 toggle→DATA1，回到 NAK']),
('⑪ 松开','#c0392b',
 ['report [0 0 0 0 0 0 0 0] prev 8 → up','next PID DATA0, HCTSIZ=80008'],
 ['IN → DATA1[00 ×8] → ACK'],
 ['toggle → DATA0','input_report_key(KEY_E, 0)'],
 ['装填全 0 报告，以 DATA1 发出','toggle → DATA0']),
]
LH=18
out=[]
def esc(s): return s.replace('&','&amp;').replace('<','&lt;').replace('>','&gt;')
def T(x,y,s,size=13,fill='#222',anchor='start',bold=False,mono=False):
    ff=' font-family="Menlo,\'PingFang SC\',\'Hiragino Sans GB\',monospace"' if mono else ''
    out.append(f'<text x="{x}" y="{y}" font-size="{size}" fill="{fill}" text-anchor="{anchor}"{ff}{" font-weight=\"bold\"" if bold else ""}>{esc(s)}</text>')
# layout
y=100
topo_y=y; y+=125
hdr_y=y; y+=36
rows_y=[]
for r in ROWS:
    n=max(len(r[2]),len(r[3]),len(r[4]),len(r[5]))
    h=n*LH+16
    rows_y.append((y,h)); y+=h
H=y+90
out.append(f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" viewBox="0 0 {W} {H}" font-family="\'PingFang SC\',\'Hiragino Sans GB\',\'Noto Sans CJK SC\',\'Helvetica Neue\',Arial,sans-serif" font-size="13">')
out.append('<defs><marker id="ar" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse"><path d="M0,0 L10,5 L0,10 z" fill="context-stroke"/></marker></defs>')
out.append(f'<rect width="{W}" height="{H}" fill="#fafbfc"/>')
T(W/2,38,'USB 键盘日志逐段分析：命令 → 线上数据包 → 主机寄存器 → 设备内部（Pi 3B+ 实板 + QEMU）',size=22,fill='#111',anchor='middle',bold=True)
T(W/2,64,'日志：doc/readme/rpi3/logs/pi3bplus-usbkbd-bytes-trace2.log（①–⑨）、qemu-usbkbd-trace2.log（⑩⑪）',size=14,fill='#666',anchor='middle')
# topology strip
boxes=[(40,'DWC2 根端口','HPRT0 · 高速','#2f6fd0'),(330,'Hub addr 1','0424:2514 · 4 口','#2e9d5b'),(640,'Hub addr 2','0424:2514 · 3 口（内置）','#2e9d5b'),(950,'网卡 addr 8','0424:7800（Hub2 口1）','#2e9d5b'),(1290,'键盘 addr 4','2a7a:8a47 · 低速（Hub1 口3）','#c0392b')]
ty=topo_y+10
for x,a,b,c in boxes:
    w=260 if x<1290 else 280
    out.append(f'<rect x="{x}" y="{ty}" width="{w}" height="56" rx="8" fill="#fff" stroke="{c}" stroke-width="2"/>')
    T(x+w/2,ty+24,a,size=15,fill=c,anchor='middle',bold=True); T(x+w/2,ty+44,b,size=12,fill='#555',anchor='middle')
for x1,x2,lab in [(300,328,''),(590,638,'口1'),(900,948,'口1')]:
    out.append(f'<line x1="{x1}" y1="{ty+28}" x2="{x2}" y2="{ty+28}" stroke="#555" stroke-width="2" marker-end="url(#ar)"/>')
    if lab: T((x1+x2)/2,ty+20,lab,size=12,fill='#555',anchor='middle')
# hub1 port3 -> keyboard, route below
out.append(f'<path d="M460,{ty+56} L460,{ty+84} L1430,{ty+84} L1430,{ty+58}" fill="none" stroke="#c0392b" stroke-width="2" stroke-dasharray="7 5" marker-end="url(#ar)"/>')
T(945,ty+104,'Hub1 口3 → TT 转低速（split 事务：HCSPLT hub=1 port=3）',size=12,fill='#c0392b',anchor='middle')
# header
x=X0
for name,w,c in COLS:
    out.append(f'<rect x="{x}" y="{hdr_y}" width="{w}" height="32" fill="{c}" opacity="0.15"/>')
    T(x+10,hdr_y+21,name,size=15,fill=c,bold=True); x+=w
# rows
for i,(r,(ry,h)) in enumerate(zip(ROWS,rows_y)):
    if i%2==0: out.append(f'<rect x="{X0}" y="{ry}" width="{W-2*X0}" height="{h}" fill="#f0f2f5"/>')
    out.append(f'<line x1="{X0}" y1="{ry+h}" x2="{W-X0}" y2="{ry+h}" stroke="#ddd"/>')
    x=X0
    T(x+10,ry+24,r[0],size=15,fill=r[1],bold=True)
    x+=COLS[0][1]
    for ci,cell in enumerate(r[2:]):
        mono = ci==0
        for li,line in enumerate(cell):
            T(x+10,ry+22+li*LH,line,size=12.5 if mono else 13,fill='#222' if not mono else '#1d3d7a',mono=mono)
        x+=COLS[ci+1][1]
# column separators
x=X0
for name,w,c in COLS[:-1]:
    x+=w
    out.append(f'<line x1="{x}" y1="{hdr_y}" x2="{x}" y2="{rows_y[-1][0]+rows_y[-1][1]}" stroke="#ddd"/>')
ly=H-60
T(X0,ly,'寄存器位：HCCHAR  CHENA[31] DEVADDR[28:22] EPTYPE[19:18] LSPDDEV[17] IN[15] EPNUM[14:11] MPS[10:0]  ·  HCTSIZ  PID[30:29](0=DATA0 2=DATA1 3=SETUP) PKTCNT[28:19] XFERSIZE[18:0]',size=12.5,fill='#444',mono=True)
T(X0+88,ly+24,'HCSPLT  SPLTENA[31] XACTPOS[15:14] HUBADDR[13:7] PRTADDR[6:0]  ·  HCINT  XFERCOMPL[0] CHHLTD[1] NAK[4] ACK[5] NYET[6]',size=12.5,fill='#444',mono=True)
out.append('</svg>')
open(sys.argv[1] if len(sys.argv) > 1 else 'doc/readme/rpi3/images/usbkbd-log-analysis.svg','w').write('\n'.join(out))
