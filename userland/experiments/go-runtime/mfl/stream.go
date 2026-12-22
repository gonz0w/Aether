// SPDX-License-Identifier: BSD-2-Clause
package runtime

import "unsafe"

var reader, writer uintptr

func read1(fd uintptr, p unsafe.Pointer, n int32) int32
func yield()

//go:nosplit
func Channels(r, w uintptr) { reader = r; writer = w }

//go:nosplit
func Send(p *byte, n int32) int32 { return write1(writer, unsafe.Pointer(p), n) }

//go:nosplit
func Receive(p *byte, n int32) int32 { return read1(reader, unsafe.Pointer(p), n) }

//go:nosplit
func ReceiveWrong(p *byte) int32 { return read1(0, unsafe.Pointer(p), 1) }

//go:nosplit
func Yield() { yield() }
