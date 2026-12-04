// camfeed: the CSI camera as a stream of 320x240 RGBA pictures, for programs
// that draw the video themselves (gldemo's camera window and GL texture).
//
// The capture loop is camview's: V4L2 mmap/DQBUF (or read()) of RAW10,
// camproc_rgb_raw() at half size, damped auto exposure written through
// /dev/video0, synthetic colour bars when there is no sensor (QEMU).  A
// capture thread fills three rotating pictures; the caller borrows the
// newest one with camfeed_lock()/camfeed_unlock() and is never handed a
// picture that is being written.
//
// Plain C types only, so C++ built with -nostdinc (imgui programs) can use it.
#ifndef XV6_USER_CAMFEED_H
#define XV6_USER_CAMFEED_H

#define CAMFEED_W 320
#define CAMFEED_H 240

#define CAMFEED_DEMO  1          // camfeed_start(): synthetic feed only
#define CAMFEED_NOAE  2          // no auto exposure

struct camfeed_info {
  int source;                    // 0 none yet, 1 V4L2 DMA, 2 read(), 3 demo
  unsigned frames;               // pictures decoded so far
  unsigned seq;                  // sensor sequence of the newest picture
  int exposure, gain;            // last values sent to the sensor
  int paused, wb, ae;
  float convert_ms;              // camproc time per picture (running mean)
  unsigned mean;                 // camproc_mean: green level above black
};

#define CAMFEED_PAUSE 1          // camfeed_set() keys
#define CAMFEED_WB    2
#define CAMFEED_AE    3

int camfeed_start(int flags);    // 0, or -1 (no memory / no thread)
// Newest picture (pixels 0xAABBGGRR, alpha 0xff: R in the low byte, the
// layout of both COLORREF and an RGBA32 texture) or 0 before the first one;
// *frames gets its picture number.  Keep it until camfeed_unlock().
const unsigned *camfeed_lock(unsigned *frames);
void camfeed_unlock(void);
void camfeed_get_info(struct camfeed_info *info);
void camfeed_set(int key, int value);

#endif
