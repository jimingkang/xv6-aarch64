#!/usr/bin/env python3
"""Build a step-by-step HTML player from manim --save_sections output.

    python3 tools/manim/make_steps_player.py <sections-dir> <out-dir> [title]

<sections-dir> holds <Scene>.json and one mp4 per section (manim writes it to
<media_dir>/videos/<file>/<quality>/sections).  The clips are copied to
<out-dir>/clips and <out-dir>/index.html plays one step per button press:
previous / replay / next, a step list, and an optional "auto" mode that runs
straight through.  Opens from file:// (the clip list is inlined, no fetch).
"""
import json
import os
import shutil
import sys

LABELS = {
    "intro": "开场",
    "step0": "0 · 触发",
    "step1": "1 · 只读快照",
    "step2": "2 · 准备（ch5 + 8 MiB 扫描缓冲）",
    "step3": "3 · 安全检查",
    "step4": "4 · 写两张 list",
    "step5": "5 · 画面第一次切换",
    "step6": "6 · 第 1、2 次翻页 + 光标图",
    "step7": "7 · 鼠标（硬件光标）",
    "step8": "8 · camview ①→②（RAW → RGB）",
    "step9": "9 · ②→③→④（BLIT、合成）",
    "step10": "10 · ④→⑤ DMA ch4：shadow 一行 → slot 一行（CB 链）",
    "step11": "11 · 搬完以后谁通知谁（ch5 写表 · HVS 锁存 · PV2 IRQ）",
    "step12": "12 · 一帧接一帧",
    "summary": "总结：画面切换时间线",
    # vc4_takeover_overlay_anim.py
    "s1": "1 · 昨天：没接管（vpu_buddy）",
    "s2": "2 · 今天：先确认能写（ch5 试写）",
    "s3": "3 · ARM 经 ch5 写两张 list",
    "s4": "4 · 切 DISPLIST1",
    "s5": "5 · 翻页",
    "s6": "6 · 光标平面",
    "s7": "7 · camview 普通路径",
    "s8": "8 · camview -O：overlay 平面上 list",
    "s9": "9 · 每帧只换 overlay 指针",
    "s10": "10 · 被挡住、被移动",
}

PAGE = """<!DOCTYPE html>
<html lang="zh"><head><meta charset="utf-8"><title>%(title)s</title>
<style>
body{margin:0;background:#111;color:#ddd;font-family:-apple-system,"PingFang SC",sans-serif;display:flex;height:100vh}
#side{width:300px;overflow:auto;border-right:1px solid #333;padding:10px;box-sizing:border-box}
#side h1{font-size:15px;margin:4px 0 10px;color:#fff}
#side li{list-style:none;padding:6px 8px;margin:2px 0;border-radius:6px;cursor:pointer;font-size:13px}
#side li:hover{background:#222}#side li.on{background:#2a4a7a;color:#fff}
#side ul{padding:0;margin:0}
#main{flex:1;display:flex;flex-direction:column;align-items:center;justify-content:center;padding:10px;box-sizing:border-box}
video{max-width:100%%;max-height:calc(100vh - 90px);background:#000;border-radius:6px}
#bar{margin-top:10px;display:flex;gap:8px;align-items:center}
button{background:#2a2a2a;color:#eee;border:1px solid #444;border-radius:6px;padding:8px 16px;font-size:14px;cursor:pointer}
button:hover{background:#3a3a3a}button:disabled{opacity:.4;cursor:default}
#info{font-size:13px;color:#aaa;min-width:260px;text-align:center}
label{font-size:13px;color:#aaa}
</style></head><body>
<div id="side"><h1>%(title)s</h1><ul id="list"></ul>
<p style="font-size:12px;color:#888">键盘：← 上一步 · → 下一步 · 空格 暂停/继续 · R 重播</p></div>
<div id="main"><video id="v" playsinline></video>
<div id="bar"><button id="prev">◀ 上一步</button><button id="replay">↻ 重播本步</button>
<button id="next">下一步 ▶</button><span id="info"></span>
<label><input type="checkbox" id="auto"> 自动连播</label></div></div>
<script>
const steps = %(steps)s;
const v = document.getElementById('v'), list = document.getElementById('list');
let cur = 0;
steps.forEach((s, i) => {
  const li = document.createElement('li'); li.textContent = s.label;
  li.onclick = () => go(i); list.appendChild(li);
});
function go(i) {
  if (i < 0 || i >= steps.length) return;
  cur = i; v.src = 'clips/' + steps[i].file; v.play();
  [...list.children].forEach((li, k) => li.className = k === i ? 'on' : '');
  list.children[i].scrollIntoView({block: 'nearest'});
  document.getElementById('info').textContent = (i + 1) + ' / ' + steps.length + '  ' + steps[i].label;
  document.getElementById('prev').disabled = i === 0;
  document.getElementById('next').disabled = i === steps.length - 1;
}
v.onended = () => { if (document.getElementById('auto').checked) go(cur + 1); };
document.getElementById('prev').onclick = () => go(cur - 1);
document.getElementById('next').onclick = () => go(cur + 1);
document.getElementById('replay').onclick = () => { v.currentTime = 0; v.play(); };
document.onkeydown = e => {
  if (e.key === 'ArrowLeft') go(cur - 1);
  else if (e.key === 'ArrowRight') go(cur + 1);
  else if (e.key === ' ') { e.preventDefault(); v.paused ? v.play() : v.pause(); }
  else if (e.key === 'r' || e.key === 'R') { v.currentTime = 0; v.play(); }
};
go(0);
</script></body></html>
"""


def main():
    src, out = sys.argv[1], sys.argv[2]
    title = sys.argv[3] if len(sys.argv) > 3 else "vc4_native 步骤（逐步播放）"
    js = [f for f in os.listdir(src) if f.endswith(".json")]
    if len(js) != 1:
        sys.exit(f"expected one section json in {src}, found {js}")
    secs = json.load(open(os.path.join(src, js[0])))
    clips = os.path.join(out, "clips")
    os.makedirs(clips, exist_ok=True)
    steps = []
    for s in secs:
        name, f = s["name"], s["video"]
        if not f:
            continue
        shutil.copy(os.path.join(src, f), os.path.join(clips, f))
        steps.append({"file": f, "label": LABELS.get(name, name)})
    with open(os.path.join(out, "index.html"), "w") as fp:
        fp.write(PAGE % {"title": title, "steps": json.dumps(steps, ensure_ascii=False)})
    print(f"{len(steps)} steps -> {out}/index.html")


if __name__ == "__main__":
    main()
