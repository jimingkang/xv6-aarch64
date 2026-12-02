#!/usr/bin/env python3
"""Replace only the right-hand "显示输出" panel of the IMX219 architecture
diagram with the HVS internals: dlist switching under start.elf and
vpu-boot, whether fb0 is still scanned, and fb0 slot vs dlist entry.

Everything outside the panel (header, step bar, the whole camera side,
the CAMDMA→camview arrow 13 and the footer) is copied byte for byte from
the base SVG; only the panel's own elements are regenerated.

  python3 doc/svg/gen_imx219_display_hvs.py base.svg out.svg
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


# Panel frame and title
rect(1650, 150, 735, 905, OR, "#fff8f1", 1.6, 12)
text(1668, 174, "显示输出", 16, OR, bold=True)
text(1750, 174, "HVS 内部：slot（像素）≠ dlist 项目（描述）；翻页只改项目里的指针字",
     11.5, "#555")

# Row A: producers
box(1670, 200, 300, 62, "camview 采集线程", [
    "去马赛克 → 320×240/640×480 RGB"], OR)
box(2040, 200, 325, 62, "win32k 合成 → 后缓冲 slot", [
    "drm_client_flip(slot) 翻页"], OR, mono=())
path("M1970,231 L2038,231", OR, 2.2)
badge(2004, 219, "14")

# Row B: DDR pixel buffers (slots)
rect(1670, 278, 695, 118, TEAL, "#f4fbfb", 1.4)
text(1684, 298, "DDR 里的像素缓冲 = slot（win32k/camview 往里画）", 13, TEAL, bold=True)
box(1684, 308, 215, 78, "slot 0 = buf0", [
    "pa 0x06000000", "1280×720×4 ≈ 3.5 MiB"], TEAL, "#e6f6f7", mono=(0,))
box(1912, 308, 215, 78, "slot 1 = buf1", [
    "pa 0x06384000", "= base + 1 × frame_bytes"], TEAL, "#e6f6f7", mono=(0,))
box(2140, 308, 212, 78, "固件 fb0（VC 内存）", [
    "640×480 · 固件分配", "接管后不再被扫描"], GRAY, "#f3f4f6")
path("M2205,262 L2205,276 L2020,276 L2020,306", OR, 1.6, "4 3")
text(2212, 274, "画进后缓冲", 10.5, OR)

# Row C: HVS internals
rect(1670, 410, 695, 352, "#6d3aa6", "#fbf9fe", 1.6)
text(1684, 432, "HVS 内部（display-list SRAM 4096 字 + DISPLIST 寄存器）", 13.5,
     "#6d3aa6", bold=True)
# registers
rect(1684, 444, 156, 92, "#6d3aa6", "#f3ecfb")
text(1762, 464, "寄存器", 12.5, "#6d3aa6", "middle", True)
text(1694, 484, "DISPLIST0 = 0", 11, "#333", mono=True)
text(1694, 502, "DISPLIST1 = 起始字", 11, "#6d3aa6", bold=True, mono=True)
text(1694, 520, "DISPLIST2 = 0", 11, "#333", mono=True)
# per-frame walk
text(1684, 558, "HVS 每帧：", 12, "#6d3aa6", bold=True)
for i, s in enumerate(["① 帧开始锁存 DISPLIST1", "② 按控制字长度逐项解释",
                       "③ +4 指针 → DMA 取像素", "④ 自己写回 ctx 字",
                       "⑤ 遇 END 结束本帧"]):
    text(1690, 580 + i * 20, s, 11.5, "#333")
# dlist entry anatomy
EX, EY, EH = 1856, 444, 25
text(EX + 98, EY - 4 + 0, "", 1)
words = [("+0", "ctl 控制/格式", "#e3f2e3", GREEN),
         ("+1", "pos 位置/α", "#e3f2e3", GREEN),
         ("+2", "size 1280×720", "#e3f2e3", GREEN),
         ("+3", "ctx（HVS 写）", "#eef0f2", GRAY),
         ("+4", "PTR → slot", "#fde0e0", RED),
         ("+5", "ptr ctx（HVS 写）", "#eef0f2", GRAY),
         ("+6", "pitch 5120", "#e3f2e3", GREEN),
         ("+7", "END / 光标平面", "#fdeaea", RED)]
for i, (o, n, f, c) in enumerate(words):
    y = EY + i * EH
    rect(EX, y, 196, EH - 3, c, f, 1.2, 3)
    text(EX + 8, y + 16, o, 11, c, bold=True, mono=True)
    text(EX + 40, y + 16, n, 11.5, "#333", bold=(o == "+4"))
text(EX + 98, EY + 8 * EH + 16, "一个 dlist 项目 ≈ 8 字（28 B），不含像素", 11, "#6d3aa6",
     "middle", True)
# ptr -> slots
path(f"M{EX},{EY + 4 * EH + 11} L{EX - 10},{EY + 4 * EH + 11} "
     f"L{EX - 10},400 L1790,400 L1790,388", RED, 2)
path(f"M{EX + 196},{EY + 4 * EH + 11} L{EX + 208},{EY + 4 * EH + 11} "
     f"L{EX + 208},400 L2020,400 L2020,388", RED, 2, "6 4")
text(EX + 98, 405 - 0, "", 1)
text(EX + 98, EY + 8 * EH + 34, "红线：翻页时 +4 从 slot 0 改指 slot 1", 11, RED,
     "middle", True)
# mode cards
box(2078, 444, 276, 150, "官方 start.elf（轻接管）", [
    "固件 list 0x664 / 0x994",
    "固件约 10 次/s 切 DISPLIST1",
    "我们的 list 0xFD0 / 0xFE0",
    "vblank：抢回 + 镜像进固件 list",
    "vc4fwlists=1：只改固件 list 的 +4"], GRAY, "#f3f4f6")
box(2078, 604, 276, 150, "vpu-boot（默认）", [
    "display_vpu.py 写一次 list 0",
    "DISPLIST1 = 0，之后没人切换",
    "翻页：tag 0x48020 → VPU 改 +4",
    "等 vsync，写完再等一次（ded3e47）",
    "没有固件在旁边改 → 背景不闪"], TEAL, "#e6f6f7")

# Row D: scanout chain
box(1670, 774, 160, 58, "HVS 通道 1", ["合成一行行像素"], RED, "#fde0e0")
box(1860, 774, 140, 58, "COB FIFO1", ["约 4.8 行"], RED, "#fde0e0")
box(2030, 774, 150, 58, "Pixel Valve 2", ["720p 时序 · IRQ 42"], RED,
    "#fde0e0")
box(2210, 774, 155, 58, "HDMI → 显示器", ["1280×720@60"], RED, "#fde0e0")
path("M1830,803 L1858,803", RED, 2.6)
path("M2000,803 L2028,803", RED, 2.6)
path("M2180,803 L2208,803", RED, 2.6)
badge(1845, 788, "16")
badge(2195, 788, "17")
path("M1750,762 L1750,772", "#6d3aa6", 1.6)
text(1670, 850, "HVS 比 PV2 超前几行：PV2 进前廊时 HVS 已锁存下一帧的指针 → 前廊写的指针晚一帧生效，"
     "所以翻页写完要再等一次 vsync", 11, RED, bold=True)

# Row E: tables
def table(x, y, w, title, cols, rows, color, cw):
    rect(x, y, w, 186, color, "#ffffff", 1.4)
    text(x + 12, y + 20, title, 13, color, bold=True)
    cx = x + 12
    for j, c in enumerate(cols):
        text(cx, y + 42, c, 11.5, color, bold=True)
        cx += cw[j]
    for i, r in enumerate(rows):
        cx = x + 12
        yy = y + 64 + i * 24
        line_y = yy - 15
        out.append(f'<line x1="{x + 8}" y1="{line_y}" x2="{x + w - 8}" '
                   f'y2="{line_y}" stroke="#e1e4e8" stroke-width="1"/>')
        for j, c in enumerate(r):
            text(cx, yy, c, 11, "#333", bold=(j == 0))
            cx += cw[j]

table(1670, 862, 330, "slot 与 dlist 项目的区别", ["", "slot（buf0/1）", "dlist 项目"],
      [("在哪", "DDR（buddy）", "HVS SRAM"),
       ("多大", "≈3.5 MiB", "≈8 字 / 28 B"),
       ("装什么", "像素", "格式/尺寸/位置/指针"),
       ("谁写", "win32k、camview", "内核或 VPU"),
       ("翻页", "被选中的那块", "只改 +4 指针字")],
      TEAL, [58, 118, 140])
table(2012, 862, 353, "fb0 还在用吗？", ["启动方式", "被 HVS 扫描？", "/dev/fb0 映射"],
      [("start.elf vc4native=0", "是（640×480 放大）", "固件 fb0"),
       ("start.elf 轻接管", "否（仍分配着）", "buddy buf0/1"),
       ("vpu-boot", "否（VPU fb 仅开机）", "buddy buf0/1"),
       ("", "", ""),
       ("结论：接管后 fb0 只是旧内存，", "", ""),],
      GRAY, [128, 118, 100])
text(2024, 1036, "画面都来自 buddy 的两个 slot", 11, GRAY, bold=True)
new = L[:start] + out + keep_inside + L[end:]
open(dst, "w", encoding="utf-8").write("\n".join(new))
