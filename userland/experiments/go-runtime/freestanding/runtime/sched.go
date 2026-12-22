// SPDX-License-Identifier: BSD-2-Clause

package runtime

import "unsafe"

// A switch occurs only at a Go call. The amd64 compiler spills live values
// across the call, leaving SP and BP as the per-stack machine state.
type context struct{ sp, bp uintptr }
type task struct {
	ctx  context
	fn   func()
	wake int64
}

var scheduler context
var tasks [4]task

// Keep stack storage outside the linker's pointer-bearing global ranges.
var stacks [4][1024]uintptr
var current int = -1
var grant uintptr

func swap(from, to *context)
func trampolinePC() uintptr
func stackPointer() uintptr
func globals() (uintptr, uintptr, uintptr, uintptr)
func readClock(token uintptr) int64
func waitClock(token uintptr, deadline int64) int64

//go:nosplit
func Now() int64 { return readClock(grant) }

//go:nosplit
func Sleep(ns int64) {
	if ns <= 0 {
		return
	}
	now := Now()
	if current < 0 || now < 0 || ns > 100_000_000 || now > (1<<63-1)-ns {
		exit(80)
	}
	tasks[current].wake = now + ns
	Gosched()
}

//go:nosplit
func Gosched() {
	if current < 0 {
		exit(81)
	}
	swap(&tasks[current].ctx, &scheduler)
}

//go:nosplit
func newproc(fn func()) {
	for i := range tasks {
		if tasks[i].fn == nil {
			// RET in swap pops the synthetic return PC. The trampoline
			// then makes a normal ABIInternal call on the empty stack.
			top := &stacks[i][len(stacks[i])-1]
			*top = trampolinePC()
			tasks[i].ctx = context{sp: uintptr(unsafe.Pointer(top))}
			tasks[i].wake = 0
			tasks[i].fn = fn
			return
		}
	}
	exit(82)
}

//go:nosplit
func start() {
	tasks[current].fn()
	tasks[current].fn = nil
	Gosched()
	exit(83)
}

//go:nosplit
func Run() {
	if current != -1 {
		exit(84)
	}
	for {
		earliest := int64(0)
		ran := false
		for i := range tasks {
			t := &tasks[i]
			if t.fn == nil {
				continue
			}
			if t.wake != 0 {
				now := Now()
				if now < 0 {
					exit(85)
				}
				if t.wake > now {
					if earliest == 0 || t.wake < earliest {
						earliest = t.wake
					}
					continue
				}
				t.wake = 0
			}
			current = i
			swap(&scheduler, &t.ctx)
			current = -1
			ran = true
		}
		if ran {
			continue
		}
		if earliest == 0 {
			return
		}
		if waitClock(grant, earliest) != 0 || Now() < earliest {
			exit(86)
		}
	}
}

//go:nosplit
func scan(lo, hi uintptr) {
	if hi < lo || lo&7 != 0 {
		exit(87)
	}
	for hi-lo >= 8 {
		mark(*(*uintptr)(unsafe.Pointer(lo)))
		lo += 8
	}
}

//go:nosplit
func GC() int {
	// Cooperative execution stops all other stacks at known safe points.
	// Scan only pointer-bearing global segments, never the heap itself.
	data, edata, bss, ebss := globals()
	// Empty linker data ranges may contain only two unaligned FIPS sentinels.
	if aligned := (data + 7) &^ 7; aligned < edata {
		scan(aligned, edata)
	}
	scan(bss, ebss)
	sp := stackPointer()
	mainSP := scheduler.sp
	if current < 0 {
		mainSP = sp
	}
	if mainSP < 0x8000000 {
		exit(88)
	}
	scan(mainSP, 0x800c000)
	for i := range tasks {
		if tasks[i].fn == nil {
			continue
		}
		low := uintptr(unsafe.Pointer(&stacks[i][0]))
		saved := tasks[i].ctx.sp
		if current == i {
			saved = sp
		}
		if saved < low {
			exit(89)
		}
		scan(saved, low+unsafe.Sizeof(stacks[i]))
	}
	return sweep()
}

//go:nosplit
func newobject(typ unsafe.Pointer) unsafe.Pointer {
	return mallocgc(*(*uintptr)(typ), typ, true)
}

//go:nosplit
func mallocgc(size uintptr, typ unsafe.Pointer, needzero bool) unsafe.Pointer {
	if size > maxObject {
		exit(90)
	}
	p := allocate(size)
	if p == nil {
		GC()
		p = allocate(size)
		if p == nil {
			exit(91)
		}
	}
	return p
}

//go:nosplit
func ClockControls() bool {
	now := Now()
	return grant != 0 && now >= 0 && readClock(0) == -13 && waitClock(0, now) == -13 &&
		waitClock(grant, 1<<62) == -22 && waitClock(grant, now) == 0
}

// Only the 16-byte pointerful allocation class is linked by this workload.
//
//go:nosplit
func mallocgcSmallScanNoHeaderSC2(size uintptr, typ unsafe.Pointer, needzero bool) unsafe.Pointer {
	if size > 16 {
		exit(90)
	}
	return newobject(typ)
}

//go:nosplit
func memequal64(p, q unsafe.Pointer) bool {
	return *(*uint64)(p) == *(*uint64)(q)
}

//go:nosplit
func memequal128(p, q unsafe.Pointer) bool {
	return *(*[2]uint64)(p) == *(*[2]uint64)(q)
}
