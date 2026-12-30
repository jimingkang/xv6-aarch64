"""What each mygres isolation level may and may not see, and how writers wait for
each other.  Run by test.py."""
import random, threading, time
import pg
from pg import check

RU, RC, RR, SER = "read uncommitted", "read committed", "repeatable read", "serializable"


class Session(pg.Session):
    """With helpers for the table kv."""
    def begin(self, level):
        return self.q("BEGIN ISOLATION LEVEL " + level.upper())

    def get(self, key):
        r = self.q("SELECT key, value FROM kv WHERE key = %d" % key)
        return r if isinstance(r, str) else int(r[0][1]) if r else None

    def scan(self, lo=1, hi=9):
        r = self.q("SELECT key, value FROM kv WHERE key BETWEEN %d AND %d" % (lo, hi))
        return r if isinstance(r, str) else {int(k): int(v) for k, v in r}

    def put(self, key, value):
        r = self.q("UPDATE kv SET value = %d WHERE key = %d" % (value, key))
        return r if r or self.tag == "UPDATE 1" else self.insert(key, value)

    def insert(self, key, value):
        return self.q("INSERT INTO kv (key, value) VALUES (%d, %d)" % (key, value))

    def add(self, key, n):
        return self.q("UPDATE kv SET value = value + %d WHERE key = %d" % (n, key))

    def delete(self, key):
        return self.q("DELETE FROM kv WHERE key = %d" % key)


def reset(s):
    for k in range(1, 10):
        s.delete(k)
    s.put(1, 10)
    s.put(2, 20)


def dirty_reads(a, b):
    for level, one, gone, new, table in (
            (RU, 11, None, 33, {1: 11, 3: 33}), (RC, 10, 20, None, {1: 10, 2: 20}),
            (RR, 10, 20, None, {1: 10, 2: 20}), (SER, 10, 20, None, {1: 10, 2: 20})):
        reset(a)
        a.begin(RC)
        a.put(1, 11); a.delete(2); a.put(3, 33)
        b.begin(level)
        check(level + ": uncommitted update", b.get(1), one)
        check(level + ": uncommitted delete", b.get(2), gone)
        check(level + ": uncommitted insert", b.get(3), new)
        check(level + ": uncommitted, table", b.scan(), table)
        a.q("ROLLBACK")
        check(level + ": after rollback", b.scan(), {1: 10, 2: 20})
        check(level + ": commit", b.q("COMMIT"), [])
    c = Session()
    a.begin(RC)
    a.put(1, 50); a.put(2, 70)
    c.q("SET SESSION CHARACTERISTICS AS TRANSACTION ISOLATION LEVEL READ UNCOMMITTED")
    check("uncommitted change", c.scan(), {1: 50, 2: 70})
    a.close()                                   # a lost connection rolls back
    for _ in range(100):
        if c.scan() == {1: 10, 2: 20}:
            break
        time.sleep(0.05)
    check("lost connection", c.scan(), {1: 10, 2: 20})
    c.close()


def own_changes(a, b):
    for level in (RU, RC, RR, SER):
        reset(a)
        a.begin(level)
        a.put(1, 11); a.delete(2); a.put(3, 33); a.put(3, 34)
        check(level + ": own changes", [a.get(1), a.get(2), a.get(3)], [11, None, 34])
        check(level + ": own changes, table", a.scan(), {1: 11, 3: 34})
        check(level + ": commit", a.q("COMMIT"), [])
        check(level + ": committed", b.scan(), {1: 11, 3: 34})


def snapshots(a, b):
    for level, again, table in ((RU, 12, {1: 12, 3: 30}), (RC, 12, {1: 12, 3: 30}),
                                (RR, 10, {1: 10, 2: 20}), (SER, 10, {1: 10, 2: 20})):
        reset(a)
        b.begin(level)
        a.put(2, 20)
        check(level + ": first read", b.get(1), 10)
        a.put(1, 12); a.delete(2); a.put(3, 30)
        check(level + ": second read", b.get(1), again)
        check(level + ": phantoms", b.scan(), table)
        check(level + ": read-only commit", b.q("COMMIT"), [])
        check(level + ": next transaction", b.scan(), {1: 12, 3: 30})
    reset(a)
    b.begin(RR)
    a.put(1, 15)                                # before the first statement
    check("snapshot starts at the first statement", b.get(1), 15)
    b.q("ROLLBACK")


def lost_updates(a, b):
    for level, result, value in ((RU, [], 13), (RC, [], 13), (RR, "40001", 12), (SER, "40001", 12)):
        reset(a)
        b.begin(level)
        b.get(1)
        a.put(1, 12)
        b.put(4, 40)
        check(level + ": lost update", b.put(1, 13), result)
        check(level + ": end", b.tagged("COMMIT"), "ROLLBACK" if result else "COMMIT")
        check(level + ": value", a.get(1), value)
        check(level + ": all or nothing", a.get(4), None if result else 40)
        b.begin(level)                          # the retry succeeds
        b.put(1, b.get(1) + 1)
        check(level + ": retry", b.q("COMMIT"), [])
        check(level + ": retried value", a.get(1), value + 1)
    for level in (RR, SER):
        for change in (lambda: a.delete(1), lambda: (a.delete(1), a.put(1, 10))):
            reset(a)
            b.begin(level)
            b.get(2)
            change()
            check(level + ": row deleted or replaced", b.put(1, 13), "40001")
            b.q("ROLLBACK")


def write_skew(a, b):
    for read in (lambda s: (s.get(1), s.get(2)), lambda s: s.scan()):
        for level, result in ((RR, []), (SER, "40001")):
            reset(a)
            a.begin(level); b.begin(level)
            read(a); read(b)
            a.put(1, 0); b.put(2, 0)
            check(level + ": first of a write skew", a.q("COMMIT"), [])
            check(level + ": second of a write skew", b.q("COMMIT"), result)
    reset(a)                                    # more keys than are tracked
    b.begin(SER)
    for k in range(100, 140):
        b.get(k)
    a.put(139, 1)
    b.put(1, 1)
    check("serializable: 40 keys read", b.q("COMMIT"), "40001")
    a.delete(139)
    b.begin(SER)
    b.get(1)
    a.put(2, 21)
    b.put(3, 3)
    check("serializable: unrelated change", b.q("COMMIT"), [])


def syntax(a, b):
    show = lambda s, what="transaction_isolation": s.q("SHOW " + what)[0][0]
    check("default", show(b), RC)
    b.q("begin transaction isolation level repeatable read;")
    check("begin", show(b), RR)
    check("set transaction", b.q("SET TRANSACTION ISOLATION LEVEL SERIALIZABLE"), [])
    check("set", show(b, "TRANSACTION ISOLATION LEVEL"), SER)
    b.get(1)
    check("set after a query", b.q("SET TRANSACTION ISOLATION LEVEL READ COMMITTED"), "25001")
    b.q("ROLLBACK")
    check("set outside", b.q("SET TRANSACTION ISOLATION LEVEL READ COMMITTED"), "25P01")
    check("bad level", b.q("BEGIN ISOLATION LEVEL CHAOS"), "42601")
    check("bad level starts nothing", b.in_tx, False)
    b.q("SET default_transaction_isolation = 'repeatable read'")
    b.q("BEGIN")
    check("session default", show(b), RR)
    b.q("COMMIT")
    b.q("SET SESSION CHARACTERISTICS AS TRANSACTION ISOLATION LEVEL READ COMMITTED")
    check("session default again", show(b), RC)


def waiting(a, b):
    """The second writer of a row waits for the first."""
    for level in (RU, RC, RR, SER):
        for end in ("COMMIT", "ROLLBACK"):
            what = "%s, %s: " % (level, end)
            done = end == "COMMIT"
            conflict = done and level in (RR, SER)
            for change, sql, commit, rollback in (
                    ("UPDATE kv SET value = 11 WHERE key = 1", "UPDATE kv SET value = value + 5 WHERE key = 1",
                     "UPDATE 1", "UPDATE 1"),
                    ("UPDATE kv SET value = 11 WHERE key = 1", "UPDATE kv SET value = 0 WHERE value = 10",
                     "UPDATE 0", "UPDATE 1"),
                    ("DELETE FROM kv WHERE key = 1", "DELETE FROM kv WHERE key = 1", "DELETE 0", "DELETE 1"),
                    ("DELETE FROM kv WHERE key = 1", "SELECT * FROM kv WHERE key = 1 FOR UPDATE",
                     "SELECT 0", "SELECT 1"),
                    ("INSERT INTO kv VALUES (5, 5)", "INSERT INTO kv VALUES (5, 6)", "23505", "INSERT 0 1"),
                    ("SELECT * FROM kv WHERE key = 1 FOR UPDATE", "UPDATE kv SET value = 3 WHERE key = 1",
                     "UPDATE 1", "UPDATE 1")):
                reset(a)
                a.begin(RC); b.begin(level); b.get(9)
                a.q(change)
                b.start(sql)
                check(what + sql + " waits", b.waits(0.1), True)
                a.q(end)
                r = b.reply()
                want = commit if done else rollback
                if conflict and "FOR UPDATE" not in change:
                    want = "40001"
                check(what + sql, r if isinstance(r, str) else b.tag, want)
                b.q("COMMIT")
            check(what + "readers", (a.begin(RC), a.put(2, 1), b.get(2), a.q("ROLLBACK"))[2], 20)
    # Whoever closes the circle gets the error.
    c = Session()
    reset(a); a.put(3, 30)
    [s.begin(RC) for s in (a, b, c)]
    a.put(1, 1); b.put(2, 2); c.put(3, 3)
    a.start("UPDATE kv SET value = 1 WHERE key = 2")
    b.start("UPDATE kv SET value = 2 WHERE key = 3")
    check("no deadlock yet", (a.waits(), b.waits()), (True, True))
    check("deadlock", c.put(1, 3), "40P01")
    check("second goes on", b.reply(), [])
    check("first still waits", a.waits(0.1), True)
    b.q("COMMIT")
    check("first goes on", a.reply(), [])
    a.q("COMMIT"); c.q("ROLLBACK")
    check("result", b.scan(), {1: 1, 2: 1, 3: 2})
    # A session that disappears lets go of its locks.
    a.begin(RC); a.put(1, 5)
    b.start("UPDATE kv SET value = 6 WHERE key = 1")
    check("waits for a lost session", b.waits(0.1), True)
    a.close()
    check("lost session", (b.reply(), c.get(1)), ([], 6))
    c.close()


def failed_transactions(a, b):
    reset(a)
    b.q("SET default_transaction_isolation = 'read uncommitted'")
    for end, tag in (("COMMIT", "ROLLBACK"), ("END", "ROLLBACK"), ("ROLLBACK", "ROLLBACK"), ("ABORT", "ROLLBACK")):
        a.q("BEGIN")
        a.put(1, 11)
        check("dirty before the error", b.get(1), 11)
        check("the error", a.insert(2, 5), "23505")
        check("state", a.state, "E")
        check("changes and locks are gone at once", (b.get(1), b.put(1, 10)), (10, []))
        check("refused", a.tagged("UPDATE kv SET value = 3 WHERE key = 1"), "25P02")
        check("BEGIN refused", a.tagged("BEGIN"), "25P02")
        check("refused, extended", a.extended("UPDATE kv SET value = $1 WHERE key = $2", 3, 1), "25P02")
        check(end, a.tagged(end), tag)
        check("state after " + end, a.state, "I")
        check("nothing committed", b.scan(), {1: 10, 2: 20})
    a.q("BEGIN")
    a.put(1, 12)
    check("error through the extended protocol",
          a.extended("INSERT INTO kv (key, value) VALUES ($1, $2)", 2, 5), "23505")
    check("COMMIT after it", a.tagged("COMMIT"), "ROLLBACK")
    check("an error outside a transaction", a.insert(2, 5), "23505")
    check("does not stick", (a.state, a.put(1, 13), b.get(1)), ("I", [], 13))
    a.q("BEGIN")
    for k in range(100, 164):
        a.insert(k, k)
    check("65 rows", a.insert(164, 1), "54000")
    check("65 rows, COMMIT", a.tagged("COMMIT"), "ROLLBACK")
    check("65 rows, nothing", b.scan(100, 170), {})


def savepoints(a, b):
    reset(a)
    b.q("SET default_transaction_isolation = 'read uncommitted'")
    for sql, want in (("SAVEPOINT s", "25P01"), ("ROLLBACK TO s", "25P01"), ("RELEASE s", "25P01")):
        check(sql + " outside", a.tagged(sql), want)
    a.q("BEGIN")
    a.put(1, 11)
    check("savepoint", a.tagged("SAVEPOINT one"), "SAVEPOINT")
    a.put(1, 12); a.put(2, 21); a.insert(3, 30); a.delete(2)
    check("before", a.scan(), {1: 12, 3: 30})
    check("rollback to", a.tagged("ROLLBACK TO SAVEPOINT one"), "ROLLBACK")
    check("after", (a.scan(), a.state), ({1: 11, 2: 20}, "T"))
    # The locks taken since the savepoint are free again, the older ones are not.
    check("lock given back", (b.put(2, 22), b.insert(3, 31)), ([], []))
    b.start("UPDATE kv SET value = 0 WHERE key = 1")
    check("lock kept", b.waits(0.1), True)
    a.put(1, 13)
    check("again", (a.tagged("rollback work to one"), a.get(1)), ("ROLLBACK", 11))
    check("still waits", b.waits(0.1), True)
    check("commit", a.tagged("COMMIT"), "COMMIT")
    check("the other goes on", (b.reply(), b.scan()), ([], {1: 0, 2: 22, 3: 31}))

    # After an error, ROLLBACK TO makes the transaction usable again.
    reset(a)
    a.q("BEGIN"); a.put(1, 11); a.q("SAVEPOINT s"); a.put(2, 21)
    check("the error", (a.insert(2, 5), a.state), ("23505", "E"))
    check("older changes and locks stay", b.get(1), 11)
    b.start("UPDATE kv SET value = 0 WHERE key = 1")
    check("lock kept after the error", b.waits(0.1), True)
    c = Session()
    c.q("SET default_transaction_isolation = 'read uncommitted'")
    check("newer ones are gone", c.scan(), {1: 11, 2: 20})
    c.close()
    check("refused", a.tagged("SELECT 1"), "25P02")
    check("savepoint refused", a.tagged("SAVEPOINT t"), "25P02")
    check("release refused", a.tagged("RELEASE s"), "25P02")
    check("no such savepoint", (a.tagged("ROLLBACK TO nothing"), a.state), ("3B001", "E"))
    check("back", (a.tagged("ROLLBACK TO s"), a.state, a.scan()), ("ROLLBACK", "T", {1: 11, 2: 20}))
    a.put(2, 23)
    check("commit after it", a.tagged("COMMIT"), "COMMIT")
    check("result", (b.reply(), b.scan()), ([], {1: 0, 2: 23}))
    a.q("BEGIN"); a.q("SAVEPOINT s"); a.put(1, 5); a.insert(2, 5)
    check("COMMIT of a failed one", (a.tagged("COMMIT"), b.scan()), ("ROLLBACK", {1: 0, 2: 23}))

    # Several, the same name twice, RELEASE.
    reset(a)
    a.q("BEGIN")
    a.put(1, 1); a.q("SAVEPOINT s")
    a.put(1, 2); a.q("SAVEPOINT t")
    a.put(1, 3); a.q("SAVEPOINT s")
    a.put(1, 4)
    check("newest of the name", (a.q("ROLLBACK TO s"), a.get(1)), ([], 3))
    check("it stays", (a.put(1, 5), a.q("ROLLBACK TO s"), a.get(1)), ([], [], 3))
    check("release", (a.tagged("RELEASE SAVEPOINT s"), a.get(1)), ("RELEASE", 3))
    check("the older one", (a.q("ROLLBACK TO s"), a.get(1)), ([], 1))
    check("those after it are gone", a.q("ROLLBACK TO t"), "3B001")
    a.q("ROLLBACK")
    a.q("BEGIN"); a.q("SAVEPOINT s"); a.q("SAVEPOINT t"); a.put(1, 7)
    check("release keeps the changes", (a.tagged("RELEASE s"), a.get(1), a.tagged("ROLLBACK TO t")), ("RELEASE", 7, "3B001"))
    check("failed by that", (a.state, a.tagged("ROLLBACK")), ("E", "ROLLBACK"))
    a.q("BEGIN")
    check("as many as fit", [a.tagged("SAVEPOINT s%d" % i) for i in range(9)], ["SAVEPOINT"] * 8 + ["54000"])
    a.q("ROLLBACK")
    a.q("BEGIN"); a.q("SAVEPOINT s"); a.q("COMMIT"); a.q("BEGIN")
    check("gone with the transaction", a.tagged("ROLLBACK TO s"), "3B001")
    a.q("ROLLBACK")

    # A snapshot survives ROLLBACK TO, and so does what it must not overwrite.
    reset(a)
    a.begin(RR); a.get(1); a.q("SAVEPOINT s")
    b.put(1, 99)
    check("conflict", a.put(1, 5), "40001")
    check("old snapshot", (a.q("ROLLBACK TO s"), a.get(1), a.put(2, 25)), ([], 10, []))
    check("commit", (a.tagged("COMMIT"), b.scan()), ("COMMIT", {1: 99, 2: 25}))
    # Rows longer than the room they had: the copy has the offsets of its own data.
    a.q("CREATE TABLE sp (id int PRIMARY KEY, t text)")
    a.q("BEGIN")
    a.q("INSERT INTO sp VALUES (1, 'a'), (2, 'b')")
    a.q("SAVEPOINT s")
    for n in (2000, 3000, 3900):
        a.q("UPDATE sp SET t = '%s'" % ("x" * n))
    a.q("INSERT INTO sp VALUES (3, 'c')")
    check("long rows undone", (a.q("ROLLBACK TO s"), a.q("SELECT * FROM sp ORDER BY id")), ([], [["1", "a"], ["2", "b"]]))
    a.q("UPDATE sp SET t = t || 'z' WHERE id = 2")
    a.q("COMMIT")
    check("long rows", b.q("SELECT * FROM sp ORDER BY id"), [["1", "a"], ["2", "bz"]])
    a.q("DROP TABLE sp")
    b.q("SET default_transaction_isolation = 'read committed'")


def increments(a, b):
    """value = value + 1 from several sessions; none may be lost."""
    a.delete(6); a.insert(6, 0)

    gate = threading.Barrier(4)

    def run(i):
        s = Session()
        gate.wait()
        for n in range(200):
            if i % 2 and n % 2:
                s.q("BEGIN"); s.add(6, 1); check("commit", s.q("COMMIT"), [])
            else:
                check("increment", s.add(6, 1), [])
        s.close()
    t = [threading.Thread(target=run, args=(i,)) for i in range(4)]
    [x.start() for x in t]
    [x.join() for x in t]
    check("sum of increments", a.get(6), 800)


def index(a, b):
    """Keys come and go; every lookup must agree with a model."""
    r, model = random.Random(1), {}
    for k in range(200, 260):
        a.delete(k)
    for _ in range(400):
        k = r.randrange(200, 260)
        if r.random() < 0.5:
            check("insert %d" % k, a.insert(k, k), "23505" if k in model else [])
            model[k] = k
        else:
            check("delete %d" % k, a.delete(k) or a.tag, "DELETE %d" % (k in model))
            model.pop(k, None)
    check("index", {k: v for k in range(200, 260) for v in [b.get(k)] if v}, model)
    for k in model:
        a.delete(k)


def transfers(a, b):
    """Move money between two accounts, always computed from what was read."""
    for level in (RR, SER):
        a.put(6, 5000); a.put(7, 5000)
        retries, gate = [], threading.Barrier(4)

        def run(seed):
            r, s = random.Random(seed), Session()
            gate.wait()
            for _ in range(100):
                while True:
                    s.begin(level)
                    x, y, n = s.get(6), s.get(7), r.randrange(20)
                    e = s.put(6, x - n) or s.put(7, y + n)
                    e = (s.q("ROLLBACK"), e)[1] if e else s.q("COMMIT")
                    if e == []:
                        break
                    if e != "40001":
                        check(level + ": transfer", e, "40001")
                        return
                    retries.append(1)
            s.close()
        t = [threading.Thread(target=run, args=(i,)) for i in range(4)]
        [x.start() for x in t]
        [x.join() for x in t]
        check(level + ": sum after transfers", a.get(6) + a.get(7), 10000)
        print("%s: 400 transfers, %d retries" % (level, len(retries)))


TESTS = (dirty_reads, own_changes, snapshots, lost_updates, write_skew, waiting, syntax, savepoints,
         failed_transactions, increments, index, transfers)
