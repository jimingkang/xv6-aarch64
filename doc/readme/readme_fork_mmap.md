# fork 与 mmap 的地址空间流程

本文以当前仓库代码为准，说明 `fork()`、`clone()`、缺页处理、`mmap()`、
`MAP_SHARED/MAP_PRIVATE` 和写时复制（COW）的完整执行过程。

## 1. 核心结构

| 结构 | 作用 | 主要位置 |
|---|---|---|
| `struct proc` | 一个任务的寄存器、调度状态、`vm/files/fs` 指针 | `include/kernel/proc.h` |
| `struct vmspace` | 用户地址空间：页表、堆范围、VMA 链表、引用计数 | `include/kernel/proc.h` |
| `struct vm_area_struct` | 一段连续映射的属性：地址、权限、文件、共享标志 | `include/kernel/mm.h` |
| L3 页表和 PTE | 已经建立的虚拟页到物理页映射 | `kernel/mm/vm.c` |
| page-cache 页 | `MAP_SHARED` 文件页、共享匿名页、私有文件页的缓存页 | `kernel/mm/mmap.c` |

地址空间布局可概括为：

```text
低地址
  0 ------------------  vm->sz
  ELF text / data / stack / heap / brk

  vm->brk 之前可以按需建立匿名堆页

MMAP_MIN = 64 GiB
  mmap VMA 区域（向下分配）
MMAP_TOP = 256 GiB - 256 MiB

高地址
  256 GiB TTBR0 地址上限附近的 guard 区
```

低区域由 ELF、栈和 `brk` 管理；`mmap` 区域位于
`[MMAP_MIN, MMAP_TOP)`，默认向下分配。

```mermaid
flowchart TB
    subgraph vmspace["一个 vmspace"]
        PT["pagetable<br/>已建立的 PTE"]
        SZ["sz / start_brk / brk"]
        MM["mmap 链表"]
        PT --> SZ
        SZ --> MM
    end

    MM --> VMA1["VMA: 匿名私有"]
    MM --> VMA2["VMA: 文件 MAP_PRIVATE"]
    MM --> VMA3["VMA: 文件 MAP_SHARED"]
    MM --> VMA4["VMA: framebuffer / MMIO"]
```

## 2. fork 的入口与统一实现

`fork`、`vfork`、线程创建（`thread_create` / `pthread_create`）和 Linux 风格的 `clone` 都调用 `do_clone`，区别只在 flags。下图分三部分：

1. 四个入口各自传哪些 flags，以及 `do_clone` 的八个步骤。
2. 三种情况下，地址空间、fd 表、cwd 和用户栈是共享还是复制，以及父子两边的时间线。
3. 一个线程如何退出，整个线程组又如何退出。

生成脚本是 `tools/clone_figure.py`。

![fork、vfork、线程创建：同一个 do_clone](images/fork-vfork-thread.svg)

下图按使用场景，从用户程序、libc 桩、`svc` 寄存器、内核入口，一路追到 `do_clone` 走的分支，以及之后父子进程各做什么。共五种用法：

1. vfork + exec；
2. `clone(CLONE_VM | CLONE_VFORK)` 配独立的栈，即 posix_spawn 的做法；
3. 用线程 flags 调 `clone`；
4. 线程库的 `thread_create` / `pthread_create`，走 `SYS_clone` → `threadclone`；
5. 只共享 fd 表的 `clone`。

底部两块分别说明：vfork 为什么不能用来建线程，以及用 clone 建线程需要满足什么。生成脚本是 `tools/vfork_clone_usage_figure.py`。

![vfork 与 clone 的使用场景](images/vfork-clone-usage.svg)

用户态 `fork()` 发起 `SYS_fork`；内核入口是
`sys_fork()` → `fork()`。`fork()` 实际调用：

```text
do_clone(SIGCHLD, stack=0, ptid=0, ctid=0, entry=0, arg=0)
```

因此，`fork()`、线程、`vfork()` 最终都经过 `do_clone()`。

```mermaid
sequenceDiagram
    participant U as 用户程序
    participant S as sys_fork
    participant C as do_clone
    participant A as allocproc
    participant VM as uvmcopy / dup_mmap
    participant T as trapframe / scheduler

    U->>S: fork()
    S->>C: do_clone(SIGCHLD)
    C->>C: 分配或复制 files/fs
    C->>C: 获得父 vmspace 的读锁
    C->>A: allocproc()
    A-->>C: 新 proc + 空 vmspace
    C->>VM: uvmcopy(低区域页表)
    C->>VM: dup_mmap(所有 VMA)
    VM-->>C: 父子页表 COW 共享
    C->>T: 复制 trapframe，子进程 x0=0
    C->>T: make_runnable(child)
    C-->>U: 父进程返回 child pid
```

`do_clone()` 先处理：

1. 检查 clone 标志是否合法。
2. `CLONE_FILES` 则共享 `files_struct`；否则复制 fd 表。
3. `CLONE_FS` 则共享 `fs_struct`；否则复制 cwd。
4. 当没有 `CLONE_VM` 时，先以读锁保护父进程的 VMA 和页表。
5. 调用 `allocproc()` 创建子任务槽、内核栈、trapframe 和空地址空间。

随后根据标志分支：

| 调用 | 地址空间行为 |
|---|---|
| `fork()` | 保留子进程的独立 `vmspace`，复制低区域页表并复制 VMA |
| `thread_clone()` / `clone(CLONE_VM)` | 子任务直接增加父地址空间的 `refcount/users`，共享页表 |
| `vfork()` | 与线程一样借用父地址空间，但父进程睡眠等待子进程 exec 或 exit |

## 3. fork 的低区域写时复制

`uvmcopy(old, new, vm->sz)` 遍历低区域，即 ELF 映像、栈和 brk 堆等由
`0 .. vm->sz` 管理的页。

对已存在的 PTE：

- `PTE_SHARED` 的共享库只读页：父子继续映射同一物理页。
- `PTE_SPECIAL` 或不在 buddy allocator 管理范围的页：物理内存无法计数，
  因此直接分配新页并复制内容。
- 普通可写页：父、子都把 PTE 修改为只读并加 `PTE_COW`，
  两个页表仍指向同一物理页。
- 已经只读的私有页：保持只读共享，不增加无意义的写保护。

```mermaid
flowchart LR
    A["fork 前<br/>父进程 PTE_R/W -> PA1"] --> B["uvmcopy"]
    B --> C["父 PTE_R/COW -> PA1"]
    B --> D["子 PTE_R/COW -> PA1"]
    C -.任一进程第一次写.-> E["数据缺页 / 权限缺页"]
    D -.任一进程第一次写.-> E
    E --> F["cow_break"]
    F --> G["父继续 PA1"]
    F --> H["子得到 PA2"]
```

`cow_break()` 的处理分支：

1. 查出 PTE 是否带 `PTE_COW`。
2. 若物理页 `refcount == 1`，说明已经没有其他用户，共用页直接恢复写权限。
3. 否则分配新页并复制旧页内容。
4. 当前任务的 PTE 换成新物理页，清除 `PTE_RO/PTE_COW`。
5. 刷新 TLB，再减少旧页引用。

所以 fork 后真正的物理内存复制发生在“第一次写入”，不是 fork 系统调用中。

## 4. COW 缺页的入口

用户态写发生在低区域或 mmap 区时，AArch64 权限缺页首先进入
`handle_user_mm_fault()`：

```mermaid
sequenceDiagram
    participant CPU as 用户态 CPU
    participant Trap as trap / usertrap
    participant H as handle_user_mm_fault
    participant C as cow_break
    participant MM as __handle_mm_fault

    CPU->>Trap: 写只读 / 未建立的用户页
    Trap->>H: FAULT_FLAG_WRITE
    H->>C: 先尝试 PTE_COW
    alt 是 COW 页
        C-->>H: 已复用或已复制
        H-->>CPU: 重试写入
    else 不是 COW 页
        H->>MM: 按 heap 或 VMA 缺页
        MM-->>H: 安装新 PTE 或 SIGSEGV/SIGBUS
        H-->>CPU: 重试用户指令
    end
```

值得区分两类缺页：

- **权限缺页**：PTE 已经存在，只有 `PTE_RO/PTE_COW` 阻止写入。
- **不存在的缺页**：PTE 无有效页，需根据 VMA、heap 或 brk 创建或读取物理页。

内核中的 `copyout/copyin` 也会触发相同逻辑；内核替用户访问时不允许拿写锁
和 mmap 回写形成锁循环，因此只尝试读锁。

## 5. mmap 的入口

用户态调用原型可简化为：

```c
void *mmap(void *addr, size_t len, int prot, int flags, int fd, off_t off);
int munmap(void *addr, size_t len);
int msync(void *addr, size_t len, int flags);
```

内核入口：

```text
sys_mmap -> do_mmap(file, addr, len, prot, flags, off)
sys_munmap -> do_munmap(vm, addr, len)
sys_msync -> do_msync(vm, addr, len, flags)
```

`do_mmap()` 做以下工作：

1. 检查长度、页对齐、共享/私有互斥、设备和文件权限。
2. 将 `PROT_*` 转成 `VM_READ/VM_WRITE/VM_EXEC`。
3. 对文件检查 fd 是否可读，以及共享可写映射是否可写。
4. 获取 `mmap_lock` 的写锁。
5. `MAP_FIXED` 严格替换指定地址；普通请求把地址视为提示，并寻找空闲区。
6. 分配 `vm_area_struct`，设置范围、权限、文件偏移和所属 `vmspace`。
7. 调用设备的 `f_op->mmap(f, vma)`；普通文件无特殊处理。
8. 匿名共享映射创建共享匿名对象；最后把 VMA 按地址插入链表。

没有使能 `MAP_POPULATE` 时，`mmap()` 只建立描述和地址范围，不立刻填满每个
物理页。第一次读写再通过缺页填充。

## 6. 三类匿名映射

### 6.1 MAP_PRIVATE 匿名映射

每个进程持有自己分配的私有页：

- 缺页时分配一个物理页并清零。
- PTE 按 `PROT_*` 设置。
- fork 时由 `dup_mmap()` 复制 VMA，并把已建立的私有页设为 COW。

```text
fork 前：PTE -> PA
fork 后：父 PTE -> PA
         子 PTE -> PA
         可写位均变为 RO+COW
第一次写：复制出新 PA
```

### 6.2 MAP_SHARED 匿名映射

`MAP_SHARED | MAP_ANONYMOUS` 为映射创建一个匿名共享对象，并在 page-cache
中按共享对象和页号建立页。

```mermaid
flowchart TB
    P["进程 A VMA"] --> PT1["PTE/W"]
    C["进程 B VMA"] --> PT2["PTE/W"]
    PT1 --> PG["共享对象中的 PA"]
    PT2 --> PG
    PG --> PC["page-cache entry<br/>key=shm_object, index"]
```

任何进程第一次写入共享页都会修改同一物理页；fork 不复制共享页。

### 6.3 /dev/zero

`/dev/zero` 的设备 `mmap` 回调把普通映射转换为共享匿名映射。
新映射的页仍按页号映射到共享对象；读到全零，写入对同一映射可见。

## 7. 普通文件映射

普通文件映射按页缓存和脏页状态工作。

### 块缓存与页缓存

文件数据在内存里有两层缓存：

- **块缓存**（`kernel/fs/bio.c`）：缓存磁盘块。共 64 个缓冲，只在内核里用。
  - 文件系统的元数据（位图、inode 块、目录、间接块、日志）只走这一层。
  - `write` 也直接走这一层：`writei` → `log_write`。
- **页缓存**（`kernel/mm/mmap.c` 的 `pcache`）：缓存文件页。`read`、`mmap` 和 `exec` 走这一层，缓存页可以直接映射进进程。
  - 未命中时，经 `read_at` → `readi` → `bread` 从块缓存拷一份上来。
  - `write` 之后由 `pcache_write_refresh` 重新读一遍被写到的缓存页。

下图上半部分画这两层。下半部分跟踪同一个缓存页经过 exec → fork → 写时的 count 和 mapcount：

1. **exec**：PTE 指向缓存页，"只读 + COW"。
2. **fork**：父子进程共享这一页，count 加 1。
3. **子进程写**：`cow_break` 复制出新页。缓存自己持有一个引用，所以缓存页总是被复制，不会被原地改。

最后一栏对比匿名页：fork 后先写的一方复制，后写的一方发现 count 已是 1，原地复用。生成脚本是 `tools/cache_cow_figure.py`。

![块缓存、页缓存与 exec/fork 写时复制](images/bcache-pcache-cow.svg)

### MAP_PRIVATE 文件映射

- 第一次读缺页：把文件页读入共享 page-cache 页，PTE 只读且带 COW。
- 第一次写缺页：复制一个私有物理页，原缓存页和文件不被修改。
- `fork()`：私有文件映射也走 COW，不共享可写数据副本。
- `munmap()`：私有副本被丢弃，不回写文件。

这体现了“内容相同但写入彼此隔离”：

```text
文件 F 第 0 页
       |
       +--> page-cache PA1（读共享）
                |
                +--进程 A 写--> PA2 私有副本
                +--进程 B 写--> PA3 私有副本
```

### MAP_SHARED 文件映射

共享文件页由 `(inode key, page index)` 标识。无论是多个 open fd，还是多个进程，
只要映射同一 inode 和文件偏移，就使用同一个 page-cache 页。

共享文件页有软脏页跟踪：

```mermaid
stateDiagram-v2
    [*] --> Clean: 缺页或读文件
    Clean --> Dirty: 写共享文件页
    Dirty --> Clean: msync
    Dirty --> Clean: munmap / exit / exec 回写
    Clean --> Clean: 再次读
```

ARMv8 的 PTE 没有足够依赖硬件脏位，因此实现使用权限位：

- 新建立的共享文件页为只读。
- 第一次写触发权限缺页。
- 缺页处理把 PTE 改为可写，表示该页脏了。
- `msync()`、`munmap()`、`exit_mmap()` 遇到可写 PTE 时写回文件。

回写只覆盖到 `i_size`，不会把文件末尾向后扩展到整个映射大小。

## 8. fork 和 mmap 的组合

`fork()` 中有两条复制链：

```text
uvmcopy(vm->pagetable, child->pagetable, vm->sz)
  复制低区域和堆相关页表

dup_mmap(parent->vm, child->vm)
  复制 mmap 匿名区和 VMA
```

`dup_mmap()` 对每个 VMA 分两种处理：

| VMA 类型 | 子进程处理 |
|---|---|
| `VM_PFNMAP` | 直接复制设备 PTE，不分配 struct page |
| `VM_SHARED` | 增加共享 page-cache 的引用，直接复制 PTE |
| 私有映射 | 物理页增加引用，父子 PTE 都变成只读 COW |

复制失败时调用 `mmap_abort()` 回滚子进程的部分 VMA。
成功后刷新所有 CPU 的 TLB。

以下是共享与私有的对比：

```mermaid
flowchart LR
    subgraph shared["MAP_SHARED"]
        SA["进程 A"] --> SP["共享物理页"]
        SB["进程 B"] --> SP
        SP --> SF["文件或 shm 对象"]
    end

    subgraph private["MAP_PRIVATE"]
        PA["进程 A"] -.第一次写前共享.-> PP["原物理页"]
        PB["进程 B"] -.第一次写前共享.-> PP
        PA == 第一次写 ==>"PA2"
        PB == 第一次写 ==>"PB2"
        PA2["进程 A 私有页"] -.-|不回写文件| PP
        PB2["进程 B 私有页"]
    end
```

## 9. 设备 mmap

设备通过 `f_op->mmap(f, vma)` 直接建立映射。

典型设备行为：

| 设备 | 映射方式 |
|---|---|
| `/dev/mem` | offset 是物理地址；拒绝普通内核 RAM |
| `/dev/zero` | 转为共享匿名映射 |
| `/dev/fb0` | 映射 framebuffer 的 Normal-NC 或设备帧 |
| `/dev/video0` | 使用 `remap_pfn_range()` 映射 DMA/设备帧 |

设备映射使用 `VM_PFNMAP` 和 `PTE_SPECIAL`：

- PTE 在 `mmap()` 时可能立即安装，不经过普通缺页分配。
- 页不属于 buddy allocator，因此 fork 不用复制物理页，也不会执行 COW。
- `zap_range()` 清除 PTE；设备物理帧由设备/驱动管理，不调用 `kfree`。
- 这类 PTE 不适合内核普通 `copyin/copyout`，除非直映窗口覆盖它。

## 10. munmap 与分割 VMA

`__do_munmap()` 可以移除 VMA 的中间、开头或结尾：

```text
原 VMA [A, D):
    A [----] B [----] C [----] D

munmap [B, C):

[A, B)      (空洞)       [C, D)
```

实现中会：

1. 找到被影响的第一个和最后一个 VMA。
2. 中间 VMA 整体清除；边界 VMA 切分或缩短。
3. 对共享文件页先回写脏页，再清 PTE。
4. 共享页减少 `mapcount`，私有页/私有 COW 页减少物理页引用。
5. 每一批清理 PTE 后刷新 TLB，再释放物理资源。

访问已经被 `munmap()` 的地址会找不到 VMA，结果是 `SIGSEGV`。

## 11. 线程、vfork 与地址空间计数

`struct vmspace` 有两个互相区分的计数：

| 计数 | 含义 | 减到零 |
|---|---|---|
| `refcount` | 有多少个 `struct proc`/僵尸持有页表 | 释放页表和 `vmspace` 对象 |
| `users` | 有多少个活任务真正运行在该地址空间 | 执行 `exit_mmap()` 回写并拆 VMA |

线程使用 `CLONE_VM`，因此直接共享同一个 `vmspace`：

- `vm->refcount++`
- `vm->users++`
- 不调用 `uvmcopy()` 或 `dup_mmap()`
- 线程必须提供独立用户栈。

`vfork()` 也共享地址空间和父进程栈，但父进程在其 `do_clone()` 中睡眠：

```text
父进程 vfork()
  -> 增加 vmspace refcount/users
  -> 子进程借用父栈和地址空间
  -> 父进程睡眠

子进程 exec()
  -> 为自己创建新私有 vmspace
  -> vmspace_leave(old)
  -> vfork_done() 唤醒父进程

子进程 exit()
  -> vfork_done()
  -> vmspace_leave(old)
  -> 唤醒父进程
```

之所以不能让 vfork 子进程退出时直接拆掉父进程的所有 VMA，就是因为
`users` 不能在单个线程退出时直接回到零。只有最后一个 live user 离开共享
地址空间，才允许执行 `exit_mmap()`。

## 12. exec、exit 与地址空间释放

### exec

普通进程提交新镜像前：

1. 创建或准备新页表。
2. 对私有地址空间执行旧映射清理。
3. 安装新的 ELF 映像、栈和 heap 信息。

vfork 子进程不能直接替换父进程共享的地址空间，因此 `exec()` 为它创建
`vmspace_wrap()` 新地址空间，提交后再从旧地址空间 `vmspace_leave()`。

### exit

退出时分两阶段：

1. `vmspace_leave(vm)`：活任务计数减一；最后一个 live user 执行
   `exit_mmap()` 回写共享脏文件页并拆 VMA。
2. `vmspace_put(vm)`：删除一个 `proc` 持有者；最后一个持有者释放页表。

这种分层非常重要：`exit_mmap()` 可能睡眠并操作文件，不能放在只持有
`proc` 自旋锁的 `freeproc()` 中；但僵尸进程仍然需要持有页表引用，防止
僵尸被回收前页表提前消失。

## 13. 关键调用链速查

```text
fork:
sys_fork
  -> fork
  -> do_clone(SIGCHLD)
  -> allocproc
  -> uvmcopy
  -> dup_mmap
  -> make_runnable
  -> parent return child PID / child trapframe x0=0

mmap:
sys_mmap
  -> fget
  -> do_mmap
  -> 新建/分割 VMA
  -> f_op->mmap（设备）或普通文件延迟缺页

page fault:
trap
  -> handle_mm_fault
  -> handle_user_mm_fault
  -> cow_break（COW 页）
  -> __handle_mm_fault（heap/VMA）
  -> 安装 PTE 后重试指令

munmap:
sys_munmap
  -> do_munmap
  -> __do_munmap
  -> zap_range
  -> 回写共享文件脏页
  -> 清 PTE / flush TLB / 释放资源
```

## 14. mmap 与 fork 语义总结

| 情况 | fork 后物理页 | 修改可见范围 |
|---|---|---|
| 低区域可写私有页 | 两个 PTE 指向同一页，先写 COW | 当前进程私有副本 |
| 低区域只读页 | 两进程共享 | 本身不可写 |
| `MAP_PRIVATE|ANONYMOUS` | 已建立页 COW | 私有副本 |
| `MAP_SHARED|ANONYMOUS` | 共享 | 两进程共享 |
| `MAP_PRIVATE|文件` | 读页可共享缓存，写时私有复制 | 不回写文件 |
| `MAP_SHARED|文件` | 所有映射共享 page-cache 页 | 可由 msync/munmap 回写文件 |
| `VM_PFNMAP` 设备映射 | 复制设备 PTE，不复制帧 | 指向同一物理设备/帧 |
| `CLONE_VM` 线程 | 完全共享同一页表和 vmspace | 立即互相可见 |
| `vfork` | 借用父地址空间和栈 | 写入直接作用于父进程映射 |

## 15. 相关代码与测试

主要实现：

- `kernel/core/proc.c`：`do_clone()`、`uvmcopy()` 调用、`vmspace_leave/put`
- `kernel/mm/vm.c`：`uvmcopy()`、`cow_break()`、用户内核拷贝
- `kernel/mm/mmap.c`：`do_mmap()`、缺页、`dup_mmap()`、`zap_range()`
- `include/kernel/proc.h`：`vmspace` 和引用计数
- `include/kernel/mm.h`：VMA、VM 标志、缺页接口

主要测试：

- `user/mmaptest.c`：匿名、私有/共享文件、fork、vfork、设备 mmap、munmap、
  msync 和 SIGBUS
- `user/clonetest.c`：clone 标志、线程共享、文件/FS 共享、vfork
- `user/forktest.c`：动态进程槽和连续 fork
