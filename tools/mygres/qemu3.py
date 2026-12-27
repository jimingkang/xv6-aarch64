#!/usr/bin/env python3
"""Three xv6 guests in QEMU as one mygres cluster.

  make kernel/kernel8-xv6_wifi.img fs.img qemu-sd-image
  python3 tools/mygres/qemu3.py DIR [KERNEL [SDIMAGE]]

DIR gets a copy of the SD card image for each guest (512 MiB each) and what
each guest printed (vm0.log ...).  Every guest has its own network; ports 5432
(SQL) and 5433 (the other nodes) of each are forwarded from this machine, and a
guest reaches another one as 10.0.2.2:PORT.  Takes about four minutes.
"""
import os
import re
import select
import shutil
import signal
import subprocess
import sys
import time

R = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
D = os.path.abspath(sys.argv[1])
K = os.path.abspath(sys.argv[2] if len(sys.argv) > 2 else R + "/kernel/kernel8-xv6_wifi.img")
SD = os.path.abspath(sys.argv[3] if len(sys.argv) > 3 else R + "/build/qemu-rpi3-sd.img")
sys.path.insert(0, R + "/tools/mygres")
import pg

N = 3
BASE = 25000 + os.getpid() % 1000 * 10
SQL = [BASE + i for i in range(N)]
NODE = [BASE + 5 + i for i in range(N)]
failures = 0


class VM:
    def __init__(self, i, fresh):
        self.i, self.text = i, ""
        card = "%s/sd%d.img" % (D, i)
        if fresh:
            shutil.copyfile(SD, card)
        self.log = open("%s/vm%d.log" % (D, i), "a")
        net = "user,id=net0,ipv4=on,ipv6=off,net=10.0.2.0/24"
        net += ",hostfwd=tcp:127.0.0.1:%d-:5432,hostfwd=tcp:127.0.0.1:%d-:5433" % (SQL[i], NODE[i])
        self.p = subprocess.Popen(
            ["qemu-system-aarch64", "-machine", "raspi3b", "-kernel", K, "-display", "none",
             "-chardev", "stdio,id=u,signal=off", "-serial", "null", "-serial", "chardev:u",
             "-monitor", "none", "-drive", "file=%s,if=sd,format=raw" % card,
             "-dtb", R + "/firmware/bcm2710-rpi-3-b.dtb", "-netdev", net,
             "-device", "usb-net,netdev=net0,mac=52:54:00:12:34:56"],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)

    def pump(self, wait=0):
        """Take what the guest printed; a full pipe would stop it."""
        while select.select([self.p.stdout], [], [], wait)[0]:
            d = os.read(self.p.stdout.fileno(), 65536)
            if not d:
                break
            d = d.decode("latin1")
            self.log.write(d)
            self.log.flush()
            self.text += d
            wait = 0

    def wait(self, pattern, seconds):
        end = time.time() + seconds
        while time.time() < end:
            m = re.search(pattern, self.text)
            if m:
                out, self.text = self.text[:m.end()], self.text[m.end():]
                return out
            self.pump(0.2)
        return None

    def type(self, line):
        for c in line + "\n":                   # the console drops fast input
            self.p.stdin.write(c.encode())
            self.p.stdin.flush()
            time.sleep(0.015)

    def cmd(self, line, seconds=60):
        self.text = ""
        self.type(line + " ; echo D" "ONE")
        return self.wait(r"\nDONE", seconds) or ""

    def boot(self, fresh):
        ok = self.wait("login:", 90) and True
        self.type("root")
        self.wait("assword", 10)
        self.type("xv6")
        self.wait(r"[#$] ", 15)
        ok = ok and "DONE" in self.cmd("dhcp usb0", 40)
        if fresh:
            self.cmd("mygres init")
            others = " ".join(":5433" if j == self.i else "10.0.2.2:%d" % NODE[j] for j in range(N))
            ok = ok and "this is node" in self.cmd("mygres cluster %d %s" % (self.i, others))
        self.type("mygresd 4 &")
        self.wait("listening on 5433", 20)
        time.sleep(2)
        check("guest %d started" % self.i, ok)

    def kill(self):
        self.p.kill()
        self.p.wait()


def check(what, ok, more=""):
    global failures
    failures += not ok
    print("%-46s %s %s" % (what, "ok" if ok else "FAIL", more), flush=True)


def connect(i, gateway=False):
    """A session with a node.  Without gateway the node does not pass to the
    primary what it cannot do itself."""
    pg.where = ("127.0.0.1", SQL[i])
    c = pg.Session(tries=1)
    c.s.settimeout(20)
    if not gateway and c.q("SET gateway = off") != []:
        raise OSError("SET gateway")
    return c


def ask(i, sql):
    try:
        c = connect(i)
        try:
            return c.q(sql)
        finally:
            c.close()
    except (SystemExit, OSError):
        return None


def through(c, keys):
    """Insert the keys with a session that stays with its node, and look at each
    with the next query there."""
    done = 0
    try:
        for k in keys:
            if c.q("INSERT INTO t VALUES (%d, %d)" % (k, k * 7)) == [] and \
               c.q("SELECT v FROM t WHERE id = %d" % k) == [[str(k * 7)]]:
                done += 1
    except OSError:
        pass
    return done


def primary(vms, seconds=60):
    end = time.time() + seconds
    while time.time() < end:
        for v in vms:
            v.pump()
            if ask(v.i, "SHOW transaction_read_only") == [["off"]]:
                return v.i
        time.sleep(0.3)
    return None


def write(vms, keys, want):
    """Insert the keys on the primary, wherever that is by then."""
    done = again = 0
    p = None
    for k in keys:
        for attempt in range(6):
            p = primary(vms) if p is None else p
            r = ask(p, "INSERT INTO t VALUES (%d, %d)" % (k, k * 7)) if p is not None else None
            if r == [] or (attempt and r == "23505"):   # 23505: the try before did it
                done += 1
                break
            p = None
            again += 1
    return done == want, "%d tried again" % again if again else ""


def same(vms, n, seconds=60):
    end = time.time() + seconds
    while True:
        got = []
        for v in vms:
            v.pump()
            r = ask(v.i, "SELECT id, v FROM t")
            got.append(sorted((int(a), int(b)) for a, b in r) if isinstance(r, list) else r)
        if all(g == [(k, k * 7) for k in range(1, n + 1)] for g in got):
            return True, ""
        if time.time() > end:
            return False, str([len(g) if isinstance(g, list) else g for g in got])
        time.sleep(0.5)


def state(vms):
    for v in vms:
        print("   ", ask(v.i, "SHOW cluster"), flush=True)


def main():
    os.makedirs(D, exist_ok=True)
    for i in range(N):
        if os.path.exists("%s/vm%d.log" % (D, i)):
            os.remove("%s/vm%d.log" % (D, i))
    vms = [VM(i, True) for i in range(N)]
    try:
        for v in vms:
            v.boot(True)
        t = time.time()
        p = primary(vms)
        check("a primary is chosen", p is not None, "node %s, %.1f s" % (p, time.time() - t))
        state(vms)
        check("create table", ask(p, "CREATE TABLE t (id int PRIMARY KEY, v int)") == [])
        t = time.time()
        ok, more = write(vms, range(1, 21), 20)
        check("20 writes", ok, "%.0f ms each %s" % ((time.time() - t) * 50, more))
        check("all three have 20 rows", *same(vms, 20))
        standby = (p + 1) % N
        check("a standby refuses a write", ask(standby, "INSERT INTO t VALUES (99, 1)") == "25006")
        g = connect(standby, True)
        check("with a gateway it is a node for everything",
              g.q("SHOW transaction_read_only") == [["off"]] and "standby" in g.q("SHOW cluster")[0][0])
        t = time.time()
        check("20 writes through the standby, each seen there", through(g, range(21, 41)) == 20,
              "%.0f ms for a write and a query" % ((time.time() - t) * 50))
        check("a transaction through the standby",
              g.q("BEGIN") == [] and g.q("UPDATE t SET v = 0 WHERE id = 40") == [] and
              g.q("SELECT v FROM t WHERE id = 40") == [["0"]] and g.q("ROLLBACK") == [] and
              g.q("SELECT v FROM t WHERE id = 40") == [["280"]])
        check("all three have 40 rows", *same(vms, 40))

        print("--- power off the primary, node %d" % p, flush=True)
        vms[p].kill()
        rest = [v for v in vms if v.i != p]
        t = time.time()
        q = primary(rest)
        check("another primary", q is not None, "node %s, %.1f s" % (q, time.time() - t))
        check("the session with the standby goes on", through(g, [41]) == 1)
        g.close()
        check("19 writes with two nodes", *write(rest, range(42, 61), 19))
        check("both have 60 rows", *same(rest, 60))
        print("--- power on node %d" % p, flush=True)
        vms[p] = VM(p, False)
        vms[p].boot(False)
        check("all three have 60 rows", *same(vms, 60, 90))
        state(vms)

        p = primary(vms)
        print("--- freeze the primary, node %s: connected but silent" % p, flush=True)
        os.kill(vms[p].p.pid, signal.SIGSTOP)
        rest = [v for v in vms if v.i != p]
        t = time.time()
        q = primary(rest, 120)
        check("another primary", q is not None, "node %s, %.1f s" % (q, time.time() - t))
        check("20 writes with two nodes", *write(rest, range(61, 81), 20))
        check("both have 80 rows", *same(rest, 80))
        print("--- let node %s run again" % p, flush=True)
        os.kill(vms[p].p.pid, signal.SIGCONT)
        check("all three have 80 rows", *same(vms, 80, 180))
        check("10 writes with three nodes", *write(vms, range(81, 91), 10))
        check("all three have 90 rows", *same(vms, 90))
        state(vms)

        for v in vms:                           # by the console, not the network
            out = [l for l in v.cmd("mygres cluster", 30).splitlines() if "mygres: node" in l]
            check("guest %d: mygres cluster" % v.i, len(out) == 1, out[0][8:] if out else "")
            check("guest %d: ping" % v.i, "bytes from 10.0.2.2" in v.cmd("ping 10.0.2.2", 30))
        for v in vms:
            v.pump()
            log = open("%s/vm%d.log" % (D, v.i), errors="replace").read()
            check("guest %d: no panic" % v.i, "panic" not in log.lower())
        terms = [l.strip() for i in range(N) for l in open("%s/vm%d.log" % (D, i), errors="replace")
                 if "primary of term" in l or "not the primary" in l]
        print("primaries: %s" % "; ".join(sorted(t.replace("mygres: ", "") for t in terms)), flush=True)
    finally:
        for v in vms:
            v.kill()
    print("FAILURES=%d" % failures)
    return failures != 0


sys.exit(main())
