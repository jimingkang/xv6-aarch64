#!/usr/bin/env python3
"""Generate the IMX219 -> VC4/HVS display architecture diagram.

The right half documents the start.elf light-takeover protocol implemented by
vc4_native.c as of 3f9ac7f: vc4_dlbase chosen by sampling the dlist SRAM,
pointer-only mirroring from page_flip(), full list repair/mirroring only in the
PV2 vblank IRQ, and the three flicker causes that led there.
  python3 doc/svg/gen_imx219_vc4_display.py out.svg
"""

import sys

W, H = 2400, 1510
FONT = ("'PingFang SC','Hiragino Sans GB','Noto Sans CJK SC',"
        "'WenQuanYi Zen Hei','Helvetica Neue',Arial,sans-serif")
MONO = "Menlo,'SF Mono',Consolas,'DejaVu Sans Mono',monospace"

BG = "#f7f9fc"
INK = "#17212b"
MUTED = "#52606d"
GRID = "#b8c2cc"
BLUE = "#1f5fae"
BLUE_BG = "#eaf2fd"
GREEN = "#247a3b"
GREEN_BG = "#e8f5eb"
ORANGE = "#b85b00"
ORANGE_BG = "#fff2e2"
PURPLE = "#6d3aa6"
PURPLE_BG = "#f2eafa"
RED = "#bd2c2c"
RED_BG = "#fdeaea"
TEAL = "#007c78"
TEAL_BG = "#e2f5f3"

out = []


def esc(s):
    return (str(s).replace("&", "&amp;").replace("<", "&lt;")
            .replace(">", "&gt;"))


def text(x, y, s, size=13, fill=INK, anchor="start", bold=False,
         mono=False):
    fam = MONO if mono else FONT
    weight = "600" if bold else "400"
    out.append(f'<text x="{x}" y="{y}" font-size="{size}" fill="{fill}" '
               f'text-anchor="{anchor}" font-weight="{weight}" '
               f'font-family="{fam}">{esc(s)}</text>')


def rect(x, y, w, h, stroke=GRID, fill="#fff", sw=1.4, rx=8,
         dash=None):
    d = f' stroke-dasharray="{dash}"' if dash else ""
    out.append(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" '
               f'rx="{rx}" fill="{fill}" stroke="{stroke}" '
               f'stroke-width="{sw}"{d}/>')


def line(points, color=MUTED, sw=1.8, dash=None, arrow=True,
         start_arrow=False):
    p = " ".join(f"{x},{y}" for x, y in points)
    d = f' stroke-dasharray="{dash}"' if dash else ""
    end = ' marker-end="url(#arrow)"' if arrow else ""
    start = ' marker-start="url(#arrow)"' if start_arrow else ""
    out.append(f'<polyline points="{p}" fill="none" stroke="{color}" '
               f'stroke-width="{sw}"{d}{start}{end}/>')


def box(x, y, w, h, title, lines, color=BLUE, fill=BLUE_BG,
        title_size=15, line_size=12, left=False, mono_lines=()):
    rect(x, y, w, h, color, fill, 1.7, 9)
    tx = x + 14 if left else x + w / 2
    anchor = "start" if left else "middle"
    text(tx, y + 23, title, title_size, color, anchor, True)
    for i, item in enumerate(lines):
        text(tx, y + 45 + i * 18, item, line_size, INK, anchor,
             mono=i in mono_lines)


def badge(x, y, label, color):
    out.append(f'<circle cx="{x}" cy="{y}" r="13" fill="{color}"/>')
    text(x, y + 4.5, label, 12, "#fff", "middle", True)


def phase(x, y, n, title, detail, color):
    badge(x + 15, y + 18, n, color)
    text(x + 38, y + 16, title, 13.5, color, bold=True)
    text(x + 38, y + 35, detail, 11.5, MUTED)


out.append(f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" '
           f'height="{H}" viewBox="0 0 {W} {H}">')
out.append('<defs><marker id="arrow" viewBox="0 0 10 10" refX="9" '
           'refY="5" markerWidth="7" markerHeight="7" '
           'orient="auto-start-reverse"><path d="M0,0 L10,5 L0,10 z" '
           'fill="context-stroke"/></marker></defs>')
out.append(f'<rect width="{W}" height="{H}" fill="{BG}"/>')

# Header
text(W / 2, 38,
     "IMX219 摄像头到 VC4 显示：vc4_dlbase、HVS dlist、start.elf 轻接管与闪烁修复",
     24, INK, "middle", True)
text(W / 2, 64,
     "对应 rpi3-VideoCore 3f9ac7f：采样 display-list SRAM 选 vc4_dlbase（待上板验证）；翻页只改像素指针；完整镜像与修复只在 PV2 vblank",
     13, MUTED, "middle")

# Top overview pipeline
rect(24, 82, W - 48, 154, "#9aa8b5", "#ffffff", 1.5, 11)
text(42, 108, "一、端到端数据流", 17, INK, bold=True)

nodes = [
    (50, 126, 250, 78, "IMX219", ["RAW10 Bayer · 2-lane CSI-2", "640×480 采集"], PURPLE, PURPLE_BG),
    (350, 126, 250, 78, "Unicam CSI1", ["D-PHY RX · FIFO · AXI", "写 CAMDMA 双槽"], RED, RED_BG),
    (650, 126, 250, 78, "camview / camproc", ["mmap 零拷贝读 RAW10", "CPU 去马赛克 → XRGB8888"], TEAL, TEAL_BG),
    (950, 126, 250, 78, "win32k", ["合成到后缓冲", "page_flip → 换前缓冲"], BLUE, BLUE_BG),
    (1250, 126, 250, 78, "buddy 扫描缓冲", ["buf0 / buf1 · 1280×720", "PA → 0xC… bus alias"], GREEN, GREEN_BG),
    (1550, 126, 250, 78, "HVS channel 1", ["DISPLIST1 → list@vc4_dlbase", "或固件 list 0x664/0x994"], PURPLE, PURPLE_BG),
    (1850, 126, 220, 78, "PV2", ["视频时序 · VFP IRQ 42", "帧边界/vblank"], BLUE, BLUE_BG),
    (2120, 126, 230, 78, "HDMI / 电视", ["start.elf 维持时钟/PHY", "720p60 输出"], ORANGE, ORANGE_BG),
]
for x, y, w, h, title, lines_, c, f in nodes:
    box(x, y, w, h, title, lines_, c, f, 14, 11.5)
for i in range(len(nodes) - 1):
    x1 = nodes[i][0] + nodes[i][2]
    x2 = nodes[i + 1][0]
    line([(x1 + 4, 165), (x2 - 4, 165)], MUTED, 1.8)

# Section 2 left: dlbase and dlist anatomy
rect(24, 254, 1088, 694, PURPLE, "#fbf9fe", 1.8, 11)
text(42, 282, "二、vc4_dlbase 与 HVS display-list SRAM", 17, PURPLE, bold=True)
text(42, 303,
     "dlist 不是像素缓冲；它是 HVS 的“平面描述程序”。DISPLIST1 保存字索引，HVS 再从该字开始解释。",
     12, MUTED)

# Dynamic allocator panel
box(42, 320, 430, 154, "pick_dlist_base()：动态找安全的 31 字窗口", [
    "1. 标记正在变化的 dlist 字",
    "2. 标记 DISPLIST0/1/2 当前引用区",
    "3. 避开 start.elf 仍会改写的低地址区域",
    "4. 取最高的空闲 16 对齐窗口（两侧留 16 字）",
    "vc4dlbase=0xNNN 手动指定；32/48 已证实不安全",
], BLUE, BLUE_BG, 14, 11.5, True)

rect(500, 320, 592, 154, PURPLE, "#ffffff", 1.5, 8)
text(516, 343, "HVS dlist SRAM：4096 × 32-bit word", 14, PURPLE, bold=True)
# Address map of the 4096-word SRAM, to scale.
def mx(w):
    return 516 + w * (1076 - 516) / 4096
rect(516, 372, 560, 30, "#c5ced7", "#eef2f6", 1, 4)
rect(mx(0), 372, mx(32) - mx(0) + 2, 30, MUTED, "#dde3e9", 1, 2)
for w0, lab in ((0x664, "0x664"), (0x994, "0x994")):
    rect(mx(w0), 372, 10, 30, ORANGE, ORANGE_BG, 1.4, 2)
    text(mx(w0) + 5, 366, "固件 list " + lab, 10.5, ORANGE, "middle", True)
rect(mx(32), 372, 9, 30, RED, RED_BG, 1.6, 2)
text(mx(32) + 2, 420, "✗ 旧 list 32/48", 10.5, RED, "start", True)
text(mx(32) + 2, 434, "固件后台改写→竖纹", 10.5, RED)
rect(mx(0xFC0), 372, 9, 30, GREEN, "#bfe3c7", 1.6, 2)
text(mx(0xFC0) + 8, 420, "新 list ≈0xFC0 ✓", 10.5, GREEN, "end", True)
text(mx(0xFC0) + 8, 434, "3f9ac7f 采样自动选（待验证）", 10.5, GREEN, "end")
for w0, lab in ((0, "0"), (2048, "2048")):
    text(mx(w0), 414, lab, 9.5, MUTED, "middle", mono=True)
text(516, 455,
     "list0 = vc4_dlbase；list1 = vc4_dlbase + 16；总跨度 31 字（地址按比例画）",
     11.5, MUTED)

# Dlist anatomy
rect(42, 494, 1050, 314, PURPLE, "#ffffff", 1.5, 8)
text(58, 518, "一张 15 字 dlist 的结构（list0/list1 同构）", 14, PURPLE, bold=True)

rows = [
    ("+0", "primary control", "有效、长度、RGBA8888、缩放模式", GREEN_BG, GREEN),
    ("+1", "primary position/alpha", "屏幕位置、全局 α", GREEN_BG, GREEN),
    ("+2", "primary size", "height / width", GREEN_BG, GREEN),
    ("+3", "context", "HVS 运行时上下文；不可在扫描中乱写", "#f1f3f5", MUTED),
    ("+4", "PIXEL POINTER", "0xC0000000 | front-buffer PA；翻页真正要改的字", "#d8efdc", GREEN),
    ("+5", "context", "HVS 运行时上下文", "#f1f3f5", MUTED),
    ("+6", "pitch", "width × 4 bytes", GREEN_BG, GREEN),
    ("+7..+13", "cursor plane", "第二个 7 字平面；关闭时 +7 就是 END", PURPLE_BG, PURPLE),
    ("+14", "END", "0x80000000", RED_BG, RED),
]
for i, (idx, name, desc, fill, c) in enumerate(rows):
    y = 534 + i * 28
    rect(58, y, 80, 22, c, fill, 1, 3)
    text(98, y + 15, idx, 11, c, "middle", True, True)
    text(154, y + 15, name, 11.5, c, bold=True, mono=True)
    text(382, y + 15, desc, 11.5, INK)

rect(688, 534, 386, 246, BLUE, BLUE_BG, 1.4, 7)
text(881, 557, "寄存器与内存的关系", 14, BLUE, "middle", True)
text(706, 584, "DISPLIST1 = vc4_dlbase / vc4_dlbase+16", 12, INK, mono=True)
text(706, 607, "  ↓ HVS 在帧开始锁存 list 起点", 11.5, MUTED)
text(706, 630, "DISPLACT1 = 当前正在解释的 word", 12, INK, mono=True)
text(706, 653, "  ↓ 因此它通常不是 list 起点", 11.5, MUTED)
text(706, 676, "dlist[base+4] = 0xC… 像素总线地址", 12, INK, mono=True)
text(706, 699, "  ↓ HVS DMA 从 DDR 读取 XRGB 像素", 11.5, MUTED)
text(706, 722, "DISPBASE1 = HVS channel 1 FIFO 区间", 12, INK, mono=True)
text(706, 745, "  ↓ FIFO1 → PV2；不是 dlist 基地址", 11.5, MUTED)

rect(42, 826, 1050, 102, RED, RED_BG, 1.4, 8)
text(58, 850, "为什么不能再把 vc4_dlbase 固定为 32？", 14, RED, bold=True)
text(58, 873,
     "真机：32..62 上电时是随机值（固件没用），接管后却每 5 s 被改写 5–24 次（own lists repaired），无任何显示 mailbox；",
     11.8, INK)
text(58, 894,
     "HVS 在下一个 vblank 修复前读到被改坏的 list → 竖纹。3f9ac7f：接管前采样 60 帧选空闲高地址，vblank 仍用 shadow[] 检查并逐字打印差异。",
     11.8, INK)
text(58, 915,
     "因此 vc4_dlbase 是“我们的两张 list 放在哪里”，不是 HVS 寄存器，也不是 framebuffer 地址。",
     11.8, RED, bold=True)

# Section 3 right: light takeover protocol
rect(1130, 254, 1246, 694, ORANGE, "#fffdfa", 1.8, 11)
text(1148, 282, "三、官方 start.elf 下的轻接管：固件仍活着，ARM 只接管“画什么”", 17, ORANGE, bold=True)
text(1148, 303,
     "不发送 NOTIFY_DISPLAY_DONE；保留固件设置的 PLLH/HSM 像素时钟、HVS channel 1、PV2、HDMI/PHY。",
     12, MUTED)

# Actors
box(1148, 322, 300, 112, "start.elf（VPU）", [
    "继续维持完整显示输出链",
    "约每秒 10 次切 DISPLIST1（≈49 次/5 s）",
    "还会在后台写 dlist 其他字（32..62）",
], ORANGE, ORANGE_BG, 14, 11.5)
box(1510, 322, 330, 112, "xv6 vc4_native.c", [
    "want_list = 自有 list0/list1",
    "sticky_vblank() 每帧仲裁",
    "不重配时钟、PV2、HDMI",
], BLUE, BLUE_BG, 14, 11.5)
box(1902, 322, 444, 112, "HVS channel 1", [
    "DISPLIST1 可被两边写",
    "锁存 list → 读平面 → 取 DDR 像素",
    "输出 FIFO1 → PV2 → HDMI",
], PURPLE, PURPLE_BG, 14, 11.5)
line([(1448, 379), (1510, 379)], ORANGE, 1.8, "6 4", True, True)
line([(1840, 379), (1902, 379)], BLUE, 1.8, None, True, True)

# Boot and flip phases
rect(1148, 452, 1198, 276, "#b7c2cc", "#ffffff", 1.4, 8)
text(1164, 476, "轻接管初始化", 14.5, INK, bold=True)
phase(1164, 488, "1", "读取固件现状", "保存 DISPLIST1/HVS/PV2；从 PV2 取当前 720p 模式", BLUE)
phase(1164, 534, "2", "采样选择 vc4_dlbase", "pick_dlist_base()：读 4096 字 × 60 帧，避开变化字和 DISPLIST0/1/2 引用区", BLUE)
phase(1164, 580, "3", "建立两张自有 list", "主平面指向 buddy buf0/buf1；可追加硬件光标平面", GREEN)
phase(1164, 626, "4", "只切 list", "DISPLIST1 = list0；打开 PV2 VFP-start IRQ 42", PURPLE)

text(1740, 476, "一次 page flip(slot)", 14.5, INK, bold=True)
phase(1740, 488, "A", "设置目标", "want_list = list0 或 list1；记录下个 vblank 序号", BLUE)
phase(1740, 534, "B", "只镜像两个指针字", "mirror_ptrs()：固件 list 的 +4 → 新前缓冲", GREEN)
phase(1740, 580, "C", "请求切换", "写 DISPLIST1 = want_list；dsb sy", PURPLE)
phase(1740, 626, "D", "睡眠等待", "PV2 VFP IRQ 唤醒；确认 list 已在新帧生效", BLUE)

# Vblank safe window
rect(1148, 746, 1198, 180, GREEN, GREEN_BG, 1.8, 8)
text(1164, 771, "PV2 VFP-start / vblank IRQ：唯一允许完整改写 list 的安全窗口", 14.5, GREEN, bold=True)
phase(1164, 784, "①", "夺回 DISPLIST1", "若 start.elf 指向固件 list，就改回 want_list，并记 stolen++", GREEN)
phase(1164, 830, "②", "修复自有 list", "repair_own_lists() 对照 shadow[]；损坏则重写 primary/cursor/END", GREEN)
phase(1164, 876, "③", "完整镜像固件 list", "mirror_lists()：正文先写、context 必要时重置、control 最后写", GREEN)
text(1888, 810, "这一步完成后，无论下一帧 start.elf", 12, MUTED)
text(1888, 831, "把 DISPLIST1 指到自有 list 还是固件 list，", 12, MUTED)
text(1888, 852, "所有可选 list 都指向同一个“当前前缓冲”。", 12, GREEN, bold=True)
text(1888, 883, "页面翻转返回后，win32k 才开始重画旧前缓冲；", 12, MUTED)
text(1888, 904, "所以 HVS 永远不会扫描正在绘制的后缓冲。", 12, GREEN, bold=True)

# Section 4 flicker timeline
rect(24, 968, W - 48, 454, RED, "#ffffff", 1.8, 11)
text(42, 996, "四、闪烁的三个成因与对应修复（按出现顺序）", 17, RED, bold=True)
text(42, 1018,
     "每一帧开始时 HVS 可能从四张 list 之一进入（自有 32/48 或 vc4_dlbase 处两张 + 固件 0x664/0x994）；四个入口都必须完整、且指向同一前缓冲。",
     12, MUTED)

cases = [
    (42, "① 固件切回自己的 list", RED, RED_BG,
     ["start.elf 每秒约 10 次把 DISPLIST1 切到 0x664/0x994", "这两张 list 仍指 fb0（640×480 固件画面）",
      "现象：静态桌面也整帧闪回固件画面", "修复 6b8994b：vblank 把我们的 list 镜像进固件 list"],
     "✓ 6b8994b 板测不闪"),
    (630, "② 镜像时机：滞后或撕裂", ORANGE, ORANGE_BG,
     ["只在 vblank 镜像：翻页后固件 list 仍指旧前缓冲", "（= 正在重画的后缓冲）→ camview 闪",
      "99cd7e0 翻页时整表重写 → 扫描中撕裂，桌面也闪", "修复 9ac5ddc：翻页只改 +4 指针字，整表只在 vblank"],
     "✓ 9ac5ddc 整帧闪消失"),
    (1218, "③ 固件后台改写我们的 list", PURPLE, PURPLE_BG,
     ["vc4_dlbase=32：list 在 32..62，固件也在用", "own lists repaired 每 5 s 5–24 次",
      "现象：静态桌面出现竖纹闪烁（9ac5ddc 板测）", "修复 3f9ac7f：采样选空闲高地址；vc4dlbase=N"],
     "△ 3f9ac7f 待上板验证"),
    (1806, "附：全接管为何不用", MUTED, "#f1f3f5",
     ["vc4native=4 发 NOTIFY_DISPLAY_DONE", "start.elf 关 HVS/PV2/上游时钟",
      "xv6 只重启 HVS/PV2 不足以恢复", "结果：黑屏；默认走轻接管 vc4native=3"],
     "△ 需原生时钟/HDMI 驱动"),
]
for x, title_, c, fill, lines_, verdict in cases:
    rect(x, 1040, 552, 288, c, fill, 1.8, 9)
    text(x + 276, 1065, title_, 14.5, c, "middle", True)
    for i, item in enumerate(lines_):
        badge(x + 28, 1095 + i * 45, str(i + 1), c)
        text(x + 50, 1100 + i * 45, item, 11.8, INK)
    text(x + 276, 1312, verdict, 13.5, c, "middle", True)

# Mini frame timeline
text(42, 1353, "帧 n 绘制后缓冲", 12, BLUE, bold=True)
line([(165, 1349), (420, 1349)], BLUE, 2)
text(450, 1353, "page_flip：pointer-only", 12, GREEN, bold=True)
line([(625, 1349), (830, 1349)], GREEN, 2)
text(860, 1353, "VFP / vblank", 12, PURPLE, bold=True)
line([(970, 1349), (1160, 1349)], PURPLE, 2)
text(1190, 1353, "完整镜像 + 修复", 12, GREEN, bold=True)
line([(1355, 1349), (1570, 1349)], GREEN, 2)
text(1600, 1353, "帧 n+1 锁存任意 list", 12, ORANGE, bold=True)
line([(1790, 1349), (2050, 1349)], ORANGE, 2)
text(2080, 1353, "显示新前缓冲 ✓", 12, GREEN, bold=True)

text(42, 1392,
     "配置：默认/ vc4native=3 = start.elf 轻接管；vc4dlbase=N 强制 list 基址；vc4mirror=0 关闭固件 list 镜像（仅用于对比）；vc4regs=1 转储寄存器。",
     11.8, MUTED)

# Footer
rect(24, 1438, W - 48, 48, "#c5ced7", "#eef2f6", 1, 7)
text(W / 2, 1458,
     "一句话：vc4_dlbase 决定“描述表放哪”（要放在固件不碰的地方）；DISPLIST1 决定“本帧从哪张表开始”；dlist[+4] 决定“HVS 本帧从哪块 DDR 取像素”。",
     12.5, INK, "middle", True)
text(W / 2, 1478,
     "数据帧与显示帧通过 CPU 转换相连；HVS 不识别 IMX219 RAW10，当前仍需 camproc 去马赛克后写入 XRGB8888 扫描缓冲。",
     11.5, MUTED, "middle")

out.append("</svg>\n")

path = sys.argv[1] if len(sys.argv) > 1 else "imx219-vc4-display.svg"
with open(path, "w", encoding="utf-8") as f:
    f.write("\n".join(out))

