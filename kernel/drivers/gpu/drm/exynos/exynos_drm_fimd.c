// S5PV210 FIMD KMS driver (after Linux drivers/gpu/drm/exynos/
// exynos_drm_fimd.c, which also drives "samsung,s5pv210-fimd").
//
// The pipe is FIMD window 0 -> RGB parallel panel.  s3c-fb.c has already
// programmed the panel timings, window 0 (XRGB8888) and the pixel clock and
// owns /dev/fb0 and the text console; this driver sits on top of it, the
// way vc4-kms sits on bcm2708_fb on the Raspberry Pi:
//   - two scanout slots in the board's reserved frame-buffer memory, each
//     on a 1 MiB boundary so user space can mmap() them (ARM32 maps device
//     memory in 1 MiB sections); slot 0 is the buffer fbcon draws on
//   - a page flip writes window 0's buffer start/end registers
//     (VIDW00ADD0B0/ADD1B0), which the FIMD shadows until the next VSYNC
//   - vblank is the FIMD frame interrupt (VIDINTCON0 INTFRMEN, FRAMESEL0 =
//     VSYNC) on the VSYNC interrupt line (VIC2 bit 1 = IRQ 65), pending bit
//     VIDINTCON1 INTFRMPND; without that line, or if it never fires, the
//     generic core emulates vblank from the timer
//   - cursor plane = FIMD window 4: a small ARGB buffer (alpha per pixel)
//     blended over window 0 at a register-set position, so moving the
//     pointer is a few register writes and no pixels (Linux exynos uses a
//     window as its cursor plane the same way).  Not on the QEMU stand-in,
//     whose "registers" are RAM: win32k draws a software cursor there.
// Mode = the panel's fixed timing; connector = DPI (parallel RGB).
//
// Registers per the S5PV210 user's manual, "Display Controller".
#include "kernel/types.h"
#include "kernel/aarch64.h"
#include "kernel/param.h"
#include "kernel/spinlock.h"
#include "kernel/defs.h"
#include "kernel/device.h"
#include "kernel/module.h"
#include "kernel/mmap.h"
#include "kernel/drm_simple_kms.h"
#include "kernel/drm_client.h"
#include "kernel/arch/arm/irq.h"
#include "kernel/drivers/video/fbdev/s3c-fb.h"

#define VIDINTCON0             0x130
#define VIDINTCON1             0x134
#define VIDINTCON0_INT_ENABLE  (1U << 0)
#define VIDINTCON0_INT_FRAME   (1U << 12)
#define VIDINTCON0_FRAMESEL0_MASK  (3U << 15)
#define VIDINTCON0_FRAMESEL0_VSYNC (1U << 15)
#define VIDINTCON1_INT_FRAME   (1U << 1)

// Window 4 (the cursor plane).  Offsets as in Linux regs-fb-v4.h.
#define SHADOWCON              0x034
#define SHADOWCON_CH4          (1U << 4)    // window 4 DMA channel enable
#define SHADOWCON_PROTECT4     (1U << 14)   // hold window 4's shadow regs
#define WINCON4                0x030
#define WINCON_ENWIN           (1U << 0)
#define WINCON_ALPHA_SEL       (1U << 1)    // with BLD_PIX: pixel alpha
#define WINCON_BPP_A888        (0xDU << 2)  // unpacked A1/A4-R8-G8-B8
#define WINCON_BLD_PIX         (1U << 6)    // per-pixel blending
#define WINCON_BURST4          (2U << 9)    // 4-word bursts: width % 4 px
#define VIDOSD4A               0x080        // left/top    [21:11] / [10:0]
#define VIDOSD4B               0x084        // right/bottom, inclusive
#define VIDOSD4C               0x088        // ALPHA0 RGB [23:12], ALPHA1 [11:0]
#define VIDW04ADD0B0           0x0C0
#define VIDW04ADD1B0           0x0F0
#define VIDW04ADD2             0x110        // OFFSIZE [25:13], PAGEWIDTH [12:0]
#define W4KEYCON0              0x158        // colour key: off
#define W4KEYCON1              0x15C
#define WIN4MAP                0x190        // colour map: off
#define BLENDCON               0x260
#define BLENDCON_8BIT_ALPHA    (1U << 0)

// The cursor image sits CUR_MARGIN transparent columns into a fixed
// CUR_BUF_W x CUR_BUF_H buffer, so the window can always be a multiple of
// four pixels wide (4-word bursts) even when it is clipped at the right
// screen edge: the extra columns come from the transparent margin.
#define CUR_MARGIN 4
#define CUR_BUF_W  (DRM_CLIENT_CURSOR_MAX + 2 * CUR_MARGIN)
#define CUR_BUF_H  DRM_CLIENT_CURSOR_MAX

struct fimd_kms {
  const struct s3c_fb_hw *hw;
  struct drm_simple_display disp;
  uint32 frame_bytes;
  int scanout_slot;
  int spurious;                 // VSYNC IRQs without INTFRMPND
  // Cursor plane, window 4.
  int has_cursor;
  uint32 cur_pa;                // CUR_BUF_W x CUR_BUF_H ARGB, non-cacheable
  uint32 *cur;
  int cur_w, cur_h, cur_hx, cur_hy;
  int cur_on;
};

static struct fimd_kms fimd;

#define FREG(o) (*(volatile uint32*)(fimd.hw->regs + (o)))

static int
fimd_set_scanout(struct drm_simple_display *d, int slot)
{
  if(slot < 0 || slot >= d->nbuf)
    return -1;
  if(s3c_fb_set_scanout((uint32)d->buf_pa[slot]) < 0)
    return -1;
  fimd.scanout_slot = slot;
  return 0;
}

static int
fimd_cursor_set(struct drm_simple_display *d, const uint32 *argb, int w,
                int h, int hotx, int hoty)
{
  (void)d;
  if(!fimd.has_cursor || w <= 0 || h <= 0 || w > DRM_CLIENT_CURSOR_MAX ||
     h > CUR_BUF_H)
    return -1;
  memset(fimd.cur, 0, CUR_BUF_W * CUR_BUF_H * 4);
  for(int r = 0; r < h; r++)
    for(int c = 0; c < w; c++)
      fimd.cur[r * CUR_BUF_W + CUR_MARGIN + c] = argb[r * w + c];
  fimd.cur_w = w;
  fimd.cur_h = h;
  fimd.cur_hx = hotx;
  fimd.cur_hy = hoty;
  return 0;
}

static void
fimd_cursor_off(void)
{
  FREG(WINCON4) &= ~WINCON_ENWIN;
  FREG(SHADOWCON) &= ~SHADOWCON_CH4;
  fimd.cur_on = 0;
}

// Window 4 = the visible part of the cursor image, clipped to the screen
// (the FIMD cannot place a window partly off screen).  The position and
// address registers are shadowed: the move shows from the next frame on,
// and SHADOWCON's protect bit keeps a half-written set from latching.
static int
fimd_cursor_move(struct drm_simple_display *d, int x, int y, int visible)
{
  if(!fimd.has_cursor)
    return -1;
  int W = d->width, H = d->height;
  int sx = x - fimd.cur_hx, sy = y - fimd.cur_hy;
  int L = sx > 0 ? sx : 0, T = sy > 0 ? sy : 0;
  int R = sx + fimd.cur_w < W ? sx + fimd.cur_w : W;
  int B = sy + fimd.cur_h < H ? sy + fimd.cur_h : H;
  if(!visible || fimd.cur_w == 0 || R <= L || B <= T){
    if(fimd.cur_on)
      fimd_cursor_off();
    return 0;
  }
  int vw = (R - L + 3) & ~3;
  if(L + vw <= W)
    R = L + vw;                 // widen into the margin on the right
  else
    L = R - vw;                 // at the right edge: widen to the left
  uint32 start = fimd.cur_pa +
                 ((T - sy) * CUR_BUF_W + CUR_MARGIN + (L - sx)) * 4;
  FREG(SHADOWCON) |= SHADOWCON_PROTECT4;
  FREG(VIDOSD4A) = ((uint32)L << 11) | (uint32)T;
  FREG(VIDOSD4B) = ((uint32)(R - 1) << 11) | (uint32)(B - 1);
  FREG(VIDW04ADD0B0) = start;
  FREG(VIDW04ADD1B0) = start + CUR_BUF_W * 4 * (B - T);
  FREG(VIDW04ADD2) = ((uint32)(CUR_BUF_W - vw) * 4 << 13) | (uint32)vw * 4;
  if(!fimd.cur_on){
    FREG(SHADOWCON) |= SHADOWCON_CH4;
    FREG(WINCON4) |= WINCON_ENWIN;
    fimd.cur_on = 1;
  }
  FREG(SHADOWCON) &= ~SHADOWCON_PROTECT4;
  return 0;
}

// Window 4 off, ARGB with per-pixel alpha, no colour key or map.  The
// cursor buffer goes after the last scanout slot in the reserved memory.
static void
fimd_cursor_init(const struct s3c_fb_hw *hw, struct drm_simple_display *d)
{
  uint64 end = d->buf_pa[d->nbuf - 1] + fimd.frame_bytes;
  uint32 pa = (uint32)((end + PGSIZE - 1) & ~(uint64)(PGSIZE - 1));

  fimd.has_cursor = 0;
  if(hw->emulated)
    return;                     // QEMU shows window 0 only
  if((uint64)pa + CUR_BUF_W * CUR_BUF_H * 4 > (uint64)hw->fb_pa + hw->fb_size){
    printf("exynos-drm: no room for the cursor plane, software cursor\n");
    return;
  }
  fimd.cur_pa = pa;
  fimd.cur = (uint32*)(uintptr)pa;     // identity, non-cacheable
  memset(fimd.cur, 0, CUR_BUF_W * CUR_BUF_H * 4);
  fimd_cursor_off();
  FREG(WINCON4) = WINCON_BPP_A888 | WINCON_BLD_PIX | WINCON_ALPHA_SEL |
                  WINCON_BURST4;
  // ALPHA0 0 (transparent), ALPHA1 0xf/0xf/0xf: opaque where the 1-bit
  // alpha mode reads A = 1; per-pixel 8-bit alpha (BLENDCON) otherwise.
  FREG(VIDOSD4C) = 0xFFF;
  FREG(W4KEYCON0) = 0;
  FREG(W4KEYCON1) = 0;
  FREG(WIN4MAP) = 0;
  FREG(BLENDCON) |= BLENDCON_8BIT_ALPHA;
  fimd.has_cursor = 1;
}

static const struct drm_simple_display_funcs fimd_funcs = {
  .set_scanout = fimd_set_scanout,
  .cursor_set = fimd_cursor_set,
  .cursor_move = fimd_cursor_move,
};

static const struct drm_simple_display_funcs fimd_funcs_nocursor = {
  .set_scanout = fimd_set_scanout,
};

static void
fimd_irq(int irq, void *data)
{
  uint32 pend = FREG(VIDINTCON1);

  (void)data;
  if(pend & VIDINTCON1_INT_FRAME){
    FREG(VIDINTCON1) = VIDINTCON1_INT_FRAME;    // write 1 to clear
    fimd.spurious = 0;
    drm_simple_handle_vblank(&fimd.disp);
    return;
  }
  // Untested on the board: if this line fires without the frame pending
  // bit (wrong line or pending register), stop it before it becomes an
  // interrupt storm and let the core use timer vblank.
  if(++fimd.spurious >= 16){
    FREG(VIDINTCON0) &= ~(VIDINTCON0_INT_ENABLE | VIDINTCON0_INT_FRAME);
    free_irq(irq, &fimd);
    drm_simple_vblank_use_timer(&fimd.disp);
    printf("exynos-drm: IRQ %d fires without INTFRMPND (VIDINTCON1 %x), "
           "timer vblank instead\n", irq, pend);
  }
}

static void
put_uint(char **p, uint v)
{
  char tmp[12];
  int n = 0;

  do { tmp[n++] = '0' + v % 10; v /= 10; } while(v);
  while(n)
    *(*p)++ = tmp[--n];
}

static void
fimd_fill_mode(struct drm_mode_modeinfo *m, const struct s3c_fb_panel *p,
               uint32 pclk)
{
  memset(m, 0, sizeof(*m));
  m->hdisplay = p->xres;
  m->hsync_start = p->xres + p->hfp;
  m->hsync_end = m->hsync_start + p->hsw;
  m->htotal = m->hsync_end + p->hbp;
  m->vdisplay = p->yres;
  m->vsync_start = p->yres + p->vfp;
  m->vsync_end = m->vsync_start + p->vsw;
  m->vtotal = m->vsync_end + p->vbp;
  m->clock = pclk / 1000;
  m->vrefresh = pclk ? pclk / ((uint32)m->htotal * m->vtotal) : p->hz;
  if(m->vrefresh == 0)
    m->vrefresh = p->hz ? p->hz : 60;
  char *s = m->name;
  put_uint(&s, p->xres);
  *s++ = 'x';
  put_uint(&s, p->yres);
  *s = 0;
}

static void
fimd_kms_init(void)
{
  const struct s3c_fb_hw *hw = s3c_fb_get_hw();
  struct drm_simple_display *d = &fimd.disp;

  if(hw == 0){
    printf("exynos-drm: no FIMD (s3c-fb not probed), no /dev/dri/card0\n");
    return;
  }
  fimd.hw = hw;
  const struct s3c_fb_panel *p = hw->panel;
  fimd.frame_bytes = p->xres * p->yres * 4;
  uint64 span = ((uint64)fimd.frame_bytes + MMAP_ALIGN - 1) & ~(MMAP_ALIGN - 1);
  if(hw->fb_pa & (MMAP_ALIGN - 1) || span > hw->fb_size){
    printf("exynos-drm: frame buffer %x+%x cannot hold a 1 MiB aligned %dx%d slot\n",
           hw->fb_pa, hw->fb_size, p->xres, p->yres);
    return;
  }

  memset(d, 0, sizeof(*d));
  d->name = "exynos";
  d->desc = "S5PV210 FIMD window 0 KMS";
  d->backend = "S5PV210 FIMD";
  d->width = p->xres;
  d->height = p->yres;
  d->pitch = p->xres * 4;       // VIDW00ADD2: OFFSIZE 0, PAGEWIDTH xres*4
  d->bpp = 32;                  // WINCON0 BPPMODE_F 0xB: XRGB8888
  d->buf_span = span;
  d->nbuf = span + fimd.frame_bytes <= hw->fb_size ? 2 : 1;
  for(int i = 0; i < d->nbuf; i++){
    d->buf_pa[i] = hw->fb_pa + i * span;
    d->buf_kva[i] = (uint32*)(uintptr)d->buf_pa[i];  // identity, non-cacheable
  }
  d->cached = 0;
  d->connector_type = DRM_MODE_CONNECTOR_DPI;
  fimd_fill_mode(&d->mode, p, hw->pclk);
  fimd_cursor_init(hw, d);
  d->funcs = fimd.has_cursor ? &fimd_funcs : &fimd_funcs_nocursor;
  d->priv = &fimd;

  // Frame interrupt at the start of VSYNC: the shadowed address registers
  // are latched then, so the woken flip knows its buffer is on screen.
  d->has_vblank_irq = 0;
  if(hw->irq >= 0){
    FREG(VIDINTCON1) = VIDINTCON1_INT_FRAME;   // drop a stale pending bit
    if(request_irq(hw->irq, fimd_irq, &fimd) == 0){
      uint32 v = FREG(VIDINTCON0);
      v &= ~VIDINTCON0_FRAMESEL0_MASK;
      v |= VIDINTCON0_INT_ENABLE | VIDINTCON0_INT_FRAME |
           VIDINTCON0_FRAMESEL0_VSYNC;
      FREG(VIDINTCON0) = v;
      d->has_vblank_irq = 1;
    } else
      printf("exynos-drm: cannot get IRQ %d, timer vblank\n", hw->irq);
  }

  if(drm_simple_display_register(d) < 0){
    printf("exynos-drm: cannot register /dev/dri/card0\n");
    if(d->has_vblank_irq){
      FREG(VIDINTCON0) &= ~(VIDINTCON0_INT_ENABLE | VIDINTCON0_INT_FRAME);
      free_irq(hw->irq, &fimd);
    }
    return;
  }
  if(fimd.has_cursor)
    printf("exynos-drm: cursor plane = FIMD window 4, buffer %x\n",
           fimd.cur_pa);
  printf("exynos-drm: FIMD %s, slots at %x%s%x, mode %s clock %d kHz "
         "(h %d/%d/%d/%d v %d/%d/%d/%d)\n", p->name,
         (uint)d->buf_pa[0], d->nbuf > 1 ? " and " : "",
         d->nbuf > 1 ? (uint)d->buf_pa[1] : 0, d->mode.name, d->mode.clock,
         d->mode.hdisplay, d->mode.hsync_start, d->mode.hsync_end,
         d->mode.htotal, d->mode.vdisplay, d->mode.vsync_start,
         d->mode.vsync_end, d->mode.vtotal);
}

// After s3c-fb (device order 1) has probed the FIMD.
module_init_ord("exynos-drm-fimd", fimd_kms_init, 20);
