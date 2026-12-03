#!/usr/bin/env python3
"""Draw the xv6 ARM -> self-written vpu-boot display-control path."""

import html
import sys

W, H = 1800, 1350
FONT = "'PingFang SC','Hiragino Sans GB','Noto Sans CJK SC','WenQuanYi Zen Hei','Helvetica Neue',Arial,sans-serif"
MONO = "Menlo,Consolas,'DejaVu Sans Mono',monospace"

INK = "#17212b"
MUTED = "#52606d"
BLUE = "#1f5fae"
BLUE_BG = "#f3f7fd"
PURPLE = "#6a3d9a"
PURPLE_BG = "#faf7fd"
ORANGE = "#b85b00"
ORANGE_BG = "#fff6ee"
GREEN = "#2e7d32"
GREEN_BG = "#eef7ee"
RED = "#b42318"
RED_BG = "#fff4f2"
GRAY = "#667085"
GRAY_BG = "#f7f8fa"

out = []


def esc(s):
    return html.escape(str(s))


def text(x, y, s, size=12, color=INK, anchor="start", bold=False, mono=False):
    out.append(
        f'<text x="{x}" y="{y}" font-size="{size}" fill="{color}" '
        f'text-anchor="{anchor}" font-weight="{"600" if bold else "400"}" '
        f'font-family="{MONO if mono else FONT}">{esc(s)}</text>'
    )


def rect(x, y, w, h, fill="#fff", stroke=GRAY, sw=1.3, rx=8, dash=None):
    d = f' stroke-dasharray="{dash}"' if dash else ""
    out.append(
        f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="{rx}" '
        f'fill="{fill}" stroke="{stroke}" stroke-width="{sw}"{d}/>'
    )


def line(x1, y1, x2, y2, color=GRAY, sw=1.6, arrow=True, dash=None):
    d = f' stroke-dasharray="{dash}"' if dash else ""
    marker = ' marker-end="url(#arrow)"' if arrow else ""
    out.append(
        f'<path d="M{x1},{y1} L{x2},{y2}" fill="none" stroke="{color}" '
        f'stroke-width="{sw}"{marker}{d}/>'
    )


def path(d, color=GRAY, sw=1.6, arrow=True, dash=None):
    ds = f' stroke-dasharray="{dash}"' if dash else ""
    marker = ' marker-end="url(#arrow)"' if arrow else ""
    out.append(
        f'<path d="{d}" fill="none" stroke="{color}" stroke-width="{sw}"{marker}{ds}/>'
    )


def box(x, y, w, h, title, lines, color, fill, mono_lines=False):
    rect(x, y, w, h, fill, color, 1.5)
    text(x + w / 2, y + 22, title, 14, color, "middle", True)
    yy = y + 44
    for s in lines:
        text(x + 12, yy, s, 11.5, INK, mono=mono_lines)
        yy += 18


def badge(x, y, n, color=BLUE):
    out.append(f'<circle cx="{x}" cy="{y}" r="12" fill="{color}"/>')
    text(x, y + 4, n, 11, "#fff", "middle", True)


out.append(
    f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" '
    f'viewBox="0 0 {W} {H}" font-family="{FONT}" font-size="13">'
)
out.append(
    '<defs><marker id="arrow" viewBox="0 0 10 10" refX="9" refY="5" '
    'markerWidth="7" markerHeight="7" orient="auto-start-reverse">'
    '<path d="M0,0 L10,5 L0,10 z" fill="context-stroke"/></marker></defs>'
)
out.append(f'<rect width="{W}" height="{H}" fill="#fafbfc"/>')

text(W / 2, 34, "自写 vpu-boot 下的显示控制：ARM 通过 property mailbox 命令 VPU 翻页", 23, INK, "middle", True)
text(W / 2, 58,
     "vpunative=0 · vc4native=3：ARM 只分配/绘制 buddy 双缓冲；VPU 独占 HVS display-list 写入并维持 PV2、HDMI 与像素时钟",
     12.5, MUTED, "middle")

# Column headings.
text(220, 94, "ARM（xv6 / Cortex-A53）", 15, BLUE, "middle", True)
text(680, 94, "ARM↔VPU property mailbox", 15, ORANGE, "middle", True)
text(1090, 94, "VideoCore IV（自写 stage-1）", 15, GREEN, "middle", True)
text(1510, 94, "显示硬件流水线", 15, PURPLE, "middle", True)

# ARM stack.
box(30, 110, 380, 82, "win32k / camview", [
    "camera 帧 → 窗口后备 surface → Z 序合成",
    "drm_client_flip(back)：请求把后缓冲变为前缓冲",
], BLUE, BLUE_BG)
box(30, 210, 380, 116, "vc4_firmware_kms.c", [
    "检测 mbox_is_vpu_boot() = 1",
    "vpunative≠1 → 不进入 vc4_native.c",
    "bcm2708_fb_vpu_buddy() 建立 ARM buddy scanout",
    "运行时 PAGE_FLIP → bcm2708_fb_page_flip(slot)",
], BLUE, BLUE_BG)
box(30, 344, 380, 156, "bcm2708_fb.c（稳定后端）", [
    "首次：WAIT_VSYNC + XV6_SET_SCANOUT(0x48020)",
    "翻页：WAIT_VSYNC → SET_SCANOUT → WAIT_VSYNC",
    "总线地址 = 0xC0000000 | frame_pa",
    "第二次等待确保 HVS 已锁存新指针，旧前缓冲才可重画",
    "vpuflip=1 只等一次：运动画面可能出现粗横条/撕裂",
], BLUE, BLUE_BG)

line(220, 192, 220, 210, BLUE)
line(220, 326, 220, 344, BLUE)

# Mailbox transport.
box(470, 110, 420, 138, "共享 property message（16 B 对齐）", [
    "word 0: 总长度     word 1: request / response",
    "tag: 0x0004800e  WAIT_FOR_VSYNC",
    "tag: 0x00048020  XV6_SET_SCANOUT(bus address)",
    "一个 property list 中按顺序执行：wait → set → wait",
], ORANGE, ORANGE_BG)
box(470, 268, 420, 132, "Mailbox 外设（property channel 8）", [
    "ARM：cache clean + dsb sy → MBOX_WRITE",
    "写入：message_bus_address | channel 8",
    "VPU：轮询 MBOX0_READ，处理后写 MBOX0_WRITE",
    "ARM：等待同一个 word 返回，再 invalidate message cache",
], ORANGE, ORANGE_BG)

path("M410,392 C440,392 440,179 470,179", ORANGE, 1.8)
line(680, 248, 680, 268, ORANGE)

# VPU control path.
box(950, 110, 390, 118, "mbox_vpu.py → stage-1 机器码", [
    "常驻轮询 property mailbox，不是 start.elf",
    "按 tag 分派 fb_wait_vsync() / fb_scanout_set()",
    "设置 response bit 和返回长度，再敲回 mailbox",
], GREEN, GREEN_BG)
box(950, 246, 390, 110, "fb_wait_vsync()：0x4800e", [
    "清 PV2.INTSTAT.VFP_START",
    "轮询到下一次 vertical front porch（最多 50 ms）",
    "只负责同步，不改 display list",
], GREEN, GREEN_BG)
box(950, 374, 390, 110, "fb_scanout_set()：0x48020", [
    "读取 ARM 传来的 0xC… buddy frame 总线地址",
    "VPU store → HVS display-list word 4",
    "返回实际使用的指针；ARM 从不写 dlist SRAM",
], GREEN, GREEN_BG)

path("M890,179 C920,179 920,169 950,169", GREEN, 1.8)
line(1145, 228, 1145, 246, GREEN)
line(1145, 356, 1145, 374, GREEN)

# Hardware blocks.
box(1400, 110, 370, 172, "HVS channel 1", [
    "DISPLIST1 = 0（固定，不在两张 list 间切换）",
    "dlist@word 0：8 字、XRGB8888、1:1、不缩放",
    "word 4：当前 buddy frame 的 0xC… 总线指针",
    "word 6：pitch = 5120 B     word 7：END",
    "每帧开始锁存 list，再从 DDR 取像素 → FIFO 1",
], PURPLE, PURPLE_BG)
box(1400, 302, 370, 100, "Pixel Valve 2", [
    "1280×720@60 时序；VFP_START 是翻页同步点",
    "消费 HVS FIFO 1，产生 HSYNC / VSYNC / DE",
], PURPLE, PURPLE_BG)
box(1400, 422, 370, 100, "HDMI + PLLH/HSM", [
    "vpu-boot 初始化 PHY、像素时钟和 HDMI infoframe",
    "TMDS → 电视；运行中 ARM 不改这些寄存器",
], PURPLE, PURPLE_BG)

path("M1340,429 C1370,429 1370,196 1400,196", PURPLE, 1.8)
line(1585, 282, 1585, 302, PURPLE)
line(1585, 402, 1585, 422, PURPLE)

# DDR / ownership map.
rect(30, 540, 1740, 250, "#ffffff", GRAY, 1.4)
text(52, 566, "DDR / SDRAM：像素在哪里，谁能改", 15, INK, bold=True)

rect(52, 584, 500, 178, GREEN_BG, GREEN, 1.4)
text(302, 608, "ARM buddy scanout（8 MiB，cacheable）", 14, GREEN, "middle", True)
rect(70, 624, 464, 48, "#fff", GREEN, 1.2)
text(84, 644, "buf 0", 12.5, INK, bold=True)
text(152, 644, "PA 0x06000000", 12, INK, mono=True)
text(302, 644, "→ bus 0xC6000000", 12, INK, mono=True)
rect(70, 686, 464, 48, "#fff", GREEN, 1.2)
text(84, 706, "buf 1", 12.5, INK, bold=True)
text(152, 706, "PA 0x06384000", 12, INK, mono=True)
text(302, 706, "→ bus 0xC6384000", 12, INK, mono=True)
text(302, 752, "ARM 绘制；cache clean / DMA copy 后 VPU/HVS 才能可靠读取", 11.5, MUTED, "middle")

rect(582, 584, 500, 178, ORANGE_BG, ORANGE, 1.4)
text(832, 608, "Mailbox message + doorbell", 14, ORANGE, "middle", True)
text(602, 636, "共享消息内容在 ARM DDR；ARM 与 VPU 都能访问", 12, INK)
text(602, 660, "请求方向：ARM → mailbox → VPU handler", 12, INK)
text(602, 684, "返回方向：VPU response bit → mailbox → 唤醒 ARM", 12, INK)
text(602, 708, "传的是控制信息/总线指针，不复制整帧像素", 12, INK)
text(602, 732, "mutex 串行化；调用发生在进程上下文，可以 sleep", 12, INK)

rect(1112, 584, 638, 178, PURPLE_BG, PURPLE, 1.4)
text(1431, 608, "VPU 所有的显示状态", 14, PURPLE, "middle", True)
text(1132, 636, "dlist SRAM：只有 VPU 写 word 4；ARM 直写会触发当前已知的真机硬死", 12, INK)
text(1132, 660, "HVS/PV2/HDMI/PLLH：由 display_vpu.py 在启动阶段一次性配置", 12, INK)
text(1132, 684, "DISPLIST1 固定为 0：没有 start.elf 的 0x664 / 0x994 竞争与镜像", 12, INK)
text(1132, 708, "VPU 初始 framebuffer 0x3C000000 只用于开机；buddy 接入后不再上屏", 12, INK)
text(1132, 732, "像素始终由 HVS DMA 从当前 0xC… buddy 地址读取", 12, INK)

# Detailed timeline.
text(30, 830, "一次运行时 page flip 的完整时序", 16, INK, bold=True)
timeline_y = 864
steps = [
    ("1", "ARM 合成", "win32k 把下一帧画入 back buffer", "完成 cache clean / DMA copy", BLUE),
    ("2", "第一次同步", "ARM 发 0x4800e", "VPU 等 PV2.VFP_START 后回复", ORANGE),
    ("3", "切换指针", "ARM 发 0x48020(bus)", "VPU 只写 dlist word 4", GREEN),
    ("4", "HVS 锁存", "下一帧开始时读取新 word 4", "从新的 buddy frame 取像素", PURPLE),
    ("5", "第二次同步", "VPU 再等一个 VFP_START", "ARM 此后才重用旧 front", ORANGE),
]
sx = [54, 394, 734, 1074, 1414]
for i, (n, ttl, first, second, color) in enumerate(steps):
    x = sx[i]
    rect(x, timeline_y, 300, 112, "#fff", color, 1.4)
    badge(x + 22, timeline_y + 24, n, color)
    text(x + 44, timeline_y + 29, ttl, 13.5, color, bold=True)
    text(x + 14, timeline_y + 58, first, 11.5, INK)
    text(x + 14, timeline_y + 79, second, 11.5, INK)
    if i < len(steps) - 1:
        line(x + 300, timeline_y + 56, sx[i + 1] - 10, timeline_y + 56, GRAY, 1.5)

# Comparison and configuration.
rect(30, 1010, 1120, 290, "#fff", GRAY, 1.4)
text(50, 1038, "和官方 start.elf 轻接管的关键区别", 15, INK, bold=True)

cols = [50, 322, 704]
widths = [272, 382, 426]
headers = ["项目", "官方 start.elf + vc4native=3", "自写 vpu-boot + vpunative=0"]
for x, w, h in zip(cols, widths, headers):
    rect(x, 1052, w, 38, GRAY_BG, GRAY, 1.0, 0)
    text(x + 10, 1077, h, 12, INK, bold=True)
rows = [
    ("谁写 HVS dlist", "ARM 写自有 list，并镜像固件 list", "只有 VPU 写固定 list@0 的 word 4"),
    ("DISPLIST1", "ARM 与 start.elf 会竞争，需要 vblank 修复", "固定为 0，没有竞争"),
    ("翻页接口", "ARM 直接改 DISPLIST1", "ARM mailbox 0x48020 → VPU 改指针"),
    ("输出链所有权", "start.elf 维持时钟/PV2/HDMI", "display_vpu.py 维持时钟/PV2/HDMI"),
    ("稳定性策略", "不发 NOTIFY_DISPLAY_DONE", "ARM 禁止直写 dlist SRAM"),
]
yy = 1090
for label, official, own in rows:
    yy2 = yy + 40
    for x, w in zip(cols, widths):
        rect(x, yy, w, 40, "#fff", "#d0d5dd", 0.8, 0)
    text(cols[0] + 10, yy + 25, label, 11.5, INK, bold=True)
    text(cols[1] + 10, yy + 25, official, 11.2, INK)
    text(cols[2] + 10, yy + 25, own, 11.2, INK)
    yy = yy2

rect(1180, 1010, 590, 290, BLUE_BG, BLUE, 1.5)
text(1475, 1038, "当前推荐启动参数与日志判据", 15, BLUE, "middle", True)
text(1202, 1070, "cmdline", 12, MUTED, bold=True)
text(1274, 1070, "vpunative=0 vc4native=3", 12.5, INK, mono=True)
text(1202, 1102, "含义", 12, MUTED, bold=True)
text(1274, 1102, "VPU 托管 KMS，不是 start.elf 轻接管", 12.5, INK)
text(1202, 1138, "应看到", 12, MUTED, bold=True)
text(1274, 1138, "fb0: vpu-boot scans ARM buddy frames ...", 11.5, INK, mono=True)
text(1274, 1162, "vc4-drm: card0 vpu-boot KMS on ARM buddy frames ...", 11.5, INK, mono=True)
text(1202, 1198, "不应看到", 12, MUTED, bold=True)
text(1274, 1198, "vc4-native: vpunative=1, ARM writes the HVS list ...", 11.5, RED, mono=True)
text(1202, 1234, "一句话", 12, MUTED, bold=True)
text(1274, 1234, "ARM 决定“画哪帧”，VPU 执行“何时切换、写哪条 dlist”。", 12.5, BLUE, bold=True)
text(1274, 1262, "HVS/PV2/HDMI 始终由 VPU 保持运行。", 12.5, BLUE, bold=True)

text(W / 2, H - 22,
     "代码链：win32k → drm_client_flip → bcm2708_fb_page_flip → mbox_property_list → vpu-boot/mbox_vpu.py → HVS dlist[4] → PV2 → HDMI",
     11.5, MUTED, "middle")

out.append("</svg>")

dest = sys.argv[1] if len(sys.argv) > 1 else "vpu-boot-arm-vpu-display.svg"
with open(dest, "w", encoding="utf-8") as f:
    f.write("\n".join(out))
