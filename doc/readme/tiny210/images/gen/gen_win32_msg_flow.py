#!/usr/bin/env python3
"""Windows message flow in the style of the classic 'Windows O/S' figure:
drivers -> system message queue -> thread message queue -> message loop ->
windows -> window class WndProc -> DefWindowProc, with the same letters
(a-q) and steps (1-8), corrected for NT (the raw input thread and the
queues live in win32k.sys) and with PostMessage / SendMessage /
TranslateMessage added (P / S / T).

  python3 gen_win32_msg_flow.py win32-msg-flow.svg
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import S, COL  # noqa: E402

W, H = 1720, 1366
s = S(W, H)
s.text(W / 2, 36, "Windows 消息从键盘 / 鼠标到 WndProc：系统消息队列 → 线程消息队列 → 消息循环 → 窗口类的 WndProc", 21, 'middle', '700')
s.text(W / 2, 60, "照经典的 Windows O/S 消息图重画：字母 a–q 是部件，数字 1–8 是一次输入的路径；"
       "按 NT 改正（RIT 和队列都在内核 win32k.sys），并加上 P = PostMessage、S = SendMessage、T = TranslateMessage",
       12.5, 'middle', fill='#555')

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
s.text(40, 712, "内核态 win32k.sys（每会话一份）", 15, weight='700', fill=COL['p'])
letter(330, 712, "d")
s.text(344, 712, "= Windows 系统这一侧", 11, fill='#555')
s.rect(24, 1034, 1250, 150, '#fbfbfb', '#c9ced6', rx=12)
s.text(40, 1056, "驱动和设备", 15, weight='700', fill='#333')

# ---------------------------------------------------------------- the application (process)
# same three-thread box as win32-windows-dwm.svg, plus the message loop (h)
PX, PY, PW, PH = 290, 116, 640, 470
s.rect(PX, PY, PW, PH, '#eef6f4', COL['g'], rx=10, sw=1.6)
s.text(PX + 14, PY + 20, "进程 explorer.exe（用户态）：窗口属于创建它的线程", 13.5, weight='700', fill=COL['g'])
letter(PX + 380, PY + 20, "e")


def chip(x, y, w, name, kids, h=70):
    s.rect(x, y, w, h, '#fffaf3', COL['o'], rx=5, sw=1.4)
    s.rect(x, y, w, 19, '#f6d9b8', COL['o'], rx=5, sw=1.1)
    s.text(x + 6, y + 14, name, 10.8, weight='700', fill='#5a2d00')
    if kids:
        s.rect(x + 8, y + 27, w - 16, 34, '#eef7f1', COL['g'], rx=3, sw=1.1)
        s.text(x + w / 2, y + 41, "子窗口", 9.8, 'middle', fill=COL['g'], weight='600')
        s.text(x + w / 2, y + 55, kids, 9.8, 'middle', fill=COL['g'])
    else:
        s.text(x + w / 2, y + h / 2 + 12, "（没有子窗口）", 9.8, 'middle', fill='#888')


def tbox(x, y, w, h, title, c):
    s.rect(x, y, w, h, '#fff', COL[c], rx=7, sw=1.6)
    s.text(x + 10, y + 20, title, 13, weight='700', fill=COL[c])


# thread 2 (top left): another UI thread, owns D
tbox(300, 156, 220, 146, "线程 2：另一个 UI 线程", 'g')
chip(310, 186, 200, "D 另一个文件夹窗口", "子窗口……")
s.lines(310, 274, ["自己的队列（内核 j 里第二份）、", "自己的循环；线程 1 卡住它照常响应"], 10.4, 15, fill='#333')
letter(504, 176, "a")
# thread 3 (bottom left): worker thread, no windows
tbox(300, 312, 220, 158, "线程 3：工作线程", 'k')
letter(504, 332, "k")
s.lines(310, 352, ["CreateThread 出来，没有窗口，", "不跑消息循环；要改界面：",
                   "`PostMessage(hwndA, WM_APP+1)", "  → 线程 1 的 Posted 队列，不等",
                   "`SendMessage(hwndA, …)", "  → Sent 队列，阻塞到处理完"], 10.2, 18, fill='#333')

# thread 1 (right): the UI thread with A / B / C and the message loop
tbox(530, 156, 390, 314, "线程 1：UI 线程", 'g')
letter(660, 176, "g")
s.text(540, 198, "它创建的顶层窗口 A、B、C →", 10.6, weight='700', fill=COL['o'])
s.lines(540, 216, ["一个 UI 线程一个消息队列、", "一个消息循环，管它所有窗口",
                   "A 的 WndProc 在 explorer.exe；", "EDIT / BUTTON / LISTBOX", "是系统类，WndProc 在 user32"], 10.4, 15.5, fill='#333')
s.rect(540, 300, 176, 124, '#fbe3dc', '#c0705a', rx=6, sw=1.4)
s.text(628, 320, "消息循环", 13, 'middle', '700', '#8a3b25')
letter(704, 320, "h")
s.lines(548, 340, ["`while(GetMessage(&m)){", "`  TranslateMessage(&m);", "`  DispatchMessage(&m);", "`}"], 10.4, 15.5, fill='#222')
s.text(548, 410, "取 → 译 → 分发", 10.4, fill='#8a3b25')
s.text(760, 424, "类：A、D = CabinetWClass", 9.8, fill='#555')
s.text(760, 439, "B = #32770 · C = #32768", 9.8, fill='#555')

CW = 150
WIN = {'A': (760, 180, 70, "A 主窗口", "EDIT·BUTTON·LISTBOX"),
       'B': (760, 266, 70, "B 对话框（A 拥有）", "EDIT · 确定 · 取消"),
       'C': (760, 352, 50, "C 弹出菜单（A 拥有）", None)}
WY = {}
for k, (x, y, h, name, kids) in WIN.items():
    chip(x, y, CW, name, kids, h)
    letter(748, y + 14, "a")
    WY[k] = y + h / 2
# 6: loop -> A, B, C (D belongs to thread 2)
BUSX = 732
s.add(f'<path d="M716,362 L{BUSX},362" stroke="#222" stroke-width="1.6" fill="none"/>')
s.add(f'<path d="M{BUSX},{WY["A"]} L{BUSX},{WY["C"]}" stroke="#222" stroke-width="1.6" fill="none"/>')
for k in WIN:
    s.arrow([(BUSX, WY[k]), (757, WY[k])], 'k', sw=1.6)
step(BUSX, 300, 6)

# window classes b + WndProc c
CX = 1000
CLS = [("窗口类 CabinetWClass", "explorer.exe 用 RegisterClass 注册", "WndProc1 = ExplorerWndProc（exe 里）", 'b', PY + 52),
       ("窗口类 #32770（对话框）", "系统预注册；DefDlgProc 再调程序的 DialogProc", "WndProc2 = DefDlgProc（user32 里）", 'o', PY + 196),
       ("窗口类 #32768（菜单）", "系统预注册", "WndProc3 = 系统的菜单窗口过程", 'k', PY + 290)]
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
# 7: windows -> their class WndProc (A and D share one)
DX7 = 950
s.add(f'<path d="M910,{WY["A"]} L{DX7},{WY["A"]}" stroke="{COL["b"]}" stroke-width="1.6" fill="none"/>')
s.add(f'<path d="M472,186 L472,146 L{DX7},146 L{DX7},{WPY["b"]}" stroke="{COL["b"]}" stroke-width="1.6" fill="none"/>')
s.arrow([(DX7, WPY['b']), (CX - 22, WPY['b'])], 'b', sw=1.6)
step(DX7 + 14, 190, 7)
s.arrow([(910, WY['B']), (965, WY['B']), (965, WPY['o']), (CX - 22, WPY['o'])], 'o', sw=1.6)
s.arrow([(910, WY['C']), (940, WY['C']), (940, WPY['k']), (CX - 22, WPY['k'])], 'k', sw=1.6)
step(955, 440, 7)
s.text(1005, PY + 150, "A 和 D 同一个类：共用一个 WndProc，", 10.4, fill='#555')
s.text(1005, PY + 165, "靠 hwnd 参数区分是哪个窗口", 10.4, fill='#555')

# DefWindowProc f
s.rect(1060, PY + 410, 190, 52, '#e3f6e8', COL['g'], rx=7, sw=1.8)
s.text(1155, PY + 432, "DefWindowProc", 13.5, 'middle', '700', COL['g'])
s.text(1155, PY + 450, "默认处理（user32 里）", 10.6, 'middle', fill='#333')
letter(1264, PY + 440, "f")
s.add(f'<path d="M1250,{WPY["b"]} L1264,{WPY["b"]} L1264,{PY + 394} L1200,{PY + 394}" stroke="{COL["b"]}" stroke-width="1.6" fill="none"/>')
s.add(f'<path d="M1250,{WPY["o"]} L1264,{WPY["o"]}" stroke="{COL["o"]}" stroke-width="1.6" fill="none"/>')
s.arrow([(1200, PY + 394), (1200, PY + 408)], 'b', sw=1.6)
step(1236, PY + 394, 8)
s.text(1010, PY + 400, "DefDlgProc 内部", 9.6, fill='#555')
s.text(1010, PY + 412, "也会调它", 9.6, fill='#555')

# USER32.DLL n
s.rect(40, 600, 1220, 60, '#dfe8f6', '#5a7fb6', rx=8, sw=1.6)
s.text(56, 622, "USER32.DLL（+ GDI32）", 14, weight='700', fill='#2a4a7a')
letter(250, 622, "n")
s.text(56, 644, "GetMessage / PeekMessage、TranslateMessage、DispatchMessage、PostMessage、SendMessage、DefWindowProc、"
       "系统类的 WndProc —— 都在进程里；要进队列的操作经系统调用进 win32k", 10.8, fill='#333')

# shared memory q
s.rect(60, 210, 180, 230, '#ffffff', '#777', rx=8, sw=1.6)
s.text(150, 236, "共享内存", 14, 'middle', '700', '#444')
letter(150, 200, "q")
s.lines(72, 262, ["win32k 把窗口树、", "窗口类信息映射成", "只读内存给每个", "GUI 进程", "", "user32 读 hwnd 的", "属性、类、WndProc", "不用进内核"], 10.6, 16, fill='#333')
s.arrow([(240, 300), (PX - 3, 300)], 'k', sw=1.4, dash=True)
s.text(265, 292, "读", 10, 'middle', fill='#555')

# ---------------------------------------------------------------- kernel
# system message queue l
s.rect(60, 736, 180, 270, '#fff', COL['p'], rx=8, sw=1.6)
s.text(150, 758, "系统消息队列", 13.5, 'middle', '700', COL['p'])
letter(222, 758, "l")
s.text(150, 775, "RIT（原始输入线程）的缓冲", 10, 'middle', fill='#555')
slots(80, 786, 140, 9, h=15, c='p', fill='#f3eaf8')
s.lines(72, 936, ["只收硬件输入", "RIT 做命中测试：", "鼠标 → 光标下的窗口", "键盘 → 焦点窗口"], 10.2, 15, fill='#333')

# thread message queue j
JX, JY = 330, 736
s.rect(JX, JY, 330, 270, '#fff', COL['p'], rx=8, sw=1.6)
s.text(JX + 165, JY + 22, "线程消息队列（每个 UI 线程一份）", 13.5, 'middle', '700', COL['p'])
letter(JX + 312, JY + 22, "j")
s.text(JX + 165, JY + 39, "THREADINFO 每线程一份；下面三条是线程 1（A、B、C）的", 10, 'middle', fill='#555')
rows = [("Sent 队列", "← S（跨线程 SendMessage）", 'r'), ("Posted 队列", "← P · T（WM_CHAR）", 'g'),
        ("输入队列", "← 4（键盘、鼠标）", 'p')]
for i, (n, src, c) in enumerate(rows):
    y = JY + 56 + i * 38
    s.text(JX + 14, y + 13, n, 11.5, weight='700', fill=COL[c])
    s.text(JX + 14, y + 27, src, 10, fill='#555')
    for k in range(6):
        s.rect(JX + 186 + k * 22, y, 22, 22, '#fff', COL[c], rx=1, sw=1.1)
s.text(JX + 14, JY + 182, "线程 2（拥有 D）：同样三条", 10.4, weight='700', fill=COL['p'])
for gx, n, c in ((JX + 14, "输入", 'p'), (JX + 120, "Posted", 'g'), (JX + 226, "Sent", 'r')):
    for k in range(3):
        s.rect(gx + k * 16, JY + 190, 16, 16, '#fff', COL[c], rx=1, sw=1.0)
    s.text(gx + 52, JY + 203, n, 10, fill=COL[c])
s.text(JX + 14, JY + 224, "QS_PAINT · QS_TIMER · QS_QUIT：只是标志位", 10.4, fill='#555')
s.text(JX + 14, JY + 241, "GetMessage 的顺序：Sent → Posted → 输入", 10.4, fill='#333', weight='600')
s.text(JX + 14, JY + 256, "→ QUIT → PAINT → TIMER", 10.4, fill='#333', weight='600')

# 4: system queue -> thread queue
s.arrow([(240, JY + 143), (JX - 3, JY + 143)], 'p', sw=1.8)
s.arrow([(240, JY + 198), (JX + 11, JY + 198)], 'p', sw=1.8)
s.text(285, JY + 192, "D 的输入", 9.6, 'middle', fill=COL['p'])
step(285, JY + 120, 4, COL['p'])
s.text(285, JY + 220, "消息 m", 10, 'middle', fill=COL['p'])
letter(285, JY + 236, "m")
# 5: message loop <- thread queue (GetMessage)
s.arrow([(JX + 150, JY), (JX + 150, 560), (628, 560), (628, 427)], 'k', sw=1.8, both=False)
step(JX + 164, 684, 5)
s.text(JX + 136, 688, "GetMessage → NtUserGetMessage 取一条（S 在这一步就被回调处理）", 10.4, 'end', fill='#222')

# window tree: what it holds and how win32k finds the target window
TX = 700
s.rect(TX, 736, 560, 270, '#fff', COL['p'], rx=8, sw=1.6)
s.text(TX + 14, 758, "窗口树（tagWND）：怎么找到目标窗口", 13.5, weight='700', fill=COL['p'])
# left column: the tree itself
s.text(TX + 14, 780, "桌面窗口（根），子窗口按 Z 序从上到下：", 10.4, weight='600', fill='#333')
TREE = [("├ C 弹出菜单", "owner = A · 线程 1"), ("├ B 对话框", "owner = A · 线程 1"),
        ("├ D 文件夹窗口", "pti = 线程 2"), ("└ A 主窗口", "pti = 线程 1"),
        ("  ├ EDIT", "子窗口，也有 hwnd"), ("  ├ BUTTON", ""), ("  └ LISTBOX", "")]
for i, (n, note) in enumerate(TREE):
    yy = 798 + i * 15
    s.text(TX + 20 + (16 if n.startswith("  ") else 0), yy, n.strip(), 10.4, fill='#222', weight='600')
    if note:
        s.text(TX + 130, yy, note, 10, fill='#666')
s.lines(TX + 14, 916, ["每个 WND：hwnd、pti（所属线程）、",
                       "  spwndParent / Child / Next / Owner、",
                       "  pcls（类）、lpfnWndProc、rcWindow、style",
                       "hwnd = 句柄表下标 + uniq 校验位",
                       "句柄表和 WND 映射成只读共享内存 q"], 10.2, 15, fill='#333')
s.add(f'<line x1="{TX + 284}" y1="770" x2="{TX + 284}" y2="996" stroke="#d9c8e6" stroke-width="1.2"/>')
# right column: three ways to find the window
R0 = TX + 298
FIND = [("① 已有 hwnd（P / S / Dispatch）", ["低 16 位查句柄表 → 比对 uniq、类型", "→ WND → pti → 那个线程的队列"]),
        ("② 鼠标（RIT，第 4 步）", ["有 capture → 就是它", "否则从桌面按 Z 序往下，取第一个",
                                  "可见、可用且含光标的顶层窗口，", "再在它的子窗口里重复 → 最深的",
                                  "（WM_NCHITTEST 回 HTTRANSPARENT", "  就跳过，接着找下一个）"]),
        ("③ 键盘", ["前台线程（gpqForeground）的", "焦点窗口 spwndFocus"])]
yy = 780
for head, ls in FIND:
    s.text(R0, yy, head, 10.6, weight='700', fill=COL['p'])
    yy += 16
    for l in ls:
        s.text(R0 + 8, yy, l, 10.2, fill='#333')
        yy += 15
    yy += 6
s.arrow([(TX, 841), (JX + 333, 841)], 'g', sw=1.6)
badge(TX - 20, 829, 'P', 'g')
s.arrow([(TX, 803), (JX + 333, 803)], 'r', sw=1.6)
badge(TX - 20, 791, 'S', 'r')

# P / S from thread 3 down into win32k
s.arrow([(420, 470), (420, 590), (TX + 150, 590), (TX + 150, 733)], 'g', sw=1.6)
badge(420, 530, 'P', 'g')
s.arrow([(470, 470), (470, 580), (TX + 200, 580), (TX + 200, 733)], 'r', sw=1.6)
badge(TX + 200, 600, 'S', 'r')
# S delivery: kernel calls back WndProc1
s.arrow([(TX + 240, 736), (TX + 240, 676), (980, 676), (980, WPY['b'] + 8), (CX - 3, WPY['b'] + 8)], 'r', sw=1.4, dash=True)
s.text(986, 560, "S：内核回调", 10, fill=COL['r'])
s.text(986, 573, "A 的 WndProc1，", 10, fill=COL['r'])
s.text(986, 586, "结果送回发送方", 10, fill=COL['r'])
# T: TranslateMessage posts WM_CHAR into the Posted queue
s.arrow([(700, 427), (700, 690), (640, 690), (640, JY - 3)], 'b', sw=1.4, dash=True)
badge(700, 520, 'T', 'b')

# ---------------------------------------------------------------- drivers p and devices
DRV = [("键盘驱动", "kbdhid → kbdclass", 60), ("鼠标驱动", "mouhid → mouclass", 260), ("其它驱动", "触摸、笔、HID …", 460)]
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
s.text(212, 1034, "交给 RIT", 10, fill='#555')
for n, x in (("键盘", 60), ("鼠标", 260)):
    s.rect(x + 40, 1140, 100, 34, '#fff', '#555', rx=6, sw=1.4)
    s.text(x + 90, 1162, n, 12, 'middle', '700', '#444')
    s.arrow([(x + 90, 1140), (x + 90, 1124)], 'k', sw=1.4)
step(420, 1157, 1)
step(130, 860, 3, COL['p'])

# ---------------------------------------------------------------- legend
LX0 = 1292
s.rect(LX0, 80, W - 24 - LX0, 1104, '#fff', '#c9ced6', rx=12)
s.text(LX0 + 16, 106, "部件（a–q）", 15, weight='700', fill='#333')
LEG = [("a", "窗口：A 主窗口、B 对话框、C 弹出菜单（线程 1 的）、D（线程 2 的）；都有 hwnd，子窗口也是窗口"),
       ("b", "窗口类：RegisterClass 注册，规定 WndProc、光标、背景；同类窗口共用"),
       ("c", "窗口过程 WndProc：switch(msg) 处理，返回 LRESULT"),
       ("d", "Windows 系统（win32k.sys、驱动）"),
       ("e", "应用程序 = 进程"),
       ("f", "DefWindowProc：WndProc 不处理的都交给它（拖标题栏、关闭……）"),
       ("g", "主线程 = UI 线程：拥有窗口，跑消息循环"),
       ("h", "消息循环：GetMessage → TranslateMessage → DispatchMessage"),
       ("j", "线程消息队列：每个 UI 线程一条，Sent / Posted / 输入 + 标志位"),
       ("k", "其它 UI 线程 / 工作线程"),
       ("l", "系统消息队列：RIT 收到的原始硬件输入"),
       ("m", "消息 MSG {hwnd, message, wParam, lParam, time, pt}"),
       ("n", "USER32.DLL：消息 API 的用户态部分"),
       ("p", "设备驱动"),
       ("q", "共享内存：只读映射的窗口树 / 窗口类信息")]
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
STEPS = [("1", "按键、移动或点击鼠标 → 设备中断 → 驱动"),
         ("2", "驱动把输入交给 win32k 的 RIT"),
         ("3", "RIT 放进系统消息队列（原始输入）"),
         ("4", "命中测试 / 焦点 → 放进目标窗口所属线程的消息队列"),
         ("5", "消息循环 GetMessage 取一条（Sent 在此被回调处理）"),
         ("6", "TranslateMessage，再 DispatchMessage 按 hwnd 分给窗口"),
         ("7", "调这个窗口所属窗口类的 WndProc"),
         ("8", "WndProc 不处理的 → DefWindowProc")]
for n, t in STEPS:
    step(LX0 + 26, y - 4, n)
    ls = wrap(t, W - 24 - LX0 - 76)
    for i, l in enumerate(ls):
        s.text(LX0 + 44, y + i * 16, l, 11, fill='#333')
    y += 16 * len(ls) + 10
y += 8
s.text(LX0 + 16, y, "另外三条路（P / S / T）", 15, weight='700', fill='#333')
y += 26
PST = [("P", 'g', "PostMessage：进目标线程的 Posted 队列，立刻返回，不等"),
       ("S", 'r', "SendMessage：同线程直接调 WndProc；跨线程进 Sent 队列，发送方等，对方 GetMessage 时被回调"),
       ("T", 'b', "TranslateMessage：WM_KEYDOWN → 造一条 WM_CHAR Post 回本线程队列")]
for tag, c, t in PST:
    badge(LX0 + 26, y - 4, tag, c)
    ls = wrap(t, W - 24 - LX0 - 76)
    for i, l in enumerate(ls):
        s.text(LX0 + 44, y + i * 16, l, 11, fill='#333')
    y += 16 * len(ls) + 12
y += 6
s.text(LX0 + 16, y, "和经典图不同的地方", 15, weight='700', fill='#333')
y += 24
for t in ("经典图把系统队列画在 USER32.DLL 之上；NT 4.0 起 RIT 和所有队列都在内核 win32k.sys",
          "经典图“每个程序一条队列”，NT 是每个 UI 线程一条",
          "WM_PAINT / WM_TIMER 不进队列：只是标志位，GetMessage 现场合成",
          "子窗口（A 里的 EDIT、LISTBOX）也是内核窗口树里的窗口，有 hwnd"):
    ls = wrap("• " + t, W - 24 - LX0 - 60)
    for i, l in enumerate(ls):
        s.text(LX0 + 26, y + i * 16, l, 11, fill='#333')
    y += 16 * len(ls) + 6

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

click_band(1200, "一次鼠标点击的顺序：窗口树查两次（找收件线程、找 WndProc），中间走队列",
           [("RIT 命中测试", ["从系统消息队列取原始事件", "capture，否则按坐标查窗口树", "→ 光标下的窗口 → 它的线程（pti）"], "查窗口树 ②"),
            ("进那个线程的输入队列", ["消息已带目标 hwnd", "唤醒睡在 GetMessage 里的线程", "（不是 Posted，也不是 Sent 队列）"], None),
            ("GetMessage 取出", ["填 MSG {hwnd, message, wParam, lParam}", "细判：capture、WM_NCHITTEST，", "标题栏上就换成 WM_NCLBUTTONDOWN"], None),
            ("TranslateMessage", ["鼠标消息原样通过", "（只把 WM_KEYDOWN 译成", "  WM_CHAR，Post 回本线程）"], None),
            ("DispatchMessage", ["msg.hwnd 查句柄表 → tagWND", "→ lpfnWndProc", "→ 调这个窗口的 WndProc"], "查窗口树 ①")],
           "GetMessage 只取不调；真正把消息交给窗口的是 DispatchMessage")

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

DY = display_band(1366, "接着第 5 步：WndProc 之后就是显示框架（WM_PAINT → GDI → 重定向表面 → DWM 合成 → 翻页上屏）", [
    ("WndProc 改数据", "处理 WM_LBUTTONDOWN 等：改程序自己的数据，再 InvalidateRect：win32k 并进窗口更新区、设 QS_PAINT，不排消息", 'u'),
    ("WM_PAINT", "队列空了 GetMessage 才合成一条；同一窗口多次失效只画一次", 'k'),
    ("BeginPaint", "win32k 交出更新区作裁剪区、给 HDC，清掉 QS_PAINT；发 WM_ERASEBKGND", 'k'),
    ("GDI / Direct2D 绘制", "TextOut、FillRect、子窗口各自的 WM_PAINT：画进这个顶层窗口的 DWM 重定向表面（显存里的共享表面）", 'g'),
    ("EndPaint", "更新区作废（ValidateRect）；脏区通知 DWM", 'k'),
    ("DWM 合成（dwm.exe）", "按 Z 序把每个顶层窗口的表面、阴影、透明合成进后台缓冲（Direct3D，在 GPU 上）", 'g'),
    ("Present / 翻页", "dxgkrnl + WDDM 显卡驱动在 vblank 换前后台缓冲", 'g'),
    ("扫描输出", "显示控制器读前台缓冲 → HDMI / DP → 显示器；鼠标指针是硬件光标层", 'h')],
    "程序只画自己的表面，看不到屏幕；屏幕上的那一帧由 DWM 统一合成。子窗口没有自己的表面，画在顶层窗口的表面里。")

sources_band(DY + 16, "消息从哪来：都由 win32k 直接放进目标线程的 THREADINFO（不只鼠标）",
    [("输入队列（QS_INPUT）", 'p', [
        ("RIT：键盘", "前台线程的焦点窗口；WM_KEYDOWN / WM_KEYUP / WM_SYSKEY…"),
        ("RIT：鼠标", "命中测试（窗口树 ②）→ 光标下窗口的线程；移动会合并"),
        ("SendInput / 模拟输入", "也进原始输入缓冲，再由 RIT 照常分发")]),
     ("Posted 队列（QS_POSTMESSAGE）", 'g', [
        ("PostMessage（任意线程、任意进程）", "NtUserPostMessage：hwnd 查句柄表 → pti → 挂到队尾，发送方立刻返回"),
        ("PostThreadMessage", "不经过窗口，按线程 ID 找 THREADINFO；msg.hwnd = NULL"),
        ("TranslateMessage", "WM_KEYDOWN → 造 WM_CHAR，Post 回本线程"),
        ("系统 Post 的通知", "例：RegisterHotKey 的热键按下 → WM_HOTKEY")]),
     ("Sent 队列（QS_SENDMESSAGE）", 'r', [
        ("跨线程 SendMessage", "建 SMS 挂进对方 Sent 队列，唤醒对方；发送方睡着等回复"),
        ("系统跨线程 Send", "SetWindowPos / 激活 / SetParent 等碰到别的线程的窗口时"),
        ("同线程 SendMessage：不进队列", "直接调 WndProc；CreateWindow 的 WM_CREATE、DestroyWindow 的 WM_DESTROY 多半这样"),
        ("SendNotifyMessage / …Callback", "跨线程进 Sent 队列但发送方不等")]),
     ("不进队列：只设标志位", 'k', [
        ("PostQuitMessage", "设 quit 标志 → 队列空时合成 WM_QUIT"),
        ("InvalidateRect / 移动、露出", "并进更新区，设 QS_PAINT → 合成 WM_PAINT"),
        ("SetTimer", "内核定时器到期设 QS_TIMER → 合成 WM_TIMER")])],
    "唤醒：每条路都是设 QS_* 位 + 触发 THREADINFO 的事件，睡在 GetMessage 里的线程醒来。"
    "取的顺序：Sent（在 GetMessage 内部就回调 WndProc，消息循环看不到）→ Posted → 输入 → QUIT → PAINT → TIMER；只有后五种回到消息循环走 DispatchMessage。")

out = sys.argv[1] if len(sys.argv) > 1 else "win32-msg-flow.svg"
with open(out, "w", encoding="utf-8") as f:
    f.write(s.svg())
