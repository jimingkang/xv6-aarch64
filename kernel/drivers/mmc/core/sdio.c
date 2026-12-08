// Minimal MMC/SDIO core.  Host-controller drivers provide mmc_host_ops;
// this layer enumerates functions and binds them to drivers on sdio_bus.

#include <kernel/types.h>
#include "aarch64.h"
#include <kernel/defs.h>
#include <kernel/device.h>
#include <kernel/sdio.h>
#include <kernel/sdio_trace.h>
#include <kernel/wifi_trace.h>

#define CMD0   0
#define CMD3   3
#define CMD5   5
#define CMD7   7
#define CMD52 52
#define CMD53 53

#define CCCR_IO_ENABLE       0x02
#define CCCR_IO_READY        0x03
#define CCCR_INT_ENABLE      0x04
#define CCCR_BUS_INTERFACE   0x07
#define CCCR_CARD_CAPS       0x08
#define CCCR_CAPS_SMB        0x02      // multi-block (block-mode CMD53)
#define CCCR_CIS_PTR         0x09
#define CCCR_SPEED           0x13
#define CCCR_SPEED_SHS       0x01      // card supports high speed
#define CCCR_SPEED_EHS       0x02      // enable high speed
#define FBR_BASE(fn)         ((fn) * 0x100)
#define FBR_CLASS(fn)        (FBR_BASE(fn) + 0x00)
#define FBR_CIS(fn)          (FBR_BASE(fn) + 0x09)
#define FBR_BLKSIZE(fn)      (FBR_BASE(fn) + 0x10)
#define CISTPL_END           0xff
#define CISTPL_MANFID        0x20

#define SDIO_CONTAINER(ptr, type, member) \
  ((type *)((char *)(ptr) - __builtin_offsetof(type, member)))

static struct mmc_host *hosts[MMC_MAX_HOSTS];
static int nhost;
static struct sdio_card cards[MMC_MAX_HOSTS];
static struct sdio_func functions[MMC_MAX_HOSTS][SDIO_MAX_FUNCS];
static char host_names[MMC_MAX_HOSTS][DEVICE_NAME_MAX];
static char card_names[MMC_MAX_HOSTS][DEVICE_NAME_MAX];
static char function_names[MMC_MAX_HOSTS][SDIO_MAX_FUNCS][DEVICE_NAME_MAX];
static struct bus_type mmc_bus = {
  .name = "mmc",
};

static struct sdio_func *
find_card_func(struct mmc_host *host, uint16 vendor, uint16 device)
{
  for(int i = 0; i < host->function_count; i++){
    struct sdio_func *func = host->functions[i];
    if(func && func->vendor == vendor && func->device == device)
      return func;
  }
  return 0;
}

static int
sdio_match(struct device *dev, struct device_driver *driver)
{
  struct sdio_func *func = SDIO_CONTAINER(dev, struct sdio_func, dev);
  struct sdio_driver *sdrv = SDIO_CONTAINER(driver, struct sdio_driver, driver);
  const struct sdio_device_id *id;

  if(sdrv->id_table == 0)
    return 0;
  for(id = sdrv->id_table; id->vendor || id->device || id->function; id++){
    if((id->vendor == SDIO_ANY_ID || id->vendor == func->vendor) &&
       (id->device == SDIO_ANY_ID || id->device == func->device) &&
       (id->function == 0 || id->function == func->function))
      return 1;
  }
  return 0;
}

static int
sdio_probe(struct device *dev)
{
  struct sdio_func *func = SDIO_CONTAINER(dev, struct sdio_func, dev);
  struct sdio_driver *sdrv;
  if(dev->driver == 0)
    return -1;
  sdrv = SDIO_CONTAINER(dev->driver, struct sdio_driver, driver);
  return sdrv->probe ? sdrv->probe(func) : 0;
}

static void
sdio_remove(struct device *dev)
{
  struct sdio_func *func = SDIO_CONTAINER(dev, struct sdio_func, dev);
  struct sdio_driver *sdrv;
  if(dev->driver == 0)
    return;
  sdrv = SDIO_CONTAINER(dev->driver, struct sdio_driver, driver);
  if(sdrv->remove)
    sdrv->remove(func);
}

struct bus_type sdio_bus = {
  .name = "sdio",
  .match = sdio_match,
  .probe = sdio_probe,
  .remove = sdio_remove,
};

void
sdio_bus_init(void)
{
  memset(hosts, 0, sizeof(hosts));
  memset(cards, 0, sizeof(cards));
  memset(functions, 0, sizeof(functions));
  nhost = 0;
  bus_register(&mmc_bus);
  bus_register(&sdio_bus);
}

int
sdio_bus_exit(void)
{
  if(nhost != 0)
    return -1;
  if(bus_unregister(&sdio_bus) < 0)
    return -1;
  return bus_unregister(&mmc_bus);
}

#if SDIO_TRACE
// One decoded line per command (make SDIO_TRACE=1, see sdio_trace.h).  The
// argument and response layouts are those of SDIO spec 3.0 sections 5.1-5.3.
static int sdio_trace_count;

static void
sdio_trace_cmd(struct mmc_request *mrq, int result)
{
  struct mmc_command *c = &mrq->cmd;
  uint32 a = c->arg, r = c->response[0];

  if(SDIO_TRACE_LIMIT && sdio_trace_count >= SDIO_TRACE_LIMIT){
    if(sdio_trace_count++ == SDIO_TRACE_LIMIT)
      printf("sdio-cmd: ... SDIO_TRACE_LIMIT=%d reached, command lines off\n",
             SDIO_TRACE_LIMIT);
    return;
  }
  sdio_trace_count++;
  if(result < 0){
    printf("sdio-cmd: CMD%d arg=%x -> host error (no/bad response)\n",
           c->opcode, a);
    return;
  }
  switch(c->opcode){
  case CMD0:
    printf("sdio-cmd: CMD0 GO_IDLE arg=%x (no response)\n", a);
    break;
  case CMD5:
    printf("sdio-cmd: CMD5 IO_SEND_OP_COND arg=%x R4=%x IORDY=%d nfn=%d mem=%d ocr=%x\n",
           a, r, (r >> 31) & 1, (r >> 28) & 7, (r >> 27) & 1, r & 0xffffff);
    break;
  case CMD3:
    printf("sdio-cmd: CMD3 SEND_RELATIVE_ADDR R6=%x rca=%x status=%x\n",
           r, r >> 16, r & 0xffff);
    break;
  case CMD7:
    printf("sdio-cmd: CMD7 SELECT_CARD arg=%x R1b=%x\n", a, r);
    break;
  case CMD52:
    printf("sdio-cmd: CMD52 %s F%d %x %s %x  arg=%x R5 flags=%x state=%d\n",
           (a >> 31) ? "W" : "R", (a >> 28) & 7, (a >> 9) & 0x1ffff,
           (a >> 31) ? "<-" : "->",
           (a >> 31) ? (a & 0xff) : (r & 0xff), a, (r >> 8) & 0xff,
           (r >> 12) & 3);
    break;
  case CMD53:
    printf("sdio-cmd: CMD53 %s F%d %x %s %s count=%d%s  arg=%x R5 flags=%x\n",
           (a >> 31) ? "W" : "R", (a >> 28) & 7, (a >> 9) & 0x1ffff,
           (a >> 27) & 1 ? "block" : "byte",
           (a >> 26) & 1 ? "inc" : "fixed",
           (a & 0x1ff) ? (a & 0x1ff) : 512,
           (a >> 27) & 1 ? " blocks" : " bytes", a, (r >> 8) & 0xff);
#if SDIO_TRACE >= 2
    if(mrq->data){
      uint8 *b = mrq->data->buffer;
      int n = mrq->data->block_size < 16 ? mrq->data->block_size : 16;
      printf("sdio-cmd:   data");
      for(int i = 0; i < n; i++)
        printf(" %x", b[i]);
      printf("\n");
    }
#endif
    break;
  default:
    printf("sdio-cmd: CMD%d arg=%x resp=%x\n", c->opcode, a, r);
    break;
  }
}
#endif

static int
mmc_request_sync(struct mmc_host *host, struct mmc_request *mrq)
{
  int result;

  if(host == 0 || host->ops == 0 || host->ops->request == 0)
    return -1;
  // Initial enumeration runs on the boot CPU before userinit(), when there
  // is no current proc and no other CPU can submit an MMC request.  xv6's
  // sleeplock records myproc()->pid, so use it only once process context
  // exists.  Runtime control/NAPI/workqueue requests always take the lock.
  if(myproc() == 0){
    result = host->ops->request(host, mrq);
#if SDIO_TRACE
    sdio_trace_cmd(mrq, result);
#endif
    return result;
  }
  // The command, argument, interrupt-status and data registers belong to the
  // host, not to an SDIO function.  Serialize the whole transaction just as
  // Linux's MMC core serializes access while a caller owns the host.
  acquiresleep(&host->request_lock);
  result = host->ops->request(host, mrq);
#if SDIO_TRACE
  sdio_trace_cmd(mrq, result);
#endif
  releasesleep(&host->request_lock);
  return result;
}

static int
mmc_command(struct mmc_host *host, uint32 opcode, uint32 arg,
            int response_type, uint32 *response)
{
  struct mmc_request mrq;
  memset(&mrq, 0, sizeof(mrq));
  mrq.cmd.opcode = opcode;
  mrq.cmd.arg = arg;
  mrq.cmd.response_type = response_type;
  if(mmc_request_sync(host, &mrq) < 0)
    return -1;
  if(response)
    *response = mrq.cmd.response[0];
  return 0;
}

static int
cmd52_host(struct mmc_host *host, int function, int write, uint32 addr,
           uint8 *value)
{
  uint32 response, arg;
  if(function < 0 || function > 7 || addr > 0x1ffff || value == 0)
    return -1;
  arg = (write ? 1U << 31 : 0) | ((uint32)function << 28) |
        ((addr & 0x1ffff) << 9) | (write ? *value : 0);
  if(mmc_command(host, CMD52, arg, MMC_RSP_R5, &response) < 0 ||
     (response & 0xcb00))
    return -1;
  *value = response & 0xff;
  return 0;
}

int
sdio_cmd52(struct sdio_func *func, int write, uint32 addr, uint8 *value)
{
  if(func == 0)
    return -1;
  return cmd52_host(func->host, func->function, write, addr, value);
}

int
sdio_cmd53(struct sdio_func *func, int write, uint32 addr,
           int increment, void *buffer, int len)
{
  struct mmc_request mrq;
  struct mmc_data data;
  uint32 count;
  if(func == 0 || buffer == 0 || len <= 0 || len > 512 || addr > 0x1ffff)
    return -1;
  count = len == 512 ? 0 : len;
  memset(&mrq, 0, sizeof(mrq));
  memset(&data, 0, sizeof(data));
  mrq.cmd.opcode = CMD53;
  mrq.cmd.response_type = MMC_RSP_R5;
  mrq.cmd.arg = (write ? 1U << 31 : 0) |
                ((uint32)func->function << 28) |
                (increment ? 1U << 26 : 0) |
                ((addr & 0x1ffff) << 9) | count;
  data.buffer = buffer;
  data.block_size = len;
  data.blocks = 1;
  data.flags = write ? MMC_DATA_WRITE : MMC_DATA_READ;
  mrq.data = &data;
  if(mmc_request_sync(func->host, &mrq) < 0 ||
     (mrq.cmd.response[0] & 0xcb00))
    return -1;
  return 0;
}

// Block-mode CMD53: `blocks` blocks of func->block_size bytes (the FBR value
// programmed by sdio_set_block_size).  The 9-bit count field cannot say 512
// (0 means "until CMD52 abort"), so at most 511 blocks per command.
int
sdio_cmd53_blocks(struct sdio_func *func, int write, uint32 addr,
                  int increment, void *buffer, int blocks)
{
  struct mmc_request mrq;
  struct mmc_data data;
  if(func == 0 || buffer == 0 || blocks <= 0 || blocks > 511 ||
     addr > 0x1ffff || func->block_size == 0 ||
     blocks > (func->host->max_blocks ? func->host->max_blocks : 1))
    return -1;
  memset(&mrq, 0, sizeof(mrq));
  memset(&data, 0, sizeof(data));
  mrq.cmd.opcode = CMD53;
  mrq.cmd.response_type = MMC_RSP_R5;
  mrq.cmd.arg = (write ? 1U << 31 : 0) |
                ((uint32)func->function << 28) | (1U << 27) |
                (increment ? 1U << 26 : 0) |
                ((addr & 0x1ffff) << 9) | (uint32)blocks;
  data.buffer = buffer;
  data.block_size = func->block_size;
  data.blocks = blocks;
  data.flags = write ? MMC_DATA_WRITE : MMC_DATA_READ;
  mrq.data = &data;
  if(mmc_request_sync(func->host, &mrq) < 0 ||
     (mrq.cmd.response[0] & 0xcb00))
    return -1;
  return 0;
}

// Read or write `len` bytes as Linux's sdio_io_rw_ext_helper() does: whole
// blocks with block-mode CMD53 (when the card and host allow it), then the
// tail with byte-mode CMD53 of at most func->max_byte bytes each.  With
// `increment` the card address advances with the data (a memory window);
// without it every command targets the same FIFO address.
int
sdio_rw(struct sdio_func *func, int write, uint32 addr, int increment,
        void *buffer, int len)
{
  uint8 *p = buffer;
  int max_byte;

  if(func == 0 || buffer == 0 || len <= 0)
    return -1;
  max_byte = func->max_byte ? func->max_byte : 512;
  if(max_byte > 512)
    max_byte = 512;
  while(len > 0){
    int bs = func->block_size;
    int max_blocks = func->host->max_blocks ? func->host->max_blocks : 1;
    if(max_blocks > 511)
      max_blocks = 511;
    if(func->block_mode && bs > 0 && len >= bs){
      int blocks = len / bs;
      if(blocks > max_blocks)
        blocks = max_blocks;
      if(sdio_cmd53_blocks(func, write, addr, increment, p, blocks) < 0)
        return -1;
      if(increment)
        addr += (uint32)blocks * bs;
      p += blocks * bs;
      len -= blocks * bs;
      continue;
    }
    int chunk = len < max_byte ? len : max_byte;
    if(sdio_cmd53(func, write, addr, increment, p, chunk) < 0)
      return -1;
    if(increment)
      addr += chunk;
    p += chunk;
    len -= chunk;
  }
  return 0;
}

// Program FBR(fn) I/O block size (0x10/0x11) and read it back.  The card
// uses this size for block-mode CMD53; some cards (and in practice the
// Broadcom F1) also limit byte-mode transfers to it.  Block mode is enabled
// only when the card reports SMB in CCCR 0x08 and the host can do more than
// one block per request.
int
sdio_set_block_size(struct sdio_func *func, uint16 size)
{
  uint8 lo = size & 0xff, hi = size >> 8, rlo = 0, rhi = 0;
  if(func == 0 || size == 0 || size > 2048)
    return -1;
  if(cmd52_host(func->host, 0, 1, FBR_BLKSIZE(func->function), &lo) < 0 ||
     cmd52_host(func->host, 0, 1, FBR_BLKSIZE(func->function) + 1, &hi) < 0 ||
     cmd52_host(func->host, 0, 0, FBR_BLKSIZE(func->function), &rlo) < 0 ||
     cmd52_host(func->host, 0, 0, FBR_BLKSIZE(func->function) + 1, &rhi) < 0)
    return -1;
  if((rlo | ((uint16)rhi << 8)) != size){
    printf("sdio: F%d block size %d not accepted (reads %d)\n",
           func->function, size, rlo | ((uint16)rhi << 8));
    return -1;
  }
  func->block_size = size;
  func->block_mode = SDIO_BLOCK_MODE && func->card &&
                     (func->card->caps & CCCR_CAPS_SMB) &&
                     func->host->max_blocks > 1;
  return 0;
}

int
sdio_enable_func(struct sdio_func *func)
{
  uint8 enable, ready;
  uint64 start, timeout;
  if(func == 0 || cmd52_host(func->host, 0, 0, CCCR_IO_ENABLE, &enable) < 0)
    return -1;
  enable |= 1U << func->function;
  if(cmd52_host(func->host, 0, 1, CCCR_IO_ENABLE, &enable) < 0)
    return -1;
  start = r_cntvct_el0();
  timeout = (uint64)r_cntfrq_el0() * 3;
  do {
    if(cmd52_host(func->host, 0, 0, CCCR_IO_READY, &ready) == 0 &&
       (ready & (1U << func->function))){
      WTRACE(1, func->function == 1 ? 3 : 5,
             "sdio CMD52 CCCR IO_ENABLE=%x -> IO_READY=%x: F%d ready after %d us",
             enable, ready, func->function,
             (int)((r_cntvct_el0() - start) * 1000000 / r_cntfrq_el0()));
      return 0;
    }
    asm volatile("yield" ::: "memory");
  } while(r_cntvct_el0() - start < timeout);
  return -1;
}

int
sdio_claim_irq(struct sdio_func *func)
{
  uint8 enable;
  if(func == 0 || cmd52_host(func->host, 0, 0,
                             CCCR_INT_ENABLE, &enable) < 0)
    return -1;
  enable |= 1U | (1U << func->function); // master + this function
  WTRACE(1, 5, "sdio CMD52 CCCR INT_ENABLE=%x (master + F%d)", enable, func->function);
  return cmd52_host(func->host, 0, 1, CCCR_INT_ENABLE, &enable);
}

// CCCR INT_PENDING: bit n set when function n asserts its interrupt.  A
// CMD52, so it does not move data on DAT[3:0].
int
sdio_int_pending(struct sdio_func *func, uint8 *pending)
{
  if(func == 0)
    return -1;
  return cmd52_host(func->host, 0, 0, 0x05, pending);
}

void
sdio_release_irq(struct sdio_func *func)
{
  uint8 enable;
  if(func == 0 || cmd52_host(func->host, 0, 0,
                             CCCR_INT_ENABLE, &enable) < 0)
    return;
  enable &= ~(1U << func->function);
  if((enable & 0xfe) == 0)
    enable &= ~1U;
  cmd52_host(func->host, 0, 1, CCCR_INT_ENABLE, &enable);
}

static int
read_cis_id(struct mmc_host *host, int function, uint32 cis,
            uint16 *vendor, uint16 *device)
{
  uint8 tuple, len, value[4];
  for(int n = 0; n < 256; n++){
    if(cmd52_host(host, 0, 0, cis++, &tuple) < 0)
      return -1;
    if(tuple == CISTPL_END)
      break;
    if(tuple == 0)
      continue;
    if(cmd52_host(host, 0, 0, cis++, &len) < 0)
      return -1;
    if(tuple == CISTPL_MANFID && len >= 4){
      for(int i = 0; i < 4; i++)
        if(cmd52_host(host, 0, 0, cis + i, &value[i]) < 0)
          return -1;
      *vendor = value[0] | ((uint16)value[1] << 8);
      *device = value[2] | ((uint16)value[3] << 8);
      return 0;
    }
    cis += len;
  }
  (void)function;
  return -1;
}

static void
make_func_name(char *name, int host_index, int function)
{
  // Stable Linux-like name: sdio0:1, sdio0:2, ...
  name[0] = 's'; name[1] = 'd'; name[2] = 'i'; name[3] = 'o';
  name[4] = '0' + host_index;
  name[5] = ':';
  name[6] = '0' + function;
  name[7] = 0;
}

static void
make_mmc_name(char *name, int host_index, int card)
{
  name[0] = 'm'; name[1] = 'm'; name[2] = 'c';
  name[3] = '0' + host_index;
  if(card){
    name[4] = ':'; name[5] = '0'; name[6] = '0'; name[7] = '0'; name[8] = '1';
    name[9] = 0;
  } else {
    name[4] = 0;
  }
}

static int sdio_high_speed;

#if SDIO_HS
// Read `len` bytes of the common CIS (static tuples, read-only) with one
// byte-mode CMD53 on function 0: a data-line check that does not depend on
// any function being enabled.
static int
sdio_read_cis_block(struct mmc_host *host, uint8 *buf, int len)
{
  struct sdio_func f0;
  uint32 cis = 0;
  uint8 byte;
  for(int i = 0; i < 3; i++){
    if(cmd52_host(host, 0, 0, CCCR_CIS_PTR + i, &byte) < 0)
      return -1;
    cis |= (uint32)byte << (8 * i);
  }
  if(cis == 0 || cis > 0x1ffff - len)
    return -1;
  memset(&f0, 0, sizeof(f0));
  f0.host = host;
  f0.function = 0;
  memset(buf, 0, len);
  return sdio_cmd53(&f0, 0, cis, 1, buf, len);
}

#endif

// Choose the bus clock after CMD7 and the 4-bit switch.  Default speed is
// 25 MHz.  With SDIO_HS, a card that sets SHS in CCCR 0x13 gets EHS and the
// host goes to 50 MHz, but only if a 32-byte CMD53 read of the common CIS
// at 50 MHz matches the same read at 25 MHz; otherwise EHS is cleared and the
// bus stays at 25 MHz.  (The Pi 3 Arasan host has no usable high-speed
// timing bit -- Linux's SDHCI_QUIRK_NO_HISPD_BIT -- so only the clock and
// the card's EHS change.)
static void
sdio_set_speed(struct mmc_host *host)
{
  uint32 hz = SDIO_CLOCK_DEFAULT;
  sdio_high_speed = 0;
  if(host->ops->set_clock == 0)
    return;
  if(host->max_hz && host->max_hz < hz)
    hz = host->max_hz;
  host->ops->set_clock(host, hz);
  host->clock = hz;
#if SDIO_HS
  {
    uint8 speed, ref[32], fast[32];
    if(host->max_hz < SDIO_CLOCK_HS ||
       cmd52_host(host, 0, 0, CCCR_SPEED, &speed) < 0 ||
       (speed & CCCR_SPEED_SHS) == 0)
      return;
    if(sdio_read_cis_block(host, ref, sizeof(ref)) < 0){
      printf("sdio: high speed skipped: CIS read-back failed at 25 MHz\n");
      return;
    }
    speed |= CCCR_SPEED_EHS;
    if(cmd52_host(host, 0, 1, CCCR_SPEED, &speed) < 0)
      return;
    host->ops->set_clock(host, SDIO_CLOCK_HS);
    host->clock = SDIO_CLOCK_HS;
    if(sdio_read_cis_block(host, fast, sizeof(fast)) == 0 &&
       memcmp(ref, fast, sizeof(ref)) == 0){
      sdio_high_speed = 1;
      printf("sdio: high speed, bus clock %d Hz\n", SDIO_CLOCK_HS);
      return;
    }
    printf("sdio: 50 MHz read-back mismatch; staying at 25 MHz\n");
    host->ops->set_clock(host, hz);
    host->clock = hz;
    speed &= ~CCCR_SPEED_EHS;
    cmd52_host(host, 0, 1, CCCR_SPEED, &speed);
  }
#endif
}

int
sdio_scan_host(struct mmc_host *host)
{
  uint32 response, ocr;
  uint8 byte;
  int host_index = -1, count, ready = 0;

  for(int i = 0; i < nhost; i++)
    if(hosts[i] == host)
      host_index = i;
  if(host_index < 0)
    return -1;

  mmc_command(host, CMD0, 0, MMC_RSP_NONE, 0);
  if(mmc_command(host, CMD5, 0, MMC_RSP_R4, &ocr) < 0)
    return -1;
  count = (ocr >> 28) & 7;
  WTRACE(1, 2, "sdio CMD0 reset; CMD5 arg=0 -> OCR=%x functions=%d", ocr, count);
  if(count == 0)
    return -1;
  // Keep issuing the operational CMD5 until the card sets IORDY (bit 31).
  // The first answer also tells us how many I/O functions the card exposes.
  for(int retry = 0; retry < 1000; retry++){
    if(mmc_command(host, CMD5, ocr & 0x00ffffff,
                   MMC_RSP_R4, &response) < 0)
      return -1;
    if(response & (1U << 31)){
      ready = 1;
      WTRACE(1, 2, "sdio CMD5 arg=%x -> R4=%x IORDY after %d tries",
             ocr & 0x00ffffff, response, retry + 1);
      break;
    }
  }
  if(!ready)
    return -1;
  if(mmc_command(host, CMD3, 0, MMC_RSP_R6, &response) < 0)
    return -1;
  host->rca = response >> 16;
  host->ocr = ocr;
  if(mmc_command(host, CMD7, (uint32)host->rca << 16, MMC_RSP_R1, 0) < 0)
    return -1;
  WTRACE(1, 2, "sdio CMD3 -> RCA=%x; CMD7 select card", host->rca);

  if(cmd52_host(host, 0, 0, CCCR_BUS_INTERFACE, &byte) == 0){
    byte = (byte & ~3U) | 2U;
    cmd52_host(host, 0, 1, CCCR_BUS_INTERFACE, &byte);
    WTRACE(1, 2, "sdio CMD52 F0 CCCR BUS_INTERFACE=%x (4-bit)", byte);
    if(host->ops->set_bus_width)
      host->ops->set_bus_width(host, 4);
  }
  sdio_set_speed(host);

  if(count > SDIO_MAX_FUNCS)
    count = SDIO_MAX_FUNCS;
  host->card = &cards[host_index];
  memset(host->card, 0, sizeof(*host->card));
  make_mmc_name(card_names[host_index], host_index, 1);
  host->card->dev.name = card_names[host_index];
  host->card->dev.id = host_index;
  host->card->dev.parent = &host->dev;
  host->card->dev.bus = &mmc_bus;
  host->card->host = host;
  host->card->ocr = host->ocr;
  host->card->rca = host->rca;
  if(cmd52_host(host, 0, 0, CCCR_CARD_CAPS, &byte) == 0)
    host->card->caps = byte;
  host->card->high_speed = sdio_high_speed;
  if(device_register(&host->card->dev) < 0){
    host->card = 0;
    return -1;
  }
  host->function_count = count;
  {
    struct sdio_func *func = 0;
    for(int fn = 1; fn <= count; fn++){
      struct sdio_func *f = &functions[host_index][fn - 1];
      uint32 cis = 0;
      memset(f, 0, sizeof(*f));
      f->host = host;
      f->function = fn;
      f->block_size = 0;     // unknown until sdio_set_block_size()
      f->max_byte = 512;
      f->card = host->card;
      if(cmd52_host(host, 0, 0, FBR_CLASS(fn), &f->class) < 0)
        continue;
      for(int i = 0; i < 3; i++){
        if(cmd52_host(host, 0, 0, FBR_CIS(fn) + i, &byte) < 0)
          break;
        cis |= (uint32)byte << (8 * i);
      }
      f->cis = cis;
      if(read_cis_id(host, fn, cis, &f->vendor, &f->device) < 0)
        continue;
      WTRACE(1, 2, "sdio CMD52 FBR%d class=%x CIS=%x -> vendor=%x device=%x",
             fn, f->class, cis, f->vendor, f->device);
      make_func_name(function_names[host_index][fn - 1], host_index, fn);
      f->dev.name = function_names[host_index][fn - 1];
      f->dev.id = fn;
      f->dev.parent = &host->card->dev;
      f->dev.bus = &sdio_bus;
      host->functions[fn - 1] = f;
      printf("sdio: %s vendor=%x device=%x class=%x\n",
             f->dev.name, f->vendor, f->device, f->class);
      device_register(&f->dev);
    }

    // Verify that the Broadcom functions belong to the card just registered.
    if((func = find_card_func(host, SDIO_VENDOR_BROADCOM, SDIO_DEVICE_BCM43430)) != 0 ||
       (func = find_card_func(host, SDIO_VENDOR_BROADCOM, SDIO_DEVICE_BCM43455)) != 0){
      for(int i = 0; i < host->function_count; i++){
        struct sdio_func *f = host->functions[i];
        if(f && f->vendor == func->vendor && f->device == func->device)
          f->card = host->card;
      }
      printf("sdio: card %s func1/2 grouped as one device vendor=%x device=%x\n",
             func->dev.name, func->vendor, func->device);
    }
  }
  return 0;
}


int
mmc_add_host(struct mmc_host *host)
{
  int index;
  if(host == 0 || host->ops == 0 || host->ops->request == 0 ||
     nhost >= MMC_MAX_HOSTS)
    return -1;
  initsleeplock(&host->request_lock, "mmc-request");
  index = nhost;
  make_mmc_name(host_names[index], index, 0);
  host->dev.name = host_names[index];
  host->dev.id = index;
  host->dev.parent = host->parent;
  host->dev.bus = &mmc_bus;
  if(device_register(&host->dev) < 0)
    return -1;
  host->registered = 1;
  hosts[nhost++] = host;
  return sdio_scan_host(host);
}

int
mmc_remove_host(struct mmc_host *host)
{
  int i, found = -1;
  if(host == 0)
    return -1;
  for(i = 0; i < nhost; i++)
    if(hosts[i] == host){
      found = i;
      break;
    }
  if(found < 0)
    return -1;
  for(i = 0; i < host->function_count; i++){
    if(host->functions[i]){
      device_unregister(&host->functions[i]->dev);
      host->functions[i] = 0;
    }
  }
  host->function_count = 0;
  if(host->card){
    device_unregister(&host->card->dev);
    host->card = 0;
  }
  if(host->registered){
    device_unregister(&host->dev);
    host->registered = 0;
  }
  for(i = found; i + 1 < nhost; i++)
    hosts[i] = hosts[i + 1];
  hosts[--nhost] = 0;
  return 0;
}

int
sdio_register_driver(struct sdio_driver *driver)
{
  if(driver == 0)
    return -1;
  driver->driver.bus = &sdio_bus;
  return driver_register(&driver->driver);
}

int
sdio_unregister_driver(struct sdio_driver *driver)
{
  if(driver == 0)
    return -1;
  return driver_unregister(&driver->driver);
}
