#!/usr/bin/env python3
"""Cut the code shown in the book out of the sources, so that it cannot drift.

Each line of snippets.txt is
    id | file                      a whole function or type named id
    id | file | name               the same with another name
    id | file | first >> last      from the line containing `first` to the next
                                   one containing `last`; `func>first` searches
                                   from that function on, `func>` starts with it,
                                   and `last +2` adds two lines
Files are relative to user/mygres, or to the repository if they start with /.
The statements that only write the trace log (utils/trace.c) are left out.
Writes code/<id>.tex, which \\src{id} includes.  Fails if anything is missing."""
import os, re, sys

here = os.path.dirname(os.path.abspath(__file__))
root = os.path.join(here, "..", "user", "mygres")
out = os.path.join(here, "code")
errors = []


def definition(lines, name):
    """[first, last] of a function, struct, enum or #define block."""
    word = re.escape(name)
    for i, line in enumerate(lines):
        if re.match(word + r"\(", line):                    # function, type above
            first = i - 1
        elif re.match(r"(static )?(struct|enum) (%s) (\w+\[\] = )?\{" % word, line):
            first = i
        else:
            continue
        for j in range(i, len(lines)):
            if lines[j].startswith("}"):
                return first, j
    return None


def without_trace(lines):
    """[(line number, line)] without the statements for the trace log."""
    kept, i = [], 0
    while i < len(lines):
        word = lines[i].strip()
        if word.startswith("TRACE("):
            if re.match(r"(if|else if)\(.*\)$", kept[-1][1].strip()):
                kept.pop()
            while not lines[i].rstrip().endswith(");"):
                i += 1
        elif word == "if(trace_enabled()){":
            end = lines[i].replace("if(trace_enabled()){", "}")
            while lines[i] != end:
                i += 1
        elif not re.match(r"trace_(flush|start)\(|uint64 trace_from\b", word):
            kept.append((i + 1, lines[i]))
        i += 1
    return kept


def find(lines, text, start, unique):
    hits = [i for i in range(start, len(lines)) if text in lines[i]]
    if not hits or (unique and len(hits) > 1):
        return None
    return hits[0]


def main():
    os.makedirs(out, exist_ok=True)
    for old in os.listdir(out):
        os.remove(os.path.join(out, old))
    for entry in open(os.path.join(here, "snippets.txt")):
        entry = entry.strip()
        if not entry or entry.startswith("#"):
            continue
        part = [p.strip() for p in entry.split(" | ", 2)]
        name, path = part[0], part[1]
        base = root
        if path.startswith("/"):                            # from the repository
            base, path = os.path.join(here, ".."), path[1:]
        lines = open(os.path.join(base, path)).read().split("\n")
        kept = list(enumerate(lines, 1))
        if path.endswith(".c") and base == root and path != "utils/trace.c":
            kept = without_trace(lines)
        number, lines = [n for n, _ in kept], [l for _, l in kept]
        if len(part) == 3 and " >> " in part[2]:
            first, last = part[2].split(" >> ")
            start = more = 0
            m = re.match(r"(.*) \+(\d+)$", last)
            if m:
                last, more = m.group(1), int(m.group(2))
            if ">" in first and definition(lines, first.split(">", 1)[0]):
                func, first = first.split(">", 1)
                start = definition(lines, func)[0]
            a = find(lines, first, start, start == 0)
            b = a if a is None else find(lines, last, a, False)
            span = None if a is None or b is None else (a, b + more)
        else:
            span = definition(lines, part[2] if len(part) == 3 else name)
        if span is None:
            errors.append(entry)
            continue
        text = lines[span[0]:span[1] + 1]
        indent = min((len(l) - len(l.lstrip()) for l in text if l.strip()), default=0)
        with open(os.path.join(out, name + ".c"), "w") as f:
            f.write("\n".join(l[indent:] for l in text) + "\n")
        with open(os.path.join(out, name + ".tex"), "w") as f:
            first = number[span[0]]
            jumps = "".join("\\ifnum\\value{lstnumber}>%d +%d\\fi" %
                            (first + i - span[0] - 1, number[i] - number[i - 1] - 1)
                            for i in range(span[0] + 1, span[1] + 1)
                            if number[i] != number[i - 1] + 1)
            listing = ("\\lstinputlisting[style=xsrc,firstnumber=%d,title={\\srctitle{%s}{%d}}]{code/%s.c}"
                       % (first, path, first, name))
            if jumps:                                       # number lines as in the file
                listing = ("{\\def\\thelstnumber{\\the\\numexpr\\value{lstnumber}%s\\relax}%%\n%s}"
                           % (jumps, listing))
            f.write(listing + "%\n")
    used = set()
    for f in os.listdir(os.path.join(here, "chapters")):
        if f.endswith(".tex"):
            used |= set(re.findall(r"\\src\{([^}]*)\}", open(os.path.join(here, "chapters", f)).read()))
    have = {f[:-4] for f in os.listdir(out) if f.endswith(".tex")}
    for name in sorted(used - have):
        errors.append("used but not in snippets.txt: " + name)
    for name in sorted(have - used):
        print("not used:", name)
    for e in errors:
        print("extract.py: not found or ambiguous:", e, file=sys.stderr)
    print("%d snippets" % len(have))
    return bool(errors)


sys.exit(main())
