// SPDX-License-Identifier: BSD-2-Clause
package runtime

import "unsafe"

var reader, writer uintptr

func read1(fd uintptr, p unsafe.Pointer, n int32) int32
func yield()
func call(op, a, b, c, d uintptr) int64

//go:nosplit
func Call(op, a, b, c, d uintptr) int64 { return call(op, a, b, c, d) }

//go:nosplit
func Channels(r, w uintptr) { reader = r; writer = w }

//go:nosplit
func RawRead(p *byte, n int32) int32 { return read1(reader, unsafe.Pointer(p), n) }

//go:nosplit
func RawWrite(p *byte, n int32) int32 { return write1(writer, unsafe.Pointer(p), n) }

//go:nosplit
func Yield() { yield() }

// Address for compiler-generated zero-sized slice conversions.
var zerobase uintptr
