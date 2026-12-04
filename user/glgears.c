// glgears: three meshing gears, lit and depth-buffered, drawn with xgl --
// the software OpenGL 1.x pipeline in user/gl -- into a win32k window.
//
//   drag with the mouse   rotate the scene
//   arrow keys            rotate the scene
//   w                     wireframe on/off
//   l                     lighting on/off
//   f                     fog on/off
//   space                 pause
//
// The gear geometry (xglGear in user/gl/glshapes.c) follows the classic
// OpenGL "gears" demo; there are no display lists, so every frame resubmits
// the vertices in immediate mode.
#include <uapi/types.h>
#include "user/user.h"
#include "user/win32.h"
#include "user/gl/gl.h"
#include "user/gl/glshapes.h"
#include <uapi/win32k.h>
#include <math.h>

int snprintf(char *, unsigned long, const char *, ...);

static xglContext *ctx;
static HWND mainwnd;
static float view_rotx = 20, view_roty = 30, view_rotz = 0, angle = 0;
static int wire, paused, nolight, fog;
static int dragging, last_x, last_y;
static uint64 last_us, fps_t0;
static int frames;

static void
material(float r, float g, float b)
{
  float c[4] = { r, g, b, 1 };
  float spec[4] = { 0.6f, 0.6f, 0.6f, 1 };
  glMaterialfv(GL_FRONT, GL_AMBIENT_AND_DIFFUSE, c);
  glMaterialfv(GL_FRONT, GL_SPECULAR, spec);
  glMaterialf(GL_FRONT, GL_SHININESS, 32);
  glColor3f(r, g, b);
}

static void
draw(void)
{
  int w = xglWidth(ctx), h = xglHeight(ctx);
  glViewport(0, 0, w, h);
  glMatrixMode(GL_PROJECTION);
  glLoadIdentity();
  float aspect = (float)h / w;
  glFrustum(-1, 1, -aspect, aspect, 5, 60);
  glMatrixMode(GL_MODELVIEW);
  glLoadIdentity();
  glTranslatef(0, 0, -40);

  glClearColor(0.03f, 0.02f, 0.10f, 1);
  glClear(GL_COLOR_BUFFER_BIT | GL_DEPTH_BUFFER_BIT);

  // Light fixed relative to the eye, set after the view translate.
  float pos[4] = { 5, 5, 10, 0 };
  glLightfv(GL_LIGHT0, GL_POSITION, pos);
  if(nolight) glDisable(GL_LIGHTING); else glEnable(GL_LIGHTING);
  if(fog){
    float fc[4] = { 0.03f, 0.02f, 0.10f, 1 };
    glEnable(GL_FOG);
    glFogi(GL_FOG_MODE, GL_LINEAR);
    glFogf(GL_FOG_START, 34);
    glFogf(GL_FOG_END, 50);
    glFogfv(GL_FOG_COLOR, fc);
  } else
    glDisable(GL_FOG);
  glPolygonMode(GL_FRONT_AND_BACK, wire ? GL_LINE : GL_FILL);

  glPushMatrix();
  glRotatef(view_rotx, 1, 0, 0);
  glRotatef(view_roty, 0, 1, 0);
  glRotatef(view_rotz, 0, 0, 1);

  glPushMatrix();
  glTranslatef(-3, -2, 0);
  glRotatef(angle, 0, 0, 1);
  material(0.8f, 0.1f, 0.0f);
  xglGear(1.0f, 4.0f, 1.0f, 20, 0.7f);
  glPopMatrix();

  glPushMatrix();
  glTranslatef(3.1f, -2, 0);
  glRotatef(-2 * angle - 9, 0, 0, 1);
  material(0.0f, 0.8f, 0.2f);
  xglGear(0.5f, 2.0f, 2.0f, 10, 0.7f);
  glPopMatrix();

  glPushMatrix();
  glTranslatef(-3.1f, 4.2f, 0);
  glRotatef(-2 * angle - 25, 0, 0, 1);
  material(0.2f, 0.2f, 1.0f);
  xglGear(1.3f, 2.0f, 0.5f, 10, 0.7f);
  glPopMatrix();

  glPopMatrix();
}

static void
tick(void)
{
  uint64 now = clock_us();
  float dt = last_us ? (now - last_us) / 1e6f : 0;
  last_us = now;
  if(!paused)
    angle += 70.0f * dt;          // degrees per second, frame-rate independent
  draw();
  frames++;
  if(now - fps_t0 >= 2000000){
    char title[64];
    int tenths = (int)(frames * 10000000ULL / (now - fps_t0));
    snprintf(title, sizeof title, "glgears - %d.%d FPS", tenths / 10, tenths % 10);
    SetWindowText(mainwnd, title);
    printf("glgears: %d frames in %d ms = %d.%d FPS\n", frames,
           (int)((now - fps_t0) / 1000), tenths / 10, tenths % 10);
    fps_t0 = now;
    frames = 0;
  }
}

static LRESULT
GearsProc(HWND hwnd, uint msg, WPARAM wp, LPARAM lp)
{
  switch(msg){
  case WM_CREATE:
    SetTimer(hwnd, 1, 20);
    return 0;
  case WM_TIMER:
    tick();
    InvalidateRect(hwnd, 0, 0);
    return 0;
  case WM_PAINT: {
    PAINTSTRUCT ps;
    HDC dc = BeginPaint(hwnd, &ps);
    if(ctx)
      SetDIBitsToDevice(dc, 0, 0, xglWidth(ctx), xglHeight(ctx),
                        (const COLORREF *)xglColorBuffer(ctx));
    EndPaint(hwnd, &ps);
    return 0;
  }
  case WM_LBUTTONDOWN:
    dragging = 1;
    last_x = LOWORD(lp);
    last_y = HIWORD(lp);
    return 0;
  case WM_MOUSEMOVE:
    if(dragging){
      view_roty += LOWORD(lp) - last_x;
      view_rotx += HIWORD(lp) - last_y;
      last_x = LOWORD(lp);
      last_y = HIWORD(lp);
    }
    return 0;
  case WM_LBUTTONUP:
    dragging = 0;
    return 0;
  case WM_KEYDOWN:
    switch(wp){
    case VK_LEFT: view_roty += 5; break;
    case VK_RIGHT: view_roty -= 5; break;
    case VK_UP: view_rotx += 5; break;
    case VK_DOWN: view_rotx -= 5; break;
    }
    return 0;
  case WM_CHAR:
    switch(wp){
    case 'w': wire = !wire; break;
    case 'l': nolight = !nolight; break;
    case 'f': fog = !fog; break;
    case ' ': paused = !paused; break;
    }
    return 0;
  case WM_DESTROY:
    KillTimer(hwnd, 1);
    PostQuitMessage(0);
    return 0;
  }
  return DefWindowProc(hwnd, msg, wp, lp);
}

int
main(int argc, char **argv)
{
  int w = 400, h = 320;
  if(argc > 2){
    w = atoi(argv[1]);
    h = atoi(argv[2]);
  }
  if(WinInit() < 0){
    printf("glgears: no window manager (start explorer first)\n");
    exit(1);
  }
  ctx = xglCreateContext(w, h);
  if(!ctx){
    printf("glgears: out of memory\n");
    exit(1);
  }
  xglMakeCurrent(ctx);
  glEnable(GL_CULL_FACE);
  glEnable(GL_LIGHT0);
  glEnable(GL_DEPTH_TEST);
  glEnable(GL_LIGHTING);
  printf("glgears: %s / %s\n", glGetString(GL_RENDERER), glGetString(GL_VERSION));

  WNDCLASS wc = { "GLGears", GearsProc, RGB(0, 0, 0), 0 };
  RegisterClass(&wc);
  // Outer size = client + frame; size the client to the GL buffer.
  mainwnd = CreateWindow("GLGears", "glgears", WS_OVERLAPPEDWINDOW | WS_VISIBLE,
                         CW_USEDEFAULT, CW_USEDEFAULT, w + 2 * W32_FRAME,
                         h + 2 * W32_FRAME + W32_CAPTION_H, 0, 0, 0);
  if(!mainwnd)
    exit(1);
  RECT rc;
  GetClientRect(mainwnd, &rc);
  if(rc.right - rc.left != w || rc.bottom - rc.top != h){
    // Fit the GL buffer to the real client area.
    xglResize(ctx, rc.right - rc.left, rc.bottom - rc.top);
  }
  fps_t0 = clock_us();
  MSG msg;
  while(GetMessage(&msg, 0, 0, 0))
    DispatchMessage(&msg);
  xglDestroyContext(ctx);
  WinExit();
  exit(0);
}
