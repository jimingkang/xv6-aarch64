#!/usr/bin/env python3
# camview -O: the video on the HVS overlay plane vs the normal window path;
# the 3-plane display list; when win32k shows / hides the plane; DMA 2D mode.
#   python3 doc/svg/gen_win32k_overlay.py  ->  doc/svg/win32k-overlay.svg
import os
W = 1600
o = []
def esc(s): return s.replace('&', '&amp;').replace('<', '&lt;').replace('>', '&gt;')
def t(x, y, s, size=13, fill='#222', anchor='start', weight='normal', mono=False):
    fam = 'Menlo,monospace' if mono else 'PingFang SC,Helvetica,sans-serif'
    o.append(f'<text x="{x}" y="{y}" font-size="{size}" fill="{fill}" text-anchor="{anchor}" font-weight="{weight}" font-family="{fam}">{esc(s)}</text>')
def r(x, y, w, h, fill='#fff', stroke='#888', sw=1.2, rx=6, dash=None):
    d = f' stroke-dasharray="{dash}"' if dash else ''
    o.append(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="{rx}" fill="{fill}" stroke="{stroke}" stroke-width="{sw}"{d}/>')
def ln(x1, y1, x2, y2, c='#444', sw=1.6, dash=None):
    d = f' stroke-dasharray="{dash}"' if dash else ''
    o.append(f'<line x1="{x1}" y1="{y1}" x2="{x2}" y2="{y2}" stroke="{c}" stroke-width="{sw}"{d} marker-end="url(#a{c[1:]})"/>')
COLS = ['#444', '#777', '#1565c0', '#2e7d32', '#c0392b', '#b26a00', '#6a1b9a']
defs = ''.join(f'<marker id="a{c[1:]}" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto"><path d="M0,0 L10,5 L0,10 z" fill="{c}"/></marker>' for c in COLS)

t(W/2, 38, 'camview -O：视频走 HVS overlay 平面，绕过窗口 surface / shadow / ch4 / 翻页', 23, '#111', 'middle', 'bold')
t(W/2, 64, '源码：user/camview.c（-O）· user/win32.c OverlayFrame · win32k.c sys_overlay / overlay_want_locked / present_fn · vc4_native.c overlay_buffer / overlay_set / plane_apply_locked（待上板验证）', 12.5, '#666', 'middle')

def lane(y, title, col, fill, boxes, arrows, note):
    r(24, y, W - 48, 128, fill, col, 1.6, 8)
    t(40, y + 26, title, 16, col, 'start', 'bold')
    t(W - 40, y + 26, note, 12.5, col, 'end')
    n = len(boxes)
    gap = 100
    bw = (W - 48 - 32 - gap * (n - 1)) / n
    for i, (a, b) in enumerate(boxes):
        x = 40 + i * (bw + gap)
        r(x, y + 44, bw, 66, '#fff', col, 1.3, 6)
        t(x + bw/2, y + 70, a, 14, '#222', 'middle', 'bold')
        t(x + bw/2, y + 92, b, 11.5, '#555', 'middle')
        if i < n - 1:
            ln(x + bw + 2, y + 77, x + bw + gap - 2, y + 77, col)
            t(x + bw + gap/2, y + 66, arrows[i], 11, col, 'middle')

Y = 84
lane(Y, '普通路径（camview 无 -O，或 overlay 返回 0）', '#777', '#f6f6f6', [
    ('① CAMDMA RAW10', 'unicam 写，mmap 只读'),
    ('② pic[0..2]', '用户 malloc，COLORREF'),
    ('③ back → surf', 'win32k 窗口双缓冲'),
    ('④ shadow', 'compose 按 Z 序合成'),
    ('⑤ 后台 slot', 'buddy 8 MiB 之一'),
    ('HVS 桌面平面', 'list 第 0 项')],
    ['camproc', 'W32_BLIT', 'EndPaint', 'DMA ch4', '翻页'],
    '每帧：WM_PAINT + 3 次 CPU 拷贝 + 1 次 DMA + 翻页')
Y += 140
lane(Y, 'overlay 路径（camview -O，返回 1）', '#6a1b9a', '#f7f1fb', [
    ('① CAMDMA RAW10', '同上'),
    ('② pic[back]', '采集线程刚转完'),
    ('plane 缓冲 ×3', 'buddy，cached，clean 后给 HVS'),
    ('list 里 overlay 项', '只改指针字 4（原地）'),
    ('HVS overlay 平面', '桌面之上、光标之下')],
    ['camproc', 'W32_OVERLAY', 'overlay_set', '下一帧生效'],
    '每帧：1 次 copyin（~300 KB），无 WM_PAINT，无翻页')

# ---- display list
Y += 162
t(24, Y, '一张 display list（每张占 32 字：list0 = 32..53，list1 = 64..85；以前 16 字，48..62）', 16, '#111', 'start', 'bold')
Y += 14
items = [('字 0..6', '桌面平面', 'ptr = 前台 slot，ORDER_ABGR（XRGB）', '#e3f0fc', '#1565c0'),
         ('字 7..13', 'overlay 平面', 'ptr = plane 缓冲，ORDER_ARGB（COLORREF），固定 alpha', '#efe3f7', '#6a1b9a'),
         ('字 14..20', '光标平面', '64×64 ARGB，预乘 alpha', '#fff3d6', '#b26a00'),
         ('字 21', 'END', '', '#fde0dc', '#c0392b')]
x = 24
ws = [380, 520, 380, 120]
for (a, b, c, f, s), w in zip(items, ws):
    r(x, Y, w - 10, 64, f, s, 1.5, 6)
    t(x + 12, Y + 24, a + '  ' + b, 14, s, 'start', 'bold')
    t(x + 12, Y + 46, c, 11.5, '#444')
    x += w
t(24, Y + 86, 'build_list 按 桌面 → overlay → 光标 的顺序只放可见的平面，并记下每个平面的偏移 list_off[k][plane]；平面不在时后面的项前移（无 overlay 时光标仍在字 7）。', 12.5, '#444')
t(24, Y + 106, 'plane_apply_locked：平面在表里前后都可见 → 原地改字 1/2/4/6（位置、大小、指针、pitch），HVS 下一帧取用；出现或消失 → 建另一张 list，commit_locked 切 DISPLIST1。光标和 overlay 共用。', 12.5, '#444')

# ---- decision + events
Y += 130
r(24, Y, 760, 200, '#f6fbf6', '#2e7d32', 1.5, 8)
t(40, Y + 26, '什么时候上 overlay（overlay_want_locked，wm 下判断）', 15, '#2e7d32', 'start', 'bold')
conds = ['视频矩形（窗口坐标 + 窗口 rc）完全在屏幕内、在窗口内',
         '窗口可见、未最小化；Z 序在它之上的可见窗口一个都不和它相交',
         '硬件光标（软件光标画在桌面里，会被平面盖住）',
         'native 后端且 list 只归我们（非 start.elf sticky / fwlists），无 hwoverlay=0',
         '没有别的窗口占着 overlay（一次只给一个窗口）',
         '不满足 → W32_OVERLAY 返回 0，camview 这一帧走普通路径']
for i, c in enumerate(conds):
    t(52, Y + 54 + i * 24, ('✗ ' if i == 5 else '✓ ') + c, 13, '#c0392b' if i == 5 else '#222')
r(800, Y, W - 824, 200, '#fff8f0', '#b26a00', 1.5, 8)
t(816, Y + 26, '窗口变化时谁去开 / 关平面', 15, '#b26a00', 'start', 'bold')
ev = ['拖动、提到前面、显示、最小化、W32_MOVE、销毁 → 都会 compose()',
      'compose() 里设 ovl_dirty → 下一次 present_fn 重新判断：',
      '  · 可见 → 平面跟着窗口移动（位置字随新 list 生效）',
      '  · 被挡 → 隐藏平面，并对视频区 invalidate → camview 收到 WM_PAINT 补画',
      '有翻页时平面变化（commit=0）和新桌面画面进同一张 list，同一帧生效',
      'ovl_mx（先于 wm）把“判断 + 设置平面”和翻页串成一体，不会盖住新窗口']
for i, c in enumerate(ev):
    t(828, Y + 54 + i * 24, c, 13, '#222')

# ---- buffers + DMA 2D
Y += 216
r(24, Y, 760, 150, '#f7f1fb', '#6a1b9a', 1.5, 8)
t(40, Y + 26, 'plane 缓冲轮换（vc4_native_overlay_buffer）', 15, '#6a1b9a', 'start', 'bold')
bl = ['3 块 buddy 缓冲：一块在显示（ovl_cur）、一块在退役、一块给下一帧填',
      '换下来的那块 ovl_free_at = 当前帧号 + 2：1 帧等 HVS 锁存新指针，1 帧排空 FIFO',
      '没有空闲的就睡在 native.sequence 上（PV2 IRQ 42 每帧唤醒），最多两帧',
      '填完 cache_clean_range 到 PoC，HVS 经 0xc0000000 别名读']
for i, c in enumerate(bl):
    t(52, Y + 54 + i * 24, c, 13, '#222')
r(800, Y, W - 824, 150, '#eef5ff', '#1565c0', 1.5, 8)
t(816, Y + 26, '另一项：DMA ch4 的 2D 模式（cmdline dmatd=1，默认关）', 15, '#1565c0', 'start', 'bold')
dl = ['窄矩形以前一行一个 CB（camview 240 个），现在一个矩形 1 个 CB：',
      'TI.TDMODE，LEN = (YLENGTH << 16) | 每行字节，STRIDE = (目标跳过 << 16) | 源跳过',
      '首次拷贝前自检：YLENGTH=3 搬 3 行，数实际行数 → 决定 YLENGTH = 行数 或 行数-1',
      'QEMU 测得 行数-1（勘误的 +1）；真机以板上打印为准，自检不对就保持一行一个 CB']
for i, c in enumerate(dl):
    t(828, Y + 54 + i * 24, c, 13, '#222')
Y += 168
t(W/2, Y, '对照 Windows：W32_OVERLAY ≈ MPO（多平面叠加）——视频不进 DWM 合成，由显示硬件扫描时叠加；被遮挡或不支持时退回合成路径。', 13.5, '#333', 'middle', 'bold')
H = Y + 28
svg = f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" viewBox="0 0 {W} {H}"><defs>{defs}</defs><rect width="{W}" height="{H}" fill="#fff"/>' + ''.join(o) + '</svg>'
out = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'win32k-overlay.svg')
open(out, 'w').write(svg)
print(out, W, H)
