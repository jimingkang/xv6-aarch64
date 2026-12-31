#!/usr/bin/env python3
# The LR family: one automaton (a DFA over the symbols on the stack) and
# three ways to decide when to reduce.
#
#   SLR(1)   LR(0) states, reduce A -> x on every token in FOLLOW(A)
#   LR(1)    every item carries its own lookahead token; many more states
#   LALR(1)  LR(1) states with the same items merged; this is what bison builds
#
#   python3 lr.py                 states and conflicts for G0 and G1
#   python3 lr.py -t 'x = 1;'     parse one piece of text with the LALR table
#   python3 lr.py FILE            print one tree per statement (LALR table)
#   python3 lr.py -y G1           print the grammar as a bison file (no actions)
import sys
from grammar import lex, G0, G1, G1_ACTIONS

EPS = ''


class Grammar:
    def __init__(self, prods):
        self.prods = [("$accept", (prods[0][0],))] + list(prods)
        self.nts = []
        for lhs, _ in self.prods:
            if lhs not in self.nts:
                self.nts.append(lhs)
        self.by_lhs = {n: [i for i, p in enumerate(self.prods) if p[0] == n] for n in self.nts}
        self.terms = sorted({s for _, r in self.prods for s in r if s not in self.by_lhs} | {'$'})
        self.first = {n: set() for n in self.nts}
        changed = True
        while changed:
            changed = False
            for lhs, rhs in self.prods:
                f = self.first_of(rhs)
                if not f <= self.first[lhs]:
                    self.first[lhs] |= f
                    changed = True
        self.follow = {n: set() for n in self.nts}
        self.follow['$accept'].add('$')
        changed = True
        while changed:
            changed = False
            for lhs, rhs in self.prods:
                for i, s in enumerate(rhs):
                    if s in self.follow:
                        f = self.first_of(rhs[i + 1:])
                        add = (f - {EPS}) | (self.follow[lhs] if EPS in f else set())
                        if not add <= self.follow[s]:
                            self.follow[s] |= add
                            changed = True

    def first_of(self, syms):
        out = set()
        for s in syms:
            if s not in self.first:
                out.add(s)
                return out
            out |= self.first[s] - {EPS}
            if EPS not in self.first[s]:
                return out
        out.add(EPS)
        return out


# ---------------------------------------------------------------- LR(0)
# An item is (rule number, position of the dot).

def lr0(g):
    def closure(items):
        items = set(items)
        work = list(items)
        while work:
            p, d = work.pop()
            rhs = g.prods[p][1]
            if d < len(rhs) and rhs[d] in g.by_lhs:
                for q in g.by_lhs[rhs[d]]:
                    if (q, 0) not in items:
                        items.add((q, 0))
                        work.append((q, 0))
        return frozenset(items)

    states = [closure([(0, 0)])]
    index = {states[0]: 0}
    trans = {}
    i = 0
    while i < len(states):
        moves = {}
        for p, d in states[i]:
            rhs = g.prods[p][1]
            if d < len(rhs):
                moves.setdefault(rhs[d], []).append((p, d + 1))
        for sym, kernel in moves.items():
            st = closure(kernel)
            if st not in index:
                index[st] = len(states)
                states.append(st)
            trans[(i, sym)] = index[st]
        i += 1
    return states, trans


def slr_table(g):
    states, trans = lr0(g)
    reduces = []
    for st in states:
        r = {}
        for p, d in st:
            if d == len(g.prods[p][1]):
                for t in g.follow[g.prods[p][0]]:
                    r.setdefault(t, []).append(p)
        reduces.append(r)
    return Table(g, len(states), trans, reduces)


# ---------------------------------------------------------------- LR(1)
# A state maps an item to the set of tokens that may follow it.

def lr1(g):
    def closure(kernel):
        st = {k: set(v) for k, v in kernel.items()}
        work = list(st)
        while work:
            p, d = work.pop()
            rhs = g.prods[p][1]
            if d < len(rhs) and rhs[d] in g.by_lhs:
                f = g.first_of(rhs[d + 1:])
                look = (f - {EPS}) | (st[(p, d)] if EPS in f else set())
                for q in g.by_lhs[rhs[d]]:
                    cur = st.setdefault((q, 0), set())
                    if not look <= cur:
                        cur |= look
                        work.append((q, 0))
        return st

    key = lambda kernel: frozenset((k, frozenset(v)) for k, v in kernel.items())
    k0 = {(0, 0): {'$'}}
    states = [closure(k0)]
    index = {key(k0): 0}
    trans = {}
    i = 0
    while i < len(states):
        moves = {}
        for (p, d), look in states[i].items():
            rhs = g.prods[p][1]
            if d < len(rhs):
                moves.setdefault(rhs[d], {})[(p, d + 1)] = look
        for sym, kernel in moves.items():
            k = key(kernel)
            if k not in index:
                index[k] = len(states)
                states.append(closure(kernel))
            trans[(i, sym)] = index[k]
        i += 1
    return states, trans


def reduces_of(g, st):
    r = {}
    for (p, d), look in st.items():
        if d == len(g.prods[p][1]):
            for t in look:
                r.setdefault(t, []).append(p)
    return r


def lr1_table(g, states=None, trans=None):
    if states is None:
        states, trans = lr1(g)
    return Table(g, len(states), trans, [reduces_of(g, st) for st in states])


def lalr_table(g, states, trans):
    """Merge the LR(1) states that have the same items."""
    core = {}
    merged = []
    where = []
    for st in states:
        c = frozenset(st)
        if c not in core:
            core[c] = len(merged)
            merged.append({k: set() for k in st})
        where.append(core[c])
        for k, v in st.items():
            merged[core[c]][k] |= v
    t2 = {(where[s], sym): where[d] for (s, sym), d in trans.items()}
    return Table(g, len(merged), t2, [reduces_of(g, st) for st in merged])


# ---------------------------------------------------------------- the table

class Table:
    """action[(state, token)] is ('s', state), ('r', rule) or ('acc',).
    goto[(state, nonterminal)] is a state.  A conflict keeps the shift,
    or the rule written first, the way yacc does."""

    def __init__(self, g, nstates, trans, reduces):
        self.g = g
        self.nstates = nstates
        self.action = {}
        self.goto = {}
        self.sr = []
        self.rr = []
        for (s, sym), d in trans.items():
            if sym in g.by_lhs:
                self.goto[(s, sym)] = d
            else:
                self.action[(s, sym)] = ('s', d)
        for s, r in enumerate(reduces):
            for t, ps in r.items():
                ps = sorted(set(ps))
                if len(ps) > 1:
                    self.rr.append((s, t, ps))
                if (s, t) in self.action:
                    self.sr.append((s, t, ps[0]))
                else:
                    self.action[(s, t)] = ('acc',) if ps[0] == 0 else ('r', ps[0])

    def report(self, name):
        print('  %-8s %5d states  %5d table cells  shift/reduce %3d  reduce/reduce %3d'
              % (name, self.nstates, len(self.action) + len(self.goto), len(self.sr), len(self.rr)))

    def explain(self):
        g = self.g
        for s, t, p in self.sr:
            print("    state %d on '%s': shift, or reduce %s -> %s"
                  % (s, t, g.prods[p][0], ' '.join(g.prods[p][1]) or 'eps'))
        for s, t, ps in self.rr:
            print("    state %d on '%s': reduce %s"
                  % (s, t, '  or  '.join('%s -> %s' % (g.prods[p][0], ' '.join(g.prods[p][1])) for p in ps)))


def parse(tab, actions, toks, trace=False):
    """The driver.  The stack holds states; the table says what to do."""
    g = tab.g
    states, vals = [0], []
    pos = 0
    step = 0
    while True:
        kind, text = toks[pos]
        a = tab.action.get((states[-1], kind))
        step += 1
        before = show(states)
        if a is None:
            raise SyntaxError("unexpected '%s'" % text)
        if a[0] == 's':
            if trace:
                print('%4d  %-40s %-6s shift, go to state %d' % (step, before, text, a[1]))
            states.append(a[1])
            vals.append(text)
            pos += 1
        elif a[0] == 'r':
            lhs, rhs = g.prods[a[1]]
            n = len(rhs)
            args = vals[len(vals) - n:]
            if n:
                del states[-n:]
                del vals[-n:]
            vals.append(actions[a[1] - 1](args))
            if trace:
                print('%4d  %-40s %-6s reduce %s -> %s, go to state %d'
                      % (step, before, text, lhs, ' '.join(rhs) or 'eps',
                         tab.goto[(states[-1], lhs)]))
            states.append(tab.goto[(states[-1], lhs)])
        else:
            if trace:
                print('%4d  %-40s %-6s accept' % (step, before, text))
            return vals[0]


def show(states):
    s = ' '.join(str(x) for x in states)
    return s if len(s) <= 40 else '... ' + s[-36:]


# ---------------------------------------------------------------- bison file

NAMES = {'||': 'OROR', '&&': 'ANDAND', '==': 'EQ', '!=': 'NE', '<=': 'LE', '>=': 'GE'}


def bison_file(prods):
    g = Grammar(prods)
    tok = lambda s: s if s in g.by_lhs else NAMES.get(s, s if s.isalpha() else "'%s'" % s)
    named = sorted({tok(t) for t in g.terms if t != '$' and not tok(t).startswith("'")})
    out = ['%token ' + ' '.join(named), '%%']
    for n in g.nts[1:]:
        alts = [' '.join(tok(s) for s in g.prods[i][1]) or '/* empty */' for i in g.by_lhs[n]]
        out.append('%s : %s ;' % (n, '\n  | '.join(alts)))
    return '\n'.join(out) + '\n'


if __name__ == '__main__':
    if len(sys.argv) == 3 and sys.argv[1] == '-y':
        sys.stdout.write(bison_file({'G0': G0, 'G1': G1}[sys.argv[2]]))
    elif len(sys.argv) == 1:
        for name, prods in (('G0 (the grammar as first written)', G0), ('G1 (rewritten for one token of lookahead)', G1)):
            g = Grammar(prods)
            print('%s: %d rules, %d nonterminals, %d tokens' % (name, len(prods), len(g.nts) - 1, len(g.terms)))
            slr_table(g).report('SLR(1)')
            st, tr = lr1(g)
            lr1_table(g, st, tr).report('LR(1)')
            la = lalr_table(g, st, tr)
            la.report('LALR(1)')
            la.explain()
            print()
    else:
        g = Grammar(G1)
        tab = lalr_table(g, *lr1(g))
        if sys.argv[1] == '-t':
            print('step  %-40s %-6s action' % ('stack of states (top on the right)', 'token'))
            for line in parse(tab, G1_ACTIONS, lex(sys.argv[2]), trace=True):
                print(line)
        else:
            for line in parse(tab, G1_ACTIONS, lex(open(sys.argv[1]).read())):
                print(line)
