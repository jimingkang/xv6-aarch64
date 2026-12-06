# Win32 窗口消息：Windows 与 xv6 对照

Tiny210 上的窗口程序（explorer、notepad、calc、cmd、taskmgr、windemo）用的是
Windows 风格的 win32 栈：用户程序链接 `user/win32.c`（兼 user32 + gdi32），经单一
`SYS_win32k` 进入内核 `kernel/drivers/video/win32k.c`。本文用几张图把它和真正的
Windows（NT 之后的 win32k.sys + DWM）逐项对照：窗口属于谁、消息从哪来、进哪条队列、
怎么找到目标窗口、最后由谁调用窗口过程。显示一侧（back → surf → shadow → KMS slot）
见 [lcd.md](lcd.md) 第 7 节和 [drm-kms.md](drm-kms.md)。

生成这些图的脚本都在 `images/gen/`，例如
`python3 images/gen/gen_win32_msg_flow.py out.svg`。

## 1. 程序、进程、线程、窗口

![Windows：进程 explorer.exe 的三个线程（线程 1 拥有 A 主窗口、B 对话框、C 弹出菜单，线程 2 拥有 D，线程 3 是工作线程），user32 里的 GetMessage / TranslateMessage / DispatchMessage / SendMessage / PostMessage 步骤，win32k.sys 里的每线程队列和窗口树，以及每个顶层窗口的 DWM 重定向表面](images/win32-windows-dwm.svg)

Windows 的规则：

- 窗口属于创建它的线程。每个 UI 线程在内核里有一个 THREADINFO（Sent、Posted 队列和
  唤醒位），通过 `pq` 指向一个输入队列 Q；一个线程一个消息循环，管它的所有窗口。
- 工作线程没有窗口也不跑消息循环，要改界面时 `PostMessage`（不等）或 `SendMessage`
  （进对方 Sent 队列，阻塞到对方处理完）。
- 窗口过程属于窗口类：A、D 同为 `CabinetWClass`，共用一个 WndProc，靠 hwnd 区分；
  EDIT / BUTTON / LISTBOX 是系统类，WndProc 在 user32。
- 每个顶层窗口有一块 DWM 重定向表面，子窗口画在父窗口的表面里。

![xv6：windemo 的主线程消息循环和 term_thread，user/win32.c 的 GetMessage / translate / DispatchMessage，内核 win32k 的 raw[]、每进程 kq、wins[]，以及每个顶层窗口的 back / surf 像素路径](images/win32-xv6.svg)

xv6 的对应关系：

| Windows | xv6 Tiny210 |
|---|---|
| 每 UI 线程一个 THREADINFO 队列 | 每进程（tgid）一个 kq；一个进程只能有一个 UI 线程 |
| Sent / Posted / 输入三条队列 | 一条 128 项的环，不分来源 |
| 内核窗口树含子窗口 | 内核 `wins[32]` 只有顶层窗口；子控件只在库里 |
| user32.dll，共享内存映射窗口树 | `user/win32.c` 静态链接，没有共享内存 |
| TranslateMessage 造 WM_CHAR | 内核 `key()` 按 keymap 同时投 KEYDOWN + CHAR |
| 跨线程 SendMessage | 只有进程内直接调用 `w->proc` |
| DWM 重定向表面 | 窗口 back（GDI 写）→ surf（合成器读）→ shadow → KMS slot |

## 2. windemo 和 explorer 里的一次消息

![windemo：主线程消息循环、term_thread、user/win32.c 和内核 win32k 的分层，GetMessage 的优先级、合成的 WM_PAINT、MOUSEMOVE 合并，以及一次 InvalidateRect 到翻页的重画](images/windemo-msg.svg)

![explorer：在 Exploring 窗口里双击 [文件夹] 的时序。阶段一 LISTBOX 用 SendMessage 通知 FolderProc，folder_fill 只标记失效区；阶段二 kq 空了以后内核合成一条 WM_PAINT，一次画完、一次上屏](images/explorer-dblclk.svg)

要点：

- 子控件和父窗口之间不经过内核：LISTBOX 用 `SendMessage(父, WM_COMMAND)`，就是在同一个
  线程里直接调 `FolderProc`。
- `InvalidateRect` 只是 `W32_INVALIDATE`：内核把矩形并进窗口的 `upd`、kick 一下，不排消息。
  kq 空了而 `upd` 非空时 `sys_getmsg` 才合成一条 `W32M_PAINT`，所以一串修改只换来一次重画、
  一次翻页。

名字：程序 `/bin/explorer` 是整个外壳（`main()` 只建 Desktop 和 Taskbar，Start 菜单点开时才建），
文件夹窗口是其中的 `"Folder"` 类、窗口过程 `FolderProc`，标题 "Exploring - 路径"，相当于
explorer.exe 里的 CabinetWClass。它由 `open_folder()` 创建：桌面上双击 My Computer，或者
Start → Explorer。

![CreateWindow 到窗口显示：DesktopProc 收到双击调 open_folder；库先建窗口和 5 个子控件并发 WM_CREATE（不进内核）；W32_CREATE 让 sys_create 分配 surf / back、排 z[]、ACTIVATE、SHELLHOOK；第一条合成的 WM_PAINT 画完整个窗口，EndPaint 拷进 surf、shadow，present_fn 在 vblank 翻页](images/createwindow.svg)

CreateWindow 的顺序：

1. 库里：`find_class` → 占 `windows[]` 槽 → 子窗口挂进父窗口的树 → `SendMessage(WM_CREATE)`
   直接调窗口过程。`WM_CREATE` 是"窗口刚建好、还没显示"的初始化通知：`FolderProc` 在这里
   分配自己的数据（路径）、建地址栏 / Up / 列表 / 状态栏子控件、填列表；返回 −1 就取消创建。
2. 顶层窗口才 `W32_CREATE`：内核分配 surf 和 back，`upd` 设成整个窗口，`painted = 0`
   （合成器先跳过它），排进 `z[]`，激活，通知任务栏，返回 hwnd。它放在 `WM_CREATE` 之后，
   是为了第一条 WM_PAINT 到来时子控件都已存在，一次画全。
3. 显示靠失效：消息循环处理完 ACTIVATE、SHELLHOOK 后，内核合成第一条 PAINT；EndPaint
   因为 `painted == 0` 把整个窗口 back → surf → shadow，`present_fn` 在 vblank 翻页。

## 3. 消息从键盘 / 鼠标到窗口过程

![Windows 消息流：驱动 → RIT 和系统消息队列 → 线程 1、线程 2 的消息队列 → 消息循环 → 窗口 A/B/C → 窗口类的 WndProc → DefWindowProc，P / S / T 三条路，窗口树的结构和三种查找方式，一次鼠标点击的 5 步，WndProc 之后的显示框架（WM_PAINT → GDI → 重定向表面 → DWM 合成 → 翻页），以及每条队列的消息来源](images/win32-msg-flow.svg)

![xv6 消息流：USB 输入 → raw[] 和 input_work → explorer、calc 各自的 kq → 消息循环 → 窗口 → FolderProc / MsgBoxProc / MenuProc / CalcProc → DefWindowProc，wins[] 的结构和查找方式，一次鼠标点击的 5 步，proc 之后的显示框架（PAINT → batch → back → surf → shadow → KMS slot → 翻页），以及 kq 的消息来源](images/win32-xv6-msg-flow.svg)

两张图布局相同，字母 a–q（部件）和步骤 1–8 一一对应，可以逐格对照。

### 3.1 一次鼠标点击

Windows：

1. RIT 从系统消息队列取原始事件，有 capture 就给它，否则按坐标查窗口树（命中测试），
   得到光标下的窗口和它的线程（`pti`）。
2. 消息带着目标 hwnd 进那个线程的输入队列，唤醒它。
3. `GetMessage` 取出，填 `MSG`；这里再细判 capture、发 `WM_NCHITTEST`，标题栏上换成
   `WM_NCLBUTTONDOWN`。GetMessage 只取不调。
4. `TranslateMessage`：鼠标消息原样通过。
5. `DispatchMessage` 用 `msg.hwnd` 查句柄表 → tagWND → `lpfnWndProc`，调用窗口过程。

xv6 把这件事分在内核和库两层：

1. `input_work` 从 `raw[]` 取事件：capture，否则 `window_at` 沿 `z[]` 从上往下找第一个
   可见、未最小化、`rc` 含光标的顶层窗口。
2. `post_to(owner)` 进那个进程的 kq，坐标换成窗口内的，kick 唤醒。
3. `GetMessage` 经 `W32_GETMSG` 取出一条 `w32_msg`。
4. 库的 `translate()`：`by_khwnd` 把内核 hwnd 对回库里的顶层窗口，`deepest_child` 按坐标
   找子控件，`post_local` 进本地 `queue[256]`。
5. `DispatchMessage` 调 `m->hwnd->proc(...)`。

### 3.2 窗口过程之后：显示框架

窗口过程一般不直接画：它改自己的数据，再 `InvalidateRect`。更新区并进窗口，队列空了
才合成一条 `WM_PAINT`，所以多次修改只画一次。

- Windows：BeginPaint 交出更新区和 HDC → GDI / Direct2D 画进这个顶层窗口的 DWM 重定向
  表面 → EndPaint 把脏区通知 DWM → dwm.exe 用 GPU 按 Z 序合成所有顶层窗口 → dxgkrnl 和
  WDDM 驱动在 vblank 翻页 → 显示控制器扫描输出。
- xv6：`paint_toplevel` → `W32_BEGINPAINT` 取 `upd` → `paint_tree` 给窗口和子控件发 WM_PAINT，
  FillRect / TextOut 只记进 `batch[16 KiB]` → `W32_GDI` 在内核光栅化进窗口的 back →
  `W32_ENDPAINT` 把 painting 区 back → surf，`compose` 按 `z[]` 拷进 shadow 并记 damage →
  `present_fn` 把 damage 拷进不在屏上的 KMS slot，vblank 翻页 → FIMD window 0 扫描到面板。
  没有 GPU，合成和光栅化都由 CPU 在内核里做。

xv6 图里还把 surf → shadow 这一步拆开画了：`W32_ENDPAINT` 走 `window_to_screen`，只把没被上面
窗口盖住的块（最多切 32 块，否则退回 `compose`）逐行拷进 shadow；窗口移动、关闭、最小化、
置顶时走 `compose`，先填背景色，再沿 `z[]` 从下往上拷每个窗口与重画区的交集（交集为空必须
跳过，否则宽度为负会 memmove 近 4 GiB）。两条路都把区域并进 damage，`present_fn` 再把
`damage ∪ prev_damage` 拷进后台 slot，vblank 翻页。

### 3.3 怎么找到目标窗口

Windows 的窗口树（tagWND）里有所有窗口，包括子窗口；hwnd 是句柄表下标加 uniq 校验位，
句柄表和 WND 映射成只读共享内存给每个 GUI 进程。查找有三种：

- 已有 hwnd（Post / Send / Dispatch）：查句柄表 → WND → `pti` → 那个线程的队列。
- 鼠标：capture；否则从桌面按 Z 序往下找含光标的可见窗口，再进它的子窗口重复，回
  `HTTRANSPARENT` 的跳过。
- 键盘：前台 Q（`gpqForeground`）的焦点窗口 `spwndFocus`。

xv6 的 `wins[32]` 只有顶层窗口，`hwnd = gen << 8 | (下标 + 1)`，`index_of()` 用低 8 位找表项、
比对 `gen`，旧 hwnd 用不上重用槽位里的新窗口。键盘给 `menu_window()`（开着的菜单），否则给
`active`；子控件由库里的 `deepest_child` 和 `focus` 找。

### 3.4 消息从哪来

Windows 的消息都由 win32k 直接放进目标线程的 THREADINFO，然后设 `QS_*` 位、触发事件唤醒：

| 去处 | 来源 |
|---|---|
| 输入队列 | RIT：键盘、鼠标；`SendInput` 模拟的输入 |
| Posted 队列 | `PostMessage`（任意线程、进程）、`PostThreadMessage`、TranslateMessage 的 `WM_CHAR`、系统 Post 的通知（如 `WM_HOTKEY`） |
| Sent 队列 | 跨线程 `SendMessage`（发送方睡着等）、系统跨线程 Send、`SendNotifyMessage`（不等） |
| 不进队列 | 同线程 `SendMessage` 直接调；`PostQuitMessage`、`InvalidateRect`、`SetTimer` 只设标志位，GetMessage 现场合成 |

GetMessage 的顺序是 Sent → Posted → 输入 → QUIT → PAINT → TIMER；Sent 消息在
GetMessage 内部就回调 WndProc，不经过 DispatchMessage。

xv6 的所有来源都汇到 `post_to(tgid, …)`：

| 来源 | 消息 |
|---|---|
| `input_work`：`button()`、移动、滚轮、`key()` | LBUTTONDOWN / UP / DBLCLK、RBUTTONDOWN、MOUSEMOVE（合并）、MOUSEWHEEL、KEYDOWN + CHAR |
| `W32_POST`（PostMessage 顶层窗口，可以跨进程；hwnd = 0 进自己的 kq） | 任意 |
| `W32_QUIT` | QUIT |
| 内核窗口管理：`activate()`、关闭按钮、点到菜单外、`shell_notify()` | ACTIVATE、CLOSE、CANCELMODE、SHELLHOOK |
| 不进 kq | `W32_INVALIDATE`（upd，合成 PAINT）、库里的定时器、进程内 SendMessage、给子控件的 PostMessage（本地队列） |

`post_to` 用 `queue_of(tgid, 1)` 找到或占用 `queues[16]` 里的一槽，追加（满了丢），再
`kick_locked`：`kick++`、`wakeup(q)`。`sys_getmsg` 拿着 `qlk` 先记下 `kick` 再查环，空就
`sleep`，所以检查和睡下之间来的消息不会漏掉唤醒。进程退出时 `win32k_exit` 销毁它的窗口并
放回 kq 槽；最多同时 16 个 GUI 进程。
