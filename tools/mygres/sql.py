"""SQL: parser, types, expressions, tables, extended protocol.  Run by test.py."""
import random, struct
from pg import Session, check

BIG = 2 ** 63 - 1


def expressions(a, b):
    for text, want in {
        "1 + 2 * 3": "7", "(1 + 2) * 3": "9", "7 / 2": "3", "-7 / 2": "-3", "-7 % 3": "-1", "- -5": "5",
        "2 - 3 - 4": "-5", "2147483647::bigint + 1": "2147483648", "'12' + 3": "15", "-(3)": "-3",
        "1 = 1 AND NOT 1 = 2": "t", "1 < 2 OR 1/0 = 1": "t", "NOT true OR true": "t", "true OR true AND false": "t",
        "NULL AND false": "f", "NULL AND true": None, "NULL OR true": "t", "NULL OR false": None,
        "NULL = NULL": None, "NULL IS NULL": "t", "1 IS NOT NULL": "t", "1 = 1 IS NULL": "f", "NOT NULL::bool": None,
        "3 IN (1, 2, 3)": "t", "4 NOT IN (1, 2)": "t", "4 IN (1, NULL)": None, "1 IN (1, NULL)": "t",
        "2 BETWEEN 1 AND 3 AND 5 NOT BETWEEN 1 AND 3": "t",
        "'abc' < 'abd'": "t", "'ab' < 'abc'": "t", "'a' = 'a '": "f", "'it''s'": "it's", "'a' || 'b' || 1": "ab1",
        "'hello' LIKE 'h%o'": "t", "'hello' LIKE 'h_l%'": "t", "'hello' LIKE 'hell'": "f", "'a%b' LIKE 'a\\%b'": "t",
        "'axb' LIKE 'a\\%b'": "f", "'王五' LIKE '_五'": "t", "'aXbXc' LIKE '%X%c'": "t", "'abc' NOT LIKE '%z%'": "t",
        "'' LIKE '%'": "t", "'' LIKE '_'": "f",
        "CAST('42' AS integer) + 1": "43", "' 42 '::int": "42", "'yes'::boolean": "t", "true::text": "true",
        "1::boolean": "t", "false::int": "0", "NULL::int": None, "-1::bigint": "-1",
        "length('王五x')": "3", "upper('abC1')": "ABC1", "lower('ABc')": "abc",
        "-9223372036854775808": "-9223372036854775808", "%d" % BIG: str(BIG), "1 /* a /* b */ c */ + 1 -- x": "2",
        "current_database()": "mygres", "\"upper\"('a')": "A",
    }.items():
        check(text, a.q("SELECT " + text), [[want]])
    for text, want in {
        "1 / 0": "22012", "1 % 0": "22012", "2147483647 + 1": "22003", "%d + 1" % BIG: "22003", str(BIG + 1): "22003",
        "-9223372036854775808 / -1": "22003", "3000000000::int": "22003", "'x'::int": "22P02", "'1x' + 1": "22P02",
        "'maybe'::boolean": "22P02", "''::int": "22P02", "1 + true": "42883", "'a'::text + 1": "42883",
        "1 AND true": "42804", "NOT 1": "42804", "1 = 'a'::text": "42883", "true::bigint": "42846",
        "nothing": "42703", "nothing(1)": "42883", "length(1)": "42804", "1 +": "42601", "(1": "42601", "1 2": "42601",
        "'open": "42601", "\"open": "42601", "/* open": "42601", "1.5": "0A000", "$1": "42P02", "1::nosuch": "42704",
        "(SELECT 1)": "0A000", "CASE WHEN true THEN 1 END": "0A000", "count(count(*))": "42803", "sum('a'::text)": "42883",
        "1a": "42601", "#": "42601", "": "42601", "(" * 100 + "1" + ")" * 100: "54001", "1" + "+1" * 100: "54001",
    }.items():
        check(text[:40], a.q("SELECT " + text), want)


def tables(a, b):
    check("create", a.tagged("""CREATE TABLE people (id integer PRIMARY KEY, name text NOT NULL,
          age int, ok boolean, big bigint NULL)"""), "CREATE TABLE")
    check("again", a.tagged("CREATE TABLE people (id int)"), "42P07")
    check("if not exists", a.tagged("CREATE TABLE IF NOT EXISTS people (id int)"), "CREATE TABLE")
    check("insert", a.tagged("INSERT INTO people VALUES (1,'ann',30,true,1),(2,'bob',NULL,false,2),"
                             "(3,'王五',25,'t',%d)" % BIG), "INSERT 0 3")
    check("insert by name", a.tagged("INSERT INTO people (name, id) VALUES ('dan', -4)"), "INSERT 0 1")
    rows = [["-4", "dan", None, None, None], ["1", "ann", "30", "t", "1"], ["2", "bob", None, "f", "2"],
            ["3", "王五", "25", "t", str(BIG)]]
    check("rows", b.q("SELECT * FROM people"), rows)
    check("columns", b.columns, [("id", 23), ("name", 25), ("age", 23), ("ok", 16), ("big", 20)])
    for sql, want in (
            ("SELECT name AS n, age + 1 FROM people WHERE people.id > 0 AND ok ORDER BY age", [["王五", "26"], ["ann", "31"]]),
            ("SELECT id FROM people ORDER BY age, id DESC", [["3"], ["1"], ["2"], ["-4"]]),
            ("SELECT id FROM people ORDER BY age DESC, 1", [["-4"], ["2"], ["1"], ["3"]]),
            ("SELECT id, -id AS m FROM people ORDER BY m LIMIT 2 OFFSET 1", [["2", "-2"], ["1", "-1"]]),
            ("SELECT id FROM people LIMIT 0", []), ("SELECT id FROM people OFFSET 3", [["3"]]),
            ("SELECT id FROM people LIMIT ALL OFFSET 9", []),
            ("SELECT count(*), count(age), sum(age), min(name), max(id), sum(id) * 2 FROM people",
             [["4", "2", "55", "ann", "3", "4"]]),
            ("SELECT count(*), sum(id), max(name) FROM people WHERE id > 99", [["0", None, None]]),
            ("SELECT id FROM people WHERE age IS NULL", [["-4"], ["2"]]),
            ("SELECT id FROM people WHERE NOT age = 30", [["3"]]),
            ("SELECT id FROM people WHERE id = 1 OR id = 3", [["1"], ["3"]]),
            ("SELECT id FROM people WHERE id = 1 OR name = 'dan'", [["-4"], ["1"]]),
            ("SELECT id FROM people WHERE id IN (3, 2, 77)", [["2"], ["3"]]),
            ("SELECT id FROM people WHERE 2 <= id AND id < 3", [["2"]]),
            ("SELECT id FROM people WHERE id = 5000000000", []),
            ("SELECT id FROM people WHERE id > 5 AND id < 2", []),
            ("SELECT id FROM people WHERE id = NULL", []), ("SELECT 1 FROM people WHERE false", []),
            ("SELECT relname FROM pg_class WHERE relname = 'people'", [["people"]])):
        check(sql, a.q(sql), want)
    for sql, want in (
            ("INSERT INTO people VALUES (1, 'x')", "23505"), ("INSERT INTO people VALUES (9, NULL)", "23502"),
            ("INSERT INTO people (name) VALUES ('x')", "23502"), ("INSERT INTO people (id, id) VALUES (1, 2)", "42701"),
            ("INSERT INTO people (id, name) VALUES (9)", "42601"), ("INSERT INTO people (nosuch) VALUES (9)", "42703"),
            ("INSERT INTO people VALUES (9, 'x', 'y')", "22P02"), ("INSERT INTO people VALUES (9, 'x', true)", "42804"),
            ("INSERT INTO people VALUES (9, 'x', 3000000000)", "22003"), ("INSERT INTO people VALUES (9, name)", "42703"),
            ("INSERT INTO people VALUES (9, '%s')" % ("x" * 100), "54000"),
            ("INSERT INTO people VALUES (9, 'a'), (9, 'b')", "23505"),
            ("UPDATE people SET name = NULL", "23502"), ("UPDATE people SET id = 1 WHERE id = 2", "23505"),
            ("UPDATE people SET age = age / 0 WHERE id = 1", "22012"), ("UPDATE people SET age = 1, age = 2", "42601"),
            ("UPDATE pg_class SET relname = 'x'", "42501"), ("DROP TABLE kv", "42501"), ("DROP TABLE nosuch", "42P01"),
            ("DELETE FROM nosuch", "42P01"), ("SELECT nosuch FROM people", "42703"), ("SELECT kv.id FROM people", "42P01"),
            ("SELECT name, count(*) FROM people", "42803"), ("SELECT id FROM people WHERE count(*) > 1", "42803"),
            ("SELECT id FROM people WHERE id", "42804"), ("SELECT id FROM people ORDER BY 2", "42P10"),
            ("SELECT id FROM people LIMIT -1", "2201W"), ("SELECT id FROM people LIMIT id", "42P10"),
            ("SELECT id FROM people GROUP BY id", "0A000"), ("SELECT DISTINCT id FROM people", "0A000"),
            ("SELECT 1 FROM people, kv", "0A000"), ("SELECT 1 FROM people JOIN kv ON true", "0A000"),
            ("SELECT * FORM people", "42601"), ("SELECT *", "42601"), ("FROB", "42601"), ("ALTER TABLE people", "0A000"),
            ("CREATE TABLE t (a int, a int)", "42701"), ("CREATE TABLE t (a float)", "42704"), ("CREATE TABLE t ()", "42601"),
            ("CREATE TABLE t (a text PRIMARY KEY)", "0A000"), ("CREATE TABLE t (a int UNIQUE)", "0A000"),
            ("CREATE TABLE t (a int, PRIMARY KEY (b))", "42703"), ("CREATE TABLE t (a int DEFAULT 1)", "0A000"),
            ("CREATE TABLE t (a int PRIMARY KEY, b int PRIMARY KEY)", "42P16"), ("CREATE INDEX i ON people (id)", "0A000"),
            ("CREATE TABLE %s (a int)" % ("x" * 40), "42622"), ("SHOW nosuch", "42704")):
        check(sql[:70], a.q(sql), want)
    check("unchanged", b.q("SELECT * FROM people"), rows)
    check("swap in one statement", (a.tagged("UPDATE people SET age = id, id = id + 10 WHERE id > 0"),
                                    b.q("SELECT id, age FROM people")),
          ("UPDATE 3", [["-4", None], ["11", "1"], ["12", "2"], ["13", "3"]]))
    a.q("BEGIN")
    check("DDL in a transaction", a.tagged("CREATE TABLE t (a int)"), "25001")
    a.q("ROLLBACK")
    # Several statements in one string are one transaction.
    check("all", (a.q("DELETE FROM people WHERE id = 11; DELETE FROM people WHERE id = 12"), a.tags),
          ([], ["DELETE 1", "DELETE 1"]))
    check("or nothing", a.q("DELETE FROM people; SELECT 1/0; SELECT 2"), "22012")
    check("nothing", b.q("SELECT count(*) FROM people"), [["2"]])
    check("empty", (a.q(" ; -- nothing"), a.tags), ([], []))
    check("read only", (a.q("BEGIN READ ONLY"), a.q("DELETE FROM people WHERE id = 13")), ([], "25006"))
    a.q("ROLLBACK")
    check("drop", a.tagged("DROP TABLE people"), "DROP TABLE")
    check("dropped", b.q("SELECT * FROM people"), "42P01")
    check("if exists", a.tagged("DROP TABLE IF EXISTS people"), "DROP TABLE")
    check("same name", (a.q("CREATE TABLE people (x text)"), a.q("SELECT * FROM people")), ([], []))
    a.q("INSERT INTO people VALUES ('a'), ('a'), ('b')")
    check("no key", (a.tagged("UPDATE people SET x = x || '!' WHERE x = 'a'"), a.q("SELECT x FROM people")),
          ("UPDATE 2", [["a!"], ["a!"], ["b"]]))
    a.q("DROP TABLE people")
    check("many rows", (a.q("CREATE TABLE many (id int PRIMARY KEY, x int, t text)"), a.tag), ([], "CREATE TABLE"))
    r, keys = random.Random(2), list(range(3000))
    r.shuffle(keys)
    for i in range(0, 3000, 60):
        a.q("INSERT INTO many VALUES " + ", ".join("(%d, %d, 'row %d')" % (k, k % 7, k) for k in keys[i:i + 60]))
    check("many", b.q("SELECT count(*), sum(id), min(t) FROM many"), [["3000", "4498500", "row 0"]])
    check("sorted", [int(x[0]) for x in b.q("SELECT id FROM many ORDER BY x DESC, id")],
          sorted(range(3000), key=lambda k: (-(k % 7), k)))
    check("too many rows", a.q("DELETE FROM many"), "54000")
    a.q("DROP TABLE many")
    check("space again", b.q("SELECT count(*) FROM pg_class"), [["0"]])


def index_model(a, b):
    """Random changes of a table with and without a key, against a model."""
    r, model = random.Random(3), {}
    a.q("CREATE TABLE m (id bigint PRIMARY KEY, v int)")
    for n in range(1500):
        k, v = r.choice((r.randrange(-300, 300), r.randrange(-300, 300) << 40)), r.randrange(100)
        op = r.randrange(5)
        if op < 3:
            check("insert", a.q("INSERT INTO m VALUES (%d, %d)" % (k, v)), "23505" if k in model else [])
            model.setdefault(k, v)
        elif op == 3:
            hi = k + r.randrange(20)
            gone = [x for x in model if k <= x <= hi]
            check("delete", a.tagged("DELETE FROM m WHERE id >= %d AND id <= %d" % (k, hi)), "DELETE %d" % len(gone))
            [model.pop(x) for x in gone]
        else:
            new = r.randrange(-300, 300)
            want = "UPDATE 0" if k not in model else "23505" if new in model and new != k else "UPDATE 1"
            check("move", a.tagged("UPDATE m SET id = %d WHERE id = %d" % (new, k)), want)
            if want == "UPDATE 1":
                model[new] = model.pop(k)
        if n % 50 == 0:
            check("scan", {int(k): int(v) for k, v in b.q("SELECT * FROM m")}, model)
            lo, hi = sorted((k, r.randrange(-300, 300)))
            check("range", [int(x[0]) for x in b.q("SELECT id FROM m WHERE id > %d AND %d >= id" % (lo, hi))],
                  sorted(x for x in model if lo < x <= hi))
    a.q("DROP TABLE m")


def prepared(a, b):
    a.q("CREATE TABLE p (id int PRIMARY KEY, name text, ok boolean, big bigint)")
    insert = "INSERT INTO p VALUES ($1, $2, $3, $4)"
    check("untyped", (a.extended(insert, 1, "x", "true", BIG, text=True), a.params), ("INSERT 0 1", [23, 25, 16, 20]))
    check("binary", a.extended(insert, 2, "y", False, 7, types=[23, 25, 16, 23]), "INSERT 0 1")
    check("null", a.extended(insert, 3, None, None, None, types=[23, 25, 16, 20]), "INSERT 0 1")
    check("binary results", a.extended("SELECT * FROM p WHERE id <= $1", 2, binary=True),
          [[struct.pack("!i", 1), b"x", b"\1", struct.pack("!q", BIG)], [struct.pack("!i", 2), b"y", b"\0", struct.pack("!q", 7)]])
    check("text results", a.extended("SELECT id FROM p WHERE name = $1", "y"), [["2"]])
    check("described", a.columns, [("id", 23)])
    check("no text for a number", a.extended("SELECT id FROM p WHERE id = $1", "y", text=True), "22P02")
    check("afterwards", a.state, "I")
    check("named", a.extended("SELECT $1::int + 1", 5, name="n"), [["6"]])
    check("name in use", a.extended("SELECT 1", name="n"), "42P05")
    check("two commands", a.extended("SELECT 1; SELECT 2"), "42601")
    check("show", a.extended("SHOW server_version"), [["16.0-mygres"]])
    check("in a block", (a.extended("BEGIN"), a.state, a.extended("DELETE FROM p"), a.extended("ROLLBACK"), a.state),
          ("BEGIN", "T", "DELETE 3", "ROLLBACK", "I"))
    for t, body in ((b"B", b"\0nosuch\0" + b"\0" * 6), (b"E", b"nosuch\0\0\0\0\0"), (b"B", b"\0"), (b"P", b"x")):
        a.send(t, body); a.send(b"S", b"")
        check("bad message %r" % body, a.reply() in ("26000", "34000", "08P01"), True)
    check("still there", a.q("SELECT count(*) FROM p"), [["3"]])
    a.q("DROP TABLE p")


def garbage(a, b):
    """Random token soup must never break the server."""
    r = random.Random(4)
    words = """SELECT FROM WHERE kv key value * ( ) , ; = < > <> + - / % || :: int text 1 0 'a' "b" NULL AND OR NOT IN
        BETWEEN LIKE IS ORDER BY LIMIT OFFSET COUNT ( SUM ) INSERT INTO VALUES UPDATE SET DELETE CREATE TABLE $1 '""".split()
    start = ("SELECT", "SELECT key FROM kv WHERE", "INSERT INTO kv VALUES (", "SELECT 1 +", "UPDATE nosuch SET", "SHOW", "")
    for _ in range(3000):
        a.q(r.choice(start) + " " + " ".join(r.choice(words) for _ in range(r.randrange(12))))
        if a.state != "I":
            a.q("ROLLBACK")
    check("alive", a.q("SELECT 1"), [["1"]])


TESTS = (expressions, tables, index_model, prepared, garbage)
