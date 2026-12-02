#!/usr/bin/env python3
"""Replace only the right-hand "显示输出" panel of the IMX219 architecture
diagram with the start.elf light-takeover display path.

Everything outside the panel (header, step bar, the whole camera side,
the CAMDMA→camview arrow 13 and the footer) is copied byte for byte from
the base SVG; only the panel's own elements are regenerated.

  python3 doc/svg/gen_imx219_display_right.py base.svg out.svg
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
text(1750, 174, "官方 start.elf 下的轻接管（vc4native=3，默认）：固件仍管时钟/PV2/HDMI，"
     "ARM 只换 dlist", 11.5, "#555")

# Row 1: camview -> win32k
box(1670, 205, 300, 88, "camview 采集线程", [
    "mmap 读 CAMDMA 槽 · read 帧头", "camproc_rgb_raw()",
    "去马赛克 · 白平衡 · AE"], OR, mono=(1,))
box(2040, 205, 325, 88, "win32k.c 合成", [
    "窗口树按 Z 序合成到后缓冲", "drm_client_flip()",
    "→ vc4_native_page_flip(slot)"], OR, mono=(1, 2))
path("M1970,249 L2038,249", OR, 2.2)
badge(2004, 237, "14")
text(2004, 270, "W32_GDI", 10.5, PURPLE, "middle", mono=True)

# Row 2: buddy buffers and the page flip
box(1670, 312, 300, 104, "buddy 8 MiB（order 11）", [
    "buf0 pa 0x06000000（总线 0xC6000000）",
    "buf1 pa 0x06384000（总线 0xC6384000）",
    "XRGB8888 1280×720 · pitch 5120",
    "前/后缓冲每次翻页交换"], TEAL, "#e6f6f7", mono=(0, 1))
rect(2040, 312, 325, 104, OR)
text(2202, 334, "page_flip：只改指针字", 14.5, OR, "middle", True)
for i, s in enumerate(["A  want_list = list0 / list1",
                       "B  固件 list 的 +4 ← 新前缓冲（mirror_ptrs）",
                       "C  写 DISPLIST1 = want_list",
                       "D  睡到 PV2 VFP 中断 IRQ 42"]):
    text(2052, 354 + i * 17, s, 11.5, "#333")
path("M2040,370 L1972,370", OR, 2.2)
badge(2006, 358, "15")
text(2006, 392, "写后缓冲", 10.5, OR, "middle")

# Row 3: dlist SRAM map, to scale
rect(1670, 434, 695, 168, "#6d3aa6", "#fbf9fe")
text(1684, 456, "HVS dlist SRAM（4096 字；DISPLIST1 存的是字下标）", 14, "#6d3aa6",
     bold=True)
BX, BW = 1690, 655


def mx(w):
    return BX + w * BW / 4096


rect(BX, 486, BW, 30, "#c5ced7", "#eef2f6", 1, 4)
rect(mx(0), 486, mx(32) - mx(0) + 2, 30, GRAY, "#dde3e9", 1, 2)
for w0, lab in ((0x664, "0x664"), (0x994, "0x994")):
    rect(mx(w0), 486, 10, 30, OR, "#fff2e2", 1.4, 2)
    text(mx(w0) + 5, 480, "固件 list " + lab, 11, OR, "middle", True)
rect(mx(32), 486, 9, 30, RED, "#fde0e0", 1.8, 2)
rect(mx(0xFD0), 486, 9, 30, GREEN, "#bfe3c7", 1.8, 2)
text(mx(0), 530, "0", 10, GRAY, "middle", mono=True)
text(mx(2048), 530, "2048", 10, GRAY, "middle", mono=True)
text(BX, 546, "✗ 旧：list 32 / 48", 11.5, RED, bold=True)
text(BX, 562, "采样：固件在写 0xa..0x73", 11, RED)
text(BX + BW, 546, "新：0xFD0 / 0xFE0（3f9ac7f 采样自动选）", 11.5, GREEN, "end", True)
text(BX + BW, 562, "板上已选中；vc4dlbase=0xNNN 可指定", 11, GREEN, "end")
text(1684, 588, "每张 list 15 字：+0 控制 · +1 位置 · +2 尺寸 · +3 ctx · +4 像素指针 → buf0/buf1 · "
     "+5 ctx · +6 pitch · +7 光标/END（ctx=HVS 自写）", 10.5, "#333")
path("M1820,416 L1820,432", TEAL, 1.6, "4 3")

# Row 4: who writes DISPLIST1
box(1670, 620, 215, 96, "start.elf（VPU）", [
    "约每秒 10 次把 DISPLIST1", "切到 0x664 / 0x994",
    "还在写低地址 dlist 字"], GRAY, "#f3f4f6")
rect(1925, 632, 205, 72, "#6d3aa6", "#f3ecfb")
text(2027, 656, "DISPLIST1", 14.5, "#6d3aa6", "middle", True, mono=True)
text(2027, 676, "帧开始锁存：本帧从哪张", 11.5, "#333", "middle")
text(2027, 693, "list 开始解释", 11.5, "#333", "middle")
box(2170, 620, 195, 96, "vblank IRQ 42", [
    "抢回 DISPLIST1", "复核/修复自有 list",
    "镜像进固件 list（不写 ctx）"], TEAL, "#e6f6f7")
path("M1885,668 L1923,668", GRAY, 2.2, "6 4")
path("M2170,668 L2132,668", TEAL, 2.2)
path("M2027,602 L2027,630", "#6d3aa6", 1.6, "4 3")

# Row 5: scanout chain
box(1670, 736, 200, 62, "HVS 通道 1", ["读 list → DMA 取像素"], RED,
    "#fde0e0")
box(1905, 736, 200, 62, "Pixel Valve 2", ["1280×720@60 · VFP → IRQ 42"],
    RED, "#fde0e0")
box(2140, 736, 225, 62, "HDMI → 显示器", ["时钟/PHY 仍由 start.elf 维持"], RED,
    "#fde0e0")
path("M2027,704 L2027,720 L1770,720 L1770,734", RED, 2.4)
badge(1745, 722, "16")
path("M1870,767 L1903,767", RED, 3)
path("M2105,767 L2138,767", RED, 3)
badge(1887, 751, "17")

# Row 6: three flicker causes
text(1668, 826, "闪烁的三个成因与修复（HVS 每帧可能从四张 list 之一进入，四张都必须完整、"
     "且指向同一前缓冲）", 12, RED, bold=True)
cases = [
    ("① 固件切回自己的 list", RED, "#fdeaea",
     ["0x664/0x994 仍指 fb0", "→ 整帧闪回 640×480", "修复：vblank 把我们的", "list 镜像进固件 list"],
     "✓ 6b8994b 板测不闪"),
    ("② 镜像时机", OR, "#fff2e2",
     ["只在 vblank 镜像：滞后", "99cd7e0 翻页整表重写：撕裂", "修复：翻页只改 +4 指针",
      "整表镜像只在 vblank"],
     "✓ 9ac5ddc 整帧闪消失"),
    ("③ 修复本身在扫描中写 list", "#6d3aa6", "#f3ecfb",
     ["32..62 固件确实在写（采样证实）", "“修复”把上下文字 3/5 写回", "c0c0c0c0 → 竖纹/整块闪",
      "修复：挪到 fd0/fe0（3f9ac7f）", "+ 不碰上下文字、复核误读"],
     "△ 50e724d 待上板验证"),
]
for k, (t, c, f, lines, verdict) in enumerate(cases):
    x = 1670 + k * 235
    rect(x, 838, 225, 205, c, f)
    text(x + 112, 862, t, 13.5, c, "middle", True)
    for i, s in enumerate(lines):
        text(x + 12, 886 + i * 21, s, 11.5, "#333")
    text(x + 112, 1028, verdict, 12.5, c, "middle", True)

new = L[:start] + out + keep_inside + L[end:]
open(dst, "w", encoding="utf-8").write("\n".join(new))
