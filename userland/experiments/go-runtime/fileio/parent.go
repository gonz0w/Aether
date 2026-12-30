// SPDX-License-Identifier: BSD-2-Clause

package fileio

// This finite witness has one parent on one thread. Static scratch keeps its
// freestanding call chain off the small native stack. Calls must not overlap.
var parentRequest, parentReply [32]byte
var parentData [32]byte

//go:nosplit
func (c *Client) parentControl(op, generation, rights uint32) int32 {
	if !c.live || c.poisoned {
		return ErrIO
	}
	for i := 0; i < 32; i++ {
		parentRequest[i], parentReply[i] = 0, 0
	}
	put(parentRequest[:], 0, op)
	put(parentRequest[:], 4, c.reference)
	put(parentRequest[:], 8, c.fd)
	if op == 4 {
		put(parentRequest[:], 12, 1)
		put(parentRequest[:], 16, 10)
		put(parentRequest[:], 20, rights)
		put(parentRequest[:], 24, 1)
	} else {
		put(parentRequest[:], 12, 0x53000000|generation)
	}
	if !c.move(parentRequest[:], true) || !c.move(parentReply[:], false) {
		c.poisoned = true
		return ErrIO
	}
	result := int32(word(parentReply[:], 0))
	padding := 4
	malformed := result > 0 || result < -4095 || (result >= -999 && result <= -996)
	if result == 0 {
		malformed = malformed || word(parentReply[:], 4) != 0x53000000|generation
		padding = 8
		if op == 5 {
			malformed = malformed || word(parentReply[:], 8) != 29 || word(parentReply[:], 12) != 1
			padding = 16
		}
	}
	for _, value := range parentReply[padding:] {
		malformed = malformed || value != 0
	}
	if malformed {
		c.poisoned = true
		return ErrIO
	}
	return result
}

//go:nosplit
func (c *Client) parentRead(count int, expected int32) bool {
	for i := 0; i < len(parentData); i++ {
		parentData[i] = 0x55
	}
	if c.Read(3, parentData[:count]) != expected {
		return false
	}
	if expected == 2 && (parentData[0] != 'a' || parentData[1] != 'b') {
		return false
	}
	for i := int(expected); i < len(parentData); i++ {
		if parentData[i] != 0x55 {
			return false
		}
	}
	return true
}

// Parent exercises the existing file-io broker with its read-only C child.
// Result 29 means the complete finite workload passed. Every other result is
// terminal for this invocation. No control request is replayed after lost data.
//
//go:nosplit
func (c *Client) Parent(generation uint32) int32 {
	if generation < 1 || generation > 2 || c.reference != 0x61000000|generation ||
		c.fd != 3 || c.rights != 3 || !c.live || c.poisoned {
		return 30
	}
	if !c.parentRead(0, 0) || !c.parentRead(2, 2) {
		return 90
	}
	if c.parentControl(4, generation, 3) != ErrAccess {
		return 66
	}
	if c.parentControl(4, generation, 1) != 0 {
		return 70
	}
	if c.parentControl(4, generation, 1) != -16 {
		return 71
	}
	status := ErrAgain
	for turn := 0; turn < 1000 && status == ErrAgain; turn++ {
		status = c.parentControl(5, generation, 0)
		c.yield()
	}
	if status != 0 {
		return 75
	}
	if c.parentControl(5, generation, 0) != -10 {
		return 76
	}
	if !c.parentRead(32, 0) || !c.parentRead(0, 0) || c.Write(3, nil) != 0 {
		return 92
	}
	for i := 0; i < len(parentData); i++ {
		parentData[i] = 'X'
	}
	for remaining := 58; remaining > 0; {
		count := remaining
		if count > 16 {
			count = 16
		}
		if c.Write(3, parentData[:count]) != int32(count) {
			return 95
		}
		remaining -= count
	}
	if c.Write(3, parentData[:1]) != -28 || !c.parentRead(16, 0) || c.Write(3, nil) != 0 {
		return 95
	}
	if c.Close(3) != 0 || c.Read(3, nil) != ErrBadFD ||
		c.Write(3, nil) != ErrBadFD || c.Close(3) != ErrBadFD {
		return 51
	}
	return 29
}
