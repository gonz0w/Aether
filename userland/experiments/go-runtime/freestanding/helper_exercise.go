// SPDX-License-Identifier: BSD-2-Clause
package main

import "aether/runtime"

var helperRoot []byte
var helperText string

//go:noinline
//go:nosplit
func buildCommand(n int) string {
	b := make([]byte, 0, 8)
	for i := 0; i < n; i++ {
		b = append(b, byte('A'+i%26))
	}
	return string(b)
}

//go:nosplit
func helperExercise() {
	if frame("bad\nline", 1000) != nil || frame("bad\rline", 1000) != nil || frame("bad\x00line", 1000) != nil || frame("", 1000) != nil {
		runtime.Exit(100)
	}
	helperText = buildCommand(1000)
	helperRoot = frame(helperText, 1000)
	if len(helperRoot) != 1001 || helperRoot[1000] != '\n' || frame(helperText, 999) != nil {
		runtime.Exit(101)
	}
	runtime.GC()
	for i := 0; i < 1000; i++ {
		if helperRoot[i] != byte('A'+i%26) || helperText[i] != helperRoot[i] {
			runtime.Exit(102)
		}
	}
	rest := helperRoot
	for len(rest) != 0 {
		n := min(16, len(rest))
		var ok bool
		rest, ok = progress(rest, n, false)
		if !ok {
			runtime.Exit(103)
		}
	}
	if _, ok := progress(helperRoot, 0, false); ok {
		runtime.Exit(104)
	}
	if _, ok := progress(helperRoot, -1, false); ok {
		runtime.Exit(105)
	}
	if _, ok := progress(helperRoot, len(helperRoot)+1, false); ok {
		runtime.Exit(106)
	}
	if left, ok := progress(helperRoot, 7, true); ok || len(left) != 994 {
		runtime.Exit(107)
	}
	helperText = buildCommand(4096)
	helperRoot = frame(helperText, 4096)
	runtime.GC()
	if len(helperRoot) != 4097 || helperRoot[4096] != '\n' || frame(helperText, 4095) != nil {
		runtime.Exit(108)
	}
	for i := 0; i < 4096; i++ {
		if helperRoot[i] != byte('A'+i%26) || helperText[i] != helperRoot[i] {
			runtime.Exit(109)
		}
	}
	helperRoot = nil
	helperText = ""
	runtime.GC()
}
