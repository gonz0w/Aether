// SPDX-License-Identifier: BSD-2-Clause
package main

import (
	"aether/runtime"
	"unsafe"
)

var startup uintptr

const request0 = "{\"version\":1,\"id\":\"r\",\"method\":\"set_mode\",\"mode\":\"read-only\"}\n"
const response0 = "{\"reply\":{\"version\":1,\"id\":\"r\",\"status\":\"ok\",\"result\":{\"read_only\":true,\"provider_watch\":false,\"provider_filter\":null,\"operation_watch\":false,\"operation_filter\":null,\"subscriptions\":[]}}}\n"
const request1 = "{\"version\":1,\"id\":\"q\",\"method\":\"query\",\"resource\":\"connection\"}\n"
const response1 = "{\"reply\":{\"version\":1,\"id\":\"q\",\"status\":\"ok\",\"result\":{\"read_only\":true,\"provider_watch\":false,\"provider_filter\":null,\"operation_watch\":false,\"operation_filter\":null,\"subscriptions\":[]}}}\n"
const request2 = "{\"version\":1,\"id\":\"d\",\"method\":\"action\",\"resource\":\"settings\",\"operation\":\"preview\",\"generation\":\"00000000000000000000000000000000\",\"provider\":\"00000000000000000000000000000000\",\"values\":{\"transparency\":false}}\n"
const response2 = "{\"reply\":{\"version\":1,\"id\":\"d\",\"status\":\"error\",\"error\":{\"code\":\"read_only\"}}}\n"
const request3 = "{\"version\":1,\"id\":\"m\",\"id\":\"dupe\",\"method\":\"query\",\"resource\":\"connection\"}\n"
const response3 = "{\"reply\":{\"version\":1,\"id\":\"\",\"status\":\"error\",\"error\":{\"code\":\"invalid_request\"}}}\n"

//go:nosplit
func send(text string) bool {
	data := []byte(text)
	for attempts := 0; len(data) > 0 && attempts < 100000; attempts++ {
		n := runtime.Send(&data[0], int32(len(data)))
		if n == -11 {
			runtime.Yield()
			continue
		}
		if n <= 0 || int(n) > len(data) {
			return false
		}
		data = data[n:]
	}
	return len(data) == 0
}

//go:nosplit
func receive(expected string) bool {
	data := make([]byte, 512)
	used := 0
	for attempts := 0; attempts < 100000; attempts++ {
		n := runtime.Receive(&data[used], 1)
		if n == -11 {
			runtime.Yield()
			continue
		}
		if n != 1 {
			return false
		}
		used++
		if data[used-1] == '\n' {
			return string(data[:used]) == expected
		}
		if used == len(data) {
			return false
		}
	}
	return false
}

//go:nosplit
func windowEvent() bool {
	data := make([]byte, 256)
	used := 0
	for attempts := 0; attempts < 100000; attempts++ {
		n := runtime.Receive(&data[used], 1)
		if n == -11 {
			runtime.Yield()
			continue
		}
		if n != 1 {
			return false
		}
		used++
		if data[used-1] == '\n' {
			break
		}
		if used == len(data) {
			return false
		}
	}
	const prefix = "{\"window_name\":{\"window\":\"0x"
	const suffix = "\",\"name\":\"Aether Terminal\"}}\n"
	if used < len(prefix)+1+len(suffix) || used > len(prefix)+8+len(suffix) {
		return false
	}
	for i := 0; i < len(prefix); i++ {
		if data[i] != prefix[i] {
			return false
		}
	}
	end := used - len(suffix)
	var xid uint32
	for i := len(prefix); i < end; i++ {
		digit := data[i]
		if digit >= '0' && digit <= '9' {
			digit -= '0'
		} else if digit >= 'a' && digit <= 'f' {
			digit = digit - 'a' + 10
		} else {
			return false
		}
		xid = xid*16 + uint32(digit)
	}
	if xid == 0 {
		return false
	}
	return string(data[end:used]) == suffix
}

//go:nosplit
func main() {
	words := unsafe.Slice((*uintptr)(unsafe.Pointer(startup)), 72)
	if words[0] > 4 {
		runtime.Exit(70)
	}
	at := int(words[0]) + 2
	for at < 16 && words[at] != 0 {
		at++
	}
	at++
	var r, w uintptr
	for ; at+1 < len(words); at += 2 {
		tag := words[at]
		if tag == 0 {
			break
		}
		if tag == 0xa001 {
			r = words[at+1]
		}
		if tag == 0xa002 {
			w = words[at+1]
		}
	}
	if r == 0 || w == 0 {
		runtime.Exit(71)
	}
	runtime.Channels(r, w)
	var b byte
	if runtime.ReceiveWrong(&b) != -13 {
		runtime.Exit(72)
	}
	if !send(request0) || !receive(response0) {
		runtime.Exit(73)
	}
	if !send(request1) || !receive(response1) {
		runtime.Exit(74)
	}
	if !send(request2) || !receive(response2) {
		runtime.Exit(75)
	}
	if !send(request3) || !receive(response3) {
		runtime.Exit(76)
	}
	if !windowEvent() {
		runtime.Exit(77)
	}
	runtime.Exit(0)
}
