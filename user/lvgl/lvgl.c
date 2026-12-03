// Small LVGL-style retained-mode toolkit on top of xv6 user32/GDI.

#include <uapi/types.h>
#include <uapi/stat.h>
#include "user/user.h"
#include "user/lvgl/lvgl.h"

struct lv_xv6_display {
  HWND hwnd;
  lv_obj_t objects[LV_XV6_MAX_OBJECTS];
  lv_obj_t *screen;
  lv_obj_t *pressed;
  lv_obj_t *focus;
};

static struct lv_xv6_display disp;

static void
copy_text(char *dst, const char *src, int max)
{
  if(max <= 0)
    return;
  if(src == 0)
    src = "";
  while(--max > 0 && *src)
    *dst++ = *src++;
  *dst = 0;
}

static struct lv_style_t
default_style(enum lv_obj_kind kind)
{
  struct lv_style_t s;
  s.bg_color = CLR_FACE;
  s.bg_pressed = CLR_SHADOW;
  s.text_color = CLR_TEXT;
  s.border_color = CLR_SHADOW;
  s.border_width = 1;
  s.pad = 6;

  switch(kind){
  case LV_KIND_SCREEN:
    s.bg_color = lv_color_hex(0xf2f4f7);
    s.border_width = 0;
    s.pad = 0;
    break;
  case LV_KIND_PANEL:
    s.bg_color = lv_color_hex(0xffffff);
    s.border_color = lv_color_hex(0xd0d5dd);
    break;
  case LV_KIND_LABEL:
    s.bg_color = lv_color_hex(0xffffff);
    s.border_width = 0;
    s.pad = 0;
    break;
  case LV_KIND_BUTTON:
    s.bg_color = lv_color_hex(0x1570ef);
    s.bg_pressed = lv_color_hex(0x175cd3);
    s.text_color = lv_color_hex(0xffffff);
    s.border_color = lv_color_hex(0x1849a9);
    break;
  case LV_KIND_SLIDER:
  case LV_KIND_BAR:
    s.bg_color = lv_color_hex(0xeaecf0);
    s.bg_pressed = lv_color_hex(0x1570ef);
    s.border_color = lv_color_hex(0xd0d5dd);
    break;
  case LV_KIND_CHECKBOX:
    s.bg_color = lv_color_hex(0xffffff);
    s.bg_pressed = lv_color_hex(0x1570ef);
    s.border_width = 0;
    break;
  }
  return s;
}

void
lv_init(void)
{
  memset(&disp, 0, sizeof(disp));
}

static lv_obj_t *
alloc_obj(enum lv_obj_kind kind, lv_obj_t *parent)
{
  lv_obj_t *obj = 0;
  for(int i = 0; i < LV_XV6_MAX_OBJECTS; i++){
    if(!disp.objects[i].used){
      obj = &disp.objects[i];
      memset(obj, 0, sizeof(*obj));
      obj->used = 1;
      break;
    }
  }
  if(obj == 0)
    return 0;

  obj->kind = kind;
  obj->visible = 1;
  obj->enabled = 1;
  obj->min = 0;
  obj->max = 100;
  obj->style = default_style(kind);
  obj->parent = parent;
  if(parent){
    lv_obj_t **tail = &parent->first_child;
    while(*tail)
      tail = &(*tail)->next;
    *tail = obj;
  }
  return obj;
}

int
lv_xv6_bind(HWND hwnd)
{
  RECT r;
  if(hwnd == 0)
    return -1;
  disp.hwnd = hwnd;
  disp.screen = alloc_obj(LV_KIND_SCREEN, 0);
  if(disp.screen == 0)
    return -1;
  GetClientRect(hwnd, &r);
  disp.screen->w = r.right - r.left;
  disp.screen->h = r.bottom - r.top;
  return 0;
}

void
lv_xv6_unbind(void)
{
  HWND hwnd = disp.hwnd;
  memset(&disp, 0, sizeof(disp));
  (void)hwnd;
}

lv_obj_t *lv_screen_active(void) { return disp.screen; }
lv_obj_t *lv_obj_create(lv_obj_t *p) { return alloc_obj(LV_KIND_PANEL, p); }
lv_obj_t *lv_label_create(lv_obj_t *p) { return alloc_obj(LV_KIND_LABEL, p); }
lv_obj_t *lv_button_create(lv_obj_t *p) { return alloc_obj(LV_KIND_BUTTON, p); }
lv_obj_t *lv_slider_create(lv_obj_t *p) { return alloc_obj(LV_KIND_SLIDER, p); }
lv_obj_t *lv_bar_create(lv_obj_t *p) { return alloc_obj(LV_KIND_BAR, p); }
lv_obj_t *lv_checkbox_create(lv_obj_t *p) { return alloc_obj(LV_KIND_CHECKBOX, p); }

static void
unlink_obj(lv_obj_t *obj)
{
  if(obj == 0 || obj->parent == 0)
    return;
  lv_obj_t **p = &obj->parent->first_child;
  while(*p && *p != obj)
    p = &(*p)->next;
  if(*p == obj)
    *p = obj->next;
}

void
lv_obj_delete(lv_obj_t *obj)
{
  if(obj == 0 || obj == disp.screen || !obj->used)
    return;
  while(obj->first_child)
    lv_obj_delete(obj->first_child);
  if(disp.pressed == obj)
    disp.pressed = 0;
  if(disp.focus == obj)
    disp.focus = 0;
  unlink_obj(obj);
  memset(obj, 0, sizeof(*obj));
  InvalidateRect(disp.hwnd, 0, 0);
}

static void
object_origin(const lv_obj_t *obj, int *x, int *y)
{
  int ox = 0, oy = 0;
  for(const lv_obj_t *p = obj; p; p = p->parent){
    ox += p->x;
    oy += p->y;
  }
  *x = ox;
  *y = oy;
}

void
lv_obj_invalidate(lv_obj_t *obj)
{
  RECT r;
  int x, y;
  if(obj == 0 || disp.hwnd == 0)
    return;
  object_origin(obj, &x, &y);
  r.left = x;
  r.top = y;
  r.right = x + obj->w;
  r.bottom = y + obj->h;
  InvalidateRect(disp.hwnd, &r, 0);
}

void lv_obj_set_pos(lv_obj_t *o, int x, int y)
{ if(o){ o->x = x; o->y = y; lv_obj_invalidate(o); } }
void lv_obj_set_size(lv_obj_t *o, int w, int h)
{ if(o){ o->w = w < 0 ? 0 : w; o->h = h < 0 ? 0 : h; lv_obj_invalidate(o); } }
void lv_obj_set_style_bg_color(lv_obj_t *o, lv_color_t c)
{ if(o){ o->style.bg_color = c; lv_obj_invalidate(o); } }
void lv_obj_set_style_text_color(lv_obj_t *o, lv_color_t c)
{ if(o){ o->style.text_color = c; lv_obj_invalidate(o); } }
void lv_obj_set_style_border_color(lv_obj_t *o, lv_color_t c)
{ if(o){ o->style.border_color = c; lv_obj_invalidate(o); } }
void lv_obj_set_style_border_width(lv_obj_t *o, int w)
{ if(o){ o->style.border_width = w < 0 ? 0 : w; lv_obj_invalidate(o); } }

void
lv_obj_add_event_cb(lv_obj_t *o, lv_event_cb_t cb, void *user_data)
{
  if(o){
    o->event_cb = cb;
    o->event_user = user_data;
  }
}

static void
set_text(lv_obj_t *o, const char *s)
{
  if(o){
    copy_text(o->text, s, sizeof(o->text));
    lv_obj_invalidate(o);
  }
}

void lv_label_set_text(lv_obj_t *o, const char *s) { set_text(o, s); }
void lv_button_set_text(lv_obj_t *o, const char *s) { set_text(o, s); }
void lv_checkbox_set_text(lv_obj_t *o, const char *s) { set_text(o, s); }
void lv_checkbox_set_checked(lv_obj_t *o, int v)
{ if(o){ o->checked = !!v; lv_obj_invalidate(o); } }
int lv_checkbox_is_checked(const lv_obj_t *o) { return o ? o->checked : 0; }

static int
clamp_value(const lv_obj_t *o, int value)
{
  if(value < o->min) value = o->min;
  if(value > o->max) value = o->max;
  return value;
}

static void
set_range(lv_obj_t *o, int min, int max)
{
  if(o == 0)
    return;
  if(max < min){ int t = min; min = max; max = t; }
  o->min = min;
  o->max = max;
  o->value = clamp_value(o, o->value);
  lv_obj_invalidate(o);
}

static void
set_value(lv_obj_t *o, int value)
{
  if(o){ o->value = clamp_value(o, value); lv_obj_invalidate(o); }
}

void lv_slider_set_range(lv_obj_t *o, int a, int b) { set_range(o, a, b); }
void lv_slider_set_value(lv_obj_t *o, int v) { set_value(o, v); }
int lv_slider_get_value(const lv_obj_t *o) { return o ? o->value : 0; }
void lv_bar_set_range(lv_obj_t *o, int a, int b) { set_range(o, a, b); }
void lv_bar_set_value(lv_obj_t *o, int v) { set_value(o, v); }
int lv_bar_get_value(const lv_obj_t *o) { return o ? o->value : 0; }

static void
frame(HDC dc, int x, int y, int w, int h, COLORREF c, int width)
{
  RECT r;
  for(int i = 0; i < width && w > 2 * i && h > 2 * i; i++){
    r.left = x + i; r.top = y + i; r.right = x + w - i; r.bottom = y + h - i;
    FrameRect(dc, &r, c);
  }
}

static void
draw_centered(HDC dc, int x, int y, int w, int h, const char *s, COLORREF c)
{
  int tw = strlen(s) * FONT_CX;
  SetTextColor(dc, c);
  SetBkMode(dc, 0);
  TextOut(dc, x + (w - tw) / 2, y + (h - FONT_CY) / 2, s, -1);
}

static int
value_pixels(const lv_obj_t *o, int width)
{
  int span = o->max - o->min;
  if(span <= 0 || width <= 0)
    return 0;
  return (int)(((long)(o->value - o->min) * width) / span);
}

static void
draw_obj(HDC dc, lv_obj_t *o, int px, int py)
{
  if(o == 0 || !o->visible)
    return;
  int x = px + o->x, y = py + o->y;
  RECT r = { x, y, x + o->w, y + o->h };

  switch(o->kind){
  case LV_KIND_SCREEN:
  case LV_KIND_PANEL:
    FillRect(dc, &r, o->style.bg_color);
    frame(dc, x, y, o->w, o->h, o->style.border_color,
          o->style.border_width);
    break;
  case LV_KIND_LABEL:
    SetTextColor(dc, o->style.text_color);
    SetBkMode(dc, 0);
    TextOut(dc, x, y + (o->h - FONT_CY) / 2, o->text, -1);
    break;
  case LV_KIND_BUTTON:
    FillRect(dc, &r, o->pressed ? o->style.bg_pressed : o->style.bg_color);
    frame(dc, x, y, o->w, o->h, o->style.border_color,
          o->style.border_width);
    draw_centered(dc, x, y, o->w, o->h, o->text, o->style.text_color);
    break;
  case LV_KIND_BAR: {
    FillRect(dc, &r, o->style.bg_color);
    int n = value_pixels(o, o->w - 4);
    RECT fill = { x + 2, y + 2, x + 2 + n, y + o->h - 2 };
    if(n > 0)
      FillRect(dc, &fill, o->style.bg_pressed);
    frame(dc, x, y, o->w, o->h, o->style.border_color,
          o->style.border_width);
    break;
  }
  case LV_KIND_SLIDER: {
    int cy = y + o->h / 2;
    RECT track = { x + 6, cy - 3, x + o->w - 6, cy + 3 };
    FillRect(dc, &track, o->style.bg_color);
    int n = value_pixels(o, o->w - 20);
    RECT active = { x + 6, cy - 3, x + 10 + n, cy + 3 };
    FillRect(dc, &active, o->style.bg_pressed);
    RECT knob = { x + 4 + n, cy - 8, x + 16 + n, cy + 8 };
    FillRect(dc, &knob, o->pressed ? o->style.bg_pressed : CLR_WINDOW);
    FrameRect(dc, &knob, o->style.border_color);
    break;
  }
  case LV_KIND_CHECKBOX: {
    int box = o->h < 18 ? o->h : 18;
    RECT cr = { x, y + (o->h - box) / 2, x + box, y + (o->h + box) / 2 };
    FillRect(dc, &cr, o->checked ? o->style.bg_pressed : CLR_WINDOW);
    FrameRect(dc, &cr, o->style.border_color);
    if(o->checked){
      SetTextColor(dc, CLR_HILIGHT);
      SetBkMode(dc, 0);
      TextOut(dc, cr.left + 5, cr.top + 1, "x", 1);
    }
    SetTextColor(dc, o->style.text_color);
    SetBkMode(dc, 0);
    TextOut(dc, x + box + 8, y + (o->h - FONT_CY) / 2, o->text, -1);
    break;
  }
  }

  for(lv_obj_t *c = o->first_child; c; c = c->next)
    draw_obj(dc, c, x, y);
}

static int
contains(const lv_obj_t *o, int x, int y, int ox, int oy)
{
  int ax = ox + o->x, ay = oy + o->y;
  return o->visible && o->enabled && x >= ax && y >= ay &&
         x < ax + o->w && y < ay + o->h;
}

static lv_obj_t *
hit_test(lv_obj_t *o, int x, int y, int px, int py)
{
  if(o == 0 || !contains(o, x, y, px, py))
    return 0;
  int ox = px + o->x, oy = py + o->y;
  lv_obj_t *best = o;
  for(lv_obj_t *c = o->first_child; c; c = c->next){
    lv_obj_t *h = hit_test(c, x, y, ox, oy);
    if(h)
      best = h;                 // later siblings are visually on top
  }
  return best;
}

static void
send_event(lv_obj_t *o, lv_event_code_t code)
{
  if(o && o->event_cb){
    lv_event_t e = { code, o, o->event_user };
    o->event_cb(&e);
  }
}

static int
interactive(lv_obj_t *o)
{
  return o && (o->kind == LV_KIND_BUTTON || o->kind == LV_KIND_SLIDER ||
               o->kind == LV_KIND_CHECKBOX);
}

static void
slider_from_pointer(lv_obj_t *o, int screen_x)
{
  int ox, oy;
  int old;
  object_origin(o, &ox, &oy);
  (void)oy;
  old = o->value;
  int width = o->w - 20;
  int pos = screen_x - ox - 10;
  if(pos < 0) pos = 0;
  if(pos > width) pos = width;
  o->value = width > 0 ? o->min + (o->max - o->min) * pos / width : o->min;
  if(o->value != old){
    lv_obj_invalidate(o);
    send_event(o, LV_EVENT_VALUE_CHANGED);
  }
}

int
lv_xv6_handle_message(HWND hwnd, uint msg, WPARAM wp, LPARAM lp,
                       LRESULT *result)
{
  if(hwnd != disp.hwnd || disp.screen == 0)
    return 0;
  if(result)
    *result = 0;

  switch(msg){
  case WM_PAINT: {
    PAINTSTRUCT ps;
    HDC dc = BeginPaint(hwnd, &ps);
    draw_obj(dc, disp.screen, 0, 0);
    EndPaint(hwnd, &ps);
    return 1;
  }
  case WM_LBUTTONDOWN: {
    lv_obj_t *o = hit_test(disp.screen, LOWORD(lp), HIWORD(lp), 0, 0);
    if(!interactive(o))
      return 0;
    disp.pressed = disp.focus = o;
    o->pressed = 1;
    if(o->kind == LV_KIND_SLIDER)
      slider_from_pointer(o, LOWORD(lp));
    lv_obj_invalidate(o);
    send_event(o, LV_EVENT_PRESSED);
    return 1;
  }
  case WM_MOUSEMOVE:
    if(disp.pressed && disp.pressed->kind == LV_KIND_SLIDER){
      slider_from_pointer(disp.pressed, LOWORD(lp));
      return 1;
    }
    return 0;
  case WM_LBUTTONUP: {
    lv_obj_t *o = disp.pressed;
    if(o == 0)
      return 0;
    disp.pressed = 0;
    o->pressed = 0;
    lv_obj_invalidate(o);
    send_event(o, LV_EVENT_RELEASED);
    lv_obj_t *hit = hit_test(disp.screen, LOWORD(lp), HIWORD(lp), 0, 0);
    if(hit == o){
      if(o->kind == LV_KIND_CHECKBOX){
        o->checked = !o->checked;
        lv_obj_invalidate(o);
        send_event(o, LV_EVENT_VALUE_CHANGED);
      }
      send_event(o, LV_EVENT_CLICKED);
    }
    return 1;
  }
  case WM_KEYDOWN:
    if(disp.focus && disp.focus->kind == LV_KIND_SLIDER &&
       (wp == VK_LEFT || wp == VK_RIGHT)){
      int old = disp.focus->value;
      disp.focus->value += wp == VK_RIGHT ? 1 : -1;
      disp.focus->value = clamp_value(disp.focus, disp.focus->value);
      if(old != disp.focus->value){
        lv_obj_invalidate(disp.focus);
        send_event(disp.focus, LV_EVENT_VALUE_CHANGED);
      }
      return 1;
    }
    if(disp.focus && disp.focus->kind == LV_KIND_BUTTON && wp == VK_RETURN){
      send_event(disp.focus, LV_EVENT_CLICKED);
      return 1;
    }
    return 0;
  }
  return 0;
}
