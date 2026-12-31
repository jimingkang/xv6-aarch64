#!/usr/bin/env python3
# Random statements of the subset, one per line.  Same seed, same output.
#
#   python3 gen_tests.py [count] [seed]
import random
import sys

NAMES = ['a', 'b', 'i', 'n', 'sum', 'buf', 'obj', 'x1', 'tmp', 'len_']
TYPES = ['int', 'boolean', 'long', 'char', 'Foo', 'Box']
METHODS = ['get', 'put', 'size', 'run']
BINOPS = ['||', '&&', '==', '!=', '<', '<=', '>', '>=', '+', '-', '*', '/', '%']
r = random.Random()


def args(d):
    return ' , '.join(expr(d - 1) for _ in range(r.choice([0, 0, 1, 1, 2, 3])))


def primary(d):
    k = r.randrange(12 if d > 0 else 5)
    if k < 2: return r.choice(NAMES)
    if k == 2: return str(r.randrange(100000))
    if k == 3: return r.choice(['true', 'false', 'null', 'this'])
    if k == 4: return r.choice(NAMES)
    if k == 5: return '( %s )' % expr(d - 1)
    if k == 6: return '%s ( %s )' % (r.choice(METHODS), args(d))
    if k == 7: return 'new %s ( %s )' % (r.choice(TYPES[4:]), args(d))
    if k == 8: return 'new %s [ %s ]' % (r.choice(TYPES), expr(d - 1))
    if k == 9: return '%s . %s' % (postfix(d - 1), r.choice(NAMES))
    if k == 10: return '%s . %s ( %s )' % (postfix(d - 1), r.choice(METHODS), args(d))
    return '%s [ %s ]' % (postfix(d - 1), expr(d - 1))


postfix = primary


def unary(d):
    k = r.randrange(10)
    if d > 0 and k == 0: return '! ' + unary(d - 1)
    if d > 0 and k == 1: return '- ' + unary(d - 1)
    return primary(d)


def expr(d):
    if d <= 0 or r.randrange(3) == 0:
        return unary(d)
    k = r.randrange(12)
    if k == 0:
        return '%s ? %s : %s' % (binary(d - 1), expr(d - 1), expr(d - 1))
    return binary(d)


def binary(d):
    if d <= 0 or r.randrange(4) == 0:
        return unary(d)
    return '%s %s %s' % (binary(d - 1), r.choice(BINOPS), binary(d - 1))


def lvalue(d):
    k = r.randrange(4)
    if k == 0: return r.choice(NAMES)
    if k == 1: return '%s [ %s ]' % (r.choice(NAMES), expr(d - 1))
    if k == 2: return '%s . %s' % (postfix(d - 1), r.choice(NAMES))
    return '%s [ %s ]' % (postfix(d - 1), expr(d - 1))


def callexpr(d):
    k = r.randrange(3)
    if k == 0: return '%s ( %s )' % (r.choice(METHODS), args(d))
    if k == 1: return '%s . %s ( %s )' % (postfix(d - 1), r.choice(METHODS), args(d))
    return 'new %s ( %s )' % (r.choice(TYPES[4:]), args(d))


def stmt(d):
    k = r.randrange(16 if d > 0 else 10)
    if k == 0: return '%s %s ;' % (r.choice(TYPES), r.choice(NAMES))
    if k == 1: return '%s %s = %s ;' % (r.choice(TYPES), r.choice(NAMES), expr(d))
    if k == 2: return '%s %s %s%s ;' % (r.choice(TYPES), '[ ] ' * r.choice([1, 1, 2]), r.choice(NAMES),
                                        r.choice(['', ' = ' + expr(d)]))
    if k in (3, 4): return '%s = %s ;' % (lvalue(d), expr(d))
    if k == 5: return '%s %s %s ;' % (lvalue(d), r.choice(['+=', '-=', '*=', '/=']), expr(d))
    if k == 6: return '%s %s ;' % (lvalue(d), r.choice(['++', '--']))
    if k == 7: return callexpr(d) + ' ;'
    if k == 8: return r.choice(['return ;', 'return %s ;' % expr(d)])
    if k == 9: return ';'
    if k in (10, 11): return 'if ( %s ) %s' % (expr(d), stmt(d - 1))
    if k == 12: return 'if ( %s ) %s else %s' % (expr(d), stmt(d - 1), stmt(d - 1))
    if k == 13: return 'while ( %s ) %s' % (expr(d), stmt(d - 1))
    return '{ %s }' % ' '.join(stmt(d - 1) for _ in range(r.randrange(4)))


if __name__ == '__main__':
    count = int(sys.argv[1]) if len(sys.argv) > 1 else 2000
    r.seed(int(sys.argv[2]) if len(sys.argv) > 2 else 1)
    for _ in range(count):
        print(stmt(r.choice([1, 2, 3, 4])))
