// lvgldemo: retained-mode widgets rendered into one win32k window.

#include <uapi/types.h>
#include <uapi/stat.h>
#include "user/user.h"
#include "user/winapp.h"
#include "user/lvgl/lvgl.h"

static lv_obj_t *bar;
static lv_obj_t *slider;
static lv_obj_t *value_label;
static lv_obj_t *status_label;

static void
value_text(int value)
{
  char number[24];
  char line[LV_TEXT_MAX];
  itoa_(number, value);
  strcpy(line, "Brightness: ");
  strcpy(line + strlen(line), number);
  strcpy(line + strlen(line), "%");
  lv_label_set_text(value_label, line);
}

static void
slider_event(lv_event_t *e)
{
  if(e->code != LV_EVENT_VALUE_CHANGED)
    return;
  int value = lv_slider_get_value(e->target);
  lv_bar_set_value(bar, value);
  value_text(value);
}

static void
button_event(lv_event_t *e)
{
  if(e->code != LV_EVENT_CLICKED)
    return;
  int delta = (int)(long)e->user_data;
  int value = lv_slider_get_value(slider);
  if(delta == 0)
    value = 50;
  else
    value += delta;
  lv_slider_set_value(slider, value);
  lv_bar_set_value(bar, lv_slider_get_value(slider));
  value_text(lv_slider_get_value(slider));
  lv_label_set_text(status_label, delta == 0 ? "Value reset" : "Button event received");
}

static void
check_event(lv_event_t *e)
{
  if(e->code == LV_EVENT_VALUE_CHANGED)
    lv_label_set_text(status_label, lv_checkbox_is_checked(e->target) ?
                      "Animations enabled" : "Animations disabled");
}

static int
build_ui(HWND hwnd)
{
  lv_init();
  if(lv_xv6_bind(hwnd) < 0)
    return -1;

  lv_obj_t *screen = lv_screen_active();
  lv_obj_set_style_bg_color(screen, lv_color_hex(0xf2f4f7));

  lv_obj_t *title = lv_label_create(screen);
  lv_obj_set_pos(title, 24, 20);
  lv_obj_set_size(title, 430, 22);
  lv_obj_set_style_text_color(title, lv_color_hex(0x101828));
  lv_label_set_text(title, "xv6 LVGL-style retained UI");

  lv_obj_t *subtitle = lv_label_create(screen);
  lv_obj_set_pos(subtitle, 24, 46);
  lv_obj_set_size(subtitle, 470, 20);
  lv_obj_set_style_text_color(subtitle, lv_color_hex(0x667085));
  lv_label_set_text(subtitle, "Object tree + events + win32k double-buffered rendering");

  lv_obj_t *panel = lv_obj_create(screen);
  lv_obj_set_pos(panel, 24, 82);
  lv_obj_set_size(panel, 492, 232);

  value_label = lv_label_create(panel);
  lv_obj_set_pos(value_label, 18, 16);
  lv_obj_set_size(value_label, 260, 20);

  bar = lv_bar_create(panel);
  lv_obj_set_pos(bar, 18, 48);
  lv_obj_set_size(bar, 456, 18);
  lv_bar_set_range(bar, 0, 100);
  lv_bar_set_value(bar, 50);

  slider = lv_slider_create(panel);
  lv_obj_set_pos(slider, 18, 78);
  lv_obj_set_size(slider, 456, 32);
  lv_slider_set_range(slider, 0, 100);
  lv_slider_set_value(slider, 50);
  lv_obj_add_event_cb(slider, slider_event, 0);

  lv_obj_t *minus = lv_button_create(panel);
  lv_obj_set_pos(minus, 18, 124);
  lv_obj_set_size(minus, 104, 38);
  lv_button_set_text(minus, "- 10");
  lv_obj_add_event_cb(minus, button_event, (void *)-10L);

  lv_obj_t *reset = lv_button_create(panel);
  lv_obj_set_pos(reset, 138, 124);
  lv_obj_set_size(reset, 104, 38);
  lv_button_set_text(reset, "Reset");
  lv_obj_add_event_cb(reset, button_event, 0);

  lv_obj_t *plus = lv_button_create(panel);
  lv_obj_set_pos(plus, 258, 124);
  lv_obj_set_size(plus, 104, 38);
  lv_button_set_text(plus, "+ 10");
  lv_obj_add_event_cb(plus, button_event, (void *)10L);

  lv_obj_t *check = lv_checkbox_create(panel);
  lv_obj_set_pos(check, 18, 180);
  lv_obj_set_size(check, 210, 24);
  lv_checkbox_set_text(check, "Enable animations");
  lv_checkbox_set_checked(check, 1);
  lv_obj_add_event_cb(check, check_event, 0);

  status_label = lv_label_create(panel);
  lv_obj_set_pos(status_label, 246, 182);
  lv_obj_set_size(status_label, 228, 22);
  lv_obj_set_style_text_color(status_label, lv_color_hex(0x475467));
  lv_label_set_text(status_label, "Ready");

  value_text(50);
  InvalidateRect(hwnd, 0, 1);
  return 0;
}

static LRESULT
DemoProc(HWND hwnd, uint msg, WPARAM wp, LPARAM lp)
{
  LRESULT result;
  if(msg == WM_CREATE)
    return build_ui(hwnd);
  if(lv_xv6_handle_message(hwnd, msg, wp, lp, &result))
    return result;
  if(msg == WM_DESTROY){
    lv_xv6_unbind();
    PostQuitMessage(0);
    return 0;
  }
  return DefWindowProc(hwnd, msg, wp, lp);
}

int
main(void)
{
  if(WinInit() < 0)
    exit(1);
  WNDCLASS wc = { "LVGLDemo", DemoProc, CLR_FACE, 0 };
  RegisterClass(&wc);
  if(!CreateWindow("LVGLDemo", "LVGL-style GUI Framework",
                   WS_OVERLAPPEDWINDOW | WS_VISIBLE,
                   CW_USEDEFAULT, CW_USEDEFAULT, 548, 358, 0, 0, 0))
    exit(1);
  run_message_loop();
  exit(0);
}
