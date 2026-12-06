// drmtest: smoke test for /dev/dri/card0 (ported from rpi3-VideoCore
// user/drmtest.c; same xv6 DRM ABI, kernel/drm.h).  Creates the two
// scanout GEM objects, draws complete frames off-screen, modesets the CRTC
// to the first one, then flips at vertical blank.  No libdrm needed.
//   drmtest          query, modeset, 8 flips, checks, restore, PASS
//   drmtest -k N     also leave the colour bars on screen N seconds before
//                    closing (to look at the panel, or dump the picture
//                    from QEMU's memory)
#include "kernel/types.h"
#include "kernel/fcntl.h"
#include "kernel/mman.h"
#include "kernel/drm.h"
#include "user/user.h"

struct test_buffer {
  struct drm_mode_create_dumb dumb;
  struct drm_mode_fb_cmd fb;
  uint32 *pixels;
};

static void
fail(char *why)
{
  printf("drmtest: FAIL %s\n", why);
  exit(1);
}

// Frame 0: gradient; frame 1: eight colour bars over a grey ramp.
static uint32
pattern(struct test_buffer *b, int which, uint32 x, uint32 y)
{
  static const uint32 bar[8] = {0xffffff, 0xffff00, 0x00ffff, 0x00ff00,
                                0xff00ff, 0xff0000, 0x0000ff, 0x000000};
  uint32 w = b->dumb.width, h = b->dumb.height;

  if(which == 0){
    uint32 r = 24, g = y * 255 / h, blue = x * 255 / w;
    return (r << 16) | (g << 8) | blue;     // XRGB8888
  }
  if(y < h * 3 / 4)
    return bar[x * 8 / w];
  uint32 v = x * 255 / w;
  return (v << 16) | (v << 8) | v;
}

static void
paint(struct test_buffer *b, int which)
{
  uint32 stride = b->dumb.pitch / sizeof(uint32);

  for(uint32 y = 0; y < b->dumb.height; y++)
    for(uint32 x = 0; x < b->dumb.width; x++)
      b->pixels[y * stride + x] = pattern(b, which, x, y);
}

static int
check(struct test_buffer *b, int which)
{
  uint32 stride = b->dumb.pitch / sizeof(uint32);

  for(uint32 y = 0; y < b->dumb.height; y += 7)
    for(uint32 x = 0; x < b->dumb.width; x += 5)
      if(b->pixels[y * stride + x] != pattern(b, which, x, y))
        return -1;
  return 0;
}

static int
make_buffer(int fd, struct drm_mode_modeinfo *mode, struct test_buffer *b)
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
  b->pixels = mmap(0, (uint)b->dumb.size, PROT_READ | PROT_WRITE,
                   MAP_SHARED, fd, (uint)map.offset);
  if(b->pixels == MAP_FAILED)
    return -1;
  memset(&b->fb, 0, sizeof(b->fb));
  b->fb.width = b->dumb.width;
  b->fb.height = b->dumb.height;
  b->fb.pitch = b->dumb.pitch;
  b->fb.bpp = 32;
  b->fb.depth = 24;
  b->fb.handle = b->dumb.handle;
  return ioctl(fd, DRM_IOCTL_MODE_ADDFB, &b->fb);
}

int
main(int argc, char **argv)
{
  struct drm_version version;
  struct drm_mode_card_res res;
  struct drm_mode_get_connector connector;
  struct drm_mode_crtc crtc;
  struct test_buffer buffer[2];
  int fd, hold = 0;

  if(argc >= 3 && strcmp(argv[1], "-k") == 0)
    hold = atoi(argv[2]);
  if((fd = open("/dev/dri/card0", O_RDWR)) < 0)
    fail("cannot open /dev/dri/card0");
  if(open("/dev/dri/card0", O_RDWR) >= 0)
    fail("second DRM master accepted");
  memset(&version, 0, sizeof(version));
  memset(&res, 0, sizeof(res));
  if(ioctl(fd, DRM_IOCTL_VERSION, &version) < 0 ||
     ioctl(fd, DRM_IOCTL_MODE_GETRESOURCES, &res) < 0)
    fail("cannot query DRM resources");
  if(ioctl(fd, 0x64ff, &res) != -1)
    fail("unknown ioctl accepted");
  memset(&connector, 0, sizeof(connector));
  connector.connector_id = res.connector_id;
  if(ioctl(fd, DRM_IOCTL_MODE_GETCONNECTOR, &connector) < 0 ||
     connector.connection != DRM_MODE_CONNECTED)
    fail("connector is not available");
  struct drm_mode_modeinfo *m = &connector.mode;
  printf("drmtest: %s \"%s\", crtc %d connector %d type %d, mode %s "
         "%d kHz %d Hz (h %d %d %d %d, v %d %d %d %d)\n",
         version.name, version.desc, res.crtc_id, connector.connector_id,
         connector.connector_type, m->name, m->clock, m->vrefresh,
         m->hdisplay, m->hsync_start, m->hsync_end, m->htotal,
         m->vdisplay, m->vsync_start, m->vsync_end, m->vtotal);
  if(m->hdisplay != res.max_width || m->vdisplay != res.max_height)
    fail("mode and resources disagree");

  for(int i = 0; i < 2; i++){
    if(make_buffer(fd, m, &buffer[i]) < 0){
      printf("drmtest: cannot create buffer %d\n", i);
      exit(1);
    }
    paint(&buffer[i], i);
    if(check(&buffer[i], i) < 0)
      fail("pixels do not read back");
  }
  printf("drmtest: 2 dumb buffers %dx%d pitch %d, %d bytes each, fb %d and %d\n",
         buffer[0].dumb.width, buffer[0].dumb.height, buffer[0].dumb.pitch,
         (int)buffer[0].dumb.size, buffer[0].fb.fb_id, buffer[1].fb.fb_id);
  if(buffer[0].pixels == buffer[1].pixels)
    fail("both buffers mapped at the same address");
  {
    struct drm_mode_fb_cmd bad = buffer[0].fb;
    bad.pitch += 4;
    if(ioctl(fd, DRM_IOCTL_MODE_ADDFB, &bad) != -1)
      fail("ADDFB with a wrong pitch accepted");
  }

  // Modeset: the CRTC's one mode with framebuffer 0.
  memset(&crtc, 0, sizeof(crtc));
  crtc.crtc_id = res.crtc_id;
  crtc.fb_id = buffer[0].fb.fb_id;
  crtc.mode_valid = 1;
  crtc.mode = *m;
  if(ioctl(fd, DRM_IOCTL_MODE_SETCRTC, &crtc) < 0)
    fail("SETCRTC");
  crtc.mode.hdisplay++;
  if(ioctl(fd, DRM_IOCTL_MODE_SETCRTC, &crtc) != -1)
    fail("SETCRTC with a foreign mode accepted");
  memset(&crtc, 0, sizeof(crtc));
  crtc.crtc_id = res.crtc_id;
  if(ioctl(fd, DRM_IOCTL_MODE_GETCRTC, &crtc) < 0 ||
     crtc.fb_id != buffer[0].fb.fb_id || !crtc.mode_valid)
    fail("GETCRTC after SETCRTC");
  printf("drmtest: modeset %s, crtc %d shows fb %d\n", crtc.mode.name,
         crtc.crtc_id, crtc.fb_id);
  if(ioctl(fd, DRM_IOCTL_MODE_RMFB, &buffer[0].fb.fb_id) != -1)
    fail("RMFB of the framebuffer on screen accepted");

  uint32 last = 0;
  for(int frame = 1; frame <= 8; frame++){
    struct drm_mode_crtc_page_flip flip;
    int i = frame & 1;

    memset(&flip, 0, sizeof(flip));
    flip.crtc_id = res.crtc_id;
    flip.fb_id = buffer[i].fb.fb_id;
    flip.flags = DRM_MODE_PAGE_FLIP_EVENT;
    if(ioctl(fd, DRM_IOCTL_MODE_PAGE_FLIP, &flip) < 0){
      printf("drmtest: page flip %d failed\n", frame);
      exit(1);
    }
    if(frame > 1 && flip.sequence <= last)
      fail("vblank sequence did not advance");
    last = flip.sequence;
    printf("drmtest: displayed fb=%d sequence=%d\n", flip.fb_id,
           flip.sequence);
  }
  {
    struct drm_wait_vblank v1, v2;
    if(ioctl(fd, DRM_IOCTL_WAIT_VBLANK, &v1) < 0 ||
       ioctl(fd, DRM_IOCTL_WAIT_VBLANK, &v2) < 0 || v2.sequence <= v1.sequence)
      fail("WAIT_VBLANK");
    printf("drmtest: vblank %d -> %d in %d us\n", (int)v1.sequence,
           (int)v2.sequence, (int)(v2.timestamp_us - v1.timestamp_us));
  }
  if(check(&buffer[0], 0) < 0 || check(&buffer[1], 1) < 0)
    fail("pixels changed while flipping");
  if(hold > 0){
    struct drm_mode_crtc_page_flip flip;
    memset(&flip, 0, sizeof(flip));
    flip.crtc_id = res.crtc_id;
    flip.fb_id = buffer[1].fb.fb_id;
    if(ioctl(fd, DRM_IOCTL_MODE_PAGE_FLIP, &flip) < 0)
      fail("page flip to the colour bars");
    printf("drmtest: holding the colour bars (fb %d) for %d s\n",
           buffer[1].fb.fb_id, hold);
    sleep_ticks(hold * 10);   // xv6 ticks are 10 Hz
  }

  // close() puts scanout slot zero (the console) back and drops master.
  for(int i = 0; i < 2; i++)
    munmap(buffer[i].pixels, (uint)buffer[i].dumb.size);
  close(fd);
  if((fd = open("/dev/dri/card0", O_RDWR)) < 0)
    fail("card0 not free after close");
  close(fd);
  printf("drmtest: OK\n");
  exit(0);
}
