// imguidemo: a neon "control deck" built with Dear ImGui, in a win32k window.
//
//   imguidemo [-d]        -d: also open ImGui's own demo window
//
// Everything on screen is Dear ImGui (user/imgui, MIT licence) drawn by the
// software renderer in user/imgui/imgui_impl_xv6.cpp:
//
//   background   synthwave sky gradient, striped sun, moving perspective
//                grid, twinkling stars (the background draw list)
//   Telemetry    real numbers: frame rate, CPU time to build and rasterize a
//                frame, triangles, uptime, pid
//   Oscilloscope Lissajous / sum-of-sines trace with a three-pass glow
//   Spectrum     gradient bars with falling peak caps
//   Gauges       arc gauges driven by the controls
//   Radar        rotating sweep with a fading trail and blips
//   Controls     accent hue, glow, speed, scene toggles, theme presets
//   Log          coloured event console
//
// Frames are paced by a 33 ms WM_TIMER: build the UI, rasterize into the
// backbuffer, InvalidateRect; WM_PAINT hands the bitmap to win32k.

#include "imgui.h"
#include "imgui_impl_xv6.h"
#include <math.h>
#include <string.h>
#include <stdio.h>

extern "C" {
int getpid(void);
int uptime(void);
void exit(int) __attribute__((noreturn));
}

namespace {

const float kPi = 3.14159265f;

HWND g_hwnd;
int g_w, g_h;
bool g_show_demo;

// ---------------------------------------------------------------------------
// State.

struct Scene {
  float hue = 0.52f;            // accent: 0.52 cyan .. 0.85 magenta
  float hue2 = 0.86f;           // second accent
  float glow = 0.7f;
  float speed = 1.0f;
  bool grid = true;
  bool stars = true;
  bool sun = true;
  int preset = 0;
  float freq_a = 3.0f, freq_b = 2.0f;
  float pulse = 0.0f;           // flash after "PULSE"
  char callsign[32] = "XV6-ARM64";
  float t = 0.0f;               // scene time, scaled by speed
} S;

const int kHist = 120;
float g_fps_hist[kHist];
float g_ms_hist[kHist];
int g_hist_pos;

struct LogLine { char text[96]; ImU32 col; float t; };
const int kLog = 64;
LogLine g_log[kLog];
int g_log_n;

void
logf_(ImU32 col, const char *fmt, ...)
{
  LogLine &l = g_log[g_log_n % kLog];
  va_list ap;
  va_start(ap, fmt);
  vsnprintf(l.text, sizeof(l.text), fmt, ap);
  va_end(ap);
  l.col = col;
  l.t = (float)ImGui::GetTime();
  g_log_n++;
}

ImU32 accent(float a = 1.0f, float v = 1.0f) { return ImColor::HSV(S.hue, 0.85f, v, a); }
ImU32 accent2(float a = 1.0f, float v = 1.0f) { return ImColor::HSV(S.hue2, 0.80f, v, a); }
ImVec4 accent4(float a = 1.0f, float v = 1.0f) { return ImColor::HSV(S.hue, 0.85f, v, a).Value; }
ImVec4 accent24(float a = 1.0f, float v = 1.0f) { return ImColor::HSV(S.hue2, 0.80f, v, a).Value; }

// ---------------------------------------------------------------------------
// Theme.

void
apply_theme()
{
  ImGuiStyle &st = ImGui::GetStyle();
  st.WindowRounding = 10.0f;
  st.ChildRounding = 8.0f;
  st.FrameRounding = 6.0f;
  st.PopupRounding = 8.0f;
  st.ScrollbarRounding = 8.0f;
  st.GrabRounding = 6.0f;
  st.TabRounding = 6.0f;
  st.WindowBorderSize = 1.0f;
  st.FrameBorderSize = 1.0f;
  st.WindowPadding = ImVec2(12, 10);
  st.FramePadding = ImVec2(8, 4);
  st.ItemSpacing = ImVec2(8, 6);
  st.GrabMinSize = 12.0f;
  st.WindowTitleAlign = ImVec2(0.02f, 0.5f);
  st.AntiAliasedFill = true;
  st.AntiAliasedLines = true;

  ImVec4 *c = st.Colors;
  ImVec4 bg(0.035f, 0.030f, 0.085f, 0.86f);
  c[ImGuiCol_Text] = ImVec4(0.86f, 0.93f, 1.00f, 1.00f);
  c[ImGuiCol_TextDisabled] = ImVec4(0.45f, 0.50f, 0.65f, 1.00f);
  c[ImGuiCol_WindowBg] = bg;
  c[ImGuiCol_ChildBg] = ImVec4(0.06f, 0.05f, 0.14f, 0.60f);
  c[ImGuiCol_PopupBg] = ImVec4(0.05f, 0.04f, 0.12f, 0.96f);
  c[ImGuiCol_Border] = accent4(0.55f);
  c[ImGuiCol_BorderShadow] = ImVec4(0, 0, 0, 0);
  c[ImGuiCol_FrameBg] = ImVec4(0.10f, 0.08f, 0.22f, 0.85f);
  c[ImGuiCol_FrameBgHovered] = accent4(0.25f, 0.6f);
  c[ImGuiCol_FrameBgActive] = accent4(0.40f, 0.7f);
  c[ImGuiCol_TitleBg] = ImVec4(0.06f, 0.04f, 0.16f, 0.95f);
  c[ImGuiCol_TitleBgActive] = accent24(0.55f, 0.45f);
  c[ImGuiCol_TitleBgCollapsed] = ImVec4(0.06f, 0.04f, 0.16f, 0.70f);
  c[ImGuiCol_MenuBarBg] = ImVec4(0.06f, 0.04f, 0.16f, 0.95f);
  c[ImGuiCol_ScrollbarBg] = ImVec4(0.03f, 0.02f, 0.08f, 0.60f);
  c[ImGuiCol_ScrollbarGrab] = accent4(0.45f, 0.7f);
  c[ImGuiCol_ScrollbarGrabHovered] = accent4(0.70f, 0.9f);
  c[ImGuiCol_ScrollbarGrabActive] = accent4(1.0f);
  c[ImGuiCol_CheckMark] = accent4(1.0f);
  c[ImGuiCol_SliderGrab] = accent4(0.85f);
  c[ImGuiCol_SliderGrabActive] = accent24(1.0f);
  c[ImGuiCol_Button] = accent4(0.22f, 0.7f);
  c[ImGuiCol_ButtonHovered] = accent4(0.45f, 0.9f);
  c[ImGuiCol_ButtonActive] = accent24(0.75f);
  c[ImGuiCol_Header] = accent4(0.25f, 0.7f);
  c[ImGuiCol_HeaderHovered] = accent4(0.45f, 0.9f);
  c[ImGuiCol_HeaderActive] = accent24(0.70f);
  c[ImGuiCol_Separator] = accent4(0.35f);
  c[ImGuiCol_SeparatorHovered] = accent4(0.70f);
  c[ImGuiCol_SeparatorActive] = accent24(1.0f);
  c[ImGuiCol_ResizeGrip] = accent4(0.25f);
  c[ImGuiCol_ResizeGripHovered] = accent4(0.60f);
  c[ImGuiCol_ResizeGripActive] = accent24(0.90f);
  c[ImGuiCol_Tab] = ImVec4(0.08f, 0.06f, 0.18f, 0.90f);
  c[ImGuiCol_TabHovered] = accent4(0.50f, 0.8f);
  c[ImGuiCol_TabSelected] = accent24(0.55f, 0.6f);
  c[ImGuiCol_PlotLines] = accent4(1.0f);
  c[ImGuiCol_PlotLinesHovered] = accent24(1.0f);
  c[ImGuiCol_PlotHistogram] = accent24(0.9f);
  c[ImGuiCol_PlotHistogramHovered] = accent4(1.0f);
  c[ImGuiCol_TextSelectedBg] = accent4(0.35f);
  c[ImGuiCol_NavCursor] = accent24(1.0f);
}

void
set_preset(int p)
{
  static const struct { const char *name; float h1, h2; } presets[] = {
    { "Synthwave", 0.52f, 0.86f },
    { "Cyber Amber", 0.10f, 0.98f },
    { "Matrix", 0.36f, 0.45f },
    { "Ultraviolet", 0.75f, 0.58f },
  };
  S.preset = p;
  S.hue = presets[p].h1;
  S.hue2 = presets[p].h2;
  logf_(accent(), "theme -> %s", presets[p].name);
}

// ---------------------------------------------------------------------------
// Background: sky, sun, grid, stars.

float
hash01(int i)
{
  unsigned x = (unsigned)i * 2654435761u;
  x ^= x >> 13;
  x *= 0x5bd1e995u;
  x ^= x >> 15;
  return (x & 0xffffff) / 16777216.0f;
}

void
draw_background()
{
  ImDrawList *dl = ImGui::GetBackgroundDrawList();
  float W = (float)g_w, H = (float)g_h;
  float horizon = H * 0.58f;
  // Sky: deep violet to magenta haze at the horizon.
  dl->AddRectFilledMultiColor(ImVec2(0, 0), ImVec2(W, horizon),
                              IM_COL32(6, 3, 22, 255), IM_COL32(6, 3, 22, 255),
                              ImColor::HSV(S.hue2, 0.75f, 0.42f),
                              ImColor::HSV(S.hue2, 0.75f, 0.42f));
  // Ground.
  dl->AddRectFilledMultiColor(ImVec2(0, horizon), ImVec2(W, H),
                              IM_COL32(10, 4, 30, 255), IM_COL32(10, 4, 30, 255),
                              IM_COL32(2, 1, 8, 255), IM_COL32(2, 1, 8, 255));
  if(S.stars){
    for(int i = 0; i < 90; i++){
      float x = hash01(i) * W, y = hash01(i + 1000) * horizon * 0.9f;
      float tw = 0.5f + 0.5f * sinf(S.t * (1.5f + hash01(i + 77) * 3.0f) + i);
      int a = (int)(60 + 195 * tw);
      float s = hash01(i + 555) > 0.85f ? 2.0f : 1.0f;
      dl->AddRectFilled(ImVec2(x, y), ImVec2(x + s, y + s), IM_COL32(220, 230, 255, a));
    }
  }
  if(S.sun){
    // Striped sun sitting on the horizon: vertical gradient, then bands cut
    // out in the sky colour, thicker towards the bottom.
    float r = H * 0.17f, cx = W * 0.5f, cy = horizon - r * 0.35f;
    int seg = 48;
    dl->PathClear();
    for(int i = 0; i <= seg; i++){
      float a = kPi + kPi * i / seg;
      dl->PathLineTo(ImVec2(cx + cosf(a) * r, cy + sinf(a) * r));
    }
    // Upper half fan + lower half rect, gradient yellow -> pink.
    dl->PathFillConvex(ImColor::HSV(0.13f, 0.85f, 1.0f));
    dl->AddRectFilledMultiColor(ImVec2(cx - r, cy), ImVec2(cx + r, horizon),
                                ImColor::HSV(0.08f, 0.80f, 1.0f),
                                ImColor::HSV(0.08f, 0.80f, 1.0f),
                                ImColor::HSV(0.93f, 0.85f, 0.95f),
                                ImColor::HSV(0.93f, 0.85f, 0.95f));
    for(int k = 0; k < 6; k++){
      float y = cy + (horizon - cy) * (0.12f + k * 0.16f);
      float th = 1.5f + k * 1.4f;
      ImU32 sky = ImColor::HSV(S.hue2, 0.75f, 0.20f + 0.20f * (y / horizon));
      dl->AddRectFilled(ImVec2(cx - r - 1, y), ImVec2(cx + r + 1, y + th), sky);
    }
  }
  if(S.grid){
    ImU32 line = accent(0.55f + 0.3f * S.glow);
    ImU32 faint = accent(0.18f * S.glow + 0.05f);
    dl->AddLine(ImVec2(0, horizon), ImVec2(W, horizon), accent(0.9f), 2.0f);
    // Horizontal lines rushing towards the viewer (perspective spacing).
    float phase = fmodf(S.t * 0.6f, 1.0f);
    for(int i = 0; i < 14; i++){
      float z = (i + 1.0f - phase);          // 1..14, decreasing
      float y = horizon + (H - horizon) * (1.0f / z) * 0.95f;
      if(y <= horizon + 1 || y >= H)
        continue;
      float depth = 1.0f / z;
      dl->AddLine(ImVec2(0, y), ImVec2(W, y),
                  accent(0.15f + 0.7f * depth), 1.0f + depth * 1.5f);
    }
    // Lines converging on the vanishing point.
    for(int i = -12; i <= 12; i++){
      float xb = W * 0.5f + i * W * 0.11f;
      dl->AddLine(ImVec2(W * 0.5f + i * 6.0f, horizon), ImVec2(xb, H),
                  i == 0 ? line : faint, 1.0f);
    }
  }
  if(S.pulse > 0.0f){
    dl->AddRectFilled(ImVec2(0, 0), ImVec2(W, H),
                      accent2(0.35f * S.pulse));
  }
}

// ---------------------------------------------------------------------------
// Widgets.

// A neon polyline: wide translucent passes under a thin bright one.
void
glow_polyline(ImDrawList *dl, const ImVec2 *pts, int n, ImU32 core,
              float strength)
{
  ImVec4 c = ImGui::ColorConvertU32ToFloat4(core);
  if(strength > 0.05f){
    dl->AddPolyline(pts, n, ImGui::GetColorU32(ImVec4(c.x, c.y, c.z, 0.10f * strength)), 0, 7.0f);
    dl->AddPolyline(pts, n, ImGui::GetColorU32(ImVec4(c.x, c.y, c.z, 0.25f * strength)), 0, 3.5f);
  }
  dl->AddPolyline(pts, n, core, 0, 1.5f);
}

void
panel_header(const char *label)
{
  ImGui::PushFont(nullptr, ImGui::GetStyle().FontSizeBase * 1.25f);
  ImGui::TextColored(accent4(1.0f), "%s", label);
  ImGui::PopFont();
  ImVec2 p = ImGui::GetCursorScreenPos();
  float w = ImGui::GetContentRegionAvail().x;
  ImGui::GetWindowDrawList()->AddRectFilledMultiColor(
      p, ImVec2(p.x + w, p.y + 2), accent(1.0f), accent2(0.0f), accent2(0.0f),
      accent(1.0f));
  ImGui::Dummy(ImVec2(w, 4));
}

void
arc_gauge(const char *label, float v, float vmax, float radius, ImU32 col)
{
  ImDrawList *dl = ImGui::GetWindowDrawList();
  ImVec2 p = ImGui::GetCursorScreenPos();
  ImVec2 c(p.x + radius + 4, p.y + radius + 4);
  float a0 = kPi * 0.75f, a1 = kPi * 2.25f;
  float f = v / vmax;
  f = f < 0 ? 0 : f > 1 ? 1 : f;
  dl->PathArcTo(c, radius, a0, a1, 40);
  dl->PathStroke(IM_COL32(255, 255, 255, 28), 0, 8.0f);
  if(f > 0.002f){
    dl->PathArcTo(c, radius, a0, a0 + (a1 - a0) * f, 40);
    ImVec4 cc = ImGui::ColorConvertU32ToFloat4(col);
    dl->PathStroke(ImGui::GetColorU32(ImVec4(cc.x, cc.y, cc.z, 0.25f * S.glow)), 0, 14.0f);
    dl->PathArcTo(c, radius, a0, a0 + (a1 - a0) * f, 40);
    dl->PathStroke(col, 0, 6.0f);
  }
  // Tick marks.
  for(int i = 0; i <= 10; i++){
    float a = a0 + (a1 - a0) * i / 10.0f;
    float r0 = radius - 12, r1 = radius - (i % 5 == 0 ? 20 : 15);
    dl->AddLine(ImVec2(c.x + cosf(a) * r0, c.y + sinf(a) * r0),
                ImVec2(c.x + cosf(a) * r1, c.y + sinf(a) * r1),
                IM_COL32(200, 210, 255, 90), 1.0f);
  }
  char buf[32];
  snprintf(buf, sizeof(buf), "%.0f", v);
  ImFont *font = ImGui::GetFont();
  float big = ImGui::GetStyle().FontSizeBase * 2.0f;
  ImVec2 ts = font->CalcTextSizeA(big, FLT_MAX, 0, buf);
  dl->AddText(font, big, ImVec2(c.x - ts.x * 0.5f, c.y - ts.y * 0.6f), IM_COL32(240, 245, 255, 255), buf);
  float small = ImGui::GetStyle().FontSizeBase;
  ImVec2 ls = font->CalcTextSizeA(small, FLT_MAX, 0, label);
  dl->AddText(font, small, ImVec2(c.x - ls.x * 0.5f, c.y + radius * 0.45f), col, label);
  ImGui::Dummy(ImVec2(radius * 2 + 8, radius * 2 + 8));
}

// ---------------------------------------------------------------------------
// Windows.

struct Layout { ImVec2 pos, size; };

Layout
cell(float x, float y, float w, float h)
{
  // Grid in fractions of the client area, below a 52-pixel top bar.
  float top = 58, pad = 8;
  float W = (float)g_w, H = (float)g_h - top;
  Layout l;
  l.pos = ImVec2(pad + x * (W - pad), top + y * (H - pad));
  l.size = ImVec2(w * (W - pad) - pad, h * (H - pad) - pad);
  return l;
}

void
begin_cell(const char *name, Layout l, ImGuiWindowFlags extra = 0)
{
  ImGui::SetNextWindowPos(l.pos, ImGuiCond_FirstUseEver);
  ImGui::SetNextWindowSize(l.size, ImGuiCond_FirstUseEver);
  ImGui::Begin(name, nullptr, ImGuiWindowFlags_NoCollapse | extra);
}

void
top_bar(float fps)
{
  ImGui::SetNextWindowPos(ImVec2(8, 6));
  ImGui::SetNextWindowSize(ImVec2((float)g_w - 16, 46));
  ImGui::PushStyleVar(ImGuiStyleVar_WindowRounding, 12.0f);
  ImGui::Begin("##top", nullptr,
               ImGuiWindowFlags_NoDecoration | ImGuiWindowFlags_NoMove |
               ImGuiWindowFlags_NoSavedSettings | ImGuiWindowFlags_NoBringToFrontOnFocus);
  ImGui::PopStyleVar();
  ImDrawList *dl = ImGui::GetWindowDrawList();
  ImVec2 p = ImGui::GetWindowPos(), sz = ImGui::GetWindowSize();
  // Scanning highlight along the bar.
  float sx = p.x + fmodf(S.t * 160.0f, sz.x + 200) - 100;
  dl->AddRectFilledMultiColor(ImVec2(sx - 80, p.y + 2), ImVec2(sx, p.y + sz.y - 2),
                              accent(0.0f), accent(0.18f), accent(0.18f), accent(0.0f));
  dl->AddRectFilledMultiColor(ImVec2(sx, p.y + 2), ImVec2(sx + 80, p.y + sz.y - 2),
                              accent(0.18f), accent(0.0f), accent(0.0f), accent(0.18f));

  float big = ImGui::GetStyle().FontSizeBase * 1.7f;
  ImGui::PushFont(nullptr, big);
  ImGui::TextColored(accent24(1.0f), "//");
  ImGui::SameLine();
  ImGui::TextColored(accent4(1.0f), "NEON CONTROL DECK");
  ImGui::PopFont();

  int up = (int)(ImGui_ImplXv6_TimeUs() / 1000000UL);   // since boot
  char right[96];
  snprintf(right, sizeof(right), "%s   UP %02d:%02d:%02d   %.1f FPS",
           S.callsign, up / 3600, (up / 60) % 60, up % 60, fps);
  float rw = ImGui::CalcTextSize(right).x;
  char sub[64];
  snprintf(sub, sizeof(sub), "  xv6 / aarch64 / Dear ImGui %s", IMGUI_VERSION);
  ImGui::SameLine();
  if(ImGui::GetCursorPosX() + ImGui::CalcTextSize(sub).x + rw + 40 < ImGui::GetWindowWidth())
    ImGui::TextDisabled("%s", sub);
  ImGui::SameLine(ImGui::GetWindowWidth() - rw - 18);
  float blink = 0.5f + 0.5f * sinf(S.t * 4.0f);
  ImVec2 cp = ImGui::GetCursorScreenPos();
  dl->AddCircleFilled(ImVec2(cp.x - 10, cp.y + ImGui::GetTextLineHeight() * 0.5f), 4.0f,
                      IM_COL32(60, 255, 140, (int)(80 + 175 * blink)));
  ImGui::Text("%s", right);
  ImGui::End();
}

void
win_telemetry(float fps, float build_ms)
{
  begin_cell("Telemetry", cell(0.0f, 0.0f, 0.25f, 0.5f));
  panel_header("SYSTEM");
  const ImGuiXv6Stats &st = ImGui_ImplXv6_GetStats();
  ImGui::Text("pid");      ImGui::SameLine(110); ImGui::TextColored(accent4(), "%d", getpid());
  ImGui::Text("frame");    ImGui::SameLine(110); ImGui::TextColored(accent4(), "%.1f fps", fps);
  ImGui::Text("build UI"); ImGui::SameLine(110); ImGui::TextColored(accent4(), "%.2f ms", build_ms);
  ImGui::Text("raster");   ImGui::SameLine(110); ImGui::TextColored(accent4(), "%.2f ms", st.raster_ms);
  ImGui::Text("geometry"); ImGui::SameLine(110);
  ImGui::TextColored(accent24(), "%d vtx  %d tri  %d quads", st.vertices, st.triangles, st.rects);
  ImGui::Spacing();
  float avg = 0;
  for(int i = 0; i < kHist; i++) avg += g_fps_hist[i];
  avg /= kHist;
  char ov[32];
  snprintf(ov, sizeof(ov), "avg %.1f fps", avg);
  ImGui::PlotLines("##fps", g_fps_hist, kHist, g_hist_pos, ov, 0.0f, 40.0f,
                   ImVec2(ImGui::GetContentRegionAvail().x, 54));
  ImGui::PushStyleColor(ImGuiCol_PlotHistogram, accent24(0.9f));
  ImGui::PlotHistogram("##ms", g_ms_hist, kHist, g_hist_pos, "raster ms", 0.0f, 60.0f,
                       ImVec2(ImGui::GetContentRegionAvail().x, 44));
  ImGui::PopStyleColor();
  float budget = st.raster_ms / 33.0f;
  char bb[32];
  snprintf(bb, sizeof(bb), "frame budget %.0f%%", budget * 100);
  ImGui::PushStyleColor(ImGuiCol_PlotHistogram, budget < 0.8f ? accent4() : ImVec4(1, 0.3f, 0.3f, 1));
  ImGui::ProgressBar(budget > 1 ? 1 : budget, ImVec2(-1, 0), bb);
  ImGui::PopStyleColor();
  ImGui::End();
}

void
win_scope()
{
  begin_cell("Oscilloscope", cell(0.25f, 0.0f, 0.42f, 0.5f));
  panel_header("LISSAJOUS  X=sin(a t)  Y=sin(b t + phi)");
  ImDrawList *dl = ImGui::GetWindowDrawList();
  ImVec2 p = ImGui::GetCursorScreenPos();
  ImVec2 avail = ImGui::GetContentRegionAvail();
  avail.y -= ImGui::GetFrameHeightWithSpacing() + 2;
  if(avail.y < 40) avail.y = 40;
  ImVec2 q(p.x + avail.x, p.y + avail.y);
  dl->AddRectFilled(p, q, IM_COL32(2, 6, 14, 200), 6.0f);
  // Graticule.
  for(int i = 1; i < 10; i++){
    float x = p.x + avail.x * i / 10.0f;
    dl->AddLine(ImVec2(x, p.y), ImVec2(x, q.y), IM_COL32(80, 120, 160, i == 5 ? 70 : 28));
  }
  for(int i = 1; i < 8; i++){
    float y = p.y + avail.y * i / 8.0f;
    dl->AddLine(ImVec2(p.x, y), ImVec2(q.x, y), IM_COL32(80, 120, 160, i == 4 ? 70 : 28));
  }
  const int N = 160;
  ImVec2 pts[N];
  float cx = (p.x + q.x) * 0.5f, cy = (p.y + q.y) * 0.5f;
  float rx = avail.x * 0.44f, ry = avail.y * 0.42f;
  float phi = S.t * 0.7f;
  for(int i = 0; i < N; i++){
    float u = 2 * kPi * i / (N - 1);
    pts[i] = ImVec2(cx + rx * sinf(S.freq_a * u + phi * 0.3f),
                    cy + ry * sinf(S.freq_b * u + phi));
  }
  dl->PushClipRect(p, q, true);
  glow_polyline(dl, pts, N, accent(), S.glow);
  // A second trace: sum of sines scrolling.
  for(int i = 0; i < N; i++){
    float x = (float)i / (N - 1);
    float y = 0.45f * sinf(x * 12.0f - S.t * 3.0f) + 0.25f * sinf(x * 31.0f + S.t * 5.0f);
    pts[i] = ImVec2(p.x + x * avail.x, cy + y * ry * 0.5f + ry * 0.55f);
  }
  glow_polyline(dl, pts, N, accent2(0.9f), S.glow * 0.8f);
  dl->PopClipRect();
  dl->AddRect(p, q, accent(0.6f), 6.0f, 0, 1.0f);
  ImGui::Dummy(avail);
  ImGui::SetNextItemWidth(avail.x * 0.45f);
  ImGui::SliderFloat("a", &S.freq_a, 1.0f, 7.0f, "%.2f");
  ImGui::SameLine();
  ImGui::SetNextItemWidth(avail.x * 0.45f);
  ImGui::SliderFloat("b", &S.freq_b, 1.0f, 7.0f, "%.2f");
  ImGui::End();
}

void
win_radar()
{
  begin_cell("Radar", cell(0.67f, 0.0f, 0.33f, 0.5f));
  panel_header("SECTOR SCAN");
  ImDrawList *dl = ImGui::GetWindowDrawList();
  ImVec2 p = ImGui::GetCursorScreenPos();
  ImVec2 avail = ImGui::GetContentRegionAvail();
  float r = (avail.x < avail.y ? avail.x : avail.y) * 0.5f - 6;
  if(r < 20) r = 20;
  ImVec2 c(p.x + avail.x * 0.5f, p.y + r + 4);
  dl->AddCircleFilled(c, r, IM_COL32(2, 14, 10, 220), 64);
  ImU32 ring = ImColor::HSV(0.36f, 0.8f, 0.8f, 0.35f);
  for(int i = 1; i <= 4; i++)
    dl->AddCircle(c, r * i / 4.0f, ring, 48, 1.0f);
  dl->AddLine(ImVec2(c.x - r, c.y), ImVec2(c.x + r, c.y), ring);
  dl->AddLine(ImVec2(c.x, c.y - r), ImVec2(c.x, c.y + r), ring);
  // Sweep with a fading trail.
  float ang = fmodf(S.t * 1.6f, 2 * kPi);
  const int trail = 18;
  for(int i = trail; i >= 0; i--){
    float a0 = ang - i * 0.05f, a1 = a0 + 0.05f;
    int alpha = (int)(170.0f * (1.0f - (float)i / trail) * (0.4f + 0.6f * S.glow));
    dl->AddTriangleFilled(c, ImVec2(c.x + cosf(a0) * r, c.y + sinf(a0) * r),
                          ImVec2(c.x + cosf(a1) * r, c.y + sinf(a1) * r),
                          ImColor::HSV(0.36f, 0.9f, 1.0f, alpha / 255.0f));
  }
  dl->AddLine(c, ImVec2(c.x + cosf(ang) * r, c.y + sinf(ang) * r),
              IM_COL32(160, 255, 190, 255), 2.0f);
  // Blips light up as the beam passes.
  for(int i = 0; i < 7; i++){
    float ba = hash01(i + 300) * 2 * kPi + S.t * 0.05f * (i % 3);
    float br = (0.25f + 0.7f * hash01(i + 400)) * r;
    float d = fmodf(ang - fmodf(ba, 2 * kPi) + 4 * kPi, 2 * kPi);
    float life = 1.0f - d / (2 * kPi);
    life = life * life * life;
    ImVec2 bp(c.x + cosf(ba) * br, c.y + sinf(ba) * br);
    dl->AddCircleFilled(bp, 6.0f, ImColor::HSV(0.36f, 0.7f, 1.0f, 0.25f * life), 12);
    dl->AddCircleFilled(bp, 2.5f, ImColor::HSV(0.36f, 0.4f, 1.0f, 0.2f + 0.8f * life), 8);
  }
  dl->AddCircle(c, r, ImColor::HSV(0.36f, 0.8f, 1.0f, 0.8f), 64, 2.0f);
  ImGui::Dummy(ImVec2(avail.x, r * 2 + 8));
  ImGui::End();
}

void
win_spectrum()
{
  begin_cell("Spectrum", cell(0.0f, 0.5f, 0.42f, 0.5f));
  panel_header("SPECTRUM ANALYZER");
  static float peak[32], peak_v[32];
  ImDrawList *dl = ImGui::GetWindowDrawList();
  ImVec2 p = ImGui::GetCursorScreenPos();
  ImVec2 avail = ImGui::GetContentRegionAvail();
  const int n = 32;
  float bw = avail.x / n;
  float dt = ImGui::GetIO().DeltaTime;
  dl->AddRectFilled(p, ImVec2(p.x + avail.x, p.y + avail.y), IM_COL32(4, 3, 14, 200), 6.0f);
  for(int i = 0; i < n; i++){
    float x = (float)i / n;
    float v = 0.55f + 0.35f * sinf(S.t * (1.3f + x * 3.0f) + i * 0.7f) *
              sinf(S.t * 0.7f + i * 0.31f);
    v *= 1.0f - 0.55f * x;
    v += 0.15f * sinf(S.t * 9.0f + i * 1.7f) * hash01(i);
    v += S.pulse * 0.4f;
    v = v < 0.02f ? 0.02f : v > 1.0f ? 1.0f : v;
    if(v > peak[i]){ peak[i] = v; peak_v[i] = 0; }
    else { peak_v[i] += dt * 1.4f; peak[i] -= peak_v[i] * dt; if(peak[i] < v) peak[i] = v; }
    float h = v * (avail.y - 8);
    float x0 = p.x + i * bw + 2, x1 = p.x + (i + 1) * bw - 2;
    float yb = p.y + avail.y - 4;
    ImU32 top = ImColor::HSV(S.hue2 + (S.hue - S.hue2) * x, 0.85f, 1.0f);
    ImU32 bot = ImColor::HSV(S.hue, 0.85f, 0.35f);
    dl->AddRectFilledMultiColor(ImVec2(x0, yb - h), ImVec2(x1, yb), top, top, bot, bot);
    float py = yb - peak[i] * (avail.y - 8);
    dl->AddRectFilled(ImVec2(x0, py - 3), ImVec2(x1, py - 1), IM_COL32(255, 255, 255, 220));
  }
  ImGui::Dummy(avail);
  ImGui::End();
}

void
win_gauges()
{
  begin_cell("Gauges", cell(0.42f, 0.5f, 0.25f, 0.5f));
  panel_header("CORE  /  FLUX");
  float r = ImGui::GetContentRegionAvail().x * 0.24f;
  if(r > 70) r = 70;
  if(r < 30) r = 30;
  float a = 50 + 40 * sinf(S.t * 0.9f) * S.speed + S.pulse * 30;
  float b = 30 + 25 * sinf(S.t * 1.7f + 1.0f) + 20 * S.glow;
  arc_gauge("CORE %", a < 0 ? 0 : a, 100, r, accent());
  ImGui::SameLine();
  arc_gauge("FLUX", b, 100, r, accent2());
  ImGui::End();
}

void
win_controls()
{
  begin_cell("Controls", cell(0.67f, 0.5f, 0.33f, 0.28f));
  static const char *names[] = { "Synthwave", "Cyber Amber", "Matrix", "Ultraviolet" };
  int pr = S.preset;
  ImGui::SetNextItemWidth(-80);
  if(ImGui::Combo("theme", &pr, names, 4))
    set_preset(pr);
  ImGui::SetNextItemWidth(-80);
  ImGui::SliderFloat("accent", &S.hue, 0.0f, 1.0f, "hue %.2f");
  ImGui::SetNextItemWidth(-80);
  ImGui::SliderFloat("glow", &S.glow, 0.0f, 1.0f, "%.2f");
  ImGui::SetNextItemWidth(-80);
  ImGui::SliderFloat("speed", &S.speed, 0.0f, 3.0f, "%.1fx");
  ImGui::Checkbox("grid", &S.grid); ImGui::SameLine();
  ImGui::Checkbox("stars", &S.stars); ImGui::SameLine();
  ImGui::Checkbox("sun", &S.sun);
  if(ImGui::Checkbox("ImGui demo", &g_show_demo))
    logf_(accent(), "ImGui demo window %s", g_show_demo ? "opened" : "closed");
  ImGui::SetNextItemWidth(-80);
  ImGui::InputText("callsign", S.callsign, sizeof(S.callsign));
  ImGui::PushStyleColor(ImGuiCol_Button, accent24(0.55f, 0.8f));
  if(ImGui::Button("  PULSE  ", ImVec2(-1, 0))){
    S.pulse = 1.0f;
    logf_(accent2(), "pulse fired by %s", S.callsign);
  }
  ImGui::PopStyleColor();
  ImGui::End();
}

void
win_log()
{
  begin_cell("Log", cell(0.67f, 0.78f, 0.33f, 0.22f));
  ImGui::BeginChild("##log", ImVec2(0, 0), 0, ImGuiWindowFlags_None);
  int first = g_log_n > kLog ? g_log_n - kLog : 0;
  for(int i = first; i < g_log_n; i++){
    LogLine &l = g_log[i % kLog];
    ImGui::TextDisabled("[%7.2f]", l.t);
    ImGui::SameLine();
    ImGui::PushStyleColor(ImGuiCol_Text, l.col);
    ImGui::TextUnformatted(l.text);
    ImGui::PopStyleColor();
  }
  static int seen;
  if(seen != g_log_n){
    ImGui::SetScrollHereY(1.0f);
    seen = g_log_n;
  }
  ImGui::EndChild();
  ImGui::End();
}

// ---------------------------------------------------------------------------
// Frame.

unsigned long g_last_frame_us;
float g_fps;
float g_build_ms;

void
frame()
{
  unsigned long t0 = ImGui_ImplXv6_TimeUs();
  if(g_last_frame_us){
    float dt = (t0 - g_last_frame_us) / 1e6f;
    float f = dt > 0 ? 1.0f / dt : 0;
    g_fps = g_fps == 0 ? f : g_fps * 0.9f + f * 0.1f;
  }
  g_last_frame_us = t0;

  ImGui_ImplXv6_NewFrame();
  ImGui::NewFrame();
  float dt = ImGui::GetIO().DeltaTime;
  S.t += dt * S.speed;
  if(S.pulse > 0){
    S.pulse -= dt * 1.5f;
    if(S.pulse < 0) S.pulse = 0;
  }
  apply_theme();
  draw_background();
  top_bar(g_fps);
  win_telemetry(g_fps, g_build_ms);
  win_scope();
  win_radar();
  win_spectrum();
  win_gauges();
  win_controls();
  win_log();
  if(g_show_demo){
    ImGui::ShowDemoWindow(&g_show_demo);
    // ShowDemoWindow() picks its own first position (650, 20), off a
    // 594-wide client: move it into view once it exists.
    static bool placed;
    if(!placed){
      ImGuiViewport *vp = ImGui::GetMainViewport();
      ImGui::SetWindowPos("Dear ImGui Demo",
                          ImVec2(vp->Size.x * 0.12f, vp->Size.y * 0.10f));
      ImGui::SetWindowSize("Dear ImGui Demo",
                           ImVec2(vp->Size.x * 0.6f, vp->Size.y * 0.8f));
      placed = true;
    }
  }
  ImGui::Render();
  unsigned long t1 = ImGui_ImplXv6_TimeUs();
  ImGui_ImplXv6_RenderDrawData(ImGui::GetDrawData());
  g_build_ms = (t1 - t0) / 1000.0f;

  g_fps_hist[g_hist_pos] = g_fps;
  g_ms_hist[g_hist_pos] = ImGui_ImplXv6_GetStats().raster_ms;
  g_hist_pos = (g_hist_pos + 1) % kHist;
}

LRESULT
WndProc(HWND w, uint msg, WPARAM wp, LPARAM lp)
{
  if(ImGui_ImplXv6_WndProcHandler(w, msg, wp, lp))
    return 0;
  switch(msg){
  case WM_TIMER:
    frame();
    InvalidateRect(w, 0, 0);
    return 0;
  case WM_PAINT: {
    PAINTSTRUCT ps;
    HDC dc = BeginPaint(w, &ps);
    const COLORREF *px = ImGui_ImplXv6_Pixels();
    if(px)
      SetDIBitsToDevice(dc, 0, 0, g_w, g_h, px);
    EndPaint(w, &ps);
    return 0;
  }
  case WM_CLOSE:
    DestroyWindow(w);
    return 0;
  case WM_DESTROY:
    PostQuitMessage(0);
    return 0;
  }
  return DefWindowProc(w, msg, wp, lp);
}

} // namespace

int
main(int argc, char **argv)
{
  for(int i = 1; i < argc; i++)
    if(strcmp(argv[i], "-d") == 0)
      g_show_demo = true;
  if(WinInit() < 0){
    printf("imguidemo: no window system\n");
    exit(1);
  }
  int sw = GetSystemMetrics(SM_CXSCREEN), sh = GetSystemMetrics(SM_CYSCREEN);
  int tb = GetSystemMetrics(SM_CYTASKBAR);
  int ww = sw - 40 < 1100 ? sw - 40 : 1100;
  int wh = sh - tb - 30 < 680 ? sh - tb - 30 : 680;
  WNDCLASS wc = { "ImGuiDeck", WndProc, (COLORREF)-1, 0 };
  RegisterClass(&wc);
  g_hwnd = CreateWindow("ImGuiDeck", "Neon Control Deck - Dear ImGui on xv6",
                        WS_OVERLAPPEDWINDOW | WS_VISIBLE,
                        (sw - ww) / 2, (sh - tb - wh) / 2, ww, wh, 0, 0, 0);
  if(!g_hwnd){
    printf("imguidemo: CreateWindow failed\n");
    exit(1);
  }
  RECT rc;
  GetClientRect(g_hwnd, &rc);
  g_w = rc.right - rc.left;
  g_h = rc.bottom - rc.top;

  IMGUI_CHECKVERSION();
  ImGui::CreateContext();
  ImGuiIO &io = ImGui::GetIO();
  io.ConfigFlags |= ImGuiConfigFlags_NavEnableKeyboard;
  ImGui::GetStyle().FontSizeBase = 14.0f;
  if(!ImGui_ImplXv6_Init(g_hwnd, g_w, g_h)){
    printf("imguidemo: no memory for a %dx%d backbuffer\n", g_w, g_h);
    exit(1);
  }
  set_preset(0);
  logf_(accent(), "Dear ImGui %s up, %dx%d client", IMGUI_VERSION, g_w, g_h);
  logf_(accent2(), "software rasterizer -> win32k SetDIBitsToDevice");
  printf("imguidemo: %dx%d, Dear ImGui %s\n", g_w, g_h, IMGUI_VERSION);

  frame();
  InvalidateRect(g_hwnd, 0, 0);
  SetTimer(g_hwnd, 1, 33);
  MSG m;
  while(GetMessage(&m, 0, 0, 0))
    DispatchMessage(&m);
  ImGui_ImplXv6_Shutdown();
  ImGui::DestroyContext();
  exit(0);
}
