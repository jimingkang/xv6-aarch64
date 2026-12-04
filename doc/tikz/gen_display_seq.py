#!/usr/bin/env python3
"""Display output under vc4_native: a sequence diagram and the function
call chains, as TikZ in the book's style (box/hbox/gbox, orange = data,
red dashed = interrupt).  Writes two standalone .tex files next to this
script; build each with tectonic.

  python3 doc/tikz/gen_display_seq.py && cd doc/tikz && \
      tectonic display-seq.tex && tectonic display-callchain.tex
"""
import os

HERE = os.path.dirname(os.path.abspath(__file__))

PREAMBLE = r"""\documentclass[tikz,border=2mm]{standalone}
\usepackage[fontset=fandol]{ctex}
\usepackage{newtxtext,newtxmath}
\usetikzlibrary{arrows.meta,positioning,calc}
\definecolor{structurecolor}{RGB}{31,186,190}
\newcommand{\code}[1]{\texttt{\hyphenchar\font=-1 #1}}
\newcommand{\file}[1]{\texttt{\color{structurecolor!80!black}#1}}
\tikzset{
  box/.style={draw=structurecolor!70!black, rounded corners=2pt, fill=structurecolor!8,
    align=center, minimum height=7mm, inner sep=3pt, font=\small},
  hbox/.style={box, fill=structurecolor!22},
  gbox/.style={box, draw=gray!70, fill=gray!8},
  lab/.style={font=\footnotesize, text=gray!70!black},
  call/.style={-{Stealth[length=2mm]}, thick, draw=structurecolor!70!black},
  ret/.style={-{Stealth[length=2mm]}, thin, dashed, draw=gray!70!black},
  dma/.style={-{Stealth[length=2.4mm]}, line width=1.5pt, draw=orange!85!black},
  irq/.style={-{Stealth[length=2mm]}, thick, dashed, draw=red!70!black},
}
\begin{document}
"""

# ===================================================================== sequence
LANES = [
    ("uni", r"Unicam\\+ \file{unicam.c}"),
    ("cap", r"camview\\capture 线程"),
    ("w32", r"\file{win32k.c}\\（系统调用 / 工作队列）"),
    ("vc4", r"\file{vc4\_native.c}"),
    ("ch5", r"DMA 通道 5 / 4\\\file{bcm2835-dma.c}"),
    ("hvs", r"HVS\\（dlist SRAM）"),
    ("pv", r"PV2\\IRQ 42"),
]
X = {k: i * 37.0 for i, (k, _) in enumerate(LANES)}
DY = 7.2
o = []
y = -14.0


def row(n=1.0):
    global y
    y -= DY * n


def msg(a, b, label, style="call", above=True, pos=None):
    xa, xb = X[a], X[b]
    o.append(rf"\draw[{style}] ({xa},{y:.1f}) -- ({xb},{y:.1f});")
    if xb > xa:
        anc, xl = "south west", xa + 1.2
    else:
        anc, xl = "south east", xa - 1.2
    if pos == "mid":
        anc, xl = "south", (xa + xb) / 2
    if pos == "right":
        anc, xl = "south west", xa + 1.2
    col = {"call": "black", "ret": "gray!60!black", "dma": "orange!40!black", "irq": "red!60!black"}[style]
    o.append(rf"\node[font=\scriptsize, text={col}, anchor={anc}, inner sep=1pt] at ({xl:.1f},{y + 0.4:.1f}) {{{label}}};")
    row()


def self_(a, label, h=1.0, col="black"):
    xa = X[a]
    y0, y1 = y + 1.6, y + 1.6 - 3.2 * h
    o.append(rf"\draw[call] ({xa},{y0:.1f}) -- ({xa + 4},{y0:.1f}) -- ({xa + 4},{y1:.1f}) -- ({xa + 0.3},{y1:.1f});")
    o.append(rf"\node[font=\scriptsize, text={col}, anchor=west, align=left, inner sep=1pt] at ({xa + 5},{(y0 + y1) / 2:.1f}) {{{label}}};")
    row(max(1.0, h * 0.9 + 0.2))


def act(a, ytop, ybot, fill="structurecolor!25"):
    o.insert(0, rf"\fill[{fill}] ({X[a] - 1.1},{ytop:.1f}) rectangle ({X[a] + 1.1},{ybot:.1f});")


def section(label, colr):
    global y
    y -= 2
    x0, x1 = X["uni"] - 16, X["pv"] + 16
    o.append(rf"\fill[{colr}!10] ({x0},{y + 2:.1f}) rectangle ({x1},{y - 4:.1f});")
    o.append(rf"\node[font=\small\bfseries, text={colr}!60!black, anchor=west] at ({x0 + 1},{y - 1:.1f}) {{{label}}};")
    y -= 10


def note(a, label, dx=0, colr="gray!70!black"):
    o.append(rf"\node[font=\scriptsize, text={colr}, anchor=west, align=left] at ({X[a] + dx},{y + 3:.1f}) {{{label}}};")


# ---- A: camview -O, one frame
section(r"A　camview \code{-O}：每帧把画面放上 overlay 平面（convert ≈ 47\,ms，≈ 21\,fps）", "structurecolor")
ya = y
msg("cap", "uni", r"\code{v4l2cap\_dqbuf} → \code{ioctl(VIDIOC\_DQBUF)} → \code{camioctl} → \code{cam\_grab}（睡眠等帧）", pos="right")
yu = y
self_("uni", r"传感器出帧 → 帧结束 IRQ 39 → \code{unicam\_irq}：slot DONE，\code{wakeup}", 1.0, "orange!40!black")
msg("uni", "cap", r"\code{cam\_slot\_invalidate(slot)}；返回 slot $n$（用户 VA 已映射，零拷贝）", "ret")
act("uni", yu + 3, y + 4)
self_("cap", r"\code{camproc\_rgb\_raw} → \code{put\_row}：RAW10 → \code{pic[back]}（320×240，≈ 47\,ms）", 1.0)
msg("cap", "w32", r"\code{OverlayFrame} → \code{svc} \code{W32\_OVERLAY} → \code{sys\_win32k} → \code{sys\_overlay}")
yw = y
self_("w32", r"\code{overlay\_want\_locked}：整块在屏上、没被别的窗口挡、硬件光标？", 1.0)
msg("w32", "vc4", r"\code{drm\_client\_overlay\_buffer} → \code{vc4\_native\_overlay\_buffer}：取缓冲 $i$")
self_("w32", r"\code{copyin} ×240 行：\code{pic}（用户页）→ 缓冲 $i$（内核线性映射）", 1.0)
msg("w32", "vc4", r"\code{drm\_client\_overlay\_set(i, …, commit=1)} → \code{vc4\_native\_overlay\_set}")
yv = y
self_("vc4", r"\code{cache\_clean\_range}(缓冲 $i$)；旧缓冲 \code{ovl\_free\_at = seq+2}\\\code{plane\_apply\_locked}：平面已在 list 里 → 原地改 4 个字", 1.6)
msg("vc4", "ch5", r"\code{dl\_wn(c+1, 2)} → \code{hvs\_store} → \code{bcm2835\_dma\_store}")
y5 = y
msg("ch5", "hvs", r"AXI 写字 $c$+1、$c$+2（位置、大小）", "dma")
msg("vc4", "ch5", r"\code{dl\_w(c+4)}、\code{dl\_w(c+6)}：各一次 store，等 END")
msg("ch5", "hvs", r"AXI 写字 $c$+4（指针 = 0xC0000000|PA）、$c$+6（pitch）", "dma")
act("ch5", y5 + 3.2, y + 4.5, "orange!30")
msg("vc4", "cap", r"返回 1：已在平面上，不再 \code{PostMessage(WM\_FDREADY)}", "ret", pos=None)
act("vc4", yv + 3, y + 4)
act("w32", yw + 3, y + 4)
self_("hvs", r"下一帧开始：锁存 list，\\按新指针逐行读缓冲 $i$", 1.4, "orange!40!black")
self_("pv", r"VFP 开始", 0.8, "red!60!black")
msg("pv", "vc4", r"IRQ 42 → \code{kernelirq} → \code{devintr} → \code{vc4\_native\_irq}：\code{sequence++}，\code{wakeup}", "irq")
act("cap", ya + 3, y + 4)

# ---- B: desktop flip
section(r"B　桌面翻页：窗口重绘 / 光标 / 视频被挡住时走这里（每帧最多一次）", "orange")
msg("cap", "w32", r"\code{EndPaint} → \code{W32\_ENDPAINT} → \code{window\_to\_screen} → \code{compose} → \code{shadow\_to\_fb}")
self_("w32", r"\code{queue\_present} → \code{queue\_work(presentwq)}；系统调用返回", 1.0)
yb = y
self_("w32", r"\code{present\_fn}（工作队列）：\code{copy\_to\_buffer(b, 脏区)}", 1.0)
msg("w32", "ch5", r"\code{dcache\_range} 清 shadow → \code{bcm2835\_dma\_copy}（通道 4，2D：shadow → slot $b$）")
msg("w32", "vc4", r"\code{drm\_client\_flip(b)} → \code{vc4\_native\_page\_flip} → \code{commit\_locked}")
yc = y
self_("vc4", r"\code{build\_list(k\^{}1, b)}：\code{plane\_words} ×3，写不在扫描的那一区", 1.0)
msg("vc4", "ch5", r"\code{dl\_w} 逐字：先非 ctl 字和 END，最后倒序写 ctl")
msg("ch5", "hvs", r"AXI 写 list $k$\^{}1（字 32.. 或 64..）", "dma")
msg("vc4", "ch5", r"\code{hvs\_write(HVS\_DISPLIST1, 0x20 / 0x40)}")
msg("ch5", "hvs", r"AXI 写 DISPLIST1 = 0x7E400024", "dma")
self_("vc4", r"\code{sleep(\&native.sequence)}：等这一帧结束", 1.0)
self_("pv", r"VFP 开始", 0.8, "red!60!black")
msg("pv", "vc4", r"IRQ 42 → \code{vc4\_native\_irq}：\code{sequence++} → \code{wakeup}", "irq")
self_("vc4", r"读 DISPLACT1 确认已在新 list（最多再等 3 帧）\\\code{act = k}，\code{front = b}", 1.4)
msg("vc4", "w32", r"返回 0 → \code{front = b}；下一轮画另一块 slot", "ret")
act("vc4", yc + 3, y + 4)
act("w32", yb + 3, y + 4)
self_("hvs", r"新帧按 list $k$\^{}1 读 slot $b$", 1.0, "orange!40!black")

ybot = y - 2
head = []
for k, t in LANES:
    head.append(rf"\node[hbox, text width=30mm, minimum height=11mm, font=\footnotesize] at ({X[k]},-4) {{{t}}};")
    head.append(rf"\draw[gray!55, dashed] ({X[k]},-9.5) -- ({X[k]},{ybot:.1f});")

seq = (PREAMBLE + r"\begin{tikzpicture}[x=1mm,y=1mm]" + "\n" + "\n".join(head + o) + "\n"
       + rf"\node[lab, anchor=north west, align=left] at ({X['uni'] - 16},{ybot - 2:.1f}) "
       r"{实线箭头 = 函数调用 / 系统调用；灰虚线 = 返回；橙粗线 = DMA 在总线上写 HVS（ARM 不直接 store HVS）；红虚线 = PV2 的 vblank 中断。"
       r"\\色块 = 该方正在执行。A 的每次 store 等 DMA END（≤ 2\,ms），改动在下一帧开始时生效；B 用两块 list 轮换，只在不被扫描的那块上写。};"
       + "\n\\end{tikzpicture}\n\\end{document}\n")
with open(os.path.join(HERE, "display-seq.tex"), "w", encoding="utf-8") as f:
    f.write(seq)

# ===================================================================== call chains
# (depth, function, note)
A = [(0, r"\code{OverlayFrame(hwnd, 0, 0, 320, 240, pic)}", r"\file{user/win32.c}"),
     (1, r"\code{k(W32\_OVERLAY)} → \code{svc \#0}", "EL0 → EL1"),
     (2, r"\code{usertrap} → \code{syscall} → \code{sys\_win32k}", r"\file{kernel/core/trap.c}"),
     (3, r"\code{sys\_overlay(h, uarg)}", r"\file{win32k.c}"),
     (4, r"\code{overlay\_want\_locked}", "能否上平面"),
     (4, r"\code{drm\_client\_overlay\_buffer}", r"\file{vc4\_firmware\_kms.c}"),
     (5, r"\code{vc4\_native\_overlay\_buffer}", r"首次：\code{\_\_get\_free\_pages} ×3"),
     (4, r"\code{copyin} ×240 行", "用户 pic → 缓冲 $i$"),
     (4, r"\code{drm\_client\_overlay\_set(i, …, 1)}", r"持 \code{commit\_lock}"),
     (5, r"\code{vc4\_native\_overlay\_set}", r"\file{vc4\_native.c}"),
     (6, r"\code{cache\_clean\_range}", "dc cvac 缓冲 $i$"),
     (6, r"\code{commit\_wait\_locked}", "等正在进行的翻页"),
     (6, r"\code{plane\_apply\_locked(OVERLAY)}", ""),
     (7, r"\code{plane\_words}", "算 7 个字（裁剪）"),
     (7, r"\code{dl\_wn} / \code{dl\_w} → \code{hvs\_store}", "字 1–2、4、6"),
     (8, r"\code{bcm2835\_dma\_store}", r"\file{bcm2835-dma.c}，通道 5"),
     (7, r"\code{own\_shadow}", "记下 list 内容"),
     (7, r"\code{commit\_locked}", "平面出现 / 消失时"),
     ]
B = [(0, r"\code{capture\_main}", r"\file{user/camview.c}"),
     (1, r"\code{v4l2cap\_dqbuf}", r"\file{user/v4l2cap.h}"),
     (2, r"\code{ioctl(VIDIOC\_DQBUF)} → \code{camioctl}", r"\file{unicam.c}"),
     (3, r"\code{cam\_grab}", "睡到帧结束"),
     (3, r"\code{cam\_slot\_invalidate}", "camcache=1 时"),
     (3, r"\code{cam\_fill\_v4l2\_buffer}", "slot 号 → 用户"),
     (1, r"\code{camproc\_rgb\_raw} → \code{put\_row}", r"\file{user/camproc.c}"),
     (1, r"\code{OverlayFrame}", "见 A"),
     (1, r"\code{PostMessage(WM\_FDREADY)}", "没上平面时才发"),
     ]
C = [(0, r"\code{EndPaint} → \code{W32\_ENDPAINT}", r"\file{user/win32.c}"),
     (1, r"\code{window\_to\_screen}", r"\file{win32k.c}"),
     (2, r"\code{compose} → \code{shadow\_to\_fb}", "合成到 shadow"),
     (3, r"\code{queue\_present} → \code{queue\_work}", r"\code{presentwq}"),
     (0, r"\code{present\_fn}（工作队列线程）", r"\file{win32k.c}"),
     (1, r"\code{copy\_to\_buffer(b, reg)}", ""),
     (2, r"\code{dcache\_range}", "清 shadow"),
     (2, r"\code{bcm2835\_dma\_copy}", "通道 4，2D"),
     (1, r"\code{drm\_client\_overlay\_set(-1, …)}", "平面跟窗口走 / 隐藏"),
     (1, r"\code{drm\_client\_flip(b)}", r"\file{vc4\_firmware\_kms.c}"),
     (2, r"\code{vc4\_native\_page\_flip}", r"\file{vc4\_native.c}"),
     (3, r"\code{commit\_locked(b)}", ""),
     (4, r"\code{build\_list(k\^{}1, b)}", ""),
     (5, r"\code{plane\_words} ×3", "桌面 / overlay / 光标"),
     (5, r"\code{dl\_w} → \code{hvs\_store}", r"→ \code{bcm2835\_dma\_store}"),
     (4, r"\code{hvs\_write(HVS\_DISPLIST1)}", "经通道 5"),
     (4, r"\code{sleep(\&native.sequence)}", "等 IRQ 42"),
     (4, r"\code{hvs\_read(HVS\_DISPLACT1)}", "确认在新 list"),
     ]
D = [(0, r"IRQ 42（PV2 VFP 开始）", "GPU IRQ 32+10"),
     (1, r"\code{kernelirq} / \code{userirq} → \code{devintr}", r"\file{kernel/core/trap.c}"),
     (2, r"\code{vc4\_native\_irq}", r"\file{vc4\_native.c}"),
     (3, r"\code{pv\_write(PV\_INTSTAT)}", "清中断"),
     (3, r"\code{hvs\_write(DISPLIST1, vbl\_list)}", "仅 vc4flipvbl=1"),
     (3, r"\code{native.sequence++}", ""),
     (3, r"\code{wakeup(\&native.sequence)}", r"叫醒 \code{commit\_locked}"),
     ]


def tree(items, x0, y0, title, colr):
    L = []
    L.append(rf"\node[font=\small\bfseries, text={colr}!60!black, anchor=west] at ({x0},{y0}) {{{title}}};")
    yy = y0 - 7
    stack = {}
    for d, f, n in items:
        x = x0 + 2 + d * 6
        if d > 0 and (d - 1) in stack:
            px, py = stack[d - 1]
            L.append(rf"\draw[gray!60] ({px + 1.5},{py - 2}) |- ({x - 0.8},{yy});")
        L.append(rf"\node[font=\footnotesize, anchor=west, inner sep=1pt, fill=white] at ({x},{yy}) {{{f}}};")
        if n:
            L.append(rf"\node[font=\scriptsize, text=gray!60!black, anchor=west] at ({x0 + 92},{yy}) {{{n}}};")
        stack[d] = (x, yy)
        for k in list(stack):
            if k > d:
                del stack[k]
        yy -= 5.6
    L.insert(0, rf"\draw[rounded corners=3pt, draw={colr}!50, fill={colr}!4] ({x0 - 2},{y0 + 4}) rectangle ({x0 + 136},{yy + 1.5});")
    return L, yy


body = []
l, ya_ = tree(A, 0, 0, r"A　\code{OverlayFrame}：一帧送上 overlay 平面", "structurecolor")
body += l
l, _ = tree(B, 0, ya_ - 8, r"B　capture 线程：取帧和转换", "orange")
body += l
l, yc_ = tree(C, 146, 0, r"C　桌面重绘 → 翻页", "orange")
body += l
l, _ = tree(D, 146, yc_ - 8, r"D　vblank 中断", "red")
body += l
cc = (PREAMBLE + r"\begin{tikzpicture}[x=1mm,y=1mm]" + "\n" + "\n".join(body) + "\n\\end{tikzpicture}\n\\end{document}\n")
with open(os.path.join(HERE, "display-callchain.tex"), "w", encoding="utf-8") as f:
    f.write(cc)
