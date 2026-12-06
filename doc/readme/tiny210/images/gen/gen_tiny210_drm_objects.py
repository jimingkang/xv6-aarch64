#!/usr/bin/env python3
"""The five DRM/KMS objects (Framebuffer, Plane, CRTC, Encoder, Connector)
and what each one is on the Tiny210: one column per object, in pipeline
order, with the generic DRM meaning on top, the S5PV210 FIMD hardware and
memory below it, the ids from the 2026-12-06 board log, and the rpi3
counterpart.  Values from kernel/drivers/gpu/drm/drm_simple_kms.c,
exynos/exynos_drm_fimd.c, video/fbdev/s3c-fb.c and doc/readme/tiny210/drm-kms.md.

  python3 gen_tiny210_drm_objects.py drm-objects.svg
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import S, COL  # noqa: E402

W = 1800
X0, GAP = 30, 25
CW = (W - 2 * X0 - 4 * GAP) / 5
FILL = {'b': '#eef4fb', 'o': '#fdf3ea', 'p': '#f8eef6', 'g': '#edf7f1', 'r': '#fbeeed'}


def cx(i):
    return X0 + i * (CW + GAP)


s = S(W, 1150)
s.text(W / 2, 38, "DRM 的五个对象在 Tiny210 上是什么：Framebuffer → Plane → CRTC → Encoder → Connector",
       21, 'middle', '700')
s.text(W / 2, 62, "每列一个对象，按像素流动的顺序；上：Linux DRM 里的定义；中：S5PV210 FIMD 上落到的硬件和内存；"
       "下：实板 drmtest 日志里的 id、代码位置、rpi3 对照。实板地址。", 12.5, 'middle', fill='#555')

objs = [
    ('b', "Framebuffer", "帧缓冲",
     ["一块能被扫描的像素内存，", "带格式、宽高、pitch；", "ADDFB 把 GEM 对象包成 fb_id"]),
    ('o', "Plane", "平面",
     ["从某个 FB 取一块矩形，", "放到 CRTC 画面的某个位置；", "primary / cursor / overlay 按 Z 序叠"]),
    ('p', "CRTC", "扫描控制器",
     ["把各平面混合后按显示模式", "（时序）逐行送出；", "每帧开头产生 vblank"]),
    ('g', "Encoder", "编码器",
     ["把 CRTC 的像素流变成某种", "接口的电信号", "（TMDS / LVDS / DSI / 并口）"]),
    ('r', "Connector", "连接器",
     ["显示设备接在哪：类型、", "连接状态、支持的模式", "（通常读 EDID、检测热插拔）"]),
]

# --------------------------------------------------------------- row 1: DRM meaning
RY, RH = 104, 112
s.text(X0, RY - 12, "① DRM 里是什么（Linux 通用定义）", 13.5, weight='700', fill='#333')
for i, (c, en, zh, ls) in enumerate(objs):
    x = cx(i)
    s.rect(x, RY, CW, RH, FILL[c], COL[c], sw=1.8, rx=10)
    s.text(x + 14, RY + 28, en, 19, weight='700', fill=COL[c])
    s.text(x + 14 + 11 * len(en) + 18, RY + 28, zh, 14, weight='600', fill=COL[c])
    s.lines(x + 14, RY + 52, ls, 12, 18, fill='#333')
    if i < 4:
        s.arrow([(x + CW + 2, RY + RH / 2), (x + CW + GAP - 2, RY + RH / 2)], c, sw=2.4)

# --------------------------------------------------------------- row 2: Tiny210
BY, BH = 262, 380
s.text(X0, BY - 12, "② Tiny210 上是什么（S5PV210 FIMD 0xF8000000 + DDR 帧缓冲保留区）", 13.5, weight='700', fill='#333')


def col_box(i, title, sub, lines, extra=None):
    c = objs[i][0]
    x = cx(i)
    s.rect(x, BY, CW, BH, '#ffffff', COL[c], sw=1.8, rx=10)
    s.rect(x, BY, CW, 54, FILL[c], COL[c], sw=1.8, rx=10)
    s.text(x + 14, BY + 23, title, 14.5, weight='700', fill=COL[c])
    s.text(x + 14, BY + 43, sub, 11.5, fill='#444')
    s.lines(x + 14, BY + 78, lines, 11.5, 18, fill='#333')


# Framebuffer
col_box(0, "两个固定扫描槽（DDR）", "帧缓冲保留区 4 MiB · Normal 不可缓存 · XN", [
    "`slot 0  0x28000000  → fb 256",
    "`slot 1  0x28200000  → fb 257",
    "800×480 XRGB8888，pitch 3200，",
    "每块 1.5 MiB，按 2 MiB 对齐",
    "",
    "GEM dumb 不另外分配内存：",
    "CREATE_DUMB 直接拿一个 slot",
    "fb_id = 0x100 + slot",
    "MAP_DUMB 偏移 = slot × 0x200000",
    "→ 用户 mmap 成 1 MiB section",
    "",
    "win32k 也用这两块（drm_client",
    "buf[]）：CPU memmove 进后台 slot",
    "D-cache 关，写直达 DDR，无需刷 cache",
])
# Plane: three sub-boxes
x = cx(1)
c = 'o'
s.rect(x, BY, CW, BH, '#ffffff', COL[c], sw=1.8, rx=10)
s.rect(x, BY, CW, 54, FILL[c], COL[c], sw=1.8, rx=10)
s.text(x + 14, BY + 23, "FIMD 的硬件 window", 14.5, weight='700', fill=COL[c])
s.text(x + 14, BY + 43, "共 5 个（0–4），编号大的叠在上面", 11.5, fill='#444')
subs = [
    (BY + 66, "primary = window 0", '#2160a0', False,
     ["WINCON0 = 0x2d：XRGB8888，ENWIN", "`VIDW00ADD0B0 / ADD1B0 = 起止地址",
      "翻页只写这 2 个影子寄存器"]),
    (BY + 166, "cursor = window 4", '#a93d8c', False,
     ["WINCON4 = 0x477：A888 每像素 α", "读光标缓冲 0x28377000（18 KiB）",
      "移动只改 VIDOSD4A/B（x<<11 | y）"]),
    (BY + 266, "overlay = window 1–3（未用）", '#888', True,
     ["drm_client_overlay_* 返回 -1", "可接摄像头（FIMC → DDR → win1）",
      "最多 3 个 overlay + 1 个光标"]),
]
for yy, t, sc, dash, ls in subs:
    s.rect(x + 10, yy, CW - 20, 92, '#fff' if not dash else '#fafafa', sc, dash, rx=6, sw=1.4)
    s.text(x + 20, yy + 20, t, 12.5, weight='700', fill=sc)
    s.lines(x + 20, yy + 40, ls, 11, 17, fill='#333' if not dash else '#777')

# CRTC
col_box(2, "混合器 + 时序发生器（FIMD 内部）", "VIDCON0/1 · VIDTCON0..2 · VIDINTCON0", [
    "模式 800×480@57，VCLK 27.79 MHz",
    "`h 800 / 880 / 890 / 926",
    "`v 480 / 502 / 510 / 525",
    "CLKVAL = 5：166.75 MHz / 6",
    "",
    "混合器：window 4 按 α 叠在 window 0 上",
    "",
    "vblank = 帧中断 IRQ 65",
    "VIDINTCON0 = 0x9001；实测 16865 µs",
    "",
    "影子寄存器 + VSYNC 锁存 = 原子翻页",
    "（CPU 写影子，下一帧开头才生效）",
    "",
    "时序由 s3c-fb probe 写一次；",
    "SETCRTC 只把 fb 放上屏，不改时序",
])
# Encoder
col_box(3, "RGB 并口输出级（FIMD 内部）", "不是单独的芯片，也没有单独的驱动", [
    "VIDCON0：VIDOUT 选 RGB 接口",
    "VIDCON1 = 0xE0：VCLK / HSYNC /",
    "  VSYNC 极性（按面板表）",
    "`DISPLAY_CONTROL 0xE0107008 = 2",
    "  选 RGB 路径",
    "",
    "引脚：GPF0..GPF3 切到功能 2",
    "→ VD[23:0] = R[23:16] G[15:8] B[7:0]",
    "→ HSYNC VSYNC VDEN VCLK",
    "",
    "代码里只是一个固定 id，",
    "没有任何回调；",
    "s3c-fb 探测时配好 GPIO",
])
# Connector
col_box(4, "S70 7 寸 LCD（接 LCD 座子）", "DPI 并口面板，800×480", [
    "type = DRM_MODE_CONNECTOR_DPI",
    "（= 17，exynos_drm_fimd.c 设）",
    "",
    "永远 connected：",
    "没有 EDID，没有热插拔检测",
    "",
    "模式只有面板表这一个",
    "（S5PV210_LCD=s70，编译时选）",
    "GETCONNECTOR 报 1 个模式",
])

# --------------------------------------------------------------- row 3: ids / code / rpi3
TY = BY + BH + 46
s.text(X0, TY - 12, "③ 实板 drmtest 日志里的 id · 代码在哪 · rpi3 上对应什么", 13.5, weight='700', fill='#333')
rows = [
    ["fb 256、257", "plane 不单独编号：", "crtc 1", "encoder 3", "connector 2，type 17"],
    ["`drm_simple_kms.c", "`exynos_drm_fimd.c", "`drm_simple_kms.c", "`drm_simple_kms.c", "`exynos_drm_fimd.c"],
    ["ADDFB / CREATE_DUMB /", "set_scanout（window 0）", "commit_locked：", "KMS_ENCODER_ID = 3", "connector_type = DPI"],
    ["MAP_DUMB / RMFB", "cursor_set / cursor_move（window 4）", "set_scanout + vblank_wait", "GETRESOURCES 报 1 个", "模式来自 s3c-fb 面板表"],
]
rpi = ["VC4 扫描缓冲（DDR）", "HVS 显示列表里的条目", "HVS 通道 + PixelValve", "HDMI 编码器", "HDMI-A（固件设模式）"]
for i in range(5):
    c = objs[i][0]
    x = cx(i)
    s.rect(x, TY, CW, 150, '#fbfbfb', '#c9ced6', rx=8)
    for k, r in enumerate(rows):
        t = r[i]
        if i == 1 and k == 0:
            t = "plane 不单独编号（legacy 光标 ioctl）"
        mono = t.startswith('`')
        s.text(x + 14, TY + 24 + k * 19, t.strip('`'), 11.5 if k else 12.5,
               weight='700' if k == 0 else None, fill=COL[c] if k == 0 else '#333', mono=mono)
    s.add(f'<line x1="{x + 10}" y1="{TY + 104}" x2="{x + CW - 10}" y2="{TY + 104}" stroke="#d0d7de"/>')
    s.text(x + 14, TY + 126, "rpi3：" + rpi[i], 12, weight='600', fill='#666')

# --------------------------------------------------------------- bottom: physical pipeline
PY = TY + 196
s.rect(X0, PY - 30, W - 2 * X0, 132, '#f6f8fa', '#c9ced6', rx=10)
s.text(X0 + 16, PY - 8, "同一条路在硬件上（像素从左往右走；橙色 = FIMD 自己的 DMA 按物理地址读，不经过 MMU）", 13, weight='700',
       fill='#333')
hw = [
    ('b', "DDR slot 0 / 1", ["0x28000000 / 0x28200000", "光标缓冲 0x28377000"]),
    ('o', "window 0 / window 4 DMA", ["ADD0B0..ADD1B0 读 slot", "W4ADD0B0 读光标缓冲"]),
    ('p', "混合器 → 时序发生器", ["α 叠加 · 926×525 · 27.79 MHz", "VSYNC → IRQ 65"]),
    ('g', "RGB 并口 · GPF0..3", ["VD[23:0] HSYNC VSYNC", "VDEN VCLK"]),
    ('r', "S70 LCD", ["800×480，约 59 Hz", "（实测 59.3 Hz）"]),
]
bw = (W - 2 * X0 - 32 - 4 * 40) / 5
for i, (c, t, ls) in enumerate(hw):
    x = X0 + 16 + i * (bw + 40)
    s.rect(x, PY + 4, bw, 74, FILL[c], COL[c], sw=1.6, rx=8)
    s.text(x + bw / 2, PY + 26, t, 13.5, 'middle', '700', COL[c])
    for k, l in enumerate(ls):
        s.text(x + bw / 2, PY + 46 + k * 16, l, 11, 'middle', fill='#333')
    if i < 4:
        s.arrow([(x + bw + 3, PY + 41), (x + bw + 37, PY + 41)], 'o' if i == 0 else c, sw=2.2)

s.h = int(PY + 102 + 26)
out = sys.argv[1] if len(sys.argv) > 1 else "drm-objects.svg"
with open(out, "w", encoding="utf-8") as f:
    f.write(s.svg())
