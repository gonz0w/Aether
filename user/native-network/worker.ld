/* SPDX-License-Identifier: BSD-2-Clause */
/* Native launch workers have 128 pages including the fixed 16-page stack.
   Keep static data immutable and give the loader a mapped TLS template. */
ENTRY(_start)
PHDRS {
    headers PT_PHDR PHDRS FLAGS(4);
    readonly PT_LOAD FILEHDR PHDRS FLAGS(4);
    code PT_LOAD FLAGS(5);
    tls PT_TLS FLAGS(4);
    stack PT_GNU_STACK FLAGS(6);
}
SECTIONS {
    . = 0x200000 + SIZEOF_HEADERS;
    .rodata : { *(.rodata .rodata.*) *(.got .got.*) } :readonly
    .tdata : { BYTE(0) } :readonly :tls
    . = ALIGN(4096);
    .text : { KEEP(*(.text.entry)) *(.text .text.*) } :code
    .data : { *(.data .data.*) }
    .bss : { *(.bss .bss.*) *(COMMON) }
    /DISCARD/ : { *(.eh_frame*) *(.comment*) *(.note*) }
    ASSERT(. <= 0x270000, "native worker exceeds its image page budget")
    ASSERT(SIZEOF(.data) == 0 && SIZEOF(.bss) == 0, "worker has writable statics")
}
