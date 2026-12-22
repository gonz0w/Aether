// SPDX-License-Identifier: BSD-2-Clause
#include "textflag.h"

// Ordinary native launch starts at this checked stack location. The program
// needs no namespace, process, clock or command-service capability.
TEXT _aether_start(SB),NOSPLIT|NOFRAME,$0
	CMPQ SP, $0x800c000
	JNE fault
	LEAQ runtime·tlsInit+8(SB), SI
	MOVL $0x1002, DI
	MOVL $0x1009e, AX
	INT $0x81
	TESTQ AX, AX
	JNE fault
	XORPS X15, X15
	XORQ R14, R14
	CALL main·main<ABIInternal>(SB)
fault:
	BYTE $0x0f
	BYTE $0x0b
	JMP fault
