// Ready-made shapes for xgl, drawn in immediate mode with normals and
// texture coordinates (the GLUT/GLU solids xv6 programs would otherwise
// have to rewrite).
#ifndef XV6_GLSHAPES_H
#define XV6_GLSHAPES_H
#ifdef __cplusplus
extern "C" {
#endif

// The classic "gears" gear: inner/outer radius, width, teeth, tooth depth.
void xglGear(float inner, float outer, float width, int teeth, float depth);
// Unit-ish solids centred on the origin.
void xglCube(float size);
void xglSphere(float radius, int slices, int stacks);
void xglTorus(float inner, float outer, int sides, int rings);
// (p,q) torus knot tube: radius R, tube radius r.
void xglTorusKnot(int p, int q, float R, float r, int segs, int sides);
// Square grid of lines on y = 0, n cells each way, `size` wide in total.
void xglGrid(float size, int n);

#ifdef __cplusplus
}
#endif
#endif
