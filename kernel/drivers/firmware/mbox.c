// VideoCore property mailbox, shared by drivers.
//
// One request at a time under mbox_lock.  The message lives in a cache-line
// aligned static buffer that is cleaned to RAM before the firmware reads it
// and invalidated before the ARM reads the reply.  As noted in sd.c, this
// board's firmware wants the plain ARM physical address in the mailbox word,
// not the 0xC0000000 VideoCore alias.
//
// Robustness, as in the Circle bare-metal library (bcmmailbox.cpp,
// bcmpropertytags.cpp), which drives the firmware GPIO expander this way:
//  - stale replies are drained before writing: the other drivers' private
//    mailbox code may give up on a slow reply and leave it in the FIFO;
//  - a reply only counts if it is the very word we wrote (our buffer
//    address + channel), not merely any channel-8 reply;
//  - the tag's request/response word is zero on submission, exactly as in
//    Linux rpi_firmware_property().  Although the protocol description calls
//    this a request length, the Raspberry Pi firmware GPIO tags require the
//    Linux convention on some firmware builds.

#include <kernel/types.h>
#include <kernel/param.h>
#include "memlayout.h"
#include "aarch64.h"
#include <kernel/spinlock.h>
#include <kernel/mutex.h>
#include <kernel/defs.h>
#include <kernel/mbox.h>
#include <kernel/i2c.h>

#define MBOX_BASE    (PERIPHERAL_BASE + 0x0000b880UL)
#define MBOX_READ    0x00
#define MBOX_STATUS  0x18
#define MBOX_WRITE   0x20
#define MBOX_EMPTY   0x40000000U
#define MBOX_FULL    0x80000000U
#define MBOX_PROP_CH 8U
#define MBOX_SUCCESS 0x80000000U

#define MBOX_MSG_WORDS 64
#define CACHE_LINE     64

static struct mutex mbox_lock;
static int mbox_ready;
static struct mbox_result last;     // protected by mbox_lock
static uint stale;                  // replies that were not ours
static volatile uint32 msg[MBOX_MSG_WORDS] __attribute__((aligned(CACHE_LINE)));

static inline uint32
mbox_rd(uint32 off)
{
  return *(volatile uint32 *)(MBOX_BASE + off);
}

static void
msg_sync(int to_device)
{
  for(uint64 p = (uint64)msg; p < (uint64)msg + sizeof(msg); p += CACHE_LINE){
    if(to_device)
      asm volatile("dc cvac, %0" :: "r"(p) : "memory");
    else
      asm volatile("dc ivac, %0" :: "r"(p) : "memory");
  }
  asm volatile("dsb sy" ::: "memory");
}

// The self-written VPU stage-1 (vpu-boot/mbox_vpu.py) keeps a debug block
// at ARM physical 0xf00, in page 0 (the only page below the kernel that
// xv6 maps): magic 'MBVS', poll heartbeat, request count, stage (1 wait,
// 2 tags, 3 flush, 4 reply), last word, last tag, last MAIL0 status, and
// the system-timer value of its last poll (so we can tell when it stopped).  Print it on a timeout; it is absent under start.elf.
#define VPU_DBG_PA    0xf00UL
#define VPU_DBG_MAGIC 0x4d425653U

static void
vpu_dbg_print(const char *when)
{
  volatile uint32 *d = (volatile uint32 *)P2V(VPU_DBG_PA);
  asm volatile("dc ivac, %0; dsb sy" :: "r"(d) : "memory");
  if(d[0] != VPU_DBG_MAGIC)
    return;
  uint32 now = *(volatile uint32 *)(PERIPHERAL_BASE + 0x3004UL);   // ST_CLO
  printf("mbox: vpu %s: beat=%x count=%x stage=%x word=%x tag=%x mail0sta=%x "
         "last poll %d us ago (st=%x)\n",
         when, d[1], d[2], d[3], d[4], d[5], d[6], (int)(now - d[7]), now);
}

// Called after each initcall: report, once, the first driver after which
// the VPU stage-1 mailbox server stopped polling.  Silent under start.elf.
void
mbox_vpu_watch(const char *after)
{
  static int reported;
  volatile uint32 *d = (volatile uint32 *)P2V(VPU_DBG_PA);

  if(reported)
    return;
  asm volatile("dc ivac, %0; dsb sy" :: "r"(d) : "memory");
  if(d[0] != VPU_DBG_MAGIC)
    return;
  uint32 now = *(volatile uint32 *)(PERIPHERAL_BASE + 0x3004UL);
  int ago = (int)(now - d[7]);
  if(ago > 50000){
    reported = 1;
    printf("mbox: vpu server stopped polling by the end of %s: last poll %d us ago, "
           "count=%x stage=%x tag=%x\n", after, ago, d[2], d[3], d[5]);
  }
}

// Post msg[] (already filled) on the property channel and wait for its
// reply.  Caller holds mbox_lock.  Returns 0 when our reply arrived.
// Diagnostics for vc4-native: how many property messages the ARM sent, and
// how many of them were display related (framebuffer 0x4xxxx, cursor
// 0x801x, display notify 0x30066): each may make start.elf resubmit its
// HVS display list.
uint64 mbox_calls;
uint64 mbox_display_calls;
uint32 mbox_last_display_tag;

static int
mbox_call_locked(void)
{
  uint64 deadline;
  uint32 tag = msg[2];

  mbox_calls++;
  if((tag & 0xffff0000U) == 0x00040000U || tag == 0x00008010U ||
     tag == 0x00008011U || tag == 0x00030066U){
    mbox_display_calls++;
    mbox_last_display_tag = tag;
  }

  msg_sync(1);
  deadline = r_cntvct_el0() + r_cntfrq_el0();      // 1 s
  uint32 word = ((uint32)V2P(msg) & ~0xfU) | MBOX_PROP_CH;
  while(!(mbox_rd(MBOX_STATUS) & MBOX_EMPTY)){     // drain stale replies
    (void)mbox_rd(MBOX_READ);
    stale++;
  }
  while(mbox_rd(MBOX_STATUS) & MBOX_FULL)
    if(r_cntvct_el0() >= deadline)
      return -1;
  *(volatile uint32 *)(MBOX_BASE + MBOX_WRITE) = word;
  for(;;){
    while(mbox_rd(MBOX_STATUS) & MBOX_EMPTY)
      if(r_cntvct_el0() >= deadline){
        printf("mbox: timeout tag=%x word=%x status=%x\n", msg[2], word,
               mbox_rd(MBOX_STATUS));
        vpu_dbg_print("now");
        uint64 t = r_cntvct_el0() + r_cntfrq_el0() / 10;
        while(r_cntvct_el0() < t)
          ;
        vpu_dbg_print("+100ms");
        return -1;
      }
    if(mbox_rd(MBOX_READ) == word)
      break;
    stale++;                      // someone else's reply: keep waiting
  }
  msg_sync(0);
  return 0;
}

static void
mbox_lock_init(void)
{
  if(!mbox_ready){
    mutex_init(&mbox_lock, "mbox");
    mbox_ready = 1;
  }
}

// Send several tags in one message, as Linux rpi_firmware_property_list():
// the framebuffer must be configured and allocated in a single request.
// tags[] holds complete tag records (tag, value size, 0, values...) without
// the message header and end tag; it receives the reply.  Returns 0 when
// the firmware accepted the whole message.
int
mbox_property_list(uint32 *tags, int words)
{
  int ok = 0;

  if(words < 3 || words > MBOX_MSG_WORDS - 3)
    return -1;
  mbox_lock_init();
  mutex_lock(&mbox_lock);
  msg[0] = (words + 3) * 4;
  msg[1] = 0;
  for(int i = 0; i < words; i++)
    msg[2 + i] = tags[i];
  msg[2 + words] = 0;             // end tag
  last.err = MBOX_ERR_TIMEOUT;
  last.status = last.tag_resp = last.value0 = 0;
  if(mbox_call_locked() == 0){
    last.status = msg[1];
    last.stale = stale;
    if(msg[1] == MBOX_SUCCESS){
      for(int i = 0; i < words; i++)
        tags[i] = msg[2 + i];
      last.err = MBOX_OK;
      ok = 1;
    } else
      last.err = MBOX_ERR_REQUEST;
  }
  mutex_unlock(&mbox_lock);
  return ok ? 0 : -1;
}

// Send one tag.  value[] carries the request in and the response out.
// Returns 0 on success, -1 on timeout or a firmware error.
int
mbox_property(uint32 tag, uint32 *value, int value_bytes)
{
  int words = (value_bytes + 3) / 4;
  int ok = 0;

  if(words < 1 || words > MBOX_MSG_WORDS - 6)
    return -1;
  mbox_lock_init();
  mutex_lock(&mbox_lock);

  msg[0] = (6 + words) * 4;       // total size
  msg[1] = 0;                     // request
  msg[2] = tag;
  msg[3] = words * 4;             // value buffer size
  // Linux drivers/firmware/raspberrypi.c:rpi_firmware_property() always
  // submits req_resp_size == 0.  Do not put value_bytes here: clock tags may
  // tolerate that, but SET_GPIO_CONFIG/STATE on Pi 3 firmware can leave the
  // response bit clear and silently ignore the tag.
  msg[4] = 0;
  for(int i = 0; i < words; i++)
    msg[5 + i] = value[i];
  msg[5 + words] = 0;             // end tag

  last.err = MBOX_ERR_TIMEOUT;
  last.status = last.tag_resp = last.value0 = 0;
  if(mbox_call_locked() < 0)
    goto out;
  last.status = msg[1];
  last.tag_resp = msg[4];
  last.value0 = msg[5];
  last.stale = stale;
  if(msg[1] != MBOX_SUCCESS)
    last.err = MBOX_ERR_REQUEST;
  else {
    // Match Linux rpi_firmware_property_list(): success is determined by
    // the status of the whole property message.  Linux does not reject a
    // reply merely because an individual tag did not set bit 31 in its
    // req_resp_size word; it copies the payload back and lets the consumer
    // validate it.  The firmware GPIO ABI uses value[0] == 0 as that
    // operation-specific success indication.
    for(int i = 0; i < words; i++)
      value[i] = msg[5 + i];
    last.err = (msg[4] & MBOX_SUCCESS) ? MBOX_OK : MBOX_ERR_TAG;
    ok = 1;
  }
out:
  mutex_unlock(&mbox_lock);
  return ok ? 0 : -1;
}

void
mbox_last_result(struct mbox_result *r)
{
  if(!mbox_ready){
    memset(r, 0, sizeof(*r));
    return;
  }
  mutex_lock(&mbox_lock);
  *r = last;
  mutex_unlock(&mbox_lock);
}

char *
mbox_strerror(int err)
{
  switch(err){
  case MBOX_OK:          return "ok";
  case MBOX_ERR_TIMEOUT: return "no reply";
  case MBOX_ERR_REQUEST: return "message rejected";
  case MBOX_ERR_TAG:     return "tag response bit not set";
  case MBOX_ERR_STATUS:  return "firmware reported an error";
  }
  return "?";
}

// Firmware build time (Unix seconds), 0 on failure.
uint32
mbox_get_firmware_rev(void)
{
  uint32 v[1] = { 0 };
  if(mbox_property(MBOX_TAG_GET_FIRMWARE_REV, v, sizeof(v)) < 0)
    return 0;
  return v[0];
}

// Our own bootcode (vpu-boot/mbox_vpu.py) reports this firmware revision.
#define VPU_BOOT_FW_REV 0x5f1e7c00U

int
mbox_is_vpu_boot(void)
{
  static int known = -1;
  if(known < 0)
    known = mbox_get_firmware_rev() == VPU_BOOT_FW_REV;
  return known;
}

uint32
mbox_get_clock_rate(uint32 clock_id)
{
  uint32 v[2] = { clock_id, 0 };
  if(mbox_property(MBOX_TAG_GET_CLOCK_RATE, v, sizeof(v)) < 0)
    return 0;
  return v[1];
}

int
mbox_set_domain(uint32 domain, int on)
{
  uint32 v[2] = { domain, on ? 1 : 0 };
  return mbox_property(MBOX_TAG_SET_DOMAIN_STATE, v, sizeof(v));
}

// The GPIO tags answer 0 in their first word on success and the GPIO
// number (non-zero) on error: Linux gpio-raspberrypi-exp.c checks
// "ret || set.gpio != 0".
static int
gpio_tag(uint32 tag, uint32 *v, int bytes)
{
  if(mbox_property(tag, v, bytes) < 0)
    return -1;
  if(v[0] != 0){
    mutex_lock(&mbox_lock);
    last.err = MBOX_ERR_STATUS;
    mutex_unlock(&mbox_lock);
    return -1;
  }
  return 0;
}

// Drive a firmware expander GPIO as an output (gpio-raspberrypi-exp.c).
// Like Linux, configure it as an output first; if this firmware does not
// know SET_GPIO_CONFIG, still try SET_GPIO_STATE, which is older.  On
// failure mbox_last_result() describes the last tag tried.
int
mbox_set_expgpio(uint32 gpio, int value, struct mbox_result diag[2])
{
  // { gpio, direction=out, polarity, term_en, term_pull_up, state }
  uint32 cfg[6] = { gpio, 1, 0, 0, 0, value ? 1 : 0 };
  uint32 getcfg[5] = { gpio, 0, 0, 0, 0 };
  uint32 st[2] = { gpio, value ? 1 : 0 };
  int cfg_ok, st_ok;

  // vpu-boot answers the GPIO tags without touching the expander: drive the
  // FXL6408 on GPIO46/47 from the ARM instead.
  if(gpio >= MBOX_EXPGPIO(0) && gpio < MBOX_EXPGPIO(8) && mbox_is_vpu_boot())
    return fwexp_set(gpio - MBOX_EXPGPIO(0), value);

  // Linux gpio-raspberrypi-exp.c preserves firmware-selected polarity.
  // CAM_GPIO0 is active-high on Pi 3, but retaining the setting also avoids
  // silently changing the meaning of the line on another board revision.
  if(gpio_tag(MBOX_TAG_GET_GPIO_CONFIG, getcfg, sizeof(getcfg)) == 0)
    cfg[2] = getcfg[2];
  cfg_ok = gpio_tag(MBOX_TAG_SET_GPIO_CONFIG, cfg, sizeof(cfg)) == 0;
  if(diag)
    mbox_last_result(&diag[0]);
  st_ok = gpio_tag(MBOX_TAG_SET_GPIO_STATE, st, sizeof(st)) == 0;
  if(diag)
    mbox_last_result(&diag[1]);
  return (cfg_ok || st_ok) ? 0 : -1;
}

int
mbox_get_expgpio(uint32 gpio, int *value)
{
  uint32 st[2] = { gpio, 0 };

  if(value && gpio >= MBOX_EXPGPIO(0) && gpio < MBOX_EXPGPIO(8) &&
     mbox_is_vpu_boot()){
    int v = fwexp_get(gpio - MBOX_EXPGPIO(0));
    if(v < 0)
      return -1;
    *value = v;
    return 0;
  }
  if(value == 0 || gpio_tag(MBOX_TAG_GET_GPIO_STATE, st, sizeof(st)) < 0)
    return -1;
  *value = st[1] != 0;
  return 0;
}

int
mbox_get_expgpio_config(uint32 gpio, int *direction, int *polarity)
{
  // { gpio, direction, polarity, term_en, term_pull_up }
  uint32 cfg[5] = { gpio, 0, 0, 0, 0 };

  if(gpio >= MBOX_EXPGPIO(0) && gpio < MBOX_EXPGPIO(8) &&
     mbox_is_vpu_boot()){
    int dir, high_z;
    if(fwexp_get_config(gpio - MBOX_EXPGPIO(0), &dir, &high_z) < 0)
      return -1;
    if(direction)
      *direction = dir;
    if(polarity)
      *polarity = 0;
    return 0;
  }
  if(gpio_tag(MBOX_TAG_GET_GPIO_CONFIG, cfg, sizeof(cfg)) < 0)
    return -1;
  if(direction)
    *direction = cfg[1] != 0;
  if(polarity)
    *polarity = cfg[2] != 0;
  return 0;
}
