#!/usr/bin/env python3
"""explorer: double-clicking a [folder] in an Exploring window, as a
sequence diagram.  Phase 1 changes the list data and only marks areas
dirty; phase 2 is the one WM_PAINT the kernel synthesizes once the queue
is empty.  From user/explorer.c (ExplorerProc, explorer_open_selected,
explorer_fill), user/win32.c (translate, ListBoxProc, paint_toplevel) and
kernel/drivers/video/win32k.c (button, sys_getmsg, W32_INVALIDATE,
W32_SETTEXT, W32_ENDPAINT).

  python3 gen_tiny210_explorer_dblclk.py explorer-dblclk.svg
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import S, COL  # noqa: E402

W = 1800
LANES = [
    ("USB 鼠标 → 内核输入", "button()：双击判定", 'k'),
    ("内核 win32k", "kq · upd · sys_getmsg", 'p'),
    ("库：GetMessage / translate", "paint_toplevel / paint_tree", 'b'),
    ("ListBoxProc", "LISTBOX 子控件（库里）", 'g'),
    ("ExplorerProc", "Exploring 窗口（explorer.c）", 'o'),
    ("EDIT / STATIC", "地址栏、状态栏（库里）", 'g'),
    ("内核 GDI / 合成 / 显示", "back · surf · shadow · slot", 'r'),
]
X0, DX = 130, 252
LX = [X0 + i * DX for i in range(len(LANES))]
TOP = 96
ROW = 33

events = [
    ('phase', "阶段一：双击 → 改数据 → 只标记失效（不画像素）", 'o'),
    (0, 1, "两次按下：同窗口、450 ms、5 px 内 → 双击；post_to(kq, W32M_LBUTTONDBLCLK)"),
    (1, 2, "W32_GETMSG 返回 DBLCLK（窗口内坐标）"),
    (2, 3, "deepest_child 按坐标 → post_local → DispatchMessage(WM_LBUTTONDBLCLK)"),
    (3, 3, "sel = top + y / 行高 → LBN_SELCHANGE"),
    (3, 4, "lb_notify(LBN_DBLCLK) = SendMessage(父, WM_COMMAND)：直接调用，不排队"),
    (4, 4, "explorer_open_selected：LB_GETTEXT \"[bin]\" → 去括号 → ex->path = \"/bin\""),
    (4, 3, "explorer_fill：LB_RESETCONTENT（释放旧条目）"),
    (3, 1, "InvalidateRect → W32_INVALIDATE：upd ∪= 列表区"),
    (4, 5, "SetWindowText(地址栏, \"/bin\")"),
    (5, 1, "W32_INVALIDATE：upd ∪= 地址栏"),
    (4, 1, "SetWindowText(窗口) → W32_SETTEXT：改标题、失效标题栏、SHELLHOOK → 任务栏"),
    (4, 4, "open / read \"/bin\"，每项 stat 判目录；文件夹在前，按名字排序"),
    (4, 3, "LB_ADDSTRING × 29：每次 strdup 一份"),
    (3, 1, "W32_INVALIDATE × 29：都并进同一个 upd，不往 kq 放消息"),
    (4, 5, "SetWindowText(状态栏, \"1 folders, 28 files\") → W32_INVALIDATE"),
    (3, 3, "ListBoxProc 返回前再 InvalidateRect 一次"),
    ('phase', "阶段二：队列空了 → 内核合成一条 PAINT → 一次画完、一次上屏", 'b'),
    (2, 1, "回到 GetMessage → W32_GETMSG：kq 已空"),
    (1, 2, "这个窗口 upd 非空 → 现场合成 W32M_PAINT"),
    (2, 1, "paint_toplevel → W32_BEGINPAINT：拿 update 区（几块的并集），upd 清空"),
    (2, 2, "paint_tree：边框 + 新标题 \"Exploring - /bin\" + 背景"),
    (2, 5, "EDIT / BUTTON / STATIC 的 WM_PAINT"),
    (2, 3, "ListBoxProc(WM_PAINT)：从 top 画可见行、选中行反色、滚动条"),
    (3, 2, "FillRect / TextOut 只往 batch[16 KiB] 记命令", 'dash'),
    (2, 6, "batch_flush → W32_GDI：命令光栅化进窗口的 back 表面"),
    (2, 6, "W32_ENDPAINT：back → surf → compose（只拷交集非空的块）→ shadow"),
    (6, 6, "present_fn：damage → 后台 slot → vblank 翻页"),
]

H = TOP + 70 + len(events) * ROW + 190
s = S(W, H)
s.text(W / 2, 36, "explorer：在 Exploring 窗口里双击 [文件夹]，列表怎么整个重画", 21, 'middle', '700')
s.text(W / 2, 60, "时序图，从上往下是时间。实线 = 调用 / 系统调用 / 消息，虚线 = 返回。"
       "整个 explorer 只有一个线程、一个消息循环、一个内核队列；内核只认识顶层窗口。", 12.5, 'middle', fill='#555')

# lifeline heads
for (t, sub, c), x in zip(LANES, LX):
    s.rect(x - 112, TOP, 224, 48, '#fff', COL[c], rx=8, sw=1.8)
    s.text(x, TOP + 21, t, 13.5, 'middle', '700', COL[c])
    s.text(x, TOP + 39, sub, 10.8, 'middle', fill='#555')
bottom = TOP + 70 + len(events) * ROW
for (t, sub, c), x in zip(LANES, LX):
    s.add(f'<line x1="{x}" y1="{TOP + 48}" x2="{x}" y2="{bottom}" stroke="{COL[c]}" '
          f'stroke-width="1.2" stroke-dasharray="5 4" opacity="0.6"/>')

y = TOP + 70
n = 0
for ev in events:
    if ev[0] == 'phase':
        s.rect(24, y - 20, W - 48, 26, '#fdf6ec' if ev[2] == 'o' else '#eef3fb', COL[ev[2]], rx=6, sw=1.2)
        s.text(36, y - 2, ev[1], 13, weight='700', fill=COL[ev[2]])
        y += ROW
        continue
    a, b, label = ev[0], ev[1], ev[2]
    dash = len(ev) > 3
    c = LANES[a][2]
    n += 1
    xa, xb = LX[a], LX[b]
    if a == b:
        if a == len(LANES) - 1:      # rightmost lane: loop and label on the left
            s.arrow([(xa, y - 8), (xa - 34, y - 8), (xa - 34, y + 4), (xa - 3, y + 4)], c, sw=1.4)
            tx, anchor = xa - 42, 'end'
        else:
            s.arrow([(xa, y - 8), (xa + 34, y - 8), (xa + 34, y + 4), (xa + 3, y + 4)], c, sw=1.4)
            tx, anchor = xa + 42, 'start'
    else:
        s.arrow([(xa, y), (xb + (-3 if xb > xa else 3), y)], c, dash=dash, sw=1.5)
        if xb > xa:
            tx, anchor = xa + 8, 'start'
        else:
            tx, anchor = xa - 8, 'end'
    s.add(f'<circle cx="{xa}" cy="{y}" r="9" fill="{COL[c]}"/>')
    s.text(xa, y + 3.8, str(n), 9.5, 'middle', '700', '#fff')
    ty = y - 5 if a != b else y
    # label background so it reads over lifelines
    est = 7.0 * sum(2 if ord(ch) > 127 else 1 for ch in label) * 0.88
    bx = tx if anchor == 'start' else tx - est
    s.add(f'<rect x="{bx - 2}" y="{ty - 11}" width="{est + 4}" height="14" fill="#ffffff" opacity="0.85"/>')
    s.text(tx, ty, label, 11.2, anchor, fill='#222')
    y += ROW

# notes
NY = bottom + 18
s.rect(24, NY, W - 48, 150, '#fbfbfb', '#c9ced6', rx=10)
s.text(40, NY + 24, "要点", 14, weight='700', fill='#333')
notes = [
    "• 子控件和父窗口之间不经过内核：LISTBOX 通知 explorer 用 SendMessage（第 5 步），就是在同一个线程里直接调 ExplorerProc。",
    "• 阶段一里的 30 多次 InvalidateRect 都只是 W32_INVALIDATE：内核把矩形并进窗口的 upd、kick 一下，不排消息、不画像素。",
    "• WM_PAINT 不排队：只有 kq 空了、upd 非空，sys_getmsg 才合成一条（第 18 步），所以整串修改只换来一次重画、一次翻页。",
    "• 子控件只存在于进程里的库：内核只知道 Exploring 这个顶层窗口，画子控件也是把命令记进同一个 batch，一起交给内核。",
    "• 以前的死机在第 25 步：compose 时某块和窗口在 x 方向不相交，求交得到负宽度 → 近 4 GiB 的 memmove 读到 0x28400000；已修（rempty 检查）。",
]
for i, t in enumerate(notes):
    s.text(40, NY + 50 + i * 21, t, 11.8, fill='#333')

out = sys.argv[1] if len(sys.argv) > 1 else "explorer-dblclk.svg"
with open(out, "w", encoding="utf-8") as f:
    f.write(s.svg())
