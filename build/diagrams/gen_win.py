#!/usr/bin/env python3
# Our win32k + vc4_native vs Windows XP (GDI) and Vista+ (DWM/WDDM).
import sys
W = 1700
o = []
def esc(s): return s.replace('&', '&amp;').replace('<', '&lt;').replace('>', '&gt;')
def t(x, y, s, size=13, fill='#222', anchor='start', weight='normal', mono=False):
    fam = 'Menlo,monospace' if mono else 'PingFang SC,Helvetica,sans-serif'
    o.append(f'<text x="{x}" y="{y}" font-size="{size}" fill="{fill}" text-anchor="{anchor}" font-weight="{weight}" font-family="{fam}">{esc(s)}</text>')
def r(x, y, w, h, fill='#fff', stroke='#888', sw=1.2, rx=6, dash=None):
    d = f' stroke-dasharray="{dash}"' if dash else ''
    o.append(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="{rx}" fill="{fill}" stroke="{stroke}" stroke-width="{sw}"{d}/>')
def ln(x1, y1, x2, y2, c='#444', sw=1.6, dash=None):
    d = f' stroke-dasharray="{dash}"' if dash else ''
    o.append(f'<line x1="{x1}" y1="{y1}" x2="{x2}" y2="{y2}" stroke="{c}" stroke-width="{sw}"{d} marker-end="url(#a{c[1:]})"/>')
COLS = ['#444', '#777', '#1565c0', '#2e7d32', '#c0392b', '#b26a00']
defs = ''.join(f'<marker id="a{c[1:]}" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto"><path d="M0,0 L10,5 L0,10 z" fill="{c}"/></marker>' for c in COLS)

t(W/2, 40, '我们的 win32k + vc4_native 对照 Windows：窗口表面、合成、翻页、通知', 24, '#111', 'middle', 'bold')
t(W/2, 68, '左两列是 Windows 的做法（按架构概念，非源码对照）；右列是本仓库代码：kernel/drivers/video/win32k.c、kernel/drivers/gpu/drm/vc4/vc4_native.c、kernel/drivers/dma/bcm2835-dma.c', 13, '#666', 'middle')

LX, LW = 24, 170
CX = [206, 698, 1190]
CW = 482
HEAD = [('Windows XP：win32k.sys + GDI（无合成）', '#f0f0f0', '#777'),
        ('Windows Vista 起：DWM + WDDM', '#e3f0fc', '#1565c0'),
        ('本仓库：win32k.c + vc4_native（RPi3 HVS）', '#e6f4e7', '#2e7d32')]
Y = 92
for i, (s, f, c) in enumerate(HEAD):
    r(CX[i], Y, CW, 40, f, c, 2, 6)
    t(CX[i] + CW/2, Y + 26, s, 15.5, c, 'middle', 'bold')
Y += 50

ROWS = [
 ('① 应用怎么画', '#444', [
   ['user32/gdi32 → NtGdi* 系统调用', 'win32k.sys 在内核里光栅化，字体也在内核', 'GDI batching：多条命令攒一批再陷入内核'],
   ['GDI 照旧由 win32k.sys 光栅化', 'D3D 应用直接用 GPU 画', '画进的是窗口自己的表面，不是屏幕'],
   ['user32 库攒命令 → W32_GDI 系统调用', '内核 win32k.c 光栅化，字体在内核', 'camview：W32_BLIT 把整块像素 copyin 到 back']]),
 ('② 每个窗口的像素', '#444', [
   ['没有：窗口不保存自己的像素', '直接画进屏幕主缓冲，靠裁剪区不越界', '例外：layered window 单独有一块'],
   ['每个顶层窗口一块 redirection surface', '子窗口（按钮、编辑框）共用父窗口那块', '内容变了才让应用重画'],
   ['每个窗口一对 back + surf（kmalloc 宽×高×4）', 'sys_create 分配（win32k.c:1168），只有顶层窗口', 'GDI 写 back；EndPaint 把 painting 矩形拷进 surf（:1574）']]),
 ('③ 合成', '#444', [
   ['没有合成：屏幕就是唯一一份画面', '重叠靠 GDI 裁剪 + Z 序决定谁能画哪里'],
   ['DWM 用 D3D 在 GPU 上按 Z 序合成', '所有窗口表面 → 交换链后台缓冲', '透明、缩略图、动画都在这一步'],
   ['compose(s)（:604）：背景 + 按 z[] 从下到上拷 surf', '写进 shadow：全局一个，cached，buddy 4 MiB', 'window_to_screen（:635）：只拷没被上层挡住的块']]),
 ('④ 进扫描缓冲', '#444', [
   ['不需要：画的就是扫描缓冲', '代价：画到一半被扫出去 → 闪烁、撕裂'],
   ['DWM 直接合成进后台缓冲', '没有额外的一次拷贝'],
   ['copy_to_buffer（:362）：只搬 damage 区域', 'DMA ch4 + cbs 里的 CB 链：shadow 行 → 后台 slot 行', '多这一步：VC4 3D 核没用上，只能 CPU 合成']]),
 ('⑤ 翻页', '#444', [
   ['桌面一般单缓冲，没有翻页', '全屏 DirectDraw / D3D 才有 Flip'],
   ['WDDM：驱动换扫描地址（SetVidPnSourceAddress）', 'FlipOnNextVSync：硬件在 vblank 锁存'],
   ['commit_locked：ch5（store_cb）写另一张 list', '再写 DISPLIST1，HVS 在下一帧开头自己锁存', 'slot0 / slot1：8 MiB buddy 里的前后两块']]),
 ('⑥ 谁通知谁', '#444', [
   ['被挡的区域露出来 → 给应用发 WM_PAINT', '应用重画之前那块是白的 / 残影'],
   ['GPU 做完命令 → 中断 + fence 通知 dxgkrnl', 'VSync 中断：新地址已生效 → 旧缓冲可重用'],
   ['ch4 搬完：没有中断，CPU 轮询 CS.ACTIVE', 'PV2 VFP → IRQ 42 给 ARM（不是给 HVS）', '唤醒 commit_locked，查 DISPLACT1 → 旧 slot 可重用']]),
 ('⑦ 省拷贝', '#444', [
   ['DirectDraw overlay：视频叠加', '硬件光标'],
   ['Win8 起 MPO：视频 / 摄像头单独一个 plane', 'direct / independent flip：全屏跳过合成'],
   ['已有：硬件光标平面；camview -O 走 overlay 平面（W32_OVERLAY）', '被挡就退回合成路径（同 MPO），待上板验证', 'dmatd=1：DMA 2D 模式，一个 CB 搬一个矩形']]),
 ('⑧ 消息队列', '#444', [
   ['按线程：每个 GUI 线程一个队列'],
   ['按线程（同 XP）'],
   ['按进程：queues[]，以 tgid 区分', '窗口记 owner = tgid，消息都进这个进程的队列']]),
]
FILL = ['#fafafa', '#f5f9fe', '#f6fbf6']
STROKE = ['#bbb', '#90b4dd', '#94c897']
for k, (title, c, cells) in enumerate(ROWS):
    n = max(len(x) for x in cells)
    h = 22 + 21 * n
    r(LX, Y, LW, h, '#fff8e6' if k % 2 == 0 else '#fff3d6', '#d9b45a', 1.2, 6)
    t(LX + 12, Y + h/2 + 6, title, 16, '#7a5200', 'start', 'bold')
    for i, lines in enumerate(cells):
        r(CX[i], Y, CW, h, FILL[i], STROKE[i], 1.2, 6)
        for j, s in enumerate(lines):
            mono = False
            t(CX[i] + 14, Y + 26 + j * 21, s, 13.5, '#222' if j == 0 else '#444', 'start', 'bold' if j == 0 else 'normal')
    Y += h + 8

# ---------------- scenario ----------------
Y += 34
t(LX, Y, '场景：窗口 B 挡住窗口 A 的一角，用户拖动 B 的标题栏把它移开', 18, '#111', 'start', 'bold')
Y += 16
def lane(y, label, col, boxes, fill, note=None):
    r(LX, y, W - 2*LX, 96, fill, col, 1.5, 8)
    t(LX + 14, y + 26, label, 15, col, 'start', 'bold')
    n = len(boxes)
    bx0, gap = LX + 14, 22
    bw = (W - 2*LX - 28 - gap*(n-1)) / n
    for i, (a, b) in enumerate(boxes):
        x = bx0 + i*(bw + gap)
        r(x, y + 38, bw, 48, '#fff', col, 1.3, 6)
        t(x + bw/2, y + 58, a, 13, '#222', 'middle', 'bold')
        t(x + bw/2, y + 77, b, 12, '#555', 'middle')
        if i < n - 1:
            ln(x + bw + 2, y + 62, x + bw + gap - 2, y + 62, col)
    if note:
        t(W - LX - 14, y + 26, note, 12.5, col, 'end')
lane(Y, 'XP：没有窗口表面', '#777', [
    ('B 移走', '露出 A 被挡住的那块'),
    ('加进 A 的更新区', '像素没存，只能重画'),
    ('给 A 的线程发 WM_PAINT', '进 A 的消息队列'),
    ('等 A 被调度', 'BeginPaint → 画 → EndPaint'),
    ('屏幕这才有内容', 'A 卡住 → 白块 / 残影')], '#f7f7f7', '应用必须参与')
Y += 106
lane(Y, '本仓库（Vista 的 DWM 同理）：纯合成', '#2e7d32', [
    ('mouse_move（:894）', 'dragw ≥ 0，改 w->rc'),
    ('compose(旧 ∪ 新)', '背景 + 按 Z 序拷各窗口 surf'),
    ('A 的被挡部分来自 A->surf', '一直保存着，没有丢'),
    ('shadow_to_fb → damage', '下一次 present：ch4 + 翻页'),
    ('A 的进程毫不知情', '不发消息，不改 A 的 upd')], '#f3faf3', '注释原文：Pure composition … no WM_PAINT round trip')
Y += 106
r(LX, Y, W - 2*LX, 74, '#fff6f4', '#c0392b', 1.3, 8)
t(LX + 14, Y + 26, '我们代码里仍要应用重画的情况：surf 里的旧内容不能用了，而不是窗口被挡过', 14.5, '#c0392b', 'start', 'bold')
t(LX + 14, Y + 52, '改大小：W32_MOVE 宽高变了（:1636）→ 重新分配 surf/back，painted=0，upd=整窗，kick 队列　·　激活切换：activate（:724）标题栏换色 → invalidate_screen_on 新旧两个窗口　·　应用调用 InvalidateRect：W32_INVALIDATE（:1604）', 12.5, '#444')
Y += 96

# ---------------- chain strip ----------------
t(LX, Y, '一帧画面经过的缓冲（上：本仓库；下：Windows Vista+ 对应物）', 18, '#111', 'start', 'bold')
Y += 16
chain = [('back', '每窗口 · GDI 画布', 'GDI / 应用画布'),
         ('surf', '每窗口 · 提交后的画面', 'redirection surface'),
         ('shadow', '全局一个 · compose 结果', 'DWM 合成结果'),
         ('后台 slot', 'slot0 / slot1 之一', 'swap chain 后台缓冲'),
         ('前台 slot', 'HVS 正在扫描', '扫描中的 primary'),
         ('HDMI', 'HVS → PV2 → 屏幕', '显示控制器 → 屏幕')]
arrows = [('EndPaint', 'Present'), ('compose', 'DWM 合成'), ('DMA ch4', '直接合成进'),
          ('ch5+DISPLIST1', 'flip@vblank'), ('扫描', '扫描')]
n = len(chain)
gap = 120
bw = (W - 2*LX - gap*(n-1)) / n
for i, (a, b, wv) in enumerate(chain):
    x = LX + i*(bw + gap)
    r(x, Y, bw, 56, '#e6f4e7', '#2e7d32', 1.6, 6)
    t(x + bw/2, Y + 24, a, 15, '#1b5e20', 'middle', 'bold')
    t(x + bw/2, Y + 44, b, 12, '#444', 'middle')
    r(x, Y + 74, bw, 40, '#e3f0fc', '#1565c0', 1.3, 6)
    t(x + bw/2, Y + 99, wv, 12.5, '#0d47a1', 'middle')
    ln(x + bw/2, Y + 57, x + bw/2, Y + 72, '#777', 1.2, '3,3')
    if i < n - 1:
        aa, ww = arrows[i]
        ln(x + bw + 3, Y + 28, x + bw + gap - 3, Y + 28, '#2e7d32')
        t(x + bw + gap/2, Y + 21, aa, 11.5, '#2e7d32', 'middle')
        ln(x + bw + 3, Y + 94, x + bw + gap - 3, Y + 94, '#1565c0')
        t(x + bw + gap/2, Y + 88, ww, 11.5, '#1565c0', 'middle')
Y += 140
t(W/2, Y, '一句话：每窗口 surf = DWM 的窗口表面；compose → shadow = DWM 合成；slot 双缓冲 + vblank 锁存 + PV2 IRQ = WDDM 的 flip + VSync 中断；我们多出的 ④（ch4 搬运）是因为合成在 CPU 上做', 13.5, '#333', 'middle', 'bold')
H = Y + 30
svg = f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" viewBox="0 0 {W} {H}"><defs>{defs}</defs><rect width="{W}" height="{H}" fill="#fff"/>' + ''.join(o) + '</svg>'
open(sys.argv[1], 'w').write(svg)
print(W, H)
