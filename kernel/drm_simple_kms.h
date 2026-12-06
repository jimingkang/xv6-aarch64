#ifndef XV6_DRM_SIMPLE_KMS_H
#define XV6_DRM_SIMPLE_KMS_H

// Platform-independent single-pipe KMS (Linux drm_simple_kms_helper +
// drm_vblank in miniature).  Needs kernel/types.h.
//
// One fixed mode, one CRTC, one encoder, one connector and up to two
// scanout buffers that the display driver reserved at probe time.  The
// object model, ioctls, mmap, DRM master and the in-kernel client
// (drm_client.h) live here; this is the part of rpi3-VideoCore's
// vc4_firmware_kms.c that does not touch VideoCore.  A display driver
// fills a struct drm_simple_display and supplies set_scanout(); vblank
// comes from its interrupt (drm_simple_handle_vblank) or, without one,
// from a timer at the mode's refresh rate.
#include "kernel/drm_drv.h"

struct drm_simple_display;

struct drm_simple_display_funcs {
  // Latch buffer `slot` for scanout from the next frame on.  Must not
  // sleep; the core then waits for the vblank that makes it visible.
  int (*set_scanout)(struct drm_simple_display *d, int slot);
  // Optional cursor plane (both or neither).  cursor_set loads a w x h
  // 0xAARRGGBB image (w, h <= DRM_CLIENT_CURSOR_MAX) with hot spot
  // hotx,hoty; cursor_move puts the hot spot at screen x,y, or hides the
  // plane.  Register writes only: they must not sleep.
  int (*cursor_set)(struct drm_simple_display *d, const uint32 *argb,
                    int w, int h, int hotx, int hoty);
  int (*cursor_move)(struct drm_simple_display *d, int x, int y,
                     int visible);
};

struct drm_simple_display {
  // Filled by the display driver before drm_simple_display_register().
  const char *name;                 // DRM driver name ("exynos")
  const char *desc;
  const char *backend;              // drm_client_scanout.backend
  uint32 width, height, pitch, bpp; // bpp 32: XRGB8888 (0x00RRGGBB)
  int nbuf;                         // 1 or 2
  uint64 buf_pa[DRM_MAX_GEM_OBJECTS];
  uint32 *buf_kva[DRM_MAX_GEM_OBJECTS];
  uint64 buf_span;                  // bytes per slot, MMAP_ALIGN multiple
  int cached;                       // buf_kva is a cacheable alias
  uint32 connector_type;            // DRM_MODE_CONNECTOR_*
  struct drm_mode_modeinfo mode;
  int has_vblank_irq;               // 0: timer-emulated vblank
  const struct drm_simple_display_funcs *funcs;
  void *priv;
};

int  drm_simple_display_register(struct drm_simple_display *d);
// From the display driver's vblank (frame start) interrupt.
void drm_simple_handle_vblank(struct drm_simple_display *d);
// The driver found its vblank interrupt dead: switch to the timer.
void drm_simple_vblank_use_timer(struct drm_simple_display *d);
uint64 drm_simple_vblank_count(void);
// 100 Hz, from the ARM32 timer tick: emulated vblank and wait timeouts.
void drm_vblank_timer_tick(void);

#endif
