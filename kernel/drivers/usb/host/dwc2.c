// BCM2837 DWC2 USB host controller, DMA transport and device enumeration.
// Class/network policy lives in usbnet.c; this file only publishes USB devices
// and provides the host-controller transfer engine.

#include <kernel/types.h>
#include <kernel/param.h>
#include "memlayout.h"
#include "aarch64.h"
#include <kernel/spinlock.h>
#include <kernel/defs.h>
#include <kernel/device.h>
#include <kernel/usb.h>
#include <kernel/workqueue.h>
#include <kernel/module.h>
#include <kernel/usbkbd_trace.h>
#include <kernel/mbox.h>
#include <kernel/i2c.h>

#define DWC2_BASE (PERIPHERAL_BASE + 0x00980000UL)
#define USB_MBOX_BASE (PERIPHERAL_BASE + 0x0000b880UL)

#define GAHBCFG   0x008
#define GUSBCFG   0x00c
#define GRSTCTL   0x010
#define GINTSTS   0x014
#define GINTMSK   0x018
#define GSNPSID   0x040
#define HCFG      0x400
#define HFNUM     0x408
#define HAINT     0x414
#define HAINTMSK  0x418
#define HPRT0     0x440
#define HCCHAR(c) (0x500 + 0x20*(c))
#define HCSPLT(c) (0x504 + 0x20*(c))
#define HCINT(c)  (0x508 + 0x20*(c))
#define HCINTMSK(c) (0x50c + 0x20*(c))
#define HCTSIZ(c) (0x510 + 0x20*(c))
#define HCDMA(c)  (0x514 + 0x20*(c))

#define GAHBCFG_DMA_EN       (1U << 5)
#define GAHBCFG_GLBL_INTR_EN (1U << 0)
#define GINTSTS_HCHINT       (1U << 25)
#define GUSBCFG_FORCEHOST    (1U << 29)
#define GUSBCFG_FORCEDEV     (1U << 30)
#define GUSBCFG_TERMSELDLPULSE (1U << 22)
#define GRSTCTL_AHBIDLE      (1U << 31)
#define GRSTCTL_CSFTRST      (1U << 0)
#define GINTSTS_CURMODE_HOST (1U << 0)
#define HPRT_PWR             (1U << 12)
#define HPRT_RST             (1U << 8)
#define HPRT_ENA             (1U << 2)
#define HPRT_CONNDET         (1U << 1)
#define HPRT_CONNSTS         (1U << 0)
#define HPRT_W1C             ((1U << 5) | (1U << 3) | (1U << 1))

#define HCCHAR_CHENA         (1U << 31)
#define HCCHAR_CHDIS         (1U << 30)
#define HCCHAR_ODDFRM        (1U << 29)
#define HCCHAR_DEVADDR(a)    ((uint32)(a) << 22)
#define HCCHAR_EPTYPE(t)     ((uint32)(t) << 18)
#define HCCHAR_LSPDDEV       (1U << 17)
#define HCCHAR_EPDIR_IN      (1U << 15)
#define HCCHAR_EPNUM(e)      ((uint32)(e) << 11)
#define HCCHAR_MPS(n)        ((uint32)(n))
#define EPTYPE_CONTROL       0
#define EPTYPE_BULK          2
#define EPTYPE_INTERRUPT     3

#define HCINT_XFERCOMPL      (1U << 0)
#define HCINT_CHHLTD         (1U << 1)
#define HCINT_STALL          (1U << 3)
#define HCINT_NAK            (1U << 4)
#define HCINT_ACK            (1U << 5)
#define HCINT_NYET           (1U << 6)
#define HCINT_XACTERR        (1U << 7)
#define HCINT_DTERR          (1U << 10)
#define HCINT_ERRORS         ((1U << 2) | HCINT_STALL | HCINT_XACTERR | \
                              (1U << 8) | (1U << 9) | HCINT_DTERR)

#define PID_DATA0            0
#define PID_DATA1            2
#define PID_SETUP            3
#define HCTSIZ_PID(p)        ((uint32)(p) << 29)
#define HCTSIZ_PKTCNT(n)     ((uint32)(n) << 19)
#define HCTSIZ_XFERSIZE(n)   ((uint32)(n) & 0x7ffff)
#define HCSPLT_SPLTENA       (1U << 31)
#define HCSPLT_COMPSPLT      (1U << 16)
#define HCSPLT_XACTPOS_ALL   (3U << 14)
#define HCSPLT_HUBADDR(a)    ((uint32)(a) << 7)
#define HCSPLT_PRTADDR(p)    ((uint32)(p))

#define USB_GET_DESCRIPTOR   6
#define USB_SET_ADDRESS      5
#define USB_SET_CONFIG       9
#define USB_DT_DEVICE        1
#define USB_DT_CONFIG        2
#define USB_DT_HUB           0x29
#define USB_REQ_GET_STATUS   0
#define USB_REQ_CLEAR_FEATURE 1
#define USB_REQ_SET_FEATURE  3
#define HUB_PORT_RESET       4
#define HUB_PORT_POWER       8
#define HUB_C_PORT_CONNECTION 16
#define HUB_C_PORT_ENABLE     17
#define HUB_C_PORT_SUSPEND    18
#define HUB_C_PORT_OVER_CURRENT 19
#define HUB_C_PORT_RESET     20
#define HUB_PORT_CONNECTION  (1U << 0)
#define HUB_PORT_ENABLE      (1U << 1)
#define HUB_PORT_RESET_STAT  (1U << 4)
#define HUB_PORT_LOW_SPEED   (1U << 9)
#define HUB_PORT_HIGH_SPEED  (1U << 10)

#define USB_BUF_SIZE 2048
#define MBOX_READ       0x00
#define MBOX_STATUS     0x18
#define MBOX_WRITE      0x20
#define MBOX_EMPTY      0x40000000U
#define MBOX_FULL       0x80000000U
#define MBOX_PROP_CH    8U
#define MBOX_SET_POWER_STATE 0x00028001U
#define MBOX_POWER_USB_HCD   3U

// DWC2 is a bus master.  BCM2837 RAM physical addresses 0x00000000..
// are presented to VideoCore-side bus masters through the 0xc0000000 alias.
// QEMU also accepts this form, while real hardware cannot DMA from a kernel
// high virtual address or an untranslated ARM physical pointer.
#define DWC2_DMA_BUS(a) (0xc0000000U | (uint32)V2P(a))

struct usb_setup {
  uint8 type;
  uint8 request;
  uint16 value;
  uint16 index;
  uint16 length;
} __attribute__((packed));

static struct spinlock usb_lock;
static int usb_ready;
static int usb_address;
static int ep0_mps = 8;
static uint8 usb_ep0_mps[128];
static int bulk_in_toggle;
static int bulk_out_toggle;
static int rx_armed;
static volatile uint32 dwc2_irq_pending;
static struct {
  uint8 hub;
  uint8 port;
  uint8 low_speed;
} usb_route[128];
// One periodic interrupt-IN endpoint wants a poll issued on channel 6.
// pending: the driver has an outstanding URB awaiting its next transaction.
// inflight: this request currently owns channel 6 and is mid split-IN.
struct dwc2_interrupt_request {
  struct urb *urb;
  struct work_struct work;
  struct delayed_work retry_work;
  int mps;
  int pending;
  int inflight;
  int complete_split;
  int csplit_retries;
  uint32 last_issue_frame;
  uint32 ssplit_ack_frame;
};
// DWC2 has no SOF microframe scheduler here, so a single channel (6) services
// every HID interrupt-IN endpoint.  A composite receiver (e.g. a Logitech
// Unifying dongle) exposes a boot keyboard *and* a boot mouse interface on one
// device; each driver submits its own URB, so the channel is time-sliced
// round-robin across these requests rather than bound to one of them.
#define DWC2_INT_REQUESTS 4
static struct dwc2_interrupt_request interrupt_rx[DWC2_INT_REQUESTS];
static int interrupt_rx_inflight = -1;   // index owning channel 6, -1 = free
static int interrupt_rx_rotate;          // fair round-robin cursor
static struct workqueue dwc2_periodic_wq;
static uint interrupt_rx_errors;
static uint interrupt_rx_irq_logs;
static int interrupt_rx_report_logged;
static int interrupt_rx_arm_logged;
static int kbdtrace_submit_arm;   // USBKBD_TRACE=2: log the arm after submit
#define DWC2_RX_REQUESTS 4
#define RX_FREE   0
#define RX_QUEUED 1
#define RX_ACTIVE 2
#define RX_DONE   3
static struct dwc2_rx_request {
  struct usb_device *udev;
  void *buffer;
  int length;
  int endpoint;
  int mps;
  int result;
  int state;
} async_rx[DWC2_RX_REQUESTS];
static int async_rx_active = -1;
static uchar setup_buf[64] __attribute__((aligned(64)));
static uchar ctrl_buf[512] __attribute__((aligned(64)));
static uchar rx_buf[USB_BUF_SIZE] __attribute__((aligned(64)));
static uchar rx_deliver_buf[USB_BUF_SIZE] __attribute__((aligned(64)));
static uchar tx_buf[USB_BUF_SIZE] __attribute__((aligned(64)));
static struct device *usb_parent;
static struct usb_device usb_child;
static int usb_child_registered;
// A composite HID device (e.g. a wireless receiver pairing a keyboard and a
// mouse) puts a boot interface on the same USB address for each function.
// Linux binds a driver per interface, so dwc2 publishes one usb_device per
// boot-HID interface rather than flattening the device to its first one.  That
// keeps the boot-mouse interface unclaimed by the built-in keyboard driver, so
// the bus can request_module("usb:c03s01p02") and auto-load usbmouse.ko.
#define DWC2_HID_CHILDREN 4
static struct usb_device usb_hid_child[DWC2_HID_CHILDREN];
static const char *usb_hid_name[DWC2_HID_CHILDREN] = {
  "usbH0", "usbH1", "usbH2", "usbH3",
};
static int usb_hid_child_count;
static int usb_next_address = 8;
static uint32 usb_power_message[8] __attribute__((aligned(64)));
static struct usb_device dwc2_root_hub;
static struct urb *dwc2_hub_urb;
static struct workqueue dwc2_hub_wq;
static struct work_struct dwc2_hub_event_work;
static struct delayed_work dwc2_hub_retry_work;
static int dwc2_hub_ports;
static uint32 dwc2_hub_bitmap;
static int dwc2_hub_irq_ep;
static int dwc2_hub_irq_mps;
static int dwc2_hub_irq_interval;
static int dwc2_hub_monitoring;
static int dwc2_hub_first_irq_logged;
static int dwc2_hub_first_retry_logged;
static uchar dwc2_hub_status[64] __attribute__((aligned(64)));
static uchar dwc2_hub_port_status[64] __attribute__((aligned(64)));

static struct dwc2_hub_request {
  struct urb *urb;
  struct work_struct work;
  int active;
} hub_interrupt_rx;

static void dwc2_init(void);
static void dwc2_start_hub_monitor(void);

struct hid_selection {
  int found;
  int address;
  int ep0_mps;
  uint16 vid;
  uint16 pid;
  uint8 interface_number;
  uint8 protocol;
};

static inline uint32
rd(uint32 off)
{
  return *(volatile uint32*)(DWC2_BASE + off);
}

static inline void
wr(uint32 off, uint32 value)
{
  *(volatile uint32*)(DWC2_BASE + off) = value;
}

static int
usb_firmware_power_on(void)
{
  uint32 *m = usb_power_message;
  uint32 request, response;
  uint64 deadline;

  memset(m, 0, sizeof(usb_power_message));
  m[0] = sizeof(usb_power_message);
  m[1] = 0;
  m[2] = MBOX_SET_POWER_STATE;
  m[3] = 8;
  m[4] = 8;
  m[5] = MBOX_POWER_USB_HCD;
  m[6] = 3; // bit 0: on, bit 1: wait for the transition
  m[7] = 0;
  asm volatile("dc cvac, %0\n\tdsb sy" :: "r"(m) : "memory");
  request = ((uint32)V2P(m) & ~0xfU) | MBOX_PROP_CH;
  deadline = r_cntvct_el0() + r_cntfrq_el0();
  while(*(volatile uint32*)(USB_MBOX_BASE + MBOX_STATUS) & MBOX_FULL)
    if(r_cntvct_el0() >= deadline)
      return -1;
  *(volatile uint32*)(USB_MBOX_BASE + MBOX_WRITE) = request;
  asm volatile("dmb sy" ::: "memory");
  for(;;){
    while(*(volatile uint32*)(USB_MBOX_BASE + MBOX_STATUS) & MBOX_EMPTY)
      if(r_cntvct_el0() >= deadline)
        return -1;
    response = *(volatile uint32*)(USB_MBOX_BASE + MBOX_READ);
    if((response & 0xfU) == MBOX_PROP_CH)
      break;
  }
  asm volatile("dc ivac, %0\n\tdsb sy" :: "r"(m) : "memory");
  if(m[1] != 0x80000000U || (m[4] & 0x80000000U) == 0 ||
     m[5] != MBOX_POWER_USB_HCD || (m[6] & 1) == 0)
    return -1;
  return 0;
}

static void
udelay(uint32 us)
{
  uint64 ticks = ((uint64)r_cntfrq_el0() * us + 999999) / 1000000;
  uint64 start = r_cntvct_el0();
  while(r_cntvct_el0() - start < ticks)
    asm volatile("yield" ::: "memory");
}

// ---------------------------------------------------------------------------
// USB PHY bring-up that start.elf does before the ARM runs (rpi-open-firmware
// drivers/BCM2708UsbPhy.cc, librerpi lk-overlay platform/bcm28xx/usb-phy).
// vpu-boot powers the USB domain and gives the PHY its clock but never
// programs the PHY over the core's MDIO port; the root port then comes up at
// full speed and the hub's first SETUP times out.  Run only under vpu-boot.
#define USB_GMDIOCSR  0x080
#define USB_GMDIOGEN  0x084
#define USB_GVBUSDRV  0x088
#define MDIO_BUSY     (1U << 31)
#define MDIO_READ     0x60020000U
#define MDIO_WRITE    0x50020000U

static int
mdio_wait(void)
{
  for(int i = 0; i < 100000; i++)
    if((rd(USB_GMDIOCSR) & MDIO_BUSY) == 0)
      return 0;
  return -1;
}

static int
mdio_frame(int reg, uint32 value, uint32 type)
{
  int r = 0;

  reg &= 0x1f;
  wr(USB_GMDIOGEN, 0xffffffffU);          // preamble
  r |= mdio_wait();
  wr(USB_GMDIOGEN, type | ((uint32)reg << 18) | (value & 0xffff));
  r |= mdio_wait();
  wr(USB_GMDIOGEN, 0);                    // BCM2835 errata: dummy write
  r |= mdio_wait();
  return r;
}

static void
mdio_write(int reg, uint32 value)
{
  if(mdio_frame(reg, value, MDIO_WRITE) < 0)
    printf("dwc2: phy mdio write reg %x timed out\n", reg);
}

static int
mdio_read(int reg)
{
  if(mdio_frame(reg, 0, MDIO_READ) < 0)
    return -1;
  return rd(USB_GMDIOCSR) & 0xfffff;
}

// Registers that decide how the core talks to its PHY, plus the PHY's own
// MDIO registers that usb_phy_mdio_init() programs.  Printed under both
// start.elf (where USB works) and vpu-boot so the two can be compared.
static void
dwc2_phy_dump(const char *when)
{
  static const int regs[] = { 0x15, 0x17, 0x18, 0x19, 0x1b, 0x1d, 0x1e,
                              0x20, 0x22, 0x24 };
  printf("dwc2: phy %s: GUSBCFG=%x GOTGCTL=%x GAHBCFG=%x GRSTCTL=%x "
         "HCFG=%x HPRT=%x\n", when, rd(GUSBCFG), rd(0x000), rd(0x008),
         rd(0x010), rd(HCFG), rd(HPRT0));
  printf("dwc2: phy %s: GVBUSDRV=%x GMDIOCSR=%x GHWCFG2=%x GHWCFG4=%x\n",
         when, rd(USB_GVBUSDRV), rd(USB_GMDIOCSR), rd(0x048), rd(0x050));
  printf("dwc2: phy %s mdio:", when);
  for(int i = 0; i < (int)(sizeof(regs) / sizeof(regs[0])); i++)
    printf(" %x=%x", regs[i], mdio_read(regs[i]));
  printf("\n");
  // Wider net (start.elf vs vpu-boot still differ somewhere): every PHY
  // register 0..1f (low 16 bits), the remaining DWC2 globals, the vendor
  // block after GVBUSDRV, HFIR and PCGCCTL.
  for(int i = 0; i < 32; i++){
    if(i % 8 == 0)
      printf("%sdwc2: phy %s mdio-all %x:", i ? "\n" : "", when, i);
    printf(" %x", mdio_read(i) & 0xffff);
  }
  printf("\n");
  printf("dwc2: phy %s: GGPIO=%x GUID=%x GLPMCFG=%x GPWRDN=%x GDFIFOCFG=%x "
         "HFIR=%x PCGCCTL=%x\n", when, rd(0x038), rd(0x03c), rd(0x054),
         rd(0x058), rd(0x05c), rd(0x404), rd(0xe00));
  for(int o = 0x8c; o < 0x100; o += 4){
    if((o - 0x8c) % 32 == 0)
      printf("%sdwc2: phy %s vendor %x:", o != 0x8c ? "\n" : "", when, o);
    printf(" %x", rd(o));
  }
  printf("\n");
}

// SoC clock/power state that USB depends on, printed at dwc2_init under
// both start.elf and vpu-boot (read only) to find what start.elf sets up
// beyond the DWC2/PHY registers.  Offsets as Linux clk-bcm2835.c /
// bcm2835-power.c and vpu-boot/arm_vpu.py.
static int
dwc2_num(const char *s)
{
  int v = 0;
  while(*s >= '0' && *s <= '9')
    v = v * 10 + (*s++ - '0');
  return v;
}

static uint32
soc_rd(uint32 bus)
{
  return *(volatile uint32 *)(PERIPHERAL_BASE + (bus - 0x7e000000U));
}

static void
soc_wr(uint32 bus, uint32 v)
{
  *(volatile uint32 *)(PERIPHERAL_BASE + (bus - 0x7e000000U)) = v;
}

// start.elf vs vpu-boot SoC dump (board, 2026-12-03): the only USB-related
// differences are CM_TDCLKEN (start.elf 0, vpu-boot 0x800 = USBDFT, the USB
// design-for-test clock) and PM_IMAGE (start.elf 0x107f, vpu-boot 0x3107f:
// CFG bits 17:16 left at 3).  Under vpu-boot, before the PHY setup:
//   dwc2tdclk=1  keep USBDFT (default: clear it, as start.elf leaves it)
//   dwc2pmimg=1  also clear PM_IMAGE bits 17:16 (default: leave them)
//   usbplld=1    PLLD_CORE/CM_PLLD as start.elf (default: leave them)
static void
dwc2_soc_match_firmware(void)
{
  char o[4];
  uint32 v;

  if(!(cmdline_get("dwc2tdclk", o, sizeof(o)) && o[0] == '1')){
    v = soc_rd(0x7e101144);
    soc_wr(0x7e101144, 0x5a000000U | (v & 0x00fff7ffU));
    udelay(100);
    printf("dwc2: CM_TDCLKEN %x -> %x (USBDFT cleared as start.elf)\n", v,
           soc_rd(0x7e101144));
  } else {
    printf("dwc2: CM_TDCLKEN kept at %x (dwc2tdclk=1)\n", soc_rd(0x7e101144));
  }
  // usbplld=1: PLLD_CORE divider 4 enabled and CM_PLLD 0x20a, the values
  // start.elf leaves (vpu-boot: PLLD_CORE 0x100 = channel disabled,
  // CM_PLLD 0).  Divider first, then the CM hold/load word.
  if(cmdline_get("usbplld", o, sizeof(o)) && o[0] == '1'){
    uint32 c0 = soc_rd(0x7e102440), m0 = soc_rd(0x7e10110c);
    soc_wr(0x7e102440, 0x5a000000U | 4);
    udelay(10);
    soc_wr(0x7e10110c, 0x5a000000U | 0x20a);
    udelay(100);
    printf("dwc2: usbplld=1: PLLD_CORE %x -> %x, CM_PLLD %x -> %x\n", c0,
           soc_rd(0x7e102440), m0, soc_rd(0x7e10110c));
  }
  if(cmdline_get("dwc2pmimg", o, sizeof(o)) && o[0] == '1'){
    v = soc_rd(0x7e100108);
    soc_wr(0x7e100108, 0x5a000000U | (v & 0x00fcffffU));
    udelay(100);
    printf("dwc2: PM_IMAGE %x -> %x (dwc2pmimg=1)\n", v, soc_rd(0x7e100108));
  }
}

static void
dwc2_soc_dump(const char *when)
{
  static const struct { const char *n; uint32 a; } r[] = {
    { "PM_USB", 0x7e10005c }, { "PM_IMAGE", 0x7e100108 },
    { "PM_PROC", 0x7e100110 },
    { "A2W_XOSC_CTRL", 0x7e102190 },
    { "CM_VPUCTL", 0x7e101008 }, { "CM_VPUDIV", 0x7e10100c },
    { "CM_PERIICTL", 0x7e101020 }, { "CM_PERIIDIV", 0x7e101024 },
    { "CM_TDCLKEN", 0x7e101144 },
    { "CM_PLLA", 0x7e101104 }, { "CM_PLLC", 0x7e101108 },
    { "CM_PLLD", 0x7e10110c }, { "CM_PLLH", 0x7e101110 },
    { "CM_LOCK", 0x7e101114 },
    { "PLLA_CTRL", 0x7e102100 }, { "PLLA_FRAC", 0x7e102200 },
    { "PLLA_PER", 0x7e102500 },
    { "PLLC_CTRL", 0x7e102120 }, { "PLLC_FRAC", 0x7e102220 },
    { "PLLC_PER", 0x7e102560 }, { "PLLC_CORE0", 0x7e102620 },
    { "PLLC_CORE1", 0x7e102420 }, { "PLLC_CORE2", 0x7e102320 },
    { "PLLD_CTRL", 0x7e102140 }, { "PLLD_FRAC", 0x7e102240 },
    { "PLLD_PER", 0x7e102540 }, { "PLLD_CORE", 0x7e102440 },
    { "PLLB_CTRL", 0x7e1021e0 },
  };
  for(int i = 0; i < (int)(sizeof(r) / sizeof(r[0])); i++){
    if(i % 6 == 0)
      printf("%sdwc2: soc %s:", i ? "\n" : "", when);
    printf(" %s=%x", r[i].n, soc_rd(r[i].a));
  }
  printf("\n");
  if(!mbox_is_vpu_boot()){
    // Same rule as fwexp_wifi_power(): the firmware drives that I2C bus.
    printf("dwc2: soc %s: FXL6408 not read (start.elf owns the bus)\n", when);
    return;
  }
  int dir = 0, hiz = 0, out = 0, in = 0, ok = 1;
  for(int l = 0; l < 8; l++){
    int d, z, o = fwexp_get_output(l), v = fwexp_get(l);
    if(fwexp_get_config(l, &d, &z) < 0 || o < 0 || v < 0){
      ok = 0;
      break;
    }
    dir |= (d ? 1 : 0) << l;
    hiz |= (z ? 1 : 0) << l;
    out |= (o ? 1 : 0) << l;
    in |= (v ? 1 : 0) << l;
  }
  if(ok)
    printf("dwc2: soc %s: FXL6408 dir=%x hiz=%x out=%x in=%x "
           "(bit3 LAN_RUN, bit1 WL_ON)\n", when, dir, hiz, out, in);
  else
    printf("dwc2: soc %s: FXL6408 no answer\n", when);
}

static void
usb_phy_mdio_init(void)
{
  int v = -1;
  char o[4];

  // dwc2hsphy=0 skips the new HS host mode PHY register writes (experiment)
  int hs_phy = 1;
  if(cmdline_get("dwc2hsphy", o, sizeof(o)) && o[0] == '0'){
    hs_phy = 0;
    printf("dwc2: HS host mode PHY writes skipped (dwc2hsphy=0)\n");
  }

  wr(USB_GMDIOCSR, 1U << 18);              // MDIO port enable
  udelay(1000);

  // Original sequence from reverse-engineered start.elf PHY init
  mdio_write(0x15, 272);        // PHYCTRL: common lane config
  mdio_write(0x19, 0x4);        // PLLCTRL2: PLL power down clear
  mdio_write(0x18, 0x10);       // PLLCTRL1: PLL enable
  mdio_write(0x1d, 0x4);        // PLLCTRL3: PLL bandwidth
  mdio_write(0x17, 0x1632);     // PHYCTRL2: HS driver strength, slew, etc.

  // Wait for PLL to NOT be locked yet (bit 7 clear) - transient state
  for(int i = 0; i < 20; i++){
    v = mdio_read(0x1b);
    if(v >= 0 && (v & (1 << 7)) == 0)
      break;
    udelay(1000);
  }

  wr(USB_GVBUSDRV, rd(USB_GVBUSDRV) & ~(1U << 7));

  // HS host mode PHY configuration - critical for HS signaling to hub
  mdio_write(0x1e, 0x8000);     // PLLCTRL4: HS TX enable
  mdio_write(0x1d, 0x5000);     // PLLCTRL3: HS mode, PLL lock detect
  mdio_write(0x19, 0xc004);     // PLLCTRL2: HS host mode, PLL ref clock

  // rpi-open-firmware/librerpi write 0x20=0x1c2f, 0x22=0x0100, 0x24=0x0010
  // here, but under start.elf (where high speed works) all three read back
  // 0, so match the firmware instead.
  mdio_write(0x20, 0x0000);     // HS TX amplitude/pre-emphasis
  mdio_write(0x22, 0x0000);     // HS TX rise/fall time
  mdio_write(0x24, 0x0000);     // HS TX voltage level
  mdio_write(0x19, 0x0004);     // PLLCTRL2: finalize

  // Additional HS host mode registers (per Synopsys DWC2 PHY databook)
  if(hs_phy){
    mdio_write(0x15, 0x8110);     // PHYCTRL: HS host mode, common lane, TX enable
    mdio_write(0x16, 0x0005);     // PHYCTRL3: HS disconnect threshold
    mdio_write(0x17, 0x9632);     // PHYCTRL2: HS driver strength=9, slew, pre-emphasis
    printf("dwc2: HS host mode PHY registers written\n");
  }

  wr(USB_GVBUSDRV, (rd(USB_GVBUSDRV) & 0xfff0ffffU) | 0xd0000U);
  udelay(300);
  printf("dwc2: vpu-boot USB PHY MDIO init done (reg 1b=%x, GVBUSDRV=%x)\n",
         v, rd(USB_GVBUSDRV));
  // Under start.elf (high speed works) PHY reg 1b reads 0x3285: bit 7 set.
  // Right after the writes above it is still 0x3205, so wait for bit 7 to
  // come up (likely PHY PLL lock) before the core soft reset, the LAN_RUN
  // pulse and the root port reset.
  int ms = 0;
  for(; ms < 200; ms++){
    v = mdio_read(0x1b);
    if(v >= 0 && (v & (1 << 7)))
      break;
    udelay(1000);
  }
  printf("dwc2: PHY reg 1b bit7 %s after %d ms (1b=%x)\n",
         (v >= 0 && (v & (1 << 7))) ? "set" : "STILL CLEAR", ms, v);
  // Dump key PHY registers for diagnostics
  printf("dwc2: PHY regs: 15=%x 16=%x 17=%x 18=%x 19=%x 1d=%x 1e=%x 1b=%x\n",
         mdio_read(0x15), mdio_read(0x16), mdio_read(0x17),
         mdio_read(0x18), mdio_read(0x19), mdio_read(0x1d),
         mdio_read(0x1e), mdio_read(0x1b));
  // Pi 3B+: the LAN7515 hub's reset is FXL6408 line 3 (LAN_RUN).  Restart
  // it now that the PHY is configured, so it chirps up at high speed.
  // dwc2lanrun=0 skips the pulse (experiment).
  if(cmdline_get("dwc2lanrun", o, sizeof(o)) && o[0] == '0'){
    printf("dwc2: LAN_RUN pulse skipped (dwc2lanrun=0)\n");
  } else if(fwexp_set(3, 0) == 0){
    udelay(10000);
    fwexp_set(3, 1);
    udelay(1000000);
    printf("dwc2: LAN_RUN (expander line 3) pulsed low 10 ms, waited 1 s; "
           "HPRT=%x\n", rd(HPRT0));
  } else {
    printf("dwc2: LAN_RUN not driven (no FXL6408 answer)\n");
  }
}

static void
cache_clean_range(void *buf, int len)
{
  uint64 p, end;
  if(len == 0)
    return;
  p = (uint64)buf & ~63ULL;
  end = ((uint64)buf + len + 63) & ~63ULL;
  for(; p < end; p += 64)
    asm volatile("dc cvac, %0" :: "r"(p) : "memory");
  asm volatile("dsb sy" ::: "memory");
}

static void
cache_invalidate_range(void *buf, int len)
{
  uint64 p, end;
  if(len == 0)
    return;
  p = (uint64)buf & ~63ULL;
  end = ((uint64)buf + len + 63) & ~63ULL;
  asm volatile("dsb sy" ::: "memory");
  for(; p < end; p += 64)
    asm volatile("dc ivac, %0" :: "r"(p) : "memory");
  asm volatile("dsb sy" ::: "memory");
}

static void
cache_clean_invalidate_range(void *buf, int len)
{
  uint64 p, end;
  if(len == 0)
    return;
  p = (uint64)buf & ~63ULL;
  end = ((uint64)buf + len + 63) & ~63ULL;
  for(; p < end; p += 64)
    asm volatile("dc civac, %0" :: "r"(p) : "memory");
  asm volatile("dsb sy" ::: "memory");
}

static void
halt_channel(int ch)
{
  uint32 c = rd(HCCHAR(ch));
  if(c & HCCHAR_CHENA){
    wr(HCCHAR(ch), c | HCCHAR_CHENA | HCCHAR_CHDIS);
    for(int i = 0; i < 10000; i++)
      if(!(rd(HCCHAR(ch)) & HCCHAR_CHENA))
        break;
  }
}

// Return actual byte count, -2 for NAK, -3 for a DATA-toggle mismatch,
// and -1 for another hard USB error.
static int
channel_xfer(int ch, int addr, int ep, int in, int type, int mps,
             void *buf, int len, int pid, int poll_us)
{
  uint32 intr, hcchar, left;
  int packets = len ? (len + mps - 1) / mps : 1;
  int saw_nak = 0;
  int split_ack_logs = 0, split_nak_logs = 0;
  int split, complete_split = 0;
  uint64 deadline;

  split = addr >= 0 && addr < 128 && usb_route[addr].hub != 0;
  if(split && len > mps && pid != PID_SETUP){
    int done = 0, current_pid = pid, r;
    while(done < len){
      int chunk = len - done;
      if(chunk > mps)
        chunk = mps;
      r = channel_xfer(ch, addr, ep, in, type, mps,
                       (uchar*)buf + done, chunk, current_pid, poll_us);
      if(r < 0)
        return r;
      done += r;
      if(r < chunk)
        break;
      current_pid = current_pid == PID_DATA0 ? PID_DATA1 : PID_DATA0;
    }
    return done;
  }

  halt_channel(ch);
  wr(HCINT(ch), 0x3fff);
  if(in)
    // Preserve any CPU writes (for example a poison/zero pattern used to
    // detect a short DMA) before invalidating ownership for the device.
    cache_clean_invalidate_range(buf, len);
  else
    cache_clean_range(buf, len);
  deadline = r_cntvct_el0() +
             ((uint64)r_cntfrq_el0() * poll_us + 999999) / 1000000;

restart_channel:
  split = addr >= 0 && addr < 128 && usb_route[addr].hub != 0;
  if(split)
    wr(HCSPLT(ch), HCSPLT_SPLTENA | HCSPLT_XACTPOS_ALL |
                    HCSPLT_HUBADDR(usb_route[addr].hub) |
                    HCSPLT_PRTADDR(usb_route[addr].port) |
                    (complete_split ? HCSPLT_COMPSPLT : 0));
  else
    wr(HCSPLT(ch), 0);
  wr(HCDMA(ch), DWC2_DMA_BUS(buf));
  wr(HCTSIZ(ch), HCTSIZ_XFERSIZE(len) | HCTSIZ_PKTCNT(packets) |
                  HCTSIZ_PID(pid));
  hcchar = HCCHAR_DEVADDR(addr) | HCCHAR_EPNUM(ep) |
           HCCHAR_EPTYPE(type) | HCCHAR_MPS(mps);
  if(addr >= 0 && addr < 128 && usb_route[addr].low_speed)
    hcchar |= HCCHAR_LSPDDEV;
  if(in)
    hcchar |= HCCHAR_EPDIR_IN;
  wr(HCCHAR(ch), hcchar | HCCHAR_CHENA);
  for(;;){
    intr = rd(HCINT(ch));
    if(split && !complete_split && (intr & HCINT_ACK) &&
       (intr & HCINT_CHHLTD)){
      if(ch == 0 && split_ack_logs++ < 4)
        printf("dwc2: ch0 SSPLIT ACK addr=%d in=%d hcint=%x hcsplt=%x "
               "hcchar=%x hctsiz=%x hfnum=%x\n",
               addr, in, intr, rd(HCSPLT(ch)), rd(HCCHAR(ch)),
               rd(HCTSIZ(ch)), rd(HFNUM));
      // The transaction translator accepted the start-split.  Ask for the
      // completed full/low-speed transaction in a later microframe.
      halt_channel(ch);
      wr(HCINT(ch), intr);
      complete_split = 1;
      udelay(125);
      goto restart_channel;
    }
    if(split && complete_split && (intr & HCINT_NYET)){
      // Hub transaction translator has not completed it yet.  Re-issue only
      // the complete-split; never repeat the start-split payload.
      halt_channel(ch);
      wr(HCINT(ch), intr);
      if(r_cntvct_el0() >= deadline)
        return -2;
      udelay(125);
      goto restart_channel;
    }
    if(intr & HCINT_NAK){
      if(ch == 0 && split && split_nak_logs++ < 4)
        printf("dwc2: ch0 %s NAK addr=%d in=%d hcint=%x hcsplt=%x "
               "hcchar=%x hctsiz=%x hfnum=%x\n",
               complete_split ? "CSPLIT" : "SSPLIT", addr, in, intr,
               rd(HCSPLT(ch)), rd(HCCHAR(ch)), rd(HCTSIZ(ch)), rd(HFNUM));
      wr(HCINT(ch), intr);
      saw_nak = 1;
      if(r_cntvct_el0() >= deadline){
        halt_channel(ch);
        if(poll_us > 2000)
          printf("dwc2: channel %d NAK timeout addr=%d in=%d hcsplt=%x "
                 "hcchar=%x hcint=%x hctsiz=%x hfnum=%x\n",
                 ch, addr, in, rd(HCSPLT(ch)), rd(HCCHAR(ch)),
                 rd(HCINT(ch)), rd(HCTSIZ(ch)), rd(HFNUM));
        return -2;
      }
      // DWC2 halts a host channel after NAK.  Clearing HCINT and merely
      // polling again leaves the channel stopped forever; resubmit the same
      // transaction on a later frame.  A NAK means the endpoint accepted no
      // data, so the PID and DMA position do not advance.
      halt_channel(ch);
      wr(HCINT(ch), 0x3fff);
      // A NAK ends this split attempt.  DWC2 host handling restarts the
      // transaction with a fresh start-split rather than retrying COMPSPLT.
      if(split)
        complete_split = 0;
      udelay(100);
      goto restart_channel;
    }
    if(intr & HCINT_DTERR){
      uint32 status = rd(HCTSIZ(ch));
      halt_channel(ch);
      wr(HCINT(ch), intr);
      printf("dwc2: channel %d data-toggle error hcchar=%x hctsiz=%x\n",
             ch, rd(HCCHAR(ch)), status);
      return -3;
    }
    if(intr & HCINT_ERRORS){
      halt_channel(ch);
      wr(HCINT(ch), intr);
      printf("dwc2: channel %d error intr=%x hcchar=%x hctsiz=%x\n",
             ch, intr, rd(HCCHAR(ch)), rd(HCTSIZ(ch)));
      return -1;
    }
    if(intr & (HCINT_XFERCOMPL | HCINT_CHHLTD))
      break;
    if(r_cntvct_el0() >= deadline){
      halt_channel(ch);
      if(saw_nak)
        return -2;
      printf("dwc2: channel %d timeout intr=%x hcchar=%x hctsiz=%x "
             "hcdma=%x hfnum=%x\n",
             ch, rd(HCINT(ch)), rd(HCCHAR(ch)), rd(HCTSIZ(ch)),
             rd(HCDMA(ch)), rd(HFNUM));
      return -1;
    }
  }
  left = rd(HCTSIZ(ch)) & 0x7ffff;
  wr(HCINT(ch), intr);
  wr(HCSPLT(ch), 0);
  if(in)
    cache_invalidate_range(buf, len);
  if(!(intr & HCINT_XFERCOMPL) || left > (uint32)len)
    return -1;
  if(ch == 0 && split && in && len > 0)
    printf("dwc2: ch0 CSPLIT complete addr=%d bytes=%d/%d hcint=%x "
           "hctsiz=%x hfnum=%x\n",
           addr, len - left, len, intr, rd(HCTSIZ(ch)), rd(HFNUM));
  // On BCM2837 the DWC2 DMA engine may leave XFERSIZE unchanged for an OUT
  // SETUP transaction even though the device ACKed it and XFERCOMPL is set.
  // An ACK is authoritative for OUT; only IN needs the residual count to
  // report a short packet.
  if(!in)
    return len;
  return len - left;
}

#if USBKBD_TRACE >= 2
static const char *
usb_req_name(uint8 type, uint8 request)
{
  if((type & 0x60) == 0x20){              // class request
    if((type & 0x1f) == 1)                // HID interface
      return request == 0x0a ? "HID_SET_IDLE" :
             request == 0x0b ? "HID_SET_PROTOCOL" :
             request == 0x09 ? "HID_SET_REPORT" : "HID_REQ";
    return request == 0 ? "HUB_GET_STATUS" :
           request == 1 ? "HUB_CLEAR_FEATURE" :
           request == 3 ? "HUB_SET_FEATURE" :
           request == 6 ? "HUB_GET_DESCRIPTOR" : "HUB_REQ";
  }
  switch(request){
  case USB_REQ_GET_STATUS: return "GET_STATUS";
  case USB_REQ_CLEAR_FEATURE: return "CLEAR_FEATURE";
  case USB_REQ_SET_FEATURE: return "SET_FEATURE";
  case USB_SET_ADDRESS: return "SET_ADDRESS";
  case USB_GET_DESCRIPTOR: return "GET_DESCRIPTOR";
  case USB_SET_CONFIG: return "SET_CONFIGURATION";
  }
  return "REQ";
}
#endif

static int
control(int addr, uint8 type, uint8 request, uint16 value, uint16 index,
        void *data, uint16 len)
{
  struct usb_setup *s = (struct usb_setup*)setup_buf;
  int in = (type & 0x80) != 0;
  int r;

  s->type = type;
  s->request = request;
  s->value = value;
  s->index = index;
  s->length = len;
  int mps = addr >= 0 && addr < 128 && usb_ep0_mps[addr] ?
            usb_ep0_mps[addr] : ep0_mps;

  // Diagnostic: dump channel registers before each control stage
  printf("dwc2: control stage SETUP addr=%d req=%d mps=%d split=%d HCCHAR=%x HCSPLT=%x HCTSIZ=%x\n",
         addr, request, mps, (addr >= 0 && addr < 128 && usb_route[addr].hub != 0),
         rd(HCCHAR(0)), rd(HCSPLT(0)), rd(HCTSIZ(0)));

  r = channel_xfer(0, addr, 0, 0, EPTYPE_CONTROL, mps,
                   s, sizeof(*s), PID_SETUP, 100000);
  if(r != sizeof(*s)){
    printf("dwc2: control setup failed req=%d addr=%d result=%d\n",
           request, addr, r);
    return -1;
  }
  int data_r = 0;
  if(len){
    printf("dwc2: control stage DATA %s addr=%d req=%d len=%d HCCHAR=%x HCSPLT=%x HCTSIZ=%x\n",
           in ? "IN" : "OUT", addr, request, len,
           rd(HCCHAR(0)), rd(HCSPLT(0)), rd(HCTSIZ(0)));
    r = channel_xfer(0, addr, 0, in, EPTYPE_CONTROL, mps,
                     data, len, PID_DATA1, 100000);
    data_r = r;
    if(r < 0){
      printf("dwc2: control data failed req=%d addr=%d result=%d\n",
             request, addr, r);
      return -1;
    }
  }
  printf("dwc2: control stage STATUS %s addr=%d req=%d HCCHAR=%x HCSPLT=%x HCTSIZ=%x\n",
         in ? "OUT" : "IN", addr, request,
         rd(HCCHAR(0)), rd(HCSPLT(0)), rd(HCTSIZ(0)));
  r = channel_xfer(0, addr, 0, !in, EPTYPE_CONTROL, mps,
                   ctrl_buf, 0, PID_DATA1, 100000);
  if(r < 0)
    printf("dwc2: control status failed req=%d addr=%d result=%d\n",
           request, addr, r);
#if USBKBD_TRACE >= 2
    printf("kbd-: ctrl ch0 addr=%d %s%s SETUP{%x %s v=%x i=%x len=%d}%s "
           "-> %s\n", addr,
           (addr >= 0 && addr < 128 && usb_route[addr].hub) ? "split " : "",
           in ? "IN" : "OUT", type, usb_req_name(type, request), value,
           index, len, len ? (in ? " DATA1-IN" : " DATA1-OUT") : "",
           r < 0 ? "fail" : "ok");
  // The raw bytes of each stage, as they crossed the bus.
  printf("kbd-:   SETUP DATA0 %x %x %x %x %x %x %x %x  (mps %d)\n",
         setup_buf[0], setup_buf[1], setup_buf[2], setup_buf[3],
         setup_buf[4], setup_buf[5], setup_buf[6], setup_buf[7], mps);
  if(in && len && data_r > 0){
    uchar *b = data;
    for(int o = 0; o < data_r; o += 16){
      printf("kbd-:   IN %s+%d:", o == 0 ? "DATA " : "     ", o);
      for(int i = o; i < data_r && i < o + 16; i++)
        printf(" %x", b[i]);
      printf("\n");
    }
  }
#endif
  return r < 0 ? -1 : 0;
}

static int
get_device_descriptor(int addr, uchar *descriptor)
{
  // USB enumeration starts with only the first eight bytes while EP0 is
  // conservatively assumed to have an 8-byte maximum packet.  Byte 7 then
  // tells us the real bMaxPacketSize0 for the complete descriptor request.
  ep0_mps = 8;
  memset(descriptor, 0, 18);

  // Diagnostic: dump channel 0 registers before first control transfer
  printf("dwc2: get_device_descriptor addr=%d: HCCHAR0=%x HCSPLT0=%x HCTSIZ0=%x HFNUM=%x HPRT0=%x\n",
         addr, rd(HCCHAR(0)), rd(HCSPLT(0)), rd(HCTSIZ(0)), rd(HFNUM), rd(HPRT0));
  if(addr >= 0 && addr < 128 && usb_route[addr].hub != 0)
    printf("dwc2:   split route: hub=%d port=%d low_speed=%d\n",
           usb_route[addr].hub, usb_route[addr].port, usb_route[addr].low_speed);

  if(control(addr, 0x80, USB_GET_DESCRIPTOR, USB_DT_DEVICE << 8, 0,
             descriptor, 8) < 0 || descriptor[0] != 18 ||
     descriptor[1] != USB_DT_DEVICE)
    return -1;
  if(descriptor[7] != 8 && descriptor[7] != 16 &&
     descriptor[7] != 32 && descriptor[7] != 64)
    return -1;
  ep0_mps = descriptor[7];
  if(addr >= 0 && addr < 128)
    usb_ep0_mps[addr] = ep0_mps;
  memset(descriptor, 0, 18);
  if(control(addr, 0x80, USB_GET_DESCRIPTOR, USB_DT_DEVICE << 8, 0,
             descriptor, 18) < 0 || descriptor[0] != 18 ||
     descriptor[1] != USB_DT_DEVICE ||
     (descriptor[8] == 0 && descriptor[9] == 0))
    return -1;
  return 0;
}

static int
config_has_boot_input(int addr, struct hid_selection *sel)
{
  int total;

  memset(ctrl_buf, 0, sizeof(ctrl_buf));
  if(control(addr, 0x80, USB_GET_DESCRIPTOR, USB_DT_CONFIG << 8, 0,
             ctrl_buf, 9) < 0 || ctrl_buf[1] != USB_DT_CONFIG)
    return 0;
  total = ctrl_buf[2] | ((uint16)ctrl_buf[3] << 8);
  if(total < 9 || total > (int)sizeof(ctrl_buf) ||
     control(addr, 0x80, USB_GET_DESCRIPTOR, USB_DT_CONFIG << 8, 0,
             ctrl_buf, total) < 0)
    return 0;
  for(int off = 0; off + 9 <= total && ctrl_buf[off] >= 2;
      off += ctrl_buf[off]){
    if(ctrl_buf[off + 1] == 4 && ctrl_buf[off] >= 9 &&
       ctrl_buf[off + 5] == 3 && ctrl_buf[off + 6] == 1 &&
       (ctrl_buf[off + 7] == 1 || ctrl_buf[off + 7] == 2)){
      sel->interface_number = ctrl_buf[off + 2];
      sel->protocol = ctrl_buf[off + 7];
      return 1;
    }
  }
  return 0;
}

// Search a configured high-speed hub's downstream ports.  This is bounded to
// two extra levels so a malformed topology cannot recurse forever during boot.
static int
find_boot_input_below_hub(int hub_addr, int depth, struct hid_selection *sel)
{
  int total, cfg, nport;

  if(depth > 2)
    return 0;
  memset(ctrl_buf, 0, sizeof(ctrl_buf));
  if(control(hub_addr, 0x80, USB_GET_DESCRIPTOR, USB_DT_CONFIG << 8, 0,
             ctrl_buf, 9) < 0 || ctrl_buf[1] != USB_DT_CONFIG)
    return 0;
  total = ctrl_buf[2] | ((uint16)ctrl_buf[3] << 8);
  cfg = ctrl_buf[5];
  if(total < 9 || total > (int)sizeof(ctrl_buf) || cfg == 0 ||
     control(hub_addr, 0x80, USB_GET_DESCRIPTOR, USB_DT_CONFIG << 8, 0,
             ctrl_buf, total) < 0 ||
     control(hub_addr, 0x00, USB_SET_CONFIG, cfg, 0, ctrl_buf, 0) < 0 ||
     control(hub_addr, 0xa0, USB_GET_DESCRIPTOR, USB_DT_HUB << 8, 0,
             ctrl_buf, 9) < 0)
    return 0;
  nport = ctrl_buf[2];
  printf("dwc2: scanning nested hub addr=%d depth=%d ports=%d\n",
         hub_addr, depth, nport);
  for(int port = 1; port <= nport; port++)
    control(hub_addr, 0x23, USB_REQ_SET_FEATURE, HUB_PORT_POWER, port,
            ctrl_buf, 0);
  udelay(100000);

  for(int port = 1; port <= nport; port++){
    uint16 status = 0, vid, pid;
    int child_class, child_addr;

    // Some hubs/keyboards need substantially longer than the nominal power
    // good delay on a cold boot.  Wait up to 500 ms for connect/debounce
    // instead of taking one status snapshot and permanently missing it.
    for(int connect_wait = 0; connect_wait < 50; connect_wait++){
      memset(ctrl_buf, 0, 4);
      if(control(hub_addr, 0xa3, USB_REQ_GET_STATUS, 0, port,
                 ctrl_buf, 4) == 0){
        status = ctrl_buf[0] | ((uint16)ctrl_buf[1] << 8);
        if(status & HUB_PORT_CONNECTION)
          break;
      }
      udelay(10000);
    }
    printf("dwc2: nested hub %d port %d status=%x\n",
           hub_addr, port, status);
    if(!(status & HUB_PORT_CONNECTION))
      continue;
    if(control(hub_addr, 0x23, USB_REQ_SET_FEATURE, HUB_PORT_RESET, port,
               ctrl_buf, 0) < 0)
      continue;
    for(int wait = 0; wait < 50; wait++){
      udelay(10000);
      memset(ctrl_buf, 0, 4);
      if(control(hub_addr, 0xa3, USB_REQ_GET_STATUS, 0, port,
                 ctrl_buf, 4) < 0)
        continue;
      status = ctrl_buf[0] | ((uint16)ctrl_buf[1] << 8);
      if(!(status & HUB_PORT_RESET_STAT) && (status & HUB_PORT_ENABLE))
        break;
    }
    if((status & (HUB_PORT_CONNECTION | HUB_PORT_ENABLE)) !=
       (HUB_PORT_CONNECTION | HUB_PORT_ENABLE))
      continue;
    control(hub_addr, 0x23, USB_REQ_CLEAR_FEATURE,
            HUB_C_PORT_CONNECTION, port, ctrl_buf, 0);
    control(hub_addr, 0x23, USB_REQ_CLEAR_FEATURE,
            HUB_C_PORT_RESET, port, ctrl_buf, 0);

    usb_route[0].hub = 0;
    usb_route[0].port = 0;
    usb_route[0].low_speed = 0;
    if(!(status & HUB_PORT_HIGH_SPEED)){
      usb_route[0].hub = hub_addr;
      usb_route[0].port = port;
      usb_route[0].low_speed = (status & HUB_PORT_LOW_SPEED) != 0;
    }
    memset(ctrl_buf, 0, sizeof(ctrl_buf));
    if(get_device_descriptor(0, ctrl_buf) < 0){
      printf("dwc2: nested hub %d port %d descriptor failed\n",
             hub_addr, port);
      continue;
    }
    child_class = ctrl_buf[4];
    vid = ctrl_buf[8] | ((uint16)ctrl_buf[9] << 8);
    pid = ctrl_buf[10] | ((uint16)ctrl_buf[11] << 8);
    child_addr = usb_next_address++;
    if(child_addr >= 128 ||
       control(0, 0x00, USB_SET_ADDRESS, child_addr, 0,
               ctrl_buf, 0) < 0)
      continue;
    udelay(5000);
    usb_ep0_mps[child_addr] = ep0_mps;
    usb_route[child_addr] = usb_route[0];
    printf("dwc2: nested hub=%d port=%d child class=%d vid=%x pid=%x addr=%d\n",
           hub_addr, port, child_class, vid, pid, child_addr);

    memset(sel, 0, sizeof(*sel));
    if(config_has_boot_input(child_addr, sel)){
      sel->found = 1;
      sel->address = child_addr;
      sel->ep0_mps = ep0_mps;
      sel->vid = vid;
      sel->pid = pid;
      return 1;
    }
    if(child_class == 9 &&
       find_boot_input_below_hub(child_addr, depth + 1, sel))
      return 1;
  }
  return 0;
}

static int
is_mt7601(uint16 vendor, uint16 product)
{
  static const uint16 ids[][2] = {
    {0x0b05,0x17d3}, {0x0e8d,0x760a}, {0x0e8d,0x760b},
    {0x13d3,0x3431}, {0x13d3,0x3434}, {0x148f,0x7601},
    {0x148f,0x760a}, {0x148f,0x760b}, {0x148f,0x760c},
    {0x148f,0x760d}, {0x2001,0x3d04}, {0x2717,0x4106},
    {0x2955,0x0001}, {0x2955,0x1001}, {0x2955,0x1003},
    {0x2a5f,0x1000}, {0x7392,0x7710},
  };
  for(uint i = 0; i < sizeof(ids) / sizeof(ids[0]); i++)
    if(ids[i][0] == vendor && ids[i][1] == product)
      return 1;
  return 0;
}

static int
dwc2_usb_control(struct usb_device *udev, uint8 type, uint8 request,
                 uint16 value, uint16 index, void *data, uint16 length)
{
  return control(udev->address, type, request, value, index, data, length);
}

static int
dwc2_usb_bulk(struct usb_device *udev, int endpoint, int in,
              void *data, int length)
{
  int mps, packets, pid, r, attempt, channel;
  uint8 *toggle;
  if(endpoint <= 0 || endpoint > 15 || length < 0)
    return -1;
  mps = in ? udev->bulk_in_max_packet : udev->bulk_out_max_packet;
  if(mps == 0)
    mps = 64;
  if(in)
    toggle = endpoint == udev->bulk_in_ep2 ? &udev->bulk_in_toggle2 :
                                             &udev->bulk_in_toggle;
  else
    toggle = &udev->bulk_out_toggle;
  // Keep endpoint roles on independent host channels: EP0=0, generic/MCU
  // response IN=3, data RX=4 (asynchronous), data TX=5.
  channel = in ? 3 : 5;
  r = -1;
  for(attempt = 0; attempt < 2; attempt++){
    pid = *toggle ? PID_DATA1 : PID_DATA0;
    r = channel_xfer(channel, udev->address, endpoint, in, EPTYPE_BULK, mps,
                     data, length, pid,
                     in && endpoint == udev->bulk_in_ep ? 2000 : 1000000);
    if(r != -3 || !in)
      break;
    // DTERR means the endpoint and software disagree about DATA0/DATA1.
    // No payload was accepted, so reverse only this endpoint's toggle and
    // retry once; other IN endpoint and OUT endpoint state are independent.
    *toggle ^= 1;
    printf("dwc2: endpoint %d IN toggle resync -> DATA%d\n",
           endpoint, *toggle);
  }
  if(r >= 0){
    if(in){
      packets = (r + mps - 1) / mps;
      // A short IN transfer whose data length is an exact multiple of MPS is
      // terminated by a zero-length packet; that ZLP also advances DATA PID.
      if(r < length && (r % mps) == 0)
        packets++;
      if(packets & 1)
        *toggle ^= 1;
    } else {
      packets = length ? (length + mps - 1) / mps : 1;
      if(packets & 1)
        *toggle ^= 1;
    }
  }
  return r;
}

static int
dwc2_interrupt_rx_start(struct dwc2_interrupt_request *req)
{
  struct urb *urb;
  struct usb_device *udev;
  uint32 split = 0;
  int packets, pid;

  // Hot-unplug can invalidate the request while another CPU is handling the
  // last channel interrupt.  Callers serialize this state with usb_lock, but
  // keep the leaf routine defensive as well: never derive fields from a null
  // or already-quiesced URB.
  if(req == 0 || !req->inflight || (urb = req->urb) == 0 ||
     (udev = urb->dev) == 0 || udev->address >= 128 || req->mps <= 0 ||
     urb->transfer_buffer == 0 || urb->transfer_buffer_length <= 0)
    return -1;
  packets = (urb->transfer_buffer_length + req->mps - 1) / req->mps;
  pid = udev->interrupt_in_toggle ? PID_DATA1 : PID_DATA0;

  halt_channel(6);
  wr(HCINT(6), 0x3fff);
  wr(HCINTMSK(6), HCINT_XFERCOMPL | HCINT_CHHLTD | HCINT_NAK |
                   HCINT_ACK | HCINT_NYET | HCINT_ERRORS);
  dwc2_irq_pending &= ~(1U << 6);
  if(usb_route[udev->address].hub){
    split = HCSPLT_SPLTENA | HCSPLT_XACTPOS_ALL |
            HCSPLT_HUBADDR(usb_route[udev->address].hub) |
            HCSPLT_PRTADDR(usb_route[udev->address].port);
    if(req->complete_split)
      split |= HCSPLT_COMPSPLT;
  }
  wr(HCSPLT(6), split);
  wr(HCDMA(6), DWC2_DMA_BUS(urb->transfer_buffer));
  wr(HCTSIZ(6), HCTSIZ_XFERSIZE(urb->transfer_buffer_length) |
                  HCTSIZ_PKTCNT(packets) | HCTSIZ_PID(pid));
  wr(HAINTMSK, rd(HAINTMSK) | (1U << 6));
  wr(HCCHAR(6), HCCHAR_DEVADDR(udev->address) |
                  HCCHAR_EPNUM(urb->endpoint) |
                  HCCHAR_EPTYPE(EPTYPE_INTERRUPT) |
                  HCCHAR_MPS(req->mps) | HCCHAR_EPDIR_IN |
                  (usb_route[udev->address].low_speed ? HCCHAR_LSPDDEV : 0) |
                  HCCHAR_CHENA);
  req->last_issue_frame = rd(HFNUM) & 0x3fff;
  if(KBDTRACE(3) || (KBDTRACE(2) && kbdtrace_submit_arm)){
    kbdtrace_submit_arm = 0;
    printf("kbd6: ch6 arm %s addr=%d ep%d IN %s mps=%d HCDMA=%x "
           "HCTSIZ=%x HCCHAR=%x frame=%x\n",
           split ? (req->complete_split ? "CSPLIT" : "SSPLIT") : "IN",
           udev->address, urb->endpoint, pid == PID_DATA1 ? "DATA1" : "DATA0",
           req->mps, rd(HCDMA(6)), rd(HCTSIZ(6)), rd(HCCHAR(6)),
           req->last_issue_frame);
  }
  if(!interrupt_rx_arm_logged){
    interrupt_rx_arm_logged = 1;
    printf("dwc2: ch6 armed addr=%d ep=%d split=%x hcchar=%x hctsiz=%x "
           "hcintmsk=%x haintmsk=%x gintmsk=%x\n",
           udev->address, urb->endpoint, rd(HCSPLT(6)), rd(HCCHAR(6)),
           rd(HCTSIZ(6)), rd(HCINTMSK(6)), rd(HAINTMSK), rd(GINTMSK));
  }
  return 0;
}

// Caller holds usb_lock.  Hand channel 6 to the next pending interrupt-IN
// request, or leave it idle when one is already in flight or none is due.
static void
dwc2_interrupt_schedule_locked(void)
{
  if(interrupt_rx_inflight >= 0)
    return;
  for(int k = 0; k < DWC2_INT_REQUESTS; k++){
    int i = (interrupt_rx_rotate + k) % DWC2_INT_REQUESTS;
    struct dwc2_interrupt_request *req = &interrupt_rx[i];
    if(!req->pending || req->urb == 0 || req->urb->dev == 0 || req->mps <= 0)
      continue;
    req->pending = 0;
    req->inflight = 1;
    req->complete_split = 0;
    req->csplit_retries = 0;
    interrupt_rx_inflight = i;
    if(dwc2_interrupt_rx_start(req) == 0){
      interrupt_rx_rotate = (i + 1) % DWC2_INT_REQUESTS;
      return;
    }
    // Could not arm the transaction; keep the endpoint pending and retry it
    // shortly instead of stalling the whole channel.
    req->inflight = 0;
    interrupt_rx_inflight = -1;
    req->pending = 1;
    mod_delayed_work(&dwc2_periodic_wq, &req->retry_work, 1);
    return;
  }
}

// Caller holds usb_lock.  Release channel 6 from the request that just ended a
// transaction so another pending endpoint (or this one's next poll) can use it.
static void
dwc2_interrupt_release_locked(struct dwc2_interrupt_request *req)
{
  req->inflight = 0;
  if(interrupt_rx_inflight >= 0 &&
     &interrupt_rx[interrupt_rx_inflight] == req)
    interrupt_rx_inflight = -1;
  wr(HCSPLT(6), 0);
}


// Split transactions have microframe deadlines.  A normal kworker may not run
// until several milliseconds after the SSPLIT ACK, which is too late to issue
// its CSPLIT.  Keep only these intermediate channel transitions in the HCD
// interrupt path; completed reports go through the HCD completion work, while
// millisecond bInterval pacing uses dwc2_periodic_wq delayed work.
static void
dwc2_wait_frame_delta(uint32 base, uint32 delta)
{
  uint64 deadline = r_cntvct_el0() + r_cntfrq_el0() / 2000; // 500 us guard

  while((((rd(HFNUM) & 0x3fff) - base) & 0x3fff) < delta &&
        r_cntvct_el0() < deadline)
    asm volatile("yield" ::: "memory");
}

// Return one when channel 6 was consumed and restarted entirely in the HCD
// fast path.  Return zero when the class-driver worker must consume the result.
static int
dwc2_interrupt_rx_irq_fast(void)
{
  struct dwc2_interrupt_request *req;
  struct urb *urb;
  struct usb_device *udev;
  uint32 intr, now;
  int consumed = 0;

  // This fast path runs on any CPU.  The hotplug worker tears down the same
  // URB and may immediately reset/re-enumerate DWC2, so the inflight owner and
  // its urb/dev must be sampled and used under the same lock as
  // dwc2_kill_urb().  Only the request that currently owns channel 6 can be
  // mid split-IN here; the others are merely pending.
  acquire(&usb_lock);
  if(interrupt_rx_inflight < 0)
    goto out;
  req = &interrupt_rx[interrupt_rx_inflight];
  urb = req->urb;
  udev = urb ? urb->dev : 0;
  if(!req->inflight || udev == 0 || udev->address >= 128 ||
     usb_route[udev->address].hub == 0)
    goto out;
  intr = rd(HCINT(6));
  now = rd(HFNUM) & 0x3fff;

  if(!req->complete_split && (intr & HCINT_ACK)){
    // Capture the real IRQ-time frame.  Recording this in a kworker produced
    // stale values and scheduled CSPLIT several frames after its SSPLIT.
    wr(HCINT(6), intr);
    req->complete_split = 1;
    req->csplit_retries = 0;
    req->ssplit_ack_frame = now;
    // Periodic split-IN CSPLIT starts two microframes after the SSPLIT was
    // issued.  Waiting from last_issue_frame handles ACK arriving at either
    // age zero or one without guessing a fixed delay.
    dwc2_wait_frame_delta(req->last_issue_frame, 2);
    if(dwc2_interrupt_rx_start(req) < 0){
      dwc2_interrupt_release_locked(req);
      req->pending = 1;
      mod_delayed_work(&dwc2_periodic_wq, &req->retry_work, 1);
      dwc2_interrupt_schedule_locked();
    } else
      consumed = 1;
    goto out;
  }

  if(req->complete_split && (intr & HCINT_NYET)){
    req->csplit_retries++;
    if((now >> 3) == (req->ssplit_ack_frame >> 3) &&
       req->csplit_retries < 3){
      wr(HCINT(6), intr);
      // Retry CSPLIT in the following microframe, still inside this periodic
      // transaction's frame.  Do not involve the process scheduler here.
      dwc2_wait_frame_delta(req->last_issue_frame, 1);
      if(dwc2_interrupt_rx_start(req) < 0){
        dwc2_interrupt_release_locked(req);
        req->pending = 1;
        mod_delayed_work(&dwc2_periodic_wq, &req->retry_work, 1);
        dwc2_interrupt_schedule_locked();
      } else
        consumed = 1;
      goto out;
    }
  }
out:
  release(&usb_lock);
  return consumed;
}

// The LAN951x root hub is a high-speed device.  For high-speed interrupt
// endpoints bInterval is an exponent in 125-us microframes.  The current HCD
// has no SOF periodic scheduler, so use the ordered delayed-work queue only to
// re-arm a NAKed interrupt transaction at its USB deadline.  This is not the
// old GET_STATUS port scan: no control request or topology walk occurs until
// the hub returns a non-zero change bitmap.
static uint64
dwc2_hub_interval_jiffies(void)
{
  uint interval = dwc2_hub_irq_interval;
  uint microframes, milliseconds;

  if(interval < 1)
    interval = 1;
  if(interval > 16)
    interval = 16;
  microframes = 1U << (interval - 1);
  milliseconds = (microframes + 7) / 8;
  return (milliseconds + 9) / 10; // workqueue tick is currently 10 ms
}

// Caller holds usb_lock.
static void
dwc2_hub_interrupt_start(void)
{
  struct urb *urb = hub_interrupt_rx.urb;
  int packets;

  if(!dwc2_hub_monitoring || !hub_interrupt_rx.active || urb == 0)
    return;
  packets = (urb->transfer_buffer_length + dwc2_hub_irq_mps - 1) /
            dwc2_hub_irq_mps;
  halt_channel(7);
  wr(HCINT(7), 0x3fff);
  wr(HCINTMSK(7), HCINT_XFERCOMPL | HCINT_CHHLTD | HCINT_NAK |
                   HCINT_ERRORS);
  dwc2_irq_pending &= ~(1U << 7);
  wr(HCSPLT(7), 0); // root hub is directly attached and high-speed
  wr(HCDMA(7), DWC2_DMA_BUS(urb->transfer_buffer));
  wr(HCTSIZ(7), HCTSIZ_XFERSIZE(urb->transfer_buffer_length) |
                  HCTSIZ_PKTCNT(packets) |
                  HCTSIZ_PID(dwc2_root_hub.interrupt_in_toggle ?
                             PID_DATA1 : PID_DATA0));
  wr(HAINTMSK, rd(HAINTMSK) | (1U << 7));
  wr(HCCHAR(7), HCCHAR_DEVADDR(dwc2_root_hub.address) |
                  HCCHAR_EPNUM(urb->endpoint) |
                  HCCHAR_EPTYPE(EPTYPE_INTERRUPT) |
                  HCCHAR_MPS(dwc2_hub_irq_mps) | HCCHAR_EPDIR_IN |
                  ((rd(HFNUM) & 1) ? 0 : HCCHAR_ODDFRM) |
                  HCCHAR_CHENA);
  // Also act as a lost-IRQ/stuck-channel watchdog.  A normal NAK IRQ moves
  // this deadline forward; if the first transaction after a controller reset
  // never reports completion, the deadline restarts channel 7.  No port
  // GET_STATUS request is performed here.
  mod_delayed_work(&dwc2_hub_wq, &dwc2_hub_retry_work,
                   dwc2_hub_interval_jiffies());
}

static void
dwc2_hub_retry_worker(struct work_struct *work)
{
  int resubmit = 0;
  int log_retry = 0;
  int was_active = 0;
  int urb_state = -1;

  (void)work;
  acquire(&usb_lock);
  was_active = hub_interrupt_rx.active;
  if(dwc2_hub_monitoring && hub_interrupt_rx.active)
    dwc2_hub_interrupt_start();
  else if(dwc2_hub_monitoring && dwc2_hub_urb != 0)
    resubmit = 1;
  if(dwc2_hub_monitoring && !dwc2_hub_first_retry_logged){
    dwc2_hub_first_retry_logged = 1;
    log_retry = 1;
    if(dwc2_hub_urb){
      acquire(&dwc2_hub_urb->lock);
      urb_state = dwc2_hub_urb->state;
      release(&dwc2_hub_urb->lock);
    }
  }
  release(&usb_lock);
  if(log_retry)
    printf("dwc2: hub ch7 scheduler alive active=%d urb-state=%d\n",
           was_active, urb_state);
  if(resubmit && usb_submit_urb(dwc2_hub_urb) < 0)
    mod_delayed_work(&dwc2_hub_wq, &dwc2_hub_retry_work,
                     dwc2_hub_interval_jiffies());
}

static int
dwc2_submit_hub_urb(struct urb *urb)
{
  if(urb == 0 || urb->dev != &dwc2_root_hub || !urb->direction_in ||
     urb->endpoint != dwc2_hub_irq_ep || urb->transfer_buffer == 0 ||
     urb->transfer_buffer_length <= 0 || dwc2_hub_irq_mps <= 0)
    return -1;
  acquire(&usb_lock);
  if(!dwc2_hub_monitoring || hub_interrupt_rx.active){
    release(&usb_lock);
    return -1;
  }
  memset(urb->transfer_buffer, 0, urb->transfer_buffer_length);
  cache_clean_invalidate_range(urb->transfer_buffer,
                               urb->transfer_buffer_length);
  hub_interrupt_rx.urb = urb;
  hub_interrupt_rx.active = 1;
  dwc2_hub_interrupt_start();
  release(&usb_lock);
  return 0;
}

static int
dwc2_hub_interrupt_complete(struct urb *urb)
{
  uint32 intr, left;
  int result, packets;

  acquire(&usb_lock);
  if(!hub_interrupt_rx.active || hub_interrupt_rx.urb != urb ||
     !(dwc2_irq_pending & (1U << 7))){
    release(&usb_lock);
    return -2;
  }
  dwc2_irq_pending &= ~(1U << 7);
  intr = rd(HCINT(7));
  wr(HCINT(7), intr);
  if(intr & HCINT_NAK){
    // Keep ownership of the submitted URB.  A NAK means "no hub event", not
    // completion.  The delayed work merely implements the endpoint's periodic
    // USB schedule and does not inspect any port.
    wr(HAINTMSK, rd(HAINTMSK) & ~(1U << 7));
    release(&usb_lock);
    mod_delayed_work(&dwc2_hub_wq, &dwc2_hub_retry_work,
                     dwc2_hub_interval_jiffies());
    return -2;
  }
  left = rd(HCTSIZ(7)) & 0x7ffff;
  if((intr & HCINT_ERRORS) || !(intr & HCINT_XFERCOMPL) ||
     left > (uint32)urb->transfer_buffer_length){
    hub_interrupt_rx.active = 0;
    release(&usb_lock);
    return -1;
  }
  result = urb->transfer_buffer_length - left;
  cache_invalidate_range(urb->transfer_buffer, urb->transfer_buffer_length);
  packets = (result + dwc2_hub_irq_mps - 1) / dwc2_hub_irq_mps;
  if(result < urb->transfer_buffer_length &&
     (result % dwc2_hub_irq_mps) == 0)
    packets++;
  if(packets & 1)
    dwc2_root_hub.interrupt_in_toggle ^= 1;
  hub_interrupt_rx.active = 0;
  release(&usb_lock);
  cancel_delayed_work_sync(&dwc2_hub_retry_work);
  return result;
}

static void
dwc2_hub_urb_work(struct work_struct *work)
{
  struct dwc2_hub_request *req =
    (struct dwc2_hub_request *)((char *)work -
      __builtin_offsetof(struct dwc2_hub_request, work));
  struct urb *urb = req->urb;
  int result;

  if(urb == 0)
    return;
  result = dwc2_hub_interrupt_complete(urb);
  if(result == -2)
    return;
  usb_hcd_giveback_urb(urb, result < 0 ? -1 : 0,
                       result < 0 ? 0 : result);
}

static int
dwc2_submit_urb(struct urb *urb)
{
  struct usb_device *udev;
  struct dwc2_interrupt_request *req;

  if(urb && urb->dev == &dwc2_root_hub)
    return dwc2_submit_hub_urb(urb);
  if(urb == 0 || (udev = urb->dev) == 0 || !urb->direction_in ||
     urb->endpoint <= 0 || urb->endpoint > 15 ||
     urb->transfer_buffer == 0 || urb->transfer_buffer_length <= 0 ||
     udev->interrupt_in_max_packet == 0)
    return -1;
  acquire(&usb_lock);
  // Reuse the slot already bound to this URB (the class driver resubmits the
  // same URB after each completion), otherwise claim a free slot.  Another
  // endpoint may currently own channel 6; the URB is still accepted and the
  // scheduler will service it when the channel frees.
  req = 0;
  for(int i = 0; i < DWC2_INT_REQUESTS; i++)
    if(interrupt_rx[i].urb == urb){
      req = &interrupt_rx[i];
      break;
    }
  if(req == 0)
    for(int i = 0; i < DWC2_INT_REQUESTS; i++)
      if(interrupt_rx[i].urb == 0){
        req = &interrupt_rx[i];
        break;
      }
  if(req == 0){
    release(&usb_lock);
    return -1;
  }
  memset(urb->transfer_buffer, 0, urb->transfer_buffer_length);
  cache_clean_invalidate_range(urb->transfer_buffer,
                               urb->transfer_buffer_length);
  req->urb = urb;
  req->mps = udev->interrupt_in_max_packet;
  req->complete_split = 0;
  req->csplit_retries = 0;
  req->pending = 1;
  if(KBDTRACE(2))
    printf("kbd5: dwc2_submit_urb: urb ep%d len=%d -> interrupt_rx[%d] "
           "pending, channel 6 %s\n", urb->endpoint,
           urb->transfer_buffer_length, (int)(req - interrupt_rx),
           interrupt_rx_inflight >= 0 ? "busy (round-robin)" : "free");
  kbdtrace_submit_arm = KBDTRACE(2);
  dwc2_interrupt_schedule_locked();
  release(&usb_lock);
  return 0;
}

// workqueue_timer_tick() advances once every 10 ms.  USB full/low-speed
// interrupt endpoints express bInterval in milliseconds, so round up rather
// than poll earlier than the endpoint promised.
static uint64
dwc2_interrupt_interval_jiffies(struct usb_device *udev)
{
  uint64 interval_ms = 1;

  if(udev && udev->interrupt_in_interval)
    interval_ms = udev->interrupt_in_interval;
  return (interval_ms + 9) / 10;
}

static void
dwc2_interrupt_retry_work(struct work_struct *work)
{
  struct delayed_work *d =
    (struct delayed_work *)((char *)work -
      __builtin_offsetof(struct delayed_work, work));
  struct dwc2_interrupt_request *req =
    (struct dwc2_interrupt_request *)((char *)d -
      __builtin_offsetof(struct dwc2_interrupt_request, retry_work));

  // This endpoint's bInterval has elapsed, so re-enter it in the round-robin
  // queue.  If another interrupt-IN endpoint still owns channel 6 the
  // scheduler leaves this one pending until that transaction finishes; unplug
  // and usb_kill_urb() clear urb/pending before cancelling this delayed work,
  // so a stale timer can never re-arm a removed endpoint.
  acquire(&usb_lock);
  if(req->urb && req->urb->dev && !req->inflight)
    req->pending = 1;
  if(KBDTRACE(3))
    printf("kbd6: dwc2_periodic_wq: bInterval elapsed, interrupt_rx[%d] "
           "pending again\n", (int)(req - interrupt_rx));
  dwc2_interrupt_schedule_locked();
  release(&usb_lock);
}

static int
dwc2_interrupt_rx_complete(struct dwc2_interrupt_request *req)
{
  struct urb *urb = req->urb;
  struct usb_device *udev = urb ? urb->dev : 0;
  uchar report[8];
  uint32 intr, left;
  int result, packets, log_report = 0;

  acquire(&usb_lock);
  if(interrupt_rx_inflight < 0 ||
     &interrupt_rx[interrupt_rx_inflight] != req || req->urb != urb ||
     !(dwc2_irq_pending & (1U << 6))){
    release(&usb_lock);
    return -2;
  }
  dwc2_irq_pending &= ~(1U << 6);
  intr = rd(HCINT(6));
  wr(HCINT(6), intr);

  if(usb_route[udev->address].hub && !req->complete_split &&
     (intr & HCINT_ACK)){
    // Start-split was accepted by the LAN951x transaction translator.
    req->complete_split = 1;
    req->csplit_retries = 0;
    req->ssplit_ack_frame = rd(HFNUM) & 0x3fff;
    // A complete-split must be issued in a later high-speed microframe.
    // The synchronous path already waits here; keep the asynchronous path
    // from immediately polling the TT in the same microframe.
    udelay(250);
    dwc2_interrupt_rx_start(req);
    release(&usb_lock);
    return -2;
  }
  if(usb_route[udev->address].hub && req->complete_split &&
     (intr & HCINT_NYET)){
    uint32 now = rd(HFNUM) & 0x3fff;

    req->csplit_retries++;
    // A periodic CSPLIT is valid only in the scheduling window belonging to
    // its SSPLIT.  NYET is normal when the low/full-speed endpoint NAKed or
    // the TT has not produced a result yet, but retrying CSPLIT forever turns
    // an idle keyboard into a host-channel interrupt storm.  Linux DWC2 also
    // stops periodic CSPLIT retries after the active frame has passed.
    if((now >> 3) == (req->ssplit_ack_frame >> 3) &&
       req->csplit_retries < 3){
      udelay(125);
      dwc2_interrupt_rx_start(req);
      release(&usb_lock);
      return -2;
    }

    // This poll produced no report.  End the split transaction and begin a
    // fresh SSPLIT at the endpoint's bInterval.  Give channel 6 up so another
    // pending interrupt-IN endpoint can be serviced, then requeue this one on
    // the ordered delayed-work clock instead of occupying a system_wq worker
    // in udelay().
    req->complete_split = 0;
    req->csplit_retries = 0;
    dwc2_interrupt_release_locked(req);
    mod_delayed_work(&dwc2_periodic_wq, &req->retry_work,
                     dwc2_interrupt_interval_jiffies(udev));
    dwc2_interrupt_schedule_locked();
    release(&usb_lock);
    return -2;
  }
  if(intr & HCINT_NAK){
    // No key-state change.  A new USB transaction begins with start-split.
    if(KBDTRACE(3))
      printf("kbd6: ch6 NAK (no key change) -> release ch6, retry in "
             "%d jiffies\n", (int)dwc2_interrupt_interval_jiffies(udev));
    req->complete_split = 0;
    req->csplit_retries = 0;
    dwc2_interrupt_release_locked(req);
    mod_delayed_work(&dwc2_periodic_wq, &req->retry_work,
                     dwc2_interrupt_interval_jiffies(udev));
    dwc2_interrupt_schedule_locked();
    release(&usb_lock);
    return -2;
  }
  left = rd(HCTSIZ(6)) & 0x7ffff;
  if((intr & HCINT_ERRORS) || !(intr & HCINT_XFERCOMPL) ||
     left > (uint32)urb->transfer_buffer_length){
    if(interrupt_rx_errors++ < 4)
      printf("dwc2: HID ch6 error intr=%x hctsiz=%x hcsplt=%x\n",
             intr, rd(HCTSIZ(6)), rd(HCSPLT(6)));
    dwc2_interrupt_release_locked(req);
    dwc2_interrupt_schedule_locked();
    release(&usb_lock);
    return -1;
  }
  result = urb->transfer_buffer_length - left;
  cache_invalidate_range(urb->transfer_buffer, urb->transfer_buffer_length);
  if(!interrupt_rx_report_logged){
    interrupt_rx_report_logged = 1;
    log_report = 1;
    memset(report, 0, sizeof(report));
    memmove(report, urb->transfer_buffer,
            sizeof(report) < result ? sizeof(report) : result);
  }
  packets = (result + req->mps - 1) / req->mps;
  if(result < urb->transfer_buffer_length &&
     (result % req->mps) == 0)
    packets++;
  if(packets & 1)
    udev->interrupt_in_toggle ^= 1;
  if(KBDTRACE(2))
    printf("kbd8: dwc2 work: HCINT=%x XFERCOMPL, HCTSIZ left=%d -> %d bytes "
           "DMA'd, dc ivac, next PID DATA%d -> giveback\n", intr, left,
           result, udev->interrupt_in_toggle);
  // Report delivered: the class driver resubmits the same URB from its
  // completion callback, which re-enters it in the round-robin queue.  Release
  // channel 6 so a co-scheduled endpoint (or this one's resubmit) proceeds.
  dwc2_interrupt_release_locked(req);
  dwc2_interrupt_schedule_locked();
  release(&usb_lock);
  if(log_report)
    printf("dwc2: ch6 transfer complete addr=%d ep=%d bytes=%d "
           "data=%x,%x,%x,%x,%x,%x,%x,%x\n",
           udev->address, urb->endpoint, result,
           report[0], report[1], report[2], report[3],
           report[4], report[5], report[6], report[7]);
  return result;
}

static void
dwc2_interrupt_urb_work(struct work_struct *work)
{
  struct dwc2_interrupt_request *req =
    (struct dwc2_interrupt_request *)((char *)work -
      __builtin_offsetof(struct dwc2_interrupt_request, work));
  struct urb *urb = req->urb;
  int result;

  if(urb == 0)
    return;
  result = dwc2_interrupt_rx_complete(req);
  if(result == -2)
    return;
  usb_hcd_giveback_urb(urb, result < 0 ? -1 : 0,
                       result < 0 ? 0 : result);
}

static void
dwc2_kill_urb(struct urb *urb)
{
  if(urb && urb->dev == &dwc2_root_hub){
    cancel_delayed_work_sync(&dwc2_hub_retry_work);
    acquire(&usb_lock);
    if(hub_interrupt_rx.urb == urb){
      hub_interrupt_rx.active = 0;
      halt_channel(7);
      wr(HCINTMSK(7), 0);
      wr(HAINTMSK, rd(HAINTMSK) & ~(1U << 7));
      wr(HCINT(7), 0x3fff);
      dwc2_irq_pending &= ~(1U << 7);
    }
    release(&usb_lock);
    cancel_work_sync(&hub_interrupt_rx.work);
    acquire(&usb_lock);
    if(hub_interrupt_rx.urb == urb)
      hub_interrupt_rx.urb = 0;
    release(&usb_lock);
    return;
  }
  struct dwc2_interrupt_request *req = 0;
  for(int i = 0; i < DWC2_INT_REQUESTS; i++)
    if(interrupt_rx[i].urb == urb){
      req = &interrupt_rx[i];
      break;
    }
  if(req == 0)
    return;
  acquire(&usb_lock);
  req->pending = 0;
  if(req->inflight){
    halt_channel(6);
    wr(HCINTMSK(6), 0);
    wr(HAINTMSK, rd(HAINTMSK) & ~(1U << 6));
    wr(HCINT(6), 0x3fff);
    wr(HCSPLT(6), 0);
    dwc2_irq_pending &= ~(1U << 6);
    if(interrupt_rx_inflight >= 0 &&
       &interrupt_rx[interrupt_rx_inflight] == req)
      interrupt_rx_inflight = -1;
    req->inflight = 0;
  }
  release(&usb_lock);
  cancel_delayed_work_sync(&req->retry_work);
  cancel_work_sync(&req->work);
  acquire(&usb_lock);
  req->urb = 0;
  req->mps = 0;
  // Freeing this endpoint's channel-6 slot may let another pending HID
  // interface continue polling.
  dwc2_interrupt_schedule_locked();
  release(&usb_lock);
}

static void
dwc2_async_rx_start(void)
{
  struct dwc2_rx_request *req = 0;
  struct usb_device *udev;
  uint32 hcchar;
  int packets, pid;

  if(async_rx_active >= 0)
    return;
  for(int i = 0; i < DWC2_RX_REQUESTS; i++)
    if(async_rx[i].state == RX_QUEUED){
      async_rx_active = i;
      req = &async_rx[i];
      req->state = RX_ACTIVE;
      break;
    }
  if(req == 0)
    return;
  udev = req->udev;
  packets = (req->length + req->mps - 1) / req->mps;
  pid = udev->bulk_in_toggle ? PID_DATA1 : PID_DATA0;
  wr(HCINT(4), 0x3fff);
  wr(HCINTMSK(4), HCINT_XFERCOMPL | HCINT_CHHLTD | HCINT_NAK |
                   HCINT_ERRORS);
  dwc2_irq_pending &= ~(1U << 4);
  cache_clean_invalidate_range(req->buffer, req->length);
  wr(HCDMA(4), DWC2_DMA_BUS(req->buffer));
  wr(HCTSIZ(4), HCTSIZ_XFERSIZE(req->length) |
                  HCTSIZ_PKTCNT(packets) | HCTSIZ_PID(pid));
  hcchar = HCCHAR_DEVADDR(udev->address) |
           HCCHAR_EPNUM(req->endpoint) | HCCHAR_EPTYPE(EPTYPE_BULK) |
           HCCHAR_MPS(req->mps) | HCCHAR_EPDIR_IN;
  wr(HAINTMSK, rd(HAINTMSK) | (1U << 4));
  wr(HCCHAR(4), hcchar | HCCHAR_CHENA);
}

static int
dwc2_usb_bulk_rx_arm(struct usb_device *udev, int endpoint,
                     void *data, int length)
{
  int slot = -1;
  if(udev == 0 || endpoint <= 0 || endpoint > 15 || data == 0 || length <= 0)
    return -1;
  acquire(&usb_lock);
  for(int i = 0; i < DWC2_RX_REQUESTS; i++){
    if(async_rx[i].state != RX_FREE && async_rx[i].buffer == data){
      release(&usb_lock);
      return 0;
    }
    if(slot < 0 && async_rx[i].state == RX_FREE)
      slot = i;
  }
  if(slot < 0){
    release(&usb_lock);
    return -1;
  }
  async_rx[slot].udev = udev;
  async_rx[slot].buffer = data;
  async_rx[slot].length = length;
  async_rx[slot].endpoint = endpoint;
  async_rx[slot].mps = udev->bulk_in_max_packet ? udev->bulk_in_max_packet : 64;
  async_rx[slot].result = -2;
  async_rx[slot].state = RX_QUEUED;
  dwc2_async_rx_start();
  release(&usb_lock);
  return 0;
}

static int
dwc2_usb_bulk_rx_complete(struct usb_device *udev, int endpoint, void **data)
{
  struct dwc2_rx_request *req;
  uint32 intr, left;
  int result, packets, slot;

  if(data)
    *data = 0;
  acquire(&usb_lock);
  if(async_rx_active >= 0 && (dwc2_irq_pending & (1U << 4))){
    slot = async_rx_active;
    req = &async_rx[slot];
    dwc2_irq_pending &= ~(1U << 4);
    intr = rd(HCINT(4));
    if(intr & HCINT_NAK){
      halt_channel(4);
      wr(HCINT(4), intr);
      req->state = RX_QUEUED;
      async_rx_active = -1;
      dwc2_async_rx_start();
    } else {
      left = rd(HCTSIZ(4)) & 0x7ffff;
      result = ((intr & HCINT_ERRORS) || !(intr & HCINT_XFERCOMPL) ||
                left > (uint32)req->length) ? -1 : req->length - left;
      halt_channel(4);
      wr(HCINT(4), intr);
      cache_invalidate_range(req->buffer, req->length);
      req->result = result;
      req->state = RX_DONE;
      async_rx_active = -1;
      if(result >= 0){
        packets = (result + req->mps - 1) / req->mps;
        if(result < req->length && (result % req->mps) == 0)
          packets++;
        if(packets & 1)
          udev->bulk_in_toggle ^= 1;
      }
      dwc2_async_rx_start();
    }
  }
  for(slot = 0; slot < DWC2_RX_REQUESTS; slot++){
    req = &async_rx[slot];
    if(req->state == RX_DONE && req->udev == udev &&
       req->endpoint == endpoint){
      result = req->result;
      if(data)
        *data = req->buffer;
      req->state = RX_FREE;
      release(&usb_lock);
      return result;
    }
  }
  release(&usb_lock);
  return -2;
}

static const struct usb_host_ops dwc2_usb_ops = {
  .control = dwc2_usb_control,
  .bulk = dwc2_usb_bulk,
  .bulk_rx_arm = dwc2_usb_bulk_rx_arm,
  .bulk_rx_complete = dwc2_usb_bulk_rx_complete,
  .submit_urb = dwc2_submit_urb,
  .kill_urb = dwc2_kill_urb,
};

// The hub interrupt endpoint reports a bitmap: bit zero is hub status and
// bit N is downstream port N.  Only a non-zero report causes control traffic.
// Thus an idle bus no longer executes a periodic GET_STATUS topology scan.
static void
dwc2_hub_urb_complete(struct urb *urb)
{
  uint32 changes = 0;
  int n;

  if(!dwc2_hub_monitoring || urb != dwc2_hub_urb)
    return;
  if(urb->status < 0){
    mod_delayed_work(&dwc2_hub_wq, &dwc2_hub_retry_work,
                     dwc2_hub_interval_jiffies());
    return;
  }
  n = urb->actual_length;
  if(n > 4)
    n = 4;
  for(int i = 0; i < n; i++)
    changes |= (uint32)dwc2_hub_status[i] << (i * 8);
  if(changes != 0){
    queue_work(&dwc2_hub_wq, &dwc2_hub_event_work);
    return;
  }
  if(usb_submit_urb(urb) < 0)
    mod_delayed_work(&dwc2_hub_wq, &dwc2_hub_retry_work,
                     dwc2_hub_interval_jiffies());
}

static void
dwc2_start_hub_monitor(void)
{
  int bytes;

  if(dwc2_hub_urb == 0 || dwc2_hub_ports <= 0 ||
     dwc2_hub_irq_ep <= 0 || dwc2_hub_irq_mps <= 0)
    return;
  bytes = (dwc2_hub_ports + 1 + 7) / 8;
  if(bytes > dwc2_hub_irq_mps)
    bytes = dwc2_hub_irq_mps;
  if(bytes > (int)sizeof(dwc2_hub_status))
    bytes = sizeof(dwc2_hub_status);

  memset(&dwc2_root_hub, 0, sizeof(dwc2_root_hub));
  dwc2_root_hub.dev.name = "dwc2-hub";
  dwc2_root_hub.dev.parent = usb_parent;
  dwc2_root_hub.ops = &dwc2_usb_ops;
  dwc2_root_hub.class = 9;
  dwc2_root_hub.address = 1;
  dwc2_root_hub.ep0_max_packet = usb_ep0_mps[1];
  dwc2_root_hub.interrupt_in_ep = dwc2_hub_irq_ep;
  dwc2_root_hub.interrupt_in_max_packet = dwc2_hub_irq_mps;
  dwc2_root_hub.interrupt_in_interval = dwc2_hub_irq_interval;
  memset(dwc2_hub_status, 0, sizeof(dwc2_hub_status));
  usb_fill_int_urb(dwc2_hub_urb, &dwc2_root_hub, dwc2_hub_irq_ep,
                   dwc2_hub_status, bytes, dwc2_hub_urb_complete, 0,
                   dwc2_hub_irq_interval);
  dwc2_hub_monitoring = 1;
  // Start outside the enumeration/reset call chain after one endpoint period.
  // This also guarantees that a topology-triggered URB completion callback has
  // completely unwound before the same URB is submitted for the new hub
  // generation.
  mod_delayed_work(&dwc2_hub_wq, &dwc2_hub_retry_work,
                   dwc2_hub_interval_jiffies());
  printf("dwc2: event-driven hub hotplug v2 scheduled on channel 7\n");
}

static void
dwc2_hub_event_worker(struct work_struct *work)
{
  uint32 changes = 0, bitmap = 0;
  int n;

  (void)work;
  if(!dwc2_hub_monitoring || dwc2_hub_urb == 0)
    return;
  n = dwc2_hub_urb->actual_length;
  if(n > 4)
    n = 4;
  for(int i = 0; i < n; i++)
    changes |= (uint32)dwc2_hub_status[i] << (i * 8);

  // GET_STATUS is issued only for ports named by the hub's interrupt bitmap.
  // Clear every reported change feature so the interrupt endpoint can become
  // idle again; connection state forms the new topology bitmap.
  for(int port = 1; port <= dwc2_hub_ports && port <= 31; port++){
    uchar *status_buf = dwc2_hub_port_status;
    uint16 status, change;

    if((changes & (1U << port)) == 0){
      if(dwc2_hub_bitmap & (1U << port))
        bitmap |= 1U << port;
      continue;
    }
    memset(status_buf, 0, 64);
    if(control(1, 0xa3, USB_REQ_GET_STATUS, 0, port,
               status_buf, 4) < 0){
      // A transient EP0 failure is not proof of disconnect.  Preserve the
      // previous bit and let the still-asserted hub change endpoint retry.
      if(dwc2_hub_bitmap & (1U << port))
        bitmap |= 1U << port;
      continue;
    }
    status = status_buf[0] | ((uint16)status_buf[1] << 8);
    change = status_buf[2] | ((uint16)status_buf[3] << 8);
    if(status & HUB_PORT_CONNECTION)
      bitmap |= 1U << port;
    if(change & (1U << 0))
      control(1, 0x23, USB_REQ_CLEAR_FEATURE,
              HUB_C_PORT_CONNECTION, port, status_buf, 0);
    if(change & (1U << 1))
      control(1, 0x23, USB_REQ_CLEAR_FEATURE,
              HUB_C_PORT_ENABLE, port, status_buf, 0);
    if(change & (1U << 2))
      control(1, 0x23, USB_REQ_CLEAR_FEATURE,
              HUB_C_PORT_SUSPEND, port, status_buf, 0);
    if(change & (1U << 3))
      control(1, 0x23, USB_REQ_CLEAR_FEATURE,
              HUB_C_PORT_OVER_CURRENT, port, status_buf, 0);
    if(change & (1U << 4))
      control(1, 0x23, USB_REQ_CLEAR_FEATURE,
              HUB_C_PORT_RESET, port, status_buf, 0);
  }

  if(bitmap == dwc2_hub_bitmap){
    if(usb_submit_urb(dwc2_hub_urb) < 0)
      mod_delayed_work(&dwc2_hub_wq, &dwc2_hub_retry_work,
                       dwc2_hub_interval_jiffies());
    return;
  }
  printf("dwc2: hub IRQ change=%x connected=%x->%x; reprobe\n",
         changes, dwc2_hub_bitmap, bitmap);

  // Keep the proven disconnect ordering.  Detection is event-driven, while
  // topology replacement still deliberately tears down and enumerates the
  // small controller tree as one unit until per-port usb_device objects land.
  dwc2_hub_monitoring = 0;
  cancel_delayed_work_sync(&dwc2_hub_retry_work);

  // Quiesce host-channel IRQ production before invoking class-driver remove.
  // Without this ordering another CPU can enter the ch6 split fast path using
  // the old keyboard URB while usbkbd_remove() is killing/freeing that URB.
  acquire(&usb_lock);
  wr(HAINTMSK, 0);
  interrupt_rx_inflight = -1;
  for(int i = 0; i < DWC2_INT_REQUESTS; i++){
    interrupt_rx[i].inflight = 0;
    interrupt_rx[i].pending = 0;
  }
  hub_interrupt_rx.active = 0;
  dwc2_irq_pending = 0;
  release(&usb_lock);

  if(usb_child_registered){
    usb_device_unregister(&usb_child);
    usb_child_registered = 0;
  }
  for(int i = 0; i < usb_hid_child_count; i++)
    usb_device_unregister(&usb_hid_child[i]);
  usb_hid_child_count = 0;
  usbnet_detach();
  for(int channel = 0; channel < 8; channel++){
    halt_channel(channel);
    wr(HCINTMSK(channel), 0);
    wr(HCINT(channel), 0x3fff);
  }
  dwc2_irq_pending = 0;
  memset(&usb_child, 0, sizeof(usb_child));
  dwc2_init();
}

int
dwc2_cdc_xmit(void *packet, int len)
{
  int r, packets;
  if(!usb_ready || len <= 0 || len > USB_BUF_SIZE)
    return -1;
  acquire(&usb_lock);
  memmove(tx_buf, packet, len);
  r = channel_xfer(1, usb_address, 2, 0, EPTYPE_BULK, 64,
                   tx_buf, len, bulk_out_toggle ? PID_DATA1 : PID_DATA0,
                   100000);
  if(r >= 0){
    packets = (r + 63) / 64;
    if(packets & 1)
      bulk_out_toggle ^= 1;
  }
  release(&usb_lock);
  return r;
}

static void
arm_rx(void)
{
  uint32 hcchar;
  int len = 1536;
  int packets = (len + 63) / 64;

  wr(HCINT(2), 0x3fff);
  wr(HCINTMSK(2), HCINT_XFERCOMPL | HCINT_CHHLTD | HCINT_NAK |
                   HCINT_ERRORS);
  wr(HAINTMSK, rd(HAINTMSK) | (1U << 2));
  cache_clean_invalidate_range(rx_buf, len);
  wr(HCDMA(2), DWC2_DMA_BUS(rx_buf));
  wr(HCTSIZ(2), HCTSIZ_XFERSIZE(len) | HCTSIZ_PKTCNT(packets) |
                 HCTSIZ_PID(bulk_in_toggle ? PID_DATA1 : PID_DATA0));
  hcchar = HCCHAR_DEVADDR(usb_address) | HCCHAR_EPNUM(2) |
           HCCHAR_EPTYPE(EPTYPE_BULK) | HCCHAR_MPS(64) |
           HCCHAR_EPDIR_IN;
  wr(HCCHAR(2), hcchar | HCCHAR_CHENA);
  rx_armed = 1;
}

void
dwc2_cdc_poll(void)
{
  uint32 intr, left;
  int r, packets;

  if(!usb_ready)
    return;
  // Avoid waiting behind a user sender from timer interrupt context.
  if(!holding(&usb_lock)){
    acquire(&usb_lock);
    if(!rx_armed){
      arm_rx();
      release(&usb_lock);
      return;
    }

    if((dwc2_irq_pending & (1U << 2)) == 0){
      release(&usb_lock);
      return;
    }
    dwc2_irq_pending &= ~(1U << 2);

    intr = rd(HCINT(2));
    if(intr & HCINT_NAK){
      halt_channel(2);
      wr(HCINT(2), intr);
      rx_armed = 0;
      arm_rx();
      release(&usb_lock);
      return;
    }
    if(intr & HCINT_ERRORS){
      halt_channel(2);
      wr(HCINT(2), intr);
      rx_armed = 0;
      arm_rx();
      release(&usb_lock);
      return;
    }
    if(!(intr & HCINT_XFERCOMPL)){
      release(&usb_lock);
      return;
    }

    left = rd(HCTSIZ(2)) & 0x7ffff;
    r = left <= 1536 ? 1536 - left : -1;
    wr(HCINT(2), intr);
    rx_armed = 0;
    cache_invalidate_range(rx_buf, 1536);
    if(r > 0){
      packets = (r + 63) / 64;
      if(packets & 1)
        bulk_in_toggle ^= 1;
      memmove(rx_deliver_buf, rx_buf, r);
      // usbnet_rx() may answer ARP synchronously through dwc2_cdc_xmit(). Do not
      // enter the network stack while holding the non-recursive USB lock.
      release(&usb_lock);
      usbnet_rx(rx_deliver_buf, r);
      acquire(&usb_lock);
    }
    if(!rx_armed)
      arm_rx();
    release(&usb_lock);
  }
}

void
dwc2_irq(void)
{
  uint32 channels, ch6_intr;

  if((rd(GINTSTS) & rd(GINTMSK) & GINTSTS_HCHINT) == 0)
    return;
  channels = rd(HAINT) & rd(HAINTMSK);
  if(channels == 0)
    return;
  // SSPLIT ACK and in-window CSPLIT NYET are HCD scheduling events, not USB
  // class-driver completions.  Handle them before masking the channel and
  // waking a kworker, otherwise scheduler latency misses the split window.
  // In particular, do not printf before this call: one serial line at 115200
  // baud takes several milliseconds and destroys the 125-us microframe
  // deadline that this fast path exists to preserve.
  if((channels & (1U << 6)) && dwc2_interrupt_rx_irq_fast()){
    channels &= ~(1U << 6);
    if(channels == 0)
      return;
  }
  // Only final completion/no-data/error events reach this point.  Logging is
  // now safe because no in-window CSPLIT remains to be scheduled.
  ch6_intr = (channels & (1U << 6)) ? rd(HCINT(6)) : 0;
  // The request that owns channel 6 is the only one whose interrupt status is
  // being consumed here.  Read its index (plain int, no lock in IRQ context).
  int ch6_owner = interrupt_rx_inflight;
  struct dwc2_interrupt_request *ch6_req =
    (ch6_owner >= 0 && ch6_owner < DWC2_INT_REQUESTS) ?
      &interrupt_rx[ch6_owner] : 0;
  // Idle NAK/NYET is expected for an interrupt endpoint.  Do not spend the
  // finite diagnostic budget on empty polls before the first key report.
  if(ch6_req &&
     !(ch6_intr & (HCINT_NAK | HCINT_NYET | HCINT_ACK)) &&
     interrupt_rx_irq_logs++ < 12)
    printf("dwc2 ch6 final p=%d int=%x uf=%x issue=%x age=%x ssack=%x\n",
           ch6_req->complete_split,
           ch6_intr, rd(HFNUM) & 7, ch6_req->last_issue_frame,
           ((rd(HFNUM) & 0x3fff) - ch6_req->last_issue_frame) & 0x3fff,
           ch6_req->ssplit_ack_frame);
  // Mask completed asynchronous channels.  Their HCINT status and DMA
  // residual count are consumed by the deferred driver poll, which rearms
  // the channel and its HAINT bit after cache maintenance and frame parsing.
  if((channels & (1U << 6)) &&
     (KBDTRACE(3) ||
      (KBDTRACE(2) && !(ch6_intr & (HCINT_NAK | HCINT_NYET)))))
    printf("kbd7: IRQ %d cpu%d dwc2_irq: GINTSTS.HCHINT HAINT=%x "
           "HCINT6=%x -> mask HAINTMSK, schedule_work(system_wq)\n",
           DWC2_IRQ, cpuid(), channels, ch6_intr);
  wr(HAINTMSK, rd(HAINTMSK) & ~channels);
  dwc2_irq_pending |= channels;
  if(channels & (1U << 4))
    mt7601u_rx_irq();
  if((channels & (1U << 6)) && ch6_req)
    schedule_work(&ch6_req->work);
  if(channels & (1U << 7)){
    if(!dwc2_hub_first_irq_logged){
      dwc2_hub_first_irq_logged = 1;
      printf("dwc2: hub ch7 first IRQ hcint=%x hctsiz=%x\n",
             rd(HCINT(7)), rd(HCTSIZ(7)));
    }
    queue_work(&dwc2_hub_wq, &hub_interrupt_rx.work);
  }
}


// Configure one boot-HID device at addr and publish one usb_device per
// boot-HID interface (class 03 / subclass 01 / protocol 01|02) that owns an
// interrupt-IN endpoint.  An interface's endpoint descriptors follow it until
// the next interface descriptor, so a candidate is committed once we know it
// carried a usable interrupt-IN endpoint.  Children are appended to
// usb_hid_child[], so a keyboard and a mouse on separate hub ports are both
// published (Linux binds a driver per interface of every device).  Returns
// the number of interfaces published for this device.
static int
dwc2_publish_hid(int addr, int mps, uint16 vid, uint16 pid)
{
  int cfg, total, off, first = usb_hid_child_count, current_interface = -1;
  struct usb_device *pending = 0;

  memset(ctrl_buf, 0, sizeof(ctrl_buf));
  if(control(addr, 0x80, USB_GET_DESCRIPTOR, USB_DT_CONFIG << 8, 0,
             ctrl_buf, 9) < 0 ||
     ctrl_buf[1] != USB_DT_CONFIG || ctrl_buf[5] == 0){
    printf("dwc2: HID configuration descriptor failed\n");
    return 0;
  }
  cfg = ctrl_buf[5];
  total = ctrl_buf[2] | ((uint16)ctrl_buf[3] << 8);
  if(total < 9 || total > (int)sizeof(ctrl_buf) ||
     control(addr, 0x80, USB_GET_DESCRIPTOR, USB_DT_CONFIG << 8, 0,
             ctrl_buf, total) < 0){
    printf("dwc2: HID full configuration descriptor failed\n");
    return 0;
  }
  for(off = 0; off + 2 <= total && ctrl_buf[off] >= 2;
      off += ctrl_buf[off]){
    uint8 dlen = ctrl_buf[off], dtype = ctrl_buf[off + 1];
    if(dtype == 4 && dlen >= 9){
      if(pending && pending->interrupt_in_ep != 0)
        usb_hid_child_count++;
      pending = 0;
      current_interface = ctrl_buf[off + 2];
      if(ctrl_buf[off + 5] == 3 && ctrl_buf[off + 6] == 1 &&
         (ctrl_buf[off + 7] == 1 || ctrl_buf[off + 7] == 2) &&
         usb_hid_child_count < DWC2_HID_CHILDREN){
        pending = &usb_hid_child[usb_hid_child_count];
        memset(pending, 0, sizeof(*pending));
        pending->dev.name = (char *)usb_hid_name[usb_hid_child_count];
        pending->dev.parent = usb_parent;
        pending->ops = &dwc2_usb_ops;
        pending->vendor = vid;
        pending->product = pid;
        pending->class = ctrl_buf[off + 5];
        pending->subclass = ctrl_buf[off + 6];
        pending->protocol = ctrl_buf[off + 7];
        pending->interface_number = current_interface;
        pending->address = addr;
        pending->ep0_max_packet = mps;
      }
    } else if(pending && current_interface == pending->interface_number &&
              dtype == 5 && dlen >= 7 && (ctrl_buf[off + 2] & 0x80) &&
              (ctrl_buf[off + 3] & 3) == EPTYPE_INTERRUPT &&
              pending->interrupt_in_ep == 0){
      pending->interrupt_in_ep = ctrl_buf[off + 2] & 0xf;
      pending->interrupt_in_max_packet =
        ctrl_buf[off + 4] | ((uint16)ctrl_buf[off + 5] << 8);
      pending->interrupt_in_interval = ctrl_buf[off + 6];
    }
  }
  if(pending && pending->interrupt_in_ep != 0)
    usb_hid_child_count++;
  if(usb_hid_child_count == first){
    printf("dwc2: no usable boot HID interface on %x:%x\n", vid, pid);
    return 0;
  }
  if(control(addr, 0x00, USB_SET_CONFIG, cfg, 0, ctrl_buf, 0) < 0){
    printf("dwc2: HID SET_CONFIG %d failed\n", cfg);
    usb_hid_child_count = first;
    return 0;
  }
  for(int i = first; i < usb_hid_child_count; i++){
    struct usb_device *child = &usb_hid_child[i];
    if(usb_device_register(child) < 0){
      printf("dwc2: cannot register HID intf %d on %x:%x\n",
             child->interface_number, vid, pid);
      for(int j = first; j < i; j++)
        usb_device_unregister(&usb_hid_child[j]);
      usb_hid_child_count = first;
      return 0;
    }
    printf("dwc2: HID boot %s intf %d (%x:%x addr %d) handed to usb bus\n",
           child->protocol == 2 ? "mouse" : "keyboard",
           child->interface_number, vid, pid, addr);
  }
  return usb_hid_child_count - first;
}

static void
dwc2_init(void)
{
  uint32 p, id;
  int cfg = -1, total, off, idx, root_class, nport, port = 0;
  int mt_found = 0, hid_found = 0;
  int selected_subclass = 0, selected_protocol = 0, selected_interface = 0;
  uint16 vid, pid;
  struct hid_selection nested_hid;

  usb_ready = 0;
  usb_address = 0;
  usb_hid_child_count = 0;
  ep0_mps = 8;
  usb_next_address = 8;
  dwc2_hub_ports = 0;
  dwc2_hub_bitmap = 0;
  dwc2_hub_irq_ep = 0;
  dwc2_hub_irq_mps = 0;
  dwc2_hub_irq_interval = 0;
  dwc2_hub_monitoring = 0;
  dwc2_hub_first_irq_logged = 0;
  dwc2_hub_first_retry_logged = 0;
  interrupt_rx_report_logged = 0;
  interrupt_rx_inflight = -1;
  interrupt_rx_rotate = 0;
  for(int i = 0; i < DWC2_INT_REQUESTS; i++){
    // Clear scheduling state but keep the work_struct/delayed_work that
    // dwc2_probe() initialized once for this controller instance.
    interrupt_rx[i].urb = 0;
    interrupt_rx[i].mps = 0;
    interrupt_rx[i].pending = 0;
    interrupt_rx[i].inflight = 0;
    interrupt_rx[i].complete_split = 0;
    interrupt_rx[i].csplit_retries = 0;
  }
  hub_interrupt_rx.active = 0;
  hub_interrupt_rx.urb = 0;
  memset(usb_route, 0, sizeof(usb_route));
  memset(usb_ep0_mps, 0, sizeof(usb_ep0_mps));
  usb_ep0_mps[0] = 8;
  memset(async_rx, 0, sizeof(async_rx));
  async_rx_active = -1;
  if(usb_firmware_power_on() < 0)
    printf("dwc2: firmware USB HCD power request failed\n");
  else
    printf("dwc2: firmware USB HCD power on\n");
  udelay(100000);
  mbox_vpu_watch("dwc2 power-on reply");
  id = rd(GSNPSID);
  if(KBDTRACE(1))
    printf("kbd1: dwc2_init: mailbox SET_POWER_STATE(USB HCD) done, "
           "GSNPSID=%x (OT2 core) @%p\n", id, (void *)DWC2_BASE);
  if((id >> 16) != 0x4f54){
    printf("dwc2: no DWC2 controller id=%x\n", id);
    return;
  }
  dwc2_phy_dump("before");
  dwc2_soc_dump("before");
  if(mbox_is_vpu_boot()){
    // dwc2 runs before rootdev reads cmdline.txt: load it now so that the
    // dwc2tdclk/usbplld/dwc2pmimg/dwc2lanrun switches are seen.
    static int early_cmdline;
    if(!early_cmdline++ && !rootdev_early_cmdline())
      printf("dwc2: cmdline.txt not readable yet; dwc2 switches default\n");
    dwc2_soc_match_firmware();
    usb_phy_mdio_init();
  }

  wr(GAHBCFG, 0);
  // Reset the core before selecting host mode.  Selecting FORCEHOST first is
  // unreliable on real DWC2: core soft-reset may discard the mode request.
  for(int i = 0; i < 100000; i++)
    if(rd(GRSTCTL) & GRSTCTL_AHBIDLE)
      break;
  wr(GRSTCTL, GRSTCTL_CSFTRST);
  for(int i = 0; i < 100000; i++)
    if((rd(GRSTCTL) & GRSTCTL_CSFTRST) == 0)
      break;
  for(int i = 0; i < 100000; i++)
    if(rd(GRSTCTL) & GRSTCTL_AHBIDLE)
      break;
  udelay(100000);
  mbox_vpu_watch("dwc2 core soft reset");

  uint32 gusbcfg = rd(GUSBCFG);
  gusbcfg &= ~GUSBCFG_FORCEDEV;
  gusbcfg |= GUSBCFG_FORCEHOST;
  // start.elf leaves bit 22 (TermSelDLPulse) set and high speed works there;
  // vpu-boot leaves it clear.  Match the firmware.
  gusbcfg |= GUSBCFG_TERMSELDLPULSE;
  wr(GUSBCFG, gusbcfg);
  for(int i = 0; i < 100; i++){
    if(rd(GINTSTS) & GINTSTS_CURMODE_HOST)
      break;
    udelay(10000);
  }
  if(!(rd(GINTSTS) & GINTSTS_CURMODE_HOST)){
    printf("dwc2: DWC2 failed to enter host mode gusbcfg=%x gintsts=%x\n",
           rd(GUSBCFG), rd(GINTSTS));
    return;
  }
  wr(HAINTMSK, 0);
  for(int channel = 0; channel < 8; channel++)
    wr(HCINTMSK(channel), 0);
  wr(GINTMSK, GINTSTS_HCHINT);
  wr(GINTSTS, 0xffffffff);
  wr(HCFG, 0);
  wr(GAHBCFG, GAHBCFG_DMA_EN | GAHBCFG_GLBL_INTR_EN);
  printf("dwc2: host-channel IRQ enabled\n");
  udelay(100000);
  mbox_vpu_watch("dwc2 host mode + IRQ enable");
  if(KBDTRACE(1))
    printf("kbd1: core soft reset (GRSTCTL.CSFTRST), GUSBCFG.FORCEHOST "
           "-> GINTSTS.CURMOD=host; GINTMSK=HCHINT, "
           "GAHBCFG=DMA_EN|GLBL_INTR_EN (IRQ %d)\n", DWC2_IRQ);

  // Power the root port before testing connect status.  On real Raspberry
  // Pi 3 hardware the LAN951x hub is behind this port and needs time after
  // DWC2 host-mode initialization before HPRT_CONNSTS becomes visible.
  p = rd(HPRT0) & ~HPRT_W1C;
  wr(HPRT0, p | HPRT_PWR);
  udelay(100000);
  for(int i = 0; i < 100; i++){
    p = rd(HPRT0);
    if(p & HPRT_CONNSTS)
      break;
    udelay(10000);
  }
  mbox_vpu_watch("dwc2 root port power");
  if(!(p & HPRT_CONNSTS)){
    printf("dwc2: DWC2 root port has no connection hprt=%x gintsts=%x\n",
           p, rd(GINTSTS));
    return;
  }
  printf("dwc2: root port connected before reset hprt=%x\n", p);
  // A/B switches (cmdline, loaded early under vpu-boot):
  //   dwc2rstms=N   root port reset hold time in ms (default 50)
  //   dwc2hsretry=N if the port comes up full speed, redo the reset up to
  //                 N times, 100 ms apart, logging HPRT each time
  int rst_ms = 50, hs_retry = 0;
  {
    char o[8];
    if(cmdline_get("dwc2rstms", o, sizeof(o)) && dwc2_num(o) > 0)
      rst_ms = dwc2_num(o);
    if(cmdline_get("dwc2hsretry", o, sizeof(o)) && dwc2_num(o) > 0)
      hs_retry = dwc2_num(o);
    if(rst_ms != 50 || hs_retry)
      printf("dwc2: port reset %d ms, full-speed retries %d\n", rst_ms,
             hs_retry);
  }
  for(int attempt = 0; ; attempt++){
    p = rd(HPRT0) & ~HPRT_W1C;
    wr(HPRT0, p | HPRT_PWR | HPRT_RST);
    // Sample the line state mid-reset: chirp K from a HS device shows as
    // HPRT bits 11:10 = 2 (K-state) while the reset is held.
    // HS device chirp K = D+ low, D- high = K state = bits 11:10 = 2
    uint32 mid = 0;
    for(int ms = 0; ms < rst_ms; ms++){
      udelay(1000);
      if(ms == 5)
        mid = rd(HPRT0);
    }
    p = rd(HPRT0) & ~HPRT_W1C;
    wr(HPRT0, (p | HPRT_PWR) & ~HPRT_RST);
    udelay(20000);
    uint32 h = rd(HPRT0);
    uint32 mid_ls = (mid >> 10) & 3;
    uint32 h_spd = (h >> 17) & 3;
    if(hs_retry || attempt)
      printf("dwc2: port reset #%d: hprt 5ms in=%x (LS=%s), after=%x (%s)\n",
             attempt + 1, mid,
             mid_ls == 0 ? "SE0" : mid_ls == 1 ? "J(FS)" : mid_ls == 2 ? "K(HS chirp)" : "SE1",
             h, h_spd == 0 ? "high" : h_spd == 1 ? "full" : "low");
    if(h_spd == 0 || attempt >= hs_retry || !(h & HPRT_CONNSTS))
      break;
    udelay(100000);
  }
  if(!(rd(HPRT0) & HPRT_ENA)){
    printf("dwc2: port reset failed hprt=%x\n", rd(HPRT0));
    return;
  }
  printf("dwc2: host hprt=%x hcfg=%x hfnum=%x (%s speed)\n",
         rd(HPRT0), rd(HCFG), rd(HFNUM),
         ((rd(HPRT0) >> 17) & 3) == 0 ? "high" :
         ((rd(HPRT0) >> 17) & 3) == 1 ? "full" : "low");
  dwc2_phy_dump("after port reset");
  if(KBDTRACE(1))
    printf("kbd1: root port HPRT0: PWR -> CONNSTS -> RST 50ms -> ENA, "
           "speed=%s\n", ((rd(HPRT0) >> 17) & 3) == 0 ? "high" :
           ((rd(HPRT0) >> 17) & 3) == 1 ? "full" : "low");

  memset(ctrl_buf, 0, sizeof(ctrl_buf));
  if(get_device_descriptor(0, ctrl_buf) < 0){
    printf("dwc2: GET device descriptor failed\n");
    return;
  }
  ep0_mps = ctrl_buf[7];
  root_class = ctrl_buf[4];
  vid = ctrl_buf[8] | ((uint16)ctrl_buf[9] << 8);
  pid = ctrl_buf[10] | ((uint16)ctrl_buf[11] << 8);
  printf("dwc2: root device class=%d vid=%x pid=%x configs=%d mps=%d\n",
         ctrl_buf[4], vid, pid, ctrl_buf[17], ep0_mps);
  if(control(0, 0x00, USB_SET_ADDRESS, 1, 0, ctrl_buf, 0) < 0){
    printf("dwc2: SET_ADDRESS failed\n");
    return;
  }
  udelay(5000);
  usb_address = 1;
  usb_ep0_mps[1] = ep0_mps;
  if(KBDTRACE(1))
    printf("kbd2: root device %x:%x class=%d: GET_DESCRIPTOR(8) -> "
           "bMaxPacketSize0=%d, GET_DESCRIPTOR(18), SET_ADDRESS 0 -> 1\n",
           vid, pid, root_class, ep0_mps);

  if(root_class == 9){
    // Configure the high-speed hub connected to the DWC2 root port.
    memset(ctrl_buf, 0, sizeof(ctrl_buf));
    if(control(1, 0x80, USB_GET_DESCRIPTOR, USB_DT_CONFIG << 8, 0,
               ctrl_buf, 9) < 0 || ctrl_buf[1] != USB_DT_CONFIG){
      printf("dwc2: hub configuration failed\n");
      return;
    }
    cfg = ctrl_buf[5];
    total = ctrl_buf[2] | ((uint16)ctrl_buf[3] << 8);
    if(total < 9 || total > (int)sizeof(ctrl_buf) || cfg == 0 ||
       control(1, 0x80, USB_GET_DESCRIPTOR, USB_DT_CONFIG << 8, 0,
               ctrl_buf, total) < 0){
      printf("dwc2: hub full configuration descriptor failed\n");
      return;
    }
    for(off = 0; off + 7 <= total && ctrl_buf[off] >= 2;
        off += ctrl_buf[off]){
      if(ctrl_buf[off + 1] == 5 && ctrl_buf[off] >= 7 &&
         (ctrl_buf[off + 2] & 0x80) &&
         (ctrl_buf[off + 3] & 3) == EPTYPE_INTERRUPT){
        dwc2_hub_irq_ep = ctrl_buf[off + 2] & 0xf;
        dwc2_hub_irq_mps = ctrl_buf[off + 4] |
                           ((uint16)ctrl_buf[off + 5] << 8);
        dwc2_hub_irq_interval = ctrl_buf[off + 6];
        break;
      }
    }
    if(dwc2_hub_irq_ep == 0 || dwc2_hub_irq_mps == 0 ||
       control(1, 0x00, USB_SET_CONFIG, cfg, 0, ctrl_buf, 0) < 0 ||
       control(1, 0xa0, USB_GET_DESCRIPTOR, USB_DT_HUB << 8, 0,
               ctrl_buf, 9) < 0){
      printf("dwc2: hub interrupt endpoint/configuration failed\n");
      return;
    }
    nport = ctrl_buf[2];
    dwc2_hub_ports = nport;
    printf("dwc2: hub interrupt-IN ep=%d mps=%d interval=%d ports=%d\n",
           dwc2_hub_irq_ep, dwc2_hub_irq_mps,
           dwc2_hub_irq_interval, dwc2_hub_ports);
    for(idx = 1; idx <= nport; idx++)
      control(1, 0x23, USB_REQ_SET_FEATURE, HUB_PORT_POWER, idx,
              ctrl_buf, 0);
    udelay(100000);
    if(KBDTRACE(1))
      printf("kbd2: hub addr 1: SET_CONFIGURATION %d, hub descriptor "
             "%d ports, status-change ep%d in (bInterval %d), "
             "PORT_POWER on all ports\n", cfg, nport, dwc2_hub_irq_ep,
             dwc2_hub_irq_interval);
    // Port numbering differs among LAN9512/LAN9514 board revisions.  Scan
    // every downstream port and identify devices by VID/PID; do not assume
    // that port 1 is always the permanently attached Ethernet function.
    for(idx = 1; idx <= nport; idx++){
      uint16 initial_status = 0;
      uint16 initial_change = 0;
      for(int connect_wait = 0; connect_wait < 50; connect_wait++){
        memset(ctrl_buf, 0, 4);
        if(control(1, 0xa3, USB_REQ_GET_STATUS, 0, idx,
                   ctrl_buf, 4) == 0){
          initial_status = ctrl_buf[0] | ((uint16)ctrl_buf[1] << 8);
          initial_change = ctrl_buf[2] | ((uint16)ctrl_buf[3] << 8);
          if(initial_status & HUB_PORT_CONNECTION)
            break;
        }
        udelay(10000);
      }
      if(initial_status == 0){
        printf("dwc2: hub port %d status read failed\n", idx);
        continue;
      }
      printf("dwc2: hub port %d status=%x change=%x\n", idx,
             initial_status, initial_change);
      if(!(initial_status & HUB_PORT_CONNECTION)){
        if(initial_change & 1)
          control(1, 0x23, USB_REQ_CLEAR_FEATURE,
                  HUB_C_PORT_CONNECTION, idx, ctrl_buf, 0);
        continue;
      }
      dwc2_hub_bitmap |= 1U << idx;
      port = idx;
      printf("dwc2: hub external port %d connected status=%x\n",
             port, initial_status);
      if(control(1, 0x23, USB_REQ_SET_FEATURE, HUB_PORT_RESET, port,
                 ctrl_buf, 0) < 0){
        printf("dwc2: hub port %d reset request failed\n", port);
        continue;
      }
      uint16 port_status = 0;
      for(int reset_wait = 0; reset_wait < 50; reset_wait++){
        udelay(10000);
        memset(ctrl_buf, 0, 4);
        if(control(1, 0xa3, USB_REQ_GET_STATUS, 0, port,
                   ctrl_buf, 4) < 0)
          continue;
        port_status = ctrl_buf[0] | ((uint16)ctrl_buf[1] << 8);
        if((port_status & HUB_PORT_RESET_STAT) == 0 &&
           (port_status & HUB_PORT_ENABLE))
          break;
      }
      printf("dwc2: hub port %d after-reset status=%x speed=%s\n",
             port, port_status,
             (port_status & HUB_PORT_HIGH_SPEED) ? "high" :
             (port_status & HUB_PORT_LOW_SPEED) ? "low" : "full");
      if((port_status & (HUB_PORT_CONNECTION | HUB_PORT_ENABLE)) !=
         (HUB_PORT_CONNECTION | HUB_PORT_ENABLE)){
        printf("dwc2: hub port %d did not enable after reset\n", port);
        continue;
      }
      control(1, 0x23, USB_REQ_CLEAR_FEATURE, HUB_C_PORT_CONNECTION, port,
              ctrl_buf, 0);
      control(1, 0x23, USB_REQ_CLEAR_FEATURE, HUB_C_PORT_RESET, port,
              ctrl_buf, 0);
      // Full/low-speed children of the LAN951x high-speed hub require DWC2
      // start-split/complete-split transactions.  Address zero is the
      // temporary route used during enumeration.
      usb_route[0].hub = 0;
      usb_route[0].port = 0;
      usb_route[0].low_speed = 0;
      if(!(port_status & HUB_PORT_HIGH_SPEED)){
        usb_route[0].hub = 1;
        usb_route[0].port = port;
        usb_route[0].low_speed =
          (port_status & HUB_PORT_LOW_SPEED) != 0;
      }
      memset(ctrl_buf, 0, sizeof(ctrl_buf));
      if(get_device_descriptor(0, ctrl_buf) < 0){
        printf("dwc2: hub port %d child descriptor failed\n", port);
        continue;
      }
      ep0_mps = ctrl_buf[7];
      root_class = ctrl_buf[4];
      vid = ctrl_buf[8] | ((uint16)ctrl_buf[9] << 8);
      pid = ctrl_buf[10] | ((uint16)ctrl_buf[11] << 8);
      usb_address = port + 1;
      if(control(0, 0x00, USB_SET_ADDRESS, usb_address, 0,
                 ctrl_buf, 0) < 0){
        printf("dwc2: hub port %d child SET_ADDRESS failed\n", port);
        continue;
      }
      udelay(5000);
      usb_ep0_mps[usb_address] = ep0_mps;
      usb_route[usb_address] = usb_route[0];
      printf("dwc2: hub port=%d child class=%d vid=%x pid=%x mps=%d\n",
             port, root_class, vid, pid, ep0_mps);
      if(KBDTRACE(1))
        printf("kbd3: hub port %d: PORT_RESET -> enabled %s speed; "
               "route %s; child %x:%x addr 0 -> %d\n", port,
               (port_status & HUB_PORT_HIGH_SPEED) ? "high" :
               (port_status & HUB_PORT_LOW_SPEED) ? "low" : "full",
               usb_route[usb_address].hub ?
                 "SPLIT via hub TT (HCSPLT)" : "direct",
               vid, pid, usb_address);
      if(root_class == 9){
        memset(&nested_hid, 0, sizeof(nested_hid));
        if(find_boot_input_below_hub(usb_address, 1, &nested_hid)){
          usb_address = nested_hid.address;
          ep0_mps = nested_hid.ep0_mps;
          vid = nested_hid.vid;
          pid = nested_hid.pid;
          root_class = 3;
          selected_subclass = 1;
          selected_protocol = nested_hid.protocol;
          selected_interface = nested_hid.interface_number;
          if(dwc2_publish_hid(usb_address, ep0_mps, vid, pid) > 0)
            hid_found = 1;
          continue;
        }
      }
      if(is_mt7601(vid, pid)){
        if(hid_found)
          continue;
        mt_found = 1;
        break;
      }
      // Most HID devices report class 0 in the device descriptor and put
      // class/subclass/protocol in their interface descriptor.
      memset(ctrl_buf, 0, sizeof(ctrl_buf));
      if(control(usb_address, 0x80, USB_GET_DESCRIPTOR,
                 USB_DT_CONFIG << 8, 0, ctrl_buf, 9) == 0){
        int probe_total = ctrl_buf[2] | ((uint16)ctrl_buf[3] << 8);
        if(probe_total >= 9 && probe_total <= (int)sizeof(ctrl_buf) &&
           control(usb_address, 0x80, USB_GET_DESCRIPTOR,
                   USB_DT_CONFIG << 8, 0, ctrl_buf, probe_total) == 0){
          for(int poff = 0; poff + 9 <= probe_total && ctrl_buf[poff] >= 2;
              poff += ctrl_buf[poff]){
            if(ctrl_buf[poff + 1] == 4 && ctrl_buf[poff] >= 9 &&
               ctrl_buf[poff + 5] == 3 && ctrl_buf[poff + 6] == 1 &&
               (ctrl_buf[poff + 7] == 1 || ctrl_buf[poff + 7] == 2)){
              root_class = 3;
              selected_subclass = 1;
              selected_protocol = ctrl_buf[poff + 7];
              selected_interface = ctrl_buf[poff + 2];
              if(dwc2_publish_hid(usb_address, ep0_mps, vid, pid) > 0)
                hid_found = 1;
              break;
            }
          }
        }
      }
    }
    if(hid_found){
      // Every boot-HID device on the hub's ports is now on the usb bus.
      dwc2_start_hub_monitor();
      return;
    }
    if(!mt_found && !hid_found){
      printf("dwc2: no supported USB child on external hub ports\n");
      dwc2_start_hub_monitor();
      return;
    }
  }

  memset(&usb_child, 0, sizeof(usb_child));
  usb_child.dev.name = "usb1";
  usb_child.dev.parent = usb_parent;
  usb_child.ops = &dwc2_usb_ops;
  usb_child.vendor = vid;
  usb_child.product = pid;
  usb_child.class = root_class;
  usb_child.subclass = selected_subclass;
  usb_child.protocol = selected_protocol;
  usb_child.interface_number = selected_interface;
  usb_child.address = usb_address;
  usb_child.ep0_max_packet = ep0_mps;

  // MT7601U is a vendor-specific USB device, not CDC Ethernet.  Complete
  // the standard USB enumeration before publishing it on usb_bus so that
  // mt7601u_probe() may issue vendor requests against a configured device.
  if(is_mt7601(vid, pid)){
    memset(ctrl_buf, 0, sizeof(ctrl_buf));
    if(control(usb_address, 0x80, USB_GET_DESCRIPTOR,
               USB_DT_CONFIG << 8, 0, ctrl_buf, 9) < 0 ||
       ctrl_buf[1] != USB_DT_CONFIG || ctrl_buf[5] == 0){
      printf("dwc2: MT7601U configuration descriptor failed\n");
      dwc2_start_hub_monitor();
      return;
    }
    cfg = ctrl_buf[5];
    total = ctrl_buf[2] | ((uint16)ctrl_buf[3] << 8);
    if(total < 9 || total > (int)sizeof(ctrl_buf) ||
       control(usb_address, 0x80, USB_GET_DESCRIPTOR,
               USB_DT_CONFIG << 8, 0, ctrl_buf, total) < 0){
      printf("dwc2: MT7601U full configuration descriptor failed\n");
      dwc2_start_hub_monitor();
      return;
    }
    for(off = 0; off + 7 <= total && ctrl_buf[off] >= 2;
        off += ctrl_buf[off]){
      uint8 addr;
      uint16 mps;
      if(ctrl_buf[off + 1] != 5 || ctrl_buf[off] < 7 ||
         (ctrl_buf[off + 3] & 3) != 2)
        continue;
      addr = ctrl_buf[off + 2];
      mps = ctrl_buf[off + 4] | ((uint16)ctrl_buf[off + 5] << 8);
      if(addr & 0x80){
        if(usb_child.bulk_in_ep == 0){
          usb_child.bulk_in_ep = addr & 0xf;
          usb_child.bulk_in_max_packet = mps;
        } else if(usb_child.bulk_in_ep2 == 0){
          usb_child.bulk_in_ep2 = addr & 0xf;
        }
      } else if(!(addr & 0x80) && usb_child.bulk_out_ep == 0){
        usb_child.bulk_out_ep = addr & 0xf;
        usb_child.bulk_out_max_packet = mps;
      }
    }
    if(usb_child.bulk_in_ep == 0 || usb_child.bulk_in_ep2 == 0 ||
       usb_child.bulk_out_ep == 0){
      printf("dwc2: MT7601U bulk endpoints missing\n");
      dwc2_start_hub_monitor();
      return;
    }
    if(control(usb_address, 0x00, USB_SET_CONFIG, cfg, 0,
               ctrl_buf, 0) < 0){
      printf("dwc2: MT7601U SET_CONFIG %d failed\n", cfg);
      dwc2_start_hub_monitor();
      return;
    }
  } else if(hid_found || root_class == 3){
    dwc2_publish_hid(usb_address, ep0_mps, vid, pid);
    dwc2_start_hub_monitor();
    return;
  }
  if(usb_device_register(&usb_child) < 0){
    printf("dwc2: cannot register USB child %x:%x\n", vid, pid);
    dwc2_start_hub_monitor();
    return;
  }
  usb_child_registered = 1;

  if(is_mt7601(vid, pid)){
    printf("dwc2: MT7601U configured; bulk-in=%d,%d/%d bulk-out=%d/%d\n",
           usb_child.bulk_in_ep, usb_child.bulk_in_ep2,
           usb_child.bulk_in_max_packet,
           usb_child.bulk_out_ep, usb_child.bulk_out_max_packet);
    printf("dwc2: MT7601U handed to usb bus\n");
    // Hub status uses a dedicated periodic channel.  A reported topology
    // change is deferred before any port control request is issued.
    dwc2_start_hub_monitor();
    return;
  }

  bulk_in_toggle = bulk_out_toggle = 0;
  rx_armed = 0;
  usb_ready = 1;
  if(usbnet_attach(&usb_child) < 0){
    usb_ready = 0;
    printf("usbnet: cannot register usb0\n");
    dwc2_start_hub_monitor();
    return;
  }
  dwc2_start_hub_monitor();
}

static int
dwc2_probe(struct device *dev)
{
  usb_parent = dev;
  initlock(&usb_lock, "usbnet");
  init_workqueue(&dwc2_periodic_wq, "dwc2_periodic_wq", 1);
  for(int i = 0; i < DWC2_INT_REQUESTS; i++){
    init_work(&interrupt_rx[i].work, dwc2_interrupt_urb_work);
    init_delayed_work(&interrupt_rx[i].retry_work,
                      dwc2_interrupt_retry_work);
  }
  init_workqueue(&dwc2_hub_wq, "dwc2_hub_wq", 1);
  init_work(&hub_interrupt_rx.work, dwc2_hub_urb_work);
  init_work(&dwc2_hub_event_work, dwc2_hub_event_worker);
  init_delayed_work(&dwc2_hub_retry_work, dwc2_hub_retry_worker);
  dwc2_hub_urb = usb_alloc_urb();
  if(dwc2_hub_urb == 0){
    printf("dwc2: cannot allocate hub interrupt URB\n");
    return -1;
  }
  dwc2_init();
  return 0;
}

static void
dwc2_remove(struct device *dev)
{
  (void)dev;
  dwc2_hub_monitoring = 0;
  acquire(&usb_lock);
  interrupt_rx_inflight = -1;
  for(int i = 0; i < DWC2_INT_REQUESTS; i++){
    interrupt_rx[i].inflight = 0;
    interrupt_rx[i].pending = 0;
  }
  wr(HAINTMSK, rd(HAINTMSK) & ~(1U << 6));
  release(&usb_lock);
  for(int i = 0; i < DWC2_INT_REQUESTS; i++){
    cancel_delayed_work_sync(&interrupt_rx[i].retry_work);
    cancel_work_sync(&interrupt_rx[i].work);
  }
  cancel_delayed_work_sync(&dwc2_hub_retry_work);
  cancel_work_sync(&dwc2_hub_event_work);
  if(dwc2_hub_urb){
    usb_free_urb(dwc2_hub_urb);
    dwc2_hub_urb = 0;
  }
  usbnet_detach();
  if(usb_child_registered){
    usb_device_unregister(&usb_child);
    usb_child_registered = 0;
  }
  for(int i = 0; i < usb_hid_child_count; i++)
    usb_device_unregister(&usb_hid_child[i]);
  usb_hid_child_count = 0;
  usb_ready = 0;
  wr(HAINTMSK, 0);
  wr(GINTMSK, 0);
  wr(GAHBCFG, rd(GAHBCFG) & ~GAHBCFG_GLBL_INTR_EN);
  dwc2_irq_pending = 0;
  memset(async_rx, 0, sizeof(async_rx));
  async_rx_active = -1;
  memset(&async_rx, 0, sizeof(async_rx));
  usb_parent = 0;
}

void
dwc2_driver_init(void)
{
  static struct device dev = {
    .name = "bcm2837-dwc2",
    .id = 0,
    .resource = {
      { V2P_WO(DWC2_BASE), V2P_WO(DWC2_BASE) + 0x17ffff,
        IORESOURCE_MEM, "DWC2 USB host" },
      { DWC2_IRQ, DWC2_IRQ, IORESOURCE_IRQ, "DWC2 host-channel IRQ" },
    },
    .nresource = 2,
  };
  static struct device_driver drv = {
    .name = "bcm2837-dwc2",
    .probe = dwc2_probe,
    .remove = dwc2_remove,
  };
  if(KBDTRACE(1))
    printf("kbd0: module dwc2 (order 4): platform device %s "
           "MMIO %p IRQ %d -> platform_driver_register -> dwc2_probe\n",
           dev.name, (void *)V2P_WO(DWC2_BASE), DWC2_IRQ);
  platform_device_register(&dev);
  platform_driver_register(&drv);
}

// Order 4: the host controller enumerates only once its class drivers
// are in the USB bus's driver list.
module_init_ord("dwc2", dwc2_driver_init, 4);
