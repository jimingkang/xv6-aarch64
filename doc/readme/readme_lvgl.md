# xv6 的 LVGL 风格用户态 GUI 框架

## 1. 定位

`user/lvgl/` 是一个面向当前 xv6 图形栈的小型保留模式 GUI 框架。API 采用
LVGL 的对象树、部件和事件命名习惯，但它不是上游 LVGL 源码的裁剪副本：这样既能在
当前精简 libc 中编译，也能直接复用已经稳定的 win32k 窗口、输入、双缓冲 surface 和
DRM/KMS 显示路径。

```text
LVGL-style object tree (user/lvgl/lvgl.c)
  │  WM_PAINT / mouse / keyboard
  ▼
user/win32.c (user32 + GDI batch)
  │  SYS_win32k
  ▼
kernel/drivers/video/win32k.c
  │  window front/back surface + Z-order composition
  ▼
drm_client_flip()
  │
  ▼
/dev/dri/card0 对应的 DRM/KMS backend
  │
  ├─ start.elf：native HVS/PV2 或 firmware fallback
  └─ vpu-boot：ARM buddy buffer + mailbox page flip
```

正常窗口程序不直接映射 `/dev/fb0`。`/dev/fb0` 仍存在，但只用于启动控制台、旧程序
兼容和 KMS 失败时的回退。GUI 框架最终通过 win32k 的内核 DRM client 使用 card0。

## 2. 已实现的框架能力

- 固定容量的对象池和父子对象树；
- panel、label、button、slider、bar、checkbox；
- 每个对象的位置、尺寸、颜色、边框、文本、范围和值；
- 递归绘制和脏矩形 invalidation；
- 从 `WM_LBUTTONDOWN/MOVE/UP` 做最深层部件命中；
- pressed、released、clicked、value-changed 事件；
- 滑块拖动和键盘左右调整；
- 使用 win32k 的窗口后缓冲，`EndPaint` 后原子提交给前缓冲；
- 最终由 win32k 合成到 card0 的 KMS 双缓冲。

每个用户进程目前只有一个 GUI 消息队列，所以框架也维护一个 active display。对象池上限
是 `LV_XV6_MAX_OBJECTS=64`，没有在绘制或输入路径中临时分配内存。

## 3. 最小程序结构

```c
static LRESULT
WindowProc(HWND hwnd, uint msg, WPARAM wp, LPARAM lp)
{
  LRESULT result;
  if(msg == WM_CREATE){
    lv_init();
    lv_xv6_bind(hwnd);
    lv_obj_t *button = lv_button_create(lv_screen_active());
    lv_obj_set_pos(button, 20, 20);
    lv_obj_set_size(button, 100, 36);
    lv_button_set_text(button, "Apply");
    return 0;
  }
  if(lv_xv6_handle_message(hwnd, msg, wp, lp, &result))
    return result;
  return DefWindowProc(hwnd, msg, wp, lp);
}
```

完整示例是 `user/lvgldemo.c`。编译后可以执行：

```sh
explorer &
# 双击桌面的 GUI Demo，或：
lvgldemo &
```

## 4. KMS 多图层与 GUI 框架的关系

KMS 的“多图层”通常是多个硬件 plane：primary plane、overlay plane、cursor plane。每个
plane 有自己的像素地址、位置、尺寸和格式，HVS 在扫描输出时把它们合成。因此它能够
减少某些大块像素复制，但不会加速部件的布局、文字光栅化或按钮绘制。

当前 win32k 仍把所有普通窗口用 CPU 合成为一个 primary scanout；硬件 cursor 已可以是
独立 plane。将来可把全屏 camview 视频提升为 overlay plane：相机帧直接作为 overlay，
桌面仍在 primary plane，鼠标在 cursor plane。这能省掉“视频帧复制进窗口 surface，再复制
进桌面 scanout”的带宽。普通重叠窗口不能无限映射成 plane，因为 VC4/HVS 可用 plane、
格式、缩放器和带宽都是有限资源，遮挡复杂时仍需 GPU 或 CPU 合成。

## 5. 和完整 LVGL 的差距

当前实现重点是打通架构，不包含上游 LVGL 的 flex/grid layout、字体缓存、主题、动画
时间线、图片解码、滚动容器和无障碍支持。如果需要移植上游 LVGL，推荐保留本文的
win32k backend：

1. LVGL draw buffer 作为普通用户内存；
2. flush callback 用一次 `SetDIBitsToDevice()` 提交脏矩形；
3. pointer/keypad indev 从窗口消息读取；
4. tick/timer 使用 `clock_us()` 与 `WM_TIMER`；
5. 不让 LVGL 自己打开 `/dev/fb0`，避免绕过窗口隔离及与 card0 master 竞争。
