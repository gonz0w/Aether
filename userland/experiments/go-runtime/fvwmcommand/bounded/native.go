// SPDX-License-Identifier: BSD-2-Clause
package main

import "aether/runtime"

type stream struct {
	deadline          int64
	cancelled, joined bool
	result            int
}

var private stream
var client exchange

//go:nosplit
func (s *stream) active() bool {
	now := runtime.Now()
	return !s.cancelled && now >= 0 && now < s.deadline
}

//go:nosplit
func (s *stream) send(frame string) bool {
	data := []byte(frame)
	for len(data) > 0 && s.active() {
		n := runtime.Send(&data[0], int32(len(data)))
		if n <= 0 || int(n) > len(data) {
			return false
		}
		data = data[n:]
	}
	return len(data) == 0
}

//go:nosplit
func (s *stream) read(p *byte) int {
	for attempts := 0; attempts < 100000 && !s.cancelled; attempts++ {
		n := runtime.Receive(p, 1)
		if n != -11 {
			if !s.active() {
				return 0
			}
			return int(n)
		}
		runtime.Yield()
		runtime.Sleep(1_000_000)
	}
	return 0
}

//go:nosplit
func reader() {
	private.result = client.run(&private, filesQuery)
	if !private.active() {
		private.result = disconnected
	}
	private.joined = true
}

//go:nosplit
func watchdog() {
	for !private.joined {
		if !private.active() {
			private.cancelled = true
			return
		}
		runtime.Sleep(1_000_000)
	}
}

//go:nosplit
func commandExchange() {
	var which byte
	if runtime.ReceiveWrong(&which) != -9 {
		runtime.Exit(110)
	}
	for i := 0; i < 100000; i++ {
		n := runtime.Receive(&which, 1)
		if n == 1 {
			break
		}
		if n != -11 {
			runtime.Exit(111)
		}
		runtime.Yield()
	}
	if which != 1 && which != 2 {
		runtime.Exit(112)
	}
	now := runtime.Now()
	if now < 0 || now > (1<<63-1)-limitNS {
		runtime.Exit(113)
	}
	private.deadline = now + limitNS
	// A shorter parent deadline exercises cancellation while admission stalls.
	if which == 1 {
		private.deadline = now + 50_000_000
	}
	go reader()
	go watchdog()
	runtime.Run()
	if !private.joined {
		runtime.Exit(114)
	}
	if which == 1 {
		if !private.cancelled || private.result != disconnected || runtime.Now() < private.deadline {
			runtime.Exit(115)
		}
	} else {
		d := &client.doc
		reply := d.field(0, "reply")
		result := d.field(reply, "result")
		if private.result != complete || private.cancelled || result == 0 || d.value[d.field(result, "integer")] != "9007199254740993" {
			runtime.Exit(116)
		}
	}
	private.cancelled = true
	if private.send(modeFrame) {
		runtime.Exit(117)
	}
}
