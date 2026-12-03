#!/usr/bin/env python3
# Display output under our own vpu-boot bootcode.bin (no start.elf, no light
# takeover): DISPLIST0/1/2, the shared dlist SRAM with the VPU's one-plane
# list 0, the 0x48020 pointer flip, PV2/HDMI set up by the VPU, and the
# vpunative=1 target (ARM-written list with cursor/overlay planes).
#   python3 doc/svg/gen_hvs_vpuboot.py out.svg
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



GREEN, BLUE, ORANGE, RED, PURPLE, GREY = ("#2e7d32", "#1f5fae", "#c25a00",
                                          "#c62828", "#6a3d9a", "#777")
TEAL = "#00838f"
# ---------------------------------------------------------------- header
out.append(f'<rect width="{W}" height="{H}" fill="#fafbfc"/>')
text(W / 2, 36, "显示输出（自写 vpu-boot bootcode.bin，无 start.elf，1280×720）：DISPLIST0/1/2、dlist SRAM、VPU 代写 / ARM 经 DMA 写",
     22, "#111", "middle", True)
text(W / 2, 60, "vpu-boot 下没有固件显示管理器，也没有轻接管：VPU 启动时写一次 list 0，之后只在 ARM 请求时改它的像素指针字；"
     "vpunative=1 时 ARM 自己建 list，但所有 HVS 写都经 DMA 通道 5（CPU 直接写会卡死）；寄存器值取自 vpu-boot/*.py 与 2026-12-03 板上日志",
     12.5, "#555", "middle")

# ---------------------------------------------------------------- col A: ARM
text(210, 98, "ARM（xv6 内核）", 15, BLUE, "middle", True)
box(30, 108, 360, 92, "win32k（card0 内核客户端）",
    ["窗口按 Z 序合成到后缓冲",
     "camview 画面 = 一个窗口，也合成进去（不是叠加平面）",
     "鼠标：默认软件光标；vpunative=1 用 HVS 光标平面"], BLUE, "#f3f7fd")
rect(30, 212, 360, 156, BLUE, "#f3f7fd")
text(210, 234, "bcm2708_fb.c（vpu_buddy 路径）", 14.5, BLUE, "middle", True)
for i, l in enumerate([
        "翻页 drm_client_flip(slot) → 一次 mailbox：",
        "  ① WAIT_FOR_VSYNC",
        "  ② tag 0x48020 = 新前缓冲总线地址",
        "  ③ WAIT_FOR_VSYNC（ded3e47：写后再等一帧）",
        "默认：ARM 不写 HVS（vc4_native 不运行）",
        "vpunative=1：vc4_native 经 DMA 通道 5 写 HVS"]):
    text(42, 256 + i * 18, l, 12, "#333")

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
text(210, 571, "/dev/fb0 的 mmap 也映射到这两帧（fb_scan）", 11, "#555", "middle")
rect(44, 588, 332, 84, ORANGE, "#fff6ee", dash="5 3")
text(210, 608, "VC_MEM 0x3C000000：VPU 启动帧", 13, ORANGE, "middle", True)
text(210, 627, "1280×720 ×2，深蓝 ff203060 填充", 11.5, "#555", "middle")
text(210, 645, "内核起来前 list 0 指向它；切 buddy 时", 11.5, "#555", "middle")
text(210, 663, "内容复制过去，之后不再上屏", 11.5, "#555", "middle")

# ---------------------------------------------------------------- col B: HVS
text(735, 98, "HVS（0x7E400000）", 15, PURPLE, "middle", True)
rect(440, 108, 590, 576, PURPLE, "#faf7fd")
regs = [("DISPLIST0（+0x20）", "未写 · 通道 0 未使能", GREY, "#f1f1f1"),
        ("DISPLIST1（+0x24）", "= 0 → 字 0（只写一次）", PURPLE, "#efe6f8"),
        ("DISPLIST2（+0x28）", "未写 · 通道 2 未使能", GREY, "#f1f1f1")]
for i, (n, v, c, f) in enumerate(regs):
    x = 452 + i * 192
    rect(x, 120, 182, 52, c, f, sw=2 if c == PURPLE else 1.2,
         dash=None if c == PURPLE else "4 3")
    text(x + 91, 140, n, 12.5, c, "middle", True)
    text(x + 91, 160, v, 11.5, "#333" if c == PURPLE else GREY, "middle")
rect(452, 186, 566, 408, PURPLE, "#ffffff")
text(735, 206, "共享 dlist SRAM（0x7E402000，4096 字 / 16 KiB，三个通道共用）", 13.5,
     PURPLE, "middle", True)
# list 0 detail
rect(464, 216, 360, 214, GREEN, "#eef7ee")
text(644, 234, "list 0 @ 字 0..7（display_vpu.py 启动时写一次）", 12.5, GREEN, "middle", True)
rows = [("0", "47007817", "控制：有效·7 字·RGBA8888·1:1"),
        ("1", "ff000000", "位置 x=0 y=0 · α=255"),
        ("2", "42d00500", "高 720 · 宽 1280"),
        ("3", "c0c0c0c0", "上下文（HVS 自己写）"),
        ("4", "c6000000", "像素指针 ⇄ c6384000（翻页只改这里）"),
        ("5", "c0c0c0c0", "指针上下文（HVS 自己写）"),
        ("6", "00001400", "行跨度 5120 B"),
        ("7", "80000000", "END：只有一个平面")]
for i, (n, v, m) in enumerate(rows):
    y = 254 + i * 20
    hl = n == "4"
    if hl:
        rect(470, y - 14, 348, 18, GREEN, "#d4ecd4", sw=1, rx=3)
    text(478, y, n, 11.5, "#555", mono=True)
    text(496, y, v, 11.5, "#000", mono=True, bold=hl)
    text(568, y, m, 11, "#333")
text(644, 422, "plane 0（桌面全帧）→ END", 11.5, GREEN, "middle", True)
# rest of SRAM
rect(836, 216, 170, 214, GREY, "#f6f6f6", dash="4 3")
text(921, 236, "字 8..4095", 12.5, "#555", "middle", True)
for i, l in enumerate(["默认没人用：通道 0/2", "没有 list；也没有", "start.elf 的 0x664/0x994"]):
    text(921, 258 + i * 18, l, 11, "#555", "middle")
for i, l in enumerate(["vpunative=1：ARM 经", "DMA 通道 5 写两张 list", "到字 32 / 48，", "切 DISPLIST1 翻页", "（见下 B）"]):
    text(921, 352 + i * 17, l, 11, ORANGE, "middle", True)
# map bar
BX, BW = 464, 542
def mx(w): return BX + w * BW / 4096
rect(BX, 446, BW, 26, "#c5ced7", "#eef2f6", 1, 4)
rect(mx(0), 446, 8, 26, GREEN, "#bfe3c7", 1.8, 2)
text(mx(0) + 4, 486, "0", 10, GREEN, "middle", mono=True)
text(mx(2048), 486, "2048", 10, GREY, "middle", mono=True)
text(BX + BW, 486, "4095", 10, GREY, "end", mono=True)
text(mx(0) + 14, 464, "← list 0（8 字）· 其余全空", 11, GREEN)
text(735, 512, "VPU 不再改 DISPLIST1，没有人和它抢 → 背景不闪", 12.5, GREEN, "middle", True)
text(735, 538, "HVS 每帧开始锁存 DISPLIST1=0 → 读字 0..7 → 按字 4 取一整帧像素",
     11.5, "#444", "middle")
text(735, 557, "→ 只有一个全屏平面（camview、光标都已在帧里）→ 输出 FIFO 1", 11.5, "#444", "middle")
text(735, 578, "ARM CPU 直接写 HVS（寄存器或 dlist）会卡死该核 → vpunative=1 改由 DMA 通道 5 写", 11.5, RED, "middle", True)
rect(452, 604, 566, 70, PURPLE, "#efe6f8")
text(735, 624, "HVS 通道 1（通道 0、2 未使能）", 13.5, PURPLE, "middle", True)
text(735, 643, "DISPCTRL1 = 805002d0（bit31 EN · 1280×720）", 12, "#222",
     "middle", mono=True)
text(735, 662, "DISPSTAT1 帧计数（bit17:12）每帧 +1 = 正在出帧", 11.5, "#333",
     "middle")

# ---------------------------------------------------------------- col C
text(1375, 98, "VPU（vpu-boot）与显示输出", 15, TEAL, "middle", True)
rect(1080, 108, 590, 160, TEAL, "#e6f6f7", sw=2)
text(1375, 130, "vpu-boot bootcode.bin（VPU，启动后常驻 mailbox 服务循环）", 14, TEAL, "middle", True)
for i, l in enumerate([
        "启动：PLLH/HSM 时钟 → HDMI → PV2 → HVS 使能 → 写 list 0 → DISPLIST1=0",
        "之后只响应 ARM 的 mailbox，没有自主的显示管理器：",
        "  0x4800E 等 PV2 VFP（最多 50 ms）",
        "  0x48020 把 list 0 字 4 改成 ARM 给的总线地址",
        "从不切 DISPLIST1、不重建 list、不碰别的通道"]):
    text(1096, 154 + i * 20, l, 12, "#333")
box(1080, 300, 280, 104, "Pixel Valve 2（0x7E807000）",
    ["1280×720@60 · VFP 5 行", "VPU 设置；VFP → IRQ 42",
     "HVS 比 PV2 早几行锁存指针"], BLUE, "#f3f7fd")
box(1390, 300, 280, 104, "HDMI 核心 + PHY",
    ["HD_VID_CTL=80000000（720p）", "HDMI 模式 + AVI 信息帧", "VPU 配好，内核不碰"],
    BLUE, "#f3f7fd")
box(1080, 440, 280, 104, "像素时钟",
    ["PLLH 742.5 MHz /1 /10", "= 74.25 MHz（720p60）",
     "CM_HSMCTL 照 start.elf 2d6"], BLUE, "#f3f7fd")
box(1390, 440, 280, 104, "电视",
    ["1280×720 HDMI 输入", "（EDID 选 720p，不接受 640×480）"],
    "#444", "#ffffff")
rect(1080, 570, 590, 104, GREY, "#ffffff", dash="5 3")
text(1375, 592, "为什么翻页要“写后再等一次 vsync”（ded3e47）", 13.5, "#444", "middle", True)
for i, l in enumerate([
        "HVS 在帧开始前几行就锁存字 4，比 PV2 的 VFP 中断早；",
        "VPU 在 VFP 后写指针，可能刚好错过本帧 → 返回后 win32k 就去画",
        "仍在上屏的旧前缓冲 → 撕裂横条；多等一帧，指针一定已生效"]):
    text(1375, 614 + i * 19, l, 12, "#333", "middle")

# ---------------------------------------------------------------- arrows
arrow([(390, 180), (995, 180), (995, 214)], ORANGE, 2.2, dash="7 3")
arrow([(210, 200), (210, 212)], BLUE)
arrow([(390, 350), (414, 350), (414, 698), (1072, 698), (1072, 190),
       (1080, 190)], TEAL, 2)
text(740, 712, "mailbox：0x4800E 等 vsync → 0x48020 新前缓冲地址 → 0x4800E 再等", 11.5,
     TEAL, "middle", True)
arrow([(1080, 248), (1040, 248), (1040, 330), (824, 330)], TEAL, 2.2)
text(921, 324, "VPU 改字 4", 11.5, TEAL, "middle", True)
arrow([(735, 172), (735, 186)], PURPLE, 2)
text(745, 182, "", 1)
arrow([(470, 334), (456, 334), (456, 474), (364, 474)], GREEN, 1.8)
arrow([(470, 334), (448, 334), (448, 534), (364, 534)], GREEN, 1.3, dash="5 3")
text(420, 600, "", 1)
arrow([(1018, 640), (1056, 640), (1056, 352), (1080, 352)], PURPLE, 2.2)
text(1052, 632, "FIFO 1", 11, PURPLE, "end")
arrow([(1360, 352), (1390, 352)], BLUE, 2.2)
arrow([(1530, 404), (1530, 440)], BLUE, 2.2)
arrow([(1220, 440), (1220, 404)], BLUE, 1.6, dash="4 3")
arrow([(1360, 470), (1376, 470), (1376, 390), (1390, 390)], BLUE, 1.6, dash="4 3")
text(1228, 289, "启动时配好", 11, TEAL)
arrow([(1220, 268), (1220, 300)], TEAL, 1.6, dash="7 4")
arrow([(1530, 268), (1530, 300)], TEAL, 1.6, dash="7 4")

# ---------------------------------------------------------------- panels
PY = 730
text(W / 2, PY + 6, "对照你的两张示意图：通用 HVS 模型 vs vpu-boot 现在实际的样子", 18, "#111", "middle", True)


def stack(x, y, w, items):
    """items: (label, color, fill, dashed)"""
    for i, (l, c, f, d) in enumerate(items):
        rect(x, y + i * 40, w, 34, c, f, sw=1.6, rx=5, dash="4 3" if d else None)
        text(x + w / 2, y + i * 40 + 22, l, 12.5, c if d else "#222", "middle", True)
    return y + len(items) * 40


def chain(x, y, items):
    bw, gap = 112, 20
    for i, (n, st) in enumerate(items):
        bx = x + i * (bw + gap)
        c = {"ok": GREEN, "bad": RED, "q": ORANGE}[st]
        f = {"ok": "#e3f2e3", "bad": "#fde8e8", "q": "#fff3e0"}[st]
        rect(bx, y, bw, 40, c, f, sw=2)
        text(bx + bw / 2, y + 25, n, 12.5, "#222", "middle", True)
        if i < len(items) - 1:
            arrow([(bx + bw, y + 20), (bx + bw + gap, y + 20)], "#666", 1.6)


# A: current
x = 30
rect(x, PY + 20, 805, 520, GREEN, "#f4faf4", sw=2.5, rx=10)
text(x + 402, PY + 48, "A  vpu-boot 默认（不加 vpunative=1）：现在板上跑的", 16, GREEN, "middle", True)
text(x + 20, PY + 78, "DISPLIST1 → dlist SRAM 字 0", 13, PURPLE, bold=True)
stack(x + 20, PY + 90, 300, [
    ("plane 0：桌面全帧（buddy 前缓冲）", GREEN, "#e3f2e3", False),
    ("plane 1：camera 叠加平面 —— 没有", GREY, "#f4f4f4", True),
    ("plane 2：光标平面 —— 没有", GREY, "#f4f4f4", True),
    ("END（字 7）", "#444", "#ffffff", False)])
text(x + 20, PY + 270, "DISPLIST0 / DISPLIST2：未写，通道 0、2 未使能", 12, GREY)
for i, l in enumerate([
        "#和示意图的区别",
        "· 只有一个平面：camview 和鼠标都由 win32k",
        "  画进同一个后缓冲，HVS 看到的就是一整帧",
        "· list 只有 8 字，只在启动时写一次；",
        "  翻页 = VPU 改字 4，DISPLIST1 永远是 0",
        "· 没有 start.elf，没人切 DISPLIST1，",
        "  所以没有轻接管那种背景闪烁",
        "#代价",
        "· camview 每帧要整窗拷贝合成（CPU）",
        "· 光标移动也要重画/翻页",
        "· 每次翻页 1 次 mailbox + 2 次等 vsync"]):
    if l.startswith("#"):
        text(x + 350, PY + 78 + i * 21, l[1:], 13, GREEN, bold=True)
    else:
        text(x + 350, PY + 78 + i * 21, l, 12.5, "#222")
chain(x + 18, PY + 438, [("buddy 前缓冲", "ok"), ("HVS 通道 1", "ok"),
                         ("FIFO 1", "ok"), ("PV2", "ok"), ("HDMI", "ok"), ("电视", "ok")])
text(x + 402, PY + 520, "✓ 稳定：一个平面、一张 list、VPU 代写指针", 15, GREEN, "middle", True)

# B: implemented (DMA)
x = 865
rect(x, PY + 20, 805, 520, ORANGE, "#fffaf3", sw=2.5, rx=10)
text(x + 402, PY + 48, "B  vpunative=1（9aa46a3，板上已跑通）：ARM 建 list，经 DMA 写进 HVS", 16, ORANGE, "middle", True)
text(x + 20, PY + 78, "DISPLIST1 → 字 32 / 48（两张，翻页切换）", 13, PURPLE, bold=True)
stack(x + 20, PY + 90, 300, [
    ("plane 0：桌面（buddy 前缓冲）", GREEN, "#e3f2e3", False),
    ("plane 1：camera 叠加平面（将来）", ORANGE, "#fff3e0", True),
    ("plane 2：64×64 硬件光标（已用）", BLUE, "#e8f0fb", False),
    ("END", "#444", "#ffffff", False)])
text(x + 20, PY + 270, "通道 1 → FIFO 1 → PV2 → HDMI 不变", 12, GREY)
# DMA write path detail
rect(x + 20, PY + 290, 300, 128, TEAL, "#e6f6f7", sw=1.6, rx=6)
text(x + 170, PY + 310, "HVS 写路径（vpu-boot 下）", 13, TEAL, "middle", True)
for i, l in enumerate(["CPU str → 0x7E40xxxx：卡死 ✗",
                       "CPU str → PV2 / HDMI：正常",
                       "DMA ch5 → HVS 寄存器：正常 ✓",
                       "DMA ch5 → dlist SRAM：正常 ✓",
                       "CPU 读 HVS：正常"]):
    text(x + 34, PY + 332 + i * 18, l, 12, RED if "✗" in l else "#222", mono=False)
for i, l in enumerate([
        "#排查结论（21855f8 探针）",
        "· bit31 SECURE_MODE 清掉仍卡（nosecure）",
        "· DISPCTRL/ECTRL 设成 start.elf 值仍卡（fw）",
        "· 总线桥 BRESP 清干净仍卡（bresp）",
        "· 只有 ARM CPU → HVS 这条路不通",
        "#做法",
        "· bcm2835_dma_store：通道 5，一个控制块",
        "  写 1..256 个连续字，同步，≤2 ms",
        "· hvs_write / dl_w / dl_wn 全走 DMA，",
        "  控制字最后写、扫描中不写上下文字",
        "· 接管前 DMA 试写 DISPBKGND1，失败不接管",
        "· hvsdma=0：回到 CPU 直接写",
        "#结果：720p 接管 · list 32/48 翻页 · 硬件光标"]):
    if l.startswith("#"):
        text(x + 350, PY + 78 + i * 21, l[1:], 13, ORANGE, bold=True)
    else:
        text(x + 350, PY + 78 + i * 21, l, 12.5, "#222")
chain(x + 18, PY + 438, [("ARM→DMA ch5", "ok"), ("HVS 通道 1", "ok"),
                         ("FIFO 1", "ok"), ("PV2", "ok"), ("HDMI", "ok"), ("电视", "ok")])
text(x + 402, PY + 520, "✓ 多平面 + 硬件光标：ARM 管 list，DMA 代替 CPU 写 HVS", 15, GREEN, "middle", True)

text(W / 2, H - 14, "cmdline：默认（无 vpunative）= A · vpunative=1 vpuectrl=0 = B（配 bootcode-nosecure(-fw).bin；"
     "HVS 写走 DMA，hvsdma=0 改回 CPU；bit31 置位时自动退回 A）· vc4regs=1 打印寄存器",
     12, "#555", "middle")

svg = (f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" '
       f'viewBox="0 0 {W} {H}" font-family="{FONT}" font-size="13">'
       '<defs><marker id="ar" viewBox="0 0 10 10" refX="9" refY="5" '
       'markerWidth="7" markerHeight="7" orient="auto-start-reverse">'
       '<path d="M0,0 L10,5 L0,10 z" fill="context-stroke"/></marker></defs>'
       + "\n".join(out) + "</svg>\n")
open(sys.argv[1] if len(sys.argv) > 1 else "hvs-vpuboot.svg", "w").write(svg)
