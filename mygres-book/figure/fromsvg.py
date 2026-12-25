#!/usr/bin/env python3
"""Export parts of the interactive drawings in ../../doc/svg as PDF figures.

usage: fromsvg.py [FIGURE...]      needs Google Chrome (or $CHROME)

Each figure is a drawing, a list of button clicks and the part to keep.
"""
import os, re, subprocess, sys, tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
SVG = os.path.join(HERE, "../../doc/svg")
CHROME = os.environ.get("CHROME", "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome")
WHOLE = (0, 166, 668, 940)                      # x, y, width, height
DATABASE = (0, 768, 668, 336)                   # main.wal, main.db and the shared memory
CUT, LSN = "mygres_powercut.svg", "mygres_page_lsn.svg"
# bn: next step, bc: cut the power; after bc, bn is the next step of the recovery
FIGURES = {
    "powercut-caches": (CUT, ["bn"] * 5, WHOLE),
    "powercut-wal-1": (CUT, [], DATABASE),
    "powercut-wal-2": (CUT, ["bn"] * 5, DATABASE),
    "powercut-redo-1": (CUT, ["bn"] * 5 + ["bc"] + ["bn"] * 3, DATABASE),
    "powercut-redo-2": (CUT, ["bn"] * 5 + ["bc"] + ["bn"] * 5, DATABASE),
    "lsn-record": (LSN, [], (924, 26, 460, 698)),
    "lsn-page": (LSN, [], (10, 844, 668, 626)),
    "lsn-row": (LSN, [], (690, 844, 696, 626)),
}

def export(name, drawing, clicks, box):
    svg = open(os.path.join(SVG, drawing), encoding="utf-8").read()
    svg = svg[svg.index("<svg"):]
    svg = re.sub(r'viewBox="[^"]*"', 'viewBox="%d %d %d %d" width="%d" height="%d"' % (box + box[2:]), svg, count=1)
    script = "".join("document.getElementById('%s').dispatchEvent(new Event('click'));" % c for c in clicks)
    html = ("<!DOCTYPE html><meta charset=utf-8><style>@page{size:%dpx %dpx;margin:0}"
            "html{color-scheme:light}body{margin:0}svg{display:block}</style>%s<script>"
            # no animation: every click must finish at once
            "window.matchMedia=function(){return{matches:true}};%s</script>") % (*box[2:], svg, script)
    with tempfile.TemporaryDirectory() as tmp:
        page = os.path.join(tmp, "page.html")
        open(page, "w", encoding="utf-8").write(html)
        subprocess.run([CHROME, "--headless", "--disable-gpu", "--no-pdf-header-footer",
                        "--user-data-dir=" + tmp + "/profile", "--print-to-pdf=" + os.path.join(HERE, name + ".pdf"),
                        "file://" + page], check=True, stderr=subprocess.DEVNULL, timeout=60)

if __name__ == "__main__":
    for name in sys.argv[1:] or FIGURES:
        export(name, *FIGURES[name])
