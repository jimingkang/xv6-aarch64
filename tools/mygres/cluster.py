#!/usr/bin/env python3
"""Three mygres servers on this machine as one cluster.
cluster.py DIR [SECONDS]   (DIR has the program made by run.sh)

Every node runs in its own directory DIR/n0, n1, n2.  The connections between
them go through a proxy here, which can close them or silently stop passing
data, as a broken network would.  The tests kill and restart nodes, cut the
network, and check each time that
  - a write that was confirmed to the client is on every node afterwards
  - all nodes end up with the same rows
Most of them talk to a node with SET gateway = off, to see what that node itself
does.  The others leave it on: then a standby passes to the primary what it
cannot do, and a client can use any node for everything.
SECONDS is how long the last test goes on at random; default 20."""
import os, random, shutil, signal, socket, struct, subprocess, sys, threading, time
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
        # proxy of the pair.  For the log only the node with the higher number
        # connects, for a client's statements a standby connects to the primary.
        addresses = ["127.0.0.1:%d" % (NODE[j] if j == i else proxies[i, j].port) for j in range(N)]
        check("cluster", tool(i, "cluster", str(i), *addresses).returncode, 0)
    nodes[i] = subprocess.Popen(["../server", str(SQL[i])], cwd="n%d" % i, start_new_session=True,
                                stdout=open("n%d/server.log" % i, "a"), stderr=subprocess.STDOUT)


def kill(i):
    if nodes[i]:
        os.killpg(nodes[i].pid, signal.SIGKILL)
        nodes[i].wait()
        nodes[i] = None


local, connecting = threading.local(), threading.Lock()


def session(i, gateway=False):
    """This thread's connection to a node, or None.  Without gateway the node
    does not pass anything on to the primary."""
    cache = local.__dict__.setdefault("sessions", {})
    if (i, gateway) not in cache:
        with connecting:                        # pg.where is one for all threads
            pg.where = ("127.0.0.1", SQL[i])
            try:
                s = pg.Session(tries=1)
            except (SystemExit, OSError):
                return None
        s.s.settimeout(8)
        try:
            if not gateway and s.q("SET gateway = off") != []:
                return None
        except OSError:
            return None
        cache[i, gateway] = s
    return cache[i, gateway]


def drop(i, gateway=False):
    s = local.__dict__.setdefault("sessions", {}).pop((i, gateway), None)
    if s:
        s.close()


def ask(i, sql, gateway=False):
    """The rows, the SQLSTATE, or None if the node does not answer."""
    for attempt in range(2):                    # the node may have been restarted
        s = session(i, gateway)
        try:
            if s:
                return s.q(sql)
        except OSError:
            pass
        drop(i, gateway)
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


def write(i, k, v, gateway=False):
    """True: confirmed.  False: refused, nothing happened.  None: nobody knows."""
    s = session(i, gateway)
    if s is None:
        return False
    try:
        r = s.q("INSERT INTO t VALUES (%d, %d)" % (k, v))
    except OSError:
        r = None
        drop(i, gateway)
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


def gateway():
    """A client that knows one node only, and that node is a standby."""
    p = primary()
    g = (p + 1) % N
    s = session(g, True)
    check("gateway: the session takes changes", s.q("SHOW transaction_read_only"), [["off"]])
    check("gateway: SHOW runs on the node", "node %d of 3: standby" % g in s.q("SHOW cluster")[0][0], True)
    # What the primary did for this session is there for its next query here.
    missing = []
    for n in range(60):
        key[0] += 1
        k = key[0]
        if write(g, k, k * 7, True) is not True or s.q("SELECT v FROM t WHERE id = %d" % k) != [[str(k * 7)]]:
            missing.append(k)
    check("gateway: a query sees the write before it", missing, [])
    check("gateway: an error of the primary", s.q("INSERT INTO t VALUES (%d, 0)" % key[0]), "23505")
    check("gateway: state after the error", s.state, "I")
    # A transaction is the primary's from BEGIN to COMMIT, queries included.
    key[0] += 2
    k = key[0]
    check("gateway: BEGIN", (s.q("BEGIN"), s.state), ([], "T"))
    check("gateway: INSERT in it", s.q("INSERT INTO t VALUES (%d, 1)" % k), [])
    check("gateway: its own row", s.q("SELECT v FROM t WHERE id = %d" % k), [["1"]])
    check("gateway: nobody else", rows(g).get(k), None)
    check("gateway: a mistake", (s.q("SELECT nothing FROM t"), s.state), ("42703", "E"))
    check("gateway: ROLLBACK", (s.q("ROLLBACK"), s.state), ([], "I"))
    check("gateway: gone", s.q("SELECT v FROM t WHERE id = %d" % k), [])
    check("gateway: SET for later", s.q("SET default_transaction_isolation = 'repeatable read'"), [])
    check("gateway: several in one string",
          s.q("BEGIN; INSERT INTO t VALUES (%d, 2); INSERT INTO t VALUES (%d, 3); COMMIT" % (k, k - 1)), [])
    acked[k], acked[k - 1] = 2, 3
    check("gateway: BEGIN again", s.q("BEGIN"), [])
    check("gateway: the primary knows the SET", s.q("SHOW transaction_isolation"), [["repeatable read"]])
    check("gateway: SET in it", s.q("SET default_transaction_isolation = 'read committed'"), [])
    check("gateway: COMMIT", (s.q("COMMIT"), s.state), ([], "I"))
    check("gateway: and the node knows that one", s.q("SHOW default_transaction_isolation"), [["read committed"]])
    check("gateway: read only stays here", (s.q("BEGIN READ ONLY"), "standby" in s.q("SHOW cluster")[0][0]),
          ([], True))
    check("gateway: and takes no change", s.q("INSERT INTO t VALUES (-2, 0)"), "25006")
    check("gateway: end of it", (s.q("ROLLBACK"), s.state), ([], "I"))
    # Tables too, and the extended protocol.
    check("gateway: CREATE TABLE", s.q("CREATE TABLE g (id int PRIMARY KEY, name text)"), [])
    check("gateway: Parse to Sync", s.extended("INSERT INTO g VALUES ($1, $2)", 1, "one"), "INSERT 0 1")
    check("gateway: query with a parameter", s.extended("SELECT name FROM g WHERE id = $1", 1), [["one"]])
    check("gateway: an error there", s.extended("INSERT INTO g VALUES ($1, $2)", 1, "again"), "23505")
    n = b"w\0"
    s.send(b"P", n + b"INSERT INTO g VALUES ($1, $2)\0" + struct.pack("!HII", 2, 23, 25))
    s.send(b"D", b"S" + n)
    s.send(b"H", b"")                           # no Sync yet: Flush
    t, b = s.message()
    t2, b2 = s.message()
    t3, b3 = s.message()
    check("gateway: Parse, Describe, Flush", (t, t2, b2, t3), (b"1", b"t", struct.pack("!HII", 2, 23, 25), b"n"))
    s.send(b"S", b"")
    check("gateway: Sync", s.reply(), [])
    for i in range(2, 5):                       # the statement is the primary's
        value = str(i).encode()
        s.send(b"B", b"\0" + n + struct.pack("!HHH", 1, 0, 2) + struct.pack("!I", len(value)) + value +
               struct.pack("!I", 3) + b"row" + struct.pack("!H", 0))
        s.send(b"E", b"\0" + struct.pack("!I", 0))
        s.send(b"S", b"")
        check("gateway: Bind of it", (s.reply(), s.tag), ([], "INSERT 0 1"))
    check("gateway: all of them", s.q("SELECT count(*) FROM g"), [["4"]])
    check("gateway: the other standby too", wait_for((g + 1) % N, "SELECT count(*) FROM g", [["4"]]), [["4"]])
    check("gateway: off", (s.q("SET gateway = off"), s.q("INSERT INTO t VALUES (-3, 0)")), ([], "25006"))
    check("gateway: on again", (s.q("SET gateway = on"), s.q("SHOW gateway")), ([], [["on"]]))
    # Without the old primary the node finds the new one, or is that itself.
    network("silent", p)
    check("gateway: query without the primary", s.q("SELECT name FROM g WHERE id = 1"), [["one"]])
    q = primary(among=[i for i in range(N) if i != p])
    check("gateway: another primary", q is not None, True)
    key[0] += 1
    check("gateway: finds the new primary", write(g, key[0], 5, True), True)
    check("gateway: the statement is there too", s.extended("SELECT name FROM g WHERE id = $1", 2), [["row"]])
    s.send(b"B", b"\0" + n + struct.pack("!HHH", 1, 0, 2) + struct.pack("!I", 1) + b"9" +
           struct.pack("!I", 3) + b"row" + struct.pack("!H", 0))
    s.send(b"E", b"\0" + struct.pack("!I", 0))
    s.send(b"S", b"")
    check("gateway: and the prepared one", (s.reply(), s.tag), ([], "INSERT 0 1"))
    network("ok")
    drop(g, True)
    same("gateway")


def wait_for(i, sql, want, wait=5):
    end = time.time() + wait
    while time.time() < end and ask(i, sql) != want:
        time.sleep(0.05)
    return ask(i, sql)


def gateway_primary_dies():
    """Clients that stay with their node while the primary dies under them."""
    p = primary()
    stop, counts = threading.Event(), [0] * N

    def client(i):
        while not stop.is_set():
            with lock:
                key[0] += 1
                k = key[0]
            if write(i, k, k * 7, True) is True:
                counts[i] += 1
            else:
                time.sleep(0.02)

    lock = threading.Lock()
    others = [i for i in range(N) if i != p]
    threads = [threading.Thread(target=client, args=(i,)) for i in others]
    for t in threads:
        t.start()
    time.sleep(1)
    before = list(counts)
    check("gateway: writes through both standbys", all(before[i] > 5 for i in others), True)
    kill(p)
    time.sleep(3)
    after = list(counts)
    start(p)
    time.sleep(1)
    stop.set()
    for t in threads:
        t.join()
    check("gateway: they go on with the new primary", all(after[i] - before[i] > 5 for i in others), True)
    same("gateway, primary dies")
    return "%d writes" % sum(counts)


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

    def client(n):                              # knows its node only
        while not stop.is_set():
            with lock:
                key[0] += 1
                k = key[0]
            if write(n, k, k * 7, True) is True:
                through[0] += 1
            else:
                time.sleep(0.05)

    lock, through = threading.Lock(), [0]
    threads = [threading.Thread(target=writer, args=(n,)) for n in range(3)] + \
              [threading.Thread(target=client, args=(n,)) for n in range(N)]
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
    check("chaos: some of them through a gateway", through[0] > 20, True)
    same("chaos", 40)
    return "%d writes, %d of them through a gateway" % (len(acked) - before, through[0])


def main():
    os.chdir(sys.argv[1])
    seconds = int(sys.argv[2]) if len(sys.argv) > 2 else 20
    for a in range(N):
        for b in range(N):
            if a != b:
                proxies[a, b] = Proxy(a, b)
    for i in range(N):
        start(i, new=True)
    tests = [replication, gateway, gateway_primary_dies, primary_dies, standby_dies, no_majority,
             lambda: partition("closed"), lambda: partition("silent"), all_die, lambda: chaos(seconds)]
    names = ["replication", "gateway", "gateway_primary_dies", "primary_dies", "standby_dies",
             "no_majority", "partition_closed", "partition_silent", "all_die", "chaos"]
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
                                           "  " + r if r else ""), flush=True)
    finally:
        for i in range(N):
            kill(i)
    print("FAILURES=%d" % pg.failures)
    sys.exit(pg.failures != 0)


if __name__ == "__main__":
    main()
