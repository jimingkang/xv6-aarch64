// VideoCore IV QPU instruction encoder.
//
// Field layout as in Linux drivers/gpu/drm/vc4/vc4_qpu_defines.h and the
// VideoCore IV 3D Architecture Reference Guide, section 3 ("QPU instruction
// encoding").  Only what the kernel's own QPU programs need is here: ALU
// instructions with the MUL pipe idle, and 32-bit load-immediate.
//
//   63..60 sig   59..57 unpack  56 pm  55..52 pack
//   51..49 cond_add  48..46 cond_mul  45 sf  44 ws
//   43..38 waddr_add  37..32 waddr_mul  31..29 op_mul  28..24 op_add
//   23..18 raddr_a  17..12 raddr_b  11..9 add_a  8..6 add_b  5..3 mul_a  2..0 mul_b
//
// ws=0: the ADD pipe writes regfile A, the MUL pipe writes regfile B.
// ws=1 swaps them.  Some peripheral addresses differ between the two files:
// waddr 49/50 are the VPM *read* (VPR) setup/address in file A and the VPM
// *write* (VDW) setup/address in file B, so DMA stores need ws=1 on the ADD pipe.

#ifndef XV6_VC4_QPU_H
#define XV6_VC4_QPU_H

// Signals
#define QPU_SIG_NONE          1U
#define QPU_SIG_PROG_END      3U
#define QPU_SIG_LOAD_IMM      14U

// Conditions
#define QPU_COND_NEVER        0U
#define QPU_COND_ALWAYS       1U

// ADD-pipe opcodes
#define QPU_A_NOP             0U
#define QPU_A_ADD             12U
#define QPU_A_OR              21U

// Read addresses (regfile A / B)
#define QPU_R_UNIF            32U  // next uniform (either file)
#define QPU_R_ELEM_QPU        38U  // A: element number 0..15, B: QPU number
#define QPU_R_NOP             39U
#define QPU_R_VPM_ST_WAIT     50U  // B: wait for the VDW DMA store to finish

// Write addresses
#define QPU_W_ACC0            32U  // r0
#define QPU_W_ACC1            33U  // r1
#define QPU_W_HOST_INT        38U
#define QPU_W_NOP             39U
#define QPU_W_VPM             48U
#define QPU_W_VPMVCD_SETUP    49U  // B (ws=1 on ADD): VPM write / VDW setup
#define QPU_W_VPM_ADDR        50U  // B (ws=1 on ADD): VDW store address

// Input muxes
#define QPU_MUX_R0            0U
#define QPU_MUX_R1            1U
#define QPU_MUX_A             6U
#define QPU_MUX_B             7U

static inline uint64
qpu_alu(uint32 sig, uint32 ws, uint32 waddr_add, uint32 op_add,
        uint32 raddr_a, uint32 raddr_b, uint32 add_a, uint32 add_b)
{
  return ((uint64)sig << 60) |
         ((uint64)(op_add == QPU_A_NOP ? QPU_COND_NEVER : QPU_COND_ALWAYS) << 49) |
         ((uint64)QPU_COND_NEVER << 46) |
         ((uint64)(ws & 1) << 44) |
         ((uint64)waddr_add << 38) |
         ((uint64)QPU_W_NOP << 32) |
         ((uint64)op_add << 24) |
         ((uint64)raddr_a << 18) |
         ((uint64)raddr_b << 12) |
         ((uint64)add_a << 9) |
         ((uint64)add_b << 6);
}

// 32-bit immediate written by the ADD pipe to waddr_add.
static inline uint64
qpu_ldi(uint32 ws, uint32 waddr_add, uint32 imm)
{
  return ((uint64)QPU_SIG_LOAD_IMM << 60) |
         ((uint64)QPU_COND_ALWAYS << 49) |
         ((uint64)(ws & 1) << 44) |
         ((uint64)waddr_add << 38) |
         ((uint64)QPU_W_NOP << 32) |
         imm;
}

// 0x100009e7009e7000, the canonical QPU nop.
static inline uint64
qpu_nop(uint32 sig)
{
  return qpu_alu(sig, 0, QPU_W_NOP, QPU_A_NOP, QPU_R_NOP, QPU_R_NOP, 0, 0);
}

// dst = a | a: a register move through the ADD pipe.
static inline uint64
qpu_mov(uint32 ws, uint32 waddr, uint32 raddr_a, uint32 raddr_b, uint32 mux)
{
  return qpu_alu(QPU_SIG_NONE, ws, waddr, QPU_A_OR, raddr_a, raddr_b, mux, mux);
}

// VPM generic block write setup (VC4 3D ARG, table 32): horizontal, 32-bit
// elements, stride 1, starting at VPM row `row`.
#define VPM_WR_SETUP_H32(row) ((1U << 12) | (1U << 11) | (2U << 8) | ((row) & 0xffU))

// VDW DMA store setup (table 34): ID=2, `units` rows of `depth` 32-bit
// elements, horizontal, starting at VPM row `row`, column 0.
#define VDW_SETUP_H32(units, depth, row) \
  ((2U << 30) | (((units) & 0x7fU) << 23) | (((depth) & 0x7fU) << 16) | \
   (1U << 14) | ((((row) & 0x7fU) << 4) << 3))

#endif
