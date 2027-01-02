-- 第 14 步才会执行的语句：分组、聚合函数、排序、取前几行。
-- 排序的键里不出现 NULL：NULL 排在前面还是后面，sqlite3 和这里
-- （以及 PostgreSQL）不一样。分了组的都写了 ORDER BY，因为组的先后没有规定。
SELECT count(*), count(age), sum(age), min(age), max(age), min(name), max(name) FROM users;
SELECT count(*), sum(age), max(name) FROM users WHERE id > 100;
SELECT count(*) + 1, sum(amount) / count(*), max(amount) - min(amount) FROM orders;
SELECT count(*), count(*), sum(amount + 1) FROM orders WHERE note IS NOT NULL;
SELECT age, count(*), max(name) FROM users WHERE age IS NOT NULL GROUP BY age ORDER BY age;
SELECT age, count(*), max(name) FROM users WHERE age IS NOT NULL GROUP BY age ORDER BY count(*) DESC, age LIMIT 2;
SELECT user_id, count(*), sum(amount), count(note) FROM orders GROUP BY user_id ORDER BY user_id;
SELECT user_id, sum(amount) FROM orders GROUP BY user_id ORDER BY sum(amount) DESC, user_id LIMIT 3;
SELECT user_id * 10 + 1, min(note) FROM orders GROUP BY user_id ORDER BY user_id DESC;
SELECT age / 10, count(*), sum(age) FROM users WHERE age > 0 GROUP BY age / 10 ORDER BY age / 10;
SELECT (age / 10) * 10, min(lower(name)) FROM users WHERE age > 0 GROUP BY age / 10, ok ORDER BY age / 10, min(lower(name));
SELECT length(name), count(*) FROM users GROUP BY length(name) ORDER BY count(*) DESC, length(name);
SELECT age FROM users WHERE age > 0 GROUP BY age ORDER BY age DESC;
SELECT age, count(*) FROM users WHERE id > 100 GROUP BY age ORDER BY age;
SELECT name, age FROM users WHERE age > 0 ORDER BY age DESC, name;
SELECT name FROM users ORDER BY length(name), name DESC LIMIT 4;
SELECT id, amount FROM orders ORDER BY amount % 100, id;
SELECT id FROM orders WHERE amount > 50 ORDER BY user_id DESC, amount LIMIT 3;
SELECT id FROM users LIMIT 2;
SELECT id FROM users LIMIT 0;
SELECT id FROM users ORDER BY id DESC LIMIT 1 + 1;
SELECT 1 + 1, 'a' ORDER BY 1 LIMIT 5;
