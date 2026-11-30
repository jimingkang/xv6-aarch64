// ARM-side driver for the VideoCore IV V3D block on BCM2837 (Raspberry Pi 3).
//
// This is "route C" of the VideoCore feasibility study: the VPU firmware
// (start.elf) stays resident but only powers the V3D domain.  Everything
// else -- cache maintenance, the QPU user-program request queue, uniforms
// and completion -- is driven from the ARM through the V3D registers at
// bus 0x7ec00000 (ARM 0x3fc00000), exactly as Linux drm/vc4 + Mesa do
// without going through the firmware.
//
// What is here:
//   - power-up through the firmware V3D power domain (with SET_ENABLE_QPU
//     as a fallback for firmwares that gate the QPUs separately);
//   - probe of V3D_IDENT0/1 (Linux vc4_v3d_bind() checks the same value);
//   - v3d_qpu_execute(): queue N QPU user programs via SRQUA/SRQPC and
//     wait on SRQCS's completed count (the gpu_fft "direct" mode);
//   - a self-test that runs one hand-encoded QPU program on every QPU, each
//     writing 16 SIMD lanes back to ARM memory by VPM + VDW DMA.
//
// What is deliberately missing: running arbitrary user QPU code.  The V3D
// has no IOMMU, so that needs a validator like Linux vc4_validate_shaders.c
// (no general VPM DMA, clamped TMU addresses, checked branches) first.

#include <kernel/types.h>
#include <kernel/param.h>
#include "memlayout.h"
#include "aarch64.h"
#include <kernel/spinlock.h>
#include <kernel/mutex.h>
#include <kernel/defs.h>
#include <kernel/page.h>
#include <kernel/module.h>
#include <kernel/mbox.h>
#include <kernel/v3d.h>
#include "vc4_qpu.h"

#define V3D_BASE        (PERIPHERAL_BASE + 0x00c00000UL)

#define V3D_IDENT0      0x0000
#define V3D_IDENT1      0x0004
#define V3D_IDENT2      0x0008
#define V3D_L2CACTL     0x0020
#define V3D_SLCACTL     0x0024
#define V3D_INTCTL      0x0030
#define V3D_INTENA      0x0034
#define V3D_INTDIS      0x0038
#define V3D_SQRSV0      0x0410
#define V3D_SQRSV1      0x0414
#define V3D_SRQPC       0x0430
#define V3D_SRQUA       0x0434
#define V3D_SRQUL       0x0438
#define V3D_SRQCS       0x043c
#define V3D_VPMBASE     0x0504
#define V3D_DBCFG       0x0e00
#define V3D_DBQITE      0x0e2c
#define V3D_DBQITC      0x0e30
#define V3D_ERRSTAT     0x0f20

#define V3D_EXPECTED_IDENT0 ((2U << 24) | ('D' << 16) | ('3' << 8) | 'V')

#define L2CACTL_L2CCLR  (1U << 2)
#define SLCACTL_ALL     0x0f0f0f0fU     // clear TMU1, TMU0, uniform, instr caches

#define SRQCS_QPURQL(v) ((v) & 0x3fU)           // requests still queued
#define SRQCS_ERR       (1U << 7)               // queue overflow (W1C)
#define SRQCS_MADE(v)   (((v) >> 8) & 0xffU)    // requests made
#define SRQCS_DONE(v)   (((v) >> 16) & 0xffU)   // requests completed
#define SRQCS_RESET     (SRQCS_ERR | (1U << 8) | (1U << 16))

#define V3D_BUS(pa)     (0xc0000000U | (uint32)(pa))   // L2-uncached alias

static struct {
  struct mutex lock;
  int available;
  struct drm_vc4_v3d_info info;
} v3d;

static inline uint32
v3d_read(uint32 off)
{
  return *(volatile uint32 *)(V3D_BASE + off);
}

static inline void
v3d_write(uint32 off, uint32 value)
{
  *(volatile uint32 *)(V3D_BASE + off) = value;
}

static void
dcache_clean(void *buf, uint64 len)
{
  uint64 p = (uint64)buf & ~63ULL;
  uint64 end = ((uint64)buf + len + 63) & ~63ULL;

  for(; p < end; p += 64)
    asm volatile("dc cvac, %0" :: "r"(p) : "memory");
  asm volatile("dsb sy" ::: "memory");
}

static void
dcache_inval(void *buf, uint64 len)
{
  uint64 p = (uint64)buf & ~63ULL;
  uint64 end = ((uint64)buf + len + 63) & ~63ULL;

  for(; p < end; p += 64)
    asm volatile("dc civac, %0" :: "r"(p) : "memory");
  asm volatile("dsb sy" ::: "memory");
}

static uint64
now_us(void)
{
  return r_cntvct_el0() * 1000000ULL / r_cntfrq_el0();
}

static int
ident_ok(void)
{
  return v3d_read(V3D_IDENT0) == V3D_EXPECTED_IDENT0;
}

static void
read_info(void)
{
  uint32 id1 = v3d_read(V3D_IDENT1);
  uint32 vpm = (id1 >> 28) & 0xfU;

  v3d.info.ident0 = v3d_read(V3D_IDENT0);
  v3d.info.ident1 = id1;
  v3d.info.ident2 = v3d_read(V3D_IDENT2);
  v3d.info.num_slices = (id1 >> 4) & 0xfU;
  v3d.info.qpus_per_slice = (id1 >> 8) & 0xfU;
  v3d.info.num_qpus = v3d.info.num_slices * v3d.info.qpus_per_slice;
  v3d.info.vpm_kb = vpm ? vpm : 16;
  v3d.info.vpmbase = v3d_read(V3D_VPMBASE);
}

// Invalidate the V3D L2 and the per-slice instruction, uniform and TMU caches
// so the QPUs see what the ARM just cleaned to RAM.
static void
v3d_flush_caches(void)
{
  v3d_write(V3D_L2CACTL, L2CACTL_L2CCLR);
  v3d_write(V3D_SLCACTL, SLCACTL_ALL);
}

int
v3d_available(void)
{
  return v3d.available;
}

void
v3d_get_info(struct drm_vc4_v3d_info *info)
{
  *info = v3d.info;
  info->available = v3d.available;
}

int
v3d_qpu_execute(const struct v3d_qpu_job *jobs, int njobs, uint32 timeout_us)
{
  uint64 deadline;
  uint32 cs;
  int ret = 0;

  if(!v3d.available || njobs <= 0 || njobs > V3D_MAX_QPUS)
    return -1;
  mutex_lock(&v3d.lock);

  // gpu_fft (direct mode) sequence: no debug IRQs, clear host-interrupt
  // flags, flush caches, reset the request counters, then queue programs.
  v3d_write(V3D_DBCFG, 0);
  v3d_write(V3D_DBQITE, 0);
  v3d_write(V3D_DBQITC, 0xffffffffU);
  v3d_flush_caches();
  v3d_write(V3D_SRQCS, SRQCS_RESET);
  v3d_write(V3D_SRQUL, 1024);           // uniforms per program, upper bound
  for(int i = 0; i < njobs; i++){
    v3d_write(V3D_SRQUA, jobs[i].uniforms_bus);
    v3d_write(V3D_SRQPC, jobs[i].code_bus);   // this write queues the program
  }
  asm volatile("dsb sy" ::: "memory");

  deadline = now_us() + timeout_us;
  for(;;){
    cs = v3d_read(V3D_SRQCS);
    if(cs & SRQCS_ERR){
      printf("v3d: QPU request queue error, SRQCS=%x\n", cs);
      ret = -1;
      break;
    }
    if(SRQCS_DONE(cs) >= (uint32)njobs)
      break;
    if(now_us() >= deadline){
      printf("v3d: timeout, SRQCS=%x (made %d done %d queued %d) "
             "DBQITC=%x ERRSTAT=%x\n", cs, SRQCS_MADE(cs), SRQCS_DONE(cs),
             SRQCS_QPURQL(cs), v3d_read(V3D_DBQITC), v3d_read(V3D_ERRSTAT));
      ret = -1;
      break;
    }
    asm volatile("yield" ::: "memory");
  }
  mutex_unlock(&v3d.lock);
  return ret;
}

// ---------------------------------------------------------------------------
// Self-test: one program, run on every QPU.
//
// Uniforms of QPU q:  [0] VPM write setup for VPM row q
//                     [1] VDW setup: 1 row x 16 words from VPM row q
//                     [2] base value v = 0x1000 * (q + 1)
//                     [3] bus address of out[q][0]
// Each QPU writes out[q][e] = v + e for its 16 SIMD elements e, so the ARM
// can tell every QPU and every lane apart.

#define ST_CODE_OFF   0
#define ST_UNIF_OFF   256
#define ST_OUT_OFF    1024
#define ST_UNIFS      4

static int
build_selftest_program(uint64 *code)
{
  int n = 0;

  // vw_setup = unif                    (VPM write setup, file B)
  code[n++] = qpu_mov(1, QPU_W_VPMVCD_SETUP, QPU_R_UNIF, QPU_R_NOP, QPU_MUX_A);
  // r1 = unif                          (VDW setup, used after the VPM writes)
  code[n++] = qpu_mov(0, QPU_W_ACC1, QPU_R_UNIF, QPU_R_NOP, QPU_MUX_A);
  // r0 = unif                          (base value)
  code[n++] = qpu_mov(0, QPU_W_ACC0, QPU_R_UNIF, QPU_R_NOP, QPU_MUX_A);
  // vpm = r0 + elem_num                (16 lanes -> one VPM row)
  code[n++] = qpu_alu(QPU_SIG_NONE, 0, QPU_W_VPM, QPU_A_ADD,
                      QPU_R_ELEM_QPU, QPU_R_NOP, QPU_MUX_R0, QPU_MUX_A);
  // vw_setup = r1                      (VDW DMA store setup, file B)
  code[n++] = qpu_mov(1, QPU_W_VPMVCD_SETUP, QPU_R_NOP, QPU_R_NOP, QPU_MUX_R1);
  // vw_addr = unif                     (writing the address starts the DMA)
  code[n++] = qpu_mov(1, QPU_W_VPM_ADDR, QPU_R_UNIF, QPU_R_NOP, QPU_MUX_A);
  // read vw_wait                       (stall until the DMA store is done)
  code[n++] = qpu_alu(QPU_SIG_NONE, 0, QPU_W_NOP, QPU_A_OR,
                      QPU_R_NOP, QPU_R_VPM_ST_WAIT, QPU_MUX_B, QPU_MUX_B);
  // host_int = 1                       (sets this QPU's bit in DBQITC)
  code[n++] = qpu_ldi(0, QPU_W_HOST_INT, 1);
  // thread end + two delay slots
  code[n++] = qpu_nop(QPU_SIG_PROG_END);
  code[n++] = qpu_nop(QPU_SIG_NONE);
  code[n++] = qpu_nop(QPU_SIG_NONE);
  return n;
}

int
v3d_selftest(struct drm_vc4_qpu_selftest *r)
{
  struct v3d_qpu_job jobs[VC4_SELFTEST_QPUS];
  uint8 *page;
  uint64 pa, t0;
  uint64 *code;
  uint32 *unif, *out;
  int nqpu, ncode, ret;

  memset(r, 0, sizeof(*r));
  if(!v3d.available)
    return -1;
  nqpu = v3d.info.num_qpus;
  if(nqpu <= 0 || nqpu > VC4_SELFTEST_QPUS)
    nqpu = VC4_SELFTEST_QPUS;

  if((page = __get_free_pages(0)) == 0)
    return -1;
  pa = V2P(page);
  memset(page, 0, PGSIZE);
  code = (uint64 *)(page + ST_CODE_OFF);
  unif = (uint32 *)(page + ST_UNIF_OFF);
  out = (uint32 *)(page + ST_OUT_OFF);

  ncode = build_selftest_program(code);
  for(int q = 0; q < nqpu; q++){
    uint32 *u = unif + q * ST_UNIFS;

    u[0] = VPM_WR_SETUP_H32(q);
    u[1] = VDW_SETUP_H32(1, VC4_SELFTEST_ELEMS, q);
    u[2] = 0x1000U * (q + 1);
    u[3] = V3D_BUS(pa + ST_OUT_OFF + q * VC4_SELFTEST_ELEMS * 4);
    jobs[q].code_bus = V3D_BUS(pa + ST_CODE_OFF);
    jobs[q].uniforms_bus = V3D_BUS(pa + ST_UNIF_OFF + q * ST_UNIFS * 4);
  }
  for(int i = 0; i < nqpu * VC4_SELFTEST_ELEMS; i++)
    out[i] = 0xdeadbeefU;
  dcache_clean(page, PGSIZE);
  (void)ncode;

  t0 = now_us();
  ret = v3d_qpu_execute(jobs, nqpu, 100000);   // 100 ms
  r->elapsed_us = (uint32)(now_us() - t0);
  r->srqcs = v3d_read(V3D_SRQCS);
  r->dbqitc = v3d_read(V3D_DBQITC);
  v3d_write(V3D_DBQITC, 0xffffffffU);

  dcache_inval(page + ST_OUT_OFF, nqpu * VC4_SELFTEST_ELEMS * 4);
  r->num_qpus = nqpu;
  r->completed = SRQCS_DONE(r->srqcs);
  for(int q = 0; q < nqpu; q++){
    for(int e = 0; e < VC4_SELFTEST_ELEMS; e++){
      uint32 v = out[q * VC4_SELFTEST_ELEMS + e];
      r->out[q][e] = v;
      if(v != 0x1000U * (q + 1) + e)
        r->errors++;
    }
  }
  free_pages(page, 0);
  return (ret == 0 && r->errors == 0) ? 0 : -1;
}

// ---------------------------------------------------------------------------

static int
v3d_power_on(void)
{
  if(ident_ok())
    return 0;
  if(mbox_set_domain(MBOX_DOMAIN_V3D, 1) == 0 && ident_ok())
    return 0;
  // Older firmwares (and gpu_fft's qpu_enable()) gate the QPUs with a
  // separate tag; it also powers the domain on current firmware.
  uint32 on = 1;
  if(mbox_property(MBOX_TAG_SET_ENABLE_QPU, &on, sizeof(on)) == 0 &&
     ident_ok())
    return 0;
  return -1;
}

static void
v3d_init(void)
{
  struct drm_vc4_qpu_selftest *st;

  mutex_init(&v3d.lock, "v3d");
  if(v3d_power_on() < 0){
    // QEMU raspi3b does not model the V3D: IDENT0 reads 0 there.
    printf("v3d: not present or not powered (IDENT0=%x)\n",
           v3d_read(V3D_IDENT0));
    return;
  }
  read_info();
  // The kernel owns the V3D: no binner/renderer IRQs until a 3D path exists.
  v3d_write(V3D_INTDIS, 0xf);
  v3d_write(V3D_INTCTL, 0xf);
  v3d.available = 1;
  printf("v3d: VideoCore IV V3D rev %d, %d slices x %d QPUs = %d, VPM %dKB, "
         "VPMBASE=%x SQRSV=%x/%x\n", v3d.info.ident1 & 0xf,
         v3d.info.num_slices, v3d.info.qpus_per_slice, v3d.info.num_qpus,
         v3d.info.vpm_kb, v3d.info.vpmbase, v3d_read(V3D_SQRSV0),
         v3d_read(V3D_SQRSV1));

  if((st = kmalloc(sizeof(*st))) == 0)
    return;
  if(v3d_selftest(st) == 0)
    printf("v3d: QPU self-test passed: %d programs in %d us\n",
           st->num_qpus, st->elapsed_us);
  else
    printf("v3d: QPU self-test FAILED: %d/%d done, %d bad words, "
           "SRQCS=%x DBQITC=%x, out[0][0..1]=%x %x\n", st->completed,
           st->num_qpus, st->errors, st->srqcs, st->dbqitc,
           st->out[0][0], st->out[0][1]);
  kfree(st);
}

// After the mailbox users that run earlier, before vc4-kms (order 20)
// registers /dev/dri/card0, whose ioctls expose the V3D.
module_init_ord("v3d", v3d_init, 15);
