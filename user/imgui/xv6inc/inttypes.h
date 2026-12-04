#ifndef XV6IM_INTTYPES_H
#define XV6IM_INTTYPES_H
#include <stdint.h>
// AArch64 LP64: int64_t is long.
#define PRId64 "ld"
#define PRIu64 "lu"
#define PRIx64 "lx"
#define PRIX64 "lX"
#define PRId32 "d"
#define PRIu32 "u"
#define PRIx32 "x"
#define PRIX32 "X"
#define SCNd64 "ld"
#define SCNu64 "lu"
#endif
