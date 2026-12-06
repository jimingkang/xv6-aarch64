// S5PV210 FIMD (display controller) driver, after Linux s3c-fb: one 32 bpp
// window (XRGB8888) scanned out of a frame buffer in DRAM, with a text
// console on top (fbcon.c).
//
// Resources from the board file:
//   [0] MEM  FIMD registers (0xF8000000)
//   [1] MEM  frame buffer, physically contiguous, outside the page
//            allocator, mapped privileged non-cacheable
//   [2] IRQ  optional: the VSYNC line, used by the FIMD KMS driver
//            (kernel/drivers/gpu/drm/exynos/exynos_drm_fimd.c)
// driver_data: struct s3c_fb_platdata (panel timings, pin setup).
// Registers follow the S5PV210 user's manual, "Display Controller".
#include "kernel/types.h"
#include "kernel/aarch64.h"
#include "kernel/param.h"
#include "kernel/spinlock.h"
#include "kernel/defs.h"
#include "kernel/device.h"
#include "kernel/module.h"
#include "kernel/clk.h"
#include "s3c-fb.h"
#include "fbcon.h"
#include "fbdev.h"

static struct fb_info s3c_fb_info = { .id = "s3c-fb", .bpp = 32, .has_fbcon = 1 };

#define VIDCON0 0x000
#define VIDCON1 0x004
#define VIDTCON0 0x010
#define VIDTCON1 0x014
#define VIDTCON2 0x018
#define WINCON0 0x020
#define SHADOWCON 0x034
#define VIDOSD0A 0x040
#define VIDOSD0B 0x044
#define VIDOSD0C 0x048
#define VIDW00ADD0B0 0x0A0
#define VIDW00ADD1B0 0x0D0
#define VIDW00ADD2 0x100
static uintptr regs;
static uint32 scanout_pa;
static uint32 scanout_bytes;
static struct s3c_fb_hw hw = { .irq = -1 };
static int probed;
#define REG(o) (*(volatile uint32*)(regs + (o)))

// Without the clock driver (QEMU stand-in build) the rate is unknown.
uint clk_get_rate(const char *name) __attribute__((weak));

const struct s3c_fb_hw *
s3c_fb_get_hw(void)
{
  return probed ? &hw : 0;
}

int
s3c_fb_set_scanout(uint32 pa)
{
  if(!probed || pa < hw.fb_pa || pa + scanout_bytes > hw.fb_pa + hw.fb_size)
    return -1;
  REG(VIDW00ADD0B0) = pa;
  REG(VIDW00ADD1B0) = pa + scanout_bytes;
  REG(SHADOWCON) |= 1;     // latch at the next frame boundary
  return 0;
}

static int
s3c_fb_pan(struct fb_info *info, uint32 yoffset)
{
  uint32 off = yoffset * info->line_length;
  if(off + scanout_bytes > info->size)
    return -1;
  if(s3c_fb_set_scanout(scanout_pa + off) < 0)
    return -1;
  info->yoffset = yoffset;
  info->screen = (uint32*)(uintptr)(scanout_pa + off);
  return 0;
}

static void
color_bars(uint32 *fb, const struct s3c_fb_panel *p)
{
  static const uint32 bar[8] = {0xffffff,0xffff00,0x00ffff,0x00ff00,0xff00ff,0xff0000,0x0000ff,0x000000};
  uint32 w = p->xres/8;
  for(uint32 y = 0; y < p->yres; y++)
    for(uint32 x = 0; x < p->xres; x++)
      fb[y*p->xres + x] = bar[x/w < 8 ? x/w : 7];
}

static int
s3c_fb_probe(struct device *dev)
{
  struct s3c_fb_platdata *pd = dev->driver_data;
  const struct s3c_fb_panel *p = pd->panel;
  regs = (uintptr)dev->resource[0].start;
  uint32 fbpa = (uint32)dev->resource[1].start;
  uint32 fbsize = p->xres*p->yres*4;
  if(fbsize > dev->resource[1].end - dev->resource[1].start + 1){
    printf("s3c-fb: %s frame buffer does not fit\n", p->name);
    return -1;
  }
  if(pd->setup_gpio)
    pd->setup_gpio();

  // Pixel clock: HCLK_DSYS / (CLKVAL+1), at most what the panel needs.
  uint32 hclk = clk_get_rate ? clk_get_rate("hclk_dsys") : 0;
  if(hclk == 0) hclk = 166750000;
  uint32 htot = p->xres+p->hfp+p->hbp+p->hsw, vtot = p->yres+p->vfp+p->vbp+p->vsw;
  uint32 want = htot*vtot*p->hz;
  uint32 clkval = (hclk+want-1)/want - 1;
  if(clkval > 255) clkval = 255;

  REG(VIDCON0) = 0;                             // off while programming
  REG(VIDCON1) = (p->ivclk<<7)|(p->ihsync<<6)|(p->ivsync<<5)|(p->ivden<<4);
  REG(VIDTCON0) = ((p->vbp-1)<<16)|((p->vfp-1)<<8)|(p->vsw-1);
  REG(VIDTCON1) = ((p->hbp-1)<<16)|((p->hfp-1)<<8)|(p->hsw-1);
  REG(VIDTCON2) = ((p->yres-1)<<11)|(p->xres-1);
  REG(WINCON0) = (0xBU<<2);                     // BPPMODE_F: XRGB8888
  REG(VIDOSD0A) = 0;
  REG(VIDOSD0B) = ((p->xres-1)<<11)|(p->yres-1);
  REG(VIDOSD0C) = p->xres*p->yres;              // window size in words
  REG(VIDW00ADD0B0) = fbpa;
  REG(VIDW00ADD1B0) = fbpa + fbsize;
  REG(VIDW00ADD2) = p->xres*4;                  // OFFSIZE 0, PAGEWIDTH bytes
  REG(SHADOWCON) |= 1;                          // window 0 channel on
  REG(WINCON0) |= 1;                            // ENWIN_F
  REG(VIDCON0) = (clkval<<6)|(1<<4)|3;          // CLKVAL, divided, ENVID(_F)

  uint32 *fb = (uint32*)(uintptr)fbpa;
  color_bars(fb, p);
  uint32 pclk = hclk/(clkval+1);
  printf("s3c-fb: %s %dx%d, pixel clock %d Hz (%d Hz refresh), fb %x\n",
         p->name, p->xres, p->yres, pclk, pclk/(htot*vtot), fbpa);
  for(volatile uint32 i = 0; i < 20000000; i++) ;   // show the bars a moment
  fbcon_register(fb, p->xres, p->yres);
  s3c_fb_info.phys = fbpa;
  s3c_fb_info.size = dev->resource[1].end - dev->resource[1].start + 1;
  s3c_fb_info.screen = fb;
  s3c_fb_info.xres = p->xres;
  s3c_fb_info.yres = p->yres;
  s3c_fb_info.line_length = p->xres*4;
  scanout_pa = fbpa;
  scanout_bytes = fbsize;
  s3c_fb_info.pan_display = s3c_fb_pan;
  hw.regs = regs;
  hw.panel = p;
  hw.fb_pa = fbpa;
  hw.fb_size = s3c_fb_info.size;
  hw.pclk = pclk;
  hw.emulated = dev->resource[0].name &&
                strncmp(dev->resource[0].name, "fimd-ram", 9) == 0;
  for(int r = 0; r < dev->nresource; r++)
    if(dev->resource[r].type == IORESOURCE_IRQ)
      hw.irq = (int)dev->resource[r].start;
  probed = 1;
  return register_framebuffer(&s3c_fb_info);
}

static struct device_driver s3c_fb_driver = { .name = "s3c-fb", .bus = &platform_bus, .probe = s3c_fb_probe };
static void s3c_fb_init(void) { platform_driver_register(&s3c_fb_driver); }
module_init_ord("s3c-fb", s3c_fb_init, 1);
