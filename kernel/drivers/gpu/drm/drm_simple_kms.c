// Platform-independent single-pipe KMS: DRM object model, userspace ABI,
// DRM master, vblank and the in-kernel client (kernel/drm_client.h).
//
// This is the generic half of rpi3-VideoCore's vc4_firmware_kms.c
// (GEM dumb objects on fixed scanout slots, ADDFB/RMFB, PAGE_FLIP,
// WAIT_VBLANK, one master, drm_client_*), with the VC4 backends (HVS
// display lists, firmware mailbox, vpu-boot, V3D) left out.  A display
// driver (exynos_drm_fimd.c on the S5PV210) describes its scanout memory in
// a struct drm_simple_display and supplies set_scanout().
//
// Additions over rpi3-VideoCore: DRM_IOCTL_MODE_SETCRTC (legacy modeset of
// the one fixed mode), and vblank emulated from the 100 Hz timer tick when
// the display has no working vblank interrupt (QEMU stand-in, or a FIMD
// whose frame interrupt never arrives).
#include "kernel/types.h"
#include "kernel/param.h"
#include "kernel/aarch64.h"
#include "kernel/spinlock.h"
#include "kernel/sleeplock.h"
#include "kernel/fs.h"
#include "kernel/file.h"
#include "kernel/proc.h"
#include "kernel/defs.h"
#include "kernel/device.h"
#include "kernel/mmap.h"
#include "kernel/drm_simple_kms.h"
#include "kernel/drm_client.h"

#define KMS_CRTC_ID       1U
#define KMS_CONNECTOR_ID  2U
#define KMS_ENCODER_ID    3U
#define KMS_FB_ID_BASE    0x100U
#define VBLANK_TIMEOUT    10        // timer ticks (100 Hz): 100 ms
#define VBLANK_DEAD_AFTER 3         // consecutive IRQ timeouts -> timer

uint64 arm32_counter(void);
uint   arm32_counter_hz(void);
void   fbcon_pause(int pause) __attribute__((weak));

struct simple_kms {
  struct spinlock lock;             // master, current_fb, kclient
  // Serializes commits (set_scanout + vblank wait) and scanout state.
  struct sleeplock commit_lock;
  struct drm_device drm;
  struct drm_simple_display *disp;
  struct drm_file *master;
  struct drm_file user_file;        // the one user master's state
  uint32 current_fb;
  int kclient;
  // vblank
  struct spinlock vbl_lock;
  uint64 vbl_count;
  uint64 vbl_ticks;                 // 100 Hz ticks, for timeouts
  int vbl_timer;                    // emulate vblank from the tick
  uint64 vbl_next;                  // emulation: counter value of next frame
  int vbl_waiters;
  int vbl_timeouts;
};

static struct simple_kms kms;
// Stand-in drm_file that marks the kernel client as master.
static struct drm_file kclient_file;

// ---------------------------------------------------------------------------
// vblank

uint64
drm_simple_vblank_count(void)
{
  uint64 c;

  acquire(&kms.vbl_lock);
  c = kms.vbl_count;
  release(&kms.vbl_lock);
  return c;
}

void
drm_simple_handle_vblank(struct drm_simple_display *d)
{
  (void)d;
  acquire(&kms.vbl_lock);
  kms.vbl_count++;
  kms.vbl_timeouts = 0;
  wakeup(&kms.vbl_count);
  release(&kms.vbl_lock);
}

void
drm_simple_vblank_use_timer(struct drm_simple_display *d)
{
  acquire(&kms.vbl_lock);
  if(!kms.vbl_timer){
    kms.vbl_timer = 1;
    kms.vbl_next = 0;
  }
  release(&kms.vbl_lock);
  if(d)
    d->has_vblank_irq = 0;
}

void
drm_vblank_timer_tick(void)
{
  if(kms.disp == 0)
    return;
  acquire(&kms.vbl_lock);
  kms.vbl_ticks++;
  if(kms.vbl_timer){
    uint hz = arm32_counter_hz();
    uint refresh = kms.disp->mode.vrefresh ? kms.disp->mode.vrefresh : 60;
    if(hz == 0){
      if((kms.vbl_ticks & 1) == 0)  // no clocksource: 50 Hz
        kms.vbl_count++;
    } else {
      uint64 now = arm32_counter(), period = hz / refresh;
      if(kms.vbl_next == 0)
        kms.vbl_next = now + period;
      if(now >= kms.vbl_next){
        kms.vbl_count++;
        kms.vbl_next += period;
        if(now >= kms.vbl_next)     // fell behind (100 Hz < 2x refresh)
          kms.vbl_next = now + period;
      }
    }
  }
  if(kms.vbl_waiters)
    wakeup(&kms.vbl_count);
  release(&kms.vbl_lock);
}

// Sleep until the next vblank.  0 on a vblank, -1 on a timeout (the
// picture still changed: the scanout address was already latched, or will
// be at the next frame).  *seq gets the vblank counter.
static int
vblank_wait(uint64 *seq)
{
  int r = 0, dead = 0;

  acquire(&kms.vbl_lock);
  uint64 start = kms.vbl_count, t0 = kms.vbl_ticks;
  kms.vbl_waiters++;
  while(kms.vbl_count == start){
    if(kms.vbl_ticks - t0 > VBLANK_TIMEOUT){
      r = -1;
      if(!kms.vbl_timer && ++kms.vbl_timeouts >= VBLANK_DEAD_AFTER){
        kms.vbl_timer = 1;
        kms.vbl_next = 0;
        dead = 1;
      }
      break;
    }
    sleep(&kms.vbl_count, &kms.vbl_lock);
  }
  kms.vbl_waiters--;
  if(seq)
    *seq = kms.vbl_count;
  release(&kms.vbl_lock);
  if(dead){
    if(kms.disp)
      kms.disp->has_vblank_irq = 0;
    printf("drm: no vblank interrupt for %d frames, timer vblank instead\n",
           VBLANK_DEAD_AFTER);
  }
  return r;
}

static uint64
now_us(void)
{
  uint64 c = arm32_counter();
  uint hz = arm32_counter_hz();

  if(hz == 0)
    return 0;
  return (c / hz) * 1000000ULL + (c % hz) * 1000000ULL / hz;
}

// Show `slot` and sleep until it is on screen.  Caller holds commit_lock.
static int
commit_locked(int slot, uint64 *seq)
{
  struct drm_simple_display *d = kms.disp;

  if(slot < 0 || slot >= d->nbuf)
    return -1;
  if(d->funcs->set_scanout(d, slot) < 0)
    return -1;
  vblank_wait(seq);   // a timeout only means the frame may show late
  return 0;
}

// ---------------------------------------------------------------------------
// Objects

static struct drm_gem_object *
object_by_handle(struct drm_file *file, uint32 handle)
{
  for(uint32 i = 0; i < file->object_count; i++)
    if(file->objects[i].handle == handle)
      return &file->objects[i];
  return 0;
}

static struct drm_gem_object *
object_by_offset(struct drm_file *file, uint64 offset)
{
  for(uint32 i = 0; i < file->object_count; i++)
    if(file->objects[i].mmap_offset == offset)
      return &file->objects[i];
  return 0;
}

static struct drm_framebuffer *
fb_by_id(struct drm_file *file, uint32 id)
{
  if(id == 0)
    return 0;
  for(uint32 i = 0; i < DRM_MAX_GEM_OBJECTS; i++)
    if(file->framebuffers[i].id == id)
      return &file->framebuffers[i];
  return 0;
}

static void
master_take(struct drm_file *file)
{
  kms.master = file;
}

// Hide the cursor plane when a new master takes over or the client leaves.
static void
cursor_hide(void)
{
  struct drm_simple_display *d = kms.disp;
  if(d && d->funcs->cursor_move)
    d->funcs->cursor_move(d, 0, 0, 0);
}

static int
kms_open(struct drm_device *dev, struct file *f)
{
  acquire(&kms.lock);
  // KMS has one scanout owner.  fbdev remains available for the boot
  // console, but two independent DRM masters cannot race page flips.
  if(kms.master){
    release(&kms.lock);
    return -1;
  }
  memset(&kms.user_file, 0, sizeof(kms.user_file));
  kms.user_file.dev = dev;
  master_take(&kms.user_file);
  release(&kms.lock);
  f->private_data = &kms.user_file;
  // The text console draws into slot 0: keep it off the master's picture.
  if(fbcon_pause)
    fbcon_pause(1);
  return 0;
}

static void
kms_postclose(struct drm_device *dev, struct file *f)
{
  struct drm_file *file = f->private_data;

  (void)dev;
  if(file == 0)
    return;
  acquiresleep(&kms.commit_lock);
  // Leave the console on a stable buffer and never retain an object id
  // owned by a drm_file that is about to disappear.
  commit_locked(0, 0);
  acquire(&kms.lock);
  if(kms.master == file){
    kms.master = 0;
    kms.current_fb = 0;
  }
  release(&kms.lock);
  releasesleep(&kms.commit_lock);
  if(fbcon_pause)
    fbcon_pause(0);
}

static void
fill_mode(struct drm_mode_modeinfo *m)
{
  *m = kms.disp->mode;
}

static int
kms_version(struct drm_device *dev, uint64 arg)
{
  struct drm_version v;

  memset(&v, 0, sizeof(v));
  v.version_major = 1;
  v.version_minor = 0;
  safestrcpy(v.name, dev->driver->name, sizeof(v.name));
  safestrcpy(v.desc, dev->driver->desc, sizeof(v.desc));
  return either_copyout(1, arg, &v, sizeof(v));
}

static int
kms_get_resources(uint64 arg)
{
  struct drm_mode_card_res r;
  uint32 current_fb;

  acquire(&kms.lock);
  current_fb = kms.current_fb;
  release(&kms.lock);
  memset(&r, 0, sizeof(r));
  r.count_fbs = current_fb ? 1 : 0;
  r.count_crtcs = r.count_connectors = r.count_encoders = 1;
  r.fb_id = current_fb;
  r.crtc_id = KMS_CRTC_ID;
  r.connector_id = KMS_CONNECTOR_ID;
  r.encoder_id = KMS_ENCODER_ID;
  r.min_width = r.max_width = kms.disp->width;
  r.min_height = r.max_height = kms.disp->height;
  return either_copyout(1, arg, &r, sizeof(r));
}

static int
kms_get_connector(uint64 arg)
{
  struct drm_mode_get_connector c;

  if(either_copyin(&c, 1, arg, sizeof(c)) < 0 ||
     c.connector_id != KMS_CONNECTOR_ID)
    return -1;
  memset(&c, 0, sizeof(c));
  c.connector_id = KMS_CONNECTOR_ID;
  c.encoder_id = KMS_ENCODER_ID;
  c.connector_type = kms.disp->connector_type;
  c.connection = DRM_MODE_CONNECTED;
  c.count_modes = 1;
  fill_mode(&c.mode);
  return either_copyout(1, arg, &c, sizeof(c));
}

static int
kms_get_crtc(uint64 arg)
{
  struct drm_mode_crtc c;
  uint32 current_fb;

  if(either_copyin(&c, 1, arg, sizeof(c)) < 0 || c.crtc_id != KMS_CRTC_ID)
    return -1;
  memset(&c, 0, sizeof(c));
  acquire(&kms.lock);
  current_fb = kms.current_fb;
  release(&kms.lock);
  c.crtc_id = KMS_CRTC_ID;
  c.fb_id = current_fb;
  c.mode_valid = 1;
  fill_mode(&c.mode);
  return either_copyout(1, arg, &c, sizeof(c));
}

static int
kms_create_dumb(struct drm_file *file, uint64 arg)
{
  struct drm_simple_display *d = kms.disp;
  struct drm_mode_create_dumb c;
  struct drm_gem_object *obj;
  uint32 slot;

  if(either_copyin(&c, 1, arg, sizeof(c)) < 0 ||
     c.width != d->width || c.height != d->height || c.bpp != d->bpp ||
     file->object_count >= (uint32)d->nbuf)
    return -1;
  slot = file->object_count;
  obj = &file->objects[file->object_count++];
  memset(obj, 0, sizeof(*obj));
  obj->handle = slot + 1;
  obj->slot = slot;
  obj->paddr = d->buf_pa[slot];
  obj->size = d->buf_span;
  obj->mmap_offset = slot * d->buf_span;
  obj->refcount = 1;
  c.handle = obj->handle;
  c.pitch = d->pitch;
  c.size = d->buf_span;
  return either_copyout(1, arg, &c, sizeof(c));
}

static int
kms_map_dumb(struct drm_file *file, uint64 arg)
{
  struct drm_mode_map_dumb m;
  struct drm_gem_object *obj;

  if(either_copyin(&m, 1, arg, sizeof(m)) < 0 ||
     (obj = object_by_handle(file, m.handle)) == 0)
    return -1;
  m.offset = obj->mmap_offset;
  return either_copyout(1, arg, &m, sizeof(m));
}

static int
kms_addfb(struct drm_file *file, uint64 arg)
{
  struct drm_simple_display *d = kms.disp;
  struct drm_mode_fb_cmd cmd;
  struct drm_gem_object *obj;
  struct drm_framebuffer *fb;

  if(either_copyin(&cmd, 1, arg, sizeof(cmd)) < 0 ||
     (obj = object_by_handle(file, cmd.handle)) == 0 ||
     cmd.width != d->width || cmd.height != d->height ||
     cmd.pitch != d->pitch || cmd.bpp != d->bpp || cmd.depth != 24)
    return -1;
  fb = &file->framebuffers[obj->slot];
  fb->id = KMS_FB_ID_BASE + obj->slot;
  fb->width = cmd.width;
  fb->height = cmd.height;
  fb->pitch = cmd.pitch;
  fb->bpp = cmd.bpp;
  fb->obj = obj;
  cmd.fb_id = fb->id;
  return either_copyout(1, arg, &cmd, sizeof(cmd));
}

static int
kms_rmfb(struct drm_file *file, uint64 arg)
{
  uint32 id;
  struct drm_framebuffer *fb;

  if(either_copyin(&id, 1, arg, sizeof(id)) < 0 ||
     (fb = fb_by_id(file, id)) == 0)
    return -1;
  acquiresleep(&kms.commit_lock);
  acquire(&kms.lock);
  int busy = kms.current_fb == id;
  release(&kms.lock);
  if(!busy)
    memset(fb, 0, sizeof(*fb));
  releasesleep(&kms.commit_lock);
  return busy ? -1 : 0;
}

static int
kms_show_fb(struct drm_framebuffer *fb, uint64 *seq)
{
  acquiresleep(&kms.commit_lock);
  if(commit_locked(fb->obj->slot, seq) < 0){
    releasesleep(&kms.commit_lock);
    return -1;
  }
  acquire(&kms.lock);
  kms.current_fb = fb->id;
  release(&kms.lock);
  releasesleep(&kms.commit_lock);
  return 0;
}

static int
kms_page_flip(struct drm_file *file, uint64 arg)
{
  struct drm_mode_crtc_page_flip p;
  struct drm_framebuffer *fb;
  uint64 seq = 0;

  if(either_copyin(&p, 1, arg, sizeof(p)) < 0 ||
     p.crtc_id != KMS_CRTC_ID ||
     (p.flags & ~DRM_MODE_PAGE_FLIP_EVENT) ||
     (fb = fb_by_id(file, p.fb_id)) == 0)
    return -1;
  if(kms_show_fb(fb, &seq) < 0)
    return -1;
  p.sequence = (uint32)seq;
  return either_copyout(1, arg, &p, sizeof(p));
}

// Legacy modeset: the CRTC has one mode (the panel's), so this checks the
// requested mode and puts the framebuffer on screen.  fb_id 0 turns the
// CRTC back to slot 0 (what the console shows).
static int
kms_set_crtc(struct drm_file *file, uint64 arg)
{
  struct drm_mode_crtc c;
  struct drm_framebuffer *fb;
  struct drm_simple_display *d = kms.disp;

  if(either_copyin(&c, 1, arg, sizeof(c)) < 0 || c.crtc_id != KMS_CRTC_ID ||
     c.x != 0 || c.y != 0)
    return -1;
  if(c.mode_valid &&
     (c.mode.hdisplay != d->mode.hdisplay ||
      c.mode.vdisplay != d->mode.vdisplay ||
      (c.mode.vrefresh && c.mode.vrefresh != d->mode.vrefresh)))
    return -1;
  if(c.fb_id == 0){
    acquiresleep(&kms.commit_lock);
    commit_locked(0, 0);
    acquire(&kms.lock);
    kms.current_fb = 0;
    release(&kms.lock);
    releasesleep(&kms.commit_lock);
    return 0;
  }
  if((fb = fb_by_id(file, c.fb_id)) == 0 || !c.mode_valid)
    return -1;
  return kms_show_fb(fb, 0);
}

static int
kms_wait_vblank(uint64 arg)
{
  struct drm_wait_vblank v;

  if(vblank_wait(&v.sequence) < 0 && !kms.vbl_timer)
    return -1;
  v.timestamp_us = now_us();
  return either_copyout(1, arg, &v, sizeof(v));
}

static int
kms_ioctl(struct drm_device *dev, struct file *f, uint64 cmd, uint64 arg)
{
  struct drm_file *file = f->private_data;

  if(file == 0)
    return -1;
  switch(cmd){
  case DRM_IOCTL_VERSION:
    return kms_version(dev, arg);
  case DRM_IOCTL_MODE_GETRESOURCES:
    return kms_get_resources(arg);
  case DRM_IOCTL_MODE_GETCONNECTOR:
    return kms_get_connector(arg);
  case DRM_IOCTL_MODE_GETCRTC:
    return kms_get_crtc(arg);
  case DRM_IOCTL_MODE_CREATE_DUMB:
    return kms_create_dumb(file, arg);
  case DRM_IOCTL_MODE_MAP_DUMB:
    return kms_map_dumb(file, arg);
  case DRM_IOCTL_MODE_ADDFB:
    return kms_addfb(file, arg);
  case DRM_IOCTL_MODE_RMFB:
    return kms_rmfb(file, arg);
  case DRM_IOCTL_MODE_PAGE_FLIP:
    return kms_page_flip(file, arg);
  case DRM_IOCTL_MODE_SETCRTC:
    return kms_set_crtc(file, arg);
  case DRM_IOCTL_WAIT_VBLANK:
    return kms_wait_vblank(arg);
  default:
    return -1;
  }
}

// mmap(MAP_SHARED, offset from MAP_DUMB): the slot itself, user read/write
// with the window's protection.  ARM32 maps device memory in 1 MiB
// sections, so every slot starts on a 1 MiB boundary and spans whole MiB.
static int
kms_mmap(struct drm_device *dev, struct file *f, struct vm_area_struct *vma)
{
  struct drm_file *file = f->private_data;
  uint64 offset = vma->vm_pgoff * PGSIZE;
  uint64 size = vma->vm_end - vma->vm_start;
  struct drm_gem_object *obj;

  (void)dev;
  if(file == 0 || (obj = object_by_offset(file, offset)) == 0 ||
     size > obj->size)
    return -1;
  return remap_pfn_range(vma, vma->vm_start, obj->paddr, size,
                         vma->vm_prot);
}

// ---------------------------------------------------------------------------
// In-kernel KMS client (kernel/drm_client.h).

int
drm_client_acquire(struct drm_client_scanout *out)
{
  struct drm_simple_display *d = kms.disp;

  if(out == 0 || d == 0 || !kms.drm.registered)
    return -1;
  acquiresleep(&kms.commit_lock);
  acquire(&kms.lock);
  if(kms.master){               // a user process owns card0
    release(&kms.lock);
    releasesleep(&kms.commit_lock);
    return -1;
  }
  master_take(&kclient_file);
  kms.kclient = 1;
  release(&kms.lock);

  memset(out, 0, sizeof(*out));
  out->width = d->width;
  out->height = d->height;
  out->stride = d->pitch / 4;
  out->nbuf = d->nbuf;
  for(int i = 0; i < out->nbuf; i++){
    out->buf_pa[i] = d->buf_pa[i];
    out->buf[i] = d->buf_kva[i];
  }
  out->rgb = 0;                 // XRGB8888
  out->cached = d->cached;
  out->hw_cursor = d->funcs->cursor_set && d->funcs->cursor_move;
  out->front = 0;
  out->backend = d->backend;
  // Start from buffer 0 on screen so front/back bookkeeping is known.
  commit_locked(0, 0);
  releasesleep(&kms.commit_lock);
  if(fbcon_pause)
    fbcon_pause(1);
  return 0;
}

void
drm_client_release(void)
{
  if(!kms.kclient)
    return;
  acquiresleep(&kms.commit_lock);
  commit_locked(0, 0);
  cursor_hide();                // the console has no pointer
  acquire(&kms.lock);
  if(kms.master == &kclient_file){
    kms.master = 0;
    kms.current_fb = 0;
  }
  kms.kclient = 0;
  release(&kms.lock);
  releasesleep(&kms.commit_lock);
  if(fbcon_pause)
    fbcon_pause(0);
}

int
drm_client_flip(int index)
{
  int r;

  if(!kms.kclient)
    return -1;
  acquiresleep(&kms.commit_lock);
  r = commit_locked(index, 0);
  releasesleep(&kms.commit_lock);
  return r;
}

// Cursor plane: passed to the display driver (S5PV210: FIMD window 4),
// only while the in-kernel client is master.  -1 when the driver has none;
// the client then draws the pointer into its buffers.
int
drm_client_cursor_set(const uint32 *argb, int w, int h, int hotx, int hoty)
{
  struct drm_simple_display *d = kms.disp;

  if(!kms.kclient || d == 0 || d->funcs->cursor_set == 0 ||
     d->funcs->cursor_move == 0 || argb == 0 || w <= 0 || h <= 0 ||
     w > DRM_CLIENT_CURSOR_MAX || h > DRM_CLIENT_CURSOR_MAX ||
     hotx < 0 || hoty < 0 || hotx >= w || hoty >= h)
    return -1;
  return d->funcs->cursor_set(d, argb, w, h, hotx, hoty);
}

int
drm_client_cursor_move(int x, int y, int visible)
{
  struct drm_simple_display *d = kms.disp;

  if(!kms.kclient || d == 0 || d->funcs->cursor_move == 0)
    return -1;
  return d->funcs->cursor_move(d, x, y, visible);
}

// No overlay plane yet (FIMD windows 1-3 could serve).
int
drm_client_overlay_buffer(int w, int h, uint32 **kva)
{
  return -1;
}

int
drm_client_overlay_set(int idx, int w, int h, int x, int y, int visible,
                       int commit)
{
  return -1;
}

// ---------------------------------------------------------------------------

static struct drm_driver simple_driver = {
  .open = kms_open,
  .postclose = kms_postclose,
  .ioctl = kms_ioctl,
  .mmap = kms_mmap,
};

int
drm_simple_display_register(struct drm_simple_display *d)
{
  if(d == 0 || kms.disp || d->funcs == 0 || d->funcs->set_scanout == 0 ||
     d->nbuf < 1 || d->nbuf > DRM_MAX_GEM_OBJECTS || d->bpp != 32 ||
     d->pitch < d->width * 4 || d->buf_span == 0 ||
     (d->buf_span & (MMAP_ALIGN - 1)) ||
     d->buf_span < (uint64)d->pitch * d->height)
    return -1;
  for(int i = 0; i < d->nbuf; i++)
    if(d->buf_pa[i] & (MMAP_ALIGN - 1))
      return -1;
  initlock(&kms.lock, "drm-kms");
  initsleeplock(&kms.commit_lock, "drm-commit");
  initlock(&kms.vbl_lock, "drm-vblank");
  kms.vbl_timer = !d->has_vblank_irq;
  simple_driver.name = (char*)d->name;
  simple_driver.desc = (char*)d->desc;
  kms.drm.name = "card0";
  kms.drm.devnode = "dri/card0";
  kms.drm.major = DRM;
  kms.drm.minor = 0;
  kms.drm.driver = &simple_driver;
  kms.drm.dev_private = &kms;
  kms.disp = d;
  if(drm_dev_register(&kms.drm) < 0){
    kms.disp = 0;
    return -1;
  }
  printf("drm: card0 %s, %dx%d@%d %s, %d scanout buffer%s, %s vblank\n",
         d->name, d->width, d->height, d->mode.vrefresh, d->mode.name,
         d->nbuf, d->nbuf > 1 ? "s" : "",
         d->has_vblank_irq ? "IRQ" : "timer");
  return 0;
}
