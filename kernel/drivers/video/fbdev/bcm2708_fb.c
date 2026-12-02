// /dev/fb0: the VideoCore firmware framebuffer, after Linux
// drivers/video/fbdev/bcm2708_fb.c.
//
// The firmware allocates the frame buffer in GPU memory at the top of RAM
// (on QEMU raspi3b too), outside the kernel's direct map.  Userspace draws
// into it through mmap(): f_op->mmap maps the frames write-combining
// (Normal non-cacheable, Linux pgprot_writecombine) with remap_pfn_range().
// ioctl(FBIOGET_[VF]SCREENINFO) reports the geometry.

#include <kernel/types.h>
#include <kernel/param.h>
#include "memlayout.h"
#include "aarch64.h"
#include <kernel/spinlock.h>
#include <kernel/sleeplock.h>
#include <kernel/fs.h>
#include <kernel/file.h>
#include <kernel/defs.h>
#include <kernel/device.h>
#include <kernel/module.h>
#include <kernel/mbox.h>
#include <kernel/bcm2708_fb.h>
#include <kernel/vc4_native.h>
#include <kernel/mm.h>
#include <kernel/page.h>
#include <uapi/fb.h>

#define FB_WIDTH   640
#define FB_HEIGHT  480
#define FB_DEPTH   32
// Kernel mapping of the firmware allocation (GPU memory at the top of RAM,
// outside the kernel's direct map), write-combining, for in-kernel KMS
// clients such as win32k.  Above the direct map and below MAXVA.
#define FB_KVA     (KERNBASE + 0x80000000UL)

#define MBOX_TAG_SET_CURSOR_INFO  0x00008010U
#define MBOX_TAG_SET_CURSOR_STATE 0x00008011U
// xv6's own vpu-boot only: point the scanout at a bus address the ARM chose
// (vpu-boot/mbox_vpu.py fb_scanout_set).  The VPU rewrites its display-list
// pointer; the ARM never touches HVS memory.
#define MBOX_TAG_XV6_SET_SCANOUT  0x00048020U

static struct {
  struct sleeplock lock;
  int ready;
  uint32 width, height, virtual_height, depth, pitch;
  uint64 base;                  // ARM physical address
  uint32 size;
  uint32 frame_bytes;
  uint32 buffer_count;
  uint32 front_buffer;
  uint64 sequence;
  uint32 pixel_order;           // firmware reply: 1 = RGB, 0 = BGR
  void *kva;                    // FB_KVA once bcm2708_fb_kernel_map() ran
  // vpu-boot + buddy: two frames the ARM allocated (bcm2708_fb_vpu_buddy())
  void *buddy_kva;              // direct map (cacheable), 0 when unused
  uint64 buddy_pa;
  int buddy_order;
} fb;

// Configure and allocate in one property message; the firmware ignores a
// separate ALLOCATE_BUFFER that follows the geometry in another message.
static int
fb_alloc(void)
{
  uint32 t[] = {
    MBOX_TAG_SET_PHYS_WH,     8, 0, FB_WIDTH, FB_HEIGHT,
    // Two vertically stacked scanout buffers.  KMS flips by changing the
    // virtual y offset at vblank; fbdev may still mmap the whole allocation.
    MBOX_TAG_SET_VIRT_WH,     8, 0, FB_WIDTH, FB_HEIGHT * 2,
    MBOX_TAG_SET_VIRT_OFFSET, 8, 0, 0, 0,
    MBOX_TAG_SET_DEPTH,       4, 0, FB_DEPTH,
    MBOX_TAG_SET_PIXEL_ORDER, 4, 0, 1,          // RGB
    MBOX_TAG_ALLOCATE_BUFFER, 8, 0, PGSIZE, 0,
    MBOX_TAG_GET_PITCH,       4, 0, 0,
  };

  if(mbox_property_list(t, NELEM(t)) < 0 || t[26] == 0 || t[27] == 0)
    return -1;
  fb.width = t[3];
  fb.height = t[4];
  fb.virtual_height = t[9];
  fb.depth = t[18];
  fb.pixel_order = t[22];
  // vpu-boot answers "RGB" (1) but its HVS plane is RGBA8888 in ABGR
  // order, i.e. XRGB8888 = 0x00RRGGBB in memory (display_vpu.py, FB_FILL):
  // what start.elf calls BGR (0).  Trusting the reply swapped red and blue
  // in win32k (the blue desktop came out tan) and in camview.
  if(mbox_is_vpu_boot())
    fb.pixel_order = 0;
  fb.base = t[26] & 0x3fffffffU;             // VC bus address -> ARM PA
  fb.size = t[27];
  fb.pitch = t[31];
  fb.frame_bytes = fb.pitch * fb.height;
  fb.buffer_count = fb.virtual_height / fb.height;
  if(fb.buffer_count > 2)
    fb.buffer_count = 2;
  if(fb.buffer_count < 2 || fb.size < fb.frame_bytes * 2)
    return -1;
  fb.front_buffer = 0;
  fb.sequence = 0;
  return 0;
}

static int
fb_ensure(void)
{
  int r = 0;

  acquiresleep(&fb.lock);
  if(!fb.ready){
    if(fb_alloc() == 0){
      fb.ready = 1;
      printf("fb0: %dx%d (virtual %dx%d) %d bpp pitch %d, %d bytes "
             "at pa %p\n", fb.width, fb.height, fb.width,
             fb.virtual_height, fb.depth, fb.pitch, fb.size, fb.base);
    } else {
      printf("fb0: firmware did not allocate two scanout buffers\n");
      r = -1;
    }
  }
  releasesleep(&fb.lock);
  return r;
}

static int
fb_open(struct file *f)
{
  (void)f;
  if(fb_ensure() < 0)
    return -1;
  // A legacy fb0 client should see the scanout that will stay on screen:
  // let the vc4 driver decide on the native takeover before fb_mmap().
  vc4_kms_try_native();
  return 0;
}

int
bcm2708_fb_get_info(struct bcm2708_fb_info *info)
{
  if(info == 0 || fb_ensure() < 0)
    return -1;
  acquiresleep(&fb.lock);
  info->width = fb.width;
  info->height = fb.height;
  info->virtual_height = fb.virtual_height;
  info->depth = fb.depth;
  info->pitch = fb.pitch;
  info->base = fb.base;
  info->size = fb.size;
  info->frame_bytes = fb.frame_bytes;
  info->buffer_count = fb.buffer_count;
  info->front_buffer = fb.front_buffer;
  info->sequence = fb.sequence;
  info->pixel_order = fb.pixel_order;
  releasesleep(&fb.lock);
  return 0;
}

// Map the whole firmware allocation into the kernel once, Normal
// non-cacheable, so an in-kernel KMS client can draw without cache upkeep.
void *
bcm2708_fb_kernel_map(void)
{
  extern pagetable_t kernel_pagetable;
  void *kva;

  if(fb_ensure() < 0)
    return 0;
  acquiresleep(&fb.lock);
  if(fb.kva == 0){
    if(mappages(kernel_pagetable, FB_KVA, PGROUNDUP(fb.size), fb.base,
                PTE_NORMAL_NC | PTE_XN) == 0){
      flush_tlb();
      fb.kva = (void *)FB_KVA;
    }
  }
  kva = fb.kva;
  releasesleep(&fb.lock);
  return kva;
}

// Firmware hardware cursor (Linux rpi_firmware SET_CURSOR_INFO/STATE, used
// by the downstream vc4_firmware_kms driver).  image_bus is the VC bus
// address of a w x h ARGB8888 image.  Returns 0 only when the firmware
// answered the tag itself; QEMU and old firmware leave the response bit clear.
int
bcm2708_fb_cursor_info(uint32 w, uint32 h, uint32 image_bus,
                       uint32 hotx, uint32 hoty)
{
  uint32 t[] = { MBOX_TAG_SET_CURSOR_INFO, 24, 0, w, h, 0, image_bus,
                 hotx, hoty };

  if(mbox_property_list(t, NELEM(t)) < 0 || !(t[2] & 0x80000000U) || t[3])
    return -1;
  return 0;
}

int
bcm2708_fb_cursor_state(int enable, int x, int y)
{
  // flags bit 0: x, y are frame-buffer (not display) coordinates.
  uint32 t[] = { MBOX_TAG_SET_CURSOR_STATE, 16, 0, enable ? 1 : 0,
                 (uint32)x, (uint32)y, 1 };

  if(mbox_property_list(t, NELEM(t)) < 0 || !(t[2] & 0x80000000U) || t[3])
    return -1;
  return 0;
}

int
bcm2708_fb_wait_vsync(uint64 *sequence)
{
  uint32 v = 0;
  int r;

  if(fb_ensure() < 0)
    return -1;
  // This mailbox operation sleeps in process context; never invoke it while
  // holding a DRM spinlock or from an IRQ handler.
  r = mbox_property(MBOX_TAG_WAIT_FOR_VSYNC, &v, sizeof(v));
  if(r < 0)
    return -1;
  acquiresleep(&fb.lock);
  fb.sequence++;
  if(sequence)
    *sequence = fb.sequence;
  releasesleep(&fb.lock);
  return 0;
}

int
bcm2708_fb_page_flip(uint32 index, uint64 *sequence)
{
  uint32 t[] = {
    MBOX_TAG_WAIT_FOR_VSYNC,    4, 0, 0,
    MBOX_TAG_SET_VIRT_OFFSET,  8, 0, 0, 0,
  };
  int r;

  if(fb_ensure() < 0)
    return -1;
  acquiresleep(&fb.lock);
  if(index >= fb.buffer_count){
    releasesleep(&fb.lock);
    return -1;
  }
  if(fb.buddy_kva){
    // vpu-boot scanning our buddy frames: wait for the vertical front
    // porch, have the VPU repoint the plane, then wait for the next front
    // porch before returning.  The HVS latches the pointer at its frame
    // start, which comes a few lines (its FIFO) *before* PV2's front porch;
    // a pointer written at the porch is therefore picked up one frame
    // late, and returning right away let win32k draw into the buffer the
    // HVS was still scanning for that frame: thick horizontal bands in
    // camview whenever the picture moved.  The second wait makes the flip
    // complete like the native path's (vblank after the write).
    // vpuflip=1: old behaviour (single wait before the write).
    static int waits = -1;
    if(waits < 0){
      char o[4];
      waits = cmdline_get("vpuflip", o, sizeof(o)) && o[0] == '1' ? 1 : 2;
      printf("fb0: vpu-boot page flip waits for vsync %s the scanout write%s\n",
             waits == 2 ? "before and after" : "before",
             waits == 2 ? "" : " (vpuflip=1)");
    }
    uint32 v[] = {
      MBOX_TAG_WAIT_FOR_VSYNC,   4, 0, 0,
      MBOX_TAG_XV6_SET_SCANOUT,  4, 0,
      0xc0000000U | (uint32)(fb.buddy_pa + (uint64)index * fb.frame_bytes),
      MBOX_TAG_WAIT_FOR_VSYNC,   4, 0, 0,
    };
    r = mbox_property_list(v, waits == 2 ? NELEM(v) : NELEM(v) - 4);
    if(r == 0 && !(v[6] & 0x80000000U))
      r = -1;
    if(r == 0){
      fb.front_buffer = index;
      fb.sequence++;
      if(sequence)
        *sequence = fb.sequence;
    }
    releasesleep(&fb.lock);
    return r;
  }
  t[8] = index * fb.height;
  // The firmware processes tags in order: wait for vertical sync, then pan
  // the virtual framebuffer.  Older firmware may reject the combined list;
  // in that case issue the same two operations as separate property calls.
  r = mbox_property_list(t, NELEM(t));
  if(r < 0){
    uint32 wait = 0;
    uint32 offset[2] = { 0, index * fb.height };
    if(mbox_property(MBOX_TAG_WAIT_FOR_VSYNC, &wait, sizeof(wait)) == 0)
      r = mbox_property(MBOX_TAG_SET_VIRT_OFFSET, offset, sizeof(offset));
  }
  if(r == 0){
    fb.front_buffer = index;
    fb.sequence++;
    if(sequence)
      *sequence = fb.sequence;
  }
  releasesleep(&fb.lock);
  return r;
}

// fbdev emulation: once the native KMS backend owns scanout, the HVS no
// longer reads the firmware framebuffer, so /dev/fb0 exposes the native
// scanout buffers instead (buf0 then buf1, contiguous, same mode).  Buffer 0
// is what is shown after takeover and after a DRM master closes, so legacy
// fb0 clients (gui, mmaptest, ...) stay visible.  As with Linux's DRM fbdev
// emulation, a DRM master that is flipping draws over the same memory.
// vpu-boot only: allocate the two scanout frames from the buddy allocator
// (same geometry and pitch vpu-boot reported) and ask the VPU to scan them
// (tag 0x48020).  On success *info describes the buddy frames and every
// later page flip goes through the same tag.  An older bootcode.bin leaves
// the tag unanswered: then the frames are freed and -1 returned, and the
// VPU's own framebuffer stays in use.
int
bcm2708_fb_vpu_buddy(struct bcm2708_fb_info *info)
{
  uint64 need, p;
  int order;
  void *kva;

  if(info == 0 || !mbox_is_vpu_boot() || fb_ensure() < 0)
    return -1;
  acquiresleep(&fb.lock);
  if(fb.buddy_kva){
    releasesleep(&fb.lock);
    return -1;
  }
  need = 2ULL * fb.frame_bytes;
  for(order = 0; ((uint64)PGSIZE << order) < need; order++)
    ;
  if((fb.frame_bytes & (PGSIZE - 1)) || (kva = __get_free_pages(order)) == 0){
    releasesleep(&fb.lock);
    printf("fb0: no %d KiB block for vpu-boot buddy scanout\n",
           (int)(((uint64)PGSIZE << order) / 1024));
    return -1;
  }
  // Start from what is on screen now, so the switch is invisible.
  memset(kva, 0, (uint64)PGSIZE << order);
  if(fb.kva)
    memmove(kva, (char *)fb.kva + (uint64)fb.front_buffer * fb.frame_bytes,
            fb.frame_bytes);
  for(p = (uint64)kva; p < (uint64)kva + ((uint64)PGSIZE << order); p += 64)
    asm volatile("dc cvac, %0" :: "r"(p) : "memory");
  asm volatile("dsb sy" ::: "memory");

  uint32 v[] = {
    MBOX_TAG_WAIT_FOR_VSYNC,   4, 0, 0,
    MBOX_TAG_XV6_SET_SCANOUT,  4, 0, 0xc0000000U | (uint32)V2P(kva),
  };
  if(mbox_property_list(v, NELEM(v)) < 0 || !(v[6] & 0x80000000U)){
    releasesleep(&fb.lock);
    free_pages(kva, order);
    printf("fb0: vpu-boot does not answer tag 0x48020 (old bootcode.bin?); "
           "keeping its framebuffer\n");
    return -1;
  }
  fb.buddy_kva = kva;
  fb.buddy_pa = V2P(kva);
  fb.buddy_order = order;
  fb.front_buffer = 0;
  memset(info, 0, sizeof(*info));
  info->width = fb.width;
  info->height = fb.height;
  info->virtual_height = fb.height * 2;
  info->depth = fb.depth;
  info->pitch = fb.pitch;
  info->base = fb.buddy_pa;
  info->size = (uint32)((uint64)PGSIZE << order);
  info->frame_bytes = fb.frame_bytes;
  info->buffer_count = 2;
  info->pixel_order = fb.pixel_order;
  releasesleep(&fb.lock);
  printf("fb0: vpu-boot scans ARM buddy frames %dx%d pa=%p (%d KiB)\n",
         fb.width, fb.height, fb.buddy_pa,
         (int)(((uint64)PGSIZE << order) / 1024));
  return 0;
}

// Kernel address of the buddy frames (cacheable direct map), 0 if unused.
void *
bcm2708_fb_buddy_kva(void)
{
  return fb.buddy_kva;
}

static void
fb_scan(uint64 *base, uint64 *size, uint32 *pitch, uint32 *w, uint32 *h)
{
  uint64 pa = vc4_native_is_active() ? vc4_native_buffer_pa(0) : 0;
  uint32 nw, nh;

  // The native scanout has PV2's size (1280x720 on a 720p TV), which need
  // not be the firmware fb's (640x480, scaled by start.elf).
  if(pa && vc4_native_mode(&nw, &nh) == 0){
    *pitch = nw * 4;
    *base = pa;
    *size = (uint64)*pitch * nh * 2;
    *w = nw;
    *h = nh;
  } else if(fb.buddy_kva){
    *w = fb.width;
    *h = fb.height;
    *pitch = fb.pitch;
    *base = fb.buddy_pa;
    *size = 2ULL * fb.frame_bytes;
  } else {
    *w = fb.width;
    *h = fb.height;
    *pitch = fb.pitch;
    *base = fb.base;
    *size = fb.size;
  }
}

static int
fb_mmap(struct file *f, struct vm_area_struct *vma)
{
  uint64 size = vma->vm_end - vma->vm_start;
  uint64 base, len;
  uint32 pitch, w, h;

  if(!fb.ready)
    return -1;
  fb_scan(&base, &len, &pitch, &w, &h);
  len = PGROUNDUP(len);
  if(vma->vm_pgoff > len / PGSIZE ||
     size > len - vma->vm_pgoff * PGSIZE || (vma->vm_flags & VM_EXEC))
    return -1;
  return remap_pfn_range(vma, vma->vm_start,
                         (base >> PGSHIFT) + vma->vm_pgoff, size,
                         PTE_NORMAL_NC);
}

static int
fb_ioctl(struct file *f, uint64 cmd, uint64 arg)
{
  if(!fb.ready)
    return -1;
  if(cmd == FBIOGET_FSCREENINFO){
    struct fb_fix_screeninfo fix;
    memset(&fix, 0, sizeof(fix));
    safestrcpy(fix.id, "BCM2708 FB", sizeof(fix.id));
    uint64 base, size;
    uint32 pitch, w, h;
    fb_scan(&base, &size, &pitch, &w, &h);
    fix.smem_start = base;
    fix.smem_len = size;
    fix.line_length = pitch;
    return either_copyout(1, arg, &fix, sizeof(fix));
  }
  if(cmd == FBIOGET_VSCREENINFO){
    struct fb_var_screeninfo var;
    memset(&var, 0, sizeof(var));
    uint64 base, size;
    uint32 pitch, w, h;
    fb_scan(&base, &size, &pitch, &w, &h);
    var.xres = var.xres_virtual = w;
    var.yres = h;
    var.yres_virtual = vc4_native_is_active() || fb.buddy_kva ?
                       2 * h : fb.virtual_height;
    var.bits_per_pixel = fb.depth;
    return either_copyout(1, arg, &var, sizeof(var));
  }
  return -1;
}

static void
bcm2708_fb_init(void)
{
  static struct file_operations fops = {
    .open = fb_open,
    .ioctl = fb_ioctl,
    .mmap = fb_mmap,
  };
  static struct device fb_device = {
    .name = "fb0",
    .class = "graphics",
    .devnode = "fb0",
    .dev_major = FB,
  };

  initsleeplock(&fb.lock, "fb0");
  if(register_chrdev(FB, "fb0", &fops) < 0 || device_register(&fb_device) < 0)
    printf("fb0: cannot register /dev/fb0\n");
}

module_init_ord("bcm2708_fb", bcm2708_fb_init, 10);
