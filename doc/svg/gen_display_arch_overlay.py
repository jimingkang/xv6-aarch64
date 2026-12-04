#!/usr/bin/env python3
"""Display architecture in the style of imx219_camera-arch-imx219.svg:
layers (user space / win32k / vc4_native / DMA / hardware), a numbered step
bar, arrows with "what moves" above and the function call (purple, mono)
below, plus two side panels: DDR display memory and the HVS dlist SRAM
word by word.

State shown: vpu-boot ECTRL=fw, vpunative=1 -> vc4_native owns the HVS, every
HVS store goes through DMA channel 5; camview -O puts the camera on the HVS
overlay plane (steps 5-8, not yet run on the board).  Path B (12-14) is the
normal window path, used without -O or while the video is covered.

  python3 doc/svg/gen_display_arch_overlay.py doc/svg/display-arch-overlay.svg
"""
import sys

W, H = 2250, 1262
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


def path(pts, c, sw=1.8, dash=None, end=True):
    d = f' stroke-dasharray="{dash}"' if dash else ""
    p = " L".join(f"{x},{y}" for x, y in pts)
    m = ' marker-end="url(#ar)"' if end else ""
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


# --------------------------------------------------------------- header
text(W / 2, 38, "Raspberry Pi 3 显示架构：vpu-boot + vc4_native 全接管 HVS → PV2 → HDMI，camera 走 overlay 平面",
     24, "#111", "middle", True)
text(W / 2, 62, "ARM 不直接 store HVS（该核会卡死），每个 HVS 字都经 DMA 通道 5 · 边上方 = 传什么，边下方（紫色等宽）"
     "= 函数调用 · 数值来自 2026-12-04 板上日志（ECTRL=fw）· 步骤 5–8（camview -O）待上板验证", 12.5, "#555", "middle")

STEPS = [(0, "接管：试写", PURPLE), (1, "写两张 list", PURPLE), (2, "切 DISPLIST1", PURPLE),
         (3, "DQBUF", OR), (4, "convert", OR), (5, "OverlayFrame", TEAL), (6, "能否上平面", TEAL),
         (7, "copyin 缓冲", TEAL), (8, "改 overlay 字", TEAL), (9, "HVS 取像素", RED),
         (10, "PV2 → HDMI", RED), (11, "vblank IRQ", RED), (12, "WM_PAINT（B）", IND),
         (13, "合成 → 翻页（B）", IND), (14, "ch4 拷 slot（B）", IND)]
SX0, SDX = 120, 128
for i in range(len(STEPS) - 1):
    out.append(f'<line x1="{SX0 + i * SDX + 13}" y1="86" x2="{SX0 + (i + 1) * SDX - 13}" y2="86" '
               f'stroke="#c9ced6" stroke-width="2"/>')
for i, (n, s, c) in enumerate(STEPS):
    out.append(f'<circle cx="{SX0 + i * SDX}" cy="86" r="12" fill="{c}"/>')
    text(SX0 + i * SDX, 90.6, str(n), 12 if n < 10 else 11, "#fff", "middle", True)
    text(SX0 + i * SDX, 108, s, 11, "#555", "middle")

# --------------------------------------------------------------- layers
L1, L2, L3, L4, L5 = (150, 120), (350, 150), (580, 150), (810, 105), (995, 185)
layer(*L1, "用户空间", ["user/"], TEAL, "#d7f2ee")
layer(*L2, "win32k", ["kernel/drivers/", "video/win32k.c", "窗口 · 合成 · 平面判定"], BLUE, "#dbe9fb")
layer(*L3, "vc4_native", ["drm_client.c", "vc4_native.c", "native.lock"], BLUE, "#eef4fc")
layer(*L4, "DMA 引擎", ["bcm2835-dma.c"], GREEN, "#e3f3e3")
layer(*L5, "硬件", ["BCM2837", "VideoCore 外设", "VPU 只在启动时", "设好时钟和 PV2"], RED, "#fdf1f1")

# user space
box(180, 165, 310, 90, "camview 采集线程", ["VIDIOC_DQBUF（零拷贝 mmap）", "camproc RAW10 → RGB 320×240 · 47 ms",
                                         "写 pic[back]（三缓冲）"], TEAL)
corner_badges(180, 165, [(3, OR), (4, OR)])
box(580, 165, 260, 90, "camview 窗口线程", ["WM_FDREADY → WM_PAINT", "SetDIBitsToDevice(pic)", "EndPaint"], TEAL)
box(890, 165, 420, 90, "explorer / 其它窗口 / 鼠标", ["桌面、任务栏、拖动、叠放", "移动 / 遮挡 camview → overlay 重判",
                                                   "鼠标只改光标平面（不重画桌面）"], TEAL)

# win32k
box(180, 365, 310, 122, "sys_overlay（W32_OVERLAY）", ["校验 owner、矩形在窗口内", "overlay_want_locked()",
                                                      "屏内 · 未最小化 · 上方无窗口相交", "可上平面 → 返回 1，否则 0"], BLUE)
corner_badges(180, 365, [(6, TEAL)])
box(530, 365, 210, 122, "W32_BLIT / surface", ["pic → window back", "EndPaint：back ⇄ front", "（窗口双缓冲）"], BLUE)
box(780, 365, 290, 122, "present_fn()", ["按 Z 序合成 → desktop shadow", "damage ∪ prev_damage",
                                        "ovl_dirty → 重判 overlay", "ovl_mx：平面变化 + 翻页同一帧"], BLUE)
box(1100, 365, 210, 122, "copy_to_buffer()", ["脏矩形对齐 16 B", "dc cvac 刷 shadow", "→ 后台 slot（ch4）",
                                             "ch4 失败 → CPU memmove"], BLUE)
path([(490, 426), (528, 426)], BLUE)
path([(740, 426), (778, 426)], BLUE)
path([(1070, 426), (1098, 426)], BLUE)

# vc4_native
box(180, 595, 290, 122, "vc4_native_overlay_set()", ["planes[OVERLAY].pa = 缓冲 i", "旧缓冲 ovl_free_at = seq + 2",
                                                    "plane_apply_locked()", "平面在 → 原地改字；显隐 → commit"], BLUE)
box(500, 595, 270, 122, "平面表 + build_list(k)", ["planes[]：桌面 · overlay · 光标", "plane_words()：每平面 7 字",
                                                 "非控制字先写，ctl 最后", "Z 序 桌面 → overlay → 光标"], BLUE)
box(800, 595, 260, 122, "commit_locked / page_flip", ["在不被扫的 list 区重建", "DISPLIST1 = 0x20 ⇄ 0x40",
                                                     "睡眠等 PV2 IRQ 42", "DISPLACT1 进新 list 才算翻完"], BLUE)
corner_badges(800, 595, [(0, PURPLE), (1, PURPLE), (2, PURPLE)])
path([(470, 656), (498, 656)], BLUE)
path([(800, 656), (772, 656)], BLUE)

# DMA
box(180, 822, 540, 80, "DMA 通道 5 · bcm2835_dma_store()", ["store_cb：1 个 CB · 1..256 连续字 · 同步 ≤ 2 ms · 可在 IRQ 里用",
                                                             "目的 0x7E4xxxxx（HVS 寄存器 / dlist SRAM），失败只是 ch5 超时"],
    GREEN, "#f4fbf4")
box(760, 822, 440, 80, "DMA 通道 4 · bcm2835_dma_copy()", ["cbs：1 行 1 个 CB（dmatd=1：2D 模式 1 个 CB）",
                                                            "等 CS_ACTIVE 清零（只等 END → 只拷完第一行 → 横纹）"],
    GREEN, "#f4fbf4")

# hardware
box(180, 1010, 400, 112, "HVS  0x7E400000", ["DISPLIST1 选 list → 通道 1 逐行合成", "桌面铺底 → 叠 overlay → 叠光标 → FIFO 1",
                                             "DISPECTRL 71bf0000（bit31 清，ECTRL=fw）"], PURPLE, "#f3ecfd")
box(620, 1010, 200, 112, "Pixel Valve 2", ["1280×720 @ 60", "VFP → IRQ 42", "（时序由 VPU 设好）"], RED, "#fde0e0")
box(860, 1010, 210, 112, "HDMI 核心 + PHY", ["PLLH 74.25 MHz", "HD_VID_CTL 80000000"], RED, "#fde0e0")
box(1110, 1010, 200, 112, "显示器", ["1280×720 HDMI", "EDID 选 720p"], RED, "#dff3df")
path([(580, 1066), (618, 1066)], RED, 2.6)
path([(820, 1066), (858, 1066)], RED, 2.6)
path([(1070, 1066), (1108, 1066)], RED, 2.6)
badge(599, 1050, 10, RED)

# ------------------------------------------------------------- DDR panel
PX = 1350
rect(PX, 150, 280, 1030, "#fafbfc", GRAY, 1.6, 12)
text(PX + 140, 176, "DDR 显示内存", 17, "#111", "middle", True)
text(PX + 140, 196, "DMA / HVS 不经 CPU 缓存：写完先 clean", 11, "#555", "middle")


def ddr(y, h, title, addr, lines, c, fill, dash=None):
    rect(PX + 15, y, 250, h, fill, c, 1.6, 8, 1, dash)
    text(PX + 27, y + 20, title, 13, c, "start", True)
    if addr:
        text(PX + 253, y + 20, addr, 10.5, "#333", "end", False, True)
    for i, l in enumerate(lines):
        mono = all(ord(ch) < 128 for ch in l)
        text(PX + 27, y + 38 + i * 15, l, 10.5, "#555" if mono else "#444", "start", False, mono)


ddr(210, 74, "CAMDMA 槽 0 / 1", "0x07200000", ["RAW10 640×480 · 384000 B", "用户 mmap cacheable，DQBUF 时 invalidate"],
    OR, "#fff4e8")
ddr(296, 58, "desktop shadow", "cached", ["1280×720 XRGB · win32k 合成目标"], BLUE, "#dbe9fb")
ddr(366, 54, "slot 0（前 / 后）", "c6000000", ["buddy 扫描缓冲 · 1280×720×4"], BLUE, "#e8f0fb")
ddr(428, 54, "slot 1", "c6384000", ["两块轮流，翻页后旧的多等 1 帧"], BLUE, "#e8f0fb")
ddr(500, 50, "overlay 缓冲 0", "300 KiB", ["在屏上（list 字 43 指向它）"], TEAL, "#d7f2ee")
ddr(558, 50, "overlay 缓冲 1", "300 KiB", ["退役中：等 2 帧（锁存 + FIFO）"], TEAL, "#eaf7f5")
ddr(616, 50, "overlay 缓冲 2", "300 KiB", ["下一帧 copyin 到这里"], TEAL, "#eaf7f5", "5 3")
ddr(684, 50, "光标页", "16 KiB", ["64×64 预乘 ARGB"], PURPLE, "#efe3fb")
ddr(752, 50, "store_cb", "ch5", ["1 个 CB：源 = 要写进 HVS 的字"], GREEN, "#dff3df")
ddr(812, 50, "cbs", "ch4 · 64 KiB", ["CB 链（最多 2048 个）"], GREEN, "#dff3df")
ddr(880, 50, "VPU 启动帧", "VC_MEM", ["接管后不再上屏"], GRAY, "#eceff1", "5 3")
text(PX + 140, 962, "三种指针字（list 字 4）", 13, "#111", "middle", True)
for i, (a, b) in enumerate([("桌面", "c6000000 / c6384000"), ("overlay", "缓冲 i 的总线地址"), ("光标", "光标页")]):
    text(PX + 30, 986 + i * 20, a, 11.5, BLUE if i == 0 else (TEAL if i == 1 else PURPLE), "start", True)
    text(PX + 100, 986 + i * 20, b, 11, "#333", "start", False, i == 0)
text(PX + 140, 1060, "0xC… = 总线别名（绕过 L2）", 11, "#555", "middle")

# ------------------------------------------------------------- dlist panel
DX = 1650
rect(DX, 150, 576, 1030, "#fafbfc", PURPLE, 1.6, 12)
out.append(f'<line x1="{DX + 296}" y1="165" x2="{DX + 296}" y2="1165" stroke="#d8c8f0" stroke-width="1.2"/>')
text(DX + 143, 176, "HVS dlist SRAM", 17, "#111", "middle", True)
text(DX + 143, 196, "0x7E402000 · 4096 字（左下 HVS 的内部）", 11, "#555", "middle")
rect(DX + 18, 208, 250, 32, "#efe3fb", PURPLE, 1.6, 8)
text(DX + 143, 229, "DISPLIST1 = 0x20 ⇄ 0x40", 13, PURPLE, "middle", True, True)
# mini map
mx, mw = DX + 18, 250
rect(mx, 252, mw, 16, "#eee", "#999", 1, 3)
for a, b, c in ((0, 8, "#bbb"), (32, 54, "#b9dfb9"), (64, 86, "#bcd6f2")):
    rect(mx + a * mw / 96, 252, (b - a) * mw / 96, 16, c, "#777", 0.8, 2)
for v in (0, 32, 64, 95):
    text(mx + v * mw / 96, 282, str(v), 9.5, GRAY, "middle", False, True)
text(DX + 143, 298, "0–7 VPU 旧 list（不再扫）· 32 / 64 两个区", 10.5, "#555", "middle")

text(DX + 18, 322, "list 0 · 字 32–53（HVS 正在扫）", 12.5, GREEN, "start", True)
ROWS = [("47007817", "桌面 ctl ABGR 1:1", "d"), ("ff000000", "位置 x0 y0 α=ff", "d"),
        ("42d00500", "720×1280 固定 α", "d"), ("c0c0c0c0", "ctx（HVS 回写）", "c"),
        ("c6000000", "→ slot 0", "p"), ("c0c0c0c0", "ctx", "c"), ("00001400", "pitch 5120", "d"),
        ("47005817", "overlay ctl ARGB", "o"), ("ff0c8258", "x600 y200（例）", "O"),
        ("40f00140", "240×320 固定 α", "O"), ("c0c0c0c0", "ctx", "c"), ("c0xxxxxx", "→ 缓冲 i（每帧）", "P"),
        ("c0c0c0c0", "ctx", "c"), ("00000500", "pitch 1280", "O"), ("47006017", "光标 ctl", "u"),
        ("ff168280", "x640 y360 随鼠标", "U"), ("2013000c", "19×12 预乘 α", "U"), ("c0c0c0c0", "ctx", "c"),
        ("c0xxxxxx", "→ 光标页", "u"), ("c0c0c0c0", "ctx", "c"), ("00000030", "pitch 48", "U"),
        ("80000000", "END", "e")]
FILL = {"d": "#e8f0fb", "c": "#f2f2f2", "p": "#fde2e2", "o": "#d7f2ee", "O": "#b8e6e0", "P": "#fde2e2",
        "u": "#efe3fb", "U": "#dccbf5", "e": "#fbe2dd"}
for i, (w, m, k) in enumerate(ROWS):
    y = 330 + i * 20.5
    rect(DX + 14, y, 258, 19, FILL[k], "#bbb", 0.7, 3)
    text(DX + 20, y + 14, str(32 + i), 10, GRAY, "start", False, True)
    text(DX + 44, y + 14, w, 11, RED if k in "pP" else "#111", "start", k in "pPOU", True)
    text(DX + 112, y + 14, m, 10.5, "#333")
for i, (a, b, c) in enumerate([(0, 6, BLUE), (7, 13, TEAL), (14, 20, PURPLE)]):
    y0, y1 = 330 + a * 20.5, 330 + (b + 1) * 20.5 - 2
    out.append(f'<line x1="{DX + 8}" y1="{y0}" x2="{DX + 8}" y2="{y1}" stroke="{c}" stroke-width="4"/>')
rect(DX + 14, 792, 258, 70, "#fff", BLUE, 1.4, 8, 1, "6 4")
text(DX + 143, 812, "list 1 · 字 64–85（空闲）", 12.5, BLUE, "middle", True)
text(DX + 143, 832, "同结构，桌面指针 → slot 1", 11, "#333", "middle")
text(DX + 143, 850, "下一次翻页 / 平面显隐在这里重建", 11, "#333", "middle")
text(DX + 143, 888, "谁改哪个字", 13, "#111", "middle", True)
LEG = [("#b8e6e0", "每帧：overlay 字 1、2、4、6（步骤 8）"), ("#dccbf5", "随鼠标：光标字 1、2"),
       ("#fde2e2", "红字 = 指针（字 4）"), ("#f2f2f2", "ctx：只在不被扫的 list 里写"),
       ("#e8f0fb", "翻页 / 显隐：整张在另一区重建")]
for i, (c, s) in enumerate(LEG):
    rect(DX + 18, 900 + i * 22, 16, 14, c, "#999", 0.8, 2)
    text(DX + 40, 912 + i * 22, s, 10.5, "#333")
text(DX + 143, 1036, "ctl 永远最后写：HVS 读到 ctl 有效时，", 10.5, "#555", "middle")
text(DX + 143, 1052, "这一平面其余 6 字已经就位", 10.5, "#555", "middle")
text(DX + 143, 1080, "接管日志：dlist write word 20..27 / 40..47", 10.5, "#555", "middle", False, True)
text(DX + 143, 1096, "→ DISPLIST1 = 20 → frame ok", 10.5, "#555", "middle", False, True)


# ---- right half of the dlist panel: one output line Y, and store_cb
RX, RW = DX + 306, 258
text(RX + RW / 2, 176, "第 Y 行怎么走一遍 list", 15, PURPLE, "middle", True)
text(RX + RW / 2, 194, "例：Y = 300，list 0（DISPLIST1 = 0x20）", 10.5, "#555", "middle")
# mini screen 1280x720 -> 240x135
sx0, sy0, sc = RX + 29, 204, 200 / 1280
rect(sx0, sy0, 200, 112.5, "#1f7a7a", "#333", 1.2, 2)
rect(sx0 + 600 * sc, sy0 + 200 * sc, 320 * sc, 240 * sc, "#c9a227", TEAL, 2, 1)
text(sx0 + 760 * sc, sy0 + 250 * sc + 4, "overlay", 9, "#222", "middle", True)
out.append(f'<path d="M{sx0 + 640 * sc},{sy0 + 360 * sc} l0,9 l2.5,-2.5 l4,0 z" fill="#fff" stroke="#000" stroke-width="0.6"/>')
yy = sy0 + 300 * sc
out.append(f'<line x1="{sx0 - 4}" y1="{yy}" x2="{sx0 + 204}" y2="{yy}" stroke="{RED}" stroke-width="2"/>')
text(sx0 - 6, yy + 4, "Y=300", 9.5, RED, "end", True, True)
text(sx0, sy0 + 124, "(0,0)", 9, GRAY, "start", False, True)
text(sx0 + 200, sy0 + 124, "1280×720", 9, GRAY, "end", False, True)


def flow(y, h, n, head, lines, c, fill, ok=None):
    rect(RX + 4, y, RW - 8, h, fill, c, 1.3, 6)
    badge(RX + 18, y + 14, n, c, 9)
    text(RX + 32, y + 18, head, 11.5, c, "start", True)
    if ok:
        text(RX + RW - 12, y + 18, ok, 12, GREEN if ok == "✓" else RED, "end", True)
    for i, l in enumerate(lines):
        mono = all(ord(ch) < 128 for ch in l)
        text(RX + 14, y + 35 + i * 14.5, l, 10, "#333", "start", False, mono)


fy = 343
flow(fy, 56, 1, "帧开头（vsync 后）", ["锁存 DISPLIST1 → 从字 32 走", "每个平面：ptr ctx ← 字 4，行计数 ← 0"], PURPLE,
     "#f3ecfd")
flow(fy + 64, 70, 2, "字 32 桌面  y=0 h=720", ["0 ≤ 300 < 720，命中", "读 ptr ctx 起 1280×4 B → 行缓冲 x 0..1279",
                                              "ptr ctx += pitch 5120"], BLUE, "#e8f0fb", "✓")
flow(fy + 142, 70, 3, "字 39 overlay  y=200 h=240", ["200 ≤ 300 < 440：第 100 行", "读 P+100·1280 起 320×4 B → x 600..919 覆盖",
                                                     "ptr ctx += pitch 1280"], TEAL, "#e0f4f1", "✓")
flow(fy + 220, 54, 4, "字 46 光标  y=360 h=19", ["360 ≤ 300？不成立 → 跳过", "（ptr ctx 不动）"], PURPLE, "#f3ecfd", "✗")
flow(fy + 282, 32, 5, "字 53 END → 行缓冲送 FIFO 1 → PV2", [], RED, "#fde8e8")
# line buffer
sc2 = 240 / 1280
lb = fy + 322
text(RX + 8, lb + 10, "这一行的行缓冲（1280 像素）", 10, "#555")
rect(RX + 8, lb + 16, 1280 * sc2, 16, "#1f7a7a", "#333", 1, 1)
rect(RX + 8 + 600 * sc2, lb + 16, 320 * sc2, 16, "#c9a227", TEAL, 1.5, 1)
for v, xx in ((0, 0), (600, 600), (920, 920), (1280, 1280)):
    text(RX + 8 + xx * sc2, lb + 44, str(v), 9, GRAY, "middle", False, True)
text(RX + RW / 2, lb + 60, "720 行都这样走一遍 = 一帧；x / y / w / h 一帧内不变，", 10, "#333", "middle")
text(RX + RW / 2, lb + 74, "逐行变的只有 ptr ctx（HVS 自己 += pitch）", 10, "#333", "middle")

# store_cb
sy = 796
out.append(f'<line x1="{RX - 4}" y1="{sy - 14}" x2="{RX + RW + 4}" y2="{sy - 14}" stroke="#d8c8f0" stroke-width="1.2"/>')
text(RX + RW / 2, sy + 4, "store_cb：ch5 的 1 个 CB + 数据区", 14, GREEN, "middle", True)
text(RX + RW / 2, sy + 20, "bcm2835_dma_store(bus_dst, src, n)", 10, FN, "middle", False, True)
CB = [("+0", "TI", "WAIT_RESP（n>1 加 S/D_INC）"), ("+4", "SOURCE_AD", "bus(store_pa + 64)"),
      ("+8", "DEST_AD", "bus_dst  ← 下面四选一"), ("+12", "TXFR_LEN", "4 · n（n = 1..256）"),
      ("+16", "STRIDE", "0"), ("+20", "NEXTCONBK", "0（只有这一个 CB）"), ("+24", "pad[2]", "0")]
cy = sy + 30
for i, (o, f, v) in enumerate(CB):
    y = cy + i * 19
    rect(RX + 4, y, RW - 8, 18, "#dff3df" if f != "DEST_AD" else "#fff3c4", "#9bbf9b", 0.8, 2)
    text(RX + 9, y + 13, o, 9.5, GRAY, "start", False, True)
    text(RX + 36, y + 13, f, 10, "#111", "start", True, True)
    text(RX + 108, y + 13, v, 9.5, "#333", "start", False, all(ord(ch) < 128 for ch in v))
text(RX + RW - 12, cy + 6 * 19 + 13, "← 共 32 B", 9.5, GREEN, "end", True)
dy = cy + 7 * 19 + 4
rect(RX + 4, dy, RW - 8, 16, "#f4f4f4", "#bbb", 0.8, 2, 1, "3 2")
text(RX + RW / 2, dy + 12, "+32 .. +63 未用", 9.5, GRAY, "middle")
rect(RX + 4, dy + 20, RW - 8, 22, "#fff", GREEN, 1.3, 3)
text(RX + 9, dy + 35, "+64", 9.5, GRAY, "start", False, True)
text(RX + 36, dy + 35, "数据区：n 个字（先从 src 拷来）", 10, "#111", "start", True)
path([(RX + 4, cy + 1 * 19 + 9), (RX - 3, cy + 1 * 19 + 9), (RX - 3, dy + 31), (RX + 2, dy + 31)], GREEN, 1.2)
# destinations
ty = dy + 54
text(RX + 6, ty, "DEST_AD 可以是：", 11, "#111", "start", True)
DST = [("0x7E40000C", "DISPECTRL ← 原值 & ~bit31", "仅 bit31 置位时"), ("0x7E400024", "DISPLIST1 ← 0x20 / 0x40", "切 list / 翻页"),
       ("0x7E400054", "DISPBKGND1 ← 80000000", "接管前试写"), ("0x7E402000+4k", "dlist 字 k ← list 的字", "可连写 n 个")]
for i, (a, b, c2) in enumerate(DST):
    y = ty + 8 + i * 31
    rect(RX + 4, y, RW - 8, 29, "#f3ecfd", PURPLE, 1, 4)
    text(RX + 9, y + 13, a, 10, PURPLE, "start", True, True)
    text(RX + 108, y + 13, c2, 9.5, GRAY)
    text(RX + 9, y + 26, b, 10, "#333")
text(RX + RW / 2, ty + 146, "ARM：填数据 + CB → clean dcache → 写 ch5", 9.5, "#333", "middle")
text(RX + RW / 2, ty + 160, "CONBLK_AD、CS=ACTIVE → 等 END（≤ 2 ms）", 9.5, "#333", "middle")

# ---------------------------------------------------------------- arrows
# 3: CAMDMA -> capture thread (top route, like the camera diagram)
path([(PX + 235, 210), (PX + 235, 136), (300, 136), (300, 163)], OR, 1.8, "5 3")
label(560, 130, [(3, OR)], "零拷贝读 RAW10", OR)
text(740, 130, "VIDIOC_DQBUF · mmap 1 MB（cacheable）", 11, FN, "start", False, True)

# 5: capture -> sys_overlay
path([(300, 255), (300, 363)], TEAL)
label(312, 296, [(5, TEAL)], "OverlayFrame(pic)", TEAL, "W32_OVERLAY(hwnd,0,0,320,240,pic)")
# 12: capture -> window thread -> BLIT
path([(490, 196), (578, 196)], IND, 1.6, "5 3")
text(534, 189, "WM_FDREADY", 10.5, IND, "middle", False, True)
path([(640, 255), (640, 363)], IND)
label(652, 296, [(12, IND)], "画进窗口", IND, "W32_BLIT(pic → back)")
# explorer -> present
path([(1000, 255), (1000, 363)], BLUE)
label(1012, 296, [], "移动 / 遮挡 / 提升", BLUE, "compose() → ovl_dirty")

# 6 -> overlay_set (return 1), 7: copyin to overlay buffer
path([(250, 487), (250, 593)], TEAL)
text(262, 572, "返回 1：已上屏", 11, TEAL, "start", True)
path([(450, 487), (450, 528), (PX + 13, 528)], TEAL)
label(520, 521, [(7, TEAL)], "copyin 300 KiB → overlay 缓冲 i，clean dcache", TEAL,
      "drm_client_overlay_buffer() · copyin 逐行", 27)
# 13: present -> commit (flip)
path([(900, 487), (900, 593)], IND)
text(912, 572, "drm_client_flip(back)", 11, FN, "start", False, True)
badge(900 - 16, 572 - 4, 13, IND)

# 8: overlay_set -> ch5 ; 0/1/2: build_list/commit -> ch5
path([(300, 717), (300, 820)], TEAL)
label(312, 758, [(8, TEAL)], "改 overlay 字 1、2、4、6", TEAL, "dl_wn(c+1,2) · dl_w(c+4) · dl_w(c+6)")
path([(640, 717), (640, 820)], PURPLE)
label(652, 758, [(0, PURPLE), (1, PURPLE), (2, PURPLE)], "试写 · 写两张 list · 切 DISPLIST1", PURPLE,
      "hvs_write / dl_w → bcm2835_dma_store")
# 14: copy_to_buffer -> ch4 -> slot
path([(1130, 487), (1130, 580), (1130, 820)], GREEN)
badge(1146, 760, 14, IND)
text(1162, 764, "拷 slot", 12, GREEN, "start", True)
text(1146, 784, "dma_copy", 11, FN, "start", False, True)
path([(1200, 862), (1338, 862), (1338, 455), (PX + 13, 455)], GREEN)

# ch5 -> HVS
path([(400, 902), (400, 1008)], GREEN, 2.2)
label(412, 945, [], "ch5 写 HVS 字（寄存器 / list）", GREEN, "→ 0x7E402000 + 4·n（dlist）")
text(460, 985, "ARM CPU str → HVS ✗ 卡死（所以全走 DMA）", 11, RED, "start", True)

# 11: PV2 vblank IRQ -> commit
path([(780, 1010), (780, 975), (1260, 975), (1260, 656), (1062, 656)], RED, 1.6, "5 3")
badge(1272, 940, 11, RED)
text(1286, 944, "IRQ 42", 11, RED, "start", True)
# 9: HVS reads DDR (slot / overlay / cursor) under the hardware boxes
path([(PX, 1150), (380, 1150), (380, 1124)], RED, 1.8)
label(560, 1168, [(9, RED)], "HVS 每行按指针字从 DDR 取像素：slot / overlay 缓冲 i / 光标页（AXI 读，不进 CPU 缓存）",
      RED)

# --------------------------------------------------------------- footer
text(40, 1212, "A（-O）：convert 后只多 1 次 copyin + ch5 写 4 个字，下一帧上屏；B（普通路径 / 被挡）：BLIT → 合成 → ch4 拷 slot → 翻页，"
     "跟着桌面的 vblank。ch4 只搬像素，与接不接管无关；接管前 VPU 用 mailbox 0x48020 改自己 list 的指针（vpu_buddy）。", 12, "#333")
text(40, 1234, "源码：kernel/drivers/gpu/drm/vc4/vc4_native.c · kernel/drivers/video/win32k.c · kernel/drivers/dma/bcm2835-dma.c · "
     "user/camview.c · user/camproc.c · user/win32.c（OverlayFrame）", 12, "#555")


# ------------------------------------------------- per-step call chains
# One panel per step under the diagram: the functions that run, in call
# order, with the file at the top and a short note on the right.
CH = {
    0: ("win32k.c → vc4_native.c", [
        ("sys_create → ensure_display", "第一个窗口"),
        ("└ drm_client_acquire", ""),
        ("  └ vc4_kms_try_native", ""),
        ("    └ vc4_try_native_locked", ""),
        ("      └ vc4_native_kms_init", ""),
        ("        ├ bcm2835_dma_store_available", "hvsdma=1"),
        ("        ├ save_registers", "只读 HVS/PV2"),
        ("        ├ __get_free_pages(order)", "scanout 8 MiB"),
        ("        ├ vpu_ectrl_fix", "DISPECTRL bit31"),
        ("        ├ hvs_write(DISPBKGND1, 原值)", "试写一次"),
        ("        │ └ hvs_store", ""),
        ("        │   └ bcm2835_dma_store", "→ 0x7e400054"),
        ("        └ pick_dlist_base", "list 放 32 / 64"),
    ]),
    1: ("vc4_native.c", [
        ("vc4_native_kms_init（续）", ""),
        ("├ plane_table_init", "3 个平面表"),
        ("├ write_dlist(32, scanout_pa)", "list0 → 帧 0"),
        ("├ write_dlist(64, pa+0x384000)", "list1 → 帧 1"),
        ("│ └ dl_put ×8 → dl_w", "7 字 + END"),
        ("│   └ hvs_store", ""),
        ("│     └ bcm2835_dma_store", "→ 0x7e402000+4k"),
        ("└ own_shadow", "记下 list 内容"),
    ]),
    2: ("vc4_native.c", [
        ("vc4_native_kms_init（续）", ""),
        ("├ hvs_write(HVS_DISPSTAT, ~0)", "清状态"),
        ("├ hvs_write(HVS_DISPLIST1, 0x20)", "→ 0x7e400024"),
        ("├ wait_frame_change", "帧计数在走"),
        ("├ native.active = 1", ""),
        ("├ pv_write(PV_INTEN, VFP_START)", ""),
        ("└ bcm2837_enable_irq(PV2_IRQ)", "IRQ 42 打开"),
    ]),
    3: ("user/camview.c → unicam.c", [
        ("capture_main", "capture 线程"),
        ("└ v4l2cap_dqbuf", "先 QBUF 上一块"),
        ("  └ ioctl(VIDIOC_DQBUF)", ""),
        ("    └ camioctl", ""),
        ("      ├ cam_grab", "睡到帧结束"),
        ("      │ └ (IRQ 39) unicam_irq", "slot DONE"),
        ("      ├ cam_slot_invalidate", "camcache=1"),
        ("      └ cam_fill_v4l2_buffer", "返回 slot n"),
    ]),
    4: ("user/camview.c → user/camproc.c", [
        ("capture_main", ""),
        ("├ camproc_rgb_raw(h, raw, 1, wb,", ""),
        ("│               put_row, &rc)", "≈ 47 ms"),
        ("│ ├ RAW10 2×2 去马赛克", "640×480→320×240"),
        ("│ ├ 黑电平 / 白平衡 / 增益", ""),
        ("│ └ put_row → pic[back]", "cacheable 读 slot"),
        ("└ auto_exposure(c, n)", "写曝光 / 增益"),
    ]),
    5: ("user/win32.c → trap.c → win32k.c", [
        ("capture_main", ""),
        ("└ OverlayFrame(hwnd, 0, 0,", ""),
        ("               320, 240, pic[back])", ""),
        ("  └ k(W32_OVERLAY) → svc #0", "EL0 → EL1"),
        ("    └ usertrap → syscall", ""),
        ("      └ sys_win32k", ""),
        ("        └ sys_overlay(h, uarg)", ""),
        ("          └ copyin(struct w32_overlay)", "x,y,w,h,pixels"),
    ]),
    6: ("win32k.c", [
        ("sys_overlay（持 wm）", ""),
        ("└ overlay_want_locked(&sx, &sy, 0)", ""),
        ("  ├ shown(i)，整块在屏上", ""),
        ("  ├ z 序上方无窗口相交", ""),
        ("  └ hwcur", "要硬件光标"),
        ("否 → ovl_dirty = 1", ""),
        ("     queue_present；返回 0", "走 B（12–14）"),
    ]),
    7: ("win32k.c → vc4_firmware_kms.c → vc4_native.c", [
        ("sys_overlay", ""),
        ("├ drm_client_overlay_buffer(w, h, &kva)", ""),
        ("│ └ vc4_native_overlay_buffer", ""),
        ("│   ├ 首次 __get_free_pages ×3", "各 512 KiB"),
        ("│   └ 找 i ≠ ovl_cur 且", ""),
        ("│     sequence ≥ ovl_free_at[i]", "否则 sleep"),
        ("└ copyin ×240 行", "pic → 缓冲 i"),
    ]),
    8: ("win32k.c → vc4_native.c → bcm2835-dma.c", [
        ("drm_client_overlay_set(i, …, 1)", "持 commit_lock"),
        ("└ vc4_native_overlay_set", ""),
        ("  ├ cache_clean_range(缓冲 i)", "dc cvac"),
        ("  ├ commit_wait_locked", ""),
        ("  ├ ovl_free_at[旧] = sequence + 2", ""),
        ("  └ plane_apply_locked(OVERLAY)", ""),
        ("    ├ plane_words → e[0..6]", "裁剪到屏幕"),
        ("    ├ dl_wn(c+1, 2) / dl_w(c+4)", "位置、大小、指针"),
        ("    │ / dl_w(c+6) → hvs_store", "pitch"),
        ("    │ └ bcm2835_dma_store ×3", "每次等 END"),
        ("    └ 出现 / 消失 → commit_locked", "新 list + 切换"),
    ]),
    9: ("硬件（没有软件参与）", [
        ("帧开始：锁存 DISPLIST1", ""),
        ("每个输出行 Y：", ""),
        ("├ 走 list 字 32 → END", ""),
        ("├ y ≤ Y < y+h 的平面命中", ""),
        ("├ AXI 读 w×4 字节", "从 ptr ctx"),
        ("│ 桌面 0xC6000000 / 0xC6384000", ""),
        ("│ overlay 0xC0000000 | PA(缓冲 i)", ""),
        ("├ ptr ctx += pitch", ""),
        ("└ 合成进行缓冲 → FIFO 1", ""),
    ]),
    10: ("硬件（vpu-boot 设好，接管不动）", [
        ("PV2：1280×720@60 时序", "沿用固件的"),
        ("├ 从 FIFO 1 取像素", ""),
        ("├ HDMI 编码器 + PHY → TMDS", ""),
        ("└ 每帧 VFP 开始 → 中断", "接步骤 11"),
        ("vc4_native 只换 HVS 的 list：", ""),
        ("“kept from the firmware;", ""),
        ("  switching the HVS list only”", "板上日志"),
    ]),
    11: ("trap.c → vc4_native.c", [
        ("GPU IRQ 42（PV2 VFP 开始）", ""),
        ("└ kernelirq / userirq", ""),
        ("  └ devintr", "irq == PV2_IRQ"),
        ("    └ vc4_native_irq", ""),
        ("      ├ pv_write(PV_INTSTAT, VFP)", "清中断"),
        ("      ├ hvs_write(DISPLIST1, vbl_list)", "仅 vc4flipvbl=1"),
        ("      ├ native.sequence++", ""),
        ("      └ wakeup(&native.sequence)", "叫醒 commit"),
    ]),
    12: ("user/camview.c → user/win32.c → win32k.c", [
        ("capture_main：PostMessage(WM_FDREADY)", "没上平面时"),
        ("CamProc(WM_FDREADY) → InvalidateRect", ""),
        ("CamProc(WM_PAINT)", ""),
        ("├ BeginPaint", ""),
        ("├ SetDIBitsToDevice(pic[i])", ""),
        ("│ └ W32_BLIT → sys_blit", "copyin → back"),
        ("└ EndPaint → W32_ENDPAINT", "back → surf"),
        ("  └ window_to_screen", "接步骤 13"),
    ]),
    13: ("win32k.c → vc4_native.c", [
        ("window_to_screen → compose", "合成到 shadow"),
        ("└ shadow_to_fb → queue_present", "工作队列"),
        ("present_fn（presentwq）", ""),
        ("├ copy_to_buffer(b, damage)", "步骤 14"),
        ("└ drm_client_flip(b)", ""),
        ("  └ vc4_native_page_flip", ""),
        ("    └ commit_locked(b)", ""),
        ("      ├ build_list(k^1, b) → dl_w", "ctl 字最后写"),
        ("      ├ hvs_write(HVS_DISPLIST1)", "0x20 / 0x40"),
        ("      ├ sleep(&native.sequence)", "等步骤 11"),
        ("      └ 读 DISPLACT1；act = k", "front = b"),
    ]),
    14: ("win32k.c → bcm2835-dma.c", [
        ("copy_to_buffer(b, reg)", ""),
        ("├ 左右对齐到 16 字节", "128 位突发"),
        ("├ dcache_range(shadow 行, clean)", ""),
        ("└ bcm2835_dma_copy(&d, 1)", "通道 4"),
        ("  ├ 2D CB：YLENGTH = rows-1", "dmatd=1"),
        ("  ├ CS = ACTIVE", ""),
        ("  ├ 等 ACTIVE 清零（不是 END）", "横纹修正"),
        ("  └ 失败 → use_dma = 0", "改 CPU memmove"),
    ]),
}
GROUPS = [("接管（一次）", PURPLE, [0, 1, 2]), ("取帧 / 转换", OR, [3, 4]),
          ("A：overlay 平面（-O）", TEAL, [5, 6, 7, 8]), ("硬件扫描 / 中断", RED, [9, 10, 11]),
          ("B：普通窗口路径", IND, [12, 13, 14])]
SNAME = {n: s for n, s, c in STEPS}
SCOL = {n: c for n, s, c in STEPS}
CY0 = 1262
text(W / 2, CY0 + 28, "每一步的函数调用链（编号与上图步骤条一致；右侧灰字 = 说明）", 20, "#111", "middle", True)
text(W / 2, CY0 + 50, "从 2026-12-04 的源码逐个核对：user/camview.c · user/win32.c · win32k.c · vc4_firmware_kms.c · "
     "vc4_native.c · bcm2835-dma.c · unicam.c · trap.c", 12, "#555", "middle")
GW, GAP = (W - 48 - 4 * 14) / 5, 14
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
        badge(gx + 18, py + 18, n, SCOL[n])
        text(gx + 36, py + 23, SNAME[n], 14, SCOL[n], "start", True)
        text(gx + GW - 10, py + 23, where, 9.5, GRAY, "end")
        for k, (code, note) in enumerate(lines):
            ly = py + 46 + k * LH
            mono = all(ord(ch) < 128 or ch in "├└│─×→≥≤≠…" for ch in code)
            ind = len(code) - len(code.lstrip(" "))
            text(gx + 12 + ind * 6.32, ly, code.lstrip(" ").replace("  ", "\u00a0\u00a0"), 10.5, "#1d1d1d", "start", False, True)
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
open(sys.argv[1] if len(sys.argv) > 1 else "doc/svg/display-arch-overlay.svg", "w", encoding="utf-8").write(svg)
