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

#endif
