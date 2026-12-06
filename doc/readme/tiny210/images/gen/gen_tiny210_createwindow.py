#!/usr/bin/env python3
"""CreateWindow("Folder", ...) from the desktop until the window is on the panel, as a
sequence diagram: the library builds its own window and the children
first (WM_CREATE), W32_CREATE makes the kernel top-level window
(sys_create: surfaces, z[], activate, shell hook), then the first
synthesized WM_PAINT draws everything and EndPaint puts it on screen.
From user/win32.c (CreateWindow, translate, paint_toplevel), user/explorer.c
and kernel/drivers/video/win32k.c (sys_create, ensure_display,
sys_getmsg, W32_ENDPAINT, window_to_screen, present_fn).

  python3 gen_tiny210_createwindow.py createwindow.svg
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import S, COL  # noqa: E402

W = 1800
LANES = [
    ("DesktopProc", "桌面（explorer.c）", 'k'),
    ("FolderProc", "\"Folder\" 类 · Exploring 窗口", 'o'),
    ("TaskbarProc", "任务栏 · Start 菜单", 'g'),
    ("库 user/win32.c", "CreateWindow · GetMessage · paint", 'b'),
    ("内核 win32k", "sys_create · wins[] · kq", 'p'),
    ("显示", "shadow · KMS slot · FIMD", 'r'),
]
X0, DX = 150, 300
LX = [X0 + i * DX for i in range(len(LANES))]
TOP = 96
ROW = 31

events = [
    ('phase', "阶段零：用户双击桌面上的 My Computer（或 Start → Explorer，由 TaskbarProc 调同一个函数）", 'k'),
    (0, 0, "WM_LBUTTONDBLCLK → desk_launch(0) → open_folder(\"/\")"),
    ('phase', "阶段一：库里先建窗口和子控件（不进内核）", 'b'),
    (0, 3, "CreateWindow(\"Folder\", \"Exploring\", WS_OVERLAPPEDWINDOW | WS_VISIBLE, CW_USEDEFAULT …, \"/\")"),
    (3, 3, "find_class(\"Folder\") → FolderProc；占 windows[] 一槽，填 rc / style / 标题（CW_USEDEFAULT：按进程层叠）"),
    (3, 1, "SendMessage(WM_CREATE)：直接调 FolderProc（这时还没有内核 hwnd）"),
    (1, 3, "CreateWindow × 5：STATIC \"Address\" / EDIT / BUTTON \"Up\" / LISTBOX / STATIC 状态栏"),
    (3, 3, "子控件只挂进库里的树（parent / child / next），不进内核"),
    (1, 1, "folder_fill：LB_ADDSTRING 填列表；InvalidateRect 因为还没有 khwnd 直接返回"),
    ('phase', "阶段二：W32_CREATE → sys_create 建内核顶层窗口（还一个像素都没画）", 'p'),
    (3, 4, "W32_CREATE：cr.style 带 W32S_VISIBLE（← WS_VISIBLE，win32.c:481）、CAPTION …", 'V'),
    (4, 4, "显示早已接管（ensure_display 只在建 Desktop 时做）"),
    (4, 4, "wins[] 占一槽；进程的 kq 早已有（queue_of 找到）"),
    (4, 4, "w->style = c.style：可见位存进 wins[i]（win32k.c:1177）", 'V'),
    (4, 4, "win_alloc surf + back（清零）；upd = 整窗（:1172）；painted = 0", 'P'),
    (4, 4, "z[] 加入，raise_win 排位（Desktop 之上、Taskbar 之下）"),
    (4, 4, "VISIBLE && CAPTION → activate(i)：新旧两窗 invalidate_screen_on（upd、kick）+ ACTIVATE 0 / 1", 'V'),
    (4, 4, "shell_notify：SHELLHOOK 给任务栏（同一个 kq）"),
    (4, 3, "返回 hwnd = gen << 8 | (下标 + 1) → win->khwnd", 'dash'),
    (3, 0, "CreateWindow 返回 HWND；DesktopProc 返回，回到消息循环", 'dash'),
    ('phase', "阶段三：消息循环 → 第一条 WM_PAINT → 上屏", 'o'),
    (3, 4, "GetMessage：本地队列、定时器都空 → W32_GETMSG → sys_getmsg"),
    (4, 3, "kq 非空：先返回 ACTIVATE 0 / 1 → 库记 active_top"),
    (4, 3, "kq 非空：再返回 SHELLHOOK"),
    (3, 2, "DispatchMessage(WM_SHELLHOOK) → InvalidateRect(任务栏) → 它的 upd 也非空"),
    (3, 4, "W32_GETMSG：kq 空 → z[] 上→下找 shown && 本进程 && upd 非空", 'P'),
    (4, 3, "造 {hwnd, W32M_PAINT} 返回，不进 kq（win32k.c:1238）", 'P'),
    (3, 4, "case W32M_PAINT → paint_toplevel → W32_BEGINPAINT：整窗，upd 清空", 'P'),
    (3, 3, "paint_tree：边框、标题栏、背景；再给 STATIC / EDIT / BUTTON / LISTBOX 发 WM_PAINT"),
    (3, 3, "FillRect / TextOut 只记进 batch[16 KiB]"),
    (3, 4, "batch_flush → W32_GDI：命令光栅化进 back"),
    (3, 4, "W32_ENDPAINT：painted == 0 → 整窗 back → surf，painted = 1（compose 不再跳过）", 'P'),
    (4, 5, "window_to_screen：未被盖的块 surf → shadow，记 damage"),
    (5, 5, "present_fn：damage → 后台 KMS slot，睡到 vblank 翻页"),
    (5, 5, "FIMD window 0 扫描到 S70 面板：窗口出现"),
    (3, 2, "下一次 GetMessage：任务栏也合成 PAINT → 多出 Exploring 按钮"),
]

H = TOP + 70 + len(events) * ROW + 215 + 316
s = S(W, H)
s.text(W / 2, 36, "CreateWindow 到窗口显示出来：双击 My Computer → 库 → W32_CREATE → 第一条 WM_PAINT → 上屏", 21, 'middle', '700')
s.text(W / 2, 60, "时序图，从上往下是时间。实线 = 调用 / 系统调用 / 消息，虚线 = 返回。"
       "黄底 = 可见位经过的步骤，绿底 = 第一条 WM_PAINT 的来由；explorer 进程是整个外壳，这里看它打开一个 \"Folder\" 类窗口，全程同一个线程。", 12.5, 'middle', fill='#555')

# lifeline heads
for (t, sub, c), x in zip(LANES, LX):
    s.rect(x - 112, TOP, 224, 48, '#fff', COL[c], rx=8, sw=1.8)
    s.text(x, TOP + 21, t, 13.5, 'middle', '700', COL[c])
    s.text(x, TOP + 39, sub, 10.8, 'middle', fill='#555')
bottom = TOP + 70 + len(events) * ROW
for (t, sub, c), x in zip(LANES, LX):
    s.add(f'<line x1="{x}" y1="{TOP + 48}" x2="{x}" y2="{bottom}" stroke="{COL[c]}" '
          f'stroke-width="1.2" stroke-dasharray="5 4" opacity="0.6"/>')

y = TOP + 70
n = 0
for ev in events:
    if ev[0] == 'phase':
        s.rect(24, y - 20, W - 48, 26, {'o': '#fdf6ec', 'b': '#eef3fb', 'p': '#f6f0fa', 'k': '#f4f4f4'}[ev[2]], COL[ev[2]], rx=6, sw=1.2)
        s.text(36, y - 2, ev[1], 13, weight='700', fill=COL[ev[2]])
        y += ROW
        continue
    a, b, label = ev[0], ev[1], ev[2]
    tag = ev[3] if len(ev) > 3 else None
    dash = tag == 'dash'
    if tag in ('V', 'P'):
        s.rect(24, y - 15, W - 48, 26, '#fff4c2' if tag == 'V' else '#dff3e4', '#fff4c2' if tag == 'V' else '#dff3e4', rx=4, sw=0)
        s.text(30, y + 3, "可见位" if tag == 'V' else "PAINT", 9.6, weight='700', fill='#7a5d00' if tag == 'V' else COL['g'])
    c = LANES[a][2]
    n += 1
    xa, xb = LX[a], LX[b]
    if a == b:
        if a == len(LANES) - 1:      # rightmost lane: loop and label on the left
            s.arrow([(xa, y - 8), (xa - 34, y - 8), (xa - 34, y + 4), (xa - 3, y + 4)], c, sw=1.4)
            tx, anchor = xa - 42, 'end'
        else:
            s.arrow([(xa, y - 8), (xa + 34, y - 8), (xa + 34, y + 4), (xa + 3, y + 4)], c, sw=1.4)
            tx, anchor = xa + 42, 'start'
    else:
        s.arrow([(xa, y), (xb + (-3 if xb > xa else 3), y)], c, dash=dash, sw=1.5)
        if xb > xa:
            tx, anchor = xa + 8, 'start'
        else:
            tx, anchor = xa - 8, 'end'
    s.add(f'<circle cx="{xa}" cy="{y}" r="9" fill="{COL[c]}"/>')
    s.text(xa, y + 3.8, str(n), 9.5, 'middle', '700', '#fff')
    ty = y - 5 if a != b else y
    # label background so it reads over lifelines
    est = 7.0 * sum(2 if ord(ch) > 127 else 1 for ch in label) * 0.88
    bx = tx if anchor == 'start' else tx - est
    s.add(f'<rect x="{bx - 2}" y="{ty - 11}" width="{est + 4}" height="14" fill="#ffffff" opacity="0.85"/>')
    s.text(tx, ty, label, 11.2, anchor, fill='#222')
    y += ROW

# notes
NY = bottom + 18
s.rect(24, NY, W - 48, 175, '#fbfbfb', '#c9ced6', rx=10)
s.text(40, NY + 24, "要点", 14, weight='700', fill='#333')
notes = [
    "• explorer 的 main() 只建 Desktop 和 Taskbar；Desktop 是会话第一个窗口，那时 ensure_display 接管显示、compose(整屏)，之后建的窗口不再经过这一步。",
    "• 先 WM_CREATE 后 W32_CREATE：子控件在第一条 WM_PAINT 之前就都在了，所以第一次就画全；子控件永远不进内核。",
    "• 内核建窗时只分配表面、排 Z 序、激活、通知任务栏；painted = 0 让合成器先跳过这块全零的表面，屏幕上不出黑框。",
    "• 第一次画什么也是靠失效：upd 初值就是整个窗口，等 kq 里的 ACTIVATE、SHELLHOOK 处理完，sys_getmsg 才合成 PAINT。",
    "• 上屏之前有三道防闪：没画完不合成（painted）、GDI 写 back 合成器读 surf、合成写不在屏上的 slot 再 vblank 翻页。",
    "• Windows 不同：CreateWindowEx 一开始就进 win32k 建 tagWND（子窗口也建），WM_CREATE 在内核对象之后；DWM 给顶层窗口建重定向表面再合成。",
]
for i, t in enumerate(notes):
    s.text(40, NY + 50 + i * 21, t, 11.8, fill='#333')

# ---------------------------------------------------------------- visible bit and the first WM_PAINT
PY0 = NY + 175 + 16
PH = 300
HLV, HLP = '#fff4c2', '#dff3e4'
s.rect(24, PY0, W - 48, PH, '#fbfbfb', '#c9ced6', rx=10)
s.rect(36, PY0 + 12, 56, 18, HLV, '#c9a227', rx=9, sw=1)
s.text(64, PY0 + 25, "可见位", 10.4, 'middle', '700', '#7a5d00')
s.text(100, PY0 + 26, "W32S_VISIBLE 从哪来、在哪被用（黄底的步骤）", 14, weight='700', fill='#333')
s.rect(916, PY0 + 12, 56, 18, HLP, COL['g'], rx=9, sw=1)
s.text(944, PY0 + 25, "PAINT", 10.4, 'middle', '700', COL['g'])
s.text(980, PY0 + 26, "第一条 WM_PAINT 什么时候、由谁造出来（绿底的步骤）", 14, weight='700', fill='#333')


def chip(x, y, w, h, t1, t2, fill, c, fs=11):
    s.rect(x, y, w, h, fill, c, rx=6, sw=1.3)
    s.text(x + w / 2, y + 17, t1, fs, 'middle', '700', '#222')
    if t2:
        s.text(x + w / 2, y + 33, t2, 9.8, 'middle', fill='#555')


# left: the visible bit, a chain in two rows
CH = [("WS_VISIBLE", "调用者给的 style"), ("win->visible", "库里的窗口结构"),
      ("cr.style |= W32S_VISIBLE", "win32.c:481"), ("k(W32_CREATE, &cr)", "win32.c:488"),
      ("sys_win32k → sys_create", "win32k.c:1442 / 1132"), ("w->style = c.style", "win32k.c:1177")]
cw, gx = 128, 16
for n, (t1, t2) in enumerate(CH):
    x = 40 + n * (cw + gx)
    chip(x, PY0 + 44, cw, 42, t1, t2, HLV, '#c9a227', fs=9.6)
    if n < len(CH) - 1:
        s.arrow([(x + cw + 1, PY0 + 65), (x + cw + gx - 2, PY0 + 65)], 'k', sw=1.4)
sx = 40 + 5 * (cw + gx) + cw / 2
s.arrow([(sx, PY0 + 86), (sx, PY0 + 106)], 'k', sw=1.4)
chip(500, PY0 + 108, 380, 42, "shown(i) = used && (style & W32S_VISIBLE) && !minimized", "win32k.c:267", '#fff', '#c9a227')
USES = [("window_at", "命中测试"), ("compose", "合成"), ("window_to_screen", "EndPaint 上屏"),
        ("menu_window", "找开着的菜单"), ("sys_getmsg", "合成 PAINT")]
ux0 = 40
for n, (t1, t2) in enumerate(USES):
    x = ux0 + n * 172
    chip(x, PY0 + 186, 160, 42, t1, t2, '#fff', '#999')
    s.add(f'<path d="M{sx},{PY0 + 150} L{sx},{PY0 + 168} L{x + 80},{PY0 + 168} L{x + 80},{PY0 + 184}" '
          f'stroke="#888" stroke-width="1.1" fill="none"/>')
s.text(40, PY0 + 176, "只在这几处用：", 10.4, fill='#555')
s.lines(40, PY0 + 250, ["• sys_create 里还用它决定激活：VISIBLE && CAPTION → activate(i)（约 1193 行）。",
                        "• 建窗时没带 WS_VISIBLE：ShowWindow → W32_SHOW（win32.c:548 → win32k.c:1542）再置位，并 activate / raise_win。",
                        "• 不可见的窗口 upd 一直挂着：不命中、不合成、也不收 PAINT，直到置位后的下一次 GetMessage。"], 10.6, 16, fill='#333')
s.add(f'<line x1="900" y1="{PY0 + 40}" x2="900" y2="{PY0 + PH - 14}" stroke="#d6d9de" stroke-width="1.2"/>')

# right: sys_getmsg decision flow
RX = 916


def diamond(cx, cy, w, h, t):
    s.add(f'<polygon points="{cx},{cy - h / 2} {cx + w / 2},{cy} {cx},{cy + h / 2} {cx - w / 2},{cy}" '
          f'fill="#fff" stroke="{COL["p"]}" stroke-width="1.4"/>')
    s.text(cx, cy + 4, t, 10.6, 'middle', '700', '#333')


chip(RX, PY0 + 44, 200, 42, "GetMessage → W32_GETMSG", "本地队列、定时器都空时才进内核", HLP, COL['g'])
chip(RX + 230, PY0 + 44, 160, 42, "sys_getmsg", "win32k.c:1204", '#fff', COL['p'])
s.arrow([(RX + 200, PY0 + 65), (RX + 228, PY0 + 65)], 'k', sw=1.4)
D1 = (RX + 470, PY0 + 65)
diamond(*D1, 120, 46, "kq 非空？")
s.arrow([(RX + 390, PY0 + 65), (D1[0] - 61, PY0 + 65)], 'k', sw=1.4)
chip(RX + 630, PY0 + 44, 200, 42, "返回 ring[head]", "ACTIVATE 0/1、SHELLHOOK…", '#fff', COL['p'])
s.arrow([(D1[0] + 60, PY0 + 65), (RX + 628, PY0 + 65)], 'k', sw=1.4, label="是", lx=D1[0] + 72, ly=PY0 + 58)
D2 = (D1[0], PY0 + 140)
s.arrow([(D1[0], PY0 + 88), (D1[0], D2[1] - 30)], 'k', sw=1.4, label="否", lx=D1[0] + 10, ly=PY0 + 104)
s.add(f'<polygon points="{D2[0]},{D2[1] - 28} {D2[0] + 136},{D2[1]} {D2[0]},{D2[1] + 28} {D2[0] - 136},{D2[1]}" '
      f'fill="{HLP}" stroke="{COL["g"]}" stroke-width="1.4"/>')
s.text(D2[0], D2[1] - 2, "z[] 上→下：shown && 本进程", 10.2, 'middle', '700', '#333')
s.text(D2[0], D2[1] + 13, "&& upd 非空 的窗口？", 10.2, 'middle', '700', '#333')
chip(RX + 630, D2[1] - 24, 228, 48, "现场造 {hwnd, W32M_PAINT}", "copyout 返回，不进 kq（win32k.c:1238）", HLP, COL['g'])
s.arrow([(D2[0] + 136, D2[1]), (RX + 628, D2[1])], 'k', sw=1.4, label="是", lx=D2[0] + 146, ly=D2[1] - 7)
chip(D2[0] - 80, PY0 + 196, 160, 40, "sleep(q)", "等下一次 kick 再查", '#fff', '#999')
s.arrow([(D2[0], D2[1] + 28), (D2[0], PY0 + 194)], 'k', sw=1.4, label="否", lx=D2[0] + 10, ly=D2[1] + 46)
s.add(f'<path d="M{D2[0] - 80},{PY0 + 216} L{RX + 40},{PY0 + 216} L{RX + 40},{PY0 + 88}" stroke="#888" stroke-width="1.1" stroke-dasharray="4 3" fill="none"/>')
s.text(RX + 46, PY0 + 210, "醒了重来", 9.6, fill='#777')
s.lines(RX + 630, PY0 + 196, ["然后库里：translate 的",
                              "case W32M_PAINT（win32.c:1184）",
                              "→ paint_toplevel（1117）",
                              "→ BEGINPAINT 清 upd（不再合成）",
                              "→ … ENDPAINT：painted = 1"], 10.2, 15, fill='#333')
s.lines(RX, PY0 + 262, ["新窗口：sys_create 让 upd = 整窗，但 kq 里先有 ACTIVATE、SHELLHOOK，",
                        "所以前两三次 GetMessage 拿到的是它们；kq 空的那一次才得到第一条 PAINT。"], 10.6, 16, fill='#333')

out = sys.argv[1] if len(sys.argv) > 1 else "createwindow.svg"
with open(out, "w", encoding="utf-8") as f:
    f.write(s.svg())
