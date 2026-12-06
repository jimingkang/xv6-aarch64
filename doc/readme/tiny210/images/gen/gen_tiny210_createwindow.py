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
    (3, 4, "W32_CREATE {x, y, w, h, VISIBLE | CAPTION …, title}"),
    (4, 4, "显示早已接管（ensure_display 只在建 Desktop 时做）"),
    (4, 4, "wins[] 占一槽；进程的 kq 早已有（queue_of 找到）"),
    (4, 4, "win_alloc surf + back（清零）；upd = 整窗；painted = 0"),
    (4, 4, "z[] 加入，raise_win 排位（Desktop 之上、Taskbar 之下）"),
    (4, 4, "activate(i)：ACTIVATE 0 给原激活窗口、ACTIVATE 1 给它"),
    (4, 4, "shell_notify：SHELLHOOK 给任务栏（同一个 kq）"),
    (4, 3, "返回 hwnd = gen << 8 | (下标 + 1) → win->khwnd", 'dash'),
    (3, 0, "CreateWindow 返回 HWND；DesktopProc 返回，回到消息循环", 'dash'),
    ('phase', "阶段三：消息循环 → 第一条 WM_PAINT → 上屏", 'o'),
    (3, 4, "GetMessage → W32_GETMSG"),
    (4, 3, "kq：ACTIVATE 0 / ACTIVATE 1 → 库记 active_top"),
    (4, 3, "kq：SHELLHOOK"),
    (3, 2, "DispatchMessage(WM_SHELLHOOK) → InvalidateRect(任务栏) → 它的 upd 也非空"),
    (3, 4, "W32_GETMSG：kq 空，Exploring 的 upd 非空 → 合成 W32M_PAINT"),
    (3, 4, "paint_toplevel → W32_BEGINPAINT：更新区 = 整个窗口，upd 清空"),
    (3, 3, "paint_tree：边框、标题栏、背景；再给 STATIC / EDIT / BUTTON / LISTBOX 发 WM_PAINT"),
    (3, 3, "FillRect / TextOut 只记进 batch[16 KiB]"),
    (3, 4, "batch_flush → W32_GDI：命令光栅化进 back"),
    (3, 4, "W32_ENDPAINT：painted == 0 → 整个窗口 back → surf，painted = 1"),
    (4, 5, "window_to_screen：未被盖的块 surf → shadow，记 damage"),
    (5, 5, "present_fn：damage → 后台 KMS slot，睡到 vblank 翻页"),
    (5, 5, "FIMD window 0 扫描到 S70 面板：窗口出现"),
    (3, 2, "下一次 GetMessage：任务栏也合成 PAINT → 多出 Exploring 按钮"),
]

H = TOP + 70 + len(events) * ROW + 215
s = S(W, H)
s.text(W / 2, 36, "CreateWindow 到窗口显示出来：双击 My Computer → 库 → W32_CREATE → 第一条 WM_PAINT → 上屏", 21, 'middle', '700')
s.text(W / 2, 60, "时序图，从上往下是时间。实线 = 调用 / 系统调用 / 消息，虚线 = 返回。"
       "explorer 进程是整个外壳（桌面、任务栏、Start 菜单）；这里看它打开一个 \"Folder\" 类的 Exploring 窗口，全程同一个线程。", 12.5, 'middle', fill='#555')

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
    dash = len(ev) > 3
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

out = sys.argv[1] if len(sys.argv) > 1 else "createwindow.svg"
with open(out, "w", encoding="utf-8") as f:
    f.write(s.svg())
