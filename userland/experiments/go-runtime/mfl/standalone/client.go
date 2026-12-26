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
const response3 = "{\"reply\":{\"version\":1,\"id\":null,\"status\":\"error\",\"error\":{\"code\":\"invalid_request\"}}}\n"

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
			return string(data[:used]) == expected
		}
		if used == len(data) {
			return false
		}
	}
	return false
}

//go:nosplit
func windowEvent() (uint32, uint32) {
	data := make([]byte, 256)
	used := 0
	for attempts := 0; attempts < 100000; attempts++ {
		n := runtime.Receive(&data[used], 1)
		if n == -11 {
			runtime.Yield()
			continue
		}
		if n != 1 {
			return 0, 1
		}
		used++
		if data[used-1] == '\n' {
			break
		}
		if used == len(data) {
			return 0, 0
		}
	}
	if used == 0 || data[used-1] != '\n' {
		return 0, 1
	}
	const prefix = "{\"window_name\":{\"window\":\"0x"
	suffix := "\",\"name\":\"Aether Terminal\"}}\n"
	var name uint32 = 1
	if used >= len(suffix) && string(data[used-len(suffix):used]) != suffix {
		suffix = "\",\"name\":\"Aether Status\"}}\n"
		name = 2
	}
	if used < len(prefix)+1+len(suffix) || used > len(prefix)+8+len(suffix) {
		return 0, 0
	}
	for i := 0; i < len(prefix); i++ {
		if data[i] != prefix[i] {
			return 0, 0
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
			return 0, 0
		}
		xid = xid*16 + uint32(digit)
	}
	if xid == 0 {
		return 0, 0
	}
	if string(data[end:used]) != suffix {
		return 0, 0
	}
	return xid, name
}

//go:nosplit
func windowPair() int32 {
	first, name := windowEvent()
	if first == 0 {
		if name != 0 {
			return 80
		}
		return 81
	}
	// FVWM can refresh a title. A repeated notification never proves
	// another window, and conflicting identity changes fail immediately.
	for i := 0; i < 8; i++ {
		next, nextName := windowEvent()
		if next == 0 {
			if nextName != 0 {
				return 82
			}
			return 83
		}
		if first == next && name == nextName {
			continue
		}
		if first == next || name == nextName {
			return 84
		}
		return 0
	}
	return 85
}

//go:nosplit
func receiveBanner() bool {
	const prefix = "{\"connection_profile\":{\"version\":\""
	data := make([]byte, 256)
	used := 0
	for attempts := 0; attempts < 100000 && used < len(data); attempts++ {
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
			if used < len(prefix)+3 {
				return false
			}
			return string(data[:len(prefix)]) == prefix && string(data[used-3:used]) == "}}\n"
		}
	}
	return false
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
	if !receiveBanner() || !send("request "+request0) || !receive(response0) {
		runtime.Exit(73)
	}
	if !send("request "+request1) || !receive(response1) {
		runtime.Exit(74)
	}
	if !send("request "+request2) || !receive(response2) {
		runtime.Exit(75)
	}
	if !send("request "+request3) || !receive(response3) {
		runtime.Exit(76)
	}
	if !send("set window_name\n") {
		runtime.Exit(78)
	}
	runtime.Exit(windowPair())
}
