// SPDX-License-Identifier: BSD-2-Clause
package main

import (
	"aether/runtime"
	"testing"
)

func TestLiveWindow(t *testing.T) {
	valid := []string{"0x1", "0x1234", "0xffffffff"}
	for _, id := range valid {
		runtime.Input = "{\"window_name\":{\"window\":\"" + id + "\",\"name\":\"Aether Terminal\"}}\n"
		if !windowEvent() {
			t.Fatal(id)
		}
	}
	for _, line := range []string{"", "{}\n", "{\"window_name\":{\"window\":\"0x0\",\"name\":\"Aether Terminal\"}}\n", "{\"window_name\":{\"window\":\"0x100000000\",\"name\":\"Aether Terminal\"}}\n", "{\"window_name\":{\"window\":\"0xz\",\"name\":\"Aether Terminal\"}}\n", "{\"window_name\":{\"window\":\"0x1234\",\"name\":\"other\"}}\n"} {
		runtime.Input = line
		if windowEvent() {
			t.Fatal("accepted", line)
		}
	}
	runtime.Fail = true
	runtime.Input = "x"
	if windowEvent() {
		t.Fatal("transport failure accepted")
	}
}
