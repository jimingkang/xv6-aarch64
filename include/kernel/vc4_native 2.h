#ifndef XV6_VC4_NATIVE_H
#define XV6_VC4_NATIVE_H

#include <kernel/types.h>
#include <kernel/bcm2708_fb.h>

// Native BCM2837 display backend.  The firmware is used only to establish the
// HDMI link/mode; scanout memory, HVS display lists, Pixel Valve 2 and vblank
// delivery are owned by this driver after vc4_native_kms_init() succeeds.
// Let the next vc4_native_kms_init() take over under the xv6 vpu-boot too
// (cmdline vpunative=1); by default it refuses there (6095c2a).  ectrl:
// HVS DISPECTRL fix before the first list store (0 none, 1 clear bit 31,
// 2 start.elf's 0x71bf0000), cmdline vpuectrl=, default 1.
void vc4_native_allow_vpu_boot(int ectrl);
int vc4_native_kms_init(const struct bcm2708_fb_info *firmware_mode,
                        struct bcm2708_fb_info *scanout);
int vc4_native_page_flip(uint32 slot, uint64 *sequence);
int vc4_native_wait_vblank(uint64 *sequence);
int vc4_native_is_active(void);
uint64 vc4_native_buffer_pa(uint32 slot);
// Scanout size once active (PV2's active area); -1 when not active.
int vc4_native_mode(uint32 *width, uint32 *height);
// vc4 KMS (vc4_firmware_kms.c): attempt the native takeover now, once,
// unless the command line says vc4native=0.  Called on the first DRM or
// fbdev client, after cmdline.txt has been read.
void vc4_kms_try_native(void);
// Cursor plane (a second HVS plane in both display lists).
int vc4_native_cursor_set(const uint32 *argb, uint32 w, uint32 h);
int vc4_native_cursor_move(int x, int y, int visible);
// Overlay plane (between the primary and the cursor; pixels COLORREF
// 0x00BBGGRR), only when the display lists are ours alone.
int vc4_native_overlay_buffer(uint32 w, uint32 h, uint32 **kva);
int vc4_native_overlay_set(int idx, uint32 w, uint32 h, int x, int y,
                           int visible, int commit);
void vc4_native_irq(void);

#endif
