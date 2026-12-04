// camfeed: camview's capture pipeline as a library (see camfeed.h).
#include <uapi/types.h>
#include <uapi/stat.h>
#include <uapi/camera.h>
#include "user/user.h"
#include <fcntl.h>
#include <sys/mman.h>
#include "user/camproc.h"
#include "user/v4l2cap.h"
#include "user/camfeed.h"

#define W CAMFEED_W
#define H CAMFEED_H

static struct {
  int fd;
  int demo, v4l2, ae;
  struct v4l2cap vcap;
  uchar *frame;                 // demo / read() RAW10 buffer
  uint *pic[3];
  uint pic_seq[3];
  int latest, painting;         // picture indices, -1 = none
  int paused, wb;
  uint frames, seq;
  int exposure, gain;
  uint64 convert_us;            // running mean, in us
} F = { .fd = -1, .latest = -1, .painting = -1, .wb = 1, .ae = 1 };

// ------------------------------------------------------------ demo feed
// Moving colour bars over a vertical gradient, mosaiced RGGB and packed
// RAW10 like the Unicam output (same as camview -d), plus a bouncing square
// so motion is obvious.
static void
demo_frame(uchar *buf, int n)
{
  struct cam_frame_hdr *h = (struct cam_frame_hdr *)buf;
  int w = 640, ht = 480, bpl = w * 10 / 8;
  static const int bars[8][3] = {
    { 1023, 1023, 1023 }, { 1023, 1023, 0 }, { 0, 1023, 1023 },
    { 0, 1023, 0 }, { 1023, 0, 1023 }, { 1023, 0, 0 }, { 0, 0, 1023 },
    { 160, 160, 160 },
  };
  int bx = (n * 9) % (2 * (w - 120)), by = (n * 6) % (2 * (ht - 120));
  if(bx > w - 120) bx = 2 * (w - 120) - bx;
  if(by > ht - 120) by = 2 * (ht - 120) - by;

  memset(h, 0, sizeof(*h));
  h->magic = CAM_MAGIC;
  h->width = w;
  h->height = ht;
  h->bytesperline = bpl;
  h->format = CAM_FMT_SRGGB10P;
  h->data_bytes = bpl * ht;
  h->sequence = n;
  uchar *raw = buf + sizeof(*h);
  for(int y = 0; y < ht; y++){
    uchar *s = raw + y * bpl;
    int shade = 400 + (y * 600) / ht;
    int iny = y >= by && y < by + 120;
    for(int x = 0; x < w; x += 4, s += 5){
      uchar lo = 0;
      for(int i = 0; i < 4; i++){
        int xx = x + i;
        const int *c = bars[((xx + n * 8) / 80) % 8];
        int ch = (xx & 1) + 2 * (y & 1);
        int v = ch == 0 ? c[0] : ch == 3 ? c[2] : c[1];
        v = 16 + v * shade / 1000;
        if(iny && xx >= bx && xx < bx + 120)
          v = ch == 0 ? 1000 : ch == 3 ? 900 : 120;   // magenta square
        if(v > 1023)
          v = 1023;
        s[i] = v >> 2;
        lo |= (v & 3) << (2 * i);
      }
      s[4] = lo;
    }
  }
}

// ------------------------------------------------------- auto exposure
// camview's damped AE, without anti-banding: every AE_EVERY frames steer
// the mean green above black into AE_LOW..AE_HIGH, exposure lines first,
// then analogue gain (gain first on the way down).
#define AE_EVERY    16
#define AE_TARGET   150
#define AE_LOW      130
#define AE_HIGH     180
#define AE_CONFIRM  4
#define AE_STEP_UP  268
#define AE_STEP_DN  243
#define PEDESTAL    64
#define EXP_MIN     4
#define EXP_MAX     (2200 - 4)
#define GAIN_MAX    232

static void
ctrl(const char *key, int v)
{
  char buf[24], tmp[8];
  int n = strlen(key), k = 0;

  memmove(buf, key, n);
  do { tmp[k++] = '0' + v % 10; v /= 10; } while(v && k < 7);
  while(k)
    buf[n++] = tmp[--k];
  buf[n++] = '\n';
  if(write(F.fd, buf, n) != n)
    printf("camfeed: cannot set %s\n", key);
}

static void
auto_exposure(uint nf)
{
  static int synced, acc, accn, outside, locked;
  if(!__atomic_load_n(&F.ae, __ATOMIC_ACQUIRE) || F.demo)
    return;
  int ped = camproc_lo < PEDESTAL ? (int)camproc_lo : PEDESTAL;
  int one = (int)camproc_mean - ped;
  acc += one < 1 ? 1 : one;
  accn++;
  if(nf % AE_EVERY)
    return;
  int sig = acc / accn;
  acc = accn = 0;
  if(sig >= AE_LOW && sig <= AE_HIGH){
    outside = 0;
    locked = 1;
    return;
  }
  if(locked && ++outside < AE_CONFIRM)
    return;
  outside = 0;
  int e = F.exposure, g = F.gain;
  int ratio = AE_TARGET * 256 / sig;
  int hi = locked ? AE_STEP_UP : 512, lo = locked ? AE_STEP_DN : 128;
  if(ratio > hi) ratio = hi;
  if(ratio < lo) ratio = lo;
  if(ratio > 256){
    int ne = e * ratio / 256;
    if(ne > EXP_MAX) ne = EXP_MAX;
    if(ne > e)
      e = ne;
    else if(g < GAIN_MAX){
      g = 256 - (256 - g) * 256 / ratio;
      if(g > GAIN_MAX) g = GAIN_MAX;
    }
  } else if(g > 0){
    g = 256 - (256 - g) * 256 / ratio;
    if(g < 0) g = 0;
  } else {
    e = e * ratio / 256;
    if(e < EXP_MIN) e = EXP_MIN;
  }
  if(e == F.exposure && g == F.gain)
    return;
  if(e != F.exposure || !synced)
    ctrl("exposure=", e);
  if(g != F.gain || !synced)
    ctrl("gain=", g);
  synced = 1;
  F.exposure = e;
  F.gain = g;
}

// ------------------------------------------------------- capture thread

struct rowctx {
  uint *dst;
};

static void
put_row(void *arg, int y, const uchar *rgb, int w)
{
  struct rowctx *r = arg;
  if(y >= H)
    return;
  uint *d = r->dst + y * W;
  for(int x = 0; x < w && x < W; x++, rgb += 3)
    d[x] = rgb[0] | (rgb[1] << 8) | (rgb[2] << 16) | 0xff000000u;
}

static void
capture_main(void *arg)
{
  int back = 0, failures = 0;
  (void)arg;

  for(;;){
    if(__atomic_load_n(&F.paused, __ATOMIC_ACQUIRE)){
      usleep(100000);
      continue;
    }
    int n = 0;
    struct cam_frame_hdr vh, *h;
    const uchar *raw;
    if(F.demo){
      demo_frame(F.frame, F.frames);
      h = (struct cam_frame_hdr *)F.frame;
      raw = F.frame + sizeof(*h);
      n = sizeof(*h) + h->data_bytes;
      usleep(40000);            // ~25 fps, like the sensor
    } else if(F.v4l2){
      h = &vh;
      raw = v4l2cap_dqbuf(&F.vcap, h);
      if(raw)
        n = sizeof(*h) + h->data_bytes;
    } else {
      n = read(F.fd, F.frame, CAM_READ_MAX);
      h = (struct cam_frame_hdr *)F.frame;
      raw = F.frame + sizeof(*h);
    }
    if(n < (int)sizeof(*h) || h->magic != CAM_MAGIC ||
       n != (int)(sizeof(*h) + h->data_bytes)){
      // /dev/video0 but no sensor (QEMU, unplugged): show the test feed.
      if(!F.demo && F.frames == 0 && ++failures >= 3){
        printf("camfeed: no frames from /dev/video0, using the demo feed\n");
        F.demo = 1;
      }
      usleep(200000);
      continue;
    }
    uint64 t0 = clock_us();
    struct rowctx rc = { F.pic[back] };
    if(camproc_rgb_raw(h, raw, 1, __atomic_load_n(&F.wb, __ATOMIC_ACQUIRE),
                       put_row, &rc) < 0){
      usleep(200000);
      continue;
    }
    uint64 dt = clock_us() - t0;
    F.convert_us = F.convert_us ? (F.convert_us * 7 + dt) / 8 : dt;
    auto_exposure(F.frames + 1);
    F.pic_seq[back] = h->sequence;
    __atomic_store_n(&F.seq, h->sequence, __ATOMIC_RELEASE);
    __atomic_store_n(&F.latest, back, __ATOMIC_SEQ_CST);
    // Next: neither the newest picture nor the one being read.
    int busy = __atomic_load_n(&F.painting, __ATOMIC_SEQ_CST);
    for(int k = 0; k < 3; k++)
      if(k != back && k != busy){
        back = k;
        break;
      }
    __atomic_store_n(&F.frames, F.frames + 1, __ATOMIC_RELEASE);
  }
}

// ------------------------------------------------------------------ API

int
camfeed_start(int flags)
{
  static thread_t th;

  F.demo = (flags & CAMFEED_DEMO) != 0;
  F.ae = !(flags & CAMFEED_NOAE);
  if(!F.demo && (F.fd = open("/dev/video0", O_RDWR)) < 0)
    F.demo = 1;
  if(!F.demo){
    void *p = mmap(0, CAM_MMAP_BYTES, PROT_READ, MAP_SHARED, F.fd, 0);
    if(p != MAP_FAILED && v4l2cap_start(&F.vcap, F.fd, p) == 0)
      F.v4l2 = 1;
    else if(p != MAP_FAILED)
      munmap(p, CAM_MMAP_BYTES);
  }
  F.exposure = 1600;            // the driver's defaults (imx219_state)
  F.gain = 128;
  F.frame = malloc(CAM_READ_MAX);
  for(int i = 0; i < 3; i++){
    F.pic[i] = malloc(W * H * 4);
    if(!F.pic[i])
      return -1;
    memset(F.pic[i], 0, W * H * 4);
  }
  if(!F.frame)
    return -1;
  printf("camfeed: %s\n", F.demo ? "demo feed (no camera)" :
         F.v4l2 ? "V4L2 zero-copy capture" : "read() capture");
  return thread_create(&th, capture_main, 0) < 0 ? -1 : 0;
}

const unsigned *
camfeed_lock(unsigned *frames)
{
  int i, again;
  do {
    i = __atomic_load_n(&F.latest, __ATOMIC_SEQ_CST);
    __atomic_store_n(&F.painting, i, __ATOMIC_SEQ_CST);
    again = __atomic_load_n(&F.latest, __ATOMIC_SEQ_CST);
  } while(again != i);
  if(frames)
    *frames = __atomic_load_n(&F.frames, __ATOMIC_ACQUIRE);
  return i < 0 ? 0 : F.pic[i];
}

void
camfeed_unlock(void)
{
  __atomic_store_n(&F.painting, -1, __ATOMIC_SEQ_CST);
}

void
camfeed_get_info(struct camfeed_info *in)
{
  uint f = __atomic_load_n(&F.frames, __ATOMIC_ACQUIRE);
  in->source = F.demo ? 3 : f == 0 ? 0 : F.v4l2 ? 1 : 2;
  in->frames = f;
  in->seq = __atomic_load_n(&F.seq, __ATOMIC_ACQUIRE);
  in->exposure = F.exposure;
  in->gain = F.gain;
  in->paused = F.paused;
  in->wb = F.wb;
  in->ae = F.ae;
  in->convert_ms = F.convert_us / 1000.0f;
  in->mean = camproc_mean;
}

void
camfeed_set(int key, int v)
{
  if(key == CAMFEED_PAUSE)
    __atomic_store_n(&F.paused, v, __ATOMIC_RELEASE);
  else if(key == CAMFEED_WB)
    __atomic_store_n(&F.wb, v, __ATOMIC_RELEASE);
  else if(key == CAMFEED_AE)
    __atomic_store_n(&F.ae, v, __ATOMIC_RELEASE);
}
