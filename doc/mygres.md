# mygres：按 PostgreSQL 架构写的小型数据库

`mygres` 是 xv6 上的教学数据库。它有多张表、SQL 解析器、共享内存、行锁、快照、磁盘 B-tree、WAL 和组提交，用 PostgreSQL 的网络协议，`psql` 之类的客户端可以直接连。它不是完整的 PostgreSQL，做不到的写法会报错，不会猜着执行。

## 代码结构

目录和 PostgreSQL 的 `src/backend` 一一对应，都在 `user/mygres/` 下：

| 目录 | 文件 | 作用 | PostgreSQL 中的对应 |
|---|---|---|---|
| `postmaster/` | `postmaster.c` | 启动、监视、重启所有服务进程 | `postmaster/postmaster.c` |
| | `checkpointer.c` | 检查点进程、定时器进程 | `postmaster/checkpointer.c` |
| | `listener.c` | 监听 TCP 5432，每个连接 fork 一个 backend | `postmaster.c` 的 `ServerLoop` |
| `libpq/` | `pqcomm.c` | 消息收发和缓冲 | `libpq/pqcomm.c` |
| | `auth.c` | SCRAM-SHA-256 登录 | `libpq/auth-scram.c` |
| `tcop/` | `postgres.c` | 收查询，调解析器和执行器，管事务状态 | `tcop/postgres.c` |
| `parser/` | `scan.c` | 词法：文本 → 记号 | `parser/scan.l` |
| | `gram.c` | 语法：记号 → 语句 | `parser/gram.y` |
| | `analyze.c` | 语义：找到表、列、函数，定类型 | `parser/analyze.c` |
| `optimizer/` | `planner.c` | 优化：选索引和范围，搭计划树；`EXPLAIN` 的输出 | `optimizer/plan/planner.c` |
| `executor/` | `executor.c` | 执行计划：每个节点向下面的节点一行一行地要 | `executor/` |
| | `expr.c` | 表达式求值 | `executor/execExpr*.c` |
| `catalog/` | `catalog.c` | 系统表 `pg_class`、`pg_attribute`、`pg_index` | `catalog/` |
| `access/` | `heap.c` | 按快照读行、锁行、改行 | `access/heap/` |
| | `nbtree.c` | B-tree | `access/nbtree/` |
| | `index.c` | 二级索引：值变成键、唯一检查、建索引 | `access/index/`、`catalog/index.c` |
| | `xact.c` | 事务开始、提交、放弃 | `access/transam/xact.c` |
| | `xlog.c` | WAL、组提交、检查点、恢复 | `access/transam/xlog.c` |
| | `upgrade.c` | 转换旧版数据库 | `pg_upgrade` |
| | `kv.c` | 命令行对 `kv` 表的读写 | 无 |
| `replication/` | `raft.c` | Raft 的规则：选主、日志比对、多数提交 | 无（PostgreSQL 的流复制不选主） |
| | `cluster.c` | 集群：节点之间的连接、备机写日志、上任和让位 | `replication/walsender.c`、`walreceiver.c` |
| `storage/` | `shmem.c` | 建共享内存 | `storage/ipc/ipci.c` |
| | `procarray.c` | 快照和旧版本 | `storage/ipc/procarray.c` |
| | `lock.c` | 行锁、死锁检测 | `storage/lmgr/` |
| | `ipc.c` | 本机命令行和服务之间的通道 | 无（PostgreSQL 用 Unix 套接字） |
| `utils/` | `error.c`、`memory.c`、`value.c`、`numeric.c`、`datetime.c`、`float.c`、`trace.c` | 错误、语句内存、各种类型的值、运行日志 | `utils/` |
| `bin/` | `mygres.c`、`mygresd.c` | 命令行、服务入口 | `src/bin` |

`mygres.h` 放磁盘和共享内存里的结构，`nodes.h` 放解析器和执行器用的结构，`raft.h` 是 Raft 规则的接口。

### 与 mini_pg 的关系

分层、系统表、行锁表，以及 `PageHeader`、`Slot`、`DataType`、`ColumnDef` 这些数据结构参考了 [mini_pg](https://github.com/jimingkang/mini_pg)。主要差别：

| | mini_pg | mygres |
|---|---|---|
| 数据、锁、事务状态 | 在单个进程的私有内存里 | 全部在共享内存里，所有 backend 看到同一份 |
| 解析器 | 返回写死的结果，不看 SQL 内容 | 真正解析，错误带位置 |
| 旧版本 | 每行带 `xmin`/`xmax`，旧行留在表里 | 每行带 `xmin`，旧行移到共享内存的 undo 环 |
| 类型 | INT4、FLOAT、BOOL、TEXT、DATE | 16 种，编号和名字与 PostgreSQL 相同 |

## 进程和共享内存

```text
/bin/mygresd 4
   │ exec /bin/mygres server 4
   ▼
postmaster ── mmap(MAP_SHARED | MAP_ANONYMOUS)，然后 fork：
   ├─ worker 0..3     执行本机命令行的请求
   ├─ checkpointer    唯一写 main.db 和索引文件的进程
   ├─ timer           每 300 秒请求一次检查点
   ├─ listener        accept，每个连接 fork 一个 monitor，monitor 再 fork backend
   └─ reaper          postmaster 被杀时清理其余进程
```

共享内存约 14 MB：全部的数据页、B-tree 页、WAL 缓冲、每个 backend 未提交的改动（同时就是行锁）、undo 环、系统表缓存。它没有文件名，只由 fork 继承。一把自旋锁保护它，持锁时不做文件读写。

**自动重启**：任何一个服务进程意外死亡，共享内存都可能停在改了一半的状态。postmaster 会停掉其余进程，丢弃这块内存，从磁盘恢复，再重新启动。已提交的数据不丢，客户端的连接会断开。连续 5 次在 5 秒内又死掉（例如端口被占用），或者恢复失败，就放弃并退出。

## 使用

```sh
/bin/mygres init          # 清空并新建数据库
/bin/mygresd 4 &
/bin/mygres status
/bin/mygres put 10 -1000  # 表 kv 的快捷命令：有则改、无则加
/bin/mygres get 10
/bin/mygres shell
/bin/mygres check         # 检查内存、索引和磁盘是否一致
/bin/mygres passwd root   # 设置密码，从标准输入读
/bin/mygres trace on      # 打开运行日志，off 关闭
/bin/mygres cluster       # 集群里这台机器的角色和日志位置
```

几台机器可以组成一个集群：各存一份数据，一台是主机，一条事务等多数机器把日志写到卡上才算
提交，主机坏了自动另选。分布式存储和分布式计算的原理、集群的配置方法和限制见
[mygres_distributed.md](mygres_distributed.md)。
没有配置集群时，mygres 是单机数据库，下面的说明不变。

```sh
psql "host=<rpi-ip> port=5432 user=root dbname=mygres sslmode=disable"
```

### 登录

`mygres passwd 用户名` 之后，所有 SQL 连接都要登录；一个用户都没有时不需要登录。`mygres dropuser 用户名` 删除用户。改动对新连接马上生效，不用重启。

登录用 SCRAM-SHA-256：密码不经过网络，`pg_auth` 里也只有盐和派生的密钥。用户不存在和密码错误的回复相同（`28P01`）。文件读不出来时拒绝所有人。连接本身没有加密（没有 TLS），本机命令行不需要密码。

### 运行日志

打开后，一条 SQL 从执行到提交经过的每个函数都打印一行：哪个进程、哪个函数、改了什么数据。开关对整个服务器有效，马上生效：

- 命令行：`mygres trace on`、`mygres trace off`
- psql：`SET trace = on`、`SET trace = off`

`UPDATE users SET age = age + 1 WHERE id = 1` 的日志（QEMU 中的真实输出）：

```
[backend 4]     simple_query              UPDATE users SET age = age + 1 WHERE id = 1
[backend 4]       heap_scan_some          users: 1 rows from pages[], visible up to tx 2
[backend 4]       heap_lock               lock users id=1: new entry staged[4].ops[0]
[backend 4]       heap_lock               row now: users (1, ann, 30, t), xmin=2
[backend 4]       heap_change             staged[4].ops[0] = PUT users (1, ann, 31, t); pages[] unchanged
[backend 4]       tx_commit               1 entries in staged[4], db_txid=2, durable_txid=2
[backend 4]         build_record          log record for tx 3: 1 changes, 112 bytes
[backend 4]         wal_queue             LSN 608..720: copied to wal_buf[0] at 0
[backend 4]           apply_record        put users (1, ann, 31, t)
[backend 4]           apply_record        undo[] keeps users (1, ann, 30, t) for snapshots before tx 3
[backend 4]             change_page       page 0 slot 5: row at offset 3744, 43 bytes; page LSN 432 -> 608
[backend 4]           apply_record        db_txid 2 -> 3, rows 7 -> 7
[backend 4]         lock_release_all      staged[4] emptied: 1 entries, which were the row locks
[backend 4]         wait_durable          tx 3 > durable_txid 2: not on the card yet
[backend 4]           flush_group         write wal_buf[0], 112 bytes, up to tx 3; new commits use wal_buf[1]
[backend 4]             append_wal        pwrite(main.wal, 112 bytes, offset 608), then fsync
[backend 4]             append_wal        on the card after 32083 us
[backend 4]           flush_group         durable_txid 2 -> 3, main.wal has 720 bytes
[backend 4]       tx_commit               tx 3 is committed: a power cut cannot undo it
[backend 4]     send_tag                  answer: UPDATE 1
```

检查点的日志：

```
[checkpointer]    run_checkpoint          start: checkpoint_lsn=0, next_lsn=944, up to tx 5
[checkpointer]    run_checkpoint          dirty page 0 copied, page LSN 832
[checkpointer]    run_checkpoint          new commits go to main.wal.1; now write without the lock
[checkpointer]      write_checkpoint      pwrite(main.db, page 0, offset 4096)
[checkpointer]      write_checkpoint      fsync; next the changed pages of main.idx.1
[checkpointer]      write_checkpoint      header of main.db on the card: checkpoint_lsn=944, tx 5
[checkpointer]    run_checkpoint          checkpoint_lsn 0 -> 944: older log is not needed
[checkpointer]      truncate_wal          ftruncate(main.wal, 0) and fsync: done
```

- 缩进表示调用的层次。`simple_query` 是收到的 SQL，`send_tag` 是给客户端的回复。
- `heap_change` 只写进自己的暂存区；到 `apply_record` 才改内存里的页；到 `append_wal` 写完，事务才算提交。
- 没有改动的事务不写日志记录，所以 `SELECT` 只有 `heap_scan_some` 一行。
- 日志默认打在控制台上。要存成文件：`mygresd 4 > /mygres.log &`，再用 `cat /mygres.log` 看。文件会一直变大，看完就关掉。
- 打开时提交会变慢（串口慢），测速度时要关掉。服务器重启后回到关闭。
- 数据会原样出现在日志里，长的行只显示前面一部分。
- 代码在 `utils/trace.c`。持有共享内存的锁时，日志只放进本进程的缓冲区，放锁以后才打印。

## 用 VS Code 调试

运行和调试面板里选 **Debug mygres commit (QEMU)**，按 F5。它编译、启动 QEMU，同时加载内核和 mygres 的符号，并在 `tx_commit()` 设好断点。然后在 xv6 的终端里登录（root / xv6），输入：

```sh
mygres init              # 每次启动都是新的镜像，要重新初始化
taskset 1 mygresd 4 &
mygres put 10 1
```

最后一条命令提交一个事务，VS Code 就停在 `tx_commit()`。可以在 mygres 和内核的源码里继续点断点。在调试控制台输入 `-exec txstate`，显示这个事务和日志的状态。值得停的地方：

| 位置 | 这时 |
|---|---|
| `xact.c` 第 237 行 | 日志记录已经做好，内存里的页还没有改 |
| `xact.c` 第 246 行 | 页已经改了，`db_txid` 变了，`durable_txid` 还没变：断电会丢 |
| `xlog.c` 的 `append_wal()` 里的 `pwrite()` | 把日志写进 `main.wal` |
| 内核的 `xj_commit()`、`sdflush()` | 文件系统日志提交、清空卡的缓存 |
| `xact.c` 第 249 行 | `durable_txid` 追上了：断电也不会丢 |

- `taskset 1` 让 mygres 只用 CPU 0。gdb 单步跟的是 CPU，进程睡眠后换了 CPU，单步就停不下来。
- xv6 的程序都装在地址 0，同一个地址在别的进程里是别的代码。`tools/mygres/gdb.py` 给用户态断点加了条件，只在 mygres 进程里停。
- 代码用 `-Os` 编译，单步会跳来跳去，有的变量显示 `<optimized out>`。

## SQL

```sql
CREATE TABLE users (id integer PRIMARY KEY, name text NOT NULL, age int, ok boolean);
CREATE TABLE orders (id bigint PRIMARY KEY, code varchar(20) UNIQUE, price numeric(10,2), day date);
CREATE INDEX ON users (age);
EXPLAIN SELECT * FROM users WHERE age = 31;
INSERT INTO users VALUES (1, 'ann', 30, true), (2, 'bob', NULL, false);
SELECT name, age + 1 AS next FROM users WHERE name LIKE 'a%' OR age IS NULL ORDER BY age DESC LIMIT 10;
SELECT count(*), sum(age), min(name) FROM users WHERE id BETWEEN 1 AND 100;
UPDATE users SET age = age + 1 WHERE id IN (1, 2);
SELECT * FROM users WHERE id = 1 FOR UPDATE;
DROP TABLE users;
```

| | 支持 |
|---|---|
| 类型 | `boolean`、`smallint`、`integer`、`bigint`、`real`、`double precision`、`numeric(p,s)`、`text`、`varchar(n)`、`char(n)`、`bytea`、`uuid`、`date`、`time`、`timestamp`、`timestamptz` |
| 约束 | `NOT NULL`；`UNIQUE`；`PRIMARY KEY`，只能是一个整数列 |
| 索引 | `CREATE [UNIQUE] INDEX`、`DROP INDEX`；任意类型的单列，每列最多一个 |
| 运算 | `+ - * / %`、比较、`AND OR NOT`、`IS NULL`、`IN`、`BETWEEN`、`LIKE`、`\|\|`、`::类型`、`CAST` |
| 函数 | `count sum avg min max`、`length octet_length lower upper round`、`pg_typeof gen_random_uuid`、`version current_database current_schema pg_backend_pid set_config`、`txid_snapshot` |
| 语句 | 上面这些，加上 `EXPLAIN BEGIN COMMIT ROLLBACK SAVEPOINT RELEASE SET SHOW` |
| 协议 | 简单查询（一次可发多条）、扩展查询、命名的预备语句、文本和二进制的参数与结果 |

- 整数运算溢出、除以零、类型不符都报错，SQLSTATE 和 PostgreSQL 一致。`NULL` 按三值逻辑处理。
- 主键或有索引的列上的条件（`=`、`<`、`BETWEEN`、`IN` 等）变成 B-tree 上的几段范围，只读这几段；其他条件逐行检查。`列 IS NULL` 也能用索引：NULL 的行在索引里另有一段，`age = 31 OR age IS NULL` 两处都读。`IS NOT NULL` 用不上。`id IN (1, 1000)` 是两次点查，不是 1 到 1000 的一整段；最多 40 段，再多就合成一段。没有统计信息，按条件的形状选择。
- 语句先变成一棵计划树（`Limit`、`LockRows`、`Sort`、`Aggregate`/`HashAggregate`、`Nested Loop`、`Seq Scan`/`Index Scan`、`Result`、`Update`/`Delete`），再执行；`EXPLAIN` 每个节点显示一行，格式同 PostgreSQL，没有代价和行数：

  ```text
  EXPLAIN SELECT * FROM users WHERE age > 60 ORDER BY name LIMIT 5;
   Limit
     ->  Sort
           ->  Index Scan using users_age_idx on users
  ```

- `GROUP BY`（最多 8 项，可以是表达式、输出列的序号或别名）、`HAVING` 和 `SELECT DISTINCT` 用哈希表分组：每一行按分组项的值进入自己的组，每组输出一行，顺序是各组第一次出现的顺序。`SELECT` 列表里只能用分组项和聚合函数，否则报 `42803`。
- `FROM` 里最多 4 张表，可以起别名：`a JOIN b ON …`、`LEFT JOIN`、`CROSS JOIN` 和逗号。表按 `FROM` 里写的顺序连接，方法只有嵌套循环：对外层的每一行，内层的扫描重新开始，索引范围用连接条件和外层这一行重新算。所以连接条件落在内层表的主键或索引上才快，否则是两表行数的乘积；没有哈希连接和归并连接，也不会调换表的顺序。`WHERE` 按 `AND` 拆开，每个条件在它用到的表都到齐的那个节点检查。

  ```text
  EXPLAIN SELECT u.name, count(*) FROM users u JOIN orders o ON o.user_id = u.id GROUP BY u.name;
   HashAggregate
     ->  Nested Loop
           ->  Seq Scan on users
           ->  Index Scan using orders_user_id_idx on orders
  ```

- 子查询可以出现在表达式里：`(SELECT …)` 取一个值，`x [NOT] IN (SELECT …)`，`[NOT] EXISTS (SELECT …)`；最多嵌套两层，每个查询里最多 8 个。子查询里找不到的列名到外层查询里找。没有用到外层列的子查询在语句开始前算一次（`EXPLAIN` 里的 `InitPlan`），结果也可以用来走索引；用到外层列的对外层每一行重新计划、重新执行（`SubPlan`），用完的内存立刻归还。`IN (SELECT …)` 不会变成连接，是逐个比较。`UPDATE`/`DELETE`/`INSERT` 里读被修改的那张表的子查询必须是只算一次的那种，这样它看不到语句自己的修改。
- 每张表都有两个系统列，`SELECT *` 不包含它们，要写出名字：`xmin` 是写入这个版本的事务号，`ctid` 是这个版本在堆里的位置 `(页,槽)`，槽从 0 数起。事务号在提交时才分配，所以事务自己还没提交的行 `xmin` 是 0、`ctid` 是 `NULL`；可重复读的快照读到的旧版本在 undo 环里，不在堆里，`ctid` 也是 `NULL`。`txid_snapshot()` 返回这条语句能看到的最新事务号。和 PostgreSQL 不同，没有 `txid_current()`：事务在提交之前没有号。`UPDATE` 后的行不比原来长就留在原地，`ctid` 不变。

  ```text
  SELECT id, xmin, ctid FROM users;
   id | xmin | ctid
    1 |    3 | (0,5)
    2 |    2 | (0,6)
  ```

- 行总是按主键的顺序读出，所以 `ORDER BY 主键` 不排序。`LIMIT` 和扫描之间没有排序或聚合时，表是分段读的（64 行、256 行……），够数就停；走二级索引时仍然一次读完。
- 和 PostgreSQL 一样，`FOR UPDATE` 在 `OFFSET` 之前：被 `OFFSET` 跳过的行也会加锁。
- 不支持：RIGHT/FULL JOIN、`JOIN … USING`、`FROM` 里的子查询、UNION、`DISTINCT ON`、带连接的 `FOR UPDATE`/`UPDATE`/`DELETE`、分组查询的输出列里引用外层列的子查询、CASE、DEFAULT、外键、ALTER TABLE、多列索引、表达式索引、RETURNING，也没有 `now()`、`interval`、`json` 和数组。用到时报错。
- `CREATE` 和 `DROP`（表和索引）单独提交，不能放在 `BEGIN` 里。

事务中任何一条语句出错，改动和锁立即放弃，之后的语句都返回 `25P02`，直到 `ROLLBACK`；这时 `COMMIT` 也只会回滚。

`SAVEPOINT 名字` 记下事务此刻的改动和行锁，`ROLLBACK TO [SAVEPOINT] 名字` 回到那时：之后的改动撤销，之后加的锁放开，保存点本身留着，可以再回去。`RELEASE [SAVEPOINT] 名字` 只是忘掉这个保存点和它之后的保存点，改动不动。一个事务同时最多 8 个保存点，可以重名，用的是最新的那个。有保存点时，出错只放弃最新的保存点之后的改动和锁，更早的都留着；这时 `ROLLBACK TO` 让事务可以继续，是出错之后除了 `COMMIT`/`ROLLBACK` 唯一能执行的语句。快照不受影响：可重复读的事务回到保存点后看到的仍是原来的快照。

实现上，保存点是后端私有内存里的一份 `staged[]` 条目的副本（事务的全部改动和锁都在那里），`ROLLBACK TO` 把副本拷回去。PostgreSQL 的改动已经写进了表，要给保存点之后的工作另发一个事务号（子事务）才能区分；mygres 没有子事务。

### 语法分析：递归下降和 LL(1)

SQL 文本分三步变成可以执行的结构，都在 `user/mygres/parser/`：

| 步骤 | 文件 | 做什么 |
|---|---|---|
| 词法 | `scan.c` | 字符变成记号：名字、数字、字符串、符号。不认识关键字 |
| 语法 | `gram.c` | 记号变成 `struct statement` 和表达式树。不查系统表 |
| 语义 | `analyze.c` | 查系统表，名字变成编号，确定类型 |

语法分析是手写的递归下降：每种语法成分一个 `parse_...()` 函数，函数看当前的记号 `sc->token` 决定走哪条路。PostgreSQL 用 Bison 生成 LALR(1) 分析器，有显式的分析表和状态栈；mygres 的代码里两样都没有，但它做的事情就是编译原理里的 LL(1) 分析（从左到右读，构造最左推导，往前看 1 个记号）。下面按教科书的方式把表和栈画出来，再对照代码。

**文法。** 以 `UPDATE users SET age = age + 1 WHERE id = 1` 这类语句为例，表达式先当作一个记号 `expr`，`$` 是输入的结束：

```text
(1) stmt  → UPDATE name SET sets where
(2) sets  → set more
(3) more  → , set more
(4) more  → ε
(5) set   → name = expr
(6) where → WHERE expr
(7) where → ε
```

小写的是非终结符，还要继续展开；其余是终结符，就是记号；ε 表示什么都没有。`more` 和 `where` 各有两条规则，分析的全部难处是决定用哪一条。

**FIRST 和 FOLLOW。** FIRST(α) 是 α 能展开出的记号串的第一个记号的集合，α 能展开成空时还包含 ε。FOLLOW(A) 是能紧跟在 A 后面的记号的集合，只有会展开成空的非终结符用得上它：A 消失了，下一个记号就是原来跟在 A 后面的那个。两者都是反复套用规则直到集合不再变大：

- FIRST：规则 `A → X1 X2 … Xn` 把 FIRST(X1) 里除 ε 外的记号加进 FIRST(A)；X1 能展开成空时再加 FIRST(X2) 的，依此类推；全都能展开成空，ε 也加进去。
- FOLLOW：`$` 属于开始符号的 FOLLOW；规则 `B → α A β` 把 FIRST(β) 里除 ε 外的记号加进 FOLLOW(A)；β 不存在或能展开成空时，再把 FOLLOW(B) 加进 FOLLOW(A)。

| 非终结符 | FIRST | FOLLOW |
|---|---|---|
| stmt | `UPDATE` | `$` |
| sets | `name` | `WHERE` `$` |
| more | `,` ε | `WHERE` `$` |
| set | `name` | `,` `WHERE` `$` |
| where | `WHERE` ε | `$` |

**分析表。** 行是非终结符，列是记号，格子里是规则编号。对规则 `A → α`：FIRST(α) 里的每个记号 a，填进 M[A, a]；α 能展开成空时，再对 FOLLOW(A) 里的每个记号 b 填进 M[A, b]。空格子是语法错误。

| | `UPDATE` | `name` | `SET` | `=` | `,` | `WHERE` | `$` |
|---|---|---|---|---|---|---|---|
| stmt | 1 | | | | | | |
| sets | | 2 | | | | | |
| more | | | | | 3 | 4 | 4 |
| set | | 5 | | | | | |
| where | | | | | | 6 | 7 |

每个格子最多一条规则，文法就是 LL(1) 的。等价的说法：同一个非终结符的两条规则 `A → α` 和 `A → β`，FIRST(α) 和 FIRST(β) 没有相同的记号；β 能展开成空时，FIRST(α) 和 FOLLOW(A) 也没有相同的记号。

**下推自动机。** 分析器只有一个栈，放“还要在输入里见到的东西”，开始时是 `stmt $`。每一步看栈顶 X 和当前记号 a：

- X 是非终结符：查 M[X, a]，弹出 X，把规则右边倒着压进去（展开）；格子是空的，报错。
- X 是终结符：必须等于 a，弹出 X，输入前进一个记号（匹配）；不相等，报错。
- X 和 a 都是 `$`：接受。

这是只有一个状态的下推自动机，记忆全在栈里。一般的下推自动机展开时要猜用哪条规则，分析表把猜变成了查，所以它是确定的，时间和输入长度成正比。栈顶在左：

```text
步  栈                              剩下的输入                                动作
 1  stmt $                          UPDATE name SET name = expr WHERE expr $  展开，规则 1
 2  UPDATE name SET sets where $    UPDATE name SET name = expr WHERE expr $  匹配
 3  name SET sets where $           name SET name = expr WHERE expr $         匹配，表名
 4  SET sets where $                SET name = expr WHERE expr $              匹配
 5  sets where $                    name = expr WHERE expr $                  展开，规则 2
 6  set more where $                name = expr WHERE expr $                  展开，规则 5
 7  name = expr more where $        name = expr WHERE expr $                  匹配，列名
 8  = expr more where $             = expr WHERE expr $                       匹配
 9  expr more where $               expr WHERE expr $                         匹配
10  more where $                    WHERE expr $                              展开，规则 4
11  where $                         WHERE expr $                              展开，规则 6
12  WHERE expr $                    WHERE expr $                              匹配
13  expr $                          expr $                                    匹配
14  $                               $                                         接受
```

第 10 步：栈顶是 `more`，当前记号 `WHERE` 不在 FIRST(more) 里而在 FOLLOW(more) 里，所以选规则 4，`more` 消失，`WHERE` 留给栈里的下一个符号。用过的规则依次是 1、2、5、4、6，正是一个最左推导。

**表和栈在代码的什么地方。**

| 表驱动的 LL(1) | `gram.c` |
|---|---|
| 表的一行（一个非终结符） | 一个 `parse_...()` 函数 |
| 表的一列（当前记号） | `sc->token` |
| 查表 | `is_word()`、`is_symbol()` 组成的 `if` |
| 匹配终结符 | `expect_word()`、`expect_symbol()` |
| 展开非终结符 | 调用它的函数 |
| 栈里的符号 | 调用栈上各个函数还没执行的那部分代码 |
| 弹出一个非终结符 | 函数返回 |
| 空的格子 | `syntax_error()` |

- 规则 1 是 `parse_update()` 的函数体；开头的 `UPDATE` 已经在 `parse_command()` 里匹配掉，那里的一串 `accept_word()` 就是 stmt 这一行的全部格子。
- 规则 2、3、4 合成一个 `do … while(accept_symbol(sc, ','))`：规则 3 以 `more` 自己结尾，这种递归可以写成循环，看不到逗号就退出，退出就是规则 4。
- 规则 6、7 是 `parse_where()` 的第一句：没有 `WHERE` 就返回。
- 栈借用了 C 的调用栈，而 xv6 的用户栈只有 16 KiB，所以嵌套有上限（`MAX_DEPTH`），超过报 `54001`。

和表驱动有一处不同：循环不检查 FOLLOW，只要不是逗号就退出。`UPDATE users SET age = 1 FROM t` 里的 `FROM` 被循环和 `parse_where()` 放过，最后由 `parse_statement()` 发现语句后面既不是分号也不是结束才报错。中间没有读掉记号，所以报告的位置仍是 `FROM`。

**左递归和表达式。** 表达式最自然的文法是左递归的，`E` 出现在自己右边的最左端：

```text
E → E + T | T        T → T * F | F        F → num | ( E )
```

它不是 LL(1) 的：`E → E + T` 和 `E → T` 的 FIRST 相同。写成函数就是 `parse_E()` 一上来调用 `parse_E()`，没有读任何记号，永远不结束。标准的改法是“先读一项，再读零个或多个（运算符，项）”：

```text
(1) E  → T E'          (4) T  → F T'          (7) F → num
(2) E' → + T E'        (5) T' → * F T'        (8) F → ( E )
(3) E' → ε             (6) T' → ε
```

| | FIRST | FOLLOW | `num` | `+` | `*` | `(` | `)` | `$` |
|---|---|---|---|---|---|---|---|---|
| E | `num` `(` | `)` `$` | 1 | | | 1 | | |
| E' | `+` ε | `)` `$` | | 2 | | | 3 | 3 |
| T | `num` `(` | `+` `)` `$` | 4 | | | 4 | | |
| T' | `*` ε | `+` `)` `$` | | 6 | 5 | | 6 | 6 |
| F | `num` `(` | `+` `*` `)` `$` | 7 | | | 8 | | |

T' 那一行就是优先级的来源：正在读乘法一级时看到 `+`，选规则 6，T' 消失，`+` 留给外面的 E'。

E' 和前面的 `more` 是同一种形状，写成代码也是循环，于是每一级优先级是一个“读一项，然后循环”的函数，十级就是十个。`parse_expr(sc, level, nesting)` 把它们合成一个（优先级爬升）：`level` 说明现在相当于哪一级的函数，循环里的 `found < level` 就是那些填着 ε 规则的格子，“这个运算符比我弱，留给外层”；右边用 `parse_expr(found + 1)` 读。改写后的文法树向右歪，`1 - 2 - 3` 照着树算会得到 `1 - (2 - 3)`；循环里每次把已有的结果作为左边合成新节点（`left = binary(op, left, right)`），把树扳回左结合。

**只看一个记号不够的地方。**

- 保留字。`SELECT age years FROM users` 里别名前的 `AS` 可以省略。别名可有可无，按 LL(1) 的第二个条件，能当别名的记号不能和跟在后面的记号相同，所以 `from` 不能当名字。`is_reserved()` 里的词大多是这样来的；带引号的 `"from"` 是另一种记号，可以当名字。
- 多看一个字符。`parse_primary()` 有三处用 `skip_blanks(sc->next)` 看下一个记号的第一个字符：`exists (`、`cast (`，以及名字后面紧跟单引号的带类型常量 `date '2026-12-24'`。严格地说这三处是 LL(2)。
- 公共的开头。左括号后面可以是子查询或普通表达式，两条规则的 FIRST 相同。办法是提取左因子：先读掉左括号，再看下一个记号是不是 `SELECT`。

## 事务

### 行锁

`UPDATE`、`DELETE`、`INSERT` 和 `SELECT ... FOR UPDATE` 会锁住涉及的行，以及加入或去掉的唯一值，直到事务结束。后来的写者睡眠等待；读者从不等待。

等到锁以后，用最新的行重新检查 `WHERE`，再计算新值，所以几个会话同时 `value = value + 1` 不会丢更新。互相等待形成环时，最后加入的那个收到 `40P01`，其他的继续。

锁就是共享内存里 `staged[]` 的一条记录，记录同时保存改后的行。它不写 WAL，断电后自然消失。

### 快照和旧版本

提交改掉一行时，旧的行放进 undo 环。快照只是一个事务号：看当前行时，如果它比快照新，就到 undo 环里找旧版本。不需要复制整张表。环的大小是 512 KiB；太旧的快照读不到时报 `72000`，不会给出错误的结果。

| 隔离级别 | 读到什么 | 遇到别人已提交的改动 |
|---|---|---|
| `READ UNCOMMITTED` | 最新的行，加上所有会话未提交的改动 | 用最新的行继续 |
| `READ COMMITTED`（默认） | 每条语句开始时已提交的行 | 用最新的行继续 |
| `REPEATABLE READ` | 第一条查询时的快照 | 要改的行变过：`40001` |
| `SERIALIZABLE` | 同上 | 再加上提交时检查读过的范围：`40001` |

收到 `40001` 后，客户端应从 `BEGIN` 重做整个事务。`SERIALIZABLE` 最多分别记 32 段读过的范围，再多就把任何改动都当作冲突。通过二级索引读时，记的是整张表。

和 PostgreSQL 不同：这里的 `READ UNCOMMITTED` 真的能读到未提交的数据，PostgreSQL 会按 `READ COMMITTED` 处理。写语句除外，它们总是等已提交的行。

## 存储

数据目录是 `/var/lib/mygres/data`，格式版本 5：

| 文件 | 内容 |
|---|---|
| `main.db` | 一页文件头，加上 1024 个 4 KiB 的数据页，所有表共用 |
| `main.idx.0`、`main.idx.1` | B-tree 的两份副本，轮流写 |
| `main.wal`、`main.wal.1` | 只追加的日志，两段轮流用 |
| `pg_auth` | 登录用户 |

数据页的布局和 PostgreSQL 相同：页头，然后是槽（每行的偏移和长度），行从页尾往前放。行的长度不固定：28 字节行头、NULL 位图、紧挨着的各列。更新后放不下时，行搬到别处，索引跟着改。

所有索引共用一棵 B-tree，键是（表号，列，值，行的键）。第 0 列给出每一行的位置，没有主键的表用内部行号；其他列是二级索引。值只取 8 字节，较长的文本取前缀，取出行之后再核对完整的条件。

二级索引的条目里也有行的位置，取行时不用再查第 0 列；行搬家时（更新后变长，原处放不下），它在各个索引里的条目跟着改。某一列是 NULL 的行也有条目，放在单独的一段（列号加 32），不和值混在一起。

叶子从左到右连成一条链。扫描从根走到第一个条目，之后顺着叶子读，不再经过上层。扫描每读 128 个条目放开一次共享锁，放开前记住下一个键，再拿到锁时用它重新从根定位，所以别人在这期间的插入、分裂、删除不会让它读错。`SHOW index_descents` 是启动以来从根往下走的次数（`mygres stats` 里的 `descents`）：3000 行的表全部读一遍是 35 次，以前每个条目一次。

二级索引不写日志，恢复之后从行重建。每个检查点写另一份索引副本，写完后文件头记下它对应的 LSN；启动时只用和 `main.db` 文件头一致的那份，都不一致就从行重建。写副本前先把它的旧文件头作废，否则断电后会出现“旧头加新页”的混合。

### 提交

```text
backend（持共享锁）                      leader（不持锁）
  生成日志记录，分配事务号和 LSN
  放进共享 WAL 缓冲，更新内存中的行和索引
  没有人在写盘？── 是 ─► 自己当 leader ─► pwrite 整个缓冲，fsync   ← 提交点
        │ 否                            唤醒整组
        ▼
  睡眠，落盘后才回复客户端
```

一次 `fsync` 可以覆盖多个事务。结果依赖还没落盘的事务时，要等它落盘才回复，所以客户端不会读到断电后又消失的值。

写日志失败时整组返回失败，内存从磁盘重新加载；加载前开始的事务收到 `40001`。

### 检查点

日志段达到 64 KiB，或者距上次 300 秒且有改动，或者执行 `mygres checkpoint` 时：

1. 持锁复制脏页，记下 LSN，新记录改写另一段。
2. 旧段剩余的记录落盘。
3. 写脏的行页，fsync；写索引副本，fsync。
4. 写 `main.db` 文件头，fsync。它在一个扇区内，是原子的。
5. 清空旧日志段。

任何一步之间断电，都从旧的 LSN 重放日志。重放写入的是最终的行，重复做也没关系。日志末尾不完整的记录丢弃；中间损坏、LSN 不连续或读出错时拒绝启动，保留文件。

### 从旧版本升级

首次启动时，如果没有新数据库而有旧的 `/var/lib/mygres/main.db`（版本 1 到 3）或 `/var/lib/mygres/base`（版本 4），会自动转换到 `data/`，包括日志里还没写回的提交。旧文件只读不改，确认无误后可以手工删除。键现在是有符号整数，大于 2147483647 的旧键不能转换，会报错并停下。

索引文件的格式变过（叶子有了链接，条目带上了行的位置）。旧格式的 `main.idx.0`、`main.idx.1` 启动时不被接受，索引从行重建，`main.db` 不受影响。

## 测试

```sh
tools/mygres/run.sh                    # 开发机：隔离、锁、SQL、杀进程、登录；Raft 模拟；三节点集群
tools/mygres/test.py <rpi-ip> 5432     # 连到 xv6，只跑 SQL 部分，会改写 kv 表
tools/powercut/run.sh                  # 在每次扇区写入处断电，再检查文件系统和数据库
```

## 限制

- 所有表合计 4 MiB 数据页；一行放在一页内，各列合计最多 4044 字节；最多 40 张表（含系统表和 `kv`）、每表 16 列；索引条目合计最多 125800。
- 页内碎片只在没有别的页可用时才整理：把一页里的行挤到页尾，行的 `ctid` 不变。整理过的页整页写进日志（4 KiB），`mygres stats` 的 `compactions` 是整理过的页数。
- 一个事务最多改或锁 64 行，新行合计最多 64 KiB，超过报 `54000`。所以大表要分批 `DELETE`；`DROP TABLE` 不受限制。
- 最多 12 个 SQL 连接。
- 正在被别的事务改的表也能 `DROP`；那个事务提交时会报错。
- 每次提交至少一次 `fsync`，速度由存储卡决定。
- 不要同时启动两个 `mygresd`，也不要在运行时执行 `init`。
