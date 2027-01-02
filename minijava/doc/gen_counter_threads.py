#!/usr/bin/env python3
# 生成 counter-threads.svg：Counter.java 在 mjvm 上运行时，几个线程怎样通过堆里的对象互相影响（SMIL 动画）。
# 用法：gen_counter_threads.py 输出文件 [静态显示第几步，从 0 数]
import copy, re, sys

STEP_SEC = 5
FALLBACK = 11          # 不支持动画的查看器显示这一步（两个线程都写回 1）

ANN = {'#19': 'racy', '#25': 'safe', '#28': 'blockSafe', '#15': 'lock', '#22': 'vol'}
def seven(ref):
    return [(0, 'aload_0'), (1, 'aload_0'), (2, 'getfield ' + ref), (5, 'iconst_1'), (6, 'iadd'), (7, 'putfield ' + ref), (10, 'return')]
CODE = {
    'incRacy': seven('#19'), 'incVolatile': seven('#22'), 'incSafe': seven('#25'),
    'incBlock': [(0, 'aload_0'), (1, 'getfield #15'), (4, 'dup'), (5, 'astore_1'), (6, 'monitorenter'), (7, 'aload_0'),
                 (8, 'aload_0'), (9, 'getfield #28'), (12, 'iconst_1'), (13, 'iadd'), (14, 'putfield #28'),
                 (17, 'aload_1'), (18, 'monitorexit'), (19, 'goto 27'), (27, 'return')],
}
NEXT = {
    'main': {16: 'aload_3', 22: 'getstatic #30', 228: 'aload_3', 234: 'getstatic #30', 290: 'return'},
    'phase': {35: 'iconst_0', 52: 'iinc 5, 1', 75: 'iinc 6, 1', 97: 'return'},
    'run': {0: 'aload_0', 21: 'invokevirtual #28', 24: 'aload_0', 28: 'invokevirtual #31', 31: 'iinc 1, 1',
            54: 'invokevirtual #34', 57: 'aload_0', 61: 'invokevirtual #37', 64: 'iinc 2, 1', 70: 'return'},
}
for k, v in CODE.items(): NEXT[k] = dict(v)
M = {
    'main': dict(name='Counter.main', labels=['1 n', '2 expected', '3 c'], nstack=0, cw=70),
    'phase': dict(name='Counter.phase', labels=['0 c', '1 n', '2 locked', '3 ws'], nstack=0, cw=52),
    'run': dict(name='Worker.run', labels=['0 this', '1 i', '2 i'], nstack=0, cw=70),
    'incRacy': dict(name='Counts.incRacy', labels=['0 this'], nstack=3, cw=70),
    'incVolatile': dict(name='Counts.incVolatile', labels=['0 this'], nstack=3, cw=70),
    'incSafe': dict(name='Counts.incSafe', labels=['0 this'], nstack=3, cw=70),
    'incBlock': dict(name='Counts.incBlock', labels=['0 this', '1 锁对象'], nstack=3, cw=70),
}
LISTED = ['incRacy', 'incSafe', 'incBlock']
OUT = ['4 threads x 20000 increments, expected 80000',
       'racy             = 29622   <-- lost 50378 updates',
       'volatile         = 40221   <-- lost 39779 (volatile is not atomic)',
       'synchronized m() = 80000',
       'synchronized {}  = 80000']

# ------------------------------------------------------------------ 每一步的状态
steps = []
S = dict(counts=None, lo=0, workers=[], mon=None, th=dict(m=None, a=None, b=None), nout=0, cur=[])
def T_(slot): return S['th'][slot]
def top(slot): return S['th'][slot]['frames'][-1]
def snap(grp, who, title, text, cur=()):
    S['cur'] = list(cur)
    steps.append(dict(grp=grp, who=who, title=title, text=text, s=copy.deepcopy(S)))
def frame(m, pc, L, K=None): return dict(m=m, pc=pc, L=list(L), K=list(K or []))
def thread(name, tid, frames): return dict(name=name, tid=tid, state='运行', frames=frames, native=None, gone=False)
def worker(name, locked): return dict(name=name, tid=None, lw=0, alive=None, locked=locked)

# --- 准备
S['th']['m'] = thread('main', 1, [frame('main', 16, [20000, 80000, 'counts'])])
S['counts'] = dict(lw=0, racy=0, vol=0, safe=0, blockSafe=0)
snap('prep', 'main', 'new Counts()',
     '主线程执行 <code>main</code> 的前几句。它在堆里建了一个 Counts 对象：四个计数的字段都是 0，第五个字段 <code>lock</code> 指着另一个空的 Object 对象。这个 Counts 对象就是后面所有线程共用的那一份数据。')
top('m')['pc'] = 22
S['th']['m']['frames'].append(frame('phase', 35, ['counts', 20000, 'false', 'ws']))
S['workers'] = [worker('Thread-0', False), worker('Thread-1', False)]
snap('prep', 'main', 'phase(c, n, false)',
     '<code>main</code> 调用 <code>phase</code>，<code>phase</code> 建了四个 Worker 对象（图上只画前两个）。Worker 继承 Thread，这时它们只是堆里的普通对象，字段 <code>c</code> 都指着同一个 Counts 对象，还没有对应的线程在跑。')
def start(slot, i, name, tid, pc_run):
    w = S['workers'][i]; w['tid'] = tid; w['alive'] = 1
    S['th'][slot] = thread(name, tid, [frame('run', pc_run, ['w', None, None])])
    top('m')['pc'] = 52
start('a', 0, 'Thread-0', 2, 0)
snap('prep', 'main', 'ws[0].start()',
     '<code>start</code> 是 C 函数 <code>n_thread_start</code>。它新建一个线程结构（编号 T2），用 <code>vm_alloc</code> 分出 512 KiB 当作新线程的栈，再请内核开一个线程，从 <code>thread_main</code> 开始执行，去调用这个 Worker 的 <code>run</code>。新线程有自己的栈和自己的 pc。')
start('b', 1, 'Thread-1', 3, 0)
snap('prep', 'main', 'ws[1].start()',
     '第二个 Worker 同样启动，得到线程 T3 和另一块 512 KiB 的栈。程序里一共启动了四个线程，后两个和这两个做的事完全一样，图上不画。现在几个线程同时在跑，它们的栈互不相干，能同时看到的只有堆和方法区。')
S['workers'][0]['lw'] = 'mon'; S['mon'] = dict(of='Thread-0', owner=None, entry=[], wait=['main'])
top('m')['pc'] = 75
S['th']['m']['state'] = '睡着'
S['th']['m']['native'] = ['join_thread', '在 Thread-0 对象上 wait', '进了它的等待队列', 'park：睡在自己的信号量上']
top('a')['pc'] = 54; top('a')['L'][2] = 0
top('b')['pc'] = 54; top('b')['L'][2] = 0
snap('prep', 'main', 'ws[0].join()',
     '主线程要等 Thread-0 结束。<code>join</code> 先锁住 Thread-0 这个对象，看到线程还活着，就在这个对象上 <code>wait</code>：对象的锁字换成一个指向 ObjectMonitor 的指针，主线程把自己排进它的等待队列，放开锁，然后睡着。两个 Worker 这时已经进了循环，<code>i</code> 是 0。')

# --- 第一阶段：不加锁
def enter(slot, m, ret_pc):
    top(slot)['pc'] = ret_pc
    S['th'][slot]['frames'].append(frame(m, 0, ['counts']))
enter('a', 'incRacy', 57); top('a')['K'] = ['counts', 'counts']; top('a')['pc'] = 2
snap('p1', 'Thread-0', 'invokevirtual incRacy；aload_0；aload_0',
     'Thread-0 调用 <code>c.incRacy()</code>，它的栈上多了一帧。<code>racy = racy + 1</code> 被编成六条指令，头两条把 <code>this</code> 压栈两次：一份给读字段用，一份留给写字段用。',
     [('incRacy', 0), ('incRacy', 1)])
top('a')['K'] = ['counts', 0]; top('a')['pc'] = 5
snap('p1', 'Thread-0', 'getfield #19',
     'Thread-0 从堆里读出 <code>racy</code> 的值 0，放到自己的操作数栈上。从这一刻起，这个 0 只是它自己栈上的一份拷贝，堆里的值再怎么变它都不知道。',
     [('incRacy', 2)])
enter('b', 'incRacy', 57); top('b')['K'] = ['counts', 0]; top('b')['pc'] = 5
snap('p1', 'Thread-1', 'invokevirtual incRacy；aload_0；aload_0；getfield #19',
     'Thread-1 在另一个 CPU 上也走到了这里。Thread-0 还没有把结果写回去，所以 Thread-1 读到的也是 0。两个线程执行的是方法区里同一段字节码，但各有各的 pc 和操作数栈。',
     [('incRacy', 0), ('incRacy', 1), ('incRacy', 2)])
top('a')['K'] = ['counts', 1]; top('a')['pc'] = 7
snap('p1', 'Thread-0', 'iconst_1；iadd',
     'Thread-0 在自己的栈上算出 0 + 1 = 1。', [('incRacy', 5), ('incRacy', 6)])
top('b')['K'] = ['counts', 1]; top('b')['pc'] = 7
snap('p1', 'Thread-1', 'iconst_1；iadd',
     'Thread-1 也在自己的栈上算出 0 + 1 = 1。', [('incRacy', 5), ('incRacy', 6)])
top('a')['K'] = []; top('a')['pc'] = 10; S['counts']['racy'] = 1
snap('p1', 'Thread-0', 'putfield #19',
     'Thread-0 把 1 写回堆里，<code>racy</code> 变成 1。', [('incRacy', 7)])
top('b')['K'] = []; top('b')['pc'] = 10; S['counts']['racy'] = '1 '
snap('p1', 'Thread-1', 'putfield #19',
     'Thread-1 也把 1 写回去，盖住了刚才那个 1。两个线程各加了一次，<code>racy</code> 却只从 0 变成 1，有一次加一丢了。原因是“读、加一、写回”是三步，另一个线程可以插在中间。', [('incRacy', 7)])
S['counts']['racy'] = 1
for sl in 'ab':
    S['th'][sl]['frames'].pop(); top(sl)['pc'] = 64
    S['th'][sl]['frames'].append(frame('incVolatile', 10, ['counts']))
S['counts']['vol'] = 1
snap('p1', '两个 Worker', 'incVolatile：同样的七条指令',
     '接着两个线程都调用 <code>incVolatile</code>。字段 <code>vol</code> 带 <code>volatile</code>，mjvm 读它和写它时用带顺序保证的原子指令，保证一次写入马上能被别的线程读到。但它管的只是单独的一次读或一次写，“读、加一、写回”之间照样能被插入，所以这里同样只加了 1。')
S['counts']['racy'] = 29622; S['counts']['vol'] = 40221
S['th']['a']['frames'] = []; S['th']['a']['native'] = ['thread_finish', '锁住 Thread-0 对象', 'alive = 0', 'notifyAll：叫醒等它的线程']
S['workers'][0]['alive'] = 0
S['mon'] = dict(of='Thread-0', owner='Thread-0', entry=['main'], wait=[])
S['th']['b']['frames'] = [frame('run', 70, ['w', None, 20000])]
S['th']['m']['native'] = ['join_thread', '被 notifyAll 挪到入口队列', '还睡着，等 Thread-0 放锁']
snap('p1', 'Thread-0', '循环结束，run 返回，thread_finish',
     '四个线程各自循环了 20000 次。实际跑的这一次，<code>racy</code> 最后是 29622，<code>vol</code> 是 40221，都远不到 80000。Thread-0 的 <code>run</code> 返回后，虚拟机替它做收尾：锁住 Thread-0 对象，把 <code>alive</code> 改成 0，再 <code>notifyAll</code>，把主线程从等待队列挪到入口队列。')
S['th']['a']['native'] = None; S['th']['a']['gone'] = True; S['th']['a']['state'] = '已结束'
S['th']['b']['frames'] = []; S['th']['b']['gone'] = True; S['th']['b']['state'] = '已结束'
S['workers'][1]['alive'] = 0
S['mon'] = dict(of='Thread-0', owner='main', entry=[], wait=[])
S['th']['m']['state'] = '运行'
S['th']['m']['native'] = ['join_thread', '被 unpark 叫醒', '重新拿到 Thread-0 的监视器', '看到 alive 是 0，不再等']
snap('p1', 'Thread-0', 'monitor_exit，unpark(main)',
     'Thread-0 放开锁时，把监视器直接交给入口队列里的主线程，再用 <code>unpark</code> 拨一下主线程的信号量，然后自己结束。主线程醒来，发现 Thread-0 已经不在了。线程之间“等你做完”的通知，就是靠这个对象的等待队列和信号量传过去的。Thread-1 这时也结束了。')
S['th']['m']['native'] = None; S['th']['m']['frames'].pop(); top('m')['pc'] = 228
S['mon'] = dict(of='Thread-0', owner=None, entry=[], wait=[])
S['nout'] = 3
snap('p1', 'main', 'join 返回，phase 返回，println',
     '主线程接着对 Thread-1 调用 <code>join</code>。Thread-1 已经结束，<code>alive</code> 是 0，所以这次不用等，马上返回。<code>phase</code> 返回后，<code>main</code> 读出两个计数并打印：不加锁的两种写法都丢了一大半的更新。')

# --- 第二阶段：加锁
S['th']['m']['frames'].append(frame('phase', 75, ['counts', 20000, 'true', 'ws']))
top('m')  # phase
S['th']['m']['frames'][0]['pc'] = 234
S['workers'] = [worker('Thread-4', True), worker('Thread-5', True)]
S['workers'][0].update(tid=6, alive=1, lw='mon'); S['workers'][1].update(tid=7, alive=1)
S['mon'] = dict(of='Thread-4', owner=None, entry=[], wait=['main'])
S['th']['a'] = thread('Thread-4', 6, [frame('run', 21, ['w', 0, None])])
S['th']['b'] = thread('Thread-5', 7, [frame('run', 21, ['w', 0, None])])
S['th']['m']['state'] = '睡着'
S['th']['m']['native'] = ['join_thread', '在 Thread-4 对象上 wait', '进了它的等待队列', 'park：睡在自己的信号量上']
snap('p2', 'main', 'phase(c, n, true)',
     '第二次调用 <code>phase</code>，这次 <code>locked</code> 是 true。过程和刚才一样：新建四个 Worker（名字是 Thread-4 到 Thread-7，线程编号 T6 到 T9），逐个 <code>start</code>，然后主线程在 Thread-4 对象上等。第一阶段的 Worker 对象还留在堆里，图上不再画。')
enter('a', 'incSafe', 24); S['counts']['lw'] = ('thin', 6)
snap('p2', 'Thread-4', 'invokevirtual incSafe → monitor_enter',
     '<code>incSafe</code> 带 <code>synchronized</code>，class 文件里只是方法上多一个标志。<code>invoke</code> 看到这个标志，在执行第一条指令之前先去锁 <code>this</code>：用一次原子的“比较并交换”，在锁字还是 0 的时候把它改成“T6 拿着，1 层”。这叫轻量锁，整个过程只是一条原子指令。')
enter('b', 'incSafe', 24)
S['th']['b']['state'] = '转圈等锁'
S['th']['b']['native'] = ['monitor_enter', '锁字是 T6 的轻量锁', '重读锁字，最多 64 次', '8 次以后每次让出 CPU']
snap('p2', 'Thread-5', 'invokevirtual incSafe → monitor_enter',
     'Thread-5 也要进 <code>incSafe</code>。它读到锁字不是 0，而且上面写的线程号不是自己，比较并交换不会成功，所以它的第一条指令没法开始。它先不睡，在 <code>monitor_enter</code> 里转圈，一遍遍重读锁字，等 Thread-4 放手。')
top('a')['K'] = ['counts', 0]; top('a')['pc'] = 5
snap('p2', 'Thread-4', 'aload_0；aload_0；getfield #25',
     'Thread-4 拿着锁，读出 <code>safe</code> 的值 0。和刚才不同的是，这段时间里 Thread-5 进不来，没有别人能读到这个还没更新的 0。',
     [('incSafe', 0), ('incSafe', 1), ('incSafe', 2)])
top('a')['K'] = []; top('a')['pc'] = 10; S['counts']['safe'] = 1
snap('p2', 'Thread-4', 'iconst_1；iadd；putfield #25',
     'Thread-4 算出 1 并写回堆里，<code>safe</code> 变成 1。', [('incSafe', 5), ('incSafe', 6), ('incSafe', 7)])
S['th']['a']['frames'].pop(); S['counts']['lw'] = 0
snap('p2', 'Thread-4', 'return → monitor_exit',
     '<code>incSafe</code> 返回。<code>invoke</code> 在退出前替它解锁：把锁字改回 0。改回 0 的那条指令同时保证，Thread-4 在锁里写的东西，后面拿到锁的线程一定看得到。', [('incSafe', 10)])
S['counts']['lw'] = ('thin', 7); S['th']['b']['state'] = '运行'; S['th']['b']['native'] = None
snap('p2', 'Thread-5', 'monitor_enter 成功',
     'Thread-5 下一次重读时看到锁字是 0，比较并交换成功，锁字变成“T7 拿着，1 层”。它没有睡过，只是多转了几圈。')
top('b')['K'] = ['counts', 1]; top('b')['pc'] = 5
snap('p2', 'Thread-5', 'aload_0；aload_0；getfield #25',
     'Thread-5 读 <code>safe</code>，读到的是 Thread-4 写好的 1，而不是旧的 0。锁把“读、加一、写回”这三步变成了别人插不进来的一整段。',
     [('incSafe', 0), ('incSafe', 1), ('incSafe', 2)])
S['th']['b']['frames'].pop(); S['counts']['safe'] = 2; S['counts']['lw'] = 0
snap('p2', 'Thread-5', 'iconst_1；iadd；putfield #25；return',
     'Thread-5 写回 2，返回，锁字又回到 0。两个线程各加一次，<code>safe</code> 从 0 变成 2，一次也没丢。',
     [('incSafe', 5), ('incSafe', 6), ('incSafe', 7), ('incSafe', 10)])
top('a')['pc'] = 31
S['th']['a']['frames'].append(frame('incBlock', 7, ['counts', 'lockobj']))
S['lo'] = ('thin', 6)
snap('p2', 'Thread-4', 'invokevirtual incBlock；…；monitorenter',
     '<code>incBlock</code> 里写的是 <code>synchronized (lock) { … }</code>。这次加锁和解锁是字节码里明写的两条指令 <code>monitorenter</code> 和 <code>monitorexit</code>，锁的也不是 Counts 对象，而是字段 <code>lock</code> 指着的那个 Object。做法完全一样：把那个对象的锁字从 0 改成“T6 拿着”。',
     [('incBlock', 0), ('incBlock', 1), ('incBlock', 4), ('incBlock', 5), ('incBlock', 6)])
S['th']['a']['frames'].pop(); S['lo'] = 0; S['counts']['blockSafe'] = 2
top('b')['pc'] = 31
snap('p2', '两个 Worker', 'incBlock 做完',
     'Thread-4 在锁里把 <code>blockSafe</code> 加一，<code>monitorexit</code> 把锁字改回 0；Thread-5 随后做同样的事。<code>blockSafe</code> 也是 2。字节码 22 到 26 是出异常时走的路，保证那时也会解锁。',
     [('incBlock', 14), ('incBlock', 18)])
S['counts']['safe'] = 80000; S['counts']['blockSafe'] = 80000
for sl in 'ab':
    S['th'][sl]['frames'] = []; S['th'][sl]['gone'] = True; S['th'][sl]['state'] = '已结束'
for w in S['workers']: w['alive'] = 0
S['mon'] = dict(of='Thread-4', owner=None, entry=[], wait=[])
S['th']['m']['state'] = '运行'; S['th']['m']['native'] = None
S['th']['m']['frames'].pop(); S['th']['m']['frames'][0]['pc'] = 290; S['nout'] = 5
snap('p2', 'main', '循环结束，join 返回，println',
     '四个线程各循环 20000 次后，两个计数都正好是 80000。线程结束时照样 <code>notifyAll</code> 叫醒主线程。实际跑的这一次，线程有 17522 回碰到锁被别人拿着，都是转几圈就等到了，Counts 的锁一次也没有升级成 ObjectMonitor；五次升级全是 <code>join</code> 里的 <code>wait</code> 引起的。')
S['th']['m']['frames'] = []; S['th']['m']['gone'] = True; S['th']['m']['state'] = '已结束'
snap('p2', 'main', 'return',
     '<code>main</code> 返回，主线程结束，进程退出。')

def flat(s):
    o = {}
    c = s['counts']
    for k in ('lw', 'racy', 'vol', 'safe', 'blockSafe'): o['c.' + k] = str(c[k]) if c else ''
    o['lo'] = str(s['lo'])
    for i in range(2):
        w = s['workers'][i] if i < len(s['workers']) else None
        for k in ('name', 'tid', 'lw', 'alive'): o['w%d.%s' % (i, k)] = str(w[k]) if w else ''
    m = s['mon']
    for k in ('of', 'owner', 'entry', 'wait'): o['mon.' + k] = str(m[k]) if m else ''
    for sl in 'mab':
        t = s['th'][sl]
        o[sl + '.name'] = t['name'] if t else ''
        o[sl + '.state'] = t['state'] if t else ''
        o[sl + '.native'] = '|'.join(t['native']) if t and t['native'] else ''
        for mk, mm in M.items():
            f = next((x for x in t['frames'] if x['m'] == mk), None) if t else None
            o['%s.f.%s' % (sl, mk)] = bool(f)
            o['%s.f.%s.pc' % (sl, mk)] = f['pc'] if f else ''
            for i in range(len(mm['labels'])): o['%s.f.%s.l%d' % (sl, mk, i)] = str(f['L'][i]) if f and i < len(f['L']) else ''
            for i in range(mm['nstack']): o['%s.f.%s.s%d' % (sl, mk, i)] = str(f['K'][i]) if f and i < len(f['K']) else ''
    o['nout'] = s['nout']
    return o
def changed(i):
    if i == 0: return set()
    a, b = flat(steps[i - 1]['s']), flat(steps[i]['s'])
    return {k for k in b if a[k] != b[k]}

# ------------------------------------------------------------------ 画图用的小函数
def esc(t): return str(t).replace('&', '&amp;').replace('<', '&lt;').replace('>', '&gt;')
def T(x, y, cls, txt, anchor=None):
    a = ' text-anchor="%s"' % anchor if anchor else ''
    return '<text x="%g" y="%g" class="%s"%s xml:space="preserve">%s</text>' % (x, y, cls, a, esc(txt))
def R(x, y, w, h, cls, rx=6):
    return '<rect x="%g" y="%g" width="%g" height="%g" rx="%g" class="%s"/>' % (x, y, w, h, rx, cls)

CLOSE = '，。；：、）”'
def is_wide(ch): return ord(ch) > 0x2E7F or ch in '“”…'
def chw(ch, fs, mono):
    if is_wide(ch): return fs
    if ch in '→▶▷': return fs * 0.95
    return fs * (0.61 if mono else 0.56)
def parse(html):
    out = []
    for i, part in enumerate(re.split(r'</?code>', html)):
        out += [(ch, i % 2 == 1) for ch in part]
    return out
def text_w(html, fs): return sum(chw(c, fs, m) for c, m in parse(html))
def wrap(html, fs, maxw):
    cur, lines = [], []
    def width(seq): return sum(chw(c, fs, m) for c, m in seq)
    for tok in parse(html):
        cur.append(tok)
        if width(cur) > maxw:
            p = None
            for k in range(len(cur) - 2, 0, -1):
                a, b = cur[k][0], cur[k + 1][0]
                if (is_wide(a) or a == ' ' or is_wide(b)) and b not in CLOSE and a not in '（“':
                    p = k; break
            if p is None: p = len(cur) - 2
            lines.append(cur[:p + 1]); cur = cur[p + 1:]
            while cur and cur[0][0] == ' ': cur.pop(0)
    if cur: lines.append(cur)
    return lines
def rich(x, y, cls, seq):
    out, run, mono = [], '', None
    def flush():
        if run: out.append('<tspan class="cm">%s</tspan>' % esc(run) if mono else esc(run))
    for ch, m in seq:
        if m != mono: flush(); run, mono = '', m
        run += ch
    flush()
    return '<text x="%g" y="%g" class="%s" xml:space="preserve">%s</text>' % (x, y, cls, ''.join(out))

def val(x):
    if x == 'counts': return '→Counts', 'ref'
    if x == 'lockobj': return '→Object', 'ref'
    if x == 'w': return '→Worker', 'ref'
    if x == 'ws': return '→数组', 'ref'
    return str(x).strip(), 'm'
def lwtext(lw):
    if lw == 0: return '0', '没有上锁'
    if lw == 'mon': return '→ObjectMonitor', '重量锁'
    return '0x%d00000005' % lw[1], '轻量锁，T%d 拿着' % lw[1]

# ------------------------------------------------------------------ 版面
W = 1400
SY0 = 222; SH = 128                       # “刚执行了什么”
AY = SY0 + SH + 30; AH = 656
BY = AY + 56
MA = (20, 250); HP = (280, 330)
TH = dict(m=(620, 246), a=(877, 246), b=(1134, 246))
TCLS = dict(m='t', a='b', b='p')
MY = AY + AH + 14
H = MY + 124 + 50
CBX, CBW = MA[0] + 10, MA[1] - 20
HX, HW = HP[0] + 10, HP[1] - 20

code_y = {}; head_y = {}
y = BY + 16
for mk in LISTED:
    head_y[mk] = y; y += 15
    for pc, ins in CODE[mk]:
        code_y[(mk, pc)] = y; y += 14.5
    if mk == 'incRacy': y += 32
    elif mk == 'incSafe': y += 18
    else: y += 4
CODE_END = y

st = []
st.append(R(0, 0, W, H, 'bg', 0))
st.append(T(14, 34, 'k', 'Counter 运行时，几个线程怎样通过堆里的同一个对象互相影响'))
st.append(T(14, 58, 's', '例子是 Counter.java：四个线程各把同一个 Counts 对象里的计数加 20000 次，先不加锁，再加锁。下面是 mjvm 执行它的过程，图上只画主线程和其中两个线程。'))
st.append(R(20, 72, 1360, 76, 'bx', 8))
st.append(T(34, 94, 't', '动画在放什么'))
st.append(T(34, 114, 'a', '每 %d 秒走一步，一共 %d 步，一遍约 %d 秒，循环播放。每一步画的是这几条指令执行完之后的样子；橙色是这一步变了的东西。蓝色和紫色的小标签标出两个线程各自的 pc 指着哪条指令。'
            % (STEP_SEC, len(steps), STEP_SEC * len(steps))))
st.append(T(34, 133, 'a', '线程是真的同时在跑，图上的先后只是其中一种可能的顺序。计数从 0 开始的那几步跟的是循环的第一轮；两个阶段结束时的数字和屏幕输出，是在开发机上实际跑一次得到的。'))

PX, PW, PG, PYY = 40, 41, 4.6, 186
def px(i): return PX + i * (PW + PG)
GN = dict(prep='准备：建对象，启动线程', p1='第一阶段：不加锁，更新丢了', p2='第二阶段：加锁，一次不丢')
runs = []
for i, s_ in enumerate(steps):
    if runs and runs[-1][0] == s_['grp']: runs[-1][2] = i
    else: runs.append([s_['grp'], i, i])
for g_, a_, b_ in runs:
    x1, x2 = px(a_), px(b_) + PW
    st.append('<path d="M%g 181V177H%gV181" class="brk"/>' % (x1 + 1, x2 - 1))
    st.append(T((x1 + x2) / 2, 172, 'n', GN[g_], 'middle'))
for i in range(len(steps)):
    st.append(R(px(i), PYY, PW, 22, 'pg', 4))
    st.append(T(px(i) + PW / 2, PYY + 15.5, 'n', i + 1, 'middle'))

st.append(R(20, SY0, 1360, SH, 'bx', 8))
st.append(R(20, SY0, 5, SH, 'bar', 2))
st.append(R(926, SY0 + 12, 440, SH - 24, 'tm', 6))
st.append(T(938, SY0 + 31, 'tt', '$ mjvm -cp out Counter'))

st.append(T(20, AY - 8, 's', '所有线程共用：方法区和堆'))
st.append(T(TH['m'][0], AY - 8, 's', '每个线程各有一份：自己的栈（帧一帧接一帧）和每一帧里的 pc；C 函数也压在这条栈上'))
st.append(R(MA[0], AY, MA[1], AH, 'ag', 10))
st.append(T(MA[0] + 12, AY + 26, 'h', '方法区'))
st.append(T(MA[0] + 12, AY + 44, 'n', 'Counts 的三个方法的字节码，只有一份'))
st.append(R(HP[0], AY, HP[1], AH, 'ag', 10))
st.append(T(HP[0] + 12, AY + 26, 'h', '堆'))
st.append(T(HP[0] + 12, AY + 44, 'n', '对象只有一份，哪个线程拿到地址都能读写'))

# 方法区：字节码
st.append(R(CBX, BY, CBW, CODE_END - BY + 4, 'bx'))
FLAG = dict(incRacy='', incSafe='synchronized', incBlock='')
for mk in LISTED:
    st.append(T(CBX + 34, head_y[mk], 'fm', 'Counts.' + mk))
    if FLAG[mk]: st.append(T(CBX + CBW - 8, head_y[mk], 'tgs', FLAG[mk], 'end'))
    for pc, ins in CODE[mk]:
        yy = code_y[(mk, pc)]
        st.append(T(CBX + 50, yy, 'md', pc, 'end'))
        st.append(T(CBX + 58, yy, 'm', ins))
        ref = ins.split()[-1]
        if ref in ANN: st.append(T(CBX + 58 + len(ins) * 6.95 + 8, yy, 'n', ANN[ref]))
yy = code_y[('incRacy', 10)]
st.append(T(CBX + 10, yy + 17, 'n', 'incVolatile 是同样的七条，字段换成 vol'))
yy = code_y[('incBlock', 27)]
st.append(T(CBX + 10, CODE_END + 22, 'n', 'Worker.run 是一个循环，每一轮调用两个方法：'))
st.append(T(CBX + 10, CODE_END + 37, 'n', '第一阶段 incRacy、incVolatile，'))
st.append(T(CBX + 10, CODE_END + 52, 'n', '第二阶段 incSafe、incBlock。'))

# 堆里不变的框和标题
CNT_Y = BY; CNT_H = 24 + 7 * 24 + 4
LO_Y = CNT_Y + CNT_H + 8; LO_H = 24 + 2 * 24 + 4
WK_Y = LO_Y + LO_H + 8; WK_H = 74
MON_Y = WK_Y + 2 * (WK_H + 6) + 2; MON_H = 84

# 线程之间靠什么通信
st.append(R(20, MY, 1360, 124, 'bx', 8))
st.append(T(34, MY + 21, 't', '线程之间靠什么通信'))
NOTES = [('共用的堆', '每个线程有自己的栈和 pc，别的线程看不到。要交换数据，只能读写堆里同一个对象的字段。不加保护时，“读、加一、写回”三步会互相覆盖；<code>volatile</code> 只保证单独一次读写的顺序和可见，管不了这三步。'),
         ('对象头里的锁字', '<code>synchronized</code> 用一次原子的比较并交换，把自己的线程号写进锁字；别的线程看到锁字不是 0 就进不去。拿不到时先转圈重试，转满 64 次才把锁升级成 ObjectMonitor，排进入口队列去睡。'),
         ('等待和通知', '<code>join</code> 就是在 Thread 对象上 <code>wait</code>：进等待队列，放开锁，睡在自己的信号量上。线程结束时虚拟机替它 <code>notifyAll</code>，把等的线程挪到入口队列，放锁时交出监视器并 <code>unpark</code> 它。')]
for j, (hd, tx) in enumerate(NOTES):
    x = 34 + j * 452
    st.append(T(x, MY + 42, 'tg', '%d　%s' % (j + 1, hd)))
    for k, ln in enumerate(wrap(tx, 11.5, 424)):
        st.append(rich(x, MY + 60 + k * 16, 'a', ln))
st.append(T(20, MY + 146, 's', '字节码和常量池编号来自 mjavac 编译出的 Counts.class、Worker.class 和 Counter.class；锁字的变化是按 mjvm.c 的 monitor_enter、monitor_exit、join_thread 和 thread_finish 推出来的。'))
st.append(T(20, MY + 164, 's', '29622、40221、17522 这几个数来自开发机（macOS，ARM64，多核）上带 -v 的一次运行，每次运行都不一样。不支持动画的查看器只显示第 %d 步。' % (FALLBACK + 1)))

# ------------------------------------------------------------------ 每一步一层
BADGE = {'运行': 'bdr', '睡着': 'bds', '转圈等锁': 'bdw', '已结束': 'bds'}
def layer(i):
    stp = steps[i]; s = stp['s']; ch = changed(i); g = []
    g.append(R(px(i), PYY, PW, 22, 'hl', 4))
    # 刚执行了什么
    tag = '第 %d 步　%s' % (i + 1, stp['who'])
    g.append(T(36, SY0 + 25, 'tga', tag))
    g.append(T(36 + text_w(tag, 12.5) + 12, SY0 + 26, 'big', stp['title']))
    for j, ln in enumerate(wrap(stp['text'], 13, 862)):
        g.append(rich(36, SY0 + 50 + j * 19, 'p', ln))
    if s['nout'] == 0:
        g.append(T(938, SY0 + 49, 'td', '（还没有输出）'))
    for j in range(s['nout']):
        yy = SY0 + 49 + j * 14.5
        if 'nout' in ch and j >= flat(steps[i - 1]['s'])['nout']: g.append(R(932, yy - 11, 428, 14.5, 'hlt', 2))
        g.append(T(938, yy, 'tts', OUT[j]))

    # 方法区：刚执行的指令、两个线程的 pc
    for mk, pc in s['cur']:
        g.append(R(CBX + 32, code_y[(mk, pc)] - 11, CBW - 38, 14.5, 'hl', 3))
    for sl in 'ab':
        t = s['th'][sl]
        if t and t['frames'] and (t['frames'][-1]['m'], t['frames'][-1]['pc']) in code_y:
            f = t['frames'][-1]; yy = code_y[(f['m'], f['pc'])]
            x = CBX + 4 if sl == 'a' else CBX + CBW - 30
            g.append(R(x, yy - 10.5, 26, 13, 'tag' + TCLS[sl], 3))
            g.append(T(x + 13, yy - 0.5, 'tgt', 'T%d ▶' % t['tid'] if sl == 'a' else '◀ T%d' % t['tid'], 'middle'))

    # 堆：Counts 对象
    c = s['counts']
    g.append(R(HX, CNT_Y, HW, CNT_H, 'bx'))
    g.append(T(HX + 10, CNT_Y + 17, 'tg', 'Counts 对象'))
    g.append(T(HX + HW - 10, CNT_Y + 17, 'n', '64 字节，所有 Worker 的字段 c 都指着它', 'end'))
    a1, a2 = lwtext(c['lw'])
    rows = [('+0', 'cls', '→ Counts 类', '', 'oh', None),
            ('+8', '锁字', a1, a2, 'oh', 'c.lw'),
            ('+16', 'racy', c['racy'], '', 'of', 'c.racy'),
            ('+24', 'vol', c['vol'], 'volatile', 'of', 'c.vol'),
            ('+32', 'safe', c['safe'], '', 'of', 'c.safe'),
            ('+40', 'blockSafe', c['blockSafe'], '', 'of', 'c.blockSafe'),
            ('+48', 'lock', '→ 下面的 Object 对象', '', 'of', None)]
    for j, (off, nm, v, note, rc, key) in enumerate(rows):
        yy = CNT_Y + 24 + j * 24
        hit = key in ch or (key == 'c.racy' and str(v).endswith(' '))
        g.append(R(HX + 8, yy, HW - 16, 22, 'ch' if hit else rc, 4))
        g.append(T(HX + 14, yy + 15, 'md', off)); g.append(T(HX + 46, yy + 15, 'fm', nm))
        g.append(T(HX + 122, yy + 15, 'f' if rc == 'of' and key else 'm', str(v).strip()))
        if note: g.append(T(HX + HW - 14, yy + 15, 'n', note, 'end'))
    # 堆：lock 指着的 Object
    g.append(R(HX, LO_Y, HW, LO_H, 'bx'))
    g.append(T(HX + 10, LO_Y + 17, 'tg', 'Object 对象'))
    g.append(T(HX + HW - 10, LO_Y + 17, 'n', '16 字节，只用来当锁', 'end'))
    a1, a2 = lwtext(s['lo'])
    for j, (off, nm, v, note, key) in enumerate([('+0', 'cls', '→ Object 类', '', None), ('+8', '锁字', a1, a2, 'lo')]):
        yy = LO_Y + 24 + j * 24
        g.append(R(HX + 8, yy, HW - 16, 22, 'ch' if key in ch else 'oh', 4))
        g.append(T(HX + 14, yy + 15, 'md', off)); g.append(T(HX + 46, yy + 15, 'fm', nm)); g.append(T(HX + 122, yy + 15, 'm', v))
        if note: g.append(T(HX + HW - 14, yy + 15, 'n', note, 'end'))
    # 堆：Worker 对象
    if not s['workers']:
        g.append(R(HX, WK_Y, HW, 44, 'empty'))
        g.append(T(HX + 12, WK_Y + 27, 'n', '还没有 Worker 对象'))
    for j, w in enumerate(s['workers']):
        yy = WK_Y + j * (WK_H + 6); sl = 'ab'[j]
        new = ('w%d.name' % j) in ch
        g.append(R(HX, yy, HW, WK_H, 'bxn' if new else 'bx'))
        g.append(R(HX, yy, 5, WK_H, 'tag' + TCLS[sl], 2))
        g.append(T(HX + 12, yy + 17, 'tg', 'Worker 对象'))
        g.append(T(HX + 92, yy + 17, 'fm', w['name']))
        g.append(T(HX + HW - 10, yy + 17, 'n', 'c →Counts　locked ' + ('true' if w['locked'] else 'false'), 'end'))
        a1, a2 = lwtext(w['lw'])
        if ('w%d.lw' % j) in ch and not new: g.append(R(HX + 8, yy + 24, HW - 16, 20, 'hl', 3))
        g.append(T(HX + 14, yy + 38, 'fm', '锁字')); g.append(T(HX + 60, yy + 38, 'm', a1)); g.append(T(HX + HW - 14, yy + 38, 'n', a2, 'end'))
        if (('w%d.tid' % j) in ch or ('w%d.alive' % j) in ch) and not new: g.append(R(HX + 8, yy + 46, HW - 16, 20, 'hl', 3))
        g.append(T(HX + 14, yy + 60, 'fm', 'vm'))
        if w['tid'] is None: g.append(T(HX + 60, yy + 60, 'md', '空：还没有 start'))
        else: g.append(T(HX + 60, yy + 60, 'm', '→ 线程结构 T%d，alive = %d' % (w['tid'], w['alive'])))
    # 堆：ObjectMonitor
    m = s['mon']
    if m:
        new = 'mon.of' in ch
        g.append(R(HX, MON_Y, HW, MON_H, 'bxn' if new else 'bx'))
        g.append(T(HX + 10, MON_Y + 17, 'tg', 'ObjectMonitor'))
        g.append(T(HX + HW - 10, MON_Y + 17, 'n', m['of'] + ' 对象的锁字指着它', 'end'))
        for j, (nm, key, v) in enumerate([('owner 拿着锁的', 'mon.owner', m['owner'] or '没有'),
                                          ('入口队列 等锁的', 'mon.entry', '、'.join(m['entry']) or '空'),
                                          ('等待队列 在 wait 的', 'mon.wait', '、'.join(m['wait']) or '空')]):
            yy = MON_Y + 24 + j * 19
            if key in ch and not new: g.append(R(HX + 8, yy, HW - 16, 18, 'hl', 3))
            g.append(T(HX + 14, yy + 13, 'a', nm)); g.append(T(HX + 150, yy + 13, 'f', v))
    else:
        g.append(R(HX, MON_Y, HW, 44, 'empty'))
        g.append(T(HX + 12, MON_Y + 18, 'n', '还没有 ObjectMonitor：'))
        g.append(T(HX + 12, MON_Y + 33, 'n', '要有线程 wait，或者转圈等不到锁，才会建'))

    # 三个线程
    for sl in 'mab':
        x0, w0 = TH[sl]; tc = TCLS[sl]; t = s['th'][sl]
        g.append(R(x0, AY, w0, AH, 'a' + tc, 10))
        X, WW = x0 + 10, w0 - 20
        if not t:
            g.append(T(x0 + 12, AY + 26, 'h', '线程'))
            g.append(R(X, BY, WW, 44, 'empty'))
            g.append(T(X + 12, BY + 27, 'n', '这个线程还没有启动'))
            continue
        if (sl + '.name') in ch and i > 0: g.append(R(x0 + 3, AY + 3, w0 - 6, AH - 6, 'ring', 8))
        g.append(T(x0 + 12, AY + 26, 'h', ('主线程 ' if sl == 'm' else '线程 ') + t['name']))
        g.append(T(x0 + 12, AY + 44, 'n', '编号 T%d，栈是 vm_alloc 分的 512 KiB' % t['tid']))
        bw = 14 + len(t['state']) * 11.5
        g.append(R(x0 + w0 - 10 - bw, AY + 12, bw, 19, 'ch' if (sl + '.state') in ch and (sl + '.name') not in ch else BADGE[t['state']], 9))
        g.append(T(x0 + w0 - 10 - bw / 2, AY + 25.5, 'bdx' if not ((sl + '.state') in ch and (sl + '.name') not in ch) else 't', t['state'], 'middle'))
        if t['gone']:
            g.append(R(X, BY, WW, 60, 'empty'))
            g.append(T(X + 12, BY + 25, 'n', '线程已经结束，栈上没有帧了。'))
            g.append(T(X + 12, BY + 41, 'n', '那 512 KiB 不再使用，也不回收。'))
            continue
        y = BY
        g.append(R(X, y, WW, 20, 'cf' + tc, 0))
        g.append(T(X + 8, y + 14, 'n', 'thread_main（线程的入口，C 函数）'))
        y += 20
        nf = len(t['frames'])
        for fi, f in enumerate(t['frames']):
            mm = M[f['m']]; hgt = 134 if mm['nstack'] else 88
            act = fi == nf - 1
            g.append(R(X, y, WW, hgt, 'fr' + tc, 0))
            g.append(R(X, y, WW, 20, 'fh' + tc, 0))
            g.append(T(X + 8, y + 14.5, 'f', mm['name']))
            if act: status = '等 C 函数' if t['native'] else '正在执行'
            else: status = '等下面一帧返回'
            g.append(T(X + WW - 8, y + 14.5, 'n', status, 'end'))
            kpc = '%s.f.%s.pc' % (sl, f['m']); newf = ('%s.f.%s' % (sl, f['m'])) in ch
            if kpc in ch and not newf: g.append(R(X + 5, y + 23, 50 + len(str(f['pc'])) * 7, 15, 'hl', 3))
            g.append(T(X + 8, y + 34.5, 'fm', 'pc = %d' % f['pc']))
            g.append(T(X + 66 + len(str(f['pc'])) * 7, y + 34.5, 'n', ('下一条 ' if act else '返回后 ') + NEXT[f['m']].get(f['pc'], '')))
            def cells(label, cy, labels, vals, keyf, cw):
                g.append(T(X + 8, cy + 9, 'nn', label))
                for k in range(len(labels)):
                    cx = X + 6 + k * (cw + 4)
                    has = k < len(vals) and vals[k] is not None
                    cls = 'ch' if (keyf(k) in ch and not newf) else ('cl' + tc if has else 'cn')
                    g.append(R(cx, cy + 12, cw, 30, cls, 5))
                    g.append(T(cx + 5, cy + 23, 'nn', labels[k]))
                    if has:
                        tx, c_ = val(vals[k]); g.append(T(cx + 5, cy + 37, c_, tx))
            cells('locals（局部变量表）', y + 40, mm['labels'], f['L'], lambda k: '%s.f.%s.l%d' % (sl, f['m'], k), mm['cw'])
            if mm['nstack']:
                cells('stack（操作数栈）', y + 86, [str(k) for k in range(mm['nstack'])], f['K'], lambda k: '%s.f.%s.s%d' % (sl, f['m'], k), mm['cw'])
            if newf and (sl + '.name') not in ch: g.append(R(X - 3, y - 3, WW + 6, hgt + 6, 'ring', 6))
            if act and not t['native']: g.append(R(X, y, WW, hgt, 'fa' + tc, 0))
            y += hgt
        if t['native']:
            hgt = 24 + (len(t['native']) - 1) * 15 + 6
            g.append(R(X, y, WW, hgt, 'bxn', 0))
            g.append(T(X + 8, y + 16, 'f', t['native'][0]))
            g.append(T(X + WW - 8, y + 16, 'n', 'C 函数', 'end'))
            for j, ln in enumerate(t['native'][1:]): g.append(T(X + 8, y + 33 + j * 15, 'a', ln))
            y += hgt
        g.append(T(X, y + 14, 'n', '栈往下长' if nf else ''))
    return g

CSS = r'''
svg{--font-mono:ui-monospace,Menlo,Consolas,monospace;--bg:#fff;--text-primary:#1f1f1d;--text-secondary:#5f5e5a;--teal:#0F6E56;--amber:#A65300;font-family:"Helvetica Neue",Arial,"PingFang SC","Microsoft YaHei","Noto Sans CJK SC",sans-serif;background:var(--bg)}
.bg{fill:var(--bg)}
.ag{fill:#F1EFE8;stroke:#888780}
.at{fill:#E1F5EE;stroke:#0F6E56}.ab{fill:#E6F1FB;stroke:#185FA5}.ap{fill:#EEEDFE;stroke:#534AB7}
.bx{fill:var(--bg);stroke:#B4B2A9;stroke-width:.8}
.bxn{fill:#FAEEDA;stroke:#C2680A;stroke-width:1.6}
.ring{fill:none;stroke:#C2680A;stroke-width:2.2}
.empty{fill:none;stroke:#888780;stroke-dasharray:4 4}
.hl{fill:#F2C27A;fill-opacity:.45;stroke:#C2680A;stroke-width:1.3}
.hlt{fill:#C2680A;fill-opacity:.55}
.cn{fill:none;stroke:#888780;stroke-dasharray:3 3}
.ch{fill:#FAEEDA;stroke:#C2680A;stroke-width:1.8}
.clt{fill:var(--bg);stroke:#0F6E56;stroke-width:1.2}.clb{fill:var(--bg);stroke:#185FA5;stroke-width:1.2}.clp{fill:var(--bg);stroke:#534AB7;stroke-width:1.2}
.cft{fill:none;stroke:#0F6E56;stroke-width:.8}.cfb{fill:none;stroke:#185FA5;stroke-width:.8}.cfp{fill:none;stroke:#534AB7;stroke-width:.8}
.frt{fill:var(--bg);stroke:#0F6E56;stroke-width:.9}.frb{fill:var(--bg);stroke:#185FA5;stroke-width:.9}.frp{fill:var(--bg);stroke:#534AB7;stroke-width:.9}
.fht{fill:#C9EBDD;stroke:#0F6E56;stroke-width:.9}.fhb{fill:#CFE3F7;stroke:#185FA5;stroke-width:.9}.fhp{fill:#DDDAFB;stroke:#534AB7;stroke-width:.9}
.fat{fill:none;stroke:#0F6E56;stroke-width:2.8}.fab{fill:none;stroke:#185FA5;stroke-width:2.8}.fap{fill:none;stroke:#534AB7;stroke-width:2.8}
.tagt{fill:#0F6E56}.tagb{fill:#185FA5}.tagp{fill:#534AB7}
.bdr{fill:#0F6E56}.bds{fill:#888780}.bdw{fill:#C2680A}
.oh{fill:#F1EFE8;stroke:#888780;stroke-width:.9}
.of{fill:var(--bg);stroke:#888780;stroke-width:.9}
.pg{fill:var(--bg);stroke:#B4B2A9;stroke-width:.8}
.brk{fill:none;stroke:#888780;stroke-width:1}
.tm{fill:#1f1f1d}.bar{fill:#C2680A}
.k{font-size:20px;font-weight:600;fill:var(--text-primary)}
.h{font-size:15px;font-weight:600;fill:var(--text-primary)}
.t{font-size:12.5px;font-weight:600;fill:var(--text-primary)}
.tg{font-size:12.5px;font-weight:600;fill:var(--teal)}
.tgs{font-size:10.5px;font-weight:600;fill:var(--teal)}
.tga{font-size:12.5px;font-weight:600;fill:var(--amber)}
.tgt{font-size:9px;font-weight:600;fill:#fff}
.bdx{font-size:11px;font-weight:600;fill:#fff}
.s{font-size:12.5px;fill:var(--text-secondary)}
.p{font-size:13px;fill:var(--text-primary)}
.a{font-size:11.5px;fill:var(--text-primary)}
.n{font-size:10.5px;fill:var(--text-secondary)}
.nn{font-size:9.5px;fill:var(--text-secondary)}
.m{font-family:var(--font-mono);font-size:11.5px;fill:var(--text-primary)}
.md{font-family:var(--font-mono);font-size:11.5px;fill:var(--text-secondary)}
.fm{font-family:var(--font-mono);font-size:12px;font-weight:600;fill:var(--text-primary)}
.f{font-family:var(--font-mono);font-size:12.5px;font-weight:600;fill:var(--text-primary)}
.ref{font-family:var(--font-mono);font-size:11px;font-weight:600;fill:var(--teal)}
.big{font-family:var(--font-mono);font-size:15px;font-weight:600;fill:var(--text-primary)}
.cm{font-family:var(--font-mono);font-size:.94em}
.tt{font-family:var(--font-mono);font-size:12px;fill:#f1efe8}
.tts{font-family:var(--font-mono);font-size:10.5px;fill:#f1efe8}
.td{font-family:var(--font-mono);font-size:11.5px;fill:#b4b2a9}
@media (prefers-color-scheme:dark){svg{--bg:#1f1f1e;--text-primary:#f1efe8;--text-secondary:#b4b2a9;--teal:#5DCAA5;--amber:#EF9F27}
.ag{fill:#2C2C2A;stroke:#B4B2A9}
.at{fill:#085041;stroke:#5DCAA5}.ab{fill:#0C447C;stroke:#85B7EB}.ap{fill:#3C3489;stroke:#AFA9EC}
.bx{stroke:#5f5e5a}.bxn{fill:#633806;stroke:#EF9F27}.ring{stroke:#EF9F27}
.empty,.cn,.brk{stroke:#B4B2A9}.hl{fill:#8a5310;fill-opacity:.6;stroke:#EF9F27}
.ch{fill:#633806;stroke:#EF9F27}.pg{stroke:#5f5e5a}.tm{fill:#111110}
.clt,.cft,.frt,.fat{stroke:#5DCAA5}.clb,.cfb,.frb,.fab{stroke:#85B7EB}.clp,.cfp,.frp,.fap{stroke:#AFA9EC}
.fht{fill:#0B5E4C;stroke:#5DCAA5}.fhb{fill:#185FA5;stroke:#85B7EB}.fhp{fill:#534AB7;stroke:#AFA9EC}
.oh{fill:#2C2C2A;stroke:#B4B2A9}.of{stroke:#B4B2A9}
}
'''

def build(static=None):
    n = len(steps); dur = n * STEP_SEC
    out = ['<?xml version="1.0" encoding="UTF-8"?>',
           '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 %d %d" role="img">' % (W, H),
           '<title>Counter 运行时，几个线程怎样通过堆里的同一个对象互相影响</title>',
           '<desc>以 Counter.java 为例，画出 mjvm 上几个线程同时运行时各个内存区域里的内容。左边是所有线程共用的方法区和堆：方法区里是 Counts 的 incRacy、incSafe、incBlock 三个方法的字节码；堆里是被共用的 Counts 对象（类指针、锁字和五个字段）、当锁用的 Object 对象、两个 Worker 对象，以及 join 等待时建的 ObjectMonitor。右边三栏是主线程和两个 Worker 线程，各有自己的栈，栈上是一帧接一帧的 invoke 帧，每帧有 pc、局部变量表和操作数栈。动画一共 %d 步，每步 %d 秒，分三段：准备阶段建对象、启动线程、主线程 join 睡着；第一阶段不加锁，两个线程都读到 0，各自加一后先后写回 1，丢了一次更新，volatile 字段同样丢；第二阶段加锁，一个线程用比较并交换把锁字改成自己的线程号，另一个线程转圈等，等到锁字回到 0 才进去，结果一次不丢。最后线程结束时 notifyAll 叫醒在 join 里等待的主线程。图的下方总结线程之间通信的三种办法：共用的堆、对象头里的锁字、等待和通知。</desc>' % (n, STEP_SEC),
           '<style><![CDATA[' + CSS + ']]></style>']
    out += st
    for i in range(n):
        if static is not None:
            if i != static: continue
            out.append('<g>')
        else:
            a, b = i / n, (i + 1) / n
            if i == 0: vals, kt = '1;0', '0;%.5f' % b
            elif i == n - 1: vals, kt = '0;1', '0;%.5f' % a
            else: vals, kt = '0;1;0', '0;%.5f;%.5f' % (a, b)
            out.append('<g opacity="%d"><animate attributeName="opacity" values="%s" keyTimes="%s" dur="%ds" calcMode="discrete" repeatCount="indefinite"/>'
                       % (1 if i == FALLBACK else 0, vals, kt, dur))
        out += layer(i)
        out.append('</g>')
    out.append('</svg>')
    return '\n'.join(out) + '\n'

if __name__ == '__main__':
    static = int(sys.argv[2]) if len(sys.argv) > 2 else None
    open(sys.argv[1], 'w').write(build(static))
    print(len(steps), 'steps')
