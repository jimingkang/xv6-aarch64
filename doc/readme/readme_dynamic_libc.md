# libc.so 的动态链接与加载

本文从头到尾讲一个 xv6 用户程序如何用上共享的 `/lib/libc.so`：
1. 怎么构建；
2. ELF 文件里记录了哪些动态链接信息；
3. 一次 `strlen()` 调用怎样经过 PLT 和 GOT 跳进 libc；
4. 内核与 `/lib/ld.so` 怎样把它们装进内存、填好地址；
5. 多个进程怎样共用同一份 libc 物理页；
6. 出问题时怎么查。

文中的反汇编和 `readelf` 输出取自用 Ubuntu `aarch64-linux-gnu` 工具链构建的 QEMU 版本，代码在分支 `wip-cow-mmap-ldso`。在板子上用 Homebrew 的 `aarch64-elf` 工具链构建时，地址和大小会略有不同，结构完全一样。

相关文档：`readme_process_trap.md` 第二部分（写时复制、页缓存、mmap），书第 4.7 节和第 8.5 节。

> **两套实现**：第 1–10 节描述的是云端实验分支 `wip-cow-mmap-ldso` 上的 `/lib/ld.so`（用 mmap 从页缓存装载 libc、全系统共享、写时复制）。
> 你源码树 `rpi3-dynmodel` 当前使用的是 **`/lib/ld-xv6.so`**。第 11–19 节分析的是它较早的装载方式：先用匿名 `mmap` 要一块 RWX 区域，再用 `pread` 把 libc 读进去，每个进程一份私有副本。现在它改为按段 `mmap(MAP_PRIVATE)` libc.so 文件，代码页由内核页缓存共享，见**第 21 节**。
> PLT/GOT 机制（第 3 节）、重定位类型（第 7 节）对两者完全相同。

---

## 0. 全景

```
          构建期                                   运行期
 ┌──────────────────────┐        exec("/bin/echo")
 │ ulib.c printf.c ...  │──-fPIC──► *.pic.o ──ld -shared──► /lib/libc.so (ET_DYN)
 │ echo.c               │──────────► echo.o ──ld -pie -dynamic-linker /lib/ld.so──► /bin/echo (ET_DYN, PT_INTERP)
 │ ldso.c ldso_start.S  │──-fPIC───► ld -shared -Bsymbolic -z text ──► /lib/ld.so
 └──────────────────────┘

 exec ─► 内核: 主程序装到 VA 0；读 PT_INTERP；ld.so 装在主程序之后；x0=argc x1=argv x2=auxv；从 ld.so 入口开始
      ─► ld.so: 自重定位 → 由 AT_PHDR 找到主程序的 PT_DYNAMIC → DT_NEEDED "libc.so"
               → open("/lib/libc.so") + mmap 映射到 0x10_0000_1000 一带
               → 重定位 libc 和主程序（填 GOT）→ 调用 AT_ENTRY(main)，再 exit(返回值)
      ─► main: bl strlen@plt → ldr x17, GOT[strlen] → br x17 → libc 的 strlen
```

## 1. 构建

```make
# libc 的每个源文件编成位置无关对象
$U/%.pic.o: $U/%.c
	$(CC) $(CFLAGS) -fPIC -c -o $@ $<

# 共享库：ET_DYN，SONAME = libc.so；-z text 保证没有文本重定位，代码页才能共享
$U/libc.so: $(LIBC_PIC_OBJS)
	$(LD) $(LDFLAGS) -shared --no-undefined --hash-style=sysv -z text -soname libc.so -o $@ $^

# 用户程序：PIE，并在 PT_INTERP 里写上动态链接器的路径
USER_LD_MODE = -pie -dynamic-linker /lib/ld.so --hash-style=sysv
_%: %.o $(ULIB) $(USER_LINK_STAMP)
	$(LD) $(LDFLAGS) $(USER_LD_MODE) -e main -o $@ ...

# 动态链接器本身：独立、全部符号 hidden、不允许文本重定位
$U/ld.so: $U/ldso_start.o $U/ldso.o
	$(LD) $(LDFLAGS) -shared -Bsymbolic --no-undefined -z text --hash-style=sysv \
	  -e _start -soname ld.so -o $@ $^
```

- **`--hash-style=sysv`**：生成 `DT_HASH`。内核加载器和 ld.so 都用 SysV 哈希查符号，不支持 GNU hash。
- **`-e main`**：程序入口就是 `main`。ld.so 以 `(argc, argv)` 调用它，然后用返回值调用 `exit`；所以 xv6 程序既可以 `exit()`，也可以直接 `return`。
- **模式戳 `.dynamic-ldso`**：链接方式改变时，旧二进制必须重新链接。换一个戳的名字就能强制所有程序重链。
- **静态回退**：`make DYNAMIC_USER=0` 退回静态 `libc.a`，生成 `ET_EXEC` 程序（`-N -Ttext 0`）。
- **安装**：`mkfs fs.img -L user/libc.so -L user/ld.so ...` 把两个共享对象放进 `/lib`；ext2 根镜像（`make ext2root-image`）也会写入这两个文件。

## 2. ELF 里的动态链接信息（以 `/bin/echo` 为例）

### 2.1 程序头

```
$ readelf -hlW user/_echo
  Type:          DYN (Position-Independent Executable file)
  Entry point:   0x320                                  ← main
  PHDR      0x000040  vaddr 0x40     0x188   R          ← 程序头表自身，ld.so 由它算出主程序基址
  INTERP    0x0001c8  vaddr 0x1c8    0x00b   R          ← "/lib/ld.so\0"
  LOAD      0x000000  vaddr 0x0      0x3ec   R E        ← 代码：ELF 头、PLT、.text、只读数据
  LOAD      0x000ec0  vaddr 0x1ec0   0x158   RW         ← .dynamic、GOT
  DYNAMIC   0x000ec0  vaddr 0x1ec0   0x120   RW
```

### 2.2 动态段 `.dynamic`

| 标签 | 值 | 含义 |
|---|---|---|
| `DT_NEEDED` | "libc.so" | 依赖的库（字符串表里的偏移） |
| `DT_HASH` | 0x1d8 | SysV 哈希表：nbucket、nchain、bucket[]、chain[] |
| `DT_SYMTAB` / `DT_STRTAB` / `DT_STRSZ` / `DT_SYMENT` | 0x200 / 0x260 / 27 / 24 | 动态符号表和它的字符串表 |
| `DT_PLTGOT` | 0x1fe8 | `.got.plt` 的地址 |
| `DT_JMPREL` / `DT_PLTRELSZ` / `DT_PLTREL` | 0x280 / 72 / RELA | PLT 的重定位表（3 条 × 24 字节） |
| `DT_FLAGS_1` | PIE | |

### 2.3 动态符号与重定位

```
$ readelf --dyn-syms -rW user/_echo
.dynsym: 1: write  FUNC GLOBAL UND      ← 未定义：要到 libc 里找
         2: exit   FUNC GLOBAL UND
         3: strlen FUNC GLOBAL UND
.rela.plt:
  Offset   Type                  Symbol
  0x2000   R_AARCH64_JUMP_SLOT   write     ← 把 write 的真实地址写到 VA 0x2000
  0x2008   R_AARCH64_JUMP_SLOT   exit
  0x2010   R_AARCH64_JUMP_SLOT   strlen
```

### 2.4 libc.so 的布局

```
$ readelf -SW user/libc.so
 .hash 0x158 | .dynsym 0x7d0 | .dynstr 0x1be0 | .rela.plt 0x25b8 (71 条)
 .plt 0x2c60 | .text 0x30f0 | .rodata 0x8e80                   ← 第一个 LOAD（R-X）
 .dynamic 0xcee0 | .got 0xcfe0 | .got.plt 0xcfe8 | .bss 0xd238  ← 第二个 LOAD（RW）
符号：write = 0x3214, strlen = 0x4260, exit = 0x4118, printf = 0x4fa4, __syscall = 0x4a3c
```

libc 的 71 条重定位**全部**是 `JUMP_SLOT`，目标都在 RW 段的 `.got.plt` 里，代码段一个字节都不用改。这就是代码页能在进程间共享的前提（第 6 节）。

## 3. 一次库函数调用：PLT 与 GOT

`echo` 的 `main` 调用 `strlen` 时，编译出来是一条普通的 `bl`，但目标不是 libc，而是本程序里一段 16 字节的桩代码（PLT 项）：

```
0000000000000320 <main>:
 ...
 368:  bl   310 <strlen@plt>          ← 调用 PLT 项，而不是 libc

0000000000000310 <strlen@plt>:
 310:  adrp x16, 2000                 ← GOT 所在页（PC 相对，与装载地址无关）
 314:  ldr  x17, [x16, #16]           ← 读 GOT[0x2010]：strlen 的真实地址
 318:  add  x16, x16, #0x10
 31c:  br   x17                       ← 跳过去
```

GOT（`.got.plt`）是数据，位于可写段。构建出来时它的内容是：

```
$ objdump -s -j .got.plt user/_echo
 1fe8 00000000 00000000 00000000 00000000   ← 保留项（延迟绑定用，此处不用）
 1ff8 00000000 00000000 d0020000 00000000
 2008 d0020000 00000000 d0020000 00000000   ← 0x2000/0x2008/0x2010 都指向 0x2d0（PLT0）
```

3 个槽的初值都是 `0x2d0`，即 PLT0，也就是 glibc 那样做"延迟绑定"时的解析入口。这里**不做延迟绑定**：PLT0 要用的保留槽是 0，真跳过去会崩溃。所以必须在 `main` 运行之前把这些槽改写成真实地址，这一步叫**急切绑定（eager binding）**。

ld.so 处理 `R_AARCH64_JUMP_SLOT strlen @ 0x2010`：
1. 在全局作用域（程序 → libc）查到 libc 的 `strlen`，`st_value = 0x4260`；
2. libc 被 mmap 到基址 `0x10_0000_1000`（第 5 节），所以写入 `*(0x2010) = 0x10_0000_1000 + 0x4260 = 0x10_0000_5260`。

之后 `bl strlen@plt` 就总是经过两次跳转到达 libc。代价是每次库调用多一次 `ldr` 和一次 `br`，换来的是：代码里没有任何绝对地址，代码页可以原样共享。

**libc 内部也走 PLT。** libc 以 `-shared` 链接，没有加 `-Bsymbolic`，它内部对导出函数的调用同样经过自己的 PLT：

```
0000000000004b14 <putc>:
 4b28:  bl  2e20 <write@plt>          ← libc 调用自己的 write 也走 PLT/GOT
```

所以 libc 有 71 条 `JUMP_SLOT`。好处是程序可以**覆盖（interpose）**libc 的函数：符号查找先找程序再找 libc，如果程序自己定义了 `malloc`，libc 内部对 `malloc` 的调用也会被解析到程序的版本。

## 4. 两条装载路径

| | A. PT_INTERP → `/lib/ld.so`（默认） | B. 内核内置加载器（兼容路径） |
|---|---|---|
| 适用 | 带 `PT_INTERP` 的程序（`-dynamic-linker /lib/ld.so` 链接） | `ET_DYN`、有 `DT_NEEDED` 但没有 `PT_INTERP`（旧的 `--no-dynamic-linker` 链接） |
| libc 放在哪 | mmap 区（`0x10_0000_0000` 起），由 ld.so 映射 | 紧跟主程序之后，`PGROUNDUP(sz)` |
| 谁做重定位 | 用户态 ld.so | 内核 `relocateimage()` |
| 依赖 | 多个库，到 `/lib` 下搜索 | 只能是一个 `/lib/libc.so` |
| 日志 | 无 | `exec: dynamic /bin/x, libc.so base=…, text shared` |

### 4.1 路径 A：内核这一半（`kernel/fs/exec.c`）

1. 校验 ELF 头（`ET_EXEC` 或 `ET_DYN`，AArch64），`loadimage()` 把主程序的 PT_LOAD 装到 VA 0，并记下 `PT_DYNAMIC`、`PT_INTERP`、`PT_PHDR`。
2. 读出解释器路径（必须以 NUL 结尾、长度不超过 128）。
3. 打开 `/lib/ld.so`，`ET_DYN`，装在 `interpbase = PGROUNDUP(sz)`。它的只读页用 `shlib_map()` 从页缓存映射，所有进程共用。
4. 建用户栈：参数字符串、argv 数组，再压辅助向量：

```
x0 = argc   x1 = argv   x2 = auxv（{tag, value} 对，以 AT_NULL 结束）
AT_PHDR    = 主程序程序头地址（0x40）   AT_PHENT = 56   AT_PHNUM = 程序头个数
AT_PAGESZ  = 4096                       AT_BASE  = interpbase   AT_ENTRY = 0x320（main）
```

5. `elr = interpbase + ld.so 的 e_entry`，`eret` 后从 ld.so 的 `_start` 开始执行。

### 4.2 路径 A：ld.so 这一半（`user/ldso.c`）

```
_start (ldso_start.S): 清 x29/x30，bl ldso_main(argc, argv, auxv)
ldso_main:
  1. 解析 auxv 到 at[]
  2. 自重定位：遍历自己的 _DYNAMIC，处理 RELATIVE（实际构建出的 ld.so 一条都没有）
  3. 主程序：从 AT_PHDR 找 PT_PHDR → mainbase = AT_PHDR - phdr.vaddr（= 0）
             → PT_DYNAMIC → parse_dynamic(): NEEDED/HASH/STRTAB/SYMTAB/RELA/JMPREL
  4. 广度优先装载 DT_NEEDED：load_library("libc.so")
  5. 先库后程序做重定位：relocate_table(rela)、relocate_table(jmprel)
  6. status = ((int(*)(int,char**))AT_ENTRY)(argc, argv);  exit(status)
```

`load_library()` 用 mmap 装库：

```
fd = open("/lib/libc.so")
eh = mmap(0, 4096, PROT_READ, MAP_PRIVATE, fd, 0)        ← 读 ELF 头和程序头
span = 所有 PT_LOAD 覆盖的页范围（libc：0 .. 0xe000）
base = mmap(0, span, R|X, MAP_PRIVATE, fd, 0) - minv      ← 一次映射整个镜像，决定基址
对其余 PT_LOAD（libc 的 RW 段：vaddr 0xcee0, off 0xbee0）：
  mmap(base+0xc000, 0x2000, R|W, MAP_PRIVATE|MAP_FIXED, fd, 0xb000)   ← 两页：0xc000 与 0xd000
  .bss：把最后一个文件页的尾部清零；还不够的部分用 MAP_ANONYMOUS|MAP_FIXED 补上
munmap(eh); close(fd); parse_dynamic(); 库带 DT_TEXTREL 则拒绝
```

为什么能这样映射：GNU ld 保证 `p_vaddr ≡ p_offset (mod 页大小)`，所以每一页虚拟地址都对应文件里的一个整页偏移。

### 4.3 路径 B：内核内置加载器

主程序装完后：
1. `parsedynamic()` 读取 DT_*，要求 `DT_NEEDED` 恰好一个且就是 `"libc.so"`；
2. 打开 `/lib/libc.so`，`libbase = PGROUNDUP(sz)`；
3. `shlib_textsize()` 求出可共享的只读部分，`shlib_map()` 从页缓存映射它；其余页由 `loadimage()` 分配私有副本；
4. `relocateimage()` 先重定位 libc，再重定位主程序。写入代码区的重定位会被拒绝；
5. `elr = main` 的地址。

这条路径主要用来兼容旧方式链接的程序。

## 5. 一次 exec 后的地址空间（QEMU，`/bin/sh`）

```
0x0000_0000 ┌───────────────────────┐
            │ sh 代码 + 数据（私有） │  主程序：exec 装入，ld.so 改写它的 GOT
            ├───────────────────────┤  PGROUNDUP(sz)
            │ ld.so 代码（共享）     │  页缓存页，只读可执行
            │ ld.so 数据（私有）     │
            ├───────────────────────┤
            │ 保护页 + 4 页用户栈    │
            ├───────────────────────┤  sz
            │ sbrk 堆 ...            │
            ⋮                       ⋮
0x10_0000_1000 ┌────────────────────┐
            │ libc 代码 12 页（共享）│  页缓存页，R-X，每页 "shared by 4 mappings"
            │ libc 0xb000 页（共享） │  同一文件页：代码尾 R-X + .data 开头 R+COW
            │ libc GOT 页（私有）    │  ld.so 写过 → 已经 COW 出私有副本
            └────────────────────┘
```

可以用 `vmmap` 查看：每一页显示 `user RO X`、`cow`、`shared by N mappings`。

## 6. 为什么只有一份 libc 物理页

1. **libc 的代码不需要改**：PIC 代码通过 `adrp`/`add` 等 PC 相对指令访问数据，库函数调用经过 PLT，从 GOT 读地址；所有重定位都在 RW 段。
2. **页缓存（`kernel/pcache.c`）**：以"文件 + 页号"为键缓存物理页，缓存本身持有一份引用。mmap 一个文件页时，只是给这个物理页的引用计数加一，再映射进页表。
3. **写时复制**：RW 段以只读 + `PTE_COW` 映射。ld.so 改写 GOT 时触发写保护异常，内核只复制被写的那一页。
4. **ld.so 自己**的代码页同样来自页缓存。

QEMU 中实测，init、sh、vmmap 三个进程的 libc 代码页是同一组物理地址；`0xb000` 那一页同时被映射成代码尾和数据头，被引用 7 次；GOT 页各有私有副本。

## 7. 支持的重定位类型

| 类型 | 编号 | 计算 | 出现在 |
|---|---|---|---|
| `R_AARCH64_NONE` | 0 | 跳过 | |
| `R_AARCH64_ABS64` | 257 | S + A | 数据中的绝对指针 |
| `R_AARCH64_GLOB_DAT` | 1025 | S + A | `.got`：全局变量的地址 |
| `R_AARCH64_JUMP_SLOT` | 1026 | S + A | `.got.plt`：函数地址（急切绑定） |
| `R_AARCH64_RELATIVE` | 1027 | B + A | 本模块内部的指针（PIE 程序的指针表） |

S 是符号地址，A 是 addend，B 是模块基址。符号查找顺序：本模块的 `STB_LOCAL` 定义，然后全局作用域（程序 → 各库，按装载顺序）。弱符号找不到时按 0 处理，强符号找不到则报错退出。

**不支持**：`DT_REL`（只支持 RELA）、`R_AARCH64_COPY`、TLS 类重定位、`IFUNC`、GNU hash、延迟绑定。

## 8. 调试

### 8.1 常用命令（在主机上）

```sh
aarch64-elf-readelf -lW user/_sh          # 程序头：有没有 INTERP/PHDR，段布局
aarch64-elf-readelf -dW user/_sh          # 动态段：NEEDED、HASH、JMPREL…
aarch64-elf-readelf -rW user/libc.so      # 重定位：类型是否都受支持、目标在哪个段
aarch64-elf-readelf -dW user/libc.so | grep TEXTREL   # 库必须没有
aarch64-elf-objdump -d user/_sh | grep '@plt>'        # 哪些调用走 PLT
aarch64-elf-objdump -s -j .got.plt user/_sh           # GOT 初值
```

### 8.2 错误信息对照

| 信息 | 来自 | 原因 |
|---|---|---|
| `exec: /bin/x: cannot open interpreter /lib/ld.so` | 内核 | 根文件系统里没有 ld.so，fs.img 或 ext2 镜像没装 |
| `ld.so: cannot open /lib/libc.so` | ld.so | 缺库，或 `DT_NEEDED` 写错 |
| `ld.so: undefined symbol foo` | ld.so | 程序用了 libc 没有导出的函数 |
| `ld.so: unsupported relocation type in X` | ld.so | 出现了第 7 节表格以外的类型（例如 `R_AARCH64_COPY`） |
| `ld.so: text relocations are not supported in /lib/X` | ld.so | 库带 `DT_TEXTREL`：有对象没用 `-fPIC` 编译 |
| `ld.so: misaligned segment in X` | ld.so | 段的 vaddr 和 offset 模 4096 不相等 |
| `exec: unresolved dynamic symbol foo` | 内核（路径 B） | 同上，发生在内核加载器里 |
| `exec: relocation into shared text at …` | 内核（路径 B） | 要写进共享代码区的重定位 |
| `usertrap(): … ec=0x0 … elr=0x0` 紧跟 `init exiting` | 内核 | 程序是 ET_DYN，但内核不会动态加载（例如旧版 exec.c），GOT 保持 0，跳到了地址 0 |

### 8.3 判断走的是哪条路径

- 内核日志出现 `exec: dynamic /bin/x, libc.so base=…`：走的是路径 B。
- 没有这行但程序正常运行：走的是路径 A（ld.so）。`vmmap` 里 libc 在 `0x10_0000_xxxx`。
- 静态构建（`DYNAMIC_USER=0`）：程序是 `ET_EXEC`，两条路径都不经过。

## 9. 常见问题

**为什么不同程序里 libc 的基址不一样？**
- 路径 B：基址是"主程序末尾向上取整到页"，比如 login 是 0x2000，sh 是 0x3000。
- 路径 A：基址由 mmap 区当时的空闲位置决定，通常每次都是 `0x10_0000_1000`（第 0 页被 ld.so 读 ELF 头时暂用，之后释放）。

两种情况都不影响共享，因为代码页内容与装载地址无关。

**程序可以有文本重定位，库却不行？**
用户程序以 `-fno-pie` 编译、`-pie` 链接，只读段里的指针表需要 RELATIVE 重定位，所以带 `DT_TEXTREL`（usertests 就是这样）。程序是 exec 装进来的私有可写副本，改了没关系；库的代码页是所有进程共用的只读页，不能改。

**为什么不做延迟绑定？**
延迟绑定需要 PLT0 解析入口和运行时的符号查找服务（glibc 的 `_dl_runtime_resolve`）。xv6 的程序都很小，启动时一次性绑定更简单：一个 `echo` 只需要 3 条，libc 也只有 74 条。

**ld.so 自己怎么做到不需要重定位？**
`-fPIC -fvisibility=hidden` 加 `-Bsymbolic`：所有对自身代码和数据的访问都是 PC 相对的，链接器不需要留下任何 GOT 项。唯一的例外是带指针初值的全局变量，ld.so 刻意避免了这种写法，所以 `readelf -r user/ld.so` 显示没有重定位。

## 10. 与 Linux 的对比

| | xv6-aarch64 | Linux / glibc |
|---|---|---|
| 解释器 | `/lib/ld.so`，约 450 行 C | `ld-linux-aarch64.so.1` |
| 参数传递 | x0/x1/x2 = argc/argv/auxv | 全部在栈上（argc、argv、envp、auxv） |
| auxv | PHDR/PHENT/PHNUM/PAGESZ/BASE/ENTRY | 还有 HWCAP、RANDOM、EXECFN、SYSINFO_EHDR… |
| 绑定 | 急切绑定 | 默认延迟（`-z now` 时急切） |
| 共享方式 | 页缓存 + mmap MAP_PRIVATE + COW | 相同 |
| 地址随机化 | 无 | ASLR |
| 其他 | 无 dlopen、TLS、IFUNC、版本符号 | 都有 |

---

## 11. 当前源码树的实现：`/lib/ld-xv6.so`

`rpi3-dynmodel` 工作区里的实现（`user/ldso.c` 360 行，加上 `kernel/fs/exec.c`、`Makefile`、`mkfs/mkfs.c` 的修改）走的是同一条 Linux 路线：内核只映射程序和解释器，libc 的加载和重定位都在用户态完成。但它的装载方式更简单：**匿名 `mmap` + `pread`，不从页缓存映射文件**（最初的版本用 `sbrk` 把 libc 接在栈后面，现在已改为 mmap）。本节按执行顺序分析，最后列出发现的问题。下面的数字取自你 Mac 上这次构建的二进制。

### 11.1 构建与安装

```make
USER_LD_MODE = -pie -dynamic-linker /lib/ld-xv6.so        # 程序头里写 PT_INTERP
$U/ld-xv6.so: $U/ldso.pic.o $U/usys.pic.o
	$(LD) $(LDFLAGS) -shared -Bsymbolic -e ldso_start -o $@ $^
fs.img: ... mkfs/mkfs fs.img -L $U/libc.so -I $U/ld-xv6.so ...  # -I：把解释器放进 /lib
ext2root-image: ... echo "write $U/ld-xv6.so lib/ld-xv6.so"
```

- **组成**：`ld-xv6.so` 只由 `ldso.pic.o` 和 `usys.pic.o` 链成，用到的只是 libc 的 `__syscall` 网关。它在 libc 之前运行，不能依赖 libc。
- **`-Bsymbolic`**：所有对自身符号的引用在链接时就绑定，不经过 GOT/PLT。
- **入口**：`-e ldso_start` 让 C 函数直接作为入口，没有汇编 `_start`。
- **mkfs**：新增 `-I` 选项，把解释器写进 `/lib`。

`readelf` 验证：

```
$ readelf -hlrW user/ld-xv6.so
  Type: DYN (Shared object file)      Entry point: 0x750 (= ldso_start)
  LOAD 0x000000 vaddr 0x0     filesz 0xc3e  R E
  LOAD 0x000c40 vaddr 0x1c40  filesz 0xe0   RW     (.dynamic)
  There are no relocations in this file.        ← 关键：不需要自重定位
$ nm user/ld-xv6.so
  ldso_start memcpy memset __syscall  (T)   parse_dynamic lookup relocate … (t)
```

`ld-xv6.so` **没有任何重定位**，所以内核把它装到任意基址都能直接运行，也就不需要像 glibc 的 `ld.so` 那样先重定位自己。代价见 11.8 第 3 条。

### 11.2 内核这一半：exec

和改造前相比，`exec.c` 删掉了约 460 行：内核里的 `parsedynamic`、`relocateimage`、符号查找，以及第一步的 libc 代码页缓存全部去掉，只留下：

1. **`readinterp()`**：遍历程序头找 `PT_INTERP`。读出路径，必须以 NUL 结尾、不超过 128 字节，并且只能有一个。**ET_DYN 程序没有 PT_INTERP 时直接拒绝**，报 `exec: dynamic /bin/x has no valid PT_INTERP`。
2. **`loadimage(main, base 0)`**：把主程序的 PT_LOAD 装到 VA 0，得到私有副本。
3. **`loadimage(interp, interpbase = PGROUNDUP(sz))`**：把 `ld-xv6.so` 装在主程序之后，同样是私有副本，由内核分配页并 `loadseg` 读入（390cecc 起整页来自文件的页改为映射页缓存的页，见第 25 节）。新加的检查 `base + minstart >= PGROUNDUP(*psz)` 防止两个镜像重叠。
4. **入口**：`initial_entry = interpbase + e_entry`（即 `ldso_start`），并打印 `exec: /bin/sh -> interpreter /lib/ld-xv6.so`。
5. **建立初始栈**：参数字符串之后，压入一张连续的表，**布局与 Linux 相同（只是 argc 不在栈上）**：

```
sp → argv[0] … argv[argc-1]  NULL      ← x1 指向这里；x0 = argc（系统调用返回值）
     envp[0] = NULL                    ← 空环境
     AT_PHDR  (3)  mainbase + e_phoff
     AT_PHENT (4)  56
     AT_PHNUM (5)  e_phnum
     AT_PAGESZ(6)  4096
     AT_BASE  (7)  interpbase          ← ld-xv6.so 没用到它（不做自重定位）
     AT_ENTRY (9)  mainbase + e_entry  ← main
     AT_NULL  (0)  0
```

`ustack` 数组扩大成 `MAXARG + 18`，用来容纳这些额外的字。`ldso_start` 用 `argv + argc + 2` 找到 auxv：跳过 argv 末尾的 NULL 和空的 envp。

### 11.3 ld-xv6.so 这一半：`ldso_start(argc, argv)`

```
ldso_start(argc, argv)                         ← 普通 C 函数，栈帧 0x530 字节
 ├─ aux = argv + argc + 2；扫描出 PHDR/PHENT/PHNUM/ENTRY，缺任何一项则 fail("invalid auxiliary vector")
 ├─ main_image(&main, phdr, phnum)             主程序基址视为 0
 │    └─ PT_DYNAMIC → parse_dynamic()：NEEDED/HASH/STRTAB/SYMTAB/RELA/JMPREL…；nsyms = hash[1]
 ├─ 检查：DT_NEEDED 恰好 1 个，且等于 "libc.so"
 ├─ load_libc(&libc)
 │    ├─ fd = open("/lib/libc.so")
 │    ├─ pread ELF 头；pread 程序头（最多 16 个）
 │    ├─ maxend = max(p_vaddr + p_memsz)       libc：0xa7f8 + 0x3c0 = 0xabb8
 │    ├─ base = mmap(0, 0xb000, RWX, MAP_PRIVATE|MAP_ANONYMOUS)
 │    │      独立 VMA，自顶向下分配，首次落在 MMAP_TOP - 0xb000 = 0x3fefff5000
 │    │      页在 pread 写入时才缺页分配，先清零
 │    ├─ 对每个 PT_LOAD：pread(fd, base + p_vaddr, p_filesz, p_offset)   .bss 自然为 0
 │    └─ close(fd)；parse_dynamic(libc)
 ├─ relocate(&libc, &main, &libc)              先 libc：74 条 JUMP_SLOT
 ├─ relocate(&main, &main, &libc)              再主程序：RELATIVE + JUMP_SLOT/GLOB_DAT
 ├─ write(2, "ld.so: relocated libc.so in user space\n")
 └─ status = main(argc, argv)；exit(status)
```

**符号查找**（`lookup`）：在动态符号表上**线性扫描**（`DT_HASH` 只用来取符号个数 `nchain`），顺序是主程序在前、libc 在后，所以程序可以覆盖 libc 的函数。弱符号找不到时取 0。libc 有 212 个全局函数，74 个 JUMP_SLOT 槽，每次 exec 大约要做 74 × 212 / 2 ≈ 7800 次字符串比较，对 xv6 的程序规模可以接受。

**支持的重定位**：NONE、RELATIVE、ABS64、GLOB_DAT、JUMP_SLOT，和第 7 节相同。遇到其他类型、越界写或找不到强符号，就报 `ld.so: relocation failed` 并以 127 退出。

### 11.4 /bin/sh 的地址空间（按这次构建推算）

```
0x0000       ┌──────────────────────────┐
             │ sh 代码 R-X 0..0x1ab9     │  exec 装入（私有）
             │ sh 数据 RW 0x2ac0..0x2e10 │  ld-xv6 改写其 GOT
0x3000       ├──────────────────────────┤  interpbase = PGROUNDUP(0x2e10)
             │ ld-xv6.so 代码/数据        │  exec 装入（私有），0x3000..0x4da8
0x5000       ├──────────────────────────┤
             │ 保护页                     │
0x6000       │ 用户栈 4 页                │
0xa000       ├──────────────────────────┤  exec 结束时的 sz = brk 起点
             │ malloc 的堆 …（RW，不可执行）│  sbrk(0) 从这里开始，按需缺页
             ⋮                            ⋮
0x3fefff5000 ├──────────────────────────┤  ld-xv6 mmap(0xb000, RWX) 的返回值
             │ libc 代码 0x0..0x97f2      │  pread 读入（私有），缺页时分配
             │ libc 数据 0xa7f8..0xabb8   │  含 .got.plt，ld-xv6 改写
0x3ff0000000 └──────────────────────────┘  MMAP_TOP
```

exec 装入的页（主程序、ld-xv6.so、栈）用户可读、可写、可执行（属性是 `PTE_NORMAL|PTE_U`）。第 25 节以后，由文件整页提供的页先以只读加 `PTE_COW` 映射页缓存的页，第一次写时由 `cow_break` 复制成私有页，复制出来的页仍是 RWX。libc 所在的 VMA 带 `VM_EXEC`，缺页时 PTE 不带 `PTE_UXN`，也是 RWX。brk 堆按需缺页，页带 `PTE_UXN`，不可执行。

### 11.5 和第一步、和 wip 分支的对比

| | 第一步（内核加载，c0aeb0e） | **ld-xv6.so（当前工作区）** | /lib/ld.so（wip 分支） |
|---|---|---|---|
| 谁加载 libc | 内核 exec | 用户态，匿名 `mmap` + `pread` | 用户态，`mmap` 文件 |
| libc 放在哪 | 主程序之后 | mmap 区顶部 `0x3fefff5000` | mmap 区 `0x10_0000_xxxx` |
| libc 代码页 | 跨进程共享（内核缓存） | **每个进程一份** | 共享（页缓存） |
| libc 页属性 | 代码只读 | 全部 RW+X | 代码只读，数据 COW |
| fork | 整页复制（共享页除外） | 写时复制（`uvmcopy` + `dup_mmap`） | 写时复制 |
| 依赖 | 只有 libc.so | 只有 libc.so | 多个，在 /lib 下搜索 |
| 符号查找 | 线性扫描 | 线性扫描 | SysV 哈希 |
| 自重定位 | — | 不需要（依赖“无重定位”） | 有（RELATIVE） |
| 需要的内核功能 | 无 | `pread`、匿名 `mmap` | mmap、页缓存、COW |
| 没有 PT_INTERP 的 ET_DYN | 支持 | **拒绝** | 走内核兼容路径 |

`ld-xv6.so` 的优点是对内核要求少：只要匿名 mmap，不需要把文件页缓存映射进用户空间，内核的 `exec` 也是三者中最干净的。代价是丢掉了第一步得到的物理内存共享：每次 exec 后都要多花 11 页放 libc。fork 之后父子靠写时复制共用这些页，直到一方写入。

### 11.6 问题与建议

**1. I-cache 一致性：真机上的隐患（建议优先处理）**

`ld-xv6.so` 用 `pread` 把 libc 的**代码**写进匿名 mmap 页。内核写这些页走的是 `copyout`，也就是数据缓存，之后没有任何 I-cache 维护：
- `exec` 末尾的 `uvmsync_icache(pagetable, sz)` 在 ld-xv6 运行之前就做完了，那时 libc 还没读进来；
- 缺页处理对 `VM_EXEC` 页做的 `sync_icache_page`（`kernel/mm/mmap.c:520`）发生在页刚清零、`copyout` 写入之前，也帮不上；
- `SCTLR_EL1` 没有设置 UCI（bit 26），EL0 无法自己执行 `dc cvau`/`ic ivau`，执行了会陷入。

Cortex-A53 的 I-cache 不会侦听 D-cache。刚写进去的指令可能还在 L1 D-cache 里没写回，取指却从 L2 或内存拿到旧内容（比如 kalloc 填充的垃圾 `0x05`，或上一个使用者留下的代码）。这正是书第 4 章"缓存与 TLB：三个真机故障"中故障二（ls 跳到了不属于它的代码）那一类问题。QEMU 不模拟缓存，所以在 QEMU 里永远看不到。两种修法：

```c
// (a) Linux 的做法：打开 SCTLR_EL1.UCI，让 EL0 自己做缓存维护；ld-xv6 读完 libc 代码段后：
for(uint64 a = base; a < base + textsz; a += 64) asm volatile("dc cvau, %0" :: "r"(a));
asm volatile("dsb ish");
for(uint64 a = base; a < base + textsz; a += 64) asm volatile("ic ivau, %0" :: "r"(a));
asm volatile("dsb ish; isb");
// entry.S：初始化 SCTLR_EL1 时加上 (1 << 26)；也可以加 UCT (1 << 15)，以便读取 CTR_EL0 中的缓存行大小
```

```c
// (b) 内核提供一个系统调用 cacheflush(addr, len)，内部复用 uvmsync_icache 的那段 dc cvau + ic ialluis。
```

**2. libc 是每个进程一份的匿名映射，不跨 exec 共享**
- 每次 exec 后多占 11 页（44 KiB）；fork 时 `dup_mmap` 让父子按写时复制共用，直到一方写入。
- 已修复：最初的版本用 `sbrk` 把 libc 放在堆的起点，用户程序 `sbrk` 负数缩到 libc 以下时会把它一起释放，下一次库调用就出错（usertests 的 `sbrkbugs` 只要求内核不崩溃，所以没发现）。现在 libc 在独立的 mmap VMA 里，`sbrk` 碰不到，brk 堆也因此可以保持不可执行。
- 如果想恢复共享，有两条路：
  - 按 wip 分支的做法，用 mmap 从页缓存映射；
  - 内核保留第一步那样的 libc 代码页缓存，再提供一个"映射共享库代码"的系统调用给 ld-xv6 用。

**3. 没有自重定位，正确性依赖"无重定位"这个构建性质**

目前 `readelf -r` 为空，没有问题。但以后只要在 `ldso.c` 里写一个带指针初值的全局变量（例如 `static const char *paths[] = {"/lib/"};`），链接器就会生成 `R_AARCH64_RELATIVE`。`ld-xv6` 不处理它，指针就会是未重定位的链接时地址，**而且不会报错**。建议任选其一：
- 在 Makefile 里加检查：`$(READELF) -r $@ | grep -q 'no relocations' || (echo "ld-xv6.so must be relocation-free"; exit 1)`；
- 或者在 `ldso_start` 开头用 `AT_BASE` 处理自己 `_DYNAMIC` 里的 RELATIVE，大约 15 行，参考 wip 分支的 `ldso.c`。

**4. 每次 exec 打印两行日志**

内核的 `exec: /bin/x -> interpreter /lib/ld-xv6.so` 和 ld-xv6 写到 stderr 的 `ld.so: relocated libc.so in user space`。shell 里每执行一条命令都会出现这两行，混在程序输出中。建议调试完成后去掉，或者用 `cmdline` 参数控制。

**5. 已有二进制必须重新链接**

`exec` 现在**拒绝**没有 PT_INTERP 的 ET_DYN 程序，但模式戳 `$U/.dynamic-user` 没有改名。从旧的 `--no-dynamic-linker` 切换过来时，如果没有 `make clean`，make 会认为旧二进制是最新的，结果开机时 `/init` 就会报 `exec: dynamic /init has no valid PT_INTERP`，然后 `panic: init exiting`。这次构建的时间戳都是 18:58，说明已经全部重新构建过。可以把戳改个名字（例如 `.dynamic-interp`），让切换时自动重链。

**6. 较小的问题**
- `AT_PHDR = mainbase + e_phoff`，隐含"第一个 PT_LOAD 从文件偏移 0 映射到 vaddr 0"。GNU ld 的 PIE 满足这一点，但更稳妥的做法是用 `PT_PHDR` 的 `p_vaddr`（程序里已经有 PT_PHDR）。
- 只支持一个 `DT_NEEDED`，路径固定为 `/lib/libc.so`；程序头最多 16 个；符号查找是线性的。
- 报错前缀写的是 `ld.so:`，不是 `ld-xv6.so:`，看日志时容易和 wip 分支混淆。
- `AT_BASE` 传了但没有用到。

### 11.7 报错对照（ld-xv6.so）

| 信息 | 来自 | 原因 |
|---|---|---|
| `exec: dynamic /bin/x has no valid PT_INTERP` | 内核 | 旧的 `--no-dynamic-linker` 二进制：需要重新链接 |
| `exec: cannot open interpreter /lib/ld-xv6.so` | 内核 | 根文件系统里没有 ld-xv6.so：检查 `mkfs -I` 或 ext2 镜像 |
| `exec: invalid interpreter /lib/ld-xv6.so` | 内核 | 不是 AArch64 ET_DYN，或段布局与主程序冲突 |
| `ld.so: invalid auxiliary vector` | ld-xv6 | 内核没有压 auxv，或栈布局不对 |
| `ld.so: invalid main dynamic image` | ld-xv6 | 主程序缺 PT_DYNAMIC 或 DT_HASH |
| `ld.so: cannot load /lib/libc.so` | ld-xv6 | DT_NEEDED 不是唯一的 "libc.so"、文件缺失，或 mmap 失败 |
| `ld.so: relocation failed` | ld-xv6 | 不支持的重定位类型、找不到强符号，或越界 |

## 12. 图解：`/bin/echo` 的文件布局与运行时绑定

本节用两张图把前面的内容串起来。图中的偏移、地址和符号值都取自这次构建的 `readelf -h -l -S -d -r --dyn-syms` 与 `objdump -DD user/_echo`，libc 基址 `0x3fefff5000` 是按下文推算的值。

### 12.1 文件布局：头部表、节和段

![_echo 文件布局](images/echo-elf-detail.png)

**怎么读这张图**

- **中间一列**：文件内容按偏移从上到下排列（未按比例），每块都写出了解码后的内容。`.comment` 和 9 个 `.debug_*` 节（`-g` 生成，偏移 `0x4b0`–`0xa3a`）与加载无关，已省略。
- **左侧箭头**：三张“头部表”指向文件里的哪个位置。
  - ELF 头的 `e_entry = 0x2c8` 指向 main，`e_phoff = 0x40` 指向程序头表，`e_shoff = 0xf98` 指向节头表；
  - 程序头（橙色）是给 **exec 和 ld-xv6** 看的，按**段**描述；
  - 节头（蓝色）是给 **ld、readelf、gdb** 看的，按**节**描述。
- **右侧箭头**：文件内部节与节之间的引用。
  - 紫色：`bl` 跳到 PLT，`adrp/add` 取 `.rodata` 中的字符串，这些在链接时已经算好；
  - 红色：PLT 存根读取 GOT 槽，GOT 槽的初值 `0x278` 又指回 PLT0；
  - 青色：`.rela.plt` 的 `r_offset` 指向 GOT 槽，`sym` 指向 `.dynsym`，`.dynsym` 的 `st_name` 指向 `.dynstr`；
  - 绿色虚线：`.dynamic` 的 `{tag, val}` 指向各张表，这是 ld-xv6 找到它们的唯一途径。
- **最右两条色带**：
  - LOAD 段的覆盖范围：LOAD #1 R-X 是文件 `0x000`–`0x358` 映射到 VA 0，LOAD #2 RW- 是 `0x358` 映射到 VA `0x1358`；
  - 三个“指针段” PHDR、INTERP、DYNAMIC 分别指向哪一段内容。

**要点**

1. **加载只看程序头。** `exec` 遍历程序头表，只处理 `PT_LOAD`：用 `vaddr + memsz` 调用 `uvmalloc`，用 `(vaddr, off, filesz)` 调用 `loadseg`。节头表、`.symtab`、`.strtab` 都不在任何 LOAD 段里，`strip` 掉以后程序照样运行。
2. **section 被打包进 segment。** `.interp` 到 `.rodata` 共 8 个节合成 LOAD #1，`.dynamic`、`.got`、`.got.plt` 合成 LOAD #2。链接时没有用 `-z separate-code`，所以只读元数据、代码和常量同在一个 R-X 段，不像典型的 Linux 程序那样拆成 R / R-X / R 三段。
3. **第二个 LOAD 的 VA 不按页对齐。** `0x1358` 不是页的起点，ELF 只要求 `(vaddr - off) % align == 0`（`0x1358 - 0x358 = 0x1000`）。所以 `exec` 去掉了旧版 xv6 的 `vaddr % PGSIZE` 检查，并让 `loadseg` 能从页中间开始写入。`_echo` 的 `FileSiz == MemSiz`，没有 `.bss`；如果有，多出的部分由 `uvmalloc` 分配的零页提供。
4. **INTERP、DYNAMIC、PHDR 不单独加载。** 它们都落在某个 LOAD 段内部，只起“指路”的作用：
   - INTERP 给内核看，指明先装入并运行 `/lib/ld-xv6.so`；
   - PHDR 给 ld-xv6 看，用它和 `AT_PHDR` 相减可以算出主程序基址（这里是 0）；
   - DYNAMIC 也给 ld-xv6 看，是动态链接各张表的目录。
5. **ld-xv6 只能通过 `.dynamic` 找表。** 运行时没有节头可用，所以要靠 `DT_SYMTAB`、`DT_STRTAB`、`DT_HASH`、`DT_JMPREL`/`DT_PLTRELSZ` 和 `DT_NEEDED` 定位。
6. **PLT0 和 `GOT[0..2]` 用不上。** 它们是为惰性绑定保留的。ld-xv6 在程序开始前一次性填好所有 GOT 槽（立即绑定），所以 PLT0 永远不会被执行。如果真的走到 PLT0，它会跳到 `GOT[2]` 中的 0，现象就是 `elr=0` 的异常。

### 12.2 运行时：`exit()` 是怎样绑定到 libc 的

![运行时动态绑定的 8 个步骤](images/echo-dynlink-steps.png)

图中左列是内核和磁盘上的三个文件，中列是进程的虚拟地址空间（地址向下增长），右列是步骤说明。每条箭头都标有步骤序号，按颜色分三个阶段：

| 步骤 | 谁做 | 做什么 |
|---|---|---|
| ① | 内核 `exec` | 读 `/bin/echo` 的程序头，把 LOAD #1 装到 `0x0`、LOAD #2 装到 `0x1358` |
| ② | 内核 `exec` | 发现 `PT_INTERP`，把 `/lib/ld-xv6.so` 装到 `PGROUNDUP(0x14b0) = 0x2000`；分配 1 个保护页和 4 页栈（`0x4000`–`0x9000`），压入 argv、envp 和 auxv（`AT_PHDR=0x40`、`AT_BASE=0x2000`、`AT_ENTRY=0x2c8` 等） |
| ③ | 内核 `exec` | `elr = 0x2000 + 0x750 = 0x2750`（`ldso_start`），`eret` 回到 EL0 |
| ④ | ld-xv6 | 从 `argv + argc + 2` 找到 auxv，用 `AT_PHDR` 扫描程序头找到 `PT_DYNAMIC 0x1358`，读出 `NEEDED`、`SYMTAB`、`HASH`、`JMPREL` |
| ⑤ | ld-xv6 | `open("/lib/libc.so")`，`mmap(0xb000, RWX)` 得到基址 `0x3fefff5000`，`pread` 两个 PT_LOAD；先处理 libc 自己的 74 个 `JUMP_SLOT` |
| ⑥ | ld-xv6 | 处理 `_echo` 的 `.rela.plt`。以 exit 为例：`sym=2` 是 `"exit"`，在主程序里是 UND，于是查 libc 的 `.hash` 和 `.dynsym`，得到 `st_value = 0x400c`，写入 `[0x14a0] = 0x3fefff5000 + 0x400c = 0x3fefff900c`。write、strlen 同理（`0x3fefff8410`、`0x3fefff912c`） |
| ⑦ | ld-xv6 | 以 `(argc, argv)` 调用 `AT_ENTRY = 0x2c8`，即 main |
| ⑧ | 程序 | `bl exit@plt`（`0x2a8`），存根执行 `ldr x17, [0x14a0]` 得到 `0x3fefff900c`，再 `br x17` 进入 libc 的 `exit`，最后 `svc #0` 进入内核 |

**说明**

- **libc 基址 `0x3fefff5000` 是怎么来的。** exec 结束后进程里还没有任何 mmap 区域（旧的已被 `exit_mmap` 卸掉）。ld-xv6 的 `mmap(0, 0xb000, …)` 走 `get_unmapped_area`，在 `[MMAP_MIN, MMAP_TOP)` 里自顶向下找空洞，第一块就是 `MMAP_TOP - 0xb000 = 0x3ff0000000 - 0xb000`。所以这个基址和主程序大小无关，每个动态程序都一样。libc 代码段是 `0x3fefff5000`–`0x3feffff7f2`，数据段从 `0x3feffff7f8` 开始，`.got.plt` 在 `+0xa900`。
- **内核从不查符号。** ①–③ 只负责“按程序头摆字节、建栈、跳到解释器”。符号查找和 GOT 填写全部在 EL0 由 ld-xv6 完成（④–⑥）。
- **绑定只发生一次。** ⑥ 结束后，`_echo` 的 3 个 GOT 槽已经是 libc 的真实地址。此后每次调用都只是“bl 到 PLT，读 GOT，br 跳转”三步，不再经过 ld-xv6。
- **真机注意 I-cache。** ⑤ 中 libc 的代码是通过 `pread` 以数据写入匿名 mmap 页的。在 Cortex-A53 上，执行之前需要先做 I-cache 维护，见 §11.6 第 1 条。

## 13. 图解：fork → exec → ld-xv6.so → main（当前代码）

图由 `tools/exec_ldso_svg.py` 生成，例子是 `/bin/ls`，地址取自当前构建的 `aarch64-elf-readelf -lrd user/_ls user/ld-xv6.so user/libc.so`。

![fork exec ld.so](images/fork-exec-ldso.svg)

| 阶段 | 谁 | 做什么 | 代码 |
|---|---|---|---|
| ① fork | 内核 | `do_clone(SIGCHLD)`，`uvmcopy` 把可写页两边改成 `PTE_RO\|PTE_COW`，`dup_mmap` 连同已重定位的 libc 一起继承，子进程 `x0 = 0` | `kernel/core/proc.c:1408`、`kernel/mm/vm.c` |
| ② exec | 内核 EL1 | 读 ELF 头（ET_DYN → 动态），`readinterp` 取 `PT_INTERP`；`loadimage` 把 ls 放在 0、ld.so 放在 `PGROUNDUP(0x1ac8) = 0x2000`；保护页 + 4 页栈，压 argv / envp / auxv；`exit_mmap` 卸掉旧 libc；`elr = 0x2000 + 0x784`（`ldso_start`） | `kernel/fs/exec.c:217` |
| ③ ld.so | 用户 EL0 | 从 `argv + argc + 2` 读 auxv；按 `AT_PHDR` 找 `PT_DYNAMIC`；`DT_NEEDED` 必须是唯一的 `libc.so`；`mmap` 0xb000 RWX 后 `pread` 两个 LOAD；先重定位 libc（74 个 `JUMP_SLOT`），再重定位 ls（13 个）；调用 `AT_ENTRY` | `user/ldso.c` |
| ④ main | 用户 EL0 | `bl printf@plt` → `ldr x17, [GOT 0x1a48]` → `br x17` 直接进入 libc；`main` 返回后 ld.so 调 `exit` | 程序用 `-e main` 链接，没有 crt0 |

**libc 放在哪：** 用 `mmap(PROT_READ|PROT_WRITE|PROT_EXEC, MAP_PRIVATE|MAP_ANONYMOUS)` 放进独立的 VMA，第一次映射落在 `MMAP_TOP - 0xb000 = 0x3fefff5000`（§11.3、§12.2 已按此更新）。因为 libc 在 mmap 区里，fork 时由 `dup_mmap` 按 COW 继承，exec 时由 `exit_mmap` 卸掉，ld.so 每次 exec 都重新加载。

## 14. 图解：PLT / GOT 与一条 JUMP_SLOT 重定位（`/bin/ls` 的 printf）

图由 `tools/plt_got_svg.py` 生成，数字取自 `aarch64-elf-readelf -SdrW --dyn-syms` 和 `aarch64-elf-objdump -d -s`，libc 基址按 §12.2 取 `0x3fefff5000`。

![PLT/GOT 重定位](images/ls-plt-got.svg)

- **左：** `_ls` 里参与动态链接的节，按两个 PT_LOAD 分组。只读段里是 `.dynsym`、`.dynstr`、`.rela.plt`、`.plt`、`.text`，可写段里是 `.dynamic` 和 `.got.plt`。`"printf"` 没有单独的字符串，它是 `"fprintf"` 的后缀（`.dynstr + 0x20 = 0x340`）。
- **中：** ld-xv6 处理 `.rela.plt` 里 printf 这一条：`r_offset 0x1a48`，`r_info 0x0000_0002_0000_0402` 拆成 sym 2 和 type `R_AARCH64_JUMP_SLOT`，查到 libc 的 `printf = 0x4e8c`，把 `0x3fefff5000 + 0x4e8c = 0x3fefff9e8c` 写进 `0x1a48`。
- **右：** 运行时 `bl 0x4e8` → `printf@plt`（`adrp` / `ldr [x16, #0xa48]` / `br x17`）→ GOT 槽 → libc。GOT 槽的文件初值 `0x4b8` 指向 PLT0，那是给延迟绑定用的，ld-xv6 立即绑定，所以从不走到。

## 15. 图解：`/bin/ls` 的 segment、section 与完整反汇编

图由 `tools/ls_elf_svg.py` 生成。它运行时调用 `aarch64-elf-readelf -lSW` 和 `aarch64-elf-objdump -d -s` 读 `user/_ls`，所以重新构建后再跑一次，图就会跟着更新（也可以用 `READELF=`、`OBJDUMP=` 换工具链，或者把别的程序路径作为参数传进去）。

![_ls 的段、节与反汇编](images/ls-elf-segments.svg)

- **程序头：** 5 项里只有两个 `LOAD` 被 exec 装入。`PHDR`、`INTERP`、`DYNAMIC` 只是指向 LOAD 里某一块的指针，分别给 ld.so（`AT_PHDR`）、内核（`readinterp`）和 ld.so（`parse_dynamic`）用。
- **节表：** 左边的括号标出每个节落在哪个 LOAD。`.comment`、`.debug_*`、`.symtab`、`.strtab`、`.shstrtab` 不进任何段，exec 不读它们。
- **内存：** 第二个 LOAD 的 `vaddr − off = 0x1000`，所以代码和数据不在同一页。`MemSiz − FileSiz = 0x20` 是 `.bss`，由 `uvmalloc` 分配的零页提供。
- **反汇编：** 每条指令按寻址方式着色。紫色是 `bl xxx@plt`，需要 GOT 重定位；绿色是本地 `bl`；蓝色是 `adrp + add`，PC 相对取 `.rodata` 或 `.bss` 的地址。后两种都不需要重定位，所以 `_ls` 只有 13 条 `JUMP_SLOT`，没有 `.rela.dyn`。

## 16. 图解：ELF 头和程序头指向哪里

图由 `tools/ls_elfhdr_svg.py` 生成：ELF 头和程序头用 Python `struct` 直接从 `user/_ls` 解码，节的偏移和 `.dynamic` 各项取自 `aarch64-elf-readelf -SW` / `-dW`。画法参考了 `doc/svg/echo-elf-dyn_loader.svg` 和 `doc/svg/echo-elf-layout.svg`（它们画的是旧构建的 `/bin/echo`）。

![ELF 头与程序头的指向](images/ls-elf-header.svg)

- **两种视图：** 中间一列是文件，也就是链接视图：按偏移从上到下排列各个节，节头表展开写出每一项。右边一列是内存，也就是执行视图：只有两个 LOAD 段，用梯形画出「文件范围 → 虚拟地址」。下方虚线框里的部分不加载。
- **ELF 头（文件 0x00–0x3f）：** 按字段着色。`e_entry = 0x5a8` 是入口的虚拟地址（`main`，ld.so 经 `AT_ENTRY` 调用），`e_phoff = 0x40` 指向程序头表，`e_shoff = 0x21e8` 指向文件末尾的节头表，`e_shstrndx = 25` 指向节名表 `.shstrtab`。
- **程序头 → 段（左侧括号）：** LOAD #1 覆盖 ELF 头到 `.rodata`，原样放到 0x0；LOAD #2 覆盖 `.dynamic` 到 `.got.plt`，从文件 0x900 放到 0x1900，再补 0x20 字节零作为 `.bss`。PHDR、INTERP、DYNAMIC 的括号都落在这两个 LOAD 之内。
- **节头 → 节（左侧蓝线）：** 节头表每一项连回它描述的节。这些只给 ld、readelf、gdb 用，运行时没有人读。`[12] .bss` 是 NOBITS，不占文件空间。
- **节与节之间的引用（右侧）：** `.dynamic` 的 `{tag, val}` 指向各张表（绿色虚线），这是 ld-xv6 的目录：NEEDED 和 STRTAB 指向 `.dynstr`，HASH、SYMTAB、JMPREL、PLTGOT 分别指向 `.hash`、`.dynsym`、`.rela.plt`、`.got.plt`。`.rela.plt` 的 `r_offset` 指向 GOT 槽，`sym` 指向 `.dynsym`（青色）。`.plt` 的桩读 GOT 槽（红色）。
- **为什么只加载两项：** exec 的 `loadimage` 只处理 `PT_LOAD`。其余三个程序头指向的范围已经在 LOAD 里面，它们只是指针，其中 INTERP 由内核在加载前直接从文件读出。调试信息、`.symtab` 和节头表不在任何 LOAD 里，所以实际只装入 `0x8f9 + 0x1a8 = 2721` 字节。

## 17. 图解：exec 怎样把两个 PT_LOAD 读进进程的页

图由 `tools/exec_load_svg.py` 生成，版式参考 rpi3 的 exec-ls 页表图。左边是 `/bin/ls`、`/lib/ld-xv6.so` 和 argv，右边是 exec 栈上的临时变量、新页表和用户页（页内按比例画，虚线框是页缓存的页）。每条线上写的是执行这一步的函数，线下写的是它做了什么。物理地址取自 MMU_TRACE=3 实测（pid 18）。

> 390cecc 起整页来自文件的页直接映射页缓存的页（只读 + `PTE_COW`），见第 25 节；图和下面的步骤已按新做法重画，物理地址取自 pid 18（登录后第二次运行 `ls`）。以前所有页都先 `uvmalloc` 清零，再 `loadseg` 拷贝。

![exec 加载 /bin/ls 的过程](images/exec-ls-load.svg)

- **1–3 读文件头：** `srcopen` 打开文件；`srcread` 把 64 字节 ELF 头读进栈上的 `struct elfhdr` 并检查；`readinterp` 遍历程序头找到 `PT_INTERP`，直接从文件 0x158 读出 `"/lib/ld-xv6.so"`。
- **4 新页表：** `uvmcreate` 分配一页清零的 L1。此时 TTBR0 还是旧页表，失败可以整张丢掉。
- **5–6 第一遍和逐页映射：** `loadimage` 第一遍只读程序头，跳过 PHDR、INTERP、DYNAMIC，把两个 LOAD 记进 kmalloc 的 `ld[]`，算出 `maxend = 0x1ac8`。然后逐页 `image_file_page`：第 0 页只属于 LOAD #1、页内没有 `.bss`，`pcache_exec_page(ip, 0)` 取 ls 的文件页 0（上一个 `ls` 已读入，PA 0x270000），以只读 + `PTE_COW` 映射；第 1 页含 `.bss`，kalloc 一页清零（0x279000）。第一次 `mappages` 时 `walk` 建出 L2、L3。
- **7–8 拷贝私有页：** 第 0 页不拷贝，页内 0x8f9 之后是文件里随后的字节。`loadseg` 跳过 `PTE_COW` 的页，只把 LOAD #2 的 0x1a8 字节写到第 1 页页内 0x900 处，后面 0x20 字节的 `.bss` 已是零。
- **9 解释器：** 对 ld-xv6.so 以 `base = 0x2000` 重复第 5–8 步。它没有 `.bss`，代码段和数据段都整页来自文件页 0，VA 0x2000 和 0x3000 映射同一个页缓存页 0x3A5000，所有动态程序共用。
- **10–12 栈和提交：** `uvmalloc(0x4000, 0x9000)` 分配保护页和栈，`uvmclear` 去掉保护页的 `PTE_U`。`copyout` 把字符串、argv、envp 和 auxv 写到栈顶。最后设置 `elr = 0x2784`、`sp = 0x8f60`，`switchuvm` 把新 L1 装进 TTBR0，旧页表交给 `uvmfree`。

## 18. 图解：两个 LOAD 里的内容，以及 ld-xv6 怎样填 printf 的 GOT 槽

图由 `tools/ls_ldso_printf_svg.py` 生成。所有内容都从 `user/_ls` 和 `user/libc.so` 读出：`.dynsym`、`.rela.plt`、`.got.plt` 用 `struct` 解码，其余用 readelf/objdump。libc 的基址 0x3fefff5000 是 ld-xv6 的 `mmap` 放置它的位置。

![LOAD #1 / LOAD #2 内容与 printf 的动态重定位](images/ls-ldso-printf.svg)

- **LOAD #1（VA 0x0，R E）：** 第一行是 ELF 头、程序头、`.interp`、`.hash`，以及 `.dynsym` 全部 15 项和 `.dynstr` 全部字符串。第二行是 `.rela.plt` 全部 13 项和 `.plt`（PLT0 加上展开的 `printf@plt` 桩）。下面是 `.text` 的完整反汇编，main、fmtname、ls 共 188 条，5 处 `bl printf@plt` 用红框标出。最后一行是 `.rodata` 的字符串。
- **LOAD #2（VA 0x1900，RW）：** `.dynamic` 的 13 项及各自指向的表；`.got[0] = 0x1900`；`.got.plt` 的 16 个槽，每槽列出文件初值（保留的 3 个槽是 0，其余是 `0x4b8` = PLT0）和 ld-xv6 写入后的 libc 地址；最后是 `.bss`。
- **libc 一列（第 4、5 步）：**
  - **`load_libc`：** 先 `open("/lib/libc.so")`，用 `pread` 读 ELF 头和 3 个程序头。算出 `maxend = 0xa7f8 + 0x3c0 = 0xabb8`，调用 `mmap(0, 0xb000, RWX, PRIVATE|ANON)` 得到 base 0x3fefff5000。再用两次 `pread` 把两个 LOAD 读到 `base + vaddr`：LOAD #1 读 0x97f2 字节；LOAD #2 读到 0x3fefffF7f8，共 0x374 字节，`.bss` 不读，匿名页本来就是零。最后对 `base + 0xa7f8` 处的 `.dynamic` 调用 `parse_dynamic`。
  - **libc 的两个 LOAD 段：** 按运行时地址画出，包括 `.dynsym`（225 项，标出 [11] printf 和 [90] write）、`.rela.plt`（74 项）、`write@plt` 桩、`.text`（printf 和 putc 的反汇编），以及 `.dynamic`、`.got`、`.got.plt`（每个槽写入前后的值）。
  - **`relocate(&libc)`，以 write 为例：** 调用链是 printf → vfdprintf（static）→ putc（static）→ `bl write@plt`。write 是导出函数，所以 libc 调用自己也要经过 PLT 和 GOT。这一项的 `r_offset` 是 0xaa08，`sym` 是 90。查找时 `lookup(main)` 没找到，`lookup(libc)` 找到 [90]，value 为 0x3410。最后 `*(base + 0xaa08) = base + 0x3410`，也就是 `*0x3feffffa08 = 0x3fefff8410`。和 ls 不同，这里写入的地址也要加上 libc 的 base，因为 libc 被放在 0x3fefff5000，而不是 0。被修改的是 libc 的 `.got.plt`，`.dynsym` 本身没有变。
  - **libc 的 `.got[0]`：** 值是 0xa7f8，是链接时的地址。libc 没有 RELATIVE 重定位，所以这个值不会被加上 base；好在运行时也没有代码读它。
- **printf 这一项（红色路径）：**
  - `.rela.plt` 第 2 项：`r_offset 0x1a48`，`r_info` 的高 32 位是符号序号 2。
  - `.dynsym[2]`：UND GLOBAL，`st_name 0x20`。
  - `.dynstr` 0x20 处是 `"printf"`，它就是 `"fprintf"` 去掉第一个字节，两者共用后缀。
  - `resolve` 先在主程序里 `lookup`，`.dynsym[2]` 是 UND，被跳过，没找到。再到 libc 里 `lookup`：从 [1] 开始逐项比较名字，在 [11] 找到 `printf`，value 是 0x4e8c。
  - `*where = 0x3fefff5000 + 0x4e8c = 0x3fefff9e8c`，覆盖 GOT 槽 0x1a48 原来的 0x4b8。
- **libc 里的 printf（右列）：** 一共 23 条指令，92 字节。它先把 `x1..x7` 存进栈上的寄存器保存区，然后按 AAPCS64 构造 `va_list`：`__stack = sp+0x90`、`__gr_top`、`__vr_top`、`__gr_offs = −56`、`__vr_offs = 0`。接着设 `w0 = 1`（stdout），`bl vfdprintf`。`vfdprintf` 是 LOCAL 符号，所以是直接 PC 相对调用，不经过 PLT。
- **顺序：** `relocate(&libc)` 先修 libc 自己的 74 项，再 `relocate(&main)` 修 `/bin/ls` 的 13 项。全部在调用 `main` 之前完成，也就是立即绑定，所以 PLT0 和 `GOT[0..2]` 用不到。运行时 `bl printf@plt` 执行 `adrp x16, 0x1000; ldr x17, [x16, #0xa48]; br x17`，直接跳进 libc，不再经过 ld.so。

## 19. 图解：第 6、7、8 步的字节

图由 `tools/ls_reloc_bytes_svg.py` 生成，字节全部用 `struct` 从 `user/_ls` 和 `user/libc.so` 读出。它把第 18 节里 printf 的红色路径展开到逐个字节。

![printf 重定位的字节级过程](images/ls-reloc-bytes.svg)

- **第 6 步：** `.rela.plt` 第 2 项在 `0x380 + 1×24 = 0x398`，共 24 字节，拆成三个字段：
  - `r_offset = 0x1a48`：要写的 GOT 槽；
  - `r_info = 0x2_00000402`：低 32 位是类型 1026（JUMP_SLOT），高 32 位是符号序号 2；
  - `r_addend = 0`。

  这些是链接器写进文件的，位于只读的 LOAD #1，ld.so 只读不改。
- **第 7 步（resolve）：**
  - `.dynsym[2]` 在 `0x1b8 + 2×24 = 0x1e8`：`st_name 0x20`，`info 0x12`（GLOBAL、FUNC），`shndx 0`（UND），`st_value 0`。
  - `.dynstr` 的 `0x320 + 0x20 = 0x340` 处是 `"printf\0"`，它和从 0x33f 开始的 `"fprintf"` 共用同一串字节。
- **lookup 的流程：** 从 `i = 1` 开始循环：读 `.dynsym[i]`；如果是 UND 或 LOCAL 就 `i++`；否则用 `strtab + st_name` 取出名字，和要找的名字比较；相等就返回 `base + st_value`，扫完都没找到就返回 0。
- **为什么拿到名字还要再找一次：** `resolve` 读的是 ls 自己的 `.dynsym[2]`，它只说明 ls「需要一个叫 printf 的函数」，`shndx` 是 UND，`st_value` 是 0，里面没有地址。地址只记录在定义它的映像里，也就是 libc 的 `.dynsym[11]`。两边的序号不同（2 和 11），也不共用同一张表，唯一能把它们对上的就是名字字符串。所以 `lookup` 要拿着这个名字，到各个映像的 `.dynsym` 里逐一比较：先查 main，再查 libc，主程序里定义的同名符号优先。正因为链接时只记名字，不记地址，libc 里 printf 的位置变了，ls 也不需要重新链接。
- **第 7 步（lookup）：**
  - `lookup(main)` 逐项检查 ls 的 14 个符号。其中 13 个是 UND，直接 `continue`；`[13] _stack` 拿来比较，第 0 个字节就不同。`[2]` 的名字恰好是 `"printf"`，但它是 UND，所以也被跳过，结果是没找到。
  - `lookup(libc)` 从 libc 的 `.dynsym`（文件 0x788，共 225 项）的 [1] 开始，逐项用 `streq` 比较名字。图里列出了每一项在第几个字节和 `"printf"` 不同。到 `[11]`（文件 0x890）名字相等：`st_name 0x450` 指向 libc `.dynstr` 0x20f0 处的 `"printf"`，`shndx 6` 是 `.text`，`st_value 0x4e8c`。找到后立即返回，后面的项不再比较，也没有用到 `.hash` 的桶。
- **第 8 步：**
  - `value = 0x3fefff5000 + 0x4e8c + 0 = 0x3fefff9e8c`。
  - `*(uint64 *)0x1a48 = value`：GOT 槽的 8 个字节从 `b8 04 00 00 00 00 00 00` 变成 `8c 9e ff ef 3f 00 00 00`。

  `printf@plt` 的指令不变，只是之后 `ldr x17, [x16, #0xa48]` 读到的是新值。

## 20. 图解：匿名内存 + pread 与私有文件映射的区别

![匿名内存 + pread 对比私有文件映射](images/anon-vs-filemap.svg)

（`python3 tools/anon_vs_filemap_svg.py` 生成，页数读自 `user/libc.so`。）

三栏讲的都是 ld-xv6 怎么把 **libc.so** 装进进程（ld-xv6 自己和主程序由内核 `exec` 装入，不在图里；第 25 节起 `exec` 也把它们的文件页映射成页缓存的页）：

- **A 栏**：cd17b70 之前真正运行的代码。
- **B 栏**：一个从未提交过的假设——ld-xv6 已改用文件映射，但内核的私有文件缺页还是旧的「每次 `kalloc` 再拷」。
- **C 栏**：cd17b70 起的现状。

cd17b70 同时改了用户态和内核，历史上是从 A 直接到 C；B 只用来把两件事拆开讲。B、C 第 1 步的两次 mmap 和现在 `load_libc` 的实际调用相同：先 `mmap(0, 0xb000, R|X, MAP_PRIVATE, fd, 0)` 预留整个镜像（这一步就是代码段的映射），再用 `MAP_FIXED` 把数据页映射成可写。

A、B 两种做法都要把 libc 的镜像从块缓存拷一份到每个进程的私有页，拷贝次数一样。它们的区别有三点：

- **谁来拷、什么时候拷**：匿名内存由 ld-xv6 自己用 `pread` 一次把 11 页全读进来，而且每页先被缺页处理清零一次再被覆盖；私有文件映射由内核在缺页时用 `file_fill_page` 读，用到哪页读哪页。
- **内核知不知道页的来源**：匿名 VMA 的 `vm_file = 0`，内核只知道「一段要清零的内存」；文件映射的 VMA 记着 `libc.so` 和页号。
- **能不能共享**：只有知道来源，才可能像 Linux 那样让读缺页直接映射页缓存里的那一页（C 栏），代码页全系统一份，只有写 GOT 的数据页按写时复制变成私有。B 栏假设的是改动前的内核：`handle_mm_fault` 的私有分支不查页缓存，所以和 A 栏一样不共享；第 21 节让私有文件映射的读缺页走 `shared_page_get` 那套页缓存，写缺页再复制，得到 C 栏。

## 21. 实现：私有文件映射的读缺页走页缓存，libc 代码全系统一份

### 21.1 页缓存（pcache）和块缓存（bcache）的区别

![页缓存与块缓存](images/pcache-vs-bcache.svg)

（`python3 tools/pcache_vs_bcache_svg.py` 生成。图里画的是 603ee74 之前：`read()`/`write()` 只走块缓存，页缓存只给 mmap；改之后的样子见第 24 节的 pcache-rw-603ee74.svg。）

两者都是内核里的「文件内容在内存里的副本」，但层次、单位和用途都不同。下表是现在（603ee74 之后）的情况，和图里改之前不同的是页缓存的索引、容量和使用者：

| | 块缓存 bcache（`kernel/fs/bio.c`） | 页缓存 pcache（`kernel/mm/mmap.c`） |
|---|---|---|
| 缓存的是什么 | 块设备上的一个块 | 某个文件（或共享匿名对象）的一页 |
| 索引 | (dev, 块号) | (dev, inum, 文件内页号)；匿名共享内存用 shm_object |
| 单位 | 设备块大小：512 B（整卡扇区）、1 KB（xv6fs）、4 KB（ext2） | 一个 4 KB 物理页 |
| 容量 | 固定 `NBUF = 64` 个 buf，LRU 复用 | 不固定：占用空闲内存，不够时由 `pcache_reclaim` 回收空闲页 |
| 谁用 | 所有文件系统读写的底层：目录、inode、日志，以及文件数据 | mmap，以及普通文件的 `read()`/`write()`（第 24 节） |
| 能不能映射给用户进程 | 不能：buf 是内核临时借用的，`brelse` 后可能装别的块 | 能：PTE 直接指向这一页 |
| 并发 | 每个 buf 一把 sleeplock，一次一个使用者 | 只读页可同时被多个进程的 PTE 映射（mapcount） |
| 和磁盘的一致 | bwrite / 日志提交 | 共享映射的脏页在 msync、munmap、exit 时写回 |

数据的流向是：磁盘 →（`bread`）→ bcache 的块 →（`read_at`，即 `file_fill_page`）→ pcache 的页 →（PTE）→ 进程。所以页缓存的内容是从块缓存拷过来的，页缓存在块缓存之上。现在 xv6 的 `read()`/`write()` 也走页缓存（第 24 节）；不同的是文件数据仍会在块缓存里多存一份，Linux 的块缓存只剩元数据。

### 21.2 改了什么

内核（`kernel/mm/mmap.c`、`kernel/mm/vm.c`、`include/kernel/page.h`）：

1. **读缺页**：`__handle_mm_fault` 新增「私有文件映射、读访问」分支。它调用 `shared_page_get` 拿到页缓存里的那一页（没有就从文件读一次），再对它 `get_page`，然后把 PTE 设成只读；如果 VMA 可写，再加上 `PTE_COW`。
2. **计数约定**：`mapcount` 统计映射这一页的所有 PTE，共享和私有都算，最后一个映射消失时释放；私有 PTE 另外还持有一个页引用，所以 `page_count = 1（缓存）+ 私有 PTE 数` ≥ 2。这样现成的 `cow_break` 永远会复制，不会走「最后一个共享者，原地改可写」那条路去改缓存。
3. **反向指针**：页缓存的页打上 `PG_pcache`，`struct page` 的 `freelist` 字段指向它的 `pcache_page`（相当于 Linux 的 `page->mapping`）。新增的 `put_user_page` 会先 `put_page`，再对 `PG_pcache` 页做 `pcache_put`。三处释放私有用户页的地方都改用它：
   - `cow_break` 复制之后；
   - `zap_range`（munmap、exit）；
   - 缺页竞争失败时撤销。

   fork（`dup_mmap`）复制私有 PTE 时改用 `get_user_page`，同时增加页引用和 `mapcount`。
4. **统计**：`/proc/meminfo` 新增三行：
   - `PageCache`：当前在缓存里的页数；
   - `PcacheFilled`：累计从文件读进缓存的页数；
   - `PcachePrivMap`：累计由私有映射直接映射缓存页的缺页次数。

   后来又加了第四行 `PcachePrivCopy`：私有映射里页还不在就先被写、于是从缓存页复制的缺页次数（见第 22 节）。

用户态（`user/ldso.c` 的 `load_libc`）：

- 不再用「匿名 mmap 加 pread」，改成和 Linux 的 ld.so 一样按段映射文件：
  1. `mmap(0, 0xb000, R|X, MAP_PRIVATE, fd, 0)`：占住整个映像，同时也就是代码段（LOAD #1 的 vaddr 等于文件偏移）；
  2. `mmap(base + 0xa000, 0x1000, R|W, MAP_PRIVATE|MAP_FIXED, fd, 0x9000)`：数据段（`.dynamic .got .got.plt .data`）；
  3. 把 `.bss` 所在页里 `p_filesz` 之后的部分清零；`.bss` 如果超过这一页，再补匿名页。
- 基址仍然是 `0x3fefff5000`，第 13–19 节的地址都不变。
- libc 不再是 RWX：代码段只读可执行，数据段可读写但不可执行。

### 21.3 一次 printf 绑定现在怎样经过页缓存

- **ld-xv6 读 libc 的 `.dynsym` / `.dynstr`**：读缺页命中页缓存，PTE 只读，不拷贝。
- **relocate 写 `.got.plt`（0x3feffffa08 等）**：写到只读 + `PTE_COW` 的页上，触发 `cow_break`，复制出这一页的私有副本，再对缓存页调用 `put_user_page`。
- **ls 执行 `printf`（libc 代码页）**：取指缺页命中页缓存，和 sh、cat 等进程共用同一个物理页。

### 21.4 页缓存共享的过程

![页缓存共享的过程](images/pcache-share.svg)

（`python3 tools/pcache_share_svg.py` 生成。）

上图跟着 libc 的两页走了 8 步：代码页 P4（`printf` 所在的文件第 4 页）和数据页（文件第 9 页，映射在 `base + 0xa000`）。

- **代码页 P4：**
  - 第一个用到它的进程读缺页，不命中，从块缓存读进页缓存；
  - 之后的进程（以及 fork 出的子进程）只让 PTE 指向它，`mapcount` 和 `page_count` 各加 1，不拷贝；
  - 每个进程退出时两项计数各减 1，最后一个映射消失时这一页离开页缓存。
- **数据页：** ld-xv6 先写它（清 `.bss` 尾部）。cd17b70 时这次写缺页直接走私有分支，`kalloc` 之后 `file_fill_page`，文件页不进页缓存。现在改成 Linux `do_cow_fault` 的做法：先用 `shared_page_get` 把文件第 9 页读进页缓存，再复制出私有页（第 22 节）。两种做法私有页都是每个进程一份，fork 之后按普通的写时复制处理。

### 21.5 测试（QEMU raspi3b）

- 登录后连续运行 `cat /proc/meminfo`、`ls`、`echo`，以及管道 `ls /bin | wc`：
  - `PageCache` 稳定在 6 页，即 libc 实际被用到的代码页；
  - `PcacheFilled` 只缓慢增长：所有进程都缓存命中，只有缓存页在没人映射时被释放后才重新读入；
  - `PcachePrivMap` 随进程数增长。
- 以下测试全部通过：
  - `mmaptest`：43 项全过，包括 file private 的五项：内容正确、末页尾部为零、写入不回文件、偏移、拒绝非对齐偏移；
  - `cowtest`；
  - `forktest`；
  - `clonetest`：含 vfork 加 exec；
  - `posixtest`；
  - `threadtest`。
- 跑完之后 `PageCache` 回到 6 页，没有泄漏。

## 22. 图解：xv6 的 mmap——调用时只建 VMA，缺页时才分配

![xv6 的 mmap](images/xv6-mmap.svg)

（`python3 tools/xv6_mmap_svg.py` 生成。例子是 /bin/sh 里 ld-xv6 映射 libc 的两个 VMA，再加一个匿名 mmap。）

图右下画出了三个 VMA 的页最终落在哪里：
- **libc 代码页**：代码 VMA 的 PTE 读缺页后指向页缓存里的页（只读加 `PTE_COW`），sh 和 ls 共用同一批页，mapcount = 2；
- **libc 数据页**：私有页。清 .bss 尾时写缺页，页还不在：先把文件页读进 pcache，再 `kalloc` 一页复制过来；
- **匿名页**：第一次访问时 `kalloc` 再清零。

后两种私有页都不进 pcache；数据页对应的文件页留在 pcache 里，下一个进程或 `read()` 可以直接命中。

**① `mmap()` 调用时，只登记不分配：**

1. `sys_mmap`（`kernel/fs/sysfile.c`）先用 `fget(fd)` 从 `files->fd[fd]` 取出 `struct file`，然后调用 `do_mmap`。
2. `do_mmap`（`kernel/mm/mmap.c`）做这些事：
   - 检查参数，把 prot 换成 `vm_flags`，在 `mmap_lock` 下定地址：`MAP_FIXED` 先 `__do_munmap` 腾位置，否则 `get_unmapped_area` 从 `MMAP_TOP` 往下找空洞；
   - 从 `vma_cache` 分配一个 `vm_area_struct`，填好 `vm_start`、`vm_end`、`vm_flags`、`vm_pgoff`，并用 `vm_file = filedup(f)` 让 VMA 自己持有文件引用；
   - 设备文件调用 `f_op->mmap`；共享匿名映射调用 `shm_create`；
   - 最后 `vma_link` 按地址插入 `vm->mmap` 链表。
3. 回到 `sys_mmap`，`fileclose(f)` 放掉 `fget` 拿的那份引用，所以 mmap 之后 `close(fd)`，映射仍然有效。

整个过程既不碰页表，也不碰页缓存，所以 mmap 一个 1 GB 文件，MemFree 不变。（`MAP_POPULATE` 例外：它会在返回前逐页缺页。）

**② 例子：ld-xv6 按段映射 libc.so（`load_libc`）。** 用的全是 `MAP_PRIVATE` 文件映射，不再是「匿名内存 + pread 拷贝」：

1. `mmap(0, 0xb000, R|X, MAP_PRIVATE, fd, 0)` 预留整个镜像。代码段的 va 等于文件偏移，所以这一步就已经是代码段的映射。
2. `mmap(base+0xa000, 0x1000, R|W, MAP_PRIVATE|MAP_FIXED, fd, 0x9000)` 映射数据段：`__do_munmap` 先切掉镜像的最后一页，再建一个 rw-p、`vm_pgoff = 9` 的 VMA。
3. 清零 .bss 在最后一个文件页里的尾部。这是一次写缺页，页还不在：内核先用 `shared_page_get` 把文件页读进页缓存（命中就不读），再 `kalloc` 一页复制过来，PTE 指向这份私有副本，可写。.bss 超出这一页时，才再映射一段匿名内存。
4. `close(fd)` 之后，VMA 仍然持有 `vm_file`；重定位写 .got，改的是第 3 步得到的私有页。
5. 调用 printf 时取指缺页，走私有文件映射的读缺页：`shared_page_get` 映射页缓存里的那一页，PTE 只读，全系统只有一份。

**③ 第一次访问时缺页，内存这时才涨。** 缺页经过 `usertrap` → `handle_user_mm_fault` → `__handle_mm_fault`：先 `find_vma`，再算 `index = vm_pgoff + (va - vm_start)/4096`，然后按 VMA 的类型分支：

| VMA 类型 | 缺页时做什么 |
|---|---|
| 共享文件映射 | `shared_page_get`：查 pcache，没有就从块缓存读入；PTE 先设只读，第一次写入时改成可写，即标记为脏 |
| 私有文件映射，读 | 映射页缓存里的页，只读加 `PTE_COW`，和别的进程共用 |
| 私有文件映射，写（页还不在） | 先 `shared_page_get` 把文件页读进页缓存，再 `kalloc` 复制成私有页（Linux `do_cow_fault`）；`PcachePrivCopy` 加 1 |
| 私有匿名映射 | `kalloc` + 清零 |
| 共享匿名映射 | 清零的页放进 pcache，key 是 `shm_object` |
| 设备 | `f_op->mmap` 时已经用 `remap_pfn_range` 装好了 PTE，不会缺页 |

和 Linux 的差别：
- **VMA 怎么存：** xv6 用按地址排序的单链表，Linux 用 maple tree。
- **合并：** xv6 不合并相邻的 VMA。
- **页缓存的组织：** xv6 用一个全局哈希，key 是 (inode, 页号)；Linux 是每个 inode 一棵 xarray（`i_mapping`）。
- **匿名页读缺页：** xv6 直接分配一页；Linux 先映射全系统共用的零页。
- **页还不在就先写的私有文件页：** 两边现在一样，都是先进页缓存再复制。以前 xv6 直接 `kalloc` + `file_fill_page`（经块缓存读），文件页不进页缓存。
- **路径命名的文件系统（FAT32、procfs、netfs）：** 缓存页在最后一个映射消失时就释放，先进缓存再复制没有好处，所以这类文件仍走 `kalloc` + `file_fill_page`。
- **内存回收：** xv6 没有回收和 swap。

## 23. 图解：五种 mmap 映射的区别

![五种 mmap 映射](images/mmap-kinds.svg)

（`python3 tools/mmap_kinds_svg.py` 生成。）

- **是否共享**：看两个进程的 PTE 是否指向同一物理页、一方写了另一方能否看见。
- **有没有名字**：看不相关的进程能否找到这块内存——文件和设备靠路径（inode），共享匿名映射只能靠 fork 继承，私有匿名映射谁也找不到。

**ld-xv6 映射 libc 仍是 `MAP_PRIVATE`。** 第 21 节的改动没有把它换成 `MAP_SHARED`，改的是内核里私有文件映射的读缺页：以前 `kalloc` 一页再拷文件（每个进程一份），现在直接映射页缓存里的那一页（全系统一份），写时再复制。

- 代码段：读时共享已经达到 `MAP_SHARED` 的省内存效果；万一被改写（如调试器打断点），也只复制自己那一页。
- 数据段：`.got` / `.data` 要被每个进程各自修改。用 `MAP_SHARED` 的话，所有进程会改同一页，脏页还会写回磁盘上的 `libc.so`，把文件改坏。

Linux 的 ld.so 装载共享库同样用 `MAP_PRIVATE`。

## 24. 实现：read()/write() 走页缓存

![read()/write() 走页缓存：各入口接到页缓存的位置](images/pcache-rw-603ee74.svg)

第 21.1 节那张图里的 ⑤⑥⑦ 三个箭头画的就是这两条路径：⑤ read 从缓存页拷到用户 buf（不命中先经 ② 填页）；⑥ write 写穿到块缓存和磁盘；⑦ 再把写到的已缓存页重读一遍。

xv6fs 和 ext2 上的普通文件，`read()`、`pread()`、`write()` 现在都经过 mmap 用的那份页缓存（`kernel/mm/mmap.c`），mmap 和 read/write 由此看到同一份数据。

| 改动 | 位置 | 做什么 |
|---|---|---|
| 读 | `pcache_read`，由 `generic_file_fread`、`filepread` 调用 | 在 inode 读锁下按页找缓存页，没有就分配一页、经块缓存读入、插入缓存；拷给用户期间 `get_page` 钉住，防止被回收 |
| 写 | `file_write_at` → `pcache_write_refresh` | 照旧写穿到文件系统，再把被写到的缓存页从文件重读一遍。mmap 写回脏页时，源地址就是那一页，跳过 |
| 键 | `file_key` | 从 inode 指针改成 `(dev<<32)\|inum`；`pcache_page.persist = 1`：最后一个映射消失后页仍留着（干净、空闲） |
| 截断 | `filetruncate`、`open(O_TRUNC)` → `pcache_truncate` | 丢掉新文件尾之后的空闲页；还被映射的页，清零超出文件尾的部分 |
| 删除 | `iput` 里 `nlink == 0` 时 | 丢掉这个文件的全部页（它的 inode 号马上会被复用） |
| 卸载 | `fs_umount` → `pcache_purge_dev` | 丢掉该设备的全部页 |
| 回收 | `__alloc_pages` 分配失败时 → `pcache_reclaim` | 丢掉没有映射、没被钉住的空闲页，再试分配 |
| 统计 | `/proc/meminfo` | 新增 `PcacheReadHit`、`PcacheReadFill`、`PcacheReclaim` |

为什么不能再用 inode 指针当键：内存里的 inode 在引用归零后会被 `iget` 拿去装别的文件。以前页缓存只有被映射的页，而映射持有文件、文件持有 inode，所以指针不会被复用。现在没有映射的页也要留着，必须改用在文件存在期间不变的 (dev, inum)。

FAT32、procfs、netfs 这类按路径命名的文件系统没有稳定的 inode 号，仍按旧规则：键是 inode 指针，页随最后一个映射释放，`read()` 不走缓存。

`cow_break` 的那个陷阱仍然被挡住：缓存自己持有的页引用一直保留到页被丢掉，私有 PTE 再各加一个，所以被私有映射的缓存页 `page_count` 至少是 2，`cow_break` 一定复制。

还没做的：
- 文件数据在块缓存里仍会多存一份：Linux 的块缓存只管元数据，数据直接读进页缓存的页；
- `write()` 是写穿的，没有延迟写回；
- 没有预读；
- exec 装主程序和 ld-xv6 仍然用拷贝，不走页缓存（第 25 节已改）。

测试：`user/pcachetest.c`（输出 `pcachetest: OK`）覆盖：
- 先 `write()` 后读，第二次读命中缓存；
- 已有的映射看得到后来的 `write()`；
- 共享映射里的写入立即被 `read()` 读到；
- 私有映射在自己写之前跟随文件，写之后保留自己的副本；
- 截断后再扩大，扩出来的部分读到零；
- 删除后重建同名文件，不会读到旧页；
- `O_TRUNC` 之后的短写。

## 25. 实现：exec 把主程序和 ld-xv6 映射成页缓存的页

![exec 走页缓存](images/exec-pcache.svg)

以前 `exec` 对每个 `PT_LOAD` 先 `uvmalloc` 分配清零页，再用 `loadseg` 把文件内容拷进去。每个进程都有自己的一份程序代码和 ld-xv6 代码。现在 `loadimage` 逐页决定：

| 页的情况 | 做法 |
|---|---|
| 只属于一个 `PT_LOAD`、没有别的段碰到这一页、`(vaddr - off)` 页对齐、页内没有 `.bss` | `pcache_exec_page(ip, 文件页号)` 取页缓存的页，以 `PTE_NORMAL\|PTE_U\|PTE_RO\|PTE_COW` 映射 |
| 段的边缘页（和 `.bss` 或另一个段共用一页）、`.bss`、段之间的空隙 | 和以前一样：`kalloc` 清零，`loadseg` 拷入文件部分 |
| 文件在 FAT32、procfs、netfs 上（没有稳定的 inode 号） | 全部按旧办法拷贝 |

条件和 Linux `elf_map` 一样：页里段外的字节就是文件里相邻的字节（比如代码页尾部是 `.data` 的文件内容），只读，不影响程序。

和页缓存的配合：
- `pcache_exec_page` 在 exec 持有的 `ilock` 下查找或填页，给页加一个页引用和一个映射计数，和私有文件映射的读缺页一样。
- 第一次写这样的页（例如程序写一个不含 `.bss` 的 `.data` 页）触发 `cow_break`：缓存持有自己的引用，`page_count` 至少是 2，所以一定复制，缓存页不被改。ld-xv6 没有重定位项，实测从不写它的数据页，所以它的代码页和数据页（同一个文件页 0）一直被所有动态程序共用。
- 镜像区（`0..sz`）的页现在可能是页缓存的页，所以 `uvmunmap`（exit、exec 换镜像）、`growproc` 缩小堆改用 `put_user_page`，`uvmcopy`（fork）改用 `get_user_page`，映射计数始终正确。
- `/proc/meminfo` 新增 `PcacheExecMap`：exec 映射的缓存页数。

一个坑：`exec` 跑在一页（4 KB）的内核栈上，下面还有整条文件系统读路径。最初把 `PT_LOAD` 表（16 × 56 字节）放在 `loadimage` 的栈上，栈帧从 0xb0 涨到 0x430，加上 `exec` 自己的 0x360，在 QEMU 里登录后第一条命令就 `panic: kerneltrap`（在 `el1sync` 保存寄存器时出错）。现在这张表用 `kmalloc` 分配。

效果和局限：
- 程序代码不到一页时（比如 `cat` 只有 0x4e8 字节），代码页也能共享：页内段外的字节是文件里随后的 `.data`。
- 数据段所在页如果含 `.bss`，仍然拷贝。
- 正在运行的程序文件被 `write()` 改写时，运行中的进程会看到新代码（以前是拷贝，看不到）。Linux 用 `ETXTBSY` 拒绝写正在执行的文件，xv6 还没有这个保护；更新程序应写新文件再 `rename`。

测试（QEMU raspi3b）：`pcachetest`、`mmaptest`、`cowtest`、`forktest`、`clonetest` 通过；`usertests` 的失败项和第 24 节相同，没有新增，没有丢页和 panic。开机登录后 `PcacheExecMap` 为 46 页，跑完 usertests 为 67 页，期间回收了 42 个空闲缓存页（`PcacheReclaim`）。
