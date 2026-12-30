// SPDX-License-Identifier: BSD-2-Clause

// Package fileio implements the existing ABI 9 inherited-file experiment.
// One binding and its transport belong to one caller on one thread. The owner
// retains file position and rights. The client has no pathname or offset API.
package fileio

const (
	ErrIO      int32 = -5
	ErrBadFD   int32 = -9
	ErrAgain   int32 = -11
	ErrAccess  int32 = -13
	ErrInvalid int32 = -22
)

// Transfer moves up to len(data) bytes on an already admitted private channel.
// Negative results use native error numbers. Zero progress is terminal here.
type Transfer func(data []byte, writing bool) int32

type Client struct {
	transfer  Transfer
	yield     func()
	reference uint32
	fd        uint32
	rights    uint32
	live      bool
	poisoned  bool
}

func word(p []byte, at int) uint32 {
	return uint32(p[at]) | uint32(p[at+1])<<8 | uint32(p[at+2])<<16 | uint32(p[at+3])<<24
}

func put(p []byte, at int, value uint32) {
	for i := 0; i < 4; i++ {
		p[at+i] = byte(value >> uint(8*i))
	}
}

// Bind validates the supervisor's exact parent or child bootstrap for the
// supplied current round. Numeric reference values do not establish authority.
func Bind(slot, generation uint32, bootstrap [32]byte, transfer Transfer, yield func()) (Client, int32) {
	var client Client
	if generation < 1 || generation > 2 || transfer == nil || yield == nil {
		return client, ErrInvalid
	}
	reference, fd, rights := uint32(0x61000000)|generation, uint32(3), uint32(3)
	if slot == 2 {
		reference, fd, rights = uint32(0x62000000)|generation, 10, 1
	} else if slot != 0 {
		return client, ErrInvalid
	}
	if word(bootstrap[:], 0) != 0 || word(bootstrap[:], 4) != reference ||
		word(bootstrap[:], 8) != fd || word(bootstrap[:], 12) != rights {
		return client, ErrInvalid
	}
	for _, value := range bootstrap[16:] {
		if value != 0 {
			return client, ErrInvalid
		}
	}
	client.transfer, client.yield = transfer, yield
	client.reference, client.fd, client.rights, client.live = reference, fd, rights, true
	return client, 0
}

func (c *Client) move(frame []byte, writing bool) bool {
	limit := 5
	if writing {
		limit = 3
	}
	for attempts := 0; len(frame) > 0 && attempts < 100000; attempts++ {
		count := len(frame)
		if count > limit {
			count = limit
		}
		result := c.transfer(frame[:count], writing)
		if result == ErrAgain {
			c.yield()
			continue
		}
		if result <= 0 || result > int32(count) {
			return false
		}
		frame = frame[result:]
	}
	return len(frame) == 0
}

func (c *Client) exchange(op, fd uint32, data []byte) int32 {
	if !c.live || fd != c.fd {
		return ErrBadFD
	}
	if op == 3 {
		// Local close is consuming even if the remote outcome becomes unknown.
		c.live = false
	}
	if c.poisoned {
		return ErrIO
	}
	if op == 2 && c.rights == 1 {
		return ErrAccess
	}
	count := len(data)
	if count > 16 {
		count = 16
	}
	var request, reply [32]byte
	put(request[:], 0, op)
	put(request[:], 4, c.reference)
	put(request[:], 8, fd)
	put(request[:], 12, uint32(count))
	if op == 2 {
		copy(request[16:], data[:count])
	}
	if !c.move(request[:], true) || !c.move(reply[:], false) {
		c.poisoned = true
		return ErrIO
	}
	result := int32(word(reply[:], 0))
	malformed := result < -4095 || (result >= -999 && result <= -996) || result > 16 || result > int32(count)
	if op == 3 && result != 0 {
		malformed = true
	}
	for _, value := range reply[4:16] {
		malformed = malformed || value != 0
	}
	padding := 16
	if op == 1 && result > 0 && result <= 16 {
		padding += int(result)
	}
	for _, value := range reply[padding:] {
		malformed = malformed || value != 0
	}
	if malformed {
		c.poisoned = true
		return ErrIO
	}
	if op == 1 && result > 0 {
		copy(data, reply[16:16+int(result)])
	}
	return result
}

// Read performs one read of at most 16 bytes. A zero result includes EOF.
func (c *Client) Read(fd uint32, data []byte) int32 { return c.exchange(1, fd, data) }

// Write performs one write of at most 16 bytes. Callers decide whether to continue.
func (c *Client) Write(fd uint32, data []byte) int32 { return c.exchange(2, fd, data) }

func (c *Client) Close(fd uint32) int32 { return c.exchange(3, fd, nil) }
