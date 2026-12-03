// A compact LVGL-style retained-mode GUI toolkit for xv6.
//
// This is intentionally a small source-compatible *style* of API rather
// than the upstream LVGL project.  It provides the object tree, widgets,
// invalidation, event dispatch and rendering needed by xv6 applications,
// while win32.c/win32k continue to own windows, input routing, surfaces and
// KMS presentation.

#ifndef XV6_LVGL_H
#define XV6_LVGL_H

#include <uapi/types.h>
#include "user/win32.h"

#define LV_XV6_MAX_OBJECTS 64
#define LV_TEXT_MAX        80

typedef uint32 lv_color_t;
typedef struct lv_obj_t lv_obj_t;

typedef enum {
  LV_EVENT_PRESSED = 1,
  LV_EVENT_RELEASED,
  LV_EVENT_CLICKED,
  LV_EVENT_VALUE_CHANGED,
} lv_event_code_t;

typedef struct {
  lv_event_code_t code;
  lv_obj_t *target;
  void *user_data;
} lv_event_t;

typedef void (*lv_event_cb_t)(lv_event_t *e);

enum lv_obj_kind {
  LV_KIND_SCREEN,
  LV_KIND_PANEL,
  LV_KIND_LABEL,
  LV_KIND_BUTTON,
  LV_KIND_SLIDER,
  LV_KIND_BAR,
  LV_KIND_CHECKBOX,
};

struct lv_style_t {
  lv_color_t bg_color;
  lv_color_t bg_pressed;
  lv_color_t text_color;
  lv_color_t border_color;
  int border_width;
  int pad;
};

struct lv_obj_t {
  int used;
  enum lv_obj_kind kind;
  lv_obj_t *parent;
  lv_obj_t *first_child;
  lv_obj_t *next;

  int x, y, w, h;
  int min, max, value;
  int visible;
  int enabled;
  int pressed;
  int checked;
  char text[LV_TEXT_MAX];
  struct lv_style_t style;
  lv_event_cb_t event_cb;
  void *event_user;
};

// One process has one active LVGL display, matching the current xv6 GUI
// model (one GUI thread and one win32 message queue per process).
void lv_init(void);
int  lv_xv6_bind(HWND hwnd);
void lv_xv6_unbind(void);
int  lv_xv6_handle_message(HWND hwnd, uint msg, WPARAM wp, LPARAM lp,
                           LRESULT *result);

lv_obj_t *lv_screen_active(void);
lv_obj_t *lv_obj_create(lv_obj_t *parent);
lv_obj_t *lv_label_create(lv_obj_t *parent);
lv_obj_t *lv_button_create(lv_obj_t *parent);
lv_obj_t *lv_slider_create(lv_obj_t *parent);
lv_obj_t *lv_bar_create(lv_obj_t *parent);
lv_obj_t *lv_checkbox_create(lv_obj_t *parent);
void lv_obj_delete(lv_obj_t *obj);

void lv_obj_set_pos(lv_obj_t *obj, int x, int y);
void lv_obj_set_size(lv_obj_t *obj, int w, int h);
void lv_obj_set_style_bg_color(lv_obj_t *obj, lv_color_t color);
void lv_obj_set_style_text_color(lv_obj_t *obj, lv_color_t color);
void lv_obj_set_style_border_color(lv_obj_t *obj, lv_color_t color);
void lv_obj_set_style_border_width(lv_obj_t *obj, int width);
void lv_obj_add_event_cb(lv_obj_t *obj, lv_event_cb_t cb, void *user_data);
void lv_obj_invalidate(lv_obj_t *obj);

void lv_label_set_text(lv_obj_t *obj, const char *text);
void lv_button_set_text(lv_obj_t *obj, const char *text);
void lv_checkbox_set_text(lv_obj_t *obj, const char *text);
void lv_checkbox_set_checked(lv_obj_t *obj, int checked);
int  lv_checkbox_is_checked(const lv_obj_t *obj);

void lv_slider_set_range(lv_obj_t *obj, int min, int max);
void lv_slider_set_value(lv_obj_t *obj, int value);
int  lv_slider_get_value(const lv_obj_t *obj);
void lv_bar_set_range(lv_obj_t *obj, int min, int max);
void lv_bar_set_value(lv_obj_t *obj, int value);
int  lv_bar_get_value(const lv_obj_t *obj);

// LVGL uses RGB888 values.  win32 GDI uses COLORREF, but RGB() produces the
// same logical colour used by the renderer below.
#define lv_color_hex(v) RGB(((v) >> 16) & 0xff, ((v) >> 8) & 0xff, (v) & 0xff)

#endif
