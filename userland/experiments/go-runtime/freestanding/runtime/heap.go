// SPDX-License-Identifier: BSD-2-Clause
package runtime

import "unsafe"

const capacity = 4096
const maxObject = 8192

var slots [capacity][16]byte
var state [capacity]byte

// Every occupied slot names its first slot plus one. Only starts have lengths.
var owner [capacity]uint16
var lengths [capacity]uint16
var pending [capacity]uint16
var count uint32

//go:nosplit
func allocate(size uintptr) unsafe.Pointer {
	if size == 0 {
		size = 1
	}
	if size > maxObject {
		return nil
	}
	need := (size + 15) / 16
	for i := uintptr(0); i+need <= capacity; {
		free := uintptr(0)
		for free < need && owner[i+free] == 0 {
			free++
		}
		if free == need {
			for j := uintptr(0); j < need; j++ {
				owner[i+j] = uint16(i + 1)
			}
			lengths[i] = uint16(need)
			state[i] = 1
			return unsafe.Pointer(&slots[i])
		}
		i += free + 1
	}
	return nil
}

//go:nosplit
func Reserve() *[16]byte { return (*[16]byte)(allocate(16)) }

//go:nosplit
func mark(value uintptr) {
	i := (value - uintptr(unsafe.Pointer(&slots[0]))) / 16
	if i >= capacity || owner[i] == 0 {
		return
	}
	first := owner[i] - 1
	if state[first] == 1 {
		state[first] = 2
		pending[count] = first
		count++
	}
}

//go:nosplit
func sweep() int {
	for count != 0 {
		count--
		first := pending[count]
		for j := uint16(0); j < lengths[first]; j++ {
			words := (*[2]uintptr)(unsafe.Pointer(&slots[first+j]))
			mark(words[0])
			mark(words[1])
		}
	}
	freed := 0
	for i := range state {
		if state[i] == 2 {
			state[i] = 1
		} else if state[i] == 1 {
			for j := uint16(0); j < lengths[i]; j++ {
				slots[i+int(j)] = [16]byte{}
				owner[i+int(j)] = 0
			}
			lengths[i] = 0
			state[i] = 0
			freed++
		}
	}
	return freed
}
