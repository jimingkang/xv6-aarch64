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


def pages_after_crash():
    size = os.path.getsize("server.log")
    sql.compaction(isolation.Session(), restart)
    check("traced", "rows pushed together" in open("server.log").read()[size:], True)
    restart()


def indexes_after_crash():
    sql.index_walk(isolation.Session(), restart)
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


def trace():
    a, b = pg.Session(), pg.Session()
    a.q("CREATE TABLE traced (id integer PRIMARY KEY, name text)")
    a.q("INSERT INTO traced VALUES (1, 'old')")
    size = os.path.getsize("server.log")
    check("on", a.q("SET trace = on"), [])
    a.q("UPDATE traced SET name = 'new' WHERE id = 1")
    a.q("BEGIN")
    a.q("DELETE FROM traced WHERE id = 1")
    b.start("DELETE FROM traced WHERE id = 1")
    check("b waits", b.waits(), True)
    a.q("ROLLBACK")
    b.reply()
    check("off", a.q("SET trace = off"), [])
    a.q("SELECT * FROM traced")
    check("bad value", a.q("SET trace = 5"), "22023")
    log = open("server.log").read()[size:]
    lines = [l.split("] ", 1) for l in log.splitlines() if l.startswith("[backend")]
    update = [l[1].split(None, 1) for l in lines]
    first = [t.startswith("UPDATE traced") for _, t in update].index(True)
    update = update[first:[f for f, _ in update].index("send_tag", first)]
    names = [f for i, (f, _) in enumerate(update) if i == 0 or f != update[i - 1][0]]
    check("functions", " ".join(names),
          "simple_query heap_scan_some heap_lock heap_change tx_commit build_record wal_queue "
          "apply_record change_page apply_record lock_release_all wait_durable "
          "flush_group append_wal flush_group tx_commit")
    text = " ".join(t for _, t in update)
    for part in ("PUT traced (1, new)", "undo[] keeps traced (1, old)", "is committed"):
        check(part, part in text, True)
    check("lock wait", "lock_wait" in log and "wake backend" in log, True)
    check("nothing after off", "SELECT * FROM traced" in log, False)


def reads():
    """How many rows a statement takes from the table: the plan decides."""
    a = pg.Session()
    a.q("CREATE TABLE big (id integer PRIMARY KEY, grp integer)")
    for i in range(0, 600, 60):
        a.q("INSERT INTO big VALUES " + ", ".join("(%d, %d)" % (k, k % 50) for k in range(i + 1, i + 61)))
    a.q("CREATE INDEX ON big (grp)")
    for sql, rows, want in (("SELECT * FROM big", 600, [600]), ("SELECT * FROM big LIMIT 1", 1, [64]),
                            ("SELECT * FROM big ORDER BY id LIMIT 3 OFFSET 70", 3, [64, 256]),
                            ("SELECT * FROM big WHERE grp = 7 LIMIT 2", 2, [12]),
                            ("SELECT * FROM big WHERE id > 100 AND grp > 48 LIMIT 3", 3, [64, 256]),
                            ("SELECT * FROM big ORDER BY grp LIMIT 1", 1, [600]),
                            ("SELECT * FROM big WHERE id IN (1, 600, 300)", 3, [1, 1, 1]),
                            ("SELECT * FROM big WHERE id IN (5, 6, 7, 500) OR id < 3", 6, [2, 3, 1]),
                            ("SELECT * FROM big WHERE grp IN (3, 30) AND id < 200", 8, [12, 12]),
                            ("SELECT count(*) FROM big WHERE id BETWEEN 10 AND 19 LIMIT 1", 1, [10]),
                            ("UPDATE big SET grp = grp WHERE id IN (2, 599)", 0, [1, 1]),
                            ("SELECT * FROM big x JOIN big y ON y.id = x.id + 100 WHERE x.id IN (7, 9, 580)", 2, [1, 1, 1, 1, 1, 0]),
                            ("SELECT x.id FROM big x JOIN big y ON y.grp = x.id WHERE x.id < 3 LIMIT 1", 1, [2, 12]),
                            ("SELECT grp, count(*) FROM big WHERE id <= 100 GROUP BY grp ORDER BY 2 LIMIT 1", 1, [100]),
                            ("SELECT * FROM big WHERE id = (SELECT max(id) FROM big WHERE id < 4)", 1, [3, 1]),
                            ("SELECT id, (SELECT y.grp FROM big y WHERE y.id = x.id + 1) FROM big x WHERE id IN (5, 6)", 2, [2, 1, 1]),
                            ("SELECT id FROM big x WHERE id < 4 AND EXISTS (SELECT 1 FROM big y WHERE y.grp = x.id)", 3, [3, 12, 12, 12])):
        size = os.path.getsize("server.log")
        a.q("SET trace = on")
        got = len(a.q(sql))
        a.q("SET trace = off")
        log = open("server.log").read()[size:]
        check(sql, (got, [int(l.split("big: ")[1].split()[0]) for l in log.splitlines() if "rows from pages[]" in l]), (rows, want))
    a.q("DROP TABLE big")
    a.close()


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
            run((whole_server, rows_after_crash, pages_after_crash, indexes_after_crash, one_process, backend, postmaster, timed_checkpoint, trace, reads, login), sessions=False)
    finally:
        if server:
            crash()
    print("FAILURES=%d" % pg.failures)
    return pg.failures != 0


sys.exit(main())
