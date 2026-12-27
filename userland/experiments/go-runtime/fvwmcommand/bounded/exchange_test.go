// SPDX-License-Identifier: BSD-2-Clause
package main

import (
	"strings"
	"testing"
)

func TestBoundedJSON(t *testing.T) {
	var d document
	const good = `{"reply":{"id":"readonly","version":1,"result":{"read_only":true},"status":"ok"}}`
	if d.classify(" "+good+" ", true) != admitted {
		t.Fatal("field order")
	}
	for _, bad := range []string{good + "{}", good[:len(good)-1], strings.Replace(good, "true", "true,", 1),
		strings.Replace(good, "true", "01", 1), strings.Replace(good, "true", "true,\"read_only\":false", 1),
		strings.Replace(good, "id", `\u0069d`, 1), strings.Replace(good, "true", `{"a":{}}`, 1),
		strings.Replace(good, "true", "true"+strings.Repeat(`,"b":1`, 25), 1),
		`{"reply":{"version":1,"id":"readonly","status":"ok"},"read_only":true}`,
		`{"reply":{"version":1,"id":"readonly","status":"ok","result":{"read_only":"true"}}}`} {
		if d.classify(bad, true) == admitted {
			t.Fatal(bad)
		}
	}
}
