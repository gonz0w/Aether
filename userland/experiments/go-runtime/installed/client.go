// SPDX-License-Identifier: BSD-2-Clause
package main

import (
	"aether/runtime"
	"unsafe"
)

var startup uintptr
var socket int32
var failed bool
var request, reply [32]byte

//go:nosplit
func word(p []byte, at int) uint32 {
	return uint32(p[at]) | uint32(p[at+1])<<8 | uint32(p[at+2])<<16 | uint32(p[at+3])<<24
}

//go:nosplit
func put(p []byte, at int, n uint32) {
	for i := 0; i < 4; i++ {
		p[at+i] = byte(n >> uint(i*8))
	}
}

//go:nosplit
func move(p []byte, writing bool) bool {
	for attempts := 0; len(p) > 0 && attempts < 100000; attempts++ {
		var n int32
		if writing {
			n = runtime.RawWrite(&p[0], int32(len(p)))
		} else {
			n = runtime.RawRead(&p[0], int32(len(p)))
		}
		if n == -11 {
			runtime.Yield()
			continue
		}
		if n <= 0 || int(n) > len(p) {
			return false
		}
		p = p[n:]
	}
	return len(p) == 0
}

//go:nosplit
func exchange(op uint32, handle int32, data []byte, count int) int32 {
	if failed || count < 0 || count > 16 || len(data) > count {
		return -5
	}
	request = [32]byte{}
	reply = [32]byte{}
	put(request[:], 0, 0x534b)
	put(request[:], 4, op)
	put(request[:], 8, uint32(handle))
	put(request[:], 12, uint32(count))
	for i := 0; i < len(data); i++ {
		request[16+i] = data[i]
	}
	if !move(request[:], true) || !move(reply[:], false) {
		failed = true
		return -5
	}
	result := int32(word(reply[:], 0))
	if result < -4095 || (op == 1 && result == 0) || ((op == 6 || op == 7) && result > int32(count)) || ((op == 4 || op == 8) && result > 0) {
		failed = true
		return -5
	}
	for i := 4; i < 32; i++ {
		if op == 7 && result > 0 && i >= 16 && i < 16+int(result) {
			continue
		}
		if reply[i] != 0 {
			failed = true
			return -5
		}
	}
	return result
}

//go:nosplit
func send(text string) bool {
	for at, attempts := 0, 0; attempts < 100000; attempts++ {
		if at == len(text) {
			return true
		}
		n := len(text) - at
		if n > 16 {
			n = 16
		}
		result := exchange(6, socket, []byte(text[at:at+n]), n)
		if result == -11 {
			runtime.Yield()
			continue
		}
		if result <= 0 {
			return false
		}
		at += int(result)
	}
	return false
}

//go:nosplit
func line(expected string, banner bool) bool {
	var data [256]byte
	for at, attempts := 0, 0; at < len(data) && attempts < 100000; attempts++ {
		n := exchange(7, socket, nil, 1)
		if n == -11 {
			runtime.Yield()
			continue
		}
		if n != 1 {
			return false
		}
		data[at] = reply[16]
		at++
		if data[at-1] == '\n' {
			if banner {
				const prefix = "{\"connection_profile\":{\"version\":\""
				return at >= len(prefix)+3 && string(data[:len(prefix)]) == prefix && string(data[at-3:at]) == "}}\n"
			}
			return string(data[:at]) == expected
		}
	}
	return false
}

//go:nosplit
func validate(frame *[304]byte, memory, reader uintptr, pid, parent int64) bool {
	epoch := uint32(memory>>8) & 0xffff
	if epoch < 1 || epoch > 2 || memory != uintptr(0x40000005|epoch<<8) ||
		pid != int64(epoch*7+5) || parent != int64(epoch*7+2) {
		return false
	}
	expected := [304]byte{}
	for i := 0; i < 8; i++ {
		expected[i] = "AEFDB001"[i]
	}
	put(expected[:], 8, 1)
	put(expected[:], 12, 304)
	for i := 0; i < 8; i++ {
		expected[16+i] = "AEFSH001"[i]
	}
	put(expected[:], 24, 29)
	put(expected[:], 28, 7)
	put(expected[:], 32, 4)
	put(expected[:], 36, epoch)
	put(expected[:], 40, epoch*7+2)
	put(expected[:], 44, epoch)
	for i := 0; i < 8; i++ {
		expected[48+i] = "AEFDT001"[i]
	}
	// Channel identity is supplied by the actual owner, never selected by Go.
	if reader == 0 || uint64(word(frame[:], 56))|uint64(word(frame[:], 60))<<32 != uint64(reader) {
		return false
	}
	for i := 56; i < 64; i++ {
		expected[i] = frame[i]
	}
	put(expected[:], 64, 16)
	for i := 0; i < 304; i++ {
		if frame[i] != expected[i] {
			return false
		}
	}
	return true
}

//go:nosplit
func main() {
	words := unsafe.Slice((*uintptr)(unsafe.Pointer(startup)), 80)
	if words[0] > 4 {
		runtime.Exit(70)
		return
	}
	at := int(words[0]) + 2
	for at < 16 && words[at] != 0 {
		at++
	}
	at++
	var r, w, m uintptr
	for ; at+1 < len(words); at += 2 {
		tag := words[at]
		if tag == 0 {
			break
		}
		switch tag {
		case 0xa000:
			m = words[at+1]
		case 0xa001:
			r = words[at+1]
		case 0xa002:
			w = words[at+1]
		}
	}
	if r == 0 || w == 0 || r == w {
		runtime.Exit(71)
		return
	}
	runtime.Channels(r, w)
	var frame [304]byte
	if !move(frame[:], false) || !validate(&frame, m, r, runtime.Call(0x10027, 0, 0, 0, 0), runtime.Call(0x1006e, 0, 0, 0, 0)) {
		runtime.Exit(72)
		return
	}
	if runtime.Call(0x20004, 0, 0, 0, 0) != 0 {
		runtime.Exit(73)
		return
	}
	socket = exchange(1, 16, nil, 1)
	ok := socket > 0 && exchange(4, socket, []byte("/tmp/f"), 6) == 0 && line("", true)
	if ok {
		ok = send("request "+request0) && line(response0, false)
	}
	if ok {
		ok = send("request "+request1) && line(response1, false)
	}
	if ok {
		ok = send("request "+request2) && line(response2, false)
	}
	if ok {
		ok = send("request "+request3) && line(response3, false)
	}
	if socket > 0 {
		ok = exchange(8, socket, nil, 0) == 0 && ok
	}
	// Kernel exit retires both channels. Early writer EOF while this process
	// is live is a protocol error for the supervisor.
	if ok {
		runtime.Exit(0)
	} else {
		runtime.Exit(74)
	}
}

const request0 = "{\"version\":1,\"id\":\"r\",\"method\":\"set_mode\",\"mode\":\"read-only\"}\n"
const response0 = "{\"reply\":{\"version\":1,\"id\":\"r\",\"status\":\"ok\",\"result\":{\"read_only\":true,\"provider_watch\":false,\"provider_filter\":null,\"operation_watch\":false,\"operation_filter\":null,\"subscriptions\":[]}}}\n"
const request1 = "{\"version\":1,\"id\":\"q\",\"method\":\"query\",\"resource\":\"connection\"}\n"
const response1 = "{\"reply\":{\"version\":1,\"id\":\"q\",\"status\":\"ok\",\"result\":{\"read_only\":true,\"provider_watch\":false,\"provider_filter\":null,\"operation_watch\":false,\"operation_filter\":null,\"subscriptions\":[]}}}\n"
const request2 = "{\"version\":1,\"id\":\"d\",\"method\":\"action\",\"resource\":\"settings\",\"operation\":\"preview\",\"generation\":\"00000000000000000000000000000000\",\"provider\":\"00000000000000000000000000000000\",\"values\":{\"transparency\":false}}\n"
const response2 = "{\"reply\":{\"version\":1,\"id\":\"d\",\"status\":\"error\",\"error\":{\"code\":\"read_only\"}}}\n"
const request3 = "{\"version\":1,\"id\":\"m\",\"id\":\"dupe\",\"method\":\"query\",\"resource\":\"connection\"}\n"
const response3 = "{\"reply\":{\"version\":1,\"id\":null,\"status\":\"error\",\"error\":{\"code\":\"invalid_request\"}}}\n"
