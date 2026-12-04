#!/usr/bin/env python3
"""camview architecture in the style of display-arch-overlay.svg: the
process (window thread, shared struct cam, capture thread), the user
libraries, the kernel and the hardware as layers, a numbered step bar,
arrows tagged with the step numbers, and below it one panel per step with
the function call chain (checked against the 2026-12-04 sources).

  python3 doc/svg/gen_camview_arch.py doc/svg/camview-arch.svg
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


STEPS = [(0, "open / mmap / 开流", PURPLE), (1, "建窗口", PURPLE), (2, "两个线程", PURPLE),
         (3, "DQBUF 取帧", OR), (4, "convert", OR), (5, "自动曝光", OR),
         (6, "发布 latest", TEAL), (7, "送显示", TEAL),
         (8, "GetMessage", BLUE), (9, "WM_PAINT", BLUE), (10, "内核合成上屏", BLUE), (11, "统计 / 按钮", BLUE)]
SC = {n: c for n, s, c in STEPS}

# --------------------------------------------------------------- header
text(W / 2, 38, "camview 架构：窗口线程 + capture 线程，共享 struct cam；V4L2 零拷贝取帧 → 转换 → 窗口重绘或 overlay 平面",
     23, "#111", "middle", True)
text(W / 2, 62, "user/camview.c（681 行）· 默认路径 = PostMessage → WM_PAINT → SetDIBitsToDevice；-O = OverlayFrame 直上 HVS 平面 · "
     "框里的编号 = 下方调用链面板的编号 · 板上 2026-12-04：convert ≈ 47 ms，≈ 21 fps", 12.5, "#555", "middle")
SX0, SDX = 150, 156
for i in range(len(STEPS) - 1):
    out.append(f'<line x1="{SX0 + i * SDX + 13}" y1="88" x2="{SX0 + (i + 1) * SDX - 13}" y2="88" '
               f'stroke="#c9ced6" stroke-width="2"/>')
for i, (n, s, c) in enumerate(STEPS):
    out.append(f'<circle cx="{SX0 + i * SDX}" cy="88" r="12" fill="{c}"/>')
    text(SX0 + i * SDX, 92.6, str(n), 12 if n < 10 else 11, "#fff", "middle", True)
    text(SX0 + i * SDX, 112, s, 11.5, "#555", "middle")

# --------------------------------------------------------------- layers
band(132, 372, "camview 进程", ["用户空间", "EL0 · TTBR0", "两个线程共享", "同一地址空间"], TEAL, "#e4f5f2")
band(520, 108, "用户库", ["链接进进程"], GREEN, "#e8f4e8")
band(644, 176, "xv6 内核", ["系统调用", "EL1 · TTBR1"], BLUE, "#e3edfb")
band(836, 112, "硬件", ["BCM2837"], RED, "#fdf0f0")

# ---- window thread
rect(190, 142, 580, 352, "#f7fbff", BLUE, 1.6, 10, 1, "6 3")
text(206, 164, "窗口线程（main 之后跑消息循环）", 14, BLUE, "start", True)
card(206, 176, 548, 196, "CamProc(w, msg, wp, lp)", [
    "WM_CREATE\u00a0\u00a0按钮 Pause / WB + 状态栏；SetTimer(w, 1, 1000)",
    "WM_FDREADY\u00a0\u00a0pending = 0；InvalidateRect(图像区)",
    "WM_PAINT\u00a0\u00a0认领 latest → SetDIBitsToDevice(pic[i]) → EndPaint",
    "WM_TIMER\u00a0\u00a0每秒：capture / convert / paint 统计，状态栏 fps",
    "WM_COMMAND\u00a0\u00a0Pause → paused ^= 1；WB → wb ^= 1",
    "WM_DESTROY\u00a0\u00a0PostQuitMessage → exit（capture 线程一起退出）",
    "其余\u00a0\u00a0DefWindowProc"], BLUE, lsize=11.5)
for n, yy in ((1, 223), (8, 240), (9, 257), (11, 273)):
    badge(744, yy - 4, n, SC[n], 8)
card(206, 390, 260, 92, "main(argc, argv)", ["参数 -d -m -p -C -O -f -e", "open / mmap / v4l2cap_start",
                                              "malloc pic[3] · CreateWindow", "thread_create(capture_main)"], PURPLE)
card(494, 390, 260, 92, "run_message_loop()", ["while(GetMessage(&msg))", "\u00a0\u00a0\u00a0\u00a0DispatchMessage(&msg);",
                                                "→ CamProc", "GetMessage 也跑本地定时器"], BLUE)

# ---- shared state
rect(800, 142, 390, 352, "#fffdf6", OR, 1.6, 10)
text(816, 164, "struct cam cam（全局，两线程共享）", 14, OR, "start", True)
for k in range(3):
    px = 818 + k * 122
    rect(px, 178, 110, 62, "#fff1e0", OR, 1.3, 6)
    text(px + 55, 200, f"pic[{k}]", 13, OR, "middle", True, True)
    text(px + 55, 218, "320×240 COLORREF", 9.5, "#555", "middle")
    text(px + 55, 232, "300 KiB（匿名 mmap）", 9.5, "#555", "middle")
text(995, 256, "三缓冲轮换：capture 写 back，WM_PAINT 读 painting，第三块 = latest", 10.5, "#555", "middle")
FIELDS = [("latest", "最新完整的一块（SEQ_CST 原子）"), ("painting", "WM_PAINT 正在读的一块，-1 = 无"),
          ("pending", "已有 WM_FDREADY 在队列里"), ("paused · wb", "按钮写，capture 线程读"),
          ("frames · painted_frames", "fps 统计"), ("capture_us · convert_us · paint_us", "-p 耗时"),
          ("overlay · on_plane · ovl_us", "-O 状态"), ("vcap（held slot）· fd", "V4L2 句柄"),
          ("exposure · gain · flicker", "AE 当前值")]
for i, (f, d) in enumerate(FIELDS):
    yy = 282 + i * 23
    text(816, yy, f, 11, "#111", "start", True, True)
    text(1176, yy, d, 10.5, "#666", "end")

# ---- capture thread
rect(1210, 142, 766, 352, "#fffaf3", OR, 1.6, 10, 1, "6 3")
text(1226, 164, "capture 线程 capture_main(&cam)：for(;;) 一帧一圈", 14, OR, "start", True)
FLOW = [(3, "v4l2cap_dqbuf → raw = 映射里的 slot 指针（零拷贝，-C 时先 bulk_copy）"),
        (4, "camproc_rgb_raw(h, raw, 1, wb, put_row) → pic[back]（≈ 47 ms）"),
        (5, "auto_exposure：每 16 帧，均值出 130..180 → cam_ctrl 写曝光 / 增益"),
        (6, "pic_seq[back] = seq；latest = back；back = 下一块 ≠ back、≠ painting"),
        (7, "-O：OverlayFrame(pic[back])；否则 pending? 合并 : PostMessage(WM_FDREADY)")]
for i, (n, s) in enumerate(FLOW):
    yy = 178 + i * 60
    rect(1240, yy, 520, 46, "#fff", SC[n], 1.5, 7)
    badge(1258, yy + 23, n, SC[n], 11)
    text(1276, yy + 28, s, 11.5, "#222")
    if i < len(FLOW) - 1:
        path([(1500, yy + 46), (1500, yy + 60)], "#999", 1.4)
path([(1760, 178 + 4 * 60 + 23), (1790, 178 + 4 * 60 + 23), (1790, 168), (1500, 168), (1500, 176)], "#999", 1.4, "4 3")
text(1796, 300, "下一帧", 11, "#777")

# ---- user libraries
card(206, 540, 548, 76, "user/win32.c（窗口 API，跑在调用者线程）", [
    "GetMessage · DispatchMessage · PostMessage · CreateWindow · SetTimer",
    "BeginPaint · SetDIBitsToDevice · EndPaint · OverlayFrame  →  k(W32_*) = svc"], GREEN)
card(800, 540, 390, 76, "libc.so", ["open · mmap · ioctl · write · malloc", "thread_create → thread_clone"], GREEN)
card(1240, 540, 330, 76, "user/camproc.c", ["camproc_rgb_raw：RAW10 解包、", "白平衡、tone、2×2 去马赛克"], GREEN)
card(1600, 540, 262, 76, "user/v4l2cap.h", ["v4l2cap_start · qbuf", "v4l2cap_dqbuf"], GREEN)

# ---- kernel
card(206, 662, 548, 146, "win32k.c（窗口管理器 + 合成器）", [
    "sys_create（W32_CREATE）：建窗口，首个窗口时 ensure_display",
    "sys_getmsg（W32_GETMSG）：睡在本进程的窗口队列上",
    "W32_POST：入队 + kick（capture 线程发给窗口线程）",
    "sys_blit（W32_BLIT）：copyin pic → 窗口 back 表面",
    "W32_ENDPAINT：back → surf → compose → present_fn 翻页",
    "sys_overlay（W32_OVERLAY）：-O 时 copyin 到 overlay 缓冲"], BLUE, lsize=11)
card(800, 662, 390, 146, "vc4_native.c · bcm2835-dma.c", [
    "通道 4：shadow → scanout（2D 拷贝）", "通道 5：写 HVS 的 dlist / DISPLIST1",
    "IRQ 42：vblank → 翻页完成", "细节见显示架构图"], BLUE, lsize=11)
card(1240, 662, 330, 146, "imx219.c（I2C 传感器驱动）", [
    "imx219_stream_on：开流", "imx219_set_ctrl：", "  曝光 / 增益寄存器", "imx219_write → I2C 0x10"], BLUE, lsize=11)
card(1600, 662, 360, 146, "unicam.c（/dev/video0）", [
    "cammmap：slot 0/1 → 用户 VA（只读）", "camioctl：G_FMT / REQBUFS / STREAMON",
    "\u00a0\u00a0QBUF / DQBUF（cam_grab）", "camwrite：\"exposure=N\" / \"gain=N\"", "unicam_irq（IRQ 39）：帧结束"], BLUE, lsize=11)

# ---- hardware
card(206, 852, 548, 84, "DDR", ["pic[0..2]（进程页）· 窗口 surf / back · shadow", "scanout ×2 @0x06000000（显存）"], RED)
card(800, 852, 390, 84, "HVS → PV2 → HDMI", ["按 dlist 每帧扫描 scanout / overlay", "1280×720@60"], RED)
card(1240, 852, 330, 84, "IMX219 传感器", ["640×480 RAW10 · 2 lane", "I2C 地址 0x10"], RED)
card(1600, 852, 360, 84, "Unicam CSI1 + DMA", ["D-PHY → 包过滤 → AXI 写", "slot 0/1 @0x07200000"], RED)

# --------------------------------------------------------------- arrows
# 0: main -> libc / v4l2cap -> unicam
path([(250, 482), (250, 500), (1750, 500), (1750, 538)], PURPLE, 1.8)
tag(1000, 500, 0, "open(\"/dev/video0\") · mmap 1 MiB · v4l2cap_start", PURPLE)
path([(1750, 616), (1750, 660)], PURPLE, 1.8)
# 1: CreateWindow -> win32.c -> sys_create
path([(300, 482), (300, 538)], PURPLE, 1.8)
path([(300, 616), (300, 660)], PURPLE, 1.8)
tag(288, 640, 1, "W32_CREATE", PURPLE, "end")
# 2: thread_create -> capture thread; main -> loop
path([(420, 482), (420, 512), (1600, 512), (1600, 496)], PURPLE, 1.8, "5 3")
tag(1300, 512, 2, "thread_create(capture_main)", PURPLE)
path([(466, 436), (492, 436)], PURPLE, 1.8)
# 3: DQBUF -> v4l2cap -> unicam
path([(1760, 201), (1830, 201), (1830, 538)], OR, 2)
tag(1830, 250, 3, "ioctl", OR, "end")
path([(1830, 616), (1830, 660)], OR, 2)
# 4: convert -> pic[back]
path([(1240, 261), (1192, 210)], OR, 2)
tag(1205, 252, 4)
# 5: AE -> write -> unicam -> imx219 -> sensor
path([(1760, 321), (1915, 321), (1915, 660)], OR, 1.8, "5 3")
tag(1915, 380, 5, "write", OR, "end")
path([(1600, 760), (1572, 760)], OR, 1.8)
path([(1405, 808), (1405, 850)], OR, 1.8)
text(1412, 834, "I2C", 11, OR, "start", True)
# 6: publish latest
path([(1240, 381), (1192, 381)], TEAL, 2)
tag(1205, 370, 6)
# 7: send -> win32k (OverlayFrame / PostMessage)
path([(1580, 470), (1580, 498), (1585, 498), (1585, 632), (740, 632), (740, 660)], TEAL, 2.2)
tag(1000, 632, 7, "OverlayFrame → W32_OVERLAY  ·  PostMessage → W32_POST", TEAL)
# 8: win32k -> GetMessage in the loop
path([(620, 660), (620, 484)], BLUE, 2)
tag(632, 525, 8, "sys_getmsg 返回 WM_FDREADY", BLUE)
path([(620, 390), (620, 374)], BLUE, 2)
# 9: CamProc reads pic[i]; BLIT / ENDPAINT down to win32k
path([(800, 300), (756, 300)], BLUE, 2)
tag(778, 290, 9)
path([(480, 372), (480, 660)], BLUE, 2)
tag(494, 640, 9, "W32_BLIT · W32_ENDPAINT", BLUE)
# 10: win32k -> vc4 -> HVS ; DDR
path([(754, 740), (798, 740)], BLUE, 2)
tag(776, 728, 10)
path([(995, 808), (995, 850)], RED, 2.2)
text(1003, 834, "通道 4 / 5", 11, RED, "start", True)
path([(756, 900), (798, 900)], RED, 2.2, start=True)
# hardware: sensor -> unicam -> DDR slot -> IRQ
path([(1572, 894), (1598, 894)], RED, 2.4)
text(1585, 884, "CSI-2", 10, RED, "middle", True)
path([(1780, 850), (1780, 810)], RED, 1.6, "4 3")
text(1788, 834, "IRQ 39", 11, RED, "start", True)

# ------------------------------------------------- per-step call chains
CH = {
    0: ("camview.c → unicam.c", [
        ("main(argc, argv)", ""),
        ("├ 解析 -d -m -p -C -O -f -e", ""),
        ("├ open(\"/dev/video0\", O_RDWR)", "失败 → demo"),
        ("├ mmap(0, CAM_MMAP_BYTES, PROT_READ,", "1 MiB"),
        ("│      MAP_SHARED, fd, 0)", ""),
        ("│ └ cammmap → remap_pfn_range", "slot 0/1 零拷贝"),
        ("└ v4l2cap_start(&vcap, fd, map)", ""),
        ("  ├ ioctl(VIDIOC_G_FMT)", "640×480 RAW10"),
        ("  ├ ioctl(VIDIOC_REQBUFS, count=2)", ""),
        ("  └ ioctl(VIDIOC_STREAMON)", "传感器开流"),
    ]),
    1: ("user/camview.c → user/win32.c → win32k.c", [
        ("main", ""),
        ("├ cam_ctrl(\"exposure=\", e)", "-e / -f 时"),
        ("├ malloc(frame) · malloc(pic[0..2])", ">128 KiB → mmap"),
        ("├ WinInit()", ""),
        ("├ RegisterClass({\"CamView\", CamProc})", ""),
        ("└ CreateWindow(\"CamView\", …)", ""),
        ("  ├ k(W32_CREATE) → sys_create", "内核建窗口"),
        ("  │ └ ensure_display", "首个窗口接管显示"),
        ("  └ CamProc(WM_CREATE)", ""),
        ("    ├ CreateWindow(\"BUTTON\") ×2", "Pause / WB"),
        ("    ├ CreateWindow(\"STATIC\")", "状态栏"),
        ("    └ SetTimer(w, 1, 1000)", "每秒 WM_TIMER"),
    ]),
    2: ("user/camview.c → user/thread.c", [
        ("main", ""),
        ("├ thread_create(&th, capture_main, &cam)", ""),
        ("│ ├ malloc(16 KiB + 16)", "线程栈"),
        ("│ └ thread_clone(thread_boot, …)", "共享地址空间"),
        ("│   └ capture_main(&cam)", "步骤 3–7 循环"),
        ("└ run_message_loop()", "窗口线程"),
        ("  └ while(GetMessage(&msg))", "步骤 8"),
        ("      DispatchMessage(&msg)", "→ CamProc"),
    ]),
    3: ("user/camview.c → v4l2cap.h → unicam.c", [
        ("capture_main（循环）", ""),
        ("├ paused? → usleep(100 ms)", ""),
        ("└ v4l2cap_dqbuf(&vcap, &vh)", ""),
        ("  ├ v4l2cap_qbuf", "还上一块"),
        ("  │ └ ioctl(VIDIOC_QBUF, held)", ""),
        ("  └ ioctl(VIDIOC_DQBUF)", ""),
        ("    └ camioctl → cam_grab", "睡到 IRQ 39"),
        ("      ├ cam_slot_invalidate", "camcache=1"),
        ("      └ cam_fill_v4l2_buffer", "index / seq"),
        ("  → raw = map + b.offset", "零拷贝指针"),
        ("（-C：bulk_copy(frame, raw)）", "先拷进 cached"),
    ]),
    4: ("user/camview.c → user/camproc.c", [
        ("capture_main", ""),
        ("└ camproc_rgb_raw(h, raw, 1, wb,", "half = 1"),
        ("                  put_row, &rc)", "≈ 47 ms"),
        ("  ├ unpack_raw10_analyze", "RAW10 → 16 位"),
        ("  ├ compute_wb_level(wb, sum, …)", "灰世界白平衡"),
        ("  ├ build_tone(gain_r, gain_b, …)", "查找表"),
        ("  └ for y < 240:", ""),
        ("    ├ output_pixel ×320", "2×2 去马赛克"),
        ("    └ put_row(&rc, y, line, 320)", ""),
        ("      └ pic[back][y·320+x] = RGB()", "COLORREF"),
    ]),
    5: ("user/camview.c → unicam.c → imx219.c", [
        ("auto_exposure(c, nf)", "-m / demo 时跳过"),
        ("├ acc += camproc_mean - 黑电平", ""),
        ("├ nf % 16 != 0 → return", ""),
        ("├ 130 ≤ mean ≤ 180 → 锁定", "死区"),
        ("└ 算新 exposure / gain", "-f 防频闪取整"),
        ("  └ cam_ctrl(c, \"exposure=\", e)", "/ \"gain=\""),
        ("    └ write(fd, \"exposure=N\\n\")", ""),
        ("      └ camwrite", "unicam.c"),
        ("        └ cam_set_ctrl_locked", ""),
        ("          └ imx219_set_ctrl", "imx219.c"),
        ("            └ imx219_write → I2C", "0x10"),
    ]),
    6: ("user/camview.c", [
        ("capture_main", ""),
        ("├ c->pic_seq[back] = h->sequence", ""),
        ("├ latest = back", "SEQ_CST 原子"),
        ("├ （诊断：前 5 帧、每 60 帧 printf）", ""),
        ("├ … 步骤 7 …", ""),
        ("├ busy = painting", ""),
        ("├ back = 第一个 k ≠ back 且 ≠ busy", "三缓冲"),
        ("└ frames++", "WM_TIMER 读"),
    ]),
    7: ("user/camview.c → user/win32.c → win32k.c", [
        ("capture_main", ""),
        ("├ -O：OverlayFrame(hwnd, 0, 0,", ""),
        ("│        320, 240, pic[back])", ""),
        ("│ └ k(W32_OVERLAY) → sys_overlay", "显示图 5–8"),
        ("│   返回 1 → on_plane，不发消息", ""),
        ("└ 否则 pending == 0 ?", ""),
        ("  ├ 是：pending = 1", ""),
        ("  │ └ PostMessage(WM_FDREADY)", ""),
        ("  │   └ k(W32_POST) → post_to", "入窗口队列"),
        ("  │     └ kick → 唤醒窗口线程", ""),
        ("  └ 否：coalesced_frames++", "合并，画最新"),
    ]),
    8: ("user/win32.c → win32k.c", [
        ("run_message_loop", "窗口线程"),
        ("└ GetMessage(&msg, 0, 0, 0)", ""),
        ("  ├ 本地定时器到期 → WM_TIMER", "步骤 11"),
        ("  └ k(W32_GETMSG) → sys_getmsg", "睡在队列上"),
        ("    → WM_FDREADY", ""),
        ("└ DispatchMessage(&msg)", ""),
        ("  └ CamProc(WM_FDREADY)", ""),
        ("    ├ pending = 0", ""),
        ("    └ InvalidateRect(w, &pic, 0)", "→ WM_PAINT"),
    ]),
    9: ("user/camview.c → user/win32.c → win32k.c", [
        ("CamProc(WM_PAINT)", ""),
        ("├ BeginPaint → k(W32_BEGINPAINT)", ""),
        ("├ do { i = latest; painting = i; }", "认领"),
        ("│ while(latest != i)", "防被覆盖"),
        ("├ SetDIBitsToDevice(dc, 0, 0,", ""),
        ("│        320, 240, pic[i])", ""),
        ("│ └ k(W32_BLIT) → sys_blit", ""),
        ("│   └ copyin 每行 → 窗口 back", "COLORREF→像素"),
        ("├ painting = -1", ""),
        ("├ FillRect(分隔线)", ""),
        ("└ EndPaint → k(W32_ENDPAINT)", "步骤 10"),
    ]),
    10: ("win32k.c → vc4_native.c", [
        ("W32_ENDPAINT", ""),
        ("├ back → surf（重绘区）", "双缓冲"),
        ("└ window_to_screen", ""),
        ("  └ compose → shadow_to_fb", "合成到 shadow"),
        ("    └ queue_present", "工作队列"),
        ("present_fn", ""),
        ("├ copy_to_buffer", "通道 4"),
        ("│ └ bcm2835_dma_copy", "shadow → scanout"),
        ("└ drm_client_flip → commit_locked", ""),
        ("  ├ build_list / DISPLIST1", "通道 5"),
        ("  └ sleep → IRQ 42 唤醒", "下一帧上屏"),
    ]),
    11: ("user/camview.c", [
        ("CamProc(WM_TIMER)", "每 1 s"),
        ("├ 读 frames / painted / ovl_frames", "原子读"),
        ("├ SetWindowText(状态栏)", "\"DMA 21/21 fps\""),
        ("└ -p：printf perf capture / convert", ""),
        ("        / paint，overlay 耗时", ""),
        ("CamProc(WM_COMMAND)", ""),
        ("├ ID_PAUSE → paused ^= 1", "capture 线程停"),
        ("└ ID_WB → wb ^= 1", "白平衡开关"),
        ("CamProc(WM_DESTROY)", ""),
        ("└ PostQuitMessage(0) → exit", "两线程都退"),
    ]),
}
GROUPS = [("启动（main）", PURPLE, [0, 1, 2]), ("capture 线程：取帧 / 转换", OR, [3, 4]),
          ("capture 线程：曝光 / 发布 / 送显示", TEAL, [5, 6, 7]), ("窗口线程：消息 / 重绘", BLUE, [8, 9]),
          ("窗口线程 + 内核合成", BLUE, [10, 11])]
SNAME = {n: s for n, s, c in STEPS}
CY0 = 966
text(W / 2, CY0 + 28, "每一步的函数调用链（编号与上图一致；右侧灰字 = 说明）", 20, "#111", "middle", True)
text(W / 2, CY0 + 50, "从 2026-12-04 的源码核对：user/camview.c · user/v4l2cap.h · user/camproc.c · user/win32.c · user/thread.c · "
     "win32k.c · unicam.c · imx219.c", 12, "#555", "middle")
GAP = 14
GW = (W - 48 - 4 * GAP) / 5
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
        rect(gx, py, GW, ph, "#fff", gc, 1.4, 9)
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
with open(sys.argv[1] if len(sys.argv) > 1 else "doc/svg/camview-arch.svg", "w", encoding="utf-8") as f:
    f.write(svg)
