// xgl: software OpenGL 1.x fixed-function pipeline.  See gl.h.
//
// Pipeline, per glVertex():
//   object -> eye (modelview) -> lighting/fog in eye space -> clip
//   (projection) ; primitives are assembled as vertices arrive.
// Per primitive:
//   clip against the six frustum planes in homogeneous space
//   (Sutherland-Hodgman) -> perspective divide -> viewport -> cull ->
//   rasterize with plane-equation attribute stepping: depth and colour
//   linear in screen space, texture coordinates perspective-correct.
// Per fragment:
//   depth test -> texture (modulate) -> fog -> blend -> write.
#include "gl.h"
#include <math.h>
#include <stdlib.h>
#include <string.h>

// user/include/math.h (musl libm) is double-precision apart from a few
// float functions; map the remaining float ones used here.
#define floorf(x) __builtin_floorf(x)
#define ceilf(x)  __builtin_ceilf(x)
#define fminf(a, b) ((a) < (b) ? (a) : (b))
#define fmaxf(a, b) ((a) > (b) ? (a) : (b))
#define powf(x, y) ((float)pow((x), (y)))
#define expf(x)   ((float)exp(x))
#ifndef M_PI
#define M_PI 3.14159265358979323846
#endif

#define MAX_STACK   32
#define MAX_LIGHTS  4
#define MAX_TEX     64
#define CLIP_MAX    16     // vertices of a triangle clipped by six planes

typedef struct {
  float eye[4];            // eye-space position (for lighting/fog)
  float clip[4];           // clip-space position
  float col[4];            // lit colour, 0..1
  float tex[2];
  float fog;               // 1 = no fog, 0 = fog colour
} Vtx;

typedef struct {           // a vertex in window space, ready to raster
  float x, y, z, iw;       // iw = 1/w
  float r, g, b, a;
  float sw, tw;            // s/w, t/w
  float fog;
} WVtx;

typedef struct {
  int used;
  int w, h;
  unsigned *px;            // RGBA8, R in the low byte
  GLenum min_filter, mag_filter, wrap_s, wrap_t;
} Tex;

typedef struct {
  int enabled;
  float ambient[4], diffuse[4], specular[4];
  float position[4];       // eye space (transformed at glLightfv time)
} Light;

struct xglContext {
  int w, h;
  unsigned *color;
  float *depth;

  // viewport
  int vx, vy, vw, vh;
  float clear_color[4];
  float clear_depth;
  GLenum error;

  // capabilities
  int depth_test, cull_face, lighting, color_material, fog, blend, texture_2d;
  int normalize;
  GLenum depth_func;
  int depth_mask;
  GLenum front_face, cull_mode, shade_model, poly_mode;
  GLenum blend_src, blend_dst;
  float point_size, line_width;

  // matrices
  GLenum matrix_mode;
  float mv[MAX_STACK][16], proj[MAX_STACK][16], texm[MAX_STACK][16];
  int mv_top, proj_top, tex_top;
  float normal_m[9];       // inverse transpose of the modelview 3x3
  int normal_dirty;

  // current vertex attributes
  float cur_color[4], cur_normal[3], cur_tex[2];

  // lighting
  Light lights[MAX_LIGHTS];
  float lm_ambient[4];
  float mat_ambient[4], mat_diffuse[4], mat_specular[4], mat_emission[4];
  float mat_shininess;
  GLenum cm_mode;

  // fog
  GLenum fog_mode;
  float fog_start, fog_end, fog_density, fog_color[4];

  // textures
  Tex tex[MAX_TEX];
  GLuint bound;

  // primitive assembly
  int in_begin;
  GLenum prim;
  Vtx v[4];                // recent vertices
  Vtx first;               // fan/polygon/loop anchor
  int count;               // vertices seen since glBegin

  unsigned stat_tris, stat_pixels;
};

static xglContext *C;

static void seterr(GLenum e) { if(C && C->error == GL_NO_ERROR) C->error = e; }

// ------------------------------------------------------------------ matrix

static void
mat_identity(float *m)
{
  memset(m, 0, 16 * sizeof(float));
  m[0] = m[5] = m[10] = m[15] = 1;
}

static void
mat_mul(float *r, const float *a, const float *b)   // r = a * b (column-major)
{
  float t[16];
  for(int c = 0; c < 4; c++)
    for(int row = 0; row < 4; row++){
      float s = 0;
      for(int k = 0; k < 4; k++)
        s += a[k * 4 + row] * b[c * 4 + k];
      t[c * 4 + row] = s;
    }
  memcpy(r, t, sizeof t);
}

static void
mat_apply(const float *m, const float *v, float *out)
{
  float x = v[0], y = v[1], z = v[2], w = v[3];
  out[0] = m[0] * x + m[4] * y + m[8] * z + m[12] * w;
  out[1] = m[1] * x + m[5] * y + m[9] * z + m[13] * w;
  out[2] = m[2] * x + m[6] * y + m[10] * z + m[14] * w;
  out[3] = m[3] * x + m[7] * y + m[11] * z + m[15] * w;
}

static float *
cur_matrix(void)
{
  switch(C->matrix_mode){
  case GL_PROJECTION: return C->proj[C->proj_top];
  case GL_TEXTURE: return C->texm[C->tex_top];
  default: return C->mv[C->mv_top];
  }
}

static void
matrix_changed(void)
{
  if(C->matrix_mode == GL_MODELVIEW)
    C->normal_dirty = 1;
}

static void
update_normal_matrix(void)
{
  const float *m = C->mv[C->mv_top];
  // 3x3 upper-left a (column-major): a[r][c] = m[c*4+r]
  float a00 = m[0], a01 = m[4], a02 = m[8];
  float a10 = m[1], a11 = m[5], a12 = m[9];
  float a20 = m[2], a21 = m[6], a22 = m[10];
  float c00 = a11 * a22 - a12 * a21, c01 = a12 * a20 - a10 * a22, c02 = a10 * a21 - a11 * a20;
  float c10 = a02 * a21 - a01 * a22, c11 = a00 * a22 - a02 * a20, c12 = a01 * a20 - a00 * a21;
  float c20 = a01 * a12 - a02 * a11, c21 = a02 * a10 - a00 * a12, c22 = a00 * a11 - a01 * a10;
  float det = a00 * c00 + a01 * c01 + a02 * c02;
  float id = det != 0 ? 1.0f / det : 1.0f;
  // inverse transpose = cofactor matrix / det; store row-major n[r*3+c]
  float *n = C->normal_m;
  n[0] = c00 * id; n[1] = c01 * id; n[2] = c02 * id;
  n[3] = c10 * id; n[4] = c11 * id; n[5] = c12 * id;
  n[6] = c20 * id; n[7] = c21 * id; n[8] = c22 * id;
  C->normal_dirty = 0;
}

// ---------------------------------------------------------------- context

xglContext *
xglCreateContext(int w, int h)
{
  xglContext *c = calloc(1, sizeof(*c));
  if(!c)
    return 0;
  if(xglResize(c, w, h) < 0){
    free(c);
    return 0;
  }
  c->vx = c->vy = 0;
  c->vw = w;
  c->vh = h;
  c->clear_depth = 1;
  c->depth_func = GL_LESS;
  c->depth_mask = 1;
  c->front_face = GL_CCW;
  c->cull_mode = GL_BACK;
  c->shade_model = GL_SMOOTH;
  c->poly_mode = GL_FILL;
  c->blend_src = GL_ONE;
  c->blend_dst = GL_ZERO;
  c->point_size = c->line_width = 1;
  c->matrix_mode = GL_MODELVIEW;
  mat_identity(c->mv[0]);
  mat_identity(c->proj[0]);
  mat_identity(c->texm[0]);
  c->normal_dirty = 1;
  c->cur_color[0] = c->cur_color[1] = c->cur_color[2] = c->cur_color[3] = 1;
  c->cur_normal[2] = 1;
  for(int i = 0; i < MAX_LIGHTS; i++){
    Light *l = &c->lights[i];
    l->ambient[3] = 1;
    l->diffuse[3] = l->specular[3] = 1;
    if(i == 0){
      l->diffuse[0] = l->diffuse[1] = l->diffuse[2] = 1;
      l->specular[0] = l->specular[1] = l->specular[2] = 1;
    }
    l->position[2] = 1;          // (0,0,1,0): towards the viewer
  }
  c->lm_ambient[0] = c->lm_ambient[1] = c->lm_ambient[2] = 0.2f;
  c->lm_ambient[3] = 1;
  c->mat_ambient[0] = c->mat_ambient[1] = c->mat_ambient[2] = 0.2f;
  c->mat_ambient[3] = 1;
  c->mat_diffuse[0] = c->mat_diffuse[1] = c->mat_diffuse[2] = 0.8f;
  c->mat_diffuse[3] = 1;
  c->mat_specular[3] = c->mat_emission[3] = 1;
  c->cm_mode = GL_AMBIENT_AND_DIFFUSE;
  c->fog_mode = GL_EXP;
  c->fog_end = 1;
  c->fog_density = 1;
  for(int i = 0; i < MAX_TEX; i++){
    c->tex[i].min_filter = GL_NEAREST;
    c->tex[i].mag_filter = GL_LINEAR;
    c->tex[i].wrap_s = c->tex[i].wrap_t = GL_REPEAT;
  }
  return c;
}

int
xglResize(xglContext *c, int w, int h)
{
  if(w <= 0 || h <= 0)
    return -1;
  unsigned *col = malloc((unsigned long)w * h * 4);
  float *dep = malloc((unsigned long)w * h * sizeof(float));
  if(!col || !dep){
    free(col);
    free(dep);
    return -1;
  }
  free(c->color);
  free(c->depth);
  c->color = col;
  c->depth = dep;
  c->w = w;
  c->h = h;
  for(int i = 0; i < w * h; i++){
    col[i] = 0xff000000u;
    dep[i] = 1.0f;
  }
  return 0;
}

void
xglDestroyContext(xglContext *c)
{
  if(!c)
    return;
  for(int i = 0; i < MAX_TEX; i++)
    free(c->tex[i].px);
  free(c->color);
  free(c->depth);
  if(C == c)
    C = 0;
  free(c);
}

void xglMakeCurrent(xglContext *c) { C = c; }
const unsigned *xglColorBuffer(xglContext *c) { return c->color; }
int xglWidth(xglContext *c) { return c->w; }
int xglHeight(xglContext *c) { return c->h; }

void
xglStats(xglContext *c, unsigned *tris, unsigned *pixels)
{
  if(tris) *tris = c->stat_tris;
  if(pixels) *pixels = c->stat_pixels;
  c->stat_tris = c->stat_pixels = 0;
}

// ------------------------------------------------------------------ state

#define CHECK() do { if(!C) return; if(C->in_begin){ seterr(GL_INVALID_OPERATION); return; } } while(0)

void glViewport(GLint x, GLint y, GLsizei w, GLsizei h)
{
  CHECK();
  if(w < 0 || h < 0){ seterr(GL_INVALID_VALUE); return; }
  C->vx = x; C->vy = y; C->vw = w; C->vh = h;
}

static float clamp01(float v) { return v < 0 ? 0 : v > 1 ? 1 : v; }

void glClearColor(GLclampf r, GLclampf g, GLclampf b, GLclampf a)
{
  if(!C) return;
  C->clear_color[0] = clamp01(r); C->clear_color[1] = clamp01(g);
  C->clear_color[2] = clamp01(b); C->clear_color[3] = clamp01(a);
}

void glClearDepth(GLclampd d) { if(C) C->clear_depth = clamp01((float)d); }

static unsigned
pack(float r, float g, float b, float a)
{
  unsigned R = (unsigned)(clamp01(r) * 255 + 0.5f), G = (unsigned)(clamp01(g) * 255 + 0.5f);
  unsigned B = (unsigned)(clamp01(b) * 255 + 0.5f), A = (unsigned)(clamp01(a) * 255 + 0.5f);
  return R | (G << 8) | (B << 16) | (A << 24);
}

void glClear(GLbitfield mask)
{
  CHECK();
  int n = C->w * C->h;
  if(mask & GL_COLOR_BUFFER_BIT){
    unsigned c = pack(C->clear_color[0], C->clear_color[1], C->clear_color[2], 1);
    for(int i = 0; i < n; i++)
      C->color[i] = c;
  }
  if(mask & GL_DEPTH_BUFFER_BIT)
    for(int i = 0; i < n; i++)
      C->depth[i] = C->clear_depth;
}

static int *
cap_ptr(GLenum cap)
{
  if(cap >= GL_LIGHT0 && cap < GL_LIGHT0 + MAX_LIGHTS)
    return &C->lights[cap - GL_LIGHT0].enabled;
  switch(cap){
  case GL_DEPTH_TEST: return &C->depth_test;
  case GL_CULL_FACE: return &C->cull_face;
  case GL_LIGHTING: return &C->lighting;
  case GL_COLOR_MATERIAL: return &C->color_material;
  case GL_FOG: return &C->fog;
  case GL_BLEND: return &C->blend;
  case GL_TEXTURE_2D: return &C->texture_2d;
  case GL_NORMALIZE: return &C->normalize;
  }
  return 0;
}

void glEnable(GLenum cap)  { CHECK(); int *p = cap_ptr(cap); if(p) *p = 1; else seterr(GL_INVALID_ENUM); }
void glDisable(GLenum cap) { CHECK(); int *p = cap_ptr(cap); if(p) *p = 0; else seterr(GL_INVALID_ENUM); }
GLboolean glIsEnabled(GLenum cap) { if(!C) return 0; int *p = cap_ptr(cap); return p ? (GLboolean)*p : 0; }

GLenum glGetError(void)
{
  if(!C) return GL_INVALID_OPERATION;
  GLenum e = C->error;
  C->error = GL_NO_ERROR;
  return e;
}

const GLubyte *glGetString(GLenum name)
{
  switch(name){
  case GL_VENDOR: return (const GLubyte *)"xv6";
  case GL_RENDERER: return (const GLubyte *)"xgl software rasterizer (AArch64)";
  case GL_VERSION: return (const GLubyte *)"1.1 xgl";
  case GL_EXTENSIONS: return (const GLubyte *)"";
  }
  return 0;
}

void glFlush(void) {}
void glFinish(void) {}

void glShadeModel(GLenum m) { CHECK(); C->shade_model = m; }
void glFrontFace(GLenum m)  { CHECK(); C->front_face = m; }
void glCullFace(GLenum m)   { CHECK(); C->cull_mode = m; }
void glPolygonMode(GLenum face, GLenum mode) { (void)face; CHECK(); C->poly_mode = mode; }
void glPointSize(GLfloat s) { CHECK(); C->point_size = s > 1 ? s : 1; }
void glLineWidth(GLfloat w) { CHECK(); C->line_width = w > 1 ? w : 1; }
void glDepthFunc(GLenum f)  { CHECK(); C->depth_func = f; }
void glDepthMask(GLboolean f) { CHECK(); C->depth_mask = f != 0; }
void glBlendFunc(GLenum s, GLenum d) { CHECK(); C->blend_src = s; C->blend_dst = d; }

void glMatrixMode(GLenum m)
{
  CHECK();
  if(m != GL_MODELVIEW && m != GL_PROJECTION && m != GL_TEXTURE){ seterr(GL_INVALID_ENUM); return; }
  C->matrix_mode = m;
}

void glLoadIdentity(void) { CHECK(); mat_identity(cur_matrix()); matrix_changed(); }
void glLoadMatrixf(const GLfloat *m) { CHECK(); memcpy(cur_matrix(), m, 16 * sizeof(float)); matrix_changed(); }
void glMultMatrixf(const GLfloat *m)
{
  CHECK();
  float *c = cur_matrix();
  mat_mul(c, c, m);
  matrix_changed();
}

void glPushMatrix(void)
{
  CHECK();
  int *top = C->matrix_mode == GL_PROJECTION ? &C->proj_top :
             C->matrix_mode == GL_TEXTURE ? &C->tex_top : &C->mv_top;
  float (*st)[16] = C->matrix_mode == GL_PROJECTION ? C->proj :
                    C->matrix_mode == GL_TEXTURE ? C->texm : C->mv;
  if(*top + 1 >= MAX_STACK){ seterr(GL_STACK_OVERFLOW); return; }
  memcpy(st[*top + 1], st[*top], 16 * sizeof(float));
  (*top)++;
}

void glPopMatrix(void)
{
  CHECK();
  int *top = C->matrix_mode == GL_PROJECTION ? &C->proj_top :
             C->matrix_mode == GL_TEXTURE ? &C->tex_top : &C->mv_top;
  if(*top == 0){ seterr(GL_STACK_UNDERFLOW); return; }
  (*top)--;
  matrix_changed();
}

void glTranslatef(GLfloat x, GLfloat y, GLfloat z)
{
  float m[16];
  mat_identity(m);
  m[12] = x; m[13] = y; m[14] = z;
  glMultMatrixf(m);
}

void glScalef(GLfloat x, GLfloat y, GLfloat z)
{
  float m[16];
  mat_identity(m);
  m[0] = x; m[5] = y; m[10] = z;
  glMultMatrixf(m);
}

void glRotatef(GLfloat angle, GLfloat x, GLfloat y, GLfloat z)
{
  float len = sqrtf(x * x + y * y + z * z);
  if(len == 0)
    return;
  x /= len; y /= len; z /= len;
  float a = angle * (float)M_PI / 180.0f, c = cosf(a), s = sinf(a), t = 1 - c;
  float m[16] = {
    t * x * x + c,     t * x * y + s * z, t * x * z - s * y, 0,
    t * x * y - s * z, t * y * y + c,     t * y * z + s * x, 0,
    t * x * z + s * y, t * y * z - s * x, t * z * z + c,     0,
    0, 0, 0, 1,
  };
  glMultMatrixf(m);
}

void glFrustum(GLdouble l, GLdouble r, GLdouble b, GLdouble t, GLdouble n, GLdouble f)
{
  if(n <= 0 || f <= 0 || l == r || b == t || n == f){ seterr(GL_INVALID_VALUE); return; }
  float m[16] = {
    (float)(2 * n / (r - l)), 0, 0, 0,
    0, (float)(2 * n / (t - b)), 0, 0,
    (float)((r + l) / (r - l)), (float)((t + b) / (t - b)), (float)(-(f + n) / (f - n)), -1,
    0, 0, (float)(-2 * f * n / (f - n)), 0,
  };
  glMultMatrixf(m);
}

void glOrtho(GLdouble l, GLdouble r, GLdouble b, GLdouble t, GLdouble n, GLdouble f)
{
  if(l == r || b == t || n == f){ seterr(GL_INVALID_VALUE); return; }
  float m[16] = {
    (float)(2 / (r - l)), 0, 0, 0,
    0, (float)(2 / (t - b)), 0, 0,
    0, 0, (float)(-2 / (f - n)), 0,
    (float)(-(r + l) / (r - l)), (float)(-(t + b) / (t - b)), (float)(-(f + n) / (f - n)), 1,
  };
  glMultMatrixf(m);
}

void gluPerspective(GLdouble fovy, GLdouble aspect, GLdouble zn, GLdouble zf)
{
  double t = zn * tan(fovy * M_PI / 360.0), r = t * aspect;
  glFrustum(-r, r, -t, t, zn, zf);
}

void gluLookAt(GLdouble ex, GLdouble ey, GLdouble ez, GLdouble cx, GLdouble cy,
               GLdouble cz, GLdouble ux, GLdouble uy, GLdouble uz)
{
  float f[3] = { (float)(cx - ex), (float)(cy - ey), (float)(cz - ez) };
  float fl = sqrtf(f[0] * f[0] + f[1] * f[1] + f[2] * f[2]);
  if(fl == 0) return;
  f[0] /= fl; f[1] /= fl; f[2] /= fl;
  float up[3] = { (float)ux, (float)uy, (float)uz };
  float s[3] = { f[1] * up[2] - f[2] * up[1], f[2] * up[0] - f[0] * up[2], f[0] * up[1] - f[1] * up[0] };
  float sl = sqrtf(s[0] * s[0] + s[1] * s[1] + s[2] * s[2]);
  if(sl == 0) return;
  s[0] /= sl; s[1] /= sl; s[2] /= sl;
  float u[3] = { s[1] * f[2] - s[2] * f[1], s[2] * f[0] - s[0] * f[2], s[0] * f[1] - s[1] * f[0] };
  float m[16] = {
    s[0], u[0], -f[0], 0,
    s[1], u[1], -f[1], 0,
    s[2], u[2], -f[2], 0,
    0, 0, 0, 1,
  };
  glMultMatrixf(m);
  glTranslatef((float)-ex, (float)-ey, (float)-ez);
}

// --------------------------------------------------------------- lighting

static float *
material_param(GLenum pname)
{
  switch(pname){
  case GL_AMBIENT: return C->mat_ambient;
  case GL_DIFFUSE: return C->mat_diffuse;
  case GL_SPECULAR: return C->mat_specular;
  case GL_EMISSION: return C->mat_emission;
  }
  return 0;
}

void glLightfv(GLenum light, GLenum pname, const GLfloat *p)
{
  CHECK();
  if(light < GL_LIGHT0 || light >= GL_LIGHT0 + MAX_LIGHTS){ seterr(GL_INVALID_ENUM); return; }
  Light *l = &C->lights[light - GL_LIGHT0];
  switch(pname){
  case GL_AMBIENT: memcpy(l->ambient, p, 16); break;
  case GL_DIFFUSE: memcpy(l->diffuse, p, 16); break;
  case GL_SPECULAR: memcpy(l->specular, p, 16); break;
  case GL_POSITION: mat_apply(C->mv[C->mv_top], p, l->position); break;
  default: seterr(GL_INVALID_ENUM);
  }
}

void glLightf(GLenum light, GLenum pname, GLfloat param) { (void)light; (void)pname; (void)param; }

void glLightModelfv(GLenum pname, const GLfloat *p)
{
  CHECK();
  if(pname == GL_LIGHT_MODEL_AMBIENT)
    memcpy(C->lm_ambient, p, 16);
}

void glMaterialfv(GLenum face, GLenum pname, const GLfloat *p)
{
  (void)face;
  if(!C) return;
  if(pname == GL_SHININESS){
    C->mat_shininess = p[0];
    return;
  }
  if(pname == GL_AMBIENT_AND_DIFFUSE){
    memcpy(C->mat_ambient, p, 16);
    memcpy(C->mat_diffuse, p, 16);
    return;
  }
  float *m = material_param(pname);
  if(m) memcpy(m, p, 16);
  else seterr(GL_INVALID_ENUM);
}

void glMaterialf(GLenum face, GLenum pname, GLfloat param)
{
  if(pname == GL_SHININESS)
    glMaterialfv(face, pname, &param);
}

void glColorMaterial(GLenum face, GLenum mode) { (void)face; CHECK(); C->cm_mode = mode; }

void glFogi(GLenum pname, GLint param) { glFogf(pname, (float)param); }

void glFogf(GLenum pname, GLfloat param)
{
  if(!C) return;
  switch(pname){
  case GL_FOG_MODE: C->fog_mode = (GLenum)param; break;
  case GL_FOG_START: C->fog_start = param; break;
  case GL_FOG_END: C->fog_end = param; break;
  case GL_FOG_DENSITY: C->fog_density = param; break;
  default: seterr(GL_INVALID_ENUM);
  }
}

void glFogfv(GLenum pname, const GLfloat *p)
{
  if(!C) return;
  if(pname == GL_FOG_COLOR) memcpy(C->fog_color, p, 16);
  else glFogf(pname, p[0]);
}

static void
light_vertex(const float *eye, const float *nrm, float *out)
{
  const float *amb = C->mat_ambient, *dif = C->mat_diffuse;
  if(C->color_material){
    if(C->cm_mode == GL_AMBIENT || C->cm_mode == GL_AMBIENT_AND_DIFFUSE) amb = C->cur_color;
    if(C->cm_mode == GL_DIFFUSE || C->cm_mode == GL_AMBIENT_AND_DIFFUSE) dif = C->cur_color;
  }
  float r = C->mat_emission[0] + C->lm_ambient[0] * amb[0];
  float g = C->mat_emission[1] + C->lm_ambient[1] * amb[1];
  float b = C->mat_emission[2] + C->lm_ambient[2] * amb[2];
  for(int i = 0; i < MAX_LIGHTS; i++){
    Light *l = &C->lights[i];
    if(!l->enabled)
      continue;
    float L[3];
    if(l->position[3] == 0){
      L[0] = l->position[0]; L[1] = l->position[1]; L[2] = l->position[2];
    } else {
      float iw = 1.0f / l->position[3];
      L[0] = l->position[0] * iw - eye[0];
      L[1] = l->position[1] * iw - eye[1];
      L[2] = l->position[2] * iw - eye[2];
    }
    float ll = sqrtf(L[0] * L[0] + L[1] * L[1] + L[2] * L[2]);
    if(ll > 0){ L[0] /= ll; L[1] /= ll; L[2] /= ll; }
    r += l->ambient[0] * amb[0];
    g += l->ambient[1] * amb[1];
    b += l->ambient[2] * amb[2];
    float nl = nrm[0] * L[0] + nrm[1] * L[1] + nrm[2] * L[2];
    if(nl <= 0)
      continue;
    r += l->diffuse[0] * dif[0] * nl;
    g += l->diffuse[1] * dif[1] * nl;
    b += l->diffuse[2] * dif[2] * nl;
    const float *spec = C->mat_specular;
    if(spec[0] + spec[1] + spec[2] > 0){
      // Infinite viewer: half vector between L and (0,0,1).
      float H[3] = { L[0], L[1], L[2] + 1 };
      float hl = sqrtf(H[0] * H[0] + H[1] * H[1] + H[2] * H[2]);
      float nh = (nrm[0] * H[0] + nrm[1] * H[1] + nrm[2] * H[2]) / hl;
      if(nh > 0){
        float s = C->mat_shininess > 0 ? powf(nh, C->mat_shininess) : 1;
        r += l->specular[0] * spec[0] * s;
        g += l->specular[1] * spec[1] * s;
        b += l->specular[2] * spec[2] * s;
      }
    }
  }
  out[0] = clamp01(r);
  out[1] = clamp01(g);
  out[2] = clamp01(b);
  out[3] = clamp01(dif[3]);
}

// -------------------------------------------------------------- textures

void glGenTextures(GLsizei n, GLuint *ids)
{
  CHECK();
  for(int i = 0; i < n; i++){
    ids[i] = 0;
    for(int k = 1; k < MAX_TEX; k++)
      if(!C->tex[k].used){
        C->tex[k].used = 1;
        ids[i] = k;
        break;
      }
    if(!ids[i])
      seterr(GL_OUT_OF_MEMORY);
  }
}

void glDeleteTextures(GLsizei n, const GLuint *ids)
{
  CHECK();
  for(int i = 0; i < n; i++)
    if(ids[i] > 0 && ids[i] < MAX_TEX){
      Tex *t = &C->tex[ids[i]];
      free(t->px);
      t->px = 0;
      t->used = 0;
      t->w = t->h = 0;
      if(C->bound == ids[i])
        C->bound = 0;
    }
}

void glBindTexture(GLenum target, GLuint id)
{
  CHECK();
  if(target != GL_TEXTURE_2D){ seterr(GL_INVALID_ENUM); return; }
  if(id >= MAX_TEX){ seterr(GL_INVALID_VALUE); return; }
  C->tex[id].used = id != 0;
  C->bound = id;
}

void glTexImage2D(GLenum target, GLint level, GLint internalformat,
                  GLsizei w, GLsizei h, GLint border, GLenum format,
                  GLenum type, const GLvoid *pixels)
{
  (void)internalformat; (void)border;
  CHECK();
  if(target != GL_TEXTURE_2D || type != GL_UNSIGNED_BYTE ||
     (format != GL_RGBA && format != GL_RGB)){ seterr(GL_INVALID_ENUM); return; }
  if(level != 0)
    return;                          // no mipmaps: ignore other levels
  if(w <= 0 || h <= 0 || C->bound == 0){ seterr(GL_INVALID_VALUE); return; }
  Tex *t = &C->tex[C->bound];
  unsigned *px = malloc((unsigned long)w * h * 4);
  if(!px){ seterr(GL_OUT_OF_MEMORY); return; }
  const unsigned char *s = pixels;
  for(int i = 0; i < w * h; i++){
    if(!s){ px[i] = 0xffffffffu; continue; }
    if(format == GL_RGBA){
      px[i] = s[0] | (s[1] << 8) | (s[2] << 16) | ((unsigned)s[3] << 24);
      s += 4;
    } else {
      px[i] = s[0] | (s[1] << 8) | (s[2] << 16) | 0xff000000u;
      s += 3;
    }
  }
  free(t->px);
  t->px = px;
  t->w = w;
  t->h = h;
}

// Replace a rectangle of the bound texture in place (no reallocation): the
// cheap way to stream video frames into a texture every frame.
void glTexSubImage2D(GLenum target, GLint level, GLint xoff, GLint yoff,
                     GLsizei w, GLsizei h, GLenum format, GLenum type,
                     const GLvoid *pixels)
{
  CHECK();
  if(target != GL_TEXTURE_2D || type != GL_UNSIGNED_BYTE ||
     (format != GL_RGBA && format != GL_RGB)){ seterr(GL_INVALID_ENUM); return; }
  if(level != 0)
    return;
  Tex *t = &C->tex[C->bound];
  if(C->bound == 0 || !t->px || xoff < 0 || yoff < 0 || w < 0 || h < 0 ||
     xoff + w > t->w || yoff + h > t->h){ seterr(GL_INVALID_VALUE); return; }
  if(!pixels)
    return;
  const unsigned char *s = pixels;
  for(int y = 0; y < h; y++){
    unsigned *d = t->px + (yoff + y) * t->w + xoff;
    if(format == GL_RGBA){
      memcpy(d, s, (unsigned long)w * 4);
      s += w * 4;
    } else
      for(int x = 0; x < w; x++, s += 3)
        d[x] = s[0] | (s[1] << 8) | (s[2] << 16) | 0xff000000u;
  }
}

void glTexParameteri(GLenum target, GLenum pname, GLint param)
{
  CHECK();
  if(target != GL_TEXTURE_2D){ seterr(GL_INVALID_ENUM); return; }
  Tex *t = &C->tex[C->bound];
  switch(pname){
  case GL_TEXTURE_MIN_FILTER: t->min_filter = param; break;
  case GL_TEXTURE_MAG_FILTER: t->mag_filter = param; break;
  case GL_TEXTURE_WRAP_S: t->wrap_s = param; break;
  case GL_TEXTURE_WRAP_T: t->wrap_t = param; break;
  default: seterr(GL_INVALID_ENUM);
  }
}

static inline int
wrap(int i, int n, GLenum mode)
{
  if(mode == GL_REPEAT){
    i %= n;
    return i < 0 ? i + n : i;
  }
  return i < 0 ? 0 : i >= n ? n - 1 : i;
}

static inline unsigned
texel(const Tex *t, float s, float tt)
{
  float fx = s * t->w, fy = tt * t->h;
  if(t->mag_filter != GL_LINEAR){
    int x = wrap((int)floorf(fx), t->w, t->wrap_s);
    int y = wrap((int)floorf(fy), t->h, t->wrap_t);
    return t->px[y * t->w + x];
  }
  fx -= 0.5f;
  fy -= 0.5f;
  float flx = floorf(fx), fly = floorf(fy);
  int x0 = (int)flx, y0 = (int)fly;
  unsigned ax = (unsigned)((fx - flx) * 256), ay = (unsigned)((fy - fly) * 256);
  int xa = wrap(x0, t->w, t->wrap_s), xb = wrap(x0 + 1, t->w, t->wrap_s);
  int ya = wrap(y0, t->h, t->wrap_t), yb = wrap(y0 + 1, t->h, t->wrap_t);
  unsigned p00 = t->px[ya * t->w + xa], p10 = t->px[ya * t->w + xb];
  unsigned p01 = t->px[yb * t->w + xa], p11 = t->px[yb * t->w + xb];
  unsigned out = 0;
  for(int k = 0; k < 32; k += 8){
    unsigned a = (p00 >> k) & 0xff, b = (p10 >> k) & 0xff;
    unsigned c = (p01 >> k) & 0xff, d = (p11 >> k) & 0xff;
    unsigned top = a * (256 - ax) + b * ax, bot = c * (256 - ax) + d * ax;
    unsigned v = (top * (256 - ay) + bot * ay) >> 16;
    out |= v << k;
  }
  return out;
}

// ------------------------------------------------------------- fragments

typedef struct {
  const Tex *tex;           // 0: untextured
  int depth_test, depth_write, blend, fog;
  GLenum depth_func, bsrc, bdst;
  float fog_rgb[3];
} FragState;

static inline int
depth_pass(GLenum f, float z, float d)
{
  switch(f){
  case GL_LESS: return z < d;
  case GL_LEQUAL: return z <= d;
  case GL_GREATER: return z > d;
  case GL_GEQUAL: return z >= d;
  case GL_EQUAL: return z == d;
  case GL_NOTEQUAL: return z != d;
  case GL_ALWAYS: return 1;
  default: return 0;
  }
}

static inline float
bfactor(GLenum f, float sa, float da, float sc, float dc)
{
  switch(f){
  case GL_ZERO: return 0;
  case GL_ONE: return 1;
  case GL_SRC_ALPHA: return sa;
  case GL_ONE_MINUS_SRC_ALPHA: return 1 - sa;
  case GL_DST_ALPHA: return da;
  case GL_ONE_MINUS_DST_ALPHA: return 1 - da;
  case GL_SRC_COLOR: return sc;
  case GL_ONE_MINUS_SRC_COLOR: return 1 - sc;
  case GL_DST_COLOR: return dc;
  default: return 1;
  }
}

// Shade and write one fragment.  rgba in 0..255.
static inline void
fragment(const FragState *fs, int idx, float z, float r, float g, float b,
         float a, float s, float t, float fog)
{
  if(fs->depth_test){
    if(!depth_pass(fs->depth_func, z, C->depth[idx]))
      return;
  }
  if(fs->tex){
    unsigned tx = texel(fs->tex, s, t);
    r = r * (tx & 0xff) * (1.0f / 255);
    g = g * ((tx >> 8) & 0xff) * (1.0f / 255);
    b = b * ((tx >> 16) & 0xff) * (1.0f / 255);
    a = a * (tx >> 24) * (1.0f / 255);
  }
  if(fs->fog){
    float f = fog < 0 ? 0 : fog > 1 ? 1 : fog;
    r = r * f + fs->fog_rgb[0] * (1 - f);
    g = g * f + fs->fog_rgb[1] * (1 - f);
    b = b * f + fs->fog_rgb[2] * (1 - f);
  }
  unsigned *dst = &C->color[idx];
  if(fs->blend){
    float sa = a * (1.0f / 255);
    if(sa <= 0 && fs->bsrc == GL_SRC_ALPHA)
      return;
    unsigned d = *dst;
    float dr = d & 0xff, dg = (d >> 8) & 0xff, db = (d >> 16) & 0xff;
    float sf = bfactor(fs->bsrc, sa, 1, 0, 0), df = bfactor(fs->bdst, sa, 1, 0, 0);
    r = r * sf + dr * df;
    g = g * sf + dg * df;
    b = b * sf + db * df;
  } else if(fs->tex && a < 1)
    ;                           // no alpha test: opaque write
  unsigned R = r <= 0 ? 0 : r >= 255 ? 255 : (unsigned)(r + 0.5f);
  unsigned G = g <= 0 ? 0 : g >= 255 ? 255 : (unsigned)(g + 0.5f);
  unsigned B = b <= 0 ? 0 : b >= 255 ? 255 : (unsigned)(b + 0.5f);
  *dst = R | (G << 8) | (B << 16) | 0xff000000u;
  if(fs->depth_write)
    C->depth[idx] = z;
  C->stat_pixels++;
}

static void
frag_state(FragState *fs)
{
  const Tex *t = C->texture_2d && C->bound && C->tex[C->bound].px ? &C->tex[C->bound] : 0;
  fs->tex = t;
  fs->depth_test = C->depth_test;
  fs->depth_write = C->depth_test && C->depth_mask;
  fs->depth_func = C->depth_func;
  fs->blend = C->blend;
  fs->bsrc = C->blend_src;
  fs->bdst = C->blend_dst;
  fs->fog = C->fog;
  for(int i = 0; i < 3; i++)
    fs->fog_rgb[i] = clamp01(C->fog_color[i]) * 255;
}

// ------------------------------------------------------------ rasterizer

// Viewport clip rectangle in buffer pixels (rows top-down).
static void
viewport_rect(int *x0, int *y0, int *x1, int *y1)
{
  *x0 = C->vx < 0 ? 0 : C->vx;
  *x1 = C->vx + C->vw > C->w ? C->w : C->vx + C->vw;
  int top = C->h - (C->vy + C->vh), bot = C->h - C->vy;
  *y0 = top < 0 ? 0 : top;
  *y1 = bot > C->h ? C->h : bot;
}

static void
to_window(const Vtx *v, WVtx *o)
{
  float iw = 1.0f / v->clip[3];
  float nx = v->clip[0] * iw, ny = v->clip[1] * iw, nz = v->clip[2] * iw;
  o->x = C->vx + (nx + 1) * 0.5f * C->vw;
  o->y = C->h - (C->vy + (ny + 1) * 0.5f * C->vh);
  o->z = (nz + 1) * 0.5f;
  o->iw = iw;
  o->r = v->col[0] * 255;
  o->g = v->col[1] * 255;
  o->b = v->col[2] * 255;
  o->a = v->col[3] * 255;
  o->sw = v->tex[0] * iw;
  o->tw = v->tex[1] * iw;
  o->fog = v->fog;
}

static inline float
edgef(float ax, float ay, float bx, float by, float px, float py)
{
  return (bx - ax) * (py - ay) - (by - ay) * (px - ax);
}

static inline int
top_left(float ax, float ay, float bx, float by)
{
  return (ay == by && bx < ax) || by > ay;
}

#define NATTR 9

static void
raster_triangle(const WVtx *a, const WVtx *b, const WVtx *c, const FragState *fs,
                const float *flat_rgba)
{
  float area = edgef(a->x, a->y, b->x, b->y, c->x, c->y);
  if(area == 0)
    return;
  if(area < 0){
    const WVtx *t = b; b = c; c = t;
    area = -area;
  }
  int vx0, vy0, vx1, vy1;
  viewport_rect(&vx0, &vy0, &vx1, &vy1);
  float minx = fminf(a->x, fminf(b->x, c->x)), maxx = fmaxf(a->x, fmaxf(b->x, c->x));
  float miny = fminf(a->y, fminf(b->y, c->y)), maxy = fmaxf(a->y, fmaxf(b->y, c->y));
  int ix0 = (int)ceilf(minx - 0.5f), ix1 = (int)ceilf(maxx - 0.5f) + 1;
  int iy0 = (int)ceilf(miny - 0.5f), iy1 = (int)ceilf(maxy - 0.5f) + 1;
  if(ix0 < vx0) ix0 = vx0;
  if(iy0 < vy0) iy0 = vy0;
  if(ix1 > vx1) ix1 = vx1;
  if(iy1 > vy1) iy1 = vy1;
  if(ix0 >= ix1 || iy0 >= iy1)
    return;
  C->stat_tris++;

  // Attribute plane equations: attr(x,y) = base + dx*x + dy*y.
  float A[3][NATTR] = {
    { a->z, a->iw, a->r, a->g, a->b, a->a, a->sw, a->tw, a->fog },
    { b->z, b->iw, b->r, b->g, b->b, b->a, b->sw, b->tw, b->fog },
    { c->z, c->iw, c->r, c->g, c->b, c->a, c->sw, c->tw, c->fog },
  };
  if(flat_rgba)
    for(int k = 0; k < 3; k++)
      for(int i = 0; i < 4; i++)
        A[k][2 + i] = flat_rgba[i];
  float inv = 1.0f / area;
  float e1x = b->x - a->x, e1y = b->y - a->y, e2x = c->x - a->x, e2y = c->y - a->y;
  float dX[NATTR], dY[NATTR], base[NATTR];
  for(int i = 0; i < NATTR; i++){
    float d1 = A[1][i] - A[0][i], d2 = A[2][i] - A[0][i];
    // area = e1x*e2y - e1y*e2x (same sign convention as edgef(a,b,c))
    dX[i] = (d1 * e2y - d2 * e1y) * inv;
    dY[i] = (d2 * e1x - d1 * e2x) * inv;
    base[i] = A[0][i] - dX[i] * a->x - dY[i] * a->y;
  }
  int tl0 = top_left(b->x, b->y, c->x, c->y);
  int tl1 = top_left(c->x, c->y, a->x, a->y);
  int tl2 = top_left(a->x, a->y, b->x, b->y);
  float w0dx = -(c->y - b->y), w1dx = -(a->y - c->y), w2dx = -(b->y - a->y);
  int textured = fs->tex != 0;

  for(int y = iy0; y < iy1; y++){
    float py = y + 0.5f, px = ix0 + 0.5f;
    float w0 = edgef(b->x, b->y, c->x, c->y, px, py);
    float w1 = edgef(c->x, c->y, a->x, a->y, px, py);
    float w2 = edgef(a->x, a->y, b->x, b->y, px, py);
    float at[NATTR];
    for(int i = 0; i < NATTR; i++)
      at[i] = base[i] + dX[i] * px + dY[i] * py;
    int row = y * C->w, seen = 0;
    for(int x = ix0; x < ix1; x++){
      int in = (w0 > 0 || (w0 == 0 && tl0)) && (w1 > 0 || (w1 == 0 && tl1)) &&
               (w2 > 0 || (w2 == 0 && tl2));
      if(in){
        seen = 1;
        float s = 0, t = 0;
        if(textured){
          float wv = 1.0f / at[1];
          s = at[6] * wv;
          t = at[7] * wv;
        }
        fragment(fs, row + x, at[0], at[2], at[3], at[4], at[5], s, t, at[8]);
      } else if(seen)
        break;
      w0 += w0dx; w1 += w1dx; w2 += w2dx;
      for(int i = 0; i < NATTR; i++)
        at[i] += dX[i];
    }
  }
}

static void
raster_line(const WVtx *a, const WVtx *b, const FragState *fs)
{
  int vx0, vy0, vx1, vy1;
  viewport_rect(&vx0, &vy0, &vx1, &vy1);
  float dx = b->x - a->x, dy = b->y - a->y;
  float len = fmaxf(fabsf(dx), fabsf(dy));
  int n = (int)ceilf(len);
  if(n < 1) n = 1;
  int wdt = (int)(C->line_width + 0.5f), half = (wdt - 1) / 2;
  int major_x = fabsf(dx) >= fabsf(dy);
  for(int i = 0; i <= n; i++){
    float t = (float)i / n;
    float x = a->x + dx * t, y = a->y + dy * t;
    float z = a->z + (b->z - a->z) * t;
    float r = a->r + (b->r - a->r) * t, g = a->g + (b->g - a->g) * t;
    float bl = a->b + (b->b - a->b) * t, al = a->a + (b->a - a->a) * t;
    float fog = a->fog + (b->fog - a->fog) * t;
    for(int k = -half; k < wdt - half; k++){
      int px = (int)floorf(x) + (major_x ? 0 : k);
      int py = (int)floorf(y) + (major_x ? k : 0);
      if(px < vx0 || px >= vx1 || py < vy0 || py >= vy1)
        continue;
      fragment(fs, py * C->w + px, z, r, g, bl, al, 0, 0, fog);
    }
  }
}

static void
raster_point(const WVtx *p, const FragState *fs)
{
  int vx0, vy0, vx1, vy1;
  viewport_rect(&vx0, &vy0, &vx1, &vy1);
  int sz = (int)(C->point_size + 0.5f);
  int x0 = (int)floorf(p->x - sz * 0.5f + 0.5f), y0 = (int)floorf(p->y - sz * 0.5f + 0.5f);
  for(int y = y0; y < y0 + sz; y++)
    for(int x = x0; x < x0 + sz; x++)
      if(x >= vx0 && x < vx1 && y >= vy0 && y < vy1)
        fragment(fs, y * C->w + x, p->z, p->r, p->g, p->b, p->a, 0, 0, p->fog);
}

// -------------------------------------------------------------- clipping

static float
plane_dist(const Vtx *v, int p)
{
  const float *c = v->clip;
  switch(p){
  case 0: return c[3] + c[0];
  case 1: return c[3] - c[0];
  case 2: return c[3] + c[1];
  case 3: return c[3] - c[1];
  case 4: return c[3] + c[2];
  default: return c[3] - c[2];
  }
}

static void
lerp_vtx(Vtx *o, const Vtx *a, const Vtx *b, float t)
{
  for(int i = 0; i < 4; i++){
    o->clip[i] = a->clip[i] + (b->clip[i] - a->clip[i]) * t;
    o->col[i] = a->col[i] + (b->col[i] - a->col[i]) * t;
    o->eye[i] = a->eye[i] + (b->eye[i] - a->eye[i]) * t;
  }
  o->tex[0] = a->tex[0] + (b->tex[0] - a->tex[0]) * t;
  o->tex[1] = a->tex[1] + (b->tex[1] - a->tex[1]) * t;
  o->fog = a->fog + (b->fog - a->fog) * t;
}

static int
outcode(const Vtx *v)
{
  int code = 0;
  for(int p = 0; p < 6; p++)
    if(plane_dist(v, p) < 0)
      code |= 1 << p;
  return code;
}

static int
clip_polygon(Vtx *in, int n, Vtx *tmp)
{
  Vtx *src = in, *dst = tmp;
  for(int p = 0; p < 6 && n > 0; p++){
    int m = 0;
    for(int i = 0; i < n; i++){
      Vtx *a = &src[i], *b = &src[(i + 1) % n];
      float da = plane_dist(a, p), db = plane_dist(b, p);
      if(da >= 0)
        dst[m++] = *a;
      if((da >= 0) != (db >= 0) && m < CLIP_MAX)
        lerp_vtx(&dst[m++], a, b, da / (da - db));
    }
    n = m;
    Vtx *t = src; src = dst; dst = t;
  }
  if(src != in)
    memcpy(in, src, n * sizeof(Vtx));
  return n;
}

static void
draw_triangle(const Vtx *a, const Vtx *b, const Vtx *c, const Vtx *provoking)
{
  int oa = outcode(a), ob = outcode(b), oc = outcode(c);
  if(oa & ob & oc)
    return;                       // entirely outside one plane
  Vtx poly[CLIP_MAX], tmp[CLIP_MAX];
  poly[0] = *a; poly[1] = *b; poly[2] = *c;
  int n = 3;
  if(oa | ob | oc)
    n = clip_polygon(poly, n, tmp);
  if(n < 3)
    return;
  WVtx w[CLIP_MAX];
  for(int i = 0; i < n; i++)
    to_window(&poly[i], &w[i]);

  // Facing: signed area of the window-space polygon (y points down, so a
  // counter-clockwise GL triangle has negative area here).
  float area = 0;
  for(int i = 0; i < n; i++){
    const WVtx *p = &w[i], *q = &w[(i + 1) % n];
    area += p->x * q->y - q->x * p->y;
  }
  int ccw = area < 0;
  int front = C->front_face == GL_CCW ? ccw : !ccw;
  if(C->cull_face){
    if(C->cull_mode == GL_FRONT_AND_BACK) return;
    if(C->cull_mode == GL_BACK && !front) return;
    if(C->cull_mode == GL_FRONT && front) return;
  }
  FragState fs;
  frag_state(&fs);
  float flat[4], *fp = 0;
  if(C->shade_model == GL_FLAT){
    for(int i = 0; i < 4; i++)
      flat[i] = provoking->col[i] * 255;
    fp = flat;
  }
  if(C->poly_mode == GL_LINE){
    FragState lf = fs;
    lf.tex = 0;
    for(int i = 0; i < n; i++)
      raster_line(&w[i], &w[(i + 1) % n], &lf);
    return;
  }
  if(C->poly_mode == GL_POINT){
    for(int i = 0; i < n; i++)
      raster_point(&w[i], &fs);
    return;
  }
  for(int i = 1; i + 1 < n; i++)
    raster_triangle(&w[0], &w[i], &w[i + 1], &fs, fp);
}

static void
draw_line(const Vtx *a, const Vtx *b)
{
  // Parametric clip (Liang-Barsky in homogeneous space).
  float t0 = 0, t1 = 1;
  for(int p = 0; p < 6; p++){
    float da = plane_dist(a, p), db = plane_dist(b, p);
    if(da < 0 && db < 0)
      return;
    if(da < 0)
      t0 = fmaxf(t0, da / (da - db));
    else if(db < 0)
      t1 = fminf(t1, da / (da - db));
  }
  if(t0 > t1)
    return;
  Vtx ca, cb;
  lerp_vtx(&ca, a, b, t0);
  lerp_vtx(&cb, a, b, t1);
  WVtx wa, wb;
  to_window(&ca, &wa);
  to_window(&cb, &wb);
  if(C->shade_model == GL_FLAT){
    wa.r = wb.r; wa.g = wb.g; wa.b = wb.b; wa.a = wb.a;
  }
  FragState fs;
  frag_state(&fs);
  fs.tex = 0;
  raster_line(&wa, &wb, &fs);
}

static void
draw_point(const Vtx *v)
{
  if(outcode(v))
    return;
  WVtx w;
  to_window(v, &w);
  FragState fs;
  frag_state(&fs);
  fs.tex = 0;
  raster_point(&w, &fs);
}

// ------------------------------------------------------ immediate mode

void glBegin(GLenum mode)
{
  if(!C) return;
  if(C->in_begin || mode > GL_POLYGON){ seterr(C->in_begin ? GL_INVALID_OPERATION : GL_INVALID_ENUM); return; }
  C->in_begin = 1;
  C->prim = mode;
  C->count = 0;
  if(C->normal_dirty)
    update_normal_matrix();
}

void glEnd(void)
{
  if(!C) return;
  if(!C->in_begin){ seterr(GL_INVALID_OPERATION); return; }
  if(C->prim == GL_LINE_LOOP && C->count >= 2)
    draw_line(&C->v[0], &C->first);
  C->in_begin = 0;
}

static void
emit(Vtx *v)
{
  int n = C->count++;
  Vtx *r = C->v;
  switch(C->prim){
  case GL_POINTS:
    draw_point(v);
    break;
  case GL_LINES:
    if(n & 1) draw_line(&r[0], v);
    else r[0] = *v;
    break;
  case GL_LINE_STRIP:
  case GL_LINE_LOOP:
    if(n == 0) C->first = *v;
    else draw_line(&r[0], v);
    r[0] = *v;
    break;
  case GL_TRIANGLES:
    r[n % 3] = *v;
    if(n % 3 == 2) draw_triangle(&r[0], &r[1], &r[2], &r[2]);
    break;
  case GL_TRIANGLE_STRIP:
    if(n >= 2){
      if(n & 1) draw_triangle(&r[1], &r[0], v, v);   // keep winding
      else draw_triangle(&r[0], &r[1], v, v);
    }
    r[0] = r[1];
    r[1] = *v;
    break;
  case GL_TRIANGLE_FAN:
  case GL_POLYGON:
    if(n == 0) C->first = *v;
    else if(n >= 2)
      draw_triangle(&C->first, &r[0], v, C->prim == GL_POLYGON ? &C->first : v);
    r[0] = *v;
    break;
  case GL_QUADS:
    r[n % 4] = *v;
    if(n % 4 == 3){
      draw_triangle(&r[0], &r[1], &r[2], &r[3]);
      draw_triangle(&r[0], &r[2], &r[3], &r[3]);
    }
    break;
  case GL_QUAD_STRIP:
    // vertices v0 v1 v2 v3 -> quad (v0, v1, v3, v2)
    if(n >= 3 && (n & 1)){
      draw_triangle(&r[0], &r[1], v, v);
      draw_triangle(&r[0], v, &r[2], v);
    }
    if(n & 1){
      r[0] = r[2];
      r[1] = *v;
    } else
      r[2] = *v;
    if(n == 1){ r[1] = *v; }
    break;
  }
}

void glVertex4f(GLfloat x, GLfloat y, GLfloat z, GLfloat w)
{
  if(!C) return;
  if(!C->in_begin){ seterr(GL_INVALID_OPERATION); return; }
  Vtx v;
  float obj[4] = { x, y, z, w };
  mat_apply(C->mv[C->mv_top], obj, v.eye);
  mat_apply(C->proj[C->proj_top], v.eye, v.clip);
  if(C->lighting){
    const float *n = C->cur_normal, *m = C->normal_m;
    float en[3] = {
      m[0] * n[0] + m[1] * n[1] + m[2] * n[2],
      m[3] * n[0] + m[4] * n[1] + m[5] * n[2],
      m[6] * n[0] + m[7] * n[1] + m[8] * n[2],
    };
    float l = sqrtf(en[0] * en[0] + en[1] * en[1] + en[2] * en[2]);
    if(l > 0){ en[0] /= l; en[1] /= l; en[2] /= l; }
    float ep[3] = { v.eye[0], v.eye[1], v.eye[2] };
    if(v.eye[3] != 0 && v.eye[3] != 1){
      ep[0] /= v.eye[3]; ep[1] /= v.eye[3]; ep[2] /= v.eye[3];
    }
    light_vertex(ep, en, v.col);
  } else
    memcpy(v.col, C->cur_color, sizeof v.col);
  if(C->tex_top || C->texm[0][0] != 1 || C->texm[0][12] != 0 || C->texm[0][13] != 0 ||
     C->texm[0][5] != 1 || C->texm[0][4] != 0 || C->texm[0][1] != 0){
    float t[4] = { C->cur_tex[0], C->cur_tex[1], 0, 1 }, o[4];
    mat_apply(C->texm[C->tex_top], t, o);
    v.tex[0] = o[0];
    v.tex[1] = o[1];
  } else {
    v.tex[0] = C->cur_tex[0];
    v.tex[1] = C->cur_tex[1];
  }
  v.fog = 1;
  if(C->fog){
    float d = fabsf(v.eye[2]);
    if(C->fog_mode == GL_LINEAR)
      v.fog = C->fog_end != C->fog_start ? (C->fog_end - d) / (C->fog_end - C->fog_start) : 1;
    else if(C->fog_mode == GL_EXP)
      v.fog = expf(-C->fog_density * d);
    else
      v.fog = expf(-(C->fog_density * d) * (C->fog_density * d));
    v.fog = clamp01(v.fog);
  }
  emit(&v);
}

void glVertex3f(GLfloat x, GLfloat y, GLfloat z) { glVertex4f(x, y, z, 1); }
void glVertex2f(GLfloat x, GLfloat y) { glVertex4f(x, y, 0, 1); }
void glVertex3fv(const GLfloat *v) { glVertex4f(v[0], v[1], v[2], 1); }

void glColor4f(GLfloat r, GLfloat g, GLfloat b, GLfloat a)
{
  if(!C) return;
  C->cur_color[0] = r; C->cur_color[1] = g; C->cur_color[2] = b; C->cur_color[3] = a;
}
void glColor3f(GLfloat r, GLfloat g, GLfloat b) { glColor4f(r, g, b, 1); }
void glColor3fv(const GLfloat *v) { glColor4f(v[0], v[1], v[2], 1); }
void glColor4fv(const GLfloat *v) { glColor4f(v[0], v[1], v[2], v[3]); }
void glColor3ub(GLubyte r, GLubyte g, GLubyte b) { glColor4f(r / 255.0f, g / 255.0f, b / 255.0f, 1); }
void glColor4ub(GLubyte r, GLubyte g, GLubyte b, GLubyte a) { glColor4f(r / 255.0f, g / 255.0f, b / 255.0f, a / 255.0f); }

void glNormal3f(GLfloat x, GLfloat y, GLfloat z)
{
  if(!C) return;
  C->cur_normal[0] = x; C->cur_normal[1] = y; C->cur_normal[2] = z;
}
void glNormal3fv(const GLfloat *v) { glNormal3f(v[0], v[1], v[2]); }

void glTexCoord2f(GLfloat s, GLfloat t)
{
  if(!C) return;
  C->cur_tex[0] = s;
  C->cur_tex[1] = t;
}
