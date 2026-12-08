"""Step-by-step interactive panel for each card of sdio-wifi-comm-steps.svg.

Each card gets a 1250 x PANEL_H panel with buttons (重来 / 上一步 / 下一步 / 自动):
  left    software stack: /bin/wifi, net.c, brcmf0_wq (NAPI), IRQ 62 top half,
          sdio.c / mmc core, boot context, and the microSD bootfs (SDHOST)
  middle  Arasan EMMC registers (0x3f300000) with the value written / read in
          this beat, a code box, and the six SDIO lines (CLK, CMD, DAT0-3)
  right   CYW43455: F0 CCCR registers, F1 backplane window registers, F2 FIFO,
          and on the 32-bit AXI backplane ChipCommon, SDIO core (INTSTATUS,
          HOSTINTMASK, mailbox), ARM CR4, TCM RAM (progress bar), D11; then AP

The panel is driven by the JavaScript emitted by script(): open the SVG
directly in a browser.  Without JavaScript (e.g. as <img>) only the static
layout shows.  Values are what the driver writes for that command; times and
lengths are examples.

Beat actions (state actions persist into later beats; prev/next replays):
  ('sw', key) / ('hl', key)      highlight a box
  ('rv', REG, value)             Arasan register value          (state)
  ('cv', key, value)             chip-side register / slot       (state)
  ('tcm', fraction, text)        TCM fill                        (state)
  ('dat1', bool)                 DAT1 held low                   (state)
  ('clk', text)                  bus clock label                 (state)
  ('code', [lines])              code box                        (state)
  ('cmd', label, 'r'|'l')        packet on CMD (host->card / card->host)
  ('dat', label, 'r'|'l')        packet on DAT0-3
  ('mv', a, b, label, color)     packet between two boxes
"""
import json
from html import escape

PANEL_H = 500
MONO = 'DejaVu Sans Mono, Menlo, monospace'
BLUE, BLUE_S = '#ddf4ff', '#0969da'
YEL, YEL_S = '#fff8c5', '#9a6700'
GREY, GREY_S = '#f6f8fa', '#57606a'
GREEN, GREEN_S = '#dafbe1', '#1a7f37'
PURP, PURP_S = '#fbefff', '#8250df'
ORANGE, ORANGE_S = '#fff1e5', '#bc4c00'
RED, RED_L = '#cf222e', '#ffebe9'

SW = [('wifi', '/bin/wifi（进程 3）', 'wifi_connect · brcmf_dcmd', BLUE, BLUE_S),
      ('net', 'net.c 网络核心', 'net_rx_dev · tcp_rx · xmit', PURP, PURP_S),
      ('wq', 'brcmf0_wq（NAPI）', 'brcmf_napi_poll · bus->lock', BLUE, BLUE_S),
      ('irq', 'IRQ 62 顶半部', 'arasan_sdio_irq', RED_L, RED),
      ('mmc', 'sdio.c 协议层', 'sdio_rw · cmd52/53 · 枚举', GREY, GREY_S),
      ('boot', '启动上下文 main()', 'initcall · brcmf_probe', BLUE, BLUE_S)]
REGS = [('04', 'BLKSIZECNT'), ('08', 'ARG1'), ('0c', 'CMDTM'), ('10', 'RESP0'), ('20', 'DATA'),
        ('24', 'STATUS'), ('28', 'CONTROL0'), ('2c', 'CONTROL1'), ('30', 'INTERRUPT'),
        ('34', 'IRPT_MASK'), ('38', 'IRPT_EN')]
F0 = [('02', 'IO_ENABLE'), ('03', 'IO_READY'), ('04', 'INT_ENABLE'), ('05', 'INT_PENDING'),
      ('07', 'BUS_IF'), ('13', 'SPEED')]
F1 = [('0a', '0x1000a SBADDRLOW'), ('0b', '0x1000b SBADDRMID'), ('0c', '0x1000c SBADDRHIGH'),
      ('0e', '0x1000e CHIPCLKCSR'), ('win', '0x8000–0xffff 窗口')]
SDC = [('intstatus', '+0x20 INTSTATUS'), ('hostintmask', '+0x24 HOSTINTMASK'), ('mbox', '+0x4c TOHOSTMBOX')]
WIRES = ['CLK', 'CMD', 'DAT0', 'DAT1', 'DAT2', 'DAT3']


def e(s):
    return escape(str(s), quote=True)


class Panel:
    def __init__(self, n, x0, y0):
        self.n, self.x0, self.y0 = n, x0, y0
        self.id = f'sp{n}'
        self.o = []
        self.boxes = {}
        self.init = {}

    def X(self, x):
        return self.x0 + x

    def Y(self, y):
        return self.y0 + y

    def t(self, x, y, s, size=12, fill='#1f2328', bold=False, anchor='start', mono=False, id=None):
        fam = f' font-family="{MONO}"' if mono else ''
        i = f' id="{id}"' if id else ''
        self.o.append(f'<text{i} x="{self.X(x):.1f}" y="{self.Y(y):.1f}" font-size="{size}" fill="{fill}" '
                      f'font-weight="{"bold" if bold else "normal"}" text-anchor="{anchor}"{fam}>{e(s)}</text>')

    def r(self, x, y, w, h, fill, stroke, sw=1.4, rx=6, dash=None, key=None):
        d = f' stroke-dasharray="{dash}"' if dash else ''
        self.o.append(f'<rect x="{self.X(x):.1f}" y="{self.Y(y):.1f}" width="{w:.1f}" height="{h:.1f}" rx="{rx}" '
                      f'fill="{fill}" stroke="{stroke}" stroke-width="{sw}"{d}/>')
        if key:
            self.boxes[key] = [round(self.X(x), 1), round(self.Y(y), 1), w, h]

    def slot(self, key, x, y, init='—', size=11.5, anchor='end', fill=BLUE_S):
        self.init[key] = init
        self.t(x, y, init, size, fill, True, anchor, True, id=f'{self.id}-v-{key}')

    def button(self, x, label, act, w):
        self.o.append(f'<g class="spbtn" data-p="{self.id}" data-a="{act}" style="cursor:pointer">'
                      f'<rect x="{self.X(x)}" y="{self.Y(6)}" width="{w}" height="24" rx="5" fill="#fff" stroke="{BLUE_S}"/>'
                      f'<text x="{self.X(x + w / 2)}" y="{self.Y(22)}" font-size="12.5" fill="{BLUE_S}" '
                      f'text-anchor="middle" font-weight="bold">{e(label)}</text></g>')

    # ---------------------------------------------------------------- layout
    def build(self):
        self.r(0, 0, 1250, PANEL_H, '#fbfcfd', '#d0d7de', 1, 6)
        self.t(10, 23, '逐步演示', 13, BLUE_S, True)
        self.t(80, 23, '点「下一步」一拍一拍看；寄存器值是驱动对这条命令写入 / 读回的值（时间、长度为示例）', 11.5, GREY_S)
        bx = 1250 - 4 * 86 - 70
        for i, (lab, act) in enumerate([('⟲ 重来', 'reset'), ('◀ 上一步', 'prev'), ('下一步 ▶', 'next'),
                                        ('自动 ▷', 'auto')]):
            self.button(bx + i * 86, lab, act, 80)
        self.t(1244, 23, '', 12.5, '#1f2328', True, 'end', True, id=f'{self.id}-ctr')
        # software stack
        for i, (k, name, sub, fill, st) in enumerate(SW):
            y = 40 + i * 54
            self.r(8, y, 232, 46, fill, st, 1.5, 6, '5 3' if k == 'boot' else None, key=k)
            self.t(124, y + 19, name, 13, '#1f2328', True, 'middle')
            self.t(124, y + 37, sub, 11, GREY_S, False, 'middle', True)
        self.r(8, 370, 232, 50, GREY, GREY_S, 1.2, 6, key='sd')
        self.t(124, 390, 'microSD bootfs（SDHOST 控制器）', 11.5, '#1f2328', True, 'middle')
        self.t(124, 408, 'BCM43455.BIN / .TXT / .CLM', 11, GREY_S, False, 'middle', True)
        # Arasan registers
        self.r(252, 36, 272, 26 + len(REGS) * 24 + 6, '#fff', BLUE_S, 1.8, 6, key='arasan')
        self.t(388, 54, 'BCM2837 Arasan EMMC 0x3f300000', 12.5, BLUE_S, True, 'middle')
        for i, (off, name) in enumerate(REGS):
            y = 64 + i * 24
            self.r(258, y, 260, 22, BLUE if name not in ('INTERRUPT', 'IRPT_MASK', 'IRPT_EN') else '#fff5f5',
                   '#b6d4f2', 0.8, 3, key='r:' + name)
            self.t(264, y + 15.5, '0x' + off, 10.5, GREY_S, mono=True)
            self.t(300, y + 15.5, name, 11.5, '#1f2328', True, mono=True)
            self.slot('r:' + name, 512, y + 15.5)
        # code box
        self.r(252, 372, 548, 82, '#fff', '#d0d7de', 1, 5, key='code')
        self.t(260, 386, '代码', 10.5, '#8c959f', True)
        self.o.append(f'<g id="{self.id}-code"></g>')
        # wires
        self.wx0, self.wx1 = 534, 800
        self.wy = [92 + i * 30 for i in range(6)]
        for i, n in enumerate(WIRES):
            y = self.wy[i]
            dash = ' stroke-dasharray="9 6"' if n == 'CLK' else ''
            idw = f' id="{self.id}-dat1"' if n == 'DAT1' else ''
            self.o.append(f'<path{idw} d="M{self.X(self.wx0)},{self.Y(y)} H{self.X(self.wx1)}" stroke="#4a90d9" '
                          f'stroke-width="3"{dash}/>')
            self.t(self.wx0 + 4, y - 5, n, 11.5, '#1f2328', True, mono=True)
            self.t(self.wx0 + 44, y - 5, f'GPIO{34 + i}', 9.5, GREY_S, mono=True)
        self.slot('clk', 790, 74, '', 11.5, 'end', BLUE_S)
        self.t(667, 290, 'CMD：48 位命令 / 响应', 11, GREY_S, False, 'middle')
        self.t(667, 306, 'DAT0–3：4-bit 数据；DAT1 兼卡中断', 11, GREY_S, False, 'middle')
        self.t(667, 322, 'DATA 口 PIO：CPU 逐个 32 位字搬', 11, GREY_S, False, 'middle')
        self.t(667, 352, '', 12, RED, True, 'middle', id=f'{self.id}-dat1t')
        # chip
        cx = 810
        self.r(cx, 36, 432, 372, '#fff', GREEN_S, 2.2, 8, key='chip')
        self.t(cx + 216, 56, 'CYW43455（芯片内部）', 14, '#1f2328', True, 'middle')
        self.t(cx + 100, 74, 'SDIO 接口（主机可见）', 11, GREEN_S, True, 'middle')
        self.t(cx + 320, 74, 'AXI backplane（32 位地址）', 11, GREEN_S, True, 'middle')
        # F0
        self.r(cx + 8, 80, 192, 22 + len(F0) * 19 + 4, GREEN, GREEN_S, 1.2, 5, key='b:f0')
        self.t(cx + 16, 96, 'F0 CCCR', 12, GREEN_S, True)
        for i, (a, n) in enumerate(F0):
            y = 104 + i * 19
            self.r(cx + 12, y, 184, 18, '#fff', '#b7dfc0', 0.6, 2, key='c:' + a)
            self.t(cx + 16, y + 13, '0x' + a, 10, GREY_S, mono=True)
            self.t(cx + 46, y + 13, n, 10.5, '#1f2328', mono=True)
            self.slot('c:' + a, cx + 192, y + 13, '—', 10.5, 'end', GREEN_S)
        # F1
        y1 = 80 + 22 + len(F0) * 19 + 12
        self.r(cx + 8, y1, 192, 22 + len(F1) * 19 + 4, GREEN, GREEN_S, 1.2, 5, key='b:f1')
        self.t(cx + 16, y1 + 16, 'F1 backplane', 12, GREEN_S, True)
        self.slot('c:fbr1', cx + 192, y1 + 16, '块 ?', 10.5, 'end', PURP_S)
        for i, (a, n) in enumerate(F1):
            y = y1 + 24 + i * 19
            self.r(cx + 12, y, 184, 18, '#fff', '#b7dfc0', 0.6, 2, key='c:' + a)
            self.t(cx + 16, y + 13, n, 10, '#1f2328', mono=True)
            self.slot('c:' + a, cx + 192, y + 13, '—', 10.5, 'end', GREEN_S)
        y2 = y1 + 22 + len(F1) * 19 + 12
        self.r(cx + 8, y2, 192, 408 - 8 - y2, GREEN, GREEN_S, 1.2, 5, key='b:f2')
        self.t(cx + 16, y2 + 16, 'F2 FIFO（SDPCM 帧）', 12, GREEN_S, True)
        self.slot('c:fbr2', cx + 192, y2 + 16, '块 ?', 10.5, 'end', PURP_S)
        self.slot('c:fifo', cx + 104, y2 + 38, '空', 11, 'middle', GREEN_S)
        # backplane column
        bx = cx + 212
        self.r(bx, 80, 212, 44, GREEN, GREEN_S, 1.2, 5, key='b:cc')
        self.t(bx + 8, 96, 'ChipCommon 0x18000000', 11.5, GREEN_S, True)
        self.t(bx + 8, 115, 'CHIPID', 10.5, '#1f2328', mono=True)
        self.slot('c:chipid', bx + 204, 115, '—', 10.5, 'end', GREEN_S)
        self.r(bx, 130, 212, 24 + len(SDC) * 19 + 2, RED_L, RED, 1.2, 5, key='b:sdcore')
        self.t(bx + 8, 146, 'SDIO core 0x18002000', 11.5, RED, True)
        for i, (k, n) in enumerate(SDC):
            y = 152 + i * 19
            self.r(bx + 4, y, 204, 18, '#fff', '#f0c0c0', 0.6, 2, key='c:' + k)
            self.t(bx + 8, y + 13, n, 10, '#1f2328', mono=True)
            self.slot('c:' + k, bx + 204, y + 13, '—', 10.5, 'end', RED)
        self.r(bx, 218, 212, 40, ORANGE, ORANGE_S, 1.2, 5, key='b:cr4')
        self.t(bx + 8, 234, 'ARM Cortex-R4（CR4 固件）', 11.5, ORANGE_S, True)
        self.slot('c:cr4', bx + 106, 251, 'reset', 11, 'middle', ORANGE_S)
        self.r(bx, 264, 212, 64, ORANGE, ORANGE_S, 1.2, 5, key='b:tcm')
        self.t(bx + 8, 280, 'TCM RAM 0x198000（BIN+NVRAM）', 11.5, ORANGE_S, True)
        self.r(bx + 8, 288, 196, 12, '#fff', ORANGE_S, 0.8, 2)
        self.o.append(f'<rect id="{self.id}-tcmbar" x="{self.X(bx + 8)}" y="{self.Y(288)}" width="0" height="12" '
                      f'rx="2" fill="{GREEN_S}"/>')
        self.tcmw = 196
        self.slot('c:tcm', bx + 106, 318, '0 / 600 KB', 10.5, 'middle', ORANGE_S)
        self.r(bx, 334, 212, 30, GREEN, GREEN_S, 1.2, 5, key='b:d11')
        self.t(bx + 106, 354, 'D11 802.11 MAC / PHY', 11.5, GREEN_S, True, 'middle')
        self.t(bx + 106, 382, 'F1 窗口 → backplane 任意地址', 10, GREY_S, False, 'middle')
        self.t(bx + 106, 396, 'F2 ↔ SDIO core 的帧 FIFO', 10, GREY_S, False, 'middle')
        self.o.append(f'<path d="M{self.X(cx + 200)},{self.Y(y1 + 60)} L{self.X(bx)},{self.Y(102)}" stroke="{PURP_S}" '
                      f'stroke-dasharray="4 3" fill="none"/>')
        self.o.append(f'<path d="M{self.X(cx + 200)},{self.Y(y2 + 30)} L{self.X(bx)},{self.Y(150)}" stroke="{RED}" '
                      f'stroke-dasharray="4 3" fill="none"/>')
        # AP
        self.r(bx + 40, 416, 132, 40, GREY, GREY_S, 1.2, 6, key='b:ap')
        self.t(bx + 106, 441, 'AP（空口 802.11）', 12, '#1f2328', True, 'middle')
        self.o.append(f'<path d="M{self.X(bx + 106)},{self.Y(364)} V{self.Y(416)}" stroke="#57606a" stroke-dasharray="3 3"/>')
        # caption
        self.o.append(f'<text id="{self.id}-cap" x="{self.X(625)}" y="{self.Y(484)}" font-size="13.5" fill="#1f2328" '
                      f'text-anchor="middle">在浏览器里直接打开这个 SVG，点「下一步」逐步播放（需要 JavaScript）</text>')
        self.o.append(f'<g id="{self.id}-fx"></g>')

    def spec(self, beats):
        anchors = {k: [b[0] + b[2] / 2, b[1] + b[3] / 2] for k, b in self.boxes.items()}
        return dict(beats=[dict(cap=c, acts=a) for c, a in beats], boxes=self.boxes, anchors=anchors, init=self.init,
                    wx0=self.X(self.wx0 + 70), wx1=self.X(self.wx1 - 6), cmdy=self.Y(self.wy[1]),
                    daty=self.Y((self.wy[2] + self.wy[5]) / 2), dat1y=self.Y(self.wy[3]),
                    datbox=[self.X(self.wx0), self.Y(self.wy[2] - 10), self.wx1 - self.wx0, self.wy[5] - self.wy[2] + 20],
                    codex=self.X(262), codey=self.Y(404), tcmw=self.tcmw)


PANELS = {}


def panel(n, x0, y0):
    beats = STEP_BEATS.get(n)
    if not beats:
        return None
    p = Panel(n, x0, y0)
    p.build()
    PANELS[p.id] = p.spec(beats)
    return p.o


JS = r"""
(function(){
var NS='http://www.w3.org/2000/svg', P=window.SDIO_PANELS;
function $(id){return document.getElementById(id);}
function mk(tag,a,par){var n=document.createElementNS(NS,tag);for(var k in a)n.setAttribute(k,a[k]);if(par)par.appendChild(n);return n;}
var COL={cmdr:'#0969da',cmdl:'#1a7f37',datr:'#8250df',datl:'#1a7f37'};
function state(p,i){
  var s={v:{},dat1:false,clk:'',code:[],tcm:[0,'0 / 600 KB'],chg:{}};
  for(var k in p.init)s.v[k]=p.init[k];
  for(var j=0;j<=i;j++)p.beats[j].acts.forEach(function(a){
    if(a[0]=='rv'){s.v['r:'+a[1]]=a[2];if(j==i)s.chg['r:'+a[1]]=1;}
    else if(a[0]=='cv'){s.v['c:'+a[1]]=a[2];if(j==i)s.chg['c:'+a[1]]=1;}
    else if(a[0]=='tcm'){s.tcm=[a[1],a[2]];if(j==i)s.chg['c:tcm']=1;}
    else if(a[0]=='dat1')s.dat1=a[1];
    else if(a[0]=='clk')s.clk=a[1];
    else if(a[0]=='code')s.code=a[1];
  });
  s.v['c:tcm']=s.tcm[1];s.v['clk']=s.clk;
  return s;
}
function hl(fx,b,col){mk('rect',{x:b[0]-3,y:b[1]-3,width:b[2]+6,height:b[3]+6,rx:6,fill:col,'fill-opacity':0.13,stroke:col,'stroke-width':3},fx);}
function packet(fx,p1,p2,label,col,delay){
  var w=label.length*7.2+16;for(var c of label)if(c.charCodeAt(0)>0x2e80)w+=4.8;
  var g=mk('g',{},fx);g.style.opacity=0;
  mk('rect',{x:-w/2,y:-10,width:w,height:20,rx:5,fill:col},g);
  var t=mk('text',{x:0,y:4,'font-size':11.5,fill:'#fff','font-weight':'bold','text-anchor':'middle'},g);t.textContent=label;
  var tr=function(p){return 'translate('+p[0]+'px,'+p[1]+'px)';};
  g.style.transform=tr(p1);
  g.animate([{transform:tr(p1),opacity:1},{transform:tr(p2),opacity:1}],{duration:850,delay:delay,fill:'forwards',easing:'ease-in-out'});
}
function show(id,i){
  var p=P[id];i=Math.max(0,Math.min(p.beats.length-1,i));p.i=i;
  var s=state(p,i), b=p.beats[i];
  for(var k in s.v){var n=$(id+'-v-'+k);if(n){n.textContent=s.v[k];n.setAttribute('fill',s.chg[k]?'#cf222e':(k.indexOf('r:')==0?'#0969da':n.getAttribute('data-c')||n.getAttribute('fill')));}}
  $(id+'-dat1').setAttribute('stroke',s.dat1?'#cf222e':'#4a90d9');$(id+'-dat1').setAttribute('stroke-width',s.dat1?5:3);
  $(id+'-dat1t').textContent=s.dat1?'DAT1 被芯片拉低 = 卡中断':'';
  $(id+'-tcmbar').setAttribute('width',p.tcmw*s.tcm[0]);
  var cg=$(id+'-code');while(cg.firstChild)cg.removeChild(cg.firstChild);
  s.code.forEach(function(l,k){var t=mk('text',{x:p.codex,y:p.codey+k*16,'font-size':11.5,fill:'#cf222e','font-family':'DejaVu Sans Mono, Menlo, monospace'},cg);t.textContent=l;t.setAttribute('xml:space','preserve');});
  var cap=$(id+'-cap');cap.textContent=b.cap;cap.removeAttribute('textLength');cap.removeAttribute('lengthAdjust');
  if(cap.getComputedTextLength()>1230){cap.setAttribute('textLength',1230);cap.setAttribute('lengthAdjust','spacingAndGlyphs');}
  $(id+'-ctr').textContent=(i+1)+' / '+p.beats.length;
  var fx=$(id+'-fx');while(fx.firstChild)fx.removeChild(fx.firstChild);
  var delay=0;
  for(var k in s.chg)if(p.boxes[k])hl(fx,p.boxes[k],'#cf222e');
  b.acts.forEach(function(a){
    if(a[0]=='sw'||a[0]=='hl'){var bb=p.boxes[a[1]];if(bb)hl(fx,bb,a[1].indexOf('b:')==0?'#1a7f37':'#0969da');}
    else if(a[0]=='cmd'||a[0]=='dat'){
      var y=a[0]=='cmd'?p.cmdy:p.daty, L=[p.wx0,y], R=[p.wx1,y];
      if(a[0]=='dat')mk('rect',{x:p.datbox[0],y:p.datbox[1],width:p.datbox[2],height:p.datbox[3],fill:a[2]=='r'?'#8250df':'#1a7f37','fill-opacity':0.08},fx);
      packet(fx,a[2]=='r'?L:R,a[2]=='r'?R:L,a[1],COL[a[0]+a[2]],delay);delay+=950;}
    else if(a[0]=='mv'){packet(fx,p.anchors[a[1]],p.anchors[a[2]],a[3],a[4],delay);delay+=950;}
  });
  p.dur=delay+2600;
}
function stop(id){var p=P[id];if(p.timer){clearTimeout(p.timer);p.timer=null;}var t=document.querySelector('.spbtn[data-p="'+id+'"][data-a="auto"] text');if(t)t.textContent='自动 ▷';}
function auto(id){var p=P[id];if(p.timer){stop(id);return;}
  var t=document.querySelector('.spbtn[data-p="'+id+'"][data-a="auto"] text');if(t)t.textContent='暂停 ❚❚';
  var step=function(){if(p.i>=p.beats.length-1){show(id,0);}else show(id,p.i+1);p.timer=setTimeout(step,p.dur);};
  p.timer=setTimeout(step,300);}
document.querySelectorAll('.spbtn').forEach(function(g){g.addEventListener('click',function(){
  var id=g.getAttribute('data-p'),a=g.getAttribute('data-a'),p=P[id];
  if(a=='auto'){auto(id);return;}
  stop(id);
  if(a=='next')show(id,p.i+1);else if(a=='prev')show(id,p.i-1);else show(id,0);});});
document.querySelectorAll('[id$="-v-r:BLKSIZECNT"]').forEach(function(){});
for(var id in P){
  for(var k in P[id].init){var n=$(id+'-v-'+k);if(n)n.setAttribute('data-c',n.getAttribute('fill'));}
  show(id,0);}
})();
"""


def script():
    data = json.dumps(PANELS, ensure_ascii=False, separators=(',', ':'))
    return '<script type="text/javascript"><![CDATA[\nwindow.SDIO_PANELS=' + data + ';\n' + JS + ']]></script>'


# ------------------------------------------------------------------ beats
P_, G_, B_, R_, O_, Y_ = PURP_S, GREEN_S, BLUE_S, RED, ORANGE_S, YEL_S

STEP_BEATS = {
    0: [
        ('main() 在 CPU0 上：先 device_init、sdio_bus_init，总线先存在；还没有任何进程',
         [('sw', 'boot'), ('code', ['main():', '  device_init(); sdio_bus_init(); usb_bus_init();',
                                    '  procinit(); workqueue_init(); netinit(); gicv3init();'])]),
        ('sdio_bus_init 注册 sdio_bus：以后 SDIO function 按 vendor/device/function 匹配驱动',
         [('mv', 'boot', 'mmc', 'sdio_bus', B_)]),
        ('do_initcalls：arasan-sdio 是 order 1 的 module_init → 立即 arasan_probe（消息 1）',
         [('code', ['do_initcalls():', '  arasan_sdio_driver_init()   // order 1 → 消息 1、2',
                    '  （挂 rootfs：FAT32 bootfs）', '  brcmfmac_driver_init()      // late order 2']),
          ('mv', 'boot', 'arasan', 'arasan_probe', B_)]),
        ('mmc_add_host → sdio_scan_host：只走 CMD 线枚举出 sdio0:1/2/3（消息 2）',
         [('sw', 'mmc'), ('cmd', 'CMD0/5/3/7/52', 'r'), ('hl', 'b:f0')]),
        ('挂 rootfs：bootfs 在 microSD 上，走 SDHOST 控制器，和 Wi-Fi 的 Arasan 是两套硬件',
         [('hl', 'sd'), ('mv', 'sd', 'boot', 'FAT32 挂载', GREY_S)]),
        ('brcmfmac（late order 2）：init_workqueue(brcmf0_wq)，sdio_register_driver → brcmf_probe(F1)',
         [('code', ['brcmfmac_driver_init():', '  init_workqueue(&brcmf_wq[i], "brcmf0_wq", 1);',
                    '  sdio_register_driver(&brcmf_driver);  // → sdio_match → brcmf_probe']),
          ('mv', 'boot', 'wq', 'brcmf0_wq', B_), ('mv', 'mmc', 'boot', 'brcmf_probe', B_)]),
        ('userinit → /init → /bin/wifi：进程开始存在，连接走消息 6、7',
         [('mv', 'boot', 'wifi', 'userinit', B_), ('sw', 'wifi')]),
    ],
    1: [
        ('gpio_init：GPIO34–39 选 ALT3（SD1 → Arasan），35–39（CMD、DAT0–3）上拉，CLK 不拉',
         [('sw', 'boot'), ('hl', 'arasan'), ('code', ['gpio_init():', '  GPFSEL3/4: GPIO34..39 = ALT3 (SD1)',
                                                    '  GPPUD = 2; GPPUDCLK1 = 0xf8   // 35..39 上拉'])]),
        ('复位控制器：CONTROL1.SRST_HC（bit24）置 1，等它自己清零',
         [('rv', 'CONTROL1', '0x01000000'), ('code', ['CONTROL1 |= SRST_HC;   // 整个 host 复位', '等 SRST_HC 回 0'])]),
        ('关中断：IRPT_EN=0；状态位全开，但 CARD_INT 检测先关（7e999b7）；清掉所有状态',
         [('rv', 'IRPT_EN', '0x00000000'), ('rv', 'IRPT_MASK', '0xfffffeff'), ('rv', 'INTERRUPT', '0x00000000'),
          ('code', ['IRPT_EN = 0;', 'IRPT_MASK = ~INT_CARD_INT;   // bit8 先不检测', 'INTERRUPT = 0xffffffff;   // 写 1 清'])]),
        ('VideoCore 邮箱 GET_CLOCK_RATE(EMMC)：基准时钟 200 MHz',
         [('code', ['mailbox_clock():', '  tag 0x00030002 GET_CLOCK_RATE, clock id 1 (EMMC)', '  → 200000000 Hz'])]),
        ('分频到 400 kHz 识别时钟：SDCLK = 200 MHz / (2 × 0xfa)；等 CLK_STABLE 再开 CLK_EN',
         [('rv', 'CONTROL1', '0x000efa07'), ('clk', '400 kHz'),
          ('code', ['arasan_set_clock(400000):', '  N = 0xfa → CONTROL1[15:8]=fa, DATA_TOUNIT=0xe',
                    '  INTLEN(b0) → 等 STABLE(b1) → CLK_EN(b2)'])]),
        ('枚举完（消息 2）：默认速度 25 MHz，N = 4',
         [('rv', 'CONTROL1', '0x000e0407'), ('clk', '25 MHz')]),
        ('卡在 CCCR 0x13 报 SHS → 置 EHS，切 50 MHz（N = 2）；50 MHz 读回的 CIS 和 25 MHz 一致才保留',
         [('rv', 'CONTROL1', '0x000e0207'), ('clk', '50 MHz'), ('cv', '13', '0x03'),
          ('code', ['sdio_set_speed():', '  CCCR 0x13 |= EHS;  arasan_set_clock(50000000);',
                    '  memcmp(CIS@25MHz, CIS@50MHz) == 0 → 保留'])]),
    ],
    2: [
        ('CMD0：卡复位到 idle；CMDTM = 命令号 0，不要响应',
         [('sw', 'mmc'), ('rv', 'ARG1', '0x00000000'), ('rv', 'CMDTM', '0x00000000'), ('cmd', 'CMD0', 'r'),
          ('code', ['sdio_scan_host(host):', '  mmc_command(CMD0)   // RSPNS_NONE'])]),
        ('CMD5 arg=0：问 I/O OCR；CMDTM = 0x05 | RSPNS_48（R4 不查 CRC）',
         [('rv', 'CMDTM', '0x05020000'), ('cmd', 'CMD5 arg=0', 'r')]),
        ('R4：bit30:28 NF=3（3 个 I/O function），bit23:0 电压窗口；IORDY 还是 0',
         [('rv', 'RESP0', '0x30ff8000'), ('rv', 'INTERRUPT', '0x00000001'), ('cmd', 'R4 NF=3', 'l')]),
        ('带上电压窗口反复发 CMD5，直到 R4 bit31 IORDY = 1',
         [('rv', 'ARG1', '0x00ff8000'), ('cmd', 'CMD5 OCR', 'r'), ('rv', 'RESP0', '0xb0ff8000'), ('cmd', 'R4 IORDY=1', 'l')]),
        ('CMD3：卡报出 RCA（R6）；CMD7(RCA<<16) 选中卡，进入 transfer 状态',
         [('rv', 'ARG1', '0x00010000'), ('rv', 'CMDTM', '0x071a0000'), ('cmd', 'CMD3', 'r'), ('cmd', 'R6 RCA=1', 'l'),
          ('cmd', 'CMD7 RCA', 'r'), ('rv', 'RESP0', '0x00001e00')]),
        ('CMD52 W F0 0x07 = 0x02 → 卡切 4-bit；host CONTROL0 bit1 也切 4-bit',
         [('rv', 'ARG1', '0x80000e02'), ('rv', 'CMDTM', '0x341a0000'), ('cmd', 'CMD52 W 0x07=02', 'r'),
          ('cmd', 'R5', 'l'), ('cv', '07', '0x02'), ('rv', 'CONTROL0', '0x00000002'),
          ('code', ['cmd52_host(F0, CCCR_BUS_INTERFACE, W, 0x02);', 'arasan_set_bus_width(4):  CONTROL0 |= C0_4BIT'])]),
        ('CMD52 读每个 function 的 FBR 和 CIS：MANFID = 02d0:a9a6 → device_register(sdio0:1/2/3)',
         [('rv', 'ARG1', '0x00021200'), ('cmd', 'CMD52 R FBR/CIS', 'r'), ('cmd', 'R5 …', 'l'), ('hl', 'b:f0')]),
        ('CMD52 R 0x13：SHS = 1，卡支持高速',
         [('rv', 'ARG1', '0x00002600'), ('cmd', 'CMD52 R 0x13', 'r'), ('cmd', 'R5 SHS=1', 'l'), ('cv', '13', '0x01')]),
        ('CMD52 W 0x13 = 0x03（EHS），host 切 50 MHz，再读 CIS 比对',
         [('rv', 'ARG1', '0x80002603'), ('cmd', 'CMD52 W 0x13=03', 'r'), ('cv', '13', '0x03'),
          ('rv', 'CONTROL1', '0x000e0207'), ('clk', '50 MHz')]),
    ],
    3: [
        ('sdio_match 找到 brcmfmac → brcmf_probe(F1)，仍在启动上下文（还没有进程，不拿 💤 mmc-request）',
         [('sw', 'boot'), ('mv', 'mmc', 'boot', 'brcmf_probe', B_), ('clk', '50 MHz'),
          ('code', ['brcmf_probe(func1):', '  sdio_enable_func(F1); sdio_set_block_size(...);', '  brcmf_clock_prepare(); 读 CHIPID'])]),
        ('CMD52 W F0 0x02 = 0x02 打开 F1，轮询 0x03 直到 IO_READY 的 F1 位；F2 等固件跑起来再开',
         [('rv', 'ARG1', '0x80000402'), ('rv', 'CMDTM', '0x341a0000'), ('cmd', 'CMD52 W 0x02=02', 'r'),
          ('cv', '02', '0x02'), ('cmd', 'CMD52 R 0x03', 'r'), ('cmd', 'R5 = 02', 'l'), ('cv', '03', '0x02')]),
        ('FBR 块大小：F1 = 64、F2 = 512（写 0x110/0x210 再读回）→ 块模式 CMD53 可用',
         [('rv', 'ARG1', '0x80022040'), ('cmd', 'CMD52 W 0x110=64', 'r'), ('cv', 'fbr1', '块 64 B'),
          ('cmd', 'CMD52 W 0x210/211', 'r'), ('cv', 'fbr2', '块 512 B')]),
        ('F1 CHIPCLKCSR 请求 ALP 时钟，轮询直到 bit6 ALP_AVAIL：之后才能访问 backplane',
         [('rv', 'ARG1', '0x92001c08'), ('cmd', 'CMD52 W 0x1000e=08', 'r'), ('cv', '0e', '0x08'),
          ('cmd', 'R5 0x48', 'l'), ('cv', '0e', '0x48 ALP')]),
        ('3 条 CMD52 写 SBADDRLOW/MID/HIGH：把 F1 的 32 KB 窗口对准 backplane 0x18000000（ChipCommon）',
         [('cmd', 'W 0x1000a=00', 'r'), ('cmd', 'W 0x1000b=00', 'r'), ('cmd', 'W 0x1000c=18', 'r'),
          ('rv', 'ARG1', '0x92001818'), ('cv', '0a', '0x00'), ('cv', '0b', '0x00'), ('cv', '0c', '0x18'),
          ('cv', 'win', '→0x18000000'), ('hl', 'b:cc')]),
        ('CMD53 R F1 4 B @0x8000（窗口内偏移 0 | 32 位访问标志）：CHIPID = 0x15264345 → BCM4345 rev 6',
         [('rv', 'BLKSIZECNT', '0x00010004'), ('rv', 'ARG1', '0x15000004'), ('rv', 'CMDTM', '0x353a0012'),
          ('cmd', 'CMD53 R F1 4 B', 'r'), ('mv', 'b:cc', 'b:f1', 'CHIPID', G_), ('dat', '15264345', 'l'),
          ('rv', 'DATA', '0x15264345'), ('cv', 'chipid', '0x15264345')]),
        ('从 bootfs 流式打开 BCM43455.BIN / .TXT / .CLM（SDHOST 控制器，不走 SDIO）',
         [('hl', 'sd'), ('mv', 'sd', 'boot', 'BIN/TXT/CLM', GREY_S)]),
    ],
    4: [
        ('经 F1 窗口读 EROM 描述符：各 core 基址；CR4 bank 寄存器 → TCM 大小，RAM base 0x198000',
         [('clk', '50 MHz'), ('dat', 'EROM 描述符', 'l'), ('hl', 'b:sdcore'), ('hl', 'b:cr4'), ('hl', 'b:tcm'),
          ('code', ['brcmf_scan_cores(): EROM → ChipCommon/SDIO/CR4 基址', 'brcmf_get_raminfo(): TCM base 0x198000'])]),
        ('set_passive：经 CR4 wrapper 的 IOCTL/RESET_CTL 让 CR4 停下，D11 保持复位',
         [('cmd', 'CMD53 W ioctrl', 'r'), ('mv', 'b:f1', 'b:cr4', 'HALT', O_), ('cv', 'cr4', 'HALT')]),
        ('把窗口对准 TCM：0x198000 & ~0x7fff → LOW=0x80、MID=0x19、HIGH=0x00',
         [('cmd', 'CMD52 ×3 窗口', 'r'), ('cv', '0a', '0x80'), ('cv', '0b', '0x19'), ('cv', '0c', '0x00'),
          ('cv', 'win', '→0x00198000'), ('hl', 'b:tcm')]),
        ('读 8 KB 固件 → 一条块模式 CMD53：128 块 × 64 B；CPU 逐字写 DATA 口（2048 个 32 位字）',
         [('mv', 'sd', 'boot', 'fat32readnext 8 KB', GREY_S), ('rv', 'BLKSIZECNT', '0x00800040'),
          ('rv', 'ARG1', '0x9d000080'), ('rv', 'CMDTM', '0x353a0022'), ('dat', 'CMD53 W 128×64 B', 'r'),
          ('rv', 'DATA', 'PIO ×2048'), ('mv', 'b:f1', 'b:tcm', '8 KB', O_), ('tcm', 0.013, '8 KB / 600 KB'),
          ('code', ['brcmf_write_firmware(): fat32readnext(8 KB)', '  brcmf_backplane_transfer(W) → sdio_rw(F1)',
                    '    sdio_cmd53_blocks(F1, W, addr, 128 块)   // 块模式'])]),
        ('写满 32 KB（4 条）换一次窗口：3 条 CMD52 改 SBADDRLOW/MID（全程约 19 次）',
         [('dat', 'CMD53 W 128×64 B', 'r'), ('tcm', 0.053, '32 KB：换窗口'), ('cmd', 'CMD52 ×3 换窗口', 'r'),
          ('cv', '0a', '0x00'), ('cv', '0b', '0x1a'), ('cv', 'win', '→0x001a0000')]),
        ('……约 76 条块模式 CMD53 写完 616000 B（实板约 550 ms）',
         [('dat', 'CMD53 W …', 'r'), ('mv', 'b:f1', 'b:tcm', 'BIN', O_), ('tcm', 1.0, '616000 B 写完')]),
        ('NVRAM（BCM43455.TXT 转成 NUL 分隔 + 末尾 token）写到 RAM 尾部',
         [('dat', 'NVRAM 2052 B', 'r'), ('mv', 'b:f1', 'b:tcm', 'NVRAM', O_), ('tcm', 1.0, 'BIN + NVRAM（尾部）')]),
        ('回读 0x198000 的复位向量 b83ef198；末尾 64 B 只比对齐的整字（32 位访问，奇地址会错位）',
         [('dat', 'reset vector', 'l'), ('rv', 'DATA', '0xb83ef198'),
          ('code', ['brcmf_backplane_read32(rambase) == rv  // b83ef198',
                    'tail: end = size & ~3; 比 [end-64, end)', '不一致只警告（d732a44）'])]),
        ('set_active：复位向量写到地址 0，放开 CR4 → 固件开始运行',
         [('cmd', 'CMD53 W ioctrl', 'r'), ('mv', 'b:f1', 'b:cr4', 'RUN', O_), ('cv', 'cr4', 'RUN（固件运行）')]),
    ],
    5: [
        ('CHIPCLKCSR 置 FORCE_HT；TOSBMAILBOXDATA 写 SDPCM 协议版本 4',
         [('clk', '50 MHz'), ('cv', 'cr4', 'RUN（固件运行）'), ('tcm', 1.0, 'BIN + NVRAM'), ('cv', '0e', '0x02 HT'),
          ('cmd', 'CMD52 W 0x1000e', 'r'), ('dat', 'TOSBMBOX = 4<<16', 'r'), ('mv', 'b:f1', 'b:sdcore', 'mbox', P_)]),
        ('CMD52 W 0x02 = 0x06 打开 F2，轮询 0x03：固件起来了 F2 才 ready',
         [('rv', 'ARG1', '0x80000406'), ('rv', 'CMDTM', '0x341a0000'), ('cmd', 'CMD52 W 0x02=06', 'r'),
          ('cv', '02', '0x06'), ('cmd', 'R5 IO_READY=06', 'l'), ('cv', '03', '0x06'), ('hl', 'b:f2')]),
        ('HOSTINTMASK = 0x200000f0：哪些 SDIO core 事件会拉 DAT1（FRAME_IND、HOST_INT…）',
         [('dat', 'W HOSTINTMASK', 'r'), ('cv', 'hostintmask', '0x200000f0')]),
        ('轮询 TOHOSTMAILBOXDATA：FWREADY（bit3），协议版本 4；回 SMB_INT_ACK',
         [('dat', 'R TOHOSTMBOX', 'l'), ('cv', 'mbox', '0x00040008')]),
        ('第一次 BCDC 往返：F2 写 ch0 GET "ver"，固件回版本串（消息 6 的格式）',
         [('dat', 'F2 W ch0 ver', 'r'), ('mv', 'b:f2', 'b:cr4', 'dcmd', O_), ('mv', 'b:cr4', 'b:f2', 'reply', O_),
          ('dat', 'F2 R ch0 reply', 'l'), ('code', ['brcmf_iovar("ver") → brcmf_dcmd(GET_VAR 262)', 'brcmf_download_clm · "cur_etheraddr" · UP'])]),
        ('register_netdev(wlan0)：网络核心看到一块「以太网卡」；NAPI weight 16 挂在 brcmf0_wq',
         [('mv', 'boot', 'net', 'wlan0', P_), ('sw', 'net'), ('sw', 'wq')]),
        ('CMD52 W 0x04 = 0x03：CCCR INT_ENABLE 打开总开关 + F1',
         [('rv', 'ARG1', '0x80000803'), ('cmd', 'CMD52 W 0x04=03', 'r'), ('cv', '04', '0x03')]),
        ('arasan_sdio_irq_enable：先清 CARD_INT，再开 IRPT_MASK（检测）和 IRPT_EN（信号）',
         [('rv', 'INTERRUPT', '0x00000000'), ('rv', 'IRPT_MASK', '0xffffffff'), ('rv', 'IRPT_EN', '0x00000100'),
          ('code', ['arasan_card_irq_on():', '  INTERRUPT = CARD_INT;  IRPT_MASK |= CARD_INT;', '  IRPT_EN = CARD_INT;   // 从此帧到达就拉 DAT1'])]),
    ],
    6: [
        ('/bin/wifi 发一条 iovar：🔒 brcmf-iovar 保护 iovar_buf',
         [('sw', 'wifi'), ('clk', '50 MHz'), ('cv', 'cr4', 'RUN'), ('cv', 'fbr2', '块 512 B'),
          ('rv', 'IRPT_MASK', '0xffffffff'), ('rv', 'IRPT_EN', '0x00000100'),
          ('code', ['brcmf_iovar(bus, "bus:rxglom", &v, 4, SET)   🔒 iovar_lock',
                    '  brcmf_dcmd(bus, 263 SET_VAR, buf, len, 1)  🔒 bus->lock'])]),
        ('brcmf_dcmd：reqid++，SDPCM 头（12 B，ch0，seq）+ BCDC 头（16 B）+ "bus:rxglom\\0"+值',
         [('mv', 'wifi', 'mmc', 'brcmf_f2_transfer', B_),
          ('code', ['SDPCM: len ~len seq chan=0 doff=12 … tx_max', 'BCDC : cmd=263 len flags=id<<16|SET status',
                    'sdio_rw(F2, W, 固定地址)   💤 mmc-request'])]),
        ('一条字节模式 CMD53 W F2（48 B < 512）；backplane 窗口已缓存，不用再发 CMD52',
         [('rv', 'BLKSIZECNT', '0x00010030'), ('rv', 'ARG1', '0xa1000030'), ('rv', 'CMDTM', '0x353a0002'),
          ('dat', 'ch0 SET rxglom', 'r'), ('rv', 'DATA', 'PIO ×12'), ('hl', 'b:f2')]),
        ('固件从 F2 FIFO 取出命令执行',
         [('mv', 'b:f2', 'b:cr4', 'dcmd id=24', O_)]),
        ('回复放进 F2 FIFO → SDIO core 置 INTSTATUS.FRAME_IND → 芯片拉低 DAT1',
         [('mv', 'b:cr4', 'b:f2', 'reply', O_), ('cv', 'fifo', '1 帧（ch0 回复）'), ('cv', 'intstatus', '0x00000040'),
          ('dat1', True), ('cv', '05', '0x02')]),
        ('CMD52 R F0 0x05 INT_PENDING = 0x02：F1 真的有中断',
         [('rv', 'ARG1', '0x00000a00'), ('rv', 'CMDTM', '0x341a0000'), ('cmd', 'CMD52 R 0x05', 'r'),
          ('rv', 'RESP0', '0x00001002'), ('cmd', 'R5 data=02', 'l')]),
        ('CMD53 读 F1 INTSTATUS = 0x40，写同值清除 → 芯片松开 DAT1',
         [('dat', 'INTSTATUS 0x40', 'l'), ('dat', 'W1C 0x40', 'r'), ('cv', 'intstatus', '0x00000000'),
          ('dat1', False), ('cv', '05', '0x00')]),
        ('CMD53 R F2：先读 64 B 拿 SDPCM 头（len/~len），再读余下',
         [('rv', 'BLKSIZECNT', '0x00010040'), ('rv', 'ARG1', '0x21000040'), ('rv', 'CMDTM', '0x353a0012'),
          ('dat', 'F2 R 64 B', 'l'), ('cv', 'fifo', '空')]),
        ('ch0、id 相同 → 拷进 bus->ctl，brcmf_dcmd 返回 status=0（≤3 s 超时）',
         [('mv', 'mmc', 'wifi', 'ctl_id == id', G_), ('sw', 'wifi')]),
    ],
    7: [
        ('准备：DOWN/UP、event_msgs、SET_INFRA/AUTH/WSEC、wpa_auth=WPA2_PSK；PBKDF2 算 PMK',
         [('sw', 'wifi'), ('clk', '50 MHz'), ('cv', 'cr4', 'RUN'), ('dat', 'ch0 × 若干', 'r'),
          ('code', ['brcmfmac_connect(ssid, psk):', '  DOWN/UP · event_msgs · SET_WSEC=AES · wpa_auth', '  PBKDF2(psk, ssid) → PMK'])]),
        ('SET_SSID（ch0）：固件开始关联；主机轮询 GET_BSSID（≤40 次）',
         [('dat', 'ch0 SET_SSID', 'r'), ('mv', 'b:f2', 'b:cr4', 'SET_SSID', O_)]),
        ('固件自己完成 802.11 auth / assoc（FullMAC）',
         [('mv', 'b:cr4', 'b:d11', 'auth/assoc', O_), ('mv', 'b:d11', 'b:ap', 'auth/assoc', O_)]),
        ('AP 接受关联 → 固件发事件（ch1 LINK / SET_SSID），拉 DAT1',
         [('mv', 'b:ap', 'b:d11', 'assoc resp', GREY_S), ('mv', 'b:d11', 'b:cr4', '', GREY_S),
          ('cv', 'intstatus', '0x00000040'), ('dat1', True)]),
        ('NAPI 读到事件（消息 8、9）',
         [('dat', 'ch1 LINK 事件', 'l'), ('dat1', False), ('cv', 'intstatus', '0x00000000'), ('sw', 'wq')]),
        ('EAPOL M1 从 AP 来，固件当数据帧放进 F2 FIFO（ch2）',
         [('mv', 'b:ap', 'b:d11', 'EAPOL M1', GREY_S), ('mv', 'b:d11', 'b:f2', 'M1', O_), ('dat1', True)]),
        ('NAPI 读 ch2 M1 → 交给主机 supplicant：算 PTK，回 M2',
         [('dat', 'ch2 M1', 'l'), ('dat1', False), ('mv', 'wq', 'wifi', 'M1', G_),
          ('code', ['[NAPI] brcmf_wpa_rx_locked(M1)', '  PTK = PRF(PMK, ANonce, SNonce, MACs)', '  brcmf_wpa_send_m2_locked()'])]),
        ('M2 走 ch2 发出（消息 10）',
         [('dat', 'ch2 M2', 'r'), ('mv', 'b:f2', 'b:d11', 'M2', O_), ('mv', 'b:d11', 'b:ap', 'M2', O_)]),
        ('M3 来（带 GTK，MIC 校验，AES unwrap）',
         [('mv', 'b:ap', 'b:d11', 'M3', GREY_S), ('dat', 'ch2 M3', 'l')]),
        ('wsec_key 把 PTK / GTK 装进固件（ch0），发 M4',
         [('dat', 'ch0 wsec_key', 'r'), ('dat', 'ch2 M4', 'r'), ('mv', 'b:d11', 'b:ap', 'M4', O_),
          ('cv', 'cr4', 'RUN · PTK/GTK 已装')]),
        ('DHCP：DISCOVER/OFFER/REQUEST/ACK → 192.168.0.201；SET_PM=0 关省电',
         [('sw', 'net'), ('mv', 'net', 'mmc', 'DHCP', P_), ('dat', 'ch2 DHCP', 'r'), ('mv', 'b:d11', 'b:ap', 'DHCP', O_),
          ('mv', 'b:ap', 'b:d11', 'OFFER/ACK', GREY_S), ('dat', 'ch0 SET_PM 0', 'r')]),
    ],
    8: [
        ('AP 发来一帧（例：一个 TCP 段），D11 收下，CR4 固件把 802.11 转成以太网帧',
         [('clk', '50 MHz'), ('cv', 'cr4', 'RUN'), ('rv', 'IRPT_MASK', '0xffffffff'), ('rv', 'IRPT_EN', '0x00000100'),
          ('cv', 'hostintmask', '0x200000f0'), ('cv', '04', '0x03'),
          ('mv', 'b:ap', 'b:d11', '802.11 帧', GREY_S), ('mv', 'b:d11', 'b:cr4', 'MPDU', O_)]),
        ('固件加 SDPCM 头（ch2）放进 F2 FIFO；SDIO core 置 INTSTATUS.FRAME_IND（bit6）',
         [('mv', 'b:cr4', 'b:f2', 'SDPCM', O_), ('cv', 'fifo', '1 帧 len=80 ch=2'), ('cv', 'intstatus', '0x00000040')]),
        ('INTSTATUS & HOSTINTMASK ≠ 0 → 芯片在中断周期拉低 DAT1；CCCR INT_PENDING 的 F1 位 = 1',
         [('dat1', True), ('cv', '05', '0x02')]),
        ('Arasan：IRPT_MASK[8]=1 在检测 DAT1 → 锁存 INTERRUPT.CARD_INT（bit8）',
         [('rv', 'INTERRUPT', '0x00000100')]),
        ('IRPT_EN[8]=1 → GIC → IRQ 62 → devintr() → arasan_sdio_irq()（中断上下文）',
         [('mv', 'r:IRPT_EN', 'irq', 'IRQ 62', R_), ('sw', 'irq'),
          ('code', ['devintr(): gic_iar → 62 → arasan_sdio_irq()', '  status = rd(EMMC_INTERRUPT);   // bit8 = CARD_INT'])]),
        ('arasan_card_irq_off：关信号、关检测（SDHCI 规范，7e999b7）、写 1 清；DAT1 仍低，因为卡还没被应答',
         [('rv', 'IRPT_EN', '0x00000000'), ('rv', 'IRPT_MASK', '0xfffffeff'), ('rv', 'INTERRUPT', '0x00000000'), ('sw', 'irq'),
          ('code', ['arasan_card_irq_off():', '  IRPT_EN = 0;  IRPT_MASK &= ~CARD_INT;   // 停信号、停检测',
                    '  INTERRUPT = CARD_INT;                   // 写 1 清'])]),
        ('pending = 1 → brcmfmac_sdio_irq → napi_schedule → queue_work(brcmf0_wq)；顶半部不碰 SDIO 总线',
         [('mv', 'irq', 'wq', 'napi_schedule', Y_), ('sw', 'wq'),
          ('code', ['arasan_card_irq_pending = 1;', 'brcmfmac_sdio_irq() → napi_schedule(&bus->napi)',
                    '  🔒 napi->lock → queue_work(brcmf0_wq)   // 消息 9'])]),
    ],
    9: [
        ('brcmf0_wq：napi_workfn → brcmf_napi_poll(budget 16)，🔒 bus->lock，每条 CMD 💤 mmc-request',
         [('sw', 'wq'), ('clk', '50 MHz'), ('dat1', True), ('cv', 'intstatus', '0x00000040'), ('cv', '05', '0x02'),
          ('cv', 'fifo', '1 帧 len=80 ch=2'), ('rv', 'IRPT_EN', '0x00000000'), ('rv', 'IRPT_MASK', '0xfffffeff'),
          ('mv', 'wq', 'mmc', 'sdio_rw', B_),
          ('code', ['brcmf_napi_poll(napi, 16):   🔒 bus->lock', '  brcmf_rx_dispatch_locked()', '    brcmf_rx_frame_locked()'])]),
        ('CMD52 R F0 0x05 INT_PENDING：R5 低 8 位 = 0x02，F1 有中断（= 0 就是假中断，退出）',
         [('rv', 'ARG1', '0x00000a00'), ('rv', 'CMDTM', '0x341a0000'), ('cmd', 'CMD52 R 0x05', 'r'),
          ('rv', 'RESP0', '0x00001002'), ('cmd', 'R5 data=02', 'l')]),
        ('CMD53 R F1 4 B：SDIO core INTSTATUS（0x18002020，窗口偏移 0x2020 | 0x8000）= 0x40',
         [('rv', 'BLKSIZECNT', '0x00010004'), ('rv', 'ARG1', '0x15404004'), ('rv', 'CMDTM', '0x353a0012'),
          ('mv', 'b:sdcore', 'b:f1', 'INTSTATUS', R_), ('dat', '0x00000040', 'l'), ('rv', 'DATA', '0x00000040')]),
        ('CMD53 W 同值清除 FRAME_IND → 芯片松开 DAT1',
         [('rv', 'ARG1', '0x95404004'), ('rv', 'CMDTM', '0x353a0002'), ('dat', 'W1C 0x40', 'r'),
          ('cv', 'intstatus', '0x00000000'), ('dat1', False), ('cv', '05', '0x00')]),
        ('CMD53 R F2 64 B（字节模式，地址固定）：SDPCM 头 len=80、~len、seq、ch=2、tx_max',
         [('rv', 'BLKSIZECNT', '0x00010040'), ('rv', 'ARG1', '0x21000040'), ('rv', 'CMDTM', '0x353a0012'),
          ('dat', 'F2 R 64 B', 'l'), ('rv', 'DATA', 'len=80 ch=2')]),
        ('读余下 16 B（≥512 B 的部分走块模式，零头字节模式）；FIFO 空',
         [('rv', 'BLKSIZECNT', '0x00010010'), ('rv', 'ARG1', '0x21000010'), ('dat', 'F2 R 16 B', 'l'), ('cv', 'fifo', '空')]),
        ('按通道分流：ch0 → bus->ctl，ch1 → 事件，ch2 → EAPOL 或 net_rxq[]',
         [('sw', 'wq'), ('code', ['switch(chan):', '  0 → bus->ctl / ctl_id    1 → 事件（LINK…）',
                                  '  2 → EAPOL 或 net_rxq[4]（去掉 BDC 头）'])]),
        ('出队 → 放掉 bus->lock → net_rx_dev(wlan0) → ip_rx → tcp_rx（协议栈可能马上回 ACK）',
         [('mv', 'wq', 'net', 'net_rx_dev', P_), ('sw', 'net'),
          ('code', ['release(&bus->lock);   // ACK → xmit 又要拿它', 'net_rx_dev(wlan0, frame, len)', '  → ip_rx → tcp_rx / udp_rx'])]),
    ],
    10: [
        ('调用者上下文（TCP 定时器 / write 系统调用 / NAPI 里回的 ACK）→ netdev_xmit_on → brcmfmac_xmit',
         [('sw', 'net'), ('clk', '50 MHz'), ('cv', 'cr4', 'RUN · PTK/GTK'), ('cv', 'fbr2', '块 512 B'),
          ('code', ['tcp_send … → net_output_path（路由 + ARP）', 'netdev_xmit_on → ops->start_xmit = brcmfmac_xmit'])]),
        ('🔒 bus->lock，BCDC 头 flags=0x20 + 以太网帧；SDPCM 头 ch2、seq = tx_seq++',
         [('mv', 'net', 'mmc', 'brcmfmac_xmit', P_),
          ('code', ['acquire(&bus->lock);', 'bcdc->flags = 2<<4; memmove(bcdc+1, frame, len);', 'brcmf_sdpcm_header(tx, len, DATA_CHANNEL);'])]),
        ('发送信用：window = (uint8)(tx_max − tx_seq) = 0x32 − 0x2d = 5 > 0 → 可以发',
         [('code', ['window = (uint8)(tx_max - tx_seq);   // 5', 'window == 0 || window >= 0x80 → 先读上行帧拿新 tx_max',
                    '  ≤200 × 100 µs 还没有就丢包，靠 TCP 重传'])]),
        ('1500 B 段：先一条块模式 CMD53 W F2，2 块 × 512 B',
         [('rv', 'BLKSIZECNT', '0x00020200'), ('rv', 'ARG1', '0xa9000002'), ('rv', 'CMDTM', '0x353a0022'),
          ('dat', 'F2 W 2×512 B', 'r'), ('rv', 'DATA', 'PIO ×256'), ('hl', 'b:f2')]),
        ('再一条字节模式 CMD53 W F2 写零头 476 B',
         [('rv', 'BLKSIZECNT', '0x000101dc'), ('rv', 'ARG1', '0xa10001dc'), ('rv', 'CMDTM', '0x353a0002'),
          ('dat', 'F2 W 476 B', 'r')]),
        ('固件从 F2 取帧，加 802.11 头、AES 加密，从 D11 发到空口',
         [('mv', 'b:f2', 'b:cr4', '以太网帧', O_), ('mv', 'b:cr4', 'b:d11', '802.11+AES', O_), ('mv', 'b:d11', 'b:ap', 'MPDU', O_)]),
        ('之后每个上行帧头 byte 9 带回新的 tx_max（发送信用）',
         [('dat', 'hdr[9] tx_max=0x33', 'l'), ('code', ['brcmf_rx_frame_locked(): tx_max = hdr[9];', '  （超前 > 0x40 就夹紧为 tx_seq + 2）'])]),
    ],
    11: [
        ('poll 继续：CMD52 R 0x05 = 0，读 F2 得 len = 0 → FIFO 空，drained',
         [('sw', 'wq'), ('clk', '50 MHz'), ('rv', 'IRPT_EN', '0x00000000'), ('rv', 'IRPT_MASK', '0xfffffeff'),
          ('rv', 'ARG1', '0x00000a00'), ('cmd', 'CMD52 R 0x05', 'r'), ('rv', 'RESP0', '0x00001000'),
          ('cmd', 'R5 data=00', 'l'), ('cv', '05', '0x00'), ('cv', 'fifo', '空')]),
        ('frames < 16 且收空 → napi_complete_done；missed=1 则再排一次，不开中断',
         [('code', ['if(drained && napi_complete_done(napi, work_done))', '  // missed → queue_work 再来一轮'])]),
        ('arasan_card_irq_on：先清状态（检测还关着），再开 IRPT_MASK，最后开 IRPT_EN → 回到中断模式',
         [('mv', 'wq', 'r:IRPT_EN', 'irq_complete', G_), ('rv', 'INTERRUPT', '0x00000000'),
          ('rv', 'IRPT_MASK', '0xffffffff'), ('rv', 'IRPT_EN', '0x00000100'),
          ('code', ['arasan_card_irq_on():', '  INTERRUPT = CARD_INT;   // 检测关着时清，旧状态不残留',
                    '  IRPT_MASK |= CARD_INT;  IRPT_EN = CARD_INT;'])]),
        ('16 帧用完（budget）：scheduled 保持 1，queue_work 再排一轮，不开 CARD_INT',
         [('sw', 'wq'), ('code', ['napi_workfn: done >= weight(16)', '  → budget_exhausted++; queue_work(wq, &napi->work)'])]),
        ('假中断：INT_PENDING = 0 且一帧没读到；连续 8 次才 irq_work 隔 1 tick（10 ms）再开',
         [('sw', 'irq'), ('code', ['spurious = work_done == 0 && rx_spurious;', 'if(++spurious_run >= 8) queue_delayed_work(irq_work, 1);',
                                   'else arasan_sdio_irq_complete();'])]),
        ('拆除：ready=0 → sdio_release_irq（CCCR INT_ENABLE 清）→ unregister_netdev → brcmf_free_bus',
         [('sw', 'boot'), ('rv', 'IRPT_EN', '0x00000000'), ('rv', 'IRPT_MASK', '0x00000000'),
          ('rv', 'ARG1', '0x80000800'), ('cmd', 'CMD52 W 0x04=00', 'r'), ('cv', '04', '0x00'),
          ('code', ['brcmf_remove(F1): ready = 0; sdio_release_irq(F1);', '  unregister_netdev(wlan0); brcmf_free_bus();'])]),
    ],
}
