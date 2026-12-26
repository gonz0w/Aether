// SPDX-License-Identifier: BSD-2-Clause
package main

import (
	"aether/runtime"
	"testing"
)

func event(id, name string) string {
	return "{\"window_name\":{\"window\":\"" + id + "\",\"name\":\"" + name + "\"}}\n"
}
func TestManagedWindows(t *testing.T) {
	runtime.Fail = false
	runtime.Input = event("0x123", "Aether Terminal") + event("0x456", "Aether Status")
	first, one := windowEvent()
	second, two := windowEvent()
	if first != 0x123 || second != 0x456 || first == second || one != 1 || two != 2 {
		t.Fatal(first, second)
	}
	runtime.Input = event("0x456", "Aether Status") + event("0x123", "Aether Terminal")
	second, two = windowEvent()
	first, one = windowEvent()
	if first != 0x123 || second != 0x456 || one != 1 || two != 2 {
		t.Fatal("reverse order")
	}
	for _, line := range []string{"", "{}\n", event("0x0", "Aether Terminal"), event("0x100000000", "Aether Terminal"), event("0xz", "Aether Terminal"), event("0x123", "other")} {
		runtime.Input = line
		if id, _ := windowEvent(); id != 0 {
			t.Fatal("accepted", line)
		}
	}
	runtime.Fail = true
	runtime.Input = event("0x123", "Aether Terminal")
	if id, _ := windowEvent(); id != 0 {
		t.Fatal("transport")
	}
	runtime.Fail = false
}
func TestBanner(t *testing.T) {
	for _, entry := range []struct {
		line  string
		valid bool
	}{
		{"{\"connection_profile\":{\"version\":\"1.1.6\",\"version_info\":\"native\",\"request_version\":1,\"request_prefix\":\"request \"}}\n", true},
		{"{}\n", false}, {"{\"connection_profile\":{\"version\":\"1.1.6", false},
	} {
		runtime.Input = entry.line
		if receiveBanner() != entry.valid {
			t.Fatal(entry.line)
		}
	}
}

// Standalone client_reply maps an empty parser ID to a null reply ID.
func TestMalformedRequestID(t *testing.T) {
	runtime.Fail = false
	runtime.Input = `{"reply":{"version":1,"id":null,"status":"error","error":{"code":"invalid_request"}}}` + "\n"
	if !receive(response3) {
		t.Fatal("rejected the standalone module's missing ID")
	}
	runtime.Input = `{"reply":{"version":1,"id":"","status":"error","error":{"code":"invalid_request"}}}` + "\n"
	if receive(response3) {
		t.Fatal("accepted an empty string in place of null")
	}
}

func TestWindowPair(t *testing.T) {
	a := event("0x101", "Aether Terminal")
	b := event("0x202", "Aether Status")
	for _, tc := range []struct {
		input  string
		status int32
	}{
		{a + b, 0}, {b + a, 0}, {a + a + b, 0}, {"", 80}, {"{}\n", 81}, {b, 82}, {b + "{}\n", 83},
		{a + event("0x101", "Aether Status"), 84}, {b + event("0x101", "Aether Status"), 84},
		{a + a + a + a + a + a + a + a + a + b, 85},
	} {
		runtime.Input = tc.input
		if got := windowPair(); got != tc.status {
			t.Fatalf("status %d, want %d", got, tc.status)
		}
	}
}
