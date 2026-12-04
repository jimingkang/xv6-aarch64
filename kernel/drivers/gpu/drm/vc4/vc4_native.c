// Native VC4 scanout for BCM2837 / Raspberry Pi 3.
//
// The boot firmware still establishes the HDMI link, mode and pixel clock.
// From this point on, however, pixels come from normal ARM RAM allocated by
// the buddy allocator, two frames of whatever size PV2 is running.  The
// kernel writes HVS display lists itself (and for 640x480 also programs HVS
// FIFO 1 and Pixel Valve 2), and completes flips from the PV2 vblank IRQ.

#include <kernel/types.h>
#include <kernel/param.h>
#include "memlayout.h"
#include "aarch64.h"
#include <kernel/spinlock.h>
#include <kernel/defs.h>
#include <kernel/page.h>
#include <kernel/bcm2708_fb.h>
#include <kernel/vc4_native.h>
#include <kernel/mbox.h>
#include <kernel/bcm2835_dma.h>

#define VC4_HVS_BASE       (PERIPHERAL_BASE + 0x00400000UL)
#define VC4_PV2_BASE       (PERIPHERAL_BASE + 0x00807000UL)

#define HVS_DISPCTRL       0x0000
#define HVS_DISPSTAT       0x0004
#define HVS_DISPECTRL      0x000c
#define HVS_DISPLIST0      0x0020
#define HVS_DISPLIST1      0x0024
#define HVS_DISPLIST2      0x0028
#define HVS_DISPLACT1      0x0034
#define HVS_DISPCTRL1      0x0050
#define HVS_DISPBKGND1     0x0054
#define HVS_DISPSTAT1      0x0058
#define HVS_DISPBASE1      0x005c
#define HVS_DLIST_START    0x2000

#define HVS_GLOBAL_ENABLE  (1U << 31)
#define HVS_DMA_ERROR      (1U << 7)
#define HVS_SLAVE_ERRORS   ((1U << 6) | (1U << 5))
#define HVS_RESPONSE_ERROR (3U << 14)
#define HVS_CH_ENABLE      (1U << 31)
#define HVS_CH_RESET       (1U << 30)
#define HVS_AUTOHS         (1U << 31)
#define HVS_INTERLACE      (1U << 30)
#define HVS_CTL_END        (1U << 31)
#define HVS_CTL_VALID      (1U << 30)
#define HVS_CTL_SIZE(n)    ((uint32)(n) << 24)
#define HVS_CTL_ORDER_ABGR (3U << 13)
#define HVS_CTL_ORDER_ARGB (2U << 13)   // XBGR8888 = COLORREF 0x00BBGGRR
#define HVS_CTL_EXPAND     (3U << 11)
#define HVS_CTL_UNITY      (1U << 4)
#define HVS_FMT_RGBA8888   7U
#define HVS_POS0_ALPHA     (0xffU << 24)
#define HVS_POS2_FIXED     (1U << 30)
#define HVS_POS2_PREMULT   (1U << 29)   // alpha mode 0 = per-pixel (pipeline)

#define PV_CONTROL         0x00
#define PV_V_CONTROL       0x04
#define PV_VSYNCD_EVEN     0x08
#define PV_HORZA           0x0c
#define PV_HORZB           0x10
#define PV_VERTA           0x14
#define PV_VERTB           0x18
#define PV_INTEN           0x24
#define PV_STAT            0x2c
#define PV_INTSTAT         0x28

#define PV_EN              (1U << 0)
#define PV_FIFO_CLR        (1U << 1)
#define PV_CLK_HDMI        (1U << 2)
#define PV_WAIT_HSTART     (1U << 12)
#define PV_UNDERFLOW       (1U << 13)
#define PV_CLR_AT_START    (1U << 14)
#define PV_FIFO_LEVEL(n)   ((uint32)(n) << 15)
#define PV_VIDEN           (1U << 0)
#define PV_CONTINUOUS      (1U << 1)
#define PV_INT_VFP_START   (1U << 7)

// The mode is whatever PV2 already runs (start.elf picks it from the TV's
// EDID: 640x480, 1280x720, ...).  Only 640x480 is reprogrammed in full;
// any other mode keeps the firmware's PV2/HVS channel setup and pixel clock
// and only points HVS channel 1 at our display list.
#define VC4_VGA_WIDTH      640U
#define VC4_VGA_HEIGHT     480U
#define VC4_DEPTH          32U
#define VC4_MAX_WIDTH      1920U
#define VC4_MAX_HEIGHT     1080U     // 2 frames of 1920x1080 fit 16 MiB (MAX_ORDER)
#define VC4_WIDTH          (native.width)
#define VC4_HEIGHT         (native.height)
#define VC4_PITCH          (native.width * 4U)
#define VC4_FRAME_BYTES    (VC4_PITCH * native.height)
#define VC4_SCANOUT_ORDER  (native.order)  // two frames, physically contiguous
#define VC4_SCANOUT_BYTES  ((1UL << VC4_SCANOUT_ORDER) * PGSIZE)
#ifdef VC4_NATIVE_DLHIGH
// make VC4NATIVE=dlhigh (debug): our lists far from vpu-boot's list at 0.
#define VC4_DLBASE_DEFAULT 1024U
#else
#define VC4_DLBASE_DEFAULT 32U             // firmware reservation ends here
#endif
// Under start.elf words 32..62 are not ours alone: on the board (9ac5ddc)
// they were found overwritten 5-24 times per 5 s.  pick_dlist_base() moves
// both lists to words the firmware left untouched while sampled
// (vc4dlbase=N overrides).
static uint32 vc4_dlbase = VC4_DLBASE_DEFAULT;
#define VC4_DLIST0         (vc4_dlbase)
#define VC4_DLIST1         (vc4_dlbase + 32U)
#define VC4_DL_WORDS       4096U           // HVS display-list SRAM
#define VC4_DLIST_WORDS    7U              // one unity-scaled RGBA plane
// A list holds up to three planes -- primary, camera overlay, cursor --
// and END: at most 22 words, so each list region is 32 words: list 0 at
// 32..53, list 1 at 64..85 under vpu-boot.  Without the overlay a list is
// primary + cursor + END (15 words) as before, the cursor at word 7.
#define VC4_LIST_SPAN      (3 * VC4_DLIST_WORDS)   // last END offset
#define VC4_DLSPAN         (32U + VC4_LIST_SPAN + 1U) // both lists from base
#define VC4_CURSOR_OFF     VC4_DLIST_WORDS  // two-plane lists (start.elf)
#define VC4_END_OFF        (2 * VC4_DLIST_WORDS)
#define VC4_CURSOR_MAX     64U
#define VC4_HVS_CHANNEL    1U

// Plane table.  A display list is built from it: every enabled, on-screen
// plane bottom to top -- primary, overlay, cursor (plane_zorder[]) -- then
// END.  The overlay (a window's video, e.g. camview) is only offered when
// the lists are ours alone (no start.elf: not sticky, not fwlists).
enum { VC4_PLANE_PRIMARY, VC4_PLANE_CURSOR, VC4_PLANE_OVERLAY, VC4_MAX_PLANES };
#define VC4_LIST_PLANES    3
#define VC4_OVL_BUFS       3   // shown, retiring, being filled
struct vc4_plane {
  int enabled;
  int x, y;                     // requested screen position, may be off-screen
  uint32 w, h;                  // source image size
  uint64 pa[2];                 // primary: one per scanout slot; else pa[0]
  uint32 pitch;                 // source bytes per line
  uint32 ctl;                   // HVS control word (format, order, scaling)
  uint32 pos2;                  // HVS_POS2_FIXED or HVS_POS2_PREMULT
};

struct vc4_native_state {
  struct spinlock lock;
  int active;
  uint32 width, height;         // PV2 active area = scanout size
  int order;                    // buddy order of the two-frame block
  int light;                    // PV2/HVS channel kept as the firmware set it
  // Firmware still running (no NOTIFY_DISPLAY_DONE): start.elf repoints
  // DISPLIST1 at its own lists now and then; the vblank IRQ puts ours back.
  int sticky;
  uint32 want_list;             // list DISPLIST1 must point at
  // vc4flipvbl=1: commit_locked() only posts the new list here and the PV2
  // VFP interrupt writes DISPLIST1, so the store never lands mid-frame.
  uint32 vbl_list;
  uint32 vbl_line;              // DISPSTAT1 line when the IRQ wrote it
  uint32 stolen;                // times the firmware repointed it
  // start.elf flips DISPLIST1 between two lists of its own (0x664/0x994 at
  // 720p) without rebuilding them.  Mirroring our list into both means a
  // frame the firmware wins still shows our planes (vc4mirror=0: off).
  int mirror;
  uint32 fw_list[2];
  uint32 stolen_seen, frames;
  uint32 repaired, repaired_seen; // our own lists found overwritten
  uint32 misread, misread_seen;   // mismatches that a re-read did not confirm
  // vc4fwlists=1: no lists of our own on screen.  Our plane lives only in
  // start.elf's two lists; it flips DISPLIST1 between them as it likes.
  int fwlists;
  uint32 want_slot;               // our list (0/1) the firmware lists copy
  uint32 fwshadow[2][16];         // what we last wrote into fw_list[k]
  int fw_installed[2];
  uint32 reinstalled, reinstalled_seen;  // firmware rewrote one of them
  // What we last wrote into our two lists (non-context words checked).
  uint32 shadow[2][32];
  int shadow_ok[2];
  // Where each plane's 7 words start in list k (built by build_list), -1
  // when the plane is not in it.
  int list_off[2][VC4_MAX_PLANES];
  uint64 mbox_seen;
  void *scanout_kva;
  uint64 scanout_pa;
  uint32 front;
  uint64 sequence;
  uint32 old_dispctrl;
  uint32 old_displist;
  uint32 old_chctrl;
  uint32 old_bkgnd;
  uint32 old_base;
  uint32 old_pv_control;
  uint32 old_pv_vcontrol;
  uint32 old_pv_horza;
  uint32 old_pv_horzb;
  uint32 old_pv_verta;
  uint32 old_pv_vertb;
  // Cursor image (64 x 64 ARGB, buddy) for planes[VC4_PLANE_CURSOR].
  void *cursor_kva;
  uint64 cursor_pa;
  struct vc4_plane planes[VC4_MAX_PLANES];
  // Overlay plane buffers (buddy, cacheable; cleaned before the HVS reads).
  // ovl_cur is the one in planes[VC4_PLANE_OVERLAY]; another one may be
  // refilled once the HVS is done with it: frame ovl_free_at[i] (the list
  // change latches at the next frame start, then one more frame drains the
  // HVS/PV FIFO, as for the primary slots under vpu-boot).
  void *ovl_kva[VC4_OVL_BUFS];
  uint64 ovl_pa[VC4_OVL_BUFS];
  uint64 ovl_free_at[VC4_OVL_BUFS];
  uint32 ovl_bytes;
  int ovl_order;
  int ovl_cur;
  // List double-buffering: our two list regions are not tied to a scanout
  // slot.  `act` is the region DISPLIST1 points at (0 = VC4_DLIST0); every
  // commit (page flip or a plane appearing/disappearing) builds the whole
  // other region from the plane table, switches DISPLIST1 to it and waits
  // for the next frame, so a list is never rebuilt while the HVS walks it.
  uint32 act;
  int committing;
};

static struct vc4_native_state native;

static inline uint32
hvs_read(uint32 off)
{
  return *(volatile uint32 *)(VC4_HVS_BASE + off);
}

// Under vpu-boot every ARM CPU store to the HVS (registers and display-list
// RAM alike) stalls the core for good, while reads work, CPU stores to
// PV2/HDMI work, and DMA stores to the HVS work (board probe, 21855f8).
// hvsdma=1 (the default under vpu-boot) sends every HVS store through a DMA
// channel (bcm2835_dma_store); hvsdma=0 keeps CPU stores.  Each store is
// synchronous, so the order of stores (control words last) is kept.
static int hvs_dma;
static int hvs_dma_fail;
// vc4flipvbl=1: DISPLIST1 is written in the PV2 VFP IRQ (see commit_locked).
static int flip_vbl;
// Flip diagnostics: where in the frame DISPLIST1 was written and whether the
// HVS was already walking the new list 50 us later (mid-frame switch).
static uint32 flip_diag_n, flip_diag_mid;

static uint32
hvs_line(void)
{
  return hvs_read(HVS_DISPSTAT1) & 0xfffU;    // HVS4 DISPSTATX_LINE
}

static void
hvs_store(uint32 off, const uint32 *v, int n)
{
  if(bcm2835_dma_store(0x7e400000U + off, v, n) < 0)
    hvs_dma_fail++;
}

static inline void
hvs_write(uint32 off, uint32 value)
{
  if(hvs_dma){
    hvs_store(off, &value, 1);
    return;
  }
  *(volatile uint32 *)(VC4_HVS_BASE + off) = value;
}

// Display-list RAM word `i` (0..4095).
static inline void
dl_w(uint32 i, uint32 v)
{
  if(hvs_dma){
    hvs_store(HVS_DLIST_START + 4 * i, &v, 1);
    return;
  }
  ((volatile uint32 *)(VC4_HVS_BASE + HVS_DLIST_START))[i] = v;
}

// `n` consecutive display-list words from `i`; one DMA transfer.
static void
dl_wn(uint32 i, const uint32 *v, int n)
{
  if(hvs_dma){
    hvs_store(HVS_DLIST_START + 4 * i, v, n);
    return;
  }
  for(int k = 0; k < n; k++)
    ((volatile uint32 *)(VC4_HVS_BASE + HVS_DLIST_START))[i + k] = v[k];
}

static inline uint32
pv_read(uint32 off)
{
  return *(volatile uint32 *)(VC4_PV2_BASE + off);
}

static inline void
pv_write(uint32 off, uint32 value)
{
  *(volatile uint32 *)(VC4_PV2_BASE + off) = value;
}

static void
cache_clean_range(void *buf, uint64 len)
{
  uint64 p = (uint64)buf & ~63ULL;
  uint64 end = ((uint64)buf + len + 63) & ~63ULL;

  for(; p < end; p += 64)
    asm volatile("dc cvac, %0" :: "r"(p) : "memory");
  asm volatile("dsb sy" ::: "memory");
}

static uint32
hvs_frame_count(void)
{
  // BCM2835/6/7 HVS4: FIFO 1 frame counter is DISPSTAT1[17:12].
  return (hvs_read(HVS_DISPSTAT1) >> 12) & 0x3fU;
}

static int
wait_frame_change(uint32 before)
{
  uint64 deadline = r_cntvct_el0() + r_cntfrq_el0() / 5;

  while(hvs_frame_count() == before){
    if(r_cntvct_el0() >= deadline)
      return -1;
    asm volatile("yield" ::: "memory");
  }
  return 0;
}

static int
wait_pv_clear(uint32 off, uint32 mask)
{
  // VIDEN only drops at the end of the current frame: allow three 60 Hz
  // frames (10 ms was shorter than one frame and failed on real hardware).
  uint64 deadline = r_cntvct_el0() + r_cntfrq_el0() / 20;

  while(pv_read(off) & mask){
    if(r_cntvct_el0() >= deadline)
      return -1;
    asm volatile("yield" ::: "memory");
  }
  return 0;
}

// Display-list memory words 0..63 (vpu-boot's list and ours).
static void
vc4_dump_dlist(const char *when)
{
  volatile uint32 *dlist = (volatile uint32 *)(VC4_HVS_BASE +
                                               HVS_DLIST_START);

  printf("vc4-dlist %s:", when);
  for(int i = 0; i < 64; i++){
    if(i % 8 == 0)
      printf("\nvc4-dlist %d:", i);
    printf(" %x", dlist[i]);
  }
  if(vc4_dlbase >= 64){
    for(uint32 i = 0; i < VC4_DLSPAN; i++){
      if(i % 8 == 0)
        printf("\nvc4-dlist %d:", vc4_dlbase + i);
      printf(" %x", dlist[vc4_dlbase + i]);
    }
  }
  printf("\n");
}

// vpu-boot hang trace (vpunative=1): every step prints one line and waits
// for the UART to drain, so the last line before a hang names the step.
static void
vstep(const char *what, uint32 arg)
{
  if(!mbox_is_vpu_boot())
    return;
  printf("vc4-step: %s %x (t=%d ms)\n", what, arg,
         (int)(r_cntvct_el0() / (r_cntfrq_el0() / 1000)));
  uart_drain();
}

// The 6095c2a hang came "a few seconds" after the write: stay here for
// `secs` seconds with a line per second, so a delayed hang is seen too.
static void
vwatch(const char *after, int secs)
{
  if(!mbox_is_vpu_boot())
    return;
  for(int i = 1; i <= secs; i++){
    uint64 end = r_cntvct_el0() + r_cntfrq_el0();
    while(r_cntvct_el0() < end)
      ;
    printf("vc4-step: alive %ds after %s, DISPSTAT=%x DISPSTAT1=%x\n", i,
           after, hvs_read(HVS_DISPSTAT), hvs_read(HVS_DISPSTAT1));
    uart_drain();
  }
}

static uint32
parse_num(const char *s)
{
  uint32 v = 0;
  int hex = s[0] == '0' && (s[1] == 'x' || s[1] == 'X');

  for(s += hex ? 2 : 0; *s; s++){
    int d;
    if(*s >= '0' && *s <= '9')
      d = *s - '0';
    else if(hex && *s >= 'a' && *s <= 'f')
      d = *s - 'a' + 10;
    else if(hex && *s >= 'A' && *s <= 'F')
      d = *s - 'A' + 10;
    else
      break;
    v = v * (hex ? 16 : 10) + d;
  }
  return v;
}

// Where our two lists go (31 words from vc4_dlbase).  Under start.elf the
// firmware writes display-list words we thought were free (32..62 were
// rewritten 5-24 times per 5 s on the board), so before writing anything
// sample the whole 4096-word SRAM for `VC4_DL_SAMPLE` frames: every word
// that changes, and every list DISPLIST0/1/2 points at (128 words from
// there), is the firmware's.  Pick the highest 16-aligned window that is
// clear with a 16-word margin either side.  vc4dlbase=N (decimal or 0x..)
// overrides; vpu-boot keeps the default (its lists are written by us).
#define VC4_DL_SAMPLE 60
static uint32 dl_snap[VC4_DL_WORDS];
static uint32 dl_changed[VC4_DL_WORDS / 32], dl_used[VC4_DL_WORDS / 32];

static void
dl_mark(uint32 *bm, uint32 from, uint32 n)
{
  for(uint32 i = from; i < from + n && i < VC4_DL_WORDS; i++)
    bm[i / 32] |= 1U << (i % 32);
}

static int
dl_bit(uint32 *bm, uint32 i)
{
  return (bm[i / 32] >> (i % 32)) & 1;
}

static void
dl_mark_lists(void)
{
  dl_mark(dl_used, hvs_read(HVS_DISPLIST0) & 0xfff, 128);
  dl_mark(dl_used, hvs_read(HVS_DISPLIST1) & 0xfff, 128);
  dl_mark(dl_used, hvs_read(HVS_DISPLIST2) & 0xfff, 128);
}

static void
pick_dlist_base(void)
{
  volatile uint32 *dl = (volatile uint32 *)(VC4_HVS_BASE + HVS_DLIST_START);
  char o[16];

  if(cmdline_get("vc4dlbase", o, sizeof(o))){
    uint32 v = parse_num(o);
    if(v >= 32 && v + VC4_DLSPAN <= VC4_DL_WORDS){
      vc4_dlbase = v;
      printf("vc4-native: display lists at %x and %x (vc4dlbase)\n",
             VC4_DLIST0, VC4_DLIST1);
      return;
    }
    printf("vc4-native: vc4dlbase=%s out of range (32..%d), ignored\n", o,
           VC4_DL_WORDS - VC4_DLSPAN);
  }
  if(mbox_is_vpu_boot())
    return;
#ifdef VC4_NATIVE_DLHIGH
  return;
#endif
  memset(dl_changed, 0, sizeof(dl_changed));
  memset(dl_used, 0, sizeof(dl_used));
  dl_mark(dl_used, 0, 32);                      // firmware reservation
  for(uint32 i = 0; i < VC4_DL_WORDS; i++)
    dl_snap[i] = dl[i];
  dl_mark_lists();
  int frames = 0;
  for(; frames < VC4_DL_SAMPLE; frames++){
    if(wait_frame_change(hvs_frame_count()) < 0)
      break;
    for(uint32 i = 0; i < VC4_DL_WORDS; i++){
      uint32 v = dl[i];
      if(v != dl_snap[i]){
        dl_changed[i / 32] |= 1U << (i % 32);
        dl_snap[i] = v;
      }
    }
    dl_mark_lists();
  }
  // Report changed words as ranges.
  int nchanged = 0, nranges = 0;
  printf("vc4-native: dlist RAM sampled %d frames; changed words:", frames);
  for(uint32 i = 0; i < VC4_DL_WORDS; i++){
    if(!dl_bit(dl_changed, i))
      continue;
    uint32 j = i;
    while(j + 1 < VC4_DL_WORDS && dl_bit(dl_changed, j + 1))
      j++;
    nchanged += j - i + 1;
    if(nranges++ < 12)
      printf(" %x-%x", i, j);
    i = j;
  }
  printf("%s (%d words, %d ranges); DISPLIST0/1/2 now %x/%x/%x\n",
         nranges > 12 ? " ..." : "", nchanged, nranges,
         hvs_read(HVS_DISPLIST0), hvs_read(HVS_DISPLIST1),
         hvs_read(HVS_DISPLIST2));
  for(uint32 b = (VC4_DL_WORDS - VC4_DLSPAN - 16) & ~15U; b >= 48; b -= 16){
    int clear = 1;
    for(uint32 i = b - 16; i < b + VC4_DLSPAN + 16 && i < VC4_DL_WORDS; i++)
      if(dl_bit(dl_changed, i) || dl_bit(dl_used, i)){
        clear = 0;
        break;
      }
    if(clear){
      vc4_dlbase = b;
      printf("vc4-native: display lists at %x and %x (auto; vc4dlbase=N "
             "overrides)\n", VC4_DLIST0, VC4_DLIST1);
      return;
    }
  }
  printf("vc4-native: no untouched dlist window found; lists stay at %x\n",
         VC4_DLIST0);
}

static void
dl_put(volatile uint32 *dlist, uint32 i, uint32 v)
{
  vstep("dlist write word", i);
  if(hvs_dma)
    dl_w((uint32)(dlist - (volatile uint32 *)(VC4_HVS_BASE + HVS_DLIST_START)) + i, v);
  else
    dlist[i] = v;
  asm volatile("dsb sy" ::: "memory");
}

static int
ctx_word(uint32 i)
{
  // HVS context words (written by the HVS itself while it scans a plane):
  // word 3 and 5 of each 7-word unity plane, primary and cursor.
  return i < VC4_LIST_SPAN &&
         (i % VC4_DLIST_WORDS == 3 || i % VC4_DLIST_WORDS == 5);
}

// Remember what our list `index` holds now, for repair_own_lists().
static void
own_shadow(uint32 index)
{
  volatile uint32 *dl = (volatile uint32 *)(VC4_HVS_BASE + HVS_DLIST_START);
  int k;

  if(index == VC4_DLIST0)
    k = 0;
  else if(index == VC4_DLIST1)
    k = 1;
  else
    return;
  for(uint32 i = 0; i <= VC4_LIST_SPAN; i++)
    native.shadow[k][i] = dl[index + i];
  native.shadow_ok[k] = 1;
}

static void
write_dlist(uint32 index, uint64 pa)
{
  volatile uint32 *dlist = (volatile uint32 *)(VC4_HVS_BASE +
                                               HVS_DLIST_START);

#ifdef VC4_NATIVE_DLEND
  // make VC4NATIVE=dlend (debug): write only an END word, no plane.
  (void)pa;
  dl_put(dlist, index, HVS_CTL_END);
  return;
#endif
  // XRGB8888 in CPU memory is ABGR byte order from the HVS point of view.
  dl_put(dlist, index + 0, HVS_CTL_VALID | HVS_CTL_SIZE(VC4_DLIST_WORDS) |
                           HVS_CTL_ORDER_ABGR | HVS_CTL_EXPAND |
                           HVS_CTL_UNITY | HVS_FMT_RGBA8888);
  dl_put(dlist, index + 1, HVS_POS0_ALPHA); // x=0, y=0, fixed alpha=255
  dl_put(dlist, index + 2, HVS_POS2_FIXED | (VC4_HEIGHT << 16) | VC4_WIDTH);
  dl_put(dlist, index + 3, 0xc0c0c0c0U);  // context word, owned by the HVS
  dl_put(dlist, index + 4, 0xc0000000U | (uint32)pa);
  dl_put(dlist, index + 5, 0xc0c0c0c0U);  // pointer context word
  dl_put(dlist, index + 6, VC4_PITCH);
  dl_put(dlist, index + VC4_CURSOR_OFF, HVS_CTL_END);  // no cursor plane yet
  if(index == VC4_DLIST0 || index == VC4_DLIST1){
    int k = index == VC4_DLIST1;
    native.list_off[k][VC4_PLANE_PRIMARY] = 0;
    native.list_off[k][VC4_PLANE_CURSOR] = -1;
    native.list_off[k][VC4_PLANE_OVERLAY] = -1;
  }
  own_shadow(index);
}

// The 7 words of plane `p` for scanout slot `slot`, clipped to the screen
// as Linux vc4_plane_setup_clipping_and_scaling() does: the HVS takes no
// negative position and no plane past the active area, so a plane hanging
// off the left/top edge starts further into its image (pointer moved by
// the clipped columns/lines) and is narrower/shorter.  Context words get
// the c0c0c0c0 placeholder; returns 0 if nothing of the plane is visible.
static int
plane_words(const struct vc4_plane *p, uint32 slot, uint32 *e)
{
  int x = p->x, y = p->y, w = (int)p->w, h = (int)p->h;
  uint64 pa = p->pa[slot < 2 ? slot : 0];

  if(!p->enabled || pa == 0)
    return 0;
  if(x < 0){
    pa += (uint64)(-x) * 4;
    w += x;
    x = 0;
  }
  if(y < 0){
    pa += (uint64)(-y) * p->pitch;
    h += y;
    y = 0;
  }
  if(x + w > (int)VC4_WIDTH)
    w = (int)VC4_WIDTH - x;
  if(y + h > (int)VC4_HEIGHT)
    h = (int)VC4_HEIGHT - y;
  if(w <= 0 || h <= 0)
    return 0;
  e[0] = p->ctl;
  e[1] = HVS_POS0_ALPHA | ((uint32)y << 12) | (uint32)x;
  e[2] = p->pos2 | ((uint32)h << 16) | (uint32)w;
  e[3] = 0xc0c0c0c0U;
  e[4] = 0xc0000000U | (uint32)pa;
  e[5] = 0xc0c0c0c0U;
  e[6] = p->pitch;
  return 1;
}

static void
plane_table_init(void)
{
  struct vc4_plane *p = &native.planes[VC4_PLANE_PRIMARY];

  memset(native.planes, 0, sizeof(native.planes));
  p->enabled = 1;
  p->w = VC4_WIDTH;
  p->h = VC4_HEIGHT;
  p->pa[0] = native.scanout_pa;
  p->pa[1] = native.scanout_pa + VC4_FRAME_BYTES;
  p->pitch = VC4_PITCH;
  // XRGB8888 in CPU memory is ABGR byte order from the HVS point of view.
  p->ctl = HVS_CTL_VALID | HVS_CTL_SIZE(VC4_DLIST_WORDS) | HVS_CTL_ORDER_ABGR |
           HVS_CTL_EXPAND | HVS_CTL_UNITY | HVS_FMT_RGBA8888;
  p->pos2 = HVS_POS2_FIXED;
  p = &native.planes[VC4_PLANE_CURSOR];
  // Premultiplied ARGB, per-pixel alpha over the primary plane.
  p->ctl = HVS_CTL_VALID | HVS_CTL_SIZE(VC4_DLIST_WORDS) | HVS_CTL_ORDER_ABGR |
           HVS_CTL_UNITY | HVS_FMT_RGBA8888;
  p->pos2 = HVS_POS2_PREMULT;
  p = &native.planes[VC4_PLANE_OVERLAY];
  // COLORREF pixels (0x00BBGGRR, DRM XBGR8888), opaque: fixed alpha.
  p->ctl = HVS_CTL_VALID | HVS_CTL_SIZE(VC4_DLIST_WORDS) | HVS_CTL_ORDER_ARGB |
           HVS_CTL_EXPAND | HVS_CTL_UNITY | HVS_FMT_RGBA8888;
  p->pos2 = HVS_POS2_FIXED;
  native.ovl_cur = -1;
  for(int k = 0; k < 2; k++){
    native.list_off[k][VC4_PLANE_PRIMARY] = 0;
    native.list_off[k][VC4_PLANE_CURSOR] = -1;
    native.list_off[k][VC4_PLANE_OVERLAY] = -1;
  }
  native.act = 0;
}

static inline uint32
list_base(uint32 k)
{
  return k ? VC4_DLIST1 : VC4_DLIST0;
}

// Build list region `k` (not on screen) from the plane table, the primary
// plane showing scanout slot `slot`.  Nobody scans it, so every word,
// context words included, is written; control words last all the same.
static const int plane_zorder[VC4_LIST_PLANES] = {
  VC4_PLANE_PRIMARY, VC4_PLANE_OVERLAY, VC4_PLANE_CURSOR
};

static void
build_list(uint32 k, uint32 slot)
{
  uint32 w[VC4_LIST_PLANES * VC4_DLIST_WORDS + 1], n = 0, index = list_base(k);

  for(int i = 0; i < VC4_LIST_PLANES; i++){
    int pl = plane_zorder[i];
    native.list_off[k][pl] = -1;
    if(plane_words(&native.planes[pl], slot, w + n)){
      native.list_off[k][pl] = (int)n;
      n += VC4_DLIST_WORDS;
    }
  }
  w[n] = HVS_CTL_END;
  for(uint32 i = 0; i <= n; i++)
    if(i == n || i % VC4_DLIST_WORDS != 0)
      dl_w(index + i, w[i]);
  asm volatile("dsb sy" ::: "memory");
  for(uint32 i = n; i >= VC4_DLIST_WORDS; i -= VC4_DLIST_WORDS)
    dl_w(index + i - VC4_DLIST_WORDS, w[i - VC4_DLIST_WORDS]);
  asm volatile("dsb sy" ::: "memory");
  own_shadow(index);
}

static void
save_registers(void)
{
  native.old_dispctrl = hvs_read(HVS_DISPCTRL);
  native.old_displist = hvs_read(HVS_DISPLIST1);
  native.old_chctrl = hvs_read(HVS_DISPCTRL1);
  native.old_bkgnd = hvs_read(HVS_DISPBKGND1);
  native.old_base = hvs_read(HVS_DISPBASE1);
  native.old_pv_control = pv_read(PV_CONTROL);
  native.old_pv_vcontrol = pv_read(PV_V_CONTROL);
  native.old_pv_horza = pv_read(PV_HORZA);
  native.old_pv_horzb = pv_read(PV_HORZB);
  native.old_pv_verta = pv_read(PV_VERTA);
  native.old_pv_vertb = pv_read(PV_VERTB);
}

static void
restore_registers(void)
{
  pv_write(PV_INTEN, 0);
  pv_write(PV_CONTROL, native.old_pv_control & ~PV_EN);
  pv_write(PV_V_CONTROL, native.old_pv_vcontrol & ~PV_VIDEN);
  hvs_write(HVS_DISPCTRL1, 0);
  hvs_write(HVS_DISPBASE1, native.old_base);
  hvs_write(HVS_DISPBKGND1, native.old_bkgnd);
  hvs_write(HVS_DISPLIST1, native.old_displist);
  hvs_write(HVS_DISPCTRL1, native.old_chctrl);
  hvs_write(HVS_DISPCTRL, native.old_dispctrl);
  pv_write(PV_HORZA, native.old_pv_horza);
  pv_write(PV_HORZB, native.old_pv_horzb);
  pv_write(PV_VERTA, native.old_pv_verta);
  pv_write(PV_VERTB, native.old_pv_vertb);
  pv_write(PV_CONTROL, native.old_pv_control);
  pv_write(PV_V_CONTROL, native.old_pv_vcontrol);
  asm volatile("dsb sy" ::: "memory");
}

static void
program_hvs(void)
{
  uint32 bkgnd;

  hvs_write(HVS_DISPCTRL1, 0);
  hvs_write(HVS_DISPCTRL1, HVS_CH_RESET);
  hvs_write(HVS_DISPCTRL1, 0);

  // HVS4 has a 20736-pixel Composite Output Buffer.  Match Linux's split:
  // FIFO2=0..6143, FIFO1=6144..12287, FIFO0=12288..20735.
  hvs_write(HVS_DISPBASE1, (12287U << 16) | 6144U);
  bkgnd = native.old_bkgnd | HVS_AUTOHS;
  bkgnd &= ~HVS_INTERLACE;
  hvs_write(HVS_DISPBKGND1, bkgnd);
  hvs_write(HVS_DISPLIST1, VC4_DLIST0);
  hvs_write(HVS_DISPCTRL, native.old_dispctrl | HVS_GLOBAL_ENABLE);
  hvs_write(HVS_DISPCTRL1, HVS_CH_ENABLE |
                              (VC4_WIDTH << 12) | VC4_HEIGHT);
}

// HDMI_FIFO_CTL (HDMI core + 0x5c), Linux vc4_hdmi_recenter_fifo().
#define VC4_HDMI_FIFO_CTL  (PERIPHERAL_BASE + 0x0090205cUL)
#define HDMI_FIFO_RECENTER      (1U << 6)
#define HDMI_FIFO_RECENTER_DONE (1U << 14)

static int
hdmi_recenter_fifo(void)
{
  volatile uint32 *r = (volatile uint32 *)VC4_HDMI_FIFO_CTL;
  uint32 v = *r & ~HDMI_FIFO_RECENTER;
  uint64 end = r_cntvct_el0() + r_cntfrq_el0() / 50;

  *r = v;
  *r = v | HDMI_FIFO_RECENTER;
  asm volatile("dsb sy" ::: "memory");
  while((*r & HDMI_FIFO_RECENTER_DONE) == 0)
    if(r_cntvct_el0() >= end)
      return -1;
  return 0;
}

// Restart PV2 in the mode it already has (timings and pixel clock as the
// firmware left them), in the order Linux vc4_crtc_atomic_enable() uses
// around an HVS channel (re)start: video off, FIFO cleared, the HVS channel
// already enabled by the caller, then PV enable and VIDEN, then the HDMI
// pixel FIFO recentred.  After NOTIFY_DISPLAY_DONE start.elf puts HVS
// channel 1 into reset (DISPCTRL1 bit 30); reprogramming only the HVS left
// it stopped with its FIFO full (DISPSTAT1=0x200260ac) and no PV2 vblank.
static void
pv_restart(const char *why)
{
  uint32 ctl = native.old_pv_control, vctl = native.old_pv_vcontrol;

  pv_write(PV_V_CONTROL, vctl & ~PV_VIDEN);
  pv_write(PV_CONTROL, ctl & ~PV_EN);
  (void)wait_pv_clear(PV_V_CONTROL, PV_VIDEN);
  pv_write(PV_CONTROL, (ctl & ~PV_EN) | PV_FIFO_CLR);
  pv_write(PV_CONTROL, (ctl & ~PV_FIFO_CLR) | PV_EN);
  pv_write(PV_V_CONTROL, vctl | PV_VIDEN);
  asm volatile("dsb sy" ::: "memory");
  int rc = hdmi_recenter_fifo();
  printf("vc4-native: PV2 restarted (%s): ctl=%x vctl=%x stat=%x, HDMI "
         "FIFO recenter %s (%x)\n", why, pv_read(PV_CONTROL),
         pv_read(PV_V_CONTROL), pv_read(PV_STAT), rc == 0 ? "ok" : "timeout",
         *(volatile uint32 *)VC4_HDMI_FIFO_CTL);
}

static int
program_pixel_valve(void)
{
  // 640x480@60 timing.  The firmware allocation has already selected the
  // matching HDMI pixel clock and PHY mode; PV2 and everything upstream are
  // now programmed directly by the kernel.
  pv_write(PV_V_CONTROL, native.old_pv_vcontrol & ~PV_VIDEN);
  pv_write(PV_CONTROL, native.old_pv_control & ~PV_EN);
  if(wait_pv_clear(PV_V_CONTROL, PV_VIDEN) < 0){
    printf("vc4-native: PV2 VIDEN did not clear (VCTL=%x)\n",
           pv_read(PV_V_CONTROL));
    return -1;
  }
  pv_write(PV_CONTROL, (native.old_pv_control & ~PV_EN) | PV_FIFO_CLR);
  // Linux does not wait for FIFO_CLR; the write below drops it anyway.
  (void)wait_pv_clear(PV_CONTROL, PV_FIFO_CLR);
  pv_write(PV_HORZA, (48U << 16) | 96U);  // back porch | hsync
  pv_write(PV_HORZB, (16U << 16) | VC4_WIDTH); // front porch | active
  pv_write(PV_VERTA, (33U << 16) | 2U);  // back porch | vsync
  pv_write(PV_VERTB, (10U << 16) | VC4_HEIGHT); // front porch | active
  pv_write(PV_VSYNCD_EVEN, 0);
  pv_write(PV_CONTROL, PV_FIFO_LEVEL(45) | PV_CLR_AT_START |
                        PV_UNDERFLOW | PV_WAIT_HSTART | PV_CLK_HDMI);
  pv_write(PV_CONTROL, pv_read(PV_CONTROL) | PV_EN);
  pv_write(PV_V_CONTROL, PV_CONTINUOUS | PV_VIDEN);
  asm volatile("dsb sy" ::: "memory");
  return 0;
}

// Display clock/power/HDMI/PV2/HVS registers as the boot firmware left them.
// Run once under start.elf and once under vpu-boot: the start.elf values are
// what vpu-boot/display_vpu.py has to reproduce.
static void
vc4_dump_display_regs(void)
{
  static const struct { const char *name; uint32 off; } r[] = {
    { "PM_HDMI", 0x100058 }, { "A2W_XOSC", 0x102190 },
    { "CM_HSMCTL", 0x101088 }, { "CM_HSMDIV", 0x10108c },
    { "CM_PLLH", 0x101110 }, { "CM_LOCK", 0x101114 },
    { "PLLH_ANA0", 0x102070 }, { "PLLH_ANA1", 0x102074 },
    { "PLLH_ANA2", 0x102078 }, { "PLLH_ANA3", 0x10207c },
    { "PLLH_CTRL", 0x102160 }, { "PLLH_FRAC", 0x102260 },
    { "PLLH_AUX", 0x102360 }, { "PLLH_RCAL", 0x102460 },
    { "PLLH_PIX", 0x102560 }, { "PLLH_STS", 0x102660 },
    { "A2W_HDMI0", 0x102080 }, { "A2W_HDMI1", 0x102084 },
    { "A2W_HDMI2", 0x102088 }, { "A2W_HDMI3", 0x10208c },
    { "HD_M_CTL", 0x80800c }, { "HD_VID_CTL", 0x808038 },
    { "HD_CSC_CTL", 0x808040 },
    { "HDMI_REV", 0x902000 }, { "HDMI_SWRST", 0x902004 },
    { "HDMI_HOTPLUG", 0x90200c }, { "HDMI_FIFO", 0x90205c },
    { "HDMI_RAMPKT", 0x9020a0 }, { "HDMI_SCHED", 0x9020c0 },
    { "HDMI_HORZA", 0x9020c4 }, { "HDMI_HORZB", 0x9020c8 },
    { "HDMI_VERTA0", 0x9020cc }, { "HDMI_VERTB0", 0x9020d0 },
    { "HDMI_MISC", 0x9020e4 },
    { "PHY_RST", 0x9022c0 }, { "PHY_CTL0", 0x9022c4 },
    { "PHY_2C8", 0x9022c8 }, { "PHY_2CC", 0x9022cc },
    { "PHY_2D0", 0x9022d0 }, { "PHY_2D4", 0x9022d4 },
    { "PHY_2D8", 0x9022d8 }, { "PHY_2DC", 0x9022dc },
    { "PV2_CTL", 0x807000 }, { "PV2_VCTL", 0x807004 },
    { "PV2_HORZA", 0x80700c }, { "PV2_HORZB", 0x807010 },
    { "PV2_VERTA", 0x807014 }, { "PV2_VERTB", 0x807018 },
    { "PV2_STAT", 0x80702c },
    { "HVS_CTRL", 0x400000 }, { "HVS_ECTRL", 0x40000c },
    { "HVS_LIST1", 0x400024 }, { "HVS_CTRL1", 0x400050 },
    { "HVS_BKGND1", 0x400054 }, { "HVS_STAT1", 0x400058 },
    { "HVS_BASE1", 0x40005c },
    // Power domains and clocks around the HDMI core, to compare vpu-boot
    // with start.elf while the core still reads back "dbus".
    { "PM_USB", 0x10005c }, { "PM_IMAGE", 0x100108 },
    { "PM_GRAFX", 0x10010c }, { "PM_PROC", 0x100110 },
    { "CM_VPUCTL", 0x101008 }, { "CM_VPUDIV", 0x10100c },
    { "CM_PERIICTL", 0x101020 }, { "CM_PERIIDIV", 0x101024 },
    { "CM_PLLC", 0x101108 }, { "CM_PLLD", 0x10110c },
    { "PLLC_PER", 0x102520 }, { "PLLD_PER", 0x102540 },
    { "PLLD_CTRL", 0x102140 }, { "PLLC_CORE0", 0x102620 },
    { "HD_HOTPLUG?", 0x808008 }, { "HD_MAI_CTL", 0x808014 },
    // PLLA: locked under start.elf (CM_LOCK bit 0/8), untouched by vpu-boot.
    { "CM_PLLA", 0x101104 }, { "PLLA_CTRL", 0x102100 },
    { "PLLA_FRAC", 0x102200 }, { "PLLA_ANA0", 0x102010 },
    { "PLLA_ANA1", 0x102014 }, { "PLLA_ANA2", 0x102018 },
    { "PLLA_ANA3", 0x10201c }, { "PLLA_DSI0", 0x102300 },
    { "PLLA_CORE", 0x102400 }, { "PLLA_PER", 0x102500 },
    { "PLLA_CCP2", 0x102600 },
    // All three HVS channels: which lists they scan and whether they run.
    { "HVS_EOLN", 0x400018 }, { "HVS_LIST0", 0x400020 },
    { "HVS_LIST2", 0x400028 }, { "HVS_LACT0", 0x400030 },
    { "HVS_LACT1", 0x400034 }, { "HVS_LACT2", 0x400038 },
    { "HVS_CTRL0", 0x400040 }, { "HVS_BKGND0", 0x400044 },
    { "HVS_STAT0", 0x400048 }, { "HVS_BASE0", 0x40004c },
    { "HVS_CTRL2", 0x400060 }, { "HVS_BKGND2", 0x400064 },
    { "HVS_STAT2", 0x400068 }, { "HVS_BASE2", 0x40006c },
    { "HVS_STAT", 0x400004 },
    // ARM-to-VC bridge set up by the boot code (bus-response mode bits
    // 2..4): ARM stores to HVS display-list RAM hang under vpu-boot only.
    { "ARM_C0", 0x00b000 }, { "ARM_C1", 0x00b440 },
  };

  printf("vc4-regs (%s):", mbox_is_vpu_boot() ? "vpu-boot" : "start.elf");
  for(int i = 0; i < NELEM(r); i++){
    if(i % 4 == 0)
      printf("\nvc4-regs:");
    printf(" %s=%x", r[i].name,
           *(volatile uint32 *)(PERIPHERAL_BASE + r[i].off));
  }
  printf("\n");
  // Whole register windows, nonzero words only, to diff vpu-boot against
  // start.elf: HD (0x7e808000), HDMI core (0x7e902000), PV2, HVS.
  static const struct { const char *name; uint32 off, len; } win[] = {
    { "HD", 0x808000, 0x100 }, { "HDMI", 0x902000, 0x400 }, { "HDMIPKT", 0x902400, 0xb4 },
    { "PV2", 0x807000, 0x40 }, { "HVS", 0x400000, 0x80 },
  };
  for(int w = 0; w < NELEM(win); w++){
    int n = 0;
    printf("vc4-win %s:", win[w].name);
    for(uint32 o = 0; o < win[w].len; o += 4){
      uint32 v = *(volatile uint32 *)(PERIPHERAL_BASE + win[w].off + o);
      if(v == 0)
        continue;
      if(n++ % 6 == 0)
        printf("\nvc4-win %s:", win[w].name);
      printf(" %x=%x", o, v);
    }
    printf("\n");
  }
  vc4_dump_dlist("before");
}

// start.elf's display manager keeps running after boot and flips
// DISPLIST1 between its own lists (0x664/0x994 at 720p).  Default (and
// vc4native=3): leave it running, take DISPLIST1 back every vblank and
// mirror our list into its two lists -- verified on the board (6b8994b:
// 1280x720, no flicker).
// vc4native=4 (experimental): tell the firmware first, as Linux vc4 does
// (RPI_FIRMWARE_NOTIFY_DISPLAY_DONE).  On the board start.elf then stops
// HVS channel 1 and PV2 never produces a frame again even after a PV2
// restart (PV_STAT=100): black screen.
static int
firmware_display_done(void)
{
  uint32 t[] = { 0x00030066, 0, 0 };     // NOTIFY_DISPLAY_DONE, no value
  char opt[4];

  if(!(cmdline_get("vc4native", opt, sizeof(opt)) && opt[0] == '4') ||
     (cmdline_get("vc4fwdone", opt, sizeof(opt)) && opt[0] == '0')){
    printf("vc4-native: firmware display left running (no "
           "NOTIFY_DISPLAY_DONE); DISPLIST1 re-asserted every vblank\n");
    return 0;
  }
  printf("vc4-native: vc4native=4 (experimental): NOTIFY_DISPLAY_DONE\n");
  int r = mbox_property_list(t, NELEM(t));
  // The firmware acts on it even when the reply looks odd: on the board the
  // check below failed, yet HVS channel 1 was disabled right after
  // (DISPSTAT1=0x32d0: mode 0, stopped at line 720).  Give it two frames,
  // then report what it left running.
  uint64 end = r_cntvct_el0() + r_cntfrq_el0() / 25;
  while(r_cntvct_el0() < end)
    ;
  printf("vc4-native: NOTIFY_DISPLAY_DONE r=%d resp=%x; HVS ch1 ctrl=%x "
         "stat=%x list=%x, PV2 ctl=%x vctl=%x stat=%x, HDMI fifo=%x\n", r,
         t[2], hvs_read(HVS_DISPCTRL1), hvs_read(HVS_DISPSTAT1),
         hvs_read(HVS_DISPLIST1), pv_read(PV_CONTROL), pv_read(PV_V_CONTROL),
         pv_read(PV_STAT), *(volatile uint32 *)VC4_HDMI_FIFO_CTL);
  // What else did the firmware switch off (pixel clock, HDMI core, PHY)?
  // Compare with the dump taken before the notify.
  if(cmdline_get("vc4regs", opt, sizeof(opt)) && opt[0] == '1'){
    printf("vc4-native: registers after NOTIFY_DISPLAY_DONE:\n");
    vc4_dump_display_regs();
  }
  return 1;
}

// Watch DISPLIST1 for a few frames after the switch: something else (the
// firmware) writing it back means the takeover did not stick.
static int
list_sticks(uint32 want)
{
  for(int i = 0; i < 8; i++){
    uint32 before = hvs_frame_count();
    (void)wait_frame_change(before);
    uint32 l = hvs_read(HVS_DISPLIST1);
    if(l != want){
      if(native.sticky)
        printf("vc4-native: firmware flipped DISPLIST1 to %x after %d "
               "frames (expected; taken back every vblank)\n", l, i + 1);
      else
        printf("vc4-native: DISPLIST1 rewritten to %x after %d frames "
               "(LACT1=%x); firmware still drives the HVS\n", l, i + 1,
               hvs_read(HVS_DISPLACT1));
      return -1;
    }
  }
  return 0;
}

static int native_probe;        // vc4native=2
static int native_vpu_ok;        // vpunative=1: take over under vpu-boot
static int native_vpu_ectrl;     // vpuectrl=: DISPECTRL fix before the list

void
vc4_native_allow_vpu_boot(int ectrl)
{
  native_vpu_ok = 1;
  native_vpu_ectrl = ectrl;
}

// start.elf leaves DISPECTRL = 0x71bf0000; vpu-boot leaves the reset value
// 0x813f0000.  Bit 31 is SCALER_DISPECTRL_SECURE_MODE in Linux vc4_regs.h:
// suspected to make the HVS refuse the ARM's (non-secure) stores to
// display-list RAM, which then never complete.  1: clear bit 31 only;
// 2: the whole start.elf value.  Called before the first list store.
//
// Board, ab82595 (vpu-boot, DISPECTRL=0x813f0000): the ARM store to
// DISPECTRL itself never completed -- that CPU stopped on it while the other
// cores (shell) went on.  So with bit 31 set the HVS takes no ARM store at
// all, registers included, and the ARM cannot clear the bit: only the VPU
// can (vpu-boot/bisect/bootcode-ectrl.bin).  Hence: with bit 31 set and
// vpuectrl=0 the takeover is refused before any store (returns -1, the
// VPU-written list stays); vpuectrl=1/2 still try the store, to confirm.
// Since 9aa46a3 the HVS stores go through DMA channel 5 under vpu-boot, so
// with bit 31 set and vpuectrl=0 we clear it by DMA instead of refusing.
static int
vpu_ectrl_fix(void)
{
  uint32 v, nv;

  if(!mbox_is_vpu_boot())
    return 0;
  v = hvs_read(HVS_DISPECTRL);
  vstep("DISPECTRL was", v);
  printf("vc4-native: vpu-boot DISPECTRL=%x (bit31 SECURE_MODE %s), "
         "vpuectrl=%d\n", v, (v >> 31) ? "set" : "clear", native_vpu_ectrl);
  if(native_vpu_ectrl == 0){
#if !defined(VC4_NATIVE_DLRW) && !defined(VC4_NATIVE_HVSREG) && \
    !defined(VC4_NATIVE_NOWRITE)
    if((v >> 31) && !hvs_dma){
      printf("vc4-native: HVS in secure mode: ARM stores to it hang; not "
             "taking over (use bootcode-nosecure*.bin, or vpuectrl=1/2 to "
             "try)\n");
      return -1;
    }
    if(v >> 31){
      // HVS stores go through DMA (9aa46a3): a store the HVS refuses times
      // out in the DMA channel, it does not stop a CPU.  So the default
      // bootcode.bin (bit 31 set) needs no special build any more: clear
      // the bit by DMA, and only give up if that does not stick.
      uint32 before = hvs_dma_fail;
      hvs_write(HVS_DISPECTRL, v & ~(1U << 31));
      asm volatile("dsb sy" ::: "memory");
      uint32 now = hvs_read(HVS_DISPECTRL);
      printf("vc4-native: DISPECTRL bit31 cleared by DMA: %x -> %x\n", v, now);
      if(hvs_dma_fail != before || (now >> 31)){
        printf("vc4-native: HVS stays in secure mode; not taking over (use "
               "bootcode-nosecure*.bin)\n");
        return -1;
      }
    }
#endif
    return 0;
  }
  nv = native_vpu_ectrl == 2 ? 0x71bf0000U : (v & ~(1U << 31));
  vstep("writing DISPECTRL", nv);
  hvs_write(HVS_DISPECTRL, nv);
  vstep("DISPECTRL store issued", 0);
  asm volatile("dsb sy" ::: "memory");
  vstep("DISPECTRL store completed (dsb)", 0);
  vstep("DISPECTRL now", hvs_read(HVS_DISPECTRL));
  vwatch("DISPECTRL write", 2);
  return 0;
}

static void fwlists_sync(void);

int
vc4_native_kms_init(const struct bcm2708_fb_info *firmware_mode,
                    struct bcm2708_fb_info *scanout)
{
  uint32 before;

  // The firmware fb only has to be 32 bpp: its size may differ from the
  // TV mode (start.elf scales a 640x480 fb up to 720p).  The scanout we
  // allocate follows PV2, not the firmware fb.
  if(firmware_mode == 0 || scanout == 0 ||
     firmware_mode->depth != VC4_DEPTH)
    return -1;

  initlock(&native.lock, "vc4-native");
#ifdef VC4_NATIVE_OFF
  // make VC4NATIVE=0 (debug): no takeover and no register reads at all (the
  // dump reads whole HDMI windows; rule out read side effects).  A
  // cmdline.txt switch cannot work here: the command line is read by rootdev
  // at initcall level 7, after vc4-kms.
  printf("vc4-native: disabled at build time (VC4NATIVE=0); no register access, firmware backend\n");
  return -1;
#endif
  // Staged switch for the board (vc4native=0 never gets here):
  //   vc4native=2  probe: checks, scanout alloc and our own (unused) dlist
  //                words only, then the firmware backend; no register write,
  //                no NOTIFY_DISPLAY_DONE.
  //   vc4regs=1    also dump ~100 PLL/HDMI/PV/HVS registers (was always on;
  //                reads of the HDMI block are suspected of side effects).
  {
    char o[4];
    native_probe = cmdline_get("vc4native", o, sizeof(o)) && o[0] == '2';
    if((cmdline_get("vc4regs", o, sizeof(o)) && o[0] == '1') ||
       (mbox_is_vpu_boot() && native_vpu_ok))
      vc4_dump_display_regs();
    if(native_probe)
      printf("vc4-native: vc4native=2, probe only (no register writes)\n");
  }
#ifndef VC4_NATIVE_FORCE
  // Under vpu-boot the VPU already runs HVS channel 1 + PV2 in this exact
  // 640x480 mode and serves pan (0x48009) and wait-vsync (0x4800E) itself,
  // so the native backend gains nothing.  Worse, on the board any ARM write
  // to HVS display-list RAM (even an unused list at word 1024) hard-hangs
  // the system a few seconds later.  Stay on the mailbox backend;
  // make VC4NATIVE=force overrides this for debugging.
  if(mbox_is_vpu_boot() && !native_vpu_ok){
    printf("vc4-native: vpu-boot drives HVS/PV2; using its mailbox backend\n");
    return -1;
  }
#endif
  if(mbox_is_vpu_boot()){
    char o[4];
    printf("vc4-native: taking over under vpu-boot (experimental)\n");
#if !defined(VC4_NATIVE_DLRW) && !defined(VC4_NATIVE_HVSREG)
    hvs_dma = !(cmdline_get("hvsdma", o, sizeof(o)) && o[0] == '0');
#endif
    if(hvs_dma && !bcm2835_dma_store_available()){
      printf("vc4-native: no DMA store channel; HVS stores by the CPU\n");
      hvs_dma = 0;
    }
    printf("vc4-native: HVS stores by %s (hvsdma=%d)\n",
           hvs_dma ? "DMA channel 5" : "the CPU", hvs_dma);
    flip_vbl = cmdline_get("vc4flipvbl", o, sizeof(o)) && o[0] == '1';
    printf("vc4-native: page flips write DISPLIST1 %s (vc4flipvbl=%d)\n",
           flip_vbl ? "from the vblank IRQ" : "immediately", flip_vbl);
  }
  vstep("save_registers (reads HVS/PV2)", 0);
  save_registers();
  vstep("registers saved, DISPLIST1 was", native.old_displist);
  // QEMU's raspi3 framebuffer implements the mailbox path but not the VC4
  // HVS/PV blocks.  Zero control registers therefore select the safe firmware
  // fallback instead of writing into an unmodelled device.
  if((native.old_pv_control & PV_EN) == 0 ||
     (native.old_pv_vcontrol & PV_VIDEN) == 0){
    printf("vc4-native: PV2/HVS unavailable; using firmware backend\n");
    return -1;
  }
  // Take over in the mode PV2 already runs.  start.elf drives the TV in
  // its own mode (720p on the Hitachi) and scales the 640x480 firmware fb:
  // rewriting PV2 for 640x480 there dropped the picture (the pixel clock in
  // PLLH stays at 74.25 MHz), so any mode other than 640x480 keeps PV2, the
  // HVS channel setup and the clocks, and only swaps the display list.
  {
    uint32 hact = pv_read(PV_HORZB) & 0xffff, vact = pv_read(PV_VERTB) & 0xffff;
    uint32 chdim = hvs_read(HVS_DISPCTRL1);
    if(hact < 64 || vact < 64 || hact > VC4_MAX_WIDTH ||
       vact > VC4_MAX_HEIGHT || (hact & 1)){
      printf("vc4-native: PV2 runs %dx%d, not supported; using firmware "
             "backend\n", hact, vact);
      return -1;
    }
    native.width = hact;
    native.height = vact;
    native.light = hact != VC4_VGA_WIDTH || vact != VC4_VGA_HEIGHT;
    if(native.light &&
       (!(chdim & HVS_CH_ENABLE) || ((chdim >> 12) & 0xfff) != hact ||
        (chdim & 0xfff) != vact)){
      printf("vc4-native: HVS channel 1 is %x, not an enabled %dx%d channel;"
             " using firmware backend\n", chdim, hact, vact);
      return -1;
    }
    uint64 need = 2ULL * hact * 4 * vact;
    for(native.order = 0; ((uint64)PGSIZE << native.order) < need;
        native.order++)
      ;
  }

  vstep("alloc scanout, order", native.order);
  native.scanout_kva = __get_free_pages(VC4_SCANOUT_ORDER);
  if(native.scanout_kva == 0){
    printf("vc4-native: no %d KiB contiguous scanout block for %dx%d\n",
           (int)(VC4_SCANOUT_BYTES / 1024), native.width, native.height);
    return -1;
  }
  native.scanout_pa = V2P(native.scanout_kva);
#ifdef VC4_NATIVE_NOCLEAR
  printf("vc4-native: scanout block not cleared (VC4NATIVE=noclear)\n");
#else
  vstep("clear scanout pa", (uint32)native.scanout_pa);
  memset(native.scanout_kva, 0, VC4_SCANOUT_BYTES);
  vstep("clean scanout from dcache", 0);
  cache_clean_range(native.scanout_kva, VC4_SCANOUT_BYTES);
#endif
#ifdef VC4_NATIVE_PROBE
  // make VC4NATIVE=probe (debug): allocate and clear the scanout block as a
  // takeover would, then give it back and stay on the firmware backend.
  free_pages(native.scanout_kva, VC4_SCANOUT_ORDER);
  native.scanout_kva = 0;
  printf("vc4-native: probe only (alloc+clear pa=%p), firmware backend\n",
         native.scanout_pa);
  return -1;
#endif

#ifdef VC4_NATIVE_KEEP
  // make VC4NATIVE=keep (debug): like probe, but keep the block allocated
  // for good, to tell "a held 4 MiB block" from "native.active=1".
  printf("vc4-native: keep only (alloc+clear pa=%p, not freed), firmware backend\n",
         native.scanout_pa);
  native.scanout_kva = 0;
  return -1;
#endif

  if(vpu_ectrl_fix() < 0){
    free_pages(native.scanout_kva, VC4_SCANOUT_ORDER);
    native.scanout_kva = 0;
    return -1;
  }
  if(hvs_dma){
    // One harmless store (DISPBKGND1, its own value) before anything that
    // matters: if DMA cannot store to the HVS either, stay on the VPU list.
    uint32 v = hvs_read(HVS_DISPBKGND1);
    hvs_write(HVS_DISPBKGND1, v);
    vstep("DMA store test DISPBKGND1, reads", hvs_read(HVS_DISPBKGND1));
    if(hvs_dma_fail){
      printf("vc4-native: DMA store to the HVS failed; not taking over\n");
      hvs_dma = 0;
      free_pages(native.scanout_kva, VC4_SCANOUT_ORDER);
      native.scanout_kva = 0;
      return -1;
    }
  }
  pick_dlist_base();
  // Everything that can fail without touching the firmware's display is
  // checked first: once NOTIFY_DISPLAY_DONE is sent, start.elf stops HVS
  // channel 1, and a failed takeover after that left the TV black (the old
  // restore only put DISPLIST1 back).  Our lists must not overlap the one
  // the firmware is scanning.
  int fw_done = 0;
  if(native.old_displist < VC4_DLIST1 + VC4_LIST_SPAN + 1 &&
     native.old_displist + 2 * VC4_DLIST_WORDS + 1 > VC4_DLIST0){
    printf("vc4-native: firmware list at %x overlaps ours at %x; firmware "
           "backend\n", native.old_displist, VC4_DLIST0);
    free_pages(native.scanout_kva, VC4_SCANOUT_ORDER);
    native.scanout_kva = 0;
    return -1;
  }
#if defined(VC4_NATIVE_HVSREG) || defined(VC4_NATIVE_DLRW)
  if(mbox_is_vpu_boot()){
    // Minimal store experiments under vpu-boot; both store back the value
    // just read, so nothing changes on screen.  Then fall back to the
    // VPU-written list.
#ifdef VC4_NATIVE_HVSREG
    // make VC4NATIVE=hvsreg: bus probe, most harmless first.  Every write
    // stores back the value just read.  DMA writes come first: a DMA write
    // that never completes leaves only the DMA channel stuck, not the CPU.
    uint32 v, cs, dbg;
    int r;
    v = hvs_read(HVS_DISPBKGND1);
    r = bcm2835_dma_poke(0x7e400000U + HVS_DISPBKGND1, v, 100, &cs, &dbg);
    printf("vc4-probe: DMA write HVS DISPBKGND1=%x: %s cs=%x debug=%x, reads %x\n",
           v, r == 0 ? "done" : "TIMEOUT/ERROR", cs, dbg,
           hvs_read(HVS_DISPBKGND1));
    uart_drain();
    {
      volatile uint32 *dl = (volatile uint32 *)(VC4_HVS_BASE + HVS_DLIST_START);
      v = dl[VC4_DLIST0];
      r = bcm2835_dma_poke(0x7e400000U + HVS_DLIST_START + 4 * VC4_DLIST0, v,
                           100, &cs, &dbg);
      printf("vc4-probe: DMA write dlist word %d=%x: %s cs=%x debug=%x, reads %x\n",
             VC4_DLIST0, v, r == 0 ? "done" : "TIMEOUT/ERROR", cs, dbg,
             dl[VC4_DLIST0]);
      uart_drain();
    }
    v = pv_read(PV_INTEN);
    vstep("probe: CPU write PV2 INTEN (0x7e807024), value", v);
    pv_write(PV_INTEN, v);
    asm volatile("dsb sy" ::: "memory");
    vstep("probe: PV2 INTEN written, reads", pv_read(PV_INTEN));
    {
      volatile uint32 *hd = (volatile uint32 *)(PERIPHERAL_BASE + 0x808038UL);
      v = *hd;
      vstep("probe: CPU write HD VID_CTL (0x7e808038), value", v);
      *hd = v;
      asm volatile("dsb sy" ::: "memory");
      vstep("probe: HD VID_CTL written, reads", *hd);
    }
    v = hvs_read(HVS_DISPBKGND1);
    vstep("hvsreg: DISPBKGND1 read", v);
    *(volatile uint32 *)(VC4_HVS_BASE + HVS_DISPBKGND1) = v;   // CPU store
    asm volatile("dsb sy" ::: "memory");
    vstep("hvsreg: DISPBKGND1 written back, reads", hvs_read(HVS_DISPBKGND1));
    vwatch("HVS register store", 5);
#else
    // make VC4NATIVE=dlrw: one store to display-list RAM, word 32 (unused
    // by any channel), of the value it already holds.
    volatile uint32 *dl = (volatile uint32 *)(VC4_HVS_BASE + HVS_DLIST_START);
    uint32 v = dl[VC4_DLIST0];
    vstep("dlrw: dlist word 32 read", v);
    dl[VC4_DLIST0] = v;
    asm volatile("dsb sy" ::: "memory");
    vstep("dlrw: word 32 written back, reads", dl[VC4_DLIST0]);
    vwatch("dlist RAM store", 5);
#endif
    free_pages(native.scanout_kva, VC4_SCANOUT_ORDER);
    native.scanout_kva = 0;
    printf("vc4-native: store test done, no hang; VPU-written list stays\n");
    return -1;
  }
#endif
#if defined(VC4_NATIVE_NOWRITE)
  // make VC4NATIVE=nowrite (debug): leave HVS display-list memory alone.
  printf("vc4-native: display lists not written (VC4NATIVE=nowrite)\n");
  (void)write_dlist;
  if(mbox_is_vpu_boot()){
    // Under vpu-boot stop here: DISPLIST1 would point at words we did not
    // write.  Tests everything up to (not including) the first dlist store.
    vwatch("nowrite (no dlist store)", 5);
    free_pages(native.scanout_kva, VC4_SCANOUT_ORDER);
    native.scanout_kva = 0;
    printf("vc4-native: nowrite test done, no hang; VPU-written list stays\n");
    return -1;
  }
#elif defined(VC4_NATIVE_FWMEM)
  // make VC4NATIVE=fwmem (debug): light takeover, but the lists scan the
  // firmware framebuffer (VC_MEM) instead of our buddy block, to tell "the
  // HVS reading ARM memory" from "anything else about the takeover".
  printf("vc4-native: lists scan firmware fb pa=%p (VC4NATIVE=fwmem)\n",
         firmware_mode->base);
  plane_table_init();
  native.planes[VC4_PLANE_PRIMARY].pa[0] = firmware_mode->base;
  native.planes[VC4_PLANE_PRIMARY].pa[1] = firmware_mode->base + VC4_FRAME_BYTES;
  write_dlist(VC4_DLIST0, firmware_mode->base);
  write_dlist(VC4_DLIST1, firmware_mode->base + VC4_FRAME_BYTES);
#else
  plane_table_init();
  write_dlist(VC4_DLIST0, native.scanout_pa);
  write_dlist(VC4_DLIST1, native.scanout_pa + VC4_FRAME_BYTES);
#endif
  vstep("dlist written; reading back", 0);
  vc4_dump_dlist("after write");
  vwatch("dlist write", 5);
#ifdef VC4_NATIVE_DLEND
  if(mbox_is_vpu_boot()){
    // Only END words were stored, DISPLIST1 still points at the VPU list.
    free_pages(native.scanout_kva, VC4_SCANOUT_ORDER);
    native.scanout_kva = 0;
    printf("vc4-native: dlend test done, no hang; VPU-written list stays\n");
    return -1;
  }
#endif
#if !defined(VC4_NATIVE_NOWRITE) && !defined(VC4_NATIVE_FWMEM)
  // Read our lists back before committing: only unused display-list words
  // have been written so far, so failing here leaves the firmware's display
  // exactly as it was.
  {
    volatile uint32 *dl = (volatile uint32 *)(VC4_HVS_BASE + HVS_DLIST_START);
    uint32 want0 = 0xc0000000U | (uint32)native.scanout_pa;
    if(dl[VC4_DLIST0 + 4] != want0 ||
       dl[VC4_DLIST1 + 4] != want0 + VC4_FRAME_BYTES ||
       dl[VC4_DLIST0 + VC4_CURSOR_OFF] != HVS_CTL_END ||
       dl[VC4_DLIST1 + VC4_CURSOR_OFF] != HVS_CTL_END){
      printf("vc4-native: display lists did not read back (ptr %x/%x); "
             "firmware display untouched, firmware backend\n",
             dl[VC4_DLIST0 + 4], dl[VC4_DLIST1 + 4]);
      free_pages(native.scanout_kva, VC4_SCANOUT_ORDER);
      native.scanout_kva = 0;
      return -1;
    }
  }
#endif
  if(native_probe){
    free_pages(native.scanout_kva, VC4_SCANOUT_ORDER);
    native.scanout_kva = 0;
    printf("vc4-native: probe ok (%dx%d, firmware list %x, lists read back);"
           " no takeover, firmware backend\n", native.width, native.height,
           native.old_displist);
    return -1;
  }
  // Point of no return: tell start.elf to let go of the display.
  fw_done = !mbox_is_vpu_boot() && firmware_display_done();
  // DISPSTAT is write-one-to-clear.  Do not mistake a stale firmware-side
  // flag for a failure caused by the new display list.
#ifdef VC4_NATIVE_NOSTAT
  printf("vc4-native: DISPSTAT not cleared (VC4NATIVE=nostat)\n");
#else
  vstep("clear DISPSTAT, was", hvs_read(HVS_DISPSTAT));
  hvs_write(HVS_DISPSTAT, 0xffffffffU);
#endif
  before = hvs_frame_count();
  vstep("frame count", before);
#ifdef VC4_NATIVE_LIGHT
  // make VC4NATIVE=light (debug): vpu-boot already runs HVS channel 1 and
  // PV2 in this exact mode; only point the channel at our list.
  printf("vc4-native: light takeover (DISPLIST1 only, PV2/HVS untouched)\n");
#ifdef VC4_NATIVE_NODL
  printf("vc4-native: DISPLIST1 left on the vpu-boot list (VC4NATIVE=nodl)\n");
#else
  hvs_write(HVS_DISPLIST1, VC4_DLIST0);
#endif
  int pv = 0;
  (void)program_hvs;
  (void)program_pixel_valve;
#else
  int pv = 0;
  if(native.light){
    // Firmware-set mode: PV2 and the HVS channel keep running untouched.
    if(fw_done){
      // The firmware has let go of the display (and may have disabled HVS
      // channel 1).  Own the channel like Linux does: reset it and set it
      // up again at the size PV2 runs, scanning our list.  PV2, HDMI and
      // the clocks stay as the firmware set them.
      printf("vc4-native: %dx%d: firmware released the display; "
             "reprogramming HVS channel 1\n", native.width, native.height);
      program_hvs();
      pv_restart("takeover");
      // A channel reset may restart the frame counter: take the reference
      // after it, or a reset alone would read as "a new frame".
      before = hvs_frame_count();
    } else {
      char fo[4];
      native.fwlists = !mbox_is_vpu_boot() &&
                       cmdline_get("vc4fwlists", fo, sizeof(fo)) &&
                       fo[0] == '1';
      if(native.fwlists){
        // Install our plane into the list the firmware is scanning now;
        // DISPLIST1 itself is never written.  One frame may come out
        // mixed (we are somewhere inside a frame here).
        printf("vc4-native: %dx%d kept from the firmware; vc4fwlists=1: "
               "our plane goes into the firmware's own lists only\n",
               native.width, native.height);
        native.want_slot = 0;
        native.fw_list[0] = native.old_displist;
        native.fw_list[1] = 0;
        fwlists_sync();
      } else {
      printf("vc4-native: %dx%d kept from the firmware; switching the HVS "
             "list only\n", native.width, native.height);
      vstep("write DISPLIST1 =", VC4_DLIST0);
      hvs_write(HVS_DISPLIST1, VC4_DLIST0);
      vstep("DISPLIST1 now", hvs_read(HVS_DISPLIST1));
      }
      // Only start.elf fights over DISPLIST1; under vpu-boot (vpunative=1)
      // the VPU leaves it alone, and mirroring would add dlist stores to
      // the very experiment that tests them.
      native.sticky = !mbox_is_vpu_boot();
      native.want_list = native.fwlists ? native.old_displist : VC4_DLIST0;
      {
        char o[4];
        native.mirror = !(cmdline_get("vc4mirror", o, sizeof(o)) &&
                          o[0] == '0');
      }
      if(!native.fwlists){
        native.fw_list[0] = native.old_displist;
        native.fw_list[1] = 0;
      }
      native.mbox_seen = mbox_display_calls;
    }
  } else {
    program_hvs();
    pv = program_pixel_valve();
  }
#endif
  int frame = pv < 0 ? -1 : wait_frame_change(before);
  uint32 dispstat = hvs_read(HVS_DISPSTAT);
  vstep("frame changed (0 = yes), DISPSTAT", dispstat);
  vstep(frame == 0 ? "frame ok" : "no new frame", hvs_frame_count());
  // With the firmware left running it may repoint DISPLIST1; that is not
  // a failure any more (the vblank IRQ re-asserts ours), just report it.
  if(frame == 0 && native.light && !native.fwlists &&
     list_sticks(VC4_DLIST0) < 0 && !native.sticky)
    frame = -1;

  vwatch("DISPLIST1 switch", 5);
  // Only a DMA (scanout fetch) error means the new list is broken.  The
  // slave-access flags (bits 5/6) and the AXI response field are sticky
  // register-port events: on the board DISPSTAT read 0x80024 while the
  // frame counter ran, so they must not undo an otherwise working takeover
  // (and the restore path has hung the system afterwards).
  if(pv < 0 || frame < 0 || (dispstat & HVS_DMA_ERROR)){
    printf("vc4-native: takeover check pv=%d frame=%d DISPSTAT=%x "
           "DISPSTAT1=%x PV_STAT=%x DISPCTRL=%x DISPCTRL1=%x LIST1=%x\n",
           pv, frame, dispstat, hvs_read(HVS_DISPSTAT1), pv_read(PV_STAT),
           hvs_read(HVS_DISPCTRL), hvs_read(HVS_DISPCTRL1),
           hvs_read(HVS_DISPLIST1));
    if(native.light && fw_done){
      // The firmware no longer drives HVS channel 1, so bring it back
      // ourselves exactly as it was before the takeover (enabled, scanning
      // the firmware's list, which we never wrote); PV2 untouched.
      hvs_write(HVS_DISPCTRL1, 0);
      hvs_write(HVS_DISPCTRL1, HVS_CH_RESET);
      hvs_write(HVS_DISPCTRL1, 0);
      hvs_write(HVS_DISPBASE1, native.old_base);
      hvs_write(HVS_DISPBKGND1, native.old_bkgnd);
      hvs_write(HVS_DISPLIST1, native.old_displist);
      hvs_write(HVS_DISPCTRL, native.old_dispctrl);
      hvs_write(HVS_DISPCTRL1, native.old_chctrl);
      asm volatile("dsb sy" ::: "memory");
      pv_restart("restore");
      uint32 f = hvs_frame_count();
      int ok = wait_frame_change(f) == 0;
      printf("vc4-native: HVS channel 1 restored: ctrl=%x list=%x stat=%x "
             "(%s)\n", hvs_read(HVS_DISPCTRL1), hvs_read(HVS_DISPLIST1),
             hvs_read(HVS_DISPSTAT1),
             ok ? "frames running, firmware fb shown" :
                  "channel still stopped; boot with vc4native=0");
    } else if(native.light)
      hvs_write(HVS_DISPLIST1, native.old_displist);
    else
      restore_registers();
    free_pages(native.scanout_kva, VC4_SCANOUT_ORDER);
    native.scanout_kva = 0;
    native.sticky = 0;
    printf("vc4-native: takeover failed; restored firmware scanout\n");
    return -1;
  }

  native.front = 0;
  native.sequence = 0;
  native.active = 1;
  asm volatile("dmb sy" ::: "memory");
#ifdef VC4_NATIVE_NOIRQ
  // make VC4NATIVE=noirq (debug): no vblank interrupt; page flips will
  // block, but boot does not flip.
  printf("vc4-native: PV2 vblank IRQ left off (VC4NATIVE=noirq)\n");
#else
  vstep("enable PV2 vblank IRQ", PV2_IRQ);
  pv_write(PV_INTSTAT, PV_INT_VFP_START);
  pv_write(PV_INTEN, PV_INT_VFP_START);
  bcm2837_enable_irq(PV2_IRQ);
  vwatch("vblank IRQ on", 3);
#endif

  memset(scanout, 0, sizeof(*scanout));
  scanout->width = VC4_WIDTH;
  scanout->height = VC4_HEIGHT;
  scanout->virtual_height = VC4_HEIGHT * 2;
  scanout->depth = VC4_DEPTH;
  scanout->pitch = VC4_PITCH;
  scanout->base = native.scanout_pa;
  scanout->size = VC4_SCANOUT_BYTES;
  scanout->frame_bytes = VC4_FRAME_BYTES;
  scanout->buffer_count = 2;
  if(dispstat & (HVS_SLAVE_ERRORS | HVS_RESPONSE_ERROR))
    printf("vc4-native: ignoring HVS DISPSTAT=%x (no DMA error)\n", dispstat);
  printf("vc4-native: HVS1/PV2 owns scanout %dx%d pa=%p (%d KiB), IRQ %d\n",
         native.width, native.height, native.scanout_pa,
         (int)(VC4_SCANOUT_BYTES / 1024), PV2_IRQ);
  return 0;
}

int
vc4_native_is_active(void)
{
  return native.active;
}

// A list start that is not ours and leaves room for a copy of our list
// (dlist RAM is 4096 words).
static int
fw_list_ok(uint32 l)
{
  return l + VC4_END_OFF + 1 <= 4096 &&
         (l + VC4_END_OFF + 1 <= VC4_DLIST0 ||
          l >= VC4_DLIST1 + VC4_LIST_SPAN + 1);
}

// Copy display list `src` (our 15 words) into start.elf's two lists.
// Only from the vblank IRQ (VFP: the HVS has finished the frame), because
// rewriting a list the HVS is walking -- context words included -- broke
// that frame: 99cd7e0 did this from page_flip() at any point of the frame
// and the whole desktop flickered.  Words that already match are not
// rewritten; context words only when a plane is (re)installed.  Body first,
// control word last.  native.lock held.
static void
mirror_lists(uint32 src)
{
  volatile uint32 *dl = (volatile uint32 *)(VC4_HVS_BASE + HVS_DLIST_START);

  for(int k = 0; k < 2; k++){
    uint32 f = native.fw_list[k];
    if(f == 0 || !fw_list_ok(f))
      continue;
    int fresh = dl[f] != dl[src];                    // primary (re)installed
    int cfresh = dl[f + VC4_CURSOR_OFF] != dl[src + VC4_CURSOR_OFF];
    for(uint32 i = 1; i <= VC4_END_OFF; i++){
      // Context words belong to the HVS (it fills them at frame start);
      // writing them while it may scan this list broke that frame.
      if(ctx_word(i) || i == VC4_CURSOR_OFF)
        continue;                                    // cursor control: below
      if(dl[f + i] != dl[src + i])
        dl_w(f + i, dl[src + i]);
    }
    if(cfresh)
      dl_w(f + VC4_CURSOR_OFF, dl[src + VC4_CURSOR_OFF]);
    if(fresh)
      dl_w(f, dl[src]);
  }
  asm volatile("dsb sy" ::: "memory");
}

// Page flip: only the pixel-pointer word of the firmware's lists, as Linux
// vc4_plane_async_set_fb() does -- the HVS picks up a new pointer at the
// next frame start and never sees a half-written list.  So a frame the
// firmware wins after the flip already scans the new front buffer.
static void
mirror_ptrs(uint32 src)
{
  volatile uint32 *dl = (volatile uint32 *)(VC4_HVS_BASE + HVS_DLIST_START);

  for(int k = 0; k < 2; k++){
    uint32 f = native.fw_list[k];
    if(f == 0 || !fw_list_ok(f) || dl[f] != dl[src])
      continue;                                      // not installed yet
    dl_w(f + 4, dl[src + 4]);
  }
  asm volatile("dsb sy" ::: "memory");
}

// Our two lists must stay as written.  start.elf does write low dlist
// words (sampling on the board: 0xa..0x73 change while it runs), hence
// pick_dlist_base().  At fd0/fe0 the check still fired ~4 times a second
// with no word differing when printed: a read of dlist SRAM while the HVS
// works on it can return a wrong value.  So a mismatch is re-read twice and
// only counts when both re-reads agree it is wrong; the repair then writes
// just those words -- never the context words 3/5, which the HVS owns while
// it scans (rewriting them with c0c0c0c0 every repair made the whole plane
// flicker).  Control words last.
static void
repair_own_lists(void)
{
  volatile uint32 *dl = (volatile uint32 *)(VC4_HVS_BASE + HVS_DLIST_START);

  for(int k = 0; k < 2; k++){
    uint32 l = k ? VC4_DLIST1 : VC4_DLIST0;
    uint32 *sh = native.shadow[k];
    uint32 v[16], bad = 0;
    if(!native.shadow_ok[k])
      continue;
    uint32 n = sh[VC4_CURSOR_OFF] == HVS_CTL_END ? VC4_CURSOR_OFF
                                                   : VC4_END_OFF;
    for(uint32 i = 0; i <= n; i++)
      v[i] = dl[l + i];
    for(uint32 i = 0; i <= n; i++){
      if(ctx_word(i) || v[i] == sh[i])
        continue;
      uint32 r1 = dl[l + i], r2 = dl[l + i];
      if(r1 == sh[i] || r2 == sh[i]){
        if(native.misread++ < 3)
          printf("vc4-native: list %x w%d misread %x (expected %x, re-read "
                 "%x %x); not rewritten\n", l, l + i, v[i], sh[i], r1, r2);
        continue;
      }
      bad |= 1U << i;
    }
    if(bad == 0)
      continue;
    if(native.repaired++ < 3){
      printf("vc4-native: list %x overwritten:", l);
      for(uint32 i = 0; i <= n; i++)
        if(bad & (1U << i))
          printf(" w%d %x->%x", l + i, sh[i], v[i]);
      printf("; rewriting those words\n");
    }
    for(uint32 i = 1; i <= n; i++)
      if((bad & (1U << i)) && i != VC4_CURSOR_OFF)
        dl_w(l + i, sh[i]);
    asm volatile("dsb sy" ::: "memory");
    if(bad & (1U << VC4_CURSOR_OFF))
      dl_w(l + VC4_CURSOR_OFF, sh[VC4_CURSOR_OFF]);
    if(bad & 1U)
      dl_w(l, sh[0]);
    asm volatile("dsb sy" ::: "memory");
  }
}

// vc4fwlists=1.  Last list word to look at: the END after the primary,
// or after the cursor plane when there is one.
static uint32
list_last(const uint32 *w)
{
  return w[VC4_CURSOR_OFF] == HVS_CTL_END ? VC4_CURSOR_OFF : VC4_END_OFF;
}

// Bring both firmware lists to our plane for the current front buffer
// (template: our own list for that slot, as last written -- shadow[]).
// First check whether start.elf rewrote what we had put there; then write
// only the words that differ from the template.  Context words (3/5) are
// never written.  Body first, cursor control, primary control last.
// native.lock held (or before the IRQ is enabled).
static void
fwlists_sync(void)
{
  volatile uint32 *dl = (volatile uint32 *)(VC4_HVS_BASE + HVS_DLIST_START);
  uint32 *t = native.shadow[native.want_slot];

  for(int k = 0; k < 2; k++){
    uint32 f = native.fw_list[k], *fs = native.fwshadow[k];
    if(f == 0 || !fw_list_ok(f))
      continue;
    if(!native.fw_installed[k]){
      // Still the firmware's own content: write every non-context word up
      // to our END (marked "differs" below).
      for(uint32 i = 0; i <= VC4_END_OFF; i++)
        fs[i] = ~t[i];
      native.fw_installed[k] = 1;
      printf("vc4-native: installing our plane into firmware list %x\n", f);
    } else {
      uint32 n = list_last(fs), bad = 0;
      for(uint32 i = 0; i <= n; i++){
        if(ctx_word(i))
          continue;
        uint32 v = dl[f + i];
        if(v == fs[i])
          continue;
        uint32 r1 = dl[f + i], r2 = dl[f + i];
        if(r1 == fs[i] || r2 == fs[i]){
          native.misread++;
          continue;
        }
        if(native.reinstalled < 3)
          printf("%s w%d %x->%x", bad ? "" :
                 "vc4-native: firmware rewrote its list:", f + i, fs[i], v);
        bad |= 1U << i;
        fs[i] = v;                          // rewrite it below
      }
      if(bad){
        if(native.reinstalled < 3)
          printf("; reinstalling ours\n");
        native.reinstalled++;
      }
    }
    uint32 n = list_last(t);
    int put = 0;
    for(uint32 i = 1; i <= n; i++)
      if(!ctx_word(i) && i != VC4_CURSOR_OFF && fs[i] != t[i]){
        dl_w(f + i, t[i]);
        fs[i] = t[i];
        put = 1;
      }
    if(put)
      asm volatile("dsb sy" ::: "memory");
    if(fs[VC4_CURSOR_OFF] != t[VC4_CURSOR_OFF]){
      dl_w(f + VC4_CURSOR_OFF, t[VC4_CURSOR_OFF]);
      fs[VC4_CURSOR_OFF] = t[VC4_CURSOR_OFF];
      asm volatile("dsb sy" ::: "memory");
    }
    if(fs[0] != t[0]){
      dl_w(f, t[0]);
      fs[0] = t[0];
      asm volatile("dsb sy" ::: "memory");
    }
  }
}

// vc4fwlists=1 vblank: learn the firmware's second list when it flips to
// it, count the flips, keep both lists on our plane.
static void
fwlists_vblank(void)
{
  uint32 cur = hvs_read(HVS_DISPLIST1);

  if(cur != native.want_list){
    native.want_list = cur;                 // here: the list last seen
    native.stolen++;
    if(fw_list_ok(cur) && cur != native.fw_list[0] &&
       cur != native.fw_list[1]){
      int k = native.fw_list[1] == 0 ? 1 : 0;
      native.fw_list[k] = cur;
      native.fw_installed[k] = 0;
      printf("vc4-native: firmware lists at %x and %x (vc4fwlists=1)\n",
             native.fw_list[0], native.fw_list[1]);
    }
  }
  fwlists_sync();
  if(++native.frames % 300 == 0){
    printf("vc4-native: firmware flipped DISPLIST1 %d times in 5 s; fw lists "
           "reinstalled %d (total %d), misreads %d; display mailbox calls "
           "%d\n", native.stolen - native.stolen_seen,
           native.reinstalled - native.reinstalled_seen, native.reinstalled,
           native.misread - native.misread_seen,
           (int)(mbox_display_calls - native.mbox_seen));
    native.stolen_seen = native.stolen;
    native.reinstalled_seen = native.reinstalled;
    native.misread_seen = native.misread;
    native.mbox_seen = mbox_display_calls;
  }
}

// Called from the PV2 vblank IRQ with native.lock held (vc4native=3).
static void
sticky_vblank(void)
{
  if(native.fwlists){
    fwlists_vblank();
    return;
  }
  uint32 cur = hvs_read(HVS_DISPLIST1);

  if(cur != native.want_list){
    if(cur != VC4_DLIST0 && cur != VC4_DLIST1 && fw_list_ok(cur) &&
       cur != native.fw_list[0] && cur != native.fw_list[1]){
      if(native.fw_list[1] == 0)
        native.fw_list[1] = cur;
      else
        native.fw_list[0] = cur;
      printf("vc4-native: firmware lists at %x and %x%s\n",
             native.fw_list[0], native.fw_list[1],
             native.mirror ? "; mirroring ours into them" : "");
    }
    hvs_write(HVS_DISPLIST1, native.want_list);
    native.stolen++;
  }
  repair_own_lists();
  if(native.mirror)
    mirror_lists(native.want_list);
  // Every 5 s: how often the firmware took DISPLIST1 back, and whether the
  // ARM sent display mailbox calls meanwhile.
  if(++native.frames % 300 == 0 && (native.stolen != native.stolen_seen ||
                                     native.repaired != native.repaired_seen)){
    printf("vc4-native: firmware repointed DISPLIST1 %d times in 5 s (total "
           "%d); own lists repaired %d, misreads %d; display mailbox calls %d "
           "(last tag %x)\n", native.stolen - native.stolen_seen,
           native.stolen, native.repaired - native.repaired_seen,
           native.misread - native.misread_seen,
           (int)(mbox_display_calls - native.mbox_seen),
           mbox_last_display_tag);
    native.repaired_seen = native.repaired;
    native.misread_seen = native.misread;
    native.stolen_seen = native.stolen;
    native.mbox_seen = mbox_display_calls;
  }
}

void
vc4_native_irq(void)
{
  uint32 status = pv_read(PV_INTSTAT);

  if(!native.active || (status & PV_INT_VFP_START) == 0)
    return;
  pv_write(PV_INTSTAT, PV_INT_VFP_START);
  acquire(&native.lock);
  if(native.sticky)
    sticky_vblank();
  if(native.vbl_list){
    native.vbl_line = hvs_line();
    hvs_write(HVS_DISPLIST1, native.vbl_list);
    native.vbl_list = 0;
  }
  native.sequence++;
  release(&native.lock);
  wakeup(&native.sequence);
}

int
vc4_native_wait_vblank(uint64 *sequence)
{
  uint64 target;

  if(!native.active)
    return -1;
  acquire(&native.lock);
  target = native.sequence + 1;
  while(native.sequence < target)
    sleep(&native.sequence, &native.lock);
  if(sequence)
    *sequence = native.sequence;
  release(&native.lock);
  return 0;
}

int
vc4_native_mode(uint32 *width, uint32 *height)
{
  if(!native.active)
    return -1;
  *width = native.width;
  *height = native.height;
  return 0;
}

uint64
vc4_native_buffer_pa(uint32 slot)
{
  if(!native.active || slot >= 2)
    return 0;
  return native.scanout_pa + slot * VC4_FRAME_BYTES;
}

static int commit_locked(uint32 slot, uint64 *sequence);

// Plane `pl` after a change to planes[pl] (cursor or overlay).  Same list
// structure as on screen (plane shown before and after): rewrite its
// position, size, pointer and pitch words in place in the active list --
// never its context words, never a control word -- the HVS picks them up
// at the next frame (Linux atomic_async_update does the same).  The plane
// appearing or disappearing changes the list structure: build a new list
// and switch to it (commit).  native.lock held.
static int
plane_apply_locked(int pl)
{
  struct vc4_plane *p = &native.planes[pl];
  uint32 e[VC4_DLIST_WORDS], k = native.act, index = list_base(k);
  int vis = plane_words(p, 0, e);
  int off = native.list_off[k][pl];
  int shown = off >= 0 && native.shadow_ok[k] &&
              native.shadow[k][off] == p->ctl;

  if(vis && shown){
    uint32 c = index + (uint32)off;
    dl_wn(c + 1, &e[1], 2);
    dl_w(c + 4, e[4]);
    dl_w(c + 6, e[6]);
    asm volatile("dsb sy" ::: "memory");
    own_shadow(index);
    return 0;
  }
  if(!vis && !shown)
    return 0;
  {
    static int logged;
    if(logged++ < 8)
      printf("vc4-native: %s plane %s: new list, DISPLIST1 switch\n",
             pl == VC4_PLANE_CURSOR ? "cursor" : "overlay",
             vis ? "on" : "off");
  }
  return commit_locked(native.front, 0);
}

static int
cursor_apply_locked(void)
{
  return plane_apply_locked(VC4_PLANE_CURSOR);
}

static void
commit_wait_locked(void)
{
  while(native.committing)
    sleep(&native.committing, &native.lock);
}

// Load a w x h ARGB8888 (0xAARRGGBB, premultiplied) cursor image.
int
vc4_native_cursor_set(const uint32 *argb, uint32 w, uint32 h)
{
  uint32 *img;
  int r;

  if(!native.active || argb == 0 || w == 0 || h == 0 ||
     w > VC4_CURSOR_MAX || h > VC4_CURSOR_MAX)
    return -1;
  if(native.cursor_kva == 0){
    void *page = __get_free_pages(2);   // 16 KiB = 64 x 64 x 4
    if(page == 0)
      return -1;
    acquire(&native.lock);
    if(native.cursor_kva == 0){
      native.cursor_kva = page;
      native.cursor_pa = V2P(page);
      page = 0;
    }
    release(&native.lock);
    if(page)
      free_pages(page, 2);
  }
  acquire(&native.lock);
  commit_wait_locked();
  img = native.cursor_kva;
  for(uint32 i = 0; i < w * h; i++)
    img[i] = argb[i];
  cache_clean_range(img, w * h * 4);
  struct vc4_plane *p = &native.planes[VC4_PLANE_CURSOR];
  p->w = w;
  p->h = h;
  p->pitch = w * 4;
  p->pa[0] = native.cursor_pa;
  vstep("cursor image set", w);
  r = cursor_apply_locked();
  release(&native.lock);
  return r;
}

int
vc4_native_cursor_move(int x, int y, int visible)
{
  int r;

  if(!native.active)
    return -1;
  acquire(&native.lock);
  commit_wait_locked();
  struct vc4_plane *p = &native.planes[VC4_PLANE_CURSOR];
  p->x = x;
  p->y = y;
  p->enabled = visible && native.cursor_kva != 0 && p->w != 0;
  r = cursor_apply_locked();
  release(&native.lock);
  return r;
}

// Overlay plane: only with display lists of our own (no start.elf).
static int
overlay_ok(void)
{
  return native.active && !native.sticky && !native.fwlists;
}

// A free overlay buffer for a w x h picture (4 bytes a pixel, w pixels a
// line): neither on screen nor still draining out of the HVS.  Sleeps at
// most two frames.  Returns its index and kernel address, -1 if there is
// no overlay plane or the size does not fit.
int
vc4_native_overlay_buffer(uint32 w, uint32 h, uint32 **kva)
{
  uint64 bytes = (uint64)w * h * 4;

  if(!overlay_ok() || w == 0 || h == 0 || w > VC4_WIDTH || h > VC4_HEIGHT)
    return -1;
  if(native.ovl_kva[0] == 0){
    int order = 0;
    void *b[VC4_OVL_BUFS];
    while(((uint64)PGSIZE << order) < bytes)
      order++;
    for(int i = 0; i < VC4_OVL_BUFS; i++){
      b[i] = __get_free_pages(order);
      if(b[i] == 0){
        while(--i >= 0)
          free_pages(b[i], order);
        return -1;
      }
    }
    acquire(&native.lock);
    if(native.ovl_kva[0] == 0){
      for(int i = 0; i < VC4_OVL_BUFS; i++){
        native.ovl_kva[i] = b[i];
        native.ovl_pa[i] = V2P(b[i]);
        native.ovl_free_at[i] = 0;
        b[i] = 0;
      }
      native.ovl_order = order;
      native.ovl_bytes = (uint32)((uint64)PGSIZE << order);
      printf("vc4-native: overlay plane: %d buffers of %d KiB\n",
             VC4_OVL_BUFS, native.ovl_bytes / 1024);
    }
    release(&native.lock);
    for(int i = 0; i < VC4_OVL_BUFS; i++)
      if(b[i])
        free_pages(b[i], order);
  }
  if(bytes > native.ovl_bytes)
    return -1;                  // allocated for a smaller picture
  acquire(&native.lock);
  for(;;){
    if(!overlay_ok()){
      release(&native.lock);
      return -1;
    }
    for(int i = 0; i < VC4_OVL_BUFS; i++)
      if(i != native.ovl_cur && native.sequence >= native.ovl_free_at[i]){
        native.ovl_free_at[i] = ~0ULL;      // being filled
        release(&native.lock);
        *kva = native.ovl_kva[i];
        return i;
      }
    sleep(&native.sequence, &native.lock);
  }
}

// Overlay plane state.  idx >= 0: show buffer idx (filled by the caller,
// w x h) from the next frame on, applied at once.  idx < 0: keep the
// buffer, change position/visibility only; commit = 0 leaves the change in
// the plane table for the next page flip's list (so it lands in the same
// frame as the new desktop picture), commit = 1 applies it now.
int
vc4_native_overlay_set(int idx, uint32 w, uint32 h, int x, int y,
                       int visible, int commit)
{
  int r = 0;

  if(!overlay_ok())
    return -1;
  if(idx >= VC4_OVL_BUFS || (idx >= 0 && (native.ovl_kva[idx] == 0 ||
     w == 0 || h == 0 || (uint64)w * h * 4 > native.ovl_bytes)))
    return -1;
  if(idx >= 0){
    cache_clean_range(native.ovl_kva[idx], (uint64)w * h * 4);
    commit = 1;
  }
  acquire(&native.lock);
  commit_wait_locked();
  struct vc4_plane *p = &native.planes[VC4_PLANE_OVERLAY];
  if(idx >= 0){
    if(native.ovl_cur >= 0 && native.ovl_cur != idx)
      native.ovl_free_at[native.ovl_cur] = native.sequence + 2;
    native.ovl_cur = idx;
    p->pa[0] = native.ovl_pa[idx];
    p->w = w;
    p->h = h;
    p->pitch = w * 4;
  }
  p->x = x;
  p->y = y;
  p->enabled = visible && native.ovl_cur >= 0;
  if(commit)
    r = plane_apply_locked(VC4_PLANE_OVERLAY);
  release(&native.lock);
  return r;
}

int
vc4_native_page_flip(uint32 slot, uint64 *sequence)
{
  int r;

  if(!native.active || slot >= 2)
    return -1;
  acquire(&native.lock);
  commit_wait_locked();
  r = commit_locked(slot, sequence);
  release(&native.lock);
  return r;
}

// Show scanout slot `slot` with the current plane table: build the list
// region that is not on screen, switch DISPLIST1 to it, wait for the frame
// that latches it.  native.lock held; it is dropped while waiting, and
// `committing` keeps other commits and cursor updates out until done.
static int
commit_locked(uint32 slot, uint64 *sequence)
{
  uint64 target;
  uint32 k, dlist;
  int r = 0;

  if(!native.active || slot >= 2)
    return -1;
  native.committing = 1;
  k = native.act ^ 1;
  dlist = list_base(k);
  build_list(k, slot);
  {
    static int flips;
    if(flips++ < 2)
      vstep("page flip, DISPLIST1 =", dlist);
  }
  target = native.sequence + 1;
  if(native.fwlists){
    // Our list only serves as the template of the firmware's two lists
    // (fwlists_sync() at vblank brings them to it).  The pixel pointer
    // goes in now; the HVS latches it at the next frame start whichever
    // of the two the firmware picks.
    native.want_slot = k;
    for(int f = 0; f < 2; f++)
      if(native.fw_list[f] && native.fw_installed[f] &&
         native.fwshadow[f][0] == native.shadow[k][0]){
        dl_w(native.fw_list[f] + 4, native.shadow[k][4]);
        native.fwshadow[f][4] = native.shadow[k][4];
      }
    asm volatile("dsb sy" ::: "memory");
    while(native.sequence < target)
      sleep(&native.sequence, &native.lock);
    native.act = k;
    native.front = slot;
    goto done;
  }
  native.want_list = dlist;
  // The firmware's lists must show the new front buffer from the same
  // frame on, or a frame the firmware wins scans the old front -- now the
  // back buffer being drawn into (camview flicker, 6b8994b).  Only their
  // pointer words, though: rewriting whole lists mid-frame (99cd7e0) made
  // the desktop flicker too.  Cursor changes reach them at vblank.
  if(native.sticky && native.mirror)
    mirror_ptrs(dlist);
  if(flip_vbl && !native.sticky){
    // The VFP IRQ that ends this frame writes DISPLIST1 (vertical blanking,
    // before the HVS starts the next frame); the IRQ after that one is the
    // first vblank by which a whole frame came from the new list.
    native.vbl_list = dlist;
    target = native.sequence + 2;
    while(native.sequence < target)
      sleep(&native.sequence, &native.lock);
    if(flip_diag_n++ < 8)
      printf("vc4-native: flip diag #%d: DISPLIST1=%d written by the vblank "
             "IRQ at line %d; now line %d, DISPLACT1 %d\n", flip_diag_n,
             dlist, native.vbl_line, hvs_line(), hvs_read(HVS_DISPLACT1));
  } else {
    uint32 l0 = hvs_line();
    hvs_write(HVS_DISPLIST1, dlist);
    asm volatile("dsb sy" ::: "memory");
    uint64 t = r_cntvct_el0() + r_cntfrq_el0() / 20000;   // 50 us
    while(r_cntvct_el0() < t)
      ;
    uint32 at0 = hvs_read(HVS_DISPLACT1), l1 = hvs_line();
    int in_new = at0 >= dlist && at0 <= dlist + VC4_LIST_SPAN + 1;
    int mid = in_new && l0 > 0 && l0 < native.height &&
              l1 > 0 && l1 < native.height;
    if(mid)
      flip_diag_mid++;
    if(flip_diag_n++ < 8 || (flip_diag_n % 300) == 0)
      printf("vc4-native: flip diag #%d: DISPLIST1=%d written at line %d; "
             "50 us later line %d, DISPLACT1 %d (%s list)%s; mid-frame "
             "switches so far %d\n", flip_diag_n, dlist, l0, l1, at0,
             in_new ? "new" : "old", mid ? " MID-FRAME" : "", flip_diag_mid);
    while(native.sequence < target)
      sleep(&native.sequence, &native.lock);
  }
  // DISPLIST1 points at list k from here on: the other region is free.
  native.act = k;
  if(native.sticky && hvs_read(HVS_DISPLIST1) == dlist){
    // The firmware may have had DISPLIST1 for part of that frame; the list
    // pointer is ours now, so the flip is done (the IRQ keeps it there).
    native.front = slot;
    goto done;
  }
  // DISPLACT1 is the HVS's position in the list it is walking, not just
  // the list start: under start.elf at 720p it read past our list start
  // (e.g. start.elf's own list: DISPLIST1=0x664, DISPLACT1=0x994) and every
  // flip was reported failed ("win32k: page flip failed").  Accept any
  // position inside the list we switched to.
  // The vblank IRQ (PV2 VFP start) can come before the HVS has latched the
  // new DISPLIST1 -- under vpu-boot the store goes through DMA and lands a
  // few microseconds later -- so DISPLACT1 may still be in the old list for
  // one more frame (board: "page flip to list 48, HVS still in list at 32",
  // after which win32k gave up flipping for good and camview tore).  Give it
  // up to three more frames before calling the flip failed.
  uint32 at = hvs_read(HVS_DISPLACT1);
  for(int extra = 0; (at < dlist || at > dlist + VC4_LIST_SPAN + 1) &&
                     extra < 3; extra++){
    static int late;
    if(late++ < 3)
      printf("vc4-native: flip to list %d not latched yet (DISPLACT1 %d); "
             "waiting a frame\n", dlist, at);
    target = native.sequence + 1;
    while(native.sequence < target)
      sleep(&native.sequence, &native.lock);
    at = hvs_read(HVS_DISPLACT1);
  }
  if(at < dlist || at > dlist + VC4_LIST_SPAN + 1){
    static int logged;
    if(logged++ < 3)
      printf("vc4-native: page flip to list %d, HVS still in list at %d "
             "after 4 frames\n", dlist, at);
    r = -1;
    goto out;
  }
  // Under vpu-boot the HVS list register and DISPLACT1 can already name the
  // new list while pixels prefetched from the old scanout buffer are still
  // draining through the HVS/PV FIFO.  Returning at that instant lets
  // win32k reuse the old front buffer as its next DMA destination, producing
  // thick horizontal old/new-frame bands in moving camera images.  Retire
  // the old buffer only after one complete additional VFP interval.  This
  // costs 16.7 ms at 60 Hz, below the current camera frame period, and makes
  // page-flip completion a buffer-reuse fence rather than just a list-latch
  // fence.  start.elf's sticky path keeps its existing timing.
  if(mbox_is_vpu_boot() && slot != native.front){
    static int announced;
    if(!announced++)
      printf("vc4-native: vpu-boot primary flips retire the old buffer "
             "after one extra vblank\n");
    target = native.sequence + 1;
    while(native.sequence < target)
      sleep(&native.sequence, &native.lock);
  }
  native.front = slot;
done:
  if(sequence)
    *sequence = native.sequence;
out:
  native.committing = 0;
  wakeup(&native.committing);
  return r;
}
