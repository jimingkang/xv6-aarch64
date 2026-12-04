// xgl: a small software implementation of the OpenGL 1.x fixed-function
// pipeline for xv6 user programs (in the spirit of TinyGL).
//
// Supported: immediate mode (glBegin/glEnd: points, lines, line strips and
// loops, triangles, strips, fans, quads, quad strips, polygons), the
// modelview/projection/texture matrix stacks, gluPerspective/gluLookAt,
// Gouraud or flat shading, up to 4 lights with ambient/diffuse/specular and
// GL_COLOR_MATERIAL, depth test, back-face culling, 2D RGBA textures with
// nearest/linear filtering and repeat/clamp, alpha blending, linear/exp fog,
// and clipping against the view frustum.
//
// Not supported: vertex arrays/VBOs, shaders, stencil, multi-texturing,
// display lists, polygon modes other than fill/line.
//
// Rendering goes into a context-owned colour buffer (32-bit pixels laid
// out like COLORREF/IM_COL32: R in the low byte) and float depth buffer:
//
//   xglContext *c = xglCreateContext(320, 240);
//   xglMakeCurrent(c);
//   ... gl calls ...
//   const unsigned *px = xglColorBuffer(c);   // show it with SetDIBitsToDevice
#ifndef XV6_XGL_H
#define XV6_XGL_H

#ifdef __cplusplus
extern "C" {
#endif

typedef unsigned int GLenum;
typedef unsigned char GLboolean;
typedef unsigned int GLbitfield;
typedef signed char GLbyte;
typedef short GLshort;
typedef int GLint;
typedef int GLsizei;
typedef unsigned char GLubyte;
typedef unsigned short GLushort;
typedef unsigned int GLuint;
typedef float GLfloat;
typedef float GLclampf;
typedef double GLdouble;
typedef double GLclampd;
typedef void GLvoid;

#define GL_FALSE 0
#define GL_TRUE  1

// Primitives
#define GL_POINTS          0x0000
#define GL_LINES           0x0001
#define GL_LINE_LOOP       0x0002
#define GL_LINE_STRIP      0x0003
#define GL_TRIANGLES       0x0004
#define GL_TRIANGLE_STRIP  0x0005
#define GL_TRIANGLE_FAN    0x0006
#define GL_QUADS           0x0007
#define GL_QUAD_STRIP      0x0008
#define GL_POLYGON         0x0009

// Buffers
#define GL_DEPTH_BUFFER_BIT 0x00000100
#define GL_COLOR_BUFFER_BIT 0x00004000

// Errors
#define GL_NO_ERROR          0
#define GL_INVALID_ENUM      0x0500
#define GL_INVALID_VALUE     0x0501
#define GL_INVALID_OPERATION 0x0502
#define GL_STACK_OVERFLOW    0x0503
#define GL_STACK_UNDERFLOW   0x0504
#define GL_OUT_OF_MEMORY     0x0505

// Capabilities
#define GL_CULL_FACE      0x0B44
#define GL_LIGHTING       0x0B50
#define GL_COLOR_MATERIAL 0x0B57
#define GL_FOG            0x0B60
#define GL_DEPTH_TEST     0x0B71
#define GL_NORMALIZE      0x0BA1
#define GL_BLEND          0x0BE2
#define GL_TEXTURE_2D     0x0DE1
#define GL_LIGHT0         0x4000
#define GL_LIGHT1         0x4001
#define GL_LIGHT2         0x4002
#define GL_LIGHT3         0x4003

// Matrices
#define GL_MODELVIEW  0x1700
#define GL_PROJECTION 0x1701
#define GL_TEXTURE    0x1702

// Faces / shading / polygon mode
#define GL_FRONT          0x0404
#define GL_BACK           0x0405
#define GL_FRONT_AND_BACK 0x0408
#define GL_CW             0x0900
#define GL_CCW            0x0901
#define GL_FLAT           0x1D00
#define GL_SMOOTH         0x1D01
#define GL_POINT          0x1B00
#define GL_LINE           0x1B01
#define GL_FILL           0x1B02

// Depth functions
#define GL_NEVER    0x0200
#define GL_LESS     0x0201
#define GL_EQUAL    0x0202
#define GL_LEQUAL   0x0203
#define GL_GREATER  0x0204
#define GL_NOTEQUAL 0x0205
#define GL_GEQUAL   0x0206
#define GL_ALWAYS   0x0207

// Blending
#define GL_ZERO                0
#define GL_ONE                 1
#define GL_SRC_COLOR           0x0300
#define GL_ONE_MINUS_SRC_COLOR 0x0301
#define GL_SRC_ALPHA           0x0302
#define GL_ONE_MINUS_SRC_ALPHA 0x0303
#define GL_DST_ALPHA           0x0304
#define GL_ONE_MINUS_DST_ALPHA 0x0305
#define GL_DST_COLOR           0x0306

// Lights and materials
#define GL_AMBIENT               0x1200
#define GL_DIFFUSE               0x1201
#define GL_SPECULAR              0x1202
#define GL_POSITION              0x1203
#define GL_EMISSION              0x1600
#define GL_SHININESS             0x1601
#define GL_AMBIENT_AND_DIFFUSE   0x1602
#define GL_LIGHT_MODEL_AMBIENT   0x0B53

// Fog
#define GL_FOG_DENSITY 0x0B62
#define GL_FOG_START   0x0B63
#define GL_FOG_END     0x0B64
#define GL_FOG_MODE    0x0B65
#define GL_FOG_COLOR   0x0B66
#define GL_LINEAR      0x2601
#define GL_EXP         0x0800
#define GL_EXP2        0x0801

// Textures
#define GL_UNSIGNED_BYTE        0x1401
#define GL_RGB                  0x1907
#define GL_RGBA                 0x1908
#define GL_NEAREST              0x2600
#define GL_TEXTURE_MAG_FILTER   0x2800
#define GL_TEXTURE_MIN_FILTER   0x2801
#define GL_TEXTURE_WRAP_S       0x2802
#define GL_TEXTURE_WRAP_T       0x2803
#define GL_REPEAT               0x2901
#define GL_CLAMP                0x2900
#define GL_CLAMP_TO_EDGE        0x812F

// Strings
#define GL_VENDOR     0x1F00
#define GL_RENDERER   0x1F01
#define GL_VERSION    0x1F02
#define GL_EXTENSIONS 0x1F03

// ---- context management (xv6 specific)
typedef struct xglContext xglContext;
xglContext *xglCreateContext(int width, int height);
void        xglDestroyContext(xglContext *c);
void        xglMakeCurrent(xglContext *c);
int         xglResize(xglContext *c, int width, int height);
// Colour buffer: width*height pixels, top row first, 0x00BBGGRR | 0xff<<24.
const unsigned *xglColorBuffer(xglContext *c);
int         xglWidth(xglContext *c);
int         xglHeight(xglContext *c);
// Triangles and pixels drawn since the last call (for stats overlays).
void        xglStats(xglContext *c, unsigned *triangles, unsigned *pixels);

// ---- OpenGL 1.x subset
void glViewport(GLint x, GLint y, GLsizei w, GLsizei h);
void glClearColor(GLclampf r, GLclampf g, GLclampf b, GLclampf a);
void glClearDepth(GLclampd d);
void glClear(GLbitfield mask);
void glEnable(GLenum cap);
void glDisable(GLenum cap);
GLboolean glIsEnabled(GLenum cap);
GLenum glGetError(void);
const GLubyte *glGetString(GLenum name);
void glFlush(void);
void glFinish(void);

void glMatrixMode(GLenum mode);
void glLoadIdentity(void);
void glLoadMatrixf(const GLfloat *m);
void glMultMatrixf(const GLfloat *m);
void glPushMatrix(void);
void glPopMatrix(void);
void glTranslatef(GLfloat x, GLfloat y, GLfloat z);
void glScalef(GLfloat x, GLfloat y, GLfloat z);
void glRotatef(GLfloat angle, GLfloat x, GLfloat y, GLfloat z);
void glFrustum(GLdouble l, GLdouble r, GLdouble b, GLdouble t, GLdouble n, GLdouble f);
void glOrtho(GLdouble l, GLdouble r, GLdouble b, GLdouble t, GLdouble n, GLdouble f);
void gluPerspective(GLdouble fovy, GLdouble aspect, GLdouble zn, GLdouble zf);
void gluLookAt(GLdouble ex, GLdouble ey, GLdouble ez, GLdouble cx, GLdouble cy,
               GLdouble cz, GLdouble ux, GLdouble uy, GLdouble uz);

void glBegin(GLenum mode);
void glEnd(void);
void glVertex2f(GLfloat x, GLfloat y);
void glVertex3f(GLfloat x, GLfloat y, GLfloat z);
void glVertex4f(GLfloat x, GLfloat y, GLfloat z, GLfloat w);
void glVertex3fv(const GLfloat *v);
void glColor3f(GLfloat r, GLfloat g, GLfloat b);
void glColor4f(GLfloat r, GLfloat g, GLfloat b, GLfloat a);
void glColor3fv(const GLfloat *v);
void glColor4fv(const GLfloat *v);
void glColor3ub(GLubyte r, GLubyte g, GLubyte b);
void glColor4ub(GLubyte r, GLubyte g, GLubyte b, GLubyte a);
void glNormal3f(GLfloat x, GLfloat y, GLfloat z);
void glNormal3fv(const GLfloat *v);
void glTexCoord2f(GLfloat s, GLfloat t);

void glShadeModel(GLenum mode);
void glFrontFace(GLenum mode);
void glCullFace(GLenum mode);
void glPolygonMode(GLenum face, GLenum mode);
void glPointSize(GLfloat size);
void glLineWidth(GLfloat width);
void glDepthFunc(GLenum func);
void glDepthMask(GLboolean flag);
void glBlendFunc(GLenum sfactor, GLenum dfactor);

void glLightfv(GLenum light, GLenum pname, const GLfloat *params);
void glLightf(GLenum light, GLenum pname, GLfloat param);
void glLightModelfv(GLenum pname, const GLfloat *params);
void glMaterialfv(GLenum face, GLenum pname, const GLfloat *params);
void glMaterialf(GLenum face, GLenum pname, GLfloat param);
void glColorMaterial(GLenum face, GLenum mode);

void glFogi(GLenum pname, GLint param);
void glFogf(GLenum pname, GLfloat param);
void glFogfv(GLenum pname, const GLfloat *params);

void glGenTextures(GLsizei n, GLuint *textures);
void glDeleteTextures(GLsizei n, const GLuint *textures);
void glBindTexture(GLenum target, GLuint texture);
void glTexImage2D(GLenum target, GLint level, GLint internalformat,
                  GLsizei width, GLsizei height, GLint border, GLenum format,
                  GLenum type, const GLvoid *pixels);
void glTexSubImage2D(GLenum target, GLint level, GLint xoffset,
                     GLint yoffset, GLsizei width, GLsizei height,
                     GLenum format, GLenum type, const GLvoid *pixels);
void glTexParameteri(GLenum target, GLenum pname, GLint param);

#ifdef __cplusplus
}
#endif
#endif
