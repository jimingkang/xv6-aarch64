#!/usr/bin/env python3
"""Export steps of ../../doc/svg/mygres_powercut.svg as PDF figures.

usage: powercut.py [OUTDIR]        needs Google Chrome (or $CHROME)

Each figure is a list of button clicks and the part of the drawing to keep.
"""
import os, re, subprocess, sys, tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
SVG = os.path.join(HERE, "../../doc/svg/mygres_powercut.svg")
CHROME = os.environ.get("CHROME", "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome")
WHOLE = (0, 166, 668, 940)                      # x, y, width, height
DATABASE = (0, 768, 668, 336)                   # main.wal, main.db and the shared memory
# bn: next step, bc: cut the power; after bc, bn is the next step of the recovery
FIGURES = {
    "powercut-caches": (["bn"] * 5, WHOLE),
    "powercut-wal-1": ([], DATABASE),
    "powercut-wal-2": (["bn"] * 5, DATABASE),
    "powercut-redo-1": (["bn"] * 5 + ["bc"] + ["bn"] * 3, DATABASE),
    "powercut-redo-2": (["bn"] * 5 + ["bc"] + ["bn"] * 5, DATABASE),
}

def export(name, clicks, box, out):
    svg = open(SVG, encoding="utf-8").read()
    svg = svg[svg.index("<svg"):]
    svg = re.sub(r'viewBox="[^"]*"', 'viewBox="%d %d %d %d" width="%d" height="%d"' % (box + box[2:]), svg, count=1)
    script = "".join("document.getElementById('%s').onclick();" % c for c in clicks)
    html = ("<!DOCTYPE html><meta charset=utf-8><style>@page{size:%dpx %dpx;margin:0}"
            "html{color-scheme:light}body{margin:0}svg{display:block}</style>%s<script>"
            # no animation: every click must finish at once
            "window.matchMedia=function(){return{matches:true}};%s</script>") % (*box[2:], svg, script)
    with tempfile.TemporaryDirectory() as tmp:
        page = os.path.join(tmp, "page.html")
        open(page, "w", encoding="utf-8").write(html)
        subprocess.run([CHROME, "--headless", "--disable-gpu", "--no-pdf-header-footer",
                        "--user-data-dir=" + tmp + "/profile", "--print-to-pdf=" + os.path.join(out, name + ".pdf"),
                        "file://" + page], check=True, stderr=subprocess.DEVNULL, timeout=60)

if __name__ == "__main__":
    out = sys.argv[1] if len(sys.argv) > 1 else HERE
    for name, (clicks, box) in FIGURES.items():
        export(name, clicks, box, out)
