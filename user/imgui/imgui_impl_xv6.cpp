// imgui_impl_xv6.cpp -- Dear ImGui on xv6: win32k input + software renderer.
//
// See imgui_impl_xv6.h.  The renderer has two paths:
//
//   fast:    ImGui emits filled rectangles and glyphs as axis-aligned quads
//            (PrimRect / PrimRectUV: indices v,v+1,v+2, v,v+2,v+3, one
//            colour).  Those are filled or blitted span by span with no
//            per-pixel edge tests.
//   general: everything else (anti-aliased fringes, rounded corners, lines,
//            circles, gradients) goes through a span rasterizer: for each
//            row the three edge functions give the covered x interval
//            directly, then colour and UV are stepped linearly across it.
//            Left edges are inclusive and right edges exclusive (horizontal
//            edges: top inclusive), so triangles sharing an edge never blend
//            a pixel twice.
//
// Textures (ImGuiBackendFlags_RendererHasTextures): ImGui keeps every
// texture's pixels in CPU memory anyway, so the backend's "upload" is just
// recording the ImTextureData pointer as the texture id and sampling its
// Pixels directly (RGBA32 or Alpha8, nearest neighbour).

#include "imgui_impl_xv6.h"
#include <stdint.h>
#include <string.h>
#include <stdlib.h>

extern "C" {
unsigned long clock_us(void);
}

namespace {

struct Backend {
  HWND hwnd;
  int width, height;
  COLORREF *fb;
  unsigned long last_us;
  bool release_right;           // WM_RBUTTONDOWN has no matching up
  int last_vk;
  ImGuiXv6Stats stats;
};

Backend *bd() { return (Backend *)ImGui::GetIO().BackendPlatformUserData; }

// ---------------------------------------------------------------------------
// Pixels.

inline uint32_t
blend(uint32_t d, uint32_t s)
{
  uint32_t a = s >> 24;
  if(a == 0)
    return d;
  if(a == 255)
    return s & 0x00ffffffu;
  a += a >> 7;                  // 0..256
  uint32_t ia = 256 - a;
  uint32_t rb = (((s & 0x00ff00ffu) * a + (d & 0x00ff00ffu) * ia) >> 8) & 0x00ff00ffu;
  uint32_t g = (((s & 0x0000ff00u) * a + (d & 0x0000ff00u) * ia) >> 8) & 0x0000ff00u;
  return rb | g;
}

// Texel (0xAABBGGRR) times vertex colour, channel by channel.
inline uint32_t
modulate(uint32_t t, uint32_t c)
{
  if(t == 0xffffffffu)
    return c;
  uint32_t r = ((t & 0xff) * (c & 0xff) + 255) >> 8;
  uint32_t g = (((t >> 8) & 0xff) * ((c >> 8) & 0xff) + 255) >> 8;
  uint32_t b = (((t >> 16) & 0xff) * ((c >> 16) & 0xff) + 255) >> 8;
  uint32_t a = ((t >> 24) * (c >> 24) + 255) >> 8;
  return r | (g << 8) | (b << 16) | (a << 24);
}

struct Tex {
  const ImTextureData *td;
  int w, h;
  bool alpha8;
  const unsigned char *px;

  void set(ImTextureID id)
  {
    td = (const ImTextureData *)(intptr_t)id;
    if(td && td->Pixels){
      w = td->Width;
      h = td->Height;
      alpha8 = td->Format == ImTextureFormat_Alpha8;
      px = td->Pixels;
    } else {
      td = 0;
      w = h = 0;
      alpha8 = false;
      px = 0;
    }
  }
  uint32_t fetch(int x, int y) const
  {
    if(!px)
      return 0xffffffffu;
    if(x < 0) x = 0; else if(x >= w) x = w - 1;
    if(y < 0) y = 0; else if(y >= h) y = h - 1;
    if(alpha8)
      return 0x00ffffffu | ((uint32_t)px[y * w + x] << 24);
    return ((const uint32_t *)px)[y * w + x];
  }
  uint32_t sample(float u, float v) const
  {
    return fetch((int)(u * w), (int)(v * h));
  }
};

struct Clip { int x0, y0, x1, y1; };

inline int iceil(float f) { int i = (int)f; return (float)i < f ? i + 1 : i; }
inline int ifloor(float f) { int i = (int)f; return (float)i > f ? i - 1 : i; }

// ---------------------------------------------------------------------------
// Fast path: axis-aligned quads.

void
fill_rect(Backend *b, const Clip &c, float x0, float y0, float x1, float y1,
          uint32_t col)
{
  int ix0 = iceil(x0 - 0.5f), ix1 = iceil(x1 - 0.5f);
  int iy0 = iceil(y0 - 0.5f), iy1 = iceil(y1 - 0.5f);
  if(ix0 < c.x0) ix0 = c.x0;
  if(iy0 < c.y0) iy0 = c.y0;
  if(ix1 > c.x1) ix1 = c.x1;
  if(iy1 > c.y1) iy1 = c.y1;
  if(ix0 >= ix1 || iy0 >= iy1 || (col >> 24) == 0)
    return;
  bool opaque = (col >> 24) == 255;
  uint32_t solid = col & 0x00ffffffu;
  for(int y = iy0; y < iy1; y++){
    uint32_t *row = b->fb + (long)y * b->width;
    if(opaque)
      for(int x = ix0; x < ix1; x++)
        row[x] = solid;
    else
      for(int x = ix0; x < ix1; x++)
        row[x] = blend(row[x], col);
  }
}

void
blit_rect(Backend *b, const Clip &c, const Tex &t, float x0, float y0,
          float x1, float y1, float u0, float v0, float u1, float v1,
          uint32_t col)
{
  int ix0 = iceil(x0 - 0.5f), ix1 = iceil(x1 - 0.5f);
  int iy0 = iceil(y0 - 0.5f), iy1 = iceil(y1 - 0.5f);
  if(ix0 < c.x0) ix0 = c.x0;
  if(iy0 < c.y0) iy0 = c.y0;
  if(ix1 > c.x1) ix1 = c.x1;
  if(iy1 > c.y1) iy1 = c.y1;
  if(ix0 >= ix1 || iy0 >= iy1 || x1 <= x0 || y1 <= y0)
    return;
  float dudx = (u1 - u0) / (x1 - x0) * t.w;
  float dvdy = (v1 - v0) / (y1 - y0) * t.h;
  float ub = u0 * t.w + (ix0 + 0.5f - x0) * dudx;
  float vb = v0 * t.h + (iy0 + 0.5f - y0) * dvdy;
  for(int y = iy0; y < iy1; y++){
    uint32_t *row = b->fb + (long)y * b->width;
    int ty = (int)(vb + (y - iy0) * dvdy);
    float u = ub;
    for(int x = ix0; x < ix1; x++, u += dudx){
      uint32_t s = modulate(t.fetch((int)u, ty), col);
      row[x] = blend(row[x], s);
    }
  }
}

// ---------------------------------------------------------------------------
// General path: one triangle.

struct Edge {
  float a, b, k;                // w(x, y) = a*x + b*y + k
  bool tie_top;                 // horizontal edge: include w == 0?
};

void
triangle(Backend *b, const Clip &c, const Tex &t, const ImDrawVert &v0,
         const ImDrawVert &v1, const ImDrawVert &v2)
{
  const ImDrawVert *p[3] = { &v0, &v1, &v2 };
  float area = (p[1]->pos.x - p[0]->pos.x) * (p[2]->pos.y - p[0]->pos.y) -
               (p[1]->pos.y - p[0]->pos.y) * (p[2]->pos.x - p[0]->pos.x);
  if(area == 0.0f)
    return;
  // Edge i is opposite vertex i.
  Edge e[3];
  for(int i = 0; i < 3; i++){
    const ImVec2 &A = p[(i + 1) % 3]->pos, &B = p[(i + 2) % 3]->pos;
    e[i].a = -(B.y - A.y);
    e[i].b = B.x - A.x;
    e[i].k = (B.y - A.y) * A.x - (B.x - A.x) * A.y;
    if(area < 0){
      e[i].a = -e[i].a;
      e[i].b = -e[i].b;
      e[i].k = -e[i].k;
    }
    e[i].tie_top = e[i].b > 0;
  }
  float inv = 1.0f / (area < 0 ? -area : area);

  // Bounding box, clipped.
  float minx = v0.pos.x, maxx = v0.pos.x, miny = v0.pos.y, maxy = v0.pos.y;
  for(int i = 1; i < 3; i++){
    if(p[i]->pos.x < minx) minx = p[i]->pos.x;
    if(p[i]->pos.x > maxx) maxx = p[i]->pos.x;
    if(p[i]->pos.y < miny) miny = p[i]->pos.y;
    if(p[i]->pos.y > maxy) maxy = p[i]->pos.y;
  }
  int bx0 = iceil(minx - 0.5f), bx1 = iceil(maxx - 0.5f) + 1;
  int by0 = iceil(miny - 0.5f), by1 = iceil(maxy - 0.5f) + 1;
  if(bx0 < c.x0) bx0 = c.x0;
  if(by0 < c.y0) by0 = c.y0;
  if(bx1 > c.x1) bx1 = c.x1;
  if(by1 > c.y1) by1 = c.y1;
  if(bx0 >= bx1 || by0 >= by1)
    return;

  // Attribute planes: value(x, y) = base + dx * x + dy * y, from the
  // barycentric weights w_i / area.
  bool flat_col = v0.col == v1.col && v1.col == v2.col;
  bool flat_uv = v0.uv.x == v1.uv.x && v1.uv.x == v2.uv.x &&
                 v0.uv.y == v1.uv.y && v1.uv.y == v2.uv.y;
  float attr[3][6];
  for(int i = 0; i < 3; i++){
    uint32_t col = p[i]->col;
    attr[i][0] = (float)(col & 0xff);
    attr[i][1] = (float)((col >> 8) & 0xff);
    attr[i][2] = (float)((col >> 16) & 0xff);
    attr[i][3] = (float)(col >> 24);
    attr[i][4] = p[i]->uv.x * t.w;
    attr[i][5] = p[i]->uv.y * t.h;
  }
  float pdx[6], pdy[6], pk[6];
  for(int j = 0; j < 6; j++){
    pdx[j] = (e[0].a * attr[0][j] + e[1].a * attr[1][j] + e[2].a * attr[2][j]) * inv;
    pdy[j] = (e[0].b * attr[0][j] + e[1].b * attr[1][j] + e[2].b * attr[2][j]) * inv;
    pk[j] = (e[0].k * attr[0][j] + e[1].k * attr[1][j] + e[2].k * attr[2][j]) * inv;
  }
  uint32_t flat_texel = flat_uv ? t.sample(v0.uv.x, v0.uv.y) : 0;
  uint32_t flat_src = flat_uv && flat_col ? modulate(flat_texel, v0.col) : 0;
  if(flat_uv && flat_col && (flat_src >> 24) == 0)
    return;

  for(int y = by0; y < by1; y++){
    float yc = y + 0.5f;
    // Covered span [xl, xr) on this row.
    int xl = bx0, xr = bx1;
    bool empty = false;
    for(int i = 0; i < 3 && !empty; i++){
      float cst = e[i].b * yc + e[i].k;     // w at x = 0 (pixel centre x+0.5 below)
      if(e[i].a == 0.0f){
        if(cst < 0 || (cst == 0 && !e[i].tie_top))
          empty = true;
        continue;
      }
      // a * (x + 0.5) + cst >= 0
      float bound = -cst / e[i].a - 0.5f;
      if(e[i].a > 0){
        int lo = iceil(bound);              // inclusive
        if(lo > xl) xl = lo;
      } else {
        int hi = iceil(bound);              // x < bound: a tie is excluded
        if(hi < xr) xr = hi;
      }
    }
    if(empty || xl >= xr)
      continue;
    uint32_t *row = b->fb + (long)y * b->width;
    float xc = xl + 0.5f;
    if(flat_uv && flat_col){
      for(int x = xl; x < xr; x++)
        row[x] = blend(row[x], flat_src);
      continue;
    }
    float v[6];
    for(int j = 0; j < 6; j++)
      v[j] = pk[j] + pdx[j] * xc + pdy[j] * yc;
    for(int x = xl; x < xr; x++){
      uint32_t col;
      if(flat_col){
        col = v0.col;
      } else {
        int r = (int)(v[0] + 0.5f), g = (int)(v[1] + 0.5f);
        int bl = (int)(v[2] + 0.5f), a = (int)(v[3] + 0.5f);
        if(r < 0) r = 0; else if(r > 255) r = 255;
        if(g < 0) g = 0; else if(g > 255) g = 255;
        if(bl < 0) bl = 0; else if(bl > 255) bl = 255;
        if(a < 0) a = 0; else if(a > 255) a = 255;
        col = (uint32_t)r | ((uint32_t)g << 8) | ((uint32_t)bl << 16) |
              ((uint32_t)a << 24);
      }
      uint32_t texel = flat_uv ? flat_texel : t.fetch((int)v[4], (int)v[5]);
      row[x] = blend(row[x], modulate(texel, col));
      for(int j = 0; j < 6; j++)
        v[j] += pdx[j];
    }
  }
}

// Indices i..i+5 form an axis-aligned one-colour quad as PrimRect/PrimRectUV
// write it?  Then *q gets its corners.
bool
is_quad(const ImDrawVert *vtx, const ImDrawIdx *idx)
{
  if(idx[1] != idx[0] + 1 || idx[2] != idx[0] + 2 || idx[3] != idx[0] ||
     idx[4] != idx[0] + 2 || idx[5] != idx[0] + 3)
    return false;
  const ImDrawVert *a = vtx + idx[0];
  const ImDrawVert &b = a[1], &c = a[2], &d = a[3];
  return a->col == b.col && a->col == c.col && a->col == d.col &&
         a->pos.y == b.pos.y && b.pos.x == c.pos.x && c.pos.y == d.pos.y &&
         d.pos.x == a->pos.x &&
         a->uv.y == b.uv.y && b.uv.x == c.uv.x && c.uv.y == d.uv.y &&
         d.uv.x == a->uv.x;
}

// AddRectFilledMultiColor: the same quad shape with one solid UV and a
// colour that changes along one axis only.  Returns 1 for a vertical
// gradient (top a==b, bottom c==d), 2 for a horizontal one (a==d, b==c).
int
gradient_quad(const ImDrawVert *vtx, const ImDrawIdx *idx)
{
  if(idx[1] != idx[0] + 1 || idx[2] != idx[0] + 2 || idx[3] != idx[0] ||
     idx[4] != idx[0] + 2 || idx[5] != idx[0] + 3)
    return 0;
  const ImDrawVert *a = vtx + idx[0];
  const ImDrawVert &b = a[1], &c = a[2], &d = a[3];
  if(!(a->pos.y == b.pos.y && b.pos.x == c.pos.x && c.pos.y == d.pos.y &&
       d.pos.x == a->pos.x && a->pos.x < b.pos.x && a->pos.y < d.pos.y))
    return 0;
  if(!(a->uv.x == b.uv.x && a->uv.x == c.uv.x && a->uv.x == d.uv.x &&
       a->uv.y == b.uv.y && a->uv.y == c.uv.y && a->uv.y == d.uv.y))
    return 0;
  if(a->col == b.col && c.col == d.col)
    return 1;
  if(a->col == d.col && b.col == c.col)
    return 2;
  return 0;
}

inline uint32_t
lerp_col(uint32_t p, uint32_t q, int t)          // t in 0..256
{
  uint32_t r = 0;
  for(int sh = 0; sh < 32; sh += 8){
    int a = (p >> sh) & 0xff, b = (q >> sh) & 0xff;
    r |= (uint32_t)((a * (256 - t) + b * t) >> 8) << sh;
  }
  return r;
}

void
gradient_rect(Backend *b, const Clip &c, float x0, float y0, float x1,
              float y1, uint32_t c0, uint32_t c1, bool vertical)
{
  int ix0 = iceil(x0 - 0.5f), ix1 = iceil(x1 - 0.5f);
  int iy0 = iceil(y0 - 0.5f), iy1 = iceil(y1 - 0.5f);
  if(ix0 < c.x0) ix0 = c.x0;
  if(iy0 < c.y0) iy0 = c.y0;
  if(ix1 > c.x1) ix1 = c.x1;
  if(iy1 > c.y1) iy1 = c.y1;
  if(ix0 >= ix1 || iy0 >= iy1)
    return;
  if(vertical){
    for(int y = iy0; y < iy1; y++){
      int t = (int)((y + 0.5f - y0) / (y1 - y0) * 256.0f);
      t = t < 0 ? 0 : t > 256 ? 256 : t;
      uint32_t col = lerp_col(c0, c1, t);
      uint32_t *row = b->fb + (long)y * b->width;
      if((col >> 24) == 255){
        uint32_t s = col & 0x00ffffffu;
        for(int x = ix0; x < ix1; x++) row[x] = s;
      } else if(col >> 24){
        for(int x = ix0; x < ix1; x++) row[x] = blend(row[x], col);
      }
    }
  } else {
    uint32_t line[2048];
    int n = ix1 - ix0 < 2048 ? ix1 - ix0 : 2048;
    for(int i = 0; i < n; i++){
      int t = (int)((ix0 + i + 0.5f - x0) / (x1 - x0) * 256.0f);
      t = t < 0 ? 0 : t > 256 ? 256 : t;
      line[i] = lerp_col(c0, c1, t);
    }
    for(int y = iy0; y < iy1; y++){
      uint32_t *row = b->fb + (long)y * b->width + ix0;
      for(int i = 0; i < n; i++) row[i] = blend(row[i], line[i]);
    }
  }
}

void
update_texture(ImTextureData *tex)
{
  if(tex->Status == ImTextureStatus_WantCreate ||
     tex->Status == ImTextureStatus_WantUpdates){
    // The pixels stay in ImGui's CPU copy; the renderer samples them there.
    tex->SetTexID((ImTextureID)(intptr_t)tex);
    tex->SetStatus(ImTextureStatus_OK);
  } else if(tex->Status == ImTextureStatus_WantDestroy &&
            tex->UnusedFrames > 0){
    tex->SetTexID(ImTextureID_Invalid);
    tex->SetStatus(ImTextureStatus_Destroyed);
  }
}

} // namespace

// ---------------------------------------------------------------------------
// Renderer API.

void
ImGui_ImplXv6_RenderDrawData(ImDrawData *dd)
{
  Backend *b = bd();
  if(!b || !b->fb)
    return;
  unsigned long t0 = clock_us();
  if(dd->Textures)
    for(ImTextureData *tex : *dd->Textures)
      if(tex->Status != ImTextureStatus_OK)
        update_texture(tex);

  b->stats.vertices = dd->TotalVtxCount;
  b->stats.triangles = 0;
  b->stats.rects = 0;
  ImVec2 off = dd->DisplayPos;
  for(const ImDrawList *dl : dd->CmdLists){
    const ImDrawVert *vbase = dl->VtxBuffer.Data;
    const ImDrawIdx *ibase = dl->IdxBuffer.Data;
    for(const ImDrawCmd &cmd : dl->CmdBuffer){
      if(cmd.UserCallback){
        if(cmd.UserCallback != ImDrawCallback_ResetRenderState)
          cmd.UserCallback(dl, &cmd);
        continue;
      }
      Clip c;
      c.x0 = iceil(cmd.ClipRect.x - off.x - 0.5f);
      c.y0 = iceil(cmd.ClipRect.y - off.y - 0.5f);
      c.x1 = iceil(cmd.ClipRect.z - off.x - 0.5f);
      c.y1 = iceil(cmd.ClipRect.w - off.y - 0.5f);
      if(c.x0 < 0) c.x0 = 0;
      if(c.y0 < 0) c.y0 = 0;
      if(c.x1 > b->width) c.x1 = b->width;
      if(c.y1 > b->height) c.y1 = b->height;
      if(c.x0 >= c.x1 || c.y0 >= c.y1)
        continue;
      Tex t;
      t.set(cmd.GetTexID());
      const ImDrawVert *vtx = vbase + cmd.VtxOffset;
      const ImDrawIdx *idx = ibase + cmd.IdxOffset;
      unsigned n = cmd.ElemCount;
      for(unsigned i = 0; i + 2 < n; ){
        int g;
        if(i + 5 < n && (g = gradient_quad(vtx, idx + i)) != 0){
          const ImDrawVert *a = vtx + idx[i];
          uint32_t tex = t.sample(a->uv.x, a->uv.y);
          gradient_rect(b, c, a->pos.x - off.x, a->pos.y - off.y,
                        a[2].pos.x - off.x, a[2].pos.y - off.y,
                        modulate(tex, a->col),
                        modulate(tex, g == 1 ? a[3].col : a[1].col), g == 1);
          b->stats.rects++;
          i += 6;
          continue;
        }
        if(i + 5 < n && is_quad(vtx, idx + i)){
          const ImDrawVert *a = vtx + idx[i], *cc = a + 2;
          float x0 = a->pos.x, y0 = a->pos.y, x1 = cc->pos.x, y1 = cc->pos.y;
          float u0 = a->uv.x, v0 = a->uv.y, u1 = cc->uv.x, v1 = cc->uv.y;
          if(x1 < x0){ float s = x0; x0 = x1; x1 = s; s = u0; u0 = u1; u1 = s; }
          if(y1 < y0){ float s = y0; y0 = y1; y1 = s; s = v0; v0 = v1; v1 = s; }
          if(u0 == u1 && v0 == v1)
            fill_rect(b, c, x0 - off.x, y0 - off.y, x1 - off.x, y1 - off.y,
                      modulate(t.sample(u0, v0), a->col));
          else
            blit_rect(b, c, t, x0 - off.x, y0 - off.y, x1 - off.x, y1 - off.y,
                      u0, v0, u1, v1, a->col);
          b->stats.rects++;
          i += 6;
          continue;
        }
        ImDrawVert p0 = vtx[idx[i]], p1 = vtx[idx[i + 1]], p2 = vtx[idx[i + 2]];
        if(off.x != 0 || off.y != 0){
          p0.pos.x -= off.x; p0.pos.y -= off.y;
          p1.pos.x -= off.x; p1.pos.y -= off.y;
          p2.pos.x -= off.x; p2.pos.y -= off.y;
        }
        triangle(b, c, t, p0, p1, p2);
        b->stats.triangles++;
        i += 3;
      }
    }
  }
  b->stats.raster_ms = (float)(clock_us() - t0) / 1000.0f;
}

const COLORREF *ImGui_ImplXv6_Pixels() { Backend *b = bd(); return b ? b->fb : 0; }

const ImGuiXv6Stats &
ImGui_ImplXv6_GetStats()
{
  static ImGuiXv6Stats none;
  Backend *b = bd();
  return b ? b->stats : none;
}

unsigned long ImGui_ImplXv6_TimeUs() { return clock_us(); }

// ---------------------------------------------------------------------------
// Platform API.

bool
ImGui_ImplXv6_Init(HWND hwnd, int width, int height)
{
  ImGuiIO &io = ImGui::GetIO();
  Backend *b = IM_NEW(Backend)();
  memset(b, 0, sizeof(*b));
  b->hwnd = hwnd;
  b->width = width;
  b->height = height;
  b->fb = (COLORREF *)malloc((size_t)width * height * sizeof(COLORREF));
  if(!b->fb){
    IM_DELETE(b);
    return false;
  }
  memset(b->fb, 0, (size_t)width * height * sizeof(COLORREF));
  b->last_us = clock_us();
  io.BackendPlatformUserData = b;
  io.BackendRendererUserData = b;
  io.BackendPlatformName = "imgui_impl_xv6_win32k";
  io.BackendRendererName = "imgui_impl_xv6_soft";
  io.BackendFlags |= ImGuiBackendFlags_RendererHasVtxOffset |
                     ImGuiBackendFlags_RendererHasTextures;
  io.DisplaySize = ImVec2((float)width, (float)height);
  io.IniFilename = 0;
  io.LogFilename = 0;
  ImGuiPlatformIO &pio = ImGui::GetPlatformIO();
  pio.Renderer_TextureMaxWidth = pio.Renderer_TextureMaxHeight = 4096;
  return true;
}

void
ImGui_ImplXv6_Shutdown()
{
  ImGuiIO &io = ImGui::GetIO();
  Backend *b = bd();
  if(!b)
    return;
  for(ImTextureData *tex : ImGui::GetPlatformIO().Textures)
    if(tex->RefCount == 1){
      tex->SetTexID(ImTextureID_Invalid);
      tex->SetStatus(ImTextureStatus_Destroyed);
    }
  free(b->fb);
  io.BackendPlatformUserData = io.BackendRendererUserData = 0;
  io.BackendFlags &= ~(ImGuiBackendFlags_RendererHasVtxOffset |
                       ImGuiBackendFlags_RendererHasTextures);
  IM_DELETE(b);
}

void
ImGui_ImplXv6_NewFrame()
{
  ImGuiIO &io = ImGui::GetIO();
  Backend *b = bd();
  unsigned long now = clock_us();
  float dt = (float)(now - b->last_us) / 1e6f;
  io.DeltaTime = dt > 0.0f ? (dt < 1.0f ? dt : 1.0f) : 1e-4f;
  b->last_us = now;
  io.DisplaySize = ImVec2((float)b->width, (float)b->height);
  if(b->release_right){
    io.AddMouseButtonEvent(ImGuiMouseButton_Right, false);
    b->release_right = false;
  }
  // Clear for the frame; the application usually paints a background too.
  memset(b->fb, 0, (size_t)b->width * b->height * sizeof(COLORREF));
}

static ImGuiKey
vk_to_key(int vk)
{
  switch(vk){
  case VK_BACK: return ImGuiKey_Backspace;
  case VK_TAB: return ImGuiKey_Tab;
  case VK_RETURN: return ImGuiKey_Enter;
  case VK_ESCAPE: return ImGuiKey_Escape;
  case VK_LEFT: return ImGuiKey_LeftArrow;
  case VK_RIGHT: return ImGuiKey_RightArrow;
  case VK_UP: return ImGuiKey_UpArrow;
  case VK_DOWN: return ImGuiKey_DownArrow;
  case VK_HOME: return ImGuiKey_Home;
  case VK_END: return ImGuiKey_End;
  case VK_DELETE: return ImGuiKey_Delete;
  case ' ': return ImGuiKey_Space;
  }
  if(vk >= 'A' && vk <= 'Z')
    return (ImGuiKey)(ImGuiKey_A + (vk - 'A'));
  if(vk >= '0' && vk <= '9')
    return (ImGuiKey)(ImGuiKey_0 + (vk - '0'));
  return ImGuiKey_None;
}

bool
ImGui_ImplXv6_WndProcHandler(HWND, uint msg, WPARAM wp, LPARAM lp)
{
  if(ImGui::GetCurrentContext() == 0)
    return false;
  ImGuiIO &io = ImGui::GetIO();
  Backend *b = bd();
  switch(msg){
  case WM_MOUSEMOVE:
    io.AddMousePosEvent((float)LOWORD(lp), (float)HIWORD(lp));
    return true;
  case WM_LBUTTONDOWN:
  case WM_LBUTTONDBLCLK:
    io.AddMousePosEvent((float)LOWORD(lp), (float)HIWORD(lp));
    io.AddMouseButtonEvent(ImGuiMouseButton_Left, true);
    return true;
  case WM_LBUTTONUP:
    io.AddMousePosEvent((float)LOWORD(lp), (float)HIWORD(lp));
    io.AddMouseButtonEvent(ImGuiMouseButton_Left, false);
    return true;
  case WM_RBUTTONDOWN:
    // win32k reports no right-button release: press now, release on the
    // next frame (ImGui's input queue trickles the two apart).
    io.AddMousePosEvent((float)LOWORD(lp), (float)HIWORD(lp));
    io.AddMouseButtonEvent(ImGuiMouseButton_Right, true);
    if(b) b->release_right = true;
    return true;
  case WM_MOUSEWHEEL:
    io.AddMouseWheelEvent(0.0f, (float)(long)wp);
    return true;
  case WM_KEYDOWN: {
    // Key presses only (no WM_KEYUP): down and up back to back.
    if(b) b->last_vk = (int)wp;
    ImGuiKey k = vk_to_key((int)wp);
    if(k != ImGuiKey_None){
      io.AddKeyEvent(k, true);
      io.AddKeyEvent(k, false);
    }
    return true;
  }
  case WM_CHAR: {
    unsigned c = (unsigned)wp & 0xff;
    if(c >= 1 && c <= 26 && b && b->last_vk >= 'A' && b->last_vk <= 'Z'){
      // Ctrl+letter arrives as a control code: replay it as a shortcut.
      ImGuiKey k = (ImGuiKey)(ImGuiKey_A + (b->last_vk - 'A'));
      io.AddKeyEvent(ImGuiMod_Ctrl, true);
      io.AddKeyEvent(k, true);
      io.AddKeyEvent(k, false);
      io.AddKeyEvent(ImGuiMod_Ctrl, false);
      return true;
    }
    if(c >= 32 && c != 127)
      io.AddInputCharacter(c);
    return true;
  }
  }
  return false;
}
