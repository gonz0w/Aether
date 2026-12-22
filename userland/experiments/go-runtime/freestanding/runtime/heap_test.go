// SPDX-License-Identifier: BSD-2-Clause

package runtime

import (
	"testing"
	"unsafe"
)

func TestTracing(t *testing.T) {
	a, b, c := Reserve(), Reserve(), Reserve()
	base := uintptr(unsafe.Pointer(a))
	*(*uintptr)(unsafe.Pointer(a)) = uintptr(unsafe.Pointer(b))
	*(*uintptr)(unsafe.Pointer(b)) = base
	c[3] = 8
	mark(base + 7)
	mark(base)
	mark(base - 1)
	mark(base + 65536)
	if sweep() != 1 || Reserve() != c || *c != [16]byte{} {
		t.Fatal("lost cycle, dirty reuse or wrong free count")
	}
	if sweep() != 3 || sweep() != 0 {
		t.Fatal("cycle survived root removal")
	}
	for i := 0; i < capacity; i++ {
		p := Reserve()
		if p == nil {
			t.Fatal("premature exhaustion")
		}
		mark(uintptr(unsafe.Pointer(p)))
	}
	if Reserve() != nil || sweep() != 0 || Reserve() != nil || sweep() != capacity {
		t.Fatal("full mark frontier or exhaustion")
	}
}

func TestSpans(t *testing.T) {
	sweep()
	a := allocate(4097)
	b := Reserve()
	if a == nil || b == nil || allocate(maxObject+1) != nil {
		t.Fatal("span allocation bounds")
	}
	end := unsafe.Add(a, 4096)
	*(*uintptr)(end) = uintptr(unsafe.Pointer(b))
	mark(uintptr(end))
	if sweep() != 0 {
		t.Fatal("interior root or transitive tail lost")
	}
	if sweep() != 2 {
		t.Fatal("span not reclaimed as one object")
	}
	again := allocate(4097)
	if again != a {
		t.Fatal("span not reused")
	}
	for i := 0; i < 4112; i++ {
		if *(*byte)(unsafe.Add(again, i)) != 0 {
			t.Fatal("dirty reclaimed span")
		}
	}
	sweep()
}
