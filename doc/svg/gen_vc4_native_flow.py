#!/usr/bin/env python3
# vc4_native under vpu-boot (vpunative=1): sequence diagram of the takeover,
# the per-frame page flip and the mouse/cursor-plane updates, with the
# serial lines each step prints.  Source: kernel/drivers/gpu/drm/vc4/
# vc4_native.c (5e066d4, 9aa46a3, 2353a46), kernel/drivers/video/win32k.c.
#   python3 doc/svg/gen_vc4_native_flow.py out.svg
import sys

W, H = 1720, 2180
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


def line(x1, y1, x2, y2, color="#999", sw=1.2, dash=None, arrow=False):
    d = f' stroke-dasharray="{dash}"' if dash else ""
    m = ' marker-end="url(#ar)"' if arrow else ""
    out.append(f'<line x1="{x1}" y1="{y1}" x2="{x2}" y2="{y2}" stroke="{color}" '
               f'stroke-width="{sw}"{d}{m}/>')


GREEN, BLUE, ORANGE, RED, PURPLE, GREY, TEAL = (
    "#2e7d32", "#1f5fae", "#c25a00", "#c62828", "#6a3d9a", "#777", "#00838f")

LANES = [("鼠标 / USB", "usbmouse 中断", "#555", "#f4f4f4"),
         ("win32k", "合成 + 输入（内核线程）", BLUE, "#eef3fb"),
         ("vc4_native", "kernel/drivers/gpu/drm/vc4", ORANGE, "#fff3e6"),
         ("DMA 通道 5", "bcm2835_dma_store", TEAL, "#e6f6f7"),
         ("HVS", "DISPLIST1 + dlist SRAM", PURPLE, "#f3ecfa"),
         ("PV2", "vblank IRQ 42", GREEN, "#eef7ee")]
LX = [110, 370, 690, 990, 1250, 1540]          # lifeline x
TOP = 110


def lane_x(i):
    return LX[i]


def msg(y, a, b, label, color="#444", sub=None, dash=None):
    x1, x2 = lane_x(a), lane_x(b)
    off = 8 if x2 > x1 else -8
    line(x1 + off, y, x2 - off, y, color, 2, dash, True)
    lx = (x1 + x2) / 2
    text(lx, y - 7, label, 12, color, "middle", True)
    if sub:
        text(lx, y + 16, sub, 11, "#555", "middle")


def act(i, y0, y1, color):
    rect(lane_x(i) - 7, y0, 14, y1 - y0, color, "#ffffff", 1.4, 2)


def note(i, y, lines, color="#444", fill="#fffef5", w=230, side=1):
    h = 8 + 17 * len(lines)
    x = lane_x(i) + (14 if side > 0 else -14 - w)
    rect(x, y, w, h, color, fill, 1, 5)
    for k, l in enumerate(lines):
        text(x + 8, y + 18 + 17 * k, l, 11, color if k == 0 else "#333",
             bold=(k == 0), mono=l.startswith("$"))


def log(y, i, s):
    text(lane_x(i) + 14, y, s, 10.5, "#8a5a00", mono=True)


def phase(y, h, title, color, fill):
    rect(20, y, W - 40, h, color, fill, 1.5, 10, dash="6 4")
    text(34, y + 22, title, 16, color, bold=True)


# ------------------------------------------------------------ header
out.append(f'<rect width="{W}" height="{H}" fill="#fafbfc"/>')
text(W / 2, 36, "vc4_native 在 vpu-boot 下的工作过程（vpunative=1）：接管 · 每帧翻页 · 鼠标 / 光标平面",
     22, "#111", "middle", True)
text(W / 2, 60, "竖线是参与者，横箭头是调用 / 写入，棕色等宽字是串口里对应的那一行；"
     "所有对 HVS 的写都经 DMA 通道 5（CPU 直接写 HVS 会卡死）", 12.5, "#555", "middle")

# phases first (background)
P1, P1H = 150, 690
P2, P2H = 860, 560
P3, P3H = 1440, 690
phase(P1, P1H, "① 接管：第一个 KMS 客户端（win32k）打开 card0 时，一次", ORANGE, "#fffaf4")
phase(P2, P2H, "② 每帧翻页：win32k 画完一帧 → drm_client_flip(slot)", GREEN, "#f6fbf6")
phase(P3, P3H, "③ 鼠标：光标第一次出现（换 list） / 之后每次移动（原地改 4 个字）", BLUE, "#f5f8fd")

# lanes
for i, (n, sub, c, f) in enumerate(LANES):
    x = lane_x(i)
    rect(x - 105, TOP - 30, 210, 50, c, f, 2, 8)
    text(x, TOP - 9, n, 14.5, c, "middle", True)
    text(x, TOP + 9, sub, 10.5, "#555", "middle")
    line(x, TOP + 20, x, H - 50, "#bbb", 1.2, "4 4")

# ------------------------------------------------------------ phase 1
y = P1 + 50
msg(y, 1, 2, "drm_client 打开 card0（首个客户端）", BLUE)
act(2, y + 6, P1 + P1H - 20, ORANGE)
y += 40
note(2, y, ["save_registers()", "读 HVS/PV2：DISPLIST1=0、PV2 1280×720",
            "$vc4-step: registers saved, DISPLIST1 was 0"], ORANGE, w=290)
y += 72
note(2, y, ["分配扫描缓冲 8 MiB（buddy order 11）",
            "buf 0 = 0x06000000，buf 1 = 0x06384000，清零",
            "$vc4-step: alloc scanout / clear scanout"], ORANGE, w=290)
y += 72
note(2, y, ["vpu_ectrl_fix()：读 DISPECTRL",
            "bit31 置位 → 拒绝接管，退回 VPU（不卡）",
            "$vc4-native: vpu-boot DISPECTRL=71bf0000 …"], ORANGE, w=290)
y += 84
msg(y, 2, 3, "试写 DISPBKGND1（原值）", TEAL)
msg(y + 30, 3, 4, "DMA 写 0x7E400054", TEAL, dash="5 3")
log(y + 52, 2, "vc4-step: DMA store test DISPBKGND1, reads 80000000")
y += 84
msg(y, 2, 3, "write_dlist：list 0 / list 1", TEAL)
msg(y + 30, 3, 4, "DMA 写字 32..39 和 48..55", TEAL, dash="5 3")
note(4, y + 40, ["dlist SRAM", "字 0..7：VPU 旧表（不动）",
                 "字 32：桌面 → c6000000 · END", "字 48：桌面 → c6384000 · END"],
     PURPLE, "#faf6ff", w=200, side=-1)
log(y + 52, 2, "vc4-step: dlist write word 20 … 37")
y += 110
msg(y, 2, 3, "DISPLIST1 = 32（0x20）", TEAL)
msg(y + 30, 3, 4, "DMA 写 0x7E400024", TEAL, dash="5 3")
note(4, y + 40, ["下一帧开始锁存 32", "从此每行都读字 32 起的表"], PURPLE, "#faf6ff", w=200)
log(y + 52, 2, "vc4-step: write DISPLIST1 = 20 … frame ok")
y += 100
msg(y, 2, 5, "使能 PV2 VFP 中断（CPU 写 PV2 正常）", GREEN)
log(y + 22, 2, "vc4-drm: card0 native HVS/PV2 KMS, 1280x720 …")
log(y + 40, 2, "win32k: … on native HVS/PV2 KMS, vblank page flip, hardware cursor")

# ------------------------------------------------------------ phase 2
y = P2 + 54
note(1, y - 10, ["合成一帧", "窗口按 Z 序画进影子缓冲",
                 "DMA 通道 4 拷到后缓冲 slot N", "（camview 也是一个窗口）"], BLUE, "#eef3fb", w=220)
y += 92
msg(y, 1, 2, "drm_client_flip(N) → vc4_native_page_flip", BLUE)
act(2, y + 6, y + 330, ORANGE)
act(1, y + 6, y + 340, BLUE)
y += 36
note(2, y, ["commit_locked(N)", "k = act ^ 1（当前没在显示的那张）",
            "build_list(k, N)：平面表 → 字"], ORANGE, w=270)
y += 84
msg(y, 2, 3, "非控制字 → 控制字（从后往前）", TEAL)
msg(y + 28, 3, 4, "DMA 写 list k（字 48 或 32）", TEAL, dash="5 3")
y += 60
msg(y, 2, 3, "DISPLIST1 = list k", TEAL)
msg(y + 28, 3, 4, "DMA 写 DISPLIST1", TEAL, dash="5 3")
text(lane_x(2) - 14, y + 52, "sleep(&sequence) 等 vblank", 11.5, ORANGE, "end", True)
y += 76
msg(y, 5, 2, "VFP 中断 → sequence++ → wakeup", GREEN)
note(4, y - 96, ["帧开始锁存新 DISPLIST1", "这一帧读 list k"], PURPLE, "#faf6ff", w=180, side=1)
y += 30
note(2, y, ["读 DISPLACT1：在 list k 里？",
            "不在 → 再等一帧，最多 3 帧（2353a46）",
            "act = k，front = N，返回 0"], ORANGE, w=290)
y += 76
msg(y, 2, 1, "返回：后缓冲变前缓冲", BLUE, dash="5 3")
text(lane_x(1) + 14, y + 22, "下一帧画到另一块 slot", 11.5, BLUE)
text(lane_x(1) + 14, y + 40, "失败才会退回直接画前缓冲（撕裂）", 11, RED)

# ------------------------------------------------------------ phase 3
y = P3 + 56
msg(y, 0, 1, "USB HID 报告：dx, dy, 按键", "#555")
note(1, y + 12, ["mx += dx，my += dy", "（hwcur=1：不重画桌面）"], BLUE, "#eef3fb", w=200)
y += 70
text(lane_x(1) - 90, y - 6, "光标第一次出现：", 13, BLUE, "start", True)
y += 14
msg(y, 1, 2, "drm_client_cursor_set(12×19 ARGB)", BLUE)
note(2, y + 10, ["vc4_native_cursor_set", "图像拷进 16 KiB 光标页（预乘 α），清缓存",
                 "planes[CURSOR] = 12×19，pitch 48",
                 "$vc4-step: cursor image set c"], ORANGE, w=300)
y += 104
msg(y, 1, 2, "cursor_move(mx, my) → 可见", BLUE)
note(2, y + 10, ["cursor_apply_locked：表里还没有光标",
                 "→ 结构变了，走 commit_locked(front)",
                 "另一张 list：桌面 7 字 + 光标 7 字 + END"], ORANGE, w=300)
y += 92
msg(y, 2, 3, "build_list：15 个字", TEAL)
msg(y + 28, 3, 4, "DMA 写 list k；DISPLIST1 = k", TEAL, dash="5 3")
log(y + 50, 2, "vc4-native: cursor plane on: new list, DISPLIST1 switch")
y += 82
line(40, y - 10, W - 40, y - 10, "#9db7dd", 1.2, "3 3")
text(lane_x(1) - 90, y + 12, "之后每次移动（最常见）：", 13, BLUE, "start", True)
y += 34
msg(y, 1, 2, "cursor_move(mx, my)", BLUE)
note(2, y + 10, ["cursor_apply_locked：光标已在当前 list",
                 "plane_words() 算新的 pos0/pos2/指针/跨度",
                 "（出屏幕边像 Linux 一样裁剪）"], ORANGE, w=300)
y += 92
msg(y, 2, 3, "只改当前在扫描的 list 的 4 个字", TEAL)
msg(y + 28, 3, 4, "dl_wn(字 40..41) + dl_w(43) + dl_w(45)", TEAL, dash="5 3")
note(4, y + 40, ["不写：控制字 39、上下文 42/44", "不切 DISPLIST1",
                 "下一帧开头重读 → 光标到新位置"], PURPLE, "#faf6ff", w=230)
y += 66
text(lane_x(1) + 14, y + 6, "桌面缓冲一个像素都不动，不用翻页", 12, GREEN, bold=True)
text(lane_x(1) + 14, y + 26, "（软件光标要恢复背景 + 重画 + 翻页）", 11, "#555")

# ------------------------------------------------------------ footer
text(W / 2, H - 22, "cmdline：vpunative=1 vpuectrl=0（配 bootcode-nosecure(-fw).bin）· hvsdma=0 改回 CPU 直接写 · "
     "hwcursor=0 关硬件光标 · 提交 5e066d4 / 9aa46a3 / 2353a46", 12, "#555", "middle")

svg = (f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" '
       f'viewBox="0 0 {W} {H}" font-family="{FONT}" font-size="13">'
       '<defs><marker id="ar" viewBox="0 0 10 10" refX="9" refY="5" '
       'markerWidth="7" markerHeight="7" orient="auto-start-reverse">'
       '<path d="M0,0 L10,5 L0,10 z" fill="context-stroke"/></marker></defs>'
       + "\n".join(out) + "</svg>\n")
open(sys.argv[1] if len(sys.argv) > 1 else "vc4-native-flow.svg", "w").write(svg)
