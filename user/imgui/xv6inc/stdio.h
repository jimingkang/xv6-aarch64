#ifndef XV6IM_STDIO_H
#define XV6IM_STDIO_H
#include <stddef.h>
#include <stdarg.h>
#ifdef __cplusplus
extern "C" {
#endif
// libc.so's printf family knows only %d %x %p %s %c without widths; the
// formatting ImGui needs goes through xv6im_vsnprintf (imgui_xv6_rt.cpp).
int printf(const char *, ...);
int xv6im_vsnprintf(char *, size_t, const char *, va_list);
int xv6im_snprintf(char *, size_t, const char *, ...);
int xv6im_sprintf(char *, const char *, ...);
int sscanf(const char *, const char *, ...);
int vsscanf(const char *, const char *, va_list);
#ifdef __cplusplus
}
#endif
#define vsnprintf xv6im_vsnprintf
#define snprintf xv6im_snprintf
#define sprintf xv6im_sprintf
#define EOF (-1)
#endif
