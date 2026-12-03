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
# The base diagram predates win32k's DRM-client scanout path.  Keep the
# camera half byte-for-byte, but correct the step label and the two footer
# lines so the generated diagram no longer claims that camview draws to the
# legacy firmware fb0.
L = [l.replace(">合成到 fb0<", ">KMS 双缓冲<")
     .replace(">GDI 送内核<", ">消息 / GDI 进内核<") for l in L]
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


def box(x, y, w, h, title, lines, color, fill="#fff", mono=(),
        line_step=17):
    rect(x, y, w, h, color, fill)
    text(x + w / 2, y + 22, title, 14.5, color, "middle", True)
    for i, s in enumerate(lines):
        text(x + w / 2, y + 42 + i * line_step, s,
             11.5 if i in mono else 12,
             "#3b3b3b" if i in mono else "#333", "middle", mono=i in mono)



BLUE, PUR = "#1f5fae", "#6d3aa6"
# ------------------------------------------------------------ frame
rect(1650, 150, 735, 905, OR, "#fff8f1", 1.6, 12)
text(1668, 174, "显示输出", 16, OR, bold=True)
text(1750, 174, "camview 向 win32k 提交 RGB（非 CAMDMA）；vpu-boot + vpunative=1：vc4_native 建 list，HVS 写经 DMA 通道 5",
     11, "#555")

# ------------------------------------------------------------ row A producers
# There are two independent double buffers in the windowed path: every
# window has back/surf, and the DRM client has two full-screen scanout slots.
# camview itself uses three RGB pictures between its capture and paint
# threads; calling all three layers simply "double buffering" hid the real
# ownership hand-off that matters for tearing.
box(1670, 192, 200, 58, "camview 采集线程",
    ["V4L2 mmap RAW10→RGB pic[3]", "PostMessage(WM_FDREADY)"], OR,
    mono=(0, 1), line_step=13)
box(1900, 192, 215, 58, "win32k 消息队列",
    ["W32_POST→queue→GetMessage", "Invalidate→WM_PAINT"], OR,
    mono=(0, 1), line_step=13)
box(2145, 192, 225, 58, "win32k GDI / KMS",
    ["SetDIBits→W32_BLIT→window back", "EndPaint→shadow→KMS flip"], OR,
    mono=(0, 1), line_step=13)
path("M1870,221 L1898,221", OR, 2.2)
badge(1884, 210, "14")
path("M2115,221 L2143,221", OR, 2.2)

# ------------------------------------------------------------ row B DDR
rect(1670, 262, 700, 92, TEAL, "#f4fbfb", 1.4)
text(1684, 280, "像素缓冲链：camview 采集线程 mmap 只读 CAMDMA；win32k 收 RGB，不读相机槽",
     12.5,
     TEAL, bold=True)
bufs = [("CAMDMA slots", "2×RAW10", "V4L2 mmap · RO", OR, "#fff3e6"),
        ("pic[0..2]", "320×240 RGB", "用户态三缓冲", OR, "#fff3e6"),
        ("window back/surf", "EndPaint 发布", "窗口双缓冲", OR, "#fff3e6"),
        ("desktop shadow", "1280×720 cached", "Z 序合成", TEAL, "#e6f6f7"),
        ("KMS slot 0/1", "c600…/c638…", "buddy 双缓冲", BLUE, "#eef3fb")]
for i, (t, a, b, c, fill) in enumerate(bufs):
    x = 1684 + i * 138
    rect(x, 288, 131, 58, c, fill, 1.3, 6)
    text(x + 65.5, 306, t, 10.5, c, "middle", True)
    text(x + 65.5, 323, a, 10, "#333", "middle", mono=True)
    text(x + 65.5, 339, b, 9.5, "#555", "middle")
for x0, x1 in ((1784, 1887), (2015, 2025), (2230, 2163), (2295, 2301)):
    path(f"M{x0},250 L{x0},256 L{x1},256 L{x1},286", OR, 1.3, "4 3")

# ------------------------------------------------------------ row C vc4_native + DMA
rect(1670, 366, 470, 96, PUR, "#fff3e6", 1.6)
text(1684, 386, "win32k → drm_client → vc4_native", 13, OR, bold=True)
for i, s in enumerate(["present_fn()：damage∪prev_damage；shadow → 离屏 slot",
                       "drm_client_flip(back)：vblank 后 front/back 交换",
                       "vc4_native：另一张 list 的桌面指针改为新 front slot",
                       "planes[]：桌面 + 16 KiB 硬件光标页"]):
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

for i, l in enumerate(L):
    if l.startswith('<text x="40" y="1060"'):
        L[i] = ('<text x="40" y="1060" font-size="11.5" fill="#b23c00" '
                'text-anchor="start" font-weight="normal">camview：Unicam→CAMDMA；'
                'V4L2 DQBUF 取 slot 元数据，mmap 只读 RAW10（不可用时 read()）'
                '→camproc 转 RGB→pic[0..2]；'
                'PostMessage(WM_FDREADY)→win32k 队列→WM_PAINT/SetDIBits(W32_BLIT)'
                '→window back/surf→desktop shadow→KMS slot→HVS（不直接写 /dev/fb0）。'
                '</text>')
    elif l.startswith('<text x="40" y="1078"'):
        L[i] = ('<text x="40" y="1078" font-size="11.5" fill="#777" '
                'text-anchor="start" font-weight="normal">WM_FDREADY 仅通知、不携带像素；'
                'win32k 不读 CAMDMA。W32_ENDPAINT 发布窗口 surface 并触发合成；'
                'damage 拷至离屏 scanout，vblank flip 后旧 slot 才可重用。'
                'HVS 不读 RAW10；源码：camview.c · win32k.c · drm_client.h · '
                'vc4_native.c</text>')

new = L[:start] + out + keep_inside + L[end:]
open(dst, "w", encoding="utf-8").write("\n".join(new))
