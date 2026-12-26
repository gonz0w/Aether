// SPDX-License-Identifier: BSD-2-Clause
#include "textflag.h"
TEXT ·read1(SB),NOSPLIT|NOFRAME,$0-28
 MOVQ fd+0(FP), DI
 MOVQ p+8(FP), SI
 MOVL n+16(FP), DX
 MOVL $0x21000, AX
 INT $0x81
 MOVL AX, ret+24(FP)
 RET
TEXT ·yield(SB),NOSPLIT|NOFRAME,$0
 MOVL $0x1fffe, AX
 XORQ DI, DI
 INT $0x81
 RET
