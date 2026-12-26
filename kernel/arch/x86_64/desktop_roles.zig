// SPDX-License-Identifier: BSD-2-Clause
const std = @import("std");
const boot = @import("../../boot_backing.zig");

pub const max_processes = 126;
pub const domain_count = 128;
pub const owner_slot = 6;
pub fn process(slot: usize) bool {
    return slot > 0 and slot < domain_count and slot != owner_slot;
}
// Dense one-based index, retaining the original first five application slots.
pub fn ordinal(slot: usize) usize {
    std.debug.assert(process(slot));
    return if (slot < owner_slot) slot else slot - 1;
}
pub fn capacity(entries: []const boot.Entry) boot.Error!usize {
    const ranges = try boot.scatter(entries);
    return std.math.clamp(ranges.total / 8192, 7, max_processes);
}
pub fn threadLimit(processes: usize) usize {
    std.debug.assert(processes > 0 and processes <= max_processes);
    return std.math.clamp(256 / processes, 2, 32);
}
test "desktop slot identities preserve supervisor hole and last encoded process" {
    try std.testing.expect(!process(0) and !process(6) and !process(128));
    try std.testing.expectEqual(5, ordinal(5));
    try std.testing.expectEqual(6, ordinal(7));
    try std.testing.expectEqual(7, ordinal(8));
    try std.testing.expectEqual(max_processes, ordinal(127));
    for (1..domain_count) |slot| {
        if (slot == owner_slot) continue;
        try std.testing.expect(process(slot));
    }
}
test "desktop capacity scales within channel encoding and validates RAM" {
    const small = [_]boot.Entry{.{ .base = 1 << 20, .length = 200 << 20, .kind = 0 }};
    const large = [_]boot.Entry{.{ .base = 1 << 20, .length = 456 << 20, .kind = 0 }};
    try std.testing.expectEqual(7, try capacity(&small));
    try std.testing.expect((try capacity(&large)) > try capacity(&small));
    const huge = [_]boot.Entry{.{ .base = 1 << 20, .length = @as(u64, 64) << 30, .kind = 0 }};
    try std.testing.expectEqual(max_processes, try capacity(&huge));
    try std.testing.expectError(error.Malformed, capacity(&.{ small[0], small[0] }));
    for (1..max_processes + 1) |n| {
        try std.testing.expect(threadLimit(n) >= 2 and threadLimit(n) <= 32);
    }
}
