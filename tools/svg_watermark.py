#!/usr/bin/env python3
"""Add (or refresh) a tiled, rotated text watermark to SVG files.

  python3 tools/svg_watermark.py FILE.svg ...        # default text kangj3289
  python3 tools/svg_watermark.py --text XYZ FILE.svg
  python3 tools/svg_watermark.py --remove FILE.svg

The watermark is one <g id="kj-watermark"> appended just before </svg>: a
pattern of light-grey, -30 degree "kangj3289" covering the whole canvas,
drawn on top but transparent to clicks.  Running it again replaces the old
group, so it is safe to call from the generators after every save.
"""
import re, sys

TEXT = 'kangj3289'
MARK = 'kj-watermark'
GROUP_RE = re.compile(r'\s*<g id="%s".*?</g><!--/%s-->' % (MARK, MARK), re.S)


def canvas(svg):
    head = re.search(r'<svg\b[^>]*>', svg, re.S).group(0)
    vb = re.search(r'viewBox="\s*([-\d.eE]+)[ ,]+([-\d.eE]+)[ ,]+([\d.eE]+)[ ,]+([\d.eE]+)\s*"', head)
    if vb:
        return [float(v) for v in vb.groups()]
    w = re.search(r'\bwidth="([\d.]+)', head)
    h = re.search(r'\bheight="([\d.]+)', head)
    return [0.0, 0.0, float(w.group(1)) if w else 1000.0, float(h.group(1)) if h else 1000.0]


def group(svg, text=TEXT):
    x, y, w, h = canvas(svg)
    size = max(14.0, min(w, h) / 30.0, w / 70.0)      # scale with the figure
    tw, th = size * len(text) * 1.5 + size * 2, size * 7   # two copies per tile, staggered
    return (f'\n<g id="{MARK}" pointer-events="none" aria-hidden="true">'
            f'<defs><pattern id="{MARK}-p" patternUnits="userSpaceOnUse" width="{tw:.0f}" height="{th:.0f}" '
            f'patternTransform="rotate(-30)">'
            f'<text x="{size:.0f}" y="{th / 2:.0f}" font-family="Helvetica, Arial, sans-serif" font-size="{size:.0f}" '
            f'font-weight="bold" fill="#000000" fill-opacity="0.06">{text}</text>'
            f'<text x="{size + tw / 2:.0f}" y="{th - size * 0.6:.0f}" font-family="Helvetica, Arial, sans-serif" font-size="{size:.0f}" '
            f'font-weight="bold" fill="#000000" fill-opacity="0.06">{text}</text>'
            f'</pattern></defs>'
            f'<rect x="{x:g}" y="{y:g}" width="{w:g}" height="{h:g}" fill="url(#{MARK}-p)"/>'
            f'</g><!--/{MARK}-->\n')


def apply(svg, text=TEXT, remove=False):
    svg = GROUP_RE.sub('', svg)
    if remove:
        return svg
    i = svg.rindex('</svg>')
    return svg[:i].rstrip('\n') + group(svg, text) + svg[i:]


def watermark_file(path, text=TEXT, remove=False):
    with open(path, encoding='utf-8') as f:
        svg = f.read()
    new = apply(svg, text, remove)
    if new != svg:
        with open(path, 'w', encoding='utf-8') as f:
            f.write(new)
    return new != svg


def main(argv):
    text, remove, files = TEXT, False, []
    it = iter(argv)
    for a in it:
        if a == '--text':
            text = next(it)
        elif a == '--remove':
            remove = True
        else:
            files.append(a)
    n = sum(watermark_file(p, text, remove) for p in files)
    print(f'{"removed from" if remove else "watermarked"} {n}/{len(files)} file(s)')


if __name__ == '__main__':
    main(sys.argv[1:])
