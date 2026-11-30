#ifndef XV6_V3D_H
#define XV6_V3D_H

// ARM-side driver for the VideoCore IV V3D block (QPUs) on BCM2837.
// The firmware is used only to power the V3D domain; programs, uniforms,
// cache control and completion all go through V3D registers directly.

#include <uapi/v3d.h>

#define V3D_MAX_QPUS  16

// One QPU user-program request: bus addresses as the V3D sees them.
struct v3d_qpu_job {
  uint32 code_bus;      // program start (8-byte aligned)
  uint32 uniforms_bus;  // first uniform (4-byte aligned)
};

int  v3d_available(void);
void v3d_get_info(struct drm_vc4_v3d_info *info);
// Queue njobs user programs and wait until all of them have finished.
// Kernel-only: the V3D has no IOMMU, so callers must own every address the
// programs touch.  Returns 0, or -1 on timeout / V3D error.
int  v3d_qpu_execute(const struct v3d_qpu_job *jobs, int njobs, uint32 timeout_us);
int  v3d_selftest(struct drm_vc4_qpu_selftest *result);

#endif
