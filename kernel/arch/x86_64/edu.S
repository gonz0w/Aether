// SPDX-License-Identifier: BSD-2-Clause
// Private BSP tables. Only the EDU MSI and the APIC spurious vector may return.
.text
.global edu_tables
edu_tables:
    lgdt edu_gdtr(%rip)
    pushq $8
    leaq 1f(%rip), %rax
    pushq %rax
    lretq
1:
    movw $16, %ax
    movw %ax, %ss
    movw %ax, %ds
    movw %ax, %es
    lidt (%rdi)
    ret

.global edu_msi
edu_msi:
    pushq %rax
    movl 0x400024, %eax
    movl %eax, 0x400064
    movl %eax, edu_status(%rip)
    incl edu_count(%rip)
    movl $0, 0x4020b0
    popq %rax
.global edu_spurious
edu_spurious:
    iretq

.section .rodata
.balign 8
edu_gdt:
    .quad 0, 0x00af9b000000ffff, 0x00cf93000000ffff
edu_gdtr:
    .word 23
    .quad edu_gdt
