// SPDX-License-Identifier: BSD-2-Clause
//! Fixed shared scanout pages. The kernel owns their physical identity.
const std = @import("std");
pub const address = 0x02200000;
pub const producer_pages = 76;
pub const pages = producer_pages + 1;
pub const nx: u64 = @as(u64, 1) << 63;
pub const Table = [512]u64;
pub const Error = error{Invalid};
pub const Lifetime = struct {
    admitted: [2]bool = .{ false, false },
    retired: bool = false,
    pub fn admit(self: *Lifetime, peer: usize) bool {
        if (peer > 1 or self.retired or self.admitted[peer]) return false;
        self.admitted[peer] = true;
        return true;
    }
    pub fn revoke(self: *Lifetime) void {
        self.retired = true;
    }
};
pub fn mapping(frames: [pages]u64, producer: *Table, display: *Table) Error!void {
    for (producer) |entry| if (entry != 0) return error.Invalid;
    for (display) |entry| if (entry != 0) return error.Invalid;
    for (frames, 0..) |frame, i| {
        if (frame == 0 or frame % 4096 != 0 or frame >= (@as(u64, 1) << 52)) return error.Invalid;
        for (frames[0..i]) |old| if (old == frame) return error.Invalid;
    }
    for (frames, 0..) |frame, i| {
        producer[i] = frame | nx | (if (i < producer_pages) @as(u64, 7) else 5);
        display[i] = frame | nx | (if (i < producer_pages) @as(u64, 5) else 7);
    }
}
test "shared scanout has opposite immutable permissions and no other entries" {
    var frames: [pages]u64 = undefined;
    for (&frames, 0..) |*frame, i| frame.* = 0x100000 + i * 4096;
    var producer: Table = @splat(0);
    var display: Table = @splat(0);
    try mapping(frames, &producer, &display);
    for (0..pages) |i| {
        try std.testing.expectEqual(frames[i], producer[i] & ~(nx | 7));
        try std.testing.expectEqual(frames[i], display[i] & ~(nx | 7));
        try std.testing.expectEqual(i < producer_pages, producer[i] & 2 != 0);
        try std.testing.expectEqual(i == producer_pages, display[i] & 2 != 0);
        try std.testing.expect(producer[i] & nx != 0 and display[i] & nx != 0);
    }
    for (producer[pages..]) |entry| try std.testing.expectEqual(0, entry);
    for (display[pages..]) |entry| try std.testing.expectEqual(0, entry);
    try std.testing.expectError(error.Invalid, mapping(frames, &producer, &display));
}
test "lost peer prevents a later launch from receiving a stale mapping" {
    for (0..2) |first| {
        var lifetime: Lifetime = .{};
        try std.testing.expect(lifetime.admit(first));
        try std.testing.expect(!lifetime.admit(first));
        lifetime.revoke();
        try std.testing.expect(!lifetime.admit(1 - first));
    }
}

test "invalid physical identity or occupied view publishes neither shared map" {
    var frames: [pages]u64 = undefined;
    for (&frames, 0..) |*frame, i| frame.* = 0x100000 + i * 4096;
    var producer: Table = @splat(0);
    var display: Table = @splat(0);
    for ([_]u64{ 0, 1, 0x101000, @as(u64, 1) << 52 }) |bad| {
        frames[0] = bad;
        try std.testing.expectError(error.Invalid, mapping(frames, &producer, &display));
        for (producer) |entry| try std.testing.expectEqual(0, entry);
        for (display) |entry| try std.testing.expectEqual(0, entry);
    }
    frames[0] = 0x100000;
    display[2] = 1;
    try std.testing.expectError(error.Invalid, mapping(frames, &producer, &display));
    for (producer) |entry| try std.testing.expectEqual(0, entry);
    try std.testing.expectEqual(1, display[2]);
}
