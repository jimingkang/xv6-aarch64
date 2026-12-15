// imgui_impl_xv6.h -- Dear ImGui platform + renderer backend for xv6 win32k.
//
// Platform: win32.c messages (WM_MOUSEMOVE, WM_LBUTTONDOWN, WM_CHAR, ...)
// become ImGuiIO events.  Renderer: a software rasterizer that draws
// ImDrawData into a COLORREF bitmap, which the window's WM_PAINT hands to
// win32k with SetDIBitsToDevice().  ImGui's ImU32 colours are 0xAABBGGRR,
// the same byte order as COLORREF, so no conversion is needed on output.
#pragma once

#include "imgui.h"

extern "C" {
#include "user/win32.h"
}

struct ImGuiXv6Stats {
  int vertices;
  int triangles;      // general-path triangles
  int rects;          // fast-path axis-aligned quads (solid + textured)
  float raster_ms;    // last ImGui_ImplXv6_RenderDrawData()
};

// Platform
bool  ImGui_ImplXv6_Init(HWND hwnd, int width, int height);
void  ImGui_ImplXv6_Shutdown();
void  ImGui_ImplXv6_NewFrame();
// Feed a window message; returns true if ImGui consumed it.
bool  ImGui_ImplXv6_WndProcHandler(HWND hwnd, uint msg, WPARAM wp, LPARAM lp);

// Renderer: draw into the backbuffer (width x height COLORREF, top-down).
void  ImGui_ImplXv6_RenderDrawData(ImDrawData *draw_data);
const COLORREF *ImGui_ImplXv6_Pixels();
const ImGuiXv6Stats &ImGui_ImplXv6_GetStats();

// Microseconds since boot (clock_us syscall).
unsigned long ImGui_ImplXv6_TimeUs();
