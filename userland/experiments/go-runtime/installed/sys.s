// SPDX-License-Identifier: BSD-2-Clause
#include "textflag.h"
TEXT ·write1(SB),NOSPLIT|NOFRAME,$0-28
 MOVQ fd+0(FP),DI
 MOVQ p+8(FP),SI
 MOVL n+16(FP),DX
 CMPL DX,$16
 JLE output
 MOVL $16,DX
output:
 XORQ R10,R10
 XORQ R8,R8
 XORQ R9,R9
 MOVL $0x24002,AX
 INT $0x81
 MOVL AX,ret+24(FP)
 RET
TEXT ·read1(SB),NOSPLIT|NOFRAME,$0-28
 MOVQ fd+0(FP),DI
 MOVQ p+8(FP),SI
 MOVL n+16(FP),DX
 CMPL DX,$4
 JLE input
 MOVL $4,DX
input:
 XORQ R10,R10
 XORQ R8,R8
 XORQ R9,R9
 MOVL $0x24001,AX
 INT $0x81
 MOVL AX,ret+24(FP)
 RET
TEXT ·yield(SB),NOSPLIT|NOFRAME,$0
 MOVL $0x1fffe,AX
 XORQ DI,DI
 INT $0x81
 RET
TEXT ·exit(SB),NOSPLIT|NOFRAME,$0-4
 MOVL code+0(FP),DI
 MOVL $0x100e7,AX
 INT $0x81
 UD2

// func call(op, a, b, c, d uintptr) int64
TEXT ·call(SB),NOSPLIT|NOFRAME,$0-48
 MOVQ op+0(FP),AX
 MOVQ a+8(FP),DI
 MOVQ b+16(FP),SI
 MOVQ c+24(FP),DX
 MOVQ d+32(FP),R10
 XORQ R8,R8
 XORQ R9,R9
 INT $0x81
 MOVQ AX,ret+40(FP)
 RET
// Compiler-generated equality closure carries its byte count in DX+8.
TEXT ·memequal_varlen<ABIInternal>(SB),NOSPLIT|NOFRAME,$0
 MOVQ 8(DX),CX
 JMP ·memequal<ABIInternal>(SB)
