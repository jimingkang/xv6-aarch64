// BCM2837 Arasan SDHCI host used for the on-board SDIO Wi-Fi device.
// The external SD card is owned by bcm2835-sdhost; this controller is routed
// to GPIO34..39 and exported to the small MMC/SDIO core in sdio.c.

#include <kernel/types.h>
#include "aarch64.h"
#include <kernel/defs.h>
#include "memlayout.h"
#include <kernel/device.h>
#include <kernel/sdio.h>
#include <kernel/module.h>
#include <kernel/wifi_trace.h>

#define EMMC_BASE       (PERIPHERAL_BASE + 0x00300000UL)
#define GPIO_BASE       (PERIPHERAL_BASE + 0x00200000UL)
#define MBOX_BASE       (PERIPHERAL_BASE + 0x0000b880UL)
#define DMA_BASE        (PERIPHERAL_BASE + 0x00007000UL)

#define EMMC_BLKSIZECNT 0x04
#define EMMC_ARG1       0x08
#define EMMC_CMDTM      0x0c
#define EMMC_RESP0      0x10
#define EMMC_DATA       0x20
#define EMMC_STATUS     0x24
#define EMMC_CONTROL0   0x28
#define EMMC_CONTROL1   0x2c
#define EMMC_INTERRUPT  0x30
#define EMMC_IRPT_MASK  0x34
#define EMMC_IRPT_EN    0x38
#define EMMC_CONTROL2   0x3c
#define EMMC_CAP0       0x40

#define SR_CMD_INHIBIT  (1U << 0)
#define SR_DAT_INHIBIT  (1U << 1)
#define SR_WRITE_AVAIL  (1U << 10)
#define SR_READ_AVAIL   (1U << 11)

#define C0_4BIT         (1U << 1)
#define C1_CLK_INTLEN   (1U << 0)
#define C1_CLK_STABLE   (1U << 1)
#define C1_CLK_EN       (1U << 2)
#define C1_SRST_HC      (1U << 24)
#define C1_SRST_CMD     (1U << 25)
#define C1_SRST_DATA    (1U << 26)

#define TM_BLKCNT_EN    (1U << 1)
#define TM_MULTI_BLOCK  (1U << 5)

#define INT_CMD_DONE    (1U << 0)
#define INT_DATA_DONE   (1U << 1)
#define INT_WRITE_RDY   (1U << 4)
#define INT_READ_RDY    (1U << 5)
#define INT_CARD_INT    (1U << 8)
#define INT_ERROR       (1U << 15)
#define INT_ERROR_MASK  0xffff0000U

#define CMD_RSPNS_NONE  (0U << 16)
#define CMD_RSPNS_48    (2U << 16)
#define CMD_CRCCHK_EN   (1U << 19)
#define CMD_IXCHK_EN    (1U << 20)
#define CMD_ISDATA      (1U << 21)
#define TM_DAT_DIR_CH   (1U << 4)
#define CMD_INDEX(n)    ((uint32)(n) << 24)

#define MBOX_READ       0x00
#define MBOX_STATUS     0x18
#define MBOX_WRITE      0x20
#define MBOX_EMPTY      0x40000000U
#define MBOX_FULL       0x80000000U
#define MBOX_PROP_CH    8U
#define MBOX_GET_CLOCK_RATE 0x00030002U
#define MBOX_CLOCK_EMMC 1U

#define SDIO_INIT_CLOCK 400000U

// BCM2835 system DMA (ARASAN_DMA).  Channel 4 is a full channel that the VC
// firmware leaves to the ARM (Linux's brcm,dma-channel-mask 0x7f35); the
// probe still checks the firmware's mask.  DREQ 11 is the EMMC FIFO.
#define DMA_CHANNEL     4
#define DMA_CS          0x00
#define DMA_CONBLK_AD   0x04
#define DMA_DEBUG       0x20
#define DMA_ENABLE      0xff0
#define DMA_CS_ACTIVE   (1U << 0)
#define DMA_CS_END      (1U << 1)
#define DMA_CS_INT      (1U << 2)
#define DMA_CS_ERROR    (1U << 8)
#define DMA_CS_WAIT_OUTSTANDING (1U << 28)
#define DMA_CS_ABORT    (1U << 30)
#define DMA_CS_RESET    (1U << 31)
#define DMA_CS_PRIO(p)  ((uint32)(p) << 16)
#define DMA_CS_PANIC(p) ((uint32)(p) << 20)
#define DMA_TI_WAIT_RESP (1U << 3)
#define DMA_TI_DEST_INC  (1U << 4)
#define DMA_TI_DEST_DREQ (1U << 6)
#define DMA_TI_SRC_INC   (1U << 8)
#define DMA_TI_SRC_DREQ  (1U << 10)
#define DMA_TI_PERMAP(n) ((uint32)(n) << 16)
#define DMA_DREQ_EMMC    11
#define DMA_BUS_RAM(pa)  ((uint32)(pa) | 0xc0000000U)   // uncached VC alias
#define DMA_BUS_EMMC_DATA 0x7e300020U
#define DMA_BOUNCE_SIZE  (64 * 1024)
#define MBOX_GET_DMA_CHANNELS 0x00060001U

struct dma_cb {
  uint32 ti, source_ad, dest_ad, txfr_len, stride, nextconbk, pad[2];
};

struct arasan_host {
  struct mmc_host mmc;
  struct device *dev;
  uint32 base_clock;
};

static struct arasan_host arasan;
static uint32 clock_message[16] __attribute__((aligned(64)));
static struct device *arasan_device;
static struct device_driver *arasan_driver;
static volatile int arasan_card_irq_pending;
#if ARASAN_DMA
static struct dma_cb dma_cb __attribute__((aligned(32)));
static uint8 dma_bounce[DMA_BOUNCE_SIZE] __attribute__((aligned(64)));
static int dma_ok;
#endif
// Card interrupts taken by the top half (WIFI_TRACE step 8; read by NAPI).
volatile uint32 arasan_card_irq_count;

static inline volatile uint32 *
reg(uint64 base, uint32 offset)
{
  return (volatile uint32 *)(base + offset);
}

static inline uint32
rd(uint32 offset)
{
  return *reg(EMMC_BASE, offset);
}

static inline void
wr(uint32 offset, uint32 value)
{
  *reg(EMMC_BASE, offset) = value;
  asm volatile("dmb sy" ::: "memory");
}

static void
delay_us(uint32 us)
{
  uint64 ticks = ((uint64)r_cntfrq_el0() * us + 999999) / 1000000;
  uint64 start = r_cntvct_el0();
  while(r_cntvct_el0() - start < ticks)
    asm volatile("yield" ::: "memory");
}

static int
wait_mask(uint32 offset, uint32 mask, uint32 value, uint32 timeout_us)
{
  uint64 ticks = ((uint64)r_cntfrq_el0() * timeout_us + 999999) / 1000000;
  uint64 start = r_cntvct_el0();
  do {
    if((rd(offset) & mask) == value)
      return 0;
  } while(r_cntvct_el0() - start < ticks);
  return -1;
}

static uint32
mailbox_clock(void)
{
  uint32 *m = clock_message;
  memset(m, 0, 64);
  m[0] = 8 * sizeof(uint32);
  m[2] = MBOX_GET_CLOCK_RATE;
  m[3] = 8;
  m[5] = MBOX_CLOCK_EMMC;
  uint32 request = ((uint32)V2P(m) & ~0xfU) | MBOX_PROP_CH;
  asm volatile("dc cvac, %0" :: "r"(m) : "memory");
  asm volatile("dsb sy" ::: "memory");

  uint64 limit = r_cntvct_el0() + r_cntfrq_el0();
  while(*reg(MBOX_BASE, MBOX_STATUS) & MBOX_FULL)
    if(r_cntvct_el0() >= limit)
      return 0;
  *reg(MBOX_BASE, MBOX_WRITE) = request;
  for(;;){
    while(*reg(MBOX_BASE, MBOX_STATUS) & MBOX_EMPTY)
      if(r_cntvct_el0() >= limit)
        return 0;
    uint32 response = *reg(MBOX_BASE, MBOX_READ);
    if((response & 0xf) == MBOX_PROP_CH)
      break;
  }
  asm volatile("dc ivac, %0\n\tdsb sy" :: "r"(m) : "memory");
  if(m[1] != 0x80000000U || (m[4] & 0x80000000U) == 0)
    return 0;
  return m[6];
}

static void
gpio_alt3(int pin)
{
  uint32 offset = (pin / 10) * 4;
  uint32 shift = (pin % 10) * 3;
  volatile uint32 *fsel = reg(GPIO_BASE, offset);
  uint32 value = *fsel;
  value &= ~(7U << shift);
  value |= 7U << shift;
  *fsel = value;
}

static void
gpio_init(void)
{
  for(int pin = 34; pin <= 39; pin++)
    gpio_alt3(pin);
  // No pull on CLK (34), pull-up CMD/DAT (35..39).  GPIO32..53 are clocked
  // by GPPUDCLK1 (0x9c), bits 3..7 for pins 35..39.  (This used GPPUDCLK0,
  // which pulled up GPIO3..7 instead and left DAT1 floating: the host then
  // saw an SDIO card interrupt whenever it was re-enabled, ~50k times/s.)
  *reg(GPIO_BASE, 0x94) = 2;
  delay_us(2);
  *reg(GPIO_BASE, 0x9c) = 0x000000f8U;
  delay_us(2);
  *reg(GPIO_BASE, 0x94) = 0;
  *reg(GPIO_BASE, 0x9c) = 0;
}

// SDHCI 3.0 10-bit divided clock: SDCLK = base / (2 * N), N = 0 -> base.
// (This used a power-of-two N with SDCLK = base / (2 * N) taken as base / N,
// so "25 MHz" from the Pi 3's 200 MHz base was really 12.5 MHz.)
static uint32
clock_divider(uint32 base, uint32 target, uint32 *actual)
{
  uint32 n = 0;
  if(target < base){
    n = (base + 2 * target - 1) / (2 * target);
    if(n > 0x3ff)
      n = 0x3ff;
  }
  if(actual)
    *actual = n ? base / (2 * n) : base;
  return ((n & 0xff) << 8) | ((n & 0x300) >> 2);
}

static int
arasan_set_clock(struct mmc_host *mmc, uint32 hz)
{
  struct arasan_host *host = mmc->private;
  if(wait_mask(EMMC_STATUS, SR_CMD_INHIBIT | SR_DAT_INHIBIT,
               0, 1000000) < 0)
    return -1;
  uint32 c1 = rd(EMMC_CONTROL1) & ~C1_CLK_EN;
  wr(EMMC_CONTROL1, c1);
  delay_us(10);
  c1 &= ~0xffe0U;
  uint32 actual;
  c1 |= clock_divider(host->base_clock, hz, &actual) | C1_CLK_INTLEN;
  wr(EMMC_CONTROL1, c1);
  if(wait_mask(EMMC_CONTROL1, C1_CLK_STABLE, C1_CLK_STABLE, 1000000) < 0)
    return -1;
  wr(EMMC_CONTROL1, c1 | C1_CLK_EN);
  delay_us(1000);
  if(hz > SDIO_INIT_CLOCK)
    printf("arasan-sdio: bus clock %d Hz (asked %d)\n", actual, hz);
  WTRACE(1, 1, "arasan clock %d Hz (asked %d, base %d / divider %x)", actual, hz,
         host->base_clock, (c1 >> 8) & 0xff);
  return 0;
}

static int
arasan_set_bus_width(struct mmc_host *mmc, int width)
{
  (void)mmc;
  uint32 c0 = rd(EMMC_CONTROL0);
  if(width == 4)
    c0 |= C0_4BIT;
  else
    c0 &= ~C0_4BIT;
  wr(EMMC_CONTROL0, c0);
  WTRACE(1, 2, "arasan bus width %d-bit (CONTROL0=%x)", width, c0);
  return 0;
}

static int
wait_interrupt(uint32 wanted, uint32 timeout_us)
{
  uint64 ticks = ((uint64)r_cntfrq_el0() * timeout_us + 999999) / 1000000;
  uint64 start = r_cntvct_el0();
  do {
    uint32 irq = rd(EMMC_INTERRUPT);
    if(irq & (INT_ERROR | INT_ERROR_MASK))
      return -1;
    if(irq & wanted){
      wr(EMMC_INTERRUPT, wanted);
      return 0;
    }
  } while(r_cntvct_el0() - start < ticks);
  return -1;
}

// CPU copy through EMMC_DATA, one 32-bit FIFO word at a time: wait for the
// buffer-ready interrupt of each block, then move block_size bytes.  The
// caller's buffer may be unaligned and block_size need not be a multiple
// of 4 (byte-mode CMD53 of any length).
static int
arasan_pio_transfer(struct mmc_data *data)
{
  int write = data->flags == MMC_DATA_WRITE;
  uint32 ready = write ? INT_WRITE_RDY : INT_READ_RDY;
  uint32 available = write ? SR_WRITE_AVAIL : SR_READ_AVAIL;
  uint8 *p = data->buffer;

  for(uint32 b = 0; b < data->blocks; b++){
    uint32 left = data->block_size;
    if(wait_interrupt(ready, 1000000) < 0)
      return -1;
    while(left){
      uint32 n = left < 4 ? left : 4, word = 0;
      if(wait_mask(EMMC_STATUS, available, available, 1000000) < 0)
        return -1;
      if(write){
        memmove(&word, p, n);
        wr(EMMC_DATA, word);
      } else {
        word = rd(EMMC_DATA);
        memmove(p, &word, n);
      }
      p += n;
      left -= n;
    }
  }
  return wait_interrupt(INT_DATA_DONE, 1000000);
}

#if ARASAN_DMA
static inline volatile uint32 *
dma_reg(uint32 offset)
{
  return reg(DMA_BASE, DMA_CHANNEL * 0x100 + offset);
}

static void
cache_range(void *start, uint32 len, int invalidate)
{
  uint64 a = (uint64)start & ~63UL, end = (uint64)start + len;
  for(; a < end; a += 64){
    if(invalidate)
      asm volatile("dc civac, %0" :: "r"(a) : "memory");
    else
      asm volatile("dc cvac, %0" :: "r"(a) : "memory");
  }
  asm volatile("dsb sy" ::: "memory");
}

static void
dma_stop(void)
{
  *dma_reg(DMA_CS) = DMA_CS_ABORT;
  delay_us(10);
  *dma_reg(DMA_CS) = DMA_CS_RESET;
  delay_us(10);
}

// Move one CMD53's data with the system DMA engine paced by the EMMC DREQ.
// Data goes through a cache-line aligned bounce buffer, so the caller's
// buffer needs no alignment.  Returns 1 when the transfer is not suitable
// (the caller falls back to PIO), 0 on success, -1 on a DMA/data error,
// after which DMA stays off for this boot.
static int
arasan_dma_transfer(struct mmc_data *data)
{
  int write = data->flags == MMC_DATA_WRITE;
  uint32 len = data->block_size * data->blocks;
  uint64 start, ticks;

  if((data->block_size & 3) || len > DMA_BOUNCE_SIZE || len < 64)
    return 1;
  if(write){
    memmove(dma_bounce, data->buffer, len);
    cache_range(dma_bounce, len, 0);
  } else {
    cache_range(dma_bounce, len, 1);
  }
  memset(&dma_cb, 0, sizeof(dma_cb));
  dma_cb.ti = DMA_TI_PERMAP(DMA_DREQ_EMMC) | DMA_TI_WAIT_RESP |
              (write ? DMA_TI_SRC_INC | DMA_TI_DEST_DREQ
                     : DMA_TI_DEST_INC | DMA_TI_SRC_DREQ);
  dma_cb.source_ad = write ? DMA_BUS_RAM(V2P(dma_bounce)) : DMA_BUS_EMMC_DATA;
  dma_cb.dest_ad = write ? DMA_BUS_EMMC_DATA : DMA_BUS_RAM(V2P(dma_bounce));
  dma_cb.txfr_len = len;
  cache_range(&dma_cb, sizeof(dma_cb), 0);

  *dma_reg(DMA_CS) = DMA_CS_END | DMA_CS_INT;
  *dma_reg(DMA_CONBLK_AD) = DMA_BUS_RAM(V2P(&dma_cb));
  asm volatile("dsb sy" ::: "memory");
  *dma_reg(DMA_CS) = DMA_CS_ACTIVE | DMA_CS_WAIT_OUTSTANDING |
                     DMA_CS_PRIO(8) | DMA_CS_PANIC(8);

  ticks = (uint64)r_cntfrq_el0() / 10;       // 100 ms
  start = r_cntvct_el0();
  while((*dma_reg(DMA_CS) & DMA_CS_END) == 0){
    if((*dma_reg(DMA_CS) & DMA_CS_ERROR) || r_cntvct_el0() - start > ticks){
      printf("arasan-sdio: DMA %s %d bytes failed cs=%x debug=%x; using PIO\n",
             write ? "write" : "read", len, *dma_reg(DMA_CS),
             *dma_reg(DMA_DEBUG));
      dma_stop();
      dma_ok = 0;
      return -1;
    }
  }
  *dma_reg(DMA_CS) = DMA_CS_END | DMA_CS_INT;
  if(wait_interrupt(INT_DATA_DONE, 1000000) < 0){
    dma_ok = 0;
    return -1;
  }
  if(!write){
    cache_range(dma_bounce, len, 1);
    memmove(data->buffer, dma_bounce, len);
  }
  return 0;
}

static uint32
mailbox_dma_channels(void)
{
  uint32 *m = clock_message;
  memset(m, 0, 64);
  m[0] = 7 * sizeof(uint32);
  m[2] = MBOX_GET_DMA_CHANNELS;
  m[3] = 4;
  uint32 request = ((uint32)V2P(m) & ~0xfU) | MBOX_PROP_CH;
  asm volatile("dc cvac, %0" :: "r"(m) : "memory");
  asm volatile("dsb sy" ::: "memory");
  uint64 limit = r_cntvct_el0() + r_cntfrq_el0();
  while(*reg(MBOX_BASE, MBOX_STATUS) & MBOX_FULL)
    if(r_cntvct_el0() >= limit)
      return 0;
  *reg(MBOX_BASE, MBOX_WRITE) = request;
  for(;;){
    while(*reg(MBOX_BASE, MBOX_STATUS) & MBOX_EMPTY)
      if(r_cntvct_el0() >= limit)
        return 0;
    if((*reg(MBOX_BASE, MBOX_READ) & 0xf) == MBOX_PROP_CH)
      break;
  }
  asm volatile("dc ivac, %0\n\tdsb sy" :: "r"(m) : "memory");
  if(m[1] != 0x80000000U || (m[4] & 0x80000000U) == 0)
    return 0;
  return m[5];
}

static void
arasan_dma_init(void)
{
  uint32 mask = mailbox_dma_channels();
  if((mask & (1U << DMA_CHANNEL)) == 0){
    printf("arasan-sdio: DMA channel %d not free (mask=%x); PIO\n",
           DMA_CHANNEL, mask);
    return;
  }
  *reg(DMA_BASE, DMA_ENABLE) |= 1U << DMA_CHANNEL;
  dma_stop();
  dma_ok = 1;
  printf("arasan-sdio: CMD53 data via DMA channel %d (DREQ %d)\n",
         DMA_CHANNEL, DMA_DREQ_EMMC);
}
#endif

static int
arasan_request(struct mmc_host *mmc, struct mmc_request *mrq)
{
  (void)mmc;
  struct mmc_command *command = &mrq->cmd;
  struct mmc_data *data = mrq->data;
  uint32 inhibit = SR_CMD_INHIBIT | (data ? SR_DAT_INHIBIT : 0);
  if(wait_mask(EMMC_STATUS, inhibit, 0, 1000000) < 0)
    return -1;

  uint32 cmd = CMD_INDEX(command->opcode);
  switch(command->response_type){
  case MMC_RSP_NONE:
    cmd |= CMD_RSPNS_NONE;
    break;
  case MMC_RSP_R4:
    cmd |= CMD_RSPNS_48;
    break;
  default:
    cmd |= CMD_RSPNS_48 | CMD_CRCCHK_EN | CMD_IXCHK_EN;
    break;
  }
  if(data){
    if(data->block_size == 0 || data->block_size > 512 ||
       data->blocks == 0 || data->blocks > 511)
      return -1;
    wr(EMMC_BLKSIZECNT, data->block_size | (data->blocks << 16));
    cmd |= CMD_ISDATA | TM_BLKCNT_EN;
    if(data->blocks > 1)
      cmd |= TM_MULTI_BLOCK;   // SDIO: no auto CMD12, the count is in arg
    if(data->flags == MMC_DATA_READ)
      cmd |= TM_DAT_DIR_CH;
  }

  // Leave CARD_INT alone: wiping it here could lose a card interrupt that
  // latched just before this command, before arasan_sdio_irq() read it.
  wr(EMMC_INTERRUPT, ~INT_CARD_INT);
  wr(EMMC_ARG1, command->arg);
  wr(EMMC_CMDTM, cmd);
  if(wait_interrupt(INT_CMD_DONE, 1000000) < 0)
    goto fail;
  command->response[0] = rd(EMMC_RESP0);

  if(data){
#if ARASAN_DMA
    int r = dma_ok ? arasan_dma_transfer(data) : 1;
    if(r < 0)
      goto fail;
    if(r > 0 && arasan_pio_transfer(data) < 0)
      goto fail;
#else
    if(arasan_pio_transfer(data) < 0)
      goto fail;
#endif
  }
  return 0;

fail:
  printf("arasan-sdio: request CMD%d failed status=%x irq=%x c1=%x\n",
         command->opcode, rd(EMMC_STATUS), rd(EMMC_INTERRUPT),
         rd(EMMC_CONTROL1));
  wr(EMMC_INTERRUPT, ~INT_CARD_INT);
  wr(EMMC_CONTROL1, rd(EMMC_CONTROL1) | C1_SRST_CMD | C1_SRST_DATA);
  wait_mask(EMMC_CONTROL1, C1_SRST_CMD | C1_SRST_DATA, 0, 1000000);
  return -1;
}

static const struct mmc_host_ops arasan_ops = {
  .request = arasan_request,
  .set_clock = arasan_set_clock,
  .set_bus_width = arasan_set_bus_width,
};

static int
arasan_probe(struct device *dev)
{
  gpio_init();
  WTRACE(1, 1, "arasan probe EMMC=%p GPIO34-39 ALT3 pull-up 35-39 (GPPUDCLK1=0xf8)",
         (void*)EMMC_BASE);
  wr(EMMC_CONTROL1, rd(EMMC_CONTROL1) | C1_SRST_HC);
  if(wait_mask(EMMC_CONTROL1, C1_SRST_HC, 0, 1000000) < 0){
    printf("arasan-sdio: host reset failed\n");
    return -1;
  }
  wr(EMMC_CONTROL2, 0);
  wr(EMMC_IRPT_EN, 0);
  // Card-interrupt detection (status enable bit 8) stays off until
  // brcmfmac claims the interrupt: see arasan_card_irq_on().
  wr(EMMC_IRPT_MASK, ~INT_CARD_INT);
  wr(EMMC_INTERRUPT, 0xffffffffU);
  wr(EMMC_CONTROL1, (rd(EMMC_CONTROL1) & ~(0xfU << 16)) | (0xeU << 16));

  memset(&arasan, 0, sizeof(arasan));
  arasan.dev = dev;
  arasan.base_clock = mailbox_clock();
  if(arasan.base_clock == 0){
    uint32 mhz = (rd(EMMC_CAP0) >> 8) & 0xff;
    arasan.base_clock = mhz ? mhz * 1000000U : 200000000U;
  }
  arasan.mmc.name = "mmc1-arasan";
  arasan.mmc.parent = dev;
  arasan.mmc.ops = &arasan_ops;
  arasan.mmc.private = &arasan;
  arasan.mmc.max_blocks = 511;
  arasan.mmc.max_hz = SDIO_CLOCK_HS;
  dev->driver_data = &arasan;
  if(arasan_set_clock(&arasan.mmc, SDIO_INIT_CLOCK) < 0)
    return -1;

  printf("arasan-sdio: host base-clock=%d Hz, probing GPIO34-39\n",
         arasan.base_clock);
  // CAP0 bit 19 = ADMA2, bit 22 = SDMA.  The BCM2837 instance is wired
  // without a usable bus master (Linux: SDHCI_QUIRK_MISSING_CAPS, PIO
  // only), so ADMA2 is not used even if the bit reads as set.
  printf("arasan-sdio: CAP0=%x (ADMA2 bit %d, SDMA bit %d; not used)\n",
         rd(EMMC_CAP0), (rd(EMMC_CAP0) >> 19) & 1, (rd(EMMC_CAP0) >> 22) & 1);
#if ARASAN_DMA
  arasan_dma_init();
#endif
  // sdio_scan_host() picks the data clock (25 MHz, or 50 MHz high speed)
  // after the card is selected and on the 4-bit bus.
  if(mmc_add_host(&arasan.mmc) < 0){
    printf("arasan-sdio: no SDIO device found\n");
    return 0;
  }
  return 0;
}

static void
arasan_remove(struct device *dev)
{
  struct arasan_host *host = dev ? dev->driver_data : 0;
  if(host && host->mmc.registered)
    mmc_remove_host(&host->mmc);
  wr(EMMC_IRPT_EN, 0);
  wr(EMMC_IRPT_MASK, 0);
}

// SDIO card interrupt (DAT1).  SDHCI spec, Card Interrupt Status Enable:
// "the Host Driver should clear the Card Interrupt Status Enable before
// servicing the Card Interrupt and should set this bit again after all
// interrupt requests from the card are cleared to prevent inadvertent
// interrupts"; card-interrupt detection stops while the bit is clear and
// restarts when it is set.  Linux's sdhci_enable_sdio_irq_nolock() toggles
// it together with the signal enable.  This driver used to leave the status
// enable (IRPT_MASK) on all the time and toggle only the signal enable
// (IRPT_EN), so a CARD_INT latched while the card was being serviced (or
// by DAT1 activity during our own CMD53s) signalled again the moment
// NAPI re-enabled the IRQ: on a 3B+ a stream of "spurious" interrupts
// (CCCR INT_PENDING clear) back to back during a join.
static void
arasan_card_irq_on(void)
{
  // Clear while detection is still off, so nothing stale survives; a card
  // that still holds DAT1 low latches CARD_INT again once detection restarts.
  wr(EMMC_INTERRUPT, INT_CARD_INT);
  wr(EMMC_IRPT_MASK, rd(EMMC_IRPT_MASK) | INT_CARD_INT);
  wr(EMMC_IRPT_EN, INT_CARD_INT);
}

static void
arasan_card_irq_off(void)
{
  wr(EMMC_IRPT_EN, 0);
  wr(EMMC_IRPT_MASK, rd(EMMC_IRPT_MASK) & ~INT_CARD_INT);
  wr(EMMC_INTERRUPT, INT_CARD_INT);
}

void
arasan_sdio_irq_enable(void)
{
  arasan_card_irq_pending = 0;
  arasan_card_irq_on();
  WTRACE(1, 5, "arasan IRPT_EN=CARD_INT: DAT1 card interrupt -> IRQ %d enabled", SDIO_IRQ);
}

void
arasan_sdio_irq(void)
{
  uint32 status = rd(EMMC_INTERRUPT);
  if(status & INT_CARD_INT){
    // Stop card-interrupt detection until the deferred SDPCM drain has
    // acknowledged the interrupt inside the BCM43455.
    arasan_card_irq_off();
    arasan_card_irq_pending = 1;
    arasan_card_irq_count++;
    brcmfmac_sdio_irq();
  }
}

int
arasan_sdio_irq_pending(void)
{
  return arasan_card_irq_pending;
}

void
arasan_sdio_irq_complete(void)
{
  arasan_card_irq_pending = 0;
  arasan_card_irq_on();
}

void
arasan_sdio_driver_init(void)
{
  static struct device dev = {
    .name = "bcm2837-arasan-sdio",
    .id = 1,
    .resource = {
      { V2P_WO(EMMC_BASE), V2P_WO(EMMC_BASE) + 0xff,
        IORESOURCE_MEM, "Arasan SDHCI/SDIO" },
      { V2P_WO(GPIO_BASE), V2P_WO(GPIO_BASE) + 0xff,
        IORESOURCE_MEM, "GPIO34-39" },
      { V2P_WO(MBOX_BASE), V2P_WO(MBOX_BASE) + 0x3f,
        IORESOURCE_MEM, "property mailbox" },
      { SDIO_IRQ, SDIO_IRQ, IORESOURCE_IRQ, "Arasan SDIO IRQ" },
    },
    .nresource = 4,
  };
  static struct device_driver drv = {
    .name = "bcm2837-arasan-sdio",
    .probe = arasan_probe,
    .remove = arasan_remove,
  };
  arasan_device = &dev;
  arasan_driver = &drv;
  platform_device_register(&dev);
  platform_driver_register(&drv);
}

// Order 1: the WiFi SDIO host, probed before its brcmfmac client.
module_init_ord("arasan-sdio", arasan_sdio_driver_init, 1);

void
arasan_sdio_driver_exit(void)
{
  if(arasan_driver)
    driver_unregister(arasan_driver);
  if(arasan_device)
    device_unregister(arasan_device);
  arasan_driver = 0;
  arasan_device = 0;
}
