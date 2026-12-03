// camview: the CSI camera in a window.
//
//   camview [-d] [-m] -d: synthetic moving test frames instead of the camera
//                     (also used automatically when /dev/video0 is missing)
//                     -m: no auto exposure (keep the sensor's exposure/gain)
//
// A windowed program on the kernel window manager (win32k):
//
//   capture thread   read(/dev/video0) -> RAW10 frame
//                    camproc_rgb_raw()  -> demosaic, white balance, level,
//                                          gamma (shared with camshot)
//                    rows -> COLORREF picture (two, alternating)
//                    PostMessage(WM_FDREADY) -> this process's kernel queue
//   window thread    WM_FDREADY: invalidate the picture
//                    WM_PAINT: SetDIBitsToDevice() -> the kernel copies the
//                    bitmap into the window's surface (GDI in the kernel),
//                    EndPaint composes it onto the screen
//
// So the camera never touches the frame buffer: the picture is just window
// content, and can be dragged, covered and minimized like any other.

#include <uapi/types.h>
#include <uapi/stat.h>
#include <uapi/camera.h>
#include "user/user.h"
#include <fcntl.h>
#include "user/winapp.h"
#include "user/camproc.h"

#define IMG_W   320             // half-size demosaic of a 640x480 frame
#define IMG_H   240
#define BAR_H   30
#define ID_PAUSE 1
#define ID_WB    2
#define ID_STAT  3
#define WM_CAMDEMO (WM_USER + 1)  // capture thread fell back to demo frames

struct cam {
  HWND hwnd;
  int demo;
  int fd;
  uchar *frame;                 // one RAW10 capture
  COLORREF *pic[3];             // decoded pictures (triple buffered)
  int latest;                   // index of the newest complete picture, -1
  int painting;                 // index WM_PAINT is copying from, -1
  int paused, wb;
  int pending;                  // a WM_FDREADY is queued
  uint frames;
  int ae;                       // auto exposure on (off with -m)
  int exposure, gain;           // last values sent to the sensor
};

static struct cam cam;

// ---------------------------------------------------------------------------
// Synthetic RAW10 source: moving colour bars over a vertical gradient,
// mosaiced as RGGB and packed like the Unicam output.

static void
demo_frame(uchar *buf, int frame_no)
{
  struct cam_frame_hdr *h = (struct cam_frame_hdr *)buf;
  int w = 640, ht = 480, bpl = w * 10 / 8;
  static const int bars[8][3] = {
    { 1023, 1023, 1023 }, { 1023, 1023, 0 }, { 0, 1023, 1023 },
    { 0, 1023, 0 }, { 1023, 0, 1023 }, { 1023, 0, 0 }, { 0, 0, 1023 },
    { 160, 160, 160 },
  };

  memset(h, 0, sizeof(*h));
  h->magic = CAM_MAGIC;
  h->width = w;
  h->height = ht;
  h->bytesperline = bpl;
  h->format = CAM_FMT_SRGGB10P;
  h->data_bytes = bpl * ht;
  h->sequence = frame_no;
  uchar *raw = buf + sizeof(*h);
  for(int y = 0; y < ht; y++){
    uchar *s = raw + y * bpl;
    int shade = 400 + (y * 600) / ht;
    for(int x = 0; x < w; x += 4, s += 5){
      uchar lo = 0;
      for(int i = 0; i < 4; i++){
        int xx = x + i;
        const int *c = bars[((xx + frame_no * 8) / 80) % 8];
        int ch = (xx & 1) + 2 * (y & 1);
        int v = ch == 0 ? c[0] : ch == 3 ? c[2] : c[1];
        v = 16 + v * shade / 1000;
        if(v > 1023)
          v = 1023;
        s[i] = v >> 2;
        lo |= (v & 3) << (2 * i);
      }
      s[4] = lo;
    }
  }
}

// ---------------------------------------------------------------------------
// Capture thread.

struct rowctx {
  COLORREF *dst;
  int w;
};

static void
put_row(void *arg, int y, const uchar *rgb, int w)
{
  struct rowctx *r = arg;
  if(y >= IMG_H)
    return;
  COLORREF *d = r->dst + y * r->w;
  for(int x = 0; x < w && x < r->w; x++, rgb += 3)
    d[x] = RGB(rgb[0], rgb[1], rgb[2]);
}

// ---------------------------------------------------------------------------
// Auto exposure.  The IMX219 has none of its own and the driver starts at a
// fixed 1600 lines and 2x gain, which indoors gives a mean of ~20/255: the
// level stretch then amplified column noise into stripes.  Every AE_EVERY
// frames, steer the mean green above black toward AE_TARGET (10-bit, ~21%
// of full scale): exposure lines first (up to the frame length), then
// analogue gain; on the way down, gain first.  Written through /dev/video0
// ("exposure=N", "gain=N"), which applies them while streaming.

#define AE_EVERY    4           // frames between adjustments (lets it settle)
#define AE_TARGET   200         // 10-bit above black: ~21% of 959
#define AE_LOW      160         // dead band, so the picture does not pump
#define AE_HIGH     250
// Damping (a hand waved in front of the lens made AE hunt: mean 85 -> 2x
// up, hand gone -> 329 -> down, brightness pumping for a second or two).
// The mean is averaged over the AE_EVERY frames between evaluations; once
// AE has reached the band, it must be left on AE_CONFIRM evaluations in a
// row before anything changes, and a step is at most +25% / -20%.
#define AE_CONFIRM  2
#define AE_STEP_UP  320         // 1.25 x 256
#define AE_STEP_DN  205         // 0.80 x 256
#define PEDESTAL    48          // IMX219 black 64 minus camproc's BLACK 16
#define EXP_MIN     4
#define EXP_MAX     (1763 - 4)  // VTS_640x480 - 4
#define GAIN_MAX    232         // 256 / (256 - 232) = 10.7x

static void
cam_ctrl(struct cam *c, const char *key, int v)
{
  char buf[24], tmp[8];
  int n = strlen(key), k = 0;

  memmove(buf, key, n);
  do { tmp[k++] = '0' + v % 10; v /= 10; } while(v && k < 7);
  while(k)
    buf[n++] = tmp[--k];
  buf[n++] = '\n';
  if(write(c->fd, buf, n) != n)
    printf("camview: cannot set %s\n", key);
}

static void
auto_exposure(struct cam *c, uint nf)
{
  static int changes, synced, acc, accn, outside, locked;
  if(!c->ae || c->demo)
    return;
  int ped = camproc_lo < PEDESTAL ? (int)camproc_lo : PEDESTAL;
  int one = (int)camproc_mean - ped;
  acc += one < 1 ? 1 : one;
  accn++;
  if(nf % AE_EVERY)
    return;
  int sig = acc / accn;
  acc = accn = 0;
  if(!synced && changes == 0 && nf == AE_EVERY)
    printf("camview: AE on: mean %d (10-bit, black level %d removed), "
           "band %d..%d -> %s; exposure %d gain %d; damped: %d-frame mean, "
           "%d evaluations to confirm, step +25%%/-20%% once locked\n", sig,
           ped, AE_LOW, AE_HIGH,
           sig >= AE_LOW && sig <= AE_HIGH ? "keep" : "adjust", c->exposure,
           c->gain, AE_EVERY, AE_CONFIRM);
  if(sig >= AE_LOW && sig <= AE_HIGH){
    outside = 0;
    if(!locked && changes)
      printf("camview: AE locked at frame %d: mean %d, exposure %d gain %d\n",
             nf, sig, c->exposure, c->gain);
    locked = 1;
    return;
  }
  if(locked && ++outside < AE_CONFIRM)
    return;                     // a passing hand: wait for it to persist
  outside = 0;
  int e = c->exposure, g = c->gain;
  // Wanted change, in 1/256: up to 2x / 0.5x while first converging, then
  // at most +25% / -20% per step.
  int ratio = AE_TARGET * 256 / sig;
  int hi = locked ? AE_STEP_UP : 512, lo = locked ? AE_STEP_DN : 128;
  if(ratio > hi) ratio = hi;
  if(ratio < lo) ratio = lo;
  if(ratio > 256){
    if(e < EXP_MAX){
      e = e * ratio / 256;
      if(e > EXP_MAX) e = EXP_MAX;
    } else if(g < GAIN_MAX){
      // gain = 256 / (256 - code): scaling the gain by ratio divides
      // (256 - code) by it.
      g = 256 - (256 - g) * 256 / ratio;
      if(g > GAIN_MAX) g = GAIN_MAX;
    }
  } else {
    if(g > 0){
      g = 256 - (256 - g) * 256 / ratio;
      if(g < 0) g = 0;
    } else {
      e = e * ratio / 256;
      if(e < EXP_MIN) e = EXP_MIN;
    }
  }
  if(e == c->exposure && g == c->gain)
    return;                     // already at a limit
  if(e != c->exposure || !synced)
    cam_ctrl(c, "exposure=", e);
  if(g != c->gain || !synced)
    cam_ctrl(c, "gain=", g);
  synced = 1;
  if(++changes <= 20 || changes % 50 == 0)
    printf("camview: AE frame %d mean %d -> exposure %d gain %d\n", nf, sig,
           e, g);
  c->exposure = e;
  c->gain = g;
}

static void
capture_main(void *arg)
{
  struct cam *c = arg;
  int back = 0, failures = 0;

  for(;;){
    if(__atomic_load_n(&c->paused, __ATOMIC_ACQUIRE)){
      usleep(100000);
      continue;
    }
    int n;
    if(c->demo){
      demo_frame(c->frame, c->frames);
      n = sizeof(struct cam_frame_hdr) +
          ((struct cam_frame_hdr *)c->frame)->data_bytes;
      usleep(40000);            // ~25 fps, like a camera would deliver
    } else {
      n = read(c->fd, c->frame, CAM_READ_MAX);
    }
    struct cam_frame_hdr *h = (struct cam_frame_hdr *)c->frame;
    if(n < (int)sizeof(*h) || h->magic != CAM_MAGIC ||
       n != (int)(sizeof(*h) + h->data_bytes)){
      static int bad;
      if(++bad <= 5 || bad % 60 == 0)
        printf("camview: bad read #%d: n=%d magic=%x data=%d\n", bad, n,
               n >= (int)sizeof(*h) ? h->magic : 0,
               n >= (int)sizeof(*h) ? (int)h->data_bytes : 0);
      // /dev/video0 exists but no sensor answered (QEMU, unplugged
      // camera): fall back to the test feed rather than stay black.
      if(!c->demo && c->frames == 0 && ++failures >= 3){
        c->demo = 1;
        PostMessage(c->hwnd, WM_CAMDEMO, 0, 0);
      }
      usleep(200000);
      continue;
    }
    struct rowctx rc = { c->pic[back], IMG_W };
    if(camproc_rgb_raw(h, c->frame + sizeof(*h), 1,
                       __atomic_load_n(&c->wb, __ATOMIC_ACQUIRE),
                       put_row, &rc) < 0){
      usleep(200000);
      continue;
    }
    auto_exposure(c, c->frames + 1);
    // Diagnostics: first 5 frames, then every 60th.  Mean of the raw
    // bytes (8 MSBs) and of the decoded picture tell a black sensor from
    // a display problem.
    uint nf = c->frames + 1;
    if(nf <= 5 || nf % 60 == 0){
      const uchar *raw = c->frame + sizeof(*h);
      uint64 rs = 0, ps = 0;
      int cnt = 0;
      for(uint o = 0; o + 5 <= h->data_bytes; o += 5 * 97, cnt++)
        rs += raw[o];
      for(int k = 0; k < IMG_W * IMG_H; k += 101){
        COLORREF v = c->pic[back][k];
        ps += (v & 0xff) + ((v >> 8) & 0xff) + ((v >> 16) & 0xff);
      }
      printf("camview: frame %d seq %d %dx%d fmt %d bytes %d raw-mean %d "
             "rgb-mean %d up %d\n", nf, h->sequence, h->width, h->height,
             h->format, h->data_bytes, cnt ? (int)(rs / cnt) : -1,
             (int)(ps / 3 / ((IMG_W * IMG_H + 100) / 101)), uptime());
      printf("camview:   black %d white %d gain r %d b %d (/256)\n",
             camproc_lo, camproc_hi, camproc_gain_r, camproc_gain_b);
    }
    __atomic_store_n(&c->latest, back, __ATOMIC_SEQ_CST);
    // Next picture goes into a buffer that is neither the newest one nor
    // the one WM_PAINT is copying from.  With only two buffers, a paint of
    // picture i that overlapped the end of the next frame was overwritten
    // under the copy: the window showed two frames split by a horizontal
    // line, visible only when the scene moves.
    int busy = __atomic_load_n(&c->painting, __ATOMIC_SEQ_CST);
    for(int k = 0; k < 3; k++)
      if(k != back && k != busy){
        back = k;
        break;
      }
    // Only this thread writes frames and sets pending, so plain atomic
    // loads and stores suffice (no read-modify-write helpers needed).
    __atomic_store_n(&c->frames, c->frames + 1, __ATOMIC_RELEASE);
    // One wake-up at a time: if the window has not caught up, the next
    // paint simply shows the newest picture.
    if(!__atomic_load_n(&c->pending, __ATOMIC_ACQUIRE)){
      __atomic_store_n(&c->pending, 1, __ATOMIC_RELEASE);
      PostMessage(c->hwnd, WM_FDREADY, 0, 0);
    }
  }
}

// ---------------------------------------------------------------------------
// The window.

static LRESULT
CamProc(HWND w, uint msg, WPARAM wp, LPARAM lp)
{
  switch(msg){
  case WM_CREATE:
    CreateWindow("BUTTON", "Pause", WS_CHILD | WS_VISIBLE, 4, IMG_H + 3,
                 64, 24, w, ID_PAUSE, 0);
    CreateWindow("BUTTON", "WB on", WS_CHILD | WS_VISIBLE, 72, IMG_H + 3,
                 64, 24, w, ID_WB, 0);
    CreateWindow("STATIC", "", WS_CHILD | WS_VISIBLE, 144, IMG_H + 7,
                 IMG_W - 148, 18, w, ID_STAT, 0);
    SetTimer(w, 1, 1000);
    return 0;
  case WM_CAMDEMO:
    SetWindowText(w, "Camera (demo: no sensor)");
    return 0;
  case WM_FDREADY: {
    __atomic_store_n(&cam.pending, 0, __ATOMIC_RELEASE);
    RECT pic = { 0, 0, IMG_W, IMG_H };
    InvalidateRect(w, &pic, 0);
    return 0;
  }
  case WM_TIMER: {
    static uint last;
    uint now = __atomic_load_n(&cam.frames, __ATOMIC_ACQUIRE);
    char s[80];
    strcpy(s, cam.demo ? "demo  " : "OV5647  ");
    itoa_(s + strlen(s), now - last);
    strcpy(s + strlen(s), " fps");
    if(cam.paused)
      strcpy(s + strlen(s), "  (paused)");
    last = now;
    SetWindowText(GetDlgItem(w, ID_STAT), s);
    return 0;
  }
  case WM_COMMAND:
    if(LOWORD(wp) == ID_PAUSE){
      int p = !cam.paused;
      __atomic_store_n(&cam.paused, p, __ATOMIC_RELEASE);
      SetWindowText(GetDlgItem(w, ID_PAUSE), p ? "Resume" : "Pause");
    } else if(LOWORD(wp) == ID_WB){
      int v = !cam.wb;
      __atomic_store_n(&cam.wb, v, __ATOMIC_RELEASE);
      SetWindowText(GetDlgItem(w, ID_WB), v ? "WB on" : "WB off");
    }
    return 0;
  case WM_PAINT: {
    PAINTSTRUCT ps;
    HDC dc = BeginPaint(w, &ps);
    // Claim the newest picture; re-check so the capture thread, which
    // reads painting after publishing latest, cannot pick it to overwrite.
    int i, again;
    do {
      i = __atomic_load_n(&cam.latest, __ATOMIC_SEQ_CST);
      __atomic_store_n(&cam.painting, i, __ATOMIC_SEQ_CST);
      again = __atomic_load_n(&cam.latest, __ATOMIC_SEQ_CST);
    } while(again != i);
    RECT pic = { 0, 0, IMG_W, IMG_H };
    if(i < 0){
      FillRect(dc, &pic, RGB(0, 0, 0));
      SetTextColor(dc, CLR_HILIGHT);
      DrawText(dc, "waiting for the camera...", -1, &pic, DT_CENTER);
    } else {
      SetDIBitsToDevice(dc, 0, 0, IMG_W, IMG_H, cam.pic[i]);
    }
    __atomic_store_n(&cam.painting, -1, __ATOMIC_SEQ_CST);
    RECT line = { 0, IMG_H, IMG_W, IMG_H + 1 };
    FillRect(dc, &line, CLR_SHADOW);
    EndPaint(w, &ps);
    return 0;
  }
  case WM_DESTROY:
    PostQuitMessage(0);         // exit() also stops the capture thread
    return 0;
  }
  return DefWindowProc(w, msg, wp, lp);
}

int
main(int argc, char **argv)
{
  thread_t th;

  cam.latest = -1;
  cam.painting = -1;
  cam.wb = 1;
  cam.fd = -1;
  cam.ae = 1;
  for(int i = 1; i < argc; i++){
    if(strcmp(argv[i], "-d") == 0)
      cam.demo = 1;             // synthetic feed
    else if(strcmp(argv[i], "-m") == 0)
      cam.ae = 0;               // manual exposure: leave the sensor as set
  }
  if(!cam.demo && (cam.fd = open("/dev/video0", O_RDWR)) < 0)
    cam.demo = 1;               // no camera here (QEMU): show the test feed
  // Assume the driver's defaults (imx219_state); the first AE step writes
  // both values, so AE and the sensor agree even after an earlier run.
  cam.exposure = 1600;
  cam.gain = 128;
  cam.frame = malloc(CAM_READ_MAX);
  cam.pic[0] = malloc(IMG_W * IMG_H * sizeof(COLORREF));
  cam.pic[1] = malloc(IMG_W * IMG_H * sizeof(COLORREF));
  cam.pic[2] = malloc(IMG_W * IMG_H * sizeof(COLORREF));
  if(!cam.frame || !cam.pic[0] || !cam.pic[1] || !cam.pic[2]){
    printf("camview: out of memory\n");
    exit(1);
  }
  memset(cam.pic[0], 0, IMG_W * IMG_H * sizeof(COLORREF));
  memset(cam.pic[1], 0, IMG_W * IMG_H * sizeof(COLORREF));
  memset(cam.pic[2], 0, IMG_W * IMG_H * sizeof(COLORREF));

  if(WinInit() < 0)
    exit(1);
  WNDCLASS wc = { "CamView", CamProc, CLR_FACE, 0 };
  RegisterClass(&wc);
  cam.hwnd = CreateWindow("CamView", cam.demo ? "Camera (demo)" : "Camera",
                          WS_OVERLAPPEDWINDOW | WS_VISIBLE, CW_USEDEFAULT,
                          CW_USEDEFAULT, IMG_W + 2 * 3,
                          IMG_H + BAR_H + 18 + 2 * 3, 0, 0, 0);
  if(!cam.hwnd)
    exit(1);
  // Capture starts once the window has its kernel handle (PostMessage).
  if(thread_create(&th, capture_main, &cam) < 0){
    printf("camview: cannot start the capture thread\n");
    exit(1);
  }
  run_message_loop();
  exit(0);
}
