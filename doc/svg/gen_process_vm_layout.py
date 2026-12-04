#!/usr/bin/env python3
"""Where the camera frames, the display memory (scanout) and the HVS
registers sit: camview's virtual address space (TTBR0, EL0), the kernel half
(TTBR1), physical memory, and the VideoCore bus addresses the DMA masters use.

Values from include/uapi/camera.h, include/kernel/mm.h, kernel/memlayout.h,
unicam.c, bcm2835-dma.c, vc4_native.c and the 2026-12-04 board log
(scanout pa=0x06000000, 8192 KiB).  The user mmap addresses are worked out
from the top-down mmap order (libc.so, /dev/video0, malloc > 128 KiB ...).

  python3 doc/svg/gen_process_vm_layout.py doc/svg/process-vm-camera-hvs.svg
"""
import sys

W, H = 1900, 1262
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


def rect(x, y, w, h, fill="#fff", stroke="#888", sw=1.4, rx=6, dash=None):
    d = f' stroke-dasharray="{dash}"' if dash else ""
    out.append(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="{rx}" fill="{fill}" '
               f'stroke="{stroke}" stroke-width="{sw}"{d}/>')


def path(pts, c, sw=1.8, dash=None, end=True, start=False):
    d = f' stroke-dasharray="{dash}"' if dash else ""
    p = " L".join(f"{x},{y}" for x, y in pts)
    m = (' marker-end="url(#ar)"' if end else "") + (' marker-start="url(#ar)"' if start else "")
    out.append(f'<path d="M{p}" fill="none" stroke="{c}" stroke-width="{sw}"{d}{m}/>')


def badge(x, y, n, c, r=10):
    out.append(f'<circle cx="{x}" cy="{y}" r="{r}" fill="{c}"/>')
    text(x, y + 4, str(n), 11, "#fff", "middle", True)


def ascii_(s):
    return all(ord(ch) < 128 for ch in s)


# ------------------------------------------------------------------ header
text(W / 2, 38, "摄像头帧、显存（scanout）、HVS 寄存器在地址空间里的位置：camview 进程 VA → 内核 VA → 物理地址 → VideoCore 总线地址",
     22, "#111", "middle", True)
text(W / 2, 62, "AArch64 两张页表：TTBR0 = 进程（0 .. 256 GiB，EL0 可访问），TTBR1 = 内核（KERNBASE 起，EL0 访问即 fault）· "
     "高地址在上 · 方块高度不按比例 · 板上 vpu-boot + vc4_native 全接管 + camview", 12.5, "#555", "middle")

# columns
AX, AW = 228, 300          # VA boxes (address labels right-aligned at AX-8)
PX, PW = 690, 270          # PA boxes (PA / bus labels on the right)
CX, CW = 1150, 720         # explanation cards


def seg(x, w, y, h, title, lines, c, fill, dash=None, tsize=12.5):
    rect(x, y, w, h, fill, c, 1.4, 5, dash)
    text(x + 10, y + 17, title, tsize, c, "start", True)
    for i, l in enumerate(lines):
        text(x + 10, y + 33 + i * 15, l, 10.5, "#333", "start", False, ascii_(l))


def addr(x, y, s, c="#222", sub=None, anchor="end"):
    text(x, y + 4, s, 11, c, anchor, True, True)
    if sub:
        text(x, y + 17, sub, 9.5, GRAY, anchor)


def tick(x0, x1, y, c="#999"):
    out.append(f'<line x1="{x0}" y1="{y}" x2="{x1}" y2="{y}" stroke="{c}" stroke-width="1"/>')


# ======================================================= column A: virtual
text(AX + AW / 2 - 100, 98, "虚拟地址（camview 进程看到的 + 内核看到的）", 15, "#111", "middle", True)

# ---- kernel half (TTBR1)
rect(16, 110, 530, 580, "#f6f0fd", PURPLE, 1, 10)
text(28, 130, "TTBR1：内核空间", 14, PURPLE, "start", True)
text(28, 147, "EL0（camview）访问 → 权限 fault", 10.5, RED)
text(28, 162, "只有陷入内核（系统调用 / IRQ）才用", 10.5, "#555")

y = 176
addr(AX - 8, y, "0xffffffc000000000", sub="MAXVA = KERNBASE + 256 GiB")
seg(AX, AW, y, 30, "内核栈 KSTACK(p)，各带 guard 页", [], GRAY, "#f2f2f2", tsize=11.5)
y += 30
seg(AX, AW, y, 22, "…", [], "#bbb", "#fafafa", "3 3")
y += 22
seg(AX, AW, y, 28, "ARM local（core 定时器、mailbox IRQ）", [], GRAY, "#f2f2f2", tsize=11.5)
addr(AX - 8, y + 28, "0xffffff8040000000")
y += 28
K_PERI = y
seg(AX, AW, y, 150, "外设窗口  Device-nGnRE（PA 0x3F000000）", [], PURPLE, "#efe4fb")
rows = [("+0x801000", "Unicam CSI1 寄存器", OR), ("+0x402000", "HVS dlist SRAM（4 KiB）", RED),
        ("+0x400000", "HVS 寄存器 DISPCTRL…DISPLIST1", RED), ("+0x007000", "DMA：ch4 +0x400 · ch5 +0x500", GREEN)]
for i, (o, t, c) in enumerate(rows):
    ry = y + 26 + i * 30
    rect(AX + 8, ry, AW - 16, 26, "#fff", c, 1.1, 4)
    text(AX + 14, ry + 17, o, 10.5, c, "start", True, True)
    text(AX + 92, ry + 17, t, 10.5, "#222")
K_HVS = y + 26 + 2 * 30 + 13
addr(AX - 8, y + 150, "0xffffff803f000000", sub="= KERNBASE + 0x3F000000")
addr(AX - 8, K_HVS - 4, "0xffffff803f400000", RED)
y += 150
seg(AX, AW, y, 22, "线性映射：内核 VA = KERNBASE + PA", [], "#bbb", "#fafafa", "3 3", tsize=10.5)
y += 22
K_CAM = y
seg(AX, AW, y, 58, "CAMDMA 2 MiB  Normal-NC（内核别名）", ["slot0 +0 · slot1 +0x80000 · dummy +0x100000",
                                                      "unicam 只读它查帧头，不写"], OR, "#fff1e0")
addr(AX - 8, y + 58, "0xffffff8007200000", OR)
y += 58
K_SCAN = y
seg(AX, AW, y, 50, "scanout ×2 = 显存（8 MiB，cacheable）", ["帧0 +0 · 帧1 +0x384000（1280×720×4）",
                                                       "win32k 用 ch4 把 shadow 拷进来"], RED, "#fde8e8")
addr(AX - 8, y + 50, "0xffffff8006000000", RED)
y += 50
K_BUD = y
seg(AX, AW, y, 74, "buddy 页（PA 由分配器定）", ["win32k shadow 3.6 MiB（cached）",
                                           "overlay 缓冲 ×3：300 KiB → 各 512 KiB",
                                           "store_cb 1 页 · 进程页的内核别名"], TEAL, "#e0f4f1")
addr(AX - 8, y + 40, "KERNBASE + PA", TEAL)
y += 74
seg(AX, AW, y, 28, "内核映像 text / data / bss", [], GRAY, "#f2f2f2", tsize=11.5)
addr(AX - 8, y + 28, "0xffffff8000080000")
y += 28
seg(AX, AW, y, 24, "", [], "#bbb", "#fafafa", "3 3")
addr(AX - 8, y + 24, "0xffffff8000000000", PURPLE, sub="KERNBASE（= PA 0）")

# break
text(AX + AW / 2, 706, "⋮  非规范地址空洞（0x0000004000000000 .. KERNBASE）  ⋮", 11, GRAY, "middle")

# ---- user half (TTBR0)
rect(16, 718, 530, 520, "#eef5fc", BLUE, 1, 10)
text(28, 738, "TTBR0：camview 进程", 14, BLUE, "start", True)
text(28, 755, "每个进程一张，切进程换 TTBR0", 10.5, "#555")

y = 768
addr(AX - 8, y, "0x0000004000000000", sub="TTBR0 上限 256 GiB")
seg(AX, AW, y, 30, "256 MiB 保留 / guard（不分配）", [], GRAY, "#f2f2f2", tsize=11.5)
y += 30
addr(AX - 8, y, "0x0000003ff0000000", BLUE, sub="MMAP_TOP = CAM_MMAP_BASE")
seg(AX, AW, y, 26, "libc.so 44 KiB（ld-xv6 第一个 mmap）", [], BLUE, "#fff", tsize=11.5)
y += 26
U_CAM = y
seg(AX, AW, y, 58, "/dev/video0 mmap 1 MiB", ["PROT_READ · MAP_SHARED · cacheable",
                                             "slot0 +0 · slot1 +0x80000"], OR, "#fff1e0")
addr(AX - 8, y + 4, "≈0x3fefff5000", OR)
y += 58
seg(AX, AW, y, 26, "cam.frame 516 KiB（read() 回退才用）", [], GRAY, "#fff", tsize=11.5)
addr(AX - 8, y + 4, "≈0x3fefef5000", OR)
y += 26
U_PIC = y
seg(AX, AW, y, 58, "pic[0..2]：320×240×4 = 300 KiB ×3", ["malloc > 128 KiB → 匿名 mmap", "convert 写，OverlayFrame 交给内核"],
    TEAL, "#e0f4f1")
addr(AX - 8, y + 4, "≈0x3fefe74000", TEAL)
addr(AX - 8, y + 58, "≈0x3fefd90000", TEAL)
y += 58
seg(AX, AW, y, 52, "↓ 之后的 mmap 继续往下", [], "#bbb", "#fafafa", "3 3", tsize=11)
addr(AX - 8, y + 52, "0x0000001000000000", BLUE, sub="MMAP_MIN 64 GiB")
y += 52
seg(AX, AW, y, 30, "⋮  空", [], "#bbb", "#fafafa", "3 3", tsize=11)
y += 30
seg(AX, AW, y, 46, "堆 ↑ sbrk", ["小 malloc：capture 线程栈 16 KiB、win32 结构"], BLUE, "#fff")
y += 46
seg(AX, AW, y, 28, "用户栈 16 KiB + guard 页", [], BLUE, "#fff", tsize=11.5)
y += 28
seg(AX, AW, y, 26, "ld-xv6.so（PT_INTERP）", [], BLUE, "#fff", tsize=11.5)
y += 26
seg(AX, AW, y, 30, "camview 代码 / 数据（PIE，base 0）", [], BLUE, "#fff", tsize=11.5)
addr(AX - 8, y + 30, "0x0000000000000000")
y += 30
text(AX + AW / 2, y + 22, "进程里没有：显存、HVS 寄存器、dlist", 12, RED, "middle", True)

# ======================================================= column B: physical
text(PX + PW / 2 + 40, 98, "物理地址（ARM）· 总线地址（VideoCore / DMA 用）", 15, "#111", "middle", True)
LX = PX + PW + 8


def paddr(y, pa, bus=None, c="#222"):
    text(LX, y + 4, pa, 11, c, "start", True, True)
    if bus:
        text(LX, y + 18, bus, 10, GRAY, "start", False, True)


y = 176
seg(PX, PW, y, 28, "ARM local 外设", [], GRAY, "#f2f2f2", tsize=11.5)
paddr(y + 28, "0x40000000")
y += 28 + 34
P_PERI = y
seg(PX, PW, y, 150, "BCM2837 外设（总线 0x7E000000）", [], PURPLE, "#efe4fb")
prow = [("Unicam CSI1", "0x3F801000", "bus 0x7E801000", OR), ("HVS dlist SRAM", "0x3F402000", "bus 0x7E402000", RED),
        ("HVS 寄存器", "0x3F400000", "bus 0x7E400000", RED), ("DMA ch4 / ch5", "0x3F007400/500", "bus 0x7E007400/500", GREEN)]
for i, (t, pa, bus, c) in enumerate(prow):
    ry = y + 26 + i * 30
    rect(PX + 8, ry, PW - 16, 26, "#fff", c, 1.1, 4)
    text(PX + 14, ry + 17, t, 10.5, c, "start", True)
    text(PX + PW - 14, ry + 17, pa, 10.5, "#222", "end", False, True)
P_HVS = y + 26 + 2 * 30 + 13
paddr(y + 150, "0x3F000000", "bus 0x7E000000")
text(LX, P_HVS + 4, "← 只能 ch5 DMA 写", 10.5, RED, "start", True)
text(LX, P_HVS + 18, "ARM store 会卡死该核", 10, RED)
y += 150
seg(PX, PW, y, 64, "RAM 高段：buddy 页", ["vpu-boot 交给 ARM 的 RAM", "其余给 VideoCore（GPU 内存）"], TEAL, "#e0f4f1",
    "4 3")
y += 64
P_CAR = y
seg(PX, PW, y, 24, "MODAREA（.ko）", [], GRAY, "#f2f2f2", tsize=11)
paddr(y + 24, "0x07400000")
paddr(y - 2, "0x07600000", "carve-out 结束")
y += 24
P_CAM = y
seg(PX, PW, y, 64, "CAMDMA 2 MiB（不进 buddy）", ["slot0 0x07200000 · slot1 0x07280000", "dummy 0x07300000（丢帧时写这里）"],
    OR, "#fff1e0")
paddr(y + 64, "0x07200000", "bus 0xC7200000 ← Unicam 写", OR)
y += 64
seg(PX, PW, y, 24, "RAMDISK", [], GRAY, "#f2f2f2", tsize=11)
paddr(y + 24, "0x07000000")
y += 24
seg(PX, PW, y, 26, "buddy …", [], TEAL, "#e0f4f1", "4 3", tsize=11)
y += 26
P_SCAN = y
seg(PX, PW, y, 54, "scanout = 显存 8 MiB（buddy）", ["帧0 0x06000000 · 帧1 0x06384000", "就是普通 DDR，没有独立显存"], RED,
    "#fde8e8")
paddr(y + 54, "0x06000000", "bus 0xC6000000 ← HVS 读", RED)
y += 54
P_BUD = y
seg(PX, PW, y, 118, "buddy 页（地址不固定）", ["win32k shadow · overlay 缓冲 ×3", "store_cb · 页表 · 内核栈",
                                         "camview 的 pic[] / 堆 / 栈的物理页", "HVS 读 overlay：bus 0xC0000000|PA",
                                         "ch5 读 store_cb：bus 0xC0000000|PA"], TEAL, "#e0f4f1")
y += 118
seg(PX, PW, y, 28, "内核映像", [], GRAY, "#f2f2f2", tsize=11.5)
paddr(y + 28, "0x00080000")
y += 28
seg(PX, PW, y, 14, "", [], "#bbb", "#fafafa", "3 3")
paddr(y + 14, "0x00000000")
text(PX + PW / 2, y + 44, "总线地址：RAM = 0xC0000000 | PA（L2 不缓存别名）", 11, "#333", "middle")
text(PX + PW / 2, y + 60, "外设 = PA − 0x3F000000 + 0x7E000000", 11, "#333", "middle")

# ======================================================= mapping arrows
XR, XL = AX + AW, PX
# kernel periph -> phys periph
path([(XR, K_HVS), (XL, P_HVS)], PURPLE, 1.6, "5 3")
text((XR + XL) / 2, K_HVS + 18, "Device 映射（vc4_native 不用它写）", 10, PURPLE, "middle")
# kernel CAMDMA -> phys CAMDMA
path([(XR, K_CAM + 30), (XR + 40, K_CAM + 30), (XR + 40, P_CAM + 30), (XL, P_CAM + 30)], OR, 1.6, "5 3")
# kernel scanout -> phys scanout
path([(XR, K_SCAN + 25), (XR + 70, K_SCAN + 25), (XR + 70, P_SCAN + 25), (XL, P_SCAN + 25)], RED, 1.6, "5 3")
# kernel buddy -> phys buddy
path([(XR, K_BUD + 37), (XR + 100, K_BUD + 37), (XR + 100, P_BUD + 30), (XL, P_BUD + 30)], TEAL, 1.6, "5 3")
# user camera -> phys CAMDMA (solid)
path([(XR, U_CAM + 29), (XR + 25, U_CAM + 29), (XR + 25, P_CAM + 46), (XL, P_CAM + 46)], OR, 2.4)
text(XR + 30, U_CAM + 22, "remap_pfn_range", 10, OR, "start", True, True)
text(XR + 30, U_CAM + 46, "同一物理页的第 2 个别名", 10, OR, "start", True)
# user pic -> phys buddy (solid)
path([(XR, U_PIC + 29), (XR + 130, U_PIC + 29), (XR + 130, P_BUD + 62), (XL, P_BUD + 62)], TEAL, 2.4)
text(XR + 136, U_PIC + 46, "缺页时从 buddy 取页", 10, TEAL, "start", True)
text(PX, 880, "实线 = 进程页表（TTBR0）· 虚线 = 内核页表（TTBR1）", 10.5, "#333")

# ======================================================= column C: cards
text(CX + CW / 2, 98, "一帧画面怎么在这些地址之间走（camview -O）", 15, "#111", "middle", True)
cy = 112
rect(CX, cy, CW, 330, "#fff", GRAY, 1.2, 10)
STEPS = [
    (1, OR, "Unicam DMA 写帧", "写 bus 0xC7200000 + n·0x80000（PA 0x07200000 起的 slot n）"),
    (2, OR, "capture 线程 DQBUF 后直接读", "用户 VA ≈0x3fefef5000 + n·0x80000：同一物理页，不拷贝；cacheable，DQBUF 时 invalidate"),
    (3, TEAL, "convert 去马赛克", "读 slot（RAW10）→ 写 pic[back]（用户匿名页，cacheable）"),
    (4, TEAL, "OverlayFrame → W32_OVERLAY", "内核 copyin：pic（TTBR0）→ overlay 缓冲 i（KERNBASE+PA），再 clean dcache"),
    (5, PURPLE, "ch5 改 dlist 的 overlay 指针字", "store_cb：src = bus(store_pa+64)，dst = 0x7E402000 + 4·k，值 = 0xC0000000|PA(缓冲 i)"),
    (6, RED, "HVS 每行按 list 取像素", "桌面：bus 0xC6000000 / 0xC6384000；overlay：0xC0000000|PA(缓冲 i) → PV2 → HDMI"),
]
for i, (n, c, t, d) in enumerate(STEPS):
    sy = cy + 30 + i * 50
    badge(CX + 24, sy, n, c, 11)
    text(CX + 44, sy + 5, t, 13, c, "start", True)
    text(CX + 44, sy + 24, d, 11, "#333")
cy += 342

rect(CX, cy, CW, 230, "#fff", PURPLE, 1.2, 10)
text(CX + 16, cy + 24, "同一块东西的几个地址", 14, PURPLE, "start", True)
cols = [CX + 16, CX + 132, CX + 300, CX + 468, CX + 600]
hdr = ["", "camview VA", "内核 VA", "PA", "总线（谁用）"]
for x, h in zip(cols, hdr):
    text(x, cy + 50, h, 11.5, "#111", "start", True)
tick(CX + 12, CX + CW - 12, cy + 58, "#ccc")
TAB = [("摄像头 slot", "≈0x3fefef5000", "0xffffff8007200000", "0x07200000", "0xC7200000 Unicam", OR),
       ("显存 scanout", "—", "0xffffff8006000000", "0x06000000", "0xC6000000 HVS", RED),
       ("overlay 缓冲 i", "—（pic[] 拷过去）", "KERNBASE + PA", "buddy", "0xC0…|PA HVS", TEAL),
       ("HVS 寄存器", "—", "0xffffff803f400000", "0x3F400000", "0x7E400000 ch5", RED),
       ("dlist 字 k", "—", "0xffffff803f402000+4k", "0x3F402000+4k", "0x7E402000+4k ch5", RED),
       ("store_cb", "—", "KERNBASE + store_pa", "buddy 1 页", "0xC0…|PA ch5 读", GREEN)]
for i, row in enumerate(TAB):
    ry = cy + 78 + i * 25
    c = row[5]
    text(cols[0], ry, row[0], 11, c, "start", True)
    for x, v in zip(cols[1:], row[1:5]):
        text(x, ry, v, 10, "#222" if v != "—" else GRAY, "start", False, ascii_(v))
cy += 242

rect(CX, cy, CW, 200, "#fff", RED, 1.2, 10)
text(CX + 16, cy + 24, "为什么进程里看不到显存和 HVS 寄存器", 14, RED, "start", True)
WHY = ["· 它们只在 TTBR1（内核半边）有映射，EL0 碰一下就是权限 fault；进程只能通过系统调用让内核做。",
       "· 显存不是独立芯片，是 buddy 分出的 8 MiB 普通 DDR；win32k 是唯一的 KMS 客户端，camview 不 mmap 它",
       "  （/dev/dri/card0 的 dumb 对象 mmap 只给别的 DRM 客户端，且是 Normal-NC）。",
       "· HVS 寄存器虽然在内核有 Device 映射，但 vpu-boot 下 ARM 直接 store 会卡死该核，",
       "  所以 vc4_native 一律用 ch5 DMA，以总线地址 0x7E40xxxx 写（DISPECTRL / DISPLIST1 / dlist）。",
       "· 摄像头 slot 是唯一同时映射进进程的硬件缓冲：用户别名 cacheable + 只读，内核别名 Normal-NC。"]
for i, l in enumerate(WHY):
    text(CX + 16, cy + 50 + i * 24, l, 11.5, "#333")
cy += 212

rect(CX, cy, CW, 96, "#fafafa", "#bbb", 1, 10)
NOTE = ["用户 mmap 地址（≈）按调用顺序推算：mmap 自 MMAP_TOP 向下找空位，依次是 libc.so（0xb000）、",
        "/dev/video0（1 MiB）、cam.frame（0x81000）、pic[0..2]（各 0x4c000）；板上未打印，换启动参数可能变。",
        "scanout pa=0x06000000（8192 KiB）取自 2026-12-04 板上日志。overlay 缓冲 / shadow / store_cb 的 PA 每次启动不同。",
        "源码：include/uapi/camera.h · include/kernel/mm.h · kernel/memlayout.h · unicam.c · vc4_native.c · bcm2835-dma.c"]
for i, l in enumerate(NOTE):
    text(CX + 14, cy + 22 + i * 20, l, 10.5, "#555")

svg = (f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" viewBox="0 0 {W} {H}" '
       f"font-family=\"'PingFang SC','Hiragino Sans GB','Noto Sans CJK SC','WenQuanYi Zen Hei','Helvetica Neue',"
       f"Arial,sans-serif\" font-size=\"13\"><defs><marker id=\"ar\" viewBox=\"0 0 10 10\" refX=\"9\" refY=\"5\" "
       f"markerWidth=\"7\" markerHeight=\"7\" orient=\"auto-start-reverse\"><path d=\"M0,0 L10,5 L0,10 z\" "
       f"fill=\"context-stroke\"/></marker></defs><rect width=\"{W}\" height=\"{H}\" fill=\"#fafbfc\"/>\n"
       + "\n".join(out) + "\n</svg>\n")
open(sys.argv[1] if len(sys.argv) > 1 else "doc/svg/process-vm-camera-hvs.svg", "w", encoding="utf-8").write(svg)
