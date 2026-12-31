#!/usr/bin/env python3
# LL(1): build the predictive table from FIRST and FOLLOW, then parse with
# an explicit stack instead of recursive calls.
#
#   python3 ll1.py                 table size and conflicts for G0 and GLL
#   python3 ll1.py -t 'x = 1;'     parse one piece of text, print every step
#   python3 ll1.py FILE            print one tree per statement
import sys
from grammar import lex, BINOPS, G0, GLL, var, call, new, block, aop, inc, exprstmt

EPS = ''
PUSH = set(['ID', 'NUM', 'AOP', 'INC'] + BINOPS)
is_action = lambda s: s.startswith('#')


class LL1:
    def __init__(self, prods):
        self.prods = prods
        self.start = prods[0][0]
        self.nts = []
        for lhs, _ in prods:
            if lhs not in self.nts:
                self.nts.append(lhs)
        self.first = {n: set() for n in self.nts}
        self.follow = {n: set() for n in self.nts}
        self.follow[self.start].add('$')
        self.compute_first()
        self.compute_follow()
        self.build_table()

    def first_of(self, syms):
        """FIRST of a string of symbols; contains EPS if it can be empty."""
        out = set()
        for s in syms:
            if is_action(s):
                continue
            if s not in self.first:           # a token
                out.add(s)
                return out
            out |= self.first[s] - {EPS}
            if EPS not in self.first[s]:
                return out
        out.add(EPS)
        return out

    def compute_first(self):
        changed = True
        while changed:
            changed = False
            for lhs, rhs in self.prods:
                f = self.first_of(rhs)
                if not f <= self.first[lhs]:
                    self.first[lhs] |= f
                    changed = True

    def compute_follow(self):
        changed = True
        while changed:
            changed = False
            for lhs, rhs in self.prods:
                for i, s in enumerate(rhs):
                    if s not in self.follow:
                        continue
                    f = self.first_of(rhs[i + 1:])
                    add = (f - {EPS}) | (self.follow[lhs] if EPS in f else set())
                    if not add <= self.follow[s]:
                        self.follow[s] |= add
                        changed = True

    def build_table(self):
        """table[(nonterminal, token)] = rule number.  On a conflict the
        rule written first wins; every conflict is recorded."""
        self.table = {}
        self.conflicts = []
        self.left_recursive = sorted({l for l, r in self.prods
                                      if [s for s in r if not is_action(s)][:1] == [l]})
        for n, (lhs, rhs) in enumerate(self.prods):
            f = self.first_of(rhs)
            look = (f - {EPS}) | (self.follow[lhs] if EPS in f else set())
            for t in look:
                if (lhs, t) in self.table:
                    self.conflicts.append((lhs, t, self.table[(lhs, t)], n))
                else:
                    self.table[(lhs, t)] = n

    def report(self, name):
        terms = {t for _, t in self.table}
        print('%s: %d rules, %d nonterminals, %d tokens' % (name, len(self.prods), len(self.nts), len(terms)))
        print('  table: %d of %d cells filled' % (len(self.table), len(self.nts) * len(terms)))
        if self.left_recursive:
            print('  left recursive (a top-down parser would loop forever): ' + ' '.join(self.left_recursive))
        cells = sorted({(l, t) for l, t, _, _ in self.conflicts})
        print('  conflicts: %d cells' % len(cells))
        by = {}
        for l, t in cells:
            by.setdefault(l, []).append(t)
        for l in by:
            print('    %-9s on  %s' % (l, ' '.join(sorted(by[l]))))


# ---------------------------------------------------------------- actions

MARK = object()


def pop_list(st):
    out = []
    while st[-1] is not MARK:
        out.append(st.pop())
    st.pop()
    return out[::-1]


def act(name, st, out):
    p = st.pop
    if name == '#emit': out.append(p())
    elif name == '#mark': st.append(MARK)
    elif name == '#none': st.append(None)
    elif name == '#empty': st.append('(block)')
    elif name == '#block': st.append(block(pop_list(st)))
    elif name == '#if': e = p(); s = p(); c = p(); st.append('(if %s %s %s)' % (c, s, e or '-'))
    elif name == '#while': s = p(); c = p(); st.append('(while %s %s)' % (c, s))
    elif name == '#return': e = p(); st.append('(return %s)' % (e or '-'))
    elif name == '#var': i = p(); n = p(); t = p(); st.append(var(t, n, i))
    elif name == '#dim': st[-1] += '[]'
    elif name == '#name': st[-1] = '(name %s)' % st[-1]
    elif name == '#num': st[-1] = '(num %d)' % int(st[-1])
    elif name == '#true': st.append('(bool 1)')
    elif name == '#false': st.append('(bool 0)')
    elif name == '#null': st.append('null')
    elif name == '#this': st.append('this')
    elif name == '#call0': a = pop_list(st); n = p(); st.append(call(n, None, a))
    elif name == '#callm': a = pop_list(st); m = p(); r = p(); st.append(call(m, r, a))
    elif name == '#field': m = p(); r = p(); st.append('(field %s %s)' % (r, m))
    elif name == '#index': i = p(); a = p(); st.append('(index %s %s)' % (a, i))
    elif name == '#new': a = pop_list(st); c = p(); st.append(new(c, a))
    elif name == '#newarr': n = p(); c = p(); st.append('(newarr %s %s)' % (c, n))
    elif name == '#assign': b = p(); a = p(); st.append('(assign %s %s)' % (a, b))
    elif name == '#aop': b = p(); o = p(); a = p(); st.append(aop(a, o, b))
    elif name == '#inc': o = p(); a = p(); st.append(inc(a, o))
    elif name == '#exprstmt': st.append(exprstmt(p()))
    elif name == '#bin': r = p(); o = p(); l = p(); st.append('(bin %s %s %s)' % (o, l, r))
    elif name == '#not': st.append('(not %s)' % p())
    elif name == '#neg': v = p(); p(); st.append('(neg %s)' % v)
    elif name == '#cond': c = p(); b = p(); a = p(); st.append('(cond %s %s %s)' % (a, b, c))
    else: raise KeyError(name)


def parse(g, toks, trace=False):
    """The whole parser: a stack of symbols still to be matched."""
    stack = ['$', g.start]
    vals, out = [], []
    pos = 0
    step = 0
    while stack:
        top = stack.pop()
        kind, text = toks[pos]
        if is_action(top):
            act(top, vals, out)
            continue
        step += 1
        if top not in g.first:                       # a token: must match
            if top != kind:
                raise SyntaxError("expected '%s' but found '%s'" % (top, text))
            if trace:
                print('%4d  %-46s %-8s match' % (step, show(stack + [top]), text))
            if kind in PUSH:
                vals.append(text)
            pos += 1
        else:                                        # a nonterminal: look it up
            n = g.table.get((top, kind))
            if n is None:
                raise SyntaxError("unexpected '%s' while reading %s" % (text, top))
            rhs = g.prods[n][1]
            if trace:
                print('%4d  %-46s %-8s %s -> %s' % (step, show(stack + [top]), text, top,
                      ' '.join(s for s in rhs if not is_action(s)) or 'eps'))
            stack.extend(reversed(rhs))
    return out


def show(stack):
    s = ' '.join(x for x in reversed(stack) if not is_action(x))
    return s if len(s) <= 46 else s[:43] + '...'


if __name__ == '__main__':
    g = LL1(GLL)
    if len(sys.argv) == 1:
        LL1(G0).report('G0 (the grammar as first written)')
        print()
        g.report('GLL (rewritten for LL(1))')
    elif sys.argv[1] == '-t':
        print('step  %-46s %-8s action' % ('stack (top on the left)', 'token'))
        for line in parse(g, lex(sys.argv[2]), trace=True):
            print(line)
    else:
        for line in parse(g, lex(open(sys.argv[1]).read())):
            print(line)
