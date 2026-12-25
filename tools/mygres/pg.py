"""A small PostgreSQL protocol client for the tests: no driver is needed."""
import base64, hashlib, hmac, os, socket, struct, time

where = None
failures = 0
TIMEOUT = 60
OIDS = {bool: 16, int: 23, str: 25}


class Session:
    def __init__(self, user="test", password=None, tries=100):
        for i in range(tries):
            try:
                self.s = socket.create_connection(where, TIMEOUT)
                self.s.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
                self.buf, self.error, self.state, self.raw = b"", None, None, False
                body = struct.pack("!I", 196608) + b"user\0" + user.encode() + b"\0\0"
                self.s.sendall(struct.pack("!I", len(body) + 4) + body)
                if password is not None:
                    self.login(password)
                self.refused = self.reply()
                return
            except OSError:
                if i == tries - 1:
                    raise SystemExit("cannot connect to %s:%d" % where)
                time.sleep(0.1)

    def login(self, password):
        """SCRAM-SHA-256."""
        def message(want):
            t, b = self.message()
            code = struct.unpack("!I", b[:4])[0] if t == b"R" else None
            if code != want:
                raise ValueError("no SCRAM: %r %r" % (t, b))
            return b[4:].decode()
        first = "n=,r=" + base64.b64encode(os.urandom(18)).decode()
        assert "SCRAM-SHA-256" in message(10)
        self.send(b"p", b"SCRAM-SHA-256\0" + struct.pack("!I", len(first) + 3) + b"n,," + first.encode())
        server = message(11)
        r, s, i = (f[2:] for f in server.split(","))
        assert r.startswith(first[5:])
        salted = hashlib.pbkdf2_hmac("sha256", password.encode(), base64.b64decode(s), int(i))
        mac = lambda k, m: hmac.new(k, m, "sha256").digest()
        key, final = mac(salted, b"Client Key"), "c=biws,r=" + r
        signed = ",".join((first, server, final)).encode()
        proof = bytes(x ^ y for x, y in zip(key, mac(hashlib.sha256(key).digest(), signed)))
        self.send(b"p", (final + ",p=" + base64.b64encode(proof).decode()).encode())
        t, b = self.message()
        if t == b"E":                           # refused: reply() reports it
            self.buf = self.last + self.buf
            return
        v = b[4:].decode()
        assert v == "v=" + base64.b64encode(mac(mac(salted, b"Server Key"), signed)).decode()

    def send(self, t, body):
        self.s.sendall(t + struct.pack("!I", len(body) + 4) + body)

    def take(self, n):
        while len(self.buf) < n:
            d = self.s.recv(65536)
            if not d:
                raise OSError("server closed the connection")
            self.buf += d
        r, self.buf = self.buf[:n], self.buf[n:]
        return r

    def message(self):
        head = self.take(5)
        body = self.take(struct.unpack("!I", head[1:])[0] - 4)
        self.last = head + body
        return head[:1], body

    def reply(self):
        """Up to ReadyForQuery: rows as text (None for NULL), or the SQLSTATE."""
        rows, error = [], None
        self.tag, self.tags, self.columns, self.params = "", [], [], []
        while True:
            t, b = self.message()
            if t == b"D":
                p, row = 2, []
                for _ in range(struct.unpack("!H", b[:2])[0]):
                    n = struct.unpack("!i", b[p:p + 4])[0]
                    row.append(None if n < 0 else b[p + 4:p + 4 + n])
                    p += 4 + max(n, 0)
                rows.append(row)
            elif t == b"T":
                p = 2
                for _ in range(struct.unpack("!H", b[:2])[0]):
                    e = b.index(b"\0", p)
                    self.columns.append((b[p:e].decode(), struct.unpack("!I", b[e + 7:e + 11])[0]))
                    p = e + 19
            elif t == b"t":
                self.params = list(struct.unpack("!%dI" % ((len(b) - 2) // 4), b[2:]))
            elif t == b"C":
                self.tag = b[:-1].decode()
                self.tags.append(self.tag)
            elif t == b"E":
                fields = {f[:1]: f[1:].decode() for f in b.split(b"\0") if f}
                error, self.error = fields[b"C"], fields[b"M"]
                if fields[b"S"] == "FATAL":
                    return error
            elif t == b"Z":
                self.in_tx, self.state = b != b"I", b.decode()
                if not self.raw:
                    rows = [[v if v is None else v.decode() for v in r] for r in rows]
                return error or rows

    def start(self, sql):
        """Send a query without waiting for the answer."""
        self.send(b"Q", sql.encode() + b"\0")

    def q(self, sql):
        """The rows, or the SQLSTATE of the error."""
        self.start(sql)
        return self.reply()

    def waits(self, seconds=0.3):
        """True if no answer arrives in this time."""
        self.s.settimeout(seconds)
        try:
            self.buf += self.s.recv(65536)
            return False
        except TimeoutError:
            return True
        finally:
            self.s.settimeout(TIMEOUT)

    def tagged(self, sql):
        """The command tag, or the SQLSTATE of the error."""
        r = self.q(sql)
        return r if isinstance(r, str) else self.tag

    def extended(self, sql, *args, types=None, text=False, binary=False, name=""):
        """The same with parameters, in binary form unless text is set."""
        def value(a):
            if a is None:
                return struct.pack("!i", -1)
            if text or isinstance(a, str):
                a = str(a).encode()
            elif isinstance(a, bool):
                a = bytes([a])
            else:
                a = struct.pack("!i", a)
            return struct.pack("!I", len(a)) + a
        types = types if types is not None else [0 if text else OIDS[type(a)] for a in args]
        n, formats = name.encode() + b"\0", [0 if text or isinstance(a, str) or a is None else 1 for a in args]
        for t, body in (
                (b"P", n + sql.encode() + b"\0" + struct.pack("!H%dI" % len(types), len(types), *types)),
                (b"D", b"S" + n),
                (b"B", b"\0" + n + struct.pack("!H%dH" % len(args), len(args), *formats) +
                 struct.pack("!H", len(args)) + b"".join(map(value, args)) + struct.pack("!HH", 1, binary)),
                (b"E", b"\0" + struct.pack("!I", 0)), (b"S", b"")):
            self.send(t, body)
        self.raw = binary
        r = self.reply()
        self.raw = False
        return r or self.tag

    def close(self):
        self.s.close()


def check(what, got, want):
    global failures
    if got != want:
        failures += 1
        print("FAIL %s: got %r, expected %r" % (what, got, want), flush=True)
