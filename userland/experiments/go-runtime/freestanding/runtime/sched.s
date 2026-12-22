// SPDX-License-Identifier: BSD-2-Clause
#include "textflag.h"

TEXT ·swap(SB),NOSPLIT|NOFRAME,$0-16
	MOVQ from+0(FP), AX
	MOVQ to+8(FP), CX
	MOVQ SP, 0(AX)
	MOVQ BP, 8(AX)
	MOVQ 8(CX), BP
	MOVQ 0(CX), SP
	RET

TEXT ·trampolinePC(SB),NOSPLIT|NOFRAME,$0-8
	LEAQ ·trampoline(SB), AX
	MOVQ AX, ret+0(FP)
	RET

TEXT ·trampoline(SB),NOSPLIT|NOFRAME,$0
	CALL ·start<ABIInternal>(SB)
	UD2

TEXT ·stackPointer(SB),NOSPLIT|NOFRAME,$0-8
	MOVQ SP, AX
	MOVQ AX, ret+0(FP)
	RET

TEXT ·globals(SB),NOSPLIT|NOFRAME,$0-32
	LEAQ runtime·data(SB), AX
	MOVQ AX, data+0(FP)
	LEAQ runtime·edata(SB), AX
	MOVQ AX, edata+8(FP)
	LEAQ runtime·bss(SB), AX
	MOVQ AX, bss+16(FP)
	LEAQ runtime·ebss(SB), AX
	MOVQ AX, ebss+24(FP)
	RET

TEXT ·readClock(SB),NOSPLIT|NOFRAME,$0-16
	MOVQ token+0(FP), DI
	XORQ SI, SI
	XORQ DX, DX
	XORQ R10, R10
	XORQ R8, R8
	XORQ R9, R9
	MOVL $0x28013, AX
	INT $0x81
	MOVQ AX, ret+8(FP)
	RET

TEXT ·waitClock(SB),NOSPLIT|NOFRAME,$0-24
	MOVQ token+0(FP), DI
	MOVQ deadline+8(FP), SI
	XORQ DX, DX
	XORQ R10, R10
	XORQ R8, R8
	XORQ R9, R9
	MOVL $0x28014, AX
	INT $0x81
	MOVQ AX, ret+16(FP)
	RET

// Compiler-emitted bounds failure is fatal in the freestanding profile.
TEXT ·panicBounds<ABIInternal>(SB),NOSPLIT|NOFRAME,$0
	UD2

TEXT ·panicdivide<ABIInternal>(SB),NOSPLIT|NOFRAME,$0
 UD2
