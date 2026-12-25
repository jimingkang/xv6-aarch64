#!/usr/bin/env python3
"""Export parts of the interactive drawings in ../../doc/svg as PDF figures.

usage: fromsvg.py [FIGURE...]      needs Google Chrome (or $CHROME)

Each figure is a drawing, a list of button clicks and the part to keep.
"""
import os, re, subprocess, sys, tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
SVG = os.path.join(HERE, "../../doc/svg")
CHROME = os.environ.get("CHROME", "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome")
WHOLE = (0, 166, 668, 1076)                     # x, y, width, height
DATABASE = (0, 774, 668, 442)                   # main.db, main.wal and the shared memory
FOUR = (14, 1404, 1012, 416)                    # the block cache and the four places
CUT, LSN, ZOOM = "mygres_powercut.svg", "mygres_page_lsn.svg", "mygres_zoom.svg"
# bn: next step, bc: cut the power; after bc, bn is the next step of the recovery
FIGURES = {
    "powercut-caches": (CUT, ["bn"] * 5, WHOLE),
    "powercut-wal-1": (CUT, [], DATABASE),
    "powercut-wal-2": (CUT, ["bn"] * 5, DATABASE),
    "powercut-redo-1": (CUT, ["bn"] * 5 + ["bc"] + ["bn"] * 3, DATABASE),
    "powercut-redo-2": (CUT, ["bn"] * 5 + ["bc"] + ["bn"] * 6, DATABASE),
    "lsn-record": (LSN, [], (924, 26, 460, 698)),
    "lsn-page": (LSN, [], (10, 844, 668, 626)),
    "lsn-row": (LSN, [], (690, 844, 696, 626)),
    "zoom-super": (ZOOM, [], (-340, 284, 321, 358)),
    "zoom-group": (ZOOM, [], (-340, 646, 321, 358)),
    "zoom-bitmaps": (ZOOM, [], (14, 284, 666, 525)),
    "zoom-inodes": (ZOOM, [], (703, 284, 314, 518)),
    "zoom-path": (ZOOM, [], (361, 1194, 318, 194)),
    "zoom-place": (ZOOM, [], (701, 1194, 318, 194)),
    "zoom-dir": (ZOOM, [], (18, 831, 324, 360)),
    "zoom-entries": (ZOOM, [], (18, 1194, 324, 200)),
    "zoom-row": (ZOOM, [], (358, 831, 664, 360)),
    "zoom-four-1": (ZOOM, ["bn"] * 3, FOUR),
    "zoom-four-2": (ZOOM, ["bn"] * 5, FOUR),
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
