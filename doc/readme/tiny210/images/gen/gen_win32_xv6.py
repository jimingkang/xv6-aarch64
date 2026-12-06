#!/usr/bin/env python3
"""xv6 Tiny210 win32, one picture: process / threads / top-level windows /
child controls, the message path through the library and the kernel
(the windemo-msg lanes), and the pixel path of every top-level window
(back -> surf -> shadow -> slot -> FIMD).  Follows user/windemo.c,
user/win32.c and kernel/drivers/video/win32k.c.

  python3 gen_win32_xv6.py win32-xv6.svg
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import S, COL  # noqa: E402

W, H = 1800, 1272
s = S(W, H)
s.text(W / 2, 36, "xv6 Tiny210 的 win32：进程 · 线程 · 顶层窗口 · 子窗口，消息怎么走，像素怎么上屏", 21, 'middle', '700')
s.text(W / 2, 60, "以 windemo 为例，从上到下：应用进程 → user32 库 → 内核 win32k → 驱动 → 每个顶层窗口的显示路径。"
       "函数名对应 user/windemo.c、user/win32.c、kernel/drivers/video/win32k.c", 12.5, 'middle', fill='#555')

DY = 54          # lanes B..D sit DY lower than in windemo-msg
LANES = [(84, 250, "windemo 进程（tgid 8，用户态）：一个进程一个 kq；3 个线程里只有主线程拥有窗口、跑消息循环", '#eef6f4', 'g'),
         (296 + DY, 228, "user32 + gdi32 库（user/win32.c，链接进进程；子控件只存在于这里）", '#eef3fb', 'b'),
         (540 + DY, 262, "内核 win32k（kernel/drivers/video/win32k.c）：消息", '#f6f0fa', 'p'),
         (818 + DY, 104, "驱动 / 硬件", '#f6f6f6', 'k')]
LX, LW = 24, 1146
for y, h, t, f, c in LANES:
    s.rect(LX, y, LW, h, f, COL[c], rx=10, sw=1.2)
    s.text(LX + 12, y + 18, t, 12.5, weight='700', fill=COL[c])


def B(x, y, w, h, title, lines, c, fill='#fff', bs=11.2):
    s.rect(x, y, w, h, fill, COL[c], rx=7, sw=1.6)
    s.text(x + 10, y + 20, title, 13, weight='700', fill=COL[c])
    s.lines(x + 10, y + 39, lines, bs, 16.5, fill='#333')


# ---------------------------------------------------------------- lane A
B(50, 112, 620, 210, "主线程（pid 8）：唯一跑消息循环的线程", [
    "`while(GetMessage(&m,0,0,0) > 0) DispatchMessage(&m);",
    "一个 WndProc 按 hwnd 分发：WM_PAINT → paint_desktop / explorer / …",
    "WM_CHAR（terminal）→ write(term_master)；其余 → DefWindowProc",
], 'g', bs=10.8)
s.text(60, 112 + 98, "它创建的 5 个顶层窗口：内核里各有 HWND + back + surf（见最下面一行一个）", 10.8, weight='700', fill=COL['o'])
CHIPS = [("Desktop", "图标"), ("File Explorer", "EDIT · LISTBOX"), ("System", "STATIC"),
         ("Terminal", "文字区"), ("Taskbar", "BUTTON")]
for k, (n, c) in enumerate(CHIPS):
    x, y = 60 + k * 120, 112 + 108
    s.rect(x, y, 114, 70, '#fffaf3', COL['o'], rx=5, sw=1.4)
    s.rect(x, y, 114, 19, '#f6d9b8', COL['o'], rx=5, sw=1.1)
    s.text(x + 6, y + 14, n, 10.8, weight='700', fill='#5a2d00')
    s.rect(x + 8, y + 27, 98, 34, '#eef7f1', COL['g'], rx=3, sw=1.1)
    s.text(x + 57, y + 41, "子控件", 9.8, 'middle', fill=COL['g'], weight='600')
    s.text(x + 57, y + 55, c, 9.8, 'middle', fill=COL['g'])
B(700, 112, 150, 210, "sh（pid 9）", ["fork + exec", "stdin/out/err = pty", "从机端", "", "没有窗口", "", "开机先跑：", "echo; pwd; ls /"], 'k')
B(880, 112, 270, 210, "term_thread（pid 10）", [
    "thread_create，同一地址空间",
    "`while(read(term_master, …) > 0)",
    "  term_seq++（奇数 = 正在写）",
    "  term_put() → term_lines[14][57]",
    "  term_seq++（偶数 = 写完）",
    "  InvalidateRect(terminal)",
    "不能有窗口：kq 按进程，",
    "它没法单独取消息；",
    "不调 GetMessage、不画图",
], 'g', bs=10.6)
s.arrow([(670, 160), (698, 160)], 'g', "write", 684, 152, lsize=10)
s.arrow([(850, 160), (878, 160)], 'k', "输出", 864, 152, lsize=10)

# ---------------------------------------------------------------- lanes B..D (windemo-msg, moved down)
s.add(f'<g transform="translate(0,{DY})">')
B(50, 324, 318, 186, "GetMessage()：按优先级取", [
    "① 本地队列 queue[256] 有 → 返回",
    "② 用户态定时器到期 → post_local(WM_TIMER)",
    "    （windemo 没用定时器）",
    "③ W32_GETMSG 进内核取一条，",
    "    有定时器时带超时；否则一直睡",
    "④ 拿回内核消息 → translate()",
    "W32M_QUIT / 进程被杀 → 返回 0，循环结束",
], 'b', bs=10.8)
B(398, 324, 230, 186, "translate()：把内核消息分下去", [
    "PAINT → paint_toplevel()",
    "  （不进队列，直接画）",
    "鼠标 → 换成屏幕坐标，",
    "  capture 或 deepest_child",
    "键盘 → 焦点子控件",
    "ACTIVATE → 记下活动窗口",
    "其余（CLOSE…）→ 原样",
], 'b', bs=10.8)
B(668, 324, 230, 78, "DispatchMessage()", ["m.hwnd->proc(...)：", "子控件 proc 或 windemo WndProc"], 'b', bs=10.8)
B(668, 420, 230, 90, "本地队列 queue[256]", ["post_local：路由好的消息", "BUTTON / EDIT 等子控件", "在库里自己处理"], 'b', bs=10.8)
s.arrow([(783, 420), (783, 404)], 'b')
B(928, 324, 222, 186, "paint_toplevel()", [
    "W32_BEGINPAINT：拿 rc + upd",
    "paint_tree()：边框、背景、",
    "  子控件 → WndProc(WM_PAINT)",
    "FillRect / TextOut 不画像素：",
    "  命令记进 batch[16 KiB]",
    "batch_flush → W32_GDI",
    "W32_ENDPAINT",
], 'b', bs=10.8)
s.arrow([(368, 400), (396, 400)], 'b')
s.arrow([(628, 468), (666, 468)], 'b', "post_local", 647, 461, lsize=10)
s.arrow([(513, 510), (513, 518), (960, 518), (960, 512)], 'p', "W32M_PAINT", 740, 516, lsize=10)
s.arrow([(740, 324), (740, 286), (470, 286), (470, 270)], 'b', "DispatchMessage → WndProc", 610, 281, lsize=10.5)
s.arrow([(1000, 324), (1000, 296), (420, 296), (420, 270)], 'p', "paint_tree → WndProc(WM_PAINT)", 1100, 291, lsize=10.5)

B(50, 566, 318, 222, "sys_getmsg()（拿 wm 睡眠锁）", [
    "1  kq 里有消息 → 拷出去，返回",
    "2  kq 空：按 Z 序从上往下找本进程",
    "    upd 非空的窗口 → 现场合成 W32M_PAINT",
    "    （WM_PAINT 优先级最低，自动合并）",
    "3  都没有：sleep(q)",
    "    post_to / INVALIDATE 的 kick → wakeup",
    "超时（GETMSG 带 timeout）：",
    "  工作队列 win32k 的延时工作把它叫醒",
], 'p', bs=10.8)
B(398, 566, 230, 104, "kq：每进程一个环（128 条）", [
    "post_to()：同窗口连续 MOUSEMOVE",
    "  只覆盖坐标，不新加",
    "满了丢新消息（像丢输入）",
    "锁：qlk 自旋锁",
], 'p', bs=10.6)
B(398, 684, 230, 104, "wins[i].upd（更新矩形）", [
    "W32_INVALIDATE：upd ∪= r，kick",
    "不往 kq 放消息",
    "BEGINPAINT：upd → painting，清空",
    "100 次失效 → 1 次重画",
], 'p', bs=10.6)
B(668, 566, 230, 222, "input_work_fn（工作队列 win32k）", [
    "取 raw[]：REL_X/Y 累加，",
    "  一批只 mouse_move 一次",
    "命中测试 window_at：只到顶层窗口",
    "capture、双击（450 ms / 5 px）",
    "→ post_to：MOVE / DOWN / UP /",
    "   DBLCLK / KEYDOWN / CHAR",
    "拖标题栏：内核改 rc + compose，",
    "  不发消息，应用不参与",
    "关闭按钮 → W32M_CLOSE",
], 'p', bs=10.6)
B(928, 566, 222, 222, "wins[]：内核窗口表", [
    "只有顶层窗口，每个一项：",
    "  HWND、rc、Z 序、owner(tgid)",
    "  upd（更新矩形）",
    "  back、surf（GUI 区里的表面）",
    "W32_GDI：命令光栅化进 back",
    "ENDPAINT：back → surf → shadow",
    "子控件不在这里：",
    "  它们画进所属顶层窗口的 back",
    "像素路径见最下面，每窗口一行",
], 'p', bs=10.6)
s.arrow([(209, 510), (209, 564)], 'p', "W32_GETMSG（可能睡）", 214, 540, anchor='start', lsize=10.5)
s.arrow([(150, 564), (150, 512)], 'p', "W32M_*", 145, 540, anchor='end', lsize=10.5)
s.arrow([(396, 618), (370, 618)], 'p')
s.arrow([(396, 736), (370, 736)], 'p')
s.arrow([(666, 618), (630, 618)], 'p', "post_to", 648, 611, lsize=10)
s.arrow([(1100, 510), (1100, 564)], 'b', "W32_GDI / ENDPAINT", 1094, 560, anchor='end', lsize=10.5)
s.arrow([(1110, 268), (1110, 280), (1160, 280), (1160, 532), (650, 532), (650, 736), (630, 736)], 'g',
        "InvalidateRect → W32_INVALIDATE（跨线程安全：只碰内核 upd，不碰库里的队列和 batch）", 660, 548, anchor='start', lsize=10.5)

B(50, 836, 578, 74, "锁和执行上下文", [
    "wm 睡眠锁：窗口表 / Z 序 / 表面（系统调用、输入工作、present 都要拿）",
    "qlk 自旋锁：消息环（中断侧也会碰）· 应用：主线程 + term_thread",
], 'k', bs=10.8)
B(668, 836, 230, 74, "USB 鼠标 / 键盘", ["EHCI IRQ → usbmouse → input core", "→ win32k_input_event：只入 raw[]"], 'k', bs=10.6)
s.arrow([(783, 836), (783, 790)], 'k', "schedule work", 788, 818, anchor='start', lsize=10.5)
s.add('</g>')
# wins[] -> the per-window pixel rows below (crosses the driver lane where it is empty)
EY = 818 + DY + 104 + 16
s.arrow([(1039, 788 + DY), (1039, EY - 2)], 'p', "每窗口 back / surf 见下", 1032, 818 + DY + 30, anchor='end', lsize=10.5, sw=1.8)

# ---------------------------------------------------------------- lane E: pixel path per top-level window
RH, RG = 34, 8
EH = 62 + 5 * (RH + RG) + 4
s.rect(LX, EY, LW, EH, '#fbf7fd', COL['p'], rx=10, sw=1.2)
s.text(LX + 12, EY + 18, "显示路径：每个顶层窗口一行（内核表面 → 合成 → 显存 → FIMD）", 12.5, weight='700', fill=COL['p'])
cols = [(50, 150, "顶层窗口"), (240, 140, "→ back（W32_GDI）"), (420, 140, "→ surf（ENDPAINT）"),
        (602, 200, "→ shadow（compose）"), (842, 160, "→ slot（present）"), (1040, 110, "→ FIMD")]
for x, w, t in cols:
    s.text(x + 4, EY + 40, t, 10.8, weight='700', fill='#555')
r0 = EY + 50
for k, (n, c) in enumerate(CHIPS):
    y = r0 + k * (RH + RG)
    s.rect(50, y, 150, RH, '#fffaf3', COL['o'], rx=5, sw=1.4)
    s.text(58, y + 14, n, 11, weight='700', fill=COL['o'])
    s.text(58, y + 28, "子控件：" + c, 9.6, fill='#666')
    s.arrow([(202, y + RH / 2), (236, y + RH / 2)], 'b', sw=1.4)
    s.rect(240, y, 140, RH, '#fff', COL['o'], rx=5, sw=1.4)
    s.text(248, y + 14, f"back：{n}", 10.6, weight='600', fill=COL['o'])
    s.text(248, y + 28, "GDI 光栅化到这里", 9.6, fill='#666')
    s.arrow([(382, y + RH / 2), (416, y + RH / 2)], 'o', sw=1.4)
    s.rect(420, y, 140, RH, '#fff6f6', COL['r'], rx=5, sw=1.4)
    s.text(428, y + 14, f"surf：{n}", 10.6, weight='600', fill=COL['r'])
    s.text(428, y + 28, "合成器只读这块", 9.6, fill='#666')
    s.arrow([(562, y + RH / 2), (598, y + RH / 2)], 'p', sw=1.4)
th = 5 * (RH + RG) - RG


def tall(x, w, title, c, ls):
    s.rect(x, r0, w, th, '#fff', COL[c], rx=8, sw=1.8)
    s.text(x + 9, r0 + 19, title, 12, weight='700', fill=COL[c])
    s.lines(x + 9, r0 + 38, ls, 10.4, 16, fill='#333')


tall(602, 200, "shadow 640×480", 'p', ["普通内存，GUI 区", "compose：底色 + 各 surf", "按 Z 序从下往上拷", "所有进程的窗口都在这",
                                        "改动区并进 damage", "重画走 window_to_screen：", "只拷没被挡住的块",
                                        "拖动 / 露出：只 compose，", "应用不参与"])
s.arrow([(804, r0 + th / 2), (838, r0 + th / 2)], 'k')
tall(842, 160, "slot 0 / slot 1", 'r', ["0x28000000", "0x28200000", "fb 256 / 257，不缓存", "present_fn：", "damage ∪ 上一帧",
                                         "→ 后台 slot", "drm_client_flip", "等 VSYNC 翻页"])
s.arrow([(1004, r0 + th / 2), (1036, r0 + th / 2)], 'k')
tall(1040, 110, "FIMD", 'k', ["win0 = 主平面", "扫 front slot", "VSYNC IRQ 65", "", "win4 = 指针", "0x28377000", "动鼠标只改", "寄存器"])

# ---------------------------------------------------------------- right panel
RX, RW = 1196, 580
s.rect(RX, 84, RW, 300, '#fff', COL['o'], rx=10, sw=1.6)
s.text(RX + 14, 108, "一次重画：从 InvalidateRect 到屏幕", 14, weight='700', fill=COL['o'])
steps = [
    ("InvalidateRect(terminal)", "term_thread 或 WndProc 调；内核 upd ∪= r，kick 唤醒"),
    ("GetMessage 醒来", "kq 空 → sys_getmsg 合成 W32M_PAINT"),
    ("paint_toplevel", "BEGINPAINT 拿到 update 区，upd 清空"),
    ("paint_tree → WndProc", "顶层窗口 + 子控件都画进同一个 batch"),
    ("GDI → batch[]", "FillRect / TextOut 只记命令；满或画完 → W32_GDI"),
    ("内核光栅化", "命令画进 Terminal 那一行的 back"),
    ("W32_ENDPAINT", "back → surf → window_to_screen 进 shadow，记 damage"),
    ("present_fn", "damage ∪ 上一帧 damage → 后台 slot → vblank 翻页"),
]
for i, (a, b) in enumerate(steps):
    y = 136 + i * 30
    s.add(f'<circle cx="{RX + 26}" cy="{y - 4}" r="10" fill="{COL["o"]}"/>')
    s.text(RX + 26, y, str(i + 1), 11, 'middle', '700', '#fff')
    s.text(RX + 44, y, a, 12, weight='700', fill='#333')
    s.text(RX + 226, y, b, 11, fill='#444')
s.text(RX + 14, 376, "步骤 1–2 之间：失效再多次，也只在队列空时合成一条 PAINT", 11, fill=COL['o'], weight='600')

s.rect(RX, 398, RW, 252, '#fff', COL['b'], rx=10, sw=1.6)
s.text(RX + 14, 422, "消息从哪来", 14, weight='700', fill=COL['b'])
src = [
    ("鼠标、键盘", "USB IRQ → input core → input_work_fn 命中测试 → kq"),
    ("拖动 / 移动窗口", "内核自己合成，应用收不到消息（应用卡住也能拖）"),
    ("WM_PAINT", "不排队：upd 非空 + 队列空时由 sys_getmsg 合成"),
    ("激活 / 关闭", "内核发 W32M_ACTIVATE / W32M_CLOSE；任务栏用 SHELLHOOK"),
    ("PostMessage", "顶层窗口 → W32_POST 进 kq；子控件 → 本地队列"),
    ("SendMessage", "不排队：直接调 proc（同线程）"),
    ("WM_TIMER", "库里自己算到期时间，GETMSG 带超时睡"),
    ("终端输出", "term_thread 只 InvalidateRect；文本走 seqlock 共享"),
]
for i, (a, b) in enumerate(src):
    y = 450 + i * 24.5
    s.text(RX + 18, y, a, 11.8, weight='700', fill='#333')
    s.text(RX + 140, y, b, 11, fill='#444')

s.rect(RX, 664, RW, 238, '#fff', COL['g'], rx=10, sw=1.6)
s.text(RX + 14, 688, "子窗口（子控件）在 xv6 里", 14, weight='700', fill=COL['g'])
cl = ["• 只存在于库里：HWND 是 user/win32.c 的结构体，内核 wins[] 只有顶层窗口",
      "• 显示范围被裁在父窗口客户区里（paint_tree 按父窗口剪裁矩形求交）",
      "• 不占自己的表面：画进所属顶层窗口那一行的 back",
      "• 鼠标落在哪个子控件：内核只报顶层窗口坐标，",
      "  translate() 里 deepest_child 再找；键盘给焦点控件",
      "• 子控件自己的消息走本地队列 queue[256]，不进内核",
      "• 父子通知（LBN_DBLCLK → WM_COMMAND）用 SendMessage，",
      "  直接函数调用，同一线程",
      "• Windows 不同：子窗口也在 win32k 的窗口树里，由内核命中"]
for i, t in enumerate(cl):
    s.text(RX + 16, 714 + i * 20.5, t, 11.2, fill='#333')

s.rect(RX, 916, RW, EY + EH - 916, '#fdf6ec', COL['r'], rx=10, sw=1.6)
s.text(RX + 14, 940, "设计要点和代价", 14, weight='700', fill=COL['r'])
pts = [
    "• 内核按进程排队（tgid），不是按线程：windemo 三个线程共用一个 kq，",
    "  只有主线程取消息、拥有窗口；Windows 是每线程一个队列",
    "• WM_PAINT 是状态不是事件：自动合并，最低优先级，输入先处理",
    "• MOUSEMOVE 在内核合并：应用慢也不会积压几百条移动",
    "• 每个顶层窗口一对 back / surf：画一半不会被看到；拖动、遮挡、",
    "  露出全由内核用 surf 重拼，不需要应用重画",
    "• shadow 一块、slot 两块，全系统共用：VSYNC 翻页，不撕裂",
    "• 代价：每次重画 = 系统调用 × 3–4 + 整块 memmove（back→surf→",
    "  shadow→slot），板上 D-cache 关，大窗口重画以毫秒计",
    "• kq 满（128）就丢新消息；应用长时间不取，点击会丢",
    "• GDI 只在 WM_PAINT 里有效（batch_win 为空就丢）；GetDC 退化成失效",
]
for i, t in enumerate(pts):
    s.text(RX + 16, 966 + i * 20.5, t, 11.2, fill='#333')

s.h = int(EY + EH + 20)
out = sys.argv[1] if len(sys.argv) > 1 else "win32-xv6.svg"
with open(out, "w", encoding="utf-8") as f:
    f.write(s.svg())
