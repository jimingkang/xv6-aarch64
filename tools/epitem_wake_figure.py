#!/usr/bin/env python3
"""Draw doc/readme/images/epitem-wake-steps.svg: how the epitem's callback
wakes the process asleep in epoll_wait, in four steps.

  1. epoll_wait sleeps: sleep(ep, &ep->lock) records chan = ep on the proc.
  2. ep_poll_callback: e->private -> it -> it->ep; the item goes on rdllist.
  3. wakeup(ep): walk proc_head, SLEEPING && chan == ep -> make_runnable.
  4. The scheduler runs the process; it returns from sleep and asks
     net_tcp_poll itself.

Each step: the code on the left, the structures it touches on the right.
Below: why no wake-up is lost, and Linux's ep->wq.

Run: python3 tools/epitem_wake_figure.py
"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from epoll_comm_figure import (  # noqa: E402
    Svg, width, wrap, W, BLUE, BLUEF, YEL, YELF, GRAY, GRAYF, PUR, PURF, RED,
    GREEN, LOCK)

OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'doc',
                   'readme', 'images', 'epitem-wake-steps.svg')
INK = '#24292f'
REDF = '#ffebe9'
GREENF = '#dafbe1'
CX, CW = 64, 520            # code column
DX = 616                    # diagram column starts here, ends at 1350
CS = 11.5                   # code size


def code(s, x, y, lines, step=18):
    for i, ln in enumerate(lines):
        t, cm = (ln, '') if isinstance(ln, str) else ln
        ind = len(t) - len(t.lstrip(' '))
        xx = x + ind * CS * 0.6
        body = t.lstrip(' ')
        if body:
            s.text(xx, y + i * step, body.replace(' ', '\u00a0'), size=CS,
                   fill=GRAY if body.startswith('//') else INK, mono=True)
        if cm:
            cx = max(xx + width(body, CS, True) + 14, x + 300)
            s.text(cx, y + i * step, '// ' + cm, size=11, fill=GRAY)
    return y + len(lines) * step


def head(s, y, n, title, ctx, c, h):
    s.rect(30, y, W - 60, h, '#fff', c, sw=2, rx=8)
    s.rect(30, y, W - 60, 40, BLUEF if c == BLUE else REDF, c, sw=2, rx=8)
    s.add(f'<circle cx="54" cy="{y + 20}" r="13" fill="{c}"/>')
    s.text(54, y + 25, str(n), size=13, fill='#fff', bold=True, anchor='middle')
    s.text(76, y + 26, title, size=15, bold=True, fill=c)
    s.text(W - 44, y + 26, ctx, size=12, fill=GRAY, anchor='end')
    s.line(DX - 16, y + 52, DX - 16, y + h - 12, '#d0d7de', sw=1)


def struct(s, x, y, w, title, rows, c, fill='#fff', hl=None):
    """rows: (text, colour or None).  Returns the y of each row."""
    h = 30 + 20 * len(rows) + 6
    s.rect(x, y, w, h, fill, c, sw=2, rx=6)
    s.text(x + 10, y + 20, title, size=12.5, bold=True, fill=c, mono=True)
    ys = []
    for i, (t, rc) in enumerate(rows):
        yy = y + 42 + i * 20
        if hl is not None and i == hl:
            s.rect(x + 4, yy - 14, w - 8, 19, YELF, YEL, rx=3)
        s.text(x + 12, yy, t, size=11.5, fill=rc or INK, mono=True,
               bold=rc not in (None, GRAY))
        ys.append(yy - 4)
    return ys, h


def chips(s, x, y, items, w, gap, h=40):
    for k, (t, c, f) in enumerate(items):
        xx = x + k * (w + gap)
        s.rect(xx, y, w, h, f, c, sw=1.5, rx=5)
        for j, l in enumerate(t.split('\n')):
            s.text(xx + w / 2, y + 17 + j * 16, l, size=11, anchor='middle',
                   bold=j == 0, fill=c if j == 0 else INK)
        if k:
            s.line(xx - gap, y + h / 2, xx - 2, y + h / 2, GRAY, 'agr', sw=1.4)


def step1(s, y):
    h = 330
    head(s, y, 1, '睡下：epoll_wait 把“我在等 ep”记在自己的 struct proc 上',
         '进程 1 的系统调用上下文 · epoll.c:587 · proc.c:1946', BLUE, h)
    code(s, CX, y + 72, [
        ('mutex_unlock(&ep->mtx);', '睡前放开，epoll_ctl 能进来'),
        'acquire(&ep->lock);',
        'for(;;){',
        ('  if(!ep->used || ep->gen != gen) → -1', 'epfd 被关'),
        ('  if(ep->nready) break;', '有就绪项就不睡'),
        ('  if(killed) → -1；if(超时) → 0', ''),
        '  sleep(ep, &ep->lock);',
        '}',
        '',
        '// sleep(chan = ep, lk = &ep->lock)：',
        ('acquire(&p->lock);  release(lk);', '先拿 p->lock 再放 ep->lock'),
        'p->chan  = ep;',
        'p->state = SLEEPING;',
        ('sched();', '切走，CPU 去跑别人'),
    ])
    ys, ph = struct(s, DX + 10, y + 60, 260, 'struct proc（进程 1）', [
        ('lock', GRAY), ('state = SLEEPING', RED), ('chan  = ep', PUR),
        ('context：sched 存的寄存器', GRAY), ('不在任何等待队列上', GRAY)], BLUE,
        BLUEF, hl=2)
    es, eh = struct(s, DX + 470, y + 60, 250, 'struct epoll ep', [
        (f'lock {LOCK}（ep->lock）', GRAY), ('nready  = 0', INK),
        ('rdllist：空', INK), ('pollwq', GRAY), ('mtx', GRAY)], PUR, PURF)
    s.line(DX + 270, ys[2], DX + 466, ys[2], PUR, 'ap', sw=2, dash='5 4')
    s.text(DX + 368, ys[2] - 26, 'chan 只是一个地址', size=11.5, fill=PUR,
           anchor='middle', bold=True)
    s.text(DX + 368, ys[2] - 10, 'wakeup 拿它来比对', size=11, fill=PUR,
           anchor='middle')
    chips(s, DX + 10, y + 226, [
        (f'持 ep->lock\n查 nready == 0', BLUE, BLUEF),
        ('acquire\n(&p->lock)', BLUE, BLUEF),
        ('release\n(&ep->lock)', BLUE, BLUEF),
        ('chan = ep\nSLEEPING', RED, REDF),
        ('sched()\n切走', GRAY, GRAYF)], 128, 20)
    s.text(DX + 10, y + 296, '放开 ep->lock 时已经拿着 p->lock：回调能入队时，wakeup 一定要等进程变成 SLEEPING 才看得到它。',
           size=11.5, fill=RED)
    return y + h


def step2(s, y):
    h = 340
    head(s, y, 2, '回调：从等待项 e 找到 it，再找到 ep，把 it 挂上就绪表',
         '网络 kworker · wake_up_poll 持 wq->lock · epoll.c:161、:134', RED, h)
    code(s, CX, y + 72, [
        '// wake_up_poll(&tcp_pollwq[i])：逐项 e->func(e)',
        'ep_poll_callback(e):',
        ('  it = e->private;', 'epoll_ctl 挂上时存的'),
        '  ep = it->ep;',
        '  acquire(&ep->lock);',
        '  ep_queue_locked(ep, it):',
        ('    if(!it->on_ready){', '已在表上就不重复挂'),
        '      list_add(&it->rdllink, ep->rdllist.prev);',
        '      it->on_ready = 1;',
        '      ep->nready++;',
        '    }',
        ('    wakeup(ep);', '→ 第 3 步'),
        ('    wake_up_poll(&ep->pollwq);', '有人 poll(epfd) 才有用'),
        '  release(&ep->lock);',
    ])
    # tcp_pollwq[i]
    s.rect(DX + 10, y + 70, 150, 64, REDF, RED, sw=2, rx=6)
    s.text(DX + 85, y + 94, 'tcp_pollwq[i]', size=12.5, bold=True, fill=RED,
           anchor='middle', mono=True)
    s.text(DX + 85, y + 114, f'{LOCK} wq->lock 持着', size=11, fill=GRAY,
           anchor='middle')
    # epitem
    ix, iy, iw = DX + 220, y + 56, 250
    s.rect(ix, iy, iw, 230, '#fff', RED, sw=2, rx=6)
    s.text(ix + 10, iy + 20, 'struct epitem it', size=12.5, bold=True, fill=RED,
           mono=True)
    s.rect(ix + 10, iy + 32, iw - 20, 70, REDF, RED, rx=4)
    s.text(ix + 18, iy + 50, 'wait（wait_queue_entry e）', size=11.5, bold=True)
    s.text(ix + 18, iy + 70, 'func    = ep_poll_callback', size=11, mono=True,
           fill=RED)
    s.text(ix + 18, iy + 90, 'private = it', size=11, mono=True)
    rows = [('ep', PUR), ('rdllink', INK), ('on_ready  0 → 1', GREEN),
            ('file、fd、events、data', GRAY)]
    for k, (t, c) in enumerate(rows):
        s.text(ix + 14, iy + 126 + k * 22, t, size=11.5, mono=True, fill=c,
               bold=c in (GREEN, PUR))
    s.line(DX + 160, y + 102, ix + 8, iy + 66, RED, 'ar', sw=2)
    s.text(DX + 14, y + 156, 'e->func(e)', size=11.5, fill=RED, bold=True, mono=True)
    s.text(DX + 14, y + 174, '→ ep_poll_callback', size=11, fill=RED, mono=True)
    s.text(DX + 14, y + 204, '队列上的这一项', size=11, fill=RED)
    s.text(DX + 14, y + 220, '就是 it 里的 wait', size=11, fill=RED)
    s.text(ix + iw - 10, iy + 90, '↺ 指回自己', size=10.5, fill=GRAY, anchor='end')
    # ep
    ex, ey, ew = DX + 540, y + 56, 195
    s.rect(ex, ey, ew, 142, PURF, PUR, sw=2, rx=6)
    s.text(ex + 10, ey + 20, 'struct epoll ep', size=12.5, bold=True, fill=PUR,
           mono=True)
    s.text(ex + 12, ey + 44, f'{LOCK} ep->lock（持着）', size=11, fill=GRAY)
    s.text(ex + 12, ey + 68, 'nready  0 → 1', size=11.5, mono=True, fill=GREEN,
           bold=True)
    s.text(ex + 12, ey + 94, 'rdllist：', size=11.5, mono=True)
    s.rect(ex + 12, ey + 104, 66, 26, '#fff', PUR, rx=4)
    s.text(ex + 45, ey + 122, 'head', size=11, anchor='middle', mono=True)
    s.rect(ex + 104, ey + 104, 80, 26, '#fff', RED, sw=2, rx=4)
    s.text(ex + 144, ey + 122, 'it', size=11.5, anchor='middle', mono=True,
           bold=True, fill=RED)
    s.line(ex + 78, ey + 117, ex + 102, ey + 117, PUR, 'ap', sw=1.6)
    # it->ep, and rdllink going onto rdllist
    s.line(ix + iw, iy + 122, ex - 2, ey + 64, PUR, 'ap', sw=1.8)
    s.text(ix + iw + 6, ey + 70, 'it->ep', size=11, fill=PUR, mono=True)
    s.path(f'M{ix + iw} {iy + 144} H{ix + iw + 30} V{ey + 166} H{ex + 144} '
           f'V{ey + 134}', RED, sw=1.8, dash='5 3')
    s.line(ex + 144, ey + 140, ex + 144, ey + 133, RED, 'ar', sw=1.8)
    s.text(ix + iw + 40, ey + 186, 'list_add：rdllink 挂到 rdllist 尾', size=11, fill=RED)
    s.text(DX + 10, y + 318, '回调里没有进程：它只认得 it 和 ep；叫醒谁，由第 3 步按 chan == ep 去找。',
           size=11.5, fill=RED, bold=True)
    return y + h


def step3(s, y):
    h = 320
    head(s, y, 3, 'wakeup(ep)：扫描整条进程链表，按 chan == ep 匹配',
         '仍在 kworker 里，持 ep->lock · proc.c:1977、make_runnable :666', RED, h)
    code(s, CX, y + 72, [
        'for(p = proc_head; p; p = p->next)',
        '  if(p != myproc()){',
        '    acquire(&p->lock);',
        '    if(p->state == SLEEPING && p->chan == ep)',
        '      make_runnable(p, 0):',
        '        p->state  = RUNNABLE;',
        ('        p->rq_seq = next_rq_seq();', '排进运行队列'),
        ('        resched_hint(p);', '提示调度器'),
        '    release(&p->lock);',
        '  }',
        '',
        '// 只改状态，不切换上下文；',
        '// 回调返回，kworker 放锁、接着收下一个包',
    ])
    s.text(DX + 10, y + 70, 'proc_head →', size=12, bold=True, mono=True)
    procs = [
        ('kworker', 'RUNNING', '（myproc）', '跳过：p == myproc()', GRAY, GRAYF),
        ('进程 1 epollweb', 'SLEEPING', 'chan = ep', '✓ 匹配', GREEN, GREENF),
        ('进程 2 poll(c2)', 'SLEEPING', 'chan = &pwq', '✗ 通道不同', GRAY, '#fff'),
        ('进程 3 sh', 'SLEEPING', 'chan = cons', '✗ 通道不同', GRAY, '#fff'),
        ('进程 4', 'RUNNABLE', '—', '✗ 不在睡', GRAY, '#fff'),
    ]
    pw, pg = 134, 13
    for k, (n, st, ch, v, c, f) in enumerate(procs):
        x = DX + 10 + k * (pw + pg)
        yy = y + 84
        s.rect(x, yy, pw, 104, f, c, sw=2.4 if c == GREEN else 1.5, rx=6)
        s.text(x + pw / 2, yy + 20, n, size=11.5, bold=True, anchor='middle')
        s.text(x + pw / 2, yy + 42, st, size=11, mono=True, anchor='middle',
               fill=RED if st == 'SLEEPING' else GRAY)
        s.text(x + pw / 2, yy + 62, ch, size=11, mono=True, anchor='middle',
               fill=PUR if ch == 'chan = ep' else GRAY, bold=ch == 'chan = ep')
        s.text(x + pw / 2, yy + 88, v, size=11, anchor='middle', fill=c, bold=True)
        if k:
            s.line(x - pg, yy + 52, x - 2, yy + 52, GRAY, 'agr', sw=1.3)
    s.text(DX + 10 + 4 * (pw + pg) + pw, y + 70, 'p->next …', size=11, fill=GRAY,
           anchor='end', mono=True)
    x1 = DX + 10 + (pw + pg)
    s.line(x1 + pw / 2, y + 190, x1 + pw / 2, y + 210, GREEN, 'ag', sw=2)
    s.rect(DX + 10, y + 212, 720, 52, GREENF, GREEN, sw=2, rx=6)
    s.text(DX + 22, y + 232, 'make_runnable(进程 1)：state = RUNNABLE；rq_seq = next_rq_seq()；resched_hint',
           size=12, bold=True, fill=GREEN)
    s.text(DX + 22, y + 252, '进程 1 还没有运行，只是能被调度了；这一步在 kworker 里完成，持着进程 1 的 p->lock',
           size=11.5)
    s.text(DX + 10, y + 284, '每个进程都要拿一次 p->lock 比对：开销与进程数成正比。', size=11.5,
           fill=GRAY)
    s.text(DX + 10, y + 302, '同一个 ep 上若有多个线程在 epoll_wait，全部匹配、全部叫醒（没有独占）。',
           size=11.5, fill=GRAY)
    return y + h


def step4(s, y):
    h = 340
    head(s, y, 4, '被调度：从 sleep 返回，再查条件，自己去问 net_tcp_poll',
         '调度器 → 进程 1 的系统调用上下文 · epoll.c:609 sleep 之后', BLUE, h)
    code(s, CX, y + 72, [
        ('scheduler() 选中进程 1 → swtch', '可能在另一个 CPU'),
        '// sleep 收尾',
        'p->chan = 0;  release(&p->lock);',
        ('acquire(&ep->lock);', 'sleep 返回时又持 ep->lock'),
        ('// 回到 for(;;)：used、gen 没变；nready > 0 → break', ''),
        'release(&ep->lock);  mutex_lock(&ep->mtx);',
        'it = rdllist 头;  ep_unqueue_locked(ep, it);',
        ('current = filepoll(it->file, it->events, 0);', ''),
        ('  // → net_tcp_poll：持 c->lock，rxlen > 0 → EPOLLIN', ''),
        'out[0] = {EPOLLIN, it->data};',
        ('if(!(it->events & EPOLLET)) ep_queue_locked(ep, it);', ''),
        ('copyout(out);  return 1;', '回用户态'),
    ])
    # state machine
    sy = y + 64
    st = [('SLEEPING', 'chan = ep', RED, REDF), ('RUNNABLE', '在运行队列', YEL, YELF),
          ('RUNNING', '在 CPU 上', GREEN, GREENF)]
    bw, gap = 150, 135
    for k, (t, sub, c, f) in enumerate(st):
        x = DX + 10 + k * (bw + gap)
        s.rect(x, sy, bw, 52, f, c, sw=2, rx=8)
        s.text(x + bw / 2, sy + 22, t, size=13, bold=True, fill=c, anchor='middle',
               mono=True)
        s.text(x + bw / 2, sy + 40, sub, size=11, fill=GRAY, anchor='middle')
    s.line(DX + 10 + bw, sy + 26, DX + 10 + bw + gap - 4, sy + 26, RED, 'ar', sw=2)
    s.text(DX + 10 + bw + gap / 2, sy + 18, 'wakeup(ep)', size=11, fill=RED,
           anchor='middle', mono=True, bold=True)
    s.text(DX + 10 + bw + gap / 2, sy + 44, 'kworker 做的', size=10.5, fill=GRAY,
           anchor='middle')
    x2 = DX + 10 + 2 * bw + gap
    s.line(x2, sy + 26, x2 + gap - 4, sy + 26, GRAY, 'agr', sw=2)
    s.text(x2 + gap / 2, sy + 18, 'swtch', size=11, fill=GRAY, anchor='middle',
           mono=True, bold=True)
    s.text(x2 + gap / 2, sy + 44, '调度器做的', size=10.5, fill=GRAY, anchor='middle')
    boxes = [
        ('为什么醒来要回 for(;;) 再查', BLUE, [
            '叫醒也可能来自 kill、超时（epoll_timer_tick 叫 wakeup(ep)）',
            '或 close(epfd)（gen 变了）；只信条件，不信“被叫醒”。']),
        ('为什么还要再问 .poll', BLUE, [
            '回调只说明“可能就绪”：xv6 的 wake_up_poll 不带事件掩码。',
            'filepoll(…, 0) 只问不挂；rxlen 已被别人读完就不报。']),
        ('数据在哪', PUR, [
            'epoll_wait 只交出事件，数据还在 tcp_connections[i] 的接收缓冲；',
            '用户随后 read(cfd) → net_tcp_read 才把它拷走。']),
    ]
    yy = sy + 70
    for t, c, ls in boxes:
        s.text(DX + 10, yy + 14, t, size=12, bold=True, fill=c)
        for k, l in enumerate(ls):
            s.text(DX + 22, yy + 32 + k * 17, l, size=11.5)
        yy += 70
    return y + h


def bottom(s, y):
    h = 236
    s.rect(30, y, 660, h, '#fff', RED, sw=2, rx=8)
    s.text(46, y + 26, '为什么不会丢通知：两种先后都安全', size=14, bold=True, fill=RED)
    cases = [
        ('回调先到', [('kworker：持 ep->lock，nready = 1，wakeup(ep)', YEL),
                   ('　→ 此时进程 1 还没睡，没人匹配，空跑', GRAY),
                   ('进程 1：拿到 ep->lock，看到 nready > 0', BLUE),
                   ('　→ 直接 break，不睡', GREEN)]),
        ('进程先睡', [('进程 1：持 ep->lock 查 nready == 0 → sleep', BLUE),
                   ('　→ 拿 p->lock、放 ep->lock、SLEEPING', BLUE),
                   ('kworker：这时才拿到 ep->lock，入队', YEL),
                   ('　→ wakeup(ep) 拿 p->lock，必看到 SLEEPING', GREEN)]),
    ]
    for k, (t, ls) in enumerate(cases):
        x = 46 + k * 322
        s.rect(x, y + 40, 306, 150, GRAYF, '#d0d7de', rx=6)
        s.text(x + 12, y + 62, t, size=12.5, bold=True)
        for j, (l, c) in enumerate(ls):
            s.text(x + 12, y + 86 + j * 24, l, size=11, fill=c if c != GRAY else GRAY,
                   bold=c == GREEN)
    s.text(46, y + 212, '关键：“查 nready”和“改成 SLEEPING”之间，ep->lock 和 p->lock 总有一把被进程 1 持着，',
           size=11.5, fill=RED)
    s.text(46, y + 228, '回调没有空隙插进来。', size=11.5, fill=RED)

    x0 = 710
    s.rect(x0, y, 660, h, '#fff', GREEN, sw=2, rx=8)
    s.text(x0 + 16, y + 26, '和 Linux 对比：Linux 有一条 ep->wq 等待队列', size=14, bold=True,
           fill=GREEN)
    rows = [
        ('进程等在哪', 'sleep(ep)：p->chan = ep', 'ep_poll：独占项挂到 ep->wq'),
        ('回调怎么叫', 'wakeup(ep)：扫整条进程链表', 'wake_up(&ep->wq)：只走这条队列'),
        ('叫醒几个', '同一 ep 上所有等待线程', '独占：一次一个'),
        ('入队前过滤', '不过滤，一律入 rdllist', '比 key 掩码，不关心就不入队'),
        ('醒来做什么', 'filepoll(…, 0) 再问', 'ep_send_events → vfs_poll 再问'),
    ]
    cx = [x0 + 16, x0 + 136, x0 + 396]
    s.text(cx[1], y + 54, 'xv6', size=12, bold=True, fill=BLUE)
    s.text(cx[2], y + 54, 'Linux 6.x（简化）', size=12, bold=True, fill=GREEN)
    for k, r in enumerate(rows):
        yy = y + 82 + k * 28
        s.line(x0 + 12, yy - 18, x0 + 648, yy - 18, '#eaeef2', sw=1)
        for j, t in enumerate(r):
            s.text(cx[j], yy, t, size=11.5, bold=j == 0)
    s.text(x0 + 16, y + 228, '两边都一样的：回调只挂就绪表、改进程状态；进程自己去问、自己去拿。',
           size=11.5, fill=GRAY)
    return y + h


def figure():
    s = Svg()
    s.text(W / 2, 32, 'epitem 的回调怎样叫醒 epoll_wait 的进程：四步', size=20,
           bold=True, anchor='middle')
    s.text(W / 2, 54, '回调不知道进程是谁，只知道 ep；进程睡时把 chan 设成 ep，'
           'wakeup(ep) 就按 chan 把它找出来', size=12.5, fill=GRAY, anchor='middle')
    y = 72
    for f in (step1, step2, step3, step4):
        y = f(s, y) + 16
    y = bottom(s, y)
    s.text(W / 2, y + 26, '源码：kernel/fs/epoll.c（ep_poll_callback :161，ep_queue_locked :134，'
           'epollwait :509）· kernel/core/proc.c（sleep :1946，wakeup :1977，make_runnable :666）'
           '；生成：tools/epitem_wake_figure.py', size=11, fill=GRAY, anchor='middle')
    return s.render(int(y + 44))


if __name__ == '__main__':
    with open(OUT, 'w') as f:
        f.write(figure())
    print(OUT)
