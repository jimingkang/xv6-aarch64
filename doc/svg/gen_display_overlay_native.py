#!/usr/bin/env python3
"""Display output under vpu-boot with the ARM in full control (vc4_native,
vpunative=1, HVS stores by DMA channel 5) and the camera on the HVS overlay
plane (camview -O).  Same style as new_vpu_imx219_camera-arch-imx219-display-v2.svg;
the pixel output chain is split step by step (the "camview 采集线程" row of
the older diagrams is broken into its steps), and the display lists are
shown word by word with three planes (desktop, overlay, cursor).

Values: 2026-12-04 board log (vpu-boot ECTRL=fw, DISPECTRL 71bf0000) and
kernel/drivers/gpu/drm/vc4/vc4_native.c (plane_words, build_list,
plane_apply_locked, vc4_native_overlay_set), win32k.c (sys_overlay,
copy_to_buffer), user/camview.c.  camview -O has not run on the board yet.

  python3 doc/svg/gen_display_overlay_native.py doc/svg/imx219-display-overlay-native.svg
"""
import sys

W, H = 1700, 1500
MONO = "Menlo,'SF Mono',Consolas,'DejaVu Sans Mono',monospace"
OR, TEAL, RED, GREEN, GRAY, PURPLE, BLUE, GOLD = (
    "#e65100", "#00838f", "#c62828", "#2e7d32", "#57606a", "#6e40c9", "#1565c0", "#b26a00")
out = []


def esc(s):
    return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def text(x, y, s, size=12, fill="#333", anchor="start", bold=False, mono=False):
    fam = f' font-family="{MONO}"' if mono else ""
    out.append(f'<text x="{x}" y="{y}" font-size="{size}" fill="{fill}" text-anchor="{anchor}" '
               f'font-weight="{"bold" if bold else "normal"}"{fam}>{esc(s)}</text>')


def rect(x, y, w, h, fill="#fff", stroke="#888", sw=1.4, rx=8, dash=None):
    d = f' stroke-dasharray="{dash}"' if dash else ""
    out.append(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="{rx}" fill="{fill}" '
               f'stroke="{stroke}" stroke-width="{sw}"{d}/>')


def arrow(x1, y1, x2, y2, c="#444", sw=1.8, dash=None):
    d = f' stroke-dasharray="{dash}"' if dash else ""
    out.append(f'<path d="M{x1},{y1} L{x2},{y2}" stroke="{c}" stroke-width="{sw}" fill="none"{d} '
               f'marker-end="url(#ar)"/>')


def poly(pts, c="#444", sw=1.8, dash=None):
    d = f' stroke-dasharray="{dash}"' if dash else ""
    p = " L".join(f"{x},{y}" for x, y in pts)
    out.append(f'<path d="M{p}" stroke="{c}" stroke-width="{sw}" fill="none"{d} marker-end="url(#ar)"/>')


def badge(x, y, n, c):
    out.append(f'<circle cx="{x}" cy="{y}" r="11" fill="{c}"/>')
    text(x, y + 4.2, str(n), 11.5, "#fff", "middle", True)


def step_box(x, y, w, h, n, title, lines, c, fill, mono_from=99):
    rect(x, y, w, h, fill, c, 1.5, 8)
    badge(x + 16, y + 17, n, c)
    text(x + 32, y + 22, title, 13.5, c, "start", True)
    for i, l in enumerate(lines):
        text(x + 12, y + 44 + i * 17, l, 11.5, "#333" if i < mono_from else "#555", "start",
             False, i >= mono_from)


# ------------------------------------------------------------------ header
text(W / 2, 36, "显示输出（vpu-boot ECTRL=fw + vpunative=1）：ARM 全接管 HVS，camera 走 overlay 平面", 22,
     "#111", "middle", True)
text(W / 2, 58, "ARM 不直接 store HVS（会卡死该核）：每个 HVS 字都由 DMA 通道 5 写；像素拷贝走 DMA 通道 4。"
     "数值取自 2026-12-04 板上日志与 vc4_native.c / win32k.c / camview.c；camview -O 待上板验证", 12, GRAY,
     "middle")

# ---------------------------------------------------------- pixel chains
Y0 = 80
rect(24, Y0, W - 48, 545, "#fbfdfd", TEAL, 1.6, 10)
text(42, Y0 + 28, "像素输出链：camview 采集线程拆开的每一步（上：-O 走 overlay 平面；下：普通路径 / overlay 被挡时）",
     15.5, TEAL, "start", True)

BW, BH, GAP = 375, 112, 36
xs = [44 + i * (BW + GAP) for i in range(4)]

# shared first three steps
YA = Y0 + 48
step_box(xs[0], YA, BW, BH, 1, "CSI-2 → unicam → CAMDMA 槽",
         ["IMX219 RAW10 640×480 · 2 lane · 约 23.7 fps", "unicam DMA 写 CAMDMA 槽（384000 B / 帧）",
          "CSI1 IRQ 39：一帧收完 → 槽可 DQBUF", "seq 计数；采集线程来不及就丢帧（~13%）"],
         OR, "#fff7ef")
step_box(xs[1], YA, BW, BH, 2, "camview 采集线程：VIDIOC_DQBUF",
         ["V4L2 零拷贝：CAMDMA 槽 mmap 进用户态（只读）", "camcache 默认 cacheable：DQBUF 时内核先",
          "  invalidate 这一槽的 dcache，再交给用户", "camcache=0 → Normal-NC（逐字节读 DRAM，慢）"],
         OR, "#fff7ef")
step_box(xs[2], YA, BW, BH, 3, "camproc：RAW10 → RGB（convert）",
         ["去马赛克（半尺寸）→ 320×240 COLORREF", "黑电平 64 · 白平衡 r/b 增益 · 拉伸 · AE",
          "写进 pic[back]（用户态三缓冲 pic[0..2]）", "板上 47 ms / 帧（cacheable；NC 时 119 ms）"],
         OR, "#fff7ef")
arrow(xs[0] + BW, YA + BH / 2, xs[1] - 4, YA + BH / 2, OR)
arrow(xs[1] + BW, YA + BH / 2, xs[2] - 4, YA + BH / 2, OR)
# fork
rect(xs[3], YA, BW, BH, "#fff", GRAY, 1.3, 8, "5 4")
text(xs[3] + BW / 2, YA + 26, "分叉：camview 启动参数 / 平面是否可用", 13, GRAY, "middle", True)
text(xs[3] + 12, YA + 50, "-O 且 OverlayFrame() 返回 1 → 已上屏（A）", 11.5, TEAL)
text(xs[3] + 12, YA + 70, "否则 PostMessage(WM_FDREADY) → 普通路径（B）", 11.5, PURPLE)
text(xs[3] + 12, YA + 90, "返回 0：被挡 / 不在屏内 / 无 native 后端", 11.5, "#555")
arrow(xs[2] + BW, YA + BH / 2, xs[3] - 4, YA + BH / 2, OR)

# lane A: overlay
YB = YA + BH + 46
text(W - 80, YB - 12, "A · camview -O：视频直接进 HVS 第二个 RGB 平面（不 BLIT、不合成、不拷 slot、不翻页）", 13.5,
     TEAL, "end", True)
step_box(xs[0], YB, BW, BH, 4, "OverlayFrame(hwnd,0,0,320,240,pic)",
         ["user32 → W32_OVERLAY 系统调用", "参数：窗口内矩形 + pic[back] 的用户地址",
          "pixels=0 表示放弃平面", "（采集线程里调用，不经窗口消息）"], TEAL, "#effafb")
step_box(xs[1], YB, BW, BH, 5, "win32k sys_overlay：能不能上平面",
         ["校验 owner、矩形在窗口内", "overlay_want_locked()：在屏内、未最小化、",
          "  Z 序之上无窗口相交、硬件光标、native、", "  list 只归 ARM、无 hwoverlay=0"], TEAL, "#effafb")
step_box(xs[2], YB, BW, BH, 6, "copyin → overlay 缓冲 i",
         ["drm_client_overlay_buffer()：3 块 buddy", "  320×240×4 = 300 KiB，cacheable",
          "CPU 逐行 copyin pic → 缓冲 i（1 次拷贝）", "clean dcache 到 PoC（HVS 不经 CPU 缓存）"],
         TEAL, "#effafb")
step_box(xs[3], YB, BW, BH, 7, "vc4_native_overlay_set()",
         ["ch5 原地改正在扫的 list 里 overlay 项：", "  字 1 位置 · 字 2 宽高 · 字 4 指针 · 字 6 pitch",
          "下一帧开头 HVS 锁存 → 从缓冲 i 取像素", "换下的缓冲 ovl_free_at = seq+2 才复用"],
         TEAL, "#effafb")
for i in range(3):
    arrow(xs[i] + BW, YB + BH / 2, xs[i + 1] - 4, YB + BH / 2, TEAL)
poly([(xs[3] + BW / 2, YA + BH), (xs[3] + BW / 2, YA + BH + 18), (xs[0] + BW / 2, YA + BH + 18),
      (xs[0] + BW / 2, YB - 22)], TEAL, 1.6, "5 4")

# lane B: normal path
YC = YB + BH + 50
text(W - 60, YC - 12, "B · 普通路径（无 -O，或 overlay 被挡 / 返回 0）：视频像素再搬 3 次，跟着桌面翻页上屏", 13.5,
     PURPLE, "end", True)
BW2 = (W - 48 - 40 - 4 * 30) / 5
xs2 = [44 + i * (BW2 + 30) for i in range(5)]
BH2 = 128
step_box(xs2[0], YC, BW2, BH2, 4, "WM_FDREADY → WM_PAINT",
         ["采集线程 PostMessage", "窗口线程 InvalidateRect", "BeginPaint → SetDIBitsToDevice",
          "  (pic → W32_BLIT)", "EndPaint 发布 back → surf"], PURPLE, "#f6f2fd")
step_box(xs2[1], YC, BW2, BH2, 5, "compose → desktop shadow",
         ["win32k present_fn()：按 Z 序", "把窗口 surf 合成进 shadow", "shadow 1280×720 XRGB，cached",
          "damage ∪ prev_damage", "（第 2 次搬视频）"], PURPLE, "#f6f2fd")
step_box(xs2[2], YC, BW2, BH2, 6, "DMA ch4：shadow → 后台 slot",
         ["copy_to_buffer()：脏矩形对齐 16 B", "逐行 dc cvac（clean shadow）", "bcm2835_dma_copy：1 行 1 个 CB",
          "  （dmatd=1：2D 模式 1 个 CB）", "等 CS_ACTIVE 清零（横纹修复）"], GREEN, "#f1f8f1")
step_box(xs2[3], YC, BW2, BH2, 7, "drm_client_flip(back)",
         ["vc4_native commit_locked()：", "在不被扫的 list 区重建 list", "  （桌面指针 → 新 slot）",
          "ch5 写 DISPLIST1 = 0x20 / 0x40", "睡眠等 PV2 VFP 中断（IRQ 42）"], PURPLE, "#f6f2fd")
step_box(xs2[4], YC, BW2, BH2, 8, "vblank：新 list 生效",
         ["HVS 帧开头锁存 DISPLIST1", "DISPLACT1 进新 list 才算翻完", "旧 slot 再等 1 个 vblank",
          "  （FIFO 排空）才交回 win32k", "flip diag：写在第 487 行，下一帧切"], PURPLE, "#f6f2fd")
for i in range(4):
    arrow(xs2[i] + BW2, YC + BH2 / 2, xs2[i + 1] - 4, YC + BH2 / 2, PURPLE)
poly([(xs[3] + BW - 30, YA + BH), (xs[3] + BW - 30, YA + BH + 26), (W - 36, YA + BH + 26),
      (W - 36, YC - 30), (xs2[0] + BW2 / 2, YC - 30), (xs2[0] + BW2 / 2, YC - 4)], PURPLE, 1.5, "5 4")
text(42, YC + BH2 + 26, "对比：A 每帧 = convert + 1 次 copyin + ch5 写 4 个字；B 每帧 = convert + BLIT + 合成 + ch4 拷 slot + 翻页"
     "（还要等桌面的 vblank）", 12.5, "#333", "start", True)

# ------------------------------------------------------------- HVS block
Y1 = Y0 + 545 + 22
rect(24, Y1, W - 48, 585, "#fbfaff", PURPLE, 1.6, 10)
text(42, Y1 + 28, "HVS（0x7E400000）：DISPLIST1 选哪张 list · dlist SRAM · 三平面 list 逐字（Z 序：桌面 → overlay → 光标）",
     15.5, PURPLE, "start", True)

# registers + SRAM bar
rx, ry = 44, Y1 + 46
rect(rx, ry, 300, 160, "#f6f2fd", PURPLE, 1.4, 8)
text(rx + 12, ry + 22, "寄存器（都经 DMA ch5 写）", 13, PURPLE, "start", True)
regs = [("DISPLIST0 = 0", "#555"), ("DISPLIST1 = 0x20 ⇄ 0x40", PURPLE), ("DISPLIST2 = 0", "#555"),
        ("DISPECTRL = 71bf0000（bit31 清）", "#333"), ("DISPBKGND1 = 80000000", "#333"),
        ("DISPCTRL1 = 805002d0（720 行）", "#333")]
for i, (s, c) in enumerate(regs):
    text(rx + 12, ry + 46 + i * 19, s, 11.5, c, "start", c == PURPLE, True)

bx, by, bw = 370, ry + 8, 1270
rect(bx, by, bw, 34, "#f0f0f0", "#999", 1, 4)
seg = [(0, 8, "#bbb", "0–7 VPU"), (32, 54, "#b9dfb9", "32–53 list 0（22 字）"),
       (64, 86, "#bcd6f2", "64–85 list 1（22 字）")]
scale = bw / 96
for a, b, c, s in seg:
    rect(bx + a * scale, by, (b - a) * scale, 34, c, "#666", 1, 3)
    text(bx + (a + b) / 2 * scale, by + 22, s, 11.5, "#222", "middle", True)
for v in (0, 8, 32, 54, 64, 86, 95):
    text(bx + v * scale, by + 50, str(v), 10, GRAY, "middle", False, True)
text(bx + 1, by + 68, "0–7：VPU 启动时写的 list，接管后不再扫。8–31、54–63、86–95：空闲（END 之后不会被读）。SRAM 共 4096 字，这里只画前 96 字。"
     "list 区间隔 32 字（VC4_DLIST1 = base + 32）", 11, GRAY)
poly([(rx + 300, ry + 61), (bx + 32 * scale - 30, ry + 61), (bx + 32 * scale - 30, by + 17), (bx + 32 * scale - 2, by + 17)], PURPLE, 1.6)

# list tables
TY = Y1 + 225
ROWS = [  # (offset, word, meaning, plane)
    (0, "47007817", "桌面 ctl：7 字·ABGR·EXPAND·1:1·RGBA8888", "desk"),
    (1, "ff000000", "pos0：α=ff · x=0 · y=0", "desk"),
    (2, "42d00500", "pos2：固定 α · 720 × 1280", "desk"),
    (3, "c0c0c0c0", "上下文（HVS 自己回写）", "ctx"),
    (4, "c6000000", "指针 → slot 0（pa 0x06000000）", "ptr"),
    (5, "c0c0c0c0", "指针上下文（HVS 回写）", "ctx"),
    (6, "00001400", "pitch 5120 B", "desk"),
    (7, "47005817", "overlay ctl：ARGB（COLORREF）·EXPAND·1:1", "ovl"),
    (8, "ff0c8258", "pos0：α=ff · x=600 · y=200（例）", "ovlw"),
    (9, "40f00140", "pos2：固定 α · 240 × 320", "ovlw"),
    (10, "c0c0c0c0", "上下文", "ctx"),
    (11, "c0xxxxxx", "指针 → overlay 缓冲 i（每帧改）", "ovlp"),
    (12, "c0c0c0c0", "指针上下文", "ctx"),
    (13, "00000500", "pitch 1280 B（320×4）", "ovlw"),
    (14, "47006017", "光标 ctl：ABGR·1:1（不 EXPAND）", "cur"),
    (15, "ff168280", "pos0：x=640 · y=360（随鼠标改）", "curw"),
    (16, "2013000c", "pos2：预乘 α · 19 × 12", "curw"),
    (17, "c0c0c0c0", "上下文", "ctx"),
    (18, "c0xxxxxx", "指针 → 光标页（64×64）", "cur"),
    (19, "c0c0c0c0", "指针上下文", "ctx"),
    (20, "00000030", "pitch 48 B", "curw"),
    (21, "80000000", "END", "end"),
]
FILL = {"desk": "#e9f3fb", "ptr": "#fde2e2", "ctx": "#f4f4f4", "ovl": "#e0f4f5", "ovlw": "#c9ecee",
        "ovlp": "#fde2e2", "cur": "#f1e9fb", "curw": "#e3d3f7", "end": "#fbe9e7"}


def list_table(x, base, title, c, active, ptr_slot):
    rows = ROWS
    col_w = 383
    rect(x, TY, 2 * col_w + 26, 300, "#fff", c, 1.8 if active else 1.4, 8, None if active else "6 4")
    text(x + 12, TY + 22, title, 13, c, "start", True)
    for k, (o, wd, mean, kind) in enumerate(rows):
        cx = x + 10 + (k // 11) * (col_w + 6)
        cy = TY + 34 + (k % 11) * 23.5
        if kind == "ptr" and ptr_slot:
            wd, mean = "c6384000", "指针 → slot 1（pa 0x06384000）"
        rect(cx, cy, col_w, 21, FILL[kind], "#aaa", 0.8, 3)
        text(cx + 6, cy + 15, f"{base + o:3d}", 11, GRAY, "start", False, True)
        text(cx + 36, cy + 15, wd, 11.5, RED if kind in ("ptr", "ovlp") else "#111", "start",
             kind in ("ptr", "ovlp", "ovlw", "curw"), True)
        text(cx + 112, cy + 15, mean, 11, "#333")


LX0, LX1 = 44, 44 + 2 * 383 + 26 + 18
list_table(LX0, 32, "list 0（字 32–53）· DISPLIST1 = 0x20 时 HVS 在扫", GREEN, True, False)
list_table(LX1, 64, "list 1（字 64–85）· 空闲：下一次结构变化 / 翻页在这里重建", BLUE, False, True)
text(44, TY + 322, "深色字 = 平面不变时原地改的字（ch5 dl_wn / dl_w，下一帧生效）：overlay 字 1、2、4、6 每帧；光标字 1、2 随鼠标。"
     "红色 = 指针。ctl 字永远最后写、上下文字（3、5）只在不被扫的 list 里写。", 11.5, "#333")
text(44, TY + 342, "平面出现 / 消失（overlay 上屏或被挡、光标显隐）= list 结构变化：在另一区整张重建（先写非控制字，"
     "再从上层到下层写 ctl），然后切 DISPLIST1。", 11.5, "#333")

# ------------------------------------------------------- scan-out chain
Y2 = Y1 + 585 + 22
CH = [("HVS 通道 1", "每行：DISPLIST1 → END\n桌面铺底 → 叠 overlay → 叠光标", PURPLE),
      ("FIFO 1", "合成好的一行像素\n不写回内存", PURPLE),
      ("Pixel Valve 2", "1280×720@60（VPU 设好）\nVFP → IRQ 42 唤醒翻页", BLUE),
      ("HDMI 核心 + PHY", "PLLH 74.25 MHz\nHD_VID_CTL=80000000", BLUE),
      ("显示器", "1280×720 HDMI", BLUE)]
cw = (W - 48 - 4 * 34) / 5
for i, (t, s, c) in enumerate(CH):
    x = 24 + i * (cw + 34)
    rect(x, Y2, cw, 78, "#f7f9fd" if c == BLUE else "#f6f2fd", c, 1.5, 8)
    text(x + cw / 2, Y2 + 24, t, 14, c, "middle", True)
    for j, l in enumerate(s.split("\n")):
        text(x + cw / 2, Y2 + 46 + j * 17, l, 11.5, "#333", "middle")
    if i < 4:
        arrow(x + cw, Y2 + 39, x + cw + 30, Y2 + 39, c)

# ------------------------------------------------------------- footer
Y3 = Y2 + 100
rect(24, Y3, W - 48, 128, "#fffdf5", GOLD, 1.4, 10, "5 4")
text(42, Y3 + 24, "谁写什么（对照 2026-12-04 日志）", 14, GOLD, "start", True)
foot = [
    "接管：DISPECTRL was 71bf0000（bit31 清）→ DMA store test DISPBKGND1 reads 80000000 → dlist write word 20..27 / 40..47"
    " → DISPLIST1 = 20 → frame ok → enable PV2 vblank IRQ → card0 native HVS/PV2 KMS",
    "VPU（vpu-boot）只在启动时设好 PLLH / HDMI / PV2 / 自己的 list（字 0–7），接管后不再碰 HVS；"
    "ARM 的每个 HVS 字（寄存器、list）都经 ch5：ARM 写 store_cb + ch5 CS，DMA 引擎把字写进 HVS",
    "ch4 只搬像素（shadow → slot），与是否接管无关；横纹是 ch4 等 END（第一个 CB 就返回）改为等 ACTIVE 修好的",
    "camview -O 的 overlay 平面：每帧只动 overlay 项 4 个字；被挡 / 拖动 → ovl_dirty → present 重判，"
    "平面变化和新桌面进同一张 list、同一帧生效（待上板验证）",
]
for i, l in enumerate(foot):
    text(42, Y3 + 48 + i * 19, l, 11.5, "#333")

svg = (f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" viewBox="0 0 {W} {H}" '
       f"font-family=\"'PingFang SC','Hiragino Sans GB','Noto Sans CJK SC','WenQuanYi Zen Hei','Helvetica Neue',"
       f"Arial,sans-serif\" font-size=\"13\"><defs><marker id=\"ar\" viewBox=\"0 0 10 10\" refX=\"9\" refY=\"5\" "
       f"markerWidth=\"7\" markerHeight=\"7\" orient=\"auto-start-reverse\"><path d=\"M0,0 L10,5 L0,10 z\" "
       f"fill=\"context-stroke\"/></marker></defs><rect width=\"{W}\" height=\"{H}\" fill=\"#fafbfc\"/>\n"
       + "\n".join(out) + "\n</svg>\n")
open(sys.argv[1] if len(sys.argv) > 1 else "doc/svg/imx219-display-overlay-native.svg", "w",
     encoding="utf-8").write(svg)
