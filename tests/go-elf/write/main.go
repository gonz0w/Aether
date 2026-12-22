// SPDX-License-Identifier: BSD-2-Clause
package main

import "os"

func main() {
	if n, err := os.Stdout.WriteString("go414\n"); n != 6 || err != nil {
		os.Exit(1)
	}
}
