#!/usr/bin/env python3
# Redraws the "display output" part of new_vpu_imx219_camera-arch-imx219-display.svg
# for the official start.elf at 1280x720: buddy frames, HVS display-list RAM,
# DISPLIST1, PV2/HDMI/clock, and why the light takeover works while the full
# takeover (NOTIFY_DISPLAY_DONE) goes black.  Register values are from the
# board logs of 2026-12-02.
#   python3 doc/svg/gen_hvs_takeover.py out.svg
import sys

W, H = 1700, 1300
FONT = ("'PingFang SC','Hiragino Sans GB','Noto Sans CJK SC',"
        "'WenQuanYi Zen Hei','Helvetica Neue',Arial,sans-serif")
MONO = "Menlo,Consolas,'DejaVu Sans Mono',monospace"
out = []


def esc(s):
    return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def text(x, y, s, size=13, fill="#222", anchor="start", bold=False,
         mono=False):
    fam = f' font-family="{MONO}"' if mono else ""
    w = ' font-weight="bold"' if bold else ""
    out.append(f'<text x="{x}" y="{y}" font-size="{size}" fill="{fill}" '
               f'text-anchor="{anchor}"{w}{fam}>{esc(s)}</text>')


def rect(x, y, w, h, stroke="#888", fill="#fff", sw=1.5, rx=8, dash=None):
    d = f' stroke-dasharray="{dash}"' if dash else ""
    out.append(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="{rx}" '
               f'fill="{fill}" stroke="{stroke}" stroke-width="{sw}"{d}/>')


def arrow(pts, color="#555", sw=1.8, dash=None, label=None, lx=None, ly=None,
          lcolor=None, lanchor="middle", both=False):
    d = f' stroke-dasharray="{dash}"' if dash else ""
    p = " ".join(f"{x},{y}" for x, y in pts)
    ms = ' marker-start="url(#ar)"' if both else ""
    out.append(f'<polyline points="{p}" fill="none" stroke="{color}" '
               f'stroke-width="{sw}"{d} marker-end="url(#ar)"{ms}/>')
    if label:
        text(lx, ly, label, 11.5, lcolor or color, lanchor)


def box(x, y, w, h, title, lines, color, fill, tsize=14.5, lsize=12,
        mono_from=None):
    rect(x, y, w, h, color, fill)
    text(x + w / 2, y + 22, title, tsize, color, "middle", True)
    for i, l in enumerate(lines):
        text(x + w / 2, y + 42 + i * 18, l, lsize, "#333", "middle")


# ---------------------------------------------------------------- header
out.append(f'<rect width="{W}" height="{H}" fill="#fafbfc"/>')
text(W / 2, 36, "显示输出（官方 bootcode.bin + start.elf，1280×720）：buddy 帧、HVS display list、DISPLIST1",
     22, "#111", "middle", True)
text(W / 2, 60, "替换原图右侧“显示输出”：原图写的 640×480 / buddy 4 MiB / 自写 bootcode 的 DVI 只适用于 vpu-boot；"
     "官方固件下 PV2 跑 1280×720，两帧共 8 MiB。寄存器值取自 2026-12-02 板上日志",
     12.5, "#555", "middle")

# ---------------------------------------------------------------- col A: ARM
GREEN, BLUE, ORANGE, RED, PURPLE, GREY = ("#2e7d32", "#1f5fae", "#c25a00",
                                          "#c62828", "#6a3d9a", "#777")
text(210, 98, "ARM（xv6 内核）", 15, BLUE, "middle", True)
box(30, 108, 360, 74, "win32k（card0 内核客户端）",
    ["窗口按 Z 序合成到后缓冲 · camview 画面也在里面",
     "drm_client_flip()：vblank 翻页"], BLUE, "#f3f7fd")
rect(30, 196, 360, 172, BLUE, "#f3f7fd")
text(210, 218, "vc4_native.c（轻接管）", 14.5, BLUE, "middle", True)
for i, l in enumerate([
        "翻页 page_flip(slot)：",
        "  ① mirror_lists(新前缓冲的 list) → 写进 0x664/0x994",
        "  ② 写 DISPLIST1 = 32 或 48",
        "  ③ 睡到下一个 VFP 中断（IRQ 42）",
        "vblank 中断 sticky_vblank()：",
        "  DISPLIST1 ≠ 我们的 → 改回；再镜像一次（光标）",
        "光标移动：只改 list 里光标平面的位置字"]):
    text(42, 240 + i * 18, l, 12, "#333")

rect(30, 384, 360, 300, GREY, "#ffffff")
text(210, 406, "DDR（SDRAM）", 14.5, "#444", "middle", True)
rect(44, 418, 332, 158, GREEN, "#eef7ee")
text(210, 438, "buddy 8 MiB（order 11，物理连续）", 13, GREEN, "middle", True)
rect(56, 448, 308, 52, GREEN, "#ffffff")
text(66, 468, "buf 0  PA 0x06000000", 12.5, "#222", mono=True)
text(66, 488, "总线 0xC6000000 · 1280×720 XRGB8888", 11.5, "#555")
rect(56, 508, 308, 52, GREEN, "#ffffff")
text(66, 528, "buf 1  PA 0x06384000", 12.5, "#222", mono=True)
text(66, 548, "总线 0xC6384000（+1280×720×4）", 11.5, "#555")
text(210, 571, "另：64×64 ARGB 光标图（buddy，另一块）", 11, "#555", "middle")
rect(44, 588, 332, 84, ORANGE, "#fff6ee", dash="5 3")
text(210, 608, "VC 内存（gpu_mem）：固件 fb0", 13, ORANGE, "middle", True)
text(210, 627, "640×480 ×2，mailbox 0x00040001 分配", 11.5, "#555", "middle")
text(210, 645, "原本由固件 list 缩放到 720p 显示；", 11.5, "#555", "middle")
text(210, 663, "接管后只剩 /dev/fb0 老程序在画，不上屏", 11.5, "#555", "middle")

# ---------------------------------------------------------------- col B: HVS
text(735, 98, "HVS（0x7E400000）", 15, PURPLE, "middle", True)
rect(440, 108, 590, 576, PURPLE, "#faf7fd")
# DISPLIST1 register
rect(600, 120, 270, 56, PURPLE, "#efe6f8", sw=2)
text(735, 142, "DISPLIST1（+0x24）", 14, PURPLE, "middle", True)
text(735, 162, "= 通道 1 这一帧从第几个字开始读 list", 11.5, "#333", "middle")
# dlist RAM
rect(452, 190, 566, 404, PURPLE, "#ffffff")
text(735, 210, "display list SRAM（0x7E402000，4096 个 32 位字）", 13.5, PURPLE,
     "middle", True)
# our list @32 in detail
rect(464, 220, 300, 196, GREEN, "#eef7ee")
text(614, 238, "我们的 list @32（→ buf 0）", 13, GREEN, "middle", True)
rows = [("32", "47007817", "控制：有效·7 字·RGBA8888·1:1"),
        ("33", "ff000000", "位置 x=0 y=0 · α=255"),
        ("34", "42d00500", "高 720 · 宽 1280"),
        ("35", "c0c0c0c0", "上下文（HVS 用）"),
        ("36", "c6000000", "像素指针 → buf 0"),
        ("37", "c0c0c0c0", "指针上下文"),
        ("38", "00001400", "行跨度 5120 B"),
        ("39", "80000000", "END（开光标则是光标平面）")]
for i, (n, v, m) in enumerate(rows):
    y = 256 + i * 19
    hl = n == "36"
    if hl:
        rect(470, y - 13, 288, 17, GREEN, "#d4ecd4", sw=1, rx=3)
    text(476, y, n, 11.5, "#555", mono=True)
    text(500, y, v, 11.5, "#000", mono=True, bold=hl)
    text(572, y, m, 11, "#333")
rect(464, 426, 300, 46, GREEN, "#eef7ee")
text(614, 444, "我们的 list @48（→ buf 1）", 13, GREEN, "middle", True)
text(614, 462, "同上，只有指针字 52 = c6384000", 11.5, "#333", "middle")
# firmware lists
rect(780, 220, 226, 120, ORANGE, "#fff6ee")
text(893, 238, "固件 list @0x664", 13, ORANGE, "middle", True)
for i, l in enumerate(["原内容：缩放平面 → fb0",
                       "（640×480 放大到 1280×720）",
                       "轻接管：每次翻页和每个 vblank",
                       "被覆盖成当前前缓冲的 15 字"]):
    text(893, 258 + i * 18, l, 11.5, "#333", "middle")
rect(780, 352, 226, 120, ORANGE, "#fff6ee")
text(893, 370, "固件 list @0x994", 13, ORANGE, "middle", True)
for i, l in enumerate(["与 0x664 成对，固件在两者",
                       "之间来回翻（日志：5 s 内 48 次，",
                       "同期 ARM 显示类 mailbox 0 次）",
                       "也被镜像成我们的内容"]):
    text(893, 390 + i * 18, l, 11.5, "#333", "middle")
text(735, 498, "不管 DISPLIST1 此刻指向 32/48 还是 0x664/0x994，", 12, GREEN,
     "middle", True)
text(735, 517, "四张 list 的像素指针都是同一个 buddy 前缓冲", 12, GREEN,
     "middle", True)
text(735, 544, "HVS 每帧开始锁存 DISPLIST1 → 读 list → 按指针经总线 0xC… 取像素",
     11.5, "#444", "middle")
text(735, 563, "→ 合成主平面 + 光标平面 → 输出 FIFO 1", 11.5, "#444", "middle")
rect(452, 604, 566, 70, PURPLE, "#efe6f8")
text(735, 624, "HVS 通道 1", 13.5, PURPLE, "middle", True)
text(735, 643, "DISPCTRL1 = 805002d0（bit31 EN · 1280×720）", 12, "#222",
     "middle", mono=True)
text(735, 662, "DISPSTAT1 帧计数（bit17:12）每帧 +1 = 正在出帧", 11.5, "#333",
     "middle")

# ---------------------------------------------------------------- col C: output
text(1350, 98, "固件与显示输出", 15, ORANGE, "middle", True)
rect(1080, 108, 590, 108, ORANGE, "#fff6ee", sw=2)
text(1375, 130, "start.elf（VPU）显示管理器", 14.5, ORANGE, "middle", True)
for i, l in enumerate([
        "轻接管时仍在运行：自己周期性把 DISPLIST1 切到 0x664 / 0x994",
        "并一直维持 PV2、HDMI、像素时钟（这些内核都不碰）",
        "全接管时收到 NOTIFY_DISPLAY_DONE 后会把这些拆掉（见下方 B）"]):
    text(1375, 152 + i * 19, l, 12, "#333", "middle")
box(1080, 300, 280, 104, "Pixel Valve 2（0x7E807000）",
    ["1280×720@60 时序（固件设置）", "CTL=177005  VCTL=3（VIDEN）",
     "STAT=444 · VFP → IRQ 42"], BLUE, "#f3f7fd")
box(1390, 300, 280, 104, "HDMI 核心 + PHY",
    ["HD_VID_CTL=80000000", "HDMI_FIFO_CTL=4041", "固件配好，内核不碰"],
    BLUE, "#f3f7fd")
box(1080, 440, 280, 104, "像素时钟",
    ["PLLH CTRL=21026 · PLLH_PIX=1", "CM_HSMCTL=2d6（HDMI 状态机）",
     "74.25 MHz（720p60）"], BLUE, "#f3f7fd")
box(1390, 440, 280, 104, "电视",
    ["1280×720 HDMI 输入", "（EDID 选 720p，不接受 640×480）"],
    "#444", "#ffffff")
rect(1080, 570, 590, 104, GREY, "#ffffff", dash="5 3")
text(1375, 592, "数据流（每帧）", 13.5, "#444", "middle", True)
for i, l in enumerate([
        "buddy 前缓冲 ─(HVS 按 list 指针取)→ HVS 通道 1 ─FIFO 1→ PV2",
        "─(像素时钟驱动时序)→ HDMI ─TMDS→ 电视",
        "缺任何一环（尤其 PV2 的像素时钟）都不会出帧"]):
    text(1375, 614 + i * 19, l, 12, "#333", "middle")

# ---------------------------------------------------------------- arrows (top)
# win32k -> vc4_native
arrow([(210, 182), (210, 196)], BLUE)
# vc4_native writes DISPLIST1
arrow([(390, 230), (425, 230), (425, 148), (600, 148)], BLUE, 2,
      label="写 32/48", lx=512, ly=142, lcolor=BLUE)
# vc4_native mirrors into fw lists
arrow([(390, 300), (430, 300), (430, 690), (1040, 690), (1040, 280),
       (1006, 280)], GREEN, 1.8, dash="6 3")
text(735, 703, "镜像：翻页时先写、每个 vblank 再写（vc4_native.c mirror_lists）",
     11.5, GREEN, "middle")
# firmware writes DISPLIST1
arrow([(1080, 150), (870, 150)], ORANGE, 2, dash="7 4",
      label="约 10 次/秒 写 0x664/0x994", lx=975, ly=143, lcolor=ORANGE)
# DISPLIST1 selects a list
arrow([(735, 176), (735, 190)], PURPLE, 2)
# pointers to buddy
arrow([(470, 331), (456, 331), (456, 474), (364, 474)], GREEN, 1.8)
arrow([(470, 455), (446, 455), (446, 534), (364, 534)], GREEN, 1.8)
# fw lists originally -> fb0
arrow([(893, 472), (893, 586), (420, 586), (420, 630), (376, 630)], ORANGE,
      1.3, dash="3 3")
text(660, 581, "原本（vc4native=0）：固件 list → fb0", 11, ORANGE, "middle")
# channel1 -> PV2
arrow([(1018, 640), (1060, 640), (1060, 352), (1080, 352)], PURPLE, 2.2)
text(1050, 628, "FIFO 1", 11, PURPLE, "end")
# PV2 -> HDMI -> TV
arrow([(1360, 352), (1390, 352)], BLUE, 2.2)
arrow([(1530, 404), (1530, 440)], BLUE, 2.2)
# clock -> PV2/HDMI
arrow([(1220, 440), (1220, 404)], BLUE, 1.6, dash="4 3")
arrow([(1360, 470), (1376, 470), (1376, 390), (1390, 390)], BLUE, 1.6,
      dash="4 3")
# firmware maintains PV2/HDMI/clock
arrow([(1220, 216), (1220, 300)], ORANGE, 1.6, dash="7 4",
      label="维持", lx=1240, ly=262, lcolor=ORANGE, lanchor="start")
arrow([(1530, 216), (1530, 300)], ORANGE, 1.6, dash="7 4")

# ---------------------------------------------------------------- panels
PY = 730
text(W / 2, PY + 6, "两种接管方式的区别", 18, "#111", "middle", True)


def panel(x, title, color, fill, steps, chain, verdict):
    rect(x, PY + 20, 805, 520, color, fill, sw=2.5, rx=10)
    text(x + 402, PY + 48, title, 16, color, "middle", True)
    y = PY + 76
    for s in steps:
        if s.startswith("#"):
            text(x + 20, y, s[1:], 13, color, bold=True)
        else:
            text(x + 28, y, s, 12.5, "#222")
        y += 21
    # mini chain
    cy = PY + 438
    names = ["buddy 前缓冲", "HVS 通道 1", "PV2", "像素时钟", "HDMI", "电视"]
    bw, gap = 112, 20
    for i, (n, st) in enumerate(zip(names, chain)):
        bx = x + 18 + i * (bw + gap)
        c = {"ok": GREEN, "bad": RED, "q": ORANGE}[st]
        f = {"ok": "#e3f2e3", "bad": "#fde8e8", "q": "#fff3e0"}[st]
        rect(bx, cy, bw, 46, c, f, sw=2)
        text(bx + bw / 2, cy + 20, n, 12.5, "#222", "middle", True)
        text(bx + bw / 2, cy + 38, {"ok": "运行", "bad": "停止",
                                    "q": "被固件关掉?"}[st], 11.5, c,
             "middle", True)
        if i < len(names) - 1:
            arrow([(bx + bw, cy + 23), (bx + bw + gap, cy + 23)], "#666", 1.6)
    text(x + 402, PY + 520, verdict, 15, color, "middle", True)


panel(30, "A  轻接管（默认 / vc4native=3）：有画面、不闪", GREEN, "#f4faf4", [
    "#做法",
    "1. 不发 NOTIFY_DISPLAY_DONE，固件显示管理器照常运行",
    "2. PV2、HDMI、PLLH/HSM 像素时钟、HVS 通道 1 全部保持固件的配置",
    "3. 内核只做三件事：写 list@32/@48（指向 buddy 两帧）、",
    "   改 DISPLIST1、把我们的 list 镜像进固件的 0x664/0x994",
    "#为什么可行",
    "· 固件每秒约 10 次把 DISPLIST1 切回 0x664/0x994，",
    "  但那两张 list 的内容已被换成我们的平面 → 照样扫 buddy 前缓冲",
    "· 镜像在翻页时就写（99cd7e0）：否则固件抢到的那帧会扫到",
    "  旧前缓冲（此时正被当后缓冲重画）→ camview / 背景闪烁",
    "· 整条输出链（时钟→PV2→HDMI）一直在跑，内核只换“画什么”",
    "#代价与局限",
    "· 每个 vblank 写 2×15 个字，开销可忽略",
    "· 若固件重建 list（换模式、热插拔），最多一帧显示固件画面",
    "#日志",
    "firmware lists at 994 and 664; mirroring ours into them",
    "win32k: 1280x720 on native HVS/PV2 KMS, vblank page flip",
], ["ok"] * 6, "✓ 只换 HVS 读的“内容”，不动输出链")

panel(865, "B  全接管（vc4native=4，实验）：黑屏，恢复不了", RED, "#fdf5f5", [
    "#做法（照 Linux vc4：先通知固件放手，再自己管）",
    "1. 发 NOTIFY_DISPLAY_DONE（mailbox tag 0x30066），r=0",
    "2. 固件随即：DISPCTRL1 805002d0 → 405002d0（EN=0，RESET=1）",
    "   DISPSTAT1 停在 42d0（第 720 行）；PV2 VCTL 3 → 2（VIDEN 清）",
    "3. 内核 program_hvs()：复位并重配通道 1（1280×720，list@32）",
    "4. 内核 pv_restart()：FIFO_CLR → EN → VIDEN；HDMI FIFO recenter ok",
    "#结果",
    "· PV2 寄存器看似恢复（CTL=177005 VCTL=3），但 PV_STAT 444 → 100",
    "· HVS 帧计数不动：takeover check frame=-1 DISPSTAT1=42d0",
    "· 写回固件原值也救不回：channel still stopped → 黑屏",
    "#原因（推断）",
    "· 固件放手时还关掉了 PV2 的上游：像素时钟（PLLH_PIX / CM_HSM）",
    "  或 HDMI 状态机，PV2 没有像素时钟就不出帧",
    "· Linux full-KMS 能这样做，是因为它有 clk-bcm2835 / vc4_hdmi 驱动",
    "  自己从头点亮时钟和 PHY；xv6 只会配 HVS 和 PV2",
    "#要走这条路需要",
    "· 自己配 PLLH/HSM 时钟、HDMI 核心和 PHY（类似 vpu-boot 的 display_vpu.py）",
], ["ok", "q", "bad", "q", "q", "bad"],
      "✗ 拆掉了输出链，内核只补了 HVS 和 PV2 两环")

text(W / 2, H - 14, "开关：vc4native=0 不接管（固件 fb0 640×480）· 2 只探测 · 3/不写 轻接管 · 4 全接管（实验）"
     " · vc4mirror=0 关镜像 · vc4regs=1 打印寄存器", 12, "#555", "middle")

svg = (f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" '
       f'viewBox="0 0 {W} {H}" font-family="{FONT}" font-size="13">'
       '<defs><marker id="ar" viewBox="0 0 10 10" refX="9" refY="5" '
       'markerWidth="7" markerHeight="7" orient="auto-start-reverse">'
       '<path d="M0,0 L10,5 L0,10 z" fill="context-stroke"/></marker></defs>'
       + "\n".join(out) + "</svg>\n")
open(sys.argv[1] if len(sys.argv) > 1 else "hvs-takeover.svg", "w").write(svg)
