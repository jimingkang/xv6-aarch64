#!/usr/bin/env python3
"""xv6 DRM/KMS architecture on the Pi 3: clients (user-space DRM, the
in-kernel win32k client, legacy fbdev), the tiny DRM core (drm_drv.c), the
vc4 KMS driver (vc4_firmware_kms.c: fixed object model, ioctls, single
master, backend choice) and its three backends (native HVS, vpu-boot buddy,
firmware), plus one call-chain panel per operation.  Checked against the
2026-12-04 sources.

  python3 doc/svg/gen_drm_kms_arch.py doc/svg/drm-kms-arch.svg
"""
import sys

W, H = 2000, 1000
MONO = "Menlo,'SF Mono',Consolas,'DejaVu Sans Mono',monospace"
TEAL, BLUE, PURPLE, RED, OR, GREEN, GRAY, IND = (
    "#00796b", "#1f5fae", "#7b3fb3", "#c62828", "#c25a00", "#2e7d32", "#57606a", "#3949ab")
FN = "#6a3fb5"          # function-call labels
out = []


def esc(s):
    return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def text(x, y, s, size=12, fill="#333", anchor="start", bold=False, mono=False):
    fam = f' font-family="{MONO}"' if mono else ""
    out.append(f'<text x="{x}" y="{y}" font-size="{size}" fill="{fill}" text-anchor="{anchor}" '
               f'font-weight="{"bold" if bold else "normal"}"{fam}>{esc(s)}</text>')


def rect(x, y, w, h, fill="#fff", stroke="#888", sw=1.6, rx=9, op=1, dash=None):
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
    text(x, y + 4.2, str(n), 11 if n < 10 else 10, "#fff", "middle", True)


def label(x, y, steps, s, c, fn=None, fn_dy=22):
    """Badges + bold label above a line; function call (mono, purple) below."""
    for i, (n, bc) in enumerate(steps):
        badge(x + 11 + i * 25, y - 4, n, bc)
    text(x + 11 + len(steps) * 25 + 4, y + 1, s, 13, c, "start", True)
    if fn:
        text(x, y + fn_dy, fn, 11, FN, "start", False, True)


def box(x, y, w, h, title, lines, c, fill="#fff"):
    rect(x, y, w, h, fill, c, 1.6, 9)
    text(x + w / 2, y + 22, title, 14.5, c, "middle", True)
    for i, l in enumerate(lines):
        mono = all(ord(ch) < 128 for ch in l)
        text(x + w / 2, y + 42 + i * 17, l, 11.5, "#3b3b3b" if mono else "#333", "middle", False, mono)


def layer(y, h, title, subs, c, fill):
    rect(24, y, 1300, h, fill, c, 1, 12, 0.45)
    text(40, y + 22, title, 14, c, "start", True)
    for i, s in enumerate(subs):
        text(40, y + 40 + i * 16, s, 11, "#666")


def corner_badges(x, y, steps):
    for i, (n, c) in enumerate(steps):
        badge(x + 4 + i * 24, y + 2, n, c)



def band(y, h, title, subs, c, fill):
    rect(24, y, W - 48, h, fill, c, 1, 12, 0.45)
    text(40, y + 22, title, 14, c, "start", True)
    for i, s in enumerate(subs):
        text(40, y + 40 + i * 16, s, 11, "#666")


def card(x, y, w, h, title, lines, c, fill="#fff", tsize=13.5, lsize=11.5, mono_lines=False, n=None):
    rect(x, y, w, h, fill, c, 1.5, 8)
    tx = x + 12
    if n is not None:
        badge(x + 16, y + 16, n, SC[n], 10)
        tx = x + 32
    text(tx, y + 21, title, tsize, c, "start", True)
    for i, l in enumerate(lines):
        mono = mono_lines or all(ord(ch) < 128 for ch in l)
        text(x + 12, y + 40 + i * 16.5, l, lsize, "#333", "start", False, mono)


def tag(x, y, n, s=None, c=None, anchor="start"):
    if s:
        tw = sum(12 if ord(ch) > 0x2000 else 6.6 for ch in s) + 8
        bx = x + 10 if anchor == "start" else x - 10 - tw
        rect(bx, y - 9, tw, 18, "#ffffff", "#ffffff", 0, 4, 0.92)
    badge(x, y, n, SC[n], 10)
    if s:
        if anchor == "start":
            text(x + 14, y + 4, s, 11, c or SC[n], "start", True)
        else:
            text(x - 14, y + 4, s, 11, c or SC[n], "end", True)




STEPS = [(0, "注册 card0", PURPLE), (1, "选后端", PURPLE), (2, "open（用户）", BLUE), (3, "dumb 缓冲 + mmap", BLUE),
         (4, "PAGE_FLIP", BLUE), (5, "close", BLUE), (6, "内核客户端接管", TEAL), (7, "翻页 / 光标 / overlay", TEAL),
         (8, "释放", TEAL), (9, "fbdev", OR), (10, "三种后端翻页", RED)]
SC = {n: c for n, s, c in STEPS}

# --------------------------------------------------------------- header
text(W / 2, 38, "xv6 DRM/KMS 架构：一个极简 DRM 核心 + vc4 KMS 驱动，三类客户端争一个 master，三种后端做翻页",
     23, "#111", "middle", True)
text(W / 2, 62, "drm_drv.c（94 行）只做 /dev/dri/card0 分发；vc4_firmware_kms.c（798 行）= 对象模型 + ioctl + 内核客户端 API；"
     "vc4_native.c / bcm2708_fb.c = 后端 · 板上 2026-12-04：vpu-boot + vpunative=1 → native 后端", 12.5, "#555", "middle")
SX0, SDX = 150, 170
for i in range(len(STEPS) - 1):
    out.append(f'<line x1="{SX0 + i * SDX + 13}" y1="88" x2="{SX0 + (i + 1) * SDX - 13}" y2="88" '
               f'stroke="#c9ced6" stroke-width="2"/>')
for i, (n, s, c) in enumerate(STEPS):
    out.append(f'<circle cx="{SX0 + i * SDX}" cy="88" r="12" fill="{c}"/>')
    text(SX0 + i * SDX, 92.6, str(n), 12 if n < 10 else 11, "#fff", "middle", True)
    text(SX0 + i * SDX, 112, s, 11.5, "#555", "middle")

# --------------------------------------------------------------- layers
band(128, 222, "客户端", ["谁要显示", "（同一时间", "只有一个", "master）"], TEAL, "#e4f5f2")
band(366, 118, "DRM 核心", ["drm_drv.c"], GREEN, "#e8f4e8")
band(500, 258, "vc4 KMS 驱动", ["vc4_firmware", "_kms.c", "", "struct", "vc4_firmware_kms", "vc4（全局一个）"], BLUE,
     "#e3edfb")
band(774, 186, "后端", ["真正改硬件", "的地方"], IND, "#ebedf9")
band(976, 92, "硬件", ["BCM2837"], RED, "#fdf0f0")

# ---- clients
card(190, 140, 560, 162, "用户态 DRM 客户端（drmtest.c · camdrm.c）", [
    "open(\"/dev/dri/card0\")  → 成为 master",
    "GETRESOURCES / GETCONNECTOR：1 个 CRTC、1 个 HDMI 连接器、1 个模式",
    "CREATE_DUMB ×2 → MAP_DUMB → mmap（Normal-NC，直接画显存）",
    "ADDFB ×2 → 画后台那块 → PAGE_FLIP（同步：vblank 之后才返回）",
    "WAIT_VBLANK · VC4_V3D_INFO / QPU_SELFTEST（v3d）",
    "close → 回到 buffer 0，释放 master"], BLUE, lsize=11)
for n, yy in ((2, 176), (3, 209), (4, 225), (5, 258)):
    badge(736, yy - 4, n, SC[n], 8)
card(770, 140, 560, 162, "内核客户端 win32k（drm_client_*，include/kernel/drm_client.h）", [
    "ensure_display → drm_client_acquire：master = &vc4_kclient_file",
    "拿到两块 scanout 的 kva / pa、stride、cached、hw_cursor、backend",
    "present_fn → drm_client_flip(b)：每帧最多一次",
    "drm_client_cursor_set / move：光标平面（native = HVS 平面）",
    "drm_client_overlay_buffer / set：camview -O 视频平面（仅 native）",
    "最后一个窗口关掉 → drm_client_release：用户态才能再 open"], TEAL, lsize=11)
for n, yy in ((6, 176), (7, 209), (8, 258)):
    badge(1316, yy - 4, n, SC[n], 8)
card(1350, 140, 610, 162, "旧 fbdev 客户端 /dev/fb0（gui · mmaptest · 控制台）", [
    "fb_open → vc4_kms_try_native：让 fb0 映射到会留在屏上的那块",
    "fb_mmap → fb_scan：native → 两块 native scanout；",
    "                    vpu-boot buddy → buddy 帧；否则固件 fb",
    "remap_pfn_range（Normal-NC）",
    "不是 master：和 master 画同一块显存（Linux fbdev 仿真同理）",
    "bcm2708_fb.c 同时也是 firmware / buddy 后端"], OR, lsize=11)
badge(1946, 172, 9, SC[9], 8)
rect(190, 310, 1770, 32, "#fdecea", RED, 1.2, 6)
text(1075, 331, "单一 master：kms->master = 用户的 drm_file 或 &vc4_kclient_file；有 master 时第二个 open / acquire 返回 -1"
     " —— 所以 win32k 运行时 drmtest / camdrm 打不开 card0，反之亦然", 12, RED, "middle", True)

# ---- DRM core
card(190, 378, 820, 96, "drm_drv.c：card0 字符设备，只做分发", [
    "drm_dev_register → register_chrdev(DRM = 10, \"dri/card0\", &drm_fops) + device_register（class \"drm\"）",
    "drm_fops：open / release / ioctl / mmap / poll  →  card0->driver->{open, postclose, ioctl, mmap, poll}",
    "只支持一个设备（static card0）· 没有 master 认证、没有 event 队列、没有 GEM 公共层"], GREEN, lsize=11)
card(1040, 378, 920, 96, "数据结构（include/kernel/drm.h · include/uapi/drm.h）", [
    "drm_device{name, devnode, major, minor, driver, dev_private}  ·  drm_driver{open, postclose, ioctl, mmap, poll}",
    "drm_file{objects[2], framebuffers[2], object_count}：每个打开者最多 2 个 GEM、2 个 FB",
    "ioctl 号 0x6400..0x6409（VERSION … WAIT_VBLANK），结构体与 Linux 同名但固定大小"], GREEN, lsize=11)

# ---- vc4 KMS driver
card(190, 512, 520, 236, "KMS 对象模型（固定，不可配置）", [
    "CRTC id 1  ── encoder id 3 ── connector id 2",
    "connector：HDMI-A，connected，1 个模式",
    "  （vc4_fill_mode：scanout 宽高，固定 60 Hz）",
    "GEM dumb：handle = slot + 1，最多 2 个",
    "  paddr = scanout.base + slot · frame_bytes",
    "  不分配内存：就是那两块 scanout",
    "  mmap_offset = slot · PGROUNDUP(frame_bytes)",
    "FB：fb_id = 0x100 + slot；宽高 / pitch / bpp",
    "  必须等于 scanout，depth 24（XRGB8888）",
    "current_fb：PAGE_FLIP 成功后记下",
    "没有 plane 对象：光标 / overlay 只给内核客户端"], BLUE, lsize=11)
card(730, 512, 480, 236, "vc4_ioctl（12 个）", [
    "VERSION            名字 \"vc4\"",
    "MODE_GETRESOURCES  1 CRTC / 1 conn / 1 enc",
    "MODE_GETCONNECTOR  HDMI-A + mode",
    "MODE_GETCRTC       当前 fb_id + mode",
    "MODE_CREATE_DUMB   取一块 scanout slot",
    "MODE_MAP_DUMB      返回 mmap offset",
    "MODE_ADDFB / RMFB  fb_id ↔ slot",
    "MODE_PAGE_FLIP     commit_lock → 后端翻页",
    "WAIT_VBLANK        后端 sequence",
    "VC4_V3D_INFO / VC4_QPU_SELFTEST（vc4_v3d.c）",
    "mmap：vc4_mmap → remap_pfn_range NC",
    "poll：总是 POLLOUT（翻页同步，无 event）"], BLUE, lsize=10.5, mono_lines=True)
card(1230, 512, 730, 112, "状态与锁", [
    "lock（spinlock）：master、current_fb、native / vpu_buddy / kclient 这些标志",
    "commit_lock（mutex）：串行化一切会睡的提交：翻页、光标、overlay、后端选择",
    "scanout（bcm2708_fb_info）：宽高、pitch、base、frame_bytes —— 后端换了就换这里",
    "fw_cursor / fw_cursor_img：固件后端的光标图（SET_CURSOR_INFO）"], BLUE, lsize=11)
card(1230, 636, 730, 112, "后端选择 vc4_try_native_locked（第一次使用时，只一次）", [
    "触发：vc4_open · drm_client_acquire · fb_open 都先调 vc4_kms_try_native",
    "vc4native=0 → firmware   ·   vpu-boot + vpunative=1 → vc4_native_kms_init（接管 HVS）",
    "vpu-boot（或接管失败）→ bcm2708_fb_vpu_buddy   ·   start.elf → vc4_native_kms_init，失败 → firmware",
    "注册时（initcall）不接管：等命令行可读、等第一个真正要显示的人"], PURPLE, lsize=11)
badge(1946, 648, 1, SC[1], 8)

# ---- backends
card(190, 786, 560, 162, "native：vc4_native.c（板上现在用的）", [
    "scanout = buddy 8 MiB（两帧），ARM 自己写 HVS list",
    "page_flip → commit_locked：通道 5 写另一区 list",
    "  + DISPLIST1，sleep 等 IRQ 42（PV2 VFP）",
    "平面：桌面 + overlay + 光标（7 字 / 平面）",
    "wait_vblank：native.sequence（IRQ 里 ++）",
    "vpu-boot 下每个 HVS 字都经 DMA 通道 5"], IND, lsize=11)
card(770, 786, 560, 162, "vpu_buddy：bcm2708_fb.c（vpu-boot，不接管）", [
    "scanout = ARM buddy 两帧，VPU 自己写 list",
    "page_flip：一次 mailbox 属性调用",
    "  WAIT_FOR_VSYNC + XV6_SET_SCANOUT(0x48020)",
    "  + WAIT_FOR_VSYNC（vpuflip=1 时只等一次）",
    "VPU 改它 list 里的指针字；无光标平面",
    "接管失败时的退路"], IND, lsize=11)
card(1350, 786, 610, 162, "firmware：bcm2708_fb.c（start.elf / QEMU）", [
    "scanout = 固件分配的 fb（虚拟高度 2 屏）",
    "page_flip：mailbox WAIT_FOR_VSYNC + SET_VIRT_OFFSET(y = index·height)",
    "内核客户端默认单缓冲（fwflip=1 才翻页：固件缩放时会闪）",
    "光标：固件 SET_CURSOR_INFO / SET_CURSOR_STATE",
    "kva 来自 bcm2708_fb_kernel_map（非缓存）",
    "QEMU 没有 HVS / PV2，只能走这里"], IND, lsize=11)
badge(736, 798, 10, SC[10], 8)

# ---- hardware
card(190, 990, 560, 66, "HVS → PV2 → HDMI", ["dlist SRAM 0x7E402000 · IRQ 42 vblank"], RED)
card(770, 990, 560, 66, "mailbox → VideoCore 固件（vpu-boot / start.elf）", ["属性标签：VSYNC、SET_SCANOUT、VIRT_OFFSET、光标"], RED)
card(1350, 990, 610, 66, "DDR：scanout ×2（native：pa 0x06000000，8 MiB）", ["两块 1280×720×4；用户 mmap = Normal-NC，内核 = cacheable"], RED)

# --------------------------------------------------------------- arrows
path([(470, 302), (470, 376)], BLUE, 2)
tag(482, 360, 2, "open / ioctl / mmap", BLUE)
path([(600, 474), (600, 510)], BLUE, 2)
path([(1025, 302), (1025, 492), (1220, 492), (1220, 560), (1228, 560)], TEAL, 2)
tag(1060, 492, 6, "drm_client_*（直接调用，不经 card0）", TEAL)
path([(1960, 220), (1970, 220), (1970, 866), (1962, 866)], OR, 1.8, "5 3")
tag(1958, 700, 9, "fb0 不经 card0", OR, "end")
path([(970, 748), (970, 784)], IND, 2)
path([(1100, 748), (1100, 770), (470, 770), (470, 784)], IND, 1.8)
path([(1100, 770), (1600, 770), (1600, 784)], IND, 1.8)
tag(1110, 770, 10, "native ? vc4_native_page_flip : bcm2708_fb_page_flip", RED)
path([(470, 948), (470, 988)], RED, 2)
text(480, 972, "通道 5 写 list", 11, RED, "start", True)
path([(1050, 948), (1050, 988)], RED, 2)
text(1060, 972, "mbox_property_list", 11, RED, "start", True)
path([(1650, 948), (1650, 970), (1300, 970), (1300, 988)], RED, 2)

# ------------------------------------------------- per-step call chains
CH = {
    0: ("vc4_firmware_kms.c → drm_drv.c", [
        ("module_init_ord(\"vc4-kms\", …, 20)", "initcall"),
        ("└ vc4_firmware_kms_init", ""),
        ("  ├ initlock(lock) · mutex_init(commit_lock)", ""),
        ("  ├ bcm2708_fb_get_info(&firmware)", "固件 fb 几何"),
        ("  ├ vc4.scanout = firmware", "须页对齐"),
        ("  └ drm_dev_register(&vc4.drm)", ""),
        ("    ├ register_chrdev(DRM, \"dri/card0\")", "major 10"),
        ("    └ device_register(&dev->dev)", "class drm"),
        ("这里不接管：等第一个客户端", ""),
    ]),
    1: ("vc4_firmware_kms.c", [
        ("vc4_kms_try_native", "只跑一次"),
        ("└ commit_lock，且还没有 master", ""),
        ("  └ vc4_try_native_locked", ""),
        ("    ├ vc4native=0 → firmware", ""),
        ("    ├ vpu-boot && vpunative=1", ""),
        ("    │ ├ vc4_native_allow_vpu_boot", "vpuectrl"),
        ("    │ └ vc4_native_kms_init → native", "板上现在"),
        ("    ├ vpu-boot → bcm2708_fb_vpu_buddy", "vpu_buddy"),
        ("    └ start.elf → vc4_native_kms_init", "失败 → firmware"),
        ("    kms->scanout = ns", "换成后端的帧"),
    ]),
    2: ("drm_drv.c → vc4_firmware_kms.c", [
        ("open(\"/dev/dri/card0\", O_RDWR)", ""),
        ("└ drm_open_file", ""),
        ("  └ vc4_open", ""),
        ("    ├ kmalloc(struct drm_file)", ""),
        ("    ├ vc4_kms_try_native", "步骤 1"),
        ("    └ kms->master ?", ""),
        ("      ├ 有 → kfree，返回 -1", "单 master"),
        ("      └ 无 → master = file", ""),
        ("ioctl(GETRESOURCES / GETCONNECTOR)", "固定 1/1/1"),
    ]),
    3: ("vc4_firmware_kms.c", [
        ("ioctl(CREATE_DUMB) → vc4_create_dumb", ""),
        ("├ 宽高 / bpp 必须等于 scanout", ""),
        ("├ slot = object_count++", "最多 2"),
        ("└ paddr = base + slot · frame_bytes", "不分配"),
        ("ioctl(MAP_DUMB) → vc4_map_dumb", "offset"),
        ("mmap(fd, offset) → drm_mmap_file", ""),
        ("└ vc4_mmap → vc4_object_by_offset", ""),
        ("  └ remap_pfn_range(PTE_NORMAL_NC)", "不缓存"),
        ("ioctl(ADDFB) → vc4_addfb", ""),
        ("└ fb_id = 0x100 + slot", ""),
    ]),
    4: ("vc4_firmware_kms.c → 后端", [
        ("ioctl(PAGE_FLIP) → vc4_page_flip", ""),
        ("├ vc4_fb_by_id → fb->obj->slot", ""),
        ("├ mutex_lock(commit_lock)", ""),
        ("├ native ? vc4_native_page_flip", "步骤 10"),
        ("│        : bcm2708_fb_page_flip", "睡到 vblank"),
        ("├ current_fb = fb->id", ""),
        ("└ copyout(p.sequence)", "同步，无 event"),
        ("ioctl(WAIT_VBLANK) → vc4_wait_vblank", ""),
        ("└ vc4_native_wait_vblank", ""),
        ("  / bcm2708_fb_wait_vsync", ""),
    ]),
    5: ("drm_drv.c → vc4_firmware_kms.c", [
        ("close(fd) → drm_release_file", ""),
        ("└ vc4_postclose", ""),
        ("  ├ mutex_lock(commit_lock)", ""),
        ("  ├ page_flip(0, 0)", "回到 buffer 0"),
        ("  ├ master = 0；current_fb = 0", ""),
        ("  └ kfree(drm_file)", ""),
    ]),
    6: ("win32k.c → vc4_firmware_kms.c", [
        ("ensure_display（第一个窗口）", "win32k.c"),
        ("└ drm_client_acquire(&fbk)", ""),
        ("  ├ vc4_kms_try_native", "步骤 1"),
        ("  ├ firmware：bcm2708_fb_kernel_map", ""),
        ("  ├ master 已有 → -1", "用户占着"),
        ("  ├ master = &vc4_kclient_file", "kclient = 1"),
        ("  ├ buf[i] = P2V(base + i·frame)", "native / buddy"),
        ("  ├ rgb · cached · hw_cursor · backend", ""),
        ("  ├ firmware 且无 fwflip=1 → nbuf = 1", "单缓冲"),
        ("  └ page_flip(0, 0)", "前台 = 0"),
    ]),
    7: ("vc4_firmware_kms.c → 后端", [
        ("drm_client_flip(b)", "commit_lock"),
        ("└ vc4_native_page_flip / bcm2708_fb_…", ""),
        ("drm_client_cursor_set(argb, w, h)", "hwcursor=0 关"),
        ("├ native → vc4_native_cursor_set", "HVS 平面"),
        ("└ firmware → bcm2708_fb_cursor_info", ""),
        ("drm_client_cursor_move(x, y, vis)", ""),
        ("└ vc4_native_cursor_move / …_state", ""),
        ("drm_client_overlay_buffer / _set", "仅 native"),
        ("└ vc4_native_overlay_buffer / _set", "hwoverlay=0 关"),
    ]),
    8: ("win32k.c → vc4_firmware_kms.c", [
        ("present_fn：nwin == 0 && had_windows", ""),
        ("└ drm_client_release", ""),
        ("  ├ drm_client_cursor_move(0, 0, 0)", "藏光标"),
        ("  ├ vc4_native_overlay_set(-1, …, 0)", "去 overlay"),
        ("  ├ page_flip(0, 0)", ""),
        ("  └ master = 0；kclient = 0", "用户可 open"),
    ]),
    9: ("bcm2708_fb.c", [
        ("open(\"/dev/fb0\") → fb_open", ""),
        ("├ fb_ensure", ""),
        ("└ vc4_kms_try_native", "步骤 1"),
        ("mmap(fb0) → fb_mmap", ""),
        ("└ fb_scan(&base, &len, …)", ""),
        ("  ├ native → 两块 native scanout", ""),
        ("  ├ vpu_buddy → buddy 两帧", ""),
        ("  └ 否则 → 固件 fb", ""),
        ("  remap_pfn_range(PTE_NORMAL_NC)", ""),
    ]),
    10: ("vc4_native.c · bcm2708_fb.c", [
        ("native：vc4_native_page_flip(slot)", ""),
        ("└ commit_locked → build_list", "通道 5"),
        ("  → hvs_write(DISPLIST1) → sleep", "IRQ 42 唤醒"),
        ("vpu_buddy：bcm2708_fb_page_flip", ""),
        ("└ mbox_property_list：", ""),
        ("  WAIT_VSYNC + XV6_SET_SCANOUT", "tag 0x48020"),
        ("  + WAIT_VSYNC", "vpuflip≠1"),
        ("firmware：bcm2708_fb_page_flip", ""),
        ("└ mbox：WAIT_FOR_VSYNC", ""),
        ("  + SET_VIRT_OFFSET(y = index·h)", ""),
    ]),
}
GROUPS = [("注册 / 选后端", PURPLE, [0, 1]), ("用户态客户端", BLUE, [2, 3]), ("用户态客户端（续）", BLUE, [4, 5]),
          ("内核客户端 win32k", TEAL, [6, 7, 8]), ("fbdev / 后端翻页", OR, [9, 10])]
SNAME = {n: s for n, s, c in STEPS}
CY0 = 1072
text(W / 2, CY0 + 28, "每个操作的函数调用链（编号与上图一致；右侧灰字 = 说明）", 20, "#111", "middle", True)
text(W / 2, CY0 + 50, "源码：kernel/drivers/gpu/drm/drm_drv.c · vc4/vc4_firmware_kms.c · vc4/vc4_native.c · "
     "kernel/drivers/video/fbdev/bcm2708_fb.c · kernel/drivers/video/win32k.c · include/kernel/drm*.h", 12, "#555", "middle")
GAP = 14
GW = (W - 48 - 4 * GAP) / 5
LH = 15.5
col_bottom = []
for g, (gname, gc, steps) in enumerate(GROUPS):
    gx = 24 + g * (GW + GAP)
    gy = CY0 + 70
    rect(gx, gy, GW, 28, gc, gc, 1, 8, 0.12)
    text(gx + GW / 2, gy + 19, gname, 14, gc, "middle", True)
    py = gy + 38
    for n in steps:
        where, lines = CH[n]
        ph = 50 + LH * len(lines)
        rect(gx, py, GW, ph, "#fff", gc, 1.4, 9)
        badge(gx + 18, py + 18, n, SC[n])
        text(gx + 36, py + 23, SNAME[n], 14, SC[n], "start", True)
        text(gx + GW - 10, py + 23, where, 9.5, GRAY, "end")
        for k, (code, note) in enumerate(lines):
            ly = py + 46 + k * LH
            ind = len(code) - len(code.lstrip(" "))
            text(gx + 12 + ind * 6.32, ly, code.lstrip(" ").replace("  ", "  "), 10.5, "#1d1d1d",
                 "start", False, True)
            if note:
                text(gx + GW - 10, ly, note, 10, GRAY, "end")
        py += ph + 10
    col_bottom.append(py)
H = int(max(col_bottom) + 16)

svg = (f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" viewBox="0 0 {W} {H}" '
       f"font-family=\"'PingFang SC','Hiragino Sans GB','Noto Sans CJK SC','WenQuanYi Zen Hei','Helvetica Neue',"
       f"Arial,sans-serif\" font-size=\"13\"><defs><marker id=\"ar\" viewBox=\"0 0 10 10\" refX=\"9\" refY=\"5\" "
       f"markerWidth=\"7\" markerHeight=\"7\" orient=\"auto-start-reverse\"><path d=\"M0,0 L10,5 L0,10 z\" "
       f"fill=\"context-stroke\"/></marker></defs><rect width=\"{W}\" height=\"{H}\" fill=\"#fafbfc\"/>\n"
       + "\n".join(out) + "\n</svg>\n")
with open(sys.argv[1] if len(sys.argv) > 1 else "doc/svg/drm-kms-arch.svg", "w", encoding="utf-8") as f:
    f.write(svg)
