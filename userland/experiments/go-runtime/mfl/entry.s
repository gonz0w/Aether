// SPDX-License-Identifier: BSD-2-Clause
#include "textflag.h"
TEXT _aether_start(SB),NOSPLIT|NOFRAME,$0
 CMPQ SP,$0x8000000
 JBE fault
 CMPQ SP,$0x800c000
 JA fault
 MOVQ SP,main·startup(SB)
 LEAQ runtime·tlsInit+8(SB),SI
 MOVL $0x1002,DI
 MOVL $0x1009e,AX
 INT $0x81
 TESTQ AX,AX
 JNE fault
 XORPS X15,X15
 XORQ R14,R14
 CALL main·main<ABIInternal>(SB)
fault:
 UD2
 JMP fault
