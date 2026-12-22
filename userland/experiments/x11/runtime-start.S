/* SPDX-License-Identifier: BSD-2-Clause */
.text
.globl _aether_devices_start
.type _aether_devices_start,@function
_aether_devices_start:
    movq %r12, aesp_clock_token(%rip)
    movq %r13, aether_input_token(%rip)
    jmp _start
.size _aether_devices_start, .-_aether_devices_start
.section .note.GNU-stack,"",@progbits
