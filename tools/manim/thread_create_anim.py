"""thread_create() step by step: how the trapframe and the context of the new
thread are forged, and how swtch()/eret consume them.

  ThreadClone   CPU 0: main thread's svc, usavereg, do_clone(), eret
  ThreadSwitch  CPU 1: scheduler -> tid 18 (first run), timer IRQ, swtch to
                tid 19, then tid 18 resumed through its real context

Render (from the repository root):
  tools/manim/render_thread.sh [l|m|h]  ->  doc/readme/videos/thread-create.mp4

Addresses come from an MMU_TRACE=2 run of threadtest (the same numbers as
doc/readme/images/thread-create.svg).  Values in Chinese are descriptions: the
trace did not print them.  Code: user/thread.c, kernel/core/proc.c,
kernel/arch/arm64 trap vectors and swtch.S.
"""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent))
from manim import (
    BLUE, DOWN, GREEN, GREY_B, GREY_D, LEFT, ORANGE, RIGHT, TEAL, UP, WHITE,
    YELLOW, Arrow, FadeIn, FadeOut, LaggedStart, Rectangle,
    ReplacementTransform, RoundedRectangle, Scene, VGroup,
)
from rpi3_memory_anim import T, fit

C_TF, C_CTX, C_CPU = "#e67e22", "#9b59b6", "#34495e"
TF_KEYS = ["x0", "x1–x29", "x30", "elr", "spsr", "sp"]
CTX_KEYS = ["sp", "x18–x29", "x30"]
CPU_KEYS = ["EL", "pc", "sp", "x0", "x1–x17", "x18–x29", "x30", "elr_el1", "spsr_el1", "sp_el0", "TTBR0"]


class Table:
    """A titled box of `key = value` rows whose values can be replaced."""

    def __init__(self, scene, x, y, w, name, keys, vals, col, rh=0.31, kw=1.0, size=15):
        self.scene, self.w, self.kw, self.size = scene, w, kw, size
        h = 0.36 + rh * len(keys) + 0.06
        self.box = Rectangle(width=w, height=h, stroke_color=col, stroke_width=2,
                             fill_color=col, fill_opacity=0.13).move_to([x + w / 2, y - h / 2, 0])
        self.name = fit(T(name, 15, col), w - 0.2)
        self.name.move_to([x + 0.1 + self.name.width / 2, y - 0.19, 0])
        self.x, self.h, self.bottom = x, h, y - h
        self.ys = {k: y - 0.36 - rh * (i + 0.5) for i, k in enumerate(keys)}
        self.keys = VGroup(*[self._at(T(k, 13, GREY_B, mono=True), x + 0.12, self.ys[k]) for k in keys])
        self.vals = {k: self._val(k, v, WHITE) for k, v in zip(keys, vals)}
        self.group = VGroup(self.box, self.name, self.keys, *self.vals.values())

    @staticmethod
    def _at(m, x, y):
        return m.move_to([x + m.width / 2, y, 0])

    def _val(self, k, v, color):
        m = T(v, self.size - 1, color, mono=v.replace('…', '').isascii())
        return self._at(fit(m, self.w - self.kw - 0.18), self.x + self.kw, self.ys[k])

    def put(self, **kv):
        """Animations that replace values; keys use _ for the en dash."""
        out = []
        for k, v in kv.items():
            k = k.replace("_to_", "–")
            new = self._val(k, v, YELLOW)
            out.append(ReplacementTransform(self.vals[k], new))
            self.vals[k] = new
            self.scene.fresh.append((self, k, new))
        return out

    def all(self):
        return VGroup(self.box, self.name, self.keys, *self.vals.values())


class Task:
    """struct proc.context above the kernel stack page with its trapframe."""
    W = 4.95

    def __init__(self, scene, x, title, col, state, kstack, ctx, tf):
        self.scene, self.x, self.col = scene, x, col
        self.frame = RoundedRectangle(width=self.W, height=5.95, corner_radius=0.1, stroke_color=col,
                                      stroke_width=2).move_to([x + self.W / 2, 0.36, 0])
        self.title = T(title, 18, col)
        self.title.move_to([x + 0.15 + self.title.width / 2, 3.1, 0])
        self.state = self._state(state)
        self.ctx = Table(scene, x + 0.12, 2.86, self.W - 0.24, "struct proc.context（14 个寄存器）",
                         CTX_KEYS, ctx, C_CTX)
        ky = self.ctx.bottom - 0.12
        kh = ky + 2.52
        self.kbox = Rectangle(width=self.W - 0.24, height=kh, stroke_color=GREY_B, stroke_width=1.5,
                              fill_color=GREY_D, fill_opacity=0.15).move_to([x + self.W / 2, ky - kh / 2, 0])
        self.kname = fit(T(f"内核栈 {kstack}（上 = 高地址）", 13, GREY_B), self.W - 0.5)
        self.kname.move_to([x + self.W / 2, ky - 0.15, 0])
        self.tf = Table(scene, x + 0.72, ky - 0.3, self.W - 0.96, "trapframe（34 个，272 字节）", TF_KEYS, tf, C_TF)
        self.sp_y = {"top": ky - 0.3, "tf": self.tf.bottom, "deep": -2.28}
        self.frames = None
        self.mark = None

    def _state(self, s):
        m = T(s, 14, YELLOW if s == "RUNNING" else GREY_B, mono=True)
        return m.move_to([self.x + self.W - 0.15 - m.width / 2, 3.1, 0])

    def set_state(self, s):
        new = self._state(s)
        old, self.state = self.state, new
        return [ReplacementTransform(old, new)]

    def sp(self, where):
        y = self.sp_y[where]
        new = VGroup(T("SP", 13, YELLOW, mono=True).move_to([self.x + 0.3, y, 0]),
                     Arrow([self.x + 0.42, y, 0], [self.x + 0.74, y, 0], buff=0, stroke_width=4, color=YELLOW,
                           max_tip_length_to_length_ratio=0.45))
        old, self.mark = self.mark, new
        return [FadeIn(new)] if old is None else [ReplacementTransform(old, new)]

    def sp_off(self):
        old, self.mark = self.mark, None
        return [FadeOut(old)] if old is not None else []

    def push(self, text):
        hi, lo = self.tf.bottom - 0.05, -2.25
        r = Rectangle(width=self.W - 0.96, height=hi - lo, stroke_color=BLUE, stroke_width=1.4, fill_color=BLUE,
                      fill_opacity=0.2).move_to([self.x + 0.72 + (self.W - 0.96) / 2, (hi + lo) / 2, 0])
        t = fit(T(text, 13, mono=False), self.W - 1.2)
        new = VGroup(r, t.move_to(r))
        old, self.frames = self.frames, new
        return [FadeIn(new, shift=DOWN * 0.15)] if old is None else [ReplacementTransform(old, new)]

    def pop(self):
        old, self.frames = self.frames, None
        return [FadeOut(old, shift=UP * 0.15)] if old is not None else []

    def all(self):
        g = VGroup(self.frame, self.title, self.state, self.ctx.all(), self.kbox, self.kname, self.tf.all())
        for m in (self.frames, self.mark):
            if m is not None:
                g.add(m)
        return g


class Base(Scene):
    def setup(self):
        self.fresh, self.cap, self.code = [], None, None

    def head(self, s):
        t = fit(T(s, 24), 13.6).move_to([0, 3.72, 0])
        self.play(FadeIn(t), run_time=0.5)
        self.headline = t

    def say(self, text, code=None, hold=None):
        """New caption (and code line); last step's yellow values turn white."""
        anims = [m.animate.set_color(WHITE) for tab, k, m in self.fresh if tab.vals[k] is m]
        self.fresh = []
        lines = text.split("\n")
        cap = VGroup(*[fit(T(l, 19, YELLOW), 13.6) for l in lines]).arrange(DOWN, buff=0.1).move_to([0, -3.5, 0])
        anims.append(FadeIn(cap) if self.cap is None else ReplacementTransform(self.cap, cap))
        self.cap = cap
        if self.code is not None:
            anims.append(FadeOut(self.code))
            self.code = None
        if code:
            self.code = fit(T(code, 15, GREEN, mono=True), 13.4).move_to([0, -2.88, 0])
            anims.append(FadeIn(self.code))
        self.play(*anims, run_time=0.5)
        self.wait(hold if hold is not None else 0.8 + len(text) * 0.075)

    def do(self, *groups, t=0.8, hold=1.0):
        self.play(*[a for g in groups for a in g], run_time=t)
        self.wait(hold)

    def fly(self, src, dst, skeys, dkeys, values, t=1.5, hold=1.2):
        """Copy rows src -> dst: ghosts fly over, then the values change."""
        ghosts, moves = VGroup(), []
        for sk, dk in zip(skeys, dkeys):
            g = src.vals[sk].copy().set_color(YELLOW)
            target = g.copy().move_to([dst.x + dst.kw + g.width / 2, dst.ys[dk], 0])
            ghosts.add(g)
            moves.append(g.animate.move_to(target))
        self.play(LaggedStart(*moves, lag_ratio=0.12), run_time=t)
        self.play(*dst.put(**values), FadeOut(ghosts), run_time=0.4)
        self.wait(hold)

    def clear_all(self):
        self.play(*[FadeOut(m) for m in self.mobjects], run_time=0.6)
        self.cap = self.code = None
        self.fresh = []


TOP17 = "0x…fffe1000"
TOP18, TF18 = "0x…fffdf000", "0x…fffdeef0"
TOP19, TF19 = "0x…fffdd000", "0x…fffdcef0"


class ThreadClone(Base):
    def construct(self):
        # ---- two register sets
        self.head("线程创建：先分清 trapframe 和 context")
        cols = VGroup()
        for x, col, name, rows in (
            (-6.6, C_TF, "trapframe：用户态 ↔ 内核态",
             ["放在哪：内核栈页的最顶端", "存什么：x0–x30、elr、spsr、用户 sp，共 34 个", "谁来存：el0sync / el0irq 的 usavereg",
              "谁来取：urestorereg + eret", "为什么全存：陷入可能发生在任意一条指令上"]),
            (0.3, C_CTX, "context：线程 ↔ 调度器（都在内核态）",
             ["放在哪：struct proc 里；每个 CPU 还有一份 c->context", "存什么：sp、x18–x30，共 14 个", "谁来存：swtch(old, new) 的前半段",
              "谁来取：swtch 的后半段 + ret", "为什么只存 14 个：swtch 是函数调用，其余由编译器保存"])):
            b = RoundedRectangle(width=6.3, height=3.7, corner_radius=0.12, stroke_color=col, fill_color=col,
                                 fill_opacity=0.12).move_to([x + 3.15, 0.9, 0])
            h = fit(T(name, 22, col), 5.9).move_to([x + 3.15, 2.35, 0])
            body = VGroup(*[fit(T(r, 17), 5.9) for r in rows]).arrange(DOWN, aligned_edge=LEFT, buff=0.24)
            body.move_to([x + 0.2 + body.width / 2, 0.55, 0])
            cols.add(VGroup(b, h, body))
        self.play(FadeIn(cols[0], shift=RIGHT * 0.2), run_time=0.7)
        self.wait(5)
        self.play(FadeIn(cols[1], shift=LEFT * 0.2), run_time=0.7)
        self.wait(5)
        self.say("新线程从没跑过，这两份都没有“上次的值”。\n创建线程，就是由内核替它伪造这两份：先用 context 进内核，再用 trapframe 进用户态。", hold=5.5)
        self.clear_all()

        # ---- CPU 0 creates tid 18
        self.head("第一幕 · CPU 0：主线程（pid 17）创建 tid 18")
        cpu = Table(self, -6.98, 3.32, 3.6, "CPU 0 的寄存器", CPU_KEYS,
                    ["EL0", "libc __syscall: svc", "0x8970", "0x3fefffa898", "x1=0x24fa0 x2=0x28ff0", "主线程的值",
                     "libc 内的返回地址", "—", "—", "0x8970", "0x266000"], C_CPU, kw=1.12)
        cpu.name.set_color(WHITE)
        main = Task(self, -3.2, "pid 17 主线程", BLUE, "RUNNING", "0xffffffbffffe0000", ["上次 swtch 的旧值"] * 3,
                    ["旧值"] * 6)
        self.play(FadeIn(cpu.all()), FadeIn(main.all()), run_time=0.8)
        self.say("用户态 thread_create() 已做完两次 malloc：线程栈（栈顶 0x28ff0）和 start 记录（0x24fa0）。\n现在执行 svc：x0 = thread_boot，x1 = start，x2 = 栈顶。",
                 "thread_clone(thread_boot, start, top)  ->  svc #0")

        self.say("硬件只做几件事：把返回地址放进 ELR_EL1，状态放进 SPSR_EL1，升到 EL1，跳到向量表。\nsp 换成 SP_EL1，正好是主线程内核栈的顶。通用寄存器原封不动。",
                 "svc  ->  VBAR_EL1 + 0x400  ->  el0sync", hold=1.2)
        self.do(cpu.put(EL="EL1", pc="el0sync", sp=TOP17, elr_el1="0x3fefff9908", spsr_el1="EL0t"), main.sp("top"), hold=3)

        self.say("usavereg：sp 减 272，把 34 个值全部存进内核栈顶，这就是主线程的 trapframe。",
                 "sub sp, sp, #272 ; stp x0, x1, [sp] ... ; mrs x9, elr_el1 ; mrs x11, sp_el0", hold=1)
        self.do(cpu.put(sp="0x…fffe0ef0"), main.sp("tf"), hold=0.2)
        self.fly(cpu, main.tf, ["x0", "x1–x17", "x30", "elr_el1", "spsr_el1", "sp_el0"], TF_KEYS,
                 {"x0": "0x3fefffa898", "x1_to_x29": "x1=0x24fa0 x2=0x28ff0 …", "x30": "libc 内的返回地址",
                  "elr": "0x3fefff9908", "spsr": "EL0t", "sp": "0x8970"}, hold=2.2)

        self.say("usertrap 一路调到 do_clone，调用帧压在 trapframe 下面；寄存器被内核代码随便用，反正用户态的值已存好。\ndo_clone 先确认新线程的栈顶页有物理页（fault_in_user_range），没有就现在补上。",
                 "bl usertrap", hold=0.6)
        self.do(cpu.put(pc="do_clone()", sp="内核栈深处", x0="内核函数的值", x1_to_x17="内核函数的值", x18_to_x29="内核函数的值",
                        x30="内核返回地址"), main.push("usertrap → syscall → sys_clone → threadclone → do_clone"), main.sp("deep"), hold=1.5)

        # allocproc
        a = Task(self, 2.0, "tid 18 线程 a", GREEN, "USED", "0xffffffbffffde000", ["0", "0", "0"], ["0"] * 6)
        self.say("allocproc()：取一个空的 struct proc 和一页内核栈，页顶留出 trapframe 并清零。",
                 "sp = p->kstack + PGSIZE - sizeof(*p->trapframe)", hold=0.5)
        self.play(FadeIn(a.all(), shift=LEFT * 0.3), run_time=0.9)
        self.wait(2)
        self.say("伪造第一份：context。x30 = forkret，sp = trapframe 的地址。\n以后 swtch 的 ret 会“返回”到 forkret，虽然从来没有人在那里调用过 swtch。",
                 "p->context.x30 = (uint64)forkret;  p->context.sp = (uint64)sp;", hold=1)
        self.do(a.ctx.put(sp=TF18, x30="forkret 0x…80082be4"), hold=4.5)

        self.say("CLONE_VM：丢掉 allocproc 给的空 vmspace，改指主线程的那一份。两个线程共用页表 0x266000。",
                 "vm->refcount++;  np->vm = vm;", hold=3.2)

        self.say("伪造第二份：trapframe。先整份复制主线程的……", "*np->trapframe = *p->trapframe;", hold=0.4)
        self.fly(main.tf, a.tf, TF_KEYS, TF_KEYS,
                 {"x0": "0x3fefffa898", "x1_to_x29": "x1=0x24fa0 x2=0x28ff0 …", "x30": "libc 内的返回地址",
                  "elr": "0x3fefff9908", "spsr": "EL0t", "sp": "0x8970"}, hold=1.5)
        self.say("……再改 4 个：从 thread_boot 开始跑，参数是 start，没有返回地址，用自己的栈。\nspsr 沿用主线程的 EL0t，所以 eret 会落到用户态。",
                 "elr = entry;  x0 = arg;  x30 = 0;  sp = stack;", hold=0.8)
        self.do(a.tf.put(elr="thread_boot 0x3fefffa898"), t=0.5, hold=0.5)
        self.do(a.tf.put(x0="start 0x24fa0"), t=0.5, hold=0.5)
        self.do(a.tf.put(x30="0"), t=0.5, hold=0.5)
        self.do(a.tf.put(sp="0x28ff0"), t=0.5, hold=3)

        self.say("make_runnable：tid 18 进运行队列。它还一条指令都没执行，但两份现场都备好了。", "make_runnable(np, 0);", hold=0.5)
        self.do(a.set_state("RUNNABLE"), hold=2.5)

        self.say("主线程这边：系统调用返回值 18 写进自己 trapframe 的 x0，调用帧逐层弹掉。", "p->trapframe->x0 = 18", hold=0.4)
        self.do(main.tf.put(x0="18"), main.pop(), main.sp("tf"), cpu.put(pc="urestorereg", sp="0x…fffe0ef0"), hold=1.5)
        self.say("urestorereg 把 trapframe 装回 CPU，eret 回到 svc 的下一条。\n注意：主线程全程没有用到 context，因为它没有让出 CPU。", "urestorereg ; eret", hold=0.4)
        self.fly(main.tf, cpu, TF_KEYS, ["x0", "x1–x17", "x30", "elr_el1", "spsr_el1", "sp_el0"],
                 {"x0": "18", "x1_to_x17": "x1=0x24fa0 x2=0x28ff0", "x18_to_x29": "主线程的值", "x30": "libc 内的返回地址",
                  "elr_el1": "0x3fefff9908", "spsr_el1": "EL0t", "sp_el0": "0x8970"}, hold=0.4)
        self.do(cpu.put(EL="EL0", pc="0x3fefff9908", sp="0x8970"), main.sp_off(), hold=4)
        self.clear_all()


class ThreadSwitch(Base):
    def first_entry(self, cpu, cctx, t, name, tf_addr, top, start, usp, slow=True):
        """scheduler -> task that has never run: forged context, then trapframe."""
        k = 1.0 if slow else 0.45
        self.do(t.set_state("RUNNING"), cpu.put(TTBR0="0x266000"), hold=1.2 * k)
        self.say("swtch 前半段：调度器自己的 sp、x18–x30 存进 c->context。\nx30 是 scheduler() 里 swtch 的下一条，将来靠它回来。" if slow
                 else "swtch 前半段：调度器的现场又存进 c->context。", "stp x10/*sp*/, x18, [x9] ... stp x29, x30, [x9, #96]   // x9 = old", hold=0.4)
        self.fly(cpu, cctx, ["sp", "x18–x29", "x30"], CTX_KEYS,
                 {"sp": "CPU 1 调度栈", "x18_to_x29": "调度器的值", "x30": "scheduler: swtch 之后"}, hold=2 * k)
        self.say(f"swtch 后半段：从 {name} 的 context 装入。sp 一变，CPU 就站到了 {name} 的内核栈上。\n只换了这 14 个；x0–x17 仍是调度器留下的，没有意义。" if slow
                 else f"swtch 后半段：{name} 也是第一次跑，它的 context 同样是伪造的。", "ldp x10/*sp*/, x18, [x9] ... ldp x29, x30, [x9, #96] ; mov sp, x10   // x9 = new", hold=0.4)
        self.fly(t.ctx, cpu, CTX_KEYS, ["sp", "x18–x29", "x30"], {"sp": tf_addr, "x18_to_x29": "0", "x30": "forkret"}, hold=0.2)
        self.do(t.sp("tf"), hold=2 * k)
        self.say("ret：跳到 x30。swtch 从调度器进去，却从 forkret 出来，这一步就是线程切换。" if slow
                 else "ret → forkret。", "ret", hold=0.4)
        self.do(cpu.put(pc="forkret()"), t.push("forkret 的栈帧"), t.sp("deep"), hold=2.6 * k)
        if slow:
            self.say("forkret：放掉调度器替它拿着的 p->lock，然后 usertrapret(p->trapframe)。\nmov sp, x0 把 sp 直接拨回 trapframe，forkret 的栈帧就此作废，它永远不返回。",
                     "release(&p->lock);  usertrapret(tf);   // mov sp, x0 ; b trapret", hold=0.6)
        self.do(cpu.put(pc="trapret", sp=tf_addr), t.pop(), t.sp("tf"), hold=1.8 * k)
        self.say("urestorereg：34 个寄存器从 trapframe 装入，elr、spsr、用户 sp 进各自的系统寄存器。" if slow
                 else "urestorereg：装入它自己的 trapframe。", "msr elr_el1, x9 ; msr spsr_el1, x10 ; msr sp_el0, x11 ; ldp x0, x1, [sp] ... ; add sp, sp, #272", hold=0.4)
        self.fly(t.tf, cpu, TF_KEYS, ["x0", "x1–x17", "x30", "elr_el1", "spsr_el1", "sp_el0"],
                 {"x0": f"start {start}", "x1_to_x17": "复制来的值（没用）", "x30": "0", "elr_el1": "thread_boot",
                  "spsr_el1": "EL0t", "sp_el0": usp}, hold=0.2)
        self.do(cpu.put(sp=top, x18_to_x29="复制来的值（没用）"), t.sp("top"), hold=1.5 * k)
        self.say("eret：pc = ELR_EL1，降到 EL0，sp 换成 SP_EL0。线程第一次踏进用户态，落在 thread_boot。" if slow
                 else f"eret：{name} 进入用户态，同一个 thread_boot，不同的栈。", "eret", hold=0.4)
        self.do(cpu.put(EL="EL0", pc="thread_boot", sp=usp), t.sp_off(), hold=2.8 * k)

    def irq_out(self, cpu, cctx, t, name, tf_addr, top, usp, slow=True):
        k = 1.0 if slow else 0.45
        self.say(f"时钟中断打断 {name}。进内核的方式和 svc 一样：usavereg 把 34 个寄存器存进它自己的 trapframe。\n伪造的值被真实的现场覆盖。" if slow
                 else f"轮到 {name} 被时钟打断：trapframe 存下用户态现场。", "el0irq: usavereg", hold=0.5)
        self.do(cpu.put(EL="EL1", pc="el0irq", sp=tf_addr, elr_el1="worker 被打断处", sp_el0=usp), t.sp("tf"), hold=0.3)
        self.fly(cpu, t.tf, ["x0", "x1–x17", "x30", "elr_el1", "spsr_el1", "sp_el0"], TF_KEYS,
                 {"x0": "worker 的值", "x1_to_x29": "worker 的值", "x30": "worker 的值", "elr": "worker 被打断处",
                  "spsr": "EL0t", "sp": usp}, hold=1.8 * k)
        self.say("userirq 发现时间片用完：yield → sched → swtch(&p->context, &c->context)。" if slow
                 else "yield → sched → swtch。", "bl userirq  ->  yield()  ->  sched()  ->  swtch()", hold=0.4)
        self.do(cpu.put(pc="swtch", sp="内核栈深处", x0="内核函数的值", x1_to_x17="内核函数的值",
                        x18_to_x29="内核函数的值", x30="sched: swtch 之后"),
                t.set_state("RUNNABLE"), t.push("userirq → yield → sched"), t.sp("deep"), hold=1.8 * k)
        self.say("swtch 前半段：这次存的是真的。sp 指向内核栈深处，x30 指向 sched() 内部。\n调用链 userirq → yield → sched 原样留在它的内核栈里。" if slow
                 else f"{name} 的 context 也换成真实值。", "swtch(&p->context, &mycpu()->context);", hold=0.4)
        self.fly(cpu, t.ctx, ["sp", "x18–x29", "x30"], CTX_KEYS,
                 {"sp": "内核栈深处", "x18_to_x29": "内核函数的值", "x30": "sched: swtch 之后"}, hold=2.6 * k)
        self.say("swtch 后半段：装入 c->context，ret 回到 scheduler()，站回调度栈。然后 switchkvm 清掉 TTBR0。" if slow
                 else "回到调度器。", "ret  ->  scheduler();  switchkvm();", hold=0.4)
        self.fly(cctx, cpu, CTX_KEYS, ["sp", "x18–x29", "x30"],
                 {"sp": "CPU 1 调度栈", "x18_to_x29": "调度器的值", "x30": "scheduler: swtch 之后"}, hold=0.2)
        self.do(cpu.put(pc="scheduler()", TTBR0="0"), t.sp_off(), hold=2 * k)

    def construct(self):
        self.head("第二幕 · CPU 1：调度器第一次运行 tid 18，再切换到 tid 19")
        cpu = Table(self, -6.98, 3.32, 3.6, "CPU 1 的寄存器", CPU_KEYS,
                    ["EL1", "scheduler()", "CPU 1 调度栈", "—", "—", "调度器的值", "scheduler: swtch 之后", "—", "—", "—", "0"],
                    C_CPU, kw=1.12)
        cpu.name.set_color(WHITE)
        cctx = Table(self, -6.98, -1.0, 3.6, "c->context（CPU 1 的调度器）", CTX_KEYS, ["旧值"] * 3, TEAL, kw=1.12)
        copied = "复制自主线程"
        a = Task(self, -3.2, "tid 18 线程 a", GREEN, "RUNNABLE", "0xffffffbffffde000", [TF18, "0", "forkret 0x…80082be4"],
                 ["start 0x24fa0", copied, "0", "thread_boot 0x3fefffa898", "EL0t", "0x28ff0"])
        b = Task(self, 2.0, "tid 19 线程 b", TEAL, "RUNNABLE", "0xffffffbffffdc000", [TF19, "0", "forkret 0x…80082be4"],
                 ["start 0x20f60", copied, "0", "thread_boot 0x3fefffa898", "EL0t", "0x24fb0"])
        self.play(*[FadeIn(m.all()) for m in (cpu, cctx, a, b)], run_time=0.9)
        self.say("两个新线程都备好了伪造的 context 和 trapframe。假设它们都排在 CPU 1 上\n（实测那次它们跑在不同的 CPU 上，切换步骤相同）。", hold=4.5)
        self.say("scheduler() 选中 tid 18：状态改成 RUNNING，switchuvm 把 TTBR0 换成共用的页表 0x266000。",
                 "switchuvm(p);  swtch(&c->context, &p->context);", hold=1)
        self.first_entry(cpu, cctx, a, "tid 18", TF18, TOP18, "0x24fa0", "0x28ff0")
        self.say("thread_boot 把 start 拷到自己的栈上，free 掉原记录，然后调用 worker(&loops)。",
                 "start = *opaque;  free(opaque);  start.fn(start.arg);", hold=0.5)
        self.do(cpu.put(pc="worker()", sp="a 的栈内", x0="worker 的值", x1_to_x17="worker 的值",
                        x18_to_x29="worker 的值", x30="worker 的值"), hold=2)

        self.irq_out(cpu, cctx, a, "tid 18", TF18, TOP18, "a 的栈内")

        self.say("调度器选中 tid 19，同样的路再走一遍。", "switchuvm(p);  swtch(&c->context, &p->context);", hold=0.4)
        self.first_entry(cpu, cctx, b, "tid 19", TF19, TOP19, "0x20f60", "0x24fb0", slow=False)
        self.do(cpu.put(pc="worker()", sp="b 的栈内", x0="worker 的值", x1_to_x17="worker 的值",
                        x18_to_x29="worker 的值", x30="worker 的值"), hold=0.6)
        self.irq_out(cpu, cctx, b, "tid 19", TF19, TOP19, "b 的栈内", slow=False)

        # ---- resume tid 18 for real
        self.say("再次选中 tid 18。这次和第一次不同：它的 context 是真的，x30 不再是 forkret。",
                 "switchuvm(p);  swtch(&c->context, &p->context);", hold=0.6)
        self.do(a.set_state("RUNNING"), cpu.put(TTBR0="0x266000"), hold=1)
        self.fly(a.ctx, cpu, CTX_KEYS, ["sp", "x18–x29", "x30"],
                 {"sp": "内核栈深处", "x18_to_x29": "内核函数的值", "x30": "sched: swtch 之后"}, hold=0.3)
        self.do(a.sp("deep"), hold=1)
        self.say("ret 回到 sched() 里，就像 swtch 这个函数刚刚正常返回。\n再沿留在栈上的调用链逐层返回：sched → yield → userirq → trapret。", "ret", hold=0.4)
        self.do(cpu.put(pc="sched()"), hold=2.2)
        self.do(cpu.put(pc="trapret", sp=TF18), a.pop(), a.sp("tf"), hold=1.5)
        self.say("最后还是 urestorereg + eret：从 trapframe 恢复用户态现场，接着 worker 被打断的那一条继续跑。", "urestorereg ; eret", hold=0.4)
        self.fly(a.tf, cpu, TF_KEYS, ["x0", "x1–x17", "x30", "elr_el1", "spsr_el1", "sp_el0"],
                 {"x0": "worker 的值", "x1_to_x17": "worker 的值", "x30": "worker 的值", "elr_el1": "worker 被打断处",
                  "spsr_el1": "EL0t", "sp_el0": "a 的栈内"}, hold=0.2)
        self.do(cpu.put(EL="EL0", pc="worker 被打断处", sp="a 的栈内", x18_to_x29="worker 的值"), a.sp_off(), hold=3)
        self.clear_all()

        # ---- summary
        self.head("小结：切换一个线程 = 两次保存 + 两次恢复")
        rows = [("", "第一次运行", "以后每次运行"),
                ("context 从哪来", "allocproc 伪造", "上次 swtch 存下的"),
                ("swtch 的 ret 去哪", "forkret", "sched() 里 swtch 的下一条"),
                ("怎么走到 trapret", "forkret → usertrapret", "sched → yield → userirq 逐层返回"),
                ("trapframe 从哪来", "do_clone 复制后改 4 个字段", "上次 usavereg 存下的"),
                ("eret 去哪", "thread_boot", "用户态被打断的那一条")]
        g = VGroup()
        xs, ws = (-6.6, -3.2, 1.6), (3.3, 4.7, 5.0)
        for i, r in enumerate(rows):
            line = VGroup()
            for j, s in enumerate(r):
                y = 2.7 - i * 0.68
                cell = Rectangle(width=ws[j], height=0.62, stroke_color=GREY_D, stroke_width=1,
                                 fill_color=C_TF if i >= 4 else C_CTX, fill_opacity=0 if i == 0 else 0.16
                                 ).move_to([xs[j] + ws[j] / 2, y, 0])
                line.add(cell)
                if s:
                    line.add(fit(T(s, 18, YELLOW if i == 0 else GREY_B if j == 0 else WHITE), ws[j] - 0.2).move_to(cell))
            g.add(line)
        self.play(LaggedStart(*[FadeIn(l, shift=RIGHT * 0.2) for l in g], lag_ratio=0.5), run_time=3.5)
        path = VGroup(T("切出：用户态 —usavereg→ trapframe，再 内核态 —swtch→ p->context", 20, ORANGE),
                      T("切入：p->context —swtch、ret→ 内核态，再 trapframe —urestorereg、eret→ 用户态", 20, ORANGE)
                      ).arrange(DOWN, buff=0.16).move_to([0, -2.15, 0])
        self.play(FadeIn(path), run_time=0.6)
        self.say("context 决定在内核里从哪里继续，trapframe 决定在用户态从哪里继续。", hold=8)
