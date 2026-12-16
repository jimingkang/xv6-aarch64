#!/usr/bin/env python3
"""xv6 workqueue as data structures: queue (struct workqueue), tasks (struct work_struct),
kernel threads (struct proc running kworker()) -- drawn in the style of the classic Linux
wait_queue_head / wait_queue_entry / task_struct picture, plus how they differ.

  A  dwc2_hub_wq: 1 kworker proc; the work list head -> hub_interrupt_rx.work -> dwc2_hub_event_work;
     dwc2_hub_retry_work waiting on the delayed list; each func; the outer structs they live in
  B  system_wq: NCPU kworker procs sleeping on the same channel; ch6's interrupt_rx[i].work
  C  Linux wait queue vs xv6 sleep/wakeup vs workqueue: which list holds what

Sources: kernel/core/workqueue.c, include/kernel/workqueue.h, kernel/core/proc.c (sleep, wakeup,
kthread_create), kernel/drivers/usb/host/dwc2.c.

  python3 tools/rpi3_workqueue_struct_svg.py  ->  doc/readme/rpi3/images/workqueue-struct.svg
"""
import os

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, 'doc/readme/rpi3/images/workqueue-struct.svg')
FONT = "'PingFang SC','Hiragino Sans GB','Noto Sans CJK SC','Helvetica Neue',Arial,sans-serif"
MONO = "Menlo,'SF Mono',Consolas,monospace"
INK, MUTED = '#24292f', '#57606a'
GREEN, GREEN_BG = '#1a7f37', '#dafbe1'
BLUE, BLUE_BG = '#0969da', '#ddf4ff'
YEL, YEL_BG = '#9a6700', '#fff8c5'
RED, RED_BG = '#cf222e', '#ffebe9'
PUR, PUR_BG = '#8250df', '#fbefff'
ORA, ORA_BG = '#bc4c00', '#fff1e5'
BRN, BRN_BG, BRN_D = '#8a5a12', '#f4dcae', '#e3bd78'
W = 1500
o = []


def esc(s):
    return s.replace('&', '&amp;').replace('<', '&lt;').replace('>', '&gt;')


def t(x, y, s, size=12.5, fill=INK, anchor='start', weight='normal', mono=False):
    fam = f' font-family="{MONO}"' if mono else ''
    o.append(f'<text x="{x:.1f}" y="{y:.1f}" font-size="{size}" fill="{fill}" text-anchor="{anchor}" '
             f'font-weight="{weight}"{fam} xml:space="preserve">{esc(s)}</text>')


def r(x, y, w, h, fill='#fff', stroke=MUTED, rx=6, sw=1.3, dash=False):
    d = ' stroke-dasharray="6 4"' if dash else ''
    o.append(f'<rect x="{x:.1f}" y="{y:.1f}" width="{w:.1f}" height="{h:.1f}" rx="{rx}" fill="{fill}" '
             f'stroke="{stroke}" stroke-width="{sw}"{d}/>')


def arrow(pts, color=INK, sw=1.5, dash=False, dot=True):
    d = ' stroke-dasharray="5 4"' if dash else ''
    path = 'M' + ' L'.join(f'{x:.1f},{y:.1f}' for x, y in pts)
    o.append(f'<path d="{path}" fill="none" stroke="{color}" stroke-width="{sw}"{d} marker-end="url(#a{color[1:]})"/>')
    if dot:
        o.append(f'<circle cx="{pts[0][0]:.1f}" cy="{pts[0][1]:.1f}" r="3.6" fill="{color}"/>')


def bg_label(x, y, s, color=MUTED, size=11, anchor='middle', mono=False):
    wd = sum(size * (0.62 if ord(c) < 128 else 1.02) for c in s) + 8
    x0 = x - wd / 2 if anchor == 'middle' else (x - wd if anchor == 'end' else x - 4)
    o.append(f'<rect x="{x0:.1f}" y="{y - size:.1f}" width="{wd:.1f}" height="{size + 5:.1f}" fill="#fff" opacity="0.94"/>')
    t(x, y, s, size, color, anchor, mono=mono)


def proc(cx, cy, rx, ry, lines, dash=False, small=False):
    """a struct proc drawn like the Linux picture's task_struct circles"""
    d = ' stroke-dasharray="6 4"' if dash else ''
    fill = '#fbe7c0' if dash else BRN_D
    o.append(f'<ellipse cx="{cx}" cy="{cy}" rx="{rx}" ry="{ry}" fill="{fill}" stroke="{BRN}" stroke-width="1.6"{d}/>')
    sz = 10.5 if small else 11.5
    y0 = cy - (len(lines) - 1) * (sz + 4) / 2 + 4
    for i, (s, mono) in enumerate(lines):
        t(cx, y0 + i * (sz + 4), s, sz + (1.5 if i == 0 else 0), '#3d2a05', 'middle', 'bold' if i == 0 else 'normal', mono)


def node(x, y, w, title, fields, col=BRN, bg=BRN_BG, dash=False, fh=22):
    """a struct drawn as stacked fields; returns {field: (x_right_dot, y)} for pointer fields"""
    h = 30 + fh * len(fields) + 8
    r(x, y, w, h, bg, col, 4, 1.6, dash)
    t(x + 10, y + 20, title, 12, col, weight='bold', mono=True)
    pos = {}
    yy = y + 30
    for name, val, ptr in fields:
        r(x + 8, yy, w - 16, fh - 3, '#fff8ea' if not dash else '#fffdf6', '#c9a463', 3, 1)
        t(x + 14, yy + fh - 8, name, 11, '#5a3d06', mono=True)
        if val:
            t(x + w - 14 - (16 if ptr else 0), yy + fh - 8, val, 10.5, MUTED, 'end', mono=True)
        if ptr:
            o.append(f'<circle cx="{x + w - 20}" cy="{yy + fh / 2 - 1.5}" r="3.6" fill="#3d2a05"/>')
        pos[name] = (x + w - 20, yy + fh / 2 - 1.5)
        yy += fh
    return pos, h


def funcbox(x, y, w, s, sub=''):
    r(x, y, w, 46 if sub else 32, '#fff', '#8a8f75', 2, 1.3)
    t(x + w / 2, y + 21, s, 12.5, INK, 'middle', mono=True)
    if sub:
        t(x + w / 2, y + 38, sub, 10.5, MUTED, 'middle')


def section(y, s, sub=''):
    t(40, y, s, 17, INK, weight='bold')
    if sub:
        t(40, y + 21, sub, 12, MUTED)


# ======================================================================== A
def part_a(y):
    section(y, 'A  dwc2_hub_wq：一个队列、三个任务、一个内核线程',
            '上排椭圆 = 内核线程（struct proc）；中排 = 队列头和任务节点；下排 = 任务执行的函数。和 Linux 等待队列图同样的画法')
    y += 40
    # ---- kernel thread
    pcx, pcy = 260, y + 95
    proc(pcx, pcy, 175, 88, [('struct proc  （内核线程）', False), ('name = "dwc2_hub_wq"   pid = N', True),
                              ('state = SLEEPING', True), ('chan = &dwc2_hub_wq', True),
                              ('kthread_fn = kworker', True), ('kthread_arg = &dwc2_hub_wq', True)])
    t(pcx + 190, pcy - 50, 'kthread_create(kworker, &dwc2_hub_wq, "dwc2_hub_wq")', 11.5, BRN, mono=True)
    t(pcx + 190, pcy - 32, '由 init_workqueue(&dwc2_hub_wq, "dwc2_hub_wq", 1) 在 dwc2_probe() 里建：', 11.5, INK)
    t(pcx + 190, pcy - 14, 'allocproc() 拿一个 proc，入口设成 kthread_entry → kworker(&dwc2_hub_wq)，', 11.5, INK)
    t(pcx + 190, pcy + 4, '从此永远在 kworker() 的 for(;;) 里：队列空 → sleep(wq)；有活 → 取一个执行。', 11.5, INK)
    t(pcx + 190, pcy + 26, '它不在任何“等待链表”上：sleep(chan) 只是把 p->chan = chan、state = SLEEPING；', 11.5, ORA)
    t(pcx + 190, pcy + 44, 'queue_work() 的 wakeup(wq) 扫一遍全部 proc，chan 对得上的改成 RUNNABLE。', 11.5, ORA)

    # ---- queue head
    qy = y + 230
    hpos, hh = node(40, qy, 230, 'struct workqueue', [
        ('lock', 'spinlock', False), ('name', '"dwc2_hub_wq"', False), ('head', '', True), ('tail', '', True)])
    t(40, qy + hh + 18, 'dwc2_hub_wq（static，dwc2.c:227）', 11.5, BRN, mono=True)
    t(40, qy + hh + 36, '= “队列”：一把锁 + 待办单链表', 11.5, INK)
    # proc -> queue (arg solid, chan dashed)
    arrow([(110, pcy + 52), (110, qy - 4)], BRN, 1.6, dot=False)
    bg_label(110, (pcy + 70 + qy) / 2 - 4, 'kthread_arg', BRN, 10.5, mono=True)
    arrow([(200, pcy + 82), (200, qy - 4)], ORA, 1.6, dash=True, dot=False)
    t(206, (pcy + 88 + qy) / 2 + 4, 'chan（睡着时）', 10.5, ORA)

    # ---- task 1 inside hub_interrupt_rx
    cx1, cw = 330, 280
    r(cx1, qy - 46, cw, 268, RED_BG, RED, 8, 1.4)
    t(cx1 + 10, qy - 28, 'struct dwc2_hub_request hub_interrupt_rx', 11.5, RED, weight='bold', mono=True)
    t(cx1 + 10, qy - 12, 'urb = dwc2_hub_urb · active = 1', 10.5, RED, mono=True)
    n1, h1 = node(cx1 + 14, qy, cw - 28, '.work  (struct work_struct)', [
        ('func', 'dwc2_hub_urb_work', True), ('next', '', True), ('pending', '1', False), ('running', '0', False),
        ('rerun', '0', False), ('wq', '&dwc2_hub_wq', False)])
    # ---- task 2 standalone
    cx2 = 660
    n2, h2 = node(cx2, qy, 250, 'dwc2_hub_event_work', [
        ('func', 'dwc2_hub_event_worker', True), ('next', '0', False), ('pending', '1', False), ('running', '0', False),
        ('rerun', '0', False), ('wq', '&dwc2_hub_wq', False)])
    t(cx2, qy - 12, 'struct work_struct（static，dwc2.c:228）', 10.5, BRN, mono=True)
    # ---- task 3 on the delayed list (dashed: not in this queue yet)
    cx3 = 980
    r(cx3, qy - 46, 300, 268, GREEN_BG, GREEN, 8, 1.4, dash=True)
    t(cx3 + 10, qy - 28, 'struct delayed_work dwc2_hub_retry_work', 11.5, GREEN, weight='bold', mono=True)
    t(cx3 + 10, qy - 12, 'expires = 当前 jiffies + 26 · target = &dwc2_hub_wq', 10.5, GREEN, mono=True)
    n3, h3 = node(cx3 + 14, qy, 272, '.work', [
        ('func', 'dwc2_hub_retry_worker', True), ('next', '0', False), ('pending', '0', False), ('running', '0', False),
        ('rerun', '0', False), ('wq', '', False)], dash=True)
    t(cx3 + 14, qy + h3 + 18, '还没进队列：挂在全局延时链表 delayed_head 上', 11, GREEN)
    t(cx3 + 14, qy + h3 + 34, '时钟 tick 到期 → queue_work(target, &.work)', 11, GREEN)

    # links: head -> n1, n1.next -> n2, tail -> n2
    hx, hyy = hpos['head']
    arrow([(hx, hyy), (cx1 + 6, hyy), (cx1 + 6, qy + 16), (cx1 + 14, qy + 16)], INK, 1.5)
    nx, ny = n1['next']
    arrow([(nx, ny), (cx2 - 4, ny)], INK, 1.5)
    tx, ty = hpos['tail']
    arrow([(tx, ty), (300, ty), (300, qy + 238), (cx2 + 60, qy + 238), (cx2 + 60, qy + h2 + 4)], INK, 1.3)
    bg_label(300, qy + 238 + 16, 'tail → 最后一个', MUTED, 10.5)
    # delayed list pointer
    t(cx3 + 300 + 10, qy + 40, '← delayed_head', 11, GREEN, mono=True)

    # ---- funcs
    fy = qy + 262
    for (pos, x, w, name, sub) in [(n1, cx1 + 14, 252, 'dwc2_hub_urb_work()', '处理通道 7 的完成 → giveback'),
                                   (n2, cx2, 250, 'dwc2_hub_event_worker()', 'GET_STATUS / CLEAR / reprobe'),
                                   (n3, cx3 + 14, 272, 'dwc2_hub_retry_worker()', '重新布防 ch7 / 提交 URB')]:
        fx, fyy = pos['func']
        funcbox(x, fy, w, name, sub)
        edge = x + w + 7
        arrow([(fx, fyy), (edge, fyy), (edge, fy - 16), (x + w / 2 + 40, fy - 16), (x + w / 2 + 40, fy - 3)], '#6e7350', 1.3)
    # legend for A
    t(40, fy + 70, '读图：', 12, INK, weight='bold')
    t(84, fy + 70, '队列 = struct workqueue（左）；任务 = struct work_struct（中间三个节点，它们常嵌在别的结构里：hub_interrupt_rx、delayed_work）；', 12, INK)
    t(84, fy + 90, '内核线程 = struct proc（上），它执行的永远是 kworker()，真正干活的函数在任务的 func 里。实线框 = 正在队列里；虚线 = 还在延时链表上。', 12, INK)
    return fy + 120


# ======================================================================== B
def part_b(y):
    section(y, 'B  system_wq：一个队列、NCPU（rpi3 = 4）个内核线程都睡在同一个 chan 上',
            'queue_work 的 wakeup(&system_wq) 把 4 个都改成 RUNNABLE；先拿到 wq->lock 的取走任务，其余的看到 head == 0 又睡回去')
    y += 40
    py = y + 62
    xs = [170, 410, 650, 890]
    for i, x in enumerate(xs):
        proc(x, py, 112, 58, [('struct proc', False), ('"system_wq"', True),
                             ('RUNNING' if i == 1 else 'SLEEPING', True), ('chan = &system_wq' if i != 1 else 'chan = 0', True)],
             dash=(i != 1), small=True)
    qy = y + 230
    hpos, hh = node(40, qy, 230, 'struct workqueue', [
        ('lock', 'spinlock', False), ('name', '"system_wq"', False), ('head', '', True), ('tail', '', True)])
    t(40, qy + hh + 18, 'system_wq（workqueue.c，开机建）', 11.5, BRN, mono=True)
    bus = qy - 62
    for i, x in enumerate(xs):
        if i != 1:
            o.append(f'<path d="M{x},{py + 58} V{bus}" stroke="{ORA}" stroke-width="1.3" stroke-dasharray="5 4" fill="none"/>')
    o.append(f'<path d="M{xs[0]},{bus} H{xs[3]}" stroke="{ORA}" stroke-width="1.3" stroke-dasharray="5 4" fill="none"/>')
    arrow([(150, bus), (150, qy - 4)], ORA, 1.3, dash=True, dot=False)
    t(xs[3] + 14, bus + 4, 'chan = &system_wq（3 个睡着的线程）', 11, ORA)
    t(xs[1], py + 80, '这个线程刚被唤醒，正在执行 interrupt_rx[i].work', 11, BRN, 'middle')
    t(xs[1], py + 96, '（已出队：pending = 0，running = 1；它的 chan = 0）', 11, BRN, 'middle')

    cx1 = 330
    r(cx1, qy - 46, 300, 230, BLUE_BG, BLUE, 8, 1.4)
    t(cx1 + 10, qy - 28, 'struct dwc2_interrupt_request interrupt_rx[i]', 11, BLUE, weight='bold', mono=True)
    t(cx1 + 10, qy - 12, 'urb = kbd->irq_urb（键盘 ch6）· retry_work …', 10.5, BLUE, mono=True)
    n1, h1 = node(cx1 + 14, qy, 272, '.work', [
        ('func', 'dwc2_interrupt_urb_work', True), ('next', '', True), ('pending', '1', False), ('wq', '&system_wq', False)])
    cx2 = 680
    n2, h2 = node(cx2, qy, 260, '别的驱动的 work_struct', [
        ('func', '…', True), ('next', '0', False), ('pending', '1', False), ('wq', '&system_wq', False)], dash=False)
    hx, hyy = hpos['head']
    arrow([(hx, hyy), (cx1 + 6, hyy), (cx1 + 6, qy + 16), (cx1 + 14, qy + 16)], INK, 1.5)
    nx, ny = n1['next']
    arrow([(nx, ny), (cx2 - 4, ny)], INK, 1.5)
    fy = qy + 200
    fx, fyy = n1['func']
    funcbox(cx1 + 14, fy, 272, 'dwc2_interrupt_urb_work()', '读 HCINT6 → giveback → usbkbd_irq_complete')
    edge = cx1 + 14 + 272 + 7
    arrow([(fx, fyy), (edge, fyy), (edge, fy - 16), (cx1 + 190, fy - 16), (cx1 + 190, fy - 3)], '#6e7350', 1.3)
    # producer note
    r(990, qy - 46, 470, 230, '#fff', '#d0d7de', 8, 1)
    t(1004, qy - 24, '谁放进来、谁取走', 13, INK, weight='bold')
    lines = ['放：dwc2_irq()（IRQ 9，中断上下文）',
             ('    schedule_work(&ch6_req->work)', True),
             ('    = queue_work(&system_wq, w)：', True),
             '    持 wq->lock，挂到 tail，pending = 1，',
             ('    wakeup(&system_wq)', True),
             '取：任一 system_wq 线程在 kworker() 里',
             '    出队 → pending = 0, running = 1 → 放锁',
             ('    → w->func(w)', True),
             '同一个 work 不会被两个线程同时执行：',
             '    执行中再排 → 只记 rerun，跑完再挂回去']
    for i, ln in enumerate(lines):
        if isinstance(ln, tuple):
            t(1004, qy + i * 18, ln[0], 11, PUR, mono=True)
        else:
            t(1004, qy + i * 18, ln, 11.5, INK)
    return fy + 80


# ======================================================================== C
def part_c(y):
    section(y, 'C  和 Linux 等待队列图对照：两条链表装的是不同的东西',
            'Linux 那张图是“谁在等”（等待者链表，每项指向一个 task_struct）；workqueue 的链表是“要做什么”（任务链表，每项指向一个函数）')
    y += 44
    rows = [
        ('', 'Linux 等待队列（参考图）', 'xv6 sleep / wakeup', 'xv6 workqueue'),
        ('链表头', 'wait_queue_head_t：lock + list', '没有：chan 只是一个地址（任意指针）', 'struct workqueue：lock + head/tail'),
        ('链表项', 'wait_queue_entry：task、flags、func', '没有链表项：p->chan = chan 记在 proc 里', 'struct work_struct：func、next、pending…'),
        ('项里的 func', '唤醒函数：autoremove_wake_function()…', '—（固定是 make_runnable）', '要执行的任务：dwc2_hub_urb_work()…'),
        ('“等的人”在哪', '链表项 → task_struct', '扫全部 proc，chan 相同的就是', 'kworker 线程：sleep(wq) 时 chan = wq'),
        ('唤醒', 'wake_up(head)：遍历项调 func', 'wakeup(chan)：遍历 proc_head 全部进程', 'queue_work：挂任务 + wakeup(wq)'),
        ('谁执行', '被唤醒的进程自己继续跑', '被唤醒的进程自己继续跑', 'kworker 线程调用 work->func(work)'),
    ]
    cw = [130, 420, 420, 450]
    x0 = 40
    rh = 30
    for i, row in enumerate(rows):
        x = x0
        for j, cell in enumerate(row):
            fill = '#eaeef2' if i == 0 or j == 0 else ('#fff' if i % 2 else '#f6f8fa')
            r(x, y + i * rh, cw[j], rh, fill, '#d0d7de', 0, 1)
            col = [INK, BRN, ORA, BLUE][j] if i == 0 else INK
            t(x + 10, y + i * rh + 20, cell, 12 if i == 0 else 11.5, col, weight='bold' if i == 0 or j == 0 else 'normal')
            x += cw[j]
    y += rh * len(rows) + 26
    t(40, y, '所以一个 workqueue 里其实有两样东西在“排队”：', 12.5, INK, weight='bold')
    t(40, y + 22, '① 任务：显式地挂在 wq->head 链表上（图 A、B 中排）；', 12.5, INK)
    t(40, y + 42, '② 线程：没有链表，靠 p->chan == wq 隐式地“等”在这个队列上（图 A、B 上排的虚线）。', 12.5, INK)
    t(40, y + 62, 'Linux 的 workqueue 也是这两样：worker_pool->worklist 装 work_struct，idle_list 装空闲 worker（各指向一个 task_struct）；'
      'xv6 把后者省成了 sleep/wakeup 的 chan。', 12.5, MUTED)
    return y + 90


def main():
    o.clear()
    t(W / 2, 32, 'xv6 workqueue 的三样东西：队列（struct workqueue）· 任务（struct work_struct）· 内核线程（struct proc 跑 kworker）', 19, INK,
      'middle', 'bold')
    t(W / 2, 56, '参照 Linux wait_queue_head / wait_queue / task_struct 图的画法；源码 kernel/core/workqueue.c、kernel/core/proc.c、'
      'kernel/drivers/usb/host/dwc2.c', 12.5, MUTED, 'middle')
    y = part_a(100)
    y = part_b(y + 10)
    y = part_c(y + 10)
    H = int(y + 10)
    cols = {INK, MUTED, GREEN, BLUE, YEL, RED, PUR, ORA, BRN, '#6e7350'}
    defs = ''.join(f'<marker id="a{c[1:]}" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" '
                   f'orient="auto-start-reverse"><path d="M0,0 L10,5 L0,10 z" fill="{c}"/></marker>' for c in cols)
    svg = (f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" viewBox="0 0 {W} {H}" font-family="{FONT}">\n'
           f'<defs>{defs}</defs>\n<rect width="{W}" height="{H}" fill="#ffffff"/>\n' + '\n'.join(o) + '\n</svg>\n')
    open(OUT, 'w', encoding='utf-8').write(svg)
    print(OUT, W, H)


if __name__ == '__main__':
    main()
