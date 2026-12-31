# Shared by ll1.py and lr.py: the lexer, the tree format and the grammars.
#
# The language is the statement and expression part of what mjavac accepts
# (javac/mjavac.c, parse_stmt and below), without for/do/switch/try/
# synchronized/throw/print and without string and char literals.
#
# A syntax tree is written as one line of text, for example
#
#   (if (bin < (name i) (name n)) (assign (name sum) (bin + ...)) -)
#
# rd_dump.c prints the tree that mjavac's own parser builds in the same
# format, so two parsers agree when their lines are equal.

KEYWORDS = {'if': 'IF', 'else': 'ELSE', 'while': 'WHILE', 'return': 'RETURN',
            'new': 'NEW', 'true': 'TRUE', 'false': 'FALSE', 'null': 'NULL',
            'this': 'THIS'}
OPS2 = ['==', '!=', '<=', '>=', '&&', '||', '++', '--', '+=', '-=', '*=', '/=']
BINOPS = ['||', '&&', '==', '!=', '<', '<=', '>', '>=', '+', '-', '*', '/', '%']


def lex(src):
    """Return a list of (kind, text); the last one is ('$', '$')."""
    toks = []
    i = 0
    while i < len(src):
        c = src[i]
        if c.isspace():
            i += 1
        elif src.startswith('//', i):
            while i < len(src) and src[i] != '\n':
                i += 1
        elif c.isalpha() or c in '_$':
            j = i
            while j < len(src) and (src[j].isalnum() or src[j] in '_$'):
                j += 1
            toks.append((KEYWORDS.get(src[i:j], 'ID'), src[i:j]))
            i = j
        elif c.isdigit():
            j = i
            while j < len(src) and src[j].isdigit():
                j += 1
            toks.append(('NUM', src[i:j]))
            i = j
        elif src[i:i + 2] in OPS2:
            two = src[i:i + 2]
            kind = 'INC' if two in ('++', '--') else 'AOP' if two in ('+=', '-=', '*=', '/=') else two
            toks.append((kind, two))
            i += 2
        elif c in '{}()[];,.=<>+-*/%!?:':
            toks.append((c, c))
            i += 1
        else:
            raise SyntaxError('unexpected character %r' % c)
    toks.append(('$', '$'))
    return toks


# ---------------------------------------------------------------- tree text

def ctype(t):
    """Foo[][] -> the name mjavac's parse_type() gives it."""
    base, dims = (t[:t.index('[')], t[t.index('['):]) if '[' in t else (t, '')
    if base in ('int', 'char', 'short', 'byte'):
        base = 'int'
    return base + dims


def var(ty, name, init):
    return '(var %s %s %s)' % (ctype(ty), name, init or '-')


def call(name, recv, args):
    return '(call %s %s%s)' % (name, recv or '-', ''.join(' ' + a for a in args))


def new(cls, args):
    return '(new %s%s)' % (cls, ''.join(' ' + a for a in args))


def block(stmts):
    return '(block%s)' % ''.join(' ' + s for s in stmts)


def aop(a, op, b):
    return '(assign %s (bin %s %s %s))' % (a, op[0], a, b)


def inc(a, op):
    return '(assign1 %s (bin %s %s (num 1)))' % (a, op[0], a)


def exprstmt(e):
    if not (e.startswith('(call ') or e.startswith('(new ')):
        raise SyntaxError('not a statement')
    return '(expr %s)' % e


# ---------------------------------------------------------------- grammars
#
# Grammar text: one rule per line, "lhs : alt | alt", an empty alt is
# written "eps".  A rule may be continued on lines starting with "|".

def rules(text):
    prods = []
    lhs = None
    for line in text.strip().split('\n'):
        line = line.strip()
        if not line or line.startswith('--'):
            continue
        if line.startswith('|') and not line.startswith('||'):
            body = line[1:]
        else:
            lhs, body = line.split(' : ', 1)
            lhs = lhs.strip()
        for alt in split_alts(body):
            syms = alt.split()
            prods.append((lhs, tuple(s for s in syms if s != 'eps')))
    return prods


def split_alts(body):
    """Split on a lone '|'; the token '||' is an operator, not a separator."""
    alts, cur = [], []
    for w in body.split():
        if w == '|':
            alts.append(' '.join(cur))
            cur = []
        else:
            cur.append(w)
    alts.append(' '.join(cur))
    return alts


# G0: the grammar as one would write it from the Java text book.
# A declaration starts with a type, a type is a name with brackets,
# an expression may also be a name with brackets.
G0 = rules('''
prog    : stmts
stmts   : eps | stmts stmt
stmt    : block | IF ( expr ) stmt | IF ( expr ) stmt ELSE stmt
        | WHILE ( expr ) stmt | RETURN ; | RETURN expr ; | ; | simple ;
block   : { stmts }
simple  : type ID | type ID = expr | expr = expr | expr AOP expr | expr INC | expr
type    : ID | type [ ]
expr    : or | or ? expr : expr
or      : and | or || and
and     : eq | and && eq
eq      : rel | eq == rel | eq != rel
rel     : add | rel < add | rel <= add | rel > add | rel >= add
add     : mul | add + mul | add - mul
mul     : unary | mul * unary | mul / unary | mul % unary
unary   : ! unary | - unary | postfix
postfix : primary | postfix . ID | postfix . ID ( args ) | postfix [ expr ]
primary : NUM | TRUE | FALSE | NULL | THIS | ID | ID ( args ) | ( expr )
        | NEW ID ( args ) | NEW ID [ expr ]
args    : eps | arglist
arglist : expr | arglist , expr
''')

# G1: the same language, rewritten so that one token of lookahead is enough
# for an LR parser.  A bare name is no longer reduced to "type" or to
# "primary" before the parser has seen what follows the bracket.
# The third field is the action: it gets the values of the right-hand side.
_id = lambda v: v[0]
_bin = lambda v: '(bin %s %s %s)' % (v[1], v[0], v[2])
G1A = [
    ('prog', 'stmts', _id),
    ('stmts', 'eps', lambda v: []),
    ('stmts', 'stmts stmt', lambda v: v[0] + [v[1]]),
    ('stmt', 'block', _id),
    ('stmt', 'IF ( expr ) stmt', lambda v: '(if %s %s -)' % (v[2], v[4])),
    ('stmt', 'IF ( expr ) stmt ELSE stmt', lambda v: '(if %s %s %s)' % (v[2], v[4], v[6])),
    ('stmt', 'WHILE ( expr ) stmt', lambda v: '(while %s %s)' % (v[2], v[4])),
    ('stmt', 'RETURN ;', lambda v: '(return -)'),
    ('stmt', 'RETURN expr ;', lambda v: '(return %s)' % v[1]),
    ('stmt', ';', lambda v: '(block)'),
    ('stmt', 'simple ;', _id),
    ('block', '{ stmts }', lambda v: block(v[1])),
    ('simple', 'ID ID', lambda v: var(v[0], v[1], None)),
    ('simple', 'ID ID = expr', lambda v: var(v[0], v[1], v[3])),
    ('simple', 'ID dims ID', lambda v: var(v[0] + v[1], v[2], None)),
    ('simple', 'ID dims ID = expr', lambda v: var(v[0] + v[1], v[2], v[4])),
    ('simple', 'expr = expr', lambda v: '(assign %s %s)' % (v[0], v[2])),
    ('simple', 'expr AOP expr', lambda v: aop(v[0], v[1], v[2])),
    ('simple', 'expr INC', lambda v: inc(v[0], v[1])),
    ('simple', 'expr', lambda v: exprstmt(v[0])),
    ('dims', '[ ]', lambda v: '[]'),
    ('dims', 'dims [ ]', lambda v: v[0] + '[]'),
    ('expr', 'or', _id),
    ('expr', 'or ? expr : expr', lambda v: '(cond %s %s %s)' % (v[0], v[2], v[4])),
    ('or', 'and', _id), ('or', 'or || and', _bin),
    ('and', 'eq', _id), ('and', 'and && eq', _bin),
    ('eq', 'rel', _id), ('eq', 'eq == rel', _bin), ('eq', 'eq != rel', _bin),
    ('rel', 'add', _id), ('rel', 'rel < add', _bin), ('rel', 'rel <= add', _bin),
    ('rel', 'rel > add', _bin), ('rel', 'rel >= add', _bin),
    ('add', 'mul', _id), ('add', 'add + mul', _bin), ('add', 'add - mul', _bin),
    ('mul', 'unary', _id), ('mul', 'mul * unary', _bin), ('mul', 'mul / unary', _bin),
    ('mul', 'mul % unary', _bin),
    ('unary', '! unary', lambda v: '(not %s)' % v[1]),
    ('unary', '- unary', lambda v: '(neg %s)' % v[1]),
    ('unary', 'postfix', _id),
    # a bare name, or a primary that is "not just a name"
    ('postfix', 'ID', lambda v: '(name %s)' % v[0]),
    ('postfix', 'pnn', _id),
    ('pnn', 'NUM', lambda v: '(num %d)' % int(v[0])),
    ('pnn', 'TRUE', lambda v: '(bool 1)'),
    ('pnn', 'FALSE', lambda v: '(bool 0)'),
    ('pnn', 'NULL', lambda v: 'null'),
    ('pnn', 'THIS', lambda v: 'this'),
    ('pnn', 'ID ( args )', lambda v: call(v[0], None, v[2])),
    ('pnn', '( expr )', lambda v: v[1]),
    ('pnn', 'NEW ID ( args )', lambda v: new(v[1], v[3])),
    ('pnn', 'NEW ID [ expr ]', lambda v: '(newarr %s %s)' % (v[1], v[3])),
    ('pnn', 'postfix . ID', lambda v: '(field %s %s)' % (v[0], v[2])),
    ('pnn', 'postfix . ID ( args )', lambda v: call(v[2], v[0], v[4])),
    ('pnn', 'ID [ expr ]', lambda v: '(index (name %s) %s)' % (v[0], v[2])),
    ('pnn', 'pnn [ expr ]', lambda v: '(index %s %s)' % (v[0], v[2])),
    ('args', 'eps', lambda v: []),
    ('args', 'arglist', _id),
    ('arglist', 'expr', lambda v: [v[0]]),
    ('arglist', 'arglist , expr', lambda v: v[0] + [v[2]]),
]
G1 = [(l, tuple(s for s in r.split() if s != 'eps')) for l, r, _ in G1A]
G1_ACTIONS = [a for _, _, a in G1A]

# GLL: the same language once more, for a top-down parser that looks at one
# token.  No rule may start with itself, and two alternatives of a rule may
# not start with the same token, so:
#   a + b + c   becomes   add : mul add_   add_ : + mul add_ | eps
#   a statement that starts with a name is split by what comes after the name
#   everything an expression can start with except a name is listed again
#   (the rules ending in _n)
# Words starting with # are actions; they work on a stack of values.
# Matching ID, NUM, AOP, INC or a binary operator pushes its text.
GLL = rules('''
prog     : stmt #emit prog | eps
stmt     : block | IF ( expr ) stmt elseopt #if | WHILE ( expr ) stmt #while
         | RETURN retopt ; #return | ; #empty | simple ;
elseopt  : ELSE stmt | #none
retopt   : expr | #none
block    : { #mark stmts } #block
stmts    : stmt stmts | eps
simple   : ID after_id | expr_n stail
after_id : ID initopt #var | [ after_lb | ( #mark args ) #call0 rest stail
         | #name rest1 stail
after_lb : ] #dim dimsmore ID initopt #var | #name expr ] #index rest stail
dimsmore : [ ] #dim dimsmore | eps
initopt  : = expr | #none
stail    : = expr #assign | AOP expr #aop | INC #inc | #exprstmt
rest     : ptail mul_ add_ rel_ eq_ and_ or_ cond_
rest1    : ptail1 mul_ add_ rel_ eq_ and_ or_ cond_
ptail    : . ID mtail ptail | [ expr ] #index ptail | eps
ptail1   : . ID mtail ptail | eps
mtail    : ( #mark args ) #callm | #field
expr     : or cond_
cond_    : ? expr : expr #cond | eps
or       : and or_
or_      : || and #bin or_ | eps
and      : eq and_
and_     : && eq #bin and_ | eps
eq       : rel eq_
eq_      : == rel #bin eq_ | != rel #bin eq_ | eps
rel      : add rel_
rel_     : < add #bin rel_ | <= add #bin rel_ | > add #bin rel_ | >= add #bin rel_ | eps
add      : mul add_
add_     : + mul #bin add_ | - mul #bin add_ | eps
mul      : unary mul_
mul_     : * unary #bin mul_ | / unary #bin mul_ | % unary #bin mul_ | eps
unary    : ! unary #not | - unary #neg | postfix
postfix  : primary ptail
primary  : ID idtail | primary_n
idtail   : ( #mark args ) #call0 | #name
primary_n : NUM #num | TRUE #true | FALSE #false | NULL #null | THIS #this
         | ( expr ) | NEW ID newtail
newtail  : ( #mark args ) #new | [ expr ] #newarr
args     : expr argsmore | eps
argsmore : , expr argsmore | eps
expr_n   : or_n cond_
or_n     : and_n or_
and_n    : eq_n and_
eq_n     : rel_n eq_
rel_n    : add_n rel_
add_n    : mul_n add_
mul_n    : unary_n mul_
unary_n  : ! unary #not | - unary #neg | primary_n ptail
''')
