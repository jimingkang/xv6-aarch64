#!/usr/bin/env python3
"""Replace only the right-hand "显示输出" panel of the IMX219 architecture
diagram with vc4_native under vpu-boot (vpunative=1): the ARM builds two
display lists (desktop + hardware cursor) and writes every HVS word through
DMA channel 5; page flip / cursor appear / cursor move, word by word.

Everything outside the panel (header, step bar, the whole camera side,
the CAMDMA→camview arrow 13 and the footer) is copied byte for byte from
the base SVG; only the panel's own elements are regenerated.

  python3 doc/svg/gen_imx219_display_native.py base.svg out.svg
"""
import sys

base, dst = sys.argv[1], sys.argv[2]
L = open(base, encoding="utf-8").read().split("\n")
start = next(i for i, l in enumerate(L) if 'x="1650" y="150"' in l)
end = next(i for i, l in enumerate(L) if l.startswith('<text x="40" y="1060"'))
keep_inside = [l for l in L[start:end]
               if 'd="M1610,268' in l or 'cx="1640" cy="252"' in l or
               ('x="1640" y="255.6"' in l)]          # arrow 13 from CAMDMA

MONO = "Menlo,'SF Mono',Consolas,'DejaVu Sans Mono',monospace"
OR, TEAL, RED, GREEN, GRAY, PURPLE = ("#e65100", "#00838f", "#c62828",
                                      "#2e7d32", "#57606a", "#6e40c9")
out = []


def esc(s):
    return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def text(x, y, s, size=12, fill="#333", anchor="start", bold=False,
         mono=False, extra=""):
    fam = f' font-family="{MONO}"' if mono else ""
    w = "bold" if bold else "normal"
    out.append(f'<text x="{x}" y="{y}" font-size="{size}" fill="{fill}" '
               f'text-anchor="{anchor}" font-weight="{w}"{fam}{extra}>'
               f'{esc(s)}</text>')


def rect(x, y, w, h, stroke, fill="#fff", sw=1.6, rx=9, dash=None):
    d = f' stroke-dasharray="{dash}"' if dash else ""
    out.append(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="{rx}" '
               f'fill="{fill}" fill-opacity="1" stroke="{stroke}" '
               f'stroke-width="{sw}"{d}/>')


def path(d, color, sw=1.8, dash=None, arrow=True):
    a = ' marker-end="url(#ar)"' if arrow else ""
    ds = f' stroke-dasharray="{dash}"' if dash else ""
    out.append(f'<path d="{d}" fill="none" stroke="{color}" '
               f'stroke-width="{sw}"{ds}{a}/>')


def badge(x, y, n, color=OR):
    out.append(f'<circle cx="{x}" cy="{y}" r="9.5" fill="{color}"/>')
    text(x, y + 3.6, n, 9.5, "#fff", "middle", True)


def box(x, y, w, h, title, lines, color, fill="#fff", mono=()):
    rect(x, y, w, h, color, fill)
    text(x + w / 2, y + 22, title, 14.5, color, "middle", True)
    for i, s in enumerate(lines):
        text(x + w / 2, y + 42 + i * 17, s, 11.5 if i in mono else 12,
             "#3b3b3b" if i in mono else "#333", "middle", mono=i in mono)



BLUE, PUR = "#1f5fae", "#6d3aa6"
# ------------------------------------------------------------ frame
rect(1650, 150, 735, 905, OR, "#fff8f1", 1.6, 12)
text(1668, 174, "显示输出", 16, OR, bold=True)
text(1750, 174, "vpu-boot + vpunative=1：vc4_native 自己建 list，所有 HVS 写经 DMA 通道 5（CPU 直接写会卡死）",
     11, "#555")

# ------------------------------------------------------------ row A producers
box(1670, 192, 220, 58, "camview 采集线程", ["去马赛克 → RGB 窗口"], OR)
box(1960, 192, 200, 58, "win32k 合成", ["后缓冲 slot N → flip(N)"], OR)
box(2190, 192, 180, 58, "鼠标（USB HID）", ["dx,dy → cursor_move"], BLUE, "#eef3fb")
path("M1890,221 L1958,221", OR, 2.2)
badge(1924, 210, "14")
path("M2190,221 L2162,221", BLUE, 1.8)

# ------------------------------------------------------------ row B DDR
rect(1670, 262, 700, 92, TEAL, "#f4fbfb", 1.4)
text(1684, 280, "DDR（像素，HVS 自己读）", 12.5, TEAL, bold=True)
for i, (t, a, b) in enumerate([("slot 0 = buf 0", "pa 0x06000000", "总线 c6000000"),
                               ("slot 1 = buf 1", "pa 0x06384000", "总线 c6384000"),
                               ("光标页（16 KiB）", "12×19 预乘 ARGB", "cursor_pa")]):
    x = 1684 + i * 228
    c = BLUE if i == 2 else TEAL
    rect(x, 288, 214, 58, c, "#e6f6f7" if i < 2 else "#eef3fb", 1.3, 6)
    text(x + 107, 306, t, 12.5, c, "middle", True)
    text(x + 107, 323, a, 11, "#333", "middle", mono=True)
    text(x + 107, 339, b, 11, "#555", "middle", mono=True)
path("M2060,250 L2060,262", OR, 1.6, "4 3")

# ------------------------------------------------------------ row C vc4_native + DMA
rect(1670, 366, 470, 96, PUR, "#fff3e6", 1.6)
text(1684, 386, "vc4_native（ARM 内核）", 13, OR, bold=True)
for i, s in enumerate(["平面表 planes[]：桌面 / 光标（/ 将来 camera）",
                       "plane_words() → 每平面 7 字；build_list() → 一张 list",
                       "commit_locked()：写另一张 list → 切 DISPLIST1 → 等 vblank",
                       "cursor_apply_locked()：光标移动只改 4 个字"]):
    text(1684, 405 + i * 17, s, 11, "#333")
rect(2160, 366, 210, 96, TEAL, "#e6f6f7", 1.8)
text(2265, 386, "DMA 通道 5", 13, TEAL, "middle", True)
for i, s in enumerate(["bcm2835_dma_store()", "1..256 连续字 · 同步", "≤2 ms · 可在中断里用",
                       "CPU str 写 HVS ✗ 卡死"]):
    text(2265, 405 + i * 17, s, 11, RED if "✗" in s else "#333", "middle",
         mono=(i == 0))
path("M2140,414 L2158,414", TEAL, 2.2)
path("M2265,462 L2265,476", TEAL, 2.4)
text(2275, 474, "写字 / 写 DISPLIST1", 10.5, TEAL, bold=True)

# ------------------------------------------------------------ row D HVS
HX, HY, HW, HH = 1670, 482, 700, 384
rect(HX, HY, HW, HH, PUR, "#fbf9fe", 1.6)
text(HX + 14, HY + 20, "HVS（0x7E400000）：DISPLIST1 选哪张 list · dlist SRAM 4096 字", 13, PUR, bold=True)
# registers
rect(HX + 14, HY + 30, 150, 74, PUR, "#f3ecfb")
text(HX + 22, HY + 48, "DISPLIST0 = 0", 10.5, GRAY, mono=True)
text(HX + 22, HY + 66, "DISPLIST1 = 32⇄48", 10.5, PUR, bold=True, mono=True)
text(HX + 22, HY + 84, "DISPLIST2 = 0", 10.5, GRAY, mono=True)
text(HX + 22, HY + 99, "每帧开始锁存", 10, "#555")
# SRAM map bar
BX, BW, BY = HX + 180, 505, HY + 36
def mx(w): return BX + w * BW / 64           # first 64 words, zoomed
rect(BX, BY, BW, 24, "#c5ced7", "#eef2f6", 1, 3)
for a, b, c, f, lab in ((0, 8, GRAY, "#e6e6e6", "0–7 旧"),
                        (32, 47, GREEN, "#cfeccf", "32–46 list 0"),
                        (48, 63, BLUE, "#d6e4f7", "48–62 list 1")):
    rect(mx(a), BY, mx(b) - mx(a), 24, c, f, 1.4, 2)
    text((mx(a) + mx(b)) / 2, BY + 16, lab, 10, c, "middle", True)
for w in (0, 8, 32, 48, 63):
    text(mx(w), BY + 36, str(w), 9.5, GRAY, "middle", mono=True)
text(BX + BW, BY + 50, "SRAM 前 64 字放大；63 以后到 4095 空闲", 10, GRAY, "end")
text(BX, BY + 50, "0–7 VPU 旧表（不再读）· 8–31 上电随机值", 10, GRAY)

# two lists side by side
def lst(x, y, base, ptr, color, fill, title, active):
    rect(x, y, 330, 222, color, fill, 2 if active else 1.3, 6,
         None if active else "5 3")
    text(x + 10, y + 17, title, 11.5, color, bold=True)
    rows = [(0, "47007817", "桌面 ctl", GREEN, False),
            (1, "ff000000", "pos x0 y0", GREEN, False),
            (2, "42d00500", "720×1280", GREEN, False),
            (3, "c0c0c0c0", "ctx", GRAY, False),
            (4, ptr, "→ slot", RED, True),
            (5, "c0c0c0c0", "ctx", GRAY, False),
            (6, "00001400", "pitch", GREEN, False),
            (7, "47006017", "光标 ctl", BLUE, False),
            (8, "ff168280", "x640,y360", ORANGE_, True),
            (9, "2013000c", "19×12 α", ORANGE_, True),
            (10, "c0c0c0c0", "ctx", GRAY, False),
            (11, "c0xxxxxx", "→ 光标页", ORANGE_, True),
            (12, "c0c0c0c0", "ctx", GRAY, False),
            (13, "00000030", "pitch 48", ORANGE_, True),
            (14, "80000000", "END", "#444", False)]
    for i, (o, v, m, c, hl) in enumerate(rows):
        col, row = divmod(i, 8)
        xx, yy = x + 8 + col * 162, y + 26 + row * 24
        rect(xx, yy, 156, 21, c, "#ffffff" if not hl else "#fff3e0" if c == ORANGE_ else "#fde0e0", 1, 3)
        text(xx + 4, yy + 15, str(base + o), 9.5, "#666", mono=True)
        text(xx + 26, yy + 15, v, 10, "#000", mono=True, bold=hl)
        text(xx + 92, yy + 15, m, 9.5, "#333")
    text(x + 172, y + 26 + 7 * 24 + 15, "", 1)
ORANGE_ = "#e65100"
lst(HX + 14, HY + 112, 32, "c6000000", GREEN, "#f3faf3",
    "list 0（字 32–46）· DISPLIST1=32 时在显示", True)
lst(HX + 356, HY + 112, 48, "c6384000", BLUE, "#f4f8fd",
    "list 1（字 48–62）· 这时空闲，下次在这里建", False)
text(HX + 14, HY + 352, "桌面 7 字 + 光标 7 字 + END；指针字跟着当时要显示的 slot（list 与 slot 不固定对应）",
     10.5, "#333")
text(HX + 14, HY + 372, "HVS 每一行：从 DISPLIST1 走到 END，桌面铺底 → 光标那 19 行按 α 叠 12 像素 → 送 FIFO 1（不写回内存）",
     10.5, PUR, bold=True)
path(f"M{HX + 90},{HY + 104} L{HX + 90},{HY + 110}", PUR, 1.6)
badge(HX + 690, HY + 10, "16", PUR)

# ------------------------------------------------------------ row E output chain
EY = 874
for i, (t, s, c) in enumerate([("HVS 通道 1", "逐行合成", PUR), ("FIFO 1", "", PUR),
                                ("Pixel Valve 2", "1280×720 · IRQ 42", BLUE),
                                ("HDMI → 显示器", "720p60", BLUE)]):
    x = 1670 + i * 178
    rect(x, EY, 160, 40, c, "#f3ecfb" if c == PUR else "#eef3fb", 1.6, 6)
    text(x + 80, EY + 17, t, 12, c, "middle", True)
    text(x + 80, EY + 33, s, 10, "#555", "middle")
    if i < 3:
        path(f"M{x + 160},{EY + 20} L{x + 176},{EY + 20}", "#555", 1.8)
badge(2250, EY - 6, "17", BLUE)
path("M2034,914 L2034,926 L2120,926", GREEN, 1.4, "3 3", arrow=False)
text(2124, 930, "VFP 中断 → vblank：唤醒翻页 · 检查 DISPLACT1", 10.5, GREEN, bold=True)

# ------------------------------------------------------------ row F update cases
FY = 938
cards = [("翻页（每帧）", GREEN, ["写另一张 list 的 15 字", "（指针=新前缓冲）",
                                "→ DISPLIST1 切过去", "→ 等 vblank，DISPLACT1",
                                "落在新表才算完成（≤3 帧）"]),
         ("光标出现 / 消失", BLUE, ["表结构变了：", "另一张 list 重建",
                                   "（有光标 15 字 / 无 8 字）", "→ 切 DISPLIST1",
                                   "串口：cursor plane on"]),
         ("光标移动（最常见）", "#e65100", ["只改正在显示那张 list：", "字 40,41 位置/尺寸（一次 dl_wn）",
                                       "字 43 指针、45 跨度（list 1: 56..61）", "不切表、不写 ctl/ctx",
                                       "下一帧生效，桌面不重画"])]
for i, (t, c, ls) in enumerate(cards):
    x = 1670 + i * 236
    rect(x, FY, 224, 120, c, "#ffffff", 1.6, 8)
    text(x + 112, FY + 18, t, 12.5, c, "middle", True)
    for k, l in enumerate(ls):
        text(x + 12, FY + 38 + k * 17, l, 10.8, "#333")

new = L[:start] + out + keep_inside + L[end:]
open(dst, "w", encoding="utf-8").write("\n".join(new))
