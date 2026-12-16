#!/usr/bin/env python3
"""Step-by-step interactive panels: DWC2 registers while the USB keyboard is enumerated.

Same idea as tools/sdio_wifi_diagrams/step_anim.py (重来 / 上一步 / 下一步 / 自动):
  left    software: sh, usbkbd_wq, system_wq / dwc2_periodic_wq, IRQ 9, usb.c, boot context, DDR buffers
  middle  BCM2837 DWC2 registers (0x3f980000) with the value written / read in this beat,
          the high-speed D+/D- pair to the hub, and a code box
  right   LAN7515 hub (addr 1): port-3 status / change, TT buffer; low-speed pair; keyboard
          2a7a:8a47: device state, address, EP0 mps, configuration, protocol, idle, descriptors

Every control request in doc/readme/rpi3/logs/pi3bplus-usbkbd-bytes-trace2.log gets a beat that
explains its SETUP bytes and the reply.  Output: an SVG with embedded JavaScript (open it in a
browser) and an HTML page that inlines it.

    python3 tools/rpi3_usbkbd_reg_steps.py
"""
import json
import sys
from html import escape

PANEL_W, PANEL_H = 1250, 580
PKT_H = 134                     # extra height for the packet strip
MONO = 'Menlo, DejaVu Sans Mono, monospace'
BLUE, BLUE_S = '#ddf4ff', '#0969da'
YEL, YEL_S = '#fff8c5', '#9a6700'
GREY, GREY_S = '#f6f8fa', '#57606a'
GREEN, GREEN_S = '#dafbe1', '#1a7f37'
PURP, PURP_S = '#fbefff', '#8250df'
ORANGE, ORANGE_S = '#fff1e5', '#bc4c00'
RED, RED_L = '#cf222e', '#ffebe9'

SW = [('sh', 'sh（进程）', 'consoleread · sleep', YEL, YEL_S),
      ('ukwq', 'usbkbd_wq', 'usbkbd_rx_work', BLUE, BLUE_S),
      ('kw', 'system_wq / periodic_wq', 'urb_work · retry_work', BLUE, BLUE_S),
      ('irq', 'IRQ 9 顶半部', 'dwc2_irq · split 快路径', RED_L, RED),
      ('usb', 'usb.c 总线核心', 'match · probe', PURP, PURP_S),
      ('boot', '启动上下文', 'dwc2_init · control()', BLUE, BLUE_S)]
REGS = [('008', 'GAHBCFG'), ('00c', 'GUSBCFG'), ('010', 'GRSTCTL'), ('014', 'GINTSTS'), ('018', 'GINTMSK'),
        ('414', 'HAINT'), ('418', 'HAINTMSK'), ('440', 'HPRT0')]
CREGS = [('+00', 'HCCHAR'), ('+04', 'HCSPLT'), ('+08', 'HCINT'), ('+10', 'HCTSIZ'), ('+14', 'HCDMA')]
HUB = [('hstate', 'Hub 设备状态 / 地址'), ('portst', '口 3 wPortStatus'), ('portch', '口 3 wPortChange'), ('tt', 'TT 缓冲')]
KBD = [('state', '设备状态'), ('addr', '地址'), ('mps0', 'EP0 最大包'), ('cfg', '当前配置'),
       ('proto', 'HID 协议'), ('idle', 'Idle'), ('desc', '已读描述符'), ('ep1', 'EP1 IN 报告')]

# Everything in the panel that names the keyboard set-up.  Another device (the mouse-receiver hotplug
# panels in usbmouse_hotplug_anim.py) passes a copy with its own labels as Panel(dev=...).
KBD_DEV = dict(
    sw=SW, hub_rows=HUB, hub_dy=26, hub_h=22,
    hub_title='LAN7515 内的 Hub 424:2514（地址 1，高速）',
    hub_notes=['Status b0 连接 b1 使能 b4 复位中 b8 供电 b9 低速', 'Change b0 C_CONNECTION b4 C_RESET（CLEAR_FEATURE 清）'],
    wire_notes=['键盘是低速设备：DWC2 不直接跟它说话，', '先把事务交给 Hub 的 TT（SSPLIT），',
                'TT 在 1.5 Mb/s 线上自己去问键盘，', '主机过 2 个微帧再用 CSPLIT 取结果'],
    pair_label='低速 D+/D− 1.5 Mb/s（Hub 口 3 ↔ 键盘）',
    dev_title='键盘 2a7a:8a47（USB 1.1 低速，芯片内部状态）', dev_rows=KBD,
    report_label='report[8] @0x003de080')


def e(s):
    return escape(str(s), quote=True)


class Panel:
    def __init__(self, pid, x0, y0, title, sub, pkt=False, dev=None):
        self.id, self.x0, self.y0 = pid, x0, y0
        self.dev = dev or KBD_DEV
        self.title, self.sub = title, sub
        self.pkt = pkt                                  # False, True (PKT_H) or the strip height
        self.pkh = (PKT_H if pkt is True else pkt) if pkt else 0
        self.h = PANEL_H + self.pkh
        self.o, self.boxes, self.init = [], {}, {}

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

    def build(self):
        self.r(0, 0, PANEL_W, self.h, '#fbfcfd', '#d0d7de', 1, 6)
        self.t(10, 23, self.title, 14, BLUE_S, True)
        bx = PANEL_W - 4 * 86 - 70
        for i, (lab, act) in enumerate([('⟲ 重来', 'reset'), ('◀ 上一步', 'prev'), ('下一步 ▶', 'next'), ('自动 ▷', 'auto')]):
            self.button(bx + i * 86, lab, act, 80)
        self.t(PANEL_W - 6, 23, '', 12.5, '#1f2328', True, 'end', True, id=f'{self.id}-ctr')
        L = self.dev
        # software column
        for i, (k, name, sub, fill, st) in enumerate(L['sw']):
            y = 40 + i * 52
            self.r(8, y, 232, 44, fill, st, 1.5, 6, '5 3' if k == 'boot' else None, key=k)
            self.t(124, y + 18, name, 13, '#1f2328', True, 'middle')
            self.t(124, y + 35, sub, 10.5, GREY_S, False, 'middle', True)
        self.r(8, 360, 232, 96, ORANGE, ORANGE_S, 1.4, 6, key='ddr')
        self.t(124, 377, '内存 DDR（DMA 缓冲）', 12, ORANGE_S, True, 'middle')
        self.t(16, 397, 'ctrl_buf', 10.5, GREY_S, mono=True)
        self.slot('c:ctrlbuf', 232, 413, '—', 10.5, 'end', ORANGE_S)
        self.t(16, 431, L['report_label'], 10.5, GREY_S, mono=True)
        self.slot('c:report', 232, 447, '—', 10.5, 'end', ORANGE_S)
        # DWC2 registers
        nreg = len(REGS) + len(CREGS)
        self.r(252, 36, 272, 26 + nreg * 22 + 28, '#fff', BLUE_S, 1.8, 6, key='dwc2')
        self.t(388, 54, 'BCM2837 DWC2 0x3f980000（片内）', 12.5, BLUE_S, True, 'middle')
        y = 62
        for off, name in REGS:
            self.r(258, y, 260, 20, BLUE if name not in ('GINTSTS', 'HAINT') else '#fff5f5', '#b6d4f2', 0.8, 3,
                   key='r:' + name)
            self.t(264, y + 14.5, '0x' + off, 10, GREY_S, mono=True)
            self.t(300, y + 14.5, name, 11, '#1f2328', True, mono=True)
            self.slot('r:' + name, 512, y + 14.5, '—', 11)
            y += 22
        self.t(264, y + 16, '通道', 11, PURP_S, True)
        self.slot('ch', 330, y + 16, 'ch0', 12, 'start', PURP_S)
        self.t(512, y + 16, '0x500 + 0x20·n', 10, GREY_S, anchor='end', mono=True)
        y += 24
        for off, name in CREGS:
            self.r(258, y, 260, 20, '#f3eefc' if name != 'HCINT' else '#fff5f5', '#d8c8f4', 0.8, 3, key='r:' + name)
            self.t(264, y + 14.5, off, 10, GREY_S, mono=True)
            self.t(300, y + 14.5, name + 'n', 11, '#1f2328', True, mono=True)
            self.slot('r:' + name, 512, y + 14.5, '—', 11)
            y += 22
        # code box
        self.r(252, 432, 548, 84, '#fff', '#d0d7de', 1, 5, key='code')
        self.t(260, 446, '代码 / 字节', 10.5, '#8c959f', True)
        self.o.append(f'<g id="{self.id}-code"></g>')
        # high-speed pair
        self.wx0, self.wx1 = 534, 800
        self.wy = [120, 140]
        for i, n in enumerate(['D+', 'D−']):
            yy = self.wy[i]
            self.o.append(f'<path d="M{self.X(self.wx0)},{self.Y(yy)} H{self.X(self.wx1)}" stroke="#4a90d9" stroke-width="3"/>')
            self.t(self.wx0 + 4, yy - 5, n, 11.5, '#1f2328', True, mono=True)
        self.t(667, 92, '高速差分对 480 Mb/s（DWC2 ↔ Hub）', 11.5, BLUE_S, True, 'middle')
        self.t(667, 176, '主机 → 设备：令牌 + 数据（蓝 / 紫）', 11, GREY_S, False, 'middle')
        self.t(667, 192, '设备 → 主机：数据 / 握手（绿）', 11, GREY_S, False, 'middle')
        for i, ln in enumerate(L['wire_notes']):
            self.t(667, 222 + 16 * i, ln, 11, GREY_S, False, 'middle')
        self.t(667, 300, 'HCINT：b0 完成 b1 停 b4 NAK', 10.5, RED, False, 'middle', True)
        self.t(667, 316, 'b5 ACK b6 NYET b7 XACTERR', 10.5, RED, False, 'middle', True)
        self.t(667, 336, 'HCTSIZ PID：0 DATA0 2 DATA1 3 SETUP', 10.5, PURP_S, False, 'middle', True)
        self.t(667, 356, 'HCSPLT：b31 使能 b16 CSPLIT', 10.5, PURP_S, False, 'middle', True)
        self.t(667, 372, 'b13:7 Hub 地址 b6:0 口号', 10.5, PURP_S, False, 'middle', True)
        # hub
        hx = 810
        self.r(hx, 36, 432, 196, '#fff', PURP_S, 2.0, 8, key='b:hub')
        self.t(hx + 216, 56, L['hub_title'], 13, '#1f2328', True, 'middle')
        for i, (k, n) in enumerate(L['hub_rows']):
            yy = 68 + i * L['hub_dy']
            self.r(hx + 10, yy, 412, L['hub_h'], PURP if k != 'tt' else ORANGE, '#d8c8f4', 0.8, 3, key='c:' + k)
            self.t(hx + 18, yy + L['hub_h'] - 6.5, n, 11.5, '#1f2328', True)
            self.slot('c:' + k, hx + 414, yy + L['hub_h'] - 6.5, '—', 11, 'end', PURP_S)
        for i, ln in enumerate(L['hub_notes']):
            self.t(hx + 18, 188 + 16 * i + (len(L['hub_rows']) - 4) * 8, ln, 10.5, GREY_S, mono=True)
        self.boxes['b:tt'] = self.boxes['c:tt']
        # low speed pair
        self.o.append(f'<path d="M{self.X(hx + 200)},{self.Y(232)} V{self.Y(246)}" stroke="#d07a1c" stroke-width="3"/>')
        self.o.append(f'<path d="M{self.X(hx + 214)},{self.Y(232)} V{self.Y(246)}" stroke="#d07a1c" stroke-width="3"/>')
        self.t(hx + 226, 243, L['pair_label'], 10.5, ORANGE_S, True)
        # keyboard
        self.r(hx, 246, 432, 270, '#fff', GREEN_S, 2.0, 8, key='b:kbd')
        self.t(hx + 216, 266, L['dev_title'], 13, '#1f2328', True, 'middle')
        for i, (k, n) in enumerate(L['dev_rows']):
            yy = 276 + i * 29
            self.r(hx + 10, yy, 412, 25, GREEN, '#b7dfc0', 0.8, 3, key='c:' + k)
            self.t(hx + 18, yy + 17, n, 11.5, '#1f2328', True)
            self.slot('c:' + k, hx + 414, yy + 17, '—', 11, 'end', GREEN_S)
        # packets on the wire
        if self.pkt:
            self.r(8, 524, PANEL_W - 16, self.pkh + 2, '#fff', '#d0d7de', 1, 5, key='pkt')
            self.t(16, 540, '线上的包（从左到右按时间；字段宽度不按比例，括号里是位数；每个包下面是 D+（蓝）/ D−（棕）的 J/K 线态，NRZI + 位填充，竖虚线是字段边界）', 11, '#8c959f', True)
            self.o.append(f'<g id="{self.id}-pk"></g>')
        cy = self.h - PANEL_H
        # caption
        self.o.append(f'<text id="{self.id}-cap" x="{self.X(625)}" y="{self.Y(546 + cy)}" font-size="13.5" fill="#1f2328" '
                      f'text-anchor="middle">在浏览器里打开，点「下一步」逐步播放（需要 JavaScript）</text>')
        self.o.append(f'<text id="{self.id}-cap2" x="{self.X(625)}" y="{self.Y(568 + cy)}" font-size="12.5" fill="{GREY_S}" '
                      f'text-anchor="middle"></text>')
        self.o.append(f'<g id="{self.id}-fx"></g>')

    def spec(self, beats):
        anchors = {k: [b[0] + b[2] / 2, b[1] + b[3] / 2] for k, b in self.boxes.items()}
        return dict(beats=[dict(cap=c, cap2=c2, acts=a) for c, c2, a in beats], boxes=self.boxes, anchors=anchors,
                    init=self.init, wx0=self.X(self.wx0 + 30), wx1=self.X(self.wx1 - 6), wy=self.Y(130),
                    codex=self.X(262), codey=self.Y(464), pkx=self.X(16), pky=self.Y(552), pkw=PANEL_W - 32)


JS = r"""
(function(){
var NS='http://www.w3.org/2000/svg', P=window.USBKBD_PANELS;
function $(id){return document.getElementById(id);}
function mk(tag,a,par){var n=document.createElementNS(NS,tag);for(var k in a)n.setAttribute(k,a[k]);if(par)par.appendChild(n);return n;}
function state(p,i){
  var s={v:{},code:[],chg:{},pk:null};
  for(var k in p.init)s.v[k]=p.init[k];
  for(var j=0;j<=i;j++)p.beats[j].acts.forEach(function(a){
    if(a[0]=='rv'){s.v['r:'+a[1]]=a[2];if(j==i)s.chg['r:'+a[1]]=1;}
    else if(a[0]=='cv'){s.v['c:'+a[1]]=a[2];if(j==i)s.chg['c:'+a[1]]=1;}
    else if(a[0]=='ch'){s.v['ch']=a[1];if(j==i)s.chg['ch']=1;}
    else if(a[0]=='code')s.code=a[1];
    else if(a[0]=='pk'){s.pk=(j==i)?a[1]:s.pk;}
  });
  if(s.pk===null)s.pk=[];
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
function tw(t,sz,mono){var w=0;for(var c of t)w+=c.charCodeAt(0)>0x2e80?sz:sz*(mono?0.62:0.56);return w;}
var PKC={tok:['#ddf4ff','#0969da'],spl:['#fbefff','#8250df'],dat:['#fff1e5','#bc4c00'],hs:['#dafbe1','#1a7f37'],
  bad:['#ffebe9','#cf222e'],sof:['#f6f8fa','#57606a']};
function drawpk(g,p,pks){
  var x=p.pkx,y=p.pky,x1=p.pkx+p.pkw,rowh=pks.some(function(k){return k.w||k.wf;})?106:56;
  pks.forEach(function(k,n){
    if(k.sep!==undefined){
      if(x>p.pkx){x=p.pkx;y+=rowh;}
      var sw=tw(k.sep,10.5,false)+14, sg=mk('g',{},g);sg.style.opacity=0;
      sg.animate([{opacity:0},{opacity:1}],{duration:350,delay:n*280,fill:'forwards'});
      mk('rect',{x:x,y:y+13,width:sw,height:34,rx:4,fill:'#57606a'},sg);
      var st=mk('text',{x:x+sw/2,y:y+34,'font-size':10.5,fill:'#fff','font-weight':'bold','text-anchor':'middle'},sg);st.textContent=k.sep;
      x+=sw+10;return;}
    var col=PKC[k.c]||PKC.tok, ws=k.f.map(function(f){return Math.max(tw(f[0]+'('+f[1]+')',9.5,false),tw(String(f[2]),11,true))+10;});
    var tot=ws.reduce(function(a,b){return a+b;},0), lw=tw(k.t,10.5,false);
    if(x+Math.max(tot,lw)>x1&&x>p.pkx){x=p.pkx;y+=rowh;}
    var gg=mk('g',{},g);gg.style.opacity=0;gg.animate([{opacity:0},{opacity:1}],{duration:350,delay:n*280,fill:'forwards'});
    var t=mk('text',{x:x,y:y+8,'font-size':10.5,fill:col[1],'font-weight':'bold'},gg);t.textContent=k.t;
    var xx=x;
    k.f.forEach(function(f,i){
      mk('rect',{x:xx,y:y+13,width:ws[i],height:34,fill:col[0],stroke:col[1],'stroke-width':0.8},gg);
      var a=mk('text',{x:xx+ws[i]/2,y:y+25,'font-size':9.5,fill:'#57606a','text-anchor':'middle'},gg);a.textContent=f[0]+'('+f[1]+')';
      var v=mk('text',{x:xx+ws[i]/2,y:y+41,'font-size':11,fill:'#1f2328','font-weight':'bold','text-anchor':'middle','font-family':'Menlo, DejaVu Sans Mono, monospace'},gg);v.textContent=f[2];
      xx+=ws[i];});
    if(k.w||k.wf)wave(gg,x,y+52,tot,k,ws);
    x=Math.max(xx,x+lw)+14;
  });
}
// D+ / D- line states under a packet: J/K/0(SE0) per bit time, scaled to the packet's width.
// Low speed: J = D- high, K = D+ high.  Full speed (k.fs): J = D+ high, K = D- high, same SYNC/EOP
// framing as low speed.  High speed: J = D+ high, K = D- high (400 mV).
function wave(g,x,y,w,k,ws){
  // segments [x, width, state]: a packet spreads its bits over its width; line-state strips (k.wf)
  // put each field's states inside that field's box.  Lower-case j/k = chirp, drawn at half height.
  var hs=k.hs, jp=hs||k.fs, segs=[], marks=[], n=0;
  if(k.wf){var xx=x;k.wf.forEach(function(st,i){var bw=ws[i]/st.length;
      for(var j=0;j<st.length;j++)segs.push([xx+j*bw,bw,st[j]]);xx+=ws[i];if(i<k.wf.length-1)marks.push(xx);});}
  else{n=k.w.length;var bw=w/n;for(var i=0;i<n;i++)segs.push([x+i*bw,bw,k.w[i]]);
      (k.wm||[]).forEach(function(m){marks.push(x+m*bw);});}
  mk('rect',{x:x,y:y-2,width:w,height:31,fill:hs?'#f6f8fa':'#fffdf5',stroke:'none'},g);
  [[y,y+11,'#0969da'],[y+16,y+27,'#bc4c00']].forEach(function(r,ri){
    var d='', prev=null, thin=null;
    segs.forEach(function(sg,i){
      var c=sg[2], C=c.toUpperCase(), on=c!='0'&&(ri==0?C==(jp?'J':'K'):C==(jp?'K':'J'));
      var yy=on?(c==C?r[0]:(r[0]+r[1])/2):r[1];
      d+=(i==0?'M'+sg[0].toFixed(1)+','+yy:(prev!==yy?' L'+sg[0].toFixed(1)+','+yy:''))+' L'+(sg[0]+sg[1]).toFixed(1)+','+yy;
      prev=yy;});
    mk('path',{d:d,fill:'none',stroke:r[2],'stroke-width':1.3},g);});
  marks.forEach(function(mx){mk('path',{d:'M'+mx.toFixed(1)+','+(y-3)+' V'+(y+29),stroke:'#8c959f','stroke-width':0.6,'stroke-dasharray':'2 2'},g);});
  var lab=mk('text',{x:k.wl?x:x+w,y:y+38,'font-size':8.5,fill:'#8c959f','text-anchor':k.wl?'start':'end'},g);
  lab.textContent=k.wl||((hs?'高速：J = D+ 高，空闲 SE0，':k.fs?'全速：J = D+ 高，空闲 J，':'低速：J = D− 高，空闲 J，')+n+' 个位时间'+(hs?'（2.08 ns/位）':k.fs?'（83.3 ns/位）':'（667 ns/位）'));
}
function fit(n,w){n.removeAttribute('textLength');n.removeAttribute('lengthAdjust');
  if(n.getComputedTextLength()>w){n.setAttribute('textLength',w);n.setAttribute('lengthAdjust','spacingAndGlyphs');}}
function show(id,i){
  var p=P[id];i=Math.max(0,Math.min(p.beats.length-1,i));p.i=i;
  var s=state(p,i), b=p.beats[i];
  for(var k in s.v){var n=$(id+'-v-'+k);if(n){n.textContent=s.v[k];n.setAttribute('fill',s.chg[k]?'#cf222e':n.getAttribute('data-c'));}}
  var cg=$(id+'-code');while(cg.firstChild)cg.removeChild(cg.firstChild);
  s.code.forEach(function(l,k){var t=mk('text',{x:p.codex,y:p.codey+k*15.5,'font-size':11.5,fill:'#cf222e','font-family':'Menlo, DejaVu Sans Mono, monospace'},cg);t.textContent=l;t.setAttribute('xml:space','preserve');fit(t,530);});
  var pg=$(id+'-pk');if(pg){while(pg.firstChild)pg.removeChild(pg.firstChild);drawpk(pg,p,s.pk);}
  var cap=$(id+'-cap');cap.textContent=b.cap;fit(cap,1230);
  var cap2=$(id+'-cap2');cap2.textContent=b.cap2||'';fit(cap2,1230);
  $(id+'-ctr').textContent=(i+1)+' / '+p.beats.length;
  var fx=$(id+'-fx');while(fx.firstChild)fx.removeChild(fx.firstChild);
  var delay=0;
  for(var k in s.chg)if(p.boxes[k])hl(fx,p.boxes[k],'#cf222e');
  b.acts.forEach(function(a){
    if(a[0]=='sw'||a[0]=='hl'){var bb=p.boxes[a[1]];if(bb)hl(fx,bb,a[1].indexOf('b:')==0?'#1a7f37':'#0969da');}
    else if(a[0]=='hs'){var L=[p.wx0,p.wy],R=[p.wx1,p.wy];
      packet(fx,a[2]=='r'?L:R,a[2]=='r'?R:L,a[1],a[3]||(a[2]=='r'?'#0969da':'#1a7f37'),delay);delay+=950;}
    else if(a[0]=='mv'){packet(fx,p.anchors[a[1]],p.anchors[a[2]],a[3],a[4],delay);delay+=950;}
  });
  p.dur=delay+3200;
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
for(var id in P){
  for(var k in P[id].init){var n=$(id+'-v-'+k);if(n)n.setAttribute('data-c',n.getAttribute('fill'));}
  show(id,0);}
})();
"""

B_, G_, P_, R_, O_ = BLUE_S, GREEN_S, PURP_S, RED, ORANGE_S

# --------------------------------------------------------------------- beats
# (caption, second line, actions)
PANELS = [
    ('p0', '① dwc2_init：给控制器上电、切主机模式、复位根口', [
        ('mailbox SET_POWER_STATE(USB HCD)：VideoCore 先给 USB 控制器上电；读 GSNPSID = 4f54280a（Synopsys OTG 2.80a 核）',
         '日志：kbd1: dwc2_init: mailbox SET_POWER_STATE(USB HCD) done, GSNPSID=4f54280a',
         [('sw', 'boot'), ('hl', 'dwc2'), ('code', ['dwc2_init():', '  mbox_set_power(USB_HCD, on);', '  rd(GSNPSID) == 0x4f54280a'])]),
        ('GRSTCTL.CSFTRST（bit0）= 1：核心软复位；硬件做完自己清 0，再等 AHBIDLE（bit31）= 1',
         '复位只清控制器内部状态，D+/D− 上还没有任何动作',
         [('rv', 'GRSTCTL', '0x00000001'), ('code', ['wr(GRSTCTL, CSFTRST);', 'while(rd(GRSTCTL) & CSFTRST) ;', 'while(!(rd(GRSTCTL) & AHBIDLE)) ;'])]),
        ('GUSBCFG.FORCEHOST（bit29）= 1：OTG 核强制当主机；GINTSTS.CURMOD（bit0）读回 1 = 已在 host 模式',
         '日志：GUSBCFG.FORCEHOST -> GINTSTS.CURMOD=host',
         [('rv', 'GRSTCTL', '0x80000000'), ('rv', 'GUSBCFG', 'b29=1'), ('rv', 'GINTSTS', 'CURMOD=1')]),
        ('GAHBCFG = DMA_EN（b5）| GLBL_INTR_EN（b0）= 0x21：通道用 DMA 搬数据，总中断打开；GINTMSK 只开 HCHINT（b25）',
         '从此“某个通道停了”才会拉 IRQ 9；端口变化等别的中断都不开',
         [('rv', 'GAHBCFG', '0x00000021'), ('rv', 'GINTMSK', '0x02000000'),
          ('code', ['wr(GAHBCFG, GAHBCFG_DMA_EN | GAHBCFG_GLBL_INTR_EN);', 'wr(GINTMSK, GINTSTS_HCHINT);   // IRQ 9'])]),
        ('HPRT0.PWR（b12）= 1：根口开 VBUS；CONNSTS（b0）= 1、CONNDET（b1）= 1：线上看到了设备（板载 Hub）',
         'HPRT0 的 b1/b3/b5 是“写 1 清”位，改其他位时要先屏蔽掉它们（HPRT_W1C）',
         [('rv', 'HPRT0', '0x00001003'), ('hl', 'b:hub')]),
        ('HPRT0.RST（b8）= 1 保持 50 ms：PHY 在 D+/D− 上打 SE0 复位；高速设备在复位中回 Chirp K，主机回 K-J 序列',
         '这就是 usb-chirp-timing.svg 里那段波形',
         [('rv', 'HPRT0', '0x00001103'), ('hs', 'SE0 复位 50 ms', 'r', '#57606a'), ('hs', 'Chirp K', 'l'), ('hs', 'K-J-K-J', 'r', '#57606a')]),
        ('清 RST → ENA（b2）、ENCHNG（b3）= 1，SPD（b18:17）= 0 = 高速：日志 host hprt=100f；之后每 125 µs 发一个 SOF',
         '日志：dwc2: host hprt=100f · root port HPRT0: PWR -> CONNSTS -> RST 50ms -> ENA, speed=high',
         [('rv', 'HPRT0', '0x0000100f'), ('hs', 'SOF 每 125 µs', 'r', '#57606a')]),
        ('根设备是 LAN7515 里的 Hub 424:2514（高速）：GET_DESCRIPTOR → SET_ADDRESS 1 → 配置 → Hub 描述符 4 口 → PORT_POWER ×4',
         '访问高速 Hub 不需要 split：HCSPLT0 = 0；全部走 ch0，CPU 忙等 HCINT0（不用中断）',
         [('ch', 'ch0'), ('rv', 'HCSPLT', '0x00000000'), ('rv', 'HCCHAR', '0x00408040'), ('rv', 'HCTSIZ', '0x60080008'),
          ('hs', 'SETUP 80 06 …', 'r'), ('hs', 'DATA1 12 01 …', 'l'), ('hs', 'SET_ADDRESS 1', 'r'),
          ('code', ['SETUP 23 03 08 00 0n 00 00 00   // SET_FEATURE(PORT_POWER, n)',
                    'Hub 描述符 09 29 04 …  → 4 个下游口', 'dwc2: hub interrupt-IN ep=1 mps=1 interval=12 ports=4'])]),
    ]),
    ('p1', '② Hub 口 3：发现低速键盘并复位（ch0 → Hub 地址 1，不 split）', [
        ('GET_STATUS(口 3)：SETUP a3 00 00 00 03 00 04 00 = 设备→主机 · 类请求 · 发给“其他（口）”，bRequest 0，wIndex 3，要 4 字节',
         'bmRequestType a3：b7=1 读、b6:5=01 类请求、b4:0=00011 收件者是口',
         [('sw', 'boot'), ('ch', 'ch0'), ('rv', 'HCCHAR', '0x00400040'), ('rv', 'HCSPLT', '0x00000000'),
          ('rv', 'HCTSIZ', '0x60080008'), ('rv', 'HCDMA', 'ctrl_buf'), ('cv', 'ctrlbuf', 'a3 00 00 00 03 00 04 00'),
          ('hs', 'SETUP a3 00 00 00 03 00 04 00', 'r'), ('hs', 'ACK', 'l'),
          ('code', ['control(1, 0xa3, GET_STATUS, 0, 3, ctrl_buf, 4);',
                    'HCTSIZ0 = PID SETUP(3)<<29 | 1 包<<19 | 8 B', 'HCCHAR0 = 地址 1 · ep0 · 控制 · mps 64 · CHENA'])]),
        ('回 01 03 01 00：wPortStatus = 0x0301 = 连接（b0）+ 供电（b8）+ 低速（b9）；wPortChange = 0x0001 = C_CONNECTION',
         '日志：dwc2: hub port 3 status=301 change=1 → hub external port 3 connected',
         [('rv', 'HCCHAR', '0x00408040'), ('rv', 'HCTSIZ', '0x40080004'), ('hs', 'IN', 'r'), ('hs', 'DATA1 01 03 01 00', 'l'), ('rv', 'HCINT', '0x00000023'),
          ('cv', 'ctrlbuf', '01 03 01 00'), ('cv', 'portst', '0x0301 连接·供电·低速'), ('cv', 'portch', '0x0001 C_CONNECTION'),
          ('cv', 'state', 'Powered（已上电，未复位）')]),
        ('SET_FEATURE(PORT_RESET, 3)：SETUP 23 03 04 00 03 00 00 00 —— 主机→设备 · 类 · 口，bRequest 3，wValue 4 = PORT_RESET',
         'Hub 在口 3 的低速线上打 ≥10 ms SE0；键盘复位后回到“默认状态”，只认地址 0',
         [('rv', 'HCCHAR', '0x00400040'), ('rv', 'HCTSIZ', '0x60080008'), ('cv', 'ctrlbuf', '23 03 04 00 03 00 00 00'),
          ('hs', 'SETUP 23 03 04 00 03 …', 'r'), ('hs', 'ACK', 'l'), ('mv', 'b:hub', 'b:kbd', 'SE0 复位', O_),
          ('cv', 'portst', '0x0311 复位中'), ('cv', 'state', 'Default'), ('cv', 'addr', '0')]),
        ('再 GET_STATUS(口 3) → 03 03 11 00：status 0x0303 = +使能（b1）；change 0x0011 = C_CONNECTION + C_RESET（复位完成）',
         '日志：hub port 3 after-reset status=303 speed=low —— 低速 ⇒ 以后跟它的事务都要经 TT split',
         [('rv', 'HCCHAR', '0x00408040'), ('hs', 'SETUP a3 …', 'r'), ('hs', 'DATA1 03 03 11 00', 'l'),
          ('cv', 'ctrlbuf', '03 03 11 00'), ('cv', 'portst', '0x0303 连接·使能·低速'), ('cv', 'portch', '0x0011 C_CONN·C_RESET')]),
        ('CLEAR_FEATURE(C_PORT_CONNECTION) 23 01 10 00 03 … 和 CLEAR_FEATURE(C_PORT_RESET) 23 01 14 00 03 …：把变化位清掉',
         '不清的话 Hub 的状态变化端点（ch7）会一直报这个口',
         [('rv', 'HCCHAR', '0x00400040'), ('cv', 'ctrlbuf', '23 01 14 00 03 00 00 00'), ('hs', 'SETUP 23 01 10 …', 'r'),
          ('hs', 'SETUP 23 01 14 …', 'r'), ('cv', 'portch', '0x0000')]),
        ('记下路由 usb_route[0] = {hub 1, 口 3, 低速}：从现在起 HCSPLT0 = 8000c083',
         '8000c083 = SPLTENA（b31）· XACTPOS=全部（b15:14=11）· HUBADDR=1（b13:7）· PRTADDR=3（b6:0）',
         [('rv', 'HCSPLT', '0x8000c083'), ('code', ['usb_route[addr].hub = 1; .port = 3; .low_speed = 1;',
                                                     'HCSPLT = SPLTENA | XACTPOS_ALL | HUBADDR(1) | PRTADDR(3)',
                                                     '       = 0x80000000 | 0xc000 | 0x80 | 0x03'])]),
    ]),
    ('p2', '③ 键盘枚举：每个标准请求 = 一次经 TT 的 split 控制传输（SETUP / 数据 / 状态三段）', [
        ('GET_DESCRIPTOR(设备, 8)：SETUP 80 06 00 01 00 00 08 00 —— 读 · 标准 · 设备，bRequest 6，wValue 0x0100（类型 1 = 设备），要 8 B',
         '先只要 8 字节：主机还不知道键盘 EP0 的最大包长，8 是所有设备都支持的最小值',
         [('sw', 'boot'), ('ch', 'ch0'), ('rv', 'HCSPLT', '0x8000c083'), ('rv', 'HCCHAR', '0x00020040'),
          ('rv', 'HCTSIZ', '0x60080008'), ('rv', 'HCDMA', 'ctrl_buf'), ('cv', 'ctrlbuf', '80 06 00 01 00 00 08 00'),
          ('cv', 'portch', '0x0000'),
          ('code', ['HCCHAR0 = 0x00020040：地址 0 · ep0 · 控制 · LSPDDEV(b17) · OUT · mps 64（暂定）',
                    'HCTSIZ0 = 0x60080008：PID SETUP · 1 包 · 8 B', 'HCSPLT0 = 0x8000c083：SSPLIT（b16=0）'])]),
        ('SETUP 阶段 SSPLIT：DWC2 发 SSPLIT + SETUP + DATA0（8 B）给 TT；TT 收下回 ACK → HCINT0 = 0x22（ACK|CHHLTD）',
         '日志：dwc2: ch0 SSPLIT ACK addr=0 in=0 hcint=22 hcsplt=8000c083',
         [('hs', 'SSPLIT', 'r', P_), ('hs', 'SETUP + DATA0 8 B', 'r'), ('hs', 'ACK（TT 收下）', 'l'), ('rv', 'HCINT', '0x00000022'),
          ('cv', 'tt', 'SETUP 8 B 待转发')]),
        ('TT 在 1.5 Mb/s 线上把 SETUP 转给键盘，键盘 ACK；主机过 2 个微帧发 CSPLIT 取回结果 → HCINT0 = 0x21（完成|ACK）',
         'CSPLIT = 同样的 HCSPLT 再置 b16：8001c083',
         [('mv', 'b:tt', 'b:kbd', 'SETUP 8 B', O_), ('mv', 'b:kbd', 'b:tt', 'ACK', G_), ('rv', 'HCSPLT', '0x8001c083'),
          ('hs', 'CSPLIT + SETUP', 'r', P_), ('hs', 'ACK', 'l'), ('rv', 'HCINT', '0x00000021'), ('cv', 'tt', '空')]),
        ('数据阶段 IN：HCCHAR0 置 EPDIR（b15）→ 0x00028040，HCTSIZ0 = DATA1；SSPLIT IN → TT 问键盘 → CSPLIT 拿回 8 B',
         '回 12 01 10 01 00 00 00 08：bLength 18 · 类型 1 · bcdUSB 1.10 · class 0（在接口里定义）· bMaxPacketSize0 = 8',
         [('rv', 'HCSPLT', '0x8000c083'), ('rv', 'HCCHAR', '0x00028040'), ('rv', 'HCTSIZ', '0x40080008'),
          ('hs', 'SSPLIT + IN', 'r', P_), ('mv', 'b:tt', 'b:kbd', 'IN', O_), ('mv', 'b:kbd', 'b:tt', 'DATA1 8 B', G_),
          ('rv', 'HCSPLT', '0x8001c083'), ('hs', 'CSPLIT + IN', 'r', P_), ('hs', 'DATA1 12 01 10 01 …', 'l'),
          ('rv', 'HCINT', '0x00000023'), ('cv', 'ctrlbuf', '12 01 10 01 00 00 00 08'), ('cv', 'mps0', '8'),
          ('cv', 'desc', '设备描述符前 8 B')]),
        ('状态阶段：主机发 0 字节 OUT（DATA1），键盘 ACK = 请求完成；从此 HCCHAR0.MPS = 8',
         '控制传输的方向规则：状态阶段永远和数据阶段反向；没有数据阶段时状态阶段是 IN',
         [('rv', 'HCCHAR', '0x00020008'), ('rv', 'HCTSIZ', '0x40080000'), ('hs', 'SSPLIT + OUT 0 B', 'r', P_),
          ('hs', 'CSPLIT', 'r', P_), ('hs', 'ACK', 'l'), ('rv', 'HCINT', '0x00000021')]),
        ('GET_DESCRIPTOR(设备, 18)：80 06 00 01 00 00 12 00；split 时 control() 按 mps 8 一包一包发：8 + 8 + 2（DATA1/0/1）',
         '回 … 7a 2a 47 8a 01 00 00 01 00 01：idVendor 0x2a7a · idProduct 0x8a47 · bcdDevice 0x0001 · iProduct 1 · 1 个配置',
         [('rv', 'HCCHAR', '0x00028008'), ('cv', 'ctrlbuf', '80 06 00 01 00 00 12 00'),
          ('rv', 'HCTSIZ', '0x40080008'), ('hs', 'DATA1 8 B', 'l'), ('hs', 'DATA0 8 B', 'l'), ('hs', 'DATA1 2 B', 'l'),
          ('rv', 'HCTSIZ', '0x40080002'),
          ('cv', 'desc', '设备 18 B · 2a7a:8a47'), ('code', ['12 01 10 01 00 00 00 08   bLength 类型 bcdUSB class sub proto mps0',
                                                          '7a 2a 47 8a 01 00        idVendor 2a7a · idProduct 8a47 · bcdDevice 0001',
                                                          '00 01 00 01              iManufacturer 0 · iProduct 1 · iSerial 0 · 1 个配置',
                                                          '每包 HCTSIZ0：40080008 → 00080008 → 40080002'])]),
        ('SET_ADDRESS(4)：SETUP 00 05 04 00 00 00 00 00 —— 写 · 标准 · 设备，bRequest 5，wValue 4；没有数据阶段',
         '状态阶段（IN 0 字节）完成之后键盘才改用地址 4；之后 HCCHAR0.DEVADDR（b28:22）= 4',
         [('rv', 'HCCHAR', '0x00020008'), ('rv', 'HCTSIZ', '0x60080008'), ('cv', 'ctrlbuf', '00 05 04 00 00 00 00 00'),
          ('hs', 'SETUP 00 05 04 00 …', 'r'), ('hs', 'IN 0 B（状态）', 'r'), ('hs', 'DATA1 0 B', 'l'),
          ('mv', 'b:tt', 'b:kbd', 'SET_ADDRESS 4', O_), ('cv', 'state', 'Address'), ('cv', 'addr', '4'),
          ('rv', 'HCCHAR', '0x01020008')]),
        ('GET_DESCRIPTOR(配置, 9)：80 06 00 02 00 00 09 00 —— wValue 0x0200（类型 2 = 配置）。日志里的“读配置”就是它，xv6 不发 GET_CONFIGURATION(0x08)',
         '回 09 02 3b 00 02 01 00 a0 32：wTotalLength 59 · 2 个接口 · 配置值 1 · a0 = 总线供电 + 远程唤醒 · 0x32×2 = 100 mA',
         [('rv', 'HCCHAR', '0x01028008'), ('rv', 'HCTSIZ', '0x00080001'), ('cv', 'ctrlbuf', '09 02 3b 00 02 01 00 a0 32'),
          ('hs', 'SETUP 80 06 00 02 …', 'r'), ('hs', 'DATA1 09 02 3b 00 …', 'l'), ('cv', 'desc', '配置头 9 B · 总长 59')]),
        ('GET_DESCRIPTOR(配置, 59)：一次读全：配置 + 接口 0 + HID + 端点 + 接口 1 + HID + 端点（8 个 DATA 包）',
         '接口 0：class 3 / sub 1 / proto 1 = HID 启动键盘 · 端点 81 03 08 00 0a = EP1 IN 中断 mps 8 每 10 ms；接口 1 是多媒体键（EP2），xv6 不用',
         [('rv', 'HCTSIZ', '0x00080003'), ('hs', 'DATA1/0 … ×8', 'l'), ('cv', 'ctrlbuf', '… 07 05 81 03 08 00 0a …'),
          ('cv', 'desc', '配置 59 B：键盘 EP1 IN'),
          ('code', ['09 04 00 00 01 03 01 01 00   接口 0：1 个端点 class 3 sub 1 proto 1（键盘）',
                    '09 21 10 01 00 01 22 40 00   HID 1.10 · report 描述符 64 B',
                    '07 05 81 03 08 00 0a         EP 0x81 IN · 中断(3) · mps 8 · bInterval 10',
                    '8 包：7×8 B + 3 B，最后一包 HCTSIZ0 = 00080003（DATA0）'])]),
        ('SET_CONFIGURATION(1)：SETUP 00 09 01 00 00 00 00 00 —— bRequest 9，wValue 1；键盘的接口和中断端点从此生效',
         '日志：kbd3: SET_CONFIGURATION 1 on addr 4 -> configured',
         [('rv', 'HCCHAR', '0x01020008'), ('rv', 'HCTSIZ', '0x60080008'), ('cv', 'ctrlbuf', '00 09 01 00 00 00 00 00'),
          ('hs', 'SETUP 00 09 01 00 …', 'r'), ('hs', 'DATA1 0 B', 'l'), ('mv', 'b:tt', 'b:kbd', 'SET_CONFIG 1', O_),
          ('cv', 'state', 'Configured'), ('cv', 'cfg', '1')]),
        ('usb_device_register → usb_match：接口 0 的 c3s1p1 命中 usbhid-keyboard 的 id_table → usbkbd_probe()',
         '日志：kbd4: usb_match: usbH0 (2a7a:8a47 c3s1p1) ~ id_table of driver usbhid-keyboard -> match',
         [('mv', 'boot', 'usb', 'usb_device_register', B_), ('sw', 'usb'), ('mv', 'usb', 'ukwq', 'probe', P_)]),
        ('SET_PROTOCOL(0 = boot)：SETUP 21 0b 00 00 00 00 00 00 —— 写 · 类 · 接口（21），bRequest 0x0b，wValue 0，wIndex 接口 0',
         'boot 协议：报告固定 8 B [修饰键][保留][键 1…6]，不用解析 64 B 的 report 描述符',
         [('cv', 'ctrlbuf', '21 0b 00 00 00 00 00 00'), ('hs', 'SETUP 21 0b 00 00 …', 'r'), ('hs', 'DATA1 0 B', 'l'),
          ('mv', 'b:tt', 'b:kbd', 'SET_PROTOCOL', O_), ('cv', 'proto', 'boot（8 B 报告）')]),
        ('SET_IDLE(0)：SETUP 21 0a 00 00 00 00 00 00 —— bRequest 0x0a，wValue 高字节 0 = 不定时重发，只有按键状态变了才回报告',
         '所以没按键时每次 IN 都是 NAK',
         [('cv', 'ctrlbuf', '21 0a 00 00 00 00 00 00'), ('hs', 'SETUP 21 0a 00 00 …', 'r'), ('hs', 'DATA1 0 B', 'l'),
          ('mv', 'b:tt', 'b:kbd', 'SET_IDLE 0', O_), ('cv', 'idle', '0（只报变化）')]),
        ('event0 注册；usb_submit_urb → interrupt_rx[0] → 写 ch6：HCCHAR6 = 810e8808、HCDMA6 = c03de080，HAINTMSK |= bit6',
         '810e8808 = CHENA · 地址 4 · 中断型(b19:18=3) · LSPDDEV · EP1 IN · mps 8；HCTSIZ6 = 00080008 = DATA0 · 1 包 · 8 B',
         [('ch', 'ch6'), ('rv', 'HCCHAR', '0x810e8808'), ('rv', 'HCSPLT', '0x8000c083'), ('rv', 'HCTSIZ', '0x00080008'),
          ('rv', 'HCDMA', '0xc03de080'), ('rv', 'HCINT', '0x00000000'), ('rv', 'HAINTMSK', '0x00000040'),
          ('mv', 'ukwq', 'dwc2', 'usb_submit_urb', B_), ('cv', 'ep1', '轮询中（每 10 ms）'),
          ('code', ['kbd6: ch6 arm SSPLIT addr=4 ep1 IN DATA0 mps=8 HCDMA=c03de080 HCTSIZ=80008',
                    'dwc2: ch6 armed addr=4 ep=1 split=8000c083 hcchar=10e8808（CHENA 前读回）'])]),
    ]),
    ('p3', '④ 运行期：ch6 每 10 ms 轮询，按下 l 时报告一路走到 sh', [
        ('ch6 SSPLIT + IN（地址 4，EP1）：中断型 SSPLIT 线上没有握手，DWC2 发完自己置 HCINT6 = 0x22',
         'HCINT6 & HCINTMSK6 → HAINT b6 → GINTSTS.HCHINT → IRQ 9',
         [('ch', 'ch6'), ('rv', 'HCCHAR', '0x810e8808'), ('rv', 'HCSPLT', '0x8000c083'), ('rv', 'HCTSIZ', '0x00080008'),
          ('rv', 'HCDMA', '0xc03de080'), ('rv', 'HAINTMSK', '0x00000040'), ('rv', 'GAHBCFG', '0x00000021'),
          ('rv', 'GINTMSK', '0x02000000'), ('cv', 'state', 'Configured'), ('cv', 'addr', '4'), ('cv', 'proto', 'boot（8 B 报告）'),
          ('cv', 'idle', '0（只报变化）'), ('cv', 'cfg', '1'), ('cv', 'mps0', '8'),
          ('hs', 'SSPLIT + IN', 'r', P_), ('rv', 'HCINT', '0x00000022'), ('rv', 'HAINT', '0x00000040'),
          ('rv', 'GINTSTS', 'HCHINT b25'), ('mv', 'r:HAINT', 'irq', 'IRQ 9', R_)]),
        ('IRQ 9 快路径：拿 usb_lock，等 2 个微帧，HCSPLT6 改 8001c083 再置 CHENA → CSPLIT',
         '这一步在中断上下文里完成，不 printf，不交给 kworker（否则赶不上 split 时间窗）',
         [('sw', 'irq'), ('rv', 'HCSPLT', '0x8001c083'), ('mv', 'irq', 'dwc2', 'CSPLIT', R_), ('mv', 'b:tt', 'b:kbd', 'IN', O_),
          ('mv', 'b:kbd', 'b:tt', 'NAK', G_)]),
        ('没按键：TT 交回 NAK → HCINT6 = 0x12（NAK|CHHLTD），DMA 0 字节；schedule_work → system_wq → periodic_wq 10 ms 后再布防',
         '每圈：2 次 IRQ 9、约 20 次寄存器访问',
         [('hs', 'CSPLIT + IN', 'r', P_), ('hs', 'NAK', 'l', R_), ('rv', 'HCINT', '0x00000012'),
          ('mv', 'irq', 'kw', 'schedule_work', R_), ('rv', 'HAINTMSK', '0x00000000'), ('sw', 'kw'),
          ('mv', 'kw', 'dwc2', '10 ms 后 CHENA', B_), ('rv', 'HCSPLT', '0x8000c083'), ('rv', 'HAINTMSK', '0x00000040')]),
        ('按下 l：键盘扫描矩阵变了，准备好报告 00 00 0f 00 00 00 00 00（0x0f = 键码 l）',
         '下一次 IN 就不是 NAK 了',
         [('cv', 'ep1', '00 00 0f 00 00 00 00 00'), ('hl', 'b:kbd')]),
        ('SSPLIT → IRQ 快路径 → CSPLIT：TT 交回 DATA0 8 B → 经 FIFO 和 AHB 主口 DMA 到 DDR 0x003de080；HCINT6 = 0x23',
         'HCTSIZ6 剩余 0，下次 PID 翻成 DATA1（40080008）',
         [('rv', 'HCINT', '0x00000022'), ('rv', 'HCSPLT', '0x8001c083'), ('mv', 'b:tt', 'b:kbd', 'IN', O_),
          ('mv', 'b:kbd', 'b:tt', 'DATA0 8 B', G_), ('hs', 'CSPLIT + IN', 'r', P_), ('hs', 'DATA0 00 00 0f …', 'l'),
          ('mv', 'dwc2', 'ddr', 'DMA 8 B', O_), ('cv', 'report', '00 00 0f 00 00 00 00 00'), ('rv', 'HCINT', '0x00000023'),
          ('rv', 'HCTSIZ', '0x40080008')]),
        ('IRQ 9 → system_wq：读 HCINT6 = 0x23 → giveback → usbkbd_irq_complete → usbkbd_wq：dc ivac 后读报告，0x0f 新按下 → consoleintr(\'l\')',
         '回车后 wakeup(&cons.r)，sh 的 read 返回；URB 再提交，回到第 1 拍',
         [('mv', 'irq', 'kw', 'schedule_work', R_), ('mv', 'kw', 'ukwq', 'queue_work', B_), ('mv', 'ddr', 'ukwq', 'report', O_),
          ('mv', 'ukwq', 'sh', "consoleintr('l')", YEL_S), ('sw', 'sh'), ('cv', 'ep1', '轮询中（每 10 ms）')]),
    ]),
]


def main(svg_path, html_path):
    W = PANEL_W + 40
    y = 70
    body, specs = [], {}
    for pid, title, beats in PANELS:
        p = Panel(pid, 20, y, title, '')
        p.build()
        specs[pid] = p.spec(beats)
        body += p.o
        y += PANEL_H + 24
    H = y + 10
    head = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" viewBox="0 0 {W} {H}" '
            f'font-family="PingFang SC, Hiragino Sans GB, Noto Sans CJK SC, Helvetica Neue, Arial, sans-serif">',
            f'<rect width="{W}" height="{H}" fill="#ffffff"/>',
            f'<text x="20" y="34" font-size="22" font-weight="bold" fill="#1f2328">USB 键盘枚举逐步演示：DWC2 寄存器、Hub 口、键盘内部状态（3B+ 实板日志）</text>',
            f'<text x="20" y="58" font-size="13" fill="{GREY_S}">每一拍对应 pi3bplus-usbkbd-bytes-trace2.log 里的一条请求；红字 = 这一拍改了的值。'
            f'HCCHAR0 在地址 1 时的值按字段算出，其余寄存器值来自日志。</text>']
    script = ('<script type="text/javascript"><![CDATA[\nwindow.USBKBD_PANELS=' +
              json.dumps(specs, ensure_ascii=False, separators=(',', ':')) + ';\n' + JS + ']]></script>')
    svg = '\n'.join(head + body + [script, '</svg>']) + '\n'
    open(svg_path, 'w').write(svg)
    open(html_path, 'w').write('<!DOCTYPE html>\n<html lang="zh"><head><meta charset="utf-8">'
                               '<title>USB 键盘枚举逐步演示（DWC2 寄存器）</title>'
                               '<style>body{margin:0;background:#fff}svg{display:block;margin:0 auto;max-width:100%;height:auto}</style>'
                               '</head><body>\n' + svg + '</body></html>\n')
    print(svg_path, html_path, W, H)


if __name__ == '__main__':
    main(sys.argv[1] if len(sys.argv) > 1 else 'doc/readme/rpi3/images/usbkbd-reg-steps.svg',
         sys.argv[2] if len(sys.argv) > 2 else 'doc/readme/rpi3/usbkbd-reg-steps.html')
