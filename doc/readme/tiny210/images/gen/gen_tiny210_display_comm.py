#!/usr/bin/env python3
"""Tiny210 display + input communication diagram: who talks to whom when a
window is drawn, flipped at vblank and the mouse pointer moves.  Lanes =
user space, system call / character devices, win32k (in-kernel DRM client),
DRM core (drm_simple_kms.c), drivers (exynos_drm_fimd.c, s3c-fb.c, EHCI /
usbmouse / input core), hardware; right panel = DDR layout of the GUI arena
and the FIMD frame-buffer reserve; bottom = call chain per step.
Style follows rpi3-VideoCore doc/svg/gen_drm_kms_arch.py.  Checked against
the claude/tiny210-drm sources (2026-12-06).

  python3 gen_tiny210_display_comm.py display-comm.svg
"""
import sys

W = 2400
MONO = "Menlo,'SF Mono',Consolas,'DejaVu Sans Mono',monospace"
TEAL, BLUE, PURPLE, RED, OR, GREEN, GRAY, IND = (
    "#00796b", "#1f5fae", "#7b3fb3", "#c62828", "#c25a00", "#2e7d32", "#57606a", "#3949ab")
FN = "#6a3fb5"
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


def tw(s, size):
    return sum(size if ord(ch) > 0x2000 else size * 0.6 for ch in s)


def label(x, y, steps, s, c, fn=None, fn_dy=17, anchor="start"):
    """Badges + bold label (what is passed); function call (mono purple) below."""
    n = len(steps)
    width = n * 24 + 4 + tw(s, 12)
    if fn:
        width = max(width, tw(fn, 10.5))
    x0 = x if anchor == "start" else x - width
    rect(x0 - 4, y - 14, width + 8, (fn_dy + 8) if fn else 20, "#ffffff", "#ffffff", 0, 4, 0.9)
    for i, (k) in enumerate(steps):
        badge(x0 + 10 + i * 24, y - 4, k, SC[k], 10)
    text(x0 + n * 24 + 4, y + 1, s, 12, c, "start", True)
    if fn:
        text(x0, y + fn_dy, fn, 10.5, FN, "start", False, True)


def card(x, y, w, h, title, lines, c, fill="#fff", tsize=13.5, lsize=11.2, mono_lines=False, steps=()):
    rect(x, y, w, h, fill, c, 1.5, 8)
    tx = x + 10
    for i, k in enumerate(steps):
        badge(x + 16 + i * 22, y + 15, k, SC[k], 9.5)
    tx = x + 10 + len(steps) * 22
    text(tx, y + 20, title, tsize, c, "start", True)
    for i, l in enumerate(lines):
        mono = mono_lines or all(ord(ch) < 128 for ch in l)
        text(x + 10, y + 38 + i * 16, l, lsize, "#333", "start", False, mono)


def band(y, h, title, subs, c, fill, x=24, w=1556):
    rect(x, y, w, h, fill, c, 1, 12, 0.45)
    text(x + 14, y + 22, title, 14, c, "start", True)
    for i, s in enumerate(subs):
        text(x + 14, y + 40 + i * 15, s, 10.5, "#666")


STEPS = [(0, "注册 card0", PURPLE), (1, "open + mmap", BLUE), (2, "PAGE_FLIP", BLUE),
         (3, "建窗 / 接管", TEAL), (4, "GDI 画 back", TEAL), (5, "EndPaint 合成", TEAL),
         (6, "present 拷贝", RED), (7, "写影子寄存器", RED), (8, "VSYNC → 唤醒", RED),
         (9, "鼠标报告", OR), (10, "光标 window 4", OR), (11, "释放 / close", GRAY),
         (12, "fbcon / fb0", GRAY)]
SC = {n: c for n, s, c in STEPS}

# --------------------------------------------------------------- header
text(W / 2, 38, "Tiny210 显示通信逻辑：win32 应用 / drmtest → win32k → DRM 核心 → exynos FIMD KMS → "
     "S70 LCD，USB 鼠标 → window 4 光标", 23, "#111", "middle", True)
text(W / 2, 62, "S5PV210 Cortex-A8（ARM32）· 没有 GPU、没有拷贝引擎：像素全靠 CPU 写 · 边上的圆圈 = 步骤号（下方调用链同号）"
     " · 边上方 = 传什么，边下方（紫色等宽）= 函数调用", 12.5, "#555", "middle")
SX0, SDX = 120, 180
for i in range(len(STEPS) - 1):
    out.append(f'<line x1="{SX0 + i * SDX + 13}" y1="90" x2="{SX0 + (i + 1) * SDX - 13}" y2="90" '
               f'stroke="#c9ced6" stroke-width="2"/>')
for i, (n, s, c) in enumerate(STEPS):
    out.append(f'<circle cx="{SX0 + i * SDX}" cy="90" r="12" fill="{c}"/>')
    text(SX0 + i * SDX, 94.6, str(n), 12 if n < 10 else 11, "#fff", "middle", True)
    text(SX0 + i * SDX, 114, s, 11.5, "#555", "middle")

# --------------------------------------------------------------- lanes
L1, L2, L3, L4, L5, L6 = 132, 266, 372, 548, 790, 946
band(L1, 112, "用户空间", ["user/"], TEAL, "#e4f5f2")
band(L2, 80, "系统调用 /", ["字符设备"], GREEN, "#e8f4e8")
band(L3, 150, "win32k.c", ["内核 DRM 客户端", "", "sleeplock wm", "spinlock qlk", "2 个工作队列"], TEAL, "#e4f5f2")
band(L4, 216, "DRM 核心", ["drm_drv.c", "drm_simple_kms.c"], BLUE, "#e3edfb")
band(L5, 130, "驱动", ["exynos_drm", "_fimd.c", "s3c-fb.c", "ehci-hcd.c", "usbmouse.c"], PURPLE, "#f1eafa")
band(L6, 160, "硬件", ["S5PV210", "Tiny210", "+ S70"], RED, "#fdf0f0")

# ---- L1 user
card(150, L1 + 12, 350, 88, "drmtest（用户态 DRM master）", [
    "open card0 → CREATE_DUMB ×2 → mmap",
    "画后台 slot → PAGE_FLIP（睡到 vblank）",
    "WAIT_VBLANK · -k N 秒 · close"], BLUE, steps=(1, 2))
card(530, L1 + 12, 600, 88, "windemo · explorer · notepad · calc · cmd · taskmgr（user/win32.c = user32）", [
    "CreateWindow → W32_CREATE；GetMessage → W32_GETMSG（睡在消息队列）",
    "WM_PAINT：BeginPaint → GDI 批处理（FillRect/TextOut…）→ W32_GDI / W32_BLIT",
    "EndPaint → W32_ENDPAINT：内核把 back 合成到屏上（应用不碰显存）"], TEAL, steps=(3, 4, 5))
card(1160, L1 + 12, 400, 88, "sh · 内核 printf（文本控制台）", [
    "fbcon.c 在 slot 0 用 8×16 字体画字",
    "有 master（drmtest 或 win32k）时 fbcon_pause(1)",
    "计数归零才恢复：清屏、从左上角重画"], GRAY, steps=(12,))

# ---- L2 syscall / chrdev
card(150, L2 + 10, 350, 60, "/dev/dri/card0（major DRM = 6）", [
    "drm_fops → kms_open · kms_ioctl · kms_mmap"], GREEN, lsize=10.8)
card(530, L2 + 10, 600, 60, "SYS_win32k → sys_win32k(op, a1, a2, a3)", [
    "CREATE · GETMSG · GDI · BLIT · BEGINPAINT · ENDPAINT · MOVE · DESTROY · ENUM"], GREEN, lsize=10.8)
card(1160, L2 + 10, 400, 60, "/dev/fb0（s3c-fb，fb 框架）", [
    "fb_open · fb_mmap · FBIOPAN_DISPLAY → s3c_fb_pan"], GREEN, lsize=10.8)

# ---- L3 win32k
card(230, L3 + 12, 270, 126, "输入 input_work_fn", [
    "raw 队列（RAWQ 256，自旋锁）",
    "mouse_move：mx/my 夹在屏内",
    "button：命中测试 window_at",
    "  → post_win(W32M_LBUTTON…)",
    "cursor_update()",
    "  → drm_client_cursor_move"], OR, lsize=10.8, steps=(9,))
card(530, L3 + 12, 270, 126, "窗口 + 消息", [
    "wins[32] · z 序 · active",
    "每进程消息队列 kq",
    "post_to → kick → wakeup",
    "GETMSG 睡眠；超时用",
    "  delayed_work timer_fn",
    "ensure_display（首个窗口）"], TEAL, lsize=10.8, steps=(3,))
card(830, L3 + 12, 300, 126, "GDI + 合成（GUI arena）", [
    "W32_GDI：解释批处理 → 画进 back",
    "ENDPAINT：back → surf（双缓冲）",
    "  → window_to_screen：只拷没被",
    "    上层窗口挡住的部分 → shadow",
    "compose(s)：整块重合成（移动/关闭）",
    "damage ∪= 改动区 → queue_present"], TEAL, lsize=10.8, steps=(4, 5))
card(1160, L3 + 12, 400, 126, "present_fn（工作队列 win32k-present）", [
    "b = 后台 slot（1 − front）",
    "reg = damage ∪ prev_damage（两块 slot 都要补齐）",
    "copy_to_buffer(b, reg)：shadow → slot，逐行 memmove",
    "  （D-cache 关：CPU 写直达 DDR，不用刷 cache）",
    "drm_client_flip(b) 睡到 vblank → front = b",
    "nwin == 0 → drm_client_release（交还显示）"], RED, lsize=10.8, steps=(6, 11))

# ---- L4 DRM core
rect(230, L4 + 10, 1330, 40, "#ffffff", BLUE, 1.5, 8)
text(242, L4 + 35, "drm_client_*（kernel/drm_client.h，内核客户端 API，不经 card0）：", 12.5, BLUE, "start", True)
text(700, L4 + 35, "acquire  ·  flip(index)  ·  cursor_set(argb,w,h,hx,hy)  ·  cursor_move(x,y,vis)  ·  "
     "release  ·  overlay_* = -1（无 overlay 平面）", 11.5, "#333", "start", False, True)
card(230, L4 + 72, 360, 132, "对象模型 + 单一 master", [
    "CRTC 1 · connector 2（DPI）· encoder 3",
    "1 个模式：800×480 面板时序",
    "dumb：handle = slot+1，最多 2 个，不分配",
    "fb_id = 0x100 + slot；须等于 scanout",
    "kms.master = user_file | kclient_file",
    "已有 master → open / acquire 返回 -1"], BLUE, lsize=10.8, steps=(1, 3))
card(620, L4 + 72, 400, 132, "commit_locked(slot, &seq)", [
    "调用者持 commit_lock（睡眠锁，串行化提交）",
    "funcs->set_scanout(d, slot)",
    "vblank_wait()：sleep(&vbl_count)",
    "  100 ms（10 tick）没来 → 返回 -1",
    "  连续 3 次超时 → 改用定时器 vblank",
    "PAGE_FLIP / client_flip / release 都走这里"], BLUE, lsize=10.8, steps=(2, 7))
card(1050, L4 + 72, 510, 132, "vblank 计数", [
    "drm_simple_handle_vblank：vbl_count++ · wakeup(&vbl_count)",
    "IRQ 来源：fimd_irq（IRQ 65，板上实测 16.9 ms ≈ 59.3 Hz）",
    "定时器替身：drm_vblank_timer_tick（timer4，100 Hz tick，",
    "  按 refresh 换算周期；QEMU 和 IRQ 失效时用）",
    "WAIT_VBLANK → vbl_count；PAGE_FLIP 返回 sequence",
    "没有 event 队列：翻页是同步的（睡到 vblank）"], BLUE, lsize=10.8, steps=(8,))

# ---- L5 drivers
card(230, L5 + 12, 360, 106, "EHCI → usbmouse → input core", [
    "ehci_irq（IRQ 55）→ usb_hcd_giveback_urb",
    "usbmouse_irq → queue_work(usbmouse_wq)",
    "usbmouse_rx_work：REL_X/Y/WHEEL · BTN_*",
    "input_queue_locked → evdev + win32k 钩子"], OR, lsize=10.8, steps=(9,))
card(620, L5 + 12, 400, 106, "fimd_set_scanout → s3c_fb_set_scanout(pa)", [
    "VIDW00ADD0B0 = pa（window 0 起始）",
    "VIDW00ADD1B0 = pa + 800×480×4（结束）",
    "写的是影子寄存器：下一个 VSYNC 才锁存",
    "  → 换 slot 不撕裂，也不用 CPU 拷贝"], PURPLE, lsize=10.8, steps=(7,))
card(1050, L5 + 12, 240, 106, "fimd_cursor_move", [
    "PROTECT4 置位",
    "VIDOSD4A/B = 位置",
    "VIDW04ADD0B0/1B0/ADD2",
    "清 PROTECT4：一起锁存"], OR, lsize=10.8, steps=(10,))
card(1320, L5 + 12, 240, 106, "fimd_irq", [
    "读 VIDINTCON1",
    "INTFRMPND → 写 1 清",
    "  → handle_vblank",
    "16 次无挂起位 → 退定时器"], RED, lsize=10.8, steps=(8,))

# ---- L6 hardware
card(230, L6 + 12, 360, 112, "USB：罗技接收器 046d:c534", [
    "接口 0 = 键盘（usbkbd），接口 1 = 鼠标",
    "→ USB2514 hub（高速，分割事务）",
    "→ EHCI 周期调度：每个中断端点一个 QH",
    "报告 DMA 写进 DDR → IRQ 55"], RED, lsize=10.8, steps=(9,))
card(620, L6 + 12, 540, 112, "FIMD 显示控制器（寄存器 0xF8000000）", [
    "Window 0 DMA：按 VIDW00ADD0B0..ADD1B0 从 DDR 读一帧（AXI 主设备）",
    "Window 4：72×64 ARGB 光标，每像素 alpha 混合在 window 0 之上",
    "时序发生器：VCLK = HCLK_DSYS / (CLKVAL+1) ≈ 27.8 MHz",
    "VSYNC：影子寄存器锁存 + 帧中断（VIC2 bit 1 = IRQ 65）"], RED, lsize=10.8, steps=(7, 8, 10))
card(1190, L6 + 12, 175, 112, "VIC0..3", [
    "IRQ 65 LCD VSYNC",
    "IRQ 55 EHCI",
    "IRQ 25 timer4",
    "→ nIRQ → CPU"], RED, lsize=10.8)
card(1385, L6 + 12, 175, 112, "S70 LCD", [
    "800×480 RGB 并口",
    "VD[23:0] HSYNC",
    "VSYNC VDEN VCLK",
    "GPF0..3 功能 2"], RED, lsize=10.8)

# --------------------------------------------------------------- arrows
# drmtest -> card0 -> objects (channel x=170)
path([(325, L1 + 100), (325, L2 + 8)], BLUE, 2)
label(335, L2 - 6, [1, 2], "open · ioctl · mmap", BLUE)
path([(170, L2 + 70), (170, L4 + 140), (228, L4 + 140)], BLUE, 2)
label(34, L4 + 96, [1, 2], "card0 →", BLUE, "kms_ioctl", 16)
path([(590, L4 + 140), (618, L4 + 140)], BLUE, 2)
# apps -> sys_win32k -> win32k
path([(830, L1 + 100), (830, L2 + 8)], TEAL, 2)
label(842, L2 - 6, [3, 4, 5], "W32_CREATE · W32_GDI · W32_ENDPAINT", TEAL)
path([(665, L2 + 70), (665, L3 + 10)], TEAL, 2)
path([(980, L2 + 70), (980, L3 + 10)], TEAL, 2)
label(990, L3 - 6, [4, 5], "GDI 批处理 / 结束绘制", TEAL)
path([(600, L3 + 10), (600, L2 + 72)], TEAL, 1.6, "5 3")
text(560, L3 - 6, "GETMSG 返回 WM_*", 11, TEAL, "middle", True)
# input -> message queue
path([(500, L3 + 82), (528, L3 + 82)], OR, 2)
# compose -> present
path([(1130, L3 + 120), (1158, L3 + 120)], TEAL, 2)
# win32k -> drm_client strip
path([(665, L3 + 138), (665, L4 + 8)], TEAL, 2)
label(675, L4 - 8, [3], "drm_client_acquire：master = kclient_file", TEAL)
path([(1360, L3 + 138), (1360, L4 + 8)], RED, 2)
label(1370, L4 - 8, [6], "drm_client_flip(b)", RED)
path([(365, L3 + 138), (365, L4 + 8)], OR, 2)
label(375, L4 - 22, [10], "cursor_move(mx, my, 1)", OR)
# strip -> commit, strip -> cursor
path([(820, L4 + 50), (820, L4 + 70)], RED, 2)
path([(1036, L4 + 50), (1036, L4 + 180), (1036, L5 - 4), (1170, L5 - 4), (1170, L5 + 10)], OR, 2)
label(1045, L5 - 20, [10], "funcs->cursor_move", OR)
# commit -> set_scanout
path([(820, L4 + 204), (820, L5 + 10)], RED, 2)
label(830, L4 + 232, [7], "funcs->set_scanout(d, slot)", RED)
# set_scanout -> FIMD
path([(820, L5 + 118), (820, L6 + 10)], RED, 2)
label(830, L5 + 146, [7], "VIDW00ADD0B0 / ADD1B0", RED)
path([(1170, L5 + 118), (1170, L5 + 136), (1100, L5 + 136), (1100, L6 + 10)], OR, 2)
label(1110, L5 + 152 - 6, [10], "VIDOSD4A/B", OR)
# FIMD -> VIC -> fimd_irq -> vblank -> commit wake
path([(1160, L6 + 100), (1188, L6 + 100)], RED, 2)
path([(1278, L6 + 10), (1278, L6 - 6), (1440, L6 - 6), (1440, L5 + 120)], RED, 2)
label(1290, L6 - 16, [8], "IRQ 65", RED)
path([(1440, L5 + 10), (1440, L4 + 206)], RED, 2)
label(1432, L5 - 10, [8], "drm_simple_handle_vblank", RED, anchor="end")
path([(1048, L4 + 120), (1022, L4 + 120)], RED, 2)

# FIMD -> LCD (under VIC)
path([(1000, L6 + 124), (1000, L6 + 144), (1472, L6 + 144), (1472, L6 + 126)], RED, 2)
text(1236, L6 + 140, "RGB 并口：VD[23:0] + HSYNC/VSYNC/VDEN/VCLK", 10.5, RED, "middle", True)
# USB -> EHCI/usbmouse -> input core -> win32k (channel x=205)
path([(410, L6 + 12), (410, L5 + 120)], OR, 2)
label(420, L6 - 6, [9], "IRQ 55：鼠标报告", OR)
path([(230, L5 + 66), (205, L5 + 66), (205, L3 + 70), (228, L3 + 70)], OR, 2)
label(40, L4 + 200 - 2, [9], "win32k_input_event", OR)

# fbcon / fb0 -> slot 0 (dashed, to memory panel)

# --------------------------------------------------------------- DDR panel
PX, PY, PW, PH = 1610, L1, 766, L6 + 160 - L1
rect(PX, PY, PW, PH, "#ffffff", "#444", 1.6, 12)
text(PX + PW / 2, PY + 26, "DDR2（0x20000000 起）· 显示相关的两块", 16, "#111", "middle", True)
text(PX + PW / 2, PY + 46, "内核身份映射：kva = pa · 1 MiB 段 · D-cache 关（SCTLR.C = 0），只开 I-cache", 11.5, "#555", "middle")
# arena
ax, ay = PX + 18, PY + 62
rect(ax, ay, PW - 36, 252, "#e8f4e8", GREEN, 1.6, 10)
text(ax + 12, ay + 22, "0x27000000  GUI arena 16 MiB · win_alloc / win_free（页串）· 在 PHYSTOP 之上，kalloc 拿不到", 13.5, GREEN, "start", True)
card(ax + 12, ay + 36, 340, 96, "shadow（整屏合成结果）", [
    "800×480×4 = 1.5 MiB",
    "window_to_screen / compose 写",
    "present_fn 读 → 拷进后台 slot"], GREEN, lsize=10.8, steps=(5, 6))
card(ax + 366, ay + 36, 352, 96, "每个窗口两块（w×h×4）", [
    "back：GDI / BLIT 往这里画",
    "surf：前台，合成器只读它",
    "ENDPAINT：back → surf（不闪）"], GREEN, lsize=10.8, steps=(4, 5))
card(ax + 12, ay + 144, 706, 96, "为什么分两块内存", [
    "D-cache 整体关闭（只开 I-cache）：arena 和 slot 都是 Normal 不可缓存，CPU 读写直达 DDR",
    "arena 只给 CPU 用，FIMD 不读：在这里合成，屏上的 slot 永远是完整的一帧（不撕裂）",
    "move / 关窗：compose 从各窗口 surf 重拼 shadow，不需要应用重画（无 WM_PAINT 往返）"],
    GRAY, lsize=10.8)
# fb reserve
fy = ay + 268
rect(ax, fy, PW - 36, 330, "#fdf0f0", RED, 1.6, 10)
text(ax + 12, fy + 22, "0x28000000  帧缓冲保留区 4 MiB · 不可缓存 · s3c-fb 资源 [1]", 13.5, RED, "start", True)
sw_ = 330
card(ax + 12, fy + 36, sw_, 118, "slot 0   0x28000000", [
    "800×480×4 = 0x177000 B",
    "fbcon / /dev/fb0 的画面",
    "DRM handle 1 · fb_id 0x100",
    "client_acquire / release",
    "  都先 commit(0)"], RED, lsize=10.8, steps=(12,))
card(ax + 12 + sw_ + 46, fy + 36, sw_, 118, "slot 1   0x28200000", [
    "1 MiB 对齐（mmap 用 1 MiB 段）",
    "DRM handle 2 · fb_id 0x101",
    "fb0 平移的第二帧在 +1.5 MiB，",
    "  和 slot 1 重叠：两者别同时用",
    "结束于 0x28377000"], RED, lsize=10.8)
path([(ax + 12 + sw_, fy + 82), (ax + 12 + sw_ + 44, fy + 82)], RED, 2, start=True)
text(ax + 12 + sw_ + 23, fy + 74, "翻页", 10.5, RED, "middle", True)
card(ax + 12, fy + 166, 330, 66, "光标缓冲  0x28377000", [
    "72×64×4 = 18 KiB，图像在第 4 列起",
    "window 4 的 VIDW04ADD0B0 指向这里"], OR, lsize=10.8, steps=(10,))
card(ax + 12 + sw_ + 46, fy + 166, 330, 66, "0x28400000 = 保留区末尾", [
    "再往上没有映射：越界访问在这里出错",
    "（2026-12-06 compose 负长度 memmove）"], GRAY, lsize=10.8)
# front/back cycle
cy = fy + 248
text(ax + 12, cy + 10, "两块 slot 的角色轮换（win32k 和 drmtest 一样）", 12.5, "#111", "start", True)
for i, (t, c, sub) in enumerate((("后台 back", TEAL, "CPU 写：copy_to_buffer / 用户 mmap"),
                                ("待锁存", RED, "已写进影子寄存器，等 VSYNC"),
                                ("前台 front", BLUE, "FIMD window 0 DMA 正在扫描"))):
    bx = ax + 12 + i * 240
    rect(bx, cy + 20, 200, 50, "#fff", c, 1.5, 8)
    text(bx + 100, cy + 40, t, 12.5, c, "middle", True)
    text(bx + 100, cy + 58, sub, 9.8, "#444", "middle")
    if i < 2:
        path([(bx + 200, cy + 45), (bx + 238, cy + 45)], c, 1.8)
text(ax + 12 + 340, cy + 16, "⑦ set_scanout", 10.5, RED, "middle", True)
text(ax + 12 + 580, cy + 16, "⑧ VSYNC", 10.5, RED, "middle", True)
# three aliases
zy = fy + 346
rect(ax, zy, PW - 36, 168, "#f6f8fa", GRAY, 1.2, 10)
text(ax + 12, zy + 22, "同一块 slot 的三个视角", 13.5, "#111", "start", True)
rows = [("内核", "kva = pa = 0x28000000 / 0x28200000（身份映射，不可缓存）", "win32k · fbcon · fimd"),
        ("用户", "drmtest：mmap(card0, offset = slot × 1 MiB) → remap_pfn_range", "MAP_DUMB 给 offset"),
        ("FIMD", "物理地址写进 VIDW00ADD0B0；window 4 → 0x28377000 起", "AXI 主设备 DMA 读"),
        ("arena", "只有内核看得到：应用通过 W32_GDI/BLIT 间接写，不 mmap", "和 rpi3 不同：无 DMA 拷贝")]
for i, (a, b, c) in enumerate(rows):
    yy = zy + 46 + i * 28
    text(ax + 14, yy, a, 12, BLUE, "start", True)
    text(ax + 70, yy, b, 11, "#333", "start", False, all(ord(ch) < 128 for ch in b))
    text(ax + PW - 50, yy, c, 10.5, GRAY, "end")
# arrows into panel
path([(1560, L1 + 60), (1590, L1 + 60), (1590, fy + 56), (ax + 10, fy + 56)], GRAY, 1.6, "5 3")
path([(1560, L2 + 40), (1590, L2 + 40)], GRAY, 1.6, "5 3", end=False)
path([(1560, L3 + 76), (1600, L3 + 76), (1600, fy + 92), (ax + 10, fy + 92)], RED, 2)
label(1566, L3 + 64, [6], "", RED)
text(1592, L3 + 96, "CPU 写", 10, RED, "end", True)
path([(890, L6 + 124), (890, L6 + 152), (1594, L6 + 152), (1594, fy + 128), (ax + 10, fy + 128)], RED, 2,
     start=True, end=False)
text(1240, L6 + 166 - 2, "⑦⑧ window 0 DMA 读前台 slot（每帧 1.5 MiB）", 10.5, RED, "middle", True)

# footer notes
fy2 = L6 + 186
notes = [
    "只有一个 master：win32k 运行时 drmtest 打不开 card0（-1），反之 drmtest 占着时 W32_CREATE 失败；最后一个窗口关掉 → "
    "present_fn 调 drm_client_release → commit(0)、藏光标、fbcon_pause(0) 恢复控制台。",
    "QEMU（cubieboard 替身）：FIMD 寄存器是一块 RAM（fimd-ram，s3c_fb_hw.emulated），没有 IRQ 65 → 定时器 vblank；没有 window 4 → "
    "win32k 退回软件光标（draw_sw_cursor 画进 slot）。",
    "源码：kernel/drivers/video/win32k.c · kernel/drivers/gpu/drm/{drm_drv.c, drm_simple_kms.c, exynos/exynos_drm_fimd.c} · "
    "kernel/drivers/video/fbdev/{s3c-fb.c, fbcon.c} · kernel/drivers/usb/host/ehci-hcd.c · kernel/drivers/hid/usbhid/usbmouse.c "
    "· kernel/input.c · user/win32.c"]
for i, n in enumerate(notes):
    text(30, fy2 + i * 19, n, 11.5, "#444" if i < 2 else "#777")

# ------------------------------------------------- per-step call chains
CH = {
    0: ("s3c-fb.c → exynos_drm_fimd.c", [
        ("module_init_ord(\"s3c-fb\", …, 1)", ""),
        ("└ s3c_fb_probe", ""),
        ("  ├ VIDTCON0..2 · WINCON0 · VIDW00ADD*", "时序 + window 0"),
        ("  ├ VIDCON0 = CLKVAL | ENVID", "开扫描"),
        ("  ├ fbcon_register(slot 0)", ""),
        ("  └ register_framebuffer → /dev/fb0", ""),
        ("module_init_ord(\"exynos-drm-fimd\", …, 20)", ""),
        ("└ fimd_kms_init", ""),
        ("  ├ s3c_fb_get_hw · nbuf = 2", "slot 1 MiB 对齐"),
        ("  ├ fimd_cursor_init", "window 4，QEMU 跳过"),
        ("  ├ request_irq(65, fimd_irq)", "VIDINTCON0"),
        ("  └ drm_simple_display_register", ""),
        ("    └ drm_dev_register → card0", "major 6"),
    ]),
    1: ("drm_drv.c → drm_simple_kms.c", [
        ("open(\"/dev/dri/card0\")", ""),
        ("└ drm_open_file → kms_open", ""),
        ("  ├ kms.master ? → -1", "单 master"),
        ("  ├ master_take(&user_file)", ""),
        ("  └ fbcon_pause(1)", ""),
        ("ioctl(CREATE_DUMB) → kms_create_dumb", ""),
        ("└ paddr = buf_pa[slot]", "不分配"),
        ("ioctl(MAP_DUMB) → offset = slot·span", ""),
        ("mmap → kms_mmap", ""),
        ("└ remap_pfn_range(paddr)", "1 MiB 段"),
        ("ioctl(ADDFB) → fb_id = 0x100+slot", ""),
    ]),
    2: ("drm_simple_kms.c", [
        ("ioctl(PAGE_FLIP) → kms_page_flip", ""),
        ("└ kms_show_fb(fb, &seq)", ""),
        ("  ├ acquiresleep(commit_lock)", ""),
        ("  ├ commit_locked(slot)", "步骤 7、8"),
        ("  └ current_fb = fb->id", ""),
        ("copyout(p.sequence)", "同步返回"),
        ("ioctl(WAIT_VBLANK) → kms_wait_vblank", ""),
        ("└ vblank_wait", ""),
    ]),
    3: ("win32.c → win32k.c → drm", [
        ("CreateWindow → k(W32_CREATE)", "user32"),
        ("└ sys_win32k → sys_create", ""),
        ("  ├ ensure_display（第一次）", ""),
        ("  │ ├ drm_client_acquire(&fbk)", "master"),
        ("  │ ├ shadow = win_alloc(1.5 MiB)", ""),
        ("  │ └ drm_client_cursor_set", "12×19 箭头"),
        ("  ├ surf/back = win_alloc(w·h·4)", "各一块"),
        ("  └ wins[i] · z 序 · post WM_PAINT", ""),
    ]),
    4: ("win32.c → win32k.c", [
        ("WM_PAINT → BeginPaint", ""),
        ("└ k(W32_BEGINPAINT) → sys_beginpaint", ""),
        ("  └ painting ∪= upd", "交回更新区"),
        ("FillRect / TextOut …", "攒进批处理"),
        ("└ k(W32_GDI, buf, len) → sys_gdi", "≤ 32 KiB"),
        ("  └ 逐条画进 w->back", ""),
        ("StretchBlt → k(W32_BLIT) → sys_blit", ""),
        ("└ copyin 用户像素 → back", ""),
    ]),
    5: ("win32k.c", [
        ("EndPaint → k(W32_ENDPAINT)", ""),
        ("├ cp = risect(painting, 窗口)", "空则跳过"),
        ("├ memmove back → surf", "逐行"),
        ("└ window_to_screen(i, r)", ""),
        ("  ├ 去掉上层窗口挡住的块", "≤ 32 块"),
        ("  ├ memmove surf → shadow", ""),
        ("  └ shadow_to_fb → damage ∪= r", ""),
        ("    └ queue_present()", ""),
        ("移动 / 关闭：compose(s)", "从所有 surf 重拼"),
    ]),
    6: ("win32k.c", [
        ("present_fn（win32k-present 队列）", ""),
        ("├ acquiresleep(wm)", ""),
        ("├ b = 1 − front", "后台"),
        ("├ reg = damage ∪ prev_damage", ""),
        ("├ copy_to_buffer(b, reg)", "shadow → slot"),
        ("├ 无硬件光标 → draw_sw_cursor", "QEMU"),
        ("├ releasesleep(wm)", "输入可并行"),
        ("└ drm_client_flip(b)", "步骤 7"),
    ]),
    7: ("drm_simple_kms.c → fimd → s3c-fb", [
        ("drm_client_flip(b)", ""),
        ("└ acquiresleep(commit_lock)", ""),
        ("  └ commit_locked(b)", ""),
        ("    ├ fimd_set_scanout(d, b)", ""),
        ("    │ └ s3c_fb_set_scanout(pa)", ""),
        ("    │   ├ VIDW00ADD0B0 = pa", "影子"),
        ("    │   └ VIDW00ADD1B0 = pa+frame", ""),
        ("    └ vblank_wait()", "sleep"),
    ]),
    8: ("FIMD → VIC → fimd_irq → drm", [
        ("VSYNC：影子寄存器锁存", "硬件"),
        ("帧中断 → VIC2 bit 1 → IRQ 65", ""),
        ("└ fimd_irq", ""),
        ("  ├ VIDINTCON1 & INT_FRAME", ""),
        ("  ├ 写 1 清除", ""),
        ("  └ drm_simple_handle_vblank", ""),
        ("    ├ vbl_count++", ""),
        ("    └ wakeup(&vbl_count)", "flip 返回"),
        ("present_fn：front = b，再看 damage", ""),
    ]),
    9: ("ehci → usbmouse → input → win32k", [
        ("ehci_irq（IRQ 55）", ""),
        ("└ usb_hcd_giveback_urb", ""),
        ("  └ usbmouse_irq → queue_work", ""),
        ("usbmouse_rx_work", ""),
        ("├ input_report_rel(REL_X/Y)", ""),
        ("├ input_sync → input_queue_locked", ""),
        ("│ └ win32k_input_event → raw[]", "不睡"),
        ("└ usb_submit_urb", "重新排队"),
        ("input_work_fn → mouse_move / button", ""),
        ("└ post_win → kick → GETMSG 醒", ""),
    ]),
    10: ("win32k.c → drm → fimd", [
        ("mouse_move → cursor_update", ""),
        ("└ drm_client_cursor_move(mx, my, 1)", ""),
        ("  └ fimd_cursor_move", ""),
        ("    ├ 裁到屏内，宽度凑 4 的倍数", ""),
        ("    ├ SHADOWCON |= PROTECT4", ""),
        ("    ├ VIDOSD4A/B = 位置", ""),
        ("    ├ VIDW04ADD0B0/1B0/ADD2", ""),
        ("    └ 清 PROTECT4", "下帧生效"),
        ("不改任何像素，不触发 present", ""),
    ]),
    11: ("win32k.c / drm_drv.c → drm", [
        ("最后一个窗口关掉：present_fn", ""),
        ("└ drm_client_release", ""),
        ("  ├ commit_locked(0)", "回 slot 0"),
        ("  ├ cursor_hide → window 4 关", ""),
        ("  ├ master = 0；kclient = 0", ""),
        ("  └ fbcon_pause(0)", ""),
        ("drmtest close → kms_postclose", ""),
        ("└ 同上：commit(0)，master = 0", ""),
    ]),
    12: ("fbcon.c · s3c-fb.c", [
        ("printf / sh 输出 → fbcon 画字", "slot 0"),
        ("├ paused > 0 → 只记不画", ""),
        ("fbcon_pause(1/0)：嵌套计数", ""),
        ("└ 归零 → 清屏重画", ""),
        ("open(\"/dev/fb0\") → fb_mmap", ""),
        ("└ slot 0 起 2 帧（平移用）", ""),
        ("FBIOPAN_DISPLAY → s3c_fb_pan", ""),
        ("└ s3c_fb_set_scanout(pa + off)", "不经 DRM"),
    ]),
}
GROUPS = [("注册", PURPLE, [0]), ("用户态 DRM（drmtest）", BLUE, [1, 2]),
          ("win32 应用画窗口", TEAL, [3, 4, 5]), ("上屏：拷贝 → 翻页 → vblank", RED, [6, 7, 8]),
          ("鼠标 → 光标", OR, [9, 10]), ("释放 / 控制台", GRAY, [11, 12])]
SNAME = {n: s for n, s, c in STEPS}
CY0 = fy2 + 66
text(W / 2, CY0 + 24, "每一步的函数调用链（编号与上图一致；右侧灰字 = 说明）", 20, "#111", "middle", True)
GAP = 14
NG = len(GROUPS)
GW = (W - 48 - (NG - 1) * GAP) / NG
LH = 15.5
col_bottom = []
for g, (gname, gc, steps) in enumerate(GROUPS):
    gx = 24 + g * (GW + GAP)
    gy = CY0 + 44
    rect(gx, gy, GW, 28, gc, gc, 1, 8, 0.12)
    text(gx + GW / 2, gy + 19, gname, 14, gc, "middle", True)
    py = gy + 38
    for n in steps:
        where, lines = CH[n]
        ph = 50 + LH * len(lines)
        rect(gx, py, GW, ph, "#fff", gc, 1.4, 9)
        badge(gx + 18, py + 18, n, SC[n])
        text(gx + 36, py + 23, SNAME[n], 14, SC[n], "start", True)
        text(gx + GW - 10, py + 23, where, 9.5, GRAY, "end")
        for k, (code, note) in enumerate(lines):
            ly = py + 46 + k * LH
            ind = len(code) - len(code.lstrip(" "))
            text(gx + 12 + ind * 6.32, ly, code.lstrip(" "), 10.5, "#1d1d1d", "start", False, True)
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
with open(sys.argv[1] if len(sys.argv) > 1 else "display-comm.svg", "w", encoding="utf-8") as f:
    f.write(svg)
