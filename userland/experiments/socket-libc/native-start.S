/* SPDX-License-Identifier: BSD-2-Clause */
/* No stack or TLS use before the normal musl entry. */
.text
.globl _aesp_start
.type _aesp_start,@function
_aesp_start:
    movq %r12, aesp_clock_token(%rip)
    jmp _start
.size _aesp_start, .-_aesp_start
.section .note.GNU-stack,"",@progbits
