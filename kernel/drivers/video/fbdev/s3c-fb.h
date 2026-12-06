#ifndef XV6_S3C_FB_H
#define XV6_S3C_FB_H
// Platform data for the S5PV210 FIMD driver (Linux s3c_fb_platdata):
// the board file supplies the panel timings and the pin setup.
struct s3c_fb_panel {
  const char *name;
  uint32 xres, yres, hz;
  uint32 hfp, hbp, hsw, vfp, vbp, vsw;
  int ivclk, ihsync, ivsync, ivden;  // VIDCON1 polarity bits
};
struct s3c_fb_platdata {
  const struct s3c_fb_panel *panel;
  void (*setup_gpio)(void);          // LCD pins and DISPLAY_CONTROL
};
// What the FIMD KMS driver (kernel/drivers/gpu/drm/exynos/exynos_drm_fimd.c)
// needs from the probed controller: s3c-fb owns the hardware setup (timings,
// window 0, fbdev, fbcon); KMS only moves window 0's buffer address and
// uses the frame interrupt, like vc4-kms on top of bcm2708_fb on the Pi.
struct s3c_fb_hw {
  uintptr regs;                      // FIMD registers (kernel address)
  int irq;                           // VSYNC line, -1 if the board has none
  const struct s3c_fb_panel *panel;
  uint32 fb_pa, fb_size;             // reserved scan-out memory
  uint32 pclk;                       // pixel clock in Hz
  int emulated;                      // QEMU stand-in: the "registers" are
                                     // plain RAM, only window 0 is shown
};
const struct s3c_fb_hw *s3c_fb_get_hw(void);
// Window 0 scans out from pa (frame of xres*yres*4 bytes) from the next
// frame on: the address registers are shadowed until VSYNC.
int s3c_fb_set_scanout(uint32 pa);
#endif
