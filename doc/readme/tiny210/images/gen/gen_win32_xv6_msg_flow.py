#!/usr/bin/env python3
"""xv6 Tiny210 counterpart of win32-msg-flow.svg: the same letters (a-q),
steps (1-8) and P / S / T paths, mapped onto user/win32.c and
kernel/drivers/video/win32k.c.  Original docstring of the Windows figure:

Windows message flow in the style of the classic 'Windows O/S' figure:
drivers -> system message queue -> thread message queue -> message loop ->
windows -> window class WndProc -> DefWindowProc, with the same letters
(a-q) and steps (1-8), corrected for NT (the raw input thread and the
queues live in win32k.sys) and with PostMessage / SendMessage /
TranslateMessage added (P / S / T).

  python3 gen_win32_xv6_msg_flow.py win32-xv6-msg-flow.svg
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import S, COL  # noqa: E402

W, H = 1720, 1366
s = S(W, H)
s.text(W / 2, 36, "xv6 Tiny210 的消息从键盘 / 鼠标到 WndProc：raw[] → 进程 kq → 消息循环 → 窗口类的 proc", 21, 'middle', '700')
s.text(W / 2, 60, "和 win32-msg-flow.svg（Windows）同一个布局、同一套字母 a–q 和步骤 1–8，可以逐格对照；"
       "函数名对应 user/explorer.c、user/win32.c、kernel/drivers/video/win32k.c", 12.5, 'middle', fill='#555')

BLUE = '#2a62c9'


def tw(t, size):
    return sum(size if ord(ch) > 127 else size * 0.62 for ch in t)


def wrap(text, maxw, size=11):
    out, cur, last = [], "", -1
    for ch in text:
        if tw(cur + ch, size) > maxw and cur:
            if last > 0 and ord(ch) <= 127 and ch != ' ':
                out.append(cur[:last].rstrip()); cur = cur[last:].lstrip()
            else:
                out.append(cur.rstrip()); cur = ""
            last = -1
        cur += ch
        if ch == ' ' or ord(ch) > 127:
            last = len(cur)
    if cur:
        out.append(cur)
    return out


def letter(x, y, t):
    s.text(x, y, t, 15, 'middle', '700', BLUE)


def step(x, y, n, c='#222'):
    s.add(f'<circle cx="{x}" cy="{y}" r="11" fill="{c}"/>')
    s.text(x, y + 4.2, str(n), 11.5, 'middle', '700', '#fff')


def badge(x, y, tag, c):
    s.rect(x - 12, y - 9, 24, 18, COL[c], COL[c], rx=9, sw=1)
    s.text(x, y + 4.3, tag, 10.5, 'middle', '700', '#fff')


def box(x, y, w, h, title, lines=(), c='k', fill='#fff', ts=13, bs=10.6, dash=False):
    s.rect(x, y, w, h, fill, COL[c], dash, rx=7, sw=1.6)
    s.text(x + w / 2, y + 21, title, ts, 'middle', '700', COL[c])
    for i, t in enumerate(lines):
        s.text(x + w / 2, y + 40 + i * 15.5, t, bs, 'middle', fill='#333')


def slots(x, y, w, n, h=14, c='p', fill='#fff'):
    for i in range(n):
        s.rect(x, y + i * h, w, h, fill, COL[c], rx=1, sw=1.0)


# ---------------------------------------------------------------- regions
s.rect(24, 80, 1250, 596, '#f3f8fd', '#9fb6d6', rx=12)
s.text(40, 102, "用户态", 15, weight='700', fill='#2a4a7a')
s.rect(24, 690, 1250, 330, '#f8f3fb', COL['p'], rx=12, sw=1.2)
s.text(40, 712, "内核态 kernel/drivers/video/win32k.c（全系统一份）", 15, weight='700', fill=COL['p'])
letter(470, 712, "d")
s.rect(24, 1034, 1250, 150, '#fbfbfb', '#c9ced6', rx=12)
s.text(40, 1056, "驱动和设备", 15, weight='700', fill='#333')

# ---------------------------------------------------------------- the application (process)
PX, PY, PW, PH = 290, 116, 640, 470
s.rect(PX, PY, PW, PH, '#efe9f7', '#6b5a8e', True, rx=10, sw=1.8)
s.text(PX + 14, PY + 22, "应用程序（进程 /bin/explorer，tgid）", 14, weight='700', fill='#4a3a6e')
letter(PX + 300, PY + 22, "e")

s.rect(PX + 20, PY + 40, 200, 330, '#e3ecfb', BLUE, rx=8, sw=1.8)
s.text(PX + 120, PY + 64, "主线程（唯一 UI 线程）", 13.5, 'middle', '700', BLUE)
letter(PX + 120, PY + 86, "g")
s.lines(PX + 34, PY + 110, ["拥有 A、B、C（D 属于 calc）", "一个进程只能有一个 UI", "线程：kq 按进程", "",
                            "explorer 只有这一个线程；", "Desktop、Taskbar 也是它的"], 10.6, 16, fill='#333')
s.rect(PX + 32, PY + 232, 176, 124, '#fbe3dc', '#c0705a', rx=6, sw=1.4)
s.text(PX + 120, PY + 252, "消息循环", 13, 'middle', '700', '#8a3b25')
letter(PX + 196, PY + 252, "h")
s.lines(PX + 40, PY + 272, ["`while(GetMessage(&m,0,0,0)", "`      > 0)", "`  DispatchMessage(&m);", ""], 10.4, 15.5, fill='#222')
s.text(PX + 40, PY + 334, "没有 TranslateMessage：", 10.2, fill='#8a3b25')
s.text(PX + 40, PY + 348, "WM_CHAR 由内核直接给", 10.2, fill='#8a3b25')

# windows a: the same A / B / C / D roles as the Windows figure
WX = PX + 330
WIN = [("A Exploring - /", "子控件：STATIC · EDIT · BUTTON · LISTBOX", 'b', PY + 52, False),
       ("D Calculator", "calc 进程的，不进这个循环", 'k', PY + 132, True),
       ("B 消息框 About xv6", "MessageBox 建的；子控件：BUTTON OK", 'o', PY + 232, False),
       ("C Start 菜单", "TrackPopupMenu 建的顶层窗口", 'k', PY + 312, False)]
for name, sub, c, y, dash in WIN:
    fill = {'b': '#e6f1fb', 'o': '#fdf0e2', 'k': '#f3f3f3'}[c]
    s.rect(WX, y, 230, 58, fill, COL[c], dash, rx=6, sw=1.8)
    s.text(WX + 115, y + 24, name, 13, 'middle', '700', COL[c])
    s.text(WX + 115, y + 43, sub, 9.8, 'middle', fill='#444')
    letter(WX + 246, y + 8, "a")
BUSX = WX - 40
s.add(f'<path d="M{PX + 208},{PY + 300} L{BUSX},{PY + 300}" stroke="#222" stroke-width="1.6" fill="none"/>')
s.add(f'<path d="M{BUSX},{PY + 81} L{BUSX},{PY + 341}" stroke="#222" stroke-width="1.6" fill="none"/>')
for name, sub, c, y, dash in WIN:
    if not dash:
        s.arrow([(BUSX, y + 29), (WX - 3, y + 29)], 'k', sw=1.6)
step(BUSX - 18, PY + 210, 6)
s.text(BUSX - 4, PY + 232, "Dispatch", 9.6, 'end', fill='#555')
s.text(BUSX - 4, PY + 244, "按 hwnd", 9.6, 'end', fill='#555')

# other threads k
s.rect(PX + 20, PY + 392, 600, 62, '#fff', '#6b5a8e', rx=6, sw=1.4)
s.text(PX + 34, PY + 414, "其它线程：explorer 没有。例：windemo 的 term_thread（clone 出来）不能拥有窗口，", 11, fill='#333')
s.text(PX + 34, PY + 434, "term_thread：PostMessage(hwnd 顶层, …) / InvalidateRect(hwnd)", 11, fill='#333', mono=True)
letter(PX + 604, PY + 414, "k")

# window classes b + WndProc c  (registered in the library, per process)
CX = 1000
CLS = [("窗口类 \"Explorer\"", "explorer.c 用 RegisterClass 注册", "ExplorerProc（explorer.c 里）", 'b', PY + 52),
       ("窗口类 \"#msgbox\"", "WinInit 里库自己注册", "MsgBoxProc（user/win32.c）", 'o', PY + 196),
       ("窗口类 \"#menu\"", "WinInit 里库自己注册", "MenuProc（user/win32.c）", 'k', PY + 290)]
WPY = {}
for title, sub, wp, c, y in CLS:
    fill = {'b': '#e6f1fb', 'o': '#fdf0e2', 'k': '#f3f3f3'}[c]
    s.rect(CX, y, 250, 44, fill, COL[c], rx=6, sw=1.8)
    s.text(CX + 125, y + 18, title, 12, 'middle', '700', COL[c])
    s.text(CX + 125, y + 35, sub, 10, 'middle', fill='#444')
    letter(CX - 10, y + 14, "b")
    s.rect(CX, y + 50, 250, 30, '#fff', COL[c], rx=6, sw=1.8)
    s.text(CX + 125, y + 70, wp, 10.6, 'middle', '700', COL[c])
    letter(CX - 10, y + 70, "c")
    WPY[c] = y + 65
jx = WX + 262 + 18
s.add(f'<path d="M{WX + 230},{PY + 81} L{jx},{PY + 81}" stroke="{COL["b"]}" stroke-width="1.6" fill="none"/>')
s.add(f'<path d="M{jx},{PY + 81} L{jx},{WPY["b"]}" stroke="{COL["b"]}" stroke-width="1.6" fill="none"/>')
s.arrow([(jx, WPY['b']), (CX - 22, WPY['b'])], 'b', sw=1.6)
step(jx + 14, PY + 100, 7)
s.arrow([(WX + 230, PY + 261), (jx, PY + 261), (jx, WPY['o']), (CX - 22, WPY['o'])], 'o', sw=1.6)
s.arrow([(WX + 230, PY + 341), (jx + 20, PY + 341), (jx + 20, WPY['k']), (CX - 22, WPY['k'])], 'k', sw=1.6)
step(jx + 14, PY + 300, 7)
s.text(1005, PY + 144, "D 的类 Calculator → CalcProc 在 calc 里，", 10.4, fill='#555')
s.text(1005, PY + 158, "走 calc 自己的 kq 和消息循环", 10.4, fill='#555')
badge(1016, PY + 173, 'S', 'r')
s.text(1032, PY + 177, "LISTBOX → 父：SendMessage 直接调", 10.4, fill=COL['r'])

# DefWindowProc f
s.rect(1060, PY + 410, 190, 52, '#e3f6e8', COL['g'], rx=7, sw=1.8)
s.text(1155, PY + 432, "DefWindowProc", 13.5, 'middle', '700', COL['g'])
s.text(1155, PY + 450, "user/win32.c", 10.6, 'middle', fill='#333')
letter(1264, PY + 440, "f")
s.add(f'<path d="M1250,{WPY["b"]} L1264,{WPY["b"]} L1264,{PY + 394} L1200,{PY + 394}" stroke="{COL["b"]}" stroke-width="1.6" fill="none"/>')
s.add(f'<path d="M1250,{WPY["o"]} L1264,{WPY["o"]}" stroke="{COL["o"]}" stroke-width="1.6" fill="none"/>')
s.arrow([(1200, PY + 394), (1200, PY + 408)], 'b', sw=1.6)
step(1236, PY + 394, 8)

# the library n, with its local queue
s.rect(40, 596, 1220, 72, '#dfe8f6', '#5a7fb6', rx=8, sw=1.6)
s.text(56, 616, "user/win32.c（静态链接进每个程序，兼 user32 + gdi32）", 13.5, weight='700', fill='#2a4a7a')
letter(500, 616, "n")
s.text(56, 636, "GetMessage、translate()、DispatchMessage、Post/SendMessage、DefWindowProc、控件类 WndProc、", 10.6, fill='#333')
s.text(56, 652, "窗口类表、子控件的 HWND —— 全在进程里；只有顶层窗口的事经系统调用进内核", 10.6, fill='#333')
s.text(800, 616, "本地队列 queue[256]（第二级队列）", 11.5, weight='700', fill=COL['b'])
for k in range(10):
    s.rect(800 + k * 22, 624, 22, 18, '#fff', COL['b'], rx=1, sw=1.1)
s.text(1026, 638, "← 6a translate()", 10, fill=COL['b'])
s.text(800, 658, "子控件的消息、PostMessage 给子控件、WM_TIMER", 10, fill='#555')

# "shared memory" q: there is none
s.rect(60, 210, 180, 230, '#ffffff', '#999', True, rx=8, sw=1.6)
s.text(150, 236, "没有共享内存", 14, 'middle', '700', '#666')
letter(150, 200, "q")
s.lines(72, 262, ["内核不把窗口表映射", "给用户态", "", "子控件的 HWND 就是", "库里的结构体，直接读", "",
                  "要内核窗口的信息：", "KwndGetInfo 系统调用"], 10.6, 16, fill='#333')

# ---------------------------------------------------------------- kernel
s.rect(60, 736, 180, 270, '#fff', COL['p'], rx=8, sw=1.6)
s.text(150, 758, "raw[] 环", 13.5, 'middle', '700', COL['p'])
letter(212, 758, "l")
s.text(150, 775, "≈ 系统消息队列（RAWQ 条）", 10, 'middle', fill='#555')
slots(80, 786, 140, 6, h=15, c='p', fill='#f3eaf8')
s.lines(72, 892, ["input_work（工作队列）", "≈ RIT，逐条取出：", "鼠标：capture，否则", "  window_at，只到顶层",
                  "键盘：菜单窗口，否则", "  active 窗口", "键码 → KEYDOWN + CHAR"], 10.2, 15, fill='#333')
badge(222, 984, 'T', 'b')

JX, JY = 330, 736
s.rect(JX, JY, 330, 270, '#fff', COL['p'], rx=8, sw=1.6)
s.text(JX + 165, JY + 22, "kq：每个进程一条消息队列", 13.5, 'middle', '700', COL['p'])
letter(JX + 312, JY + 22, "j")
s.text(JX + 165, JY + 39, "queues[16]，按 tgid 找；每条一个环，128 条", 10, 'middle', fill='#555')
RX0 = JX + 14
for row, (name, c) in enumerate((("explorer", 'p'), ("calc", 'o'))):
    y = JY + 50 + row * 32
    s.text(RX0 + 182, y + 16, name, 11, weight='700', fill=COL[c])
    for k in range(8):
        s.rect(RX0 + k * 22, y, 22, 22, '#fff', COL[c], rx=1, sw=1.1)
s.text(JX + 14, JY + 130, "其余 14 槽空着：进程第一次 GetMessage 或", 10.4, fill='#555')
s.text(JX + 14, JY + 145, "第一次被投消息时占一槽，退出时放回", 10.4, fill='#555')
s.lines(JX + 14, JY + 166, ["← 4 输入（MOUSEMOVE 同窗口合并；满了丢）",
                            "← P W32_POST；内核的 ACTIVATE、CLOSE …",
                            "不分 Sent / Posted / 输入，只有一条环",
                            "upd 非空 ≈ QS_PAINT：不占槽，队列空时合成",
                            "没有 Sent 队列：没有跨进程 SendMessage"], 10.4, 16, fill='#333')

# 4: raw[] -> the owner's ring (explorer for A/B/C, calc for D)
s.arrow([(240, JY + 61), (RX0 - 3, JY + 61)], 'p', sw=1.8)
s.arrow([(240, JY + 93), (RX0 - 3, JY + 93)], 'o', sw=1.8)
step(285, JY + 77, 4, COL['p'])
s.text(285, JY + 122, "post_to", 10, 'middle', fill=COL['p'])
s.text(285, JY + 136, "(owner)", 9.6, 'middle', fill=COL['p'])
letter(285, JY + 156, "m")
s.text(285, JY + 172, "w32_msg", 9.6, 'middle', fill='#555')
# 5: explorer's GetMessage <- its ring
s.arrow([(JX + 150, JY + 50), (JX + 150, 500), (PX + 120, 500), (PX + 120, PY + 358)], 'k', sw=1.8)
step(656, 682, 5)
s.text(672, 686, "GetMessage：本地队列 → 定时器 → W32_GETMSG 取自己的 kq（空了看 upd 合成 PAINT，否则 sleep）", 10.4, fill='#222')
# calc's ring -> calc's own message loop
CRX = RX0 + 8 * 22 + 36
s.arrow([(CRX, JY + 93), (630, JY + 93), (630, 590), (265, 590), (265, 516), (243, 516)], 'o', sw=1.6)
step(630, 640, 5, COL['o'])

# calc process (another tgid): its own loop, owns D
s.rect(60, 456, 180, 120, '#fdf0e2', COL['o'], True, rx=8, sw=1.6)
s.text(150, 478, "calc 进程（另一个 tgid）", 12, 'middle', '700', COL['o'])
s.lines(72, 500, ["主线程自己的消息循环：", "GetMessage 取 calc 的 kq", "→ DispatchMessage", "→ D Calculator 的 CalcProc", "（calc.c）"], 10.4, 15, fill='#333')

TX = 700
s.rect(TX, 736, 560, 270, '#fff', COL['p'], rx=8, sw=1.6)
s.text(TX + 14, 758, "wins[32]：内核窗口表 · 怎么找到目标窗口", 13.5, weight='700', fill=COL['p'])
# left column: the table and z[]
s.text(TX + 14, 780, "只有顶层窗口；z[] 记 Z 序，从下到上：", 10.4, weight='600', fill='#333')
ZS = [("Desktop", 'k'), ("A", 'b'), ("D", 'o'), ("B", 'o'), ("C", 'k'), ("Taskbar", 'k')]
zx = TX + 14
for n, c in ZS:
    w = 46 if len(n) > 1 else 30
    s.rect(zx, 788, w, 20, '#f6f0fa', COL['p'], rx=2, sw=1.1)
    s.text(zx + w / 2, 802, n, 10, 'middle', '600', '#333')
    zx += w + 2
s.text(zx + 4, 802, "→ 上", 10, fill='#555')
s.lines(TX + 14, 826, ["每项 kwnd：gen、owner（tgid）、style、",
                       "  rc（屏幕坐标）、upd、back / surf",
                       "hwnd = gen << 8 | (下标 + 1)",
                       "index_of(h)：低 8 位 − 1 → wins[i]，",
                       "  再比对 gen（旧 hwnd 用不上新窗口）",
                       "",
                       "子控件不在这里：在库里的 struct window",
                       "  树（parent / child / next）；顶层",
                       "  窗口的 khwnd = 内核的 hwnd，库用",
                       "  by_khwnd 把内核消息对回自己的树"], 10.2, 15, fill='#333')
s.add(f'<line x1="{TX + 278}" y1="770" x2="{TX + 278}" y2="996" stroke="#d9c8e6" stroke-width="1.2"/>')
# right column: how the target is found
R0 = TX + 290
FIND = [("① 已有 hwnd（W32_POST、INVALIDATE）", ["index_of → wins[i] → owner", "→ queue_of(owner) → 那个进程的 kq"]),
        ("② 鼠标（input_work，第 4 步）", ["有 capture → 就是它", "开着菜单且点在外面 → 只给菜单 CANCEL",
                                       "否则 window_at：z[] 从上往下，第一个", "  可见、没最小化、rc 含光标的",
                                       "→ post_win，坐标换成窗口内的", "库里 deepest_child 再找子控件"]),
        ("③ 键盘（key）", ["menu_window()：开着的菜单", "否则 active（激活的窗口）", "库里再交给焦点控件 focus"])]
yy = 780
for head, ls in FIND:
    s.text(R0, yy, head, 10.6, weight='700', fill=COL['p'])
    yy += 16
    for l in ls:
        s.text(R0 + 8, yy, l, 10.2, fill='#333')
        yy += 15
    yy += 5
s.arrow([(TX, 797), (JX + 333, 797)], 'g', sw=1.6)
badge(TX - 20, 785, 'P', 'g')
s.arrow([(PX + 520, PY + 454), (PX + 520, 588), (TX + 150, 588), (TX + 150, 733)], 'g', sw=1.6)
badge(PX + 520, 576, 'P', 'g')

# ---------------------------------------------------------------- drivers p and devices
DRV = [("USB 键盘", "usbkbd → input core", 60), ("USB 鼠标", "usbmouse → input core", 260), ("EHCI / hub", "中断、枚举设备", 460)]
for n, sub, x in DRV:
    s.rect(x, 1070, 180, 52, '#fde3e3', '#d26a6a', rx=6, sw=1.6)
    s.text(x + 90, 1092, n, 13, 'middle', '700', '#a33')
    s.text(x + 90, 1110, sub, 10.2, 'middle', fill='#555')
    if x == 60:
        s.arrow([(x + 90, 1070), (x + 90, 1008)], 'k', sw=1.6)
    else:
        s.add(f'<path d="M{x + 90},1070 L{x + 90},1050 L200,1050" stroke="#222" stroke-width="1.5" fill="none"/>')
s.arrow([(200, 1050), (200, 1008)], 'k', sw=1.6)
letter(660, 1100, "p")
step(176, 1030, 2)
s.text(212, 1034, "win32k_input_event：只入 raw[]，queue_work", 10, fill='#555')
for n, x in (("键盘", 60), ("鼠标", 260)):
    s.rect(x + 40, 1140, 100, 34, '#fff', '#555', rx=6, sw=1.4)
    s.text(x + 90, 1162, n, 12, 'middle', '700', '#444')
    s.arrow([(x + 90, 1140), (x + 90, 1124)], 'k', sw=1.4)
step(420, 1157, 1)
step(130, 860, 3, COL['p'])

# ---------------------------------------------------------------- legend
LX0 = 1292
s.rect(LX0, 80, W - 24 - LX0, 1104, '#fff', '#c9ced6', rx=12)
s.text(LX0 + 16, 106, "部件（a–q，和 Windows 图一一对应）", 15, weight='700', fill='#333')
LEG = [("a", "窗口：A Exploring，B 消息框，C Start 菜单（explorer 主线程的）；D Calculator 属于 calc 进程。都是顶层窗口，内核有 hwnd"),
       ("b", "窗口类：RegisterClass 记进库里的 classes[]，内核不知道"),
       ("c", "窗口过程：ExplorerProc、MsgBoxProc、MenuProc"),
       ("d", "xv6 内核里的 win32k.c（全系统一份）"),
       ("e", "应用程序 = 进程（tgid）"),
       ("f", "DefWindowProc：在 user/win32.c"),
       ("g", "主线程：唯一能拥有窗口、跑消息循环的线程"),
       ("h", "消息循环：GetMessage → DispatchMessage"),
       ("j", "kq：每进程一个环（128 条），在内核里"),
       ("k", "其它线程：不能拥有窗口，只能 PostMessage / InvalidateRect"),
       ("l", "raw[]：input 核心送来的原始事件"),
       ("m", "消息 struct w32_msg {hwnd, message, wparam, lparam}"),
       ("n", "user/win32.c：静态链接的库，没有 DLL"),
       ("p", "USB 输入驱动"),
       ("q", "没有共享内存：子控件、窗口类都只在库里")]
y = 134
for k, t in LEG:
    s.text(LX0 + 26, y, k, 14, 'middle', '700', BLUE)
    ls = wrap(t, W - 24 - LX0 - 76)
    for i, l in enumerate(ls):
        s.text(LX0 + 44, y + i * 16, l, 11, fill='#333')
    y += 16 * len(ls) + 8
y += 8
s.text(LX0 + 16, y, "一次按键 / 点击（1–8）", 15, weight='700', fill='#333')
y += 26
STEPS = [("1", "按键或点击 → USB 中断 → usbkbd / usbmouse → input 核心"),
         ("2", "win32k_input_event：只放进 raw[]，queue_work 叫醒 input_work"),
         ("3", "raw[] 环（≈ 系统消息队列）"),
         ("4", "input_work 选目标顶层窗口，post_to 进它所属进程的 kq，kick 唤醒"),
         ("5", "GetMessage 经 W32_GETMSG 取一条（kq 空且 upd 非空 → 合成 PAINT）"),
         ("6", "translate()：找最深的子控件或焦点控件，进本地队列，再 DispatchMessage 按 hwnd 分"),
         ("7", "调这个窗口的类的 proc（hwnd->proc）"),
         ("8", "proc 不处理的 → DefWindowProc")]
for n, t in STEPS:
    step(LX0 + 26, y - 4, n)
    ls = wrap(t, W - 24 - LX0 - 76)
    for i, l in enumerate(ls):
        s.text(LX0 + 44, y + i * 16, l, 11, fill='#333')
    y += 16 * len(ls) + 10
y += 8
s.text(LX0 + 16, y, "另外三条路（P / S / T）", 15, weight='700', fill='#333')
y += 26
PST = [("P", 'g', "PostMessage：顶层窗口 → W32_POST 进 owner 进程的 kq；子控件 → 本地队列。都立刻返回"),
       ("S", 'r', "SendMessage：只能在进程内，直接调 hwnd->proc，返回结果；没有跨进程 Send，也没有 Sent 队列"),
       ("T", 'b', "没有 TranslateMessage：内核 key() 按 keymap / shiftmap 同时投 KEYDOWN 和 CHAR")]
for tag, c, t in PST:
    badge(LX0 + 26, y - 4, tag, c)
    ls = wrap(t, W - 24 - LX0 - 76)
    for i, l in enumerate(ls):
        s.text(LX0 + 44, y + i * 16, l, 11, fill='#333')
    y += 16 * len(ls) + 12
y += 4
s.text(LX0 + 16, y, "和 Windows 不同的地方", 15, weight='700', fill='#333')
y += 22
for t in ("队列按进程，不按线程：一个进程只能有一个 UI 线程",
          "两级查找：内核只管顶层窗口（wins[]），子控件由库的 deepest_child / focus 找",
          "SendMessage 只在进程内，直接函数调用，没有 Sent 队列",
          "窗口类在库里，每进程一份"):
    ls = wrap("• " + t, W - 24 - LX0 - 60)
    for i, l in enumerate(ls):
        s.text(LX0 + 26, y + i * 15, l, 10.8, fill='#333')
    y += 15 * len(ls) + 4

# ---------------------------------------------------------------- one mouse click, in order
def click_band(y0, title, steps, note):
    s.rect(24, y0, W - 48, 150, '#fbfaf6', '#c9b98a', rx=12, sw=1.2)
    s.text(40, y0 + 24, title, 15, weight='700', fill='#5a4a1a')
    s.text(W - 40, y0 + 24, note, 11, 'end', fill='#555')
    n = len(steps)
    gap = 30
    bw = (W - 48 - 32 - gap * (n - 1)) / n
    for i, (head, lines, tag) in enumerate(steps):
        x = 40 + i * (bw + gap)
        y = y0 + 40
        hi = tag is not None
        s.rect(x, y, bw, 98, '#f6f0fa' if hi else '#fff', COL['p'] if hi else '#999', rx=8, sw=1.6 if hi else 1.2)
        s.add(f'<circle cx="{x + 16}" cy="{y + 18}" r="11" fill="#5a4a1a"/>')
        s.text(x + 16, y + 22.2, str(i + 1), 11.5, 'middle', '700', '#fff')
        s.text(x + 34, y + 23, head, 12.5, weight='700', fill='#222')
        for k, l in enumerate(lines):
            s.text(x + 12, y + 44 + k * 15, l, 10.4, fill='#333')
        if hi:
            s.rect(x + bw - 86, y + 8, 78, 18, COL['p'], COL['p'], rx=9, sw=1)
            s.text(x + bw - 47, y + 21, tag, 10, 'middle', '700', '#fff')
        if i < n - 1:
            s.arrow([(x + bw + 2, y + 49), (x + bw + gap - 3, y + 49)], 'k', sw=1.8)

click_band(1200, "一次鼠标点击的顺序：内核找顶层窗口，库找子控件，中间走 kq",
           [("input_work：window_at", ["从 raw[] 取事件；capture，否则", "沿 z[] 从上往下查 wins[]", "→ 顶层窗口 i → owner（tgid）"], "查 wins[]"),
            ("post_to(owner) 进 kq", ["坐标换成窗口内的；hwnd 已填好", "MOUSEMOVE 同窗口合并", "kick 唤醒睡在 GETMSG 里的进程"], None),
            ("GetMessage：W32_GETMSG", ["kq 取出一条 w32_msg 回到库里", "（kq 空且 upd 非空 → 合成 PAINT）", "只取不调 proc"], None),
            ("translate()", ["by_khwnd：内核 hwnd → 库里顶层窗口", "deepest_child 按坐标找子控件", "→ post_local 进本地队列"], "查库里的树"),
            ("DispatchMessage", ["m->hwnd->proc(...)", "例：LISTBOX → ListBoxProc，", "顶层 → ExplorerProc / CalcProc"], None)],
           "没有 TranslateMessage：第 4 步是库的 translate()，不是译键盘")

# ---------------------------------------------------------------- where messages come from
def sources_band(y0, title, cols, foot):
    n = len(cols)
    gap = 18
    bw = (W - 48 - 32 - gap * (n - 1)) / n
    laid, hmax = [], 0
    for head, c, items in cols:
        rows = []
        for src, detail in items:
            rows.append(('h', src))
            for l in wrap(detail, bw - 34, 10.4):
                rows.append(('d', l))
            rows.append(('g', ''))
        h = 34 + sum(17 if k == 'h' else 15 if k == 'd' else 5 for k, _ in rows) + 6
        laid.append((head, c, rows))
        hmax = max(hmax, h)
    fl = wrap(foot, W - 48 - 40, 11)
    total = 40 + hmax + 14 + len(fl) * 16 + 12
    s.rect(24, y0, W - 48, total, '#f7fbf8', '#8fbf9f', rx=12, sw=1.2)
    s.text(40, y0 + 24, title, 15, weight='700', fill='#1f5a33')
    for i, (head, c, rows) in enumerate(laid):
        x = 40 + i * (bw + gap)
        y = y0 + 38
        s.rect(x, y, bw, hmax, '#fff', COL[c], rx=8, sw=1.6)
        s.rect(x, y, bw, 26, COL[c], COL[c], rx=8, sw=1)
        s.rect(x, y + 14, bw, 12, COL[c], COL[c], rx=0, sw=0)
        s.text(x + 12, y + 18, head, 12.5, weight='700', fill='#fff')
        yy = y + 46
        for k, t in rows:
            if k == 'h':
                s.text(x + 12, yy, "← " + t, 11, weight='700', fill=COL[c])
                yy += 17
            elif k == 'd':
                s.text(x + 26, yy, t, 10.4, fill='#333')
                yy += 15
            else:
                yy += 5
    fy = y0 + 38 + hmax + 22
    for i, l in enumerate(fl):
        s.text(40, fy + i * 16, l, 11, fill='#1f5a33', weight='600' if i == 0 else '400')
    s.h = int(y0 + total + 16)

# ---------------------------------------------------------------- after the WndProc: the display framework
LAYER = {'u': ('用户态', '#2a62c9', '#eef4fd'), 'k': ('内核', '#8e44ad', '#f6f0fa'),
         'g': ('GPU / 显示', '#c0392b', '#fdf0ee'), 'h': ('硬件', '#555555', '#f3f3f3')}


def display_band(y0, title, steps, note):
    n = len(steps)
    gap = 22
    bw = (W - 48 - 32 - gap * (n - 1)) / n
    laid, hmax = [], 0
    for head, detail, layer in steps:
        ls = wrap(detail, bw - 34, 10.2)
        laid.append((head, ls, layer))
        hmax = max(hmax, 50 + len(ls) * 14 + 8)
    total = 40 + hmax + 30
    s.rect(24, y0, W - 48, total, '#f8f7fc', '#a99bd0', rx=12, sw=1.2)
    s.text(40, y0 + 24, title, 15, weight='700', fill='#3d2f73')
    lx = W - 40
    used = {st[2] for st in steps}
    for key in [k for k in ('h', 'g', 'k', 'u') if k in used]:
        name, c, f = LAYER[key]
        w = tw(name, 10.4) + 20
        lx -= w + 6
        s.rect(lx, y0 + 11, w, 18, f, c, rx=9, sw=1.1)
        s.text(lx + w / 2, y0 + 24, name, 10.4, 'middle', '700', c)
    for i, (head, ls, layer) in enumerate(laid):
        name, c, f = LAYER[layer]
        x = 40 + i * (bw + gap)
        y = y0 + 38
        s.rect(x, y, bw, hmax, f, c, rx=8, sw=1.6)
        s.add(f'<circle cx="{x + 15}" cy="{y + 17}" r="10" fill="{c}"/>')
        s.text(x + 15, y + 21, chr(0x41 + i), 11, 'middle', '700', '#fff')
        s.text(x + 31, y + 21, head, 11.6, weight='700', fill='#222')
        s.text(x + bw - 8, y + 38, name, 9.4, 'end', fill=c)
        for k, l in enumerate(ls):
            s.text(x + 10, y + 56 + k * 14, l, 10.2, fill='#333')
        if i < n - 1:
            s.arrow([(x + bw + 2, y + hmax / 2), (x + bw + gap - 3, y + hmax / 2)], 'k', sw=1.8)
    s.text(40, y0 + 38 + hmax + 20, note, 11, fill='#3d2f73')
    return y0 + total

DY = display_band(1366, "接着第 5 步：proc 之后就是显示框架（PAINT → batch → back → surf → shadow → KMS slot → 翻页）", [
    ("proc 改数据", "例：ExplorerProc 换目录、填 LISTBOX；InvalidateRect → W32_INVALIDATE：upd ∪= r，kick，不排消息", 'u'),
    ("合成 PAINT", "kq 空且 upd 非空时 sys_getmsg 合成 W32M_PAINT；多次失效只画一次", 'k'),
    ("BeginPaint", "paint_toplevel → W32_BEGINPAINT：拿 upd 作 painting 区，upd 清空", 'k'),
    ("paint_tree + GDI", "库给窗口和每个子控件发 WM_PAINT；FillRect / TextOut 只记进 batch[16 KiB]", 'u'),
    ("W32_GDI", "batch_flush：内核把命令光栅化进窗口的 back 表面（只有 GDI 写 back）", 'k'),
    ("W32_ENDPAINT", "painting 区 back → surf（合成器只读 surf）；compose 按 z[] 把交集块拷进缓存的 shadow，记 damage", 'k'),
    ("present_fn", "内核 DRM 客户端：damage 从 shadow 拷进不在屏上的 KMS slot，vblank 翻页", 'k'),
    ("FIMD 扫描", "window 0 读 slot → RGB 并口 → S70 面板；鼠标是 FIMD window 4 硬件光标", 'h')],
    "进程只能经系统调用写自己窗口的 back，没有表面指针；子控件也画进同一个 back。没有 GPU：合成和光栅化都由 CPU 在内核里做。")

# ---------------------------------------------------------------- step F in detail: surf -> shadow
def compose_panel(y0):
    H0 = 320

    def lines(x, y, ls, size, dy, **kw):
        for n, l in enumerate(ls):
            ind = len(l) - len(l.lstrip(' '))
            s.text(x + ind * size * 0.5, y + n * dy, l.lstrip(' '), size, **kw)

    s.rect(24, y0, W - 48, H0, '#fbf9f2', '#c9b98a', rx=12, sw=1.2)
    s.text(40, y0 + 24, "F 细看：surf → shadow 的两条路（kernel/drivers/video/win32k.c），再由 G 送上屏", 15, weight='700', fill='#5a4a1a')
    s.text(W - 40, y0 + 24, "像素地址：shadow + y·屏宽 + x  ←  surf + (y − rc.top)·sw + (x − rc.left)", 11, 'end', fill='#555', mono=True)
    CW = (W - 48 - 32 - 2 * 20) / 3
    X1, X2, X3 = 40, 40 + CW + 20, 40 + 2 * (CW + 20)
    Y = y0 + 40
    for x, t, c in ((X1, "① EndPaint → window_to_screen(i, r)：只拷没被盖住的块", 'b'),
                    (X2, "② compose(s)：画家算法，整块重合成", 'p'),
                    (X3, "③ shadow → KMS slot（present_fn，第 G 步）", 'r')):
        s.rect(x, Y, CW, H0 - 52, '#fff', COL[c], rx=8, sw=1.6)
        s.text(x + 12, Y + 20, t, 12, weight='700', fill=COL[c])

    # ---- ① picture: window i repaints s; window j above covers part of it
    ox, oy, k = X1 + 14, Y + 34, 1.0
    s.rect(ox, oy, 210, 130, '#f4f4f4', '#999', rx=2, sw=1)
    s.text(ox + 4, oy + 12, "shadow（整屏）", 9.4, fill='#777')
    s.rect(ox + 14, oy + 22, 140, 100, '#e6f1fb', COL['b'], rx=2, sw=1.4)
    s.text(ox + 18, oy + 34, "窗口 i 的 rc", 9.4, fill=COL['b'])
    # s = (40,40)-(140,112) ; j = (100,14)-(200,78)  -> hidden (100,40)-(140,78)
    sx0, sy0, sx1, sy1 = ox + 34, oy + 42, ox + 140, oy + 114
    jx0, jy0, jx1, jy1 = ox + 104, oy + 16, ox + 202, oy + 80
    s.rect(sx0, sy0, jx0 - sx0, jy1 - sy0, '#d6f0dc', COL['g'], rx=0, sw=1.2)          # left piece
    s.rect(sx0, jy1, sx1 - sx0, sy1 - jy1, '#d6f0dc', COL['g'], rx=0, sw=1.2)          # bottom piece
    s.add(f'<rect x="{sx0}" y="{sy0}" width="{sx1 - sx0}" height="{sy1 - sy0}" fill="none" stroke="{COL["o"]}" stroke-width="1.6" stroke-dasharray="5 3"/>')
    s.rect(jx0, jy0, jx1 - jx0, jy1 - jy0, '#e2e2e2', '#666', rx=2, sw=1.4)            # window j above
    s.text((jx0 + jx1) / 2, jy0 + 16, "上面的窗口 j", 9.6, 'middle', '700', '#444')
    s.text((jx0 + jx1) / 2, jy0 + 32, "（盖住的部分不拷）", 9, 'middle', fill='#666')
    s.text(sx0 + 4, sy0 + 13, "块 1", 9.6, fill=COL['g'], weight='700')
    s.text(sx0 + 4, sy1 - 6, "块 2", 9.6, fill=COL['g'], weight='700')
    s.text(ox + 4, oy + 146, "虚线 = 重画区 s；绿 = 实际拷的块", 9.4, fill='#555')
    lines(X1 + 236, Y + 44, ["1. s = r ∩ wins[i].rc ∩ 屏幕",
                              "2. z[] 里 i 之上每个可见窗口 j：",
                              "   每块减去 wins[j].rc，",
                              "   切成上 / 下 / 左 / 右最多 4 块",
                              "3. 超过 32 块太碎 → 退回 compose(s)",
                              "4. 每块逐行 memmove surf → shadow",
                              "   （i 在这些块上就是最上层）",
                              "5. shadow_to_fb(块)：damage ∪= 块，",
                              "   queue_present 叫醒 present_fn"], 10.2, 15.5, fill='#333')
    s.text(X1 + 12, Y + H0 - 64, "被盖住的部分一个像素都不拷：后面的窗口重画不花屏幕代价。", 10.2, fill=COL['b'])

    # ---- ② compose: background, then z[] bottom to top
    LAY = [("背景色 desktop_pixel", '#f3f3f3', '#999'), ("z[0] Desktop（WS_BOTTOM）", '#eef4fd', COL['b']),
           ("z[1] A Exploring", '#eef4fd', COL['b']), ("z[2] D Calculator", '#fdf0e2', COL['o']),
           ("…", '#fff', '#bbb'), ("z[nz−1] Taskbar（TOPMOST）", '#f3f3f3', '#777')]
    lx, ly = X2 + 14, Y + 40
    for n, (t, f, c) in enumerate(reversed(LAY)):
        yy = ly + n * 24
        s.rect(lx + n * 6, yy, 190, 20, f, c, rx=3, sw=1.2)
        s.text(lx + n * 6 + 8, yy + 14, t, 9.6, fill='#333')
    s.arrow([(lx + 232, ly + 6 * 24 - 6), (lx + 232, ly + 4)], 'p', sw=1.4)
    s.text(lx + 238, ly + 76, "先下后上", 9.6, fill=COL['p'])
    s.text(lx + 238, ly + 90, "后画盖先画", 9.6, fill=COL['p'])
    lines(X2 + 14, Y + 196, ["1. s ∩ 屏幕；s 里先全填背景色",
                              "2. z[0..nz−1]：跳过隐藏、最小化、还没画过的",
                              "3. r = s ∩ rc；r 为空就跳过（板上 0x28400000",
                              "   的死机：左右不相交时宽度为负 → memmove 4 GiB）"], 10.2, 15, fill='#333')
    lines(X2 + 312, Y + 44, ["谁调它：", "• 窗口移动、改大小：", "  compose(旧位置)、compose(新位置)",
                              "• 关闭、最小化：damage_screen", "• 置顶：compose(新 rc)", "• 会话开始：compose(整屏)",
                              "• ① 里块太碎时", "", "4. 逐行 memmove 交集", "5. shadow_to_fb(s)"], 10.2, 15.2, fill='#333')

    # ---- ③ shadow -> the off-screen KMS slot -> flip
    bx, by = X3 + 14, Y + 40
    s.rect(bx, by, 120, 56, '#f6f0fa', COL['p'], rx=4, sw=1.4)
    s.text(bx + 60, by + 22, "shadow", 11, 'middle', '700', COL['p'])
    s.text(bx + 60, by + 40, "缓存的 RAM", 9.6, 'middle', fill='#555')
    s.rect(bx + 260, by - 6, 140, 40, '#fdf0ee', COL['r'], rx=4, sw=1.4)
    s.text(bx + 330, by + 12, "slot b = 1 − front", 10.4, 'middle', '700', COL['r'])
    s.text(bx + 330, by + 27, "不在屏上，不可缓存", 9.4, 'middle', fill='#555')
    s.rect(bx + 260, by + 46, 140, 40, '#fff', '#999', rx=4, sw=1.4)
    s.text(bx + 330, by + 64, "slot front", 10.4, 'middle', '700', '#555')
    s.text(bx + 330, by + 79, "FIMD 正在扫描", 9.4, 'middle', fill='#555')
    s.arrow([(bx + 120, by + 14), (bx + 257, by + 14)], 'r', sw=1.6)
    s.text(bx + 188, by + 8, "copy_to_buffer", 9.4, 'middle', fill=COL['r'], mono=True)
    s.add(f'<path d="M{bx + 400},{by + 14} C{bx + 440},{by + 20} {bx + 440},{by + 60} {bx + 403},{by + 66}" fill="none" stroke="{COL["r"]}" stroke-width="1.4" stroke-dasharray="4 3"/>')
    s.text(bx + 444, by + 44, "vblank", 9.4, fill=COL['r'])
    s.text(bx + 444, by + 56, "翻页", 9.4, fill=COL['r'])
    lines(X3 + 14, Y + 150, ["1. reg = damage ∪ prev_damage：",
                              "   另一块 slot 落后一帧，要补上上一帧的区",
                              "2. QEMU 软件光标：先擦旧位置再画新位置",
                              "   （板上是 FIMD window 4 硬件光标，不进 slot）",
                              "3. drm_client_flip(b) 睡到 vblank → front = b；",
                              "   一帧最多一次，期间输入和系统调用照常跑",
                              "4. 翻页失败 → single_buf：直接画前台"], 10.2, 15, fill='#333')
    return y0 + H0

DY = compose_panel(DY + 16)

sources_band(DY + 16, "消息从哪来：都汇到 post_to(tgid, …) 进那个进程的 kq（只有一条环）",
    [("kq ← 输入（input_work，≈ RIT）", 'p', [
        ("button()", "LBUTTONDOWN / UP / DBLCLK、RBUTTONDOWN：capture 或 window_at 找顶层窗口"),
        ("mouse_move / 滚轮", "MOUSEMOVE（同窗口合并）、MOUSEWHEEL"),
        ("key()", "菜单窗口或 active：KEYDOWN + CHAR（内核按 keymap 造）")]),
     ("kq ← 程序的系统调用", 'g', [
        ("W32_POST（PostMessage 顶层窗口）", "index_of(hwnd) → owner → 进它的 kq；可以跨进程"),
        ("W32_POST，hwnd = 0", "进自己的 kq（≈ PostThreadMessage）"),
        ("W32_QUIT（PostQuitMessage）", "QUIT 是 kq 里的一条普通消息")]),
     ("kq ← 内核自己的窗口管理", 'o', [
        ("activate()", "旧窗口 ACTIVATE 0、新窗口 ACTIVATE 1"),
        ("标题栏关闭按钮", "CLOSE（程序自己决定 DestroyWindow）"),
        ("点到开着的菜单外面", "CANCELMODE，只给菜单"),
        ("shell_notify()", "SHELLHOOK 给任务栏：建窗、销毁、改标题、最小化（合并）")]),
     ("不进 kq", 'k', [
        ("W32_INVALIDATE（InvalidateRect）", "upd ∪= r 再 kick；kq 空且 upd 非空 → 合成 PAINT"),
        ("SetTimer", "库里的 timers[]，GetMessage 自己检查"),
        ("SendMessage", "进程内直接调 w->proc；没有跨进程 Send、没有 Sent 队列"),
        ("PostMessage 给子控件", "库里的本地 queue[256]，不进内核")])],
    "post_to：queue_of(tgid, 1) 找到或占一槽 → MOUSEMOVE / SHELLHOOK 与环尾同窗口就覆盖，否则追加（满了丢）→ kick_locked：kick++、wakeup(q)。"
    "sys_getmsg 拿着 qlk 先记 seen = kick 再查环，空就 sleep(q)；kick 变了就醒，检查和睡下之间来的消息也不会漏。")

out = sys.argv[1] if len(sys.argv) > 1 else "win32-xv6-msg-flow.svg"
with open(out, "w", encoding="utf-8") as f:
    f.write(s.svg())
