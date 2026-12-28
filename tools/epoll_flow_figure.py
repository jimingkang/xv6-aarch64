#!/usr/bin/env python3
"""Draw doc/readme/images/epoll-webserver-flow.svg: the epollweb server and
the Wi-Fi RX worker sharing one epoll instance while three clients connect,
send a request and hang up.  EPOLL_CTL_ADD hangs each watch on its file's
own wait queue; the RX worker wakes that queue and ep_poll_callback() moves
the watch onto the ready list.  Same layout as mutex-two-procs.svg: the source
on the left with every line tagged by who runs it in which step; one row per
step with the webserver W (CPU0) on the left, the RX worker K (brcmf0_wq,
CPU1) on the right, and in the middle a snapshot of ep->mtx, the red-black
tree, the ready list and the TCP connections after the step.

Run: python3 tools/epoll_flow_figure.py
"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from epoll_figures import Svg, IMG, RED, HASH, TREE, READY, KERN  # noqa: E402

WC, WF = '#2c6fb7', '#d6e6f7'     # webserver W
KC, KF = '#8e44ad', '#ecdff4'     # RX worker K
EPC, EPF = '#1e6f50', '#f3faf6'
PSTATE = {
    'run': ('#b9dbb8', '运行'),
    'mtx': (KERN, '持 ep->mtx'),
    'sleep': ('#c8c8c8', '睡眠'),
    'ready': ('#f2d16b', '就绪'),
    'idle': ('#e6e6e6', '空闲'),
    'rx': (KC, '收包'),
}
W_STATE = {'run': ('运行', '#1b5e20'), 'mtx': ('运行', '#1b5e20'), 'sleep': ('睡眠', '#555'),
           'ready': ('就绪', '#8a6d00')}

# (title, notes, events); event = (side, text, state changes)
W1, K2 = 1, 2
STEPS = [
    ('① W 注册监听：epoll_ctl(ADD, lfd)', [
        '红黑树归 ep->mtx 管，这是内核 mutex：',
        'epoll_ctl、epoll_wait、close 都先拿它。',
        'ADD 带着 poll_table 调一次 .poll：',
        'epitem 的 wait 项挂到 lfd 连接自己的',
        '等待队列上，一直挂到 DEL / close。',
        'ADD 还把它放进就绪链表，',
        '让下一次 epoll_wait 查一次它的现状。',
    ], [
        (W1, 'epoll_ctl(epfd, ADD, lfd) → sys_epoll_ctl', {}),
        (W1, '→ epollctl(ep, ADD, lfd, file)', {}),
        (W1, '  mutex_lock(&ep->mtx)', {'w': 'mtx'}),
        (W1, '  ep_find：树是空的 → kmalloc 一个 epitem', {}),
        (W1, '  ep_rb_insert：lfd 成为根', {}),
        (W1, '  ep_attach → filepoll(lfd, events, &pq.pt)', {}),
        (W1, '    socket_poll → net_tcp_poll：拿 c->lock', {}),
        (W1, '    poll_wait → add_wait_queue(&tcp_pollwq[0])', {}),
        (W1, '  ep->lock：ep_queue_locked → rdllist=[lfd]', {}),
        (W1, '  mutex_unlock(&ep->mtx)', {'w': 'run'}),
    ]),
    ('② W 第一次 epoll_wait：查一遍，没事就睡', [
        '睡之前先放 ep->mtx：睡着时',
        'epoll_ctl、close 还能进来改树。',
        '真正睡在 ep->lock（spinlock）上，',
        'chan = ep：通知方只要 wakeup(ep)。',
    ], [
        (W1, 'epoll_wait(epfd, events, 64, -1)', {}),
        (W1, '→ epollwait：mutex_lock(&ep->mtx)', {'w': 'mtx'}),
        (W1, '  budget = nready = 1；摘下 lfd', {}),
        (W1, '  filepoll(lfd, events, 0)：pt = 0，只问不挂', {}),
        (W1, '    → socket_poll → net_tcp_poll：aq_count=0 → 0', {}),
        (W1, '  current = 0：不上报，也不放回链表', {}),
        (W1, '  total = 0 → mutex_unlock(&ep->mtx)', {'w': 'run'}),
        (W1, '  acquire(&ep->lock)；nready == 0', {}),
        (W1, '  sleep(ep, &ep->lock)：到 sched() 睡着', {'w': 'sleep'}),
    ]),
    ('③ K 收包：C1 握手完成，通知 lfd', [
        '通知方只拿 spinlock：listener->lock',
        '→ 队列锁 → ep->lock，从不碰 ep->mtx，',
        '所以收包线程不会睡在 epoll 上。',
        '不扫描红黑树，也不查表：TCP 只认得',
        '自己的等待队列，不知道谁挂在上面；',
        '队列项的函数 ep_poll_callback 知道。',
    ], [
        (K2, 'DAT1 中断 → napi_schedule(brcmf0_wq)', {}),
        (K2, 'brcmf_napi_poll → net_rx_dev → tcp_rx', {'k': 'rx'}),
        (K2, '  C1 的 ACK：SYN_RCVD → ESTABLISHED', {}),
        (K2, '  acquire(&listener->lock)', {}),
        (K2, '  acceptq 放入 C1，aq_count = 1', {}),
        (K2, '  wakeup(listener)；tcp_wake_poll(listener)', {}),
        (K2, '  → wake_up_poll(&tcp_pollwq[0])：拿队列锁', {}),
        (K2, '    队列上是 lfd 的 wait 项 → ep_poll_callback', {}),
        (K2, '    acquire(&ep->lock)；ep_queue_locked', {}),
        (K2, '    rdllist=[lfd]，nready=1；wakeup(ep)', {'w': 'ready'}),
        (K2, '  release(&listener->lock)', {'k': 'idle'}),
    ]),
    ('④ W 醒来：再问 lfd 一次，返回 1 个事件', [
        '.poll 只回答“现在怎样”：epoll 不信',
        '通知本身，取下来再问一次文件。',
        '水平触发（没有 EPOLLET）：还就绪的',
        '放回链表，下次 epoll_wait 再问。',
    ], [
        (W1, '  sleep 返回、拿回 ep->lock；nready=1 → 跳出', {'w': 'run'}),
        (W1, '  release(&ep->lock)；mutex_lock(&ep->mtx)', {'w': 'mtx'}),
        (W1, '  摘下 lfd；filepoll(…, 0) → net_tcp_poll', {}),
        (W1, '    aq_count = 1 → EPOLLIN', {}),
        (W1, '  out[0] = {EPOLLIN, lfd}', {}),
        (W1, '  水平触发：lfd 放回 rdllist', {}),
        (W1, '  copyout 到 events[]；mutex_unlock', {'w': 'run'}),
        (W1, 'epoll_wait 返回 1', {}),
    ]),
    ('⑤ W accept C1，epoll_ctl(ADD, 5)', [
        'lfd 是非阻塞的：accept_all 一直',
        'accept 到返回 -1 为止。',
        '新连接的 epitem 插进红黑树；',
        'epoll_ctl 用 (file, fd) 在树里查重，',
        'O(log n)。它的 wait 项挂到 c1 自己的',
        '等待队列上：每条连接一个队列。',
    ], [
        (W1, 'fd == lfd → accept_all()', {}),
        (W1, '  socket_accept(lfd) → net_tcp_accept', {}),
        (W1, '    aq_count = 0；返回 fd 5（C1）', {}),
        (W1, '  epoll_ctl(epfd, ADD, 5) → mutex_lock', {'w': 'mtx'}),
        (W1, '    ep_rb_insert：树里有 lfd、c1', {}),
        (W1, '    ep_attach：wait 项挂到 tcp_pollwq[1]', {}),
        (W1, '    ep_queue_locked → rdllist=[lfd, c1]', {}),
        (W1, '    mutex_unlock(&ep->mtx)', {'w': 'run'}),
        (W1, '  再 socket_accept → -1：没有了', {}),
    ]),
    ('⑥ W 第二次 epoll_wait：两项都白查，再睡', [
        '水平触发和 ADD 的代价：',
        '链表里的项不一定真的就绪，',
        '要逐个调 .poll 确认，空的就丢掉。',
    ], [
        (W1, 'epoll_wait → mutex_lock(&ep->mtx)', {'w': 'mtx'}),
        (W1, '  摘下 lfd：aq_count = 0 → 0，丢掉', {}),
        (W1, '  摘下 c1：net_tcp_poll，rxlen = 0 → 0', {}),
        (W1, '  total = 0 → mutex_unlock', {'w': 'run'}),
        (W1, '  sleep(ep, &ep->lock)', {'w': 'sleep'}),
    ]),
    ('⑦ K 收包：C1 的请求、C2 和 C3 的握手，一批处理', [
        'C2、C3 两次握手，lfd 只进链表一次：',
        'on_ready 标志去重（epoll.c:136）。',
        'wakeup(c1) 叫的是阻塞在 read 上的',
        '进程（这里没有）；tcp_wake_poll 叫',
        '的是队列上的 epoll 项。三次通知、',
        '一次唤醒。',
    ], [
        (K2, 'brcmf_napi_poll：一次取出三帧', {'k': 'rx'}),
        (K2, 'tcp_rx（C1 的数据 "GET / HTTP/1.1…"）', {}),
        (K2, '  rxlen > 0；wakeup(c1)；tcp_wake_poll(c1)', {}),
        (K2, '  → ep_poll_callback：rdllist=[c1]；wakeup(ep)', {'w': 'ready'}),
        (K2, 'tcp_rx（C2 的 ACK）：acceptq 放入 C2，aq = 1', {}),
        (K2, '  → ep_poll_callback：rdllist=[c1, lfd]', {}),
        (K2, 'tcp_rx（C3 的 ACK）：acceptq 放入 C3，aq = 2', {}),
        (K2, '  → ep_poll_callback：lfd 已在链表里，', {}),
        (K2, '    不重复加；wakeup(ep) 不起作用', {'k': 'idle'}),
    ]),
    ('⑧ W 一次拿到 2 个事件：答复 C1，accept C2、C3', [
        '一次 epoll_wait 返回多个事件；lfd 的',
        '一个事件 accept 出两个连接：',
        'accept_all 一直循环到返回 -1。',
        '插入 c2 时旋转一次，插入 c3 时只变色',
        '（假设 file 地址按 lfd、c1、c2、c3 递增）。',
    ], [
        (W1, 'sleep 返回 → mutex_lock → 摘下 c1、lfd', {'w': 'mtx'}),
        (W1, '  c1：rxlen>0 → EPOLLIN；lfd：aq=2 → EPOLLIN', {}),
        (W1, '  都放回 rdllist；copyout；mutex_unlock', {'w': 'run'}),
        (W1, 'epoll_wait 返回 2', {}),
        (W1, 'service(c1)：read → "GET / HTTP/1.1"', {}),
        (W1, '  write 响应；watch(EPOLLIN) 没变，不调 ctl', {}),
        (W1, 'accept_all：fd 6（C2）→ epoll_ctl(ADD, 6)', {'w': 'mtx'}),
        (W1, '  再 accept：fd 7（C3）→ epoll_ctl(ADD, 7)', {}),
        (W1, '  再 accept → -1；树里 4 个节点', {'w': 'run'}),
    ]),
    ('⑨ C1 断开、C3 发请求：一次处理两个事件', [
        'C1 的 FIN 和 C3 的请求在同一批到达，',
        'W 一次 epoll_wait 处理两件事。',
        'DEL 拿 ep->mtx：先从 c1 的等待队列',
        '摘下 wait 项，再改文件 hash、链表、树；',
        '删掉根 c1 后 c2 顶上来，c3 变黑。',
        '不调 DEL 直接 close 也行：fileclose →',
        'eventpoll_release 会替你删掉。',
    ], [
        (W1, 'epoll_wait：c1、lfd、c2、c3 都是 0 → 睡', {'w': 'sleep'}),
        (K2, 'brcmf_napi_poll：C1 的 FIN、C3 的请求', {'k': 'rx'}),
        (K2, '  tcp_rx（FIN）：CLOSE_WAIT；tcp_wake_poll(c1)', {}),
        (K2, '  tcp_rx（C3 数据）：rxlen>0；tcp_wake_poll(c3)', {}),
        (K2, '  rdllist=[c1, c3]；wakeup(ep)', {'k': 'idle', 'w': 'ready'}),
        (W1, '醒来：c1 → EPOLLIN（CLOSE_WAIT）；c3 → EPOLLIN', {'w': 'mtx'}),
        (W1, '  c3 放回链表（水平触发）；返回 2', {'w': 'run'}),
        (W1, 'service(c1)：read 返回 0 → drop(c1)', {}),
        (W1, '  epoll_ctl(DEL, 5)：摘 wait 项、rb_erase、kfree', {'w': 'mtx'}),
        (W1, '  close(5)', {'w': 'run'}),
        (W1, 'service(c3)：read "GET /" → write 响应', {}),
    ]),
]

# Snapshot after each step.  tree = (root, left, right, right-right).
T1 = (('lfd', 'b'), None, None, None)
T2 = (('lfd', 'b'), None, ('c1', 'r'), None)
T4 = (('c1', 'b'), ('lfd', 'b'), ('c2', 'b'), ('c3', 'r'))
T5 = (('c2', 'b'), ('lfd', 'b'), ('c3', 'b'), None)
SNAPS = [
    dict(cap='此刻：树里 1 项，链表里 1 项', w='run', chan=0, tree=T1, rd=['lfd'],
         conns=[('lfd', 'LISTEN', 'aq = 0')]),
    dict(cap='此刻：W 睡在 ep 上，ep->mtx 空闲', w='sleep', chan=1, tree=T1, rd=[],
         conns=[('lfd', 'LISTEN', 'aq = 0')]),
    dict(fire=('lfd',), cap='此刻：lfd 已在链表里，W 就绪', w='ready', chan=1, tree=T1, rd=['lfd'],
         conns=[('lfd', 'LISTEN', 'aq = 1'), ('C1', 'ESTAB', '在 acceptq')], wake=True),
    dict(cap='此刻：返回 1 个事件，lfd 又在链表里', w='run', chan=0, tree=T1, rd=['lfd'],
         conns=[('lfd', 'LISTEN', 'aq = 1'), ('C1', 'ESTAB', '在 acceptq')]),
    dict(cap='此刻：树里 2 项', w='run', chan=0, tree=T2, rd=['lfd', 'c1'],
         conns=[('lfd', 'LISTEN', 'aq = 0'), ('c1 fd5', 'ESTAB', 'rxlen = 0')]),
    dict(cap='此刻：链表空，W 又睡了', w='sleep', chan=1, tree=T2, rd=[],
         conns=[('lfd', 'LISTEN', 'aq = 0'), ('c1 fd5', 'ESTAB', 'rxlen = 0')]),
    dict(fire=('lfd', 'c1'), cap='此刻：链表里 c1、lfd，W 就绪', w='ready', chan=1, tree=T2, rd=['c1', 'lfd'],
         conns=[('lfd', 'LISTEN', 'aq = 2'), ('c1 fd5', 'ESTAB', 'rxlen > 0'),
                ('C2', 'ESTAB', '在 acceptq'), ('C3', 'ESTAB', '在 acceptq')], wake=True),
    dict(cap='此刻：树里 4 项，链表里 4 项', w='run', chan=0, tree=T4,
         rd=['c1', 'lfd', 'c2', 'c3'],
         conns=[('lfd', 'LISTEN', 'aq = 0'), ('c1 fd5', 'ESTAB', 'rxlen = 0'),
                ('c2 fd6', 'ESTAB', 'rxlen = 0'), ('c3 fd7', 'ESTAB', 'rxlen = 0')]),
    dict(fire=('c3',), cap='此刻：c1 已删除，树里 3 项', w='run', chan=0, tree=T5, rd=['c3'],
         conns=[('lfd', 'LISTEN', 'aq = 0'), ('c2 fd6', 'ESTAB', 'rxlen = 0'),
                ('c3 fd7', 'ESTAB', 'rxlen = 0')]),
]

A, B = 'A', 'B'
ALLP = [(1, A), (2, A), (4, A), (5, A), (6, A), (8, A), (9, A)]
RDQ = [(1, A), (3, B), (5, A), (7, B), (9, B)]
SOURCE = [
    ('user/epollweb.c', 'epollweb（用户态，单线程）', [
        (116, '  epoll_ctl(epfd, EPOLL_CTL_DEL, c->fd, 0);', [(9, A)]),
        (117, '  close(c->fd);', [(9, A)]),
        (128, '    int fd = socket_accept(lfd);', [(5, A), (8, A)]),
        (142, '    if(epoll_ctl(epfd, EPOLL_CTL_ADD, fd, &ev) < 0){', [(5, A), (8, A)]),
        (268, '      int n = read(c->fd, c->in + c->inlen, INBUF - c->inlen);', [(8, A), (9, A)]),
        (270, '        return 0;                       // peer closed', [(9, A)]),
        (280, '      n = write(c->fd, c->hdr + c->hoff, c->hlen - c->hoff);', [(8, A), (9, A)]),
        (302, '  return watch(c, c->hlen ? EPOLLOUT : EPOLLIN) < 0 ? 0 : 1;', [(8, A), (9, A)]),
        (331, '  if(epoll_ctl(epfd, EPOLL_CTL_ADD, lfd, &ev) < 0){', [(1, A)]),
        (339, '    int n = epoll_wait(epfd, events, MAXEVENTS, -1);', [(2, A), (6, A), (9, A)]),
        (349, '      if(fd == lfd){', [(4, A), (8, A)]),
        (350, '        accept_all();', [(5, A), (8, A)]),
        (356, '      int r = service(c, events[i].events);', [(8, A), (9, A)]),
    ]),
    ('kernel/fs/epoll.c', 'epollctl', [
        (442, '  mutex_lock(&ep->mtx);', [(1, A), (5, A), (9, A)]),
        (447, '  it = ep_find(ep, file, fd);', [(1, A), (5, A), (9, A)]),
        (449, '    if(it || (it = kmalloc(sizeof(*it))) == 0){', [(1, A), (5, A)]),
        (458, '      ep_rb_insert(ep, it);', [(1, A), (5, A)]),
        (460, '      file_link(it);', [(1, A), (5, A)]),
        (463, '      ep_attach(it);', [(1, A), (5, A)]),
        (465, '      acquire(&ep->lock);', [(1, A), (5, A)]),
        (466, '      ep_queue_locked(ep, it);', [(1, A), (5, A)]),
        (467, '      release(&ep->lock);', [(1, A), (5, A)]),
        (483, '      ep_remove(ep, it);', [(9, A)]),
        (487, '  mutex_unlock(&ep->mtx);', [(1, A), (5, A), (9, A)]),
    ]),
    ('kernel/fs/epoll.c', 'ep_ptable_queue_proc / ep_attach（ADD 时挂队列）', [
        (182, '  if(it->wait.head == 0)          // one queue for each file',
         [(1, A), (5, A)]),
        (183, '    add_wait_queue(wq, &it->wait);', [(1, A), (5, A)]),
        (199, '  pq.pt.qproc = ep_ptable_queue_proc;', [(1, A), (5, A)]),
        (201, '  it->wait.func = ep_poll_callback;', [(1, A), (5, A)]),
        (203, '  filepoll(it->file, it->events, &pq.pt);', [(1, A), (5, A)]),
    ]),
    ('kernel/fs/epoll.c', 'ep_remove', [
        (269, '  remove_wait_queue(&it->wait);', [(9, A)]),
        (272, '  file_unlink(it);', [(9, A)]),
        (276, '  acquire(&ep->lock);', [(9, A)]),
        (277, '  ep_unqueue_locked(ep, it);', [(9, A)]),
        (280, '  rb_erase(&it->rbn, &ep->rbr);', [(9, A)]),
        (282, '  kfree(it);', [(9, A)]),
    ]),
    ('kernel/fs/epoll.c', 'epollwait', [
        (520, '  mutex_lock(&ep->mtx);', [(2, A), (6, A), (9, A)]),
        (534, '    budget = ep->nready;', [(2, A), (4, A), (6, A), (8, A), (9, A)]),
        (547, '      ep_unqueue_locked(ep, it);', [(2, A), (4, A), (6, A), (8, A), (9, A)]),
        (551, '      current = filepoll(it->file, it->events, 0);',
         [(2, A), (4, A), (6, A), (8, A), (9, A)]),
        (552, '      if(current){', [(4, A), (8, A), (9, A)]),
        (553, '        out[nout].events = current;', [(4, A), (8, A), (9, A)]),
        (567, '        if(!(it->events & EPOLLET)){', [(4, A), (8, A), (9, A)]),
        (569, '          ep_queue_locked(ep, it);', [(4, A), (8, A), (9, A)]),
        (575, '      if(nout && copyout(myproc()->vm->pagetable,', [(4, A), (8, A), (9, A)]),
        (579, '      mutex_unlock(&ep->mtx);', [(4, A), (8, A), (9, A)]),
        (589, '    mutex_unlock(&ep->mtx);', [(2, A), (6, A), (9, A)]),
        (590, '    acquire(&ep->lock);', [(2, A), (6, A), (9, A)]),
        (599, '      if(ep->nready)', [(2, A), (4, A), (6, A), (8, A), (9, A)]),
        (600, '        break;', [(4, A), (8, A), (9, A)]),
        (609, '      sleep(ep, &ep->lock);', [(2, A), (6, A), (9, A)]),
        (613, '    release(&ep->lock);', [(4, A), (8, A), (9, A)]),
        (616, '    mutex_lock(&ep->mtx);', [(4, A), (8, A), (9, A)]),
    ]),
    ('kernel/fs/sysfile.c', 'socket_poll（socket 文件的 f_op->poll）', [
        (78, 'socket_poll(struct file *f, int events, struct poll_table *pt)', ALLP),
        (81, '  return f->socket >= 0 ? net_tcp_poll(f->socket, events, f, pt) : 0;', ALLP),
    ]),
    ('kernel/net/net.c', 'net_tcp_poll', [
        (1496, '  acquire(&c->lock);', ALLP),
        (1497, '  poll_wait(f, &tcp_pollwq[c - tcp_connections], pt);', ALLP),
        (1499, '    if((events & 1) && c->aq_count)', [(1, A), (2, A), (4, A), (6, A), (8, A), (9, A)]),
        (1502, '    if((events & 1) && (c->rxlen || c->state == TCP_CLOSE_WAIT))',
         [(5, A), (6, A), (8, A), (9, A)]),
        (1511, '  release(&c->lock);', ALLP),
    ]),
    ('kernel/net/net.c', 'tcp_rx（收包线程里）', [
        (742, '      acquire(&listener->lock);', [(3, B), (7, B)]),
        (747, '        listener->aq_count++;', [(3, B), (7, B)]),
        (748, '        wakeup(listener);', [(3, B), (7, B)]),
        (749, '        tcp_wake_poll(listener);', [(3, B), (7, B)]),
        (791, '        c->rxlen += n;', [(7, B), (9, B)]),
        (795, '        tcp_wake_poll(c);', [(7, B), (9, B)]),
        (829, '    tcp_wake_poll(c);', [(9, B)]),
    ]),
    ('kernel/net/net.c', 'tcp_pollwq / tcp_wake_poll', [
        (116, 'static struct wait_queue_head tcp_pollwq[NTCP];', []),
        (122, '  wake_up_poll(&tcp_pollwq[c - tcp_connections]);', [(3, B), (7, B), (9, B)]),
    ]),
    ('kernel/fs/poll.c', 'wake_up_poll', [
        (66, '  acquire(&wq->lock);', [(3, B), (7, B), (9, B)]),
        (67, '  for(n = wq->list.next; n != &wq->list; n = n->next){', [(3, B), (7, B), (9, B)]),
        (70, '    e->func(e);', [(3, B), (7, B), (9, B)]),
        (72, '  release(&wq->lock);', [(3, B), (7, B), (9, B)]),
    ]),
    ('kernel/fs/epoll.c', 'ep_queue_locked / ep_poll_callback', [
        (136, '  if(!it->on_ready){', RDQ),
        (137, '    list_add(&it->rdllink, ep->rdllist.prev);', RDQ),
        (139, '    ep->nready++;', RDQ),
        (141, '  wakeup(ep);', RDQ),
        (142, '  wake_up_poll(&ep->pollwq);', RDQ),
        (161, 'ep_poll_callback(struct wait_queue_entry *e)', [(3, B), (7, B), (9, B)]),
        (163, '  struct epitem *it = e->private;', [(3, B), (7, B), (9, B)]),
        (166, '  acquire(&ep->lock);', [(3, B), (7, B), (9, B)]),
        (167, '  ep_queue_locked(ep, it);', [(3, B), (7, B), (9, B)]),
        (168, '  release(&ep->lock);', [(3, B), (7, B), (9, B)]),
    ]),
]
CIRC = '①②③④⑤⑥⑦⑧⑨'
NOTES = {
    ('epollctl', 442): '内核 mutex',
    ('epollctl', 458): '← 插入红黑树',
    ('epollctl', 463): '← 挂到文件的队列',
    ('ep_ptable_queue_proc / ep_attach（ADD 时挂队列）', 183): '← 挂上',
    ('ep_ptable_queue_proc / ep_attach（ADD 时挂队列）', 203): 'pt 非 0',
    ('ep_remove', 269): '← 先摘下',
    ('epollwait', 551): 'pt = 0：只问',
    ('epollwait', 589): '睡前放 mtx',
    ('epollwait', 609): '← W 睡在这里',
    ('net_tcp_poll', 1497): 'pt = 0 时什么也不做',
    ('tcp_rx（收包线程里）', 749): '← 叫等待队列',
    ('tcp_pollwq / tcp_wake_poll', 116): '每条连接一个',
    ('wake_up_poll', 70): '→ ep_poll_callback',
    ('ep_queue_locked / ep_poll_callback', 141): '← 叫醒 W',
    ('ep_queue_locked / ep_poll_callback', 142): 'poll(epfd) 的，没有',
    ('ep_queue_locked / ep_poll_callback', 163): 'ADD 时的 epitem',
}
CW = 600
LH = 15


def source_column(o, top, bottom):
    x0 = 14
    o.rect(x0, top, CW - 26, 34, fill='#f4f4f4', stroke='#999', sw=1.2)
    o.text(x0 + 10, top + 22, '源码（只摘相关的行，行号是文件里的真实行号）', size=12.5, bold=True,
           fill='#333')
    o.rect(x0, top + 46, CW - 26, bottom - top - 46, fill='#fcfcfc', stroke='#ccc', rx=6)
    y = top + 62
    o.text(x0 + 10, y, '每行左边的标签：谁在第几步执行这一行', size=10.5, fill='#555')
    lx = x0 + 290
    for col, name in ((WC, 'W 网页服务器'), (KC, 'K 收包线程')):
        o.add(f'<rect x="{lx}" y="{y - 11}" width="18" height="14" rx="3" fill="{col}"/>')
        o.text(lx + 9, y, '①', size=10, fill='#fff', anchor='middle', bold=True)
        o.text(lx + 22, y, name, size=10.5, fill=col, bold=True)
        lx += 120
    y += 14
    for path, name, lines in SOURCE:
        y += 10
        user = path.startswith('user/')
        o.add(f'<rect x="{x0 + 6}" y="{y}" width="{CW - 38}" height="20" rx="3" '
              f'fill="{"#555" if user else EPC}"/>')
        o.text(x0 + 14, y + 14, name, size=11.5, bold=True, fill='#fff')
        o.text(x0 + CW - 40, y + 14, path, size=10, fill='#e6f2ec', anchor='end', mono=True)
        y += 22
        prev = None
        for no, code, tags in lines:
            if prev is not None and no > prev + 1:
                o.text(x0 + 126, y + 9, '⋮', size=9, fill='#bbb')
                y += 9
            prev = no
            who = {w for _, w in tags}
            bg = WF if who == {A} else KF if who == {B} else '#eeeeee'
            o.add(f'<rect x="{x0 + 6}" y="{y + 2}" width="{CW - 38}" height="{LH - 1}" '
                  f'fill="{bg}"/>')
            if len(tags) > 5 and len(who) == 1:       # one pill for many steps
                col = WC if who == {A} else KC
                o.add(f'<rect x="{x0 + 9}" y="{y + 3}" width="82" height="12" rx="3" '
                      f'fill="{col}"/>')
                o.text(x0 + 50, y + 13, ''.join(CIRC[st - 1] for st, _ in tags), size=9.5,
                       fill='#fff', anchor='middle', bold=True)
                tags = []
            for i, (step, w) in enumerate(tags):
                tx = x0 + 9 + i * 19
                col = WC if w == A else KC
                o.add(f'<rect x="{tx}" y="{y + 3}" width="17" height="12" rx="3" fill="{col}"/>')
                o.text(tx + 8.5, y + 13, CIRC[step - 1], size=9.5, fill='#fff',
                       anchor='middle', bold=True)
            o.text(x0 + 122, y + 13, str(no), size=9.5, fill='#999', anchor='end', mono=True)
            o.text(x0 + 128, y + 13, code, size=9.8, mono=True, fill='#222')
            note = NOTES.get((name, no))
            if note:
                o.text(x0 + CW - 32, y + 13, note, size=10, bold=True, fill='#b03a2e',
                       anchor='end')
            y += LH
    return y


W = 1974
X1, X1T = 26, 44
XS = 452
X2, X2T = 1240, 1258
TW = 326                 # tcp box width
XN = 1656
ROW, HEAD = 19, 26
SH = 192
BH = 160                  # snapshot box height


def padlock(s, x, y, held):
    stroke = KERN if held else '#999'
    s.add(f'<path d="M {x + 3} {y + 8} v -3 a 5 5 0 0 1 10 0 v 3" fill="none" '
          f'stroke="{stroke}" stroke-width="2"/>')
    s.add(f'<rect x="{x}" y="{y + 7}" width="16" height="12" rx="2" '
          f'fill="{stroke if held else "#fff"}" stroke="{stroke}" stroke-width="1.3"/>')


def tree(s, x, y, t):
    s.rect(x, y, 130, BH, fill='#fff', stroke=EPC, sw=1.1, rx=6)
    s.text(x + 8, y + 15, 'ep->rbr 红黑树', size=10.5, bold=True, fill=EPC)
    root, left, right, rr = t
    pos = {'root': (x + 62, y + 44), 'left': (x + 30, y + 92), 'right': (x + 94, y + 92),
           'rr': (x + 110, y + 138)}
    for a, b, node in (('root', 'left', left), ('root', 'right', right), ('right', 'rr', rr)):
        if node:
            s.add(f'<line x1="{pos[a][0]}" y1="{pos[a][1]}" x2="{pos[b][0]}" '
                  f'y2="{pos[b][1]}" stroke="#777" stroke-width="1.3"/>')
    for key, node in (('root', root), ('left', left), ('right', right), ('rr', rr)):
        if not node:
            continue
        name, c = node
        cx, cy = pos[key]
        fill = '#222' if c == 'b' else RED
        s.add(f'<circle cx="{cx}" cy="{cy}" r="16" fill="{fill}"/>')
        s.text(cx, cy + 4, name, size=11, bold=True, fill='#fff', anchor='middle', mono=True)


def snapshot(s, x, y, d):
    s.text(x, y + 13, d['cap'], size=11.5, bold=True, fill='#333')
    top = y + 22
    # proc W
    st, col = W_STATE[d['w']]
    s.rect(x, top, 84, BH, fill=WF, stroke=WC, sw=1.3)
    s.text(x + 42, top + 18, 'proc W', size=11, bold=True, anchor='middle', fill=WC)
    s.text(x + 42, top + 42, st, size=12, bold=True, anchor='middle', fill=col)
    s.text(x + 42, top + 64, 'chan=' + ('ep' if d['chan'] else '0'), size=10, anchor='middle',
           mono=True, fill='#333' if d['chan'] else '#888')
    s.text(x + 42, top + BH - 12, 'CPU0', size=10, anchor='middle', fill='#666')
    # struct epoll
    ex = x + 94
    s.rect(ex, top, 200, BH, fill=EPF, stroke=EPC, sw=1.3, rx=8)
    s.text(ex + 8, top + 16, 'struct epoll（epolls[0]）', size=10.5, bold=True, fill=EPC)
    s.rect(ex + 6, top + 22, 188, 24, fill='#fff', stroke='#bbb', rx=4)
    padlock(s, ex + 10, top + 24, False)
    s.text(ex + 32, top + 38, 'mtx', size=10.5, bold=True, mono=True)
    s.text(ex + 188, top + 38, '空闲', size=10.5, bold=True, anchor='end', fill='#888')
    s.rect(ex + 6, top + 50, 188, 20, fill='#fff', stroke='#bbb', rx=4)
    n = len(d['rd'])
    s.text(ex + 12, top + 64, f'nready = {n}', size=10.5, mono=True, bold=bool(n),
           fill=READY if n else '#777')
    ni = sum(1 for v in d['tree'] if v)
    s.text(ex + 110, top + 64, f'nitems = {ni}', size=10.5, mono=True, fill='#333')
    s.text(ex + 10, top + 88, 'rdllist（FIFO）', size=10, fill='#555')
    s.rect(ex + 6, top + 94, 188, 38, fill='#fff', stroke='#bbb', rx=4)
    if not d['rd']:
        s.text(ex + 100, top + 117, '空', size=10.5, fill='#aaa', anchor='middle')
    cwid = 52 if len(d['rd']) <= 3 else 38
    for i, name in enumerate(d['rd']):
        cx = ex + 12 + i * (cwid + 8)
        s.rect(cx, top + 103, cwid, 20, fill='#fff3cd', stroke=READY, rx=4)
        s.text(cx + cwid / 2, top + 117, name, size=10.5, mono=True, bold=True, anchor='middle',
               fill='#7a6000')
        if i:
            s.line(cx - 8, top + 113, cx - 1, top + 113, color=READY, sw=1.1)
    # tree
    tree(s, x + 304, top, d['tree'])
    # tcp connections: tcp_connections[i], tcp_pollwq[i], the epitem on it
    cx = x + 444
    s.rect(cx, top, TW, BH, fill='#fafafa', stroke='#999', rx=6)
    s.text(cx + 8, top + 15, 'tcp_connections[i]', size=9.5, bold=True, mono=True, fill='#555')
    s.text(cx + 140, top + 15, 'tcp_pollwq[i]', size=9.5, bold=True, mono=True, fill=HASH)
    s.text(cx + 222, top + 15, '队列上的 epitem', size=9.5, bold=True, fill=EPC)
    fire = d.get('fire', ())
    for i, (name, state, v) in enumerate(d['conns']):
        yy = top + 22 + i * 34
        idx = 0 if name == 'lfd' else int(name[1])
        hot = '>' in v or (v.startswith('aq') and v != 'aq = 0') or 'acceptq' in v
        s.rect(cx + 6, yy, 128, 31, fill='#fff', stroke=READY if hot else '#ccc',
               sw=1.4 if hot else 1, rx=4)
        s.text(cx + 11, yy + 13, f'[{idx}] {name}', size=10, bold=True, mono=True, fill='#333')
        s.text(cx + 130, yy + 13, state, size=9, mono=True, anchor='end', fill='#777')
        s.text(cx + 11, yy + 26, v, size=10, mono=True, bold=hot,
               fill='#8a6d00' if hot else '#555')
        # the wait queue head beside it, same index
        s.rect(cx + 138, yy, 72, 31, fill='#fff', stroke=HASH, rx=3)
        s.text(cx + 174, yy + 13, f'pollwq[{idx}]', size=9.5, bold=True, mono=True,
               fill=HASH, anchor='middle')
        s.text(cx + 174, yy + 26, 'lock│list', size=9, mono=True, fill='#555', anchor='middle')
        it = 'lfd' if name == 'lfd' else name.split()[0] if ' fd' in name else None
        on = it in fire
        if it:
            s.line(cx + 210, yy + 15.5, cx + 219, yy + 15.5, color=HASH, sw=2.2 if on else 1.2)
            s.rect(cx + 220, yy, 102, 31, fill='#dbe9fb' if on else EPF,
                   stroke=HASH if on else EPC, sw=2.2 if on else 1.1, rx=4)
            s.text(cx + 226, yy + 13, f'epitem {it}', size=9.5, bold=True, mono=True, fill=EPC)
            if on:
                s.text(cx + 318, yy + 13, '被调', size=9, bold=True, fill=HASH, anchor='end')
            s.text(cx + 226, yy + 26, 'ep_poll_callback', size=9, mono=True, bold=on, fill=HASH)
        else:
            s.rect(cx + 220, yy, 102, 31, fill='#fff', stroke='#bbb', rx=4, dash='3,2')
            s.text(cx + 271, yy + 13, '空', size=9.5, fill='#999', anchor='middle')
            s.text(cx + 271, yy + 26, '还没 accept', size=9, fill='#999', anchor='middle')
    if d.get('wake'):
        s.path(f'M {cx + 271} {top + BH} V {top + BH + 10} H {x + 42} V {top + BH + 2}',
               color=HASH, sw=1.5, dash='5,3')
        s.text(x + 380, top + BH + 20, 'K：tcp_wake_poll → wake_up_poll(&tcp_pollwq[i]) → 队列上每项 '
               'e->func(e) = ep_poll_callback → rdllist、wakeup(ep) → W 就绪',
               size=10, bold=True, fill=HASH, anchor='middle')

HEAPC, HEAPF = '#b9770e', '#fef5e7'      # memory epoll got from kmalloc


def tw(t, size):
    return sum(size if ord(ch) > 0x2000 else size * 0.6 for ch in t)


def owner_tab(s, x, y, text, col, bg):
    """A tab on a box's top edge naming whose memory the box is."""
    w = tw(text, 9.5) + 14
    s.rect(x, y - 9, w, 18, fill=bg, stroke=col, sw=1.3, rx=9)
    s.text(x + 7, y + 4, text, size=9.5, bold=True, fill=col)


def epitem_panel(s, py):
    """One epitem and the three lists it hangs on; where the tree is searched."""
    PH = 494
    s.rect(14, py, W - 28, PH, fill='#fff', stroke='#999', rx=6)
    s.text(28, py + 24, '一个 epitem 的三个挂钩和内存归属（⑧ 之后，c1 = fd 5）：rbn 挂在红黑树，wait 挂在 c1 的'
           '等待队列 tcp_pollwq[1]，rdllink 挂在就绪链表；事件来时走 wait → private，不查红黑树。'
           'epitem 是 epoll 从堆上分配的，net 只有队列头',
           size=13, bold=True, fill=EPC)

    # --- red-black tree, keys (file, fd)
    tx, ty = 28, py + 44
    s.rect(tx, ty, 250, 330, fill='#fff', stroke=TREE, sw=1.2, rx=6)
    s.text(tx + 10, ty + 18, 'ep->rbr 红黑树', size=11, bold=True, fill=TREE)
    pos = {'c1': (140, py + 104), 'lfd': (80, py + 164), 'c2': (200, py + 164),
           'c3': (245 - 6, py + 222)}
    for a, b in (('c1', 'lfd'), ('c1', 'c2'), ('c2', 'c3')):
        s.add(f'<line x1="{pos[a][0]}" y1="{pos[a][1]}" x2="{pos[b][0]}" y2="{pos[b][1]}" '
              f'stroke="#777" stroke-width="1.3"/>')
    for name, red in (('c1', 0), ('lfd', 0), ('c2', 0), ('c3', 1)):
        cx, cy = pos[name]
        ring = f' stroke="{HASH}" stroke-width="3.5"' if name == 'c1' else ''
        s.add(f'<circle cx="{cx}" cy="{cy}" r="17" fill="{RED if red else "#222"}"{ring}/>')
        s.text(cx, cy + 4, name, size=11, bold=True, fill='#fff', anchor='middle', mono=True)
    s.text(tx + 10, ty + 222, '每个节点的键 = (file 指针, fd)：', size=10.5, fill='#333')
    s.text(tx + 10, ty + 240, 'lfd (f_lfd, 3)   c1 (f_c1, 5)', size=10.5, mono=True, fill='#333')
    s.text(tx + 10, ty + 256, 'c2  (f_c2, 6)    c3 (f_c3, 7)', size=10.5, mono=True, fill='#333')
    s.text(tx + 10, ty + 278, '左小右大：先比 file 地址，再比 fd', size=10.5, bold=True, fill=TREE)
    s.text(tx + 10, ty + 302, '根指针 ep->rbr.node 在 struct epoll；', size=10, fill=EPC)
    s.text(tx + 10, ty + 318, '每个圆就是一个 epitem 的 rbn（在堆上）', size=10, fill=HEAPC)
    owner_tab(s, tx + 96, ty, '根：epoll 的 epolls[0]', EPC, EPF)

    # --- the epitem
    ex, ey = 330, py + 44
    EW = 410
    s.rect(ex, ey, EW, 240, fill=HEAPF, stroke=HEAPC, sw=1.6, rx=8)
    s.text(ex + 10, ey + 22, 'struct epitem（c1）', size=11, bold=True, fill=EPC)
    s.text(ex + EW - 10, ey + 22, '保护它的锁', size=10, bold=True, fill='#555', anchor='end')
    owner_tab(s, ex + 150, ey, 'epoll 的内存 · 内核堆：kmalloc / kfree', HEAPC, HEAPF)
    fields = [
        ('rbn', '红黑树节点', TREE, '#e8f5ec', 'ep->mtx'),
        ('wait.func', '= ep_poll_callback', HASH, '#e8f0fa', 'ep->mtx'),
        ('wait.private', '= it（指回本 epitem）', HASH, '#e8f0fa', 'ep->mtx'),
        ('wait.link', '挂在 tcp_pollwq[1].list', HASH, '#e8f0fa', 'net 队列的锁'),
        ('rdllink', 'on_ready = 1 时挂在 rdllist', READY, '#fff3cd', 'ep->lock'),
        ('hnext', 'ep_file_hash，只给 close 用', '#888', '#f4f4f4', 'ep_file_lock'),
        ('ep, file, fd', '= epolls[0], f_c1, 5', '#555', '#fff', 'ep->mtx'),
        ('events, data', '= EPOLLIN, 5', '#555', '#fff', 'ep->mtx'),
    ]
    rows = {}
    for i, (f, v, col, bg, lk) in enumerate(fields):
        yy = ey + 30 + i * 26
        s.rect(ex + 8, yy, EW - 16, 23, fill=bg, stroke=col, sw=1.1, rx=3)
        s.text(ex + 14, yy + 16, f, size=10.5, bold=True, mono=True, fill=col)
        s.text(ex + 112, yy + 16, v, size=10, mono=('=' in v), fill='#333')
        net = lk.startswith('net')
        s.text(ex + EW - 14, yy + 16, lk, size=10, mono=not net, bold=net,
               fill=KC if net else '#555', anchor='end')
        rows[f] = yy + 11.5
    # rbn -> tree node c1
    s.line(ex + 8, rows['rbn'], pos['c1'][0] + 19, pos['c1'][1] - 4, color=TREE, sw=1.6)
    # private points back at the epitem itself
    s.path(f'M {ex + EW - 8} {rows["wait.private"]} C {ex + EW + 14} {rows["wait.private"]} '
           f'{ex + EW + 14} {ey + 16} {ex + EW - 6} {ey + 16}', color=HASH, sw=1.3)

    # lifetime of the epitem's memory
    ly = py + 296
    s.rect(ex, ly, EW, 102, fill='#fff', stroke=HEAPC, sw=1.1, rx=6, dash='5,3')
    s.text(ex + 10, ly + 17, '这块内存的一生（都由 epoll.c 做）', size=10.5, bold=True, fill=HEAPC)
    for i, t in enumerate([
            'ADD：epollctl 里 kmalloc（epoll.c:449）',
            '  → rbn 进树、wait 进 net 的 tcp_pollwq[1]、rdllink 进链表',
            'DEL / close：ep_remove 先 remove_wait_queue（:269）',
            '  → 出 hash、出 rdllist → rb_erase → kfree（:282）',
            '先摘后放：net 的 list 还指着它就 kfree，wake_up_poll 会调到垃圾 func']):
        s.text(ex + 10, ly + 34 + i * 13.5, t, size=9.8, fill='#b03a2e' if i == 4 else '#333',
               bold=(i == 4))

    # --- net.c: tcp_connections[] and tcp_pollwq[] side by side
    nx, ny = 770, py + 44
    s.rect(nx, ny, 426, 252, fill='#fafafa', stroke='#999', rx=6)
    s.rect(nx, ny, 426, 252, fill=KF, stroke=KC, sw=1.4, rx=6)
    s.text(nx + 10, ny + 24, 'kernel/net/net.c：两个平行的数组，下标相同', size=11, bold=True,
           fill=KC)
    owner_tab(s, nx + 150, ny, 'net 的内存 · 静态数组（.bss），永不释放', KC, KF)
    s.text(nx + 10, ny + 40, '队列上的项', size=10, fill='#555')
    s.text(nx + 10, ny + 53, '= epitem 里的 wait', size=9.5, fill=HEAPC)
    s.text(nx + 150, ny + 40, 'tcp_pollwq[NTCP]', size=10, mono=True, bold=True, fill=HASH)
    s.text(nx + 150, ny + 53, 'wait_queue_head，net.c:116', size=9.5, fill='#555')
    s.text(nx + 300, ny + 40, 'tcp_connections[]', size=10, mono=True, bold=True, fill='#555')
    s.text(nx + 300, ny + 53, 'struct tcp_conn', size=9.5, fill='#555')
    conn = [('lfd 的 wait', 'LISTEN（lfd）'), ('c1 的 wait', 'ESTAB（c1）'),
            ('c2 的 wait', 'ESTAB（c2）'), ('c3 的 wait', 'ESTAB（c3）')]
    for i, (item, c) in enumerate(conn):
        cy = rows['wait.link'] + (i - 1) * 30          # row [1] lines up with wait.link
        hot = i == 1
        s.rect(nx + 8, cy - 11, 108, 22, fill=HEAPF, stroke=HEAPC if not hot else HASH,
               sw=2 if hot else 1, rx=4, dash=None if hot else '3,2')
        s.text(nx + 62, cy + 4, item, size=10, bold=hot, anchor='middle', fill=HASH)
        s.rect(nx + 150, cy - 11, 120, 22, fill='#fff', stroke=HASH, rx=3)
        s.text(nx + 156, cy + 4, f'[{i}] lock │ list', size=10, mono=True, fill='#333')
        s.line(nx + 150, cy, nx + 118, cy, color=HASH, sw=1.3)
        s.line(nx + 272, cy, nx + 298, cy, color='#999', sw=1, arrow=False, dash='3,2')
        s.rect(nx + 300, cy - 11, 118, 22, fill='#fff', stroke='#bbb', rx=3)
        s.text(nx + 306, cy + 4, f'[{i}] {c}', size=10, mono=True, fill='#555')
    cy = rows['wait.link'] + 3 * 30
    s.text(nx + 156, cy + 4, '[NTCP-1] …', size=10, mono=True, fill='#999')
    s.text(nx + 306, cy + 4, '[NTCP-1] …', size=10, mono=True, fill='#999')
    s.text(nx + 10, ny + 244, '队列不放进 tcp_conn：连接槽重用时会被清零；下标 = c - tcp_connections',
           size=9.5, fill='#555')
    # wait.link is the item on tcp_pollwq[1]: the same memory
    s.add(f'<line x1="{ex + EW - 8}" y1="{rows["wait.link"]}" x2="{nx + 8}" '
          f'y2="{rows["wait.link"]}" stroke="{HASH}" stroke-width="2.2" stroke-dasharray="6,3"/>')
    s.text((ex + EW + nx) / 2, rows['wait.link'] + 15, '同一块', size=9, anchor='middle',
           fill=HASH, bold=True)

    # --- ready list
    ry = py + 322
    s.rect(nx, ry, 426, 66, fill='#fffdf3', stroke=READY, sw=1.2, rx=6)
    s.text(nx + 10, ry + 22, 'ep->rdllist（ep->lock 保护）：节点是 epitem 的 rdllink', size=11,
           bold=True, fill='#7a6000')
    owner_tab(s, nx + 150, ry, '头：epoll 的 epolls[0]', EPC, EPF)
    s.rect(nx + 10, ry + 30, 66, 24, fill=EPF, stroke=EPC, rx=3)
    s.text(nx + 43, ry + 46, 'head', size=10, mono=True, anchor='middle', fill='#7a6000')
    for i, name in enumerate(['c1', 'lfd', 'c2', 'c3']):
        cx = nx + 100 + i * 70
        s.line(cx - 22, ry + 42, cx - 2, ry + 42, color=READY, sw=1.2)
        s.rect(cx, ry + 30, 50, 24, fill=HEAPF, stroke=READY, sw=2 if name == 'c1' else 1,
               rx=4)
        s.text(cx + 25, ry + 46, name, size=10.5, mono=True, bold=True, anchor='middle',
               fill='#7a6000')
    s.path(f'M {ex + EW - 8} {rows["rdllink"]} H {ex + EW + 6} V {ry + 70} H {nx + 125} '
           f'V {ry + 56}',
           color=READY, sw=1.6)

    # --- what happens on an event
    fy = py + 422
    for i, t in enumerate([
            '事件来时（⑦ C1 的请求）：tcp_rx 收进 c1 → tcp_wake_poll(c1) → wake_up_poll(&tcp_pollwq[1])：'
            '持队列锁遍历 list，对每项调 e->func(e)',
            '→ c1 那项是 ep_poll_callback → it = e->private → it->rdllink 挂到 rdllist 尾、wakeup(ep)。'
            '全程只用 wait 和 rdllink，没碰 rbn。',
            '颜色是内存归属：橙 = epoll 从堆上分配的 epitem；绿 = 静态的 struct epoll（树根、链表头）；'
            '紫 = net.c 的静态数组。三条链的头各在各处，节点全在同一块 epitem 里。',
            '别的对象把等待队列头放在自己的结构体里：管道 pi->pollwq、pty pt->pollwq、evdev dev->pollwq、'
            'epoll 实例 ep->pollwq。']):
        s.text(28, fy + i * 20, t, size=11, fill='#333' if i < 3 else '#555', bold=(i == 0))

    # --- right: where the tree is searched, and what is compared
    rx = 1236
    s.text(rx, py + 58, '红黑树什么时候查、比较什么', size=12.5, bold=True, fill=TREE)
    s.rect(rx, py + 66, 652, 82, fill='#fcfcfc', stroke='#ccc', rx=4)
    code = [(210, 'ep_cmp(struct file *f1, int fd1, struct epitem *it)', ''),
            (212, '  if((uint64)f1 != (uint64)it->file)', ''),
            (213, '    return (uint64)f1 < (uint64)it->file ? -1 : 1;', '先比 file 地址'),
            (214, '  return fd1 < it->fd ? -1 : fd1 > it->fd;', '同一个 file 再比 fd')]
    for i, (no, c, note) in enumerate(code):
        yy = py + 84 + i * 17
        s.text(rx + 30, yy, str(no), size=9.5, mono=True, fill='#999', anchor='end')
        s.text(rx + 38, yy, c, size=10.3, mono=True, fill='#222')
        if note:
            s.text(rx + 644, yy, note, size=10, bold=True, fill='#b03a2e', anchor='end')
    for i, t in enumerate([
            'file 指针是 ftable.file[] 里的地址，按 filealloc 先后递增：f_lfd < f_c1 < f_c2 < f_c3。',
            '同一个 file 被 dup 成两个 fd，是两个监视项，这时才要比 fd。结果 0 找到，-1 往左，1 往右。']):
        s.text(rx, py + 168 + i * 17, t, size=10.5, fill='#333')
    s.text(rx, py + 212, '例子', size=11, bold=True, fill=TREE)
    for i, t in enumerate([
            '⑧ ADD 7（c3），树里 c1 / lfd / c2：ep_find 比 c1 → 右，比 c2 → 右，空 = 没有重复；',
            '    ep_rb_insert 同样走一遍，挂成 c2 的右孩子（红）。查找 2 次比较。',
            '⑨ DEL 5（c1）：ep_find 比根 c1：地址相同、fd 5 = 5，第 1 次就找到。',
            '41 项：树高 ≤ 2·log2(42) ≈ 10.8，一次查找最多比较 10 次。']):
        s.text(rx + 34, py + 212 + i * 17, t, size=10.5, fill='#333')
    s.text(rx, py + 306, '谁走红黑树', size=11, bold=True, fill=TREE)
    tab = [('epoll_ctl ADD', '走：ep_find 查重 + ep_rb_insert', 1),
           ('epoll_ctl MOD / DEL', '走：ep_find 按 (file, fd) 找', 1),
           ('close → eventpoll_release', '走：ep_find_file，只比 file 地址', 1),
           ('listen / connect → eventpoll_attach', '中序遍历整棵树，找 it->file == f', 1),
           ('TCP 事件 → wake_up_poll', '不走：e->private 就是 epitem', 0),
           ('epoll_wait', '不走：从 rdllist 队头摘', 0)]
    for i, (a, b, yes) in enumerate(tab):
        yy = py + 316 + i * 20
        s.rect(rx, yy, 652, 18, fill='#e8f5ec' if yes else '#e8f0fa', stroke='none', rx=2)
        s.text(rx + 8, yy + 13, a, size=10.3, mono=True, fill='#222')
        s.text(rx + 300, yy + 13, b, size=10.5, bold=not yes, fill=TREE if yes else HASH)
    return PH


def layer_panel(s, py):
    """wake_up_poll is the wait-queue layer between owners and waiters."""
    PH = 486
    s.rect(14, py, W - 28, PH, fill='#fff', stroke='#999', rx=6)
    s.text(28, py + 24, 'wake_up_poll 在哪一层：对象只叫醒自己的队列，等待者挂项时自带回调；wake_up_poll 属于通用的'
           '等待队列层（kernel/fs/poll.c），不属于 epoll', size=13, bold=True, fill=HASH)
    X0, X1_ = 28, 1270

    # band 1: owners
    y1 = py + 44
    s.text(X0, y1 + 12, '① 拥有队列的对象：状态变了，就调 wake_up_poll(&自己的队列)，不知道谁在等',
           size=11.5, bold=True, fill=KC)
    owners = [
        ('TCP 连接', 'tcp_pollwq[i]（net.c:116）', 'tcp_wake_poll（net.c:122）',
         '收数据、建连、FIN、accept 取走'),
        ('管道', 'pi->pollwq', 'pipe.c:110、139、168', 'pipewrite、piperead、pipeclose'),
        ('pty', 'pt->pollwq', 'pty_wake_poll（pty.c:60）', '读、写、关闭'),
        ('evdev', 'dev->pollwq', 'input.c:81、377', '一帧 SYN_REPORT、设备拔掉'),
        ('epoll 实例本身', 'ep->pollwq', 'ep_queue_locked（epoll.c:142）', '有就绪项：叫醒监视 epfd 的人'),
    ]
    bw, gap = 238, 13
    for i, (name, q, who, when) in enumerate(owners):
        bx = X0 + i * (bw + gap)
        s.rect(bx, y1 + 22, bw, 84, fill=KF, stroke=KC, sw=1.2, rx=6)
        s.text(bx + 10, y1 + 41, name, size=11.5, bold=True, fill=KC)
        s.text(bx + 10, y1 + 59, '队列：' + q, size=10, fill=HASH, bold=True)
        s.text(bx + 10, y1 + 76, who, size=10, mono=True, fill='#333')
        s.text(bx + 10, y1 + 94, when, size=10, fill='#555')
        s.line(bx + bw / 2, y1 + 106, bx + bw / 2, y1 + 140, color=HASH, sw=1.8)
    s.text(X0 + bw / 2 + 8, y1 + 127, 'wake_up_poll(&wq)', size=10, mono=True, bold=True, fill=HASH)

    # band 2: the wait-queue layer
    y2 = py + 186
    s.rect(X0, y2, X1_ - X0 - 4, 132, fill='#eef4fb', stroke=HASH, sw=1.6, rx=8)
    s.text(X0 + 12, y2 + 20, '② 等待队列层（通用）：include/kernel/wait.h + kernel/fs/poll.c'
           '　只管“挂、摘、挨个调 func”，不认识 TCP，也不认识 epoll', size=11.5, bold=True, fill=HASH)
    cards = [
        ('poll_wait(f, wq, pt)', 'wait.h:54', ['f_op->poll 在对象锁下调；', 'pt 非 0 就调 pt->qproc 挂项',
                                               'pt = 0 只问不挂']),
        ('add_wait_queue(wq, e)', 'poll.c:37', ['拿 wq->lock，e 挂到队尾，', 'e->head = wq']),
        ('remove_wait_queue(e)', 'poll.c:47', ['拿 wq->lock 摘下；返回后', 'e->func 不在跑，也不会再被调']),
    ]
    cw_ = 236
    for i, (fn, at, lines) in enumerate(cards):
        cx = X0 + 12 + i * (cw_ + 12)
        s.rect(cx, y2 + 32, cw_, 88, fill='#fff', stroke=HASH, rx=5)
        s.text(cx + 8, y2 + 50, fn, size=10.5, bold=True, mono=True, fill=HASH)
        s.text(cx + cw_ - 8, y2 + 50, at, size=9.5, fill='#999', anchor='end')
        for j, t in enumerate(lines):
            s.text(cx + 8, y2 + 70 + j * 16, t, size=10, fill='#333')
    wx = X0 + 12 + 3 * (cw_ + 12)
    ww = X1_ - 4 - 12 - wx
    s.rect(wx, y2 + 32, ww, 88, fill='#fff', stroke=HASH, sw=2.6, rx=5)
    s.text(wx + 8, y2 + 50, 'wake_up_poll(wq)', size=11, bold=True, mono=True, fill=HASH)
    s.text(wx + ww - 8, y2 + 50, 'poll.c:62', size=9.5, fill='#999', anchor='end')
    for j, t in enumerate(['acquire(&wq->lock);',
                           'for(每个 e)  e->func(e);   // 调它自己的函数',
                           'release(&wq->lock);']):
        s.text(wx + 14, y2 + 70 + j * 16, t, size=10.3, mono=True, fill='#222')
    s.text(wx + ww - 8, y2 + 102, '调用者可以持对象锁，也可以在中断里', size=10, fill='#555',
           anchor='end')

    # band 3: waiters
    y3 = py + 344
    s.text(X0, y3 + 12, '③ 在队列上等的人：经 f_op->poll 挂一项，项里放自己的 func 和 private',
           size=11.5, bold=True, fill=EPC)
    half = (X1_ - X0 - 4 - 16) / 2
    waiters = [
        ('epoll（kernel/fs/epoll.c）', EPC, EPF, [
            ('挂', 'epoll_ctl ADD → ep_attach → f_op->poll(f, ev, &pq.pt) → poll_wait'),
            ('', '  → ep_ptable_queue_proc → add_wait_queue(wq, &it->wait)'),
            ('func', 'ep_poll_callback：it = e->private → rdllist 尾，wakeup(ep)'),
            ('摘', 'ep_remove → remove_wait_queue；挂着的时间：ADD 到 DEL / close'),
        ]),
        ('poll() 系统调用（kernel/fs/poll.c）', '#555', '#f6f6f6', [
            ('挂', 'sys_poll：pt.qproc = __pollwait（:214）→ filepoll(f, ev, pt)（:235）'),
            ('', '  → poll_wait → __pollwait → add_wait_queue(wq, &entries[n])'),
            ('func', 'pollwake：triggered = 1，wakeup(pwq)，叫醒睡在 :259 的调用者'),
            ('摘', '返回前每项 remove_wait_queue（:266）；挂着的时间：一次调用'),
        ]),
    ]
    for i, (name, col, bg, rows) in enumerate(waiters):
        bx = X0 + i * (half + 16)
        s.rect(bx, y3 + 22, half, 106, fill=bg, stroke=col, sw=1.4, rx=6)
        s.text(bx + 10, y3 + 41, name, size=11.5, bold=True, fill=col)
        for j, (k, t) in enumerate(rows):
            yy = y3 + 60 + j * 18
            if k:
                s.text(bx + 10, yy, k, size=10, bold=True, fill=HASH if k == 'func' else col)
            s.text(bx + 46, yy, t, size=10, mono=True, fill='#222')
    # wake_up_poll calls down into each waiter's func; waiters hang items up
    addx = X0 + 12 + cw_ + 12                       # add_wait_queue card
    ex_ = X0 + half - 14                            # into the epoll box
    s.path(f'M {wx + 40} {y2 + 120} V {y2 + 134} H {ex_} V {y3 + 22}', color=HASH, sw=1.8)
    px_ = wx + ww - 80                              # straight down into poll()
    s.line(px_, y2 + 120, px_, y3 + 22, color=HASH, sw=1.8)
    s.text(wx + 52, y2 + 150, 'e->func(e)：调到的是谁的函数，就是谁的回调', size=10, bold=True,
           fill=HASH)
    s.line(addx + 200, y3 + 22, addx + 200, y2 + 122, color=TREE, sw=1.3, dash='4,3')
    s.path(f'M {X0 + half + 16 + 50} {y3 + 22} V {y2 + 146} H {addx + 160} V {y2 + 122}',
           color='#555', sw=1.3, dash='4,3')
    s.text(addx + 206, y3 + 14, '挂项：add_wait_queue', size=10, bold=True, fill=TREE)

    # right: why the layer
    rx = 1296
    s.text(rx, py + 66, '为什么多这一层（894bce6 前后）', size=12.5, bold=True, fill=HASH)
    s.rect(rx, py + 76, W - 28 - rx + 4, 96, fill='#fdf2f2', stroke='#d5a6a6', rx=5)
    s.text(rx + 10, py + 94, '之前：驱动要认识每一种等待者', size=11, bold=True, fill='#b03a2e')
    for j, t in enumerate(['tcp_rx → tcp_epollnotify → epollnotify_socket(h)',
                           '  → 查 ep_src_hash 找 epitem → 入就绪链表',
                           'poll()：每个时钟醒一次，把所有 fd 重问一遍',
                           '管道、pty 各调 epollnotify_file / epollnotify_pty']):
        s.text(rx + 14, py + 112 + j * 15, t, size=10, mono=(j < 2), fill='#333')
    s.rect(rx, py + 182, W - 28 - rx + 4, 80, fill='#eef4fb', stroke=HASH, rx=5)
    s.text(rx + 10, py + 200, '现在：驱动只认自己的队列', size=11, bold=True, fill=HASH)
    for j, t in enumerate(['tcp_rx → tcp_wake_poll → wake_up_poll(&tcp_pollwq[i])',
                           '谁挂了项就调谁的 func：epoll 和 poll() 各自处理',
                           'poll() 有事件才醒；epoll 不查 hash，e->private 就是 epitem']):
        s.text(rx + 14, py + 218 + j * 15, t, size=10, mono=(j == 0), fill='#333')
    for j, t in enumerate([
            '· 五种对象 × 两种等待者，只要一个 wake_up_poll，不是十套通知代码',
            '· 再加一种等待者（比如 select），挂带自己 func 的项即可，驱动不改',
            '· 锁的位置：对象锁 → wq->lock → ep->lock（epoll）或 pwq->lock（poll）',
            '· Linux 一样分层：wait_queue_head、__wake_up 在 kernel/sched/wait.c，',
            '  epoll 的回调 ep_poll_callback、poll 的回调 pollwake，函数名相同']):
        s.text(rx, py + 290 + j * 19, t, size=10.5, fill='#333')
    return PH


def figure():
    s = Svg(W, 100)
    hy = 66
    s.rect(X1 - 6, hy, 412, 34, fill=WF, stroke=WC, sw=1.4)
    s.text(X1 + 4, hy + 22, 'W：epollweb 进程（CPU0）', size=13, bold=True, fill=WC)
    s.rect(XS - 4, hy, 774, 34, fill=EPF, stroke=EPC, sw=1.2)
    s.text(XS + 6, hy + 22, '这一步之后：ep->mtx、就绪链表、红黑树、TCP 连接和它的等待队列', size=12.5,
           bold=True, fill=EPC)
    s.rect(X2 - 6, hy, 404, 34, fill=KF, stroke=KC, sw=1.4)
    s.text(X2 + 4, hy + 22, 'K：Wi-Fi 收包线程 brcmf0_wq（CPU1）', size=13, bold=True, fill=KC)
    s.text(XN, hy + 22, '说明', size=13, bold=True, fill='#333')

    st = {'w': 'run', 'k': 'idle'}
    rows = []
    y = hy + 46
    for si, (title, notes, events) in enumerate(STEPS):
        top = y
        extra = 22 if SNAPS[si].get('wake') else 0
        need = max(HEAD + len(events) * ROW + 8, HEAD + len(notes) * 17 + 10, SH + 10 + extra)
        bg = '#f3f5f8' if si % 2 == 0 else '#ffffff'
        s.add(f'<rect x="14" y="{top}" width="{W - 28}" height="{need}" fill="{bg}"/>')
        k_first = events[0][0] == K2
        s.text(X2T if k_first else X1T, top + 18, title, size=12.5, bold=True, fill='#222')
        rows.append((top, top + HEAD, dict(st)))
        for i, t in enumerate(notes):
            s.text(XN, top + 18 + i * 17, t, size=11, fill='#333')
        snapshot(s, XS, top + 4, SNAPS[si])
        yy = top + HEAD
        for side, text, ch in events:
            st.update(ch)
            rows.append((yy, yy + ROW, dict(st)))
            s.text(X1T if side == W1 else X2T, yy + 14, text, size=10.8, mono=True,
                   fill='#1d3557' if side == W1 else '#4a235a')
            yy += ROW
        rows.append((yy, top + need, dict(st)))
        y = top + need

    def runs(key):
        out = []
        for y0, y1, snap in rows:
            v = snap[key]
            if out and out[-1][2] == v and abs(out[-1][1] - y0) < 0.5:
                out[-1][1] = y1
            else:
                out.append([y0, y1, v])
        return out

    for key, x in (('w', X1), ('k', X2)):
        for y0, y1, v in runs(key):
            col, label = PSTATE[v]
            s.add(f'<rect x="{x - 6}" y="{y0}" width="12" height="{y1 - y0}" fill="{col}"/>')
            if y1 - y0 >= 60 and v not in ('run', 'idle'):
                cx, cy = x, (y0 + y1) / 2
                tc = '#fff' if v in ('mtx', 'rx') else '#333'
                s.add(f'<text x="{cx}" y="{cy}" font-family="PingFang SC, sans-serif" '
                      f'font-size="10" fill="{tc}" font-weight="bold" text-anchor="middle" '
                      f'dominant-baseline="middle" transform="rotate(-90 {cx} {cy})">{label}</text>')

    # per-step table
    y += 14
    s.rect(14, y, W - 28, 112, fill='#fff', stroke='#999', rx=6)
    s.text(28, y + 24, '按步骤看', size=13, bold=True)
    seq = [
        ('红黑树', ['lfd', 'lfd', 'lfd', 'lfd', 'lfd c1', 'lfd c1', 'lfd c1', 'lfd c1 c2 c3',
                  'lfd c2 c3']),
        ('rdllist', ['lfd', '', 'lfd', 'lfd', 'lfd c1', '', 'c1 lfd', 'c1 lfd c2 c3', 'c3']),
        ('W', [SNAPS[i]['w'] for i in range(9)]),
    ]
    cx0, cw = 120, 104
    for j in range(9):
        s.text(cx0 + j * cw + cw / 2, y + 46, CIRC[j] + ' 之后', size=10.5, anchor='middle',
               fill='#555')
    for i, (name, vals) in enumerate(seq):
        ry = y + 52 + i * 19
        s.text(28, ry + 13, name, size=11, bold=True, mono=(i == 1))
        for j, v in enumerate(vals):
            if i == 2:
                fill = PSTATE[v][0]
                label = W_STATE[v][0]
                s.rect(cx0 + j * cw + 2, ry, cw - 4, 16, fill=fill, stroke='#bbb', rx=3)
                s.text(cx0 + j * cw + cw / 2, ry + 12, label, size=10, anchor='middle')
                continue
            fill, stroke = (('#e8f5ec', TREE) if i == 0 else ('#fff3cd', READY)) if v else \
                ('#fff', '#ccc')
            s.rect(cx0 + j * cw + 2, ry, cw - 4, 16, fill=fill, stroke=stroke, rx=3)
            s.text(cx0 + j * cw + cw / 2, ry + 12, v or '空', size=10, mono=bool(v),
                   anchor='middle', fill='#333' if v else '#999')
    tx = cx0 + 9 * cw + 18
    s.text(tx, y + 64, '树里是“在监视谁”，只有 epoll_ctl 改它；树里每一项', size=11, fill='#333')
    s.text(tx, y + 82, '都把 wait 项挂在连接的 tcp_pollwq[i] 上（右框第三格）。链表里是', size=11, fill='#333')
    s.text(tx, y + 100, '“可能就绪、该去问一下的”：K 经 wake_up_poll 放，W 取。', size=11,
           fill='#333')

    # one epitem, its three hooks, and where the tree is searched
    y += 126
    y += epitem_panel(s, y) + 14
    y += layer_panel(s, y) + 14

    # answers
    box_h = 262
    s.rect(14, y, W - 28, box_h, fill='#fff', stroke='#999', rx=6)
    s.text(28, y + 22, '图例', size=12.5, bold=True)
    lx = 70
    for k in ('run', 'mtx', 'sleep', 'ready', 'rx', 'idle'):
        col, label = PSTATE[k]
        s.add(f'<rect x="{lx}" y="{y + 11}" width="12" height="14" fill="{col}"/>')
        s.text(lx + 17, y + 22, label, size=11)
        lx += 34 + len(label) * 11
    s.add(f'<rect x="{lx}" y="{y + 11}" width="26" height="14" fill="#fff3cd" stroke="{READY}"/>')
    s.text(lx + 32, y + 22, '就绪链表里的 epitem', size=11)
    lx += 170
    s.add(f'<circle cx="{lx + 7}" cy="{y + 18}" r="7" fill="#222"/>')
    s.add(f'<circle cx="{lx + 25}" cy="{y + 18}" r="7" fill="{RED}"/>')
    s.text(lx + 38, y + 22, '红黑树的黑 / 红节点', size=11)
    lx += 160
    s.rect(lx, y + 11, 26, 14, fill=EPF, stroke=EPC, rx=3)
    s.text(lx + 32, y + 22, '挂在 tcp_pollwq[i] 上的 epitem', size=11)
    lx += 210
    s.rect(lx, y + 11, 26, 14, fill='#dbe9fb', stroke=HASH, sw=2, rx=3)
    s.text(lx + 32, y + 22, '这一步 K 经 wake_up_poll 调了它的 ep_poll_callback', size=11)
    pts = [
        ('用的是哪个 mutex', '内核 mutex：struct epoll 里的 ep->mtx（kernel/core/mutex.c，epollinit 里 '
                          'mutex_init）。和用户态 ksync 无关；epollweb 是单线程，用户态不加任何锁。'),
        ('锁的分工', 'ep->mtx（mutex）管红黑树、epitem 字段、wait 项挂没挂上，epoll_wait 调 .poll、copyout '
                  '时一直拿着；ep->lock（spinlock）管 rdllist、nready，W 睡在它上面；每个等待队列有自己的 '
                  'spinlock；ep_file_lock 只管 close 时按 file 找 epitem 的 hash。'),
        ('为什么树用 mutex', '拿着它要做会睡或很慢的事：kmalloc、调文件的 .poll（里面还要拿 c->lock）、'
                         'copyout（可能缺页）。收包线程只碰 spinlock：c->lock → 队列锁 → ep->lock，'
                         '所以永远不用等 epoll_wait。'),
        ('和文件 .poll 的关系', 'f_op->poll(f, events, pt) 有两种用法：ADD 时 pt 非 0，poll_wait 把 epitem 的 '
                             'wait 项挂到文件自己的等待队列（socket 是 tcp_pollwq[i]，pipe、pty、evdev、'
                             'epoll 各有一个）；epoll_wait 时 pt = 0，只问现状。'),
        ('ADD 登记，事件推送', '文件状态变了，拥有队列的一方只调 wake_up_poll，不知道谁在等；队列项的函数 '
                           'ep_poll_callback 把 epitem 放进 rdllist、wakeup(ep)。不扫描红黑树，也没有'
                           '事件源 hash。'),
        ('和 Linux 比', '和 Linux fs/eventpoll.c 同构：poll_table、ep_ptable_queue_proc、ep_poll_callback、'
                     'wake_up_poll 都同名。没做的：EPOLLEXCLUSIVE、EPOLLONESHOT；被另一个 epoll 监视的 '
                     'epoll 不挂队列。'),
        ('哪里会阻塞', '整个服务器只在 ② ⑥ ⑨ 的 sleep(ep, &ep->lock) 上睡；accept、read、write 都是非阻塞的。'
                    'K 从来不睡在 epoll 上。'),
    ]
    for i, (h, t) in enumerate(pts):
        yy = y + 50 + i * 30
        s.text(28, yy, h, size=11.5, bold=True, fill=EPC)
        s.text(178, yy, t, size=11.5, fill='#333')
    s.h = y + box_h + 10

    o = Svg(W + CW, s.h)
    o.text(20, 30, 'epollweb 和三个客户连接：W 用 epoll_ctl 把 epitem 挂到连接的等待队列、用 epoll_wait 取'
           '就绪链表；K 收包后 wake_up_poll，回调把 epitem 放进链表、叫醒 W', size=17, bold=True)
    o.text(20, 50, 'user/epollweb.c、kernel/fs/epoll.c、kernel/fs/poll.c、kernel/net/net.c；'
           '画法同 mutex-two-procs.svg；'
           'C1、C2、C3 是外面的三个 HTTP 客户', size=11.5, fill='#555')
    source_column(o, 66, s.h - 14)
    o.add(f'<g transform="translate({CW},0)">')
    o.out.extend(s.out)
    o.add('</g>')
    return o.render().replace(f'width="{o.w}" height="{o.h}">',
                              f'width="100%" style="max-width:{o.w}px">', 1).replace(
        '<svg xmlns=', '<svg xml:space="preserve" xmlns=', 1)


def main():
    path = os.path.join(IMG, 'epoll-webserver-flow.svg')
    with open(path, 'w', encoding='utf-8') as f:
        f.write(figure())
    print('wrote', os.path.relpath(path, os.path.dirname(IMG)))


if __name__ == '__main__':
    main()
