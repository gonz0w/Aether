// SPDX-License-Identifier: GPL-2.0-or-later
// Adapted from Aether Desktop transport/session.go at c83e5480ec4de0689c4f2d7a574d2b416a6ddd35.
// This program is free software; you can redistribute it and/or modify
// it under the terms of the GNU General Public License as published by
// the Free Software Foundation; either version 2, or any later version.
package main

// frame keeps sendLine's byte limits and rejection before creating a line.
// Transport ownership, deadlines and session closing belong to the caller.
//
//go:noinline
//go:nosplit
func frame(command string, limit int) []byte {
	if len(command) > limit {
		return nil
	}
	for i := 0; i < len(command); i++ {
		if command[i] == 0 || command[i] == '\r' || command[i] == '\n' {
			return nil
		}
	}
	if command == "" {
		return nil
	}
	return []byte(command + "\n")
}

// progress implements sendLine's partial write accounting. A false result
// means the caller must close, never restart a partially written command.
//
//go:noinline
//go:nosplit
func progress(data []byte, n int, failed bool) ([]byte, bool) {
	if n < 0 || n > len(data) {
		return data, false
	}
	data = data[n:]
	return data, !failed && n != 0
}
