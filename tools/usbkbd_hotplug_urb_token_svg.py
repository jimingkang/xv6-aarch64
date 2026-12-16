#!/usr/bin/env python3
"""Keyboard hotplug on the Pi 3B+ told as the URBs' lifecycle: each URB is a token that exactly one
owner holds at a time, and the workqueues are how it is carried between owners.

  board   rows = owners: class driver (URB_IDLE) / HCD and the channel (URB_SUBMITTED) / the four
          workqueues + the delayed list, each drawn like doc/readme/rpi3/images/workqueue-struct.svg
          (kworker struct proc above, struct workqueue with its work_struct list below);
  tokens  dwc2_hub_urb and kbd->irq_urb (with their state), the six work_structs that move them;
          a dashed line from a queued / running work to the URB it reaches through container_of;
  steps   0 idle hub polling · 1 plug: hub URB completes · 2 hub_event · 3 re-enumerate + probe ·
          4 keyboard NAK polling · 5 a key press · 6 unplug: kill.  Step-through player
          (restart / back / next / auto) is JavaScript inside the SVG: open the .svg in a browser.
  table   below the board, the same steps statically (what each token does, who moves it).

Same conventions as tools/rpi3_dwc2_hub_urb_svg.py and tools/rpi3_workqueue_struct_svg.py.
Sources: kernel/drivers/usb/core/usb.c (usb_submit_urb, usb_hcd_giveback_urb, usb_kill_urb),
kernel/drivers/usb/host/dwc2.c, kernel/drivers/input/usbkbd.c, kernel/core/workqueue.c.

  python3 tools/usbkbd_hotplug_urb_token_svg.py  ->  doc/readme/rpi3/images/usbkbd-hotplug-urb-token.svg
"""
import json
import os
import re

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, 'doc/readme/rpi3/images/usbkbd-hotplug-urb-token.svg')
FONT = "'PingFang SC','Hiragino Sans GB','Noto Sans CJK SC','Helvetica Neue',Arial,sans-serif"
MONO = "Menlo,'SF Mono',Consolas,monospace"
INK, MUTED = '#24292f', '#57606a'
GREEN, GREEN_BG = '#1a7f37', '#dafbe1'
BLUE, BLUE_BG = '#0969da', '#ddf4ff'
YEL, YEL_BG = '#9a6700', '#fff8c5'
RED, RED_BG = '#cf222e', '#ffebe9'
PUR, PUR_BG = '#8250df', '#fbefff'
ORA, ORA_BG = '#bc4c00', '#fff1e5'
GRAY, GRAY_BG = '#6e7781', '#f6f8fa'
BRN, BRN_BG = '#8a5a12', '#f4dcae'
HL = '#ff8c00'
W = 1500
o = []


def esc(s):
    return s.replace('&', '&amp;').replace('<', '&lt;').replace('>', '&gt;')


def t(x, y, s, size=12.5, fill=INK, anchor='start', weight='normal', mono=False, id=None):
    fam = f' font-family="{MONO}"' if mono else ''
    i = f' id="{id}"' if id else ''
    o.append(f'<text{i} x="{x:.1f}" y="{y:.1f}" font-size="{size}" fill="{fill}" text-anchor="{anchor}" '
             f'font-weight="{weight}"{fam} xml:space="preserve">{esc(s)}</text>')


def r(x, y, w, h, fill='#fff', stroke=MUTED, rx=6, sw=1.3, dash=False, id=None, extra=''):
    d = ' stroke-dasharray="6 4"' if dash else ''
    i = f' id="{id}"' if id else ''
    o.append(f'<rect{i} x="{x:.1f}" y="{y:.1f}" width="{w:.1f}" height="{h:.1f}" rx="{rx}" fill="{fill}" '
             f'stroke="{stroke}" stroke-width="{sw}"{d}{extra}/>')


def tw(s, size):
    return sum(size * (0.62 if ord(c) < 128 else 1.02) for c in s)


# ------------------------------------------------------------------ geometry
TOP = 372                    # board top
GX, GW = 40, 165             # producers gutter
PX = [230, 540, 850, 1160]   # place columns (rows A and B)
PW, PH = 290, 104
AY = TOP + 26                # row A places
BY = TOP + 172               # row B places
CY = TOP + 318               # row C (workqueues)
CH = 290
COLS = {  # workqueue columns: x, w
    'dl': (230, 230), 'hubwq': (475, 235), 'sys': (725, 300), 'per': (1040, 200), 'kbdwq': (1255, 205)}
QNAME = {'hubwq': 'dwc2_hub_wq', 'sys': 'system_wq', 'per': 'dwc2_periodic_wq', 'kbdwq': 'usbkbd_wq'}
PLACES = {
    'hdrv': (PX[0], AY, 'dwc2 Hub 监视持有', 'dwc2_hub_urb · start_hub_monitor / event'),
    'cb': (PX[1], AY, 'complete() 回调中', 'giveback 已改 IDLE · completing = 1'),
    'kdrv': (PX[2], AY, 'usbkbd 持有', 'kbd->irq_urb · probe / rx_work 里'),
    'dead': (PX[3], AY, 'KILLED → usb_free_urb', 'usb_kill_urb 之后谁也不许再提交'),
    'hrx': (PX[0], BY, 'hub_interrupt_rx（HCD 记录）', ''),
    'ch7': (PX[1], BY, '通道 7 · 线上（Hub EP1 IN）', '高速直连，不 split'),
    'rxq': (PX[2], BY, 'interrupt_rx[0]（HCD 记录）', ''),
    'ch6': (PX[3], BY, '通道 6 · 线上（键盘 EP1 IN）', 'SSPLIT / CSPLIT 经 Hub 的 TT'),
}
PROD = {'hw': (AY, '硬件', ['键盘 2a7a:8a47', 'Hub 口 3 · 通道 0 控制']),
        'irq': (BY, 'IRQ 9 顶半部', ['dwc2_irq()', '读 HAINT → 排 work']),
        'tick': (CY + 20, '时钟 tick', ['每 10 ms', 'workqueue_timer_tick()'])}
SLOT0 = CY + 160              # first queue slot
TOKW, TOKH = 136, 36


def token_xy(tid, place):
    x, y = PLACES[place][0], PLACES[place][1]
    return (x + 10, y + 56) if tid == 'kbd' else (x + PW - 10 - TOKW, y + 56)


def work_xy(loc):
    kind = loc[0]
    if kind == 'q':
        x, _ = COLS[loc[1]]
        return x + 12, SLOT0 + 7 + loc[2] * 31
    if kind == 'dl':
        x, _ = COLS['dl']
        return x + 12, SLOT0 + 7 + loc[1] * 31
    x, _ = COLS[loc[1]]           # run
    return x + 12, CY + 102


WORKS = {  # id: label, func, urb it leads to
    'w_hubrx': ('hub_interrupt_rx.work', 'dwc2_hub_urb_work', 'hub'),
    'w_hubev': ('dwc2_hub_event_work', 'dwc2_hub_event_worker', 'hub'),
    'w_hubre': ('dwc2_hub_retry_work', 'dwc2_hub_retry_worker', 'hub'),
    'w_kbd6': ('interrupt_rx[0].work', 'dwc2_interrupt_urb_work', 'kbd'),
    'w_kbdre': ('interrupt_rx[0].retry_work', 'dwc2_interrupt_retry_work', 'kbd'),
    'w_rx': ('kbd->rx_work', 'usbkbd_rx_work', 'kbd'),
}
WORK_HOME_Q = {'w_hubrx': 'hubwq', 'w_hubev': 'hubwq', 'w_hubre': 'hubwq', 'w_kbd6': 'sys', 'w_kbdre': 'per',
               'w_rx': 'kbdwq'}
PIDS = {'hub': 'hubwq', 'sys0': 'sys', 'sys1': 'sys', 'sys2': 'sys', 'sys3': 'sys', 'per': 'per', 'kbd': 'kbdwq'}
ST_COL = {'SUBMITTED': (RED, RED_BG), 'IDLE': (BLUE, BLUE_BG), 'KILLED': (GRAY, GRAY_BG)}


def anchors():
    a = {}
    for k, (y, _, _) in PROD.items():
        h = 100 if k != 'tick' else 92
        a[k + '.r'] = (GX + GW, y + h / 2)
    for k, (x, y, _, _) in PLACES.items():
        a[k + '.t'] = (x + PW / 2, y)
        a[k + '.b'] = (x + PW / 2, y + PH)
        a[k + '.l'] = (x, y + PH / 2)
        a[k + '.r'] = (x + PW, y + PH / 2)
        a[k + '.c'] = (x + PW / 2, y + PH / 2)
    for k, (x, w) in COLS.items():
        a[k + '.t'] = (x + w / 2, CY + 4)
        a[k + '.q'] = (x + w / 2, SLOT0 - 8)
        a[k + '.run'] = (x + w - 12, CY + 113)
        a[k + '.l'] = (x, SLOT0 + 10)
    return a


A = anchors()


# ------------------------------------------------------------------ steps
def S(cap, sub, stack, code, *ops, arrows=(), hl=()):
    return dict(cap=cap, sub=sub, stack=stack, code=code, ops=list(ops), arrows=list(arrows), hl=list(hl))


KW = 'kthread_entry → kworker(&{})'
STEPS = [
    ('空闲：Hub 的 URB 在 HCD 手里，通道 7 每 ~260 ms 问一次 Hub', [
        S('起点：dwc2_hub_urb 是 SUBMITTED，令牌在 HCD 的 hub_interrupt_rx 里；dwc2_hub_retry_work 挂在定时链表上',
          '绿框里的 dwc2_hub_retry_work 是延时工单（不是线程）：26 tick 后时钟中断把它投进 dwc2_hub_wq，由同名 kworker 线程执行；紫色虚线 = 它执行时要处理的就是 H。',
          ['（没有线程在跑：所有 kworker 都 SLEEPING）'],
          ['static struct dwc2_hub_request {', '  struct urb *urb;          // = dwc2_hub_urb（令牌在这）',
           '  struct work_struct work;  // 中断时排进 dwc2_hub_wq', '  int active;               // 1 = HCD 正持有',
           '} hub_interrupt_rx;']),
        S('时钟 tick：retry_work 到期 → queue_work(&dwc2_hub_wq, &retry_work.work) → wakeup，kworker 变 RUNNABLE',
          'workqueue_timer_tick() 每 10 ms 扫一遍定时链表；26 tick ≈ 260 ms（Hub 的 bInterval 12 = 256 ms）。',
          ['时钟中断 → workqueue_timer_tick()', '  → queue_work(&dwc2_hub_wq, &dwc2_hub_retry_work.work)', '    → wakeup(&dwc2_hub_wq)'],
          ['if(d->expires <= ticks){', '  delayed 链表摘下 d;', '  queue_work(d->target, &d->work);', '}'],
          ('q', 'hubwq', 'w_hubre'), arrows=[('tick.r', 'dl.l', '到期', GREEN), ('dl.q', 'hubwq.q', 'queue_work', GREEN)],
          hl=['tick']),
        S('kworker 执行 dwc2_hub_retry_worker：active = 1 → dwc2_hub_interrupt_start() 布防通道 7，令牌上线',
          '令牌仍是 SUBMITTED、仍归 HCD；只是从“HCD 记录里等着”变成“在通道 7 上传输”。',
          [KW.format('dwc2_hub_wq'), '  → dwc2_hub_retry_worker()', '    → dwc2_hub_interrupt_start()'],
          ['wr(HCSPLT(7), 0);', 'wr(HCDMA(7), DWC2_DMA_BUS(urb->transfer_buffer));',
           'wr(HCTSIZ(7), XFERSIZE(1) | PKTCNT(1) | PID(DATA0));', 'wr(HAINTMSK, rd(HAINTMSK) | (1U << 7));',
           'wr(HCCHAR(7), ... | CHENA);'],
          ('run', 'hub', 'w_hubre'), ('tok', 'hub', 'ch7', 'SUBMITTED'),
          arrows=[('hubwq.run', 'ch7.b', '写 HCCHAR7 · CHENA', BLUE)]),
        S('通道 7 发 IN → Hub 回 NAK（没口变化）→ IRQ 9：dwc2_irq() 把 hub_interrupt_rx.work 排进 dwc2_hub_wq',
          '顶半部不碰 URB，只排 work：work 嵌在 hub_interrupt_rx 里，kworker 之后用 container_of 找回 req，再找到 req->urb。',
          ['IRQ 9 → dwc2_irq()', '  HAINT bit 7 → HAINTMSK &= ~b7', '  → queue_work(&dwc2_hub_wq, &hub_interrupt_rx.work)'],
          ['if(channels & (1U << 7))', '  queue_work(&dwc2_hub_wq, &hub_interrupt_rx.work);'],
          ('stop', 'hub'), ('q', 'hubwq', 'w_hubrx'),
          arrows=[('ch7.t', 'irq.r', 'NAK · HCINT7 = 0x12', RED), ('irq.r', 'hubwq.q', 'queue_work', RED)], hl=['irq']),
        S('kworker 执行 dwc2_hub_urb_work：NAK 不算完成 → 返回 -2，不 giveback；mod_delayed_work(retry, 26)',
          '令牌退回 HCD 记录（仍 SUBMITTED，complete 不会被调用）。空闲时就这样 3 → 1 → 2 → 3 循环，驱动完全不参与。',
          [KW.format('dwc2_hub_wq'), '  → dwc2_hub_urb_work(work)', '    req = container_of(work, …, work)',
           '    → dwc2_hub_interrupt_complete(req->urb)  = -2'],
          ['struct dwc2_hub_request *req = (void *)((char *)work -', '    offsetof(struct dwc2_hub_request, work));',
           'struct urb *urb = req->urb;            // work → req → urb', 'if(intr & HCINT_NAK){',
           '  mod_delayed_work(&dwc2_hub_wq, &dwc2_hub_retry_work, 26);', '  return -2;                           // 不 giveback',
           '}'],
          ('run', 'hub', 'w_hubrx'), ('tok', 'hub', 'hrx', 'SUBMITTED'), ('dl', 'w_hubre'),
          arrows=[('hubwq.run', 'dl.q', 'mod_delayed_work(26)', GREEN)]),
    ]),
    ('插入：位图 08 让 Hub URB 完成，令牌交回驱动', [
        S('插上键盘：Hub 在口 3 置“连接”和“连接变化”位。此刻没人知道，要等通道 7 下一次轮询',
          'USB 里设备不能主动说话：Hub 把变化记在状态端点里，等主机来 IN。',
          ['（kworker 睡着；定时链表上 retry_work 在倒数）'], ['// Hub 内部：wPortStatus(3) |= CONNECTION', '//           wPortChange(3) |= C_CONNECTION',
                                                                 '//           状态端点位图 = 0x08（bit 3 = 口 3）'],
          ('stop', 'hub'), ('f', 2, 'Hub 口 3：已连接，变化位待读'), arrows=[], hl=['hw']),
        S('260 ms 后：tick → retry_work 进队列 → kworker → dwc2_hub_interrupt_start()，令牌再次上线',
          '和步骤 0 的第 2、3 拍完全一样。',
          [KW.format('dwc2_hub_wq'), '  → dwc2_hub_retry_worker()', '    → dwc2_hub_interrupt_start()'],
          ['wr(HCCHAR(7), ... | CHENA);'],
          ('run', 'hub', 'w_hubre'), ('tok', 'hub', 'ch7', 'SUBMITTED'),
          arrows=[('tick.r', 'dl.l', '到期', GREEN), ('hubwq.run', 'ch7.b', 'CHENA', BLUE)], hl=['tick']),
        S('IN → DATA 08 → ACK：XFERCOMPL。DMA 把 08 写进 dwc2_hub_status，IRQ 9 再排 hub_interrupt_rx.work',
          '这次通道 7 真正完成了一次传输；但令牌还在 HCD 手里，要等 kworker 来交接。',
          ['IRQ 9 → dwc2_irq()', '  → queue_work(&dwc2_hub_wq, &hub_interrupt_rx.work)'],
          ['// HCINT7 = XFERCOMPL | CHHLTD | ACK', '// dwc2_hub_status[0] = 0x08'],
          ('stop', 'hub'), ('q', 'hubwq', 'w_hubrx'),
          arrows=[('ch7.t', 'irq.r', 'XFERCOMPL · 08', RED), ('irq.r', 'hubwq.q', 'queue_work', RED)], hl=['irq']),
        S('kworker：dwc2_hub_urb_work → 返回 1 → usb_hcd_giveback_urb()：SUBMITTED → IDLE，令牌交还驱动，并调用 complete()',
          'giveback 是 HCD 交还令牌的唯一出口：先把状态改成 IDLE（completing = 1），再在同一个线程里调用 urb->complete。',
          [KW.format('dwc2_hub_wq'), '  → dwc2_hub_urb_work(work)', '    → usb_hcd_giveback_urb(urb, 0, 1)',
           '      → dwc2_hub_urb_complete(urb)   ← 断点 ①'],
          ['urb->status = status; urb->actual_length = actual_length;', 'urb->state = URB_IDLE;   // 令牌回到驱动',
           'urb->completing = 1;', 'release(&urb->lock);', 'complete(urb);           // dwc2_hub_urb_complete'],
          ('run', 'hub', 'w_hubrx'), ('tok', 'hub', 'cb', 'IDLE'), ('note', 'hrx', 'active = 0 · urb 已交还'),
          arrows=[('ch7.t', 'cb.b', 'giveback', BLUE)]),
        S('回调里：changes = 0x08 ≠ 0 → queue_work(&dwc2_hub_wq, &dwc2_hub_event_work)，不重新提交',
          '自己给自己派活：当前线程还在跑 urb_work，event_work 排在同一个队列后面。令牌留在驱动手里（IDLE），通道 7 停止轮询。',
          [KW.format('dwc2_hub_wq'), '  → dwc2_hub_urb_work → usb_hcd_giveback_urb', '    → dwc2_hub_urb_complete(urb)',
           '      → queue_work(&dwc2_hub_wq, &dwc2_hub_event_work)'],
          ['for(i = 0; i < n; i++) changes |= dwc2_hub_status[i] << (i * 8);', 'if(changes != 0){',
           '  queue_work(&dwc2_hub_wq, &dwc2_hub_event_work);', '  return;              // 令牌不再交出', '}',
           'usb_submit_urb(urb);   // changes == 0 才重新提交'],
          ('q', 'hubwq', 'w_hubev'), ('tok', 'hub', 'hdrv', 'IDLE'), ('f', 0, 'dwc2_hub_urb：IDLE · 驱动持有'),
          arrows=[('cb.b', 'hubwq.t', 'queue_work(event)', YEL)]),
    ]),
    ('hub_event：读口 3，拓扑变了 → reprobe', [
        S('kworker 取出 event_work → dwc2_hub_event_worker：只对位图点到的口 3 发 GET_STATUS，再清变化位',
          '控制传输走通道 0，在 kworker 里同步等完成；URB 令牌不动，event_worker 只读它的 actual_length 和缓冲区。',
          [KW.format('dwc2_hub_wq'), '  → dwc2_hub_event_worker()   ← 断点 ②', '    → control(1, 0xa3, GET_STATUS, 0, 3, buf, 4)',
           '    → control(1, 0x23, CLEAR_FEATURE, C_PORT_CONNECTION, 3)'],
          ['n = dwc2_hub_urb->actual_length;          // 读令牌里的结果', 'changes = dwc2_hub_status[0];             // 0x08',
           'control(1, 0xa3, GET_STATUS, 0, 3, buf, 4);  // → 0x0101 0x0001',
           'if(status & HUB_PORT_CONNECTION) bitmap |= 1 << 3;', 'control(1, 0x23, CLEAR_FEATURE, C_PORT_CONNECTION, 3, …);'],
          ('run', 'hub', 'w_hubev'), arrows=[('hubwq.run', 'hw.r', '通道 0：GET_STATUS(3) · CLEAR', ORA)], hl=['hw']),
        S('位图 0b0010 → 0b1010 与上次不同：reprobe。先停监视、关所有通道中断，再注销旧设备',
          '整棵树拆掉重建：dwc2_hub_monitoring = 0；cancel_delayed_work_sync(retry)；HAINTMSK = 0；interrupt_rx[] 全清；usbnet 也会重新枚举。',
          [KW.format('dwc2_hub_wq'), '  → dwc2_hub_event_worker()', '    dwc2_hub_monitoring = 0', '    → cancel_delayed_work_sync(&dwc2_hub_retry_work)',
           '    → usb_device_unregister(旧的子设备) · usbnet_detach()'],
          ['printf("dwc2: hub IRQ change=%x connected=%x->%x; reprobe\\n", …);', 'dwc2_hub_monitoring = 0;',
           'cancel_delayed_work_sync(&dwc2_hub_retry_work);', 'wr(HAINTMSK, 0);', 'hub_interrupt_rx.active = 0;',
           'for(...) usb_device_unregister(&usb_hid_child[i]);'],
          ('f', 2, 'Hub 连接位图：0b0010 → 0b1010'), ('note', 'hrx', 'active = 0 · 监视已停')),
    ]),
    ('重新枚举 + 绑定驱动：全部在 dwc2_hub_wq 这一个线程里同步做完', [
        S('dwc2_init()：根口复位 → 枚举 Hub → 各口复位 → 键盘经 TT 枚举：GET_DESCRIPTOR · SET_ADDRESS 4 · SET_CONFIGURATION 1',
          '几百毫秒都在这个 kworker 里，控制传输全走通道 0；别的队列不受影响（键盘、Wi-Fi 各有自己的线程）。',
          [KW.format('dwc2_hub_wq'), '  → dwc2_init()   ← event_worker 末尾 b dwc2_init（尾调用）', '    GDB 里 kworker 的下一帧直接是 dwc2_init', '    → … 通道 0 控制传输（split）'],
          ['GET_DESCRIPTOR(设备, 8)  → mps0 = 8', 'SET_ADDRESS(4)', 'GET_DESCRIPTOR(设备, 18) → 2a7a:8a47',
           'GET_DESCRIPTOR(配置, 59) → HID boot 键盘 · EP1 IN · bInterval 10', 'SET_CONFIGURATION(1)'],
          arrows=[('hubwq.run', 'hw.r', '通道 0：枚举', ORA)], hl=['hw']),
        S('dwc2_publish_hid → usb_device_register → bind(usbkbd_driver) → usbkbd_probe：usb_alloc_urb() 生出第二个令牌',
          '新 URB 从 slab urb_cache 分配，状态 IDLE，归 usbkbd。没有匹配的驱动时 device_register 会 request_module()，交给 kmod 队列去读 .ko（鼠标走这条）。',
          [KW.format('dwc2_hub_wq'), '  → dwc2_init()   （event_worker 尾调用，不占栈帧）', '    → dwc2_publish_hid(4, 8, 0x2a7a, 0x8a47)   dwc2.c:2483',
           '      → usb_device_register → device_register → bind()', '        → usbkbd_probe(udev)   ← 断点 ③'],
          ['kbd = kalloc();', 'kbd->input = input_allocate_device();', 'kbd->irq_urb = usb_alloc_urb();   // state = URB_IDLE',
           'init_work(&kbd->rx_work, usbkbd_rx_work);'],
          ('tok', 'kbd', 'kdrv', 'IDLE'), ('f', 1, 'kbd->irq_urb：IDLE · usbkbd 持有'),
          arrows=[('hubwq.t', 'kdrv.b', 'usb_alloc_urb()', PUR)]),
        S('SET_PROTOCOL(boot) · SET_IDLE(0) · input_register_device → event0 · usb_fill_int_urb(…, usbkbd_irq_complete)',
          'fill 只在 IDLE 时允许：驱动持有令牌时才能改它的端点、缓冲区和回调。',
          [KW.format('dwc2_hub_wq'), '  → … → usbkbd_probe(udev)', '    → input_register_device(kbd->input)   ← 断点 ④',
           '    → usb_fill_int_urb(kbd->irq_urb, …)'],
          ['usb_fill_int_urb(kbd->irq_urb, udev, 1,', '                 kbd->report, 8, usbkbd_irq_complete, kbd, 10);',
           '// usb.c：if(urb->state == URB_IDLE){ … 才写字段 }'],
          ('f', 3, '/dev/input/event0：已注册')),
        S('usb_submit_urb(kbd->irq_urb)：IDLE → SUBMITTED，令牌交给 HCD，落进 interrupt_rx[0]（pending = 1）',
          'usb.c 先改状态再调 ops->submit_urb；dwc2_submit_urb 找一个空的 interrupt_rx 槽，记下 urb，标 pending。',
          [KW.format('dwc2_hub_wq'), '  → … → usbkbd_probe(udev)', '    → usb_submit_urb(kbd->irq_urb)', '      → dwc2_submit_urb(urb)'],
          ['urb->state = URB_SUBMITTED;       // usb_submit_urb', 'r = urb->dev->ops->submit_urb(urb);',
           '// dwc2_submit_urb：', 'req->urb = urb;  req->pending = 1;', 'dwc2_interrupt_schedule_locked();'],
          ('tok', 'kbd', 'rxq', 'SUBMITTED'), ('note', 'rxq', 'pending = 1 · 等通道 6'), ('f', 1, 'kbd->irq_urb：SUBMITTED · HCD 持有'),
          arrows=[('kdrv.b', 'rxq.t', 'usb_submit_urb', RED)]),
        S('dwc2_interrupt_schedule_locked()：通道 6 空闲 → inflight = 1 → dwc2_interrupt_rx_start() 发 SSPLIT，令牌上线',
          '通道 6 一次只服务一个中断端点；多个 HID 接口时按 round-robin 轮流用。',
          [KW.format('dwc2_hub_wq'), '  → … → dwc2_submit_urb(urb)', '    → dwc2_interrupt_schedule_locked()', '      → dwc2_interrupt_rx_start(req)'],
          ['req->pending = 0; req->inflight = 1;', 'interrupt_rx_inflight = i;', 'wr(HCSPLT(6), SPLTENA | HUBADDR | PRTADDR(3));',
           'wr(HCCHAR(6), ... | CHENA);'],
          ('tok', 'kbd', 'ch6', 'SUBMITTED'), ('note', 'rxq', 'inflight = 1'),
          arrows=[('rxq.r', 'ch6.l', 'CHENA', RED)]),
        S('probe 返回 → dwc2_start_hub_monitor()：重新 fill Hub URB，monitoring = 1，mod_delayed_work(retry, 26)',
          'Hub 令牌还在驱动手里（IDLE）：fill 完不立刻提交，等 26 tick 后由 retry_worker 提交。event_worker 返回，kworker 去睡。',
          [KW.format('dwc2_hub_wq'), '  → dwc2_init()   （event_worker 尾调用，不占栈帧）', '    → dwc2_start_hub_monitor()'],
          ['usb_fill_int_urb(dwc2_hub_urb, &dwc2_root_hub, ep,', '                 dwc2_hub_status, 1, dwc2_hub_urb_complete, 0, 12);',
           'dwc2_hub_monitoring = 1;', 'mod_delayed_work(&dwc2_hub_wq, &dwc2_hub_retry_work, 26);'],
          ('dl', 'w_hubre'), ('note', 'hrx', '空 · 等 retry 提交'),
          arrows=[('hubwq.run', 'dl.q', 'mod_delayed_work(26)', GREEN)]),
    ]),
    ('键盘轮询：没按键时 NAK，令牌在 HCD 和两条队列之间打转', [
        S('SSPLIT ACK → CSPLIT → 键盘回 NAK → IRQ 9：schedule_work(&interrupt_rx[0].work) 排进 system_wq',
          'system_wq 有 4 个 kworker 睡在同一个 chan 上：wakeup 把 4 个都叫醒（RUNNABLE），先抢到 wq->lock 的那个取走任务。',
          ['IRQ 9 → dwc2_irq()', '  HAINT bit 6 → HAINTMSK &= ~b6', '  → schedule_work(&ch6_req->work)   // = queue_work(&system_wq, …)'],
          ['if((channels & (1U << 6)) && ch6_req)', '  schedule_work(&ch6_req->work);'],
          ('stop', 'hub'), ('q', 'sys', 'w_kbd6'),
          arrows=[('ch6.t', 'irq.r', 'NAK', RED), ('irq.r', 'sys.q', 'schedule_work', RED)], hl=['irq']),
        S('system_wq 的 #1 抢到：dwc2_interrupt_urb_work → NAK → 放开通道 6，mod_delayed_work(&dwc2_periodic_wq, &retry_work, 1)',
          '返回 -2，不 giveback：令牌退回 interrupt_rx[0]（仍 SUBMITTED），等 bInterval = 10 ms 后再问。其余 3 个线程看到队列空又睡了。',
          [KW.format('system_wq') + '  #1', '  → dwc2_interrupt_urb_work(work)', '    req = container_of(work, …, work)',
           '    → dwc2_interrupt_rx_complete(req)  = -2'],
          ['if(intr & HCINT_NAK){', '  dwc2_interrupt_release_locked(req);   // inflight = 0',
           '  mod_delayed_work(&dwc2_periodic_wq, &req->retry_work, 1);', '  return -2;                           // 不 giveback', '}'],
          ('run', 'sys1', 'w_kbd6'), ('tok', 'kbd', 'rxq', 'SUBMITTED'), ('note', 'rxq', 'inflight = 0 · retry_work 计时'),
          ('dl', 'w_kbdre'), arrows=[('sys.run', 'dl.q', 'mod_delayed_work(1)', GREEN)]),
        S('10 ms 后 tick：interrupt_rx[0].retry_work 到期 → queue_work(&dwc2_periodic_wq, …)',
          '同一个 delayed_work 链表里可以同时挂 Hub 的和键盘的 retry：各自带着 target 队列。',
          ['时钟中断 → workqueue_timer_tick()', '  → queue_work(&dwc2_periodic_wq, &interrupt_rx[0].retry_work.work)'],
          ['queue_work(d->target, &d->work);   // target = &dwc2_periodic_wq'],
          ('stop', 'sys1'), ('q', 'per', 'w_kbdre'),
          arrows=[('tick.r', 'dl.l', '到期', GREEN), ('dl.q', 'per.q', 'queue_work', GREEN)], hl=['tick']),
        S('dwc2_periodic_wq 的 kworker：dwc2_interrupt_retry_work → pending = 1 → 调度 → 通道 6 再发 SSPLIT，令牌又上线',
          '从这里开始，没人按键时就是 1 → 2 → 3 → 4 每 10 ms 一圈：令牌一直是 SUBMITTED，usbkbd 完全不知道。',
          [KW.format('dwc2_periodic_wq'), '  → dwc2_interrupt_retry_work(work)', '    req = container_of(…, retry_work)',
           '    → dwc2_interrupt_schedule_locked() → rx_start'],
          ['if(req->urb && req->urb->dev && !req->inflight)', '  req->pending = 1;', 'dwc2_interrupt_schedule_locked();'],
          ('run', 'per', 'w_kbdre'), ('tok', 'kbd', 'ch6', 'SUBMITTED'), ('note', 'rxq', 'inflight = 1'),
          arrows=[('per.run', 'ch6.b', 'CHENA', RED)]),
        S('同时 Hub 的 retry 也到期：retry_worker 发现 active = 0 → usb_submit_urb(dwc2_hub_urb)，Hub 令牌也交回 HCD',
          'dwc2_submit_hub_urb：hub_interrupt_rx.urb = urb，active = 1，立刻 dwc2_hub_interrupt_start()。回到步骤 0 的循环。',
          [KW.format('dwc2_hub_wq'), '  → dwc2_hub_retry_worker()', '    → usb_submit_urb(dwc2_hub_urb)', '      → dwc2_submit_hub_urb → dwc2_hub_interrupt_start'],
          ['else if(dwc2_hub_monitoring && dwc2_hub_urb != 0)', '  resubmit = 1;', '…', 'if(resubmit && usb_submit_urb(dwc2_hub_urb) < 0)',
           '  mod_delayed_work(&dwc2_hub_wq, &dwc2_hub_retry_work, 26);'],
          ('stop', 'per'), ('q', 'hubwq', 'w_hubre'), ('run', 'hub', 'w_hubre'), ('tok', 'hub', 'ch7', 'SUBMITTED'),
          ('note', 'hrx', 'active = 1'), ('f', 0, 'dwc2_hub_urb：SUBMITTED · HCD 持有'),
          arrows=[('hdrv.b', 'hrx.t', 'usb_submit_urb', RED), ('hrx.r', 'ch7.l', 'CHENA', RED)]),
    ]),
    ('按键：DATA 让键盘 URB 完成，令牌经两条队列回到驱动，再被交出去', [
        S('按下 l：CSPLIT 拿到 DATA 8 B（00 00 0f 00 00 00 00 00），DMA 写进 kbd->report，IRQ 9 再 schedule_work',
          '令牌还在 HCD 手里；数据已经在令牌的缓冲区里了。',
          ['IRQ 9 → dwc2_irq()', '  → schedule_work(&interrupt_rx[0].work)'],
          ['// HCINT6 = XFERCOMPL | ACK · HCTSIZ6 剩余 0', '// kbd->report = 00 00 0f 00 00 00 00 00'],
          ('stop', 'hub'), ('q', 'sys', 'w_kbd6'), ('f', 4, 'report[8]：00 00 0f 00 00 00 00 00（l）'),
          arrows=[('ch6.t', 'irq.r', 'DATA0 · XFERCOMPL', RED), ('irq.r', 'sys.q', 'schedule_work', RED)], hl=['irq', 'hw']),
        S('system_wq #2：dwc2_interrupt_urb_work → 返回 8 → usb_hcd_giveback_urb：SUBMITTED → IDLE，调用 usbkbd_irq_complete',
          '这回 giveback 了：令牌交还 usbkbd，回调和上面的 HCD 代码在同一个 system_wq 线程里。',
          [KW.format('system_wq') + '  #2', '  → dwc2_interrupt_urb_work(work)', '    → usb_hcd_giveback_urb(urb, 0, 8)',
           '      → usbkbd_irq_complete(urb)'],
          ['result = dwc2_interrupt_rx_complete(req);   // 8', 'usb_hcd_giveback_urb(urb, result < 0 ? -1 : 0,',
           '                     result < 0 ? 0 : result);', '// → urb->state = URB_IDLE; completing = 1; complete(urb);'],
          ('run', 'sys2', 'w_kbd6'), ('tok', 'kbd', 'cb', 'IDLE'), ('note', 'rxq', 'inflight = 0 · urb 已交还'),
          ('f', 1, 'kbd->irq_urb：IDLE · completing'), arrows=[('ch6.t', 'cb.b', 'giveback', BLUE)]),
        S('usbkbd_irq_complete 只做一件事：queue_work(&usbkbd_wq, &kbd->rx_work)。令牌停在 usbkbd 手里（IDLE）',
          '回调里不处理按键、不重新提交：慢活交给 usbkbd_wq。这段时间通道 6 不再轮询这个键盘。',
          [KW.format('system_wq') + '  #2', '  → … → usbkbd_irq_complete(urb)', '    → queue_work(&usbkbd_wq, &kbd->rx_work)'],
          ['kbd->status = urb->status;', 'kbd->actual = urb->actual_length;', 'queue_work(&usbkbd_wq, &kbd->rx_work);'],
          ('q', 'kbdwq', 'w_rx'), ('tok', 'kbd', 'kdrv', 'IDLE'), ('f', 1, 'kbd->irq_urb：IDLE · usbkbd 持有'),
          arrows=[('cb.b', 'kbdwq.t', 'queue_work(rx_work)', YEL)]),
        S('usbkbd_wq 的 kworker：usbkbd_rx_work 读 report、和上次比较 → input_report_key(KEY_L, 1) → kbd_tty → consoleintr',
          'rx_work 不嵌在 HCD 记录里，而在 struct usbkbd_state 里：container_of 找回 kbd，再用 kbd->report / kbd->irq_urb。',
          [KW.format('usbkbd_wq'), '  → usbkbd_rx_work(work)', '    kbd = container_of(work, struct usbkbd_state, rx_work)',
           '    → input_report_key(kbd->input, KEY_L, 1) → kbd_tty()'],
          ['dc ivac kbd->report;                    // DMA 写过，先失效 cache', 'for(新出现的键) input_report_key(…, 1);',
           'for(消失的键)   input_report_key(…, 0);', 'input_sync(kbd->input);', 'kbd_tty(kbd, c);   // → consoleintr(c)'],
          ('stop', 'sys2'), ('run', 'kbd', 'w_rx')),
        S('rx_work 末尾：usb_submit_urb(kbd->irq_urb)，令牌再交给 HCD → interrupt_rx[0] → 通道 6。一次按键 = 令牌转一圈',
          '松开时还会再来一份全 0 报告，令牌再走一遍同样的路。',
          [KW.format('usbkbd_wq'), '  → usbkbd_rx_work(work)', '    → usb_submit_urb(kbd->irq_urb)', '      → dwc2_submit_urb → schedule → rx_start'],
          ['if(rearm && usb_submit_urb(kbd->irq_urb) < 0){', '  …', '}'],
          ('tok', 'kbd', 'ch6', 'SUBMITTED'), ('note', 'rxq', 'inflight = 1'), ('f', 1, 'kbd->irq_urb：SUBMITTED · HCD 持有'),
          arrows=[('kdrv.b', 'rxq.t', 'usb_submit_urb', RED), ('rxq.r', 'ch6.l', 'CHENA', RED)]),
    ]),
    ('拔出：Hub 令牌照常报信，键盘令牌被 kill 出局', [
        S('拔掉键盘：口 3 断开 → 通道 7 下一次 IN 拿到 08 → IRQ → hub_interrupt_rx.work → giveback → dwc2_hub_urb_complete',
          '和插入时（步骤 1）同一条路：Hub 令牌回到驱动，event_work 排进 dwc2_hub_wq。',
          [KW.format('dwc2_hub_wq'), '  → dwc2_hub_urb_work → usb_hcd_giveback_urb', '    → dwc2_hub_urb_complete(urb)   ← 断点 ①',
           '      → queue_work(&dwc2_hub_wq, &dwc2_hub_event_work)'],
          ['changes = 0x08;', 'queue_work(&dwc2_hub_wq, &dwc2_hub_event_work);'],
          ('stop', 'kbd'), ('run', 'hub', 'w_hubrx'), ('q', 'hubwq', 'w_hubev'), ('tok', 'hub', 'hdrv', 'IDLE'),
          ('note', 'hrx', 'active = 0 · urb 已交还'), ('f', 0, 'dwc2_hub_urb：IDLE · 驱动持有'), ('f', 2, 'Hub 口 3：已断开，变化位待读'),
          arrows=[('ch7.t', 'hdrv.b', 'giveback', BLUE)], hl=['hw']),
        S('hub_event：GET_STATUS(3) → 0x0100 0x0001（没连接）→ 位图 0b1010 → 0b0010 → reprobe：HAINTMSK = 0，interrupt_rx[] 清零',
          '先让 HCD 停止产生中断，再调驱动的 remove：否则另一个 CPU 可能还在用旧 URB 走通道 6 的快路径。',
          [KW.format('dwc2_hub_wq'), '  → dwc2_hub_event_worker()   ← 断点 ②', '    wr(HAINTMSK, 0)', '    interrupt_rx[i].inflight = pending = 0'],
          ['acquire(&usb_lock);', 'wr(HAINTMSK, 0);', 'interrupt_rx_inflight = -1;',
           'for(i…) interrupt_rx[i].inflight = interrupt_rx[i].pending = 0;', 'release(&usb_lock);'],
          ('run', 'hub', 'w_hubev'), ('tok', 'kbd', 'rxq', 'SUBMITTED'), ('note', 'rxq', 'inflight = pending = 0（已静默）'),
          ('f', 2, 'Hub 连接位图：0b1010 → 0b0010')),
        S('usb_device_unregister → usbkbd_remove → usb_kill_urb：killed = 1，SUBMITTED → ops->kill_urb → KILLED',
          'dwc2_kill_urb 停通道 6，cancel_delayed_work_sync(&retry_work)、cancel_work_sync(&work) 把还在路上的工单收回，req->urb = 0。',
          [KW.format('dwc2_hub_wq'), '  → dwc2_hub_event_worker()', '    → usb_device_unregister(&usb_hid_child[0])',
           '      → usbkbd_remove(udev)', '        → usb_kill_urb(kbd->irq_urb) → dwc2_kill_urb()'],
          ['urb->killed = 1;                     // usb_kill_urb', 'udev->ops->kill_urb(urb);            // dwc2_kill_urb：',
           '  halt_channel(6); HAINTMSK &= ~b6;', '  cancel_delayed_work_sync(&req->retry_work);', '  cancel_work_sync(&req->work);',
           '  req->urb = 0;', 'urb->state = URB_KILLED;'],
          ('tok', 'kbd', 'dead', 'KILLED'), ('note', 'rxq', '空（urb = 0）'), ('f', 1, 'kbd->irq_urb：KILLED'),
          arrows=[('rxq.t', 'dead.b', 'usb_kill_urb', GRAY)]),
        S('cancel_work_sync(&kbd->rx_work) · input_unregister_device（event0 消失）· usb_free_urb：令牌回 slab',
          '键盘的 URB 生命到此结束：usb_alloc_urb（步骤 3）→ 若干圈 SUBMITTED / IDLE → KILLED → free。',
          [KW.format('dwc2_hub_wq'), '  → … → usbkbd_remove(udev)', '    → cancel_work_sync(&kbd->rx_work)', '    → input_unregister_device()',
           '    → usb_free_urb(kbd->irq_urb)'],
          ['cancel_work_sync(&kbd->rx_work);', 'input_unregister_device(kbd->input);', 'usb_free_urb(kbd->irq_urb);   // kmem_cache_free',
           'kfree(kbd);'],
          ('tok', 'kbd', None, 'KILLED'), ('f', 1, 'kbd->irq_urb：已释放'), ('f', 3, '/dev/input/event0：已注销'),
          ('f', 4, 'report[8]：—')),
        S('dwc2_init() 重新枚举（没有键盘了）→ dwc2_start_hub_monitor()：fill Hub URB，retry 26 tick 后提交 → 回到步骤 0',
          'Hub 的令牌整个过程中只有这一个：每一代 Hub 都重新 fill，从不释放。',
          [KW.format('dwc2_hub_wq'), '  → dwc2_init()   （event_worker 尾调用，不占栈帧）', '    → dwc2_start_hub_monitor()'],
          ['usb_fill_int_urb(dwc2_hub_urb, …, dwc2_hub_urb_complete, …);', 'dwc2_hub_monitoring = 1;',
           'mod_delayed_work(&dwc2_hub_wq, &dwc2_hub_retry_work, 26);'],
          ('dl', 'w_hubre'), ('note', 'hrx', '空 · 等 retry 提交'),
          arrows=[('hubwq.run', 'dl.q', 'mod_delayed_work(26)', GREEN)]),
    ]),
]


# Every beat's arrows, numbered in the order things happen, each with what that step does.
# (from, to, label, colour); the circled number is added from the position in the list.
BEAT_ARROWS = {
    1: [('tick.r', 'dl.l', '每 10 ms 扫一次：retry 还没到期', GREEN)],
    2: [('tick.r', 'dl.l', '到期：从定时链表摘下 retry_work', GREEN),
        ('dl.q', 'hubwq.q', 'queue_work → dwc2_hub_wq，wakeup', GREEN)],
    3: [('hubwq.run', 'ch7.b', 'retry_worker → interrupt_start：写 HCCHAR7·CHENA', BLUE)],
    4: [('ch7.t', 'irq.r', 'IN → Hub 回 NAK：HCINT7 = 0x12', RED),
        ('irq.r', 'hubwq.q', 'dwc2_irq：queue_work(hub_interrupt_rx.work)', RED)],
    5: [('ch7.l', 'hrx.r', 'urb_work 返回 -2：令牌退回记录', RED),
        ('hubwq.run', 'dl.q', 'mod_delayed_work(26)：retry 挂回定时链表', GREEN)],
    6: [('hw.r', 'ch7.t', '插入：Hub 口 3 置变化位，等通道 7 来问', ORA)],
    7: [('tick.r', 'dl.l', '260 ms 到期 → retry 进队列', GREEN),
        ('hubwq.run', 'ch7.b', 'retry_worker：写 HCCHAR7·CHENA', BLUE)],
    8: [('hw.r', 'ch7.t', 'Hub 回 DATA 08（口 3 变了）', ORA),
        ('ch7.t', 'irq.r', 'XFERCOMPL：DMA 写 08', RED),
        ('irq.r', 'hubwq.q', 'queue_work(hub_interrupt_rx.work)', RED)],
    9: [('ch7.t', 'cb.b', 'urb_work 返回 1 → giveback：IDLE，调 complete()', BLUE)],
    10: [('cb.b', 'hubwq.t', 'changes = 08 → queue_work(event_work)', ORA),
         ('cb.l', 'hdrv.r', '回调返回：不重提交', BLUE)],
    11: [('hubwq.run', 'hw.r', 'event_worker · 通道 0：GET_STATUS(3) → CLEAR', ORA)],
    12: [('hubwq.run', 'hw.r', 'reprobe：停监视 · HAINTMSK = 0 · 注销旧设备', ORA)],
    13: [('hubwq.run', 'hw.r', 'dwc2_init · 通道 0：复位 → 枚举 → SET_ADDRESS 4', ORA)],
    14: [('hubwq.t', 'kdrv.b', 'usbkbd_probe → usb_alloc_urb：生出 K', PUR)],
    15: [('hubwq.run', 'hw.r', '通道 0：SET_PROTOCOL · SET_IDLE · fill URB', ORA)],
    16: [('kdrv.b', 'rxq.t', 'usb_submit_urb：IDLE → SUBMITTED', BLUE)],
    17: [('rxq.r', 'ch6.l', '通道 6 空闲 → rx_start：SSPLIT', BLUE)],
    18: [('hubwq.run', 'dl.q', 'start_hub_monitor：mod_delayed_work(26)', GREEN)],
    19: [('ch6.t', 'irq.r', 'CSPLIT → 键盘回 NAK', RED),
         ('irq.r', 'sys.q', 'schedule_work(interrupt_rx[0].work)', RED)],
    20: [('ch6.l', 'rxq.r', 'NAK：放开通道 6，K 退回记录', RED),
         ('sys.run', 'dl.q', 'mod_delayed_work(periodic, 1)', GREEN)],
    21: [('tick.r', 'dl.l', '10 ms 到期', GREEN),
         ('dl.q', 'per.q', 'queue_work → dwc2_periodic_wq', GREEN)],
    22: [('per.run', 'ch6.b', 'retry_work → 调度：通道 6 再发 SSPLIT', BLUE)],
    23: [('hdrv.b', 'hrx.t', 'retry_worker：usb_submit_urb(H)', BLUE),
         ('hrx.r', 'ch7.l', 'interrupt_start：CHENA', BLUE)],
    24: [('hw.r', 'ch6.t', '按下 l：键盘回 DATA 8 B', ORA),
         ('ch6.t', 'irq.r', 'XFERCOMPL：DMA 写 report', RED),
         ('irq.r', 'sys.q', 'schedule_work', RED)],
    25: [('ch6.t', 'cb.b', 'urb_work 返回 8 → giveback：调 usbkbd_irq_complete', BLUE)],
    26: [('cb.b', 'kbdwq.t', 'queue_work(&usbkbd_wq, &kbd->rx_work)', ORA),
         ('cb.r', 'kdrv.l', '回调返回：K 归 usbkbd', BLUE)],
    27: [('kbdwq.run', 'kdrv.b', 'rx_work：report → KEY_L → tty', PUR, (1225, TOP + 291))],
    28: [('kdrv.b', 'rxq.t', 'rx_work 末尾：usb_submit_urb(K)', BLUE),
         ('rxq.r', 'ch6.l', '通道 6：SSPLIT 上线', BLUE)],
    29: [('hw.r', 'ch7.t', '拔出：Hub 回 08', ORA),
         ('ch7.t', 'hdrv.b', 'giveback → complete → queue_work(event)', BLUE)],
    30: [('hubwq.run', 'hw.r', 'event_worker：GET_STATUS(3) = 没连接 → reprobe', ORA),
         ('ch6.l', 'rxq.r', 'halt 通道 6，K 退回记录', RED)],
    31: [('rxq.t', 'dead.b', 'usbkbd_remove → usb_kill_urb：→ KILLED', GRAY)],
    32: [('hubwq.t', 'dead.b', 'cancel rx_work · 注销 event0 · usb_free_urb', GRAY)],
    33: [('hubwq.run', 'hw.r', 'dwc2_init：重新枚举（没有键盘）', ORA),
         ('hubwq.run', 'dl.q', 'start_hub_monitor：mod_delayed_work(26)', GREEN)],
}
_k = 0
for _title, _beats in STEPS:
    for _b in _beats:
        _k += 1
        _b['arrows'] = [(e[0], e[1], '①②③④'[i] + ' ' + e[2]) + tuple(e[3:]) for i, e in enumerate(BEAT_ARROWS[_k])]
assert _k == len(BEAT_ARROWS)


# Each step's call chain; the set is the beats (0-based, within the step) that line belongs to.
ALL = set(range(9))
CHAINS = [
    [('时钟中断 → workqueue_timer_tick()                timer.c:81 → workqueue.c:244', {1}),
     ('  → queue_work(&dwc2_hub_wq, &dwc2_hub_retry_work.work)', {1}),
     ('kthread_entry → kworker(&dwc2_hub_wq)            workqueue.c:35  work->func(work)', {2}),
     ('  → dwc2_hub_retry_worker()                      dwc2.c:1146', {2}),
     ('    → dwc2_hub_interrupt_start()                 dwc2.c:1110   写 HCCHAR7，通道 7 发 IN', {2}),
     ('IRQ 9 → dwc2_irq()                               dwc2.c:1971   NAK', {3}),
     ('  → queue_work(&dwc2_hub_wq, &hub_interrupt_rx.work)', {3}),
     ('kthread_entry → kworker(&dwc2_hub_wq)            workqueue.c:35', {4}),
     ('  → dwc2_hub_urb_work()                          dwc2.c:1247', {4}),
     ('    → dwc2_hub_interrupt_complete() = -2         dwc2.c:1201   NAK，不 giveback', {4}),
     ('      → mod_delayed_work(&dwc2_hub_wq, &dwc2_hub_retry_work, 26)', {4})],
    [('（插上键盘：Hub 口 3 置连接位 + 变化位，等下一次轮询）', {0}),
     ('时钟中断 → workqueue_timer_tick() → queue_work(&dwc2_hub_wq, &dwc2_hub_retry_work.work)', {1}),
     ('kworker(&dwc2_hub_wq) → dwc2_hub_retry_worker() → dwc2_hub_interrupt_start()', {1}),
     ('IRQ 9 → dwc2_irq() → queue_work(&dwc2_hub_wq, &hub_interrupt_rx.work)   XFERCOMPL，位图 08', {2}),
     ('kthread_entry → kworker(&dwc2_hub_wq)            workqueue.c:35', {3, 4}),
     ('  → dwc2_hub_urb_work()                          dwc2.c:1247', {3, 4}),
     ('    → dwc2_hub_interrupt_complete() = 1          dwc2.c:1201', {3}),
     ('    → usb_hcd_giveback_urb(urb, 0, 1)            usb.c:236     SUBMITTED → IDLE', {3, 4}),
     ('      → dwc2_hub_urb_complete()                  dwc2.c:1693   ← 断点 ①', {3, 4}),
     ('        → queue_work(&dwc2_hub_wq, &dwc2_hub_event_work)', {4})],
    [('kthread_entry → kworker(&dwc2_hub_wq)            workqueue.c:35', {0, 1}),
     ('  → dwc2_hub_event_worker()                      dwc2.c:1758   ← 断点 ②', {0, 1}),
     ('    → control(1, 0xa3, GET_STATUS, 0, 3, buf, 4)          通道 0', {0}),
     ('    → control(1, 0x23, CLEAR_FEATURE, C_PORT_CONNECTION, 3)', {0}),
     ('    位图 0b0010 → 0b1010，变了 → reprobe：', {1}),
     ('    → cancel_delayed_work_sync(&dwc2_hub_retry_work)', {1}),
     ('    → wr(HAINTMSK, 0)；interrupt_rx[] 清零；hub_interrupt_rx.active = 0', {1}),
     ('    → usb_device_unregister(旧子设备) · usbnet_detach()', {1}),
     ('    → b dwc2_init（尾调用，不留栈帧 → 步骤 3）', {1})],
    [('kthread_entry → kworker(&dwc2_hub_wq)            workqueue.c:35', ALL),
     ('  → dwc2_init()                                  dwc2.c:2140   （event_worker 尾调用进来）', ALL),
     ('    → 口 3：SET_ADDRESS(4) · GET_DESCRIPTOR · SET_CONFIGURATION(1)     通道 0', {0}),
     ('    → dwc2_publish_hid(4, 8, 0x2a7a, 0x8a47)     dwc2.c:2483', {1, 2, 3, 4}),
     ('      → usb_device_register()                    usb.c:130', {1, 2, 3, 4}),
     ('        → device_register()                      device.c:457', {1, 2, 3, 4}),
     ('          → bind()                               device.c:58   id c03s01p01 匹配', {1, 2, 3, 4}),
     ('            → usbkbd_probe()                     usbkbd.c:277  ← 断点 ③', {1, 2, 3, 4}),
     ('              → usb_alloc_urb()                  usb.c:160     令牌诞生，IDLE', {1}),
     ('              → SET_PROTOCOL(boot) · SET_IDLE(0)', {2}),
     ('              → input_register_device()          usbkbd.c:324  ← 断点 ④，event0', {2}),
     ('              → usb_fill_int_urb()               usb.c:180', {2}),
     ('              → usb_submit_urb(kbd->irq_urb)     usb.c:203     IDLE → SUBMITTED', {3, 4}),
     ('                → dwc2_submit_urb()              dwc2.c:1265   落进 interrupt_rx[0]', {3, 4}),
     ('                  → dwc2_interrupt_schedule_locked()   dwc2.c:959', {4}),
     ('                    → dwc2_interrupt_rx_start()        dwc2.c:895   通道 6 发 SSPLIT', {4}),
     ('    → dwc2_start_hub_monitor()                   dwc2.c:1720', {5}),
     ('      → mod_delayed_work(&dwc2_hub_wq, &dwc2_hub_retry_work, 26)', {5})],
    [('IRQ 9 → dwc2_irq()                               dwc2.c:1971   NAK', {0}),
     ('  → schedule_work(&interrupt_rx[0].work)         dwc2.c:2024   = queue_work(&system_wq, …)', {0}),
     ('kthread_entry → kworker(&system_wq)  #1          workqueue.c:35', {1}),
     ('  → dwc2_interrupt_urb_work()                    dwc2.c:1481', {1}),
     ('    → dwc2_interrupt_rx_complete() = -2          dwc2.c:1356   NAK，不 giveback', {1}),
     ('      → mod_delayed_work(&dwc2_periodic_wq, &interrupt_rx[0].retry_work, 1)', {1}),
     ('时钟中断 → workqueue_timer_tick() → queue_work(&dwc2_periodic_wq, &…retry_work.work)', {2}),
     ('kthread_entry → kworker(&dwc2_periodic_wq)       workqueue.c:35', {3}),
     ('  → dwc2_interrupt_retry_work()                  dwc2.c:1331', {3}),
     ('    → dwc2_interrupt_schedule_locked() → dwc2_interrupt_rx_start()    通道 6 再发', {3}),
     ('kthread_entry → kworker(&dwc2_hub_wq)            （Hub 的 retry 同时到期）', {4}),
     ('  → dwc2_hub_retry_worker()                      dwc2.c:1146', {4}),
     ('    → usb_submit_urb(dwc2_hub_urb)               usb.c:203', {4}),
     ('      → dwc2_submit_hub_urb()                    dwc2.c:1179', {4}),
     ('        → dwc2_hub_interrupt_start()             dwc2.c:1110   Hub 令牌回到 HCD', {4})],
    [('IRQ 9 → dwc2_irq() → schedule_work(&interrupt_rx[0].work)      DATA0 8 B', {0}),
     ('kthread_entry → kworker(&system_wq)  #2          workqueue.c:35', {1, 2}),
     ('  → dwc2_interrupt_urb_work()                    dwc2.c:1481', {1, 2}),
     ('    → dwc2_interrupt_rx_complete() = 8           dwc2.c:1356', {1}),
     ('    → usb_hcd_giveback_urb(urb, 0, 8)            usb.c:236     SUBMITTED → IDLE', {1, 2}),
     ('      → usbkbd_irq_complete()                    usbkbd.c:260', {1, 2}),
     ('        → queue_work(&usbkbd_wq, &kbd->rx_work)', {2}),
     ('kthread_entry → kworker(&usbkbd_wq)              workqueue.c:35', {3, 4}),
     ('  → usbkbd_rx_work()                             usbkbd.c:163', {3, 4}),
     ('    → input_report_key(kbd->input, KEY_L, 1) → input_sync()', {3}),
     ('    → kbd_tty() → consoleintr()                  usbkbd.c:104', {3}),
     ('    → usb_submit_urb(kbd->irq_urb)               usbkbd.c:249  再交给 HCD', {4}),
     ('      → dwc2_submit_urb() → dwc2_interrupt_schedule_locked() → dwc2_interrupt_rx_start()', {4})],
    [('（通道 7 → IRQ 9 → hub_interrupt_rx.work，同步骤 1）', {0}),
     ('kthread_entry → kworker(&dwc2_hub_wq)            workqueue.c:35', ALL),
     ('  → dwc2_hub_urb_work() → usb_hcd_giveback_urb() → dwc2_hub_urb_complete()   ← 断点 ①', {0}),
     ('    → queue_work(&dwc2_hub_wq, &dwc2_hub_event_work)', {0}),
     ('  → dwc2_hub_event_worker()                      dwc2.c:1758   ← 断点 ②', {1, 2, 3, 4}),
     ('    → GET_STATUS(3) = 0x0100（已断开）→ reprobe：wr(HAINTMSK, 0)', {1}),
     ('    → usb_device_unregister(&usb_hid_child[0])   usb.c:139 → device_unregister()', {2, 3}),
     ('      → usbkbd_remove()                          usbkbd.c:355', {2, 3}),
     ('        → usb_kill_urb(kbd->irq_urb)             usb.c:278', {2}),
     ('          → dwc2_kill_urb()                      dwc2.c:1499   停通道 6，收回 retry_work 和 work', {2}),
     ('          → urb->state = URB_KILLED', {2}),
     ('        → cancel_work_sync(&kbd->rx_work)', {3}),
     ('        → input_unregister_device()              event0 消失', {3}),
     ('        → usb_free_urb()                         usb.c:171     令牌回 slab', {3}),
     ('    → b dwc2_init → dwc2_start_hub_monitor()     dwc2.c:1720 → 回到步骤 0', {4})],
]
assert len(CHAINS) == len(STEPS)

TABLE = [
    ('0', '空闲轮询', 'Hub：HCD 记录 ⇄ 通道 7（SUBMITTED，NAK 不交还）', 'IRQ 9 · dwc2_hub_wq · 时钟'),
    ('1', '插入', 'Hub：通道 7 → giveback → 回调 → 驱动（IDLE，不再提交）', 'IRQ 9 · dwc2_hub_wq'),
    ('2', 'hub_event', 'Hub：驱动手里不动；读它的 actual_length / 缓冲区', 'dwc2_hub_wq（通道 0 同步控制传输）'),
    ('3', '枚举 + probe', '键盘：usb_alloc_urb → IDLE → fill → submit → interrupt_rx[0] → 通道 6', 'dwc2_hub_wq（probe 在 Hub 的线程里）'),
    ('4', 'NAK 轮询', '键盘：通道 6 ⇄ interrupt_rx[0]（SUBMITTED）；Hub：驱动 → submit → 通道 7', 'IRQ 9 · system_wq · 时钟 · dwc2_periodic_wq'),
    ('5', '按键', '键盘：通道 6 → giveback → 回调 → usbkbd（IDLE）→ submit → 通道 6', 'IRQ 9 · system_wq · usbkbd_wq'),
    ('6', '拔出', 'Hub：同步骤 1、2；键盘：interrupt_rx[0] → kill → KILLED → free', 'IRQ 9 · dwc2_hub_wq'),
]


# ------------------------------------------------------------------ state machine
def run_steps():
    st = dict(q={k: [] for k in QNAME}, dl=['w_hubre'], run={p: None for p in PIDS},
              tok={'hub': ['hrx', 'SUBMITTED'], 'kbd': [None, 'IDLE']},
              note={'rxq': '空（还没有键盘）', 'hrx': 'active = 1 · 等 retry 布防'},
              f=['dwc2_hub_urb：SUBMITTED · HCD 持有', 'kbd->irq_urb：（还没分配）', 'Hub 连接位图：0b0010（口 1 = 网卡）',
                 '/dev/input/event0：—', 'report[8]：—'])
    beats = []
    for si, (title, bl) in enumerate(STEPS):
        for b in bl:
            for op in b['ops']:
                k = op[0]
                if k in ('q', 'dl', 'run'):
                    w = op[-1]
                    for q in st['q'].values():
                        if w in q:
                            q.remove(w)
                    if w in st['dl']:
                        st['dl'].remove(w)
                    for p in st['run']:
                        if st['run'][p] == w:
                            st['run'][p] = None
                    if k == 'q':
                        st['q'][op[1]].append(w)
                    elif k == 'dl':
                        st['dl'].append(w)
                    else:
                        st['run'][op[1]] = w
                elif k == 'stop':
                    st['run'][op[1]] = None
                elif k == 'tok':
                    st['tok'][op[1]] = [op[2], op[3]]
                elif k == 'note':
                    st['note'][op[1]] = op[2]
                elif k == 'f':
                    st['f'][op[1]] = op[2]
            beats.append(dict(step=si, title=title, b=b, st=json.loads(json.dumps(st))))
    return beats


def proc_view(st):
    v = {}
    for p, q in PIDS.items():
        w = st['run'][p]
        if w:
            v[p] = ('RUNNING', WORKS[w][1] + '()')
        elif st['q'][q]:
            v[p] = ('RUNNABLE', 'wakeup 过了，等调度')
        else:
            v[p] = ('SLEEPING', 'chan = &' + QNAME[q])
    return v


def work_locs(st):
    locs = {}
    for q, lst in st['q'].items():
        for i, w in enumerate(lst):
            locs[w] = ('q', q, i)
    for i, w in enumerate(st['dl']):
        locs[w] = ('dl', i)
    for p, w in st['run'].items():
        if w:
            locs[w] = ('run', PIDS[p])
    return locs


GAB = TOP + 143          # gap between bands A and B
GBC = TOP + 291          # gap between bands B and C
BOT = SLOT0 + 104        # bottom of the struct workqueue boxes


def P(k):
    x, y = PLACES[k][0], PLACES[k][1]
    return x, y


def colx(q):
    return COLS[q][0], COLS[q][0] + COLS[q][1] / 2, COLS[q][0] + COLS[q][1]


def route(a, b):
    """orthogonal paths through the gaps between bands and columns"""
    pa, pb = a.split('.')[0], b.split('.')[0]
    irq_y = PROD['irq'][0] + 50
    if b == 'irq.r':                                  # a channel raises IRQ 9
        x, y = P(pa)
        cx = x + PW / 2
        return [(cx, y), (cx, GAB), (213, GAB), (213, irq_y - 12), (GX + GW, irq_y - 12)]
    if a == 'irq.r':                                  # the top half queues a work
        x0, _, _ = colx(pb)
        return [(GX + GW, irq_y + 14), (221, irq_y + 14), (221, GBC), (x0 - 7, GBC), (x0 - 7, SLOT0 + 10), (x0, SLOT0 + 10)]
    if a == 'tick.r':
        ty = PROD['tick'][0] + 46
        return [(GX + GW, ty), (217, ty), (217, SLOT0 + 10), (COLS['dl'][0], SLOT0 + 10)]
    if a == 'dl.q':                                   # timer: delayed list -> target queue
        _, dc, _ = colx('dl')
        _, qc, _ = colx(pb)
        return [(dc + 40, BOT), (dc + 40, BOT + 18), (qc, BOT + 18), (qc, BOT)]
    if b == 'dl.q':                                   # mod_delayed_work from a running kworker
        x0, _, x1 = colx(pa)
        _, dc, _ = colx('dl')
        return [(x1 - 12, CY + 113), (x1 + 7, CY + 113), (x1 + 7, BOT + 10), (dc - 30, BOT + 10), (dc - 30, BOT)]
    if a.endswith('.run') and b.endswith('.b'):        # kworker arms a channel right above it
        _, _, x1 = colx(pa)
        return [(x1 - 12, CY + 100), (x1 - 12, BY + PH)]
    if a == 'hubwq.run' and b == 'hw.r':              # control transfers on channel 0
        _, c, _ = colx('hubwq')
        hy = PROD['hw'][0] + 60
        return [(c - 60, CY + 9), (c - 60, GBC), (225, GBC), (225, hy), (GX + GW, hy)]
    if a == 'cb.b':                                   # completion handler queues the next work
        x, _ = P('cb')
        q0, _, _ = colx(pb)
        if pb == 'hubwq':
            return [(x + 40, AY + PH), (x + 40, GAB), (530, GAB), (530, GBC), (q0 - 7, GBC), (q0 - 7, SLOT0 + 10),
                    (q0, SLOT0 + 10)]
        return [(x + 250, AY + PH), (x + 250, GAB), (1150, GAB), (1150, GBC), (q0 - 7, GBC), (q0 - 7, SLOT0 + 10),
                (q0, SLOT0 + 10)]
    if a == 'hubwq.t' and b == 'kdrv.b':              # usbkbd_probe allocates the keyboard URB
        _, c, _ = colx('hubwq')
        kx, _ = P('kdrv')
        return [(c + 50, CY + 9), (c + 50, GBC), (840, GBC), (840, GAB), (kx + 70, GAB), (kx + 70, AY + PH)]
    if a == 'hw.r':                                   # the device answers on a channel's next IN
        hy = PROD['hw'][0] + 28
        tx = P(pb)[0] + 60
        return [(GX + GW, hy), (209, hy), (209, GAB - 6), (tx, GAB - 6), (tx, BY)]
    if a == 'kbdwq.run' and b == 'kdrv.b':            # rx_work reads the report the URB carried
        x0, _, _ = colx('kbdwq')
        kx, _ = P('kdrv')
        return [(x0 + 30, CY + 4), (x0 + 30, GBC), (1150, GBC), (1150, GAB), (kx + 250, GAB), (kx + 250, AY + PH)]
    if a == 'hubwq.t' and b == 'dead.b':              # usbkbd_remove frees the URB
        _, c, _ = colx('hubwq')
        dx, _ = P('dead')
        return [(c + 50, CY + 9), (c + 50, GBC), (1150, GBC), (1150, GAB), (dx + 70, GAB), (dx + 70, AY + PH)]
    xa, ya = P(pa)
    xb, yb = P(pb)
    if ya == yb:                                      # neighbours in one row
        # through the gap above row A / below row B, so neither the line nor its label covers a token
        sx, tx = (xa + 60, xb + PW - 60) if xa > xb else (xa + PW - 60, xb + 60)
        if ya == AY:
            return [(sx, ya), (sx, ya - 9), (tx, ya - 9), (tx, yb)]
        return [(sx, ya + PH), (sx, ya + PH + 9), (tx, ya + PH + 9), (tx, yb + PH)]
    if xa == xb:                                      # straight up / down
        x = xa + (PW - 60 if pa in ('kdrv', 'rxq', 'hdrv', 'hrx') and xa != PX[1] else 100)
        return [(x, ya), (x, yb + PH)] if ya > yb else [(x, ya + PH), (x, yb)]
    # row B -> row A elsewhere: up into the gap, across, up
    up = ya > yb
    sx = xa + (60 if xb < xa else PW - 40)
    tx = xb + (PW - 60 if xb < xa else 70)
    return [(sx, ya if up else ya + PH), (sx, GAB), (tx, GAB), (tx, yb + PH if up else yb)]


def arrow_svg(a, b, label, col, at=None):
    pts = route(a, b)
    d = 'M' + ' L'.join(f'{x:.1f},{y:.1f}' for x, y in pts)
    segs = list(zip(pts, pts[1:]))
    (x1, y1), (x2, y2) = max(segs, key=lambda s: abs(s[1][0] - s[0][0]) + abs(s[1][1] - s[0][1]))
    f = 0.5
    if len(pts) == 2 and min(y1, y2) < GBC < max(y1, y2):   # row C -> row B: label in the gap between the bands
        f = (GBC - 4 - y1) / (y2 - y1)
    if a == 'hw.r':                                   # keep clear of the channel -> IRQ label on the same gap
        f = 0.3
    elif b == 'irq.r':
        f = 0.25
    lx, ly = x1 + (x2 - x1) * f, y1 + (y2 - y1) * f + 4
    if at:
        lx, ly = at[0], at[1] + 4
    wd = tw(label, 11) + 10
    return (f'<path d="{d}" fill="none" stroke="{col}" stroke-width="2.4" stroke-linejoin="round" '
            f'marker-end="url(#m{col[1:]})" class="flow"/>'
            f'<circle cx="{pts[0][0]:.1f}" cy="{pts[0][1]:.1f}" r="4" fill="{col}"/>'
            f'<rect x="{lx - wd / 2:.1f}" y="{ly - 12:.1f}" width="{wd:.1f}" height="17" rx="8" fill="#fff" stroke="{col}" '
            f'stroke-width="1"/><text x="{lx:.1f}" y="{ly + 1:.1f}" font-size="11" fill="{col}" text-anchor="middle" '
            f'font-weight="bold">{esc(label)}</text>')


def tether_svg(wxy, txy):
    x1, y1 = wxy[0] + 8, wxy[1] + 13
    x2, y2 = txy[0] + TOKW / 2, txy[1] + TOKH
    return (f'<path d="M{x1:.1f},{y1:.1f} C{x1 - 30:.1f},{(y1 + y2) / 2:.1f} {x2:.1f},{(y1 + y2) / 2 + 40:.1f} {x2:.1f},{y2 + 2:.1f}" '
            f'fill="none" stroke="{PUR}" stroke-width="1.4" stroke-dasharray="3 3" opacity="0.75" marker-end="url(#m{PUR[1:]})"/>')


def build_beats():
    raw = run_steps()
    out = []
    for i, bt in enumerate(raw):
        st = bt['st']
        locs = work_locs(st)
        tok = {}
        for tid in ('hub', 'kbd'):
            pl, s = st['tok'][tid]
            tok[tid] = [pl, s]
        works = {w: locs.get(w) for w in WORKS}
        out.append(dict(step=bt['step'], title=bt['title'], b=bt['b'], st=st, tok=tok, works=works, procs=proc_view(st)))
    # a hidden token waits where it was last seen, else where it will first appear (fades in place)
    for key, ids in (('tok', ('hub', 'kbd')), ('works', tuple(WORKS))):
        for tid in ids:
            seq = [(b[key][tid][0] if key == 'tok' else b[key][tid]) for b in out]
            for i, v in enumerate(seq):
                if v is None:
                    alt = next((x for x in reversed(seq[:i]) if x is not None), None)
                    if alt is None:
                        alt = next((x for x in seq[i:] if x is not None), None)
                    if key == 'tok':
                        out[i][key][tid] = [None, out[i][key][tid][1], alt]
                    else:
                        out[i][key][tid] = (None, alt)
    js = []
    for b in out:
        bb = b['b']
        tok = {}
        tether_targets = {}
        for tid in ('hub', 'kbd'):
            v = b['tok'][tid]
            pl = v[0]
            if pl is None:
                x, y = token_xy(tid, v[2]) if v[2] else (0, 0)
                tok[tid] = [x, y, 0, v[1], '']
            else:
                x, y = token_xy(tid, pl)
                tok[tid] = [x, y, 1, v[1], pl]
                tether_targets[tid] = (x, y)
        wk = {}
        tethers = []
        for w, loc in b['works'].items():
            if loc[0] is None:
                x, y = work_xy(loc[1]) if loc[1] else (0, 0)
                wk[w] = [x, y, 0]
            else:
                x, y = work_xy(loc)
                wk[w] = [x, y, 1]
                u = WORKS[w][2]
                if u in tether_targets:
                    tethers.append(tether_svg((x, y), tether_targets[u]))
        arrows = ''.join(tethers) + ''.join(arrow_svg(*a) for a in bb['arrows'])
        js.append(dict(s=b['step'], title=b['title'], cap=bb['cap'], sub=bb['sub'], stack=bb['stack'], code=bb['code'],
                       f=b['st']['f'], note=b['st']['note'], tok=tok, wk=wk,
                       pr={p: list(v) for p, v in b['procs'].items()}, hl=bb['hl'], arrows=arrows))
    return js


# ------------------------------------------------------------------ static drawing
NSTACK, NCODE = 6, 8



def draw_legend(y):
    """what each kind of mark on the board is: thread / work item / the two lists / URB token"""
    r(40, y, 1420, 116, '#fff', '#d0d7de', 8, 1)
    t(56, y + 20, '图例：只有椭圆是线程；棕色小条是工单（不是线程，也不是队列）；绿框和棕框是两条不同的链表', 13, INK, weight='bold')
    yy = y + 34
    # 1 thread
    o.append(f'<ellipse cx="110" cy="{yy + 30}" rx="58" ry="24" fill="#fbf3e2" stroke="{BRN}" stroke-width="1.4" stroke-dasharray="5 4"/>')
    t(110, yy + 27, 'kworker', 11, '#3d2a05', 'middle', 'bold')
    t(110, yy + 41, '"dwc2_hub_wq"', 10, '#3d2a05', 'middle', mono=True)
    for i, ln in enumerate(['内核线程 = struct proc', 'init_workqueue() 里 kthread_create 建，', '名字取队列名；一生只跑 kworker(wq)']):
        t(178, yy + 12 + i * 17, ln, 11.3, INK, weight='bold' if i == 0 else 'normal')
    # 2 work item
    x = 395
    r(x, yy + 6, 172, 27, BRN_BG, BRN, 4, 1.3)
    t(x + 8, yy + 18, 'dwc2_hub_retry_work', 10.5, '#3d2a05', weight='bold', mono=True)
    t(x + 8, yy + 29, 'dwc2_hub_retry_worker()', 9.5, MUTED, mono=True)
    for i, ln in enumerate(['工单 = work_struct：func + next 指针', 'dwc2_hub_retry_work 是延时工单', '（delayed_work），.work 是里面的普通工单；', '小字 = 工单要调的函数']):
        t(x + 182, yy + 12 + i * 17, ln, 11.3, INK, weight='bold' if i == 0 else 'normal')
    # 3 two lists
    x = 925
    r(x, yy + 2, 16, 16, GREEN_BG, GREEN, 3, 1.3)
    t(x + 24, yy + 15, '定时链表 delayed_head：全局只有一条，挂还没到期的 delayed_work，', 11.3, INK)
    t(x + 24, yy + 32, '  按 expires 排序；消费者 = 时钟中断（每 10 ms，不是线程），到期 → queue_work(target)', 11.3, MUTED)
    r(x, yy + 42, 16, 16, '#fff', BRN, 3, 1.3)
    t(x + 24, yy + 55, '工作队列 struct workqueue：每个队列一条，挂已到期、等执行的 work_struct，', 11.3, INK)
    t(x + 24, yy + 72, '  先进先出；消费者 = 这个队列的 kworker 线程（work->func(work)）', 11.3, MUTED)
    # URB token + dashed line, under the thread/work samples
    o.append(f'<path d="M180,{yy + 72} H250" stroke="{PUR}" stroke-width="1.4" stroke-dasharray="3 3" marker-end="url(#m{PUR[1:]})"/>')
    t(258, yy + 76, '紫色虚线：这张工单执行时要处理的 URB（令牌，H / K 圆角条）。URB 本身不进任何链表', 11.3, PUR)


def draw_static(beats):
    b0 = beats[0]
    t(W / 2, 34, 'USB 键盘热插拔（3B+，DWC2）：把 URB 当令牌，看它在驱动、HCD、通道和四条工作队列之间怎么流转', 20, INK, 'middle', 'bold')
    t(W / 2, 58, '令牌 = URB（同一时刻只有一个持有者）；工单 = work_struct（进队列的是工单，不是 URB）；搬运工 = kworker 内核线程。'
      '在浏览器里直接打开本 SVG，用下面的按钮逐拍演示', 12.5, MUTED, 'middle')
    # rules
    r(40, 74, 1420, 96, '#fff', '#d0d7de', 8, 1)
    rules = [
        ('令牌规则', INK, True),
        ('① IDLE = 类驱动持有：只有这时能 usb_fill_*、改缓冲区、usb_submit_urb；SUBMITTED = HCD 持有：驱动不许碰，直到 HCD 交还。', INK, False),
        ('② HCD 交还令牌的唯一出口是 usb_hcd_giveback_urb：先改 IDLE（completing = 1），再在当前线程里调用 urb->complete；NAK 不算完成，不交还。', INK, False),
        ('③ URB 从不进队列：中断排的是 HCD 记录里嵌着的 work（hub_interrupt_rx.work、interrupt_rx[i].work），kworker 用 container_of 找回记录，再取 req->urb（紫色虚线）。', PUR, False),
        ('④ 出局：usb_kill_urb 置 killed，SUBMITTED 的交给 HCD 的 kill_urb 收回通道和工单，然后 KILLED → usb_free_urb。', INK, False),
    ]
    for i, (s, c, bold) in enumerate(rules):
        t(56, 94 + i * 17.5, s, 12.2 if not bold else 13, c, weight='bold' if bold else 'normal')

    # controls
    draw_legend(180)
    cy = 308
    btns = [('b_restart', '⟲ 重来'), ('b_prev', '◀ 上一拍'), ('b_next', '下一拍 ▶'), ('b_auto', '▶▶ 自动')]
    x = 40
    for bid, s in btns:
        wd = tw(s, 13) + 26
        o.append(f'<g id="{bid}" class="btn" style="cursor:pointer"><rect x="{x}" y="{cy}" width="{wd:.0f}" height="30" rx="15" '
                 f'fill="#f6f8fa" stroke="#8c959f" stroke-width="1.2"/><text x="{x + wd / 2:.1f}" y="{cy + 20}" font-size="13" '
                 f'text-anchor="middle" fill="{INK}" id="{bid}_t">{esc(s)}</text></g>')
        x += wd + 10
    x += 12
    for si, (title, _) in enumerate(STEPS):
        o.append(f'<g id="chip{si}" class="btn" style="cursor:pointer"><rect id="chip{si}_r" x="{x}" y="{cy}" width="34" height="30" rx="6" '
                 f'fill="#fff" stroke="{BRN}" stroke-width="1.2"/><text id="chip{si}_t" x="{x + 17}" y="{cy + 20}" font-size="14" '
                 f'text-anchor="middle" font-weight="bold" fill="{BRN}">{si}</text></g>')
        x += 40
    t(x + 10, cy + 20, '', 13, MUTED, id='beatno')
    t(40, cy + 54, '', 15.5, BRN, weight='bold', id='steptitle')

    # bands
    r(220, TOP, 1250, 140, '#f3f8ff', '#b6d4fb', 10, 1)
    t(232, TOP + 17, '类驱动持有 · URB_IDLE', 12.5, BLUE, weight='bold')
    r(220, TOP + 146, 1250, 140, '#fff6f5', '#f5c2bf', 10, 1)
    t(232, TOP + 163, 'HCD 持有 · URB_SUBMITTED', 12.5, RED, weight='bold')
    r(220, CY - 26 + 4, 1250, CH + 24, '#fffbef', '#e9d38f', 10, 1)
    t(232, CY - 6, '工作队列：队列 = struct workqueue · 工单 = work_struct · 搬运工 = kworker（struct proc）', 12.5, YEL, weight='bold')

    # producers
    for k, (y, title, lines) in PROD.items():
        h = 100 if k != 'tick' else 92
        col = {'hw': GRAY, 'irq': RED, 'tick': GREEN}[k]
        bg = {'hw': GRAY_BG, 'irq': RED_BG, 'tick': GREEN_BG}[k]
        r(GX, y, GW, h, bg, col, 8, 1.4, id='hl_' + k, extra=f' data-s="{col}"')
        t(GX + 12, y + 22, title, 13.5, col, weight='bold')
        for i, s in enumerate(lines):
            t(GX + 12, y + 44 + i * 18, s, 11.5, INK, mono=s.endswith(')'))
    t(GX, CY + 140, '产生事件的一方：', 11.5, MUTED)
    t(GX, CY + 158, '硬件、顶半部、时钟', 11.5, MUTED)
    t(GX, CY + 176, '只会“排工单”，', 11.5, MUTED)
    t(GX, CY + 194, '真正搬令牌的', 11.5, MUTED)
    t(GX, CY + 212, '是 kworker', 11.5, MUTED)

    # places
    for k, (x, y, title, sub) in PLACES.items():
        col = BLUE if y == AY else RED
        if k == 'dead':
            col = GRAY
        r(x, y, PW, PH, '#fff', col, 8, 1.4, dash=(k == 'cb'), id='hl_' + k, extra=f' data-s="{col}"')
        t(x + 12, y + 20, title, 13, col, weight='bold')
        if sub:
            t(x + 12, y + 38, sub, 11, MUTED)
        else:
            t(x + 12, y + 38, b0['note'].get(k, ''), 11, PUR, id='note_' + k)

    # workqueue columns
    for q, (x, w) in COLS.items():
        if q == 'dl':
            r(x, CY + 6, w, 82, GREEN_BG, GREEN, 30, 1.3)
            t(x + w / 2, CY + 36, '时钟中断（不是线程）', 12.5, GREEN, 'middle', 'bold')
            t(x + w / 2, CY + 56, '每 10 ms 扫 delayed_head，', 11, INK, 'middle')
            t(x + w / 2, CY + 72, '到期 → queue_work(target, …)', 11, INK, 'middle', mono=True)
            r(x, SLOT0 - 36, w, 140, '#fff', GREEN, 6, 1.4)
            t(x + 10, SLOT0 - 18, '定时链表 delayed_head', 12, GREEN, weight='bold', mono=True)
            t(x + 10, SLOT0 - 2, '挂延时工单，不是线程', 10, MUTED)
            continue
        if q == 'sys':
            for i in range(4):
                ex = x + 38 + i * 75
                o.append(f'<ellipse id="pr_sys{i}" cx="{ex}" cy="{CY + 43}" rx="34" ry="34" fill="#fbf3e2" stroke="{BRN}" '
                         f'stroke-width="1.4" stroke-dasharray="5 4"/>')
                t(ex, CY + 40, f'#{i}', 12, '#3d2a05', 'middle', 'bold')
                t(ex, CY + 57, 'SLEEP', 9.5, '#3d2a05', 'middle', mono=True, id=f'pr_sys{i}_s')
        else:
            pid = {'hubwq': 'hub', 'per': 'per', 'kbdwq': 'kbd'}[q]
            o.append(f'<ellipse id="pr_{pid}" cx="{x + w / 2}" cy="{CY + 43}" rx="{w / 2 - 6}" ry="34" fill="#fbf3e2" stroke="{BRN}" '
                     f'stroke-width="1.4" stroke-dasharray="5 4"/>')
            t(x + w / 2, CY + 28, f'kworker “{QNAME[q]}”', 11.5, '#3d2a05', 'middle', 'bold')
            t(x + w / 2, CY + 46, 'SLEEPING', 11, '#3d2a05', 'middle', 'bold', mono=True, id=f'pr_{pid}_s')
            t(x + w / 2, CY + 61, '', 9.8, '#3d2a05', 'middle', mono=True, id=f'pr_{pid}_f')
        r(x, SLOT0 - 36, w, 140, '#fff', BRN, 6, 1.4)
        nthreads = '4 个线程' if q == 'sys' else '1 个线程'
        t(x + 10, SLOT0 - 18, QNAME[q], 12, BRN, weight='bold', mono=True)
        t(x + w - 8, SLOT0 - 18, nthreads, 10.5, MUTED, 'end')
        t(x + 10, SLOT0 - 2, 'struct workqueue · head →', 10, MUTED, mono=True)

    # dynamic arrow layer below tokens
    o.append('<g id="arrows"></g>')

    # work tokens
    for w, (label, func, _) in WORKS.items():
        q = WORK_HOME_Q[w]
        ww = COLS[q][1] - 24 if q != 'per' else COLS['per'][1] - 24
        ww = min(ww, 206)
        o.append(f'<g id="{w}" class="tk">')
        o.append(f'<rect x="0" y="0" width="{ww}" height="27" rx="4" fill="{BRN_BG}" stroke="{BRN}" stroke-width="1.3"/>')
        o.append(f'<text x="8" y="12" font-size="10.5" fill="#3d2a05" font-family="{MONO}" font-weight="bold">{esc(label)}</text>')
        o.append(f'<text x="8" y="23" font-size="9.5" fill="{MUTED}" font-family="{MONO}">{esc(func)}()</text>')
        o.append('</g>')
    # URB tokens
    for tid, name in (('hub', 'dwc2_hub_urb'), ('kbd', 'kbd->irq_urb')):
        o.append(f'<g id="tok_{tid}" class="tk">')
        o.append(f'<rect id="tok_{tid}_bg" x="0" y="0" width="{TOKW}" height="{TOKH}" rx="18" fill="{RED_BG}" stroke="{RED}" '
                 f'stroke-width="2.2"/>')
        o.append(f'<circle cx="17" cy="18" r="9" fill="{PUR if tid == "kbd" else BLUE}"/>')
        o.append(f'<text x="17" y="22" font-size="10" fill="#fff" text-anchor="middle" font-weight="bold">{"K" if tid == "kbd" else "H"}</text>')
        o.append(f'<text x="32" y="15" font-size="10.5" fill="{INK}" font-family="{MONO}" font-weight="bold">{esc(name)}</text>')
        o.append(f'<text id="tok_{tid}_st" x="32" y="29" font-size="10.5" fill="{RED}" font-family="{MONO}" font-weight="bold">SUBMITTED</text>')
        o.append('</g>')

    # info panel
    iy = CY + CH + 14
    r(40, iy, 1420, 66, '#fff', '#d0d7de', 8, 1)
    t(54, iy + 24, '', 14.5, INK, weight='bold', id='cap')
    t(54, iy + 48, '', 12.3, MUTED, id='sub')
    by = iy + 78
    r(40, by, 470, 40 + NCODE * 17, GRAY_BG, '#d0d7de', 8, 1)
    t(54, by + 22, '当前上下文 / 调用栈（VS Code 断点里看到的）', 12.5, INK, weight='bold')
    for i in range(NSTACK):
        t(54, by + 44 + i * 18, '', 11.2, INK, mono=True, id=f'stk{i}')
    r(522, by, 560, 40 + NCODE * 17, '#fff', '#d0d7de', 8, 1)
    t(536, by + 22, '代码', 12.5, INK, weight='bold')
    for i in range(NCODE):
        t(536, by + 44 + i * 17, '', 11, PUR, mono=True, id=f'code{i}')
    r(1094, by, 366, 40 + NCODE * 17, '#fff', '#d0d7de', 8, 1)
    t(1108, by + 22, '令牌和设备状态', 12.5, INK, weight='bold')
    for i in range(5):
        t(1108, by + 46 + i * 22, '', 11.8, INK, id=f'fld{i}')
    return by + 40 + NCODE * 17



CL_H = 15



def draw_links(y):
    """dwc2_hub_wq's work items: different outer structs, the same work_struct inside; next vs wq"""
    t(40, y + 22, 'dwc2_hub_wq 里的工单：外层结构各不相同，队列只认里面的 work_struct；next 横着串队伍，wq 向上指回队列', 16, INK,
      weight='bold')
    t(40, y + 42, '快照 = 步骤 1 第 5 拍：kworker 正在执行 hub_interrupt_rx.work（已出队），dwc2_hub_event_work 刚排进来，'
      'dwc2_hub_retry_work 空闲。字段值都是这一刻的真实值', 12, MUTED)
    FH = 21

    def fields(x, y0, w, rows, col):
        """rows: (name, value, kind) kind: '' | 'next' | 'wq' | 'tgt'; returns {name: (dot_x, dot_y)}"""
        pos = {}
        for i, (nm, val, kind) in enumerate(rows):
            yy = y0 + i * FH
            fill = {'next': '#eef6ff', 'wq': '#fff1e5', 'tgt': '#e9f7ec'}.get(kind, '#fffaf0')
            stroke = {'next': BLUE, 'wq': ORA, 'tgt': GREEN}.get(kind, '#c9a463')
            r(x, yy, w, FH - 3, fill, stroke, 3, 1.1 if kind else 1)
            t(x + 7, yy + 13, nm, 11, {'next': BLUE, 'wq': ORA, 'tgt': GREEN}.get(kind, '#5a3d06'), mono=True,
              weight='bold' if kind else 'normal')
            t(x + w - 22, yy + 13, val, 10.5, MUTED, 'end', mono=True)
            if kind in ('wq', 'tgt') or (kind == 'next' and val == ''):
                o.append(f'<circle cx="{x + w - 11}" cy="{yy + 9}" r="3.8" fill="{stroke}"/>')
            pos[nm] = (x + w - 11, yy + 9)
        return pos

    top = y + 64
    # the queue
    qx, qy, qw = 40, top + 40, 230
    r(qx, qy, qw, 30 + 4 * FH + 8, BRN_BG, BRN, 5, 1.6)
    t(qx + 10, qy + 20, 'struct workqueue dwc2_hub_wq', 11.5, BRN, weight='bold', mono=True)
    q = fields(qx + 8, qy + 30, qw - 16, [('lock', 'spinlock', ''), ('name', '"dwc2_hub_wq"', ''), ('head', '', 'next'),
                                          ('tail', '', 'next')], BRN)
    t(qx, top + 6, '队列 = 锁 + head/tail 两个指针，', 11.5, INK)
    t(qx, top + 24, '中间的工单靠各自的 next 串起来', 11.5, INK)

    WROWS = lambda func, nxt, nnote, pend, run: [('func', func, ''), ('next', nxt, 'next'), ('pending', pend, ''),
                                                  ('running', run, ''), ('rerun', '0', ''), ('wq', '&dwc2_hub_wq', 'wq')]
    # A: hub_interrupt_rx (running, dequeued)
    ax, ay, aw = 300, top, 350
    r(ax, ay, aw, 252, RED_BG, RED, 8, 1.4)
    t(ax + 10, ay + 18, 'struct dwc2_hub_request hub_interrupt_rx', 11.5, RED, weight='bold', mono=True)
    fields(ax + 10, ay + 28, aw - 20, [('urb', 'dwc2_hub_urb', '')], RED)
    r(ax + 10, ay + 52, aw - 20, 30 + 6 * FH + 4, BRN_BG, BRN, 4, 1.3)
    t(ax + 18, ay + 70, '.work（struct work_struct）', 11, '#3d2a05', weight='bold', mono=True)
    a = fields(ax + 18, ay + 80, aw - 36, WROWS('dwc2_hub_urb_work', '0', '', '0', '1'), BRN)
    fields(ax + 10, ay + 52 + 30 + 6 * FH + 10, aw - 20, [('active', '0', '')], RED)
    t(ax, ay - 8, '① 正在被 kworker 执行：已出队，next 清 0；wq 不变', 11.5, RED, weight='bold')
    # B: dwc2_hub_event_work (queued)
    bx, by, bw = 690, top + 52, 300
    r(bx, by, bw, 30 + 6 * FH + 4, BRN_BG, BRN, 5, 1.6)
    t(bx + 10, by + 18, 'dwc2_hub_event_work', 11.5, '#3d2a05', weight='bold', mono=True)
    t(bx + bw - 8, by + 18, '光秃秃的 work_struct', 10, MUTED, 'end')
    b = fields(bx + 8, by + 28, bw - 16, WROWS('dwc2_hub_event_worker', '0', '', '1', '0'), BRN)
    t(bx, by - 8, '② 排在队里：head = tail = 它；队尾，所以 next = 0', 11.5, BRN, weight='bold')
    # C: dwc2_hub_retry_work (idle)
    cx, cy, cw = 1030, top, 430
    r(cx, cy, cw, 252, GREEN_BG, GREEN, 8, 1.4, dash=True)
    t(cx + 10, cy + 18, 'struct delayed_work dwc2_hub_retry_work', 11.5, GREEN, weight='bold', mono=True)
    r(cx + 10, cy + 28, cw - 20, 30 + 6 * FH + 4, BRN_BG, BRN, 4, 1.3)
    t(cx + 18, cy + 46, '.work（struct work_struct）', 11, '#3d2a05', weight='bold', mono=True)
    c = fields(cx + 18, cy + 56, cw - 36, WROWS('dwc2_hub_retry_worker', '0', '', '0', '0'), BRN)
    c2 = fields(cx + 10, cy + 28 + 30 + 6 * FH + 10, cw - 20,
                [('next', '0（定时链表用，不是队列的 next）', ''), ('target', '&dwc2_hub_wq', 'tgt'), ('expires', '上次到期的 tick', '')],
                GREEN)
    t(cx, cy - 8, '③ 空闲：不在队列，也不在定时链表；两个 next 都是 0', 11.5, GREEN, weight='bold')

    def poly(pts, col, dash=False, label=None, lab_at=None):
        d = ' stroke-dasharray="5 4"' if dash else ''
        path = 'M' + ' L'.join(f'{px:.1f},{py:.1f}' for px, py in pts)
        o.append(f'<path d="{path}" fill="none" stroke="{col}" stroke-width="1.8" stroke-linejoin="round"{d} '
                 f'marker-end="url(#m{col[1:]})"/>')
        o.append(f'<circle cx="{pts[0][0]:.1f}" cy="{pts[0][1]:.1f}" r="3.8" fill="{col}"/>')
        if label:
            lx, ly = lab_at
            wd = tw(label, 10.5) + 10
            o.append(f'<rect x="{lx - wd / 2:.1f}" y="{ly - 11:.1f}" width="{wd:.1f}" height="16" rx="7" fill="#fff" '
                     f'stroke="{col}" stroke-width="1"/>')
            t(lx, ly + 1, label, 10.5, col, 'middle', 'bold')

    # head / tail -> B
    hx, hy = q['head']
    poly([(hx, hy), (hx + 14, hy), (hx + 14, top + 260), (664, top + 260), (664, by + 14), (bx, by + 14)], BLUE)
    tx_, ty_ = q['tail']
    poly([(tx_, ty_), (tx_ + 6, ty_), (tx_ + 6, top + 268), (674, top + 268), (674, by + 40), (bx, by + 40)], BLUE)
    # wq / target back-pointers -> queue box bottom
    qb = qy + 30 + 4 * FH + 8
    bus = top + 282
    for i, (pos, col, lab) in enumerate([(a['wq'], ORA, None), (b['wq'], ORA, None), (c['wq'], ORA, None), (c2['target'], GREEN, None)]):
        px, py = pos
        ex = qx + 60 + i * 40
        yb = bus + i * 7
        poly([(px, py), (px + 14 if i != 3 else px + 14, py), (px + 14, yb), (ex, yb), (ex, qb + 2)], col, dash=(col == ORA))
    t(qx + 60, bus + 46, 'wq（橙）：工单 → 它被投进的队列。queue_work 时写入 work->wq = wq；cancel_work_sync / flush_work 靠它找到 wq->lock 和要扫的链表。'
      '出队后也不清，所以执行中也找得到', 11.5, ORA)
    t(qx + 60, bus + 64, 'target（绿）：delayed_work 到期后要投进的队列，mod_delayed_work 时写入；时钟中断到期时调 queue_work(target, &dwork->work)', 11.5, GREEN)
    t(qx + 60, bus + 82, 'next（蓝）：同一队列里“我后面那张”。queue_work 挂队尾：tail->next = work；kworker 取队头：head = work->next，然后 work->next = 0。'
      '若此刻再排进一张 X：event_work.next = &X，tail = &X', 11.5, BLUE)
    t(qx + 60, bus + 100, '三张工单的外层各不相同（HCD 记录 / 光秃秃 / 延时工单），队列只串里面的 work_struct；执行时 func 自己用 container_of 找回外层', 11.5, INK)
    return bus + 116

def draw_layers(y):
    """where a URB lives: request -> core -> HCD record -> channel -> packets -> endpoint; why URBs exist"""
    t(40, y + 22, 'URB 在哪一层：它是主机内存里的一张“请求单”，从不上线；上线的是通道按它发出的包', 16, INK, weight='bold')
    t(40, y + 42, '以键盘令牌 K 的一次轮询为例，从上往下是“提交”，从下往上是“完成”。左边虚线：ch0 控制传输不走 URB，直接写通道并原地等', 12, MUTED)
    X0, X1 = 70, 1000
    BH, GAP = 60, 28
    top = y + 62
    L = [
        ('类驱动 usbkbd', 'URB 的主人', BLUE, BLUE_BG,
         ['struct urb K：dev = 地址 4 · EP1 IN · buf = kbd->report（8 B）', 'complete = usbkbd_irq_complete · 只说“要什么”，不知道通道和包'],
         '1 个 URB'),
        ('USB 核心 usb.c', '管状态', PUR, PUR_BG,
         ['usb_submit_urb / usb_hcd_giveback_urb / usb_kill_urb', 'IDLE ⇄ SUBMITTED → KILLED · 调 dev->ops->submit_urb（换控制器只换 ops）'],
         ''),
        ('HCD dwc2.c', 'HCD 登记', RED, RED_BG,
         ['interrupt_rx[0] = { urb, pending, inflight, split 进度, retry_work }',
          '排队 → 轮到就占通道 6 → 写 HCSPLT6 · HCTSIZ6 · HCDMA6 · HCCHAR6.CHENA'],
         '1 条登记'),
        ('DWC2 通道 6', '控制器硬件', ORA, ORA_BG,
         ['一次事务：SSPLIT 交给 Hub 的 TT → 隔几个微帧 CSPLIT 取结果',
          '结果写 HCINT6（XFERCOMPL / NAK），数据经 DMA 直接写进 kbd->report'],
         'N 次事务'),
        ('总线上的包', 'D+ / D−', INK, GRAY_BG, None, '每次 4–6 个包'),
        ('设备端', 'Hub TT → 键盘', GREEN, GREEN_BG,
         ['Hub 的 TT 把高速 split 转成全速/低速事务发给键盘（地址 4）',
          '键盘 EP1 IN：有按键就把 8 B report 放进 FIFO，没有就回 NAK'],
         ''),
    ]
    ys = []
    for i, (name, sub, col, bg, lines, mult) in enumerate(L):
        by = top + i * (BH + GAP)
        ys.append(by)
        r(X0, by, X1 - X0, BH, bg, col, 6, 1.5)
        r(X0, by, 150, BH, '#fff', col, 6, 1.5)
        t(X0 + 75, by + 26, name, 12.5, col, 'middle', 'bold')
        t(X0 + 75, by + 44, sub, 10.5, MUTED, 'middle')
        if lines:
            for k, ln in enumerate(lines):
                t(X0 + 164, by + 25 + k * 19, ln, 11.5, INK, mono=False)
        if mult:
            t(X1 - 10, by + 16, mult, 11, col, 'end', 'bold')
    # the packets band
    py = ys[4] + 12

    def pkt(x, lab, col, w=None):
        w = w or tw(lab, 10.5) + 12
        r(x, py, w, 18, '#fff', col, 3, 1.2)
        t(x + w / 2, py + 13, lab, 10.5, col, 'middle', mono=True)
        return x + w + 4
    x = X0 + 164
    t(x, py - 1, '', 1)
    x = pkt(x, 'SPLIT(SS)', INK)
    x = pkt(x, 'IN 4·EP1', INK)
    x = pkt(x, '← ACK', GREEN) + 18
    x = pkt(x, 'SPLIT(CS)', INK)
    x = pkt(x, 'IN 4·EP1', INK)
    x = pkt(x, '← DATA0 8 B', BLUE)
    x = pkt(x, 'ACK →', GREEN)
    t(x + 6, py + 13, '或  ← NAK（这次没数据）', 10.5, RED)
    t(X0 + 164, py + 38, '只有这一层在线上；上面三层都在主机内存或控制器寄存器里', 11, MUTED)

    # down (submit) and up (complete) arrows in the gaps
    downs = ['usb_submit_urb(K)', 'ops->submit_urb = dwc2_submit_urb', '写 HCCHAR6.CHENA', '通道按微帧发包', '经 Hub 到键盘']
    ups = ['complete(K) = usbkbd_irq_complete', 'usb_hcd_giveback_urb：SUBMITTED → IDLE', 'IRQ 9 → schedule_work → dwc2_interrupt_urb_work',
           'HCINT6 置位', 'DATA0 / NAK 回来']
    dx, ux = 300, 640
    for i in range(5):
        y1, y2 = ys[i] + BH, ys[i + 1]
        o.append(f'<path d="M{dx},{y1 + 2} V{y2 - 2}" stroke="{BLUE}" stroke-width="2" marker-end="url(#m{BLUE[1:]})"/>')
        t(dx + 8, (y1 + y2) / 2 + 4, '↓ ' + downs[i], 11, BLUE, weight='bold')
        o.append(f'<path d="M{ux},{y2 - 2} V{y1 + 2}" stroke="{PUR}" stroke-width="2" marker-end="url(#m{PUR[1:]})"/>')
        t(ux + 8, (y1 + y2) / 2 + 4, '↑ ' + ups[i], 11, PUR, weight='bold')
    # NAK note on the right of the channel band
    t(X1 - 10, ys[3] + 34, 'NAK → 10 ms 后再来一次', 10.5, ORA, 'end')
    t(X1 - 10, ys[3] + 50, '（URB 一直 SUBMITTED）', 10.5, ORA, 'end')
    # ch0 bypass: class/HCD code calls control() directly
    bx = 52
    ya, yb = ys[0] + BH / 2, ys[3] + BH / 2
    o.append(f'<path d="M{X0},{ya} H{bx} V{yb} H{X0 - 2}" fill="none" stroke="{GRAY}" stroke-width="1.6" stroke-dasharray="5 4" '
             f'marker-end="url(#m{GRAY[1:]})"/>')
    mid = (ya + yb) / 2
    o.append(f'<text x="{bx - 6}" y="{mid}" font-size="11" fill="{GRAY}" text-anchor="middle" font-weight="bold" '
             f'transform="rotate(-90 {bx - 6} {mid})">ch0 控制传输：不走 URB，直写通道</text>')
    bottom = ys[5] + BH

    # why URBs
    rx, rw = 1020, 440
    r(rx, top, rw, bottom - top, '#fff', '#d0d7de', 8, 1)
    lines = [
        ('URB 是为了什么', INK, 13.5, 'bold'),
        ('① 统一接口：usbkbd 只认 struct urb；', BLUE, 11.5, 'bold'),
        ('   换控制器（dwc2 / xHCI / EHCI）只换 HCD，', INK, 11.5, 'normal'),
        ('   驱动一行不改', INK, 11.5, 'normal'),
        ('② 异步 + 所有权：IDLE / SUBMITTED / KILLED', BLUE, 11.5, 'bold'),
        ('   说清“此刻谁能碰缓冲区”，DMA 在写时', INK, 11.5, 'normal'),
        ('   驱动不会读到半截', INK, 11.5, 'normal'),
        ('③ 藏起调度细节：通道分配、split、NAK 重试、', BLUE, 11.5, 'bold'),
        ('   DATA0/1 翻转、DMA 都在 HCD；驱动只提交一次', INK, 11.5, 'normal'),
        ('④ 热插拔能干净撤销：usb_kill_urb 停通道、', BLUE, 11.5, 'bold'),
        ('   等回调返回、作废，再 usb_free_urb', INK, 11.5, 'normal'),
        ('', INK, 6, 'normal'),
        ('没有 URB 也能写驱动吗？能', ORA, 13, 'bold'),
        ('xv6 自己的 ch0 就是：control() → channel_xfer()', INK, 11.5, 'normal'),
        ('直接写通道 0、for(;;) 忙等 HCINT0。代价：', INK, 11.5, 'normal'),
        ('· 驱动绑死在 dwc2 的寄存器上', MUTED, 11.5, 'normal'),
        ('· 每个驱动自己做重试、等待、取消、抢通道', MUTED, 11.5, 'normal'),
        ('· 中断端点只能忙等（占着 CPU 几小时），', MUTED, 11.5, 'normal'),
        ('  要么自己再造“请求 + 回调”——那就是 URB', MUTED, 11.5, 'normal'),
        ('控制传输一定很快回来，所以 xv6 让它直接走；', INK, 11.5, 'normal'),
        ('中断端点不知道何时回来，才值得用 URB', INK, 11.5, 'normal'),
    ]
    yy = top + 26
    for s_, col, size, wt in lines:
        t(rx + 16, yy, s_, size, col, weight=wt)
        yy += 21 if size > 7 else 8
    return max(bottom, yy) + 14



def draw_nourb(y):
    """the keyboard's URB path next to mt7601u, which talks to dwc2's ops directly"""
    t(40, y + 22, '对照：USB Wi-Fi（mt7601u）一个 URB 都不用——直接调 dwc2 的 ops，发送原地等，接收布防后自己来查收', 16, INK,
      weight='bold')
    t(40, y + 42, '同一层的格子横着比。灰色虚线格 = 这一层被跳过。通道号是 dwc2.c 里写死的：ch6 给 HID，ch5 / ch3 给同步 bulk，ch4 给异步接收',
      12, MUTED)
    LX, LW = 40, 150
    CX = [200, 620, 1040]
    CW = 400
    heads = [('键盘：kbd->irq_urb', '中断端点 · 走 URB', BLUE), ('mt7601u 发送 / 固件', 'bulk OUT · 同步', ORA),
             ('mt7601u 接收', 'bulk IN · 布防 + 查收', GREEN)]
    top = y + 58
    for (h1, h2, col), x in zip(heads, CX):
        r(x, top, CW, 40, '#fff', col, 6, 1.8)
        t(x + CW / 2, top + 17, h1, 13, col, 'middle', 'bold')
        t(x + CW / 2, top + 33, h2, 10.5, MUTED, 'middle')
    rows = [
        ('驱动怎么发起', BLUE, BLUE_BG,
         [['usb_submit_urb(kbd->irq_urb)', '立刻返回，不等结果'],
          ['ops->bulk(udev, bulk_out_ep, buf, len)', '下载固件、发 802.11 帧：原地等它传完'],
          ['ops->bulk_rx_arm(udev, bulk_in_ep, buf, len)', '布防后立刻返回']]),
        ('USB 核心 usb.c', PUR, PUR_BG,
         [['IDLE → SUBMITTED，调 ops->submit_urb', 'giveback / kill 也在这里'], None, None]),
        ('HCD 登记', RED, RED_BG,
         [['interrupt_rx[0]', 'urb · pending · inflight · retry_work'],
          ['没有登记', 'dwc2_usb_bulk 直接 channel_xfer'],
          ['async_rx[slot]（4 个槽）', 'buffer · length · state = RX_QUEUED']]),
        ('通道', ORA, ORA_BG,
         [['ch6（HID 轮流用）· SSPLIT / CSPLIT', 'NAK → 10 ms 后由 retry_work 再来'],
          ['ch5 OUT（同步 IN 用 ch3）', '忙等 HCINT，失败再试一次'],
          ['ch4 · bulk IN', '完成 → HCINT4 → IRQ 9']]),
        ('结果怎么回来', PUR, PUR_BG,
         [['IRQ 9 → system_wq → giveback', '→ complete(urb) = usbkbd_irq_complete'],
          ['函数返回值', '= 传了多少字节，下一行直接用'],
          ['IRQ 9 → mt7601u_rx_irq → napi_schedule', '→ mt7601u_wq：napi_poll → bulk_rx_complete() 查收']]),
        ('下一次', GRAY, GRAY_BG,
         [['rx_work 末尾 usb_submit_urb', '同一个 URB 再交给 HCD'],
          ['下一帧再调 ops->bulk', '一次只有一帧在路上'],
          ['service 里再 bulk_rx_arm', '最多 4 个槽同时布防']]),
    ]
    RH, RG = 50, 20
    yy = top + 40 + RG
    ys = []
    for name, col, bg, cells in rows:
        ys.append(yy)
        r(LX, yy, LW, RH, '#fff', col, 6, 1.4)
        t(LX + LW / 2, yy + 30, name, 12.5, col, 'middle', 'bold')
        for cell, x in zip(cells, CX):
            if cell is None:
                r(x, yy, CW, RH, '#fafbfc', '#afb8c1', 6, 1.2, dash=True)
                t(x + CW / 2, yy + 22, '跳过：没有 struct urb', 12, GRAY, 'middle', 'bold')
                t(x + CW / 2, yy + 39, '没有 IDLE / SUBMITTED 状态机，没有回调', 10.5, GRAY, 'middle')
                continue
            r(x, yy, CW, RH, bg, col, 6, 1.3)
            t(x + 12, yy + 21, cell[0], 11.8, INK, weight='bold', mono=True)
            t(x + 12, yy + 39, cell[1], 11, MUTED)
        yy += RH + RG
    # down arrows in each column between rows
    for x, col in zip(CX, (BLUE, ORA, GREEN)):
        ax = x + CW - 24
        for i in range(len(ys) - 1):
            if x != CX[0] and i < 2:              # mt7601u skips usb.c: only the grey bypass crosses it
                continue
            y1, y2 = ys[i] + RH, ys[i + 1]
            o.append(f'<path d="M{ax},{y1 + 2} V{y2 - 2}" stroke="{col}" stroke-width="2" marker-end="url(#m{col[1:]})"/>')
    # skipped-layer bypass for the two mt7601u columns
    for x in CX[1:]:
        ax = x + 24
        o.append(f'<path d="M{ax},{ys[0] + RH} V{ys[2] - 2}" stroke="{GRAY}" stroke-width="1.6" stroke-dasharray="5 4" '
                 f'marker-end="url(#m{GRAY[1:]})"/>')
    yy += 4
    notes = [
        ('URB 版本：请求单、状态机、回调都在 usb.c；驱动只认 struct urb，换控制器只换 HCD 的 ops->submit_urb / kill_urb。', BLUE),
        ('mt7601u：直接调 dwc2 的 ops->bulk / bulk_rx_arm / bulk_rx_complete；等待、重试、查收是驱动和 dwc2 私下的约定，'
         '换一个 HCD 就得重写这三个 ops。', ORA),
        ('Linux 的 mt7601u 同样的活全用 URB：一组接收 URB 排成环（一个完成时下一个已经在等）、每个待发帧一个发送 URB，完成都走 complete 回调。',
         GREEN),
        ('寄存器读写、MCU 命令两边都走 ops->control（ch0，同步），和枚举一样不用 URB。', MUTED),
    ]
    for s_, col in notes:
        t(40, yy + 14, s_, 12, col, weight='bold' if col != MUTED else 'normal')
        yy += 22
    return yy + 6



def draw_async(y):
    """async submit + completion callback vs synchronous wait; when the callback runs"""
    t(40, y + 22, '异步提交 + 回调 vs 同步等待：回调不是“状态一变就调”，而是每次 giveback 调一次；NAK 既不改状态，也不调回调', 16, INK,
      weight='bold')
    t(40, y + 42, '左：Hub 的中断传输（ch7，usb_submit_urb → … → urb->complete）。右：枚举 / GET_STATUS 用的 ch0 控制传输，'
      '原地等结果。键盘的 ch6 + usbkbd_irq_complete 和左边同一个套路', 12, MUTED)

    def arrow(x1, y1, x2, y2, col, label='', dash=False, lw=1.6, above=True, lab_col=None, size=11, anchor=None):
        d = ' stroke-dasharray="5 4"' if dash else ''
        o.append(f'<path d="M{x1:.1f},{y1:.1f} L{x2:.1f},{y2:.1f}" stroke="{col}" stroke-width="{lw}"{d} fill="none" '
                 f'marker-end="url(#m{col[1:]})"/>')
        if label:
            a = anchor or 'middle'
            lx = (x1 + x2) / 2 if a == 'middle' else (min(x1, x2) + 6)
            t(lx, y1 - 5 if above else y1 + 14, label, size, lab_col or col, a, mono=False)

    def selfnote(x, yy, text, col, w=None, fill='#fff'):
        w = w or tw(text, 10.8) + 14
        r(x, yy - 12, w, 18, fill, col, 4, 1)
        t(x + 7, yy + 1, text, 10.8, col)

    # ---------------- panel A: async ----------------
    ax, ay, aw = 40, y + 58, 900
    PH = 616
    r(ax, ay, aw, PH, '#fff', '#d0d7de', 8, 1)
    t(ax + 14, ay + 22, '异步：提交立刻返回，结果以后由别人“叫”回来', 13.5, PUR, weight='bold')
    L = [(ax + 105, 'URB 主人', 'dwc2 Hub 监视 / usbkbd', BLUE),
         (ax + 340, 'HCD dwc2 + 通道 7', '硬件做单次事务', RED),
         (ax + 545, 'IRQ 9 顶半部', 'dwc2_irq()', RED),
         (ax + 760, 'kworker', '“dwc2_hub_wq” 线程', BRN)]
    top = ay + 40
    for x, n1, n2, col in L:
        r(x - 82, top, 164, 38, '#fff', col, 6, 1.4)
        t(x, top + 16, n1, 12, col, 'middle', 'bold')
        t(x, top + 31, n2, 10.5, MUTED, 'middle')
        o.append(f'<path d="M{x},{top + 38} V{ay + PH - 12}" stroke="#afb8c1" stroke-width="1.2" stroke-dasharray="3 4"/>')
    x1, x2, x3, x4 = [l[0] for l in L]
    yy = top + 66
    # 1 submit
    arrow(x1, yy, x2, yy, BLUE, 'usb_submit_urb(urb)：IDLE → SUBMITTED', lw=2)
    yy += 26
    arrow(x2, yy, x1, yy, BLUE, '立刻返回 0：不等结果', dash=True)
    yy += 22
    selfnote(x1 - 90, yy, '主人接着干别的，没有线程在等', BLUE)
    # 2 NAK loop
    yy += 34
    lb = yy - 18
    selfnote(x2 - 72, yy, 'CHENA → IN → Hub 回 NAK', RED)
    yy += 28
    arrow(x2, yy, x3, yy, RED, 'HCINT7 = NAK')
    yy += 26
    arrow(x3, yy, x4, yy, RED, 'queue_work(hub_interrupt_rx.work)')
    yy += 26
    selfnote(x4 - 125, yy, 'urb_work：返回 -2，不 giveback', BRN)
    yy += 22
    selfnote(x4 - 125, yy, '状态仍 SUBMITTED · 回调不调用', BRN, fill='#fffaf0')
    yy += 22
    selfnote(x4 - 125, yy, 'mod_delayed_work(retry, 26)', GREEN)
    yy += 12
    o.append(f'<path d="M{ax + 12},{lb} h-4 V{yy} h4" fill="none" stroke="{GREEN}" stroke-width="1.6"/>')
    t(ax + 190, yy + 2, '↑ 这一段每 ~260 ms 重复 N 次：令牌一直是 SUBMITTED，主人完全不知道', 11, GREEN, weight='bold')
    # 3 DATA
    yy += 34
    selfnote(x2 - 72, yy, 'IN → DATA 08 → ACK', RED)
    yy += 28
    arrow(x2, yy, x3, yy, RED, 'HCINT7 = XFERCOMPL')
    yy += 26
    arrow(x3, yy, x4, yy, RED, 'queue_work(hub_interrupt_rx.work)')
    yy += 26
    selfnote(x4 - 125, yy, 'urb_work：返回 1 → usb_hcd_giveback_urb', BRN)
    yy += 22
    selfnote(x4 - 125, yy, 'SUBMITTED → IDLE，completing = 1', BLUE, fill=BLUE_BG)
    yy += 32
    arrow(x4, yy, x1, yy, PUR, 'urb->complete(urb) = dwc2_hub_urb_complete(urb)   ← 回调：在 kworker 里调主人的函数', lw=2.6,
          lab_col=PUR, size=11.5)
    yy += 24
    selfnote(x1 - 90, yy, '查 status · actual_length · 数据，决定下一步', PUR, fill=PUR_BG)
    yy += 30
    arrow(x1, yy, x2, yy, BLUE, '全 0 → 再 usb_submit_urb：IDLE → SUBMITTED，回到第 2 段', dash=True)
    yy += 26
    arrow(x1, yy, x4, yy, BRN if False else ORA, '≠ 0（08）→ queue_work(event_work)，H 留在 IDLE', dash=True)
    yy += 24
    selfnote(x4 - 125, yy, '回调返回 → completing = 0', BRN)

    # ---------------- panel B: sync ----------------
    bx, bw = 960, 500
    r(bx, ay, bw, PH, '#fff', '#d0d7de', 8, 1)
    t(bx + 14, ay + 22, '同步：调用者原地等，结果是函数返回值', 13.5, ORA, weight='bold')
    M = [(bx + 120, '调用者', 'event_worker（kworker 里）', BRN), (bx + 375, 'HCD + 通道 0', 'channel_xfer()', RED)]
    for x, n1, n2, col in M:
        r(x - 90, top, 180, 38, '#fff', col, 6, 1.4)
        t(x, top + 16, n1, 12, col, 'middle', 'bold')
        t(x, top + 31, n2, 10.5, MUTED, 'middle')
        o.append(f'<path d="M{x},{top + 38} V{ay + PH - 12}" stroke="#afb8c1" stroke-width="1.2" stroke-dasharray="3 4"/>')
    m1, m2 = M[0][0], M[1][0]
    yy = top + 66
    arrow(m1, yy, m2, yy, ORA, 'control(4, …, GET_STATUS, 口 3)', lw=2)
    # blocked bar on caller
    r(m1 - 7, yy + 6, 14, 186, ORA_BG, ORA, 2, 1.3)
    for k in range(9):
        o.append(f'<path d="M{m1 - 7},{yy + 14 + k * 20} l14,-8" stroke="{ORA}" stroke-width="1"/>')
    yy += 30
    selfnote(m2 - 70, yy, 'SETUP · DATA0 8 字节', RED)
    yy += 26
    selfnote(m2 - 70, yy, 'IN → Hub 回 4 字节状态', RED)
    yy += 26
    selfnote(m2 - 70, yy, 'OUT 零长度 · 状态阶段', RED)
    yy += 30
    selfnote(m2 - 110, yy, 'for(;;) rd(HCINT(0)) 忙等', RED, fill=RED_BG)
    t(m2 - 110, yy + 22, 'channel_xfer() · dwc2.c:434', 10, MUTED)
    t(m1 + 14, yy - 52, '原地等', 11.5, ORA, weight='bold')
    t(m1 + 14, yy - 36, '（这段时间', 10.5, ORA)
    t(m1 + 14, yy - 22, '线程什么都', 10.5, ORA)
    t(m1 + 14, yy - 8, '不能做）', 10.5, ORA)
    yy += 34
    arrow(m2, yy, m1, yy, ORA, '返回 4 = 字节数，状态已写进缓冲区', dash=True)
    yy += 30
    selfnote(m1 - 100, yy, '下一行代码直接用结果：if(状态 & 连接变化) …', BRN, fill='#fffaf0')
    yy += 46
    for i, ln in enumerate(['适合：一定很快回来（几百 µs），', '而且下一步必须用到这一步的结果，', '比如枚举：GET_DESCRIPTOR → SET_ADDRESS',
                            '→ SET_CONFIGURATION，按顺序写最简单。', '', '中断端点不行：键盘可能 3 小时没人按，',
                            '同步就得一个线程陪着等 3 小时。']):
        t(bx + 18, yy + i * 18, ln, 11.5, INK if i < 4 else MUTED)

    # ---------------- state strip ----------------
    sy = ay + PH + 30
    t(40, sy, '同一个 URB 的状态只在这三个函数里变：submit、giveback、kill；回调只在 giveback 里被调一次', 13, INK, weight='bold')
    sy += 16
    boxes = [('IDLE', BLUE, BLUE_BG, '主人持有'), ('SUBMITTED', RED, RED_BG, 'HCD 持有'),
             ('IDLE · completing', BLUE, BLUE_BG, 'complete() 正在跑'), ('IDLE', BLUE, BLUE_BG, '回调返回后')]
    bxs = [40, 390, 830, 1250]
    bw2 = 170
    for (lab, c, bg, sub), x in zip(boxes, bxs):
        r(x, sy, bw2 if lab != 'IDLE · completing' else 200, 44, bg, c, 18, 2)
        t(x + (bw2 if lab != 'IDLE · completing' else 200) / 2, sy + 19, lab, 13, c, 'middle', 'bold', mono=True)
        t(x + (bw2 if lab != 'IDLE · completing' else 200) / 2, sy + 35, sub, 10.5, MUTED, 'middle')
    mid = sy + 22
    arrow(40 + bw2, mid, 390, mid, BLUE, 'usb_submit_urb', lw=2)
    arrow(390 + bw2, mid, 830, mid, BLUE, 'usb_hcd_giveback_urb（DATA / 出错）', lw=2)
    arrow(1030, mid, 1250, mid, PUR, 'complete(urb) 返回', lw=2)
    # NAK self loop on SUBMITTED
    cx = 390 + bw2 / 2
    o.append(f'<path d="M{cx - 30},{sy + 44} C{cx - 40},{sy + 86} {cx + 40},{sy + 86} {cx + 30},{sy + 46}" fill="none" '
             f'stroke="{GREEN}" stroke-width="1.6" marker-end="url(#m{GREEN[1:]})"/>')
    t(cx + 48, sy + 74, 'NAK：不 giveback，状态不变，不调回调（重试工单 260 ms 后再问）', 11, GREEN)
    # resubmit back
    o.append(f'<path d="M{1250 + bw2 / 2},{sy} V{sy - 0} " fill="none"/>')
    o.append(f'<path d="M{1250 + bw2 / 2},{sy + 44} V{sy + 104} H{390 + bw2 - 20} V{sy + 46}" fill="none" stroke="{BLUE}" '
             f'stroke-width="1.5" stroke-dasharray="5 4" marker-end="url(#m{BLUE[1:]})"/>')
    t(1250 + bw2 / 2 - 8, sy + 98, '回调里又 usb_submit_urb（Hub 全 0 / 键盘每次）→ 再进 HCD', 11, BLUE, 'end')
    t(1250 + bw2 / 2, sy + 120, '不提交 → 留在 IDLE（Hub 有变化：等 event_work 处理完、start_hub_monitor 再提交）', 11, MUTED, 'end')
    t(40, sy + 142, 'usb_kill_urb（拔出）：IDLE → KILLED；SUBMITTED 时先让 HCD 停通道，若 completing = 1 就等回调返回，再 KILLED。'
      '所以回调检查的不是“状态变了没有”，而是这一次传输的结果：status、actual_length、缓冲区里的数据', 11.5, INK)
    return sy + 156



def draw_chains(y):
    t(40, y + 22, '每一步的调用链（kworker 那一行 = kthread_entry → kworker(&队列)，在 workqueue.c:35 通过 work->func(work) 调进来）', 16, INK,
      weight='bold')
    t(40, y + 42, '播放时当前步骤的框加粗，当前这一拍涉及的行变紫加粗；不开 JavaScript 时七条链都能直接读。行号对应本分支的源码', 12, MUTED)
    y += 56
    cols = [[0, 1, 2, 3], [4, 5, 6]]
    xs = [40, 755]
    bottoms = []
    for ci, steps in enumerate(cols):
        yy = y
        for si in steps:
            lines = CHAINS[si]
            h = 34 + CL_H * len(lines) + 8
            r(xs[ci], yy, 705, h, '#fff', '#d0d7de', 8, 1.2, id=f'cb{si}', extra=' data-s="#d0d7de"')
            t(xs[ci] + 14, yy + 22, f'步骤 {si}：{STEPS[si][0]}', 13, BRN, weight='bold', id=f'cbt{si}')
            for li, (s, _) in enumerate(lines):
                t(xs[ci] + 14, yy + 44 + li * CL_H, s, 10.8, INK, mono=True, id=f'cl{si}_{li}')
            yy += h + 12
        bottoms.append(yy)
    return max(bottoms)

def draw_table(y):
    t(40, y + 22, '七步一览：令牌怎么走、谁在搬（不开 JavaScript 也能看）', 16, INK, weight='bold')
    y += 36
    cw = [50, 140, 760, 470]
    head = ('步', '事件', '令牌的路线（H = dwc2_hub_urb，K = kbd->irq_urb）', '搬运者（上下文）')
    rows = [head] + TABLE
    for i, row in enumerate(rows):
        x = 40
        for j, cell in enumerate(row):
            fill = '#eaeef2' if i == 0 else ('#fff' if i % 2 else GRAY_BG)
            r(x, y + i * 28, cw[j], 28, fill, '#d0d7de', 0, 1)
            t(x + 10, y + i * 28 + 19, cell, 12 if i else 12.5, INK, weight='bold' if i == 0 or j == 0 else 'normal')
            x += cw[j]
    y += 28 * len(rows) + 22
    t(40, y, '一次按键，键盘令牌走的圈：usbkbd（IDLE）→ usb_submit_urb → interrupt_rx[0] → 通道 6 →（NAK：退回 interrupt_rx[0]，'
      'system_wq → 定时链表 → dwc2_periodic_wq 再上线）→ DATA → IRQ 9 → system_wq', 12.3, INK)
    t(40, y + 20, '  → giveback（IDLE）→ usbkbd_irq_complete → usbkbd_wq 的 rx_work → 再 usb_submit_urb。'
      '队列里流转的始终是工单，令牌只在“持有者”之间换手。', 12.3, INK)
    return y + 40


JS = r'''
(function(){
var D=window.URBTOK, CH=window.URBCH, k=0, timer=null;
function $(i){return document.getElementById(i);}
var SC={SUBMITTED:['#ffebe9','#cf222e'],IDLE:['#ddf4ff','#0969da'],KILLED:['#f6f8fa','#6e7781']};
var PC={SLEEPING:['#fbf3e2','5 4','normal'],RUNNABLE:['#ffe08a','','normal'],RUNNING:['#e3bd78','','bold']};
var HLS=['hw','irq','tick','kdrv','cb','hdrv','dead','rxq','ch6','hrx','ch7'];
function mv(id,x,y,v){var e=$(id); e.style.transform='translate('+x+'px,'+y+'px)'; e.style.opacity=v?1:0;}
function txt(id,s){var e=$(id); if(e) e.textContent=s||'';}
function show(n){
  k=Math.max(0,Math.min(D.length-1,n)); var b=D[k];
  for(var t in b.tok){var v=b.tok[t]; mv('tok_'+t,v[0],v[1],v[2]); var c=SC[v[3]]||SC.IDLE;
    txt('tok_'+t+'_st',v[4]==='cb'?'IDLE·completing':v[3]);
    $('tok_'+t+'_bg').setAttribute('fill',c[0]); $('tok_'+t+'_bg').setAttribute('stroke',c[1]); $('tok_'+t+'_st').setAttribute('fill',c[1]);}
  for(var w in b.wk){var v=b.wk[w]; mv(w,v[0],v[1],v[2]);}
  for(var p in b.pr){var v=b.pr[p], e=$('pr_'+p), c=PC[v[0]]; if(!e) continue;
    e.setAttribute('fill',c[0]); if(c[1]) e.setAttribute('stroke-dasharray',c[1]); else e.removeAttribute('stroke-dasharray');
    e.setAttribute('stroke-width',v[0]==='RUNNING'?2.6:1.4);
    if(p.indexOf('sys')===0) txt('pr_'+p+'_s',v[0]==='RUNNING'?'RUN':(v[0]==='RUNNABLE'?'RUNNABLE':'SLEEP'));
    else { txt('pr_'+p+'_s',v[0]); txt('pr_'+p+'_f',v[0]==='RUNNING'?v[1]:(v[0]==='SLEEPING'?v[1]:'')); }}
  for(var n in b.note) txt('note_'+n,b.note[n]);
  HLS.forEach(function(h){var e=$('hl_'+h); if(!e) return; var on=b.hl.indexOf(h)>=0;
    e.setAttribute('stroke',on?'#ff8c00':e.getAttribute('data-s')); e.setAttribute('stroke-width',on?3.4:1.4);});
  var g=$('arrows'); while(g.firstChild) g.removeChild(g.firstChild);
  var doc=new DOMParser().parseFromString('<svg xmlns="http://www.w3.org/2000/svg">'+b.arrows+'</svg>','image/svg+xml');
  var ch=doc.documentElement.childNodes; for(var i=0;i<ch.length;i++) g.appendChild(document.importNode(ch[i],true));
  txt('cap',b.cap); txt('sub',b.sub); txt('steptitle','步骤 '+b.s+'：'+b.title);
  for(var i=0;i<%NS%;i++) txt('stk'+i,b.stack[i]); for(var i=0;i<%NC%;i++) txt('code'+i,b.code[i]);
  for(var i=0;i<5;i++) txt('fld'+i,b.f[i]);
  var nb=0,first=0; for(var i=0;i<D.length;i++){ if(D[i].s===b.s){ first=i; break; } }
  for(var s=0;s<CH.length;s++){ var on=s===b.s, r=$('cb'+s);
    r.setAttribute('stroke',on?'#8a5a12':'#d0d7de'); r.setAttribute('stroke-width',on?2.6:1.2); r.setAttribute('fill',on?'#fffaf0':'#fff');
    for(var l=0;l<CH[s].length;l++){ var e=$('cl'+s+'_'+l), act=on&&CH[s][l].indexOf(k-first)>=0;
      e.setAttribute('fill',act?'#8250df':(on?'#24292f':'#57606a')); e.setAttribute('font-weight',act?'bold':'normal'); } }
  nb=0; for(var i=0;i<D.length;i++){ if(D[i].s===b.s){ if(!nb) first=i; nb++; } }
  txt('beatno','第 '+(k+1)+' / '+D.length+' 拍 · 本步 '+(k-first+1)+' / '+nb);
  for(var s=0;s<%NSTEP%;s++){ $('chip'+s+'_r').setAttribute('fill',s===b.s?'#8a5a12':'#fff'); $('chip'+s+'_t').setAttribute('fill',s===b.s?'#fff':'#8a5a12'); }
}
function stop(){ if(timer){clearInterval(timer); timer=null; txt('b_auto_t','▶▶ 自动');} }
$('b_restart').addEventListener('click',function(){stop();show(0);});
$('b_prev').addEventListener('click',function(){stop();show(k-1);});
$('b_next').addEventListener('click',function(){stop();show(k+1);});
$('b_auto').addEventListener('click',function(){ if(timer){stop();return;}
  timer=setInterval(function(){ if(k>=D.length-1){stop();return;} show(k+1); },2600); });
for(var s=0;s<%NSTEP%;s++)(function(s){ $('chip'+s).addEventListener('click',function(){stop();
  for(var i=0;i<D.length;i++) if(D[i].s===s){show(i);return;} }); })(s);
document.addEventListener('keydown',function(e){ if(e.key==='ArrowRight'){stop();show(k+1);} if(e.key==='ArrowLeft'){stop();show(k-1);} });
show(0);
})();
'''


SC = {'SUBMITTED': (RED_BG, RED), 'IDLE': (BLUE_BG, BLUE), 'KILLED': (GRAY_BG, GRAY)}
PC = {'SLEEPING': ('#fbf3e2', '5 4'), 'RUNNABLE': ('#ffe08a', None), 'RUNNING': ('#e3bd78', None)}


def bake(body, beats, k):
    """what the script's show(k) does, done in Python: the no-JS view (beat 0) and the debug renders"""
    b = beats[k]

    def settext(i, v):
        nonlocal body
        body = re.sub(rf'(<text id="{re.escape(i)}"[^>]*>)[^<]*(</text>)', lambda m: m.group(1) + esc(v or '') + m.group(2),
                      body, count=1)

    def setattr_(i, a, v):
        nonlocal body
        def f(m):
            tag = m.group(0)
            if v is None:
                return re.sub(rf' {a}="[^"]*"', '', tag)
            if f' {a}="' in tag:
                return re.sub(rf' {a}="[^"]*"', f' {a}="{v}"', tag)
            return tag.replace(f'id="{i}"', f'id="{i}" {a}="{v}"', 1)
        body = re.sub(rf'<[a-z]+ id="{re.escape(i)}"[^>]*>', f, body, count=1)

    for tid in ('hub', 'kbd'):
        x, y, v, st, pl = b['tok'][tid]
        body = body.replace(f'<g id="tok_{tid}" class="tk">',
                            f'<g id="tok_{tid}" class="tk" transform="translate({x},{y})" opacity="{1 if v else 0}">', 1)
        bg, fg = SC.get(st, SC['IDLE'])
        setattr_(f'tok_{tid}_bg', 'fill', bg)
        setattr_(f'tok_{tid}_bg', 'stroke', fg)
        setattr_(f'tok_{tid}_st', 'fill', fg)
        settext(f'tok_{tid}_st', 'IDLE·completing' if pl == 'cb' else st)
    for w, (x, y, v) in b['wk'].items():
        body = body.replace(f'<g id="{w}" class="tk">',
                            f'<g id="{w}" class="tk" transform="translate({x},{y})" opacity="{1 if v else 0}">', 1)
    for p, (state, func) in b['pr'].items():
        fill, dash = PC[state]
        setattr_(f'pr_{p}', 'fill', fill)
        setattr_(f'pr_{p}', 'stroke-dasharray', dash)
        setattr_(f'pr_{p}', 'stroke-width', 2.6 if state == 'RUNNING' else 1.4)
        if p.startswith('sys'):
            settext(f'pr_{p}_s', {'RUNNING': 'RUN', 'RUNNABLE': 'RUNNABLE'}.get(state, 'SLEEP'))
        else:
            settext(f'pr_{p}_s', state)
            settext(f'pr_{p}_f', func if state != 'RUNNABLE' else '')
    for n, v in b['note'].items():
        settext('note_' + n, v)
    for h in ('hw', 'irq', 'tick', 'kdrv', 'cb', 'hdrv', 'dead', 'rxq', 'ch6', 'hrx', 'ch7'):
        if h in b['hl']:
            setattr_('hl_' + h, 'stroke', HL)
            setattr_('hl_' + h, 'stroke-width', 3.4)
    settext('cap', b['cap'])
    settext('sub', b['sub'])
    settext('steptitle', f"步骤 {b['s']}：{b['title']}")
    for i in range(NSTACK):
        settext(f'stk{i}', b['stack'][i] if i < len(b['stack']) else '')
    for i in range(NCODE):
        settext(f'code{i}', b['code'][i] if i < len(b['code']) else '')
    for i in range(5):
        settext(f'fld{i}', b['f'][i])
    same = [i for i, x in enumerate(beats) if x['s'] == b['s']]
    first = same[0]
    for si, lines in enumerate(CHAINS):
        on = si == b['s']
        setattr_(f'cb{si}', 'stroke', BRN if on else '#d0d7de')
        setattr_(f'cb{si}', 'stroke-width', 2.6 if on else 1.2)
        setattr_(f'cb{si}', 'fill', '#fffaf0' if on else '#fff')
        for li, (_, tags) in enumerate(lines):
            act = on and (k - first) in tags
            setattr_(f'cl{si}_{li}', 'fill', PUR if act else (INK if on else MUTED))
            setattr_(f'cl{si}_{li}', 'font-weight', 'bold' if act else 'normal')
    settext('beatno', f'第 {k + 1} / {len(beats)} 拍 · 本步 {k - same[0] + 1} / {len(same)}')
    setattr_(f"chip{b['s']}_r", 'fill', BRN)
    setattr_(f"chip{b['s']}_t", 'fill', '#fff')
    body = re.sub(r'<g id="arrows">.*?</g>|<g id="arrows"></g>', lambda m: '<g id="arrows">' + b['arrows'] + '</g>', body, count=1)
    return body


def main():
    o.clear()
    beats = build_beats()
    bottom = draw_static(beats)
    H = int(draw_table(draw_chains(draw_async(draw_nourb(draw_layers(draw_links(bottom + 16) + 14) + 14) + 14) + 10)) + 10)
    cols = {INK, MUTED, GREEN, BLUE, YEL, RED, PUR, ORA, GRAY}
    defs = ''.join(f'<marker id="m{c[1:]}" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" '
                   f'orient="auto-start-reverse"><path d="M0,0 L10,5 L0,10 z" fill="{c}"/></marker>' for c in cols)
    style = ('<style>.tk{transition:transform .75s ease, opacity .45s ease;}.btn:hover rect{stroke:#ff8c00;}'
             '.flow{stroke-dasharray:7 5;animation:flow 1s linear infinite;}@keyframes flow{to{stroke-dashoffset:-24;}}</style>')
    body = bake('\n'.join(o), beats, 0)
    js = (JS.replace('%NS%', str(NSTACK)).replace('%NC%', str(NCODE)).replace('%NSTEP%', str(len(STEPS))))
    script = ('<script type="text/javascript"><![CDATA[\nwindow.URBCH=' + json.dumps([[sorted(t) for _, t in c] for c in CHAINS]) + ';\nwindow.URBTOK=' +
              json.dumps(beats, ensure_ascii=False, separators=(',', ':')).replace(']]>', ']]\\u003e') + ';\n' + js + ']]></script>')
    svg = (f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" viewBox="0 0 {W} {H}" font-family="{FONT}">\n'
           f'<defs>{defs}</defs>{style}\n<rect width="{W}" height="{H}" fill="#ffffff"/>\n' + body + '\n' + script + '\n</svg>\n')
    open(OUT, 'w', encoding='utf-8').write(svg)
    print(OUT, W, H, len(beats), 'beats')
    if os.environ.get('URBTOK_BAKE'):          # debug: one static SVG per beat, no script
        d = os.environ['URBTOK_BAKE']
        for k in range(len(beats)):
            one = (f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" viewBox="0 0 {W} {H}" '
                   f'font-family="{FONT}">\n<defs>{defs}</defs>\n<rect width="{W}" height="{H}" fill="#ffffff"/>\n'
                   + bake('\n'.join(o), beats, k) + '\n</svg>\n')
            open(os.path.join(d, f'beat{k:02d}.svg'), 'w', encoding='utf-8').write(one)


if __name__ == '__main__':
    main()
