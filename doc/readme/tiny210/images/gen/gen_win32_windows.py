#!/usr/bin/env python3
"""Windows (with DWM), one picture in the same lanes as win32-xv6.svg:
process / threads / top-level windows / child windows, the message path
through user32 and win32k.sys (hardware event -> system queue -> per-thread
queues -> message loop -> window procedure -> DefWindowProc, plus
PostMessage and SendMessage), and the pixel path of every top-level window
through DWM.

  python3 gen_win32_windows.py win32-windows-dwm.svg
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import S, COL  # noqa: E402

W, H = 1800, 1300
s = S(W, H)
s.text(W / 2, 36, "Windows（开 DWM）：进程 · 线程 · 顶层窗口 · 子窗口，消息怎么走，像素怎么上屏", 21, 'middle', '700')
s.text(W / 2, 60, "从上到下：应用进程 → user32 / kernel32（用户态）→ win32k.sys（内核态）→ ntoskrnl + 驱动 → 每个顶层窗口的显示路径。"
       "消息的每一步带编号：P = PostMessage，S = SendMessage，T = TranslateMessage，D = DispatchMessage，G = GetMessage", 12.5, 'middle', fill='#555')

LANES = [(84, 250, "进程 explorer.exe（用户态）：窗口属于创建它的线程；每个 UI 线程一个消息队列、一个消息循环", '#eef6f4', 'g'),
         (350, 396, "user32.dll + gdi32.dll（用户态，每进程一份）· kernel32.dll / ntdll（不处理消息）", '#eef3fb', 'b'),
         (762, 292, "win32k.sys（内核态，每会话一份）：系统队列、每线程消息队列、窗口树", '#f6f0fa', 'p'),
         (1070, 104, "ntoskrnl + 驱动", '#f6f6f6', 'k')]
LX, LW = 24, 1146
for y, h, t, f, c in LANES:
    s.rect(LX, y, LW, h, f, COL[c], rx=10, sw=1.2)
    s.text(LX + (250 if c == 'p' else 12), y + 18, t, 12.5, weight='700', fill=COL[c])


def B(x, y, w, h, title, lines, c, fill='#fff', bs=10.8):
    s.rect(x, y, w, h, fill, COL[c], rx=7, sw=1.6)
    s.text(x + 10, y + 20, title, 13, weight='700', fill=COL[c])
    s.lines(x + 10, y + 39, lines, bs, 16.5, fill='#333')


def chip(x, y, w, name, kids, h=70):
    s.rect(x, y, w, h, '#fffaf3', COL['o'], rx=5, sw=1.4)
    s.rect(x, y, w, 19, '#f6d9b8', COL['o'], rx=5, sw=1.1)
    s.text(x + 6, y + 14, name, 10.8, weight='700', fill='#5a2d00')
    if kids:
        s.rect(x + 8, y + 27, w - 16, 34, '#eef7f1', COL['g'], rx=3, sw=1.1)
        s.text(x + w / 2, y + 41, "子窗口", 9.8, 'middle', fill=COL['g'], weight='600')
        s.text(x + w / 2, y + 55, kids, 9.8, 'middle', fill=COL['g'])
    else:
        s.text(x + w / 2, y + 46, "（没有子窗口）", 9.8, 'middle', fill='#888')


def queue(x, y, w, label, n=5, cell=18, c='p'):
    """A message queue drawn as a row of slots, like the classic figure."""
    s.text(x, y + 13, label, 10.4, fill='#333')
    qx = x + w - n * cell
    for i in range(n):
        s.rect(qx + i * cell, y, cell, 18, '#fff', COL[c], rx=1, sw=1.1)


# ---------------------------------------------------------------- lane A
B(50, 112, 560, 210, "线程 1：UI 线程", [
    "`while(GetMessage(&m, 0, 0, 0)) { TranslateMessage(&m); DispatchMessage(&m); }",
    "WndProc 属于窗口类：同一类的窗口共用一个 WndProc，靠 hwnd 区分",
    "A 的类 WndProc 在 explorer.exe 里；EDIT / BUTTON / LISTBOX 是系统类，在 user32",
], 'g')
s.text(60, 306, "窗口类：A、D = CabinetWClass（共用一个 WndProc）· B = #32770 对话框 · C = #32768 菜单",
       10, fill='#555')
s.text(60, 112 + 98, "它创建的顶层窗口（各有一块 DWM 重定向表面，见最下面一行一个）", 10.8, weight='700', fill=COL['o'])
chip(60, 220, 180, "A 主窗口", "EDIT · BUTTON · LISTBOX")
chip(250, 220, 170, "B 对话框（A 拥有）", "EDIT · 确定 · 取消")
chip(430, 220, 170, "C 弹出菜单（A 拥有）", None)
B(630, 112, 240, 210, "线程 2：另一个 UI 线程", [
    "自己的队列、自己的循环",
    "线程 1 卡住时它照常响应",
    "（资源管理器每个文件夹窗口",
    "  一个线程）",
], 'g')
chip(642, 220, 216, "D 另一个文件夹窗口", "子窗口……")
B(890, 112, 260, 210, "线程 3：工作线程", [
    "CreateThread 出来，没有窗口，",
    "不跑消息循环",
    "读文件、算东西；要改界面：",
    "`PostMessage(hwndA, WM_APP+1)",
    "  → 进线程 1 的 Posted 队列，不等",
    "`SendMessage(hwndA, …)",
    "  → 进线程 1 的 Sent 队列，",
    "    阻塞到线程 1 处理完",
    "（线程 1 卡住 → 线程 3 也卡住）",
], 'k', bs=10.6)

# ---------------------------------------------------------------- step badges
BADGE = {'P': 'g', 'S': 'r', 'T': 'b', 'D': 'o', 'G': 'p'}


def tw(t, size):
    return sum(size if ord(ch) > 127 else size * 0.64 for ch in t)


def wrap(text, maxw, size):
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


def badge(x, y, tag):
    c = COL[BADGE[tag[0]]]
    s.rect(x - 11, y - 8, 22, 16, c, c, rx=8, sw=1)
    s.text(x, y + 4, tag, 9.6, 'middle', '700', '#fff')


def SB(x, y, w, h, title, c, steps, sub=None, size=10.4):
    """A box whose body is a list of (badge, text) steps."""
    s.rect(x, y, w, h, '#fff', COL[c], rx=7, sw=1.6)
    s.text(x + 10, y + 20, title, 13, weight='700', fill=COL[c])
    yy = y + 38
    if sub:
        s.text(x + 10, yy, sub, 10.2, fill='#666')
        yy += 16
    for tag, text in steps:
        ls = wrap(text, w - 46, size)
        if tag:
            badge(x + 21, yy - 4, tag)
        s.lines(x + 38, yy, ls, size, 14.5, fill='#222')
        yy += len(ls) * 14.5 + 3
    return yy


# ---------------------------------------------------------------- lane B: user32 (two rows)
R1, R2, RH = 378, 562, 170
SB(50, R1, 290, RH, "GetMessage", 'b', [
    ('G1', "系统调用 NtUserGetMessage 进内核（下面），没消息就睡在里面"),
    ('G2', "Sent 来的消息在内核里就处理掉了（S5），不会返回给你"),
    ('G3', "带回一条 Posted / 输入 / PAINT / TIMER 消息"),
    ('', "取到 WM_QUIT → 返回 0，循环结束"),
    ('', "PeekMessage：没有就立刻返回"),
])
SB(360, R1, 250, RH, "TranslateMessage", 'b', [
    ('T1', "只看 WM_KEYDOWN / KEYUP / SYSKEY*，别的原样放过"),
    ('T2', "按键盘布局 + Shift / CapsLock / 死键换算出字符"),
    ('T3', "新造一条 WM_CHAR，Post 进本线程的 Posted 队列 ↓"),
    ('T4', "原消息不改，交给 DispatchMessage →；下一轮才取到 WM_CHAR"),
])
SB(630, R1, 250, RH, "DispatchMessage", 'o', [
    ('D1', "m.hwnd == NULL（线程消息）→ 不分发"),
    ('D2', "WM_TIMER 带 TimerProc → 调 TimerProc"),
    ('D3', "从窗口的 WND 取 WndProc（子类化可换），必要时 ANSI ↔ Unicode"),
    ('D4', "调 WndProc ↑，同步：它不返回，循环就停在这"),
    ('D5', "WndProc 不处理的 → DefWindowProc"),
])
SB(945, R1, 205, RH, "kernel32.dll / ntdll", 'k', [
    ('', "不处理消息：建进程、线程、等待"),
    ('', "线程第一次调 user32 / gdi32 的系统调用时，win32k 才给它 THREADINFO + 队列，成为 GUI 线程"),
])
SB(120, R2, 220, RH, "内核回调入口", 'b', [
    ('S5', "win32k 处理 Sent 消息时 KeUserModeCallback 回到这里"),
    ('', "→ 调目标窗口的 WndProc（线程 1 里），返回值带回内核"),
    ('', "WM_CREATE 等也这样来"),
])
SB(360, R2, 250, RH, "DefWindowProc", 'b', [
    ('D5', "WndProc 不认识的消息交给它"),
    ('', "标题栏按下 → 移动循环；WM_CLOSE → DestroyWindow"),
    ('', "WM_PAINT 里不 BeginPaint 也不交给它 → 更新区不清，WM_PAINT 一直来"),
])
SB(630, R2, 250, RH, "SendMessage", 'r', [
    ('S1', "同线程：直接调 WndProc，返回它的结果——就是函数调用"),
    ('S2', "跨线程 / 跨进程：NtUserMessageCall ↓"),
    ('S4', "发送方睡着等回复（只处理别人 Send 给它的，防死锁）"),
    ('S6', "回复到了 → 醒来，返回 WndProc 的结果"),
])
SB(900, R2, 250, RH, "PostMessage", 'g', [
    ('P1', "任意线程调用（例：线程 3）"),
    ('P2', "NtUserPostMessage ↓"),
    ('P5', "立刻返回 TRUE：只是“放进去了”，不等处理、拿不到结果"),
    ('', "跨进程不复制 lParam 指针；队列满（约 1 万条）返回 FALSE"),
])
# arrows inside lane B and up to lane A
s.arrow([(340, 430), (358, 430)], 'b')
s.arrow([(610, 430), (628, 430)], 'b')
s.arrow([(700, R1), (700, 342), (590, 342), (590, 324)], 'o', sw=1.6)
badge(645, 342, 'D4')
s.arrow([(350, 324), (350, 640), (358, 640)], 'b', sw=1.4)
badge(350, 336, 'D5')
s.arrow([(930, 324), (930, R2 - 2)], 'g', sw=1.6)
badge(930, 344, 'P1')
s.arrow([(895, 324), (895, 640), (882, 640)], 'r', sw=1.6)
badge(895, 344, 'S2')

# ---------------------------------------------------------------- lane C: win32k
C0, CH = 790, 250
SB(50, C0, 280, CH, "NtUserGetMessage", 'p', [
    ('G1', "进来；按顺序找，都没有就睡在队列事件上"),
    ('S5', "① Sent 队列有：回调 WndProc 处理掉、把结果交给发送方（S6），接着找"),
    ('G3', "② Posted（P3、T3 放进来的）"),
    ('', "③ 输入（RIT 放进来的）  ④ WM_QUIT 标志"),
    ('', "⑤ WM_PAINT  ⑥ WM_TIMER：标志位，到这一步才现场合成"),
    ('', "5 秒不来取：判“未响应”，DWM 换上幽灵窗口"),
])
s.rect(350, C0, 340, CH, '#fff', COL['p'], rx=7, sw=1.6)
s.text(360, C0 + 20, "每线程一个消息队列（THREADINFO）", 13, weight='700', fill=COL['p'])
s.text(360, C0 + 36, "= 参考图的 App1 / App2 / App3 Message Queue", 10, fill='#666')
s.rect(360, C0 + 44, 320, 120, '#f8f3fb', COL['p'], rx=5, sw=1.2)
s.text(368, C0 + 60, "线程 1", 11, weight='700', fill=COL['p'])
QY = [C0 + 68, C0 + 94, C0 + 120]
queue(368, QY[0], 304, "Sent 队列　　　　← S3")
queue(368, QY[1], 304, "Posted 队列　　　← P3 · T3")
queue(368, QY[2], 304, "输入队列　　　　← RIT")
s.text(368, C0 + 156, "QS_PAINT · QS_TIMER · QS_QUIT 只是标志位", 10, fill='#555')
s.rect(360, C0 + 174, 156, 66, '#f8f3fb', COL['p'], rx=5, sw=1.2)
s.text(368, C0 + 190, "线程 2", 11, weight='700', fill=COL['p'])
queue(368, C0 + 200, 140, "", n=6, cell=22)
s.rect(526, C0 + 174, 156, 66, '#f8f3fb', COL['p'], rx=5, sw=1.2)
s.text(534, C0 + 190, "别的进程的线程 …", 11, weight='700', fill=COL['p'])
queue(534, C0 + 200, 140, "", n=6, cell=22)
SB(710, C0, 190, CH, "窗口树（WND）", 'p', [
    ('', "每会话一棵：桌面 → 顶层 → 子窗口"),
    ('P3', "按 hwnd 找所属线程，追加到它的 Posted 队列尾"),
    ('P4', "置 QS_POSTMESSAGE，唤醒它"),
    ('S3', "放进它的 Sent 队列，唤醒它；发送方开始等（S4）"),
    ('', "窗口和窗口类信息还映射成只读共享内存给各进程的 user32（参考图的 Shared Memory），读 hwnd 属性不用进内核"),
], size=10.2)
SB(920, C0, 230, CH, "RIT + 系统队列", 'p', [
    ('', "原始输入线程 RIT 读 mouclass / kbdclass；原始输入缓冲 = 参考图的 System Queue"),
    ('', "命中测试：WindowFromPoint（直接到子窗口）、capture；键盘给前台线程的焦点窗口"),
    ('', "→ 放进那个窗口所属线程的输入队列"),
], size=10.2)
# arrows in lane C and between B and C
s.arrow([(80, R1 + RH), (80, C0 - 2)], 'p', sw=1.6, both=True)
badge(80, 754, 'G1')
s.text(92, 742, "进内核 / 带回一条", 9.6, fill=COL['p'])
s.arrow([(230, C0), (230, R2 + RH + 2)], 'b', sw=1.4)
badge(230, 754, 'S5')
s.arrow([(610, 470), (620, 470), (620, 740), (540, 740), (540, QY[1] - 2)], 'b', sw=1.4)
badge(540, 754, 'T3')
s.arrow([(755, R2 + RH), (755, C0 - 2)], 'r', sw=1.6)
badge(755, 754, 'S2')
s.arrow([(1025, R2 + RH), (1025, 752), (860, 752), (860, C0 - 2)], 'g', sw=1.6)
badge(1025, 752, 'P2')
s.arrow([(710, QY[0] + 9), (676, QY[0] + 9)], 'r', sw=1.4)
s.arrow([(710, QY[1] + 9), (676, QY[1] + 9)], 'g', sw=1.4)
s.arrow([(350, C0 + 120), (332, C0 + 120)], 'p', sw=1.4)
s.arrow([(960, C0 + CH), (960, C0 + CH + 8), (600, C0 + CH + 8), (600, C0 + CH + 2)], 'p', sw=1.3)
s.text(780, C0 + CH + 6, "输入 → 线程 1 的输入队列", 9.6, 'middle', fill=COL['p'])

# ---------------------------------------------------------------- lane D
DY0 = 1070
B(50, DY0 + 28, 300, 64, "硬件事件 → 输入驱动", ["USB HID / i8042 → mouhid / kbdhid", "→ mouclass / kbdclass → RIT 读走"], 'k', bs=10.6)
B(370, DY0 + 28, 300, 64, "调度 / 等待", ["GetMessage 里线程睡在队列事件上；", "P4 / S3 / 输入到达 → KeSetEvent 唤醒"], 'k', bs=10.6)
B(690, DY0 + 28, 460, 64, "显示：dxgkrnl + 显卡驱动（WDDM）", ["DWM 的交换链翻页、硬件光标、MPO 叠加层", "GDI 画重定向表面多在 CPU，DWM 合成在 GPU"], 'k', bs=10.6)
s.arrow([(1080, DY0 + 28), (1080, C0 + CH + 2)], 'k', "硬件事件", 1086, DY0 + 18, anchor='start', lsize=10.5)


# ---------------------------------------------------------------- lane E: pixel path per top-level window
EY = 1190
ROWS = [("A 主窗口", "线程 1 · 子窗口 3 个"), ("B 对话框", "线程 1 · A 拥有"), ("C 弹出菜单", "线程 1 · A 拥有"),
        ("D 文件夹窗口", "线程 2"), ("别的进程的窗口", "任意进程、任意线程")]
RH, RG = 34, 8
EH = 62 + len(ROWS) * (RH + RG) + 4
s.rect(LX, EY, LW, EH, '#fbf7fd', COL['p'], rx=10, sw=1.2)
s.text(LX + 12, EY + 18, "显示路径：每个顶层窗口一行（重定向表面 → DWM 合成 → 交换链 → 显示器）", 12.5, weight='700', fill=COL['p'])
for x, t in [(50, "顶层窗口"), (240, "→ 重定向表面（GDI / D3D）"), (500, "→ DWM 合成（dwm.exe）"),
             (790, "→ 交换链（vblank 翻页）"), (1000, "→ 显示器")]:
    s.text(x + 4, EY + 40, t, 10.8, weight='700', fill='#555')
r0 = EY + 50
for k, (n, sub) in enumerate(ROWS):
    y = r0 + k * (RH + RG)
    s.rect(50, y, 170, RH, '#fffaf3', COL['o'], rx=5, sw=1.4)
    s.text(58, y + 14, n, 11, weight='700', fill=COL['o'])
    s.text(58, y + 28, sub, 9.6, fill='#666')
    s.arrow([(222, y + RH / 2), (236, y + RH / 2)], 'b', sw=1.4)
    s.rect(240, y, 220, RH, '#fff6f6', COL['r'], rx=5, sw=1.4)
    s.text(248, y + 14, f"重定向表面：{n}", 10.6, weight='600', fill=COL['r'])
    s.text(248, y + 28, "子窗口也画进这块" if k == 0 else "每个顶层窗口 1 块", 9.6, fill='#666')
    s.arrow([(462, y + RH / 2), (496, y + RH / 2)], 'p', sw=1.4)
th = len(ROWS) * (RH + RG) - RG


def tall(x, w, title, c, ls):
    s.rect(x, r0, w, th, '#fff', COL[c], rx=8, sw=1.8)
    s.text(x + 9, r0 + 19, title, 12, weight='700', fill=COL[c])
    s.lines(x + 9, r0 + 38, ls, 10.4, 16, fill='#333')


tall(500, 250, "DWM 合成（GPU）", 'p', ["每个表面当成一张纹理", "按 Z 序 + 透明 + 阴影画进", "显示器的后台缓冲",
                                       "所有进程、所有线程的窗口", "都汇到这里（每显示器 1 个）",
                                       "拖动 / 遮挡 / 露出：直接用", "已有表面重拼，程序不用重画",
                                       "窗口未响应：换成幽灵窗口", "（≈ xv6 的 shadow）"])
s.arrow([(752, r0 + th / 2), (786, r0 + th / 2)], 'k')
tall(790, 200, "交换链", 'r', ["前缓冲 / 后缓冲", "dxgkrnl 在 vblank 翻页", "不撕裂", "", "全屏独占 / 独立翻页：",
                               "游戏的缓冲直接上屏，", "不经 DWM 合成", "（≈ xv6 的 slot 0 / 1）"])
s.arrow([(992, r0 + th / 2), (1026, r0 + th / 2)], 'k')
tall(1030, 120, "显示控制器", 'k', ["扫描输出", "主平面", "", "硬件光标：", "动鼠标只改", "寄存器", "MPO 叠加层", "（≈ FIMD）"])

# ---------------------------------------------------------------- right panel
RX, RW = 1196, 580
s.rect(RX, 84, RW, 300, '#fff', COL['o'], rx=10, sw=1.6)
s.text(RX + 14, 108, "一次点击：参考图的 1–8 步", 14, weight='700', fill=COL['o'])
steps = [
    ("鼠标 → 驱动", "USB 中断 → mouhid → mouclass"),
    ("驱动 → RIT", "win32k 的原始输入线程读走"),
    ("系统消息队列", "RIT 的原始输入缓冲"),
    ("→ 线程消息队列", "命中测试到 A 里的 LISTBOX → 线程 1 的输入队列"),
    ("消息循环取出", "GetMessage（G1–G3）拿到 WM_LBUTTONDOWN"),
    ("分给窗口", "TranslateMessage（T1）→ DispatchMessage 按 hwnd"),
    ("→ 窗口类的 WndProc", "LISTBOX 类的 WndProc（D3、D4），再 Send WM_COMMAND 给 A"),
    ("→ DefWindowProc", "不处理的消息交给它（D5）"),
]
for i, (a, b) in enumerate(steps):
    y = 136 + i * 30
    s.add(f'<circle cx="{RX + 26}" cy="{y - 4}" r="10" fill="{COL["o"]}"/>')
    s.text(RX + 26, y, str(i + 1), 11, 'middle', '700', '#fff')
    s.text(RX + 44, y, a, 12, weight='700', fill='#333')
    s.text(RX + 186, y, b, 11, fill='#444')
s.text(RX + 14, 376, "参考图把 RIT 画在 USER32.DLL；NT 4.0 起在内核 win32k.sys。队列是每个 UI 线程一条", 11, fill=COL['o'], weight='600')

s.rect(RX, 398, RW, 252, '#fff', COL['b'], rx=10, sw=1.6)
s.text(RX + 14, 422, "消息从哪来（参考图的三个入口，再加三种合成的）", 14, weight='700', fill=COL['b'])
src = [
    ("硬件事件", "系统队列 → 命中测试 → 目标线程的输入队列"),
    ("PostMessage", "进目标线程的 Posted 队列，立刻返回，不等"),
    ("SendMessage", "同线程：直接调 WndProc，绕过队列（参考图右上）"),
    ("", "跨线程 / 跨进程：进对方 Sent 队列，发送方阻塞"),
    ("WM_PAINT", "不排队：窗口有更新区 → QS_PAINT，取的时候合成"),
    ("WM_TIMER", "不排队：到期 → QS_TIMER，优先级最低"),
    ("WM_QUIT", "PostQuitMessage 只设标志；GetMessage 返回 0"),
    ("拖动窗口", "DefWindowProc 进入移动循环；DWM 用表面重拼"),
]
for i, (a, b) in enumerate(src):
    y = 450 + i * 24.5
    s.text(RX + 18, y, a, 11.8, weight='700', fill='#333')
    s.text(RX + 130, y, b, 11, fill='#444')

s.rect(RX, 664, RW, 238, '#fff', COL['g'], rx=10, sw=1.6)
s.text(RX + 14, 688, "子窗口在 Windows 里", 14, weight='700', fill=COL['g'])
cl = ["• 子窗口（WS_CHILD）也是内核窗口树里的 WND，有自己的 hwnd",
      "• 显示范围被裁在父窗口客户区里；跟父窗口一起移动、隐藏、销毁",
      "• 没有自己的表面：画进所属顶层窗口的重定向表面",
      "• 命中测试在 win32k 里直接找到子窗口，消息直接发给它",
      "• 子窗口的消息进它所属线程的队列（通常就是父窗口的线程）",
      "• 父子通知（LBN_DBLCLK → WM_COMMAND）用 SendMessage，",
      "  同线程时就是直接函数调用",
      "• 拥有（owner）不是父子：对话框 B、菜单 C 是被 A 拥有的",
      "  顶层窗口，可以伸出 A，各有自己的表面"]
for i, t in enumerate(cl):
    s.text(RX + 16, 714 + i * 20.5, t, 11.2, fill='#333')

s.rect(RX, 916, RW, EY + EH - 916, '#fdf6ec', COL['r'], rx=10, sw=1.6)
s.text(RX + 14, 940, "设计要点，和 xv6 的对照", 14, weight='700', fill=COL['r'])
pts = [
    "• 队列按线程：每个 UI 线程各管自己的窗口，一个卡住不拖累别的",
    "  （xv6 的 kq 按进程，一个进程只能有一个 UI 线程）",
    "• 子窗口在内核：命中测试直接到子窗口（xv6 子控件只在库里，",
    "  内核只报顶层窗口，库里 deepest_child 再找）",
    "• WM_PAINT / WM_TIMER 是标志不是消息，自动合并（xv6 一样）",
    "• 每个顶层窗口一块重定向表面，DWM 在 GPU 上合成（xv6：",
    "  back + surf 两块，CPU memmove 合成进 shadow）",
    "• Posted 队列上限约 1 万条；5 秒不取消息判“未响应”",
    "  （xv6：kq 128 条，满了丢新消息，没有未响应检测）",
    "• 跨线程 SendMessage 会阻塞发送方：两个线程互相 Send 会死锁，",
    "  所以有 SendMessageTimeout / SendNotifyMessage",
]
for i, t in enumerate(pts):
    s.text(RX + 16, 966 + i * 20.5, t, 11.2, fill='#333')

s.h = int(EY + EH + 20)
out = sys.argv[1] if len(sys.argv) > 1 else "win32-windows-dwm.svg"
with open(out, "w", encoding="utf-8") as f:
    f.write(s.svg())
