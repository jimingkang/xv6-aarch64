// camdrm: the CSI camera full screen through DRM/KMS (/dev/dri/card0).
//
//   camdrm [-d] [-h] [-w] [-n frames]
//     -d  synthetic moving colour bars instead of the camera (also used
//         automatically when /dev/video0 is missing or delivers nothing)
//     -h  half-size demosaic (320x240) shown 2x: about 4x less CPU work
//     -w  turn the gray-world white balance off
//     -n  stop after this many frames (default: run until killed)
//
// The pipeline, one frame:
//
//   read(/dev/video0, &hdr, sizeof hdr)   header-only dequeue: hdr.reserved
//                                         names the DMA slot this fd now holds
//   camera_dma + slot * CAM_SLOT_BYTES    the RAW10 frame, read in place
//                                         through the read-only mmap (no copy)
//   camproc_rgb_raw() -> put_row()        demosaic, white balance, gamma;
//                                         rows land as XRGB8888 in the back
//                                         buffer (GEM dumb buffer, mmap)
//   DRM_IOCTL_MODE_PAGE_FLIP              returns after the vblank that made
//                                         it the front buffer; the other one
//                                         is now off screen and safe to draw
//   next read()                           gives the previous slot back to
//                                         the Unicam receiver
//
// The HVS cannot scan Bayer RAW10, so the CPU conversion is the one copy
// left; see doc/readme/readme_video_framework.md section 4.4.  card0 has a
// single master: while win32k has windows open it holds card0 and camdrm
// cannot start.

#include <uapi/types.h>
#include <uapi/stat.h>
#include <uapi/camera.h>
#include "user/user.h"
#include <fcntl.h>
#include <sys/mman.h>
#include <uapi/drm.h>
#include "user/camproc.h"

struct drmbuf {
  struct drm_mode_create_dumb dumb;
  struct drm_mode_fb_cmd fb;
  uint32 *pixels;
};

struct rowctx {
  uint32 *dst;
  int stride, w, h;             // back buffer, in pixels
  int ox, oy;                   // where the picture's top-left lands
  int scale;                    // 1, or 2 for the half-size demosaic
};

static uchar demo_buf[CAM_READ_MAX];

// Moving colour bars as packed SRGGB10 RAW10, like a real sensor frame
// (same generator as camview's demo mode).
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

// One demosaiced row (packed R,G,B) into the back buffer as XRGB8888, the
// format both the native HVS plane and the firmware fallback scan.
static void
put_row(void *arg, int y, const uchar *rgb, int w)
{
  struct rowctx *c = arg;

  for(int sy = 0; sy < c->scale; sy++){
    int dy = c->oy + y * c->scale + sy;
    if(dy < 0 || dy >= c->h)
      continue;
    uint32 *d = c->dst + dy * c->stride;
    const uchar *p = rgb;
    for(int x = 0; x < w; x++, p += 3){
      uint32 px = ((uint32)p[0] << 16) | ((uint32)p[1] << 8) | p[2];
      for(int sx = 0; sx < c->scale; sx++){
        int dx = c->ox + x * c->scale + sx;
        if(dx >= 0 && dx < c->w)
          d[dx] = px;
      }
    }
  }
}

static int
make_buffer(int fd, struct drm_mode_modeinfo *mode, struct drmbuf *b)
{
  struct drm_mode_map_dumb map;

  memset(b, 0, sizeof(*b));
  b->dumb.width = mode->hdisplay;
  b->dumb.height = mode->vdisplay;
  b->dumb.bpp = 32;
  if(ioctl(fd, DRM_IOCTL_MODE_CREATE_DUMB, &b->dumb) < 0)
    return -1;
  memset(&map, 0, sizeof(map));
  map.handle = b->dumb.handle;
  if(ioctl(fd, DRM_IOCTL_MODE_MAP_DUMB, &map) < 0)
    return -1;
  b->pixels = mmap(0, b->dumb.size, PROT_READ | PROT_WRITE,
                   MAP_SHARED, fd, map.offset);
  if(b->pixels == MAP_FAILED)
    return -1;
  memset(b->pixels, 0, b->dumb.size);           // black borders
  memset(&b->fb, 0, sizeof(b->fb));
  b->fb.width = b->dumb.width;
  b->fb.height = b->dumb.height;
  b->fb.pitch = b->dumb.pitch;
  b->fb.bpp = 32;
  b->fb.depth = 24;
  b->fb.handle = b->dumb.handle;
  return ioctl(fd, DRM_IOCTL_MODE_ADDFB, &b->fb);
}

// Header-only dequeue of the next camera frame.  Returns the RAW10 pixels
// inside the mmap'ed DMA slot, or 0 on failure.
static const uchar *
next_frame(int fd, const uchar *dma, struct cam_frame_hdr *hdr)
{
  int n = read(fd, hdr, sizeof(*hdr));

  if(n != sizeof(*hdr) || hdr->magic != CAM_MAGIC ||
     hdr->reserved >= CAM_BUFFER_COUNT || hdr->data_bytes > CAM_SLOT_BYTES)
    return 0;
  return dma + hdr->reserved * CAM_SLOT_BYTES;
}

static void
usage(void)
{
  printf("usage: camdrm [-d] [-h] [-w] [-n frames]\n");
  exit(1);
}

int
main(int argc, char **argv)
{
  struct drm_mode_card_res res;
  struct drm_mode_get_connector conn;
  struct drmbuf buf[2];
  int demo = 0, half = 0, wb = 1, limit = 0;
  int card, cam = -1, failures = 0;
  const uchar *dma = 0;

  for(int i = 1; i < argc; i++){
    if(strcmp(argv[i], "-d") == 0)
      demo = 1;
    else if(strcmp(argv[i], "-h") == 0)
      half = 1;
    else if(strcmp(argv[i], "-w") == 0)
      wb = 0;
    else if(strcmp(argv[i], "-n") == 0 && i + 1 < argc)
      limit = atoi(argv[++i]);
    else
      usage();
  }

  // Display first: if win32k (or another program) is master, say so before
  // the camera starts streaming for nothing.
  if((card = open("/dev/dri/card0", O_RDWR)) < 0){
    printf("camdrm: cannot open /dev/dri/card0 "
           "(close all windows first: win32k holds it)\n");
    exit(1);
  }
  memset(&res, 0, sizeof(res));
  memset(&conn, 0, sizeof(conn));
  if(ioctl(card, DRM_IOCTL_MODE_GETRESOURCES, &res) < 0){
    printf("camdrm: cannot query DRM resources\n");
    exit(1);
  }
  conn.connector_id = res.connector_id;
  if(ioctl(card, DRM_IOCTL_MODE_GETCONNECTOR, &conn) < 0 ||
     conn.connection != DRM_MODE_CONNECTED){
    printf("camdrm: connector is not available\n");
    exit(1);
  }
  for(int i = 0; i < 2; i++){
    if(make_buffer(card, &conn.mode, &buf[i]) < 0){
      printf("camdrm: cannot create scanout buffer %d\n", i);
      exit(1);
    }
  }

  if(!demo){
    if((cam = open("/dev/video0", O_RDWR)) < 0){
      printf("camdrm: no /dev/video0, showing the demo feed\n");
      demo = 1;
    } else {
      void *p = mmap(0, CAM_MMAP_BYTES, PROT_READ, MAP_SHARED, cam, 0);
      if(p == MAP_FAILED){
        printf("camdrm: camera DMA mmap failed, showing the demo feed\n");
        close(cam);
        cam = -1;
        demo = 1;
      } else {
        dma = p;
      }
    }
  }
  printf("camdrm: %s, %s %dx%d, %s demosaic\n", demo ? "demo" : "camera",
         conn.mode.name, conn.mode.hdisplay, conn.mode.vdisplay,
         half ? "half-size" : "full-size");

  int back = 0;
  uint frames = 0, window = 0;
  uint64 t_conv = 0, t_flip = 0, t_cap = 0, t_start = clock_us();
  for(;;){
    struct cam_frame_hdr hdr;
    const uchar *raw;
    uint64 t0 = clock_us();

    if(demo){
      demo_frame(demo_buf, frames);
      hdr = *(struct cam_frame_hdr *)demo_buf;
      raw = demo_buf + sizeof(hdr);
    } else if((raw = next_frame(cam, dma, &hdr)) == 0){
      if(frames == 0 && ++failures >= 3){
        printf("camdrm: the camera delivers no frames, "
               "showing the demo feed\n");
        demo = 1;
      }
      sleep(1);
      continue;
    }
    uint64 t1 = clock_us();

    struct rowctx rc;
    int scale = half ? 2 : 1;
    int pw = (half ? hdr.width / 2 : hdr.width) * scale;
    int ph = (half ? hdr.height / 2 : hdr.height) * scale;
    rc.dst = buf[back].pixels;
    rc.stride = buf[back].dumb.pitch / 4;
    rc.w = buf[back].dumb.width;
    rc.h = buf[back].dumb.height;
    rc.ox = (rc.w - pw) / 2;            // centred; a larger frame is cropped
    rc.oy = (rc.h - ph) / 2;
    rc.scale = scale;
    if(camproc_rgb_raw(&hdr, raw, half, wb, put_row, &rc) < 0){
      printf("camdrm: cannot convert frame %d (format %d)\n",
             hdr.sequence, hdr.format);
      break;
    }
    uint64 t2 = clock_us();

    struct drm_mode_crtc_page_flip flip;
    memset(&flip, 0, sizeof(flip));
    flip.crtc_id = res.crtc_id;
    flip.fb_id = buf[back].fb.fb_id;
    flip.flags = DRM_MODE_PAGE_FLIP_EVENT;
    if(ioctl(card, DRM_IOCTL_MODE_PAGE_FLIP, &flip) < 0){
      printf("camdrm: page flip failed\n");
      break;
    }
    uint64 t3 = clock_us();
    back ^= 1;                  // the old front buffer is off screen now

    t_cap += t1 - t0;
    t_conv += t2 - t1;
    t_flip += t3 - t2;
    frames++;
    window++;
    if(t3 - t_start >= 2000000ULL){
      uint64 us = t3 - t_start;
      printf("camdrm: %d fps (x10), capture %d ms, convert %d ms, "
             "flip %d ms per frame, vblank %d\n",
             (int)(window * 10000000ULL / us),
             (int)(t_cap / window / 1000), (int)(t_conv / window / 1000),
             (int)(t_flip / window / 1000), flip.sequence);
      window = 0;
      t_cap = t_conv = t_flip = 0;
      t_start = t3;
    }
    if(limit > 0 && (int)frames >= limit)
      break;
  }

  // Closing the camera returns the held slot; closing card0 puts scanout
  // back on buffer 0 and releases the DRM master.
  if(cam >= 0){
    munmap((void *)dma, CAM_MMAP_BYTES);
    close(cam);
  }
  for(int i = 0; i < 2; i++)
    munmap(buf[i].pixels, buf[i].dumb.size);
  close(card);
  printf("camdrm: %d frames\n", frames);
  exit(0);
}
