"""SQL: parser, types, expressions, tables, extended protocol.  Run by test.py."""
import random, re, struct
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
        "1 / 0": "22012", "1 % 0": "22012", "2147483647 + 1": "22003", "%d + 1" % BIG: "22003", "%d::bigint" % (BIG + 1): "22003",
        "-9223372036854775808 / -1": "22003", "3000000000::int": "22003", "'x'::int": "22P02", "'1x' + 1": "22P02",
        "'maybe'::boolean": "22P02", "''::int": "22P02", "1 + true": "42883", "'a'::text + 1": "42883",
        "1 AND true": "42804", "NOT 1": "42804", "1 = 'a'::text": "42883", "true::bigint": "42846",
        "nothing": "42703", "nothing(1)": "42883", "length(1)": "42804", "1 +": "42601", "(1": "42601", "1 2": "42601",
        "'open": "42601", "\"open": "42601", "/* open": "42601", "1.5.2": "42601", "$1": "42P02", "1::nosuch": "42704",
        "CASE WHEN true THEN 1 END": "0A000", "count(count(*))": "42803", "sum('a'::text)": "42883",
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
            ("INSERT INTO people VALUES (9, '%s')" % ("x" * 5000), "54000"),
            ("INSERT INTO people VALUES (9, 'a'), (9, 'b')", "23505"),
            ("UPDATE people SET name = NULL", "23502"), ("UPDATE people SET id = 1 WHERE id = 2", "23505"),
            ("UPDATE people SET age = age / 0 WHERE id = 1", "22012"), ("UPDATE people SET age = 1, age = 2", "42601"),
            ("UPDATE pg_class SET relname = 'x'", "42501"), ("DROP TABLE kv", "42501"), ("DROP TABLE nosuch", "42P01"),
            ("DELETE FROM nosuch", "42P01"), ("SELECT nosuch FROM people", "42703"), ("SELECT kv.id FROM people", "42P01"),
            ("SELECT name, count(*) FROM people", "42803"), ("SELECT id FROM people WHERE count(*) > 1", "42803"),
            ("SELECT id FROM people WHERE id", "42804"), ("SELECT id FROM people ORDER BY 2", "42P10"),
            ("SELECT id FROM people LIMIT -1", "2201W"), ("SELECT id FROM people LIMIT id", "42P10"),

            ("SELECT * FORM people", "42601"), ("SELECT *", "42601"), ("FROB", "42601"), ("ALTER TABLE people", "0A000"),
            ("CREATE TABLE t (a int, a int)", "42701"), ("CREATE TABLE t (a money)", "42704"), ("CREATE TABLE t ()", "42601"),
            ("CREATE TABLE t (a int, UNIQUE (a, a))", "0A000"), ("CREATE TABLE t (a int, UNIQUE (b))", "42703"),
            ("CREATE TABLE t (a int, PRIMARY KEY (b))", "42703"), ("CREATE TABLE t (a int DEFAULT 1)", "0A000"),
            ("CREATE TABLE t (a int PRIMARY KEY, b int PRIMARY KEY)", "42P16"), ("CREATE INDEX i ON people (nosuch)", "42703"),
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


def types(a, b):
    """What PostgreSQL 16 answers."""
    for text, want in {
        # numeric
        "1.50": "1.50", "0.1 + 0.2": "0.3", "1.10 * 2.005": "2.20550", "1 / 3.0": "0.33333333333333333333",
        "10.0 / 4": "2.5000000000000000", "-7.5 % 2": "-1.5", "2.5::int": "3", "-2.5::int": "-3", "(-2.5)::int": "-3",
        "1e3": "1000", "1.5e-3": "0.0015", ".5": "0.5", "5.": "5", "%d" % (BIG + 1): str(BIG + 1),
        "%d + 1.0" % BIG: "9223372036854775808.0", "123.456::numeric(5,1)": "123.5", "99.95::numeric(4,1)": "100.0",
        "round(2.5)": "3", "round(-2.567, 2)": "-2.57", "round(1234.5, -2)": "1200", "'NaN'::float8": "NaN",
        "1.0 = 1.00": "t", "1.0::text": "1.0", "abs_is_not_here": None, "0.000": "0.000", "-0.0": "0.0",
        "123456789012345678901234567890 * 98765432109876543210":
            "12193263113702179522496570642237463801111263526900",
        # float
        "0.1::float8 + 0.2::float8": "0.30000000000000004", "0.1::real": "0.1", "0.1::real::float8": "0.10000000149011612",
        "1e20::float8": "1e+20", "1e15::float8": "1e+15", "123456789012345::float8": "123456789012345", "1e-5::float8": "1e-05",
        "0.0001::float8": "0.0001", "2.5::float8::int": "2", "3.5::float8::int": "4", "1::float8 / 3": "0.3333333333333333",
        "'-Infinity'::float8": "-Infinity", "'inf'::real": "Infinity", "16777217::real": "1.6777216e+07",
        "'1.7976931348623157e308'::float8": "1.7976931348623157e+308", "'5e-324'::float8": "5e-324", "0.1::float8::numeric": "0.1",
        "'NaN'::float8 = 'NaN'::float8": "t", "'NaN'::float8 > 'inf'::float8": "t", "-0.0::float8": "-0", "1.5::real = 1.5": "t",
        "0.1::real = 0.1::float8": "f",
        # smallint
        "32767::smallint": "32767", "7::int2 / 2::int2": "3", "pg_typeof(1::int2 + 1::int2)": "smallint",
        "pg_typeof(1::int2 + 1)": "integer", "pg_typeof(1 + 1.0)": "numeric", "pg_typeof(1.0 + 1::float8)": "double precision",
        # characters
        "'abc'::varchar(2)": "ab", "'ab'::char(4)": "ab  ", "'ab'::char(4) = 'ab'": "t", "length('ab'::char(4))": "2",
        "'ab'::char(4) || 'c'": "abc", "'王五六'::varchar(2)": "王五", "'a'::char(3)::text || '|'": "a|", "123::varchar(2)": "12",
        # bytea, uuid
        "'\\x00ff41'::bytea": "\\x00ff41", "'a\\001b'::bytea": "\\x610162", "'\\xAB'::bytea || '\\x01'": "\\xab01",
        "octet_length('\\x0102')": "2", "'A0EEBC99-9C0B-4EF8-BB6D-6BB9BD380A11'::uuid": "a0eebc99-9c0b-4ef8-bb6d-6bb9bd380a11",
        "'{a0eebc99-9c0b-4ef8-bb6d-6bb9bd380a11}'::uuid": "22P02x",
        # dates
        "'2024-02-29'::date + 1": "2024-03-01", "date '2024-03-01' - date '2024-02-01'": "29", "'2026-12-24'::date - 7": "2026-12-17",
        "'2024-01-02 03:04:05.678'::timestamp": "2024-01-02 03:04:05.678", "'2024-01-02'::timestamp": "2024-01-02 00:00:00",
        "timestamp '2024-01-02 03:04:05'::date": "2024-01-02", "'2024-01-02 03:04:05+08'::timestamptz": "2024-01-01 19:04:05+00",
        "'12:34:56.5'::time": "12:34:56.5", "'2024-01-02'::date = '2024-01-02 00:00:00'::timestamp": "t",
        "'2000-01-01'::date < '1999-12-31'::date": "f", "'0001-01-01'::date": "0001-01-01", "'9999-12-31'::date": "9999-12-31",
        "'2024-01-02 23:59:59.999999'::timestamp::time": "23:59:59.999999", "pg_typeof(date '2024-01-01' - 1)": "date",
    }.items():
        if text != "abs_is_not_here":
            check(text, a.q("SELECT " + text), want[:5] if want.endswith("x") else [[want]])
    for text, want in {
        "1.0 / 0": "22012", "1::float8 / 0": "22012", "40000::smallint": "22003", "32767::int2 + 1::int2": "22003",
        "1e10::int": "22003", "1e40::real": "22003", "1e308::float8 * 10": "22003", "123.4::numeric(2,1)": "22003",
        "'abc'::numeric": "22P02", "'1.2.3'::float8": "22P02", "'2023-02-29'::date": "22008", "'2024-13-01'::date": "22008",
        "'nonsense'::date": "22007", "'25:00:00'::time": "22008", "'\\x0'::bytea": "22P02", "'zz'::uuid": "22P02",
        "'NaN'::float8::int": "22003", "date '2024-01-01' + date '2024-01-01'": "42883", "'2024-01-01'::date + 1.5": "42883",
        "'2024-01-01'::date::int": "42846", "1::uuid": "42846", "1::numeric(0)": "22023", "1::char(0)": "22023", "1::int(3)": "42601",
        "5.0::float8 % 2": "42883", "'9999-12-31'::date + 1": "22008",
    }.items():
        check(text, a.q("SELECT " + text), want)
    kinds = [("s", "smallint", "-3", 21), ("i", "int", "5", 23), ("b", "bigint", "-6000000000", 20), ("n", "numeric(10,2)", "-12.50", 1700),
             ("m", "numeric", "1234567890123456789.000100", 1700), ("r", "real", "1.25", 700), ("d", "double precision", "-1e-300", 701),
             ("o", "boolean", "t", 16), ("t", "text", "héllo", 25), ("v", "varchar(10)", "abc", 1043), ("c", "char(5)", "xy   ", 1042),
             ("y", "bytea", "\\xdeadbeef", 17), ("dt", "date", "1999-12-31", 1082), ("tm", "time", "01:02:03", 1083),
             ("ts", "timestamp", "2024-05-06 07:08:09.5", 1114), ("tz", "timestamptz", "2024-05-06 07:08:09+00", 1184)]
    a.q("CREATE TABLE all_types (%s)" % ", ".join("%s %s" % k[:2] for k in kinds))
    want = [k[2] for k in kinds]
    check("insert", a.tagged("INSERT INTO all_types VALUES (%s), (%s)" % (", ".join("'%s'" % w for w in want), ", ".join(["NULL"] * 16))),
          "INSERT 0 2")
    check("all types", b.q("SELECT * FROM all_types"), [want, [None] * 16])
    check("their oids", b.columns, [(k[0], k[3]) for k in kinds])
    check("binary", b.extended("SELECT s, n, m, r, d, y, dt, ts FROM all_types WHERE s = -3", binary=True), [[
        struct.pack("!h", -3), struct.pack("!hhHHHH", 2, 0, 0x4000, 2, 12, 5000),
        struct.pack("!hhHH", 6, 4, 0, 6) + struct.pack("!6H", 123, 4567, 8901, 2345, 6789, 1), struct.pack("!f", 1.25),
        struct.pack("!d", -1e-300), b"\xde\xad\xbe\xef", struct.pack("!i", -1),
        struct.pack("!q", (8892 * 86400 + 7 * 3600 + 8 * 60 + 9) * 10 ** 6 + 500000)]])
    check("binary numeric", b.extended("SELECT $1::numeric", struct.pack("!hhHHHH", 2, 0, 0x4000, 2, 12, 5000).decode("latin-1"),
                                       types=[1700]), "22P02")
    check("typmods", (a.q("UPDATE all_types SET n = 1.005 WHERE s = -3"), a.q("SELECT n FROM all_types WHERE s = -3")), ([], [["1.01"]]))
    for sql, want in (("UPDATE all_types SET v = '12345678901'", "22001"), ("UPDATE all_types SET v = '1234567890  '", []),
                      ("UPDATE all_types SET c = '123456'", "22001"), ("UPDATE all_types SET n = 100000000", "22003"),
                      ("UPDATE all_types SET s = 40000", "22003"), ("UPDATE all_types SET i = 2.5", []),
                      ("UPDATE all_types SET i = 'x'::text", "42804"), ("UPDATE all_types SET dt = 5", "42804"),
                      ("UPDATE all_types SET t = 5", []), ("UPDATE all_types SET ts = date '2024-01-01'", []),
                      ("UPDATE all_types SET o = 1", "42804"), ("UPDATE all_types SET d = 1.5", [])):
        check(sql, a.q(sql), want)
    check("assigned", a.q("SELECT i, v, t, ts, d FROM all_types LIMIT 1"), [["3", "1234567890", "5", "2024-01-01 00:00:00", "1.5"]])
    a.q("DROP TABLE all_types")
    a.q("CREATE TABLE g (id int PRIMARY KEY, i int, b bigint, n numeric(8,2), f float8, d date)")
    a.q("INSERT INTO g VALUES (1, 1, %d, 1.10, 0.5, '2024-01-01'), (2, 2, %d, 2.25, 0.25, '2023-01-01'), (3, NULL, NULL, NULL, NULL, NULL)" % (BIG, BIG))
    check("aggregates", a.q("SELECT sum(i), sum(b), sum(n), sum(f), min(d), max(n), avg(i), avg(n), avg(f), count(f) FROM g"),
          [["3", str(2 * BIG), "3.35", "0.75", "2023-01-01", "2.25", "1.5000000000000000", "1.6750000000000000", "0.375", "2"]])
    check("types of aggregates", [c[1] for c in a.columns], [20, 1700, 1700, 701, 1082, 1700, 1700, 1700, 701, 20])
    check("of nothing", a.q("SELECT avg(i), sum(n) FROM g WHERE id > 5"), [[None, None]])
    check("order", a.q("SELECT id FROM g ORDER BY n DESC, id"), [["3"], ["2"], ["1"]])
    a.q("DROP TABLE g")
    a.q("CREATE TABLE days (d date PRIMARY KEY, x int)")
    a.q("INSERT INTO days VALUES ('2024-01-03', 3), ('1970-01-01', 0), ('2024-01-01', 1)")
    check("date as a key", a.q("SELECT * FROM days WHERE d >= '1999-01-01'"), [["2024-01-01", "1"], ["2024-01-03", "3"]])
    check("explained", a.q("EXPLAIN SELECT * FROM days WHERE d >= '1999-01-01'"), [["Index Scan using days_pkey on days"]])
    check("twice", a.q("INSERT INTO days VALUES (date '2024-01-02' + 1, 3)"), "23505")
    a.q("DROP TABLE days")


def indexes(a, b):
    check("table", a.tagged("CREATE TABLE u (name varchar(40) PRIMARY KEY, mail text UNIQUE, age int, score numeric)"), "CREATE TABLE")
    check("rows", a.tagged("INSERT INTO u VALUES ('bob', 'b@x', 30, 1.5), ('ann', 'a@x', 25, 2), ('cy', NULL, 30, 0.1), ('di', NULL, NULL, NULL)"),
          "INSERT 0 4")
    for sql, want in (("INSERT INTO u VALUES ('ann', 'z')", "u_pkey"), ("INSERT INTO u VALUES ('ed', 'a@x')", "u_mail_key"),
                      ("INSERT INTO u VALUES ('ed', 'q'), ('ed', 'r')", "u_pkey"), ("UPDATE u SET mail = 'b@x' WHERE name = 'ann'", "u_mail_key"),
                      ("UPDATE u SET mail = 'same'", "u_mail_key")):
        check(sql, (b.q(sql), '"%s"' % want in b.error), ("23505", True))
    check("null key", b.q("INSERT INTO u VALUES (NULL)"), "23502")
    check("no change", b.tagged("UPDATE u SET mail = mail, name = name"), "UPDATE 4")
    check("swap", (b.q("BEGIN"), b.q("DELETE FROM u WHERE name = 'ann'"), b.q("INSERT INTO u VALUES ('ann', 'a@x', 25, 2)"), b.q("COMMIT")), ([],) * 4)
    plan = lambda where: a.q("EXPLAIN SELECT * FROM u WHERE " + where)[0][0]
    check("plans", [plan(w) for w in ("name = 'ann'", "mail = 'a@x'", "age = 30", "name > 'b' AND mail = 'a@x'", "name = 'x' OR age = 3")],
          ["Index Scan using u_pkey on u", "Index Scan using u_mail_key on u", "Seq Scan on u", "Index Scan using u_mail_key on u", "Seq Scan on u"])
    check("create", a.tagged("CREATE INDEX ON u (age)"), "CREATE INDEX")
    check("create named", a.tagged("CREATE INDEX by_score ON u USING btree (score DESC)"), "CREATE INDEX")
    check("plans now", [plan(w) for w in ("age = 30", "age > 30", "score < 1.7", "age = 30 AND score = 1.5", "age + 1 = 3", "age = NULL")],
          ["Index Scan using u_age_idx on u", "Index Scan using u_age_idx on u", "Index Scan using by_score on u",
           "Index Scan using u_age_idx on u", "Seq Scan on u", "Index Scan using u_age_idx on u"])
    for where, want in (("age = 30", ["bob", "cy"]), ("age < 30", ["ann"]), ("score <= 1.50", ["bob", "cy"]), ("score = 2.000", ["ann"]),
                        ("name = 'ann'", ["ann"]), ("name >= 'b'", ["bob", "cy", "di"]), ("age IS NULL", ["di"]), ("age = 30.0", ["bob", "cy"]),
                        ("score > 0.1 AND score < 2", ["bob"]), ("mail > ''", ["ann", "bob"])):
        check(where, [r[0] for r in a.q("SELECT name FROM u WHERE %s ORDER BY name" % where)], want)
    for sql, want in (("CREATE INDEX by_score ON u (name)", "42P07"), ("CREATE INDEX ON u (age)", "0A000"), ("CREATE INDEX ON u (nosuch)", "42703"),
                      ("CREATE INDEX ON nosuch (a)", "42P01"), ("CREATE INDEX ON kv (value)", "42501"), ("DROP INDEX nosuch", "42704"),
                      ("DROP INDEX u_pkey", "2BP01"), ("CREATE INDEX ON u USING gin (age)", "0A000"), ("CREATE INDEX ON u (age, name)", "0A000")):
        check(sql, a.q(sql), want)
    check("if exists", [a.tagged(s) for s in ("CREATE INDEX IF NOT EXISTS by_score ON u (name)", "DROP INDEX IF EXISTS nosuch", "DROP INDEX u_age_idx")],
          ["CREATE INDEX", "DROP INDEX", "DROP INDEX"])
    check("not unique", (a.q("CREATE UNIQUE INDEX ua ON u (age)"), plan("age = 30")), ("23505", "Seq Scan on u"))
    check("unique", (a.q("UPDATE u SET age = 31 WHERE name = 'cy'"), a.tagged("CREATE UNIQUE INDEX ua ON u (age)"),
                     a.q("INSERT INTO u VALUES ('x', 'x', 31)")), ([], "CREATE INDEX", "23505"))
    check("pg_index", a.q("SELECT indexname, indisunique, indisprimary FROM pg_index ORDER BY 1"),
          [["by_score", "f", "f"], ["u_mail_key", "t", "f"], ["u_pkey", "t", "t"], ["ua", "t", "f"]])
    # Two transactions with the same new value: the second one waits.
    a.q("BEGIN"); a.q("INSERT INTO u VALUES ('new', 'n@x')")
    b.start("INSERT INTO u VALUES ('other', 'n@x')")
    check("waits", b.waits(), True)
    a.q("ROLLBACK")
    check("free after all", b.reply(), [])
    a.q("BEGIN"); a.q("DELETE FROM u WHERE name = 'other'")
    b.start("INSERT INTO u VALUES ('third', 'n@x')")
    check("waits for the delete", b.waits(), True)
    a.q("COMMIT")
    check("then goes in", b.reply(), [])
    a.q("BEGIN"); a.q("INSERT INTO u VALUES ('fourth', '4@x')")
    b.start("INSERT INTO u VALUES ('fourth', '5@x')")
    check("waits for the key", b.waits(), True)
    a.q("COMMIT")
    check("taken", b.reply(), "23505")
    # Values that look the same in the first 8 bytes, or as a float8.
    a.q("CREATE TABLE near (t text UNIQUE, n numeric UNIQUE)")
    check("near", a.q("INSERT INTO near VALUES ('12345678a', 0.10000000000000000001), ('12345678b', 0.10000000000000000002), ('12345678', 0.1)"), [])
    check("found", [a.q("SELECT t FROM near WHERE " + w) for w in ("t = '12345678a'", "n = 0.1", "t > '12345678a'", "n > 0.10000000000000000001")],
          [[["12345678a"]], [["12345678"]], [["12345678b"]], [["12345678b"]]])
    check("same", [a.q("INSERT INTO near VALUES (%s)" % v) for v in ("'12345678b'", "'x', 0.1000")], ["23505"] * 2)
    a.q("DROP TABLE near"); a.q("DROP TABLE u")
    check("nothing left", a.q("SELECT count(*) FROM pg_index"), [["0"]])


def long_rows(a, b):
    a.q("CREATE TABLE l (id int PRIMARY KEY, t text)")
    for n in (0, 1, 127, 128, 129, 1000, 4000):
        check("length %d" % n, (a.q("INSERT INTO l VALUES (%d, '%s')" % (n, "x" * n)), a.q("SELECT t FROM l WHERE id = %d" % n)), ([], [["x" * n]]))
    # The biggest one: header 16, slot 4, row header 28; bitmap 2, id 4, length 2.
    check("too long", [a.q("INSERT INTO l VALUES (9999, '%s')" % ("y" * n)) for n in (4041, 4040)], ["54000", "54000"])
    check("longest", a.q("INSERT INTO l VALUES (9999, '%s')" % ("y" * 4036)), [])
    check("grows and shrinks", [(a.q("UPDATE l SET t = '%s' WHERE id = 1" % ("z" * n)), a.q("SELECT t FROM l WHERE id = 1"))
                                for n in (50, 3000, 10, 4000, 0)], [([], [["z" * n]]) for n in (50, 3000, 10, 4000, 0)])
    check("all", [len(r[0]) for r in b.q("SELECT t FROM l")], [0, 0, 127, 128, 129, 1000, 4000, 4036])
    a.q("BEGIN")
    check("too much for one transaction", [a.q("INSERT INTO l VALUES (%d, '%s')" % (n, "x" * 4000)) for n in range(20000, 20017)],
          [[]] * 16 + ["54000"])
    a.q("ROLLBACK")
    a.q("DROP TABLE l")


def row_model(a, b):
    """Rows of all lengths with two indexes, against a model."""
    r, model = random.Random(5), {}
    a.q("CREATE TABLE w (id int PRIMARY KEY, name text UNIQUE, n numeric, t text)")
    a.q("CREATE INDEX ON w (n)")
    size = lambda: r.choice((0, 5, 60, 200, 900, 3500))
    for n in range(2500):
        k, name, num = r.randrange(300), "name of %d" % r.randrange(400), r.choice(("%d" % r.randrange(20), "%d.5" % r.randrange(20)))
        t, taken = "%s" % chr(97 + n % 26) * size(), {v[0]: i for i, v in model.items()}
        op = r.randrange(6)
        if op < 3:
            bad = k in model or name in taken
            check("insert", a.q("INSERT INTO w VALUES (%d, '%s', %s, '%s')" % (k, name, num, t)), "23505" if bad else [])
            if not bad:
                model[k] = (name, num, t)
        elif op == 3:
            gone = [i for i, v in model.items() if float(v[1]) == float(num)]
            check("delete", a.tagged("DELETE FROM w WHERE n = %s" % num), "DELETE %d" % len(gone))
            [model.pop(i) for i in gone]
        elif op == 4:
            want = "UPDATE 0" if k not in model else "23505" if taken.get(name, k) != k else "UPDATE 1"
            check("change", a.tagged("UPDATE w SET name = '%s', t = '%s' WHERE id = %d" % (name, t, k)), want)
            if want == "UPDATE 1":
                model[k] = (name, model[k][1], t)
        else:
            check("lookup", a.q("SELECT id, t FROM w WHERE name = '%s'" % name),
                  [[str(taken[name]), model[taken[name]][2]]] if name in taken else [])
        if n % 100 == 0:
            check("scan", {int(x[0]): tuple(x[1:]) for x in b.q("SELECT * FROM w")}, model)
            check("range", [int(x[0]) for x in b.q("SELECT id FROM w WHERE n >= %s AND n < 15" % num)],
                  sorted(i for i, v in model.items() if float(num) <= float(v[1]) < 15))
    a.q("DROP TABLE w")


def after_crash(a, b, restart):
    """Rows and indexes come back from the log and the last checkpoint."""
    r, model = random.Random(6), {}
    a.q("CREATE TABLE c (id int PRIMARY KEY, name varchar(30) UNIQUE, d date, t text)")
    a.q("CREATE INDEX ON c (d)")
    for n in range(12):
        for _ in range(120):
            k, day = r.randrange(200), "2024-01-%02d" % r.randrange(1, 29)
            t = chr(97 + r.randrange(26)) * r.choice((0, 5, 60, 200, 900, 3500))
            if k not in model:
                check("insert", a.q("INSERT INTO c VALUES (%d, 'n%d', '%s', '%s')" % (k, k, day, t)), [])
                model[k] = ["n%d" % k, day, t]
            elif r.randrange(3):
                check("update", a.tagged("UPDATE c SET d = '%s', t = '%s' WHERE id = %d" % (day, t, k)), "UPDATE 1")
                model[k][1:] = [day, t]
            else:
                check("delete", a.tagged("DELETE FROM c WHERE name = 'n%d'" % k), "DELETE 1")
                del model[k]
        if n == 6:
            check("drop index", a.tagged("DROP INDEX c_d_idx"), "DROP INDEX")
        if n == 8:
            check("create index", a.tagged("CREATE INDEX ON c (d)"), "CREATE INDEX")
        a = restart()
        check("rows", {int(x[0]): x[1:] for x in a.q("SELECT * FROM c")}, model)
        check("by date", [int(x[0]) for x in a.q("SELECT id FROM c WHERE d <= '%s'" % day)], sorted(i for i, v in model.items() if v[1] <= day))
        check("by name", a.q("SELECT id FROM c WHERE name = 'n%d'" % k), [[str(k)]] if k in model else [])
    a.q("DROP TABLE c")


def compaction(a, restart):
    """A full database with holes: the rows of a page are pushed together for a row that fits in no hole."""
    a.q("CREATE TABLE f (id int PRIMARY KEY, t text)")
    values = lambda ids, size: ",".join("(%d,'%s')" % (i, "x" * size) for i in ids)
    n = 0
    while n < 8000 and a.q("INSERT INTO f VALUES " + values(range(n, n + 32), 900)) == []:
        n += 32
    while n < 8000 and a.q("INSERT INTO f VALUES " + values([n], 900)) == []:
        n += 1
    check("filled", 3000 < n < 8000, True)
    check("full", a.q("INSERT INTO f VALUES " + values([n], 900)), "53100")
    # Four rows to a page; every other one goes, which leaves no hole for 1500 bytes.
    for lo in range(0, n, 100):
        a.q("DELETE FROM f WHERE id >= %d AND id < %d AND id %% 2 = 1" % (lo, lo + 100))
    left, big = (n + 1) // 2, 0
    places = a.q("SELECT id, ctid FROM f WHERE id < 400")
    total = lambda s: s.q("SELECT count(*), sum(length(t)) FROM f")
    check("holes", total(a), [[str(left), str(left * 900)]])
    for _ in range(10):
        check("fits", a.q("INSERT INTO f VALUES " + values(range(10000 + big, 10020 + big), 1500)), [])
        big += 20
    a.q("SET trace = on")
    check("fits, traced", a.q("INSERT INTO f VALUES " + values([10000 + big], 1500)), [])
    a.q("SET trace = off")
    big += 1
    check("rows", total(a), [[str(left + big), str(left * 900 + big * 1500)]])
    check("no row has a new tid", a.q("SELECT id, ctid FROM f WHERE id < 400"), places)
    a = restart()
    check("rows after a crash", total(a), [[str(left + big), str(left * 900 + big * 1500)]])
    check("tids after a crash", a.q("SELECT id, ctid FROM f WHERE id < 400"), places)
    check("fits after a crash", a.q("INSERT INTO f VALUES " + values(range(20000, 20020), 1500)), [])
    check("by key", a.q("SELECT length(t) FROM f WHERE id IN (0, 10005, 20019)"), [["900"], ["1500"], ["1500"]])
    a = restart()
    check("rows after another crash", total(a), [[str(left + big + 20), str(left * 900 + (big + 20) * 1500)]])
    a.q("DROP TABLE f")


def index_walk(a, restart):
    """Scans follow the leaves, NULLs are in the index, and entries know where their rows are."""
    model = {}
    a.q("CREATE TABLE w (id int PRIMARY KEY, v int, t text)")
    a.q("CREATE INDEX ON w (v)")

    def insert(ids):
        rows = []
        for i in ids:
            model[i] = None if i % 5 == 0 else i % 7
            rows.append("(%d, %s, '%s')" % (i, "NULL" if model[i] is None else model[i], "x" * (i % 3)))
        check("insert", a.q("INSERT INTO w VALUES " + ", ".join(rows)), [])

    def verify(what):
        ctid = {int(i): c for i, c in a.q("SELECT id, ctid FROM w")}
        check(what + ": rows", sorted(ctid), sorted(model))
        for where, f in (("v IS NULL", lambda v: v is None), ("v = 3", lambda v: v == 3), ("v IS NULL OR v = 3", lambda v: v in (None, 3)),
                         ("v >= 2 AND v <= 4", lambda v: v is not None and 2 <= v <= 4), ("v > 5 OR v IS NULL OR v = 0", lambda v: v is None or v > 5 or v == 0),
                         ("v IS NULL AND v = 3", lambda v: False), ("v IS NOT NULL AND v < 1", lambda v: v == 0)):
            rows = a.q("SELECT id, ctid FROM w WHERE " + where)
            check(what + ": " + where, sorted((int(i), c) for i, c in rows), sorted((i, ctid[i]) for i, v in model.items() if f(v)))

    def walk(what, sql, rows):
        descents = lambda: int(a.q("SHOW index_descents")[0][0])
        n = descents()
        check(what, a.q(sql), [[str(rows)]])
        check(what + ": few walks down the tree", descents() - n < 60, True)

    for lo in range(0, 3000, 50):
        insert(range(lo, lo + 50))
    plan = lambda where: a.q("EXPLAIN SELECT * FROM w WHERE " + where)[0][0]
    check("plans", [plan(w) for w in ("v IS NULL", "v IS NULL OR v = 3", "v IS NOT NULL", "v IS NULL OR t = 'x'", "id IS NULL")],
          ["Index Scan using w_v_idx on w"] * 2 + ["Seq Scan on w"] * 2 + ["Index Scan using w_pkey on w"])
    check("no key is NULL", a.q("SELECT * FROM w WHERE id IS NULL"), [])
    verify("new")
    walk("all values", "SELECT count(*) FROM w WHERE v >= 0", 2400)
    walk("all rows", "SELECT count(*) FROM w", 3000)

    # Longer rows go elsewhere: the index must follow them.
    before = a.q("SELECT ctid FROM w WHERE id = 120")
    check("longer", a.tagged("UPDATE w SET t = '%s' WHERE id >= 100 AND id < 150" % ("y" * 300)), "UPDATE 50")
    check("moved", a.q("SELECT ctid FROM w WHERE id = 120") != before, True)
    verify("moved")
    check("to NULL", a.tagged("UPDATE w SET v = NULL WHERE id >= 200 AND id < 250"), "UPDATE 50")
    check("from NULL", a.tagged("UPDATE w SET v = 9 WHERE id >= 250 AND id < 300"), "UPDATE 50")
    model.update({i: None for i in range(200, 250)})
    model.update({i: 9 for i in range(250, 300)})
    verify("NULL and back")

    # Whole leaves become empty and leave the chain.
    for lo in range(500, 2500, 50):
        check("delete", a.tagged("DELETE FROM w WHERE id >= %d AND id < %d" % (lo, lo + 50)), "DELETE 50")
        [model.pop(i) for i in range(lo, lo + 50)]
    verify("with a gap")
    walk("over the gap", "SELECT count(*) FROM w WHERE id >= 400 AND id < 2600", 200)
    walk("values after the gap", "SELECT count(*) FROM w WHERE v >= 0", sum(v is not None for v in model.values()))
    for lo in range(1000, 1500, 50):
        insert(range(lo, lo + 50))
    verify("filled again")

    # IS NULL after an outer join is not a condition on the table's own rows.
    a.q("CREATE TABLE w2 (id int PRIMARY KEY, w int)")
    a.q("INSERT INTO w2 VALUES (1, 1), (2, NULL), (3, 99999), (4, 5)")
    check("outer join", [a.q("SELECT w2.id FROM w2 LEFT JOIN w ON w.id = w2.w WHERE %s ORDER BY 1" % c) for c in ("w.v IS NULL", "w.id IS NULL")],
          [[["2"], ["3"], ["4"]], [["2"], ["3"]]])
    check("inner join", a.q("SELECT w2.id FROM w2 JOIN w ON w.id = w2.w WHERE w.v IS NULL"), [["4"]])
    a.q("DROP TABLE w2")

    a = restart()                       # the index is made again from the rows
    verify("after a crash")
    a = restart()                       # and now it comes from its file
    verify("from the file")
    walk("values from the file", "SELECT count(*) FROM w WHERE v >= 0", sum(v is not None for v in model.values()))
    check("delete NULLs", a.tagged("DELETE FROM w WHERE v IS NULL AND id < 150"), "DELETE %d" % sum(v is None and i < 150 for i, v in model.items()))
    [model.pop(i) for i in [i for i, v in model.items() if v is None and i < 150]]
    verify("NULLs deleted")
    check("drop index", (a.tagged("DROP INDEX w_v_idx"), plan("v IS NULL")), ("DROP INDEX", "Seq Scan on w"))
    verify("without the index")
    check("create index", (a.tagged("CREATE INDEX ON w (v)"), plan("v IS NULL")), ("CREATE INDEX", "Index Scan using w_v_idx on w"))
    verify("with a new index")
    a.q("DROP TABLE w")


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
        BETWEEN LIKE IS ORDER BY LIMIT OFFSET COUNT ( SUM ) INSERT INTO VALUES UPDATE SET DELETE CREATE TABLE $1 '
        numeric float8 date char ( 3 ) 1.5 1e400 .5 INDEX ON EXPLAIN avg round '2024-01-01' UNIQUE""".split()
    start = ("SELECT", "SELECT key FROM kv WHERE", "INSERT INTO kv VALUES (", "SELECT 1 +", "UPDATE nosuch SET", "SHOW", "")
    for _ in range(3000):
        a.q(r.choice(start) + " " + " ".join(r.choice(words) for _ in range(r.randrange(12))))
        if a.state != "I":
            a.q("ROLLBACK")
    check("alive", a.q("SELECT 1"), [["1"]])


def plans(a, b):
    """The plan tree: what EXPLAIN shows, and that every shape of plan gives the right rows."""
    check("table", a.tagged("CREATE TABLE p (id int PRIMARY KEY, grp int, name text)"), "CREATE TABLE")
    check("index", a.tagged("CREATE INDEX ON p (grp)"), "CREATE INDEX")
    rnd = random.Random(7)
    ids, model = rnd.sample(range(1, 2000), 400), {}
    for i in range(0, 400, 50):
        rows = [(k, k % 7, "n%03d" % (k * 31 % 1000)) for k in ids[i:i + 50]]
        model.update({r[0]: r for r in rows})
        a.q("INSERT INTO p VALUES " + ", ".join("(%d, %d, '%s')" % r for r in rows))
    scan, index, pkey = "Seq Scan on p", "Index Scan using p_grp_idx on p", "Index Scan using p_pkey on p"
    for sql, want in (
            ("SELECT 1", ["Result"]), ("SELECT 1 LIMIT 1", ["Limit", "Result"]),
            ("SELECT * FROM p", [scan]), ("SELECT * FROM p LIMIT 3", ["Limit", scan]),
            ("SELECT * FROM p ORDER BY id", [scan]), ("SELECT * FROM p ORDER BY id::bigint, name", [scan]),
            ("SELECT * FROM p ORDER BY id DESC", ["Sort", scan]), ("SELECT * FROM p ORDER BY name, id", ["Sort", scan]),
            ("SELECT * FROM p WHERE grp = 3 ORDER BY name LIMIT 2 OFFSET 1", ["Limit", "Sort", index]),
            ("SELECT * FROM p WHERE grp IN (1, 5) ORDER BY id", [index]),
            ("SELECT count(*) FROM p WHERE id IN (5, 900)", ["Aggregate", pkey]),
            ("SELECT max(id) FROM p LIMIT 1", ["Limit", "Aggregate", scan]),
            ("SELECT * FROM p WHERE id < 9 ORDER BY grp FOR UPDATE", ["LockRows", "Sort", pkey]),
            ("SELECT * FROM p WHERE id < 9 LIMIT 1 FOR UPDATE", ["Limit", "LockRows", pkey]),
            ("UPDATE p SET grp = 1 WHERE id = 3", ["Update on p", pkey]), ("DELETE FROM p", ["Delete on p", scan])):
        lines = ["%s%s%s" % (" " * (6 * i - 4) if i else "", "->  " if i else "", node) for i, node in enumerate(want)]
        check("EXPLAIN " + sql, [r[0] for r in a.q("EXPLAIN " + sql)], lines)

    def where():
        x, y = sorted(rnd.sample(range(0, 2001), 2))
        some = rnd.sample(ids, rnd.randint(1, 5)) + rnd.sample(range(1, 2000), 2)
        g, h = rnd.sample(range(-1, 8), 2)
        return rnd.choice((
            ("", lambda r: True),
            ("id IN (%s)" % ", ".join(map(str, some)), lambda r: r[0] in some),
            ("id < %d OR id > %d" % (x, y), lambda r: r[0] < x or r[0] > y),
            ("id >= %d AND id <= %d AND grp <> %d" % (x, y, g), lambda r: x <= r[0] <= y and r[1] != g),
            ("grp = %d" % g, lambda r: r[1] == g),
            ("grp IN (%d, %d)" % (g, h), lambda r: r[1] in (g, h)),
            ("grp IN (%d, %d) AND id > %d" % (g, h, x), lambda r: r[1] in (g, h) and r[0] > x),
            ("id IN (%s) OR grp = %d" % (", ".join(map(str, some)), g), lambda r: r[0] in some or r[1] == g),
            ("(id = %d OR id BETWEEN %d AND %d) AND id IN (%s)" % (some[0], x, y, ", ".join(map(str, some))),
             lambda r: (r[0] == some[0] or x <= r[0] <= y) and r[0] in some),
            ("id > %d AND id < %d" % (y, x), lambda r: False)))

    orders = (("", lambda r: r[0]), ("ORDER BY id", lambda r: r[0]), ("ORDER BY id DESC", lambda r: -r[0]),
              ("ORDER BY name, id", lambda r: (r[2], r[0])), ("ORDER BY grp DESC, id", lambda r: (-r[1], r[0])))

    def query(s, rows):
        (cond, test), (order, key) = where(), rnd.choice(orders)
        limit, offset = rnd.choice((None, 0, 1, 3, 70, 500)), rnd.choice((None, None, 0, 2, 100))
        sql = "SELECT * FROM p%s %s%s%s" % (" WHERE " + cond if cond else "", order,
                                           "" if limit is None else " LIMIT %d" % limit, "" if offset is None else " OFFSET %d" % offset)
        want = sorted((r for r in rows.values() if test(r)), key=key)[offset or 0:]
        check(sql, s.q(sql), [[str(v) for v in r] for r in (want if limit is None else want[:limit])])
        if not order and limit is None and offset is None:
            check("count: " + cond, s.q("SELECT count(*), min(id), max(id) FROM p" + (" WHERE " + cond if cond else "")),
                  [[str(len(want))] + ([str(want[0][0]), str(want[-1][0])] if want else [None, None])])

    for _ in range(150):
        query(a, model)
    # A snapshot that is read in pieces, while the rows change underneath.
    check("snapshot", (b.q("BEGIN ISOLATION LEVEL REPEATABLE READ"), b.q("SELECT count(*) FROM p")), ([], [["400"]]))
    old, keys = dict(model), sorted(model)
    for i in range(0, 400, 40):
        gone, moved = keys[i:i + 40:4], keys[i + 1:i + 40:4]
        a.q("DELETE FROM p WHERE id IN (%s)" % ", ".join(map(str, gone)))
        a.q("UPDATE p SET grp = grp + 1, name = name || 'x' WHERE id IN (%s)" % ", ".join(map(str, moved)))
        a.q("INSERT INTO p VALUES " + ", ".join("(%d, 9, 'new')" % (k + 2000) for k in gone))
        for k in gone:
            del model[k]
            model[k + 2000] = (k + 2000, 9, "new")
        for k in moved:
            model[k] = (k, model[k][1] + 1, model[k][2] + "x")
    for _ in range(60):
        query(b, old)
        query(a, model)
    check("snapshot ends", (b.q("COMMIT"), b.q("SELECT count(*) FROM p")), ([], [["400"]]))
    # Rows that an UPDATE moves must not be updated again when it comes to their new place.
    low = sorted(model)[:5]
    check("moved once", a.tagged("UPDATE p SET id = id + 5000 WHERE id IN (%s) OR id > 5000" % ", ".join(map(str, low))), "UPDATE 5")
    check("where to", a.q("SELECT id FROM p WHERE id > 5000"), [[str(k + 5000)] for k in low])
    check("locked through LIMIT", (a.q("BEGIN"), a.q("SELECT id FROM p ORDER BY id LIMIT 2 OFFSET 1 FOR UPDATE"),
                                   b.start("UPDATE p SET grp = 0 WHERE id = %d" % sorted(model)[7]), b.waits(), a.q("COMMIT"), b.reply()),
          ([], [[str(k)] for k in sorted(model)[6:8]], None, True, [], []))
    check("drop", a.tagged("DROP TABLE p"), "DROP TABLE")


def groups(a, b):
    """GROUP BY, HAVING and DISTINCT against a model."""
    check("table", a.tagged("CREATE TABLE g (id int PRIMARY KEY, grp int, name text, v int, n numeric)"), "CREATE TABLE")
    rnd = random.Random(11)
    rows = []
    for i in range(0, 300, 50):
        part = [(k, rnd.choice((None, 1, 2, 3, 5, 8, 13)), rnd.choice("abcdef") * rnd.randint(1, 2), rnd.randint(-50, 50),
                 rnd.choice(("1", "1.0", "1.00", "2.5", "2.50"))) for k in range(i + 1, i + 51)]
        rows += part
        a.q("INSERT INTO g VALUES " + ", ".join("(%d, %s, '%s', %d, %s)" % (r[0], "NULL" if r[1] is None else r[1], r[2], r[3], r[4])
                                                for r in part))
    text = lambda v: None if v is None else str(v)
    last = lambda v: (v is None, v)             # NULL sorts after everything

    def grouped(key, rows):
        out = {}
        for r in rows:
            out.setdefault(key(r), []).append(r)
        return out

    by = grouped(lambda r: r[1], rows)
    check("group by", a.q("SELECT grp, count(*), sum(v), min(name), max(v), count(grp) FROM g GROUP BY grp ORDER BY grp"),
          [[text(k), str(len(g)), str(sum(r[3] for r in g)), min(r[2] for r in g), str(max(r[3] for r in g)), str(0 if k is None else len(g))]
           for k, g in sorted(by.items(), key=lambda kv: last(kv[0]))])
    check("having", a.q("SELECT grp FROM g GROUP BY grp HAVING count(*) > 40 AND grp IS NOT NULL ORDER BY 1"),
          [[str(k)] for k in sorted(k for k, g in by.items() if len(g) > 40 and k is not None)])
    check("order by aggregate", a.q("SELECT grp, sum(v) AS total FROM g WHERE grp > 1 GROUP BY grp ORDER BY total DESC, grp LIMIT 3"),
          [[str(k), str(t)] for t, k in sorted(((sum(r[3] for r in g), k) for k, g in by.items() if k and k > 1), key=lambda p: (-p[0], p[1]))[:3]])
    mod = grouped(lambda r: (r[0] % 4, r[2]), rows)
    check("two items", a.q("SELECT id % 4, name, count(*), max(id) FROM g GROUP BY id % 4, name ORDER BY 1, 2"),
          [[str(k[0]), k[1], str(len(g)), str(max(r[0] for r in g))] for k, g in sorted(mod.items())])
    check("item in expression", a.q("SELECT (id % 4) * 10 + 1 AS x, count(*) FROM g GROUP BY id % 4 ORDER BY x"),
          [[str(k * 10 + 1), str(len(g))] for k, g in sorted(grouped(lambda r: r[0] % 4, rows).items())])
    check("by position and name", (a.q("SELECT upper(name) AS u, count(*) FROM g GROUP BY 1 ORDER BY 1"),) * 2,
          (a.q("SELECT upper(name) AS u, count(*) FROM g GROUP BY u ORDER BY u"),
           [[k.upper(), str(len(g))] for k, g in sorted(grouped(lambda r: r[2], rows).items())]))
    check("equal numbers", a.q("SELECT count(*) FROM g GROUP BY n ORDER BY 1"),
          sorted([[str(len(g))] for g in grouped(lambda r: float(r[4]), rows).values()], key=lambda r: int(r[0])))
    check("without order", sorted(a.q("SELECT grp, count(*) FROM g GROUP BY grp"), key=str),
          sorted([[text(k), str(len(g))] for k, g in by.items()], key=str))
    check("distinct", a.q("SELECT DISTINCT grp FROM g ORDER BY grp"), [[text(k)] for k in sorted(by, key=last)])
    check("distinct pairs", a.q("SELECT DISTINCT name, grp FROM g WHERE grp < 3 ORDER BY name, grp DESC"),
          [[n, str(k)] for n, k in sorted({(r[2], r[1]) for r in rows if r[1] and r[1] < 3}, key=lambda p: (p[0], -p[1]))])
    check("distinct, limit", a.q("SELECT DISTINCT id % 3 FROM g ORDER BY 1 LIMIT 2 OFFSET 1"), [["1"], ["2"]])
    check("no rows", (a.q("SELECT grp, count(*) FROM g WHERE id < 0 GROUP BY grp"), a.q("SELECT count(*), sum(v) FROM g WHERE id < 0"),
                      a.q("SELECT count(*) FROM g HAVING count(*) > 1000"), a.q("SELECT count(*) FROM g HAVING count(*) = 300")),
          ([], [["0", None]], [], [["300"]]))
    check("average", a.q("SELECT grp, avg(v) = sum(v)::numeric / count(v) FROM g WHERE grp < 3 GROUP BY grp ORDER BY grp"), [["1", "t"], ["2", "t"]])
    check("constant", a.q("SELECT 1 + 1, count(*) FROM g GROUP BY grp HAVING grp = 5"), [["2", str(len(by[5]))]])
    for sql, want in (("SELECT name FROM g GROUP BY grp", "42803"), ("SELECT grp FROM g GROUP BY grp ORDER BY name", "42803"),
                      ("SELECT grp FROM g GROUP BY grp HAVING v > 1", "42803"), ("SELECT id % 4 + name FROM g GROUP BY id", "42883"),
                      ("SELECT count(*) FROM g GROUP BY count(*)", "42803"), ("SELECT count(*) FROM g GROUP BY 1", "42803"),
                      ("SELECT grp FROM g GROUP BY 2", "42P10"), ("SELECT grp FROM g WHERE count(*) > 1 GROUP BY grp", "42803"),
                      ("SELECT DISTINCT count(*) FROM g", "0A000"), ("SELECT DISTINCT grp FROM g ORDER BY id", "42803"),
                      ("SELECT grp FROM g GROUP BY grp FOR UPDATE", "0A000"), ("SELECT grp FROM g HAVING grp > 1", "42803"),
                      ("SELECT DISTINCT ON (grp) id FROM g", "0A000"), ("SELECT id + 1 FROM g GROUP BY id + 2", "42803")):
        check(sql, a.q(sql), want)
    for sql, want in (("SELECT grp, count(*) FROM g GROUP BY grp", ["HashAggregate", "Seq Scan on g"]),
                      ("SELECT DISTINCT grp FROM g WHERE id < 9 ORDER BY 1 LIMIT 1", ["Limit", "Sort", "HashAggregate", "Index Scan using g_pkey on g"]),
                      ("SELECT count(*) FROM g HAVING count(*) > 1", ["Aggregate", "Seq Scan on g"])):
        check("EXPLAIN " + sql, [r[0].replace("->", "").strip() for r in a.q("EXPLAIN " + sql)], want)
    check("drop", a.tagged("DROP TABLE g"), "DROP TABLE")


def joins(a, b):
    """Joins against a model: nested loops in Python."""
    for sql in ("CREATE TABLE ju (id int PRIMARY KEY, name text, city text)",
                "CREATE TABLE jo (id int PRIMARY KEY, user_id int, amount int, item int)",
                "CREATE TABLE ji (id int PRIMARY KEY, label text UNIQUE)", "CREATE INDEX ON jo (user_id)"):
        a.q(sql)
    rnd = random.Random(5)
    users = [(i, "u%d" % i, rnd.choice(("rome", "oslo", "lima", None))) for i in range(1, 41)]
    orders = [(i, rnd.choice([None, 77] + list(range(1, 31))), rnd.randint(1, 90), rnd.randint(1, 12)) for i in range(1, 121)]
    items = [(i, "item%d" % i) for i in range(1, 11)]
    val = lambda v: "NULL" if v is None else "'%s'" % v if isinstance(v, str) else str(v)
    for name, rows in (("ju", users), ("jo", orders), ("ji", items)):
        for i in range(0, len(rows), 40):
            a.q("INSERT INTO %s VALUES %s" % (name, ", ".join("(%s)" % ", ".join(map(val, r)) for r in rows[i:i + 40])))
    out = lambda rows: [[None if v is None else str(v) for v in r] for r in rows]
    last = lambda v: (v is None, v)
    eq = lambda x, y: x is not None and x == y

    check("inner", a.q("SELECT u.name, o.id, o.amount FROM ju u JOIN jo o ON o.user_id = u.id WHERE o.amount > 60 ORDER BY o.id"),
          out(sorted(((u[1], o[0], o[2]) for u in users for o in orders if eq(o[1], u[0]) and o[2] > 60), key=lambda r: r[1])))
    check("the other way round", a.q("SELECT o.id, u.name FROM jo o JOIN ju u ON o.user_id = u.id WHERE u.city = 'oslo' ORDER BY o.id"),
          out((o[0], u[1]) for o in orders for u in users if eq(o[1], u[0]) and u[2] == "oslo"))
    check("comma", a.q("SELECT ju.id, jo.id FROM ju, jo WHERE jo.user_id = ju.id AND ju.id < 5 ORDER BY 1, 2"),
          out(sorted((u[0], o[0]) for u in users for o in orders if eq(o[1], u[0]) and u[0] < 5)))
    left = [(u, o) for u in users for o in ([o for o in orders if eq(o[1], u[0])] or [None])]
    check("left", a.q("SELECT u.id, o.id, o.amount FROM ju u LEFT JOIN jo o ON o.user_id = u.id ORDER BY u.id, o.id"),
          out(sorted(((u[0], o and o[0], o and o[2]) for u, o in left), key=lambda r: (r[0], last(r[1])))))
    check("left, where on the right", a.q("SELECT u.id FROM ju u LEFT OUTER JOIN jo o ON o.user_id = u.id WHERE o.id IS NULL ORDER BY 1"),
          out((u[0],) for u, o in left if o is None))
    big = [(u, o) for u in users for o in ([o for o in orders if eq(o[1], u[0]) and o[2] > 80] or [None])]
    check("left, more in ON", a.q("SELECT u.id, o.id FROM ju u LEFT JOIN jo o ON o.user_id = u.id AND o.amount > 80 WHERE u.id <= 20 ORDER BY 1, 2"),
          out(sorted(((u[0], o and o[0]) for u, o in big if u[0] <= 20), key=lambda r: (r[0], last(r[1])))))
    check("left from the other side", a.q("SELECT o.id, u.name FROM jo o LEFT JOIN ju u ON u.id = o.user_id WHERE o.id < 30 ORDER BY 1"),
          out((o[0], next((u[1] for u in users if eq(o[1], u[0])), None)) for o in orders if o[0] < 30))
    three = [(u, o, i) for u in users for o in orders if eq(o[1], u[0]) for i in items if i[0] == o[3]]
    check("three tables", a.q("SELECT u.name, o.id, i.label FROM ju u JOIN jo o ON o.user_id = u.id JOIN ji i ON i.id = o.item "
                              "WHERE u.id BETWEEN 3 AND 9 ORDER BY o.id LIMIT 12 OFFSET 2"),
          out(sorted(((u[1], o[0], i[1]) for u, o, i in three if 3 <= u[0] <= 9), key=lambda r: r[1])[2:14]))
    check("three tables, left", a.q("SELECT o.id, i.label, u.name FROM jo o LEFT JOIN ji i ON i.id = o.item LEFT JOIN ju u ON u.id = o.user_id "
                                    "WHERE o.id > 100 ORDER BY 1"),
          out((o[0], next((i[1] for i in items if i[0] == o[3]), None), next((u[1] for u in users if eq(o[1], u[0])), None))
              for o in orders if o[0] > 100))
    check("with itself", a.q("SELECT x.id, y.id FROM ju x JOIN ju y ON y.id = x.id + 1 AND y.city = x.city ORDER BY 1"),
          out((x[0], y[0]) for x in users for y in users if y[0] == x[0] + 1 and eq(y[2], x[2])))
    check("cross", a.q("SELECT count(*), sum(u.id * i.id) FROM ju u CROSS JOIN ji i WHERE i.id > 8"),
          out([(80, sum(u[0] * i[0] for u in users for i in items if i[0] > 8))]))
    check("no index", a.q("SELECT count(*) FROM ju u JOIN jo o ON o.amount = u.id"), out([(sum(1 for u in users for o in orders if o[2] == u[0]),)]))
    totals = {}
    for u, o in left:
        t = totals.setdefault(u[0], [u[1], 0, None])
        if o:
            t[1], t[2] = t[1] + 1, (t[2] or 0) + o[2]
    check("grouped", a.q("SELECT u.id, u.name, count(o.id), sum(o.amount) FROM ju u LEFT JOIN jo o ON o.user_id = u.id "
                         "GROUP BY u.id, u.name ORDER BY 3 DESC, 1 LIMIT 15"),
          out(sorted(((k, t[0], t[1], t[2]) for k, t in totals.items()), key=lambda r: (-r[2], r[0]))[:15]))
    check("grouped, having", a.q("SELECT u.city, count(*) FROM ju u JOIN jo o ON o.user_id = u.id GROUP BY u.city HAVING count(*) > 5 ORDER BY 1"),
          out(sorted(((c, n) for c in {u[2] for u in users} for n in [sum(1 for u in users for o in orders if eq(o[1], u[0]) and u[2] == c)] if n > 5),
                     key=lambda r: last(r[0]))))
    check("distinct", a.q("SELECT DISTINCT u.city FROM jo o JOIN ju u ON u.id = o.user_id WHERE o.amount < 20 ORDER BY 1"),
          out(sorted({(u[2],) for u in users for o in orders if eq(o[1], u[0]) and o[2] < 20}, key=lambda r: last(r[0]))))
    check("star", a.q("SELECT * FROM ji i JOIN ju u ON u.id = i.id WHERE i.id = 3"), out([items[2] + users[2]]))
    check("order of the first table", a.q("SELECT u.id, o.id FROM ju u JOIN jo o ON o.user_id = u.id ORDER BY u.id LIMIT 5"),
          out(sorted((u[0], o[0]) for u in users for o in orders if eq(o[1], u[0]))[:5]))
    check("parameter", a.extended("SELECT o.id FROM ju u JOIN jo o ON o.user_id = u.id WHERE u.id = $1 AND o.amount > $2 ORDER BY 1", 7, 10),
          out((o[0],) for o in orders if o[1] == 7 and o[2] > 10))
    for sql, want in (("SELECT id FROM ju u JOIN jo o ON o.user_id = u.id", "42702"), ("SELECT x.id FROM ju u JOIN jo o ON true", "42P01"),
                      ("SELECT ju.id FROM ju u", "42P01"), ("SELECT 1 FROM ju JOIN ju ON true", "42712"), ("SELECT 1 FROM ju u, jo u", "42712"),
                      ("SELECT 1 FROM ju u JOIN jo o ON i.id = 1 JOIN ji i ON true", "42P01"), ("SELECT 1 FROM ju u JOIN jo o ON 1", "42804"),
                      ("SELECT 1 FROM ju u JOIN jo o ON count(*) > 1", "42803"), ("SELECT u.id FROM ju u JOIN jo o ON true FOR UPDATE", "0A000"),
                      ("SELECT 1 FROM ju RIGHT JOIN jo ON true", "0A000"), ("SELECT 1 FROM ju JOIN jo USING (id)", "0A000"),
                      ("SELECT 1 FROM ju a, ju b, ju c, ju d, ju e", "54000"), ("SELECT 1 FROM ju LEFT jo ON true", "42601"),
                      ("SELECT 1 FROM ju JOIN jo", "42601"), ("SELECT 1 FROM (SELECT 1) x", "0A000"), ("SELECT * FROM ju a, ju b, ju c, ju d", [])):
        check(sql, a.q(sql) if want != [] else a.q(sql + " WHERE a.id < 0"), want)
    loop, scan = "Nested Loop", "Seq Scan on "
    for sql, want in (("SELECT 1 FROM ju u JOIN jo o ON o.user_id = u.id", [loop, scan + "ju", "Index Scan using jo_user_id_idx on jo"]),
                      ("SELECT 1 FROM jo o JOIN ju u ON o.user_id = u.id", [loop, scan + "jo", "Index Scan using ju_pkey on ju"]),
                      ("SELECT 1 FROM ju u, jo o WHERE o.amount = u.id AND u.id = 3", [loop, "Index Scan using ju_pkey on ju", scan + "jo"]),
                      ("SELECT 1 FROM ju u LEFT JOIN jo o ON o.user_id = u.id JOIN ji i ON i.label = u.name ORDER BY o.id LIMIT 1",
                       ["Limit", "Sort", loop, loop + " Left Join", scan + "ju", "Index Scan using jo_user_id_idx on jo",
                        "Index Scan using ji_label_key on ji"]),
                      ("SELECT u.city, count(*) FROM ju u JOIN jo o ON o.id = u.id GROUP BY u.city",
                       ["HashAggregate", loop, scan + "ju", "Index Scan using jo_pkey on jo"])):
        check("EXPLAIN " + sql, [r[0].replace("->", "").strip() for r in a.q("EXPLAIN " + sql)], want)
    check("layout", [r[0] for r in a.q("EXPLAIN SELECT 1 FROM ju u JOIN jo o ON o.user_id = u.id JOIN ji i ON i.id = o.item LIMIT 1")],
          ["Limit", "  ->  Nested Loop", "        ->  Nested Loop", "              ->  Seq Scan on ju",
           "              ->  Index Scan using jo_user_id_idx on jo", "        ->  Index Scan using ji_pkey on ji"])
    # The inner side is read again for every row: that must not take more and more memory.
    for i in range(121, 1200, 60):
        a.q("INSERT INTO jo VALUES " + ", ".join("(%d, %d, %d, 1)" % (k, k % 40 + 1, k) for k in range(i, i + 60)))
    check("many rows", a.q("SELECT count(*), min(y.id), max(u.name) FROM jo x JOIN jo y ON y.id = x.id + 1 JOIN ju u ON u.id = y.user_id WHERE x.id > 120"),
          [["1079", "122", "u9"]])
    check("drop", [a.tagged("DROP TABLE " + t) for t in ("ju", "jo", "ji")], ["DROP TABLE"] * 3)


def subqueries(a, b):
    """Subqueries against a model."""
    for sql in ("CREATE TABLE su (id int PRIMARY KEY, name text, city text)",
                "CREATE TABLE so (id int PRIMARY KEY, user_id int, amount int, item int)",
                "CREATE TABLE si (id int PRIMARY KEY, label text)", "CREATE INDEX ON so (user_id)"):
        a.q(sql)
    rnd = random.Random(8)
    users = [(i, "user%d" % i, rnd.choice(("rome", "oslo", "lima"))) for i in range(1, 41)]
    orders = [(i, rnd.choice([None] + list(range(1, 31))), rnd.randint(1, 90), rnd.randint(1, 12)) for i in range(1, 121)]
    items = [(i, "item%d" % i) for i in range(1, 11)]
    val = lambda v: "NULL" if v is None else "'%s'" % v if isinstance(v, str) else str(v)
    for name, rows in (("su", users), ("so", orders), ("si", items)):
        for i in range(0, len(rows), 40):
            a.q("INSERT INTO %s VALUES %s" % (name, ", ".join("(%s)" % ", ".join(map(val, r)) for r in rows[i:i + 40])))
    out = lambda rows: [[None if v is None else str(v) for v in r] for r in rows]
    of = lambda u: [o for o in orders if o[1] == u[0]]
    top = max(o[2] for o in orders)

    check("value", a.q("SELECT (SELECT max(amount) FROM so), (SELECT count(*) FROM si) + 1, (SELECT label FROM si WHERE id = 3) || '!'"),
          out([(top, 11, "item3!")]))
    check("no row, cast", a.q("SELECT (SELECT id FROM si WHERE id > 99), (SELECT id FROM si WHERE id = 2)::text || 'x', (SELECT 1) = 1"), [[None, "2x", "t"]])
    check("in where", a.q("SELECT id FROM so WHERE amount = (SELECT max(amount) FROM so) ORDER BY id"), out((o[0],) for o in orders if o[2] == top))
    check("in", a.q("SELECT id FROM su WHERE id IN (SELECT user_id FROM so WHERE amount > 70) ORDER BY id"),
          out((u[0],) for u in users if any(o[2] > 70 for o in of(u))))
    check("not in", a.q("SELECT id FROM su WHERE id NOT IN (SELECT user_id FROM so WHERE user_id IS NOT NULL) ORDER BY id"),
          out((u[0],) for u in users if not of(u)))
    check("not in, with a null", (a.q("SELECT id FROM su WHERE id NOT IN (SELECT user_id FROM so)"),
                                  a.q("SELECT 1 IN (SELECT user_id FROM so WHERE user_id IS NULL), 1 IN (SELECT id FROM si WHERE id < 0), "
                                      "NULL::int IN (SELECT id FROM si WHERE id < 0), 3 IN (SELECT id FROM si), 3 NOT IN (SELECT id FROM si)")),
          ([], [[None, "f", "f", "t", "f"]]))
    check("exists", a.q("SELECT id FROM su u WHERE EXISTS (SELECT 1 FROM so o WHERE o.user_id = u.id AND o.amount < 10) ORDER BY id"),
          out((u[0],) for u in users if any(o[2] < 10 for o in of(u))))
    check("not exists", a.q("SELECT id FROM su u WHERE NOT EXISTS (SELECT * FROM so o WHERE o.user_id = u.id) ORDER BY id"),
          out((u[0],) for u in users if not of(u)))
    check("for each row", a.q("SELECT u.id, (SELECT count(*) FROM so o WHERE o.user_id = u.id), (SELECT max(amount) FROM so o WHERE o.user_id = u.id) "
                              "FROM su u ORDER BY 1"),
          out((u[0], len(of(u)), max([o[2] for o in of(u)], default=None)) for u in users))
    check("text for each row", a.q("SELECT o.id, (SELECT name FROM su u WHERE u.id = o.user_id) FROM so o WHERE o.id <= 30 ORDER BY 1"),
          out((o[0], o[1] and "user%d" % o[1]) for o in orders[:30]))
    check("in, for each row", a.q("SELECT id FROM su u WHERE u.id + 40 IN (SELECT o.amount FROM so o WHERE o.user_id <> u.id) ORDER BY id"),
          out((u[0],) for u in users if any(o[2] == u[0] + 40 for o in orders if o[1] is not None and o[1] != u[0])))
    best = lambda u: max([o[2] for o in of(u)], default=None)
    check("two levels", a.q("SELECT u.id, (SELECT min(o.id) FROM so o WHERE o.user_id = u.id AND o.amount = "
                            "(SELECT max(x.amount) FROM so x WHERE x.user_id = u.id)) FROM su u ORDER BY 1"),
          out((u[0], min([o[0] for o in of(u) if o[2] == best(u)], default=None)) for u in users))
    mean = sum(o[2] for o in orders) / len(orders)
    check("once inside each row", a.q("SELECT id FROM su u WHERE EXISTS (SELECT 1 FROM so o WHERE o.user_id = u.id AND o.amount > "
                                      "(SELECT avg(amount) FROM so) + 30) ORDER BY 1"),
          out((u[0],) for u in users if any(o[2] > mean + 30 for o in of(u))))
    check("inner name first", a.q("SELECT count(*) FROM su WHERE EXISTS (SELECT 1 FROM si WHERE id = 99)"), [["0"]])
    check("with a join", a.q("SELECT u.id, o.id FROM su u JOIN so o ON o.user_id = u.id WHERE o.amount = "
                             "(SELECT max(amount) FROM so x WHERE x.user_id = u.id) AND EXISTS (SELECT 1 FROM si i WHERE i.id = o.item) ORDER BY 1, 2"),
          out(sorted((u[0], o[0]) for u in users for o in of(u) if o[2] == best(u) and o[3] <= 10)))
    check("join inside", a.q("SELECT u.id FROM su u WHERE u.id < 15 AND 'item4' IN (SELECT i.label FROM so o JOIN si i ON i.id = o.item "
                             "WHERE o.user_id = u.id) ORDER BY 1"),
          out((u[0],) for u in users if u[0] < 15 and any(o[3] == 4 for o in of(u))))
    check("grouped inside", a.q("SELECT u.id FROM su u WHERE 2 <= (SELECT count(*) FROM (so) WHERE user_id = u.id GROUP BY item ORDER BY 1 DESC LIMIT 1) ORDER BY 1")
          if False else a.q("SELECT u.id FROM su u WHERE 2 <= (SELECT count(*) FROM so WHERE user_id = u.id GROUP BY item ORDER BY 1 DESC LIMIT 1) ORDER BY 1"),
          out((u[0],) for u in users if any(sum(1 for o in of(u) if o[3] == i) >= 2 for i in range(1, 13))))
    check("having, order by", a.q("SELECT city, count(*) FROM su GROUP BY city HAVING count(*) > (SELECT count(*) FROM si) ORDER BY 1"),
          out(sorted((c, n) for c in ("rome", "oslo", "lima") for n in [sum(1 for u in users if u[2] == c)] if n > 10)))
    check("order by", a.q("SELECT id FROM su u WHERE id < 12 ORDER BY (SELECT count(*) FROM so o WHERE o.user_id = u.id) DESC, id"),
          out((u[0],) for u in sorted(users[:11], key=lambda u: (-len(of(u)), u[0]))))
    check("where of a grouped query", a.q("SELECT city, count(*) FROM su u WHERE EXISTS (SELECT 1 FROM so o WHERE o.user_id = u.id) GROUP BY city ORDER BY 1"),
          out(sorted((c, n) for c in ("rome", "oslo", "lima") for n in [sum(1 for u in users if u[2] == c and of(u))] if n)))
    check("parameters", a.extended("SELECT id FROM su u WHERE id < $1 AND (SELECT count(*) FROM so o WHERE o.user_id = u.id AND o.amount > $2) > $3 ORDER BY 1",
                                   20, 30, 1),
          out((u[0],) for u in users if u[0] < 20 and sum(1 for o in of(u) if o[2] > 30) > 1))
    for sql, want in (("SELECT (SELECT id FROM si)", "21000"), ("SELECT (SELECT id, label FROM si)", "42601"), ("SELECT 1 IN (SELECT * FROM si)", "42601"),
                      ("SELECT 'a' IN (SELECT id FROM si)", "22P02"), ("SELECT (SELECT nosuch FROM si)", "42703"), ("SELECT (SELECT x.id FROM si)", "42P01"),
                      ("SELECT (SELECT id FROM nosuch)", "42P01"), ("SELECT (SELECT id FROM si FOR UPDATE)", "0A000"),
                      ("SELECT (SELECT (SELECT (SELECT 1)))", "54001"), ("SELECT (SELECT (SELECT 3))", [["3"]]), ("SELECT EXISTS (1)", "42601"),
                      ("SELECT city, (SELECT count(*) FROM so o WHERE o.user_id = u.id) FROM su u GROUP BY city", "0A000"),
                      ("SELECT count(*), (SELECT max(id) FROM so o WHERE o.user_id = u.id) FROM su u", "0A000"),
                      ("SELECT 1 FROM su u JOIN so o ON EXISTS (SELECT 1 FROM si i WHERE i.id = x.id) JOIN si x ON true", "42P01"),
                      ("SELECT id FROM su WHERE id = (SELECT id FROM so WHERE id < 3)", "21000"), ("SELECT * FROM (SELECT 1) x", "0A000"),
                      ("SELECT exists FROM su", "42703"), ("SELECT (SELECT 1) + (SELECT 2), (SELECT 'a') || 'b', EXISTS (SELECT 1 WHERE false)", [["3", "ab", "f"]])):
        check(sql, a.q(sql), want)
    scan = "Seq Scan on "
    for sql, want in (("SELECT * FROM su WHERE id = (SELECT min(user_id) FROM so)", ["Index Scan using su_pkey on su", "InitPlan 1", "Aggregate", scan + "so"]),
                      ("SELECT (SELECT name FROM su u WHERE u.id = o.user_id) FROM so o", [scan + "so", "SubPlan 1", "Index Scan using su_pkey on su"]),
                      ("SELECT 1 FROM su u WHERE EXISTS (SELECT 1 FROM so o WHERE o.user_id = u.id AND o.amount > (SELECT avg(amount) FROM so)) "
                       "AND id IN (SELECT id FROM si)",
                       [scan + "su", "SubPlan 1", "Index Scan using so_user_id_idx on so", "InitPlan 2", "Aggregate", scan + "so", "InitPlan 3", scan + "si"])):
        check("EXPLAIN " + sql, [r[0].replace("->", "").strip() for r in a.q("EXPLAIN " + sql)], want)
    check("layout", [r[0] for r in a.q("EXPLAIN SELECT id FROM su u WHERE id > (SELECT count(*) FROM so o WHERE o.user_id = u.id) LIMIT 1")],
          ["Limit", "  ->  Seq Scan on su", "  SubPlan 1", "    ->  Aggregate", "          ->  Index Scan using so_user_id_idx on so"])

    # In a statement that changes rows, a subquery sees the table as it was.
    check("update", (a.tagged("UPDATE so SET amount = (SELECT max(amount) FROM so) + id WHERE id <= 3"), a.q("SELECT amount FROM so WHERE id <= 3 ORDER BY id")),
          ("UPDATE 3", out((top + i,) for i in (1, 2, 3))))
    check("update from another table", (a.tagged("UPDATE so SET item = (SELECT count(*) FROM su u WHERE u.id <= so.user_id) WHERE id BETWEEN 4 AND 9"),
                                        a.q("SELECT item FROM so WHERE id BETWEEN 4 AND 9 ORDER BY id")),
          ("UPDATE 6", out((o[1] or 0,) for o in orders[3:9])))
    low = min(o[2] for o in orders[3:])
    check("delete", (a.tagged("DELETE FROM so WHERE amount = (SELECT min(amount) FROM so)"), a.q("SELECT count(*) FROM so")),
          ("DELETE %d" % sum(1 for o in orders[3:] if o[2] == low), [[str(120 - sum(1 for o in orders[3:] if o[2] == low))]]))
    check("delete in", (a.tagged("DELETE FROM si WHERE id IN (SELECT id FROM si WHERE id > 8) OR id NOT IN (SELECT id FROM si WHERE id > 2)"),
                        a.q("SELECT id FROM si ORDER BY 1")), ("DELETE 4", out((i,) for i in range(3, 9))))
    check("insert", (a.tagged("INSERT INTO si VALUES ((SELECT max(id) FROM si) + 1, 'a'), ((SELECT max(id) FROM si) + 2, (SELECT name FROM su WHERE id = 2))"),
                     a.q("SELECT * FROM si WHERE id > 8")), ("INSERT 0 2", [["9", "a"], ["10", "user2"]]))
    for sql in ("UPDATE so SET amount = (SELECT max(amount) FROM so x WHERE x.user_id = so.user_id)",
                "DELETE FROM so WHERE EXISTS (SELECT 1 FROM so x WHERE x.id = so.id + 1)",
                "DELETE FROM so WHERE id IN (SELECT id FROM su u WHERE u.id = (SELECT max(id) FROM so))",
                "INSERT INTO si VALUES ((SELECT count(*) FROM su WHERE su.name = label), 'x')"):
        check(sql, a.q(sql), "42703" if sql.startswith("INSERT") else "0A000")
    # A subquery that runs for every row gives its memory back.
    for i in range(200, 2200, 50):
        a.q("INSERT INTO so VALUES " + ", ".join("(%d, %d, %d, 1)" % (k, k % 40 + 1, k) for k in range(i, i + 50)))
    check("many rows", a.q("SELECT count(*), sum((SELECT count(*) FROM so x WHERE x.id = o.id + 1)), max((SELECT u.name FROM su u WHERE u.id = o.user_id)) "
                           "FROM so o WHERE o.id >= 200"), [["2000", "1999", "user9"]])
    check("drop", [a.tagged("DROP TABLE " + t) for t in ("su", "so", "si")], ["DROP TABLE"] * 3)


def system_columns(a, b):
    """xmin and ctid."""
    a.q("CREATE TABLE sy (id int PRIMARY KEY, t text)")
    a.q("CREATE TABLE sz (id int PRIMARY KEY, xmin int)")
    now = lambda s: int(s.q("SELECT txid_snapshot()")[0][0])
    t0 = now(a)
    a.q("INSERT INTO sy VALUES (1, 'a'), (2, 'b'), (3, 'c')")
    t1 = now(a)
    check("one commit, one number", t1, t0 + 1)
    check("not in *", a.q("SELECT * FROM sy WHERE id = 1"), [["1", "a"]])
    rows = a.q("SELECT id, xmin, ctid FROM sy ORDER BY id")
    check("xmin", [r[1] for r in rows], [str(t1)] * 3)
    tids = [r[2] for r in rows]
    check("ctid", (len(set(tids)), all(re.fullmatch(r"\(\d+,\d+\)", t) for t in tids)), (3, True))
    check("types", a.q("SELECT pg_typeof(xmin), pg_typeof(ctid), pg_typeof(txid_snapshot()) FROM sy LIMIT 1"), [["bigint", "text", "bigint"]])
    a.q("UPDATE sy SET t = 'B' WHERE id = 2")
    t2 = now(a)
    check("update", a.q("SELECT id, xmin, ctid FROM sy ORDER BY id"), [["1", str(t1), tids[0]], ["2", str(t2), tids[1]], ["3", str(t1), tids[2]]])
    check("where, order, qualified", a.q("SELECT s.id FROM sy s WHERE s.xmin < %d AND s.ctid IS NOT NULL ORDER BY s.xmin, id DESC" % t2),
          [["3"], ["1"]])
    check("group", a.q("SELECT xmin, count(*) FROM sy GROUP BY xmin ORDER BY 1"), [[str(t1), "2"], [str(t2), "1"]])
    check("aggregate", a.q("SELECT max(xmin), min(ctid) IS NOT NULL FROM sy"), [[str(t2), "t"]])
    check("a longer row moves", (a.q("UPDATE sy SET t = '%s' WHERE id = 1" % ("x" * 500)), a.q("SELECT ctid <> '%s' FROM sy WHERE id = 1" % tids[0])), ([], [["t"]]))
    # A transaction has no number before it commits, and its rows no place.
    a.q("BEGIN")
    a.q("INSERT INTO sy VALUES (4, 'd')")
    a.q("UPDATE sy SET t = 'C' WHERE id = 3")
    check("own changes", a.q("SELECT id, xmin, ctid FROM sy WHERE id >= 3 ORDER BY id"), [["3", "0", None], ["4", "0", None]])
    check("for update", a.q("SELECT xmin, ctid FROM sy WHERE id = 3 FOR UPDATE"), [["0", None]])
    check("others", b.q("SELECT id, xmin, ctid FROM sy WHERE id >= 3"), [["3", str(t1), tids[2]]])
    a.q("COMMIT")
    t3 = now(a)
    check("committed", [r[:2] for r in b.q("SELECT id, xmin, ctid IS NULL FROM sy WHERE id >= 3 ORDER BY id")], [["3", str(t3)], ["4", str(t3)]])
    # An old version is not in the heap any more.
    b.q("BEGIN ISOLATION LEVEL REPEATABLE READ")
    check("snapshot", int(b.q("SELECT txid_snapshot()")[0][0]), t3)
    a.q("UPDATE sy SET t = 'BB' WHERE id = 2")
    a.q("DELETE FROM sy WHERE id = 4")
    check("old versions", b.q("SELECT id, xmin, ctid, txid_snapshot() FROM sy WHERE id IN (2, 3, 4) ORDER BY id"),
          [["2", str(t2), None, str(t3)], ["3", str(t3), b.q("SELECT ctid FROM sy WHERE id = 3")[0][0], str(t3)], ["4", str(t3), None, str(t3)]])
    b.q("COMMIT")
    check("new version", a.q("SELECT xmin, ctid FROM sy WHERE id = 2"), [[str(t3 + 1), tids[1]]])
    # Joins and subqueries.
    a.q("INSERT INTO sz VALUES (1, 7), (9, 8)")
    check("a column of that name", a.q("SELECT xmin, ctid IS NULL FROM sz ORDER BY id"), [["7", "f"], ["8", "f"]])
    check("ambiguous", a.q("SELECT ctid FROM sy, sz"), "42702")
    check("join", a.q("SELECT sy.id, sy.xmin = sz.xmin, sz.xmin, sz.ctid IS NULL FROM sy LEFT JOIN sz ON sz.id = sy.id WHERE sy.id <= 2 ORDER BY 1"),
          [["1", "f", "7", "f"], ["2", None, None, "t"]])
    check("left join", a.q("SELECT sz.id, sy.xmin, sy.ctid FROM sz LEFT JOIN sy ON sy.id = sz.id WHERE sz.id = 9"), [["9", None, None]])
    check("from outside", a.q("SELECT id FROM sy WHERE EXISTS (SELECT 1 FROM sz WHERE sz.id = sy.id AND sy.ctid IS NOT NULL AND sy.xmin > 0)"), [["1"]])
    check("update by it", (a.tagged("UPDATE sy SET t = 'q' WHERE xmin = %d" % t3), a.tagged("DELETE FROM sy WHERE ctid = '%s'" % tids[1])), ("UPDATE 1", "DELETE 1"))
    for sql, want in (("UPDATE sy SET ctid = '(0,0)'", "42703"), ("INSERT INTO sy (id, ctid) VALUES (8, 'x')", "42703"),
                      ("SELECT xmin", "42703"), ("SELECT txid_snapshot(1)", "42883"), ("SELECT xmin, count(*) FROM sy", "42803")):
        check(sql, a.q(sql), want)
    check("without a table", a.q("SELECT txid_snapshot() > 0"), [["t"]])
    check("drop", [a.tagged("DROP TABLE " + t) for t in ("sy", "sz")], ["DROP TABLE"] * 2)


TESTS = (expressions, types, tables, indexes, plans, groups, joins, subqueries, system_columns, long_rows, index_model, row_model, prepared, garbage)
