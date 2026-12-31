-- 第 6 步（手写）和第 8 步（Bison）读这个文件，输出必须一字不差。
SELECT * FROM users;
SELECT name, age + 1 AS next, age * 2 twice FROM users WHERE name LIKE 'a%' OR age IS NULL ORDER BY age DESC, name LIMIT 10;
SELECT count(*), sum(age), min(lower(name)) FROM users WHERE id BETWEEN 1 AND 100;
SELECT 1 + 2 * 3 - 4, -a * -b % 2, 'x' || 'y' || z, - - 1;
SELECT a FROM t WHERE NOT a = 1 OR b < 2 AND c > -3;
SELECT a FROM t WHERE NOT NOT a <> b AND (c OR d) = e;
SELECT a FROM t WHERE a = b = c OR NOT d AND e;
SELECT a FROM t WHERE x IN (1, 2, 3) AND y NOT IN (4) OR z NOT LIKE 'q' || 'r';
SELECT a FROM t WHERE x BETWEEN 1 + 1 AND 2 * 3 AND y NOT BETWEEN a AND b OR c;
SELECT a FROM t WHERE x IS NOT NULL AND y IS NULL = true AND NOT z IS NULL;
SELECT a FROM t WHERE a = b IN (1, 2) AND c < d BETWEEN 1 AND 2 AND e = f LIKE 'g';
SELECT a FROM t WHERE a + b IN (1) OR a || b LIKE c || d AND a * b BETWEEN c + d AND e - f;
SELECT a FROM t WHERE a <= b >= c <> d != e AND false OR null IS NULL;
SELECT "select", "From" f, f(), g(1, h(2), -3) FROM "table" ORDER BY 1 ASC;
INSERT INTO users VALUES (1, 'ann', 30, true), (2, 'bob', NULL, false);
INSERT INTO users (id, name) VALUES (3, 'it''s');
UPDATE users SET age = age + 1, ok = NOT ok WHERE id IN (1, 2);;
DELETE FROM users WHERE age < 18 OR age IS NULL;
DELETE FROM users
