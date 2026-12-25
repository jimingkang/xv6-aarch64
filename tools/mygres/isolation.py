#!/usr/bin/env python3
"""What each mygres isolation level may and may not see, tested over the
PostgreSQL protocol.  isolation.py HOST PORT | isolation.py --local DIR"""
import os, random, shutil, signal, socket, struct, subprocess, sys, threading, time

RU, RC, RR, SER = "read uncommitted", "read committed", "repeatable read", "serializable"
where = None
failures = 0


class Session:
    def __init__(self):
        for _ in range(100):
            try:
                self.s = socket.create_connection(where, 30)
                self.s.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
                body = struct.pack("!I", 196608) + b"user\0test\0\0"
                self.s.sendall(struct.pack("!I", len(body) + 4) + body)
                self.buf = b""
                self.reply()
                return
            except OSError:
                time.sleep(0.1)
        raise SystemExit("cannot connect to %s:%d" % where)

    def take(self, n):
        while len(self.buf) < n:
            d = self.s.recv(65536)
            if not d:
                raise OSError("server closed the connection")
            self.buf += d
        r, self.buf = self.buf[:n], self.buf[n:]
        return r

    def reply(self):
        rows, error = [], None
        while True:
            t = self.take(1)
            b = self.take(struct.unpack("!I", self.take(4))[0] - 4)
            if t == b"D":
                p, row = 2, []
                for _ in range(struct.unpack("!H", b[:2])[0]):
                    n = struct.unpack("!i", b[p:p + 4])[0]
                    row.append(b[p + 4:p + 4 + n].decode())
                    p += 4 + n
                rows.append(row)
            elif t == b"E":
                error = next(f[1:].decode() for f in b.split(b"\0") if f[:1] == b"C")
            elif t == b"Z":
                self.in_tx = b == b"T"
                return error or rows

    def q(self, sql):
        """The rows, or the SQLSTATE of the error."""
        self.s.sendall(b"Q" + struct.pack("!I", len(sql) + 5) + sql.encode() + b"\0")
        return self.reply()

    def begin(self, level):
        return self.q("BEGIN ISOLATION LEVEL " + level.upper())

    def get(self, key):
        r = self.q("SELECT key, value FROM kv WHERE key = %d" % key)
        return r if isinstance(r, str) else int(r[0][1]) if r else None

    def scan(self, lo=1, hi=9):
        r = self.q("SELECT key, value FROM kv")
        return r if isinstance(r, str) else {int(k): int(v) for k, v in r if lo <= int(k) <= hi}

    def put(self, key, value):
        return self.q("UPDATE kv SET value = %d WHERE key = %d" % (value, key))

    def delete(self, key):
        return self.q("DELETE FROM kv WHERE key = %d" % key)

    def close(self):
        self.s.close()


def check(what, got, want):
    global failures
    if got != want:
        failures += 1
        print("FAIL %s: got %r, expected %r" % (what, got, want))


def reset(s, **_):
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
    # Two uncommitted changes of one key: the newest is the visible one.
    c = Session()
    a.begin(RC); b.begin(RC)
    a.put(1, 50); b.put(1, 60); a.put(2, 70)
    c.q("SET SESSION CHARACTERISTICS AS TRANSACTION ISOLATION LEVEL READ UNCOMMITTED")
    check("newest uncommitted change", c.get(1), 60)
    a.put(1, 51)
    check("newest uncommitted change, again", c.scan(), {1: 51, 2: 70})
    a.close()                                   # a lost connection rolls back
    for _ in range(100):
        if c.scan() == {1: 60, 2: 20}:
            break
        time.sleep(0.05)
    check("lost connection", c.scan(), {1: 60, 2: 20})
    b.q("ROLLBACK")
    check("rolled back", c.scan(), {1: 10, 2: 20})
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
        b.put(1, 13); b.put(4, 40)
        check(level + ": lost update", b.q("COMMIT"), result)
        check(level + ": transaction is over", b.in_tx, False)
        check(level + ": value", a.get(1), value)
        check(level + ": all or nothing", a.get(4), 40 if result == [] else None)
        b.begin(level)                          # the retry succeeds
        b.put(1, b.get(1) + 1)
        check(level + ": retry", b.q("COMMIT"), [])
        check(level + ": retried value", a.get(1), value + 1)
    for level in (RR, SER):
        for change in (lambda: a.delete(1), lambda: (a.delete(1), a.put(1, 10))):
            reset(a)
            b.begin(level)
            b.put(1, 13)
            change()
            check(level + ": row deleted or replaced", b.q("COMMIT"), "40001")
        reset(a)
        b.begin(level)
        b.put(5, 1)
        a.put(5, 2)
        check(level + ": both insert", b.q("COMMIT"), "40001")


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


def transfers(a, b):
    """Move money between two accounts, always computed from what was read."""
    for level in (RR, SER):
        a.put(6, 5000); a.put(7, 5000)      # never negative: values are unsigned
        retries = []

        def run(seed):
            r, s = random.Random(seed), Session()
            for _ in range(25):
                while True:
                    s.begin(level)
                    x, y, n = s.get(6), s.get(7), r.randrange(20)
                    s.put(6, x - n); s.put(7, y + n)
                    e = s.q("COMMIT")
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
        print("%s: 100 transfers, %d retries" % (level, len(retries)))


def main():
    global where
    server = None
    local = sys.argv[1] == "--local"
    if local:
        os.chdir(sys.argv[2])
        shutil.rmtree("db", ignore_errors=True)
        where = ("127.0.0.1", 20000 + os.getpid() % 20000)
        subprocess.check_call(["./server", "init"])

    def start():
        return subprocess.Popen(["./server", str(where[1])], start_new_session=True)
    if local:
        server = start()
    else:
        where = (sys.argv[1], int(sys.argv[2]))
    try:
        for test in (dirty_reads, own_changes, snapshots, lost_updates, write_skew, syntax, transfers):
            a, b = Session(), Session()
            before = failures
            test(a, b)
            print("%-13s %s" % (test.__name__, "ok" if failures == before else "FAILED"))
            a.close(); b.close()
        if local:                               # uncommitted data dies in a crash
            a, b = Session(), Session()
            reset(a)
            a.begin(RU); a.put(1, 99)
            b.begin(RU)
            check("before the crash", b.get(1), 99)
            os.killpg(server.pid, signal.SIGKILL)
            server.wait()
            server = start()
            check("after the crash", Session().scan(), {1: 10, 2: 20})
            print("crash         done")
    finally:
        if server:
            os.killpg(server.pid, signal.SIGKILL)
    print("FAILURES=%d" % failures)
    return failures != 0


sys.exit(main())
