#ifndef _UAPI_V3D_H
#define _UAPI_V3D_H

// xv6 V3D ioctls on /dev/dri/card0.  There is deliberately no ioctl that runs
// arbitrary user QPU code: like Linux drm/vc4, that needs a shader validator
// first, because the V3D can DMA to any physical address.

#define DRM_IOCTL_VC4_V3D_INFO      0x640AU
#define DRM_IOCTL_VC4_QPU_SELFTEST  0x640BU

struct drm_vc4_v3d_info {
  uint32 available;     // 1 when IDENT0 matched and the block is usable
  uint32 ident0;        // 'V','3','D' + tech version
  uint32 ident1;        // revision, slices, QPUs per slice, VPM size ...
  uint32 ident2;
  uint32 num_slices;
  uint32 qpus_per_slice;
  uint32 num_qpus;
  uint32 vpm_kb;
  uint32 vpmbase;       // VPM rows reserved for user programs (raw reg)
};

#define VC4_SELFTEST_QPUS 12
#define VC4_SELFTEST_ELEMS 16

struct drm_vc4_qpu_selftest {
  uint32 num_qpus;      // QPU programs launched
  uint32 completed;     // programs that signalled completion
  uint32 errors;        // words that did not match the expected value
  uint32 elapsed_us;    // launch to completion
  uint32 srqcs;         // V3D_SRQCS after the run
  uint32 dbqitc;        // host-interrupt flags raised by the programs
  uint32 out[VC4_SELFTEST_QPUS][VC4_SELFTEST_ELEMS];
};

#endif
