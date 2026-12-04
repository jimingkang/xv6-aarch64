// imgui_xv6_rt.cpp -- the little C/C++ runtime Dear ImGui needs on xv6.
//
// libc.so is a C library for C programs: no C++ runtime, and its printf
// family knows %d %x %p %s %c only.  ImGui needs more:
//
//   - program entry that runs static constructors (.init_array) and gives
//     main a bigger stack than exec's 16 KB (ImGui's demo window nests deep);
//   - operator new/delete, __cxa_atexit, __dso_handle, __cxa_pure_virtual;
//   - vsnprintf with flags, widths, precisions and %f/%e/%g (every slider,
//     drag and plot label goes through it), sscanf (InputScalar, settings),
//     strtod/atof and qsort.
//
// All of it is self-contained and C-linkage where libc would provide it.

#include <stddef.h>
#include <stdarg.h>
#include <stdint.h>
#include <limits.h>
#include <float.h>
#include <string.h>
#include <stdlib.h>
#include <stdio.h>

extern "C" {
int write(int, const void *, int);
}

// ---------------------------------------------------------------------------
// Entry: static constructors, then main on a heap stack.

typedef void (*xv6im_initfn)(int, char **);
extern "C" {
extern xv6im_initfn __preinit_array_start[] __attribute__((weak, visibility("hidden")));
extern xv6im_initfn __preinit_array_end[] __attribute__((weak, visibility("hidden")));
extern xv6im_initfn __init_array_start[] __attribute__((weak, visibility("hidden")));
extern xv6im_initfn __init_array_end[] __attribute__((weak, visibility("hidden")));
int main(int, char **);
int xv6im_call_on_stack(int, char **, int (*)(int, char **), void *);
int _xv6im_start(int argc, char **argv);
void *__dso_handle = &__dso_handle;
}

// int xv6im_call_on_stack(argc, argv, fn, top): x29 is callee-saved, so it
// still holds the caller's stack pointer when fn returns.
__asm__(
  ".text\n"
  ".p2align 2\n"
  ".global xv6im_call_on_stack\n"
  ".type xv6im_call_on_stack, %function\n"
  "xv6im_call_on_stack:\n"
  "  stp x29, x30, [sp, #-16]!\n"
  "  mov x29, sp\n"
  "  mov sp, x3\n"
  "  blr x2\n"
  "  mov sp, x29\n"
  "  ldp x29, x30, [sp], #16\n"
  "  ret\n"
  ".size xv6im_call_on_stack, .-xv6im_call_on_stack\n");

static int
xv6im_run(int argc, char **argv)
{
  for(xv6im_initfn *f = __preinit_array_start; f < __preinit_array_end; f++)
    (*f)(argc, argv);
  for(xv6im_initfn *f = __init_array_start; f < __init_array_end; f++)
    (*f)(argc, argv);
  return main(argc, argv);
}

#define XV6IM_STACK (1u << 20)

extern "C" int
_xv6im_start(int argc, char **argv)
{
  char *stack = (char *)malloc(XV6IM_STACK);
  if(stack == 0)
    return xv6im_run(argc, argv);
  void *top = (void *)(((uintptr_t)stack + XV6IM_STACK) & ~(uintptr_t)15);
  return xv6im_call_on_stack(argc, argv, xv6im_run, top);
}

extern "C" void
xv6im_assert_fail(const char *expr, const char *file, int line)
{
  printf("assertion failed: %s (%s:%d)\n", expr, file, line);
  exit(1);
}

// ---------------------------------------------------------------------------
// C++ runtime.

extern "C" int __cxa_atexit(void (*)(void *), void *, void *) { return 0; }
extern "C" void __cxa_pure_virtual() { xv6im_assert_fail("pure virtual call", "c++", 0); }

static void *
xv6im_alloc(size_t n)
{
  void *p = malloc(n ? n : 1);
  if(p == 0)
    xv6im_assert_fail("out of memory", "operator new", (int)n);
  return p;
}

void *operator new(size_t n) { return xv6im_alloc(n); }
void *operator new[](size_t n) { return xv6im_alloc(n); }
void operator delete(void *p) noexcept { free(p); }
void operator delete[](void *p) noexcept { free(p); }
void operator delete(void *p, size_t) noexcept { free(p); }
void operator delete[](void *p, size_t) noexcept { free(p); }

// ---------------------------------------------------------------------------
// vsnprintf.

namespace {

struct Out {
  char *buf;
  size_t cap;
  size_t n;
  void put(char c) { if(n + 1 < cap) buf[n] = c; n++; }
  void pad(char c, int k) { while(k-- > 0) put(c); }
};

// Emit body (len chars) with an optional sign/prefix, honouring width,
// left-justification and zero padding.
void
emit(Out &o, const char *prefix, const char *body, int len, int width,
     bool left, bool zero)
{
  int plen = (int)strlen(prefix);
  int padn = width - plen - len;
  if(!left && !zero)
    o.pad(' ', padn);
  for(int i = 0; i < plen; i++)
    o.put(prefix[i]);
  if(!left && zero)
    o.pad('0', padn);
  for(int i = 0; i < len; i++)
    o.put(body[i]);
  if(left)
    o.pad(' ', padn);
}

int
utoa(char *tmp, unsigned long long v, int base, bool upper)
{
  const char *dig = upper ? "0123456789ABCDEF" : "0123456789abcdef";
  char r[32];
  int n = 0;
  do { r[n++] = dig[v % base]; v /= base; } while(v);
  for(int i = 0; i < n; i++)
    tmp[i] = r[n - 1 - i];
  return n;
}

const double pow10tab[] = {
  1e0, 1e1, 1e2, 1e3, 1e4, 1e5, 1e6, 1e7, 1e8, 1e9, 1e10, 1e11, 1e12,
  1e13, 1e14, 1e15, 1e16, 1e17, 1e18,
};

// v >= 0, finite, v < 1e18: fixed notation with prec (0..17) decimals.
int
fmt_fixed(char *tmp, double v, int prec, bool alt)
{
  if(prec > 17)
    prec = 17;
  unsigned long long ip = (unsigned long long)v;
  double frac = v - (double)ip;
  unsigned long long scale = (unsigned long long)pow10tab[prec];
  double f = frac * (double)scale + 0.5;
  unsigned long long fp = (unsigned long long)f;
  if(fp >= scale){ ip++; fp -= scale; }
  int n = utoa(tmp, ip, 10, false);
  if(prec > 0 || alt)
    tmp[n++] = '.';
  if(prec > 0){
    char d[32];
    int k = utoa(d, fp, 10, false);
    for(int i = k; i < prec; i++)
      tmp[n++] = '0';
    for(int i = 0; i < k; i++)
      tmp[n++] = d[i];
  }
  return n;
}

// Decimal exponent of v > 0 (floor(log10(v))) and v scaled into [1, 10).
int
decompose(double v, double *m)
{
  int e = 0;
  while(v >= 1e16){ v /= 1e16; e += 16; }
  while(v >= 10.0){ v /= 10.0; e++; }
  while(v < 1e-16){ v *= 1e16; e -= 16; }
  while(v < 1.0){ v *= 10.0; e--; }
  *m = v;
  return e;
}

int
fmt_exp(char *tmp, double v, int prec, bool upper, bool alt)
{
  if(prec > 17)
    prec = 17;
  double m = 0;
  int e = v == 0.0 ? 0 : decompose(v, &m);
  if(v == 0.0)
    m = 0;
  // Round the mantissa to prec decimals; 9.99.. may carry to 10.
  int n = fmt_fixed(tmp, m, prec, alt);
  if(tmp[0] == '1' && tmp[1] == '0'){
    m /= 10.0;
    e++;
    n = fmt_fixed(tmp, m, prec, alt);
  }
  tmp[n++] = upper ? 'E' : 'e';
  tmp[n++] = e < 0 ? '-' : '+';
  if(e < 0)
    e = -e;
  if(e < 10)
    tmp[n++] = '0';
  n += utoa(tmp + n, (unsigned)e, 10, false);
  return n;
}

// %g: strip trailing zeros (and the point) unless '#'.
int
strip_zeros(char *tmp, int n)
{
  int dot = -1, epos = n;
  for(int i = 0; i < n; i++){
    if(tmp[i] == '.') dot = i;
    if(tmp[i] == 'e' || tmp[i] == 'E'){ epos = i; break; }
  }
  if(dot < 0)
    return n;
  int end = epos;
  while(end > dot + 1 && tmp[end - 1] == '0')
    end--;
  if(end == dot + 1)
    end = dot;
  int k = end;
  for(int i = epos; i < n; i++)
    tmp[k++] = tmp[i];
  return k;
}

} // namespace

extern "C" int
xv6im_vsnprintf(char *buf, size_t cap, const char *fmt, va_list ap)
{
  Out o = { buf, cap, 0 };
  char tmp[400];

  for(const char *p = fmt; *p; p++){
    if(*p != '%'){
      o.put(*p);
      continue;
    }
    p++;
    bool left = false, plus = false, space = false, alt = false, zero = false;
    for(;; p++){
      if(*p == '-') left = true;
      else if(*p == '+') plus = true;
      else if(*p == ' ') space = true;
      else if(*p == '#') alt = true;
      else if(*p == '0') zero = true;
      else break;
    }
    int width = 0;
    if(*p == '*'){
      width = va_arg(ap, int);
      if(width < 0){ left = true; width = -width; }
      p++;
    } else {
      while(*p >= '0' && *p <= '9')
        width = width * 10 + (*p++ - '0');
    }
    int prec = -1;
    if(*p == '.'){
      p++;
      prec = 0;
      if(*p == '*'){
        prec = va_arg(ap, int);
        p++;
      } else {
        while(*p >= '0' && *p <= '9')
          prec = prec * 10 + (*p++ - '0');
      }
    }
    int lng = 0;                // 1 l, 2 ll, -1 h, -2 hh
    for(;; p++){
      if(*p == 'l') lng = lng < 1 ? 1 : 2;
      else if(*p == 'h') lng = lng > -1 ? -1 : -2;
      else if(*p == 'z' || *p == 'j' || *p == 't') lng = 2;
      else if(*p == 'L' || *p == 'q') lng = 2;
      else break;
    }
    if(left)
      zero = false;
    char c = *p;
    if(c == 0)
      break;
    switch(c){
    case '%':
      o.put('%');
      break;
    case 'c': {
      char ch = (char)va_arg(ap, int);
      emit(o, "", &ch, 1, width, left, false);
      break;
    }
    case 's': {
      const char *s = va_arg(ap, const char *);
      if(s == 0)
        s = "(null)";
      int len = 0;
      while(s[len] && (prec < 0 || len < prec))
        len++;
      emit(o, "", s, len, width, left, false);
      break;
    }
    case 'd': case 'i': case 'u': case 'x': case 'X': case 'o': case 'p': {
      unsigned long long u;
      bool neg = false;
      if(c == 'p'){
        u = (unsigned long long)(uintptr_t)va_arg(ap, void *);
        alt = true;
      } else if(c == 'd' || c == 'i'){
        long long v;
        if(lng >= 2) v = va_arg(ap, long long);
        else if(lng == 1) v = va_arg(ap, long);
        else v = va_arg(ap, int);
        if(lng == -1) v = (short)v;
        if(lng == -2) v = (signed char)v;
        neg = v < 0;
        u = neg ? 0ULL - (unsigned long long)v : (unsigned long long)v;
      } else {
        if(lng >= 2) u = va_arg(ap, unsigned long long);
        else if(lng == 1) u = va_arg(ap, unsigned long);
        else u = va_arg(ap, unsigned int);
        if(lng == -1) u = (unsigned short)u;
        if(lng == -2) u = (unsigned char)u;
      }
      int base = (c == 'x' || c == 'X' || c == 'p') ? 16 : c == 'o' ? 8 : 10;
      int n = 0;
      if(!(prec == 0 && u == 0))
        n = utoa(tmp + 64, u, base, c == 'X');
      // Precision: minimum digit count.
      int lead = prec > n ? prec - n : 0;
      int k = 0;
      for(int i = 0; i < lead; i++) tmp[k++] = '0';
      for(int i = 0; i < n; i++) tmp[k++] = tmp[64 + i];
      const char *prefix = neg ? "-" : plus && (c == 'd' || c == 'i') ? "+" :
                           space && (c == 'd' || c == 'i') ? " " : "";
      if(alt && base == 16 && (u != 0 || c == 'p'))
        prefix = c == 'X' ? "0X" : "0x";
      if(alt && base == 8 && (k == 0 || tmp[0] != '0'))
        prefix = "0";
      emit(o, prefix, tmp, k, width, left, zero && prec < 0);
      break;
    }
    case 'f': case 'F': case 'e': case 'E': case 'g': case 'G': {
      double v = va_arg(ap, double);
      bool neg = __builtin_signbit(v);
      if(neg) v = -v;
      const char *prefix = neg ? "-" : plus ? "+" : space ? " " : "";
      bool upper = c == 'F' || c == 'E' || c == 'G';
      int n;
      if(__builtin_isnan(v)){
        n = 3; memcpy(tmp, upper ? "NAN" : "nan", 3);
        emit(o, prefix, tmp, n, width, left, false);
        break;
      }
      if(__builtin_isinf(v)){
        n = 3; memcpy(tmp, upper ? "INF" : "inf", 3);
        emit(o, prefix, tmp, n, width, left, false);
        break;
      }
      if(prec < 0)
        prec = 6;
      if(c == 'f' || c == 'F'){
        if(v < 1e18)
          n = fmt_fixed(tmp, v, prec, alt);
        else
          n = fmt_exp(tmp, v, prec, upper, alt);
      } else if(c == 'e' || c == 'E'){
        n = fmt_exp(tmp, v, prec, upper, alt);
      } else {
        if(prec == 0)
          prec = 1;
        int x = 0;
        if(v != 0.0){
          double m;
          x = decompose(v, &m);
          // Rounding to prec significant digits may bump the exponent.
          double r = m + 0.5 * (prec - 1 < 18 ? 1.0 / pow10tab[prec - 1 < 18 ? prec - 1 : 17] : 0);
          if(r >= 10.0)
            x++;
        }
        if(x >= -4 && x < prec && v < 1e18)
          n = fmt_fixed(tmp, v, prec - 1 - x, alt);
        else
          n = fmt_exp(tmp, v, prec - 1, upper, alt);
        if(!alt)
          n = strip_zeros(tmp, n);
      }
      emit(o, prefix, tmp, n, width, left, zero);
      break;
    }
    case 'n': {
      int *np = va_arg(ap, int *);
      if(np) *np = (int)o.n;
      break;
    }
    default:
      o.put('%');
      o.put(c);
      break;
    }
  }
  if(cap > 0)
    buf[o.n < cap ? o.n : cap - 1] = 0;
  return (int)o.n;
}

extern "C" int
xv6im_snprintf(char *buf, size_t cap, const char *fmt, ...)
{
  va_list ap;
  va_start(ap, fmt);
  int n = xv6im_vsnprintf(buf, cap, fmt, ap);
  va_end(ap);
  return n;
}

extern "C" int
xv6im_sprintf(char *buf, const char *fmt, ...)
{
  va_list ap;
  va_start(ap, fmt);
  int n = xv6im_vsnprintf(buf, (size_t)INT_MAX, fmt, ap);
  va_end(ap);
  return n;
}

// ---------------------------------------------------------------------------
// strtod, atof.

extern "C" double
strtod(const char *s, char **end)
{
  const char *p = s;
  while(*p == ' ' || *p == '\t' || *p == '\n' || *p == '\r' || *p == '\f' || *p == '\v')
    p++;
  bool neg = false;
  if(*p == '+' || *p == '-')
    neg = *p++ == '-';
  const char *start = p;
  if((p[0] | 32) == 'i' && (p[1] | 32) == 'n' && (p[2] | 32) == 'f'){
    p += 3;
    if(end) *end = (char *)p;
    return neg ? -__builtin_inf() : __builtin_inf();
  }
  if((p[0] | 32) == 'n' && (p[1] | 32) == 'a' && (p[2] | 32) == 'n'){
    p += 3;
    if(end) *end = (char *)p;
    return __builtin_nan("");
  }
  double v = 0;
  int digits = 0, exp10 = 0;
  while(*p >= '0' && *p <= '9'){
    if(digits < 19) v = v * 10 + (*p - '0'); else exp10++;
    digits++;
    p++;
  }
  if(*p == '.'){
    p++;
    while(*p >= '0' && *p <= '9'){
      if(digits < 19){ v = v * 10 + (*p - '0'); exp10--; }
      digits++;
      p++;
    }
  }
  if(digits == 0){
    if(end) *end = (char *)s;
    return 0;
  }
  if(*p == 'e' || *p == 'E'){
    const char *q = p + 1;
    bool eneg = false;
    if(*q == '+' || *q == '-')
      eneg = *q++ == '-';
    if(*q >= '0' && *q <= '9'){
      int e = 0;
      while(*q >= '0' && *q <= '9'){
        if(e < 10000) e = e * 10 + (*q - '0');
        q++;
      }
      exp10 += eneg ? -e : e;
      p = q;
    }
  }
  (void)start;
  // Scale by 10^exp10 in steps that stay exact as long as possible.
  if(exp10 > 0){
    while(exp10 >= 18){ v *= 1e18; exp10 -= 18; }
    v *= pow10tab[exp10];
  } else if(exp10 < 0){
    exp10 = -exp10;
    while(exp10 >= 18){ v /= 1e18; exp10 -= 18; }
    v /= pow10tab[exp10];
  }
  if(end) *end = (char *)p;
  return neg ? -v : v;
}

extern "C" double atof(const char *s) { return strtod(s, 0); }

// ---------------------------------------------------------------------------
// sscanf: the subset ImGui uses (%d %i %u %x %X %f %e %g %c %s %n, widths,
// hh/h/l/ll, '*' suppression, literal text, whitespace).

static bool
xisspace(int c)
{
  return c == ' ' || c == '\t' || c == '\n' || c == '\r' || c == '\f' || c == '\v';
}

static int
digit_val(int c)
{
  if(c >= '0' && c <= '9') return c - '0';
  if(c >= 'a' && c <= 'f') return c - 'a' + 10;
  if(c >= 'A' && c <= 'F') return c - 'A' + 10;
  return 99;
}

extern "C" int
vsscanf(const char *str, const char *fmt, va_list ap)
{
  const char *s = str;
  int assigned = 0;
  for(const char *f = fmt; *f; f++){
    if(xisspace((unsigned char)*f)){
      while(xisspace((unsigned char)*s)) s++;
      continue;
    }
    if(*f != '%'){
      if(*s != *f)
        return assigned;
      s++;
      continue;
    }
    f++;
    if(*f == '%'){
      while(xisspace((unsigned char)*s)) s++;
      if(*s != '%') return assigned;
      s++;
      continue;
    }
    bool skip = false;
    if(*f == '*'){ skip = true; f++; }
    int width = 0;
    while(*f >= '0' && *f <= '9')
      width = width * 10 + (*f++ - '0');
    int lng = 0;
    for(;; f++){
      if(*f == 'l') lng = lng < 1 ? 1 : 2;
      else if(*f == 'h') lng = lng > -1 ? -1 : -2;
      else if(*f == 'z' || *f == 'j' || *f == 't' || *f == 'L' || *f == 'q') lng = 2;
      else break;
    }
    char c = *f;
    if(c == 0)
      break;
    if(c == 'n'){
      if(!skip) *va_arg(ap, int *) = (int)(s - str);
      continue;
    }
    if(c != 'c')
      while(xisspace((unsigned char)*s)) s++;
    if(*s == 0)
      return assigned ? assigned : EOF;
    int lim = width > 0 ? width : INT_MAX;
    switch(c){
    case 'c': {
      int k = width > 0 ? width : 1;
      char *dst = skip ? 0 : va_arg(ap, char *);
      for(int i = 0; i < k; i++){
        if(*s == 0) return assigned;
        if(dst) dst[i] = *s;
        s++;
      }
      if(!skip) assigned++;
      break;
    }
    case 's': {
      char *dst = skip ? 0 : va_arg(ap, char *);
      int k = 0;
      while(*s && !xisspace((unsigned char)*s) && k < lim){
        if(dst) dst[k] = *s;
        k++;
        s++;
      }
      if(dst) dst[k] = 0;
      if(!skip) assigned++;
      break;
    }
    case 'd': case 'i': case 'u': case 'x': case 'X': case 'o': {
      int base = c == 'x' || c == 'X' ? 16 : c == 'o' ? 8 : 10;
      const char *q = s;
      int used = 0;
      bool neg = false;
      if((*q == '-' || *q == '+') && used < lim){
        neg = *q == '-';
        q++;
        used++;
      }
      if(c == 'i' && *q == '0' && used < lim){
        base = (q[1] | 32) == 'x' ? 16 : 8;
      }
      if(base == 16 && q[0] == '0' && (q[1] | 32) == 'x' && used + 2 < lim &&
         digit_val(q[2]) < 16){
        q += 2;
        used += 2;
      }
      unsigned long long v = 0;
      int nd = 0;
      while(used < lim && digit_val((unsigned char)*q) < base){
        v = v * base + digit_val((unsigned char)*q);
        q++;
        used++;
        nd++;
      }
      if(nd == 0)
        return assigned;
      s = q;
      if(neg)
        v = 0ULL - v;
      if(!skip){
        void *dst = va_arg(ap, void *);
        if(lng >= 2) *(unsigned long long *)dst = v;
        else if(lng == 1) *(unsigned long *)dst = (unsigned long)v;
        else if(lng == -1) *(unsigned short *)dst = (unsigned short)v;
        else if(lng == -2) *(unsigned char *)dst = (unsigned char)v;
        else *(unsigned int *)dst = (unsigned int)v;
        assigned++;
      }
      break;
    }
    case 'f': case 'e': case 'g': case 'E': case 'G': case 'F': case 'a': {
      char tmp[64];
      int k = 0;
      while(*s && k < 63 && k < lim &&
            ((*s >= '0' && *s <= '9') || *s == '.' || *s == '-' || *s == '+' ||
             *s == 'e' || *s == 'E' || (*s | 32) == 'i' || (*s | 32) == 'n' ||
             (*s | 32) == 'f' || (*s | 32) == 'a'))
        tmp[k++] = *s++;
      tmp[k] = 0;
      char *end;
      double v = strtod(tmp, &end);
      if(end == tmp)
        return assigned;
      s -= k - (int)(end - tmp);
      if(!skip){
        if(lng >= 1) *va_arg(ap, double *) = v;
        else *va_arg(ap, float *) = (float)v;
        assigned++;
      }
      break;
    }
    default:
      return assigned;
    }
  }
  return assigned;
}

extern "C" int
sscanf(const char *s, const char *fmt, ...)
{
  va_list ap;
  va_start(ap, fmt);
  int n = vsscanf(s, fmt, ap);
  va_end(ap);
  return n;
}

// ---------------------------------------------------------------------------
// qsort (heap sort: no recursion, no extra memory).

static void
swap_bytes(char *a, char *b, size_t n)
{
  while(n--){
    char t = *a;
    *a++ = *b;
    *b++ = t;
  }
}

static void
sift(char *base, size_t size, size_t root, size_t n,
     int (*cmp)(const void *, const void *))
{
  for(;;){
    size_t child = 2 * root + 1;
    if(child >= n)
      return;
    if(child + 1 < n && cmp(base + child * size, base + (child + 1) * size) < 0)
      child++;
    if(cmp(base + root * size, base + child * size) >= 0)
      return;
    swap_bytes(base + root * size, base + child * size, size);
    root = child;
  }
}

extern "C" void
qsort(void *b, size_t n, size_t size, int (*cmp)(const void *, const void *))
{
  char *base = (char *)b;
  if(n < 2 || size == 0)
    return;
  for(size_t i = n / 2; i-- > 0; )
    sift(base, size, i, n, cmp);
  for(size_t end = n - 1; end > 0; end--){
    swap_bytes(base, base + end * size, size);
    sift(base, size, 0, end, cmp);
  }
}
