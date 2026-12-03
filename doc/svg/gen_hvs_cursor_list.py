#!/usr/bin/env python3
# vpunative=1 under vpu-boot: our display list with two planes (desktop +
# hardware cursor), as vc4_native.c build_list()/plane_words() write it
# through DMA channel 5 (9aa46a3): list 0 at word 32, list 1 at word 48,
# DISPLIST1 flips between them; cursor moves rewrite words in place.
#   python3 doc/svg/gen_hvs_cursor_list.py out.svg
import sys

W, H = 1600, 1080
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


def arrow(pts, color="#555", sw=1.8, dash=None):
    d = f' stroke-dasharray="{dash}"' if dash else ""
    p = " ".join(f"{x},{y}" for x, y in pts)
    out.append(f'<polyline points="{p}" fill="none" stroke="{color}" '
               f'stroke-width="{sw}"{d} marker-end="url(#ar)"/>')


GREEN, BLUE, ORANGE, RED, PURPLE, GREY, TEAL = (
    "#2e7d32", "#1f5fae", "#c25a00", "#c62828", "#6a3d9a", "#777", "#00838f")

# example cursor position (screen centre) and the values plane_words() makes
CX, CY, CW, CH = 640, 360, 12, 19
PRIM_CTL = 0x47007817     # VALID|SIZE(7)|ORDER_ABGR|EXPAND|UNITY|RGBA8888
CUR_CTL = PRIM_CTL & ~0x1800   # same without EXPAND: premultiplied ARGB
pos0 = 0xff000000 | (CY << 12) | CX
pos2 = 0x20000000 | (CH << 16) | CW

out.append(f'<rect width="{W}" height="{H}" fill="#fafbfc"/>')
text(W / 2, 36, "两个平面的 list 0：桌面 + 硬件光标（vpu-boot，vpunative=1，ARM 经 DMA 通道 5 写）",
     22, "#111", "middle", True)
text(W / 2, 60, "按 vc4_native.c 的 build_list() / plane_words() 画；list 0 在字 32，list 1 在字 48，"
     "每张 16 字，DISPLIST1 在两者间切换；光标位置取屏幕中心 (640,360) 为例", 12.5, "#555", "middle")

# ------------------------------------------------------------ list 0 table
LX, LY = 30, 90
rect(LX, LY, 640, 600, PURPLE, "#faf7fd", sw=2)
text(LX + 320, LY + 26, "dlist SRAM（0x7E402000）· list 0 = 字 32..46", 16, PURPLE, "middle", True)
text(LX + 320, LY + 46, "DISPLIST1 = 32 时，HVS 每一行都从字 32 走到 END", 12, "#555", "middle")
rows = [
    ("32", f"{PRIM_CTL:08x}", "控制：有效·7 字·RGBA8888·1:1·扩展", 0, "ctl"),
    ("33", "ff000000", "pos0：x=0 y=0 · α=255", 0, ""),
    ("34", "42d00500", "pos2：固定 α · 高 720 · 宽 1280", 0, ""),
    ("35", "c0c0c0c0", "上下文（HVS 自己写，扫描中不碰）", 0, "ctx"),
    ("36", "c6000000", "像素指针 → buf 0（翻页时另一张是 c6384000）", 0, "ptr"),
    ("37", "c0c0c0c0", "指针上下文（HVS 自己写）", 0, "ctx"),
    ("38", "00001400", "行跨度 5120 B（1280×4）", 0, ""),
    ("39", f"{CUR_CTL:08x}", "控制：同上但不扩展（预乘 ARGB）", 1, "ctl"),
    ("40", f"{pos0:08x}", f"pos0：x={CX} y={CY} · α=255", 1, "mv"),
    ("41", f"{pos2:08x}", f"pos2：逐像素预乘 α · 高 {CH} · 宽 {CW}", 1, "mv"),
    ("42", "c0c0c0c0", "上下文（HVS 自己写）", 1, "ctx"),
    ("43", "c0xxxxxx", "像素指针 → 光标图（64×64 页，cursor_pa）", 1, "mv"),
    ("44", "c0c0c0c0", "指针上下文（HVS 自己写）", 1, "ctx"),
    ("45", f"{CW * 4:08x}", f"行跨度 {CW * 4} B（{CW}×4）", 1, "mv"),
    ("46", "80000000", "END：两个平面到此为止", 2, "end"),
]
for i, (n, v, m, pl, kind) in enumerate(rows):
    y = LY + 66 + i * 34
    c, f = [(GREEN, "#e3f2e3"), (BLUE, "#e3ecfa"), ("#444", "#ffffff")][pl]
    if kind == "ctx":
        f = "#f2f2f2"
    rect(LX + 70, y, 556, 28, c, f, sw=1.2, rx=4)
    text(LX + 60, y + 19, n, 12.5, "#555", "end", mono=True)
    text(LX + 82, y + 19, v, 13, "#000", mono=True,
         bold=kind in ("ctl", "ptr", "mv", "end"))
    text(LX + 172, y + 19, m, 12, "#888" if kind == "ctx" else "#333")
    if kind == "mv":
        rect(LX + 596, y + 5, 24, 18, ORANGE, "#fff3e0", sw=1.2, rx=3)
        text(LX + 608, y + 18, "移", 11, ORANGE, "middle", True)
# plane brackets
for (a, b, label, c) in ((0, 6, "平面0桌面", GREEN), (7, 13, "平面1光标", BLUE)):
    y0, y1 = LY + 66 + a * 34, LY + 66 + b * 34 + 28
    out.append(f'<polyline points="{LX + 22},{y0} {LX + 14},{y0} {LX + 14},{y1} {LX + 22},{y1}" '
               f'fill="none" stroke="{c}" stroke-width="2"/>')
    for j, ch in enumerate(label):
        text(LX + 8, (y0 + y1) / 2 - 20 + j * 16, ch, 13, c, "middle", True)
text(LX + 320, LY + 590, "字 47 空闲；字 48..62 是 list 1（同样两个平面，字 52 = c6384000）",
     12, "#555", "middle")

# ------------------------------------------------------------ registers
RX = 710
rect(RX, 90, 300, 150, PURPLE, "#efe6f8", sw=2)
text(RX + 150, 114, "HVS 寄存器（DMA 写）", 14.5, PURPLE, "middle", True)
text(RX + 18, 142, "DISPLIST1 = 32  ⇄  48", 13.5, "#000", mono=True, bold=True)
text(RX + 18, 166, "翻页 / 增删平面：先在另一张", 12, "#333")
text(RX + 18, 184, "list 建好，再切这一个字，", 12, "#333")
text(RX + 18, 202, "HVS 下一帧开始才换过去", 12, "#333")
text(RX + 18, 226, "DISPCTRL1：通道 1 · 1280×720", 12, "#555")
arrow([(RX, 150), (LX + 640 + 4, 150)], PURPLE, 2.2)

# DDR sources
rect(RX, 270, 300, 300, GREY, "#ffffff")
text(RX + 150, 294, "DDR（像素数据，HVS 自己读）", 14, "#444", "middle", True)
rect(RX + 16, 308, 268, 70, GREEN, "#eef7ee")
text(RX + 26, 330, "buf 0  PA 0x06000000", 12.5, "#222", mono=True)
text(RX + 26, 350, "1280×720 XRGB · 字 36 指这里", 11.5, "#555")
text(RX + 26, 368, "（buf 1 = 0x06384000，给 list 1）", 11.5, "#555")
rect(RX + 16, 392, 268, 80, BLUE, "#eef3fb")
text(RX + 26, 414, "光标页 cursor_pa（16 KiB）", 12.5, "#222")
text(RX + 26, 434, f"win32k 的 {CW}×{CH} 箭头，预乘 ARGB", 11.5, "#555")
text(RX + 26, 452, "透明处 α=0，HVS 逐像素混合", 11.5, "#555")
text(RX + 150, 500, "HVS 按每个平面的指针 + 跨度", 12, "#333", "middle")
text(RX + 150, 518, "取它在当前行的那一段像素", 12, "#333", "middle")
text(RX + 150, 548, "ARM 只管 list 里的字，不搬像素", 12, GREEN, "middle", True)
arrow([(LX + 640, LY + 66 + 4 * 34 + 14), (RX + 16, 340)], GREEN, 1.8)
arrow([(LX + 640, LY + 66 + 11 * 34 + 14), (RX + 16, 430)], BLUE, 1.8)

# ------------------------------------------------------------ screen
SX, SY, SW = 1050, 90, 520
SH = SW * 720 // 1280
text(SX + SW / 2, SY - 2, "HVS 通道 1 合成结果 → FIFO 1 → PV2 → HDMI", 14, PURPLE, "middle", True)
rect(SX, SY + 8, SW, SH, "#333", "#cfe3f7", sw=2, rx=2)
text(SX + 10, SY + 28, "plane 0：桌面（buf 0 全帧）", 12, GREEN, bold=True)
# a couple of windows on the desktop
rect(SX + 40, SY + 50, 200, 120, "#666", "#ffffff", 1, 2)
rect(SX + 40, SY + 50, 200, 18, "#666", "#3b6db3", 1, 2)
rect(SX + 280, SY + 90, 190, 150, "#666", "#ffffff", 1, 2)
rect(SX + 280, SY + 90, 190, 18, "#666", "#3b6db3", 1, 2)
text(SX + 375, SY + 170, "camview 窗口", 11, "#555", "middle")
text(SX + 375, SY + 186, "（也在 plane 0 里）", 11, "#555", "middle")
# cursor at 640,360
px, py = SX + CX * SW / 1280, SY + 8 + CY * SH / 720
out.append(f'<polygon points="{px},{py} {px},{py + 19} {px + 5},{py + 14} '
           f'{px + 8},{py + 21} {px + 11},{py + 19} {px + 8},{py + 13} {px + 13},{py + 13}" '
           f'fill="#fff" stroke="#000" stroke-width="1.2"/>')
rect(px - 3, py - 3, 19, 27, BLUE, "none", 1.5, 2, dash="3 2")
arrow([(px - 60, py + 62), (px - 4, py + 20)], BLUE, 1.6)
text(px - 64, py + 76, f"plane 1：光标 {CW}×{CH} @ ({CX},{CY})", 12, BLUE, "middle", True)
# line scan
ly = SY + 8 + (CY + 8) * SH / 720
out.append(f'<line x1="{SX}" y1="{ly}" x2="{SX + SW}" y2="{ly}" stroke="{RED}" '
           f'stroke-width="1.6" stroke-dasharray="6 3"/>')
text(SX + SW + 4, ly + 4, "行 y", 11, RED)

rect(SX, SY + SH + 30, SW, 196, RED, "#fff7f7", sw=1.5)
text(SX + SW / 2, SY + SH + 52, "HVS 合成一行（例如 y = 368）", 14, RED, "middle", True)
for i, l in enumerate([
        "① 从 DISPLIST1=32 开始，读 plane 0 的 7 个字",
        "   y 在 0..719 内 → 从 buf 0 取这一行 1280 个像素，铺底",
        "② 读字 39 的 plane 1：y 在 360..378 内",
        "   → 从光标页取这一行 12 个像素，按 α 叠在 x=640..651",
        "③ 读到字 46 END，这一行完成，送 FIFO 1",
        "不在光标那 19 行时，plane 1 这一行什么都不贡献",
        "上下文字 35/37/42/44 = HVS 记录每个平面读到哪"]):
    text(SX + 18, SY + SH + 78 + i * 20, l, 12, "#333")

# ------------------------------------------------------------ update rules
UY = 720
text(W / 2, UY, "什么时候写哪些字（全部经 DMA 通道 5：bcm2835_dma_store，同步，控制字最后）",
     17, "#111", "middle", True)


def card(x, w, title, color, fill, lines):
    rect(x, UY + 16, w, 290, color, fill, sw=2, rx=10)
    text(x + w / 2, UY + 42, title, 15, color, "middle", True)
    for i, l in enumerate(lines):
        bold = l.startswith("#")
        text(x + 18, UY + 70 + i * 22, l.lstrip("#"), 12.5,
             color if bold else "#222", bold=bold)


card(30, 500, "① 光标移动（最常见）", ORANGE, "#fff8f0", [
    "#cursor_apply_locked()，光标已在屏上",
    "只改当前在扫描的那张 list，原地改 4 个字：",
    "  字 40、41（pos0、pos2）：一次 dl_wn 写 2 个字",
    "  字 43（指针）、字 45（跨度）：各一次 dl_w",
    "#不写",
    "  控制字 39、上下文字 42/44、END",
    "#生效",
    "  HVS 下一帧开始重新读这些字",
    "  不用切 DISPLIST1，不用重画桌面",
    "  移出屏幕边：像 Linux 一样裁剪 → 改指针/宽高"])
card(550, 500, "② 光标出现 / 消失（list 结构变了）", BLUE, "#f3f7fd", [
    "#commit_locked()",
    "在另一张 list（如字 48）按平面表重建：",
    "  先写各平面的非控制字，再从后往前写控制字",
    "  有光标：桌面 7 字 + 光标 7 字 + END",
    "  没光标：桌面 7 字 + END（字 55）",
    "然后写 DISPLIST1 = 48，等一帧，act 换过去",
    "#串口",
    "  vc4-native: cursor plane on: new list,",
    "  DISPLIST1 switch（前 4 次打印）"])
card(1070, 500, "③ 翻页（win32k 每帧）", GREEN, "#f4faf4", [
    "#commit_locked(slot)",
    "在另一张 list 重建：字 36/52 指向新前缓冲",
    "  buf 0 = c6000000，buf 1 = c6384000",
    "  光标平面原样带过去（位置是平面表里的）",
    "写 DISPLIST1 切过去，等 vblank",
    "#确认",
    "  DISPLACT1 落在新 list 里才算完成",
    "  没落进去就再等，最多 3 帧（2353a46）",
    "  否则 win32k 会退回直接画前缓冲 → 撕裂"])

text(W / 2, H - 16, "相关提交：5e066d4 平面表 + list 双缓冲 · 9aa46a3 HVS 写走 DMA 通道 5 · "
     "2353a46 翻页确认多等几帧 · 源码 kernel/drivers/gpu/drm/vc4/vc4_native.c",
     12, "#555", "middle")

svg = (f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" '
       f'viewBox="0 0 {W} {H}" font-family="{FONT}" font-size="13">'
       '<defs><marker id="ar" viewBox="0 0 10 10" refX="9" refY="5" '
       'markerWidth="7" markerHeight="7" orient="auto-start-reverse">'
       '<path d="M0,0 L10,5 L0,10 z" fill="context-stroke"/></marker></defs>'
       + "\n".join(out) + "</svg>\n")
open(sys.argv[1] if len(sys.argv) > 1 else "hvs-cursor-list.svg", "w").write(svg)
