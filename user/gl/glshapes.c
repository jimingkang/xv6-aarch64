// Shapes for xgl: see glshapes.h.
#include "gl.h"
#include "glshapes.h"
#include <math.h>

#ifndef M_PI
#define M_PI 3.14159265358979323846
#endif
#define TAU (2 * (float)M_PI)

void
xglGear(float inner, float outer, float width, int teeth, float depth)
{
  float r0 = inner, r1 = outer - depth / 2, r2 = outer + depth / 2;
  float da = TAU / teeth / 4, hw = width * 0.5f;

  glShadeModel(GL_FLAT);
  glNormal3f(0, 0, 1);
  glBegin(GL_QUAD_STRIP);                       // front face
  for(int i = 0; i <= teeth; i++){
    float a = i * TAU / teeth;
    glVertex3f(r0 * cosf(a), r0 * sinf(a), hw);
    glVertex3f(r1 * cosf(a), r1 * sinf(a), hw);
    if(i < teeth){
      glVertex3f(r0 * cosf(a), r0 * sinf(a), hw);
      glVertex3f(r1 * cosf(a + 3 * da), r1 * sinf(a + 3 * da), hw);
    }
  }
  glEnd();
  glBegin(GL_QUADS);                            // front sides of teeth
  for(int i = 0; i < teeth; i++){
    float a = i * TAU / teeth;
    glVertex3f(r1 * cosf(a), r1 * sinf(a), hw);
    glVertex3f(r2 * cosf(a + da), r2 * sinf(a + da), hw);
    glVertex3f(r2 * cosf(a + 2 * da), r2 * sinf(a + 2 * da), hw);
    glVertex3f(r1 * cosf(a + 3 * da), r1 * sinf(a + 3 * da), hw);
  }
  glEnd();

  glNormal3f(0, 0, -1);
  glBegin(GL_QUAD_STRIP);                       // back face
  for(int i = 0; i <= teeth; i++){
    float a = i * TAU / teeth;
    glVertex3f(r1 * cosf(a), r1 * sinf(a), -hw);
    glVertex3f(r0 * cosf(a), r0 * sinf(a), -hw);
    if(i < teeth){
      glVertex3f(r1 * cosf(a + 3 * da), r1 * sinf(a + 3 * da), -hw);
      glVertex3f(r0 * cosf(a), r0 * sinf(a), -hw);
    }
  }
  glEnd();
  glBegin(GL_QUADS);                            // back sides of teeth
  for(int i = 0; i < teeth; i++){
    float a = i * TAU / teeth;
    glVertex3f(r1 * cosf(a + 3 * da), r1 * sinf(a + 3 * da), -hw);
    glVertex3f(r2 * cosf(a + 2 * da), r2 * sinf(a + 2 * da), -hw);
    glVertex3f(r2 * cosf(a + da), r2 * sinf(a + da), -hw);
    glVertex3f(r1 * cosf(a), r1 * sinf(a), -hw);
  }
  glEnd();

  glBegin(GL_QUAD_STRIP);                       // outward faces of teeth
  for(int i = 0; i < teeth; i++){
    float a = i * TAU / teeth;
    glVertex3f(r1 * cosf(a), r1 * sinf(a), hw);
    glVertex3f(r1 * cosf(a), r1 * sinf(a), -hw);
    float u = r2 * cosf(a + da) - r1 * cosf(a), v = r2 * sinf(a + da) - r1 * sinf(a);
    float len = sqrtf(u * u + v * v);
    glNormal3f(v / len, -u / len, 0);
    glVertex3f(r2 * cosf(a + da), r2 * sinf(a + da), hw);
    glVertex3f(r2 * cosf(a + da), r2 * sinf(a + da), -hw);
    glNormal3f(cosf(a), sinf(a), 0);
    glVertex3f(r2 * cosf(a + 2 * da), r2 * sinf(a + 2 * da), hw);
    glVertex3f(r2 * cosf(a + 2 * da), r2 * sinf(a + 2 * da), -hw);
    u = r1 * cosf(a + 3 * da) - r2 * cosf(a + 2 * da);
    v = r1 * sinf(a + 3 * da) - r2 * sinf(a + 2 * da);
    glNormal3f(v, -u, 0);
    glVertex3f(r1 * cosf(a + 3 * da), r1 * sinf(a + 3 * da), hw);
    glVertex3f(r1 * cosf(a + 3 * da), r1 * sinf(a + 3 * da), -hw);
    glNormal3f(cosf(a), sinf(a), 0);
  }
  glVertex3f(r1, 0, hw);
  glVertex3f(r1, 0, -hw);
  glEnd();

  glShadeModel(GL_SMOOTH);
  glBegin(GL_QUAD_STRIP);                       // inside cylinder
  for(int i = 0; i <= teeth; i++){
    float a = i * TAU / teeth;
    glNormal3f(-cosf(a), -sinf(a), 0);
    glVertex3f(r0 * cosf(a), r0 * sinf(a), -hw);
    glVertex3f(r0 * cosf(a), r0 * sinf(a), hw);
  }
  glEnd();
}

void
xglCube(float size)
{
  static const float n[6][3] = {
    { 0, 0, 1 }, { 0, 0, -1 }, { 1, 0, 0 }, { -1, 0, 0 }, { 0, 1, 0 }, { 0, -1, 0 },
  };
  // corners of each face, counter-clockwise seen from outside
  static const float v[6][4][3] = {
    { { -1, -1, 1 }, { 1, -1, 1 }, { 1, 1, 1 }, { -1, 1, 1 } },
    { { 1, -1, -1 }, { -1, -1, -1 }, { -1, 1, -1 }, { 1, 1, -1 } },
    { { 1, -1, 1 }, { 1, -1, -1 }, { 1, 1, -1 }, { 1, 1, 1 } },
    { { -1, -1, -1 }, { -1, -1, 1 }, { -1, 1, 1 }, { -1, 1, -1 } },
    { { -1, 1, 1 }, { 1, 1, 1 }, { 1, 1, -1 }, { -1, 1, -1 } },
    { { -1, -1, -1 }, { 1, -1, -1 }, { 1, -1, 1 }, { -1, -1, 1 } },
  };
  static const float uv[4][2] = { { 0, 0 }, { 1, 0 }, { 1, 1 }, { 0, 1 } };
  float h = size * 0.5f;
  glBegin(GL_QUADS);
  for(int f = 0; f < 6; f++){
    glNormal3fv(n[f]);
    for(int k = 0; k < 4; k++){
      glTexCoord2f(uv[k][0], uv[k][1]);
      glVertex3f(v[f][k][0] * h, v[f][k][1] * h, v[f][k][2] * h);
    }
  }
  glEnd();
}

void
xglSphere(float radius, int slices, int stacks)
{
  for(int i = 0; i < stacks; i++){
    float t0 = (float)M_PI * i / stacks - (float)M_PI / 2;
    float t1 = (float)M_PI * (i + 1) / stacks - (float)M_PI / 2;
    glBegin(GL_QUAD_STRIP);
    for(int j = 0; j <= slices; j++){
      float p = TAU * j / slices;
      float x1 = cosf(t1) * cosf(p), y1 = sinf(t1), z1 = cosf(t1) * sinf(p);
      float x0 = cosf(t0) * cosf(p), y0 = sinf(t0), z0 = cosf(t0) * sinf(p);
      glNormal3f(x1, y1, z1);
      glTexCoord2f((float)j / slices, (float)(i + 1) / stacks);
      glVertex3f(x1 * radius, y1 * radius, z1 * radius);
      glNormal3f(x0, y0, z0);
      glTexCoord2f((float)j / slices, (float)i / stacks);
      glVertex3f(x0 * radius, y0 * radius, z0 * radius);
    }
    glEnd();
  }
}

void
xglTorus(float inner, float outer, int sides, int rings)
{
  for(int i = 0; i < rings; i++){
    float a0 = TAU * i / rings, a1 = TAU * (i + 1) / rings;
    glBegin(GL_QUAD_STRIP);
    for(int j = 0; j <= sides; j++){
      float b = TAU * j / sides, cb = cosf(b), sb = sinf(b);
      for(int k = 1; k >= 0; k--){
        float a = k ? a1 : a0, ca = cosf(a), sa = sinf(a);
        glNormal3f(ca * cb, sa * cb, sb);
        glTexCoord2f((float)(i + k) / rings * 4, (float)j / sides);
        glVertex3f(ca * (outer + inner * cb), sa * (outer + inner * cb), inner * sb);
      }
    }
    glEnd();
  }
}

static void
knot_point(int p, int q, float R, float t, float *o)
{
  float r = cosf(q * t) + 2;
  o[0] = R * 0.33f * r * cosf(p * t);
  o[1] = R * 0.33f * r * sinf(p * t);
  o[2] = -R * 0.33f * sinf(q * t);
}

static void
normalize3(float *v)
{
  float l = sqrtf(v[0] * v[0] + v[1] * v[1] + v[2] * v[2]);
  if(l > 0){ v[0] /= l; v[1] /= l; v[2] /= l; }
}

void
xglTorusKnot(int p, int q, float R, float r, int segs, int sides)
{
  // Frenet-like frame along the curve, from the tangent and a reference.
  float ring[2][64][6];               // per side: position + normal
  if(sides > 64) sides = 64;
  for(int i = 0; i <= segs; i++){
    float t = TAU * i / segs, c[3], c2[3];
    knot_point(p, q, R, t, c);
    knot_point(p, q, R, t + 0.01f, c2);
    float T[3] = { c2[0] - c[0], c2[1] - c[1], c2[2] - c[2] };
    normalize3(T);
    float B[3] = { T[1] * c[2] - T[2] * c[1], T[2] * c[0] - T[0] * c[2], T[0] * c[1] - T[1] * c[0] };
    normalize3(B);
    float N[3] = { B[1] * T[2] - B[2] * T[1], B[2] * T[0] - B[0] * T[2], B[0] * T[1] - B[1] * T[0] };
    float (*cur)[6] = ring[i & 1];
    for(int j = 0; j < sides; j++){
      float a = TAU * j / sides, ca = cosf(a), sa = sinf(a);
      float n[3] = { N[0] * ca + B[0] * sa, N[1] * ca + B[1] * sa, N[2] * ca + B[2] * sa };
      cur[j][0] = c[0] + n[0] * r;
      cur[j][1] = c[1] + n[1] * r;
      cur[j][2] = c[2] + n[2] * r;
      cur[j][3] = n[0];
      cur[j][4] = n[1];
      cur[j][5] = n[2];
    }
    if(i == 0)
      continue;
    float (*prev)[6] = ring[(i - 1) & 1];
    glBegin(GL_QUAD_STRIP);
    for(int j = 0; j <= sides; j++){
      int k = j % sides;
      glNormal3f(cur[k][3], cur[k][4], cur[k][5]);
      glTexCoord2f((float)i / segs * 8, (float)j / sides);
      glVertex3f(cur[k][0], cur[k][1], cur[k][2]);
      glNormal3f(prev[k][3], prev[k][4], prev[k][5]);
      glTexCoord2f((float)(i - 1) / segs * 8, (float)j / sides);
      glVertex3f(prev[k][0], prev[k][1], prev[k][2]);
    }
    glEnd();
  }
}

void
xglGrid(float size, int n)
{
  float h = size * 0.5f;
  glBegin(GL_LINES);
  for(int i = 0; i <= n; i++){
    float x = -h + size * i / n;
    glVertex3f(x, 0, -h);
    glVertex3f(x, 0, h);
    glVertex3f(-h, 0, x);
    glVertex3f(h, 0, x);
  }
  glEnd();
}
