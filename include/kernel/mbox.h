#ifndef XV6_MBOX_H
#define XV6_MBOX_H

// VideoCore firmware property mailbox (channel 8), shared by drivers.

#define MBOX_TAG_GET_FIRMWARE_REV  0x00000001U
#define MBOX_TAG_GET_CLOCK_RATE    0x00030002U
#define MBOX_TAG_GET_GPIO_STATE    0x00030041U
#define MBOX_TAG_GET_GPIO_CONFIG   0x00030043U
#define MBOX_TAG_SET_ENABLE_QPU    0x00030012U
#define MBOX_TAG_SET_DOMAIN_STATE  0x00038030U
#define MBOX_TAG_SET_GPIO_STATE    0x00038041U
#define MBOX_TAG_SET_GPIO_CONFIG   0x00038043U
#define MBOX_TAG_ALLOCATE_BUFFER   0x00040001U
#define MBOX_TAG_GET_PITCH         0x00040008U
#define MBOX_TAG_SET_PHYS_WH       0x00048003U
#define MBOX_TAG_SET_VIRT_WH       0x00048004U
#define MBOX_TAG_SET_DEPTH         0x00048005U
#define MBOX_TAG_SET_PIXEL_ORDER   0x00048006U
#define MBOX_TAG_SET_VIRT_OFFSET   0x00048009U
#define MBOX_TAG_WAIT_FOR_VSYNC    0x0004800eU

#define MBOX_CLOCK_CORE  4U          // VPU core clock: also clocks BSC (I2C)

// Firmware power domains: Linux RPI_POWER_DOMAIN_* + 1 (raspberrypi-power.c).
#define MBOX_DOMAIN_V3D      11U   // RPI_POWER_DOMAIN_V3D (10) + 1
#define MBOX_DOMAIN_UNICAM1  14U

// GPIO expander lines driven by the firmware are numbered from 128.
#define MBOX_EXPGPIO(n)      (128U + (n))

// Outcome of the most recent mbox_property(), for diagnostics.
#define MBOX_OK            0
#define MBOX_ERR_TIMEOUT   1   // firmware never answered
#define MBOX_ERR_REQUEST   2   // whole message rejected (status != 0x80000000)
#define MBOX_ERR_TAG       3   // tag response bit was not set; diagnostic only
                               // when the whole property message succeeded
#define MBOX_ERR_STATUS    4   // tag handled but its first word says error

struct mbox_result {
  int err;                     // MBOX_OK or MBOX_ERR_*
  uint32 status;               // message word 1
  uint32 tag_resp;             // tag word 2: 0x80000000 | response length
  uint32 value0;               // first value word of the response
  uint stale;                  // stale/foreign replies discarded so far
};

extern uint64 mbox_calls, mbox_display_calls;   // diagnostics (vc4-native)
extern uint32 mbox_last_display_tag;
int    mbox_property(uint32 tag, uint32 *value, int value_bytes);
int    mbox_property_list(uint32 *tags, int words);
void   mbox_last_result(struct mbox_result *r);
char  *mbox_strerror(int err);
void   mbox_vpu_watch(const char *after);   // vpu-boot stage-1 diagnostics
uint32 mbox_get_firmware_rev(void);
uint32 mbox_get_clock_rate(uint32 clock_id);
int    mbox_set_domain(uint32 domain, int on);
// diag, if not 0, receives the outcome of SET_GPIO_CONFIG and SET_GPIO_STATE.
int    mbox_set_expgpio(uint32 gpio, int value, struct mbox_result diag[2]);
// Read an expander output level.  Returns 0 on success and stores 0/1 in value.
int    mbox_get_expgpio(uint32 gpio, int *value);
int    mbox_get_expgpio_config(uint32 gpio, int *direction, int *polarity);

// 1 when booted by vpu-boot (our bootcode.bin), 0 under start.elf.
int mbox_is_vpu_boot(void);

#endif
