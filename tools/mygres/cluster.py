#!/usr/bin/env python3
"""Three mygres servers on this machine as one cluster.
cluster.py DIR [SECONDS]   (DIR has the program made by run.sh)

Every node runs in its own directory DIR/n0, n1, n2.  The connections between
them go through a proxy here, which can close them or silently stop passing
data, as a broken network would.  The tests kill and restart nodes, cut the
network, and check each time that
  - a write that was confirmed to the client is on every node afterwards
  - all nodes end up with the same rows
SECONDS is how long the last test goes on at random; default 20."""
import os, random, shutil, signal, socket, subprocess, sys, threading, time
import pg
from pg import check

N = 3
BASE = 21000 + os.getpid() % 1000 * 30    # 30 ports for each run
SQL = [BASE + i for i in range(N)]              # SQL clients
NODE = [BASE + 10 + i for i in range(N)]        # where a node listens for the others
nodes = [None] * N
acked, unsure = {}, {}                          # id -> v of the writes


class Proxy(threading.Thread):
    """Node a reaches node b through this port."""

    def __init__(self, a, b):
        super().__init__(daemon=True)
        self.port, self.target, self.mode, self.pairs = BASE + 20 + a * N + b, NODE[b], "ok", []
        self.listener = socket.socket()
        self.listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.listener.bind(("127.0.0.1", self.port))
        self.listener.listen(8)
        self.start()

    def run(self):
        while True:
            c = self.listener.accept()[0]
            if self.mode == "closed":
                c.close()
                continue
            try:
                t = socket.create_connection(("127.0.0.1", self.target), 2)
                t.settimeout(None)
            except OSError:
                c.close()
                continue
            self.pairs.append((c, t))
            for x, y in ((c, t), (t, c)):
                threading.Thread(target=self.pump, args=(x, y), daemon=True).start()

    def pump(self, x, y):
        try:
            while True:
                d = x.recv(65536)
                if not d:
                    break
                if self.mode == "ok":           # "silent": it just disappears
                    y.sendall(d)
        except OSError:
            pass
        for s in (x, y):
            try:
                s.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass

    def set(self, mode):
        self.mode = mode
        if mode == "closed":
            for pair in self.pairs:
                for s in pair:
                    try:
                        s.shutdown(socket.SHUT_RDWR)
                    except OSError:
                        pass
            self.pairs = []


proxies = {}


def network(mode, *isolated):
    """Cut the given nodes off from the others ("closed" or "silent"), or heal all."""
    for (a, b), p in proxies.items():
        p.set(mode if a in isolated or b in isolated else "ok")


def tool(i, *args):
    return subprocess.run(["../server", *args], cwd="n%d" % i, capture_output=True, text=True)


def start(i, new=False):
    if new:
        shutil.rmtree("n%d" % i, ignore_errors=True)
        os.mkdir("n%d" % i)
        check("init", tool(i, "init").returncode, 0)
        # The own address is where the node listens; the others go through the
        # proxy of the pair.  Only the node with the higher number connects.
        addresses = ["127.0.0.1:%d" % (NODE[j] if j >= i else proxies[i, j].port) for j in range(N)]
        check("cluster", tool(i, "cluster", str(i), *addresses).returncode, 0)
    nodes[i] = subprocess.Popen(["../server", str(SQL[i])], cwd="n%d" % i, start_new_session=True,
                                stdout=open("n%d/server.log" % i, "a"), stderr=subprocess.STDOUT)


def kill(i):
    if nodes[i]:
        os.killpg(nodes[i].pid, signal.SIGKILL)
        nodes[i].wait()
        nodes[i] = None


local, connecting = threading.local(), threading.Lock()


def session(i):
    """This thread's connection to a node, or None."""
    cache = local.__dict__.setdefault("sessions", {})
    if i not in cache:
        with connecting:                        # pg.where is one for all threads
            pg.where = ("127.0.0.1", SQL[i])
            try:
                cache[i] = pg.Session(tries=1)
            except (SystemExit, OSError):
                return None
        cache[i].s.settimeout(8)
    return cache[i]


def drop(i):
    s = local.__dict__.setdefault("sessions", {}).pop(i, None)
    if s:
        s.close()


def ask(i, sql):
    """The rows, the SQLSTATE, or None if the node does not answer."""
    for attempt in range(2):                    # the node may have been restarted
        s = session(i)
        try:
            if s:
                return s.q(sql)
        except OSError:
            pass
        drop(i)
    return None


def primary(wait=15, among=range(N)):
    """The node that takes writes, once a majority follows one."""
    end = time.time() + wait
    while time.time() < end:
        for i in among:
            if nodes[i] and ask(i, "SHOW transaction_read_only") == [["off"]]:
                return i
        time.sleep(0.05)
    if wait >= 10:                              # for whoever reads the failure
        for i in range(N):
            print("  node %d: %s" % (i, ask(i, "SHOW cluster")), flush=True)
    return None


def write(i, k, v):
    """True: confirmed.  False: refused, nothing happened.  None: nobody knows."""
    s = session(i)
    if s is None:
        return False
    try:
        r = s.q("INSERT INTO t VALUES (%d, %d)" % (k, v))
    except OSError:
        r = None
        drop(i)
    if r == []:
        acked[k] = v
        return True
    if r is None or r == "08007":
        unsure[k] = v
        return None
    return False


def rows(i):
    r = ask(i, "SELECT id, v FROM t")
    return {int(a): int(b) for a, b in r} if isinstance(r, list) else r


def same(what, wait=20):
    """Every node gets all confirmed writes, and all get the same rows."""
    end, got = time.time() + wait, None
    while time.time() < end:
        got = [rows(i) for i in range(N)]
        if all(isinstance(g, dict) for g in got) and got[0] == got[1] == got[2] and \
           all(got[0].get(k) == v for k, v in acked.items()):
            break
        time.sleep(0.1)
    lost = [k for k, v in acked.items() if not isinstance(got[0], dict) or got[0].get(k) != v]
    check(what + ": confirmed writes lost", lost[:5], [])
    check(what + ": nodes differ", [len(g) if isinstance(g, dict) else g for g in got],
          [len(got[0]) if isinstance(got[0], dict) else "rows"] * N)
    extra = [k for k in (got[0] if isinstance(got[0], dict) else {}) if k not in acked and k not in unsure]
    check(what + ": rows that nobody wrote", extra[:5], [])


key = [0]


def some_writes(i, n):
    """n confirmed writes.  Like any client, look for the primary again if a
    write is not confirmed: an election may come at any time."""
    done, end = 0, time.time() + 30
    while done < n and i is not None and time.time() < end:
        key[0] += 1
        if write(i, key[0], key[0] * 7) is True:
            done += 1
        else:
            i = primary(wait=10)
    return done


def replication():
    p = primary()
    check("a primary", p is not None, True)
    check("create", ask(p, "CREATE TABLE t (id int PRIMARY KEY, v int)"), [])
    check("writes", some_writes(p, 40), 40)
    same("replication")
    standby = (p + 1) % N
    check("standby is read-only", ask(standby, "INSERT INTO t VALUES (-1, 0)"), "25006")
    check("standby says so", ask(standby, "SHOW transaction_read_only"), [["on"]])
    check("standby does not have it", rows(standby).get(-1), None)


def primary_dies():
    p = primary()
    kill(p)
    q = primary(among=[i for i in range(N) if i != p])
    check("another primary", q is not None and q != p, True)
    check("writes go on", some_writes(q, 30), 30)
    start(p)
    same("primary dies")
    check("the old primary is a standby", ask(p, "SHOW transaction_read_only"), [["on"]])


def standby_dies():
    p = primary()
    s = (p + 1) % N
    kill(s)
    check("writes with two nodes", some_writes(p, 60), 60)
    time.sleep(2.5)                             # a timed checkpoint on the two
    check("more writes", some_writes(p, 60), 60)
    start(s)
    same("standby dies")


def no_majority():
    p = primary()
    others = [i for i in range(N) if i != p]
    for i in others:
        kill(i)
    time.sleep(1.5)                             # the primary notices and gives up
    key[0] += 1
    check("a write without a majority", write(p, key[0], 1) is True, False)
    check("old rows can still be read", isinstance(rows(p), dict), True)
    for i in others:
        start(i)
    check("a primary again", primary() is not None, True)
    same("no majority")


def partition(mode):
    p = primary()
    network(mode, p)
    key[0] += 1
    lonely = key[0]
    t = threading.Thread(target=write, args=(p, lonely, 1))
    t.start()                                   # hangs, then fails: no majority
    q = primary(among=[i for i in range(N) if i != p])
    check(mode + ": the majority has a primary", q is not None, True)
    check(mode + ": writes on the majority", some_writes(q, 30), 30)
    t.join()
    check(mode + ": the lonely write was not confirmed", lonely in acked, False)
    check(mode + ": lonely node takes no writes", ask(p, "SHOW transaction_read_only"), [["on"]])
    network("ok")
    same("partition " + mode)


def all_die():
    for i in range(N):
        kill(i)
    for i in range(N):
        r = tool(i, "check")
        check("check of node %d" % i, (r.returncode, r.stdout if r.returncode else ""), (0, ""))
        start(i)
    check("a primary after the restart", primary() is not None, True)
    same("all die")
    check("writes after the restart", some_writes(primary(), 10), 10)
    same("all die, then writes")


def chaos(seconds):
    """Writers keep going while nodes die and the network breaks, at random."""
    stop = threading.Event()

    def writer(n):
        while not stop.is_set():
            p = primary(wait=1)
            if p is None:
                continue
            for _ in range(20):
                with lock:
                    key[0] += 1
                    k = key[0]
                if write(p, k, k * 7) is not True:
                    break

    lock = threading.Lock()
    threads = [threading.Thread(target=writer, args=(n,)) for n in range(3)]
    for t in threads:
        t.start()
    rnd, end, before = random.Random(1), time.time() + seconds, len(acked)
    while time.time() < end:
        i, what = rnd.randrange(N), rnd.randrange(4)
        if what == 0:
            kill(i)
        elif what < 3:
            network("closed" if what == 1 else "silent", i)
        time.sleep(rnd.uniform(0.3, 2.5))
        if nodes[i] is None:
            start(i)
        network("ok")
        time.sleep(rnd.uniform(0.3, 2.0))
    stop.set()
    for t in threads:
        t.join()
    check("chaos: some writes went through", len(acked) - before > 50, True)
    same("chaos", 40)
    return len(acked) - before


def main():
    os.chdir(sys.argv[1])
    seconds = int(sys.argv[2]) if len(sys.argv) > 2 else 20
    for a in range(N):
        for b in range(a):
            proxies[a, b] = Proxy(a, b)
    for i in range(N):
        start(i, new=True)
    tests = [replication, primary_dies, standby_dies, no_majority, lambda: partition("closed"),
             lambda: partition("silent"), all_die, lambda: chaos(seconds)]
    names = ["replication", "primary_dies", "standby_dies", "no_majority", "partition_closed",
             "partition_silent", "all_die", "chaos"]
    only = os.environ.get("ONLY", "").split()
    try:
        for name, test in zip(names, tests):
            if only and name not in only and name != "replication":
                continue
            before, start_time = pg.failures, time.time()
            r = test()
            if pg.failures > before:
                break
            print("%-20s %-8s %.1f s%s" % (name, "FAILED" if pg.failures > before else "ok",
                                           time.time() - start_time,
                                           "  %d writes" % r if r else ""), flush=True)
    finally:
        for i in range(N):
            kill(i)
    print("FAILURES=%d" % pg.failures)
    sys.exit(pg.failures != 0)


if __name__ == "__main__":
    main()
