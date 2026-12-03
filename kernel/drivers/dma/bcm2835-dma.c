// BCM2835 DMA engine as a 2D blitter, after Linux drivers/dma/bcm2835-dma.c
// (memcpy path).  win32k uses it to move the composed screen from the
// cached shadow into the scanout buffer, so the CPU does not spend its time
// on stores to write-combining or freshly cleaned memory.
//
// Each rectangle becomes a chain of control blocks: one block when the rows
// are contiguous (full-width damage), else one block per row.  Per-row
// blocks avoid the DMA "2D mode", whose YLENGTH is documented ambiguously
// (rows or rows-1) between the datasheet and its errata.
//
// Channel 4 is a full (non-lite) channel inside the ARM's share of the
// firmware's dma-channel-mask (0x7f35 on Raspberry Pi 3).

#include <kernel/types.h>
#include <kernel/param.h>
#include "memlayout.h"
#include "aarch64.h"
#include <kernel/spinlock.h>
#include <kernel/mutex.h>
#include <kernel/defs.h>
#include <kernel/page.h>
#include <kernel/module.h>
#include <kernel/bcm2835_dma.h>

#define DMA_BASE        (PERIPHERAL_BASE + 0x007000UL)
#define DMA_CHAN        4
#define DMA_CH(off)     (DMA_BASE + DMA_CHAN * 0x100UL + (off))
#define DMA_ENABLE_REG  (DMA_BASE + 0xff0UL)

#define DMA_CS          0x00
#define DMA_CONBLK_AD   0x04
#define DMA_DEBUG       0x20

#define CS_ACTIVE       (1U << 0)
#define CS_END          (1U << 1)
#define CS_INT          (1U << 2)
#define CS_ERROR        (1U << 8)
#define CS_PRIORITY(n)  ((uint32)(n) << 16)
#define CS_PANIC(n)     ((uint32)(n) << 20)
#define CS_WAIT_WRITES  (1U << 28)
#define CS_ABORT        (1U << 30)
#define CS_RESET        (1U << 31)

#define TI_WAIT_RESP    (1U << 3)
#define TI_DEST_INC     (1U << 4)
#define TI_DEST_WIDTH   (1U << 5)    // 128-bit writes
#define TI_SRC_INC      (1U << 8)
#define TI_SRC_WIDTH    (1U << 9)    // 128-bit reads

#define DEBUG_ERRORS    0x7U         // read error, FIFO error, last-not-set

#define BUS(pa)         (0xc0000000U | (uint32)(pa))   // L2-uncached alias

struct dma_cb {
  uint32 ti, src, dst, len, stride, next, pad[2];
} __attribute__((aligned(32)));

#define CB_ORDER        4            // 64 KiB = 2048 control blocks (1080 rows)
#define CB_MAX          ((int)((PGSIZE << CB_ORDER) / sizeof(struct dma_cb)))

// Store channel (bcm2835_dma_store): a second full channel in the ARM's
// share of the mask, so a store never waits behind a blit.
#define STORE_CHAN      5
#define STORE_CH(off)   (DMA_BASE + STORE_CHAN * 0x100UL + (off))

static struct spinlock store_lock;
static struct dma_cb *store_cb;      // cb at 0, source words from +64
static uint64 store_pa;
static int store_ok, store_fail;

static struct mutex dma_lock;
static struct dma_cb *cbs;
static uint64 cbs_pa;
static int dma_ok;

static inline uint32
rd(uint64 a)
{
  return *(volatile uint32 *)a;
}

static inline void
wr(uint64 a, uint32 v)
{
  *(volatile uint32 *)a = v;
}

static void
clean_range(void *buf, uint64 len)
{
  uint64 p = (uint64)buf & ~63ULL, end = (uint64)buf + len;

  for(; p < end; p += 64)
    asm volatile("dc cvac, %0" :: "r"(p) : "memory");
  asm volatile("dsb sy" ::: "memory");
}

static void
channel_reset(void)
{
  wr(DMA_CH(DMA_CS), CS_RESET);
  for(int i = 0; i < 1000 && (rd(DMA_CH(DMA_CS)) & CS_RESET); i++)
    ;
  wr(DMA_CH(DMA_DEBUG), DEBUG_ERRORS);   // write-one-to-clear
}

int
bcm2835_dma_available(void)
{
  return dma_ok;
}

int
bcm2835_dma_copy(const struct dma_rect *r, int n)
{
  int k = 0;
  uint64 deadline;
  uint32 cs;

  if(!dma_ok || n <= 0)
    return n == 0 ? 0 : -1;
  mutex_lock(&dma_lock);
  for(int i = 0; i < n; i++){
    const struct dma_rect *d = &r[i];
    // 128-bit beats only when every row start and length allow it.
    uint32 wide = ((d->dst_pa | d->src_pa | d->dst_pitch | d->src_pitch |
                    d->row_bytes) & 15) ? 0 : TI_SRC_WIDTH | TI_DEST_WIDTH;
    uint32 ti = TI_WAIT_RESP | TI_SRC_INC | TI_DEST_INC | wide;
    if(d->rows == 0 || d->row_bytes == 0)
      continue;
    if(d->row_bytes == d->dst_pitch && d->row_bytes == d->src_pitch){
      if(k >= CB_MAX)
        goto fail;
      cbs[k].ti = ti;
      cbs[k].src = BUS(d->src_pa);
      cbs[k].dst = BUS(d->dst_pa);
      cbs[k].len = d->row_bytes * d->rows;
      cbs[k].stride = 0;
      k++;
      continue;
    }
    for(uint32 y = 0; y < d->rows; y++){
      if(k >= CB_MAX)
        goto fail;
      cbs[k].ti = ti;
      cbs[k].src = BUS(d->src_pa + (uint64)y * d->src_pitch);
      cbs[k].dst = BUS(d->dst_pa + (uint64)y * d->dst_pitch);
      cbs[k].len = d->row_bytes;
      cbs[k].stride = 0;
      k++;
    }
  }
  if(k == 0){
    mutex_unlock(&dma_lock);
    return 0;
  }
  for(int i = 0; i < k; i++){
    cbs[i].next = i + 1 < k ? BUS(cbs_pa + (i + 1) * sizeof(struct dma_cb)) : 0;
    cbs[i].pad[0] = cbs[i].pad[1] = 0;
  }
  clean_range(cbs, k * sizeof(struct dma_cb));

  wr(DMA_CH(DMA_CS), CS_END | CS_INT);
  wr(DMA_CH(DMA_DEBUG), DEBUG_ERRORS);
  wr(DMA_CH(DMA_CONBLK_AD), BUS(cbs_pa));
  wr(DMA_CH(DMA_CS), CS_ACTIVE | CS_WAIT_WRITES | CS_PRIORITY(8) |
                     CS_PANIC(15));
  // A full 640x480 frame is ~1.2 MB: a few milliseconds.  Poll, yielding
  // the CPU, with a generous bound.
  deadline = r_cntvct_el0() + r_cntfrq_el0() / 10;
  while(((cs = rd(DMA_CH(DMA_CS))) & CS_END) == 0){
    if((cs & CS_ERROR) || r_cntvct_el0() >= deadline)
      goto fail_running;
    yield();
  }
  wr(DMA_CH(DMA_CS), CS_END | CS_INT);
  if(cs & CS_ERROR)
    goto fail_running;
  mutex_unlock(&dma_lock);
  return 0;

fail_running:
  printf("bcm2835-dma: ch%d copy failed cs=%x debug=%x; CPU copies from now on\n",
         DMA_CHAN, rd(DMA_CH(DMA_CS)), rd(DMA_CH(DMA_DEBUG)));
  channel_reset();
  dma_ok = 0;
fail:
  mutex_unlock(&dma_lock);
  return -1;
}

int
bcm2835_dma_poke(uint32 bus_dst, uint32 val, int ms, uint32 *csp, uint32 *dbgp)
{
  uint64 deadline;
  uint32 cs;
  int r = 0;

  if(!dma_ok)
    return -1;
  mutex_lock(&dma_lock);
  cbs[0].ti = TI_WAIT_RESP;              // 32-bit, no increments
  cbs[0].src = BUS(cbs_pa + sizeof(struct dma_cb));
  cbs[0].dst = bus_dst;
  cbs[0].len = 4;
  cbs[0].stride = cbs[0].next = 0;
  cbs[0].pad[0] = cbs[0].pad[1] = 0;
  cbs[1].ti = val;                       // the source word
  clean_range(cbs, 2 * sizeof(struct dma_cb));

  wr(DMA_CH(DMA_CS), CS_END | CS_INT);
  wr(DMA_CH(DMA_DEBUG), DEBUG_ERRORS);
  wr(DMA_CH(DMA_CONBLK_AD), BUS(cbs_pa));
  wr(DMA_CH(DMA_CS), CS_ACTIVE | CS_WAIT_WRITES | CS_PRIORITY(8) |
                     CS_PANIC(15));
  deadline = r_cntvct_el0() + r_cntfrq_el0() / 1000 * ms;
  while(((cs = rd(DMA_CH(DMA_CS))) & CS_END) == 0){
    if((cs & CS_ERROR) || r_cntvct_el0() >= deadline){
      r = -1;
      break;
    }
  }
  if(cs & CS_ERROR)
    r = -1;
  if(csp)
    *csp = cs;
  if(dbgp)
    *dbgp = rd(DMA_CH(DMA_DEBUG));
  if(r < 0)
    channel_reset();
  else
    wr(DMA_CH(DMA_CS), CS_END | CS_INT);
  mutex_unlock(&dma_lock);
  return r;
}

int
bcm2835_dma_store_available(void)
{
  return store_ok;
}

int
bcm2835_dma_store(uint32 bus_dst, const uint32 *src, int n)
{
  volatile uint32 *data;
  uint64 deadline;
  uint32 cs = 0;
  int r = 0;

  if(!store_ok || n <= 0 || n > BCM2835_STORE_MAX)
    return -1;
  acquire(&store_lock);
  data = (volatile uint32 *)((char *)store_cb + 64);
  for(int i = 0; i < n; i++)
    data[i] = src[i];
  store_cb->ti = TI_WAIT_RESP | (n > 1 ? TI_SRC_INC | TI_DEST_INC : 0);
  store_cb->src = BUS(store_pa + 64);
  store_cb->dst = bus_dst;
  store_cb->len = 4 * n;
  store_cb->stride = store_cb->next = 0;
  store_cb->pad[0] = store_cb->pad[1] = 0;
  clean_range(store_cb, 64 + 4 * n);

  wr(STORE_CH(DMA_CS), CS_END | CS_INT);
  wr(STORE_CH(DMA_DEBUG), DEBUG_ERRORS);
  wr(STORE_CH(DMA_CONBLK_AD), BUS(store_pa));
  wr(STORE_CH(DMA_CS), CS_ACTIVE | CS_WAIT_WRITES | CS_PRIORITY(15) |
                       CS_PANIC(15));
  deadline = r_cntvct_el0() + r_cntfrq_el0() / 500;     // 2 ms
  while(((cs = rd(STORE_CH(DMA_CS))) & CS_END) == 0){
    if((cs & CS_ERROR) || r_cntvct_el0() >= deadline){
      r = -1;
      break;
    }
  }
  if(cs & CS_ERROR)
    r = -1;
  if(r < 0){
    if(store_fail++ < 4)
      printf("bcm2835-dma: ch%d store of %d words to %x failed cs=%x "
             "debug=%x\n", STORE_CHAN, n, bus_dst, cs,
             rd(STORE_CH(DMA_DEBUG)));
    wr(STORE_CH(DMA_CS), CS_RESET);
    for(int i = 0; i < 1000 && (rd(STORE_CH(DMA_CS)) & CS_RESET); i++)
      ;
    wr(STORE_CH(DMA_DEBUG), DEBUG_ERRORS);
  } else
    wr(STORE_CH(DMA_CS), CS_END | CS_INT);
  release(&store_lock);
  return r;
}

static void
bcm2835_dma_init(void)
{
  char opt[8];

  mutex_init(&dma_lock, "bcm2835-dma");
  initlock(&store_lock, "bcm2835-dma-store");
  if((store_cb = __get_free_pages(0)) != 0){
    store_pa = V2P(store_cb);
    wr(DMA_ENABLE_REG, rd(DMA_ENABLE_REG) | (1U << STORE_CHAN));
    wr(STORE_CH(DMA_CS), CS_RESET);
    for(int i = 0; i < 1000 && (rd(STORE_CH(DMA_CS)) & CS_RESET); i++)
      ;
    wr(STORE_CH(DMA_DEBUG), DEBUG_ERRORS);
    store_ok = 1;
  }
  if(cmdline_get("dma2d", opt, sizeof(opt)) && opt[0] == '0'){
    printf("bcm2835-dma: disabled by dma2d=0\n");
    return;
  }
  if((cbs = __get_free_pages(CB_ORDER)) == 0)
    return;
  cbs_pa = V2P(cbs);
  wr(DMA_ENABLE_REG, rd(DMA_ENABLE_REG) | (1U << DMA_CHAN));
  channel_reset();
  dma_ok = 1;
  printf("bcm2835-dma: channel %d as 2D blitter, %d control blocks\n",
         DMA_CHAN, CB_MAX);
}

module_init_ord("bcm2835-dma", bcm2835_dma_init, 15);
