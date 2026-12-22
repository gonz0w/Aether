// SPDX-License-Identifier: BSD-2-Clause
package main

import "syscall"

func main() {
	if n, err := syscall.Write(1, []byte("go414\n")); n != 6 || err != nil {
		syscall.Exit(1)
	}
}
