#ifndef XV6IM_MATH_H
#define XV6IM_MATH_H
// user/include/math.h (musl libm, double precision, C linkage) plus the
// float functions it lacks, as inline wrappers.
#include "../../include/math.h"
static inline float acosf(float x) { return (float)acos(x); }
static inline float asinf(float x) { return (float)asin(x); }
static inline float atanf(float x) { return (float)atan(x); }
static inline float atan2f(float y, float x) { return (float)atan2(y, x); }
static inline float tanf(float x) { return (float)tan(x); }
static inline float powf(float x, float y) { return (float)pow(x, y); }
static inline float expf(float x) { return (float)exp(x); }
static inline float logf(float x) { return (float)log(x); }
static inline float log2f(float x) { return (float)log2(x); }
static inline float log10f(float x) { return (float)log10(x); }
static inline float fmodf(float x, float y) { return (float)fmod(x, y); }
static inline float floorf(float x) { return __builtin_floorf(x); }
static inline float ceilf(float x) { return __builtin_ceilf(x); }
static inline float roundf(float x) { return __builtin_roundf(x); }
static inline float truncf(float x) { return __builtin_truncf(x); }
static inline float fminf(float a, float b) { return a < b ? a : b; }
static inline float fmaxf(float a, float b) { return a > b ? a : b; }
#endif
