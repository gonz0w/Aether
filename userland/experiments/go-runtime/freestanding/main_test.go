// SPDX-License-Identifier: BSD-2-Clause

package main

import (
	"aether/runtime"
	"testing"
)

func TestProgram(t *testing.T) {
	const msg = "Go on Aether\n"
	for i, result := range []int32{13, 1, 0, -11, -13} {
		runtime.Result = result
		main()
		want := int32(74)
		if result == int32(len(msg)) {
			want = 0
		}
		if runtime.Status != want || runtime.Writes != i+1 || runtime.Exits != i+1 || runtime.Payload != msg {
			t.Fatalf("write result %d, status %d, writes %d, exits %d, payload %q", result, runtime.Status, runtime.Writes, runtime.Exits, runtime.Payload)
		}
	}
	seen := make(map[*[16]byte]bool)
	for i := 5; i < 4096; i++ {
		p := runtime.Reserve()
		if p == nil || seen[p] || *p != [16]byte{} {
			t.Fatalf("bad storage at slot %d", i)
		}
		seen[p] = true
		p[0] = 1
	}
	main()
	if runtime.Status != 70 || runtime.Exits != 6 || runtime.Writes != 5 || runtime.Reserve() != nil {
		t.Fatal("exhaustion did not fail closed")
	}
}
