// SPDX-License-Identifier: BSD-2-Clause
package main

import "testing"

func TestFrames(t *testing.T) {
	for _, bad := range []string{"", "a\n", "a\r", "a\x00"} {
		if frame(bad, 4096) != nil {
			t.Fatal("accepted invalid line")
		}
	}
	for _, limit := range []int{1000, 4096} {
		command := make([]byte, limit)
		for i := range command {
			command[i] = 'a'
		}
		data := frame(string(command), limit)
		if len(data) != limit+1 || data[limit] != '\n' || frame(string(command), limit-1) != nil {
			t.Fatal("boundary")
		}
		for len(data) > 0 {
			n := min(len(data), 16)
			left, ok := progress(data, n, false)
			if !ok || len(left) != len(data)-n {
				t.Fatal("short progress")
			}
			data = left
		}
	}
	for _, n := range []int{-1, 0, 4} {
		if _, ok := progress([]byte("abc"), n, false); ok {
			t.Fatal("invalid progress")
		}
	}
	if left, ok := progress([]byte("abc"), 1, true); ok || string(left) != "bc" {
		t.Fatal("partial failure")
	}
}
