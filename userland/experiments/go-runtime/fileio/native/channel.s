// SPDX-License-Identifier: BSD-2-Clause
#include "textflag.h"

// ABI 9 client has argc 1, no environment, and twelve standard aux pairs.
// Require exactly the two delegated channel tags followed by AT_NULL.
TEXT _aether_start(SB),NOSPLIT|NOFRAME,$0
	CMPQ SP, $0x800c000
	JNE fault
	MOVQ SP, BX
	CMPQ 0(BX), $1
	JNE fault
	CMPQ 16(BX), $0
	JNE fault
	CMPQ 24(BX), $0
	JNE fault
	CMPQ 224(BX), $0xa001
	JNE fault
	CMPQ 240(BX), $0xa002
	JNE fault
	CMPQ 256(BX), $0
	JNE fault
	CMPQ 264(BX), $0
	JNE fault
	MOVQ 232(BX), AX
	MOVQ 248(BX), CX
	TESTQ AX, AX
	JZ fault
	TESTQ CX, CX
	JZ fault
	CMPQ AX, CX
	JE fault
	MOVQ AX, runtime·fileInput(SB)
	MOVQ CX, runtime·fileOutput(SB)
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
	UD2
	JMP fault

#define RESERVED() XORQ R10, R10; XORQ R8, R8; XORQ R9, R9
TEXT ·FileRead(SB),NOSPLIT|NOFRAME,$0-20
	MOVQ ·fileInput(SB), DI
	MOVQ p+0(FP), SI
	MOVL n+8(FP), DX
	RESERVED()
	MOVL $0x24001, AX
	INT $0x81
	MOVL AX, ret+16(FP)
	RET

TEXT ·FileWrite(SB),NOSPLIT|NOFRAME,$0-20
	MOVQ ·fileOutput(SB), DI
	MOVQ p+0(FP), SI
	MOVL n+8(FP), DX
	RESERVED()
	MOVL $0x24002, AX
	INT $0x81
	MOVL AX, ret+16(FP)
	RET

TEXT ·FileGeneration(SB),NOSPLIT|NOFRAME,$0-4
	RESERVED()
	XORQ DI, DI
	XORQ SI, SI
	XORQ DX, DX
	MOVL $0x20005, AX
	INT $0x81
	MOVL AX, ret+0(FP)
	RET

TEXT ·FileYield(SB),NOSPLIT|NOFRAME,$0
	RESERVED()
	XORQ DI, DI
	XORQ SI, SI
	XORQ DX, DX
	MOVL $0x1fffe, AX
	INT $0x81
	RET
