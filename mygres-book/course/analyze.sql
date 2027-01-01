-- 第 9、10 步用的语句：都合法，只用系统表里有的表和列。
-- 这里不写 SELECT *、不省略 INSERT 的列名、不把数字写在引号里，
-- 这样语义分析只往树上添东西，不改它的形状，check.sh 靠这一点核对。
SELECT name, age + 1 AS next, age * 2 twice FROM users WHERE name LIKE 'a%' OR age IS NULL ORDER BY age DESC, name LIMIT 10;
SELECT count(*), sum(age), min(lower(name)), max(ok) FROM users WHERE id BETWEEN 1 AND 100;
SELECT 1 + 2 * 3 - 4, -id * -age % 2, 'x' || name || lower('Y'), - - 1 FROM users;
SELECT id FROM users WHERE NOT id = 1 OR age < 2 AND age > -3;
SELECT id FROM users WHERE id IN (1, 2, 3) AND name NOT IN ('a') OR name NOT LIKE 'q' || 'r';
SELECT id FROM users WHERE id IS NOT NULL AND ok IS NULL = true AND NOT ok;
SELECT user_id, amount / 2, length(note), abs(amount) FROM orders WHERE note IS NULL OR amount >= 100 AND user_id <> 0;
SELECT 1, 'a', true, null;
INSERT INTO users (id, name, age, ok) VALUES (1, 'ann', 30, true), (2, upper('bob'), NULL, false);
INSERT INTO orders (note, id) VALUES ('it''s', 3);
UPDATE users SET age = age + 1, ok = NOT ok, name = name || '!' WHERE id IN (1, 2);
DELETE FROM users WHERE age < 18 OR age IS NULL;
DELETE FROM orders
