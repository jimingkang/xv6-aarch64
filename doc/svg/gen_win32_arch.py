#!/usr/bin/env python3
"""xv6 Win32 architecture (Windows NT style split): user32/gdi32 in every
process (user/win32.c), one system call SYS_win32k, and the kernel window
manager kernel/drivers/video/win32k.c -- windows, Z order, per-process
message queues, input routing, GDI rasterizer, compositor and the present
work that hands frames to the vc4 KMS driver through drm_client.h.  Plus
one call-chain panel per operation.  Checked against the 2026-12-04 sources.

  python3 doc/svg/gen_win32_arch.py doc/svg/win32-arch.svg
"""
import sys

W, H = 2000, 1000
MONO = "Menlo,'SF Mono',Consolas,'DejaVu Sans Mono',monospace"
TEAL, BLUE, PURPLE, RED, OR, GREEN, GRAY, IND = (
    "#00796b", "#1f5fae", "#7b3fb3", "#c62828", "#c25a00", "#2e7d32", "#57606a", "#3949ab")
FN = "#6a3fb5"          # function-call labels
out = []


def esc(s):
    return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def text(x, y, s, size=12, fill="#333", anchor="start", bold=False, mono=False):
    fam = f' font-family="{MONO}"' if mono else ""
    out.append(f'<text x="{x}" y="{y}" font-size="{size}" fill="{fill}" text-anchor="{anchor}" '
               f'font-weight="{"bold" if bold else "normal"}"{fam}>{esc(s)}</text>')


def rect(x, y, w, h, fill="#fff", stroke="#888", sw=1.6, rx=9, op=1, dash=None):
    d = f' stroke-dasharray="{dash}"' if dash else ""
    out.append(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="{rx}" fill="{fill}" '
               f'fill-opacity="{op}" stroke="{stroke}" stroke-width="{sw}"{d}/>')


def path(pts, c, sw=1.8, dash=None, end=True, start=False):
    d = f' stroke-dasharray="{dash}"' if dash else ""
    p = " L".join(f"{x},{y}" for x, y in pts)
    m = (' marker-end="url(#ar)"' if end else "") + (' marker-start="url(#ar)"' if start else "")
    out.append(f'<path d="M{p}" fill="none" stroke="{c}" stroke-width="{sw}"{d}{m}/>')


def badge(x, y, n, c, r=11):
    out.append(f'<circle cx="{x}" cy="{y}" r="{r}" fill="{c}"/>')
    text(x, y + 4.2, str(n), 11 if n < 10 else 10, "#fff", "middle", True)


def label(x, y, steps, s, c, fn=None, fn_dy=22):
    """Badges + bold label above a line; function call (mono, purple) below."""
    for i, (n, bc) in enumerate(steps):
        badge(x + 11 + i * 25, y - 4, n, bc)
    text(x + 11 + len(steps) * 25 + 4, y + 1, s, 13, c, "start", True)
    if fn:
        text(x, y + fn_dy, fn, 11, FN, "start", False, True)


def box(x, y, w, h, title, lines, c, fill="#fff"):
    rect(x, y, w, h, fill, c, 1.6, 9)
    text(x + w / 2, y + 22, title, 14.5, c, "middle", True)
    for i, l in enumerate(lines):
        mono = all(ord(ch) < 128 for ch in l)
        text(x + w / 2, y + 42 + i * 17, l, 11.5, "#3b3b3b" if mono else "#333", "middle", False, mono)


def layer(y, h, title, subs, c, fill):
    rect(24, y, 1300, h, fill, c, 1, 12, 0.45)
    text(40, y + 22, title, 14, c, "start", True)
    for i, s in enumerate(subs):
        text(40, y + 40 + i * 16, s, 11, "#666")


def corner_badges(x, y, steps):
    for i, (n, c) in enumerate(steps):
        badge(x + 4 + i * 24, y + 2, n, c)



def band(y, h, title, subs, c, fill):
    rect(24, y, W - 48, h, fill, c, 1, 12, 0.45)
    text(40, y + 22, title, 14, c, "start", True)
    for i, s in enumerate(subs):
        text(40, y + 40 + i * 16, s, 11, "#666")


def card(x, y, w, h, title, lines, c, fill="#fff", tsize=13.5, lsize=11.5, mono_lines=False, n=None):
    rect(x, y, w, h, fill, c, 1.5, 8)
    tx = x + 12
    if n is not None:
        badge(x + 16, y + 16, n, SC[n], 10)
        tx = x + 32
    text(tx, y + 21, title, tsize, c, "start", True)
    for i, l in enumerate(lines):
        mono = mono_lines or all(ord(ch) < 128 for ch in l)
        text(x + 12, y + 40 + i * 16.5, l, lsize, "#333", "start", False, mono)


def tag(x, y, n, s=None, c=None, anchor="start"):
    if s:
        tw = sum(12 if ord(ch) > 0x2000 else 6.6 for ch in s) + 8
        bx = x + 10 if anchor == "start" else x - 10 - tw
        rect(bx, y - 9, tw, 18, "#ffffff", "#ffffff", 0, 4, 0.92)
    badge(x, y, n, SC[n], 10)
    if s:
        if anchor == "start":
            text(x + 14, y + 4, s, 11, c or SC[n], "start", True)
        else:
            text(x - 14, y + 4, s, 11, c or SC[n], "end", True)


STEPS = [(0, "WinInit", BLUE), (1, "CreateWindow", BLUE), (2, "输入", OR), (3, "GetMessage", OR),
         (4, "WM_PAINT + GDI", GREEN), (5, "SetDIBitsToDevice", GREEN), (6, "EndPaint", PURPLE),
         (7, "拖动 / 叠放", PURPLE), (8, "present 上屏", RED), (9, "overlay 平面", RED),
         (10, "explorer 外壳", IND), (11, "关窗 / 退出", GRAY)]
SC = {n: c for n, s, c in STEPS}

# --------------------------------------------------------------- header
text(W / 2, 38, "xv6 Win32 架构：照 Windows NT 分层 —— user32/gdi32 在每个进程里，窗口、消息、输入、绘制、合成在内核 win32k",
     23, "#111", "middle", True)
text(W / 2, 62, "user/win32.c（2090 行，静态链接进每个 GUI 程序）· 一个系统调用 SYS_win32k = 96 · "
     "kernel/drivers/video/win32k.c（1927 行）· 显示经 drm_client.h 交给 vc4 KMS（见 DRM/KMS 图）", 12.5, "#555", "middle")
SX0, SDX = 140, 157
for i in range(len(STEPS) - 1):
    out.append(f'<line x1="{SX0 + i * SDX + 13}" y1="88" x2="{SX0 + (i + 1) * SDX - 13}" y2="88" '
               f'stroke="#c9ced6" stroke-width="2"/>')
for i, (n, s, c) in enumerate(STEPS):
    out.append(f'<circle cx="{SX0 + i * SDX}" cy="88" r="12" fill="{c}"/>')
    text(SX0 + i * SDX, 92.6, str(n), 12 if n < 10 else 11, "#fff", "middle", True)
    text(SX0 + i * SDX, 112, s, 11.5, "#555", "middle")

# --------------------------------------------------------------- bands
band(128, 232, "用户态进程", ["每个 GUI 程序", "一份 win32.o", "", "EL0"], BLUE, "#e3edfb")
band(374, 98, "系统调用", ["svc #0", "x8 = 96"], GRAY, "#f0f1f3")
band(486, 384, "win32k", ["kernel/drivers", "/video/win32k.c", "", "EL1", "", "全局状态，", "一份"], TEAL,
     "#e4f5f2")
band(884, 92, "下层驱动", ["drm_client.h", "bcm2835-dma.c"], IND, "#ebedf9")
band(990, 92, "硬件", ["BCM2837"], RED, "#fdf0f0")

# ---- user space
card(190, 140, 500, 200, "应用进程（各自是普通 xv6 进程）", [
    "notepad · calc · cmd · taskmgr · camview",
    "lvgldemo · imguidemo · glgears · explorer",
    "WinMain：RegisterClass → CreateWindow",
    "  → while(GetMessage) DispatchMessage",
    "WndProc(hwnd, msg, wParam, lParam)",
    "只看见 HWND 和 HDC，从不打开 /dev/fb0，",
    "所以画不到别人的窗口上",
    "explorer = 外壳：桌面 + 任务栏 + 开始菜单",
    "（WS_BOTTOM 桌面，WinSetShell 收通知）",
], BLUE, n=0)
card(710, 140, 600, 200, "user32（user/win32.c 前半）", [
    "windows[128]：顶层 + 子窗口树（parent / child / next）",
    "顶层的 khwnd = 内核句柄；子控件全在用户态，内核不知道",
    "内置类 BUTTON · STATIC · EDIT · LISTBOX · #menu · #msgbox",
    "本地队列 queue[256] + 定时器 timers[32]（GetMessage 里算）",
    "translate：内核消息 → 最深子控件 / 焦点 / capture",
    "PostMessage：顶层走 W32_POST（线程安全），子窗口本地入队",
    "SendMessage = 直接调 proc；DefWindowProc：WM_CLOSE → Destroy",
    "非客户区（拖动、最小化、关闭）在内核里判",
], BLUE, n=3)
card(1330, 140, 630, 200, "gdi32（同一文件后半）", [
    "HDC = 屏幕坐标原点 + clip；颜色直接是 COLORREF 0x00BBGGRR",
    "FillRect · FrameRect · SetPixel · DrawEdge → GDI_FILL",
    "TextOut · DrawText → GDI_TEXT（8×16 字体在内核）",
    "命令攒进 batch[16 KiB]，满了或 paint 结束 → W32_GDI",
    "SetDIBitsToDevice → W32_BLIT（先 flush，保证顺序）",
    "OverlayFrame → W32_OVERLAY（只读句柄，可跨线程）",
    "只能在 WM_PAINT 里画：GetDC/ReleaseDC = InvalidateRect",
    "（NT 的 GDI batching，没有 brush / pen 对象）",
], GREEN, n=4)

# ---- system call
rect(190, 384, 1770, 78, "#fff", GRAY, 1.5, 8)
text(202, 404, "long win32k(int op, long a1, long a2, long a3) —— 一个入口按 op 分发，像 NT 的 NtUser* 服务表"
     "（include/uapi/win32k.h · user/libc_syscall.c）", 13, GRAY, "start", True)
text(202, 424, "窗口：CREATE 1 · DESTROY 2 · SHOW 3 · MOVE 4 · SETTEXT 5 · GETTEXT 6 · GETINFO 7 · ACTIVATE 13 · "
     "GETACTIVE 14 · ENUM 15 · SETSHELL 16 · SCREEN 19", 11.5, "#333")
text(202, 441, "消息：GETMSG 9 · POST 10 · QUIT 17　　　　绘制：INVALIDATE 8 · BEGINPAINT 11 · ENDPAINT 12 · "
     "GDI 18 · BLIT 20 · OVERLAY 21", 11.5, "#333")
text(202, 456, "参数一律 copyin / copyout；句柄 = gen<<8 | (idx+1)，index_of 校验代数；只有 owner（tgid）能画、移动、销毁自己的窗口",
     11, GRAY)

# ---- win32k row 1
card(190, 498, 420, 172, "输入路由", [
    "input core 回调 win32k_input_event",
    "  持设备锁：只入 raw[512] 环（rawlk）",
    "→ w32wq：input_work_fn（进程上下文）",
    "REL_X/Y 先累加，环排空才 mouse_move",
    "  （500 Hz 鼠标不触发 500 次合成）",
    "window_at 命中 → 鼠标消息；双击 450 ms",
    "键：keymap + shift/caps/ctrl → active",
    "有窗口时 tty 不收键（owns_input）",
], OR, n=2)
card(630, 498, 420, 172, "消息队列 struct kq queues[16]", [
    "每进程（tgid）一个，ring[256]，满了丢",
    "MOUSEMOVE / SHELLHOOK 连续的合并",
    "GETMSG：ring 有 → copyout",
    "  空 → 找 upd 非空的窗口，合成 WM_PAINT",
    "  再空 → sleep(q, &qlk)",
    "kick 计数：查过之后又来消息就不睡",
    "超时：delayed_work timer 叫醒",
    "WM_PAINT 不入队，所以永远排在输入后",
], OR, n=3)
card(1070, 498, 430, 172, "窗口管理器 struct kwnd wins[64]", [
    "rc（屏幕）· style · title · owner · seq",
    "upd 待重画（窗口坐标）· painting",
    "surf / back 两块表面，sw × sh × 4",
    "z[]：BOTTOM（桌面）< 普通 < TOPMOST",
    "active · capture · dragw · ncw · shellw",
    "非客户区：拖标题栏、最小化、关闭",
    "  关闭只发 WM_CLOSE，由应用决定",
    "旧句柄：gen++ 后 index_of 失败",
], PURPLE, n=1)
card(1520, 498, 440, 172, "锁与线程", [
    "wm（mutex）：窗口状态 + 合成，开中断跑",
    "  （自旋锁关中断几 ms 会饿死 USB 中断）",
    "qlk（spin）：只管消息环，GETMSG 睡在上面",
    "rawlk（spin）：原始输入环",
    "ovl_mx（mutex）：overlay 决定和翻页排序",
    "  先 ovl_mx 后 wm",
    "w32wq：输入 + 定时器（1 个 worker）",
    "presentwq：上屏（1 个 worker，可睡 vblank）",
], GRAY)

# ---- pixel pipeline
text(340, 700, "像素流水线：应用的一笔画到屏幕要经过的缓冲（每格 = 一块内存）", 13, TEAL, "start", True)
PY, PH = 710, 96
P = [(190, 250, "光栅化 sys_gdi / sys_blit", ["GDI_FILL 填矩形，GDI_TEXT 查字体", "BLIT 逐行 copyin（RGB 序直拷）",
                                              "不持 wm：只有 owner 会画", "命令在内核里逐条执行"], GREEN, 4),
     (462, 220, "back 表面", ["kmalloc(w·h·4)，每窗口一块", "Begin…EndPaint 之间画这里", "合成器不读它"], GREEN, 5),
     (704, 220, "surf 表面（前）", ["EndPaint 把 painting 区", "  从 back memmove 过来", "合成器只读它 → 不闪"], PURPLE, 6),
     (946, 290, "shadow 整屏", ["__get_free_pages：cached、物理连续", "compose：背景 + z[] 自底向上",
                               "window_to_screen：只拷没被盖的块", "改过的区域并进 damage"], PURPLE, 7),
     (1258, 330, "present_fn（presentwq）", ["reg = damage ∪ prev_damage", "→ 后台 buf[1-front]：DMA 通道 4 / memmove",
                                            "软光标画进 buf（shadow 里没有光标）", "drm_client_flip(b) 睡到 vblank"], RED, 8),
     (1610, 350, "scanout ×2 + HVS 平面", ["front / 1-front 轮换，不撕裂", "硬光标：cursor_move 只写寄存器",
                                           "overlay：视频直接在平面上", "（camview 没被遮挡时）"], RED, 9)]
for x, w, t, ls, c, n in P:
    card(x, PY, w, PH, t, ls, c, n=n, tsize=12.5, lsize=10.8)
for (x0, w0, *_), (x1, *_r) in zip(P, P[1:]):
    path([(x0 + w0, PY + 48), (x1 - 2, PY + 48)], TEAL, 2.2)
# overlay bypass
path([(320, PY + PH), (320, 846), (1780, 846), (1780, PY + PH + 2)], RED, 1.8, "6 4")
tag(340, 846, 9, "OverlayFrame → W32_OVERLAY：copyin 进 overlay 缓冲，跳过 back / surf / shadow / scanout", RED)

# ---- lower drivers
card(190, 896, 900, 70, "bcm2835-dma.c：通道 4（2D 拷贝）", [
    "bcm2835_dma_copy(&dma_rect)：shadow → scanout，列宽对齐 16 字节用 128 bit 传输；拷前 dc cvac 清 shadow",
    "dma2d= 开关；没有通道 4 → CPU memmove",
], IND, tsize=12.5, lsize=10.8)
card(1110, 896, 850, 70, "drm_client.h（vc4_firmware_kms.c，内核 KMS 客户端）", [
    "acquire(&fbk) · flip(b) · cursor_set / move · overlay_buffer / set · release",
    "win32k 是 master 时，用户态 drmtest / camdrm 打不开 card0",
], IND, tsize=12.5, lsize=10.8)

# ---- hardware
card(190, 1002, 420, 68, "USB 键盘 / 鼠标", ["DWC2 → usbkbd / usbmouse → input.c", "win32k_input_event(type, code, value)"],
     RED, tsize=12.5, lsize=10.8)
card(630, 1002, 460, 68, "DMA 控制器", ["通道 4：DDR → DDR 的 scanout 帧", "（通道 5 是 vc4_native 写 HVS 用的）"], RED,
     tsize=12.5, lsize=10.8)
card(1110, 1002, 850, 68, "HVS → PixelValve 2 → HDMI", ["主平面 = scanout[front] · 光标平面 · overlay 平面（vc4_native 的 dlist）",
                                                       "vblank → IRQ 42 → flip 返回"], RED, tsize=12.5, lsize=10.8)

# ---- arrows between bands
path([(830, 340), (830, 382)], OR, 2, start=True)
path([(830, 462), (830, 496)], OR, 2, start=True)
tag(842, 366, 3, "GETMSG / POST", OR)
path([(1270, 340), (1270, 382)], PURPLE, 2)
path([(1270, 462), (1270, 496)], PURPLE, 2)
tag(1282, 366, 1, "CREATE / SHOW / MOVE / DESTROY", PURPLE)
path([(1640, 340), (1640, 382)], GREEN, 2)
tag(1652, 366, 4, "GDI / BLIT / BEGIN·ENDPAINT", GREEN)
path([(1510, 462), (1510, 680), (320, 680), (320, 708)], GREEN, 2)
path([(610, 584), (628, 584)], OR, 2)
text(604, 578, "post_to", 10, OR, "end", True)
path([(400, 1002), (400, 986), (176, 986), (176, 584), (188, 584)], OR, 1.8, "5 3")
tag(176, 800, 2, None)
path([(1290, PY + PH), (1290, 870), (640, 870), (640, 894)], IND, 1.8)
path([(1460, PY + PH), (1460, 894)], IND, 2)
text(1470, 878, "drm_client_flip / cursor_move", 10.5, IND, "start", True)
text(650, 886, "copy_to_buffer", 10.5, IND, "start", True)
path([(860, 966), (860, 1000)], RED, 2)
path([(1535, 966), (1535, 1000)], RED, 2)

# ------------------------------------------------- per-step call chains
CH = {
    0: ("win32.c → win32k.c", [
        ("WinInit()", "每个 GUI 程序先调"),
        ("├ k(W32_SCREEN) → sys_win32k", ""),
        ("│ └ ensure_display", "第一次：接管显示"),
        ("│   ├ drm_client_acquire(&fbk)", "成为 master"),
        ("│   ├ shadow = __get_free_pages", "整屏、连续"),
        ("│   ├ drm_client_cursor_set", "hwcur ?"),
        ("│   ├ use_dma = bcm2835_dma_available", ""),
        ("│   └ queue_present", "清屏"),
        ("├ SW/SH = 宽 | 高 << 16", ""),
        ("└ RegisterClass ×6 内置控件类", ""),
    ]),
    1: ("win32.c → win32k.c", [
        ("CreateWindow(cls, title, style, …)", ""),
        ("├ windows[] 占位，挂到 parent->child", ""),
        ("├ SendMessage(WM_CREATE)", "子控件先建好"),
        ("└ 顶层：k(W32_CREATE, &w32_create)", ""),
        ("  └ sys_create", ""),
        ("    ├ ensure_display", "步骤 0"),
        ("    ├ kmalloc surf + back（w·h·4）", ""),
        ("    ├ upd = 整窗", "→ 第一次 WM_PAINT"),
        ("    ├ nwin++ == 0 → compose(全屏)", "清出桌面"),
        ("    ├ raise_win → compose(rc)", ""),
        ("    └ activate → WM_ACTIVATE", "+ shell_notify"),
    ]),
    10: ("user/explorer.c", [
        ("explorer &", "从串口启动"),
        ("├ CreateWindow(\"Desktop\", WS_BOTTOM)", "永远在底"),
        ("├ 任务栏 WS_TOPMOST", ""),
        ("│ └ WinSetShell → W32_SETSHELL", "shellw"),
        ("├ WM_SHELLHOOK（建 / 删 / 激活）", ""),
        ("│ └ WinEnumWindows → W32_ENUM", "+ GETTEXT"),
        ("├ 任务栏按钮 → W32_ACTIVATE / SHOW", "别的进程的窗口"),
        ("├ 开始菜单 TrackPopupMenu", "#menu"),
        ("│ └ spawn(\"/bin/notepad\" …)", "fork + exec"),
        ("└ 关机：KwndPost(WM_CLOSE) 每个窗口", ""),
    ]),
    2: ("input.c → win32k.c", [
        ("usbmouse / usbkbd → input_event", "input.c"),
        ("└ win32k_input_event(type, code, val)", ""),
        ("  ├ raw[rawt++]（rawlk）", "只入队"),
        ("  └ queue_work(w32wq, input_work)", ""),
        ("input_work_fn（持 wm）", ""),
        ("├ REL_X/Y → pdx/pdy，排空后 mouse_move", ""),
        ("│ ├ dragw → 改 rc + compose", "不问应用"),
        ("│ └ 否则 MOUSEMOVE → window_at", "或 capture"),
        ("├ BTN_LEFT → button", ""),
        ("│ ├ 菜单外 → CANCELMODE", ""),
        ("│ └ 标题栏 → dragw / 最小化 / WM_CLOSE", ""),
        ("└ 键 → key：KEYDOWN + CHAR → active", ""),
        ("post_to → ring[tail++]，kick → wakeup", ""),
    ]),
    3: ("win32.c → win32k.c", [
        ("GetMessage(&msg)", ""),
        ("├ 本地 queue 有 → 返回", "子控件、WM_TIMER"),
        ("├ timers 到点 → post_local(WM_TIMER)", ""),
        ("└ k(W32_GETMSG, &km, timeout)", ""),
        ("  └ sys_getmsg", ""),
        ("    ├ ring 有 → copyout", ""),
        ("    ├ 空 → upd 非空的窗口 → WM_PAINT", "合成出来"),
        ("    └ 都没有 → sleep(q, &qlk)", "kick 防丢"),
        ("translate(&km)", ""),
        ("├ PAINT → paint_toplevel", "步骤 4"),
        ("├ 鼠标 → deepest_child / capture", ""),
        ("└ 键 → t->focus → post_local", ""),
        ("DispatchMessage → hwnd->proc(…)", ""),
    ]),
    11: ("win32.c → win32k.c · proc.c", [
        ("WM_CLOSE → DefWindowProc", ""),
        ("└ DestroyWindow → k(W32_DESTROY)", ""),
        ("  └ destroy_locked(i)", ""),
        ("    ├ gen++ · z_remove", "旧句柄失效"),
        ("    ├ 队列里它的消息 hwnd = 0", ""),
        ("    ├ compose(rc) 后 kfree surf/back", ""),
        ("    └ activate_next · shell_notify", ""),
        ("exit → win32k_exit(tgid)", "proc.c"),
        ("└ 剩下的窗口 destroy_locked + 队列", ""),
        ("nwin == 0 → present_fn 画完最后一帧", ""),
        ("└ drm_client_release", "card0 让出"),
    ]),
    4: ("win32.c → win32k.c", [
        ("paint_toplevel(w)", ""),
        ("├ k(W32_BEGINPAINT) → sys_beginpaint", ""),
        ("│ └ upd → painting，upd 清空", ""),
        ("├ paint_tree(w, clip)", ""),
        ("│ ├ paint_frame：边框、标题栏、按钮", ""),
        ("│ ├ 类背景 sfill → batch_cmd", "GDI_FILL"),
        ("│ ├ w->proc(WM_PAINT)", "FillRect / TextOut"),
        ("│ └ 递归子控件（clip 求交）", ""),
        ("├ batch_flush → k(W32_GDI, batch, len)", ""),
        ("│ └ sys_gdi：copyin → 逐条画到 back", "≤ 32 KiB"),
        ("└ k(W32_ENDPAINT)", "步骤 6"),
    ]),
    5: ("win32.c → win32k.c", [
        ("SetDIBitsToDevice(dc, x, y, w, h, px)", "camview · glgears"),
        ("├ batch_flush", "保持先后顺序"),
        ("└ k(W32_BLIT, &w32_blit)", ""),
        ("  └ sys_blit", ""),
        ("    ├ 只许 owner；目标 = back", ""),
        ("    ├ fbk.rgb → 每行 copyin 直进 back", "零转换"),
        ("    └ 否则逐像素 gdi_pixel", "RGB → BGR"),
    ]),
    6: ("win32k.c", [
        ("W32_ENDPAINT", ""),
        ("├ 第一次：painted = 1，整窗", ""),
        ("├ painting 区 back → surf", "双缓冲"),
        ("└ window_to_screen(i, r)", ""),
        ("  ├ 减去上层窗口遮住的块", "≤ 32 片"),
        ("  ├ 每片 surf → shadow memmove", ""),
        ("  └ shadow_to_fb → damage ∪= 片", ""),
        ("    └ queue_present", "步骤 8"),
    ]),
    7: ("win32k.c", [
        ("mouse_move（dragw）/ W32_MOVE", ""),
        ("└ compose(旧 rc ∪ 新 rc)", "不发 WM_PAINT"),
        ("点击 / W32_ACTIVATE → activate(i)", ""),
        ("├ raise_win：z[] 重排 → compose(rc)", ""),
        ("└ 新旧窗口 invalidate", "标题栏变色"),
        ("W32_SHOW(0) → minimized → compose", ""),
        ("compose(s)", ""),
        ("├ 背景色填 shadow", ""),
        ("├ z[] 自底向上 memmove surf", ""),
        ("└ ovl_dirty = 1；shadow_to_fb(s)", ""),
    ]),
    8: ("win32k.c → bcm2835-dma.c · vc4", [
        ("present_fn（presentwq 单 worker）", ""),
        ("├ ovl_mx → wm", ""),
        ("├ b = 1 - front", ""),
        ("├ reg = damage ∪ prev_damage", "另一块缺的"),
        ("├ copy_to_buffer(b, reg)", ""),
        ("│ ├ dc cvac + bcm2835_dma_copy", "通道 4"),
        ("│ └ 无 DMA → 逐行 memmove", ""),
        ("├ 软光标：擦 swcur_in[b]，画新", ""),
        ("├ 解 wm（输入和 syscall 继续）", ""),
        ("└ drm_client_flip(b) → front = b", "睡到 vblank"),
        ("  失败 → single_buf，画前台", ""),
        ("硬光标：drm_client_cursor_move", "只写寄存器"),
    ]),
    9: ("win32.c → win32k.c → vc4", [
        ("OverlayFrame(w, x, y, wd, ht, px)", "camview"),
        ("└ k(W32_OVERLAY) → sys_overlay", ""),
        ("  ├ 别的窗口占着平面 → 0", ""),
        ("  ├ overlay_want_locked", "无遮挡、全在屏"),
        ("  │ 否则 → 0，应用自己 BLIT", "+ 要硬光标"),
        ("  ├ drm_client_overlay_buffer → kva", ""),
        ("  ├ 逐行 copyin 到 kva", ""),
        ("  └ drm_client_overlay_set(b, …, vis)", "HVS 平面"),
        ("被盖住：present_fn 收平面", ""),
        ("└ invalidate 那块 → 应用重画", ""),
    ]),
}
GROUPS = [("建窗口 / 外壳", BLUE, [0, 1, 10]), ("输入 → 消息 / 退出", OR, [2, 3, 11]),
          ("绘制", GREEN, [4, 5, 6]), ("合成 / 上屏", RED, [7, 8, 9])]
SNAME = {n: s for n, s, c in STEPS}
CY0 = 1086
text(W / 2, CY0 + 28, "每个操作的函数调用链（编号与上图一致；右侧灰字 = 说明）", 20, "#111", "middle", True)
text(W / 2, CY0 + 50, "源码：user/win32.c · user/win32.h · user/explorer.c · include/uapi/win32k.h · "
     "kernel/drivers/video/win32k.c · kernel/drivers/input/input.c · kernel/core/proc.c", 12, "#555", "middle")
GAP = 14
NG = len(GROUPS)
GW = (W - 48 - (NG - 1) * GAP) / NG
LH = 15.5
col_bottom = []
for g, (gname, gc, steps) in enumerate(GROUPS):
    gx = 24 + g * (GW + GAP)
    gy = CY0 + 70
    rect(gx, gy, GW, 28, gc, gc, 1, 8, 0.12)
    text(gx + GW / 2, gy + 19, gname, 14, gc, "middle", True)
    py = gy + 38
    for n in steps:
        where, lines = CH[n]
        ph = 50 + LH * len(lines)
        rect(gx, py, GW, ph, "#fff", SC[n], 1.4, 9)
        badge(gx + 18, py + 18, n, SC[n])
        text(gx + 36, py + 23, SNAME[n], 14, SC[n], "start", True)
        text(gx + GW - 10, py + 23, where, 9.5, GRAY, "end")
        for k, (code, note) in enumerate(lines):
            ly = py + 46 + k * LH
            ind = len(code) - len(code.lstrip(" "))
            text(gx + 12 + ind * 6.32, ly, code.lstrip(" ").replace("  ", "  "), 10.5, "#1d1d1d",
                 "start", False, True)
            if note:
                text(gx + GW - 10, ly, note, 10, GRAY, "end")
        py += ph + 10
    col_bottom.append(py)
H = int(max(col_bottom) + 16)

svg = (f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" viewBox="0 0 {W} {H}" '
       f"font-family=\"'PingFang SC','Hiragino Sans GB','Noto Sans CJK SC','WenQuanYi Zen Hei','Helvetica Neue',"
       f"Arial,sans-serif\" font-size=\"13\"><defs><marker id=\"ar\" viewBox=\"0 0 10 10\" refX=\"9\" refY=\"5\" "
       f"markerWidth=\"7\" markerHeight=\"7\" orient=\"auto-start-reverse\"><path d=\"M0,0 L10,5 L0,10 z\" "
       f"fill=\"context-stroke\"/></marker></defs><rect width=\"{W}\" height=\"{H}\" fill=\"#fafbfc\"/>\n"
       + "\n".join(out) + "\n</svg>\n")
with open(sys.argv[1] if len(sys.argv) > 1 else "doc/svg/win32-arch.svg", "w", encoding="utf-8") as f:
    f.write(svg)
