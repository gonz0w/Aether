// SPDX-License-Identifier: BSD-2-Clause

// Package runtime supports cooperative fixed-stack Go code with no package init.
package runtime

import "unsafe"

// The Go linker emits a module descriptor and looks up a map-init replacement.
// No reflection, module traversal or map initialization runs in this profile.
type moduledata [1024]byte

func mapinitnoop() {}

// FS points at word 1. The ABI0 return sequence loads a nil g from FS-8.
// This is the only thread. The mapped template doubles as the live TLS block.
var tlsInit = [2]uintptr{0, 0x414554484552}

//go:nosplit
func Write(p *[16]byte, n int32) int32 {
	return write1(1, unsafe.Pointer(p), n)
}

//go:nosplit
func Exit(status int32) { exit(status) }
