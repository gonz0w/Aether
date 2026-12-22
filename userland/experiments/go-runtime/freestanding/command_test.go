// SPDX-License-Identifier: BSD-2-Clause
package main

import (
	"aether/runtime"
	"testing"
)

func TestCommandExchange(t *testing.T) {
	defer func() { runtime.Exits = 0 }()
	runtime.CommandInput = admitted + answerA + "{\"reply\":{\"id\":\"wrong\"}}\n"
	runtime.CommandOutput = ""
	runtime.CommandFailed = false
	runtime.Exits = 0
	runtime.CommandWaits = 2
	runtime.CommandYields = 0
	commandExchange()
	if runtime.CommandYields != 2 || runtime.Exits != 0 || runtime.CommandOutput != admission+queryA+queryB || runtime.CommandInput != "" {
		t.Fatal("request/response order, ID denial or partial transfer")
	}
	for _, reply := range []string{"", "{}\n", admitted, "{\"reply\":\n", answerB} {
		runtime.CommandInput = reply
		if receive(answerA) {
			t.Fatalf("accepted %q", reply)
		}
	}
	runtime.CommandFailed = true
	if sendRequest(queryA) || receive(answerA) {
		t.Fatal("transport failure accepted")
	}
	runtime.CommandFailed = false
	runtime.CommandOutput = ""
	if sendRequest("request {\"method\":\"action\"}\n") || runtime.CommandOutput != "" {
		t.Fatal("effect request escaped")
	}
}
