// gldemo: "HOLO LAB" -- xgl (software OpenGL 1.x, user/gl) rendering a 3D
// scene that Dear ImGui shows in a window and controls from a side panel.
//
// Each frame: xgl draws the scene into its own colour/depth buffers; that
// colour buffer is handed to ImGui as an RGBA32 texture (an ImTextureData
// the backend samples directly) and appears through ImGui::Image(); then
// ImGui's draw lists are rasterized and the window is blitted.
//
// Drag the viewport to orbit, mouse wheel to zoom.
//
// The CSI camera (camfeed: camview's capture thread, auto exposure and
// demo feed) shows in its own "CAMERA" window and streams into a GL
// texture (glTexSubImage2D each new picture): the "Camera holo" scene puts
// it on a floating screen and a cube, and "camera texture" wraps it around
// the other scenes' objects.
//
//   gldemo [-d] [-s scene] [width height]     -d: demo camera feed
#include "imgui.h"
#include "imgui_impl_xv6.h"
#include <math.h>
#include <string.h>
#include <stdio.h>
#include <stdlib.h>
#include <stdint.h>

extern "C" {
#include "user/gl/gl.h"
#include "user/gl/glshapes.h"
#include "user/camfeed.h"
}

namespace {

HWND g_hwnd;
int g_w, g_h;

struct Lab {
  int scene = 0;                 // 0 knot, 1 gears, 2 city, 3 planet, 4 camera
  bool camtex = false;           // camera picture as the texture of 0/2/3
  bool camwin = true;            // CAMERA window open
  int shading = 1;               // 0 flat, 1 smooth, 2 wire
  bool lighting = true, fog = true, texture = true, cull = true;
  bool autorot = true, grid = true, stars = true;
  float yaw = 30, pitch = 20, dist = 9, fov = 50;
  float spin = 40;               // deg/s
  float res = 0.75f;             // render scale
  ImVec4 key = ImVec4(0.0f, 0.9f, 1.0f, 1), fill = ImVec4(1.0f, 0.2f, 0.6f, 1);
  ImVec4 body = ImVec4(0.75f, 0.75f, 0.85f, 1);
  float t = 0, angle = 0;
  float gl_ms = 0, ui_ms = 0, fps = 0;
  unsigned tris = 0, pixels = 0;
  float fps_hist[90], gl_hist[90];
  int hist = 0;
} L;

xglContext *g_gl;
GLuint g_tex_grid, g_tex_planet;
ImTextureData g_view;            // the GL colour buffer, as an ImGui texture

// Camera: the newest picture copied out of camfeed's ring (so ImGui can
// sample it after the capture thread moved on) and into GL texture g_tex_cam.
GLuint g_tex_cam;
ImTextureData g_camtex;
unsigned g_cam_pix[CAMFEED_W * CAMFEED_H];
unsigned g_cam_frames;           // picture number in g_cam_pix
bool g_cam_ok;                   // camfeed_start() succeeded
float g_cam_fps;
unsigned long g_cam_t;
unsigned g_cam_t_frames;
unsigned long g_last_us;

// ------------------------------------------------------------- textures

void
make_textures()
{
  static unsigned char px[64 * 64 * 4];
  // Neon tile: dark cell, bright edges, a diagonal accent.
  for(int y = 0; y < 64; y++)
    for(int x = 0; x < 64; x++){
      unsigned char *p = &px[(y * 64 + x) * 4];
      int ex = x % 16 == 0 || x % 16 == 15, ey = y % 16 == 0 || y % 16 == 15;
      int diag = ((x + y) % 32) < 2;
      int v = ex || ey ? 255 : diag ? 140 : 40;
      p[0] = (unsigned char)(v * 0.5f);
      p[1] = (unsigned char)v;
      p[2] = 255;
      p[3] = 255;
      if(!(ex || ey) && !diag){ p[0] = 30; p[1] = 34; p[2] = 70; }
    }
  glGenTextures(1, &g_tex_grid);
  glBindTexture(GL_TEXTURE_2D, g_tex_grid);
  glTexImage2D(GL_TEXTURE_2D, 0, GL_RGBA, 64, 64, 0, GL_RGBA, GL_UNSIGNED_BYTE, px);
  glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MAG_FILTER, GL_LINEAR);

  // Banded gas-giant texture.
  for(int y = 0; y < 64; y++)
    for(int x = 0; x < 64; x++){
      unsigned char *p = &px[(y * 64 + x) * 4];
      float b = 0.5f + 0.5f * sinf(y * 0.45f + 2.0f * sinf(x * 0.098f));
      float c = 0.5f + 0.5f * sinf(y * 1.3f);
      p[0] = (unsigned char)(200 * b + 40 * c);
      p[1] = (unsigned char)(110 * b + 30);
      p[2] = (unsigned char)(70 + 120 * (1 - b));
      p[3] = 255;
    }
  glGenTextures(1, &g_tex_planet);
  glBindTexture(GL_TEXTURE_2D, g_tex_planet);
  glTexImage2D(GL_TEXTURE_2D, 0, GL_RGBA, 64, 64, 0, GL_RGBA, GL_UNSIGNED_BYTE, px);
  glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MAG_FILTER, GL_LINEAR);
  glBindTexture(GL_TEXTURE_2D, 0);
}

// --------------------------------------------------------------- camera

void
camera_init(int flags)
{
  memset(g_cam_pix, 0, sizeof g_cam_pix);
  glGenTextures(1, &g_tex_cam);
  glBindTexture(GL_TEXTURE_2D, g_tex_cam);
  glTexImage2D(GL_TEXTURE_2D, 0, GL_RGBA, CAMFEED_W, CAMFEED_H, 0, GL_RGBA,
               GL_UNSIGNED_BYTE, g_cam_pix);
  glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MIN_FILTER, GL_LINEAR);
  glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MAG_FILTER, GL_LINEAR);
  glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_WRAP_S, GL_CLAMP_TO_EDGE);
  glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_WRAP_T, GL_CLAMP_TO_EDGE);
  g_camtex.Width = CAMFEED_W;
  g_camtex.Height = CAMFEED_H;
  g_camtex.Format = ImTextureFormat_RGBA32;
  g_camtex.BytesPerPixel = 4;
  g_camtex.Pixels = (unsigned char *)g_cam_pix;
  g_cam_ok = camfeed_start(flags) == 0;
  if(!g_cam_ok)
    printf("gldemo: camera unavailable\n");
}

// Once per frame: take a new picture if the capture thread has one.
void
camera_update()
{
  if(!g_cam_ok)
    return;
  unsigned n;
  const unsigned *px = camfeed_lock(&n);
  if(px && n != g_cam_frames){
    memcpy(g_cam_pix, px, sizeof g_cam_pix);
    g_cam_frames = n;
  }
  camfeed_unlock();
  if(px && n == g_cam_frames){
    glBindTexture(GL_TEXTURE_2D, g_tex_cam);
    glTexSubImage2D(GL_TEXTURE_2D, 0, 0, 0, CAMFEED_W, CAMFEED_H, GL_RGBA,
                    GL_UNSIGNED_BYTE, g_cam_pix);
  }
  unsigned long now = ImGui_ImplXv6_TimeUs();
  if(now - g_cam_t >= 1000000){
    if(g_cam_t)
      g_cam_fps = (g_cam_frames - g_cam_t_frames) * 1e6f / (now - g_cam_t);
    g_cam_t = now;
    g_cam_t_frames = g_cam_frames;
  }
}

// ---------------------------------------------------------------- scene

void material(const ImVec4 &c, float shine);

// The texture for a scene object: the camera picture if asked for.
void
bind_tex(GLuint t)
{
  glEnable(GL_TEXTURE_2D);
  glBindTexture(GL_TEXTURE_2D, L.camtex && g_cam_ok ? g_tex_cam : t);
}

// The camera scene: a floating 4:3 screen with a neon frame, swaying, and a
// camera-textured cube orbiting below it.
void
draw_camera_scene()
{
  float sw = 3.2f, sh = 2.4f;
  glPushMatrix();
  glTranslatef(0, 0.6f, 0);
  glRotatef(18 * sinf(L.t * 0.6f), 0, 1, 0);
  glRotatef(4 * sinf(L.t * 0.9f), 1, 0, 0);
  glDisable(GL_LIGHTING);
  glDisable(GL_CULL_FACE);
  glEnable(GL_TEXTURE_2D);
  glBindTexture(GL_TEXTURE_2D, g_tex_cam);
  glColor3f(1, 1, 1);
  glBegin(GL_QUADS);             // picture row 0 (t = 0) at the top
  glTexCoord2f(0, 1); glVertex3f(-sw, -sh, 0);
  glTexCoord2f(1, 1); glVertex3f(sw, -sh, 0);
  glTexCoord2f(1, 0); glVertex3f(sw, sh, 0);
  glTexCoord2f(0, 0); glVertex3f(-sw, sh, 0);
  glEnd();
  glDisable(GL_TEXTURE_2D);
  // Back of the screen, dark, and the neon frame.
  glColor3f(0.05f, 0.05f, 0.12f);
  glBegin(GL_QUADS);
  glVertex3f(-sw, -sh, -0.02f); glVertex3f(-sw, sh, -0.02f);
  glVertex3f(sw, sh, -0.02f); glVertex3f(sw, -sh, -0.02f);
  glEnd();
  glLineWidth(3);
  float b = 0.12f, pulse = 0.6f + 0.4f * sinf(L.t * 3);
  glColor3f(L.key.x * pulse, L.key.y * pulse, L.key.z * pulse);
  glBegin(GL_LINE_LOOP);
  glVertex3f(-sw - b, -sh - b, 0.01f); glVertex3f(sw + b, -sh - b, 0.01f);
  glVertex3f(sw + b, sh + b, 0.01f); glVertex3f(-sw - b, sh + b, 0.01f);
  glEnd();
  glColor3f(L.fill.x, L.fill.y, L.fill.z);
  glBegin(GL_LINES);             // corner ticks
  float c = 0.6f, e = sw + 2 * b, f = sh + 2 * b;
  glVertex3f(-e, f, 0.01f); glVertex3f(-e + c, f, 0.01f);
  glVertex3f(-e, f, 0.01f); glVertex3f(-e, f - c, 0.01f);
  glVertex3f(e, -f, 0.01f); glVertex3f(e - c, -f, 0.01f);
  glVertex3f(e, -f, 0.01f); glVertex3f(e, -f + c, 0.01f);
  glEnd();
  glLineWidth(1);
  glPopMatrix();

  // A lit, camera-textured cube circling under the screen.
  if(L.lighting) glEnable(GL_LIGHTING);
  if(L.cull) glEnable(GL_CULL_FACE);
  glPushMatrix();
  float a = L.angle * 0.02f;
  glTranslatef(4.2f * cosf(a), -1.6f, 4.2f * sinf(a));
  glRotatef(L.angle, 0, 1, 0);
  glRotatef(L.angle * 0.6f, 1, 0, 0);
  glEnable(GL_TEXTURE_2D);
  glBindTexture(GL_TEXTURE_2D, g_tex_cam);
  material(ImVec4(1, 1, 1, 1), 30);
  xglCube(1.4f);
  glDisable(GL_TEXTURE_2D);
  glPopMatrix();
}

void
material(const ImVec4 &c, float shine)
{
  float d[4] = { c.x, c.y, c.z, 1 }, s[4] = { 0.7f, 0.7f, 0.7f, 1 };
  glMaterialfv(GL_FRONT, GL_AMBIENT_AND_DIFFUSE, d);
  glMaterialfv(GL_FRONT, GL_SPECULAR, s);
  glMaterialf(GL_FRONT, GL_SHININESS, shine);
  glColor3f(c.x, c.y, c.z);
}

void
draw_stars()
{
  static float pts[120][3];
  static bool init;
  if(!init){
    unsigned s = 7;
    for(auto &p : pts){
      for(int k = 0; k < 3; k++){
        s = s * 1103515245u + 12345u;
        p[k] = ((s >> 8) % 2000) / 1000.0f - 1;
      }
      float l = sqrtf(p[0] * p[0] + p[1] * p[1] + p[2] * p[2]) + 1e-3f;
      for(int k = 0; k < 3; k++) p[k] = p[k] / l * 40;
    }
    init = true;
  }
  glDisable(GL_LIGHTING);
  glDisable(GL_FOG);
  glPointSize(2);
  glBegin(GL_POINTS);
  for(int i = 0; i < 120; i++){
    float tw = 0.6f + 0.4f * sinf(L.t * 3 + i);
    glColor3f(0.7f * tw, 0.85f * tw, tw);
    glVertex3f(pts[i][0], pts[i][1], pts[i][2]);
  }
  glEnd();
  glPointSize(1);
}

void
render_gl(int w, int h)
{
  if(xglWidth(g_gl) != w || xglHeight(g_gl) != h)
    xglResize(g_gl, w, h);
  unsigned long t0 = ImGui_ImplXv6_TimeUs();
  glViewport(0, 0, w, h);
  glClearColor(0.02f, 0.02f, 0.07f, 1);
  glClear(GL_COLOR_BUFFER_BIT | GL_DEPTH_BUFFER_BIT);

  glMatrixMode(GL_PROJECTION);
  glLoadIdentity();
  gluPerspective(L.fov, (double)w / h, 0.5, 80);
  glMatrixMode(GL_MODELVIEW);
  glLoadIdentity();
  glTranslatef(0, 0, -L.dist);
  glRotatef(L.pitch, 1, 0, 0);
  glRotatef(L.yaw, 0, 1, 0);

  if(L.stars)
    draw_stars();

  // Two coloured lights orbiting the scene.
  float a = L.t * 0.8f;
  float k[4] = { L.key.x, L.key.y, L.key.z, 1 }, f[4] = { L.fill.x, L.fill.y, L.fill.z, 1 };
  float p0[4] = { 6 * cosf(a), 4, 6 * sinf(a), 1 }, p1[4] = { -6 * cosf(a), -2, -6 * sinf(a), 1 };
  float amb[4] = { 0.30f, 0.30f, 0.38f, 1 };
  glLightModelfv(GL_LIGHT_MODEL_AMBIENT, amb);
  glLightfv(GL_LIGHT0, GL_POSITION, p0);
  glLightfv(GL_LIGHT0, GL_DIFFUSE, k);
  glLightfv(GL_LIGHT0, GL_SPECULAR, k);
  glLightfv(GL_LIGHT1, GL_POSITION, p1);
  glLightfv(GL_LIGHT1, GL_DIFFUSE, f);
  glLightfv(GL_LIGHT1, GL_SPECULAR, f);
  glEnable(GL_LIGHT0);
  glEnable(GL_LIGHT1);

  if(L.fog){
    float fc[4] = { 0.02f, 0.02f, 0.07f, 1 };
    glEnable(GL_FOG);
    glFogi(GL_FOG_MODE, GL_LINEAR);
    glFogf(GL_FOG_START, L.dist - 2);
    glFogf(GL_FOG_END, L.dist + 14);
    glFogfv(GL_FOG_COLOR, fc);
  } else
    glDisable(GL_FOG);

  if(L.grid){
    glDisable(GL_LIGHTING);
    glColor3f(0.9f, 0.1f, 0.6f);
    glPushMatrix();
    glTranslatef(0, -2.6f, 0);
    xglGrid(24, 16);
    glPopMatrix();
  }

  // Marker spheres where the lights are.
  glDisable(GL_LIGHTING);
  glPushMatrix(); glTranslatef(p0[0], p0[1], p0[2]); glColor3f(k[0], k[1], k[2]); xglSphere(0.15f, 6, 4); glPopMatrix();
  glPushMatrix(); glTranslatef(p1[0], p1[1], p1[2]); glColor3f(f[0], f[1], f[2]); xglSphere(0.15f, 6, 4); glPopMatrix();

  if(L.lighting) glEnable(GL_LIGHTING); else glDisable(GL_LIGHTING);
  if(L.cull) glEnable(GL_CULL_FACE); else glDisable(GL_CULL_FACE);
  glShadeModel(L.shading == 0 ? GL_FLAT : GL_SMOOTH);
  glPolygonMode(GL_FRONT_AND_BACK, L.shading == 2 ? GL_LINE : GL_FILL);

  glPushMatrix();
  switch(L.scene){
  case 0:
    glRotatef(L.angle, 0, 1, 0);
    glRotatef(L.angle * 0.37f, 1, 0, 0);
    if(L.texture) bind_tex(g_tex_grid);
    material(L.body, 40);
    xglTorusKnot(2, 3, 2.6f, 0.45f, 96, 10);
    break;
  case 1:
    glRotatef(L.angle * 0.3f, 0, 1, 0);
    glPushMatrix(); glTranslatef(-3, -2, 0); glRotatef(L.angle, 0, 0, 1);
    material(ImVec4(0.9f, 0.15f, 0.1f, 1), 32); xglGear(1, 4, 1, 20, 0.7f); glPopMatrix();
    glPushMatrix(); glTranslatef(3.1f, -2, 0); glRotatef(-2 * L.angle - 9, 0, 0, 1);
    material(ImVec4(0.1f, 0.85f, 0.3f, 1), 32); xglGear(0.5f, 2, 2, 10, 0.7f); glPopMatrix();
    glPushMatrix(); glTranslatef(-3.1f, 4.2f, 0); glRotatef(-2 * L.angle - 25, 0, 0, 1);
    material(ImVec4(0.2f, 0.3f, 1.0f, 1), 32); xglGear(1.3f, 2, 0.5f, 10, 0.7f); glPopMatrix();
    break;
  case 2: {
    if(L.texture) bind_tex(g_tex_grid);
    material(L.body, 20);
    for(int z = -3; z <= 3; z++)
      for(int x = -3; x <= 3; x++){
        float hgt = 0.6f + 0.5f * (1 + sinf(L.t * 2 + x * 0.9f + z * 0.7f));
        glPushMatrix();
        glTranslatef(x * 1.3f, -2.6f + hgt, z * 1.3f);
        glScalef(1, hgt * 2, 1);
        xglCube(1.0f);
        glPopMatrix();
      }
    break;
  }
  case 3:
    glRotatef(23, 0, 0, 1);
    glPushMatrix();
    glRotatef(L.angle, 0, 1, 0);
    glRotatef(90, 1, 0, 0);
    if(L.texture) bind_tex(g_tex_planet);
    material(ImVec4(1, 1, 1, 1), 10);
    xglSphere(2.2f, 24, 16);
    glPopMatrix();
    glDisable(GL_TEXTURE_2D);
    glDisable(GL_CULL_FACE);
    material(ImVec4(0.8f, 0.7f, 0.9f, 1), 60);
    glRotatef(90, 1, 0, 0);
    xglTorus(0.08f, 3.4f, 4, 48);
    xglTorus(0.05f, 3.9f, 4, 48);
    break;
  case 4:
    draw_camera_scene();
    break;
  }
  glPopMatrix();
  glDisable(GL_TEXTURE_2D);
  glPolygonMode(GL_FRONT_AND_BACK, GL_FILL);

  xglStats(g_gl, &L.tris, &L.pixels);
  L.gl_ms = (ImGui_ImplXv6_TimeUs() - t0) / 1000.0f;

  // Hand the colour buffer to ImGui (sampled in place, RGBA32).
  g_view.Width = w;
  g_view.Height = h;
  g_view.Format = ImTextureFormat_RGBA32;
  g_view.BytesPerPixel = 4;
  g_view.Pixels = (unsigned char *)xglColorBuffer(g_gl);
}

// ------------------------------------------------------------------- ui

void
theme()
{
  ImGuiStyle &s = ImGui::GetStyle();
  s.WindowRounding = 8; s.FrameRounding = 5; s.GrabRounding = 5; s.TabRounding = 5;
  s.WindowBorderSize = 1; s.FrameBorderSize = 1;
  s.WindowTitleAlign = ImVec2(0.5f, 0.5f);
  ImVec4 *c = s.Colors;
  c[ImGuiCol_WindowBg] = ImVec4(0.04f, 0.05f, 0.11f, 0.94f);
  c[ImGuiCol_Border] = ImVec4(0.0f, 0.9f, 1.0f, 0.45f);
  c[ImGuiCol_TitleBg] = ImVec4(0.06f, 0.07f, 0.16f, 1);
  c[ImGuiCol_TitleBgActive] = ImVec4(0.20f, 0.06f, 0.30f, 1);
  c[ImGuiCol_FrameBg] = ImVec4(0.10f, 0.12f, 0.25f, 0.9f);
  c[ImGuiCol_FrameBgHovered] = ImVec4(0.16f, 0.20f, 0.40f, 1);
  c[ImGuiCol_FrameBgActive] = ImVec4(0.25f, 0.12f, 0.40f, 1);
  c[ImGuiCol_CheckMark] = ImVec4(0.0f, 0.9f, 1.0f, 1);
  c[ImGuiCol_SliderGrab] = ImVec4(0.0f, 0.9f, 1.0f, 1);
  c[ImGuiCol_SliderGrabActive] = ImVec4(1.0f, 0.2f, 0.6f, 1);
  c[ImGuiCol_Button] = ImVec4(0.0f, 0.45f, 0.65f, 0.5f);
  c[ImGuiCol_ButtonHovered] = ImVec4(0.0f, 0.75f, 0.9f, 0.8f);
  c[ImGuiCol_ButtonActive] = ImVec4(1.0f, 0.2f, 0.6f, 1);
  c[ImGuiCol_Header] = ImVec4(0.45f, 0.15f, 0.8f, 0.5f);
  c[ImGuiCol_HeaderHovered] = ImVec4(0.6f, 0.25f, 1.0f, 0.7f);
  c[ImGuiCol_HeaderActive] = ImVec4(1.0f, 0.2f, 0.6f, 1);
  c[ImGuiCol_PlotLines] = ImVec4(0.0f, 0.9f, 1.0f, 1);
  c[ImGuiCol_PlotHistogram] = ImVec4(1.0f, 0.2f, 0.6f, 1);
  c[ImGuiCol_Separator] = ImVec4(0.0f, 0.9f, 1.0f, 0.3f);
  c[ImGuiCol_Text] = ImVec4(0.86f, 0.94f, 1.0f, 1);
}

void
camera_window(float W, float H)
{
  // Bottom left, over the viewport: a quarter of the window wide at most
  // 344 (the camera's 320x240 plus chrome).
  float cw = W * 0.3f > 344 ? 344 : W * 0.3f < 180 ? 180 : W * 0.3f;
  float ch = cw * 0.75f + 62;
  ImGui::SetNextWindowPos(ImVec2(16, H - ch - 12), ImGuiCond_FirstUseEver);
  ImGui::SetNextWindowSize(ImVec2(cw, ch), ImGuiCond_FirstUseEver);
  ImGui::PushStyleVar(ImGuiStyleVar_WindowPadding, ImVec2(4, 4));
  if(ImGui::Begin("CAMERA  //  csi0", &L.camwin)){
    struct camfeed_info ci;
    memset(&ci, 0, sizeof ci);
    if(g_cam_ok)
      camfeed_get_info(&ci);
    // Picture, 4:3, as large as the window allows.
    ImVec2 avail = ImGui::GetContentRegionAvail();
    avail.y -= ImGui::GetFrameHeightWithSpacing() + ImGui::GetTextLineHeightWithSpacing();
    float iw = avail.x, ih = iw * 3 / 4;
    if(ih > avail.y){ ih = avail.y; iw = ih * 4 / 3; }
    if(iw < 16) iw = 16;
    if(ih < 12) ih = 12;
    ImVec2 p = ImGui::GetCursorScreenPos();
    ImGui::Image(ImTextureRef((ImTextureID)(intptr_t)&g_camtex), ImVec2(iw, ih));
    ImDrawList *dl = ImGui::GetWindowDrawList();
    ImVec2 q(p.x + iw, p.y + ih);
    const char *src[] = { "WAIT", "LIVE", "LIVE", "DEMO" };
    bool blink = ((int)(L.t * 2)) & 1;
    ImU32 rec = ci.source == 3 ? IM_COL32(255, 200, 0, 230) : IM_COL32(255, 40, 60, 230);
    if(ci.paused)
      dl->AddText(ImVec2(p.x + 8, p.y + 6), IM_COL32(255, 255, 255, 230), "|| PAUSED");
    else {
      if(blink || ci.source == 3)
        dl->AddCircleFilled(ImVec2(p.x + 12, p.y + 13), 5, rec);
      dl->AddText(ImVec2(p.x + 22, p.y + 6), rec, src[ci.source & 3]);
    }
    char s[64];
    snprintf(s, sizeof s, "#%u  %.1f fps", ci.frames, g_cam_fps);
    ImVec2 ts = ImGui::CalcTextSize(s);
    if(ts.x + 80 < iw)               // room next to the LIVE/DEMO tag
      dl->AddText(ImVec2(q.x - ts.x - 8, p.y + 6), IM_COL32(0, 229, 255, 220), s);
    // Viewfinder: centre cross and corner brackets.
    ImVec2 m((p.x + q.x) / 2, (p.y + q.y) / 2);
    ImU32 vc = IM_COL32(0, 229, 255, 150);
    dl->AddLine(ImVec2(m.x - 10, m.y), ImVec2(m.x + 10, m.y), vc);
    dl->AddLine(ImVec2(m.x, m.y - 10), ImVec2(m.x, m.y + 10), vc);
    float cl = 16;
    ImU32 hc = IM_COL32(255, 46, 151, 200);
    dl->AddLine(ImVec2(p.x + 4, q.y - 4 - cl), ImVec2(p.x + 4, q.y - 4), hc, 2);
    dl->AddLine(ImVec2(p.x + 4, q.y - 4), ImVec2(p.x + 4 + cl, q.y - 4), hc, 2);
    dl->AddLine(ImVec2(q.x - 4, p.y + 24), ImVec2(q.x - 4, p.y + 24 + cl), hc, 2);
    dl->AddLine(ImVec2(q.x - 4 - cl, p.y + 24), ImVec2(q.x - 4, p.y + 24), hc, 2);
    if(ci.source == 1 || ci.source == 2)
      ImGui::TextDisabled("%s  exp %d  gain %d  mean %u  %.1f ms",
                          ci.source == 1 ? "DMA" : "read", ci.exposure,
                          ci.gain, ci.mean, ci.convert_ms);
    else
      ImGui::TextDisabled("%s  decode %.1f ms", g_cam_ok ? (ci.source == 3 ?
                          "no sensor: test feed" : "starting...") :
                          "camera unavailable", ci.convert_ms);
    bool pause = ci.paused, wb = ci.wb, ae = ci.ae;
    if(ImGui::Checkbox("pause", &pause)) camfeed_set(CAMFEED_PAUSE, pause);
    ImGui::SameLine();
    if(ImGui::Checkbox("WB", &wb)) camfeed_set(CAMFEED_WB, wb);
    ImGui::SameLine();
    if(ImGui::Checkbox("AE", &ae)) camfeed_set(CAMFEED_AE, ae);
    ImGui::SameLine();
    if(ImGui::SmallButton("holo"))
      L.scene = 4;
  }
  ImGui::End();
  ImGui::PopStyleVar();
}

void
ui()
{
  float W = (float)g_w, H = (float)g_h;
  float panel = W * 0.32f < 300 ? 300 : W * 0.32f;
  if(panel > W * 0.5f) panel = W * 0.5f;

  // Viewport window: the GL image fills it.
  ImGui::SetNextWindowPos(ImVec2(6, 6), ImGuiCond_FirstUseEver);
  ImGui::SetNextWindowSize(ImVec2(W - panel - 18, H - 12), ImGuiCond_FirstUseEver);
  ImGui::PushStyleVar(ImGuiStyleVar_WindowPadding, ImVec2(2, 2));
  if(ImGui::Begin("HOLO VIEW  //  xgl", 0, ImGuiWindowFlags_NoBringToFrontOnFocus)){
    ImVec2 avail = ImGui::GetContentRegionAvail();
    int rw = (int)(avail.x * L.res), rh = (int)(avail.y * L.res);
    if(rw < 32) rw = 32;
    if(rh < 32) rh = 32;
    render_gl(rw, rh);
    ImVec2 p = ImGui::GetCursorScreenPos();
    ImGui::Image(ImTextureRef((ImTextureID)(intptr_t)&g_view), avail);
    if(ImGui::IsItemActive()){
      ImVec2 d = ImGui::GetIO().MouseDelta;
      L.yaw += d.x * 0.5f;
      L.pitch += d.y * 0.5f;
      if(L.pitch > 89) L.pitch = 89;
      if(L.pitch < -89) L.pitch = -89;
    }
    if(ImGui::IsItemHovered() && ImGui::GetIO().MouseWheel != 0){
      L.dist -= ImGui::GetIO().MouseWheel * 0.8f;
      if(L.dist < 4) L.dist = 4;
      if(L.dist > 30) L.dist = 30;
    }
    // HUD over the image.
    ImDrawList *dl = ImGui::GetWindowDrawList();
    char hud[96];
    snprintf(hud, sizeof hud, "%dx%d  %u tris  %u px  %.1f ms", rw, rh, L.tris, L.pixels, L.gl_ms);
    dl->AddText(ImVec2(p.x + 8, p.y + 6), IM_COL32(0, 229, 255, 220), hud);
    float cl = 14;
    ImU32 hc = IM_COL32(255, 46, 151, 200);
    ImVec2 q(p.x + avail.x, p.y + avail.y);
    dl->AddLine(ImVec2(p.x + 4, p.y + 4 + cl), ImVec2(p.x + 4, p.y + 4), hc, 2);
    dl->AddLine(ImVec2(p.x + 4, p.y + 4), ImVec2(p.x + 4 + cl, p.y + 4), hc, 2);
    dl->AddLine(ImVec2(q.x - 4, q.y - 4 - cl), ImVec2(q.x - 4, q.y - 4), hc, 2);
    dl->AddLine(ImVec2(q.x - 4, q.y - 4), ImVec2(q.x - 4 - cl, q.y - 4), hc, 2);
  }
  ImGui::End();
  ImGui::PopStyleVar();

  if(L.camwin)
    camera_window(W, H);

  // Control panel.
  ImGui::SetNextWindowPos(ImVec2(W - panel - 6, 6), ImGuiCond_FirstUseEver);
  ImGui::SetNextWindowSize(ImVec2(panel, H - 12), ImGuiCond_FirstUseEver);
  if(ImGui::Begin("HOLO LAB")){
    ImGui::TextColored(ImVec4(0, 0.9f, 1, 1), "%5.1f FPS", L.fps);
    ImGui::SameLine();
    ImGui::TextDisabled("gl %.1f ms  ui %.1f ms", L.gl_ms, L.ui_ms);
    ImGui::PlotLines("##fps", L.fps_hist, IM_ARRAYSIZE(L.fps_hist), L.hist, "fps", 0, 40, ImVec2(-1, 40));
    ImGui::PlotHistogram("##glms", L.gl_hist, IM_ARRAYSIZE(L.gl_hist), L.hist, "gl ms", 0, 200, ImVec2(-1, 34));

    ImGui::SeparatorText("SCENE");
    const char *scenes[] = { "Torus knot", "Gears", "Neon city", "Ringed planet", "Camera holo" };
    ImGui::Combo("scene", &L.scene, scenes, IM_ARRAYSIZE(scenes));
    ImGui::RadioButton("flat", &L.shading, 0); ImGui::SameLine();
    ImGui::RadioButton("smooth", &L.shading, 1); ImGui::SameLine();
    ImGui::RadioButton("wire", &L.shading, 2);
    ImGui::Checkbox("lighting", &L.lighting); ImGui::SameLine();
    ImGui::Checkbox("texture", &L.texture); ImGui::SameLine();
    ImGui::Checkbox("fog", &L.fog);
    ImGui::Checkbox("cull", &L.cull); ImGui::SameLine();
    ImGui::Checkbox("grid", &L.grid); ImGui::SameLine();
    ImGui::Checkbox("stars", &L.stars);
    ImGui::Checkbox("camera texture", &L.camtex); ImGui::SameLine();
    ImGui::Checkbox("camera window", &L.camwin);

    ImGui::SeparatorText("CAMERA");
    ImGui::Checkbox("auto rotate", &L.autorot);
    ImGui::SliderFloat("spin", &L.spin, -180, 180, "%.0f deg/s");
    ImGui::SliderFloat("fov", &L.fov, 20, 100, "%.0f deg");
    ImGui::SliderFloat("distance", &L.dist, 4, 30, "%.1f");
    ImGui::SliderFloat("render scale", &L.res, 0.25f, 1.0f, "%.2f");

    ImGui::SeparatorText("LIGHTS & MATERIAL");
    ImGui::ColorEdit3("key light", &L.key.x);
    ImGui::ColorEdit3("fill light", &L.fill.x);
    ImGui::ColorEdit3("body", &L.body.x);
    if(ImGui::Button("Reset view")){
      L.yaw = 30; L.pitch = 20; L.dist = 9; L.fov = 50;
    }
    ImGui::SameLine();
    ImGui::TextDisabled("%s", (const char *)glGetString(GL_RENDERER));
  }
  ImGui::End();
}

void
frame()
{
  unsigned long t0 = ImGui_ImplXv6_TimeUs();
  if(g_last_us){
    float dt = (t0 - g_last_us) / 1e6f;
    if(dt > 0)
      L.fps = L.fps == 0 ? 1 / dt : L.fps * 0.9f + 0.1f / dt;
  }
  g_last_us = t0;
  ImGui_ImplXv6_NewFrame();
  ImGui::NewFrame();
  float dt = ImGui::GetIO().DeltaTime;
  L.t += dt;
  if(L.autorot)
    L.angle += L.spin * dt;
  camera_update();
  ui();
  ImGui::Render();
  ImGui_ImplXv6_RenderDrawData(ImGui::GetDrawData());
  L.ui_ms = (ImGui_ImplXv6_TimeUs() - t0) / 1000.0f - L.gl_ms;
  L.fps_hist[L.hist] = L.fps;
  L.gl_hist[L.hist] = L.gl_ms;
  L.hist = (L.hist + 1) % IM_ARRAYSIZE(L.fps_hist);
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
  if(WinInit() < 0){
    printf("gldemo: no window system (start explorer first)\n");
    exit(1);
  }
  int sw = GetSystemMetrics(SM_CXSCREEN), sh = GetSystemMetrics(SM_CYSCREEN);
  int tb = GetSystemMetrics(SM_CYTASKBAR);
  int ww = sw - 40 < 1100 ? sw - 40 : 1100;
  int wh = sh - tb - 30 < 680 ? sh - tb - 30 : 680;
  // gldemo [-d] [-s scene] [width height]
  int a = 1, camflags = 0;
  if(argc > a && strcmp(argv[a], "-d") == 0){
    camflags |= CAMFEED_DEMO;
    a++;
  }
  if(argc > a + 1 && strcmp(argv[a], "-s") == 0){
    L.scene = atoi(argv[a + 1]);
    if(L.scene < 0 || L.scene > 4) L.scene = 0;
    a += 2;
  }
  if(argc > a + 1){
    ww = atoi(argv[a]);
    wh = atoi(argv[a + 1]);
  }
  WNDCLASS wc = { "HoloLab", WndProc, (COLORREF)-1, 0 };
  RegisterClass(&wc);
  g_hwnd = CreateWindow("HoloLab", "HOLO LAB - xgl + Dear ImGui on xv6",
                        WS_OVERLAPPEDWINDOW | WS_VISIBLE,
                        (sw - ww) / 2, (sh - tb - wh) / 2, ww, wh, 0, 0, 0);
  if(!g_hwnd){
    printf("gldemo: CreateWindow failed\n");
    exit(1);
  }
  RECT rc;
  GetClientRect(g_hwnd, &rc);
  g_w = rc.right - rc.left;
  g_h = rc.bottom - rc.top;

  g_gl = xglCreateContext(64, 64);
  if(!g_gl){
    printf("gldemo: out of memory\n");
    exit(1);
  }
  xglMakeCurrent(g_gl);
  glEnable(GL_DEPTH_TEST);
  make_textures();
  camera_init(camflags);

  IMGUI_CHECKVERSION();
  ImGui::CreateContext();
  ImGui::GetIO().ConfigFlags |= ImGuiConfigFlags_NavEnableKeyboard;
  ImGui::GetStyle().FontSizeBase = 14.0f;
  theme();
  if(!ImGui_ImplXv6_Init(g_hwnd, g_w, g_h)){
    printf("gldemo: no memory for a %dx%d backbuffer\n", g_w, g_h);
    exit(1);
  }
  printf("gldemo: %dx%d, %s, Dear ImGui %s\n", g_w, g_h,
         (const char *)glGetString(GL_RENDERER), IMGUI_VERSION);
  frame();
  InvalidateRect(g_hwnd, 0, 0);
  SetTimer(g_hwnd, 1, 33);
  MSG m;
  while(GetMessage(&m, 0, 0, 0))
    DispatchMessage(&m);
  ImGui_ImplXv6_Shutdown();
  ImGui::DestroyContext();
  xglDestroyContext(g_gl);
  exit(0);
}
