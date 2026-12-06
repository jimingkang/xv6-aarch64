#!/usr/bin/env python3
"""windemo's message-driven architecture: the application (two threads),
the user32/gdi32 library in the process (user/win32.c) and the kernel
window manager (kernel/drivers/video/win32k.c), with where messages come
from, how GetMessage picks them, and how one WM_PAINT ends on screen.

  python3 gen_tiny210_windemo_msg.py windemo-msg.svg
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import S, COL  # noqa: E402

W, H = 1800, 960
s = S(W, H)
s.text(W / 2, 36, "windemo 的消息驱动架构：应用 → user32 库 → 内核 win32k → 硬件", 21, 'middle', '700')
s.text(W / 2, 60, "左：谁产生消息、消息走哪条路；右：GetMessage 的取法、一次重画的步骤和要点。"
       "函数名对应 user/windemo.c、user/win32.c、kernel/drivers/video/win32k.c", 12.5, 'middle', fill='#555')

LANES = [(84, 196, "windemo 进程（用户态）", '#eef6f4', 'g'),
         (296, 228, "user32 + gdi32 库（user/win32.c，链接进进程）", '#eef3fb', 'b'),
         (540, 262, "内核 win32k（kernel/drivers/video/win32k.c）", '#f6f0fa', 'p'),
         (818, 104, "驱动 / 硬件", '#f6f6f6', 'k')]
LX, LW = 24, 1146
for y, h, t, f, c in LANES:
    s.rect(LX, y, LW, h, f, COL[c], rx=10, sw=1.2)
    s.text(LX + 12, y + 18, t, 12.5, weight='700', fill=COL[c])


def B(x, y, w, h, title, lines, c, fill='#fff', bs=11.2):
    s.rect(x, y, w, h, fill, COL[c], rx=7, sw=1.6)
    s.text(x + 10, y + 20, title, 13, weight='700', fill=COL[c])
    s.lines(x + 10, y + 39, lines, bs, 16.5, fill='#333')


# ---------------------------------------------------------------- lane A
B(50, 112, 470, 156, "主线程（pid 8）：唯一跑消息循环的线程", [
    "`while(GetMessage(&m,0,0,0) > 0) DispatchMessage(&m);",
    "一个 WndProc 管 5 个窗口，按 hwnd 分发：",
    "  WM_PAINT → paint_desktop / explorer / terminal / system / taskbar",
    "  WM_CHAR（terminal 窗口）→ write(term_master)",
    "  其余 → DefWindowProc（WM_CLOSE → DestroyWindow）",
    "5 个窗口：Desktop · File Explorer · System · Terminal · Taskbar",
], 'g', bs=10.8)
B(560, 112, 170, 156, "sh（pid 9）", ["fork + exec", "stdin/out/err = pty", "从机端", "", "开机先跑：", "echo; pwd; ls /"], 'k')
B(770, 112, 380, 156, "term_thread（pid 10，thread_create，同一地址空间）", [
    "`while(read(term_master, buf, 96) > 0)",
    "  term_seq++（奇数 = 正在写）",
    "  term_put() → term_lines[14][57]",
    "  term_seq++（偶数 = 写完）",
    "  InvalidateRect(terminal_window)",
    "不调 GetMessage、不画图：只发“失效”通知",
], 'g', bs=10.8)
s.arrow([(520, 160), (558, 160)], 'g', "write", 539, 152, lsize=10)
s.arrow([(730, 160), (768, 160)], 'k', "输出", 749, 152, lsize=10)

# ---------------------------------------------------------------- lane B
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
    "  capture 或最深子控件",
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
# translate -> paint (PAINT)
s.arrow([(513, 510), (513, 518), (960, 518), (960, 512)], 'p', "W32M_PAINT", 740, 516, lsize=10)
# dispatch -> WndProc, paint -> WndProc(WM_PAINT)
s.arrow([(740, 324), (740, 286), (470, 286), (470, 270)], 'b', "DispatchMessage → WndProc", 610, 281, lsize=10.5)
s.arrow([(1000, 324), (1000, 296), (420, 296), (420, 270)], 'p', "paint_tree → WndProc(WM_PAINT)", 1100, 291, lsize=10.5)

# ---------------------------------------------------------------- lane C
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
    "命中测试 window_at → 窗口坐标",
    "capture、双击（450 ms / 5 px）",
    "→ post_to：MOVE / DOWN / UP /",
    "   DBLCLK / KEYDOWN / CHAR",
    "拖标题栏：内核改 rc + compose，",
    "  不发消息，应用不参与",
    "关闭按钮 → W32M_CLOSE",
], 'p', bs=10.6)
B(928, 566, 222, 222, "表面与显示", [
    "W32_GDI：命令光栅化进 back",
    "ENDPAINT：back → surf",
    "  → window_to_screen → compose",
    "  → shadow，damage",
    "queue_present → present_fn",
    "  （工作队列 win32k-present）",
    "  → 拷进后台 slot",
    "  → drm_client_flip，等 vblank",
    "全部 CPU memmove（D-cache 关）",
], 'p', bs=10.6)
s.arrow([(209, 510), (209, 564)], 'p', "W32_GETMSG（可能睡）", 214, 540, anchor='start', lsize=10.5)
s.arrow([(150, 564), (150, 512)], 'p', "W32M_*", 145, 540, anchor='end', lsize=10.5)
s.arrow([(396, 618), (370, 618)], 'p')
s.arrow([(396, 736), (370, 736)], 'p')
s.arrow([(666, 618), (630, 618)], 'p', "post_to", 648, 611, lsize=10)
s.arrow([(898, 760), (926, 760)], 'p')
s.arrow([(1100, 510), (1100, 564)], 'b', "W32_GDI / ENDPAINT", 1094, 560, anchor='end', lsize=10.5)
# term_thread -> upd
s.arrow([(1110, 268), (1110, 280), (1160, 280), (1160, 532), (650, 532), (650, 736), (630, 736)], 'g',
        "InvalidateRect → W32_INVALIDATE（跨线程安全：只碰内核 upd，不碰库里的队列和 batch）", 660, 548, anchor='start', lsize=10.5)

# ---------------------------------------------------------------- lane D
B(50, 836, 578, 74, "锁和执行上下文", [
    "wm 睡眠锁：窗口表 / Z 序 / 表面（系统调用、输入工作、present 都要拿）",
    "qlk 自旋锁：消息环（中断侧也会碰）· 应用：主线程 + term_thread",
], 'k', bs=10.8)
B(668, 836, 230, 74, "USB 鼠标 / 键盘", ["EHCI IRQ → usbmouse → input core", "→ win32k_input_event：只入 raw[]"], 'k', bs=10.6)
B(928, 836, 222, 74, "FIMD", ["window 0 扫 slot；VSYNC IRQ 65", "→ vblank，唤醒 flip"], 'k', bs=10.6)
s.arrow([(783, 836), (783, 790)], 'k', "schedule work", 788, 818, anchor='start', lsize=10.5)
s.arrow([(1040, 788), (1040, 834)], 'r', "翻页", 1046, 816, anchor='start', lsize=10.5)

# ---------------------------------------------------------------- right panel
RX, RW = 1196, 580
s.rect(RX, 84, RW, 300, '#fff', COL['o'], rx=10, sw=1.6)
s.text(RX + 14, 108, "一次重画：从 InvalidateRect 到屏幕", 14, weight='700', fill=COL['o'])
steps = [
    ("InvalidateRect(terminal)", "term_thread 或 WndProc 调；内核 upd ∪= r，kick 唤醒"),
    ("GetMessage 醒来", "kq 空 → sys_getmsg 合成 W32M_PAINT"),
    ("paint_toplevel", "BEGINPAINT 拿到 update 区，upd 清空"),
    ("paint_tree → WndProc", "paint_terminal：seqlock 拷 term_lines 快照"),
    ("GDI → batch[]", "FillRect / TextOut 只记命令；满或画完 → W32_GDI"),
    ("内核光栅化", "命令画进窗口的 back 表面（GUI arena）"),
    ("W32_ENDPAINT", "back → surf → compose 进 shadow，记 damage"),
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

s.rect(RX, 664, RW, 246, '#fdf6ec', COL['r'], rx=10, sw=1.6)
s.text(RX + 14, 688, "设计要点和代价", 14, weight='700', fill=COL['r'])
pts = [
    "• 内核按进程排队（tgid），不是按线程：windemo 两个线程共用一个 kq，",
    "  只有主线程取消息；另一线程想让界面变，只能 InvalidateRect / PostMessage",
    "• WM_PAINT 是状态不是事件：自动合并，最低优先级，输入先处理",
    "• MOUSEMOVE 在内核合并：应用慢也不会积压几百条移动",
    "• 拖动、遮挡、露出全由内核用窗口表面重拼：不需要应用重画",
    "• GDI 只在 WM_PAINT 里有效（batch_win 为空就丢）；GetDC 退化成失效",
    "• 代价：每次重画 = 系统调用 × 3–4 + 两次整块 memmove（back→surf、",
    "  shadow→slot），板上 D-cache 关，大窗口重画以毫秒计",
    "• kq 满（128）就丢新消息；应用长时间不取，点击会丢",
]
for i, t in enumerate(pts):
    s.text(RX + 16, 714 + i * 21, t, 11.2, fill='#333')

out = sys.argv[1] if len(sys.argv) > 1 else "windemo-msg.svg"
with open(out, "w", encoding="utf-8") as f:
    f.write(s.svg())
