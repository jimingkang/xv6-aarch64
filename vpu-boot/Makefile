# xv6 VPU stage-1: our own bootcode.bin for the BCM2837 Boot ROM.
#
#   make -C vpu-boot            -> bootcode.bin (+ bootcode.dis listing and
#                                  bootcode.lst: every instruction explained,
#                                  with the Python line that emitted it)
#   make -C vpu-boot doc        -> doc/bootcode.pdf (XeLaTeX)
#   make -C vpu-boot install    -> also copy bootcode.bin to the SD boot
#                                  partition (RPI3_BOOTFS); the first install
#                                  keeps the firmware's file as bootcode.bin.orig
#   make -C vpu-boot restore    -> put the firmware's bootcode.bin back
#   make -C vpu-boot install-tftp -> copy bootcode.bin (and, when the SD card
#                                  is mounted, bootcode.bin.orig) to the TFTP
#                                  directory; on the Pi run
#                                  "tftpclient <server> bootcode.bin"
#
# The listing is produced by vc4dis.py from hermanhermitage's
# videocoreiv.arch table and is the check that every instruction encodes as
# intended.  Point VC4_ARCH at a checkout of that file, or let it be fetched.

PYTHON   ?= python3
# UART: mini (default, VPU switched to the 19.2 MHz crystal), pl011, or
#       sweep (mini UART at every MU_BAUD 10..699 to measure the VPU clock)
#       probe (bit-banged 115200 on GPIO14, timed by the system timer;
#       measures the VPU clock against the mini UART)
UART     ?= mini
# DISPLAY=0: leave out the HDMI/HVS init (display_vpu.py)
DISPLAY  ?= 1
# HSM=pllc: HDMI state machine clock from PLLC_PER/4 (lk-overlay) instead of PLLD_PER
HSM      ?=
# DISP_STOP=hvs|pv2: leave the HVS channel / PV2+HDMI enable out (debug)
DISP_STOP ?=
# DVI=1: DVI output as before (no MODE_HDMI, no AVI InfoFrame)
DVI ?=
# MODE=vga: 640x480 instead of the default 1280x720 HDMI mode
MODE ?=
# DLIST=empty: HVS list with no plane (background only, no SDRAM fetch; debug)
DLIST    ?=
# ECTRL=1|se|pre: HVS DISPECTRL bit 31 cleared / start.elf's 0x71bf0000 /
#   cleared before and after DISPCTRL.ENABLE / fw: DISPECTRL and DISPCTRL
#   both as start.elf leaves them (see make nosecure)
ECTRL    ?=
RPI3_BOOTFS ?= /Volumes/bootfs
TFTPBOOT_DIR ?= /private/tftpboot
SUDO     ?= sudo
VC4_ARCH ?= videocoreiv.arch
ARCH_URL  = https://raw.githubusercontent.com/hermanhermitage/videocoreiv/master/videocoreiv.arch

all: bootcode.bin bootcode.dis bootcode.lst

bootcode.bin: stage1.py vpuasm.py FORCE
	VPU_DISPLAY=$(DISPLAY) VPU_HSM=$(HSM) VPU_DISP_STOP=$(DISP_STOP) VPU_DLIST=$(DLIST) VPU_DVI=$(DVI) VPU_MODE=$(MODE) VPU_ECTRL=$(ECTRL) $(PYTHON) -I stage1.py $@ $(UART)

$(VC4_ARCH):
	curl -sSfL -o $@ $(ARCH_URL)

bootcode.dis: bootcode.bin vc4dis.py $(VC4_ARCH)
	$(PYTHON) -I vc4dis.py $(VC4_ARCH) bootcode.bin 0x80000000 0x200 > $@

# stage1.py writes bootcode.map.json next to bootcode.bin
bootcode.lst: bootcode.bin vpulist.py vc4dis.py $(VC4_ARCH)
	$(PYTHON) -I vpulist.py $(VC4_ARCH) bootcode.bin bootcode.map.json > $@

# make nosecure -> out/bootcode-nosecure.bin (DISPECTRL bit 31 cleared) and
# out/bootcode-nosecure-se.bin (start.elf's 0x71bf0000).  With bit 31
# (SECURE_MODE) set, as the default bootcode.bin leaves it, every ARM store
# to the HVS stalls the CPU that issues it (board, ab82595), so these are
# the bootcodes for vpunative=1.  bootcode.bin itself is not touched.
nosecure: out/bootcode-nosecure.bin out/bootcode-nosecure-se.bin out/bootcode-nosecure-pre.bin \
          out/bootcode-nosecure-fw.bin

out/bootcode-nosecure.bin: stage1.py vpuasm.py display_vpu.py FORCE
	@mkdir -p out
	VPU_DISPLAY=$(DISPLAY) VPU_HSM=$(HSM) VPU_DLIST=$(DLIST) VPU_DVI=$(DVI) VPU_MODE=$(MODE) VPU_ECTRL=1 $(PYTHON) -I stage1.py $@ $(UART)

out/bootcode-nosecure-pre.bin: stage1.py vpuasm.py display_vpu.py FORCE
	@mkdir -p out
	VPU_DISPLAY=$(DISPLAY) VPU_HSM=$(HSM) VPU_DLIST=$(DLIST) VPU_DVI=$(DVI) VPU_MODE=$(MODE) VPU_ECTRL=pre $(PYTHON) -I stage1.py $@ $(UART)

out/bootcode-nosecure-fw.bin: stage1.py vpuasm.py display_vpu.py FORCE
	@mkdir -p out
	VPU_DISPLAY=$(DISPLAY) VPU_HSM=$(HSM) VPU_DLIST=$(DLIST) VPU_DVI=$(DVI) VPU_MODE=$(MODE) VPU_ECTRL=fw $(PYTHON) -I stage1.py $@ $(UART)

out/bootcode-nosecure-se.bin: stage1.py vpuasm.py display_vpu.py FORCE
	@mkdir -p out
	VPU_DISPLAY=$(DISPLAY) VPU_HSM=$(HSM) VPU_DLIST=$(DLIST) VPU_DVI=$(DVI) VPU_MODE=$(MODE) VPU_ECTRL=se $(PYTHON) -I stage1.py $@ $(UART)

# make bresp -> out/bootcode-bresp.bin (ECTRL=1) and out/bootcode-bresp-fw.bin
# (ECTRL=fw) with BRESP=1c: the bridgeStart loop clears ARM_CONTROL0 bits
# 0x1c instead of 0xc, so bit 4 is not left set when the ARM is released.
bresp: out/bootcode-bresp.bin out/bootcode-bresp-fw.bin

out/bootcode-bresp.bin: stage1.py vpuasm.py arm_vpu.py display_vpu.py FORCE
	@mkdir -p out
	VPU_DISPLAY=$(DISPLAY) VPU_HSM=$(HSM) VPU_DLIST=$(DLIST) VPU_DVI=$(DVI) VPU_MODE=$(MODE) VPU_ECTRL=1 VPU_BRESP=1c $(PYTHON) -I stage1.py $@ $(UART)

out/bootcode-bresp-fw.bin: stage1.py vpuasm.py arm_vpu.py display_vpu.py FORCE
	@mkdir -p out
	VPU_DISPLAY=$(DISPLAY) VPU_HSM=$(HSM) VPU_DLIST=$(DLIST) VPU_DVI=$(DVI) VPU_MODE=$(MODE) VPU_ECTRL=fw VPU_BRESP=1c $(PYTHON) -I stage1.py $@ $(UART)

install: bootcode.bin bootcode.dis bootcode.lst
	@test -d "$(RPI3_BOOTFS)" || { \
		echo "error: $(RPI3_BOOTFS) is not mounted" 1>&2; exit 1; }
	@if [ ! -e "$(RPI3_BOOTFS)/bootcode.bin.orig" ]; then \
		test -e "$(RPI3_BOOTFS)/bootcode.bin" || { \
			echo "error: no firmware bootcode.bin to back up" 1>&2; exit 1; }; \
		$(SUDO) cp -f "$(RPI3_BOOTFS)/bootcode.bin" "$(RPI3_BOOTFS)/bootcode.bin.orig"; \
		echo "backed up firmware bootcode.bin -> $(RPI3_BOOTFS)/bootcode.bin.orig"; \
	fi
	$(SUDO) cp -f bootcode.bin "$(RPI3_BOOTFS)/bootcode.bin"
	@cmp -s bootcode.bin "$(RPI3_BOOTFS)/bootcode.bin" || { \
		echo "error: copy to $(RPI3_BOOTFS) did not verify" 1>&2; exit 1; }
	@sync
	@echo "installed VPU stage-1 -> $(RPI3_BOOTFS)/bootcode.bin"

restore:
	@test -e "$(RPI3_BOOTFS)/bootcode.bin.orig" || { \
		echo "error: $(RPI3_BOOTFS)/bootcode.bin.orig not found" 1>&2; exit 1; }
	$(SUDO) cp -f "$(RPI3_BOOTFS)/bootcode.bin.orig" "$(RPI3_BOOTFS)/bootcode.bin"
	@sync
	@echo "restored firmware bootcode.bin in $(RPI3_BOOTFS)"

# Over WiFi from xv6: tftpclient <server> bootcode.bin           (ours)
#                    tftpclient <server> bootcode.bin.orig bootcode.bin
#                                                                 (official)
install-tftp: bootcode.bin bootcode.dis
	@test -d "$(TFTPBOOT_DIR)" || { \
		echo "error: TFTPBOOT_DIR $(TFTPBOOT_DIR) does not exist" 1>&2; exit 1; }
	$(SUDO) cp -f bootcode.bin "$(TFTPBOOT_DIR)/bootcode.bin"
	@cmp -s bootcode.bin "$(TFTPBOOT_DIR)/bootcode.bin" || { \
		echo "error: copy to $(TFTPBOOT_DIR) did not verify" 1>&2; exit 1; }
	@echo "installed VPU stage-1 -> $(TFTPBOOT_DIR)/bootcode.bin"
	@if [ -e "$(RPI3_BOOTFS)/bootcode.bin.orig" ]; then \
		$(SUDO) cp -f "$(RPI3_BOOTFS)/bootcode.bin.orig" "$(TFTPBOOT_DIR)/bootcode.bin.orig"; \
		echo "installed firmware bootcode -> $(TFTPBOOT_DIR)/bootcode.bin.orig"; \
	fi

# doc/bootcode.pdf: the disassembly explained with hardware diagrams (XeLaTeX
# with ctex/xeCJK; run twice for the contents and cross references)
XELATEX ?= xelatex
doc: doc/bootcode.pdf
doc/bootcode.pdf: doc/bootcode.tex
	cd doc && $(XELATEX) -interaction=nonstopmode -halt-on-error bootcode.tex >/dev/null && \
		$(XELATEX) -interaction=nonstopmode -halt-on-error bootcode.tex >/dev/null
	@echo "built $@"

clean:
	rm -f bootcode.bin bootcode.dis bootcode.lst bootcode.map.json

.PHONY: bresp all nosecure doc install install-tftp restore clean FORCE

FORCE:
