#!/usr/bin/env python3
# Frame-by-frame timeline of the start.elf light takeover flicker and its
# two fixes (6b8994b mirror at vblank, 99cd7e0 mirror at page flip).
#   python3 doc/svg/gen_hvs_flicker.py out.svg
import sys

W, H = 1700, 1250
FONT = ("'PingFang SC','Hiragino Sans GB','Noto Sans CJK SC',"
        "'WenQuanYi Zen Hei','Helvetica Neue',Arial,sans-serif")
MONO = "Menlo,Consolas,'DejaVu Sans Mono',monospace"
GREEN, BLUE, ORANGE, RED, PURPLE = ("#2e7d32", "#1f5fae", "#c25a00",
                                    "#c62828", "#6a3d9a")
out = []


def esc(s):
    return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def text(x, y, s, size=13, fill="#222", anchor="start", bold=False,
         mono=False):
    fam = f' font-family="{MONO}"' if mono else ""
    w = ' font-weight="bold"' if bold else ""
    out.append(f'<text x="{x}" y="{y}" font-size="{size}" fill="{fill}" '
               f'text-anchor="{anchor}"{w}{fam}>{esc(s)}</text>')


def rect(x, y, w, h, stroke="#888", fill="#fff", sw=1.2, rx=5, dash=None):
    d = f' stroke-dasharray="{dash}"' if dash else ""
    out.append(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="{rx}" '
               f'fill="{fill}" stroke="{stroke}" stroke-width="{sw}"{d}/>')


def line(x1, y1, x2, y2, color="#999", sw=1, dash=None):
    d = f' stroke-dasharray="{dash}"' if dash else ""
    out.append(f'<line x1="{x1}" y1="{y1}" x2="{x2}" y2="{y2}" '
               f'stroke="{color}" stroke-width="{sw}"{d}/>')


out.append(f'<rect width="{W}" height="{H}" fill="#fafbfc"/>')
text(W / 2, 36, "start.elf 轻接管下的闪烁：逐帧看 DISPLIST1、固件 list 和屏幕", 22, "#111",
     "middle", True)
text(W / 2, 60, "camview 运行时 win32k 每帧翻页（前缓冲在 buf0 / buf1 之间交替）；"
     "固件约每秒 10 次自己把 DISPLIST1 切到 0x664/0x994（这里画在第 3、6 帧）",
     12.5, "#555", "middle")

N = 8
X0, CW = 250, 172           # first frame column, column width
STEAL = {3: "0x664", 6: "0x994"}
front = {f: ("buf0" if f % 2 else "buf1") for f in range(1, N + 1)}
back = {f: ("buf1" if f % 2 else "buf0") for f in range(1, N + 1)}
ours = {"buf0": "32", "buf1": "48"}

# frame header
HY = 84
for f in range(1, N + 1):
    x = X0 + (f - 1) * CW
    text(x + CW / 2, HY + 14, f"帧 {f}", 13, "#333", "middle", True)
    text(x + CW / 2, HY + 31, f"前缓冲 {front[f]}", 11.5, GREEN, "middle")
    if f in STEAL:
        text(x + CW / 2, HY + 47, f"↯ 固件写 DISPLIST1={STEAL[f]}", 11.5,
             ORANGE, "middle", True)
for f in range(1, N + 2):
    x = X0 + (f - 1) * CW
    line(x, HY + 54, x, 1000, "#bbb", 1, "4 4")
text(X0 - 8, HY + 31, "vblank（帧边界）│", 11, "#777", "end")

CELL = {"ours": ("#e3f2e3", GREEN), "fw": ("#fff3e0", ORANGE),
        "bad": ("#fde8e8", RED), "draw": ("#eef3fb", BLUE),
        "fb0": ("#fff3e0", ORANGE)}


def cell(f, y, label, kind, h=30, bold=False):
    x = X0 + (f - 1) * CW
    fill, col = CELL[kind]
    rect(x + 6, y, CW - 12, h, col, fill, 1.4 if kind != "bad" else 2.2)
    text(x + CW / 2, y + h / 2 + 4.5, label, 12, col if kind != "draw" else
         "#333", "middle", bold or kind == "bad")


def case(y0, title, sub, color, fwcontent, verdict):
    rect(20, y0, W - 40, 262, color, "#ffffff", 2.2, 10)
    text(36, y0 + 26, title, 15.5, color, bold=True)
    text(36, y0 + 46, sub, 12, "#444")
    rows = ["DISPLIST1（帧开始锁存）", "固件 list 0x664/0x994 指向",
            "win32k 正在画", "屏幕显示"]
    for i, r in enumerate(rows):
        text(X0 - 12, y0 + 82 + i * 42, r, 12.5, "#333", "end", True)
    for f in range(1, N + 1):
        y = y0 + 62
        if f in STEAL:
            cell(f, y, f"{STEAL[f]}（固件）", "fw")
        else:
            cell(f, y, f"{ours[front[f]]}（我们，{front[f]}）", "ours")
        fc = fwcontent(f)
        cell(f, y + 42, fc, "fb0" if fc.startswith("fb0") else "ours")
        cell(f, y + 84, f"{back[f]}（后缓冲）", "draw")
        if f in STEAL:
            shown = fc
            if shown.startswith("fb0"):
                cell(f, y + 126, "fb0 640×480 蓝桌面 ✗", "bad")
            elif shown.split("（")[0] == back[f]:
                cell(f, y + 126, f"{back[f]} 画到一半 ✗", "bad")
            else:
                cell(f, y + 126, f"{shown.split("（")[0]} 完整 ✓", "ours")
        else:
            cell(f, y + 126, f"{front[f]} ✓", "ours")
    text(36, y0 + 250, verdict, 13, color, bold=True)


case(150, "① 只切 DISPLIST1，不镜像（69677a0 的 vc4native=3）",
     "固件的两张 list 仍是它自己的缩放平面 → fb0；固件一切过去，那一帧就是 640×480 的固件画面，"
     "下一个 vblank ARM 才改回",
     RED, lambda f: "fb0（固件原内容）",
     "结果：静态桌面也闪（约每秒 10 次闪回固件画面）")

case(428, "② 只在 vblank 中断里镜像（6b8994b / 8b634af）",
     "VFP 中断里把当前 list 复制进固件 list；VFP 到下一帧开始只有 5 行（约 0.1 ms），"
     "中断稍晚，新帧已用上一帧的内容锁存",
     ORANGE, lambda f: f"{front[f - 1] if f > 1 else 'buf0'}（上一帧的前缓冲）",
     "结果：静态桌面两帧一样看不出；camview 翻页时，固件抢到的帧显示正在重画的后缓冲 → 闪")

case(706, "③ 翻页时同步镜像（99cd7e0）",
     "page_flip()：先 mirror_lists(新前缓冲) 写进 0x664/0x994，再写 DISPLIST1；"
     "vblank 里再镜像一次（光标）",
     GREEN, lambda f: f"{front[f]}（与前缓冲相同）",
     "结果：四张 list 从同一帧起指向同一前缓冲，固件怎么切都一样 → 不闪")

# sequence of a flip in case 3
Y = 990
rect(20, Y, W - 40, 170, "#888", "#ffffff", 1.5, 10)
text(36, Y + 26, "③ 中一次翻页的写入顺序（vc4_native_page_flip，持 native.lock）", 14.5,
     "#333", bold=True)
steps = [
    ("1", "want_list = 新 list（32 或 48）", BLUE),
    ("2", "mirror_lists()：固件 list 先写正文 15 字，最后写控制字", GREEN),
    ("3", "写 DISPLIST1 = 新 list", PURPLE),
    ("4", "睡到 VFP 中断（IRQ 42）", BLUE),
    ("5", "中断：DISPLIST1 被固件改了就改回，并再镜像一次", GREEN),
    ("6", "返回 → win32k 开始画旧前缓冲（现在的后缓冲）", BLUE),
]
for i, (n, s, c) in enumerate(steps):
    x = 40 + (i % 3) * 540
    y = Y + 58 + (i // 3) * 44
    out.append(f'<circle cx="{x + 12}" cy="{y - 4}" r="11" fill="{c}"/>')
    text(x + 12, y + 0.5, n, 12, "#fff", "middle", True)
    text(x + 32, y, s, 12.5, "#222")
text(36, Y + 156, "关键：任何一帧开始时，HVS 不论读 32/48 还是 0x664/0x994，像素指针都已是新前缓冲；"
     "win32k 只在翻页返回后才去画旧前缓冲。", 12.5, GREEN, bold=True)

text(36, H - 52, "更早的 camview 闪烁（另一个问题，已处理）：固件后端只有单缓冲、经 mailbox 平移翻页，"
     "camview 画面和桌面合成争用同一块 → 见 5d6267b（fwflip=1）。", 12, "#555")
text(36, H - 30, "统计行（板上，ARM 不发显示 mailbox）：vc4-native: firmware repointed DISPLIST1 48 times in 5 s; "
     "display mailbox calls 0", 12, "#555", mono=False)

svg = (f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" '
       f'viewBox="0 0 {W} {H}" font-family="{FONT}" font-size="13">'
       + "\n".join(out) + "</svg>\n")
open(sys.argv[1] if len(sys.argv) > 1 else "hvs-flicker.svg", "w").write(svg)
