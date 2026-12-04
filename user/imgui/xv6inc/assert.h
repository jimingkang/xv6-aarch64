#ifndef XV6IM_ASSERT_H
#define XV6IM_ASSERT_H
#ifdef __cplusplus
extern "C" {
#endif
void xv6im_assert_fail(const char *expr, const char *file, int line)
  __attribute__((noreturn));
#ifdef __cplusplus
}
#endif
#ifdef NDEBUG
#define assert(e) ((void)0)
#else
#define assert(e) ((e) ? (void)0 : xv6im_assert_fail(#e, __FILE__, __LINE__))
#endif
#endif
