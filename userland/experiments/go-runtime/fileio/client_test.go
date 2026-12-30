// SPDX-License-Identifier: BSD-2-Clause

package fileio

import (
	"bytes"
	"testing"
)

// This host broker follows NATIVE-FILE-IO.md. It owns the shared position,
// storage and alias lifetime. It supplies no target execution evidence.
type broker struct {
	data       [64]byte
	size, pos  int
	live       [2]bool
	closed     bool
	generation uint32
}

func newBroker(generation uint32) *broker {
	b := &broker{size: 6, generation: generation, live: [2]bool{true, true}}
	copy(b.data[:], "abcdef")
	return b
}

func (b *broker) boot(child bool) [32]byte {
	var boot [32]byte
	reference, fd, rights := uint32(0x61000000)|b.generation, uint32(3), uint32(3)
	if child {
		reference, fd, rights = uint32(0x62000000)|b.generation, 10, 1
	}
	put(boot[:], 4, reference)
	put(boot[:], 8, fd)
	put(boot[:], 12, rights)
	return boot
}

func (b *broker) request(child bool, q [32]byte) [32]byte {
	var reply [32]byte
	err := int32(0)
	index, fd, ref := 0, uint32(3), uint32(0x61000000)|b.generation
	if child {
		index, fd, ref = 1, 10, uint32(0x62000000)|b.generation
	}
	op, count := word(q[:], 0), int(word(q[:], 12))
	if !b.live[index] || word(q[:], 4) != ref || word(q[:], 8) != fd {
		err = ErrBadFD
	} else if op == 2 && child {
		err = ErrAccess
	} else if count > 16 || (op != 1 && op != 2 && op != 3) || (op == 3 && count != 0) {
		err = ErrInvalid
	} else {
		padding := 16
		if op == 2 {
			padding += count
		}
		for _, v := range q[padding:] {
			if v != 0 {
				err = ErrInvalid
			}
		}
		if err == 0 {
			switch op {
			case 1:
				if count > b.size-b.pos {
					count = b.size - b.pos
				}
				copy(reply[16:], b.data[b.pos:b.pos+count])
				b.pos += count
				err = int32(count)
			case 2:
				if count > len(b.data)-b.pos {
					err = -28
				} else {
					copy(b.data[b.pos:], q[16:16+count])
					b.pos += count
					if b.pos > b.size {
						b.size = b.pos
					}
					err = int32(count)
				}
			case 3:
				b.live[index] = false
				b.closed = !b.live[0] && !b.live[1]
			}
		}
	}
	put(reply[:], 0, uint32(err))
	return reply
}

type peer struct {
	owner                 *broker
	child                 bool
	request, reply        [32]byte
	written, read, frames int
	calls, yields, again  int
	writeMax, readMax     int
	loseAfter             int
	corrupt               func(*[32]byte)
}

func (p *peer) transfer(data []byte, writing bool) int32 {
	p.calls++
	if p.again > 0 {
		p.again--
		return ErrAgain
	}
	if writing {
		if len(data) > p.writeMax {
			p.writeMax = len(data)
		}
		p.written += copy(p.request[p.written:], data)
		if p.written == 32 {
			p.frames++
			p.reply = p.owner.request(p.child, p.request)
			if p.corrupt != nil {
				p.corrupt(&p.reply)
			}
		}
	} else {
		if len(data) > p.readMax {
			p.readMax = len(data)
		}
		if p.loseAfter > 0 && p.read >= p.loseAfter {
			return 0
		}
		p.read += copy(data, p.reply[p.read:])
		if p.read == 32 {
			p.read, p.written = 0, 0
			p.request = [32]byte{}
		}
	}
	return int32(len(data))
}

func connect(t *testing.T, b *broker, child bool) (*Client, *peer) {
	t.Helper()
	p := &peer{owner: b, child: child}
	slot := uint32(0)
	if child {
		slot = 2
	}
	c, result := Bind(slot, b.generation, b.boot(child), p.transfer, func() { p.yields++ })
	if result != 0 {
		t.Fatal(result)
	}
	return &c, p
}

func read(t *testing.T, c *Client, fd uint32, count int, expected string) {
	t.Helper()
	data := bytes.Repeat([]byte{'?'}, count)
	result := c.Read(fd, data)
	if result != int32(len(expected)) || !bytes.Equal(data[:len(expected)], []byte(expected)) ||
		!bytes.Equal(data[len(expected):], bytes.Repeat([]byte{'?'}, count-len(expected))) {
		t.Fatalf("read returned %d and %q, expected %q with untouched tail", result, data, expected)
	}
}

func TestSharedPositionShortReadsEOFAndWriteCapacity(t *testing.T) {
	for generation := uint32(1); generation <= 2; generation++ {
		b := newBroker(generation)
		parent, p := connect(t, b, false)
		child, c := connect(t, b, true)
		p.again = 2
		read(t, parent, 3, 0, "")
		read(t, parent, 3, 2, "ab")
		before := c.frames
		if child.Write(10, nil) != ErrAccess || child.Write(10, []byte("bad")) != ErrAccess || c.frames != before {
			t.Fatal("child wrote or posted despite read-only binding")
		}
		read(t, child, 10, 3, "cde")
		read(t, child, 10, 32, "f")
		read(t, child, 10, 16, "")
		read(t, parent, 3, 1, "")
		if parent.Write(3, nil) != 0 || b.pos != 6 {
			t.Fatal("zero write changed shared position")
		}
		for remaining := 58; remaining > 0; {
			count := remaining
			if count > 16 {
				count = 16
			}
			if parent.Write(3, bytes.Repeat([]byte{'X'}, remaining)) != int32(count) {
				t.Fatal("bounded write")
			}
			remaining -= count
		}
		if parent.Write(3, []byte{'Y'}) != -28 || b.pos != 64 || b.size != 64 {
			t.Fatal("capacity error changed position")
		}
		if string(b.data[:6]) != "abcdef" || !bytes.Equal(b.data[6:], bytes.Repeat([]byte{'X'}, 58)) {
			t.Fatal("acknowledged writes did not reach owner storage")
		}
		if parent.Close(3) != 0 || b.closed || child.Close(10) != 0 || !b.closed {
			t.Fatal("alias close did not retain then retire backend")
		}
		if p.yields != 2 || p.writeMax > 3 || p.readMax > 5 {
			t.Fatal("transfer limits or yielding")
		}
	}
}

func TestBootstrapAndLocalDescriptorDenial(t *testing.T) {
	b := newBroker(1)
	valid := b.boot(false)
	for _, at := range []int{0, 4, 8, 12, 16, 31} {
		bad := valid
		bad[at] ^= 1
		if _, result := Bind(0, 1, bad, func([]byte, bool) int32 { t.Fatal("wire"); return 0 }, func() {}); result != ErrInvalid {
			t.Fatalf("accepted bootstrap byte %d", at)
		}
	}
	for _, context := range [][2]uint32{{1, 1}, {2, 1}, {0, 0}, {0, 2}, {0, 3}} {
		if _, result := Bind(context[0], context[1], valid, func([]byte, bool) int32 { return 0 }, func() {}); result != ErrInvalid {
			t.Fatal("accepted foreign slot or generation")
		}
	}
	if _, result := Bind(0, 1, valid, nil, func() {}); result != ErrInvalid {
		t.Fatal("nil transport")
	}
	if _, result := Bind(0, 1, valid, func([]byte, bool) int32 { return 0 }, nil); result != ErrInvalid {
		t.Fatal("nil yield")
	}
	client, p := connect(t, b, false)
	for _, fd := range []uint32{0, 10, 16, ^uint32(0)} {
		if client.Read(fd, nil) != ErrBadFD || client.Write(fd, nil) != ErrBadFD || client.Close(fd) != ErrBadFD {
			t.Fatal("wrong descriptor")
		}
	}
	if p.frames != 0 || client.Close(3) != 0 {
		t.Fatal("local refusal sent a request or consumed live binding")
	}
	before := p.calls
	if client.Read(3, nil) != ErrBadFD || client.Write(3, nil) != ErrBadFD || client.Close(3) != ErrBadFD || p.calls != before {
		t.Fatal("closed descriptor sent more frames")
	}
}

func TestReplyValidationBeforeReadPublicationAndNoReplay(t *testing.T) {
	faults := []func(*[32]byte){
		func(r *[32]byte) { r[4] = 1 },
		func(r *[32]byte) { r[15] = 1 },
		func(r *[32]byte) { r[18] = 1 },
		func(r *[32]byte) { put(r[:], 0, 17) },
		func(r *[32]byte) { put(r[:], 0, 3) },
		func(r *[32]byte) { put(r[:], 0, uint32(0xffffec78)) },
		func(r *[32]byte) { put(r[:], 0, uint32(0xfffffc19)) },
		func(r *[32]byte) { put(r[:], 0, uint32(0xfffffff3)); r[16] = 1 },
	}
	for _, fault := range faults {
		client, p := connect(t, newBroker(1), false)
		p.corrupt = fault
		data := []byte("??")
		if client.Read(3, data) != ErrIO || string(data) != "??" {
			t.Fatal("malformed read published bytes")
		}
		before := p.calls
		if client.Read(3, data) != ErrIO || client.Write(3, nil) != ErrIO || client.Close(3) != ErrIO || client.Close(3) != ErrBadFD || p.calls != before {
			t.Fatal("poisoned transport replayed a request")
		}
	}
}

func TestLostReplyConsumesCloseAndNeverRepeatsEffects(t *testing.T) {
	for _, closeCall := range []bool{false, true} {
		client, p := connect(t, newBroker(1), false)
		p.loseAfter = 5
		if closeCall {
			if client.Close(3) != ErrIO || p.owner.live[0] {
				t.Fatal("uncertain close was not consuming")
			}
		} else if client.Write(3, []byte("XY")) != ErrIO || string(p.owner.data[:2]) != "XY" || p.owner.pos != 2 {
			t.Fatal("lost write reply did not follow committed owner effect")
		}
		before := p.calls
		if client.Read(3, nil) != map[bool]int32{true: ErrBadFD, false: ErrIO}[closeCall] || p.calls != before || p.frames != 1 {
			t.Fatal("uncertain operation was replayed")
		}
	}
}

func TestCloseAndWriteReplyCannotCarryData(t *testing.T) {
	for _, closeCall := range []bool{false, true} {
		for _, positive := range []bool{false, true} {
			client, p := connect(t, newBroker(1), false)
			p.corrupt = func(r *[32]byte) {
				if positive && closeCall {
					put(r[:], 0, 1)
				} else if positive {
					put(r[:], 0, 0)
					r[16] = 1
				} else {
					r[31] = 1
				}
			}
			result := int32(0)
			if closeCall {
				result = client.Close(3)
			} else {
				result = client.Write(3, []byte("X"))
			}
			if result != ErrIO {
				t.Fatal("malformed close or write response")
			}
		}
	}
}

func TestNoProgressOversizedProgressAndBoundedAgain(t *testing.T) {
	for _, result := range []int32{0, 4, ErrAccess, ErrAgain} {
		b := newBroker(1)
		calls, yields := 0, 0
		c, status := Bind(0, 1, b.boot(false), func([]byte, bool) int32 { calls++; return result }, func() { yields++ })
		if status != 0 || c.Read(3, nil) != ErrIO {
			t.Fatal("invalid transfer accepted")
		}
		want := 1
		if result == ErrAgain {
			want = 100000
		}
		if calls != want || (result == ErrAgain && yields != want) {
			t.Fatal("unbounded or busy-spinning transfer")
		}
		if c.Close(3) != ErrIO || calls != want {
			t.Fatal("failed transfer replayed")
		}
	}
}
