# mygres：PostgreSQL 风格共享内存、WAL、索引与远程协议

`mygres` 是 xv6 上的 PostgreSQL 架构教学实现。它不是完整 PostgreSQL，也不承诺 SQL/catalog 兼容；目标是用当前 VFS、`mmap`、fork、semaphore 和 TCP 栈展示 PostgreSQL 的关键分层：postmaster、backend、匿名主共享区、事务、WAL、共享索引和 frontend/backend wire protocol。

源代码全部位于 `user/mygres/`：

| 文件 | 作用 |
|---|---|
| `main.c` | 存储引擎、WAL、共享索引、postmaster、IPC 客户端和 pgwire |
| `mygresd.c` | `/bin/mygresd` 入口，exec `/bin/mygres server` |

## 与 PostgreSQL 官方源码的对应关系

本实现按 PostgreSQL `src/` 的职责边界取舍，而不是逐函数移植：

| mygres 代码 | PostgreSQL 对应目录/入口 | 当前承担的职责 |
|---|---|---|
| `run_postmaster()` | [`src/backend/postmaster/postmaster.c`](https://github.com/postgres/postgres/blob/master/src/backend/postmaster/postmaster.c) | 建共享区、派生 backend、管理 listener |
| `create_postmaster_database()` | [`src/backend/storage/ipc/ipci.c`](https://github.com/postgres/postgres/blob/master/src/backend/storage/ipc/ipci.c) 的 `CreateSharedMemoryAndSemaphores()` | 计算并初始化主共享区 |
| `pgwire_listener_loop()`、`pgwire_connection()` | [`src/backend/libpq/pqcomm.c`](https://github.com/postgres/postgres/blob/master/src/backend/libpq/pqcomm.c) | listen/accept、消息 framing、frontend/backend I/O |
| `pg_execute_query()` | [`src/backend/tcop/postgres.c`](https://github.com/postgres/postgres/blob/master/src/backend/tcop/postgres.c) | traffic-cop 主循环和事务状态 |
| `flush_group()`、`redo_wal()`、`run_checkpoint()` | [`src/backend/access/transam/xlog.c`](https://github.com/postgres/postgres/blob/master/src/backend/access/transam/xlog.c) | 组提交、checkpoint 与 startup REDO 的最小版本 |
| `shm_state.rows/index` | [`src/backend/storage/buffer`](https://github.com/postgres/postgres/tree/master/src/backend/storage/buffer)、[`src/backend/access/hash`](https://github.com/postgres/postgres/tree/master/src/backend/access/hash) | 共享 buffer 与可重建索引 |

PostgreSQL 官方注释特别强调：postmaster 创建共享内存和 semaphore，但通常不参与 lock manager 或共享数据操作；收到连接后立即 fork，由子进程认证并成为 backend。mygres 也让 postmaster 只负责创建/监督，数据库操作由本地 worker 或远程连接 backend 执行。`checkpointer_loop()` 对应 [`checkpointer.c`](https://github.com/postgres/postgres/blob/master/src/backend/postmaster/checkpointer.c)。

## 进程与共享内存模型

```text
/bin/mygresd 4
        │ exec /bin/mygres server 4
        ▼
┌──────────────────── postmaster ────────────────────┐
│ mmap(MAP_SHARED | MAP_ANONYMOUS)                  │
│   └─ shm_state: buffer rows + hash index + lock   │
│                                                   │
│ fork backend 0 ── wait(request_sem[0])            │
│ fork backend 1 ── wait(request_sem[1])            │
│ fork backend 2 ── wait(request_sem[2])            │
│ fork backend 3 ── wait(request_sem[3])            │
│ fork checkpointer ── 独占 main.db 的写入         │
│ fork pgwire listener ── TCP :5432                 │
│       └─ accept + fork monitor ── fork backend    │
│ fork reaper ── postmaster 死亡时清理其余进程     │
└───────────────────────────────────────────────────┘
```

主共享区没有文件名，也不会被独立启动的客户端映射。它由 postmaster 在 fork 前创建，backend 继承相同的共享物理页。这与 PostgreSQL 在常见 Unix 平台上的主共享区模型一致。

当前 xv6 尚无 Unix-domain socket，因此 `/var/run/mygres.ipc` 是一个一页大小的命名 rendezvous 区：它仅保存请求槽、响应槽和内核 semaphore handle，不保存数据库 buffer 或索引。客户端原子领取空闲槽，提交请求后睡在 response semaphore；backend 睡在 request semaphore，不进行轮询。

旧版 `/var/lib/mygres/main.shm` 已取消，`mygres init` 会清理该迁移遗留文件。

## 持久文件

默认数据库目录是 `/var/lib/mygres`：

| 文件 | 作用 |
|---|---|
| `main.db` | 4 KiB 数据库头以及 1024 个固定长度 heap row |
| `main.wal`、`main.wal.1` | 只追加的 REDO 记录流，每个已提交事务一条；两个段在 checkpoint 时轮换 |

权威状态是 **heap 加上 `checkpoint_lsn` 之后的 WAL**：提交只写 WAL，heap 可以落后。匿名共享区是可重建 cache。postmaster 启动时先把 heap 读入 buffer，再在其上回放 WAL，校验后重建 2048-bucket 哈希索引，最后做一次 checkpoint。

## 启动和本地客户端

```sh
/bin/mygres init
/bin/mygresd 4 &
/bin/mygres status
/bin/mygres put 10 1000
/bin/mygres get 10
/bin/mygres scan
/bin/mygres check
/bin/mygres stats
/bin/mygres checkpoint
```

交互事务仍在客户端私有内存中暂存操作；COMMIT 时把整个修改集交给一个 backend：

```text
$ /bin/mygres shell
mygres=# BEGIN
mygres=*# PUT 1 100
mygres=*# PUT 2 200
mygres=*# GET 1
mygres=*# COMMIT
mygres=# QUIT
```

## WAL 提交和恢复

### 记录格式和 LSN

每个事务是一条变长记录：48 字节头（magic、长度、LSN、txid、提交后行数、操作数、校验和），后接每个操作 80 字节的最终 row image。单行提交占 128 字节，最多 32 个操作。

LSN 是记录在“无限长逻辑日志”中的字节位置，只增不减；checkpoint 截断文件后 LSN 继续增长。每条记录的 LSN 必须等于上一条的 `lsn + length`，因此缺失或错位的记录能被发现。数据库头里的 `checkpoint_lsn` 表示：LSN 小于它的记录都已写进 heap。

### 组提交

```text
backend（持共享锁）                        leader（不持锁）
  生成 row image、txid、LSN
  记录放进共享 WAL buffer
  更新共享 rows/index，标记脏页
  没有人在写盘？── 是 ──► 自己当 leader ──► pwrite 整个 buffer
        │ 否                                 fsync   ← 整组的 durable commit point
        ▼                                    推进 durable_txid，唤醒整组
  睡在自己的 semaphore 上，等落盘后才回复客户端
```

leader 写盘时，新来的提交进入另一个 buffer，组成下一组。一次 `fsync` 覆盖多少事务取决于并发度；没有并发时每组就是一个事务。`mygres stats` 中 `commits / wal-flushes` 就是平均组大小。

共享 rows 在落盘前就已更新，所以读操作会检查该行的 txid（key 不存在时检查最近一次删除的 txid），尚未持久化就先等待。这样客户端不会读到断电后又消失的值。

写入失败时，整组都返回失败，日志截回原长度，由 checkpointer 从磁盘重新加载共享内存，期间拒绝请求。如果截断也失败，或文件长度与内存记录不符，日志状态就不可知，数据库停止服务，直到 `mygres recover` 或重启成功恢复。

### checkpointer 进程

运行期间只有 checkpointer 写 `main.db`。当前段达到 64 KiB（`WAL_CHECKPOINT_BYTES`）或执行 `mygres checkpoint` 时：

```text
1. 持锁瞬间：复制脏页，记下 checkpoint LSN，新记录改写另一个段
2. 把旧段中剩余的记录落盘                先写日志，再写数据页
3. pwrite 脏页，fsync(main.db)           断电：旧 checkpoint_lsn 仍会回放两个段
4. pwrite 数据库头，fsync(main.db)       有效字段在一个扇区内，原子；旧段已多余
5. truncate + fsync(旧段)                断电：REDO 跳过旧段
```

第 3 步起提交照常进行。checkpoint 失败不影响已完成的提交：旧段保留，脏页重新标记，下次重试。`check` 和 `recover` 也由 checkpointer 执行，因此它们看到的磁盘文件不会同时被改动。

### 断电或进程死亡时会丢什么

| 当时的状态 | 客户端 | 重启后 |
|---|---|---|
| WAL 和脏页都未落盘 | 没有收到成功 | 整个事务消失，数据库仍一致 |
| WAL 已落盘，脏页未落盘 | 可能已收到成功 | REDO 恢复 |
| checkpoint 写到一半 | 可能已收到成功 | REDO 恢复 |

没有收到回复的提交结果是未知的：WAL 可能刚好已经落盘。

任何服务进程异常退出，都可能让共享内存停在改了一半的状态，所以整个服务停止，脏页直接丢弃，下次启动时从日志恢复。远程连接的 backend 不是 postmaster 的子进程，由各自的 monitor 监视。postmaster 自己被杀时，reaper 从管道读到 EOF，清理其余进程，避免孤儿进程占用 5432 端口或继续写文件。

### 恢复

记录保存最终 row image，所以 REDO 是幂等的，恢复途中再次断电只需重来。各种情况的处理：

| 情况 | 处理 |
|---|---|
| 末尾有不完整的记录 | 未完成的追加，丢弃 |
| 校验失败的位置之后还有有效记录 | 日志中部损坏，拒绝启动，保留文件 |
| 读取时发生 I/O 错误 | 拒绝启动，保留文件；不会当成日志结尾 |
| LSN 不连续 | 拒绝启动，保留文件 |

`prepare` 是一次普通提交，但自己不请求 checkpoint，用来模拟提交点之后、heap 落盘之前的断电：

```sh
/bin/mygres prepare 7 700
# 断电重启；postmaster 在开放客户端前执行 REDO
/bin/mygresd 4 &
/bin/mygres get 7
```

`recover` 在运行中重新从磁盘加载 heap 并回放 WAL。

### 从旧版本升级

当前格式是版本 3。版本 2（单个追加段）会自动升级，未回放的 WAL 也能处理。版本 1 的 WAL 是一页反复覆盖的记录。`mygresd` 打开版本 1 的数据库时，如果 WAL 为空会自动升级；如果有未处理的 WAL，则拒绝启动，需要先用旧版 `mygresd` 启动一次完成恢复。升级后旧版程序无法再打开。

## PostgreSQL 客户端协议

pgwire listener 监听 TCP 5432，支持 PostgreSQL protocol 3.0 的 StartupMessage、SSL/GSS 明文回退、trust authentication、ParameterStatus、BackendKeyData、ReadyForQuery、Simple Query，以及 Parse/Bind/Describe/Execute/Close/Flush/Sync 扩展查询流程。结果消息包括 RowDescription、DataRow、CommandComplete、ErrorResponse 和 Terminate。每个远程连接 fork 独立 backend，继承 postmaster 的匿名主共享区。

```sh
psql "host=<rpi-ip> port=5432 user=root dbname=mygres sslmode=disable"
```

当前 SQL 子集：

```sql
CREATE TABLE kv (key integer primary key, value bigint);
INSERT INTO kv (key, value) VALUES (1, 100);
SELECT key, value FROM kv;
SELECT key, value FROM kv WHERE key = 1;
UPDATE kv SET value = 200 WHERE key = 1;
DELETE FROM kv WHERE key = 1;
BEGIN;
COMMIT;
ROLLBACK;
SELECT version();
```

扩展查询当前支持一条活动 prepared statement/portal、最多 16 个参数、文本结果，以及 `int2/int4/int8` 的文本或二进制输入参数。这足以让常见客户端完成基本参数化 CRUD，但不是完整 PostgreSQL：prepared-statement cache、多 portal、二进制结果、TLS、SCRAM、系统 catalog 和完整 SQL parser 尚未实现；遇到这些能力时客户端应回退到文本/Simple Query。

## 事务隔离级别

隔离级别决定一个事务能看到别的会话的哪些改动。SQL 客户端可以按事务选择：

```sql
BEGIN ISOLATION LEVEL READ UNCOMMITTED;      -- 也可以写 START TRANSACTION ...
SET TRANSACTION ISOLATION LEVEL SERIALIZABLE;   -- 只能在事务的第一条查询之前
SET default_transaction_isolation = 'repeatable read';   -- 本会话以后的事务
SHOW transaction_isolation;
```

| 级别 | 读到什么 | COMMIT 时检查 | 仍可能出现 |
| --- | --- | --- | --- |
| `READ UNCOMMITTED` | 共享内存里的最新行，加上所有会话未提交的改动 | 无 | 脏读、不可重复读、丢失更新 |
| `READ COMMITTED`（默认） | 每条语句开始时已提交、已落盘的行 | 无 | 不可重复读、丢失更新 |
| `REPEATABLE READ` | 事务第一条语句时的快照 | 要写的行是否已被改过 | 写偏斜 |
| `SERIALIZABLE` | 同一个快照 | 要写的行和读过的行是否已被改过 | 无 |

任何级别都能看到自己未提交的改动。

- **读未提交**：会话每执行一条 `INSERT`/`UPDATE`/`DELETE`，除了记在自己的 `tx->ops[]`，还在共享内存的 `staged[]` 里登记一份，只有这个级别会去读。几个会话同时改同一个 key 时，看到最后改的那个。`COMMIT`、`ROLLBACK` 或断开连接时清除。`staged[]` 从不写进 WAL，所以断电后不会留下未提交的数据。
- **快照**：没有保存行的多个版本，而是把 1024 行（64 KiB）整个复制到会话的私有内存。表小，这样最简单。
- **冲突**：先提交的成功，后提交的收到 SQLSTATE `40001`，它的改动全部放弃，客户端应从 `BEGIN` 重做整个事务。事务之间没有行锁，不会互相等待，也就没有死锁。
- **可串行化**：提交时如果读过的内容都没变，这个事务就等于在提交那一刻一口气执行完。最多单独记录 32 个读过的 key，超过后或读过整张表后，表里任何改动都算冲突。只读事务不会冲突。
- `COMMIT` 失败后事务总是结束，不能再次 `COMMIT`。

与 PostgreSQL 的差别：PostgreSQL 的 `READ UNCOMMITTED` 实际按 `READ COMMITTED` 执行，不会脏读；它在 `UPDATE` 时就检查冲突并等待行锁，mygres 到 `COMMIT` 才检查。

`mygres shell` 只有 `READ COMMITTED`，它暂存的改动在客户端进程里，其他会话在任何级别下都看不到。

测试（从客户端一侧按 PostgreSQL 协议检查）：

```sh
tools/mygres/run.sh                       # 在开发机上编译引擎并测试
tools/mygres/isolation.py <rpi-ip> 5432   # 测试 xv6 上的 mygresd，会改写 key 1-9 和 100-139
```

## 并发压力测试

```sh
/bin/mygres stress 8 100
```

测试进程并发领取 IPC 槽，固定 backend 在匿名共享区上串行提交 WAL，最后检查共享 row 的校验和与行数，并确认所有非脏页与磁盘 heap 完全一致。

## 当前边界和后续后台进程

- 数据模型只有 `uint32 key -> uint64 value`。
- 最多 4 个本地 worker 和 12 个远程连接，这也是组提交的上限。
- WAL 只有两个轮换的段，没有归档或流复制。
- checkpoint 只按日志大小触发，没有定时触发。
- 没有 `postmaster.pid` 之类的互斥，不要同时启动两个 `mygresd`，也不要在其运行时执行 `init`。
- 没有 MVCC 行版本、行锁和 VACUUM；快照是整表复制。
- 索引只是共享内存哈希表，重启时重建，不是磁盘 B-tree。
- 服务进程死亡后不会自动重启，需要重新执行 `mygresd`。
- IPC 槽不具备 PostgreSQL 完整的 backend crash 清理；客户端持槽时被强杀可能需要重启 postmaster。

下一步可以增加 autovacuum、磁盘 B-tree 和 MVCC。
