// SPDX-License-Identifier: BSD-2-Clause
package runtime

import "unsafe"

type slice struct {
	data     unsafe.Pointer
	len, cap int
}

//go:nosplit
func memmove(to, from unsafe.Pointer, n uintptr) {
	if uintptr(to) <= uintptr(from) {
		for i := uintptr(0); i < n; i++ {
			*(*byte)(unsafe.Add(to, i)) = *(*byte)(unsafe.Add(from, i))
		}
	} else {
		for n != 0 {
			n--
			*(*byte)(unsafe.Add(to, n)) = *(*byte)(unsafe.Add(from, n))
		}
	}
}

//go:nosplit
func makeslice(typ unsafe.Pointer, length, capacity int) unsafe.Pointer {
	size := *(*uintptr)(typ)
	if length < 0 || capacity < length || size > maxObject || uintptr(capacity) > maxObject/max(size, 1) {
		exit(90)
	}
	return mallocgc(uintptr(capacity)*size, typ, true)
}

//go:nosplit
func growslice(old unsafe.Pointer, newLen, oldCap, added int, typ unsafe.Pointer) slice {
	size := *(*uintptr)(typ)
	if added < 0 || newLen < added || newLen <= oldCap {
		exit(90)
	}
	capacity := oldCap * 2
	if capacity < newLen {
		capacity = newLen
	}
	if size != 0 && uintptr(capacity) > maxObject/size {
		capacity = newLen
	}
	p := makeslice(typ, newLen, capacity)
	memmove(p, old, uintptr(newLen-added)*size)
	return slice{p, newLen, capacity}
}

//go:nosplit
func slicebytetostring(buf *[32]byte, p *byte, n int) string {
	if n < 0 || n > maxObject {
		exit(90)
	}
	data := mallocgc(uintptr(n), nil, true)
	memmove(data, unsafe.Pointer(p), uintptr(n))
	return unsafe.String((*byte)(data), n)
}

//go:nosplit
func concatbyte2(buf *[32]byte, a, b string) []byte {
	if len(a) > maxObject-len(b) {
		exit(90)
	}
	data := mallocgc(uintptr(len(a)+len(b)), nil, true)
	memmove(data, unsafe.Pointer(unsafe.StringData(a)), uintptr(len(a)))
	memmove(unsafe.Add(data, len(a)), unsafe.Pointer(unsafe.StringData(b)), uintptr(len(b)))
	return unsafe.Slice((*byte)(data), len(a)+len(b))
}

//go:nosplit
func panicunsafestringlen() { exit(90) }

//go:nosplit
func panicunsafestringnilptr() { exit(90) }

//go:nosplit
func panicunsafeslicelen() { exit(90) }

//go:nosplit
func panicunsafeslicenilptr() { exit(90) }

//go:nosplit
func memequal8(a, b unsafe.Pointer) bool { return *(*byte)(a) == *(*byte)(b) }

//go:nosplit
func memequal(a, b unsafe.Pointer, n uintptr) bool {
	for i := uintptr(0); i < n; i++ {
		if *(*byte)(unsafe.Add(a, i)) != *(*byte)(unsafe.Add(b, i)) {
			return false
		}
	}
	return true
}

//go:nosplit
func stringtoslicebyte(buf *[32]byte, s string) []byte {
	p := mallocgc(uintptr(len(s)), nil, true)
	memmove(p, unsafe.Pointer(unsafe.StringData(s)), uintptr(len(s)))
	return unsafe.Slice((*byte)(p), len(s))
}
