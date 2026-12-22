// SPDX-License-Identifier: BSD-2-Clause

package main

import "aether/runtime"

//go:nosplit
func main() {
	const message = "Go on Aether\n"
	b := runtime.Reserve()
	if b == nil {
		runtime.Exit(70)
		return
	}
	for i := 0; i < len(message); i++ {
		b[i] = message[i]
	}
	// One write only. Do not spin on backpressure or report partial success.
	if runtime.Write(b, int32(len(message))) != int32(len(message)) {
		runtime.Exit(74)
		return
	}
	runtime.Exit(0)
}
