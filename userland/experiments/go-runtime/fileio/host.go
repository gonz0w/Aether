// SPDX-License-Identifier: BSD-2-Clause

package fileio

// Transfer moves up to len(data) bytes on an already admitted private channel.
// Negative results use native error numbers. Zero progress is terminal here.
type Transfer func(data []byte, writing bool) int32

type transport struct {
	transfer Transfer
	yield    func()
}

func Bind(slot, generation uint32, bootstrap [32]byte, transfer Transfer, yield func()) (Client, int32) {
	if transfer == nil || yield == nil {
		return Client{}, ErrInvalid
	}
	return bind(slot, generation, bootstrap, transport{transfer, yield})
}
