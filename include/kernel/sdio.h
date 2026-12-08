#ifndef XV6_SDIO_H
#define XV6_SDIO_H

#include <kernel/device.h>
#include <kernel/spinlock.h>
#include <kernel/sleeplock.h>

#define MMC_MAX_HOSTS       2
#define SDIO_MAX_FUNCS      7
#define SDIO_ANY_ID         0xffff

#define SDIO_VENDOR_BROADCOM       0x02d0
#define SDIO_DEVICE_BCM43430       0xa9a6
#define SDIO_DEVICE_BCM43455       0xa9bf

#define MMC_RSP_NONE        0
#define MMC_RSP_R1          1
#define MMC_RSP_R4          4
#define MMC_RSP_R5          5
#define MMC_RSP_R6          6

#define MMC_DATA_READ       1
#define MMC_DATA_WRITE      2

struct mmc_host;
struct sdio_card;

struct mmc_command {
  uint32 opcode;
  uint32 arg;
  uint32 response[4];
  int response_type;
};

struct mmc_data {
  void *buffer;
  uint32 block_size;
  uint32 blocks;
  int flags;
};

struct mmc_request {
  struct mmc_command cmd;
  struct mmc_data *data;
};

struct mmc_host_ops {
  int (*request)(struct mmc_host *host, struct mmc_request *mrq);
  int (*set_clock)(struct mmc_host *host, uint32 hz);
  int (*set_bus_width)(struct mmc_host *host, int width);
};

// SDIO bus clocks (Hz).  SD default speed is 25 MHz; high speed (CCCR 0x13
// EHS) is 50 MHz.  The Pi 3 Wi-Fi bus is 3.3 V only, so UHS-I (SDR50/SDR104,
// 1.8 V signalling) is out of reach and 50 MHz is the ceiling.
#define SDIO_CLOCK_DEFAULT  25000000U
#define SDIO_CLOCK_HS       50000000U

// Build switches (Makefile: SDIO_HS=, ARASAN_DMA=, BRCMF_RXGLOM=):
//   SDIO_HS       1: switch to 50 MHz high speed when the card has SHS and a
//                    CMD53 read-back at 50 MHz matches the one at 25 MHz.
//   ARASAN_DMA    1: move CMD53 data with the BCM2835 system DMA engine
//                    (DREQ 11) instead of CPU reads of EMMC_DATA.  The
//                    BCM2837 Arasan has no usable SDMA/ADMA2.  Default off:
//                    not yet tested on hardware.
//   BRCMF_RXGLOM  1: ask the firmware for RX superframes (bus:rxglom) and
//                    read each with one CMD53.  Default off: not yet tested.
#ifndef SDIO_HS
#define SDIO_HS 1
#endif
#ifndef ARASAN_DMA
#define ARASAN_DMA 0
#endif
#ifndef BRCMF_RXGLOM
#define BRCMF_RXGLOM 0
#endif

struct mmc_host {
  struct device dev;
  struct sleeplock request_lock; // one command/data transaction at a time
  char *name;
  struct device *parent;
  const struct mmc_host_ops *ops;
  void *private;
  uint32 ocr;
  uint16 rca;
  int registered;
  int max_blocks;        // blocks per data request (1 = single block only)
  uint32 max_hz;         // fastest clock the host supports, 0 = 25 MHz
  uint32 clock;          // current bus clock
  struct sdio_card *card;
  int function_count;
  struct sdio_func *functions[SDIO_MAX_FUNCS];
};

struct sdio_card {
  struct device dev;
  struct mmc_host *host;
  uint32 ocr;
  uint16 rca;
  uint8 caps;            // CCCR 0x08 card capability (bit1 SMB = multi-block)
  int high_speed;        // CCCR 0x13 EHS set and bus clock raised to 50 MHz
};

struct sdio_func {
  struct device dev;
  struct mmc_host *host;
  uint16 vendor;
  uint16 device;
  uint8 function;
  uint8 class;
  uint16 block_size;     // FBR I/O block size actually programmed
  uint16 max_byte;       // longest byte-mode CMD53 (<= 512)
  int block_mode;        // sdio_rw() may use block-mode CMD53
  uint32 cis;
  struct sdio_card *card;
};

struct sdio_device_id {
  uint16 vendor;
  uint16 device;
  uint8 function;
};

struct sdio_driver {
  struct device_driver driver;
  const struct sdio_device_id *id_table;
  int (*probe)(struct sdio_func *func);
  void (*remove)(struct sdio_func *func);
};

extern struct bus_type sdio_bus;

void sdio_bus_init(void);
int sdio_bus_exit(void);
int mmc_add_host(struct mmc_host *host);
int mmc_remove_host(struct mmc_host *host);
int sdio_scan_host(struct mmc_host *host);
int sdio_register_driver(struct sdio_driver *driver);
int sdio_unregister_driver(struct sdio_driver *driver);
int sdio_cmd52(struct sdio_func *func, int write, uint32 addr, uint8 *value);
int sdio_cmd53(struct sdio_func *func, int write, uint32 addr,
               int increment, void *buffer, int len);
int sdio_cmd53_blocks(struct sdio_func *func, int write, uint32 addr,
                      int increment, void *buffer, int blocks);
int sdio_rw(struct sdio_func *func, int write, uint32 addr, int increment,
            void *buffer, int len);
int sdio_set_block_size(struct sdio_func *func, uint16 size);
int sdio_enable_func(struct sdio_func *func);
int sdio_claim_irq(struct sdio_func *func);
int sdio_int_pending(struct sdio_func *func, uint8 *pending);
void sdio_release_irq(struct sdio_func *func);

#endif
