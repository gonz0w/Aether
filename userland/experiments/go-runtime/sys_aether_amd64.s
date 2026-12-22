// SPDX-License-Identifier: BSD-2-Clause
//go:build aether && amd64

#include "textflag.h"

// func write1(fd uintptr, p unsafe.Pointer, n int32) int32
// This first runtime slice selects native byte-stream profile v1 stdout/stderr.
// Return one bounded transfer. The caller retains retry and error policy.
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
	MOVL $0x21001, AX
#ifdef AETHER_HOST_TEST
	CALL ·testTrap(SB)
#else
	INT $0x81
#endif
	MOVL AX, ret+24(FP)
	RET
invalid_length:
	MOVL $-22, ret+24(FP)
	RET

// func exit(code int32)
// Process exit uses finish in native_c.zig. This is not thread exit.
TEXT ·exit(SB),NOSPLIT,$0-4
	MOVL code+0(FP), DI
	MOVL $0x100e7, AX
#ifdef AETHER_HOST_TEST
	CALL ·testTrap(SB)
	RET
#else
	INT $0x81
exit_failed:
	BYTE $0x0f
	BYTE $0x0b // UD2 if the terminal operation unexpectedly returns.
	JMP exit_failed
#endif
