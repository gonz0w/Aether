// SPDX-License-Identifier: BSD-2-Clause
package main

const version = "1.1.6-1713b24d"

var clock uintptr
var deadline int64
var client exchange
var args [4]string

type stream struct {
	handle   int32
	buf      [16]byte
	at, used int
}

//go:nosplit
func now() int64 { return runtime.Call(0x2800f, clock, 0, 0, 0) }

//go:nosplit
func withinDeadline() bool {
	if deadline == 0 {
		return true
	}
	t := now()
	return t >= 0 && t < deadline
}

//go:nosplit
func (s *stream) send(frame string) bool {
	for attempts := 0; attempts < 100000 && len(frame) > 0; attempts++ {
		size := min(len(frame), 16)
		n := rpc(6, s.handle, []byte(frame[:size]), size)
		if n == -11 {
			runtime.Yield()
			continue
		}
		if n <= 0 {
			return false
		}
		frame = frame[n:]
	}
	return len(frame) == 0
}

//go:nosplit
func (s *stream) read(p *byte) int {
	for attempts := 0; attempts < 100000; attempts++ {
		if s.at < s.used {
			*p = s.buf[s.at]
			s.at++
			return 1
		}
		if !withinDeadline() {
			return 0
		}
		n := rpc(7, s.handle, nil, 16)
		if n == -11 {
			runtime.Yield()
			continue
		}
		if n <= 0 {
			break
		}
		s.at = 0
		s.used = int(n)
		for j := 0; j < s.used; j++ {
			s.buf[j] = reply[16+j]
		}
	}
	return 0
}

//go:nosplit
func output(text string) bool {
	for len(text) > 0 {
		n := min(16, len(text))
		// The private stdout sink accepts a write frame, never SK bind.
		request = [32]byte{}
		put(request[:], 0, 2)
		put(request[:], 4, 1)
		put(request[:], 12, uint32(n))
		for i := 0; i < n; i++ {
			request[16+i] = text[i]
		}
		if failed || !move(request[:], true) || !move(reply[:], false) || word(reply[:], 0) != uint32(n) {
			return false
		}
		for i := 4; i < 32; i++ {
			if reply[i] != 0 {
				return false
			}
		}
		text = text[n:]
	}
	return true
}

//go:nosplit
func statusError() bool {
	d := &client.doc
	return d.value[d.field(d.field(0, "reply"), "status")] == "\"error\""
}

//go:nosplit
func query(path, text string) bool {
	if path != "/tmp/f" || text != filesQuery {
		return false
	}
	start := now()
	if start < 0 || start > (1<<63-1)-limitNS {
		return false
	}
	deadline = start + limitNS
	var s stream
	s.handle = rpc(1, 16, nil, 1)
	if s.handle <= 0 {
		return false
	}
	ok := rpc(4, s.handle, []byte(path), len(path)) == 0 &&
		client.run(&s, text) == complete && withinDeadline()
	// The sole synchronous reader has returned. Never issue a second frame
	// after uncertain progress. Process retirement closes that channel.
	deadline = 0
	if failed || rpc(8, s.handle, nil, 0) != 0 || !ok {
		return false
	}
	return render(&client.doc)
}

//go:nosplit
func before(a, b string) bool {
	for i := 0; i < len(a) && i < len(b); i++ {
		if a[i] != b[i] {
			return a[i] < b[i]
		}
	}
	return len(a) < len(b)
}

// Emit the same sorted, four-space JSON as requestOnce. Keep scalar spellings.
//
//go:nosplit
func render(d *document) bool {
	const indent = "                "
	var seen [25]bool
	parent, depth := 0, 1
	if !output("{") {
		return false
	}
	for depth > 0 {
		next := 0
		nonempty := false
		for i := 1; i <= d.count; i++ {
			if d.parent[i] != parent {
				continue
			}
			if seen[i] {
				nonempty = true
				continue
			}
			if next == 0 || before(d.key[i], d.key[next]) {
				next = i
			}
		}
		if next == 0 {
			depth--
			if nonempty && (!output("\n") || !output(indent[:depth*4])) {
				return false
			}
			if !output("}") {
				return false
			}
			parent = d.parent[parent]
			continue
		}
		seen[next] = true
		if nonempty && !output(",") {
			return false
		}
		if !output("\n") || !output(indent[:depth*4]) || !output("\"") ||
			!output(d.key[next]) || !output("\": ") || !output(d.value[next]) {
			return false
		}
		if d.value[next] == "{" {
			parent = next
			depth++
		}
	}
	return output("\n")
}

//go:nosplit
func startupArgs() int {
	if startup != 0x800c000 {
		runtime.Exit(70)
	}
	words := unsafe.Slice((*uintptr)(unsafe.Pointer(startup)), 80)
	argc := int(words[0])
	if (argc != 5 && argc != 2) || words[argc+1] != 0 {
		runtime.Exit(70)
	}
	// Kernel queryArguments packs all argv and env bytes into 384 bytes.
	data := unsafe.Slice((*byte)(unsafe.Pointer(uintptr(0x800e240))), 384)
	end := 0
	for i := 0; i < argc; i++ {
		if words[i+1] != 0x800e240+uintptr(end) {
			runtime.Exit(70)
		}
		begin := end
		for end < len(data) && data[end] != 0 {
			end++
		}
		if end == len(data) {
			runtime.Exit(70)
		}
		arg := string(data[begin:end])
		if i == 0 {
			if arg != "/usr/local/bin/FvwmCommand" {
				runtime.Exit(70)
			}
		} else {
			args[i-1] = arg
		}
		end++
	}
	at := argc + 2
	for at < 24 && words[at] != 0 {
		at++
	}
	if at == 24 {
		runtime.Exit(70)
	}
	var r, w, m uintptr
	for at++; at+1 < len(words) && words[at] != 0; at += 2 {
		switch words[at] {
		case 0xa000:
			m = words[at+1]
		case 0xa001:
			r = words[at+1]
		case 0xa002:
			w = words[at+1]
		case 0xa006:
			clock = words[at+1]
		}
	}
	if r == 0 || w == 0 || r == w || clock == 0 {
		runtime.Exit(71)
	}
	runtime.Channels(r, w)
	var frame [304]byte
	if !move(frame[:], false) || !validate(&frame, m, r, runtime.Call(0x10027, 0, 0, 0, 0), runtime.Call(0x1006e, 0, 0, 0, 0)) {
		runtime.Exit(72)
	}
	if runtime.Call(0x20004, 0, 0, 0, 0) != 0 {
		runtime.Exit(73)
	}
	return argc - 1
}

//go:nosplit
func main() {
	n := startupArgs()
	runtime.Exit(int32(run(args[:n])))
}
