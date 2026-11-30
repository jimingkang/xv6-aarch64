# xv6 VPU stage-1: our own bootcode.bin for the BCM2837 Boot ROM.
#
#   make -C vpu-boot            -> bootcode.bin (+ bootcode.dis listing)
#
# The listing is produced by vc4dis.py from hermanhermitage's
# videocoreiv.arch table and is the check that every instruction encodes as
# intended.  Point VC4_ARCH at a checkout of that file, or let it be fetched.

PYTHON   ?= python3
VC4_ARCH ?= videocoreiv.arch
ARCH_URL  = https://raw.githubusercontent.com/hermanhermitage/videocoreiv/master/videocoreiv.arch

all: bootcode.bin bootcode.dis

bootcode.bin: stage1.py vpuasm.py
	$(PYTHON) -I stage1.py $@

$(VC4_ARCH):
	curl -sSfL -o $@ $(ARCH_URL)

bootcode.dis: bootcode.bin vc4dis.py $(VC4_ARCH)
	$(PYTHON) -I vc4dis.py $(VC4_ARCH) bootcode.bin 0x80000000 0x200 > $@

clean:
	rm -f bootcode.bin bootcode.dis

.PHONY: all clean
