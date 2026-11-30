// xv6 VPU stage-1 ARM stub: loaded by the VPU at ARM physical 0, all four
// Cortex-A53 cores start here in AArch64 EL3.
.text
.global _start
_start:
        mrs     x6, mpidr_el1
        and     x6, x6, #3
        ldr     x0, =19200000            // generic timer runs from the crystal
        msr     cntfrq_el0, x0
        mrs     x0, S3_1_C15_C2_1        // CPUECTLR_EL1.SMPEN: join coherency
        orr     x0, x0, #(1 << 6)
        msr     S3_1_C15_C2_1, x0
        isb
        cbnz    x6, 1f
        ldr     x1, =0x40000000          // local control: timer from crystal,
        str     wzr, [x1]                //   increment by 1
        mov     w0, #0x80000000          // prescaler 1:1
        str     w0, [x1, #8]
1:      mov     x0, #0                   // no device tree: xv6 uses built-in RAM layout
        mov     x1, #0
        mov     x2, #0
        mov     x3, #0
        ldr     x4, =0x80000
        br      x4
.ltorg
