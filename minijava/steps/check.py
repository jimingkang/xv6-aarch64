#!/usr/bin/env python3
# 核对这六个步骤。分三部分：
#   一、源码：说是“和 mjavac.c 一字不差”的函数，真的逐字相同；
#             说是“删减版”的函数，每一行都能在 mjavac.c 的同名函数里按顺序找到。
#   二、相邻两步：后一步对前一步能接受的输入，造出完全相同的树。
#   三、最后一步：和真正的 mjavac.c（原样 #include 进来）对同一批 .java 文件给出相同的结果。
# 用法：先 make，再 python3 check.py（或者直接 make check）
import os, re, subprocess, sys, tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
MJAVAC = os.path.join(HERE, '..', 'javac', 'mjavac.c')
EXAMPLES = os.path.join(HERE, '..', 'examples')
STEPS = ['1-lexer', '2-six-rules', '3-precedence', '4-expressions', '5-statements', '6-classes']
nfail = 0
nok = 0

def ok(cond, what):
    global nfail, nok
    if cond:
        nok += 1
    else:
        nfail += 1
        print('  不一致：' + what)

def say(before, text):
    # 这一段没有新的不一致，才打印“相同”的那一句
    if nfail == before:
        print(text)

def read(path):
    with open(path, encoding='utf-8') as f:
        return f.read()

def funcs(path):
    """函数名 -> 函数全文（从 static 那一行到单独的 } 那一行）。"""
    lines = read(path).split('\n')
    out = {}
    i = 0
    while i < len(lines):
        m = re.match(r'^([a-z_0-9]+)\(.*\)$', lines[i])
        if m and i > 0 and re.match(r'^(static|int)\b', lines[i - 1]):
            j = i
            while lines[j] != '}':
                j += 1
            out[m.group(1)] = '\n'.join(lines[i - 1:j + 1])
            i = j
        i += 1
    return out

REAL = funcs(MJAVAC)
REAL_LINES = set(read(MJAVAC).split('\n'))
HELPERS = [l for l in read(MJAVAC).split('\n')
           if re.match(r'^static .*\b(peek|peekn|next|isn|is|accept|expect)\(', l)]
assert len(HELPERS) == 7

# ---------------------------------------------------------------- 一、源码
BASE = ['die', 'xcalloc']
EXPRS = ['parse_args', 'parse_primary', 'parse_unary', 'prec', 'parse_binary', 'parse_expr']
STMTS = ['parse_type', 'looks_like_decl', 'parse_block', 'parse_simple', 'parse_stmt']
SAME = {
    '1-lexer': BASE,
    '2-six-rules': BASE + ['mk'],
    '3-precedence': BASE + ['xstrdup', 'mk', 'parse_unary', 'prec', 'parse_binary'],
    '4-expressions': BASE + ['xstrdup', 'vpush', 'lex', 'ident', 'mk'] + EXPRS,
    '5-statements': BASE + ['xstrdup', 'vpush', 'lex', 'ident', 'mk'] + EXPRS + STMTS,
    '6-classes': BASE + ['xstrdup', 'vpush', 'lex', 'ident', 'mk', 'findclass'] + EXPRS + STMTS
                 + ['skip_throws', 'parse_params', 'parse_class'],
}
# 删减版：步骤里的函数 -> mjavac.c 里的函数，以及为了把删掉的地方接上而改写的那几行
CUT_PRIMARY = ['else if(t->kind == T_ID){', 'n = mk(E_NAME, t->line); n->name = t->text;']
SUBSET = {
    '1-lexer': [('lex', 'lex', ['else break;'])],
    '2-six-rules': [('lex', 'lex', ['else break;']), ('parse_factor', 'parse_primary', CUT_PRIMARY)],
    '3-precedence': [('lex', 'lex', ['else break;']), ('parse_primary', 'parse_primary', CUT_PRIMARY),
                     ('parse_expr', 'parse_expr', [])],
}

def body(text):
    return [l.strip() for l in text.split('\n')[2:] if l.strip()]

print('一、源码和 mjavac.c 对照')
for step in STEPS:
    mine = funcs(os.path.join(HERE, step + '.c'))
    for name in SAME[step]:
        ok(mine.get(name) == REAL[name], '%s.c 的 %s() 和 mjavac.c 不同' % (step, name))
    if step != '1-lexer':
        text = read(os.path.join(HERE, step + '.c')).split('\n')
        for h in HELPERS:
            ok(h in text, '%s.c 缺少这一行：%s' % (step, h))
    for name, realname, allowed in SUBSET.get(step, []):
        want = body(REAL[realname])
        pos = 0
        for l in body(mine[name]):
            if l in allowed:
                continue
            if l in want[pos:]:
                pos = want.index(l, pos) + 1
            else:
                ok(False, '%s.c 的 %s()：这一行不在 mjavac.c 的 %s() 里（或者顺序不对）：%s' % (step, name, realname, l))
        ok(True, '')
    print('  %-14s 一字不差的函数 %2d 个%s' % (
        step, len(SAME[step]),
        '，删减版 %d 个' % len(SUBSET[step]) if step in SUBSET else ''))
# 第 6 步里，mjavac.c 的整个语法分析部分是连续的一整块
real = read(MJAVAC).split('\n')
a = real.index('// ================================================================ parser')
b = real.index('// ================================================================ built-in library model')
block = '\n'.join(real[a:b]).rstrip('\n')
ok(block in read(os.path.join(HERE, '6-classes.c')), '6-classes.c 里找不到 mjavac.c 的整个 parser 部分')
print('  mjavac.c 第 %d–%d 行（整个语法分析部分）原样出现在 6-classes.c 里' % (a + 1, a + 1 + block.count('\n')))

# ---------------------------------------------------------------- 二、相邻两步
def run(step, text=None, args=()):
    p = subprocess.run([os.path.join(HERE, 'build', step)] + list(args), input=text,
                       capture_output=True, text=True)
    return p.returncode, p.stdout, p.stderr

def sexprs(out):
    return [l for l in out.split('\n') if l.startswith('(')]

print('二、相邻两步对照')
tests = {n: read(os.path.join(HERE, 'tests', n + '.txt')) for n in ['exprs-2', 'exprs-3', 'exprs-4', 'stmts-5']}
for name, steps in [('exprs-2', ['2-six-rules', '3-precedence', '4-expressions']),
                    ('exprs-3', ['3-precedence', '4-expressions'])]:
    outs = []
    mark0 = nfail
    for s in steps:
        rc, out, err = run(s, tests[name])
        ok(rc == 0, '%s 处理 %s 时出错：%s' % (s, name, err))
        outs.append(sexprs(out))
    for s, o in zip(steps[1:], outs[1:]):
        ok(o == outs[0], '%s 和 %s 对 tests/%s.txt 造出的树不同' % (s, steps[0], name))
    say(mark0, '  tests/%s.txt：%d 个表达式，%s 的树相同' % (name, len(outs[0]), '、'.join(steps)))
# 第 4 步的表达式 E，写成 x = E; 交给第 5 步
n = 0
mark0 = nfail
for name in ['exprs-2', 'exprs-3', 'exprs-4']:
    rc4, out4, _ = run('4-expressions', tests[name])
    wrapped = ''.join('x = ' + l + '\n' for l in tests[name].split('\n') if l.strip())
    rc5, out5, err5 = run('5-statements', wrapped)
    ok(rc4 == 0 and rc5 == 0, '第 4、5 步处理 %s 时出错：%s' % (name, err5))
    pre = 'assign (name x) = '
    got = [l[len(pre):] for l in out5.split('\n') if l.startswith(pre)]
    ok(got == sexprs(out4), '第 5 步和第 4 步对 tests/%s.txt 造出的表达式树不同' % name)
    n += len(got)
say(mark0, '  %d 个表达式写成 x = E; 以后，5-statements 里的表达式树和 4-expressions 的相同' % n)
# 第 5 步的语句，放进一个方法里交给第 6 步
tmp = tempfile.mkdtemp(prefix='mjsteps-')
wrapped = os.path.join(tmp, 'T.java')
with open(wrapped, 'w') as f:
    f.write('class T { void f() {\n' + tests['stmts-5'] + '} }\n')
mark0 = nfail
rc5, out5, _ = run('5-statements', tests['stmts-5'])
rc6, out6, err6 = run('6-classes', args=[wrapped])
ok(rc5 == 0 and rc6 == 0, '第 5、6 步处理 stmts-5 时出错：%s' % err6)
got = [l[6:] for l in out6.split('\n')[3:] if l]
ok(got == [l for l in out5.split('\n') if l], '第 6 步和第 5 步对 tests/stmts-5.txt 造出的树不同')
say(mark0, '  tests/stmts-5.txt：%d 条语句放进一个方法以后，6-classes 的树和 5-statements 的相同' % len(tests['stmts-5'].strip().split('\n')))

# ---------------------------------------------------------------- 三、和真正的 mjavac.c 对照
print('三、6-classes 和真正的 mjavac.c 对照')
step6 = read(os.path.join(HERE, '6-classes.c'))
mark = [l for l in step6.split('\n') if l.startswith('// ---') and 'check.py' in l]
assert len(mark) == 1
tail = step6[step6.index(mark[0]):]
ref_c = os.path.join(tmp, 'ref.c')
with open(ref_c, 'w') as f:
    f.write('#define main mjavac_main\n#include "%s"\n#undef main\n\n%s' % (os.path.abspath(MJAVAC), tail))
ref = os.path.join(tmp, 'ref')
cc = os.environ.get('CC', 'cc')
p = subprocess.run([cc, '-w', '-O1', '-o', ref, ref_c], capture_output=True, text=True)
if p.returncode:
    print(p.stderr)
    sys.exit('不能编译参照程序')

def both(paths):
    a = subprocess.run([ref] + paths, capture_output=True, text=True)
    b = subprocess.run([os.path.join(HERE, 'build', '6-classes')] + paths, capture_output=True, text=True)
    return a, b

files = sorted(os.path.join(EXAMPLES, f) for f in os.listdir(EXAMPLES) if f.endswith('.java'))
files.append(os.path.join(HERE, 'tests', 'Calc.java'))
nlines = 0
mark0 = nfail
for path in files:
    a, b = both([path])
    ok(a.returncode == 0 and b.returncode == 0, '%s 没有分析成功：%s' % (os.path.basename(path), b.stderr))
    ok(a.stdout == b.stdout, '%s 的树和 mjavac.c 的不同' % os.path.basename(path))
    nlines += b.stdout.count('\n')
say(mark0, '  %d 个 .java 文件（examples/ 加 tests/Calc.java）：树完全相同，一共 %d 行' % (len(files), nlines))
errs = [l for l in read(os.path.join(HERE, 'tests', 'errors.txt')).split('\n') if l.strip()]
nrej = 0
mark0 = nfail
for i, l in enumerate(errs):
    path = os.path.join(tmp, 'E%d.java' % i)
    with open(path, 'w') as f:
        f.write('class E { void f() {\n' + l + '\n} }\n')
    a, b = both([path])
    ok((a.returncode, a.stdout, a.stderr) == (b.returncode, b.stdout, b.stderr),
       '错误的输入 %r：两边的结果不同' % l)
    nrej += a.returncode != 0
say(mark0, '  tests/errors.txt 的 %d 行：两边的退出码和出错信息相同（%d 行被拒绝，%d 行通过了语法分析）'
    % (len(errs), nrej, len(errs) - nrej))

print()
if nfail:
    print('有 %d 处不一致' % nfail)
    sys.exit(1)
print('全部一致（%d 项）' % nok)
