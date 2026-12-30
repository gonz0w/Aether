// SPDX-License-Identifier: BSD-2-Clause
//! Read-only diagnostic for the display owner's view of a retired seat.
//! Invoke only after the owner has stopped both peers and revoked mappings.
const std = @import("std");
const scanout = @import("kernel/native_desktop_display.zig");
const device = @import("kernel/native_desktop_devices.zig");
const grants = @import("kernel/display_grant.zig");

pub fn retired(lifetime: scanout.Lifetime, token: u64, directories: [3]u64, producer: *const scanout.Table, display: *const scanout.Table, framebuffer: *const scanout.Table, backing: []const u8) bool {
    if (!lifetime.retired or token != 0 or backing.len != scanout.pages * 4096) return false;
    return std.mem.allEqual(u64, &directories, 0) and std.mem.allEqual(u64, producer, 0) and
        std.mem.allEqual(u64, display, 0) and std.mem.allEqual(u64, framebuffer, 0) and
        std.mem.allEqual(u8, backing, 0);
}

test "live mapping denial and complete retirement" {
    const expect = std.testing.expect;
    var lifetime: scanout.Lifetime = .{};
    try expect(lifetime.admit(0) and lifetime.admit(1));
    var frames: [scanout.pages]u64 = undefined;
    for (&frames, 0..) |*frame, i| frame.* = 0x100000 + 4096 * i;
    var producer: scanout.Table = @splat(0);
    var display: scanout.Table = @splat(0);
    var framebuffer: scanout.Table = @splat(0);
    try scanout.mapping(frames, &producer, &display);
    var grant = try grants.Grant.init(0x80000000, device.bytes);
    grant.map_right = false;
    try std.testing.expectError(error.Denied, device.mapping(grant, false, &framebuffer));
    try expect(std.mem.allEqual(u64, &framebuffer, 0));
    grant.map_right = true;
    try device.mapping(grant, false, &framebuffer);
    const old = device.seatToken(1);
    try expect(device.authorized(device.seat_slot, 1, true, old));
    try expect(!device.authorized(3, 1, true, old));
    lifetime.revoke();
    try expect(!device.authorized(device.seat_slot, 1, !lifetime.retired, old));
    try expect(!device.authorized(device.seat_slot, 2, true, old));
    try expect(!lifetime.admit(0) and !lifetime.admit(1));

    // Model teardown only. No host call can observe a guest page-table flush.
    const bytes = try std.testing.allocator.alloc(u8, scanout.pages * 4096);
    defer std.testing.allocator.free(bytes);
    @memset(bytes, 0);
    const empty: [3]u64 = @splat(0);
    for ([_]*scanout.Table{ &producer, &display, &framebuffer }) |table| {
        try expect(!retired(lifetime, 0, empty, &producer, &display, &framebuffer, bytes));
        @memset(table, 0);
    }
    try expect(retired(lifetime, 0, empty, &producer, &display, &framebuffer, bytes));
    for ([_]*scanout.Table{ &producer, &display, &framebuffer }) |table| {
        table[511] = 7;
        try expect(!retired(lifetime, 0, empty, &producer, &display, &framebuffer, bytes));
        table[511] = 0;
    }
    try expect(!retired(.{}, 0, empty, &producer, &display, &framebuffer, bytes));
    try expect(!retired(lifetime, old, empty, &producer, &display, &framebuffer, bytes));
    for (0..3) |i| {
        var stale = empty;
        stale[i] = 7;
        try expect(!retired(lifetime, 0, stale, &producer, &display, &framebuffer, bytes));
    }
    try expect(!retired(lifetime, 0, empty, &producer, &display, &framebuffer, bytes[1..]));
    bytes[bytes.len - 1] = 1;
    try expect(!retired(lifetime, 0, empty, &producer, &display, &framebuffer, bytes));
}
