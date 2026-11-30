#include <uapi/types.h>
#include "user/user.h"
#include <fcntl.h>
#include <uapi/drm.h>
#include <uapi/v3d.h>

// Query the ARM-driven V3D and run the kernel's QPU self-test: every QPU
// writes 16 SIMD lanes (0x1000*(q+1) + lane) back to memory by VDW DMA.

static struct drm_vc4_qpu_selftest st;

int
main(void)
{
  struct drm_vc4_v3d_info info;
  int fd, ret;

  if((fd = open("/dev/dri/card0", O_RDWR)) < 0){
    printf("v3dtest: cannot open /dev/dri/card0\n");
    exit(1);
  }
  memset(&info, 0, sizeof(info));
  if(ioctl(fd, DRM_IOCTL_VC4_V3D_INFO, &info) < 0 || !info.available){
    printf("v3dtest: V3D not available (IDENT0=%x)\n", info.ident0);
    exit(1);
  }
  printf("V3D: IDENT0=%x IDENT1=%x IDENT2=%x\n", info.ident0, info.ident1,
         info.ident2);
  printf("     %d slices x %d QPUs = %d QPUs, VPM %d KB, VPMBASE=%x\n",
         info.num_slices, info.qpus_per_slice, info.num_qpus, info.vpm_kb,
         info.vpmbase);

  ret = ioctl(fd, DRM_IOCTL_VC4_QPU_SELFTEST, &st);
  printf("self-test: %d/%d programs done, %d bad words, %d us, "
         "SRQCS=%x DBQITC=%x\n", st.completed, st.num_qpus, st.errors,
         st.elapsed_us, st.srqcs, st.dbqitc);
  for(uint32 q = 0; q < st.num_qpus; q++)
    printf("  QPU%d: %x %x ... %x\n", q, st.out[q][0], st.out[q][1],
           st.out[q][VC4_SELFTEST_ELEMS - 1]);
  printf("%s\n", ret == 0 ? "PASS" : "FAIL");
  close(fd);
  exit(ret == 0 ? 0 : 1);
}
