# Measurement firmware: two deliberate local-exception test branches.
#
# Both branches deliberately execute an illegal instruction so the CPU takes
# a local trap into the shared machine-mode handler.  The handler records the
# event and returns to the instruction right after the illegal one, so the
# normal control flow (including the shared tail sampling) always runs.
#
# Register convention:
#   s8  = run mode selector (read from MODE_MAGIC)
#   s9  = active static entry id while a test branch runs (1 or 2, else 0)
#   s10 = diagnostics enable flag (1 = emit event records, 0 = suppress)
#   s11 = base address of the in-memory event log area

.section .text

# ---- Reset entry -----------------------------------------------------------
.globl _start
_start:
    li      sp, 0
    lui     sp, 0x80020           # stack top = 0x80020000 (clear of .data)

    # mtvec = trap_entry (direct mode, mode field = 0)
    lui     t0, %hi(trap_entry)
    addi    t0, t0, %lo(trap_entry)
    csrrw   zero, 0x305, t0       # mtvec

    # Read the run mode from MODE_MAGIC, a build-time initialized word in .data.
    # Each run configuration gets its own ELF with a different initial value,
    # so mode selection does not depend on a runtime loader injection.
    lui     t0, 0x80001
    lw      s8, 0(t0)             # s8 = mode word

    # s11 = event-log base.  The trap frame occupies the first 64 bytes of the
    # data page, so the log starts at offset 64 to avoid any overlap.
    addi    s11, t0, 64

    # Diagnostics on when MODE_DIAG bit (0x100) is set.
    li      s10, 0
    li      t1, 0x100
    and     t2, s8, t1
    beq     t2, zero, diag_done
    li      s10, 1
diag_done:

    # Dispatch on the low mode byte.
    li      t0, 0xFF
    and     t0, s8, t0            # t0 = mode & 0xFF
    li      t1, 1
    beq     t0, t1, mode_a
    li      t1, 2
    beq     t0, t1, mode_b
    li      t1, 3
    beq     t0, t1, mode_c
    j       mode_none

mode_a:                         # only static entry 1 fires
    jal     ra, test_exc_1
    j       shared_tail
mode_b:                         # only static entry 2 fires
    jal     ra, test_exc_2
    j       shared_tail
mode_c:                         # both adjacent entries fire, back to back
    jal     ra, test_exc_1
    jal     ra, test_exc_2
    j       shared_tail
mode_none:                      # neither entry fires
    j       shared_tail

# ---- Static entry 1 --------------------------------------------------------
.globl test_exc_1
test_exc_1:
    addi    sp, sp, -4
    sw      ra, 0(sp)
    li      s9, 1                 # active entry identity = 1
.globl exc1_illegal
exc1_illegal:
    .word   0x00000000            # illegal instruction -> local trap
.globl exc1_resume
exc1_resume:
    li      s9, 0                 # entry finished
    lw      ra, 0(sp)
    addi    sp, sp, 4
    jalr    zero, 0(ra)

# ---- Static entry 2 --------------------------------------------------------
.globl test_exc_2
test_exc_2:
    addi    sp, sp, -4
    sw      ra, 0(sp)
    li      s9, 2                 # active entry identity = 2
.globl exc2_illegal
exc2_illegal:
    .word   0x00000000            # illegal instruction -> local trap
.globl exc2_resume
exc2_resume:
    li      s9, 0
    lw      ra, 0(sp)
    addi    sp, sp, 4
    jalr    zero, 0(ra)

# ---- Shared normal tail sampling ------------------------------------------
# This code runs in every mode.  It must never create an exception record.
.globl shared_tail
shared_tail:
    lui     a0, %hi(msg_tail)
    addi    a0, a0, %lo(msg_tail)
    jal     ra, puts
    j       poweroff

# ---- Machine-mode trap vector ---------------------------------------------
.align 4
.globl trap_entry
trap_entry:
    # t6 holds the trap-frame base for the whole handler; the UART helpers
    # only clobber caller-saved temporaries, so t6 stays valid across calls.
    li      t6, 0x80001000
    sw      ra, 4(t6)             # TF_RA
    sw      a0, 8(t6)             # TF_A0
    sw      a1, 12(t6)            # TF_A1
    sw      t0, 16(t6)            # TF_T0
    sw      sp, 36(t6)            # TF_SP (task stack, restored before mret)
    li      sp, 0x80030000        # switch to the dedicated trap stack
    csrr    t0, 0x341             # mepc (faulting instruction address)
    sw      t0, 20(t6)            # TF_MEPC
    csrr    a0, 0x342             # mcause
    sw      a0, 24(t6)            # TF_CAUSE
    csrr    a1, 0x343             # mtval
    sw      a1, 28(t6)            # TF_TVAL
    csrr    a0, 0x300             # mstatus
    sw      a0, 32(t6)            # TF_MSTATUS

    # Advance mepc past the 4-byte illegal instruction so mret resumes at
    # the branch's resume label (return to ordinary flow).
    addi    t0, t0, 4
    csrrw   zero, 0x341, t0       # mepc += 4

    # Only record when diagnostics are enabled.
    beq     s10, zero, trap_restore

    # In-memory ring-style log: entry id, return addr, cause, mtval, diag.
    sw      s9, 0(s11)            # LOG_ENTRY
    addi    s11, s11, 4
    sw      t0, 0(s11)            # LOG_RETURN (updated mepc)
    addi    s11, s11, 4
    csrr    a0, 0x342
    sw      a0, 0(s11)            # LOG_CAUSE
    addi    s11, s11, 4
    csrr    a1, 0x343
    sw      a1, 0(s11)            # LOG_TVAL
    addi    s11, s11, 4
    sw      s10, 0(s11)           # LOG_DIAG
    addi    s11, s11, 4

    # Hold every field in callee-saved registers (s3-s6, s9) which the UART
    # helpers preserve, so the record does not depend on stack spill slots.
    addi    sp, sp, -4
    sw      ra, 0(sp)
    mv      s3, t0                # resume/return address (updated mepc)
    csrr    s4, 0x342             # mcause
    lw      s5, 20(t6)            # original faulting mepc
    csrr    s6, 0x343             # mtval

    lui     a0, %hi(msg_exc)
    addi    a0, a0, %lo(msg_exc)
    jal     ra, puts              # "EXC "
    mv      a0, s9
    jal     ra, puthex            # entry id (EPID)
    lui     a0, %hi(msg_epid)
    addi    a0, a0, %lo(msg_epid)
    jal     ra, puts
    mv      a0, s9
    jal     ra, puthex
    lui     a0, %hi(msg_epc)
    addi    a0, a0, %lo(msg_epc)
    jal     ra, puts
    mv      a0, s5
    jal     ra, puthex
    lui     a0, %hi(msg_ret)
    addi    a0, a0, %lo(msg_ret)
    jal     ra, puts
    mv      a0, s3
    jal     ra, puthex
    lui     a0, %hi(msg_cause)
    addi    a0, a0, %lo(msg_cause)
    jal     ra, puts
    mv      a0, s4
    jal     ra, puthex            # mcause
    lui     a0, %hi(msg_mtval)
    addi    a0, a0, %lo(msg_mtval)
    jal     ra, puts
    mv      a0, s6
    jal     ra, puthex            # mtval
    lui     a0, %hi(msg_diag)
    addi    a0, a0, %lo(msg_diag)
    jal     ra, puts              # " DIAG=1\n"

    lw      ra, 0(sp)
    addi    sp, sp, 4

trap_restore:
    lw      ra, 4(t6)
    lw      a0, 8(t6)
    lw      a1, 12(t6)
    lw      t0, 16(t6)
    lw      sp, 36(t6)            # restore the interrupted task's stack
    mret

# ---- UART (16550 @ 0x10000000) helpers ------------------------------------
.globl puts
puts:
    addi    sp, sp, -8
    sw      ra, 0(sp)
    sw      s1, 4(sp)
    mv      s1, a0
.Lputs_loop:
    lbu     a0, 0(s1)
    beq     a0, zero, .Lputs_done
    jal     ra, putc
    addi    s1, s1, 1
    j       .Lputs_loop
.Lputs_done:
    lw      s1, 4(sp)
    lw      ra, 0(sp)
    jalr    zero, 0(ra)

.globl putc
putc:
    li      t1, 0x10000000
    sb      a0, 0(t1)             # THR (write-only data register)
    jalr    zero, 0(ra)

.globl puthex
puthex:
    addi    sp, sp, -12
    sw      ra, 0(sp)
    sw      s1, 4(sp)
    sw      s2, 8(sp)
    mv      s1, a0
    li      s2, 28                # shift count, nibble from the top
.Lhex_loop:
    srl     a0, s1, s2
    andi    a0, a0, 0xF
    slti    t0, a0, 10
    beq     t0, zero, .Lhex_alpha
    addi    a0, a0, 0x30          # '0'
    j       .Lhex_emit
.Lhex_alpha:
    addi    a0, a0, 0x57          # 'a' - 10
.Lhex_emit:
    jal     ra, putc
    addi    s2, s2, -4
    li      t0, -4
    bge     s2, zero, .Lhex_loop
    lw      s2, 8(sp)
    lw      s1, 4(sp)
    lw      ra, 0(sp)
    jalr    zero, 0(ra)

# ---- Clean shutdown via SiFive test finisher -------------------------------
.globl poweroff
poweroff:
    li      t0, 0x00100000
    li      t1, 0x00005555        # PASS -> QEMU exits with code 0
    sw      t1, 0(t0)
hang:
    j       hang

# ---- Read-only strings -----------------------------------------------------
.section .rodata
.globl msg_tail
msg_tail:
    .asciz "TAIL sample ok\n"
.globl msg_exc
msg_exc:
    .asciz "EXC "
.globl msg_epid
msg_epid:
    .asciz " EPID="
.globl msg_epc
msg_epc:
    .asciz " EPC="
.globl msg_ret
msg_ret:
    .asciz " RET="
.globl msg_cause
msg_cause:
    .asciz " CAUSE="
.globl msg_mtval
msg_mtval:
    .asciz " MTVAL="
.globl msg_diag
msg_diag:
    .asciz " DIAG=1\n"
