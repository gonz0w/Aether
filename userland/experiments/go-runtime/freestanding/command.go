// SPDX-License-Identifier: BSD-2-Clause
package main

import "aether/runtime"

const admission = "request {\"version\":1,\"id\":\"readonly\",\"method\":\"set_mode\",\"mode\":\"read-only\"}\n"
const queryA = "request {\"version\":1,\"id\":\"a\",\"method\":\"query\",\"resource\":\"appearance\"}\n"
const queryB = "request {\"version\":1,\"id\":\"b\",\"method\":\"query\",\"resource\":\"appearance\"}\n"
const admitted = "{\"reply\":{\"version\":1,\"id\":\"readonly\",\"status\":\"ok\",\"result\":{\"read_only\":true}}}\n"
const answerA = "{\"reply\":{\"version\":1,\"id\":\"a\",\"status\":\"ok\",\"result\":{\"generation\":\"one\"}}}\n"
const answerB = "{\"reply\":{\"version\":1,\"id\":\"b\",\"status\":\"ok\",\"result\":{\"generation\":\"one\"}}}\n"

// A closed read-only selection. The source string conveys no endpoint authority.
//
//go:nosplit
func allowedRequest(text string) bool { return text == admission || text == queryA || text == queryB }

//go:nosplit
func sendRequest(text string) bool {
	if !allowedRequest(text) {
		return false
	}
	data := []byte(text)
	for len(data) > 0 {
		n := runtime.Send(&data[0], int32(len(data)))
		if n <= 0 || int(n) > len(data) {
			return false
		}
		data = data[n:]
	}
	return true
}

// Exact JSON replies make this first client fail closed on unknown fields,
// alternate encodings, absent admission, mismatched IDs and malformed data.
//
//go:nosplit
func receive(expected string) bool {
	buffer := make([]byte, 128)
	used := 0
	for attempts := 0; attempts < 100000; attempts++ {
		n := runtime.Receive(&buffer[used], int32(len(buffer)-used))
		if n == -11 {
			runtime.Yield()
			continue
		}
		if n <= 0 || int(n) > len(buffer)-used {
			return false
		}
		used += int(n)
		for i := 0; i < used; i++ {
			if buffer[i] == '\n' {
				return i == used-1 && string(buffer[:used]) == expected
			}
		}
		if used == len(buffer) {
			return false
		}
	}
	return false
}

//go:nosplit
func commandExchange() {
	var b byte
	if runtime.ReceiveWrong(&b) != -9 || sendRequest("request {\"method\":\"action\"}\n") {
		runtime.Exit(110)
	}
	if !sendRequest(admission) || !receive(admitted) {
		runtime.Exit(111)
	}
	if !sendRequest(queryA) || !receive(answerA) {
		runtime.Exit(112)
	}
	if !sendRequest(queryB) || receive(answerB) {
		runtime.Exit(113)
	}
}
