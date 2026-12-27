// SPDX-License-Identifier: BSD-2-Clause
package main

import (
	"aether/runtime"
	"encoding/json"
	"testing"
)

func TestInstalled(t *testing.T) {
	clock = 42
	if run([]string{"--version"}) != 0 || string(runtime.Output) != "FvwmCommand "+version+"\n" {
		t.Fatal("version")
	}
	if run([]string{"-f", "/tmp/X0", "--request", filesQuery}) != 1 || len(runtime.Wire) != 0 {
		t.Fatal("wrong endpoint")
	}
	const mode = `{"reply":{"version":1,"id":"readonly","status":"ok","result":{"read_only":true,"subscriptions":[]}}}` + "\n"
	const files = `{"reply":{"version":1,"id":"one","status":"ok","result":{"providers":[],"version":1,"query_only":false,"file_mutation":false,"provider_limit":8}}}`
	const wrong = `{"reply":{"version":1,"id":"other","status":"ok"}}`
	const denied = `{"reply":{"version":1,"id":"one","status":"error","error":{"code":"read_only"}}}`
	for _, tc := range []struct {
		name, input, output, wire string
		code                      int
	}{
		{"missing", "", "", "", 1}, {"closed", "", "", modeFrame, 1},
		{"wrong", mode + wrong + "\n", "", modeFrame + filesFrame, 1},
		{"timeout", mode, "", modeFrame + filesFrame, 1},
		{"denial", mode + denied + "\n", denied, modeFrame + filesFrame, 1},
		{"fresh", mode + files + "\n", files, modeFrame + filesFrame, 0},
	} {
		t.Run(tc.name, func(t *testing.T) {
			runtime.Output = nil
			runtime.Wire = nil
			runtime.Input = []byte(tc.input)
			runtime.Deny = tc.name == "missing"
			runtime.Stall = tc.name == "timeout"
			runtime.Time = 0
			got := run([]string{"-f", "/tmp/f", "--request", filesQuery})
			if got != tc.code || string(runtime.Wire) != tc.wire || !runtime.Closed {
				t.Fatal(got, string(runtime.Wire), runtime.Closed)
			}
			if runtime.Stall && runtime.Time != limitNS {
				t.Fatal(runtime.Time)
			}
			expected := ""
			if tc.output != "" {
				var obj any
				if err := json.Unmarshal([]byte(tc.output), &obj); err != nil {
					t.Fatal(err)
				}
				data, err := json.MarshalIndent(obj, "", "    ")
				if err != nil {
					t.Fatal(err)
				}
				expected = string(data) + "\n"
			}
			if string(runtime.Output) != expected {
				t.Fatalf("%q != %q", runtime.Output, expected)
			}
		})
	}
}
