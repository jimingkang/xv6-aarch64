#!/usr/bin/env python3
"""The hub monitor's workqueue and URB lifecycle (Raspberry Pi 3 / DWC2).

  ① what exists before any hotplug: system_wq at boot, dwc2_hub_wq + its kworker,
    the three work items and the one URB at dwc2_probe(), refilled per hub generation;
  ② how a workqueue runs: producers -> struct workqueue list -> kworker loop;
  ③ URB ownership: IDLE (driver) <-> SUBMITTED (HCD, ch7 polling), NAK loop, giveback,
    complete() -> resubmit / hub_event -> reprobe -> refill;
  ④ one plug-in as a sequence across hardware, IRQ 9, the timer tick, the kworker and
    the URB state.

Names and line numbers are from kernel/core/workqueue.c, kernel/drivers/usb/core/usb.c
and kernel/drivers/usb/host/dwc2.c.

  python3 tools/rpi3_dwc2_hub_urb_svg.py   ->  doc/readme/rpi3/images/dwc2-hub-workqueue-urb.svg
"""
import os

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, 'doc/readme/rpi3/images/dwc2-hub-workqueue-urb.svg')
FONT = "'PingFang SC','Hiragino Sans GB','Noto Sans CJK SC','Helvetica Neue',Arial,sans-serif"
MONO = "Menlo,'SF Mono',Consolas,monospace"
INK, MUTED = '#24292f', '#57606a'
GREEN, GREEN_BG = '#1a7f37', '#dafbe1'
BLUE, BLUE_BG = '#0969da', '#ddf4ff'
YEL, YEL_BG = '#9a6700', '#fff8c5'
RED, RED_BG = '#cf222e', '#ffebe9'
PUR, PUR_BG = '#8250df', '#fbefff'
ORA, ORA_BG = '#bc4c00', '#fff1e5'
GRAY_BG = '#f6f8fa'
W = 1400

o = []


def esc(s):
    return s.replace('&', '&amp;').replace('<', '&lt;').replace('>', '&gt;')


def t(x, y, s, size=12.5, fill=INK, anchor='start', weight='normal', mono=False):
    fam = f' font-family="{MONO}"' if mono else ''
    o.append(f'<text x="{x:.1f}" y="{y:.1f}" font-size="{size}" fill="{fill}" text-anchor="{anchor}" '
             f'font-weight="{weight}"{fam} xml:space="preserve">{esc(s)}</text>')


def r(x, y, w, h, fill='#fff', stroke=MUTED, rx=6, sw=1.3, dash=False):
    d = ' stroke-dasharray="5 4"' if dash else ''
    o.append(f'<rect x="{x:.1f}" y="{y:.1f}" width="{w:.1f}" height="{h:.1f}" rx="{rx}" fill="{fill}" '
             f'stroke="{stroke}" stroke-width="{sw}"{d}/>')


def arrow(pts, color=MUTED, sw=1.6, dash=False, head=True):
    d = ' stroke-dasharray="5 4"' if dash else ''
    path = 'M' + ' L'.join(f'{x:.1f},{y:.1f}' for x, y in pts)
    mk = f' marker-end="url(#a{color[1:]})"' if head else ''
    o.append(f'<path d="{path}" fill="none" stroke="{color}" stroke-width="{sw}"{d}{mk}/>')


def label(x, y, s, color=MUTED, size=11.5, anchor='middle', mono=False, bg=True):
    if bg:
        wd = sum(size * (0.62 if ord(c) < 128 else 1.02) for c in s) + 8
        x0 = x - wd / 2 if anchor == 'middle' else (x - wd if anchor == 'end' else x - 4)
        o.append(f'<rect x="{x0:.1f}" y="{y - size:.1f}" width="{wd:.1f}" height="{size + 5:.1f}" fill="#fff" '
                 f'opacity="0.92"/>')
    t(x, y, s, size, color, anchor, mono=mono)


def box(x, y, w, h, title, lines, col, bg, mono_from=0, size=11.5, title_size=13.5):
    """title, then lines; lines[i] may be (text, 'mono'|'note'|'code')"""
    r(x, y, w, h, bg, col, 8, 1.5)
    t(x + 12, y + 22, title, title_size, col, weight='bold')
    yy = y + 44
    for ln in lines:
        kind = 'text'
        if isinstance(ln, tuple):
            ln, kind = ln
        if kind == 'code':
            t(x + 14, yy, ln, size - 0.5, PUR, mono=True)
        elif kind == 'note':
            t(x + 14, yy, ln, size - 0.5, MUTED)
        else:
            t(x + 14, yy, ln, size, INK)
        yy += size + 6.5


def section(y, n, title, sub=''):
    t(40, y, f'{n}  {title}', 17, INK, weight='bold')
    if sub:
        t(40, y + 21, sub, 12, MUTED)


# ======================================================================== ①
def part1(y):
    section(y, '①', '提前准备好的：队列、线程、work、URB（热插拔之前就都在）',
            '不是每次插拔临时创建：dwc2 驱动绑定时一次建好，之后每一代 Hub 只是重新填 URB')
    y += 40
    h = 262
    bw = [400, 470, 420]
    xs = [40, 40 + 400 + 30, 40 + 400 + 30 + 470 + 30]
    box(xs[0], y, bw[0], h, '开机 main() → workqueue_init()', [
        ('kernel/init/main.c:89', 'note'),
        '建通用队列 system_wq：',
        ('init_workqueue(&system_wq, "system_wq", N)', 'code'),
        '→ kthread_create(kworker, wq, name) × N',
        '每个 kworker 睡在 sleep(wq) 上等活',
        '',
        '延时 work 的时钟：',
        ('timer.c:81  每 10 ms  workqueue_timer_tick()', 'code'),
        'work_jiffies++，把到期的 delayed_work',
        'queue_work() 进各自的目标队列',
        ('（dwc2 的 260 ms 重试就靠它：26 个 tick）', 'note'),
    ], GREEN, GREEN_BG)
    box(xs[1], y, bw[1], h, 'dwc2_probe()：设备核心把 dwc2 平台设备绑定驱动时', [
        ('kernel/drivers/usb/host/dwc2.c:2606，只执行一次', 'note'),
        ('init_workqueue(&dwc2_hub_wq, "dwc2_hub_wq", 1);', 'code'),
        '  → 专用 kworker 线程 1 个（日志 workqueue: dwc2_hub_wq pid=…）',
        ('init_work(&hub_interrupt_rx.work, dwc2_hub_urb_work);', 'code'),
        ('init_work(&dwc2_hub_event_work,  dwc2_hub_event_worker);', 'code'),
        ('init_delayed_work(&dwc2_hub_retry_work, dwc2_hub_retry_worker);', 'code'),
        '  → 三个 work 只是“函数 + 链表节点”，先不排队',
        ('dwc2_hub_urb = usb_alloc_urb();', 'code'),
        '  → 从 slab urb_cache 分配，state = URB_IDLE',
        ('dwc2_init();', 'code'),
        '  → 枚举根口和 Hub，最后调 dwc2_start_hub_monitor()',
        ('只有 dwc2_remove() 才 usb_free_urb()', 'note'),
    ], BLUE, BLUE_BG)
    box(xs[2], y, bw[2], h, 'dwc2_start_hub_monitor()：每一代 Hub', [
        ('开机枚举完一次；之后每次 reprobe 重建完再一次', 'note'),
        ('dwc2_root_hub = {addr 1, ep 1, mps, interval}', 'code'),
        ('usb_fill_int_urb(dwc2_hub_urb, &dwc2_root_hub,', 'code'),
        ('    ep, dwc2_hub_status, bytes,', 'code'),
        ('    dwc2_hub_urb_complete, 0, interval);', 'code'),
        '  bytes = (口数 + 1 + 7) / 8：3B+ 4 口 = 1，QEMU 8 口 = 2',
        ('dwc2_hub_monitoring = 1;', 'code'),
        ('mod_delayed_work(&dwc2_hub_wq,', 'code'),
        ('                 &dwc2_hub_retry_work, 26);', 'code'),
        '  → 一个周期后 retry_worker 第一次提交 URB',
        ('日志：event-driven hub hotplug v2 scheduled', 'note'),
    ], PUR, PUR_BG)
    for i in range(2):
        arrow([(xs[i] + bw[i] + 2, y + h / 2), (xs[i + 1] - 4, y + h / 2)], INK)
    return y + h + 40


# ======================================================================== ②
def part2(y):
    section(y, '②', 'workqueue 怎么跑：谁往队列里放 work，谁取出来执行',
            'struct workqueue 就是一把锁 + 一条 work_struct 单链表；kworker 线程循环“睡 → 取 → 执行”')
    y += 40
    # producers
    px, pw = 40, 330
    prods = [
        ('IRQ 9 顶半部  dwc2_irq()', RED, RED_BG, ['通道 7 停下（NAK / 收到数据 / 出错）',
                                                ('queue_work(&dwc2_hub_wq,', 'code'),
                                                ('           &hub_interrupt_rx.work)', 'code'), ('dwc2.c:2031', 'note')]),
        ('时钟 tick  workqueue_timer_tick()', GREEN, GREEN_BG, ['retry_work 到期（26 tick ≈ 260 ms）',
                                                            ('queue_work(target, &dwork->work)', 'code'), ('workqueue.c:244', 'note')]),
        ('完成回调  dwc2_hub_urb_complete()', PUR, PUR_BG, ['位图 ≠ 0：有口变化',
                                                       ('queue_work(&dwc2_hub_wq,', 'code'),
                                                       ('           &dwc2_hub_event_work)', 'code'), ('dwc2.c:1711', 'note')]),
    ]
    ph = [104, 88, 104]
    yy = y
    pys = []
    for (title, col, bg, lines), hh in zip(prods, ph):
        box(px, yy, pw, hh, title, lines, col, bg, size=11.5, title_size=12.5)
        pys.append(yy + hh / 2)
        yy += hh + 14
    # the queue
    qx, qy, qw, qh = 420, y, 440, 330
    r(qx, qy, qw, qh, GRAY_BG, INK, 8, 1.5)
    t(qx + 12, qy + 22, 'static struct workqueue dwc2_hub_wq', 13.5, INK, weight='bold', mono=True)
    t(qx + 14, qy + 44, '{ spinlock lock; work_struct *head, *tail; name }', 11, MUTED, mono=True)
    t(qx + 14, qy + 70, 'queue_work(wq, w)：持 wq->lock', 12, INK)
    t(qx + 26, qy + 89, 'w 正在执行 (running) → 记 rerun = 1，跑完再排一次', 11.5, INK)
    t(qx + 26, qy + 107, 'w 已在队列 (pending) → 什么也不做（合并）', 11.5, INK)
    t(qx + 26, qy + 125, '否则挂到 tail，pending = 1，wakeup(wq)', 11.5, INK)
    # list drawing
    ly = qy + 160
    t(qx + 14, ly + 18, 'head', 11.5, MUTED, mono=True)
    nodes = [('hub_interrupt_rx.work', 'dwc2_hub_urb_work', RED), ('dwc2_hub_event_work', 'dwc2_hub_event_worker', PUR)]
    nx = qx + 60
    for i, (nm, fn, col) in enumerate(nodes):
        r(nx, ly, 190, 56, '#fff', col, 6, 1.4)
        t(nx + 8, ly + 18, nm, 10.8, col, mono=True, weight='bold')
        t(nx + 8, ly + 35, '.func = ' + fn, 9.6, INK, mono=True)
        t(nx + 8, ly + 49, '.next  pending=1', 9.6, MUTED, mono=True)
        if i == 0:
            arrow([(nx + 190, ly + 28), (nx + 212, ly + 28)], INK)
        nx += 216
    arrow([(qx + 44, ly + 14), (qx + 58, ly + 22)], INK, sw=1.2)
    t(qx + 14, ly + 84, 'tail ↗ 最后一个；队列空时 head = tail = 0', 11, MUTED)
    t(qx + 14, ly + 110, '三个 work 都排在这一个队列、由这一个线程执行 →', 11.5, INK)
    t(qx + 14, ly + 128, '天然串行：URB 处理、hub_event、重试永远不会并发。', 11.5, INK)
    t(qx + 14, ly + 146, 'delayed_work 先挂在全局延时链表上，到期才 queue_work。', 11.5, MUTED)
    for py in pys:
        arrow([(px + pw + 2, py), (qx - 4, min(max(py, qy + 30), qy + qh - 20))], MUTED)
    # kworker
    kx, kw = 900, 460
    r(kx, y, kw, qh, YEL_BG, YEL, 8, 1.5)
    t(kx + 12, y + 22, 'kworker 线程（dwc2_hub_wq 只有 1 个）  workqueue.c:17', 13.5, YEL, weight='bold')
    code = ['for(;;){',
            '  acquire(&wq->lock);',
            '  while(wq->head == 0)',
            '    sleep(wq, &wq->lock);      // 没活：睡',
            '  work = wq->head; 出队;',
            '  work->pending = 0; work->running = 1;',
            '  release(&wq->lock);',
            '  work->func(work);            // 进程上下文：',
            '                               // 可以睡、可发控制传输',
            '  acquire(&wq->lock); running = 0;',
            '  if(rerun) 再挂回队尾;',
            '  wakeup(work);  // cancel/flush 在等它',
            '}']
    for i, c in enumerate(code):
        t(kx + 16, y + 48 + i * 17, c, 11, INK, mono=True)
    t(kx + 16, y + 48 + 13 * 17 + 8, '队列里排到的 func 依次在这里执行：', 11.5, INK)
    t(kx + 16, y + 48 + 14 * 17 + 10, 'dwc2_hub_urb_work · dwc2_hub_event_worker · dwc2_hub_retry_worker', 10.8, PUR, mono=True)
    arrow([(qx + qw + 2, y + 120), (kx - 4, y + 120)], INK)
    label((qx + qw + kx) / 2, y + 112, 'wakeup(wq)', INK, 11)
    # hub_interrupt_rx
    hy = y + qh + 22
    box(40, hy, 820, 150, 'static struct dwc2_hub_request hub_interrupt_rx   （dwc2.c:241）：HCD 这一侧的“在途记录”', [
        ('struct urb *urb;          // 当前挂在通道 7 上的 URB（就是 dwc2_hub_urb）', 'code'),
        ('struct work_struct work;  // = dwc2_hub_urb_work：在线程里处理通道 7 的完成', 'code'),
        ('int active;               // 1 = URB 在 HCD 手里、ch7 正在轮询；0 = 已交还或停了', 'code'),
        'URB 是“请求”，属于驱动；hub_interrupt_rx 是 HCD 记账：dwc2_submit_hub_urb() 填上它并写 ch7 寄存器，',
        '中断来了靠它的 work 进线程；dwc2_hub_interrupt_complete() 看到真完成就 active = 0，再 giveback 给驱动。',
    ], RED, RED_BG, size=11.5)
    box(900, hy, 460, 150, 'dwc2_hub_retry_work（delayed_work）', [
        '两个用途，同一个函数 dwc2_hub_retry_worker：',
        '· active = 1：NAK 后 260 ms 重新布防 ch7',
        '  （dwc2_hub_interrupt_start，URB 不交还）',
        '· active = 0：URB 空闲 → usb_submit_urb 提交',
        '  （新一代 Hub 的第一次；或提交失败后重试）',
    ], GREEN, GREEN_BG, size=11.5)
    return hy + 150 + 40


# ======================================================================== ③
def part3(y):
    section(y, '③', 'URB 生命周期：谁拥有它、什么时候交还',
            'usb.c 的状态：URB_IDLE（驱动持有，可改可提交）· URB_SUBMITTED（HCD 持有，驱动不能碰）· URB_KILLED（被 kill）')
    y += 46
    # nodes
    S = {}

    def node(key, x, yy, w, h, title, lines, col, bg):
        box(x, yy, w, h, title, lines, col, bg, size=11.3, title_size=13)
        S[key] = (x, yy, w, h)

    node('alloc', 40, y, 250, 86, 'usb_alloc_urb()', ['dwc2_probe 时一次', ('state = URB_IDLE', 'code')], INK, GRAY_BG)
    node('idle', 40, y + 140, 250, 128, 'URB_IDLE  驱动持有', [
        'usb_fill_int_urb 填：dev、ep、',
        'buffer = dwc2_hub_status、',
        'complete = dwc2_hub_urb_complete',
        ('（start_hub_monitor 时）', 'note')], BLUE, BLUE_BG)
    node('sub', 470, y + 120, 380, 168, 'URB_SUBMITTED  HCD 持有', [
        ('usb_submit_urb → ops->submit_urb', 'code'),
        ('→ dwc2_submit_hub_urb():', 'code'),
        '清零缓冲区、hub_interrupt_rx = {urb, active 1}',
        ('→ dwc2_hub_interrupt_start(): 写 HCSPLT7 = 0,', 'code'),
        ('  HCDMA7, HCTSIZ7, HAINTMSK |= b7, HCCHAR7', 'code'),
        '通道 7 每个微帧向 Hub EP1 发 IN 令牌'], RED, RED_BG)
    node('nak', 470, y - 10, 380, 96, 'Hub 回 NAK：没有口变化', [
        'IRQ → urb_work → interrupt_complete 返回 -2',
        '关 HAINTMSK b7，retry_work 26 tick 后',
        '再 dwc2_hub_interrupt_start —— URB 一直不交还'], ORA, ORA_BG)
    node('give', 970, y + 120, 390, 168, 'Hub 回 DATA：位图', [
        'IRQ → urb_work → interrupt_complete：',
        '读 HCTSIZ7 剩余 → 收到 n 字节，翻 DATA0/1，active = 0',
        ('usb_hcd_giveback_urb(urb, 0, n):', 'code'),
        ('  state = URB_IDLE; actual_length = n;', 'code'),
        ('  urb->complete(urb)', 'code'),
        '→ 所有权回到驱动，回调里可以立刻再提交'], PUR, PUR_BG)
    node('cb', 970, y + 340, 390, 150, 'dwc2_hub_urb_complete(urb)', [
        '断点 ① 停的地方。拼位图 changes：',
        ('== 0：usb_submit_urb(urb)  → SUBMITTED', 'code'),
        ('!= 0：queue_work(&dwc2_hub_event_work)', 'code'),
        '      URB 留在 IDLE，先不提交',
        ('出错：retry_work 稍后再提交', 'code')], PUR, PUR_BG)
    node('ev', 470, y + 340, 380, 150, 'dwc2_hub_event_worker()', [
        '断点 ②。只对位图点到的口：',
        'GET_STATUS → CLEAR_FEATURE(C_…)',
        '连接位图没变 → usb_submit_urb → SUBMITTED',
        '变了 → reprobe：monitoring = 0、拆子设备、',
        'dwc2_init() 整树重建'], PUR, PUR_BG)
    node('mon', 40, y + 340, 250, 150, 'dwc2_start_hub_monitor()', [
        '重建完：重新 usb_fill_int_urb',
        '（新一代 Hub 可能口数不同）',
        'monitoring = 1，retry 26 tick 后',
        'retry_worker 看到 active = 0',
        '→ usb_submit_urb'], GREEN, GREEN_BG)
    node('kill', 40, y + 540, 250, 86, 'URB_KILLED', [
        'dwc2_remove → usb_free_urb',
        '→ usb_kill_urb，再还给 slab'], MUTED, GRAY_BG)

    def mid(k, side):
        x, yy, w, h = S[k]
        return {'l': (x, yy + h / 2), 'r': (x + w, yy + h / 2), 't': (x + w / 2, yy), 'b': (x + w / 2, yy + h)}[side]

    a = mid('alloc', 'b'); b = mid('idle', 't')
    arrow([a, (b[0], b[1] - 4)], INK)
    a = mid('idle', 'r'); b = mid('sub', 'l')
    arrow([(a[0] + 2, a[1] - 20), (b[0] - 4, a[1] - 20)], RED, 2)
    label((a[0] + b[0]) / 2, a[1] - 28, 'usb_submit_urb', RED, 11.5, mono=True)
    label((a[0] + b[0]) / 2, a[1] - 8, 'retry_worker / complete / event', MUTED, 10.5)
    # NAK loop
    sx, sy, sw, sh = S['sub']
    nx, ny, nw, nh = S['nak']
    arrow([(sx + 120, sy - 2), (sx + 120, ny + nh + 4)], ORA, 1.8)
    arrow([(sx + 260, ny + nh + 2), (sx + 260, sy - 4)], ORA, 1.8)
    label(sx + 120, sy - 12, 'NAK', ORA, 11, bg=True)
    label(sx + 260, sy - 12, '260 ms 后重新布防', ORA, 11)
    # data -> giveback
    a = mid('sub', 'r'); b = mid('give', 'l')
    arrow([(a[0] + 2, a[1]), (b[0] - 4, b[1])], PUR, 2)
    label((a[0] + b[0]) / 2, a[1] - 8, 'DATA 位图', PUR, 11)
    a = mid('give', 'b'); b = mid('cb', 't')
    arrow([a, (b[0], b[1] - 4)], PUR, 2)
    label(a[0] + 50, (a[1] + b[1]) / 2 + 4, 'state → IDLE', BLUE, 11)
    # cb -> sub (changes==0)
    cx, cy, cw, ch = S['cb']
    arrow([(cx + 60, cy - 2), (cx + 60, cy - 26), (sx + sw - 40, cy - 26), (sx + sw - 40, sy + sh + 4)], RED, 1.6, dash=True)
    label(cx - 30, cy - 32, '位图 = 0：重新提交', RED, 11)
    # cb -> ev
    a = mid('cb', 'l'); b = mid('ev', 'r')
    arrow([(a[0] - 2, a[1] + 30), (b[0] + 4, b[1] + 30)], PUR, 2)
    label((a[0] + b[0]) / 2, a[1] + 22, 'queue_work(event)', PUR, 11, mono=True)
    # ev -> sub (no topology change)
    ex, ey, ew, eh = S['ev']
    arrow([(ex + 90, ey - 2), (ex + 90, sy + sh + 4)], RED, 1.6, dash=True)
    label(ex + 90, ey - 14, '没变：重新提交', RED, 11)
    # ev -> mon (reprobe)
    a = mid('ev', 'l'); b = mid('mon', 'r')
    arrow([(a[0] - 2, a[1] + 20), (b[0] + 4, b[1] + 20)], GREEN, 2)
    label((a[0] + b[0]) / 2, a[1] + 12, 'reprobe → dwc2_init', GREEN, 11)
    # mon -> idle
    a = mid('mon', 't'); b = mid('idle', 'b')
    arrow([a, (b[0], b[1] + 4)], GREEN, 2)
    label(a[0] + 64, (a[1] + b[1]) / 2 + 4, '重新 fill', GREEN, 11)
    # kill
    a = mid('mon', 'b'); b = mid('kill', 't')
    arrow([a, (b[0], b[1] - 4)], MUTED, 1.4, dash=True)
    label(a[0] + 80, (a[1] + b[1]) / 2 + 4, '驱动卸载时', MUTED, 11)
    # legend
    lx, ly = 470, y + 540
    r(lx, ly, 890, 86, '#fff', '#d0d7de', 8, 1)
    t(lx + 14, ly + 24, '读法：', 12, INK, weight='bold')
    t(lx + 60, ly + 24, '蓝 = 驱动持有（IDLE）；红 = HCD 持有（SUBMITTED，ch7 在跑）；紫 = 交还和回调；绿 = 重建、重新填。', 12, INK)
    t(lx + 14, ly + 46, '同一个 dwc2_hub_urb 反复用：空闲时 Hub 只会回 NAK，URB 一直 SUBMITTED，不调回调、也不发 GET_STATUS；', 12, INK)
    t(lx + 14, ly + 66, '只有位图不为 0 才 giveback → 回调 → hub_event。Linux 同理：hub_irq() → kick_hub_wq() → hub_event()。', 12, INK)
    return ly + 86 + 40


# ======================================================================== ④
def part4(y):
    section(y, '④', '一次插入的时间线：每一步在哪个上下文里执行',
            '列 = 执行者；箭头 = 交接（写寄存器、中断、queue_work、定时到期）。断点 ①②③ 都停在 kworker 那一列')
    y += 46
    cols = [INK, RED, GREEN, YEL, BLUE]
    lanes = [('Hub EP1 / 通道 7（硬件）', GRAY_BG), ('IRQ 9 顶半部', RED_BG), ('时钟 tick（10 ms）', GREEN_BG),
             ('dwc2_hub_wq 的 kworker 线程', YEL_BG), ('dwc2_hub_urb 状态', BLUE_BG)]
    lw = [250, 170, 150, 500, 170]
    lx = [40]
    for w in lw[:-1]:
        lx.append(lx[-1] + w + 20)
    S, I = 'SUBMITTED', 'IDLE'
    rows = [
        (2, 3, 'dwc2_hub_retry_worker → dwc2_hub_interrupt_start()', '到期', S),
        (3, 0, '通道 7 向 Hub EP1 发 IN', '写 HCCHAR7 … CHENA', S),
        (0, 1, 'dwc2_irq()', 'NAK，通道停', S),
        (1, 3, 'dwc2_hub_urb_work → interrupt_complete 返回 -2', 'queue_work', S),
        (3, 2, '数 26 个 tick', 'mod_delayed_work', S),
        (None, None, '…… 空闲时上面 5 步每 ~260 ms 循环一次：URB 一直 SUBMITTED，不回调、不发 GET_STATUS ……', '', ''),
        (0, 0, '插上键盘：Hub 口 1 连接，位图 bit 1 置位', '', S),
        (2, 3, 'dwc2_hub_retry_worker → dwc2_hub_interrupt_start()', '到期', S),
        (3, 0, 'IN → DATA 02 00 → ACK', '写 HCCHAR7', S),
        (0, 1, 'dwc2_irq()', 'XFERCOMPL', S),
        (1, 3, 'dwc2_hub_urb_work → interrupt_complete 返回 2', 'queue_work', S),
        (3, 3, 'usb_hcd_giveback_urb() → ① dwc2_hub_urb_complete()', '', I),
        (3, 3, 'changes = 0x02 → queue_work(&dwc2_hub_event_work)', '', I),
        (3, 3, '② dwc2_hub_event_worker()：GET_STATUS(1)、CLEAR(C_CONNECTION)', '', I),
        (3, 3, '连接位图 0 → 0b10：reprobe → dwc2_init() → ③ dwc2_publish_hid() …', '', I),
        (3, 3, 'dwc2_start_hub_monitor()：重新 fill URB', '', I),
        (3, 2, '数 26 个 tick', 'mod_delayed_work', I),
        (2, 3, 'retry_worker：active = 0 → usb_submit_urb()', '到期', S),
    ]
    rh = 30
    top = y
    H = 44 + rh * len(rows)
    for i, ((nm, bg), x, w) in enumerate(zip(lanes, lx, lw)):
        r(x, top, w, H, bg, cols[i], 6, 1)
        t(x + w / 2, top + 22, nm, 12.5, cols[i], 'middle', 'bold')
    yy = top + 56
    for fr, to, txt, lab, st in rows:
        if fr is None:
            t(lx[0] + 10, yy + 4, txt, 11.5, MUTED)
        elif fr == to:
            t(lx[to] + 12, yy + 4, txt, 11.2, INK)
        else:
            x1 = lx[fr] + lw[fr] / 2
            right = lx[to] > lx[fr]
            x2 = lx[to] + 6 if right else lx[to] + lw[to] - 6
            o.append(f'<circle cx="{x1:.1f}" cy="{yy:.1f}" r="3.5" fill="{cols[fr]}"/>')
            arrow([(x1, yy), (x2, yy)], cols[fr], 1.6)
            if lab:
                label((x1 + x2) / 2, yy - 5, lab, cols[fr], 10.5)
            if right:
                t(x2 + 8, yy + 4, txt, 11.2, INK)
            else:
                t(x2 - 8, yy + 4, txt, 11.2, INK, 'end')
        if st:
            c = RED if st == S else BLUE
            r(lx[4] + 25, yy - 11, 120, 20, '#fff', c, 10, 1.3)
            t(lx[4] + 85, yy + 4, st, 11, c, 'middle', 'bold', mono=True)
        yy += rh
    return top + H + 30


def main():
    o.clear()
    y = 30
    body_start = len(o)
    t(W / 2, y, 'Hub 热插拔监视：dwc2_hub_wq 工作队列 与 dwc2_hub_urb 的生命周期（xv6 rpi3 / DWC2）', 20, INK, 'middle', 'bold')
    t(W / 2, y + 24, '源码：kernel/core/workqueue.c · kernel/drivers/usb/core/usb.c · kernel/drivers/usb/host/dwc2.c；'
      'VS Code 配置 “Debug USB hotplug” 的断点 ①②③ 标在图中', 12.5, MUTED, 'middle')
    y = part1(y + 70)
    y = part2(y)
    y = part3(y)
    y = part4(y)
    H = y + 10
    cols = {INK, MUTED, GREEN, BLUE, YEL, RED, PUR, ORA}
    defs = ''.join(f'<marker id="a{c[1:]}" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" '
                   f'orient="auto-start-reverse"><path d="M0,0 L10,5 L0,10 z" fill="{c}"/></marker>' for c in cols)
    svg = (f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" viewBox="0 0 {W} {H}" '
           f'font-family="{FONT}">\n<defs>{defs}</defs>\n<rect width="{W}" height="{H}" fill="#ffffff"/>\n'
           + '\n'.join(o) + '\n</svg>\n')
    open(OUT, 'w', encoding='utf-8').write(svg)
    print(OUT, W, H)


if __name__ == '__main__':
    main()
