"""Look at epoll inside QEMU with aarch64-elf-gdb.

Used by "Debug epoll (QEMU)" in .vscode/launch.json, or by hand while
`make qemu-gdb-net` runs:
    aarch64-elf-gdb -nx kernel/kernel -ex "source tools/epoll_gdb.py" \\
        -ex "target remote 127.0.0.1:25501"

In xv6:
    dhcp usb0
    taskset 1 epollweb &
On the Mac:
    curl http://127.0.0.1:18080/

Commands:
    epshow          every epoll instance: tree, ready list, wait queues
    epbreak         breakpoints on the way of one event through epoll
    epuser          symbols of user/epollweb.c, for breakpoints in it"""
import os
import gdb

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
USER_END = 1 << 38


def container(ptr, type_name, member):
    """The struct that holds *ptr as its field `member` (a dotted path)."""
    t = gdb.lookup_type(type_name)
    off, inner = 0, t
    for name in member.split("."):
        f = inner[name]
        off += f.bitpos // 8
        inner = f.type.strip_typedefs()
    return gdb.Value(int(ptr) - off).cast(t.pointer())


def ring(head):
    """The struct list_head pointers on a circular list, without its head."""
    n, first = head["next"], int(head.address)
    for _ in range(1000):
        if int(n) == first or int(n) == 0:
            return
        yield n
        n = n["next"]
    print("  ... more than 1000 entries, or a broken list")


def func_name(ptr):
    return gdb.execute("info symbol %d" % int(ptr), to_string=True).split()[0]


def proc_on(cpu):
    p = gdb.parse_and_eval("cpus[%d].proc" % cpu)
    return (int(p["pid"]), p["name"].string()) if int(p) else (0, "")


def queue_name(wq):
    """tcp_pollwq[i], or the symbol or address for any other queue."""
    first = gdb.parse_and_eval("&tcp_pollwq[0]")
    count = gdb.lookup_global_symbol("tcp_pollwq") or gdb.lookup_static_symbol("tcp_pollwq")
    n = count.type.range()[1] + 1
    i = (int(wq) - int(first)) // first.type.target().sizeof
    if 0 <= i < n:
        return "tcp_pollwq[%d]" % i
    return "queue at %#x" % int(wq)


def tree(node, depth, out):
    if int(node) == 0:
        return
    tree(node["right"], depth + 1, out)
    out.append((depth, container(node, "struct epitem", "rbn")))
    tree(node["left"], depth + 1, out)


class EpShow(gdb.Command):
    """epshow: every epoll instance: its tree, its ready list, and for each
    watch the wait queue it is on and who else is there."""
    def __init__(self):
        super().__init__("epshow", gdb.COMMAND_DATA)

    def invoke(self, arg, tty):
        table = gdb.parse_and_eval("epolls")
        seen = 0
        for i in range(table.type.range()[1] + 1):
            ep = table[i]
            if not int(ep["used"]):
                continue
            seen += 1
            print("epolls[%d] at %#x: %d watched, %d ready" %
                  (i, int(ep.address), ep["nitems"], ep["nready"]))
            items = []
            tree(ep["rbr"]["node"], 0, items)
            print("  tree (right side on top)")
            for depth, it in items:
                print("    %sfd %d %s" % ("      " * depth, it["fd"],
                                          "black" if int(it["rbn"]["color"]) else "red"))
            ready = [container(n, "struct epitem", "rdllink") for n in ring(ep["rdllist"])]
            print("  ready list: head -> %shead" %
                  "".join("fd %d -> " % it["fd"] for it in ready))
            print("  wait queues")
            for _, it in sorted(items, key=lambda x: int(x[1]["fd"])):
                wq = it["wait"]["head"]
                if int(wq) == 0:
                    print("    fd %d: on no queue" % it["fd"])
                    continue
                who = []
                for n in ring(wq["list"]):
                    e = container(n, "struct wait_queue_entry", "link")
                    f = func_name(e["func"])
                    if f == "ep_poll_callback":
                        f += "(fd %d)" % e["private"].cast(it.type)["fd"]
                    who.append(f + " -> ")
                print("    fd %d: %s: head -> %shead" % (it["fd"], queue_name(wq), "".join(who)))
            # ep->wq: one struct ep_waiter for each process in epoll_wait()
            asleep = []
            for n in ring(ep["wq"]):
                w = container(n, "struct ep_waiter", "link")
                p = w["p"]
                asleep.append("%s (pid %d%s)" % (p["name"].string(), p["pid"],
                              ", has a timeout" if int(w["timed"]) else ""))
            print("  asleep in epoll_wait (ep->wq): %s" % (", ".join(asleep) or "nobody"))
        if not seen:
            print("no epoll instance is in use")


class EpBreak(gdb.Command):
    """epbreak: stop where a watch is added, where a wait queue calls epoll,
    where epoll_wait() looks at a file, and where it goes to sleep."""
    def __init__(self):
        super().__init__("epbreak", gdb.COMMAND_BREAKPOINTS)

    def invoke(self, arg, tty):
        src = open(ROOT + "/kernel/fs/epoll.c").read().split("\n")

        def line(text):
            found = [i + 1 for i, l in enumerate(src) if text in l]
            return "kernel/fs/epoll.c:%d" % found[-1]
        for where in ("epollctl", "ep_poll_callback",
                      line("current = filepoll(it->file, it->events, 0)"),
                      line("sleep(&w, &ep->lock)")):
            gdb.execute("break " + where)


class InEpollweb(gdb.Function):
    """$in_epollweb(): every xv6 program is loaded at the same address, so a
    user address alone does not say which program is there."""
    def __init__(self):
        super().__init__("in_epollweb")

    def invoke(self):
        return proc_on(gdb.selected_thread().num - 1)[1] == "epollweb"


def restrict(b):
    if b.condition is None and any(l.address and l.address < USER_END for l in b.locations):
        b.condition = "$in_epollweb()"


class EpUser(gdb.Command):
    """epuser: load the symbols of user/epollweb.c."""
    def __init__(self):
        super().__init__("epuser", gdb.COMMAND_FILES)

    def invoke(self, arg, tty):
        gdb.execute("add-symbol-file %s/user/_epollweb -o 0" % ROOT, to_string=True)


EpShow()
EpBreak()
EpUser()
InEpollweb()
gdb.execute("set confirm off")
gdb.events.breakpoint_created.connect(restrict)
