// SPDX-License-Identifier: BSD-2-Clause
#include "textflag.h"

// Existing retained stdout operation for an ordinary native application.
// The runtime checks its single bounded write, including refusal and progress.
TEXT ·write1(SB),NOSPLIT,$0-28
	MOVL n+16(FP), DX
	CMPL DX, $0
	JL invalid_length
	CMPL DX, $16
	JLE write
	MOVL $16, DX
write:
	MOVQ fd+0(FP), DI
	MOVQ p+8(FP), SI
	MOVL $0x10001, AX
	INT $0x81
	MOVL AX, ret+24(FP)
	RET
invalid_length:
	MOVL $-22, ret+24(FP)
	RET

TEXT ·exit(SB),NOSPLIT,$0-4
	MOVL code+0(FP), DI
	MOVL $0x100e7, AX
	INT $0x81
exit_failed:
	BYTE $0x0f
	BYTE $0x0b
	JMP exit_failed
