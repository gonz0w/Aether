// SPDX-License-Identifier: BSD-2-Clause

package runtime

import "unsafe"

func write1(fd uintptr, p unsafe.Pointer, n int32) int32
func exit(code int32)
