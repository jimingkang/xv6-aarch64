-- 第 12、13、14 步都会执行的语句：对每一行算 WHERE，再算各项。
-- 不在结果里放 boolean，不除以零：check.sh 拿 sqlite3 的结果来对照，
-- 这两处它和这里（以及 PostgreSQL）不一样。
SELECT id, name, age FROM users;
SELECT name, age + 1 FROM users WHERE age + 1 > 30;
SELECT id, age * 2 - 1, -age % 7, age / 4, abs(20 - age) FROM users WHERE age IS NOT NULL;
SELECT name || '!' || lower(name), upper(name), length(name) FROM users WHERE name LIKE '%a%';
SELECT id FROM users WHERE name LIKE '_o%' OR name NOT LIKE '%e%';
SELECT id FROM users WHERE age IS NULL OR ok IS NULL;
SELECT id FROM users WHERE ok;
SELECT id FROM users WHERE NOT ok;
SELECT id FROM users WHERE ok AND age > 26;
SELECT id FROM users WHERE ok OR age > 26;
SELECT id FROM users WHERE NOT (ok AND age > 26);
SELECT id FROM users WHERE NOT (ok OR age > 26);
-- 左边是 NULL 时不能跳过右边：NULL AND false 是 false，NULL OR true 是 true。
SELECT id FROM users WHERE NOT (ok AND age > 35);
SELECT id FROM users WHERE NOT (age > 26 AND ok);
SELECT id FROM users WHERE ok OR age < 35;
SELECT id FROM users WHERE age > 26 OR NOT ok;
SELECT id FROM users WHERE (ok OR age > 26) AND NOT (ok AND age > 26);
SELECT id FROM users WHERE age IS NULL OR age > 26 AND ok;
SELECT id FROM users WHERE id IN (2, 4, 6) AND name NOT IN ('bob');
SELECT id FROM users WHERE age BETWEEN 25 AND 30 AND id <> 3;
SELECT id FROM users WHERE id = '5' OR name = 'ann';
SELECT id, note FROM orders WHERE note IS NULL OR amount >= 100 AND user_id <> 1;
SELECT user_id, amount / 2, length(note) FROM orders WHERE amount % 100 = 0 OR note < 'c';
SELECT 1 + 2 * 3 - 4, 'x' || 'y', - - 1, null;
SELECT id FROM users WHERE null;
SELECT id FROM users WHERE id > 100;
