#ifndef XV6_DRM_CLIENT_H
#define XV6_DRM_CLIENT_H

#include <kernel/types.h>

// In-kernel KMS client (Linux drm_client_dev / drm_fbdev_generic in
// miniature).  A kernel subsystem -- the win32k window manager -- becomes
// the DRM master of card0 just like a user process holding /dev/dri/card0,
// so user-space KMS and the kernel never fight over scanout.
//
// The client gets both scanout buffers and draws into the one that is not
// on screen, then flips at vblank: tear-free double buffering on either
// backend (native HVS display lists, or the firmware virtual offset).
// Planes beyond the primary one are exposed as a hardware cursor.

#define DRM_CLIENT_CURSOR_MAX 64

struct drm_client_scanout {
  int width, height;
  int stride;                   // pixels per line
  int rgb;                      // 1: pixel = 0x00BBGGRR, 0: 0x00RRGGBB
  int nbuf;                     // 2
  uint32 *buf[2];               // kernel addresses of the two buffers
  uint64 buf_pa[2];             // ARM physical addresses (for DMA)
  int cached;                   // buf[] is a cacheable alias: clean to PoC
                                // after CPU stores before the HVS reads
  int hw_cursor;                // a cursor plane is available
  int front;                    // buffer on screen when acquired
  const char *backend;
};

int  drm_client_acquire(struct drm_client_scanout *out);
void drm_client_release(void);
// Show buffer `index` from the next vblank on; sleeps until it is shown.
int  drm_client_flip(int index);
// Cursor plane.  argb: w x h pixels 0xAARRGGBB, premultiplied alpha,
// w, h <= DRM_CLIENT_CURSOR_MAX.  Moves take effect at the next frame and
// never touch the scanout buffers.
int  drm_client_cursor_set(const uint32 *argb, int w, int h, int hotx,
                           int hoty);
int  drm_client_cursor_move(int x, int y, int visible);
// Overlay plane above the primary and below the cursor, for one window's
// video (camview): w x h pixels COLORREF (0x00BBGGRR), opaque.
// overlay_buffer: a buffer the HVS no longer reads (may sleep a frame or
// two); returns its index, -1 when there is no overlay plane.
// overlay_set: idx >= 0 shows that buffer (filled by the caller) at x,y
// from the next frame on; idx < 0 only moves / shows / hides it, and with
// commit = 0 waits for the next drm_client_flip so the change lands in the
// same frame as the new primary picture.
int  drm_client_overlay_buffer(int w, int h, uint32 **kva);
int  drm_client_overlay_set(int idx, int w, int h, int x, int y,
                            int visible, int commit);

#endif
