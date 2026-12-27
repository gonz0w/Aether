// SPDX-License-Identifier: BSD-2-Clause
package main

import (
	"aether/runtime"
	"testing"
	"unsafe"
)

func valid() [304]byte {
	return validSession(1, 123)
}
func validSession(epoch uint32, reader uint64) [304]byte {
	var b [304]byte
	copy(b[:], "AEFDB001")
	put(b[:], 8, 1)
	put(b[:], 12, 304)
	copy(b[16:], "AEFSH001")
	for i, n := range []uint32{29, 7, 4, epoch, epoch*7 + 2, epoch} {
		put(b[:], 24+i*4, n)
	}
	copy(b[48:], "AEFDT001")
	put(b[:], 56, uint32(reader))
	put(b[:], 60, uint32(reader>>32))
	put(b[:], 64, 16)
	return b
}
func TestRestartStartupRequiresMatchingIdentityAndFreshChannel(t *testing.T) {
	const reader = uint64(0xd1230201)
	b := validSession(2, reader)
	if !validate(&b, 0x40000205, uintptr(reader), 19, 16) {
		t.Fatal("second session startup")
	}
	for i := range b {
		x := b
		x[i] ^= 1
		if validate(&x, 0x40000205, uintptr(reader), 19, 16) {
			t.Fatal("accepted byte", i)
		}
	}
	old := valid()
	if validate(&old, 0x40000205, uintptr(reader), 19, 16) ||
		validate(&b, 0x40000105, 123, 12, 9) ||
		validate(&b, 0x40000205, 123, 19, 16) {
		t.Fatal("accepted old session identity or channel")
	}
	for _, epoch := range []uint32{0, 3} {
		x := validSession(epoch, reader)
		if validate(&x, uintptr(0x40000005|epoch<<8), uintptr(reader), int64(epoch*7+5), int64(epoch*7+2)) {
			t.Fatal("accepted unsupported session", epoch)
		}
	}
}
func TestStartupRejectsEveryUnexpectedByte(t *testing.T) {
	b := valid()
	if !validate(&b, 0x40000105, 123, 12, 9) {
		t.Fatal("valid startup")
	}
	for i := range b {
		x := b
		x[i] ^= 1
		if validate(&x, 0x40000105, 123, 12, 9) {
			t.Fatal("accepted byte", i)
		}
	}
	for _, n := range [][3]int64{{0x40000104, 12, 9}, {0x40000105, 11, 9}, {0x40000105, 12, 7}} {
		if validate(&b, uintptr(n[0]), 123, n[1], n[2]) {
			t.Fatal("identity")
		}
	}
	for i := 56; i < 64; i++ {
		b[i] = 0
	}
	if validate(&b, 0x40000105, 123, 12, 9) {
		t.Fatal("zero generation")
	}
}
func reset(replyData []byte) {
	failed = false
	runtime.Input = replyData
	runtime.Output = nil
	runtime.Closed = false
	runtime.Idle = false
}
func TestPartialIOAndExactReply(t *testing.T) {
	var b [32]byte
	put(b[:], 0, 37)
	reset(b[:])
	runtime.Idle = true
	if exchange(1, 16, nil, 1) != 37 || len(runtime.Output) != 32 {
		t.Fatal("socket")
	}
	if word(runtime.Output, 0) != 0x534b || word(runtime.Output, 8) != 16 {
		t.Fatal("wire")
	}
	b[4] = 1
	reset(b[:])
	if exchange(1, 16, nil, 1) != -5 || !failed {
		t.Fatal("tail")
	}
	b = [32]byte{}
	put(b[:], 0, 2)
	reset(b[:])
	if exchange(7, 37, nil, 1) != -5 {
		t.Fatal("oversize")
	}
	reset(nil)
	if exchange(1, 16, nil, 1) != -5 {
		t.Fatal("eof")
	}
	reset(b[:])
	runtime.Closed = true
	if exchange(1, 16, nil, 1) != -5 {
		t.Fatal("loss")
	}
}
func TestCommandAndBoundedLine(t *testing.T) {
	var responses []byte
	for range "request " + request0 {
		var b [32]byte
		put(b[:], 0, 1)
		responses = append(responses, b[:]...)
	}
	reset(responses)
	socket = 11
	if !send("request " + request0) {
		t.Fatal("partial send")
	}
	var text []byte
	for i := 0; i < len(runtime.Output); i += 32 {
		text = append(text, runtime.Output[i+16])
	}
	if string(text) != "request "+request0 {
		t.Fatal("changed command")
	}
	for _, input := range []string{response0, "{\"connection_profile\":{\"version\":\"1\"}}\n"} {
		var packets []byte
		for i := range len(input) {
			var b [32]byte
			put(b[:], 0, 1)
			b[16] = input[i]
			packets = append(packets, b[:]...)
		}
		reset(packets)
		if !line(input, input != response0) {
			t.Fatal("line")
		}
	}
	reset(make([]byte, 32))
	if line(response0, false) {
		t.Fatal("early eof")
	}
}

var initialStack = [80]uintptr{1, 1, 0, 0, 0xa000, 0x40000105, 0xa001, 123, 0xa002, 124}

func TestExitAfterSocketClose(t *testing.T) {
	startup = uintptr(unsafe.Pointer(&initialStack[0]))
	frame := valid()
	reset(frame[:])
	packet := func(n uint32, value byte) {
		var b [32]byte
		put(b[:], 0, n)
		b[16] = value
		runtime.Input = append(runtime.Input, b[:]...)
	}
	lineReply := func(text string) {
		for i := range len(text) {
			packet(1, text[i])
		}
	}
	packet(37, 0)
	packet(0, 0)
	lineReply("{\"connection_profile\":{\"version\":\"1\"}}\n")
	for i, req := range []string{request0, request1, request2, request3} {
		for range "request " + req {
			packet(1, 0)
		}
		lineReply([]string{response0, response1, response2, response3}[i])
	}
	packet(0, 0)
	defer func() {
		if status := recover(); status != int32(0) || len(runtime.Input) != 0 {
			t.Fatalf("unexpected exit %v with %d reply bytes left", status, len(runtime.Input))
		}
		last := runtime.Output[len(runtime.Output)-32:]
		if word(last, 4) != 8 || word(last, 8) != 37 {
			t.Fatal("socket left open")
		}
	}()
	main()
}
