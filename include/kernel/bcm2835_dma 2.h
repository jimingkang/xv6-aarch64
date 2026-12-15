#ifndef XV6_BCM2835_DMA_H
#define XV6_BCM2835_DMA_H

#include <kernel/types.h>

// One BCM2835 DMA channel used as a 2D copy engine (memory to memory).
// The caller owns cache maintenance: clean the source to PoC before the
// copy; the destination must have no dirty lines in any cacheable alias.
struct dma_rect {
  uint64 dst_pa, src_pa;        // ARM physical address of the first byte
  uint32 dst_pitch, src_pitch;  // bytes between rows
  uint32 row_bytes, rows;
};

int  bcm2835_dma_available(void);
// Queue every rectangle as one control-block chain, run it and wait.
// Returns 0, or -1 if the engine is missing, busy or reported an error
// (the caller then copies with the CPU).
int  bcm2835_dma_copy(const struct dma_rect *r, int n);
// Debug: one 32-bit DMA write of `val` to VideoCore bus address `bus_dst`
// (e.g. 0x7e400054), polled for up to `ms` milliseconds without yielding.
// Returns 0 when the write completed, -1 on timeout or error; *cs and *dbg
// get the channel's CS and DEBUG registers seen at the end.  A write that
// never completes leaves only the DMA channel stuck (it is reset), not the
// CPU, so it can probe targets whose CPU stores hang.
int  bcm2835_dma_poke(uint32 bus_dst, uint32 val, int ms, uint32 *cs, uint32 *dbg);

// Synchronous stores of `n` consecutive 32-bit words to VideoCore bus
// address `bus_dst` through a second channel of their own (not the 2D
// blitter's), one control block, polled for at most ~2 ms with interrupts
// off -- callable from interrupt context and with spinlocks held.  For
// blocks the ARM cannot store to directly (the HVS under vpu-boot).  The
// words land in order; returns 0 when the transfer completed, -1 on timeout
// or error (channel reset) or when n is out of range (1..BCM2835_STORE_MAX).
#define BCM2835_STORE_MAX 256
int  bcm2835_dma_store_available(void);
int  bcm2835_dma_store(uint32 bus_dst, const uint32 *src, int n);

#endif
