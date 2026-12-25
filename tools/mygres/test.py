#!/usr/bin/env python3
"""Test mygres over the PostgreSQL protocol.
test.py HOST PORT | test.py --local DIR   (DIR has the program made by run.sh)"""
import glob, os, shutil, signal, subprocess, sys, time
import isolation, pg, sql
from pg import check

server = None


def tool(*args, **kw):
    return subprocess.run(["./server", *args], capture_output=True, text=True, **kw)


def start(new=False):
    global server
    if new:
        shutil.rmtree("db", ignore_errors=True)
        check("init", tool("init").returncode, 0)
    server = subprocess.Popen(["./server", str(pg.where[1])], start_new_session=True,
                              stdout=open("server.log", "a"), stderr=subprocess.STDOUT)


def crash():
    """Kill every process of the server at once."""
    os.killpg(server.pid, signal.SIGKILL)
    server.wait()


def children():
    out = subprocess.run(["pgrep", "-P", str(server.pid)], capture_output=True, text=True).stdout
    return [int(p) for p in out.split()]


def whole_server():
    a, b = isolation.Session(), isolation.Session()
    isolation.reset(a)
    a.q("CREATE TABLE t (id int PRIMARY KEY, name text)")
    a.q("INSERT INTO t VALUES (1, 'one'), (2, 'two')")
    a.begin(isolation.RU); a.put(1, 99)
    b.begin(isolation.RU)
    check("before the crash", b.get(1), 99)
    crash()
    start()
    a = isolation.Session()
    check("after the crash", (a.scan(), a.q("SELECT * FROM t")), ({1: 10, 2: 20}, [["1", "one"], ["2", "two"]]))
    check("table after the crash", a.tagged("DROP TABLE t"), "DROP TABLE")
    crash()
    start()
    a = isolation.Session()
    check("dropped after the crash", (a.scan(), a.q("SELECT * FROM t")), ({1: 10, 2: 20}, "42P01"))


def restart():
    crash()
    r = tool("check")
    check("mygres check", (r.returncode, r.stdout if r.returncode else ""), (0, ""))
    start()
    return isolation.Session()


def rows_after_crash():
    sql.after_crash(isolation.Session(), None, restart)
    restart()


def one_process():
    """The postmaster restarts everything if any of its processes dies."""
    n = len(children())
    for i in range(0, n, 3):
        a = isolation.Session()
        a.put(5, i)
        a.q("BEGIN"); a.put(1, 99)
        os.kill(children()[i], signal.SIGKILL)
        try:
            a.q("SELECT 1")
            time.sleep(0.5)
            check("old connections end", a.q("SELECT 1"), "an error")
        except OSError:
            pass
        b = isolation.Session()
        check("process %d of %d" % (i, n), (b.get(5), b.get(1), b.put(5, -1)), (i, 10, []))
    check("processes", len(children()), n)
    check("postmaster", server.poll(), None)


def backend():
    """A SQL backend that crashes may have been changing shared memory."""
    a = isolation.Session()
    a.put(5, 5)
    pid = int(a.q("SELECT pg_backend_pid()")[0][0])
    old = children()
    os.kill(pid, signal.SIGKILL)
    for _ in range(50):
        if children() and not set(children()) & set(old):
            break
        time.sleep(0.1)
    check("restarted", bool(set(children()) & set(old)), False)
    check("backend killed", isolation.Session().get(5), 5)


def postmaster():
    """Without a postmaster nobody may go on writing or keep the port."""
    a = isolation.Session()
    a.put(5, 7)
    old = children()
    os.kill(server.pid, signal.SIGKILL)
    server.wait()
    alive = lambda: [p for p in old if subprocess.run(["ps", "-o", "stat=", "-p", str(p)],
                                                      capture_output=True, text=True).stdout.strip()[:1] not in ("", "Z")]
    for _ in range(50):
        if not alive():
            break
        time.sleep(0.1)
    check("processes left", alive(), [])
    start()
    check("after the postmaster", isolation.Session().get(5), 7)


def timed_checkpoint():
    size = lambda: sum(os.path.getsize(f) for f in glob.glob("db/data/main.wal*"))
    a = isolation.Session()
    a.put(5, 6)
    for _ in range(60):
        time.sleep(0.1)
        if size() == 0:
            break
    check("log empty after a while", size(), 0)
    check("value", a.get(5), 6)


def login():
    check("passwd", tool("passwd", "ann", input="secret\n").returncode, 0)
    text = open("db/data/pg_auth").read()
    check("file", (text.startswith("ann SCRAM-SHA-256$4096:"), "secret" in text), (True, False))
    check("right password", pg.Session("ann", "secret").q("SELECT 1"), [["1"]])
    for user, password in (("ann", "wrong"), ("bob", "secret"), ("ann", "")):
        check("login %s %s" % (user, password), pg.Session(user, password).refused, "28P01")
    check("new password", tool("passwd", "ann", input="other\n").returncode, 0)
    check("old one", pg.Session("ann", "secret").refused, "28P01")
    check("new one", pg.Session("ann", "other").q("SELECT 1"), [["1"]])
    check("second user", tool("passwd", "bob", input="b\n").returncode, 0)
    check("both", [pg.Session(*x).q("SELECT 1") for x in (("ann", "other"), ("bob", "b"))], [[["1"]]] * 2)
    os.chmod("db/data/pg_auth", 0)
    check("unreadable file", pg.Session("bob").refused, "28P01")
    os.chmod("db/data/pg_auth", 0o600)
    check("no such user", tool("passwd", "x y", input="b\n").returncode, 1)
    check("dropuser", [tool("dropuser", u).returncode for u in ("ann", "bob", "bob")], [0, 0, 1])
    check("no users, no login", pg.Session().q("SELECT 1"), [["1"]])


def run(tests, sessions=True):
    for test in tests:
        before, t = pg.failures, time.time()
        if sessions:
            a, b = isolation.Session(), isolation.Session()
            test(a, b)
            a.close(); b.close()
        else:
            test()
        print("%-20s %-6s %5.1f s" % (test.__name__, "ok" if pg.failures == before else "FAILED",
                                      time.time() - t), flush=True)


def main():
    local = sys.argv[1] == "--local"
    if local:
        os.chdir(sys.argv[2])
        if os.path.exists("server.log"):
            os.remove("server.log")
        pg.where = ("127.0.0.1", 20000 + os.getpid() % 20000)
        start(new=True)
    else:
        pg.where = (sys.argv[1], int(sys.argv[2]))
    try:
        run(isolation.TESTS + sql.TESTS)
        if local:
            run((whole_server, rows_after_crash, one_process, backend, postmaster, timed_checkpoint, login), sessions=False)
    finally:
        if server:
            crash()
    print("FAILURES=%d" % pg.failures)
    return pg.failures != 0


sys.exit(main())
