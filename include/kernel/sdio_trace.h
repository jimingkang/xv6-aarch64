#ifndef XV6_SDIO_TRACE_H
#define XV6_SDIO_TRACE_H

// SDIO_TRACE: the on-board Wi-Fi SDIO path of the Raspberry Pi 3 (Arasan
// SDHCI host -> CMD52/CMD53 -> BCM43430/43455 F0/F1/F2 -> SDPCM/BCDC), told
// in the layers of doc/readme/rpi3/sdio-wifi-protocol.md:
//
//   make SDIO_TRACE=0   off (default)
//   make SDIO_TRACE=1   every MMC command issued by sdio.c, decoded:
//                         "sdio-cmd: CMD5 arg=... R4=... IORDY=. nfn=. ocr=..."
//                         "sdio-cmd: CMD52 W F1 0x1000a <- 0x80 R5 flags=.."
//                       and one line per SDPCM frame sent/received on F2:
//                         "sdio-pcm: TX seq=. ch=. len=. doff=."
//                         "sdio-pcm: RX seq=. ch=. len=. doff=. fc=. credit=."
//                       and, when a spurious card-interrupt storm masks the IRQ
//                       for a tick (sampled at 1, 2, 4, 8... times):
//                         "sdio-irq: spurious=. deferred=."
//   make SDIO_TRACE=2   + first 16 data bytes of every CMD53
//
// Firmware download issues thousands of CMD52/CMD53, so SDIO_TRACE_LIMIT
// (default 600) stops the per-command lines after that many; SDPCM lines are
// not limited.  Use SDIO_TRACE_LIMIT=0 for no limit.
#ifndef SDIO_TRACE
#define SDIO_TRACE 0
#endif
#ifndef SDIO_TRACE_LIMIT
#define SDIO_TRACE_LIMIT 600
#endif

#endif
