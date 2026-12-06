#ifndef XV6_DRM_CLIENT_H
#define XV6_DRM_CLIENT_H

// Needs kernel/types.h.
//
// In-kernel KMS client (Linux drm_client_dev / drm_fbdev_generic in
// miniature), ported from rpi3-VideoCore include/kernel/drm_client.h.
// A kernel subsystem -- the win32k window manager -- becomes the DRM master
// of card0 just like a user process holding /dev/dri/card0, so user-space
// KMS and the kernel never fight over scanout.
//
// The client gets the scanout buffers and draws into the one that is not on
// screen, then flips at vblank.  Cursor and overlay planes are optional:
// a backend without them (the S5PV210 FIMD driver today) returns -1 and the
// client draws its cursor itself.

#define DRM_CLIENT_CURSOR_MAX 64

struct drm_client_scanout {
  int width, height;
  int stride;                   // pixels per line
  int rgb;                      // 1: pixel = 0x00BBGGRR, 0: 0x00RRGGBB
  int nbuf;                     // 1 or 2
  uint32 *buf[2];               // kernel addresses of the buffers
  uint64 buf_pa[2];             // physical addresses (for DMA)
  int cached;                   // buf[] is a cacheable alias: clean to PoC
                                // after CPU stores before scanout reads
  int hw_cursor;                // a cursor plane is available
  int front;                    // buffer on screen when acquired
  const char *backend;
};

int  drm_client_acquire(struct drm_client_scanout *out);
void drm_client_release(void);
// Show buffer `index` from the next vblank on; sleeps until it is shown.
int  drm_client_flip(int index);
// Cursor plane: argb w x h pixels 0xAARRGGBB, w, h <= DRM_CLIENT_CURSOR_MAX.
int  drm_client_cursor_set(const uint32 *argb, int w, int h, int hotx,
                           int hoty);
int  drm_client_cursor_move(int x, int y, int visible);
// Overlay plane (video); -1 when the backend has none.
int  drm_client_overlay_buffer(int w, int h, uint32 **kva);
int  drm_client_overlay_set(int idx, int w, int h, int x, int y,
                            int visible, int commit);

#endif
