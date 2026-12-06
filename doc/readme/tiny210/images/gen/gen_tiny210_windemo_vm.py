#!/usr/bin/env python3
"""windemo's virtual address space on the Tiny210 (ARMv7 short descriptors,
one L1 table per process): the user window [0, 0x20000000) with L2 pages
for the image / stack / heap and the 1 MiB mmap window, the privileged
kernel identity sections copied from the kernel L1 (DRAM, GUI arena, frame
buffer, devices), the page-table objects, and how one repaint moves data
between those addresses.  Sizes from build/tiny210/user/_windemo
(text 0x65bc, data 0xc, bss to 0xe914), kernel/exec.c (guard + USTACKPAGES
4), user/umalloc.c (morecore >= 32 KiB) and /proc/8/status in QEMU
(VmSize 114688 = 0x1c000).  Checked 2026-12-06.

  python3 gen_tiny210_windemo_vm.py windemo-vm.svg
"""
import sys

W = 2100
MONO = "Menlo,'SF Mono',Consolas,'DejaVu Sans Mono',monospace"
TEAL, BLUE, PURPLE, RED, OR, GREEN, GRAY, IND = (
    "#00796b", "#1f5fae", "#7b3fb3", "#c62828", "#c25a00", "#2e7d32", "#57606a", "#3949ab")
out = []


def esc(s):
    return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def text(x, y, s, size=12, fill="#333", anchor="start", bold=False, mono=None):
    if mono is None:
        mono = False
    fam = f' font-family="{MONO}"' if mono else ""
    out.append(f'<text x="{x}" y="{y}" font-size="{size}" fill="{fill}" text-anchor="{anchor}" '
               f'font-weight="{"bold" if bold else "normal"}"{fam}>{esc(s)}</text>')


def rect(x, y, w, h, fill="#fff", stroke="#888", sw=1.5, rx=6, op=1, dash=None):
    d = f' stroke-dasharray="{dash}"' if dash else ""
    out.append(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="{rx}" fill="{fill}" '
               f'fill-opacity="{op}" stroke="{stroke}" stroke-width="{sw}"{d}/>')


def path(pts, c, sw=1.8, dash=None, end=True, start=False):
    d = f' stroke-dasharray="{dash}"' if dash else ""
    p = " L".join(f"{x},{y}" for x, y in pts)
    m = (' marker-end="url(#ar)"' if end else "") + (' marker-start="url(#ar)"' if start else "")
    out.append(f'<path d="M{p}" fill="none" stroke="{c}" stroke-width="{sw}"{d}{m}/>')


def badge(x, y, n, c, r=11):
    out.append(f'<circle cx="{x}" cy="{y}" r="{r}" fill="{c}"/>')
    text(x, y + 4.2, str(n), 11, "#fff", "middle", True)


def seg(x, y, w, h, title, sub, c, fill, addr=None, addr_c="#111", dash=None, tsize=12.5, mono_title=False):
    """One block of an address column; addr = label of its lower edge."""
    rect(x, y, w, h, fill, c, 1.4, 4, 1, dash)
    text(x + 10, y + (h / 2 + 4 if not sub else 18), title, tsize, c, "start", True, mono_title)
    for i, s in enumerate(sub or []):
        text(x + 10, y + 34 + i * 15, s, 10.8, "#444", "start", False, all(ord(ch) < 128 for ch in s))
    if addr:
        text(x - 8, y + h + 4, addr, 11, addr_c, "end", True, True)


# --------------------------------------------------------------- header
text(W / 2, 36, "windemo 进程的虚拟地址空间：一张 L1 页表（4096 项 × 1 MiB = 4 GiB），用户窗口在下，内核身份映射在上",
     22, "#111", "middle", True)
text(W / 2, 60, "ARMv7 短描述符 · TTBR0 一张表 · KERNBASE = 0：内核 VA = PA · 用户只能访问 [0, 0x20000000)（PTE_U / AP=11）"
     " · 方块高度不按比例 · 数值来自 _windemo ELF 和 QEMU 的 /proc/8/status", 12.5, "#555", "middle")

# --------------------------------------------------------------- column 1: VA
CX, CW = 300, 400
text(CX + CW / 2, 92, "虚拟地址（windemo 看到的 = 内核看到的）", 15, "#111", "middle", True)
# kernel part frame
KY = 104
KFRAME = len(out)
out.append("")
text(30, KY + 20, "L1[0x200..0xFFF]", 12.5, PURPLE, "start", True, True)
text(30, KY + 37, "uvmcreate 从内核 L1", 10.5, "#555")
text(30, KY + 52, "整张拷来（16 KiB）", 10.5, "#555")
text(30, KY + 67, "AP=01：只有特权态", 10.5, "#555")
text(30, KY + 82, "用户访问 → 权限 fault", 10.5, RED)
y = KY + 12
blocks_k = [
    (58, "外设 SFR（Device，XN）", ["0xF8000000 FIMD · 0xF2000000 VIC0..3", "0xEC200000 EHCI · 0xE2500000 PWM"], RED, "#fdecea", "0xE0000000"),
    (36, "没有映射（0x40000000..0xDFFFFFFF）", None, GRAY, "#f6f8fa", "0x40000000"),
    (36, "DRAM 余下 · 不映射", None, GRAY, "#f6f8fa", "0x28400000"),
    (70, "帧缓冲保留区 4 MiB（Normal-NC，XN）", ["slot 0 +0 · slot 1 +0x200000", "光标缓冲 +0x377000（72×64×4）"], RED, "#fdf0f0", "0x28000000"),
    (70, "GUI arena 16 MiB（Normal，TEX=1）", ["shadow + 每个窗口的 surf / back", "windemo 5 个窗口 ≈ 5.4 MiB"], GREEN, "#e8f4e8", "0x27000000"),
    (86, "kalloc 页池（bss 之后 → PHYSTOP = 0x27000000）", ["windemo 的用户页、L2 表、内核栈", "都是从这里取的 4 KiB 页", "内核经 kva = pa 直接访问"], BLUE, "#e3edfb", None),
    (70, "内核映像 text / data / ramdisk / bss", ["roots[256][4096]：L1 根表池", "（每张 16 KiB，16 KiB 对齐）"], IND, "#ebedf9", "0x20008000"),
    (30, "ATAGs / 零页", None, GRAY, "#f6f8fa", "0x20000000"),
]
for h, t, sub, c, f, a in blocks_k:
    seg(CX, y, CW, h, t, sub, c, f, a, PURPLE if a else "#111")
    y += h
# PHYSTOP label between arena and kalloc
kbot = y
save = out[:]
out.clear(); rect(18, KY, CX + CW + 20 - 18, kbot + 12 - KY, "#f6effc", PURPLE, 1.2, 10, 0.55)
save[KFRAME] = out[0]; out[:] = save
# user part frame
UY = kbot + 26
UFRAME = len(out)
out.append("")
text(30, UY + 20, "L1[0x000..0x1FF]", 12.5, TEAL, "start", True, True)
text(30, UY + 37, "用户窗口 512 MiB", 10.5, "#555")
text(30, UY + 52, "MAXVA = 0x20000000", 10.5, "#555", "start", False, True)
text(30, UY + 67, "（DRAM 从这里开始，", 10.5, "#555")
text(30, UY + 82, "用户窗口必须在它下面）", 10.5, "#555")
y = UY + 12
blocks_u = [
    (40, "空（0x18000000..0x1FFFFFFF）", None, GRAY, "#f6f8fa", "0x18000000", None),
    (70, "mmap 窗口 128 MiB：1 MiB 用户段（无 L2）", ["windemo：空（不 mmap 任何设备）", "drmtest：slot0 → 0x10000000，slot1 → 0x10200000"], OR, "#fff4e5", "0x10000000", None),
    (40, "空 · sbrk 上限 0x02000000（uvmalloc 拒绝）", None, GRAY, "#f6f8fa", "0x0001C000", None),
    (66, "堆（sbrk）32 KiB = 一次 morecore", ["term_thread 栈 16 KiB + 16（malloc）", "其余小块：窗口结构、路径…"], GREEN, "#e8f4e8", "0x00014000", "sz = VmSize"),
    (52, "用户栈 4 页（USTACKPAGES）", ["主线程 sp 从 0x14000 往下长"], TEAL, "#e4f5f2", "0x00010000", None),
    (30, "保护页（PTE_U 清掉）", None, RED, "#fdecea", "0x0000F000", None),
    (66, "bss 0x65C8..0xE914（约 33 KiB）", ["batch[16384]：GDI 批处理缓冲", "win32 窗口表、term 缓冲 …"], BLUE, "#e3edfb", "0x000065C8", None),
    (52, "text + data（0x65C8 B，入口 main = 0）", ["win32.o + thread.o + ulib 静态链接"], IND, "#ebedf9", "0x00000000", None),
]
ublk = {}
for h, t, sub, c, f, a, note in blocks_u:
    seg(CX, y, CW, h, t, sub, c, f, a, TEAL)
    ublk[t[:4]] = (y, h)
    if note:
        text(CX + CW - 8, y - 4, note, 10.5, GREEN, "end", True)
    y += h
ubot = y
save = out[:]
out.clear(); rect(18, UY, CX + CW + 20 - 18, ubot + 12 - UY, "#e4f5f2", TEAL, 1.2, 10, 0.55)
save[UFRAME] = out[0]; out[:] = save
text(CX + CW / 2, ubot + 40, "进程里看不到：显存 slot、GUI arena、FIMD 寄存器（都是特权段）", 12.5, RED, "middle", True)

# --------------------------------------------------------------- column 2: page tables + physical
MX, MW = 760, 530
text(MX + MW / 2, 92, "页表对象与物理页", 15, "#111", "middle", True)
rect(MX, 104, MW, 210, "#ffffff", PURPLE, 1.5, 10)
text(MX + 14, 126, "L1 根表 roots[i]（内核 .bss 里的静态池，256 张）", 13.5, PURPLE, "start", True)
rows = [("L1[0x000]", "→ L2 表（kalloc 一页，用前 1 KiB）", TEAL),
        ("L1[0x001..0x0FF]", "0：没映射", GRAY),
        ("L1[0x100..0x17F]", "mmap 窗口：1 MiB 用户段（windemo 全 0）", OR),
        ("L1[0x200..0x26F]", "内核 RAM 段（PA 0x20000000..0x26FFFFFF）", BLUE),
        ("L1[0x270..0x27F]", "GUI arena 段（devices.c SECTION_RAM）", GREEN),
        ("L1[0x280..0x283]", "帧缓冲段（SECTION_NC，XN）", RED),
        ("L1[0xE00..0xFFF]", "外设段（SECTION_DEV）：只在用到的 MiB", RED)]
for i, (a, b, c) in enumerate(rows):
    text(MX + 16, 150 + i * 22, a, 11.5, c, "start", True, True)
    text(MX + 160, 150 + i * 22, b, 11.2, "#333")
# L2
rect(MX, 330, MW, 214, "#ffffff", TEAL, 1.5, 10)
text(MX + 14, 352, "L2 表（256 项 × 4 KiB，覆盖 VA 0..0xFFFFF）", 13.5, TEAL, "start", True)
l2 = [("[0x00..0x0E]", "15 页 image：text/data/bss（exec 用 uvmalloc 装入）"),
      ("[0x0F]", "保护页：映射着，但 PTE_U 清掉 → 用户访问 fault"),
      ("[0x10..0x13]", "4 页用户栈"),
      ("[0x14..0x1B]", "8 页堆（sbrk）"),
      ("[0x1C..0xFF]", "0：没映射（往上长靠 sbrk / uvmalloc）")]
for i, (a, b) in enumerate(l2):
    text(MX + 16, 378 + i * 22, a, 11.5, TEAL, "start", True, True)
    text(MX + 130, 378 + i * 22, b, 11.2, "#333")
text(MX + 16, 378 + 5 * 22 + 4, "共 28 个用户页 = 0x1C000 = 114688 B（QEMU：/proc/8/status VmSize）", 11.5, GREEN, "start", True)
text(MX + 16, 378 + 6 * 22 + 4, "每个 PTE = kalloc 页的 PA | PTE_NORMAL | PTE_U（Normal，TEX=1）", 11, "#555", "start", False)
# threads / fork
rect(MX, 560, MW, 172, "#ffffff", BLUE, 1.5, 10)
text(MX + 14, 582, "谁用这张表", 13.5, BLUE, "start", True)
th = ["pid 8 windemo（主线程）：p->vm = vmspace，refcount 2",
      "pid 10 windemo（term_thread，thread_create → clone）：",
      "    同一个 vmspace、同一张 L1；栈在堆里 malloc 的 16 KiB",
      "pid 9 sh（fork + exec）：fork 时 uvmcopy 逐页复制，",
      "    exec 换成 sh 自己的 L1（VmSize 32768）；经 pty 和 windemo 通信",
      "切换进程：switchuvm → install(L1) → 写 TTBR0 + flush_tlb",
      "内核栈：每个 proc 一页 kalloc，trapframe 在栈顶"]
for i, s in enumerate(th):
    text(MX + 16, 606 + i * 17.5, s, 11.2, "#333")
# physical DRAM strip
rect(MX, 750, MW, 330, "#ffffff", "#444", 1.5, 10)
text(MX + 14, 772, "物理 DRAM（S5PV210 DMC0，0x20000000 起 512 MiB）", 13.5, "#111", "start", True)
py = 786
phys = [(26, "0x28400000..   未用（不映射）", GRAY, "#f6f8fa"),
        (40, "0x28000000  帧缓冲保留区：FIMD window 0 / 4 DMA 读", RED, "#fdf0f0"),
        (40, "0x27000000  GUI arena：win32k 合成，CPU 专用", GREEN, "#e8f4e8"),
        (70, "kalloc 页池：windemo 的 28 个用户页 + L2 表 + 内核栈", BLUE, "#e3edfb"),
        (34, "0x20008000  内核映像（roots[] 在 bss）", IND, "#ebedf9"),
        (24, "0x20000000  ATAGs", GRAY, "#f6f8fa")]
for h, t, c, f in phys:
    rect(MX + 16, py, MW - 32, h, f, c, 1.2, 4)
    text(MX + 26, py + h / 2 + 4, t, 11.5, c, "start", True)
    py += h
# little page dots in kalloc
for i in range(28):
    px = MX + 30 + i * 16.5
    rect(px, 786 + 26 + 40 + 40 + 44, 12, 12, TEAL, TEAL, 0.5, 2, 0.85)
text(MX + 26, py + 22, "用户页在 kalloc 池里不连续（kfree 链表顺序），图中小方块只是示意", 10.5, "#666")
text(MX + 26, py + 40, "D-cache 关（SCTLR.C = 0，只开 I-cache）：所有数据访问都直达 DDR", 10.5, "#666")

# VA -> L1/L2 arrows
path([(CX + CW, UY + 12 + 40 + 70 + 40 + 33), (MX - 20, UY + 12 + 40 + 70 + 40 + 33), (MX - 20, 400), (MX - 2, 400)],
     TEAL, 1.6)
path([(CX + CW, UY + 12 + 40 + 35), (MX - 50, UY + 12 + 40 + 35), (MX - 50, 194), (MX - 2, 194)], OR, 1.4, "5 3")
path([(CX + CW, KY + 12 + 58 + 36 + 36 + 35), (MX - 35, KY + 12 + 58 + 36 + 36 + 35), (MX - 35, 260), (MX - 2, 260)],
     RED, 1.4, "5 3")
path([(MX + MW / 2, 544), (MX + MW / 2, 558)], TEAL, 1.4)

# --------------------------------------------------------------- column 3: one repaint
RX, RW = 1320, 760
text(RX + RW / 2, 92, "windemo 重画一个窗口时，数据在这些地址之间怎么走", 15, "#111", "middle", True)
rect(RX, 104, RW, 400, "#ffffff", "#444", 1.5, 10)
steps = [
    (TEAL, "WndProc 收到 WM_PAINT", "GetMessage = W32_GETMSG：线程睡在 win32k 的消息队列 kq，被 post_win 唤醒"),
    (BLUE, "GDI 命令写进 batch[]（用户 bss）", "FillRect / TextOut 只记录命令，VA 0x65C8 起；不碰任何像素"),
    (BLUE, "W32_GDI：内核读用户页", "sys_gdi → copyin：walk(L1[0] → L2) 得 PA，内核按 kva = PA 拷到 arena 临时缓冲"),
    (GREEN, "内核画进 back（arena 0x27xxxxxx）", "back 是窗口自己的离屏表面，用户 VA 里不存在，只能经系统调用改"),
    (GREEN, "W32_ENDPAINT：back → surf → shadow", "window_to_screen 只拷没被上层窗口挡住的部分；damage ∪= 这块"),
    (RED, "present_fn：shadow → 后台 slot", "copy_to_buffer 写 0x28000000 / 0x28200000（不在屏上的那块），再 drm_client_flip"),
    (RED, "VSYNC：FIMD 换到新 slot", "影子寄存器锁存 VIDW00ADD0B0；window 0 DMA 按物理地址读，不经过 MMU"),
]
for i, (c, t, d) in enumerate(steps):
    yy = 132 + i * 52
    badge(RX + 26, yy, i + 1, c)
    text(RX + 46, yy + 5, t, 13, c, "start", True)
    text(RX + 46, yy + 24, d, 11, "#444")
# window table
rect(RX, 520, RW, 250, "#ffffff", GREEN, 1.5, 10)
text(RX + 14, 542, "windemo 的 5 个窗口在 GUI arena 里占多少（800×480，surf + back 各一块）", 13.5, GREEN, "start", True)
hdr = ["窗口", "样式", "大小", "w×h×4", "×2（surf+back）"]
cols = [RX + 16, RX + 130, RX + 380, RX + 490, RX + 610]
for x, h in zip(cols, hdr):
    text(x, 566, h, 11.5, "#111", "start", True)
wins = [("Desktop", "WS_POPUP|WS_BOTTOM", "800×480", 800 * 480 * 4),
        ("File Explorer", "WS_OVERLAPPEDWINDOW", "370×360", 370 * 360 * 4),
        ("System", "WS_OVERLAPPEDWINDOW", "260×118", 260 * 118 * 4),
        ("Tiny210 Terminal", "WS_OVERLAPPEDWINDOW", "480×270", 480 * 270 * 4),
        ("Taskbar", "WS_POPUP|WS_TOPMOST", "800×36", 800 * 36 * 4)]
tot = 0
for i, (n, st, sz, b) in enumerate(wins):
    yy = 588 + i * 20
    text(cols[0], yy, n, 11.2, "#333")
    text(cols[1], yy, st, 10.5, "#555", "start", False, True)
    text(cols[2], yy, sz, 11, "#333", "start", False, True)
    text(cols[3], yy, f"{b / 1024:.0f} KiB", 11, "#333", "start", False, True)
    text(cols[4], yy, f"{2 * b / 1024:.0f} KiB", 11, "#333", "start", False, True)
    tot += 2 * b
sh = 800 * 480 * 4
text(cols[0], 588 + 5 * 20, "shadow（整屏，win32k 一份）", 11.2, "#333")
text(cols[4], 588 + 5 * 20, f"{sh / 1024:.0f} KiB", 11, "#333", "start", False, True)
tot += sh
text(cols[0], 588 + 6 * 20 + 6, "合计", 11.5, GREEN, "start", True)
text(cols[4], 588 + 6 * 20 + 6, f"{tot / 1048576:.1f} MiB / 16 MiB", 11.5, GREEN, "start", True, True)
text(RX + 16, 588 + 7 * 20 + 14, "win_alloc 按页串分配（向上取整到 4 KiB）；W32_MOVE 改大小时重新分配两块。", 10.8, "#666")
# contrast
rect(RX, 786, RW, 160, "#ffffff", OR, 1.5, 10)
text(RX + 14, 808, "对照：drmtest（用户态 DRM master）把显存映射进自己的地址空间", 13.5, OR, "start", True)
cs = ["MAP_DUMB 给 offset = slot × 0x200000 → mmap(card0) → kms_mmap → remap_pfn_range",
      "mmap_find_area 从 0x10000000 找空的 1 MiB 段：L1[0x100..0x101] = 0x28000000 段（AP=11 用户可写）",
      "L1[0x102..0x103] = 0x28200000 段；用户直接写像素，再 PAGE_FLIP",
      "fork 时 uvmcopy 直接复制这些 L1 项：父子共享同一块显存（MAP_SHARED 语义）",
      "windemo 没有这些：它的像素全在内核的 arena 里，靠系统调用间接画"]
for i, s in enumerate(cs):
    text(RX + 16, 832 + i * 21, s, 11.2, "#333")
# why
rect(RX, 962, RW, 118, "#fdecea", RED, 1.3, 10)
text(RX + 14, 984, "为什么 windemo 碰不到显存", 13.5, RED, "start", True)
ws = ["L1[0x270..0x283] 是从内核 L1 拷来的特权段（AP=01）：用户态读写直接权限 fault，进程被杀",
      "所以应用画错（坐标越界）只会被内核裁掉；内核里画错才会越界（例如 compose 负长度 memmove",
      "  从 arena 读穿到 0x28400000，2026-12-06 已修）"]
for i, s in enumerate(ws):
    text(RX + 16, 1008 + i * 21, s, 11.2, "#333")

H = max(ubot + 60, 1100)
svg = (f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" viewBox="0 0 {W} {H}" '
       f"font-family=\"'PingFang SC','Hiragino Sans GB','Noto Sans CJK SC','WenQuanYi Zen Hei','Helvetica Neue',"
       f"Arial,sans-serif\" font-size=\"13\"><defs><marker id=\"ar\" viewBox=\"0 0 10 10\" refX=\"9\" refY=\"5\" "
       f"markerWidth=\"7\" markerHeight=\"7\" orient=\"auto-start-reverse\"><path d=\"M0,0 L10,5 L0,10 z\" "
       f"fill=\"context-stroke\"/></marker></defs><rect width=\"{W}\" height=\"{H}\" fill=\"#fafbfc\"/>\n"
       + "\n".join(out) + "\n</svg>\n")
with open(sys.argv[1] if len(sys.argv) > 1 else "windemo-vm.svg", "w", encoding="utf-8") as f:
    f.write(svg)
