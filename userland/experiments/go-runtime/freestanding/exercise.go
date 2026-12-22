// SPDX-License-Identifier: BSD-2-Clause

package main

import "aether/runtime"

type node struct {
	child *node
	value uint64
}

var root *node
var step int

//go:noinline
//go:nosplit
func makeNode(n uint64) *node { return &node{value: n} }

//go:nosplit
func producer() {
	local := makeNode(41)
	root = makeNode(10)
	root.child = makeNode(11)
	root.child.child = root
	step = 1
	runtime.Gosched()
	if step != 2 || local.value != 41 || root.child.value != 11 || root.child.child != root {
		runtime.Exit(92)
	}
	step = 3
	start := runtime.Now()
	runtime.Sleep(20_000_000)
	if step != 4 || runtime.Now()-start < 20_000_000 {
		runtime.Exit(93)
	}
	step = 5
}

//go:nosplit
func collector() {
	if step != 1 {
		runtime.Exit(94)
	}
	// Exercise automatic collection under pressure as well as explicit GC.
	for i := 0; i < 5000; i++ {
		makeNode(uint64(i))
	}
	if runtime.GC() < 800 {
		runtime.Exit(95)
	}
	step = 2
	runtime.Gosched()
	if step != 3 {
		runtime.Exit(96)
	}
	step = 4
}

//go:nosplit
func exercise() {
	commandExchange()
	helperExercise()
	if !runtime.ClockControls() {
		runtime.Exit(97)
	}
	go producer()
	go collector()
	runtime.Run()
	if step != 5 || root.value != 10 || root.child.value != 11 {
		runtime.Exit(98)
	}
	root = nil
	if runtime.GC() < 3 {
		runtime.Exit(99)
	}
}
