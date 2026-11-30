// BCM2837 BSC (Broadcom Serial Controller) I2C master, polled.
//
// Register layout and bits follow Linux drivers/i2c/busses/i2c-bcm2835.c.
// Only BSC0 is used today: on the Pi 3B+ the camera connector's I2C is BSC0
// routed to GPIO 44/45 with ALT1 (bcm283x-rpi-i2c0mux_0_44.dtsi).
//
// Transfers are short (camera registers are 3-byte writes and 2+1-byte
// reads), so the FIFO is polled with a timeout instead of using interrupts.

#include <kernel/types.h>
#include <kernel/param.h>
#include "memlayout.h"
#include "aarch64.h"
#include <kernel/spinlock.h>
#include <kernel/defs.h>
#include <kernel/mbox.h>
#include <kernel/i2c.h>
#include <kernel/device.h>
#include <kernel/module.h>

#define GPIO_BASE   (PERIPHERAL_BASE + 0x200000UL)
#define BSC0_BASE   (PERIPHERAL_BASE + 0x205000UL)
#define BSC1_BASE   (PERIPHERAL_BASE + 0x804000UL)

#define BSC_C     0x00
#define BSC_S     0x04
#define BSC_DLEN  0x08
#define BSC_A     0x0c
#define BSC_FIFO  0x10
#define BSC_DIV   0x14
#define BSC_DEL   0x18

#define C_READ   (1U << 0)
#define C_CLEAR  (1U << 4)          // bits 4 and 5 both clear the FIFO
#define C_ST     (1U << 7)
#define C_INTT   (1U << 9)
#define C_I2CEN  (1U << 15)

#define S_TA     (1U << 0)
#define S_DONE   (1U << 1)
#define S_TXW    (1U << 2)
#define S_TXD    (1U << 4)
#define S_RXD    (1U << 5)
#define S_ERR    (1U << 8)          // slave did not ACK
#define S_CLKT   (1U << 9)          // clock stretch timeout

#define I2C_HZ       100000U
#define FIFO_DEPTH   16
#define XFER_TIMEOUT_US 20000
#define ABORT_TIMEOUT_US 20000

static struct spinlock i2c_lock;
static int i2c_ready;
static uint32 last_status[2];
static uint32 i2c0_core_hz = 250000000U;

#define I2C_MAX_ADAPTERS 4
static struct i2c_adapter *i2c_adapters[I2C_MAX_ADAPTERS];

static int
i2c_bus_match(struct device *dev, struct device_driver *driver)
{
  struct i2c_driver *drv = (struct i2c_driver *)driver;
  struct i2c_client *client = (struct i2c_client *)dev;
  if(drv->id_table)
    for(const struct i2c_device_id *id = drv->id_table; id->name; id++)
      if(strncmp(client->name, id->name, I2C_NAME_SIZE) == 0)
        return 1;
  return strncmp(client->name, driver->name, I2C_NAME_SIZE) == 0;
}

static int
i2c_bus_probe(struct device *dev)
{
  struct i2c_driver *drv = (struct i2c_driver *)dev->driver;
  return drv && drv->probe ? drv->probe((struct i2c_client *)dev) : 0;
}

static void
i2c_bus_remove(struct device *dev)
{
  struct i2c_driver *drv = (struct i2c_driver *)dev->driver;
  if(drv && drv->remove)
    drv->remove((struct i2c_client *)dev);
}

static int
i2c_bus_modalias(struct device *dev, char *buf, int size)
{
  struct i2c_client *client = (struct i2c_client *)dev;
  char *prefix = "i2c:";
  int n = 0;
  while(*prefix && n < size - 1)
    buf[n++] = *prefix++;
  for(int i = 0; client->name[i] && n < size - 1; i++)
    buf[n++] = client->name[i];
  buf[n] = 0;
  return n;
}

static struct bus_type i2c_bus_type = {
  .name = "i2c",
  .match = i2c_bus_match,
  .probe = i2c_bus_probe,
  .remove = i2c_bus_remove,
  .modalias = i2c_bus_modalias,
};

int
i2c_add_adapter(struct i2c_adapter *adap)
{
  if(adap == 0 || adap->algo == 0 || adap->nr < 0 ||
     adap->nr >= I2C_MAX_ADAPTERS || i2c_adapters[adap->nr])
    return -1;
  adap->dev.name = adap->name;
  adap->dev.class = "i2c-adapter";
  adap->dev.driver_data = adap;
  i2c_adapters[adap->nr] = adap;
  adap->registered = 1;
  if(device_register(&adap->dev) < 0){
    i2c_adapters[adap->nr] = 0;
    adap->registered = 0;
    return -1;
  }
  return 0;
}

int
i2c_del_adapter(struct i2c_adapter *adap)
{
  if(adap == 0 || !adap->registered)
    return -1;
  for(int i = 0; i < DEVICE_MAX; i++){
    struct device *dev = device_at(i);
    if(dev == 0)
      break;
    if(dev->bus == &i2c_bus_type &&
       ((struct i2c_client *)dev)->adapter == adap)
      return -1;
  }
  if(device_unregister(&adap->dev) < 0)
    return -1;
  i2c_adapters[adap->nr] = 0;
  adap->registered = 0;
  return 0;
}

struct i2c_adapter *
i2c_get_adapter(int nr)
{
  return nr >= 0 && nr < I2C_MAX_ADAPTERS ? i2c_adapters[nr] : 0;
}

int
i2c_register_client(struct i2c_client *client, struct i2c_adapter *adap,
                    const char *name, uint16 addr)
{
  if(client == 0 || adap == 0 || !adap->registered || name == 0 ||
     addr > 0x7f || client->registered)
    return -1;
  safestrcpy(client->name, name, sizeof(client->name));
  client->adapter = adap;
  client->addr = addr;
  client->dev.name = client->name;
  client->dev.parent = &adap->dev;
  client->dev.bus = &i2c_bus_type;
  if(client->dev.class == 0)
    client->dev.class = "i2c-client";
  client->dev.driver_data = client;
  client->dev.driver = 0;
  // Probe may transfer immediately, so publish the client before the device
  // core attempts driver binding and roll it back if registration fails.
  client->registered = 1;
  if(device_register(&client->dev) < 0){
    client->registered = 0;
    client->adapter = 0;
    return -1;
  }
  return 0;
}

int
i2c_unregister_client(struct i2c_client *client)
{
  if(client == 0 || !client->registered)
    return -1;
  int r = device_unregister(&client->dev);
  if(r == 0){
    client->registered = 0;
    client->adapter = 0;
  }
  return r;
}

int
i2c_add_driver(struct i2c_driver *drv)
{
  if(drv == 0 || drv->driver.name == 0)
    return -1;
  drv->driver.bus = &i2c_bus_type;
  return driver_register(&drv->driver);
}

int
i2c_del_driver(struct i2c_driver *drv)
{
  return drv ? driver_unregister(&drv->driver) : -1;
}

int
i2c_client_write(struct i2c_client *client, const uint8 *buf, int len)
{
  return client && client->registered && client->adapter->algo->write ?
    client->adapter->algo->write(client->adapter, client->addr, buf, len) : -1;
}

int
i2c_client_read(struct i2c_client *client, uint8 *buf, int len)
{
  return client && client->registered && client->adapter->algo->read ?
    client->adapter->algo->read(client->adapter, client->addr, buf, len) : -1;
}

int
i2c_client_write_read(struct i2c_client *client, const uint8 *wbuf, int wlen,
                      uint8 *rbuf, int rlen)
{
  return client && client->registered && client->adapter->algo->write_read ?
    client->adapter->algo->write_read(client->adapter, client->addr, wbuf,
                                      wlen, rbuf, rlen) : -1;
}

static uint64
bsc_base(int bus)
{
  return bus == 1 ? BSC1_BASE : BSC0_BASE;
}

static inline uint32
rd(int bus, uint32 off)
{
  return *(volatile uint32 *)(bsc_base(bus) + off);
}

static inline void
wr(int bus, uint32 off, uint32 v)
{
  *(volatile uint32 *)(bsc_base(bus) + off) = v;
}

// Complete all preceding Device-memory writes before asking the BSC state
// machine to start.  Device-nGnRnE mappings already preserve ordering, but an
// explicit barrier also makes this assumption independent of the early page
// table attributes while the camera code is being brought up.
static inline void
bsc_order(void)
{
  asm volatile("dsb sy" ::: "memory");
}

static uint32
bsc0_program_rate(uint32 hz)
{
  uint32 div, fedl, redl;

  if(hz == 0)
    hz = I2C_HZ;
  div = (i2c0_core_hz + hz - 1) / hz;
  if(div & 1U)
    div++;                          // hardware ignores bit 0: round up
  if(div < 2)
    div = 2;
  if(div > 0xfffe)
    div = 0xfffe;
  fedl = div / 16;
  redl = div / 4;
  if(fedl == 0)
    fedl = 1;
  if(redl == 0)
    redl = 1;
  wr(0, BSC_DIV, div);
  wr(0, BSC_DEL, (fedl << 16) | redl);
  bsc_order();
  return i2c0_core_hz / div;
}

// Return the BSC state machine to idle.  Real BCM2837 needs its clocked state
// machine left enabled long enough to emit NACK+STOP.  If I2CEN is removed
// while TA is still set, TA can remain frozen at 1 (QEMU does not model this).
// First clear/abort with I2CEN retained, wait for idle, then leave the engine
// disabled and clear the sticky status bits like Linux i2c-bcm2835.
static void
bsc_abort(int bus)
{
  uint64 deadline = r_cntvct_el0() +
    (uint64)r_cntfrq_el0() * ABORT_TIMEOUT_US / 1000000;

  if(rd(bus, BSC_S) & S_TA)
    wr(bus, BSC_C, C_I2CEN | C_CLEAR);
  while((rd(bus, BSC_S) & S_TA) && r_cntvct_el0() < deadline)
    asm volatile("yield" ::: "memory");
  wr(bus, BSC_C, C_CLEAR);          // disabled, FIFO empty for next request
  wr(bus, BSC_S, S_CLKT | S_ERR | S_DONE);
}

// Software I2C disconnects the BSC from the pins immediately afterwards, so
// it must not wait for a wedged BSC TA state.  Force the engine off, clear its
// FIFO/status, order the MMIO writes, then take ownership through GPIO FSEL.
static void
bsc_force_off(int bus)
{
  wr(bus, BSC_C, C_CLEAR);
  wr(bus, BSC_S, S_CLKT | S_ERR | S_DONE);
  bsc_order();
}

static void
gpio_fsel(int pin, uint32 fn)
{
  volatile uint32 *fsel = (volatile uint32 *)(GPIO_BASE + (pin / 10) * 4);
  uint32 shift = (pin % 10) * 3;
  *fsel = (*fsel & ~(7U << shift)) | (fn << shift);
}

static uint32
gpio_get_fsel(int pin)
{
  volatile uint32 *fsel = (volatile uint32 *)(GPIO_BASE + (pin / 10) * 4);
  return (*fsel >> ((pin % 10) * 3)) & 7;
}

#define FSEL_INPUT 0
#define FSEL_OUTPUT 1
#define FSEL_ALT0  4
#define FSEL_ALT1  5

static void
i2c_lock_init_once(void)
{
  if(!i2c_ready){
    initlock(&i2c_lock, "i2c");
    i2c_ready = 1;
  }
}

static void
bb_delay(void)
{
  // Clone modules and long ribbon cables showed marginal ACK/data timing.
  // A 20 us half-cycle gives roughly 25 kHz and generous SCCB margin.
  uint64 end = r_cntvct_el0() + r_cntfrq_el0() / 50000; // about 20 us
  while(r_cntvct_el0() < end)
    asm volatile("yield" ::: "memory");
}

static int
gpio_level(int pin)
{
  volatile uint32 *lev = (volatile uint32 *)(GPIO_BASE + 0x34 +
                                             (pin / 32) * 4);
  return (*lev >> (pin % 32)) & 1;
}

// Open-drain GPIO: drive low by selecting output after setting its latch low;
// release high by selecting input and relying on the camera bus pull-up.
static void
bb_low(int pin)
{
  volatile uint32 *clr = (volatile uint32 *)(GPIO_BASE + 0x28 +
                                             (pin / 32) * 4);
  *clr = 1U << (pin % 32);
  gpio_fsel(pin, FSEL_OUTPUT);
  bb_delay();
}

static int
bb_release(int pin)
{
  uint64 deadline;

  gpio_fsel(pin, FSEL_INPUT);
  deadline = r_cntvct_el0() + r_cntfrq_el0() / 10000; // 100 us stretch
  while(!gpio_level(pin) && r_cntvct_el0() < deadline)
    asm volatile("yield" ::: "memory");
  bb_delay();
  return gpio_level(pin) ? 0 : -1;
}

static int
bb_start(void)
{
  if(bb_release(44) < 0 || bb_release(45) < 0)
    return -1;
  bb_low(44);                       // SDA falls while SCL is high
  bb_low(45);
  return 0;
}

static void
bb_stop(void)
{
  bb_low(44);
  if(bb_release(45) == 0)
    (void)bb_release(44);           // SDA rises while SCL is high
}

// Recover a target left in the middle of a byte by a failed BSC transaction.
// With SDA released, nine SCL pulses let any pending byte and ACK finish;
// STOP then returns every compliant I2C/SCCB target to its idle state.
static int
bb_recover_bus(void)
{
  gpio_fsel(44, FSEL_INPUT);
  gpio_fsel(45, FSEL_INPUT);
  bb_delay();

  // Do not clock an already-idle target before every transaction.  Recovery
  // clocks are required only when a target is holding SDA low because a
  // previous hardware-BSC request stopped part-way through a byte.
  if(!gpio_level(45) && bb_release(45) < 0)
    return -1;
  if(!gpio_level(44)){
    for(int i = 0; i < 9 && !gpio_level(44); i++){
      bb_low(45);
      if(bb_release(45) < 0)
        return -1;
    }
  }
  // A STOP also resets a target whose interrupted byte happened to leave SDA
  // high, a condition that cannot be distinguished electrically from idle.
  bb_stop();
  return gpio_level(44) && gpio_level(45) ? 0 : -1;
}

static int
bb_write_byte(uint8 byte)
{
  for(int bit = 7; bit >= 0; bit--){
    if(byte & (1U << bit)){
      if(bb_release(44) < 0)
        return -1;
    } else {
      bb_low(44);
    }
    if(bb_release(45) < 0)
      return -1;
    bb_low(45);
  }

  // ACK phase: release SDA without waiting for high, then sample while SCL
  // is high.  Low is ACK.
  gpio_fsel(44, FSEL_INPUT);
  bb_delay();
  if(bb_release(45) < 0)
    return -1;
  bb_delay();
  int ack = !gpio_level(44);
  bb_low(45);
  return ack ? 0 : -1;
}

static int
bb_read_byte(uint8 *byte, int ack)
{
  uint8 v = 0;

  gpio_fsel(44, FSEL_INPUT);
  for(int bit = 7; bit >= 0; bit--){
    if(bb_release(45) < 0)
      return -1;
    v |= gpio_level(44) << bit;
    bb_low(45);
  }
  // Master ACKs every byte except the final one, which is NACKed.
  if(ack)
    bb_low(44);
  else if(bb_release(44) < 0)
    return -1;
  if(bb_release(45) < 0)
    return -1;
  bb_low(45);
  gpio_fsel(44, FSEL_INPUT);
  *byte = v;
  return 0;
}

int
i2c0_bitbang_probe(uint8 addr)
{
  uint32 old_sda, old_scl;
  int ack = -1;

  if(!i2c_ready)
    return -2;
  acquire(&i2c_lock);
  bsc_force_off(0);
  old_sda = gpio_get_fsel(44);
  old_scl = gpio_get_fsel(45);

  // Bus idle, START: SDA falls while SCL is high.
  if(bb_release(44) < 0 || bb_release(45) < 0){
    ack = -2;
    goto out;
  }
  bb_low(44);
  bb_low(45);

  uint8 byte = addr << 1;           // address + write direction
  for(int bit = 7; bit >= 0; bit--){
    if(byte & (1U << bit)){
      if(bb_release(44) < 0){
        ack = -2;
        goto stop;
      }
    } else {
      bb_low(44);
    }
    if(bb_release(45) < 0){
      ack = -2;
      goto stop;
    }
    bb_low(45);
  }

  // Ninth clock: release SDA without waiting for it to rise.  The target is
  // supposed to hold SDA low for ACK, so bb_release() (which waits for high)
  // is deliberately wrong for this one phase and used to add a 100 us pause.
  gpio_fsel(44, FSEL_INPUT);
  bb_delay();
  if(bb_release(45) < 0){
    ack = -2;
    goto stop;
  }
  bb_delay();                       // sample near the middle of SCL high
  ack = gpio_level(44) ? -1 : 0;
  bb_low(45);

stop:
  // STOP: SDA rises while SCL is high.
  bb_low(44);
  if(bb_release(45) == 0)
    (void)bb_release(44);
out:
  gpio_fsel(44, old_sda);
  gpio_fsel(45, old_scl);
  release(&i2c_lock);
  return ack;
}

int
i2c0_bitbang_write_read(uint8 addr, const uint8 *wbuf, int wlen,
                        uint8 *rbuf, int rlen)
{
  uint32 old_sda, old_scl;
  int result = -1;

  if(!i2c_ready || wlen < 0 || rlen < 0 || (wlen && wbuf == 0) ||
     (rlen && rbuf == 0) || (wlen == 0 && rlen == 0))
    return -1;
  acquire(&i2c_lock);
  bsc_force_off(0);
  old_sda = gpio_get_fsel(44);
  old_scl = gpio_get_fsel(45);

  if(bb_recover_bus() < 0)
    goto out_stop;

  if(wlen){
    if(bb_start() < 0 || bb_write_byte(addr << 1) < 0)
      goto out_stop;
    for(int i = 0; i < wlen; i++)
      if(bb_write_byte(wbuf[i]) < 0)
        goto out_stop;
    bb_stop();                      // SCCB split write/read transaction
  }
  if(rlen){
    if(bb_start() < 0 || bb_write_byte((addr << 1) | 1) < 0)
      goto out_stop;
    for(int i = 0; i < rlen; i++)
      if(bb_read_byte(&rbuf[i], i + 1 < rlen) < 0)
        goto out_stop;
  }
  result = 0;
out_stop:
  bb_stop();
  gpio_fsel(44, old_sda);
  gpio_fsel(45, old_scl);
  release(&i2c_lock);
  return result;
}

// Generic open-drain bit-bang probe on any GPIO pair (no lock, boot only).
static void pb_low(int pin) {
  *(volatile uint32 *)(GPIO_BASE + 0x28 + (pin / 32) * 4) = 1U << (pin % 32);
  gpio_fsel(pin, FSEL_OUTPUT); bb_delay();
}
static int pb_rel(int pin) {
  uint64 dl;
  gpio_fsel(pin, FSEL_INPUT);
  dl = r_cntvct_el0() + r_cntfrq_el0() / 10000;
  while(!gpio_level(pin) && r_cntvct_el0() < dl)
    ;
  bb_delay();
  return gpio_level(pin) ? 0 : -1;
}
static int
pair_probe(int sda, int scl, uint8 addr)
{
  int ack = -2;
  if(pb_rel(sda) < 0 || pb_rel(scl) < 0)
    return -2;
  pb_low(sda); pb_low(scl);                       // START
  for(int bit = 7; bit >= 0; bit--){
    if(((addr << 1) >> bit) & 1){ if(pb_rel(sda) < 0) goto stop; }
    else pb_low(sda);
    if(pb_rel(scl) < 0) goto stop;
    pb_low(scl);
  }
  gpio_fsel(sda, FSEL_INPUT); bb_delay();         // ninth clock: ACK
  if(pb_rel(scl) < 0) goto stop;
  bb_delay();
  ack = gpio_level(sda) ? -1 : 0;
  pb_low(scl);
stop:
  pb_low(sda);
  if(pb_rel(scl) == 0)
    (void)pb_rel(sda);                            // STOP
  return ack;
}

static void
pair_scan(int sda, int scl)
{
  uint32 fs = gpio_get_fsel(sda), fc = gpio_get_fsel(scl);
  int n = 0;
  printf("i2c-scan: SDA=GPIO%d SCL=GPIO%d idle %d/%d, ACK at:", sda, scl,
         gpio_level(sda), gpio_level(scl));
  for(int addr = 0x03; addr <= 0x77; addr++){
    int r = pair_probe(sda, scl, addr);
    if(r == 0){ printf(" 0x%x", addr); n++; }
    if(r == -2){ printf(" (bus stuck at 0x%x)", addr); break; }
  }
  printf(n ? "\n" : " none\n");
  gpio_fsel(sda, fs);
  gpio_fsel(scl, fc);
}

// Boot diagnostic for the firmware GPIO expander (WL_ON, CAM_GPIO0...):
// print how GPIO0-53 are muxed when xv6 starts (as the boot firmware left
// them) and which 7-bit addresses ACK on the GPIO44/45 bus.  Run once under
// start.elf and once under vpu-boot to find the expander chip.
void
i2c0_scan(void)
{
  int n = 0;

  i2c_lock_init_once();
  printf("i2c-scan: GPFSEL0-5 =");
  for(int i = 0; i < 6; i++)
    printf(" %x", *(volatile uint32 *)(GPIO_BASE + i * 4));
  printf(" GPLEV0/1 = %x %x", *(volatile uint32 *)(GPIO_BASE + 0x34),
         *(volatile uint32 *)(GPIO_BASE + 0x38));
  // General-purpose clocks the firmware may route to GPIO42/43 (WiFi/BT
  // 32 kHz sleep clock) and the PWM clock (audio on GPIO40/41).
  {
    volatile uint32 *cm = (volatile uint32 *)(PERIPHERAL_BASE + 0x101000UL);
    printf("\ni2c-scan: CM_GP0 %x,%x", cm[0x70 / 4], cm[0x74 / 4]);
    printf(" GP1 %x,%x", cm[0x78 / 4], cm[0x7c / 4]);
    printf(" GP2 %x,%x", cm[0x80 / 4], cm[0x84 / 4]);
    printf(" PWM %x,%x", cm[0xa0 / 4], cm[0xa4 / 4]);
  }
  printf("\ni2c-scan: GPIO44/45 levels SDA=%d SCL=%d fsel=%d/%d, ACK at:",
         gpio_level(44), gpio_level(45), gpio_get_fsel(44), gpio_get_fsel(45));
  for(int addr = 0x03; addr <= 0x77; addr++)
    if(i2c0_bitbang_probe(addr) == 0){
      printf(" 0x%x", addr);
      n++;
    }
  printf(n ? "\n" : " none\n");
  // The expander is on an I2C bus "not directly controlled from the ARM"
  // (Linux raspberrypi-exp-gpio binding).  start.elf leaves GPIO47 as an
  // output and GPIO46 as an input: try that pair both ways round.
  pair_scan(46, 47);
  pair_scan(47, 46);
}

// Byte-level open-drain bit-bang on an arbitrary GPIO pair (boot only).
static int
pair_start(int sda, int scl)
{
  if(pb_rel(sda) < 0 || pb_rel(scl) < 0)
    return -1;
  pb_low(sda);
  pb_low(scl);
  return 0;
}
static void
pair_stop(int sda, int scl)
{
  pb_low(sda);
  if(pb_rel(scl) == 0)
    (void)pb_rel(sda);
}
static int
pair_wbyte(int sda, int scl, uint8 b)
{
  int ack;
  for(int bit = 7; bit >= 0; bit--){
    if((b >> bit) & 1){ if(pb_rel(sda) < 0) return -2; }
    else pb_low(sda);
    if(pb_rel(scl) < 0) return -2;
    pb_low(scl);
  }
  gpio_fsel(sda, FSEL_INPUT); bb_delay();
  if(pb_rel(scl) < 0) return -2;
  ack = gpio_level(sda) ? -1 : 0;
  pb_low(scl);
  return ack;
}
static int
pair_rbyte(int sda, int scl, int ack)
{
  int v = 0;
  gpio_fsel(sda, FSEL_INPUT);
  for(int bit = 7; bit >= 0; bit--){
    if(pb_rel(scl) < 0) return -2;
    v = (v << 1) | (gpio_level(sda) ? 1 : 0);
    pb_low(scl);
  }
  if(ack) pb_low(sda); else gpio_fsel(sda, FSEL_INPUT);
  bb_delay();
  if(pb_rel(scl) < 0) return -2;
  pb_low(scl);
  gpio_fsel(sda, FSEL_INPUT);
  return v;
}
// Register read: START addr+W reg, repeated START addr+R data, STOP.
static int
pair_rreg(int sda, int scl, uint8 addr, uint8 reg)
{
  int v = -1;
  if(pair_start(sda, scl) < 0) return -2;
  if(pair_wbyte(sda, scl, addr << 1) || pair_wbyte(sda, scl, reg))
    goto out;
  pb_rel(sda);                                   // repeated START
  if(pb_rel(scl) < 0) goto out;
  pb_low(sda); pb_low(scl);
  if(pair_wbyte(sda, scl, (addr << 1) | 1))
    goto out;
  v = pair_rbyte(sda, scl, 0);
out:
  pair_stop(sda, scl);
  return v;
}
static int
pair_wreg(int sda, int scl, uint8 addr, uint8 reg, uint8 val)
{
  int r = -1;
  if(pair_start(sda, scl) < 0) return -2;
  if(pair_wbyte(sda, scl, addr << 1) == 0 && pair_wbyte(sda, scl, reg) == 0 &&
     pair_wbyte(sda, scl, val) == 0)
    r = 0;
  pair_stop(sda, scl);
  return r;
}

#define FWEXP_SDA 46
#define FWEXP_SCL 47
#define FWEXP_ADDR 0x43
// FXL6408-style 8-bit expander registers (guess, verified by the ID read).
#define FXL_ID     0x01
#define FXL_DIR    0x03   // 1 = output
#define FXL_OUT    0x05
#define FXL_HIZ    0x07   // 1 = output high-Z
#define FXL_IN     0x0f
#define FWEXP_WL_ON (1U << 1)

static void
fwexp_dump(uint8 addr)
{
  printf("fwexp: 0x%x regs 00-1f:", addr);
  for(int r = 0; r < 0x20; r++){
    int v = pair_rreg(FWEXP_SDA, FWEXP_SCL, addr, r);
    if(v < 0) printf(" --");
    else printf(" %x", v);
  }
  printf("\n");
}

// Drive one line of the FXL6408 expander as an output (vpu-boot only: under
// start.elf the VideoCore owns this bus).  Level first, then the driver.
int
fwexp_set(int line, int value)
{
  uint32 fs, fc;
  uint8 m = 1U << line;
  int dir, out, hiz, r = -1;

  if(line < 0 || line > 7)
    return -1;
  i2c_lock_init_once();
  acquire(&i2c_lock);
  fs = gpio_get_fsel(FWEXP_SDA);
  fc = gpio_get_fsel(FWEXP_SCL);
  dir = pair_rreg(FWEXP_SDA, FWEXP_SCL, FWEXP_ADDR, FXL_DIR);
  out = pair_rreg(FWEXP_SDA, FWEXP_SCL, FWEXP_ADDR, FXL_OUT);
  hiz = pair_rreg(FWEXP_SDA, FWEXP_SCL, FWEXP_ADDR, FXL_HIZ);
  if(dir < 0 || out < 0 || hiz < 0)
    goto done;
  out = value ? (out | m) : (out & ~m);
  if(pair_wreg(FWEXP_SDA, FWEXP_SCL, FWEXP_ADDR, FXL_OUT, out) == 0 &&
     pair_wreg(FWEXP_SDA, FWEXP_SCL, FWEXP_ADDR, FXL_DIR, dir | m) == 0 &&
     pair_wreg(FWEXP_SDA, FWEXP_SCL, FWEXP_ADDR, FXL_HIZ, hiz & ~m) == 0)
    r = 0;
done:
  gpio_fsel(FWEXP_SDA, fs);
  gpio_fsel(FWEXP_SCL, fc);
  release(&i2c_lock);
  return r;
}

// Electrical level of one expander line: 0/1, or -1 if the chip does not answer.
int
fwexp_get(int line)
{
  uint32 fs, fc;
  int input;

  if(line < 0 || line > 7)
    return -1;
  i2c_lock_init_once();
  acquire(&i2c_lock);
  fs = gpio_get_fsel(FWEXP_SDA);
  fc = gpio_get_fsel(FWEXP_SCL);
  input = pair_rreg(FWEXP_SDA, FWEXP_SCL, FWEXP_ADDR, FXL_IN);
  gpio_fsel(FWEXP_SDA, fs);
  gpio_fsel(FWEXP_SCL, fc);
  release(&i2c_lock);
  return input < 0 ? -1 : (input >> line) & 1;
}

int
fwexp_get_output(int line)
{
  uint32 fs, fc;
  int output;

  if(line < 0 || line > 7)
    return -1;
  i2c_lock_init_once();
  acquire(&i2c_lock);
  fs = gpio_get_fsel(FWEXP_SDA);
  fc = gpio_get_fsel(FWEXP_SCL);
  output = pair_rreg(FWEXP_SDA, FWEXP_SCL, FWEXP_ADDR, FXL_OUT);
  gpio_fsel(FWEXP_SDA, fs);
  gpio_fsel(FWEXP_SCL, fc);
  release(&i2c_lock);
  return output < 0 ? -1 : (output >> line) & 1;
}

int
fwexp_get_config(int line, int *direction, int *high_z)
{
  uint32 fs, fc;
  int dir, hiz;

  if(line < 0 || line > 7)
    return -1;
  i2c_lock_init_once();
  acquire(&i2c_lock);
  fs = gpio_get_fsel(FWEXP_SDA);
  fc = gpio_get_fsel(FWEXP_SCL);
  dir = pair_rreg(FWEXP_SDA, FWEXP_SCL, FWEXP_ADDR, FXL_DIR);
  hiz = pair_rreg(FWEXP_SDA, FWEXP_SCL, FWEXP_ADDR, FXL_HIZ);
  gpio_fsel(FWEXP_SDA, fs);
  gpio_fsel(FWEXP_SCL, fc);
  release(&i2c_lock);
  if(dir < 0 || hiz < 0)
    return -1;
  if(direction)
    *direction = ((dir >> line) & 1) && !((hiz >> line) & 1);
  if(high_z)
    *high_z = (hiz >> line) & 1;
  return 0;
}

// Boot diagnostic before the Arasan SDIO host probes: dump the expander and,
// under vpu-boot, drive line 1 (WL_ON) high so the WiFi chip powers up.
void
fwexp_wifi_power(void)
{
  int id, dir, out, hiz;

  if(!mbox_is_vpu_boot()){
    printf("fwexp: start.elf owns the expander bus, not touched\n");
    return;
  }
  i2c_lock_init_once();
  acquire(&i2c_lock);
  fwexp_dump(0x1b);
  fwexp_dump(FWEXP_ADDR);
  id = pair_rreg(FWEXP_SDA, FWEXP_SCL, FWEXP_ADDR, FXL_ID);
  dir = pair_rreg(FWEXP_SDA, FWEXP_SCL, FWEXP_ADDR, FXL_DIR);
  out = pair_rreg(FWEXP_SDA, FWEXP_SCL, FWEXP_ADDR, FXL_OUT);
  hiz = pair_rreg(FWEXP_SDA, FWEXP_SCL, FWEXP_ADDR, FXL_HIZ);
  release(&i2c_lock);
  printf("fwexp: 0x43 id=%x dir=%x out=%x hiz=%x\n", id, dir, out, hiz);
  if(id < 0 || (id & 0xe0) != 0xa0){
    printf("fwexp: 0x43 is not an FXL6408 (id %x), WL_ON untouched\n", id);
    return;
  }
  // mmc-pwrseq-simple (Linux wifi_pwrseq, reset-gpios = expgpio 1 active
  // low): hold the chip in reset while the SDIO host is set up, then release
  // it.  vpu-boot raises WL_ON long before the Arasan pins and clock exist,
  // and the CYW43455 then sometimes ignores CMD5.
  if(fwexp_set(1, 0) < 0){
    printf("fwexp: WL_ON write failed\n");
    return;
  }
  {
    uint64 dl = r_cntvct_el0() + r_cntfrq_el0() / 50;   // 20 ms low
    while(r_cntvct_el0() < dl)
      ;
  }
  if(fwexp_set(1, 1) < 0){
    printf("fwexp: WL_ON write failed\n");
    return;
  }
  printf("fwexp: WL_ON pulsed low 20 ms, now high (was dir=%x out=%x hiz=%x)\n",
         dir, out, hiz);
  {
    uint64 dl = r_cntvct_el0() + r_cntfrq_el0() / 5;  // 200 ms power-up
    while(r_cntvct_el0() < dl)
      ;
  }
}

int
i2c0_init_camera_pins(void)
{
  uint32 core = mbox_get_clock_rate(MBOX_CLOCK_CORE);
  uint32 actual;

  i2c_lock_init_once();
  // BSC0 can also appear on GPIO 0/1 (ALT0, the HAT ID EEPROM).  Never
  // connect both pin pairs to the same controller.
  for(int pin = 0; pin <= 1; pin++)
    if(gpio_get_fsel(pin) == FSEL_ALT0)
      gpio_fsel(pin, FSEL_INPUT);
  gpio_fsel(44, FSEL_ALT1);         // SDA0
  gpio_fsel(45, FSEL_ALT1);         // SCL0

  if(core == 0)
    core = 250000000U;              // config.txt: core_freq=250
  i2c0_core_hz = core;
  // Match Linux i2c-bcm2835.  Firmware may leave non-default edge delays.
  actual = bsc0_program_rate(I2C_HZ);
  wr(0, BSC_C, C_I2CEN | C_CLEAR);
  wr(0, BSC_S, S_CLKT | S_ERR | S_DONE);
  printf("i2c0: GPIO44/45 ALT1, %d Hz (core %d), "
         "BCM2837 two-stage abort\n", actual, core);
  return 0;
}

uint32
i2c0_set_rate(uint32 hz)
{
  uint32 actual;

  if(!i2c_ready)
    return 0;
  acquire(&i2c_lock);
  bsc_abort(0);
  actual = bsc0_program_rate(hz);
  release(&i2c_lock);
  return actual;
}

// Wait for DONE; while waiting, feed (write) or drain (read) the FIFO.
static int
bsc_run(int bus, uint8 *rbuf, const uint8 *wbuf, int len)
{
  uint64 deadline = r_cntvct_el0() +
    (uint64)r_cntfrq_el0() * XFER_TIMEOUT_US / 1000000;
  int i = 0;
  uint32 s;

  for(;;){
    s = rd(bus, BSC_S);
    if(s & (S_ERR | S_CLKT))
      break;
    if(wbuf)
      while(i < len && (rd(bus, BSC_S) & S_TXD))
        wr(bus, BSC_FIFO, wbuf[i++]);
    if(rbuf)
      while(i < len && (rd(bus, BSC_S) & S_RXD))
        rbuf[i++] = rd(bus, BSC_FIFO);
    if(s & S_DONE)
      break;
    if(r_cntvct_el0() >= deadline){
      s |= S_CLKT;
      break;
    }
  }
  if(rbuf)                          // bytes that arrived with DONE
    while(i < len && (rd(bus, BSC_S) & S_RXD))
      rbuf[i++] = rd(bus, BSC_FIFO);
  last_status[bus == 1 ? 1 : 0] = s;
  bsc_abort(bus);
  if(s & (S_ERR | S_CLKT))
    return -1;
  return i == len ? 0 : -1;
}

int
i2c_write(int bus, uint8 addr, const uint8 *buf, int len)
{
  int r, n;

  if(!i2c_ready || len <= 0 || len > 0xffff)
    return -1;
  acquire(&i2c_lock);
  bsc_abort(bus);
  wr(bus, BSC_A, addr);
  wr(bus, BSC_DLEN, len);
  n = len < FIFO_DEPTH ? len : FIFO_DEPTH;
  for(int i = 0; i < n; i++)        // prime the FIFO before START
    wr(bus, BSC_FIFO, buf[i]);
  bsc_order();
  wr(bus, BSC_C, C_I2CEN | C_ST);
  r = bsc_run(bus, 0, buf + n, len - n) ;
  release(&i2c_lock);
  return r;
}

int
i2c_read(int bus, uint8 addr, uint8 *buf, int len)
{
  int r;

  if(!i2c_ready || len <= 0 || len > 0xffff)
    return -1;
  acquire(&i2c_lock);
  bsc_abort(bus);
  wr(bus, BSC_A, addr);
  wr(bus, BSC_DLEN, len);
  bsc_order();
  wr(bus, BSC_C, C_I2CEN | C_ST | C_READ);
  r = bsc_run(bus, buf, 0, len);
  release(&i2c_lock);
  return r;
}

// Combined write/read with a repeated START.  The BCM2835 BSC has a state
// machine quirk: to generate Sr reliably the write FIFO must not be prefilled.
// Linux i2c-bcm2835 therefore starts an empty write, waits for TXW, fills the
// FIFO, and programs the final read immediately after the last write byte.
int
i2c_write_read(int bus, uint8 addr, const uint8 *wbuf, int wlen,
               uint8 *rbuf, int rlen)
{
  uint64 deadline;
  uint32 s = 0;
  int wi = 0, ri = 0, reading = 0, result = -1;

  if(!i2c_ready || wbuf == 0 || rbuf == 0 || wlen <= 0 || rlen <= 0 ||
     wlen > 0xffff || rlen > 0xffff)
    return -1;

  acquire(&i2c_lock);
  bsc_abort(bus);
  wr(bus, BSC_A, addr);
  wr(bus, BSC_DLEN, wlen);
  // INTT makes TXW usable as the hand-off point.  We poll the status bit;
  // no CPU interrupt is enabled by this driver.
  bsc_order();
  wr(bus, BSC_C, C_I2CEN | C_ST | C_INTT);

  deadline = r_cntvct_el0() +
    (uint64)r_cntfrq_el0() * XFER_TIMEOUT_US / 1000000;
  for(;;){
    s = rd(bus, BSC_S);
    if(s & (S_ERR | S_CLKT))
      break;

    if(!reading){
      if(s & S_TXW){
        while(wi < wlen && (rd(bus, BSC_S) & S_TXD))
          wr(bus, BSC_FIFO, wbuf[wi++]);
        if(wi == wlen){
          // Switch to the final read while TA is still set: this creates Sr
          // rather than allowing the controller to emit STOP.
          wr(bus, BSC_A, addr);
          wr(bus, BSC_DLEN, rlen);
          bsc_order();
          wr(bus, BSC_C, C_I2CEN | C_ST | C_READ);
          reading = 1;
        }
      }
      if((s & S_DONE) && !reading)
        break;
    } else {
      while(ri < rlen && (rd(bus, BSC_S) & S_RXD))
        rbuf[ri++] = rd(bus, BSC_FIFO);
      if(s & S_DONE){
        while(ri < rlen && (rd(bus, BSC_S) & S_RXD))
          rbuf[ri++] = rd(bus, BSC_FIFO);
        if(ri == rlen)
          result = 0;
        break;
      }
    }

    if(r_cntvct_el0() >= deadline){
      s |= S_CLKT;
      break;
    }
  }

  last_status[bus == 1 ? 1 : 0] = s;
  bsc_abort(bus);
  release(&i2c_lock);
  return result;
}

uint32
i2c_last_status(int bus)
{
  return last_status[bus == 1 ? 1 : 0];
}

void
i2c0_diagnostics(uint32 *status, uint32 *divider, uint32 *pins,
                 uint32 *levels)
{
  if(status)
    *status = rd(0, BSC_S);
  if(divider)
    *divider = rd(0, BSC_DIV);
  if(pins)
    *pins = gpio_get_fsel(44) | (gpio_get_fsel(45) << 4);
  if(levels){
    // GPIO44/45 are bits 12/13 in GPLEV1 (GPIO_BASE + 0x38).
    uint32 lev1 = *(volatile uint32 *)(GPIO_BASE + 0x38);
    *levels = (lev1 >> 12) & 3U;
  }
}

static int
bcm2837_i2c_write(struct i2c_adapter *adap, uint8 addr,
                  const uint8 *buf, int len)
{
  return i2c_write(adap->nr, addr, buf, len);
}

static int
bcm2837_i2c_read(struct i2c_adapter *adap, uint8 addr, uint8 *buf, int len)
{
  return i2c_read(adap->nr, addr, buf, len);
}

static int
bcm2837_i2c_write_read(struct i2c_adapter *adap, uint8 addr,
                       const uint8 *wbuf, int wlen, uint8 *rbuf, int rlen)
{
  return i2c_write_read(adap->nr, addr, wbuf, wlen, rbuf, rlen);
}

static const struct i2c_algorithm bcm2837_i2c_algorithm = {
  .write = bcm2837_i2c_write,
  .read = bcm2837_i2c_read,
  .write_read = bcm2837_i2c_write_read,
};

static struct i2c_adapter bcm2837_i2c0 = {
  .name = "i2c-0",
  .nr = 0,
  .algo = &bcm2837_i2c_algorithm,
};

static void
i2c_core_init(void)
{
  memset(i2c_adapters, 0, sizeof(i2c_adapters));
  if(bus_register(&i2c_bus_type) < 0 || i2c_add_adapter(&bcm2837_i2c0) < 0)
    panic("i2c core");
}

subsys_initcall("i2c-core", i2c_core_init);
