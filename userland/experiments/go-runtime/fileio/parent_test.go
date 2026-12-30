// SPDX-License-Identifier: BSD-2-Clause

package fileio

import (
	"bytes"
	"testing"
)

// parentPeer models admission and one-time collection around the existing
// broker. The child uses that same shared record and relinquishes its alias.
// It supplies no native process or storage evidence.
type parentPeer struct {
	broker                        *broker
	request, reply                [32]byte
	written, read, frames, yields int
	admitted, collected, childOK  bool
	again                         int
	mutate                        func([32]byte, *[32]byte)
	drop                          bool
}

func (p *parentPeer) respond(q [32]byte) [32]byte {
	op := word(q[:], 0)
	if op != 4 && op != 5 {
		return p.broker.request(false, q)
	}
	var r [32]byte
	status := int32(0)
	if op == 4 {
		if word(q[:], 12) != 1 || word(q[:], 16) != 10 || word(q[:], 24) != 1 || word(q[:], 28) != 0 {
			status = ErrInvalid
		} else if word(q[:], 20) != 1 {
			status = ErrAccess
		} else if p.admitted {
			status = -16
		} else {
			p.admitted = true
			p.broker.live[1] = true
			put(r[:], 4, 0x53000000|p.broker.generation)
		}
	} else if !p.admitted || p.collected || word(q[:], 12) != 0x53000000|p.broker.generation {
		status = -10
	} else if p.again > 0 {
		p.again--
		status = ErrAgain
	} else {
		var read [32]byte
		put(read[:], 0, 1)
		put(read[:], 4, 0x62000000|p.broker.generation)
		put(read[:], 8, 10)
		put(read[:], 12, 3)
		first := p.broker.request(true, read)
		put(read[:], 12, 16)
		last := p.broker.request(true, read)
		end := p.broker.request(true, read)
		p.childOK = word(first[:], 0) == 3 && string(first[16:19]) == "cde" &&
			word(last[:], 0) == 1 && last[16] == 'f' && word(end[:], 0) == 0
		p.broker.live[1] = false
		p.collected = true
		put(r[:], 4, 0x53000000|p.broker.generation)
		put(r[:], 8, 29)
		put(r[:], 12, 1)
	}
	put(r[:], 0, uint32(status))
	return r
}

func (p *parentPeer) transfer(data []byte, writing bool) int32 {
	if writing {
		if len(data) > 3 {
			return ErrIO
		}
		p.written += copy(p.request[p.written:], data)
		if p.written == 32 {
			p.frames++
			p.reply = p.respond(p.request)
			if p.mutate != nil {
				p.mutate(p.request, &p.reply)
			}
		}
	} else {
		if len(data) > 5 || p.drop && word(p.request[:], 0) == 4 && word(p.request[:], 20) == 1 {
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

func parentConnection(t *testing.T, generation uint32) (*Client, *parentPeer) {
	t.Helper()
	b := newBroker(generation)
	b.live[1] = false
	p := &parentPeer{broker: b}
	c, result := Bind(0, generation, b.boot(false), p.transfer, func() { p.yields++ })
	if result != 0 {
		t.Fatal(result)
	}
	return &c, p
}

func TestParentSharedPositionAdmissionAndFinalRecord(t *testing.T) {
	for generation := uint32(1); generation <= 2; generation++ {
		c, p := parentConnection(t, generation)
		p.again = 2
		if result := c.Parent(generation); result != 29 {
			t.Fatalf("parent generation %d returned %d", generation, result)
		}
		if !p.childOK || !p.collected || !p.broker.closed || p.broker.pos != 64 || p.broker.size != 64 || p.yields != 3 {
			t.Fatal("child, collection, shared record or alias retirement incomplete")
		}
		if string(p.broker.data[:6]) != "abcdef" || !bytes.Equal(p.broker.data[6:], bytes.Repeat([]byte{'X'}, 58)) {
			t.Fatal("successful writes did not update the exact backend bytes")
		}
	}
}

func TestParentRejectsChangedCollectionAndAdmissionReply(t *testing.T) {
	for _, field := range []string{"receipt", "status", "reason", "padding", "denial"} {
		t.Run(field, func(t *testing.T) {
			c, p := parentConnection(t, 1)
			p.mutate = func(q [32]byte, r *[32]byte) {
				if field == "denial" && word(q[:], 0) == 4 && word(q[:], 20) == 3 {
					r[4] = 1
				}
				if word(q[:], 0) == 5 && int32(word(r[:], 0)) == 0 {
					at := map[string]int{"receipt": 4, "status": 8, "reason": 12, "padding": 31}[field]
					if field != "denial" {
						r[at] ^= 1
					}
				}
			}
			if c.Parent(1) == 29 || !c.poisoned {
				t.Fatal("accepted malformed control response")
			}
			before := p.frames
			if c.Read(3, nil) != ErrIO || p.frames != before {
				t.Fatal("replayed after malformed reply")
			}
		})
	}
}

func TestParentLostAdmissionNeverReplaysAndCollectIsBounded(t *testing.T) {
	c, p := parentConnection(t, 1)
	p.drop = true
	if c.Parent(1) != 70 || !c.poisoned || !p.admitted {
		t.Fatal("lost admission reply did not leave an unknown terminal outcome")
	}
	before := p.frames
	if c.Parent(1) == 29 || c.Read(3, nil) != ErrIO || p.frames != before {
		t.Fatal("replayed uncertain admission")
	}
	c, p = parentConnection(t, 2)
	p.again = 1001
	if c.Parent(2) != 75 || p.yields != 1000 || p.collected || p.frames != 1005 {
		t.Fatal("collection exceeded finite pending bound")
	}
}

func TestParentRequiresBoundGenerationAndParentRights(t *testing.T) {
	for _, generation := range []uint32{0, 2, 3} {
		c, p := parentConnection(t, 1)
		if c.Parent(generation) != 30 || p.frames != 0 {
			t.Fatal("accepted a different generation")
		}
	}
	c, p := parentConnection(t, 1)
	c.rights = 1
	if c.Parent(1) != 30 || p.frames != 0 {
		t.Fatal("accepted a read-only binding")
	}
}
