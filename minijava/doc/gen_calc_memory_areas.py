#!/usr/bin/env python3
# 生成 calc-memory-areas.svg：Calc.main 运行时五个内存区域里的数据变化（SMIL 动画）。
# 用法：gen_calc_memory_areas.py 输出文件 [静态显示第几步，从 0 数]
import copy, re, sys

STEP_SEC = 4
FALLBACK = 17          # 不支持动画的查看器显示这一步

M = {
    'main': dict(name='Calc.main', head='main', len=26, off=400, max_stack=3, locals=['args', 'c'],
                 code=[(0, 'new', '#2'), (3, 'dup', ''), (4, 'invokespecial', '#16'), (7, 'astore_1', ''),
                       (8, 'aload_1', ''), (9, 'bipush', '40'), (11, 'putfield', '#15'), (14, 'getstatic', '#22'),
                       (17, 'aload_1', ''), (18, 'iconst_2', ''), (19, 'invokevirtual', '#26'),
                       (22, 'invokevirtual', '#32'), (25, 'return', '')]),
    'add': dict(name='Calc.add', head='add', len=7, off=367, max_stack=2, locals=['this', 'x'],
                code=[(0, 'aload_0', ''), (1, 'getfield', '#15'), (4, 'iload_1', ''), (5, 'iadd', ''), (6, 'ireturn', '')]),
    'init': dict(name='Calc.<init>', head='<init>', len=5, off=336, max_stack=1, locals=['this'],
                 code=[(0, 'aload_0', ''), (1, 'invokespecial', '#11'), (4, 'return', '')]),
}
ORDER = ['main', 'add', 'init']
CP = [(2, 'Class Calc'), (4, 'Class java/lang/Object'), (11, 'Methodref Object.<init>'), (15, 'Fieldref Calc.base'),
      (16, 'Methodref Calc.<init>'), (18, 'Class java/lang/System'), (22, 'Fieldref System.out'),
      (26, 'Methodref Calc.add'), (28, 'Class java/io/PrintStream'), (32, 'Methodref println(int)')]
SRC = ['', 'class Calc {', 'int base;', 'int add(int x) { return base + x; }',
       'public static void main(String[] args) {', 'Calc c = new Calc();', 'c.base = 40;',
       'System.out.println(c.add(2));', '}', '}']

# ------------------------------------------------------------------ 每一步的状态
steps = []
S = dict(boot=0, cp={}, obj=None, frames=[], native=None, out='', cur=None)
bcn = 0
def top(): return S['frames'][-1]
def snap(**meta): steps.append(dict(meta, s=copy.deepcopy(S)))
def ins_at(m, pc):
    for p, op, arg in M[m]['code']:
        if p == pc: return op + (' ' + arg if arg else '')
    return ''
def bc(m, pc, src, text, fn):
    global bcn
    bcn += 1; S['cur'] = (m, pc); S['native'] = None; fn()
    snap(kind='bc', n=bcn, m=m, where='%s · pc %d' % (M[m]['name'], pc), ins=ins_at(m, pc), src=src, text=text)
def sub(m, where, ins, src, text, fn):
    fn(); snap(kind='sub', n=bcn, m=m, where=where, ins=ins, src=src, text=text)

snap(kind='boot', m='boot', where='启动 1 / 3', ins='define_builtins()', src=0,
     text='mjvm 自己的 <code>main</code> 先用 C 代码造出 27 个内置类，<code>System.out</code> 指着的那个对象也在这时建好。这时还没有读任何 class 文件。')
S['boot'] = 1
snap(kind='boot', m='boot', where='启动 2 / 3', ins='load_class("Calc")', src=1,
     text='读进 440 字节的 Calc.class，解析成一个 Class 结构体，再链接：父类指向 Object，字段 <code>base</code> 编成 0 号，建好 9 格的虚表。常量池里的引用这时都还只是名字。')
S['boot'] = 2; S['frames'].append(dict(m='main', locals=['args', None], stack=[], pc=0))
snap(kind='boot', m='boot', where='启动 3 / 3', ins='invoke(Calc.main)', src=4,
     text='另开一个线程，给它 512 KiB 的栈。线程先把 Calc 标成已初始化（它没有静态变量要赋初值），然后调用 <code>invoke</code>：<code>main</code> 的帧建好，参数 <code>args</code> 在 0 号格，pc 是 0。')

def f1(): S['cp'][2] = 'Calc 的类结构'; S['obj'] = dict(base=0); top()['stack'].append('obj'); top()['pc'] = 3
bc('main', 0, 5, '第一次用到常量池 <code>#2</code>，按名字查到 Calc 的类结构并记下。在堆里分出 32 字节的对象，字段清零，把它的地址压栈。', f1)
def f2(): top()['stack'].append('obj'); top()['pc'] = 4
bc('main', 3, 5, '把栈顶的地址再压一份：一份给构造方法用掉，一份留着存进变量 <code>c</code>。', f2)
def f3():
    S['cp'][16] = 'Calc.<init> 的方法结构'; top()['stack'].pop(); top()['pc'] = 7
    S['frames'].append(dict(m='init', locals=['obj'], stack=[], pc=0))
bc('main', 4, 5, '查到 <code>#16</code> 是 Calc 的构造方法。从栈上弹出一份地址当作 <code>this</code>，再调用一次 <code>invoke</code>：栈上多了一帧。<code>main</code> 的 pc 停在 7，等它返回。新的一帧紧接在 <code>main</code> 的帧下面。', f3)
def f4(): top()['stack'].append('obj'); top()['pc'] = 1
bc('init', 0, 1, '构造方法是编译器补上的。它先把 <code>this</code> 压栈，准备调用父类的构造方法。', f4)
def f5():
    S['cp'][4] = 'Object 的类结构'; S['cp'][11] = 'C 函数 n_obj_init'; top()['stack'].pop(); top()['pc'] = 4
    S['native'] = dict(fn='n_obj_init', lines=['Java 里的名字：', 'Object.<init>()', 'this = →Calc对象', '函数体是空的'])
bc('init', 1, 1, '查到 <code>#4</code> 是 Object 类，<code>#11</code> 是它的构造方法。Object 是内置类，这个方法是 C 函数 <code>n_obj_init</code>，直接在同一条 C 栈上调用。', f5)
def f5b(): S['native'] = None
sub('init', 'Calc.<init> · pc 1', 'n_obj_init 返回', 1, '<code>n_obj_init</code> 什么也不做就返回了，本地方法栈又空了。', f5b)
def f6(): S['frames'].pop()
bc('init', 4, 1, '构造方法返回：它的 <code>invoke</code> 帧从栈上消失，连同帧里的 pc。回到 <code>main</code>，从 pc 7 接着执行。', f6)
def f7(): top()['locals'][1] = top()['stack'].pop(); top()['pc'] = 8
bc('main', 7, 5, '弹出剩下的那份地址，存进 1 号局部变量，也就是 <code>c</code>。第一句源码执行完了。', f7)
def f8(): top()['stack'].append('obj'); top()['pc'] = 9
bc('main', 8, 6, '把 <code>c</code> 里的地址压栈。', f8)
def f9(): top()['stack'].append(40); top()['pc'] = 11
bc('main', 9, 6, '把常数 40 压栈。', f9)
def f10():
    S['cp'][15] = '字段 base，0 号'; top()['stack'].pop(); top()['stack'].pop(); S['obj']['base'] = 40; top()['pc'] = 14
bc('main', 11, 6, '查到 <code>#15</code> 是 Calc 的 0 号字段 <code>base</code>。弹出 40 和对象的地址，把 40 写进堆里那个对象。', f10)
def f11(): S['cp'][18] = 'System 的类结构'; S['cp'][22] = '静态变量 out'; top()['stack'].append('out'); top()['pc'] = 17
bc('main', 14, 7, '查到 <code>#18</code> 是 System 类，<code>#22</code> 是它的静态变量 <code>out</code>。静态变量在方法区里，把它的值（一个对象的地址）压栈。', f11)
def f12(): top()['stack'].append('obj'); top()['pc'] = 18
bc('main', 17, 7, '把 <code>c</code> 压栈，它是 <code>add</code> 的 <code>this</code>。', f12)
def f13(): top()['stack'].append(2); top()['pc'] = 19
bc('main', 18, 7, '把实参 2 压栈。这一刻栈最深，三格全满，正是 class 文件里写的 stack=3。', f13)
def f14():
    S['cp'][26] = 'Calc.add，虚表第 8 格'; top()['stack'].pop(); top()['stack'].pop(); top()['pc'] = 22
    S['frames'].append(dict(m='add', locals=['obj', 2], stack=[], pc=0))
bc('main', 19, 3, '查到 <code>#26</code> 是 <code>add</code>，它在虚表的第 8 格。弹出 <code>c</code> 和 2，顺着对象头里的 <code>cls</code> 到 Calc 的虚表取出方法，再调用一次 <code>invoke</code>。新帧紧接在 <code>main</code> 的帧下面，用的正是刚才构造方法那一帧用过的内存。', f14)
def f15(): top()['stack'].append('obj'); top()['pc'] = 1
bc('add', 0, 3, '把 <code>this</code> 压栈。', f15)
def f16(): top()['stack'].pop(); top()['stack'].append(40); top()['pc'] = 4
bc('add', 1, 3, '<code>#15</code> 刚才已经查过，这次直接用。弹出对象的地址，从堆里读出 <code>base</code> 的值 40 压栈。', f16)
def f17(): top()['stack'].append(2); top()['pc'] = 5
bc('add', 4, 3, '把参数 <code>x</code>（1 号局部变量）压栈。', f17)
def f18(): top()['stack'].pop(); top()['stack'].pop(); top()['stack'].append(42); top()['pc'] = 6
bc('add', 5, 3, '弹出 40 和 2，把它们的和 42 压栈。', f18)
def f19(): S['frames'].pop(); top()['stack'].append(42)
bc('add', 6, 7, '弹出 42 作为返回值，<code>add</code> 的帧消失。42 被压到 <code>main</code> 的栈上。', f19)
def f20():
    S['cp'][28] = 'PrintStream 的类结构'; S['cp'][32] = 'C 函数 n_ps_println_i'; top()['stack'].pop(); top()['stack'].pop(); top()['pc'] = 25
    S['native'] = dict(fn='n_ps_println_i', lines=['Java 里的名字：', 'println(int)', 'this →out，参数 42', '把 42 和换行写出去'])
bc('main', 22, 7, '查到 <code>#28</code> 是 PrintStream 类，<code>#32</code> 是 <code>println(int)</code>，它是 C 函数 <code>n_ps_println_i</code>。弹出 <code>out</code> 和 42 作为参数，调用它。', f20)
def f20b(): S['native'] = None; S['out'] = '42'
sub('main', 'Calc.main · pc 22', 'n_ps_println_i 返回', 7, 'C 函数把 42 写了出去，然后返回。屏幕上出现 42。', f20b)
def f21(): S['frames'].pop()
bc('main', 25, 8, '<code>main</code> 返回，最后一帧消失，线程结束，进程退出。堆里的 Calc 对象一直留到这时：mjvm 不回收内存。', f21)

def refs_of(s):
    out = []
    for f in s['frames']:
        m = M[f['m']]
        for k, v in enumerate(f['locals']):
            if v == 'obj': out.append('%s 的 locals[%d]（%s）' % (m['head'], k, m['locals'][k]))
        for k, v in enumerate(f['stack']):
            if v == 'obj': out.append('%s 的 stack[%d]' % (m['head'], k))
    return out
def flat(s):
    o = dict(boot=s['boot'], obj=bool(s['obj']), base=s['obj']['base'] if s['obj'] else '',
             native=s['native']['fn'] if s['native'] else '', out=s['out'])
    for k, _ in CP: o['cp%d' % k] = s['cp'].get(k, '')
    for mid in M:
        f = next((x for x in s['frames'] if x['m'] == mid), None)
        o['f.' + mid] = bool(f)
        for i in range(len(M[mid]['locals'])): o['f.%s.l%d' % (mid, i)] = str(f['locals'][i]) if f else ''
        for i in range(M[mid]['max_stack']): o['f.%s.s%d' % (mid, i)] = str(f['stack'][i]) if f and i < len(f['stack']) else ''
        o['f.%s.pc' % mid] = f['pc'] if f else ''
    o['refs'] = '|'.join(refs_of(s)) if s['obj'] else ''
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
def is_wide(ch): return ord(ch) > 0x2E7F or ch in '“”'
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
    if x is None: return '空', 'md'
    if x == 'obj': return '→Calc对象', 'ref'
    if x == 'out': return '→out', 'ref'
    if x == 'args': return '→args', 'ref'
    return str(x), 'm'

# ------------------------------------------------------------------ 版面
W = 1400
AY, AH = 352, 660
BY = AY + 68
AREAS = dict(ma=(20, 478, 'ag'), heap=(508, 236, 'ag'), vs=(754, 300, 'at'), ns=(1064, 160, 'at'), pc=(1234, 146, 'at'))
MY = AY + AH + 14                  # “实际在哪”那一条
H = MY + 138 + 52
FRAME_BYTES = dict(main=768, init=736, add=752)     # 开发机上量的；add 是按同样的算法算的

CBX, CBW = 32, 204                 # 字节码的盒子
RX, RW = 246, 240                  # 右边一栏：Class 结构体、常量池
MAW = 454
HX, HW = AREAS['heap'][0] + 12, AREAS['heap'][1] - 24
VX, VW = AREAS['vs'][0] + 12, AREAS['vs'][1] - 24
NX, NW = AREAS['ns'][0] + 12, AREAS['ns'][1] - 24
QX, QW = AREAS['pc'][0] + 12, AREAS['pc'][1] - 24
SY = BY + 18                       # 栈那一列从这里开始
def frame_y(fi): return SY + 22 + fi * 120

code_y = {}
head_y = {}
row = 0
for gi, mid in enumerate(ORDER):
    head_y[mid] = BY + 40 + row * 16 + gi * 6; row += 1
    for pc, op, arg in M[mid]['code']:
        code_y[(mid, pc)] = BY + 40 + row * 16 + gi * 6; row += 1
CODE_H = 474
CPY = BY + 160
def cp_y(i): return CPY + 40 + i * 29

st = []     # 不变的部分
st.append(R(0, 0, W, H, 'bg', 0))
st.append(T(14, 34, 'k', 'Calc 的 main 运行时，五个内存区域里的数据怎样变化'))
st.append(T(14, 58, 's', '例子是 Calc.java：new 一个对象，把字段 base 设成 40，调用 add(2)，打印 42。mjavac 把它编成 440 字节的 Calc.class，下面是 mjvm 执行它的全过程。'))
st.append(R(20, 72, 1360, 76, 'bx', 8))
st.append(T(34, 94, 't', '动画在放什么'))
st.append(T(34, 114, 'a', '每 %d 秒走一步，一共 %d 步：3 步启动，21 条字节码，另有 2 步是 C 函数返回；一遍约 %d 秒，循环播放。每一步画的是这条指令执行完之后的样子。'
            % (STEP_SEC, len(steps), STEP_SEC * len(steps))))
st.append(T(34, 133, 'a', '橙色是这一步变了的东西：刚执行的那条字节码、变了的格子、第一次查到的常量池项。▶ 是这一帧的 pc 指着的下一条指令，▷ 是调用返回后接着执行的地方。'))

# 进度条
PX, PW, PG, PYY = 40, 46, 5, 186
def px(i): return PX + i * (PW + PG)
runs = []
for i, s_ in enumerate(steps):
    if runs and runs[-1][0] == s_['m']: runs[-1][2] = i
    else: runs.append([s_['m'], i, i])
for m, a_, b_ in runs:
    x1, x2 = px(a_), px(b_) + PW
    st.append('<path d="M%g 181V177H%gV181" class="brk"/>' % (x1 + 1, x2 - 1))
    st.append(T((x1 + x2) / 2, 172, 'n', '启动' if m == 'boot' else M[m]['head'] + ' 里的指令', 'middle'))
for i, s_ in enumerate(steps):
    st.append(R(px(i), PYY, PW, 22, 'pg', 4))
    lab = '启%d' % (i + 1) if s_['kind'] == 'boot' else (str(s_['n']) if s_['kind'] == 'bc' else '返回')
    st.append(T(px(i) + PW / 2, PYY + 15.5, 'n', lab, 'middle'))

# “刚执行了什么”
st.append(R(20, 222, 1360, 104, 'bx', 8))
st.append(R(20, 222, 5, 104, 'bar', 2))
st.append(R(1090, 236, 276, 76, 'tm', 6))
st.append(T(1104, 262, 'tt', '$ mjvm -cp out Calc'))

# 五个区域
st.append(T(20, AY - 8, 's', '所有线程共用'))
st.append(T(AREAS['vs'][0], AY - 8, 's', '每个线程各有一份（这里只有主线程）'))
TITLES = dict(ma=('方法区', ['类的结构体、运行时常量池、静态变量，加上留在内存里的 class 文件']),
              heap=('堆', ['vm_alloc 分出的对象和数组']),
              vs=('虚拟机栈', ['主线程的 C 栈，每一帧是一次 invoke，帧和帧紧挨着']),
              ns=('本地方法栈', ['同一条 C 栈，内置类的', 'C 函数直接压在上面']),
              pc=('程序计数器', ['invoke 的局部变量 pc，', '每一帧一个']))
for k, (x, w, cls) in AREAS.items():
    st.append(R(x, AY, w, AH, cls, 10))
    st.append(T(x + 12, AY + 26, 'h', TITLES[k][0]))
    for j, ln in enumerate(TITLES[k][1]): st.append(T(x + 12, AY + 44 + j * 14, 'n', ln))

# 方法区：字节码
st.append(R(CBX, BY, CBW, CODE_H, 'bx'))
st.append(T(CBX + 10, BY + 18, 'tg', '字节码'))
st.append(T(CBX + 54, BY + 18, 'n', '在 class 文件的缓冲区里'))
for mid in ORDER:
    m = M[mid]
    st.append(T(CBX + 10, head_y[mid], 'fm', m['head']))
    st.append(T(CBX + 10 + len(m['head']) * 7.2 + 8, head_y[mid], 'n', '%d 字节，文件第 %d 字节起' % (m['len'], m['off'])))
    for pc, op, arg in m['code']:
        y = code_y[(mid, pc)]
        st.append(T(CBX + 50, y, 'md', pc, 'end'))
        st.append(T(CBX + 58, y, 'm', op + (' ' + arg if arg else '')))
st.append(T(CBX + 10, BY + 448, 'n', '橙色：刚执行完的指令'))
st.append(T(CBX + 10, BY + 463, 'n', '▶ pc 指着的下一条　▷ 返回后接着执行'))
# 方法区：Class 结构体
st.append(R(RX, BY, RW, 150, 'bx'))
st.append(T(RX + 10, BY + 18, 'tg', 'Calc 的 Class 结构体'))
KV = [('name', '"Calc"'), ('super', '→ Object'), ('fields', 'base : I，0 号'), ('ninst', '1'),
      ('vtable', '9 格，[8] = add'), ('statics', '没有静态变量'), ('state', None)]
for j, (k, v) in enumerate(KV):
    st.append(T(RX + 10, BY + 40 + j * 16, 'md', k))
    if v: st.append(T(RX + 76, BY + 40 + j * 16, 'm', v))
# 方法区：常量池（内容随步骤变，画在每一步里）
st.append(R(RX, CPY, RW, 348, 'bx'))
st.append(T(RX + 10, CPY + 18, 'tg', '运行时常量池'))
st.append(T(RX + 10, CPY + 338, 'n', '灰色的还只是名字；查过一次就记下指针'))
# 方法区：内置类
st.append(R(CBX, BY + 518, MAW, 60, 'bx'))
st.append(T(CBX + 10, BY + 535, 'tg', '27 个内置类'))
st.append(T(CBX + 86, BY + 535, 'n', 'C 代码造出来的，没有 class 文件'))
st.append(T(CBX + 10, BY + 553, 'a', 'Object、String、System、PrintStream、Thread 等。'))
st.append(T(CBX + 10, BY + 569, 'a', 'System 的静态变量 out → 堆里的一个 PrintStream 对象。'))
# 堆：启动时建好的
HSY = BY + 322
st.append(R(HX, HSY, HW, 98, 'bx'))
st.append(T(HX + 10, HSY + 18, 'tg', '启动时建好的'))
for j, ln in enumerate(['· out：一个 PrintStream 对象', '· 主线程的 Thread 对象', '· 每个类一个 Class 对象']):
    st.append(T(HX + 10, HSY + 38 + j * 16, 'a', ln))
# 本地方法栈的说明
for j, ln in enumerate(['这次运行只有两次：', 'Object 的构造方法', '和 println。']):
    st.append(T(NX, BY + 124 + j * 15, 'n', ln))
st.append(T(20, MY + 160, 's', '指令、偏移和常量池编号来自 mjavac 编译出的 Calc.class；每一步的栈内容是按 mjvm.c 的解释器推出来的。不支持动画的查看器只显示第 %d 步。' % (FALLBACK + 1)))
st.append(T(20, MY + 180, 's', '帧的大小和帧里的排列是在开发机（macOS，ARM64）上用调试器量的：main 768 字节，<init> 736 字节，都是 688 加上两个数组；add 的 752 是按同样的算法算的。xv6 上数值会不同。'))


# 这五个区域在进程内存里实际在哪
st.append(R(20, MY, 1360, 138, 'bx', 8))
st.append(T(34, MY + 21, 't', '这五个区域在进程内存里实际在哪'))
st.append(T(246, MY + 21, 's', 'mjvm 没有给每个区域单独划一块地方：类的结构、对象和线程的栈都由 vm_alloc 按先后顺序从同一块内存里分出来。'))
st.append(T(34, MY + 50, 'a', 'vm_alloc 的内存块'))
st.append(T(34, MY + 66, 'n', '1 MiB，数字是离块头的字节数'))
SEG = [(232, 'ag', '内置类的结构和它们的对象', '+0　System 类、out 对象都在这里', '方法区和堆混在一起'),
       (184, 'of', '主线程：线程结构、Thread 对象', '+22,528', '虚拟机内部数据和堆'),
       (176, 'ag', 'Calc 的类结构', '+22,960　常量池、方法表、虚表', '方法区'),
       (92, 'of', 'args 数组', '+25,136', '堆'),
       (236, 'at', '给主线程留的 512 KiB', '+25,168　xv6 上它就是线程的栈', '虚拟机栈'),
       (110, 'of', 'Calc 对象', '+549,456', '堆'),
       (114, 'cn', '还没用的', '+549,488', '')]
x = 198
for w, cls, a1, a2, tag in SEG:
    st.append(R(x, MY + 32, w, 50, cls, 0))
    st.append(T(x + 7, MY + 46, 'a', a1)); st.append(T(x + 7, MY + 60, 'n', a2))
    if tag: st.append(T(x + 7, MY + 75, 'tgs', tag))
    x += w
st.append(T(34, MY + 103, 'a', '另外分出的两样：'))
st.append(T(198, MY + 103, 'a', 'Calc.class 的 440 字节是装入时单独读进来的一块缓冲区（xv6 上用 sbrk，开发机上用 malloc），字节码一直留在那里，属于方法区。'))
st.append(T(198, MY + 122, 'a', '线程真正用的 C 栈在 xv6 上就是上面那 512 KiB；开发机上 pthread 另外分了一条，那 512 KiB 空着。操作数栈和局部变量表是每一帧里的两个数组，都在这条栈上。'))

# ------------------------------------------------------------------ 每一步一层
def layer(i):
    stp = steps[i]; s = stp['s']; ch = changed(i); g = []
    active = s['frames'][-1] if s['frames'] else None
    # 进度
    g.append(R(px(i), PYY, PW, 22, 'hl', 4))
    # 刚执行了什么
    tag = stp['where'] if stp['kind'] == 'boot' else '字节码 %d / 21　%s' % (stp['n'], stp['where'])
    g.append(T(36, 246, 'tga', tag))
    g.append(T(36 + text_w(tag, 12.5) + 6, 247, 'big', stp['ins']))
    if stp['src']:
        g.append(rich(36, 266, 's', parse('源码第 %d 行：<code>%s</code>' % (stp['src'], SRC[stp['src']]))))
    for j, ln in enumerate(wrap(stp['text'], 13, 1030)):
        g.append(rich(36, 288 + j * 19, 'p', ln))
    if s['out']:
        if 'out' in ch: g.append(R(1098, 270, 30, 19, 'hlt', 3))
        g.append(T(1104, 284, 'tt', s['out']))
    else:
        g.append(T(1104, 284, 'td', '（还没有输出）'))

    # 方法区
    if s['boot'] == 0:
        g.append(R(CBX - 4, BY - 4, MAW + 8, 516, 'agf', 0))
        g.append(R(CBX, BY, MAW, 60, 'empty'))
        g.append(T(CBX + 14, BY + 35, 's', 'Calc 还没有装入。方法区里只有内置类。'))
    else:
        if s['boot'] == 1:
            g.append(R(CBX, BY, CBW, CODE_H, 'ring')); g.append(R(RX, BY, RW, 150, 'ring')); g.append(R(RX, CPY, RW, 348, 'ring'))
        if s['cur']:
            g.append(R(CBX + 6, code_y[s['cur']] - 12, CBW - 12, 16, 'hl', 3))
        for f in s['frames']:
            if (f['m'], f['pc']) in code_y:
                g.append(T(CBX + 12, code_y[(f['m'], f['pc'])], 'mk', '▶' if f is active else '▷'))
        if 'boot' in ch: g.append(R(RX + 70, BY + 40 + 6 * 16 - 12, 64, 16, 'hl', 3))
        g.append(T(RX + 76, BY + 40 + 6 * 16, 'm', '已初始化' if s['boot'] >= 2 else '已链接'))
        done = sum(1 for k, _ in CP if s['cp'].get(k))
        g.append(T(RX + RW - 10, CPY + 18, 'n', '用到的 10 格，已查 %d 格' % done, 'end'))
        for j, (k, name) in enumerate(CP):
            r = s['cp'].get(k); y = cp_y(j)
            if 'cp%d' % k in ch: g.append(R(RX + 6, y - 12, RW - 12, 28, 'hl', 3))
            g.append(T(RX + 10, y, 'md', '#%d' % k))
            g.append(T(RX + 38, y, 'm' if r else 'md', name))
            if r: g.append(T(RX + 38, y + 13, 'rs', '→ ' + r))

    # 堆：Calc 对象，每 8 字节一格
    if s['obj']:
        new = 'obj' in ch
        g.append(R(HX, BY, HW, 216, 'bxn' if new else 'bx'))
        g.append(T(HX + 10, BY + 18, 'tg', 'Calc 对象'))
        g.append(T(HX + HW - 10, BY + 18, 'n', '32 字节，执行 new 时分出', 'end'))
        base = s['obj']['base']
        rows = [('+0', 'cls', '→ 方法区里 Calc 的类结构', 'rs', 'oh', '对象头'),
                ('+8', 'lock', '0：没有线程锁着它', 'a', 'oh', '对象头'),
                ('+16', 'base', '40（十六进制 28）' if base else '0', 'a', 'of', '0 号字段'),
                ('+24', '补齐', '不用，凑成 16 的倍数', 'n', 'cn', '')]
        for j, (off, nm, v, vc, rc, tagtxt) in enumerate(rows):
            y = BY + 28 + j * 34
            cls = 'ch' if (nm == 'base' and 'base' in ch and not new) else rc
            g.append(R(HX + 8, y, HW - 16, 31, cls, 4))
            g.append(T(HX + 14, y + 13, 'md', off)); g.append(T(HX + 44, y + 13, 'fm', nm))
            g.append(T(HX + HW - 14, y + 13, 'n', ('8 字节　' + tagtxt) if tagtxt else '8 字节', 'end'))
            g.append(T(HX + 44, y + 26, vc, v))
        g.append(T(HX + 10, BY + 178, 'n', 'new_object：vm_alloc(16 + 8)'))
        g.append(T(HX + 10, BY + 192, 'n', '分出来是全 0，再填上 cls'))
        g.append(T(HX + 10, BY + 206, 'n', '位置：排在给主线程留的 512 KiB 后面'))
        rf = refs_of(s)
        g.append(R(HX, BY + 226, HW, 84, 'bx'))
        g.append(T(HX + 10, BY + 244, 'tg', '现在谁指着它'))
        if 'refs' in ch: g.append(R(HX + HW - 64, BY + 232, 56, 16, 'hl', 3))
        g.append(T(HX + HW - 12, BY + 244, 'n', '%d 个引用' % len(rf), 'end'))
        if rf:
            for j, ln in enumerate(rf): g.append(T(HX + 10, BY + 263 + j * 15, 'a', '· ' + ln))
        else:
            g.append(T(HX + 10, BY + 263, 'a', '没有引用指着它了。'))
            g.append(T(HX + 10, BY + 278, 'a', '它成了垃圾，但 mjvm 不回收。'))
    else:
        g.append(R(HX, BY, HW, 60, 'empty'))
        g.append(T(HX + 12, BY + 35, 'n', '程序还没有创建对象'))
    if s['boot'] >= 2:
        if s['boot'] == 2 and 'boot' in ch: g.append(R(HX + 6, HSY + 38 + 48 - 12, HW - 12, 16, 'hl', 3))
        g.append(T(HX + 10, HSY + 38 + 48, 'a', '· args：长度 0 的 String 数组'))

    # 虚拟机栈：一条连着的 C 栈，高地址在上
    if not s['frames']:
        g.append(R(VX, BY, VW, 44, 'empty'))
        g.append(T(VX + 12, BY + 27, 'n', '主线程还没有启动' if s['boot'] < 2 else 'main 已经返回，栈上没有 Java 帧了'))
    else:
        g.append(T(VX, BY + 10, 'n', '高地址'))
        g.append(R(VX, SY, VW, 22, 'cf', 0))
        g.append(T(VX + 8, SY + 15, 'n', 'thread_main 的帧（线程的入口，C 函数）'))
        for fi, f in enumerate(s['frames']):
            m = M[f['m']]; fy = frame_y(fi)
            g.append(R(VX, fy, VW, 120, 'fr', 0))
            g.append(R(VX, fy, VW, 22, 'fh', 0))
            g.append(T(VX + 8, fy + 15.5, 'f', m['name']))
            g.append(T(VX + 8 + len(m['name']) * 7.6 + 8, fy + 15.5, 'n', '这一帧 %d 字节' % FRAME_BYTES[f['m']]))
            status = ('等 C 函数返回' if s['native'] else '正在执行') if f is active else '等下面一帧返回'
            g.append(T(VX + VW - 8, fy + 15.5, 'n', status, 'end'))
            if fi == 0: fixed = '固定部分 688 字节（pc、cls、code 等都在这里）'
            else: fixed = '固定部分 688 字节；实参取自上一帧的 stack[%d] 起' % len(s['frames'][fi - 1]['stack'])
            g.append(T(VX + 8, fy + 35, 'n', fixed))
            def cells(label, cy, n, get, key):
                g.append(T(VX + 8, cy + 21, 'n', label))
                for k in range(n):
                    cx = VX + 50 + k * 70
                    has, x, nm = get(k)
                    cls = 'ch' if key(k) in ch else ('cl' if has else 'cn')
                    g.append(R(cx, cy, 66, 34, cls, 5))
                    g.append(T(cx + 6, cy + 12, 'n', nm))
                    if has:
                        t, c = val(x); g.append(T(cx + 6, cy + 28, c, t))
            cells('locals', fy + 42, len(m['locals']),
                  lambda k: (f['locals'][k] is not None, f['locals'][k], '%d %s' % (k, m['locals'][k])),
                  lambda k: 'f.%s.l%d' % (f['m'], k))
            cells('stack', fy + 80, m['max_stack'],
                  lambda k: (k < len(f['stack']), f['stack'][k] if k < len(f['stack']) else None, str(k)),
                  lambda k: 'f.%s.s%d' % (f['m'], k))
        n = len(s['frames'])
        g.append(R(VX, frame_y(n - 1), VW, 120, 'fra', 0))
        if n > 1 and 'f.' + active['m'] in ch:      # 刚调用：实参从上一帧的栈复制到这一帧的 locals
            py, cy = frame_y(n - 2) + 97, frame_y(n - 1) + 59
            g.append('<path d="M%g %gC%g %g %g %g %g %g" class="arw" marker-end="url(#aam)"/>'
                     % (VX + 4, py, VX - 10, py, VX - 10, cy, VX + 3, cy))
        g.append(T(VX, frame_y(n) + 14, 'n', '低地址　栈往下长，下一次调用的帧紧接在这里'))

    # 本地方法栈
    if s['native']:
        g.append(R(NX, BY, NW, 98, 'bxn'))
        g.append(T(NX + 10, BY + 20, 'f', s['native']['fn']))
        for j, ln in enumerate(s['native']['lines']): g.append(T(NX + 10, BY + 40 + j * 16, 'a', ln))
    else:
        g.append(R(NX, BY, NW, 98, 'empty'))
        g.append(T(NX + 12, BY + 44, 'n', '现在没有内置类的'))
        g.append(T(NX + 12, BY + 59, 'n', 'C 函数在运行'))

    # 程序计数器：和左边的帧一一对齐
    if not s['frames']:
        g.append(R(QX, BY, QW, 44, 'empty'))
        g.append(T(QX + 12, BY + 27, 'n', '没有帧，也就没有 pc'))
    for fi, f in enumerate(s['frames']):
        qy = frame_y(fi) + 19
        g.append(R(QX, qy, QW, 82, 'bxa' if f is active else 'bx'))
        g.append(T(QX + 10, qy + 17, 'md', M[f['m']]['name']))
        if 'f.%s.pc' % f['m'] in ch: g.append(R(QX + 6, qy + 23, 78, 24, 'hl', 3))
        g.append(T(QX + 10, qy + 41, 'big', 'pc = %d' % f['pc']))
        g.append(T(QX + 10, qy + 58, 'n', '下一条：' if f is active else '返回后：'))
        g.append(T(QX + 10, qy + 73, 'ms', ins_at(f['m'], f['pc'])))
    return g

CSS = r'''
svg{--font-mono:ui-monospace,Menlo,Consolas,monospace;--bg:#fff;--text-primary:#1f1f1d;--text-secondary:#5f5e5a;--teal:#0F6E56;--amber:#A65300;font-family:"Helvetica Neue",Arial,"PingFang SC","Microsoft YaHei","Noto Sans CJK SC",sans-serif;background:var(--bg)}
.bg{fill:var(--bg)}
.ag{fill:#F1EFE8;stroke:#888780}.agf{fill:#F1EFE8}
.at{fill:#E1F5EE;stroke:#0F6E56}
.bx{fill:var(--bg);stroke:#B4B2A9;stroke-width:.8}
.bxa{fill:var(--bg);stroke:#0F6E56;stroke-width:2.4}
.bxn{fill:#FAEEDA;stroke:#C2680A;stroke-width:1.6}
.ring{fill:none;stroke:#C2680A;stroke-width:2.2}
.empty{fill:none;stroke:#888780;stroke-dasharray:4 4}
.hl{fill:#F2C27A;fill-opacity:.45;stroke:#C2680A;stroke-width:1.3}
.hlt{fill:#C2680A}
.cl{fill:var(--bg);stroke:#0F6E56;stroke-width:1.2}
.cn{fill:none;stroke:#888780;stroke-dasharray:3 3}
.ch{fill:#FAEEDA;stroke:#C2680A;stroke-width:1.8}
.cf{fill:none;stroke:#0F6E56;stroke-width:.8}
.pg{fill:var(--bg);stroke:#B4B2A9;stroke-width:.8}
.fr{fill:var(--bg);stroke:#0F6E56;stroke-width:.9}
.fh{fill:#C9EBDD;stroke:#0F6E56;stroke-width:.9}
.fra{fill:none;stroke:#0F6E56;stroke-width:2.8}
.oh{fill:#E1F5EE;stroke:#0F6E56;stroke-width:.9}
.of{fill:var(--bg);stroke:#888780;stroke-width:.9}
.arw{fill:none;stroke:#C2680A;stroke-width:1.8}
.brk{fill:none;stroke:#888780;stroke-width:1}
.tm{fill:#1f1f1d}.bar{fill:#C2680A}
.k{font-size:20px;font-weight:600;fill:var(--text-primary)}
.h{font-size:15px;font-weight:600;fill:var(--text-primary)}
.t{font-size:12.5px;font-weight:600;fill:var(--text-primary)}
.tg{font-size:12.5px;font-weight:600;fill:var(--teal)}
.tgs{font-size:10.5px;font-weight:600;fill:var(--teal)}
.tga{font-size:12.5px;font-weight:600;fill:var(--amber)}
.s{font-size:12.5px;fill:var(--text-secondary)}
.p{font-size:13px;fill:var(--text-primary)}
.a{font-size:11.5px;fill:var(--text-primary)}
.n{font-size:10.5px;fill:var(--text-secondary)}
.m{font-family:var(--font-mono);font-size:11.5px;fill:var(--text-primary)}
.md{font-family:var(--font-mono);font-size:11.5px;fill:var(--text-secondary)}
.ms{font-family:var(--font-mono);font-size:10.5px;fill:var(--text-primary)}
.fm{font-family:var(--font-mono);font-size:12px;font-weight:600;fill:var(--text-primary)}
.f{font-family:var(--font-mono);font-size:12.5px;font-weight:600;fill:var(--text-primary)}
.ref{font-family:var(--font-mono);font-size:11px;font-weight:600;fill:var(--teal)}
.rs{font-size:11px;font-weight:600;fill:var(--teal)}
.mk{font-size:11px;fill:var(--teal)}
.big{font-family:var(--font-mono);font-size:17px;font-weight:600;fill:var(--text-primary)}
.cm{font-family:var(--font-mono);font-size:.94em}
.tt{font-family:var(--font-mono);font-size:12.5px;fill:#f1efe8}
.td{font-family:var(--font-mono);font-size:12px;fill:#b4b2a9}
@media (prefers-color-scheme:dark){svg{--bg:#1f1f1e;--text-primary:#f1efe8;--text-secondary:#b4b2a9;--teal:#5DCAA5;--amber:#EF9F27}
.ag{fill:#2C2C2A;stroke:#B4B2A9}.agf{fill:#2C2C2A}
.at{fill:#085041;stroke:#5DCAA5}
.bx{stroke:#5f5e5a}.bxa{stroke:#5DCAA5}.bxn{fill:#633806;stroke:#EF9F27}.ring{stroke:#EF9F27}
.empty,.cn,.brk{stroke:#B4B2A9}.hl{fill:#8a5310;fill-opacity:.6;stroke:#EF9F27}
.cl,.cf,.fr,.fra{stroke:#5DCAA5}.fh{fill:#0B5E4C;stroke:#5DCAA5}.oh{fill:#085041;stroke:#5DCAA5}.of{stroke:#B4B2A9}.arw{stroke:#EF9F27}.ch{fill:#633806;stroke:#EF9F27}.pg{stroke:#5f5e5a}.tm{fill:#111110}
}
'''

def build(static=None):
    n = len(steps); dur = n * STEP_SEC
    out = ['<?xml version="1.0" encoding="UTF-8"?>',
           '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 %d %d" role="img">' % (W, H),
           '<title>Calc 的 main 运行时，五个内存区域里的数据变化</title>',
           '<desc>以 Calc.java 为例，画出 mjvm 执行它时方法区、堆、虚拟机栈、本地方法栈和程序计数器里的内容。方法区里是 Calc 的 Class 结构体、main、add 和构造方法的字节码、运行时常量池里用到的 10 格，以及 27 个内置类；堆里是执行 new 时分出的 32 字节的 Calc 对象，按每 8 字节一格画出类指针、锁字、字段 base 和补齐，并列出这一刻有哪些局部变量和栈上的格子指着它；虚拟机栈画成一条连着的 C 栈，高地址在上，main、构造方法和 add 三次 invoke 的帧一帧紧接一帧，每帧从上到下是固定部分、局部变量表和操作数栈，被调用方法的实参直接取自上一帧的操作数栈；本地方法栈里是 Object 的构造方法和 println 对应的两个 C 函数；程序计数器是每一帧里的 pc。动画一共 %d 步，每步 %d 秒：3 步启动，21 条字节码，2 步 C 函数返回，用橙色标出每一步变了的数据，最后屏幕上输出 42。图的下方另有一条，画出这些东西在进程内存里的实际位置：内置类、Calc 的类结构、给主线程留的 512 KiB 栈和 Calc 对象依次排在 vm_alloc 的同一块 1 MiB 内存里，class 文件的缓冲区另外分配。</desc>' % (n, STEP_SEC),
           '<style><![CDATA[' + CSS + ']]></style>',
           '<defs><marker id="aam" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="6" markerHeight="6" orient="auto-start-reverse"><path d="M0 0L10 5L0 10Z" fill="#C2680A"/></marker></defs>']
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
