"""Debug mygres inside QEMU with aarch64-elf-gdb, next to the kernel.

Used by "Debug mygres commit (QEMU)" in .vscode/launch.json, or by hand while
`make qemu-gdb` runs:
    aarch64-elf-gdb -nx kernel/kernel -ex "source tools/mygres/gdb.py" \\
        -ex "target remote 127.0.0.1:25501"

In xv6, keep the server on one CPU: gdb steps a CPU, not a process, and loses a
process that moves to another one while it sleeps.
    mygres init
    taskset 1 mygresd 4 &
    mygres put 10 1"""
import os
import gdb

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
USER_END = 1 << 38


def current_process():
    """What the CPU of the selected thread runs: (pid, name)."""
    p = gdb.parse_and_eval("cpus[%d].proc" % (gdb.selected_thread().num - 1))
    return (int(p["pid"]), p["name"].string()) if int(p) else (0, "")


class InMygres(gdb.Function):
    """$in_mygres(): every xv6 program is loaded at address 0, so a user address
    alone does not say which program is there."""
    def __init__(self):
        super().__init__("in_mygres")

    def invoke(self):
        return current_process()[1] == "mygres"


def restrict(b):
    if b.condition is None and any(l.address and l.address < USER_END for l in b.locations):
        b.condition = "$in_mygres()"


def find_db():
    """db of the selected function or of a caller; None in the kernel, whose
    stack does not lead back to mygres."""
    f = gdb.selected_frame()
    for _ in range(32):
        try:
            return f.read_var("db")
        except ValueError:
            f = f.older()
        if f is None:
            break
    return None


class TxState(gdb.Command):
    """txstate: the transaction being committed and how far the log is."""
    def __init__(self):
        super().__init__("txstate", gdb.COMMAND_DATA)

    def invoke(self, arg, tty):
        pid, name = current_process()
        db = find_db()
        if db is None:
            print("pid %d %s, not in a mygres function: only the process is known" % (pid, name))
            return
        s, me = db["shm"].dereference(), int(db["self"])
        rec = gdb.parse_and_eval("&commit_record").dereference()
        buf = int(s["active_buf"])
        print("pid %d %s, backend %d" % (pid, name, me))
        print("staged changes      %d" % s["staged"][me]["nops"])
        print("commit_record       txid %d  lsn %d  length %d  operations %d" % tuple(
            int(rec[f]) for f in ("txid", "lsn", "length", "nops")))
        print("in memory           db_txid %d" % s["db_txid"])
        print("safe on the card    durable_txid %d" % s["durable_txid"])
        print("log buffer %d        %d bytes, flushing %d" % (buf, s["buf_used"][buf], s["flushing"]))


InMygres()
TxState()
gdb.execute("set confirm off")
gdb.execute("add-symbol-file %s/user/mygres/mygres.debug -o 0" % ROOT, to_string=True)
gdb.events.breakpoint_created.connect(restrict)
