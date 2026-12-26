// SPDX-License-Identifier: BSD-2-Clause
// Keep the block driver's transitive kernel imports inside the test root.
test {
    _ = @import("arch/x86_64/block.zig");
}
