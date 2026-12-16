/* SPDX-License-Identifier: BSD-2-Clause */
.section .text.aether_cc_slot,"ax",@progbits
.p2align 4
.global aether_cc_slot
.type aether_cc_slot,@object
aether_cc_slot:
.zero 32768
.size aether_cc_slot,32768

/* AETC0002 and AETC0003 calls use PC-relative offsets from the slot. Each entry is
 * one rel32 jump followed by padding. The final ELF link resolves the
 * actual Aether libc provider. No pointers come from the input file. */
#define X(index, symbol) .org aether_cc_slot + 32768 + index * 8 ; jmp symbol ; .balign 8, 0x90
#include "development-cc-exports.def"
#undef X

/* Use the x86-64 C entry convention for main(void) and main(argc, argv).
 * Leave the caller's stack and return address intact. */
.global aether_cc_enter
.type aether_cc_enter,@function
aether_cc_enter:
    mov %rdi, %rax
    mov %esi, %edi
    mov %rdx, %rsi
    jmp *%rax
.size aether_cc_enter, .-aether_cc_enter
.section .note.GNU-stack,"",@progbits
