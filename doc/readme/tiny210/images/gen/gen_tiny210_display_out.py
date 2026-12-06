#!/usr/bin/env python3
"""Tiny210 "display output" detail, after the right-hand panel of the rpi3
imx219-camera-arch-imx219-display-detail diagram: the buffers one frame of
a win32 application passes through (GDI batch -> back -> surf -> shadow ->
KMS slot), win32k -> drm_client -> exynos FIMD, the FIMD register sets of
window 0 (primary) and window 4 (cursor) with their shadow/active halves,
the scan-out pipeline to the S70 panel, and the three common updates.

Register values: S70 panel 800x480 (hfp 80 hbp 36 hsw 10, vfp 22 vbp 15
vsw 8), HCLK_DSYS 166.75 MHz, CLKVAL 5 -> VCLK 27.79 MHz, 926x525 total ->
57.2 Hz computed (board: vblank every 16.9 ms).  Cursor example: 12x19
arrow at (400, 240).  Checked against s3c-fb.c / exynos_drm_fimd.c /
win32k.c, 2026-12-06.

  python3 gen_tiny210_display_out.py display-out.svg
"""
import sys

W = 1000
MONO = "Menlo,'SF Mono',Consolas,'DejaVu Sans Mono',monospace"
TEAL, BLUE, PURPLE, RED, OR, GREEN, GRAY, IND = (
    "#00796b", "#1f5fae", "#7b3fb3", "#c62828", "#c25a00", "#2e7d32", "#57606a", "#3949ab")
out = []


def esc(s):
    return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def asc(s):
    return all(ord(ch) < 128 for ch in s)


def text(x, y, s, size=12, fill="#333", anchor="start", bold=False, mono=False):
    fam = f' font-family="{MONO}"' if mono else ""
    out.append(f'<text x="{x}" y="{y}" font-size="{size}" fill="{fill}" text-anchor="{anchor}" '
               f'font-weight="{"bold" if bold else "normal"}"{fam}>{esc(s)}</text>')


def rect(x, y, w, h, fill="#fff", stroke="#888", sw=1.5, rx=8, op=1, dash=None):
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
    text(x, y + 4.2, str(n), 11, "#fff", "middle", True)


def flowbox(x, y, w, h, title, lines, c, fill="#fff"):
    rect(x, y, w, h, fill, c, 1.8, 8)
    text(x + w / 2, y + 23, title, 15, c, "middle", True)
    for i, l in enumerate(lines):
        text(x + w / 2, y + 42 + i * 15, l, 11.5, "#333", "middle", False, asc(l))


def card(x, y, w, h, title, lines, c):
    rect(x, y, w, h, "#fff", c, 1.5, 8)
    text(x + w / 2, y + 22, title, 13.5, c, "middle", True)
    for i, l in enumerate(lines):
        text(x + w / 2, y + 42 + i * 17, l, 11.2, "#333", "middle", False, asc(l))


def btag(x, y, label, c):
    """Buffer-number tag; right edge at x."""
    w = 12 + 14 * len(label)
    rect(x - w, y - 11, w, 20, c, c, 0, 10)
    text(x - w / 2, y + 4, label, 12.5, "#fff", "middle", True)


# One windemo repaint, step by step (windemo-vm.svg puts it under the top flow).
REPAINT = [
    (TEAL, "WndProc 收 WM_PAINT", None, ["内核 kq（win32k 静态数据）", "→ copyout 到用户栈上的 km"],
     ["内核半 + 用户栈", "L2[0x10..0x13]"]),
    (OR, "GDI 命令写进 batch[]", "①", ["用户 bss 0x65C8 起（L2[0x06..0x0A]）", "只有命令，没有像素"], ["只有用户窗口"]),
    (BLUE, "W32_GDI：内核读用户页", None, ["walkaddr：L1[0] → L2 → PA", "kva = PA 读 kalloc 页 → arena 临时缓冲"],
     ["用户页（kalloc 池）", "→ arena"]),
    (GREEN, "内核画进 back", "②", ["GUI arena 0x27000000 起", "explorer 370×360×4 = 520 KiB"],
     ["特权段", "L1[0x270..0x27F]"]),
    (GREEN, "ENDPAINT → surf → shadow", "③④", ["arena 内：back → surf 逐行 memmove", "compose 只拷没被挡住、交集非空的块"],
     ["特权段"]),
    (RED, "present_fn → 后台 slot", "⑤", ["帧缓冲保留区 0x28000000 / 0x28200000", "Normal-NC · XN · copy_to_buffer"],
     ["特权段", "L1[0x280..0x283]"]),
    (RED, "VSYNC：FIMD 扫描", "⑤⑥", ["window 0 读 slot，window 4 读光标缓冲", "按物理地址 DMA，不经过 MMU"], ["只有 FIMD"]),
]


def repaint_table(y):
    """windemo repaints one window: which memory each step touches.  Returns the height."""
    BW = W - 72
    hx = [50, 84, 366, 742]
    n = len(REPAINT)
    h = 46 + n * 46 + 36
    rect(36, y, BW, h, "#fff", "#444", 1.6, 10)
    text(50, y + 22, "windemo 重画一个窗口：每一步用到哪块内存（缓冲号 = 下面像素缓冲链，左边 VA 方块同号）", 13, "#111",
         "start", True)
    for x, t in zip(hx, ["步", "动作", "用到的内存", "谁看得见"]):
        rect(x - 4, y + 32, (hx[hx.index(x) + 1] if x != hx[-1] else 958) - x - 6, 20, "#eef1f4", "#d0d7de", 1, 3)
        text(x + 2, y + 46, t, 11.5, "#225", "start", True)
    for i, (c, t, tag, mem, vis) in enumerate(REPAINT):
        yy = y + 70 + i * 46
        badge(hx[0] + 12, yy + 4, i + 1, c)
        text(hx[1], yy + 9, t, 12.5, c, "start", True)
        if tag:
            btag(hx[2] - 10, yy + 4, tag, c)
        for k, l in enumerate(mem):
            text(hx[2], yy + 9 + k * 15, l, 11, "#333")
        for k, l in enumerate(vis):
            text(hx[3], yy + 9 + k * 15, l, 11, "#555")
        if i < n - 1:
            out.append(f'<line x1="48" y1="{yy + 30}" x2="{36 + BW - 12}" y2="{yy + 30}" stroke="#e1e4e8" stroke-width="1"/>')
    text(50, y + h - 12, "1–2 步只碰 windemo 自己的栈和 bss；从 3 开始全在它看不到的内核空间（compose 越界发生在 5，已修）",
         11, RED, "start", True)
    return h


ROWY = {}


def build(repaint=False):
    """Draw the panel into `out`; returns its height.  ROWY maps ①..⑥ to (y, h).
    repaint=True adds the per-step memory table under the top flow."""
    out.clear()
    ROWY.clear()
    X0, Y0 = 12, 12
    FR = len(out)
    out.append("")          # outer frame, filled in at the end
    text(X0 + 20, Y0 + 30, "显示输出", 18, OR, "start", True)
    text(X0 + 112, Y0 + 30, "Tiny210：win32 应用 → win32k 在 GUI arena 合成 → CPU 拷进 KMS slot → FIMD window 0 "
         "扫描 → S70；光标 = window 4", 12, "#555")

    # --------------------------------------------------------------- top flow
    y = Y0 + 50
    flowbox(36, y, 270, 64, "应用（windemo / explorer）", ["WM_PAINT：BeginPaint →", "FillRect / TextOut → EndPaint"], OR)
    flowbox(360, y, 270, 64, "win32k 消息队列", ["W32_GETMSG 睡在 kq ← post_win", "InvalidateRect → WM_PAINT"], OR)
    flowbox(684, y, 280, 64, "win32k GDI / KMS", ["W32_GDI → back · ENDPAINT → surf", "→ shadow → KMS slot → flip"], OR)
    path([(306, y + 32), (358, y + 32)], OR, 2.5)
    path([(630, y + 32), (682, y + 32)], OR, 2.5)

    # --------------------------------------------------------------- buffer chain
    by = y + 84
    if repaint:
        path([(824, y + 64), (824, by - 2)], OR, 2.2)
        by += repaint_table(by) + 16
    BW = W - 72
    CHAIN = len(out)
    out.append("")
    text(50, by + 22, "像素缓冲链（一帧 win32 画面经过的 5 块内存 + 光标缓冲；① 在用户态，②③④ 属 win32k，⑤⑥ 属显示驱动）",
         13, TEAL, "start", True)
    cols = [50, 170, 290, 520, 760, 950]
    heads = ["缓冲", "归属", "大小 / 地址", "谁写（怎么来的）", "谁读"]
    for k, h in enumerate(heads):
        rect(cols[k] - 4, by + 32, cols[k + 1] - cols[k] - 6, 20, "#ddefed", "#b8dad6", 1, 3)
        text(cols[k] + 2, by + 46, h, 11.5, "#225", "start", True)
    rows = [
        ("① batch[]", "GDI 批处理", OR, "#fff4e5", ["user32（每进程）", "用户态 bss"],
         ["16 KiB 静态数组", "VA 0x65C8 起（windemo）", "一次 W32_GDI ≤ 32 KiB"],
         ["FillRect / TextOut / LineTo", "只记命令（坐标、颜色、字）", "不碰像素"],
         ["sys_gdi → copyin", "→ arena 临时缓冲"]),
        ("② back", "离屏表面", GREEN, "#e8f4e8", ["win32k", "每个顶层窗口一块"],
         ["win_alloc(w×h×4)", "GUI arena 0x27xxxxxx", "explorer 370×360 = 520 KiB"],
         ["sys_gdi 逐条光栅化", "sys_blit copyin 用户像素", "（StretchBlt / SetDIBits）"],
         ["W32_ENDPAINT 拷进 surf", "（只拷 painting 区）"]),
        ("③ surf", "前台表面", GREEN, "#e8f4e8", ["win32k", "和 back 成对"],
         ["同 back 大小", "GUI arena", "W32_MOVE 改大小时重分配"],
         ["ENDPAINT：back → surf", "合成器看不到画了一半的窗口"],
         ["window_to_screen", "compose（移动 / 关窗）"]),
        ("④ shadow", "整屏合成", TEAL, "#e4f5f2", ["win32k", "全屏 1 块"],
         ["800×480×4 = 1.5 MiB", "GUI arena（D-cache 关）"],
         ["按 Z 序 memmove 各 surf", "只拷没被上层挡住的块", "damage ∪= 改动区"],
         ["present_fn →", "copy_to_buffer"]),
        ("⑤ KMS slot", "0 / 1", BLUE, "#e3edfb", ["exynos FIMD KMS", "借给 win32k"],
         ["帧缓冲保留区 4 MiB", "slot0 0x28000000", "slot1 0x28200000（1 MiB 对齐）"],
         ["copy_to_buffer：CPU 逐行 memmove", "后台 slot 的 damage ∪ prev_damage", "（没有 DMA / 2D 引擎）"],
         ["FIMD window 0 DMA", "每帧整屏读 1.5 MiB", "VIDW00ADD0B0 指向谁读谁"]),
        ("⑥ 光标缓冲", "window 4", OR, "#fff4e5", ["exynos FIMD KMS", "window 4 专用"],
         ["72×64×4 = 18 KiB", "0x28377000（slot1 之后）"],
         ["fimd_cursor_set：12×19 箭头", "ARGB 拷到第 4 列起"],
         ["FIMD window 4 DMA", "VIDOSD4A/B 定位置"]),
    ]
    ry = by + 58
    for name, sub, c, f, own, size, wr, rd in rows:
        n = max(len(own), len(size), len(wr), len(rd), 2)
        rh = 12 + n * 15
        rect(44, ry, BW - 16, rh, f, c, 1.3, 6)
        text(52, ry + 17, name, 12.5, c, "start", True)
        text(52, ry + 32, sub, 11, c, "start", True)
        for cx, lst in zip(cols[1:5], (own, size, wr, rd)):
            for i, l in enumerate(lst):
                text(cx, ry + 16 + i * 15, l, 10.8, "#333", "start", False, asc(l))
        if name.startswith(("①", "②", "③", "④")):
            path([(66, ry + rh), (66, ry + rh + 7)], c, 1.6)
        ROWY[name[0]] = (ry, rh)
        ry += rh + 8
    chain_h = ry - by + 4
    out[CHAIN] = (f'<rect x="36" y="{by}" width="{BW}" height="{chain_h}" rx="10" fill="#f2faf9" '
                  f'stroke="{TEAL}" stroke-width="1.6"/>')

    # --------------------------------------------------------------- win32k -> drm -> fimd
    ky = by + chain_h + 16
    rect(36, ky, 600, 132, "#fff", OR, 1.6, 8)
    text(50, ky + 22, "win32k → drm_client → exynos_drm_fimd → s3c-fb", 14, OR, "start", True)
    kl = ["present_fn()：damage ∪ prev_damage → 后台 slot（工作队列 win32k-present）",
          "drm_client_flip(b)：commit_lock → commit_locked(b) → 睡到 vblank",
          "fimd_set_scanout(d, b) → s3c_fb_set_scanout(pa)：写 VIDW00ADD0B0 / ADD1B0",
          "drm_client_cursor_move(x, y, 1) → fimd_cursor_move：只写 window 4 寄存器",
          "每帧最多翻一次；输入和系统调用在 flip 睡眠时照常运行"]
    for i, l in enumerate(kl):
        text(50, ky + 44 + i * 18, l, 11.2, "#333")
    rect(664, ky, 300, 132, "#e4f5f2", TEAL, 1.6, 8)
    text(814, ky + 24, "CPU memmove（代替 DMA 引擎）", 14, TEAL, "middle", True)
    for i, l in enumerate(["copy_to_buffer()：逐行 memmove", "Cortex-A8 单核 · D-cache 关", "slot 是 Normal-NC：写直达 DDR，",
                           "不用 clean cache · 只拷 damage", "!越界会读穿到 0x28400000（已修）"]):
        text(814, ky + 46 + i * 17, l.lstrip("!"), 11.2, RED if l.startswith("!") else "#333", "middle", False, asc(l))
    path([(636, ky + 66), (662, ky + 66)], TEAL, 2.2)
    path([(814, ky + 132), (814, ky + 156)], TEAL, 2.2)
    text(824, ky + 150, "写像素进 slot / 写寄存器", 11, TEAL, "start", True)

    # --------------------------------------------------------------- FIMD registers
    fy = ky + 160
    rect(36, fy, BW, 456, "#f8f4fd", PURPLE, 1.6, 10)
    text(50, fy + 24, "FIMD（0xF8000000）：window 0 / window 4 寄存器 · CPU 写的是影子，VSYNC 时锁存成活动值", 14, PURPLE,
         "start", True)
    rect(50, fy + 38, 226, 88, "#fff", PURPLE, 1.5, 6)
    for i, (a, b, bold) in enumerate((("SHADOWCON b0", "CH0 开（window 0）", False),
                                      ("SHADOWCON b4", "CH4 开（光标）", False),
                                      ("SHADOWCON b14", "PROTECT4", True),
                                      ("VIDINTCON0", "0x9001 帧中断", False))):
        text(60, fy + 56 + i * 17, a, 10.8, PURPLE if bold else "#333", "start", bold, True)
        text(160, fy + 56 + i * 17, b, 10.5, "#555")
    rect(290, fy + 38, 660, 88, "#fff", PURPLE, 1.2, 6)
    text(302, fy + 56, "时序（s3c_fb_probe 写一次，KMS 不改）：S70 800×480，总 926×525", 11.5, PURPLE, "start", True)
    for i, (a, b) in enumerate((("VIDCON0  = 0x153", "CLKVAL 5 · 分频 · ENVID：VCLK = 166.75 / 6 = 27.79 MHz"),
                                ("VIDCON1  = 0xE0", "VCLK / HSYNC / VSYNC 反相"),
                                ("VIDTCON0 = 0x0E1507", "VBPD 14 · VFPD 21 · VSPW 7（值 − 1）"),
                                ("VIDTCON1 = 0x234F09", "HBPD 35 · HFPD 79 · HSPW 9；VIDTCON2 = 0xEFB1F"))):
        text(302, fy + 74 + i * 14, a, 10.3, "#333", "start", False, True)
        text(470, fy + 74 + i * 14, b, 10.3, "#555")


    def regcol(x, title, c, rows_):
        rect(x, fy + 138, 440, 262, "#fff", c, 1.6, 8)
        text(x + 12, fy + 160, title, 12.5, c, "start", True)
        for i, (off, name, val, note, hl) in enumerate(rows_):
            yy = fy + 170 + i * 25
            rect(x + 10, yy, 420, 21, hl or "#fff", c if hl else "#cfd6de", 1, 4)
            text(x + 16, yy + 15, off, 10, GRAY, "start", False, asc(off))
            text(x + 52, yy + 15, name, 10.5, "#222", "start", True, True)
            text(x + 190, yy + 15, val, 10.5, "#111", "start", True, True)
            text(x + 290, yy + 15, note, 10.2, "#555")


    regcol(50, "window 0（主平面）· 正在扫 slot 0", BLUE, [
        ("020", "WINCON0", "0x0000002d", "XRGB8888 · ENWIN", None),
        ("040", "VIDOSD0A", "0x00000000", "左上 (0, 0)", None),
        ("044", "VIDOSD0B", "0x0018f9df", "右下 (799, 479)", None),
        ("048", "VIDOSD0C", "0x0005dc00", "384000 字", None),
        ("0A0", "VIDW00ADD0B0", "0x28000000", "→ slot 0 起始", "#fdecea"),
        ("0D0", "VIDW00ADD1B0", "0x28177000", "slot 0 结束", "#fdecea"),
        ("100", "VIDW00ADD2", "0x00000c80", "PAGEWIDTH 3200 B", None),
        ("影子", "ADD0B0 已写", "0x28200000", "下个 VSYNC 换 slot 1", "#fff4e5"),
        ("影子", "ADD1B0 已写", "0x28377000", "slot 1 结束", "#fff4e5"),
    ])
    regcol(510, "window 4（光标平面）· 箭头在 (400, 240)", OR, [
        ("030", "WINCON4", "0x00000477", "A888 · 像素 α · BURST4", None),
        ("080", "VIDOSD4A", "0x000c80f0", "左上 (400, 240)", "#fff4e5"),
        ("084", "VIDOSD4B", "0x000cd902", "右下 (411, 258)", "#fff4e5"),
        ("088", "VIDOSD4C", "0x00000fff", "ALPHA1 不透明", None),
        ("0C0", "VIDW04ADD0B0", "0x28377010", "→ 光标缓冲 +16 B", "#fff4e5"),
        ("0F0", "VIDW04ADD1B0", "0x28378570", "+ 72×4×19", "#fff4e5"),
        ("110", "VIDW04ADD2", "0x001e0030", "OFFSIZE 240 · 宽 48 B", "#fff4e5"),
        ("158", "W4KEYCON0/1", "0 / 0", "关色键", None),
        ("260", "BLENDCON", "bit0 = 1", "8 位像素 α", None),
    ])
    text(50, fy + 422, "翻页只改 window 0 的 2 个地址寄存器；光标跟着鼠标改 window 4 的 5 个（橙色），其余在 fimd_cursor_init 写一次",
         11, "#444")
    text(50, fy + 440, "光标宽度凑成 4 的倍数（BURST4）：多出的列取自缓冲左右各 4 列透明边；贴右边缘时向左扩", 11, PURPLE, "start", True)

    # --------------------------------------------------------------- scan-out pipeline
    py = fy + 488
    boxes = [(36, 190, "window 0 DMA", ["按 ADD0B0..ADD1B0 读 DDR"], PURPLE, "#f8f4fd"),
             (252, 160, "混合器", ["叠 window 4（像素 α）"], PURPLE, "#f8f4fd"),
             (438, 200, "时序发生器", ["VCLK 27.79 MHz · 926×525"], BLUE, "#e3edfb"),
             (664, 300, "RGB 并口 → S70 LCD", ["VD[23:0] HSYNC VSYNC VDEN VCLK", "GPF0..3 功能 2 · 800×480"], RED, "#fdf0f0")]
    for x, w, t, ls, c, f in boxes:
        rect(x, py, w, 62, f, c, 1.8, 8)
        text(x + w / 2, py + 23, t, 13.5, c, "middle", True)
        for i, l in enumerate(ls):
            text(x + w / 2, py + 41 + i * 15, l, 10.8, "#444", "middle", False, asc(l))
    path([(226, py + 31), (250, py + 31)], PURPLE, 2.2)
    path([(412, py + 31), (436, py + 31)], PURPLE, 2.2)
    path([(638, py + 31), (662, py + 31)], BLUE, 2.2)
    text(332, py - 8, "window 4 DMA 读 0x28377010 ↓", 10.5, OR, "middle", True)
    path([(538, py + 62), (538, py + 82), (240, py + 82)], GREEN, 1.6, "4 3")
    text(250, py + 98, "VSYNC 帧中断 IRQ 65 → fimd_irq → vblank：影子已锁存，唤醒 flip（板上每 16.9 ms 一次）", 11, GREEN,
         "start", True)

    # --------------------------------------------------------------- bottom three cards
    cy = py + 114
    cw = (BW - 24) / 3
    card(36, cy, cw, 112, "翻页（每帧）", ["present_fn 拷 damage 进后台 slot", "→ 写影子 VIDW00ADD0B0 = 后台",
                                      "→ 睡到 VSYNC，FIMD 换 slot", "→ front = b（≤ 1 帧）"], GREEN)
    card(36 + cw + 12, cy, cw, 112, "光标出现 / 消失", ["出现：SHADOWCON CH4 + WINCON4 ENWIN", "消失：清这两位（fimd_cursor_off）",
                                                 "移出屏幕 / 客户端释放时关", "QEMU 无 window 4 → 软件光标"], BLUE)
    card(36 + 2 * (cw + 12), cy, cw, 112, "光标移动（最常见）", ["PROTECT4 置位 → 改 VIDOSD4A/B",
                                                        "+ VIDW04ADD0B0/1B0/ADD2 → 清", "下一帧一起生效，不撕裂",
                                                        "不重画桌面、不触发 present"], RED)

    H = int(cy + 112 + 28)
    out[FR] = (f'<rect x="{X0}" y="{Y0}" width="{W - 24}" height="{H - 24}" rx="14" fill="#fffaf5" '
               f'stroke="{OR}" stroke-width="2"/>')
    return H


if __name__ == "__main__":
    H = build()
    svg = (f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" viewBox="0 0 {W} {H}" '
           f"font-family=\"'PingFang SC','Hiragino Sans GB','Noto Sans CJK SC','WenQuanYi Zen Hei','Helvetica Neue',"
           f"Arial,sans-serif\" font-size=\"13\"><defs><marker id=\"ar\" viewBox=\"0 0 10 10\" refX=\"9\" refY=\"5\" "
           f"markerWidth=\"7\" markerHeight=\"7\" orient=\"auto-start-reverse\"><path d=\"M0,0 L10,5 L0,10 z\" "
           f"fill=\"context-stroke\"/></marker></defs><rect width=\"{W}\" height=\"{H}\" fill=\"#fafbfc\"/>\n"
           + "\n".join(out) + "\n</svg>\n")
    with open(sys.argv[1] if len(sys.argv) > 1 else "display-out.svg", "w", encoding="utf-8") as f:
        f.write(svg)
