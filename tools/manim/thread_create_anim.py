"""Thread creation and switching as a timing diagram, in the style of
doc/svg/fig-ao-sched-log8-stack-ctx.svg: CPU lanes on top (bars = what runs,
[n] = events, ● first switch-in, ○ again-in, z sleep, ↻ preempted), and the
contexts and trapframes underneath, changing as the playhead moves.

  ThreadTimeline  main (pid 17) creates tid 18 (a) and tid 19 (b), sleeps in
                  tjoin; CPU 1 runs a for the first time through its forged
                  context, CPU 0 runs b; a is preempted and resumed through
                  its real context.

Render (from the repository root):
  tools/manim/render_thread.sh [l|m|h]  ->  doc/readme/videos/thread-create.mp4

Addresses come from an MMU_TRACE=2 run of threadtest (as in
doc/readme/images/thread-create.svg); values in Chinese describe what the
trace did not print.  Which CPU ran what is illustrative.
"""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent))
from manim import (
    DOWN, LEFT, RIGHT, UP, Arrow, CurvedArrow, DashedLine, FadeIn, FadeOut,
    GrowFromEdge, LaggedStart, Rectangle, ReplacementTransform, RoundedRectangle,
    Scene, Text, VGroup, config,
)
import rpi3_memory_anim  # noqa: F401  (fonts)
from rpi3_memory_anim import CJK, MONO, fit

config.background_color = "#ffffff"
INK, GREY, HOT = "#222222", "#777777", "#c0392b"
C_TF, C_CTX, C_CPU = "#d35400", "#8e44ad", "#34495e"
C_MAIN, C_A, C_B, C_SCHED = "#3b6fd6", "#2e9d5b", "#16a085", "#9aa3ab"
TF_KEYS = ["x0", "x1–x29", "x30", "elr", "spsr", "sp"]
CTX_KEYS = ["sp", "x18–x29", "x30"]
CPU_KEYS = ["EL", "pc", "sp", "x0–x17", "x18–x29", "x30", "elr_el1", "sp_el0", "TTBR0"]
CPU2TF = (["x0–x17", "x18–x29", "x30", "elr_el1", "sp_el0"], ["x0", "x1–x29", "x30", "elr", "sp"])
RH = 0.22


def T(s, size=14, color=INK, mono=False):
    return Text(s, font=MONO if mono else CJK, font_size=size, color=color)


class Table:
    def __init__(self, scene, x, y, w, name, keys, vals, col, kw=0.95):
        self.scene, self.w, self.kw, self.x = scene, w, kw, x
        h = 0.3 + RH * len(keys) + 0.05
        self.box = Rectangle(width=w, height=h, stroke_color=col, stroke_width=1.6, fill_color=col,
                             fill_opacity=0.07).move_to([x + w / 2, y - h / 2, 0])
        self.name = fit(T(name, 12, col), w - 0.12)
        self.name.move_to([x + 0.07 + self.name.width / 2, y - 0.15, 0])
        self.bottom = y - h
        self.ys = {k: y - 0.3 - RH * (i + 0.5) for i, k in enumerate(keys)}
        self.keys = VGroup(*[self._at(T(k, 10, GREY, mono=True), x + 0.07, self.ys[k]) for k in keys])
        self.vals = {k: self._val(k, v, INK) for k, v in zip(keys, vals)}

    @staticmethod
    def _at(m, x, y):
        return m.move_to([x + m.width / 2, y, 0])

    def _val(self, k, v, color):
        m = T(v, 11.5, color, mono=v.replace("…", "").isascii())
        return self._at(fit(m, self.w - self.kw - 0.08), self.x + self.kw, self.ys[k])

    def put(self, **kv):
        out = []
        for k, v in kv.items():
            k = k.replace("_to_", "–")
            new = self._val(k, v, HOT)
            out.append(ReplacementTransform(self.vals[k], new))
            self.vals[k] = new
            self.scene.fresh.append((self, k, new))
        return out

    def all(self):
        return VGroup(self.box, self.name, self.keys, *self.vals.values())


class Panel:
    """A titled column: a task (context over trapframe) or a CPU (registers over c->context)."""
    W, TOP = 2.72, 1.12

    def __init__(self, scene, x, title, col, state, upper, lower):
        self.scene, self.x, self.col = scene, x, col
        self.frame = RoundedRectangle(width=self.W, height=3.82, corner_radius=0.08, stroke_color=col,
                                      stroke_width=2).move_to([x + self.W / 2, self.TOP - 1.91, 0])
        self.title = fit(T(title, 14, col), 1.75)
        self.title.move_to([x + 0.08 + self.title.width / 2, self.TOP - 0.18, 0])
        self.state = self._state(state)
        name, keys, vals, c = upper
        self.up = Table(scene, x + 0.06, self.TOP - 0.36, self.W - 0.12, name, keys, vals, c)
        name, keys, vals, c = lower
        self.lo = Table(scene, x + 0.06, self.up.bottom - 0.08, self.W - 0.12, name, keys, vals, c)

    def _state(self, s):
        m = T(s, 10, HOT if s in ("RUNNING", "EL0", "EL1") else GREY, mono=True)
        return m.move_to([self.x + self.W - 0.08 - m.width / 2, self.TOP - 0.18, 0])

    def set_state(self, s):
        new = self._state(s)
        old, self.state = self.state, new
        return [ReplacementTransform(old, new)]

    def all(self):
        return VGroup(self.frame, self.title, self.state, self.up.all(), self.lo.all())


def task(scene, x, title, col, state, ctx, tf):
    return Panel(scene, x, title, col, state, ("struct proc.context（14 个）", CTX_KEYS, ctx, C_CTX),
                 ("trapframe（内核栈顶，34 个）", TF_KEYS, tf, C_TF))


def cpu(scene, x, n, regs):
    p = Panel(scene, x, f"CPU {n}", C_CPU, regs[0], ("寄存器", CPU_KEYS, regs, C_CPU),
              (f"c->context（CPU {n} 的调度器）", CTX_KEYS, ["旧值"] * 3, GREY))
    return p


# ------------------------------------------------------------------ timeline
LANE = {0: 2.78, 1: 2.0}
LH, X0, X1 = 0.44, -6.15, 6.95
SEGS = [  # cpu, x0, x1, color, user?, label
    (0, X0, -5.6, C_MAIN, True, "主线程"),
    (0, -5.6, -3.0, C_MAIN, False, "sys_clone：创建 a"),
    (0, -3.0, -2.3, C_MAIN, True, "主线程"),
    (0, -2.3, -1.5, C_MAIN, False, "创建 b"),
    (0, -1.5, -1.0, C_MAIN, True, ""),
    (0, -1.0, -0.3, C_MAIN, False, "tjoin"),
    (0, -0.3, 0.3, C_SCHED, True, "调度器"),
    (0, 0.3, 0.85, C_B, False, "forkret"),
    (0, 0.85, X1, C_B, True, "b：thread_boot → worker"),
    (1, X0, -2.6, C_SCHED, True, "调度器空转"),
    (1, -2.6, -2.05, C_A, False, "forkret"),
    (1, -2.05, 2.6, C_A, True, "a：thread_boot → worker"),
    (1, 2.6, 3.4, C_A, False, "IRQ→yield"),
    (1, 3.4, 3.9, C_SCHED, True, "调度"),
    (1, 3.9, 4.5, C_A, False, "sched 返回"),
    (1, 4.5, X1, C_A, True, "a：worker"),
]
MARKS = {  # n: cpu, x, symbol
    1: (0, -5.6, "svc"), 2: (0, -3.3, "★"), 3: (0, -3.0, "eret"), 4: (1, -2.6, "●"), 5: (0, -1.6, "★"),
    6: (0, -0.3, "z"), 7: (0, 0.3, "●"), 8: (1, 2.6, "↻"), 9: (1, 3.9, "○"),
}

TF18, TF19 = "0x…fffdeef0", "0x…fffdcef0"
TOP18, TOP19 = "0x…fffdf000", "0x…fffdd000"


class ThreadTimeline(Scene):
    PACE = 1.7   # stretch every pause: the captions need reading time

    def wait(self, duration=1.0, *args, **kw):
        super().wait(duration * self.PACE, *args, **kw)

    def setup(self):
        self.fresh, self.cap, self.code, self.cur = [], None, None, X0
        self.started = set()

    # ---- text
    def say(self, text, code=None, hold=None):
        anims = [m.animate.set_color(INK) for tab, k, m in self.fresh if tab.vals[k] is m]
        self.fresh = []
        cap = VGroup(*[fit(T(l, 17), 13.8) for l in text.split("\n")]).arrange(DOWN, buff=0.08).move_to([0, -3.42, 0])
        anims.append(FadeIn(cap) if self.cap is None else ReplacementTransform(self.cap, cap))
        self.cap = cap
        if self.code is not None:
            anims.append(FadeOut(self.code))
            self.code = None
        if code:
            self.code = fit(T(code, 13, "#1e8449", mono=True), 13.6).move_to([0, -2.88, 0])
            anims.append(FadeIn(self.code))
        self.play(*anims, run_time=0.45)
        self.wait(hold if hold is not None else 1.0 + len(text) * 0.085)

    def do(self, *groups, t=0.7, hold=0.9):
        self.play(*[a for g in groups for a in g], run_time=t)
        self.wait(hold)

    def fly(self, src, dst, skeys, dkeys, values, t=1.3, hold=1.0):
        ghosts, moves = VGroup(), []
        for sk, dk in zip(skeys, dkeys):
            g = src.vals[sk].copy().set_color(HOT)
            ghosts.add(g)
            moves.append(g.animate.move_to([dst.x + dst.kw + g.width / 2, dst.ys[dk], 0]))
        self.play(LaggedStart(*moves, lag_ratio=0.12), run_time=t)
        self.play(*dst.put(**values), FadeOut(ghosts), run_time=0.35)
        self.wait(hold)

    # ---- timeline
    def advance(self, to, t=None, extra=()):
        """Move the playhead to x=to, growing every lane's bars and showing passed marks."""
        anims, adds = [], []
        for i, (c, a, b, col, user, lab) in enumerate(SEGS):
            lo, hi = max(a, self.cur), min(b, to)
            if hi <= lo + 1e-6:
                continue
            y = LANE[c]
            r = Rectangle(width=hi - lo, height=LH * (1 if user else 0.62), stroke_width=0, fill_color=col,
                          fill_opacity=0.85 if user else 0.45).move_to([(lo + hi) / 2, y, 0])
            anims.append(GrowFromEdge(r, LEFT))
            if i not in self.started:
                self.started.add(i)
                if lab:
                    m = fit(T(lab, 10.5, "#ffffff" if user and col != C_SCHED else INK), max(b - a - 0.1, 0.3))
                    adds.append(m.move_to([a + 0.06 + m.width / 2, y, 0]))
        for n, (c, x, s) in MARKS.items():
            if self.cur < x <= to + 1e-6:
                y = LANE[c]
                adds.append(T(f"[{n}]", 11, HOT, mono=True).move_to([x, y + LH / 2 + 0.15, 0]))
                adds.append(T(s, 12, HOT).move_to([x, y - LH / 2 - 0.13, 0]))
        head = DashedLine([to, 3.2, 0], [to, 1.62, 0], color=HOT, stroke_width=2)
        anims.append(ReplacementTransform(self.head, head) if self.head else FadeIn(head))
        self.head = head
        dur = t if t is not None else max(0.5, (to - self.cur) * 0.45)
        self.play(*anims, *[FadeIn(m) for m in adds], *extra, run_time=dur)
        self.add_foreground_mobjects(*adds)
        self.cur = to

    def wake(self, x0, c0, x1, c1, label):
        a = CurvedArrow([x0, LANE[c0] - LH / 2, 0], [x1, LANE[c1] + (LH / 2 if c1 != c0 else -LH / 2), 0],
                        angle=0.6 if c1 != c0 else 1.2, color=HOT, stroke_width=2, tip_length=0.12)
        t = T(label, 10, HOT).next_to(a, RIGHT, buff=0.04)
        self.play(FadeIn(a), FadeIn(t), run_time=0.6)

    # ---- scene
    def construct(self):
        self.head = None
        self.intro()
        title = fit(T("线程创建与切换：上面是时序，下面是 context 和 trapframe", 22), 13.6).move_to([0, 3.72, 0])
        lanes = VGroup()
        for c, y in LANE.items():
            lanes.add(Rectangle(width=X1 - X0, height=LH, stroke_color="#dddddd", stroke_width=1, fill_color="#f6f7f9",
                                fill_opacity=1).move_to([(X0 + X1) / 2, y, 0]))
            lanes.add(T(f"CPU {c}", 15, INK).move_to([-6.7, y, 0]))
        legend = fit(T("深色 = 用户态   浅色窄条 = 内核态   灰 = 调度器   [n] 事件   ● 首次换入（伪造的 context）   ○ 再次换入"
                       "（真实的 context）   z 睡眠   ↻ 被抢占   ★ make_runnable", 10.5, GREY), 13.6).move_to([0, 1.38, 0])
        xs = [-7.05 + i * (Panel.W + 0.08) for i in range(5)]
        c0 = cpu(self, xs[0], 0, ["EL0", "libc: svc", "0x8970", "x0=entry x1=start x2=top", "主线程的值", "libc 返回地址",
                                  "—", "0x8970", "0x266000"])
        c1 = cpu(self, xs[4], 1, ["EL1", "scheduler()", "CPU 1 调度栈", "—", "调度器的值", "scheduler 内", "—", "—", "0"])
        main = task(self, xs[1], "pid 17 主线程", C_MAIN, "RUNNING", ["上次 swtch 的值"] * 3, ["旧值"] * 6)
        b = task(self, xs[2], "tid 19 线程 b", C_B, "未创建", ["—"] * 3, ["—"] * 6)
        a = task(self, xs[3], "tid 18 线程 a", C_A, "未创建", ["—"] * 3, ["—"] * 6)
        ghost = VGroup(b.frame, b.title, b.state, a.frame, a.title, a.state)
        self.play(FadeIn(title), FadeIn(lanes), FadeIn(legend), *[FadeIn(p.all()) for p in (c0, main, c1)],
                  FadeIn(ghost), run_time=1.0)
        self.advance(-5.6)

        # [1] svc + usavereg
        self.say("[1] CPU 0：主线程在 thread_create 里执行 svc。硬件把返回地址放进 ELR_EL1，升到 EL1，sp 换成内核栈顶。",
                 "thread_clone(thread_boot, start, top)  ->  svc #0  ->  el0sync")
        self.do(c0.up.put(EL="EL1", pc="el0sync", sp="0x…fffe1000", elr_el1="0x3fefff9908"), c0.set_state("EL1"))
        self.say("usavereg 把用户态的 34 个寄存器存进主线程内核栈顶：这是主线程的 trapframe。",
                 "sub sp, sp, #272 ; stp x0, x1, [sp] ... ; mrs x9, elr_el1 ; mrs x11, sp_el0", hold=0.5)
        self.fly(c0.up, main.lo, *CPU2TF, {"x0": "thread_boot", "x1_to_x29": "x1=0x24fa0 x2=0x28ff0",
                                            "x30": "libc 返回地址", "elr": "0x3fefff9908", "sp": "0x8970"})
        self.do(main.lo.put(spsr="EL0t"), c0.up.put(pc="do_clone()", sp="内核栈深处", x0_to_x17="内核的值",
                                                    x18_to_x29="内核的值", x30="内核返回地址"), t=0.5, hold=0.6)

        # [2] do_clone builds a
        self.advance(-4.6)
        self.play(FadeIn(a.up.all()), FadeIn(a.lo.all()), run_time=0.4)
        self.do(a.set_state("USED"), a.up.put(sp="0", x18_to_x29="0", x30="0"),
                a.lo.put(x0="0", x1_to_x29="0", x30="0", elr="0", spsr="0", sp="0"), t=0.4, hold=0.3)
        self.say("do_clone → allocproc：新 struct proc、新内核栈，栈顶留出 trapframe 并清零。\n伪造 context：x30 = forkret，sp = trapframe。以后 swtch 的 ret 会落到 forkret。",
                 "p->context.x30 = (uint64)forkret;  p->context.sp = (uint64)p->trapframe;", hold=0.4)
        self.do(a.up.put(sp=TF18, x30="forkret"), hold=3.5)
        self.advance(-3.9)
        self.say("伪造 trapframe：先整份复制主线程的，再改 4 个字段：elr、x0、x30、sp。", "*np->trapframe = *p->trapframe;", hold=0.3)
        self.fly(main.lo, a.lo, TF_KEYS, TF_KEYS, {"x0": "thread_boot", "x1_to_x29": "x1=0x24fa0 x2=0x28ff0",
                                                    "x30": "libc 返回地址", "elr": "0x3fefff9908", "spsr": "EL0t",
                                                    "sp": "0x8970"}, hold=0.6)
        self.say("elr = thread_boot，x0 = start，x30 = 0，sp = 线程栈顶。spsr 沿用 EL0t，eret 时就落进用户态。",
                 "elr = entry;  x0 = arg;  x30 = 0;  sp = stack;", hold=0.3)
        self.do(a.lo.put(elr="thread_boot", x0="start 0x24fa0", x30="0", sp="0x28ff0"), hold=3)
        self.advance(-3.3)
        self.say("[2] make_runnable：a 进运行队列，空闲的 CPU 1 会去拿它。a 还没执行过一条指令，两份现场都是伪造的。",
                 "make_runnable(np, 0);", hold=0.2)
        self.do(a.set_state("RUNNABLE"), hold=0.2)
        self.wake(-3.3, 0, -2.6, 1, "a 就绪")
        self.wait(2.5)

        # [3] main returns
        self.say("[3] 主线程返回：返回值 18 写进它 trapframe 的 x0，urestorereg 装回 CPU 0，eret 回到用户态。\n主线程全程没碰自己的 context：它没有让出 CPU。",
                 "p->trapframe->x0 = 18 ;  urestorereg ;  eret", hold=0.3)
        self.do(main.lo.put(x0="18"), t=0.4, hold=0.3)
        self.fly(main.lo, c0.up, CPU2TF[1], CPU2TF[0], {"x0_to_x17": "x0=18", "x18_to_x29": "主线程的值",
                                                       "x30": "libc 返回地址", "elr_el1": "0x3fefff9908", "sp_el0": "0x8970"}, hold=0.2)
        self.advance(-3.0, extra=c0.up.put(EL="EL0", pc="svc 下一条", sp="0x8970") + c0.set_state("EL0"))
        self.wait(2.5)

        # [4] CPU 1 first dispatch of a
        self.say("[4] CPU 1 的 scheduler 选中 a：switchuvm 装上共用页表 0x266000，然后 swtch(&c->context, &a->context)。\n前半段：调度器自己的 sp、x18–x30 存进 c->context，x30 指回 scheduler()。",
                 "stp x10/*sp*/, x18, [x0] ... stp x29, x30, [x0, #96]", hold=0.3)
        self.do(c1.up.put(TTBR0="0x266000", pc="swtch"), a.set_state("RUNNING"), t=0.4, hold=0.3)
        self.fly(c1.up, c1.lo, ["sp", "x18–x29", "x30"], CTX_KEYS, {"sp": "CPU 1 调度栈", "x18_to_x29": "调度器的值",
                                                                   "x30": "scheduler 内"}, hold=1.5)
        self.say("后半段：从 a 的 context 装入。sp 一换，CPU 1 就站到了 a 的内核栈上；ret 跳到 x30 = forkret。\n从调度器进的 swtch，却从 forkret 出来：这就是“切换”。",
                 "ldp x10/*sp*/, x18, [x1] ... ldp x29, x30, [x1, #96] ; mov sp, x10 ; ret", hold=0.3)
        self.fly(a.up, c1.up, CTX_KEYS, ["sp", "x18–x29", "x30"], {"sp": TF18, "x18_to_x29": "0", "x30": "forkret"}, hold=0.2)
        self.advance(-2.35, extra=c1.up.put(pc="forkret()"))
        self.wait(2.5)
        self.say("forkret 放掉 p->lock，usertrapret(p->trapframe)：sp 拨回 trapframe，urestorereg 装入 34 个寄存器。",
                 "usertrapret(tf):  mov sp, x0 ; b trapret ; msr elr_el1, x9 ; msr sp_el0, x11 ; ldp x0, x1, [sp] ...", hold=0.3)
        self.fly(a.lo, c1.up, CPU2TF[1], CPU2TF[0], {"x0_to_x17": "x0=start 0x24fa0", "x18_to_x29": "复制来的值",
                                                    "x30": "0", "elr_el1": "thread_boot", "sp_el0": "0x28ff0"}, hold=0.3)
        self.say("eret：pc = ELR_EL1 = thread_boot，降到 EL0，sp = SP_EL0 = a 的栈顶。a 第一次跑在用户态。", "eret", hold=0.3)
        self.advance(-2.05, extra=c1.up.put(EL="EL0", pc="thread_boot", sp="0x28ff0") + c1.set_state("EL0"))
        self.wait(2.2)

        # [5] b
        self.advance(-2.3)
        self.say("[5] 主线程再调 thread_create，同样的路：b 拿到自己伪造的 context 和 trapframe（栈顶 0x24fb0，start 0x20f60）。",
                 "thread_clone(thread_boot, start, top)  ->  do_clone  ->  make_runnable", hold=0.3)
        self.play(FadeIn(b.up.all()), FadeIn(b.lo.all()), run_time=0.4)
        self.advance(-1.6, extra=b.up.put(sp=TF19, x18_to_x29="0", x30="forkret") +
                     b.lo.put(x0="start 0x20f60", x1_to_x29="x1=0x20f60 x2=0x24fb0", x30="0", elr="thread_boot",
                              spsr="EL0t", sp="0x24fb0") + b.set_state("RUNNABLE") +
                     c1.up.put(pc="worker()", sp="a 的栈内", x0_to_x17="worker 的值", x18_to_x29="worker 的值", x30="worker 的值"))
        self.wake(-1.6, 0, 0.3, 0, "b 就绪")
        self.wait(2)

        # [6] main sleeps in tjoin
        self.advance(-1.0)
        self.say("[6] 主线程 thread_join(a) → tjoin：a 还没退出，只能睡。sleep → sched → swtch(&main->context, &c->context)。\n这是主线程的 context 第一次被写：sp = 内核栈深处，x30 = sched 里 swtch 的下一条。",
                 "threadjoin -> sleep(p->vm) -> sched() -> swtch(&p->context, &mycpu()->context)", hold=0.3)
        self.do(c0.up.put(EL="EL1", pc="swtch", sp="内核栈深处", x18_to_x29="内核的值", x30="sched 内"), c0.set_state("EL1"),
                main.lo.put(x0="主线程的值", elr="tjoin 的 svc 后", sp="主栈内"), t=0.5, hold=0.3)
        self.fly(c0.up, main.up, ["sp", "x18–x29", "x30"], CTX_KEYS, {"sp": "内核栈深处", "x18_to_x29": "内核的值",
                                                                     "x30": "sched 内"}, hold=0.3)
        self.advance(-0.3, extra=main.set_state("SLEEPING"))
        self.fly(c0.lo, c0.up, CTX_KEYS, ["sp", "x18–x29", "x30"], {"sp": "CPU 0 调度栈", "x18_to_x29": "调度器的值",
                                                                   "x30": "scheduler 内"}, hold=0.2)
        self.do(c0.up.put(pc="scheduler()", TTBR0="0"), hold=2)

        # [7] CPU 0 runs b
        self.say("[7] CPU 0 的 scheduler 选中 b：和 [4] 一模一样。存调度器到 c->context，装 b 伪造的 context，\nret 到 forkret，usertrapret 装入 b 的 trapframe，eret 到 thread_boot，用 b 自己的栈。",
                 "swtch(&c->context, &b->context) -> forkret -> usertrapret -> eret", hold=0.3)
        self.do(c0.up.put(TTBR0="0x266000"), b.set_state("RUNNING"), t=0.4, hold=0.2)
        self.fly(c0.up, c0.lo, ["sp", "x18–x29", "x30"], CTX_KEYS, {"sp": "CPU 0 调度栈", "x18_to_x29": "调度器的值",
                                                                   "x30": "scheduler 内"}, t=0.9, hold=0.2)
        self.fly(b.up, c0.up, CTX_KEYS, ["sp", "x18–x29", "x30"], {"sp": TF19, "x18_to_x29": "0", "x30": "forkret"}, t=0.9, hold=0.2)
        self.advance(0.6, extra=c0.up.put(pc="forkret()"))
        self.fly(b.lo, c0.up, CPU2TF[1], CPU2TF[0], {"x0_to_x17": "x0=start 0x20f60", "x18_to_x29": "复制来的值",
                                                    "x30": "0", "elr_el1": "thread_boot", "sp_el0": "0x24fb0"}, t=0.9, hold=0.2)
        self.advance(0.85, extra=c0.up.put(EL="EL0", pc="thread_boot", sp="0x24fb0") + c0.set_state("EL0"))
        self.wait(2)

        # [8] a preempted
        self.advance(2.6, t=1.6, extra=c0.up.put(pc="worker()", sp="b 的栈内", x0_to_x17="worker 的值",
                                                 x18_to_x29="worker 的值", x30="worker 的值"))
        self.say("[8] CPU 1 上 a 的时间片用完：时钟 IRQ 进 el0irq，usavereg 把 a 当前的用户态寄存器存进它的 trapframe。\n伪造的值第一次被真实现场覆盖：elr = worker 里被打断的那一条。",
                 "el0irq: usavereg ; bl userirq", hold=0.3)
        self.do(c1.up.put(EL="EL1", pc="el0irq", sp=TF18, elr_el1="worker 被打断处"), c1.set_state("EL1"), t=0.4, hold=0.2)
        self.fly(c1.up, a.lo, *CPU2TF, {"x0": "worker 的值", "x1_to_x29": "worker 的值", "x30": "worker 的值",
                                         "elr": "worker 被打断处", "sp": "a 的栈内"}, hold=1.2)
        self.say("userirq → yield → sched → swtch：a 的 context 也换成真的，x30 = sched 里 swtch 的下一条。\n调用链 userirq → yield → sched 原样留在 a 的内核栈上。CPU 1 回到调度器。",
                 "yield() -> sched() -> swtch(&p->context, &mycpu()->context)", hold=0.3)
        self.do(c1.up.put(pc="swtch", sp="内核栈深处", x0_to_x17="内核的值", x18_to_x29="内核的值", x30="sched 内"),
                a.set_state("RUNNABLE"), t=0.5, hold=0.2)
        self.fly(c1.up, a.up, ["sp", "x18–x29", "x30"], CTX_KEYS, {"sp": "内核栈深处", "x18_to_x29": "内核的值",
                                                                  "x30": "sched 内"}, hold=0.3)
        self.advance(3.4, extra=[])
        self.fly(c1.lo, c1.up, CTX_KEYS, ["sp", "x18–x29", "x30"], {"sp": "CPU 1 调度栈", "x18_to_x29": "调度器的值",
                                                                   "x30": "scheduler 内"}, hold=0.2)
        self.do(c1.up.put(pc="scheduler()", TTBR0="0"), hold=1.5)

        # [9] a again-in
        self.say("[9] 没有别的任务可跑（主线程在睡，b 在 CPU 0 上），scheduler 又选中 a。\n这次装入的是真的 context：ret 回到 sched()，就像 swtch 正常返回了一样。",
                 "switchuvm(a);  swtch(&c->context, &a->context) ;  ret", hold=0.3)
        self.do(c1.up.put(TTBR0="0x266000", pc="swtch"), a.set_state("RUNNING"), t=0.4, hold=0.2)
        self.fly(c1.up, c1.lo, ["sp", "x18–x29", "x30"], CTX_KEYS, {"sp": "CPU 1 调度栈", "x18_to_x29": "调度器的值",
                                                                   "x30": "scheduler 内"}, t=0.9, hold=0.2)
        self.fly(a.up, c1.up, CTX_KEYS, ["sp", "x18–x29", "x30"], {"sp": "内核栈深处", "x18_to_x29": "内核的值",
                                                                  "x30": "sched 内"}, hold=0.2)
        self.advance(4.2, extra=c1.up.put(pc="sched()"))
        self.say("沿栈上的调用链逐层返回：sched → yield → userirq → trapret，urestorereg 装入 a 真实的 trapframe，\neret 回到 worker 被打断的那一条。没有经过 forkret。",
                 "ret ... ret ; trapret: urestorereg ; eret", hold=0.3)
        self.fly(a.lo, c1.up, CPU2TF[1], CPU2TF[0], {"x0_to_x17": "worker 的值", "x18_to_x29": "worker 的值",
                                                    "x30": "worker 的值", "elr_el1": "worker 被打断处", "sp_el0": "a 的栈内"}, hold=0.2)
        self.advance(4.5, extra=c1.up.put(EL="EL0", pc="worker 被打断处", sp="a 的栈内") + c1.set_state("EL0"))
        self.advance(X1, t=1.6)
        self.wait(2.5)
        self.summary()

    def intro(self):
        t = fit(T("线程切换要换两份现场", 26), 13).move_to([0, 3.3, 0])
        cols = VGroup()
        for x, col, name, rows in (
            (-6.6, C_TF, "trapframe：用户态 ↔ 内核态",
             ["在哪：内核栈页的最顶端", "存什么：x0–x30、elr、spsr、用户 sp，34 个", "谁存：svc / IRQ 进内核时的 usavereg",
              "谁取：urestorereg + eret", "为什么全存：陷入可能发生在任意一条指令上"]),
            (0.3, C_CTX, "context：线程 ↔ 调度器（都在内核态）",
             ["在哪：struct proc 里；每个 CPU 还有一份 c->context", "存什么：sp、x18–x30，14 个", "谁存：swtch(old, new) 前半段",
              "谁取：swtch 后半段 + ret", "为什么只存 14 个：swtch 是函数调用，其余由调用者保存"])):
            bx = RoundedRectangle(width=6.3, height=3.5, corner_radius=0.12, stroke_color=col, fill_color=col,
                                  fill_opacity=0.06).move_to([x + 3.15, 0.6, 0])
            h = fit(T(name, 20, col), 5.9).move_to([x + 3.15, 2.0, 0])
            body = VGroup(*[fit(T(r, 16), 5.9) for r in rows]).arrange(DOWN, aligned_edge=LEFT, buff=0.22)
            body.move_to([x + 0.2 + body.width / 2, 0.3, 0])
            cols.add(VGroup(bx, h, body))
        note = fit(T("新线程从没跑过，两份都由内核伪造：先靠 context 进内核（forkret），再靠 trapframe 进用户态（thread_boot）。", 17, HOT),
                   13.4).move_to([0, -2.0, 0])
        self.play(FadeIn(t), FadeIn(cols[0]), run_time=0.7)
        self.wait(4)
        self.play(FadeIn(cols[1]), run_time=0.6)
        self.wait(4)
        self.play(FadeIn(note), run_time=0.5)
        self.wait(4)
        self.play(*[FadeOut(m) for m in self.mobjects], run_time=0.5)

    def summary(self):
        self.play(*[FadeOut(m) for m in self.mobjects], run_time=0.6)
        self.cap = self.code = None
        self.fresh = []
        head = fit(T("小结：第一次运行靠伪造的现场，以后靠真实保存的现场", 24), 13.4).move_to([0, 3.4, 0])
        rows = [("", "第一次运行（[4] a、[7] b）", "以后每次运行（[9] a）"),
                ("context 从哪来", "allocproc 伪造", "上次 swtch 存下的（[6] [8]）"),
                ("swtch 的 ret 去哪", "forkret", "sched() 里 swtch 的下一条"),
                ("怎么走到 trapret", "forkret → usertrapret", "sched → yield → userirq 逐层返回"),
                ("trapframe 从哪来", "do_clone 复制后改 4 个字段", "上次 usavereg 存下的（[8]）"),
                ("eret 去哪", "thread_boot", "用户态被打断的那一条")]
        g = VGroup()
        xs, ws = (-6.6, -3.3, 1.5), (3.2, 4.7, 5.1)
        for i, r in enumerate(rows):
            line = VGroup()
            for j, s in enumerate(r):
                cell = Rectangle(width=ws[j], height=0.62, stroke_color="#cccccc", stroke_width=1,
                                 fill_color=C_TF if i >= 4 else C_CTX, fill_opacity=0 if i == 0 else 0.08
                                 ).move_to([xs[j] + ws[j] / 2, 2.6 - i * 0.68, 0])
                line.add(cell)
                if s:
                    line.add(fit(T(s, 17, HOT if i == 0 else GREY if j == 0 else INK), ws[j] - 0.2).move_to(cell))
            g.add(line)
        self.play(FadeIn(head), LaggedStart(*[FadeIn(l, shift=RIGHT * 0.2) for l in g], lag_ratio=0.5), run_time=3.5)
        path = VGroup(T("切出：用户态 —usavereg→ trapframe，再 内核态 —swtch→ p->context", 18, C_TF),
                      T("切入：p->context —swtch、ret→ 内核态，再 trapframe —urestorereg、eret→ 用户态", 18, C_TF)
                      ).arrange(DOWN, buff=0.15).move_to([0, -1.9, 0])
        self.play(FadeIn(path), run_time=0.6)
        self.say("context 决定在内核里从哪里继续，trapframe 决定在用户态从哪里继续。", hold=7)
