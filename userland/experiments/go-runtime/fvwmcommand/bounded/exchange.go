// SPDX-License-Identifier: BSD-2-Clause
package main

// Closed MFL subset. Scalars retain their wire spelling, including large integers.
// Objects have at most 24 fields in total and four levels including the root.
// Reject escapes, non-ASCII, nonempty arrays and fractional numbers rather than interpreting
// a second spelling of a field or identifier differently from the CLI.
type document struct {
	parent     [25]int
	key, value [25]string
	count      int
}

//go:nosplit
func space(s string, i int) int {
	for i < len(s) && (s[i] == ' ' || s[i] == '\t' || s[i] == '\r') {
		i++
	}
	return i
}

//go:nosplit
func quoted(s string, i int) int {
	if i >= len(s) || s[i] != '"' {
		return -1
	}
	for i++; i < len(s); i++ {
		if s[i] == '"' {
			return i + 1
		}
		if s[i] < 32 || s[i] > 126 || s[i] == '\\' {
			break
		}
	}
	return -1
}

//go:nosplit
func scalar(s string, i int) int {
	// FvwmMFL always includes subscriptions and the list of files providers.
	if len(s)-i >= 2 && s[i:i+2] == "[]" {
		return i + 2
	}
	if s[i] == '"' {
		return quoted(s, i)
	}
	if s[i] == '-' || s[i] >= '0' && s[i] <= '9' {
		if s[i] == '-' {
			i++
		}
		if i == len(s) || s[i] < '0' || s[i] > '9' {
			return -1
		}
		if s[i] == '0' {
			return i + 1
		}
		for i < len(s) && s[i] >= '0' && s[i] <= '9' {
			i++
		}
		return i
	}
	if len(s)-i >= 4 && (s[i:i+4] == "true" || s[i:i+4] == "null") {
		return i + 4
	}
	if len(s)-i >= 5 && s[i:i+5] == "false" {
		return i + 5
	}
	return -1
}

//go:nosplit
func (d *document) field(parent int, key string) int {
	for j := 1; j <= d.count; j++ {
		if d.parent[j] == parent && d.key[j] == key {
			return j
		}
	}
	return 0
}

//go:nosplit
func (d *document) decode(s string) bool {
	// Drop slices into earlier records before a shorter record can strand them.
	for j := 1; j <= d.count; j++ {
		d.key[j] = ""
		d.value[j] = ""
	}
	d.count = 0
	i := space(s, 0)
	if i == len(s) || s[i] != '{' {
		return false
	}
	i = space(s, i+1)
	parent, depth := 0, 1
	for {
		if i < len(s) && s[i] == '}' {
			i = space(s, i+1)
			if depth == 1 {
				return i == len(s)
			}
			parent = d.parent[parent]
			depth--
		} else {
			end := quoted(s, i)
			if end < 0 || d.count == 24 {
				return false
			}
			key := s[i+1 : end-1]
			// The CLI's struct decoder folds case. Require canonical field names.
			for k := 0; k < len(key); k++ {
				if key[k] >= 'A' && key[k] <= 'Z' {
					return false
				}
			}
			if d.field(parent, key) != 0 {
				return false
			}
			i = space(s, end)
			if i == len(s) || s[i] != ':' {
				return false
			}
			i = space(s, i+1)
			if i == len(s) {
				return false
			}
			d.count++
			n := d.count
			d.parent[n] = parent
			d.key[n] = key
			if s[i] == '{' {
				if depth == 4 {
					return false
				}
				d.value[n] = "{"
				parent = n
				depth++
				i = space(s, i+1)
				continue
			}
			end = scalar(s, i)
			if end < 0 {
				return false
			}
			d.value[n] = s[i:end]
			i = space(s, end)
		}
		if i == len(s) {
			return false
		}
		if s[i] == ',' {
			i = space(s, i+1)
			if i == len(s) || s[i] == '}' {
				return false
			}
		} else if s[i] != '}' {
			return false
		}
	}
}

const (
	ignore = iota
	admitted
	complete
	refused
	invalid
	disconnected
)
const modeFrame = "request {\"version\":1,\"id\":\"readonly\",\"method\":\"set_mode\",\"mode\":\"read-only\"}\n"
const filesFrame = "request " + filesQuery + "\n"
const limitNS = 6_000_000_000

//go:nosplit
func (d *document) classify(line string, pending bool) int {
	if !d.decode(line) {
		return invalid
	}
	r := d.field(0, "reply")
	if r == 0 {
		return ignore
	}
	id := "\"one\""
	if pending {
		id = "\"readonly\""
	}
	status := d.value[d.field(r, "status")]
	if d.value[d.field(r, "version")] != "1" || d.value[d.field(r, "id")] != id ||
		(status != "\"ok\"" && status != "\"error\"") {
		return invalid
	}
	if pending {
		result := d.field(r, "result")
		if status != "\"ok\"" || result == 0 || d.value[d.field(result, "read_only")] != "true" {
			return refused
		}
		return admitted
	}
	return complete
}

// A stream belongs to one invocation. Only its reader touches the decoder.
// Reads stop at the first LF so a coalesced second record cannot be lost.
type exchange struct {
	doc  document
	buf  [4096]byte
	line string
}

//go:nosplit
func (x *exchange) run(s *stream, text string) int {
	if text != filesQuery || !s.send(modeFrame) {
		return disconnected
	}
	pending := true
	used := 0
	for records := 0; records < 32; {
		n := s.read(&x.buf[used])
		if n != 1 {
			return disconnected
		}
		if x.buf[used] != '\n' {
			used++
			if used == len(x.buf) {
				return invalid
			}
			continue
		}
		records++
		x.line = string(x.buf[:used])
		used = 0
		switch state := x.doc.classify(x.line, pending); state {
		case ignore:
			continue
		case admitted:
			pending = false
			if !s.send(filesFrame) {
				return disconnected
			}
		default:
			return state
		}
	}
	return invalid
}
